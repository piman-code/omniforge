"""Stream immutable JSON records without allocating a second full byte copy."""
import json
import os
from pathlib import Path


def write_json_new(path, value):
    fd = os.open(Path(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        for part in json.JSONEncoder(ensure_ascii=False, indent=2).iterencode(value):
            stream.write(part)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
