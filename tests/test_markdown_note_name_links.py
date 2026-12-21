"""MD→MD keeps [[note]] links as name links instead of hidden hashed copies.
A note published under another name (brand suffix, same-name collision) is
linked by that name; notes outside the converted scope keep the written name.
Synthetic files only."""
import tempfile, unittest, uuid
from pathlib import Path
from unittest.mock import patch
from omniforge import convert as core, library, markdown_passthrough as md

LINKS = '[[수업 계획]] · [[수업 계획|별칭]] · [[수업 계획#목표]] · ![[수업 계획]] · [[범위 밖]]\n'


class NoteNameLinkTests(unittest.TestCase):
    def setUp(self):
        base = core.PROJECT / '.local-runs'; base.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix='md-name-links-', dir=base)
        self.root = Path(self.temp.name).resolve(); self.source = self.root / 'source'; self.source.mkdir()
        self.state = self.root / 'state'; self.output = self.root / 'output'

    def tearDown(self): self.temp.cleanup()

    def put(self, name, text):
        p = self.source / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(text); return p

    def fixture(self):
        self.put('그림.png', 'png')
        self.put('계획/수업 계획.md', '# 수업 계획\n## 목표\n')
        self.put('범위 밖.md', '# 범위 밖\n')
        return self.put('일지.md', '# 일지\n' + LINKS + '![[그림.png]]\n')

    def test_note_links_are_not_copied_and_keep_their_text(self):
        source = self.fixture()
        graph = md.inventory(source, self.source)
        self.assertEqual(sorted(r['path'] for r in graph['files']), ['그림.png', '일지.md'])
        self.assertEqual(graph['note_links'], {'일지.md': {'수업 계획': '계획/수업 계획.md', '범위 밖': '범위 밖.md'}})
        names = {r['path']: 'new/' + str(i) + Path(r['path']).suffix for i, r in enumerate(graph['files'])}
        out = md.rewrite(source.read_text(), graph['main'], names)
        self.assertIn(LINKS, out); self.assertNotIn('![[그림.png]]', out)
        # Editing a linked note's body does not change this note's pinned graph.
        before = graph['sha256']; self.put('계획/수업 계획.md', '# 바뀐 본문\n')
        self.assertEqual(md.inventory(source, self.source)['sha256'], before)
        # Linking to a different note does.
        source.write_text('# 일지\n[[범위 밖]]\n![[그림.png]]\n')
        self.assertNotEqual(md.inventory(source, self.source)['sha256'], before)

    def test_renamed_note_keeps_alias_heading_and_embed(self):
        renamed = md.rewrite(LINKS, '일지.md', {'일지.md': 'x.md'}, {'수업 계획': '수업 계획_omniforge'})
        self.assertEqual(renamed, '[[수업 계획_omniforge|수업 계획]] · [[수업 계획_omniforge|별칭]] · '
                                  '[[수업 계획_omniforge#목표|수업 계획#목표]] · ![[수업 계획_omniforge]] · [[범위 밖]]\n')
        self.assertEqual(md.rewrite('[[계획/수업 계획.md|별칭]]', '일지.md', {'일지.md': 'x.md'},
                                    {'계획/수업 계획.md': '수업 계획_md'}), '[[계획/수업 계획_md.md|별칭]]')

    def test_same_name_notes_in_different_folders_stay_name_links(self):
        source = self.put('일지.md', '[[같은 이름]] [[가/같은 이름|가]]\n')
        self.put('가/같은 이름.md', '# 가'); self.put('나/같은 이름.md', '# 나')
        graph = md.inventory(source, self.source)
        self.assertEqual(graph['note_links'], {'일지.md': {'가/같은 이름': '가/같은 이름.md'}})
        self.assertEqual(md.rewrite(source.read_text(), '일지.md', {'일지.md': 'x.md'}), source.read_text())

    @patch('omniforge.library.MIN_FREE', 1024 * 1024)
    def queue(self, naming, skip=()):
        manager = library.Libraries(self.state); registered = manager.register(str(self.source), str(self.output), True)
        scan = manager.scan(registered['id'])
        documents = manager.page(registered['id'])['documents']
        selected = [d['id'] for d in documents if d['name'] not in skip]
        queue = manager.create_queue(registered['id'], scan['generation'], self.state / 'queues', uuid.uuid4().hex,
                                     order='engine', naming=naming, selected_ids=selected)
        result = library.run_queue(queue, timeout=30)
        self.assertEqual(result['state'], 'finished', result); self.assertNotIn('failed', result['counts'], result)
        return {p.relative_to(self.output).as_posix(): p for p in self.output.rglob('*.md') if '기록_' not in p.parts}

    def test_library_plain_naming_publishes_name_links(self):
        self.fixture()
        notes = self.queue('plain', skip={'범위 밖.md'})
        self.assertEqual(sorted(notes), ['노트/계획/수업 계획.md', '노트/일지.md'])
        self.assertIn(LINKS, notes['노트/일지.md'].read_text())
        self.assertFalse(list(self.output.rglob('markdown-assets')))

    def test_library_brand_naming_follows_published_note_name(self):
        self.fixture()
        notes = self.queue('brand', skip={'범위 밖.md'})
        self.assertIn('노트/계획/수업 계획_omniforge.md', notes)
        text = notes['노트/일지_omniforge.md'].read_text()
        self.assertIn('[[수업 계획_omniforge|수업 계획]] · [[수업 계획_omniforge|별칭]] · '
                      '[[수업 계획_omniforge#목표|수업 계획#목표]] · ![[수업 계획_omniforge]] · [[범위 밖]]', text)

    def test_library_same_folder_collision_follows_suffixed_name(self):
        self.put('수업 계획.md', '# 노트'); self.put('수업 계획.txt', '합성 텍스트\n')
        self.put('일지.md', '[[수업 계획]] ![[수업 계획]]\n')
        notes = self.queue('plain')
        self.assertIn('노트/수업 계획_md.md', notes)
        self.assertIn('[[수업 계획_md|수업 계획]] ![[수업 계획_md]]', notes['노트/일지.md'].read_text())


if __name__ == '__main__':
    unittest.main()
