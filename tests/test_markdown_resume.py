"""Interrupted MD/masking jobs resume in place, with real synthetic files and SQLite."""
from pathlib import Path
import tempfile,time,unittest
from unittest.mock import patch
from omniforge import markdown_batch as mb
from test_md_original_server_guard import older_build_original_apply

class MarkdownResumeTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(tempfile.mkdtemp(prefix='omniforge-md-resume-')).resolve()
        self.source=self.root/'input';self.source.mkdir()
        for i in range(4):(self.source/f'{i}.md').write_text('alpha example\n')
        self.manager=mb.BatchWorkspace(self.root/'state')
        self.addCleanup(lambda:self.manager.close())
    def wait(self,key):
        for _ in range(1000):
            value=self.manager.status(key)
            thread=self.manager.threads.get(key)
            if not thread or not thread.is_alive():return self.manager.status(key)
            time.sleep(.005)
        self.fail('worker did not finish')
    def preview(self):
        scope=self.manager.open(str(self.source),True)
        value=self.manager.preview(scope['id'],{'all':True},[{'mode':'literal','operation':'replace','query':'alpha','replacement':'beta'}])
        return self.wait(value['id'])
    def test_preview_resume_keeps_job_and_checked_matches(self):
        real=mb._blocks;calls=[]
        def interrupt(*args,**kwargs):
            yield from real(*args,**kwargs)
            calls.append(1)
            if len(calls)==1:
                for event in self.manager.events.values():event.set()
        with patch.object(mb,'_blocks',side_effect=interrupt):first=self.preview()
        self.assertEqual(first['state'],'cancelled');self.assertEqual(first['checked_documents'],1)
        prior=self.manager.matches(first['id'])['items']
        resumed=self.manager.resume(first['id']);final=self.wait(resumed['id'])
        self.assertEqual(final['id'],first['id']);self.assertEqual(final['state'],'preview_ready')
        self.assertEqual(final['checked_documents'],4);self.assertEqual(final['total_matches'],4)
        self.assertEqual(self.manager.matches(first['id'])['items'][0]['id'],prior[0]['id'])
    def test_apply_modes_resume_without_rewriting_committed_documents(self):
        for mode in ('copy','original','zip',None):
            with self.subTest(mode=mode):
                # A new scope per mode keeps original-mode changes independent.
                for i in range(4):(self.source/f'{i}.md').write_text('alpha example\n')
                preview=self.preview();real=self.manager._record_artifact;seen=[]
                def interrupt(export,target,name,kind,document='',expected_sha=None):
                    result=real(export,target,name,kind,document,expected_sha)
                    if kind=='document' and not seen:
                        seen.append((Path(target)/name,(Path(target)/name).stat().st_mtime_ns))
                        self.manager.events[preview['id']].set()
                    return result
                with patch.object(self.manager,'_record_artifact',side_effect=interrupt):
                    # Direct 'original' apply is refused now; only jobs an older build started remain to resume.
                    if mode=='original':older_build_original_apply(self.manager,preview['id'],'-original')
                    else:self.manager.apply(preview['id'],preview['fingerprint'],save_mode=mode,suffix='-'+(mode or 'legacy'))
                    stopped=self.wait(preview['id'])
                self.assertEqual(stopped['state'],'cancelled');self.assertEqual(stopped['saved_documents'],1)
                self.manager.resume(preview['id']);final=self.wait(preview['id'])
                self.assertEqual(final['state'],'completed',final.get('error'));self.assertEqual(final['saved_documents'],4)
                self.assertEqual(final['export_id'],stopped['export_id']);self.assertEqual(seen[0][0].stat().st_mtime_ns,seen[0][1])

    def stopped_apply(self,mode='copy',include_assets=True,protect_syntax=True):
        preview=self.preview();real=self.manager._record_artifact;seen=[]
        def interrupt(export,target,name,kind,document='',expected_sha=None):
            result=real(export,target,name,kind,document,expected_sha)
            if kind=='document' and not seen:
                seen.append(Path(target)/name)
                self.manager.cancel(preview['id'])
            return result
        with patch.object(self.manager,'_record_artifact',side_effect=interrupt):
            if mode=='original':older_build_original_apply(self.manager,preview['id'],'-resume')
            else:self.manager.apply(preview['id'],preview['fingerprint'],save_mode=mode,suffix='-resume',include_assets=include_assets)
            stopped=self.wait(preview['id'])
        self.assertEqual(stopped['state'],'cancelled');return stopped,seen[0]

    def test_restart_resumes_same_original_job_and_export(self):
        stopped,output=self.stopped_apply('original');stamp=output.stat().st_mtime_ns
        self.manager.close();self.manager=mb.BatchWorkspace(self.root/'state')
        self.assertTrue(self.manager.status(stopped['id'])['resume_allowed'])
        self.manager.resume(stopped['id']);result=self.wait(stopped['id'])
        self.assertEqual(result['state'],'completed',result['error']);self.assertEqual(result['export_id'],stopped['export_id'])
        self.assertEqual(output.stat().st_mtime_ns,stamp)

    def test_edited_output_and_remaining_source_are_never_overwritten(self):
        stopped,output=self.stopped_apply();output.write_text('User modified output.\n');stamp=output.stat().st_mtime_ns
        self.manager.resume(stopped['id']);result=self.wait(stopped['id'])
        self.assertEqual(result['state'],'stale');self.assertEqual(output.read_text(),'User modified output.\n');self.assertEqual(output.stat().st_mtime_ns,stamp)
        self.assertFalse(result['resume_allowed'])
        # Independent source tree to avoid the intentionally stale generated output.
        other=self.root/'other';other.mkdir()
        for i in range(4):(other/f'{i}.md').write_text('alpha example\n')
        self.source=other;stopped,output=self.stopped_apply()
        changed=next(p for p in other.glob('*.md') if not p.name.endswith('-resume.md') and p.stem!=output.stem.removesuffix('-resume'))
        changed.write_text('User modified input.\n');stamp=changed.stat().st_mtime_ns
        self.manager.resume(stopped['id']);result=self.wait(stopped['id'])
        self.assertEqual(result['state'],'stale');self.assertEqual(changed.read_text(),'User modified input.\n');self.assertEqual(changed.stat().st_mtime_ns,stamp)

    def test_zip_resumes_document_then_attachment_with_same_export(self):
        for p in self.source.glob('*.md'):p.write_text('alpha\n![image](photo.bin)\n')
        (self.source/'photo.bin').write_bytes(b'synthetic asset')
        stopped,output=self.stopped_apply('zip');self.manager.resume(stopped['id']);final=self.wait(stopped['id'])
        self.assertEqual(final['state'],'completed',final['error']);self.assertEqual(final['assets_copied'],1)
        self.assertEqual((Path(final['path'])/'photo.bin').read_bytes(),b'synthetic asset')
        self.assertTrue(self.manager.export_file(final['export_id']).is_file())

    def test_options_and_excluded_matches_survive_resume(self):
        preview=self.preview();match=self.manager.matches(preview['id'])['items'][0]
        self.manager.exclude(preview['id'],[match['id']],True)
        preview=self.manager.status(preview['id']);real=self.manager._record_artifact;once=[]
        def interrupt(*args,**kwargs):
            result=real(*args,**kwargs)
            if args[3]=='document' and not once:once.append(1);self.manager.cancel(preview['id'])
            return result
        with patch.object(self.manager,'_record_artifact',side_effect=interrupt):
            self.manager.apply(preview['id'],preview['fingerprint'],save_mode='copy',suffix='-kept',include_assets=False)
            self.wait(preview['id'])
        self.manager.resume(preview['id']);final=self.wait(preview['id'])
        self.assertEqual(final['state'],'completed',final['error']);self.assertEqual(final['saved_documents'],3)
        self.assertEqual(final['excluded_matches'],1);self.assertEqual(final['suffix'],'-kept')
        self.assertFalse(__import__('json').loads(self.manager._job(final['id'])['apply_args'])['include_assets'])

    def test_live_worker_resume_rejected_and_terminal_cancel_rejected(self):
        import threading
        entered=threading.Event();release=threading.Event();real=mb._blocks
        def blocked(*args,**kwargs):
            entered.set();release.wait(5);yield from real(*args,**kwargs)
        scope=self.manager.open(str(self.source),True)
        with patch.object(mb,'_blocks',side_effect=blocked):
            job=self.manager.preview(scope['id'],{'all':True},[{'mode':'literal','operation':'replace','query':'alpha','replacement':'beta'}])
            self.assertTrue(entered.wait(2))
            with self.assertRaisesRegex(ValueError,'WORKER_ACTIVE'):self.manager.resume(job['id'])
            release.set();self.wait(job['id'])
        with self.assertRaisesRegex(ValueError,'WORKER_NOT_ACTIVE'):self.manager.cancel(job['id'])

    def test_old_schema_cancelled_preview_migrates_without_changing_old_columns(self):
        real=mb._blocks;seen=[]
        def stop(*args,**kwargs):
            yield from real(*args,**kwargs)
            if not seen:
                seen.append(True)
                for event in self.manager.events.values():event.set()
        with patch.object(mb,'_blocks',side_effect=stop):job=self.preview()
        self.assertEqual(job['state'],'cancelled');self.manager.close()
        with self.manager._db() as db:
            for column in ('resume_phase','apply_args','cancel_requested'):db.execute('ALTER TABLE jobs DROP COLUMN '+column)
            before=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job['id'],)).fetchone())
        self.manager=mb.BatchWorkspace(self.root/'state')
        after=dict(self.manager._job(job['id']))
        self.assertEqual({k:after[k] for k in before},before)
        self.assertTrue(self.manager.status(job['id'])['resume_allowed'])
        self.manager.resume(job['id']);self.assertEqual(self.wait(job['id'])['state'],'preview_ready')

    def test_output_budget_is_cumulative_for_documents_and_assets(self):
        for i in range(4):(self.source/f'{i}.md').write_text('alpha '+'x'*2994)
        job=self.preview();self.manager.max_output_bytes=5000
        self.manager.apply(job['id'],job['fingerprint'])
        result=self.wait(job['id'])
        self.assertIn('OUTPUT_DISK_BUDGET',result['error']);self.assertEqual(result['saved_documents'],1)
        self.assertLessEqual(self.manager._output_size(result['export_id']),5000)
        self.manager.max_output_bytes=None
        other=self.root/'asset-budget';other.mkdir();self.source=other
        (other/'0.md').write_text('alpha ![asset](a.bin)\n');(other/'a.bin').write_bytes(b'x'*1000)
        job=self.preview();self.manager.max_output_bytes=500
        self.manager.apply(job['id'],job['fingerprint'],save_mode='zip',suffix='-budget')
        result=self.wait(job['id'])
        self.assertIn('OUTPUT_DISK_BUDGET',result['error']);self.assertFalse((Path(self.manager._job(job['id'])['output'])/'a.bin').exists())

    def test_accepted_cancel_wins_terminal_success(self):
        job=self.preview();key=job['id']
        with self.manager._db() as db:db.execute("UPDATE jobs SET state='applying' WHERE id=?",(key,))
        self.manager.cancel(key)
        self.manager._set(key,'completed')
        self.assertEqual(self.manager.status(key)['state'],'cancelled')
