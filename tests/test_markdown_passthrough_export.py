"""Verified synthetic MD packaging preserves source syntax and immutable bytes."""
import hashlib,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from omniforge import bundles,note_package

class MarkdownPassthroughExportTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name).resolve();self.run=self.root/'run';self.results=self.run/'results';self.results.mkdir(parents=True)
  self.original=b'---\r\ntitle: unchanged\r\n---\r\n# Heading\r\n[[other#part|alias]]\r\n```md\r\n![](fake.png)\r\n```\r\n'
  self.files={'source.md':self.original,'original.md.txt':self.original,'markdown-assets/other.md':b'# Other\n','markdown-assets/image.png':b'png-synthetic','markdown-evidence.json':json.dumps({'schema':'omniforge.markdown-passthrough.v1'}).encode(),'private.reference.local':b'private-not-exported'}
  self.manifest={'source_id':'sha256:'+hashlib.sha256(self.original).hexdigest(),'processing':{'adapter':'markdown-passthrough','actual_engine':'local-md'},'quality':{'status':'review'},'artifacts':[{'path':name,'sha256':hashlib.sha256(data).hexdigest()} for name,data in self.files.items()]}
  for name,data in self.files.items():p=self.results/name;p.parent.mkdir(exist_ok=True);p.write_bytes(data)
  self.save_manifest();self.project=patch.object(bundles.core,'PROJECT',self.root);self.complete=patch.object(bundles.core,'is_complete',return_value=True);self.project.start();self.complete.start()
 def tearDown(self):self.complete.stop();self.project.stop();self.temp.cleanup()
 def save_manifest(self):(self.results/'manifest.json').write_text(json.dumps(self.manifest))
 def test_both_profiles_keep_syntax_and_archive_bytes(self):
  for profile in ('default','obsidian'):
   _,files,meta=bundles.collect(self.run,profile=profile)
   self.assertEqual(files['source.md'],self.original);self.assertEqual(files['original.md.txt'],self.original)
   self.assertNotIn('private.reference.local',files);self.assertTrue(meta['markdown_passthrough'])
   projected,public=note_package.project(files,meta,policy='directory')
   self.assertEqual(projected['source.md'],self.original);self.assertEqual(projected['original.md.txt'],self.original)
   self.assertEqual(public['reading_note'],'source.md');self.assertNotIn('자료와 확인할 점',projected['source.md'].decode())
   self.assertTrue(all(m['original']==m['output'] for m in public['asset_mapping']))
 def test_library_publication_relocates_links_and_reuses_without_overwrite(self):
  from omniforge import library_export
  body=b'# Heading\n[[markdown-assets/other.md#part|alias]]\n![image](markdown-assets/image.png)\n'
  (self.results/'source.md').write_bytes(body)
  for entry in self.manifest['artifacts']:
   if entry['path']=='source.md':entry['sha256']=hashlib.sha256(body).hexdigest()
  self.save_manifest()
  kwargs=dict(library_id='a'*32,document_id='b'*32,relative_path='notes/example.md',profile='obsidian',naming='plain')
  destination=self.root/'published'
  result=library_export.export_document(self.run,destination,**kwargs)
  note=(destination/result['note_path']).read_text()
  self.assertIn('# Heading\n',note);self.assertNotIn('자료와 확인할 점',note)
  mapping={x['original']:x['output'] for x in result['mapping']}
  self.assertEqual((destination/mapping['original.md.txt']).read_bytes(),self.original)
  self.assertEqual((destination/mapping['markdown-assets/other.md']).read_bytes(),b'# Other\n')
  self.assertEqual((destination/mapping['markdown-assets/image.png']).read_bytes(),b'png-synthetic')
  self.assertIn('#part|alias]]',note)
  import posixpath
  target=posixpath.relpath(mapping['markdown-assets/other.md'],posixpath.dirname(result['note_path']))
  self.assertIn('[['+target+'#part|alias]]',note)
  pins={str(p.relative_to(destination)):(p.stat().st_ino,p.stat().st_mtime_ns,hashlib.sha256(p.read_bytes()).hexdigest()) for p in destination.rglob('*') if p.is_file()}
  library_export.export_document(self.run,destination,**kwargs)
  self.assertEqual(pins,{str(p.relative_to(destination)):(p.stat().st_ino,p.stat().st_mtime_ns,hashlib.sha256(p.read_bytes()).hexdigest()) for p in destination.rglob('*') if p.is_file()})
 def test_markdown_extension_dependency_links_relocated_at_publication(self):
  from omniforge import library_export
  import posixpath
  from urllib.parse import unquote
  for index,extension in enumerate(('.markdown','.MARKDOWN')):
   with self.subTest(extension=extension):
    dependency='markdown-assets/nested'+extension
    body=('[linked]('+dependency+')\n').encode()
    nested=b'# Nested\n![image](image.png)\n[[other.md#part|alias]]\n'
    (self.results/'source.md').write_bytes(body);(self.results/dependency).write_bytes(nested)
    self.manifest['artifacts']=[a for a in self.manifest['artifacts'] if not a['path'].lower().endswith('.markdown')]
    for a in self.manifest['artifacts']:
     if a['path']=='source.md':a['sha256']=hashlib.sha256(body).hexdigest()
    self.manifest['artifacts'].append({'path':dependency,'sha256':hashlib.sha256(nested).hexdigest()});self.save_manifest()
    destination=self.root/('markdown-published-'+str(index))
    result=library_export.export_document(self.run,destination,library_id='a'*32,document_id='b'*32,relative_path='notes/example.md',profile='obsidian',naming='plain')
    mapping={x['original']:x['output'] for x in result['mapping']}
    output=(destination/mapping[dependency]).read_text()
    parent=posixpath.dirname(mapping[dependency])
    image=posixpath.relpath(mapping['markdown-assets/image.png'],parent)
    sibling=posixpath.relpath(mapping['markdown-assets/other.md'],parent)
    self.assertIn('![image]('+image+')',unquote(output))
    self.assertIn('[['+sibling+'#part|alias]]',output)
    self.assertEqual((destination/mapping['markdown-assets/image.png']).read_bytes(),b'png-synthetic')
    self.assertEqual((destination/mapping['original.md.txt']).read_bytes(),self.original)
 def test_modified_dependency_rejected(self):
  (self.results/'markdown-assets/other.md').write_bytes(b'changed')
  with self.assertRaisesRegex(ValueError,'BUNDLE_RESULT_CHANGED'):bundles.collect(self.run)
 def test_original_source_hash_contract_rejected(self):
  self.manifest['source_id']='sha256:'+'0'*64;self.save_manifest()
  with self.assertRaisesRegex(ValueError,'MARKDOWN_PASSTHROUGH_CONTRACT_INVALID'):bundles.collect(self.run)
 def test_wrong_engine_marker_rejected(self):
  self.manifest['processing']['actual_engine']='local-txt';self.save_manifest()
  with self.assertRaisesRegex(ValueError,'MARKDOWN_PASSTHROUGH_CONTRACT_INVALID'):bundles.collect(self.run)
 def test_budget_checked_before_dependency_read(self):
  with self.assertRaisesRegex(ValueError,'LIBRARY_OUTPUT_PACKAGE_LIMIT'):bundles.collect(self.run,byte_budget=1)
 def test_original_profile_contract_unaffected(self):
  with self.assertRaisesRegex(ValueError,'COLLECTION_READING_NOTE_CONTRACT'):
   note_package.project({'source.md':b'# ordinary'}, {'reading_note':'source.md','profile':'obsidian'})

if __name__=='__main__':unittest.main()
