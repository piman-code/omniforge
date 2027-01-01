"""Other ways a listed name is written: 김하나 → "김 하나", "하나야", "하나 어머니", "하나". Offline rules only.

A name list masks its names as fixed strings. A note also calls the same person by the given name alone,
and that is where a list stops. Three shapes are found, each with a reason code kept beside the match:

  v_spaced  the surname, one or two blanks, the given name, at the edges of a word ("김 하나는"), or a name of three
            or more syllables with blanks elsewhere too, as a form or a table column sets it ("김 하 나", "김하 나")
  v_call    the given name where someone is plainly called or spoken of ("하나야", "서연이는", "하나 어머니");
            only the given name is the match, the rest stays
  v_given   the given name alone, before a particle, 님/씨/군/양 or the end of a word ("하나는", "서연이")

A two-syllable given name is often an everyday word (하나의 방법, 수정이 필요하다). Such places are still found
but start unticked (doubt()); the screen shows how many there are and the user decides.
The detector (name_detection) is not involved: this reads only names the user already chose.
"""
from functools import lru_cache
import re

from .name_detection import _COMPOUND, _RARE_SURNAMES, _SURNAMES

REASONS = ('v_spaced', 'v_call', 'v_given')

# Given names that are also everyday words. Hand-picked; not a dictionary.
GIVEN_COMMON = frozenset('''
하나 우리 나라 사랑 지금 마음 소리 이슬 보람 한결 다운 지원 수정 정원 지수 미래 가을 하늘 다정 인성
수영 동기 시연 재현 인정 상태 주연 기쁨 현재 소망 유리 진주 보라 은행 정상 지성 이상 성실 진실 지혜
슬기 은혜 믿음 소원 희망 평화 자유 정의 승리 영광 영원 새벽 바다 누리 마루 여름 겨울 나무 구름 바람
이루 초롱 아름 나래 보배 예쁨 단비 봄비 재미 의미 주의 주인 주장 지도 지구 지식 지위 지역 진행 진술
진심 정리 정보 정답 정말 정식 정성 정숙 정신 정도 성공 성과 성장 성적 성인 세상 세계 소개 소식 수업
수준 수학 시작 시간 시대 시민 시원 신중 신호 실현 안정 연구 연수 연주 영상 영어 영화 예상 예정 용기
유지 의지 이해 인기 인사 인연 일정 자연 재원 전진 정화 조화 준비 중심 지연 태양 현명 현실 화목 효과
효도 대한 민주 경주 경기 경험 동해 서해 남해 전주 상주 영주 공주 동주 미소
나은 지우 영재 준수 상호 철수 정수 주민 기호 경호 승진 재수 우연 정기 수호 선호 미진 유연 동의 성취
'''.split())
# Surnames that are also a word before a noun (이 수정, 한 지원, 전 주장): a spaced name after one is doubted.
_WORD_SURNAMES = frozenset('이한전주고신구현도제모반')
# 우리 엄마 is whose mother, not 우리's.
_NEVER_CALLED = frozenset(('우리',))

# A file name joins words with '_' (도윤_상담), so '_' ends a word here.
_END = r'(?![가-힣A-Za-z0-9])'
_PARTICLE = (r'(?:께서는|께서도|께서|께|에게는|에게도|에게서|에게|한테서|한테|으로|로|에서|이라고|라고|이랑|랑|이나|처럼|보다|까지|부터'
             r'|이에요|예요|입니다|이었다|였다|이다|은|는|이|가|을|를|의|과|와|도|만)?' + _END)
_TITLE = r'(?:학생|(?:담임|교장|교감|부장|교과)?선생|교사|강사|교수|교장|교감|부장|박사|팀장|과장)?(?:님|씨|군|양)?'
_MORE = r'(?:께서는|께도|께|에게까지|에게서는|한테는|한테도|까지도|까지는|부터는|처럼은|보고|이라서|이라는)'
_FAMILY = r'[ \t]?(?:어머니|어머님|아버지|아버님|엄마|아빠|부모님|할머니|할아버지|보호자)' + _PARTICLE
# 서연아, 서연이는: only after a final consonant. 하나야: only after a vowel. A bare 서연이 is also how
# any noun takes 이 (수정이 필요하다), so it is the weaker v_given.
_CALL_CLOSED = re.compile(r'(?:아|이(?:가|는|를|도|와|랑|의|만|네|야|에게|한테))' + _END + '|' + _FAMILY)
_CALL_OPEN = re.compile('야' + _END + '|' + _FAMILY)
_ALONE = re.compile('(?:님|씨|군|양)?' + _PARTICLE)
# After a full name written with blanks: 김 가상선생님께서는, 김 가상에게까지.
_FULL = re.compile(_TITLE + '(?:' + _MORE + _END + '|' + _PARTICLE + ')')
_BLANKS = re.compile(r'[ \t]{1,2}')
_STEP = re.compile('[ \t]{0,3}([가-힣])')
_RUN = re.compile('[가-힣]+')
_HANGUL = re.compile('[가-힣]{2,5}')
_BEFORE = re.compile('[A-Za-z0-9]')


def split(name):
    """(surname, given) of a listed Korean name whose surname is a known one, else None."""
    if not _HANGUL.fullmatch(name): return None
    for surname in _COMPOUND:
        if name.startswith(surname) and len(name) > len(surname): return surname, name[len(surname):]
    if name[0] in _SURNAMES or name[0] in _RARE_SURNAMES: return name[0], name[1:]
    return None


def given_names(names):
    """{given name: [the listed names it comes from]} for given names of two or more syllables."""
    found = {}; listed = set(names)
    for name in dict.fromkeys(names):
        parts = split(name)
        # A listed name that is itself another person's given name is that list entry, not a variant.
        if parts and len(parts[1]) >= 2 and parts[1] not in listed: found.setdefault(parts[1], []).append(name)
    return found


def _closed(word): return (ord(word[-1]) - 0xAC00) % 28 != 0


@lru_cache(maxsize=8)
def _tables(names):
    """(given names, their lengths longest first, {surname: its given names longest first},
    names of three or more syllables, looked for with blanks between any of them) of a list."""
    givens = frozenset(given_names(names)); spaced = {}; apart = frozenset(n for n in names if len(n) > 2 and split(n))
    for parts in filter(None, map(split, names)): spaced.setdefault(parts[0], set()).add(parts[1])
    return (givens, sorted({len(g) for g in givens}, reverse=True),
            {surname: sorted(found, key=len, reverse=True) for surname, found in spaced.items()}, apart, frozenset(n[0] for n in apart))


def _tail(text, given, end):
    """'v_call', 'v_given' or None for what follows a given name that ends at `end`."""
    if given not in _NEVER_CALLED and (_CALL_CLOSED if _closed(given) else _CALL_OPEN).match(text, end): return 'v_call'
    return 'v_given' if _ALONE.match(text, end) else None


def occurrences(text, names, allow=None):
    """Yield (start, end, reason) for the variants in text, in order and never overlapping each other.

    allow: None for every variant, or a set of (reason, text) the caller still wants (file names follow the
    choices made in the body). Every run of Hangul is looked up once, so a list of ten thousand names costs
    about what a short one does.
    """
    givens, lengths, spaced, apart, firsts = _tables(tuple(dict.fromkeys(names)))
    if not spaced: return
    taken = 0
    for run in _RUN.finditer(text):
        a = run.start(); word = run.group()
        if a < taken or a and _BEFORE.match(text[a - 1]): continue
        found = None
        if len(word) < 5 and word[0] in firsts:
            name, end, gaps = word, run.end(), 0
            while len(name) < 5 and (step := _STEP.match(text, end)):  # 김 하 나, 남궁 민 수; the longest listed name wins
                gap = step.end() - 1 > end; gaps += gap; name += step[1]; end = step.end()
                if gaps and name in apart and tuple(text[a:end].split()) != split(name) and (_tail(text, split(name)[1], end) or _FULL.match(text, end)): found = (a, end, 'v_spaced')
        if found is None and word in spaced:
            blanks = _BLANKS.match(text, run.end())
            if blanks:
                for given in spaced[word]:
                    end = blanks.end() + len(given)
                    if text.startswith(given, blanks.end()) and (_tail(text, given, end) or _FULL.match(text, end)): found = (a, end, 'v_spaced'); break
        if found is None:
            for length in lengths:
                reason = _tail(text, word[:length], a + length) if word[:length] in givens else None
                if reason: found = (a, a + length, reason); break
        if found is None: continue
        taken = found[1]
        if allow is None or (found[2], key(text[found[0]:found[1]])) in allow: yield found


def key(text):
    """The text of a variant as its group is named: blanks inside a spaced name become one space."""
    return re.sub(r'[ \t]+', ' ', text)


def given_of(reason, text):
    """The given name a variant match stands for (its own text, or the part after the surname of a spaced name)."""
    if reason != 'v_spaced': return text
    parts = split(re.sub(r'[ \t]', '', text))
    return parts[1] if parts else text


_COUNTED = frozenset('한두세네')


def _all_apart(reason, text):
    """Every syllable apart, as no sentence is. But 이 한 주는 and 이 두 리에서 are: a word surname, then a number."""
    parts = text.split()
    if reason != 'v_spaced' or len(parts) < 3 or any(len(part) > 1 for part in parts[1:]): return False
    return not (parts[0] in _WORD_SURNAMES and parts[1] in _COUNTED)


def doubt(reason, text):
    """Why a variant starts unticked wherever it is found: 'common', 'word' or '' (see also beside()).

    An everyday word alone is doubted (하나의 방법, 수정이 필요하다); so is a name spaced after a surname that
    is itself a word (이 나은 방법, 한 지원 서류). With every syllable apart (이 나 은) it is no sentence, only a name.
    """
    if _all_apart(reason, text): return ''
    if reason == 'v_given': return 'common' if text in GIVEN_COMMON else ''
    if reason == 'v_spaced':
        parts = split(re.sub(r'[ \t]', '', text))
        if parts and text.split()[0] != parts[0]: return 'word'  # 이수 정도 is not 이수정 + 도
        return 'word' if parts and parts[0] in _WORD_SURNAMES else ''
    return ''


def beside(reason, text):
    """True when a variant is taken as the listed person only in a note where a full name of theirs stands.

    A given name alone always (서연은, 칠판을 지우는); an everyday word also where it looks called or spaced
    (문제는 하나야, 수정 보호자 확인란, 문 하나를 열었다).
    """
    if _all_apart(reason, text): return False
    return reason == 'v_given' or given_of(reason, text) in GIVEN_COMMON


def mask(text, names, replacement):
    """A spaced variant masked like its name, blanks kept in place ("김 하나" → "김 ○나"); None when text is not one.

    replacement: the function that masks a name without blanks.
    """
    compact = re.sub(r'[ \t]', '', text)
    if compact == text or compact not in names: return None
    masked = replacement(compact)
    if len(masked) != len(compact): return masked  # a marker such as (이름) has no place for the blanks
    out = []; index = 0
    for char in text:
        if char in ' \t': out.append(char)
        else: out.append(masked[index]); index += 1
    return ''.join(out)
