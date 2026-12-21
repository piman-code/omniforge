"""① 원본→볼트 동기화의 자주 쓰는 짝(세트)·최근 짝 (2026-11-04): kept by the local server under workspace-tools/vault-sync,
same path checks as recent folders, 20 sets / 5 recent pairs at most, a damaged file reads as empty, a gone folder is flagged but never dropped."""
import json
from pathlib import Path
import tempfile
import unittest
import test_note_operations as fixture
from omniforge.workspace_tools import workspace_tools_operation


class PairSetTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='omniforge-pair-sets-')).resolve()
        self.app = fixture.App(self.root)
        self.folders = []
        for name in ('원본', '볼트', '원본2', '볼트2'):
            folder = self.root / name
            folder.mkdir()
            self.folders.append(str(folder))
        self.stored = self.app.root / 'workspace-tools' / 'vault-sync'

    def tearDown(self):
        self.app.markdown_batch.close()

    def call(self, action, **body):
        return workspace_tools_operation(self.app, action, body)

    def test_save_rename_remove_and_one_entry_per_pair(self):
        src, vault, src2, vault2 = self.folders
        self.assertEqual(self.call('vault/pairs'), {'sets': [], 'recent': []})
        view = self.call('vault/pair-sets-save', name='  활동 → Notes  ', source=src, target=vault)
        self.assertEqual(len(view['sets']), 1)
        first = view['sets'][0]
        self.assertEqual((first['name'], first['source'], first['target'], first['missing']), ('활동 → Notes', src, vault, False))
        self.assertRegex(first['id'], '^[0-9a-f]{32}$')
        self.assertIn('created_at', first)
        # Saving the same two folders again only renames the one entry.
        view = self.call('vault/pair-sets-save', name='다시', source=src + '/', target=vault)
        self.assertEqual([(s['id'], s['name']) for s in view['sets']], [(first['id'], '다시')])
        view = self.call('vault/pair-sets-save', name='둘째', source=src2, target=vault2)
        self.assertEqual([s['name'] for s in view['sets']], ['다시', '둘째'], 'sets keep the order they were saved in')
        view = self.call('vault/pair-sets-rename', id=first['id'], name='이름 바꿈')
        self.assertEqual([s['name'] for s in view['sets']], ['이름 바꿈', '둘째'])
        view = self.call('vault/pair-sets-remove', id=first['id'])
        self.assertEqual([s['name'] for s in view['sets']], ['둘째'])
        self.assertTrue(Path(src).is_dir() and Path(vault).is_dir(), 'removing a set never touches the folders')
        stored = json.loads((self.stored / 'pair-sets.json').read_text())
        self.assertEqual([s['name'] for s in stored['sets']], ['둘째'])
        self.assertEqual(sorted(p.name for p in self.stored.iterdir()), ['pair-sets.json'], 'no staging files left behind')
        for bad in ('', None, 'nope', first['id']):
            with self.subTest(id=bad), self.assertRaisesRegex(ValueError, 'PAIR_SET_UNKNOWN'):
                self.call('vault/pair-sets-rename', id=bad, name='x')

    def test_limits_names_and_path_checks(self):
        src, vault, src2, vault2 = self.folders
        for i in range(20):
            (self.root / f'a{i}').mkdir()
            self.call('vault/pair-sets-save', name=f'세트 {i}', source=str(self.root / f'a{i}'), target=vault)
        with self.assertRaisesRegex(ValueError, 'PAIR_SETS_LIMIT'):
            self.call('vault/pair-sets-save', name='하나 더', source=src2, target=vault2)
        self.assertEqual(len(self.call('vault/pairs')['sets']), 20)
        self.call('vault/pair-sets-save', name='이미 있음', source=str(self.root / 'a3'), target=vault)  # renaming an existing one is still fine
        for bad in ('', '   ', 'x' * 61, '두\n줄', 7, None):
            with self.subTest(name=bad), self.assertRaisesRegex(ValueError, 'PAIR_SET_NAME_INVALID'):
                self.call('vault/pair-sets-save', name=bad, source=src2, target=vault2)
        link = self.root / 'alias'
        link.symlink_to(vault, target_is_directory=True)
        file = self.root / 'note.md'
        file.write_text('x')
        for bad in ('relative/path', src + '/../볼트', str(link), str(file), '/tmp', str(self.app.root), src + '\n', 7, str(self.root / '없음')):
            with self.subTest(path=bad), self.assertRaises((ValueError, OSError)):
                self.call('vault/pair-sets-save', name='x', source=bad, target=vault2)
            with self.subTest(recent=bad), self.assertRaises((ValueError, OSError)):
                self.call('vault/recent-pairs-add', source=src2, target=bad)
        with self.assertRaisesRegex(ValueError, 'PAIR_SAME_FOLDER'):
            self.call('vault/pair-sets-save', name='x', source=src2, target=src2 + '/')
        with self.assertRaisesRegex(ValueError, 'FIELDS_INVALID'):
            self.call('vault/pair-sets-save', name='x', source=src2, target=vault2, extra=True)
        with self.assertRaisesRegex(ValueError, 'FIELDS_INVALID'):
            self.call('vault/pairs', tab='md')
        self.assertEqual(self.call('vault/pairs')['recent'], [], 'rejected pairs are never recorded')

    def test_recent_pairs_newest_first_five_at_most(self):
        src, vault, src2, vault2 = self.folders
        extra = []
        for i in range(5):
            (self.root / f'r{i}').mkdir()
            extra.append(str(self.root / f'r{i}'))
        self.call('vault/recent-pairs-add', source=src, target=vault)
        self.call('vault/recent-pairs-add', source=src2, target=vault2)
        view = self.call('vault/recent-pairs-add', source=src, target=vault + '/')
        self.assertEqual([(p['source'], p['target']) for p in view['recent']], [(src, vault), (src2, vault2)], 'the same pair moves to the top once')
        for folder in extra:
            self.call('vault/recent-pairs-add', source=folder, target=vault)
        view = self.call('vault/pairs')
        self.assertEqual([p['source'] for p in view['recent']], [extra[4], extra[3], extra[2], extra[1], extra[0]], 'the oldest drops past five')
        self.assertTrue(all(p['missing'] is False for p in view['recent']))
        self.assertEqual(sorted(p.name for p in self.stored.iterdir()), ['recent-pairs.json'])
        # Sets and recent pairs are separate files; the screen hides a recent pair that is also a set.
        self.call('vault/pair-sets-save', name='세트', source=extra[4], target=vault)
        view = self.call('vault/pairs')
        self.assertEqual(len(view['recent']), 5, 'the server keeps the recent list as is; the screen does the hiding')

    def test_gone_folder_is_flagged_not_dropped(self):
        src, vault, src2, vault2 = self.folders
        view = self.call('vault/pair-sets-save', name='갈 세트', source=src2, target=vault2)
        self.call('vault/recent-pairs-add', source=src2, target=vault2)
        self.call('vault/recent-pairs-add', source=src, target=vault)
        Path(src2).rename(self.root / '옮김')
        view = self.call('vault/pairs')
        self.assertEqual([(s['name'], s['missing']) for s in view['sets']], [('갈 세트', True)], 'a set whose folder is gone stays listed')
        self.assertEqual([(p['source'], p['missing']) for p in view['recent']], [(src, False), (src2, True)])
        # It can still be renamed or removed, and the list file is untouched by reading.
        self.assertEqual(self.call('vault/pair-sets-rename', id=view['sets'][0]['id'], name='새 이름')['sets'][0]['name'], '새 이름')
        self.assertEqual(self.call('vault/pair-sets-remove', id=view['sets'][0]['id'])['sets'], [])

    def test_damaged_files_read_as_empty_and_are_replaced_by_the_next_save(self):
        src, vault, src2, vault2 = self.folders
        view = self.call('vault/pair-sets-save', name='세트', source=src, target=vault)
        self.call('vault/recent-pairs-add', source=src, target=vault)
        sets_file, recent_file = self.stored / 'pair-sets.json', self.stored / 'recent-pairs.json'
        good = json.loads(sets_file.read_text())['sets'][0]
        broken_sets = ['{not json', json.dumps([]), json.dumps({'sets': 'x'}), json.dumps({'sets': [{'id': 'short', 'name': 'a', 'source': src, 'target': vault, 'created_at': 'x'}]}),
                       json.dumps({'sets': [dict(good, name='')]}), json.dumps({'sets': [dict(good, source='relative')]}), json.dumps({'sets': [dict(good, target=src)]}),
                       json.dumps({'sets': [good, dict(good, name='둘')]}), json.dumps({'sets': [dict(good, id='0' * 32), dict(good, id='0' * 32, source=src2)]}),
                       json.dumps({'sets': [dict(good, id=f'{i:032x}', source=src + str(i)) for i in range(21)]}), json.dumps({'sets': [dict(good, extra=1)]})]
        for broken in broken_sets:
            sets_file.write_text(broken)
            with self.subTest(broken=broken[:60]):
                self.assertEqual(self.call('vault/pairs')['sets'], [], 'a damaged set list reads as empty, never as an error')
        for broken in ('{', json.dumps({'pairs': [{'source': src}]}), json.dumps({'pairs': [{'source': src, 'target': src}]}), json.dumps({'pairs': [{'source': src, 'target': vault}] * 2}),
                       json.dumps({'pairs': [{'source': src, 'target': vault, 'missing': True}]})):
            recent_file.write_text(broken)
            with self.subTest(broken=broken[:60]):
                self.assertEqual(self.call('vault/pairs')['recent'], [])
        # The next save starts a fresh list in place of the damaged file.
        view = self.call('vault/pair-sets-save', name='새로', source=src2, target=vault2)
        self.assertEqual([s['name'] for s in view['sets']], ['새로'])
        view = self.call('vault/recent-pairs-add', source=src2, target=vault2)
        self.assertEqual([(p['source'], p['target']) for p in view['recent']], [(src2, vault2)])
        self.assertEqual(json.loads(sets_file.read_text())['sets'][0]['name'], '새로')


if __name__ == '__main__':
    unittest.main()
