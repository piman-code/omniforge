"""Small local appearance preference; contains no documents, paths or tokens.

Also keeps which tabs' first-run guide was already seen: the app's web view keeps
no browser storage between launches, so this file is what remembers it."""
import json
import os
from pathlib import Path
import stat
import uuid
from . import convert as core

MODES = ('system', 'light', 'dark')
TEXT_SIZES = ('small', 'normal', 'large')
# 'vault' (① 문서를 노트로 바꾸기) was missing until build 122: closing its guide was refused, so it came back at every launch.
GUIDE_TABS = ('convert', 'md', 'mask', 'ai', 'links', 'vault')
NAME = 'document-review-appearance.json'
LIMIT = 4096

def _path(root):
    root = Path(root)
    return core.safe_path(root / NAME, root)

def read(root):
    path = _path(root)
    if not path.exists():
        return {'version': 1, 'mode': 'system'}
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT:
            raise ValueError('UI_APPEARANCE_INVALID')
        with os.fdopen(os.dup(fd), 'rb') as stream:
            data = stream.read(LIMIT + 1)
        value = json.loads(data)
    except (UnicodeError, json.JSONDecodeError):
        raise ValueError('UI_APPEARANCE_INVALID') from None
    finally:
        os.close(fd)
    if (not isinstance(value, dict) or set(value) - {'text_size', 'guides_seen'} != {'version', 'mode'}
            or type(value['version']) is not int or value['version'] != 1
            or value['mode'] not in MODES
            or value.get('text_size', 'normal') not in TEXT_SIZES
            or not _guides(value.get('guides_seen', []))):
        raise ValueError('UI_APPEARANCE_INVALID')
    return value

def _guides(value):
    return isinstance(value, list) and all(t in GUIDE_TABS for t in value) and len(set(value)) == len(value)

def write(root, body):
    # Day/night, text size and seen guides are saved separately; each request keeps the other values.
    if (not isinstance(body, dict) or not body or set(body) - {'mode', 'text_size', 'guides_seen'}
            or body.get('mode', 'system') not in MODES or body.get('text_size', 'normal') not in TEXT_SIZES
            or not _guides(body.get('guides_seen', []))):
        raise ValueError('UI_APPEARANCE_INVALID')
    path = _path(root)
    # Validate an existing preference before replacing it; no symlink traversal.
    current = read(root) if path.exists() else {'version': 1, 'mode': 'system'}
    value = {'version': 1, 'mode': body.get('mode', current['mode'])}
    text_size = body.get('text_size', current.get('text_size'))
    if text_size is not None:
        value['text_size'] = text_size
    # A seen guide stays seen: a request only adds tabs, in a fixed order.
    seen = set(current.get('guides_seen', [])) | set(body.get('guides_seen', []))
    if seen:
        value['guides_seen'] = [t for t in GUIDE_TABS if t in seen]
    temporary = core.safe_path(path.parent / (NAME + '-' + uuid.uuid4().hex + '.tmp'), path.parent)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as out:
        out.write((json.dumps(value) + '\n').encode())
        out.flush()
        os.fsync(out.fileno())
    os.replace(temporary, path)
    return value
