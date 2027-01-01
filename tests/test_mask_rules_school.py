"""4단계 (2026-12-24): wider phone numbers, addresses, student numbers, car plates, passport and
licence numbers, and two- or four-syllable names. Every rule has places it must find and places it
must leave alone. Synthetic text only."""
import time
import unittest

from omniforge import markdown_batch as mb, personal_patterns as pp, text_masking
from omniforge.markdown_privacy import PATTERNS
from omniforge.name_detection import name_findings, spreadable
import test_note_operations as base


def hits(text, kind):
    return [text[a:b] for a, b in pp.occurrences(text, kind)]


def phones(text):
    return [m[0] for m in PATTERNS['phone'].finditer(text)]


def names(text):
    return [text[a:b] for a, b, _ in name_findings(text)]


def masked(text, kind, **extra):
    return mb.apply_mask_rules(text, [dict(mode='mask', pattern_kind=kind, mask_style='type', **extra)])


class PhoneTests(unittest.TestCase):
    def test_found(self):
        for text, found in (
                ('010-1234-5678', '010-1234-5678'), ('01012345678', '01012345678'), ('010.1234.5678', '010.1234.5678'),
                ('T. 02.123.4567', '02.123.4567'), ('전화 031 123 4567', '031 123 4567'), ('전화번호: 031-123-4567', '031-123-4567'),
                ('010\\-1234\\-5678', '010\\-1234\\-5678'), ('02-123-4567', '02-123-4567'), ('02-1234-5678', '02-1234-5678'),
                ('031-123-4567', '031-123-4567'), ('053)123-4567', '053)123-4567'), ('(02) 123-4567', '(02) 123-4567'),
                ('070-1234-5678', '070-1234-5678'), ('0505-123-4567', '0505-123-4567'), ('02\\-123\\-4567', '02\\-123\\-4567'),
                ('+82 10-1234-5678', '+82 10-1234-5678'), ('+82-2-123-4567', '+82-2-123-4567'),
                ('+82 (0)10 1234 5678', '+82 (0)10 1234 5678'), ('교무실 ☎ 02-1234-5678 (내선 201)', '02-1234-5678'),
                ('팩스 031-123-4568', '031-123-4568'), ('문의: 1588-1234', '1588-1234'), ('고객센터 1577-1234', '1577-1234')):
            with self.subTest(text=text):
                self.assertEqual(phones(text), [found])

    def test_left_alone(self):
        for text in ('1588-1234', '임진왜란 1592-1598', '문의 기간 1592-1598', '2026-12-24', '사업자등록번호 123-45-67890',
                     'ISBN 978-89-1234-567-8', '13:00-14:00', '주문번호 0212345678901', '2024-031-1234567',
                     '농협 051-1234-5678-91', '021234567', '내선 2014', '1.02.123.4567', 'v02-123-4567', '02-12-3456',
                     '예산 12,345,000원', '제2026-123호', '버전 1.2.0', '문서번호 031-2025-0012', '접수번호: 051-2024-1234',
                     '버전 031.123.4567', '합계 055 1234 5678 원', '수량 02 1234 5678', '제064-1234-5678호'):
            with self.subTest(text=text):
                self.assertEqual(phones(text), [])

    def test_replacement_says_what_it_was(self):
        self.assertEqual(masked('담임 010-1234-5678', 'phone'), ('담임 010-****-****', {'phone': 1}))
        self.assertEqual(masked('교무실 02-123-4567, +82 10-1234-5678', 'phone'), ('교무실 (전화번호), (전화번호)', {'phone': 2}))
        self.assertEqual(mb.MASK_KIND_LABELS['phone'], '전화번호')


class AddressTests(unittest.TestCase):
    def test_found(self):
        for text, found in (
                ('서울특별시 강남구 테헤란로 123', '서울특별시 강남구 테헤란로 123'),
                ('경기도 수원시 팔달구 인계로 12번길 34, 101동 1001호 거주', '경기도 수원시 팔달구 인계로 12번길 34, 101동 1001호'),
                ('주소: 부산 해운대구 가상동 123-4', '부산 해운대구 가상동 123-4'),
                ('충북 청주시 상당구 가상로 5 (가상동, 가상아파트)', '충북 청주시 상당구 가상로 5 (가상동, 가상아파트)'),
                ('(06236) 서울 강남구 가상로 1', '(06236) 서울 강남구 가상로 1'),
                ('경북 안동시 가상면 가상리 123', '경북 안동시 가상면 가상리 123'),
                ('수원시 팔달구 인계로 12', '수원시 팔달구 인계로 12'), ('안동시 가상면 가상로 12', '안동시 가상면 가상로 12'),
                ('세종특별자치시 가상로 12, 3층', '세종특별자치시 가상로 12, 3층'),
                ('가상아파트 101동 1001호', '가상아파트 101동 1001호'), ('우편번호 06236', '06236'),
                ('서울 강남구 테헤란로 123 운동장 옆', '서울 강남구 테헤란로 123'),
                ('주소: 가상구 가상동 12-3', '가상구 가상동 12-3'),
                ('춘천시 중앙로 1', '춘천시 중앙로 1'), ('세종 한누리대로 2130', '세종 한누리대로 2130'),
                ('대구 중구 동성로 2가 88', '대구 중구 동성로 2가 88'),
                ('서울 강남구 역삼동 123-45 가상빌딩 3층 301호', '서울 강남구 역삼동 123-45 가상빌딩 3층 301호'),
                ('수원시 장안구 정자동 111 (정자동, 가상아파트) 101동 202호', '수원시 장안구 정자동 111 (정자동, 가상아파트) 101동 202호'),
                ('주소: 가상읍 가상로 1 로 이전하였으며 향후 일정은 3월에 공지합니다', '가상읍 가상로 1'),
                ('| 이름 | 주소 |\n|---|---|\n| 김가상 | 가상구 가상동 12-3 |\n', '가상구 가상동 12-3'),
                ('<table><tr><th>주소</th><td>가상시 가상로 12</td></tr></table>', '가상시 가상로 12')):
            with self.subTest(text=text):
                self.assertEqual(hits(text, 'address'), [found])

    def test_left_alone(self):
        for text in ('서울특별시교육청 안내', '경기도 수원시에서 열린 연수', '강남구 보건소 협조', '테헤란로 일대 교통 통제',
                     '3학년 2반 교실 101호', '본관 2동 301호', '주소: 추후 안내', '이메일 주소: hong1@example.com',
                     'IP 주소: 192.168.0.1', '경기 침체로 3분기 실적', '필요시 별도로 2부 제출', '다시 새로 3 가지', '대구 3마리',
                     '| 주소 | 비고 |\n|---|---|\n| 미정 | 2차 |\n', '| 이름 | 연락처 | 주소 |\n|---|---|---|\n',
                     '광주 가는 길 3번 출구', '제주 올레길 7코스', '2026.12.24.(목) 14:00', '우편물 12345',
                     '집 주소: 미기재 시 0점 처리', '수원시 정자동 12명 참가', '춘천시 중앙로 1200명', '필요시 연구 결과로 제출'):
            with self.subTest(text=text):
                self.assertEqual(hits(text, 'address'), [])

    def test_found_without_a_city(self):
        for text, found in (
                ('집은 팔달구 인계로 12, 3동 401호이다.', '팔달구 인계로 12, 3동 401호'),
                ('주소(팔달구 인계로 12)로 보낸다', '팔달구 인계로 12'), ('강남구 테헤란로 12번길 3에서', '강남구 테헤란로 12번길 3'),
                ('수원 팔달구 인계로 12', '수원 팔달구 인계로 12'), ('해운대구 가상동 123-4', '해운대구 가상동 123-4'),
                ('이현 선생님 주소(새솔시 한마루로 12, 3동 401호)로 부친다.', '새솔시 한마루로 12, 3동 401호'),
                ('주소 (가상로 12)', '가상로 12'), ('주소는 인계로 12, 3동 401호입니다', '인계로 12, 3동 401호'),
                ('거주지는 가상구 가상동 12-3입니다', '가상구 가상동 12-3'), ('집: 인계로 12', '인계로 12'),
                ('책은 인계로 12, 3동 401호로 보낸다', '인계로 12, 3동 401호'),
                ('인계로 12, 가상아파트 3동 401호로', '인계로 12, 가상아파트 3동 401호'), ('인계로 12 (인계동), 3동 401호', '인계로 12 (인계동), 3동 401호'),
                ('장소: 팔달구 인계로 12 회의실(2층)', '팔달구 인계로 12'), ('주소는 인계로 12-3 회의실', '인계로 12-3'),
                ('팔달구 인계로 12, 3월 이사 예정', '팔달구 인계로 12'), ('팔달구 인계로 12, 2인 가구', '팔달구 인계로 12'),
                ('중구 샛별로 12', '중구 샛별로 12'),
                ('실거주지는 인계로 12', '인계로 12'), ('주소\\(인계로 12\\)', '인계로 12'), ('**주소**（인계로 12）', '인계로 12')):
            with self.subTest(text=text):
                self.assertEqual(hits(text, 'address'), [found])

    def test_a_particle_is_not_part_of_the_address(self):
        for text, found in (
                ('춘천시 중앙로 12, 3동 401호로 부친다', '춘천시 중앙로 12, 3동 401호'),
                ('주소: 가상시 가상로 12, 3동 401호로 부친다', '가상시 가상로 12, 3동 401호'),
                ('춘천시 중앙로 12, 401호실에서', '춘천시 중앙로 12, 401호실'), ('춘천시 중앙로 12, 3층에 있다', '춘천시 중앙로 12, 3층'),
                ('춘천시 중앙로 12로 이사했다', '춘천시 중앙로 12'), ('춘천시 중앙로 12에서 만난다', '춘천시 중앙로 12'),
                ('주소: 가상로 12입니다', '가상로 12'), ('가상아파트 101동 1001호로 갔다', '가상아파트 101동 1001호'),
                *((f'집은 인계로 12, 3동 401호{tail}', '인계로 12, 3동 401호')
                  for tail in ('라고 한다', '라는', '라서', '예요', '였다', '만', '랑', '께', '처럼', '이에요')),
                ('춘천시 중앙로 12-3이에요', '춘천시 중앙로 12-3'), ('춘천시 중앙로 12였다', '춘천시 중앙로 12'),
                ('주소: 가상로 12, 문의는 반별로 3은 오전', '가상로 12')):
            with self.subTest(text=text):
                self.assertEqual(hits(text, 'address'), [found])

    def test_words_shaped_like_a_road_are_left_alone(self):
        for text in ('강남구 별도로 2 부', '집은 대체로 3, 4개', '주소는 새로 3 가지', '주소는 온라인으로 2', '집은 우리 3', '주소가 수정되면 3',
                     '주소는 추후 안내', '주소(추후 안내)', '모집은 가상로 3', '친구 서로 3', '연구 결과로 3', '요구 사항으로 2, 3동 401호',
                     '본관으로 2, 3동 401호', '춘천시 중앙로 12도', '춘천시 중앙로 3가지', '춘천시 정자동 3인', '집은 학교로 10분',
                     '이메일 주소는 hong1@example.com', '주소(URL)는 3번 참고', '중구 난방으로 3', '강남구 학교로 12명 이동',
                     '남구 학교별로 2, 3명', '북구 초등학교별로 1, 2명 추천', '수원시 학교별로 2에서 3명', '모둠별로 2, 3동 401호 배정',
                     '주소는 학년별로 3에 표시', '집은 도보로 15, 버스로 5분 거리', '집은 차로 10에서 15분 걸린다', '집(가로 3, 세로 4)을 그린다',
                     '중구 단체로 3, 4학년', '동구 대표로 2', '남구 전체로 2, 3학년', '비상 통로 2, 3동 201호', '진로 1, 2동 301호',
                     '학교 진입로 2, 3동 201호', '주소: 추후 온라인으로 2에서 3일 안내', '| 주소 |\n|---|\n| 학교별로 2에서 확인 |\n',
                     '강남구 학교급별로 2, 3개교씩', '서구 학생별로 1, 2과목 선택', '수원시 학생별로 1은 필수', '남구 교사별로 1, 2차시',
                     '서구 프로그램별로 2, 3회기', '교실로 2, 3동 401호', '복도로 2, 3동 401호', '이동 경로 1, 2동 301호',
                     '주소는 별지로 1에 첨부', '춘천시 봉사활동 3에서', '중구 수행평가 3', '동구 과제로 2, 3을 제출',
                     '강남구 학습로 2, 3명', '인계로 12, 3동 401호선',
                     '별도로 2, 3동 401호', '주소는 아래로 2', '집은 위로 3'):
            with self.subTest(text=text):
                self.assertEqual(hits(text, 'address'), [])
        self.assertEqual(hits('춘천시 중앙로 12, 2호선 앞', 'address'), ['춘천시 중앙로 12'])

    def test_a_long_run_after_a_label_stays_cheap(self):
        started = time.process_time()
        for text in ('주소는' + ' ' * 50000, '주소' + '*' * 50000, '집' + '_ ' * 25000, '주소(' * 20000, '가로 12, ' * 20000, '인계로 12, 3동 ' * 10000):
            hits(text, 'address')
        self.assertLess(time.process_time() - started, 5)

    def test_a_labelled_line_hides_only_the_address(self):
        self.assertEqual(masked('주소: 서울 강남구 가상로 12, 준비물은 색연필', 'address'), ('주소: (주소), 준비물은 색연필', {'address': 1}))


class StudentNumberTests(unittest.TestCase):
    def test_found(self):
        for text, found in (('학번: 20231234', '20231234'), ('학번 30215', '30215'), ('3학년 2반 15번 김가상', '3학년 2반 15번'),
                            ('3학년2반15번', '3학년2반15번'), ('수험번호 12345678', '12345678'), ('학생 개인번호 2023-1234', '2023-1234'),
                            ('| 학번 | 이름 |\n|---|---|\n| 30215 | 김가상 |\n', '30215')):
            with self.subTest(text=text):
                self.assertEqual(hits(text, 'student_id'), [found])

    def test_left_alone(self):
        for text in ('2학년 3반 담임', '1학년 1반', '3-2-15', '30215 김가상', '입학번호 12345', '3학년 2반 15번째 줄',
                     '학번은 추후 부여', '| 번호 | 이름 |\n|---|---|\n| 12345 | 김가상 |\n', '| 학번 | 이름 |\n|---|---|\n',
                     '3학년 1반 1번 문항 정답', '3학년 2반 15번 버스', '1학년 1반 1번 ~ 30번',
                     '2026학년도 1학기'):
            with self.subTest(text=text):
                self.assertEqual(hits(text, 'student_id'), [])


class VehicleTests(unittest.TestCase):
    def test_found(self):
        for text, found in (('12가 3456', '12가 3456'), ('123가 4567', '123가 4567'), ('서울 12 가 3456', '서울 12 가 3456'),
                            ('차량번호: 12가3456', '12가3456'), ('차량번호 서울12가3456', '서울12가3456'), ('(12가 3456)', '12가 3456'),
                            ('차량번호: 12 가 3456', '12 가 3456'), ('차량 17주 2025', '17주 2025')):
            with self.subTest(text=text):
                self.assertEqual(hits(text, 'vehicle'), [found])

    def test_left_alone(self):
        for text in ('3학년 12가 3456명', '제12조 3456호', '예산 12조 3456억', '12조 3456억원', '2026년 12월', '12 가 3456',
                     '버전 12가', '1,212가 3456', '12가 345', '12갸 3456', '교육과정 운영: 17주 2025. 3. 4. ~ 7. 18.',
                     '수업 주수 34주 2025. 3. 2. 기준', '총 20수 2024 시집', '10호 2025'):
            with self.subTest(text=text):
                self.assertEqual(hits(text, 'vehicle'), [])

    def test_skipped_without_review_unless_turned_on(self):
        self.assertIn('vehicle', mb.RISKY_MASK_KINDS)
        for kind in ('address', 'student_id', 'id_number', 'phone'):
            self.assertNotIn(kind, mb.RISKY_MASK_KINDS)


class IdentityNumberTests(unittest.TestCase):
    def test_found(self):
        for text, found in (('여권번호 M12345678', 'M12345678'), ('여권번호: M123A4567', 'M123A4567'), ('Passport No. M12345678', 'M12345678'),
                            ('운전면허 11-12-123456-78', '11-12-123456-78'), ('면허번호: 서울 12-123456-78', '서울 12-123456-78'),
                            ('| 여권번호 |\n|---|\n| M12345678 |\n', 'M12345678')):
            with self.subTest(text=text):
                self.assertEqual(hits(text, 'id_number'), [found])

    def test_left_alone(self):
        for text in ('M123A4567', '모델 M12345678 부품', '2011-12-123456-78', '11-12-123456-789', '계좌 110-12-123456',
                     '여권 발급 안내', '여권번호 m12345678', '문서번호 25-03-000123-01', '접수번호 34-11-000123-01'):
            with self.subTest(text=text):
                self.assertEqual(hits(text, 'id_number'), [])


class NameTests(unittest.TestCase):
    def test_found(self):
        for text, found in (('이름: 김철', ['김철']), ('성명: 남궁민수', ['남궁민수']), ('담임: 김철', ['김철']),
                            ('| 성명 |\n|---|\n| 김철 |\n', ['김철']), ('| 성명 |\n|---|\n| 남궁민수 |\n', ['남궁민수']),
                            ('| 담임 |\n|---|\n| 공석 |\n| 이솔 |\n', ['이솔']),
                            ('지도교사 김가상', ['김가상']), ('담당교사: 김가상', ['김가상']), ('김가상 보건교사', ['김가상']),
                            ('예금주: 김가상', ['김가상']), ('예금주 김가상', ['김가상']), ('신청인: 박모의', ['박모의']),
                            ('| 이름 |\n|---|\n| 고양시 |\n', ['고양시'])):
            with self.subTest(text=text):
                self.assertEqual(names(text), found)

    def test_left_alone(self):
        for text in ('고양시 선생님 모임', '강원도 학생 대회', '성주군 학생 대회', '한국사 선생님', '한국사\n', '김해시\n',
                     '| 과목 |\n|---|\n| 한국사 |\n| 심리학 |\n', '예금주: 미정', '이름 변경 신청', '성명 기재 요령', '담당: 연구',
                     '담임: 미정', '작성자: 본인', '우리 선생님', '여러 학생', '김철 선생님', '| 과목 | 담당 |\n|---|---|\n| 국어 | 한결 |\n',
                     '| 이름 |\n|---|\n| 없음 |\n| 미정 |\n', '| 교사 |\n|---|\n| 국어 |\n| 영어 |\n', '성명: 홍길동외일',
                     '| 성명 | 서명 |\n|---|---|\n', '|이름|성별|소속|\n|---|---|---|\n', '| 번호 | 성명 | 주소 |\n|---|---|---|\n',
                     '성명|소속|직위', '| 이름 | 전화 |', '| 담임 | 반장 |', '보호자: 조부', '학부모: 동의', '신청인: 단체',
                     '성명: 서명', '이름: 정답', '이름: 조장', '담임: 이번 학기', '| 성명 | 금액 |\n|---|---|\n| 소계 | 3 |\n| 합계 | 5 |\n'):
            with self.subTest(text=text):
                self.assertEqual(names(text), [])

    def test_a_two_syllable_name_is_never_spread(self):
        self.assertFalse(spreadable('김철'))
        self.assertTrue(spreadable('김가을'))


class HtmlTableAcrossBlocksTests(unittest.TestCase):
    def test_a_cut_table_keeps_its_labelled_columns(self):
        head = pp.html_table_head('', '<table><tr><th>이름</th><th>주소</th><th>학번</th><th>계좌번호</th></tr><tr><td>가</td><td>가상리 1</td><td>10101</td><td>110-123-456789</td></tr>')
        row = '<tr><td>나</td><td>가상리 12</td><td>10102</td><td>110-123-456780</td></tr>'
        for kind, value in (('address', '가상리 12'), ('student_id', '10102'), ('account', '110-123-456780')):
            with self.subTest(kind=kind):
                self.assertEqual([(head + row)[a:b] for a, b in pp.occurrences(head + row, kind) if a >= len(head)], [value])
        # The carried header survives a second cut.
        again = pp.html_table_head(head, row)
        self.assertEqual([(again + row)[a:b] for a, b in pp.occurrences(again + row, 'address') if a >= len(again)], ['가상리 12'])
        self.assertEqual(pp.html_table_head(head, row + '</table>'), '')


class WiringTests(unittest.TestCase):
    def test_every_new_kind_is_a_mask_rule(self):
        text = '주소: 서울 강남구 가상로 12\n학번 30215\n차량 12가 3456\n여권번호 M12345678\n'
        expected = {'address': '주소: (주소)\n', 'student_id': '학번 (학번)\n', 'vehicle': '차량 (차량번호)\n', 'id_number': '여권번호 (신분번호)\n'}
        for kind, line in expected.items():
            with self.subTest(kind=kind):
                out, counts = masked(text, kind)
                self.assertIn(line, out); self.assertEqual(counts, {kind: 1})
                self.assertIn(kind, mb.MASK_TYPES); self.assertIn(kind, mb.MASK_KIND_LABELS)

    def test_protected_syntax_is_left_alone(self):
        out, counts = masked('`02-123-4567` [지도](서울특별시-강남구-가상로-12.md) 02-123-4567', 'phone')
        self.assertEqual((out, counts), ('`02-123-4567` [지도](서울특별시-강남구-가상로-12.md) (전화번호)', {'phone': 1}))

    def test_request_text_hides_the_new_kinds_by_default(self):
        out, count = text_masking.sanitize('연락 02-123-4567\n서울 강남구 가상로 12\n학번 30215\n12가 3456\n여권번호 M12345678\n', {})
        self.assertEqual(out, '연락 [가림]\n[가림]\n학번 [가림]\n[가림]\n여권번호 [가림]\n'); self.assertEqual(count, 5)
        off = dict.fromkeys(('phone', 'address', 'student_id', 'vehicle', 'id_number'), False)
        self.assertEqual(text_masking.sanitize('02-123-4567 12가 3456', text_masking.mask_rules(off))[1], 0)
        self.assertTrue(text_masking.mask_rules([{'pattern_kind': 'address'}])['address'])


class PreviewPathTests(unittest.TestCase):
    """The real ② preview reads notes block by block; a table row gets its header from the table."""
    tearDown = base.NotesTests.tearDown; write = base.NotesTests.write; call = base.NotesTests.call
    batch = base.NotesTests.batch; review = base.NotesTests.review

    def setUp(self):
        base.NotesTests.setUp(self)
        self.app._note_backup_root = self.root / 'backups'
        self.app._note_backup_root.mkdir(mode=0o700)

    def test_columns_and_shapes_in_the_preview(self):
        rows = ''.join(f'| {30100 + i} | 가상구 가상동 {i + 1}-2 | {i + 1}쪽 | 2026.10.24 |\n' for i in range(40))
        self.write('명단.md', '# 명단\n\n담임 연락 02-123-4567, 차량 12가 3456, 3학년 2반 교실\n\n'
                   '| 학번 | 주소 | 비고 | 작성일 |\n|---|---|---|---|\n' + rows)
        kinds = ('student_id', 'address', 'phone', 'vehicle', 'id_number')
        job = self.batch([{'mode': 'mask', 'pattern_kind': kind, 'mask_style': 'type'} for kind in kinds])
        manager = self.app.markdown_batch
        self.assertEqual(manager.status(job)['state'], 'preview_ready')
        total = {kind: manager.matches(job, pattern_kind=kind)['total'] for kind in kinds}
        self.assertEqual(total, {'student_id': 40, 'address': 40, 'phone': 1, 'vehicle': 1, 'id_number': 0})
        found = {m['text'] for kind in kinds for m in manager.matches(job, pattern_kind=kind, limit=100)['items']}
        self.assertIn('30139', found); self.assertIn('가상구 가상동 40-2', found)
        self.assertFalse({'40쪽', '2026.10.24', '3학년 2반'} & found)


if __name__ == '__main__':
    unittest.main()
