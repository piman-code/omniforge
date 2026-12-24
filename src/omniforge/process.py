"""Run an owned child with cancellation and parent-death cleanup.

The guardian, not the queue worker, owns the converter process. A pipe with its
only writer in the queue worker lets the guardian notice a killed worker. This
is process cleanup, not a filesystem or network sandbox.
"""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
import json
import math
import os
from pathlib import Path
import select
import signal
import stat
import subprocess
import sys
import time
import threading
from typing import Callable


class Cancelled(RuntimeError):
    """The caller cancelled this conversion before it finished."""


_POLL_SECONDS = 0.05
_TERM_GRACE_SECONDS = 0.5
_CLEANUP_SECONDS = 10.0
_OFFLINE_ORCHESTRATION = 0


@contextmanager
def offline_orchestration():
    """Local trusted orchestration, with network-denied external engine leaves.

    macOS sandbox inheritance can prevent a nested ps monitor collecting RSS.
    Keep orchestration and monitors outside that OS profile; deny network API
    construction/DNS here and apply the OS denial just before engine exec.
    This is scoped to a fresh owned worker, never installed in the UI server.
    """
    global _OFFLINE_ORCHESTRATION
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError('PROCESS_OFFLINE_MAIN_THREAD_REQUIRED')
    import socket
    if _OFFLINE_ORCHESTRATION:
        _OFFLINE_ORCHESTRATION+=1
        try:yield
        finally:_OFFLINE_ORCHESTRATION-=1
        return
    names=('socket','getaddrinfo','gethostbyname','gethostbyname_ex','gethostbyaddr','getnameinfo','create_connection')
    originals={name:getattr(socket,name) for name in names}
    class LocalSocket(originals['socket']):
        def __init__(self,family=socket.AF_INET,type=socket.SOCK_STREAM,proto=0,fileno=None):
            if family != socket.AF_UNIX or fileno is not None:
                raise RuntimeError('PROCESS_ORCHESTRATION_NETWORK_DENIED')
            super().__init__(family,type,proto)
    def denied(*args,**kwargs):raise RuntimeError('PROCESS_ORCHESTRATION_NETWORK_DENIED')
    socket.socket=LocalSocket
    for name in names[1:]:setattr(socket,name,denied)
    _OFFLINE_ORCHESTRATION=1
    try:yield
    finally:
        _OFFLINE_ORCHESTRATION=0
        for name,value in originals.items():setattr(socket,name,value)


def _monitored_helper(command):
    """Only exact project workers whose own protocol owns native RSS startup."""
    if not command or Path(command[0]).resolve()!=Path(sys.executable).resolve():return False
    index=1
    while index<len(command) and command[index] in ('-I','-S','-B'):index+=1
    if index>=len(command):return False
    script=Path(command[index]).absolute()
    permitted={'native_inspection_worker.py','source_render_worker.py','pdf_chunks.py','quality_jobs.py','engine_tool_jobs.py'}
    if script.name not in permitted or script.parent!=Path(__file__).resolve().parent:return False
    if not script.is_file() or any(path.is_symlink() for path in (script,*script.parents)):
        raise ValueError('PROCESS_MONITORED_HELPER_PATH_INVALID')
    return True


def _network_leaf(command):
    """Apply the existing deny-network policy after all RSS monitors start."""
    if not command or not all(isinstance(part,str) for part in command):
        raise ValueError('PROCESS_COMMAND_REQUIRED')
    library=ctypes.CDLL('/usr/lib/libsandbox.1.dylib')
    initialise=library.sandbox_init
    initialise.argtypes=[ctypes.c_char_p,ctypes.c_uint64,ctypes.POINTER(ctypes.c_char_p)]
    initialise.restype=ctypes.c_int
    error=ctypes.c_char_p()
    code=initialise(b'(version 1)(allow default)(deny network*)',0,ctypes.byref(error))
    if error.value:
        free=library.sandbox_free_error;free.argtypes=[ctypes.c_char_p];free(error)
    if code:raise RuntimeError('PROCESS_NETWORK_LEAF_SANDBOX_UNAVAILABLE')
    os.execvpe(command[0],command,os.environ)


def network_denied(command):
    """The same command, started through the network leaf: the OS denies every network call before the engine
    runs, and if the denial cannot be set the engine is never started (PROCESS_NETWORK_LEAF_SANDBOX_UNAVAILABLE).
    Unlike offline_orchestration() this changes nothing in the calling process, so it works from any thread."""
    if not command or not all(isinstance(part,str) for part in command):
        raise ValueError('PROCESS_COMMAND_REQUIRED')
    if len(command)>6 and command[5:7]==['--network-leaf','--'] and Path(command[4])==Path(__file__).resolve():
        return list(command)
    return [sys.executable,'-I','-S','-B',str(Path(__file__).resolve()),'--network-leaf','--',*command]


def _close(fd: int | None) -> None:
    if fd is not None:
        os.close(fd)


def _wait_guardian(guardian: subprocess.Popen) -> None:
    """Keep waiting through a second Ctrl-C; the guardian owns cleanup."""
    deadline = time.monotonic() + _CLEANUP_SECONDS
    while True:
        try:
            guardian.wait(timeout=max(0.01, deadline - time.monotonic()))
            return
        except KeyboardInterrupt:
            if time.monotonic() < deadline:
                continue
        except subprocess.TimeoutExpired:
            pass
        # Do not kill the guardian: it still owns the converter and queue lock.
        raise RuntimeError("PROCESS_GUARDIAN_CLEANUP_UNCONFIRMED")


def run_process(command: list[str], *, cwd: Path, env: dict,
                stdout, stderr, timeout: float,
                cancelled: Callable[[], bool] | None = None,
                lock_fd: int | None = None, inherit_lock: bool = False, deny_network: bool = False) -> int:
    """Return the real child's exit code after its process group is stopped.

    Output goes directly to the caller's files. ``lock_fd`` stays held by the
    guardian until the converter exits, including after worker SIGKILL. The
    caller remains responsible for closing its own descriptor. Children must
    not intentionally detach from their process group; this is not containment
    for hostile executable code.
    """
    if not command or not all(isinstance(part, str) for part in command):
        raise ValueError("PROCESS_COMMAND_REQUIRED")
    # deny_network: a conversion engine (2026-12-24: every engine run, not only the ones inside offline_orchestration).
    if deny_network or (_OFFLINE_ORCHESTRATION and not _monitored_helper(command)):
        command=network_denied(command)
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("PROCESS_TIMEOUT_MUST_BE_POSITIVE")
    if not all(hasattr(os, name) for name in ("waitid", "WNOWAIT", "WEXITED", "P_PID")):
        raise RuntimeError("PROCESS_GUARDIAN_WAITID_REQUIRED")
    if cancelled is not None and cancelled():
        raise Cancelled("CONVERSION_CANCELLED")
    if lock_fd is not None:
        os.fstat(lock_fd)
    if type(inherit_lock) is not bool or inherit_lock and lock_fd is None:
        raise ValueError('PROCESS_INHERITED_LOCK_REQUIRED')
    if inherit_lock and (type(lock_fd) is not int or not stat.S_ISREG(os.fstat(lock_fd).st_mode)):
        raise ValueError('PROCESS_INHERITED_LOCK_INVALID')

    live_read, live_write = os.pipe()
    result_read, result_write = os.pipe()
    guardian = None
    started = time.monotonic()
    try:
        passed = (live_read, result_write) + (() if lock_fd is None else (lock_fd,))
        internal = (["--guardian-lock",str(live_read),str(result_write),str(lock_fd)] if inherit_lock
                    else ["--guardian",str(live_read),str(result_write)])
        guardian = subprocess.Popen(
            [sys.executable, "-I", "-S", "-B", str(Path(__file__).resolve()),
             *internal, "--", *command],
            cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
            shell=False, close_fds=True, pass_fds=passed, start_new_session=True,
        )
        _close(live_read)
        live_read = None
        _close(result_write)
        result_write = None
        try:
            while guardian.poll() is None:
                if cancelled is not None and cancelled():
                    raise Cancelled("CONVERSION_CANCELLED")
                if time.monotonic() - started >= timeout:
                    raise subprocess.TimeoutExpired(command, timeout)
                time.sleep(_POLL_SECONDS)
        finally:
            # Closing is the cancellation signal and also the parent-death
            # signal. Neither the guardian nor converter inherits this writer.
            _close(live_write)
            live_write = None
            _wait_guardian(guardian)
            # Validate cleanup even while unwinding cancellation/timeout. A
            # guardian failure must not be downgraded to an ordinary retry.
            payload = os.read(result_read, 4096)
            try:
                result = json.loads(payload)
            except (ValueError, UnicodeDecodeError) as exc:
                raise RuntimeError("PROCESS_GUARDIAN_RESULT_MISSING") from exc
            if guardian.returncode != 0 or "returncode" not in result or "error" in result:
                raise RuntimeError("PROCESS_GUARDIAN_FAILED:" + result.get("error", "unknown"))
        return int(result["returncode"])
    finally:
        if guardian is not None and guardian.poll() is None:
            _close(live_write)
            live_write = None
            _wait_guardian(guardian)
        for fd in (live_read, live_write, result_read, result_write):
            _close(fd)


def _child_exited(child: subprocess.Popen) -> bool:
    # Do not reap the leader yet. Its unreaped PID reserves the process-group
    # identity until group cleanup finishes, avoiding a stale/reused PID kill.
    return os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None


def _signal_owned_group(child: subprocess.Popen, sig: int) -> None:
    try:
        os.killpg(child.pid, sig)
    except ProcessLookupError:
        pass


def _stop_owned_group(child: subprocess.Popen, *, terminate: bool = True) -> int:
    if terminate:
        _signal_owned_group(child, signal.SIGTERM)
        time.sleep(_TERM_GRACE_SECONDS)
    # Also stop remaining children when their leader already exited. The leader
    # is still unreaped here, so the group cannot be mistaken for an unrelated
    # newly created process with a recycled PID.
    _signal_owned_group(child, signal.SIGKILL)
    return child.wait(timeout=_CLEANUP_SECONDS)


def _guardian(live_read: int, result_write: int, command: list[str], inherited_lock: int | None = None) -> int:
    stop = False

    def request_stop(_signum, _frame):
        nonlocal stop
        stop = True

    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, request_stop)

    child = None
    command_read, command_write = os.pipe()
    result = {}
    acknowledged = False
    try:
        internal = (["--anchor-lock",str(command_write),str(inherited_lock)] if inherited_lock is not None
                    else ["--anchor",str(command_write)])
        if inherited_lock is not None and not stat.S_ISREG(os.fstat(inherited_lock).st_mode):
            raise ValueError('PROCESS_INHERITED_LOCK_INVALID')
        child = subprocess.Popen(
            [sys.executable, "-I", "-S", "-B", str(Path(__file__).resolve()),
             *internal, "--", *command],
            stdin=subprocess.DEVNULL, stdout=None, stderr=None,
            shell=False, close_fds=True, pass_fds=(command_write,)+( () if inherited_lock is None else (inherited_lock,)), start_new_session=True,
        )
        os.close(command_write)
        command_write = None
        payload = b""
        ready = False
        ready_deadline = time.monotonic() + _CLEANUP_SECONDS / 2
        # A timeout can arrive before the anchor installs its signal handlers.
        # Wait for its explicit readiness before signalling the owned group.
        # Otherwise TERM may kill an uninitialised leader and macOS then denies
        # signalling that dead group, leaving cleanup permanently unconfirmed.
        while not result and not (stop and ready):
            readable, _, _ = select.select([live_read, command_read], [], [], _POLL_SECONDS)
            if live_read in readable and not os.read(live_read, 1):
                stop = True
            if command_read in readable:
                payload += os.read(command_read, 4096)
                while b"\n" in payload:
                    line, payload = payload.split(b"\n", 1)
                    message = json.loads(line)
                    if message == {"ready": True}:
                        ready = True
                    else:
                        result = message
                        acknowledged = True
                        break
                if _child_exited(child):
                    raise RuntimeError("PROCESS_GROUP_ANCHOR_EXITED")
            if _child_exited(child):
                raise RuntimeError("PROCESS_GROUP_ANCHOR_EXITED")
            if not ready and time.monotonic() >= ready_deadline:
                raise RuntimeError("PROCESS_GROUP_ANCHOR_NOT_READY")
        if not result:
            _signal_owned_group(child, signal.SIGTERM)
            time.sleep(_TERM_GRACE_SECONDS)
            # The anchor kills/reaps its own real child before acknowledging.
            # Do not release the queue lock merely because the anchor exited.
            os.kill(child.pid, signal.SIGUSR1)
            deadline = time.monotonic() + _CLEANUP_SECONDS / 2
            while b"\n" not in payload:
                if time.monotonic() >= deadline or _child_exited(child):
                    raise RuntimeError("PROCESS_COMMAND_CLEANUP_UNCONFIRMED")
                readable, _, _ = select.select([command_read], [], [], _POLL_SECONDS)
                if readable:
                    payload += os.read(command_read, 4096)
            result = json.loads(payload)
            acknowledged = True
            _stop_owned_group(child, terminate=False)
        else:
            _stop_owned_group(child)
        child = None
    except BaseException as exc:
        # Exception class/errno are useful diagnostics without copying command
        # output, document names or environment values into control messages.
        result["error"] = type(exc).__name__ + ":" + str(getattr(exc, "errno", ""))
        if str(exc).startswith("PROCESS_"):
            result["error"] += ":" + str(exc)
        if child is not None:
            try:
                _stop_owned_group(child)
                if not acknowledged:
                    # Killing an anchor without its real command's exit ACK is
                    # not a confirmed conversion cleanup. Preserve the lock.
                    raise RuntimeError("PROCESS_COMMAND_CLEANUP_UNCONFIRMED")
                child = None
            except BaseException:
                print(json.dumps({"guardian_error": result["error"],
                                  "command_exit_acknowledged": acknowledged,
                                  "queue_lock_retained": True}), file=sys.stderr, flush=True)
                # Retain the inherited queue lock while cleanup is unconfirmed.
                # A new queue worker must not overlap this running conversion.
                while True:
                    time.sleep(1)
    finally:
        try:
            os.write(result_write, json.dumps(result).encode("ascii"))
        except BrokenPipeError:
            # Expected if the queue worker was SIGKILLed.
            pass
        os.close(live_read)
        os.close(result_write)
        os.close(command_read)
        _close(command_write)
    return 0 if "returncode" in result and "error" not in result else 1


def _anchor(result_write: int, command: list[str], inherited_lock: int | None = None) -> None:
    """Keep our process-group identity alive until the guardian stops it.

    macOS may reject signalling an already exited group leader. The anchor is
    deliberately still alive for group termination, even if the real command
    exited or left a background child behind. Caught (not ignored) signals are
    reset to defaults when the actual command execs.
    """
    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, lambda _signum, _frame: None)
    force_stop = False

    def request_force_stop(_signum, _frame):
        nonlocal force_stop
        force_stop = True

    signal.signal(signal.SIGUSR1, request_force_stop)
    os.write(result_write, b'{"ready": true}\n')
    try:
        if inherited_lock is not None and not stat.S_ISREG(os.fstat(inherited_lock).st_mode):
            raise ValueError('PROCESS_INHERITED_LOCK_INVALID')
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL,
                                 shell=False, close_fds=True,
                                 pass_fds=() if inherited_lock is None else (inherited_lock,))
        while child.poll() is None:
            if force_stop:
                child.kill()
            time.sleep(_POLL_SECONDS)
        result = {"returncode": child.wait()}
    except BaseException as exc:
        result = {"error": type(exc).__name__ + ":" + str(getattr(exc, "errno", ""))}
    os.write(result_write, json.dumps(result).encode("ascii") + b"\n")
    os.close(result_write)
    while True:
        signal.pause()


if __name__ == "__main__":
    if len(sys.argv)>=4 and sys.argv[1]=='--network-leaf' and sys.argv[2]=='--':
        _network_leaf(sys.argv[3:])
    if len(sys.argv) >= 7 and sys.argv[1] == '--guardian-lock' and sys.argv[5] == '--':
        raise SystemExit(_guardian(int(sys.argv[2]),int(sys.argv[3]),sys.argv[6:],int(sys.argv[4])))
    if len(sys.argv) >= 6 and sys.argv[1] == '--anchor-lock' and sys.argv[4] == '--':
        _anchor(int(sys.argv[2]),sys.argv[5:],int(sys.argv[3]))
    if len(sys.argv) >= 6 and sys.argv[1] == "--guardian" and sys.argv[4] == "--":
        raise SystemExit(_guardian(int(sys.argv[2]), int(sys.argv[3]), sys.argv[5:]))
    if len(sys.argv) >= 5 and sys.argv[1] == "--anchor" and sys.argv[3] == "--":
        _anchor(int(sys.argv[2]), sys.argv[4:])
    raise SystemExit("INTERNAL_PROCESS_GUARDIAN_ONLY")
