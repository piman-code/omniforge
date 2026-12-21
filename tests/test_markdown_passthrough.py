"""Synthetic Markdown input, immutable conversion/publication and scoped graphs."""
import base64,hashlib,json,tempfile,unittest,uuid
from pathlib import Path
from unittest.mock import patch
from omniforge import convert as core,documents,batch,library,library_export,markdown_passthrough as md

class MarkdownPassthroughTests(unittest.TestCase):
 def setUp(self):
  base=core.PROJECT/'.local-runs';base.mkdir(exist_ok=True)
  self.temp=tempfile.TemporaryDirectory(prefix='md-preserve-test-',dir=base)
  self.root=Path(self.temp.name).resolve();self.source=self.root/'source';self.source.mkdir();self.state=self.root/'state';self.output=self.root/'output'
 def tearDown(self):self.temp.cleanup()
 def put(self,name,data):
  p=self.source/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data.encode() if isinstance(data,str) else data);return p
 def fixture(self):
  self.put('assets/한 글.png',base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jwz8AAAAASUVORK5CYII='))
  self.put('assets/a/file.bin',b'one');self.put('assets/b/file.bin',b'two')
  self.put('notes/sibling.markdown','# Sibling\n[other](../assets/b/file.bin)\n')
  return self.put('notes/main.md','---\r\ntitle: 원본 유지\r\n---\r\n# 문서\r\n![그림](../assets/한%20글.png?size=1#part)\r\n[첨부](../assets/a/file.bin)\r\n![[sibling.markdown#heading|별칭]]\r\n[외부](https://example.invalid/a?q=1#part)\r\n![외부 이미지](https://example.invalid/image.png?q=1)\r\n<img src="../assets/한%20글.png?size=2#html">\r\n<!-- <img src="missing-comment.png"> -->\r\n```md\r\n![](missing-code.png)\r\n```\r\n`[[missing-inline]]`\r\n')
 def pins(self):return {str(p.relative_to(self.source)):(p.stat().st_ino,p.stat().st_mtime_ns,hashlib.sha256(p.read_bytes()).hexdigest()) for p in self.source.rglob('*') if p.is_file()}
 def test_graph_scope_syntax_and_dependency_profile(self):
  source=self.fixture();pins=self.pins();graph=md.inventory(source,self.source)
  # A linked note is a name link, not a copied dependency; attachments stay pinned.
  self.assertEqual(sorted(r['path'] for r in graph['files']),['assets/a/file.bin','assets/한 글.png','notes/main.md'])
  self.assertEqual(graph['note_links'],{'notes/main.md':{'sibling.markdown':'notes/sibling.markdown'}})
  profile=batch.source_profile(source,source_root=self.source)
  self.assertEqual(profile['engine']['name'],'Local Markdown preservation adapter')
  self.assertEqual(profile['options']['markdown_dependency_sha256'],graph['sha256'])
  names={r['path']:'new/'+str(i)+Path(r['path']).suffix for i,r in enumerate(graph['files'])}
  result=md.rewrite(source.read_bytes().decode(),graph['main'],names)
  self.assertTrue(result.startswith('---\r\ntitle: 원본 유지\r\n---\r\n'))
  self.assertIn('```md\r\n![](missing-code.png)\r\n```',result);self.assertIn('`[[missing-inline]]`',result)
  self.assertIn('https://example.invalid/a?q=1#part',result);self.assertIn('?size=1#part',result);self.assertIn('![[sibling.markdown#heading|별칭]]',result)
  self.assertEqual(pins,self.pins())
  self.put('assets/a/file.bin',b'changed attachment')
  self.assertNotEqual(profile,batch.source_profile(source,source_root=self.source))
 def test_missing_outside_symlink_and_graph_limit_fail_explicitly(self):
  source=self.put('main.md','[missing](missing.bin)')
  with self.assertRaisesRegex(ValueError,'MD_SOURCE_LINK_MISSING'):md.inventory(source,self.source)
  source.write_text('[outside](../outside.bin)')
  with self.assertRaisesRegex(ValueError,'MD_SOURCE_LINK_OUTSIDE_ROOT'):md.inventory(source,self.source)
  external=self.root/'outside.bin';external.write_bytes(b'x');(self.source/'linked.bin').symlink_to(external);source.write_text('[link](linked.bin)')
  with self.assertRaisesRegex(ValueError,'MD_SOURCE_LINK_SYMLINK'):md.inventory(source,self.source)
  source.write_text('# valid')
  with patch.object(md,'MAX_BYTES',1):
   with self.assertRaisesRegex(ValueError,'MD_SOURCE_GRAPH_LIMIT'):md.inventory(source,self.source)
 def test_explicit_generated_root_allowed_descendant_output_still_excluded(self):
  self.put('input.txt','synthetic')
  manager=library.Libraries(self.state)
  first=manager.register(str(self.source),'',True)
  generated=Path(first['output_root']);(generated/'note.md').write_text('# Existing output\n')
  second=manager.register(str(generated),'',True)
  self.assertEqual(second['total'],1)
  (Path(second['output_root'])/'not-input.md').write_text('# newly generated')
  self.assertEqual(manager.scan(second['id'])['total'],1)
  self.assertEqual(manager.scan(first['id'])['total'],1)
  self.assertTrue((generated/'note.md').exists())
 def test_actual_md_conversion_and_publication_preserve_sources_and_repeat(self):
  source=self.fixture();pins=self.pins();original=source.read_bytes();runs=self.root/'runs'
  run,record=documents.convert(source,runs,source_root=self.source,timeout=30)
  self.assertTrue(core.is_complete(run));self.assertEqual(record['processing']['adapter'],'markdown-passthrough')
  self.assertEqual((run/'results/original.md.txt').read_bytes(),original)
  self.assertIn('remote_image_not_fetched_or_verified',record['quality']['review_reasons'])
  self.assertEqual(self.pins(),pins)
  kwargs=dict(library_id='a'*32,document_id='b'*32,relative_path='notes/main.md',profile='obsidian',naming='plain')
  exported=library_export.export_document(run,self.output,**kwargs)
  note=(self.output/exported['note_path']).read_bytes().decode()
  self.assertTrue(note.startswith('---\r\ntitle: 원본 유지\r\n---\r\n'))
  self.assertIn('```md\r\n![](missing-code.png)\r\n```',note)
  self.assertNotIn('자료와 확인할 점',note);self.assertNotIn('# 텍스트 원문',note)
  self.assertIn('https://example.invalid/a?q=1#part',note);self.assertIn('![[sibling.markdown#heading|별칭]]',note)
  self.assertFalse(any(p.suffix=='.markdown' for p in self.output.rglob('*')))
  published_graph=md.inventory(self.output/exported['note_path'],self.output)
  self.assertEqual(len(published_graph['files']),3)
  self.assertEqual(sorted(r['sha256'] for r in published_graph['files'] if not r['markdown']),sorted(r['sha256'] for r in md.inventory(source,self.source)['files'] if not r['markdown']))
  before={str(p.relative_to(self.output)):(p.stat().st_ino,p.stat().st_mtime_ns,hashlib.sha256(p.read_bytes()).hexdigest()) for p in self.output.rglob('*') if p.is_file()}
  again=library_export.export_document(run,self.output,**kwargs);self.assertEqual(again['note_path'],exported['note_path'])
  after={str(p.relative_to(self.output)):(p.stat().st_ino,p.stat().st_mtime_ns,hashlib.sha256(p.read_bytes()).hexdigest()) for p in self.output.rglob('*') if p.is_file()};self.assertEqual(before,after)
  self.assertEqual(pins,self.pins())

 def test_parser_literals_html_and_wiki_resolution(self):
  self.put('a&b.bin',b'html');self.put('other/unique.markdown','# Unique');self.put('root.md','# Root')
  source=self.put('notes/main.md','<!-- <img src="missing.png"> -->\n\\[[example]]\n<img src="../a&amp;b.bin">\n[[unique|alias]] [[root]] [[other/unique]]')
  graph=md.inventory(source,self.source);self.assertEqual(len(graph['files']),2)
  self.assertEqual(graph['note_links'],{'notes/main.md':{'unique':'other/unique.markdown','root':'root.md','other/unique':'other/unique.markdown'}})
  names={r['path']:'new/'+str(i)+Path(r['path']).suffix for i,r in enumerate(graph['files'])}
  out=md.rewrite(source.read_text(),graph['main'],names)
  self.assertIn('<!-- <img src="missing.png"> -->',out);self.assertIn('\\[[example]]',out)
  self.assertIn('[[unique|alias]] [[root]] [[other/unique]]',out)
  # Same-name notes stay name links for Obsidian to resolve; a same-name attachment still fails.
  self.put('duplicate/unique.md','# Another')
  self.assertEqual(md.inventory(source,self.source)['note_links'],{'notes/main.md':{'root':'root.md','other/unique':'other/unique.markdown'}})
  self.put('a/pic.png',b'1');self.put('b/pic.png',b'2');source.write_text('![[pic.png]]')
  with self.assertRaisesRegex(ValueError,'MD_SOURCE_LINK_AMBIGUOUS'):md.inventory(source,self.source)
  source.write_text('<img srcset="a.png 1x, b.png 2x">')
  with self.assertRaisesRegex(ValueError,'MD_SOURCE_LINK_UNSUPPORTED'):md.inventory(source,self.source)
 # This tiny fixture exercises MD queue behavior, not the host's 50 GiB reserve.
 # The independent reserve-stop test below covers the unchanged production guard.
 @patch('omniforge.library.MIN_FREE',1024*1024)
 def test_real_library_queue_md_then_mixed_and_dependency_change(self):
  self.put('asset.bin',b'first');self.put('main.md','# Synthetic note\n[attachment](asset.bin)\n')
  manager=library.Libraries(self.state);registered=manager.register(str(self.source),str(self.output),True)
  def run():
   scan=manager.scan(registered['id'])
   queue=manager.create_queue(registered['id'],scan['generation'],self.state/'queues',uuid.uuid4().hex,order='engine')
   result=library.run_queue(queue,timeout=60)
   self.assertEqual(result['state'],'finished',result)
   if 'failed' in result['counts']:
    with library.database(queue/'queue.sqlite') as db:why=[tuple(r) for r in db.execute('SELECT job_id,state,error FROM attempts')]
    self.fail('queue item failed: %r'%(why,))
   with library.database(queue/'queue.sqlite') as db:
    rows=[dict(r) for r in db.execute('SELECT i.relative_path,i.run_path,i.profile_key,j.state FROM library_items i JOIN jobs j ON j.id=i.job_id')]
   return rows
  first=run();self.assertEqual(len(first),1);self.assertTrue(first[0]['run_path'])
  again=manager.register(str(self.output),'',True)
  self.assertEqual(again['total'],1,manager.page(again['id']))
  self.assertEqual(len(manager.page(again['id'])['documents']),1)
  self.put('ordinary.txt','Synthetic ordinary text.\n');second=run();self.assertEqual(len(second),2)
  mdsecond=next(r for r in second if r['relative_path']=='main.md');self.assertEqual(mdsecond['run_path'],first[0]['run_path'])
  self.put('asset.bin',b'attachment changed only');third=run();mdthird=next(r for r in third if r['relative_path']=='main.md')
  self.assertNotEqual(mdthird['profile_key'],mdsecond['profile_key']);self.assertNotEqual(mdthird['run_path'],mdsecond['run_path'])

 def test_library_storage_reserve_stops_without_conversion_or_source_changes(self):
  self.put('main.md','# Synthetic reserve check\n');pins=self.pins()
  manager=library.Libraries(self.state);registered=manager.register(str(self.source),str(self.output),True)
  scan=manager.scan(registered['id'])
  queue=manager.create_queue(registered['id'],scan['generation'],self.state/'queues',uuid.uuid4().hex,order='engine')
  production_reserve=library.MIN_FREE
  self.assertEqual(production_reserve,50*1024**3)
  # Force the reserve branch regardless of this machine's current free space.
  with patch.object(library,'MIN_FREE',2**100):
   with self.assertRaisesRegex(OSError,'LIBRARY_STORAGE_RESERVE'):library.run_queue(queue,timeout=30)
  self.assertEqual(library.MIN_FREE,production_reserve)
  with library.database(queue/'queue.sqlite') as db:
   self.assertEqual(db.execute('SELECT state FROM control WHERE id=1').fetchone()[0],'stopped')
   self.assertEqual(db.execute('SELECT COUNT(*) FROM attempts').fetchone()[0],0)
  self.assertEqual(self.pins(),pins)
  # The screen can only explain a stop it can name: the reserve keeps its own code, not 'OSError'.
  from omniforge import lifecycle
  self.assertEqual(lifecycle.stop_reason(queue),'LIBRARY_STORAGE_RESERVE')
  self.assertEqual(batch.safe_error(OSError(28,'No space left on device')),'OSError')

if __name__=='__main__':unittest.main()
