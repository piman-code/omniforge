"""A replacement stopped in its last step, whose backup later changed, can be closed (2026-10-21).

Synthetic copy of job f866 (2026-10-19): the worker stopped while moving the
staged result into place; afterwards other work edited the backup folder, so
neither finish nor rollback may run. The read-only check says so, and closing
only marks the job in the job database. Files, backups, the transaction record
and the work history stay as they are. Temporary folders only.
"""
import hashlib
import json
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

import test_md_original_apply as fixtures
from omniforge import job_overview as overview, note_inplace as inplace, note_jobs, note_lock, note_operations as notes, note_path_transaction as tx


class StoppedJobDismissTests(unittest.TestCase):
    setUp = fixtures.MarkdownOriginalApplyTests.setUp
    tearDown = fixtures.MarkdownOriginalApplyTests.tearDown
    write = fixtures.MarkdownOriginalApplyTests.write
    call = fixtures.MarkdownOriginalApplyTests.call
    batch = fixtures.MarkdownOriginalApplyTests.batch
    review = fixtures.MarkdownOriginalApplyTests.review
    plan = fixtures.MarkdownOriginalApplyTests.plan
    start = fixtures.MarkdownOriginalApplyTests.start

    def stop_in_commit(self):
        """Apply to the originals and stop after the note was swapped in, before its old bytes moved into the backup.

        A body-only original apply swaps single files (note_inplace); the old note then
        waits in the batch's staged-result folder until it moves under original/.
        """
        plan = self.plan([{'query': '1학기', 'replacement': '2학기', 'operation': 'replace'}])
        real, moves = inplace.move, []
        def move(*args):
            moves.append(args)
            if len(moves) == 1: raise ValueError('NOTE_OPERATIONS_RECOVERY_SOURCE_CHANGED')
            return real(*args)
        with patch.object(inplace, 'move', side_effect=move):
            job = self.start(plan)
        self.assertEqual((job['state'], job['phase'], job['error']), ('interrupted', 'committing', 'NOTE_OPERATIONS_RECOVERY_SOURCE_CHANGED'))
        self.assertTrue(job['resume_allowed']); self.assertFalse(job['dismissed'])
        return plan['preview_id'], notes.state_root(self.app) / plan['preview_id']

    def tree(self):
        """Every file under the temporary root except the job database the dismiss mark goes into."""
        return {p.relative_to(self.root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(self.root.rglob('*')) if p.is_file() and not p.name.startswith('jobs.sqlite3')}

    def job_row(self, key):
        with note_jobs.database(self.app) as db: return tuple(db.execute('SELECT * FROM jobs WHERE id=?', (key,)).fetchone())

    def test_recoverable_stop_is_checked_read_only_and_cannot_be_closed(self):
        key, folder = self.stop_in_commit()
        before = self.tree()
        check = self.call('recovery-check', preview_id=key)
        self.assertEqual(check['state'], 'recovery_needed')
        self.assertEqual((check['finish'], check['rollback']), ({'ok': True, 'code': None}, {'ok': True, 'code': None}))
        self.assertEqual(self.tree(), before, 'the check reads only')
        with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_DISMISS_RECOVERABLE'):
            self.call('job-dismiss', preview_id=key, confirm=True)
        self.assertFalse(self.call('job-status', preview_id=key)['dismissed'])
        # The same job can still be finished normally.
        self.assertEqual(self.call('recover', preview_id=key, recovery_action='finish', confirm=True)['state'], 'completed')
        self.assertEqual((self.source / '수업/수업계획.md').read_text(), '# 2학기 수업계획\n2학기 평가 안내\n![그림](pic.png)\n')

    def test_backup_changed_afterwards_is_closed_without_touching_files_or_records(self):
        key, folder = self.stop_in_commit()
        transaction = tx.read_json(folder, 'transaction.json')
        backup = Path(transaction['backup_root']) / 'staged-result'
        self.assertIn('2학기', (self.source / '수업/수업계획.md').read_text(), 'stopped after the swap: the new note is in place')
        # Later work edits the backup folder (on 10/19 a new mask job was applied to it).
        (backup / '수업/수업계획.md').write_text('# 1학기 수업계획\n**** 평가 안내\n![그림](pic.png)\n')

        record = next(r for r in self.call('recovery-list')['records'] if r['preview_id'] == key)
        self.assertTrue(record['can_finish'] and record['can_rollback'], 'the list alone still offers both actions')
        before, row, raw = self.tree(), self.job_row(key), (folder / 'transaction.json').read_bytes()
        check = self.call('recovery-check', preview_id=key)
        self.assertFalse(check['finish']['ok']); self.assertFalse(check['rollback']['ok'])
        self.assertRegex(check['finish']['code'], r'^NOTE_OPERATIONS_(RECOVERY_)?(SOURCE|BACKUP)_CHANGED$')
        self.assertEqual(check['rollback']['code'], 'NOTE_OPERATIONS_RECOVERY_BACKUP_CHANGED')
        # The real actions agree and refuse without changing anything.
        with self.assertRaisesRegex(ValueError, 'CHANGED'):
            self.call('recover', preview_id=key, recovery_action='rollback', confirm=True)
        with self.assertRaisesRegex(ValueError, 'CHANGED'):
            self.call('recover', preview_id=key, recovery_action='finish', confirm=True)
        self.assertEqual(self.tree(), before)

        # A backup disk that cannot be read is not proof the job is beyond recovery.
        with patch.object(inplace, 'strong', side_effect=OSError('synthetic unplugged disk')):
            unread = self.call('recovery-check', preview_id=key)
            self.assertEqual((unread['finish']['code'], unread['rollback']['code']), ('NOTE_OPERATIONS_IO_ERROR',) * 2)
            with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_DISMISS_CHECK_UNCONFIRMED'):
                self.call('job-dismiss', preview_id=key, confirm=True)
        self.assertFalse(self.call('job-status', preview_id=key)['dismissed'])
        with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_DISMISS_CONFIRMATION_REQUIRED'):
            self.call('job-dismiss', preview_id=key)
        with self.assertRaisesRegex(ValueError, 'FIELDS_INVALID|FIELD'):
            self.call('job-dismiss', preview_id=key, confirm=True, delete=True)
        value = self.call('job-dismiss', preview_id=key, confirm=True)
        self.assertTrue(value['dismissed']); self.assertEqual((value['state'], value['phase']), ('interrupted', 'committing'))
        self.assertEqual(self.call('job-dismiss', preview_id=key, confirm=True)['dismissed'], True, 'closing twice is harmless')

        self.assertEqual(self.tree(), before, 'no file, backup, receipt or state file changed')
        self.assertEqual((folder / 'transaction.json').read_bytes(), raw)
        self.assertEqual(self.job_row(key), row, 'the job row itself is unchanged')
        self.assertTrue(backup.is_dir()); self.assertTrue((folder / 'transaction.json').is_file())
        self.assertIn(key, [r['preview_id'] for r in self.call('recovery-list')['records']], 'still listed in 되돌리기 기록')

        jobs = self.call('jobs')['jobs']
        self.assertEqual([j['dismissed'] for j in jobs if j['preview_id'] == key], [True], 'still listed; tabs skip it')
        found = overview.search(self.app, {})['items']
        self.assertEqual([(r['state'], r['dismissed']) for r in found if r['job_id'] == key], [('interrupted', True)], 'work history keeps it as 닫음')
        self.assertTrue(any(r['job_id'] == key for r in overview.search(self.app, {'states': ['interrupted']})['items']))
        unfinished = overview.resume_summary(self.app, {})['tabs']['md']['unfinished']
        self.assertTrue(unfinished is None or unfinished['job_id'] != key, 'the resume card does not bring it back')

    def test_running_or_finished_jobs_cannot_be_closed(self):
        plan = self.plan([{'query': '1학기', 'replacement': '2학기', 'operation': 'replace'}])
        done = self.start(plan)
        self.assertEqual(done['state'], 'completed')
        with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_DISMISS_NOT_ALLOWED'):
            self.call('job-dismiss', preview_id=plan['preview_id'], confirm=True)
        with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_JOB_NOT_FOUND'):
            self.call('job-dismiss', preview_id='0' * 32, confirm=True)
        with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_RECOVERY_NOT_FOUND'):
            self.call('recovery-check', preview_id='0' * 32)
        with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_PREVIEW_INVALID'):
            self.call('recovery-check', preview_id='../x')
        # A running worker holds the note operations lock, so a dismiss cannot race it.
        self.app.note_operations_lock.acquire()
        try:
            with patch.object(note_lock, 'WAIT', 0), self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_BUSY'):
                self.call('job-dismiss', preview_id=plan['preview_id'], confirm=True)
        finally: self.app.note_operations_lock.release()

    def test_history_reads_job_databases_from_before_the_mark_existed(self):
        key, folder = self.stop_in_commit()
        path = notes.state_root(self.app) / 'jobs.sqlite3'
        db = sqlite3.connect(path)
        try:
            with db: db.execute('DROP TABLE dismissed')
        finally: db.close()
        found = [r for r in overview.search(self.app, {})['items'] if r['job_id'] == key]
        self.assertEqual([r['dismissed'] for r in found], [False])
        self.assertFalse(self.call('job-status', preview_id=key)['dismissed'], 'the table is created again on next use')


if __name__ == '__main__':
    unittest.main()
