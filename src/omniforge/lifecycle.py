"""Prepare an explicitly owned native session to quit, without closing HTTP.

The queue and PDF ledgers remain the only conversion checkpoints. This module
coordinates existing supervisors and verifies their durable terminal state.
"""
import json
import secrets
import sqlite3
import sys
import threading
import time
from contextlib import closing

# These POST endpoints only observe existing state. They remain available while
# shutdown is blocked so the UI can explain the failure without starting work.
READ_POSTS = frozenset({
    '/api/ai-document/status', '/api/ai-document/documents',
    '/api/markdown-batch/status', '/api/markdown-batch/documents',
    '/api/markdown-batch/matches', '/api/markdown-batch/jobs',
    '/api/markdown-batch/artifacts', '/api/markdown-batch/saved-documents',
    '/api/markdown-batch/rules-list', '/api/engine-tools/status',
    '/api/engine-tools/history', '/api/quality/status', '/api/quality/history',
    '/api/quality/versions', '/api/ai-connections/cancel',
})


def stop_reason(queue):
    from . import convert as core
    try:
        paths = sorted((queue / 'stops').glob('run-*/reason.json'), reverse=True)
        if not paths:
            return 'PROTECTIVE_STOP_REQUIRES_REVIEW'
        path = core.safe_path(paths[0], queue)
        if path.stat().st_size > 16384:
            return 'PROTECTIVE_STOP_REASON_UNAVAILABLE'
        reason = json.loads(path.read_text()).get('reason', '')
        import re
        return reason if isinstance(reason, str) and re.fullmatch('[A-Z][A-Z0-9_]*', reason) else 'PROTECTIVE_STOP_REQUIRES_REVIEW'
    except (OSError, ValueError, TypeError, AttributeError):
        return 'PROTECTIVE_STOP_REASON_UNAVAILABLE'


def initialize(app):
    app.lifecycle_state = 'idle'
    app.lifecycle_error = None
    app.lifecycle_thread = None
    app.lifecycle_inflight = 0
    app.lifecycle_inflight_paths = {}  # path -> handlers inside it right now; named when a quit has to wait for them
    app.lifecycle_error_detail = None
    app.lifecycle_condition = threading.Condition(app.lock)
    app.lifecycle_managers_closed = False
    app.lifecycle_protective_stops = []


def admit(app, path):
    with app.lifecycle_condition:
        if app.closing and path not in READ_POSTS:
            from .problems import Problem
            raise Problem(503, 'SERVER_STOPPING')
        app.lifecycle_inflight += 1
        app.lifecycle_inflight_paths[path] = app.lifecycle_inflight_paths.get(path, 0) + 1


def release(app, path=None):
    with app.lifecycle_condition:
        app.lifecycle_inflight -= 1
        if path is not None:
            left = app.lifecycle_inflight_paths.get(path, 0) - 1
            if left > 0:
                app.lifecycle_inflight_paths[path] = left
            else:
                app.lifecycle_inflight_paths.pop(path, None)
        app.lifecycle_condition.notify_all()


# How long a quit waits for requests already inside their handlers. Patched short in tests.
INFLIGHT_WAIT_SECONDS = 30
# A wait this long is logged with the requests seen, so a slow start-up request can be named
# even when the quit still succeeds inside INFLIGHT_WAIT_SECONDS.
INFLIGHT_SLOW_SECONDS = 10


def _ownership_unverified(value):
    ownership = {'LIBRARY_QUEUE_OWNER_CHANGED', 'LIBRARY_OWNER_CHANGED',
                 'QUEUE_PATH_INVALID', 'INVALID_QUEUE_ID', 'LIBRARY_ID_INVALID', 'LIBRARY_OWNER_MISMATCH'}
    return any(row.get('ownership_verified') is False or row.get('error') in ownership
               for row in value.get('queue_errors', []))


def _verify_stopped(app, records):
    from . import convert as core
    from .native_session import status, _queue_lock
    value = status(app)
    if _ownership_unverified(value):
        raise RuntimeError('NATIVE_QUEUE_OWNER_UNVERIFIED')
    if value['worker_state_unknown'] or value['worker_active']:
        raise RuntimeError('OWNED_WORKER_SHUTDOWN_NOT_CONFIRMED')
    protective = []
    for key, record in records:
        if record.get('log_error'):
            raise RuntimeError(record['log_error'])
        code = record.get('exit')
        if not record.get('done') or type(code) is not int:
            raise RuntimeError('WORKER_TERMINATION_NOT_CONFIRMED')
        # A conversion worker that ended through a protective stop exits
        # non-zero. Only a durably recorded 'stopped' queue may accept it.
        protective_exit = code not in (0, 130)
        if protective_exit and record.get('action') == 'export':
            raise RuntimeError('WORKER_TERMINATION_NOT_CONFIRMED')
        queue = app.queue(key)
        # Check the existing queue state, without changing a stopped queue or
        # rehashing the entire library. Existing completed-output pins and PDF
        # receipts remain revalidated by the normal explicit-resume path.
        path = core.safe_path(queue / 'queue.sqlite', queue)
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
            db.execute('PRAGMA query_only=ON')
            if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise RuntimeError('QUEUE_PERSISTENCE_CHECK_FAILED')
            state = db.execute('SELECT state FROM control WHERE id=1').fetchone()[0]
        if protective_exit:
            if state != 'stopped':
                raise RuntimeError('WORKER_TERMINATION_NOT_CONFIRMED')
            # The stop is kept as recorded; it still requires review before
            # any explicit resume. Quit only needs the worker lock released.
            locked, lock_unknown = _queue_lock(queue, {})
            if locked or lock_unknown:
                raise RuntimeError('OWNED_WORKER_SHUTDOWN_NOT_CONFIRMED')
            protective.append({'id': key, 'reason': stop_reason(queue)})
        elif state not in ('finished', 'cancelled'):
            raise RuntimeError('QUEUE_PROTECTIVE_STOP' if state == 'stopped' else 'QUEUE_SAVE_NOT_CONFIRMED')
    value['protective_stops'] = protective
    return value


def _prepare(app):
    from .batch import safe_error
    try:
        # Work admitted immediately before the quit request must leave its
        # handler before supervisors close. No app lock is held while waiting.
        started = time.monotonic(); deadline = started + INFLIGHT_WAIT_SECONDS
        seen = {}  # path -> seconds into the wait at which it was last still inside its handler
        with app.lifecycle_condition:
            while app.lifecycle_inflight:
                for p, count in app.lifecycle_inflight_paths.items():
                    if count > 0: seen[p] = round(time.monotonic() - started, 1)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    # Nothing has been stopped or closed yet: name what is still running, let the app
                    # keep taking work, and leave the retry to the user (the native alert stays).
                    stuck = sorted(p for p, count in app.lifecycle_inflight_paths.items() if count > 0)
                    app.lifecycle_error_detail = {'inflight': stuck, 'waited_seconds': INFLIGHT_WAIT_SECONDS}
                    app.closing = False
                    print(json.dumps({'event': 'quit-preparation-timeout', 'inflight': stuck,
                                      'waited_seconds': INFLIGHT_WAIT_SECONDS}, ensure_ascii=False), file=sys.stderr, flush=True)
                    raise RuntimeError('REQUEST_SHUTDOWN_NOT_CONFIRMED')
                app.lifecycle_condition.wait(min(remaining, .2))
        waited = time.monotonic() - started
        if waited >= INFLIGHT_SLOW_SECONDS:
            print(json.dumps({'event': 'quit-preparation-slow', 'inflight_last_seen_seconds': seen,
                              'waited_seconds': round(waited, 1)}, ensure_ascii=False), file=sys.stderr, flush=True)
        # Notes being copied into a vault finish first, so no image is left without its note.
        vault_sync = getattr(app, 'vault_sync', None)
        if vault_sync is not None:
            vault_sync.wait_published(time.monotonic() + 60)
        with app.lock:
            records = list(app.workers.items())
            for _, record in records:
                if not record['done']:
                    record['cancel'] = True
        app.stop_owned_work()
        verified = _verify_stopped(app, records)
        with app.lock:
            app.lifecycle_protective_stops = verified['protective_stops']
            app.lifecycle_managers_closed = True
            app.lifecycle_state = 'ready'
            app.lifecycle_error = None
            app.lifecycle_error_detail = None
    except Exception as exc:
        with app.lock:
            app.lifecycle_state = 'blocked'
            app.lifecycle_error = safe_error(exc)


def prepare_quit(app, body):
    from .problems import Problem
    from .web import exact_keys
    from .native_session import status
    exact_keys(body, {'nonce', 'retry'})
    if 'retry' in body and type(body['retry']) is not bool:
        raise Problem(400, 'INVALID_REQUEST_FIELDS')
    owner = getattr(app, 'native_owner', None)
    supplied = body.get('nonce')
    if not owner or not isinstance(supplied, str) or not secrets.compare_digest(owner, supplied):
        raise Problem(403, 'NATIVE_OWNER_MISMATCH')
    # Identity/status failures must not mutate any shutdown or worker state.
    value = status(app)
    if _ownership_unverified(value):
        raise Problem(409, 'NATIVE_QUEUE_OWNER_UNVERIFIED')
    if value['worker_state_unknown']:
        raise Problem(409, 'NATIVE_WORKER_STATUS_UNKNOWN')
    with app.lock:
        if app.lifecycle_state == 'idle' or app.lifecycle_state == 'blocked' and body.get('retry') is True:
            app.closing = True
            app.lifecycle_state = 'saving'
            app.lifecycle_error = None
            app.lifecycle_error_detail = None
            app.lifecycle_protective_stops = []
            app.lifecycle_thread = threading.Thread(target=_prepare, args=(app,), name='owned-quit-preparation', daemon=True)
            app.lifecycle_thread.start()
        current, error = app.lifecycle_state, app.lifecycle_error
        protective = list(getattr(app, 'lifecycle_protective_stops', [])) if current == 'ready' else []
    # Return fresh identity on each call, including the terminal response.
    value = status(app)
    value.update(ready_to_quit=current == 'ready', shutdown_state=current,
                 shutdown_error=error, shutdown_error_detail=getattr(app, 'lifecycle_error_detail', None),
                 new_work_blocked=app.closing, protective_stops=protective)
    return value
