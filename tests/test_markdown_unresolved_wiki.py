"""MD→MD conversion keeps an unresolved [[link]] as written instead of failing the whole note.
Resolvable wiki links are still relocated; a missing ordinary link still fails. Synthetic files only."""
import tempfile, unittest
from pathlib import Path
from omniforge import convert as core, documents, markdown_passthrough as md


class UnresolvedWikiTests(unittest.TestCase):
    def setUp(self):
        base = core.PROJECT / '.local-runs'; base.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix='md-unresolved-wiki-', dir=base)
        self.root = Path(self.temp.name).resolve(); self.source = self.root / 'source'; self.source.mkdir()

    def tearDown(self): self.temp.cleanup()

    def put(self, name, text):
        p = self.source / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(text); return p

    def test_unresolved_wiki_link_is_kept_and_the_note_converts(self):
        self.put('그림.png', 'png')
        source = self.put('수업/계획.md', '# 계획\n[[아직 안 쓴 노트]] · [[아직 안 쓴 노트|별칭]] · ![[그림.png]]\n')
        graph = md.inventory(source, self.source)
        self.assertEqual(sorted(r['path'] for r in graph['files']), ['그림.png', '수업/계획.md'])
        names = {r['path']: 'new/' + str(i) + Path(r['path']).suffix for i, r in enumerate(graph['files'])}
        out = md.rewrite(source.read_text(), graph['main'], names)
        self.assertIn('[[아직 안 쓴 노트]]', out); self.assertIn('[[아직 안 쓴 노트|별칭]]', out)
        self.assertNotIn('![[그림.png]]', out)
        run, record = documents.convert(source, self.root / 'runs', source_root=self.source, timeout=30)
        self.assertTrue(core.is_complete(run)); self.assertEqual(record['processing']['adapter'], 'markdown-passthrough')

    def test_missing_ordinary_link_still_fails(self):
        source = self.put('main.md', '[없는 첨부](missing.bin)')
        with self.assertRaisesRegex(ValueError, 'MD_SOURCE_LINK_MISSING'): md.inventory(source, self.source)
