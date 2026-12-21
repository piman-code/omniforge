import hashlib,json,tempfile,unittest,os,subprocess,sys
from unittest.mock import patch
from pathlib import Path
from omniforge import structure_copy as c
class StructureCopyTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name).resolve();self.source=self.root/'source';self.source.mkdir();self.output=self.root/'out';self.output.mkdir();self.job=self.root/'job';self.job.mkdir()
  (self.source/'a.md').write_bytes(b'\xef\xbb\xbf# Original\r\n[external](../../outside.md)\r\n'+b'x'*(c.CHUNK*3));(self.source/'asset.bin').write_bytes(b'exact attachment')
  self.files=[{'name':p.name,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size,'identity':c.stamp(p.stat())} for p in self.source.iterdir()]
  self.kw={'files':lambda:iter(self.files),'additions':lambda n:iter([b'\n\n- [[guide]]\n'] if n=='a.md' else []),'selection_fingerprint':'fixed','excluded':lambda:iter([{'document':'a.md','reference':'../../outside.md','kind':'markdown'}]),'checkpoint':lambda *a:None}
 def tearDown(self):self.temp.cleanup()
 def run_copy(self):return c.apply(self.job,self.source,self.output,**self.kw)
 def test_copy_exact_original_prefix_asset_report_and_repeat(self):
  result=self.run_copy();target=Path(result['output_root']);self.assertEqual((target/'a.md').read_bytes(),(self.source/'a.md').read_bytes()+b'\n\n- [[guide]]\n');self.assertEqual((target/'asset.bin').read_bytes(),b'exact attachment');self.assertEqual(result['excluded_asset_count'],1)
  pins={p.name:(p.stat().st_ino,p.stat().st_mtime_ns) for p in target.iterdir()};self.assertEqual(self.run_copy(),result);self.assertEqual(pins,{p.name:(p.stat().st_ino,p.stat().st_mtime_ns) for p in target.iterdir()})
 def test_unresolved_report_separate_collision_safe_and_pinned(self):
  name='원본링크-미확인내역-'+self.job.name+'.json';p=self.source/name;p.write_bytes(b'original report')
  self.files.append({'name':name,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size,'identity':c.stamp(p.stat())})
  self.kw['unresolved']=lambda:iter([{'document':'a.md','reference':'Missing Note','reason':'TARGET_NOT_FOUND_IN_SELECTED_SCOPE','kind':'markdown'}])
  result=self.run_copy();target=Path(result['output_root']);report=result['unresolved_references_report']
  self.assertEqual(result['unresolved_reference_count'],1);self.assertNotEqual(report,name);self.assertNotEqual(report,result['excluded_assets_report']);self.assertEqual((target/name).read_bytes(),b'original report')
  payload=json.loads((target/report).read_text());self.assertEqual(payload['unresolved_references'][0]['reference'],'Missing Note');self.assertNotIn('excluded_assets',payload)
  self.assertEqual(self.run_copy(),result);(target/report).write_text('user modified report')
  with self.assertRaisesRegex(ValueError,'OUTPUT_CHANGED'):self.run_copy()
 def test_midfile_cancel_resume(self):
  calls=[0]
  def stop(phase,*args):
   if phase=='copying':
    calls[0]+=1
    if calls[0]==8:raise ValueError('NOTE_OPERATIONS_CANCELLED')
  self.kw['checkpoint']=stop
  with self.assertRaisesRegex(ValueError,'CANCELLED'):self.run_copy()
  self.kw['checkpoint']=lambda *a:None;out=self.run_copy();self.assertEqual((Path(out['output_root'])/'a.md').read_bytes(),(self.source/'a.md').read_bytes()+b'\n\n- [[guide]]\n')
 def test_source_change_rejected(self):
  (self.source/'asset.bin').write_bytes(b'changed')
  with self.assertRaisesRegex(ValueError,'SOURCE_CHANGED'):self.run_copy()
 def test_published_change_rejected(self):
  result=self.run_copy();(Path(result['output_root'])/'a.md').write_bytes(b'changed')
  with self.assertRaisesRegex(ValueError,'OUTPUT_CHANGED'):self.run_copy()
 def test_selection_change_rejected(self):
  self.run_copy();self.kw['selection_fingerprint']='other'
  with self.assertRaisesRegex(ValueError,'SELECTION_STALE'):self.run_copy()
 def test_process_restart_after_partial_chunk_and_uncommitted_tail(self):
  manifest=self.root/'manifest.json';manifest.write_text(json.dumps(self.files))
  script="""import sys,json,os
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from omniforge import structure_copy as c
root=Path(sys.argv[2]);calls=[0]
def cp(phase,*args):
 if phase=='copying':
  calls[0]+=1
  if calls[0]==8:os._exit(23)
c.apply(root/'job',root/'source',root/'out',files=lambda:iter(json.loads((root/'manifest.json').read_text())),additions=lambda n:iter([b'\\n\\n- [[guide]]\\n'] if n=='a.md' else []),selection_fingerprint='fixed',excluded=lambda:iter([{'document':'a.md','reference':'../../outside.md','kind':'markdown'}]),checkpoint=cp)
"""
  run=subprocess.run([sys.executable,'-B','-c',script,str(Path(c.__file__).parents[1]),str(self.root)],env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},capture_output=True)
  self.assertEqual(run.returncode,23,run.stderr)
  with c.database(self.job) as db:
   row=db.execute("SELECT * FROM files WHERE name='a.md'").fetchone();cfg=c.get(db,'config');self.assertGreater(row['offset'],0);temp=Path(cfg['work'])/row['temp']
  with temp.open('ab') as f:f.write(b'uncommitted tail retained')
  out=self.run_copy();self.assertEqual((Path(out['output_root'])/'a.md').read_bytes(),(self.source/'a.md').read_bytes()+b'\n\n- [[guide]]\n');self.assertTrue(temp.read_bytes().endswith(b'uncommitted tail retained'))
 def test_publication_crash_recovers_same_directory(self):
  from omniforge import note_operations
  original=note_operations.publish
  def crash(stage,target):original(stage,target);raise OSError('synthetic postpublish crash')
  with patch.object(note_operations,'publish',side_effect=crash),self.assertRaises(OSError):self.run_copy()
  existing=list(self.output.glob('노트-사본-*'));self.assertEqual(len(existing),1)
  self.assertEqual(self.run_copy()['output_root'],str(existing[0]));self.assertEqual(len(list(self.output.glob('노트-사본-*'))),1)
 def test_generated_guide_and_report_name_collision(self):
  name='외부참조-제외내역-'+self.job.name+'.json';(self.source/name).write_bytes(b'original report')
  p=self.source/name;self.files.append({'name':name,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size,'identity':c.stamp(p.stat())});self.files.append({'name':'guide.md','generated':True,'sha256':None,'bytes':0});previous=self.kw['additions'];self.kw['additions']=lambda n:iter([b'# Guide\n']) if n=='guide.md' else previous(n)
  out=self.run_copy();target=Path(out['output_root']);self.assertNotEqual(out['excluded_assets_report'],name);self.assertEqual((target/name).read_bytes(),b'original report');self.assertEqual((target/'guide.md').read_bytes(),b'# Guide\n')
 def test_empty_directory_and_report_directory_collision(self):
  report='외부참조-제외내역-'+self.job.name+'.json';(self.source/report).mkdir();(self.source/'empty'/'nested').mkdir(parents=True)
  self.kw['directories']=lambda:iter([report,'empty','empty/nested'])
  result=self.run_copy();target=Path(result['output_root']);self.assertTrue((target/'empty/nested').is_dir());self.assertTrue((target/report).is_dir());self.assertNotEqual(result['excluded_assets_report'],report)
 def test_completed_stage_tamper_rejected_without_overwrite(self):
  def stop(phase,done,total):
   if phase=='copying' and done==1:raise ValueError('NOTE_OPERATIONS_CANCELLED')
  self.kw['checkpoint']=stop
  with self.assertRaisesRegex(ValueError,'CANCELLED'):self.run_copy()
  with c.database(self.job) as db:
   cfg=c.get(db,'config');row=db.execute("SELECT name FROM files WHERE status='done'").fetchone()
  changed=Path(cfg['stage'])/row['name'];changed.write_bytes(b'user modification must remain')
  self.kw['checkpoint']=lambda *a:None
  with self.assertRaisesRegex(ValueError,'OUTPUT_CHANGED'):self.run_copy()
  self.assertEqual(changed.read_bytes(),b'user modification must remain')
 def test_large_copy_memory_bounded_and_no_candidate_required(self):
  import tracemalloc
  p=self.source/'large.md'
  with p.open('wb') as h:
   for _ in range(68):h.write(b'x'*(1024*1024))
  digest,size,identity=c.file_hash(self.source,'large.md');self.files=[{'name':'large.md','sha256':digest,'bytes':size,'identity':identity}];self.kw['additions']=lambda n:iter(());self.kw['excluded']=lambda:iter(())
  tracemalloc.start()
  try:out=self.run_copy();_,peak=tracemalloc.get_traced_memory()
  finally:tracemalloc.stop()
  self.assertLess(peak,8*1024*1024);self.assertEqual(c.file_hash(Path(out['output_root']),'large.md')[:2],(digest,size));self.assertIsNone(out['excluded_assets_report'])
 def test_hidden_originals_and_empty_hidden_folder_preserved(self):
  (self.source/'.private').mkdir();p=self.source/'.private'/'original.md';p.write_bytes(b'Original hidden note\r\n');(self.source/'.empty').mkdir()
  self.files.append({'name':'.private/original.md','bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'identity':c.stamp(p.stat())});self.kw['directories']=lambda:iter(['.private','.empty'])
  out=self.run_copy();self.assertEqual((Path(out['output_root'])/'.private/original.md').read_bytes(),p.read_bytes());self.assertTrue((Path(out['output_root'])/'.empty').is_dir())
if __name__=='__main__':unittest.main()



