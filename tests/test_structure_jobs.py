"""Synthetic durable full-folder scans; bounded windows and original byte copies."""
import hashlib,json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from test_note_operations import App
from omniforge import structure_jobs as s,note_operations as n

class StructureJobsTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='structure-stream-');self.root=Path(self.temp.name).resolve();self.app=App(self.root);self.source=self.root/'input';self.source.mkdir();self.output=self.root/'output';self.output.mkdir()
 def tearDown(self):s.close(self.app);self.app.markdown_batch.close();self.temp.cleanup()
 def wait(self,key):
  for _ in range(2000):
   value=s.status(self.app,key)
   if not value['worker_active']:return value
   time.sleep(.01)
  self.fail('worker timeout')
 def start(self,**options):
  value=s.operation(self.app,'notes/structure-start',{'root':str(self.source),'skip_external_assets':True,**options});return value['scan_job_id']
 def fixture(self,count=5,large=False,linked=False):
  # linked: each note links to every later one, so each later note gets a backlink candidate.
  for i in range(count):(self.source/f'{i}.md').write_text('# Shared\nOriginal '+str(i)+'\n[external](../outside.md)\n'+(''.join(f'[[{j}]]\n' for j in range(i+1,count)) if linked else ''))
  (self.source/'asset.bin').write_bytes(b'ALL ORIGINAL FILES');(self.source/'empty').mkdir();(self.source/'.hidden').write_bytes(b'HIDDEN ORIGINAL')
  if large:
   with (self.source/'0.md').open('ab') as f:
    for _ in range(250):f.write(('한글 문장 '*3000).encode())
    f.write(b'\n[internal](asset.bin)\n```md\n[fake](missing.bin)\n```\n')
 def test_full_scan_large_file_and_paged_selection_actual_copy(self):
  self.fixture(21,True,linked=True);before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in self.source.iterdir() if p.is_file()}
  key=self.start(parent_guidance=True);value=self.wait(key);self.assertEqual(value['state'],'completed',value.get('error'))
  preview=value['result'];self.assertEqual(preview['coverage']['analyzed_documents'],21);self.assertEqual(preview['coverage']['skipped_documents'],0);self.assertGreater(preview['candidate_count'],100)
  page=s.operation(self.app,'notes/structure-candidates',{'preview_id':key,'fingerprint':preview['fingerprint'],'offset':100,'limit':100});self.assertEqual(len(page['candidates']),100)
  body={'preview_id':key,'fingerprint':preview['fingerprint'],'selected_ids':['*'],'excluded_ids':[preview['candidates'][0]['id']]};review=n.review(self.app,body)
  s.operation(self.app,'notes/structure-start-apply',{**body,'selection_fingerprint':review['selection_fingerprint'],'output_root':str(self.output),'confirm_references':True})
  value=self.wait(key);self.assertEqual(value['state'],'completed',value.get('error'));target=Path(value['result']['output_root'])
  for p in self.source.iterdir():
   if p.is_file():self.assertTrue((target/p.name).read_bytes().startswith(p.read_bytes()))
  self.assertTrue((target/'empty').is_dir());self.assertEqual(before,{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in self.source.iterdir() if p.is_file()})
 def test_cancel_snapshot_resume_and_new_file_rejected_before_copy(self):
  self.fixture(5,True);original=s.check;trigger=[]
  def stop(app,folder,phase=None,processed=None,total=None):
   original(app,folder,phase,processed,total)
   if phase=='reading' and not trigger:trigger.append(True);s.control(folder,cancel=1);original(app,folder)
  with patch.object(s,'check',side_effect=stop):key=self.start();value=self.wait(key)
  self.assertEqual(value['state'],'cancelled',value.get('error'));s.operation(self.app,'notes/structure-resume',{'scan_job_id':key});value=self.wait(key);self.assertEqual(value['phase'],'ready',value.get('error'))
  preview=value['result'];body={'preview_id':key,'fingerprint':preview['fingerprint'],'selected_ids':['*']};review=s.review(self.app,body);(self.source/'new.md').write_text('new user original')
  s.operation(self.app,'notes/structure-start-apply',{**body,'selection_fingerprint':review['selection_fingerprint'],'output_root':str(self.output),'confirm_references':True});value=self.wait(key);self.assertEqual(value['state'],'stale',value.get('error'))
 def stopped_before_last_file(self):
  """A check cancelled when only the last file (img/p.png) is still unread."""
  self.fixture(3,linked=True);(self.source/'img').mkdir();(self.source/'img/p.png').write_bytes(b'PNG'*70000)
  original=s.check;trigger=[]
  def stop(app,folder,phase=None,processed=None,total=None):
   original(app,folder,phase,processed,total)
   if phase=='reading' and total and processed==total-1 and not trigger:
    trigger.append(True);s.control(folder,cancel=1);app.structure_check_cache.pop(str(folder),None);original(app,folder)
  with patch.object(s,'check',side_effect=stop):key=self.start();value=self.wait(key)
  self.assertEqual(value['state'],'cancelled',value.get('error'));return key,s.folder_for(self.app,key)
 def test_only_notes_are_copied_into_the_record_and_other_files_are_pinned_where_they_are(self):
  key,folder=self.stopped_before_last_file()
  with s.db(folder) as c:done={r['path']:r['sha256'] for r in c.execute('SELECT path,sha256 FROM files WHERE complete=1')}
  self.assertEqual(done['asset.bin'],hashlib.sha256(b'ALL ORIGINAL FILES').hexdigest());self.assertNotIn('img/p.png',done)
  # Resuming checks the files already read (notes against their copies, the rest where they are) and goes on.
  s.operation(self.app,'notes/structure-resume',{'scan_job_id':key});value=self.wait(key);self.assertEqual(value['phase'],'ready',value.get('error'))
  copied={q.relative_to(folder/'sources').as_posix() for q in (folder/'sources').rglob('*') if q.is_file()}
  self.assertEqual(copied,{'0.md','1.md','2.md'})
  with s.db(folder) as c:pins={r['path']:(r['sha256'],r['complete']) for r in c.execute('SELECT path,sha256,complete FROM files WHERE included=1')}
  self.assertEqual(pins,{q.relative_to(self.source).as_posix():(hashlib.sha256(q.read_bytes()).hexdigest(),1) for q in self.source.rglob('*') if q.is_file()})
  # The copy still carries every file of the folder, read from the original.
  preview=value['result'];body={'preview_id':key,'fingerprint':preview['fingerprint'],'selected_ids':['*']};review=s.review(self.app,body)
  s.operation(self.app,'notes/structure-start-apply',{**body,'selection_fingerprint':review['selection_fingerprint'],'output_root':str(self.output),'confirm_references':True})
  value=self.wait(key);self.assertEqual(value['state'],'completed',value.get('error'));target=Path(value['result']['output_root'])
  for name in ('asset.bin','.hidden','img/p.png'):self.assertEqual((target/name).read_bytes(),(self.source/name).read_bytes())
  for name in copied:self.assertTrue((target/name).read_bytes().startswith((self.source/name).read_bytes()))
 def test_resume_stops_when_a_file_that_is_not_a_note_no_longer_matches_what_was_read(self):
  key,folder=self.stopped_before_last_file()
  with s.db(folder) as c:c.execute("UPDATE files SET sha256=? WHERE path='asset.bin'",('0'*64,))
  s.operation(self.app,'notes/structure-resume',{'scan_job_id':key});value=self.wait(key)
  self.assertEqual((value['state'],value['error']),('stale','NOTE_OPERATIONS_SOURCE_CHANGED'))
  # Changed on disk after it was read: the stamp already says so.
  key,folder=None,None;self.tearDown();self.setUp();key,folder=self.stopped_before_last_file();(self.source/'asset.bin').write_bytes(b'ALL CHANGED  FILES')
  s.operation(self.app,'notes/structure-resume',{'scan_job_id':key});value=self.wait(key)
  self.assertEqual((value['state'],value['error']),('stale','NOTE_OPERATIONS_SOURCE_CHANGED'))
 def test_common_root_only_includes_analysis_and_reachable_dependencies(self):
  common=self.root/'common';common.mkdir();analysis=common/'notes';analysis.mkdir();assets=common/'assets';assets.mkdir();(assets/'wanted.bin').write_bytes(b'WANTED');(common/'unrelated.md').write_text('UNRELATED DO NOT COPY')
  (analysis/'a.md').write_text('# Same\n[asset](../assets/wanted.bin)\n');(analysis/'b.md').write_text('# Same\n')
  key=self.start(root=str(analysis),dependency_root=str(common));value=self.wait(key);self.assertEqual(value['phase'],'ready',value.get('error'))
  with s.db(s.folder_for(self.app,key)) as c:self.assertEqual({r[0] for r in c.execute('SELECT path FROM files WHERE included=1')},{'notes/a.md','notes/b.md','assets/wanted.bin'})

 def test_multiline_literals_utf8_windows_and_reference_definitions(self):
  (self.source/'asset.bin').write_bytes(b'INTERNAL')
  content=('# Same\n<!--\n[fake](missing-comment.bin)\n-->\n'
           '`multiline\n[fake](missing-inline.bin)\ncode`\n'
           '<pre\n class="sample">\n[fake](missing-pre.bin)\n</pre>\n'
           '[reference][asset]\n\n[asset]:\n  <asset.bin>\n')
  content+='<div>\n[not a markdown link](missing-html.bin)\n</div>\n\n'
  content+=('가'*32760)+'[split](asset.bin)\n'
  content+='    '+('x'*40000)+'[fake](missing-indent.bin)\n'
  content+=('a'*32767)+'``[literal](missing-tick.bin)``\n'
  (self.source/'a.md').write_text(content);(self.source/'b.md').write_text('# Same\n')
  key=self.start();value=self.wait(key);self.assertEqual(value['phase'],'ready',value.get('error'))
  with s.db(s.folder_for(self.app,key)) as c:
   refs={row[0] for row in c.execute('SELECT reference FROM refs')}
   self.assertIn('asset.bin',refs);self.assertFalse(any('missing' in r for r in refs),refs)
 def test_original_missing_wiki_is_preserved_with_separate_warning(self):
  (self.source/'a.md').write_text('# Shared\n[[unknown note]]\n');(self.source/'b.md').write_text('# Shared\n')
  key=self.start();value=self.wait(key);self.assertEqual(value['phase'],'ready',value.get('error'))
  preview=value['result'];self.assertEqual(preview['unresolved_reference_count'],1);self.assertEqual(preview['excluded_asset_count'],0)
  body={'preview_id':key,'fingerprint':preview['fingerprint'],'selected_ids':['*']};review=s.review(self.app,body)
  self.assertEqual(review['unresolved_reference_count'],1)
  s.operation(self.app,'notes/structure-start-apply',{**body,'selection_fingerprint':review['selection_fingerprint'],'output_root':str(self.output),'confirm_references':True})
  value=self.wait(key);self.assertEqual(value['state'],'completed',value.get('error'));target=Path(value['result']['output_root'])
  self.assertTrue((target/'a.md').read_bytes().startswith((self.source/'a.md').read_bytes()))
  self.assertEqual(value['result']['unresolved_reference_count'],1);self.assertTrue((target/value['result']['unresolved_references_report']).is_file())

 def test_normalized_internal_reference_and_ambiguous_wiki(self):
  import unicodedata
  name=unicodedata.normalize('NFD','한글')+'.md'
  (self.source/name).write_text('# Shared\n');(self.source/'a.md').write_text('# Shared\n[[한글]]\n[internal](한글.md)\n')
  key=self.start();value=self.wait(key);self.assertEqual(value['phase'],'ready',value.get('error'));self.assertEqual(value['result']['unresolved_reference_count'],0)
  for folder in ('one','two'):
   (self.source/folder).mkdir();(self.source/folder/'same.md').write_text('# Shared\n')
  (self.source/'a.md').write_text('# Shared\n[[same]]\n')
  key=self.start(recursive=True);value=self.wait(key);self.assertEqual(value['state'],'failed');self.assertEqual(value['error'],'NOTE_OPERATIONS_REFERENCE_AMBIGUOUS')

 def test_status_completion_between_database_and_worker_read(self):
  self.fixture(2);key=self.start();self.wait(key);folder=s.folder_for(self.app,key);completed=s.control(folder);reads=[];original=s.control
  def racing(folder,**values):
   if not values and not reads:reads.append(True);return {**completed,'state':'running'}
   return original(folder,**values)
  with patch.object(s,'control',side_effect=racing):value=s.status(self.app,key)
  self.assertEqual(value['state'],'completed');self.assertFalse(value['resume_allowed'])

 def test_long_unbounded_reference_is_explicitly_held(self):
  (self.source/'a.md').write_text('# Same\n[text]('+('x'*50000)+')\n');(self.source/'b.md').write_text('# Same\n')
  key=self.start();value=self.wait(key);self.assertEqual(value['state'],'failed');self.assertIn(value['error'],('NOTE_OPERATIONS_REFERENCE_LIMIT','MD_PATH_INVALID'))

 def test_typo_brackets_and_inline_data_image_do_not_stop_the_scan(self):
  # Converted notes keep a doubled '[[' before an achievement code, and some embed an image as data:.
  (self.source/'a.md').write_text('# 계획\n[[b]]\n“[[10공수01-01]을 지도한다.\n'+'성취기준 설명 '*1500+'\n');(self.source/'b.md').write_text('# B\n')
  (self.source/'c.md').write_text('# 그림\n![](data:image/png;base64,'+'A'*50000+')\n')
  key=self.start();value=self.wait(key);self.assertEqual(value['state'],'completed',value.get('error'))
  self.assertEqual(value['result']['coverage']['analyzed_documents'],3)

 def test_nul_left_in_a_converted_table_does_not_stop_the_scan_and_is_kept(self):
  # Converted notes keep stray NUL characters in table cells; they are ordinary text here.
  (self.source/'a.md').write_text('# A\n[b](b.md)\n');(self.source/'b.md').write_text('# B\n| 칸\x00 | 값\x00 |\n|---|---|\n| 가\x00 | 나 |\n')
  key=self.start();value=self.wait(key);self.assertEqual(value['phase'],'ready',value.get('error'));preview=value['result']
  self.assertEqual(preview['coverage']['analyzed_documents'],2)
  linked=[c for c in preview['candidates'] if c['reason']=='existing_link'][0];self.assertEqual(linked['path'],'b.md')
  base={'preview_id':key,'fingerprint':preview['fingerprint'],'selected_ids':[linked['id']]};reviewed=s.review(self.app,base)
  s.operation(self.app,'notes/structure-start-apply',{**base,'selection_fingerprint':reviewed['selection_fingerprint'],'output_root':str(self.output),'confirm_references':True})
  value=self.wait(key);self.assertEqual(value['state'],'completed',value.get('error'));written=(Path(value['result']['output_root'])/'b.md').read_text()
  self.assertTrue(written.endswith('- [[a]]\n'));self.assertEqual(written.count('\x00'),3)

 def test_links_to_files_that_are_not_there_are_reported_and_the_scan_goes_on(self):
  # Converted notes link images never copied with them, and vault-root wiki paths; nothing is at either path.
  (self.source/'a.md').write_text('# A\n[b](b.md)\n![](a_images/image1.png)\n[표](a_images/table.bin)\n[[_assets/2024/연수 자료.png]]\n[[_assets/2024/없는 노트]]\n')
  (self.source/'b.md').write_text('# B\n')
  key=self.start();value=self.wait(key);self.assertEqual(value['phase'],'ready',value.get('error'));preview=value['result']
  self.assertEqual(preview['unresolved_reference_count'],4)
  self.assertEqual(sorted(r['kind'] for r in preview['unresolved_references']),['attachment','attachment','attachment','markdown'])
  linked=[c for c in preview['candidates'] if c['reason']=='existing_link'][0]
  base={'preview_id':key,'fingerprint':preview['fingerprint'],'selected_ids':[linked['id']]};reviewed=s.review(self.app,base)
  s.operation(self.app,'notes/structure-start-apply',{**base,'selection_fingerprint':reviewed['selection_fingerprint'],'output_root':str(self.output),'confirm_references':True})
  value=self.wait(key);self.assertEqual(value['state'],'completed',value.get('error'));target=Path(value['result']['output_root'])
  self.assertEqual((target/'a.md').read_text(),(self.source/'a.md').read_text());self.assertEqual(value['result']['unresolved_reference_count'],4)

 def test_a_link_whose_file_is_there_under_another_spelling_still_stops(self):
  (self.source/'image.png').write_bytes(b'PNG')
  if not (self.source/'IMAGE.PNG').exists():self.skipTest('case-sensitive file system')
  (self.source/'a.md').write_text('# A\n![](IMAGE.PNG)\n')
  key=self.start();value=self.wait(key);self.assertEqual(value['error'],'NOTE_OPERATIONS_REFERENCE_OUTSIDE_ANALYZED_SCOPE')

 def test_wiki_paths_that_are_there_or_unsafe_still_stop(self):
  # Only a path with nothing at it is reported; a file next to the note, or a path that climbs or is absolute, still stops.
  (self.source/'d/sub').mkdir(parents=True);(self.source/'d/sub/x.png').write_bytes(b'PNG')
  for text in ('[[sub/x.png]]','[[a/../b.png]]','[[/abs/x.png]]'):
   with self.subTest(text):
    (self.source/'d/a.md').write_text('# A\n'+text+'\n')
    key=self.start();value=self.wait(key);self.assertEqual(value['error'],'NOTE_OPERATIONS_REFERENCE_OUTSIDE_ANALYZED_SCOPE')

 def test_candidate_names_link_target_and_selection_can_skip_same_title_evidence(self):
  (self.source/'a.md').write_text('# A\n## Shared1\n[b](b.md)\n');(self.source/'b.md').write_text('# B\n## Shared1\n## Shared2\n');(self.source/'c.md').write_text('# C\n## Shared2\n')
  key=self.start();value=self.wait(key);self.assertEqual(value['phase'],'ready',value.get('error'));preview=value['result']
  self.assertEqual(preview['reason_counts'],{'existing_link':1,'same_folder_heading':2})
  linked=[c for c in preview['candidates'] if c['reason']=='existing_link'][0];self.assertEqual((linked['path'],linked['links']),('b.md',['a']));self.assertIn('[[a]]',linked['addition'])
  base={'preview_id':key,'fingerprint':preview['fingerprint'],'selected_ids':['*']}
  everything=s.review(self.app,base);skipped=s.review(self.app,{**base,'excluded_reasons':['same_folder_heading']})
  self.assertEqual((everything['selected_candidate_count'],skipped['selected_candidate_count']),(3,1));self.assertNotEqual(everything['selection_fingerprint'],skipped['selection_fingerprint'])
  self.assertEqual([c['id'] for c in skipped['candidates']],[linked['id']])
  for bad in ({**base,'excluded_reasons':['unknown']},{**base,'selected_ids':[linked['id']],'excluded_reasons':['same_folder_heading']},{**base,'excluded_reasons':'same_folder_heading'}):
   with self.assertRaises(ValueError):s.review(self.app,bad)
  s.operation(self.app,'notes/structure-start-apply',{**base,'excluded_reasons':['same_folder_heading'],'selection_fingerprint':skipped['selection_fingerprint'],'output_root':str(self.output),'confirm_references':True})
  value=self.wait(key);self.assertEqual(value['state'],'completed',value.get('error'));target=Path(value['result']['output_root'])
  self.assertTrue((target/'b.md').read_text().endswith('- [[a]]\n'));self.assertNotIn('[[c]]',(target/'b.md').read_text());self.assertEqual((target/'c.md').read_text(),(self.source/'c.md').read_text())

if __name__=='__main__':unittest.main()
