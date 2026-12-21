"""Whole-tree path edits, durable same-volume replacement and explicit recovery.

Only called after note_operations preview/review. Optional registered backups
retain old trees; without backup, verified temporary recovery trees are discarded
after commit. Recovery never overwrites edits.
"""
from __future__ import annotations
import base64
import ctypes
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import uuid
from datetime import datetime, timezone, timedelta
from .markdown_privacy import directory_fd

MAX_ENTRIES=10000
MAX_TREE_BYTES=512*1024*1024
MAX_ASSET_BYTES=128*1024*1024


def fail(code):raise ValueError('NOTE_OPERATIONS_'+code)
def encoded(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
def sha(v):return hashlib.sha256(v).hexdigest()
def identity(s):return [s.st_dev,s.st_ino]
def fields(s):return [s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns,stat.S_IMODE(s.st_mode)]


def attributes(path):
    if sys.platform!='darwin':return {k:os.getxattr(path,k,follow_symlinks=False) for k in os.listxattr(path,follow_symlinks=False)}
    lib=ctypes.CDLL(None,use_errno=True);lib.flistxattr.argtypes=[ctypes.c_int,ctypes.c_void_p,ctypes.c_size_t,ctypes.c_int];lib.flistxattr.restype=ctypes.c_ssize_t
    lib.fgetxattr.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_void_p,ctypes.c_size_t,ctypes.c_uint32,ctypes.c_int];lib.fgetxattr.restype=ctypes.c_ssize_t
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW);result={}
    try:
        size=lib.flistxattr(fd,None,0,0)
        if size<0:raise OSError(ctypes.get_errno(),'xattr list failed')
        if size>2*1024*1024:fail('TREE_METADATA_LIMIT')
        buf=ctypes.create_string_buffer(size)
        if lib.flistxattr(fd,buf,size,0)!=size:fail('SOURCE_CHANGED')
        total=0
        for key in buf.raw.split(b'\0'):
            if not key:continue
            length=lib.fgetxattr(fd,key,None,0,0,0);total+=max(length,0)
            if length<0:raise OSError(ctypes.get_errno(),'xattr read failed')
            if total>2*1024*1024:fail('TREE_METADATA_LIMIT')
            data=ctypes.create_string_buffer(length)
            if lib.fgetxattr(fd,key,data,length,0,0)!=length:fail('SOURCE_CHANGED')
            result[os.fsdecode(key)]=data.raw
    finally:os.close(fd)
    return result


def set_attribute(path,key,value):
    if sys.platform!='darwin':return os.setxattr(path,key,value,follow_symlinks=False)
    lib=ctypes.CDLL(None,use_errno=True);lib.fsetxattr.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_void_p,ctypes.c_size_t,ctypes.c_uint32,ctypes.c_int];lib.fsetxattr.restype=ctypes.c_int
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    try:
        if lib.fsetxattr(fd,os.fsencode(key),value,len(value),0,0):raise OSError(ctypes.get_errno(),'xattr write failed')
    finally:os.close(fd)


def metadata(path):
    path=Path(path)
    # macOS extended ACLs require a richer copy contract; reject before mutation.
    if sys.platform=='darwin':
        lib=ctypes.CDLL(None,use_errno=True)
        lib.acl_get_file.argtypes=[ctypes.c_char_p,ctypes.c_int];lib.acl_get_file.restype=ctypes.c_void_p
        lib.acl_get_entry.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.POINTER(ctypes.c_void_p)];lib.acl_get_entry.restype=ctypes.c_int
        lib.acl_free.argtypes=[ctypes.c_void_p]
        acl=lib.acl_get_file(os.fsencode(path),0x100)
        if acl:
            try:
                entry=ctypes.c_void_p()
                if lib.acl_get_entry(acl,0,ctypes.byref(entry))==0:fail('TREE_ACL_UNSUPPORTED')
            finally:lib.acl_free(acl)
    attrs={};size=0
    for key,value in attributes(path).items():
        size+=len(value)
        if size>2*1024*1024:fail('TREE_METADATA_LIMIT')
        attrs[key]=base64.b64encode(value).decode()
    info=path.lstat()
    return {'mode':stat.S_IMODE(info.st_mode),'mtime_ns':info.st_mtime_ns,'xattrs':attrs}


def restore_metadata(path,value):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    try:os.fchmod(fd,value['mode'])
    finally:os.close(fd)
    for key,raw in value['xattrs'].items():set_attribute(path,key,base64.b64decode(raw))
    os.utime(path,ns=(value['mtime_ns'],value['mtime_ns']),follow_symlinks=False)


def safe_parts(name):
    p=Path(name)
    if p.is_absolute() or not name or any(v in ('','..','.') for v in name.split('/')) or '\\' in name or any(ord(c)<32 for c in name):fail('PATH_INVALID')
    return p.parts


def file_bytes(root,name):
    parts=safe_parts(name);fd=directory_fd(Path(root).joinpath(*parts[:-1]))
    try:return pinned_file(fd,parts[-1],Path(root)/name)
    finally:os.close(fd)


def pinned_file(fd,leaf,path):
    """Read one no-follow regular file from an already verified parent fd."""
    f=os.open(leaf,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
    try:
        before=os.fstat(f)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink!=1:fail('TREE_FILE_UNSUPPORTED')
        if before.st_size>MAX_ASSET_BYTES:fail('TREE_FILE_LIMIT')
        with os.fdopen(os.dup(f),'rb') as h:raw=h.read(MAX_ASSET_BYTES+1)
        if fields(before)!=fields(os.fstat(f)) or len(raw)!=before.st_size:fail('SOURCE_CHANGED')
        return raw,{'sha256':sha(raw),'identity':fields(before),'metadata':metadata(path)}
    finally:os.close(f)


def app_linked_files(app):
    """MD batch stage files an earlier build left hard-linked to the copies it published.

    Returns {(st_dev, st_ino): (journal, name)} for regular `.pending` files in
    the app's own `markdown-batch/recovery-*` folders that still have a second name.
    """
    root=Path(app.markdown_batch.root);found={}
    try:fd=directory_fd(root)
    except (OSError,ValueError):return found
    try:
        for journal in sorted(os.listdir(fd)):
            if not journal.startswith('recovery-'):continue
            try:jfd=directory_fd(root/journal)
            except (OSError,ValueError):continue
            try:
                for name in os.listdir(jfd):
                    if not name.endswith('.pending'):continue
                    value=os.stat(name,dir_fd=jfd,follow_symlinks=False)
                    if stat.S_ISREG(value.st_mode) and value.st_nlink>1:found[(value.st_dev,value.st_ino)]=(journal,name)
            finally:os.close(jfd)
    finally:os.close(fd)
    return found


def snapshot(root,app_links=None):
    root=Path(root);fd=directory_fd(root)
    try:root_identity=identity(os.fstat(fd))
    finally:os.close(fd)
    files={};dirs={};total=0
    def walk(folder,prefix=''):
        nonlocal total
        fd=directory_fd(folder)
        try:
            parent_before=os.fstat(fd)
            if parent_before.st_dev!=root_identity[0]:fail('TREE_DEVICE_UNSUPPORTED')
            for name in sorted(os.listdir(fd)):
                rel=prefix+name;safe_parts(rel)
                before=os.stat(name,dir_fd=fd,follow_symlinks=False)
                if len(files)+len(dirs)>=MAX_ENTRIES:fail('TREE_ENTRY_LIMIT')
                if stat.S_ISDIR(before.st_mode):
                    dirs[rel]={'identity':identity(before),'mode':stat.S_IMODE(before.st_mode),'metadata':metadata(folder/name)};walk(folder/name,rel+'/')
                elif stat.S_ISREG(before.st_mode):
                    # The walk already holds this folder through directory_fd;
                    # the pin's inode identity and the folder recheck below
                    # still reject any swap, so reopening the chain adds nothing.
                    try:raw,pin=pinned_file(fd,name,folder/name)
                    except ValueError as exc:
                        # Name a copy an earlier build left linked to its app-state stage, so the user can release it.
                        if app_links and str(exc).endswith('TREE_FILE_UNSUPPORTED') and before.st_nlink!=1 and (before.st_dev,before.st_ino) in app_links:fail('TREE_FILE_APP_LINKED')
                        raise
                    total+=len(raw)
                    if total>MAX_TREE_BYTES:fail('TREE_BYTES_LIMIT')
                    files[rel]=pin
                else:fail('TREE_SYMLINK_OR_SPECIAL')
                if (before.st_dev,before.st_ino)!=(os.stat(name,dir_fd=fd,follow_symlinks=False).st_dev,os.stat(name,dir_fd=fd,follow_symlinks=False).st_ino):fail('SOURCE_CHANGED')
            after=os.fstat(fd)
            if identity(parent_before)!=identity(after) or parent_before.st_mtime_ns!=after.st_mtime_ns:fail('SOURCE_CHANGED')
            # metadata() reads by path; one chain check per folder keeps the
            # ancestor-symlink detection the per-file directory_fd used to give.
            if any(x.is_symlink() for x in (folder,*folder.parents)):fail('SOURCE_CHANGED')
        finally:os.close(fd)
    walk(root)
    return {'root_identity':root_identity,'root_metadata':metadata(root),'files':files,'directories':dirs,'bytes':total}


# macOS restamps this OS-managed xattr on a directory renamed by a differently
# signed app (for example after an app update); it is not user data.
OS_MANAGED_XATTRS=('com.apple.provenance',)


def comparable(tree):
    def strip(meta):return {**meta,'xattrs':{k:v for k,v in meta['xattrs'].items() if k not in OS_MANAGED_XATTRS}}
    return {**tree,'root_metadata':strip(tree['root_metadata']),
            'files':{k:{**v,'metadata':strip(v['metadata'])} for k,v in tree['files'].items()},
            'directories':{k:{**v,'metadata':strip(v['metadata'])} for k,v in tree['directories'].items()}}


def validate(root,expected,code='SOURCE_CHANGED'):
    if comparable(snapshot(root))!=comparable(expected):fail(code)


def write_file(root,name,raw,mode=0o600):
    parts=safe_parts(name);fd=directory_fd(Path(root).joinpath(*parts[:-1]),create=True)
    try:
        out=os.open(parts[-1],os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode,dir_fd=fd)
        with os.fdopen(out,'wb') as h:h.write(raw);h.flush();os.fchmod(h.fileno(),mode);os.fsync(h.fileno())
        os.fsync(fd)
    finally:os.close(fd)


def read_json(folder,name):
    from .markdown_privacy import read_file
    return json.loads(read_file(folder,name,32*1024*1024))


def rename_journal(folder,source,target):
    fd=directory_fd(folder)
    try:
        value=os.stat(source,dir_fd=fd,follow_symlinks=False)
        if not stat.S_ISREG(value.st_mode) or value.st_nlink!=1:fail('RECOVERY_RECORD_INVALID')
        lib=ctypes.CDLL(None,use_errno=True)
        if sys.platform=='darwin':fn=lib.renameatx_np;flag=4
        elif hasattr(lib,'renameat2'):fn=lib.renameat2;flag=1
        else:fail('ATOMIC_PUBLICATION_UNAVAILABLE')
        fn.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint];fn.restype=ctypes.c_int
        if fn(fd,os.fsencode(source),fd,os.fsencode(target),flag):
            code=ctypes.get_errno();raise OSError(code,os.strerror(code))
        os.fsync(fd)
    finally:os.close(fd)


def journal_write(folder,name,value):
    # A crash can leave only a private temporary file, never half a final JSON.
    temporary='.journal-'+uuid.uuid4().hex+'.json'
    write_file(folder,temporary,encoded(value))
    rename_journal(folder,temporary,name)


def receipt(folder,name,state):
    try:value=read_json(folder,name)
    except (OSError,ValueError):return None
    if not isinstance(value,dict) or value.get('state')!=state or value.get('save_mode')!='replace':return None
    recovery=value.get('recovery')
    if not isinstance(recovery,dict) or recovery.get('status')!=state:return None
    return value


def save_receipt(folder,name,value):
    if (folder/name).exists():
        try:current=read_json(folder,name)
        except (OSError,ValueError):current=None
        if current==value:return
        # Actual tree pins have already been verified by finish/rollback.
        # Preserve interrupted or malformed records instead of overwriting them.
        rename_journal(folder,name,name+'.preserved-'+uuid.uuid4().hex)
    journal_write(folder,name,value)


def move_exclusive(source,target,expected):
    """No-follow parents, identity recheck and kernel no-replace rename."""
    source,target=Path(source),Path(target)
    a=directory_fd(source.parent);b=directory_fd(target.parent)
    try:
        value=os.stat(source.name,dir_fd=a,follow_symlinks=False)
        if not stat.S_ISDIR(value.st_mode) or identity(value)!=expected:fail('SOURCE_CHANGED')
        libc=ctypes.CDLL(None,use_errno=True)
        if sys.platform=='darwin':fn=libc.renameatx_np;flag=4
        elif hasattr(libc,'renameat2'):fn=libc.renameat2;flag=1
        else:fail('ATOMIC_PUBLICATION_UNAVAILABLE')
        fn.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint];fn.restype=ctypes.c_int
        if fn(a,os.fsencode(source.name),b,os.fsencode(target.name),flag):
            code=ctypes.get_errno();raise OSError(code,os.strerror(code))
        os.fsync(a);os.fsync(b)
        actual=os.stat(target.name,dir_fd=b,follow_symlinks=False)
        if not stat.S_ISDIR(actual.st_mode) or identity(actual)!=expected:fail('RECOVERY_SOURCE_CHANGED')
    finally:os.close(b);os.close(a)


def installed_state_root():
    """The state root named by the native-config.json of the app bundle this code runs from.

    Only code inside an `.app` bundle's Contents/Resources/candidate has one; that
    file is what the native host used to start this server (OmniForge.swift
    startBackend passes its state_root as --state-root). It must also turn on
    user folder selection, as the user's installed app does. None otherwise.
    """
    from . import convert as core
    project=Path(core.PROJECT)
    if project.name!='candidate' or project.parent.name!='Resources' or project.parent.parent.name!='Contents' or not project.parents[2].name.endswith('.app'):return None
    config=project.parent/'native-config.json'
    try:
        if config.is_symlink() or not config.is_file() or config.stat().st_size>64*1024:return None
        value=json.loads(config.read_text())
        state=value.get('state_root') if isinstance(value,dict) and value.get('user_folder_selection') is True else None
        if not isinstance(state,str):return None
        if state.startswith('${HOME}/'):state=str(Path.home())+state[len('${HOME}'):]
        elif state.startswith('${RESOURCES}/'):state=str(project.parent)+state[len('${RESOURCES}'):]
        return Path(state) if state.startswith('/') and '${' not in state else None
    except (OSError,ValueError):return None


def backup_root(app):
    """Where note-replacement backups go; no request field controls it.

    The app's backup folder (~/Library/Application Support/OmniForge/노트 백업, plus a
    목록.md line per backup) applies only to the installed app's own backend, recognised by explicit launch signals, never
    by guessing from paths: a native owner whose parent pid native_session.configure
    verified (--native-owner), user folder selection (--native-user-folders) and
    exactly the state root that the running bundle's native-config.json names.
    Every other server (a synthetic --state-root, a QA or test server, source
    checkouts) keeps its backups under its own state root, so trying the app never
    writes into the user's real backup folder. A synthetic test App may still
    inject _note_backup_root.
    """
    injected=getattr(app,'_note_backup_root',None)
    if injected is not None:return Path(injected)
    return app_backup_root() if installed_backend(app) else Path(app.root)/'note-backups'


def app_backup_root():
    return Path.home()/'Library'/'Application Support'/'OmniForge'/'노트 백업'


def legacy_backup_root():
    # Builds up to 1.1.0 kept the installed app's backups here; read-only trust so their restore points stay usable.
    return Path.home()/'Backups'/'민감'


def installed_backend(app):
    state=Path(app.root);configured=installed_state_root()
    return bool(configured is not None and getattr(app,'native_owner',None) and getattr(app,'native_user_folders',False) is True
                and os.path.realpath(state)==os.path.realpath(configured))


def trusted_backup_bases(app):
    """Folders whose backups the restore views trust: the current one, and for the installed app the pre-1.2.0 one."""
    bases=[backup_root(app)]
    if getattr(app,'_note_backup_root',None) is None and installed_backend(app):bases.append(legacy_backup_root())
    return bases


def backup_issue(app,source,create_backup=True):
    """Read-only: the reason a replacement of `source` would stop at its backup step, or None.

    The same two checks backup_folder and apply_replace make, asked before anything is
    staged so the screen can say so while nothing has changed. They run again when applying.
    """
    from .note_operations import state_root
    base=backup_root(app) if create_backup else state_root(app)
    probe=base
    while not probe.exists() and probe.parent!=probe:probe=probe.parent
    try:
        info=probe.stat()
        if probe==base and create_backup and stat.S_IMODE(info.st_mode)&0o077:return 'BACKUP_PERMISSIONS_REQUIRED'
        if info.st_dev!=source.stat().st_dev:return 'BACKUP_VOLUME_MISMATCH'
    except OSError:return None
    return None


def backup_folder(app,identifier,source):
    base=backup_root(app)
    fd=directory_fd(base,create=True)
    try:
        info=os.fstat(fd)
        if stat.S_IMODE(info.st_mode)&0o077:fail('BACKUP_PERMISSIONS_REQUIRED')
        if info.st_dev!=source.stat().st_dev:fail('BACKUP_VOLUME_MISMATCH')
        label=datetime.now().strftime('%Y%m%d-%H%M')+'-OmniForge-노트대치-'+identifier
        os.mkdir(label,0o700,dir_fd=fd);os.fsync(fd)
    finally:os.close(fd)
    return base/label


def register_backup(folder,source,reason='노트 본문·이름 대치 전 보존'):
    base=folder.parent;fd=directory_fd(base)
    try:
        out=os.open('목록.md',os.O_WRONLY|os.O_CREAT|os.O_APPEND|os.O_NOFOLLOW,0o600,dir_fd=fd)
        expiry=(datetime.now()+timedelta(days=90)).date().isoformat()
        line=f'\n- {folder.name} · 원래 경로: {source} · 이유: {reason} · 되돌리기: OmniForge 복구 목록에서 이 작업 복원 · 휴지통 검토일: {expiry} (자동 삭제 안 함)\n'
        with os.fdopen(out,'ab') as h:h.write(line.encode());h.flush();os.fsync(h.fileno())
        os.fsync(fd)
    finally:os.close(fd)


def stage_tree(source,stage,manifest,names,contents,directories,extras=None,progress=None):
    # extras: new files (name -> bytes) that join the staged tree; progress is
    # called per file by callers that run outside note_jobs (structure jobs).
    from . import note_jobs as jobs
    extras=extras or {}
    resumable=jobs.current() is not None
    jobs.checkpoint('staging',len(manifest['files']))
    stage.mkdir(mode=0o700,exist_ok=resumable)
    jobs.checked_directory(stage)
    if resumable:
        actual=snapshot(stage)
        if set(actual['files'])-set(names.values()) or set(actual['directories'])-set(directories.values()):fail('OUTPUT_CHANGED')
    for old,new in sorted(directories.items(),key=lambda kv:kv[1].count('/')):
        fd=directory_fd(stage/new,create=True);os.close(fd)
    for index,(old,expected) in enumerate(manifest['files'].items()):
        jobs.checkpoint()
        if progress:progress(index,len(manifest['files']))
        raw,pin=file_bytes(source,old)
        if pin!=expected:fail('SOURCE_CHANGED')
        if old in contents:raw=contents[old].encode()
        if resumable and jobs.checked_file(stage/names[old],{'sha256':sha(raw),'metadata':expected['metadata']}):continue
        # Per-file atomic publication leaves incomplete temporary files outside
        # the staged result, retained privately for diagnostics after a crash.
        if resumable:
            temporary='.omniforge-pending-'+uuid.uuid4().hex
            write_file(stage.parent,temporary,raw,0o600)
            restore_metadata(stage.parent/temporary,expected['metadata'])
            destination=stage/names[old]
            a=directory_fd(stage.parent);b=directory_fd(destination.parent,create=True)
            try:
                rename_file_exclusive(a,temporary,b,destination.name)
            finally:os.close(b);os.close(a)
        else:
            write_file(stage,names[old],raw,0o600)
            restore_metadata(stage/names[old],expected['metadata'])
        jobs.completed_file(stage/names[old])
    for name,raw in sorted(extras.items()):
        if progress:progress(len(manifest['files']),len(manifest['files']))
        # Exclusive create: a name already staged is never overwritten.
        write_file(stage,name,raw,0o644)

    for old,new in sorted(directories.items(),key=lambda kv:kv[1].count('/'),reverse=True):restore_metadata(stage/new,manifest['directories'][old]['metadata'])
    restore_metadata(stage,manifest['root_metadata'])
    jobs.verify_files(stage)
    result=snapshot(stage)
    if set(result['files'])!=set(names.values())|set(extras) or set(result['directories'])!=set(directories.values()):fail('OUTPUT_CHANGED')
    return result


def rename_file_exclusive(a,source,b,target):
    libc=ctypes.CDLL(None,use_errno=True)
    fn=libc.renameatx_np if sys.platform=='darwin' else libc.renameat2
    fn.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint];fn.restype=ctypes.c_int
    if fn(a,os.fsencode(source),b,os.fsencode(target),4 if sys.platform=='darwin' else 1):
        code=ctypes.get_errno();raise OSError(code,os.strerror(code))
    os.fsync(a);os.fsync(b)


def replacement_result(record,backup,output,mapping=None):
    return {'state':'completed','save_mode':'replace','output_root':str(output),'source_preserved':False,
            'create_backup':record.get('create_backup',True),'original_backed_up':record.get('create_backup',True),
            'backup':{'path':str(backup/'original') if record.get('create_backup',True) else None,'registered':record.get('create_backup',True)},
            'recovery':{'id':record['preview_id'],'status':'completed','rollback_available':record.get('create_backup',True)},
            'documents':record['result_documents'],**({'mapping_id':mapping} if mapping else {})}


def apply_replace(app,folder,record,source,names,contents,directories,selection_fp):
    if (folder/'transaction.json').exists():fail('RECOVERY_REQUIRED')
    manifest=record['tree_manifest'];validate(source,manifest)
    from . import note_jobs as jobs
    if jobs.current() and (folder/'replace-stage.json').exists():
        planned=read_json(folder,'replace-stage.json')
        if planned['selection_fingerprint']!=selection_fp:fail('SELECTION_STALE')
        backup=Path(planned['backup'])
        if identity(backup.stat())!=planned['identity']:fail('OUTPUT_CHANGED')
    else:
        if record.get('create_backup',True):
            backup=backup_folder(app,record['preview_id'],source)
        else:
            backup=folder/'replace-work'
            if backup.exists():
                fd=directory_fd(backup)
                try:
                    if os.listdir(fd) or stat.S_IMODE(os.fstat(fd).st_mode)!=0o700:fail('OUTPUT_CHANGED')
                finally:os.close(fd)
            else:backup.mkdir(mode=0o700)
            fd=directory_fd(backup)
            try:
                if os.fstat(fd).st_dev!=source.stat().st_dev:fail('BACKUP_VOLUME_MISMATCH')
            finally:os.close(fd)
        if jobs.current():
            if record.get('create_backup',True):register_backup(backup,source)
            journal_write(folder,'replace-stage.json',{'backup':str(backup),'identity':identity(backup.stat()),'selection_fingerprint':selection_fp})
    stage=backup/'staged-result';staged=stage_tree(source,stage,manifest,names,contents,directories)
    validate(source,manifest)
    if not jobs.current() and record.get('create_backup',True):register_backup(backup,source)
    from .note_operations import tree_mapping
    mapping=tree_mapping(folder,record,backup/'original',source,stage,names,contents,True)
    source_parent=directory_fd(source.parent);backup_fd=directory_fd(backup)
    try:
        if identity(os.fstat(source_parent))!=record['source_parent_identity']:fail('ROOT_CHANGED')
        parents={'source_parent_identity':record['source_parent_identity'],'backup_identity':identity(os.fstat(backup_fd))}
    finally:os.close(source_parent);os.close(backup_fd)
    transaction={'schema':1,**parents,'preview_id':record['preview_id'],'source_root':str(source),'backup_root':str(backup),
                 'original_manifest':manifest,'staged_manifest':staged,'selection_fingerprint':selection_fp,
                 'create_backup':record.get('create_backup',True),
                 'result':replacement_result(record,backup,source)|mapping}
    journal_write(backup,'operation.json',{'preview_id':record['preview_id'],'source_root':str(source),'state_record':str(folder)})
    journal_write(folder,'transaction.json',transaction)
    jobs.begin_commit()
    return finish(app,folder,transaction)


def paths(t):
    backup=Path(t['backup_root']);return Path(t['source_root']),backup/'original',backup/'staged-result',backup/'replaced-result'


def present(path,expected):
    try:
        fd=directory_fd(path)
        try:return identity(os.fstat(fd))==expected
        finally:os.close(fd)
    except (OSError,ValueError):return False


def check_parents(t):
    source,original,stage,replaced=paths(t)
    for path,key in ((source.parent,'source_parent_identity'),(original.parent,'backup_identity')):
        if key not in t:fail('RECOVERY_RECORD_INVALID')
        fd=directory_fd(path)
        try:
            if identity(os.fstat(fd))!=t[key]:fail('RECOVERY_PARENT_CHANGED')
        finally:os.close(fd)


def discard_temporary_original(folder,t):
    """Discard only this committed transaction's verified, private old tree.

    A completed receipt precedes cleanup. A crash can leave a subset of the
    pinned tree; retry verifies every remaining file and rejects new entries.
    Never traverse or remove the current source, a backup, or an unknown tree.
    """
    if t.get('create_backup',True):return
    source,original,stage,replaced=paths(t)
    if original.parent!=folder/'replace-work':fail('RECOVERY_RECORD_INVALID')
    if receipt(folder,'transaction-completed.json','completed') is None:fail('RECOVERY_REQUIRED')
    check_parents(t)
    validate(source,t['staged_manifest'],'RECOVERY_SOURCE_CHANGED')
    if not original.exists():return
    expected=t['original_manifest'];actual=snapshot(original)
    if actual['root_identity']!=expected['root_identity']:fail('RECOVERY_BACKUP_CHANGED')
    if set(actual['files'])-set(expected['files']) or set(actual['directories'])-set(expected['directories']):fail('RECOVERY_BACKUP_CHANGED')
    if any(pin!=expected['files'][name] for name,pin in actual['files'].items()):fail('RECOVERY_BACKUP_CHANGED')
    if any(pin['identity']!=expected['directories'][name]['identity'] for name,pin in actual['directories'].items()):fail('RECOVERY_BACKUP_CHANGED')
    for name,pin in actual['files'].items():
        raw,current=file_bytes(original,name)
        if current!=pin:fail('RECOVERY_BACKUP_CHANGED')
        path=original/name;fd=directory_fd(path.parent)
        try:os.unlink(path.name,dir_fd=fd);os.fsync(fd)
        finally:os.close(fd)
    for name in sorted(actual['directories'],key=lambda v:v.count('/'),reverse=True):
        path=original/name;fd=directory_fd(path.parent)
        try:
            if identity(os.stat(path.name,dir_fd=fd,follow_symlinks=False))!=expected['directories'][name]['identity']:fail('RECOVERY_BACKUP_CHANGED')
            os.rmdir(path.name,dir_fd=fd);os.fsync(fd)
        finally:os.close(fd)
    fd=directory_fd(original.parent)
    try:
        if not present(original,expected['root_identity']):fail('RECOVERY_BACKUP_CHANGED')
        os.rmdir(original.name,dir_fd=fd);os.fsync(fd)
    finally:os.close(fd)
    journal_write(folder,'temporary-original-discarded.json',{'completed':True})


def inplace(t):
    """A per-file transaction instead of a whole-tree swap: a note_inplace batch or a vault_tidy move set.

    Each module answers finish, rollback, list_record, check and names its record keys (RECORD_KEYS).
    """
    if isinstance(t,dict) and t.get('schema')=='inplace-v1':
        from . import note_inplace
        return note_inplace
    if isinstance(t,dict) and t.get('schema') in ('vault-tidy-v1','vault-tidy-v2'):
        from . import vault_tidy
        return vault_tidy
    return None


def finish(app,folder,t):
    if inplace(t):return inplace(t).finish(app,folder,t)
    check_parents(t)
    source,original,stage,replaced=paths(t)
    if (folder/'rollback-intent.json').exists():fail('RECOVERY_ROLLBACK_PENDING')
    old,new=t['original_manifest'],t['staged_manifest']
    completed=receipt(folder,'transaction-completed.json','completed')
    if not t.get('create_backup',True) and completed is not None:
        discard_temporary_original(folder,t)
        return completed
    if present(source,old['root_identity']) and present(stage,new['root_identity']) and not original.exists():
        validate(source,old);validate(stage,new)
        check_parents(t);move_exclusive(source,original,old['root_identity']);check_parents(t)
    if not source.exists() and present(original,old['root_identity']) and present(stage,new['root_identity']):
        validate(original,old);validate(stage,new)
        check_parents(t);move_exclusive(stage,source,new['root_identity']);check_parents(t)
    if not present(source,new['root_identity']) or not present(original,old['root_identity']):fail('RECOVERY_SOURCE_CHANGED')
    validate(source,new,'RECOVERY_SOURCE_CHANGED');validate(original,old,'RECOVERY_BACKUP_CHANGED')
    from . import batch_note_reconcile as reconcile
    reconcile.reconcile(app,folder,t)
    result=t['result']
    save_receipt(folder,'transaction-completed.json',result)
    discard_temporary_original(folder,t)
    return result


def rollback(app,folder,t):
    if inplace(t):return inplace(t).rollback(app,folder,t)
    if not t.get('create_backup',True) and receipt(folder,'transaction-completed.json','completed') is not None:fail('RECOVERY_UNAVAILABLE')
    from . import batch_note_reconcile as reconcile
    with app.markdown_batch.lock:
        reconcile.rollback_guard(app,t['preview_id'])
        result=_rollback(app,folder,t)
        reconcile.restore(app,t['preview_id'])
        return result


def _rollback(app,folder,t):
    check_parents(t)
    source,original,stage,replaced=paths(t);old,new=t['original_manifest'],t['staged_manifest']
    # A successful restore with a failed final journal write is recoverable.
    restored=present(source,old['root_identity']) and not original.exists() and (folder/'rollback-intent.json').exists()
    if restored:
        validate(source,old,'RECOVERY_SOURCE_CHANGED')
        preserved=replaced if replaced.exists() else stage
        validate(preserved,new,'RECOVERY_SOURCE_CHANGED')
        result={'state':'rolled_back','save_mode':'replace','output_root':str(source),'source_preserved':True,
                'create_backup':t.get('create_backup',True),'backup':{'path':str(preserved),'registered':t.get('create_backup',True)},'recovery':{'id':t['preview_id'],'status':'rolled_back','rollback_available':False}}
        save_receipt(folder,'transaction-rolled-back.json',result);return result
    # Validate before recording intent; never move a tree edited since publication.
    if present(source,new['root_identity']):validate(source,new,'RECOVERY_SOURCE_CHANGED')
    elif source.exists():fail('RECOVERY_SOURCE_CHANGED')
    validate(original,old,'RECOVERY_BACKUP_CHANGED')
    if not (folder/'rollback-intent.json').exists():journal_write(folder,'rollback-intent.json',{'confirmed':True})
    if present(source,new['root_identity']):
        check_parents(t);move_exclusive(source,replaced,new['root_identity']);check_parents(t)
    if not source.exists():
        check_parents(t);move_exclusive(original,source,old['root_identity']);check_parents(t)
    if not present(source,old['root_identity']):fail('RECOVERY_SOURCE_CHANGED')
    validate(source,old,'RECOVERY_SOURCE_CHANGED')
    result={'state':'rolled_back','save_mode':'replace','output_root':str(source),'source_preserved':True,
            'create_backup':t.get('create_backup',True),'backup':{'path':str(replaced if replaced.exists() else stage),'registered':t.get('create_backup',True)},
            'recovery':{'id':t['preview_id'],'status':'rolled_back','rollback_available':False}}
    save_receipt(folder,'transaction-rolled-back.json',result);return result


def list_recovery(app,state_root):
    records=[]
    for folder in sorted(state_root.iterdir()):
        if not (folder/'transaction.json').is_file():continue
        try:
            t=read_json(folder,'transaction.json')
            if inplace(t):
                records.append({**inplace(t).list_record(folder,t),**recovery_point(folder,t)});continue
            source,original,stage,replaced=paths(t)
            old=t['original_manifest'];new=t['staged_manifest']
            if not isinstance(t.get('preview_id'),str) or not t['preview_id']:raise ValueError('id')
            for manifest in (old,new):
                if not isinstance(manifest,dict):raise ValueError('manifest')
                root_id=manifest['root_identity']
                if not isinstance(root_id,list) or len(root_id)!=2 or any(type(v) is not int for v in root_id):raise ValueError('identity')
                if not isinstance(manifest['files'],dict) or not isinstance(manifest['directories'],dict):raise ValueError('entries')
        except (OSError,ValueError,KeyError,TypeError):
            records.append({'preview_id':folder.name,'state':'recovery_needed','can_finish':False,'can_rollback':False,
                            'message':'복구 기록을 확인할 수 없어 자료를 변경하지 않았습니다.'});continue
        rolled=receipt(folder,'transaction-rolled-back.json','rolled_back') is not None
        done=receipt(folder,'transaction-completed.json','completed') is not None
        restored=present(source,old['root_identity']) and not original.exists() and (folder/'rollback-intent.json').exists()
        if restored and not rolled:
            try:
                check_parents(t);validate(source,old);validate(replaced if replaced.exists() else stage,new)
            except (OSError,ValueError):restored=False
        state='rolled_back' if rolled else 'completed' if done else 'recovery_needed'
        records.append({'preview_id':t['preview_id'],'state':state,'source_root':str(source),'backup_root':str(original) if t.get('create_backup',True) else None,
                        **recovery_point(folder,t),
                        'create_backup':t.get('create_backup',True),
                        'can_finish':not rolled and (not done or not t.get('create_backup',True) and original.exists()) and not (folder/'rollback-intent.json').exists(),
                        'can_rollback':not rolled and not (done and not t.get('create_backup',True)) and (original.exists() or restored),
                        'message':'복구 시 원본·백업·결과 변경 여부를 다시 확인합니다.'})
    # Newest restore point first; records that could not be read keep their place at the end.
    records.sort(key=lambda r:r.get('created_at') or '',reverse=True)
    return {'records':records}


def _finish_probe(folder,t):
    # Same preconditions as finish(), in the same order; nothing is moved or written.
    check_parents(t)
    source,original,stage,replaced=paths(t)
    if (folder/'rollback-intent.json').exists():fail('RECOVERY_ROLLBACK_PENDING')
    old,new=t['original_manifest'],t['staged_manifest']
    if not t.get('create_backup',True) and receipt(folder,'transaction-completed.json','completed') is not None:return
    if present(source,old['root_identity']) and present(stage,new['root_identity']) and not original.exists():
        validate(source,old);validate(stage,new);return
    if not source.exists() and present(original,old['root_identity']) and present(stage,new['root_identity']):
        validate(original,old);validate(stage,new);return
    if not present(source,new['root_identity']) or not present(original,old['root_identity']):fail('RECOVERY_SOURCE_CHANGED')
    validate(source,new,'RECOVERY_SOURCE_CHANGED');validate(original,old,'RECOVERY_BACKUP_CHANGED')


def _rollback_probe(folder,t):
    # Same preconditions as _rollback(), before it records intent; nothing is moved or written.
    if not t.get('create_backup',True) and receipt(folder,'transaction-completed.json','completed') is not None:fail('RECOVERY_UNAVAILABLE')
    check_parents(t)
    source,original,stage,replaced=paths(t);old,new=t['original_manifest'],t['staged_manifest']
    if present(source,old['root_identity']) and not original.exists() and (folder/'rollback-intent.json').exists():
        validate(source,old,'RECOVERY_SOURCE_CHANGED');validate(replaced if replaced.exists() else stage,new,'RECOVERY_SOURCE_CHANGED');return
    if present(source,new['root_identity']):validate(source,new,'RECOVERY_SOURCE_CHANGED')
    elif source.exists():fail('RECOVERY_SOURCE_CHANGED')
    validate(original,old,'RECOVERY_BACKUP_CHANGED')


def check_recovery(folder):
    """Read-only answer to "would finish / rollback pass their checks now?".

    Display only: finish and rollback still run every check themselves. Reads
    the transaction record and the trees; never moves, writes or journals.
    """
    import re
    try:
        t=read_json(folder,'transaction.json')
        if inplace(t):
            for key in inplace(t).RECORD_KEYS:t[key]
            paths(t)
            return inplace(t).check(folder,t)
        paths(t);t['original_manifest']['root_identity'];t['staged_manifest']['root_identity']
    except OSError:
        unread={'ok':False,'code':'NOTE_OPERATIONS_IO_ERROR'}
        return {'state':'recovery_needed','finish':unread,'rollback':unread}
    except (ValueError,KeyError,TypeError):
        bad={'ok':False,'code':'NOTE_OPERATIONS_RECOVERY_RECORD_INVALID'}
        return {'state':'recovery_needed','finish':bad,'rollback':bad}
    state='rolled_back' if receipt(folder,'transaction-rolled-back.json','rolled_back') is not None else 'completed' if receipt(folder,'transaction-completed.json','completed') is not None else 'recovery_needed'
    result={'state':state}
    for name,probe in (('finish',_finish_probe),('rollback',_rollback_probe)):
        if state=='rolled_back':result[name]={'ok':False,'code':'NOTE_OPERATIONS_RECOVERY_UNAVAILABLE'};continue
        try:probe(folder,t);result[name]={'ok':True,'code':None}
        except ValueError as exc:result[name]={'ok':False,'code':str(exc) if re.fullmatch(r'NOTE_OPERATIONS_[A-Z0-9_]+',str(exc)) else 'NOTE_OPERATIONS_RECOVERY_RECORD_INVALID'}
        except (OSError,KeyError,TypeError):result[name]={'ok':False,'code':'NOTE_OPERATIONS_IO_ERROR'}
    return result


def recovery_point(folder,t):
    """Display-only facts of one restore point: when, which tab, how many notes.

    Read from private state already written by the operation. Nothing here
    grants or changes recovery actions; those stay on the checked flags above.
    """
    import sqlite3
    try:created=datetime.fromtimestamp((folder/'transaction.json').stat().st_mtime,timezone.utc).isoformat()
    except OSError:created=None
    kind='unknown';batch=None
    # A batch of a larger run belongs to the run's job.
    job=(t.get('batch') or {}).get('parent') or folder.name
    if (folder/'control.sqlite').is_file():kind='structure'
    elif (folder/'vault-tidy-preview.json').is_file():kind='vault_tidy'
    else:
        try:
            db=sqlite3.connect('file:'+str(folder.parent/'jobs.sqlite3')+'?mode=ro',uri=True,timeout=5)
            try:row=db.execute('SELECT meta FROM jobs WHERE id=?',(job,)).fetchone()
            finally:db.close()
            if row:
                meta=json.loads(row[0]);kind={'mask':'mask','md':'md'}.get(meta.get('batch_kind'),'unknown')
                batch=meta.get('batch_job_id') if isinstance(meta.get('batch_job_id'),str) and meta.get('batch_job_id') else None
        except (sqlite3.Error,ValueError,TypeError,AttributeError):pass
    result=t.get('result') if isinstance(t.get('result'),dict) else {}
    documents=result.get('documents')
    return {'created_at':created,'kind':kind,'batch_job_id':batch,'documents':len(documents) if isinstance(documents,list) else None,
            'link_count':result.get('link_count') if type(result.get('link_count')) is int else None,
            **({'batch':t['batch']} if isinstance(t.get('batch'),dict) else {})}
