"""Small reading-note projection from already verified bundle bytes.

Original Markdown and full bundles stay untouched. No filesystem discovery or
external fetch occurs here; only explicit dependencies in the supplied map.
"""
from html import escape,unescape
import hashlib,json,posixpath,re,os
from pathlib import Path
from urllib.parse import quote,unquote,urlsplit
from . import bundles,obsidian_export
from .markdown_privacy import references
IMAGE_EXT={'.png','.jpg','.jpeg','.gif','.webp','.svg','.tif','.tiff'}
# Text whose links are (or may be) rewritten for its own output place: never one shared file.
REWRITTEN_EXT={'','.md','.markdown','.json','.jsonl','.html','.htm','.txt','.xml','.css'}
MAX_FILES=200
MAX_BYTES=64*1024**2
FOOTER='\n\n---\n\n[자료와 한계](<자료와%20한계.md>) · [보존된 원출력](<source.md>)\n'

def _target(current,reference):
 u=urlsplit(unescape(reference))
 if u.scheme or u.netloc or not u.path:return None
 raw=unquote(u.path)
 if raw.startswith('/') or '\\' in raw or u.query:raise ValueError('BUNDLE_INVALID_ASSET_PATH')
 return bundles.local_asset_path(posixpath.normpath(posixpath.join(posixpath.dirname(current),raw)))

def _rewrite(text,current,names,*,output_current=None,preserve_reference=None):
 if "[" not in text and not re.search(r"<(?:a|img)\b",text,re.I):return text
 def replacement(value):
  if preserve_reference is not None and preserve_reference(value):return value
  target=_target(current,value)
  if target is None:return value
  if target not in names:return value # Non-active examples are not document references.
  fragment=urlsplit(unescape(value)).fragment
  parent=posixpath.dirname(output_current or names[current]) or '.'
  from .link_paths import destination
  return destination(posixpath.relpath(names[target],parent))+('#'+fragment if fragment else '')
 def html(m):
  return re.sub(r'(?i)(\b(?:src|href)\s*=\s*)([\"\x27])([^\"\x27]*)(\2)',lambda a:a[0] if preserve_reference is not None and preserve_reference(a[3]) else a[1]+a[2]+escape(replacement(a[3]),quote=True)+a[4],m[0])
 def stash(m,values):
  value=re.sub(r'<(?:a|img)\b[^>]*>',html,m[0],flags=re.I)
  values.append(value);return marker+str(len(values)-1)+'\x00'
 from .markdown_links import transform
 text,_=transform(text,replacement)
 parts=[]
 for code,part in obsidian_export.segments(text):
  if code:parts.append(part);continue
  inert=[];marker='\x00INERT'
  while marker in part:marker+='_'
  part=re.sub(r'<(pre|code)\b[^>]*>[\s\S]*?</\1\s*>',lambda m:stash(m,inert),part,flags=re.I)
  part=re.sub(r'<(?:a|img)\b[^>]*>',html,part,flags=re.I)
  if inert:part=re.sub(re.escape(marker)+r'(\d+)\x00',lambda match:inert[int(match[1])],part)
  parts.append(part)
 return ''.join(parts)

def project(files,metadata,*,policy="compact"):
 if policy not in {"compact","directory"}:raise ValueError("BUNDLE_PROJECTION_POLICY_INVALID")
 note=metadata.get('reading_note',metadata.get('markdown'))
 if not isinstance(note,str) or note not in files:raise ValueError('BUNDLE_READING_NOTE_MISSING')
 bundles.local_asset_path(note)
 if metadata.get('markdown_passthrough') is True:
  if note!='source.md' or 'original.md.txt' not in files or 'markdown-evidence.json' not in files:
   raise ValueError('MARKDOWN_PASSTHROUGH_CONTRACT_INVALID')
  for name in files:bundles.local_asset_path(name)
  if (policy=='compact' and len(files)>MAX_FILES) or sum(map(len,files.values()))>MAX_BYTES:
   raise ValueError('BUNDLE_COMPACT_LIMIT' if policy=='compact' else 'LIBRARY_OUTPUT_PACKAGE_LIMIT')
  result=dict(files)
  public={'schema':'omniforge.reading-package.v1','profile':metadata.get('profile','unknown'),
          'contents':policy,'reading_note':note,'markdown_passthrough':True,
          'source_manifest_sha256':metadata.get('source_manifest_sha256'),
          'source_preserved_in_original_result':True,'quality_approved':False,
          'asset_mapping':[{'original':name,'output':name,'sha256':hashlib.sha256(data).hexdigest()}
                           for name,data in files.items() if name!=note],
          'files':[{'path':name,'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data)}
                   for name,data in sorted(files.items())]}
  result['NOTE.json']=(json.dumps(public,ensure_ascii=False,indent=2)+'\n').encode()
  return result,public
 text=files[note].decode('utf-8')
 # Only explicitly generated, byte-identical binary compatibility copies can
 # share one directory asset. Equal hashes of unrelated source images never
 # establish such a relationship. Full/compact bundles keep their old layout.
 comparison_aliases={}
 if policy=='directory':
  records=metadata.get('export_adjustments',{}).get('comparison_asset_copies',[])
  if not isinstance(records,list):raise ValueError('BUNDLE_COMPARISON_ALIAS_INVALID')
  for record in records:
   if not isinstance(record,dict):raise ValueError('BUNDLE_COMPARISON_ALIAS_INVALID')
   original,alias=record.get('original'),record.get('comparison_asset')
   if not isinstance(original,str) or not isinstance(alias,str):raise ValueError('BUNDLE_COMPARISON_ALIAS_INVALID')
   bundles.local_asset_path(original);bundles.local_asset_path(alias)
   # Preserve existing image/bin sharing and include retained PDF containers
   # from source-image preservation, including guarded chunk ranges. These
   # bytes are copied unchanged; Markdown/JSON require path rewriting and
   # must never be treated as interchangeable merely because bytes match.
   # Every binary kind shares (BMP/EMF/WMF pictures of HWP documents and the
   # pictures of chunk ranges used to be written twice, and counted twice
   # against the package limit).
   if not ((original.startswith('source_images/') or
            re.fullmatch(r'chunks/pages-[0-9]{6}-[0-9]{6}/source_images/[^/]+',original) is not None)
           and Path(original).suffix.lower() not in REWRITTEN_EXT):continue
   if (alias!='extracted/'+original or original not in files or alias not in files
       or alias in comparison_aliases or type(record.get('bytes')) is not int
       or record['bytes']!=len(files[original]) or files[original]!=files[alias]
       or hashlib.sha256(files[original]).hexdigest()!=record.get('sha256')):
    raise ValueError('BUNDLE_COMPARISON_ALIAS_INVALID')
   comparison_aliases[alias]=original
 def selected_bytes(names):
  return sum(len(files[name]) for name in names
             if name not in comparison_aliases or comparison_aliases[name] not in names)
 if metadata.get('profile')=='obsidian':
  footer=FOOTER.replace('<source.md>', '<source.md.txt>') if metadata.get('source_markdown')=='source.md.txt' else FOOTER
  if not text.endswith(footer):raise ValueError('COLLECTION_READING_NOTE_CONTRACT')
  text=text[:-len(footer)]
 # Resolve the dependency graph in the validated bytes namespace only.
 guidance_name='검토와 품질 안내.md';guidance=files.get(guidance_name,b'').decode('utf-8')
 bodies={note:text};selected={note}
 # Folder publication preserves the full verified asset inventory, including
 # images that are not referenced by the converter's reading note. Compact
 # downloads continue to select only the note's explicit dependency graph.
 if policy=='directory':selected.update(name for name in files if name.startswith(('source_images/','extracted/')))
 pending=[note]+sorted(name for name in selected-{note} if name.endswith('.md'))
 for name in pending[1:]:bodies[name]=files[name].decode('utf-8')
 # Appended guidance can add real dependencies. Walk it in its original
 # logical namespace before rewriting it into the note's output location.
 if guidance and guidance_name!=note:bodies[guidance_name]=guidance;pending.append(guidance_name)
 visited=set()
 while pending:
  current=pending.pop()
  if current in visited:continue
  visited.add(current);body=bodies[current]
  checks={n:n for n in files};checks[current]=Path(current).name
  checked=_rewrite(body,current,checks)
  obsidian_export.validate_markup(checked,set(files)|{checks[current]})
  for image in bundles.image_references(obsidian_export.visible_markup(obsidian_export.reference_images(body))):
   if urlsplit(image).scheme or urlsplit(image).netloc:raise ValueError('BUNDLE_NONLOCAL_ASSET')
  for ref in references(body):
   target=_target(current,ref)
   if target is None:continue
   if target not in files:raise ValueError('BUNDLE_LINK_ASSET_MISSING')
   if target not in selected:
    selected.add(target)
    if target.endswith('.md'):bodies[target]=files[target].decode('utf-8');pending.append(target)
  if (policy=='compact' and len(selected)>MAX_FILES) or selected_bytes(selected)>MAX_BYTES:raise ValueError('BUNDLE_COMPACT_LIMIT' if policy=='compact' else 'LIBRARY_OUTPUT_PACKAGE_LIMIT')
 names={note:note}
 for name in sorted(selected-{note}):
  ext=Path(name).suffix.lower()
  names[name]=('_images/' if ext in IMAGE_EXT else '_attachments/')+hashlib.sha256(name.encode()).hexdigest()[:24]+ext
 for alias,original in comparison_aliases.items():
  if alias in names and original in names:names[alias]=names[original]
 result={}
 for name in selected:
  data=_rewrite(bodies[name],name,names).encode() if name in bodies else files[name]
  if names[name] in result and result[names[name]]!=data:raise ValueError('BUNDLE_COMPARISON_ALIAS_INVALID')
  result[names[name]]=data
 guidance=_rewrite(guidance,guidance_name,names,output_current=names[note]) if guidance else ''
 # Guidance is generated by the existing review presenter, not document text.
 result[note]+=('\n\n---\n\n## 자료와 확인할 점\n\n'+guidance+'\n이미지·첨부 속 미추출 내용은 검색·수정되지 않습니다. 원소스와 상세 근거는 기존 결과에 보존됩니다. '
               '전체 자료가 필요하면 전체 자료 포함으로 내보내세요.\n').encode()
 for name,body in result.items():
  if name.endswith('.md'):
   for ref in references(body.decode()):
    target=_target(name,ref)
    if target is not None and target not in result:raise ValueError('BUNDLE_COMPACT_REFERENCE_UNSUPPORTED')
 public={'schema':'omniforge.reading-package.v1','profile':metadata.get('profile','unknown'),
         'contents':'compact' if policy=='compact' else 'directory','reading_note':note,'source_manifest_sha256':metadata.get('source_manifest_sha256'),
         'source_sha256':metadata.get('source_sha256'),
         'document_id':metadata.get('document_id'),'queue_id':metadata.get('queue_id'),'attempt_id':metadata.get('attempt_id'),
         'source_preserved_in_original_result':True,'quality_approved':False,
         'asset_mapping':[{'original':old,'output':new,'sha256':hashlib.sha256(files[old]).hexdigest()} for old,new in names.items() if old!=note],
         'files':[{'path':n,'sha256':hashlib.sha256(d).hexdigest(),'bytes':len(d)} for n,d in sorted(result.items())]}
 if comparison_aliases:
  public['comparison_alias_policy']='verified_generated_binary_aliases_share_directory_asset_v3'
 result['NOTE.json']=(json.dumps(public,ensure_ascii=False,indent=2)+'\n').encode()
 return result,public

def export(run,destination,*,scope=None,profile='obsidian'):
 prefix,files,meta=bundles.collect(run,profile=profile)
 return export_files(prefix,files,{**meta,'profile':profile},destination,scope=scope)

def export_files(prefix,files,meta,destination,*,scope=None):
 from . import convert as core
 bundles.local_asset_path(prefix)
 profile=meta.get('profile','default')
 bundles.validate_profile(profile)
 files,public=project(files,meta)
 if scope is not None:
  from .paths import allocate_export
  if Path(destination)!=Path(scope['output_root']):raise ValueError('OUTPUT_SCOPE_MISMATCH')
  new=allocate_export(scope)
 else:new=core.allocate_run(Path(destination))
 from .markdown_privacy import directory_fd,write_file
 folder=new/prefix
 name,data=bundles._archive_files(prefix,files)
 receipt={'status':'exported','profile':profile,'contents':'compact','folder':prefix,'zip':name,'zip_sha256':hashlib.sha256(data).hexdigest(),'files':public['files']}
 fd=directory_fd(new)
 try:
  for rel,content in files.items():write_file(fd,prefix+'/'+rel,content)
  write_file(fd,name,data)
  check=directory_fd(new)
  try:
   a,b=os.fstat(fd),os.fstat(check)
   if (a.st_dev,a.st_ino)!=(b.st_dev,b.st_ino):raise ValueError('OUTPUT_CHANGED')
  finally:os.close(check)
  write_file(fd,'export.json',(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n').encode())
 finally:os.close(fd)
 return new
