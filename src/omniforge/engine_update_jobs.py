"""The engine update screen's side of engine_updates: one job at a time, started only by the user's buttons.

A request names an engine and a version and nothing else. Addresses, paths and hashes never come from the screen:
engine_updates takes them from the approval list and checks the version against it again.
The network is used by 'check' (the approval list) and 'install' (the approved package) only.

An engine is bound when the app starts, and every conversion process binds it again when it starts. After the
selection changes, a conversion started by this run would mix two engines, so `guard` refuses it until the app
has been opened again (restart_required).
"""
import http.client
import threading

from . import engine_approvals as approvals, engine_updates as updates
from .problems import Problem


def _keys(body, allowed):
    if not isinstance(body, dict) or set(body) != allowed:
        raise Problem(400, 'INVALID_REQUEST_FIELDS')


def _engine(body):
    engine = body['engine']
    if not isinstance(engine, str) or engine not in approvals.ENGINES:
        raise Problem(400, 'ENGINE_UPDATE_UNKNOWN_ENGINE')
    return engine


# How long one request may take before the job gives up. A network that swallows connections without refusing
# them would otherwise keep "받는 중" on screen (and, for an install, conversions refused) for many minutes.
SMALL_FETCH_SECONDS, PACKAGE_FETCH_SECONDS = 30, 300


def bounded_fetch(url, hosts, maximum):
    """tools._fetch (official HTTPS hosts only) with a limit on the whole request, not on each socket step.

    A request that outlives the limit is left to end on its own; what it returns is dropped, and it writes nothing.
    """
    from . import tools
    box = {}
    def work():
        try: box['data'] = tools._fetch(url, hosts, maximum)
        except http.client.HTTPException as exc: box['error'] = OSError(type(exc).__name__)  # a broken answer is a failed download
        except BaseException as exc: box['error'] = exc
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(SMALL_FETCH_SECONDS if maximum <= 4 * 1024 * 1024 else PACKAGE_FETCH_SECONDS)
    if thread.is_alive(): raise OSError('ENGINE_UPDATE_FETCH_TIMED_OUT')
    if 'error' in box: raise box['error']
    return box['data']


class Jobs:
    def __init__(self, app):
        self.app = app
        self.lock = threading.Lock()
        self.thread = None
        self.job = None      # the last job: {'action', 'engine', 'version', 'state': running|done|failed, 'error'}
        self.cache = None    # (signature, engine_updates.state): state hashes every installed file, so it is not recomputed per poll
        self.fetch = bounded_fetch  # tests put a stand-in registry here
        self.place = None    # tests: (updates root, function returning the runtimes) in place of the installed app's
        self.started = None  # the versions this run of the app bound when it started

    def _place(self):
        if self.place is not None: return self.place
        from . import portable
        active = portable.ACTIVE_UPDATES
        # Outside the installed app there are no bundled runtimes to run a downloaded engine with: look, do not install.
        if active is None: return self.app.root / 'engine-updates', None
        return active['root'], lambda: portable.update_runtimes(active['resources'], active['manifest'])

    def _signature(self, root):
        """Changes whenever the selection or the fetched list is rewritten, by this process or any other. Cheap."""
        marks = []
        for name in ('selected.json', 'approvals.json'):
            try: info = (root / name).lstat(); marks.append((info.st_ino, info.st_size, info.st_mtime_ns))
            except OSError: marks.append(None)
        return tuple(marks)

    def _state(self, fresh):
        root = self._place()[0]
        signature = self._signature(root)  # taken before reading: a write during the read makes the next look recompute
        with self.lock: cached = None if fresh or self.cache is None or self.cache[0] != signature else self.cache[1]
        value = cached or updates.state(root)
        # Which installation, not only which version: the same version downloaded again lives in another folder.
        bound = {row['id']: (row['version'], row['attempt']) for row in value['engines']}
        with self.lock:
            if cached is None: self.cache = (signature, value)
            if self.started is None: self.started = bound
            return value, bound != self.started

    def _running(self):
        return bool(self.thread and self.thread.is_alive())

    def status(self):
        with self.lock:
            running, job = self._running(), dict(self.job) if self.job else None
        value, restart = self._state(fresh=not running)
        return {**value, 'job': job, 'busy': running, 'restart_required': restart,
                'can_install': self._place()[1] is not None}

    def guard(self):
        """Refuse to start a conversion while an engine is being replaced, or after one was until the app restarts."""
        with self.lock:
            if self._running() and self.job['action'] == 'install': raise Problem(409, 'ENGINE_UPDATE_ACTIVE')
        if self._state(fresh=False)[1]: raise Problem(409, 'ENGINE_UPDATE_RESTART_REQUIRED')

    def _begin(self, action, engine=None, version=None):
        app = self.app
        self._state(fresh=False)  # the versions bound at start are recorded before anything changes them
        with app.lock:
            if app.closing: raise Problem(503, 'SERVER_STOPPING')
            with self.lock:
                if self._running(): raise Problem(409, 'ENGINE_UPDATE_ALREADY_RUNNING')
            if action == 'install' and app.engine_work_active(): raise Problem(409, 'WORKER_ALREADY_ACTIVE')
            with self.lock:
                self.job = {'action': action, 'engine': engine, 'version': version, 'state': 'running', 'error': None}
                self.thread = threading.Thread(target=self._run, args=(action, engine, version), daemon=True)
                self.thread.start()
        return self.status()

    def _run(self, action, engine, version):
        error = None
        try:
            root, runtimes = self._place()
            if action == 'check':
                updates.fetch_list(root, fetch=self.fetch)
            else:
                # A version already downloaded and still exactly as approved is selected again without the network.
                try: updates.select(root, engine, version)
                except ValueError: updates.install(root, engine, version, fetch=self.fetch, **runtimes())
        except BaseException as exc:
            # Nothing was selected: engine_updates writes the selection last. What was downloaded stays, unused.
            error = updates._code(exc)
        finally:
            with self.lock:
                self.job = {**self.job, 'state': 'failed' if error else 'done', 'error': error}
                self.cache = None

    def check(self, body):
        _keys(body, set())
        return self._begin('check')

    def install(self, body):
        _keys(body, {'engine', 'version'})
        engine, version = _engine(body), body['version']
        if not isinstance(version, str) or not approvals._VERSION.fullmatch(version):
            raise Problem(400, 'ENGINE_UPDATE_VERSION_INVALID')
        root, runtimes = self._place()
        if runtimes is None: raise Problem(409, 'ENGINE_UPDATE_APP_ONLY')
        reason = updates.usable(engine, approvals.entry(engine, version, updates.fetched_list(root)))
        if reason: raise Problem(409, 'ENGINE_UPDATE_' + reason)
        return self._begin('install', engine, version)

    def revert(self, body):
        _keys(body, {'engine'})
        engine, app = _engine(body), self.app
        self._state(fresh=False)
        with app.lock:
            if app.closing: raise Problem(503, 'SERVER_STOPPING')
            with self.lock:
                if self._running(): raise Problem(409, 'ENGINE_UPDATE_ALREADY_RUNNING')
            if app.engine_work_active(): raise Problem(409, 'WORKER_ALREADY_ACTIVE')
            try: updates.select(self._place()[0], engine, None)
            except Exception as exc: raise Problem(409, updates._code(exc)) from None
            with self.lock: self.cache = None
        return self.status()
