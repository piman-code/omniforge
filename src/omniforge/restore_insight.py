"""Read-only views of restore points: before/after comparison and backup storage use.

Paths come only from the app's own transaction records, and a requested file
must be one of the names that record lists. Every read opens directories
without following symlinks and stops at fixed sizes. Nothing is written,
moved or deleted; old backups are only reported, never removed.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import difflib
import hashlib
import os
from pathlib import Path
import stat

from . import job_overview as overview
from .markdown_privacy import directory_fd

RETENTION_DAYS = 90  # 노트 백업은 90일 뒤 휴지통 검토를 권함 (자동 삭제 안 함)
MAX_HASH_BYTES = 64 * 1024 * 1024
MAX_DIFF_SOURCE = 256 * 1024
MAX_DIFF_LINES = 5000  # difflib is quadratic in the worst case; larger files are not diffed
MAX_HASH_TOTAL = 256 * 1024 * 1024  # per request; later files report too_large_to_check
PREVIEW_LINES, PREVIEW_BYTES = 60, 8 * 1024
FILE_LINES, FILE_BYTES = 400, 64 * 1024
MAX_USAGE_ENTRIES = 200000


def _transaction(app, preview_id):
    if not isinstance(preview_id, str) or not overview.ID.fullmatch(preview_id):
        overview.fail('RESTORE_ID_INVALID')
    root = overview._note_root(app)
    folder = root / preview_id if root else None
    if folder is None or folder.is_symlink() or not (folder / 'transaction.json').is_file():
        overview.fail('RESTORE_NOT_FOUND')
    from . import note_path_transaction as tx
    try:
        t = tx.read_json(folder, 'transaction.json')
        files = (t['original_manifest']['files'], t['staged_manifest']['files'])
        if t.get('preview_id') != preview_id or not all(isinstance(f, dict) for f in files):
            raise ValueError('manifest')
        Path(t['source_root']), Path(t['backup_root'])
    except (OSError, ValueError, KeyError, TypeError):
        overview.fail('RESTORE_RECORD_UNREADABLE')
    return folder, t


def _trusted_backup(app, t):
    """The registered backup folder, only when it lies under one of the app's backup bases."""
    if not t.get('create_backup', True):
        return None
    from .paths import directory_path
    from .note_path_transaction import trusted_backup_bases
    try:
        backup = directory_path(t['backup_root'])
    except ValueError:
        return None
    for root in trusted_backup_bases(app):
        try:
            base = directory_path(root)
        except ValueError:
            continue
        if backup.is_relative_to(base) and backup != base:
            return backup
    return None


def _source_in_scope(app, source):
    from .paths import directory_path
    try:
        path = directory_path(app._native_md_path(str(directory_path(source))))
    except (ValueError, OSError):
        return None
    return path


class _Tree:
    """Bounded no-follow reads below one root; parent descriptors are reused."""

    def __init__(self, root):
        self.root, self.fds = Path(root), {}

    def _parent(self, name):
        parts = name.split('/')
        if not name or any(p in ('', '.', '..') for p in parts) or '\\' in name or any(ord(c) < 32 for c in name):
            raise ValueError('PATH_INVALID')
        key = '/'.join(parts[:-1])
        if key not in self.fds:
            self.fds[key] = directory_fd(self.root.joinpath(*parts[:-1]))
        return self.fds[key], parts[-1]

    def stat(self, name):
        fd, leaf = self._parent(name)
        return os.stat(leaf, dir_fd=fd, follow_symlinks=False)

    def read(self, name, limit):
        fd, leaf = self._parent(name)
        handle = os.open(leaf, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        try:
            info = os.fstat(handle)
            if not stat.S_ISREG(info.st_mode):
                raise ValueError('NOT_REGULAR')
            if info.st_size > limit:
                return None
            chunks, size = [], 0
            while size <= limit and (data := os.read(handle, 65536)):
                chunks.append(data); size += len(data)
            return b''.join(chunks) if size <= limit else None
        finally:
            os.close(handle)

    def close(self):
        for fd in self.fds.values():
            os.close(fd)
        self.fds = {}


def _current(tree, name, before, after, budget=None):
    """How a file stands now against the backup (before) and the operation result (after)."""
    if tree is None:
        return 'unreadable'
    try:
        info = tree.stat(name)
    except FileNotFoundError:
        return 'missing'
    except (OSError, ValueError):
        return 'unreadable'
    if not stat.S_ISREG(info.st_mode):
        return 'changed_after'
    expected = after.get('identity') if after else None
    if isinstance(expected, list) and len(expected) >= 4 and [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns] == expected[:4]:
        return 'same_as_after'
    if budget is not None:
        if info.st_size > budget[0]:
            return 'too_large_to_check'
        budget[0] -= info.st_size
    try:
        raw = tree.read(name, MAX_HASH_BYTES)
    except (OSError, ValueError):
        return 'unreadable'
    if raw is None:
        return 'too_large_to_check'
    digest = hashlib.sha256(raw).hexdigest()
    if after and digest == after.get('sha256'):
        return 'same_as_after'
    if before and digest == before.get('sha256'):
        return 'same_as_before'
    return 'changed_after'


def _line_diff(name, backup, current, lines, limit):
    if backup is None:
        return {'available': False, 'reason': 'BACKUP_UNAVAILABLE'}
    if current is None:
        return {'available': False, 'reason': 'CURRENT_UNAVAILABLE'}
    try:
        old = backup.read(name, MAX_DIFF_SOURCE)
    except FileNotFoundError:
        old = b''
    except (OSError, ValueError):
        return {'available': False, 'reason': 'BACKUP_UNREADABLE'}
    try:
        new = current.read(name, MAX_DIFF_SOURCE)
    except FileNotFoundError:
        new = b''
    except (OSError, ValueError):
        return {'available': False, 'reason': 'CURRENT_UNREADABLE'}
    if old is None or new is None:
        return {'available': False, 'reason': 'TOO_LARGE'}
    try:
        a, b = old.decode('utf-8').splitlines(keepends=True), new.decode('utf-8').splitlines(keepends=True)
    except UnicodeDecodeError:
        return {'available': False, 'reason': 'NOT_TEXT'}
    if len(a) > MAX_DIFF_LINES or len(b) > MAX_DIFF_LINES:
        return {'available': False, 'reason': 'TOO_LARGE'}
    out, size, truncated = [], 0, False
    for line in difflib.unified_diff(a, b, fromfile='백업/' + name, tofile='지금/' + name, n=2):
        line = line if line.endswith('\n') else line + '\n'
        if len(out) >= lines or size + len(line.encode()) > limit:
            truncated = True
            break
        out.append(line); size += len(line.encode())
    return {'available': True, 'diff': ''.join(out), 'truncated': truncated, 'identical': not out}


def _open_trees(app, t):
    from . import note_path_transaction as tx
    source, original, _, _ = tx.paths(t)
    current = _source_in_scope(app, source)
    backup = _trusted_backup(app, t)
    trees = [None, None]
    try:
        if current is not None:
            trees[1] = _Tree(current); os.close(directory_fd(current))
    except (OSError, ValueError):
        trees[1] = None
    try:
        if backup is not None and (backup / 'original').is_dir():
            trees[0] = _Tree(backup / 'original'); os.close(directory_fd(backup / 'original'))
    except (OSError, ValueError):
        trees[0] = None
    return trees


def diff(app, body):
    """Files that differ between the backup and now, with short line diffs."""
    overview._keys(body, {'preview_id', 'offset', 'limit', 'diff_files'})
    offset, limit, diff_files = body.get('offset', 0), body.get('limit', 100), body.get('diff_files', 5)
    if (type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 200
            or type(diff_files) is not int or not 0 <= diff_files <= 20):
        overview.fail('PAGE_INVALID')
    folder, t = _transaction(app, body.get('preview_id'))
    from . import note_path_transaction as tx
    before, after = t['original_manifest']['files'], t['staged_manifest']['files']
    rolled = tx.receipt(folder, 'transaction-rolled-back.json', 'rolled_back') is not None
    done = tx.receipt(folder, 'transaction-completed.json', 'completed') is not None
    backup, current = _open_trees(app, t)
    try:
        changed, unchanged, unverified, budget = [], 0, 0, [MAX_HASH_TOTAL]
        for name in sorted(set(before) | set(after)):
            old, new = before.get(name), after.get(name)
            by_operation = (old or {}).get('sha256') != (new or {}).get('sha256')
            now = _current(current, name, old, new, budget)
            if not by_operation and now == 'same_as_after':
                unchanged += 1
                continue
            if now in ('unreadable', 'too_large_to_check'):
                unverified += 1
            if not by_operation and current is None:
                continue
            change = 'added' if old is None else 'removed' if new is None else 'modified' if by_operation else 'unchanged'
            changed.append({'path': name, 'changed_by_operation': by_operation, 'operation_change': change,
                            'current': now, 'changed_after': not rolled and now in ('changed_after', 'same_as_before', 'missing') and not (new is None and now == 'missing')})
        page = changed[offset:offset + limit]
        for entry in page[:diff_files]:
            entry['diff_preview'] = _line_diff(entry['path'], backup, current, PREVIEW_LINES, PREVIEW_BYTES)
    finally:
        for tree in (backup, current):
            if tree is not None:
                tree.close()
    state = 'rolled_back' if rolled else 'completed' if done else 'recovery_needed'
    return {'preview_id': folder.name, 'state': state, 'source_root': t['source_root'],
            'backup_available': backup is not None, 'current_readable': current is not None,
            'changed_files': page, 'changed_total': len(changed), 'unchanged_files': unchanged, 'unverified_files': unverified,
            'changed_after_total': sum(e['changed_after'] for e in changed),
            'offset': offset, 'limit': limit, 'has_more': offset + limit < len(changed),
            'limits': {'preview_lines': PREVIEW_LINES, 'preview_bytes': PREVIEW_BYTES, 'diff_source_bytes': MAX_DIFF_SOURCE,
                       'diff_source_lines': MAX_DIFF_LINES, 'hash_bytes_per_request': MAX_HASH_TOTAL},
            'read_only': True}


def file_diff(app, body):
    overview._keys(body, {'preview_id', 'path'})
    folder, t = _transaction(app, body.get('preview_id'))
    name = body.get('path')
    if not isinstance(name, str) or name not in t['original_manifest']['files'] and name not in t['staged_manifest']['files']:
        overview.fail('RESTORE_PATH_NOT_IN_RECORD')
    backup, current = _open_trees(app, t)
    try:
        value = _line_diff(name, backup, current, FILE_LINES, FILE_BYTES)
    finally:
        for tree in (backup, current):
            if tree is not None:
                tree.close()
    return {'preview_id': folder.name, 'path': name, **value,
            'limits': {'lines': FILE_LINES, 'bytes': FILE_BYTES, 'source_bytes': MAX_DIFF_SOURCE, 'source_lines': MAX_DIFF_LINES}, 'read_only': True}


def _measure(path, budget, stopping=lambda: False):
    """Bytes and files below one folder, without following links; stops at the entry budget."""
    total, files, seen, complete = 0, 0, 0, True
    stack = [path]
    while stack:
        if stopping():
            overview.fail('SERVER_STOPPING')  # a read-only scan is dropped, never waited for, at shutdown
        folder = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            complete = False
            continue
        for entry in entries:
            seen += 1
            if seen > budget:
                return total, files, seen, False
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                complete = False
                continue
            if stat.S_ISDIR(info.st_mode):
                stack.append(entry.path)
            elif stat.S_ISREG(info.st_mode):
                total += info.st_blocks * 512 if hasattr(info, 'st_blocks') else info.st_size
                files += 1
    return total, files, seen, complete


def usage(app, body):
    """Backup storage held by restore points, oldest first; nothing is removed."""
    overview._keys(body, set())
    from . import note_path_transaction as tx
    root = overview._note_root(app)
    items, budget, now = [], MAX_USAGE_ENTRIES, datetime.now(timezone.utc)
    folders = sorted(p for p in root.iterdir() if overview.ID.fullmatch(p.name)) if root else []
    stopping = lambda: getattr(app, 'closing', False)
    for folder in folders:
        if stopping():
            overview.fail('SERVER_STOPPING')
        if folder.is_symlink() or not (folder / 'transaction.json').is_file():
            continue
        try:
            t = tx.read_json(folder, 'transaction.json')
            created = tx.recovery_point(folder, t)
        except (OSError, ValueError, KeyError, TypeError):
            items.append({'preview_id': folder.name, 'readable': False})
            continue
        if not t.get('create_backup', True):
            continue
        backup = _trusted_backup(app, t)
        item = {'preview_id': folder.name, 'readable': True, 'kind': created.get('kind'), 'created_at': created.get('created_at'),
                'backup_root': t.get('backup_root'), 'verified_location': backup is not None,
                'exists': bool(backup and backup.is_dir() and not backup.is_symlink()), 'bytes': 0, 'files': 0, 'complete': True}
        if item['exists'] and budget > 0:
            item['bytes'], item['files'], seen, item['complete'] = _measure(backup, budget, stopping)
            budget -= seen
        elif item['exists']:
            item['complete'] = False
        try:
            when = datetime.fromisoformat(item['created_at']) if item['created_at'] else None
        except ValueError:
            when = None
        item['age_days'] = (now - when).days if when else None
        item['review_date'] = (when + timedelta(days=RETENTION_DAYS)).date().isoformat() if when else None
        item['over_retention'] = bool(when and item['age_days'] >= RETENTION_DAYS)
        items.append(item)
    present = [i for i in items if i.get('exists')]
    dated = [i['created_at'] for i in items if i.get('created_at')]
    items.sort(key=lambda i: i.get('created_at') or '')
    return {'count': len(present), 'records': len(items), 'total_bytes': sum(i['bytes'] for i in present),
            'oldest_created_at': min(dated) if dated else None, 'retention_days': RETENTION_DAYS,
            'over_retention': [i for i in items if i.get('over_retention') and i.get('exists')][:200],
            'items': items[:200], 'items_truncated': len(items) > 200,
            'complete': all(i.get('complete', True) for i in items) and budget > 0,
            'deletes_anything': False, 'read_only': True,
            'note': '보관 기간이 지난 백업도 자동으로 지우지 않습니다. 확인 후 직접 휴지통으로 옮기세요.'}
