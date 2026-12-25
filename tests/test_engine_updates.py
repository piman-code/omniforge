"""The update button's back end: approved engines are fetched, checked, selected and reverted; nothing else gets in.

No network is used: `fetch` is a stand-in registry holding synthetic packages built here.
"""
import base64
import copy
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
import zipfile

from omniforge import engine_approvals as approvals, engine_updates as updates, portable, tools

ROOT = Path(__file__).resolve().parents[1]
NODE = ROOT / 'build-inputs/macos-arm64-v1/Contents/Resources/runtime/node/bin/node'
ANYDOC, KORDOC = '99.0.3', '99.0.1'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def integrity(data):
    return 'sha512-' + base64.b64encode(hashlib.sha512(data).digest()).decode()


def wheel(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for name, data in files.items(): archive.writestr(name, data)
    return buffer.getvalue()


def tarball(files, top='package', extra=()):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w:gz') as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(top + '/' + name); info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        for info in extra: archive.addfile(info)
    return buffer.getvalue()


def tree(files):
    return updates.tree_digest([{'path': 'runtime/' + name, 'sha256': sha(data)} for name, data in files.items()])


ANYDOC_FILES = {'anydoc/__init__.py': b'def format_from_extension(value):\n    return value.lstrip(".")\n',
                f'firecrawl_anydoc-{ANYDOC}.dist-info/METADATA': f'Metadata-Version: 2.1\nName: firecrawl-anydoc\nVersion: {ANYDOC}\n'.encode()}
ANYDOC_WHEEL = wheel(ANYDOC_FILES)
KORDOC_MAIN = {'package.json': json.dumps({'name': 'kordoc', 'version': KORDOC}).encode(),
               'dist/cli.js': f'console.log({KORDOC!r});\n'.encode()}
KORDOC_DEP = {'package.json': b'{"name":"synthetic-dep","version":"1.0.0"}', 'index.js': b'module.exports=1;\n'}
KORDOC_NESTED = {'package.json': b'{"name":"synthetic-inner","version":"2.0.0"}', 'index.js': b'module.exports=2;\n'}
KORDOC_TARS = {('kordoc', KORDOC): tarball(KORDOC_MAIN), ('synthetic-dep', '1.0.0'): tarball(KORDOC_DEP),
               ('synthetic-inner', '2.0.0'): tarball(KORDOC_NESTED, top='synthetic-inner-2.0.0')}


def approval_list(**changes):
    value = copy.deepcopy(approvals._SHIPPED)
    anydoc = {'version': ANYDOC, 'source_url': f'https://pypi.org/pypi/firecrawl-anydoc/{ANYDOC}/json',
              'package_hash': sha(ANYDOC_WHEEL), 'tree_sha256': tree(ANYDOC_FILES)}
    files = {'node_modules/kordoc/' + n: d for n, d in KORDOC_MAIN.items()}
    files.update({'node_modules/synthetic-dep/' + n: d for n, d in KORDOC_DEP.items()})
    files.update({'node_modules/synthetic-dep/node_modules/synthetic-inner/' + n: d for n, d in KORDOC_NESTED.items()})
    kordoc = {'version': KORDOC, 'source_url': f'https://registry.npmjs.org/kordoc/{KORDOC}',
              'package_hash': integrity(KORDOC_TARS['kordoc', KORDOC]), 'tree_sha256': tree(files), 'packages': [
                  {'path': 'node_modules/kordoc', 'name': 'kordoc', 'version': KORDOC, 'integrity': integrity(KORDOC_TARS['kordoc', KORDOC])},
                  {'path': 'node_modules/synthetic-dep', 'name': 'synthetic-dep', 'version': '1.0.0',
                   'integrity': integrity(KORDOC_TARS['synthetic-dep', '1.0.0'])},
                  {'path': 'node_modules/synthetic-dep/node_modules/synthetic-inner', 'name': 'synthetic-inner', 'version': '2.0.0',
                   'integrity': integrity(KORDOC_TARS['synthetic-inner', '2.0.0'])}]}
    anydoc.update(changes.get('anydoc', {})); kordoc.update(changes.get('kordoc', {}))
    value['engines']['anydoc'].append(anydoc); value['engines']['kordoc'].append(kordoc)
    return value


class Registry:
    """Stands in for GitHub, PyPI and npm. Records every request so a test can see what was asked for."""
    def __init__(self, listing=None, wheel_data=ANYDOC_WHEEL, tars=None):
        self.listing, self.wheel, self.tars, self.calls = listing or approval_list(), wheel_data, tars or KORDOC_TARS, []

    def __call__(self, url, hosts, maximum):
        tools._url(url, hosts)
        self.calls.append(url)
        if url == updates.LIST_URL:
            return self.listing if isinstance(self.listing, bytes) else json.dumps(self.listing).encode()
        if url == f'https://pypi.org/pypi/firecrawl-anydoc/{ANYDOC}/json':
            name = f'firecrawl_anydoc-{ANYDOC}-cp310-abi3-macosx_11_0_arm64.whl'
            return json.dumps({'info': {'name': 'firecrawl-anydoc', 'version': ANYDOC, 'requires_dist': None},
                'urls': [{'filename': name, 'url': 'https://files.pythonhosted.org/packages/synthetic/' + name,
                          'digests': {'sha256': sha(ANYDOC_WHEEL)}}]}).encode()
        if url.startswith('https://files.pythonhosted.org/'): return self.wheel
        for (name, version), data in self.tars.items():
            if url == f'https://registry.npmjs.org/{name}/-/{name}-{version}.tgz': return data
        raise AssertionError('unexpected request ' + url)


class Case(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve() / 'engine-updates'
        python = Path(sys.executable)
        self.runtimes = dict(python=(python, updates._sha256(python)), node=(NODE, updates._sha256(NODE)),
                             java=(Path('/usr/bin/false'), '0' * 64))
        self.registry = Registry()

    def tearDown(self):
        self.temp.cleanup()

    def install(self, engine='anydoc', version=ANYDOC, registry=None):
        registry = registry or self.registry
        updates.fetch_list(self.root, fetch=registry)
        return updates.install(self.root, engine, version, fetch=registry, **self.runtimes)

    def refused(self, code, call, *args, **kwargs):
        with self.assertRaises(ValueError) as raised: call(*args, **kwargs)
        self.assertEqual(str(raised.exception), code)

    def row(self, engine='anydoc'):
        return next(row for row in updates.state(self.root)['engines'] if row['id'] == engine)


class InstallTests(Case):
    def test_nothing_installed_means_the_bundled_engines(self):
        self.assertEqual(updates.load(self.root), {'list': None, 'engines': {}, 'problems': {}})
        self.assertEqual(self.row(), {'id': 'anydoc', 'bundled_version': approvals.BUNDLED_VERSIONS['anydoc'],
            'version': approvals.BUNDLED_VERSIONS['anydoc'], 'updated': False, 'attempt': None, 'available_version': None, 'problem': None})

    def test_fetching_the_list_shows_the_newer_version_without_installing_it(self):
        updates.fetch_list(self.root, fetch=self.registry)
        self.assertEqual(self.registry.calls, [updates.LIST_URL])
        self.assertEqual((self.row()['available_version'], self.row()['updated']), (ANYDOC, False))

    def test_approved_python_engine_is_installed_selected_and_runs_as_the_active_engine(self):
        self.install()
        self.assertEqual((self.row()['version'], self.row()['updated'], self.row()['problem']), (ANYDOC, True, None))
        record = updates.load(self.root)['engines']['anydoc']
        receipt = portable.engine_receipt('anydoc', record['version'], Path(record['path']), self.root, record['artifacts'],
            record['source_url'], record['package_hash'], py=self.runtimes['python'], node=self.runtimes['node'], java=self.runtimes['java'])
        previous = tools.PORTABLE_RECEIPTS
        tools.PORTABLE_RECEIPTS = {'anydoc': receipt}
        try:
            self.assertEqual(tools.active('anydoc')['version'], ANYDOC)
            (Path(record['path']) / 'runtime/anydoc/__init__.py').write_text('changed = True\n')
            self.refused('PORTABLE_ENGINE_ARTIFACT_CHANGED', tools.active, 'anydoc')
        finally:
            tools.PORTABLE_RECEIPTS = previous
        self.assertTrue(all(tools._url(url, updates.LIST_HOSTS | updates.PYPI_HOSTS | updates.WHEEL_HOSTS) for url in self.registry.calls))

    def test_approved_kordoc_is_installed_from_its_pinned_packages(self):
        self.install('kordoc', KORDOC)
        record = updates.load(self.root)['engines']['kordoc']
        self.assertEqual(self.row('kordoc')['version'], KORDOC)
        self.assertTrue((Path(record['path']) / 'runtime/node_modules/synthetic-dep/node_modules/synthetic-inner/index.js').is_file())

    def test_going_back_to_the_bundled_engine_and_forward_again_downloads_nothing(self):
        self.install()
        calls = len(self.registry.calls)
        updates.select(self.root, 'anydoc', None)
        self.assertEqual((self.row()['version'], self.row()['updated']), (approvals.BUNDLED_VERSIONS['anydoc'], False))
        updates.select(self.root, 'anydoc', ANYDOC)
        self.assertEqual(self.row()['version'], ANYDOC)
        self.assertEqual(len(self.registry.calls), calls)
        self.refused('ENGINE_UPDATE_NOT_INSTALLED', updates.select, self.root, 'kordoc', KORDOC)


class RefusalTests(Case):
    def test_versions_the_list_does_not_offer_are_not_downloaded(self):
        updates.fetch_list(self.root, fetch=self.registry)
        calls = len(self.registry.calls)
        for version, code in (('99.9.9', 'NOT_APPROVED'), (approvals.BUNDLED_VERSIONS['anydoc'], 'NOT_DOWNLOADABLE')):
            self.refused('ENGINE_UPDATE_' + code, updates.install, self.root, 'anydoc', version, fetch=self.registry, **self.runtimes)
        self.refused('ENGINE_UPDATE_UNKNOWN_ENGINE', updates.install, self.root, 'other', '1.0.0', fetch=self.registry, **self.runtimes)
        self.assertEqual(len(self.registry.calls), calls)

    def test_older_than_bundled_or_needing_a_newer_app_is_refused(self):
        old = copy.deepcopy(approvals._SHIPPED)
        old['engines']['anydoc'].append({'version': '0.0.1', 'source_url': 'https://pypi.org/pypi/firecrawl-anydoc/0.0.1/json',
                                          'package_hash': 'a' * 64, 'tree_sha256': 'b' * 64})
        registry = Registry(old)
        updates.fetch_list(self.root, fetch=registry)
        self.refused('ENGINE_UPDATE_NOT_NEWER_THAN_BUNDLED', updates.install, self.root, 'anydoc', '0.0.1', fetch=registry, **self.runtimes)
        registry = Registry(approval_list(anydoc={'min_app': '999.0.0'}))
        self.refused('ENGINE_UPDATE_APP_TOO_OLD', self.install, registry=registry)
        self.assertIsNone(self.row()['available_version'])

    def test_a_package_other_than_the_approved_one_is_not_installed(self):
        other = wheel({**ANYDOC_FILES, 'anydoc/extra.py': b'import os\n'})
        self.refused('ENGINE_UPDATE_PACKAGE_HASH_MISMATCH', self.install, registry=Registry(wheel_data=other))
        self.assertFalse(self.row()['updated'])
        tars = dict(KORDOC_TARS); tars['synthetic-dep', '1.0.0'] = tarball({**KORDOC_DEP, 'evil.js': b'1'})
        self.refused('ENGINE_UPDATE_PACKAGE_HASH_MISMATCH', self.install, 'kordoc', KORDOC, registry=Registry(tars=tars))
        self.assertFalse(self.row('kordoc')['updated'])

    def test_installed_files_that_differ_from_the_approved_tree_are_not_selected(self):
        registry = Registry(approval_list(anydoc={'tree_sha256': 'c' * 64}))
        self.refused('ENGINE_UPDATE_FILES_NOT_AS_APPROVED', self.install, registry=registry)
        self.assertFalse(self.row()['updated'])

    def test_kordoc_dependency_missing_from_the_pinned_packages_is_refused(self):
        dep = {**KORDOC_DEP, 'package.json': b'{"name":"synthetic-dep","version":"1.0.0","dependencies":{"not-pinned":"^1.0.0"}}'}
        tars = dict(KORDOC_TARS); tars['synthetic-dep', '1.0.0'] = tarball(dep)
        listing = approval_list()
        row = listing['engines']['kordoc'][-1]
        row['packages'][1]['integrity'] = integrity(tars['synthetic-dep', '1.0.0'])
        self.refused('ENGINE_UPDATE_DEPENDENCY_NOT_PINNED', self.install, 'kordoc', KORDOC, registry=Registry(listing, tars=tars))
        self.assertFalse(self.row('kordoc')['updated'])

    def test_registry_answers_of_the_wrong_shape_or_no_connection_are_refused(self):
        class Odd(Registry):
            def __call__(self, url, hosts, maximum):
                data = super().__call__(url, hosts, maximum)
                if url.startswith('https://pypi.org/'): return self.answer
                return data
        for answer, code in ((b'[]', 'PACKAGE_METADATA_MISMATCH'), (b'{', 'PACKAGE_METADATA_INVALID'),
                             (json.dumps({'info': {'name': 'firecrawl-anydoc', 'version': ANYDOC, 'requires_dist': ['requests']}, 'urls': []}).encode(), 'UNEXPECTED_DEPENDENCY'),
                             (json.dumps({'info': {'name': 'firecrawl-anydoc', 'version': ANYDOC}, 'urls': [{'filename': 3}]}).encode(), 'APPROVED_PACKAGE_NOT_OFFERED'),
                             (json.dumps({'info': {'name': 'other', 'version': ANYDOC}, 'urls': []}).encode(), 'PACKAGE_METADATA_MISMATCH')):
            registry = Odd(); registry.answer = answer
            self.refused('ENGINE_UPDATE_' + code, self.install, registry=registry)
        def offline(url, hosts, maximum): raise OSError('no route')
        self.refused('ENGINE_UPDATE_DOWNLOAD_FAILED', updates.fetch_list, self.root, fetch=offline)
        self.refused('ENGINE_UPDATE_DOWNLOAD_FAILED', updates.install, self.root, 'anydoc', ANYDOC, fetch=offline, **self.runtimes)
        self.assertFalse(self.row()['updated'])

    def test_engine_that_does_not_start_or_reports_another_version_is_not_selected(self):
        main = {**KORDOC_MAIN, 'dist/cli.js': b'console.log("0.0.0");\n'}
        tars = dict(KORDOC_TARS); tars['kordoc', KORDOC] = tarball(main)
        files = {'node_modules/kordoc/' + n: d for n, d in main.items()}
        files.update({'node_modules/synthetic-dep/' + n: d for n, d in KORDOC_DEP.items()})
        files.update({'node_modules/synthetic-dep/node_modules/synthetic-inner/' + n: d for n, d in KORDOC_NESTED.items()})
        listing = approval_list(kordoc={'package_hash': integrity(tars['kordoc', KORDOC]), 'tree_sha256': tree(files)})
        listing['engines']['kordoc'][-1]['packages'][0]['integrity'] = integrity(tars['kordoc', KORDOC])
        self.refused('ENGINE_UPDATE_ENGINE_VERSION_MISMATCH', self.install, 'kordoc', KORDOC, registry=Registry(listing, tars=tars))
        broken = {**ANYDOC_FILES, 'anydoc/__init__.py': b'raise SystemExit(3)\n'}
        data = wheel(broken)
        listing = approval_list(anydoc={'package_hash': sha(data), 'tree_sha256': tree(broken)})
        class Other(Registry):
            def __call__(self, url, hosts, maximum):
                if url.startswith('https://pypi.org/'):
                    value = json.loads(super().__call__(url, hosts, maximum)); value['urls'][0]['digests']['sha256'] = sha(data)
                    return json.dumps(value).encode()
                return super().__call__(url, hosts, maximum)
        self.refused('ENGINE_UPDATE_ENGINE_START_FAILED', self.install, registry=Other(listing, wheel_data=data))
        self.assertFalse(self.row()['updated'] or self.row('kordoc')['updated'])

    def test_unsafe_npm_archives_are_refused(self):
        link = tarfile.TarInfo('package/link'); link.type = tarfile.SYMTYPE; link.linkname = '/etc/hosts'
        hard = tarfile.TarInfo('package/hard'); hard.type = tarfile.LNKTYPE; hard.linkname = 'package/package.json'
        for data in (tarball(KORDOC_MAIN, extra=[link]), tarball(KORDOC_MAIN, extra=[hard]),
                     tarball({**KORDOC_MAIN, '../../outside.js': b'1'}), tarball({'index.js': b'1'}), b'not an archive'):
            target = Path(self.temp.name) / ('unpack-' + sha(data)[:8])
            with self.assertRaises(updates.UpdateError): updates._unpack_npm(data, target)
            self.assertFalse(target.exists() and any(target.iterdir()))
        self.assertFalse((Path(self.temp.name).parent / 'outside.js').exists())

    def test_a_list_that_is_not_this_products_is_not_kept(self):
        updates.fetch_list(self.root, fetch=self.registry)
        kept = (self.root / 'approvals.json').read_bytes()
        foreign = approval_list(); foreign['engines']['anydoc'][0]['package_hash'] = 'd' * 64
        self.refused('ENGINE_UPDATE_LIST_NOT_FOR_THIS_APP', updates.fetch_list, self.root, fetch=Registry(foreign))
        self.refused('ENGINE_APPROVALS_NOT_JSON', updates.fetch_list, self.root, fetch=Registry(b'<html>'))
        self.assertEqual((self.root / 'approvals.json').read_bytes(), kept)


class DamageTests(Case):
    def damaged(self, change, code):
        self.install()
        change(Path(updates.load(self.root)['engines']['anydoc']['path']))
        loaded = updates.load(self.root)
        self.assertEqual((loaded['engines'], loaded['problems']), ({}, {'anydoc': code}))
        self.assertEqual((self.row()['version'], self.row()['updated'], self.row()['problem']),
                         (approvals.BUNDLED_VERSIONS['anydoc'], False, code))

    def test_changed_file_falls_back_to_bundled_and_says_so(self):
        self.damaged(lambda attempt: (attempt / 'runtime/anydoc/__init__.py').write_text('x = 1\n'), 'ENGINE_UPDATE_FILES_CHANGED')

    def test_added_file_falls_back(self):
        self.damaged(lambda attempt: (attempt / 'runtime/anydoc/added.py').write_text('x = 1\n'), 'ENGINE_UPDATE_FILES_CHANGED')

    def test_link_inside_the_engine_falls_back(self):
        self.damaged(lambda attempt: (attempt / 'runtime/link').symlink_to('/usr/bin'), 'ENGINE_UPDATE_RUNTIME_ENTRY_NOT_ALLOWED')

    def test_version_withdrawn_from_the_list_falls_back(self):
        def withdraw(attempt):
            (self.root / 'approvals.json').write_text(json.dumps(approvals._SHIPPED))
        self.damaged(withdraw, 'ENGINE_UPDATE_NOT_APPROVED')

    def test_unreadable_state_files_never_raise_and_can_be_repaired_with_the_buttons(self):
        self.install()
        good = (self.root / 'approvals.json').read_bytes()
        nested = b'[' * 100000
        broken_list = json.dumps({**approval_list(), 'bundled': {engine: [] for engine in approvals.ENGINES}}).encode()
        for name, data in (('approvals.json', nested), ('approvals.json', broken_list), ('approvals.json', b'\xff'),
                           ('selected.json', nested), ('selected.json', b'{'), ('selected.json', b'{"schema":1}')):
            kept = (self.root / name).read_bytes()
            (self.root / name).write_bytes(data)
            loaded = updates.load(self.root)
            self.assertEqual(loaded['engines'], {}, name)
            self.assertTrue(loaded['problems'], name)
            self.assertFalse(self.row()['updated'])
            (self.root / name).write_bytes(kept)
        attempt = Path(updates.load(self.root)['engines']['anydoc']['path'])
        (attempt / 'receipt.json').write_bytes(nested)
        self.assertEqual(updates.load(self.root)['problems'], {'anydoc': 'ENGINE_UPDATE_RECORD_INVALID'})
        (self.root / 'selected.json').write_bytes(b'{')
        updates.select(self.root, 'anydoc', None)
        self.assertEqual(updates.load(self.root)['problems'], {})
        (self.root / 'selected.json').write_bytes(b'{')
        self.install()
        self.assertEqual(self.row()['version'], ANYDOC)
        self.assertEqual((self.root / 'approvals.json').read_bytes(), good)

    def test_state_files_or_folders_that_are_links_are_not_followed(self):
        self.install()
        outside = Path(self.temp.name) / 'outside.json'
        for name in ('selected.json', 'approvals.json'):
            path = self.root / name
            outside.write_bytes(path.read_bytes()); path.rename(path.with_suffix('.kept')); path.symlink_to(outside)
            self.assertEqual(updates.load(self.root)['engines'], {}, name)
            path.unlink(); path.with_suffix('.kept').rename(path)
        self.assertEqual(self.row()['version'], ANYDOC)
        folder = self.root / 'anydoc' / ANYDOC
        folder.rename(Path(self.temp.name) / 'moved'); folder.symlink_to(Path(self.temp.name) / 'moved')
        self.assertEqual(updates.load(self.root)['problems'], {'anydoc': 'ENGINE_UPDATE_SYMLINK_NOT_ALLOWED'})
        self.refused('ENGINE_UPDATE_SYMLINK_NOT_ALLOWED', updates.install, self.root, 'anydoc', ANYDOC, fetch=self.registry, **self.runtimes)

    def test_selection_pointing_elsewhere_is_not_followed(self):
        self.install()
        selected = self.root / 'selected.json'
        value = json.loads(selected.read_text()); value['selected']['anydoc']['attempt'] = '../../outside'
        selected.write_text(json.dumps(value))
        self.assertEqual(updates.load(self.root)['engines'], {})
        self.assertEqual(set(updates.load(self.root)['problems']), set(approvals.ENGINES))


class ClosedPackagesTests(unittest.TestCase):
    """Which package.json files name packages whose dependencies must be pinned."""
    def runtime(self, files):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        runtime = Path(self.temp.name).resolve() / 'runtime'
        for name, data in files.items():
            (runtime / name).parent.mkdir(parents=True, exist_ok=True)
            (runtime / name).write_text(json.dumps(data))
        return runtime

    def test_package_json_in_a_folder_inside_a_package_is_not_a_package(self):
        updates._closed(self.runtime({'node_modules/kordoc/package.json': {'name': 'kordoc'},
            'node_modules/kordoc/benchmark/package.json': {'dependencies': {'not-pinned': '1.0.0'}},
            'node_modules/kordoc/examples/deep/package.json': {'dependencies': {'not-pinned': '1.0.0'}}}))

    def test_scoped_and_nested_packages_need_their_dependencies(self):
        for path in ('node_modules/@scope/part/package.json', 'node_modules/kordoc/node_modules/inner/package.json',
                     'node_modules/kordoc/node_modules/@scope/part/package.json'):
            with self.assertRaises(ValueError) as raised:
                updates._closed(self.runtime({'node_modules/kordoc/package.json': {'name': 'kordoc'},
                                              path: {'dependencies': {'not-pinned': '1.0.0'}}}))
            self.assertEqual(str(raised.exception), 'ENGINE_UPDATE_DEPENDENCY_NOT_PINNED')
        updates._closed(self.runtime({'node_modules/@scope/part/package.json': {'dependencies': {'kordoc': '1.0.0'}},
                                      'node_modules/kordoc/package.json': {'name': 'kordoc'}}))


if __name__ == '__main__':
    unittest.main()
