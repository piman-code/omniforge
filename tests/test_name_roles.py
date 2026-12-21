"""Names next to role words (QA 2026-10-21): 회장: 오가상, a line that starts with "김가상:" and a
job title after the name (최예시 상담교사) are found; a department, office or form part next to a
role word (보호자 연락처, 담당: 진로부, 서명란, 연수원) is not. Synthetic names only."""
import unittest
from omniforge.name_detection import name_candidates


def names(text):
    return [text[a:b] for a, b in name_candidates(text)]


class RoleNameTests(unittest.TestCase):
    def test_missed_names_are_found(self):
        self.assertEqual(names('- 회장: 오가상, 부회장: 한가상'), ['오가상', '한가상'])
        self.assertEqual(names('김가상: 성실함. 보호자 연락처 010-1234-5678.'), ['김가상'])
        self.assertEqual(names('다음 상담: 2026-04-02 (최예시 상담교사 동석)'), ['최예시'])
        self.assertEqual(names('- 이가상: 발표 준비'), ['이가상'])

    def test_offices_and_form_parts_are_not_names(self):
        for text in ('보호자 연락처 010-1234-5678', '담당: 진로부', '작성자: 정보부', '담당 연수원', '서명란\n',
                     '| 연수원 |', '학생 서명란', '국어과 교사', '학생 고학년', '진로부 부장', '진행자: 미정', '주의점: 없음'):
            with self.subTest(text=text):
                self.assertEqual(names(text), [])
