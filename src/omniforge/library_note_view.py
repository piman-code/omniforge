"""Read-only, pinned byte pages for exact converted and current library notes.

The shared download verifier remains strict. A changed published note is never
repinned as conversion output; only this separately labelled reader permits it.
"""
from collections import OrderedDict, Counter
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import threading

PAGE_BYTES = 256 * 1024
_CACHE_ENTRY_LIMIT = 128
_CACHE_METADATA_BYTES = 16 * 1024 * 1024
_CACHE = OrderedDict()
_LOCK = threading.RLock()

def _deep_size(value):
    """Count the retained metadata graph, including shared objects only once."""
    total=0;seen=set();pending=[value]
    while pending:
        item=pending.pop();identity=id(item)
        if identity in seen:continue
        seen.add(identity);total+=sys.getsizeof(item)
        if isinstance(item,dict):
            pending.extend(item.keys());pending.extend(item.values())
        elif isinstance(item,(list,tuple,set,frozenset)):
            pending.extend(item)
    return total

def _cache_bytes():
    with _LOCK:return _deep_size(_CACHE)

def _cache_store(key,tree,manifest):
    # A whole default 100-row page can stay warm. Both entry count and actual
    # retained Python metadata are bounded; an oversized proof is still fully
    # verified and returned, but cannot evict the entire useful page cache.
    _CACHE.pop(key,None)
    value=(tree,manifest)
    if _deep_size(OrderedDict(((key,value),)))>_CACHE_METADATA_BYTES:return
    _CACHE[key]=value
    while len(_CACHE)>_CACHE_ENTRY_LIMIT:_CACHE.popitem(last=False)
    while _CACHE and _deep_size(_CACHE)>_CACHE_METADATA_BYTES:
        _CACHE.popitem(last=False)

def _stat(path):
    s=path.stat(follow_symlinks=False)
    if not stat.S_ISREG(s.st_mode): raise ValueError('LIBRARY_NOTE_NOT_REGULAR')
    return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)

def _tree_pin(run):
    # Stat-only cache authorization follows one complete artifact/image proof.
    # It includes undeclared additions as well as all declared artifacts.
    files=[]
    for p in sorted(run.rglob('*')):
        if p.is_symlink():raise ValueError('SYMLINK_NOT_ALLOWED')
        if p.is_file():files.append((p.relative_to(run).as_posix(),_stat(p)))
    return tuple(files)

def asset_aliases(manifest, receipt, queue_id, job):
    """Map raw raster paths only to byte-identical verified publication assets.

    Inputs come from resolve's complete immutable source/export ownership proof.
    The existing asset endpoint rechecks published bytes before returning them.
    No basename guesses, Markdown rewriting or filesystem discovery is allowed.
    """
    if not isinstance(queue_id,str) or not re.fullmatch('[a-f0-9]{32}',queue_id) or not isinstance(job,str) or not re.fullmatch(r'(?:PDF|DOC)[0-9]{6}',job):
        raise ValueError('LIBRARY_ASSET_ALIAS_OWNER_INVALID')
    raster={'.png','.jpg','.jpeg','.webp','.gif'}
    def eligible(item):
        path=item.get('path')
        return (isinstance(path,str) and not Path(path).is_absolute() and '..' not in Path(path).parts
                and '\x00' not in path and Path(path).suffix.lower() in raster
                and isinstance(item.get('sha256'),str) and re.fullmatch('[a-f0-9]{64}',item['sha256'])
                and type(item.get('bytes')) is int and item['bytes']>0)
    raw=[item for item in manifest.get('artifacts',[]) if eligible(item)]
    published=[(index,item) for index,item in enumerate(receipt.get('files',[])) if eligible(item)]
    raw_counts=Counter(item['path'] for item in raw)
    pub_counts=Counter(item['path'] for _,item in published)
    by_fingerprint={}
    for index,item in published:
        if pub_counts[item['path']]==1:
            by_fingerprint.setdefault((item['sha256'],item['bytes']),(index,item))
    rows=[]
    for source in raw:
        if raw_counts[source['path']]!=1:continue
        match=by_fingerprint.get((source['sha256'],source['bytes']))
        if match is None:continue
        # Identical bytes at distinct publication paths are interchangeable for
        # this display alias; duplicate path descriptors remain ambiguous.
        index,_=match
        rows.append({'path':source['path'],'url':'/api/library-queues/'+queue_id+'/jobs/'+job+'/assets/'+str(index),'sha256':source['sha256']})
    return rows

def resolve(manager,queue,job):
    from . import library as lib, batch, convert as core
    queue=Path(queue);binding=lib.load_binding(queue)
    if not isinstance(job,str) or not re.fullmatch(r'(?:PDF|DOC)[0-9]{6}',job):raise ValueError('INVALID_JOB_ID')
    lib.failures.frozen_item(queue,job)
    cfg=manager.config(binding['library_id'])
    if cfg!=binding['config']:raise ValueError('LIBRARY_OWNER_MISMATCH')
    with lib.database(queue/'queue.sqlite',timeout=1) as db:
        row=db.execute('SELECT * FROM library_items WHERE job_id=?',(job,)).fetchone()
        current=db.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone()
    if current is None or current['state'] not in ('completed','reused') or row is None or not row['export_json']:
        raise ValueError('LIBRARY_EXPORT_UNAVAILABLE')
    row=dict(row);receipt=json.loads(row['export_json'])
    pin=lib.verified_export_pin(queue,job,receipt,row['run_path'],row['profile_key'])
    if pin.get('queue_id')!=binding['queue_id'] or pin.get('document_id')!=row['document_id']:
        raise ValueError('LIBRARY_EXPORT_OWNER_MISMATCH')
    expected={'library_id':binding['library_id'],'document_id':row['document_id'],'relative_path':row['relative_path'],
              'generation':binding['generation'],'source_sha256':row['source_hash'],'source_manifest_sha256':row['manifest_sha256']}
    if any(receipt.get(k)!=v for k,v in expected.items()):raise ValueError('LIBRARY_EXPORT_OWNER_MISMATCH')
    run=core.safe_path(Path(row['run_path']),manager.state/'queues');owner_queue=run.parents[2]
    owner_binding,owner_item=lib.failures.frozen_item(owner_queue,run.parent.name)
    if owner_binding['library_id']!=binding['library_id'] or owner_item['document_id']!=row['document_id']:
        raise ValueError('LIBRARY_RUN_OWNER_MISMATCH')
    with lib.database(owner_queue/'queue.sqlite',timeout=1) as db:
        owners=db.execute('SELECT * FROM attempts WHERE job_id=? AND run_path=?',(run.parent.name,str(run))).fetchall()
    if len(owners)!=1:raise ValueError('LIBRARY_RUN_OWNER_AMBIGUOUS')
    attempt=dict(owners[0])
    if attempt['source_hash']!=row['source_hash'] or attempt['conversion_key']!=row['profile_key']:
        raise ValueError('LIBRARY_RUN_PROFILE_MISMATCH')
    publication=None
    if receipt.get('_publication_recovery'):
        from .library_publication_recovery import verify_receipt
        publication=verify_receipt(manager,receipt)
        if publication['run']!=str(run) or publication['attempt']['id']!=attempt['id']:raise ValueError('LIBRARY_PUBLICATION_OWNER_CHANGED')
    if (attempt['state']!='completed' and not publication) or batch.attempt_run(owner_queue,attempt)!=run:
        raise ValueError('LIBRARY_RESULT_CHANGED')
    manifest_path=core.safe_path(run/'results/manifest.json',run)
    if core.digest(manifest_path)!=row['manifest_sha256']:raise ValueError('LIBRARY_RESULT_CHANGED')
    tree=_tree_pin(run);cache_key=(str(run),binding['library_id'],row['document_id'],row['relative_path'],row['source_hash'],row['profile_key'],row['manifest_sha256'])
    with _LOCK:
        cached=_CACHE.get(cache_key)
        if cached and cached[0]==tree:
            manifest=cached[1];_CACHE.move_to_end(cache_key)
        else:
            verified,manifest=lib.verified_run(manager,str(run),binding['library_id'],row['document_id'],row['relative_path'],row['source_hash'],row['profile_key'])
            if verified!=run or _tree_pin(run)!=tree or core.digest(manifest_path)!=row['manifest_sha256']:
                raise ValueError('LIBRARY_RESULT_CHANGED')
            _cache_store(cache_key,tree,manifest)
    note=manifest.get('reading_note') or manifest.get('markdown')
    artifacts=[a for a in manifest.get('artifacts',[]) if a.get('path')==note]
    if not isinstance(note,str) or not note.endswith('.md') or len(artifacts)!=1:raise ValueError('LIBRARY_NOTE_UNAVAILABLE')
    converted=core.safe_path(run/'results'/note,run/'results')
    published=[f for f in receipt['files'] if f['path']==receipt['note_path']]
    if len(published)!=1:raise ValueError('LIBRARY_EXPORT_OWNER_MISMATCH')
    current_path=core.safe_path(Path(cfg['output_root'])/receipt['note_path'],Path(cfg['output_root']))
    engine=manifest.get('engine') or manifest.get('conversion_profile',{}).get('engine',{})
    provenance={'engine':engine.get('name','확인되지 않음'),'engine_record':engine,'engine_name':engine.get('name','확인되지 않음'),'engine_version':engine.get('version'),'version':engine.get('version'),
                'source_format':manifest.get('source_format',manifest.get('input_format')),
                'manifest_sha256':row['manifest_sha256'],'owner_queue_id':owner_binding['queue_id'],
                'owner_job_id':attempt['job_id'],'owner_attempt_id':attempt['id'],'document_id':row['document_id'],
                'quality':receipt.get('quality',{}),'output_layout':binding.get('output_layout','notes'),'verified':True}
    return {'converted':converted,'converted_info':artifacts[0],'current':current_path,'published_info':published[0],
            'receipt':receipt,'provenance':provenance,'output_root':Path(cfg['output_root']),
            'quality':manifest.get('quality',{}),'processing':manifest.get('processing',{}),
            'asset_aliases':asset_aliases(manifest,receipt,binding['queue_id'],job)}

def read_page(manager,queue,job,variant='converted',offset=0,sha256=None):
    if variant not in ('converted','current') or type(offset) is not int or offset<0:raise ValueError('LIBRARY_NOTE_PAGE_INVALID')
    if sha256 is not None and (not isinstance(sha256,str) or not re.fullmatch('[a-f0-9]{64}',sha256)):
        raise ValueError('LIBRARY_NOTE_PIN_INVALID')
    if offset and sha256 is None:raise ValueError('LIBRARY_NOTE_PIN_REQUIRED')
    resolved=resolve(manager,queue,job);path=resolved[variant];before=_stat(path)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as f:
        if _fd_stat(f)!=before:raise ValueError('LIBRARY_NOTE_CHANGED')
        digest=hashlib.sha256()
        while block:=f.read(1024*1024):digest.update(block)
        fingerprint=digest.hexdigest();total=before[2]
        if sha256 and fingerprint!=sha256:raise ValueError('LIBRARY_NOTE_CHANGED')
        if variant=='converted' and (fingerprint!=resolved['converted_info']['sha256'] or total!=resolved['converted_info'].get('bytes',total)):
            raise ValueError('LIBRARY_RESULT_CHANGED')
        if offset>total:raise ValueError('LIBRARY_NOTE_PAGE_INVALID')
        f.seek(offset);data=f.read(PAGE_BYTES+3)
        if data and data[0]&0xC0==0x80:raise ValueError('LIBRARY_NOTE_PAGE_INVALID')
        data=data[:PAGE_BYTES]
        try:text=data.decode('utf-8')
        except UnicodeDecodeError as exc:
            if exc.reason!='unexpected end of data' or offset+len(data)>=total:raise ValueError('LIBRARY_NOTE_ENCODING_INVALID') from exc
            data=data[:exc.start];text=data.decode('utf-8')
        # A second bounded streaming fingerprint prevents accepting a page
        # whose earlier hashed bytes changed during this read.
        f.seek(0);after_digest=hashlib.sha256()
        while block:=f.read(1024*1024):after_digest.update(block)
        if after_digest.hexdigest()!=fingerprint or _fd_stat(f)!=before or _stat(path)!=before:raise ValueError('LIBRARY_NOTE_CHANGED')
    current_available=True
    if variant=='current':
        changed=fingerprint!=resolved['published_info']['sha256']
    else:
        try:
            current_pin=_fingerprint(resolved['current'])
            changed=current_pin!=resolved['published_info']['sha256']
        except FileNotFoundError:
            changed=None;current_available=False
    next_offset=offset+len(data)
    return {'text':text,'offset':offset,'next_offset':next_offset,'has_more':next_offset<total,'total_bytes':total,
            'path':str(path),'variant':variant,'sha256':fingerprint,'changed_since_conversion':changed,'current_available':current_available,
            'provenance':resolved['provenance'],'asset_aliases':resolved['asset_aliases']}

def _fd_stat(f):
    s=os.fstat(f.fileno());return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)

def download(manager,queue,job,variant,sha256):
    if variant not in ('converted','current') or not isinstance(sha256,str) or not re.fullmatch('[a-f0-9]{64}',sha256):
        raise ValueError('LIBRARY_NOTE_PIN_INVALID')
    from .markdown_privacy import read_file, MAX_ASSET_BYTES
    resolved=resolve(manager,queue,job);path=resolved[variant]
    root=resolved['output_root'] if variant=='current' else path.parent
    data=read_file(root,path.relative_to(root).as_posix(),MAX_ASSET_BYTES)
    if hashlib.sha256(data).hexdigest()!=sha256:raise ValueError('LIBRARY_NOTE_CHANGED')
    if variant=='converted' and sha256!=resolved['converted_info']['sha256']:raise ValueError('LIBRARY_RESULT_CHANGED')
    # Keep the user's published document name for either byte-verified view;
    # internal engine artifacts often share the generic name source.md.
    return resolved['current'].name,data


def _fingerprint(path):
    before=_stat(path)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    digest=hashlib.sha256()
    with os.fdopen(fd,'rb') as f:
        if _fd_stat(f)!=before:raise ValueError('LIBRARY_NOTE_CHANGED')
        while block:=f.read(1024*1024):digest.update(block)
        if _fd_stat(f)!=before or _stat(path)!=before:raise ValueError('LIBRARY_NOTE_CHANGED')
    return digest.hexdigest()
