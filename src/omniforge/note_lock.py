"""The one-at-a-time lock for note operations, with who holds it.

Only one request or worker may hold app.note_operations_lock, so two
operations that change notes never run together. A request waits a few
seconds for the holder to finish instead of failing at once; a short
read (a record list, a preview step) then just delays the next step.
When the wait runs out, the backend log names the holder and since when
(action names only: no paths, names or note text).

Never wait for this lock while holding app.lock: a holder (a job worker)
needs app.lock to reach its end and release it.
"""
from datetime import datetime, timezone
import json
import re
import sys
import threading
import time

# Long enough for the short reads a screen sends between steps; a running
# apply job holds the lock for minutes and still answers BUSY.
WAIT = 5.0


def lock(app):
    with app.lock:
        if not hasattr(app, 'note_operations_lock'): app.note_operations_lock = threading.Lock()
    return app.note_operations_lock


def _label(name):
    return name if isinstance(name, str) and re.fullmatch(r'[a-z][a-z0-9/-]{0,47}', name) else 'other'


def acquire(app, name, wait=None):
    """Take the lock for `name` or raise NOTE_OPERATIONS_BUSY; the caller must release()."""
    started = time.monotonic()
    if not lock(app).acquire(timeout=WAIT if wait is None else wait):
        with app.lock: holder = dict(getattr(app, 'note_operations_holder', None) or {})
        record = {'event': 'note_operations_busy', 'requested': _label(name), 'waited_seconds': round(time.monotonic() - started, 1),
                  'holder': holder.get('name', 'unknown')}
        if holder:
            record['holder_started_at'] = holder['at']
            record['held_seconds'] = round(time.monotonic() - holder['since'], 1)
        print(json.dumps(record), file=sys.stderr, flush=True)
        from .note_operations import fail
        fail('BUSY')
    with app.lock:
        app.note_operations_holder = {'name': _label(name), 'since': time.monotonic(),
                                      'at': datetime.now(timezone.utc).isoformat(timespec='seconds')}


def release(app):
    with app.lock: app.note_operations_holder = None
    app.note_operations_lock.release()
