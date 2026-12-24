"""Offline, bundle-relative runtime preparation. Never downloads or installs.

This manifest is a local integrity check, not publisher authentication. Signing
and independent-machine acceptance remain separate release gates.
"""
from contextlib import contextmanager
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path, PurePosixPath
import platform
import pwd
import re
import stat
import subprocess
import sys
import uuid

SCHEMA = 'omniforge.portable-payload.v1'
CONFIG_SCHEMA = 'omniforge.native-portable.v1'
READY_SCHEMA = 'omniforge.portable-ready.v1'


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def no_symlinks(path):
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('PORTABLE_PATH_INVALID')
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError('PORTABLE_ROOT_SYMLINK')
    return path


def data_root(value):
    expected = Path.home() / 'Library/Application Support/OmniForge'
    value = no_symlinks(value)
    if value != expected:
        raise ValueError('PORTABLE_DATA_ROOT_INVALID')
    return value


def resource_file(resources, relative, *, symlink=False):
    pure = PurePosixPath(relative)
    if (not relative or pure.is_absolute() or '..' in pure.parts or
            '\\' in relative or '\x00' in relative or str(pure) != relative):
        raise ValueError('PORTABLE_PAYLOAD_PATH_INVALID')
    path = resources.joinpath(*pure.parts)
    for p in (path, *path.parents):
        if p == resources:
            break
        if p.is_symlink():
            component = '/'.join(pure.parts[:2])
            if not symlink or component not in {'runtime/python','runtime/java','runtime/node','runtime/libreoffice'}:
                raise ValueError('PORTABLE_PAYLOAD_SYMLINK')
            if not p.resolve().is_relative_to(resources / component):
                raise ValueError('PORTABLE_PAYLOAD_SYMLINK_ESCAPE')
    if not path.resolve().is_relative_to(resources):
        raise ValueError('PORTABLE_PAYLOAD_PATH_ESCAPE')
    return path


def preserved_state(resources, config):
    """A signed installation may opt into its exact, pinned pre-upgrade state.

    This does not migrate/copy state or broaden the generic portable root.
    The OS account home is used because isolated local workers have a scratch
    HOME; caller-provided HOME must not select another user's existing state.
    """
    pin = config.get('preserved_state_sha256')
    if pin is None:
        if os.path.lexists(resources/'preserved-state.json'):
            raise ValueError('PRESERVED_STATE_UNPINNED')
        return None
    if not isinstance(pin, str) or not re.fullmatch(r'[a-f0-9]{64}', pin):
        raise ValueError('PRESERVED_STATE_PIN_INVALID')
    path = no_symlinks(resources/'preserved-state.json')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
            raise ValueError('PRESERVED_STATE_INVALID')
        raw = f.read(65537)
    if len(raw) > 65536 or hashlib.sha256(raw).hexdigest() != pin:
        raise ValueError('PRESERVED_STATE_CHANGED')
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError('PRESERVED_STATE_INVALID')
    home = no_symlinks(Path(pwd.getpwuid(os.getuid()).pw_dir))
    if value.get('schema') != 'omniforge.preserved-state.v1' or value.get('approved_home') != str(home):
        raise ValueError('PRESERVED_STATE_HOME_INVALID')
    keys = {'state_project_root','state_root','synthetic_input_root','evidence_root',
            'downloads_root','output_root','lock_path'}
    binding = value.get('binding')
    if not isinstance(binding, dict) or set(binding) != keys:
        raise ValueError('PRESERVED_STATE_INVALID')
    if any(not isinstance(v, str) or str(Path(v)) != v for v in binding.values()):
        raise ValueError('PRESERVED_STATE_INVALID')
    paths = {k:no_symlinks(Path(v)) for k,v in binding.items()}
    project_root = home/'Projects/omniforge'
    fixed = {'state_project_root':project_root,'evidence_root':project_root/'.omniforge/runtime/logs',
             'downloads_root':home/'Downloads/OmniForge','output_root':project_root/'.omniforge/runtime/outputs',
             'lock_path':project_root/'.omniforge/runtime/native.lock'}
    if any(paths[k] != v for k,v in fixed.items()):
        raise ValueError('PRESERVED_STATE_SCOPE_INVALID')
    for k,last in (('state_root','state'),('synthetic_input_root','inputs')):
        if not paths[k].is_relative_to(project_root/'.local-runs') or paths[k].name != last:
            raise ValueError('PRESERVED_STATE_SCOPE_INVALID')
    if any(config.get(k) != str(paths[k]) for k in keys):
        raise ValueError('PRESERVED_STATE_CONFIG_MISMATCH')
    if any(not paths[k].is_dir() for k in ('state_project_root','state_root','synthetic_input_root')):
        raise ValueError('PRESERVED_STATE_DIRECTORY_MISSING')
    return binding


def load(project, root, *, _local_worker=False, _prepare=False):
    project, root = no_symlinks(project), no_symlinks(root)
    resources = project.parent
    if project.name != 'candidate' or resources.name != 'Resources' or resources.parent.name != 'Contents':
        raise ValueError('PORTABLE_BUNDLE_INVALID')
    import plistlib
    app = resources.parents[1]
    # Leaf workers use a scratch HOME for caches. Bundle admission must use
    # the real OS account, as preserved_state already does, not that scratch.
    home = no_symlinks(Path(pwd.getpwuid(os.getuid()).pw_dir))
    allowed = app in {Path('/Applications/OmniForge.app'), home/'Applications/OmniForge.app'}
    # Only the existing explicit run/build staging shape is admitted for tests.
    parts = app.parts
    staged = (app.is_relative_to(home) and len(parts) >= 5 and
              parts[-5] == '.local-runs' and re.fullmatch(r'run-[0-9]{3,}', parts[-3]) and
              parts[-2:] == ('build', 'OmniForge.app'))
    worker = (_local_worker and Path(sys.argv[0]).resolve() == project/'omniforge/local_document_worker.py' and
              Path(sys.executable).resolve().is_relative_to(resources/'runtime/python'))
    if not allowed and not staged and not worker:
        raise ValueError('PORTABLE_BUNDLE_LOCATION_INVALID')
    info = plistlib.loads(no_symlinks(app/'Contents/Info.plist').read_bytes())
    if info.get('CFBundleIdentifier') != 'local.omniforge.candidate':
        raise ValueError('PORTABLE_BUNDLE_ID_INVALID')
    config = json.loads(no_symlinks(resources/'native-config.json').read_text())
    if config.get('schema') != CONFIG_SCHEMA:
        raise ValueError('PORTABLE_CONFIG_INVALID')
    binding = preserved_state(resources, config)
    if binding is None:
        data_root(root)
    elif _prepare:
        data_root(root)
    elif _local_worker and worker:
        data_root(root)
    elif root != Path(binding['state_project_root']):
        raise ValueError('PRESERVED_STATE_RUNTIME_ROOT_INVALID')
    manifest_path = no_symlinks(resources/'portable-payload.json')
    if digest(manifest_path) != config.get('portable_manifest_sha256'):
        raise ValueError('PORTABLE_MANIFEST_CHANGED')
    manifest = json.loads(manifest_path.read_text())
    if manifest.get('schema') != SCHEMA:
        raise ValueError('PORTABLE_MANIFEST_INVALID')
    if manifest.get('platform') != 'Darwin' or platform.system() != 'Darwin':
        raise ValueError('PORTABLE_MAC_REQUIRED')
    if manifest.get('architecture') != platform.machine():
        raise ValueError('PORTABLE_CPU_MISMATCH')
    minimum = tuple(map(int, manifest['minimum_macos'].split('.')))
    current = tuple(map(int, platform.mac_ver()[0].split('.')))
    if current < minimum:
        raise ValueError('PORTABLE_MACOS_TOO_OLD')
    if digest(project/'run_omniforge.py') != config.get('entrypoint_sha256'):
        raise ValueError('PORTABLE_ENTRYPOINT_CHANGED')
    for p in project.rglob('*'):
        if p.is_symlink():
            raise ValueError('PORTABLE_CODE_SYMLINK')
        if p.is_file():
            if p.suffix.lower() in {'.pyc','.pyo','.so','.pyd','.dylib','.pth'}:
                raise ValueError('PORTABLE_UNTRACKED_CODE')
            if p.suffix.lower() == '.py' and p != project/'run_omniforge.py' and not p.is_relative_to(project/'omniforge'):
                raise ValueError('PORTABLE_UNTRACKED_CODE')
    fingerprint = hashlib.sha256()
    for p in sorted((project/'omniforge').rglob('*')):
        if p.is_symlink():
            raise ValueError('PORTABLE_CODE_SYMLINK')
        if p.is_file() and p.suffix in {'.py','.js','.mjs','.html','.css'}:
            fingerprint.update(p.relative_to(project).as_posix().encode())
            fingerprint.update(bytes.fromhex(digest(p)))
    if fingerprint.hexdigest() != config.get('code_sha256'):
        raise ValueError('PORTABLE_CODE_CHANGED')
    return resources, manifest


def verify_files(resources, manifest):
    records = manifest.get('files')
    if not isinstance(records, list) or not records:
        raise ValueError('PORTABLE_PAYLOAD_EMPTY')
    seen = set()
    for row in records:
        name = row['path']
        if name in seen or not name.startswith('runtime/'):
            raise ValueError('PORTABLE_PAYLOAD_ENTRY_INVALID')
        seen.add(name)
        path = resource_file(resources, name, symlink=bool(row.get('symlink')))
        if row.get('symlink') is not None:
            if not path.is_symlink() or os.readlink(path) != row['symlink'] or not path.exists():
                raise ValueError('PORTABLE_SYMLINK_CHANGED')
        elif path.is_symlink() or not path.is_file() or digest(path) != row['sha256']:
            raise ValueError('PORTABLE_PAYLOAD_CHANGED')
    actual = {p.relative_to(resources).as_posix() for p in (resources/'runtime').rglob('*')
              if p.is_file() or p.is_symlink()}
    if actual != seen:
        raise ValueError('PORTABLE_UNTRACKED_PAYLOAD')


def _process_path(pid):
    import ctypes
    libc = ctypes.CDLL('/usr/lib/libSystem.B.dylib', use_errno=True)
    buffer = ctypes.create_string_buffer(4096)
    size = libc.proc_pidpath(ctypes.c_int(pid), buffer, ctypes.c_uint32(len(buffer)))
    return Path(os.fsdecode(buffer.raw[:size])) if size > 0 else None


def native_verified(resources, claimed_manifest_sha256):
    """True only when this bundle's own native shell just verified the payload.

    The native shell runs the same full hash walk (PortablePayloadVerifier)
    against the same pinned manifest, then starts portable-prepare as its
    direct child with the manifest pin it checked. A claim alone is not
    enough: running Python by hand, from a test, or under any other parent
    keeps the full verify_files walk. The parent check is by executable path
    (proc_pidpath), and an orphaned child is re-parented to launchd, so a
    stale claim cannot ride on a finished shell. The native binary only
    starts this process after its own verification succeeded. Only two
    callers pass a claim: prepare, and the one engine_scope that the web
    backend's startup enters (see engine_scope). Every other caller still
    runs verify_files unconditionally.
    """
    if claimed_manifest_sha256 is None:
        return False
    config = json.loads(no_symlinks(resources/'native-config.json').read_text())
    pin = config.get('portable_manifest_sha256')
    if (not isinstance(pin, str) or claimed_manifest_sha256 != pin or
            digest(no_symlinks(resources/'portable-payload.json')) != pin):
        raise ValueError('PORTABLE_MANIFEST_CHANGED')
    import plistlib
    contents = resources.parent
    info = plistlib.loads(no_symlinks(contents/'Info.plist').read_bytes())
    executable = info.get('CFBundleExecutable')
    if not isinstance(executable, str) or not executable or '/' in executable:
        return False
    native = no_symlinks(contents/'MacOS'/executable)
    parent = _process_path(os.getppid())
    return parent is not None and parent.resolve() == native.resolve()


def bindings(resources, manifest):
    from . import tools
    rows = manifest.get('engines')
    # A payload may still carry a 'codex' entry and its files (the removed AI tab used it); the app no longer reads or runs it.
    ocr=manifest.get('ocr')
    if (not isinstance(ocr,dict) or ocr.get('executable')!='runtime/ocr/bin/tesseract' or
            ocr.get('tessdata')!='runtime/ocr/tessdata' or ocr.get('version')!='5.5.2'):
        raise ValueError('PORTABLE_HELPERS_REQUIRED')
    if manifest.get('renderer',{}).get('app')!='runtime/libreoffice/LibreOfficeDev.app':
        raise ValueError('PORTABLE_RENDERER_REQUIRED')
    if not isinstance(rows, list) or {r.get('id') for r in rows} != set(tools.TARGETS) or len(rows) != 3:
        raise ValueError('PORTABLE_ENGINE_SET_INVALID')
    py = resource_file(resources, manifest['python'], symlink=True)
    if py.resolve() != Path(sys.executable).resolve():
        raise ValueError('PORTABLE_PYTHON_NOT_BUNDLED')
    java = resource_file(resources, manifest['java'])
    node = resource_file(resources, manifest['node'])
    hashes = {r['path']:r.get('sha256') for r in manifest['files']}
    def expected(path):
        name = path.resolve().relative_to(resources).as_posix()
        if name not in hashes or not hashes[name]:
            raise ValueError('PORTABLE_EXECUTABLE_UNTRACKED')
        return hashes[name]
    result = {}
    for row in rows:
        engine = row['id']
        if row['version'] != tools.TARGETS[engine]['version']:
            raise ValueError('PORTABLE_ENGINE_VERSION_CHANGED')
        attempt = resource_file(resources, row['path'])
        artifacts = [{'path': p.relative_to(attempt).as_posix(), 'sha256': expected(p)}
                     for p in sorted((attempt/'runtime').rglob('*')) if p.is_file() and not p.is_symlink()]
        result[engine] = engine_receipt(engine, row['version'], attempt, resources/'runtime/engines', artifacts,
            row['source_url'], row['package_hash'], py=(py, expected(py)), node=(node, expected(node)), java=(java, expected(java)))
    return result


def updates_folder(root):
    """Where update-button engines live for the data root this scope was given.

    A leaf worker passes the usual data root below its scratch HOME; the engines are in the real account's one,
    so every process of one run uses the same engine. A preserved test state keeps its own folder.
    """
    relative = Path('Library/Application Support/OmniForge')
    if Path(root) == Path.home()/relative:
        return no_symlinks(Path(pwd.getpwuid(os.getuid()).pw_dir))/relative/'engine-updates'
    return Path(root)/'engine-updates'


def engine_receipt(engine, version, attempt, install_root, artifacts, source_url, package_hash, *, py, node, java):
    """The receipt tools.active returns for one engine folder run by the app's own Python, Node and Java.

    The engine folder is the bundled one or one the update button installed outside the app; py, node and java are
    (path, expected sha256) of the bundled runtimes either way.
    """
    runtime = attempt/'runtime'
    receipt = {'schema':'omniforge.portable-engine.v1','id':engine,'version':version,
               'path':str(attempt),'install_root':str(install_root),
               'verification':'startup_verified','artifacts':artifacts,
               'source_url':source_url,'package_hash':package_hash,
               'executables':[{'path':str(py[0]),'sha256':py[1]}]}
    if engine == 'kordoc':
        receipt['launch_command'] = [str(node[0]),str(runtime/'node_modules/kordoc/dist/cli.js')]
        receipt['command'] = receipt['launch_command']+['--version']
        receipt['executables'] = [{'path':str(node[0]),'sha256':node[1]}]
    else:
        code = 'import sys;sys.path.insert(0,'+repr(str(runtime))+');'
        if engine == 'opendataloader-pdf':
            code += 'import os;os.environ["PATH"]='+repr(str(java[0].parent)+':/usr/bin:/bin')+';'
            code += 'from opendataloader_pdf.wrapper import main;raise SystemExit(main())'
            jar = runtime/'opendataloader_pdf/jar/opendataloader-pdf-cli.jar'
            jar_sha256 = {row['path']:row['sha256'] for row in artifacts}.get(jar.relative_to(attempt).as_posix())
            receipt.update(jar_path=str(jar),jar_sha256=jar_sha256,java_path=str(java[0]),java_sha256=java[1])
        else:
            code += 'import anydoc;print("AnyDoc "+'+repr(version)+')'
        receipt['launch_command'] = [str(py[0]),'-I','-S','-B','-c',code]
        receipt['command'] = receipt['launch_command'] + (['--help'] if engine == 'opendataloader-pdf' else [])
    return receipt


# Set while an engine_scope is open: where the update button keeps its engines, and the bundle it runs them with.
# The update screen's API (engine_update_jobs) reads it; None outside the installed app.
ACTIVE_UPDATES = None


def update_runtimes(resources, manifest):
    """(path, pinned sha256) of the bundled Python, Java and Node, as engine_receipt and engine_updates.install take them."""
    pins = {r['path']:r.get('sha256') for r in manifest['files']}
    runtimes = {}
    for name in ('python','java','node'):
        path = resource_file(resources, manifest[name], symlink=name == 'python')
        runtimes[name] = (path, pins[path.resolve().relative_to(resources).as_posix()])
    return runtimes


@contextmanager
def engine_scope(project, root, *, _local_worker=False, native_manifest_sha256=None):
    """Bind the bundle's pinned engines for the duration of this scope.

    native_manifest_sha256 is passed only by run_omniforge.main for the `web`
    backend that the native shell starts right after portable-prepare, and
    only into the single scope that wraps the whole backend run. It is checked
    once, here at entry, by native_verified (claimed pin == native-config pin
    == manifest digest, and the direct parent is this bundle's own native
    executable). The decision is not stored anywhere: later scopes, including
    any opened in the same process, by library/conversion children (parent is
    Python, not the shell) or by _local_worker, get the default None and run
    the full verify_files walk as before.
    """
    from . import tools
    resources, manifest = load(project, root, _local_worker=_local_worker)
    if _local_worker or not native_verified(resources, native_manifest_sha256):
        verify_files(resources, manifest)
    chosen = bindings(resources, manifest)
    # Engines the user installed with the update button replace the bundled ones here, each only after
    # engine_updates checked it against the approval list file by file. One that fails is left out, so the
    # bundled engine runs; engine_updates.state tells the screen why.
    from . import engine_approvals, engine_updates
    updates_root = updates_folder(root)
    updates = engine_updates.load(updates_root)
    runtimes = update_runtimes(resources, manifest) if updates['engines'] else {}
    for engine, record in updates['engines'].items():
        chosen[engine] = engine_receipt(engine, record['version'], Path(record['path']), updates_root, record['artifacts'],
            record['source_url'], record['package_hash'], py=runtimes['python'], node=runtimes['node'], java=runtimes['java'])
    previous_list = engine_approvals.use_fetched(updates['list'])
    global ACTIVE_UPDATES
    previous_updates, ACTIVE_UPDATES = ACTIVE_UPDATES, {'root': updates_root, 'resources': resources, 'manifest': manifest}
    # Spawned library children import convert before entering this scope.
    # Refresh its cached PDF paths explicitly, and restore them on exit.
    from . import convert as core, source_image
    pdf_fields=('ENGINE_VERSION','RUNTIME','JAVA','JAR','JAR_SHA256')
    old_pdf=tuple(getattr(core,name) for name in pdf_fields)
    previous = (getattr(tools,'PORTABLE_RECEIPTS',None),tools.JAVA,tools.PORTABLE_OCR,tools.PORTABLE_CODEX,tools.PORTABLE_RENDERER)
    tools.PORTABLE_RECEIPTS = chosen
    tools.JAVA = resource_file(resources, manifest['java'])
    pins = {r['path']:r.get('sha256') for r in manifest['files']}
    if manifest.get('ocr'):
        ocr = manifest['ocr']
        tools.PORTABLE_OCR = {'executable':str(resource_file(resources,ocr['executable'])),
                             'sha256':pins[ocr['executable']], 'tessdata':str(resource_file(resources,ocr['tessdata']))}
    tools.PORTABLE_RENDERER = str(resource_file(resources,manifest['renderer']['app']))
    old_renderer=(source_image.LO_APP,source_image.LO_BIN)
    source_image.LO_APP=Path(tools.PORTABLE_RENDERER)
    source_image.LO_BIN=source_image.LO_APP/'Contents/MacOS/soffice'
    try:
        core.load_installed_runtime()
        yield
    finally:
        ACTIVE_UPDATES = previous_updates
        engine_approvals.use_fetched(previous_list)
        tools.PORTABLE_RECEIPTS, tools.JAVA, tools.PORTABLE_OCR, tools.PORTABLE_CODEX,tools.PORTABLE_RENDERER = previous
        source_image.LO_APP,source_image.LO_BIN=old_renderer
        for name,value in zip(pdf_fields,old_pdf):setattr(core,name,value)


def prepare(project, root, *, native_manifest_sha256=None):
    """Check each included engine; commit readiness only after all checks pass."""
    root = data_root(root)
    resources, manifest = load(project, root, _prepare=True)
    # The native shell already hashed every payload file moments ago; see
    # native_verified for why only that exact parent may skip the repeat.
    if not native_verified(resources, native_manifest_sha256):
        verify_files(resources, manifest)
    receipts = bindings(resources, manifest)
    runtime_versions = manifest['runtime_versions']
    if platform.python_version() != runtime_versions['python'] or sys.version_info[:2] != (3,14):
        raise ValueError('PORTABLE_PYTHON_VERSION_CHANGED')
    env = {'PATH':'/usr/bin:/bin','HOME':str(Path.home()),'LANG':'en_US.UTF-8',
           'PYTHONDONTWRITEBYTECODE':'1'}
    versions = []
    for name, expected in manifest['libraries'].items():
        if importlib.metadata.version(name) != expected:
            raise ValueError('PORTABLE_LIBRARY_VERSION_CHANGED')
        versions.append({'name':name,'version':expected})
    # Detect native-library loading failures before opening the product UI.
    import PIL.Image, olefile, markdown_it, pymupdf
    # The existing guardian closes owned children when the preparation process
    # exits or is cancelled. No detached converter is left behind on app quit.
    from .process import run_process
    checks = no_symlinks(root/'logs'/('setup-checks-'+uuid.uuid4().hex))
    checks.mkdir(parents=True,mode=0o700)
    def check_command(command,label,timeout=60,extra_env=None):
        out,err=checks/(label+'-stdout.txt'),checks/(label+'-stderr.txt')
        with out.open('xb') as stdout,err.open('xb') as stderr:
            code=run_process(command,cwd=resources,env={**env,**(extra_env or {})},stdout=stdout,stderr=stderr,timeout=timeout)
        if code or out.stat().st_size+err.stat().st_size>1024*1024:
            raise ValueError('PORTABLE_ENGINE_START_FAILED')
        return out.read_text(errors='replace'),err.read_text(errors='replace')
    def engine(receipt):
        output,_=check_command(receipt['command'],receipt['id'])
        if receipt['id']=='kordoc' and output.strip()!=receipt['version']:
            raise ValueError('PORTABLE_ENGINE_VERSION_CHANGED')
    def node():
        output,_=check_command([str(resource_file(resources,manifest['node'])),'--version'],'node',30)
        if output.strip()!='v'+runtime_versions['node']:
            raise ValueError('PORTABLE_NODE_VERSION_CHANGED')
    def java():
        _,output=check_command([str(resource_file(resources,manifest['java'])),'-XX:-UsePerfData','-version'],'java',30)
        if ('version "'+runtime_versions['java']+'"') not in output:
            raise ValueError('PORTABLE_JAVA_VERSION_CHANGED')
    def tessdata(ocr):
        # Per-check environment: no shared dict is mutated across threads.
        return {'TESSDATA_PREFIX':str(resource_file(resources,ocr['tessdata']))}
    def ocr_version(ocr):
        output,_=check_command([str(resource_file(resources,ocr['executable'])),'--version'],'ocr-version',30,tessdata(ocr))
        if not output.startswith('tesseract '+ocr['version']+'\n'):
            raise ValueError('PORTABLE_OCR_VERSION_CHANGED')
    def ocr_languages(ocr):
        output,_=check_command([str(resource_file(resources,ocr['executable'])),'--list-langs'],'ocr-languages',30,tessdata(ocr))
        if not {'kor','eng'}.issubset(set(output.splitlines())):
            raise ValueError('PORTABLE_OCR_LANGUAGES_MISSING')
    jobs=[(engine,receipt) for receipt in receipts.values()]+[(node,),(java,)]
    if manifest.get('ocr'):
        jobs+=[(ocr_version,manifest['ocr']),(ocr_languages,manifest['ocr'])]
    # The checks are independent, so they run at once. Every one is waited
    # for (run_process stops its own process group), then the first failure
    # in the old sequential order is raised, keeping the same error code.
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures=[pool.submit(*job) for job in jobs]
    for future in futures:
        future.result()
    for relative in ('.local-runs/web','.local-runs/inputs','.local-runs/engines','logs','outputs'):
        folder = no_symlinks(root/relative)
        folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    marker = root/'.local-runs/inputs/synthetic-fixtures.json'
    if marker.exists():
        no_symlinks(marker)
        if json.loads(marker.read_text()).get('synthetic') is not True:
            raise ValueError('PORTABLE_INPUT_MARKER_CHANGED')
    else:
        from .tools import write_new
        write_new(marker,{'synthetic':True,'description':'Empty startup scope; user chooses documents explicitly.'})
    report = {'schema':READY_SCHEMA,'ready':True,'download':False,'global_changes':False,
              'architecture':manifest['architecture'],'engines':[{'id':r['id'],'version':r['version'],
              'ready':True} for r in receipts.values()],'libraries':versions,
              'manifest_sha256':digest(resources/'portable-payload.json')}
    from .tools import write_new
    # Append a tiny immutable check receipt; no settings or completed results replaced.
    write_new(root/'logs'/('setup-'+uuid.uuid4().hex+'.json'),report)
    return report


def main(project, root, native_manifest_sha256=None):
    try:
        report = prepare(project, root, native_manifest_sha256=native_manifest_sha256)
        print(json.dumps(report,ensure_ascii=False))
        return 0
    except (OSError,ValueError,KeyError,TypeError,ImportError,subprocess.SubprocessError) as exc:
        code = str(exc)
        if not re.fullmatch(r'PORTABLE_[A-Z_]+',code):
            code = 'PORTABLE_SETUP_FAILED'
        print(json.dumps({'schema':READY_SCHEMA,'ready':False,'error':code,
                          'message':'앱에 포함된 실행 환경을 확인하지 못했습니다. 원본과 기존 결과는 보존됩니다.'},ensure_ascii=False))
        return 2
