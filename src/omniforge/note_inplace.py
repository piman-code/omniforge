"""In-place note replacement: per-file swaps, journaled renames, explicit recovery.

The whole-tree transaction (note_path_transaction) stages a copy of the entire
folder; that is what bounds it to MAX_ENTRIES/MAX_TREE_BYTES. Here only the files
that change are staged. Each one is checked against its preview pin, written in
private next to the backup, then exchanged with the original by one kernel swap,
so a note is always either its old or its new bytes. The swapped-out original
inode moves into the backup unchanged. Renames run after every swap of the batch,
one by one in a fixed order, each journaled.

finish and rollback read the actual (device, inode) at the source, staged and
backup locations of every file. That, plus the rename journal, names exactly how
far a stopped batch got, so both directions continue from any crash point. Neither
direction ever moves a file whose bytes or identity changed since it was recorded.

Large selections run as several batches (child state folders), each its own
transaction, backup and restore point. Body-only batches never touch links; one
last batch carries every rename together with every note whose links it rewrites.
"""
from __future__ import annotations
import bisect
import ctypes
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import stat
import sys
import uuid

from . import note_path_transaction as tx
from .markdown_privacy import directory_fd

SCHEMA='inplace-v1'
BATCH_LIMIT=1000          # changed notes per batch (a body batch, by subfolder)
# Renames + linked notes that must change together. Links cross every folder of a
# densely linked vault, so this batch is not split: a split would leave links broken
# between batches. A changed note costs about 0.9 KB of transaction record without
# xattrs; MAX_TRANSACTION_RECORD below is the actual guard under the 32 MB read limit.
PATH_BATCH_LIMIT=20000
MAX_CHANGED_BYTES=512*1024*1024
MAX_TRANSACTION_RECORD=24*1024*1024
MAX_LIGHT_ENTRIES=200000
RECORD_KEYS=('entries','renames')   # what note_path_transaction.check_recovery reads before dispatching here

fail=tx.fail
read_json=tx.read_json
journal_write=tx.journal_write
identity=tx.identity


# ---------------------------------------------------------------- primitives

def _rename(a,source,b,target,flag):
    libc=ctypes.CDLL(None,use_errno=True)
    if sys.platform=='darwin':fn=libc.renameatx_np
    elif hasattr(libc,'renameat2'):fn=libc.renameat2
    else:fail('ATOMIC_PUBLICATION_UNAVAILABLE')
    fn.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint];fn.restype=ctypes.c_int
    if fn(a,os.fsencode(source),b,os.fsencode(target),flag):
        code=ctypes.get_errno();raise OSError(code,os.strerror(code))
    os.fsync(a)
    if b!=a:os.fsync(b)


# RENAME_SWAP (darwin) and RENAME_EXCHANGE (linux) are both 2; no-replace is 4 / 1.
SWAP=2
EXCLUSIVE=4 if sys.platform=='darwin' else 1


def parts(rel):
    return tx.safe_parts(rel)


def parent_fd(root,rel,create=False):
    p=parts(rel);return directory_fd(Path(root).joinpath(*p[:-1]),create=create),p[-1]


def ident_at(root,rel):
    """(device, inode) of a regular file at root/rel without following links; None if absent."""
    try:fd,leaf=parent_fd(root,rel)
    except (OSError,ValueError):return None
    try:
        try:value=os.stat(leaf,dir_fd=fd,follow_symlinks=False)
        except FileNotFoundError:return None
        if not stat.S_ISREG(value.st_mode):fail('RECOVERY_SOURCE_CHANGED')
        return identity(value)
    finally:os.close(fd)


def strip(meta):
    return {**meta,'xattrs':{k:v for k,v in meta['xattrs'].items() if k not in tx.OS_MANAGED_XATTRS}}


def strong(root,rel):
    """Bytes, digest and metadata of one no-follow regular single-link file."""
    raw,pin=tx.file_bytes(root,rel)
    return raw,{'identity':pin['identity'][:2],'fields':pin['identity'],'sha256':pin['sha256'],'metadata':pin['metadata']}


def same(actual,expected):
    return (actual['identity']==expected['identity'] and actual['sha256']==expected['sha256']
            and strip(actual['metadata'])==strip(expected['metadata']))


def exchange(a_root,a_rel,b_root,b_rel):
    a,x=parent_fd(a_root,a_rel)
    try:
        b,y=parent_fd(b_root,b_rel)
        try:_rename(a,x,b,y,SWAP)
        finally:os.close(b)
    finally:os.close(a)


def move(a_root,a_rel,b_root,b_rel,expected):
    """No-replace rename of one regular file whose identity is still `expected`."""
    a,x=parent_fd(a_root,a_rel)
    try:
        b,y=parent_fd(b_root,b_rel,create=True)
        try:
            value=os.stat(x,dir_fd=a,follow_symlinks=False)
            if not stat.S_ISREG(value.st_mode) or identity(value)!=expected:fail('RECOVERY_SOURCE_CHANGED')
            _rename(a,x,b,y,EXCLUSIVE)
            if identity(os.stat(y,dir_fd=b,follow_symlinks=False))!=expected:fail('RECOVERY_SOURCE_CHANGED')
        finally:os.close(b)
    finally:os.close(a)


def relocate(path,renames):
    """Where `path` is after applying `renames` in order (each one changes a basename)."""
    return Relocation(renames).at(path)


class Relocation:
    """relocate() over one rename list, indexed once, for any slice renames[start:end].

    Scanning every rename for every path cost entries x renames (and renames^2 in the
    recovery checks): 3,200 notes with 15,000 attachment renames held the interpreter
    for minutes. Only a rename whose old path is the path itself or one of its parent
    folders can move it, so each step looks up those few prefixes and takes the first
    such rename at or after the current position: the same renames, in the same order,
    as the sequential scan.
    """
    def __init__(self,renames):
        self.renames=list(renames);self.by_old={}
        for index,r in enumerate(self.renames):self.by_old.setdefault(_join(r['parent'],r['old']),[]).append(index)

    def at(self,path,start=0,end=None):
        end=len(self.renames) if end is None else end;position=start
        while position<end:
            found=None;parts=path.split('/')
            for depth in range(1,len(parts)+1):
                hits=self.by_old.get('/'.join(parts[:depth]))
                if not hits:continue
                i=bisect.bisect_left(hits,position)
                if i<len(hits) and hits[i]<end and (found is None or hits[i]<found[0]):found=(hits[i],depth)
            if found is None:break
            index,depth=found;r=self.renames[index]
            old=_join(r['parent'],r['old'])
            path=_join(r['parent'],r['new'])+path[len(old):];position=index+1
        return path


def single_links(app,root,rels):
    """Every note this apply would swap has one name; a swap would split a hard link.

    A copy an earlier build left linked to app state is named so the user can release it
    (notes/legacy-copy-links), as the whole-tree transaction does.
    """
    links=None
    for rel in rels:
        fd,leaf=parent_fd(root,rel)
        try:value=os.stat(leaf,dir_fd=fd,follow_symlinks=False)
        finally:os.close(fd)
        if value.st_nlink!=1:
            links=tx.app_linked_files(app) if links is None else links
            fail('TREE_FILE_APP_LINKED' if (value.st_dev,value.st_ino) in links else 'TREE_FILE_UNSUPPORTED')


# ---------------------------------------------------------- light inventory

def light_snapshot(root,limit=MAX_LIGHT_ENTRIES):
    """Stat-only inventory of the whole tree: names, identities, sizes and times.

    No file is read. It detects any added, removed, renamed or rewritten entry
    between the preview and a path batch, which is what link rewriting relies on.
    """
    root=Path(root);fd=directory_fd(root)
    try:root_identity=identity(os.fstat(fd))
    finally:os.close(fd)
    files={};dirs={};total=0
    def walk(folder,prefix=''):
        nonlocal total
        fd=directory_fd(folder)
        try:
            if os.fstat(fd).st_dev!=root_identity[0]:fail('TREE_DEVICE_UNSUPPORTED')
            for name in sorted(os.listdir(fd)):
                rel=prefix+name;tx.safe_parts(rel)
                if len(files)+len(dirs)>=limit:fail('TREE_ENTRY_LIMIT')
                value=os.stat(name,dir_fd=fd,follow_symlinks=False)
                if stat.S_ISDIR(value.st_mode):dirs[rel]=identity(value);walk(folder/name,rel+'/')
                elif stat.S_ISREG(value.st_mode):
                    files[rel]=[value.st_dev,value.st_ino,value.st_size,value.st_mtime_ns,value.st_nlink];total+=value.st_size
                else:fail('TREE_SYMLINK_OR_SPECIAL')
        finally:os.close(fd)
    walk(root)
    return {'root_identity':root_identity,'files':files,'directories':dirs,'bytes':total}


def tree_fits(light):
    """Whether the whole-tree transaction can stage this folder at all."""
    return (len(light['files'])+len(light['directories'])<tx.MAX_ENTRIES and light['bytes']<=tx.MAX_TREE_BYTES
            and all(v[4]==1 for v in light['files'].values()))


def light_validate(root,expected,unrelated=None):
    """Whole-folder check; unrelated(path, is_directory) may accept a difference the apply does not depend on."""
    actual=light_snapshot(root)
    if actual['root_identity']!=expected['root_identity']:fail('SOURCE_CHANGED')
    for kind in ('files','directories'):
        for path in expected[kind].keys()|actual[kind].keys():
            if expected[kind].get(path)!=actual[kind].get(path) and not (unrelated and unrelated(path,kind=='directories')):
                fail('SOURCE_CHANGED')


# --------------------------------------------------------------- planning

def split_by_folder(items,limit=None):
    """Whole subfolders per batch, deeper only where one folder alone is too big."""
    limit=limit or BATCH_LIMIT
    items=sorted(items,key=lambda c:c['path'])
    def units(group,depth):
        if len(group)<=limit:return [group]
        here=[c for c in group if len(PurePosixPath(c['path']).parts)<=depth+1]
        deeper={}
        for c in group:
            if len(PurePosixPath(c['path']).parts)>depth+1:deeper.setdefault(PurePosixPath(c['path']).parts[depth],[]).append(c)
        found=[here[i:i+limit] for i in range(0,len(here),limit)]
        for key in sorted(deeper):found.extend(units(deeper[key],depth+1))
        return sorted(found,key=lambda unit:unit[0]['path'])
    batches=[];current=[]
    for unit in units(items,0):
        if current and len(current)+len(unit)>limit:batches.append(current);current=[]
        current=current+unit
    if current:batches.append(current)
    return batches


def plan_batches(changes,renames):
    linked=[c for c in changes if c['linked']]
    body=[c for c in changes if not c['linked']]
    batches=[{'kind':'body','changes':b,'renames':[]} for b in split_by_folder(body)]
    if renames or linked:
        if len(linked)+len(renames)>PATH_BATCH_LIMIT:fail('PATH_BATCH_LIMIT')
        batches.append({'kind':'paths','changes':linked,'renames':renames})
    for index,batch in enumerate(batches):
        batch['index']=index;batch['count']=len(batches)
        batch['folders']=sorted({PurePosixPath(c['path']).parts[0] if len(PurePosixPath(c['path']).parts)>1 else '' for c in batch['changes']})
    return batches


def summary(batches,changes,renames):
    """What the screen tells the user before applying; limits stay in the details."""
    linked=next((b for b in batches if b['kind']=='paths'),None)
    return {'mode':'inplace','changed_documents':len(changes),'renames':len(renames),'batch_count':len(batches),
            'batch_limit':BATCH_LIMIT,'path_batch_limit':PATH_BATCH_LIMIT,
            'path_batch':{'documents':len(linked['changes']),'renames':len(linked['renames']),'over_batch_limit':len(linked['changes'])+len(linked['renames'])>BATCH_LIMIT} if linked else None,
            'batches':[{'index':b['index'],'kind':b['kind'],'documents':len(b['changes']),'renames':len(b['renames']),'folders':b['folders'][:5],'more_folders':max(0,len(b['folders'])-5)} for b in batches[:50]]}


def child_id(parent,index,count):
    """A single batch is the preview's own record, exactly like a whole-tree apply."""
    return parent if count==1 else hashlib.sha256((parent+':batch:'+str(index)).encode()).hexdigest()[:32]


# ----------------------------------------------------------- one batch

def paths(t):
    backup=Path(t['backup_root'])
    return Path(t['source_root']),backup/'original',backup/'staged-result',backup/'replaced-result'


def check_parents(t):
    source,original,staged,replaced=paths(t)
    for path,key in ((source.parent,'source_parent_identity'),(original.parent,'backup_identity')):
        if key not in t:fail('RECOVERY_RECORD_INVALID')
        fd=directory_fd(path)
        try:
            if identity(os.fstat(fd))!=t[key]:fail('RECOVERY_PARENT_CHANGED')
        finally:os.close(fd)
    fd=directory_fd(source)
    try:
        if identity(os.fstat(fd))!=t['root_identity']:fail('RECOVERY_PARENT_CHANGED')
    finally:os.close(fd)


def stage_batch(app,child,record,source,blobs,batch,selection_fp,parent_id,expected_light=None,unrelated=None):
    """Stage one batch privately and record its transaction; nothing in source moves yet."""
    from . import note_jobs as jobs
    jobs.checkpoint()
    child.mkdir(mode=0o700,exist_ok=True)
    if (child/'transaction.json').exists():fail('RECOVERY_REQUIRED')
    if (child/'replace-stage.json').exists():
        planned=read_json(child,'replace-stage.json')
        if planned['selection_fingerprint']!=selection_fp:fail('SELECTION_STALE')
        backup=Path(planned['backup'])
        if identity(backup.stat())!=planned['identity']:fail('OUTPUT_CHANGED')
    else:
        if record.get('create_backup',True):
            backup=tx.backup_folder(app,child.name,source)
            tx.register_backup(backup,source)
        else:
            backup=child/'replace-work';backup.mkdir(mode=0o700,exist_ok=True)
            fd=directory_fd(backup)
            try:
                if os.listdir(fd) or stat.S_IMODE(os.fstat(fd).st_mode)!=0o700:fail('OUTPUT_CHANGED')
                if os.fstat(fd).st_dev!=source.stat().st_dev:fail('BACKUP_VOLUME_MISMATCH')
            finally:os.close(fd)
        journal_write(child,'replace-stage.json',{'backup':str(backup),'identity':identity(backup.stat()),'selection_fingerprint':selection_fp,'parent':parent_id,'index':batch['index']})
    staged_root=backup/'staged-result'
    fd=directory_fd(staged_root,create=True);os.close(fd)
    entries=[]
    for change in batch['changes']:
        jobs.checkpoint()
        path=change['path']
        single_links(app,source,[path])
        raw,original=strong(source,path)
        expected=record['sources'][path]
        if original['identity']!=expected['identity'][:2] or original['sha256']!=change['source_sha256']:fail('SOURCE_CHANGED')
        new=blobs(change['sha256'])
        if ident_at(staged_root,path) is None:
            # Write beside the batch, then publish without replacement: a crash
            # never leaves half a staged note under its final staged name.
            temporary='.pending-'+uuid.uuid4().hex
            tx.write_file(staged_root,temporary,new,0o600)
            tx.restore_metadata(staged_root/temporary,original['metadata'])
            a=directory_fd(staged_root);b,leaf=parent_fd(staged_root,path,create=True)
            try:_rename(a,temporary,b,leaf,EXCLUSIVE)
            finally:os.close(b);os.close(a)
        _,staged=strong(staged_root,path)
        if staged['sha256']!=change['sha256'] or strip(staged['metadata'])!=strip(original['metadata']):fail('OUTPUT_CHANGED')
        entries.append({'path':path,'final':change['final'],'original':original,'staged':staged})
        jobs.completed_file(staged_root/path)
    by_path={e['path']:e for e in entries}
    renames=[]
    for r in batch['renames']:
        old=posixpath.join(r['parent'],r['old']) if r['parent'] else r['old']
        # A swapped note is renamed as its new inode.
        renames.append({**r,'identity':by_path[old]['staged']['identity'] if old in by_path else r['identity']})
    if expected_light is not None:light_validate(source,expected_light,unrelated)
    # Every original is read again right before the transaction is recorded.
    for e in entries:
        if not same(strong(source,e['path'])[1],e['original']):fail('SOURCE_CHANGED')
    source_parent=directory_fd(source.parent);backup_fd=directory_fd(backup);root_fd=directory_fd(source)
    try:
        if identity(os.fstat(source_parent))!=record['source_parent_identity'] or identity(os.fstat(root_fd))!=record['root_identity']:fail('ROOT_CHANGED')
        parents={'source_parent_identity':record['source_parent_identity'],'backup_identity':identity(os.fstat(backup_fd)),'root_identity':record['root_identity']}
    finally:os.close(root_fd);os.close(backup_fd);os.close(source_parent)
    # Swaps and renames touch their folders' times; both directions put them back,
    # as the whole-tree transaction restores every folder's metadata.
    folders={posixpath.dirname(e['path']) for e in entries}|{r['parent'] for r in renames}|{_join(r['parent'],r['old']) for r in renames if r['kind']=='dir'}
    times={}
    for rel in sorted(folders):
        fd=directory_fd(Path(source).joinpath(*PurePosixPath(rel).parts) if rel else Path(source))
        try:times[rel]=os.fstat(fd).st_mtime_ns
        finally:os.close(fd)
    t={'schema':SCHEMA,**parents,'directory_times':times,'preview_id':child.name,'source_root':str(source),'backup_root':str(backup),
       'entries':entries,'renames':renames,'selection_fingerprint':selection_fp,'create_backup':record.get('create_backup',True),
       'batch':{'parent':parent_id,'index':batch['index'],'count':batch['count'],'kind':batch['kind']} if child.name!=parent_id else None,
       'created_at':datetime.now(timezone.utc).isoformat()}
    t['result']=result(t)
    # Recovery reads this record back (32 MB read limit); one that could not be read
    # could not be finished or rolled back, so it is refused before anything moves.
    if len(tx.encoded(t))>MAX_TRANSACTION_RECORD:fail('TRANSACTION_RECORD_LIMIT')
    journal_write(backup,'operation.json',{'preview_id':child.name,'parent':parent_id,'source_root':str(source),'state_record':str(child)})
    journal_write(child,'transaction.json',t)
    return t


def result(t,state='completed'):
    source,original,staged,replaced=paths(t);backup=t.get('create_backup',True)
    return {'state':state,'save_mode':'replace','output_root':str(source),'source_preserved':False,
            'create_backup':backup,'original_backed_up':backup,
            'backup':{'path':str(original) if backup else None,'registered':backup},
            'recovery':{'id':t['preview_id'],'status':state,'rollback_available':backup},
            'documents':[{'id':hashlib.sha256(e['path'].encode()).hexdigest()[:32],'path':e['final']} for e in t['entries']],
            'renames':len(t['renames']),'batch':t.get('batch'),'created_at':t.get('created_at')}


def write_progress(folder,applied):
    """Replace the rename journal atomically; a crash leaves the old or the new count."""
    temporary='.journal-'+uuid.uuid4().hex+'.json'
    tx.write_file(folder,temporary,tx.encoded({'applied':applied}))
    fd=directory_fd(folder)
    try:
        os.rename(temporary,'renames-progress.json',src_dir_fd=fd,dst_dir_fd=fd);os.fsync(fd)
    finally:os.close(fd)


def _progress(folder):
    try:return read_json(folder,'renames-progress.json')['applied']
    except FileNotFoundError:return None


def _rename_state(source,renames,k):
    """'old', 'new' or None for rename k while renames[:k] are applied."""
    r=renames[k]
    parent=Path(source).joinpath(*PurePosixPath(r['parent']).parts) if r['parent'] else Path(source)
    try:fd=directory_fd(parent)
    except (OSError,ValueError):return None
    try:
        for name,state in ((r['old'],'old'),(r['new'],'new')):
            try:value=os.stat(name,dir_fd=fd,follow_symlinks=False)
            except FileNotFoundError:continue
            if identity(value)==r['identity'] and (stat.S_ISDIR(value.st_mode) if r['kind']=='dir' else stat.S_ISREG(value.st_mode)):return state
        return None
    finally:os.close(fd)


def applied_renames(folder,t,rolling=False):
    """How many renames are applied now; resolves the one a crash may have left unjournaled."""
    source=paths(t)[0];renames=t['renames'];k=_progress(folder)
    if k is None:return None
    if rolling and k>0 and _rename_state(source,renames,k-1)=='old':return k-1
    if k<len(renames) and _rename_state(source,renames,k)=='new':return k+1
    return k


def _do_rename(source,r,forward):
    parent=Path(source).joinpath(*PurePosixPath(r['parent']).parts) if r['parent'] else Path(source)
    a,b=(r['old'],r['new']) if forward else (r['new'],r['old'])
    fd=directory_fd(parent)
    try:
        value=os.stat(a,dir_fd=fd,follow_symlinks=False)
        if identity(value)!=r['identity']:fail('RECOVERY_SOURCE_CHANGED')
        _rename(fd,a,fd,b,EXCLUSIVE)
        if identity(os.stat(b,dir_fd=fd,follow_symlinks=False))!=r['identity']:fail('RECOVERY_SOURCE_CHANGED')
    finally:os.close(fd)


def _states(t,k):
    """Per entry: (location in source, ids at source/staged/original/replaced)."""
    source,original,staged,replaced=paths(t);moves=Relocation(t['renames'])
    for e in t['entries']:
        here=moves.at(e['path'],0,k or 0)
        yield e,here,(ident_at(source,here),ident_at(staged,e['path']),ident_at(original,e['path']),ident_at(replaced,e['path']))


def check_record(t):
    """Every path in a recorded batch stays a plain relative path; names have no separator."""
    for e in t['entries']:parts(e['path']);parts(e['final'])
    for r in t['renames']:
        if r['parent']:parts(r['parent'])
        for leaf in (r['old'],r['new']):
            if len(parts(leaf))!=1:fail('RECOVERY_RECORD_INVALID')
    for rel in t.get('directory_times',{}):
        if rel:parts(rel)


def finish_plan(folder,t):
    """Every check finish() makes before moving anything; raises on any change."""
    check_record(t);check_parents(t)
    source,original,staged,replaced=paths(t)
    if (folder/'rollback-intent.json').exists():fail('RECOVERY_ROLLBACK_PENDING')
    k=applied_renames(folder,t)
    for e,here,(src,stg,org,_) in _states(t,k):
        O,S=e['original']['identity'],e['staged']['identity']
        if src==O and stg==S and org is None and k is None:
            if not same(strong(source,here)[1],e['original']):fail('SOURCE_CHANGED')
            if not same(strong(staged,e['path'])[1],e['staged']):fail('RECOVERY_BACKUP_CHANGED')
        elif src==S and stg==O and org is None and k is None:
            if not same(strong(source,here)[1],e['staged']):fail('RECOVERY_SOURCE_CHANGED')
            if not same(strong(staged,e['path'])[1],e['original']):fail('RECOVERY_BACKUP_CHANGED')
        elif src==S and org==O and stg is None:
            if not same(strong(source,here)[1],e['staged']):fail('RECOVERY_SOURCE_CHANGED')
        else:fail('RECOVERY_SOURCE_CHANGED')
    renames=t['renames']
    if k is None:
        # Nothing renamed yet: every rename finds its entry at the old name and a free new name.
        # A changed note may already be swapped (a stop mid-commit): its old name holds O or S.
        swapped={e['path']:(e['original']['identity'],e['staged']['identity']) for e in t['entries']}
        for r in renames:
            old=_join(r['parent'],r['old'])
            if not any(_entry(source,old,ident,r['kind']) is True for ident in swapped.get(old,(r['identity'],))):fail('SOURCE_CHANGED')
            if _entry(source,_join(r['parent'],r['new']),None,r['kind']) is not None:fail('NAME_COLLISION')
    elif k<len(renames) and _rename_state(source,renames,k)!='old':fail('RECOVERY_SOURCE_CHANGED')
    return k


def _join(parent,leaf):
    return posixpath.join(parent,leaf) if parent else leaf


def _entry(root,rel,expected,kind):
    """True if rel holds `expected` of that kind, None if nothing is there, False otherwise."""
    parent,leaf=posixpath.split(rel)
    try:fd=directory_fd(Path(root).joinpath(*PurePosixPath(parent).parts) if parent else Path(root))
    except (OSError,ValueError):return False
    try:
        try:value=os.stat(leaf,dir_fd=fd,follow_symlinks=False)
        except FileNotFoundError:return None
        return identity(value)==expected and (stat.S_ISDIR(value.st_mode) if kind=='dir' else stat.S_ISREG(value.st_mode))
    finally:os.close(fd)


def _commit_entry(t,e):
    source,original,staged,replaced=paths(t)
    O,S=e['original']['identity'],e['staged']['identity'];p=e['path']
    src,stg,org=ident_at(source,p),ident_at(staged,p),ident_at(original,p)
    if src==O and stg==S and org is None:
        if not same(strong(source,p)[1],e['original']):fail('SOURCE_CHANGED')
        if not same(strong(staged,p)[1],e['staged']):fail('RECOVERY_BACKUP_CHANGED')
        exchange(staged,p,source,p)
        src,stg=ident_at(source,p),ident_at(staged,p)
        if src!=S or stg!=O or not same(strong(staged,p)[1],e['original']):
            # Something wrote between the check and the swap: put it back in place.
            exchange(staged,p,source,p);fail('SOURCE_CHANGED')
    if src==S and stg==O and org is None:
        if not same(strong(staged,p)[1],e['original']):fail('RECOVERY_BACKUP_CHANGED')
        move(staged,p,original,p,O);stg,org=None,O
    if not (src==S and org==O and stg is None):fail('RECOVERY_SOURCE_CHANGED')


def finish(app,folder,t,reconcile=True):
    from . import note_jobs as jobs
    completed=tx.receipt(folder,'transaction-completed.json','completed')
    if not t.get('create_backup',True) and completed is not None:
        discard_temporary_original(folder,t);return completed
    k=finish_plan(folder,t)
    source=paths(t)[0]
    if k is None:
        for e in t['entries']:jobs.checkpoint();_commit_entry(t,e)
        write_progress(folder,0);k=0
    for index in range(k,len(t['renames'])):
        _do_rename(source,t['renames'][index],True)
        write_progress(folder,index+1)
    restore_times(t,t['renames'])
    verify_final(t)
    if reconcile:
        from . import batch_note_reconcile as reconciler
        reconciler.reconcile(app,folder,t)
    value=t['result']
    tx.save_receipt(folder,'transaction-completed.json',value)
    discard_temporary_original(folder,t)
    return value


def restore_times(t,applied):
    source=paths(t)[0];moves=Relocation(applied)
    for rel,value in t.get('directory_times',{}).items():
        here=moves.at(rel) if rel else rel
        fd=directory_fd(Path(source).joinpath(*PurePosixPath(here).parts) if here else Path(source))
        try:os.utime(fd,ns=(value,value))
        finally:os.close(fd)


def verify_final(t,later=()):
    """Every entry holds its staged bytes at its final place; `later` are renames of later batches."""
    source=paths(t)[0];moves=Relocation(list(t['renames'])+list(later))
    for e in t['entries']:
        if not same(strong(source,moves.at(e['path']))[1],e['staged']):fail('RECOVERY_SOURCE_CHANGED')
    for index,r in enumerate(t['renames']):
        if _entry(source,moves.at(_join(r['parent'],r['new']),index+1),r['identity'],r['kind']) is not True:fail('RECOVERY_SOURCE_CHANGED')


def discard_temporary_original(folder,t):
    """Without a backup, drop only this committed batch's verified private originals."""
    if t.get('create_backup',True):return
    source,original,staged,replaced=paths(t)
    if Path(t['backup_root'])!=folder/'replace-work':fail('RECOVERY_RECORD_INVALID')
    if tx.receipt(folder,'transaction-completed.json','completed') is None:fail('RECOVERY_REQUIRED')
    check_parents(t);verify_final(t)
    for e in t['entries']:
        if ident_at(original,e['path']) is None:continue
        if not same(strong(original,e['path'])[1],e['original']):fail('RECOVERY_BACKUP_CHANGED')
        fd,leaf=parent_fd(original,e['path'])
        try:os.unlink(leaf,dir_fd=fd);os.fsync(fd)
        finally:os.close(fd)
    # Then the folders this batch made inside its private work area, deepest first, only when empty.
    made={str(PurePosixPath(e['path']).parent) for e in t['entries']}
    made={str(p) for m in made for p in (PurePosixPath(m),*PurePosixPath(m).parents) if str(p)!='.'}
    for rel in sorted(made,key=lambda v:(-v.count('/'),v))+['']:
        target=original.joinpath(*PurePosixPath(rel).parts) if rel else original
        if not target.exists():continue
        fd=directory_fd(target.parent)
        try:
            try:os.rmdir(target.name,dir_fd=fd);os.fsync(fd)
            except OSError:pass
        finally:os.close(fd)
    journal_write(folder,'temporary-original-discarded.json',{'completed':True})


def later_batch_applied(folder,t):
    """A later batch of the same run that is still applied (not rolled back)."""
    batch=t.get('batch') or {}
    if not batch.get('parent'):return False
    try:plan=read_json(folder.parent/batch['parent'],'batches.json')
    except (OSError,ValueError):return False
    for key in plan.get('children',[])[batch['index']+1:]:
        other=folder.parent/key
        if (other/'transaction.json').exists() and tx.receipt(other,'transaction-rolled-back.json','rolled_back') is None:return True
    return False


def rollback_plan(folder,t):
    if not t.get('create_backup',True) and tx.receipt(folder,'transaction-completed.json','completed') is not None:fail('RECOVERY_UNAVAILABLE')
    # Batches undo newest first: a later batch may have renamed or rewritten these notes again.
    if later_batch_applied(folder,t) and not (folder/'rollback-intent.json').exists():fail('RECOVERY_LATER_BATCH_APPLIED')
    check_record(t);check_parents(t)
    source,original,staged,replaced=paths(t)
    k=applied_renames(folder,t,rolling=(folder/'rollback-intent.json').exists())
    moves=Relocation(t['renames'])
    for index in range(k or 0):
        r=t['renames'][index]
        # Applied renames still hold their entry, and the old name is still free.
        if _entry(source,moves.at(_join(r['parent'],r['new']),index+1,k),r['identity'],r['kind']) is not True:fail('RECOVERY_SOURCE_CHANGED')
        if _entry(source,moves.at(_join(r['parent'],r['old']),index+1,k),None,r['kind']) is not None:fail('RECOVERY_SOURCE_CHANGED')
    for e,here,(src,stg,org,rep) in _states(t,k):
        O,S=e['original']['identity'],e['staged']['identity']
        if src==S:
            # Rolling back never overwrites a note edited after it was applied.
            if not same(strong(source,here)[1],e['staged']):fail('RECOVERY_SOURCE_CHANGED')
            held=original if org==O else staged if stg==O else None
            if held is None:fail('RECOVERY_BACKUP_CHANGED')
            if not same(strong(held,e['path'])[1],e['original']):fail('RECOVERY_BACKUP_CHANGED')
        elif src==O:continue
        else:fail('RECOVERY_SOURCE_CHANGED')
    return k


def rollback(app,folder,t):
    from . import batch_note_reconcile as reconcile
    parent=(t.get('batch') or {}).get('parent')
    # A single-batch apply is its preview's own record, so its scan rebase is restored like a whole-tree one.
    with app.markdown_batch.lock:
        reconcile.rollback_guard(app,t['preview_id'])
        restore_parent=bool(parent) and not siblings_applied(app,parent,t['preview_id'])
        if restore_parent:reconcile.rollback_guard(app,parent)
        value=_rollback(app,folder,t)
        reconcile.restore(app,t['preview_id'])
        if restore_parent:reconcile.restore(app,parent)
        return value


def _rollback(app,folder,t):
    done=tx.receipt(folder,'transaction-rolled-back.json','rolled_back')
    if done is not None:return done
    k=rollback_plan(folder,t)
    source,original,staged,replaced=paths(t)
    if not (folder/'rollback-intent.json').exists():journal_write(folder,'rollback-intent.json',{'confirmed':True})
    for index in reversed(range(k or 0)):
        _do_rename(source,t['renames'][index],False)
        write_progress(folder,index)
    for e in reversed(t['entries']):
        O,S=e['original']['identity'],e['staged']['identity'];p=e['path']
        src,stg,org=ident_at(source,p),ident_at(staged,p),ident_at(original,p)
        if src==S and org==O:
            exchange(original,p,source,p);src,org=ident_at(source,p),ident_at(original,p)
        elif src==S and stg==O:
            exchange(staged,p,source,p);src,stg=ident_at(source,p),ident_at(staged,p)
        if src!=O:fail('RECOVERY_SOURCE_CHANGED')
        if org==S:move(original,p,replaced,p,S)
    for e in t['entries']:
        if not same(strong(source,e['path'])[1],e['original']):fail('RECOVERY_SOURCE_CHANGED')
    restore_times(t,[])
    value={**result(t,'rolled_back'),'source_preserved':True,'backup':{'path':str(replaced),'registered':t.get('create_backup',True)},
           'recovery':{'id':t['preview_id'],'status':'rolled_back','rollback_available':False}}
    tx.save_receipt(folder,'transaction-rolled-back.json',value)
    return value


def siblings_applied(app,parent,own):
    from . import note_operations as notes
    root=notes.state_root(app)
    try:plan=read_json(root/parent,'batches.json')
    except (OSError,ValueError):return False
    for key in plan.get('children',[]):
        if key==own:continue
        folder=root/key
        if not (folder/'transaction.json').exists():continue
        if tx.receipt(folder,'transaction-rolled-back.json','rolled_back') is None:return True
    return False


def pending_child(app,parent):
    """A batch of this run that stopped between recording its transaction and its receipt."""
    from . import note_operations as notes
    root=notes.state_root(app)
    try:plan=read_json(root/parent,'batches.json')
    except (OSError,ValueError):return False
    for key in plan.get('children',[]):
        folder=root/key
        if ((folder/'transaction.json').exists() and tx.receipt(folder,'transaction-completed.json','completed') is None
                and tx.receipt(folder,'transaction-rolled-back.json','rolled_back') is None):return True
    return False


# ---------------------------------------------------------- recovery views

def list_record(folder,t):
    source,original,staged,replaced=paths(t)
    rolled=tx.receipt(folder,'transaction-rolled-back.json','rolled_back') is not None
    done=tx.receipt(folder,'transaction-completed.json','completed') is not None
    intent=(folder/'rollback-intent.json').exists()
    backup=t.get('create_backup',True)
    return {'preview_id':t['preview_id'],'state':'rolled_back' if rolled else 'completed' if done else 'recovery_needed',
            'source_root':str(source),'backup_root':str(original) if backup else None,'create_backup':backup,
            'can_finish':not rolled and not intent and (not done or not backup and original.exists() and not (folder/'temporary-original-discarded.json').exists()),
            'can_rollback':not rolled and not (done and not backup),
            'batch':t.get('batch'),'transaction_kind':'inplace',
            'message':'복구 시 바뀐 파일과 백업이 그대로인지 다시 확인합니다.'}


def check(folder,t):
    import re
    state='rolled_back' if tx.receipt(folder,'transaction-rolled-back.json','rolled_back') is not None else 'completed' if tx.receipt(folder,'transaction-completed.json','completed') is not None else 'recovery_needed'
    value={'state':state}
    def finish_probe(folder,t):
        if not t.get('create_backup',True) and state=='completed':return
        if state=='completed':verify_final(t);return
        finish_plan(folder,t)
    for name,probe in (('finish',finish_probe),('rollback',rollback_plan)):
        if state=='rolled_back':value[name]={'ok':False,'code':'NOTE_OPERATIONS_RECOVERY_UNAVAILABLE'};continue
        try:probe(folder,t);value[name]={'ok':True,'code':None}
        except ValueError as exc:value[name]={'ok':False,'code':str(exc) if re.fullmatch(r'NOTE_OPERATIONS_[A-Z0-9_]+',str(exc)) else 'NOTE_OPERATIONS_RECOVERY_RECORD_INVALID'}
        except (OSError,KeyError,TypeError):value[name]={'ok':False,'code':'NOTE_OPERATIONS_IO_ERROR'}
    return value


def verify_run(app,run):
    """Every batch of a split apply is committed and still holds what it wrote."""
    from . import note_operations as notes
    runs=[]
    for key in run['children']:
        folder=notes.state_root(app)/key
        if tx.receipt(folder,'transaction-completed.json','completed') is None:fail('RECOVERY_REQUIRED')
        runs.append(read_json(folder,'transaction.json'))
    for index,t in enumerate(runs):verify_final(t,[r for later in runs[index+1:] for r in later['renames']])
