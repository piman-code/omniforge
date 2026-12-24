"""Vault sync: several picked folders and files below the source folder (scope) limit what is read (synthetic)."""
import os
import tempfile
import unicodedata
import unittest
from pathlib import Path
from omniforge import vault_sync as vs


class SourceScope(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.source = Path(self.temp.name).resolve() / '원본'
        for rel in ('1학기/보고.pdf', '1학기/회의/회의록.hwp', '2학기/계획.hwp', '3학기/안 고른 문서.hwp', '계획.hwp', '메모.txt'):
            path = self.source / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'x')

    def tearDown(self):
        self.temp.cleanup()

    def rels(self, scope):
        docs, excluded, dirs = vs.scan_source(self.source, vs.DEFAULT_EXTENSIONS, scope=vs.validate_scope(scope))
        return [r['rel'] for r in docs], dirs

    def test_no_scope_reads_the_whole_folder(self):
        docs, _ = self.rels(None)
        self.assertEqual(len(docs), 6)

    def test_picked_folders_and_files_only(self):
        docs, dirs = self.rels(['1학기', '계획.hwp'])
        self.assertEqual(docs, ['1학기/보고.pdf', '1학기/회의/회의록.hwp', '계획.hwp'])
        self.assertEqual(dirs, {'1학기', '1학기/회의'})

    def test_picked_file_deep_below_keeps_its_origin_path(self):
        docs, dirs = self.rels(['1학기/회의/회의록.hwp', '2학기'])
        self.assertEqual(docs, ['1학기/회의/회의록.hwp', '2학기/계획.hwp'])
        self.assertEqual(dirs, {'1학기', '1학기/회의', '2학기'})

    def test_item_below_a_picked_folder_is_covered_once(self):
        self.assertEqual(vs.validate_scope(['1학기/회의', '1학기', '계획.hwp', '계획.hwp']), ['1학기', '계획.hwp'])
        # A sibling whose name only starts the same is not "below".
        self.assertEqual(vs.validate_scope(['1학기', '1학기 추가']), ['1학기', '1학기 추가'])

    def test_decomposed_spelling_from_the_panel_matches(self):
        docs, _ = self.rels([unicodedata.normalize('NFD', '1학기/보고.pdf')])
        self.assertEqual(docs, ['1학기/보고.pdf'])

    def test_bad_scope_is_refused(self):
        for bad in ([], 'a', ['../밖'], ['/abs'], ['a//b'], [''], [3], ['a'] * (vs.MAX_SCOPE_ITEMS + 1)):
            with self.assertRaises(vs.SyncError, msg=repr(bad)[:40]) as caught:
                vs.validate_scope(bad)
            self.assertEqual(caught.exception.args[0], 'VAULT_SYNC_SCOPE_INVALID')

    def test_files_beside_a_picked_file_do_not_count_against_the_limit(self):
        from unittest.mock import patch
        with patch.object(vs, 'MAX_SOURCE_ENTRIES', 1):
            docs, _ = self.rels(['계획.hwp'])
        self.assertEqual(docs, ['계획.hwp'])

    def test_missing_item_refuses_the_scan(self):
        with self.assertRaises(vs.SyncError) as caught:
            self.rels(['1학기', '없는 폴더'])
        self.assertEqual(str(caught.exception.args[0]), 'VAULT_SYNC_SCOPE_MISSING')

    def test_linked_item_refuses_the_scan(self):
        outside = self.source.parent / '밖'
        outside.mkdir()
        (outside / '밖 문서.hwp').write_bytes(b'x')
        os.symlink(outside, self.source / '바로가기')
        for scope in (['바로가기'], ['바로가기/밖 문서.hwp']):
            with self.assertRaises(vs.SyncError):
                self.rels(scope)

    def test_hidden_and_office_temp_rules_still_apply(self):
        (self.source / '1학기/.숨김.hwp').write_bytes(b'x')
        (self.source / '1학기/~$보고.hwp').write_bytes(b'x')
        docs, _ = self.rels(['1학기'])
        self.assertEqual(docs, ['1학기/보고.pdf', '1학기/회의/회의록.hwp'])


if __name__ == '__main__':
    unittest.main()
