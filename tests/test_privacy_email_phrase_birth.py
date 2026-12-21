"""Synthetic e-mail, exact phrase and date-of-birth masking.

The birth-date false-positive line is fixed here: a date is a candidate only
next to a birth cue or in a table column headed by one. All data is synthetic.
"""
import unittest
import test_note_operations as base
from omniforge import markdown_batch as mb, note_operations as notes, note_path_transaction as tx

C = mb.PATH_MASK


def rule(kind, style='type', **extra):
    return mb._rules([{'mode': 'mask', 'pattern_kind': kind, 'mask_style': style, **extra}])[0]


def found(text, r, prefix=''):
    return [text[a:b] for a, b in mb._occurrences(text, r, prefix)]


class DetectionTests(unittest.TestCase):
    def test_email_hits_and_misses(self):
        r = rule('email')
        for text, expected in [('연락: hong.gd@school.go.kr 로', ['hong.gd@school.go.kr']),
                               ('메일 a\\_b@example.com으로 보내세요', ['a\\_b@example.com']),
                               ('kim+tag@ex.org, lee@ex.co.kr.', ['kim+tag@ex.org', 'lee@ex.co.kr']),
                               ('[메일](mailto:park@ex.org)', ['park@ex.org']),
                               ('![](icon@2x.png) 사진@3x.jpg', []), ('@멘션 user@localhost abc@def', []),
                               ('2026.10.24 010-1234-5678', [])]:
            with self.subTest(text=text):
                self.assertEqual(found(text, r), expected)

    def test_birth_date_hits(self):
        r = rule('birth_date')
        for text, expected in [('생년월일: 2008.03.15', '2008.03.15'), ('생일 2008-03-15', '2008-03-15'),
                               ('출생 08.03.15', '08.03.15'), ('생년월일 2008년 3월 15일', '2008년 3월 15일'),
                               ('2008년 3월 15일생', '2008년 3월 15일'), ('2008.03.15 출생', '2008.03.15'),
                               ('**생년월일**: 2008. 3. 15.', '2008. 3. 15'), ('생년월일은 20080315', '20080315'),
                               ('생년월일 080315', '080315'), ('DOB: 2008/03/15', '2008/03/15'),
                               ('| 생년월일 | 2008-03-15 |', '2008-03-15'), ('홍길동_생일_2008.03.15', '2008.03.15')]:
            with self.subTest(text=text):
                self.assertEqual(found(text, r), [expected])

    def test_birth_date_false_positive_line(self):
        r = rule('birth_date')
        for text in ['시행일 2026.10.24', '2026-10-18 회의', '작성: 2026년 10월 24일', '생일잔치 2026.05.05',
                     '출생신고 2026.01.02', '15일 생산 2008년 3월 15일 생산', '생년월일: 080315-3123456',
                     '접수 08.03.15', '2008.03.15', '| 날짜 | 2026.10.24 |']:
            with self.subTest(text=text):
                self.assertEqual(found(text, r), [])

    def test_birth_date_table_column_only(self):
        r = rule('birth_date')
        table = ('| 이름 | 생년월일 | 작성일 |\n|---|---|---|\n| 홍길동 | 2008.03.15 | 2026.10.24 |\n'
                 '| 김철수 | **2009-01-02** | 2026.10.24 |\n\n| 날짜 | 내용 |\n|---|---|\n| 2026.10.24 | 회의 |\n')
        self.assertEqual(found(table, r), ['2008.03.15', '2009-01-02'])
        # A preview row block finds its header in the preceding context.
        head, row = table.split('| 김철수')
        self.assertEqual(found('| 김철수' + row.split('\n')[0] + '\n', r, head), ['2009-01-02'])
        self.assertEqual(found('| 김철수 | 2009-01-02 | 2026.10.24 |\n', r), [])

    def test_phrase_is_exact_and_keeps_commas(self):
        r = rule('phrase', names=['3학년 2반 담임', '가, 나 모임', '3학년 2반 담임'])
        self.assertEqual(r['names'], ['3학년 2반 담임', '가, 나 모임'])
        text = '3학년 2반 담임 선생님과 가, 나 모임. 3학년  2반 담임 / 3학년 2반'
        self.assertEqual(found(text, r), ['3학년 2반 담임', '가, 나 모임'])
        self.assertEqual(found('ABC abc', rule('phrase', names=['abc'])), ['abc'])

    def test_rule_validation(self):
        for invalid in ([], None, [''], ['a\nb'], ['x' * 5000]):
            with self.subTest(names=invalid), self.assertRaises(ValueError):
                rule('phrase', names=invalid)
        for kind in ('email', 'birth_date', 'phrase'):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                rule(kind, 'middle', names=['문구'])

    def test_display_styles_and_path_form(self):
        cases = [('email', 'hong@ex.org', '(이메일)'), ('birth_date', '2008.03.15', '(생년월일)'), ('phrase', '담임', '(문구)')]
        for kind, text, typed in cases:
            r = rule(kind, names=['담임']) if kind == 'phrase' else rule(kind)
            with self.subTest(kind=kind):
                self.assertEqual(mb._replacement(text, r), typed)
                self.assertEqual(mb.path_form(mb._replacement(text, r)), typed)
                for style in ('all', 'marker'):
                    self.assertEqual(mb._replacement(text, {**r, 'mask_style': style}), '(가림)')
                self.assertEqual(mb.path_form(mb._replacement(text, {**r, 'mask_style': 'first'})), text[0] + C * 3)

    def test_file_names_and_receipt(self):
        self.assertEqual(notes.rename('상담_hong@ex.org', [rule('email')]), ('상담_(이메일)', 1))
        self.assertEqual(notes.rename('홍길동 생일 2008.03.15', [rule('birth_date')]), ('홍길동 생일 (생년월일)', 1))
        self.assertEqual(notes.rename('2026.10.24 회의록', [rule('birth_date')]), ('2026.10.24 회의록', 0))
        self.assertEqual(notes.rename('비밀 계획 메모', [rule('phrase', 'all', names=['비밀 계획'])]), ('(가림) 메모', 1))
        self.assertEqual(notes.path_match_kinds('hong@ex.org 비밀 계획', [rule('email'), rule('phrase', names=['비밀 계획'])]), ['email', 'phrase'])
        receipt = mb._manifest_rules([rule('phrase', names=['비밀 계획'])])
        self.assertEqual(receipt, [{'mode': 'mask', 'operation': 'mask', 'pattern_kind': 'phrase', 'mask_style': 'type'}])

    def test_email_owns_a_listed_name_inside_it(self):
        names = rule('name_list', 'middle', names=['hong'])
        rows = sorted([dict(start=a, end=b, rule=i, replacement=mb._replacement('x', r))
                       for i, r in enumerate([names, rule('email')]) for a, b in mb._occurrences('hong@ex.org', r)], key=lambda r: r['start'])
        self.assertEqual([g['replacement'] for g in mb.mask_edit_groups(rows, [names, rule('email')])], ['(이메일)'])

    def test_step_settings_accept_phrases_and_old_records(self):
        old = {'types': ['email', 'birth_date', 'phrase'], 'literal': '', 'schools': '', 'nameStyle': 'middle',
               'maskStyle': 'type', 'maskAll': False, 'protect': True, 'names': []}
        self.assertEqual(mb._view_settings('mask', old), old)
        self.assertEqual(mb._view_settings('mask', {**old, 'phrases': '비밀 계획'})['phrases'], '비밀 계획')
        with self.assertRaises(ValueError): mb._view_settings('mask', {**old, 'phrases': 3})
        with self.assertRaises(ValueError): mb._view_settings('mask', {**old, 'extra': ''})


class PreviewApplyTests(unittest.TestCase):
    tearDown = base.NotesTests.tearDown; write = base.NotesTests.write; call = base.NotesTests.call
    batch = base.NotesTests.batch; review = base.NotesTests.review

    def setUp(self):
        base.NotesTests.setUp(self)
        self.app._note_backup_root = self.root/'backups'; self.app._note_backup_root.mkdir(mode=0o700)

    def rules(self):
        return [{'mode': 'mask', 'pattern_kind': 'email', 'mask_style': 'type'},
                {'mode': 'mask', 'pattern_kind': 'birth_date', 'mask_style': 'type'},
                {'mode': 'mask', 'pattern_kind': 'phrase', 'mask_style': 'type', 'names': ['비밀 계획']}]

    def test_preview_counts_and_kind_browse(self):
        rows = ''.join(f'| 학생{i} | 2008.03.{i % 28 + 1:02d} | 2026.10.24 |\n' for i in range(120))
        self.write('명단.md', '| 이름 | 생년월일 | 작성일 |\n|---|---|---|\n' + rows +
                   '\n시행일 2026.10.24\n연락 hong@ex.org\n비밀 계획은 없다.\n')
        job = self.batch(self.rules()); manager = self.app.markdown_batch
        self.assertEqual(manager.status(job)['state'], 'preview_ready')
        self.assertEqual(manager.matches(job, pattern_kind='birth_date')['total'], 120)
        self.assertEqual(manager.matches(job, pattern_kind='email')['total'], 1)
        self.assertEqual(manager.matches(job, pattern_kind='phrase')['total'], 1)
        replacements = {m['replacement'] for kind in ('email', 'birth_date', 'phrase') for m in manager.matches(job, pattern_kind=kind)['items']}
        self.assertEqual(replacements, {'(생년월일)', '(이메일)', '(문구)'})
        texts = {m['text'] for m in manager.matches(job, pattern_kind='birth_date')['items']}
        self.assertNotIn('2026.10.24', texts)

    def test_replace_names_links_and_rollback(self):
        # Dot-free note name: a dotted wiki target such as [[생일 2008.03.15]] is
        # left as written by the existing link resolver, for every mask type.
        self.write('hong@ex.org/생일 20080315.md', '생년월일: 2008.03.15\n시행일 2026.10.24\n비밀 계획 메모\n')
        self.write('index.md', '[[hong@ex.org/생일 20080315]]\n')
        before = tx.snapshot(self.source)
        p = self.call('rename-preview', job_id=self.batch(self.rules()), include_body=True,
                      include_filenames=True, include_folders=True, save_mode='replace')
        ids, r = self.review(p)
        self.call('apply', preview_id=p['preview_id'], fingerprint=p['fingerprint'], selected_ids=ids,
                  selection_fingerprint=r['selection_fingerprint'], confirm_references=True, confirm_replace=True)
        content = (self.source/'(이메일)/생일 (생년월일).md').read_text()
        self.assertEqual(content, '생년월일: (생년월일)\n시행일 2026.10.24\n(문구) 메모\n')
        self.assertIn('[[(이메일)/생일 (생년월일)]]', (self.source/'index.md').read_text())
        self.call('recover', preview_id=p['preview_id'], recovery_action='rollback', confirm=True)
        self.assertEqual(tx.snapshot(self.source), before)


if __name__ == '__main__':
    unittest.main()
