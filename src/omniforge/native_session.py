"""Read-only identity and lifecycle for this explicitly owned local Mac host.

Opening the app never starts a conversion. The parent watcher only requests
the existing server's orderly shutdown; it does not signal another process.
"""
import hashlib
from contextlib import closing, nullcontext
import fcntl
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import threading
import time


def configure(app, owner=None, parent_pid=None, synthetic_root=None):
    if owner is None:
        if parent_pid is not None:
            raise ValueError('NATIVE_OWNER_REQUIRED')
        app.native_owner = None
        app.native_parent_pid = None
        app.native_input_root = None
        return
    if not isinstance(owner, str) or not re.fullmatch(r'[a-f0-9-]{32,36}', owner):
        raise ValueError('NATIVE_OWNER_INVALID')
    if isinstance(parent_pid, bool) or not isinstance(parent_pid, int) or parent_pid <= 1 or parent_pid != os.getppid():
        raise ValueError('NATIVE_PARENT_MISMATCH')
    if synthetic_root is None:
        raise ValueError('NATIVE_INPUT_SCOPE_REQUIRED')
    app.native_owner = owner
    app.native_parent_pid = parent_pid
    app.native_input_root = str(Path(synthetic_root).resolve(strict=True))


def parent_alive(app):
    # Reparenting is sufficient proof that the original host ended. PID reuse
    # cannot silently attach this server to a different application.
    return app.native_parent_pid is None or os.getppid() == app.native_parent_pid


def _error(exc):
    from .batch import safe_error
    code = getattr(exc, 'code', None)
    return code if isinstance(code, str) and re.fullmatch('[A-Z][A-Z0-9_]{0,100}', code) else safe_error(exc)


def _owned_workers(app):
    """Observe real owned processes/supervisors, independent of source folders."""
    active, unknown, details = False, False, []
    try:
        with getattr(app, 'lock', None) or nullcontext():
            records = list(getattr(app, 'workers', {}).items())
    except Exception as exc:
        return False, True, [{'worker_active': True, 'error': _error(exc)}]
    for key, record in records:
        try:
            process = record.get('process')
            thread = record.get('thread')
            if process is None:
                if not record.get('done', False): raise ValueError('NATIVE_WORKER_STATUS_UNKNOWN')
                live = False
            else:
                live = process.poll() is None
            supervising = bool(thread and thread.is_alive())
            active = active or live or supervising
            details.append({'id': key, 'worker_active': live or supervising,
                            'process_active': live, 'cleanup_active': supervising and not live})
        except Exception as exc:
            unknown = True
            details.append({'id': key, 'worker_active': True, 'error': _error(exc)})
    ai = getattr(app, 'ai_document', None)
    if ai is not None:
        try:
            ai_active = ai.is_active()
            active = active or ai_active
            details.append({'id':'ai-document', 'worker_active':ai_active})
        except Exception:
            unknown = True
            details.append({'id':'ai-document', 'worker_active':True, 'error':'AI_STATUS_UNKNOWN'})
    # These supervisors also own child processes and restarted request locks.
    # Their is_active contract includes the cleanup period, so native quit must
    # wait even after a conversion process has exited.
    for attribute, identity, error in (
            ('quality_jobs', 'quality-candidates', 'QUALITY_STATUS_UNKNOWN'),
            ('ai_connections', 'ai-connections', 'AI_CONNECTION_STATUS_UNKNOWN'),
            ('engine_tools', 'engine-tools', 'ENGINE_TOOL_STATUS_UNKNOWN')):
        try:
            supervisor = getattr(app, attribute, None)
            if supervisor is None:
                continue  # Preserve lightweight and pre-feature hosts.
            tool_active = supervisor.is_active()
            if not isinstance(tool_active, bool):
                raise ValueError(error)
            active = active or tool_active
            details.append({'id': identity, 'worker_active': tool_active})
        except Exception:
            unknown = True
            details.append({'id': identity, 'worker_active': True, 'error': error})
    for attribute,prefix in (('note_job_threads','note-job'),('structure_threads','structure')):
        for key,thread in list(getattr(app,attribute,{}).items()):
            live=thread.is_alive();active=active or live
            details.append({'id':prefix+'-'+key,'worker_active':live})
    return active, unknown, details


def _queue_lock(queue, counts):
    """Inspect an existing lock only; lifecycle observation creates no files."""
    from . import convert as core
    path = core.safe_path(queue / 'worker.lock', queue)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return False, bool(counts.get('running', 0))
    try:
        try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: return True, False
        return False, False
    finally: os.close(fd)


_QUEUE_CACHE_LOCK = threading.Lock()


# A queue file changed this recently is not remembered yet: a disk that keeps whole seconds
# could hide a second change made within the same second behind an unchanged size and time.
_SETTLE_NS = 2_000_000_000


def _change_counter(path):
    """SQLite's own count of commits (header bytes 24-27), read without opening a connection."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try: return os.pread(fd, 4, 24)
    finally: os.close(fd)


def _queue_signature(paths):
    """Device, inode, size and times of each file (None when missing); None when one of them cannot be trusted.

    A queue database also gives its change counter, which every commit raises
    even when the size and the recorded times stay the same.
    """
    out = []
    for path in paths:
        try: info = os.lstat(path)
        except FileNotFoundError:
            out.append(None); continue
        except OSError: return None
        if stat.S_ISLNK(info.st_mode): return None
        entry = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        if stat.S_ISREG(info.st_mode) and os.path.basename(path) == 'queue.sqlite':
            try: entry += (_change_counter(path),)
            except OSError: return None
        out.append(entry)
    return tuple(out)


def _settled(signature, now_ns=None):
    """True when none of the files was changed within the last _SETTLE_NS."""
    now_ns = time.time_ns() if now_ns is None else now_ns
    # A time far in the future is not 'a moment ago': such a file would otherwise never be remembered.
    return all(entry is None or abs(now_ns - max(entry[3], entry[4])) >= _SETTLE_NS for entry in signature)


def _queue_cache(app):
    try: return app.__dict__.setdefault('_native_queue_cache', {})
    except AttributeError: return {}


def _lifecycle_queues(app, cached=False):
    """Read queue metadata without requiring a surviving input or output root.

    Content validation failures are retained per queue, while an unreadable
    registry, queue database or worker lock keeps shutdown fail closed.

    The native host asks every second and a state keeps every past queue (100+).
    What a queue's own files say (job counts, recorded state, which library owns
    it) is remembered per queue and read again only when one of those files, or
    the queue folder itself, changed. Whether a worker holds the lock and whether
    the library's folders are still there are looked at on every call. Only the
    status served over HTTP asks with cached=True (the host's menu, a folder drop
    and its question before quitting, all of which turn on worker_active, never
    remembered). prepare_quit and the check that work stopped read everything
    again and remember nothing.
    """
    from . import convert as core
    if not hasattr(app, 'db'):
        # Lightweight hosts used by tests/other callers retain their contract.
        try: return app.library_queues()['items'], [], False
        except Exception as exc: return [], [{'error': _error(exc)}], True
    summary, errors, unknown, checked = [], [], False, {}
    try:
        with app.db() as db:
            rows = db.execute('SELECT id,path FROM queues WHERE path IS NOT NULL ORDER BY created_at DESC').fetchall()
    except Exception as exc: return [], [{'error': _error(exc)}], True
    fresh = not cached
    cache = {} if fresh else _queue_cache(app)
    seen = set()
    for row in rows:
        key = row['id']
        value = {'id': key, 'state': 'unavailable', 'worker_active': False,
                 'total': None, 'counts': {}, 'verification': 'metadata_only'}
        try:
            if not isinstance(key, str) or not re.fullmatch('[a-f0-9]{32}', key): raise ValueError('INVALID_QUEUE_ID')
            seen.add(key)
            with _QUEUE_CACHE_LOCK: known = cache.get(key)
            if known is not None and (known['row'] != (row['path'], str(app.root), str(app.libraries.root))
                                      or _queue_signature(known['files']) != known['signature']):
                known = None
                with _QUEUE_CACHE_LOCK: cache.pop(key, None)
            before = None
            if known is not None:
                queue, counts, control = known['queue'], dict(known['counts']), known['control']
            else:
                queue_root = app.root / 'queues'
                queue = core.safe_path(Path(row['path']), queue_root)
                if not queue.parent.samefile(queue_root) or not re.fullmatch('run-[0-9]+', queue.name):
                    raise ValueError('QUEUE_PATH_INVALID')
                queue_db = core.safe_path(queue / 'queue.sqlite', queue)
                # The folder holding all queues is watched too: were it swapped for a link, nothing is reused.
                watched = [queue_root, queue, queue_db, queue / 'queue.sqlite-journal', queue / 'queue.sqlite-wal',
                           queue / 'library.json', queue / 'queue-created.json']
                before = _queue_signature(watched)
                # mode=ro never creates a missing DB or writes journal metadata.
                with closing(sqlite3.connect(queue_db.as_uri() + '?mode=ro', uri=True, timeout=1)) as qdb:
                    qdb.execute('PRAGMA query_only=ON')
                    counts = dict(qdb.execute('SELECT state,COUNT(*) FROM jobs GROUP BY state'))
                    control = qdb.execute('SELECT state FROM control WHERE id=1').fetchone()
                if control is None: raise ValueError('QUEUE_CONTROL_UNAVAILABLE')
                control = control[0]
            value.update(counts=counts, total=sum(counts.values()), recorded_state=control, state=control)
            if known is not None:
                # The folder is the one already checked (same device and inode, not a link): only the lock is looked at.
                try: fd = os.open(queue / 'worker.lock', os.O_RDONLY | os.O_NOFOLLOW)
                except FileNotFoundError: locked, lock_unknown = False, bool(counts.get('running', 0))
                else:
                    try:
                        try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        except BlockingIOError: locked, lock_unknown = True, False
                        else: locked, lock_unknown = False, False
                    finally: os.close(fd)
            else:
                locked, lock_unknown = _queue_lock(queue, counts)
            value['worker_active'] = locked
            unknown = unknown or lock_unknown
            if lock_unknown: value['lifecycle_error'] = 'NATIVE_QUEUE_LOCK_STATUS_UNKNOWN'
            library, owner_error, ownership_verified = None, None, False
            if known is not None:
                library, ownership_verified = known['library'], known['library'] is not None
            else:
                marker = core.safe_path(queue / 'library.json', queue)
                if marker.exists():
                    try:
                        # Use the already-owned manager; constructing a new one
                        # would create missing directories during observation.
                        binding = json.loads(marker.read_text())
                        frozen_path = core.safe_path(queue / 'queue-created.json', queue)
                        frozen = json.loads(frozen_path.read_text())
                        if (binding.get('schema') != 'omniforge.library-queue.v1' or binding.get('queue_id') != key
                                or frozen.get('queue_id') != key or frozen.get('library_sha256') != core.digest(marker)
                                or binding.get('state_root') != str(app.root)):
                            raise ValueError('LIBRARY_QUEUE_OWNER_CHANGED')
                        registration = core.safe_path(app.libraries.root / binding['library_id'] / 'registration.json', app.libraries.root)
                        watched.append(registration)
                        registered = _queue_signature([registration])
                        before = None if before is None or registered is None else before + registered
                        if core.digest(registration) != binding['registration_sha256']:
                            raise ValueError('LIBRARY_OWNER_CHANGED')
                        if json.loads(registration.read_text()).get('id') != binding['library_id']:
                            raise ValueError('LIBRARY_OWNER_CHANGED')
                        ownership_verified = True
                        library = binding['library_id']
                    except Exception as exc:
                        owner_error = exc
                if owner_error is None and not fresh and before is not None and _settled(before) and _queue_signature(watched) == before:
                    # Nothing moved while it was read, nor just before: remember it. A queue with an error is read again every time.
                    with _QUEUE_CACHE_LOCK:
                        cache[key] = {'row': (row['path'], str(app.root), str(app.libraries.root)), 'queue': queue,
                                      'files': list(watched), 'signature': before, 'counts': dict(counts),
                                      'control': control, 'library': library}
            if library is not None or owner_error is not None:
                try:
                    if owner_error is not None: raise owner_error
                    # Missing input/output directories are distinct from queue
                    # ownership corruption and must not prevent an idle quit.
                    # Queues of one library share one check within this status call.
                    if library not in checked:
                        try:
                            app.libraries.config(library)
                            checked[library] = None
                        except Exception as exc:
                            checked[library] = exc
                    if checked[library] is not None:
                        raise checked[library]
                except Exception as exc:
                    value.update(state='unavailable', error=_error(exc))
                    errors.append({'id': key, 'error': value['error'], 'ownership_verified': ownership_verified})
            if value['state'] == 'running' and not locked:
                value['state'] = 'interrupted'
        except Exception as exc:
            with _QUEUE_CACHE_LOCK: cache.pop(key, None)
            value.update(state='unavailable', worker_active=True, lifecycle_error=_error(exc))
            errors.append({'id': key, 'error': value['lifecycle_error']})
            unknown = True
        summary.append(value)
    with _QUEUE_CACHE_LOCK:
        for key in [k for k in cache if k not in seen]: del cache[key]
    return summary, errors, unknown


_FINGERPRINT_LOCK = threading.Lock()
_FINGERPRINT = {}
FINGERPRINT_RECHECK = 5.0


def code_fingerprint(candidate):
    """Digest of the candidate's code, re-hashed only when a file's device, inode, size or times (ctime included) changed.

    The native host polls status every second; hashing every source file each time
    made one slow status call cost as much as the work it reports on. Files are
    looked at again at most every FINGERPRINT_RECHECK seconds, so a code change is
    still reported, a few seconds later at most.
    """
    now = time.monotonic()
    with _FINGERPRINT_LOCK:
        if _FINGERPRINT.get('root') == str(candidate) and now - _FINGERPRINT['checked'] < FINGERPRINT_RECHECK:
            return _FINGERPRINT['value']
    files = []
    for p in sorted((candidate / 'omniforge').rglob('*')):
        if p.suffix in ('.py', '.js', '.mjs', '.html', '.css'):
            try:
                info = p.stat()
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                files.append((p, (p.relative_to(candidate).as_posix(), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)))
    entry = candidate / 'run_omniforge.py'
    info = entry.stat()
    signature = (str(candidate), tuple(sig for _, sig in files), (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
    with _FINGERPRINT_LOCK:
        if _FINGERPRINT.get('signature') == signature:
            _FINGERPRINT['checked'] = now
            return _FINGERPRINT['value']
    fingerprint = hashlib.sha256()
    for p, (name, *_) in files:
        fingerprint.update(name.encode())
        fingerprint.update(hashlib.sha256(p.read_bytes()).digest())
    value = (fingerprint.hexdigest(), hashlib.sha256(entry.read_bytes()).hexdigest())
    with _FINGERPRINT_LOCK:
        _FINGERPRINT.update(signature=signature, value=value, root=str(candidate), checked=now)
    return value


def _live_threads(owner, attribute):
    """Keys of the live threads in owner.<attribute>, read without the owner's lock.

    A note preview holds markdown_batch.lock for its whole run (40+ s on an
    85,000-file vault) and the host gives up on status after two seconds. Copying
    the dict needs no lock; a thread registered a moment later shows on the next
    poll, exactly as it would after a locked read.
    """
    for _ in range(3):
        try:items = list(getattr(owner, attribute, {}).items())
        except RuntimeError:continue  # changed size while copied (free-threaded build)
        return [key for key, thread in items if thread.is_alive()]
    raise RuntimeError('NATIVE_WORKER_STATUS_UNKNOWN')


def status(app, cached=False):
    """cached=True (the status served over HTTP) reuses what a queue's unchanged files said; prepare_quit reads all again."""
    from . import convert as core
    candidate = Path(__file__).resolve().parents[1]
    owned_active, owned_unknown, owned = _owned_workers(app)
    queues, queue_errors, queue_unknown = _lifecycle_queues(app, True) if cached else _lifecycle_queues(app)
    summary = []
    for q in queues:
        counts = q.get('counts', {})
        remaining = sum(counts.get(k, 0) for k in ('waiting', 'running', 'cancelled', 'interrupted'))
        summary.append({k: q.get(k) for k in ('id', 'state', 'worker_active', 'total', 'counts', 'recorded_state', 'verification', 'error', 'lifecycle_error') if k in q} | {'remaining': remaining})
    workspace = getattr(app, 'markdown_batch', None)
    md_count, md_ids, md_unknown = 0, [], False
    if workspace is not None:
        try:
            alive = _live_threads(workspace, 'threads')
            md_count, md_ids = len(alive), alive[:20]
        except Exception:
            md_unknown = True
    try:note_ids,note_unknown=_live_threads(app,'note_job_threads'),False
    except Exception:note_ids,note_unknown=[],True
    code_sha256, entrypoint_sha256 = code_fingerprint(candidate)
    return {'schema': 'omniforge.native-session.v1', 'nonce': getattr(app, 'native_owner', None),
            'pid': os.getpid(), 'parent_pid': getattr(app, 'native_parent_pid', None),
            'candidate_root': str(candidate), 'code_sha256': code_sha256,
            'entrypoint_sha256': entrypoint_sha256,
            'state_root': str(app.root.resolve()),
            'state_project_root': str(getattr(core, 'STATE_PROJECT_ROOT', core.PROJECT)),
            'synthetic_input_root': getattr(app, 'native_input_root', None),
            'queues': summary, 'queue_errors': queue_errors, 'owned_workers': owned,
            'worker_state_unknown': owned_unknown or queue_unknown or md_unknown or note_unknown,
            'worker_active': owned_active or owned_unknown or queue_unknown or md_unknown or note_unknown or any(q.get('worker_active') for q in summary) or md_count > 0 or bool(note_ids),
            'markdown_batch_workers': {'active_count': md_count, 'active_job_ids': md_ids,
                                       'truncated': md_count > len(md_ids), 'state_unknown': md_unknown},
            'note_operation_workers': {'active_count':len(note_ids),'active_job_ids':note_ids[:20]},
            'auto_resume': False,
            'shutdown_state': getattr(app, 'lifecycle_state', 'idle'),
            'shutdown_error': getattr(app, 'lifecycle_error', None),
            'new_work_blocked': bool(getattr(app, 'closing', False))}
