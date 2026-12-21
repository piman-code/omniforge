"""Two owned children, at most one heavy converter, one durable publisher.

Children never write queue/catalog SQLite. A started-run handshake lets the
parent commit ownership before a child converts. Existing per-file deadlines,
the parent RSS tree monitor, immutable receipts and explicit retry pins apply.
"""
from __future__ import annotations

from contextlib import contextmanager
import errno
import json
import multiprocessing
from multiprocessing.reduction import DupFd
import os
from pathlib import Path
import signal
import sqlite3
import time
import threading
import uuid

from . import batch, convert as core, library as lib, library_failure as failures
from .library_limits import MAX_SOURCE_BYTES, file_deadline
from . import library_limits as limits
from .process import Cancelled
from . import tools

PARALLELISM = 2
PARENT_TIMEOUT_CLEANUP_SECONDS = 10.0
PARENT_TIMEOUT_JOIN_SECONDS = 3.0
child_converter = batch.convert_source


def _lightweight_source(source, profile=None):
    """Only the verified strict TXT adapter can share the two light slots.

    Extensions alone do not grant concurrency: renamed office/OCR inputs and
    unknown profiles are heavy. The existing RSS stop monitor stays in force.
    """
    source = Path(source)
    if source.suffix.lower() != '.txt': return False
    if profile is None:
        try: profile = batch.source_profile(source)
        except Exception: return False
    if not isinstance(profile, dict): return False
    options, engine = profile.get('options', {}), profile.get('engine', {})
    return (isinstance(options, dict) and isinstance(engine, dict)
            and options.get('format') == 'txt' and options.get('ocr') is False
            and options.get('literal_text_preserved') is True
            and engine.get('name') == 'Local strict text adapter')


def _start_allowed(job, children):
    if job['state'] in ('completed', 'reused', 'skipped'): return True
    if not children: return True
    # Heavy work owns the entire slot; only verified TXT can share two slots.
    if any(not entry['prepared']['lightweight'] for entry in children.values()): return False
    return _lightweight_source(job['source_path'])


class _CancellationState:
    """Read durable cancellation only from normal code, never a signal callback."""
    def __init__(self, check):
        self.check = check
        self.requested = False
        self.ready = False
        self.failure = None

    def __call__(self):
        if self.failure: raise RuntimeError(self.failure)
        if not self.requested:
            self.requested = bool(self.check())
        return self.requested

    def signal_check(self):
        if self.failure: raise RuntimeError(self.failure)
        return self.requested



@contextmanager
def _signal_stop(state):
    previous = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)}
    def requested(*_):
        # An interrupted DB/hash/publication must not wait for its normal stop
        # callback to return. This Python boolean assignment acquires no lock.
        state.requested = True
    for sig in previous: signal.signal(sig, requested)
    try: yield
    finally:
        for sig, handler in previous.items(): signal.signal(sig, handler)


@contextmanager
def _watch_cancel(queue, children, state, publishing=None):
    # Only this thread touches its read-only connection. SIGALRM stays on the
    # main thread and reads plain state, so no SQLite or semaphore is reentered.
    # This also delivers skip/cancel while the parent publishes a sibling.
    done = [False]
    def watch():
        reader = None
        try:
            reader = sqlite3.connect((Path(queue) / 'queue.sqlite').as_uri() + '?mode=ro', uri=True, timeout=1)
            reader.execute('PRAGMA query_only=ON')
            while not done[0]:
                if state.ready:
                    row = reader.execute('SELECT cancel_requested FROM control WHERE id=1').fetchone()
                    if row is None: raise RuntimeError('PROCESS_LIBRARY_CANCEL_MONITOR_UNAVAILABLE')
                    if row[0]: state.requested = True
                    for entry in tuple(children.values()) + tuple((publishing or {}).values()):
                        if state.requested or batch._skip_requested(reader, entry['prepared']['attempt_id']):
                            _request_stop(entry['stop'])
                time.sleep(.05)
        except Exception:
            if not done[0]: state.failure = 'PROCESS_LIBRARY_CANCEL_MONITOR_UNAVAILABLE'
        finally:
            if reader is not None: reader.close()
    thread = threading.Thread(target=watch, name='owned-library-cancel', daemon=True)
    thread.start()
    try: yield
    finally:
        done[0] = True
        thread.join(2)
        if thread.is_alive(): raise RuntimeError('PROCESS_LIBRARY_CANCEL_MONITOR_STOP_PENDING')
        if state.failure: raise RuntimeError(state.failure)


def _signal_cancelled(stop, parent_pid):
    # RawValue is an unsynchronized one-byte flag: no semaphore/Condition and
    # no SQLite can be reentered when SIGALRM interrupts a normal stop check.
    return bool(stop.value) or os.getppid() != parent_pid


def _request_stop(stop):
    stop.value = 1


@contextmanager
def _isolated_native_inspections(queue, timeout, lock_fd, cancelled, *, document_source=None):
    """Keep PDF native inspection heaps out of scheduler and converter workers.

    Module callbacks are scoped to the current owned scheduler or converter
    process. Fresh native inspectors import the original helpers themselves.
    The facade uses the existing guardian and returns only after confirmed
    cleanup; all ownership, source and artifact checks remain in force.
    """
    from . import source_image, documents
    from .native_inspection import inspect,DocumentProfileCache
    admission, verify, profile = source_image.pdf_admission, source_image.verify_evidence, source_image.profile
    dimensions = documents.image_dimensions
    profile_cache=(DocumentProfileCache(document_source,work_root=Path(queue)/'native-inspections',
                       deadline_seconds=timeout,cancelled=cancelled,lock_fd=lock_fd)
                   if document_source is not None else None)
    def isolated_dimensions(assets, payload, *, source=None):
        if not assets: return dimensions(assets,payload,source=source)
        return inspect('image_dimensions',source=source,root=Path(payload),assets=assets,
                       work_root=Path(queue)/'native-inspections',
                       deadline_seconds=timeout,cancelled=cancelled,lock_fd=lock_fd)
    def isolated_profile():
        if profile_cache is not None:return profile_cache.profile()
        return inspect('profile',work_root=Path(queue)/'native-inspections',
                       deadline_seconds=timeout,cancelled=cancelled,lock_fd=lock_fd)
    def isolated_admission(source):
        return inspect('pdf_admission',source=source,
                       work_root=Path(queue)/'native-inspections',
                       deadline_seconds=timeout,cancelled=cancelled,lock_fd=lock_fd)
    def isolated_verify(root, manifest, *, source=None):
        # This original branch returns before importing a native PDF library.
        # Keep its missing-ledger checks for text and other ordinary results.
        if not (Path(root)/'source-image-evidence.json').exists():
            return verify(root,manifest,source=source)
        evidence_path=Path(root)/'source-image-evidence.json'
        if evidence_path.stat().st_size<=16*1024**2:
            evidence=json.loads(evidence_path.read_text())
            if (evidence.get('source_format') in ('hwp','hwpx') and not evidence.get('assets')
                    and not (Path(root)/'pdf-embedded-image-evidence.json').exists()):
                # Preserve the existing Hancom inventory dependency/runtime
                # when there are no native image pixels to inspect.
                return verify(root,manifest,source=source)
        return inspect('verify_evidence',root=root,manifest=manifest,source=source,
                       work_root=Path(queue)/'native-inspections',
                       deadline_seconds=timeout,cancelled=cancelled,lock_fd=lock_fd)
    isolated_verify._native_inspection_owner_pid=os.getpid()
    source_image.pdf_admission, source_image.verify_evidence, source_image.profile = isolated_admission, isolated_verify, isolated_profile
    documents.image_dimensions = isolated_dimensions
    try:yield
    finally:
        if profile_cache is not None:profile_cache.clear()
        documents.image_dimensions = dimensions
        source_image.pdf_admission, source_image.verify_evidence, source_image.profile = admission, verify, profile


def _child(connection, stop, prepared, timeout, shared_lock, parent_pid, converter):
    # A fresh interpreter avoids forking the parent's RSS-monitor thread and
    # library locks. Only explicit existing runtime roots are inherited.
    from run_omniforge import project_scope
    tools.REGISTRY = Path(prepared['engine_registry'])
    core.load_installed_runtime()
    lock_fd = shared_lock.detach()
    signal.signal(signal.SIGTERM, lambda *_: _request_stop(stop))
    signal.signal(signal.SIGINT, lambda *_: _request_stop(stop))
    queue = Path(prepared['queue'])
    reader = sqlite3.connect((queue / 'queue.sqlite').as_uri() + '?mode=ro', uri=True, timeout=1)
    reader.execute('PRAGMA query_only=ON')
    def cancelled():
        if _signal_cancelled(stop, parent_pid): return True
        requested = (bool(reader.execute('SELECT cancel_requested FROM control WHERE id=1').fetchone()[0])
                     or batch._skip_requested(reader, prepared['attempt_id']))
        if requested: _request_stop(stop)
        return bool(requested)
    def started(run, record):
        connection.send(('started', str(run), record))
        while not connection.poll(.05):
            if cancelled(): raise Cancelled('LIBRARY_FILE_CANCELLED')
        acknowledgement = connection.recv()
        if acknowledgement != 'owned': raise RuntimeError('LIBRARY_CHILD_OWNERSHIP_REJECTED')
    try:
        remaining = timeout - (time.monotonic() - prepared['started_monotonic'])
        if remaining <= 0: raise TimeoutError('LIBRARY_FILE_TIMEOUT')
        with project_scope(prepared['state_project_root']), limits.memory_budget(queue / 'document-observations' / str(prepared['attempt_id']),
                threshold=prepared['document_memory_budget_bytes'],sample_seconds=limits.DOCUMENT_SAMPLE_SECONDS,scope='document',
                cancelled=lambda: _signal_cancelled(stop, parent_pid)), \
                file_deadline(remaining, lambda: _signal_cancelled(stop, parent_pid)), \
                _isolated_native_inspections(queue,remaining,lock_fd,cancelled,document_source=prepared['source']):
            result, manifest = converter(Path(prepared['source']), Path(prepared['root']), remaining,
                source_root=Path(prepared['source_root']), cancelled=cancelled, on_started=started,
                lock_fd=lock_fd, expected_source_hash=prepared['fingerprint'],**prepared.get('conversion_options',{}))
        connection.send(('completed', str(result), manifest, os.getpid()))
    except BaseException as exc:
        connection.send(('error', type(exc).__name__, batch.safe_error(exc), getattr(exc, 'errno', None)))
    finally:
        reader.close()
        connection.close()
        os.close(lock_fd)


def _recover(manager, binding, queue, db, cancelled):
    failures.recover_index(manager, binding['library_id'])
    batch.recover(db, queue)
    with db:
        db.execute("""UPDATE jobs SET state='waiting' WHERE state='completed'
          AND id IN (SELECT job_id FROM library_items WHERE export_json IS NULL)""")
    with lib.database(manager.db_path(binding['library_id'])) as catalog:
        for item in db.execute("""SELECT i.* FROM library_items i JOIN jobs j ON j.id=i.job_id
          WHERE j.state IN ('completed','reused') AND i.export_json IS NOT NULL"""):
            if cancelled(): break
            receipt = json.loads(item['export_json'])
            lib.verified_export_pin(queue, item['job_id'], receipt, item['run_path'], item['profile_key'])
            doc = catalog.execute('SELECT * FROM documents WHERE id=?', (item['document_id'],)).fetchone()
            if doc and (doc['run_path'], doc['source_hash'], doc['profile_key']) == (item['run_path'], item['source_hash'], item['profile_key']):
                continue
            if receipt.get('document_id') != item['document_id'] or receipt.get('library_id') != binding['library_id']:
                raise ValueError('LIBRARY_EXPORT_OWNER_MISMATCH')
            result, _ = lib.verified_run(manager, item['run_path'], binding['library_id'], item['document_id'],
                                        item['relative_path'], item['source_hash'], item['profile_key'])
            if core.digest(result / 'results/manifest.json') != item['manifest_sha256']:
                raise ValueError('LIBRARY_RESULT_CHANGED')
            catalog.execute('''UPDATE documents SET source_hash=?,profile_key=?,run_path=?,queue_id=?,job_id=?,export_json=? WHERE id=?''',
                (item['source_hash'], item['profile_key'], str(result), binding['queue_id'], item['job_id'], item['export_json'], item['document_id']))


def _prepare(manager, binding, queue, db, job, request, cancelled, timeout, signal_cancelled):
    item = dict(db.execute('SELECT * FROM library_items WHERE job_id=?', (job['id'],)).fetchone())
    prepared = dict(job=dict(job), item=item, queue=str(queue), attempt_id=None,
                    started_monotonic=time.monotonic(), reused=False)
    target = None
    if request:
        target = db.execute('SELECT * FROM retry_targets WHERE request_id=? AND job_id=?', (request['request_id'], job['id'])).fetchone()
        if not target or target['state'] not in ('pending', 'running'): return None
        if job['state'] in ('completed', 'reused', 'skipped'):
            with db: failures.finish_target(db, request, job['id'], job['last_attempt'], job['state'])
            return None
    elif job['state'] in ('completed', 'reused', 'skipped'):
        return None
    try:
        with file_deadline(timeout, signal_cancelled):
            cfg = manager.config(binding['library_id'])
            failures.frozen_item(queue, job['id'])
            output = Path(cfg['output_root'])
            space = os.statvfs(output)
            if space.f_bavail * space.f_frsize < lib.MIN_FREE: raise OSError(errno.ENOSPC, 'LIBRARY_STORAGE_RESERVE')
            source_root = Path(cfg['input_root'])
            source = core.safe_path(source_root / item['relative_path'], source_root)
            if str(source) != job['source_path'] or lib.snapshot(source) != json.loads(item['snapshot_json']):
                raise ValueError('SELECTED_DOCUMENT_CHANGED')
            if source.stat().st_size == 0: raise ValueError('SOURCE_EMPTY')
            if source.stat().st_size > MAX_SOURCE_BYTES: raise ValueError('LIBRARY_SOURCE_SIZE_LIMIT')
            fingerprint = lib.source_digest(source, cancelled)
            from .conversion_options import for_item
            options = for_item(queue, job['id'], binding.get('conversion_options', {}))
            profile = batch.source_profile(source, **({'source_root':source_root} if source.suffix.lower() in {'.md','.markdown'} else {}), **options)
            conversion = core.conversion_key(fingerprint, profile)
            prepared.update(source=str(source), source_root=str(source_root), fingerprint=fingerprint,
                            profile=profile, conversion=conversion, conversion_options=options)
            with lib.database(manager.db_path(binding['library_id'])) as catalog:
                doc = catalog.execute('SELECT * FROM documents WHERE id=?', (item['document_id'],)).fetchone()
            prior, reused_conversion = lib._reusable_prior(manager,doc,binding['library_id'],fingerprint,profile)
            failure = failures.source_failure(manager, binding['library_id'], item['document_id'], fingerprint) if not request else None
            if request:
                frozen = next(t for t in request['targets'] if t['job_id'] == job['id'])
                if frozen['source_hash'] != fingerprint or frozen['profile'] != profile or frozen['document_id'] != item['document_id']:
                    raise ValueError('LIBRARY_RETRY_SOURCE_PROFILE_CHANGED')
            elif failure and not prior:
                with db: failures.deferred(db, job['id'], failure)
                print(json.dumps({'item': job['id'], 'state': 'deferred_failed', 'error': failure['error']}), flush=True)
                return None
            elif not request and job['state'] in ('failed','deferred_failed') and not prior:
                raise ValueError('LIBRARY_FAILURE_HISTORY_UNVERIFIED')
            if prior:
                conversion=reused_conversion
                prepared['conversion']=conversion
            recovered = None
            if request and not prior:
                from .library_publication_recovery import publish_if_completed
                if publish_if_completed(manager,binding,queue,db,job,item,request,fingerprint,profile,conversion,cancelled):
                    return None
            if not prior and job['last_attempt'] and (not request or target['attempt_id'] == job['last_attempt']):
                previous = db.execute('SELECT * FROM attempts WHERE id=? AND job_id=?', (job['last_attempt'], job['id'])).fetchone()
                if previous and previous['conversion_key'] == conversion and previous['source_hash'] == fingerprint:
                    manifest = batch.completed_manifest(queue, previous)
                    if manifest: recovered = (Path(previous['run_path']), manifest)
            if prior or recovered:
                result, manifest = prior or recovered
                prepared.update(run=str(result), manifest=manifest, reused=bool(prior),
                                attempt_id=None if prior else job['last_attempt'])
            else:
                root = batch.item_root(queue, job['id'])
                root.mkdir(parents=True, exist_ok=True)
                with db:
                    cursor = db.execute('''INSERT INTO attempts(job_id,conversion_key,source_hash,profile_json,state,reasons_json,started_at)
                      VALUES(?,?,?,?,'running','[]',?)''', (job['id'], conversion, fingerprint, json.dumps(profile, sort_keys=True), batch.now()))
                    prepared['attempt_id'] = cursor.lastrowid
                    db.execute("UPDATE jobs SET state='running',quality=NULL,error=NULL,last_attempt=? WHERE id=?", (cursor.lastrowid, job['id']))
                    failures.start_attempt(queue, job['id'], cursor.lastrowid, fingerprint, profile, request['request_id'] if request else None)
                    if request:
                        db.execute("UPDATE retry_targets SET state='running',attempt_id=? WHERE request_id=? AND job_id=?", (cursor.lastrowid, request['request_id'], job['id']))
                prepared['root'] = str(root)
        return prepared
    except (Exception, KeyboardInterrupt) as exc:
        _failure(manager, binding, queue, db, prepared, request, cancelled, exc)
        return None


def _publish(manager, binding, queue, db, prepared, request, cancelled, timeout, signal_cancelled, item_stop=None, publishing=None):
    from . import library_export
    from .library_export import queue_note_names
    # Resolved at call time: the publish-isolation wrapper replaces library_export.export_document.
    export_document = library_export.export_in_parts if library_export.parts_allowed(queue) else library_export.export_document
    item, job = prepared['item'], prepared['job']
    attempt_id = prepared['attempt_id']
    if item_stop is None: item_stop = multiprocessing.get_context('spawn').RawValue('b', 0)
    stop = _CancellationState(lambda: cancelled() or bool(item_stop.value) or bool(attempt_id and batch._skip_requested(db, attempt_id)))
    remaining = timeout - (time.monotonic() - prepared['started_monotonic'])
    if remaining <= 0: raise TimeoutError('LIBRARY_FILE_TIMEOUT')
    if publishing is not None:
        publishing[job['id']] = dict(stop=item_stop, prepared=prepared)
    try:
        with file_deadline(remaining, lambda: signal_cancelled() or bool(item_stop.value) or stop.signal_check()):
            if stop(): raise Cancelled('LIBRARY_FILE_CANCELLED')
            result = Path(prepared['run'])
            if not core.is_complete(result): raise ValueError('COMPLETION_VERIFICATION_FAILED')
            source = Path(prepared['source'])
            if lib.source_digest(source, stop) != prepared['fingerprint']: raise ValueError('SOURCE_CHANGED_AFTER_RUN')
            owner = None
            if any((result / 'results' / name).is_file() for name in ('source-image-evidence.json', 'pdf-embedded-image-evidence.json')):
                owned, _ = lib.verified_run(manager, str(result), binding['library_id'], item['document_id'], item['relative_path'], prepared['fingerprint'], prepared['conversion'])
                source_binding = lib.load_binding(owned.parents[2])
                owner = dict(queue_id=source_binding['queue_id'], job_id=owned.parent.name)
            receipt = export_document(result, Path(binding['config']['output_root']), library_id=binding['library_id'],
                document_id=item['document_id'], relative_path=item['relative_path'], generation=binding['generation'],
                source_sha256=prepared['fingerprint'], source_owner=owner,
                naming=binding.get('naming','legacy'),naming_date=binding.get('naming_date'),
                collision_suffix=binding.get('naming_collisions',{}).get(item['document_id'],''),
                output_layout=binding.get('output_layout','notes'),note_names=queue_note_names(queue,db,binding))
            if stop(): raise Cancelled('LIBRARY_FILE_CANCELLED')
            receipt = {key: value for key, value in receipt.items() if key != 'recovered'}
            if prepared['reused']:
                with lib.database(manager.db_path(binding['library_id'])) as catalog:
                    previous=catalog.execute('SELECT export_json FROM documents WHERE id=?',(item['document_id'],)).fetchone()
                marker=json.loads(previous[0] or '{}').get('_publication_recovery') if previous else None
                if marker:
                    from .library_publication_recovery import verify_receipt
                    receipt['_publication_recovery']=marker
                    verify_receipt(manager,receipt)
            receipt.update(status='exported', generation=binding['generation'])
            pin = dict(receipt=lib.library_receipt.pack(receipt), run_path=str(result), profile_key=prepared['conversion'], queue_id=binding['queue_id'], document_id=item['document_id'])
            folder = core.safe_path(queue / 'export-pins', queue)
            folder.mkdir(exist_ok=True, mode=0o700)
            path = core.safe_path(folder / (job['id'] + '.json'), queue)
            if path.exists():
                if json.loads(path.read_text()) != pin: raise ValueError('LIBRARY_EXPORT_PIN_CHANGED')
            else: core.write_new(path, pin)
            receipt['_library_pin_sha256'] = core.digest(path)
            quality = prepared['manifest']['quality']['status']
            with db:
                # Serialize accepted skip/cancel versus success: requests arriving
                # after this writer lock observe completed state and are rejected.
                db.execute('BEGIN IMMEDIATE')
                if stop(): raise Cancelled('LIBRARY_FILE_CANCELLED')
                from .library_limits import verify_monitor_health
                verify_monitor_health()
                if attempt_id:
                    db.execute("UPDATE attempts SET state='completed',error=NULL,ended_at=? WHERE id=?", (batch.now(), attempt_id))
                db.execute('UPDATE jobs SET state=?,quality=?,error=NULL WHERE id=?', ('reused' if prepared['reused'] else 'completed', quality, job['id']))
                failures.finish_target(db, request, job['id'], attempt_id, 'completed')
                db.execute('''UPDATE library_items SET export_json=?,run_path=?,source_hash=?,profile_key=?,manifest_sha256=? WHERE job_id=?''',
                    (lib.library_receipt.dumps(receipt), str(result), prepared['fingerprint'], prepared['conversion'], core.digest(result / 'results/manifest.json'), job['id']))
            with lib.database(manager.db_path(binding['library_id'])) as catalog:
                catalog.execute('''UPDATE documents SET source_hash=?,profile_key=?,run_path=?,queue_id=?,job_id=?,export_json=? WHERE id=?''',
                    (prepared['fingerprint'], prepared['conversion'], str(result), binding['queue_id'], job['id'], lib.library_receipt.dumps(receipt), item['document_id']))
            print(json.dumps({'item': job['id'], 'state': 'reused' if prepared['reused'] else 'completed', 'quality': quality}), flush=True)
    finally:
        if publishing is not None: publishing.pop(job['id'], None)


def _failure(manager, binding, queue, db, prepared, request, cancelled, exc):
    job, attempt_id = prepared['job'], prepared['attempt_id']
    integrity = ('LIBRARY_RESULT_CHANGED', 'LIBRARY_RUN_OWNER_MISMATCH', 'LIBRARY_RUN_PROFILE_MISMATCH', 'LIBRARY_ROOT_CHANGED',
        'LIBRARY_OWNER_CHANGED', 'SOURCE_CHANGED_DURING_HASH', 'SOURCE_CHANGED_AFTER_RUN', 'LIBRARY_OUTPUT_CHANGED',
        'LIBRARY_STAGING_SHA_MISMATCH', 'LIBRARY_PUBLISHED_SHA_MISMATCH', 'COMPLETION_VERIFICATION_FAILED',
        'CONVERSION_PROFILE_CHANGED', 'LIBRARY_RECOVERY_RECEIPT_INVALID', 'LIBRARY_RECOVERY_RECEIPT_CHANGED',
        'LIBRARY_SOURCE_SHA_MISMATCH', 'LIBRARY_EXPORT_OWNER_MISMATCH', 'LIBRARY_EXPORT_PIN_CHANGED', 'INPUT_CHANGED', 'SOURCE_CHANGED_BEFORE_RUN',
        'SOURCE_COPY_MISMATCH', 'PDF_CHUNK_INSPECTION_PIN_CHANGED', 'PDF_CHUNK_SOURCE_CHANGED',
        'PDF_CHUNK_COPY_CHANGED', 'PDF_CHUNK_LEDGER_CHANGED', 'PDF_CHUNK_COMPLETED_CHANGED',
        'PDF_CHUNK_CHILD_CHANGED', 'PDF_CHUNK_EVIDENCE_CHANGED', 'PDF_CHUNK_EVIDENCE_OWNER_INVALID',
        'PDF_CHUNK_INPUT_OWNER_INVALID', 'PDF_CHUNK_ASSET_MAP_CHANGED', 'PDF_CHUNK_OUTPUT_SYMLINK',
        'PDF_SOURCE_TEXT_REFERENCE_CHANGED', 'PDF_SOURCE_PAGE_COUNT_CHANGED',
        'SOURCE_IMAGE_ORIGINAL_CONTAINER_CHANGED')
    library_integrity = str(exc).startswith('LIBRARY_') and str(exc) not in ('LIBRARY_OUTPUT_PACKAGE_LIMIT', 'LIBRARY_OUTPUT_METADATA_LIMIT', 'LIBRARY_VERSION_LIMIT', 'LIBRARY_SOURCE_SIZE_LIMIT', 'LIBRARY_FILE_TIMEOUT', 'LIBRARY_FILE_CANCELLED',
        'LIBRARY_OUTPUT_PAGE_LIMIT', 'LIBRARY_OUTPUT_PART_LIMIT', 'LIBRARY_OUTPUT_PART_UNSUPPORTED')
    bundle_integrity = str(exc).startswith('BUNDLE_RESULT_') or str(exc) in ('BUNDLE_REQUIRED_FILE_MISSING', 'BUNDLE_REFERENCED_ASSET_MISSING', 'BUNDLE_COMPARISON_PATH_COLLISION')
    if str(exc).startswith(('LIBRARY_FAILURE_', 'LIBRARY_RETRY_')):
        with db: db.execute("UPDATE jobs SET state='failure_blocked',quality=NULL,error=? WHERE id=?", (batch.safe_error(exc), job['id']))
        raise exc
    if (isinstance(exc, sqlite3.Error) or isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EDQUOT, errno.EIO, errno.EROFS)
            or str(exc).startswith('PROCESS_') or str(exc) in integrity or library_integrity or bundle_integrity): raise exc
    skip = bool(attempt_id and batch._skip_requested(db, attempt_id) and not cancelled())
    state = 'skipped' if skip else 'cancelled' if isinstance(exc, (Cancelled, KeyboardInterrupt)) else 'failed' if attempt_id else 'failure_blocked'
    error, ended, proof = batch.safe_error(exc), batch.now(), None
    if state == 'failed' and attempt_id:
        attempt = db.execute('SELECT * FROM attempts WHERE id=?', (attempt_id,)).fetchone()
        proof = failures.write_proof(queue, attempt, error, ended)
    with db:
        db.execute('UPDATE jobs SET state=?,quality=NULL,error=? WHERE id=?', (state, error, job['id']))
        if attempt_id: db.execute('UPDATE attempts SET state=?,error=?,ended_at=? WHERE id=?', (state, error, ended, attempt_id))
        failures.finish_target(db, request, job['id'], attempt_id, state)
        if attempt_id and batch._skip_requested(db, attempt_id):
            db.execute('UPDATE skip_requests SET state=? WHERE attempt_id=?', ('cleanup_confirmed' if state == 'skipped' else 'cancel_won' if state == 'cancelled' else 'failed', attempt_id))
    if proof:
        reference = failures.index_proof(manager, binding['library_id'], queue, proof)
        with db: db.execute('INSERT OR REPLACE INTO prior_failures VALUES(?,?)', (job['id'], json.dumps(reference)))
    print(json.dumps({'item': job['id'], 'state': state, 'error': error}), flush=True)
    if state=='cancelled':
        # A converter cancellation is a queue cancellation unless the durable
        # skip request selected just this document. Retain unstarted retry pins.
        cancelled.requested=True


def _remote_error(message):
    _, kind, error, number = message
    if kind in ('Cancelled', 'KeyboardInterrupt'): return Cancelled(error)
    if kind == 'TimeoutError': return TimeoutError(error)
    if kind == 'MemoryBudgetExceeded': return limits.MemoryBudgetExceeded(error)
    if number is not None: return OSError(number, error)
    return RuntimeError(error)


def _close_children(children):
    for entry in children.values(): _request_stop(entry['stop'])
    for entry in children.values():
        child = entry['process']
        # SIGTERM is handled as a cooperative stop by this owned child. Its
        # existing converter guardian performs cleanup; no SIGKILL is used.
        child.join(3)
        if child.is_alive(): child.terminate(); child.join(10)
        entry['connection'].close()
        if child.is_alive(): raise RuntimeError('PROCESS_LIBRARY_CHILD_STOP_PENDING')
    # Complete owned child cleanup before touching a possibly dead monitor.
    for entry in children.values():limits.unregister_document(entry['process'].pid)


def run(queue, timeout=300, stopped=None, retry_request=None, *, start_token=None):
    queue = Path(queue)
    binding = lib.load_binding(queue)
    parallelism = PARALLELISM if binding['mode']=='parallel' else 1
    manager = lib.Libraries(binding['state_root'])
    context = multiprocessing.get_context('spawn')
    children = {}
    publishing = {}
    cancelled = _CancellationState(lambda: False)
    with _signal_stop(cancelled), batch.worker_lock(queue) as lock_fd, lib.database(queue / 'queue.sqlite', timeout=1) as db, lib.owned_power(queue) as power, _watch_cancel(queue, children, cancelled, publishing), _isolated_native_inspections(queue,timeout,lock_fd,cancelled):
        from .library_plan import verify_schedule, next_job, cursor
        ordered = verify_schedule(queue, binding, db)
        with db:
            if start_token is not None:
                updated=db.execute("UPDATE control SET state='running' WHERE id=1 AND state='starting' AND token=?",(start_token,))
                if updated.rowcount!=1:raise ValueError('LIBRARY_START_OWNER_CHANGED')
            else:
                db.execute("UPDATE control SET state='running',token=?,cancel_requested=0 WHERE id=1", (uuid.uuid4().hex,))
        cancelled.check = lambda: bool((stopped and stopped())
            or db.execute('SELECT cancel_requested FROM control WHERE id=1').fetchone()[0])
        cancelled.ready = True
        request = failures.active_retry(queue, db, retry_request)
        _recover(manager, binding, queue, db, cancelled)
        core.write_new(core.allocate_run(queue / 'power') / 'assertion.json', dict(power))
        last, exhausted = (0 if ordered else ''), False
        try:
            while not exhausted or children:
                if cancelled():
                    exhausted = True
                    for entry in children.values(): _request_stop(entry['stop'])
                while not exhausted and len(children) < parallelism:
                    # A cancellation arriving after defer/reuse must leave
                    # untouched documents waiting, including single-slot mode.
                    if cancelled():
                        exhausted=True
                        for entry in children.values():_request_stop(entry['stop'])
                        break
                    job = next_job(db, last, ordered)
                    if not job: exhausted = True; break
                    # A blocked candidate keeps its cursor and attempt intact;
                    # poll the owned children before reconsidering this job.
                    if not _start_allowed(job, children): break
                    last = cursor(job, ordered)
                    prepared = _prepare(manager, binding, queue, db, job, request, cancelled, timeout, cancelled.signal_check)
                    if not prepared: continue
                    if 'run' in prepared:
                        try: _publish(manager, binding, queue, db, prepared, request, cancelled, timeout, cancelled.signal_check, publishing=publishing)
                        except (Exception, KeyboardInterrupt) as exc: _failure(manager, binding, queue, db, prepared, request, cancelled, exc)
                        if binding['mode']=='balanced':time.sleep(.05)
                        continue
                    prepared['lightweight'] = _lightweight_source(prepared['source'], prepared['profile'])
                    parent, child = context.Pipe()
                    stop = context.RawValue('b', 0)
                    prepared.update(engine_registry=str(tools.REGISTRY), state_project_root=str(core.STATE_PROJECT_ROOT) if getattr(core, 'STATE_PROJECT_ROOT', None) else None,
                                    document_memory_budget_bytes=limits.DOCUMENT_RSS_BUDGET_BYTES)
                    process = context.Process(target=_child, args=(child, stop, prepared, timeout, DupFd(lock_fd), os.getpid(), child_converter), name='omniforge-document-' + job['id'])
                    process.start()
                    child.close()
                    children[job['id']] = dict(process=process, connection=parent, stop=stop, prepared=prepared)
                    limits.register_document(process.pid,prepared['document_memory_budget_bytes'])
                    print(json.dumps({'item': job['id'], 'state': 'running', 'attempt': prepared['attempt_id'], 'child_pid': process.pid, 'parallelism': parallelism,
                                      'scheduler_class': 'light' if prepared['lightweight'] else 'heavy', 'heavy_parallelism': 1}), flush=True)
                for identifier, entry in list(children.items()):
                    pipe, process, prepared = entry['connection'], entry['process'], entry['prepared']
                    if batch._skip_requested(db, prepared['attempt_id']): _request_stop(entry['stop'])
                    elapsed=time.monotonic()-prepared['started_monotonic']
                    if elapsed>=timeout:
                        if 'parent_timeout_started' not in entry:
                            entry['parent_timeout_started']=time.monotonic()
                            _request_stop(entry['stop'])
                        cleanup_elapsed=time.monotonic()-entry['parent_timeout_started']
                        # The parent clock remains responsive when a native C
                        # call delays the child's Python signal handlers. TERM
                        # is cooperative in this exact owned child; no other
                        # process or guardian is selected or force-stopped.
                        if cleanup_elapsed>=min(1.0,PARENT_TIMEOUT_CLEANUP_SECONDS/2) and not entry.get('timeout_term_sent'):
                            if process.is_alive():process.terminate()
                            entry['timeout_term_sent']=True
                        if cleanup_elapsed>=PARENT_TIMEOUT_CLEANUP_SECONDS:
                            if process.is_alive():process.kill()
                            process.join(PARENT_TIMEOUT_JOIN_SECONDS)
                            # Joining our document child also prevents the MP
                            # atexit hook from blocking indefinitely. A killed
                            # owner is not a converter/guardian cleanup ACK:
                            # stop the whole queue and preserve its evidence.
                            raise RuntimeError('PROCESS_LIBRARY_FILE_TIMEOUT_CLEANUP_UNCONFIRMED')
                    if not pipe.poll(.01):
                        if not process.is_alive():
                            raise RuntimeError('PROCESS_LIBRARY_FILE_TIMEOUT_CLEANUP_UNCONFIRMED' if 'parent_timeout_started' in entry else 'PROCESS_LIBRARY_CHILD_EXIT')
                        continue
                    try: message = pipe.recv()
                    except EOFError:
                        raise RuntimeError('PROCESS_LIBRARY_FILE_TIMEOUT_CLEANUP_UNCONFIRMED' if 'parent_timeout_started' in entry else 'PROCESS_LIBRARY_CHILD_EXIT') from None
                    if message[0] == 'started':
                        _, result, record = message
                        if record['conversion_key'] != prepared['conversion']: raise RuntimeError('CONVERSION_PROFILE_CHANGED')
                        failures.run_started(queue, prepared['attempt_id'], Path(result), record)
                        with db: db.execute('UPDATE attempts SET run_path=? WHERE id=?', (result, prepared['attempt_id']))
                        try: pipe.send('owned')
                        except (BrokenPipeError, EOFError):
                            # A per-file deadline may expire while its sibling
                            # publishes. Consume its queued terminal error on
                            # the next pass, retaining the started-run owner.
                            if not pipe.poll(.05): raise RuntimeError('PROCESS_LIBRARY_CHILD_EXIT') from None
                        continue
                    process.join(3)
                    if process.is_alive(): raise RuntimeError('PROCESS_LIBRARY_CHILD_STOP_PENDING')
                    limits.unregister_document(process.pid)
                    try:
                        if message[0] == 'completed':
                            if 'parent_timeout_started' in entry and not cancelled() and not batch._skip_requested(db,prepared['attempt_id']):
                                raise TimeoutError('LIBRARY_FILE_TIMEOUT')
                            prepared.update(run=message[1], manifest=message[2])
                            _publish(manager, binding, queue, db, prepared, request, cancelled, timeout, cancelled.signal_check, entry['stop'], publishing)
                        elif message[0] == 'error':
                            error=_remote_error(message)
                            if isinstance(error,Cancelled) and 'parent_timeout_started' in entry and not cancelled() and not batch._skip_requested(db,prepared['attempt_id']):
                                raise TimeoutError('LIBRARY_FILE_TIMEOUT')
                            raise error
                        else: raise RuntimeError('PROCESS_LIBRARY_CHILD_PROTOCOL_INVALID')
                    except (Exception, KeyboardInterrupt) as exc:
                        _failure(manager, binding, queue, db, prepared, request, cancelled, exc)
                    finally:
                        pipe.close()
                        del children[identifier]
                    if binding['mode']=='balanced':time.sleep(.05)
                if children: time.sleep(.02)
            with db:
                failures.finish_request(db, request)
                # Serialize terminal state with request_cancel: an accepted request
                # between the last poll and this write must still win.
                db.execute("UPDATE control SET state=CASE WHEN cancel_requested=1 OR ? THEN 'cancelled' ELSE 'finished' END WHERE id=1", (bool(cancelled()),))
        except BaseException:
            with db: db.execute("UPDATE control SET state='stopped' WHERE id=1")
            raise
        finally:
            if any('parent_timeout_started' in entry for entry in children.values()):
                # A protective timeout can leave a second light-slot child in
                # native code too. Bound cleanup for every exact owned child,
                # so none can hold the multiprocessing atexit hook forever.
                for entry in children.values():
                    _request_stop(entry['stop'])
                    if entry['process'].is_alive():entry['process'].terminate()
                cleanup_deadline=time.monotonic()+PARENT_TIMEOUT_CLEANUP_SECONDS
                for entry in children.values():
                    entry['process'].join(max(0,cleanup_deadline-time.monotonic()))
                for entry in children.values():
                    if entry['process'].is_alive():entry['process'].kill()
                for entry in children.values():
                    entry['process'].join(PARENT_TIMEOUT_JOIN_SECONDS)
            _close_children(children)
    return manager.status(queue)
