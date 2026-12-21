"""Static offline instructions, saved only on an explicit click.

No package installation, shell execution, user-supplied paths or cloud calls.
Notes are create-only and content-addressed in the server's owned state root.
"""
import hashlib
import json
from pathlib import Path
import re

from .markdown_privacy import directory_fd, read_file, write_file

DATA = Path(__file__).parent / 'guide_data'
FILENAME = '직접 변환하기.md'


def document():
    value = json.loads((DATA / 'guide.json').read_text(encoding='utf-8'))
    raw = (DATA / FILENAME).read_bytes()
    if value.get('markdown', '').encode('utf-8') != raw:
        raise ValueError('DIRECT_GUIDE_CONTENT_CHANGED')
    return value


def save(root, body):
    if not isinstance(body, dict) or body:
        raise ValueError('DIRECT_GUIDE_REQUEST_INVALID')
    raw = document()['markdown'].encode('utf-8')
    fingerprint = hashlib.sha256(raw).hexdigest()
    folder = Path(root) / 'guide-notes'
    fd = directory_fd(folder, create=True)
    filename = '직접 변환하기_' + fingerprint[:12] + '.md'
    try:
        try:
            write_file(fd, filename, raw)
        except FileExistsError:
            if read_file(folder, filename, 1024 * 1024) != raw:
                raise ValueError('DIRECT_GUIDE_SAVE_CONFLICT')
    finally:
        import os
        os.close(fd)
    if read_file(folder, filename, 1024 * 1024) != raw:
        raise ValueError('DIRECT_GUIDE_SAVE_CHANGED')
    return {'path': str(folder / filename), 'sha256': fingerprint,
            'download_url': '/api/direct-conversion-guide/notes/' + fingerprint + '.md'}


def download(root, fingerprint):
    if not isinstance(fingerprint, str) or not re.fullmatch('[a-f0-9]{64}', fingerprint):
        raise ValueError('DIRECT_GUIDE_ID_INVALID')
    folder = Path(root) / 'guide-notes'
    name = '직접 변환하기_' + fingerprint[:12] + '.md'
    raw = read_file(folder, name, 1024 * 1024)
    if hashlib.sha256(raw).hexdigest() != fingerprint:
        raise ValueError('DIRECT_GUIDE_SAVE_CHANGED')
    return name, raw
