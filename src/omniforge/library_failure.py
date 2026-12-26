"""Append-only library failure evidence and queue-scoped retry authorizations.

Hashes detect inconsistencies between independent records; they are not signatures
and do not protect against an attacker able to replace every local record.
"""
import json
from functools import wraps
from pathlib import Path
import sqlite3
import uuid
from . import batch, convert as core

POLICY = 'omniforge.library-failure.v1'

def schema(db):
    db.executescript('''
    CREATE TABLE failures(document_id TEXT NOT NULL,source_hash TEXT NOT NULL,profile_key TEXT NOT NULL,
      queue_path TEXT NOT NULL,attempt_id INTEGER NOT NULL,proof_sha256 TEXT NOT NULL,
      PRIMARY KEY(document_id,source_hash,profile_key,queue_path,attempt_id));
    ''')

def queue_schema(db):
    db.executescript('''
    CREATE TABLE prior_failures(job_id TEXT PRIMARY KEY,reference_json TEXT NOT NULL);
    CREATE TABLE retry_control(id INTEGER PRIMARY KEY CHECK(id=1),request_id TEXT,state TEXT);
    INSERT INTO retry_control VALUES(1,NULL,'none');
    CREATE TABLE retry_targets(request_id TEXT NOT NULL,job_id TEXT NOT NULL,state TEXT NOT NULL,
      attempt_id INTEGER,PRIMARY KEY(request_id,job_id));
    ''')

def _guard(code):
    def decorate(fn):
        @wraps(fn)
        def checked(*args,**kwargs):
            try:return fn(*args,**kwargs)
            except (KeyError,TypeError,IndexError,UnicodeError):raise ValueError(code) from None
            except ValueError as exc:
                if str(exc).startswith(("LIBRARY_FAILURE_","LIBRARY_RETRY_")):raise
                raise ValueError(code) from None
        return checked
    return decorate

def _read(path):
    try:return json.loads(Path(path).read_text())
    except (OSError,ValueError):raise ValueError("LIBRARY_FAILURE_RECORD_INVALID") from None

def _lib():
    from . import library
    return library

@_guard('LIBRARY_FAILURE_RECORD_INVALID')
def frozen_item(queue,job_id):
    lib=_lib();queue=Path(queue);binding=lib.load_binding(queue)
    if binding.get('failure_policy')!=POLICY:raise ValueError('LIBRARY_FAILURE_HISTORY_UNVERIFIED')
    created=_read((queue/'queue-created.json'))
    path=core.safe_path(queue/'queue-items.json',queue)
    if not path.is_file() or core.digest(path)!=created.get('items_sha256'):
        raise ValueError('LIBRARY_FAILURE_ITEMS_CHANGED')
    values=_read(path)
    found=[r for r in values if r['job_id']==job_id]
    if len(found)!=1:raise ValueError('LIBRARY_FAILURE_OWNER_AMBIGUOUS')
    with lib.database(queue/'queue.sqlite') as db:
        item=db.execute('SELECT * FROM library_items WHERE job_id=?',(job_id,)).fetchone()
        job=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
    expected=found[0]
    if not item or not job or any(item[k]!=expected[k] for k in ('document_id','relative_path','snapshot_json','ownership_reason')) or job['source_path']!=expected['source_path']:
        raise ValueError('LIBRARY_FAILURE_OWNER_CHANGED')
    return binding,expected

def start_attempt(queue,job_id,attempt_id,source_hash,profile,retry_request_id=None):
    binding,item=frozen_item(queue,job_id)
    value=dict(schema=POLICY,queue_id=binding['queue_id'],library_id=binding['library_id'],
      document_id=item['document_id'],relative_path=item['relative_path'],job_id=job_id,
      attempt_id=attempt_id,source_hash=source_hash,profile=profile,
      profile_key=core.conversion_key(source_hash,profile),
      binding_sha256=core.digest(Path(queue)/'library.json'),items_sha256=core.digest(Path(queue)/'queue-items.json'))
    if retry_request_id:value['retry_request_id']=retry_request_id
    folder=core.safe_path(Path(queue)/'attempt-pins',Path(queue));folder.mkdir(exist_ok=True,mode=0o700)
    core.write_new(folder/(str(attempt_id)+'.json'),value)
    return value

def run_started(queue,attempt_id,run,record):
    queue=Path(queue);pin_path=queue/'attempt-pins'/(str(attempt_id)+'.json')
    pin=_read(pin_path)
    if record.get('conversion_key')!=pin['profile_key'] or record.get('source_id')!='sha256:'+pin['source_hash']:
        raise ValueError('LIBRARY_FAILURE_RUN_PROFILE_CHANGED')
    core.write_new(Path(run)/'library-owner.json',dict(**pin,attempt_pin_sha256=core.digest(pin_path)))

def _paths(queue,attempt_id):
    queue=Path(queue);folder=core.safe_path(queue/'failure-pins',queue)
    return folder/(str(attempt_id)+'.json'),folder/(str(attempt_id)+'.seal.json')

@_guard('LIBRARY_FAILURE_RECORD_INVALID')
def write_proof(queue,attempt,error,ended_at):
    """Write proof before committing terminal state, then seal it independently."""
    queue=Path(queue);lib=_lib();binding,item=frozen_item(queue,attempt['job_id'])
    start_path=core.safe_path(queue/'attempt-pins'/(str(attempt['id'])+'.json'),queue)
    if not start_path.is_file():raise ValueError('LIBRARY_FAILURE_START_PIN_MISSING')
    start=_read(start_path)
    if any(start[k]!=attempt[v] for k,v in (('attempt_id','id'),('job_id','job_id'),('source_hash','source_hash'),('profile_key','conversion_key'))):
        raise ValueError('LIBRARY_FAILURE_START_PIN_CHANGED')
    if start['profile']!=json.loads(attempt['profile_json']):raise ValueError('LIBRARY_FAILURE_PROFILE_CHANGED')
    assets=[];run_path=attempt['run_path'];run_owner_sha=None
    if run_path:
        run=core.safe_path(Path(run_path),queue/'items'/attempt['job_id'])
        owner=core.safe_path(run/'library-owner.json',run)
        if not owner.is_file() or _read(owner)!={**start,'attempt_pin_sha256':core.digest(start_path)}:
            raise ValueError('LIBRARY_FAILURE_RUN_OWNER_CHANGED')
        run_owner_sha=core.digest(owner)
        for source in sorted((run/'input').glob('source.*')):
            source=core.safe_path(source,run)
            if core.digest(source)!=start['source_hash']:raise ValueError('LIBRARY_FAILURE_SOURCE_COPY_CHANGED')
            assets.append({'path':source.relative_to(queue).as_posix(),'sha256':core.digest(source)})
        manifest=run/'results/manifest.json'
        if manifest.exists():assets.append({'path':manifest.relative_to(queue).as_posix(),'sha256':core.digest(manifest)})
    value={**start,'state':'failed','error':error,'ended_at':ended_at,
      'start_pin_sha256':core.digest(start_path),'run_path':run_path,'run_owner_sha256':run_owner_sha,
      'preserved_files':assets,'result_manifest_present':any(a['path'].endswith('/results/manifest.json') for a in assets)}
    path,seal=_paths(queue,attempt['id']);path.parent.mkdir(exist_ok=True,mode=0o700)
    if path.exists():
        if _read(path)!=value:raise ValueError('LIBRARY_FAILURE_PROOF_CHANGED')
    else:core.write_new(path,value)
    anchor={'schema':POLICY,'attempt_id':attempt['id'],'proof_sha256':core.digest(path),
            'start_pin_sha256':core.digest(start_path),'binding_sha256':core.digest(queue/'library.json')}
    if seal.exists():
        if _read(seal)!=anchor:raise ValueError('LIBRARY_FAILURE_SEAL_CHANGED')
    else:core.write_new(seal,anchor)
    return value

@_guard('LIBRARY_FAILURE_RECORD_INVALID')
def verified_proof(queue,attempt_id,*,recover=False):
    queue=Path(queue);lib=_lib();path,seal=_paths(queue,attempt_id)
    if not path.is_file() or not seal.is_file():raise ValueError('LIBRARY_FAILURE_PROOF_MISSING')
    value=_read(path);anchor=_read(seal)
    binding,item=frozen_item(queue,value.get('job_id'))
    start_path=core.safe_path(queue/'attempt-pins'/(str(attempt_id)+'.json'),queue)
    if not start_path.is_file():raise ValueError('LIBRARY_FAILURE_START_PIN_MISSING')
    start=_read(start_path)
    if anchor!={'schema':POLICY,'attempt_id':attempt_id,'proof_sha256':core.digest(path),
       'start_pin_sha256':core.digest(start_path),'binding_sha256':core.digest(queue/'library.json')}:
        raise ValueError('LIBRARY_FAILURE_PROOF_CHANGED')
    if value.get('start_pin_sha256')!=core.digest(start_path) or any(value.get(k)!=v for k,v in start.items()):raise ValueError('LIBRARY_FAILURE_START_PIN_CHANGED')
    if any(start.get(k)!=v for k,v in {'library_id':binding['library_id'],'queue_id':binding['queue_id'],
       'document_id':item['document_id'],'relative_path':item['relative_path'],'binding_sha256':core.digest(queue/'library.json'),
       'items_sha256':core.digest(queue/'queue-items.json'),'attempt_id':attempt_id}.items()):
        raise ValueError('LIBRARY_FAILURE_OWNER_CHANGED')
    if value.get('state')!='failed' or not value.get('error') or not value.get('ended_at') or core.conversion_key(start['source_hash'],start['profile'])!=start['profile_key']:
        raise ValueError('LIBRARY_FAILURE_PROOF_INVALID')
    with lib.database(queue/'queue.sqlite') as db:
        attempt=db.execute('SELECT * FROM attempts WHERE id=?',(attempt_id,)).fetchone()
        if not attempt or any(attempt[k]!=value[v] for k,v in (('job_id','job_id'),('conversion_key','profile_key'),('source_hash','source_hash'),('run_path','run_path'))) or json.loads(attempt['profile_json'])!=start['profile']:
            raise ValueError('LIBRARY_FAILURE_ATTEMPT_CHANGED')
        if recover and attempt['state']=='running':
            db.execute("UPDATE attempts SET state='failed',error=?,ended_at=? WHERE id=?",(value['error'],value['ended_at'],attempt_id))
            db.execute("UPDATE jobs SET state='failed',error=?,quality=NULL WHERE id=? AND last_attempt=?",(value['error'],value['job_id'],attempt_id))
        elif (attempt['state'],attempt['error'],attempt['ended_at'])!=('failed',value['error'],value['ended_at']):raise ValueError('LIBRARY_FAILURE_TERMINAL_CHANGED')
    if value['run_path']:
        run=core.safe_path(Path(value['run_path']),queue/'items'/value['job_id'])
        owner=core.safe_path(run/'library-owner.json',run)
        if not owner.is_file() or core.digest(owner)!=value['run_owner_sha256'] or _read(owner)!={**start,'attempt_pin_sha256':core.digest(start_path)}:
            raise ValueError('LIBRARY_FAILURE_RUN_OWNER_CHANGED')
    for asset in value['preserved_files']:
        file=core.safe_path(queue/asset['path'],queue)
        if not file.is_file() or core.digest(file)!=asset['sha256']:raise ValueError('LIBRARY_FAILURE_ASSET_CHANGED')
    return value

def reference(queue,proof):
    path,_=_paths(queue,proof['attempt_id'])
    return {'queue_path':str(queue),'queue_id':proof['queue_id'],'attempt_id':proof['attempt_id'],
       'proof_sha256':core.digest(path),'document_id':proof['document_id'],'source_hash':proof['source_hash'],
       'profile_key':proof['profile_key'],'error':proof['error'],'ended_at':proof['ended_at']}

@_guard('LIBRARY_FAILURE_RECORD_INVALID')
def verify_reference(manager,library_id,ref):
    queue=core.safe_path(Path(ref['queue_path']),manager.state/'queues')
    proof=verified_proof(queue,ref['attempt_id'])
    expected=reference(queue,proof)
    if any(ref.get(k)!=v for k,v in expected.items()) or proof['library_id']!=library_id:
        raise ValueError('LIBRARY_FAILURE_INDEX_CHANGED')
    return proof

def index_proof(manager,library_id,queue,proof):
    lib=_lib();ref=reference(queue,proof)
    with lib.database(manager.db_path(library_id)) as catalog:
        old=catalog.execute('SELECT proof_sha256 FROM failures WHERE document_id=? AND source_hash=? AND profile_key=? AND queue_path=? AND attempt_id=?',
           (proof['document_id'],proof['source_hash'],proof['profile_key'],str(queue),proof['attempt_id'])).fetchone()
        if old and old[0]!=ref['proof_sha256']:raise ValueError('LIBRARY_FAILURE_INDEX_CHANGED')
        catalog.execute('INSERT OR IGNORE INTO failures VALUES(?,?,?,?,?,?)',
          (proof['document_id'],proof['source_hash'],proof['profile_key'],str(queue),proof['attempt_id'],ref['proof_sha256']))
    return ref

@_guard('LIBRARY_FAILURE_RECORD_INVALID')
def recover_index(manager,library_id):
    """Only immutable original queue proofs may repair an absent catalog commit."""
    lib=_lib()
    with lib.database(manager.db_path(library_id)) as catalog:
        if not catalog.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='failures'").fetchone():raise ValueError('LIBRARY_FAILURE_HISTORY_UNVERIFIED')
        indexed=[dict(r) for r in catalog.execute('SELECT * FROM failures')]
    for row in indexed:
        proof=verified_proof(core.safe_path(Path(row['queue_path']),manager.state/'queues'),row['attempt_id'],recover=True)
        ref=reference(Path(row['queue_path']),proof)
        if proof['library_id']!=library_id or any(row[k]!=ref[k] for k in row):raise ValueError('LIBRARY_FAILURE_INDEX_CHANGED')
    for queue in sorted((manager.state/'queues').iterdir()):
        if not queue.is_dir() or queue.is_symlink() or not (queue/'library.json').is_file():continue
        raw=_read((queue/'library.json'))
        if raw.get('library_id')!=library_id:continue
        binding=lib.load_binding(queue)
        if binding.get('failure_policy')!=POLICY:raise ValueError('LIBRARY_FAILURE_HISTORY_UNVERIFIED')
        with lib.database(queue/'queue.sqlite') as db:
            failed=db.execute("SELECT id FROM attempts WHERE state='failed'").fetchall()
            no_attempt=db.execute("SELECT id FROM jobs WHERE state='failed' AND last_attempt IS NULL").fetchall()
        if no_attempt:raise ValueError('LIBRARY_FAILURE_HISTORY_UNVERIFIED')
        ids={r[0] for r in failed}
        folder=queue/'failure-pins'
        if folder.exists():
            ids.update(int(p.stem) for p in folder.glob('*.json') if p.stem.isdigit())
        for attempt_id in sorted(ids):
            proof=verified_proof(queue,attempt_id,recover=True)
            index_proof(manager,library_id,queue,proof)

@_guard('LIBRARY_FAILURE_RECORD_INVALID')
def lookup(manager,library_id,document_id,source_hash,profile_key):
    return _lookup_verified(manager,library_id,document_id,source_hash,profile_key)

@_guard('LIBRARY_FAILURE_RECORD_INVALID')
def source_failure(manager,library_id,document_id,source_hash):
    """Verified history across profiles, for holding work, never authorizing it.

    A converter update does not revoke the user's explicit-retry requirement.
    Only prepare_retry may bind this old proof to a new current-profile request.
    """
    return _lookup_verified(manager,library_id,document_id,source_hash,None)

def _lookup_verified(manager,library_id,document_id,source_hash,profile_key):
    lib=_lib()
    with lib.database(manager.db_path(library_id)) as db:
        if profile_key is None:
            rows=[dict(r) for r in db.execute('SELECT * FROM failures WHERE document_id=? AND source_hash=?',(document_id,source_hash))]
        else:
            rows=[dict(r) for r in db.execute('SELECT * FROM failures WHERE document_id=? AND source_hash=? AND profile_key=?',(document_id,source_hash,profile_key))]
    proofs=[]
    for row in rows:
        proof=verified_proof(Path(row['queue_path']),row['attempt_id'])
        ref=reference(Path(row['queue_path']),proof)
        if proof['library_id']!=library_id or any(row[k]!=ref[k] for k in row):raise ValueError('LIBRARY_FAILURE_INDEX_CHANGED')
        proofs.append((proof['ended_at'],ref))
    return max(proofs,key=lambda p:(p[0],p[1]['queue_path'],p[1]['attempt_id']))[1] if proofs else None

def deferred(db,job_id,ref):
    db.execute('INSERT OR REPLACE INTO prior_failures VALUES(?,?)',(job_id,json.dumps(ref,sort_keys=True)))
    db.execute("UPDATE jobs SET state='deferred_failed',quality=NULL,error=? WHERE id=?",(ref['error'],job_id))

def _item_options(queue,job_id,options):
    from .conversion_options import for_item
    return for_item(queue,job_id,options)

def prepare_retry(queue,only=None):
    """`only`: retry just these job ids among the failed ones (a narrower request, never a wider one)."""
    lib=_lib();queue=Path(queue);binding=lib.load_binding(queue);manager=lib.Libraries(binding['state_root'])
    with batch.worker_lock(queue):
        recover_index(manager,binding['library_id'])
        with lib.database(queue/'queue.sqlite') as db:
            pending=db.execute('SELECT * FROM retry_control WHERE id=1').fetchone()
            if pending and pending['state']=='pending':
                request=load_retry(queue,pending['request_id'])
                _validate_targets(queue,request)
                return pending['request_id']
            rows=db.execute("SELECT j.*,i.document_id,i.relative_path,i.snapshot_json FROM jobs j JOIN library_items i ON i.job_id=j.id WHERE j.state IN ('failed','deferred_failed') ORDER BY j.id").fetchall()
            targets=[]
            for row in rows:
                if only is not None and row['id'] not in only:continue
                frozen_item(queue,row['id'])
                source=core.safe_path(Path(binding['config']['input_root'])/row['relative_path'],Path(binding['config']['input_root']))
                if lib.snapshot(source)!=json.loads(row['snapshot_json']):raise ValueError('LIBRARY_RETRY_SOURCE_CHANGED')
                sha=lib.source_digest(source,lambda:False);profile=batch.source_profile(source,**({'source_root':Path(binding['config']['input_root'])} if source.suffix.lower() in {'.md','.markdown'} else {}),**_item_options(queue,row['id'],binding.get('conversion_options',{})));conversion=core.conversion_key(sha,profile)
                # This function is the explicit user retry boundary. Preserve
                # the verified historical proof and pin the current profile in
                # a new immutable request; never mutate the old proof/profile.
                ref=lookup(manager,binding['library_id'],row['document_id'],sha,conversion) or source_failure(manager,binding['library_id'],row['document_id'],sha)
                if not ref:raise ValueError('LIBRARY_RETRY_VERSION_CHANGED')
                with lib.database(manager.db_path(binding['library_id'])) as catalog:
                    doc=catalog.execute('SELECT * FROM documents WHERE id=?',(row['document_id'],)).fetchone()
                if doc and doc['source_hash']==sha and doc['profile_key']==conversion and lib._valid_prior(manager,doc,binding['library_id']):continue
                targets.append({'job_id':row['id'],'document_id':row['document_id'],'relative_path':row['relative_path'],
                    'source_hash':sha,'profile':profile,'profile_key':conversion,'prior_failure':ref})
            if not targets:raise ValueError('LIBRARY_RETRY_NO_TARGETS')
            request_id=uuid.uuid4().hex
            request={'schema':POLICY,'request_id':request_id,'queue_id':binding['queue_id'],'library_id':binding['library_id'],
              'binding_sha256':core.digest(queue/'library.json'),'items_sha256':core.digest(queue/'queue-items.json'),
              'created_at':batch.now(),'targets':targets}
            folder=queue/'retry-requests';folder.mkdir(exist_ok=True,mode=0o700)
            path=folder/(request_id+'.json');core.write_new(path,request)
            core.write_new(folder/(request_id+'.seal.json'),{'request_sha256':core.digest(path),'binding_sha256':request['binding_sha256']})
            db.executemany("INSERT INTO retry_targets VALUES(?,?,'pending',NULL)",[(request_id,t['job_id']) for t in targets])
            db.execute("UPDATE retry_control SET request_id=?,state='pending' WHERE id=1",(request_id,))
            return request_id

@_guard('LIBRARY_RETRY_REQUEST_INVALID')
def load_retry(queue,request_id):
    lib=_lib();request_id=lib.key(request_id);queue=Path(queue);binding=lib.load_binding(queue)
    path=core.safe_path(queue/'retry-requests'/(request_id+'.json'),queue)
    seal=core.safe_path(queue/'retry-requests'/(request_id+'.seal.json'),queue)
    if not path.is_file() or not seal.is_file():raise ValueError('LIBRARY_RETRY_REQUEST_MISSING')
    request=_read(path);anchor=_read(seal)
    if anchor!={'request_sha256':core.digest(path),'binding_sha256':core.digest(queue/'library.json')} or request.get('binding_sha256')!=core.digest(queue/'library.json') or request.get('items_sha256')!=core.digest(queue/'queue-items.json') or request.get('request_id')!=request_id or request.get('queue_id')!=binding['queue_id'] or request.get('library_id')!=binding['library_id']:
        raise ValueError('LIBRARY_RETRY_REQUEST_CHANGED')
    jobs=[t['job_id'] for t in request['targets']]
    if not jobs or len(set(jobs))!=len(jobs):raise ValueError('LIBRARY_RETRY_TARGETS_AMBIGUOUS')
    with lib.database(queue/'queue.sqlite') as db:
        rows=db.execute('SELECT * FROM retry_targets WHERE request_id=?',(request_id,)).fetchall()
    if sorted(r['job_id'] for r in rows)!=sorted(jobs):raise ValueError('LIBRARY_RETRY_TARGETS_CHANGED')
    for row in rows:
        if row['state'] not in ('pending','running','completed','failed','skipped'):raise ValueError('LIBRARY_RETRY_PROGRESS_CHANGED')
        if row['state']=='pending' and row['attempt_id'] is None:continue
        if row['attempt_id'] is None:
            from .library_publication_recovery import verify_progress
            if verify_progress(queue,request_id,row['job_id'],row['state']):continue
            raise ValueError('LIBRARY_RETRY_PROGRESS_CHANGED')
        pin=_read(core.safe_path(queue/'attempt-pins'/(str(row['attempt_id'])+'.json'),queue))
        target=next(t for t in request['targets'] if t['job_id']==row['job_id'])
        if pin.get('retry_request_id')!=request_id or any(pin.get(k)!=target[k] for k in ('job_id','document_id','source_hash','profile_key','profile')):
            raise ValueError('LIBRARY_RETRY_PROGRESS_CHANGED')
        with lib.database(queue/'queue.sqlite') as db:
            attempt=db.execute('SELECT * FROM attempts WHERE id=? AND job_id=?',(row['attempt_id'],row['job_id'])).fetchone()
        if not attempt or (row['state']!='running' and row['state']!=attempt['state']):raise ValueError('LIBRARY_RETRY_PROGRESS_CHANGED')
    return request

@_guard('LIBRARY_RETRY_REQUEST_INVALID')
def _validate_targets(queue,request):
    lib=_lib();binding=lib.load_binding(queue);manager=lib.Libraries(binding['state_root'])
    for target in request['targets']:
        with lib.database(Path(queue)/'queue.sqlite') as db:
            progress=db.execute('SELECT state FROM retry_targets WHERE request_id=? AND job_id=?',(request['request_id'],target['job_id'])).fetchone()[0]
        _,item=frozen_item(queue,target['job_id'])
        if item['document_id']!=target['document_id'] or item['relative_path']!=target['relative_path']:raise ValueError('LIBRARY_RETRY_OWNER_CHANGED')
        if progress not in ('pending','running'):continue
        source=core.safe_path(Path(binding['config']['input_root'])/target['relative_path'],Path(binding['config']['input_root']))
        if lib.snapshot(source)!=json.loads(item['snapshot_json']) or lib.source_digest(source,lambda:False)!=target['source_hash'] or batch.source_profile(source,**({'source_root':Path(binding['config']['input_root'])} if source.suffix.lower() in {'.md','.markdown'} else {}),**_item_options(queue,target['job_id'],binding.get('conversion_options',{})))!=target['profile']:
            raise ValueError('LIBRARY_RETRY_SOURCE_PROFILE_CHANGED')
        verify_reference(manager,binding['library_id'],target['prior_failure'])

def active_retry(queue,db,request_id=None):
    row=db.execute('SELECT * FROM retry_control WHERE id=1').fetchone()
    if request_id and (not row or row['request_id']!=request_id):raise ValueError('LIBRARY_RETRY_REQUEST_NOT_ACTIVE')
    if not row or row['state']!='pending':
        if request_id:raise ValueError('LIBRARY_RETRY_REQUEST_COMPLETE')
        return None
    request=load_retry(queue,row['request_id']);_validate_targets(queue,request)
    return request

def finish_target(db,request,job_id,attempt_id,state):
    if request and state not in ('cancelled','interrupted'):
        db.execute('UPDATE retry_targets SET state=?,attempt_id=? WHERE request_id=? AND job_id=?',(state,attempt_id,request['request_id'],job_id))

def finish_request(db,request):
    if request and not db.execute("SELECT 1 FROM retry_targets WHERE request_id=? AND state IN ('pending','running')",(request['request_id'],)).fetchone():
        db.execute("UPDATE retry_control SET state='completed' WHERE id=1 AND request_id=?",(request['request_id'],))
