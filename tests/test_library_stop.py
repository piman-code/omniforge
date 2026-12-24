"""Real scheduler/SQLite cancellation; mocked completion, no conversion quality claim."""
import inspect
from pathlib import Path
import tempfile
import unittest
import uuid
from contextlib import nullcontext
from unittest.mock import patch
from omniforge import library as lib, library_parallel as scheduler, batch

class LibraryStopTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(tempfile.mkdtemp(prefix='omniforge-stop-contract-')).resolve()
        (self.root/'.local-runs').mkdir()
        self.area=self.root/'.local-runs'/'test';inputs=self.area/'input';inputs.mkdir(parents=True)
        for n in range(5):(inputs/f'fixture-{n}.txt').write_text('Synthetic text.\n')
        boundary=patch.object(lib.core,'PROJECT',self.root);boundary.start();self.addCleanup(boundary.stop)
        self.manager=lib.Libraries(self.area/'state')
        registered=self.manager.register(str(inputs),str(self.area/'output'))
        self.library_id=registered['id'];self.scan=self.manager.scan(self.library_id)

    def run_case(self,case):
        selected=[self.manager.page(self.library_id)['documents'][0]['id']] if case=='selection' else None
        queue=self.manager.create_queue(self.library_id,self.scan['generation'],self.area/'state'/'queues',uuid.uuid4().hex,selected_ids=selected)
        original=scheduler._CancellationState.__call__;processed=[];accepted=[]
        start_token=None
        if case in ('startup','resume'):
            if case=='resume':
                with batch.connect(queue) as db:db.execute("UPDATE control SET state='cancelled',cancel_requested=1 WHERE id=1")
            start_token=lib.prepare_start(queue)
            if case=='startup':
                from omniforge.web import Application
                from types import SimpleNamespace
                import threading
                record={'done':False,'cancel':False,'action':'library'}
                app=SimpleNamespace(lock=threading.RLock(),workers={'key':record},queue=lambda _:queue,status=lambda _:self.manager.status(queue))
                Application.cancel(app,'key',{})
                accepted.append(record['cancel'])
        def prepare(manager,binding,queue,db,job,*args):
            if job['state']=='skipped':return None
            with db:db.execute("UPDATE jobs SET state='completed' WHERE id=?",(job['id'],))
            processed.append(job['id'])
            if case=='middle' and len(processed)==1:accepted.append(batch.request_cancel(queue)['cancel_requested'])
            return None
        def checkpoint(state):
            answer=original(state)
            caller=inspect.currentframe().f_back
            # Deterministically schedule request_cancel after the final false poll,
            # before the terminal UPDATE. This is a legitimate interleaving.
            if case=='terminal' and caller.f_code.co_name=='run' and caller.f_locals.get('exhausted') and not caller.f_locals.get('children') and not answer:
                accepted.append(batch.request_cancel(queue)['cancel_requested'])
            return answer
        with patch.object(scheduler._CancellationState,'__call__',checkpoint),patch.object(scheduler,'_prepare',side_effect=prepare),patch.object(scheduler,'_recover'),patch.object(lib,'owned_power',side_effect=lambda _:nullcontext({'synthetic':True})),patch.object(scheduler,'_isolated_native_inspections',side_effect=lambda *a,**k:nullcontext()):
            result=scheduler.run(queue,start_token=start_token)
        return queue,result,accepted

    def test_selected_exclusions_are_distinct_from_cancellation(self):
        queue,result,accepted=self.run_case('selection')
        self.assertEqual(result['state'],'finished');self.assertEqual(result['counts'],{'completed':1,'skipped':4})
        self.assertFalse(batch.request_cancel(queue)['cancel_requested'])

    def test_middle_cancel_keeps_remaining_waiting(self):
        queue,result,accepted=self.run_case('middle')
        self.assertEqual(accepted,[True]);self.assertEqual(result['state'],'cancelled')
        self.assertEqual(result['counts'],{'completed':1,'waiting':4})

    def test_accepted_cancel_between_final_poll_and_finish_wins(self):
        queue,result,accepted=self.run_case('terminal')
        self.assertEqual(accepted,[True]);self.assertEqual(result['state'],'cancelled')
        self.assertEqual(result['counts'],{'completed':5})

    def test_http_cancel_is_durable_before_supervisor_poll(self):
        from omniforge.web import Application
        from types import SimpleNamespace
        import threading
        queue=self.manager.create_queue(self.library_id,self.scan['generation'],self.area/'state'/'queues',uuid.uuid4().hex)
        with batch.connect(queue) as db:db.execute("UPDATE control SET state='running' WHERE id=1")
        record={'done':False,'cancel':False,'action':'library'}
        app=SimpleNamespace(lock=threading.RLock(),workers={'key':record},queue=lambda _:queue,status=lambda _:self.manager.status(queue))
        Application.cancel(app,'key',{})
        # No supervisor poll is allowed between the HTTP handler and this read.
        with batch.connect(queue) as db:self.assertEqual(db.execute('SELECT cancel_requested FROM control').fetchone()[0],1)
        self.assertTrue(record['cancel'])

    def test_startup_cancel_survives_worker_initialization(self):
        queue,result,accepted=self.run_case('startup')
        self.assertEqual(accepted,[True]);self.assertEqual(result['state'],'cancelled')
        self.assertEqual(result['counts'],{'waiting':5})

    def test_explicit_resume_clears_previous_cancellation(self):
        queue,result,accepted=self.run_case('resume')
        self.assertEqual(result['state'],'finished');self.assertEqual(result['counts'],{'completed':5})

    def test_terminal_and_protective_stop_reject_late_http_cancel(self):
        from omniforge.web import Application,Problem
        from types import SimpleNamespace
        import threading
        for state in ('finished','stopped','cancelled'):
            with self.subTest(state=state):
                queue=self.manager.create_queue(self.library_id,self.scan['generation'],self.area/'state'/'queues',uuid.uuid4().hex)
                with batch.connect(queue) as db:db.execute('UPDATE control SET state=? WHERE id=1',(state,))
                record={'done':False,'cancel':False,'action':'library'}
                app=SimpleNamespace(lock=threading.RLock(),workers={'key':record},queue=lambda _:queue,status=lambda _:self.manager.status(queue))
                with self.assertRaises(Problem):Application.cancel(app,'key',{})
                self.assertFalse(record['cancel']);self.assertEqual(self.manager.status(queue)['state'],state)
        with self.assertRaisesRegex(ValueError,'PROTECTIVE_STOP'):
            with batch.connect(queue) as db:db.execute("UPDATE control SET state='stopped' WHERE id=1")
            lib.prepare_start(queue)

    def test_stale_invocation_does_not_mark_new_owner_stopped(self):
        from omniforge import library_limits
        queue=self.manager.create_queue(self.library_id,self.scan['generation'],self.area/'state'/'queues',uuid.uuid4().hex)
        token=lib.prepare_start(queue)
        with batch.connect(queue) as db:before=tuple(db.execute('SELECT state,token,cancel_requested FROM control').fetchone())
        with patch.object(library_limits,'memory_budget',side_effect=lambda _:nullcontext()),patch.object(lib,'owned_power',side_effect=lambda _:nullcontext({'synthetic':True})),patch.object(scheduler,'_isolated_native_inspections',side_effect=lambda *a,**k:nullcontext()):
            with self.assertRaisesRegex(ValueError,'LIBRARY_START_OWNER_CHANGED'):lib.run_queue(queue,start_token='0'*32)
        with batch.connect(queue) as db:self.assertEqual(tuple(db.execute('SELECT state,token,cancel_requested FROM control').fetchone()),before)
        self.assertFalse((queue/'stops').exists())

    def test_start_command_record_failure_preserves_protective_stop(self):
        from omniforge.web import Application
        from types import SimpleNamespace
        import threading
        queue=self.manager.create_queue(self.library_id,self.scan['generation'],self.area/'state'/'queues',uuid.uuid4().hex)
        inactive=SimpleNamespace(is_active=lambda:False)
        app=SimpleNamespace(lock=threading.RLock(),closing=False,libraries=self.manager,workers={},quality_jobs=inactive,engine_tools=inactive,installations=inactive,engine_updates=SimpleNamespace(guard=lambda:None),queue=lambda _:queue,locked_elsewhere=lambda _:False)
        real_write=lib.core.write_new
        def fail_command(path,*args,**kwargs):
            if Path(path).name=='command.json':raise OSError('SYNTHETIC_COMMAND_RECORD_FAILURE')
            return real_write(path,*args,**kwargs)
        with patch.object(lib.core,'write_new',side_effect=fail_command):
            with self.assertRaisesRegex(OSError,'SYNTHETIC_COMMAND_RECORD_FAILURE'):Application.start_library(app,'key','run',{})
        self.assertEqual(self.manager.status(queue)['state'],'stopped');self.assertFalse(app.workers)
