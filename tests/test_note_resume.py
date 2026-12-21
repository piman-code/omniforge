"""Real synthetic path apply checkpoints, persisted cancel/resume and shutdown."""
import json,time,threading
from pathlib import Path
from unittest.mock import patch
import test_note_paths as fixtures
from omniforge import note_jobs as jobs,note_path_transaction as tx

class NoteResumeTests(fixtures.PathTests):
    def request(self,p):
        ids,r=self.review(p)
        return dict(preview_id=p['preview_id'],fingerprint=p['fingerprint'],selected_ids=ids,selection_fingerprint=r['selection_fingerprint'],confirm_references=True,
                    **({'confirm_replace':True} if p['save_mode']=='replace' else {'output_root':str(self.output)}))
    def wait_job(self,key):
        for _ in range(1000):
            value=self.call('job-status',preview_id=key)
            if not value['worker_active']:return value
            time.sleep(.005)
        self.fail('worker stalled')
    def stop_after_one(self,body):
        real=jobs.completed_file;seen=[]
        def stop(path):
            real(path)
            if not seen:
                seen.append((Path(path),Path(path).stat().st_mtime_ns))
                self.call('cancel',preview_id=body['preview_id'])
                jobs.checkpoint()
        with patch.object(jobs,'completed_file',side_effect=stop):
            self.call('start-apply',**body);result=self.wait_job(body['preview_id'])
        self.assertEqual(result['state'],'cancelled',result)
        return result,seen[0]
    def test_async_copy_resume_same_stage_and_source_preserved(self):
        self.data();before=tx.snapshot(self.source);p=self.path_preview(mode='copy');body=self.request(p)
        stopped,(file,stamp)=self.stop_after_one(body)
        self.assertEqual(stopped['processed'],1);self.assertTrue(stopped['resume_allowed'])
        stage=Path(tx.read_json(self.app.root/'note-operations'/p['preview_id'],'copy-stage.json')['stage']);relative=file.relative_to(stage)
        self.call('resume',preview_id=p['preview_id']);result=self.wait_job(p['preview_id'])
        self.assertEqual(result['state'],'completed',result);self.assertEqual(tx.snapshot(self.source),before)
        target=Path(result['result']['output_root'])
        self.assertTrue((target/'홍○동 수업/홍○동 안내.md').exists());self.assertEqual((target/relative).stat().st_mtime_ns,stamp)
        self.assertEqual(len(list(self.output.glob('노트-사본-*'))),1)
    def test_async_replace_restart_resume_preserves_backup(self):
        self.data();before=tx.snapshot(self.source);p=self.path_preview();body=self.request(p)
        stopped,(file,stamp)=self.stop_after_one(body)
        self.assertEqual(tx.snapshot(self.source),before)
        # Simulated process runtime loss, persisted SQLite and staging survive.
        previous=self.app;self.app=object.__new__(type(previous));self.app.__dict__.update(previous.__dict__)
        self.app.lock=threading.RLock();self.app.note_operations_lock=threading.Lock();self.app.note_job_threads={}
        listed=self.call('jobs')['jobs'];self.assertTrue(listed[0]['resume_allowed'])
        self.call('resume',preview_id=p['preview_id']);result=self.wait_job(p['preview_id'])
        self.assertEqual(result['state'],'completed',result)
        self.assertEqual(tx.snapshot(Path(result['result']['backup']['path'])),before)
        self.assertEqual(len([x for x in self.app._note_backup_root.iterdir() if x.is_dir()]),1)
    def test_changed_staged_file_blocks_resume_without_overwrite(self):
        self.data();p=self.path_preview(mode='copy');body=self.request(p)
        _,(file,stamp)=self.stop_after_one(body);file.write_bytes(b'user change');changed=file.stat().st_mtime_ns
        self.call('resume',preview_id=p['preview_id']);result=self.wait_job(p['preview_id'])
        self.assertEqual(result['state'],'stale',result);self.assertEqual(file.read_bytes(),b'user change');self.assertEqual(file.stat().st_mtime_ns,changed)
    def test_changed_source_blocks_resume(self):
        self.data();p=self.path_preview(mode='copy');body=self.request(p);self.stop_after_one(body)
        self.write('안내.md','user changed')
        self.call('resume',preview_id=p['preview_id']);result=self.wait_job(p['preview_id'])
        self.assertEqual(result['state'],'stale',result);self.assertEqual((self.source/'안내.md').read_text(),'user changed')
    def test_legacy_filename_only_copy_resume(self):
        self.data();p=self.path_preview(mode='copy',folders=False);body=self.request(p)
        self.stop_after_one(body);self.call('resume',preview_id=p['preview_id']);result=self.wait_job(p['preview_id'])
        self.assertEqual(result['state'],'completed',result)
    def test_duplicate_start_and_resume_live_rejected(self):
        self.data();p=self.path_preview(mode='copy');body=self.request(p);entered=threading.Event();release=threading.Event();real=tx.file_bytes
        def block(*a,**kw):
            if jobs.current():entered.set();release.wait(5)
            return real(*a,**kw)
        with patch.object(tx,'file_bytes',side_effect=block):
            self.call('start-apply',**body);self.assertTrue(entered.wait(2))
            with self.assertRaisesRegex(ValueError,'JOB_ALREADY_EXISTS'):self.call('start-apply',**body)
            with self.assertRaisesRegex(ValueError,'RESUME_NOT_ALLOWED'):self.call('resume',preview_id=p['preview_id'])
            release.set();result=self.wait_job(p['preview_id'])
        self.assertEqual(result['state'],'completed',result)

    def test_commit_boundary_rejects_cancel_and_finishes(self):
        self.data();p=self.path_preview();body=self.request(p);real=tx.finish;seen=[]
        def committing(*args):
            value=self.call('job-status',preview_id=p['preview_id']);seen.append(value)
            self.assertFalse(value['cancel_allowed'])
            with self.assertRaisesRegex(ValueError,'COMMIT_IN_PROGRESS'):self.call('cancel',preview_id=p['preview_id'])
            return real(*args)
        with patch.object(tx,'finish',side_effect=committing):
            self.call('start-apply',**body);result=self.wait_job(p['preview_id'])
        self.assertTrue(seen);self.assertEqual(result['state'],'completed',result)

    def test_crash_after_receipt_revalidates_changed_output(self):
        self.data();p=self.path_preview(mode='copy');body=self.request(p)
        self.call('start-apply',**body);done=self.wait_job(p['preview_id']);self.assertEqual(done['state'],'completed',done)
        output=Path(done['result']['output_root'])/'홍○동 수업/홍○동 안내.md';output.write_text('user edit')
        jobs.update(self.app,p['preview_id'],state='running',phase='committing',result='null')
        self.app.note_job_threads={}
        self.assertEqual(self.call('job-status',preview_id=p['preview_id'])['state'],'interrupted')
        self.call('resume',preview_id=p['preview_id']);result=self.wait_job(p['preview_id'])
        self.assertEqual(result['state'],'stale',result);self.assertEqual(output.read_text(),'user edit')

    def test_shutdown_cancels_and_drains_staging_worker(self):
        self.data();p=self.path_preview(mode='copy');body=self.request(p);real=jobs.completed_file;entered=threading.Event();release=threading.Event()
        def pause(path):
            real(path);entered.set();release.wait(3)
        with patch.object(jobs,'completed_file',side_effect=pause):
            self.call('start-apply',**body);self.assertTrue(entered.wait(2))
            self.app.closing=True;release.set();jobs.close(self.app)
        result=jobs.status(self.app,p['preview_id']);self.assertFalse(result['worker_active']);self.assertEqual(result['state'],'cancelled',result)
        self.app.closing=False

    def test_staged_edit_after_checkpoint_is_not_published(self):
        self.data();p=self.path_preview(mode='copy');body=self.request(p);real=jobs.completed_file;seen=[]
        def tamper(path):
            real(path)
            if not seen:seen.append(path);Path(path).write_bytes(b'synthetic user edit after checkpoint')
        with patch.object(jobs,'completed_file',side_effect=tamper):
            self.call('start-apply',**body);result=self.wait_job(p['preview_id'])
        self.assertEqual(result['state'],'stale',result);self.assertEqual(list(self.output.glob('노트-사본-*')),[])
        self.assertEqual(Path(seen[0]).read_bytes(),b'synthetic user edit after checkpoint')
