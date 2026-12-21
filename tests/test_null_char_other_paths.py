"""Converted notes keep stray NUL characters in table cells; the older cleanup screen and MD passthrough read them as text."""
import tempfile,unittest
from pathlib import Path
from omniforge import markdown_passthrough as md
from omniforge.markdown_privacy import Workspace

NOTE='| 이름 | 연락처\x00 |\n|---|---|\n| 가\x00 | 010-1234-5678 |\n'

class NullCharOtherPathsTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='null-char-');self.root=Path(self.temp.name).resolve()
 def tearDown(self):self.temp.cleanup()

 def test_cleanup_screen_search_reads_a_note_with_nul(self):
  (self.root/'note.md').write_text(NOTE)
  ws=Workspace();scope=ws.open(str(self.root))
  found=ws.search(scope['id'],[scope['documents'][0]['id']],{'kind':'phone','operation':'mask'})
  self.assertEqual(len(found['matches']),1)

 def test_md_passthrough_keeps_nul_and_rewrites_attachments(self):
  (self.root/'pic.png').write_bytes(b'PNG');note=self.root/'a.md';note.write_text(NOTE+'![](pic.png)\n')
  graph=md.inventory(note,self.root);self.assertEqual(sorted(r['path'] for r in graph['files']),['a.md','pic.png'])
  # The note moves to a folder of its own and the picture to another: the link follows, the NULs stay.
  names={'a.md':'notes/a.md','pic.png':'assets/pic.png'}
  self.assertEqual(md.rewrite(note.read_text(),graph['main'],names),NOTE+'![](../assets/pic.png)\n')

if __name__=='__main__':unittest.main()
