"""Person names found by a small model on this Mac, beside the rules of name_detection.py. Never a decision: a
place only the model found is a candidate that starts unticked, and the user picks.

One worker process (name_model_worker.py, network denied by the system) serves every running preview and ends
with the last of them. Only places are kept, in memory, never a name. Where the model cannot be used the
preview goes on with the rules alone and says so (codes in REASONS).
"""
from bisect import bisect_left
from collections import OrderedDict
import json
import os
from pathlib import Path
import re
import select
import signal
import subprocess
import sys
import threading
import time

from . import name_detection, name_variants
from .process import network_denied

USED = 'used'
# Why a note was read by the rules alone.
REASONS = ('NOT_INSTALLED', 'NETWORK_OPEN', 'FILES_CHANGED', 'LOAD_FAILED', 'START_FAILED', 'NOTE_FAILED', 'NOTE_TOO_LARGE', 'TIMEOUT', 'STOPPED')
MAX_NOTE_BYTES = 4_000_000
START_SECONDS = 60
NOTE_SECONDS, BYTES_PER_SECOND = 60, 1000      # slow on purpose: about a twentieth of what an M-series Mac reads
KEPT_NOTES = 5000
_NAME = re.compile('[가-힣](?:[ \t]?[가-힣]){1,4}')
# What the model sometimes takes in behind a name: 김가상은, 김가상 교장선생님께서는.
_TAIL = re.compile('[ \t]?(?:(?:학생|담임|선생|교사|강사|교수|교장|교감|부장|박사|팀장|과장)[ \t]?)*(?:님|씨)?'
                   '(?:께서|에게서|에게|한테서|한테|에서|으로|까지|부터|처럼|보다|이랑|이나|께|로|랑)?(?:은|는|이|가|을|를|의|과|와|도|만)?$')


def folder():
    """Where the model and its libraries are: beside the app's own Python, or OMNIFORGE_NAME_MODEL in development.

    The app ships them in its checked payload, so there the variable is never read: it could name unchecked code."""
    # <Resources>/candidate/omniforge/name_model.py -> <Resources>/runtime/name-model
    root = Path(__file__).resolve().parents[2]; shipped = root / 'runtime/name-model'
    given = os.environ.get('OMNIFORGE_NAME_MODEL')
    return Path(given) if given and not (root / 'portable-payload.json').exists() else shipped


def installed(): return (folder() / 'model/model.int8.onnx').is_file()


class Unavailable(RuntimeError):
    """The model did not read this note; str() is one of REASONS."""


class Stopped(RuntimeError):
    """The preview was cancelled."""


class _Worker:
    def __init__(self, stopped):
        if not installed(): raise Unavailable('NOT_INSTALLED')
        env = {k: v for k, v in os.environ.items() if k in ('HOME', 'TMPDIR', 'LANG')}
        env.update(PATH='/usr/bin:/bin', ORT_DISABLE_TELEMETRY='1')
        command = [sys.executable, '-I', '-S', '-B', str(Path(__file__).resolve().with_name('name_model_worker.py')), str(folder())]
        try:
            self.process = subprocess.Popen(network_denied(command), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=subprocess.DEVNULL, env=env, start_new_session=True, close_fds=True)
        except OSError: raise Unavailable('START_FAILED') from None
        os.set_blocking(self.process.stdin.fileno(), False)
        self.pending = b''
        try:
            answer = self._answer(stopped, START_SECONDS)
            if answer.get('ready') is not True: raise Unavailable(answer.get('error') if answer.get('error') in REASONS else 'START_FAILED')
        except Unavailable as exc:
            self.close(); raise Unavailable('START_FAILED' if str(exc) == 'STOPPED' else str(exc)) from None
        except BaseException: self.close(); raise

    def _answer(self, stopped, seconds, data=b''):
        """Send data and read one line back, watching for a cancel, a time limit and a worker that has ended."""
        deadline = time.monotonic() + seconds; view = memoryview(data)
        reader, writer = self.process.stdout.fileno(), self.process.stdin.fileno()
        while True:
            if stopped(): raise Stopped()
            if time.monotonic() >= deadline: raise Unavailable('TIMEOUT')
            readable, writable, _ = select.select([reader], [writer] if view else [], [], 0.1)
            if writable:
                try: view = view[os.write(writer, view[:65536]):]
                except BlockingIOError: pass
                except OSError: raise Unavailable('STOPPED') from None
            if readable:
                got = os.read(reader, 65536)
                if not got: raise Unavailable('STOPPED')
                self.pending += got
                if b'\n' in got:
                    line, self.pending = self.pending.split(b'\n', 1)
                    try: value = json.loads(line)
                    except ValueError: value = None
                    if not isinstance(value, dict): raise Unavailable('STOPPED')
                    return value

    def spans(self, data, stopped):
        answer = self._answer(stopped, NOTE_SECONDS + len(data) / BYTES_PER_SECOND, json.dumps({'bytes': len(data)}).encode() + b'\n' + data)
        rows = answer.get('spans')
        if rows is None: raise Unavailable('NOTE_FAILED')
        if (not isinstance(rows, list) or any(not isinstance(r, list) or len(r) != 2 or any(type(x) is not int for x in r)
                                              or not 0 <= r[0] < r[1] <= len(data) for r in rows)): raise Unavailable('STOPPED')
        return tuple((a, b) for a, b in rows)

    def close(self):
        try: os.killpg(self.process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError): pass
        for pipe in (self.process.stdin, self.process.stdout):
            try: pipe.close()
            except OSError: pass
        try: self.process.wait(timeout=10)
        except subprocess.TimeoutExpired: pass


_LOCK = threading.Lock()        # one note at a time, whichever preview it belongs to
_USERS = threading.Lock()
_users = 0
_worker = None
_kept = OrderedDict()           # {sha256 of a note: its places in bytes}


class Session:
    """The model for one preview. `with Session(event.is_set) as model: model.spans(sha, data)`"""

    def __init__(self, stopped): self.stopped = stopped; self.refused = ''; self.failures = 0

    def __enter__(self):
        global _users
        with _USERS: _users += 1
        return self

    def __exit__(self, *_):
        global _users, _worker
        # Counted down first: a preview that begins now finds no worker and starts its own.
        with _USERS:
            _users -= 1
            if _users: return
        while not _LOCK.acquire(timeout=0.2):
            with _USERS:
                if _users: return
        try:
            with _USERS:
                if _users: return
            if _worker: _worker.close(); _worker = None
        finally: _LOCK.release()

    def spans(self, sha, data):
        """The places of names in one note, in bytes. Unavailable(code) when the model did not read it."""
        global _worker
        if self.refused: raise Unavailable(self.refused)
        if len(data) > MAX_NOTE_BYTES: raise Unavailable('NOTE_TOO_LARGE')
        while not _LOCK.acquire(timeout=0.1):
            if self.stopped(): raise Stopped()
        try:
            if sha in _kept: _kept.move_to_end(sha); return _kept[sha]
            if _worker is None:
                try: _worker = _Worker(self.stopped)
                except Unavailable as exc: self.refused = str(exc); raise     # it will not start for the next note either
            try: found = _worker.spans(data, self.stopped)
            except BaseException as exc:
                if not (isinstance(exc, Unavailable) and str(exc) == 'NOTE_FAILED'): _worker.close(); _worker = None
                if isinstance(exc, Unavailable) and str(exc) in ('TIMEOUT', 'STOPPED'):
                    self.failures += 1
                    if self.failures >= 3: self.refused = str(exc)      # not another long wait for every note left
                raise
            _kept[sha] = found
            while len(_kept) > KEPT_NOTES: _kept.popitem(last=False)
            return found
        finally: _LOCK.release()


def tidy(text):
    """How many characters of a place the model found are the name itself; 0 when it cannot be a Korean name."""
    for end in dict.fromkeys((_TAIL.search(text).start(), len(text))):
        name = re.sub('[ \t]', '', text[:end])
        # 서은 is a name and not 서 + 은, nor 남궁다은 남궁다 + 은: cut only what leaves a surname and two syllables.
        if end < len(text) and len((name_variants.split(name) or ('', ''))[1]) < 2: continue
        if _NAME.fullmatch(text[:end]) and name not in name_detection._NON_NAMES: return end
        return 0
    return 0


def merge(text, base, offsets, findings, spans):
    """The rules' findings of one block and, where no rule found anything, the model's: sorted (start, end, reason).

    offsets[i]: the byte at which character i of the block starts; spans: the model's places in the whole note."""
    found = list(findings); taken = [(a, b) for a, b, _ in found]
    low = bisect_left(spans, (base, 0))
    for start, end in spans[low:]:
        if start - base >= offsets[-1]: break
        if end - base > offsets[-1]: continue
        a, b = bisect_left(offsets, start - base), bisect_left(offsets, end - base)
        while a < b and text[a] in ' \t': a += 1
        b = a + tidy(text[a:b])
        if a < b and not any(a < q and p < b for p, q in taken): found.append((a, b, 'model')); taken.append((a, b))
    return sorted(found)
