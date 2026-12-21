"""An apply undone from its restore point stays undone everywhere: it is not applied
again from the same preview, and the job records, search and resume summary say
"되돌림" instead of "완료". A conversion run whose only leftovers wait for the
user ("변환 전 확인 필요") is a finished run. Synthetic folders only."""
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from unittest.mock import patch

import test_conveniences as conv
import unittest
import test_md_original_apply as md
from omniforge import convenience as c, job_overview as overview, note_path_transaction as tx, workspace_tools as w

RULES = [{'query': '1학기', 'replacement': '2학기', 'operation': 'replace'}]


class UndoneMarkdownApplyTests(unittest.TestCase):
    # Same synthetic notes and requests as the MD original-apply tests, without re-running those tests here.
    setUp, plan, start = md.MarkdownOriginalApplyTests.setUp, md.MarkdownOriginalApplyTests.plan, md.MarkdownOriginalApplyTests.start
    tearDown, write, call, batch, review = md.fixtures.NotesTests.tearDown, md.fixtures.NotesTests.write, md.fixtures.NotesTests.call, md.fixtures.NotesTests.batch, md.fixtures.NotesTests.review

    def overview(self, action, **body):
        return c.operation(self.app, action, body)

    def applied_and_undone(self):
        before = tx.snapshot(self.source)
        plan = self.plan(RULES)
        self.assertEqual(self.start(plan)['state'], 'completed')
        restored = self.call('recover', preview_id=plan['preview_id'], recovery_action='rollback', confirm=True)
        self.assertEqual(restored['state'], 'rolled_back')
        self.assertEqual(md.kept(tx.snapshot(self.source)), md.kept(before))
        return plan

    def test_same_preview_is_not_applied_again_after_undo(self):
        plan = self.applied_and_undone()
        record = next(r for r in self.call('recovery-list')['records'] if r['preview_id'] == plan['preview_id'])
        job = record['batch_job_id']
        self.assertTrue(job)
        before = tx.snapshot(self.source)
        # The step-3 apply asks for a new change list from the same check: refused.
        with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_PREVIEW_UNDONE'):
            self.call('rename-preview', job_id=job, include_body=True, include_filenames=False, save_mode='replace', create_backup=True)
        self.assertEqual(tx.snapshot(self.source), before)
        # A new preview (a new check of the same folder) applies normally.
        again = self.plan(RULES)
        self.assertEqual(self.start(again)['state'], 'completed')
        self.assertIn('2학기', (self.source / '수업/수업계획.md').read_text())

    def test_second_preview_made_before_the_apply_is_refused_after_undo(self):
        before = tx.snapshot(self.source)
        job = self.batch(RULES)
        args = dict(job_id=job, include_body=True, include_filenames=False, save_mode='replace', create_backup=True)
        first, second = self.call('rename-preview', **args), self.call('rename-preview', **args)
        ids, review = self.review(second)  # reviewed on an older screen, before the first apply
        self.assertEqual(self.start(first)['state'], 'completed')
        self.call('recover', preview_id=first['preview_id'], recovery_action='rollback', confirm=True)
        with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_PREVIEW_UNDONE'): self.review(second)
        self.call('start-apply', preview_id=second['preview_id'], fingerprint=second['fingerprint'], selected_ids=ids,
                  selection_fingerprint=review['selection_fingerprint'], confirm_references=True, confirm_replace=True, create_backup=True)
        for _ in range(1000):
            result = self.call('job-status', preview_id=second['preview_id'])
            if not result['worker_active']: break
            time.sleep(.005)
        self.assertEqual((result['state'], result['error'], result['originals_touched']), ('failed', 'NOTE_OPERATIONS_PREVIEW_UNDONE', False))
        self.assertEqual(md.kept(tx.snapshot(self.source)), md.kept(before))

    def test_undone_job_reads_rolled_back_in_status_search_and_summary(self):
        plan = self.applied_and_undone()
        self.assertEqual(self.call('job-status', preview_id=plan['preview_id'])['state'], 'rolled_back')
        self.assertEqual([j['state'] for j in self.call('jobs')['jobs'] if j['preview_id'] == plan['preview_id']], ['rolled_back'])
        found = self.overview('jobs/search', tabs=['md'], states=['rolled_back'])['items']
        self.assertEqual([r['job_id'] for r in found], [plan['preview_id']])
        self.assertEqual(self.overview('jobs/search', tabs=['md'], states=['completed'])['items'], [])
        summary = self.overview('jobs/resume-summary')['tabs']['md']
        self.assertEqual((summary['latest_state'], summary['unfinished']), ('rolled_back', None))


class UndoneStructureApplyTests(conv.Base):
    def test_completed_structure_replace_undone_later_reads_rolled_back(self):
        key, _ = self.replace()
        self.assertEqual(overview.find(self.app, 'structure', key)['state'], 'completed')
        w.workspace_tools_operation(self.app, 'notes/recover', {'preview_id': key, 'recovery_action': 'rollback', 'confirm': True})
        self.assertEqual(overview.find(self.app, 'structure', key)['state'], 'rolled_back')
        self.assertEqual([r['job_id'] for r in self.call('jobs/search', states=['rolled_back'])['items']], [key])


class ConvertNeedsReviewTests(conv.Base):
    def test_run_with_only_review_needed_documents_left_is_finished(self):
        from omniforge import library as lib, batch
        local = self.root / '.local-runs'; area = local / 'test'; inputs = area / 'input'; inputs.mkdir(parents=True)
        for i in range(5): (inputs / f'fixture-{i}.txt').write_text('Synthetic text.\n')
        boundary = patch.object(lib.core, 'PROJECT', self.root); boundary.start(); self.addCleanup(boundary.stop)
        manager = lib.Libraries(area / 'state'); registered = manager.register(str(inputs), str(area / 'output'))
        scan = manager.scan(registered['id']); key = uuid.uuid4().hex
        queue = manager.create_queue(registered['id'], scan['generation'], area / 'state' / 'queues', key)
        with batch.connect(queue) as db:
            db.execute("UPDATE control SET state='finished' WHERE id=1")
            db.execute("UPDATE jobs SET state='completed' WHERE rowid<=3")
            db.execute("UPDATE jobs SET state='deferred_failed' WHERE rowid=4")
            db.execute("UPDATE jobs SET state='failure_blocked' WHERE rowid=5")
        registry = self.root / 'registry.sqlite'
        with sqlite3.connect(registry) as db:
            db.execute('CREATE TABLE queues(id TEXT PRIMARY KEY, path TEXT, created_at TEXT)')
            db.execute('INSERT INTO queues VALUES(?,?,?)', (key, str(queue), datetime.now(timezone.utc).isoformat()))
        @contextmanager
        def database():
            db = sqlite3.connect(registry); db.row_factory = sqlite3.Row
            try: yield db
            finally: db.close()
        self.app.db, self.app.queue, self.app.libraries, self.app.workers = database, lambda _: queue, manager, {}
        record = overview.find(self.app, 'convert', key)
        self.assertEqual((record['state'], record['processed'], record['total'], record['resume']), ('completed', 5, 5, None))
        self.assertIsNone(self.call('jobs/resume-summary')['tabs']['convert']['unfinished'])


class BackupCheckTests(unittest.TestCase):
    """A backup folder the app cannot use is said before anything is staged, and a stop before
    the replacement journal reads "원본은 그대로" (originals_touched false), not "일부만 바뀜"."""
    setUp, plan, start = md.MarkdownOriginalApplyTests.setUp, md.MarkdownOriginalApplyTests.plan, md.MarkdownOriginalApplyTests.start
    tearDown, write, call, batch, review = md.fixtures.NotesTests.tearDown, md.fixtures.NotesTests.write, md.fixtures.NotesTests.call, md.fixtures.NotesTests.batch, md.fixtures.NotesTests.review

    def test_open_backup_folder_is_refused_at_preview_and_copy_still_works(self):
        self.app._note_backup_root.chmod(0o755)
        before = tx.snapshot(self.source)
        with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_BACKUP_PERMISSIONS_REQUIRED'):
            self.plan(RULES)
        self.assertEqual(tx.snapshot(self.source), before)
        self.assertEqual(self.plan(RULES, save_mode='copy')['save_mode'], 'copy')
        # Without a backup the work folder sits in the app's own state: the permission rule does not apply.
        self.assertEqual(self.plan(RULES, create_backup=False)['save_mode'], 'replace')

    def test_other_disk_is_named_before_anything_is_staged(self):
        real = type(self.source).stat
        def stat(path, *a, **k):
            info = real(path, *a, **k)
            return os.stat_result((*info[:2], info.st_dev + 1, *info[3:])) if path == self.source else info
        with patch.object(type(self.source), 'stat', stat):
            self.assertEqual(tx.backup_issue(self.app, self.source), 'BACKUP_VOLUME_MISMATCH')
        self.assertIsNone(tx.backup_issue(self.app, self.source))

    def test_stop_before_the_replacement_journal_reports_originals_untouched(self):
        before = tx.snapshot(self.source)
        plan = self.plan(RULES)
        self.app._note_backup_root.chmod(0o755)  # changed after the preview: the apply step refuses
        result = self.start(plan)
        self.assertEqual((result['state'], result['error'], result['originals_touched']), ('failed', 'NOTE_OPERATIONS_BACKUP_PERMISSIONS_REQUIRED', False))
        self.assertEqual(tx.snapshot(self.source), before)
        self.app._note_backup_root.chmod(0o700)
        done = self.start(self.plan(RULES))
        self.assertEqual((done['state'], done['originals_touched']), ('completed', True))
