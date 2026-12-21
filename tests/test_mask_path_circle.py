"""Masked names use '○' in file, folder and attachment names and in note bodies.

'*' cannot appear in Windows or FAT/exFAT names, is a shell glob and is
Markdown emphasis in a body. Link targets follow the renamed path, while
prose and wiki aliases are masked as body text with the same '○'. A phone
type mask keeps '*' in a body and takes the path form in a name. All data
is synthetic.
"""
from pathlib import Path
import unittest
from urllib.parse import unquote
from unittest.mock import patch
import test_note_operations as base
from omniforge import markdown_batch as mb, note_operations as notes, note_path_transaction as tx

C = mb.PATH_MASK


def rule(needle, style='middle', kind='literal'):
    return {'mode': 'mask', 'operation': 'mask', 'pattern_kind': kind, 'needle': needle, 'query': needle,
            'mask_style': style, 'ignore_whitespace': False, 'replacement': ''}


class RenameUnitTests(unittest.TestCase):
    def test_circle_for_every_star_style_and_name_length(self):
        for needle, style, expected in [('홍길동', 'middle', f'홍{C}동'), ('홍길동', 'last', f'홍길{C}'), ('홍길동', 'first', f'홍{C}{C}'),
                                        ('홍길', 'middle', f'홍{C}'), ('홍길', 'last', f'홍{C}'), ('홍', 'middle', C),
                                        ('남궁민수', 'middle', f'남{C}{C}수')]:
            with self.subTest(needle=needle, style=style):
                self.assertEqual(notes.rename(f'{needle} 상담', [rule(needle, style)]), (f'{expected} 상담', 1))

    def test_marker_styles_have_no_star_and_stay(self):
        for style, expected in [('type', '(이름)'), ('all', '(가림)'), ('marker', '(가림)')]:
            self.assertEqual(notes.rename('홍길동 상담', [rule('홍길동', style)])[0], f'{expected} 상담')

    def test_phone_type_mask_in_a_name_uses_circles(self):
        phone = {**rule('', 'type', 'phone')}
        self.assertEqual(notes.rename('010-1234-5678 상담', [phone])[0], f'010-{C*4}-{C*4} 상담')

    def test_typed_replacement_keeps_its_own_star(self):
        typed = {'mode': 'replace', 'operation': 'replace', 'needle': '홍길동', 'query': '홍길동', 'replacement': 'A*B', 'ignore_whitespace': False}
        self.assertEqual(notes.rename('홍길동 상담', [typed])[0], 'A*B 상담')


class CirclePathTests(unittest.TestCase):
    tearDown = base.NotesTests.tearDown; write = base.NotesTests.write; call = base.NotesTests.call; review = base.NotesTests.review

    def setUp(self):
        base.NotesTests.setUp(self); self.app._note_backup_root = self.root/'synthetic-private-backups'; self.app._note_backup_root.mkdir(mode=0o700)

    def data(self, name='홍길동'):
        self.write(f'{name} 수업/{name} 보고서.md', f'{name}의 기록\n![그림](<{name} 사진.png>)\n')
        self.write('안내.md', f'{name} 안내\n[[{name} 보고서]]\n[[{name} 수업/{name} 보고서|{name} 보고]]\n'
                   f'[링크](<{name} 수업/{name} 보고서.md>)\n![[{name} 사진.png]]\n')
        self.write(f'{name} 수업/{name} 사진.png', b'PNG ORIGINAL')

    def run_preview(self, needle='홍길동', mode='replace', protect=True):
        manager = self.app.markdown_batch; scope = manager.open(str(self.source), True)
        job = manager.preview(scope['id'], {'all': True}, [{'mode': 'mask', 'pattern_kind': 'literal', 'needle': needle, 'mask_style': 'middle'}], protect_syntax=protect)
        import time
        for _ in range(500):
            if manager.status(job['id'])['state'] not in ('queued', 'reading'): break
            time.sleep(.01)
        return self.call('rename-preview', job_id=job['id'], include_body=True, include_filenames=True, include_folders=True,
                         include_attachments=True, save_mode=mode)

    def apply(self, p):
        ids, r = self.review(p)
        return self.call('apply', preview_id=p['preview_id'], fingerprint=p['fingerprint'], selected_ids=ids, selection_fingerprint=r['selection_fingerprint'],
                         confirm_references=True, **({'confirm_replace': True} if p['save_mode'] == 'replace' else {'output_root': str(self.output)}))

    def test_names_circle_body_star_links_follow_and_rollback(self):
        self.data(); before = tx.snapshot(self.source); p = self.run_preview()
        # The preview's "after" names are the exact names the apply creates.
        shown = {c['path']: c['target'] for c in p['candidates'] if c['target'] != c['path']}
        self.assertEqual(shown['홍길동 수업'], f'홍{C}동 수업')
        self.assertEqual(shown['홍길동 수업/홍길동 보고서.md'], f'홍{C}동 수업/홍{C}동 보고서.md')
        self.assertEqual(shown['홍길동 수업/홍길동 사진.png'], f'홍{C}동 수업/홍{C}동 사진.png')
        self.assertFalse(any('*' in t for t in shown.values()))
        result = self.apply(p); self.assertEqual(result['state'], 'completed')
        folder = self.source/f'홍{C}동 수업'
        self.assertEqual(sorted(x.name for x in folder.iterdir()), [f'홍{C}동 보고서.md', f'홍{C}동 사진.png'])
        self.assertEqual((folder/f'홍{C}동 사진.png').read_bytes(), b'PNG ORIGINAL')
        self.assertIn('홍○동의 기록', (folder/f'홍{C}동 보고서.md').read_text())
        self.assertIn(f'홍{C}동 사진.png', unquote((folder/f'홍{C}동 보고서.md').read_text()))
        guide = (self.source/'안내.md').read_text()
        self.assertIn('홍○동 안내', guide)
        # Link targets follow the renamed paths; a protected alias keeps its bytes.
        self.assertIn(f'[[홍{C}동 수업/홍{C}동 보고서]]', guide)
        self.assertIn(f'[[홍{C}동 수업/홍{C}동 보고서|홍길동 보고]]', guide)
        self.assertIn(f'(<홍{C}동 수업/홍{C}동 보고서.md>)', unquote(guide))
        self.assertIn(f'![[홍{C}동 사진.png]]', guide)
        restored = self.call('recover', preview_id=p['preview_id'], recovery_action='rollback', confirm=True)
        self.assertEqual(restored['state'], 'rolled_back'); self.assertEqual(tx.snapshot(self.source), before)

    def test_alias_is_body_text_with_circle(self):
        # Without syntax protection the alias is masked as prose; the target follows the file.
        self.data(); p = self.run_preview(protect=False); self.apply(p)
        guide = (self.source/'안내.md').read_text()
        self.assertIn(f'[[홍{C}동 수업/홍{C}동 보고서|홍○동 보고]]', guide)

    def test_unprotected_link_forms_take_the_path_form(self):
        # Reference definitions, HTML src/href and names with parentheses follow
        # the renamed files; a link title, a definition label and alt text stay prose.
        self.write('홍길동 (1).md', '기록\n'); self.write('홍길동 사진.png', b'PNG')
        self.write('목차.md', '[가](홍길동%20(1).md "홍길동 제목")\n[나][홍길동]\n\n[홍길동]: <홍길동 사진.png>\n'
                   '<img src="홍길동 사진.png" alt="홍길동">\n')
        self.apply(self.run_preview(protect=False))
        self.assertTrue((self.source/f'홍{C}동 (1).md').is_file()); self.assertTrue((self.source/f'홍{C}동 사진.png').is_file())
        toc = unquote((self.source/'목차.md').read_text())
        for value in (f'](홍{C}동 (1).md "홍{C}동 제목")', f'[나][홍{C}동]', f'[홍{C}동]: <홍{C}동 사진.png>', f'<img src="홍{C}동 사진.png" alt="홍{C}동">'):
            self.assertIn(value, toc)

    def copy_case(self, needle, path_name, body_name):
        self.data(needle); before = tx.snapshot(self.source)
        out = Path(self.apply(self.run_preview(needle, mode='copy'))['output_root'])
        self.assertEqual(tx.snapshot(self.source), before)
        note = out/f'{path_name} 수업'/f'{path_name} 보고서.md'
        self.assertIn(f'{body_name}의 기록', note.read_text())
        self.assertTrue((out/f'{path_name} 수업'/f'{path_name} 사진.png').is_file())
        self.assertIn(f'[[{path_name} 수업/{path_name} 보고서]]', (out/'안내.md').read_text())
        self.assertIn(f'![[{path_name} 사진.png]]', (out/'안내.md').read_text())

    def test_two_character_name_in_a_copy(self): self.copy_case('홍길', f'홍{C}', f'홍{C}')

    def test_one_character_name_in_a_copy(self): self.copy_case('홍', C, C)

    def test_earlier_star_renames_still_roll_back(self):
        # A record written before this change holds '*' names; rollback reads the record, not the rule.
        self.data(); before = tx.snapshot(self.source)
        with patch.object(mb, 'PATH_MASK', '*'):
            p = self.run_preview(); result = self.apply(p)
        self.assertEqual(result['state'], 'completed'); self.assertTrue((self.source/'홍*동 수업/홍*동 보고서.md').is_file())
        restored = self.call('recover', preview_id=p['preview_id'], recovery_action='rollback', confirm=True)
        self.assertEqual(restored['state'], 'rolled_back'); self.assertEqual(tx.snapshot(self.source), before)


if __name__ == '__main__':
    unittest.main()
