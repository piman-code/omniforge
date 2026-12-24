"""The approval list decides which engine versions may run."""
import copy
import json
from pathlib import Path
import unittest

from omniforge import engine_approvals as approvals, tools

ROOT = Path(__file__).resolve().parents[1]
HASH = 'sha512-' + 'A' * 86 + '=='
NEWER = {'kordoc': '99.0.1', 'opendataloader-pdf': '99.0.2', 'anydoc': '99.0.3'}


def shipped():
    return copy.deepcopy(approvals._SHIPPED)


class ShippedListTests(unittest.TestCase):
    def test_shipped_versions_are_approved_and_nothing_else_is(self):
        for engine, version in approvals.BUNDLED_VERSIONS.items():
            self.assertTrue(approvals.approved(engine, version))
            self.assertEqual(approvals.versions(engine), (version,))
            self.assertFalse(approvals.approved(engine, NEWER[engine]))
            self.assertIsNone(approvals.entry(engine, NEWER[engine]))
        self.assertFalse(approvals.approved('other-engine', '1.0.0'))
        self.assertFalse(approvals.approved('kordoc', None))

    def test_shipped_list_names_the_bundled_packages(self):
        payload = json.loads((ROOT / 'build-inputs/macos-arm64-v1/Contents/Resources/portable-payload.json').read_text())
        for row in payload['engines']:
            entry = approvals.entry(row['id'], row['version'])
            self.assertEqual((entry['source_url'], entry['package_hash']), (row['source_url'], row['package_hash']))

    def test_published_list_carries_every_shipped_entry(self):
        published = approvals.parse((ROOT / 'engine-approvals.json').read_bytes())
        self.assertEqual(published['bundled'], approvals.BUNDLED_VERSIONS)
        for engine, version in approvals.BUNDLED_VERSIONS.items():
            self.assertEqual(published['engines'][engine][version], approvals.entry(engine, version))


class ParseTests(unittest.TestCase):
    def rejected(self, value, code='ENTRY_INVALID'):
        with self.assertRaises(approvals.ApprovalError) as raised:
            approvals.parse(value if isinstance(value, (bytes, str)) else json.dumps(value))
        self.assertEqual(str(raised.exception), 'ENGINE_APPROVALS_' + code)

    def test_a_list_with_a_newer_version_is_read(self):
        value = shipped()
        value['engines']['anydoc'].append({'version': '0.2.5',
            'source_url': 'https://pypi.org/pypi/firecrawl-anydoc/0.2.5/json', 'package_hash': 'a' * 64})
        self.assertEqual(sorted(approvals.parse(json.dumps(value))['engines']['anydoc']), ['0.2.4', '0.2.5'])

    def test_package_from_another_place_is_rejected(self):
        for url in ('https://example.com/firecrawl-anydoc/0.2.4/json', 'http://pypi.org/pypi/firecrawl-anydoc/0.2.4/json',
                    'https://pypi.org/pypi/firecrawl-anydoc/0.2.5/json', 'https://pypi.org/pypi/other/0.2.4/json'):
            value = shipped(); value['engines']['anydoc'][0]['source_url'] = url
            self.rejected(value)

    def test_bad_hash_or_version_is_rejected(self):
        for engine, bad in (('anydoc', 'A' * 64), ('anydoc', 'a' * 63), ('anydoc', ''), ('anydoc', None),
                            ('kordoc', 'a' * 64), ('kordoc', 'sha512-AAAA'), ('kordoc', 'sha512-!!')):
            value = shipped(); value['engines'][engine][0]['package_hash'] = bad
            self.rejected(value)
        for bad in ('latest', '1.2', '1.2.3-beta', '01.2.3', '../1.2.3', '1.2.3\n', 7):
            value = shipped(); value['engines']['anydoc'][0]['version'] = bad
            self.rejected(value)

    def test_duplicate_extra_or_missing_parts_are_rejected(self):
        value = shipped(); value['engines']['anydoc'].append(dict(value['engines']['anydoc'][0]))
        self.rejected(value)
        value = shipped(); value['engines']['anydoc'][0]['command'] = ['sh']
        self.rejected(value)
        value = shipped(); del value['engines']['kordoc']
        self.rejected(value, 'INVALID')
        value = shipped(); value['engines']['extra'] = []
        self.rejected(value, 'INVALID')
        value = shipped(); value['engines']['anydoc'] = []
        self.rejected(value, 'INVALID')
        value = shipped(); value['schema'] = 'omniforge.engine-approvals.v2'
        self.rejected(value, 'INVALID')
        value = shipped(); value['bundled']['anydoc'] = '0.2.5'
        self.rejected(value, 'BUNDLED_VERSION_NOT_LISTED')
        value = shipped(); value['bundled'] = {engine: [] for engine in approvals.ENGINES}
        self.rejected(value, 'INVALID')
        self.rejected(b'[' * 100000, 'NOT_JSON')
        self.rejected(b'not json', 'NOT_JSON')
        self.rejected(b'\xff\xfe', 'NOT_JSON')
        self.rejected('[]', 'INVALID')
        self.rejected(b' ' * (approvals.MAX_LIST_BYTES + 1), 'TOO_LARGE')


class PackageListTests(unittest.TestCase):
    def kordoc(self, packages):
        value = shipped()
        row = {'version': '99.0.1', 'source_url': 'https://registry.npmjs.org/kordoc/99.0.1', 'package_hash': HASH,
               'tree_sha256': 'a' * 64, 'packages': packages}
        value['engines']['kordoc'].append(row)
        return json.dumps(value)

    def test_package_paths_stay_inside_node_modules(self):
        main = {'path': 'node_modules/kordoc', 'name': 'kordoc', 'version': '99.0.1', 'integrity': HASH}
        ok = {'path': 'node_modules/@scope/dep', 'name': '@scope/dep', 'version': '1.0.0', 'integrity': HASH}
        inner = {'path': 'node_modules/@scope/dep/node_modules/inner', 'name': 'inner', 'version': '1.0.0', 'integrity': HASH}
        self.assertEqual(len(approvals.parse(self.kordoc([main, ok, inner]))['engines']['kordoc']['99.0.1']['packages']), 3)
        for bad in ({**ok, 'path': '../outside', 'name': 'outside'}, {**ok, 'path': 'node_modules/..', 'name': '..'},
                    {**ok, 'path': 'node_modules/.bin', 'name': '.bin'}, {**ok, 'path': '/node_modules/dep', 'name': 'dep'},
                    {**ok, 'path': 'node_modules/dep/../../x', 'name': 'x'}, {**ok, 'path': 'node_modules/other'},
                    {**ok, 'path': 'node_modules/Dep', 'name': 'Dep'}, {**ok, 'integrity': 'sha512-AAAA'},
                    {**ok, 'version': 'latest'}, {**ok, 'scripts': {}}, dict(main), inner):
            with self.assertRaises(approvals.ApprovalError, msg=bad): approvals.parse(self.kordoc([main, bad]))
        for packages in ([ok], [], None, [{**main, 'version': '99.0.2'}]):
            with self.assertRaises(approvals.ApprovalError): approvals.parse(self.kordoc(packages))
        value = shipped(); value['engines']['anydoc'][0]['packages'] = [main]
        with self.assertRaises(approvals.ApprovalError): approvals.parse(json.dumps(value))


class ReceiptTests(unittest.TestCase):
    def test_receipt_of_an_unlisted_version_is_refused(self):
        for engine in tools.TARGETS:
            with self.assertRaisesRegex(ValueError, 'RECEIPT_VERSION_NOT_SUPPORTED'):
                tools.validate_receipt({'id': engine, 'version': NEWER[engine], 'verification': 'startup_verified'})


if __name__ == '__main__':
    unittest.main()
