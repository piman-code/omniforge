"""/api/markdown-batch/apply no longer edits originals directly; only the reviewed notes transaction may.

Synthetic folders and SQLite only. Jobs an older build already started in 'original' still resume.
"""
from pathlib import Path
import tempfile,time,unittest
from unittest.mock import patch
from omniforge import markdown_batch as mb
from omniforge.markdown_privacy import PrivacyError


def older_build_original_apply(manager, job_id, suffix=''):
    """Start an 'original' apply the way builds before the guard did, to test resume of such jobs."""
    with manager.lock:
        manager._set(job_id,'validating')
        with manager._db() as db:
            db.execute("UPDATE jobs SET save_mode='original',suffix=?,resume_phase='apply',apply_args=?,cancel_requested=0 WHERE id=?",
                       (suffix,mb._json({'output_root':'','include_assets':True,'save_mode':'original','suffix':suffix}),job_id))
        manager._start(job_id,manager._apply_explicit,'original',suffix,True)


class OriginalServerGuardTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(tempfile.mkdtemp(prefix='omniforge-md-original-guard-')).resolve()
        self.source=self.root/'input';self.source.mkdir()
        for i in range(3):(self.source/f'{i}.md').write_text('alpha example\n')
        self.manager=mb.BatchWorkspace(self.root/'state')
        self.addCleanup(lambda:self.manager.close())

    def wait(self,key):
        for _ in range(1000):
            thread=self.manager.threads.get(key)
            if not thread or not thread.is_alive():return self.manager.status(key)
            time.sleep(.005)
        self.fail('worker did not finish')

    def preview(self):
        scope=self.manager.open(str(self.source),True)
        value=self.manager.preview(scope['id'],{'all':True},[{'mode':'literal','operation':'replace','query':'alpha','replacement':'beta'}])
        return self.wait(value['id'])

    def snapshot(self):
        return {p.relative_to(self.source).as_posix():p.read_bytes() for p in self.source.rglob('*') if p.is_file()}

    def test_original_and_replace_are_refused_without_touching_sources(self):
        job=self.preview();before=self.snapshot()
        for mode in ('original','replace'):
            with self.subTest(mode=mode):
                with self.assertRaises(PrivacyError) as raised:
                    self.manager.dispatch('apply',dict(job_id=job['id'],fingerprint=job['fingerprint'],save_mode=mode,suffix='-x'))
                self.assertEqual(str(raised.exception.args[0]),'MD_BATCH_ORIGINAL_REQUIRES_REVIEW')
                after=self.manager.status(job['id'])
                self.assertEqual(after['state'],'preview_ready');self.assertEqual(after['fingerprint'],job['fingerprint'])
        self.assertEqual(self.snapshot(),before)
        self.assertFalse(list(self.root.rglob('*.original')))

    def test_copy_and_legacy_paths_still_apply(self):
        job=self.preview();self.manager.apply(job['id'],job['fingerprint'],save_mode='copy',suffix='-copy')
        done=self.wait(job['id']);self.assertEqual(done['state'],'completed',done.get('error'))
        self.assertEqual((self.source/'0.md').read_text(),'alpha example\n');self.assertEqual((self.source/'0-copy.md').read_text(),'beta example\n')
        self.source=self.root/'legacy';self.source.mkdir();(self.source/'a.md').write_text('alpha\n')
        job=self.preview();self.manager.apply(job['id'],job['fingerprint'])
        done=self.wait(job['id']);self.assertEqual(done['state'],'completed',done.get('error'))
        self.assertEqual((self.source/'a.md').read_text(),'alpha\n');self.assertEqual(done['save_mode'],'legacy')

    def test_interrupted_original_job_from_older_build_still_resumes(self):
        job=self.preview();real=self.manager._record_artifact;seen=[]
        def interrupt(export,target,name,kind,document='',expected_sha=None):
            result=real(export,target,name,kind,document,expected_sha)
            if kind=='document' and not seen:seen.append(name);self.manager.cancel(job['id'])
            return result
        with patch.object(self.manager,'_record_artifact',side_effect=interrupt):
            older_build_original_apply(self.manager,job['id']);stopped=self.wait(job['id'])
        self.assertEqual(stopped['state'],'cancelled');self.assertTrue(stopped['resume_allowed'])
        self.manager.close();self.manager=mb.BatchWorkspace(self.root/'state')
        self.manager.resume(job['id']);final=self.wait(job['id'])
        self.assertEqual(final['state'],'completed',final.get('error'));self.assertEqual(final['saved_documents'],3)
        self.assertEqual({p.read_text() for p in self.source.glob('*.md')},{'beta example\n'})


if __name__=='__main__':unittest.main()
