"""Durable structure analysis: bounded byte reads, disk metadata, paged choices."""
import codecs,errno,fcntl,hashlib,json,os,posixpath,re,shutil,sqlite3,stat,threading,time,uuid,unicodedata
from contextlib import contextmanager
from pathlib import Path,PurePosixPath
from . import note_operations as n, note_lock
from . import document_grades as g
from .markdown_privacy import directory_fd
from .structure_io import open_file

CHUNK=256*1024
WINDOW=32*1024
OVERLAP=8192

def stamp(s):return [s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns]

def runtime(app):
 with app.lock:
  if not hasattr(app,'structure_threads'):app.structure_threads={}
  if not hasattr(app,'note_operations_lock'):app.note_operations_lock=threading.Lock()
 return app.structure_threads

@contextmanager
def db(folder,name='scan.sqlite'):
 connection=sqlite3.connect(folder/name,timeout=30);connection.row_factory=sqlite3.Row
 try:
  with connection:yield connection
 finally:connection.close()

def control(folder,**values):
 with db(folder,'control.sqlite') as c:
  if values:c.execute('UPDATE control SET '+','.join(k+'=?' for k in values)+' WHERE id=1',list(values.values()))
  return dict(c.execute('SELECT * FROM control WHERE id=1').fetchone())

def folder_for(app,key):
 if not isinstance(key,str) or not re.fullmatch('[a-f0-9]{32}',key):n.fail('PREVIEW_INVALID')
 folder=n.state_root(app)/key
 if not (folder/'control.sqlite').is_file():n.fail('JOB_NOT_FOUND')
 return folder

def check(app,folder,phase=None,processed=None,total=None):
 with app.lock:
  cache=getattr(app,'structure_check_cache',None)
  if cache is None:cache={};app.structure_check_cache=cache
  key=str(folder);now=time.monotonic();prior=cache.get(key)
  requested={k:v for k,v in (('phase',phase),('processed',processed),('total',total)) if v is not None}
  changed=prior is None or 'phase' in requested and prior[1]['phase']!=requested['phase']
  read,written=(prior[0],prior[2]) if prior else (now,0)
  if prior is None or now-prior[0]>=.05 or changed:
   value=control(folder);read=now
  else:value=prior[1]
  if value['phase']!='committing' and (value['cancel'] or getattr(app,'closing',False)):n.fail('CANCELLED')
  changes={k:v for k,v in requested.items() if value[k]!=v}
  # Phase changes are written at once; progress counts are display-only and
  # at most twice a second, instead of one database commit per file.
  if changes and ('phase' in changes or now-written>=.5):
   value=control(folder,**changes);written=now
  elif changes:value={**value,**changes}
  cache[key]=(read,value,written)


def sha_file(path):
 h=hashlib.sha256()
 with open_file(path.parent,path.name) as f:
  before=stamp(os.fstat(f.fileno()))
  while chunk:=f.read(CHUNK):h.update(chunk)
  if before!=stamp(os.fstat(f.fileno())):n.fail('SOURCE_CHANGED')
 return h.hexdigest()

def load_record(app,body):
 folder=folder_for(app,body.get('preview_id'));raw=n.read_file(folder,'preview.json',1024*1024)
 if n.digest(raw)!=body.get('fingerprint'):n.fail('PREVIEW_STALE')
 record=json.loads(raw)
 if sha_file(folder/'scan.sqlite')!=record['database_sha256']:n.fail('PREVIEW_CHANGED')
 return folder,record

def excluded(c,limit=None):
 sql='SELECT document,reference,reason,kind FROM exclusions ORDER BY document,reference'
 if limit is not None:sql+=' LIMIT '+str(limit)
 return [dict(r) for r in c.execute(sql)]

def unresolved_fields(c):
 return {'unresolved_references':[dict(r) for r in c.execute('SELECT * FROM unresolved ORDER BY document,reference LIMIT 100')],'unresolved_reference_count':c.execute('SELECT COUNT(*) FROM unresolved').fetchone()[0]}

def graded(c):
 """Scans made before risk grades have no grade tables; they are shown without grades and cannot be applied."""
 return c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='candidate_grades'").fetchone() is not None

def candidates(c,offset=0,limit=100):
 from urllib.parse import unquote
 rows=[];fixes=has_repairs(c);join=',cg.grade grade,cg.target_grade target_grade FROM candidates c LEFT JOIN candidate_grades cg ON cg.candidate=c.id' if graded(c) else ',NULL grade,NULL target_grade FROM candidates c'
 for r in c.execute('SELECT c.*,d.snippet,d.bytes,d.tail'+join+' LEFT JOIN documents d ON d.path=c.path ORDER BY c.ordinal LIMIT ? OFFSET ?',(limit,offset)):
  addition=''.join(x[0] for x in c.execute('SELECT content FROM additions WHERE candidate=? ORDER BY sequence LIMIT 100',(r['id'],)))
  before=(r['tail'] if (r['bytes'] or 0)>4000 else r['snippet']) or '';after=(before+addition)[:4000]
  # The note a link points to is read back from the stored addition, so earlier scans keep their database unchanged.
  links=re.findall(r'\[\[([^\[\]\n]+)\]\]',addition);repairs={}
  if fixes and r['reason']=='image_link_repair':
   # A fixed link keeps its place in the text; the panes show the same excerpt with the new destinations.
   items=c.execute('SELECT written,replacement,count FROM repairs WHERE candidate=? ORDER BY sequence',(r['id'],)).fetchall();after=before
   for x in items:after=after.replace('('+x['written']+')','('+destination(x['written'],x['replacement'],False)+')').replace('(<'+x['written']+'>)','(<'+destination(x['written'],x['replacement'],True)+'>)')
   repairs={'repairs':[{'from':unquote(x['written']),'to':x['replacement'],'count':x['count']} for x in items[:50]],'repair_count':sum(x['count'] for x in items)}
  rows.append(dict(preview_region='tail' if (r['bytes'] or 0)>4000 else 'whole',id=r['id'],path=r['path'],target=r['path'],links=links,addition=addition[:4000],before=before,after=after,preview_truncated=bool((r['bytes'] or 0)>4000 or len(before+addition)>4000),blocked=False,selectable=True,body_changed=True,filename_changed=False,references_affected=[],reason=r['reason'],evidence=json.loads(r['evidence']),new_file=bool(r['generated']),grade=r['grade'],target_grade=r['target_grade'],**repairs))
 return rows

def grade_fields(c):
 """Grade summary for the preview: notes per grade, links left out by the rules, existing links that break them."""
 if not graded(c):return {'grades_checked':False}
 counts={str(k):0 for k in g.GRADES}
 for grade,count in c.execute('SELECT grade,COUNT(*) FROM grades g JOIN documents d ON d.path=g.path WHERE d.analyzed=1 GROUP BY grade'):counts[str(grade)]=count
 return {'grades_checked':True,'grade_counts':counts,
  'grade_excluded':[dict(r) for r in c.execute('SELECT source,target,source_grade,target_grade,reason FROM grade_excluded ORDER BY source,target LIMIT 100')],
  'grade_excluded_count':c.execute('SELECT COUNT(*) FROM grade_excluded').fetchone()[0],
  'grade_violations':[dict(r) for r in c.execute('SELECT document,target,source_grade,target_grade,reason FROM grade_violations ORDER BY document,target LIMIT 100')],
  'grade_violation_count':c.execute('SELECT COUNT(*) FROM grade_violations').fetchone()[0],
  'grade_warnings':[dict(r) for r in c.execute("SELECT g.path,g.warning FROM grades g JOIN documents d ON d.path=g.path WHERE d.analyzed=1 AND g.warning!='' ORDER BY g.path LIMIT 100")]}

def preview_value(folder,record=None):
 raw=n.read_file(folder,'preview.json',1024*1024);record=record or json.loads(raw)
 with db(folder) as c:
  count=c.execute('SELECT COUNT(*) FROM candidates').fetchone()[0];excount=c.execute('SELECT COUNT(*) FROM exclusions').fetchone()[0]
  reasons={r[0]:r[1] for r in c.execute('SELECT reason,COUNT(*) FROM candidates GROUP BY reason')}
  return {'preview_id':folder.name,'fingerprint':n.digest(raw),'candidates':candidates(c),'candidate_count':count,'reason_counts':reasons,'next_offset':100 if count>100 else None,'coverage':record['coverage'],'partial':False,'warnings':[],'source_preserved':True,'save_mode':'copy','analysis_root':record['options']['root'],'dependency_root':record['source_root'],'skip_external_assets':record['options']['skip_external_assets'],**unresolved_fields(c),'excluded_assets':excluded(c,100),'excluded_asset_count':excount,'full_folder_copy':True,**grade_fields(c)}

def lease_active(folder):
 try:fd=os.open(folder/'worker.lock',os.O_RDONLY|os.O_NOFOLLOW)
 except FileNotFoundError:return False
 try:
  try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:return True
  return False
 finally:os.close(fd)


def status(app,key):
 folder=folder_for(app,key);value=control(folder);active=bool(runtime(app).get(key) and runtime(app)[key].is_alive()) or lease_active(folder)
 if value['state']=='running' and not active:
  # Completion can land between the first database read and worker inspection.
  value=control(folder)
 state=value['state']
 if state=='running' and not active:state='interrupted'
 options=json.loads(value['options']);preview=None
 if (folder/'preview.json').exists():
  if value['phase']=='ready':preview=preview_value(folder)
  else:
   raw=n.read_file(folder,'preview.json',1024*1024);record=json.loads(raw)
   with db(folder) as c:count=c.execute('SELECT COUNT(*) FROM candidates').fetchone()[0]
   preview={'preview_id':key,'fingerprint':n.digest(raw),'coverage':record['coverage'],'candidate_count':count,'full_folder_copy':True,'candidates':[]}
 result=json.loads(value['result']) if value['result'] else preview if state=='completed' and value['phase']=='ready' else None
 with db(folder) as c:
  total=c.execute("SELECT COUNT(*) FROM files WHERE included=1 AND markdown=1 AND analyzed=1").fetchone()[0]
  checked=c.execute("SELECT COUNT(*) FROM files WHERE included=1 AND markdown=1 AND analyzed=1 AND complete=1").fetchone()[0]
 apply_body=json.loads(value['apply_body']) if value['apply_body'] else {}
 if apply_body.get('save_mode')=='replace' and state!='completed' and not active and (folder/'transaction.json').exists():
  # Settled from the restore-point list (finish or rollback) while this job was stopped.
  from . import note_path_transaction as tx
  if tx.receipt(folder,'transaction-rolled-back.json','rolled_back') is not None:state='rolled_back'
  elif (folder/'completed.json').exists():
   state='completed';result=tx.read_json(folder,'completed.json')
 mode={'save_mode':apply_body.get('save_mode','copy'),'create_backup':apply_body.get('create_backup',True) if apply_body.get('save_mode')=='replace' else None,'transaction_pending':transaction_pending(folder)} if apply_body else {}
 return {**mode,'scan_job_id':key,'preview_id':key,'state':state,'phase':value['phase'],'processed':value['processed'],'total':value['total'],'checked_documents':checked,'total_documents':total,'options':options,'preview':preview,'result':result,'error':value['error'],'worker_active':active,'cancel_allowed':active and state=='running' and value['phase']!='committing','cancel_pending':active and bool(value['cancel']),'resume_allowed':not active and state in ('cancelled','interrupted')}

def inventory(app,folder,root,options):
 with db(folder) as c:
  if c.execute("SELECT value FROM meta WHERE key='inventory_done'").fetchone():return
  # Discovery restarts idempotently; snapshots already captured never get reset.
  for directory,dirs,files in os.walk(root,followlinks=False):
   check(app,folder,'discovering')
   for name in dirs+files:
    if (Path(directory)/name).is_symlink():n.fail('SOURCE_SYMLINK')
   if Path(directory).is_relative_to(Path(options['root'])):
    rel_dir=Path(directory).relative_to(root).as_posix()
    if rel_dir!='.':c.execute('INSERT OR IGNORE INTO directories VALUES(?,?)',(rel_dir,json.dumps(stamp(Path(directory).stat())[:2])))
   for name in sorted(files):
    path=Path(directory)/name;info=path.stat(follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode):n.fail('SOURCE_TYPE_INVALID')
    relative=path.relative_to(root).as_posix();markdown=path.suffix.lower() in ('.md','.markdown')
    analyzed=path.is_relative_to(Path(options['root'])) and (options['recursive'] or path.parent==Path(options['root']))
    c.execute('INSERT OR IGNORE INTO files(path,bytes,identity,markdown,analyzed,included) VALUES(?,?,?,?,?,?)',(relative,info.st_size,json.dumps(stamp(info)),int(markdown),int(analyzed),int(path.is_relative_to(Path(options['root'])))))
   c.commit()
  c.execute("INSERT INTO meta VALUES('inventory_done','true')")

def snapshot(app,folder,root,row,index,total):
 name=row['path'];destination=folder/'sources'/name;destination.parent.mkdir(parents=True,exist_ok=True)
 with open_file(root,name) as src:
  if stamp(os.fstat(src.fileno()))!=json.loads(row['identity']):n.fail('SOURCE_CHANGED')
  h=hashlib.sha256();offset=0
  if destination.exists():
   with open_file(destination.parent,destination.name) as old:
    while raw:=old.read(CHUNK):
     check(app,folder,'reading',index,total)
     if src.read(len(raw))!=raw:n.fail('SOURCE_CHANGED')
     h.update(raw);offset+=len(raw)
  fd=directory_fd(destination.parent)
  try:out=os.open(destination.name,os.O_WRONLY|os.O_CREAT|os.O_APPEND|os.O_NOFOLLOW,0o600,dir_fd=fd)
  finally:os.close(fd)
  try:
   while raw:=src.read(CHUNK):
    check(app,folder,'reading',index,total)
    if shutil.disk_usage(folder).free<len(raw)+1024*1024:n.fail('DISK_SPACE_LOW')
    view=memoryview(raw)
    while view:view=view[os.write(out,view):]
    os.fsync(out);h.update(raw);offset+=len(raw)
   if stamp(os.fstat(src.fileno()))!=json.loads(row['identity']) or offset!=row['bytes']:n.fail('SOURCE_CHANGED')
  finally:os.close(out)
 return h.hexdigest()

def fingerprint(app,folder,root,row,index,total):
 """SHA-256 of a file that is not a note, read where it is. Only notes are copied into the record:
 nothing reads a copied image or attachment again, the copy and the replacement read the original."""
 identity=json.loads(row['identity']);h=hashlib.sha256();offset=0
 with open_file(root,row['path']) as src:
  if stamp(os.fstat(src.fileno()))!=identity:n.fail('SOURCE_CHANGED')
  while raw:=src.read(CHUNK):
   check(app,folder,'reading',index,total)
   h.update(raw);offset+=len(raw)
  if stamp(os.fstat(src.fileno()))!=identity or offset!=row['bytes']:n.fail('SOURCE_CHANGED')
 return h.hexdigest()

def text_windows(handle):
 """Bound even a multi-gigabyte paragraph; overlap spans preserve local URLs."""
 decoder=codecs.getincrementaldecoder('utf-8-sig')('strict');pending='';line_start=True
 while True:
  raw=handle.read(CHUNK);pending+=decoder.decode(raw,final=not raw)
  while '\n' in pending or len(pending)>WINDOW:
   newline=pending.find('\n')
   if 0<=newline<WINDOW:
    yield pending[:newline+1],line_start,True;pending=pending[newline+1:];line_start=True
   else:
    cut=WINDOW
    while cut>0 and pending[cut-1]=='`':cut-=1
    if cut==0:n.fail('REFERENCE_LIMIT')
    yield pending[:cut],line_start,False;pending=pending[cut:];line_start=False
  if not raw:break
 if pending:yield pending,line_start,True

def literal_spans(app,folder,c,name):
 c.execute('DELETE FROM literals WHERE document=?',(name,))
 offset=0;fence=None;block=None;inline=None;last_check=0;token_carry='';indented=False
 def save(start,end):
  if end>start:c.execute('INSERT INTO literals VALUES(?,?,?)',(name,start,end))
 with open_file(folder/'sources',name) as source:
  for text,line_start,line_end in text_windows(source):
   if time.monotonic()-last_check>=.05:check(app,folder);last_check=time.monotonic()
   if line_start:indented=text.startswith(('    ','\t')) and fence is None and block is None and inline is None
   marker=re.match(r'^ {0,3}(`{3,}|~{3,})',text) if line_start else None
   if fence:
    if marker and marker[1][0]==fence[0][0] and len(marker[1])>=len(fence[0]):save(fence[1],offset+len(text));fence=None
   elif marker and block is None and inline is None:fence=(marker[1],offset)
   elif indented:save(offset,offset+len(text))
   else:
    token_text=token_carry+text;token_origin=offset-len(token_carry)
    for token in re.finditer(r'<!--|-->|</?(?:pre|code|script|style|textarea)\b[^>]*>|`+',token_text,re.I):
     value=token[0];start=token_origin+token.start();end=token_origin+token.end()
     if block:
      if value=='-->' and block[0]=='comment' or value.lower().startswith('</'+block[0]):save(block[1],end);block=None
     elif inline:
      if value==inline[0]:save(inline[1],end);inline=None
     elif value=='<!--':block=('comment',start)
     elif re.match(r'<(?:pre|code|script|style|textarea)\b',value,re.I):block=(re.match(r'<(\w+)',value)[1].lower(),start)
     elif value.startswith('`'):inline=(value,start)
   token_carry=''
   if block and block[0]=='comment':token_carry=text[-2:]
   else:
    opening=text.rfind('<')
    if opening>=0 and '>' not in text[opening:] and len(text)-opening<=256:token_carry=text[opening:]
   offset+=len(text)
 if fence:save(fence[1],offset)
 if block:save(block[1],offset)
 # An unmatched inline delimiter is literal text under CommonMark.


def note_grade(folder,c,root,name,folders):
 """Record and return one note's effective grade, from its snapshot's front matter (first 64 KiB only)."""
 front,warning=g.read_head(folder/'sources'/name)
 value=g.effective(folders,Path(root)/name,front)
 c.execute('INSERT OR REPLACE INTO grades VALUES(?,?,?,?)',(name,value['grade'],value['source'],warning or ''))
 return value['grade']

def analyze(app,folder,c,row,root=None,folders=None):
 from markdown_it import MarkdownIt
 from html.parser import HTMLParser
 name=row['path'];snippet='';tail='';buffer='';carry='';last_check=0;offset=0;html_continuation=False
 # A 1등급 note is still read for its references (a copy must keep its attachments),
 # but its headings and text are never kept: nothing can link to it or quote it.
 secret=root is not None and note_grade(folder,c,root,name,folders or {})==1
 c.execute('DELETE FROM refs WHERE document=?',(name,));c.execute('DELETE FROM headings WHERE document=?',(name,))
 literal_spans(app,folder,c,name)
 spans=iter(c.execute('SELECT start,end FROM literals WHERE document=? ORDER BY start',(name,)));span=next(spans,None)
 parser=MarkdownIt('commonmark')
 def emit(value):
  nonlocal carry,html_continuation
  original=carry+value
  combined=('<div>\n' if html_continuation else '')+original
  # The filesystem path contract bounds local references. Never silently lose
  # a destination larger than the carry window at a streaming boundary. A wiki link
  # never holds a line break or a lone ']', a destination never a line break, and an
  # inline data: image is no local reference: such an opener was never one to cut
  # (converted notes keep typos like "[[10공수01-01]").
  for opener,closer,ends in (('](',')','\n'),('[[',']]','\n]')):
   at=combined.rfind(opener);rest=combined[at+len(opener):]
   if (at>=0 and closer not in rest and len(combined)-at>OVERLAP and not any(e in rest for e in ends)
       and not rest.lstrip('<').startswith('data:')):n.fail('REFERENCE_LIMIT')
  refs=set()
  class Assets(HTMLParser):
   def handle_starttag(self,tag,attrs):
    for key,value in attrs:
     if value and (tag=='img' and key=='src' or tag=='a' and key=='href'):refs.add(value)
  tokens=parser.parse(combined)
  html_continuation=bool(tokens and tokens[-1].type=='html_block' and tokens[-1].map and tokens[-1].map[1]>=len(combined.splitlines()) and not combined.endswith('\n\n'))
  for token in tokens:
   for child in token.children or ():
    if child.type=='image':refs.add(child.attrGet('src'))
    elif child.type=='link_open':refs.add(child.attrGet('href'))
    elif child.type=='html_inline':Assets().feed(child.content)
   if token.type=='html_block':Assets().feed(token.content)
  refs.update(re.findall(r'^\s*\[[^\]\n]+\]:\s*<?([^\s>]+)>?',combined,re.M))
  for reference in refs:
   if reference:c.execute('INSERT OR IGNORE INTO refs(document,reference,syntax) VALUES(?,?,?)',(name,reference,'standard'))
  for hit in re.finditer(r'(?<!\\)\[\[([^\]\n]+)\]\]',combined):
   reference=hit[1].split('|',1)[0].split('#',1)[0]
   c.execute('INSERT OR IGNORE INTO refs(document,reference,syntax) VALUES(?,?,?)',(name,reference,'wiki'))
  carry=original[-OVERLAP:]
 with open_file(folder/'sources',name) as source:
  for text,start,end in text_windows(source):
   if time.monotonic()-last_check>=.05:check(app,folder);last_check=time.monotonic()
   # Converted notes keep stray NUL characters in table cells: ordinary text here, not a failure.
   if not secret:
    if len(snippet)<4000:snippet=(snippet+text)[:4000]
    tail=(tail+text)[-2000:]
   visible=text;limit=offset+len(text);pieces=[];cursor=0
   while span and span['end']<=offset:span=next(spans,None)
   while span and span['start']<limit:
    left=max(0,span['start']-offset);right=min(len(text),span['end']-offset)
    pieces.append(text[cursor:left]);pieces.append(''.join('\n' if ch=='\n' else ' ' for ch in text[left:right]));cursor=right
    if span['end']<=limit:span=next(spans,None)
    else:break
   if pieces:visible=''.join(pieces)+text[cursor:]
   if start and not secret:
    match=re.match(r'^#{1,6}\s+(.+)',visible)
    if match and match[1].strip() not in n.CONVERTER_HEADINGS:c.execute('INSERT OR IGNORE INTO headings VALUES(?,?)',(name,match[1].strip()[:240]))
   buffer+=visible;offset=limit
   if len(buffer)>=WINDOW:emit(buffer);buffer=''
 if buffer:emit(buffer)
 c.execute('INSERT OR REPLACE INTO documents VALUES(?,?,?,?,?,?)',(name,posixpath.dirname(name),snippet,row['bytes'],row['analyzed'],tail))


def resolve_refs(app,folder,c,options,root=None):
 from urllib.parse import unquote,urlsplit
 policy={'kind':'structure','save_mode':'copy','skip_external_assets':options['skip_external_assets']}
 known={r[0] for r in c.execute('SELECT path FROM files')};md={p for p in known if PurePosixPath(p).suffix.lower() in ('.md','.markdown')}
 stems={}
 for path in md:stems.setdefault(PurePosixPath(path).stem,[]).append(path)
 c.execute('CREATE TABLE IF NOT EXISTS unresolved(document TEXT,reference TEXT,reason TEXT,kind TEXT,PRIMARY KEY(document,reference))')
 c.execute('DELETE FROM unresolved');c.execute('DELETE FROM exclusions');c.execute('DELETE FROM links')
 normalized={}
 for path in known:normalized.setdefault(unicodedata.normalize('NFC',path),[]).append(path)
 normalized_md={unicodedata.normalize('NFC',p) for p in md}
 def canonical(target):
  if target in known:return target
  found=normalized.get(unicodedata.normalize('NFC',target),[])
  if len(found)>1:n.fail('REFERENCE_AMBIGUOUS')
  return found[0] if found else target
 def missing(name,reference,kind='markdown'):
  c.execute('INSERT OR IGNORE INTO unresolved VALUES(?,?,?,?)',(name,reference,'TARGET_NOT_FOUND_IN_SELECTED_SCOPE',kind))
 # Converted notes keep links to images never copied with them, and vault-root wiki paths ("[[_assets/…]]").
 # When nothing is at the path the link is reported like a missing wiki link and kept as written; anything
 # that is there but was not inventoried (a case-different spelling) still stops the scan.
 def absent(*paths):
  return root is not None and not any(os.path.lexists(Path(root)/p) or unicodedata.normalize('NFC',p) in normalized for p in paths)
 def kind(path):return 'markdown' if PurePosixPath(path).suffix.lower() in ('','.md','.markdown') else 'attachment'
 def plain_path(reference):
  parts=reference.split('/')
  return '\\' not in reference and ':' not in reference and not reference.startswith('/') and all(x not in ('','.','..') for x in parts)
 for row in c.execute('SELECT document,reference,syntax FROM refs'):
  check(app,folder,'linking');name,reference,syntax=row;omitted=[]
  if syntax=='standard':
   try:target=n.asset_target(name,reference,policy,omitted)
   except ValueError as exc:
    # A link written as a full path on this Mac ("/Users/…") is not a note-relative path. This scan only adds
    # links, so with "외부 첨부 제외하고 계속" on it is left as written and listed instead of stopping the scan.
    # A backslash or a control character in a path is still refused.
    decoded=unquote(urlsplit(reference).path)
    if not (options['skip_external_assets'] and str(exc)=='MD_BATCH_ASSET_PATH_INVALID' and decoded.startswith('/') and '\\' not in decoded and not any(ord(ch)<32 for ch in decoded)):raise
    suffix=PurePosixPath(decoded).suffix.lower()
    omitted.append({'reference':reference,'reason':'ABSOLUTE_PATH','kind':'markdown' if suffix in ('.md','.markdown') else 'attachment' if suffix else 'unknown'});target=None
  elif reference.startswith(('./','../')):
   target=n.asset_target(name,reference,policy,omitted)
   if target and not PurePosixPath(target).suffix:target+='.md'
  else:
   target=n.resolve_wiki(name,reference,md,stems)
   if target is None and PurePosixPath(reference).suffix.lower() not in ('','.md','.markdown'):
    possible=[p for p in known if p==reference or ('/' not in reference and PurePosixPath(p).name==reference)]
    if len(possible)==1:target=possible[0]
   if target is None:
    normalized_target=n.resolve_wiki(unicodedata.normalize('NFC',name),unicodedata.normalize('NFC',reference),normalized_md)
    if normalized_target is not None:target=canonical(normalized_target)
   if target is None:
    base=reference.removesuffix('.md').removesuffix('.markdown')
    normalized_matches=[p for p in md if unicodedata.normalize('NFC',PurePosixPath(p).stem)==unicodedata.normalize('NFC',base)] if '/' not in base else []
    if len(normalized_matches)>1:n.fail('REFERENCE_AMBIGUOUS')
    if normalized_matches:target=normalized_matches[0]
    elif '/' not in reference and '\\' not in reference and ':' not in reference and reference not in ('.','..'):
     missing(name,reference)
    elif plain_path(reference) and absent(*(q+e for q in (reference,posixpath.join(posixpath.dirname(name),reference)) for e in ('','.md'))):
     missing(name,reference,kind(reference))
    # "[[폴더/]]" names a folder, never a note: left as written and listed instead of stopping the scan.
    elif reference.endswith('/') and plain_path(reference.rstrip('/')):
     omitted.append({'reference':reference,'reason':'FOLDER_LINK','kind':'unknown'})
    else:n.fail('REFERENCE_OUTSIDE_ANALYZED_SCOPE')
  for item in omitted:c.execute('INSERT OR IGNORE INTO exclusions VALUES(?,?,?,?)',(name,item['reference'],item['reason'],item['kind']))
  if target:
   target=canonical(target)
   if target not in known:
    if not absent(target):n.fail('REFERENCE_OUTSIDE_ANALYZED_SCOPE')
    missing(name,reference,kind(target));continue
   c.execute('UPDATE files SET included=1 WHERE path=?',(target,))
   if target in md:c.execute('INSERT OR IGNORE INTO links VALUES(?,?)',(name,target))
 c.commit()

def build_candidates(app,folder,c,options,root=None,folders=None):
 c.execute('DELETE FROM candidates');c.execute('DELETE FROM additions');ordinal=0
 c.execute('DELETE FROM candidate_grades');c.execute('DELETE FROM grade_excluded');c.execute('DELETE FROM grade_violations')
 root=root or options.get('dependency_root') or options['root'];folders=folders or {}
 # Every note has a grade before any link is planned; a missing one (an older scan) is read now.
 for (path,) in c.execute('SELECT path FROM documents WHERE path NOT IN (SELECT path FROM grades)').fetchall():note_grade(folder,c,root,path,folders)
 grade={r[0]:r[1] for r in c.execute('SELECT path,grade FROM grades')}
 def allowed(source,target,source_grade=None):
  sg=grade.get(source,g.DEFAULT) if source_grade is None else source_grade;tg=grade.get(target,g.DEFAULT);rule=g.link_rule(sg,tg)
  if rule:c.execute('INSERT INTO grade_excluded VALUES(?,?,?,?,?)',(source,target,sg,tg,rule))
  return rule is None
 for document,target in c.execute('SELECT document,target FROM links').fetchall():
  sg,tg=grade.get(document),grade.get(target)
  # Existing links stay as they are; only the ones that break the rule are counted. A 1등급 note's own links point to less sensitive notes.
  if sg is None or tg is None or sg==1:continue
  rule=g.link_rule(sg,tg)
  if rule:c.execute('INSERT INTO grade_violations VALUES(?,?,?,?,?)',(document,target,sg,tg,rule))
 # A template heading most notes of a folder share ("## 메모"), or 20+ notes
 # share, is not evidence of a relation; it would link every such pair.
 c.execute('CREATE TEMP TABLE IF NOT EXISTS common_headings(parent TEXT,heading TEXT,PRIMARY KEY(parent,heading))');c.execute('DELETE FROM common_headings')
 c.execute('WITH sizes AS (SELECT parent,COUNT(*) n FROM documents WHERE analyzed=1 GROUP BY parent),counts AS (SELECT d.parent,h.heading,COUNT(*) n FROM headings h JOIN documents d ON d.path=h.document WHERE d.analyzed=1 GROUP BY d.parent,h.heading) INSERT INTO common_headings SELECT counts.parent,counts.heading FROM counts JOIN sizes ON sizes.parent=counts.parent WHERE counts.n>=3 AND (counts.n*2>=sizes.n OR counts.n>=20)')
 documents=[dict(r) for r in c.execute('SELECT path,parent FROM documents WHERE analyzed=1 ORDER BY path')]
 for row in documents:
  check(app,folder,'planning',ordinal,len(documents));path=row['path'];parent=row['parent']
  if grade.get(path,g.DEFAULT)==1:continue
  targets={r[0] for r in c.execute('SELECT d.path FROM headings a JOIN headings b ON b.heading=a.heading JOIN documents d ON d.path=b.document WHERE a.document=? AND d.parent=? AND d.path!=? AND d.analyzed=1 AND NOT EXISTS(SELECT 1 FROM common_headings x WHERE x.parent=? AND x.heading=a.heading)',(path,parent,path,parent))}
  targets.update(r[0] for r in c.execute('SELECT l.document FROM links l JOIN documents d ON d.path=l.document WHERE l.target=? AND d.parent=? AND d.analyzed=1',(path,parent)))
  if options['parent_guidance'] and parent:
   upper=posixpath.dirname(parent)
   targets.update(r[0] for r in c.execute('SELECT path FROM documents WHERE parent=? AND analyzed=1',(upper,)) if PurePosixPath(r[0]).stem.casefold() in ('readme','index','안내','목차'))
  outgoing={r[0] for r in c.execute('SELECT target FROM links WHERE document=?',(path,))}
  for target in sorted(targets-outgoing-{path}):
   check(app,folder)
   if any(x in target for x in '[]|#\n\r'):continue
   if not allowed(path,target):continue
   identity=n.digest(n.encoded([path,target]))[:32];ordinal+=1
   shared=[r[0] for r in c.execute('SELECT a.heading FROM headings a JOIN headings b ON b.heading=a.heading WHERE a.document=? AND b.document=? AND NOT EXISTS(SELECT 1 FROM common_headings x WHERE x.parent=? AND x.heading=a.heading) ORDER BY a.heading',(path,target,parent))]
   reciprocal=c.execute('SELECT 1 FROM links WHERE document=? AND target=?',(target,path)).fetchone() is not None
   reason='parent_guidance' if posixpath.dirname(target)!=parent else 'existing_link' if reciprocal else 'same_folder_heading'
   c.execute('INSERT INTO candidates VALUES(?,?,?,?,?,?)',(identity,path,reason,json.dumps(shared[:10]),0,ordinal))
   c.execute('INSERT INTO candidate_grades VALUES(?,?,?)',(identity,grade.get(path,g.DEFAULT),grade.get(target,g.DEFAULT)))
   c.execute('INSERT INTO additions VALUES(?,?,?)',(identity,0,'\n\n- [['+str(PurePosixPath(target).with_suffix(''))+']]\n'))
  c.commit()
 if options['parent_guidance']:
  groups={}
  for row in documents:
   if row['parent']:groups.setdefault(str(PurePosixPath(row['parent']).parent/'안내.md'),[]).append(row['path'])
  for guide,members in sorted(groups.items()):
   if c.execute('SELECT 1 FROM files WHERE path=?',(guide,)).fetchone():continue
   # A new guide note takes its folder's grade and lists only notes it may link to.
   guide_grade=g.effective(folders,Path(root)/guide)['grade'];members=[m for m in members if allowed(guide,m,guide_grade)]
   if not members or guide_grade==1:continue
   identity=n.digest(guide.encode())[:32];ordinal+=1
   c.execute('INSERT INTO candidate_grades VALUES(?,?,?)',(identity,guide_grade,min(grade.get(m,g.DEFAULT) for m in members)))
   c.execute('INSERT INTO candidates VALUES(?,?,?,?,?,?)',(identity,guide,'parent_guidance_new','[]',1,ordinal))
   c.execute('INSERT INTO additions VALUES(?,?,?)',(identity,0,'# 하위 폴더 노트 안내\n\n'))
   for i,path in enumerate(members,1):c.execute('INSERT INTO additions VALUES(?,?,?)',(identity,i,'- [['+str(PurePosixPath(path).with_suffix(''))+']]\n'))
 c.commit()
 build_repairs(app,folder,c,options,root,grade,folders,ordinal)

REPAIR_TABLE='CREATE TABLE IF NOT EXISTS repairs(candidate TEXT,sequence INTEGER,reference TEXT,written TEXT,replacement TEXT,count INTEGER,PRIMARY KEY(candidate,sequence))'

def has_repairs(c):return c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='repairs'").fetchone() is not None

def destination(written,new,angled):
 """The new destination in the note's own spelling: percent-encoded stays encoded, a bare one never gains a space."""
 from .link_paths import destination as link_destination
 if '%' in written or any(ch in new for ch in '<>\n') or not angled and any(ch in new for ch in ' ()'):return link_destination(new,safe='/')
 return new

def merged(literals):
 out=[]
 for a,b in sorted(literals):
  if out and a<=out[-1][1]:out[-1][1]=max(out[-1][1],b)
  else:out.append([a,b])
 return out

def repair_spans(text,items,literals):
 """Destinations of Markdown links/images written exactly as `written`, outside code; (start,end,replacement)."""
 import bisect
 code=merged(literals);starts=[a for a,_ in code];spans=[]
 for written,new in items:
  for m in re.finditer(r'\]\((<?)'+re.escape(written)+r'(>?)(?=[)\s])',text):
   start=m.start()+2+len(m[1]);i=bisect.bisect_right(starts,start)-1
   if bool(m[1])!=bool(m[2]) or i>=0 and start<code[i][1]:continue
   spans.append((start,start+len(written),destination(written,new,bool(m[1]))))
 spans.sort();chosen=[];end=-1
 for a,b,r in spans:
  if a>=end:chosen.append((a,b,r));end=b
 return chosen

def repair_note(raw,items,literals):
 """The note with its broken image links pointed at the found files; a BOM stays. Literal offsets follow utf-8-sig."""
 text=raw.decode('utf-8-sig');spans=repair_spans(text,items,literals)
 for a,b,r in reversed(spans):text=text[:a]+r+text[b:]
 return ('\ufeff' if raw.startswith(codecs.BOM_UTF8) else '')+text,len(spans)

def note_repairs(c,candidate):
 return [(r['written'],r['replacement'],r['count']) for r in c.execute('SELECT written,replacement,count FROM repairs WHERE candidate=? ORDER BY sequence',(candidate,))]

def repaired_text(c,folder,path,candidate):
 """Snapshot bytes (pinned by the scan's sha256) with the candidate's link fixes; every planned fix must still apply."""
 row=c.execute('SELECT sha256 FROM files WHERE path=?',(path,)).fetchone()
 with open_file(folder/'sources',path) as handle:raw=handle.read()
 if row is None or hashlib.sha256(raw).hexdigest()!=row['sha256']:n.fail('PREVIEW_CHANGED')
 items=note_repairs(c,candidate);literals=[(r[0],r[1]) for r in c.execute('SELECT start,end FROM literals WHERE document=?',(path,))]
 text,count=repair_note(raw,[(w,r) for w,r,_ in items],literals)
 if count!=sum(k for _,_,k in items):n.fail('SOURCE_CHANGED')
 return text

REPAIR_NOTE_LIMIT=64*1024*1024

def build_repairs(app,folder,c,options,root,grade,folders,ordinal):
 """Broken attachment links whose file sits in a folder of that name right next to the note.

 Converted notes moved up a level keep the old folder in front ("옛폴더/노트.parser.assets/그림.png"
 while "노트.parser.assets/그림.png" is beside the note). Nothing is guessed: that file beside the note,
 no query or fragment to lose, a grade the note may link to, a note small enough to rewrite whole, and
 the link written in the note outside code. Everything else stays a reported, unchanged link.
 """
 from urllib.parse import unquote,urlsplit
 c.execute(REPAIR_TABLE);c.execute('DELETE FROM repairs')
 NFC=lambda s:unicodedata.normalize('NFC',s)
 files={NFC(r['path']):r['path'] for r in c.execute('SELECT path FROM files WHERE included=1')}
 size={r['path']:r['bytes'] for r in c.execute('SELECT path,bytes FROM files')}
 found={}
 rows=c.execute("SELECT u.document,u.reference FROM unresolved u JOIN documents d ON d.path=u.document WHERE u.kind='attachment' AND d.analyzed=1 ORDER BY u.document,u.reference").fetchall()
 for index,(document,reference) in enumerate(rows):
  if index%500==0:check(app,folder,'planning',index,len(rows))
  if grade.get(document,g.DEFAULT)==1 or (size.get(document) or 0)>REPAIR_NOTE_LIMIT:continue
  parts=urlsplit(reference)
  if parts.query or parts.fragment:continue
  try:target=n.asset_target(document,reference,{'kind':'structure','save_mode':'copy','skip_external_assets':True},[])
  except ValueError:continue
  if not target:continue
  name=posixpath.basename(posixpath.dirname(target))
  if not name:continue
  new=files.get(NFC(posixpath.join(posixpath.dirname(document),name,posixpath.basename(target))))
  if new is None or NFC(new)==NFC(target):continue
  if g.link_rule(grade.get(document,g.DEFAULT),g.effective(folders,Path(root)/new)['grade']):continue
  found.setdefault(document,[]).append((reference,posixpath.relpath(new,posixpath.dirname(document) or '.')))
 for document,pairs in sorted(found.items()):
  check(app,folder)
  with open_file(folder/'sources',document) as handle:raw=handle.read()
  text=raw.decode('utf-8-sig');literals=[(r[0],r[1]) for r in c.execute('SELECT start,end FROM literals WHERE document=?',(document,))]
  # The stored reference is the parser's normalized form; the note may spell the same destination several ways
  # (%20 or a space inside <…>, NFC or NFD). Every spelling actually written that decodes to it is fixed as written.
  spellings={}
  for m in re.finditer(r'\]\(<([^<>\n]+)>|\]\(([^\s()<>]+)',text):
   written=m[1] or m[2];spellings.setdefault(NFC(unquote(written)),set()).add(written)
  items=[];seen=set()
  for reference,new in pairs:
   for written in sorted(spellings.get(NFC(unquote(reference)),())):
    if written in seen:continue
    count=len(repair_spans(text,[(written,new)],literals))
    if count:items.append((reference,written,new,count));seen.add(written)
  if not items:continue
  identity=n.digest(n.encoded(['image_link_repair',document]))[:32];ordinal+=1
  c.execute('INSERT INTO candidates VALUES(?,?,?,?,?,?)',(identity,document,'image_link_repair',json.dumps([unquote(w)+' → '+r for _,w,r,_ in items[:10]],ensure_ascii=False),0,ordinal))
  c.execute('INSERT INTO candidate_grades VALUES(?,?,?)',(identity,grade.get(document,g.DEFAULT),grade.get(document,g.DEFAULT)))
  for sequence,(reference,written,new,count) in enumerate(items):c.execute('INSERT INTO repairs VALUES(?,?,?,?,?,?)',(identity,sequence,reference,written,new,count))
 c.commit()
 return ordinal

def validate_tree(root,options,c):
 actual_files=set();actual_dirs=set();analysis=Path(options['root'])
 for directory,dirs,files in os.walk(analysis,followlinks=False):
  for name in dirs+files:
   if (Path(directory)/name).is_symlink():n.fail('SOURCE_CHANGED')
  rel=Path(directory).relative_to(root).as_posix()
  if rel!='.':actual_dirs.add(rel)
  actual_files.update((Path(directory)/name).relative_to(root).as_posix() for name in files)
 expected_files={r[0] for r in c.execute('SELECT path FROM files') if (root/r[0]).is_relative_to(analysis)}
 expected_dirs={r[0] for r in c.execute('SELECT path FROM directories')}
 if actual_files!=expected_files or actual_dirs!=expected_dirs:n.fail('SOURCE_CHANGED')
 for row in c.execute('SELECT path,identity FROM directories'):
  if stamp((root/row['path']).stat())[:2]!=json.loads(row['identity']):n.fail('SOURCE_CHANGED')


GRADE_TABLES='''CREATE TABLE IF NOT EXISTS grades(path TEXT PRIMARY KEY,grade INTEGER,source TEXT,warning TEXT);CREATE TABLE IF NOT EXISTS candidate_grades(candidate TEXT PRIMARY KEY,grade INTEGER,target_grade INTEGER);CREATE TABLE IF NOT EXISTS grade_excluded(source TEXT,target TEXT,source_grade INTEGER,target_grade INTEGER,reason TEXT);CREATE TABLE IF NOT EXISTS grade_violations(document TEXT,target TEXT,source_grade INTEGER,target_grade INTEGER,reason TEXT);'''

def grade_setup(app,c,root):
 """The folder grades a scan uses are pinned once, so a resumed scan plans with the same ones."""
 c.executescript(GRADE_TABLES)
 if not c.execute("SELECT 1 FROM meta WHERE key='folder_grades'").fetchone():
  c.execute("INSERT INTO meta VALUES('folder_grades',?)",(json.dumps(g.relevant(g.read(app.root),root),sort_keys=True),));c.commit()
 return json.loads(c.execute("SELECT value FROM meta WHERE key='folder_grades'").fetchone()[0])

def grades_current(app,folder,record):
 """Links planned under other folder grades are never applied; the user looks again first."""
 with db(folder) as c:
  pinned=c.execute("SELECT value FROM meta WHERE key='folder_grades'").fetchone() if graded(c) else None
 if pinned is None:n.fail('GRADES_RESCAN_REQUIRED')
 if json.loads(pinned[0])!=g.relevant(g.read(app.root),record['source_root']):n.fail('GRADES_CHANGED')

def finish_ready(folder,total):
 with db(folder,'control.sqlite') as c:
  changed=c.execute("UPDATE control SET state='completed',phase='ready',processed=?,total=?,error='' WHERE id=1 AND cancel=0",(total,total))
  if changed.rowcount!=1:n.fail('CANCELLED')


def scan(app,folder,value):
 options=json.loads(value['options']);root=Path(options.get('dependency_root') or options['root'])
 if stamp(root.stat())[:2]!=json.loads(value['root_identity']):n.fail('ROOT_CHANGED')
 if (folder/'preview.json').exists():
  record=json.loads(n.read_file(folder,'preview.json',1024*1024))
  if sha_file(folder/'scan.sqlite')!=record['database_sha256']:n.fail('PREVIEW_CHANGED')
  with db(folder) as c:
   validate_tree(root,options,c)
   for row in c.execute('SELECT path,identity FROM files WHERE included=1'):
    if stamp((root/row['path']).stat(follow_symlinks=False))!=json.loads(row['identity']):n.fail('SOURCE_CHANGED')
  with app.lock:
   check(app,folder);finish_ready(folder,value['total'])
  return
 inventory(app,folder,root,options)
 with db(folder) as c:
  folders=grade_setup(app,c,root)
  while True:
   total=c.execute('SELECT COUNT(*) FROM files WHERE included=1').fetchone()[0]
   for index,row in enumerate(c.execute('SELECT * FROM files WHERE included=1 ORDER BY path').fetchall()):
    check(app,folder,'reading',index,total)
    if row['complete']:
     if stamp((root/row['path']).stat(follow_symlinks=False))!=json.loads(row['identity']):n.fail('SOURCE_CHANGED')
     if row['markdown']:
      if sha_file(folder/'sources'/row['path'])!=row['sha256']:n.fail('PREVIEW_CHANGED')
     elif fingerprint(app,folder,root,row,index,total)!=row['sha256']:n.fail('SOURCE_CHANGED')
     continue
    checksum=snapshot(app,folder,root,row,index,total) if row['markdown'] else fingerprint(app,folder,root,row,index,total)
    if row['markdown']:analyze(app,folder,c,row,root,folders)
    c.execute('UPDATE files SET sha256=?,complete=1 WHERE path=?',(checksum,row['path']));c.commit()
   resolve_refs(app,folder,c,options,root)
   if not c.execute('SELECT 1 FROM files WHERE included=1 AND complete=0').fetchone():break
  validate_tree(root,options,c)
  build_candidates(app,folder,c,options,root,folders)
  count=c.execute('SELECT COUNT(*) FROM documents WHERE analyzed=1').fetchone()[0]
  bytecount=c.execute('SELECT COALESCE(SUM(bytes),0) FROM files WHERE analyzed=1 AND markdown=1').fetchone()[0]
  c.execute('PRAGMA wal_checkpoint(TRUNCATE)');c.commit()
 record={'preview_id':folder.name,'streaming_structure':True,'kind':'structure','source_root':str(root),'options':options,'database_sha256':sha_file(folder/'scan.sqlite'),'coverage':{'total_documents':count,'analyzed_documents':count,'skipped_documents':0,'read_bytes':bytecount,'bounded_read_bytes':CHUNK}}
 n.write(folder,'preview.json',n.encoded(record))
 with app.lock:
  check(app,folder)
  finish_ready(folder,total)

REASONS=('same_folder_heading','existing_link','parent_guidance','parent_guidance_new','image_link_repair','ai_suggestion')

def selection(c,body):
 ids=body.get('selected_ids');omitted=body.get('excluded_ids',[]);reasons=body.get('excluded_reasons',[])
 if not isinstance(reasons,list) or any(r not in REASONS for r in reasons) or len(set(reasons))!=len(reasons) or reasons and ids!=['*']:n.fail('SELECTION_INVALID')
 if not isinstance(ids,list) or not ids or any(not isinstance(i,str) for i in ids) or len(set(ids))!=len(ids):n.fail('SELECTION_INVALID')
 if not isinstance(omitted,list) or any(not isinstance(i,str) for i in omitted) or len(set(omitted))!=len(omitted):n.fail('SELECTION_INVALID')
 for identity in (omitted if ids==['*'] else ids):
  if not c.execute('SELECT 1 FROM candidates WHERE id=?',(identity,)).fetchone():n.fail('SELECTION_INVALID')
 if ids!=['*'] and omitted:n.fail('SELECTION_INVALID')
 return ids,set(omitted),set(reasons)

# "All except" may also leave out whole evidence kinds, so a large folder never needs thousands of excluded ids.
def chosen(row,ids,omitted,reasons=()):return row['id'] not in omitted and row['reason'] not in reasons if ids==['*'] else row['id'] in ids

def review(app,body):
 folder,record=load_record(app,body)
 with db(folder) as c:
  ids,omitted,reasons=selection(c,body);count=sum(chosen(r,ids,omitted,reasons) for r in c.execute('SELECT id,reason FROM candidates'))
  fp=n.digest(n.encoded({'preview':body['fingerprint'],'selected':sorted(ids),'excluded':sorted(omitted),**({'excluded_reasons':sorted(reasons)} if reasons else {})}))
  return {'preview_id':folder.name,'selection_fingerprint':fp,'candidates':[r for r in candidates(c) if chosen(r,ids,omitted,reasons)],'selected_candidate_count':count,'candidate_count':c.execute('SELECT COUNT(*) FROM candidates').fetchone()[0],'documents':c.execute('SELECT COUNT(*) FROM files WHERE included=1 AND markdown=1').fetchone()[0],'file_count':c.execute('SELECT COUNT(*) FROM files WHERE included=1').fetchone()[0],'source_preserved':True,'full_folder_copy':True,'save_mode':'copy','supporting_documents':[],'reference_warnings':[],**unresolved_fields(c),'excluded_assets':excluded(c,100),'excluded_asset_count':c.execute('SELECT COUNT(*) FROM exclusions').fetchone()[0],'skip_external_assets':record['options']['skip_external_assets']}

def copy(app,folder,value):
 from . import structure_copy
 body=json.loads(value['apply_body']);folder,record=load_record(app,body);grades_current(app,folder,record);reviewed=review(app,body)
 if body.get('selection_fingerprint')!=reviewed['selection_fingerprint']:n.fail('SELECTION_STALE')
 with db(folder) as c:
  validate_tree(Path(record['source_root']),record['options'],c)
  ids,omitted,reasons=selection(c,body)
  fixes={r['path']:r['id'] for r in c.execute("SELECT id,path,reason FROM candidates WHERE reason='image_link_repair'").fetchall() if chosen(r,ids,omitted,reasons)}
  if fixes and not has_repairs(c):n.fail('SELECTION_INVALID')
  def rewrites(name):return repaired_text(c,folder,name,fixes[name]).encode() if name in fixes else None
  def directories():
   for row in c.execute('SELECT path FROM directories ORDER BY path'):yield row[0]
  def files():
   for r in c.execute('SELECT * FROM files WHERE included=1 ORDER BY path'):
    item={'name':r['path'],'sha256':r['sha256'],'bytes':r['bytes'],'identity':json.loads(r['identity'])}
    if r['path'] in fixes:item['rewrite_sha256']=hashlib.sha256(rewrites(r['path'])).hexdigest()
    yield item
   for r in c.execute('SELECT * FROM candidates WHERE generated=1 ORDER BY ordinal'):
    if chosen(r,ids,omitted,reasons):yield {'name':r['path'],'sha256':None,'bytes':0,'generated':True}
  def additions(name):
   for r in c.execute('SELECT c.id,c.reason,a.content FROM candidates c JOIN additions a ON a.candidate=c.id WHERE c.path=? ORDER BY c.ordinal,a.sequence',(name,)):
    if chosen(r,ids,omitted,reasons):yield r['content'].encode()
  def exclusions():
   for r in c.execute('SELECT * FROM exclusions ORDER BY document,reference'):yield dict(r)
  def unresolved():
   for r in c.execute('SELECT * FROM unresolved ORDER BY document,reference'):yield dict(r)
  def checkpoint(phase,processed,total):
   if phase=='committing':validate_tree(Path(record['source_root']),record['options'],c)
   check(app,folder,phase,processed,total)
  result=structure_copy.apply(folder,Path(record['source_root']),Path(body['output_root']),files=files,directories=directories,additions=additions,selection_fingerprint=reviewed['selection_fingerprint'],excluded=exclusions,unresolved=unresolved,checkpoint=checkpoint,rewrites=rewrites)
 control(folder,state='completed',phase='completed',result=json.dumps(result),error='')

def transaction_pending(folder):
 from . import note_path_transaction as tx
 if not (folder/'transaction.json').exists():return False
 # Settled only when the final result record exists (or it was rolled back); a completed
 # receipt without it means the original already changed and the finish must be resumed.
 return not (folder/'completed.json').exists() and tx.receipt(folder,'transaction-rolled-back.json','rolled_back') is None

def backup_base(app):
 from . import note_path_transaction as tx
 return tx.backup_root(app)

def replace_plan(app,folder,source,c,value,fp,create_backup):
 """Once per apply: a whole-tree pin that must equal the scanned files, and the backup folder.

 A resumed apply reuses both; the source must still equal the pinned tree.
 """
 from . import note_path_transaction as tx
 if (folder/'replace-plan.json').exists():
  plan=tx.read_json(folder,'replace-plan.json')
  if plan['selection_fingerprint']!=fp or plan['create_backup']!=create_backup:n.fail('SELECTION_STALE')
  if tx.identity(Path(plan['backup']).stat())!=plan['backup_identity']:n.fail('OUTPUT_CHANGED')
  return plan
 check(app,folder,'preparing')
 manifest=tx.snapshot(source,tx.app_linked_files(app))
 if manifest['root_identity']!=json.loads(value['root_identity']):n.fail('ROOT_CHANGED')
 # The pinned tree must be exactly the scanned one: same files, same stamps, same scanned bytes.
 files={r['path']:r for r in c.execute('SELECT path,identity,sha256,complete FROM files')}
 if set(files)!=set(manifest['files']):n.fail('SOURCE_CHANGED')
 for name,pin in manifest['files'].items():
  row=files[name]
  if pin['identity'][:5]!=json.loads(row['identity']) or row['complete'] and pin['sha256']!=row['sha256']:n.fail('SOURCE_CHANGED')
 for row in c.execute('SELECT path,identity FROM directories'):
  if manifest['directories'].get(row['path'],{}).get('identity')!=json.loads(row['identity']):n.fail('SOURCE_CHANGED')
 fd=directory_fd(source.parent)
 try:parent=tx.identity(os.fstat(fd))
 finally:os.close(fd)
 if create_backup:
  backup=tx.backup_folder(app,folder.name,source);tx.register_backup(backup,source)
 else:
  backup=folder/'replace-work'
  if backup.exists():
   fd=directory_fd(backup)
   try:
    if os.listdir(fd) or stat.S_IMODE(os.fstat(fd).st_mode)!=0o700:n.fail('OUTPUT_CHANGED')
   finally:os.close(fd)
  else:backup.mkdir(mode=0o700)
  if backup.stat().st_dev!=source.stat().st_dev:n.fail('BACKUP_VOLUME_MISMATCH')
 plan={'manifest':manifest,'backup':str(backup),'backup_identity':tx.identity(backup.stat()),'selection_fingerprint':fp,'create_backup':create_backup,'source_parent_identity':parent}
 tx.journal_write(folder,'replace-plan.json',plan)
 return plan

def replace_contents(c,source,manifest,ids,omitted,reasons,folder=None):
 """Selected notes become original bytes plus their links (and fixed image links); new guide notes are separate."""
 from . import note_path_transaction as tx
 contents={};extras={};links=0;fixed=0;originals={}
 known={unicodedata.normalize('NFC',p).casefold() for p in manifest['files']}
 for r in c.execute('SELECT id,path,reason,generated FROM candidates ORDER BY ordinal').fetchall():
  if not chosen(r,ids,omitted,reasons):continue
  addition=''.join(x[0] for x in c.execute('SELECT content FROM additions WHERE candidate=? ORDER BY sequence',(r['id'],)))
  if r['generated']:
   if r['path'] in extras or unicodedata.normalize('NFC',r['path']).casefold() in known:n.fail('NAME_COLLISION')
   links+=1;extras[r['path']]=addition.encode();continue
  if r['path'] not in contents:
   if r['path'] not in manifest['files']:n.fail('SOURCE_CHANGED')
   raw,pin=tx.file_bytes(source,r['path'])
   if pin!=manifest['files'][r['path']]:n.fail('SOURCE_CHANGED')
   # Strict UTF-8 keeps a BOM as U+FEFF, so the original bytes come back unchanged.
   contents[r['path']]=raw.decode('utf-8');originals[r['path']]=len(contents[r['path']])
  if r['reason']=='image_link_repair':
   # The scan snapshot equals these pinned bytes; links added above stay after the fixed original text.
   if folder is None or not has_repairs(c):n.fail('SELECTION_INVALID')
   contents[r['path']]=repaired_text(c,folder,r['path'],r['id'])+contents[r['path']][originals[r['path']]:]
   fixed+=sum(k for _,_,k in note_repairs(c,r['id']));continue
  links+=1;contents[r['path']]+=addition
 return contents,extras,links,fixed

def replace(app,folder,value):
 """Apply the reviewed links to the original folder through the recoverable tree transaction."""
 from . import note_path_transaction as tx
 body=json.loads(value['apply_body']);folder,record=load_record(app,body);source=Path(record['source_root'])
 if (folder/'transaction.json').exists():
  # Stopped after the transaction record: only the verified commit (or rollback from the list) remains.
  check(app,folder,'committing');return finish_replace(app,folder,tx.read_json(folder,'transaction.json'))
 grades_current(app,folder,record)
 reviewed=review(app,body);fp=reviewed['selection_fingerprint'];create_backup=body.get('create_backup',True)
 if body.get('selection_fingerprint')!=fp:n.fail('SELECTION_STALE')
 with db(folder) as c:
  validate_tree(source,record['options'],c)
  ids,omitted,reasons=selection(c,body)
  plan=replace_plan(app,folder,source,c,value,fp,create_backup)
  manifest=plan['manifest'];backup=Path(plan['backup']);tx.validate(source,manifest)
  contents,extras,links,fixed=replace_contents(c,source,manifest,ids,omitted,reasons,folder)
 if not contents and not extras:n.fail('SELECTION_INVALID')
 names={p:p for p in manifest['files']};directories={p:p for p in manifest['directories']}
 stage=backup/'staged-result'
 if stage.exists():
  # An earlier attempt stopped while staging; keep it aside in the private backup and stage again.
  tx.move_exclusive(stage,backup/('staged-incomplete-'+uuid.uuid4().hex),tx.identity(stage.stat()))
 staged=tx.stage_tree(source,stage,manifest,names,contents,directories,extras=extras,progress=lambda i,total:check(app,folder,'staging',i,total))
 check(app,folder,'verifying');tx.validate(source,manifest)
 txrecord={'preview_id':folder.name,'tree_manifest':manifest,'create_backup':create_backup,'root_identity':manifest['root_identity'],'rules':[],
  'sources':{p:{'sha256':manifest['files'][p]['sha256'],'identity':manifest['files'][p]['identity'][:5]} for p in contents},
  'result_documents':[{'id':n.digest(p.encode())[:32],'path':p} for p in [*contents,*extras]]}
 mapping=n.tree_mapping(folder,txrecord,backup/'original',source,stage,names,contents,True)
 source_parent=directory_fd(source.parent);backup_fd=directory_fd(backup)
 try:
  if tx.identity(os.fstat(source_parent))!=plan['source_parent_identity']:n.fail('ROOT_CHANGED')
  parents={'source_parent_identity':plan['source_parent_identity'],'backup_identity':tx.identity(os.fstat(backup_fd))}
 finally:os.close(source_parent);os.close(backup_fd)
 transaction={'schema':1,**parents,'preview_id':folder.name,'source_root':str(source),'backup_root':str(backup),
  'original_manifest':manifest,'staged_manifest':staged,'selection_fingerprint':fp,'create_backup':create_backup,
  'result':tx.replacement_result(txrecord,backup,source)|mapping|{'kind':'structure','link_count':links,'fixed_link_count':fixed,'new_documents':len(extras)}}
 tx.journal_write(backup,'operation.json',{'preview_id':folder.name,'source_root':str(source),'state_record':str(folder)})
 # From here a stop is never a cancel: the commit is finished or rolled back from the record.
 check(app,folder,'committing',0,1);tx.journal_write(folder,'transaction.json',transaction)
 finish_replace(app,folder,transaction)

def finish_replace(app,folder,transaction):
 from . import note_path_transaction as tx
 result=n.finalize_tree(folder,tx.finish(app,folder,transaction))
 control(folder,state='completed',phase='completed',processed=1,total=1,result=json.dumps(result),error='')

def worker(app,key,lock):
 folder=folder_for(app,key)
 try:
  value=control(folder)
  if value['apply_body'] and json.loads(value['apply_body']).get('save_mode')=='replace':replace(app,folder,value)
  elif value['apply_body']:copy(app,folder,value)
  else:scan(app,folder,value)
 except Exception as exc:
  code='NOTE_OPERATIONS_ENCODING_UNSUPPORTED' if isinstance(exc,UnicodeError) else str(exc) if isinstance(exc,ValueError) and re.fullmatch(r'[A-Z][A-Z0-9_]+',str(exc)) else 'NOTE_OPERATIONS_IO_ERROR'
  # A recorded original replacement is never "stale": only finishing or rolling back settles it.
  pending=transaction_pending(folder)
  control(folder,state='interrupted' if pending else 'cancelled' if code=='NOTE_OPERATIONS_CANCELLED' else 'interrupted' if code=='NOTE_OPERATIONS_DISK_SPACE_LOW' or isinstance(exc,OSError) and exc.errno==errno.ENOSPC else 'stale' if 'CHANGED' in code or 'STALE' in code else 'failed',error=code)
 finally:
  if lock is not None:os.close(lock)
  note_lock.release(app)
  # The lease is free now: copies this record no longer reads go to the bin (served app only, unless switched off).
  try:
   from . import queue_tidy
   queue_tidy.auto_records_later(app,[folder])
  except Exception:pass

def launch(app,key):
 threads=runtime(app)
 note_lock.acquire(app,'notes/structure-job')
 lock=None
 try:
  folder=folder_for(app,key)
  lock=os.open(folder/'worker.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:n.fail('BUSY')
  control(folder,state='running',cancel=0,error='')
  getattr(app,'structure_check_cache',{}).pop(str(folder),None)
  thread=threading.Thread(target=worker,args=(app,key,lock),daemon=True,name='structure-'+key);threads[key]=thread;thread.start()
 except Exception:
  if lock is not None:os.close(lock)
  note_lock.release(app);raise
 return status(app,key)

def operation(app,action,body):
 from .workspace_tools import _path,_keys
 runtime(app)
 if action=='notes/structure-start':
  _keys(body,{'root','dependency_root','recursive','parent_guidance','skip_external_assets'})
  options={**body,'recursive':body.get('recursive',True),'parent_guidance':body.get('parent_guidance',False),'skip_external_assets':body.get('skip_external_assets',False)}
  if any(type(options[k]) is not bool for k in ('recursive','parent_guidance','skip_external_assets')):n.fail('OPTIONS_INVALID')
  analysis=_path(app,options['root']);root=_path(app,options.get('dependency_root') or options['root'])
  try:analysis.relative_to(root)
  except ValueError:n.fail('DEPENDENCY_ROOT_NOT_ANCESTOR')
  if n._overlap(root,app.root):n.fail('OUTPUT_OVERLAP')
  options['root']=str(analysis);options['dependency_root']=str(root)
  folder,_=n.begin(app,'structure',root)
  with db(folder,'control.sqlite') as c:
   c.execute('CREATE TABLE control(id INTEGER PRIMARY KEY,options TEXT,root_identity TEXT,state TEXT,phase TEXT,processed INTEGER,total INTEGER,cancel INTEGER,result TEXT,error TEXT,apply_body TEXT)')
   c.execute('INSERT INTO control VALUES(1,?,?,?, ?,0,0,0,NULL,NULL,NULL)',(json.dumps(options),json.dumps(stamp(root.stat())[:2]),'interrupted','discovering'))
  with db(folder) as c:
   c.executescript('''CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT);CREATE TABLE files(path TEXT PRIMARY KEY,bytes INTEGER,identity TEXT,markdown INTEGER,analyzed INTEGER,included INTEGER,sha256 TEXT,complete INTEGER DEFAULT 0);CREATE TABLE directories(path TEXT PRIMARY KEY,identity TEXT);CREATE TABLE documents(path TEXT PRIMARY KEY,parent TEXT,snippet TEXT,bytes INTEGER,analyzed INTEGER,tail TEXT);CREATE TABLE refs(document TEXT,reference TEXT,syntax TEXT,PRIMARY KEY(document,reference,syntax));CREATE TABLE literals(document TEXT,start INTEGER,end INTEGER);CREATE INDEX literal_lookup ON literals(document,start);CREATE TABLE headings(document TEXT,heading TEXT,PRIMARY KEY(document,heading));CREATE INDEX heading_lookup ON headings(heading);CREATE TABLE links(document TEXT,target TEXT,PRIMARY KEY(document,target));CREATE INDEX link_target ON links(target);CREATE TABLE exclusions(document TEXT,reference TEXT,reason TEXT,kind TEXT,PRIMARY KEY(document,reference));CREATE TABLE candidates(id TEXT PRIMARY KEY,path TEXT,reason TEXT,evidence TEXT,generated INTEGER,ordinal INTEGER);CREATE INDEX candidate_path ON candidates(path,ordinal);CREATE TABLE additions(candidate TEXT,sequence INTEGER,content TEXT,PRIMARY KEY(candidate,sequence));''')
  return launch(app,folder.name)
 if action=='notes/structure-jobs':
  _keys(body,set());return {'jobs':[status(app,p.name) for p in [p for p in sorted(n.state_root(app).iterdir(),key=lambda p:p.stat().st_mtime,reverse=True) if re.fullmatch('[a-f0-9]{32}',p.name) and (p/'control.sqlite').is_file()][:100]]}
 if action=='notes/structure-candidates':
  _keys(body,{'preview_id','fingerprint','offset','limit'});folder,_=load_record(app,body);offset=body.get('offset',0);limit=body.get('limit',100)
  if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=100:n.fail('OPTIONS_INVALID')
  with db(folder) as c:
   total=c.execute('SELECT COUNT(*) FROM candidates').fetchone()[0];return {'candidates':candidates(c,offset,limit),'total':total,'next_offset':offset+limit if offset+limit<total else None}
 if action=='notes/structure-start-apply':
  _keys(body,{'preview_id','fingerprint','selected_ids','excluded_ids','excluded_reasons','selection_fingerprint','output_root','confirm_references','save_mode','create_backup','confirm_replace'})
  if body.get('confirm_references') is not True:n.fail('REFERENCE_REVIEW_REQUIRED')
  mode=body.get('save_mode','copy')
  if mode not in ('copy','replace') or type(body.get('create_backup',True)) is not bool:n.fail('OPTIONS_INVALID')
  if mode=='replace' and body.get('confirm_replace') is not True:n.fail('REPLACE_CONFIRMATION_REQUIRED')
  if mode=='replace' and 'output_root' in body or mode=='copy' and ('create_backup' in body or 'confirm_replace' in body):n.fail('OPTIONS_INVALID')
  folder,record=load_record(app,body);value=status(app,folder.name)
  if value['worker_active']:n.fail('BUSY')
  if value['phase']=='completed':n.fail('ALREADY_APPLIED')
  if value['phase']!='ready':n.fail('SELECTION_STALE')
  if mode=='replace':
   source=_path(app,record['source_root'])
   if n._overlap(source,app.root) or backup_base(app).exists() and n._overlap(source,backup_base(app)):n.fail('OUTPUT_OVERLAP')
   apply_body={**body,'save_mode':'replace','create_backup':body.get('create_backup',True)}
  else:
   output=_path(app,body['output_root'],output=True)
   if n._overlap(output,Path(record['source_root'])) or n._overlap(output,app.root):n.fail('OUTPUT_OVERLAP')
   apply_body={**body,'output_root':str(output)}
  if review(app,body)['selection_fingerprint']!=body.get('selection_fingerprint'):n.fail('SELECTION_STALE')
  grades_current(app,folder,record)
  control(folder,apply_body=json.dumps(apply_body),phase='preparing' if mode=='replace' else 'copying',processed=0,total=0,result=None)
  return launch(app,folder.name)
 if action in ('notes/structure-prompt','notes/structure-import'):
  # A request text for an outside AI and its answer back as candidates; this app sends nothing.
  from . import structure_ai
  return structure_ai.prompt(app,body) if action=='notes/structure-prompt' else structure_ai.import_answer(app,body)
 _keys(body,{'scan_job_id'});key=body.get('scan_job_id');folder=folder_for(app,key);value=status(app,key)
 if action=='notes/structure-status':return value
 if action=='notes/structure-cancel':
  with app.lock:
   value=status(app,key)
   if not value['cancel_allowed']:n.fail('WORKER_NOT_ACTIVE')
   control(folder,cancel=1);getattr(app,'structure_check_cache',{}).pop(str(folder),None)
   return status(app,key)
 if action=='notes/structure-resume':
  if not value['resume_allowed']:n.fail('RESUME_NOT_ALLOWED')
  return launch(app,key)
 n.fail('ACTION_INVALID')

def close(app):
 threads=runtime(app)
 for key,thread in list(threads.items()):
  if thread.is_alive():control(folder_for(app,key),cancel=1)
 for thread in list(threads.values()):
  thread.join(timeout=30)
  if thread.is_alive():raise RuntimeError('STRUCTURE_WORKER_SHUTDOWN_NOT_CONFIRMED')
