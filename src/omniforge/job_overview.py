"""Read-only overview of work across tabs: resume summary, history search, time left.

Every source is the app's own private state (job databases and control files).
Nothing here starts, resumes, changes or deletes work or user files; resume
hints only name the existing API that re-checks the job before acting.
"""
from __future__ import annotations

from collections import deque
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import time

ID = re.compile(r'[a-f0-9]{32}\Z')
TABS = ('convert', 'md', 'mask', 'structure')
STATES = ('running', 'waiting_review', 'completed', 'failed', 'cancelled', 'interrupted', 'stale', 'rolled_back', 'not_started', 'unavailable')
UNFINISHED = ('running', 'waiting_review', 'interrupted', 'cancelled', 'stale', 'failed', 'not_started')
MAX_HISTORY = 2000
SAMPLE_WINDOW = 300.0
MIN_SAMPLE_SPAN = 10.0
MIN_SAMPLE_ITEMS = 3


def fail(code):
    raise ValueError('CONVENIENCE_' + code)


def _iso(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat() if timestamp else None


def _folder_times(folder):
    try:
        info = os.stat(folder, follow_symlinks=False)
    except OSError:
        return None, None
    return _iso(getattr(info, 'st_birthtime', info.st_ctime)), _iso(info.st_mtime)


def _read_only(path):
    """Open an existing private SQLite file without creating or migrating it."""
    db = sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA query_only=ON')
    return db


def _json(value, default):
    try:
        result = json.loads(value) if value else default
    except (TypeError, ValueError):
        return default
    return result if isinstance(result, type(default)) else default


def _alive(threads, key):
    thread = threads.get(key) if isinstance(threads, dict) else None
    return bool(thread and thread.is_alive())


def _record(tab, kind, job_id, state, raw_state, **values):
    base = {'tab': tab, 'kind': kind, 'job_id': job_id, 'state': state, 'raw_state': raw_state,
            'phase': None, 'processed': None, 'total': None, 'input_root': None, 'output_root': None,
            'save_mode': None, 'created_at': None, 'updated_at': None, 'error': None,
            'worker_active': False, 'resume_allowed': False, 'dismissed': False, 'resume': None}
    base.update(values)
    return base


def _note_root(app):
    root = Path(app.root) / 'note-operations'
    return root if root.is_dir() and not root.is_symlink() else None


def _note_rolled_back(folder):
    from . import note_path_transaction as tx
    if (folder / 'batches.json').is_file():
        # A split original apply (note_inplace): undone when every recorded batch is.
        try: children = tx.read_json(folder, 'batches.json')['children']
        except (OSError, ValueError, KeyError, TypeError): return False
        done = [tx.receipt(folder.parent / c, 'transaction-rolled-back.json', 'rolled_back') is not None
                for c in children if isinstance(c, str) and (folder.parent / c / 'transaction.json').is_file()]
        return bool(done) and all(done)
    return (folder / 'transaction.json').is_file() and tx.receipt(folder, 'transaction-rolled-back.json', 'rolled_back') is not None


# ---- sources -------------------------------------------------------------

def note_jobs(app, ids=None):
    """MD/가리기 apply jobs (note_jobs.py); tab comes from the recorded batch kind."""
    root = _note_root(app)
    if root is None or not (root / 'jobs.sqlite3').is_file():
        return []
    threads = getattr(app, 'note_job_threads', {})
    db = _read_only(root / 'jobs.sqlite3')
    try:
        if ids is not None:
            rows = [r for key in ids for r in db.execute('SELECT * FROM jobs WHERE id=?', (key,))]
        else:
            rows = db.execute('SELECT * FROM jobs ORDER BY rowid DESC LIMIT ?', (MAX_HISTORY,)).fetchall()
        try:
            dismissed = {r[0] for r in db.execute('SELECT job FROM dismissed')}
        except sqlite3.OperationalError:  # a job database from before "닫음" existed
            dismissed = set()
    finally:
        db.close()
    found = []
    for row in rows:
        key = row['id']
        if not isinstance(key, str) or not ID.fullmatch(key):
            continue
        meta, result = _json(row['meta'], {}), _json(row['result'], {})
        active = _alive(threads, key)
        raw = row['state']
        state = raw if raw in STATES else 'failed'
        if raw == 'running' and not active:
            state = 'interrupted'
        if active:
            state = 'running'
        elif _note_rolled_back(root / key):
            state = 'rolled_back'
        created, updated = _folder_times(root / key)
        resume_allowed = not active and state in ('cancelled', 'interrupted')
        found.append(_record(
            'mask' if meta.get('batch_kind') == 'mask' else 'md', 'note_apply', key, state, raw,
            phase=row['phase'], processed=row['processed'], total=row['total'],
            input_root=meta.get('input_root'), output_root=result.get('output_root') or meta.get('output_root') or None,
            save_mode=result.get('save_mode') or meta.get('save_mode'), batch_job_id=meta.get('batch_job_id') or None,
            created_at=created, updated_at=updated, error=row['error'] or None,
            worker_active=active, resume_allowed=resume_allowed, dismissed=key in dismissed,
            resume={'route': '/api/workspace/tools', 'body': {'action': 'notes/resume', 'preview_id': key}} if resume_allowed else None))
    return found


def structure_jobs(app, ids=None):
    root = _note_root(app)
    if root is None:
        return []
    threads = getattr(app, 'structure_threads', {})
    if ids is not None:
        folders = [root / key for key in ids if isinstance(key, str) and ID.fullmatch(key)]
    else:
        folders = [p for p in root.iterdir() if ID.fullmatch(p.name)]
    found = []
    for folder in folders:
        control = folder / 'control.sqlite'
        if folder.is_symlink() or not control.is_file() or control.is_symlink():
            continue
        try:
            db = _read_only(control)
            try:
                row = db.execute('SELECT * FROM control WHERE id=1').fetchone()
            finally:
                db.close()
        except sqlite3.Error:
            continue
        if row is None:
            continue
        key = folder.name
        active = _alive(threads, key)
        raw = row['state']
        # Only this server runs structure workers (the state folder lock is exclusive),
        # so its own threads are the whole truth; no worker.lock is probed here.
        options, apply_body, result = _json(row['options'], {}), _json(row['apply_body'], {}), _json(row['result'], {})
        state = raw if raw in STATES else 'failed'
        if raw == 'running' and not active:
            state = 'interrupted'
        if active:
            state = 'running'
        elif state == 'completed' and row['phase'] == 'ready' and not apply_body:
            state = 'waiting_review'
        # Undone from the restore-point list after it completed counts as undone too.
        if apply_body.get('save_mode') == 'replace' and not active and _note_rolled_back(folder):
            state = 'rolled_back'
        created, updated = _folder_times(folder)
        resume_allowed = not active and state in ('cancelled', 'interrupted')
        mode = apply_body.get('save_mode') if apply_body else None
        found.append(_record(
            'structure', 'structure', key, state, raw, phase=row['phase'], processed=row['processed'], total=row['total'],
            input_root=options.get('root'), save_mode=mode,
            output_root=result.get('output_root') or apply_body.get('output_root') or (options.get('dependency_root') if mode == 'replace' else None),
            created_at=created, updated_at=updated, error=row['error'] or None,
            worker_active=active, resume_allowed=resume_allowed,
            resume={'route': '/api/workspace/tools', 'body': {'action': 'notes/structure-resume', 'scan_job_id': key}} if resume_allowed else None))
    return found


MD_STATE = {'queued': 'running', 'reading': 'running', 'applying': 'running', 'validating': 'running',
            'preview_ready': 'waiting_review', 'preview_partial': 'waiting_review',
            'completed': 'completed', 'partial_completed': 'completed', 'partial': 'completed',
            'failed': 'failed', 'cancelled': 'cancelled', 'interrupted': 'interrupted'}


def markdown_batch_jobs(app, ids=None):
    """Find/replace and masking checks (markdown_batch.py) of the MD and 가리기 tabs."""
    workspace = getattr(app, 'markdown_batch', None)
    if workspace is None:
        return []
    found = []
    with closing(workspace._db()) as db:
        if ids is not None:
            rows = [r for key in ids for r in db.execute('SELECT * FROM jobs WHERE id=?', (key,))]
        else:
            rows = db.execute('SELECT * FROM jobs ORDER BY created DESC LIMIT ?', (MAX_HISTORY,)).fetchall()
        for row in rows:
            job = dict(row)
            scope = db.execute('SELECT root FROM scopes WHERE id=?', (job['scope'],)).fetchone()
            counts = db.execute("SELECT COUNT(*),SUM(state IN ('checked','failed')) FROM job_documents WHERE job=?", (job['id'],)).fetchone()
            rules = _json(job['rules'], [])
            active = _alive(workspace.threads, job['id'])
            state = 'running' if active else MD_STATE.get(job['state'], 'failed')
            if state == 'running' and not active:
                state = 'interrupted'
            try:
                # Only a stopped check can be resumed; skip the extra lookups for every other row.
                resume_allowed = job['state'] in ('cancelled', 'interrupted') and not active and workspace._resume_info(job)['resume_allowed']
            except (KeyError, ValueError, TypeError, sqlite3.Error):
                resume_allowed = False
            created = _iso(job['created']) if isinstance(job['created'], (int, float)) else None
            found.append(_record(
                'mask' if any(isinstance(r, dict) and r.get('mode') == 'mask' for r in rules) else 'md', 'md_scan',
                job['id'], state, job['state'], phase='apply' if job.get('save_mode') or job['output'] else 'scan',
                processed=counts[1] or 0, total=counts[0] or 0, input_root=scope['root'] if scope else None,
                output_root=job['output'] or None, save_mode=job.get('save_mode') or None,
                created_at=created, updated_at=created, error=job['error'] or None,
                worker_active=active, resume_allowed=bool(resume_allowed),
                resume={'route': '/api/markdown-batch/resume', 'body': {'job_id': job['id']}} if resume_allowed else None))
    return found


# Same settled states as the conversion tab's progress (ui_product.js): "변환 전 확인 필요" (failure_blocked)
# and deferred failures wait on the user, not on the queue, so they are processed too.
QUEUE_DONE = ('completed', 'reused', 'failed', 'skipped', 'failure_blocked', 'deferred_failed')


def convert_queues(app, ids=None):
    """Library conversion queues (문서 변환 tab); legacy single-file flow queues are skipped."""
    if not hasattr(app, 'db'):
        return []
    with app.db() as db:
        if ids is not None:
            rows = [r for key in ids for r in db.execute('SELECT id,path,created_at FROM queues WHERE id=? AND path IS NOT NULL', (key,))]
        else:
            rows = db.execute('SELECT id,path,created_at FROM queues WHERE path IS NOT NULL ORDER BY created_at DESC LIMIT ?', (MAX_HISTORY,)).fetchall()
    wanted = set(ids) if ids is not None else None
    found = []
    for row in rows:
        key = row['id']
        if wanted is not None and key not in wanted:
            continue
        try:
            queue = app.queue(key)
            if not (queue / 'library.json').is_file():
                continue
            binding = _json((queue / 'library.json').read_text() if (queue / 'library.json').stat().st_size < 1024 * 1024 else '', {})
            db = _read_only(queue / 'queue.sqlite')
            try:
                counts = dict(db.execute('SELECT state,COUNT(*) FROM jobs GROUP BY state').fetchall())
                control = db.execute('SELECT state FROM control WHERE id=1').fetchone()
            finally:
                db.close()
            updated = _iso((queue / 'queue.sqlite').stat().st_mtime)
        except Exception as exc:  # one unreadable queue never hides the others
            code = getattr(exc, 'code', None) or str(exc)
            found.append(_record('convert', 'convert_queue', key, 'unavailable', None,
                                 error=code if re.fullmatch(r'[A-Z][A-Z0-9_]{0,100}', code or '') else 'QUEUE_UNREADABLE',
                                 created_at=row['created_at']))
            continue
        record = getattr(app, 'workers', {}).get(key)
        active = bool(record and not record.get('done', False))
        raw = control[0] if control else None
        total = sum(counts.values())
        processed = sum(counts.get(state, 0) for state in QUEUE_DONE)
        if active:
            state = 'running'
        elif raw in ('starting', 'running'):
            state = 'interrupted'
        elif raw == 'ready':
            state = 'not_started' if processed == 0 else 'interrupted'
        elif raw == 'stopped':
            state = 'interrupted' if processed < total else 'completed'
        elif raw in STATES:
            state = raw
        else:
            state = 'completed' if total and processed == total else 'interrupted'
        library = binding.get('library_id') if isinstance(binding.get('library_id'), str) else None
        roots = _library_roots(app, library)
        from .vault_sync import owns_library_output
        if owns_library_output(app, roots.get('output_root')):
            continue  # vault sync's own conversion: shown and resumed in its tab
        resume_allowed = not active and state in ('cancelled', 'interrupted') and raw != 'stopped'
        found.append(_record(
            'convert', 'convert_queue', key, state, raw, phase=raw, processed=processed, total=total,
            failed=counts.get('failed', 0), library_id=library, **roots,
            created_at=row['created_at'], updated_at=updated, worker_active=active, resume_allowed=resume_allowed,
            resume={'route': f'/api/library-queues/{key}/resume', 'body': {}} if resume_allowed else None))
    return found


def _library_roots(app, library):
    """Display-only roots; opening a folder re-validates through Libraries.config."""
    if not library or not ID.fullmatch(library) or not hasattr(app, 'libraries'):
        return {}
    from . import convert as core
    try:
        folder = core.safe_path(app.libraries.root / library, app.libraries.root)
        path = core.safe_path(folder / 'registration.json', folder)
        if path.stat().st_size > 1024 * 1024:
            return {}
        cfg = json.loads(path.read_text())
    except (OSError, ValueError, RuntimeError):
        return {}
    return {'input_root': cfg.get('input_root') if isinstance(cfg.get('input_root'), str) else None,
            'output_root': cfg.get('output_root') if isinstance(cfg.get('output_root'), str) else None}


SOURCES = (('convert', convert_queues), ('notes', note_jobs), ('structure', structure_jobs), ('md', markdown_batch_jobs))


def collect(app):
    """All recorded work, newest first. A source that cannot be read is reported, not hidden."""
    records, unavailable = [], []
    for name, source in SOURCES:
        if getattr(app, 'closing', False):
            fail('SERVER_STOPPING')  # read-only; dropped at shutdown instead of finished
        try:
            records.extend(source(app))
        except (OSError, ValueError, RuntimeError, sqlite3.Error, KeyError, TypeError) as exc:
            unavailable.append({'source': name, 'error': type(exc).__name__})
    # A batch check that an apply job already continued is part of that later job.
    continued = {r.get('batch_job_id') for r in records if r['kind'] == 'note_apply' and r.get('batch_job_id')}
    for record in records:
        if record['kind'] == 'md_scan' and record['job_id'] in continued:
            record['continued_by_apply'] = True
    records.sort(key=lambda r: r.get('updated_at') or r.get('created_at') or '', reverse=True)
    return records, unavailable


def find(app, tab, job_id):
    if tab not in TABS:
        fail('TAB_INVALID')
    if not isinstance(job_id, str) or not ID.fullmatch(job_id):
        fail('JOB_ID_INVALID')
    sources = {'convert': (convert_queues,), 'structure': (structure_jobs,),
               'md': (note_jobs, markdown_batch_jobs), 'mask': (note_jobs, markdown_batch_jobs)}[tab]
    for source in sources:
        for record in source(app, [job_id]):
            if record['tab'] == tab and record['job_id'] == job_id:
                return record
    fail('JOB_NOT_FOUND')


# ---- 2. resume summary ---------------------------------------------------

def resume_summary(app, body):
    _keys(body, set())
    records, unavailable = collect(app)
    tabs = {}
    for tab in TABS:
        latest = next((r for r in records if r['tab'] == tab and not r.get('continued_by_apply') and not (r.get('dismissed') and not r['worker_active'])), None)
        tabs[tab] = {'latest_state': latest['state'] if latest else None,
                     'unfinished': latest if latest and latest['state'] in UNFINISHED else None}
    return {'tabs': tabs, 'unavailable_sources': unavailable, 'read_only': True,
            'note': '이어하기 전에는 resume.route의 기존 API가 작업 상태를 다시 확인합니다.'}


# ---- 14. history search --------------------------------------------------

def _date(value, field):
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        fail(field.upper() + '_INVALID')
    try:
        datetime.strptime(value, '%Y-%m-%d')
    except ValueError:
        fail(field.upper() + '_INVALID')
    return value


def search(app, body):
    _keys(body, {'from_date', 'to_date', 'tabs', 'folder', 'states', 'offset', 'limit'})
    start, end = _date(body.get('from_date'), 'from_date'), _date(body.get('to_date'), 'to_date')
    if start and end and start > end:
        fail('DATE_RANGE_INVALID')
    tabs = body.get('tabs', list(TABS))
    states = body.get('states', list(STATES))
    if not isinstance(tabs, list) or not tabs or any(t not in TABS for t in tabs):
        fail('TABS_INVALID')
    if not isinstance(states, list) or not states or any(s not in STATES for s in states):
        fail('STATES_INVALID')
    folder = body.get('folder', '')
    if not isinstance(folder, str) or len(folder) > 512 or any(ord(c) < 32 for c in folder):
        fail('FOLDER_INVALID')
    offset, limit = body.get('offset', 0), body.get('limit', 50)
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        fail('PAGE_INVALID')
    needle = folder.strip().casefold()
    records, unavailable = collect(app)

    def keep(r):
        day = (r.get('updated_at') or r.get('created_at') or '')[:10]
        if (start or end) and not day:
            return False
        if start and day < start or end and day > end:
            return False
        if r['tab'] not in tabs or r['state'] not in states:
            return False
        return not needle or any(needle in (r.get(k) or '').casefold() for k in ('input_root', 'output_root'))
    matched = [r for r in records if keep(r)]
    return {'items': matched[offset:offset + limit], 'total': len(matched), 'offset': offset, 'limit': limit,
            'has_more': offset + limit < len(matched), 'history_limit_per_source': MAX_HISTORY,
            'unavailable_sources': unavailable, 'read_only': True}


# ---- 11. time left -------------------------------------------------------

def _samples(app):
    with app.lock:
        if not hasattr(app, 'convenience_progress'):
            app.convenience_progress = {}
            app.convenience_progress_lock = threading.Lock()
    return app.convenience_progress, app.convenience_progress_lock


def observe(app, record, now=None):
    """Remember one progress reading of a running job; other states drop their samples."""
    samples, lock = _samples(app)
    key = (record['tab'], record['job_id'])
    with lock:
        if record['state'] != 'running' or type(record.get('processed')) is not int or type(record.get('total')) is not int:
            samples.pop(key, None)
            return
        now = time.monotonic() if now is None else now
        series = samples.get(key)
        last = series[-1] if series else None
        if last is None or last[2] != record['total'] or last[3] != record.get('phase') or record['processed'] < last[1]:
            series = samples[key] = deque(maxlen=120)
        series.append((now, record['processed'], record['total'], record.get('phase')))
        while len(series) > 2 and now - series[0][0] > SAMPLE_WINDOW:
            series.popleft()


def estimate(app, record):
    """Seconds left from the recent processing rate, or None when there is too little evidence."""
    samples, lock = _samples(app)
    with lock:
        series = list(samples.get((record['tab'], record['job_id']), ()))
    if len(series) < 3:
        return None
    (t0, p0, total, _), (t1, p1, _, _) = series[0], series[-1]
    span, done = t1 - t0, p1 - p0
    if span < MIN_SAMPLE_SPAN or done < MIN_SAMPLE_ITEMS or not 0 < p1 < total:
        return None
    rate = done / span
    return {'eta_seconds': int(round((total - p1) / rate)), 'items_per_minute': round(rate * 60, 1),
            'basis_seconds': int(span), 'basis_items': done, 'estimate': True}


ACTIVE_SOURCES = (('note_job_threads', note_jobs), ('structure_threads', structure_jobs))


def active_records(app):
    """Running jobs found from this process's own worker threads; history is not scanned."""
    found = []
    for attribute, source in ACTIVE_SOURCES:
        with app.lock:
            keys = [k for k, t in getattr(app, attribute, {}).items() if t.is_alive()]
        if keys:
            found.extend(r for r in source(app, keys) if r['worker_active'])
    workspace = getattr(app, 'markdown_batch', None)
    if workspace is not None:
        with workspace.lock:
            keys = [k for k, t in workspace.threads.items() if t.is_alive()]
        if keys:
            found.extend(r for r in markdown_batch_jobs(app, keys) if r['worker_active'])
    with app.lock:
        keys = [k for k, r in getattr(app, 'workers', {}).items() if not r.get('done', False)]
    if keys:
        found.extend(r for r in convert_queues(app, keys) if r['worker_active'])
    return found


def active(app, body):
    _keys(body, {'tab', 'job_id'})
    records = active_records(app)
    if 'tab' in body or 'job_id' in body:
        records = [r for r in records if r['tab'] == body.get('tab') and r['job_id'] == body.get('job_id')]
    for record in records:
        observe(app, record)
        record['time_left'] = estimate(app, record)
    return {'items': records, 'read_only': True}


def _keys(body, allowed):
    if not isinstance(body, dict) or set(body) - set(allowed):
        fail('FIELDS_INVALID')
