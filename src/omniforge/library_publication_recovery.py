"""Explicit publication of failed-owner completed cores; conversion history stays immutable."""
import hashlib
import json
import os
from pathlib import Path
import stat
from . import batch, convert as core, library_failure as failure, library_receipt
from .markdown_privacy import directory_fd, read_file
from .process import Cancelled

SCHEMA = 'omniforge.publication-recovery.v1'
METADATA_LIMIT = 1024 * 1024


def _json(path):
    return json.loads(read_file(path.parent, path.name, METADATA_LIMIT))


def _sha(path):
    directory = directory_fd(path.parent)
    fd = None
    try:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode): raise ValueError('LIBRARY_PUBLICATION_FILE_INVALID')
        digest = hashlib.sha256()
        while True:
            block = os.read(fd, 65536)
            if not block: break
            digest.update(block)
        after = os.fstat(fd)
        if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise ValueError('LIBRARY_PUBLICATION_INPUT_CHANGED')
        return digest.hexdigest()
    finally:
        if fd is not None: os.close(fd)
        os.close(directory)


def _owner(manager, library_id, target, reference=None):
    from . import library as lib
    ref = reference if reference is not None else target['prior_failure']
    proof = failure.verify_reference(manager, library_id, ref)
    if (proof['document_id'] != target['document_id'] or proof['relative_path'] != target['relative_path']
            or proof['source_hash'] != target['source_hash']):
        raise ValueError('LIBRARY_PUBLICATION_OWNER_CHANGED')
    queue = core.safe_path(Path(ref['queue_path']), manager.state / 'queues')
    with lib.database(queue / 'queue.sqlite') as db:
        row = db.execute('SELECT * FROM attempts WHERE id=?', (ref['attempt_id'],)).fetchone()
        attempt = dict(row) if row else None
    if not attempt or attempt['state'] != 'failed': raise ValueError('LIBRARY_PUBLICATION_OWNER_CHANGED')
    if attempt['source_hash'] != target['source_hash'] or attempt['conversion_key'] != target['profile_key']:
        return None
    manifest = batch.completed_manifest(queue, attempt)
    if not manifest: return None
    run = Path(attempt['run_path'])
    paths = {'binding': queue / 'library.json', 'items': queue / 'queue-items.json',
             'start': queue / 'attempt-pins' / (str(attempt['id']) + '.json'),
             'proof': queue / 'failure-pins' / (str(attempt['id']) + '.json'),
             'seal': queue / 'failure-pins' / (str(attempt['id']) + '.seal.json'),
             'owner': run / 'library-owner.json', 'manifest': run / 'results/manifest.json',
             'completed': run / 'completed.json'}
    pins = {name: _sha(path) for name, path in paths.items()}
    start, seal, owner, done = (_json(paths[name]) for name in ('start', 'seal', 'owner', 'completed'))
    if (pins['proof'] != ref['proof_sha256'] or seal['proof_sha256'] != pins['proof']
            or seal['start_pin_sha256'] != pins['start'] or proof['run_owner_sha256'] != pins['owner']
            or owner != {**start, 'attempt_pin_sha256': pins['start']}
            or done['manifest_sha256'] != pins['manifest'] or start['profile'] != target['profile']):
        raise ValueError('LIBRARY_PUBLICATION_OWNER_CHANGED')
    for entry in manifest['artifacts']:
        path = core.safe_path(run / 'results' / entry['path'], run / 'results')
        if _sha(path) != entry['sha256'] or path.stat().st_size != entry['bytes']:
            raise ValueError('LIBRARY_PUBLICATION_INPUT_CHANGED')
    return {'queue': str(queue), 'attempt': attempt, 'run': str(run), 'manifest': manifest,
            'pins': pins, 'reference': ref}


def _current_owner(manager, library_id, queue, job, target, request_id):
    """Explicitly recover this job's failed completed core, never relabel its attempt."""
    from . import library as lib
    if job['last_attempt'] is None: return None
    with lib.database(Path(queue) / 'queue.sqlite') as db:
        row = db.execute('SELECT * FROM attempts WHERE id=? AND job_id=?',
                         (job['last_attempt'], job['id'])).fetchone()
    if not row or row['state'] != 'failed': return None
    attempt = dict(row)
    if (attempt['source_hash'], attempt['conversion_key']) != (target['source_hash'], target['profile_key']):
        return None
    if not batch.completed_manifest(queue, attempt): return None
    proof = failure.verified_proof(queue, attempt['id'])
    if proof['job_id'] != target['job_id'] or proof['profile'] != target['profile']:
        raise ValueError('LIBRARY_PUBLICATION_OWNER_CHANGED')
    reference = failure.reference(queue, proof)
    if reference != target['prior_failure'] and proof.get('retry_request_id') != request_id:
        raise ValueError('LIBRARY_PUBLICATION_OWNER_CHANGED')
    return _owner(manager, library_id, target, reference)


def _stage_owner(manager, queue, request, target, stage, data):
    pin = _json(stage / 'request.json')
    if (pin['queue_id'] != request['queue_id'] or pin['job_id'] != target['job_id']
            or pin['request_id'] != request['request_id'] or pin['target'] != target):
        raise ValueError('LIBRARY_PUBLICATION_RECEIPT_CHANGED')
    # Old sealed stages retain their original external owner contract.
    ref = pin.get('actual_owner_reference', target['prior_failure'])
    failure.verify_reference(manager, request['library_id'], target['prior_failure'])
    if Path(ref['queue_path']) == Path(queue):
        proof = failure.verify_reference(manager, request['library_id'], ref)
        if (proof['job_id'] != target['job_id'] or proof['profile'] != target['profile']
                or proof['profile_key'] != target['profile_key']
                or ref != target['prior_failure'] and proof.get('retry_request_id') != request['request_id']):
            raise ValueError('LIBRARY_PUBLICATION_OWNER_CHANGED')
    elif ref != target['prior_failure']:
        raise ValueError('LIBRARY_PUBLICATION_OWNER_CHANGED')
    owner = _owner(manager, request['library_id'], target, ref)
    if not owner or owner['pins'] != pin['owner_pins'] or owner['pins'] != data['owner_pins']:
        raise ValueError('LIBRARY_PUBLICATION_OWNER_CHANGED')
    return owner


def _folder(queue, request_id, job):
    from .library import key
    key(request_id)
    if not __import__('re').fullmatch(r'(?:DOC|PDF)[0-9]{6}', job): raise ValueError('INVALID_JOB_ID')
    return core.safe_path(Path(queue) / 'publication-recovery' / request_id / job, queue)


def _completed(queue, request_id, job):
    folder = _folder(queue, request_id, job)
    if not folder.exists(): return None
    stages=list(folder.glob('run-*'))
    if len(stages)>1000:raise ValueError('LIBRARY_PUBLICATION_STAGE_LIMIT')
    for stage in sorted(stages, reverse=True):
        if (stage / 'completed.json').exists() and (stage / 'seal.json').exists():
            data = _json(stage / 'completed.json'); seal = _json(stage / 'seal.json')
            if seal != {'completed_sha256': _sha(stage / 'completed.json'), 'request_sha256': _sha(stage / 'request.json')}:
                raise ValueError('LIBRARY_PUBLICATION_RECEIPT_CHANGED')
            if data.get('request_sha256')!=seal['request_sha256']:
                raise ValueError('LIBRARY_PUBLICATION_RECEIPT_CHANGED')
            return stage, data
    return None


def verify_receipt(manager, receipt):
    marker = receipt.get('_publication_recovery')
    if not marker: return None
    queue = core.safe_path(Path(marker['queue']), manager.state / 'queues')
    completed = _completed(queue, marker['request_id'], marker['job_id'])
    if not completed: raise ValueError('LIBRARY_PUBLICATION_RECEIPT_MISSING')
    stage, data = completed
    if stage.name != marker['stage'] or _sha(stage / 'completed.json') != marker['sha256']:
        raise ValueError('LIBRARY_PUBLICATION_RECEIPT_CHANGED')
    request = failure.load_retry(queue, marker['request_id'])
    target = next(x for x in request['targets'] if x['job_id'] == marker['job_id'])
    source = Path(__import__('omniforge.library', fromlist=['load_binding']).load_binding(queue)['config']['input_root']) / target['relative_path']
    owner = _stage_owner(manager, queue, request, target, stage, data)
    if (not owner or owner['pins'] != data['owner_pins'] or _sha(source) != target['source_hash']
            or any(receipt.get(k) != data['receipt'].get(k) for k in ('library_id', 'document_id', 'source_sha256', 'source_manifest_sha256'))):
        raise ValueError('LIBRARY_PUBLICATION_OWNER_CHANGED')
    return owner


def verify_progress(queue, request_id, job, state):
    completed = _completed(queue, request_id, job)
    if state == 'completed' and completed: return True
    folder = _folder(queue, request_id, job)
    if state == 'failed' and folder.exists():
        for stage in folder.glob('run-*'):
            if (stage / 'failed.json').exists():
                record = _json(stage / 'failed.json')
                if record['request_sha256'] == _sha(stage / 'request.json'): return True
    return False


def publish_if_completed(manager, binding, queue, db, job, item, request, fingerprint, profile, conversion, cancelled):
    """Publish a verified failed core without changing any failed attempt/proof."""
    if not request: return False
    target = next(t for t in request['targets'] if t['job_id'] == job['id'])
    if (fingerprint, profile, conversion) != (target['source_hash'], target['profile'], target['profile_key']):
        raise ValueError('LIBRARY_RETRY_SOURCE_PROFILE_CHANGED')
    if item['document_id'] != target['document_id'] or item['relative_path'] != target['relative_path']:
        raise ValueError('LIBRARY_PUBLICATION_OWNER_CHANGED')
    source = Path(binding['config']['input_root']) / item['relative_path']
    folder = _folder(queue, request['request_id'], job['id'])
    completed = _completed(queue, request['request_id'], job['id'])
    if completed:
        owner = _stage_owner(manager, queue, request, target, *completed)
    else:
        # Validate the immutable original retry authorization even when a later
        # failed attempt, from that same request, now owns a completed core.
        owner = _owner(manager, binding['library_id'], target)
        if job['last_attempt'] is not None:
            owner = _current_owner(manager, binding['library_id'], queue, job, target, request['request_id'])
    if not owner: return False
    if Path(owner['queue']) == Path(queue) and job['last_attempt'] != owner['attempt']['id']:
        raise ValueError('LIBRARY_PUBLICATION_OWNER_CHANGED')
    stage = None
    try:
        if cancelled(): raise Cancelled('LIBRARY_FILE_CANCELLED')
        if completed:
            stage, data = completed
            if data['owner_pins'] != owner['pins']: raise ValueError('LIBRARY_PUBLICATION_OWNER_CHANGED')
            receipt = library_receipt.expand(data['receipt'])
        else:
            if folder.exists():
                for previous in folder.glob('run-*'):
                    terminal=any((previous/name).exists() for name in ('failed.json','cancelled.json','interrupted.json'))
                    sealed=(previous/'completed.json').exists() and (previous/'seal.json').exists()
                    if not terminal and not sealed:
                        core.write_new(previous / 'interrupted.json', {'state':'interrupted','observed_at':batch.now()})
            stage = core.allocate_run(folder)
            pin = {'schema':SCHEMA,'queue_id':binding['queue_id'],'job_id':job['id'],'request_id':request['request_id'],
                   'target':target,'actual_owner_reference':owner['reference'],
                   'owner_pins':owner['pins'],'started_at':batch.now(),
                   'publication_code_sha256':{name:_sha(Path(__file__).parent/name) for name in
                       ('library_publication_recovery.py','library_export.py','library_receipt.py','library.py','library_parallel.py','library_failure.py')}}
            core.write_new(stage / 'request.json', pin)
            with db:
                db.execute("UPDATE jobs SET state='running',error=NULL WHERE id=?",(job['id'],))
            from .library_export import export_document, queue_note_names
            receipt = export_document(Path(owner['run']), Path(binding['config']['output_root']),
                library_id=binding['library_id'], document_id=item['document_id'], relative_path=item['relative_path'],
                generation=binding['generation'], source_sha256=fingerprint,
                source_owner={'queue_id':owner['reference']['queue_id'],'job_id':owner['attempt']['job_id']},
                naming=binding.get('naming','legacy'),naming_date=binding.get('naming_date'),
                collision_suffix=binding.get('naming_collisions',{}).get(item['document_id'],''),
                output_layout=binding.get('output_layout','notes'),note_names=queue_note_names(queue,db,binding))
            if cancelled(): raise Cancelled('LIBRARY_FILE_CANCELLED')
            if _sha(source) != fingerprint or _owner(manager,binding['library_id'],target,owner['reference'])['pins'] != owner['pins']:
                raise ValueError('LIBRARY_PUBLICATION_INPUT_CHANGED')
            receipt = {k:v for k,v in receipt.items() if k != 'recovered'}
            receipt.update(status='exported', generation=binding['generation'])
            core.write_new(stage / 'completed.json', {'schema':SCHEMA,'state':'publication_completed','ended_at':batch.now(),
                'request_sha256':_sha(stage / 'request.json'),'owner_pins':owner['pins'],'receipt':library_receipt.pack(receipt)})
            core.write_new(stage / 'seal.json', {'completed_sha256':_sha(stage / 'completed.json'),'request_sha256':_sha(stage / 'request.json')})
        receipt = {**receipt, '_publication_recovery':{'queue':str(queue),'request_id':request['request_id'],
                    'job_id':job['id'],'stage':stage.name,'sha256':_sha(stage / 'completed.json')}}
        from . import library as lib
        verify_receipt(manager, receipt)
        output=Path(binding['config']['output_root'])
        for entry in receipt['files']:
            saved=core.safe_path(output/entry['path'],output)
            if _sha(saved)!=entry['sha256'] or saved.stat().st_size!=entry['bytes']:
                raise ValueError('LIBRARY_PUBLICATION_OUTPUT_CHANGED')
        export_pin = {'receipt':library_receipt.pack(receipt),'run_path':owner['run'],'profile_key':conversion,
                      'queue_id':binding['queue_id'],'document_id':item['document_id']}
        pins = Path(queue) / 'export-pins';pins.mkdir(exist_ok=True,mode=0o700);path=pins/(job['id']+'.json')
        if path.exists():
            if _json(path) != export_pin: raise ValueError('LIBRARY_EXPORT_PIN_CHANGED')
        else: core.write_new(path,export_pin)
        receipt['_library_pin_sha256'] = _sha(path)
        if cancelled(): raise Cancelled('LIBRARY_FILE_CANCELLED')
        if _sha(source)!=fingerprint or _owner(manager,binding['library_id'],target,owner['reference'])['pins']!=owner['pins']:
            raise ValueError('LIBRARY_PUBLICATION_INPUT_CHANGED')
        with db:
            db.execute('BEGIN IMMEDIATE')
            if cancelled(): raise Cancelled('LIBRARY_FILE_CANCELLED')
            from .library_limits import verify_monitor_health
            verify_monitor_health()
            if Path(owner['queue']) == Path(queue):
                current = db.execute('SELECT last_attempt FROM jobs WHERE id=?', (job['id'],)).fetchone()
                if not current or current['last_attempt'] != owner['attempt']['id']:
                    raise ValueError('LIBRARY_PUBLICATION_OWNER_CHANGED')
            db.execute('UPDATE jobs SET state=\'completed\',quality=?,error=NULL WHERE id=?', (owner['manifest']['quality']['status'],job['id']))
            failure.finish_target(db,request,job['id'],None,'completed')
            db.execute('UPDATE library_items SET export_json=?,run_path=?,source_hash=?,profile_key=?,manifest_sha256=? WHERE job_id=?',
                (library_receipt.dumps(receipt),owner['run'],fingerprint,conversion,owner['pins']['manifest'],job['id']))
        with lib.database(manager.db_path(binding['library_id'])) as catalog:
            catalog.execute('UPDATE documents SET source_hash=?,profile_key=?,run_path=?,queue_id=?,job_id=?,export_json=? WHERE id=?',
                (fingerprint,conversion,owner['run'],binding['queue_id'],job['id'],library_receipt.dumps(receipt),item['document_id']))
        print(json.dumps({'item':job['id'],'state':'completed','stage':'publication_recovery','conversion_calls':0}),flush=True)
        return True
    except (Exception,KeyboardInterrupt) as exc:
        if stage is not None and not (stage / 'completed.json').exists():
            state = 'cancelled' if isinstance(exc,(Cancelled,KeyboardInterrupt)) else 'failed'
            core.write_new(stage / (state+'.json'), {'state':state,'error':batch.safe_error(exc),'ended_at':batch.now(),'request_sha256':_sha(stage/'request.json')})
            if state=='failed' and (isinstance(exc,TimeoutError) or str(exc) in ('LIBRARY_OUTPUT_PACKAGE_LIMIT','LIBRARY_OUTPUT_METADATA_LIMIT','LIBRARY_VERSION_LIMIT')):
                with db:
                    db.execute("UPDATE jobs SET state='deferred_failed',quality=NULL,error=? WHERE id=?",(batch.safe_error(exc),job['id']))
                    failure.finish_target(db,request,job['id'],None,'failed')
                return True
        raise
