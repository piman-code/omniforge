"""Prepare the approval of a newer engine version: the list entry and the evidence for it. Approves nothing.

    <bundled python> -B scripts/approve_engine.py --engine anydoc --version 0.2.5 --output .local-runs/engine-approval/run-001

What it does, in a new folder that must not exist yet:
  1. downloads the version from its official registry and unpacks it with the app's own code (engine_updates),
     so the hashes written here are the ones the app will compute;
  2. writes the entry: package_hash, tree_sha256 and, for Kordoc, packages (from an npm lock file, see --lock);
  3. installs that entry with the app's real install() into a scratch folder: hash checks, then one start of the
     engine with the network denied. Nothing is downloaded a second time;
  4. converts the fixed synthetic documents with that engine (verify_quality.py --engine-updates) and compares the
     results with the product baseline.
It writes ENTRY.json and APPROVAL-REPORT.json. It never edits engine-approvals.json: a person reads the report and
adds the entry. A difference from the baseline is reported, not explained away; the baseline is not touched.
"""
import argparse
import copy
import json
from pathlib import Path
import re
import subprocess
import sys

PRODUCT = Path(__file__).resolve().parents[1]
SOURCE = PRODUCT / 'src'
RESOURCES = PRODUCT / 'build-inputs/macos-arm64-v1/Contents/Resources'
sys.dont_write_bytecode = True
sys.path.insert(0, str(SOURCE))
from omniforge import engine_approvals as approvals, engine_updates as updates, tools  # noqa: E402


class Refused(ValueError):
    pass


def refuse(code):
    raise Refused('ENGINE_APPROVAL_' + code)


class Cached:
    """A fetch that asks the registry once per URL. `seen` is every URL the draft and the installation needed."""
    def __init__(self, fetch):
        self.fetch, self.seen = fetch, {}

    def __call__(self, url, hosts, maximum):
        tools._url(url, hosts)
        if url not in self.seen: self.seen[url] = bytes(self.fetch(url, hosts, maximum))
        return self.seen[url]


def lock_packages(lock, version):
    """The packages of a Kordoc installation, from an npm lock file (lockfileVersion 3).

    Development, optional and peer packages are left out, as in the bundled installation. Every package must come
    from the npm registry under its own name and version: the app rebuilds that URL itself and never reads this one.
    """
    rows = lock.get('packages') if isinstance(lock, dict) else None
    if not isinstance(rows, dict) or lock.get('lockfileVersion') != 3: refuse('LOCK_INVALID')
    found = []
    for path, row in sorted(rows.items()):
        if path == '': continue
        if not isinstance(row, dict): refuse('LOCK_INVALID')
        if row.get('dev') or row.get('optional') or row.get('peer') or row.get('devOptional'): continue
        name = path.rsplit('node_modules/', 1)[-1]
        if (not path.startswith('node_modules/') or row.get('link') or row.get('name', name) != name
                or not isinstance(row.get('version'), str) or not isinstance(row.get('integrity'), str)
                or row.get('resolved') != f"https://registry.npmjs.org/{name}/-/{name.rsplit('/', 1)[-1]}-{row['version']}.tgz"):
            refuse('LOCK_PACKAGE_NOT_FROM_REGISTRY')
        found.append({'path': path, 'name': name, 'version': row['version'], 'integrity': row['integrity']})
    main = [row for row in found if row['path'] == 'node_modules/kordoc']
    if len(main) != 1 or main[0]['version'] != version: refuse('LOCK_NOT_FOR_THIS_VERSION')
    return found


def npm_lock(version, work):
    """Ask npm (the bundled one) which packages kordoc@version needs. Only the lock file is written; no package script runs."""
    node = RESOURCES / 'runtime/node/bin/node'
    npm = RESOURCES / 'runtime/node/lib/node_modules/npm/bin/npm-cli.js'
    folder = work / 'npm-lock'
    for name in ('', 'home', 'project'): (folder / name).mkdir()
    for name in ('user.npmrc', 'global.npmrc'): (folder / name).write_bytes(b'')
    command = [str(node), str(npm), 'install', 'kordoc@' + version, '--package-lock-only', '--ignore-scripts', '--no-audit',
               '--no-fund', '--registry', 'https://registry.npmjs.org', '--strict-ssl=true',
               '--userconfig', str(folder / 'user.npmrc'), '--globalconfig', str(folder / 'global.npmrc'),
               '--cache', str(folder / 'cache'), '--prefix', str(folder / 'project')]
    env = {'PATH': '/usr/bin:/bin', 'HOME': str(folder / 'home'), 'TMPDIR': str(folder / 'home'), 'LANG': 'en_US.UTF-8'}
    done = subprocess.run(command, cwd=folder / 'project', env=env, capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
    (folder / 'npm.log').write_text(done.stdout + done.stderr)
    if done.returncode != 0 or not (folder / 'project/package-lock.json').is_file(): refuse('NPM_LOCK_FAILED')
    return json.loads((folder / 'project/package-lock.json').read_bytes())


def draft(engine, version, work, fetch, lock=None):
    """Download and unpack one version as the app would, and return its list entry."""
    if engine not in approvals.ENGINES: refuse('UNKNOWN_ENGINE')
    if not isinstance(version, str) or not approvals._VERSION.fullmatch(version): refuse('VERSION_INVALID')
    if approvals.number(version) <= approvals.number(approvals.BUNDLED_VERSIONS[engine]): refuse('NOT_NEWER_THAN_BUNDLED')
    entry = {'version': version, 'source_url': approvals.SOURCES[engine].format(version=version)}
    attempt = work / 'unpacked'
    attempt.mkdir()
    if engine == 'kordoc':
        packages = lock_packages(lock, version)
        entry['package_hash'] = next(row['integrity'] for row in packages if row['path'] == 'node_modules/kordoc')
        # Before anything is downloaded or unpacked: every path, name, version and hash reads as the app requires.
        listing(engine, {**entry, 'packages': packages})
        updates._download_kordoc({**entry, 'packages': packages}, attempt, fetch)
    else:
        try: metadata = json.loads(updates._get(fetch, entry['source_url'], updates.PYPI_HOSTS, 4 * 1024 * 1024))
        except ValueError: refuse('PACKAGE_METADATA_INVALID')
        offered = [row for row in (metadata.get('urls') if isinstance(metadata, dict) else None) or []
                   if isinstance(row, dict) and str(row.get('filename', '')).endswith(updates.WHEEL_SUFFIX[engine])]
        digest = (offered[0].get('digests') or {}).get('sha256') if len(offered) == 1 else None
        if not isinstance(digest, str) or offered[0].get('yanked'): refuse('ONE_WHEEL_FOR_THIS_MAC_REQUIRED')
        entry['package_hash'] = digest
        # Checks the metadata, the absence of dependencies and the downloaded bytes against that digest.
        updates._download_python(engine, entry, attempt, fetch)
    entry['tree_sha256'] = updates.tree_digest(updates._artifacts(attempt))
    if engine == 'kordoc': entry['packages'] = packages
    return entry


def listing(engine, entry):
    """The shipped list plus this one entry, as bytes; refused unless it reads as an approval list."""
    value = copy.deepcopy(approvals._SHIPPED)
    value['engines'][engine].append(entry)
    data = json.dumps(value).encode('utf-8')
    approvals.parse(data)
    return data


def confirm(engine, entry, work, fetch, runtimes):
    """Install the entry with the app's own install(): hash checks and one start of the engine with the network denied."""
    root = work / 'updates'
    root.mkdir(mode=0o700)
    (root / 'approvals.json').write_bytes(listing(engine, entry))
    row = updates.install(root, engine, entry['version'], fetch=fetch, **runtimes)
    return root, row


def quality(engine, version, root, output):
    """Convert the fixed synthetic documents with the installed engine. Returns the report and whether that engine really ran."""
    done = subprocess.run([sys.executable, '-B', str(PRODUCT / 'scripts/verify_quality.py'), '--output', str(output),
                           '--engine-updates', str(root)], capture_output=True, text=True, timeout=1200)
    path = output / 'ENGINE-QUALITY-RESULT.json'
    if not path.is_file(): return {'passed': False, 'error': 'QUALITY_NOT_RUN', 'output': (done.stdout + done.stderr)[-2000:]}
    report = json.loads(path.read_text())
    ran = (report.get('engines') or {}).get(engine) == version
    return {'passed': report.get('passed') is True and done.returncode == 0 and ran, 'engine_ran': ran,
            'engines': report.get('engines'), 'report': str(path), 'corrupt_rejected': report.get('corrupt_rejected'),
            # What these four documents do not show. For Kordoc that includes equations: hwp_equations.mjs is pinned to
            # the bundled Kordoc's files and has to be reviewed by hand before a newer Kordoc is approved.
            'not_covered': list(report.get('limitations') or []) + (['Kordoc equation repair (hwp_equations.mjs file pins)'] if engine == 'kordoc' else []),
            'checks': [{key: row.get(key) for key in ('format', 'saved', 'semantic_checks', 'errors', 'observed_error',
                        'byte_baseline_equal', 'quality_baseline_equal', 'asset_baseline_equal', 'passed')} for row in report.get('checks', [])]}


def run_folder(path, base):
    """An absolute new <base>/.local-runs/<group>/run-NNN folder with no link on the way."""
    if '..' in Path(path).parts: refuse('OUTPUT_EXPECTED_LOCAL_RUN')
    path = Path(path).absolute()
    try: parts = path.relative_to(base).parts
    except ValueError: refuse('OUTPUT_OUTSIDE_PROJECT')
    if len(parts) != 3 or parts[0] != '.local-runs' or not re.fullmatch(r'run-\d{3,}', parts[2]): refuse('OUTPUT_EXPECTED_LOCAL_RUN')
    if path.exists() or any(item.is_symlink() for item in (path, *path.parents)): refuse('OUTPUT_ALREADY_EXISTS_OR_LINKED')
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--engine', required=True, choices=approvals.ENGINES)
    parser.add_argument('--version', required=True)
    parser.add_argument('--output', required=True, type=Path, help='new folder: .local-runs/<group>/run-NNN')
    parser.add_argument('--lock', type=Path, help='Kordoc only: an npm package-lock.json to use instead of asking npm')
    args = parser.parse_args()
    from omniforge import portable
    manifest = json.loads((RESOURCES / 'portable-payload.json').read_text())
    runtimes = portable.update_runtimes(RESOURCES, manifest)
    if Path(sys.executable).resolve() != runtimes['python'][0].resolve():
        raise SystemExit('ENGINE_APPROVAL_RUN_WITH_BUNDLED_PYTHON: ' + str(runtimes['python'][0]))
    work = run_folder(args.output, PRODUCT)
    quality_run = run_folder(SOURCE / '.local-runs' / (work.parent.name + '-quality') / work.name, SOURCE)
    before = (PRODUCT / 'engine-approvals.json').read_bytes()
    work.mkdir(parents=True)
    fetch = Cached(tools._fetch)
    lock = None
    if args.engine == 'kordoc':
        try: lock = json.loads(args.lock.read_bytes()) if args.lock else npm_lock(args.version, work)
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc: raise SystemExit('ENGINE_APPROVAL_LOCK_UNAVAILABLE: ' + str(exc))
    try: entry = draft(args.engine, args.version, work, fetch, lock)
    except ValueError as exc:
        (work / 'APPROVAL-REPORT.json').write_text(json.dumps({'schema': 'omniforge.engine-approval-report.v1', 'engine': args.engine,
            'version': args.version, 'ready': False, 'error': str(exc), 'requests': sorted(fetch.seen)}, indent=2) + '\n')
        print(json.dumps({'ready': False, 'report': str(work / 'APPROVAL-REPORT.json'), 'error': str(exc)}))
        return 1
    (work / 'ENTRY.json').write_text(json.dumps(entry, indent=2) + '\n')
    report = {'schema': 'omniforge.engine-approval-report.v1', 'engine': args.engine, 'version': args.version,
              'entry': str(work / 'ENTRY.json'), 'requests': sorted(fetch.seen), 'installed': False, 'quality': None}
    if lock is not None:
        # Kordoc loads some of these on demand. They are not installed (as in the bundled Kordoc), so whether a newer
        # Kordoc needs one of them is a question for the person approving it; the conversions below do not answer it.
        report['left_out_packages'] = sorted(path for path, row in lock['packages'].items()
                                             if path and any(row.get(key) for key in ('dev', 'optional', 'peer', 'devOptional')))
    try:
        root, row = confirm(args.engine, entry, work, fetch, runtimes)
        report.update(installed=True, attempt=row['attempt'], requests=sorted(fetch.seen))
        report['quality'] = quality(args.engine, args.version, root, quality_run)
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        report['error'] = str(exc) or type(exc).__name__
    report['list_file_untouched'] = (PRODUCT / 'engine-approvals.json').read_bytes() == before
    # ready: installs, starts, and converts the synthetic documents exactly as the baseline. Anything else is for a person to read.
    report['ready'] = bool(report['installed'] and report['quality'] and report['quality']['passed'] and report['list_file_untouched'])
    (work / 'APPROVAL-REPORT.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'ready': report['ready'], 'report': str(work / 'APPROVAL-REPORT.json'), 'entry': report['entry'],
                      'error': report.get('error')}, ensure_ascii=False))
    return 0 if report['ready'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
