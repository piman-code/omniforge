"""Independent synthetic process, lease, cancellation and shutdown contracts."""
import json,os,subprocess,sys,threading,time,unittest
from pathlib import Path
from unittest.mock import patch
import test_structure_jobs as fixtures
from omniforge import structure_jobs as s,note_operations as n

CHILD=r'''
import json,os,sys,time,threading
from pathlib import Path
from omniforge import structure_jobs as s
from omniforge.markdown_batch import BatchWorkspace
root=Path(sys.argv[1])
class App:
 def __init__(self):
  self.base=root;self.root=root/'state';self.root.mkdir(exist_ok=True);self.lock=threading.RLock();self.closing=False
  self.markdown_batch=BatchWorkspace(self.root/'markdown-batch',forbidden_outputs=[self.root])
 def _native_md_path(self,p,output=False):
  if not Path(p).is_relative_to(root):raise ValueError('SCOPE_REJECTED')
  return p
app=App()
if sys.argv[2]=='crash':
 original=s.check
 def cp(app,folder,phase=None,*args):
  original(app,folder,phase,*args)
  if phase=='reading' and any(p.is_file() and p.stat().st_size for p in (folder/'sources').rglob('*')):
   (root/'job-key').write_text(folder.name);os._exit(23)
 s.check=cp
 value=s.operation(app,'notes/structure-start',{'root':str(root/'input'),'skip_external_assets':True})
else:
 key=(root/'job-key').read_text();before=s.status(app,key)
 assert before['state']=='interrupted' and before['resume_allowed'],before
 value=s.operation(app,'notes/structure-resume',{'scan_job_id':key})
for _ in range(3000):
 value=s.status(app,value['scan_job_id'])
 if not value['worker_active']:break
 time.sleep(.01)
(root/'child-result.json').write_text(json.dumps(value))
s.close(app);app.markdown_batch.close()
'''

class StructureLifecycleTests(unittest.TestCase):
 setUp=fixtures.StructureJobsTests.setUp
 tearDown=fixtures.StructureJobsTests.tearDown
 wait=fixtures.StructureJobsTests.wait
 start=fixtures.StructureJobsTests.start
 fixture=fixtures.StructureJobsTests.fixture
 def command(self,script,*args):
  return [sys.executable,'-B','-c',script,*map(str,args)]
 def environment(self):
  return {**os.environ,'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':str(Path(s.__file__).parents[1])}
 def test_actual_process_crash_and_fresh_process_resume(self):
  self.app.markdown_batch.close();(self.source/'a.md').write_bytes(b'# Alone\n'+b'x'*(s.CHUNK*4))
  first=subprocess.run(self.command(CHILD,self.root,'crash'),env=self.environment(),cwd=self.root,capture_output=True,timeout=30)
  self.assertEqual(first.returncode,23,first.stderr)
  key=(self.root/'job-key').read_text();folder=s.folder_for(self.app,key);snapshot=folder/'sources/a.md';pin=(snapshot.stat().st_ino,snapshot.read_bytes())
  second=subprocess.run(self.command(CHILD,self.root,'resume'),env=self.environment(),cwd=self.root,capture_output=True,timeout=40)
  self.assertEqual(second.returncode,0,second.stderr);value=json.loads((self.root/'child-result.json').read_text());self.assertEqual(value['phase'],'ready',value.get('error'));self.assertEqual(value['result']['coverage']['analyzed_documents'],1)
  self.assertEqual(snapshot.stat().st_ino,pin[0]);self.assertTrue(snapshot.read_bytes().startswith(pin[1]));self.assertEqual(snapshot.read_bytes(),(self.source/'a.md').read_bytes())
 def test_external_process_lease_blocks_duplicate_launch(self):
  self.fixture(1);key=self.start();self.assertEqual(self.wait(key)['phase'],'ready');folder=s.folder_for(self.app,key)
  script="import fcntl,os,sys;f=os.open(sys.argv[1],os.O_RDWR);fcntl.flock(f,fcntl.LOCK_EX);print('locked',flush=True);sys.stdin.readline();os.close(f)"
  with subprocess.Popen(self.command(script,folder/'worker.lock'),env=self.environment(),stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) as process:
   try:
    self.assertEqual(process.stdout.readline().strip(),'locked');self.assertTrue(s.status(self.app,key)['worker_active'])
    with self.assertRaisesRegex(ValueError,'BUSY'):s.launch(self.app,key)
   finally:process.communicate('\n',timeout=10)
  self.assertFalse(s.status(self.app,key)['worker_active'])
 def test_cancel_accepted_during_read_then_resume(self):
  self.fixture(2);entered=threading.Event();release=threading.Event();original=s.check
  def blocked(app,folder,phase=None,*args):
   if phase=='reading' and not entered.is_set():entered.set();self.assertTrue(release.wait(10))
   return original(app,folder,phase,*args)
  with patch.object(s,'check',side_effect=blocked):
   key=self.start();self.assertTrue(entered.wait(10))
   try:
    status=s.operation(self.app,'notes/structure-cancel',{'scan_job_id':key});self.assertTrue(status['cancel_pending'])
   finally:release.set()
   value=self.wait(key);self.assertEqual(value['state'],'cancelled');self.assertTrue(value['resume_allowed'])
  s.operation(self.app,'notes/structure-resume',{'scan_job_id':key});self.assertEqual(self.wait(key)['phase'],'ready')
 def test_cancel_at_ready_boundary_cannot_become_success(self):
  self.fixture(1);original=s.finish_ready;accepted=[]
  def boundary(folder,total):
   accepted.append(s.operation(self.app,'notes/structure-cancel',{'scan_job_id':folder.name})['cancel_pending'])
   return original(folder,total)
  with patch.object(s,'finish_ready',side_effect=boundary):
   key=self.start();self.assertEqual(self.wait(key)['state'],'cancelled');self.assertEqual(accepted,[True])
  s.operation(self.app,'notes/structure-resume',{'scan_job_id':key});value=self.wait(key);self.assertEqual(value['phase'],'ready')
  with self.assertRaisesRegex(ValueError,'WORKER_NOT_ACTIVE'):s.operation(self.app,'notes/structure-cancel',{'scan_job_id':key})
  self.assertEqual(s.status(self.app,key)['state'],'completed')
 def test_committing_rejects_cancel_and_shutdown_drains(self):
  self.fixture(2);key=self.start();preview=self.wait(key)['result'];body={'preview_id':key,'fingerprint':preview['fingerprint'],'selected_ids':['*']};review=s.review(self.app,body)
  entered=threading.Event();release=threading.Event();original=n.publish
  def blocked(*args):entered.set();self.assertTrue(release.wait(10));return original(*args)
  with patch.object(n,'publish',side_effect=blocked):
   s.operation(self.app,'notes/structure-start-apply',{**body,'selection_fingerprint':review['selection_fingerprint'],'output_root':str(self.output),'confirm_references':True});self.assertTrue(entered.wait(10))
   try:
    self.assertEqual(s.status(self.app,key)['phase'],'committing')
    with self.assertRaisesRegex(ValueError,'WORKER_NOT_ACTIVE'):s.operation(self.app,'notes/structure-cancel',{'scan_job_id':key})
   finally:release.set()
   s.close(self.app)
  value=s.status(self.app,key);self.assertFalse(value['worker_active']);self.assertEqual(value['state'],'completed',value['error']);self.assertTrue(Path(value['result']['output_root']).is_dir())
 def test_close_requests_cancel_and_joins_read_worker(self):
  self.fixture(2);entered=threading.Event();release=threading.Event();original=s.check
  def blocked(app,folder,phase=None,*args):
   if phase=='reading' and not entered.is_set():entered.set();self.assertTrue(release.wait(10))
   return original(app,folder,phase,*args)
  with patch.object(s,'check',side_effect=blocked):
   key=self.start();self.assertTrue(entered.wait(10));timer=threading.Timer(.1,release.set);timer.start()
   try:s.close(self.app)
   finally:release.set();timer.join()
  value=s.status(self.app,key);self.assertEqual(value['state'],'cancelled');self.assertFalse(value['worker_active']);self.assertTrue(value['resume_allowed'])

if __name__=='__main__':unittest.main()
