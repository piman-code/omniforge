"""Document risk grades (위험 등급) for 구조 정리 and the AI document assistant.

1 = 식별 원본: never linked to and never sent to any AI.
2 = 민감 문서: local AI only; never sent to a cloud AI. Links only to grade 2 or 3.
3 = 일반 문서: sendable to a cloud AI after the mask review.

A note's grade is its front matter ("등급", "grade" or "risk"), else the nearest
ancestor folder set here, else 2. Folder grades live in app state, never in the
user's notes or vault. Anything unreadable falls to the stricter side.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat
import threading
import unicodedata
import uuid

GRADES = (1, 2, 3)
DEFAULT = 2
KEYS = ('등급', 'grade', 'risk')
HEAD_BYTES = 64 * 1024
NAME = 'document-grades.json'
LIMIT = 4 * 1024 * 1024
MAX_FOLDERS = 10000
_lock = threading.Lock()
_cache = {}

LABELS = {1: '1등급 · 식별 원본', 2: '2등급 · 민감', 3: '3등급 · 일반'}


def _value(raw):
    """'1', "1", '1등급', '1등급 · 식별 원본' → 1. A value not starting with a lone 1·2·3 is not a grade."""
    text = raw.split(' #', 1)[0].strip().strip('\'"').strip()
    hit = re.match(r'([123])(?![\d.,])', text)
    return int(hit[1]) if hit else None


def front_matter(text, truncated=False):
    """(grade or None, warning or None) from a note's leading front matter.

    Several grade keys that disagree resolve to the most sensitive one. A key
    with a value outside 1·2·3 counts as 2 with a warning, never as 3.
    truncated: text is only the start of the note. Front matter still open at
    its end is read as far as it goes and counts as at least 2.
    """
    if text.startswith('\ufeff'): text = text[1:]
    if not (text.startswith('---\n') or text.startswith('---\r\n')): return None, None
    end = re.search(r'(?m)^(?:---|\.\.\.)\s*$', text[4:])
    found, bad = [], []
    for line in (text[4:4 + end.start()] if end else text[4:]).splitlines():
        hit = re.match(r'\s*["\']?([^:"\']+?)["\']?\s*:(.*)$', line)
        if not hit or line[:1] in (' ', '\t') or hit[1].strip().casefold() not in KEYS: continue
        grade = _value(hit[2])
        if grade is None: bad.append(hit[2].strip())
        else: found.append(grade)
    if not end:
        # Never closed: not front matter, unless it names a grade or was cut off — then at least 2.
        if not truncated and not found and not bad: return None, None
        return min([*found, DEFAULT]), 'FRONT_MATTER_TOO_LONG' if truncated else 'FRONT_MATTER_UNCLOSED'
    if bad:
        # An unreadable value counts as 2 next to any readable one: "3" + "x" is 2, "1" + "x" stays 1.
        return min([*found, DEFAULT]), 'GRADE_VALUE_INVALID'
    if found:
        return min(found), ('GRADE_CONFLICT' if len(set(found)) > 1 else None)
    return None, None


def head_text(raw):
    """Decode only the start of a note; a broken byte sequence is not a grade."""
    return raw[:HEAD_BYTES].decode('utf-8', errors='ignore')


def bytes_grade(raw):
    """front_matter() of a note's bytes, knowing whether only its start was given."""
    return front_matter(head_text(raw), truncated=len(raw) > HEAD_BYTES)


def read_head(path):
    """Front matter grade of one file; reads at most HEAD_BYTES + 1, no symlinks."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode): return None, None
        raw = os.read(fd, HEAD_BYTES + 1)
    finally:
        os.close(fd)
    return bytes_grade(raw)


def _key(path):
    # NFC and case-folded: macOS volumes are normally case-insensitive and may store names decomposed.
    key = re.sub(r'^/+', '/', unicodedata.normalize('NFC', os.path.normpath(str(path))).casefold()).rstrip('/') or '/'
    # The data volume's firmlinked form names the same folder.
    return key[len('/system/volumes/data'):] if key.startswith('/system/volumes/data/') else key


def nearest(folders, folder):
    """(grade, folder) of the closest folder setting at or above folder, or (None, None)."""
    if not folders: return None, None
    path = _key(folder)
    while True:
        if path in folders: return folders[path], path
        parent = os.path.dirname(path)
        if parent == path: return None, None
        path = parent


def effective(folders, note_path, note_grade=None):
    """{'grade','source','folder'}: front matter, then nearest folder, then 2."""
    if note_grade in GRADES: return {'grade': note_grade, 'source': 'note', 'folder': None}
    grade, folder = nearest(folders, os.path.dirname(_key(note_path)))
    if grade in GRADES: return {'grade': grade, 'source': 'folder', 'folder': folder}
    return {'grade': DEFAULT, 'source': 'default', 'folder': None}


def link_allowed(source, target):
    """A link may go only from the more sensitive note to the less sensitive one.

    Grade 1 is neither a source nor a target. 2→2, 2→3 and 3→3 are allowed; 3→2
    would put a 민감 note's name inside a note that may be sent to a cloud AI.
    """
    return source in (2, 3) and target in (2, 3) and source <= target


def link_rule(source, target):
    """None when allowed, else why the link is left out."""
    if target == 1: return 'TARGET_GRADE_1'
    if source == 1: return 'SOURCE_GRADE_1'
    if not link_allowed(source, target): return 'LOWER_GRADE_TARGET'
    return None


# ---- folder settings (app state) ------------------------------------------

def _path(root):
    return Path(root) / NAME


def read(root):
    """{folder path: grade}. A damaged settings file is an error, not "no grades"."""
    path = _path(root)
    try:
        info = os.stat(path, follow_symlinks=False)
    except FileNotFoundError:
        return {}
    stamp = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
    with _lock:
        cached = _cache.get(str(path))
        if cached and cached[0] == stamp: return dict(cached[1])
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode) or os.fstat(fd).st_size > LIMIT: raise ValueError('GRADES_SETTINGS_INVALID')
        with os.fdopen(os.dup(fd), 'rb') as stream: data = stream.read(LIMIT + 1)
    finally:
        os.close(fd)
    try:
        value = json.loads(data)
    except (UnicodeError, json.JSONDecodeError):
        raise ValueError('GRADES_SETTINGS_INVALID') from None
    folders = value.get('folders') if isinstance(value, dict) and value.get('version') == 1 else None
    if (not isinstance(folders, dict) or len(folders) > MAX_FOLDERS
            or any(not isinstance(k, str) or not k.startswith('/') or type(v) is not int or v not in GRADES for k, v in folders.items())):
        raise ValueError('GRADES_SETTINGS_INVALID')
    folders = {_key(k): v for k, v in folders.items()}
    with _lock: _cache[str(path)] = (stamp, folders)
    return dict(folders)


def save(root, folder, grade):
    """Set (1·2·3) or clear (None) one folder's grade; returns all settings."""
    if grade is not None and (type(grade) is not int or grade not in GRADES): raise ValueError('GRADES_VALUE_INVALID')
    with _lock:
        _cache.pop(str(_path(root)), None)
    folders = read(root)
    key = _key(folder)
    if grade is None: folders.pop(key, None)
    else: folders[key] = grade
    if len(folders) > MAX_FOLDERS: raise ValueError('GRADES_SETTINGS_LIMIT')
    path = _path(root)
    temporary = path.parent / (NAME + '-' + uuid.uuid4().hex + '.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as out:
        out.write((json.dumps({'version': 1, 'folders': dict(sorted(folders.items()))}, ensure_ascii=False) + '\n').encode())
        out.flush(); os.fsync(out.fileno())
    os.replace(temporary, path)
    return folders


def relevant(folders, root):
    """Settings that can decide a grade under root: ancestors of root and folders inside it."""
    base = _key(root)
    return {k: v for k, v in folders.items()
            if k == base or base.startswith(k.rstrip('/') + '/') or k.startswith(base.rstrip('/') + '/')}


def strictest(grades):
    """The highest risk among several documents (1 is the highest)."""
    return min(grades) if grades else DEFAULT
