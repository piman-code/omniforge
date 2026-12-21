"""Three-syllable name finder: fewer ordinary-word hits without new misses.

Synthetic data only (see name_eval_corpus). Recall on generated names is a hard
floor; trap-word limits guard the precision gain.
"""
import unittest

import name_eval_corpus as corpus
from omniforge import markdown_batch as mb
from omniforge.name_detection import name_candidates


def found(text):
    return [text[a:b] for a, b in name_candidates(text)]


class NamePrecisionTests(unittest.TestCase):
    def test_reported_words_are_not_names(self):
        for word in ('범교과', '폴더명', '파일명', '학년도', '동아리', '방과후'):
            with self.subTest(word=word):
                self.assertEqual(found(f'{word}\n'), [])
                self.assertEqual(found(f'| 구분 | 비고 |\n|---|---|\n| {word} | 메모 |\n'), [])
                self.assertEqual(found(f'| {word} | 비고 |\n|---|---|\n| 1 | 2 |\n'), [])

    def test_recall_floor_on_synthetic_names(self):
        result = corpus.evaluate(__import__('omniforge.name_detection', fromlist=['x']))
        summary = corpus.summary(result)
        self.assertEqual(summary['name'][0], summary['name'][1], summary)
        # Labelled prose (학생에게, 선생님께) favours recall, so word limits apply
        # to standalone lines and table cells, where the reported hits occurred.
        structured = ('line', 'table_cell', 'table_header', 'html_cell')
        self.assertEqual(sum(result[('tuning_trap', c)][0] for c in structured), 0, result)
        # Held-out words were never used for tuning; keep the gain from regressing.
        hits = sum(result[('held_out_trap_2', c)][0] for c in structured)
        total = sum(result[('held_out_trap_2', c)][1] for c in structured)
        self.assertLessEqual(hits / total, 0.4, result)

    def test_context_and_particles(self):
        self.assertEqual(found('오늘 홍길동 학생은 발표했다.'), ['홍길동'])
        self.assertEqual(found('김하늘 선생님께 전달'), ['김하늘'])
        self.assertEqual(found('담임 박서연이 확인'), ['박서연'])
        self.assertEqual(found('홍길동 군에게'), ['홍길동'])

    def test_reviewer_recall_cases(self):
        for name in ('김가을', '이하로', '박상률', '이후진', '이정보', '목영진'):
            with self.subTest(name=name):
                self.assertEqual(found(f'{name}\n'), [name])
                self.assertEqual(found(f'이름: {name}'), [name])
        self.assertEqual(found('김철수 선생님께서는 확인'), ['김철수'])
        self.assertEqual(found('| **성 명** |\n|---|\n| 학민서 |\n'), ['학민서'])
        self.assertEqual(found('| 이름(한글) |\n|---|\n| 학민서 |\n'), ['학민서'])

    def test_name_column_accepts_unlisted_surname(self):
        table = '| 번호 | 이름 | 비고 |\n|---|---|---|\n| 1 | 학민서 | 범교과 |\n'
        self.assertEqual(found(table), ['학민서'])
        self.assertEqual(found('학민서\n'), [])

    def test_name_list_rule_always_matches_listed_name(self):
        rule = mb._rules([{'mode': 'mask', 'pattern_kind': 'name_list', 'mask_style': 'type', 'names': ['범교과']}])[0]
        self.assertEqual(list(mb._occurrences('범교과 시간', rule)), [(0, 3)])

    def test_type_mask_uses_parentheses(self):
        def out(kind, style='type'):
            rule = mb._rules([{'mode': 'mask', 'pattern_kind': kind, 'mask_style': style,
                               **({'names': ['홍길동']} if kind == 'name_list' else {})}])[0]
            return mb._replacement('홍길동', rule)
        self.assertEqual(out('name'), '(이름)')
        self.assertEqual(out('name_list'), '(이름)')
        self.assertEqual(out('school'), '(학교명)')
        self.assertEqual(out('document_number'), '(문서번호)')
        self.assertEqual(out('phone'), '010-****-****')
        self.assertEqual(out('name', 'all'), '(가림)')
        self.assertEqual(out('name', 'marker'), '(가림)')


if __name__ == '__main__':
    unittest.main()
