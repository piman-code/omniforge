"""Synthetic evaluation corpus for the three-syllable name finder.

Every name here is generated from syllable lists; none is a real student.
Trap words are split into a tuning list (words the filters were written for)
and a held-out list written separately, so precision is not only measured on
words the rules were built to reject.
"""
import itertools

COMMON_SURNAMES = '김이박최정강조윤장임한오서신권황안송전홍유고문양손배백허남심노하곽성차주우구민류진지엄채원천방공현함변염여추도소석선설마길연위표명기왕금옥육인맹'
RARE_SURNAMES = '탁국어은편용예경봉사모제범빈팽승태반대상형화환동영'
GIVEN = ('민준 서준 도윤 예준 시우 하준 주원 지호 지후 준우 서연 서윤 지우 서현 하은 하윤 민서 지유 윤서 채원 '
         '수아 지아 지민 은서 다은 예은 수빈 소율 하율 예린 영식 정호 순자 영희 철수 미경 현주 은영 성민 동현 '
         '재훈 상우 태윤 건우 유진 가람 나래 보람 한결 다온 정표 한별 운영 지란 은지 '
         '가을 하을 다을 아로 하로 상률 정률 후진 후민 규정 일정 정보 진로 정록').split()
COMPOUND_NAMES = ['남궁민', '황보윤', '제갈현', '선우진', '독고준']
# Shapes an independent review flagged as easy to over-filter.
REVIEW_NAMES = ['김가을', '이하을', '박다을', '최아로', '이하로', '박상률', '이후진', '이정보', '목영진', '이규정', '김일정']
# Surname syllables deliberately outside both lists (very rare in Korea).
UNLISTED_SURNAME_NAMES = ['학민서', '교지호', '수하은', '시도윤']


def names():
    pool = [s + g for s, g in itertools.product(COMMON_SURNAMES, GIVEN)]
    picked = pool[::17][:220] + [s + g for s, g in zip(RARE_SURNAMES, itertools.cycle(GIVEN))]
    return sorted(set(picked + COMPOUND_NAMES + REVIEW_NAMES))


TUNING_TRAPS = ('범교과 폴더명 파일명 수업명 과목명 학교명 담임제 학년도 평가표 교과서 동아리 방과후 시간표 '
                '출석부 계획서 보고서 안내문 공문서 회의록 교무실 행정실 보건실 상담실 도서관 교육청 학부모 '
                '성적표 신입생 전입생 졸업생 재학생 기간제 결재란 최종본 수정본 백업본 고학년 전학년 신학기').split()
HELD_OUT_TRAPS = ('국어과 수학과 영어과 사회과 과학과 음악과 체육과 교육비 급식비 수업료 정보부 교무부 연구부 '
                  '학습지 활동지 문제지 주제명 단원명 성취도 이해도 만족도 장학금 장학생 저학년 문제집 송년회 '
                  '운동회 조회시 하교길 안내장 공지글 우수상 최우수 장려상 표창장 유의점 유인물 서명란 정답지 '
                  '오답률 오늘은 내일은 이번주 이번달 이후로 이전에 이상의 정기적 정상적 기본값 구성원 구분란 '
                  '반장단 부반장 남학생 여학생 연구회 연수원 방문객 방송부 배정표 홍보물 문의처 문서함 마감일 '
                  '마무리 성장기 성적순 원활히 천천히 방법론 진행표 진도표 지원금 지역별 차시별 주간별 주의점 '
                  '하루치 노트북 노란색 용어집 예시문 경기장 사진첩 모둠별 모둠원 제출물 제목줄').split()

# Written after the first tuning round and never used to change the rules.
HELD_OUT_TRAPS_2 = ('교육용 학습용 개인별 학급별 등교시 하교시 점심때 쉬는날 휴업일 개교일 기념일 시상식 입학식 '
                    '졸업식 수료식 발표회 설명회 간담회 학예회 연주회 전시회 공개일 참관일 계획안 수정안 개선안 '
                    '결론부 도입부 전개부 발문지 학습장 연습장 교과목 선택형 서술형 논술형 객관식 주관식 단답형 '
                    '정답률 채점표 채점자 출제자 검토자 감독관 시험장 고사장 대기실 준비물 소지품 분실물 습득물 '
                    '실내화 체육복 교복비 앨범비 학생증 재직증 경력증 연수비 출장지 근무지 근무표 당직표 순번제 '
                    '교대제 정원제 정원외 학생수 교사수 남녀별 학교급 학교별 지역청 분교장 유치부 초등부 중등부 고등부').split()

NAME_CONTEXTS = {
    'line': '메모\n{w}\n끝\n',
    'table_cell': '| 구분 | 비고 |\n|---|---|\n| {w} | 확인 |\n',
    'name_column': '| 번호 | 이름 |\n|---|---|\n| 1 | {w} |\n',
    'html_cell': '<table><tr><td>{w}</td></tr></table>\n',
    'honorific': '오늘 {w} 학생은 발표했다.\n',
    'teacher': '{w} 선생님께 전달했다.\n',
    'field': '담당자: {w}\n',
    'role_prefix': '담임 {w}이 확인함\n',
}
TRAP_CONTEXTS = {
    'line': '메모\n{w}\n끝\n',
    'table_cell': '| 구분 | 비고 |\n|---|---|\n| {w} | 확인 |\n',
    'table_header': '| {w} | 비고 |\n|---|---|\n| 1 | 2 |\n',
    'html_cell': '<table><tr><td>{w}</td></tr></table>\n',
    'prose_student': '{w} 학생에게 안내했다.\n',
    'prose_teacher': '{w} 선생님께 문의\n',
}


def detected(module, text, word):
    start = text.index(word)
    return any(a == start and b == start + len(word) for a, b in module.name_candidates(text))


def evaluate(module):
    """Return per-group counts: {group: (hits, total)}."""
    result = {}
    def run(group, words, contexts):
        for context, template in contexts.items():
            hits = sum(detected(module, template.format(w=w), w) for w in words)
            result[(group, context)] = (hits, len(words))
    run('name', names(), NAME_CONTEXTS)
    run('unlisted_surname', UNLISTED_SURNAME_NAMES, NAME_CONTEXTS)
    run('tuning_trap', TUNING_TRAPS, TRAP_CONTEXTS)
    run('held_out_trap', HELD_OUT_TRAPS, TRAP_CONTEXTS)
    run('held_out_trap_2', HELD_OUT_TRAPS_2, TRAP_CONTEXTS)
    return result


def summary(result):
    def total(group):
        rows = [v for (g, _), v in result.items() if g == group]
        return sum(h for h, _ in rows), sum(t for _, t in rows)
    name_hits, name_total = total('name')
    tune_hits, tune_total = total('tuning_trap')
    held_hits, held_total = total('held_out_trap')
    held2_hits, held2_total = total('held_out_trap_2')
    precision = name_hits / (name_hits + tune_hits + held_hits + held2_hits) if name_hits else 0.0
    return dict(recall=name_hits / name_total, precision=precision,
                name=(name_hits, name_total), tuning_trap=(tune_hits, tune_total),
                held_out_trap=(held_hits, held_total), held_out_trap_2=(held2_hits, held2_total),
                unlisted_surname=total('unlisted_surname'))
