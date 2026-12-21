"""Overlapping note requests: the one-at-a-time lock waits briefly, logs its holder and stays exclusive.

Reported 2026-10-23: [확인 멈추기] left a preview running on the device and the next
[적용하기] got NOTE_OPERATIONS_BUSY at once (reproduced in .local-runs/mask-busy-race).
"""
import contextlib,io,json,threading,time
from unittest.mock import patch
import test_note_paths as fixtures
from omniforge import note_lock,note_operations as notes

RULES=[{'mode':'mask','pattern_kind':'literal','needle':'홍길동','mask_style':'middle'}]

class NoteLockBusyTests(fixtures.PathTests):
    # Reuse the synthetic note fixtures only; their own tests run in their own files.
    locals().update({k:None for k in dir(fixtures.PathTests) if k.startswith('test')})
    def masked(self,job):
        return self.call('rename-preview',job_id=job,include_body=True,include_filenames=True,include_folders=True,save_mode='replace')
    def held_in(self,target,name,entered,release):
        """Run `target` on a thread that blocks inside unmasked_files until `release`, like a slow preview or read."""
        real=notes.unmasked_files;result={}
        def slow(*a,**kw):
            if threading.current_thread().name==name:entered.set();release.wait(10)
            return real(*a,**kw)
        def run():
            try:result['value']=target()
            except Exception as exc:result['error']=exc
        thread=threading.Thread(target=run,name=name);return slow,thread,result

    def test_preview_after_a_stopped_preview_waits_instead_of_busy(self):
        # The screen stopped waiting for a preview; the device still runs it when the next click arrives.
        self.data();job=self.batch(RULES);entered=threading.Event();release=threading.Event()
        slow,thread,first=self.held_in(lambda:self.masked(job),'stopped-preview',entered,release)
        with patch.object(notes,'unmasked_files',side_effect=slow):
            thread.start();self.assertTrue(entered.wait(5))
            threading.Timer(.4,release.set).start()
            second=self.masked(job)
            thread.join(10)
        self.assertNotIn('error',first);self.assertTrue(second['candidates'])
        self.assertIsNone(getattr(self.app,'note_operations_holder',None))

    def test_two_changing_operations_never_run_together(self):
        running=[0];peak=[0];guard=threading.Lock();errors=[]
        def recover(app,body):
            with guard:running[0]+=1;peak[0]=max(peak[0],running[0])
            time.sleep(.15)
            with guard:running[0]-=1
            return {'state':'rolled_back'}
        def call():
            try:self.call('recover',preview_id='0'*32)
            except Exception as exc:errors.append(exc)
        with patch.object(notes,'recover_tree',side_effect=recover):
            threads=[threading.Thread(target=call) for _ in range(4)]
            for t in threads:t.start()
            for t in threads:t.join(10)
        self.assertEqual(errors,[]);self.assertEqual(peak[0],1)

    def test_busy_after_wait_logs_holder_without_private_text(self):
        self.data();note_lock.acquire(self.app,'notes/start-apply',wait=0);log=io.StringIO()
        try:
            with patch.object(note_lock,'WAIT',.2),contextlib.redirect_stderr(log),self.assertRaisesRegex(ValueError,'NOTE_OPERATIONS_BUSY'):
                self.call('rename-preview',job_id=self.batch(RULES),include_body=True,include_filenames=True,include_folders=True,save_mode='replace')
            # A worker holding the lock longer than the wait still keeps every other note request out.
            with patch.object(note_lock,'WAIT',0),contextlib.redirect_stderr(io.StringIO()),self.assertRaisesRegex(ValueError,'NOTE_OPERATIONS_BUSY'):
                self.call('recover',preview_id='0'*32)
        finally:note_lock.release(self.app)
        record=json.loads(log.getvalue().strip().splitlines()[-1])
        self.assertEqual((record['event'],record['requested'],record['holder']),('note_operations_busy','notes/rename-preview','notes/start-apply'))
        self.assertGreaterEqual(record['waited_seconds'],.2);self.assertIn('holder_started_at',record);self.assertIn('held_seconds',record)
        self.assertNotIn(str(self.root),log.getvalue());self.assertNotIn('홍',log.getvalue())
        self.assertEqual(note_lock._label('../홍길동/x'),'other')

    def test_apply_proceeds_while_the_attachment_count_still_reads(self):
        # The step card's attachment count reads every note; it no longer holds the note lock.
        self.data();job=self.batch(RULES);p=self.masked(job);entered=threading.Event();release=threading.Event()
        slow,thread,read=self.held_in(lambda:self.call('attachment-check',job_id=job),'attachment-count',entered,release)
        try:
            with patch.object(notes,'unmasked_files',side_effect=slow):
                thread.start();self.assertTrue(entered.wait(5))
                with patch.object(note_lock,'WAIT',0):done=self.apply_path(p)
        finally:release.set();thread.join(10)
        self.assertEqual(done['state'],'completed',done);self.assertTrue((self.source/'홍○동 수업/홍○동 안내.md').exists())
        self.assertNotIn('error',read)

    def test_start_apply_waits_for_a_short_record_read(self):
        self.data();p=self.masked(self.batch(RULES));ids,r=self.review(p)
        body=dict(preview_id=p['preview_id'],fingerprint=p['fingerprint'],selected_ids=ids,selection_fingerprint=r['selection_fingerprint'],confirm_references=True,confirm_replace=True)
        note_lock.acquire(self.app,'notes/recovery-list',wait=0);threading.Timer(.3,note_lock.release,args=(self.app,)).start()
        self.call('start-apply',**body)
        for _ in range(2000):
            value=self.call('job-status',preview_id=p['preview_id'])
            if not value['worker_active']:break
            time.sleep(.005)
        self.assertEqual(value['state'],'completed',value)
        self.assertTrue(self.app.note_operations_lock.acquire(blocking=False));self.app.note_operations_lock.release()


if __name__=='__main__':
    import unittest;unittest.main()
