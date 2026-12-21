"""Read-only computations that screens poll: one at a time, never stale.

A caller that arrives while a computation runs waits for the next run, which
starts after it arrived, so the shared answer is never older than the request.
Callers that arrive during that next wait share it too. Work is therefore at
most one run plus one queued run per key, however often the screen asks.
Nothing here caches across requests or touches user files.
"""
from collections import OrderedDict
import copy
import threading
import time


class Busy(Exception):
    """The shared computation did not finish within the caller's wait."""


class Stopping(Busy):
    """The server began to stop while the caller waited; the read is dropped."""


def _copy(error):
    # Each waiting thread raises its own copy, so tracebacks do not pile up on one object.
    try:
        return copy.copy(error).with_traceback(None)
    except Exception:
        return error


class Coalesced:
    def __init__(self):
        self.cond = threading.Condition()
        self.running = False
        self.started = 0
        self.finished = 0
        self.outcome = (None, None)

    def run(self, compute, wait, stopping=lambda: False):
        deadline = time.monotonic() + wait
        with self.cond:
            ticket = self.started + 1  # the first run that starts after this request
            while True:
                if self.finished >= ticket:
                    value, error = self.outcome
                    if error is not None:
                        raise _copy(error)
                    return value
                if stopping():
                    raise Stopping()
                if not self.running:
                    self.running = True
                    self.started += 1
                    mine = self.started
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise Busy()
                self.cond.wait(min(remaining, .2))
        value, error = None, Busy()  # if compute ends by a BaseException, waiters see Busy, never a value
        try:
            value = compute()
            error = None
        except Exception as exc:  # shared with the callers waiting on this run
            error = exc
        finally:
            with self.cond:
                self.running = False
                self.finished = mine
                self.outcome = (value, error)
                self.cond.notify_all()
        if error is not None:
            raise error
        return value


class Gate:
    """Coalesced runs per key, with at most `limit` different keys computing at once."""

    def __init__(self, limit, keys=64):
        self.lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(limit)
        self.runs = OrderedDict()
        self.keys = keys

    def _for(self, key):
        with self.lock:
            run = self.runs.pop(key, None) or Coalesced()
            self.runs[key] = run
            while len(self.runs) > self.keys:
                self.runs.popitem(last=False)
            return run

    def run(self, key, compute, wait, stopping=lambda: False):
        deadline = time.monotonic() + wait

        def limited():
            while not self.slots.acquire(timeout=min(.2, max(0.0, deadline - time.monotonic()))):
                if stopping():
                    raise Stopping()
                if time.monotonic() >= deadline:
                    raise Busy()
            try:
                return compute()
            finally:
                self.slots.release()
        return self._for(key).run(limited, wait, stopping)


def gate(owner, name, limit, keys=64):
    """The Gate stored on owner (an Application) under name, created once."""
    lock = getattr(owner, 'lock', None)
    with lock if lock is not None else threading.Lock():
        found = getattr(owner, name, None)
        if found is None:
            found = Gate(limit, keys)
            setattr(owner, name, found)
        return found
