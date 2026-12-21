"""Bounded, offline person-name candidates in explicit fields, standalone lists and table cells.

This is a conservative rule recognizer, not identity confirmation or a model.
It deliberately misses free prose, aliases and unusual spelling.
Every candidate needs a known surname (common or rare) and must not look like a
common school/work word. A table column labelled 이름·성명·학생 accepts its
cells without the surname check. Missing a name is worse than an extra
candidate, so word filters only reject shapes given names practically never take.
List and cell matches are review candidates, not proof that a token is a person.
Only the captured name span is returned; labels and honorifics are preserved.
"""
import re
from bisect import bisect_right

CONTEXT_BYTES = 256
_SURNAMES = frozenset('김이박최정강조윤장임한오서신권황안송전홍유고문양손배백허남심노하곽성차주우구민류진지엄채원천방공현함변염여추도소석선설마길연위표명기왕금옥육인맹')
# Rarer real surnames. Syllables that mostly start ordinary nouns (학·교·수·시)
# stay out; their bearers are still found through an 이름 column or a name list.
_RARE_SURNAMES = frozenset('탁국어은편용예경봉사모제범빈팽승태반라나피감견간계가당순아호후묵종좌평풍필목갈곡궁개담대돈두만매묘복빙삼상섭야영옹요운음저점즙증창초춘탄판포해형화환흥궉근내뇌동단')
_COMPOUND = ('남궁', '황보', '제갈', '선우', '독고', '동방', '사공', '서문')
# Three-syllable words common in school and office notes. Synthetic tuning list;
# kept to words that are not also plausible given names.
_COMMON_WORDS = frozenset('''
범교과 폴더명 파일명 수업명 과목명 학교명 기관명 단체명 업체명 행사명 문서명 학생명 담임제
학년도 평가표 교과서 동아리 방과후 시간표 출석부 명렬표 계획서 보고서 결과서 신청서 동의서
안내문 공문서 기안문 회의록 협의록 상담록 일지록 관찰록 체크표 점검표 현황표 명부표
교무실 행정실 보건실 상담실 과학실 도서관 강당동 체육관 급식실 교장실 교감실 전산실 방송실
교육청 지원청 교육부 학부모 보호자 담임반 교과반 자율반 학생회 학급회 운영위 교직원 교사회
성적표 생기부 세특란 진로반 진로실 창체반 봉사반 독서반
수업안 지도안 교수안 연간표 주간표 월간표 일정표 출결표 학적부 전입생 전출생 신입생
졸업생 재학생 편입생 기간제 시간제 강사료 수당표 예산서 지출서 결재란 협조란 비고란 참고란
요약본 정리본 원본명 사본명 초안본 최종본 수정본 임시본 백업본 목록표 색인표 링크집 메모장
이후로 이전에 정답률 오답률 노트명 태그명 머리말 꼬리말 각주란 본문란 제목란 부제목 소제목 대제목 표제목 그림명 사진명
연락처 연구실 연수원 서명란 서명칸 확인란 진로부 정보부 교무부 연구부 학생부 체육부 방송부 인성부 기획부 생활부
진행자 사회자 지각자 마감일 제출일 주의점
이메일 휴대폰 핸드폰 집전화 주소지 근무지 소속명 직위명 성별란
'''.split())
# Given names essentially never end in these syllables; nouns, adverbs (천천히,
# 정기적) and particles (오늘은 is not caught here; 은 ends many names) often do.
_NOUN_ENDINGS = frozenset('과법층팀처실곳칙본집부를의에와히적물함색북첩줄단시값객치론장')
# Time words that start with a surname syllable (이번주, 오늘은).
_NOUN_HEADS = frozenset(('이번', '오늘', '내일', '어제'))
# Two-syllable nouns that follow a surname-like prefix (고학년, 전학년, 주간표).
_NOUN_TAILS = frozenset('''
학년 교과 과목 활동 평가 계획 자료 회의 수업 시간 결과 현황 명단 안내 공문 업무 담당 과정
교육 행사 체험 상담 급식 학급 학교 교실 문서 번호 목록 출결 성적 시험 과제 독서 봉사
방학 개학 입학 졸업 예산 회계 물품 구입 신청 제출 결재 보고 협의 관리 생활 명부 주소
연락 전화 설문 통계 분석 서식 예시 참고 폴더 파일 링크 메모 노트 요약 년도 학기 단원
선생 교수 학생
'''.split())
# Header labels whose column holds person names.
_NAME_COLUMN = re.compile(r'(?:학생|학부모|보호자)?(?:이름|성명|성함|학생명|학생|담임|담당자|담당교사|교사|보호자|작성자|(?i:name))')
_SEPARATOR = re.compile(r'[ \t]*\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*\r?\n?')
_NON_NAMES = frozenset(('이름', '성명', '작성자', '담당자', '담당', '관리자', '관리팀',
                        '연구팀', '교무실', '행정실', '없음', '미정', '미입력', '비공개',
                        '선생', '선생님', '교수', '교수님', '학생', '사용자', '지원팀'))
_LATIN_NON_NAMES = frozenset(('unknown', 'none', 'admin', 'system', 'support', 'team', 'example', 'name'))
_KOREAN = r'[가-힣]{2,4}'
_LATIN_TOKEN = r"[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ]{1,31}(?:[-'][A-Za-zÀ-ÿ]{1,31})?"
_LATIN = _LATIN_TOKEN + r'(?:[ \t]{1,4}' + _LATIN_TOKEN + r'){1,3}'
_NAME = r'(?P<name>' + _LATIN + '|' + _KOREAN + r')(?![가-힣A-Za-zÀ-ÿ0-9_])'
_FIELD = re.compile(r'(?<![가-힣\w])(?:성명|이름|성함|작성자|담당자|담당|(?i:Name|Author|Contact person))'
                    r'(?:[ \t]{0,8}[:：=|][ \t]{0,8}|[ \t]{1,8}|[ \t]{0,8}(?:은|는)[ \t]{1,8})[\"\']?' + _NAME)
# A Korean particle may follow the honorific or the name (선생님께, 학생은).
_PARTICLE = r'(?:께서는|께서도|께서|께|에게는|에게도|에게서|에게|한테|으로|에서|은|는|이|가|을|를|의|과|와|도|만|이랑|랑)?(?![가-힣\w])'
_HONORIFIC = re.compile(r'(?<![가-힣\w])(?P<name>' + _KOREAN + r')[ \t]?(?:선생님|교수님|교수|학생|님|씨|군|양)' + _PARTICLE)
_ROLE_PREFIX = re.compile(r'(?<![가-힣\w])(?:학생|담임|담임교사|보호자|학부모|선생님|교사|강사)[ \t]{1,4}(?P<name>[가-힣]{3})' + _PARTICLE)
# A job title after the name (최예시 상담교사) and a role label with a colon (회장: 오가상).
# Like the role prefix these are weaker than a 이름 field, so ordinary-word shapes are still refused.
_ROLE_SUFFIX = re.compile(r'(?<![가-힣\w])(?P<name>[가-힣]{3})[ \t]{1,4}(?:상담교사|담임교사|교사|담임|부장|교감|교장|강사|보호자|학부모|어머님|아버님|어머니|아버지)' + _PARTICLE)
_ROLE_FIELD = re.compile(r'(?<![가-힣\w])(?:부회장|회장|부반장|반장|총무|서기|부장|담임|학생|보호자|학부모|상담자|면담자|참석자|대상자|대상)[ \t]{0,4}[:：][ \t]{0,4}(?P<name>[가-힣]{3})(?![가-힣\w])')
# Next to a role word the token is a name unless it names a department, office or form part (진로부, 연락처).
_ORG_ENDINGS = frozenset('과부실팀처청반단')
# A line or list item that starts with a name and a colon (김가상: 성실함).
_LINE_LABEL = re.compile(r'^[ \t]*(?:[-*+][ \t]+)?(?P<name>[가-힣]{3})[ \t]*[:：]', re.M)
_LATIN_HONORIFIC = re.compile(r'(?<![\w])(?:Mr|Ms|Mrs|Dr|Prof)\.[ \t]{1,8}' + _NAME)


def _word_like(name):
    """True for a Korean token shaped like an ordinary noun rather than a name."""
    return (name in _NON_NAMES or name in _COMMON_WORDS
            or len(name) == 3 and (name[-1] in _NOUN_ENDINGS or name[1:] in _NOUN_TAILS
                                   or name[:2] in _NOUN_HEADS))


def _plausible(name, explicit=False):
    """explicit=True for labelled fields, honorifics and role words: the label
    already says "person", so only whole-word lists apply, not shape guesses."""
    if re.fullmatch(_KOREAN, name):
        if name in _NON_NAMES or name in _COMMON_WORDS or not explicit and _word_like(name):
            return False
        return (name[0] in _SURNAMES or name[0] in _RARE_SURNAMES
                or any(name.startswith(s) and len(name) > len(s) for s in _COMPOUND))
    return all(token.lower() not in _LATIN_NON_NAMES for token in name.split())


def spreadable(name):
    """A found name that may be masked as a fixed string everywhere else.

    Role words ("보호자 연락처") skip the shape checks inside their own line;
    copying such a hit to every note multiplies one false positive, so a
    spread name must also pass them.
    """
    return _plausible(name)


_THREE = re.compile(r'[가-힣]{3}')
_LINE_NAME = re.compile(r'^[ \t]*(?P<name>[가-힣]{3})[ \t]*\r?$', re.M)
_TAG_OPEN = re.compile(r'<(?:[A-Za-z/!?]|\s*/?\s*(?:td|th)\b)', re.I)
_CELL_TAG = re.compile(r'<\s*(/?)\s*(td|th)\b', re.I)


def _html_structure(text):
    """Find markup and cell boundaries without interpreting or rewriting HTML.

    Quoted angle brackets and comments stay inside their original tag span.
    Visible text is never joined across tags to manufacture a three-letter name.
    """
    tags, cells = [], []
    cell = None
    start = 0
    while True:
        start = text.find('<', start)
        if start < 0:
            break
        if not _TAG_OPEN.match(text, start):
            start += 1
            continue
        if text.startswith('<!--', start):
            end = text.find('-->', start + 4)
            end = len(text) if end < 0 else end + 3
        else:
            quote = None
            end = len(text)
            for j in range(start + 1, len(text)):
                char = text[j]
                if quote:
                    if char == quote:
                        quote = None
                elif char in ('"', "'"):
                    quote = char
                elif char == '>':
                    end = j + 1
                    break
        tags.append((start, end))
        marker = _CELL_TAG.match(text, start)
        if marker:
            kind = marker.group(2).lower()
            if marker.group(1):
                if cell and cell[0] == kind:
                    cells.append((cell[1], start, kind))
                cell = None
            else:
                # Malformed nested cells do not merge their contents.
                cell = (kind, end)
        start = end
    return tags, cells


def _structured_candidates(text, tags, cells):
    """Yield (start, end, in_name_column, where) for standalone lines and table cells; where is 'line' or 'cell'."""
    for hit in _LINE_NAME.finditer(text):
        yield (*hit.span('name'), False, 'line')
    # Real unescaped pipes delimit independent Markdown cells. A filename,
    # link, prose fragment or a longer word cannot qualify as a complete cell.
    offset = 0
    previous, name_columns = None, frozenset()
    lines = text.splitlines(keepends=True)
    for number, line in enumerate(lines):
        pipes = []
        for hit in re.finditer(r'\|', line):
            p = hit.start(); preceding = p - 1
            while preceding >= 0 and line[preceding] == '\\':
                preceding -= 1
            if (p - 1 - preceding) % 2 == 0:
                pipes.append(p)
        if not pipes:
            previous, name_columns = None, frozenset()
        else:
            edges = [-1] + pipes + [len(line)]
            spans = list(zip(edges, edges[1:]))
            if not line[:pipes[0]].strip():
                spans = spans[1:]
            contents = [line[left + 1:right] for left, right in spans]
            if previous is not None and '-' in line and _SEPARATOR.fullmatch(line):
                # The row above the delimiter row is the header. Cells under an
                # 이름/성명/학생 heading are names whatever their surname.
                name_columns = frozenset(i for i, c in enumerate(previous) if _NAME_COLUMN.fullmatch(re.sub(r'\([^)]*\)|[*_`\s]', '', c)))
            # The row right above a delimiter row is a header (이메일, 연락처), never a name.
            following = lines[number + 1] if number + 1 < len(lines) else ''
            header_row = '-' in following and '|' in following and _SEPARATOR.fullmatch(following)
            for column, ((left, right), content) in enumerate(zip(spans, contents)):
                match = None if header_row else re.fullmatch(r'[ \t]*(?P<name>[가-힣]{3})[ \t\r\n]*', content)
                if match:
                    a, b = match.span('name')
                    yield offset + left + 1 + a, offset + left + 1 + b, column in name_columns, 'cell'
            previous = contents
        offset += len(line)
    tag_starts = [a for a, _ in tags]
    for start, end, kind in cells:
        if kind == 'th':  # header cells label a column; they are not names
            continue
        cursor = start
        parts = []
        index = bisect_right(tag_starts, start - 1)
        while index < len(tags) and tags[index][0] < end:
            a, b = tags[index]
            if cursor < a:
                parts.extend((cursor + m.start(), cursor + m.end())
                             for m in re.finditer(r'\S+', text[cursor:a]))
            cursor = b; index += 1
        if cursor < end:
            parts.extend((cursor + m.start(), cursor + m.end())
                         for m in re.finditer(r'\S+', text[cursor:end]))
        if len(parts) == 1:
            a, b = parts[0]
            if _THREE.fullmatch(text[a:b]):
                yield a, b, False, 'cell'


# Why a span is a candidate, strongest first: one span found several ways keeps the strongest.
REASONS = ('column', 'field', 'honorific', 'role', 'label', 'line', 'cell')


def name_findings(text, prefix=''):
    """Yield (start, end, reason) for actual Unicode spans within text, using bounded same-source context.

    Names stay inside their original line or cell. Prefix participates only in
    search, never replacement. HTML attributes/comments are never name spans,
    even when callers turn Markdown syntax protection off.
    """
    combined = prefix + text
    tags, cells = _html_structure(combined)
    tag_starts = [a for a, _ in tags]
    found = {}
    def accept(a, b, reason, name_column=False, explicit=False, role=False):
        value = combined[a:b]
        if (a < len(prefix) or not _THREE.fullmatch(value)
                or value in _NON_NAMES or (not name_column and not _plausible(value, explicit))
                or role and (value[-1] in _ORG_ENDINGS or role == 'before' and value[1:] in _NOUN_TAILS)):
            return
        index = bisect_right(tag_starts, a) - 1
        if index >= 0 and a < tags[index][1]:
            return
        key = (a - len(prefix), b - len(prefix))
        if key not in found or REASONS.index(reason) < REASONS.index(found[key]):
            found[key] = reason
    for pattern, reason in ((_FIELD, 'field'), (_HONORIFIC, 'honorific'), (_LATIN_HONORIFIC, 'honorific')):
        for match in pattern.finditer(combined):
            accept(*match.span('name'), reason, explicit=True)
    # 'before': the role word comes first, so a following noun (보호자 연락처, 학생 고학년) is the usual false hit.
    for pattern, role in ((_ROLE_PREFIX, 'before'), (_ROLE_FIELD, 'before'), (_ROLE_SUFFIX, 'after')):
        for match in pattern.finditer(combined):
            accept(*match.span('name'), 'role', explicit=True, role=role)
    for match in _LINE_LABEL.finditer(combined):
        accept(*match.span('name'), 'label')
    for a, b, name_column, where in _structured_candidates(combined, tags, cells):
        accept(a, b, 'column' if name_column else where, name_column)
    for key in sorted(found):
        yield (*key, found[key])


def name_candidates(text, prefix=''):
    """The spans of name_findings without their reasons."""
    for a, b, _ in name_findings(text, prefix):
        yield a, b
