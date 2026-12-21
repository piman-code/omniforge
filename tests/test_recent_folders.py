"""Recent folders per tab: kept by the local server, newest first, five at most, same path checks as favorites."""
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
import test_note_operations as fixture
from omniforge.workspace_tools import workspace_tools_operation


class RecentFolderTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='omniforge-recent-folders-')).resolve()
        self.app = fixture.App(self.root)
        self.folders = []
        for name in ('가', '나', '다', '라', '마', '바'):
            folder = self.root / name
            folder.mkdir()
            self.folders.append(str(folder))

    def tearDown(self):
        self.app.markdown_batch.close()

    def call(self, action, **body):
        return workspace_tools_operation(self.app, action, body)['paths']

    def test_record_moves_to_top_without_duplicates_and_keeps_five(self):
        f = self.folders
        self.assertEqual(self.call('folders/recent', tab='md'), [])
        self.call('folders/recent-add', tab='md', path=f[0])
        self.call('folders/recent-add', tab='md', path=f[1])
        self.assertEqual(self.call('folders/recent-add', tab='md', path=f[0]), [f[0], f[1]], 'same folder goes to the top once')
        for path in f[2:]:
            self.call('folders/recent-add', tab='md', path=path)
        self.assertEqual(self.call('folders/recent', tab='md'), [f[5], f[4], f[3], f[2], f[0]], 'oldest drops past five')
        # A trailing slash names the same folder.
        self.assertEqual(self.call('folders/recent-add', tab='md', path=f[3] + '/')[:2], [f[3], f[5]])
        self.assertEqual(len(self.call('folders/recent', tab='md')), 5)

    def test_tabs_are_separate_and_survive_a_new_app(self):
        f = self.folders
        self.call('folders/recent-add', tab='convert', path=f[0])
        self.call('folders/recent-add', tab='mask', path=f[1])
        self.call('folders/recent-add', tab='links', path=f[2])
        self.call('folders/recent-add', tab='ai', path=f[3])
        other = SimpleNamespace(root=self.app.root, lock=self.app.lock, _native_md_path=self.app._native_md_path)
        read = lambda tab: workspace_tools_operation(other, 'folders/recent', {'tab': tab})['paths']
        self.assertEqual([read(t) for t in ('convert', 'md', 'mask', 'ai', 'links')], [[f[0]], [], [f[1]], [f[3]], [f[2]]])
        stored = self.app.root / 'workspace-tools' / 'recent-folders'
        self.assertEqual(sorted(p.name for p in stored.iterdir()), ['recent-ai.json', 'recent-convert.json', 'recent-links.json', 'recent-mask.json'])
        for bad in ('', 'other', None, '../md'):
            with self.subTest(tab=bad), self.assertRaisesRegex(ValueError, 'RECENT_TAB_INVALID'):
                self.call('folders/recent', tab=bad)

    def test_missing_folder_and_path_checks(self):
        f = self.folders
        self.call('folders/recent-add', tab='md', path=f[0])
        with self.assertRaisesRegex(ValueError, 'WORKSPACE_FOLDER_NOT_FOUND'):
            self.call('folders/recent-add', tab='md', path=str(self.root / '없는 폴더'))
        link = self.root / 'alias'
        link.symlink_to(f[1], target_is_directory=True)
        file = self.root / 'note.md'
        file.write_text('x')
        for bad in ('relative/path', f[0] + '/../나', str(link), str(file), '/tmp', str(self.app.root), f[0] + '\n', 7):
            with self.subTest(path=bad), self.assertRaises((ValueError, OSError)):
                self.call('folders/recent-add', tab='md', path=bad)
        with self.assertRaisesRegex(ValueError, 'FIELDS_INVALID'):
            self.call('folders/recent-add', tab='md', path=f[1], skip_validation=True)
        self.assertEqual(self.call('folders/recent', tab='md'), [f[0]], 'rejected paths are never recorded')
        # A folder that has gone away leaves the list; other tabs and folders stay.
        self.call('folders/recent-add', tab='md', path=f[1])
        self.call('folders/recent-add', tab='mask', path=f[0])
        self.assertEqual(self.call('folders/recent-remove', tab='md', path=f[0]), [f[1]])
        self.assertEqual(self.call('folders/recent-remove', tab='md', path='/not/listed'), [f[1]])
        self.assertEqual(self.call('folders/recent', tab='mask'), [f[0]])
        self.assertTrue(Path(f[0]).is_dir(), 'removing from the list never touches the folder')

    def test_damaged_list_is_reported_then_replaced_by_the_next_pick(self):
        f = self.folders
        self.call('folders/recent-add', tab='ai', path=f[0])
        stored = self.app.root / 'workspace-tools' / 'recent-folders' / 'recent-ai.json'
        for broken in ({'tab': 'ai', 'paths': ['relative']}, {'tab': 'md', 'paths': []}, {'tab': 'ai', 'paths': [f[0]] * 2}, {'tab': 'ai', 'paths': f}):
            stored.write_text(json.dumps(broken))
            with self.subTest(broken=broken), self.assertRaisesRegex(ValueError, 'RECENT_INVALID'):
                self.call('folders/recent', tab='ai')
        self.assertEqual(self.call('folders/recent-add', tab='ai', path=f[1]), [f[1]])
        self.assertEqual(self.call('folders/recent', tab='ai'), [f[1]])
        self.assertEqual([p.name for p in stored.parent.iterdir()], ['recent-ai.json'], 'no staging files left behind')


if __name__ == '__main__':
    unittest.main()
