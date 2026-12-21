"""Synthetic opt-in external attachment omission; real staged copy and resume."""
import hashlib,json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from test_note_operations import App
from omniforge import note_operations as n,note_jobs as jobs

class ExternalAssetsTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='note-external-');self.root=Path(self.temp.name).resolve();self.app=App(self.root)
  self.source=self.root/'source';self.source.mkdir();self.output=self.root/'output';self.output.mkdir()
  self.external=self.root/'external.bin';self.external.write_bytes(b'SYNTHETIC EXTERNAL DO NOT READ')
 def tearDown(self):
  self.app.markdown_batch.close();self.temp.cleanup()
 def fixture(self,ref='../external.bin'):
  (self.source/'inside.bin').write_bytes(b'internal exact')
  self.text='# Shared\nOriginal sentence preserved.\n[attachment]('+ref+')\n[inside](inside.bin)\n```md\n[example](../../fake.bin)\n```\n'
  (self.source/'a.md').write_text(self.text);(self.source/'b.md').write_text('# Shared\nOriginal B.\n')
 def preview(self,enabled=True):return n.structure_preview(self.app,{'root':str(self.source),'skip_external_assets':enabled})
 def selected(self,p):
  ids=[next(c['id'] for c in p['candidates'] if c['path']=='a.md')]
  b={'preview_id':p['preview_id'],'fingerprint':p['fingerprint'],'selected_ids':ids};r=n.review(self.app,b)
  return r,{**b,'selection_fingerprint':r['selection_fingerprint'],'output_root':str(self.output),'confirm_references':True}
 def pins(self):return {p.name:(p.stat().st_ino,p.stat().st_mtime_ns,hashlib.sha256(p.read_bytes()).hexdigest()) for p in self.source.iterdir()}
 def test_default_strict_and_invalid_option(self):
  self.fixture()
  with self.assertRaisesRegex(ValueError,'ASSET_OUTSIDE_ROOT'):n.structure_preview(self.app,{'root':str(self.source)})
  with self.assertRaisesRegex(ValueError,'OPTIONS_INVALID'):self.preview('yes')
 def test_copy_preserves_sentences_links_internal_assets_and_report(self):
  self.fixture();before=self.pins();external_stat=self.external.stat();original=n.pin
  def guarded(root,name,*limit):
   self.assertTrue(Path(root)==self.source or self.output in Path(root).parents or Path(root)==self.output)
   self.assertNotIn('..',Path(name).parts);return original(root,name,*limit)
  with patch.object(n,'pin',side_effect=guarded):
   p=self.preview();r,b=self.selected(p);out=n.apply(self.app,b)
  self.assertEqual(p['excluded_asset_count'],1);self.assertEqual(p['excluded_assets'],r['excluded_assets']);self.assertEqual(r['excluded_assets'],out['excluded_assets'])
  target=Path(out['output_root']);self.assertEqual((target/'a.md').read_text(),self.text+'\n\n- [[b]]\n')
  self.assertEqual((target/'inside.bin').read_bytes(),b'internal exact');self.assertFalse((target/'external.bin').exists())
  report=json.loads((target/out['excluded_assets_report']).read_text());self.assertFalse(report['external_files_read']);self.assertEqual(report['excluded_assets'],out['excluded_assets'])
  private=n.state_root(self.app)/p['preview_id'];publication=json.loads((private/'publication.json').read_text());self.assertIn(out['excluded_assets_report'],publication['files'])
  self.assertEqual(self.pins(),before);self.assertEqual(self.external.stat(),external_stat)
 def test_internal_missing_absolute_symlink_and_changed_remain_strict(self):
  for ref in ['missing.bin','missing.md','/absolute.bin']:
   with self.subTest(ref=ref):
    self.fixture(ref)
    with self.assertRaises((ValueError,OSError)):self.selected(self.preview())
  self.fixture();p=self.preview();r,b=self.selected(p);(self.source/'inside.bin').write_bytes(b'changed')
  with self.assertRaisesRegex(ValueError,'ASSET_CHANGED'):n.apply(self.app,b)
  self.fixture('link.bin');(self.source/'link.bin').symlink_to(self.external)
  with self.assertRaises((ValueError,OSError)):self.preview()
 def test_zero_exclusions_has_no_report_and_preview_tamper_rejected(self):
  self.fixture('inside.bin');p=self.preview();r,b=self.selected(p);self.assertEqual(r['excluded_asset_count'],0)
  out=n.apply(self.app,b);self.assertIsNone(out['excluded_assets_report']);self.assertEqual(set(x.name for x in Path(out['output_root']).iterdir()),{'a.md','b.md','inside.bin'})
  self.fixture();p=self.preview();r,b=self.selected(p);folder=n.state_root(self.app)/p['preview_id'];record=json.loads((folder/'preview.json').read_text());record['skip_external_assets']=False;(folder/'preview.json').write_bytes(n.encoded(record))
  with self.assertRaisesRegex(ValueError,'PREVIEW_STALE'):n.apply(self.app,b)
 def test_publication_recovery_keeps_report_and_option(self):
  self.fixture();p=self.preview();r,b=self.selected(p);real=n.write
  def crash(root,name,raw):
   if name=='completed.json':raise OSError('synthetic crash after publish')
   return real(root,name,raw)
  with patch.object(n,'write',side_effect=crash),self.assertRaises(OSError):n.apply(self.app,b)
  out=n.apply(self.app,b);self.assertTrue(out['recovered']);self.assertTrue(out['skip_external_assets']);self.assertTrue((Path(out['output_root'])/out['excluded_assets_report']).is_file())
 def test_report_name_collision_and_recovery_tamper(self):
  from types import SimpleNamespace
  report_name='외부첨부-제외내역-'+('a'*32)+'.json'
  self.fixture();self.text+='[original report]('+report_name+')\n';(self.source/'a.md').write_text(self.text);(self.source/report_name).write_bytes(b'preserved existing attachment')
  with patch.object(n.uuid,'uuid4',return_value=SimpleNamespace(hex='a'*32)):p=self.preview()
  r,b=self.selected(p);real=n.write
  def crash(root,name,raw):
   if name=='completed.json':raise OSError('synthetic crash')
   return real(root,name,raw)
  with patch.object(n,'write',side_effect=crash),self.assertRaises(OSError):n.apply(self.app,b)
  receipt=json.loads((n.state_root(self.app)/p['preview_id']/'publication.json').read_text());target=Path(receipt['output_parent'])/receipt['target'];report=receipt['result']['excluded_assets_report']
  self.assertNotEqual(report,report_name);self.assertEqual((target/report_name).read_bytes(),b'preserved existing attachment')
  (target/report).write_text('{}')
  with self.assertRaisesRegex(ValueError,'PUBLICATION_UNCERTAIN'):n.apply(self.app,b)
 def test_external_markdown_shape_parent_guidance_and_internal_chain(self):
  nested=self.source/'category';nested.mkdir();outside=self.root/'DIR';outside.mkdir()
  (outside/'FILE.md').write_bytes(b'SYNTHETIC OUTSIDE MD MUST NOT READ')
  original=('# Shared\r\nOriginal category sentence.\r\n'
            '[outside MD](../../DIR/FILE.md)\r\n'
            '[outside markdown](../../../DIR/FILE.markdown)\r\n'
            '[unknown](../../DIR/FILE)\r\n'
            '[[../../DIR/WIKI.md#anchor|alias]]\r\n'
            '[[../../DIR/UNTYPED|alias]]\r\n'
            '[inside](inside.md)\r\n'
            '```md\r\n[example](../../NOT-A-REAL/FILE.md)\r\n[[../../FAKE]]\r\n```\r\n')
  (nested/'a.md').write_bytes(original.encode());(nested/'b.md').write_text('# Shared\nPeer.\n')
  (nested/'inside.md').write_text('# Inner\n[more](leaf.md)\n');(nested/'leaf.md').write_text('# Leaf\n[asset](asset.bin)\n');(nested/'asset.bin').write_bytes(b'INTERNAL EXACT')
  before={str(x.relative_to(self.source)):(x.stat().st_ino,x.stat().st_mtime_ns,hashlib.sha256(x.read_bytes()).hexdigest()) for x in self.source.rglob('*') if x.is_file()}
  with self.assertRaisesRegex(ValueError,'ASSET_OUTSIDE_ROOT'):n.structure_preview(self.app,{'root':str(self.source),'parent_guidance':True})
  real=n.pin
  def guarded(root,name,*limit):
   self.assertNotIn('..',Path(name).parts);self.assertNotEqual(Path(root),outside)
   return real(root,name,*limit)
  with patch.object(n,'pin',side_effect=guarded):
   p=n.structure_preview(self.app,{'root':str(self.source),'parent_guidance':True,'skip_external_assets':True})
   self.assertEqual(p['excluded_asset_count'],5)
   self.assertEqual(sorted(x['kind'] for x in p['excluded_assets']),['markdown','markdown','markdown','unknown','unknown'])
   ids=[next(x['id'] for x in p['candidates'] if x['path']=='category/a.md')]
   b={'preview_id':p['preview_id'],'fingerprint':p['fingerprint'],'selected_ids':ids};review=n.review(self.app,b)
   self.assertIn('category/inside.md',review['supporting_documents']);self.assertIn('category/leaf.md',review['supporting_documents'])
   out=n.apply(self.app,{**b,'selection_fingerprint':review['selection_fingerprint'],'output_root':str(self.output),'confirm_references':True})
  target=Path(out['output_root']);self.assertTrue((target/'category/a.md').read_bytes().startswith(original.encode()))
  self.assertEqual((target/'category/asset.bin').read_bytes(),b'INTERNAL EXACT')
  self.assertEqual(out['excluded_assets'],review['excluded_assets']);report=json.loads((target/out['excluded_assets_report']).read_text());self.assertEqual(report['excluded_assets'],out['excluded_assets'])
  self.assertEqual({str(x.relative_to(self.source)):(x.stat().st_ino,x.stat().st_mtime_ns,hashlib.sha256(x.read_bytes()).hexdigest()) for x in self.source.rglob('*') if x.is_file()},before)
 def test_only_selected_documents_external_links_reported_and_ambiguous_internal_strict(self):
  self.fixture('../outside.md');(self.source/'b.md').write_text('# Shared\n[other](../unselected.markdown)\n');(self.source/'unrelated.md').write_text('# Unrelated\n[unselected](../unselected2.md)\n')
  p=self.preview();r,b=self.selected(p);self.assertEqual(p['excluded_asset_count'],3);self.assertEqual(r['excluded_asset_count'],2)
  out=n.apply(self.app,b);self.assertEqual(out['excluded_asset_count'],2);self.assertNotIn('unrelated.md',[x['document'] for x in out['excluded_assets']])
  for folder in ('x','y'):
   (self.source/folder).mkdir();(self.source/folder/'duplicate.md').write_text('# Duplicate')
  (self.source/'a.md').write_text('# Shared\n[[duplicate]]\n[external](../outside.md)')
  p=self.preview()
  with self.assertRaisesRegex(ValueError,'REFERENCE_OUTSIDE_ANALYZED_SCOPE'):self.selected(p)
 def test_cancel_resume_staged_files_and_report(self):
  self.fixture();p=self.preview();r,b=self.selected(p);real=jobs.completed_file;trigger=[]
  def cancel(path):
   real(path)
   if not trigger:
    trigger.append(True);jobs.update(self.app,p['preview_id'],cancel=1);jobs.checkpoint()
  with patch.object(jobs,'completed_file',side_effect=cancel):
   jobs.operation(self.app,'notes/start-apply',b)
   value=self.wait(p['preview_id'])
  self.assertEqual(value['state'],'cancelled',value)
  folder=n.state_root(self.app)/p['preview_id'];stage=Path(json.loads((folder/'copy-stage.json').read_text())['stage'])
  pins={str(x.relative_to(stage)):(x.stat().st_ino,x.stat().st_mtime_ns,hashlib.sha256(x.read_bytes()).hexdigest()) for x in stage.rglob('*') if x.is_file()}
  jobs.operation(self.app,'notes/resume',{'preview_id':p['preview_id']});value=self.wait(p['preview_id']);self.assertEqual(value['state'],'completed',value)
  result=value['result'];target=Path(result['output_root']);self.assertTrue((target/result['excluded_assets_report']).is_file())
  for name,pin in pins.items():
   x=target/name;self.assertEqual((x.stat().st_ino,x.stat().st_mtime_ns,hashlib.sha256(x.read_bytes()).hexdigest()),pin)
 def wait(self,key):
  for _ in range(1000):
   value=jobs.status(self.app,key)
   if not value['worker_active']:return value
   time.sleep(.01)
  self.fail('worker timeout')

if __name__=='__main__':unittest.main()
