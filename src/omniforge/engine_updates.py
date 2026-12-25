"""Engines installed by the update button, kept outside the app.

The app's own files are verified byte for byte and cannot change, so a newer engine lives in the user's
data folder instead:

    <updates root>/approvals.json                          the approval list the user fetched
    <updates root>/selected.json                           which installed version each engine uses
    <updates root>/<engine>/<version>/attempt-<32 hex>/    runtime/ (the engine) and receipt.json

Nothing here trusts the registry: a version is downloaded only when an approval list names it together with
the hash of its package and the hash of every file the installation must consist of (tree_sha256). The network
is used by fetch_list and install only, both started by the user; conversion never downloads.
The bundled engine is never removed: select(root, engine, None) goes back to it, and an installed engine that
fails a check is left unused (load reports why) instead of stopping conversion.
"""
import base64
import datetime
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
import uuid

from . import engine_approvals as approvals

SCHEMA = 'omniforge.engine-update.v1'
LIST_URL = 'https://raw.githubusercontent.com/piman-code/omniforge/main/engine-approvals.json'
LIST_HOSTS = {'raw.githubusercontent.com'}
PYPI_HOSTS, WHEEL_HOSTS, NPM_HOSTS = {'pypi.org'}, {'files.pythonhosted.org'}, {'registry.npmjs.org'}
WHEEL_SUFFIX = {'opendataloader-pdf': '-py3-none-any.whl', 'anydoc': '-cp310-abi3-macosx_11_0_arm64.whl'}
PACKAGES = {'opendataloader-pdf': 'opendataloader-pdf', 'anydoc': 'firecrawl-anydoc'}
MAX_RECEIPT_BYTES = 16 * 1024 * 1024
MAX_FILES = 60000
MAX_TREE_BYTES = 500 * 1024 * 1024
ODL_JAR = 'runtime/opendataloader_pdf/jar/opendataloader-pdf-cli.jar'
_ATTEMPT = re.compile(r'attempt-[0-9a-f]{32}')


class UpdateError(ValueError):
    pass


def _fail(code):
    raise UpdateError('ENGINE_UPDATE_' + code)


def app_version():
    from . import __version__
    return __version__


def _sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def tree_digest(artifacts):
    """One hash for a whole installation: every file's path and content hash, in path order."""
    h = hashlib.sha256()
    for row in sorted(artifacts, key=lambda row: row['path']):
        h.update(row['path'].encode('utf-8') + b'\0' + row['sha256'].encode('ascii') + b'\n')
    return h.hexdigest()


def _artifacts(attempt):
    """Every file under runtime/, hashed. A link, or anything that is not a plain file or folder, is refused."""
    runtime, rows, total = attempt / 'runtime', [], 0
    if runtime.is_symlink() or not runtime.is_dir(): _fail('RUNTIME_MISSING')
    for path in sorted(runtime.rglob('*')):
        if path.is_symlink() or not (path.is_file() or path.is_dir()): _fail('RUNTIME_ENTRY_NOT_ALLOWED')
        if path.is_file():
            total += path.stat().st_size
            if len(rows) >= MAX_FILES or total > MAX_TREE_BYTES: _fail('RUNTIME_TOO_LARGE')
            rows.append({'path': path.relative_to(attempt).as_posix(), 'sha256': _sha256(path)})
    return rows


def _plain_folders(root, path):
    """path is root or below it, and no folder from path up to root is a link."""
    if not path.is_relative_to(root): _fail('PATH_OUTSIDE_ROOT')
    for item in (path, *path.parents):
        if item.is_symlink(): _fail('SYMLINK_NOT_ALLOWED')
        if item == root: return path
    _fail('PATH_OUTSIDE_ROOT')


def _read_json(path, limit):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit: _fail('RECORD_INVALID')
    try: return json.loads(path.read_bytes().decode('utf-8'))
    except (UnicodeError, ValueError, RecursionError): _fail('RECORD_INVALID')


def _replace(path, data):
    """Write a small state file whole: a reader sees the old file or the new one, never half of one."""
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as handle:
        handle.write(data); handle.flush(); os.fsync(handle.fileno())
    os.replace(temporary, path)


def _root(root, create=False):
    root = Path(root)
    if not root.is_absolute(): _fail('ROOT_INVALID')
    for item in (root, *root.parents):
        if item.is_symlink(): _fail('SYMLINK_NOT_ALLOWED')
    if create: root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return root


def usable(engine, entry):
    """Why an approved version cannot be installed or run by this app, or None when it can."""
    if entry is None: return 'NOT_APPROVED'
    if 'tree_sha256' not in entry: return 'NOT_DOWNLOADABLE'
    if approvals.number(entry['version']) <= approvals.number(approvals.BUNDLED_VERSIONS[engine]): return 'NOT_NEWER_THAN_BUNDLED'
    if 'min_app' in entry and approvals.number(entry['min_app']) > approvals.number(app_version()): return 'APP_TOO_OLD'
    return None


def fetched_list(root):
    """The fetched approval list as parsed, or None when there is none or it no longer reads as one."""
    path = Path(root) / 'approvals.json'
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > approvals.MAX_LIST_BYTES: return None
        return approvals.parse(path.read_bytes())
    except (OSError, ValueError, TypeError, RecursionError):
        return None


def _get(fetch, url, hosts, maximum):
    try: data = fetch(url, hosts, maximum)
    except OSError: _fail('DOWNLOAD_FAILED')
    if not isinstance(data, (bytes, bytearray)): _fail('DOWNLOAD_FAILED')
    return bytes(data)


def _closed(runtime):
    """Every package a Kordoc package depends on is inside runtime/.

    Node looks for a missing package in each folder above, up to the home folder: places no hash covers.
    """
    for manifest in sorted(runtime.rglob('package.json')):
        folder = manifest.parent
        # A package is node_modules/<name> or node_modules/@<scope>/<name>. A package.json deeper inside one (a
        # benchmark or example folder) is not a package, and what it names is not needed to run the engine.
        if folder.parent.name != 'node_modules' and not (folder.parent.name.startswith('@') and folder.parent.parent.name == 'node_modules'): continue
        try: needed = json.loads(manifest.read_bytes().decode('utf-8')).get('dependencies') or {}
        except (UnicodeError, ValueError, RecursionError, AttributeError): _fail('PACKAGE_MANIFEST_INVALID')
        if not isinstance(needed, dict): _fail('PACKAGE_MANIFEST_INVALID')
        for name in needed:
            if not isinstance(name, str) or not approvals._NPM_NAME.fullmatch(name): _fail('PACKAGE_MANIFEST_INVALID')
            if not any((above / 'node_modules' / name / 'package.json').is_file()
                       for above in (folder, *folder.parents) if above == runtime or above.is_relative_to(runtime)):
                _fail('DEPENDENCY_NOT_PINNED')


def fetch_list(root, fetch=None):
    """Download the approval list from the OmniForge repository and keep it. The only request: one fixed URL."""
    if fetch is None:
        from . import tools
        fetch = tools._fetch
    data = _get(fetch, LIST_URL, LIST_HOSTS, approvals.MAX_LIST_BYTES)
    parsed = approvals.parse(data)
    # The repository's list always carries what this app shipped with. One that does not is not this product's list.
    for engine, version in approvals.BUNDLED_VERSIONS.items():
        if parsed['engines'][engine].get(version) != approvals.entry(engine, version): _fail('LIST_NOT_FOR_THIS_APP')
    root = _root(root, create=True)
    _replace(root / 'approvals.json', bytes(data))
    return parsed


def _selection(root):
    path = Path(root) / 'selected.json'
    if not path.exists() and not path.is_symlink(): return {}
    value = _read_json(path, 64 * 1024)
    rows = value.get('selected') if isinstance(value, dict) and value.get('schema') == SCHEMA else None
    if not isinstance(rows, dict): _fail('RECORD_INVALID')
    for engine, row in rows.items():
        if (engine not in approvals.ENGINES or not isinstance(row, dict) or set(row) != {'version', 'attempt'}
                or not isinstance(row['version'], str) or not approvals._VERSION.fullmatch(row['version'])
                or not isinstance(row['attempt'], str) or not _ATTEMPT.fullmatch(row['attempt'])):
            _fail('RECORD_INVALID')
    return rows


def _installed(root, engine, row, fetched):
    """The stored record of one installed engine, after every check that makes it safe to run."""
    entry = approvals.entry(engine, row['version'], fetched)
    reason = usable(engine, entry)
    if reason: _fail(reason)
    attempt = _plain_folders(root, root / engine / row['version'] / row['attempt'])
    if not attempt.is_dir(): _fail('INSTALLATION_MISSING')
    record = _read_json(attempt / 'receipt.json', MAX_RECEIPT_BYTES)
    if (not isinstance(record, dict) or record.get('schema') != SCHEMA or record.get('id') != engine
            or record.get('version') != row['version'] or record.get('package_hash') != entry['package_hash']
            or record.get('tree_sha256') != entry['tree_sha256']):
        _fail('RECEIPT_NOT_FOR_APPROVED_VERSION')
    artifacts = _artifacts(attempt)
    if engine == 'opendataloader-pdf' and not any(a['path'] == ODL_JAR for a in artifacts): _fail('ODL_JAR_MISSING')
    # The files on disk now, not the ones the receipt lists: one changed, added or missing file changes this hash.
    if tree_digest(artifacts) != entry['tree_sha256']: _fail('FILES_CHANGED')
    return {'id': engine, 'version': row['version'], 'path': str(attempt), 'artifacts': artifacts,
            'source_url': entry['source_url'], 'package_hash': entry['package_hash']}


def load(root):
    """What the app should use: {'list': fetched list or None, 'engines': {engine: record}, 'problems': {engine: code}}.

    An engine in 'problems' was selected but is not used; the bundled version runs instead.
    """
    result = {'list': None, 'engines': {}, 'problems': {}}
    try:
        root = _root(root)
        if not root.is_dir(): return result
        result['list'] = fetched_list(root)
        rows = _selection(root)
    except Exception as exc:
        # Whatever is wrong in this folder, the answer is the same: the bundled engines run. Never raise from here.
        result['problems'] = {engine: _code(exc) for engine in approvals.ENGINES}
        return result
    for engine, row in rows.items():
        try: result['engines'][engine] = _installed(root, engine, row, result['list'])
        except Exception as exc: result['problems'][engine] = _code(exc)
    return result


def _code(exc):
    value = str(exc)
    return value if re.fullmatch(r'[A-Z][A-Z0-9_]{2,100}', value) else 'ENGINE_UPDATE_UNREADABLE'


def state(root):
    """For the screen: per engine the bundled version, the one in use (and which installation of it), the newest one that can be installed, and any problem."""
    loaded = load(root)
    rows = []
    for engine in approvals.ENGINES:
        bundled = approvals.BUNDLED_VERSIONS[engine]
        newer = [v for v in approvals.versions(engine, loaded['list'])
                 if usable(engine, approvals.entry(engine, v, loaded['list'])) is None]
        current = loaded['engines'].get(engine)
        rows.append({'id': engine, 'bundled_version': bundled, 'version': current['version'] if current else bundled,
                     'updated': bool(current), 'attempt': Path(current['path']).name if current else None,
                     'available_version': newer[-1] if newer else None,
                     'problem': loaded['problems'].get(engine)})
    return {'schema': SCHEMA, 'list_fetched': loaded['list'] is not None, 'engines': rows}


class _Lock:
    def __init__(self, root): self.root = root
    def __enter__(self):
        fd = os.open(self.root / '.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        self.handle = os.fdopen(fd, 'r+b')
        try: fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.handle.close(); _fail('ALREADY_RUNNING')
    def __exit__(self, *exc): self.handle.close()


def _select(root, engine, row):
    # A selection file that no longer reads selects nothing (load already ignores it); writing a new one repairs it.
    try: rows = _selection(root)
    except UpdateError: rows = {}
    if row is None: rows.pop(engine, None)
    else: rows[engine] = row
    _replace(root / 'selected.json', json.dumps({'schema': SCHEMA, 'selected': rows}, indent=1, sort_keys=True).encode('utf-8'))


def select(root, engine, version):
    """Use an installed version of an engine, or (version None) go back to the bundled one. Nothing is deleted."""
    if engine not in approvals.ENGINES: _fail('UNKNOWN_ENGINE')
    root = _root(root, create=True)
    with _Lock(root):
        if version is None: return _select(root, engine, None)
        if not isinstance(version, str) or not approvals._VERSION.fullmatch(version): _fail('VERSION_INVALID')
        folder = _plain_folders(root, root / engine / version)
        fetched = fetched_list(root)
        for attempt in sorted(folder.glob('attempt-*'), reverse=True) if folder.is_dir() else ():
            row = {'version': version, 'attempt': attempt.name}
            if not _ATTEMPT.fullmatch(attempt.name) or not (attempt / 'receipt.json').is_file(): continue
            _installed(root, engine, row, fetched)
            return _select(root, engine, row)
        _fail('NOT_INSTALLED')


def _write_new(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as handle: handle.write(data)


def _unpack_npm(data, destination):
    """One npm package tarball into destination. Plain files and folders only, all below its single top folder."""
    try: archive = tarfile.open(fileobj=io.BytesIO(data), mode='r:gz')
    except (tarfile.TarError, OSError, EOFError): _fail('PACKAGE_NOT_AN_ARCHIVE')
    with archive:
        try: members = archive.getmembers()
        except (tarfile.TarError, OSError, EOFError): _fail('PACKAGE_NOT_AN_ARCHIVE')
        if len(members) > MAX_FILES or sum(m.size for m in members) > MAX_TREE_BYTES: _fail('PACKAGE_TOO_LARGE')
        names, tops = {}, set()
        for member in members:
            parts = PurePosixPath(member.name).parts
            if (not parts or member.name.startswith('/') or '..' in parts or '\\' in member.name or '\0' in member.name
                    or not (member.isfile() or member.isdir())):
                _fail('PACKAGE_ENTRY_NOT_ALLOWED')
            tops.add(parts[0])
            if len(parts) == 1:
                if member.isfile(): _fail('PACKAGE_ENTRY_NOT_ALLOWED')
                continue
            if member.isfile():
                name = '/'.join(parts[1:])
                if name in names: _fail('PACKAGE_ENTRY_NOT_ALLOWED')
                names[name] = member
        if len(tops) != 1 or 'package.json' not in names: _fail('PACKAGE_ENTRY_NOT_ALLOWED')
        destination.mkdir(parents=True)
        for name, member in names.items():
            output = destination.joinpath(*PurePosixPath(name).parts)
            output.parent.mkdir(parents=True, exist_ok=True)
            _write_new(output, archive.extractfile(member).read())


def _download_python(engine, entry, attempt, fetch):
    from . import tools
    data = _get(fetch, entry['source_url'], PYPI_HOSTS, 4 * 1024 * 1024)
    try: metadata = json.loads(data)
    except ValueError: _fail('PACKAGE_METADATA_INVALID')
    info = metadata.get('info') if isinstance(metadata, dict) else None
    if (not isinstance(info, dict) or info.get('version') != entry['version']
            or str(info.get('name', '')).replace('_', '-').lower() != PACKAGES[engine]):
        _fail('PACKAGE_METADATA_MISMATCH')
    if any(not isinstance(requirement, str) or 'extra ==' not in requirement for requirement in info.get('requires_dist') or []):
        _fail('UNEXPECTED_DEPENDENCY')
    rows = [row for row in metadata.get('urls') or [] if isinstance(row, dict) and str(row.get('filename', '')).endswith(WHEEL_SUFFIX[engine])
            and (row.get('digests') or {}).get('sha256') == entry['package_hash']]
    if len(rows) != 1 or not isinstance(rows[0].get('url'), str): _fail('APPROVED_PACKAGE_NOT_OFFERED')
    data = _get(fetch, rows[0]['url'], WHEEL_HOSTS, tools.MAX_DOWNLOAD)
    if hashlib.sha256(data).hexdigest() != entry['package_hash']: _fail('PACKAGE_HASH_MISMATCH')
    archive = attempt / 'package.whl'
    _write_new(archive, data)
    tools.extract_wheel(archive, attempt / 'runtime')


def _download_kordoc(entry, attempt, fetch):
    from . import tools
    runtime = attempt / 'runtime'
    runtime.mkdir()
    # Outer packages first, so a nested one lands inside a folder that already exists.
    for package in sorted(entry['packages'], key=lambda row: row['path'].count('/')):
        name, version = package['name'], package['version']
        url = f"https://registry.npmjs.org/{name}/-/{name.rsplit('/', 1)[-1]}-{version}.tgz"
        data = _get(fetch, url, NPM_HOSTS, tools.MAX_DOWNLOAD)
        if 'sha512-' + base64.b64encode(hashlib.sha512(data).digest()).decode('ascii') != package['integrity']:
            _fail('PACKAGE_HASH_MISMATCH')
        try: _unpack_npm(data, runtime.joinpath(*package['path'].split('/')))
        except OSError: _fail('PACKAGE_ENTRY_NOT_ALLOWED')
    _closed(runtime)


def _start(command, attempt, timeout):
    """Run a just-installed engine once, with the network denied and nothing of the user's environment."""
    from . import process
    home = attempt / 'check-home'
    home.mkdir(exist_ok=True)
    env = {'PATH': '/usr/bin:/bin', 'HOME': str(home), 'TMPDIR': str(home), 'LANG': 'en_US.UTF-8',
           'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONNOUSERSITE': '1'}
    try:
        done = subprocess.run(process.network_denied(command), cwd=home, env=env, capture_output=True, text=True,
                              timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        _fail('ENGINE_START_FAILED')
    if done.returncode != 0: _fail('ENGINE_START_FAILED')
    return done.stdout


def install(root, engine, version, *, python, node, java, fetch=None):
    """Download one approved engine version, check it file by file, start it once, then select it.

    python, node, java: (path, sha256) of the app's own runtimes, as portable.engine_receipt takes them.
    Raises before selecting on any mismatch; what was downloaded stays in its attempt folder, unused.
    """
    from . import portable
    if fetch is None:
        from . import tools
        fetch = tools._fetch
    if engine not in approvals.ENGINES: _fail('UNKNOWN_ENGINE')
    root = _root(root, create=True)
    with _Lock(root):
        entry = approvals.entry(engine, version, fetched_list(root))
        reason = usable(engine, entry)
        if reason: _fail(reason)
        attempt = root / engine / version / ('attempt-' + uuid.uuid4().hex)
        if any(folder.is_symlink() for folder in (root / engine, root / engine / version)): _fail('SYMLINK_NOT_ALLOWED')
        for folder in (root / engine, root / engine / version, attempt): folder.mkdir(mode=0o700, exist_ok=folder != attempt)
        _plain_folders(root, attempt)
        if engine == 'kordoc': _download_kordoc(entry, attempt, fetch)
        else: _download_python(engine, entry, attempt, fetch)
        artifacts = _artifacts(attempt)
        if tree_digest(artifacts) != entry['tree_sha256']: _fail('FILES_NOT_AS_APPROVED')
        receipt = portable.engine_receipt(engine, version, attempt, root, artifacts, entry['source_url'],
                                          entry['package_hash'], py=python, node=node, java=java)
        if engine == 'kordoc':
            if _start(receipt['command'], attempt, 60).strip() != version: _fail('ENGINE_VERSION_MISMATCH')
        else:
            check = ('import sys;sys.path.insert(0,' + repr(str(attempt / 'runtime')) + ');import importlib.metadata as m;'
                     'assert m.distribution(' + repr(PACKAGES[engine]) + ').version==' + repr(version) + ';'
                     + ('import opendataloader_pdf' if engine == 'opendataloader-pdf' else 'import anydoc;anydoc.format_from_extension(".docx")'))
            _start([str(python[0]), '-I', '-S', '-B', '-c', check], attempt, 60)
            _start(receipt['command'], attempt, 60)
        # Starting the engine must not have left a file in it (a cache file would make the next check fail).
        if tree_digest(_artifacts(attempt)) != entry['tree_sha256']: _fail('FILES_NOT_AS_APPROVED')
        _write_new(attempt / 'receipt.json', json.dumps({'schema': SCHEMA, 'id': engine, 'version': version,
            'package_hash': entry['package_hash'], 'tree_sha256': entry['tree_sha256'], 'source_url': entry['source_url'],
            'installed_at': datetime.datetime.now(datetime.timezone.utc).isoformat()}, indent=1).encode('utf-8'))
        row = {'version': version, 'attempt': attempt.name}
        _installed(root, engine, row, fetched_list(root))
        _select(root, engine, row)
        return row
