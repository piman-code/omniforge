"""Assemble a new local candidate from explicit pinned inputs; never install."""
from pathlib import Path, PurePosixPath
import argparse
import hashlib
import json
import os
import plistlib
import re
import shutil
import stat
import struct
import subprocess

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from product_contract import require_source, validate_build_evidence, identity as product_identity

PRODUCT = Path(__file__).resolve().parents[1]

# A public build leaves two parts of the pinned snapshot out of the app: the Codex runtime (the app no longer runs it)
# and the old work scripts and notes in build-source/. build-source/ is made again below from KEPT_BUILD_SOURCE: the
# license, the source archives owed under AGPL/GPL, and the records of where they came from.
OMITTED = ('Contents/Resources/runtime/codex', 'Contents/Resources/build-source')
KEPT_BUILD_SOURCE = ('COPYING.AGPL-3.0', 'SOURCE-ARCHIVES.json', 'RENDERER-RELOCATION.json',
                     'pymupdf-1.27.2.tar.gz', 'mupdf-1.27.2-source.tar.gz', 'OpenJDK26U-jdk-sources_26.0.1_8.tar.gz')
# Source archives of the libraries in the bundled LibreOffice that carry a source obligation (LGPL/MPL options; cairo's
# binary was also edited, see THIRD-PARTY-NOTICE.md). Exact versions and SHA-256 from LibreOffice's download.lst at core
# commit 2c87e51e; get them from LIBREOFFICE_SOURCE_URL into build-inputs/libreoffice-sources/ (not in git).
LIBREOFFICE_SOURCE_URL = 'https://dev-www.libreoffice.org/src/'
LIBREOFFICE_SOURCES = {
    'cairo-1.18.4.tar.xz': '445ed8208a6e4823de1226a74ca319d3600e83f6369f99b14265006599c32ccb',
    'pixman-0.46.4.tar.xz': 'a098c33924754ad43f981b740f6d576c70f9ed1006e12221b1845431ebce1239',
    'liblangtag-0.6.8.tar.bz2': 'a96975b79ddd8fef6d9295c083fe3f1afa1a8898a57235d4069255ade44e5cf2',
    '5ade6ae2a99bc1e9e57031ca88d36dad-hyphen-2.8.8.tar.gz': '304636d4eccd81a14b6914d07b84c79ebb815288c76fe027b9ebff6ff24d5705',
}
# Home folders of the third-party build machines that made the bundled runtime (GitHub runners, LibreOffice's builder,
# package authors). They are upstream build records, not anyone's local data, and stay as they are.
THIRD_PARTY_BUILD_USERS = frozenset({'runner', 'cloudtest', 'admin', 'ec2-user', 'mong-e', 'isaacs', 'claudiahdz'})
HOME_PATH = re.compile(r'/Users/([A-Za-z0-9._-]+)/')
# Runtime files whose recorded text carries a local home path; the build rewrites them and re-pins them in the payload.
RUNTIME_REWRITES = ('runtime/ocr/licenses/tesseract-lang-4.1.0/INSTALL_RECEIPT.json',
                    'runtime/ocr/licenses/tesseract-5.5.2-installed-traineddata/INSTALL_RECEIPT.json')


def clone_contents(app, target):
    """Clone the snapshot's Contents with cp -c, entry by entry, never entering an omitted path (nothing is removed later)."""
    def walk(src, dst):
        dst.mkdir()
        for child in sorted(src.iterdir()):
            name = child.relative_to(app).as_posix()
            if name in OMITTED:
                continue
            if child.is_dir() and not child.is_symlink() and any(o.startswith(name + '/') for o in OMITTED):
                walk(child, dst / child.name)
            else:
                subprocess.run(['/bin/cp', '-cR', str(child), str(dst / child.name)], check=True)
        shutil.copystat(src, dst)
    walk(app / 'Contents', target)


def without_home(value):
    """Replace any /Users/<name>/ prefix in recorded text with ~/ so no build machine's home folder is shipped."""
    if isinstance(value, dict):
        return {k: without_home(v) for k, v in value.items()}
    if isinstance(value, list):
        return [without_home(v) for v in value]
    if not isinstance(value, str):
        return value
    return HOME_PATH.sub(lambda m: m[0] if m[1] in THIRD_PARTY_BUILD_USERS else '~/', value)


def public_payload(path):
    value = json.loads(path.read_text())
    value.pop('codex', None)
    value['files'] = [row for row in value['files'] if not row['path'].startswith('runtime/codex/')]
    rows = {row['path']: row for row in value['files']}
    for name in RUNTIME_REWRITES:
        target = path.parent / name
        require(name in rows and target.is_file() and not target.is_symlink(), 'RUNTIME_REWRITE_MISSING')
        text = target.read_text()
        target.write_text(without_home(text))  # a cp -c clone: writing it leaves the pinned input untouched
        target.chmod(rows[name]['mode'])
        rows[name]['sha256'], rows[name]['size'] = sha(target), target.stat().st_size
    write(path, without_home(value))


def libreoffice_sources(folder, target):
    """Copy the pinned LibreOffice library sources after checking each SHA-256; record where each came from."""
    target.mkdir()
    rows = []
    for name, sha in sorted(LIBREOFFICE_SOURCES.items()):
        source = folder / name
        require(source.is_file() and not source.is_symlink(), 'LIBREOFFICE_SOURCE_MISSING: ' + name)
        require(hashlib.sha256(source.read_bytes()).hexdigest() == sha, 'LIBREOFFICE_SOURCE_CHANGED: ' + name)
        subprocess.run(['/bin/cp', '-c', str(source), str(target / name)], check=True)
        rows.append({'file': name, 'sha256': sha, 'url': LIBREOFFICE_SOURCE_URL + name})
    write(target / 'SOURCES.json', {'schema': 'omniforge.libreoffice-sources.v1',
                                    'libreoffice_core_commit': '2c87e51eeaa2b413ff4ae097b2705eea1995d8e5', 'files': rows})


def public_build_source(snapshot, build_source, libreoffice_source_folder):
    build_source.mkdir()
    for name in KEPT_BUILD_SOURCE:
        subprocess.run(['/bin/cp', '-c', str(snapshot / name), str(build_source / name)], check=True)
    libreoffice_sources(libreoffice_source_folder, build_source / 'libreoffice-sources')
    provenance = json.loads((snapshot / 'OFFICIAL-LICENSE-PROVENANCE.json').read_text())
    provenance['files'] = [row for row in provenance['files'] if row.get('component') != 'Codex']
    write(build_source / 'OFFICIAL-LICENSE-PROVENANCE.json', provenance)
    shutil.copy2(PRODUCT / 'THIRD-PARTY-NOTICE.md', build_source / 'THIRD-PARTY-NOTICE.md')


def shipped_runtime(runtime):
    """A runtime inventory without what OMITTED leaves out and without RUNTIME_REWRITES (those are re-pinned in the
    payload, which the app checks itself). Used on both the snapshot and the built app so they compare."""
    files, links = inventory(runtime)
    for name in RUNTIME_REWRITES:  # rewritten on purpose by public_payload; pinned again there
        files.pop(PurePosixPath(name).relative_to('runtime').as_posix())
    skip = tuple(PurePosixPath(o).relative_to('Contents/Resources/runtime').as_posix() + '/'
                 for o in OMITTED if o.startswith('Contents/Resources/runtime/'))
    return ({k: v for k, v in files.items() if not k.startswith(skip)},
            {k: v for k, v in links.items() if not k.startswith(skip)})


def product_version():
    text = (PRODUCT / 'src/omniforge/__init__.py').read_text()
    match = re.search(r'^__version__ = "([0-9]+\.[0-9]+\.[0-9]+)"$', text, re.M)
    require(match, 'VERSION_MISSING')
    return match.group(1)


def require_no_home_paths(app):
    """Fail the build if any /Users/<name>/ path other than a known third-party build machine's appears in the app.

    Compressed source archives are opaque here; they are upstream tarballs pinned by SHA in SOURCE-ARCHIVES.json."""
    pattern = re.compile(rb'/Users/([A-Za-z0-9._-]+)/')
    allowed = {u.encode() for u in THIRD_PARTY_BUILD_USERS}
    def personal(data):
        return any(m[1] not in allowed for m in pattern.finditer(data))
    found = []
    for folder, _, names in os.walk(app):
        for name in names:
            p = Path(folder) / name
            if p.is_symlink():
                if personal(os.readlink(p).encode() + b'/'):
                    found.append(p.relative_to(app).as_posix())
                continue
            with p.open('rb') as stream:
                tail = b''
                for block in iter(lambda: stream.read(4 * 1024 * 1024), b''):
                    if personal(tail + block):
                        found.append(p.relative_to(app).as_posix())
                        break
                    tail = block[-256:]
    require(not found, 'HOME_PATH_IN_APP: ' + ', '.join(found[:20]))


def require(condition, code):
    if not condition:
        raise ValueError(code)


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def relative(value):
    require(isinstance(value, str) and value and '\\' not in value and '\x00' not in value, 'INPUT_PATH_INVALID')
    p = PurePosixPath(value)
    require(not p.is_absolute() and '..' not in p.parts and str(p) == value and value != '.', 'INPUT_PATH_INVALID')
    return p


def plain_path(path):
    path = Path(os.path.abspath(path))
    require(not any(p.is_symlink() for p in (path, *path.parents)), 'PATH_SYMLINK')
    return path


def inventory(root):
    files, links = {}, {}
    for folder, dirs, names in os.walk(root, followlinks=False):
        for name in dirs + names:
            p = Path(folder) / name
            rel = p.relative_to(root).as_posix()
            info = p.lstat()
            if stat.S_ISLNK(info.st_mode):
                links[rel] = os.readlink(p)
            elif stat.S_ISREG(info.st_mode):
                files[rel] = {'sha256': sha(p), 'mode': stat.S_IMODE(info.st_mode)}
            else:
                require(stat.S_ISDIR(info.st_mode), 'SPECIAL_INPUT_FILE')
    return files, links


def validate_inputs(manifest_path):
    manifest_path = plain_path(manifest_path)
    value = json.loads(manifest_path.read_text())
    require(value.get('schema') == 'omniforge.build-inputs.v1', 'INPUT_SCHEMA_INVALID')
    root = plain_path(manifest_path.parent / relative(value.get('root')))
    require(root.is_dir(), 'INPUT_ROOT_MISSING')
    require(isinstance(value.get('files'), dict) and isinstance(value.get('symlinks'), dict), 'INPUT_INVENTORY_INVALID')
    require(not set(value['files']) & set(value['symlinks']), 'INPUT_INVENTORY_OVERLAP')
    for name in (*value['files'], *value['symlinks']):
        relative(name)
        require(name.startswith('Contents/'), 'INPUT_LAYOUT_INVALID')
        require(not name.startswith(('Contents/Resources/candidate/', 'Contents/_CodeSignature/')) and
                name not in ('Contents/Resources/native-config.json', 'Contents/Resources/preserved-state.json'), 'INPUT_STATE_FORBIDDEN')
    for name, target in value['symlinks'].items():
        require(isinstance(target, str) and target and not os.path.isabs(target), 'INPUT_SYMLINK_INVALID')
        parts = PurePosixPath(name).parts
        require(len(parts) >= 5 and parts[:3] == ('Contents', 'Resources', 'runtime'), 'INPUT_SYMLINK_LOCATION')
        try:
            resolved = (root / name).resolve(strict=True)
        except (OSError, RuntimeError):
            raise ValueError('INPUT_SYMLINK_BROKEN') from None
        require(resolved.is_relative_to(root.joinpath(*parts[:4])), 'INPUT_SYMLINK_ESCAPE')
    actual_files, actual_links = inventory(root)
    require(actual_files == value['files'], 'INPUT_FILES_CHANGED')
    require(actual_links == value['symlinks'], 'INPUT_SYMLINKS_CHANGED')
    return root, value


def source_files(root):
    require((root / 'run_omniforge.py').is_file() and (root / 'omniforge').is_dir(), 'SOURCE_MISSING')
    files, links = inventory(root)
    # What a test run left in src/.local-runs is not source and is never copied into the app (see the copytree below).
    files = {name: row for name, row in files.items() if PurePosixPath(name).parts[0] != '.local-runs'}
    links = {name: row for name, row in links.items() if PurePosixPath(name).parts[0] != '.local-runs'}
    require(not links, 'SOURCE_SYMLINK')
    require(all(name == 'run_omniforge.py' or name.startswith('omniforge/') for name in files), 'SOURCE_LAYOUT_INVALID')
    require(not any('__pycache__' in PurePosixPath(name).parts or Path(name).suffix in ('.pyc', '.pyo', '.so', '.pyd', '.dylib', '.pth') for name in files), 'SOURCE_BINARY_OR_CACHE')
    return files


def code(root):
    h = hashlib.sha256()
    for p in sorted((root / 'omniforge').rglob('*')):
        if p.is_file() and p.suffix in ('.py', '.js', '.mjs', '.html', '.css'):
            h.update(p.relative_to(root).as_posix().encode())
            h.update(bytes.fromhex(sha(p)))
    return h.hexdigest()


def macho_identity(path):
    data = bytearray(path.read_bytes())
    require(len(data) >= 32 and struct.unpack_from('<I', data)[0] == 0xfeedfacf, 'MACHO_THIN_64_REQUIRED')
    commands = struct.unpack_from('<I', data, 16)[0]
    offset, signature = 32, None
    for _ in range(commands):
        require(offset + 8 <= len(data), 'MACHO_COMMAND_INVALID')
        command, size = struct.unpack_from('<II', data, offset)
        require(size >= 8 and offset + size <= len(data), 'MACHO_COMMAND_INVALID')
        if command == 0x1d:
            require(signature is None and size == 16, 'MACHO_SIGNATURE_INVALID')
            begin, length = struct.unpack_from('<II', data, offset + 8)
            require(begin + length <= len(data), 'MACHO_SIGNATURE_RANGE_INVALID')
            signature = begin
            data[offset + 8:offset + 16] = bytes(8)
        if command == 0x19 and bytes(data[offset + 8:offset + 24]).rstrip(b'\0') == b'__LINKEDIT':
            data[offset + 32:offset + 40] = bytes(8)
            data[offset + 48:offset + 56] = bytes(8)
        offset += size
    require(signature is not None, 'MACHO_SIGNATURE_COMMAND_MISSING')
    return {'sha256': hashlib.sha256(data[:signature]).hexdigest(), 'code_bytes_before_signature': signature}


def compile_native(source, work, source_sha256):
    """Compile canonical host without mutating the archived pinned inputs."""
    require(not work.exists(), 'NATIVE_BUILD_ALREADY_EXISTS')
    swiftc = subprocess.check_output(['/usr/bin/xcrun', '--find', 'swiftc'], text=True).strip()
    sdk = subprocess.check_output(['/usr/bin/xcrun', '--sdk', 'macosx', '--show-sdk-path'], text=True).strip()
    require(Path(swiftc).is_file() and Path(sdk).is_dir(), 'NATIVE_TOOLCHAIN_MISSING')
    require(sha(source) == source_sha256, 'NATIVE_SOURCE_CHANGED')
    work.mkdir()
    cache, temporary = work / 'cache', work / 'tmp'
    cache.mkdir(); temporary.mkdir()
    binary = work / 'OmniForge'
    command = [swiftc, str(source), '-o', str(binary), '-sdk', sdk,
               '-target', 'arm64-apple-macosx13.0', '-module-name', 'OmniForge',
               '-module-cache-path', str(cache), '-Xcc', '-fmodules-cache-path=' + str(cache / 'clang'),
               '-framework', 'AppKit', '-framework', 'WebKit']
    environment = dict(os.environ, TMPDIR=str(temporary), CLANG_MODULE_CACHE_PATH=str(cache / 'clang'),
                       SWIFT_MODULECACHE_PATH=str(cache), MACOSX_DEPLOYMENT_TARGET='13.0')
    record = dict(schema='omniforge.product-native-build.v1', source=str(source),
                  source_sha256=source_sha256, command=command, sdk=sdk, compiler=swiftc,
                  compiler_version=subprocess.check_output([swiftc, '--version'], text=True).strip(),
                  runtime_recompiled=False, existing_cache_writes=False)
    write(work / 'BUILD-COMMAND.json', record)
    with (work / 'compile.log').open('wb') as log:
        result = subprocess.run(command, env=environment, stdout=log, stderr=subprocess.STDOUT, timeout=600)
    record.update(exit_code=result.returncode, source_unchanged=sha(source) == source_sha256)
    write(work / 'BUILD-RESULT.json', record)
    require(result.returncode == 0, 'NATIVE_COMPILE_FAILED')
    require(record['source_unchanged'], 'NATIVE_SOURCE_CHANGED')
    subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', str(binary)], check=True, capture_output=True)
    record.update(binary_sha256=sha(binary), native_unsigned_identity=macho_identity(binary))
    write(work / 'BUILD-RESULT.json', record)
    return binary, record


def build(manifest_path, output, build_number, source=None, verification=None):
    output = plain_path(output)
    require(not output.exists(), 'OUTPUT_ALREADY_EXISTS')
    require(re.fullmatch(r'[0-9]+\.[0-9]+', build_number), 'BUILD_INVALID')
    parts = output.parts
    require(len(parts) >= 5 and parts[-5] == '.local-runs' and re.fullmatch(r'run-[0-9]{3,}', parts[-3]) and
            parts[-2:] == ('build', 'OmniForge.app'), 'OUTPUT_LAYOUT_INVALID')
    report_path = output.parent / 'BUILD-REPORT.json'
    require(not os.path.lexists(report_path), 'REPORT_ALREADY_EXISTS')
    source = require_source(source)
    root, manifest = validate_inputs(manifest_path)
    verification_sha256 = validate_build_evidence(verification)
    require(sha(Path(manifest_path)) == product_identity()['inputs_sha256'], 'VERIFICATION_INPUTS_MISMATCH')
    desired = source_files(source)
    native = root / 'Contents/MacOS/OmniForge'
    input_native_identity = macho_identity(native)
    native_source = plain_path(PRODUCT / 'native/OmniForge.swift')
    require(native_source.is_file(), 'CANONICAL_NATIVE_SOURCE_MISSING')
    native_source_sha256 = sha(native_source)
    info = plistlib.loads((root / 'Contents/Info.plist').read_bytes())
    require(info.get('CFBundleIdentifier') == 'local.omniforge.candidate', 'BUNDLE_ID_INVALID')
    require((root / 'Contents/Resources/portable-payload.json').is_file(), 'PORTABLE_MANIFEST_MISSING')
    # All input checks precede the first output write. Never overwrite a stage.
    output.parent.mkdir(parents=True, exist_ok=True)
    output.mkdir()
    clone_contents(root, output / 'Contents')
    compiled_native, native_build = compile_native(native_source, output.parent / 'native-build', native_source_sha256)
    shutil.copy2(compiled_native, output / 'Contents/MacOS/OmniForge')
    identity = native_build['native_unsigned_identity']
    resources = output / 'Contents/Resources'
    public_payload(resources / 'portable-payload.json')
    shutil.copytree(source, resources / 'candidate', symlinks=False,
                    ignore=lambda folder, names: ['.local-runs'] if Path(folder) == Path(source) else [])
    base = '${HOME}/Library/Application Support/OmniForge'
    config = dict(schema='omniforge.native-portable.v1', python='${RESOURCES}/runtime/python/bin/python3',
        candidate_root='${RESOURCES}/candidate', entrypoint_sha256=sha(resources / 'candidate/run_omniforge.py'),
        code_sha256=code(resources / 'candidate'), portable_manifest_sha256=sha(resources / 'portable-payload.json'),
        state_project_root=base, state_root=base+'/.local-runs/web', synthetic_input_root=base+'/.local-runs/inputs',
        evidence_root=base+'/logs', downloads_root='${HOME}/Downloads/OmniForge', output_root=base+'/outputs',
        lock_path=base+'/native.lock', user_folder_selection=True)
    write(resources / 'native-config.json', config)
    info['CFBundleVersion'] = build_number
    info['CFBundleShortVersionString'] = product_version()
    (output / 'Contents/Info.plist').write_bytes(plistlib.dumps(info))
    build_source = resources / 'build-source'
    public_build_source(root / 'Contents/Resources/build-source', build_source, root.parent / 'libreoffice-sources')
    native_archive = build_source / 'product-native'
    native_archive.mkdir()
    shutil.copy2(native_source, native_archive / 'OmniForge.swift')
    write(native_archive / 'BUILD-RESULT.json', without_home(native_build))
    require(not (build_source / 'build_app.py').exists(), 'BUILD_SCRIPT_COLLISION')
    shutil.copy2(__file__, build_source / 'build_app.py')
    shutil.copy2(PRODUCT / 'scripts/product_contract.py', build_source / 'product_contract.py')
    provenance = dict(schema='omniforge.explicit-product-build.v1', build=build_number,
        verification_sha256=verification_sha256, build_script='build_app.py', build_script_sha256=sha(Path(__file__)),
        input_manifest_sha256=sha(Path(manifest_path)), source_native='compiled from product/native/OmniForge.swift',
        native_source_sha256=native_source_sha256, input_native_unsigned_identity=input_native_identity,
        native_unsigned_identity=identity, third_party_source_rebuild=False,
        candidate_files=desired, runtime_unchanged=True, preserved_state_included=False)
    write(build_source / 'PRODUCT-BUILD.json', without_home(provenance))
    inv_path = build_source / 'SOURCE-INVENTORY.json'
    old_inventory = json.loads(inv_path.read_text()) if inv_path.exists() else {}
    new_inventory = dict(schema='omniforge.product-source-inventory.v1',
        current_build_provenance='build-source/PRODUCT-BUILD.json',
        historical_inventory_metadata={k:v for k,v in old_inventory.items() if k != 'files'},
        native_source_status='product-native/OmniForge.swift compiled; build-source holds only this build and the kept license/source files',
        files=[dict(path=p.relative_to(resources).as_posix(), bytes=p.stat().st_size, sha256=sha(p))
               for p in sorted(build_source.rglob('*')) if p.is_file() and p != inv_path])
    write(inv_path, new_inventory)
    require(source_files(resources / 'candidate') == desired, 'STAGED_SOURCE_CHANGED')
    require_no_home_paths(output)
    subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', str(output)], check=True, capture_output=True)
    subprocess.run(['/usr/bin/codesign', '--verify', '--deep', '--strict', str(output)], check=True, capture_output=True)
    require(macho_identity(output / 'Contents/MacOS/OmniForge') == identity, 'NATIVE_CODE_CHANGED')
    checks = {}
    for flag in ('--portable-config-check', '--portable-payload-check'):
        proc = subprocess.run([str(output / 'Contents/MacOS/OmniForge'), flag, str(resources / 'native-config.json')],
                              capture_output=True, text=True, timeout=300)
        value = json.loads(proc.stdout)
        require(proc.returncode == 0 and value.get('valid') is True, 'PACKAGED_CHECK_FAILED_' + flag[2:])
        checks[flag] = value
    require(shipped_runtime(root / 'Contents/Resources/runtime') == shipped_runtime(resources / 'runtime'), 'RUNTIME_CHANGED')
    validate_inputs(manifest_path)
    require(source_files(source) == desired, 'SOURCE_CHANGED_DURING_BUILD')
    require(sha(native_source) == native_source_sha256, 'NATIVE_SOURCE_CHANGED_DURING_BUILD')
    require(validate_build_evidence(verification) == verification_sha256, 'VERIFICATION_CHANGED_DURING_BUILD')
    for row in new_inventory['files']:
        require(sha(resources / row['path']) == row['sha256'], 'SOURCE_INVENTORY_CHANGED')
    report = dict(schema='omniforge.product-build-report.v1', app=str(output), build=build_number,
        verification_sha256=verification_sha256, input_manifest_sha256=sha(Path(manifest_path)), code_sha256=config['code_sha256'],
        entrypoint_sha256=config['entrypoint_sha256'], source_files=len(desired),
        source_native='compiled from product/native/OmniForge.swift',
        native_source_sha256=native_source_sha256, input_native_unsigned_identity=input_native_identity, native_unsigned_identity=identity,
        runtime_unchanged=True, ad_hoc_codesign_verified=True, checks=checks,
        installed=False, state_preserved_receipt_included=False, external_calls=False)
    write(report_path, report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--build', required=True)
    parser.add_argument('--verification', required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.manifest, args.output, args.build, verification=args.verification), ensure_ascii=False))


if __name__ == '__main__':
    main()
