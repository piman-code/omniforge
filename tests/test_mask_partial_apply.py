"""Stopped mask scans can save reviewed copies without consuming scan resume."""
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import test_note_operations as fixtures
from omniforge import markdown_batch as mb


class PartialMaskApplyTests(unittest.TestCase):
    setUp = fixtures.NotesTests.setUp
    tearDown = fixtures.NotesTests.tearDown
    write = fixtures.NotesTests.write
    pins = fixtures.NotesTests.pins
    call = fixtures.NotesTests.call
    review = fixtures.NotesTests.review
    apply = fixtures.NotesTests.apply

    def wait(self, key):
        manager = self.app.markdown_batch
        for _ in range(1000):
            thread = manager.threads.get(key)
            if not thread or not thread.is_alive(): return manager.status(key)
            time.sleep(.005)
        self.fail('worker stalled')

    def stopped(self, rules=None, text=None):
        for i in range(3):
            self.write(f'홍길동 자료/{i}.md', text or '앞 문장 홍길동 뒤 문장\n![사진](pic.png)\n')
        self.write('홍길동 자료/pic.png', b'synthetic image')
        manager = self.app.markdown_batch
        scope = manager.open(str(self.source), True)
        real = mb._blocks
        seen = []
        def stop(*args, **kwargs):
            yield from real(*args, **kwargs)
            if not seen:
                seen.append(True)
                for event in manager.events.values(): event.set()
        with patch.object(mb, '_blocks', side_effect=stop):
            value = manager.preview(scope['id'], {'all': True}, rules or [{'mode':'mask','pattern_kind':'literal','needle':'홍길동','mask_style':'middle'}])
            value = self.wait(value['id'])
        self.assertEqual(value['state'], 'cancelled')
        self.assertEqual(value['checked_documents'], 1)
        self.assertTrue(value['partial_preview_available'])
        return value

    def plan(self, job, **extra):
        args = dict(job_id=job['id'], include_body=True, include_filenames=False,
                    include_folders=False, save_mode='copy', ack_partial=True)
        args.update(extra)
        return self.call('rename-preview', **args)

    def test_partial_copy_then_resume_preserves_source_links_and_selection(self):
        job = self.stopped(); manager = self.app.markdown_batch; before = self.pins()
        match = manager.matches(job['id'])['items'][0]
        manager.exclude(job['id'], [match['id']], True)
        self.assertEqual(manager.status(job['id'])['included_matches'], 0)
        manager.exclude(job['id'], [match['id']], False)
        job = manager.status(job['id']); fp = job['fingerprint']
        plan = self.plan(job, include_folders=True)
        self.assertEqual(plan['coverage']['analyzed_documents'], 1)
        self.assertEqual(plan['coverage']['skipped_documents'], 2)
        ids, review = self.review(plan); result = self.apply(plan, ids, review)
        target = Path(result['output_root'])
        checked = next(dict(row) for row in manager._iter_docs(job['id']) if row['state']=='checked')
        for row in manager._iter_docs(job['id']):
            output = target / row['name'].replace('홍길동 자료/', '홍○동 자료/')
            text = output.read_text()
            self.assertEqual(text, ('앞 문장 홍○동 뒤 문장\n![사진](pic.png)\n' if row['id']==checked['id'] else '앞 문장 홍길동 뒤 문장\n![사진](pic.png)\n'))
        self.assertEqual((target/'홍○동 자료/pic.png').read_bytes(), b'synthetic image')
        self.assertEqual(self.pins(), before)
        paused = manager.status(job['id'])
        self.assertTrue(paused['resume_allowed']); self.assertEqual(paused['resume_phase'], 'preview')
        self.assertEqual(paused['fingerprint'], fp)
        manager.resume(job['id']); final = self.wait(job['id'])
        self.assertEqual(final['state'], 'preview_ready'); self.assertEqual(final['checked_documents'], 3)
        self.assertEqual(self.pins(), before)

    def test_requires_ack_and_copy_and_rejects_stale_selection_or_resumed_parent(self):
        job = self.stopped(); manager = self.app.markdown_batch
        with self.assertRaisesRegex(ValueError, 'PARTIAL_ACK_REQUIRED'): self.plan(job, ack_partial=False)
        self.assertTrue(self.plan(job, save_mode='replace')['candidates'])
        plan = self.plan(job)
        match = manager.matches(job['id'])['items'][0]
        manager.exclude(job['id'], [match['id']], True)
        with self.assertRaisesRegex(ValueError, 'PREVIEW_STALE'): self.review(plan)
        manager.exclude(job['id'], [match['id']], False)
        plan = self.plan(job)
        manager.resume(job['id']); self.wait(job['id'])
        with self.assertRaisesRegex(ValueError, 'PREVIEW_STALE'): self.review(plan)

    def test_restart_and_legacy_empty_fingerprint_remain_reviewable(self):
        job = self.stopped(); manager = self.app.markdown_batch
        self.assertTrue(job['fingerprint'])
        self.assertEqual(manager._job(job['id'])['fingerprint'], '')
        manager.close(); self.app.markdown_batch = mb.BatchWorkspace(manager.root, forbidden_outputs=[self.app.root])
        current = self.app.markdown_batch.status(job['id'])
        self.assertTrue(current['partial_preview_available']); self.assertEqual(current['fingerprint'], job['fingerprint'])
        self.assertTrue(self.plan(current)['candidates'])

    def test_active_apply_phase_and_unchecked_jobs_remain_blocked(self):
        job = self.stopped(); manager = self.app.markdown_batch
        class Alive:
            def is_alive(self): return True
        manager.threads[job['id']] = Alive()
        try:
            self.assertFalse(manager.status(job['id'])['partial_preview_available'])
            with self.assertRaisesRegex(ValueError, 'PREVIEW_NOT_READY'): self.plan(job)
            with self.assertRaisesRegex(ValueError, 'PREVIEW_NOT_READY'): manager.exclude(job['id'], [], True)
        finally: manager.threads.pop(job['id'])
        with manager._db() as db: db.execute("UPDATE jobs SET resume_phase='apply' WHERE id=?", (job['id'],))
        self.assertFalse(manager.status(job['id'])['partial_preview_available'])
        with self.assertRaisesRegex(ValueError, 'PREVIEW_NOT_READY'): self.plan(job)
        with manager._db() as db:
            db.execute("UPDATE jobs SET resume_phase='preview' WHERE id=?", (job['id'],))
            db.execute("UPDATE job_documents SET state='queued' WHERE job=?", (job['id'],))
        self.assertFalse(manager.status(job['id'])['partial_preview_available'])
        with self.assertRaisesRegex(ValueError, 'PREVIEW_NOT_READY'): self.plan(job)

    def replace(self, plan):
        self.app._note_backup_root=self.root/'synthetic-private-backups'
        self.app._note_backup_root.mkdir(mode=0o700,exist_ok=True)
        ids,review=self.review(plan)
        return self.call('apply',preview_id=plan['preview_id'],fingerprint=plan['fingerprint'],selected_ids=ids,
                         selection_fingerprint=review['selection_fingerprint'],confirm_references=True,confirm_replace=True)

    def test_partial_original_then_resume_paths_and_exclusions(self):
        job=self.stopped();manager=self.app.markdown_batch;before=self.pins()
        checked=next(dict(d) for d in manager._iter_docs(job['id']) if d['state']=='checked')
        plan=self.plan(job,include_folders=True,save_mode='replace')
        result=self.replace(plan)
        self.assertTrue(result['original_backed_up'])
        self.assertEqual((Path(result['backup']['path'])/checked['name']).read_text(),'앞 문장 홍길동 뒤 문장\n![사진](pic.png)\n')
        current=manager.status(job['id']);self.assertTrue(current['resume_allowed']);self.assertEqual(current['included_matches'],0)
        self.assertEqual(current['checked_documents'],1)
        for doc in manager._iter_docs(job['id']):
            self.assertTrue(doc['name'].startswith('홍○동 자료/'))
            self.assertIn('홍○동' if doc['id']==checked['id'] else '홍길동',(self.source/doc['name']).read_text())
        manager.resume(job['id']);final=self.wait(job['id'])
        self.assertEqual(final['state'],'preview_ready',final['error']);self.assertEqual(final['included_matches'],2)

    def test_partial_original_rollback_restores_scan_and_source(self):
        job=self.stopped();before=self.pins();manager=self.app.markdown_batch
        prior=manager.matches(job['id'])['items'];plan=self.plan(job,include_folders=True,save_mode='replace');self.replace(plan)
        result=self.call('recover',preview_id=plan['preview_id'],recovery_action='rollback',confirm=True)
        self.assertEqual(result['state'],'rolled_back');self.assertEqual(self.pins(),before)
        self.assertEqual(manager.matches(job['id'])['items'],prior)
        manager.resume(job['id']);self.assertEqual(self.wait(job['id'])['state'],'preview_ready')

    def test_exact_edit_offsets_preserve_repeated_excluded_md_matches(self):
        # A deleted identical prefix must not relocate either excluded match.
        from omniforge import batch_note_reconcile as reconcile
        old=b'foo foo foo';rendered,ranges=reconcile.rendered_ranges(old,[{'start':0,'end':4,'replacement':''}])
        self.assertEqual(rendered,b'foo foo')
        self.assertEqual(reconcile.mapped(ranges,4,7),0)
        self.assertEqual(reconcile.mapped(ranges,8,11),4)

    def test_crash_after_tree_commit_reconciles_on_finish(self):
        from omniforge import batch_note_reconcile as reconcile
        job=self.stopped();plan=self.plan(job,include_folders=True,save_mode='replace')
        with patch.object(reconcile,'reconcile',side_effect=RuntimeError('synthetic after tree commit')):
            with self.assertRaisesRegex(RuntimeError,'synthetic'):self.replace(plan)
        self.assertFalse(self.app.markdown_batch.status(job['id'])['resume_allowed'])
        old=self.app.markdown_batch;old.close();self.app.markdown_batch=mb.BatchWorkspace(old.root,forbidden_outputs=[self.app.root])
        result=self.call('recover',preview_id=plan['preview_id'],recovery_action='finish',confirm=True)
        self.assertEqual(result['state'],'completed');self.assertTrue(self.app.markdown_batch.status(job['id'])['resume_allowed'])
        self.app.markdown_batch.resume(job['id']);self.assertEqual(self.wait(job['id'])['state'],'preview_ready')

    def test_md_partial_original_exclusions_survive_exact_offset_rebase(self):
        job=self.stopped([{'operation':'delete','query':'foo'}],'foo foo foo\n');manager=self.app.markdown_batch
        matches=manager.matches(job['id'])['items'];self.assertEqual(len(matches),3)
        manager.exclude(job['id'],[m['id'] for m in matches[1:]],True)
        plan=self.plan(job,save_mode='replace');self.replace(plan)
        remaining=manager.matches(job['id'])['items'];self.assertEqual(len(remaining),2)
        self.assertTrue(all(m['excluded'] for m in remaining))
        with manager._db() as db:positions=[r[0] for r in db.execute('SELECT start FROM matches WHERE job=? ORDER BY start',(job['id'],))]
        self.assertEqual(positions,[1,5])
        manager.resume(job['id']);final=self.wait(job['id']);self.assertEqual(final['state'],'preview_ready')
        self.assertEqual(final['excluded_matches'],2);self.assertEqual(final['included_matches'],6)

    def test_async_partial_replace_stop_keeps_parent_locked_until_resume(self):
        from omniforge import note_jobs
        job=self.stopped();manager=self.app.markdown_batch
        self.app._note_backup_root=self.root/'synthetic-private-backups';self.app._note_backup_root.mkdir(mode=0o700)
        plan=self.plan(job,include_folders=True,save_mode='replace');ids,review=self.review(plan)
        request=dict(preview_id=plan['preview_id'],fingerprint=plan['fingerprint'],selected_ids=ids,
                     selection_fingerprint=review['selection_fingerprint'],confirm_references=True,confirm_replace=True)
        real=note_jobs.completed_file;seen=[]
        def stop(path):
            real(path)
            if not seen:
                seen.append(path);self.call('cancel',preview_id=plan['preview_id']);note_jobs.checkpoint()
        def wait():
            for _ in range(1000):
                state=self.call('job-status',preview_id=plan['preview_id'])
                if not state['worker_active']:return state
                time.sleep(.005)
            self.fail('notes worker stalled')
        with patch.object(note_jobs,'completed_file',side_effect=stop):
            self.call('start-apply',**request);stopped=wait()
        self.assertEqual(stopped['state'],'cancelled',stopped)
        self.assertEqual(manager.status(job['id'])['resume_blocked_reason'],'MD_BATCH_NOTE_APPLY_PENDING')
        with self.assertRaisesRegex(ValueError,'NOTE_APPLY_PENDING'):manager.resume(job['id'])
        self.call('resume',preview_id=plan['preview_id']);self.assertEqual(wait()['state'],'completed')
        self.assertTrue(manager.status(job['id'])['resume_allowed'])
        manager.resume(job['id']);self.assertEqual(self.wait(job['id'])['state'],'preview_ready')

if __name__ == '__main__': unittest.main()
