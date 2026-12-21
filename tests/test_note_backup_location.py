"""Where original-apply backups go (QA 2026-10-21, 2-1): a test or QA server with its own state root
must never write into the installed app's backup folder. HOME is a temporary folder here, so even the old
behaviour only ever touched synthetic folders."""
import json
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import test_note_operations as fixtures
from omniforge import convert as core, note_path_transaction as tx
from omniforge import structure_jobs


class BackupLocationTests(unittest.TestCase):
    tearDown = fixtures.NotesTests.tearDown
    write = fixtures.NotesTests.write
    call = fixtures.NotesTests.call
    batch = fixtures.NotesTests.batch
    review = fixtures.NotesTests.review

    def setUp(self):
        fixtures.NotesTests.setUp(self)
        self.home = self.root / 'home'; self.home.mkdir()
        self.home_patch = patch.object(Path, 'home', return_value=self.home); self.home_patch.start()
        self.addCleanup(self.home_patch.stop)
        self.write('수업/수업계획.md', '# 1학기 수업계획\n1학기 평가 안내\n')

    def start_replace(self):
        plan = self.call('rename-preview', job_id=self.batch([{'query': '1학기', 'replacement': '2학기', 'operation': 'replace'}]),
                         include_body=True, include_filenames=False, save_mode='replace', create_backup=True)
        ids, review = self.review(plan)
        self.call('start-apply', preview_id=plan['preview_id'], fingerprint=plan['fingerprint'], selected_ids=ids,
                  selection_fingerprint=review['selection_fingerprint'], confirm_references=True, confirm_replace=True, create_backup=True)
        for _ in range(1000):
            value = self.call('job-status', preview_id=plan['preview_id'])
            if not value['worker_active']: return value
            time.sleep(.005)
        self.fail('worker stalled')

    def test_test_server_keeps_backups_in_its_own_state_root(self):
        # Same steps as the QA server: original apply with a backup, no injected backup root.
        result = self.start_replace()
        self.assertEqual(result['state'], 'completed', result)
        backup = Path(result['result']['backup']['path'])
        self.assertTrue(backup.is_relative_to(self.app.root / 'note-backups'), backup)
        self.assertTrue((self.app.root / 'note-backups' / '목록.md').is_file(), 'the list line stays with the backup')
        self.assertFalse((self.home / 'Library').exists(), 'nothing in the app backup folder')
        # Rollback and the restore-point views trust the same base.
        self.assertEqual(structure_jobs.backup_base(self.app), self.app.root / 'note-backups')
        restored = self.call('recover', preview_id=result['preview_id'], recovery_action='rollback', confirm=True)
        self.assertEqual(restored['state'], 'rolled_back')
        self.assertFalse((self.home / 'Backups').exists())

    def bundle(self, config):
        """A synthetic installed bundle: the code runs from Contents/Resources/candidate next to native-config.json."""
        resources = self.root / 'Applications' / 'OmniForge.app' / 'Contents' / 'Resources'
        (resources / 'candidate').mkdir(parents=True, exist_ok=True)
        (resources / 'native-config.json').write_text(json.dumps(config))
        return patch.object(core, 'PROJECT', resources / 'candidate')

    def test_only_the_installed_backend_uses_the_users_backup_folder(self):
        # The user's installed config names an absolute state folder (not the build default) and folder selection on.
        state = self.root / 'project' / '.local-runs' / 'app' / 'state'; state.mkdir(parents=True)
        app = type('App', (), {})()
        app.root, app.native_owner, app.native_user_folders = state, 'a' * 32, True
        self.assertEqual(tx.backup_root(app), state / 'note-backups', 'a source checkout has no bundle config')
        with self.bundle({'state_root': str(state), 'user_folder_selection': True}):
            self.assertEqual(tx.installed_state_root(), state)
            self.assertEqual(tx.backup_root(app), self.home / 'Library' / 'Application Support' / 'OmniForge' / '노트 백업')
            # Any missing signal keeps the backups inside the server's own state root.
            other = self.app.root
            for owner, folders, root in ((None, True, state), ('a' * 32, False, state), ('a' * 32, True, other)):
                app.native_owner, app.native_user_folders, app.root = owner, folders, root
                self.assertEqual(tx.backup_root(app), Path(root) / 'note-backups', (owner, folders, root))
        # The build default spells the state folder with ${HOME}; folder selection off is not the user's app.
        default = self.home / 'Library/Application Support/OmniForge/.local-runs/web'; default.mkdir(parents=True)
        app.native_owner, app.native_user_folders, app.root = 'a' * 32, True, default
        with self.bundle({'state_root': '${HOME}/Library/Application Support/OmniForge/.local-runs/web', 'user_folder_selection': True}):
            self.assertEqual(tx.backup_root(app), self.home / 'Library' / 'Application Support' / 'OmniForge' / '노트 백업')
        with self.bundle({'state_root': str(default), 'user_folder_selection': False}):
            self.assertEqual(tx.backup_root(app), default / 'note-backups')
        # Restore views also trust the pre-1.2.0 folder, only for the installed backend.
        with self.bundle({'state_root': '${HOME}/Library/Application Support/OmniForge/.local-runs/web', 'user_folder_selection': True}):
            self.assertEqual(tx.trusted_backup_bases(app), [self.home / 'Library' / 'Application Support' / 'OmniForge' / '노트 백업', self.home / 'Backups' / '민감'])
        self.assertEqual(tx.trusted_backup_bases(app), [default / 'note-backups'], 'a source checkout trusts only its own folder')
        # A synthetic test App may still inject its own folder.
        app._note_backup_root = self.root / 'injected'
        self.assertEqual(tx.backup_root(app), self.root / 'injected')
        self.assertEqual(tx.trusted_backup_bases(app), [self.root / 'injected'])
        self.assertFalse((self.home / 'Backups').exists())


if __name__ == '__main__':
    unittest.main()
