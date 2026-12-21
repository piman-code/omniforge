"""빌드 122: [연습 폴더로 해 보기] makes its own folders, replaces nothing, and is read like any pair."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from omniforge import vault_sync as vs


class Practice(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        app = type('App', (), {})()
        app.root = self.base / 'state'
        app.root.mkdir()
        (self.base / 'Documents').mkdir()
        app.practice_root = self.base / 'Documents' / vs.PRACTICE_FOLDER
        self.app, self.service = app, vs.VaultSync(app)

    def refused(self, body, code):
        with self.assertRaises(vs.SyncError) as caught:
            self.service.operation('practice', body)
        self.assertEqual(str(caught.exception), code)

    def test_the_default_place_is_fixed_under_documents(self):
        self.assertEqual(vs.practice_root(type('App', (), {})()), Path.home() / 'Documents' / 'OmniForge 연습')

    def test_it_makes_two_folders_and_two_notes_and_opens_like_any_pair(self):
        made = self.service.operation('practice', {})
        root = self.app.practice_root
        self.assertEqual(made, {'source_root': str(root / '원본'), 'target_root': str(root / '볼트'), 'created': 2})
        self.assertEqual(sorted(p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()),
                         ['원본/연습 문서 1 - 수업 계획.md', '원본/회의/연습 문서 2 - 회의 메모.md'])
        self.assertEqual(list((root / '볼트').iterdir()), [], 'the vault side starts empty; nothing is converted yet')
        opened = self.service.operation('open', {'source_root': made['source_root'], 'target_root': made['target_root']})
        self.assertEqual(opened['document_count'], 2)

    def test_a_second_time_replaces_nothing(self):
        self.service.operation('practice', {})
        mine = self.app.practice_root / '원본' / '연습 문서 1 - 수업 계획.md'
        mine.write_text('내가 고친 내용', encoding='utf-8')
        (self.app.practice_root / '볼트' / '내 노트.md').write_text('남아야 함', encoding='utf-8')
        again = self.service.operation('practice', {})
        self.assertEqual(again['created'], 0)
        self.assertEqual(mine.read_text(encoding='utf-8'), '내가 고친 내용')
        self.assertEqual((self.app.practice_root / '볼트' / '내 노트.md').read_text(encoding='utf-8'), '남아야 함')
        mine.unlink()
        self.assertEqual(self.service.operation('practice', {})['created'], 1, 'only the missing note is made again')

    def test_the_screen_cannot_name_a_place(self):
        for body in ({'path': '/tmp'}, {'source_root': '/'}, {'root': str(self.base)}):
            self.refused(body, 'UNEXPECTED_FIELDS')
        self.assertFalse(self.app.practice_root.exists())

    def test_a_link_or_a_file_in_the_way_is_refused(self):
        elsewhere = self.base / 'elsewhere'
        elsewhere.mkdir()
        self.app.practice_root.symlink_to(elsewhere, target_is_directory=True)
        self.refused({}, 'VAULT_SYNC_PRACTICE_INVALID')
        self.assertEqual(list(elsewhere.iterdir()), [], 'nothing was written through the link')
        self.app.practice_root.unlink()
        self.app.practice_root.mkdir()
        (self.app.practice_root / '원본').symlink_to(elsewhere, target_is_directory=True)
        self.refused({}, 'VAULT_SYNC_PRACTICE_INVALID')
        self.assertEqual(list(elsewhere.iterdir()), [])
        (self.app.practice_root / '원본').unlink()
        (self.app.practice_root / '원본').write_text('파일', encoding='utf-8')
        self.refused({}, 'VAULT_SYNC_PRACTICE_INVALID')
        # a note that is a link: left alone, not written through
        (self.app.practice_root / '원본').unlink()
        self.service.operation('practice', {})
        note = self.app.practice_root / '원본' / '연습 문서 1 - 수업 계획.md'
        note.unlink()
        outside = self.base / 'outside.md'
        outside.write_text('바깥', encoding='utf-8')
        note.symlink_to(outside)
        self.service.operation('practice', {})
        self.assertEqual(outside.read_text(encoding='utf-8'), '바깥')

    def test_no_documents_folder_is_not_made_up(self):
        self.app.practice_root = self.base / '없는 폴더' / vs.PRACTICE_FOLDER
        self.refused({}, 'VAULT_SYNC_PRACTICE_INVALID')
        self.assertFalse((self.base / '없는 폴더').exists())

    @unittest.skipIf(os.geteuid() == 0, 'root ignores folder permissions')
    def test_a_closed_documents_folder_says_access(self):
        documents = self.base / 'Documents'
        documents.chmod(0o500)
        self.addCleanup(documents.chmod, 0o700)
        self.refused({}, 'VAULT_SYNC_PRACTICE_ACCESS_DENIED')


if __name__ == '__main__':
    unittest.main()
