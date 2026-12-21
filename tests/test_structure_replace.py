"""Structure links applied to the original folder: backup, exact bytes, stop/resume and rollback."""
import json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from test_note_operations import App
from omniforge import structure_jobs as s,note_operations as n,note_path_transaction as tx,workspace_tools as w

class StructureReplaceTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='structure-replace-');self.root=Path(self.temp.name).resolve();self.app=App(self.root)
  self.app._note_backup_root=self.root/'synthetic-private-backups';self.app._note_backup_root.mkdir(mode=0o700)
  self.source=self.root/'notes';self.source.mkdir()
  # a/b and c/d share a heading; d links to a, so a gets a backlink candidate. e has nothing in common.
  self.write('a.md','# 수업 안내\n원문 A\n');self.write('b.md','﻿# 수업 안내\n원문 B\n');self.write('c.md','# 평가\n원문 C\n')
  self.write('d.md','# 평가\n[[a]]\n');self.write('e.md','# 관련 없음\n그대로\n')
  self.write('sub/f.md','# 하위\n원문 F\n');self.write('sub/g.md','# 하위\n원문 G\n')
  self.write('pic.png',b'PNG ORIGINAL');self.write('.hidden',b'HIDDEN')
 def tearDown(self):s.close(self.app);self.app.markdown_batch.close();self.temp.cleanup()
 def write(self,name,value):
  p=self.source/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(value if isinstance(value,bytes) else value.encode())
 def bytes(self):return {p.relative_to(self.source).as_posix():p.read_bytes() for p in sorted(self.source.rglob('*')) if p.is_file()}
 def wait(self,key):
  for _ in range(3000):
   value=s.status(self.app,key)
   if not value['worker_active']:return value
   time.sleep(.01)
  self.fail('worker timeout')
 def scan(self,**options):
  key=s.operation(self.app,'notes/structure-start',{'root':str(self.source),'skip_external_assets':True,**options})['scan_job_id']
  value=self.wait(key);self.assertEqual(value['phase'],'ready',value.get('error'));return key,value['result']
 def body(self,key,preview,**selection):
  body={'preview_id':key,'fingerprint':preview['fingerprint'],'selected_ids':['*'],**selection}
  return {**body,'selection_fingerprint':n.review(self.app,body)['selection_fingerprint'],'confirm_references':True}
 def apply(self,key,preview,create_backup=True,**selection):
  s.operation(self.app,'notes/structure-start-apply',{**self.body(key,preview,**selection),'save_mode':'replace','confirm_replace':True,'create_backup':create_backup})
  return self.wait(key)
 def additions(self,key):
  with s.db(s.folder_for(self.app,key)) as c:
   out={}
   for r in c.execute('SELECT c.path,a.content FROM candidates c JOIN additions a ON a.candidate=c.id ORDER BY c.ordinal,a.sequence'):out[r[0]]=out.get(r[0],'')+r[1]
   return out
 def record(self,key):return next(r for r in w.workspace_tools_operation(self.app,'notes/recovery-list',{})['records'] if r['preview_id']==key)

 def test_links_added_exactly_unselected_bytes_kept_backup_and_rollback(self):
  before=self.bytes();tree=tx.comparable(tx.snapshot(self.source))
  key,preview=self.scan();self.assertGreater(preview['candidate_count'],2)
  skip=next(c for c in preview['candidates'] if c['path']=='c.md')
  value=self.apply(key,preview,excluded_ids=[c['id'] for c in preview['candidates'] if c['path']=='c.md'])
  self.assertEqual(value['state'],'completed',value.get('error'));result=value['result']
  self.assertEqual(result['save_mode'],'replace');self.assertEqual(result['output_root'],str(self.source));self.assertTrue(result['original_backed_up'])
  self.assertEqual(result['link_count'],preview['candidate_count']-sum(c['path']=='c.md' for c in preview['candidates']))
  added=self.additions(key);after=self.bytes();changed={p for p in after if after[p]!=before[p]}
  self.assertNotIn(skip['path'],changed);self.assertEqual(after['c.md'],before['c.md'])
  for path in changed:
   self.assertTrue(after[path].startswith(before[path]),path)
   self.assertEqual(after[path][len(before[path]):].decode(),added[path])
  self.assertTrue(after['b.md'].startswith('﻿'.encode()))
  for path in ('e.md','pic.png','.hidden'):self.assertEqual(after[path],before[path])
  self.assertEqual(set(after),set(before))
  backup=Path(result['backup']['path']);self.assertTrue(backup.is_relative_to(self.app._note_backup_root))
  self.assertEqual(tx.comparable(tx.snapshot(backup)),tree)
  self.assertIn(backup.parent.name,(self.app._note_backup_root/'목록.md').read_text())
  record=self.record(key)
  self.assertEqual((record['kind'],record['state'],record['documents'],record['link_count']),('structure','completed',len(changed),result['link_count']))
  self.assertTrue(record['can_rollback']);self.assertTrue(record['created_at'])
  restored=w.workspace_tools_operation(self.app,'notes/recover',{'preview_id':key,'recovery_action':'rollback','confirm':True})
  self.assertEqual(restored['state'],'rolled_back');self.assertEqual(self.bytes(),before);self.assertEqual(tx.comparable(tx.snapshot(self.source)),tree)
  self.assertFalse(self.record(key)['can_rollback'])

 def test_rescan_after_apply_does_not_suggest_the_same_links_again(self):
  key,preview=self.scan();value=self.apply(key,preview);self.assertEqual(value['state'],'completed',value.get('error'))
  _,again=self.scan();self.assertEqual(again['candidate_count'],0,again['candidates'])

 def test_lost_final_record_is_resumed_not_reported_unchanged(self):
  key,preview=self.scan();original=n.finalize_tree
  with patch.object(n,'finalize_tree',side_effect=OSError('synthetic stop before the final record')):value=self.apply(key,preview)
  self.assertEqual(value['state'],'interrupted');self.assertTrue(value['transaction_pending']);self.assertTrue(value['resume_allowed'])
  s.operation(self.app,'notes/structure-resume',{'scan_job_id':key});value=self.wait(key)
  self.assertEqual(value['state'],'completed',value.get('error'));self.assertFalse(value['transaction_pending'])

 def test_requires_confirmation_and_never_takes_an_output_folder(self):
  key,preview=self.scan();body=self.body(key,preview)
  with self.assertRaisesRegex(ValueError,'REPLACE_CONFIRMATION_REQUIRED'):s.operation(self.app,'notes/structure-start-apply',{**body,'save_mode':'replace'})
  with self.assertRaisesRegex(ValueError,'OPTIONS_INVALID'):s.operation(self.app,'notes/structure-start-apply',{**body,'save_mode':'replace','confirm_replace':True,'output_root':str(self.root/'out')})
  with self.assertRaisesRegex(ValueError,'OPTIONS_INVALID'):s.operation(self.app,'notes/structure-start-apply',{**body,'save_mode':'move','confirm_replace':True})
  with self.assertRaisesRegex(ValueError,'OPTIONS_INVALID'):s.operation(self.app,'notes/structure-start-apply',{**body,'save_mode':'replace','confirm_replace':True,'create_backup':'yes'})
  self.assertFalse(any(self.app._note_backup_root.iterdir()))

 def test_source_edit_after_scan_is_refused_without_changes(self):
  key,preview=self.scan();body=self.body(key,preview);self.write('e.md','# 사용자가 고침\n');before=self.bytes()
  s.operation(self.app,'notes/structure-start-apply',{**body,'save_mode':'replace','confirm_replace':True});value=self.wait(key)
  self.assertEqual(value['state'],'stale',value.get('error'));self.assertEqual(self.bytes(),before);self.assertFalse(value['transaction_pending'])

 def test_cancel_while_staging_then_resume_finishes_once(self):
  before=self.bytes();key,preview=self.scan();original=s.check;trigger=[]
  def stop(app,folder,phase=None,processed=None,total=None):
   original(app,folder,phase,processed,total)
   if phase=='staging' and processed==3 and not trigger:trigger.append(True);s.control(folder,cancel=1);original(app,folder)
  with patch.object(s,'check',side_effect=stop):value=self.apply(key,preview)
  self.assertEqual(value['state'],'cancelled',value.get('error'));self.assertTrue(value['resume_allowed']);self.assertEqual(self.bytes(),before)
  backups=list(self.app._note_backup_root.glob('*-OmniForge-*'));self.assertEqual(len(backups),1)
  s.operation(self.app,'notes/structure-resume',{'scan_job_id':key});value=self.wait(key)
  self.assertEqual(value['state'],'completed',value.get('error'));self.assertEqual(list(self.app._note_backup_root.glob('*-OmniForge-*')),backups)
  added=self.additions(key);after=self.bytes()
  for path,text in added.items():self.assertEqual(after[path],before[path]+text.encode())
  self.assertTrue(list(backups[0].glob('staged-incomplete-*')))
  self.assertEqual(tx.comparable(tx.snapshot(backups[0]/'original'))['files'].keys(),before.keys())

 def test_stop_during_commit_resumes_after_provenance_restamp(self):
  before=self.bytes();key,preview=self.scan();original=tx.move_exclusive;count=0
  def broken(*args):
   nonlocal count
   original(*args);count+=1
   if count==1:raise OSError('synthetic stop after backup move')
  with patch.object(tx,'move_exclusive',side_effect=broken):value=self.apply(key,preview)
  self.assertEqual(value['state'],'interrupted',value.get('error'));self.assertTrue(value['transaction_pending']);self.assertTrue(value['resume_allowed'])
  self.assertFalse(self.source.exists());self.assertTrue(self.record(key)['can_finish'])
  real=tx.attributes
  def restamped(path):
   value=real(path);path=Path(path)
   if path.name in ('original','staged-result') or path==self.source:value['com.apple.provenance']=b'\x01\x02\x00new-app'
   return value
  with patch.object(tx,'attributes',side_effect=restamped):
   s.operation(self.app,'notes/structure-resume',{'scan_job_id':key});value=self.wait(key)
   self.assertEqual(value['state'],'completed',value.get('error'));self.assertFalse(value['transaction_pending'])
   for path,text in self.additions(key).items():self.assertEqual(self.bytes()[path],before[path]+text.encode())
   restored=w.workspace_tools_operation(self.app,'notes/recover',{'preview_id':key,'recovery_action':'rollback','confirm':True})
  self.assertEqual(restored['state'],'rolled_back');self.assertEqual(self.bytes(),before)

 def test_rollback_from_list_while_stopped_settles_the_job(self):
  before=self.bytes();key,preview=self.scan();original=tx.move_exclusive;count=0
  def broken(*args):
   nonlocal count
   original(*args);count+=1
   if count==2:raise OSError('synthetic stop after publish move')
  with patch.object(tx,'move_exclusive',side_effect=broken):value=self.apply(key,preview)
  self.assertEqual(value['state'],'interrupted');self.assertTrue(self.record(key)['can_rollback'])
  w.workspace_tools_operation(self.app,'notes/recover',{'preview_id':key,'recovery_action':'rollback','confirm':True})
  value=s.status(self.app,key);self.assertEqual(value['state'],'rolled_back');self.assertFalse(value['resume_allowed']);self.assertEqual(self.bytes(),before)

 def test_new_guide_note_is_created_and_removed_by_rollback(self):
  before=self.bytes();key,preview=self.scan(parent_guidance=True)
  guide=[c for c in preview['candidates'] if c['new_file']];self.assertEqual([c['path'] for c in guide],['안내.md'])
  value=self.apply(key,preview);self.assertEqual(value['state'],'completed',value.get('error'))
  text=(self.source/'안내.md').read_text();self.assertIn('[[sub/f]]',text);self.assertEqual(value['result']['new_documents'],1)
  w.workspace_tools_operation(self.app,'notes/recover',{'preview_id':key,'recovery_action':'rollback','confirm':True})
  self.assertFalse((self.source/'안내.md').exists());self.assertEqual(self.bytes(),before)

 def test_without_backup_has_no_restore_point(self):
  key,preview=self.scan();value=self.apply(key,preview,create_backup=False)
  self.assertEqual(value['state'],'completed',value.get('error'));self.assertFalse(value['result']['original_backed_up'])
  self.assertFalse(any(self.app._note_backup_root.iterdir()));self.assertFalse(self.record(key)['can_rollback'])

 def test_copy_mode_is_unchanged(self):
  before=self.bytes();key,preview=self.scan();output=self.root/'out';output.mkdir()
  s.operation(self.app,'notes/structure-start-apply',{**self.body(key,preview),'output_root':str(output)});value=self.wait(key)
  self.assertEqual(value['state'],'completed',value.get('error'));self.assertEqual(value['save_mode'],'copy');self.assertEqual(self.bytes(),before)
  self.assertTrue(Path(value['result']['output_root']).is_relative_to(output));self.assertFalse(any(self.app._note_backup_root.iterdir()))

if __name__=='__main__':unittest.main()
