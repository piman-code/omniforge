"""Conservative, offline e-mail address, date-of-birth and bank account candidates.

Matches are review candidates, never claims of complete identification.
A date counts as a birth date only next to an explicit cue (생년월일·생일·
출생·DOB ...) or inside a Markdown or HTML table column whose header is such a cue,
so ordinary dates (시행일, 회의 날짜) are never candidates by themselves.
An account number likewise needs a cue (계좌·통장·은행 이름) just before it on
the same line, or a table column headed by one.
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
    return 'account' not in match.re.groupindex or _account_number(match['account'])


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
    if state['header'] is None and not state['spans']:
        return '<table>' + partial
    cells = []
    for column in range(state['width']):
        label = '생년월일' if state['header'] and column in state['header'] else ''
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
    # Sorted by start, longer first: a span overlapping the last kept one loses.
    last = -1
    for start, end in sorted(set(spans), key=lambda item: (item[0], -(item[1]-item[0]))):
        if start >= last:
            last = end; yield start, end
