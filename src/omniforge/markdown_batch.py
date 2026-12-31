"""Offline, disk-backed Markdown batch edits with explicit preview/apply.

Source byte offsets are immutable. Masking jobs retain each explicit selection
and combine overlapping selected ranges once; separate ranges all apply.
Selected secrets retain full-value masking and bypass syntax protection.
General text edits retain first-rule ownership. No replacement is searched
again, and syntax protection and table boundaries remain explicit.
"""
from __future__ import annotations

from array import array
from bisect import bisect_right
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import posixpath
import re
import sqlite3
import stat
import threading
import time
import unicodedata
from urllib.parse import unquote, urlsplit
import uuid
import zipfile

from .markdown_privacy import PrivacyError, directory_fd, relative, references, PATTERNS, _luhn
from .note_path_transaction import rename_file_exclusive
from .paths import directory_path
from . import secret_patterns, institution_patterns, personal_patterns, name_model, name_score, name_variants
from .name_detection import CONTEXT_BYTES as NAME_CONTEXT_BYTES, name_candidates, name_findings
from .text_memo import TextMemo

_REFS = TextMemo(32 * 1024 * 1024)

PAGE_SIZE = 100
NAME_GROUP_LIMIT = 2000  # distinct names one answer carries
NAME_SKIP_LIMIT = 2000
NAME_ALIAS_LIMIT = 5000  # people the pseudonym table holds; the screen lists them all
NAME_GROUP_TEXT = re.compile('[가-힣]{3}')
MODEL_GROUP_TEXT = re.compile('[가-힣]{2,5}')  # the model also finds 이준, 남궁민수 and, joined here, 김 서윤
BLOCK_BYTES = 256 * 1024
OVERLAP_BYTES = 64 * 1024
MAX_LINE_BYTES = 1024 * 1024
MAX_RULES = 20
MAX_QUERY_BYTES = 4096
OUTPUT_NAME = 'MD 내용 정리 사본'
BUSY_STATES = ('queued', 'reading', 'applying', 'validating')
OUTSIDE_ROOT = 'MD_BATCH_ASSET_OUTSIDE_ROOT'
WARNING_ROWS = 100  # links a preview could not find that keep a row; the rest are only counted
WRITE_CHUNK_BYTES = 65536
# Free space for a small terminal receipt/state transaction, never a cap.
FINISH_RESERVE_BYTES = 1024 * 1024
SQL_WRITE_BYTES = 65536
# A preview that was never saved is kept this long; after that its image records are removed and the
# preview has to be made again. An older preview of a folder that has a newer one goes after a day.
EXPIRED = 'MD_BATCH_PREVIEW_EXPIRED'
PREVIEW_KEEP_SECONDS = 30 * 86400
SUPERSEDED_KEEP_SECONDS = 86400
EXPIRE_CHUNK = 20000
# The database file is rewritten smaller only when that frees this much, and never for longer than this.
COMPACT_FREE_BYTES = 200 * 1024 * 1024
COMPACT_FREE_SHARE = 0.3
COMPACT_SECONDS = 60


def verified_generated_output_roots(state_root, relevant):
    """Read authenticated separate outputs without creating a workspace/DB.

    The caller's path predicate runs before receipt I/O, so unrelated output
    trees are never opened while determining a library's exclusions.
    """
    from . import convert as core
    outputs=set()
    md_db=Path(state_root)/'markdown-batch/markdown-batch.sqlite3'
    if not md_db.is_file() or md_db.is_symlink():return outputs
    db=None
    try:
        core.safe_path(md_db,state_root)
        db=sqlite3.connect(md_db.absolute().as_uri()+'?mode=ro',uri=True)
        db.row_factory=sqlite3.Row
        rows=db.execute("SELECT id,output,export_id,fingerprint FROM jobs WHERE output!=''")
        from .markdown_privacy import read_file
        for job in rows:
            try:
                destination=Path(job['output'])
                destination=directory_path(destination)
                if not relevant(destination):continue
                proof=db.execute("SELECT sha FROM artifacts WHERE export=? AND name='PROCESSING.json'",(job['export_id'],)).fetchone()
                if proof is None:continue
                raw=read_file(destination,'PROCESSING.json',1024**2)
                value=json.loads(raw)
                if (hashlib.sha256(raw).hexdigest()!=proof['sha']
                        or value.get('schema')!='omniforge.markdown-batch.v1'
                        or value.get('job_id')!=job['id'] or value.get('fingerprint')!=job['fingerprint']):continue
                outputs.add(destination)
            except (OSError,ValueError,KeyError,TypeError,json.JSONDecodeError):continue
    except (OSError,ValueError,sqlite3.Error):pass
    finally:
        if db is not None:db.close()
    return outputs


class _Connection(sqlite3.Connection):
    def _guard(self, sql, parameters=()):
        if re.match(r'\s*(?:INSERT|UPDATE|DELETE|REPLACE|CREATE|ALTER)\b', sql, re.I):
            size = len(sql.encode()) + sum(len(v.encode()) if isinstance(v, str)
                                          else len(v) if isinstance(v, bytes) else 16
                                          for v in parameters)
            self.space_guard(SQL_WRITE_BYTES + 2 * size)

    def execute(self, sql, parameters=()):
        self._guard(sql, parameters)
        return super().execute(sql, parameters)

    def executemany(self, sql, parameters):
        def checked():
            for row in parameters:
                self._guard(sql, row)
                yield row
        return super().executemany(sql, checked())

    def executescript(self, sql):
        self.space_guard(SQL_WRITE_BYTES + 2 * len(sql.encode()))
        return super().executescript(sql)

    def __exit__(self, *args):
        try:
            if args[0] is None and self.in_transaction:
                self.space_guard(SQL_WRITE_BYTES)
            return super().__exit__(*args)
        finally: self.close()


class _StateWriter:
    """Check ZIP writes, including headers and the central directory."""
    def __init__(self, handle, guard):
        self.handle, self.guard = handle, guard

    def write(self, data):
        written = 0
        for start in range(0, len(data), WRITE_CHUNK_BYTES):
            raw = data[start:start + WRITE_CHUNK_BYTES]
            self.guard(len(raw))
            count = self.handle.write(raw)
            if count != len(raw): _fail('WRITE_INCOMPLETE')
            written += count
        return written

    def __getattr__(self, name):
        return getattr(self.handle, name)


def _fail(code):
    raise PrivacyError('MD_BATCH_' + code)


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def mask_edit_groups(matches, rules):
    """Merge selected masking intervals on original offsets, never on replacements.

    Input is sorted by start. Separate matches remain separate. A partially
    overlapping union uses a full marker so a lower-priority tail cannot leak.
    Contained full-value/type masking retains its approved replacement.
    """
    group=[];end=-1
    core=lambda r:r['end']-len((r.get('tail') or '').encode())   # where the name ends; a fitted particle follows it
    def finish(rows):
        owner=min(rows,key=lambda r:_rule_priority(rules[r['rule']],r['rule']))
        start=min(r['start'] for r in rows);stop=max(r['end'] for r in rows)
        fitted=[r for r in rows if r.get('tail')]
        if fitted and len(rows)>1:
            # 가명 뒤 조사: places meet as their names do. The particle goes along only with the pseudonym it was
            # fitted to; under any other result it stays as written, and where another place lies on it, all is hidden.
            inner=max(core(r) for r in rows)
            if any(r['start']>=inner or r['end']>inner and not(r.get('tail') and core(r)==inner) for r in rows):
                return dict(start=start,end=stop,replacement='(가림)',rule=owner['rule'],members=rows)
            plain=[dict(r,end=core(r),tail='',widened=r) for r in rows]
            merged=finish(plain)
            chosen=[r['widened'] for r in plain if r['replacement']==merged['replacement'] and r['end']==inner and r['widened']['end']>inner]
            merged.update(members=rows,**({'end':chosen[0]['end']} if chosen else {}))
            return merged
        rule=rules[owner['rule']]
        replacement=owner['replacement']
        # A pseudonym (never the ○ form an alias rule falls back to) says nothing of the name it stands for.
        named=lambda r:rules[r['rule']].get('mask_style')=='alias' and PATH_MASK not in r['replacement']
        if len(rows)>1:
            names={r['replacement'] for r in rows if named(r)}  # two people on one place: neither is written
            kept=owner['start']==start and owner['end']==stop and (rule.get('mask_style') in ('type','all','marker') or rule.get('pattern_kind')=='secret' or named(owner) and len(names)==1)
            if not kept:
                # 이름 찾기 and a name list on one place: the person keeps the pseudonym when it covers all of the place.
                whole=[r for r in rows if r['start']==start and r['end']==stop and named(r)]
                replacement=whole[0]['replacement'] if whole and len(names)==1 else '(가림)'
        return dict(start=start,end=stop,replacement=replacement,rule=owner['rule'],members=rows)
    for original in matches:
        row=dict(original)
        if group and row['start']>=end:
            yield finish(group);group=[]
        group.append(row);end=max(end,row['end']) if len(group)>1 else row['end']
    if group:yield finish(group)


def _context_segments(text, base, secrets=(), split=()):
    """Safe display segments retaining original UTF-8 coordinates, never secrets."""
    offsets=[base]
    for char in text: offsets.append(offsets[-1]+len(char.encode()))
    cuts=sorted({0,len(text),*split,*[max(0,min(len(text),x)) for a,b in secrets for x in (a,b)]})
    result=[];remaining=1200
    for a,b in zip(cuts,cuts[1:]):
        if a==b or remaining<=0:continue
        hidden=any(a<q and p<b for p,q in secrets)
        value=secret_patterns.MASK if hidden else text[a:b]
        value=value[:remaining];remaining-=len(value)
        end=offsets[b] if hidden else offsets[a]+len(value.encode())
        result.append([offsets[a],end,value,hidden])
    return result


def _context_position(segments, byte, end=False):
    cursor=0
    for a,b,value,hidden in segments:
        if byte<=a:return cursor
        if byte<b:
            return cursor+(len(value) if end else 0) if hidden else cursor+len(value.encode()[:byte-a].decode())
        cursor+=len(value)
    return cursor


def _compose_context(segments, groups):
    """Project selected edits into safe context; clip only at display boundaries."""
    before=''.join(s[2] for s in segments)
    edits=[]
    for group in groups:
        a=_context_position(segments,group['start']);b=_context_position(segments,group['end'],True)
        if a<b:edits.append((a,b,group['replacement']))
    parts=[];cursor=0
    for a,b,replacement in edits:
        # Several underlying selections can project onto one redacted secret.
        if a<cursor:continue
        parts.extend((before[cursor:a],replacement));cursor=b
    parts.append(before[cursor:])
    return ''.join(parts)


def _rules(value):
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_RULES:
        _fail('RULES_INVALID')
    result = []
    for rule in value:
        if not isinstance(rule, dict): _fail('RULES_INVALID')
        if rule.get('mode')=='mask' or rule.get('operation')=='mask':
            kind=rule.get('pattern_kind',rule.get('kind','literal'));style=rule.get('mask_style','all')
            if kind=='secret' and style in ('all','first','middle','last','type','marker'):style='all'
            needle=rule.get('needle',rule.get('query',''));ignore=rule.get('ignore_whitespace',False)
            if (kind not in ('phone','rrn','card','name','name_list','literal','secret','school','document_number','email','birth_date','phrase','account','address','student_id','vehicle','id_number') or style not in ('all','first','middle','last','type','marker','alias')
                    or (style in ('middle','last') and kind not in ('name','name_list','literal'))
                    # 가명 (2026-12-01): only for names the user gave. Who is whom is never taken from a request or a
                    # saved set: a preview reads it from the table on this Mac (_alias_rules).
                    or (style=='alias' and (kind not in ('name_list','literal') or kind=='literal' and (not isinstance(needle,str) or not _alias_key(needle) or len(needle.encode())>256 or any(ord(c)<32 for c in needle)))) or 'aliases' in rule or 'alias_given' in rule
                    or not isinstance(needle,str) or '\x00' in needle or len(needle.encode())>MAX_QUERY_BYTES
                    or not isinstance(ignore,bool) or (kind!='literal' and ignore)
                    or (kind=='literal' and (not needle or (ignore and not re.sub(r'\s+','',needle))))):
                _fail('MASK_RULE_INVALID')
            # Canonical rules retain the approved UI fields through persistence
            # and reload. Query is internal matching data, never replacement.
            names=rule.get('names',[])
            if kind in ('name_list','school'):
                if (not isinstance(names,list) or not (1 if kind=='name_list' else 0)<=len(names)<=10000 or any(not isinstance(n,str) or not n.strip() or len(n.encode())>256 or any(ord(c)<32 for c in n) for n in names)): _fail('NAME_LIST_INVALID')
                names=list(dict.fromkeys(n.strip() for n in names))
            # 이름 변형 (2026-12-01): a list may also look for other ways its names are written. variant_allow is
            # never taken from a request or a saved set: the app adds it for file names only (variants_for_paths).
            variants=rule.get('variants',False)
            if not isinstance(variants,bool) or variants and kind!='name_list' or 'variant_allow' in rule: _fail('MASK_RULE_INVALID')
            if kind=='phrase':
                # Exact user phrases; one line each, so commas stay inside a phrase.
                if (not isinstance(names,list) or not 1<=len(names)<=1000 or any(not isinstance(n,str) or not n.strip() or len(n.encode())>MAX_QUERY_BYTES or any(ord(c)<32 for c in n) for n in names)): _fail('PHRASE_LIST_INVALID')
                names=list(dict.fromkeys(n.strip() for n in names))
            needle=needle if kind=='literal' else ''
            result.append(dict(mode='mask',operation='mask',pattern_kind=kind,needle=needle,
                               query=needle,mask_style=style,ignore_whitespace=ignore,replacement=''))
            if kind in ('name_list','school','phrase'): result[-1]['names']=names
            if variants: result[-1]['variants']=True
            continue
        q, r = rule.get('query'), rule.get('replacement', '')
        op, ignore = rule.get('operation', 'find'), rule.get('ignore_whitespace', False)
        if (not isinstance(q, str) or not q or not isinstance(r, str)
                or op not in ('find', 'replace', 'delete') or not isinstance(ignore, bool)
                or '\x00' in q + r or len(q.encode()) > MAX_QUERY_BYTES
                or len(r.encode()) > MAX_QUERY_BYTES or (ignore and not re.sub(r'\s+', '', q))):
            _fail('RULES_INVALID')
        result.append(dict(query=q, replacement=r if op == 'replace' else '',
                           operation=op, ignore_whitespace=ignore))
    return result


MASK_STYLES = ('all','first','middle','last','type','marker')
NAME_STYLES = MASK_STYLES+('alias',)
MASK_TYPES = ('name','name_list','phone','rrn','card','school','document_number','secret','literal','email','birth_date','phrase','account','address','student_id','vehicle','id_number')


MD_VIEW_KEYS = frozenset({'mode','rules','bundleId','find','replace','whitespace','protect'})
MASK_VIEW_KEYS = frozenset({'types','literal','schools','nameStyle','maskStyle','maskAll','protect','names'})


def _view_settings(tab, value):
    """The screen's step settings (workspace.js stepSettings), nothing else.

    ② 개인정보 가리기 (2026-11-03) keeps one record for both rule groups: the mask fields and the
    find/replace/delete fields together (the 'protect' box is the mask one). The two older
    shapes, an MD-tab record and a privacy-tab record, are still read and still saved as they
    were, so a record from before the merge keeps loading. `rules` is the typed rule list only;
    mask rules live in the mask fields."""
    text=lambda v,limit:isinstance(v,str) and '\x00' not in v and len(v.encode())<=limit
    if value is None: return None  # the screen's inputs did not fit; the record still says which job was on screen
    if not isinstance(value,dict): _fail('VIEW_INVALID')
    keys=set(value)-{'phrases','variants'}
    if not isinstance(value.get('variants',True),bool): _fail('VIEW_INVALID')
    md_part=keys==MD_VIEW_KEYS; mask_part=keys==MASK_VIEW_KEYS; merged=keys==MD_VIEW_KEYS|MASK_VIEW_KEYS
    if not (md_part or mask_part or merged): _fail('VIEW_INVALID')
    result=dict(value)
    if md_part or merged:
        if (value['mode'] not in ('find','replace','delete') or not isinstance(value['rules'],list)
                or not text(value['find'],MAX_QUERY_BYTES) or not text(value['replace'],MAX_QUERY_BYTES) or not isinstance(value['whitespace'],bool)
                or not (value['bundleId']=='' or isinstance(value['bundleId'],str) and re.fullmatch('[a-f0-9]{32}',value['bundleId']))): _fail('VIEW_INVALID')
        rules=_rules(value['rules']) if value['rules'] else []
        if any(r.get('mode')=='mask' for r in rules): _fail('VIEW_INVALID')
        result['rules']=rules
    if mask_part or merged:
        names=value.get('names')
        # 'phrases' arrived with the phrase type; earlier records lack it.
        if (not text(value.get('phrases',''),256*1024) or not isinstance(value['types'],list)
                or any(t not in MASK_TYPES for t in value['types']) or not text(value['literal'],256*1024) or not text(value['schools'],256*1024)
                or value['nameStyle'] not in NAME_STYLES or value['maskStyle'] not in MASK_STYLES or not isinstance(value['maskAll'],bool)
                or not isinstance(names,list) or len(names)>10000 or any(not text(n,256) for n in names)): _fail('VIEW_INVALID')
    if not isinstance(value['protect'],bool): _fail('VIEW_INVALID')
    return result


def _open(root, name):
    """Regular files only; reject symlinks in every path component."""
    parts = relative(name).split('/')
    fd = directory_fd(root)
    try:
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd); fd = child
        out = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        if not stat.S_ISREG(os.fstat(out).st_mode):
            os.close(out); _fail('FILE_INVALID')
        return os.fdopen(out, 'rb')
    finally:
        os.close(fd)


def _hash_file(root, name):
    with _open(root, name) as src:
        before = os.fstat(src.fileno())
        h = hashlib.sha256()
        for chunk in iter(lambda: src.read(65536), b''): h.update(chunk)
        after = os.fstat(src.fileno())
        if (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino):
            _fail('SOURCE_CHANGED')
        return h.hexdigest(), after.st_size


def _write(root, name):
    parts = relative(name).split('/')
    fd = directory_fd(root)
    try:
        for part in parts[:-1]:
            try: os.mkdir(part, mode=0o700, dir_fd=fd)
            except FileExistsError: pass
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd); fd = child
        out = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        return os.fdopen(out, 'wb')
    finally:
        os.close(fd)


def _html_tag_end(text, start=0):
    """Return the real closing angle bracket, ignoring quoted attribute data."""
    if text.startswith('<!--',start):
        end=text.find('-->',start+4)
        return end+3 if end>=0 else None
    quote=None
    for i in range(start+1,len(text)):
        char=text[i]
        if quote:
            if char==quote: quote=None
        elif char in ('"',"'"): quote=char
        elif char=='>': return i+1
    return None


# The converter writes literal titles with escaped punctuation (\[출장\],
# \[2026\], \_), so a backslash bracket alone is not LaTeX. Math is recognized
# only when the delimited body has a LaTeX command or a math operator. A plain
# ASCII body (x, 2n) counts only inside \( \) (the converter never escapes
# parentheses) or a \[ \] that is the whole line (display math). Tags such as
# \[출장\] or \[Final\] beside a school name stay editable text.
_MATH_PAIR=re.compile(r'\\\(([\s\S]*?)\\\)|\\\[([\s\S]*?)\\\]')


def _math_like(body, ascii_math=False):
    plain=re.sub(r'\\[^A-Za-z0-9\s]','',body)
    if re.search(r'\\[A-Za-z]+|[\^_=+<>{}]',plain): return True
    return ascii_math and bool(plain.strip()) and not re.search(r'[^\x00-\x7f]',plain)


def _math_pair(match, text):
    paren=match.group(1) is not None
    body=match.group(1) if paren else match.group(2)
    return _math_like(body, paren or match.group(0).strip()==text.strip())


def _math_opener(text):
    """An opener with no closer on this line starts multi-line math only when
    nothing or math-like text follows it (a lone "\\[" line, "\\[ \\frac{a}{b}")."""
    tail=_MATH_PAIR.sub('',text)
    for opener in ('\\[','\\('):
        index=tail.find(opener)
        if index>=0 and (not tail[index+2:].strip() or _math_like(tail[index+2:], opener=='\\(' or not tail[:index].strip())): return True
    return False


def _math_line(text):
    if '$$' in text or _math_opener(text): return True
    return any(_math_pair(m, text) for m in _MATH_PAIR.finditer(text))


def _blocks(src, stop, digest=None, minimum_overlap=0):
    """UTF-8 paragraph/window stream. Hard Markdown boundaries never join.

    One physical line is bounded at 1 MiB; its document becomes explicitly
    failed when exceeded. Long prose paragraphs use overlapping windows, so
    bounded queries cannot silently disappear at a chunk boundary.
    """
    effective_overlap=max(OVERLAP_BYTES,minimum_overlap)
    pending, offset, consumed = [], 0, 0
    fence = None; math = False; front = False; first = True
    # The converter writes a TXT source as plain prose inside one literal
    # "```text" block under "# 텍스트 원문"; that block's lines are body text.
    literal_text = False; previous = ''
    tag_pending=[];tag_start=0;tag_line=1;tag_bytes=0
    pending_size = 0; line_number=1; offset_line=1
    def flush():
        nonlocal pending, pending_size, offset, offset_line
        if pending:
            raw = b''.join(pending); pending = []; pending_size = 0
            start = offset; start_line=offset_line; offset += len(raw); offset_line+=raw.count(b'\n')
            return raw.decode('utf-8'), start, len(raw), False, start_line
    while True:
        if stop(): _fail('CANCELLED')
        raw = src.readline(MAX_LINE_BYTES + 1)
        if not raw: break
        if len(raw) > MAX_LINE_BYTES: _fail('LINE_LIMIT_1MIB')
        if digest is not None: digest.update(raw)
        # Valid UTF-8 already rules out binary files. A stray NUL left by a converter
        # (e.g. inside a table cell) is kept as an ordinary character so the note is
        # still scanned instead of blocking a complete scan.
        text = raw.decode('utf-8')
        stripped = text.strip(); begin = consumed; begin_line=line_number; consumed += len(raw); line_number+=raw.count(b'\n')
        if tag_pending:
            tag_pending.append(raw);tag_bytes+=len(raw)
            if tag_bytes>MAX_LINE_BYTES: _fail('HTML_TAG_LIMIT_1MIB')
            tag_text=b''.join(tag_pending).decode('utf-8')
            if _html_tag_end(tag_text,tag_text.find('<')) is not None:
                data=b''.join(tag_pending)
                yield data.decode('utf-8'),tag_start,len(data),False,tag_line
                tag_pending=[];tag_bytes=0;offset=consumed;offset_line=line_number
            continue
        if first and stripped.lstrip('\ufeff') == '---': front = True
        first = False
        fence_match = re.match(r'^\s{0,3}(`{3,}|~{3,})', text)
        math_open = _math_line(stripped)
        tag_open=re.search(r'<(?:[A-Za-z][\w:-]*|!--)(?:\s|$)',stripped)
        unclosed_tag=bool(tag_open and _html_tag_end(stripped,tag_open.start()) is None)
        if unclosed_tag and not (front or fence is not None or math or fence_match or math_open):
            block=flush()
            if block: yield block
            tag_pending=[raw];tag_start=begin;tag_line=begin_line;tag_bytes=len(raw)
            continue
        protected = front or fence is not None or math or bool(fence_match) or math_open or text.startswith(('    ', '\t'))
        literal_line = literal_text and fence is not None and not fence_match
        if literal_line: protected = False
        boundary = protected or literal_line or not stripped or bool(re.match(r'^\s*(?:\||[-*+]\s|\d+[.)]\s|#{1,6}\s|>)', text)) or '|' in text
        if boundary:
            block = flush()
            if block: yield block
            yield text, begin, len(raw), protected, begin_line
            offset = consumed; offset_line=line_number
        else:
            if not pending: offset = begin; offset_line=begin_line
            pending.append(raw); pending_size += len(raw)
            if pending_size >= BLOCK_BYTES:
                data = b''.join(pending)
                # Carry whole lines to keep UTF-8 boundaries intact.
                keep = []; size = 0
                for line in reversed(pending):
                    if size >= effective_overlap: break
                    keep.append(line); size += len(line)
                # A single large line is scanned once. Queries cannot exceed
                # 4096 bytes, so no following line can be silently crossed.
                if len(keep) == len(pending):
                    # A large HTML line must retain its opening tag/quoted
                    # attribute context. Cutting it into an overlap suffix
                    # would let syntax protection and name detection mistake
                    # attribute text for editable body text. The existing
                    # 1 MiB physical-line bound still applies; scan it once.
                    if re.search(r'<(?=[A-Za-z/!?])', text):
                        block = flush()
                        if block: yield block
                        continue
                    cut = max(0, len(data)-effective_overlap)
                    while cut < len(data) and data[cut] & 0xc0 == 0x80: cut += 1
                    keep = [data[cut:]]; size = len(data)-cut
                emit = len(data) - size
                yield data.decode('utf-8'), offset, emit, False, offset_line
                pending = list(reversed(keep)); pending_size = size; offset += emit; offset_line+=data[:emit].count(b'\n')
        if front and begin != 0 and stripped in ('---', '...'): front = False
        elif fence_match:
            mark = fence_match.group(1)
            if fence is None: fence = mark; literal_text = previous == '# 텍스트 원문' and stripped[len(mark):].strip() == 'text'
            elif mark[0] == fence[0] and len(mark)>=len(fence) and not stripped[len(mark):].strip(): fence = None; literal_text = False
        # Lines inside a code fence never open or close math.
        elif fence is not None: pass
        elif '$$' in stripped and stripped.count('$$') % 2: math = not math
        elif _math_opener(stripped): math = True
        elif '\\]' in stripped or '\\)' in stripped: math = False
        if stripped: previous = stripped
    if tag_pending:
        data=b''.join(tag_pending)
        yield data.decode('utf-8'),tag_start,len(data),True,tag_line
    block = flush()
    if block: yield block


def _code_spans(text):
    """Inline/fenced code spans as (start, end), paired in reading order: an opening backtick run
    closes at the next run of the same length, the search continues after that close, and a run
    with no closer is literal text (later runs still pair)."""
    spans = []; position = 0
    while True:
        opening = re.compile(r'`+').search(text, position)
        if not opening: return spans
        ending = re.compile(r'(?<!`)' + re.escape(opening.group()) + r'(?!`)').search(text, opening.end())
        if not ending: position = opening.end(); continue
        spans.append((opening.start(), ending.end())); position = ending.end()


def _protected(text, whole):
    if whole: return [(0, len(text), 'protected_block')]
    spans = []
    # Balance nested parentheses/brackets rather than trusting a regex that
    # would leave a suffix of a URL editable.
    for hit in re.finditer(r'!?\[',text):
        a=hit.start(); i=hit.end(); depth=1
        # "\[" is a literal bracket, never link syntax.
        backslashes=len(text[:i-1])-len(text[:i-1].rstrip('\\'))
        if backslashes%2: continue
        while i<len(text) and text[i]!='\n' and depth:
            if text[i]=='\\': i+=2; continue
            if text[i]=='[': depth+=1
            if text[i]==']': depth-=1
            i+=1
        if depth or i>=len(text): continue
        if text[i] in '([':
            close=')' if text[i]=='(' else ']'; opening=text[i]; nesting=1; i+=1
            while i<len(text) and nesting:
                if text[i]=='\\': i+=2; continue
                if text[i]==opening: nesting+=1
                if text[i]==close: nesting-=1
                i+=1
            spans.append((a,i,'protected_syntax'))
        else:
            # Shortcut reference labels can resolve to a definition elsewhere.
            spans.append((a,i,'protected_reference'))
    spans.extend((a,b,'protected_code') for a,b in _code_spans(text))
    for hit in re.finditer(r'<(?=[A-Za-z/!?])',text):
        end=_html_tag_end(text,hit.start())
        spans.append((hit.start(),end if end is not None else len(text),'protected_html'))
    for hit in re.finditer(r'\$[^$\n]+\$', text): spans.append((*hit.span(), 'protected_syntax'))
    for hit in _MATH_PAIR.finditer(text):
        if _math_pair(hit, text): spans.append((*hit.span(), 'protected_syntax'))
    for hit in re.finditer(r'^\s*\[[^\]\n]+\]:[^\n]*', text, re.M): spans.append((*hit.span(), 'protected_reference'))
    # Table rows are independent blocks; cell delimiters are boundaries.
    for hit in re.finditer(r'\|', text): spans.append((*hit.span(), 'table_boundary'))
    return spans


# Kinds personal_patterns finds; CONTEXT_KINDS of them read a label or a table header before the value.
PERSONAL_KINDS = ('email','birth_date','account','address','student_id','vehicle','id_number')
CONTEXT_KINDS = ('birth_date','account','address','student_id','id_number')


def _is_mask_rule(rule):
    return rule.get('operation')=='mask' or rule.get('mode')=='mask'


def _rule_priority(rule, index):
    # Entire credentials / official identifiers own overlapping shorter names.
    # A whole e-mail address owns a listed name inside its local part.
    # ② 개인정보 가리기 (2026-11-03): every mask rule outranks every find/replace/delete rule the
    # teacher typed, whatever its place in the list, so a phrase rule can never keep a phone
    # number or a listed name from being masked. Within a class the list order still decides.
    return ({'secret':0,'document_number':1,'school':2,'email':2}.get(rule.get('pattern_kind'),3 if _is_mask_rule(rule) else 4), index)


def _mask_semantics(rules, merge=False):
    if merge:return 'selected_mask_union_full_coverage_no_cascade'
    if any(_is_mask_rule(r) for r in rules) and not all(_is_mask_rule(r) for r in rules): return 'mask_rules_then_user_rules_no_cascade'
    if any(r.get('pattern_kind')=='secret' for r in rules): return 'full_secret_value_priority'
    if any(r.get('pattern_kind') in ('school','document_number') for r in rules): return 'document_number_then_school_then_rule_order_no_cascade'
    if any(r.get('pattern_kind')=='email' for r in rules): return 'email_then_rule_order_no_cascade'
    return 'original_source_first_rule_wins_no_cascade'


def _occurrences_why(text, rule, prefix=''):
    """_occurrences with the reason a span was found: a code for the automatic name search, '' for every other rule."""
    if rule.get('mode')=='mask' and rule.get('pattern_kind')=='name':
        yield from name_findings(text, prefix)
        return
    if rule.get('mode')=='mask' and rule.get('pattern_kind')=='name_list' and rule.get('variants'):
        yield from _listed(text, rule, prefix, None)
        return
    for a,b in _occurrences(text, rule, prefix): yield a,b,''


def _listed(text, rule, prefix, allow):
    """(start, end, reason) for a name list: its names as fixed strings (reason '') and, where the rule asks,
    their variants (a name_variants reason). A listed name owns its place; a variant never overlaps one.

    allow: None for every variant, a set of (reason, text) for those only, False for none."""
    combined=prefix+text
    # Literal list strings match inside particles/prose just like the
    # approved preview. Longer listed names own a shared start, and
    # finditer yields non-overlapping ranges for this single rule.
    pattern=re.compile('|'.join(re.escape(n) for n in sorted(rule['names'],key=len,reverse=True)))
    found=[(m.start(),m.end(),'') for m in pattern.finditer(combined)]
    if allow is not False:
        starts=[a for a,_,_ in found];full=list(found)
        for a,b,why in name_variants.occurrences(combined,rule['names'],allow):
            index=bisect_right(starts,b-1)-1  # the last listed name starting before b
            if index<0 or full[index][1]<=a: found.append((a,b,why))
        found.sort()
    for a,b,why in found:
        if a>=len(prefix): yield a-len(prefix),b-len(prefix),why


def _occurrences(text, rule, prefix=''):
    if rule.get('pattern_kind') in ('school','document_number'):
        for a,b in institution_patterns.occurrences(prefix+text,rule['pattern_kind'],rule.get('names',[])):
            if a>=len(prefix): yield a-len(prefix),b-len(prefix)
        return
    if rule.get('pattern_kind') in PERSONAL_KINDS:
        # Birth dates, accounts and the other labelled kinds read a cue or table header from the preceding context.
        for a,b in personal_patterns.occurrences(prefix+text,rule['pattern_kind']):
            if a>=len(prefix): yield a-len(prefix),b-len(prefix)
        return
    if rule.get('mode')=='mask' and rule['pattern_kind']=='phrase':
        # Exact phrases, longest first at a shared start, like listed names.
        pattern=re.compile('|'.join(re.escape(n) for n in sorted(rule['names'],key=len,reverse=True)))
        for match in pattern.finditer(text): yield match.span()
        return
    if rule.get('mode')=='mask' and rule['pattern_kind']=='secret':
        for match in secret_patterns.finditer(prefix+text):
            a,b=match.start()-len(prefix),match.end()-len(prefix)
            if a>=0:yield a,b
        return
    if rule.get('mode')=='mask' and rule['pattern_kind']=='name':
        yield from name_candidates(text, prefix)
        return
    if rule.get('mode')=='mask' and rule['pattern_kind']=='name_list':
        # Outside the body preview (file names, attachments, 변환하면서 가리기) nobody reviews a variant place
        # by place, so only the variants the app handed over as still ticked are looked for.
        allow={(v[0],v[1]) for v in rule['variant_allow']} if rule.get('variants') and rule.get('variant_allow') else False
        for a,b,_ in _listed(text,rule,prefix,allow): yield a,b
        return
    if rule.get('mode')=='mask' and rule['pattern_kind']!='literal':
        # Rolling windows can start in the middle of a digit run. Preserve
        # lookbehind context, so a window boundary never creates a false hit.
        for match in PATTERNS[rule['pattern_kind']].finditer(prefix+text):
            a,b=match.start()-len(prefix),match.end()-len(prefix)
            if a<0: continue
            if rule['pattern_kind']!='card' or _luhn(match.group()): yield a,b
        return
    if not rule['ignore_whitespace']:
        start = 0
        while True:
            start = text.find(rule['query'], start)
            if start < 0: return
            yield start, start + len(rule['query'])
            start += len(rule['query'])
    else:
        chars, positions = [], array('I')
        for i, c in enumerate(text):
            if not c.isspace(): chars.append(c); positions.append(i)
        normalized = ''.join(chars); query = ''.join(c for c in rule['query'] if not c.isspace())
        start = 0
        while True:
            start = normalized.find(query, start)
            if start < 0: return
            a, b = positions[start], positions[start + len(query) - 1] + 1
            # Never consume an unbounded whitespace gap.
            if len(text[a:b].encode()) > OVERLAP_BYTES: _fail('WHITESPACE_SPAN_LIMIT_64KIB')
            yield a, b
            start += len(query)


# Character-level name masks use a white circle (홍○동) in note bodies and in
# file, folder and attachment names alike: '*' is Markdown emphasis in a body,
# and is not allowed in Windows or FAT/exFAT names (and is a shell glob).
# Type masks such as 010-****-**** keep '*' in bodies; a link target names a
# path, so it uses the path form.
PATH_MASK = '\u25cb'
# Wiki link target (not its #fragment or |alias), Markdown link destination
# (one level of parentheses, up to a "title"), reference definition
# destination (not its label) and HTML src/href value. Titles and aliases stay prose.
LINK_TARGET = re.compile(r'(?<=\[\[)[^\]|#\n]*|\]\(<[^>\n]*>|\]\((?:[^()"\n]|\([^()\n]*\))*'
                         r'|^[ \t]*\[[^\]\n]+\]:[ \t]*(?P<ref><[^>\n]*>|\S+)'
                         r'|(?i:\b(?:src|href)\s*=\s*(?:"[^"\n]*"|\'[^\'\n]*\'))', re.M)


def path_form(replacement):
    """A mask replacement as it appears in a path: no brackets, '*' as PATH_MASK."""
    return replacement.replace('[','').replace(']','').replace('*',PATH_MASK)


ALIAS_PREFIX = '학생'
_ALIAS_BAD = re.compile(r'[/\\:*?"<>|\[\]#^`$\x00-\x1f\x7f]')
_ALIAS_AUTO = re.compile(ALIAS_PREFIX+'([A-Z]+)')


def alias_label(index):
    """학생A … 학생Z, 학생AA … for 0, 1, …"""
    letters='';index+=1
    while index: index,rest=divmod(index-1,26);letters=chr(65+rest)+letters
    return ALIAS_PREFIX+letters


def _alias_index(alias):
    match=_ALIAS_AUTO.fullmatch(alias)
    if not match: return -1
    index=0
    for letter in match.group(1): index=index*26+ord(letter)-64
    return index-1


def alias_error(alias, names, taken):
    """Why a pseudonym cannot stand for someone, or ''. names: every real name of the table; taken: the
    pseudonyms of the others. A pseudonym goes into note bodies, file names and links, and must not give a name away."""
    if (not isinstance(alias,str) or not alias or alias!=alias.strip() or len(alias.encode())>64 or _ALIAS_BAD.search(alias)
            or alias[0]=='.' or PATH_MASK in alias or any(unicodedata.category(c) in ('Cc','Cf','Zl','Zp','Co','Cs') for c in alias)): return 'NAME_ALIAS_INVALID'
    if alias in taken: return 'NAME_ALIAS_TAKEN'
    for name in names:
        parts=name_variants.split(name)
        if name==alias or len(name)>=2 and name in alias or parts and len(parts[1])>=2 and parts[1] in alias: return 'NAME_ALIAS_HOLDS_NAME'
    return ''


def _alias_key(name):
    """A name as the pseudonym table holds it."""
    return unicodedata.normalize('NFC',name).strip()


def _alias_names(rules):
    """The names the alias rules of a set stand for, in order, once each."""
    found={}
    for rule in rules:
        if rule.get('mask_style')!='alias': continue
        for name in ([rule['needle']] if rule['pattern_kind']=='literal' else rule['names']): found.setdefault(_alias_key(name))
    return list(found)


def _alias_rules(rules, table):
    """The rules of a preview with its pseudonyms on the alias rules: aliases {name: pseudonym} and, with name
    variants, alias_given {given name: pseudonym} for a given name only one person has. Built once per
    preview, so a place is answered by one lookup."""
    if not table or not any(r.get('mask_style')=='alias' for r in rules): return rules
    # 김하나 and 이하나: 하나 alone is neither of them for sure, so it is hidden, not named. Every name the set
    # knows counts, whichever rule holds it (a typed 이하나 beside a list with 김하나).
    known=[_alias_key(n) for r in rules if r.get('mode')=='mask' for n in (r.get('names',()) if r.get('pattern_kind')=='name_list' else [r['needle']] if r.get('pattern_kind')=='literal' else ())]
    owners=name_variants.given_names(known)
    result=[]
    for rule in rules:
        if rule.get('mask_style')!='alias': result.append(rule); continue
        own={};given={}
        for name in ([rule['needle']] if rule['pattern_kind']=='literal' else rule['names']):
            alias=table.get(_alias_key(name))
            if alias: own[name]=own[unicodedata.normalize('NFC',name)]=own[_alias_key(name)]=alias
        if rule.get('variants'):
            for short in name_variants.given_names(rule['names']):
                bases=owners.get(short,())
                if len(bases)==1 and bases[0] in own: given[short]=own[bases[0]]
        result.append(dict(rule,aliases=own,alias_given=given))
    return result


def _alias(match_text, rule):
    """The pseudonym for one found place, or None where nobody in particular is meant."""
    aliases=rule.get('aliases')
    if not aliases: return None
    if rule['pattern_kind']=='literal': return aliases.get(_alias_key(rule['needle']))
    text=unicodedata.normalize('NFC',match_text)
    if text in aliases: return aliases[text]
    if not rule.get('variants'): return None
    compact=re.sub(r'[ \t]','',text)
    return aliases.get(compact) if compact!=text else rule.get('alias_given',{}).get(text)


# 가명 뒤 조사: (after a final consonant, after a vowel). 학생B이는 → 학생B는, 하나는 → 민준은.
_JOSA = (('은','는'),('을','를'),('과','와'),('이랑','랑'))
_JOSA_KEPT = ('도','의','만','한테','에게')     # after the 이 a given name with a final consonant takes: 서연이도
_JOSA_TAIL = re.compile(r'([가-힣]{1,3})(?!\w)')
_ALIAS_LETTERS = re.compile(r'(?<![A-Za-z])[A-Z]{1,2}$')


def _ending(word):
    """How a word ends when read aloud: 0 a vowel, 1 a final consonant, 2 the final consonant ㄹ, None unknown.
    Hangul by its syllable; one or two capital letters (학생A, 학생AB) and digits by their Korean reading."""
    last=word[-1:]
    if '가'<=last<='힣':
        final=(ord(last)-0xAC00)%28
        return 0 if not final else 2 if final==8 else 1
    if _ALIAS_LETTERS.search(word): return 2 if last in 'LR' else 1 if last in 'MN' else 0
    if last in '0123456789' and last.isascii(): return 2 if last in '178' else 1 if last in '036' else 0
    return None


def _josa(text, end, name, alias, reason):
    """(where the particle after a name ends, the particle that fits the pseudonym) or None to leave the place alone.

    Only a short run of Hangul that ends its word and is a particle this table knows; anything else stays as written.
    A given name with a final consonant takes 이 before its particle (서연이는); that 이 goes with a pseudonym read
    with a vowel. 서연이 alone may be the subject or 서연이 어머니, so the 이 is dropped (never turned into 가) unless
    the place is a full name, which takes no such 이."""
    name=unicodedata.normalize('NFC',name); was=_ending(name); now=_ending(alias)
    if was is None or now is None or not '가'<=name[-1:]<='힣': return None
    found=_JOSA_TAIL.match(text,end)
    if not found: return None
    tail=found.group(1); fit=None
    if was:
        if now==0:
            whole=re.sub(r'[ \t]','',name); given=reason in ('v_call','v_given') or len(whole)<3 or name_variants.split(whole) is None
            if tail=='이': fit='' if given else '가'
            elif tail[0]=='이' and tail[1:] in ('는','가','를','와','랑','야')+_JOSA_KEPT: fit=tail[1:]
            elif tail=='아': fit='야'
            elif tail in ('으로','로'): fit='로' if tail==('로' if was==2 else '으로') else None
            else: fit=next((b for a,b in _JOSA if a==tail),None)
        elif tail==('로' if was==2 else '으로') and now!=was: fit='로' if now==2 else '으로'
    elif now:
        if tail=='가': fit='이'
        elif tail=='로': fit='로' if now==2 else '으로'
        elif tail=='야': fit='아' if reason=='v_call' else '이야'     # 하나야, (called) or 김하나야. (is)
        else: fit=next((a for a,b in _JOSA if b==tail),None)
    return None if fit is None or fit==tail else (found.end(1),fit)


def _replacement(match_text, rule):
    if rule['operation']=='find': return match_text
    if rule['operation']=='mask':
        if rule.get('pattern_kind')=='secret':return secret_patterns.MASK
        style=rule['mask_style']
        if style=='alias':
            # 김하나, 김 하나 and 하나야 all become 학생A (하나야 → 학생A야). Without a pseudonym (a set applied
            # with no preview, a given name two people share) the place is hidden as 홍○○ instead.
            alias=_alias(match_text,rule)
            if alias is not None: return alias
            style='first'
        # Parentheses keep type/full markers usable in file and folder names
        # (square brackets collide with wikilinks). 'all' and 'marker' stay
        # separate saved values but now share one output. Stored preview
        # replacements keep their earlier bracket text.
        if style in ('all','marker'): return '(가림)'
        if style=='type':
            # Only a mobile number keeps the 010 shape; a landline or +82 number says what it was.
            if rule['pattern_kind']=='phone' and re.match(r'\(?0(?!1[016789])|\+|1[5-8]',match_text): return '(전화번호)'
            return {'address':'(주소)','student_id':'(학번)','vehicle':'(차량번호)','id_number':'(신분번호)','phone':'010-****-****','rrn':'******-*******','card':'****-****-****-****','school':'(학교명)','document_number':'(문서번호)','email':'(이메일)','birth_date':'(생년월일)','phrase':'(문구)','account':'(계좌번호)'}.get(rule['pattern_kind'],'(이름)')
        if rule['pattern_kind'] in ('name','name_list','literal'):
            # A one-character listed/literal name must never be revealed in
            # full. Two-character names have no middle, so hide their last
            # character. Stored preview replacements remain immutable; these
            # character-count semantics apply to newly generated previews.
            if len(match_text)<=1: return PATH_MASK
            if rule.get('variants') and (' ' in match_text or '\t' in match_text):
                spaced=name_variants.mask(match_text,rule.get('names',()),lambda name:_replacement(name,rule))
                if spaced is not None: return spaced
            if style=='middle':
                return (match_text[0]+PATH_MASK if len(match_text)==2
                        else match_text[0]+PATH_MASK*(len(match_text)-2)+match_text[-1])
            if style=='last': return match_text[:-1]+PATH_MASK
            return match_text[0]+PATH_MASK*(len(match_text)-1)
        return match_text[0]+PATH_MASK*3
    return rule['replacement']


def _manifest_rules(rules):
    # Named rule persistence is private local state. Exported mask receipts
    # describe decisions without reintroducing the sensitive literal needle.
    return [dict(mode='mask',operation='mask',pattern_kind=r['pattern_kind'],mask_style=r['mask_style'])
            if r['operation']=='mask' else r for r in rules]


# 변환하면서 가리기 (2026-11-10): the vault sync applies a saved rule set to a freshly
# converted note without the ② candidate review. Kinds found by heuristics (a three-letter
# name, a school, a document number, a birth date, a token) may hide an ordinary word, so
# they are applied only when the teacher turns them on for that folder pair.
RISKY_MASK_KINDS = ('name', 'school', 'document_number', 'birth_date', 'secret', 'vehicle')
MASK_KIND_LABELS = {'phone': '전화번호', 'address': '주소', 'student_id': '학번·학년 반 번호', 'vehicle': '차량번호', 'id_number': '여권·운전면허', 'rrn': '주민등록번호', 'card': '카드번호', 'account': '계좌번호', 'email': '이메일',
                    'literal': '직접 입력한 이름', 'name_list': '엑셀 명단 이름', 'phrase': '특정 문구', 'name': '이름 찾기-세글자',
                    'school': '학교명', 'document_number': '문서번호', 'birth_date': '생년월일', 'secret': '토큰·API 키'}


def apply_mask_rules(text, rules):
    """Mask one whole text in memory with saved mask rules; returns (text, {pattern_kind: count}).

    Same decisions as the ② preview with syntax protection on: matches touching link, code,
    HTML, math or table-boundary syntax are left alone, rules rank by _rule_priority and
    overlapping matches merge through mask_edit_groups. Nothing is searched again after a
    replacement. The text is held whole (notes are capped at 64MB by the caller)."""
    rules = _rules(rules)
    if not all(_is_mask_rule(r) for r in rules): _fail('MASK_RULE_INVALID')
    spans = sorted((a, b) for a, b, _ in _protected(text, False))
    merged = []
    for a, b in spans:
        if merged and a <= merged[-1][1]: merged[-1][1] = max(merged[-1][1], b)
        else: merged.append([a, b])
    starts = [a for a, _ in merged]
    def protected(a, b):
        index = bisect_right(starts, b - 1) - 1  # the last protected span starting before b
        return index >= 0 and merged[index][1] > a
    rows = []
    for index, rule in sorted(enumerate(rules), key=lambda pair: _rule_priority(pair[1], pair[0])):
        for a, b in _occurrences(text, rule):
            if a >= b or protected(a, b): continue
            rows.append(dict(start=a, end=b, rule=index, replacement=_replacement(text[a:b], rule)))
    rows.sort(key=lambda r: (r['start'], r['end']))
    counts = {}
    parts = []; cursor = 0
    for group in mask_edit_groups(rows, rules):
        counts[rules[group['rule']]['pattern_kind']] = counts.get(rules[group['rule']]['pattern_kind'], 0) + 1
        parts.extend((text[cursor:group['start']], group['replacement'])); cursor = group['end']
    parts.append(text[cursor:])
    return ''.join(parts), counts


class BatchWorkspace:
    def __init__(self, state_root, forbidden_outputs=(), *, max_output_bytes=None, max_state_bytes=None):
        self.root = directory_path(state_root)
        fd = directory_fd(self.root, create=True); os.close(fd)
        self.db_path = self.root / 'markdown-batch.sqlite3'
        if self.db_path.is_symlink(): _fail('STATE_INVALID')
        self.forbidden_outputs = [directory_path(p) for p in forbidden_outputs]
        self.max_output_bytes = max_output_bytes
        self.max_state_bytes = max_state_bytes
        if any(v is not None and (isinstance(v, bool) or not isinstance(v, int) or v < 0)
               for v in (max_output_bytes, max_state_bytes)): _fail('DISK_BUDGET_INVALID')
        self.lock = threading.RLock(); self.threads = {}; self.events = {}; self.validators = {}
        self.terminal_overrides = {}
        self.closed = False
        # Set by the served app: a callable saying whether the automatic tidy is switched on.
        self.auto_tidy = None; self.tidy_thread = None; self.tidy_last = None
        with self._db() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS scopes(id TEXT PRIMARY KEY, root TEXT, identity TEXT, recursive INTEGER, default_output TEXT, managed INTEGER DEFAULT 0, asset_hashes TEXT DEFAULT '{}', document_hashes TEXT DEFAULT '{}');
                CREATE TABLE IF NOT EXISTS documents(scope TEXT, id TEXT, name TEXT, bytes INTEGER, ordinal INTEGER, PRIMARY KEY(scope,id));
                CREATE INDEX IF NOT EXISTS documents_order ON documents(scope,ordinal);
                CREATE INDEX IF NOT EXISTS documents_name ON documents(scope,name);
                CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, scope TEXT, rules TEXT, selection TEXT, fingerprint TEXT, state TEXT, error TEXT, output TEXT, export_id TEXT, created REAL);
                CREATE TABLE IF NOT EXISTS job_documents(job TEXT, id TEXT, name TEXT, sha TEXT, bytes INTEGER, state TEXT, error TEXT, PRIMARY KEY(job,id));
                CREATE TABLE IF NOT EXISTS matches(id INTEGER PRIMARY KEY AUTOINCREMENT, job TEXT, document TEXT, start INTEGER, end INTEGER, rule INTEGER, text TEXT, replacement TEXT, before_text TEXT, after_text TEXT, excluded INTEGER, hard INTEGER, warning TEXT, line INTEGER, snippet_match_offset INTEGER, snippet_match_length INTEGER, after_snippet_match_length INTEGER);
                CREATE INDEX IF NOT EXISTS matches_page ON matches(job,id);
                CREATE INDEX IF NOT EXISTS matches_doc ON matches(job,document,start);
                CREATE TABLE IF NOT EXISTS artifacts(export TEXT, name TEXT, sha TEXT, bytes INTEGER, kind TEXT, document TEXT, PRIMARY KEY(export,name));
                CREATE TABLE IF NOT EXISTS rules(id TEXT PRIMARY KEY, name TEXT, rules TEXT, updated REAL);
                CREATE TABLE IF NOT EXISTS views(tab TEXT PRIMARY KEY, value TEXT, updated REAL);
                CREATE TABLE IF NOT EXISTS asset_queue(job TEXT,name TEXT, PRIMARY KEY(job,name));
                CREATE TABLE IF NOT EXISTS downloads(export TEXT PRIMARY KEY, name TEXT, sha TEXT);
                CREATE TABLE IF NOT EXISTS preview_assets(job TEXT,name TEXT,sha TEXT,error TEXT, PRIMARY KEY(job,name));
                CREATE TABLE IF NOT EXISTS secret_rechecks(job TEXT PRIMARY KEY,report TEXT);
                CREATE TABLE IF NOT EXISTS document_downloads(export TEXT,document TEXT,path TEXT,sha TEXT,PRIMARY KEY(export,document));
            ''')
            if 'line' not in {r[1] for r in db.execute('PRAGMA table_info(matches)')}: db.execute('ALTER TABLE matches ADD COLUMN line INTEGER')
            existing_columns={r[1] for r in db.execute('PRAGMA table_info(matches)')}
            for column in ('snippet_match_offset','snippet_match_length','after_snippet_match_length'):
                if column not in existing_columns: db.execute(f'ALTER TABLE matches ADD COLUMN {column} INTEGER')
            if 'snippet_segments' not in existing_columns: db.execute('ALTER TABLE matches ADD COLUMN snippet_segments TEXT')
            # Why the automatic name search took a place: a short code, never text. Empty for older previews.
            if 'reason' not in existing_columns: db.execute("ALTER TABLE matches ADD COLUMN reason TEXT DEFAULT ''")
            # 가명 뒤 조사: the particle a match took in with the name (서연이는 → 학생B는). `text` stays the name alone.
            if 'tail' not in existing_columns: db.execute("ALTER TABLE matches ADD COLUMN tail TEXT DEFAULT ''")
            db.execute('CREATE TABLE IF NOT EXISTS name_skip(text TEXT PRIMARY KEY, added REAL)')
            # 가명 대응표: who is written as whom. On this Mac only; never in a result folder, a receipt or a saved rule set.
            db.execute('CREATE TABLE IF NOT EXISTS name_alias(name TEXT PRIMARY KEY, alias TEXT UNIQUE, added REAL)')
            # The next 학생… label: a forgotten person's label is not handed to someone else. Emptied with the table.
            db.execute('CREATE TABLE IF NOT EXISTS name_alias_next(id INTEGER PRIMARY KEY CHECK(id=1), label INTEGER)')
            columns={r[1] for r in db.execute('PRAGMA table_info(jobs)')}
            # The pseudonyms one preview was made with, so its file names and its save use the same ones.
            if 'aliases' not in columns: db.execute("ALTER TABLE jobs ADD COLUMN aliases TEXT DEFAULT ''")
            for name,decl in (('protect_syntax','INTEGER DEFAULT 1'),('save_mode',"TEXT DEFAULT ''"),('suffix',"TEXT DEFAULT ''"),('resume_phase',"TEXT DEFAULT ''"),('apply_args',"TEXT DEFAULT '{}'"),('cancel_requested','INTEGER DEFAULT 0'),('overlap_selection','INTEGER DEFAULT 0')):
                if name not in columns: db.execute(f'ALTER TABLE jobs ADD COLUMN {name} {decl}')
            # Links a preview could not find: the count is kept as a number, not as one row each.
            if 'asset_warning_legacy' not in columns: db.execute('ALTER TABLE jobs ADD COLUMN asset_warning_legacy INTEGER')
            if 'asset_warnings' not in {r[1] for r in db.execute('PRAGMA table_info(job_documents)')}: db.execute('ALTER TABLE job_documents ADD COLUMN asset_warnings INTEGER')
            # Whether the name model read the note: name_model.USED or the code of why not. NULL: it was not asked.
            if 'name_model' not in {r[1] for r in db.execute('PRAGMA table_info(job_documents)')}: db.execute('ALTER TABLE job_documents ADD COLUMN name_model TEXT')
            db.execute('CREATE INDEX IF NOT EXISTS artifacts_name ON artifacts(name)')
            db.execute('CREATE INDEX IF NOT EXISTS jobs_output ON jobs(output,save_mode)')
            db.execute('CREATE TABLE IF NOT EXISTS replacements(job TEXT,document TEXT,name TEXT,stage TEXT,backup TEXT,original_sha TEXT,new_sha TEXT,phase TEXT, PRIMARY KEY(job,document))')
            db.execute("UPDATE jobs SET resume_phase=CASE WHEN state IN ('queued','reading') THEN 'preview' WHEN state IN ('applying','validating') THEN 'apply' ELSE resume_phase END WHERE resume_phase='' AND state IN ('queued','reading','applying','validating')")
            # Legacy interrupted previews have no apply fingerprint/output/receipt.
            db.execute("UPDATE jobs SET resume_phase='preview' WHERE resume_phase='' AND state IN ('cancelled','interrupted') AND COALESCE(export_id,'')='' AND COALESCE(output,'')='' AND COALESCE(fingerprint,'')='' AND EXISTS (SELECT 1 FROM job_documents d WHERE d.job=jobs.id AND d.state='queued') AND NOT EXISTS (SELECT 1 FROM replacements r WHERE r.job=jobs.id)")
            db.execute("UPDATE jobs SET state='interrupted', error='MD_BATCH_RESTART_INTERRUPTED' WHERE state IN ('queued','reading','applying','validating')")

        with self._db() as db:
            legacy_ready=[row[0] for row in db.execute("SELECT id FROM jobs WHERE overlap_selection=0 AND state IN ('preview_ready','preview_partial')")]
        for key in legacy_ready:self._upgrade_mask_selection(key)

        from .batch_note_reconcile import tables
        with self._db() as db: tables(db)
        self._recover_commits()

    def _db(self, *, terminal=False):
        if not self.db_path.exists(): self._disk_space(self.root, SQL_WRITE_BYTES)
        db = sqlite3.connect(self.db_path, timeout=30, factory=_Connection)
        db.space_guard = lambda required: self._disk_space(self.root, required, terminal=terminal)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA journal_mode=WAL'); db.execute('PRAGMA cache_size=-2048'); db.execute('PRAGMA busy_timeout=30000')
        return db

    def close(self):
        self.closed = True
        for event in self.events.values(): event.set()
        for thread in list(self.threads.values()): thread.join(timeout=10)
        if self.tidy_thread: self.tidy_thread.join(timeout=10)
        with self._db() as db: db.execute('PRAGMA wal_checkpoint(TRUNCATE)')

    # ---- automatic tidy: previews nobody saved -------------------------------------------------

    def _active(self, key):
        return bool(self.threads.get(key) and self.threads[key].is_alive())

    def expire_previews(self, now=None):
        """Retire previews that were never saved and are old, and remove their image records.

        A retired preview becomes 'stale' (the screen asks for a new preview); its job row, its
        documents and what it found stay, so the history reads as before. Nothing of a job that
        saved anything is touched: saved results, receipts and their baselines are kept for good.
        Returns how many previews were retired and how many rows were removed."""
        now = time.time() if now is None else now
        old, superseded = now - PREVIEW_KEEP_SECONDS, now - SUPERSEDED_KEEP_SECONDS
        unsaved = "COALESCE(j.export_id,'')='' AND j.resume_phase!='apply' AND NOT EXISTS(SELECT 1 FROM note_scan_commits c WHERE c.job=j.id)"
        retired = 0
        with self.lock:
            with self._db() as db:
                shown = set()
                for row in db.execute('SELECT value FROM views'):
                    try: shown.add(json.loads(row[0]).get('job_id'))
                    except (ValueError, AttributeError): pass
                newest = dict(db.execute("SELECT s.root,MAX(j.created) FROM jobs j JOIN scopes s ON s.id=j.scope WHERE j.state IN ('preview_ready','preview_partial') GROUP BY s.root").fetchall())
                rows = db.execute("SELECT j.id,j.state,j.created,s.root FROM jobs j LEFT JOIN scopes s ON s.id=j.scope WHERE j.state IN ('preview_ready','preview_partial','cancelled','interrupted') AND j.created<? AND " + unsaved, (superseded,)).fetchall()
                for row in rows:
                    if row['id'] in shown or self._active(row['id']): continue  # on screen or running: left alone
                    replaced = row['state'] in ('preview_ready','preview_partial') and row['root'] is not None and newest.get(row['root'], 0) > row['created']
                    if row['created'] < old or replaced:
                        retired += db.execute("UPDATE jobs SET state='stale',error=? WHERE id=? AND state=?", (EXPIRED, row['id'], row['state'])).rowcount
                        self.terminal_overrides.pop(row['id'], None)
        # Rows go in small committed steps so the screen is never held up and the journal stays small.
        with self._db() as db:
            keys = [row[0] for row in db.execute("SELECT j.id FROM jobs j WHERE j.state IN ('stale','failed') AND (j.error=? OR j.created<?) AND " + unsaved, (EXPIRED, superseded))]
        removed = steps = 0
        for key in keys:
            for table in ('preview_assets', 'asset_queue'):
                while not self.closed:
                    with self.lock:
                        if self._active(key): break
                        with self._db() as db:
                            count = db.execute(f'DELETE FROM {table} WHERE rowid IN (SELECT rowid FROM {table} WHERE job=? LIMIT ?)', (key, EXPIRE_CHUNK)).rowcount
                    removed += count; steps += 1
                    if steps % 10 == 0:
                        with self._db() as db: db.execute('PRAGMA wal_checkpoint(PASSIVE)')
                    if count < EXPIRE_CHUNK: break
        return dict(retired=retired, removed_rows=removed)

    def storage(self):
        """Size of the database file and how much of it is empty pages a compaction would give back."""
        db = self._db()
        try:
            page = db.execute('PRAGMA page_size').fetchone()[0]
            return dict(db_bytes=db.execute('PRAGMA page_count').fetchone()[0] * page, free_bytes=db.execute('PRAGMA freelist_count').fetchone()[0] * page)
        finally: db.close()

    def compact(self):
        """Rewrite the database file without its empty pages when that frees a worthwhile amount.

        Skipped while any job runs or when the disk has no room for the rewritten copy; given up
        after COMPACT_SECONDS (the file is then exactly as it was). Returns whether it was rewritten."""
        with self.lock:
            if self.closed or any(thread.is_alive() for thread in self.threads.values()): return False
            size = self.storage()
            if size['free_bytes'] < COMPACT_FREE_BYTES or size['free_bytes'] < size['db_bytes'] * COMPACT_FREE_SHARE: return False
            try: self._disk_space(self.root, 2 * (size['db_bytes'] - size['free_bytes']) + 1024 ** 3)
            except PrivacyError: return False
            db = self._db()
            timer = threading.Timer(COMPACT_SECONDS, db.interrupt); timer.daemon = True; timer.start()
            try:
                db.execute('VACUUM'); db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
                return True
            except sqlite3.Error: return False
            finally:
                timer.cancel(); db.close()

    def tidy(self):
        """One automatic pass; whatever goes wrong is only recorded, never raised into the caller."""
        try:
            if self.closed or not (self.auto_tidy and self.auto_tidy()): return None
            before = self.storage()['db_bytes']
            value = self.expire_previews()
            value.update(compacted=self.compact(), before_bytes=before, **self.storage())
            previous = self.tidy_last if isinstance(self.tidy_last, dict) and 'retired' in self.tidy_last else {}
            # What this app run tidied so far, so the panel does not read "0" after a quiet second pass.
            value['retired'] += previous.get('retired', 0); value['removed_rows'] += previous.get('removed_rows', 0)
            value['before_bytes'] = previous.get('before_bytes', before)
        except Exception:
            value = dict(error='MD_BATCH_TIDY_FAILED')
        self.tidy_last = value
        return value

    def tidy_later(self):
        """Start tidy() on its own thread unless one is running or the app does not tidy by itself."""
        if self.auto_tidy is None or self.closed: return None
        with self.lock:
            if self.tidy_thread and self.tidy_thread.is_alive(): return self.tidy_thread
            self.tidy_thread = threading.Thread(target=self.tidy, daemon=True, name='markdown-batch-tidy')
            self.tidy_thread.start()
            return self.tidy_thread

    def _scope(self, key):
        with self._db() as db: row = db.execute('SELECT * FROM scopes WHERE id=?', (key,)).fetchone()
        if row is None: _fail('SCOPE_NOT_FOUND')
        if row['managed']:
            validator = self.validators.get(key)
            if validator is None: _fail('MANAGED_SCOPE_REOPEN_REQUIRED')
            validator()
        root = directory_path(row['root']); info = root.stat()
        fd = directory_fd(root); os.close(fd)
        if _json([info.st_dev, info.st_ino]) != row['identity']: _fail('SOURCE_CHANGED')
        return row

    def _scan_names(self, root, recursive):
        with self._db() as db:
            outputs = [Path(row[0]) for row in db.execute("SELECT output FROM jobs WHERE output!='' AND save_mode NOT IN ('copy','original')")]
        for folder,dirs,files in os.walk(root,followlinks=False):
            dirs[:] = sorted(d for d in dirs if recursive and not d.startswith('.') and d != OUTPUT_NAME
                             and not (Path(folder)/d).is_symlink()
                             and not any(Path(folder)/d == out for out in outputs))
            with self._db() as scan_db:
                for name in sorted(files):
                    path=Path(folder)/name
                    if name.startswith('.') or path.suffix.lower()!='.md' or path.is_symlink() or not path.is_file(): continue
                    rel=relative(path.relative_to(root).as_posix())
                    generated=scan_db.execute("SELECT 1 FROM artifacts a JOIN jobs j ON a.export=j.export_id WHERE a.kind='document' AND a.name=? AND j.output=? AND j.save_mode='copy' LIMIT 1",(rel,str(root))).fetchone()
                    if generated: continue
                    yield rel,path.stat().st_size

    def _catalog_check(self, scope):
        if scope['managed']: return # The conversion validator owns its selected catalog.
        count=0
        with self._db() as db:
            expected=db.execute('SELECT COUNT(*) FROM documents WHERE scope=?',(scope['id'],)).fetchone()[0]
            for name,size in self._scan_names(Path(scope['root']),bool(scope['recursive'])):
                if db.execute('SELECT 1 FROM documents WHERE scope=? AND name=?',(scope['id'],name)).fetchone() is None: _fail('SOURCE_CHANGED')
                count+=1
        if count!=expected: _fail('SOURCE_CHANGED')

    def _iter_docs(self, key, changed=False):
        last=''
        while True:
            with self._db() as db:
                condition=' AND EXISTS(SELECT 1 FROM matches m WHERE m.job=d.job AND m.document=d.id AND m.excluded=0)' if changed else ''
                rows=db.execute('SELECT d.* FROM job_documents d WHERE d.job=? AND d.id>?'+condition+' ORDER BY d.id LIMIT 100',(key,last)).fetchall()
            if not rows: return
            for row in rows: yield row
            last=rows[-1]['id']

    def _artifact_exists(self, export, name):
        with self._db() as db: return db.execute('SELECT 1 FROM artifacts WHERE export=? AND name=?',(export,name)).fetchone() is not None

    @staticmethod
    def _disk_space(path, required=0, *, terminal=False):
        path = Path(path)
        while not path.exists() and path != path.parent: path = path.parent
        try:
            space = os.statvfs(path)
            free = space.f_bavail * space.f_frsize
        except OSError:
            _fail('DISK_SPACE_UNAVAILABLE')
        reserve = 0 if terminal else FINISH_RESERVE_BYTES
        if free < required + reserve: _fail('DISK_SPACE_LOW')

    def _output_chunks(self, target, data, written):
        for start in range(0, len(data), WRITE_CHUNK_BYTES):
            raw = data[start:start + WRITE_CHUNK_BYTES]
            if self.max_output_bytes is not None and written + len(raw) > self.max_output_bytes:
                _fail('OUTPUT_DISK_BUDGET')
            self._disk_space(target, len(raw))
            written += len(raw)
            yield raw

    def _state_budget(self, db=None, *, required=0):
        self._disk_space(self.root, required)
        # Explicit test budgets retain cumulative accounting. Normal product
        # operation never repeatedly walks all retained state.
        if self.max_state_bytes is None: return
        total=0
        for folder,dirs,files in os.walk(self.root,followlinks=False):
            dirs[:]=[d for d in dirs if not (Path(folder)/d).is_symlink()]
            for name in files:
                path=Path(folder)/name
                if not path.is_symlink(): total+=path.stat().st_size
        if db is not None:
            estimate=db.execute('PRAGMA page_count').fetchone()[0]*db.execute('PRAGMA page_size').fetchone()[0]
            total=max(total,estimate)
        if total + required >= self.max_state_bytes: _fail('STATE_DISK_BUDGET')

    @staticmethod
    def _refs(text):
        if '[' not in text and '<' not in text: return []
        return list(_REFS.get(text,BatchWorkspace._refs_uncached))

    @staticmethod
    def _refs_uncached(text):
        values=references(text)+re.findall(r'^\s*\[[^\]\n]+\]:\s*<?([^\s>]+)>?',text,re.M)
        class Images(HTMLParser):
            def handle_starttag(self,tag,attrs):
                for name,value in attrs:
                    if (tag=='img' and name=='src') or (tag=='a' and name=='href'):
                        if value: values.append(value)
        if '<' in text:
            parser=Images();parser.feed(text);parser.close()
        return sorted(set(values))

    def open(self, input_root, recursive=False, *, names=None, default_output=None,
             validator=None, asset_hashes=None, document_hashes=None):
        if not isinstance(recursive, bool): _fail('OPTIONS_INVALID')
        root = directory_path(input_root)
        fd = directory_fd(root); os.close(fd)
        info = root.stat(); key = uuid.uuid4().hex
        selected_names = set(names) if names is not None else None
        if validator: validator()
        count = 0
        with self._db() as db:
            db.execute('INSERT INTO scopes VALUES(?,?,?,?,?,?,?,?)',
                       (key, str(root), _json([info.st_dev, info.st_ino]), recursive,
                        str(default_output or root / OUTPUT_NAME), bool(validator),
                        _json(asset_hashes or {}), _json(document_hashes or {})))
            for rel,size in self._scan_names(root,recursive):
                if selected_names is not None and rel not in selected_names: continue
                doc_id = _sha(rel.encode())[:32]
                db.execute('INSERT INTO documents VALUES(?,?,?,?,?)', (key, doc_id, rel, size, count)); count += 1
            if selected_names is not None and count != len(selected_names): _fail('DOCUMENT_SELECTION_INVALID')
        if validator: self.validators[key] = validator
        return dict(id=key, scope_id=key, input_root=str(root), default_output=str(default_output or root / OUTPUT_NAME),
                    document_count=count, total=count, recursive=recursive, managed_result=bool(validator),
                    documents=self.documents(key)['items'])

    def import_scope(self, scope):
        names = [d['name'] for d in scope['documents']]
        return self.open(str(scope['root']), True, names=names,
                         default_output=scope.get('default_output'), validator=scope.get('validator'),
                         asset_hashes=scope.get('asset_hashes'), document_hashes=scope.get('document_hashes'))

    def documents(self, scope_id, offset=0, limit=PAGE_SIZE, query=''):
        """One page of a scope's notes. `query` keeps the notes whose path contains it (case ignored);
        `total` counts those, `scope_total` every note of the scope."""
        self._scope(scope_id)
        offset, limit = self._page(offset, limit)
        if not isinstance(query, str) or len(query) > 200 or '\0' in query: _fail('PAGE_INVALID')
        # Compared in Python, composed and case-folded: macOS keeps Korean file names decomposed (NFD)
        # while a typed query is composed, and SQL cannot fold either. % and _ are plain characters.
        fold = lambda text: unicodedata.normalize('NFC', text).casefold()
        query = fold(query.strip())
        with self._db() as db:
            scope_total = db.execute('SELECT COUNT(*) FROM documents WHERE scope=?', (scope_id,)).fetchone()[0]
            if query:
                hits = [r for r in db.execute('SELECT id,name,bytes FROM documents WHERE scope=? ORDER BY ordinal', (scope_id,)) if query in fold(r['name'])]
                total = len(hits); rows = hits[offset:offset+limit]
            else:
                total = scope_total
                rows = db.execute('SELECT id,name,bytes FROM documents WHERE scope=? ORDER BY ordinal LIMIT ? OFFSET ?', (scope_id, limit, offset)).fetchall()
        return dict(items=[dict(r) for r in rows], total=total, scope_total=scope_total, offset=offset, limit=limit, has_more=offset+len(rows)<total)

    def discard(self, scope_id):
        """Forget a scope that was only opened to list a folder's notes. A scope a job was made from, or a
        managed one, is kept: only the rows nothing else points at go."""
        if not isinstance(scope_id, str): _fail('REQUEST_INVALID')
        with self.lock, self._db() as db:
            row = db.execute('SELECT managed FROM scopes WHERE id=?', (scope_id,)).fetchone()
            if row is None or row['managed'] or scope_id in self.validators: return {'discarded': False}
            if db.execute('SELECT 1 FROM jobs WHERE scope=? LIMIT 1', (scope_id,)).fetchone(): return {'discarded': False}
            db.execute('DELETE FROM documents WHERE scope=?', (scope_id,))
            db.execute('DELETE FROM scopes WHERE id=?', (scope_id,))
        return {'discarded': True}

    @staticmethod
    def _page(offset, limit):
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0: _fail('PAGE_INVALID')
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= PAGE_SIZE: _fail('PAGE_INVALID')
        return offset, limit

    def _start(self, key, target, *args):
        with self.lock:
            if self.closed: _fail('WORKSPACE_CLOSED')
            if self.threads.get(key) and self.threads[key].is_alive(): _fail('WORKER_ACTIVE')
            event = threading.Event(); self.events[key] = event
            thread = threading.Thread(target=target, args=(key, event, *args), daemon=True, name='markdown-batch-' + key[:8])
            self.threads[key] = thread; thread.start()

    def preview(self, scope_id, selection, rules, protect_syntax=True):
        if not isinstance(protect_syntax,bool): _fail('OPTIONS_INVALID')
        self._scope(scope_id); self._state_budget(); rules = _rules(rules)
        if not isinstance(selection, dict): _fail('SELECTION_INVALID')
        all_docs = selection.get('all', False)
        ids, excluded = selection.get('ids', []), selection.get('excluded_ids', [])
        if (not isinstance(all_docs, bool) or not isinstance(ids, list) or not isinstance(excluded, list)
                or any(not isinstance(x, str) for x in ids + excluded) or len(ids)+len(excluded)>10000
                or len(set(ids))!=len(ids) or len(set(excluded))!=len(excluded)
                or (not all_docs and not ids)
                # `all` with `ids` used to drop the ids without a word; an id both picked and left out is no choice either.
                or (all_docs and ids) or set(ids)&set(excluded)):
            _fail('SELECTION_INVALID')
        key = uuid.uuid4().hex
        with self.lock,self._db() as db:
            for doc_id in ids+excluded:
                if db.execute('SELECT 1 FROM documents WHERE scope=? AND id=?', (scope_id, doc_id)).fetchone() is None: _fail('SELECTION_INVALID')
            # Leaving every note out is not a preview of nothing: it is refused before a job exists.
            # (An empty folder with `all` stays allowed, as before.)
            if excluded and db.execute('SELECT COUNT(*) FROM documents WHERE scope=?', (scope_id,)).fetchone()[0] <= len(excluded): _fail('SELECTION_INVALID')
            db.execute('INSERT INTO jobs(id,scope,rules,selection,fingerprint,state,error,output,export_id,created) VALUES(?,?,?,?,?,?,?,?,?,?)', (key, scope_id, _json(rules), _json(selection), '', 'queued', '', '', '', time.time()))
            db.execute("UPDATE jobs SET protect_syntax=?,resume_phase='preview',overlap_selection=? WHERE id=?",(protect_syntax,all(r['operation']=='mask' for r in rules),key))
            wanted=_alias_names(rules)
            if wanted: db.execute('UPDATE jobs SET aliases=? WHERE id=?',(_json(self._aliases_for(db,wanted)),key))
            # Selection stays in SQL; all-document requests never materialize
            # every document or match in Python or browser memory.
            if all_docs:
                db.execute("INSERT INTO job_documents(job,id,name,sha,bytes,state,error) SELECT ?,id,name,'',bytes,'queued','' FROM documents WHERE scope=?", (key, scope_id))
            else:
                db.executemany("INSERT INTO job_documents(job,id,name,sha,bytes,state,error) SELECT ?,id,name,'',bytes,'queued','' FROM documents WHERE scope=? AND id=?", ((key,scope_id,d) for d in ids))
            db.executemany('DELETE FROM job_documents WHERE job=? AND id=?', ((key,d) for d in excluded))
        self._start(key, self._preview)
        return self.status(key)

    def _set(self, key, state, error=''):
        with self.lock:
            terminal = state not in BUSY_STATES
            try:
                with self._db(terminal=terminal) as db:
                    if state in ('completed','partial_completed','preview_ready','preview_partial'):
                        db.execute("UPDATE jobs SET state=CASE WHEN cancel_requested=1 THEN 'cancelled' ELSE ? END,error=CASE WHEN cancel_requested=1 THEN 'MD_BATCH_CANCELLED' ELSE ? END WHERE id=?",(state,error,key))
                    else:
                        db.execute('UPDATE jobs SET state=?,error=? WHERE id=?', (state,error,key))
                self.terminal_overrides.pop(key, None)
                # A finished preview makes the older previews of its folder candidates for the tidy.
                if state in ('preview_ready','preview_partial'): self.tidy_later()
            except (OSError, sqlite3.Error, PrivacyError):
                if not terminal or state in ('completed','partial_completed'): raise
                # If another process consumes the reserve, live status stays
                # incomplete; startup marks the persisted busy row interrupted.
                self.terminal_overrides[key] = (state, error)

    def _job(self, key):
        with self._db() as db: row = db.execute('SELECT * FROM jobs WHERE id=?', (key,)).fetchone()
        if row is None: _fail('JOB_NOT_FOUND')
        return row

    def _fingerprint(self, key, db=None):
        if db is None:
            with self._db() as connection:return self._fingerprint(key,connection)
        job=db.execute('SELECT * FROM jobs WHERE id=?',(key,)).fetchone()
        if job is None:_fail('JOB_NOT_FOUND')
        h=hashlib.sha256()
        h.update(job['rules'].encode());h.update(job['selection'].encode());h.update(str(job['protect_syntax']).encode())
        if job['overlap_selection']:h.update(b'mask-union-v1')
        for row in db.execute('SELECT id,sha,state FROM job_documents WHERE job=? ORDER BY id',(key,)):
            h.update(_json(tuple(row)).encode())
        for row in db.execute('SELECT id,excluded FROM matches WHERE job=? ORDER BY id',(key,)):
            h.update(_json(tuple(row)).encode())
        return h.hexdigest()

    def _upgrade_mask_selection(self,key):
        """Unlock legacy overlap choices without changing prior check selections.

        Apply checkpoints and completed receipts retain their original semantics.
        Upgrade version, editability, and fingerprint commit in one transaction.
        """
        with self.lock,self._db() as db:
            job=db.execute('SELECT * FROM jobs WHERE id=?',(key,)).fetchone()
            if job is None:_fail('JOB_NOT_FOUND')
            eligible=job['state'] in ('preview_ready','preview_partial') or job['state'] in ('cancelled','interrupted') and job['resume_phase']=='preview'
            rules=json.loads(job['rules'])
            if job['overlap_selection'] or not eligible or not rules or not all(r['operation']=='mask' for r in rules):return False
            db.execute("UPDATE matches SET hard=0,warning='overlap_mask_union' WHERE job=? AND hard=1 AND warning LIKE 'overlap_%'",(key,))
            db.execute('UPDATE jobs SET overlap_selection=1 WHERE id=?',(key,))
            db.execute('UPDATE jobs SET fingerprint=? WHERE id=?',(self._fingerprint(key,db),key))
        return True

    def _preview(self, key, event):
        with name_model.Session(event.is_set) as model: self._scan(key, event, model)

    @staticmethod
    def _model_places(model, scope, doc):
        """(places, the sha they are for, name_model.USED or why the model did not read the note)."""
        try:
            # A long note takes minutes: one saved meanwhile is read again, so the scan sees the text the model saw.
            for _ in range(3):
                with _open(scope['root'], doc['name']) as src: data=src.read(name_model.MAX_NOTE_BYTES+1)
                sha=hashlib.sha256(data).hexdigest();places=model.spans(sha,data)
                if _hash_file(scope['root'],doc['name'])[0]==sha: break
            return places,sha,name_model.USED
        except name_model.Unavailable as exc: return (),'',str(exc)
        except name_model.Stopped: _fail('CANCELLED')

    def _scan(self, key, event, model):
        try:
            self._set(key, 'reading')
            job = self._job(key); scope = self._scope(job['scope']); rules = _alias_rules(json.loads(job['rules']),json.loads(job['aliases'] or '{}'))
            needs_context=any(r.get('mode')=='mask' and r['pattern_kind'] not in ('literal','phrase') for r in rules)
            name_context=any(r.get('mode')=='mask' and r['pattern_kind'] in ('name','name_list') for r in rules)
            birth_context=any(r.get('pattern_kind') in CONTEXT_KINDS for r in rules)
            secret_enabled=any(r.get('pattern_kind')=='secret' for r in rules)
            ordered_rules=sorted(enumerate(rules),key=lambda pair:_rule_priority(pair[1],pair[0]))
            def context_for(rule,prefix,head):
                # A table row reads its birth-date or account column from the table header.
                return head if head and rule.get('pattern_kind') in CONTEXT_KINDS else prefix
            def priority(index):return _rule_priority(rules[index],index)
            expected = json.loads(scope['document_hashes'])
            self._catalog_check(scope)
            inserted=0
            def kept_warnings():
                with self._db() as db:
                    return db.execute("SELECT COUNT(*) FROM preview_assets WHERE job=? AND error!='' AND error!=?",(key,OUTSIDE_ROOT)).fetchone()[0]
            with self._db() as db:
                # A preview begun before warnings were counted keeps the rows it already has as its count.
                db.execute("UPDATE jobs SET asset_warning_legacy=CASE WHEN EXISTS(SELECT 1 FROM job_documents d WHERE d.job=jobs.id AND d.state='checked' AND d.asset_warnings IS NULL) THEN (SELECT COUNT(*) FROM preview_assets a WHERE a.job=jobs.id AND a.error!='') ELSE 0 END WHERE id=? AND asset_warning_legacy IS NULL",(key,))
            kept=kept_warnings()
            name_rules=[i for i,r in enumerate(rules) if r.get('mode')=='mask' and r.get('pattern_kind')=='name']
            ruled=set()  # names the rules found: the model's places of those are ticked like the rules' own
            if name_rules:
                with self._db() as db:
                    ruled={r[0] for r in db.execute(f"SELECT DISTINCT text FROM matches WHERE job=? AND rule IN ({','.join('?' for _ in name_rules)}) AND COALESCE(reason,'')!='model'",(key,*name_rules))}
            for doc in self._iter_docs(key):
                    if event.is_set(): _fail('CANCELLED')
                    if doc['state']=='checked':
                        if _hash_file(scope['root'],doc['name'])[0]!=doc['sha']: _fail('SOURCE_CHANGED')
                        continue
                    if doc['state']=='failed': continue
                    try:
                        missing=set();fresh=set()
                        places,places_sha,model_state=self._model_places(model,scope,doc) if name_rules else ((),'',None)
                        with self._db() as db:
                            with _open(scope['root'], doc['name']) as src:
                                before = os.fstat(src.fileno()); scan_digest=hashlib.sha256()
                                table_head=previous_block=html_head=html_context=''
                                for text, base, emit, protected, line_base in _blocks(src, event.is_set, scan_digest,minimum_overlap=secret_patterns.CONTEXT_BYTES if secret_enabled else 0):
                                    if birth_context:
                                        table_head=personal_patterns.table_head('' if protected else table_head,previous_block,'' if protected else text);previous_block=text
                                        # An HTML table cut between blocks carries its header row forward.
                                        html_context=html_head;html_head=personal_patterns.html_table_head('' if protected else html_head,'' if protected else text,emit)
                                    prefix=''
                                    if needs_context and base:
                                        position=src.tell();context_bytes=max(NAME_CONTEXT_BYTES if name_context else 4,secret_patterns.CONTEXT_BYTES if secret_enabled else 4,personal_patterns.CONTEXT_BYTES if birth_context else 4)
                                        src.seek(max(0,base-context_bytes))
                                        prefix=src.read(min(context_bytes,base)).decode('utf-8',errors='ignore')
                                        # Two characters: a resident number glued to 'id-' is a file identifier.
                                        if not name_context and not secret_enabled and not birth_context: prefix=prefix[-2:]
                                        src.seek(position)
                                    secret_hits=list(secret_patterns.finditer(prefix+text)) if secret_enabled else []
                                    if not protected:
                                        for ref in self._refs(text):
                                            try:
                                                name=self._asset_name(doc['name'],ref)
                                                if name is None or db.execute('SELECT 1 FROM preview_assets WHERE job=? AND name=?',(key,name)).fetchone(): continue
                                                asset_sha,_=_hash_file(scope['root'],name)
                                                db.execute('INSERT INTO preview_assets VALUES(?,?,?,?)',(key,name,asset_sha,''))
                                            except (OSError,ValueError) as exc:
                                                warning_name=secret_patterns.redact('invalid:'+doc['name']+':'+ref) if secret_enabled else 'invalid:'+doc['name']+':'+ref
                                                warning_error=secret_patterns.redact(str(exc)) if secret_enabled else str(exc)
                                                if warning_name in missing: continue
                                                missing.add(warning_name)
                                                # A link leaving the folder is read back one by one when saving beside the
                                                # originals (_same_folder_asset), so each keeps its row. Of the others the
                                                # screen shows the first hundred and a count.
                                                if warning_error==OUTSIDE_ROOT: db.execute('INSERT OR IGNORE INTO preview_assets VALUES(?,?,?,?)',(key,warning_name,'',warning_error))
                                                elif kept<WARNING_ROWS: kept+=db.execute('INSERT OR IGNORE INTO preview_assets VALUES(?,?,?,?)',(key,warning_name,'',warning_error)).rowcount
                                    offsets = array('Q', [0]); byte = 0
                                    for char in text: byte += len(char.encode()); offsets.append(byte)
                                    protections = _protected(text, protected) if job['protect_syntax'] else [(a,b,w) for a,b,w in _protected(text,False) if w=='table_boundary']
                                    # Unprotected link targets are masked too. They name the
                                    # renamed file or folder, so they take its path form.
                                    targets = [] if job['protect_syntax'] else [m.span('ref') if m['ref'] else m.span() for m in LINK_TARGET.finditer(text)]
                                    for ri, rule in ordered_rules:
                                        found=_occurrences_why(text, rule, context_for(rule,prefix,html_context or table_head))
                                        if places and ri in name_rules: found=name_model.merge(text,base,offsets,found,places)
                                        for a,b,reason in found:
                                            start,end = base+offsets[a],base+offsets[b]
                                            if offsets[a] >= emit: continue
                                            warning = '' if rule.get('pattern_kind')=='secret' else next((why for p,q,why in protections if a<q and p<b), '')
                                            # Search windows overlap; each start belongs
                                            # to exactly one window. No duplicate rows.
                                            # An unticked candidate of the model never takes a place from a rule the user typed.
                                            open_guess=reason=='model' and re.sub('[ \t]','',text[a:b]) not in ruled|fresh
                                            if name_rules and not job['overlap_selection'] and not warning:
                                                meets="job=? AND document=? AND hard=0 AND start<? AND end>?";at=(key,doc['id'],end,start)
                                                if open_guess:
                                                    if any(not _is_mask_rule(rules[r[0]]) for r in db.execute('SELECT rule FROM matches WHERE '+meets,at)): warning='overlap_first_rule_wins'
                                                elif rule['operation']!='find' and not _is_mask_rule(rule):
                                                    db.execute("UPDATE matches SET hard=1,warning='overlap_first_rule_wins' WHERE "+meets+" AND reason='model' AND excluded=1",at)
                                            if job['overlap_selection'] and not warning:
                                                overlaps=db.execute('SELECT id FROM matches WHERE job=? AND document=? AND hard=0 AND start<? AND end>?',(key,doc['id'],end,start)).fetchall()
                                                if overlaps:
                                                    warning='overlap_mask_union'
                                                    db.execute("UPDATE matches SET warning='overlap_mask_union' WHERE job=? AND document=? AND hard=0 AND start<? AND end>?",(key,doc['id'],end,start))
                                            elif rule['operation'] != 'find' and not warning:
                                                overlap = db.execute("SELECT id,end,rule FROM matches WHERE job=? AND document=? AND hard=0 AND start<? ORDER BY start DESC LIMIT 1", (key,doc['id'],end)).fetchone()
                                                peers=db.execute('SELECT id,rule FROM matches WHERE job=? AND document=? AND hard=0 AND start<? AND end>?',(key,doc['id'],end,start)).fetchall() if overlap and overlap['end']>start and _is_mask_rule(rule) else []
                                                if peers and all(_is_mask_rule(rules[p['rule']]) for p in peers):
                                                    # A mixed set (typed rules beside mask rules): mask matches that meet each
                                                    # other keep the union rule of the mask-only screen, so a partly covered
                                                    # name or number never leaves its tail readable (mask_edit_groups).
                                                    warning='overlap_mask_union'
                                                    db.executemany("UPDATE matches SET warning='overlap_mask_union' WHERE id=?",[(p['id'],) for p in peers])
                                                elif overlap and overlap['end']>start:
                                                    if priority(overlap['rule'])<=priority(ri): warning='overlap_secret_full_value_wins' if rules[overlap['rule']].get('pattern_kind')=='secret' else 'overlap_first_rule_wins'
                                                    else:
                                                        if rule.get('pattern_kind')=='secret':
                                                            # A lower-index ordinary edit may have begun in
                                                            # the previous rolling window. Complete secret
                                                            # ownership still wins, regardless of its index.
                                                            for prior in db.execute('SELECT id,rule FROM matches WHERE job=? AND document=? AND hard=0 AND start<? AND end>?',(key,doc['id'],end,start)).fetchall():
                                                                if priority(prior['rule'])>priority(ri):
                                                                    db.execute("UPDATE matches SET excluded=1,hard=1,warning='overlap_secret_full_value_wins' WHERE id=?",(prior['id'],))
                                                        else:
                                                            # Priority, not list index: a typed rule listed first still loses to a mask.
                                                            for prior in db.execute('SELECT id,rule FROM matches WHERE job=? AND document=? AND hard=0 AND start<? AND end>?',(key,doc['id'],end,start)).fetchall():
                                                                if priority(prior['rule'])>priority(ri):
                                                                    db.execute("UPDATE matches SET excluded=1,hard=1,warning='overlap_first_rule_wins' WHERE id=?",(prior['id'],))
                                            match_text = text[a:b]
                                            replacement = _replacement(match_text,rule)
                                            if rule['operation']=='mask' and any(a<q and p<b for p,q in targets): replacement = path_form(replacement)
                                            name_end=b;tail=''
                                            if rule.get('mask_style')=='alias' and rule['operation']=='mask' and warning in ('','overlap_mask_union') and replacement==_alias(match_text,rule):
                                                # 서연이는 → 학생B는: the place takes in the particle, so unticking it puts back name and particle together.
                                                fitted=_josa(text,b,match_text,replacement,reason)
                                                if fitted and (fitted[0]<len(text) or offsets[-1]<=emit) and not any(b<q and p<fitted[0] for p,q,_ in protections) and not any(b<q and p<fitted[0] for p,q in targets):
                                                    wide=base+offsets[fitted[0]]
                                                    # A place already on the particle keeps it as written; the same place found by a second rule goes along. One found later, or one
                                                # that began more than 4096 bytes before, is settled when the places are merged (mask_edit_groups).
                                                    if not db.execute('SELECT 1 FROM matches WHERE job=? AND document=? AND start<? AND start>=? AND end>? AND NOT(start=? AND end=?)',(key,doc['id'],wide,start-4096,end,start,wide)).fetchone():
                                                        tail=text[b:fitted[0]];replacement+=fitted[1];b=fitted[0];end=wide
                                            snippet_offset=min(a,60)
                                            snippet_match_length=min(b-a,1200-snippet_offset)
                                            after_match_length=min(len(replacement),1200-snippet_offset)
                                            before_text=text[max(0,a-60):min(len(text),b+60)][:1200]
                                            after_text=(text[max(0,a-60):a]+replacement+text[b:min(len(text),b+60)])[:1200]
                                            stored_text=match_text[:1024]
                                            if secret_enabled:
                                                combined=prefix+text;shift=len(prefix);left=max(0,a-60)+shift;right=min(len(text),b+60)+shift
                                                safe_prefix=secret_patterns.redact_slice(combined,left,a+shift,secret_hits)
                                                safe_match=secret_patterns.redact_slice(combined,a+shift,b+shift,secret_hits)
                                                safe_suffix=secret_patterns.redact_slice(combined,b+shift,right,secret_hits)
                                                before_text=(safe_prefix+safe_match+safe_suffix)[:1200]
                                                after_text=(safe_prefix+replacement+safe_suffix)[:1200]
                                                stored_text=(secret_patterns.redact_slice(combined,a+shift,name_end+shift,secret_hits) if tail else safe_match)[:1024]
                                                snippet_offset=len(safe_prefix)
                                                snippet_match_length=min(len(safe_match),1200-snippet_offset)
                                                after_match_length=min(len(replacement),1200-snippet_offset)
                                            snippet_left=max(0,a-60);snippet_right=min(len(text),b+60)
                                            snippet_secrets=[(max(0,h.a-len(prefix)-snippet_left),min(snippet_right-snippet_left,h.b-len(prefix)-snippet_left)) for h in secret_hits if h.a<len(prefix)+snippet_right and h.b>len(prefix)+snippet_left]
                                            segments=_context_segments(text[snippet_left:snippet_right],base+offsets[snippet_left],snippet_secrets,(a-snippet_left,b-snippet_left))
                                            # A variant that is probably an everyday word starts unticked, here and not at the end of
                                            # the scan: a preview that is stopped or runs out of room can still be saved.
                                            doubtful=reason in name_variants.REASONS and bool(name_variants.doubt(reason,name_variants.key(match_text)))
                                            # So does a name only the model found.
                                            if reason=='model': doubtful=open_guess
                                            elif ri in name_rules and match_text not in ruled: fresh.add(match_text)
                                            db.execute('INSERT INTO matches(job,document,start,end,rule,text,replacement,before_text,after_text,excluded,hard,warning,line,snippet_match_offset,snippet_match_length,after_snippet_match_length,snippet_segments,reason,tail) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                                                       (key,doc['id'],start,end,ri,stored_text,replacement,before_text,after_text,
                                                        doubtful or bool(warning and warning!='overlap_mask_union') or rule['operation']=='find',bool(warning and warning!='overlap_mask_union') or rule['operation']=='find',warning,line_base+text.count('\n',0,a),snippet_offset,snippet_match_length,after_match_length,json.dumps(segments,ensure_ascii=False),reason,tail))
                                            inserted+=1
                                            if inserted%1000==0: self._state_budget(db)
                                after = os.fstat(src.fileno())
                                if (before.st_size,before.st_mtime_ns,before.st_ino)!=(after.st_size,after.st_mtime_ns,after.st_ino): _fail('SOURCE_CHANGED')
                            sha,size = _hash_file(scope['root'],doc['name'])
                            if sha!=scan_digest.hexdigest(): _fail('SOURCE_CHANGED')
                            if expected and expected.get(doc['name']) != sha: _fail('SOURCE_CHANGED')
                            if model_state==name_model.USED and places_sha!=sha: _fail('SOURCE_CHANGED')
                            self._tick_ruled(db,key,name_rules,fresh,[i for i,r in enumerate(rules) if not _is_mask_rule(r) and r['operation']!='find'])
                            self._untick_variants_apart(db,key,doc['id'],rules)
                            db.execute("UPDATE job_documents SET sha=?,bytes=?,state='checked',asset_warnings=?,name_model=? WHERE job=? AND id=?", (sha,size,len(missing),model_state,key,doc['id']))
                        ruled|=fresh  # only now: a note that fails takes its rows back and names nobody
                        self._state_budget()
                    except (OSError, UnicodeError, PrivacyError, secret_patterns.SecretLimitError) as exc:
                        if event.is_set() or any(c in str(exc) for c in ('STATE_DISK_BUDGET','DISK_SPACE_LOW','DISK_SPACE_UNAVAILABLE')): raise
                        kept=kept_warnings()  # this document's rows may have been taken back
                        with self._db() as db:
                            db.execute('DELETE FROM matches WHERE job=? AND document=?', (key,doc['id']))
                            db.execute("UPDATE job_documents SET state='failed',error=? WHERE job=? AND id=?", (str(exc),key,doc['id']))
            fingerprint = self._fingerprint(key)
            with self.lock, self._db() as db:
                failures = db.execute("SELECT COUNT(*) FROM job_documents WHERE job=? AND state='failed'", (key,)).fetchone()[0]
                if event.is_set(): db.execute('UPDATE jobs SET cancel_requested=1 WHERE id=?',(key,))
                db.execute("UPDATE jobs SET fingerprint=?,state=CASE WHEN cancel_requested=1 THEN 'cancelled' ELSE ? END,error=CASE WHEN cancel_requested=1 THEN 'MD_BATCH_CANCELLED' ELSE ? END WHERE id=?", (fingerprint,'preview_partial' if failures else 'preview_ready','MD_BATCH_DOCUMENT_FAILURES' if failures else '',key))
            self.tidy_later()  # older previews of this folder are now candidates for the tidy
        except Exception as exc:
            if any(c in str(exc) for c in ('STATE_DISK_BUDGET','DISK_SPACE_LOW','DISK_SPACE_UNAVAILABLE')):
                try:
                    with self._db(terminal=True) as db:
                        db.execute('UPDATE jobs SET fingerprint=? WHERE id=?',(self._fingerprint(key),key))
                    self._set(key,'preview_partial',str(exc))
                except (OSError, sqlite3.Error, PrivacyError):
                    self._set(key,'failed',str(exc))
            else: self._set(key, 'cancelled' if event.is_set() else 'stale' if 'SOURCE_CHANGED' in str(exc) else 'failed', str(exc))

    @staticmethod
    def _tick_ruled(db, key, name_rules, names, typed):
        """The model's places, in the notes read so far, of names the rules have only now found.

        typed: the rules the user typed. A place that had given way to one (overlap_first_rule_wins) is taken back,
        as it would have been had the rules found the name first: the order of the notes decides nothing."""
        names=sorted(names)
        for i in range(0,len(names),500):
            part=names[i:i+500];marks=lambda values:','.join('?' for _ in values)
            of=f"job=? AND rule IN ({marks(name_rules)}) AND reason='model' AND REPLACE(REPLACE(text,' ',''),char(9),'') IN ({marks(part)})";values=(key,*name_rules,*part)
            if typed:
                for row in db.execute(f"SELECT id,document,start,end FROM matches WHERE {of} AND hard=1 AND warning='overlap_first_rule_wins'",values).fetchall():
                    db.execute(f"UPDATE matches SET excluded=1,hard=1,warning='overlap_first_rule_wins' WHERE job=? AND document=? AND start<? AND end>? AND hard=0 AND rule IN ({marks(typed)})",(key,row['document'],row['end'],row['start'],*typed))
                    db.execute("UPDATE matches SET excluded=0,hard=0,warning='' WHERE id=?",(row['id'],))
            db.execute(f"UPDATE matches SET excluded=0 WHERE {of} AND hard=0",values)

    def _paused_mask_preview(self, job, owner=None):
        """Only fully stopped scans can review their committed documents.

        An apply interruption must retain its own receipt/resume protocol. The
        persisted cancel request remains set after a normal preview stop.
        """
        if job['state'] not in ('cancelled', 'interrupted') or job['resume_phase'] != 'preview': return False
        if self.threads.get(job['id']) and self.threads[job['id']].is_alive(): return False
        from .batch_note_reconcile import pending
        if pending(self, job['id'], owner): return False
        rules = json.loads(job['rules'])
        if not rules or not any(rule.get('operation') != 'find' for rule in rules): return False
        with self._db() as db:
            return db.execute("SELECT 1 FROM job_documents WHERE job=? AND state='checked' LIMIT 1", (job['id'],)).fetchone() is not None

    def status(self, job_id):
        job = dict(self._job(job_id))
        if job_id in self.terminal_overrides:
            job['state'], job['error'] = self.terminal_overrides[job_id]
        with self._db() as db:
            # History remains readable after an input folder is moved or absent.
            scope = db.execute('SELECT root,recursive FROM scopes WHERE id=?', (job['scope'],)).fetchone()
            scope_total = db.execute('SELECT COUNT(*) FROM documents WHERE scope=?', (job['scope'],)).fetchone()[0]
            docs = db.execute("SELECT COUNT(*),SUM(state='checked'),SUM(state='failed'),SUM(CASE WHEN state='checked' THEN bytes ELSE 0 END),SUM(bytes) FROM job_documents WHERE job=?", (job_id,)).fetchone()
            hits = db.execute("SELECT COUNT(*),SUM(excluded=0),SUM(hard=1),COUNT(DISTINCT CASE WHEN excluded=0 THEN document END),SUM(warning!=''),COUNT(DISTINCT document) FROM matches WHERE job=?", (job_id,)).fetchone()
            done = db.execute("SELECT COUNT(*),COALESCE(SUM(bytes),0) FROM artifacts WHERE export=? AND kind='document'", (job['export_id'],)).fetchone()
            failure_rows = db.execute("SELECT id,name,error FROM job_documents WHERE job=? AND state='failed' ORDER BY name LIMIT 100", (job_id,)).fetchall()
            artifacts=db.execute("SELECT document AS id,name,sha,bytes FROM artifacts WHERE export=? AND kind='document' ORDER BY name LIMIT 100",(job['export_id'],)).fetchall()
            asset_warnings=db.execute("SELECT name,error FROM preview_assets WHERE job=? AND error!='' LIMIT 100",(job_id,)).fetchall()
            if job.get('asset_warning_legacy') is None: asset_warning_count=db.execute("SELECT COUNT(*) FROM preview_assets WHERE job=? AND error!=''",(job_id,)).fetchone()[0]
            else: asset_warning_count=job['asset_warning_legacy']+db.execute('SELECT COALESCE(SUM(asset_warnings),0) FROM job_documents WHERE job=?',(job_id,)).fetchone()[0]
            secret_report=db.execute('SELECT report FROM secret_rechecks WHERE job=?',(job_id,)).fetchone()
            assets_copied=db.execute("SELECT COUNT(*) FROM artifacts WHERE export=? AND kind='asset'",(job['export_id'],)).fetchone()[0]
            model_states=dict(db.execute("SELECT name_model,COUNT(*) FROM job_documents WHERE job=? AND name_model IS NOT NULL AND state='checked' GROUP BY name_model",(job_id,)).fetchall())
        partial_preview = self._paused_mask_preview(job)
        return dict(id=job_id, job_id=job_id, state=job['state'], fingerprint=self._fingerprint(job_id) if partial_preview else job['fingerprint'],
                    partial_preview_available=partial_preview, preview_editable=partial_preview or job['state'] in ('preview_ready','preview_partial'),
                    worker_active=bool(self.threads.get(job_id) and self.threads[job_id].is_alive()),cancel_pending=bool(job['cancel_requested'] and self.threads.get(job_id) and self.threads[job_id].is_alive()),**self._resume_info(job),
                    scope_id=job['scope'], input_root=scope['root'] if scope else '',
                    recursive=bool(scope['recursive']) if scope else False,
                    rules=json.loads(job['rules']),secret_recheck=json.loads(secret_report[0]) if secret_report else None, error=job['error'],protect_syntax=bool(job['protect_syntax']),save_mode=job['save_mode'] or 'legacy',suffix=job['suffix'],
                    documents=docs[0], selected_documents=docs[0], checked_documents=docs[1] or 0,
                    # Which notes the preview was asked for, and out of how many: the page redraws its ticks from these.
                    selection=json.loads(job['selection'] or '{}') if (job['selection'] or '').startswith('{') else {}, scope_total=max(scope_total, docs[0]),
                    failed_documents=docs[2] or 0, not_scanned_documents=docs[0]-(docs[1] or 0)-(docs[2] or 0),scanned_bytes=docs[3] or 0,input_bytes=docs[4] or 0,
                    matches=hits[0], total_matches=hits[0], included_matches=hits[1] or 0,
                    excluded_matches=hits[0]-(hits[1] or 0), protected_matches=hits[2] or 0,
                    warning_count=hits[4] or 0,assets_copied=assets_copied,
                    changed_documents=hits[3], matched_documents=hits[5], saved_documents=done[0], output_bytes=done[1],
                    failures=[dict(r) for r in failure_rows], failures_truncated=(docs[2] or 0)>100,
                    output_root=job['output'], path=job['output'], export_id=job['export_id'],
                    documents_artifacts=[dict(r) for r in artifacts],documents_artifacts_total=done[0],
                    asset_warnings=[dict(r) for r in asset_warnings],asset_warning_count=asset_warning_count,
                    limits={'page':PAGE_SIZE,'line_bytes':MAX_LINE_BYTES,'whitespace_span_bytes':OVERLAP_BYTES},
                    semantics=_mask_semantics(json.loads(job['rules']),bool(job['overlap_selection'])),
                    counts_complete=docs[0]==(docs[1] or 0),complete=job['state']=='completed',
                    candidate_only=any(r.get('mode')=='mask' and r['pattern_kind'] not in ('literal','phrase') for r in json.loads(job['rules'])),
                    name_detection={'method':'offline_context_rules_and_model' if model_states.get(name_model.USED) else 'offline_context_rules','candidate_only':True,
                                    # How many notes the model read, and why it did not read the others.
                                    'model':{'read':model_states.get(name_model.USED,0),'rules_only':sum(n for s,n in model_states.items() if s!=name_model.USED),
                                             'reasons':{s:n for s,n in model_states.items() if s!=name_model.USED}},
                                    'limits':['일반 산문·별명·드문 성씨·비표준 표기는 누락될 수 있습니다.',
                                              '모델만 찾은 이름은 체크를 끈 채로 보여 줍니다. 파일·폴더 이름은 모델이 읽지 않습니다.',
                                              '명시 필드·호칭도 오탐할 수 있으므로 미리보기에서 확인·제외하세요.']}
                        if any(r.get('pattern_kind')=='name' for r in json.loads(job['rules'])) else None,
                    partial=job['state'] in ('preview_partial','partial_completed','partial','cancelled','interrupted'))

    def matches(self, job_id, offset=0, limit=PAGE_SIZE, pattern_kind=''):
        job=self._job(job_id); offset,limit = self._page(offset,limit)
        kinds={'name','name_list','literal','school','document_number','phone','rrn','card','secret','email','birth_date','phrase','account','address','student_id','vehicle','id_number'}
        if not isinstance(pattern_kind,str) or pattern_kind and pattern_kind not in kinds: _fail('REQUEST_INVALID')
        rules=json.loads(job['rules']); indices=[i for i,r in enumerate(rules) if r.get('pattern_kind')==pattern_kind]
        condition='m.job=?'; params=[job_id]
        if pattern_kind:
            if indices:
                condition+=' AND m.rule IN ('+','.join('?' for _ in indices)+')'; params+=indices
            else: condition+=' AND 0'
        with self._db() as db:
            total = db.execute('SELECT COUNT(*) FROM matches m WHERE '+condition,params).fetchone()[0]
            rows = db.execute('SELECT m.*,d.name FROM matches m JOIN job_documents d ON d.job=m.job AND d.id=m.document WHERE '+condition+' ORDER BY m.id LIMIT ? OFFSET ?',params+[limit,offset]).fetchall()
            overlap_owners={};effective={};contexts={};verified_sources={}
            secret_enabled=any(r.get('pattern_kind')=='secret' for r in rules)
            for row in rows:
                if job['overlap_selection'] or row['warning']=='overlap_mask_union':
                    # Compose the visible original snippet with every selected
                    # edit, so separate names in one title do not appear unmasked.
                    segments=json.loads(row['snippet_segments']) if row['snippet_segments'] else None
                    if segments is None:
                        # Old previews have no source/display map. Ordinary
                        # snippets remain exact unless a detected secret changed
                        # their lengths; rebuild only those from verified source.
                        before=row['before_text'];snippet_offset=row['snippet_match_offset'] or 0
                        left=row['start']-len(before[:snippet_offset].encode());right=left+len(before.encode())
                        secrets=db.execute('SELECT start,end FROM matches WHERE job=? AND document=? AND rule IN ('+','.join(str(i) for i,r in enumerate(rules) if r.get('pattern_kind')=='secret')+')', (job_id,row['document'])).fetchall() if secret_enabled else []
                        if not secrets:
                            segments=[[left,right,before,False]]
                        else:
                            try:
                                scope=self._scope(job['scope'])
                                doc=db.execute('SELECT sha FROM job_documents WHERE job=? AND id=?',(job_id,row['document'])).fetchone()
                                with _open(scope['root'],row['name']) as src:
                                    stamp=os.fstat(src.fileno())
                                    identity=(stamp.st_size,stamp.st_mtime_ns,stamp.st_ino,stamp.st_dev)
                                    if row['document'] in verified_sources:
                                        if identity!=verified_sources[row['document']]:_fail('SOURCE_CHANGED')
                                    else:
                                        digest=hashlib.sha256()
                                        while chunk:=src.read(WRITE_CHUNK_BYTES):digest.update(chunk)
                                        if digest.hexdigest()!=doc['sha']:_fail('SOURCE_CHANGED')
                                        verified_sources[row['document']]=identity
                                    left=max(0,row['start']-240);src.seek(left);raw=src.read(5040)
                                    current=os.fstat(src.fileno())
                                    if (stamp.st_size,stamp.st_mtime_ns,stamp.st_ino)!=(current.st_size,current.st_mtime_ns,current.st_ino):_fail('SOURCE_CHANGED')
                                # Ignore only incomplete UTF-8 boundary characters.
                                text=raw.decode('utf-8',errors='ignore');encoded=text.encode();left+=raw.find(encoded) if encoded else 0
                                offsets=[left]
                                for char in text:offsets.append(offsets[-1]+len(char.encode()))
                                match_start=next((i for i,x in enumerate(offsets) if x>=row['start']),len(text))
                                match_end=next((i for i,x in enumerate(offsets) if x>=row['end']),len(text))
                                first=max(0,match_start-60);last=min(len(text),match_end+60)
                                spans=[(max(0,next((i for i,x in enumerate(offsets) if x>=max(left,h['start'])),len(text))-first),min(last-first,next((i for i,x in enumerate(offsets) if x>=h['end']),len(text))-first)) for h in secrets if h['start']<offsets[last] and h['end']>offsets[first]]
                                segments=_context_segments(text[first:last],offsets[first],spans,(match_start-first,match_end-first))
                            except (OSError,PrivacyError,UnicodeError):
                                effective[row['id']]={'after':'','unavailable':True,'safety_redacted':True,'excerpt_only':False,'selected_overlap_count':0,'selected_kinds':[]}
                                continue
                    contexts[row['id']]=segments
                    left=segments[0][0];right=segments[-1][1]
                    selected=db.execute('SELECT * FROM matches WHERE job=? AND document=? AND hard=0 AND excluded=0 AND start<? AND end>? ORDER BY start',
                                        (job_id,row['document'],right,left)).fetchall()
                    # Include the full connected union when it crosses a snippet
                    # edge; its priority/replacement must match the saved result.
                    while selected:
                        lo=min(left,min(m['start'] for m in selected));hi=max(right,max(m['end'] for m in selected))
                        expanded=db.execute('SELECT * FROM matches WHERE job=? AND document=? AND hard=0 AND excluded=0 AND start<? AND end>? ORDER BY start',(job_id,row['document'],hi,lo)).fetchall()
                        if len(expanded)==len(selected):break
                        selected=expanded
                    groups=list(mask_edit_groups(selected,rules))
                    own=[g for g in groups if g['start']<row['end'] and row['start']<g['end']]
                    after=_compose_context(segments,groups)
                    effective[row['id']]={'after':after,'safety_redacted':any(s[3] and not any(g['start']<=s[0] and g['end']>=s[1] for g in groups) for s in segments),'selected_overlap_count':max((len(g['members']) for g in own),default=0),
                        'selected_kinds':sorted({rules[m['rule']].get('pattern_kind','') for g in own for m in g['members']}),
                        'excerpt_only':False}
                    continue
                if not str(row['warning']).startswith('overlap_'): continue
                owners=db.execute('SELECT * FROM matches WHERE job=? AND document=? AND hard=0 AND start<? AND end>?',
                                  (job_id,row['document'],row['end'],row['start'])).fetchall()
                owners=[o for o in owners if rules[o['rule']]['operation']!='find']
                if owners:
                    owner=min(owners,key=lambda o:_rule_priority(rules[o['rule']],o['rule']))
                    overlap_owners[row['id']]={
                        'id':str(owner['id']), 'pattern_kind':rules[owner['rule']].get('pattern_kind',''),
                        'excluded':bool(owner['excluded']), 'before':owner['before_text'], 'after':owner['after_text'],
                        'snippet_match_offset':owner['snippet_match_offset'],
                        'snippet_match_length':owner['snippet_match_length'],
                        'after_snippet_match_length':owner['after_snippet_match_length']}
        items = []
        for row in rows:
            value=dict(row); value['id']=str(row['id']); value['document_id']=row['document']; value['rule_id']=f"r{row['rule']+1}"
            value['excluded']=bool(row['excluded']); value['protected']=bool(row['hard']); value['before']=row['before_text']; value['after']=row['after_text']; items.append(value)
            value['operation']=rules[row['rule']]['operation']; value['pattern_kind']=rules[row['rule']].get('pattern_kind','')
            tail=row['tail'] or '';value['particle_fitted']=bool(tail)
            value['text_truncated']=row['end']-row['start']-len(tail.encode())>len(row['text'].encode())
            value['snippet_only']=True
            if row['id'] in overlap_owners:value['overlap_owner']=overlap_owners[row['id']]
            if row['id'] in effective:
                value['effective_result']=effective[row['id']]
                if row['id'] not in contexts:continue
                segments=contexts[row['id']]
                value['before']=value['before_text']=''.join(s[2] for s in segments)
                value['snippet_match_offset']=_context_position(segments,row['start'])
                value['snippet_match_length']=_context_position(segments,row['end'],True)-value['snippet_match_offset']
        return dict(items=items,total=total,offset=offset,limit=limit,has_more=offset+len(items)<total,pattern_kind=pattern_kind)

    def exclude(self, job_id, ids=None, exclude=True, document_ids=None):
        if not isinstance(exclude,bool): _fail('SELECTION_INVALID')
        ids,document_ids = ids or [],document_ids or []
        if (not isinstance(ids,list) or not isinstance(document_ids,list) or len(ids)+len(document_ids)>10000
                or any(not isinstance(v,str) for v in ids+document_ids)): _fail('SELECTION_INVALID')
        with self.lock:
            job=self._job(job_id)
            if job['state'] not in ('preview_ready','preview_partial') and not self._paused_mask_preview(job): _fail('PREVIEW_NOT_READY')
            with self._db() as db:
                for match_id in ids:
                    row=db.execute('SELECT hard FROM matches WHERE job=? AND id=?',(job_id,match_id)).fetchone()
                    if row is None: _fail('MATCH_NOT_FOUND')
                    if not exclude and row['hard']: _fail('PROTECTED_MATCH')
                    db.execute('UPDATE matches SET excluded=? WHERE job=? AND id=?',(exclude,job_id,match_id))
                for document_id in document_ids:
                    if db.execute('SELECT 1 FROM job_documents WHERE job=? AND id=?',(job_id,document_id)).fetchone() is None: _fail('DOCUMENT_NOT_FOUND')
                    db.execute('UPDATE matches SET excluded=? WHERE job=? AND document=? AND hard=0',(exclude,job_id,document_id))
            fp=self._fingerprint(job_id)
            with self._db() as db: db.execute('UPDATE jobs SET fingerprint=? WHERE id=?',(fp,job_id))
        return self.status(job_id)

    def apply(self, job_id, fingerprint, output_root='', include_assets=True, rules=None, ack_partial=False, save_mode=None, suffix='', protect_syntax=None):
        # Original edits must go through notes review (confirm + backup + recovery record).
        # Jobs an older build already started in 'original' still finish via resume().
        if save_mode in ('original','replace'): _fail('ORIGINAL_REQUIRES_REVIEW')
        if save_mode not in (None,'copy','zip'): _fail('SAVE_MODE_INVALID')
        if not isinstance(suffix,str) or len(suffix.encode())>160 or any(c in suffix for c in '/\\\x00') or any(ord(c)<32 for c in suffix) or suffix in ('.','..'): _fail('SUFFIX_INVALID')
        if save_mode in ('copy','zip') and not suffix: _fail('SUFFIX_REQUIRED')
        if protect_syntax is not None and not isinstance(protect_syntax,bool): _fail('OPTIONS_INVALID')
        if not isinstance(include_assets,bool) or not isinstance(output_root,str) or not isinstance(ack_partial,bool): _fail('OPTIONS_INVALID')
        with self.lock:
            job=self._job(job_id)
            if job['state'] not in ('preview_ready','preview_partial') or (job['state']=='preview_partial' and not ack_partial): _fail('PREVIEW_NOT_READY')
            if not fingerprint or fingerprint!=job['fingerprint']: _fail('PREVIEW_STALE')
            if rules is not None and _json(_rules(rules))!=job['rules']: _fail('PREVIEW_STALE')
            if protect_syntax is not None and bool(job['protect_syntax'])!=protect_syntax: _fail('PREVIEW_STALE')
            if not self.status(job_id)['included_matches']: _fail('NO_CHANGES')
            # Refuse before any write: a suffix that pushes one name past the limit used to save nothing mid-run.
            if save_mode in ('copy','zip'):
                for doc in self._iter_docs(job_id,changed=True):
                    name=Path(doc['name'])
                    if len((name.stem+suffix+name.suffix).encode())>240: _fail('FILENAME_TOO_LONG')
            self._set(job_id,'validating')
            with self._db() as db: db.execute("UPDATE jobs SET save_mode=?,suffix=?,resume_phase='apply',apply_args=?,cancel_requested=0 WHERE id=?",(save_mode or '',suffix,_json({'output_root':output_root,'include_assets':include_assets,'save_mode':save_mode,'suffix':suffix}),job_id))
            if save_mode: self._start(job_id,self._apply_explicit,save_mode,suffix,include_assets)
            else: self._start(job_id,self._apply,output_root,include_assets)
        return self.status(job_id)

    def _resume_info(self, job):
        phase=job['resume_phase']
        active=bool(self.threads.get(job['id']) and self.threads[job['id']].is_alive())
        reason=''
        from .batch_note_reconcile import pending
        if pending(self, job['id']): reason='MD_BATCH_NOTE_APPLY_PENDING'
        elif active: reason='MD_BATCH_WORKER_ACTIVE'
        elif job['state'] not in ('cancelled','interrupted'): reason='MD_BATCH_NOT_INTERRUPTED'
        elif phase not in ('preview','apply'): reason='MD_BATCH_RESUME_STATE_UNAVAILABLE'
        elif phase=='apply' and not json.loads(job['apply_args']): reason='MD_BATCH_RESUME_OPTIONS_UNAVAILABLE'
        return dict(resume_allowed=not reason,resume_phase=phase,resume_blocked_reason=reason)

    def resume(self, job_id):
        with self.lock:
            job=self._job(job_id);info=self._resume_info(job)
            if not info['resume_allowed']: raise PrivacyError(info['resume_blocked_reason'])
            self._scope(job['scope']);self._state_budget()
            self._recover_commits(job_id)
            if info['resume_phase']=='preview':self._upgrade_mask_selection(job_id)
            with self._db() as db:
                db.execute("UPDATE jobs SET state=?,cancel_requested=0,error='' WHERE id=?",('queued' if info['resume_phase']=='preview' else 'validating',job_id))
            self.terminal_overrides.pop(job_id,None)
            if info['resume_phase']=='preview':self._start(job_id,self._preview)
            else:
                args=json.loads(job['apply_args'])
                if args['save_mode']:self._start(job_id,self._apply_explicit,args['save_mode'],args['suffix'],args['include_assets'])
                else:self._start(job_id,self._apply,args['output_root'],args['include_assets'])
        return self.status(job_id)

    def cancel(self, job_id):
        with self.lock:
            job=self._job(job_id)
            if job['state'] not in BUSY_STATES: _fail('WORKER_NOT_ACTIVE')
            if job_id in self.events:self.events[job_id].set()
            with self._db(terminal=True) as db:
                db.execute("UPDATE jobs SET cancel_requested=1 WHERE id=? AND state IN ('queued','reading','applying','validating')",(job_id,))
        return self.status(job_id)

    def _new_output(self, scope, supplied):
        root=directory_path(scope['root']); dest=directory_path(supplied or scope['default_output'])
        if dest==root or root.is_relative_to(dest): _fail('OUTPUT_OVERLAP')
        if any(dest==p or dest.is_relative_to(p) or p.is_relative_to(dest) for p in self.forbidden_outputs): _fail('OUTPUT_OVERLAP')
        self._disk_space(dest)
        fd=directory_fd(dest,create=True)
        try:
            name='run-'+uuid.uuid4().hex
            os.mkdir(name,mode=0o700,dir_fd=fd)
        finally: os.close(fd)
        return dest/name

    def _record_artifact(self, export, target, name, kind, document='', expected_sha=None):
        sha,size=_hash_file(target,name)
        if expected_sha is not None and sha!=expected_sha: _fail('OUTPUT_CHANGED')
        with self._db() as db: db.execute('INSERT INTO artifacts VALUES(?,?,?,?,?,?)',(export,name,sha,size,kind,document))
        return sha,size

    @staticmethod
    def _asset_name(document, ref):
        url=urlsplit(ref)
        if url.scheme or url.netloc or not url.path: return None
        decoded=unquote(url.path)
        if '\\' in decoded or decoded.startswith('/') or any(ord(c)<32 for c in decoded): _fail('ASSET_PATH_INVALID')
        name=posixpath.normpath(posixpath.join(posixpath.dirname(document),decoded))
        if name=='..' or name.startswith('../'): _fail('ASSET_OUTSIDE_ROOT')
        return relative(name)

    def _apply(self, key, event, output_root, include_assets):
        self._apply_explicit(key,event,'legacy','',include_assets,output_root)

    def _render_document(self, key, doc, source_root, target_root, target_name, event, output_base=0):
        digest=hashlib.sha256(); output_digest=hashlib.sha256(); written=0
        with self._db() as db, _open(source_root,doc['name']) as src, _write(target_root,target_name) as out:
            def emit(data):
                nonlocal written
                for raw in self._output_chunks(target_root,data,output_base+written):
                    if out.write(raw)!=len(raw): _fail('WRITE_INCOMPLETE')
                    written+=len(raw);output_digest.update(raw)
            def copy_until(stop):
                while src.tell()<stop:
                    if event.is_set(): _fail('CANCELLED')
                    raw=src.read(min(65536,stop-src.tell()))
                    if not raw: _fail('SOURCE_CHANGED')
                    digest.update(raw);emit(raw)
            selected=db.execute('SELECT * FROM matches WHERE job=? AND document=? AND excluded=0 ORDER BY start',(key,doc['id']))
            job=self._job(key)
            rules=json.loads(job['rules'])
            # Mask-only jobs merge every selected edit; a mixed job merges the mask edits that meet (typed edits never overlap a selected one).
            edits=mask_edit_groups(selected,rules) if job['overlap_selection'] or any(_is_mask_rule(r) for r in rules) else selected
            for match in edits:
                if match['start']<src.tell(): _fail('RULE_CONFLICT')
                copy_until(match['start']);remaining=match['end']-match['start']
                while remaining:
                    if event.is_set(): _fail('CANCELLED')
                    raw=src.read(min(65536,remaining))
                    if not raw: _fail('SOURCE_CHANGED')
                    digest.update(raw);remaining-=len(raw)
                emit(match['replacement'].encode())
            copy_until(doc['bytes'])
            if src.read(1) or digest.hexdigest()!=doc['sha']: _fail('SOURCE_CHANGED')
            out.flush();os.fsync(out.fileno())
        return output_digest.hexdigest(),written

    def masked_bytes(self, key, doc, raw):
        """The note as _render_document would write it, made in memory from bytes already read (same edits,
        same merging). For read-only checks before a save; nothing is written. None when the bytes are not
        the ones the preview read."""
        if hashlib.sha256(raw).hexdigest()!=doc['sha']: return None
        with self._db() as db:
            selected=db.execute('SELECT * FROM matches WHERE job=? AND document=? AND excluded=0 ORDER BY start',(key,doc['id'])).fetchall()
            job=self._job(key)
        rules=json.loads(job['rules'])
        edits=mask_edit_groups(selected,rules) if job['overlap_selection'] or any(_is_mask_rule(r) for r in rules) else selected
        parts=[];cursor=0
        for match in edits:
            if match['start']<cursor or match['end']>len(raw): return None
            parts.append(raw[cursor:match['start']]);parts.append(match['replacement'].encode());cursor=match['end']
        parts.append(raw[cursor:])
        return b''.join(parts)

    def _same_folder_asset(self, key, source_document, document, ref):
        # A same-folder save does not move a pre-existing parent link. Keep
        # only the exact link recorded in this preview; never read, copy or
        # serve its outside target. Changed links and ZIP exports stay strict.
        try:
            return self._asset_name(document,ref)
        except PrivacyError as exc:
            if str(exc)!='MD_BATCH_ASSET_OUTSIDE_ROOT': raise
            with self._db() as db:
                prior=db.execute('SELECT error FROM preview_assets WHERE job=? AND name=?',
                    (key,'invalid:'+source_document+':'+ref)).fetchone()
            if prior is None or prior['error']!=str(exc): raise
            return None

    def _validate_stage_assets(self, key, scope, stage_root, stage_name, document, event, source_document=None):
        # Resolve links using the eventual document parent before publishing
        # any changed MD, especially when syntax protection is disabled.
        expected=json.loads(scope['asset_hashes'])
        with _open(stage_root,stage_name) as source:
            for text,base,emit_len,protected,line_base in _blocks(source,event.is_set):
                if protected: continue
                for ref in self._refs(text):
                    if event.is_set(): _fail('CANCELLED')
                    name=self._same_folder_asset(key,source_document,document,ref) if source_document is not None else self._asset_name(document,ref)
                    if name is None: continue
                    sha,size=_hash_file(scope['root'],name)
                    if scope['managed'] and expected.get(name)!=sha: _fail('ASSET_CHANGED')
                    with self._db() as db:
                        prior=db.execute('SELECT sha,error FROM preview_assets WHERE job=? AND name=?',(key,name)).fetchone()
                        if prior is not None and (prior['error'] or prior['sha']!=sha): _fail('ASSET_CHANGED')
                        if prior is None: db.execute('INSERT INTO preview_assets VALUES(?,?,?,?)',(key,name,sha,''))

    def _preserve_original(self, root, name, folder, output, expected, event):
        digest=hashlib.sha256()
        with _open(root,name) as src,_write(folder,output) as out:
            for raw in iter(lambda:src.read(65536),b''):
                if event.is_set(): _fail('CANCELLED')
                self._state_budget(required=len(raw))
                if out.write(raw)!=len(raw): _fail('WRITE_INCOMPLETE')
                digest.update(raw)
            out.flush();os.fsync(out.fileno())
        if digest.hexdigest()!=expected: _fail('SOURCE_CHANGED')

    def _expected_source(self, key, export, doc, save_mode):
        if save_mode=='original' and export:
            with self._db() as db:
                saved=db.execute("SELECT sha FROM artifacts WHERE export=? AND document=? AND kind='document'",(export,doc['id'])).fetchone()
            if saved:return saved['sha']
        return doc['sha']

    def _publish_resumable_document(self,key,doc,scope,target,export,dest,save_mode,event,journal):
        root=Path(scope['root'])
        with self._db() as db:
            saved=db.execute("SELECT * FROM artifacts WHERE export=? AND document=? AND kind='document'",(export,doc['id'])).fetchone()
        if saved:
            if saved['name']!=dest or _hash_file(target,dest)[0]!=saved['sha']:_fail('OUTPUT_CHANGED')
            return
        if _hash_file(root,doc['name'])[0]!=doc['sha']:_fail('SOURCE_CHANGED')
        if save_mode!='original' and (target/dest).exists():_fail('OUTPUT_NAME_COLLISION')
        # Every attempt owns a new stage. An interrupted stage/backup is kept,
        # never overwritten or used as an unverified completion receipt.
        attempt=uuid.uuid4().hex
        same_device=target.stat().st_dev==journal.stat().st_dev
        stage_root=journal if same_device else target
        stage_name=(doc['id']+'-'+attempt+'.pending') if same_device else ('omniforge-'+key+'-'+attempt+'.pending')
        new_sha,size=self._render_document(key,doc,root,stage_root,stage_name,event,self._output_size(export))
        args=json.loads(self._job(key)['apply_args'])
        if args['include_assets']:
            self._validate_stage_assets(key,scope,stage_root,stage_name,dest,event,doc['name'] if save_mode in ('copy','original') else None)
        backup=doc['id']+'-'+attempt+'.original' if save_mode=='original' else ''
        if backup:self._preserve_original(root,doc['name'],journal,backup,doc['sha'],event)
        with self._db() as db:
            db.execute('INSERT OR REPLACE INTO replacements VALUES(?,?,?,?,?,?,?,?)',(key,doc['id'],dest,str(stage_root/stage_name),str(journal/backup) if backup else '',doc['sha'],new_sha,'prepared'))
        if event.is_set():_fail('CANCELLED')
        if _hash_file(root,doc['name'])[0]!=doc['sha']:_fail('SOURCE_CHANGED')
        # Parent creation is confined to this operation's output tree.
        parent=directory_fd((target/dest).parent,create=True)
        stage_parent=directory_fd(stage_root)
        try:
            with self._db() as db:db.execute("UPDATE replacements SET phase='committing' WHERE job=? AND document=?",(key,doc['id']))
            if event.is_set():_fail('CANCELLED')
            if save_mode in ('copy','original'):
                source=Path(doc['name'])
                fd=os.open(source.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=parent)
                with os.fdopen(fd,'rb') as anchored:
                    before=os.fstat(anchored.fileno());digest=hashlib.sha256()
                    if not stat.S_ISREG(before.st_mode):_fail('SOURCE_CHANGED')
                    for raw in iter(lambda:anchored.read(65536),b''):digest.update(raw)
                    after=os.fstat(anchored.fileno());current=os.stat(source.name,dir_fd=parent,follow_symlinks=False)
                    if digest.hexdigest()!=doc['sha'] or (before.st_ino,before.st_mtime_ns,before.st_size)!=(after.st_ino,after.st_mtime_ns,after.st_size) or (current.st_dev,current.st_ino,current.st_size,current.st_mtime_ns)!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns):_fail('SOURCE_CHANGED')
            if save_mode=='original':os.replace(stage_name,Path(dest).name,src_dir_fd=stage_parent,dst_dir_fd=parent)
            # A copy moves its own stage (no-replace rename): a hard link would
            # keep a second name in app state and block later original applies.
            else:rename_file_exclusive(stage_parent,stage_name,parent,Path(dest).name)
            os.fsync(parent)
        finally:os.close(parent);os.close(stage_parent)
        self._record_artifact(export,target,dest,'document',doc['id'],new_sha)
        with self._db() as db:db.execute("UPDATE replacements SET phase='committed' WHERE job=? AND document=?",(key,doc['id']))

    def _copy_asset_resumable(self,key,scope,target,export,name,event,journal):
        if event.is_set():_fail('CANCELLED')
        with self._db() as db:
            prior=db.execute('SELECT sha,error FROM preview_assets WHERE job=? AND name=?',(key,name)).fetchone()
            saved=db.execute('SELECT sha FROM artifacts WHERE export=? AND name=?',(export,name)).fetchone()
        source_sha,source_size=_hash_file(scope['root'],name)
        expected=json.loads(scope['asset_hashes'])
        if prior and (prior['error'] or prior['sha']!=source_sha) or scope['managed'] and expected.get(name)!=source_sha:_fail('ASSET_CHANGED')
        if saved:
            if _hash_file(target,name)[0]!=saved['sha']:_fail('OUTPUT_CHANGED')
            return
        if self.max_output_bytes is not None and self._output_size(export)+source_size>self.max_output_bytes:_fail('OUTPUT_DISK_BUDGET')
        # A full atomically linked asset may precede its DB receipt on crash.
        if (target/name).exists():
            if _hash_file(target,name)[0]!=source_sha:_fail('OUTPUT_CHANGED')
        else:
            stage_root=journal if journal.stat().st_dev==target.stat().st_dev else target
            stage='asset-'+uuid.uuid4().hex+'.pending' if stage_root==journal else 'omniforge-asset-'+uuid.uuid4().hex+'.pending'
            self._preserve_original(scope['root'],name,stage_root,stage,source_sha,event)
            if event.is_set():_fail('CANCELLED')
            parent=directory_fd((target/name).parent,create=True);stage_parent=directory_fd(stage_root)
            try:rename_file_exclusive(stage_parent,stage,parent,Path(name).name)
            finally:os.close(parent);os.close(stage_parent)
        self._record_artifact(export,target,name,'asset',expected_sha=source_sha)

    def _apply_explicit(self, key, event, save_mode, suffix, include_assets, output_root=""):
        """Resume document commits in place; completed output is only verified."""
        target=None
        try:
            job=self._job(key);scope=self._scope(job['scope']);root=Path(scope['root'])
            self._recover_commits(key)
            self._catalog_check(scope)
            if any(root==p or root.is_relative_to(p) for p in self.forbidden_outputs):_fail('OUTPUT_OVERLAP')
            export=job['export_id'] or uuid.uuid4().hex
            for doc in self._iter_docs(key):
                if event.is_set():_fail('CANCELLED')
                if doc['state']=='checked' and _hash_file(root,doc['name'])[0]!=self._expected_source(key,export,doc,save_mode):_fail('SOURCE_CHANGED')
            if include_assets:
                with self._db() as db:
                    for asset in db.execute("SELECT name,sha FROM preview_assets WHERE job=? AND error=''",(key,)):
                        if _hash_file(root,asset['name'])[0]!=asset['sha']:_fail('ASSET_CHANGED')
            target=directory_path(job['output']) if job['output'] else self._new_output(scope,output_root) if save_mode in ('zip','legacy') else root
            journal=self.root/('recovery-'+key);fd=directory_fd(journal,create=True);os.close(fd)
            with self._db() as db:db.execute("UPDATE jobs SET state='applying',output=?,export_id=? WHERE id=?",(str(target),export,key))
            for doc in self._iter_docs(key,changed=True):
                if event.is_set():_fail('CANCELLED')
                self._scope(job['scope'])
                source=Path(doc['name']);dest=doc['name'] if save_mode in ('original','legacy') else relative((source.parent/(source.stem+suffix+source.suffix)).as_posix())
                if len(Path(dest).name.encode())>240:_fail('FILENAME_TOO_LONG')
                self._publish_resumable_document(key,doc,scope,target,export,dest,save_mode,event,journal)
                # Always revisit references: a previous stop may have happened
                # after committing this document but before copying its assets.
                if include_assets:
                    with _open(target,dest) as saved:
                        for text,base,emit_len,protected,line_base in _blocks(saved,event.is_set):
                            if protected:continue
                            for ref in self._refs(text):
                                name=self._same_folder_asset(key,doc['name'],dest,ref) if save_mode in ('copy','original') else self._asset_name(dest,ref)
                                if name is None:continue
                                if save_mode in ('zip','legacy'):self._copy_asset_resumable(key,scope,target,export,name,event,journal)
                                elif not self._artifact_exists(export,name):
                                    with self._db() as db:expected_sha=db.execute('SELECT sha FROM preview_assets WHERE job=? AND name=?',(key,name)).fetchone()[0]
                                    self._record_artifact(export,target,name,'asset',expected_sha=expected_sha)
            if include_assets and save_mode=='legacy' and scope['managed']:
                for name in json.loads(scope['asset_hashes']):self._copy_asset_resumable(key,scope,target,export,name,event,journal)
            if event.is_set():_fail('CANCELLED')
            for doc in self._iter_docs(key):
                if doc['state']=='checked' and _hash_file(root,doc['name'])[0]!=self._expected_source(key,export,doc,save_mode):_fail('SOURCE_CHANGED')
            if include_assets:
                with self._db() as db:
                    for asset in db.execute("SELECT name,sha FROM preview_assets WHERE job=? AND error=''",(key,)):
                        if _hash_file(root,asset['name'])[0]!=asset['sha']:_fail('ASSET_CHANGED')
            for item in self._iter_artifacts(export):
                if _hash_file(target,item['name'])[0]!=item['sha']:_fail('OUTPUT_CHANGED')
            self._secret_recheck(key,target,export,event)
            if event.is_set():_fail('CANCELLED')
            partial=not self.status(key)['counts_complete']
            if save_mode=='legacy':self._legacy_manifest(key,job,target,export,include_assets,partial,event,journal)
            self._set(key,'partial_completed' if partial else 'completed')
        except Exception as exc:
            changed=any(c in str(exc) for c in ('SOURCE_CHANGED','ASSET_CHANGED','OUTPUT_CHANGED','OUTPUT_NAME_COLLISION'))
            state='stale' if changed else 'cancelled' if event.is_set() else 'partial' if target else 'failed'
            self._set(key,state,str(exc))

    def _output_size(self,export,exclude=''):
        with self._db() as db:
            return db.execute('SELECT COALESCE(SUM(bytes),0) FROM artifacts WHERE export=? AND name!=?',(export,exclude)).fetchone()[0]

    def _legacy_manifest(self,key,job,target,export,include_assets,partial,event,journal):
        status=self.status(key)
        with self._db() as db:
            output_bytes=db.execute("SELECT COALESCE(SUM(bytes),0) FROM artifacts WHERE export=? AND kind!='manifest'",(export,)).fetchone()[0]
        manifest=dict(schema='omniforge.markdown-batch.v1',state='partial_completed' if partial else 'completed',complete=not partial,job_id=key,
            fingerprint=job['fingerprint'],semantics=_mask_semantics(json.loads(job['rules']),bool(job['overlap_selection'])),rules=_manifest_rules(json.loads(job['rules'])),
            include_assets=include_assets,secret_recheck=status['secret_recheck'],selected_documents=status['documents'],
            checked_documents=status['checked_documents'],failed_documents=status['failed_documents'],not_scanned_documents=status['not_scanned_documents'],
            saved_documents=status['saved_documents'],replacements=status['included_matches'],output_bytes=output_bytes,
            artifacts_file='FILES.jsonl',assets_privacy_processed=False)
        def rows(name):
            if name=='PROCESSING.json':yield (_json(manifest)+'\n').encode();return
            for row in self._iter_artifacts(export):
                if row['kind']!='manifest':yield (_json({k:row[k] for k in ('name','sha','bytes','kind','document')})+'\n').encode()
        for name in ('FILES.jsonl','PROCESSING.json'):
            stage_root=journal if journal.stat().st_dev==target.stat().st_dev else target
            stage='metadata-'+uuid.uuid4().hex+'.pending';digest=hashlib.sha256();written=self._output_size(export,name)
            with _write(stage_root,stage) as out:
                for raw in rows(name):
                    if event.is_set():_fail('CANCELLED')
                    for chunk in self._output_chunks(stage_root,raw,written):
                        if out.write(chunk)!=len(chunk):_fail('WRITE_INCOMPLETE')
                        written+=len(chunk);digest.update(chunk)
                out.flush();os.fsync(out.fileno())
            expected=digest.hexdigest()
            if event.is_set():_fail('CANCELLED')
            if (target/name).exists():
                if _hash_file(target,name)[0]!=expected:_fail('OUTPUT_CHANGED')
            else:
                parent=directory_fd(target);stage_parent=directory_fd(stage_root)
                try:rename_file_exclusive(stage_parent,stage,parent,name)
                finally:os.close(parent);os.close(stage_parent)
            if not self._artifact_exists(export,name):self._record_artifact(export,target,name,'manifest',expected_sha=expected)

    def _secret_recheck(self,key,target,export,event):
        """Re-read saved Markdown only; retain counts, never literal values."""
        if not any(r.get('pattern_kind')=='secret' for r in json.loads(self._job(key)['rules'])):return None
        total=0;checked=0
        report=dict(schema='omniforge.secret-recheck.v1',state='completed',scope='saved_markdown_all_syntax',
                    candidate_only=True,total=0,remaining_candidates=0,checked_documents=0,limit=secret_patterns.RECHECK_LIMIT,
                    max_value_chars=secret_patterns.MAX_VALUE_CHARS,complete_detection_guaranteed=False)
        try:
            for item in self._iter_artifacts(export):
                if item['kind']!='document':continue
                if event.is_set():_fail('CANCELLED')
                if _hash_file(target,item['name'])[0]!=item['sha']:_fail('OUTPUT_CHANGED')
                with _open(target,item['name']) as source:
                    digest=hashlib.sha256()
                    for text,base,emit,protected,line_base in _blocks(source,event.is_set,digest,minimum_overlap=secret_patterns.CONTEXT_BYTES):
                        position=source.tell();source.seek(max(0,base-secret_patterns.CONTEXT_BYTES))
                        prefix=source.read(min(base,secret_patterns.CONTEXT_BYTES)).decode('utf-8',errors='ignore');source.seek(position)
                        for a,b in _occurrences(text,{'mode':'mask','pattern_kind':'secret'},prefix):
                            if len(text[:a].encode())<emit:total+=1
                            if total>=secret_patterns.RECHECK_LIMIT:
                                report.update(state='limit_reached',total=None,remaining_candidates=None,observed_at_least=total)
                                break
                        if report['state']!='completed':break
                if report['state']=='completed' and digest.hexdigest()!=item['sha']:_fail('OUTPUT_CHANGED')
                checked+=1
                if report['state']!='completed':break
        except secret_patterns.SecretLimitError:
            report.update(state='limit_reached',total=None,remaining_candidates=None,error='MD_SECRET_VALUE_LIMIT_4096')
        report['checked_documents']=checked
        if report['state']=='completed':report.update(total=total,remaining_candidates=total)
        with self._db() as db:db.execute('INSERT INTO secret_rechecks VALUES(?,?) ON CONFLICT(job) DO UPDATE SET report=excluded.report',(key,_json(report)))
        return report

    def _iter_artifacts(self, export):
        with self._db() as db:
            for row in db.execute('SELECT * FROM artifacts WHERE export=? ORDER BY name',(export,)): yield row

    def _recover_commits(self, job_id=None):
        """Read and finish interrupted atomic commit receipts, never reapply."""
        with self._db() as db:
            rows=db.execute("SELECT r.*,j.output,j.export_id FROM replacements r JOIN jobs j ON j.id=r.job WHERE r.phase='committing' AND (? IS NULL OR r.job=?)",(job_id,job_id)).fetchall()
        for row in rows:
            try:
                sha,size=_hash_file(row['output'],row['name'])
                if sha==row['new_sha']:
                    with self._db() as db:
                        db.execute('INSERT OR IGNORE INTO artifacts VALUES(?,?,?,?,?,?)',(row['export_id'],row['name'],sha,size,'document',row['document']))
                        db.execute("UPDATE replacements SET phase='committed' WHERE job=? AND document=?",(row['job'],row['document']))
                elif sha!=row['original_sha']:
                    with self._db() as db: db.execute("UPDATE replacements SET phase='conflict' WHERE job=? AND document=?",(row['job'],row['document']))
            except (OSError,PrivacyError): pass

    def _copy_asset(self, scope, target, export, name, expected, written, event):
        if name in ('PROCESSING.json','FILES.jsonl','INCOMPLETE.json'): _fail('OUTPUT_NAME_COLLISION')
        digest=hashlib.sha256()
        with _open(scope['root'],name) as src, _write(target,name) as out:
            before=os.fstat(src.fileno())
            for raw in iter(lambda:src.read(65536),b''):
                if event.is_set(): _fail('CANCELLED')
                for chunk in self._output_chunks(target,raw,written):
                    if out.write(chunk)!=len(chunk): _fail('WRITE_INCOMPLETE')
                    written+=len(chunk); digest.update(chunk)
            out.flush(); os.fsync(out.fileno())
            after=os.fstat(src.fileno())
            if (before.st_size,before.st_mtime_ns,before.st_ino)!=(after.st_size,after.st_mtime_ns,after.st_ino): _fail('ASSET_CHANGED')
        if scope['managed'] and expected.get(name)!=digest.hexdigest(): _fail('ASSET_CHANGED')
        with self._db() as db:
            job=db.execute('SELECT id FROM jobs WHERE export_id=?',(export,)).fetchone()
            baseline=db.execute('SELECT sha FROM preview_assets WHERE job=? AND name=?',(job['id'],name)).fetchone()
            if baseline is not None and baseline['sha']!=digest.hexdigest(): _fail('ASSET_CHANGED')
        result,_=self._record_artifact(export,target,name,'asset')
        if result!=digest.hexdigest(): _fail('OUTPUT_CHANGED')
        return written

    def export_file(self, export_id, kind='zip', document_id=None):
        with self._db() as db:
            job=db.execute('SELECT * FROM jobs WHERE export_id=?',(export_id,)).fetchone()
            if job is None or job['state'] not in ('completed','partial_completed'): _fail('EXPORT_NOT_COMPLETED')
            target=directory_path(job['output'])
            if kind=='md':
                row=db.execute("SELECT * FROM artifacts WHERE export=? AND kind='document' AND document=?",(export_id,document_id)).fetchone()
                if row is None: _fail('DOCUMENT_NOT_FOUND')
                if _hash_file(target,row['name'])[0]!=row['sha']: _fail('OUTPUT_CHANGED')
                cached=db.execute('SELECT * FROM document_downloads WHERE export=? AND document=?',(export_id,document_id)).fetchone()
                if cached:
                    path=Path(cached['path'])
                    if _hash_file(path.parent,path.name)[0]!=cached['sha']: _fail('DOWNLOAD_CHANGED')
                    return path
                self._state_budget()
                folder=self.root/('download-'+uuid.uuid4().hex); folder.mkdir(mode=0o700)
                name=Path(row['name']).name; h=hashlib.sha256()
                with _open(target,row['name']) as src,_write(folder,name) as out:
                    for raw in iter(lambda:src.read(65536),b''):
                        self._state_budget(required=len(raw))
                        if out.write(raw)!=len(raw): _fail('WRITE_INCOMPLETE')
                        h.update(raw)
                    out.flush(); os.fsync(out.fileno())
                if h.hexdigest()!=row['sha']: _fail('OUTPUT_CHANGED')
                path=folder/name
                db.execute('INSERT INTO document_downloads VALUES(?,?,?,?)',(export_id,document_id,str(path),h.hexdigest()))
                return path
            if kind!='zip': _fail('EXPORT_KIND_INVALID')
            for item in db.execute('SELECT * FROM artifacts WHERE export=? ORDER BY name',(export_id,)):
                if _hash_file(target,item['name'])[0]!=item['sha']: _fail('OUTPUT_CHANGED')
            cached=db.execute('SELECT * FROM downloads WHERE export=?',(export_id,)).fetchone()
            if cached:
                if _hash_file(self.root,cached['name'])[0]!=cached['sha']: _fail('DOWNLOAD_CHANGED')
                return self.root/cached['name']
            self._state_budget()
            # Exclusive cached snapshot; repeated download never overwrites.
            archive=self.root/('download-'+uuid.uuid4().hex+'.zip')
            with archive.open('xb') as zip_out, zipfile.ZipFile(_StateWriter(zip_out,lambda size:self._state_budget(required=size)),'w',zipfile.ZIP_DEFLATED) as bundle:
                for item in db.execute('SELECT * FROM artifacts WHERE export=? ORDER BY name',(export_id,)):
                    h=hashlib.sha256()
                    with _open(target,item['name']) as src, bundle.open(item['name'],'w') as dst:
                        for raw in iter(lambda:src.read(65536),b''): h.update(raw); dst.write(raw)
                    if h.hexdigest()!=item['sha']: _fail('OUTPUT_CHANGED')
                    self._state_budget()
            self._state_budget()
            sha,size=_hash_file(self.root,archive.name)
            db.execute('INSERT INTO downloads VALUES(?,?,?)',(export_id,archive.name,sha))
            return archive

    def artifacts(self,export_id,offset=0,limit=PAGE_SIZE):
        offset,limit=self._page(offset,limit)
        with self._db() as db:
            job=db.execute('SELECT state FROM jobs WHERE export_id=?',(export_id,)).fetchone()
            if job is None: _fail('EXPORT_NOT_FOUND')
            total=db.execute("SELECT COUNT(*) FROM artifacts WHERE export=? AND kind='document'",(export_id,)).fetchone()[0]
            rows=db.execute("SELECT document AS id,name,sha,bytes,kind FROM artifacts WHERE export=? AND kind='document' ORDER BY name LIMIT ? OFFSET ?",(export_id,limit,offset)).fetchall()
        return dict(items=[dict(r) for r in rows],total=total,offset=offset,limit=limit,has_more=offset+len(rows)<total)

    def saved_documents(self,job_id,offset=0,limit=PAGE_SIZE):
        return self.artifacts(self._job(job_id)['export_id'],offset,limit)

    def jobs(self,offset=0,limit=20):
        offset,limit=self._page(offset,limit)
        with self._db() as db:
            total=db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]
            keys=[r[0] for r in db.execute('SELECT id FROM jobs ORDER BY created DESC LIMIT ? OFFSET ?',(limit,offset))]
        return dict(items=[self.status(key) for key in keys],total=total,offset=offset,limit=limit,has_more=offset+len(keys)<total)

    def rules_list(self,offset=0,limit=PAGE_SIZE):
        offset,limit=self._page(offset,limit)
        with self._db() as db:
            total=db.execute('SELECT COUNT(*) FROM rules').fetchone()[0]
            rows=db.execute('SELECT id,name,updated FROM rules ORDER BY updated DESC LIMIT ? OFFSET ?',(limit,offset)).fetchall()
        return dict(items=[dict(r) for r in rows],total=total,offset=offset,limit=limit,has_more=offset+len(rows)<total)

    def rules_summary(self, limit=200):
        """Saved rule sets with the mask kinds each one holds, newest first: what the vault sync
        screen offers for 변환하면서 가리기. Needles and names stay private (not returned)."""
        with self._db() as db:
            rows=db.execute('SELECT id,name,rules FROM rules ORDER BY updated DESC LIMIT ?',(int(limit),)).fetchall()
        result=[]
        for row in rows:
            rules=json.loads(row['rules'])
            kinds=sorted({r.get('pattern_kind','') for r in rules if _is_mask_rule(r)})
            result.append(dict(id=row['id'],name=row['name'],kinds=kinds,mask_only=all(_is_mask_rule(r) for r in rules)))
        return result

    def rules_save(self, name, rules, id=None):
        rules=_rules(rules)
        if not isinstance(name,str) or not name.strip() or len(name)>100: _fail('RULE_NAME_INVALID')
        key=id or uuid.uuid4().hex
        if not isinstance(key,str) or not re.fullmatch('[a-f0-9]{32}',key): _fail('RULE_ID_INVALID')
        with self._db() as db:
            if id and db.execute('SELECT 1 FROM rules WHERE id=?',(id,)).fetchone() is None: _fail('RULE_NOT_FOUND')
            db.execute('INSERT INTO rules VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,rules=excluded.rules,updated=excluded.updated',(key,name.strip(),_json(rules),time.time()))
        return self.rules_load(key)

    def rules_load(self,id):
        with self._db() as db: row=db.execute('SELECT * FROM rules WHERE id=?',(id,)).fetchone()
        if row is None: _fail('RULE_NOT_FOUND')
        return dict(id=row['id'],name=row['name'],rules=json.loads(row['rules']),updated=row['updated'])

    def view_save(self, tab, job_id, live, folder, settings):
        """The MD/privacy tab as the teacher last saw it: folder, rules and which job (if any) was on screen.

        The app's web view keeps nothing across a restart, so this record is what decides the screen after
        one: a preview comes back only while it was still on screen (`live`); rules and the half-typed input
        come back as they were, never folded into the rules of an older job."""
        if tab not in ('md','mask') or not isinstance(live,bool) or not isinstance(folder,str) or len(folder.encode())>4096 or '\x00' in folder: _fail('VIEW_INVALID')
        if job_id!='' and not (isinstance(job_id,str) and re.fullmatch('[a-f0-9]{32}',job_id)) or live and not job_id: _fail('VIEW_INVALID')
        value=dict(job_id=job_id,live=live,folder=folder,settings=_view_settings(tab,settings))
        with self._db() as db:
            db.execute('INSERT INTO views VALUES(?,?,?) ON CONFLICT(tab) DO UPDATE SET value=excluded.value,updated=excluded.updated',(tab,_json(value),time.time()))
        return dict(tab=tab,saved=True)

    def view_load(self, tab):
        if tab not in ('md','mask'): _fail('VIEW_INVALID')
        with self._db() as db: row=db.execute('SELECT value,updated FROM views WHERE tab=?',(tab,)).fetchone()
        return dict(tab=tab,view={**json.loads(row['value']),'updated':row['updated']} if row else None)

    def name_groups(self, job_id):
        """The places the automatic name search found, as one line per distinct name: how many places, in how many
        notes, why, and how sure. Reads only; the preview and its fingerprint stay as they are."""
        job=self._job(job_id)
        if job['state'] not in ('preview_ready','preview_partial'): _fail('PREVIEW_NOT_READY')
        indices=[i for i,r in enumerate(json.loads(job['rules'])) if r.get('mode')=='mask' and r.get('pattern_kind')=='name']
        groups={}
        with self._db() as db:
            skipped={r[0] for r in db.execute('SELECT text FROM name_skip')}
            if indices:
                marks=','.join('?' for _ in indices)
                for row in db.execute(f"SELECT text,COALESCE(reason,'') AS reason,document,COUNT(*) AS places FROM matches WHERE job=? AND (hard=0 OR reason='model' AND warning='overlap_first_rule_wins') AND rule IN ({marks}) GROUP BY text,reason,document",(job_id,*indices)):
                    name=unicodedata.normalize('NFC',row['text'] or '')
                    if row['reason']=='model': name=re.sub('[ \t]','',name)
                    if not (MODEL_GROUP_TEXT if row['reason']=='model' else NAME_GROUP_TEXT).fullmatch(name): continue  # a place a secret covers is stored hidden
                    group=groups.setdefault(name,{'places':0,'notes':set(),'reasons':{}})
                    group['places']+=row['places']; group['notes'].add(row['document'])
                    if row['reason']: group['reasons'][row['reason']]=group['reasons'].get(row['reason'],0)+row['places']
        items=[]
        # 서윤 beside 김서윤 is probably no second person: picking 김서윤 also looks for 서윤 (name_variants).
        givens=name_variants.given_names([n for n in groups if len(n)>2 and n not in skipped])
        for name,group in groups.items():
            points,tier,common=name_score.score(name,group['reasons'],group['places'],len(group['notes']))
            items.append({'name':name,'places':group['places'],'notes':len(group['notes']),'reasons':group['reasons'],'score':points,
                          'tier':tier,'common':common,'skipped':name in skipped,'part_of':sorted(givens.get(name,()))[:3]})
        items.sort(key=lambda g:(g['skipped'],g['tier']!='sure',-g['score'],-g['places'],g['name']))
        return {'groups':items[:NAME_GROUP_LIMIT],'total':len(items),'sure':sum(1 for g in items if g['tier']=='sure' and not g['skipped']),'skipped':sorted(skipped)}

    @staticmethod
    def _variant_rules(rules):
        return [(index,rule) for index,rule in enumerate(rules) if rule.get('mode')=='mask' and rule.get('pattern_kind')=='name_list' and rule.get('variants')]

    @staticmethod
    def _full_names(db, job_id, index, listed, document=None, spaced=True):
        """{note: the listed names written in it}: as they are and, with spaced, also spaced where that is
        plainly the name (김 서연; not 문 하나, which needs the name as listed beside it)."""
        found={}
        where,args=(' AND document=?',(document,)) if document is not None else ('',())
        for row in db.execute("SELECT DISTINCT document,text,COALESCE(reason,'') AS reason FROM matches WHERE job=? AND rule=? AND COALESCE(reason,'') IN ('','v_spaced')"+where,(job_id,index,*args)):
            text=row['text'] or ''
            if row['reason']:
                if not spaced or name_variants.doubt('v_spaced',name_variants.key(text)) or name_variants.beside('v_spaced',name_variants.key(text)): continue
                text=re.sub(r'[ \t]','',text)
            if text in listed: found.setdefault(row['document'],set()).add(text)
        return found

    def _variant_groups(self, db, job_id, rules):
        """The variant places of a preview as one entry per variant: {rule, kind, text, given, bases, raws, places,
        notes, included, apart, risk}. raws are the stored match texts of the group (blank runs differ); apart
        counts the places in notes where none of the person's full names stands, for a variant that needs one
        (name_variants.beside)."""
        groups=[]
        for index,rule in self._variant_rules(rules):
            givens=name_variants.given_names(rule['names']);listed=set(rule['names']);found={}
            full=self._full_names(db,job_id,index,listed);plain=self._full_names(db,job_id,index,listed,spaced=False)
            for row in db.execute("SELECT text,reason,document,COUNT(*) AS places,SUM(excluded=0) AS included FROM matches WHERE job=? AND rule=? AND hard=0 AND reason IN ('v_spaced','v_call','v_given') GROUP BY text,reason,document",(job_id,index)):
                text=row['text'] or '';shown=name_variants.key(text);given=name_variants.given_of(row['reason'],shown)
                bases=[shown.replace(' ','')] if row['reason']=='v_spaced' else sorted(givens.get(given,()))
                if not bases or row['reason']=='v_spaced' and bases[0] not in listed: continue  # a place a secret covers is stored hidden
                group=found.setdefault((given,name_variants.REASONS.index(row['reason']),shown),{'rule':index,'kind':row['reason'],'text':shown,'given':given,'bases':bases,
                                                                                                'raws':set(),'places':0,'notes':{},'included':0})
                group['raws'].add(text);group['places']+=row['places'];group['included']+=row['included'] or 0
                group['notes'][row['document']]=group['notes'].get(row['document'],0)+row['places']
            for _,group in sorted(found.items()):
                alone=name_variants.beside(group['kind'],group['text'])
                # A spaced everyday word (문 하나) needs the name as listed beside it; it is not its own witness.
                beside=plain if group['kind']=='v_spaced' else full
                apart=sum(places for document,places in group['notes'].items() if not beside.get(document,set()).intersection(group['bases'])) if alone else 0
                groups.append(dict(group,notes=len(group['notes']),apart=apart,risk=name_variants.doubt(group['kind'],group['text']) or ('apart' if apart else '')))
        return groups

    def _untick_variants_apart(self, db, job_id, document, rules):
        """When one note has been read: a given name alone (서연은, 칠판을 지우는), and an everyday word that looks
        called or spaced (문제는 하나야, 문 하나를), is taken as the listed person only where a full name of theirs
        stands in the same note. Elsewhere its places start unticked; the user can tick them back."""
        for index,rule in self._variant_rules(rules):
            givens=name_variants.given_names(rule['names'])
            full=self._full_names(db,job_id,index,set(rule['names']),document).get(document,set())
            plain=self._full_names(db,job_id,index,set(rule['names']),document,spaced=False).get(document,set())
            for row in db.execute("SELECT DISTINCT text,reason FROM matches WHERE job=? AND document=? AND rule=? AND reason IN ('v_spaced','v_call','v_given') AND excluded=0 AND hard=0",(job_id,document,index)).fetchall():
                shown=name_variants.key(row['text'] or '')
                if not name_variants.beside(row['reason'],shown): continue
                given=name_variants.given_of(row['reason'],shown)
                if not (plain.intersection((shown.replace(' ',''),)) if row['reason']=='v_spaced' else full.intersection(givens.get(given,()))):
                    db.execute('UPDATE matches SET excluded=1 WHERE job=? AND document=? AND rule=? AND reason=? AND text=? AND hard=0',(job_id,document,index,row['reason'],row['text']))

    def name_variants(self, job_id):
        """Other ways the listed names are written in this preview, one line per variant: how many places, in how
        many notes, how many are ticked, and why a doubtful one starts unticked. Reads only."""
        job=self._job(job_id)
        if job['state'] not in ('preview_ready','preview_partial'): _fail('PREVIEW_NOT_READY')
        with self._db() as db: groups=self._variant_groups(db,job_id,json.loads(job['rules']))
        return {'variants':[{k:g[k] for k in ('kind','text','given','bases','places','notes','included','apart','risk')} for g in groups[:NAME_GROUP_LIMIT]],'total':len(groups)}

    def name_variant_pick(self, job_id, kind, text, include):
        """Tick or untick every place of one variant at once. Places the app protects stay as they are."""
        if kind not in name_variants.REASONS or not isinstance(text,str) or not text or len(text)>64 or not isinstance(include,bool): _fail('REQUEST_INVALID')
        with self.lock:
            job=self._job(job_id)
            if job['state'] not in ('preview_ready','preview_partial'): _fail('PREVIEW_NOT_READY')
            with self._db() as db:
                chosen=[g for g in self._variant_groups(db,job_id,json.loads(job['rules'])) if g['kind']==kind and g['text']==text]
                if not chosen: _fail('MATCH_NOT_FOUND')
                for group in chosen:
                    db.executemany('UPDATE matches SET excluded=? WHERE job=? AND rule=? AND reason=? AND text=? AND hard=0',[(not include,job_id,group['rule'],kind,raw) for raw in group['raws']])
                db.execute('UPDATE jobs SET fingerprint=? WHERE id=?',(self._fingerprint(job_id,db),job_id))
        return {**self.name_variants(job_id),'status':self.status(job_id)}

    def variants_for_paths(self, job_id, rules):
        """(rules for folder and attachment names, a function giving the rules for one note's file name).

        A variant reaches a name outside the body only while the body's choices cover it, so an unticked 하나
        leaves '하나의 방법.md' alone. A folder or attachment belongs to no note: it takes the spaced and called
        variants still ticked somewhere, never a name alone. A note's file name takes the variants ticked in that
        note, and the plain variants of a person whose full name is ticked in it ('도윤_상담.md' holding 박도윤)."""
        if any(r.get('mask_style')=='alias' for r in rules): rules=_alias_rules(rules,json.loads(self._job(job_id)['aliases'] or '{}'))
        chosen=self._variant_rules(rules)
        if not chosen: return rules,lambda document:rules
        general={};notes={}
        with self._db() as db:
            for index,rule in chosen:
                givens=name_variants.given_names(rule['names']);listed=set(rule['names'])
                for row in db.execute("SELECT document,text,COALESCE(reason,'') AS reason FROM matches WHERE job=? AND rule=? AND hard=0 AND excluded=0 GROUP BY document,text,reason",(job_id,index)):
                    text=name_variants.key(row['text'] or '');allow=notes.setdefault(row['document'],{}).setdefault(index,set())
                    if row['reason'] in name_variants.REASONS:
                        if row['reason']=='v_spaced' and text.replace(' ','') not in listed or row['reason']!='v_spaced' and text not in givens: continue
                        allow.add((row['reason'],text))
                        if row['reason']=='v_given': allow.add(('v_call',text))
                        elif not name_variants.beside(row['reason'],text): general.setdefault(index,set()).add((row['reason'],text))
                    elif not row['reason'] and text in listed:
                        parts=name_variants.split(text)
                        if not parts: continue
                        spaced=parts[0]+' '+parts[1]
                        if not name_variants.doubt('v_spaced',spaced) and not name_variants.beside('v_spaced',spaced): allow.add(('v_spaced',spaced))
                        if parts[1] in givens and not name_variants.doubt('v_given',parts[1]): allow.update((('v_given',parts[1]),('v_call',parts[1])))
        def with_allow(allowed):
            return [dict(rule,variant_allow=sorted(map(list,allowed.get(index,())))) if rule.get('variants') and rule.get('pattern_kind')=='name_list' else rule for index,rule in enumerate(rules)]
        shared=with_allow(general)
        def for_note(document):
            own=notes.get(document)
            return with_allow({index:general.get(index,set())|own.get(index,set()) for index,_ in chosen}) if own else shared
        return shared,for_note

    def name_skip(self, action, names=None):
        """Words the user never wants offered as a name again. Kept on this Mac only, beside the previews."""
        if action not in ('add','remove','list'): _fail('REQUEST_INVALID')
        if action=='list':
            if names is not None: _fail('REQUEST_INVALID')
        elif (not isinstance(names,list) or not 1<=len(names)<=200
              or any(not isinstance(n,str) or not n.strip() or len(n)>64 or any(ord(c)<32 for c in n) for n in names)): _fail('REQUEST_INVALID')
        wanted=[unicodedata.normalize('NFC',n.strip()) for n in names or []]
        with self._db() as db:
            have={r[0] for r in db.execute('SELECT text FROM name_skip')}
            if action=='add':
                if len(have|set(wanted))>NAME_SKIP_LIMIT: _fail('NAME_SKIP_LIMIT')
                db.executemany('INSERT OR IGNORE INTO name_skip VALUES(?,?)',[(n,time.time()) for n in wanted])
            elif action=='remove':
                db.executemany('DELETE FROM name_skip WHERE text=?',[(n,) for n in wanted])
            skipped=[r[0] for r in db.execute('SELECT text FROM name_skip ORDER BY text')]
        return {'skipped':skipped}

    @staticmethod
    def _aliases_for(db, names):
        """{name: pseudonym} for these names; a name met for the first time gets the next 학생A, 학생B, … and keeps it."""
        table={r[0]:r[1] for r in db.execute('SELECT name,alias FROM name_alias')}
        fresh=[n for n in names if n not in table]
        if fresh:
            if len(table)+len(fresh)>NAME_ALIAS_LIMIT: _fail('NAME_ALIAS_LIMIT')
            parts=lambda name:[p for p in (name,(name_variants.split(name) or ('',''))[1]) if len(p)>=2 or p==name]
            # A pseudonym someone wrote by hand must not be, or hold, the real name of a person who comes later.
            written=[a for a in table.values() if not _ALIAS_AUTO.fullmatch(a)]
            if written and any(part==alias or len(part)>=2 and part in alias for name in fresh for part in parts(name) for alias in written): _fail('NAME_ALIAS_CLASH')
            # Nor a label already given out: a later person called 학생C while someone is written as 학생C.
            labelled=[p for name in fresh for p in parts(name) if re.fullmatch('['+ALIAS_PREFIX+'A-Z]+',p)]
            if labelled and any(part==alias or len(part)>=2 and part in alias for part in labelled for alias in table.values()): _fail('NAME_ALIAS_CLASH')
            taken=set(table.values());mark=db.execute('SELECT label FROM name_alias_next').fetchone()
            index=max(mark[0] if mark else 0,max((_alias_index(a) for a in taken),default=-1)+1)
            # Only a name (or its given name) written with these very letters could sit inside 학생A.
            near=[n for n in (*table,*fresh) if any(re.fullmatch('['+ALIAS_PREFIX+'A-Z]+',p) for p in parts(n))]
            for name in fresh:
                for _ in range(len(taken)+1000):
                    if not alias_error(alias_label(index),near,taken): break
                    index+=1
                else: _fail('NAME_ALIAS_NO_LABEL')  # a person called 학생, or labels grown past what a name may be
                table[name]=alias_label(index);taken.add(table[name]);index+=1
                db.execute('INSERT INTO name_alias VALUES(?,?,?)',(name,table[name],time.time()))
            db.execute('INSERT INTO name_alias_next VALUES(1,?) ON CONFLICT(id) DO UPDATE SET label=excluded.label',(index,))
        return {n:table[n] for n in names}

    def name_alias(self, action, name=None, alias=None):
        """가명 대응표: list it, write one person's pseudonym anew, forget one person, or empty it.

        A preview already made keeps the pseudonyms it was made with; a change shows in the next preview."""
        text=lambda v:isinstance(v,str) and v.strip() and len(v.encode())<=1024 and '\x00' not in v
        if (action not in ('list','set','remove','clear') or (name is not None)!=(action in ('set','remove')) or (alias is not None)!=(action=='set')
                or name is not None and not text(name) or alias is not None and not isinstance(alias,str)): _fail('REQUEST_INVALID')
        with self.lock,self._db() as db:
            if action=='clear': db.execute('DELETE FROM name_alias'); db.execute('DELETE FROM name_alias_next')
            elif action in ('set','remove'):
                key=_alias_key(name)
                table={r[0]:r[1] for r in db.execute('SELECT name,alias FROM name_alias')}
                if key not in table: _fail('NAME_ALIAS_NOT_FOUND')
                if action=='remove': db.execute('DELETE FROM name_alias WHERE name=?',(key,))
                else:
                    wanted=unicodedata.normalize('NFC',alias.strip())
                    error=alias_error(wanted,table,{a for n,a in table.items() if n!=key})
                    if error: _fail(error)
                    db.execute('UPDATE name_alias SET alias=? WHERE name=?',(wanted,key))
            rows=db.execute('SELECT name,alias FROM name_alias ORDER BY added,rowid LIMIT ?',(NAME_ALIAS_LIMIT,)).fetchall()
            total=db.execute('SELECT COUNT(*) FROM name_alias').fetchone()[0]
        return {'aliases':[{'name':r[0],'alias':r[1]} for r in rows],'total':total}

    def dispatch(self, operation, body):
        if not isinstance(body,dict): _fail('REQUEST_INVALID')
        methods={'open':self.open,'documents':self.documents,'discard':self.discard,'preview':self.preview,'status':self.status,
                 'matches':self.matches,'exclude':self.exclude,'apply':self.apply,'cancel':self.cancel,'resume':self.resume,
                 'rules-list':self.rules_list,'rules-save':self.rules_save,'rules-load':self.rules_load,
                 'jobs':self.jobs,'artifacts':self.artifacts,'saved-documents':self.saved_documents,
                 'view-save':self.view_save,'view-load':self.view_load,
                 'name-groups':self.name_groups,'name-skip':self.name_skip,
                 'name-variants':self.name_variants,'name-variant-pick':self.name_variant_pick,'name-alias':self.name_alias}
        if operation not in methods: _fail('OPERATION_INVALID')
        try: return methods[operation](**body)
        except TypeError: _fail('REQUEST_INVALID')
