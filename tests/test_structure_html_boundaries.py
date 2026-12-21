"""Independent bounded HTML-block parsing regressions, synthetic originals only."""
import unittest
import test_structure_jobs as fixtures
from omniforge import structure_jobs as s

class StructureHtmlBoundaryTests(unittest.TestCase):
 setUp=fixtures.StructureJobsTests.setUp
 tearDown=fixtures.StructureJobsTests.tearDown
 wait=fixtures.StructureJobsTests.wait
 start=fixtures.StructureJobsTests.start
 def run_case(self,content):
  (self.source/'a.md').write_text(content);(self.source/'asset.bin').write_bytes(b'INTERNAL ASSET')
  key=self.start();value=self.wait(key);self.assertEqual(value['phase'],'ready',value.get('error'))
  with s.db(s.folder_for(self.app,key)) as db:refs={r[0] for r in db.execute('SELECT reference FROM refs')}
  self.assertIn('asset.bin',refs);self.assertNotIn('missing.bin',refs)
 def test_large_table_keeps_html_context_and_actual_image(self):
  self.run_case('<table>\n<tr><td>'+('x'*40000)+'[fake](missing.bin)</td></tr>\n<img src="asset.bin">\n</table>\n\nOrdinary text.\n')
 def test_type_six_and_seven_html_end_at_blank_line(self):
  for opener in ('<div>','<custom-element>'):
   with self.subTest(opener=opener):
    self.run_case(opener+'\n'+('x'*40000)+'[fake](missing.bin)\n\n[real](asset.bin)\n')
 def test_script_style_pre_ignore_markdown_and_embedded_fake_image(self):
  for tag in ('script','style','pre'):
   with self.subTest(tag=tag):
    self.run_case('<'+tag+'>\n'+('x'*40000)+'[fake](missing.bin)<img src="missing.bin">\n</'+tag+'>\n\n![real](asset.bin)\n')

if __name__=='__main__':unittest.main()
