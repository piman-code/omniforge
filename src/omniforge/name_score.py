"""How sure the app is that a found word is a person's name. Offline: a few sums over the reasons it was found for.

The detector (name_detection) decides what is a candidate at all; nothing here changes that. The score only
orders the candidates the screen shows and decides which are ticked to begin with. What is masked is what the
user ticks.
"""
from .name_detection import REASONS, _SURNAMES, _word_like

SURE = 4  # points from which a candidate is ticked to begin with
POINTS = {'column': 4, 'field': 3, 'honorific': 2, 'role': 2, 'label': 1, 'line': 1, 'cell': 1, 'model': 1}
REPEAT_PLACES, REPEAT_NOTES = 3, 2

# Everyday three-syllable words that begin with a surname syllable and turn up before 학생/님/선생님 or alone
# in a cell ("조용한 학생", "성실한 학생"). Kept as candidates — someone may bear such a name — but never ticked
# by themselves. Hand-picked; not a dictionary.
COMMON = frozenset('''
조용한 이상한 정직한 성실한 유능한 유명한 유일한 고마운 한가한 강인한 강력한 정확한 정당한 정중한 정교한
신중한 신기한 신선한 신속한 안전한 안정된 편안한 온순한 온화한 우수한 우연한 유사한 유연한 유익한 유쾌한
주요한 진지한 진실한 진정한 차분한 천천히 충분한 최고의 최선의 최근의 최초의 최종의 현명한 화목한 황당한
훌륭한 민감한 민첩한 명랑한 명확한 명백한 방금전 변함은 공정한 공평한 구체적 권위적 긍정적 기본적 남다른
남자인 여자인 여러분 문제의 문제인 문제가 박수를 박수가 배려심 배고픈 백점인 서로의 서툴른 선명한 선량한
성급한 성숙한 소극적 소심한 소중한 손쉬운 송구한 심각한 심심한 안타깝 양호한 엄격한 엄청난 연약한 오래된
오랜만 왕성한 원만한 원활한 위험한 위대한 유치한 육체적 은근한 인상적 임시로 임의로 장난기 장점은 전체적
전문적 전반적 정상적 정서적 조심히 조금씩 주도적 지속적 지나친 진취적 차가운 채택된 천진한 추가로 하나의
하나씩 한결같 한동안 한번은 함께한 허약한 현재의 홍보용 황급히 고유의 고집센 고학년 곽란한 구김살 길다란
도움이 도전적 마음이 마지막 명예의 모범적 무난한 반가운 반듯한 방과후 배우는 변함없 선도적 설레는 소통이
'''.split())


def score(name, reasons, places, notes):
    """(points, 'sure' | 'check', common) for one distinct candidate.

    reasons: {reason code: number of places}; a place of an older preview has no code and counts for nothing.
    """
    known = [r for r in reasons if r in REASONS and reasons[r] > 0]
    points = max((POINTS[r] for r in known), default=0)
    if len(known) > 1: points += 1
    if places >= REPEAT_PLACES or notes >= REPEAT_NOTES: points += 1
    if name[:1] in _SURNAMES: points += 1
    common = name in COMMON
    if common: points -= 3
    if _word_like(name): points -= 2
    # The model alone never makes a name sure, however often it finds the word: ticking it is the user's.
    # Nor is a name of two syllables: picked, it is masked inside other words too (이수 in 이수증, 김철 in 김철수).
    return points, 'sure' if points >= SURE and not common and known != ['model'] and len(name) > 2 else 'check', common
