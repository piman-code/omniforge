"""macOS notices when long work ends, with an on/off setting in app state.

A watcher thread reads only this process's own running jobs. When one it saw
running for at least the configured time stops, a Korean notice is shown with
the app's own notifier when the native app started this process (so macOS puts
the OmniForge icon on it), and otherwise, or when that is refused, with
/usr/bin/osascript. Title and text travel as arguments, never as script
source, so no wording can become AppleScript or shell code. Notices
carry no folder or file names. Recent notices are also kept in memory for the
screen, in case the OS does not show them.
"""
from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
import itertools
import json
import os
import sqlite3
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid

from . import job_overview as overview

SCHEMA = 'omniforge.notify-settings.v1'
DEFAULTS = {'enabled': True, 'min_seconds': 30}
TAB_LABEL = {'convert': '문서 변환', 'md': 'MD 일괄 정리', 'mask': '개인정보 가리기', 'structure': '노트끼리 잇기'}
NOTICE_STATES = ('completed', 'waiting_review', 'failed', 'interrupted', 'stale', 'rolled_back')
OSASCRIPT = ['/usr/bin/osascript', '-e', 'on run argv',
             '-e', 'display notification (item 2 of argv) with title (item 1 of argv)', '-e', 'end run']
MAX_TEXT = 200


def _storage(app):
    from . import convert as core
    root = core.safe_path(Path(app.root) / 'conveniences', Path(app.root))
    from .markdown_privacy import directory_fd
    os.close(directory_fd(root, create=True))
    return root


def settings(app):
    from .markdown_privacy import read_file
    root = _storage(app)
    try:
        value = json.loads(read_file(root, 'notify-settings.json', 4096))
    except FileNotFoundError:
        return dict(DEFAULTS)
    except ValueError:
        value = None
    if (not isinstance(value, dict) or value.get('schema') != SCHEMA or type(value.get('enabled')) is not bool
            or type(value.get('min_seconds')) is not int or not 0 <= value['min_seconds'] <= 86400):
        # A damaged settings file keeps notices on (the default) instead of failing work.
        return dict(DEFAULTS, damaged=True)
    return {'enabled': value['enabled'], 'min_seconds': value['min_seconds']}


def save_settings(app, body):
    overview._keys(body, {'enabled', 'min_seconds'})
    current = settings(app)
    current.pop('damaged', None)
    if 'enabled' in body:
        if type(body['enabled']) is not bool:
            overview.fail('NOTIFY_SETTINGS_INVALID')
        current['enabled'] = body['enabled']
    if 'min_seconds' in body:
        if type(body['min_seconds']) is not int or not 0 <= body['min_seconds'] <= 86400:
            overview.fail('NOTIFY_SETTINGS_INVALID')
        current['min_seconds'] = body['min_seconds']
    from .markdown_privacy import directory_fd
    root = _storage(app)
    data = (json.dumps({'schema': SCHEMA, **current}, sort_keys=True) + '\n').encode()
    fd = directory_fd(root)
    temporary = '.notify-settings-' + uuid.uuid4().hex
    try:
        out = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        with os.fdopen(out, 'wb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        # Only this app-state settings file is replaced; it is never a user file.
        os.replace(temporary, 'notify-settings.json', src_dir_fd=fd, dst_dir_fd=fd)
        os.fsync(fd)
    finally:
        try:
            os.unlink(temporary, dir_fd=fd)
        except FileNotFoundError:
            pass
        os.close(fd)
    return current


def _clean(text):
    text = ''.join(' ' if ord(c) < 32 or ord(c) == 127 else c for c in str(text)).strip()
    return text[:MAX_TEXT]


def message(record):
    label = TAB_LABEL.get(record['tab'], '작업')
    count = ''
    if type(record.get('processed')) is int and type(record.get('total')) is int and record['total'] > 0:
        count = f" ({record['processed']}/{record['total']})"
    state = record['state']
    if state == 'completed':
        return f'{label} 작업이 끝났습니다{count}.'
    if state == 'waiting_review':
        return f'{label} 검사가 끝났습니다{count}. 결과를 확인하세요.'
    if state == 'rolled_back':
        return f'{label} 작업을 되돌렸습니다.'
    if state == 'failed':
        return f'{label} 작업이 실패했습니다{count}. 앱에서 이유를 확인하세요.'
    return f'{label} 작업이 중간에 멈췄습니다{count}. 앱에서 이어하기를 확인하세요.'


def vault_message(job):
    """Vault sync wording: counts only, never folder or file names."""
    saved, failed = len(job.get('published') or []), len(job.get('failed') or [])
    if job['state'] == 'finished':
        return f'볼트에 넣기가 끝났습니다. 노트 {saved}개 저장' + (f', 저장하지 못한 문서 {failed}개.' if failed else '.')
    if job['state'] == 'stopped':
        return f'볼트에 넣기가 중간에 멈췄습니다. 노트 {saved}개 저장. 앱에서 이어하기를 확인하세요.'
    return '볼트에 넣기가 실패했습니다. 앱에서 이유를 확인하세요.'


def _vault_jobs(app):
    sync = getattr(app, 'vault_sync', None)
    return dict(sync.jobs) if sync is not None else {}  # a copy; the watcher never takes the sync lock


def native_notifier(app):
    """The native app's own executable, only when that app started this process and named it."""
    if not getattr(app, 'native_owner', None):
        return None
    path = os.environ.get('OMNIFORGE_NOTIFIER', '')
    return path if os.path.isabs(path) and os.path.isfile(path) and os.access(path, os.X_OK) else None


def deliver(app, title, text):
    """Show one macOS notice. Returns (delivered, error_code)."""
    title, text = _clean(title), _clean(text)
    runner = getattr(app, '_notice_runner', None)
    if runner is None:
        if sys.platform != 'darwin':
            return False, 'NOTIFY_UNAVAILABLE'
        runner = subprocess.run
    notifier = native_notifier(app)
    if notifier:
        try:
            # The app waits up to 8 seconds for the first "allow notices?" answer, then stays 1 more to show the banner.
            if runner([notifier, '--notify', title, text], capture_output=True, timeout=11, check=False).returncode == 0:
                return True, None
        except (subprocess.TimeoutExpired, OSError):
            pass  # refused, not allowed or too slow: fall through to the older path so the notice is not lost
    try:
        result = runner([*OSASCRIPT, title, text], capture_output=True, timeout=10, check=False)
    except subprocess.TimeoutExpired:
        return False, 'NOTIFY_TIMEOUT'
    except OSError:
        return False, 'NOTIFY_UNAVAILABLE'
    return (result.returncode == 0), (None if result.returncode == 0 else 'NOTIFY_FAILED')


def _state(app):
    with app.lock:
        if not hasattr(app, 'notice_state'):
            app.notice_state = {'seen': {}, 'recent': deque(maxlen=50), 'sequence': itertools.count(1),
                                'lock': threading.Lock(), 'last_error': None}
    return app.notice_state


def _remember(app, record, text, delivered, error):
    state = _state(app)
    notice = {'id': next(state['sequence']), 'tab': record['tab'], 'job_id': record['job_id'], 'state': record['state'],
              'title': 'OmniForge', 'message': text, 'delivered': delivered, 'delivery_error': error,
              'at': datetime.now(timezone.utc).isoformat()}
    state['recent'].append(notice)
    return notice


def tick(app, now=None):
    """One watcher pass: sample running work, notify for watched work that stopped."""
    now = time.monotonic() if now is None else now
    state = _state(app)
    with state['lock']:
        running = overview.active_records(app)
        current = {(r['tab'], r['job_id']): r for r in running}
        for key, record in current.items():
            overview.observe(app, record, now)
            state['seen'].setdefault(key, now)
        # Vault sync converts through its own queue, kept out of the job overview; watch its jobs here.
        vault = _vault_jobs(app)
        for key, job in vault.items():
            if job['state'] in ('converting', 'publishing'):
                current[('vault', key)] = None
                state['seen'].setdefault(('vault', key), now)
        ended = [key for key in state['seen'] if key not in current]
        sent = []
        for key in ended:
            started = state['seen'].pop(key)
            if key[0] == 'vault':
                job = vault.get(key[1])
                # A stop the user pressed is not announced, like the other tabs' own stops.
                if job is None or job.get('stop_requested'):
                    continue
                config = settings(app)
                if not config['enabled'] or now - started < config['min_seconds']:
                    continue
                text = vault_message(job)
                delivered, error = deliver(app, 'OmniForge', text)
                done = 'completed' if job['state'] == 'finished' else job['state']  # same tone as the other tabs
                sent.append(_remember(app, {'tab': 'vault', 'job_id': key[1], 'state': done}, text, delivered, error))
                continue
            try:
                record = overview.find(app, *key)
            except (OSError, ValueError, RuntimeError, KeyError, TypeError, sqlite3.Error):
                continue
            overview.observe(app, record, now)
            if record['state'] not in NOTICE_STATES or record['worker_active']:
                continue
            config = settings(app)
            if not config['enabled'] or now - started < config['min_seconds']:
                continue
            text = message(record)
            delivered, error = deliver(app, 'OmniForge', text)
            sent.append(_remember(app, record, text, delivered, error))
        return sent


def _loop(app, interval):
    while not getattr(app, 'closing', False):
        try:
            tick(app)
            _state(app)['last_error'] = None
        except Exception as exc:  # the watcher must never stop the app; the code is shown in status
            _state(app)['last_error'] = type(exc).__name__
        time.sleep(interval)


def start_watcher(app, interval=3.0):
    with app.lock:
        if getattr(app, 'notice_thread', None) is not None:
            return app.notice_thread
        thread = threading.Thread(target=_loop, args=(app, interval), daemon=True, name='omniforge-job-notices')
        app.notice_thread = thread
    thread.start()
    return thread


def operation(app, action, body):
    if action == 'notify/settings':
        overview._keys(body, set())
        value = settings(app)
        thread = getattr(app, 'notice_thread', None)
        return {**value, 'watcher_active': bool(thread and thread.is_alive()), 'watcher_error': _state(app)['last_error'],
                'method': 'app_notification_then_osascript' if native_notifier(app) else 'osascript_display_notification',
                'os_permission_checked': False}
    if action == 'notify/settings-save':
        return save_settings(app, body)
    if action == 'notify/recent':
        overview._keys(body, {'after_id'})
        after = body.get('after_id', 0)
        if type(after) is not int or after < 0:
            overview.fail('NOTIFY_AFTER_INVALID')
        return {'items': [n for n in list(_state(app)['recent']) if n['id'] > after]}
    if action == 'notify/test':
        overview._keys(body, set())
        record = {'tab': 'convert', 'job_id': '0' * 32, 'state': 'completed'}
        text = '알림 시험입니다. 이 알림이 보이면 작업 끝 알림을 받을 수 있습니다.'
        delivered, error = deliver(app, 'OmniForge', text)
        return _remember(app, record, text, delivered, error)
    overview.fail('ACTION_INVALID')
