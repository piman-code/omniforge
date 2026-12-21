"""Synthetic engine output: tiny tiled image fragments leave, real pictures stay."""
import tempfile,unittest
from pathlib import Path
from omniforge import pdf_image_fragments as fragments

def image(n,box):return {'type':'image','id':n,'page number':1,'bounding box':box,'source':'source_images/imageFile%d.png'%n}

class PdfImageFragmentTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='odl-fragments-test-');self.root=Path(self.temp.name)
  self.payload=self.root/'payload';(self.payload/'source_images').mkdir(parents=True)
  for n in range(1,6):(self.payload/'source_images'/('imageFile%d.png'%n)).write_bytes(b'png%d'%n)
  # imageFile5 is written by the engine but never linked or listed.
  self.document={'number of pages':1,'kids':[image(1,[0,0,1.9,1.9]),image(2,[10,10,566,264]),
   {'type':'table','kids':[{'type':'table cell','kids':[image(3,[0,0,8,11.9]),{'type':'paragraph','content':'본문'}]}]},
   image(4,[0,0,11.9,40])]}
  self.markdown=('![image 1](<source_images/imageFile1.png>)\n\n제목\n\n![image 2](<source_images/imageFile2.png>)\n\n'
   '|칸|\n|---|\n|![image 3](<source_images/imageFile3.png>)<br><br>본문<br><br>|\n\n![image 4](source_images/imageFile4.png)\n')
 def tearDown(self):self.temp.cleanup()
 def test_only_elements_small_on_both_sides_are_fragments(self):
  self.assertEqual(fragments.fragment_sources(self.document),{'source_images/imageFile1.png','source_images/imageFile3.png'})
 def test_prune_keeps_text_and_real_pictures_and_moves_files_without_deleting(self):
  markdown,document,report=fragments.prune(self.markdown,self.document,self.payload,self.root/'held')
  self.assertEqual(report,{'min_side_pt':12.0,'fragment_elements':2,'links_removed':2,'files_moved_out':3})
  self.assertNotIn('imageFile1',markdown);self.assertNotIn('imageFile3',markdown)
  for kept in ('제목','본문','<source_images/imageFile2.png>','(source_images/imageFile4.png)'):self.assertIn(kept,markdown)
  self.assertNotIn('\n\n\n',markdown)
  self.assertEqual(sorted(p.name for p in (self.payload/'source_images').iterdir()),['imageFile2.png','imageFile4.png'])
  self.assertEqual(sorted(p.name for p in (self.root/'held').iterdir()),['imageFile1.png','imageFile3.png','imageFile5.png'])
  sources=[]
  def visit(value):
   if isinstance(value,dict):
    if value.get('type')=='image':sources.append(value['source'])
    for item in value.values():visit(item)
   elif isinstance(value,list):
    for item in value:visit(item)
  visit(document);self.assertEqual(sources,['source_images/imageFile2.png','source_images/imageFile4.png'])
  self.assertEqual(len(self.document['kids']),4,'input document is not mutated')
 def test_without_fragments_text_stays_and_only_unused_engine_files_move(self):
  document={'kids':[image(2,[10,10,566,264])]};markdown='![image 2](<source_images/imageFile2.png>)\n'
  result=fragments.prune(markdown,document,self.payload,self.root/'held')
  self.assertIs(result[1],document);self.assertEqual(result[0],markdown)
  self.assertEqual(result[2],{'min_side_pt':12.0,'fragment_elements':0,'links_removed':0,'files_moved_out':4})
  self.assertEqual([p.name for p in (self.payload/'source_images').iterdir()],['imageFile2.png'])
 def test_document_without_images_moves_nothing(self):
  result=fragments.prune('본문\n',{'kids':[{'type':'paragraph','content':'본문'}]},self.payload,self.root/'held')
  self.assertEqual(result[2]['files_moved_out'],0);self.assertFalse((self.root/'held').exists())

if __name__=='__main__':unittest.main()
