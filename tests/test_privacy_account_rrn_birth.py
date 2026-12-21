"""Synthetic account numbers, resident-number false positives and birth-date spacing.

Account numbers are candidates only after a cue (계좌·통장·은행 이름) on the same
line or in a table column headed by one. A resident number needs a real YYMMDD
front half and is never a digit run glued to a file or path identifier.
All names and numbers are synthetic.
"""
import unittest
import test_note_operations as base
from omniforge import markdown_batch as mb, text_masking
from omniforge.markdown_privacy import PATTERNS


def rule(kind, style='type', **extra):
    return mb._rules([{'mode': 'mask', 'pattern_kind': kind, 'mask_style': style, **extra}])[0]


def found(text, r, prefix=''):
    return [text[a:b] for a, b in mb._occurrences(text, r, prefix)]


class AccountTests(unittest.TestCase):
    def test_cued_accounts(self):
        r = rule('account')
        for text, expected in [('입금 계좌: 신한은행 110-123-456789 (예금주 김가상)', ['110-123-456789']),
                               ('계좌번호 3333-01-1234567', ['3333-01-1234567']),
                               ('**계좌번호**: 3333-01-1234567입니다', ['3333-01-1234567']),
                               ('입금 계좌(예금주 김가상): 110 123 456789', ['110 123 456789']),
                               ('통장 사본: 국민 123456-01-123456, 3333-01-1234567', ['123456-01-123456', '3333-01-1234567']),
                               ('우리은행 1002-123-456789', ['1002-123-456789']), ('카카오뱅크 3333011234567', ['3333011234567']),
                               ('농협 302-1234-5678-91', ['302-1234-5678-91']), ('계좌번호: 110\\-123\\-456789', ['110\\-123\\-456789']),
                               ('토스뱅크 1000-1234-5678', ['1000-1234-5678']),
                               # A following amount, date or count is not part of the number.
                               ('계좌 110-123-456789 10000원', ['110-123-456789']),
                               ('계좌 110-123-456789 2024. 3. 1.', ['110-123-456789']),
                               ('계좌번호 110-123-456789 12 개월', ['110-123-456789']),
                               ('계좌 1234567890 12개월', ['1234567890']),
                               ('입금 계좌: 110 123 456789입니다', ['110 123 456789'])]:
            with self.subTest(text=text):
                self.assertEqual(found(text, r), expected)

    def test_account_false_positive_line(self):
        r = rule('account')
        for text in ['회의 110-123-456789', '우리 반 1002-123-456789', '계좌 010-1234-5678', '부산은행 051-123-4567',
                     '계좌 900101-1234567', '계좌 2026.10.25', '계좌: 2026-10-25', '계좌 정보 없음. 문서번호 1234-5678-9012',
                     '계좌번호 file-1782755249354-1', '계좌 abc1234567890', '신한 1234567890123456', '계좌 12-345678',
                     '계좌\n110-123-456789']:
            with self.subTest(text=text):
                self.assertEqual(found(text, r), [])

    def test_long_line_stays_linear(self):
        import time
        start = time.monotonic()
        self.assertEqual(found('계좌 ' + '12 ' * 300000, rule('account')), ['12 12 12 12 12'])
        self.assertLess(time.monotonic() - start, 5)

    def test_account_table_column(self):
        r = rule('account')
        table = ('| 이름 | 계좌번호 | 전화 |\n|---|---|---|\n| 김가상 | 110-123-456789 | 02-123-4567 |\n'
                 '| 이가상 | **3333-01-1234567** | 010-1234-5678 |\n\n| 번호 | 내용 |\n|---|---|\n| 1100123456789 | 회의 |\n')
        self.assertEqual(found(table, r), ['110-123-456789', '3333-01-1234567'])
        head, row = table.split('| 이가상')
        self.assertEqual(found('| 이가상' + row.split('\n')[0] + '\n', r, head), ['3333-01-1234567'])
        html = '<table><tr><th>이름</th><th>계좌번호</th></tr><tr><td>김가상</td><td>110-123-456789</td></tr></table>'
        self.assertEqual(found(html, r), ['110-123-456789'])
        self.assertEqual(found('<table><tr><td>통장</td><td>3333-01-1234567</td></tr></table>', r), ['3333-01-1234567'])

    def test_account_wiring(self):
        self.assertIn('account', mb.MASK_TYPES)
        r = rule('account')
        self.assertEqual(mb._replacement('110-123-456789', r), '(계좌번호)')
        self.assertEqual(mb._replacement('110-123-456789', {**r, 'mask_style': 'marker'}), '(가림)')
        with self.assertRaises(ValueError): rule('account', 'middle')


class ResidentNumberTests(unittest.TestCase):
    def test_real_shapes_still_match(self):
        r = rule('rrn')
        for text in ['900101-1234567', '9001011234567', '900101 1234567', '900101\\-1234567', '주민번호: 051231-4234567입니다',
                     '(900101-2234567)']:
            with self.subTest(text=text):
                self.assertEqual(len(found(text, r)), 1)

    def test_path_and_invalid_date_false_positives(self):
        r = rule('rrn')
        for text in ['omniforge-doc-convert-direct-gkAY8j/item-1/direct-1782755249354-1.md', '1782755249354',
                     'item_9001011234567', 'x9001011234567', '901301-1234567', '900132-1234567', '9001011234567-1',
                     'doc-900101-1234567', '9001011234567-a.md']:
            with self.subTest(text=text):
                self.assertEqual(found(text, r), [])
                self.assertEqual(PATTERNS['rrn'].findall(text), [])

    def test_preview_window_prefix_keeps_identifier(self):
        # A block cut right after 'direct-' must not turn the rest into a resident number.
        self.assertEqual(found('9001011234567 메모', rule('rrn'), 'direct-'), [])
        self.assertEqual(found('9001011234567 메모', rule('rrn'), '주민 '), ['9001011234567'])

    def test_text_masking_shares_the_pattern(self):
        rules = dict(name=False, phone=False, rrn=True, card=False, email=False)
        masked, count = text_masking.sanitize('번호 direct-1782755249354-1 주민 900101-1234567', rules)
        self.assertEqual(masked, '번호 direct-1782755249354-1 주민 [가림]'); self.assertEqual(count, 1)


class BirthDateSpacingTests(unittest.TestCase):
    def test_spacing_and_full_stop_variants(self):
        r = rule('birth_date')
        for text, expected in [('2001. 4. 7. 출생', '2001. 4. 7'), ('2001.4.7. 출생', '2001.4.7'), ('2001. 4. 7.생', '2001. 4. 7'),
                               ('2001.4.7(출생)', '2001.4.7'), ('생년월일(2001.4.7.)', '2001.4.7'), ('생년월일 – 2001.4.7', '2001.4.7'),
                               ('생년월일: 2001 .4 .7', '2001 .4 .7'), ('생년월일: 2001.4.7.(만 25세)', '2001.4.7'),
                               ('| 생년월일 |\n| --- |\n| 2001. 4. 7. |\n', '2001. 4. 7'), ('생년월일 2001. 4. 7.', '2001. 4. 7')]:
            with self.subTest(text=text):
                self.assertEqual(found(text, r), [expected])

    def test_still_not_candidates(self):
        r = rule('birth_date')
        for text in ['생년월일: 2001. 10. 32.', '2001. 10. 32. 출생', '회의 2001. 4. 7.', '2026.3.2. 생활기록부', '2001. 4. 7.']:
            with self.subTest(text=text):
                self.assertEqual(found(text, r), [])


class PreviewTests(unittest.TestCase):
    tearDown = base.NotesTests.tearDown; write = base.NotesTests.write; call = base.NotesTests.call
    batch = base.NotesTests.batch

    setUp = base.NotesTests.setUp

    def test_preview_counts_accounts_and_skips_paths(self):
        rows = ''.join(f'| 학생{i} | 110-123-{456000 + i} |\n' for i in range(60))
        self.write('명단.md', '| 이름 | 계좌번호 |\n|---|---|\n' + rows +
                   '\n입금 계좌: 신한은행 110-999-456789\n회의 110-123-456789\n'
                   '임시 파일 omniforge-doc-convert-direct-gkAY8j/item-1/direct-1782755249354-1.md\n주민 900101-1234567\n')
        job = self.batch([{'mode': 'mask', 'pattern_kind': 'account', 'mask_style': 'type'},
                          {'mode': 'mask', 'pattern_kind': 'rrn', 'mask_style': 'type'}])
        manager = self.app.markdown_batch
        self.assertEqual(manager.status(job)['state'], 'preview_ready')
        self.assertEqual(manager.matches(job, pattern_kind='account')['total'], 61)
        rrn = manager.matches(job, pattern_kind='rrn')
        self.assertEqual([m['text'] for m in rrn['items']], ['900101-1234567'])


if __name__ == '__main__':
    unittest.main()
