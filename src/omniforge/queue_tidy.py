"""Leftover working folders of finished conversion queues, moved to the Trash.

A queue folder stays for good: later queues reuse its results and re-check its
failure records, and its run-NNN name must never become free again. Only these
kinds of working folders are never read once a queue can no longer run (every
document ended, or a vault save that was stopped), and only those are moved:

  ledger   items/<JOB>/chunk-ledger-<key>   page-range work of a split PDF
  staging  items/<JOB>/run-NNN/staging      output of an attempt that did not complete
  tmp      items/<JOB>/run-NNN/tmp          converter scratch space
  work     items/<JOB>/run-NNN/<WORK name>  scratch of inspection, merge, page recovery and rendering

One more kind lives outside the queues, in the records of 구조 정리 checks:

  structure  note-operations/<id>/sources/**  copied files that are not notes

Checks made before the copy was limited to notes kept every image and attachment of the
folder. Once a check finished nothing reads those copies (the copy and the replacement read
the original folder); the copied notes stay, the record keeps working.

Nothing is deleted here. The folders are renamed into one folder under
<state>/queue-tidy and that single folder is handed to /usr/bin/trash; if that
fails it stays where it is and the screen says where.

Two ways in. The recovery panel measures every finished queue and moves on an
explicit confirm. auto() runs once for one queue right after it finished (unless
switched off): same folders, except that a document that did not convert keeps
its ledger, and a queue that is not fully finished is never touched.
auto_records() does the same for the copies of 구조 정리 checks: for one record
when its worker ends, and for every resting record once when the app starts.

How much went to the bin is added up in <state>/conveniences so the panel can
say that the bin has to be emptied before the disk gets the room back.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import threading

from . import batch, convert as core, job_overview as overview

KINDS = ('ledger', 'staging', 'tmp', 'work', 'structure')
# Scratch folders inside a run. Each is only ever handed to a worker as the place to allocate a new
# run-NNN folder while the document converts; no later read (reuse, open, download, proofs) names them.
WORK = ('page-recovery', 'source-render-work', 'source-render-work-supervision', 'merge-workers',
        'merge-inspections', 'read-only-inspections', 'scan-text-recognition')
# Every document has ended: no [이어하기] in 문서 변환 can pick the queue up again.
FINAL = frozenset({'completed', 'reused', 'skipped', 'failed', 'deferred_failed', 'failure_blocked'})
# The automatic pass moves a ledger only when its document needs no further conversion.
SETTLED = frozenset({'completed', 'reused', 'skipped'})
JOB = re.compile(r'(?:PDF|DOC)[0-9]{6}')
RUN = re.compile(r'run-[0-9]{3,}')
LEDGER = re.compile(r'chunk-ledger-[a-f0-9]{64}')
RECORD = re.compile(r'[a-f0-9]{32}')
NOTES = ('.md', '.markdown')
TRASH = '/usr/bin/trash'
TRASH_TIMEOUT = 300


class Tidy:
    def __init__(self):
        self.lock = threading.Lock()
        self.state, self.error, self.thread = 'idle', None, None
        self.plan, self.result, self.progress = None, None, {'done': 0, 'total': 0}
        self.auto, self.auto_running = None, False  # last automatic pass of this app run
        self.sent_lock = threading.Lock()


def _tidy(app):
    tidy = getattr(app, '_queue_tidy', None)
    if tidy is None:
        tidy = app._queue_tidy = Tidy()
    return tidy


def _closing(app):
    return bool(getattr(app, 'closing', False))


def _queues(app):
    """Registered library queues as (id, folder); anything odd is left alone."""
    root = Path(app.root) / 'queues'
    with app.db() as db:
        rows = db.execute('SELECT id,path FROM queues WHERE path IS NOT NULL ORDER BY created_at').fetchall()
    found = []
    for row in rows:
        try:
            queue = core.safe_path(Path(row['path']), root)
            if (queue.parent.samefile(root) and RUN.fullmatch(queue.name) and queue.is_dir()
                    and (queue / 'library.json').is_file()):
                found.append((row['id'], queue))
        except (OSError, ValueError, TypeError):
            continue
    return found


def _vault_queues(app):
    sync = getattr(app, 'vault_sync', None)
    return {j.get('queue_id') for j in list(getattr(sync, 'jobs', {}).values())} if sync else set()


def _vault_owned(app, queue):
    """The queue converts for 볼트에 저장 (its library writes into the vault-sync staging area)."""
    from .vault_sync import owns_library_output
    library_id = json.loads((queue / 'library.json').read_text()).get('library_id')
    if not isinstance(library_id, str) or not re.fullmatch(r'[0-9a-f]{32}', library_id):
        return False
    record = core.safe_path(Path(app.root) / 'libraries' / library_id / 'registration.json', Path(app.root))
    return owns_library_output(app, json.loads(record.read_text()).get('output_root'))


def work_active(app):
    """A conversion or a vault save is running in this app right now."""
    sync = getattr(app, 'vault_sync', None)
    if sync and any(j.get('state') in ('converting', 'publishing') for j in list(getattr(sync, 'jobs', {}).values())):
        return True
    return any(not w.get('done', True) for w in list(getattr(app, 'workers', {}).values()) if isinstance(w, dict))


def _states(queue):
    with sqlite3.connect('file:' + str(queue / 'queue.sqlite') + '?mode=ro', uri=True, timeout=1) as db:
        return {row[0]: row[1] for row in db.execute('SELECT id,state FROM jobs')}


def _finished(queue):
    states = set(_states(queue).values())
    return bool(states) and states <= FINAL


def _size(path, stop):
    total, stack = 0, [path]
    while stack:
        if stop():
            overview.fail('SERVER_STOPPING')
        try:
            entries = list(os.scandir(stack.pop()))
        except OSError:
            continue
        for entry in entries:
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if entry.is_dir(follow_symlinks=False):
                stack.append(entry.path)
            else:
                total += info.st_blocks * 512
    return total


def _folders(path):
    try:
        return sorted((e for e in os.scandir(path) if e.is_dir(follow_symlinks=False)), key=lambda e: e.name)
    except OSError:
        return []


def _targets(queue, stop, ledgers=None):
    """(kind, folder, bytes) for every movable working folder of one finished queue.
    ledgers: when given, only these documents' ledgers count (the automatic pass)."""
    found = []
    for job in _folders(queue / 'items'):
        if not JOB.fullmatch(job.name):
            continue
        for entry in _folders(job.path):
            if LEDGER.fullmatch(entry.name):
                if ledgers is None or job.name in ledgers:
                    found.append(('ledger', Path(entry.path)))
            elif RUN.fullmatch(entry.name):
                done = os.path.lexists(os.path.join(entry.path, 'completed.json'))
                for kind in ('tmp',) if done else ('tmp', 'staging'):
                    folder = Path(entry.path) / kind
                    if folder.is_dir() and not folder.is_symlink() and os.listdir(folder):
                        found.append((kind, folder))
                for name in WORK:
                    folder = Path(entry.path) / name
                    if folder.is_dir() and not folder.is_symlink():
                        found.append(('work', folder))
    checked = []
    for kind, folder in found:
        try:
            checked.append((kind, core.safe_path(folder, queue), _size(folder, stop)))
        except (OSError, ValueError):
            continue  # a link or a path leaving the queue is never touched
    return checked


def _records(app):
    """Records of 구조 정리 checks, finished or stopped part way: a check reads back only the notes
    it copied and reads every other file where it lies, so those copies are never read again."""
    try:
        root = core.safe_path(Path(app.root) / 'note-operations', Path(app.root))
    except ValueError:
        return []
    found = []
    for entry in _folders(root):
        folder = Path(entry.path)
        if (RECORD.fullmatch(entry.name) and (folder / 'control.sqlite').is_file()
                and (folder / 'sources').is_dir() and not (folder / 'sources').is_symlink()):
            found.append(folder)
    return found


def _copies(folder, stop):
    """(path, bytes) of every copied file in a record that is not a note. Links are never followed."""
    found, stack = [], [str(folder / 'sources')]
    while stack:
        if stop():
            overview.fail('SERVER_STOPPING')
        try:
            entries = list(os.scandir(stack.pop()))
        except OSError:
            continue
        for entry in entries:
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if entry.is_dir(follow_symlinks=False):
                stack.append(entry.path)
            elif entry.is_file(follow_symlinks=False) and not entry.name.lower().endswith(NOTES):
                found.append((entry.path, info.st_blocks * 512))
    return found


@contextmanager
def _record_lock(folder):
    """The lease a 구조 정리 worker holds while it runs; raises BlockingIOError when one does."""
    fd = os.open(folder / 'worker.lock', os.O_RDWR | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _move_copies(folder, holder, stop, moved, sizes):
    """Rename one record's copied non-note files into the holder; returns how many could not move."""
    sources, base = folder / 'sources', holder / 'note-operations' / folder.name / 'sources'
    made, count, total, failed = set(), 0, 0, 0
    for path, size in _copies(folder, stop):
        target = base / os.path.relpath(path, sources)
        try:
            if target.parent not in made:
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                made.add(target.parent)
            os.rename(path, target)
        except OSError:
            failed += 1
            continue
        count, total = count + 1, total + size
    if count:
        moved.append({'kind': 'structure', 'from': str(sources), 'bytes': total, 'files': count})
        sizes['structure'] += total
    return failed


def _skip_reason(app, key, queue, vault):
    from .native_session import _queue_lock
    if key in vault:
        return 'vault_job'
    try:
        if _queue_lock(queue, {})[0]:
            return 'running'
        # A stopped vault save is never picked up again: [이어하기] there always makes a new queue.
        if not _finished(queue) and not _vault_owned(app, queue):
            return 'unfinished'
    except (OSError, ValueError, sqlite3.Error):
        return 'unreadable'
    return None


def _measure(app, tidy):
    queues, vault, stop = _queues(app), _vault_queues(app), lambda: _closing(app)
    records = _records(app)
    sizes, skipped, count, with_targets, with_copies = dict.fromkeys(KINDS, 0), {}, 0, 0, 0
    tidy.progress = {'done': 0, 'total': len(queues) + len(records)}
    for key, queue in queues:
        reason = _skip_reason(app, key, queue, vault)
        if reason:
            skipped[reason] = skipped.get(reason, 0) + 1
        else:
            targets = _targets(queue, stop)
            with_targets += bool(targets)
            for kind, _, size in targets:
                sizes[kind] += size
                count += 1
        tidy.progress = {'done': tidy.progress['done'] + 1, 'total': len(queues) + len(records)}
    for folder in records:
        try:
            with _record_lock(folder):
                pass  # only a probe: measuring must not keep the record from starting
            size = sum(size for _, size in _copies(folder, stop))
            if size:
                sizes['structure'] += size
                count, with_copies = count + 1, with_copies + 1
        except BlockingIOError:
            skipped['running'] = skipped.get('running', 0) + 1
        except OSError:
            skipped['unreadable'] = skipped.get('unreadable', 0) + 1
        tidy.progress = {'done': tidy.progress['done'] + 1, 'total': len(queues) + len(records)}
    return {'bytes': sizes, 'total_bytes': sum(sizes.values()), 'folders': count, 'queues': with_targets,
            'records': with_copies, 'queues_seen': len(queues), 'skipped': skipped, 'measured_at': datetime.now(timezone.utc).isoformat()}


def _holder(app, suffix=''):
    base = core.safe_path(Path(app.root) / 'queue-tidy', Path(app.root))
    base.mkdir(mode=0o700, exist_ok=True)
    holder = base / (datetime.now().strftime('%Y%m%d-%H%M%S') + suffix)
    holder.mkdir(mode=0o700)
    return holder


def _move(queue, holder, stop, moved, sizes, ledgers=None):
    """Rename one queue's working folders into the holder; returns how many could not move.
    The caller holds the queue's worker lock."""
    failed = 0
    for kind, folder, size in _targets(queue, stop, ledgers):
        target = holder / queue.name / folder.relative_to(queue)
        try:
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            os.rename(folder, target)
        except OSError:
            failed += 1
            continue
        if kind in ('tmp', 'staging'):
            folder.mkdir(mode=0o700)  # the run keeps its empty working folder
        moved.append({'kind': kind, 'from': str(folder), 'bytes': size})
        sizes[kind] += size
    return failed


def _bin(app, holder, moved, sizes, failed):
    """Hand the holder to the system bin and describe what happened."""
    result = {'moved_folders': len(moved), 'moved_bytes': sum(sizes.values()), 'bytes': sizes, 'failed': failed,
              'in_bin': False, 'folder': None, 'deletes_anything': False,
              'finished_at': datetime.now(timezone.utc).isoformat()}
    if not moved:
        try:
            holder.rmdir()  # empty folder this call just made
        except OSError:
            pass
        return result
    core.write_new(holder / 'moved.json', {'schema': 'omniforge.queue-tidy.v1', 'moved': moved})
    runner = getattr(app, '_trash_runner', subprocess.run)
    try:
        done = runner([TRASH, str(holder)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL, timeout=TRASH_TIMEOUT, check=False)
        result['in_bin'] = done.returncode == 0 and not holder.exists()
    except (OSError, subprocess.SubprocessError):
        pass
    if not result['in_bin']:
        result['folder'] = str(holder)  # still on disk: the screen asks the user to move it in Finder
    else:
        _add_sent(app, result['moved_bytes'])
    return result


# ---- how much this app put into the bin since the user last said it was emptied --------------

SENT_SCHEMA, SENT_FILE = 'omniforge.queue-tidy-sent.v1', 'queue-tidy-sent.json'


def sent_bytes(app):
    from .markdown_privacy import read_file
    try:
        value = json.loads(read_file(core.safe_path(Path(app.root) / 'conveniences', Path(app.root)), SENT_FILE, 4096))
    except (OSError, ValueError):
        return 0
    size = value.get('bytes') if isinstance(value, dict) and value.get('schema') == SENT_SCHEMA else None
    return size if type(size) is int and size >= 0 else 0


def _add_sent(app, size):
    """Only bookkeeping for the panel: failing to write it never fails the move."""
    from .convenience import save_setting
    try:
        with _tidy(app).sent_lock:
            save_setting(app, SENT_FILE, {'schema': SENT_SCHEMA, 'bytes': sent_bytes(app) + int(size)})
    except Exception:
        pass


def emptied(app, body):
    """The user says the bin was emptied: the running total starts again from nothing."""
    overview._keys(body, set())
    from .convenience import save_setting
    with _tidy(app).sent_lock:
        save_setting(app, SENT_FILE, {'schema': SENT_SCHEMA, 'bytes': 0})
    return status(app, {})


def _clean(app, tidy):
    queues, vault, stop = _queues(app), _vault_queues(app), lambda: _closing(app)
    records = _records(app)
    holder = _holder(app)
    moved, sizes, failed = [], dict.fromkeys(KINDS, 0), 0
    tidy.progress = {'done': 0, 'total': len(queues) + len(records)}
    for key, queue in queues:
        if stop() or work_active(app):
            break
        if _skip_reason(app, key, queue, vault) is None:
            try:
                # Holding the worker lock keeps the queue from starting while its folders move.
                with batch.worker_lock(queue):
                    if _finished(queue) or _vault_owned(app, queue):
                        failed += _move(queue, holder, stop, moved, sizes)
            except (RuntimeError, OSError, ValueError, sqlite3.Error):
                failed += 1
        tidy.progress = {'done': tidy.progress['done'] + 1, 'total': len(queues) + len(records)}
    for folder in records:
        if stop() or work_active(app):
            break
        try:
            # Only a probe, as in measuring: a record with a running worker is left alone. The lease is
            # not held while the copies move, because an apply that found it taken would be refused after
            # it already recorded its start; and nothing a finished check starts reads these files.
            with _record_lock(folder):
                pass
            failed += _move_copies(folder, holder, stop, moved, sizes)
        except BlockingIOError:
            pass  # a check or an apply is running on it: left alone
        except (OSError, ValueError):
            failed += 1
        tidy.progress = {'done': tidy.progress['done'] + 1, 'total': len(queues) + len(records)}
    return _bin(app, holder, moved, sizes, failed)


# ---- automatic pass: one queue, right after it finished -------------------------------------

AUTO_SCHEMA, AUTO_FILE = 'omniforge.queue-tidy-auto.v1', 'queue-tidy-auto.json'


def auto_enabled(app):
    """On unless the user switched it off; a missing or damaged setting keeps it on."""
    from .markdown_privacy import read_file
    try:
        value = json.loads(read_file(core.safe_path(Path(app.root) / 'conveniences', Path(app.root)), AUTO_FILE, 4096))
    except (OSError, ValueError):
        return True
    return not (isinstance(value, dict) and value.get('schema') == AUTO_SCHEMA and value.get('enabled') is False)


def auto_setting(app, body):
    overview._keys(body, {'enabled'})
    if type(body.get('enabled')) is not bool:
        overview.fail('QUEUE_TIDY_AUTO_INVALID')
    from .convenience import save_setting
    save_setting(app, AUTO_FILE, {'schema': AUTO_SCHEMA, 'enabled': body['enabled']})
    return status(app, {})


def _auto_skip(app, key, queue):
    from .native_session import _queue_lock
    sync = getattr(app, 'vault_sync', None)
    for job in list(getattr(sync, 'jobs', {}).values()) if sync else ():
        # A vault save still converting, publishing or stopped may run its queue again.
        if job.get('queue_id') == key and job.get('state') != 'finished':
            return 'vault_job'
    if _queue_lock(queue, {})[0]:
        return 'running'
    return None if _finished(queue) else 'unfinished'


def auto(app, key):
    """Tidy the queue that just finished. Called from the thread that watched it end; whatever
    happens here is only reported, it never changes the result of the conversion or the save."""
    tidy = _tidy(app)
    try:
        if _closing(app):
            return {'skipped': 'closing'}
        if not getattr(app, 'queue_tidy_auto', False):
            return {'skipped': 'not_served'}  # set by the served app only (web.main)
        if not auto_enabled(app):
            return {'skipped': 'off'}
        with tidy.lock:
            if tidy.state in ('measuring', 'cleaning') or tidy.auto_running:
                return {'skipped': 'busy'}
            tidy.auto_running = True
        try:
            queue = dict(_queues(app)).get(key)
            if queue is None:
                return {'skipped': 'unknown'}
            reason = _auto_skip(app, key, queue)
            if reason:
                return {'skipped': reason}
            moved, sizes, failed, stop = [], dict.fromkeys(KINDS, 0), 0, lambda: _closing(app)
            holder = _holder(app, '-auto-' + queue.name)
            try:
                with batch.worker_lock(queue):
                    states = _states(queue)
                    if states and set(states.values()) <= FINAL:
                        failed = _move(queue, holder, stop, moved, sizes,
                                       ledgers={job for job, state in states.items() if state in SETTLED})
            finally:
                value = _bin(app, holder, moved, sizes, failed)
            value['queue'] = queue.name
            with tidy.lock:
                tidy.auto = value
                if tidy.state == 'ready':
                    tidy.state, tidy.plan = 'idle', None  # the measured sizes no longer hold
            return value
        finally:
            with tidy.lock:
                tidy.auto_running = False
    except Exception:  # reported on the recovery panel, never raised into the watcher thread
        value = {'error': 'QUEUE_TIDY_FAILED'}
        with tidy.lock:
            tidy.auto = value
        return value


def auto_later(app, key):
    """Start auto() on its own thread so the caller's bookkeeping is not held up."""
    thread = threading.Thread(target=auto, args=(app, key), daemon=True, name='queue-tidy-auto')
    thread.start()
    return thread


def auto_records(app, folders=None):
    """Move the copied non-note files of 구조 정리 records to the bin without being asked.

    folders: the record a worker just left, or None for every record (once, when the app starts).
    A record with a running worker is left alone; the copied notes and the record itself stay.
    Whatever happens here is only reported on the recovery panel."""
    tidy = _tidy(app)
    try:
        if _closing(app):
            return {'skipped': 'closing'}
        if not getattr(app, 'queue_tidy_auto', False):
            return {'skipped': 'not_served'}
        if not auto_enabled(app):
            return {'skipped': 'off'}
        with tidy.lock:
            if tidy.state in ('measuring', 'cleaning') or tidy.auto_running:
                return {'skipped': 'busy'}
            tidy.auto_running = True
        try:
            known = _records(app)
            if folders is not None:
                wanted = {str(Path(folder)) for folder in folders}
                known = [folder for folder in known if str(folder) in wanted]
            moved, sizes, failed, stop = [], dict.fromkeys(KINDS, 0), 0, lambda: _closing(app)
            # Two passes can fall into the same second (a worker ending right after the start-up pass).
            holder = _holder(app, '-auto-structure-' + os.urandom(3).hex())
            try:
                for folder in known:
                    if stop():
                        break
                    try:
                        with _record_lock(folder):
                            pass  # only a probe, as in the panel's pass
                        failed += _move_copies(folder, holder, stop, moved, sizes)
                    except BlockingIOError:
                        pass  # a check or an apply is running on it
                    except (OSError, ValueError):
                        failed += 1
            finally:
                value = _bin(app, holder, moved, sizes, failed)
            value['what'] = 'structure'
            if value['moved_folders'] or failed:
                with tidy.lock:
                    tidy.auto = value
                    if tidy.state == 'ready':
                        tidy.state, tidy.plan = 'idle', None  # the measured sizes no longer hold
            return value
        finally:
            with tidy.lock:
                tidy.auto_running = False
    except Exception:
        value = {'error': 'QUEUE_TIDY_FAILED', 'what': 'structure'}
        with tidy.lock:
            tidy.auto = value
        return value


def auto_records_later(app, folders=None):
    thread = threading.Thread(target=auto_records, args=(app, folders), daemon=True, name='queue-tidy-auto-structure')
    thread.start()
    return thread


def _mask(app):
    """What the automatic tidy of 개인정보 가리기 previews did in this app run, and the size of its database."""
    workspace = getattr(app, 'markdown_batch', None)
    try:
        return {'last': getattr(workspace, 'tidy_last', None), **workspace.storage()}
    except Exception:
        return None


def _run(app, tidy, task, done_state):
    try:
        value = task(app, tidy)
        with tidy.lock:
            if done_state == 'ready':
                tidy.plan, tidy.result = value, None
            else:
                tidy.result, tidy.plan = value, None
            tidy.state, tidy.error = done_state, None
    except Exception as exc:  # the worker thread reports, it never raises into nothing
        text = str(exc)
        with tidy.lock:
            tidy.state = 'failed'
            tidy.error = text if re.fullmatch(r'[A-Z][A-Z0-9_]{2,80}', text) else 'QUEUE_TIDY_FAILED'


def _start(app, tidy, task, state, done_state):
    tidy.state, tidy.error = state, None
    tidy.progress = {'done': 0, 'total': 0}
    tidy.thread = threading.Thread(target=_run, args=(app, tidy, task, done_state), daemon=True, name='queue-tidy')
    tidy.thread.start()


def _view(app, tidy):
    return {'state': tidy.state, 'error': tidy.error, 'progress': dict(tidy.progress), 'plan': tidy.plan,
            'result': tidy.result, 'work_active': work_active(app), 'deletes_anything': False,
            'kinds': list(KINDS), 'auto': {'enabled': auto_enabled(app), 'last': tidy.auto},
            'sent_bytes': sent_bytes(app), 'mask': _mask(app)}


def status(app, body):
    overview._keys(body, set())
    tidy = _tidy(app)
    with tidy.lock:
        return _view(app, tidy)


def measure(app, body):
    """Start measuring in the background; the screen polls status."""
    overview._keys(body, set())
    tidy = _tidy(app)
    with tidy.lock:
        if tidy.state not in ('measuring', 'cleaning'):
            _start(app, tidy, _measure, 'measuring', 'ready')
        return _view(app, tidy)


def clean(app, body):
    """Move what the last measurement found; asked for explicitly, never on a timer."""
    overview._keys(body, {'confirm'})
    if body.get('confirm') is not True:
        overview.fail('QUEUE_TIDY_CONFIRM_REQUIRED')
    tidy = _tidy(app)
    with tidy.lock:
        if tidy.state in ('measuring', 'cleaning'):
            overview.fail('QUEUE_TIDY_BUSY')
        if tidy.state != 'ready' or not tidy.plan or not tidy.plan['folders']:
            overview.fail('QUEUE_TIDY_MEASURE_FIRST')
        if work_active(app):
            overview.fail('QUEUE_TIDY_WORK_ACTIVE')
        _start(app, tidy, _clean, 'cleaning', 'done')
        return _view(app, tidy)
