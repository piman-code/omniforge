"""Durable bounded-memory structure copies. Originals are never modified."""
from contextlib import contextmanager
import hashlib,json,os,sqlite3,stat,uuid,fcntl,unicodedata
from pathlib import Path
from .structure_io import relative,open_file,write_file
from .markdown_privacy import directory_fd
from .paths import _overlap

CHUNK=256*1024

def fail(code):raise ValueError('NOTE_OPERATIONS_'+code)
def encoded(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def stamp(s):return [s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns]
def directory_identity(p):
 fd=directory_fd(p)
 try:s=os.fstat(fd);return [s.st_dev,s.st_ino]
 finally:os.close(fd)

@contextmanager
def database(folder):
 p=Path(folder)/'structure-copy.sqlite3'
 if p.is_symlink():fail('OUTPUT_CHANGED')
 db=sqlite3.connect(p);db.row_factory=sqlite3.Row
 db.execute('PRAGMA synchronous=FULL')
 db.execute('CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT)')
 db.execute('CREATE TABLE IF NOT EXISTS directories(name TEXT PRIMARY KEY)')
 db.execute('CREATE TABLE IF NOT EXISTS files(name TEXT PRIMARY KEY,source TEXT,addition_sha TEXT,status TEXT,offset INTEGER,prefix_sha TEXT,temp TEXT,output_sha TEXT,output_bytes INTEGER)')
 try:yield db
 finally:db.close()

def get(db,key):
 row=db.execute('SELECT value FROM meta WHERE key=?',(key,)).fetchone()
 return json.loads(row[0]) if row else None

def put(db,key,value):db.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',(key,encoded(value)))

def parts(additions,name):
 for chunk in additions(name):
  if not isinstance(chunk,bytes):fail('ADDITION_INVALID')
  for offset in range(0,len(chunk),CHUNK):yield chunk[offset:offset+CHUNK]

def file_hash(root,name,checkpoint=None):
 h=hashlib.sha256();size=0
 with open_file(root,name) as handle:
  before=stamp(os.fstat(handle.fileno()))
  while data:=handle.read(CHUNK):
   if checkpoint:checkpoint()
   h.update(data);size+=len(data)
  if stamp(os.fstat(handle.fileno()))!=before:fail('SOURCE_CHANGED')
 return h.hexdigest(),size,before

def source_check(source,row,checkpoint):
 info=json.loads(row['source'])
 if info.get('generated'):return
 actual,size,identity=file_hash(source,row['name'],checkpoint)
 if actual!=info['sha256'] or size!=info['bytes'] or info.get('identity') and identity!=info['identity']:fail('SOURCE_CHANGED')

def rename(source,name,target,dest):
 from .note_path_transaction import rename_file_exclusive
 a=directory_fd(source);parent=Path(dest).parent.as_posix()
 # Create parents through the descriptor-safe writer rather than resolving links.
 if parent!='.':
  fd=directory_fd(target)
  try:
   for part in relative(dest).split('/')[:-1]:
    try:os.mkdir(part,0o700,dir_fd=fd)
    except FileExistsError:pass
    child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd);os.close(fd);fd=child
   b=fd;fd=None
  finally:
   if fd is not None:os.close(fd)
 else:b=directory_fd(target)
 try:rename_file_exclusive(a,name,b,Path(dest).name);os.fsync(b)
 finally:os.close(a);os.close(b)

def mkdir_safe(root,name):
 fd=directory_fd(root)
 try:
  for part in relative(name).split('/'):
   try:os.mkdir(part,0o700,dir_fd=fd)
   except FileExistsError:pass
   child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd);os.close(fd);fd=child
 finally:os.close(fd)

def verify_tree(db,root,checkpoint):
 seen=0
 for parent,dirs,files in os.walk(root,followlinks=False):
  for name in dirs:
   child=Path(parent)/name
   if child.is_symlink():fail('OUTPUT_CHANGED')
   rel=child.relative_to(root).as_posix()
   if not db.execute('SELECT 1 FROM directories WHERE name=? UNION SELECT 1 FROM files WHERE substr(name,1,?)=? LIMIT 1',(rel,len(rel)+1,rel+'/')).fetchone():fail('OUTPUT_CHANGED')
  for name in files:
   p=Path(parent)/name;rel=p.relative_to(root).as_posix();row=db.execute('SELECT * FROM files WHERE name=?',(rel,)).fetchone()
   if row is None or row['status']!='done':fail('OUTPUT_CHANGED')
   sha,size,identity=file_hash(root,rel,checkpoint)
   pinned=get(db,'output-pin:'+rel)
   if pinned is not None and identity!=pinned:fail('OUTPUT_CHANGED')
   if sha!=row['output_sha'] or size!=row['output_bytes']:fail('OUTPUT_CHANGED')
   seen+=1
 if seen!=db.execute('SELECT COUNT(*) FROM files').fetchone()[0]:fail('OUTPUT_CHANGED')
 for row in db.execute('SELECT name FROM directories'):directory_identity(Path(root)/row[0])

def _apply(job_dir,source_root,output_parent,*,files,additions,selection_fingerprint,excluded,checkpoint,directories=lambda:iter(()),unresolved=lambda:iter(()),rewrites=lambda name:None):
 """Resume the same private stage; publish once after every source/output pin passes."""
 folder=Path(job_dir);source=Path(source_root);output=Path(output_parent)
 if _overlap(output,source):fail('OUTPUT_OVERLAP')
 # Calling integration validates the authorized output parent; never widen root.
 output.mkdir(parents=True,exist_ok=True)
 root_pin=directory_identity(source);output_pin=directory_identity(output)
 with database(folder) as db:
  config=get(db,'config')
  if config and (config['selection_fingerprint']!=selection_fingerprint or config['source']!=str(source) or config['output']!=str(output)):fail('SELECTION_STALE')
  if config and (config['root_identity']!=root_pin or config['output_identity']!=output_pin):fail('ROOT_CHANGED')
  # Pin all source/addition metadata on disk. A changed manifest cannot resume.
  db.execute('CREATE TEMP TABLE incoming(name TEXT PRIMARY KEY,canonical TEXT UNIQUE)')
  count=0;documents=0
  with db:
   for item in files():
    name=relative(item['name']);count+=1;documents+=Path(name).suffix.lower() in ('.md','.markdown')
    checkpoint('preparing',count,0)
    data={k:item[k] for k in ('sha256','bytes','identity','generated','rewrite_sha256') if k in item}
    if not data.get('generated') and (not isinstance(data.get('bytes'),int) or data['bytes']<0 or not isinstance(data.get('sha256'),str)):fail('SOURCE_PIN_INVALID')
    h=hashlib.sha256()
    for chunk in parts(additions,name):h.update(chunk)
    old=db.execute('SELECT source,addition_sha FROM files WHERE name=?',(name,)).fetchone()
    if old and (old['source']!=encoded(data) or old['addition_sha']!=h.hexdigest()):fail('SOURCE_CHANGED')
    if not old and config:fail('SOURCE_CHANGED')
    try:db.execute('INSERT INTO incoming VALUES(?,?)',(name,unicodedata.normalize('NFC',name).casefold()))
    except sqlite3.IntegrityError:fail('NAME_COLLISION')
    db.execute('INSERT OR IGNORE INTO files VALUES(?,?,?,?,?,?,?,?,?)',(name,encoded(data),h.hexdigest(),'pending',0,hashlib.sha256().hexdigest(),uuid.uuid4().hex+'.pending',None,None))
   if config:
    if db.execute("SELECT COUNT(*) FROM files WHERE name NOT IN (SELECT name FROM incoming) AND name!=COALESCE(?,'') AND name!=COALESCE(?,'')",(config.get('report'),config.get('unresolved_report'))).fetchone()[0]:fail('SOURCE_CHANGED')
   else:
    identifier=uuid.uuid4().hex
    stage=output/('작업중-'+identifier);work=output/('작업기록-'+identifier);target=output/('노트-사본-'+identifier)
    stage.mkdir(mode=0o700);work.mkdir(mode=0o700)
    config={'source':str(source),'output':str(output),'root_identity':root_pin,'output_identity':output_pin,'stage':str(stage),'work':str(work),'target':str(target),'stage_identity':directory_identity(stage),'work_identity':directory_identity(work),'selection_fingerprint':selection_fingerprint,'report':None,'excluded_count':0,'documents':documents}
    put(db,'config',config)
  stage=Path(config['stage']);work=Path(config['work']);target=Path(config['target'])
  db.execute('CREATE TEMP TABLE incoming_dirs(name TEXT PRIMARY KEY)')
  with db:
   for name in directories():
    checkpoint('preparing',0,count)
    if name in ('','.'):continue
    name=relative(name);db.execute('INSERT INTO incoming_dirs VALUES(?)',(name,))
   if get(db,'dirs_prepared'):
    if db.execute('SELECT name FROM incoming_dirs EXCEPT SELECT name FROM directories').fetchone() or db.execute('SELECT name FROM directories EXCEPT SELECT name FROM incoming_dirs').fetchone():fail('SOURCE_CHANGED')
   else:
    db.execute('INSERT INTO directories SELECT name FROM incoming_dirs');put(db,'dirs_prepared',True)
  if not target.exists():
   if directory_identity(stage)!=config['stage_identity']:fail('OUTPUT_CHANGED')
   for entry in db.execute('SELECT name FROM directories'):
    checkpoint('preparing',0,count)
    mkdir_safe(stage,entry[0])
  # Reports are separate pinned outputs; no original reference is rewritten.
  for key,prefix,provider,list_key,count_key,schema in (
   ('report','외부참조-제외내역-',excluded,'excluded_assets','excluded_count','excluded-external-assets'),
   ('unresolved_report','원본링크-미확인내역-',unresolved,'unresolved_references','unresolved_count','unresolved-original-references')):
   if get(db,key+'_prepared'):continue
   report=prefix+folder.name+'.json';index=0
   def conflict(value):
    norm=unicodedata.normalize('NFC',value).casefold()
    return any((n:=unicodedata.normalize('NFC',row[0]).casefold())==norm or n.startswith(norm+'/') for row in db.execute('SELECT name FROM files UNION SELECT name FROM directories'))
   while conflict(report):
    index+=1;report=prefix+folder.name+'-'+str(index)+'.json'
   temp=uuid.uuid4().hex+'.pending';h=hashlib.sha256();size=0;item_count=0
   with write_file(work,temp) as handle:
    def emit(raw):
     nonlocal size
     handle.write(raw);h.update(raw);size+=len(raw)
    emit(('{"schema":"omniforge.'+schema+'.v1","external_files_read":false,"original_references_preserved":true,"'+list_key+'":[').encode())
    for item in provider():
     checkpoint('preparing',0,count)
     if item_count:emit(b',')
     emit(encoded(item).encode());item_count+=1
    public_count='excluded_asset_count' if key=='report' else 'unresolved_reference_count'
    emit(('],"'+public_count+'":'+str(item_count)+'}\n').encode());handle.flush();os.fsync(handle.fileno())
   with db:
    config[count_key]=item_count;config[key]=report if item_count else None
    if item_count:
     db.execute('INSERT INTO files VALUES(?,?,?,?,?,?,?,?,?)',(report,encoded({'generated':True,'report':True}),None,'ready',size,h.hexdigest(),temp,h.hexdigest(),size))
    put(db,'config',config);put(db,key+'_prepared',True)
  total=db.execute('SELECT COUNT(*) FROM files').fetchone()[0]
  if target.exists():
   if directory_identity(target)!=config['stage_identity']:fail('OUTPUT_CHANGED')
   verify_tree(db,target,lambda:checkpoint('verifying',total,total))
   for row in db.execute('SELECT * FROM files'):source_check(source,row,lambda:checkpoint('verifying',total,total))
   return result(config,total,folder)
  if directory_identity(stage)!=config['stage_identity'] or directory_identity(work)!=config['work_identity']:fail('OUTPUT_CHANGED')
  done=db.execute("SELECT COUNT(*) FROM files WHERE status='done'").fetchone()[0]
  for original in db.execute('SELECT * FROM files ORDER BY name'):
   row=dict(original);checkpoint('copying',done,total)
   if row['status']=='done':continue
   dest=stage/row['name'];temp=row['temp'];info=json.loads(row['source'])
   if row['status']=='ready':
    if dest.exists():actual,size,_=file_hash(stage,row['name'])
    else:
     actual,size,_=file_hash(work,temp)
     if actual!=row['output_sha'] or size!=row['output_bytes']:fail('OUTPUT_CHANGED')
     rename(work,temp,stage,row['name'])
    if actual!=row['output_sha'] or size!=row['output_bytes']:fail('OUTPUT_CHANGED')
   else:
    source_check(source,row,lambda:checkpoint('copying',done,total))
    h=hashlib.sha256();offset=row['offset']
    if (work/temp).exists():
     actual,size,old_stamp=file_hash(work,temp)
     if size<offset:fail('OUTPUT_CHANGED')
     if size>offset:
      # Interrupted write before its DB checkpoint: retain the entire orphan,
      # copy only the authenticated prefix into a new private temporary.
      replacement=uuid.uuid4().hex+'.pending';prefix=hashlib.sha256();remaining=offset
      with open_file(work,temp) as old,write_file(work,replacement) as restored:
       while remaining:
        chunk=old.read(min(CHUNK,remaining))
        if not chunk:fail('OUTPUT_CHANGED')
        restored.write(chunk);prefix.update(chunk);remaining-=len(chunk)
       restored.flush();os.fsync(restored.fileno())
      if prefix.hexdigest()!=row['prefix_sha']:fail('OUTPUT_CHANGED')
      with db:db.execute('UPDATE files SET temp=? WHERE name=?',(replacement,row['name']))
      temp=replacement;actual,size,old_stamp=file_hash(work,temp)
     if actual!=row['prefix_sha']:fail('OUTPUT_CHANGED')
     with open_file(work,temp) as old:
      while chunk:=old.read(CHUNK):h.update(chunk)
     workfd=directory_fd(work)
     try:fd=os.open(temp,os.O_WRONLY|os.O_APPEND|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=workfd)
     finally:os.close(workfd)
     if stamp(os.fstat(fd))!=old_stamp:
      os.close(fd);fail('OUTPUT_CHANGED')
     handle=os.fdopen(fd,'ab')
    else:
     if offset:fail('OUTPUT_CHANGED')
     handle=write_file(work,temp)
    position=0;addition_hash=hashlib.sha256()
    def chunks():
     if info.get('rewrite_sha256'):
      # A note whose image links were fixed: the pinned rewrite of the (still checked) source bytes.
      data=rewrites(row['name'])
      if not isinstance(data,bytes) or hashlib.sha256(data).hexdigest()!=info['rewrite_sha256']:fail('SOURCE_CHANGED')
      for start in range(0,len(data),CHUNK):yield data[start:start+CHUNK]
     elif not info.get('generated'):
      with open_file(source,row['name']) as src:
       before=stamp(os.fstat(src.fileno()))
       while data:=src.read(CHUNK):yield data
       if stamp(os.fstat(src.fileno()))!=before:fail('SOURCE_CHANGED')
     for data in parts(additions,row['name']):
      addition_hash.update(data);yield data
    with handle as handle:
     for chunk in chunks():
      checkpoint('copying',done,total)
      end=position+len(chunk)
      if end>offset:
       part=chunk[max(0,offset-position):];handle.write(part);h.update(part);handle.flush();os.fsync(handle.fileno())
       with db:db.execute('UPDATE files SET offset=?,prefix_sha=? WHERE name=?',(end,h.hexdigest(),row['name']))
      position=end
    if position<offset or addition_hash.hexdigest()!=row['addition_sha']:fail('SOURCE_CHANGED')
    source_check(source,row,lambda:checkpoint('copying',done,total))
    with db:db.execute("UPDATE files SET status='ready',output_sha=?,output_bytes=? WHERE name=?",(h.hexdigest(),position,row['name']))
    rename(work,temp,stage,row['name'])
   with db:
    db.execute("UPDATE files SET status='done' WHERE name=?",(row['name'],))
    _,_,output_stamp=file_hash(stage,row['name']);put(db,'output-pin:'+row['name'],output_stamp)
   done+=1;checkpoint('copying',done,total)
  for row in db.execute('SELECT * FROM files'):
   source_check(source,row,lambda:checkpoint('verifying',done,total))
  verify_tree(db,stage,lambda:checkpoint('verifying',done,total))
  if directory_identity(source)!=root_pin or directory_identity(output)!=output_pin:fail('ROOT_CHANGED')
  if directory_identity(stage)!=config['stage_identity']:fail('OUTPUT_CHANGED')
  checkpoint('committing',done,total)
  from .note_operations import publish
  publish(stage,target)
  with db:put(db,'completed',True)
  return result(config,total,folder)

def result(config,total,folder):
 return {'state':'completed','preview_id':folder.name,'output_root':config['target'],'document_count':config['documents'],'file_count':total,'excluded_asset_count':config['excluded_count'],'excluded_assets_report':config['report'],'unresolved_reference_count':config.get('unresolved_count',0),'unresolved_references_report':config.get('unresolved_report'),'source_preserved':True}


def apply(job_dir,source_root,output_parent,**kwargs):
 folder=Path(job_dir)
 fd=os.open(folder/'structure-copy.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
 try:
  try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:fail('WORKER_ACTIVE')
  return _apply(folder,source_root,output_parent,**kwargs)
 finally:os.close(fd)
