"""Batch-owned macOS sleep assertions, conditional on AC and a known lid state."""
from __future__ import annotations
from contextlib import contextmanager
from datetime import datetime, timezone
import os
import re
import subprocess
import sys
import threading

INTERVAL = 0.25
_lock = threading.RLock()
_process = None
_owner = None
_references = 0
_monitor = None
_stop = None
_infos = []
_events = []
_last_condition = None


def _command(args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=1, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return ''


def _conditions():
    supported = sys.platform == 'darwin'
    battery = _command(['/usr/bin/pmset', '-g', 'batt']) if supported else ''
    lid = _command(['/usr/sbin/ioreg', '-r', '-k', 'AppleClamshellState', '-d', '1']) if supported else ''
    match = re.search(r'"AppleClamshellState"\s*=\s*(Yes|No)', lid)
    return {'supported': supported, 'ac_power': "'AC Power'" in battery,
            'lid_closed': match[1] == 'Yes' if match else None,
            'display_sleep_allowed': True, 'persistent_settings_changed': False,
            'scope': 'batch_duration_idle_sleep_only'}


def _reason(condition):
    if not condition['supported']:
        return 'unsupported_platform'
    if not condition['ac_power']:
        return 'ac_power_required'
    if condition['lid_closed'] is not True and condition['lid_closed'] is not False:
        return 'lid_state_unknown'
    return None


def _event(action, **details):
    _events.append({'at': datetime.now(timezone.utc).isoformat(), 'action': action, **details})


def _sync(condition, reason=None):
    for info in _infos:
        info.update(condition)
        info.update(owner_pid=_owner, assertion_pid=_process.pid if _process is not None else None,
                    references=_references, active=_process is not None,
                    reason=reason, condition_events=_events, monitor_interval_seconds=INTERVAL)


def _release_process():
    """Signal only the live Popen this module created, never discover other PIDs."""
    global _process
    if _process is None:
        return True
    process = _process
    if process.poll() is None:
        try:
            process.terminate()
        except ProcessLookupError:
            pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        _event('release_pending', assertion_pid=process.pid)
        for info in _infos:
            info['release_pending'] = True
        return False
    _event('released', assertion_pid=process.pid)
    _process = None
    return True


def _reconcile(condition):
    """Called under the ownership lock, including controlled condition tests."""
    global _process, _last_condition
    reason = _reason(condition)
    signature = (condition['supported'], condition['ac_power'], condition['lid_closed'])
    if signature != _last_condition:
        _event('condition', supported=condition['supported'], ac_power=condition['ac_power'],
               lid_closed=condition['lid_closed'], reason=reason)
        _last_condition = signature
    if _owner != os.getpid() or _references == 0:
        return
    if reason is not None:
        _release_process()
    else:
        if _process is not None and _process.poll() is not None:
            _event('assertion_exited', assertion_pid=_process.pid)
            _process = None
        if _process is None:
            try:
                _process = subprocess.Popen(['/usr/bin/caffeinate', '-i', '-s', '-w', str(os.getpid())],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, close_fds=True)
                _event('acquired', assertion_pid=_process.pid, owner_pid=_owner)
            except OSError as error:
                reason = 'assertion_start_failed'
                _event('start_failed', error=type(error).__name__)
    _sync(condition, reason)


def _watch(stop):
    while not stop.wait(INTERVAL):
        condition = _conditions()
        with _lock:
            if stop.is_set() or _owner != os.getpid() or _references == 0:
                break
            _reconcile(condition)


def diagnostics():
    condition = _conditions()
    with _lock:
        return {**condition, 'owner_pid': _owner,
                'assertion_pid': _process.pid if _process is not None else None,
                'references': _references, 'active': _process is not None,
                'reason': _reason(condition), 'condition_events': list(_events),
                'monitor_alive': bool(_monitor and _monitor.is_alive()),
                'monitor_interval_seconds': INTERVAL}


@contextmanager
def stay_awake():
    """AC with a known open/closed lid; conditions remain enforced in the batch.

    The non-daemon monitor belongs to active contexts and is joined on final
    release. It removes the owned assertion on AC/unknown-condition changes
    and reacquires when the supported condition returns. No settings change.
    """
    global _owner, _references, _monitor, _stop, _events, _last_condition
    condition = _conditions()
    info = {**condition, 'active': False, 'references': 0, 'reason': _reason(condition),
            'owner_pid': None, 'assertion_pid': None, 'condition_events': []}
    acquired_context = False
    with _lock:
        if _owner not in (None, os.getpid()):
            info['reason'] = 'different_process_owner'
        elif condition['supported']:
            if _references == 0:
                _owner = os.getpid()
                _events = []
                _last_condition = None
                _stop = threading.Event()
            _references += 1
            _infos.append(info)
            acquired_context = True
            _reconcile(condition)
            if _monitor is None:
                _monitor = threading.Thread(target=_watch, args=(_stop,),
                                             name='omniforge-batch-power', daemon=False)
                try:
                    _monitor.start()
                except RuntimeError:
                    _release_process()
                    _monitor = None
                    _sync(condition, 'condition_monitor_start_failed')
    try:
        yield info
    finally:
        monitor = None
        with _lock:
            if acquired_context and _owner == os.getpid():
                _references -= 1
                if _references == 0:
                    _stop.set()
                    _release_process()
                    monitor = _monitor
                    _monitor = None
                _infos[:] = [entry for entry in _infos if entry is not info]
                info.update(released=True, references=_references,
                            active=bool(_references == 0 and _process is not None))
                for remaining in _infos:
                    remaining['references'] = _references
                if _references == 0 and _process is None:
                    _owner = None
        if monitor is not None:
            monitor.join(timeout=3)
            info['monitor_released'] = not monitor.is_alive()
