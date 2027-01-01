"""Conservative, offline e-mail address, date-of-birth and bank account candidates.

Matches are review candidates, never claims of complete identification.
A date counts as a birth date only next to an explicit cue (생년월일·생일·
출생·DOB ...) or inside a Markdown or HTML table column whose header is such a cue,
so ordinary dates (시행일, 회의 날짜) are never candidates by themselves.
An account number likewise needs a cue (계좌·통장·은행 이름) just before it on
the same line, or a table column headed by one.
An address needs a province, a city or a ward by name before a road and building
number (or a district and lot number), an explicit 주소 label, or a building and
unit after the road (인계로 12, 3동 401호), so a place merely mentioned in prose
(경기도 수원시에서 열린 연수) is never one.
Student, passport and postal numbers need their label; a car plate and a
driving licence number have a shape of their own.
"""
import re

# Lookback the preview supplies for a cue split from its date by a block cut.
# A table row is its own block and gets its header from table_head instead.
CONTEXT_BYTES = 128

# Attachment names such as icon@2x.png share the address shape.
_FILE_SUFFIXES = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'bmp', 'tif', 'tiff', 'heic', 'pdf', 'md', 'txt',
                  'hwp', 'hwpx', 'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'csv', 'zip', 'html', 'htm',
                  'js', 'css', 'json', 'mp3', 'mp4', 'mov'}
# ASCII-only boundaries: Korean particles may follow an address (hong@x.com으로).
# Converted Markdown escapes '_' in the local part (a\_b@x.com).
EMAIL = re.compile(r'(?<![A-Za-z0-9.%+\-@\\])[A-Za-z0-9](?:[A-Za-z0-9._%+\-]|\\_)*'
                   r'@(?:[A-Za-z0-9](?:[A-Za-z0-9\-]*[A-Za-z0-9])?\.)+(?P<tld>[A-Za-z]{2,24})'
                   r'(?![A-Za-z0-9_\-]|\.[A-Za-z0-9])')

_SEP = r'[ \t\u00a0]*\\?[.\-/][ \t\u00a0]*'
_MONTH = r'(?:0?[1-9]|1[0-2])'
_DAY = r'(?:0?[1-9]|[12][0-9]|3[01])'
DATE = (r'(?<![0-9])(?:'
        r'(?:(?:19|20)[0-9]{2}|[0-9]{2})' + _SEP + _MONTH + _SEP + _DAY +
        r'|(?:(?:19|20)?[0-9]{2})[ \t]*년[ \t]*' + _MONTH + r'[ \t]*월[ \t]*' + _DAY + r'[ \t]*일'
        r'|(?:19|20)[0-9]{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01])'
        # Six digits stay a birth date only when no RRN tail follows.
        r'|[0-9]{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01])(?!\\?[- ]?[1-8][0-9]{6})'
        r')(?![0-9])')
_CUE_WORDS = (r'생년[ \t]?월[ \t]?일|출생[ \t]?년월일|출생일|출생|생년|생일'
              r'|(?i:date[ \t]of[ \t]birth|birth[ \t]?date|birthday|dob)')
# Cue, optional (yyyy.mm.dd)-style note, particle, then a field separator,
# a table cell delimiter or '_' in a file name. Bold/italic marks may wrap it.
CUE_BEFORE = re.compile(r'(?<![가-힣A-Za-z])(?:' + _CUE_WORDS + r')[*_]*(?:\([^)\n]{0,12}\))?(?:은|는|이|가)?'
                        r'[ \t\u00a0*_]*(?:[:：=|\-–—][ \t\u00a0*_]*)?(?:\([ \t]*)?(?P<date>' + DATE + r')')
# 2008년 3월 15일생 / 2008.03.15 출생 / 2008. 3. 15. 출생 / 2008.3.15(생), never 15일 생산.
CUE_AFTER = re.compile(r'(?P<date>' + DATE + r')\.?[ \t]*(?:\([ \t]*)?(?:출생|생)(?:이다|입니다|이며|이고|으로|인)?(?![가-힣])')
# A cell may end the date with the usual Korean full stop (2008. 3. 15.).
_CELL_DATE = re.compile(r'[ \t*_]*(?P<date>' + DATE + r')\.?[ \t*_]*')
_HEADER = re.compile(r'(?:' + _CUE_WORDS + r')(?:\([^)\n]{0,12}\))?')

# Account numbers: 2-5 groups split by '-' or a space, or one run, 10-14 digits.
# '.' and '/' never split one, so dates stay out; 01x phones, 0xx-xxx-xxxx
# landlines and 6-7 resident numbers are left to their own kinds.
_ACCOUNT = re.compile(r'(?<![0-9A-Za-z_])(?<![A-Za-z]-)[0-9]{2,7}(?:(?:\\?-|[ \u00a0])[0-9]{2,8}){1,4}(?![0-9A-Za-z])(?!\\?-[0-9A-Za-z])'
                      r'|(?<![0-9A-Za-z_])(?<![A-Za-z]-)[0-9]{10,14}(?![0-9A-Za-z])(?!\\?-[0-9A-Za-z])')
_PHONE_LIKE = re.compile(r'01[016789](?:\\?[- ])?[0-9]{3,4}(?:\\?[- ])?[0-9]{4}'
                         r'|0(?:2|3[1-3]|4[1-4]|5[0-5][0-9]?|6[1-4]|70|80)(?:\\?[- ])[0-9]{3,4}(?:\\?[- ])[0-9]{4}')
_RRN_LIKE = re.compile(r'[0-9]{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01])(?:\\?[- ])[1-8][0-9]{6}')
# Common words (우리·하나·부산 ...) count only as '...은행'.
_BANKS = (r'(?:KB[ \t]?)?국민(?:은행)?|신한(?:은행)?|(?:NH[ \t]?)?농협(?:은행)?|(?:IBK[ \t]?)?기업은행|카카오[ \t]?뱅크|토스[ \t]?뱅크'
          r'|케이[ \t]?뱅크|K[ \t]?뱅크|새마을(?:금고)?|우체국|수협(?:은행)?|신협|SC[ \t]?제일(?:은행)?|(?:한국)?씨티(?:은행)?|iM[ \t]?뱅크'
          r'|(?:우리|하나|대구|부산|경남|광주|전북|제주|산업)은행')
_ACCOUNT_WORDS = r'(?:입금[ \t]?)?계좌(?:[ \t]?번호)?|통장(?:[ \t]?번호)?|' + _BANKS
# Between cue and number only separators, a short (note), a particle or a bank
# name, so '계좌 정보 없음. 문서번호 1234-…' stays out.
_ACCOUNT_GAP = re.compile(r'(?:[ \t\u00a0:：=|\-–—\[\]*_,·/;]|\([^)\n0-9]{0,12}\)|은|는|이|가|및|번호|정보|사본|' + _BANKS + r'){0,12}')
_ACCOUNT_CUE = re.compile(r'(?<![가-힣A-Za-z])(?:' + _ACCOUNT_WORDS + r')' + _ACCOUNT_GAP.pattern + r'$')
_CELL_ACCOUNT = re.compile(r'[ \t*_]*(?P<account>' + _ACCOUNT.pattern + r')[ \t*_]*')
_ACCOUNT_HEADER = re.compile(r'(?:' + _ACCOUNT_WORDS + r'|은행)(?:\([^)\n]{0,12}\))?')


def _account_number(value):
    digits = sum(c.isdigit() for c in value)
    return 10 <= digits <= 14 and not _PHONE_LIKE.fullmatch(value) and not _RRN_LIKE.fullmatch(value)


# A run of digit groups; _account_prefix picks the account at its start, so
# '계좌 110-123-456789 10000원' keeps the account and leaves the amount.
_ACCOUNT_RUN = re.compile(r'(?<![0-9A-Za-z_])(?<![A-Za-z]-)[0-9]{2,14}(?:(?:\\?-|[ \u00a0])[0-9]{1,14}){0,6}')
_ACCOUNT_END = re.compile(r'(?![0-9A-Za-z])(?!\\?-[0-9A-Za-z])')
_GROUP = re.compile(r'[0-9]+')


def _account_prefix(text, run):
    """End of the account number a digit run starts with, else None.

    With a hyphen the number ends at the first space (110-123-456789 12개월).
    Space-only groups (110 123 456789) take the longest prefix of 2-5 groups,
    but not one ending in a one- or two-digit count glued to a unit (… 12개월)."""
    groups = list(_GROUP.finditer(text, run.start(), run.end()))
    count = len(groups)
    if '-' in run[0]:
        count = next((i+1 for i, (g, nxt) in enumerate(zip(groups, groups[1:]))
                      if not text[g.end():nxt.start()].endswith('-')), count)
        candidates = [count]
    else:
        candidates = range(min(count, 5), 0, -1)
    for k in candidates:
        if not 1 <= k <= 5 or any(len(g[0]) < 2 for g in groups[:k]): continue
        end = groups[k-1].end()
        unit = k > 1 and '-' not in run[0] and len(groups[k-1][0]) <= 2 and re.match('[가-힣]', text[end:end+1])
        if _account_number(text[run.start():end]) and _ACCOUNT_END.match(text, end) and not unit:
            return end
    return None

def _cued_accounts(text):
    """Account numbers right after a cue on the same line; a list continues it
    (계좌: 신한 110-…, 3333-01-…)."""
    last = None
    for run in _ACCOUNT_RUN.finditer(text):
        end = _account_prefix(text, run)
        if end is None: continue
        start = run.start()
        # The cue window never crosses a line; the gap pattern holds no newline.
        before = text[max(0, start-48):start].rsplit('\n', 1)[-1]
        if _ACCOUNT_CUE.search(before) or (last is not None and _ACCOUNT_GAP.fullmatch(text, last, start)):
            last = end; yield start, end

# --- 4단계 (2026-12-24): address, student number, car plate, passport and driving licence ---
_SIDO_FULL = (r'(?:서울특별시|서울시|부산광역시|부산시|대구광역시|대구시|인천광역시|인천시|광주광역시|광주시|대전광역시|대전시'
              r'|울산광역시|울산시|세종특별자치시|세종시|경기도|강원특별자치도|강원도|충청북도|충청남도|전북특별자치도|전라북도'
              r'|전라남도|경상북도|경상남도|제주특별자치도|제주도)')
# Short forms are also ordinary words (경기, 대구, 광주), so a 시·군·구 must follow them.
_SIDO_SHORT = r'(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주)'
_SIGUNGU = r'[가-힣]{1,5}(?:시|군|구)'
_CITIES = '|'.join('''
수원 성남 고양 용인 부천 안산 안양 화성 평택 시흥 파주 김포 광명 군포 이천 오산 하남 양주 구리 안성 포천 의왕 여주 과천
남양주 의정부 동두천 춘천 원주 강릉 동해 태백 속초 삼척 청주 충주 제천 천안 공주 보령 아산 서산 논산 계룡 당진 전주
군산 익산 정읍 남원 김제 목포 여수 순천 나주 광양 포항 경주 김천 안동 구미 영주 영천 상주 문경 경산 창원 진주 통영
사천 김해 밀양 거제 양산 제주 서귀포 가평 양평 연천 홍천 횡성 영월 평창 정선 철원 화천 양구 인제 고성 양양 보은 옥천
영동 증평 진천 괴산 음성 단양 금산 부여 서천 청양 홍성 예산 태안 완주 진안 무주 장수 임실 순창 고창 부안 담양 곡성
구례 고흥 보성 화순 장흥 강진 해남 영암 무안 함평 영광 장성 완도 진도 신안 군위 의성 청송 영양 영덕 청도 고령 성주
칠곡 예천 봉화 울진 울릉 의령 함안 창녕 남해 하동 산청 함양 거창 합천 기장 달성 강화 옹진 울주
'''.split())
# Wards by name, for an address written without its city (팔달구 인계로 12); 연구 결과로 3 is not one.
_WARDS = '|'.join('''
종로 중 용산 성동 광진 동대문 중랑 성북 강북 도봉 노원 은평 서대문 마포 양천 강서 구로 금천 영등포 동작 관악 서초 강남 송파
강동 서 동 남 북 영도 부산진 동래 해운대 사하 금정 연제 수영 사상 수성 달서 미추홀 연수 남동 부평 계양 제물포 영종 검단 광산
유성 대덕 장안 권선 팔달 영통 수정 중원 분당 만안 동안 상록 단원 덕양 일산동 일산서 처인 기흥 수지 원미 소사 오정 만세 효행
병점 동탄 상당 서원 흥덕 청원 동남 서북 완산 덕진 의창 성산 마산합포 마산회원 진해
'''.split())
# A particle may follow a building number (12로, 12에서), a counter or a range may not (12명, 3가지, 12도, 2에서 3명).
_NUMBER_END = (r'(?:(?![0-9가-힣A-Za-z])|(?=으?로|에(?!서[ \t]?[0-9])|의(?![가-힣])|은|는|을|를|까지|부터|와(?![가-힣])|이다|이고|이며|이에요|이라|예요|였|입니다'
               r'|임(?![가-힣])|라고|라는|라서))')
_COUNTERS = r'명|학년|학기|반|개|부|회(?!의)|차|시간|분|장|팀|모둠|번|권|쪽|과목|가지|매|대|건'
_NOT_A_COUNT = (r'(?![ \t]*(?:,[ \t]*[0-9]{1,5}[ \t]*(?:' + _COUNTERS + r')|(?:' + _COUNTERS + r'|월|일|인))'
                r'(?:[^가-힣]|$|씩|이|은|의|을|에|으로|만|까지|추천|교|기|시))')
# After 동 or 층 particles are listed (1동대표 is no unit); after 호 the few words that make it something else are.
_PARTICLE = (r'(?:(?![가-힣])|(?=으?로|에|의|은|는|을|를|이|가|와|과|도|까지|부터|입니다|임|인|라고|라는|라서|예요|였|만|랑|처럼|보다|쯤|께|하고))')
_UNIT_NUMBER = r'[0-9]{1,4}호(?:실|(?!선|기|관|차|점|형|텔|봉|발))'
_DISTRICT = r'[가-힣0-9]{1,8}(?:동|읍|면|리|가)'
_ROAD = r'[가-힣0-9]{1,12}(?:로|길)(?:[ \t]?[0-9]{1,4}번?길)?(?:[ \t]?[0-9]가)?'
_NUMBER = r'[0-9]{1,5}(?:\\?-[0-9]{1,5})?'
# After the number: building, unit, floor and the legal-district note in brackets.
_ADDRESS_NOTE = r'(?:[ \t]*\([가-힣0-9]{1,8}(?:동|가|리|읍|면)(?:,[ \t]*[^)\n|<>]{1,20})?\))?'
_ADDRESS_TAIL = (_ADDRESS_NOTE + r'(?:,?[ \t]*[0-9A-Za-z가-힣]{1,15}(?:아파트|빌라|오피스텔|맨션|빌리지|타운|빌딩|상가|타워|주택|프라자|플라자))?'
                 r'(?:,?[ \t]*[0-9A-Za-z]{1,5}동' + _PARTICLE + r')?(?:,?[ \t]*(?:지하[ \t]?)?[0-9]{1,3}층' + _PARTICLE + r')?'
                 r'(?:,?[ \t]*' + _UNIT_NUMBER + r')?' + _ADDRESS_NOTE)
_ADDRESS_BODY = (r'(?:(?:' + _DISTRICT + r'[ \t]+){0,2}' + _ROAD + r'[ \t]?' + _NUMBER +
                 r'|' + _DISTRICT + r'(?:[ \t]+' + _DISTRICT + r')?[ \t]+(?:산[ \t]?)?' + _NUMBER + r'(?:번지)?)')
# Words that end like a road before a number: 별도로 2부, 온라인으로 2, 학년별로 3, 비상 통로 2. Only the forms below
# that have no city, or a particle after the number, ask for this.
_NOT_A_ROAD = (r'(?![가-힣]{0,11}으로[ \t]?[0-9])'
               r'(?![가-힣]{2,10}별로[ \t]?[0-9])'  # 학교급별로 2; 샛별로 12 is a road
               r'(?![가-힣]{0,6}(?:활동|평가|행동|운동|참가|추가|휴가|국가)[ \t]+[0-9])'
               r'(?![가-힣]{0,6}(?:통|진입|출입|보행|산책|등산|대피|우회|경|복도|교실)로[ \t]?[0-9])'
               r'(?!(?:별도|별|새|대체|따|바|스스|실제|서|임의|그대|추가|주|제|때때|진짜|절대|상대|차례|순서대|위|아래|뒤|이|그|저|어디|여기|거기'
               r'|멀|홀|함부|억지|수시|의외|결과|날|도|각자|단체|대표|전체|진|가|세|차|도보|버스|택시|지하철|전철|기차|자전거|별지|과제)로[ \t]?[0-9])')
_ADDRESS_HEAD = (r'(?:' + _SIDO_FULL + r'[ \t]+(?:' + _SIGUNGU + r'[ \t]+){0,2}'
                 r'|' + _SIDO_SHORT + r'[ \t]+(?:' + _SIGUNGU + r'[ \t]+){1,2}'
                 r'|세종[ \t]+'
                 # No province: a city or county by name (필요시 별도로 2 is not one), a city and its ward, or a county and its town.
                 r'|(?:' + _CITIES + r')(?:시|군)[ \t]+(?:[가-힣]{1,4}구[ \t]+)?'
                 r'|[가-힣]{2,4}시[ \t]+[가-힣]{1,4}구[ \t]+'
                 r'|[가-힣]{2,4}(?:시|군)[ \t]+(?=[가-힣0-9]{1,8}(?:읍|면)[ \t]))')
_ADDRESS_START = r'(?<![가-힣A-Za-z0-9])(?:\(?[0-9]{5}\)?[ \t]+)?'
ADDRESS = re.compile(_ADDRESS_START + _ADDRESS_HEAD + _ADDRESS_BODY + r'(?![0-9가-힣A-Za-z])' + _ADDRESS_TAIL)
# The same with a particle after the number (중앙로 12로 이사) or a ward and no city (팔달구 인계로 12).
_ADDRESS_LOOSER = re.compile(_ADDRESS_START + r'(?:' + _ADDRESS_HEAD + r'|(?:(?:' + _CITIES + r')[ \t]+)?(?:' + _WARDS + r')구[ \t]+)'
                             + _NOT_A_ROAD + _ADDRESS_BODY + _NUMBER_END + _NOT_A_COUNT + _ADDRESS_TAIL)
# A road, number, building and unit need no city: 인계로 12, 3동 401호.
_ROAD_AND_UNIT = re.compile(r'(?<![가-힣A-Za-z0-9])' + _NOT_A_ROAD + _ROAD + r'[ \t]?' + _NUMBER
                            + r'(?=' + _ADDRESS_NOTE + r'(?:,?[ \t]*[0-9A-Za-z가-힣]{1,15}(?:아파트|빌라|오피스텔|맨션|빌리지))?,?[ \t]*[0-9A-Za-z]{1,5}동,?[ \t]*'
                            r'(?:[0-9]{1,3}층[ \t]*)?' + _UNIT_NUMBER + r')' + _ADDRESS_TAIL)
# 가상아파트 101동 1001호 with no city before it; a bare 2동 301호 is a classroom as often as a home.
_APARTMENT = re.compile(r'(?<![가-힣A-Za-z0-9])[0-9A-Za-z가-힣]{1,15}(?:아파트|빌라|오피스텔|맨션|빌리지)[ \t]*'
                        r'[0-9A-Za-z]{1,5}동[ \t]*' + _UNIT_NUMBER)
_ADDRESS_WORDS = r'(?:도로명[ \t]?|지번[ \t]?|현[ \t]?|자택[ \t]?|집[ \t]?)?주소지?|소재지|거주지|자택'
# The labelled value runs to the end of the line or cell.
_ADDRESS_CUE = re.compile(r'(?<![가-힣A-Za-z])(?:' + _ADDRESS_WORDS + r')[*_]*[ \t]*[:：][ \t*_]*'
                          r'(?P<address>[^\s|<>*_][^\n|<>]{2,118}[^\s|<>*_.,;])')
# The same words without a colon (주소는 …, 주소(…)), and 집. Nothing but the place itself may follow them, and a lot
# number needs its city, ward or county: 집은 우리 3 is not a place. 집 says so little that without a colon it needs
# one before a road too (집은 도보로 15). The gaps are bounded: a long run of spaces or stars must stay cheap.
_ADMIN = r'[가-힣]{1,7}(?:도|시|군|구)[ \t]+'
_SAID_GAP = r'[*_]{0,3}(?:은|는|이|가)?[ \t]{0,4}'
_SAID_ROAD = r'(?:' + _DISTRICT + r'[ \t]+){0,2}' + _NOT_A_ROAD + _ROAD + r'[ \t]?' + _NUMBER
_SAID_LOT = r'(?:' + _DISTRICT + r'[ \t]+)?' + _DISTRICT + r'[ \t]+(?:산[ \t]?)?' + _NUMBER + r'(?:번지)?'
_SAID_END = _NUMBER_END + _NOT_A_COUNT + _ADDRESS_TAIL + r')'
_ADDRESS_SAID = (
    re.compile(r'(?<![가-힣A-Za-z])(?:(?:' + _ADDRESS_WORDS + r'|실[ \t]?거주지)' + _SAID_GAP + r'(?:[:：]|\\?\(|（)?|집[*_]{0,3}[ \t]{0,4}[:：])[ \t*_]{0,4}[\'"‘“]?'
               r'(?P<address>(?:(?:' + _ADMIN + r'){0,3}' + _SAID_ROAD + r'|(?:' + _ADMIN + r'){1,3}' + _SAID_LOT + r')' + _SAID_END),
    re.compile(r'(?<![가-힣A-Za-z])집' + _SAID_GAP + r'(?:\\?\(|（)?[ \t*_]{0,4}'
               r'(?P<address>(?:' + _ADMIN + r'){1,3}(?:' + _SAID_ROAD + r'|' + _SAID_LOT + r')' + _SAID_END))
_ADDRESS_HEADER = re.compile(r'(?:' + _ADDRESS_WORDS + r')(?:\([^)\n]{0,12}\))?')
_CELL_ADDRESS = re.compile(r'[ \t*_]*(?P<address>[^\s|<>*_][^\n|<>]{2,118}[^\s|<>*_])[ \t*_]*')
# The place unit and its number inside a labelled value: 가상동 12-3, 가상로 5 (미기재 시 0점 처리 has none).
_ADDRESS_UNIT = re.compile(r'[가-힣0-9](?:동|읍|면|리|로|길|가)[ \t]?' + _NUMBER + r'(?:번지)?(?![0-9가-힣A-Za-z])' + _ADDRESS_TAIL)
_POSTCODE = re.compile(r'(?<![가-힣A-Za-z])(?:우편[ \t]?번호|〒)[ \t]*[:：]?[ \t]*(?P<code>[0-9]{5}|[0-9]{3}\\?-[0-9]{3})(?![0-9])')


def _address_like(value):
    """A labelled value is an address when it names a place unit with a number (주소: 추후 안내 is not)."""
    return _address_end(value) is not None


def _address_end(value):
    """Where the address in a labelled value ends: after its last place unit, number and building detail.
    What follows on the line (… 로 이전하였으며 향후 일정은 3월에 공지) is left as written."""
    end = None
    for match in _ADDRESS_UNIT.finditer(value):
        end = match.end()
    return end


# 학번 20231234, 수험번호 12345678, 개인번호 2023-1234; and a full 3학년 2반 15번. A class alone (2학년 3반) is no one.
_STUDENT_WORDS = r'학번|수험[ \t]?번호|학생[ \t]?개인[ \t]?번호|개인[ \t]?번호|학생[ \t]?번호|학적[ \t]?번호'
_STUDENT_VALUE = r'[0-9]{4,10}(?:\\?-[0-9]{1,6})?'
_STUDENT_CUE = re.compile(r'(?<![가-힣A-Za-z])(?:' + _STUDENT_WORDS + r')[*_]*(?:은|는)?[ \t\u00a0*_]*(?:[:：=|][ \t\u00a0*_]*)?'
                          r'(?P<id>' + _STUDENT_VALUE + r')(?![0-9A-Za-z])(?!\\?-[0-9])')
# 3학년 1반 1번 문항 and 15번 버스 number a question or a bus, and 1번 ~ 30번 a whole class.
_GRADE_CLASS_NUMBER = re.compile(r'(?<![0-9가-힣A-Za-z])[1-6][ \t]?학년[ \t]*[0-9]{1,2}[ \t]?반[ \t]*[0-9]{1,2}[ \t]?번'
                                 r'(?![0-9]|째|호|길|지|[ \t]*(?:문항|문제|버스|[~∼\-–]))')
_STUDENT_HEADER = re.compile(r'(?:' + _STUDENT_WORDS + r')(?:\([^)\n]{0,12}\))?')
_CELL_STUDENT = re.compile(r'[ \t*_]*(?P<id>' + _STUDENT_VALUE + r')[ \t*_]*')

# 12가 3456, 123가4567, 서울 12 가 3456. Only the syllables plates use. The number and its syllable are
# written together unless a region comes first, and no letter or digit touches either end (제12조 3456호, 12조 3456억).
_PLATE_SYLLABLE = '[가나다라마거너더러머버서어저고노도로모보소오조구누두루무부수우주아바사자배하허호]'
VEHICLE = re.compile(r'(?<![0-9A-Za-z가-힣.,\-])(?:' + _SIDO_SHORT + r'[ \t]?[0-9]{1,2}[ \t]?' + _PLATE_SYLLABLE + r'[ \t]?[0-9]{4}'
                     r'|[0-9]{2,3}' + _PLATE_SYLLABLE + r'[ \t]?(?P<serial>[0-9]{4}))(?![0-9A-Za-z가-힣]|[.,\-][0-9])')
# After 차량번호 the spaced form counts too (12 가 3456), and so does a serial that reads as a year.
_VEHICLE_CUE = re.compile(r'(?<![가-힣A-Za-z])(?:차량[ \t]?(?:등록[ \t]?)?번호|차량|차번|번호판)[*_]*[ \t\u00a0*_]*(?:[:：=|][ \t\u00a0*_]*)?'
                          r'(?P<plate>(?:' + _SIDO_SHORT + r'[ \t]?)?[0-9]{2,3}[ \t]?' + _PLATE_SYLLABLE + r'[ \t]?[0-9]{4})(?![0-9A-Za-z가-힣])')
# 17주 2025. 3. 4., 20수 2024: weeks or a count before a year.
_YEAR = re.compile(r'(?:19[5-9]|20[0-4])[0-9]')

# Driving licence: 11-12-123456-78 or 서울 12-123456-78. Passport: one letter and eight digits or M123A4567,
# only after 여권 (a part or model number has the same shape).
LICENCE = re.compile(r'(?<![0-9A-Za-z가-힣\-])(?:(?:1[1-9]|2[0-8])\\?-|' + _SIDO_SHORT + r'[ \t]?)[0-9]{2}\\?-[0-9]{6}\\?-[0-9]{2}(?![0-9A-Za-z]|\\?-[0-9])')
_OTHER_NUMBER = re.compile(r'(?:문서|접수|시행|관리|일련|주문|승인|허가)[ \t]?번호[ \t:：|*_]*$')
_PASSPORT_WORDS = r'여권[ \t]?번호|여권|(?i:passport(?:[ \t]?(?:no\.?|number))?)'
_PASSPORT_VALUE = r'[A-Z][0-9]{8}|[A-Z][0-9]{3}[A-Z][0-9]{4}'
_PASSPORT_CUE = re.compile(r'(?<![가-힣A-Za-z])(?:' + _PASSPORT_WORDS + r')[*_]*(?:은|는)?[ \t\u00a0*_]*(?:[:：=|][ \t\u00a0*_]*)?'
                           r'(?P<id>' + _PASSPORT_VALUE + r')(?![0-9A-Za-z])')
_PASSPORT_HEADER = re.compile(r'(?:' + _PASSPORT_WORDS + r')(?:\([^)\n]{0,12}\))?')
_CELL_PASSPORT = re.compile(r'[ \t*_]*(?P<id>' + _PASSPORT_VALUE + r')[ \t*_]*')

# Kinds whose table column is read from its header, with the header and whole-cell patterns.
COLUMN_KINDS = {'address': (_ADDRESS_HEADER, _CELL_ADDRESS), 'student_id': (_STUDENT_HEADER, _CELL_STUDENT),
                'id_number': (_PASSPORT_HEADER, _CELL_PASSPORT)}

_SEPARATOR = re.compile(r'^[ \t]*\|?(?:[ \t]*:?-{3,}:?[ \t]*\|)+[ \t]*(?::?-{3,}:?[ \t]*)?$')


def _cells(line):
    """(start, end) of each Markdown table cell, honouring escaped pipes."""
    bars = [i for i, c in enumerate(line) if c == '|' and (i == 0 or line[i-1] != '\\')]
    if not bars: return []
    edges = ([-1] if line[:bars[0]].strip() else []) + bars + ([len(line)] if line[bars[-1]+1:].strip() else [])
    return [(a+1, b) for a, b in zip(edges, edges[1:])]


def table_head(head, previous, line):
    """Header and separator lines of the Markdown table a row block belongs to."""
    if '|' not in line: return ''
    if _SEPARATOR.match(line.rstrip('\r\n')) and '|' in previous:
        return previous.rstrip('\r\n')+'\n'+line.rstrip('\r\n')+'\n'
    return head


def _column_dates(text, header_pattern=_HEADER, cell_pattern=_CELL_DATE):
    """Dates (or other values) filling a whole cell under a matching header (Markdown tables)."""
    lines = []
    position = 0
    for line in text.split('\n'):
        lines.append((position, line)); position += len(line)+1
    header = None  # (column indexes) of the table currently being read
    for index, (start, line) in enumerate(lines):
        if '|' not in line:
            header = None; continue
        if _SEPARATOR.match(line) and index:
            above = lines[index-1][1]
            header = {i for i, (a, b) in enumerate(_cells(above))
                      if header_pattern.fullmatch(above[a:b].strip(' \t*_'))} if '|' in above else None
            continue
        if not header: continue
        for i, (a, b) in enumerate(_cells(line)):
            match = cell_pattern.fullmatch(line, a, b)
            if i in header and match and _cell_value(match): yield start+match.start(1), start+match.end(1)


# A table may run past the end of a preview block; its rows up to there still count.
_HTML_TABLE = re.compile(r'<table\b.*?(?:</table\s*>|\Z)', re.I | re.S)
_TABLE_OPEN = re.compile(r'<table\b', re.I)
_TABLE_CLOSE = re.compile(r'</table\s*>', re.I)
_ROW_OPEN = re.compile(r'<tr\b', re.I)
_ROW_CLOSE = re.compile(r'</tr\s*>', re.I)
# A row cut off by the end of a preview block still yields the cells it has.
_HTML_ROW = re.compile(r'<tr\b[^>]*>(.*?)(?:</tr\s*>|(?=<tr\b)|(?=</table)|\Z)', re.I | re.S)
_HTML_CELL = re.compile(r'<(t[hd])\b([^>]*)>(.*?)</\1\s*>', re.I | re.S)
_HTML_TAG = re.compile(r'<[^>]*>')
_COLSPAN = re.compile(r'\bcolspan\s*=\s*["\']?([0-9]{1,2})', re.I)
_ROWSPAN = re.compile(r'\browspan\s*=\s*["\']?([0-9]{1,3})', re.I)


def _cell_value(match):
    groups = match.re.groupindex
    if 'address' in groups: return _address_like(match['address'])
    return 'account' not in groups or _account_number(match['account'])


def _cell_date(text, start, end, cell_pattern=_CELL_DATE):
    """Span of a date (or account) that is the whole visible text of an HTML cell, else None."""
    inner = text[start:end]
    whole = cell_pattern.fullmatch(_HTML_TAG.sub('', inner))
    if not whole or not _cell_value(whole):
        return None
    # The value must be written in one piece, not assembled across tags.
    match = cell_pattern.search(inner)
    return (start + match.start(1), start + match.end(1)) if match and match[1] == whole[1] else None


def _table_rows(text, start, end, state, header_pattern=_HEADER, cell_pattern=_CELL_DATE):
    """Walk the rows of one HTML table, yielding birth-date spans and updating state:
    'header' (birth-date header columns), 'spans' (column -> rows a rowspan still covers)
    and 'width'. A table cut across preview blocks continues from the carried state."""
    for row in _HTML_ROW.finditer(text, start, end):
        cells, column, spans = [], 0, state['spans']
        for cell in _HTML_CELL.finditer(text, row.start(1), row.end(1)):
            while spans.get(column, 0) > 0:
                column += 1
            width = int((_COLSPAN.search(cell.group(2)) or [0, 1])[1]) or 1
            height = int((_ROWSPAN.search(cell.group(2)) or [0, 1])[1]) or 1
            cells.append((column, cell.start(3), cell.end(3)))
            if height > 1:
                for c in range(column, column + width):
                    spans[c] = height
            column += width
        state['width'] = max(state['width'], column, *(c + 1 for c in spans))
        for c in list(spans):
            spans[c] -= 1
            if spans[c] <= 0:
                del spans[c]
        labels = [header_pattern.fullmatch(_HTML_TAG.sub('', text[a:b]).strip(' \t\r\n*_')) is not None
                  for _, a, b in cells]
        for (_, a, b), labelled, nxt in zip(cells, labels, cells[1:] + [None]):
            if labelled and nxt:  # form layout: 생년월일 | 2008.03.15 in one row
                found = _cell_date(text, nxt[1], nxt[2], cell_pattern)
                if found: yield found
        if any(labels) and state['header'] is None:
            state['header'] = {col for (col, _, _), labelled in zip(cells, labels) if labelled}
            continue
        for col, a, b in cells:
            if state['header'] and col in state['header']:
                found = _cell_date(text, a, b, cell_pattern)
                if found: yield found


_CARRIED_HEADERS = {'계좌번호': (_ACCOUNT_HEADER, _CELL_ACCOUNT), '주소': (_ADDRESS_HEADER, _CELL_ADDRESS),
                    '학번': (_STUDENT_HEADER, _CELL_STUDENT), '여권번호': (_PASSPORT_HEADER, _CELL_PASSPORT)}


def _new_state():
    return {'header': None, 'spans': {}, 'width': 0}


def _html_dates(text):
    """Birth dates in HTML tables (PDF tables are kept as HTML): a cell under a
    생년월일-style header cell, or the cell right after one in the same row."""
    for table in _HTML_TABLE.finditer(text):
        yield from _table_rows(text, table.start(), table.end(), _new_state())


def _html_accounts(text):
    """Account numbers in HTML tables, under or right after a 계좌번호-style cell."""
    for table in _HTML_TABLE.finditer(text):
        yield from _table_rows(text, table.start(), table.end(), _new_state(), _ACCOUNT_HEADER, _CELL_ACCOUNT)


def html_table_head(head, text, emit=None):
    """Context for the next preview block while an HTML table is still open after text.

    Large tables, or a line with a literal '|', split a table across blocks. The carried
    context is a synthetic row that rebuilds the computed state: birth-date header columns
    and cells still covered by a rowspan, so later rows keep their column positions.
    Returns '' once the table closes. emit is the byte length of text this block owns;
    a long paragraph's next block repeats the rest, so only the owned part counts."""
    if emit is not None:
        text = text.encode('utf-8')[:emit].decode('utf-8', errors='ignore')
    if '<' not in text:
        return head
    combined = head + text
    opens = [m.start() for m in _TABLE_OPEN.finditer(combined)]
    if not opens or _TABLE_CLOSE.search(combined, opens[-1]):
        return ''
    # A row still open at the cut is carried as written; its remaining cells come next.
    stop, partial = len(combined), ''
    rows = list(_ROW_OPEN.finditer(combined, opens[-1]))
    if rows and not _ROW_CLOSE.search(combined, rows[-1].start()):
        stop, partial = rows[-1].start(), combined[rows[-1].start():]
    state = _new_state()
    for _ in _table_rows(combined, opens[-1], stop, state):
        pass
    # The other labelled columns (계좌번호, 주소, 학번, 여권번호) are carried the same way, each under a label its own
    # header pattern reads again in the next block.
    labels = {column: '생년월일' for column in state['header'] or ()}
    for label, (header, cell) in _CARRIED_HEADERS.items():
        other = _new_state()
        for _ in _table_rows(combined, opens[-1], stop, other, header, cell):
            pass
        for column in other['header'] or ():
            labels.setdefault(column, label)
    if not labels and not state['spans']:
        return '<table>' + partial
    cells = []
    for column in range(state['width']):
        label = labels.get(column, '')
        # This row itself uses one row of the span, so carry one more.
        span = f' rowspan="{state["spans"][column] + 1}"' if column in state['spans'] else ''
        cells.append(f'<td{span}>{label}</td>')
    return '<table><tr>' + ''.join(cells) + '</tr>' + partial


def occurrences(text, kind):
    spans = []
    if kind == 'email':
        spans.extend(m.span() for m in EMAIL.finditer(text) if m.group('tld').lower() not in _FILE_SUFFIXES)
    elif kind == 'birth_date':
        spans.extend(m.span('date') for m in CUE_BEFORE.finditer(text))
        spans.extend(m.span('date') for m in CUE_AFTER.finditer(text))
        spans.extend(_column_dates(text))
        if '<' in text:
            spans.extend(_html_dates(text))
    elif kind == 'account':
        spans.extend(_cued_accounts(text))
        spans.extend(_column_dates(text, _ACCOUNT_HEADER, _CELL_ACCOUNT))
        if '<' in text:
            spans.extend(_html_accounts(text))
    elif kind == 'address':
        spans.extend(m.span() for m in ADDRESS.finditer(text))
        spans.extend(m.span() for m in _APARTMENT.finditer(text))
        # A labelled line holding a full address hides just that; otherwise the labelled value as written.
        for m in _ADDRESS_CUE.finditer(text):
            end = _address_end(m['address'])
            if end is not None and not ADDRESS.match(text, m.start('address')):
                spans.append((m.start('address'), m.start('address') + end))
        spans.extend(m.span() for m in _ADDRESS_LOOSER.finditer(text))
        for said in _ADDRESS_SAID: spans.extend(m.span('address') for m in said.finditer(text))
        spans.extend(m.span() for m in _ROAD_AND_UNIT.finditer(text))
        spans.extend(m.span('code') for m in _POSTCODE.finditer(text))
    elif kind == 'student_id':
        spans.extend(m.span('id') for m in _STUDENT_CUE.finditer(text))
        spans.extend(m.span() for m in _GRADE_CLASS_NUMBER.finditer(text))
    elif kind == 'vehicle':
        spans.extend(m.span() for m in VEHICLE.finditer(text) if not (m['serial'] and _YEAR.fullmatch(m['serial'])))
        spans.extend(m.span('plate') for m in _VEHICLE_CUE.finditer(text))
    elif kind == 'id_number':
        # 문서번호 25-03-000123-01 has the licence shape; its label says what it is.
        spans.extend(m.span() for m in LICENCE.finditer(text)
                     if not _OTHER_NUMBER.search(text[max(0, m.start()-24):m.start()].rsplit('\n', 1)[-1]))
        spans.extend(m.span('id') for m in _PASSPORT_CUE.finditer(text))
    if kind in COLUMN_KINDS:
        header, cell = COLUMN_KINDS[kind]
        spans.extend(_column_dates(text, header, cell))
        if '<' in text:
            for table in _HTML_TABLE.finditer(text):
                spans.extend(_table_rows(text, table.start(), table.end(), _new_state(), header, cell))
    # Sorted by start, longer first: a span overlapping the last kept one loses.
    last = -1
    for start, end in sorted(set(spans), key=lambda item: (item[0], -(item[1]-item[0]))):
        if start >= last:
            last = end; yield start, end
