"""Structure scans stay fast on large folders: indexed lookups, no template-heading flood, throttled progress."""
import json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from test_note_operations import App
from omniforge import structure_jobs as s,note_operations as n

class StructureSpeedTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='structure-speed-');self.root=Path(self.temp.name).resolve();self.app=App(self.root);self.source=self.root/'input';self.source.mkdir();self.output=self.root/'output';self.output.mkdir()
 def tearDown(self):s.close(self.app);self.app.markdown_batch.close();self.temp.cleanup()
 def write(self,name,text):
  path=self.source/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text)
 def scan(self):
  key=s.operation(self.app,'notes/structure-start',{'root':str(self.source),'skip_external_assets':True})['scan_job_id']
  for _ in range(2000):
   value=s.status(self.app,key)
   if not value['worker_active']:
    self.assertEqual(value['phase'],'ready',value.get('error'));return key,value
   time.sleep(.01)
  self.fail('worker timeout')
 def rows(self,key):
  with s.db(s.folder_for(self.app,key)) as c:return [(r['path'],json.loads(r['evidence']),r['reason']) for r in c.execute('SELECT path,evidence,reason FROM candidates ORDER BY ordinal')]

 def test_copy_and_planning_lookups_use_indexes(self):
  self.write('a.md','# One\n[[b]]\n');self.write('b.md','# One\n');key,_=self.scan()
  with s.db(s.folder_for(self.app,key)) as c:
   plan=lambda sql,args:' '.join(r[3] for r in c.execute('EXPLAIN QUERY PLAN '+sql,args))
   self.assertIn('candidate_path',plan('SELECT c.id,a.content FROM candidates c JOIN additions a ON a.candidate=c.id WHERE c.path=? ORDER BY c.ordinal,a.sequence',('a.md',)))
   self.assertIn('link_target',plan('SELECT l.document FROM links l JOIN documents d ON d.path=l.document WHERE l.target=? AND d.parent=? AND d.analyzed=1',('a.md','')))

 def test_heading_most_folder_notes_share_is_not_evidence(self):
  for i in range(6):self.write(f'a/{i}.md','## 메모\n'+('# 평가\n' if i<2 else ''))
  self.write('b/x.md','# 회의\n');self.write('b/y.md','# 회의\n')
  key,value=self.scan();rows=self.rows(key)
  self.assertEqual(sorted(p for p,_,_ in rows),['a/0.md','a/1.md','b/x.md','b/y.md'])
  self.assertEqual({p:e for p,e,_ in rows},{'a/0.md':['평가'],'a/1.md':['평가'],'b/x.md':['회의'],'b/y.md':['회의']})
  self.assertEqual(value['result']['candidate_count'],4)

 def test_heading_twenty_notes_share_is_not_evidence_in_large_folder(self):
  # 50 notes: 20 share "## 메모" (under half, but 20+), 19 share "# 회의" (kept).
  for i in range(50):self.write(f'{i:02}.md',('## 메모\n' if i<20 else '')+('# 회의\n' if 20<=i<39 else '')+f'# 고유 {i}\n')
  key,value=self.scan();rows=self.rows(key)
  self.assertEqual(value['result']['candidate_count'],19*18)
  self.assertTrue(all(e==['회의'] for _,e,_ in rows))
  self.assertFalse(any(int(p[:2])<20 for p,_,_ in rows))

 def test_existing_link_survives_common_heading(self):
  for i in range(4):self.write(f'{i}.md','## 메모\n'+('[[3]]\n' if i==0 else ''))
  key,_=self.scan();self.assertEqual(self.rows(key),[('3.md',[],'existing_link')])

 def test_progress_counts_are_not_committed_per_file(self):
  for i in range(60):self.write(f'{i}.md',f'# 주제 {i}\n')
  with patch.object(s,'control',wraps=s.control) as control:self.scan()
  writes=[call for call in control.call_args_list if 'processed' in call.kwargs]
  self.assertLess(len(writes),30)

 def test_apply_start_resets_progress_before_worker_runs(self):
  self.write('a.md','# One\n[[b]]\n');self.write('b.md','# One\n');key,value=self.scan();preview=value['result']
  body={'preview_id':key,'fingerprint':preview['fingerprint'],'selected_ids':['*']};review=n.review(self.app,body)
  with patch.object(s,'launch',side_effect=lambda app,key:s.status(app,key)):
   s.operation(self.app,'notes/structure-start-apply',{**body,'selection_fingerprint':review['selection_fingerprint'],'output_root':str(self.output),'confirm_references':True})
  value=s.control(s.folder_for(self.app,key));self.assertEqual((value['phase'],value['processed'],value['total']),('copying',0,0))

if __name__=='__main__':unittest.main()
