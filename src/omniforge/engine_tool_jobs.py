"""Immutable, locally supervised engine tools; candidate creation is not quality approval."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import time

from . import engine_approvals

OPERATIONS = {'hancom-new', 'hancom-copy', 'engine-group', 'alternate-pptx', 'pdf-ocr', 'pdf-preview'}
MAX_ARTIFACT_BYTES = 64 * 1024**2
MAX_ARTIFACT_FILES = 12000
# The engines these jobs drive, with the version the app ships. Any approved version of them may run.
VERIFIED_VERSIONS = dict(engine_approvals.BUNDLED_VERSIONS)


def _read(path, limit=12 * 1024**2):
    from . import convert as core
    path = core.safe_path(Path(path), Path(path).parent)
    if not path.is_file() or path.stat().st_size > limit:
        raise ValueError('ENGINE_TOOL_RECORD_INVALID')
    return json.loads(path.read_text(encoding='utf-8'))


def _hash_json(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _remaining_timeout(timeout, started):
    remaining = timeout - (time.monotonic() - started)
    if remaining <= 0: raise ValueError('FILE_TIME_LIMIT_EXCEEDED')
    return remaining


def _profile(engine):
    from . import convert as core, tools
    code = Path(__file__).parent
    if engine == 'local-pdf-preview':
        import importlib.metadata
        distribution=importlib.metadata.distribution('PyMuPDF')
        native={str(p):core.digest(distribution.locate_file(p)) for p in distribution.files or []
                if str(p).startswith('pymupdf/') and Path(str(p)).suffix in {'.so','.dylib','.pyd'}}
        if not native:raise ValueError('PDF_PREVIEW_RUNTIME_UNVERIFIED')
        runtime={'version':distribution.version,'native_sha256':native,'python_sha256':core.digest(Path(sys.executable))}
        return {'engine':engine,'runtime_receipt_sha256':_hash_json(runtime),
                'implementation':{name:core.digest(code/name) for name in
                    ('engine_tool_jobs.py','pdf_ocr.py','pdf_ocr_worker.py','process.py','library_limits.py')}}
    if engine == 'local-tesseract':
        from .png_ocr import probe_engine
        receipt = probe_engine()
        if receipt.get('available') is not True: raise ValueError('LOCAL_OCR_UNAVAILABLE')
        return {'engine': engine, 'runtime_receipt_sha256': _hash_json(receipt),
                'executable_sha256': core.digest(Path(receipt['executable'])),
                'implementation': {name: core.digest(code / name) for name in
                    ('engine_tool_jobs.py', 'pdf_ocr.py', 'pdf_ocr_worker.py', 'png_ocr.py')}}
    receipt = tools.selected_odl() if engine == 'opendataloader-pdf' else tools.active(engine)
    if not receipt: raise ValueError('ENGINE_UNAVAILABLE')
    if engine not in VERIFIED_VERSIONS or not engine_approvals.approved(engine, receipt.get('version')):
        raise ValueError('ENGINE_TOOL_API_NOT_VERIFIED')
    names = ('engine_tool_jobs.py', 'odl_batch.py', 'odl_batch_worker.py') if engine == 'opendataloader-pdf' else (
        'engine_tool_jobs.py', 'engine_extensions.py', 'own_engine_worker.py', 'kordoc_worker.mjs')
    return {'engine': engine, 'runtime_receipt_sha256': _hash_json(receipt),
            'implementation': {name: core.digest(code / name) for name in names}}


def _history_paths(root, queue_id, job_id, offset, limit, source_sha256):
    if (type(offset) is not int or not 0 <= offset <= 1000 or type(limit) is not int or not 1 <= limit <= 100 or
            any(value is not None and (not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', value))
                for value in (queue_id, job_id)) or source_sha256 is not None and
            (not isinstance(source_sha256, str) or not re.fullmatch(r'[a-f0-9]{64}', source_sha256))):
        raise ValueError('ENGINE_TOOL_HISTORY_ARGUMENT_INVALID')
    paths = []
    for index, path in enumerate(Path(root).iterdir()):
        if index >= 1000: raise ValueError('ENGINE_TOOL_HISTORY_RESOURCE_LIMIT')
        if path.is_dir() and not path.is_symlink() and re.fullmatch(r'[A-Za-z0-9_-]{8,80}', path.name) and (path / 'request.json').is_file():
            paths.append(path)
    return sorted(paths, key=lambda path: (path.stat().st_mtime_ns, path.name), reverse=True)


def _history_state(path, locked):
    if locked: return {'state': 'running', 'worker_active': True}
    folders = sorted((path / 'invocations').glob('run-*'))
    if len(folders) > 1000: raise ValueError('ENGINE_TOOL_HISTORY_RESOURCE_LIMIT')
    if not folders: return {'state': 'ready', 'worker_active': False}
    last = folders[-1]; finish = last / 'finished.json'; supervision = last / 'supervised.json'
    value = _read(finish, 1024**2) if finish.is_file() else {'state': 'interrupted'}
    if value.get('state') not in {'ready', 'running', 'completed', 'partial', 'failed', 'interrupted'}:
        raise ValueError('ENGINE_TOOL_HISTORY_RECORD_INVALID')
    reason = value.get('reason')
    if reason is not None and (not isinstance(reason, str) or not re.fullmatch(r'[A-Z][A-Z0-9_]{0,119}', reason)):
        reason = 'ENGINE_TOOL_WORKER_FAILED'
    cleanup = supervision.is_file() and _read(supervision, 1024).get('cleanup_confirmed') is True
    return {'state': value.get('state') if cleanup else 'failed', 'worker_active': False,
            'cleanup_confirmed': cleanup,
            'reason': reason if cleanup else 'PROCESS_GUARDIAN_CLEANUP_UNCONFIRMED'}


def _artifacts(root):
    from . import convert as core
    root = Path(root); rows = []; total = 0; visited = 0
    for path in root.rglob('*'):
        visited += 1
        if visited > MAX_ARTIFACT_FILES: raise ValueError('ENGINE_TOOL_ARTIFACT_RESOURCE_LIMIT')
        if path.is_symlink():
            raise ValueError('ENGINE_TOOL_ARTIFACT_SYMLINK')
        if not path.is_file():
            continue
        core.safe_path(path, root)
        size = path.stat().st_size; total += size
        if total > MAX_ARTIFACT_BYTES or len(rows) >= MAX_ARTIFACT_FILES:
            raise ValueError('ENGINE_TOOL_ARTIFACT_RESOURCE_LIMIT')
        rows.append({'path': path.relative_to(root).as_posix(), 'bytes': size, 'sha256': core.digest(path)})
    if not rows:
        raise ValueError('ENGINE_TOOL_ARTIFACT_EMPTY')
    return sorted(rows, key=lambda row: row['path'])


def _verify_item(path, request_hash, source_hash):
    path = Path(path); record = _read(path / 'completed.json', 1024**2)
    if (record.get('request_sha256') != request_hash or record.get('source_sha256') != source_hash or
            record.get('quality_status') != 'needs_review' or record.get('meaning_verified') is not False):
        raise ValueError('ENGINE_TOOL_CANDIDATE_CHANGED')
    if _artifacts(path / 'payload') != record['artifacts']:
        raise ValueError('ENGINE_TOOL_CANDIDATE_CHANGED')
    return record


def _source_proof(request):
    from . import convert as core
    for row in request['sources']:
        original = core.safe_path(Path(row['original']), Path(request['source_root']))
        snapshot = core.safe_path(Path(row['snapshot']), Path(request['request_root']))
        if (not original.is_file() or not snapshot.is_file() or original.stat().st_size > 256 * 1024**2 or
                snapshot.stat().st_size > 256 * 1024**2 or
                core.digest(original) != row['sha256'] or core.digest(snapshot) != row['sha256']):
            raise ValueError('ENGINE_TOOL_SOURCE_CHANGED')


class Jobs:
    def __init__(self, root, manager):
        from . import convert as core
        self.root = Path(root); self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        core.safe_path(self.root, core.PROJECT)
        self.manager = manager; self.workers = {}; self.lock = threading.RLock()

    def _request(self, request_id):
        from . import convert as core
        if not isinstance(request_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}', request_id):
            raise ValueError('ENGINE_TOOL_REQUEST_INVALID')
        path = core.safe_path(self.root / request_id, self.root)
        if not (path / 'request.json').is_file():
            raise ValueError('ENGINE_TOOL_REQUEST_UNKNOWN')
        request = _read(path / 'request.json')
        if _read(path / 'request-pin.json', 1024).get('sha256') != core.digest(path / 'request.json'):
            raise ValueError('ENGINE_TOOL_REQUEST_CHANGED')
        return path, request

    def _locked(self, path):
        lock = Path(path) / 'worker.lock'
        if not lock.exists():
            return False
        fd = os.open(lock, os.O_RDWR | os.O_NOFOLLOW)
        try:
            try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError: return True
            return False
        finally: os.close(fd)

    def prepare(self, request_id, operation, *, server_resolved_sources=None, source_root=None,
                markdown=None, engine=None, selected_pages=None):
        from . import convert as core
        from .engine_extensions import detect_format
        sources = server_resolved_sources or []
        if operation not in OPERATIONS or not isinstance(request_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}', request_id):
            raise ValueError('ENGINE_TOOL_REQUEST_INVALID')
        if not isinstance(sources, list) or len(sources) > 8:
            raise ValueError('ENGINE_TOOL_SOURCE_LIMIT')
        if operation == 'hancom-new' and sources or operation in {'hancom-copy', 'alternate-pptx', 'pdf-ocr', 'pdf-preview'} and len(sources) != 1:
            raise ValueError('ENGINE_TOOL_SOURCE_COUNT_INVALID')
        if operation == 'engine-group' and not sources:
            raise ValueError('ENGINE_TOOL_SOURCE_COUNT_INVALID')
        if operation.startswith('hancom'):
            if not isinstance(markdown, str) or len(markdown.encode()) > 8 * 1024**2:
                raise ValueError('HANCOM_MARKDOWN_RESOURCE_LIMIT')
            engine = 'kordoc'
        elif markdown is not None:
            raise ValueError('ENGINE_TOOL_MARKDOWN_INVALID')
        if operation == 'alternate-pptx': engine = 'kordoc'
        if operation in {'pdf-ocr','pdf-preview'}:
            engine = 'local-tesseract' if operation=='pdf-ocr' else 'local-pdf-preview'
            max_selected=12 if operation=='pdf-ocr' else 3
            if (not isinstance(selected_pages, list) or not 1 <= len(selected_pages) <= max_selected or
                    any(type(page) is not int or not 1 <= page <= 8192 for page in selected_pages) or
                    len(set(selected_pages)) != len(selected_pages)):
                raise ValueError('PDF_OCR_SELECTED_PAGES_INVALID' if operation=='pdf-ocr' else 'PDF_PREVIEW_SELECTED_PAGES_INVALID')
            selected_pages = sorted(selected_pages)
        elif selected_pages is not None: raise ValueError('ENGINE_TOOL_SELECTED_PAGES_INVALID')
        if engine not in ({'local-tesseract'} if operation == 'pdf-ocr' else {'local-pdf-preview'} if operation=='pdf-preview' else {'kordoc', 'anydoc', 'opendataloader-pdf'}):
            raise ValueError('ENGINE_EXTENSION_ENGINE_UNSUPPORTED')
        resolved = []; total = 0
        for index, item in enumerate(sources):
            if not isinstance(item, dict) or not isinstance(item.get('path'), (str, Path)) or not source_root:
                raise ValueError('ENGINE_TOOL_SERVER_SOURCE_REQUIRED')
            path = core.safe_path(Path(item['path']), Path(source_root))
            if not path.is_file(): raise ValueError('ENGINE_TOOL_SOURCE_INVALID')
            total += path.stat().st_size
            if total > 256 * 1024**2: raise ValueError('ENGINE_TOOL_SOURCE_LIMIT')
            sha = core.digest(path)
            if item.get('sha256') != sha: raise ValueError('ENGINE_TOOL_SOURCE_CHANGED')
            kind = detect_format(path)
            if operation == 'hancom-copy' and kind != 'hwpx':
                raise ValueError('HANCOM_PATCH_FORMAT_UNSUPPORTED')
            if operation == 'alternate-pptx' and kind != 'pptx':
                raise ValueError('ENGINE_TOOL_PPTX_REQUIRED')
            if operation in {'pdf-ocr','pdf-preview'} and kind != 'pdf': raise ValueError('ENGINE_TOOL_PDF_REQUIRED')
            if operation == 'engine-group' and (engine == 'kordoc' and kind not in {'hwp', 'hwpx', 'hwp3'} or
                engine == 'anydoc' and kind not in {'rtf', 'odt', 'ods', 'odp', 'epub', 'csv', 'doc', 'docx', 'ppt', 'pptx', 'xlsx'} or
                engine == 'opendataloader-pdf' and kind != 'pdf'):
                raise ValueError('ENGINE_EXTENSION_FORMAT_UNSUPPORTED')
            metadata = {key: item[key] for key in ('queue_id', 'library_id', 'generation', 'document_id', 'job_id') if key in item}
            resolved.append({'id': index, 'original': str(path), 'sha256': sha, 'format': kind,
                             'suffix': path.suffix.lower(), 'server_metadata': metadata})
        profile = _profile(engine)
        identity = {'operation': operation, 'engine': engine, 'sources': resolved,
                    'source_root': str(Path(source_root).absolute()) if source_root else None,
                    'markdown_sha256': hashlib.sha256(markdown.encode()).hexdigest() if markdown is not None else None,
                    'selected_pages': selected_pages,
                    'profile': profile}
        with self.lock:
            path = core.safe_path(self.root / request_id, self.root)
            if path.exists():
                _, existing = self._request(request_id)
                if existing['identity'] != identity:
                    raise ValueError('ENGINE_TOOL_IDEMPOTENCY_CONFLICT')
                return self.status(request_id)
            path.mkdir(mode=0o700); (path / 'input').mkdir(mode=0o700)
            rows = []
            for row in resolved:
                snapshot = path / 'input' / ('source-' + str(row['id']).zfill(3) + row['suffix'])
                core.copy_source(Path(row['original']), snapshot)
                if core.digest(snapshot) != row['sha256'] or core.digest(Path(row['original'])) != row['sha256']:
                    raise ValueError('ENGINE_TOOL_SOURCE_CHANGED')
                rows.append({**row, 'snapshot': str(snapshot)})
            if markdown is not None: core.write_new(path / 'input' / 'edited.md', markdown)
            request = {'schema': 'omniforge.engine-tool-request.v1', 'identity': identity,
                'operation': operation, 'engine': engine, 'sources': rows,
                'source_root': identity['source_root'], 'request_root': str(path),
                'state_project_root': str(getattr(core, 'STATE_PROJECT_ROOT', core.PROJECT)), 'profile': profile,
                'created_ns': time.time_ns()}
            request['selected_pages'] = selected_pages
            core.write_new(path / 'request.json', request)
            core.write_new(path / 'request-pin.json', {'sha256': core.digest(path / 'request.json')})
        return self.status(request_id)

    def _candidates(self, path, request):
        from . import convert as core
        request_hash = core.digest(path / 'request.json'); selected = {}; invalid = []
        hashes = {row['id']: row['sha256'] for row in request['sources']} or {0: None}
        items = sorted((path / 'invocations').glob('run-*/candidates/item-*'))
        if len(items) > 8000: raise ValueError('ENGINE_TOOL_HISTORY_RESOURCE_LIMIT')
        for item in items:
            if not (item / 'completed.json').is_file(): continue
            try:
                value = _read(item / 'completed.json', 1024**2); item_id = value['item_id']
                if item_id not in hashes: raise ValueError('ENGINE_TOOL_CANDIDATE_CHANGED')
                value = _verify_item(item, request_hash, hashes[item_id])
                selected.setdefault(item_id, {**value, 'candidate_id': item.relative_to(path).as_posix()})
            except (OSError, ValueError, KeyError, TypeError):
                invalid.append(item.relative_to(path).as_posix())
        return selected, invalid

    def history(self, queue_id=None, job_id=None, offset=0, limit=100, source_sha256=None):
        from . import convert as core
        paths = _history_paths(self.root, queue_id, job_id, offset, limit, source_sha256); rows = []
        for path in paths:
            try:
                _, request = self._request(path.name)
                owners = [{**{key: row['server_metadata'][key] for key in ('queue_id', 'job_id', 'document_id', 'library_id', 'generation')
                              if key in row.get('server_metadata', {})}, 'source_sha256': row['sha256']} for row in request['sources']]
                if any(value is not None for value in (queue_id, job_id, source_sha256)) and not any(
                    (queue_id is None or owner.get('queue_id') == queue_id) and
                    (job_id is None or owner.get('job_id') == job_id) and
                    (source_sha256 is None or owner['source_sha256'] == source_sha256) for owner in owners): continue
                implementation_current = all((Path(__file__).parent / name).is_file() and
                    core.digest(Path(__file__).parent / name) == pin for name, pin in request['profile']['implementation'].items())
                with self.lock: worker = self.workers.get(path.name)
                active = self._locked(path) or bool(worker and worker['thread'].is_alive())
                rows.append({'request_id': path.name, 'operation': request['operation'], 'engine': request['engine'],
                    'created_ns': request.get('created_ns', path.stat().st_mtime_ns), 'owners': owners,
                    'available': True, 'retained': True, 'resume_eligible': implementation_current,
                    'resume_reason': None if implementation_current else 'ENGINE_TOOL_PROFILE_CHANGED',
                    **_history_state(path, active)})
            except (OSError, ValueError, KeyError, TypeError):
                if any(value is not None for value in (queue_id, job_id, source_sha256)): continue
                rows.append({'request_id': path.name, 'state': 'unavailable', 'available': False, 'retained': True,
                    'reason': 'ENGINE_TOOL_REQUEST_PROOF_UNAVAILABLE', 'created_ns': path.stat().st_mtime_ns, 'owners': []})
        rows.sort(key=lambda row: (row['created_ns'], row['request_id']), reverse=True)
        return {'total': len(rows), 'offset': offset, 'limit': limit, 'requests': rows[offset:offset + limit]}

    def requests(self, **kwargs):
        return self.history(**kwargs)

    def status(self, request_id):
        path, request = self._request(request_id)
        with self.lock: worker = self.workers.get(request_id)
        locked = self._locked(path); active = bool(locked or worker and worker['thread'].is_alive())
        invocations = sorted((path / 'invocations').glob('run-*'))
        if len(invocations) > 1000: raise ValueError('ENGINE_TOOL_HISTORY_RESOURCE_LIMIT')
        latest = invocations[-1] if invocations else None
        value = _read(latest / 'finished.json', 1024**2) if latest and (latest / 'finished.json').is_file() else {'state': 'ready'}
        if active: value = {'state': 'running'}
        elif latest:
            proof = latest / 'supervised.json'
            cleanup = proof.is_file() and _read(proof, 1024).get('cleanup_confirmed') is True
            value['cleanup_confirmed'] = cleanup
            if not cleanup: value.update(state='failed', reason='PROCESS_GUARDIAN_CLEANUP_UNCONFIRMED')
        candidates, invalid = self._candidates(path, request)
        source_current = True
        try: _source_proof(request)
        except (OSError, ValueError): source_current = False
        total = len(request['sources']) or 1
        item_outcomes = [{'item_id': index, 'state': 'candidate_created' if index in candidates else 'pending'}
                         for index in range(total)]
        for invocation in invocations:
            mapping = invocation / 'selected-items.json'
            if not mapping.is_file(): continue
            pending = _read(mapping, 1024)['pending_items']
            for child_index, item_id in enumerate(pending):
                outcome = invocation / 'engine-group' / ('item-' + str(child_index).zfill(3)) / 'payload/extension-outcome.json'
                if item_id in candidates or not outcome.is_file(): continue
                raw = _read(outcome, 1024**2)
                if raw.get('id') == child_index and raw.get('source_sha256') == request['sources'][item_id]['sha256']:
                    item_outcomes[item_id] = {'item_id': item_id,
                        'state': raw['status'] if raw.get('status') in {'failed', 'held'} else 'pending',
                        'reason': raw.get('reason') if re.fullmatch(r'[A-Z][A-Z0-9_]{0,119}', str(raw.get('reason'))) else None,
                        'error_type': raw.get('error_type') if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,79}', str(raw.get('error_type'))) else None}
        return {'request_id': request_id, 'operation': request['operation'], 'engine': request['engine'],
                **value, 'worker_active': active, 'candidates': list(candidates.values()),
                'invalid_candidates': invalid, 'total': total, 'completed_candidates': len(candidates),
                'pending_items': [index for index in range(total) if index not in candidates],
                'item_outcomes': item_outcomes,
                'quality_status': 'needs_review', 'meaning_verified': False,
                'source_current': source_current,
                'originals_overwritten': False, 'existing_results_overwritten': False}

    def start(self, request_id, timeout=360):
        from . import convert as core, tools
        from .process import run_process, Cancelled
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= 360:
            raise ValueError('ENGINE_TOOL_TIMEOUT_INVALID')
        path, request = self._request(request_id)
        _source_proof(request)
        if _profile(request['engine']) != request['profile']:
            raise ValueError('ENGINE_TOOL_PROFILE_CHANGED')
        with self.lock:
            if self.is_active(): raise ValueError('WORKER_ALREADY_ACTIVE')
            if self.status(request_id)['completed_candidates'] == (len(request['sources']) or 1):
                return self.status(request_id)
            invocation = core.allocate_run(path / 'invocations'); stop = threading.Event()
            command = [sys.executable, '-I', '-B', str(Path(__file__)), '--request', str(path),
                '--request-sha256', core.digest(path / 'request.json'), '--invocation', str(invocation),
                '--engine-registry', str(tools.REGISTRY), '--timeout', str(timeout)]
            core.write_new(invocation / 'command.json', {'command': command})
            def supervise():
                confirmed = False
                try:
                    with (invocation / 'stdout.txt').open('xb') as out, (invocation / 'stderr.txt').open('xb') as err:
                        code = run_process(command, cwd=core.PROJECT, env={'PATH': '/usr/bin:/bin', 'LANG': 'en_US.UTF-8'},
                            stdout=out, stderr=err, timeout=timeout + 30, cancelled=stop.is_set)
                    confirmed = True
                    if not (invocation / 'finished.json').exists():
                        core.write_new(invocation / 'finished.json', {'state': 'interrupted' if stop.is_set() else 'failed',
                            'reason': 'ENGINE_TOOL_WORKER_EXIT', 'exit_code': code})
                except BaseException as exc:
                    confirmed = isinstance(exc, (Cancelled, subprocess.TimeoutExpired))
                    if not (invocation / 'finished.json').exists():
                        core.write_new(invocation / 'finished.json', {'state': 'interrupted' if stop.is_set() else 'failed',
                            'reason': 'ENGINE_TOOL_SUPERVISION_FAILED'})
                finally:
                    core.write_new(invocation / 'supervised.json', {'cleanup_confirmed': confirmed})
            thread = threading.Thread(target=supervise, name='engine-tool-' + request_id, daemon=True)
            self.workers[request_id] = {'thread': thread, 'stop': stop, 'invocation': invocation}; thread.start()
        return self.status(request_id)

    def cancel(self, request_id):
        path, _ = self._request(request_id)
        with self.lock:
            worker = self.workers.get(request_id)
            if worker and worker['thread'].is_alive(): worker['stop'].set()
            elif self._locked(path): raise ValueError('ENGINE_TOOL_RESTARTED_WORKER_CANCEL_UNAVAILABLE')
        return self.status(request_id)

    def is_active(self):
        with self.lock:
            return any(worker['thread'].is_alive() for worker in self.workers.values()) or any(
                self._locked(path) for path in self.root.iterdir() if path.is_dir() and (path / 'request.json').is_file())

    def artifact(self, request_id, candidate_id, relative):
        from . import convert as core
        path, request = self._request(request_id)
        _source_proof(request)
        candidates, _ = self._candidates(path, request)
        candidate = next((value for value in candidates.values() if value['candidate_id'] == candidate_id), None)
        if candidate is None or relative not in {row['path'] for row in candidate['artifacts']}:
            raise ValueError('ENGINE_TOOL_ARTIFACT_UNKNOWN')
        return core.safe_path(path / candidate_id / 'payload' / relative, path)

    def close(self):
        with self.lock: workers = list(self.workers.values())
        for worker in workers: worker['stop'].set()
        for worker in workers: worker['thread'].join(timeout=15)
        for worker in workers:
            proof = worker['invocation'] / 'supervised.json'
            if worker['thread'].is_alive() or not proof.is_file() or _read(proof, 1024).get('cleanup_confirmed') is not True:
                raise RuntimeError('PROCESS_GUARDIAN_CLEANUP_UNCONFIRMED')
        if self.is_active(): raise RuntimeError('PROCESS_GUARDIAN_CLEANUP_UNCONFIRMED')
        return {'workers_stopped': len(workers), 'cleanup_confirmed': True}


def _publish(request, invocation, item_id, payload, metadata):
    from . import convert as core
    payload = Path(payload)
    artifact_rows = _artifacts(payload)
    candidate = invocation / 'candidates' / ('item-' + str(item_id).zfill(3))
    candidate.mkdir(parents=True, mode=0o700)
    target = candidate / 'payload'; target.mkdir(mode=0o700)
    for row in artifact_rows:
        source = core.safe_path(payload / row['path'], payload)
        destination = core.safe_path(target / row['path'], target)
        destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        core.copy_source(source, destination)
    if _artifacts(target) != artifact_rows: raise ValueError('ENGINE_TOOL_ARTIFACT_COPY_CHANGED')
    source_hash = request['sources'][item_id]['sha256'] if request['sources'] else None
    record = {'schema': 'omniforge.engine-tool-candidate.v1', 'item_id': item_id,
        'request_sha256': core.digest(Path(request['request_root']) / 'request.json'),
        'source_sha256': source_hash, 'artifacts': artifact_rows, 'engine_evidence': metadata,
        'quality_status': 'needs_review', 'meaning_verified': False,
        'source_preserved': True, 'existing_results_overwritten': False}
    core.write_new(candidate / 'completed.json', record)


def _run(request, invocation, timeout, cancelled, lock_fd):
    from . import convert as core, engine_extensions as extensions, tools
    request_path = Path(request['request_root'])
    # A record counts only when it names the engine version this run uses.
    odl_version = (tools.selected_odl() or {}).get('version') if request['engine'] == 'opendataloader-pdf' else None
    jobs = Jobs(request_path.parent, None)
    prior, invalid = jobs._candidates(request_path, request)
    if invalid: raise ValueError('ENGINE_TOOL_PRIOR_CANDIDATE_CHANGED')
    pending = [index for index in range(len(request['sources']) or 1) if index not in prior]
    core.write_new(invocation / 'selected-items.json', {'pending_items': pending})
    _source_proof(request)
    if request['operation'] == 'engine-group':
        work = invocation / 'engine-group'; raised = None
        try:
            selected_sources = [Path(request['sources'][index]['snapshot']) for index in pending]
            if request['engine'] == 'opendataloader-pdf':
                from . import odl_batch
                odl_batch.convert_group(selected_sources, work, source_root=request_path / 'input', timeout=timeout,
                    cancelled=cancelled, lock_fd=lock_fd)
            else:
                extensions.convert_group(selected_sources, work,
                    source_root=request_path / 'input', engine=request['engine'], timeout=timeout,
                    cancelled=cancelled, lock_fd=lock_fd)
        except BaseException as exc:
            from .process import Cancelled
            if not (isinstance(exc, (Cancelled, subprocess.TimeoutExpired)) or
                    isinstance(exc, TimeoutError) and str(exc) == 'LIBRARY_FILE_TIMEOUT' or
                    isinstance(exc, ValueError) and str(exc) == 'ENGINE_EXTENSION_GROUP_INTERRUPTED'):
                raise
            raised = exc
        # Per-item evidence is durable before group completion. Verify source,
        # required payload and outcome rather than inferring success from files.
        for child_index, item_id in enumerate(pending):
            child = work / ('item-' + str(child_index).zfill(3)); payload = child / 'payload'
            record = payload / 'extension-outcome.json'
            if not record.is_file(): continue
            value = _read(record, 1024**2)
            if value.get('status') != 'candidate_created': continue
            if (value.get('id') != child_index or value.get('source_sha256') != request['sources'][item_id]['sha256'] or
                    not (payload / 'source.md').is_file() or not (payload / 'source.json').is_file()):
                raise ValueError('ENGINE_TOOL_GROUP_EVIDENCE_INVALID')
            if request['engine'] == 'opendataloader-pdf':
                admission = _read(child / 'source-admission.json', 1024**2)
                if (value.get('engine') != 'opendataloader-pdf' or value.get('version') != odl_version or
                        value.get('raw_candidate') is not True or value.get('meaning_verified') is not False or
                        type(admission.get('pages')) is not int or not 0 < admission['pages'] <= 128 or
                        admission.get('route') != 'existing_opendataloader'):
                    raise ValueError('ENGINE_TOOL_ODL_ADMISSION_INVALID')
            _source_proof(request); _publish(request, invocation, item_id, payload, value)
        _source_proof(request)
        if raised: raise raised
    elif request['operation'] in {'pdf-ocr','pdf-preview'}:
        from . import pdf_ocr
        row = request['sources'][0]
        preview=request['operation']=='pdf-preview'
        create=pdf_ocr.create_preview if preview else pdf_ocr.create_candidate
        verify=pdf_ocr.verify_preview if preview else pdf_ocr.verify_candidate
        run, manifest = create(Path(row['snapshot']), invocation / ('pdf-preview-output' if preview else 'pdf-ocr-output'),
            source_root=request_path / 'input', selected_pages=request['selected_pages'], timeout=timeout,
            cancelled=cancelled, lock_fd=lock_fd)
        manifest_hash = core.digest(run / 'results/manifest.json')
        verify(run, expected_manifest_sha256=manifest_hash)
        _source_proof(request)
        _publish(request, invocation, 0, run / 'results', {
            'schema': 'omniforge.pdf-page-preview.v1' if preview else 'omniforge.pdf-ocr-candidate.v1', 'manifest_sha256': manifest_hash,
            'selected_pages': request['selected_pages'], 'scope': 'selected_pages_only',
            'original_page_count':manifest['original_page_count'],'ocr_used':not preview,
            **({'pages':_read(run/'results/preview-evidence.json')['pages'],'source_pages_pixel_verified':True} if preview else {}),
            'quality_status': 'needs_review', 'meaning_verified': False,
            'hosted_ocr': False, 'model_download': False})
    elif request['operation'] == 'alternate-pptx':
        row = request['sources'][0]
        payload, evidence = extensions.convert_payload(Path(row['snapshot']), invocation / 'engine-output',
            source_root=request_path / 'input', engine='kordoc', timeout=timeout,
            cancelled=cancelled, lock_fd=lock_fd, expected_source_hash=row['sha256'])
        _source_proof(request); _publish(request, invocation, 0, payload, evidence)
    else:
        edited = core.safe_path(request_path / 'input' / 'edited.md', request_path)
        if not edited.is_file() or edited.stat().st_size > 8 * 1024**2:
            raise ValueError('HANCOM_MARKDOWN_RESOURCE_LIMIT')
        markdown = edited.read_text(encoding='utf-8')
        if hashlib.sha256(markdown.encode()).hexdigest() != request['identity']['markdown_sha256']:
            raise ValueError('ENGINE_TOOL_MARKDOWN_CHANGED')
        original = Path(request['sources'][0]['snapshot']) if request['sources'] else None
        work = invocation / 'hancom-output'
        evidence = extensions.hancom_document(markdown, work, original=original,
            source_root=request_path / 'input', timeout=timeout, cancelled=cancelled, lock_fd=lock_fd)
        _source_proof(request)
        # Download only authoring outputs, never the original snapshot/edited input.
        payload = invocation / 'authoring-artifacts'; payload.mkdir(mode=0o700)
        for name in (evidence['file'], 'candidate-preview.md', 'candidate-structure.json', 'hancom-outcome.json', 'patch-verification.json'):
            source = core.safe_path(work / name, work)
            if source.is_file(): core.copy_source(source, payload / name)
        _publish(request, invocation, 0, payload, evidence)
    verified, invalid = jobs._candidates(request_path, request)
    if invalid: raise ValueError('ENGINE_TOOL_CANDIDATE_CHANGED')
    return {'state': 'completed' if len(verified) == (len(request['sources']) or 1) else 'partial',
            'completed_candidates': len(verified), 'pending_items': [index for index in pending if index not in verified]}


def _main():
    started = time.monotonic()
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from omniforge import convert as core, tools, batch
    from omniforge.library_limits import memory_budget, file_deadline, DOCUMENT_RSS_BUDGET_BYTES, verify_monitor_health
    from omniforge.process import offline_orchestration
    from run_omniforge import project_scope
    parser = argparse.ArgumentParser(); parser.add_argument('--request', type=Path, required=True)
    parser.add_argument('--invocation', type=Path, required=True); parser.add_argument('--engine-registry', type=Path, required=True)
    parser.add_argument('--request-sha256', required=True); parser.add_argument('--timeout', type=float, default=360)
    args = parser.parse_args(); stop = [False]
    for sig in (signal.SIGTERM, signal.SIGINT): signal.signal(sig, lambda *_: stop.__setitem__(0, True))
    try:
        record = _read(args.request / 'request.json')
        if core.digest(args.request / 'request.json') != args.request_sha256:
            raise ValueError('ENGINE_TOOL_REQUEST_CHANGED')
        tools.REGISTRY = args.engine_registry; core.load_installed_runtime()
        with project_scope(record['state_project_root']):
            core.safe_path(args.request, core.PROJECT); core.safe_path(args.invocation, args.request)
            if _profile(record['engine']) != record['profile']: raise ValueError('ENGINE_TOOL_PROFILE_CHANGED')
            with batch.worker_lock(args.request) as lock_fd, memory_budget(args.invocation / 'supervision',
                threshold=DOCUMENT_RSS_BUDGET_BYTES, sample_seconds=.1, scope='document'), \
                file_deadline(_remaining_timeout(args.timeout, started), lambda: stop[0]), offline_orchestration():
                remaining = _remaining_timeout(args.timeout, started)
                value = _run(record, args.invocation, remaining, lambda: stop[0], lock_fd)
                verify_monitor_health()
    except BaseException as exc:
        import traceback
        code = str(exc)
        value = {'state': 'interrupted' if stop[0] else 'failed',
            'reason': code if re.fullmatch('[A-Z][A-Z0-9_]*', code) else 'ENGINE_TOOL_WORKER_FAILED',
            'error_type': type(exc).__name__,
            'error_frames': [Path(frame.filename).name + ':' + str(frame.lineno)
                             for frame in traceback.extract_tb(exc.__traceback__)[-5:]]}
    core.write_new(args.invocation / 'finished.json', value)
    return 0 if value['state'] in {'completed', 'partial'} else 2


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from omniforge.engine_tool_jobs import _main as main
    raise SystemExit(main())
