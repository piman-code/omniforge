"""Durable, local-only note publication jobs; file checkpoints stay private."""
import json
import os
from pathlib import Path
import sqlite3
import threading
from contextlib import contextmanager
from . import note_operations as notes, note_lock

_local=threading.local()

def current():return getattr(_local,'job',None)

@contextmanager
def database(app):
    db=sqlite3.connect(notes.state_root(app)/'jobs.sqlite3',timeout=30)
    db.row_factory=sqlite3.Row
    db.execute('CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, body TEXT, meta TEXT, state TEXT, phase TEXT, processed INTEGER, total INTEGER, cancel INTEGER, result TEXT, error TEXT)')
    db.execute('CREATE TABLE IF NOT EXISTS checkpoints(job TEXT,name TEXT,pin TEXT,PRIMARY KEY(job,name))')
    db.execute('CREATE TABLE IF NOT EXISTS directories(job TEXT,name TEXT,identity TEXT,PRIMARY KEY(job,name))')
    # "닫음": the user closed a stopped job on screen. A display mark only; the job row and its files stay as they are.
    db.execute('CREATE TABLE IF NOT EXISTS dismissed(job TEXT PRIMARY KEY,at TEXT)')
    try:
        with db:yield db
    finally:db.close()

def runtime(app):
    with app.lock:
        if not hasattr(app,'note_job_threads'):app.note_job_threads={}
        if not hasattr(app,'note_operations_lock'):app.note_operations_lock=threading.Lock()
    return app.note_job_threads

def update(app,key,**values):
    with database(app) as db:db.execute('UPDATE jobs SET '+','.join(k+'=?' for k in values)+' WHERE id=?',(*values.values(),key))

def checkpoint(phase=None,total=None):
    ctx=current()
    if not ctx:return
    app,key=ctx
    with app.lock,database(app) as db:
        row=db.execute('SELECT * FROM jobs WHERE id=?',(key,)).fetchone()
        if row['phase']!='committing' and (row['cancel'] or getattr(app,'closing',False)):notes.fail('CANCELLED')
        if phase:db.execute('UPDATE jobs SET phase=? WHERE id=?',(phase,key))
        if total is not None:db.execute('UPDATE jobs SET total=? WHERE id=?',(total,key))

def begin_commit():checkpoint('committing')

def batch_progress(index,count,completed):
    """Which batch of a split original apply runs now; display only."""
    ctx=current()
    if not ctx:return
    app,key=ctx
    with app.lock,database(app) as db:
        row=db.execute('SELECT meta FROM jobs WHERE id=?',(key,)).fetchone()
        meta=json.loads(row['meta']);meta['batches']={'index':index,'count':count,'completed':completed}
        db.execute('UPDATE jobs SET meta=? WHERE id=?',(json.dumps(meta),key))

def checked_file(path,expected=None):
    """Validate a completed staged file. Missing receipts may be crash orphans."""
    from . import note_path_transaction as tx
    checkpoint()
    ctx=current()
    if not ctx:return False
    app,key=ctx;path=Path(path)
    with database(app) as db:row=db.execute('SELECT pin FROM checkpoints WHERE job=? AND name=?',(key,str(path))).fetchone()
    if row:
        if tx.file_bytes(path.parent,path.name)[1]!=json.loads(row['pin']):notes.fail('OUTPUT_CHANGED')
        return True
    if path.exists():
        raw,pin=tx.file_bytes(path.parent,path.name)
        if expected is None or pin['sha256']!=expected['sha256'] or ('metadata' in expected and pin['metadata']!=expected['metadata']):notes.fail('OUTPUT_CHANGED')
        completed_file(path);return True
    return False

def completed_file(path):
    ctx=current()
    if not ctx:return
    from . import note_path_transaction as tx
    app,key=ctx;path=Path(path);pin=tx.file_bytes(path.parent,path.name)[1]
    with database(app) as db:
        db.execute('INSERT OR IGNORE INTO checkpoints VALUES(?,?,?)',(key,str(path),json.dumps(pin)))
        db.execute('UPDATE jobs SET processed=(SELECT COUNT(*) FROM checkpoints WHERE job=?) WHERE id=?',(key,key))
    checkpoint()

def identifier(body):
    key=body.get('preview_id')
    if not isinstance(key,str) or not notes.re.fullmatch('[a-f0-9]{32}',key):notes.fail('PREVIEW_INVALID')
    return key

def status(app,key):
    threads=runtime(app)
    # Sample the worker before the row: a worker that stops in between has already
    # written its final state, so a 'running' row with no live worker means a lost process.
    active=bool(threads.get(key) and threads[key].is_alive())
    with database(app) as db:
        row=db.execute('SELECT * FROM jobs WHERE id=?',(key,)).fetchone()
        dismissed=db.execute('SELECT 1 FROM dismissed WHERE job=?',(key,)).fetchone() is not None
    if row is None:notes.fail('JOB_NOT_FOUND')
    state=row['state']
    if state=='running' and not active:state='interrupted'
    # A replacement undone later from its restore point is no longer "completed" anywhere on screen.
    if not active and rolled_back(app,key):state='rolled_back'
    return {'preview_id':key,'state':state,'phase':row['phase'],'processed':row['processed'],'total':row['total'],
            'worker_active':active,'cancel_allowed':active and state=='running' and row['phase']!='committing','resume_allowed':not active and state in ('cancelled','interrupted'),
            'cancel_pending':active and bool(row['cancel']),'result':json.loads(row['result'] or 'null'),
            'error':row['error'],'dismissed':dismissed,
            # No replacement journal yet means the originals were never moved: a stop here changed nothing.
            'originals_touched':any((folder/'transaction.json').is_file() for folder in records(app,key)),**json.loads(row['meta'])}

def records(app,key):
    """State folders holding this job's replacement records: its own, or each batch of a split apply."""
    folder=notes.state_root(app)/key
    if not (folder/'batches.json').is_file():return [folder]
    try:children=json.loads(notes.read_file(folder,'batches.json',4*1024*1024))['children']
    except (OSError,ValueError,KeyError,TypeError):return [folder]
    return [notes.state_root(app)/child for child in children if notes.re.fullmatch('[a-f0-9]{32}',str(child))]

def rolled_back(app,key,any_batch=False):
    """Whether the job's replacement was undone. A split apply counts as undone when every
    recorded batch is (any_batch: when one is, so its preview is never applied again)."""
    from . import note_path_transaction as tx
    done=[tx.receipt(folder,'transaction-rolled-back.json','rolled_back') is not None for folder in records(app,key) if (folder/'transaction.json').is_file()]
    return bool(done) and (any(done) if any_batch else all(done))

def undone_batch(app,batch_job_id):
    """Whether an apply from this batch preview was rolled back: that preview is not applied again."""
    if not (notes.state_root(app)/'jobs.sqlite3').is_file():return False
    with database(app) as db:rows=db.execute('SELECT id,meta FROM jobs').fetchall()
    for row in rows:
        try:meta=json.loads(row['meta'])
        except (TypeError,ValueError):continue
        if isinstance(meta,dict) and meta.get('batch_job_id')==batch_job_id and rolled_back(app,row['id'],any_batch=True):return True
    return False

def worker(app,key):
    _local.job=(app,key)
    try:
        with database(app) as db:body=json.loads(db.execute('SELECT body FROM jobs WHERE id=?',(key,)).fetchone()[0])
        folder=notes.state_root(app)/key
        from . import note_path_transaction as tx
        if (folder/'transaction.json').exists():
            transaction=tx.read_json(folder,'transaction.json')
            app._native_md_path(transaction['source_root'],output=False)
            begin_commit();result=notes.finalize_tree(folder,tx.finish(app,folder,transaction))
        elif (folder/'completed.json').exists() and (folder/'batches.json').exists():
            # A split original apply wrote its receipt after every batch was verified.
            result=tx.read_json(folder,'completed.json')
            app._native_md_path(result['output_root'],output=False)
        elif (folder/'completed.json').exists():
            result=tx.read_json(folder,'completed.json')
            app._native_md_path(result['output_root'],output=True)
            if (folder/'tree-copy.json').exists():
                receipt=tx.read_json(folder,'tree-copy.json');tx.validate(Path(receipt['target']),receipt['manifest'],'OUTPUT_CHANGED')
            else:
                receipt=tx.read_json(folder,'publication.json');target=Path(receipt['output_parent'])/receipt['target']
                if tx.identity(target.stat())!=receipt['identity']:notes.fail('OUTPUT_CHANGED')
                for name,expected in receipt['files'].items():
                    if notes.pin(target,name)[1]!=expected:notes.fail('OUTPUT_CHANGED')
            raw=notes.read_file(folder,result['mapping_file'],32*1024*1024)
            if notes.digest(raw)!=result['mapping_sha256']:notes.fail('OUTPUT_CHANGED')
        else:result=notes.apply(app,body)
        update(app,key,state='completed',phase='completed',result=json.dumps({k:v for k,v in result.items() if k not in ('mapping_file','mapping_sha256')}),error='')
    except Exception as exc:
        cancelled=str(exc)=='NOTE_OPERATIONS_CANCELLED'
        from . import batch_note_reconcile as reconcile
        from . import note_inplace
        transaction_pending=(notes.state_root(app)/key/'transaction.json').exists() or note_inplace.pending_child(app,key)
        if not cancelled and not transaction_pending:reconcile.abandon(app,key)
        update(app,key,state='interrupted' if transaction_pending else 'cancelled' if cancelled else 'stale' if any(x in str(exc) for x in ('CHANGED','STALE')) else 'failed',error=str(exc) if isinstance(exc,ValueError) and notes.re.fullmatch(r'(?:NOTE_OPERATIONS|MD_BATCH|MD)_[A-Z0-9_]+',str(exc)) else 'NOTE_OPERATIONS_IO_ERROR')
    finally:
        _local.job=None;note_lock.release(app)

def launch(app,key,handover):
    """Start the worker on the note lock the caller holds; handover['worker'] marks that the worker now releases it."""
    threads=runtime(app)
    update(app,key,state='running',cancel=0,error='')
    thread=threading.Thread(target=worker,args=(app,key),daemon=True,name='note-job-'+key)
    threads[key]=thread;thread.start();handover['worker']=True
    return status(app,key)

def operation(app,action,body):
    runtime(app)
    if action not in ('notes/start-apply','notes/resume'):return _operation(app,action,body,None)
    # A repeated start or a resume of a live job is refused at once; both are checked again under the lock.
    with app.lock:
        key=identifier(body)
        if action=='notes/start-apply':
            with database(app) as db:
                if db.execute('SELECT 1 FROM jobs WHERE id=?',(key,)).fetchone():notes.fail('JOB_ALREADY_EXISTS')
        elif not status(app,key)['resume_allowed']:notes.fail('RESUME_NOT_ALLOWED')
    # Wait for a short holder before taking app.lock: the holder may need app.lock to finish.
    note_lock.acquire(app,action)
    handover={'worker':False}
    try:return _operation(app,action,body,handover)
    finally:
        if not handover['worker']:note_lock.release(app)

def _operation(app,action,body,handover):
    from .workspace_tools import _keys
    with app.lock:
        if action=='notes/jobs':
            _keys(body,{'offset'})
            offset=body.get('offset',0)
            if type(offset) is not int or offset<0:notes.fail('OPTIONS_INVALID')
            with database(app) as db:keys=[r[0] for r in db.execute('SELECT id FROM jobs ORDER BY rowid DESC LIMIT 101 OFFSET ?',(offset,))]
            return {'jobs':[status(app,key) for key in keys[:100]],'next_offset':offset+100 if len(keys)>100 else None}
        key=identifier(body)
        if action=='notes/start-apply':
            _keys(body,{'preview_id','fingerprint','selected_ids','selection_fingerprint','output_root','confirm_references','confirm_replace','create_backup'})
            if body.get('confirm_references') is not True:notes.fail('REFERENCE_REVIEW_REQUIRED')
            folder=notes.state_root(app)/key
            record=json.loads(notes.read_file(folder,'preview.json',notes.MAX_PREVIEW_RECORD))
            if notes.digest(notes.encoded(record))!=body.get('fingerprint'):notes.fail('PREVIEW_STALE')
            if 'create_backup' in body and (type(body['create_backup']) is not bool or body['create_backup']!=record.get('create_backup',True)):notes.fail('PREVIEW_STALE')
            rules=record.get('rules',[])
            meta={'batch_job_id':record.get('job_id',''),'batch_kind':'mask' if any(r.get('mode')=='mask' for r in rules) else 'md',
                  'input_root':record['root'],'save_mode':record.get('save_mode','copy'),'selected_ids':body.get('selected_ids'),
                  'options':{k:record.get(k) for k in ('include_body','include_filenames','include_folders','create_backup')},'output_root':body.get('output_root','')}
            with database(app) as db:
                if db.execute('SELECT 1 FROM jobs WHERE id=?',(key,)).fetchone():notes.fail('JOB_ALREADY_EXISTS')
                db.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?)',(key,json.dumps(body),json.dumps(meta),'interrupted','preparing',0,0,0,'null',''))
            return launch(app,key,handover)
        _keys(body,{'preview_id'})
        value=status(app,key)
        if action=='notes/job-status':return value
        if action=='notes/cancel':
            if not value['worker_active'] or value['state']!='running':notes.fail('WORKER_NOT_ACTIVE')
            if value['phase']=='committing':notes.fail('COMMIT_IN_PROGRESS')
            update(app,key,cancel=1);return status(app,key)
        if action=='notes/resume':
            if not value['resume_allowed']:notes.fail('RESUME_NOT_ALLOWED')
            return launch(app,key,handover)
        notes.fail('ACTION_INVALID')


def dismiss(app,body):
    """Mark a stopped job closed so tabs stop reopening it. Called under the note operations lock.

    Writes one row to the job database's `dismissed` table. The job row, its state
    folder, transaction and receipts, backups and user files are left untouched;
    the job stays in the work history. A stopped replacement is closed only while
    neither finish nor rollback would pass its checks: otherwise it must be finished
    or rolled back first.
    """
    from .workspace_tools import _keys
    from datetime import datetime, timezone
    from . import note_path_transaction as tx
    _keys(body,{'preview_id','confirm'})
    key=identifier(body)
    if body.get('confirm') is not True:notes.fail('DISMISS_CONFIRMATION_REQUIRED')
    with app.lock:value=status(app,key)
    if value['worker_active'] or value['cancel_pending'] or value['state'] in ('running','completed'):notes.fail('DISMISS_NOT_ALLOWED')
    folder=notes.state_root(app)/key
    batches=json.loads(notes.read_file(folder,'batches.json',4*1024*1024))['children'] if (folder/'batches.json').exists() else []
    for state in [folder]+[notes.state_root(app)/child for child in batches]:
        if not (state/'transaction.json').exists():continue
        check=tx.check_recovery(state)
        if check['state']=='recovery_needed' and (check['finish']['ok'] or check['rollback']['ok']):notes.fail('DISMISS_RECOVERABLE')
        # A read failure (e.g. an unplugged backup disk) is not proof that the job is beyond recovery.
        if 'NOTE_OPERATIONS_IO_ERROR' in (check['finish']['code'],check['rollback']['code']):notes.fail('DISMISS_CHECK_UNCONFIRMED')
    with app.lock,database(app) as db:db.execute('INSERT OR IGNORE INTO dismissed VALUES(?,?)',(key,datetime.now(timezone.utc).isoformat()))
    with app.lock:return status(app,key)


def close(app):
    threads=runtime(app)
    with app.lock:
        for key,thread in list(threads.items()):
            if thread.is_alive():update(app,key,cancel=1)
    for thread in list(threads.values()):
        thread.join(timeout=30)
        if thread.is_alive():raise RuntimeError('NOTE_WORKER_SHUTDOWN_NOT_CONFIRMED')


def checked_directory(path):
    ctx=current()
    if not ctx:return
    app,key=ctx
    fd=notes.directory_fd(path)
    try:info=os.fstat(fd);identity=json.dumps([info.st_dev,info.st_ino])
    finally:os.close(fd)
    with database(app) as db:
        row=db.execute('SELECT identity FROM directories WHERE job=? AND name=?',(key,str(path))).fetchone()
        if row and row[0]!=identity:notes.fail('OUTPUT_CHANGED')
        db.execute('INSERT OR IGNORE INTO directories VALUES(?,?,?)',(key,str(path),identity))


def verify_files(root):
    ctx=current()
    if not ctx:return
    app,key=ctx
    from . import note_path_transaction as tx
    with database(app) as db:
        for row in db.execute('SELECT name,pin FROM checkpoints WHERE job=?',(key,)):
            path=Path(row['name'])
            if not path.is_relative_to(root):notes.fail('OUTPUT_CHANGED')
            if tx.file_bytes(path.parent,path.name)[1]!=json.loads(row['pin']):notes.fail('OUTPUT_CHANGED')
    checkpoint()
