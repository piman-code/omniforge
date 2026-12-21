"""Saved folder strings retain the same native/synthetic access boundaries."""
from pathlib import Path
import tempfile
import unittest
import test_note_operations as fixture
from omniforge.workspace_tools import workspace_tools_operation


class FavoriteScopeTests(unittest.TestCase):
    def test_saved_path_is_revalidated_without_scanning_or_mutating(self):
        root = Path(tempfile.mkdtemp(prefix='omniforge-favorite-scope-')).resolve()
        app = fixture.App(root)
        source = root / 'source'
        source.mkdir()
        original = source / 'preserved.md'
        original.write_text('untouched')
        stamp = original.stat().st_mtime_ns
        try:
            call = lambda value: workspace_tools_operation(app, 'folders/validate', {'path': str(value)})
            self.assertEqual(call(source), {'path': str(source)})
            for path in (root / 'missing', app.root, original, Path('/tmp')):
                with self.subTest(path=path), self.assertRaises((ValueError, OSError)):
                    call(path)
            link = root / 'alias'
            link.symlink_to(source, target_is_directory=True)
            with self.assertRaises((ValueError, OSError)):
                call(link)
            with self.assertRaisesRegex(ValueError, 'FIELDS_INVALID'):
                workspace_tools_operation(app, 'folders/validate', {'path': str(source), 'skip_validation': True})
            self.assertEqual(original.read_text(), 'untouched')
            self.assertEqual(original.stat().st_mtime_ns, stamp)
        finally:
            app.markdown_batch.close()

    def test_favorites_survive_new_app_and_failed_save_preserves_previous(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        root = Path(tempfile.mkdtemp(prefix='omniforge-favorite-store-')).resolve()
        app = fixture.App(root)
        paths = []
        for name in 'abcdefghijk':
            folder = root / name
            folder.mkdir()
            paths.append(str(folder))
        call = lambda action, body={}: workspace_tools_operation(app, action, body)
        try:
            self.assertEqual(call('folders/favorites'), {'paths': [], 'aliases': {}})
            call('folders/favorites-save', {'paths': paths[:3]})
            other = SimpleNamespace(root=app.root, lock=app.lock, _native_md_path=app._native_md_path)
            self.assertEqual(workspace_tools_operation(other, 'folders/favorites', {}), {'paths': paths[:3], 'aliases': {}})
            call('folders/favorites-save', {'paths': paths[:10]})
            self.assertEqual(workspace_tools_operation(other, 'folders/favorites', {}), {'paths': paths[:10], 'aliases': {}})
            for invalid in (paths, paths[:1]*2, ['/tmp']):
                with self.assertRaises(ValueError):
                    call('folders/favorites-save', {'paths': invalid})
            with patch('omniforge.workspace_tools._publish', side_effect=OSError('disk full')):
                with self.assertRaises(OSError):
                    call('folders/favorites-save', {'paths': paths[1:3]})
            self.assertEqual(call('folders/favorites'), {'paths': paths[:10], 'aliases': {}})
            call('folders/favorites-save', {'paths': paths[1:3]})
            self.assertTrue(all(Path(p).is_dir() for p in paths))
            self.assertEqual(call('folders/favorites'), {'paths': paths[1:3], 'aliases': {}})
        finally:
            app.markdown_batch.close()


class FavoriteAliasTests(unittest.TestCase):
    def test_aliases_add_change_clear_and_leave_with_their_folder(self):
        import json
        root = Path(tempfile.mkdtemp(prefix='omniforge-favorite-alias-')).resolve()
        app = fixture.App(root)
        a, b = root / '3학년 수업', root / '상담'
        a.mkdir(); b.mkdir()
        call = lambda action, body={}: workspace_tools_operation(app, action, body)
        try:
            saved = call('folders/favorites-save', {'paths': [str(a), str(b)], 'aliases': {str(a): '  3학년 수업 자료  '}})
            self.assertEqual(saved, {'paths': [str(a), str(b)], 'aliases': {str(a): '3학년 수업 자료'}})
            self.assertEqual(call('folders/favorites'), saved)
            changed = call('folders/favorites-save', {'paths': [str(a), str(b)], 'aliases': {str(a): '2학기', str(b): '상담 기록'}})
            self.assertEqual(changed['aliases'], {str(a): '2학기', str(b): '상담 기록'})
            cleared = call('folders/favorites-save', {'paths': [str(a), str(b)], 'aliases': {str(a): '', str(b): '상담 기록'}})
            self.assertEqual(cleared['aliases'], {str(b): '상담 기록'}, 'an empty alias means none')
            dropped = call('folders/favorites-save', {'paths': [str(a)], 'aliases': {}})
            self.assertEqual(dropped, {'paths': [str(a)], 'aliases': {}}, 'an alias leaves with its folder')
            for invalid in ({str(b): '없는 폴더의 별칭'}, {str(a): 'x' * 41}, {str(a): '줄\n바꿈'}, {str(a): 3}, ['목록'], {str(a): '\x7f'}):
                with self.subTest(aliases=invalid), self.assertRaisesRegex(ValueError, 'FAVORITES_INVALID|FIELDS_INVALID'):
                    call('folders/favorites-save', {'paths': [str(a)], 'aliases': invalid})
            self.assertEqual(call('folders/favorites'), dropped, 'a refused save keeps the previous list')
            # Records written before aliases existed still read, as folders without aliases.
            store = Path(app.root) / 'workspace-tools' / 'favorite-folders'
            (store / 'favorites-legacy.json').write_text(json.dumps({'revision': 99, 'paths': [str(b)]}))
            self.assertEqual(call('folders/favorites'), {'paths': [str(b)], 'aliases': {}})
            self.assertTrue(a.is_dir() and b.is_dir(), 'saving names never touches the folders')
        finally:
            app.markdown_batch.close()


class FavoriteOrderTests(unittest.TestCase):
    def test_saved_order_is_the_shown_order_and_survives_restart(self):
        """[위로]/[아래로] save the same list in a new order through folders/favorites-save; nothing else changes."""
        from types import SimpleNamespace
        root = Path(tempfile.mkdtemp(prefix='omniforge-favorite-order-')).resolve()
        app = fixture.App(root)
        a, b, c = (root / name for name in ('수업', '상담', '연수'))
        for folder in (a, b, c):
            folder.mkdir()
        call = lambda action, body={}: workspace_tools_operation(app, action, body)
        store = Path(app.root) / 'workspace-tools' / 'favorite-folders'
        records = lambda: len(list(store.glob('favorites-*.json')))
        try:
            call('folders/favorites-save', {'paths': [str(a), str(b), str(c)], 'aliases': {str(a): '3학년'}})
            self.assertEqual(call('folders/favorites')['paths'], [str(a), str(b), str(c)], 'the list is kept in the order given, not sorted')
            before = records()
            moved = call('folders/favorites-save', {'paths': [str(b), str(a), str(c)], 'aliases': {str(a): '3학년'}})
            self.assertEqual(moved, {'paths': [str(b), str(a), str(c)], 'aliases': {str(a): '3학년'}}, 'a swap keeps every folder and alias')
            self.assertEqual(records(), before + 1, 'a new order is a new revision')
            self.assertEqual(call('folders/favorites-save', {'paths': [str(b), str(a), str(c)], 'aliases': {str(a): '3학년'}}), moved)
            self.assertEqual(records(), before + 1, 'saving the same order again writes nothing')
            other = SimpleNamespace(root=app.root, lock=app.lock, _native_md_path=app._native_md_path)
            self.assertEqual(workspace_tools_operation(other, 'folders/favorites', {}), moved, 'a new app instance reads the saved order')
            last = call('folders/favorites-save', {'paths': [str(b), str(c), str(a)], 'aliases': {str(a): '3학년'}})
            self.assertEqual(last['paths'], [str(b), str(c), str(a)], 'moving to the end')
            for invalid in ([str(b), str(a), str(a)], [str(a)] * 11, [str(b), str(a), '/tmp']):
                with self.subTest(paths=invalid), self.assertRaises((ValueError, OSError)):
                    call('folders/favorites-save', {'paths': invalid})
            self.assertEqual(call('folders/favorites'), last, 'a refused order keeps the previous order')
            self.assertTrue(all(folder.is_dir() for folder in (a, b, c)), 'reordering never touches the folders')
        finally:
            app.markdown_batch.close()

    def test_starting_folder_is_the_last_picked_folder_and_never_downloads(self):
        root = Path(tempfile.mkdtemp(prefix='omniforge-favorite-last-')).resolve()
        app = fixture.App(root)
        try:
            call = lambda action, body=None: workspace_tools_operation(app, action, body or {})
            self.assertEqual(call('folders/last'), {'path': ''}, 'nothing picked yet: no starting folder (not Downloads)')
            with self.assertRaisesRegex(ValueError, 'WORKSPACE_ACTION_INVALID'):
                call('folders/default')
            with self.assertRaisesRegex(ValueError, 'FIELDS_INVALID'):
                call('folders/last', {'path': '/elsewhere'})
            a, b = root / 'input' / 'a', root / 'input' / 'b'
            a.mkdir(parents=True); b.mkdir()
            self.assertEqual(call('folders/last-save', {'path': str(a)}), {'path': str(a)})
            self.assertEqual(call('folders/last-save', {'path': str(b)}), {'path': str(b)})
            self.assertEqual(call('folders/last'), {'path': str(b)}, 'the newest pick wins')
            from types import SimpleNamespace
            other = SimpleNamespace(root=app.root, lock=app.lock, _native_md_path=app._native_md_path)
            self.assertEqual(workspace_tools_operation(other, 'folders/last', {}), {'path': str(b)}, 'a new app instance reads the saved folder')
            with self.assertRaises((ValueError, OSError)):
                call('folders/last-save', {'path': str(root / 'input' / 'missing')})
            self.assertEqual(call('folders/last'), {'path': str(b)}, 'a refused folder keeps the previous one')
            b.rmdir()
            self.assertEqual(call('folders/last'), {'path': ''}, 'a folder that is gone is not offered')
        finally:
            app.markdown_batch.close()
