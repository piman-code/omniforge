"""MD copies are independent files: a later original apply in the same folder works, and copies land where chosen."""
import os
import time
import unittest
from pathlib import Path
import test_note_operations as fixtures
from omniforge import note_path_transaction as tx

RULE = [{'query': '1학기', 'replacement': '2학기', 'operation': 'replace'}]


class MarkdownCopyIndependentTests(unittest.TestCase):
    tearDown = fixtures.NotesTests.tearDown
    write = fixtures.NotesTests.write
    call = fixtures.NotesTests.call
    batch = fixtures.NotesTests.batch
    review = fixtures.NotesTests.review
    apply = fixtures.NotesTests.apply

    def setUp(self):
        fixtures.NotesTests.setUp(self)
        self.app._note_backup_root = self.root / 'synthetic-private-backups'
        self.app._note_backup_root.mkdir(mode=0o700)
        self.write('수업/수업계획.md', '# 1학기 수업계획\n1학기 평가 안내\n![그림](pic.png)\n')
        self.write('수업/pic.png', b'PNG ORIGINAL')

    def batch_save(self, **options):
        manager = self.app.markdown_batch
        key = self.batch(RULE)
        manager.apply(key, manager.status(key)['fingerprint'], **options)
        for _ in range(1000):
            job = manager.status(key)
            if job['state'] not in ('queued', 'validating', 'applying'): break
            time.sleep(.005)
        self.assertEqual(job['state'], 'completed', job)
        return job

    def original_apply(self, job):
        plan = self.call('rename-preview', job_id=job, include_body=True, include_filenames=False, save_mode='replace', create_backup=True)
        ids, review = self.review(plan)
        self.call('start-apply', preview_id=plan['preview_id'], fingerprint=plan['fingerprint'], selected_ids=ids,
                  selection_fingerprint=review['selection_fingerprint'], confirm_references=True, confirm_replace=True, create_backup=True)
        for _ in range(1000):
            value = self.call('job-status', preview_id=plan['preview_id'])
            if not value['worker_active']: break
            time.sleep(.005)
        self.assertEqual(value['state'], 'completed', value)

    def linked_state_files(self):
        state = self.app.markdown_batch.root
        return [p for p in state.rglob('*') if p.is_file() and not p.is_symlink() and p.stat().st_nlink != 1]

    # Report 1-3: the batch copy was published with os.link and kept a second
    # name in the app state folder, so every later original apply was refused.
    def test_batch_copy_is_independent_and_original_apply_still_works(self):
        self.batch_save(save_mode='copy', suffix='_사본', include_assets=False)
        copy = self.source / '수업/수업계획_사본.md'
        self.assertIn('2학기', copy.read_text())
        self.assertEqual(copy.stat().st_nlink, 1)
        self.assertEqual(self.linked_state_files(), [])
        self.assertFalse(any(p.suffix == '.pending' for p in self.source.rglob('*')))
        tx.snapshot(self.source)
        self.original_apply(self.batch([{'query': '평가', 'replacement': '평가(수정)', 'operation': 'replace'}]))
        self.assertIn('평가(수정)', (self.source / '수업/수업계획.md').read_text())

    def test_zip_folder_output_files_are_independent(self):
        job = self.batch_save(save_mode='zip', suffix='_사본', include_assets=True)
        files = [p for p in Path(self.app.markdown_batch._job(job['id'])['output']).rglob('*') if p.is_file()]
        self.assertTrue(any(p.suffix == '.md' for p in files) and any(p.name == 'pic.png' for p in files))
        self.assertTrue(all(p.stat().st_nlink == 1 for p in files), [(p.name, p.stat().st_nlink) for p in files])
        self.assertEqual(self.linked_state_files(), [])

    # Report 2-11: a suffix that makes one name too long is refused before anything is written.
    def test_too_long_suffixed_name_is_refused_before_saving(self):
        self.write('수업/' + '가' * 70 + '.md', '1학기 메모\n')
        manager = self.app.markdown_batch
        key = self.batch(RULE)
        before = fixtures.NotesTests.pins(self)
        with self.assertRaisesRegex(Exception, 'MD_BATCH_FILENAME_TOO_LONG'):
            manager.apply(key, manager.status(key)['fingerprint'], save_mode='zip', suffix='_' + '나' * 10, include_assets=False)
        self.assertEqual(manager.status(key)['state'], 'preview_ready')
        self.assertEqual(fixtures.NotesTests.pins(self), before)

    # Report 1-7: the MD tab copy goes to a new copy folder inside the chosen
    # parent folder, never beside the originals in the vault.
    def test_md_tab_copy_lands_in_chosen_folder(self):
        before = fixtures.NotesTests.pins(self)
        plan = self.call('rename-preview', job_id=self.batch(RULE), include_body=True, include_filenames=False, save_mode='copy')
        ids, review = self.review(plan)
        out = self.apply(plan, ids, review)
        target = Path(out['output_root'])
        self.assertEqual(target.parent, self.output)
        self.assertEqual(fixtures.NotesTests.pins(self), before)
        saved = target / '수업/수업계획.md'
        self.assertIn('2학기', saved.read_text())
        self.assertTrue(all(p.stat().st_nlink == 1 for p in target.rglob('*') if p.is_file()))
        tx.snapshot(target)

    # Copies made by an earlier app version stay linked to a stage file in the
    # app state folder; the app names that case and, only on confirmation,
    # drops the state-side name so the user's file keeps its exact bytes.
    def test_earlier_version_copy_is_reported_and_released_on_confirmation(self):
        copy = self.write('수업/수업계획_사본.md', '# 2학기 수업계획\n')
        journal = self.app.markdown_batch.root / 'recovery-synthetic'
        journal.mkdir(parents=True)
        os.link(copy, journal / 'doc-attempt.pending')
        with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_TREE_FILE_APP_LINKED'):
            tx.snapshot(self.source, app_links=tx.app_linked_files(self.app))
        foreign = self.root / 'elsewhere'
        foreign.mkdir()
        other = self.write('수업/다른 링크.md', '다른 앱의 링크\n')
        os.link(other, foreign / 'kept')
        found = self.call('legacy-copy-links', root=str(self.source))
        self.assertEqual(found['app_linked'], ['수업/수업계획_사본.md'])
        self.assertEqual(found['other_linked'], 1)
        with self.assertRaisesRegex(ValueError, 'CONFIRMATION_REQUIRED'):
            self.call('legacy-copy-links', root=str(self.source), release=True)
        raw = copy.read_bytes();ino = copy.stat().st_ino
        done = self.call('legacy-copy-links', root=str(self.source), release=True, confirm=True)
        self.assertEqual(done['released'], 1)
        self.assertEqual((copy.read_bytes(), copy.stat().st_ino, copy.stat().st_nlink), (raw, ino, 1))
        self.assertFalse((journal / 'doc-attempt.pending').exists())
        self.assertEqual(other.stat().st_nlink, 2, 'links the app did not make are left alone')
        self.assertEqual(self.call('legacy-copy-links', root=str(self.source))['app_linked'], [])

    def test_preview_names_earlier_version_copy(self):
        # A body-only original apply swaps only the notes it changes: an unchanged linked copy is
        # left as it is, while a linked note the apply would change is named so it can be released.
        kept = self.write('수업/이전 결과.md', '# 2학기 수업계획\n')
        journal = self.app.markdown_batch.root / 'recovery-kept'
        journal.mkdir(parents=True)
        os.link(kept, journal / 'doc-attempt.pending')
        self.assertTrue(self.call('rename-preview', job_id=self.batch(RULE), include_body=True, include_filenames=False, save_mode='replace', create_backup=True)['candidates'])
        copy = self.write('수업/수업계획_사본.md', '# 1학기 수업계획 사본\n')
        journal = self.app.markdown_batch.root / 'recovery-synthetic'
        journal.mkdir(parents=True)
        os.link(copy, journal / 'doc-attempt.pending')
        with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_TREE_FILE_APP_LINKED'):
            self.call('rename-preview', job_id=self.batch(RULE), include_body=True, include_filenames=False, save_mode='replace', create_backup=True)
        job = self.batch(RULE)
        self.assertEqual(self.call('legacy-copy-links', job_id=job, release=True, confirm=True)['released'], 2)
        self.original_apply(job)
        self.assertIn('2학기', (self.source / '수업/수업계획.md').read_text())
        self.assertIn('2학기', copy.read_text())
        self.assertEqual(kept.read_text(), '# 2학기 수업계획\n')

if __name__ == '__main__':
    unittest.main()
