"""The approval tool writes the list entry the app will accept, and nothing else.

No network is used: the registry is the synthetic one of test_engine_updates.
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

from omniforge import engine_approvals as approvals, engine_updates as updates
import test_engine_updates as synthetic

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
spec = importlib.util.spec_from_file_location('approve_engine', ROOT / 'scripts/approve_engine.py')
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
import product_contract

ANYDOC, KORDOC = synthetic.ANYDOC, synthetic.KORDOC


def expected(engine, version):
    return next(row for row in synthetic.approval_list()['engines'][engine] if row['version'] == version)


def lock(**extra):
    rows = {'': {'name': 'project', 'dependencies': {'kordoc': KORDOC}}}
    for row in expected('kordoc', KORDOC)['packages']:
        name = row['name']
        rows[row['path']] = {'version': row['version'], 'integrity': row['integrity'],
                             'resolved': f"https://registry.npmjs.org/{name}/-/{name}-{row['version']}.tgz"}
    rows.update(extra)
    return {'name': 'project', 'lockfileVersion': 3, 'requires': True, 'packages': rows}


class Case(synthetic.Case):
    def setUp(self):
        super().setUp()
        self.work = Path(self.temp.name).resolve() / 'work'
        self.work.mkdir()
        self.fetch = tool.Cached(self.registry)

    def refused(self, code, call, *args, **kwargs):
        with self.assertRaises(ValueError) as raised: call(*args, **kwargs)
        self.assertEqual(str(raised.exception), code)


class DraftTests(Case):
    def test_python_engine_entry_is_the_one_the_app_installs(self):
        entry = tool.draft('anydoc', ANYDOC, self.work, self.fetch)
        self.assertEqual(entry, expected('anydoc', ANYDOC))
        root, row = tool.confirm('anydoc', entry, self.work, self.fetch, self.runtimes)
        self.assertEqual(updates.load(root)['engines']['anydoc']['version'], ANYDOC)
        self.assertEqual(updates._selection(root)['anydoc'], row)
        # The installation reused what the draft downloaded: every URL was asked for once.
        self.assertEqual(sorted(self.registry.calls), sorted(set(self.registry.calls)))
        self.assertEqual(sorted(self.fetch.seen), sorted(self.registry.calls))

    def test_kordoc_entry_comes_from_the_lock_file_without_dev_optional_or_peer_packages(self):
        skipped = {'node_modules/only-dev': {'version': '1.0.0', 'dev': True},
                   'node_modules/only-optional': {'version': '1.0.0', 'optional': True},
                   'node_modules/only-peer': {'version': '1.0.0', 'peer': True},
                   'node_modules/dev-or-optional': {'version': '1.0.0', 'devOptional': True}}
        entry = tool.draft('kordoc', KORDOC, self.work, self.fetch, lock(**skipped))
        self.assertEqual(entry, expected('kordoc', KORDOC))
        root, _ = tool.confirm('kordoc', entry, self.work, self.fetch, self.runtimes)
        self.assertEqual(updates.load(root)['engines']['kordoc']['version'], KORDOC)

    def test_entry_reads_as_part_of_an_approval_list(self):
        entry = tool.draft('anydoc', ANYDOC, self.work, self.fetch)
        parsed = approvals.parse(tool.listing('anydoc', entry))
        self.assertEqual(parsed['engines']['anydoc'][ANYDOC], entry)
        self.assertEqual(parsed['bundled'], approvals.BUNDLED_VERSIONS)

    def test_nothing_is_written_outside_the_work_folder(self):
        published = ROOT / 'engine-approvals.json'
        before = hashlib.sha256(published.read_bytes()).hexdigest()
        entry = tool.draft('anydoc', ANYDOC, self.work, self.fetch)
        tool.confirm('anydoc', entry, self.work, self.fetch, self.runtimes)
        self.assertEqual(hashlib.sha256(published.read_bytes()).hexdigest(), before)
        self.assertEqual(sorted(p.name for p in Path(self.temp.name).resolve().iterdir()), ['work'])
        self.assertEqual(sorted(p.name for p in self.work.iterdir()), ['unpacked', 'updates'])


class RefusalTests(Case):
    def test_version_that_is_not_newer_than_the_bundled_one(self):
        for version in (approvals.BUNDLED_VERSIONS['anydoc'], '0.0.1'):
            self.refused('ENGINE_APPROVAL_NOT_NEWER_THAN_BUNDLED', tool.draft, 'anydoc', version, self.work, self.fetch)
        self.refused('ENGINE_APPROVAL_VERSION_INVALID', tool.draft, 'anydoc', '1.0', self.work, self.fetch)
        self.refused('ENGINE_APPROVAL_UNKNOWN_ENGINE', tool.draft, 'other', '1.0.0', self.work, self.fetch)
        self.assertEqual(self.registry.calls, [])

    def metadata(self, urls):
        def fetch(url, hosts, maximum):
            if url.startswith('https://pypi.org/'):
                return json.dumps({'info': {'name': 'firecrawl-anydoc', 'version': ANYDOC, 'requires_dist': None}, 'urls': urls}).encode()
            return self.registry(url, hosts, maximum)
        return fetch

    def test_registry_must_offer_exactly_one_wheel_for_this_mac(self):
        name = f'firecrawl_anydoc-{ANYDOC}-cp310-abi3-macosx_11_0_arm64.whl'
        row = {'filename': name, 'url': 'https://files.pythonhosted.org/packages/synthetic/' + name,
               'digests': {'sha256': synthetic.sha(synthetic.ANYDOC_WHEEL)}}
        other = dict(row, filename=f'firecrawl_anydoc-{ANYDOC}-cp310-abi3-win_amd64.whl')
        for urls in ([], [other], [row, dict(row)], [dict(row, yanked=True)], [dict(row, digests={})]):
            with tempfile.TemporaryDirectory(dir=self.work) as folder:
                self.refused('ENGINE_APPROVAL_ONE_WHEEL_FOR_THIS_MAC_REQUIRED', tool.draft, 'anydoc', ANYDOC, Path(folder), self.metadata(urls))

    def test_wheel_that_is_not_the_one_the_registry_describes(self):
        registry = synthetic.Registry(wheel_data=synthetic.wheel({'anydoc/__init__.py': b'other = 1\n'}))
        self.refused('ENGINE_UPDATE_PACKAGE_HASH_MISMATCH', tool.draft, 'anydoc', ANYDOC, self.work, tool.Cached(registry))

    def test_lock_file_rows_that_are_not_plain_registry_packages(self):
        good = lock()['packages']['node_modules/synthetic-dep']
        for change in ({'resolved': 'https://example.com/synthetic-dep-1.0.0.tgz'},
                       {'resolved': 'https://registry.npmjs.org/other/-/other-1.0.0.tgz'},
                       {'link': True}, {'name': 'alias-target'}, {'integrity': None}, {'version': None}):
            with tempfile.TemporaryDirectory(dir=self.work) as folder:
                self.refused('ENGINE_APPROVAL_LOCK_PACKAGE_NOT_FROM_REGISTRY', tool.draft, 'kordoc', KORDOC, Path(folder),
                             self.fetch, lock(**{'node_modules/synthetic-dep': {**good, **change}}))
        self.refused('ENGINE_APPROVAL_LOCK_PACKAGE_NOT_FROM_REGISTRY', tool.lock_packages,
                     lock(**{'vendor/thing': dict(good)}), KORDOC)

    def test_lock_file_row_the_app_would_not_accept_is_refused_before_any_download(self):
        for path, name in (('node_modules/../../outside', '../../outside'), ('node_modules/Upper', 'Upper')):
            row = {'version': '1.0.0', 'integrity': synthetic.integrity(b'x'), 'resolved': f"https://registry.npmjs.org/{name}/-/{name.rsplit('/', 1)[-1]}-1.0.0.tgz"}
            with tempfile.TemporaryDirectory(dir=self.work) as folder:
                self.refused('ENGINE_APPROVALS_ENTRY_INVALID', tool.draft, 'kordoc', KORDOC, Path(folder), self.fetch, lock(**{path: row}))
                self.assertEqual(sorted(p.name for p in Path(folder).iterdir()), ['unpacked'])
                self.assertEqual(list((Path(folder) / 'unpacked').iterdir()), [])
        beta = dict(lock()['packages']['node_modules/synthetic-dep'], version='1.0.0-beta.1',
                    resolved='https://registry.npmjs.org/synthetic-dep/-/synthetic-dep-1.0.0-beta.1.tgz')
        self.refused('ENGINE_APPROVALS_ENTRY_INVALID', tool.draft, 'kordoc', KORDOC, self.work, self.fetch,
                     lock(**{'node_modules/synthetic-dep': beta}))
        self.assertEqual(self.registry.calls, [])

    def test_lock_file_for_another_version_or_of_another_shape(self):
        self.refused('ENGINE_APPROVAL_LOCK_NOT_FOR_THIS_VERSION', tool.lock_packages, lock(), '99.0.2')
        for value in (None, {}, {'lockfileVersion': 2, 'packages': {}}, {'lockfileVersion': 3, 'packages': []},
                      {'lockfileVersion': 3, 'packages': {'node_modules/kordoc': 'x'}}):
            self.refused('ENGINE_APPROVAL_LOCK_INVALID', tool.lock_packages, value, KORDOC)

    def test_dependency_the_lock_file_left_out_stops_the_draft(self):
        value = lock()
        del value['packages']['node_modules/synthetic-dep/node_modules/synthetic-inner']
        main = dict(synthetic.KORDOC_MAIN, **{'package.json': json.dumps({'name': 'kordoc', 'version': KORDOC,
                                                                         'dependencies': {'synthetic-inner': '2.0.0'}}).encode()})
        tars = {**synthetic.KORDOC_TARS, ('kordoc', KORDOC): synthetic.tarball(main)}
        value['packages']['node_modules/kordoc']['integrity'] = synthetic.integrity(tars['kordoc', KORDOC])
        self.refused('ENGINE_UPDATE_DEPENDENCY_NOT_PINNED', tool.draft, 'kordoc', KORDOC, self.work,
                     tool.Cached(synthetic.Registry(tars=tars)), value)


class PublishedListTests(unittest.TestCase):
    def test_every_newer_version_in_the_repository_list_can_be_installed_by_this_app(self):
        published = approvals.parse((ROOT / 'engine-approvals.json').read_bytes())
        for engine in approvals.ENGINES:
            for version, entry in published['engines'][engine].items():
                if version == approvals.BUNDLED_VERSIONS[engine]: continue
                self.assertIsNone(updates.usable(engine, entry), (engine, version))


class OutputTests(unittest.TestCase):
    def test_output_is_a_new_run_folder_of_the_project(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            self.assertEqual(tool.run_folder(base / '.local-runs/engine-approval/run-001', base), base / '.local-runs/engine-approval/run-001')
            (base / '.local-runs/engine-approval/run-002').mkdir(parents=True)
            for path, code in ((base / '.local-runs/engine-approval/run-002', 'OUTPUT_ALREADY_EXISTS_OR_LINKED'),
                               (base / '.local-runs/engine-approval/run-1', 'OUTPUT_EXPECTED_LOCAL_RUN'),
                               (base / 'engine-approval/run-001', 'OUTPUT_EXPECTED_LOCAL_RUN'),
                               (base / '.local-runs/../run-001', 'OUTPUT_EXPECTED_LOCAL_RUN'),
                               (base.parent / 'run-001', 'OUTPUT_OUTSIDE_PROJECT')):
                with self.assertRaises(ValueError) as raised: tool.run_folder(path, base)
                self.assertEqual(str(raised.exception), 'ENGINE_APPROVAL_' + code)

    def test_quality_report_of_an_approval_run_is_not_product_gate_evidence(self):
        source, fixtures = product_contract.SOURCE, ROOT / 'tests/fixtures/quality-v1'
        sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
        report = {'schema': 'omniforge.quality-regression.v1', 'passed': True, 'source': str(source),
                  'source_sha256': {p.relative_to(source).as_posix(): sha(p) for p in source.rglob('*') if p.is_file()
                                    and p.relative_to(source).parts[0] != '.local-runs' and '__pycache__' not in p.parts and p.suffix != '.pyc'},
                  'fixture_sha256': json.loads((fixtures / 'baseline.json').read_text())['fixtures'], 'baseline_sha256': sha(fixtures / 'baseline.json'),
                  'runtime_manifest_sha256': sha(ROOT / 'build-inputs/macos-arm64-v1/Contents/Resources/portable-payload.json'),
                  'worker_exit_code': 0, 'source_unchanged': True, 'corrupt_rejected': {'passed': True},
                  'checks': [{'format': kind, 'passed': True} for kind in ('.docx', '.hwpx', '.pdf', '.xlsx')]}
        product_contract.validate_quality_evidence(report)   # the same report under the gate's own schema is accepted
        with self.assertRaises(ValueError):
            product_contract.validate_quality_evidence(dict(report, schema='omniforge.engine-approval-quality.v1'))
        text = (ROOT / 'scripts/verify_quality.py').read_text()
        self.assertIn("name='ENGINE-QUALITY-RESULT.json'", text)
        self.assertIn("schema='omniforge.engine-approval-quality.v1'", text)


if __name__ == '__main__':
    unittest.main()
