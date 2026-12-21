"""Structure cleanup fixes broken image links whose file sits, under the same folder name, in one place of the folder.

Converted notes moved up a level keep the old folder in front of their attachment folder. Synthetic folders only.
"""
import tempfile,time,unittest,unittest.mock
from pathlib import Path
from test_note_operations import App
from omniforge import structure_jobs as s,note_operations as n,note_path_transaction as tx,workspace_tools as w

class StructureImageRepairTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='structure-repair-');self.root=Path(self.temp.name).resolve();self.app=App(self.root)
  self.app._note_backup_root=self.root/'synthetic-private-backups';self.app._note_backup_root.mkdir(mode=0o700)
  self.source=self.root/'notes';self.source.mkdir();self.output=self.root/'output';self.output.mkdir()
  self.note=('﻿# 수업\n![](옛폴더/수업.parser.assets/image1.png)\n![표](옛폴더/수업.parser.assets/image2.png "제목")\n'
             '```\n![](옛폴더/수업.parser.assets/image1.png)\n```\n![](옛폴더/없는.parser.assets/image9.png)\n')
  self.write('활동/수업.md',self.note);self.write('활동/수업.parser.assets/image1.png',b'PNG1');self.write('활동/수업.parser.assets/image2.png',b'PNG2')
 def tearDown(self):s.close(self.app);self.app.markdown_batch.close();self.temp.cleanup()
 def write(self,name,value):
  p=self.source/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(value if isinstance(value,bytes) else value.encode())
 def bytes(self):return {p.relative_to(self.source).as_posix():p.read_bytes() for p in sorted(self.source.rglob('*')) if p.is_file()}
 def wait(self,key):
  deadline=time.monotonic()+60
  while time.monotonic()<deadline:
   value=s.status(self.app,key)
   if not value['worker_active']:return value
   time.sleep(.01)
  self.fail('worker timeout')
 def scan(self):
  key=s.operation(self.app,'notes/structure-start',{'root':str(self.source),'skip_external_assets':True})['scan_job_id']
  value=self.wait(key);self.assertEqual(value['phase'],'ready',value.get('error'));return key,value['result']
 def body(self,key,preview,**selection):
  body={'preview_id':key,'fingerprint':preview['fingerprint'],'selected_ids':['*'],**selection}
  return {**body,'selection_fingerprint':n.review(self.app,body)['selection_fingerprint'],'confirm_references':True}
 def fixes(self,preview):return [c for c in preview['candidates'] if c['reason']=='image_link_repair']
 def fixed_note(self):
  return self.note.replace('![](옛폴더/수업.parser.assets/image1.png)\n![표]','![](수업.parser.assets/image1.png)\n![표]').replace('(옛폴더/수업.parser.assets/image2.png "','(수업.parser.assets/image2.png "')

 def test_only_the_written_links_outside_code_are_fixed_in_a_copy(self):
  key,preview=self.scan();fixes=self.fixes(preview)
  self.assertEqual(len(fixes),1);fix=fixes[0]
  self.assertEqual((fix['path'],fix['repair_count']),('활동/수업.md',2))
  self.assertEqual({(r['from'],r['to']) for r in fix['repairs']},{('옛폴더/수업.parser.assets/image1.png','수업.parser.assets/image1.png'),('옛폴더/수업.parser.assets/image2.png','수업.parser.assets/image2.png')})
  self.assertEqual(preview['reason_counts']['image_link_repair'],1)
  s.operation(self.app,'notes/structure-start-apply',{**self.body(key,preview),'output_root':str(self.output)})
  value=self.wait(key);self.assertEqual(value['state'],'completed',value.get('error'))
  copied=(Path(value['result']['output_root'])/'활동/수업.md').read_bytes().decode('utf-8')
  self.assertEqual(copied,self.fixed_note());self.assertTrue(copied.startswith('﻿'))
  self.assertIn('```\n![](옛폴더/수업.parser.assets/image1.png)\n```',copied,'a link inside code stays as written')
  self.assertEqual((self.source/'활동/수업.md').read_text(),self.note,'a copy never touches the original')

 def test_percent_encoded_links_are_fixed_in_the_same_spelling(self):
  self.write('활동/수업.md','# 수업\n![](%EC%98%9B%ED%8F%B4%EB%8D%94/%EC%88%98%EC%97%85.parser.assets/image1.png)\n')
  key,preview=self.scan();fix=self.fixes(preview)[0]
  s.operation(self.app,'notes/structure-start-apply',{**self.body(key,preview),'output_root':str(self.output)})
  value=self.wait(key);self.assertEqual(value['state'],'completed',value.get('error'))
  copied=(Path(value['result']['output_root'])/'활동/수업.md').read_text()
  self.assertEqual(copied,'# 수업\n![](%EC%88%98%EC%97%85.parser.assets/image1.png)\n');self.assertEqual(fix['repair_count'],1)

 def test_a_folder_of_that_name_elsewhere_is_never_used(self):
  # Only the folder beside the note counts; a same-named or common folder ("assets") elsewhere is someone else's.
  self.write('활동/수업.md','# 수업\n![](옛/다른.parser.assets/image1.png)\n![](옛/assets/image1.png)\n')
  self.write('다른곳/다른.parser.assets/image1.png',b'OTHER');self.write('다른곳/assets/image1.png',b'OTHER')
  key,preview=self.scan();self.assertEqual(self.fixes(preview),[])
  self.assertGreaterEqual(preview['unresolved_reference_count'],2,'still reported as links whose file was not found')

 def test_links_with_a_fragment_or_query_are_left_alone(self):
  self.write('활동/수업.md','# 수업\n[문서](옛폴더/수업.parser.assets/image1.png#page=3)\n![](옛폴더/수업.parser.assets/image2.png?raw=1)\n')
  key,preview=self.scan();self.assertEqual(self.fixes(preview),[])

 def test_each_link_keeps_its_own_spelling_and_crlf_stays(self):
  # The folder beside the note has a space: a bare destination is encoded, an angled one stays as written.
  self.write('활동/새 폴더/a.png',b'A')
  self.write('활동/수업.md','# 수업\r\n![](옛/새%20폴더/a.png)\r\n![](<옛/새 폴더/a.png>)\r\n')
  key,preview=self.scan();fix=self.fixes(preview)[0];self.assertEqual(fix['repair_count'],2)
  s.operation(self.app,'notes/structure-start-apply',{**self.body(key,preview),'output_root':str(self.output)})
  value=self.wait(key);self.assertEqual(value['state'],'completed',value.get('error'))
  copied=(Path(value['result']['output_root'])/'활동/수업.md').read_bytes().decode()
  self.assertEqual(copied,'# 수업\r\n![](%EC%83%88%20%ED%8F%B4%EB%8D%94/a.png)\r\n![](<새 폴더/a.png>)\r\n')

 def test_a_note_too_large_to_rewrite_whole_is_left_alone(self):
  with unittest.mock.patch.object(s,'REPAIR_NOTE_LIMIT',10):
   key,preview=self.scan()
  self.assertEqual(self.fixes(preview),[])

 def test_a_file_missing_from_the_one_folder_is_not_guessed(self):
  self.write('활동/수업.md','# 수업\n![](옛폴더/수업.parser.assets/image7.png)\n')
  key,preview=self.scan();self.assertEqual(self.fixes(preview),[])

 def test_original_apply_fixes_links_with_added_links_backup_and_rollback(self):
  # 다른.md links to 수업.md, so 수업.md also gets a backlink appended after its fixed text.
  self.write('활동/다른.md','# 다른\n[[수업]]\n');before=self.bytes()
  key,preview=self.scan();self.assertEqual(len(self.fixes(preview)),1)
  s.operation(self.app,'notes/structure-start-apply',{**self.body(key,preview),'save_mode':'replace','confirm_replace':True,'create_backup':True})
  value=self.wait(key);self.assertEqual(value['state'],'completed',value.get('error'));result=value['result']
  self.assertEqual(result['fixed_link_count'],2)
  after=(self.source/'활동/수업.md').read_bytes().decode('utf-8')
  self.assertEqual(after,self.fixed_note()+'\n\n- [[활동/다른]]\n')
  self.assertTrue(Path(result['backup']['path']).is_relative_to(self.app._note_backup_root))
  restored=w.workspace_tools_operation(self.app,'notes/recover',{'preview_id':key,'recovery_action':'rollback','confirm':True})
  self.assertEqual(restored['state'],'rolled_back');self.assertEqual(self.bytes(),before)

 def test_leaving_out_the_kind_keeps_the_note_as_it_was(self):
  key,preview=self.scan();before=self.bytes()
  s.operation(self.app,'notes/structure-start-apply',{**self.body(key,preview,excluded_reasons=['image_link_repair']),'output_root':str(self.output)})
  value=self.wait(key);self.assertEqual(value['state'],'completed',value.get('error'))
  self.assertEqual((Path(value['result']['output_root'])/'활동/수업.md').read_text(),self.note);self.assertEqual(self.bytes(),before)

if __name__=='__main__':unittest.main()
