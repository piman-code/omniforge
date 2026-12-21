"""Synthetic receipt-role filtering; modified and unrelated user inputs stay visible."""
import contextlib,hashlib,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from omniforge import library,library_export

class GeneratedAssetsScanTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name).resolve();self.state=self.root/'state';self.output=self.root/'output';self.output.mkdir();self.queue=self.state/'queues'/'run-001';self.queue.mkdir(parents=True)
  self.rows=[];self.pin_calls=[]
  class DB:
   def execute(db,*args):return db
   def fetchall(db):return self.rows
  @contextlib.contextmanager
  def database(queue):yield DB()
  def pin(queue,job,receipt,*args):
   self.pin_calls.append(job)
   if not receipt.pop('trusted',False):raise ValueError('LIBRARY_EXPORT_PIN_CHANGED')
  self.patches=[patch.object(library,'load_binding',return_value={'config':{'output_root':str(self.output)}}),patch.object(library,'provenance_database',database),patch.object(library,'verified_export_pin',pin)]
  for p in self.patches:p.start()
 def tearDown(self):
  for p in reversed(self.patches):p.stop()
  self.temp.cleanup()
 def file(self,name,data):
  p=self.output/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
  return {'path':name,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
 def receipt(self,note,files,trusted=True):
  value={'schema':library_export.SCHEMA,'note_path':note,'files':files,'trusted':trusted}
  self.rows.append({'job_id':'DOC'+str(len(self.rows)).zfill(6),'export_json':json.dumps(value),'run_path':'run','profile_key':'profile'})
 def test_edited_independent_and_main_files_retained(self):
  note=self.file('note.md',b'note');asset=self.file('assets/image.png',b'original');edited=self.file('assets/edited.png',b'old');self.file('independent.png',b'user');self.receipt('note.md',[note,asset,edited]);self.file('assets/edited.png',b'new')
  self.assertEqual(set(library_export.authenticated_generated_assets(self.state,self.output)),{'assets/image.png'})
 def test_scan_pin_detects_same_name_replacement_and_edit(self):
  name='assets/image.png';asset=self.file(name,b'original');self.receipt('note.md',[asset])
  roles=library_export.authenticated_generated_assets(self.state,self.output)
  def stamp():
   x=(self.output/name).stat();return (x.st_dev,x.st_ino,x.st_size,x.st_mtime_ns,x.st_ctime_ns)
  self.assertIn(stamp(),roles[name]);self.file(name,b'changed!');self.assertNotIn(stamp(),roles[name])
 def test_untrusted_receipt_cannot_hide_user_file(self):
  asset=self.file('user.png',b'user');self.receipt('missing.md',[asset],False)
  self.assertEqual(set(library_export.authenticated_generated_assets(self.state,self.output)),set())
 def test_overlapping_subtree_and_primary_role_priority(self):
  a=self.file('sub/linked.md',b'linked');b=self.file('main.md',b'main');c=self.file('sub/image.png',b'image');self.receipt('main.md',[a,b,c]);self.receipt('sub/linked.md',[a,c])
  self.assertEqual(set(library_export.authenticated_generated_assets(self.state,self.output/'sub')),{'image.png'})
 def test_native_korean_subtree_spelling_keeps_authenticated_role(self):
  import unicodedata
  name='한글/첨부.png';asset=self.file(name,b'image');self.receipt('note.md',[asset])
  selected=self.output/unicodedata.normalize('NFD','한글')
  if not selected.is_dir():self.skipTest('filesystem does not alias NFC/NFD names')
  self.assertEqual(set(library_export.authenticated_generated_assets(self.state,selected)),{'첨부.png'})
 def test_unrelated_output_never_verifies_receipts(self):
  independent=self.root/'unrelated';independent.mkdir();self.receipt('note.md',[])
  self.assertEqual(set(library_export.authenticated_generated_assets(self.state,independent)),set());self.assertFalse(self.pin_calls)
 def test_symlink_artifact_is_not_hidden(self):
  source=self.file('real.png',b'bytes');(self.output/'link.png').symlink_to(self.output/'real.png');self.receipt('note.md',[{**source,'path':'link.png'}])
  self.assertEqual(set(library_export.authenticated_generated_assets(self.state,self.output)),set())

if __name__=='__main__':unittest.main()
