"""One entry point for the convenience features' server side (POST /api/convenience/...).

Reads are of the app's own state. Writes go only to app state: notice
settings and the saved rule-set records of MD 일괄 정리. A result folder is
taken from a recorded, completed job, never from a request path, and is
re-checked by the host's native scope validator before Finder or Obsidian
receives it as a single argument.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from urllib.parse import quote

from . import job_overview as overview

NEXT_TABS = {'convert': ('md', 'mask', 'structure'), 'md': ('mask', 'structure'),
             'mask': ('structure',), 'structure': ('md', 'mask')}
NEXT_INPUT = {'md': {'route': '/api/markdown-batch/open', 'field': 'input_root'},
              'mask': {'route': '/api/markdown-batch/open', 'field': 'input_root'},
              'structure': {'route': '/api/workspace/tools', 'action': 'notes/structure-start', 'field': 'root'}}


# ---- 3. rule sets (records in the MD batch state database) ---------------

def _rule_kind(rules):
    masks = sum(isinstance(r, dict) and r.get('mode') == 'mask' for r in rules)
    return 'mask' if rules and masks == len(rules) else 'md' if masks == 0 else 'mixed'


def _rule_id(value):
    if not isinstance(value, str) or not overview.ID.fullmatch(value):
        overview.fail('RULE_ID_INVALID')
    return value


def _rule_name(value):
    # Same bound as markdown_batch.rules_save, plus no control characters.
    if not isinstance(value, str) or not value.strip() or len(value) > 100 or any(ord(c) < 32 or ord(c) == 127 for c in value):
        overview.fail('RULE_NAME_INVALID')
    return value.strip()


def rules_list(app, body):
    overview._keys(body, {'kind', 'offset', 'limit'})
    kind, offset, limit = body.get('kind'), body.get('offset', 0), body.get('limit', 50)
    if kind not in (None, 'md', 'mask', 'mixed') or type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        overview.fail('PAGE_INVALID')
    workspace = app.markdown_batch
    with workspace.lock, workspace._db() as db:
        rows = db.execute('SELECT id,name,rules,updated FROM rules ORDER BY updated DESC LIMIT 2000').fetchall()
    items = []
    for row in rows:
        rules = overview._json(row['rules'], [])
        value = {'id': row['id'], 'name': row['name'], 'updated': row['updated'], 'kind': _rule_kind(rules),
                 'rule_count': len(rules),
                 'mask_styles': sorted({f"{r.get('pattern_kind')}:{r.get('mask_style')}" for r in rules if isinstance(r, dict) and r.get('mode') == 'mask'})}
        if kind is None or value['kind'] == kind:
            items.append(value)
    return {'items': items[offset:offset + limit], 'total': len(items), 'offset': offset, 'limit': limit,
            'has_more': offset + limit < len(items), 'save_route': '/api/markdown-batch/rules-save',
            'load_route': '/api/markdown-batch/rules-load'}


def rules_rename(app, body):
    overview._keys(body, {'id', 'name'})
    key, name = _rule_id(body.get('id')), _rule_name(body.get('name'))
    workspace = app.markdown_batch
    with workspace.lock, workspace._db() as db:
        if db.execute('UPDATE rules SET name=?,updated=? WHERE id=?', (name, time.time(), key)).rowcount != 1:
            overview.fail('RULE_NOT_FOUND')
    return workspace.rules_load(key)


def rules_delete(app, body):
    """Remove one saved rule-set record from app state; no user file is involved."""
    overview._keys(body, {'id', 'confirm'})
    key = _rule_id(body.get('id'))
    if body.get('confirm') is not True:
        overview.fail('RULE_DELETE_CONFIRMATION_REQUIRED')
    workspace = app.markdown_batch
    with workspace.lock, workspace._db() as db:
        if db.execute('DELETE FROM rules WHERE id=?', (key,)).rowcount != 1:
            overview.fail('RULE_NOT_FOUND')
    return {'id': key, 'deleted': True, 'user_files_changed': False}


# ---- 4/5. result folder: Finder, Obsidian, next tab ----------------------

def _result_folder(app, body):
    overview._keys(body, {'tab', 'job_id'})
    record = overview.find(app, body.get('tab'), body.get('job_id'))
    if record['state'] != 'completed' or not record.get('output_root'):
        overview.fail('RESULT_NOT_READY')
    from .paths import directory_path
    try:
        path = directory_path(record['output_root'])
        if record['tab'] == 'convert':
            # Library roots are re-validated by their own registration identity check.
            path = directory_path(app.libraries.config(record['library_id'])['output_root'])
        path = directory_path(app._native_md_path(str(path)))
    except Exception as exc:
        code = getattr(exc, 'code', None)
        overview.fail('RESULT_FOLDER_OUT_OF_SCOPE' if code and 'SCOPE' in code else 'RESULT_FOLDER_INVALID')
    if not path.is_dir():
        overview.fail('RESULT_FOLDER_MISSING')
    return record, path


OBSIDIAN_APPS = ('/Applications/Obsidian.app', '~/Applications/Obsidian.app')
# Obsidian's own list of opened vaults. Read only, size-bounded; only each vault's id and path are used and
# neither the list nor any other vault path is returned to the screen.
OBSIDIAN_REGISTRY = '~/Library/Application Support/obsidian/obsidian.json'
OBSIDIAN_REGISTRY_MAX_BYTES = 1024 * 1024
VAULT_ID = re.compile(r'[A-Za-z0-9_-]{1,64}')


def _registered_vaults():
    import json
    from pathlib import Path
    registry = Path(OBSIDIAN_REGISTRY).expanduser()
    try:
        if registry.is_symlink() or not registry.is_file() or registry.stat().st_size > OBSIDIAN_REGISTRY_MAX_BYTES:
            return []
        vaults = json.loads(registry.read_text(encoding='utf-8')).get('vaults')
    except (OSError, ValueError, AttributeError, RecursionError):
        return []
    found = []
    for key, value in (vaults.items() if isinstance(vaults, dict) else ()):
        where = value.get('path') if isinstance(value, dict) else None
        if isinstance(key, str) and VAULT_ID.fullmatch(key) and isinstance(where, str) and where.startswith('/') and '\0' not in where:
            try:
                found.append((key, Path(where).resolve()))
            except (OSError, RuntimeError):
                continue
    return found


def _first_note(path):
    """The first Markdown note directly in the folder (by name), so Obsidian shows the result, not just the vault."""
    try:
        names = sorted(e.name for e in path.iterdir() if e.name.lower().endswith('.md') and not e.name.startswith('.')
                       and e.is_file() and not e.is_symlink())
    except OSError:
        return None
    return names[0] if names else None


def obsidian_check(path, note=None):
    """Read-only: is Obsidian installed, is the folder inside a vault (a `.obsidian` folder in it or a parent),
    and is that vault one Obsidian has opened (its vault list). Only a registered vault can take a link; a
    folder outside one gets no link. Nothing is opened or written.

    note (a file inside the folder's vault, given by the caller's own record) is the note the link opens;
    without it the link opens the first note directly in the folder."""
    from pathlib import Path
    installed = any(Path(app).expanduser().is_dir() for app in OBSIDIAN_APPS)
    vault = None
    for folder in (path, *path.parents):
        marker = folder / '.obsidian'
        try:
            if marker.is_dir() and not marker.is_symlink():
                vault = folder
                break
        except OSError:
            break
    match = None
    for key, where in _registered_vaults():
        if (path == where or where in path.parents) and (match is None or len(where.parts) > len(match[1].parts)):
            match = (key, where)
    openable = installed and match is not None
    reason = None if openable else 'not_installed' if not installed else 'not_registered' if vault else 'outside_vault'
    url = None
    if openable:
        key, where = match
        url = 'obsidian://open?vault=' + quote(key, safe='')
        if note is not None:
            if where not in Path(note).parents:
                return {'installed': installed, 'vault_root': str(vault) if vault else None, 'vault_name': match[1].name,
                        'openable': False, 'reason': 'outside_vault', 'url': None}
            url += '&file=' + quote(str(Path(note).relative_to(where)), safe='')
        else:
            first = _first_note(path)
            if first:
                url += '&file=' + quote(str((path / first).relative_to(where)), safe='')
    return {'installed': installed, 'vault_root': str(vault) if vault else None,
            'vault_name': match[1].name if match else None, 'openable': openable, 'reason': reason, 'url': url}


def result_info(app, body):
    record, path = _result_folder(app, body)
    following = []
    for tab in NEXT_TABS[record['tab']]:
        target = NEXT_INPUT[tab]
        following.append({'tab': tab, 'route': target['route'], **({'action': target['action']} if 'action' in target else {}),
                          'field': target['field'], 'value': str(path)})
    check = obsidian_check(path)
    return {'tab': record['tab'], 'job_id': record['job_id'], 'path': str(path), 'obsidian_url': check.pop('url'),
            'next_tabs': following, 'auto_start': False, 'obsidian': check}


def _open(app, target, *, finder=False, reveal=False):
    runner = getattr(app, '_open_runner', None)
    if runner is None:
        if sys.platform != 'darwin':
            overview.fail('OPEN_UNAVAILABLE')
        runner = subprocess.run
    try:
        # One argument, no shell: the path or URL is data for /usr/bin/open.
        # Finder is named so a folder called "x.app" is shown, never launched.
        # -R only selects the file in a Finder window; it is never opened.
        argv = (['/usr/bin/open', '-R', target] if reveal else
                ['/usr/bin/open', '-b', 'com.apple.finder', target] if finder else ['/usr/bin/open', target])
        result = runner(argv, capture_output=True, timeout=10, check=False)
    except subprocess.TimeoutExpired:
        overview.fail('OPEN_TIMEOUT')
    if result.returncode:
        overview.fail('OPEN_FAILED')


def result_open_folder(app, body):
    _, path = _result_folder(app, body)
    _open(app, str(path), finder=True)
    return {'opened': True, 'path': str(path)}


def result_open_obsidian(app, body):
    _, path = _result_folder(app, body)
    check = obsidian_check(path)
    # Obsidian only opens a vault it already knows; anything else would end in its "Vault not found" alert.
    if not check['openable']:
        overview.fail({'not_installed': 'OBSIDIAN_NOT_INSTALLED', 'not_registered': 'OBSIDIAN_VAULT_NOT_REGISTERED'}.get(check['reason'], 'OBSIDIAN_OUTSIDE_VAULT'))
    _open(app, check['url'])
    return {'opened': True, 'path': str(path), 'obsidian_url': check['url'], 'vault_name': check['vault_name']}


def save_setting(app, name, value):
    """Replace one small app-state settings file under <state>/conveniences (never a user file)."""
    import os
    import uuid
    from .job_notices import _storage
    from .markdown_privacy import directory_fd
    data = (json.dumps(value, sort_keys=True) + '\n').encode()
    fd = directory_fd(_storage(app))
    temporary = '.' + name + '-' + uuid.uuid4().hex
    try:
        out = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        with os.fdopen(out, 'wb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, name, src_dir_fd=fd, dst_dir_fd=fd)
        os.fsync(fd)
    finally:
        try:
            os.unlink(temporary, dir_fd=fd)
        except FileNotFoundError:
            pass
        os.close(fd)


# ---- dispatcher ----------------------------------------------------------

def operation(app, action, body):
    if getattr(app, 'closing', False):
        overview.fail('SERVER_STOPPING')
    if not isinstance(body, dict):
        overview.fail('FIELDS_INVALID')
    from . import job_notices, queue_tidy, restore_insight
    handlers = {
        'jobs/resume-summary': overview.resume_summary,
        'jobs/search': overview.search,
        'jobs/active': overview.active,
        'restore/diff': restore_insight.diff,
        'restore/file-diff': restore_insight.file_diff,
        'restore/usage': restore_insight.usage,
        'tidy/status': queue_tidy.status,
        'tidy/measure': queue_tidy.measure,
        'tidy/clean': queue_tidy.clean,
        'tidy/auto': queue_tidy.auto_setting,
        'tidy/emptied': queue_tidy.emptied,
        'rules/list': rules_list,
        'rules/rename': rules_rename,
        'rules/delete': rules_delete,
        'result/info': result_info,
        'result/open-folder': result_open_folder,
        'result/open-obsidian': result_open_obsidian,
    }
    if isinstance(action, str) and action.startswith('notify/'):
        return job_notices.operation(app, action, body)
    if action not in handlers:
        overview.fail('ACTION_INVALID')
    if action not in READS:
        return handlers[action](app, body)
    # Screens poll these reads on timers; a slow answer must not start a second scan of the same state.
    from .single_flight import Busy, Stopping, gate
    key = action + json.dumps(body, sort_keys=True, ensure_ascii=False)
    try:
        return gate(app, 'convenience_reads', READ_LIMIT).run(key, lambda: handlers[action](app, body), READ_WAIT,
                                                               lambda: getattr(app, 'closing', False))
    except Stopping:
        overview.fail('SERVER_STOPPING')
    except Busy:
        overview.fail('BUSY')


# Read-only views of app state. Opening Finder/Obsidian and every write stay outside the gate.
READS = frozenset({'jobs/resume-summary', 'jobs/search', 'jobs/active', 'restore/diff', 'restore/file-diff',
                   'restore/usage', 'rules/list', 'result/info', 'tidy/status'})
READ_LIMIT, READ_WAIT = 2, 20.0


ACTIONS = re.compile(r'(jobs/(resume-summary|search|active)|restore/(diff|file-diff|usage)|rules/(list|rename|delete)'
                     r'|result/(info|open-folder|open-obsidian)|tidy/(status|measure|clean|auto)|notify/(settings|settings-save|recent|test))\Z')
