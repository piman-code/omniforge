"""App-owned multiprocessing socket folder for library workers.

Kept out of library_parallel.py: that file is part of pinned conversion profiles
(split PDFs, native inspection), so changing it would make earlier results unusable.
"""
import os
from pathlib import Path


def private_multiprocessing_dir():
    """Put this worker's multiprocessing socket folder (pymp-*) in an app-owned cache folder.

    Document children receive the queue lock through a socket in that folder. In the shared
    system temp folder it was once removed from outside mid-run, so a child could not start
    and the queue stopped protectively. The path stays short enough for macOS socket names;
    an unusable folder simply leaves Python's default in place.
    """
    from multiprocessing import process, util
    import stat, tempfile
    if process.current_process()._config.get('tempdir'):
        return None
    base = Path.home() / 'Library' / 'Caches' / 'OmniForge' / 'mp'
    try:
        base.mkdir(parents=True, exist_ok=True, mode=0o700)
        info = os.lstat(base)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            return None
        if stat.S_IMODE(info.st_mode) != 0o700:
            os.chmod(base, 0o700)
    except OSError:
        return None
    saved = tempfile.tempdir
    tempfile.tempdir = str(base)
    try:
        return util.get_temp_dir()
    finally:
        tempfile.tempdir = saved
