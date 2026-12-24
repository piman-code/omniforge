"""변환만 하기: several picked folders and files below the input folder limit the document list (synthetic)."""
import os
import tempfile
import unicodedata
import unittest
from pathlib import Path
from omniforge import convert as core, library


class PickedItems(unittest.TestCase):
    def setUp(self):
        base = core.PROJECT / '.local-runs'; base.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix='library-picked-', dir=base)
        self.root = Path(self.temp.name).resolve()
        self.source = self.root / 'source'
        for rel in ('1학기/보고.txt', '1학기/회의/회의록.txt', '2학기/계획.txt', '3학기/안 고른 문서.txt', '계획.txt', '메모.txt'):
            path = self.source / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('합성 문서\n', encoding='utf-8')
        self.manager = library.Libraries(self.root / 'state')

    def tearDown(self):
        self.temp.cleanup()

    def listed(self, items):
        registered = self.manager.register(str(self.source), str(self.root / 'output'), True, items)
        page = self.manager.scan(registered['id'])
        return registered, sorted(d['name'] for d in page['documents'])

    def test_whole_folder_without_items(self):
        registered, docs = self.listed(None)
        self.assertEqual(len(docs), 6)
        self.assertIsNone(registered['items'])

    def test_only_picked_folders_and_files_are_listed(self):
        registered, docs = self.listed(['1학기', '계획.txt'])
        self.assertEqual(docs, ['1학기/보고.txt', '1학기/회의/회의록.txt', '계획.txt'])
        self.assertEqual(registered['items'], ['1학기', '계획.txt'])

    def test_a_deep_file_keeps_its_path_and_decomposed_names_match(self):
        _, docs = self.listed([unicodedata.normalize('NFD', '1학기/회의/회의록.txt'), '2학기'])
        self.assertEqual(docs, ['1학기/회의/회의록.txt', '2학기/계획.txt'])

    def test_another_pick_is_another_list_and_the_same_pick_is_reused(self):
        first, _ = self.listed(['1학기'])
        again, _ = self.listed(['1학기/회의', '1학기'])   # covered item dropped: the same pick
        other, _ = self.listed(['2학기'])
        whole, _ = self.listed(None)
        self.assertEqual(first['id'], again['id'])
        self.assertEqual(len({first['id'], other['id'], whole['id']}), 3)

    def test_bad_items_are_refused(self):
        for bad in ([], 'a', ['../밖'], ['/abs'], ['a//b'], [''], [3], ['.숨김'], ['a\\b'], ['a'] * (library.MAX_PICKED_ITEMS + 1)):
            with self.assertRaises(ValueError, msg=repr(bad)[:40]) as caught:
                self.manager.register(str(self.source), str(self.root / 'output'), True, bad)
            self.assertEqual(str(caught.exception), 'PICKED_ITEMS_INVALID')

    def test_a_missing_or_linked_item_refuses_the_scan(self):
        outside = self.root / '밖'; outside.mkdir()
        (outside / '밖 문서.txt').write_text('x', encoding='utf-8')
        os.symlink(outside, self.source / '바로가기')
        for items in (['1학기', '없는 폴더'], ['바로가기'], ['바로가기/밖 문서.txt']):
            with self.assertRaises(ValueError, msg=str(items)) as caught:
                self.manager.register(str(self.source), str(self.root / 'output'), True, items)
            self.assertEqual(str(caught.exception), 'PICKED_ITEM_MISSING')
        self.assertEqual(list((self.root / 'state').rglob('registration.json')), [], 'nothing was recorded')

    def test_an_item_removed_after_registration_refuses_the_next_scan(self):
        registered, _ = self.listed(['2학기', '계획.txt'])
        (self.source / '계획.txt').rename(self.source / '옮긴 계획.txt')
        with self.assertRaises(ValueError) as caught:
            self.manager.scan(registered['id'])
        self.assertEqual(str(caught.exception), 'PICKED_ITEM_MISSING')

    def test_the_result_folder_cannot_be_picked(self):
        source = self.root / 'inside'; (source / 'a').mkdir(parents=True)
        (source / 'a/문서.txt').write_text('x', encoding='utf-8')
        output = source / '변환 결과'; output.mkdir()
        (output / 'old.md').write_text('# 옛 결과\n', encoding='utf-8')
        whole = self.manager.register(str(source), str(output), True)
        self.assertEqual([d['name'] for d in self.manager.scan(whole['id'])['documents']], ['a/문서.txt'])
        for items in (['a', '변환 결과'], ['변환 결과/old.md']):
            with self.assertRaises(ValueError, msg=str(items)) as caught:
                self.manager.register(str(source), str(output), True, items)
            self.assertEqual(str(caught.exception), 'PICKED_ITEM_IS_RESULT')
        picked = self.manager.register(str(source), str(output), True, ['a'])
        self.assertEqual([d['name'] for d in self.manager.scan(picked['id'])['documents']], ['a/문서.txt'])


if __name__ == '__main__':
    unittest.main()
