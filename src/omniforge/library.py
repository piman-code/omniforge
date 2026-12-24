"""Registered offline folders, bounded catalog pages and durable library queues.

Legacy scope snapshots and results are never migrated. A library's ownership
and source fingerprint, not its filename, authorize reuse and publication.
"""
import argparse
from collections import OrderedDict
from contextlib import contextmanager
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import sys
import threading
import time
import uuid
import unicodedata
from . import batch, convert as core, library_failure as failures, library_receipt
from .paths import directory_path, _validate_roots, _writable, OUTPUT_NAME, LEGACY_OUTPUT_NAME
from .process import Cancelled

ID = re.compile(r"[a-f0-9]{32}")
MAX_PAGE = 200
MIN_FREE = 50 * 1024**3
CATALOG_SCHEMA = 3

# This cache holds only successful full source-pixel proofs, never bytes or
# ownership decisions. Every caller still verifies all committed artifacts
# and the full source fingerprint before the same proof can be reused.
_SOURCE_PROOFS = OrderedDict()
_SOURCE_PROOF_LOCK = threading.RLock()
_SOURCE_PROOF_LIMIT = 16


def _source_image_proof(run, manifest, source):
    """Bound native pixel verification for the read-only web/status process.

    A queue scheduler already supplies a scoped inspector with its lock and
    cancellation callback. Other callers use a fresh guarded worker without
    installing a signal handler or an RSS monitor in their request thread.
    """
    from .source_image import verify_evidence
    root=Path(run)/'results'
    if getattr(verify_evidence,'_native_inspection_owner_pid',None)==os.getpid():
        return verify_evidence(root,manifest,source=source)
    evidence_path=root/'source-image-evidence.json'
    if not evidence_path.exists():return verify_evidence(root,manifest,source=source)
    if evidence_path.stat().st_size<=16*1024**2:
        evidence=json.loads(evidence_path.read_text())
        if (evidence.get('source_format') in ('hwp','hwpx') and not evidence.get('assets')
                and not (root/'pdf-embedded-image-evidence.json').exists()):
            return verify_evidence(root,manifest,source=source)
    from .native_inspection import inspect
    return inspect('verify_evidence',root=root,manifest=manifest,source=source,
                   work_root=Path(run).parents[2]/'read-only-inspections',deadline_seconds=300)


def _verified_source_images(run, manifest, source):
    if source is None:
        return _source_image_proof(run,manifest,None)
    if not core.is_complete(run):
        raise ValueError('LIBRARY_RESULT_CHANGED')
    manifest_path=core.safe_path(run/'results/manifest.json',run)
    if json.loads(manifest_path.read_text())!=manifest:
        raise ValueError('LIBRARY_RESULT_CHANGED')
    expected=manifest.get('source_id','').removeprefix('sha256:')
    if core.digest(source)!=expected:
        raise ValueError('SOURCE_IMAGE_SOURCE_CHANGED')
    fingerprint=core.digest(manifest_path)
    # Adding an undeclared companion ledger must cause a fresh failing proof.
    presence=tuple((name,(run/'results'/name).exists()) for name in
                   ('source-image-evidence.json','pdf-embedded-image-evidence.json'))
    proof=(str(run),fingerprint,expected,presence)
    with _SOURCE_PROOF_LOCK:
        # Another first proof can hold this lock for several seconds. Never
        # authorize a warm proof using fingerprints read before that wait.
        if not core.is_complete(run) or core.digest(manifest_path)!=fingerprint:
            raise ValueError('LIBRARY_RESULT_CHANGED')
        if core.digest(source)!=expected:
            raise ValueError('SOURCE_IMAGE_SOURCE_CHANGED')
        current_presence=tuple((name,(run/'results'/name).exists()) for name in
                               ('source-image-evidence.json','pdf-embedded-image-evidence.json'))
        if current_presence!=presence:
            raise ValueError('LIBRARY_RESULT_CHANGED')
        if proof in _SOURCE_PROOFS:
            _SOURCE_PROOFS.move_to_end(proof)
            return
        _source_image_proof(run,manifest,source)
        # A mutation during the expensive first proof cannot be memoized.
        if not core.is_complete(run) or core.digest(manifest_path)!=fingerprint:
            raise ValueError('LIBRARY_RESULT_CHANGED')
        if core.digest(source)!=expected:
            raise ValueError('SOURCE_IMAGE_SOURCE_CHANGED')
        _SOURCE_PROOFS[proof]=True
        while len(_SOURCE_PROOFS)>_SOURCE_PROOF_LIMIT:
            _SOURCE_PROOFS.popitem(last=False)

def identity(path):
    s=Path(path).stat(follow_symlinks=False)
    return [s.st_dev,s.st_ino]

def snapshot(path):
    s=Path(path).stat(follow_symlinks=False)
    return [s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns]

def source_digest(path,cancelled):
    before=snapshot(path);sha=hashlib.sha256()
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as f:
        while True:
            if cancelled():raise Cancelled('QUEUE_CANCEL_REQUESTED')
            data=f.read(1024*1024)
            if not data:break
            sha.update(data)
    if snapshot(path)!=before:raise ValueError('SOURCE_CHANGED_DURING_HASH')
    return sha.hexdigest()

def key(value):
    if not isinstance(value,str) or not ID.fullmatch(value):
        raise ValueError("LIBRARY_INVALID_ID")
    return value

@contextmanager
def database(path,*,timeout=10):
    path=Path(path)
    core.safe_path(path,path.parent)
    for suffix in ("-journal","-wal","-shm"):
        core.safe_path(Path(str(path)+suffix),path.parent)
    db=sqlite3.connect(path,timeout=timeout)
    db.row_factory=sqlite3.Row
    db.execute("PRAGMA synchronous=FULL")
    db.execute("PRAGMA foreign_keys=ON")
    try:
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()

def verified_export_pin(queue,job,receipt,run_path,profile_key):
    path=core.safe_path(Path(queue)/'export-pins'/(job+'.json'),Path(queue))
    if not path.is_file() or core.digest(path)!=receipt.get('_library_pin_sha256'):
        raise ValueError('LIBRARY_EXPORT_PIN_CHANGED')
    pin=json.loads(path.read_text())
    plain={k:v for k,v in receipt.items() if k!='_library_pin_sha256'}
    # Old trusted pins may contain a legacy receipt right at the previous
    # threshold. Keep exact legacy equality before the new marker reserve.
    stored=plain if 'inventory' in plain or pin.get('receipt')==plain else library_receipt.pack(plain)
    if pin.get('receipt')!=stored or pin.get('run_path')!=run_path or pin.get('profile_key')!=profile_key:
        raise ValueError('LIBRARY_EXPORT_OWNER_MISMATCH')
    if receipt.get('output_layout','notes')!=load_binding(queue).get('output_layout','notes'):
        raise ValueError('LIBRARY_EXPORT_LAYOUT_MISMATCH')
    # Compare the immutable compact owner pin before hydrating any inventory.
    expanded=library_receipt.expand(receipt)
    receipt.clear();receipt.update(expanded)
    return pin

@contextmanager
def provenance_database(queue):
    """Read existing queue provenance only; absence must never create a DB."""
    queue=Path(queue)
    path=core.safe_path(queue/'queue.sqlite',queue)
    for suffix in ('-journal','-wal','-shm'):
        core.safe_path(Path(str(path)+suffix),queue)
    db=sqlite3.connect(path.absolute().as_uri()+'?mode=ro',uri=True,timeout=10)
    db.row_factory=sqlite3.Row
    try:yield db
    finally:db.close()


def verified_output_provenance(queue, queue_id, select_output, sources):
    """Yield normalized origins after immutable export proof.

    select_output receives the bound output root and returns a note selector.
    Its None result avoids both catalog and receipt reads for unrelated roots.
    Selection and same-file identity remain the caller's note-path policy.
    """
    binding=load_binding(queue,expected_queue_id=queue_id)
    select=select_output(Path(binding['config']['output_root']))
    if select is None:return
    with provenance_database(queue) as db:
        rows=db.execute('SELECT job_id,relative_path,export_json,run_path,profile_key FROM library_items WHERE export_json IS NOT NULL').fetchall()
    for row in rows:
        if not row['export_json']:continue
        receipt=json.loads(row['export_json'])
        name=select(receipt.get('note_path',''))
        if not name:continue
        verified_export_pin(queue,row['job_id'],receipt,row['run_path'],row['profile_key'])
        item=next((f for f in receipt['files'] if f['path']==receipt['note_path']),None)
        if not item or item['sha256']!=sources[name]['sha256']:continue
        source_root=Path(binding['config']['input_root']);info=source_root.stat()
        yield name,{'root':str(source_root),'root_identity':[info.st_dev,info.st_ino],
            'relative':row['relative_path'],'sha256':receipt['source_sha256'],
            'queue_id':queue_id,'job_id':row['job_id'],'export_pin_sha256':receipt['_library_pin_sha256']}


def verified_origin_pin(queue, queue_id, job_id, expected_pin):
    """Revalidate a saved origin against its current binding and owner pin."""
    load_binding(queue,expected_queue_id=queue_id)
    with provenance_database(queue) as db:
        row=db.execute('SELECT export_json,run_path,profile_key FROM library_items WHERE job_id=?',(job_id,)).fetchone()
    if row is None:return False
    receipt=json.loads(row['export_json'])
    verified_export_pin(queue,job_id,receipt,row['run_path'],row['profile_key'])
    return receipt['_library_pin_sha256']==expected_pin


def _directory_contains(path,ancestor):
    """Actual directory identity handles macOS NFC/NFD spelling without aliases."""
    expected=identity(directory_path(ancestor))
    current=directory_path(path)
    for value in (current,*current.parents):
        if identity(value)==expected:return True
    return False

_JOURNALS=OrderedDict()
_JOURNALS_LOCK=threading.Lock()
_BAD=object()  # a field the journal lacks or holds in the wrong shape; used, it fails like a fresh read

def _field(read):
    try:return read()
    except (KeyError,TypeError,AttributeError,ValueError,IndexError):return _BAD

def _need(value):
    if value is _BAD:raise KeyError('JOURNAL_FIELD')
    return value

def _directories(manifest):
    """NFC directory name -> identity[:2] of its first entry (None for an empty entry), as the root checks read it."""
    found={}
    for name,entry in manifest['directories'].items():
        key=unicodedata.normalize('NFC',name)
        if key not in found:found[key]=(_field(lambda entry=entry:entry['identity'][:2]) if entry else None)
    return found

def _journal(record):
    """Only what the root checks below read from a record's transaction.json.

    Status asks these checks every second for every queue. A journal can be many
    megabytes after a large apply, so each version of the file (same device, inode,
    size and times, ctime included) is parsed once and only the few fields used are
    kept; any change to the file reads it again. Receipts are still read every time."""
    from . import note_path_transaction as tx
    path=record/'transaction.json'
    def version():
        s=os.stat(path,follow_symlinks=False);return (str(path),s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
    key=version()
    with _JOURNALS_LOCK:
        if key in _JOURNALS:
            _JOURNALS.move_to_end(key);return _JOURNALS[key]
    t=tx.read_json(record,'transaction.json')
    manifests=[_field(lambda name=name:t[name]) for name in ('original_manifest','staged_manifest')]
    summary={'schema':_field(lambda:t.get('schema')),'source_root':_field(lambda:t['source_root']),
             'roots':[_field(lambda m=m:m['root_identity']) for m in manifests],
             'directories':[_field(lambda m=m:_directories(m)) for m in manifests],
             'manifests':[m is not _BAD for m in manifests],
             'finals':_field(lambda:[_field(lambda e=e:unicodedata.normalize('NFC',e['final'])) for e in t['entries']])}
    if version()==key:
        with _JOURNALS_LOCK:
            _JOURNALS[key]=summary
            while len(_JOURNALS)>512:_JOURNALS.popitem(last=False)
    return summary

def _note_swaps(state,root):
    """Root identity changes that OmniForge's own original apply made at root.

    The privacy/MD/structure "원본에 적용" transaction publishes a staged tree
    at the same path (note_path_transaction.finish), so the folder gets a new
    inode; a rollback moves the original back. Only those private journals,
    with their completed or rolled-back receipt, can explain a new identity.
    A transaction on an ancestor folder counts through its pinned directory
    entry for root; a renamed root has no entry on the new side and stays
    unexplained. Returns (before, after) identity pairs.
    """
    from . import note_path_transaction as tx
    folder=state/'note-operations'
    if folder.is_symlink() or not folder.is_dir():return []
    target=unicodedata.normalize('NFC',str(root));pairs=[]
    for record in folder.iterdir():
        if record.is_symlink() or not (record/'transaction.json').is_file():continue
        try:
            t=_journal(record)
            source=unicodedata.normalize('NFC',_need(t['source_root']))
            if target==source:rel=''
            elif target.startswith(source.rstrip('/')+'/'):rel=target[len(source.rstrip('/'))+1:]
            else:continue
            if not all(t['manifests']):raise KeyError('JOURNAL_FIELD')
            sides=[]
            for root_identity,directories in zip(t['roots'],t['directories']):
                if not rel:sides.append(_need(root_identity));continue
                sides.append(_need(_need(directories).get(rel)))
            before,after=sides
            if before is None or after is None:continue
            if tx.receipt(record,'transaction-completed.json','completed') is not None:pairs.append((before,after))
            if tx.receipt(record,'transaction-rolled-back.json','rolled_back') is not None:pairs.append((after,before))
        except (OSError,ValueError,KeyError,TypeError,AttributeError):continue
    return pairs

def _note_inplace(state,root):
    """Whether OmniForge's in-place original apply (note_inplace) still holds changes at root.

    That apply swaps single files and keeps the folder's identity, so no swap pair
    explains it; its committed, not rolled-back journal says which files it changed.
    """
    from . import note_path_transaction as tx
    folder=state/'note-operations'
    if folder.is_symlink() or not folder.is_dir():return False
    target=unicodedata.normalize('NFC',str(root)).rstrip('/')
    for record in folder.iterdir():
        if record.is_symlink() or not (record/'transaction.json').is_file():continue
        try:
            t=_journal(record)
            if _need(t['schema'])!='inplace-v1' or tx.receipt(record,'transaction-completed.json','completed') is None:continue
            if tx.receipt(record,'transaction-rolled-back.json','rolled_back') is not None:continue
            source=unicodedata.normalize('NFC',_need(t['source_root'])).rstrip('/')
            # Like a replaced folder, only the folder the apply ran on (or one inside it) counts.
            if target==source:return True
            if target.startswith(source+'/'):
                rel=target[len(source)+1:]
                if any(_need(final).startswith(rel+'/') for final in _need(t['finals'])):return True
        except (OSError,ValueError,KeyError,TypeError,AttributeError):continue
    return False

_REPLACED=OrderedDict()
_REPLACED_LOCK=threading.Lock()

def _replaced_here(state,root,registered,current):
    """True when OmniForge's own applies lead from the registered identity to the current one.

    Only a proven chain is remembered; journals and receipts are never rewritten.
    """
    remembered=(str(state),str(root),tuple(registered),tuple(current))
    with _REPLACED_LOCK:
        if remembered in _REPLACED:return True
    pairs=[(tuple(a),tuple(b)) for a,b in _note_swaps(state,root)]
    seen={tuple(registered)};frontier=[tuple(registered)]
    while frontier:
        value=frontier.pop()
        if value==tuple(current):
            with _REPLACED_LOCK:
                _REPLACED[remembered]=True
                while len(_REPLACED)>64:_REPLACED.popitem(last=False)
            return True
        for a,b in pairs:
            if a==value and b not in seen:seen.add(b);frontier.append(b)
    return False

def _output_vault(output_root):
    """An Obsidian vault holding the result folder; the screen then points to vault sync instead."""
    from .vault_sync import obsidian_vault
    vault=obsidian_vault(output_root)
    return str(vault) if vault else None

MAX_PICKED_ITEMS=2000

def picked_items(items):
    """The folders and files picked below the input folder, or None for the whole folder: relative paths in NFC,
    no repeats, and nothing that a picked folder already covers."""
    if items is None:return None
    if not isinstance(items,list) or not items or len(items)>MAX_PICKED_ITEMS:raise ValueError("PICKED_ITEMS_INVALID")
    for value in items:
        if (not isinstance(value,str) or not value or len(value)>1024 or value.startswith('/') or '\\' in value
                or any(ord(c)<32 or ord(c)==127 for c in value)
                or any(part in ('','.','..') or part.startswith('.') for part in value.split('/'))):
            raise ValueError("PICKED_ITEMS_INVALID")
    kept=[]
    for value in sorted({unicodedata.normalize('NFC',v) for v in items},key=lambda v:(v.count('/'),v)):
        if not any(value.startswith(parent+'/') for parent in kept):kept.append(value)
    return sorted(kept)

def picked_starts(source,items):
    """Where a scan of picked items starts: (folder, None) for a picked folder, (parent, names) for picked files.
    An item that is gone or reached through a link refuses the scan, so it never drops out of the list unseen."""
    starts,files,listed=[],{},{}
    for rel in items:
        path=source
        for part in rel.split('/'):
            try:
                if path not in listed:listed[path]={unicodedata.normalize('NFC',name):name for name in os.listdir(path)}
            except OSError:raise ValueError("PICKED_ITEM_MISSING") from None
            if part not in listed[path]:raise ValueError("PICKED_ITEM_MISSING")
            parent,path=path,path/listed[path][part]
            if path.is_symlink():raise ValueError("PICKED_ITEM_MISSING")
        if path.is_dir():starts.append((path,None))
        elif path.is_file():files.setdefault(parent,set()).add(path.name)
        else:raise ValueError("PICKED_ITEM_MISSING")
    return starts+sorted(files.items())

class Libraries:
    def __init__(self,state):
        self.state=core.safe_path(Path(state),core.PROJECT/".local-runs")
        self.state.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.root=core.safe_path(self.state/"libraries",self.state)
        self.root.mkdir(exist_ok=True,mode=0o700)

    def config(self,library_id):
        folder=core.safe_path(self.root/key(library_id),self.root)
        cfg=json.loads(core.safe_path(folder/"registration.json",folder).read_text())
        if cfg.get("id")!=library_id:raise ValueError("LIBRARY_OWNER_MISMATCH")
        source,output,state=_validate_roots(cfg["input_root"],cfg["output_root"],self.state)
        # The registration (and every queue's pin of it) stays as written. A folder
        # that another tab's "원본에 적용" replaced in place is still this library's
        # folder; page() says which side changed. Anything else is a moved folder.
        for path,registered in ((source,cfg["input_identity"]),(output,cfg["output_identity"])):
            current=identity(path)
            if current!=registered and not _replaced_here(self.state,path,registered,current):
                raise ValueError("LIBRARY_ROOT_CHANGED")
        return cfg

    def changed_elsewhere(self,cfg):
        """Which registered folder another tab's original apply has replaced (config() verified how)."""
        return {side:identity(cfg[side+"_root"])!=cfg[side+"_identity"] or _note_inplace(self.state,Path(cfg[side+"_root"])) for side in ("input","output")}

    def db_path(self,library_id):
        cfg=self.config(library_id)
        return self.root/cfg["id"]/"catalog.sqlite"

    def register(self,input_root,output_root,recursive=False,items=None):
        if type(recursive) is not bool:raise ValueError("RECURSIVE_BOOLEAN_REQUIRED")
        items=picked_items(items)
        source,output,_=_validate_roots(input_root,output_root,self.state)
        if not source.is_dir():raise ValueError("INPUT_DIRECTORY_NOT_FOUND")
        if items:picked_starts(source,items)  # a pick that is gone or linked is refused before anything is recorded
        # Explicitly selecting a prior result root is a new input scope.
        # Descendant generated outputs remain excluded by scan(); path overlap
        # and immutable publication checks still apply.
        output.mkdir(parents=True,exist_ok=True,mode=0o700)
        source,output,_=_validate_roots(source,output,self.state)
        # Confirm the destination before recording a usable registration.
        # A readable directory can still reject creation of result files.
        _writable(output)
        for folder in self.root.iterdir():
            if not folder.is_dir() or folder.is_symlink():continue
            p=folder/"registration.json"
            if not p.is_file():continue
            cfg=json.loads(p.read_text())
            if cfg.get('catalog_schema')==CATALOG_SCHEMA and cfg.get('failure_policy')==failures.POLICY and (cfg["input_root"],cfg["output_root"],cfg["recursive"],cfg.get("items"))==(str(source),str(output),recursive,items):
                try:self.config(cfg["id"])
                except ValueError as exc:
                    # Explicit folder selection establishes a new registration
                    # when a directory was replaced. Historical ownership and
                    # all its queue pins stay unchanged and remain blocked.
                    if str(exc)!='LIBRARY_ROOT_CHANGED':raise
                    continue
                return self.page(cfg["id"])
        lib=uuid.uuid4().hex
        folder=self.root/lib;folder.mkdir(mode=0o700)
        cfg={"schema":"omniforge.library.v1","catalog_schema":CATALOG_SCHEMA,"id":lib,"input_root":str(source),
             "output_root":str(output),"recursive":recursive,"input_identity":identity(source),
             "output_identity":identity(output),"created_at":batch.now(),"failure_policy":failures.POLICY}
        if items:cfg["items"]=items  # only the picked folders and files below input_root are scanned (2026-12-24)
        core.write_new(folder/"registration.json",cfg)
        core.write_new(folder/"catalog.sqlite",b"")
        with database(folder/"catalog.sqlite") as db:
            db.executescript("""
            CREATE TABLE scans(generation INTEGER PRIMARY KEY,state TEXT NOT NULL,created_at TEXT NOT NULL,count INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE documents(id TEXT PRIMARY KEY,relative_path TEXT NOT NULL,
              source_hash TEXT,profile_key TEXT,run_path TEXT,queue_id TEXT,job_id TEXT,export_json TEXT);
            CREATE TABLE entries(generation INTEGER NOT NULL,document_id TEXT NOT NULL,
              relative_path TEXT NOT NULL,snapshot_json TEXT NOT NULL,bytes INTEGER NOT NULL,format TEXT NOT NULL,ownership_reason TEXT NOT NULL,
              PRIMARY KEY(generation,document_id));
            CREATE INDEX entries_page ON entries(generation,relative_path);
            CREATE INDEX entries_path ON entries(relative_path,generation DESC);
            CREATE INDEX entries_document ON entries(document_id,generation DESC);
            CREATE INDEX entries_inode ON entries(json_extract(snapshot_json,'$[0]'),json_extract(snapshot_json,'$[1]'),generation DESC);
            CREATE TABLE moves(generation INTEGER NOT NULL,document_id TEXT NOT NULL,
              old_path TEXT NOT NULL,new_path TEXT NOT NULL,source_sha256 TEXT NOT NULL,evidence_json TEXT NOT NULL,
              PRIMARY KEY(generation,document_id));
            """)
            failures.schema(db)
        return self.scan(lib)

    def list(self):
        values=[]
        for p in sorted(self.root.glob("*/registration.json")):
            if p.is_symlink() or p.parent.is_symlink():continue
            cfg=json.loads(p.read_text())
            try:values.append(self.page(cfg["id"],limit=1))
            except (ValueError,OSError):values.append({"id":cfg["id"],"state":"unavailable"})
        return {"items":values}

    def _generated_output_roots(self,cfg,*,include_ancestors=False):
        """Exclude only pinned registrations or authenticated generated receipts.

        Folder names alone never prove that a user's directory is generated.
        Adjacent-copy/original MD jobs point at their input and are deliberately
        not excluded. Only separate, durable legacy result roots are accepted.
        """
        source=Path(cfg['input_root']);outputs={Path(cfg['output_root'])}
        for registration in self.root.glob('*/registration.json'):
            if registration.is_symlink():continue
            try:
                known=self.config(registration.parent.name)
                destination=Path(known['output_root'])
                if (_directory_contains(destination,source) and identity(destination)!=identity(source)
                        or include_ancestors and _directory_contains(source,destination)):outputs.add(destination)
            except (OSError,ValueError,KeyError,TypeError,json.JSONDecodeError):continue
        from .markdown_batch import verified_generated_output_roots
        def relevant(destination):
            return ((_directory_contains(destination,source) and identity(destination)!=identity(source))
                    or include_ancestors and _directory_contains(source,destination))
        outputs.update(verified_generated_output_roots(self.state,relevant))
        return outputs

    def scan(self,library_id):
        cfg=self.config(library_id)
        if cfg.get('catalog_schema')!=CATALOG_SCHEMA:raise ValueError('LIBRARY_CATALOG_REQUIRES_NEW_REGISTRATION')
        if cfg.get('failure_policy')!=failures.POLICY:raise ValueError('LIBRARY_FAILURE_HISTORY_UNVERIFIED')
        from .documents import EXTENSIONS
        path=self.db_path(library_id)
        from .library_export import authenticated_generated_assets
        generated_assets=authenticated_generated_assets(self.state,Path(cfg['input_root']))
        generated_outputs=self._generated_output_roots(cfg)
        generated_identities={tuple(identity(p)) for p in generated_outputs if p.is_dir()}
        with database(path) as db:
            db.execute('CREATE TABLE IF NOT EXISTS scan_ignored (generation INTEGER NOT NULL,format TEXT NOT NULL,count INTEGER NOT NULL,PRIMARY KEY(generation,format))')
            generation=db.execute("SELECT COALESCE(MAX(generation),0)+1 FROM scans").fetchone()[0]
            db.execute("INSERT INTO scans VALUES(?,'scanning',?,0)",(generation,batch.now()))
            count=0
            ignored={}
            pending=picked_starts(Path(cfg["input_root"]),cfg["items"]) if cfg.get("items") else [(Path(cfg["input_root"]),None)]
            if cfg.get("items"):
                # A whole-folder scan leaves the result folder out; a pick that names it (⌘A in Finder) is refused
                # with a sentence instead: earlier results must not come back as source documents.
                for start,_ in pending:
                    folder=start
                    while folder!=Path(cfg["input_root"]):
                        info=os.stat(folder,follow_symlinks=False)
                        if (info.st_dev,info.st_ino) in generated_identities:raise ValueError("PICKED_ITEM_IS_RESULT")
                        folder=folder.parent
            while pending:
                directory,only=pending.pop()
                core.safe_path(directory,Path(cfg["input_root"]))
                with os.scandir(directory) as entries:
                    for entry in entries:
                        if only is not None and entry.name not in only:continue
                        if entry.name.startswith(".") or entry.is_symlink():continue
                        if entry.is_dir(follow_symlinks=False):
                            stat_result=entry.stat(follow_symlinks=False)
                            if (stat_result.st_dev,stat_result.st_ino) in generated_identities:continue
                            if cfg["recursive"]:pending.append((Path(entry.path),None))
                            continue
                        if not entry.is_file(follow_symlinks=False):continue
                        suffix=Path(entry.name).suffix.lower()
                        if suffix not in EXTENSIONS:
                            kind=suffix if suffix and len(suffix)<=32 else '(확장자 없음)' if not suffix else '(그 외 형식)'
                            if kind not in ignored and len([k for k in ignored if k!='(그 외 형식)'])>=31:kind='(그 외 형식)'
                            ignored[kind]=ignored.get(kind,0)+1
                            continue
                        p=core.safe_path(Path(entry.path),Path(cfg["input_root"]))
                        rel=p.relative_to(cfg["input_root"]).as_posix()
                        asset_pins=generated_assets.get(unicodedata.normalize('NFC',rel),set())
                        if asset_pins:
                            stat=entry.stat(follow_symlinks=False)
                            if (stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns) in asset_pins:continue
                        previous=db.execute('''SELECT e.document_id FROM entries e WHERE e.relative_path=?
                          AND e.generation=(SELECT MAX(generation) FROM entries WHERE document_id=e.document_id)
                          ORDER BY e.generation DESC LIMIT 1''',(rel,)).fetchone()
                        doc=previous[0] if previous else hashlib.sha256((library_id+"\0"+rel).encode()).hexdigest()[:32]
                        # A historical path may now belong to a renamed document.
                        # Its replacement gets a new owner, never that old ID.
                        if not previous and db.execute('SELECT 1 FROM documents WHERE id=?',(doc,)).fetchone():
                            doc=uuid.uuid4().hex
                        stamp=snapshot(p)
                        db.execute("INSERT INTO entries VALUES(?,?,?,?,?,?,?)",
                            (generation,doc,rel,json.dumps(stamp),stamp[2],p.suffix.lower()[1:],'same_active_path' if previous else 'new_path'))
                        count+=1
            # A rename may inherit identity only from a single, absent, verified
            # result with the same device/inode AND current full source SHA.
            cursor=''
            while True:
                new_entries=db.execute("""SELECT e.* FROM entries e WHERE e.generation=? AND e.relative_path>? AND NOT EXISTS
                  (SELECT 1 FROM documents d WHERE d.id=e.document_id) ORDER BY e.relative_path LIMIT 200""",(generation,cursor)).fetchall()
                if not new_entries:break
                for entry in new_entries:
                    cursor=entry['relative_path'];inode=json.loads(entry['snapshot_json'])[:2]
                    current_inode_count=db.execute("""SELECT COUNT(*) FROM entries WHERE generation=?
                      AND json_extract(snapshot_json,'$[0]')=? AND json_extract(snapshot_json,'$[1]')=?""",(generation,*inode)).fetchone()[0]
                    # Both sides must be unique. Choosing the first of multiple
                    # hardlinked new paths would make identity depend on order.
                    if current_inode_count!=1:
                        db.execute('UPDATE entries SET ownership_reason=? WHERE generation=? AND document_id=?',('ambiguous_multiple_new_paths_not_linked',generation,entry['document_id']))
                        continue
                    matches=db.execute("""SELECT d.*,e.relative_path AS last_path,e.snapshot_json FROM entries e
                      JOIN documents d ON d.id=e.document_id WHERE
                      json_extract(e.snapshot_json,'$[0]')=? AND json_extract(e.snapshot_json,'$[1]')=?
                      AND e.generation=(SELECT MAX(generation) FROM entries WHERE document_id=d.id)
                      AND d.source_hash IS NOT NULL AND NOT EXISTS
                      (SELECT 1 FROM entries n WHERE n.generation=? AND n.document_id=d.id) LIMIT 2""",(*inode,generation)).fetchall()
                    if len(matches)!=1:
                        if len(matches)>1:db.execute('UPDATE entries SET ownership_reason=? WHERE generation=? AND document_id=?',('ambiguous_multiple_prior_owners_not_linked',generation,entry['document_id']))
                        continue
                    old=matches[0];path=core.safe_path(Path(cfg['input_root'])/entry['relative_path'],Path(cfg['input_root']))
                    fingerprint=source_digest(path,lambda:False)
                    if fingerprint!=old['source_hash']:
                        db.execute('UPDATE entries SET ownership_reason=? WHERE generation=? AND document_id=?',('prior_source_fingerprint_changed_new_owner',generation,entry['document_id']))
                        continue
                    verified_run(self,old['run_path'],library_id,old['id'],old['relative_path'],old['source_hash'],old['profile_key'])
                    db.execute('UPDATE entries SET document_id=?,ownership_reason=? WHERE generation=? AND document_id=?',(old['id'],'verified_unique_rename',generation,entry['document_id']))
                    db.execute('INSERT INTO moves VALUES(?,?,?,?,?,?)',(generation,old['id'],old['last_path'],entry['relative_path'],fingerprint,json.dumps({'basis':'unique_library_owner_device_inode_and_verified_full_sha','device_inode':inode})))
            for row in db.execute('SELECT document_id,relative_path FROM entries WHERE generation=?',(generation,)):
                db.execute('INSERT OR IGNORE INTO documents(id,relative_path) VALUES(?,?)',(row[0],row[1]))
            self.config(library_id)
            db.executemany('INSERT INTO scan_ignored VALUES(?,?,?)',[(generation,kind,n) for kind,n in sorted(ignored.items())])
            db.execute("UPDATE scans SET state='completed',count=? WHERE generation=?",(count,generation))
        return self.page(library_id)

    def page(self,library_id,offset=0,limit=100):
        if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=MAX_PAGE:
            raise ValueError("LIBRARY_PAGE_INVALID")
        cfg=self.config(library_id)
        with database(self.db_path(library_id)) as db:
            scan=db.execute("SELECT * FROM scans WHERE state='completed' ORDER BY generation DESC LIMIT 1").fetchone()
            generation=scan["generation"] if scan else 0
            reason='ownership_reason' if cfg.get('catalog_schema')==CATALOG_SCHEMA else "'history_only' AS ownership_reason"
            rows=db.execute(f"SELECT document_id AS id,relative_path AS name,bytes,format,{reason} FROM entries WHERE generation=? ORDER BY relative_path LIMIT ? OFFSET ?",(generation,limit,offset)).fetchall()
            moved=db.execute('SELECT COUNT(*) FROM moves WHERE generation=?',(generation,)).fetchone()[0]
            missing=db.execute('SELECT COUNT(*) FROM documents d WHERE NOT EXISTS (SELECT 1 FROM entries e WHERE e.generation=? AND e.document_id=d.id)',(generation,)).fetchone()[0]
            ignored=dict(db.execute('SELECT format,count FROM scan_ignored WHERE generation=?',(generation,))) if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='scan_ignored'").fetchone() else {}
            from .library_plan import analysis
            plan=analysis(db,generation,ignored)
        return {**{n:cfg[n] for n in ("id","input_root","output_root","recursive")},"items":cfg.get("items"),
                "generation":generation,"total":scan["count"] if scan else 0,
                "offset":offset,"limit":limit,"documents":[{**dict(r), "admission_error":"SOURCE_EMPTY" if r["bytes"]==0 else None} for r in rows],"state":"ready" if cfg.get('catalog_schema')==CATALOG_SCHEMA and cfg.get('failure_policy')==failures.POLICY else "history_only",'changed_elsewhere':self.changed_elsewhere(cfg),'output_vault':_output_vault(cfg["output_root"]),'moved':moved,'missing':missing,'ignored_formats':ignored,'analysis':plan}

    def create_queue(self,library_id,generation,queue_root,queue_id,mode="focus",*,selected_ids=None,excluded_ids=None,naming="plain",markdown_with_html=False,order="auto",split_pdf=False,pdf_chunk_pages=40,output_layout="notes"):
        from .library_plan import order_config,freeze
        processing_order=order_config(order)
        from .conversion_options import validate as conversion_options
        chosen_options=conversion_options(markdown_with_html,split_pdf,pdf_chunk_pages)
        cfg=self.config(library_id)
        if cfg.get('catalog_schema')!=CATALOG_SCHEMA:raise ValueError('LIBRARY_CATALOG_REQUIRES_NEW_REGISTRATION')
        if cfg.get('failure_policy')!=failures.POLICY:raise ValueError('LIBRARY_FAILURE_HISTORY_UNVERIFIED')
        if mode not in ("focus","balanced","parallel"):raise ValueError("LIBRARY_MODE_INVALID")
        if output_layout not in ('notes','flat'):raise ValueError('LIBRARY_OUTPUT_LAYOUT_INVALID')
        if naming not in ('plain','brand','date'):raise ValueError('LIBRARY_NAMING_INVALID')
        if selected_ids is not None and excluded_ids is not None:raise ValueError('LIBRARY_SELECTION_INVALID')
        for values in (selected_ids,excluded_ids):
            if values is not None and (not isinstance(values,list)
                    or any(not isinstance(v,str) or not re.fullmatch(r'[0-9a-f]{32}',v) for v in values)
                    or len(set(values))!=len(values)):
                raise ValueError('LIBRARY_SELECTION_INVALID')
        if type(generation) is not int or generation<1:raise ValueError("LIBRARY_GENERATION_INVALID")
        queue=core.allocate_run(queue_root)
        (queue/"items").mkdir(mode=0o700)
        core.write_new(queue/"queue.sqlite",b"")
        with database(self.db_path(library_id)) as source, database(queue/"queue.sqlite") as db:
            scan=source.execute("SELECT * FROM scans WHERE generation=? AND state='completed'",(generation,)).fetchone()
            latest=source.execute("SELECT MAX(generation) FROM scans WHERE state='completed'").fetchone()[0]
            if not scan or latest!=generation:raise ValueError("LIBRARY_SCAN_STALE")
            db.executescript("""
            CREATE TABLE control(id INTEGER PRIMARY KEY CHECK(id=1),state TEXT NOT NULL,token TEXT,cancel_requested INTEGER NOT NULL DEFAULT 0);
            INSERT INTO control(id,state) VALUES(1,'ready');
            CREATE TABLE jobs(id TEXT PRIMARY KEY,source_path TEXT NOT NULL,state TEXT NOT NULL,quality TEXT,error TEXT,last_attempt INTEGER);
            CREATE TABLE attempts(id INTEGER PRIMARY KEY AUTOINCREMENT,job_id TEXT NOT NULL REFERENCES jobs(id),
            conversion_key TEXT NOT NULL,source_hash TEXT NOT NULL,profile_json TEXT NOT NULL,state TEXT NOT NULL,
            run_path TEXT,error TEXT,reasons_json TEXT NOT NULL,previous_run TEXT,started_at TEXT NOT NULL,ended_at TEXT);
            CREATE TABLE library_items(job_id TEXT PRIMARY KEY,document_id TEXT NOT NULL,relative_path TEXT NOT NULL,snapshot_json TEXT NOT NULL,export_json TEXT,
              run_path TEXT,source_hash TEXT,profile_key TEXT,manifest_sha256 TEXT,ownership_reason TEXT NOT NULL);
            CREATE INDEX jobs_state ON jobs(state);
            CREATE INDEX attempts_job ON attempts(job_id);
            PRAGMA user_version=1;
            """)
            selected=set(selected_ids) if selected_ids is not None else None
            excluded=set(excluded_ids or [])
            for identity in (selected if selected is not None else excluded):
                if source.execute('SELECT 1 FROM entries WHERE generation=? AND document_id=?',(generation,identity)).fetchone() is None:
                    raise ValueError('LIBRARY_SELECTION_STALE')
            selected_count=len(selected) if selected is not None else scan['count']-len(excluded)
            from .library_export import collision_suffixes
            naming_collisions=collision_suffixes(source.execute("SELECT document_id,relative_path FROM entries WHERE generation=? ORDER BY relative_path",(generation,)))
            for index,row in enumerate(source.execute("SELECT * FROM entries WHERE generation=? ORDER BY relative_path",(generation,)),1):
                chosen=row['document_id'] in selected if selected is not None else row['document_id'] not in excluded
                job=("PDF" if row["format"]=="pdf" else "DOC")+str(index).zfill(6)
                db.execute("INSERT INTO jobs(id,source_path,state,error) VALUES(?,?,?,?)",(job,str(Path(cfg["input_root"])/row["relative_path"]),
                    ('failure_blocked' if row['bytes']==0 else 'waiting') if chosen else 'skipped',('SOURCE_EMPTY' if row['bytes']==0 else None) if chosen else 'USER_EXCLUDED'))
                db.execute("INSERT INTO library_items(job_id,document_id,relative_path,snapshot_json,ownership_reason) VALUES(?,?,?,?,?)",(job,row["document_id"],row["relative_path"],row["snapshot_json"],row['ownership_reason']))
            batch._skip_schema(db)
            failures.queue_schema(db)
            freeze(db,queue,processing_order)
            frozen_items=[dict(r) for r in db.execute("SELECT i.job_id,i.document_id,i.relative_path,i.snapshot_json,i.ownership_reason,j.source_path FROM library_items i JOIN jobs j ON j.id=i.job_id ORDER BY i.job_id")]
        core.write_new(queue/"library.json",{"schema":"omniforge.library-queue.v1","library_id":library_id,
            "generation":generation,"state_root":str(self.state),"queue_id":key(queue_id),"mode":mode,
            "registration_sha256":core.digest(self.root/library_id/"registration.json"),"failure_policy":failures.POLICY,
            'conversion_options':chosen_options,'output_layout':output_layout,'naming':naming,'naming_date':batch.now()[:10],'naming_collisions':naming_collisions,
            'processing_order':processing_order})
        core.write_new(queue/"queue-items.json",frozen_items)
        core.write_new(queue/"queue-created.json",{"schema":1,"selected":selected_count,"excluded":scan["count"]-selected_count,
          'library_sha256':core.digest(queue/'library.json'),'queue_id':queue_id,'items_sha256':core.digest(queue/'queue-items.json'),
          'schedule_sha256':core.digest(queue/'processing-schedule.json')})
        return queue

    def status(self,queue,offset=0,limit=100):
        if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=MAX_PAGE:raise ValueError("LIBRARY_PAGE_INVALID")
        binding=load_binding(queue)
        with database(Path(queue)/"queue.sqlite",timeout=1) as db:
            from .library_plan import has_schedule
            ordered=has_schedule(binding,db)
            schedule_join=' JOIN processing_schedule s ON s.job_id=j.id' if ordered else ''
            schedule_order='s.ordinal' if ordered else 'j.id'
            control=db.execute("SELECT * FROM control WHERE id=1").fetchone()
            counts={r[0]:r[1] for r in db.execute("SELECT state,COUNT(*) FROM jobs GROUP BY state")}
            active_rows=db.execute("""SELECT j.id,j.last_attempt AS attempt_id,i.relative_path AS name
              FROM jobs j JOIN library_items i ON i.job_id=j.id WHERE j.state='running' ORDER BY j.id LIMIT 2""").fetchall()
            active=active_rows[0] if active_rows else None
            rows=db.execute(f"""SELECT j.id,j.state,j.quality,j.error,j.last_attempt AS attempt_id,
              i.document_id,i.relative_path AS name,i.export_json,
              (SELECT COUNT(*) FROM attempts a WHERE a.job_id=j.id) AS attempts
              FROM jobs j JOIN library_items i ON i.job_id=j.id {schedule_join} ORDER BY {schedule_order} LIMIT ? OFFSET ?""",(limit,offset)).fetchall()
            items=[]
            for r in rows:
                item=dict(r);receipt=json.loads(item.pop("export_json") or "null")
                item["format"]=Path(item["name"]).suffix.lower()[1:]
                if receipt:
                    item["note_path"]=receipt["note_path"]
                    item['quality_reasons']=receipt.get('quality',{}).get('review_reasons',[])
                    from .review import present
                    item['review_presentation']=present(receipt.get('quality'), state='completed' if item['state']=='reused' else item['state'])
                    from .review import REASON_GUIDANCE
                    item['quality_guidance']=[REASON_GUIDANCE.get(reason,'기록된 품질 신호: '+str(reason)) for reason in item['quality_reasons']]
                    if receipt.get('_publication_recovery'):
                        item['publication_stage']='completed_core_publication_recovery'
                    base="/api/library-queues/"+binding["queue_id"]+"/jobs/"+item["id"]
                    item.update(download_md=base+"/note.md",download_zip=base+"/bundle.zip",result_url=base+"/result")
                if binding.get("failure_policy")==failures.POLICY:
                    prior=db.execute("SELECT reference_json FROM prior_failures WHERE job_id=?",(item["id"],)).fetchone()
                    if prior and item["state"] in ("failed","deferred_failed"):
                        try:
                            reference=json.loads(prior[0])
                            failures.verify_reference(self,binding['library_id'],reference)
                            if reference['document_id']!=item['document_id']:raise ValueError('LIBRARY_FAILURE_OWNER_CHANGED')
                            item["prior_failure_reference"]=reference
                            item["prior_failure_ended_at"]=reference["ended_at"]
                        except (ValueError,OSError,KeyError,TypeError) as exc:
                            item['state']='failure_blocked';item['error']=batch.safe_error(exc)
                    elif item['state'] in ('failed','deferred_failed'):
                        try:
                            if item['state']!='failed' or item['attempt_id'] is None:raise ValueError('LIBRARY_FAILURE_HISTORY_UNVERIFIED')
                            proof=failures.verified_proof(queue,item['attempt_id'])
                            if proof['document_id']!=item['document_id']:raise ValueError('LIBRARY_FAILURE_OWNER_CHANGED')
                            item['prior_failure_reference']=failures.reference(queue,proof)
                            item['prior_failure_ended_at']=proof['ended_at']
                        except (ValueError,OSError,KeyError,TypeError) as exc:
                            item['state']='failure_blocked';item['error']=batch.safe_error(exc)
                    if item['state']!=r['state']:
                        counts[r['state']]-=1
                        counts[item['state']]=counts.get(item['state'],0)+1
                if item['state'] in ('completed','reused') and receipt:
                    try:
                        from .library_note_view import resolve as note_resolve
                        resolved=note_resolve(self,queue,item['id'])
                        item['provenance']=resolved['provenance']
                        # Export receipts intentionally retain a compact status.
                        # Display scope comes from the verified, cached manifest.
                        from .review import present
                        item['review_presentation']=present(resolved['quality'],resolved['processing'],state='completed')
                    except (OSError,ValueError,KeyError,TypeError) as exc:
                        item['provenance']={'verified':False,'error':batch.safe_error(exc)}
                if item['format']=='pdf' and item.get('attempt_id'):
                    attempt=db.execute('SELECT run_path FROM attempts WHERE id=?',(item['attempt_id'],)).fetchone()
                    if attempt and attempt['run_path']:
                        try:
                            owner=core.safe_path(Path(attempt['run_path']),Path(queue)/'items'/item['id'])
                            start=core.safe_path(owner/'started.json',owner)
                            if start.stat().st_size>16*1024**2:raise ValueError('PDF_CHUNK_PROGRESS_METADATA_LIMIT')
                            start_record=json.loads(start.read_text())
                            from .pdf_chunk_status import progress
                            item['chunk_progress']=progress(owner.parent,conversion_key=start_record.get('conversion_key'))
                        except (OSError,ValueError,KeyError,TypeError):
                            item['chunk_progress_unavailable']=True
                items.append(item)
        return {"id":binding["queue_id"],"library_id":binding["library_id"],"generation":binding["generation"],
            "state":control["state"],"counts":counts,"total":sum(counts.values()),"items":items,
            "offset":offset,"limit":limit,"worker_generation":control["token"],"mode":binding["mode"],
            'active_item':dict(active) if active else None,'active_items':[dict(row) for row in active_rows],
            'active_count':len(active_rows),'parallelism':2 if binding['mode']=='parallel' else 1,
            'conversion_options':binding.get('conversion_options', {'markdown_with_html':False}),'output_layout':binding.get('output_layout','notes'),'naming':binding.get('naming','legacy'),'naming_date':binding.get('naming_date'),
            'processing_order':binding.get('processing_order',{'schema':'legacy','requested':'list','effective':'legacy_id'}),
            'history_read_only':binding['config'].get('catalog_schema')!=CATALOG_SCHEMA or binding.get('failure_policy')!=failures.POLICY}

    def result_source(self,queue,job,*,budget_only=False):
        """Resolve a current library selection to its exact preserved owner run."""
        binding=load_binding(queue)
        if not re.fullmatch(r"(?:PDF|DOC)[0-9]{6}",job):raise ValueError("INVALID_JOB_ID")
        failures.frozen_item(queue,job)
        with database(Path(queue)/"queue.sqlite",timeout=1) as db:
            row=db.execute("SELECT * FROM library_items WHERE job_id=?",(job,)).fetchone()
            current=db.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone()
        if current is None or current['state'] not in ('completed','reused'):
            raise ValueError('LIBRARY_EXPORT_UNAVAILABLE')
        if row is None or not row['export_json']:raise ValueError("LIBRARY_EXPORT_UNAVAILABLE")
        receipt=json.loads(row['export_json'])
        pin=verified_export_pin(queue,job,receipt,row['run_path'],row['profile_key'])
        if pin.get('queue_id')!=binding['queue_id'] or pin.get('document_id')!=row['document_id']:
            raise ValueError('LIBRARY_EXPORT_OWNER_MISMATCH')
        expected={'library_id':binding['library_id'],'document_id':row['document_id'],
                  'relative_path':row['relative_path'],'generation':binding['generation'],
                  'source_sha256':row['source_hash'],'source_manifest_sha256':row['manifest_sha256']}
        if any(receipt.get(k)!=v for k,v in expected.items()):raise ValueError('LIBRARY_EXPORT_OWNER_MISMATCH')
        if budget_only:
            # Declared artifact sizes are checked before hashing any bodies.
            # This bounded pointer is never sufficient to authorize a read.
            return {'run':core.safe_path(Path(row['run_path']),self.state/'queues')}
        run,manifest=verified_run(self,row['run_path'],binding['library_id'],row['document_id'],row['relative_path'],row['source_hash'],row['profile_key'])
        if core.digest(run/'results/manifest.json')!=row['manifest_sha256']:raise ValueError('LIBRARY_RESULT_CHANGED')
        owner_queue=run.parents[2]
        owner_binding,owner_item=failures.frozen_item(owner_queue,run.parent.name)
        if owner_binding['library_id']!=binding['library_id'] or owner_item['document_id']!=row['document_id']:
            raise ValueError('LIBRARY_RUN_OWNER_MISMATCH')
        with database(owner_queue/'queue.sqlite',timeout=1) as db:
            owners=db.execute('SELECT * FROM attempts WHERE job_id=? AND run_path=?',(run.parent.name,str(run))).fetchall()
        if len(owners)!=1:raise ValueError('LIBRARY_RUN_OWNER_AMBIGUOUS')
        attempt=dict(owners[0])
        publication_owner=None
        if receipt.get('_publication_recovery'):
            from .library_publication_recovery import verify_receipt
            publication_owner=verify_receipt(self,receipt)
            if publication_owner['run']!=str(run) or publication_owner['attempt']['id']!=attempt['id']:
                raise ValueError('LIBRARY_PUBLICATION_OWNER_CHANGED')
        if (attempt['state']!='completed' and not publication_owner) or batch.attempt_run(owner_queue,attempt)!=run:
            raise ValueError('LIBRARY_RESULT_CHANGED')
        from .markdown_privacy import read_file,MAX_ASSET_BYTES
        notes=[f for f in receipt['files'] if f['path']==receipt['note_path']]
        if len(notes)!=1:raise ValueError('LIBRARY_EXPORT_OWNER_MISMATCH')
        note=read_file(Path(binding['config']['output_root']),notes[0]['path'],MAX_ASSET_BYTES)
        if len(note)!=notes[0]['bytes'] or hashlib.sha256(note).hexdigest()!=notes[0]['sha256']:
            raise ValueError('LIBRARY_EXPORT_CHANGED')
        identity={'queue_id':binding['queue_id'],'job_id':job,'library_id':binding['library_id'],
            'document_id':row['document_id'],'source_hash':row['source_hash'],'profile_key':row['profile_key'],
            'manifest_sha256':row['manifest_sha256'],'export_pin_sha256':receipt['_library_pin_sha256'],
            'owner_queue_id':owner_binding['queue_id'],'owner_job_id':attempt['job_id'],'owner_attempt_id':attempt['id']}
        if publication_owner:
            identity.update(publication_recovery=receipt['_publication_recovery'],owner_attempt_state=attempt['state'])
        return {'run':run,'manifest':manifest,'attempt':attempt,'owner_queue':owner_queue,
                'identity':identity,'receipt':receipt,'binding':binding}

    def note_view(self,queue,job,variant='converted',offset=0,sha256=None):
        from .library_note_view import read_page
        value = read_page(self,queue,job,variant,offset,sha256)
        value['download_url'] = ('/api/library-queues/' + load_binding(queue)['queue_id'] +
                                 '/jobs/' + job + '/view-note/' + variant + '/' + value['sha256'] + '.md')
        return value

    def note_download(self,queue,job,variant,sha256):
        from .library_note_view import download
        return download(self,queue,job,variant,sha256)

    def artifact(self,queue,job,kind):
        resolved=self.result_source(queue,job)
        binding,receipt,run,manifest=(resolved[k] for k in ('binding','receipt','run','manifest'))
        cfg=self.config(load_binding(queue)["library_id"])
        output=Path(cfg["output_root"])
        from .markdown_privacy import read_file, MAX_ASSET_BYTES
        def verified(info):
            data=read_file(output,info['path'],MAX_ASSET_BYTES)
            if hashlib.sha256(data).hexdigest()!=info['sha256'] or len(data)!=info['bytes']:
                raise ValueError('LIBRARY_EXPORT_CHANGED')
            return data
        if kind=="result":
            paths={f["path"]:f for f in receipt["files"]}
            note=verified(paths[receipt['note_path']]).decode('utf-8')
            base='/api/library-queues/'+load_binding(queue)['queue_id']+'/jobs/'+job
            assets=[{'name':f['path'],'url':base+'/assets/'+str(i),'sha256':f['sha256']} for i,f in enumerate(receipt['files'])
                    if Path(f['path']).suffix.lower() in ('.png','.jpg','.jpeg','.webp','.gif')]
            attachments=[{'name':f['path'],'url':base+'/files/'+str(i),'sha256':f['sha256'],'bytes':f['bytes']}
                         for i,f in enumerate(receipt['files'])
                         if Path(f['path']).suffix.lower() not in ('.png','.jpg','.jpeg','.webp','.gif')]
            from .library_preview import preview
            view=None
            preview_unavailable=None
            if len(note.encode())<=8*1024**2:
                try: view=preview(note,receipt,binding['queue_id'],job)
                except ValueError as exc:
                    if str(exc)!='PREVIEW_INPUT_TOO_LARGE':raise
                    preview_unavailable='PREVIEW_INPUT_TOO_LARGE'
            else:preview_unavailable='PREVIEW_INPUT_TOO_LARGE'
            return {"note":note,"receipt":receipt,'assets':assets,'attachments':attachments,'preview':view,'preview_unavailable':preview_unavailable,'result_kind':manifest.get('result_kind','markdown'),'source_preservation':manifest.get('processing',{}).get('source_image_preservation'),'result_pin':hashlib.sha256(json.dumps(receipt,sort_keys=True).encode()).hexdigest()}
        if kind=="note.md":
            info=next(f for f in receipt["files"] if f["path"]==receipt["note_path"])
            return Path(info['path']).name,verified(info)
        elif kind=="bundle.zip":
            from .library_export import download_receipt
            downloaded=download_receipt(output,receipt)
            if any(downloaded[name]!=receipt[name] for name in ('library_id','document_id','source_sha256','source_manifest_sha256','package_sha256')):
                raise ValueError('LIBRARY_DOWNLOAD_OWNER_CHANGED')
            info=downloaded['archive']
            return Path(info['path']).name,verified(info)
        elif kind.startswith(('assets/','files/')):
            index=int(kind.split('/')[1])
            if index>=len(receipt['files']):raise ValueError('LIBRARY_ARTIFACT_INVALID')
            info=receipt['files'][index]
            if kind.startswith('assets/') and Path(info['path']).suffix.lower() not in ('.png','.jpg','.jpeg','.webp','.gif'):raise ValueError('LIBRARY_ARTIFACT_INVALID')
            return Path(info['path']).name,verified(info)
        else:raise ValueError("LIBRARY_ARTIFACT_INVALID")

def load_binding(queue,expected_queue_id=None):
    queue=Path(queue)
    data=json.loads(core.safe_path(queue/"library.json",queue).read_text())
    if data.get("schema")!="omniforge.library-queue.v1":raise ValueError("LIBRARY_BINDING_INVALID")
    frozen=json.loads(core.safe_path(queue/'queue-created.json',queue).read_text())
    if frozen.get('library_sha256')!=core.digest(queue/'library.json') or frozen.get('queue_id')!=data.get('queue_id'):
        raise ValueError('LIBRARY_QUEUE_OWNER_CHANGED')
    if expected_queue_id is not None and data.get('queue_id')!=expected_queue_id:
        raise ValueError('LIBRARY_QUEUE_OWNER_MISMATCH')
    from .conversion_options import from_binding
    from_binding(data)  # strict boolean schema; legacy bindings default to False
    if data.get('output_layout','notes') not in ('notes','flat'):raise ValueError('LIBRARY_OUTPUT_LAYOUT_INVALID')
    from .library_plan import from_binding as order_from_binding
    order_from_binding(data)
    manager=Libraries(core.safe_path(Path(data["state_root"]),core.PROJECT/".local-runs"))
    lib=key(data["library_id"]);key(data["queue_id"])
    config=manager.config(lib)
    if core.digest(manager.root/lib/"registration.json")!=data["registration_sha256"]:
        raise ValueError("LIBRARY_OWNER_CHANGED")
    expected=core.safe_path(queue,manager.state/"queues")
    if expected.parent!=manager.state/"queues":raise ValueError("QUEUE_PATH_INVALID")
    return {**data,"config":config}

def verified_run(manager,run_path,library_id,document_id,relative_path,source_hash,conversion):
    run=core.safe_path(Path(run_path),manager.state/'queues')
    owner_queue=run.parents[2]
    binding=load_binding(owner_queue)
    if binding['library_id']!=library_id or run.parent.parent!=owner_queue/'items':raise ValueError('LIBRARY_RUN_OWNER_MISMATCH')
    with database(owner_queue/'queue.sqlite') as db:
        owner=db.execute('SELECT * FROM library_items WHERE job_id=?',(run.parent.name,)).fetchone()
        attempt=db.execute('SELECT * FROM attempts WHERE job_id=? AND run_path=?',(run.parent.name,str(run))).fetchone()
    if not owner or owner['document_id']!=document_id or not attempt:
        raise ValueError('LIBRARY_RUN_OWNER_MISMATCH')
    if owner['relative_path']!=relative_path:
        with database(manager.db_path(library_id)) as catalog:
            known=catalog.execute('SELECT COUNT(DISTINCT relative_path) FROM entries WHERE document_id=? AND relative_path IN (?,?)',(document_id,owner['relative_path'],relative_path)).fetchone()[0]
        if known!=2:raise ValueError('LIBRARY_RUN_OWNER_MISMATCH')
    if attempt['source_hash']!=source_hash or attempt['conversion_key']!=conversion:raise ValueError('LIBRARY_RUN_PROFILE_MISMATCH')
    manifest=batch.completed_manifest(owner_queue,attempt)
    if not manifest:raise ValueError('LIBRARY_RESULT_CHANGED')
    source=None
    if any((run/'results'/n).is_file() for n in ('source-image-evidence.json','pdf-embedded-image-evidence.json')):
        sources=list((run/'input').glob('source.*'))
        if len(sources)!=1:raise ValueError('SOURCE_IMAGE_SOURCE_MISSING_OR_AMBIGUOUS')
        source=core.safe_path(sources[0],run)
    _verified_source_images(run,manifest,source)
    return run,manifest

def _valid_prior(manager,doc,library_id):
    if not doc["run_path"]:return None
    return verified_run(manager,doc['run_path'],library_id,doc['id'],doc['relative_path'],doc['source_hash'],doc['profile_key'])

def _reusable_prior(manager,doc,library_id,fingerprint,profile):
    """Reuse a verified local adapter core after a source checkout moves.

    Historical profiles stay intact. Only the receipt's checkout path may
    differ, and the owned worker command must reproduce its exact old hash.
    """
    conversion=core.conversion_key(fingerprint,profile)
    if not doc or doc['source_hash']!=fingerprint or not doc['run_path']:
        return None,conversion
    if doc['profile_key']==conversion:
        return _valid_prior(manager,doc,library_id),conversion
    detected=profile.get('options',{}).get('format')
    if detected not in ('txt','png'):return None,conversion
    prior=_valid_prior(manager,doc,library_id)
    if not prior:return None,conversion
    run,_=prior
    with database(run.parents[2]/'queue.sqlite') as db:
        attempt=db.execute('SELECT profile_json FROM attempts WHERE run_path=? AND job_id=?',
                           (str(run),run.parent.name)).fetchone()
    if not attempt:return None,conversion
    old=json.loads(attempt['profile_json'])
    if core.conversion_key(fingerprint,old)!=doc['profile_key']:return None,conversion
    adjusted={**old,'engine':{**old.get('engine',{}),
                             'receipt_sha256':profile.get('engine',{}).get('receipt_sha256')}}
    if adjusted!=profile:return None,conversion
    command_path=core.safe_path(run/'logs/command.json',run)
    if not command_path.is_file() or command_path.stat().st_size>65536:return None,conversion
    command=json.loads(command_path.read_text())
    if not isinstance(command,list) or len(command)<3:return None,conversion
    position=2 if command[1]=='-B' else 3 if command[1:3]==['-I','-B'] else None
    if position is None or len(command)<=position:return None,conversion
    script=core.safe_path(Path(command[position]),core.PROJECT)
    if script.name!='local_document_worker.py' or script.parent.name!='omniforge':return None,conversion
    old_root=script.parent.parent
    for name,sha in old.get('implementation_sha256',{}).items():
        if Path(name).name!=name or core.digest(core.safe_path(old_root/'omniforge'/name,old_root))!=sha:
            return None,conversion
    from .documents import _runtime
    receipt=_runtime(Path('receipt-only.'+detected),{'detected_format':detected})
    if command[0]!=receipt.get('executables',[{}])[0].get('path'):return None,conversion
    def receipt_hash(value):
        return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    if receipt_hash(receipt)!=profile['engine']['receipt_sha256']:return None,conversion
    if receipt_hash({**receipt,'path':str(old_root)})!=old['engine']['receipt_sha256']:
        return None,conversion
    return prior,doc['profile_key']

@contextmanager
def owned_power(queue):
    from .power import stay_awake
    record=core.allocate_run(Path(queue)/'power')
    power=None
    try:
        with stay_awake() as power:
            core.write_new(record/'start.json',dict(power))
            yield power
    finally:
        if power is not None:core.write_new(record/'end.json',dict(power))

def prepare_retry(queue,only=None):
    return failures.prepare_retry(queue,only)

def prepare_start(queue):
    """Reserve one invocation before spawning; old cancellation never leaks into resume."""
    token=uuid.uuid4().hex
    with batch.worker_lock(queue), database(Path(queue)/'queue.sqlite',timeout=1) as db:
        with db:
            state=db.execute('SELECT state FROM control WHERE id=1').fetchone()[0]
            if state=='stopped':raise ValueError('QUEUE_PROTECTIVE_STOP_REQUIRES_REVIEW')
            db.execute("UPDATE control SET state='starting',token=?,cancel_requested=0 WHERE id=1",(token,))
    return token


def run_queue(queue,timeout=300,retry_failed=False,stopped=None,retry_request=None,start_token=None):
    queue=Path(queue)
    if load_binding(queue)['config'].get('catalog_schema')!=CATALOG_SCHEMA:raise ValueError('LIBRARY_CATALOG_REQUIRES_NEW_REGISTRATION')
    if (queue/'library.json').is_file() and load_binding(queue).get('failure_policy')!=failures.POLICY:raise ValueError('LIBRARY_FAILURE_HISTORY_UNVERIFIED')
    if retry_failed and retry_request is None:retry_request=prepare_retry(queue)
    from .library_limits import memory_budget, MemoryBudgetExceeded
    from .mp_tempdir import private_multiprocessing_dir
    private_multiprocessing_dir()
    from .library_publish_isolation import isolated_export
    try:
        # Each document's note export runs in its own short-lived process, so
        # its parse and package memory never stays with this worker.
        with memory_budget(queue), isolated_export():
            # Every mode uses document subprocess isolation; the scheduler
            # selects one or two slots from the immutable queue mode.
            from .library_parallel import run
            return run(queue,timeout,stopped,retry_request,start_token=start_token)
    except BaseException as exc:
        if str(exc) in ('QUEUE_ALREADY_RUNNING','LIBRARY_START_OWNER_CHANGED'):raise
        try:
            with batch.worker_lock(queue), database(queue/'queue.sqlite',timeout=1) as db:
                if isinstance(exc,MemoryBudgetExceeded):
                    # The monitor deliberately stops the whole worker. Preserve
                    # that guard while making the interrupted file's failure
                    # visible instead of leaving a stale "running" row.
                    error=batch.safe_error(exc)
                    proof_rows=[]
                    if load_binding(queue).get('failure_policy')==failures.POLICY:
                        for attempt in db.execute("SELECT * FROM attempts WHERE state='running'").fetchall():
                            ended=batch.now()
                            proof_rows.append((attempt['id'],failures.write_proof(queue,attempt,error,ended)))
                    db.execute("""UPDATE attempts SET state='failed',error=?,ended_at=?
                      WHERE state='running' AND id IN
                      (SELECT last_attempt FROM jobs WHERE state='running')""",(error,batch.now()))
                    db.execute("UPDATE jobs SET state='failed',quality=NULL,error=? WHERE state='running'",(error,))
                    if proof_rows:
                        for attempt_id,proof in proof_rows:
                            db.execute("UPDATE attempts SET ended_at=? WHERE id=?",(proof['ended_at'],attempt_id))
                        db.commit()
                        binding=load_binding(queue);manager=Libraries(binding['state_root'])
                        for _,proof in proof_rows:failures.index_proof(manager,binding['library_id'],queue,proof)
                db.execute("UPDATE control SET state='stopped' WHERE id=1")
        except (OSError,sqlite3.Error,RuntimeError,ValueError):pass
        try:
            core.write_new(core.allocate_run(queue/'stops')/'reason.json',
                {'state':'stopped','reason':batch.safe_error(exc),'recorded_at':batch.now(),
                 'queue_db_write_may_be_unavailable':True})
        except (OSError,ValueError):pass
        raise

def _run_queue(queue,timeout=300,retry_failed=False,stopped=None,retry_request=None):
    from .library_export import export_document
    queue=Path(queue);binding=load_binding(queue);cfg=binding["config"]
    manager=Libraries(binding["state_root"])
    source_root=Path(cfg["input_root"]);output=Path(cfg["output_root"])
    with batch.worker_lock(queue) as lock_fd, database(queue/"queue.sqlite",timeout=1) as db, owned_power(queue) as power:
        with db:db.execute("UPDATE control SET state='running',token=?,cancel_requested=0 WHERE id=1",(uuid.uuid4().hex,))
        def cancelled():
            return bool((stopped and stopped()) or db.execute("SELECT cancel_requested FROM control WHERE id=1").fetchone()[0])
        failures.recover_index(manager,binding["library_id"])
        request=failures.active_retry(queue,db,retry_request)
        batch.recover(db,queue)
        # Legacy recovery verifies conversion, while a library also requires
        # durable publication. Resume the uncommitted publication, never skip it.
        with db:db.execute("""UPDATE jobs SET state='waiting' WHERE state='completed'
          AND id IN (SELECT job_id FROM library_items WHERE export_json IS NULL)""")
        # Repair the independent catalog commit from the queue's durable receipt.
        # Current source ownership and profile are checked again before reuse.
        with database(manager.db_path(binding['library_id'])) as catalog:
            for item in db.execute("""SELECT i.* FROM library_items i JOIN jobs j ON j.id=i.job_id
              WHERE j.state IN ('completed','reused') AND i.export_json IS NOT NULL"""):
                if cancelled():break
                receipt=json.loads(item['export_json'])
                verified_export_pin(queue,item['job_id'],receipt,item['run_path'],item['profile_key'])
                doc=catalog.execute('SELECT * FROM documents WHERE id=?',(item['document_id'],)).fetchone()
                if doc and doc['run_path']==item['run_path'] and doc['source_hash']==item['source_hash'] and doc['profile_key']==item['profile_key']:continue
                if receipt.get('document_id')!=item['document_id'] or receipt.get('library_id')!=binding['library_id']:raise ValueError('LIBRARY_EXPORT_OWNER_MISMATCH')
                run,_=verified_run(manager,item['run_path'],binding['library_id'],item['document_id'],item['relative_path'],item['source_hash'],item['profile_key'])
                if core.digest(run/'results/manifest.json')!=item['manifest_sha256']:raise ValueError('LIBRARY_RESULT_CHANGED')
                catalog.execute("""UPDATE documents SET source_hash=?,profile_key=?,run_path=?,queue_id=?,job_id=?,export_json=? WHERE id=?""",
                    (item['source_hash'],item['profile_key'],str(run),binding['queue_id'],item['job_id'],item['export_json'],item['document_id']))
        core.write_new(core.allocate_run(queue/"power")/"assertion.json",dict(power))
        try:
            from .library_plan import verify_schedule,next_job,cursor
            ordered=verify_schedule(queue,binding,db)
            last=0 if ordered else ""
            while True:
                job=next_job(db,last,ordered)
                if not job or cancelled():break
                last=cursor(job,ordered)
                if request:
                    target=db.execute('SELECT * FROM retry_targets WHERE request_id=? AND job_id=?',(request['request_id'],job['id'])).fetchone()
                    if not target or target['state'] not in ('pending','running'):continue
                    if job['state'] in ('completed','reused','skipped'):
                        with db:failures.finish_target(db,request,job['id'],job['last_attempt'],job['state'])
                        continue
                elif job['state'] in ('completed','reused','skipped'):continue
                item=db.execute("SELECT * FROM library_items WHERE job_id=?",(job["id"],)).fetchone()
                attempt_id=None;fingerprint=None;profile=None;conversion=None
                try:
                    from .library_limits import file_deadline, MAX_SOURCE_BYTES
                    with file_deadline(timeout,lambda:cancelled() or bool(attempt_id and batch._skip_requested(db,attempt_id))):
                        manager.config(binding["library_id"])
                        failures.frozen_item(queue,job["id"])
                        free=os.statvfs(output).f_bavail*os.statvfs(output).f_frsize
                        if free<MIN_FREE:raise OSError(errno.ENOSPC,"LIBRARY_STORAGE_RESERVE")
                        source=core.safe_path(source_root/item["relative_path"],source_root)
                        if str(source)!=job["source_path"] or snapshot(source)!=json.loads(item["snapshot_json"]):
                            raise ValueError("SELECTED_DOCUMENT_CHANGED")
                        if source.stat().st_size==0:raise ValueError('SOURCE_EMPTY')
                        if source.stat().st_size>MAX_SOURCE_BYTES:raise ValueError('LIBRARY_SOURCE_SIZE_LIMIT')
                        fingerprint=source_digest(source,cancelled)
                        profile=batch.source_profile(source,**({'source_root':source_root} if source.suffix.lower() in {'.md','.markdown'} else {}),**binding.get('conversion_options',{}))
                        conversion=core.conversion_key(fingerprint,profile)
                        with database(manager.db_path(binding["library_id"])) as catalog:
                            doc=catalog.execute("SELECT * FROM documents WHERE id=?",(item["document_id"],)).fetchone()
                        prior,reused_conversion=_reusable_prior(manager,doc,binding['library_id'],fingerprint,profile)
                        failure=failures.source_failure(manager,binding['library_id'],item['document_id'],fingerprint) if not request else None
                        if request:
                            frozen=next(t for t in request['targets'] if t['job_id']==job['id'])
                            if frozen['source_hash']!=fingerprint or frozen['profile']!=profile or frozen['document_id']!=item['document_id']:
                                raise ValueError('LIBRARY_RETRY_SOURCE_PROFILE_CHANGED')
                        elif failure and not prior:
                            with db:failures.deferred(db,job['id'],failure)
                            print(json.dumps({'item':job['id'],'state':'deferred_failed','error':failure['error'],'prior_failure':failure}),flush=True)
                            continue
                        elif not request and job['state'] in ('failed','deferred_failed') and not prior:
                            raise ValueError('LIBRARY_FAILURE_HISTORY_UNVERIFIED')
                        if prior:conversion=reused_conversion
                        recovered=None
                        if request and not prior:
                            from .library_publication_recovery import publish_if_completed
                            if publish_if_completed(manager,binding,queue,db,job,item,request,fingerprint,profile,conversion,cancelled):
                                continue
                        if not prior and job['last_attempt'] and (not request or target['attempt_id']==job['last_attempt']):
                            previous=db.execute('SELECT * FROM attempts WHERE id=? AND job_id=?',(job['last_attempt'],job['id'])).fetchone()
                            if previous and previous['conversion_key']==conversion and previous['source_hash']==fingerprint:
                                verified=batch.completed_manifest(queue,previous)
                                if verified:
                                    recovered=(Path(previous['run_path']),verified)
                        if prior:
                            run,manifest=prior;reused=True
                        elif recovered:
                            run,manifest=recovered;reused=False;attempt_id=job['last_attempt']
                        else:
                            root=batch.item_root(queue,job["id"]);root.mkdir(parents=True,exist_ok=True)
                            with db:
                                cur=db.execute("""INSERT INTO attempts(job_id,conversion_key,source_hash,profile_json,state,reasons_json,started_at)
                                  VALUES(?,?,?,?,'running','[]',?)""",(job["id"],conversion,fingerprint,json.dumps(profile,sort_keys=True),batch.now()))
                                attempt_id=cur.lastrowid
                                db.execute("UPDATE jobs SET state='running',quality=NULL,error=NULL,last_attempt=? WHERE id=?",(attempt_id,job["id"]))
                                failures.start_attempt(queue,job['id'],attempt_id,fingerprint,profile,request['request_id'] if request else None)
                                if request:db.execute("UPDATE retry_targets SET state='running',attempt_id=? WHERE request_id=? AND job_id=?",(attempt_id,request['request_id'],job['id']))
                            def started(run,record):
                                if record["conversion_key"]!=conversion:raise RuntimeError("CONVERSION_PROFILE_CHANGED")
                                failures.run_started(queue,attempt_id,run,record)
                                with db:db.execute("UPDATE attempts SET run_path=? WHERE id=?",(str(run),attempt_id))
                            run,manifest=batch.convert_source(source,root,timeout,source_root=source_root,
                                cancelled=lambda:cancelled() or batch._skip_requested(db,attempt_id),
                                on_started=started,lock_fd=lock_fd,expected_source_hash=fingerprint,**binding.get('conversion_options',{}))
                            if not core.is_complete(run):raise ValueError("COMPLETION_VERIFICATION_FAILED")
                            reused=False
                        if source_digest(source,lambda:cancelled() or bool(attempt_id and batch._skip_requested(db,attempt_id)))!=fingerprint:raise ValueError("SOURCE_CHANGED_AFTER_RUN")
                        source_owner=None
                        if any((run/'results'/n).is_file() for n in ('source-image-evidence.json','pdf-embedded-image-evidence.json')):
                            owned_run,_=verified_run(manager,str(run),binding['library_id'],item['document_id'],item['relative_path'],fingerprint,conversion)
                            owner_binding=load_binding(owned_run.parents[2])
                            source_owner={'queue_id':owner_binding['queue_id'],'job_id':owned_run.parent.name}
                        from .library_export import queue_note_names
                        from . import library_export
                        receipt=(library_export.export_in_parts if library_export.parts_allowed(queue) else export_document)(run,output,library_id=binding["library_id"],
                            document_id=item["document_id"],relative_path=item["relative_path"],
                            generation=binding["generation"],source_sha256=fingerprint,source_owner=source_owner,
                            naming=binding.get('naming','legacy'),naming_date=binding.get('naming_date'),
                            collision_suffix=binding.get('naming_collisions',{}).get(item['document_id'],''),
                            output_layout=binding.get('output_layout','notes'),note_names=queue_note_names(queue,db,binding))
                        receipt={k:v for k,v in receipt.items() if k!='recovered'}
                        if reused:
                            marker=json.loads(doc['export_json'] or '{}').get('_publication_recovery')
                            if marker:
                                from .library_publication_recovery import verify_receipt
                                receipt['_publication_recovery']=marker
                                verify_receipt(manager,receipt)
                        receipt.update(status='exported',generation=binding['generation'])
                        pin={'receipt':library_receipt.pack(receipt),'run_path':str(run),'profile_key':conversion,
                             'queue_id':binding['queue_id'],'document_id':item['document_id']}
                        pin_folder=core.safe_path(queue/'export-pins',queue);pin_folder.mkdir(exist_ok=True,mode=0o700)
                        pin_path=core.safe_path(pin_folder/(job['id']+'.json'),queue)
                        if pin_path.exists():
                            if json.loads(pin_path.read_text())!=pin:raise ValueError('LIBRARY_EXPORT_PIN_CHANGED')
                        else:core.write_new(pin_path,pin)
                        receipt={**receipt,'_library_pin_sha256':core.digest(pin_path)}
                        quality=manifest["quality"]["status"]
                        with db:
                            db.execute('BEGIN IMMEDIATE')
                            if cancelled():raise Cancelled('LIBRARY_FILE_CANCELLED')
                            from .library_limits import verify_monitor_health
                            verify_monitor_health()
                            if attempt_id:
                                db.execute("UPDATE attempts SET state='completed',ended_at=? WHERE id=?",(batch.now(),attempt_id))
                            db.execute("UPDATE jobs SET state=?,quality=?,error=NULL WHERE id=?",("reused" if reused else "completed",quality,job["id"]))
                            failures.finish_target(db,request,job["id"],attempt_id,"completed")
                            db.execute("UPDATE library_items SET export_json=?,run_path=?,source_hash=?,profile_key=?,manifest_sha256=? WHERE job_id=?",(library_receipt.dumps(receipt),str(run),fingerprint,conversion,core.digest(run/'results/manifest.json'),job['id']))
                        with database(manager.db_path(binding["library_id"])) as catalog:
                            catalog.execute("""UPDATE documents SET source_hash=?,profile_key=?,run_path=?,queue_id=?,job_id=?,export_json=? WHERE id=?""",
                                (fingerprint,conversion,str(run),binding["queue_id"],job["id"],library_receipt.dumps(receipt),item["document_id"]))
                        print(json.dumps({"item":job["id"],"state":"reused" if reused else "completed","quality":quality}),flush=True)
                except (Exception,KeyboardInterrupt) as exc:
                    integrity=('LIBRARY_RESULT_CHANGED','LIBRARY_RUN_OWNER_MISMATCH','LIBRARY_RUN_PROFILE_MISMATCH','LIBRARY_ROOT_CHANGED','LIBRARY_OWNER_CHANGED','SOURCE_CHANGED_DURING_HASH','SOURCE_CHANGED_AFTER_RUN','LIBRARY_OUTPUT_CHANGED','LIBRARY_STAGING_SHA_MISMATCH','LIBRARY_PUBLISHED_SHA_MISMATCH','COMPLETION_VERIFICATION_FAILED','CONVERSION_PROFILE_CHANGED','LIBRARY_RECOVERY_RECEIPT_INVALID','LIBRARY_RECOVERY_RECEIPT_CHANGED','LIBRARY_SOURCE_SHA_MISMATCH','LIBRARY_EXPORT_OWNER_MISMATCH','LIBRARY_EXPORT_PIN_CHANGED','INPUT_CHANGED','SOURCE_CHANGED_BEFORE_RUN')
                    library_integrity=str(exc).startswith('LIBRARY_') and str(exc) not in ('LIBRARY_OUTPUT_PACKAGE_LIMIT','LIBRARY_OUTPUT_METADATA_LIMIT','LIBRARY_VERSION_LIMIT','LIBRARY_SOURCE_SIZE_LIMIT','LIBRARY_FILE_TIMEOUT','LIBRARY_FILE_CANCELLED',
                        'LIBRARY_OUTPUT_PAGE_LIMIT','LIBRARY_OUTPUT_PART_LIMIT','LIBRARY_OUTPUT_PART_UNSUPPORTED')
                    bundle_integrity=str(exc).startswith('BUNDLE_RESULT_') or str(exc) in ('BUNDLE_REQUIRED_FILE_MISSING','BUNDLE_REFERENCED_ASSET_MISSING','BUNDLE_COMPARISON_PATH_COLLISION')
                    if str(exc).startswith(('LIBRARY_FAILURE_','LIBRARY_RETRY_')):
                        with db:db.execute("UPDATE jobs SET state='failure_blocked',quality=NULL,error=? WHERE id=?",(batch.safe_error(exc),job['id']))
                        raise
                    if isinstance(exc,sqlite3.Error) or isinstance(exc,OSError) and exc.errno in (errno.ENOSPC,errno.EDQUOT) or str(exc).startswith("PROCESS_") or str(exc) in integrity or library_integrity or bundle_integrity:raise
                    skip=bool(attempt_id and batch._skip_requested(db,attempt_id) and not cancelled())
                    state="skipped" if skip else "cancelled" if isinstance(exc,(Cancelled,KeyboardInterrupt)) else "failed" if attempt_id else "failure_blocked"
                    error=batch.safe_error(exc)
                    ended=batch.now();proof=None
                    if state=='failed' and attempt_id:
                        attempt=db.execute('SELECT * FROM attempts WHERE id=?',(attempt_id,)).fetchone()
                        proof=failures.write_proof(queue,attempt,error,ended)
                    with db:
                        db.execute("UPDATE jobs SET state=?,quality=NULL,error=? WHERE id=?",(state,error,job["id"]))
                        if attempt_id:db.execute("UPDATE attempts SET state=?,error=?,ended_at=? WHERE id=?",(state,error,ended,attempt_id))
                        failures.finish_target(db,request,job["id"],attempt_id,state)
                    if proof:
                        ref=failures.index_proof(manager,binding["library_id"],queue,proof)
                        with db:db.execute("INSERT OR REPLACE INTO prior_failures VALUES(?,?)",(job["id"],json.dumps(ref)))
                    print(json.dumps({"item":job["id"],"state":state,"error":error}),flush=True)
                    if state=="cancelled":break
                if binding["mode"]=="balanced":time.sleep(0.05)
            with db:
                failures.finish_request(db,request)
                db.execute("UPDATE control SET state=? WHERE id=1",("cancelled" if cancelled() else "finished",))
        except BaseException:
            with db:db.execute("UPDATE control SET state='stopped' WHERE id=1")
            raise
    return manager.status(queue)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=["run"])
    parser.add_argument("queue",type=Path)
    parser.add_argument("--timeout",type=float,default=300)
    parser.add_argument("--retry-failed",action="store_true")
    parser.add_argument("--retry-request")
    parser.add_argument("--start-token")
    args=parser.parse_args()
    if not 0<args.timeout<=3600:raise ValueError("INVALID_TIMEOUT")
    stop=[False]
    signal.signal(signal.SIGTERM,lambda *_:stop.__setitem__(0,True))
    signal.signal(signal.SIGINT,lambda *_:stop.__setitem__(0,True))
    run_queue(args.queue,args.timeout,args.retry_failed,lambda:stop[0],args.retry_request,start_token=args.start_token)

if __name__=="__main__":
    main()
