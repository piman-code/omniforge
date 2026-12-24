"""Bounded offline Markdown text edits. Originals are never written.

Scopes and preview text exist only in process memory for one hour. The browser
receives opaque IDs and literal snippets, never permission to supply write text
or offsets. Pattern matches are candidates, not proof of complete redaction.
"""
from __future__ import annotations

import argparse
from collections import OrderedDict
from contextlib import contextmanager
import hashlib
from html.parser import HTMLParser
import json
import io
import os
from pathlib import Path
import re
import stat
import sys
import threading
import time
from urllib.parse import unquote, urlsplit
import uuid
import zipfile

from .paths import directory_path
from . import secret_patterns

MAX_DOCUMENTS = 200
MAX_ENTRIES = 5000
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 8 * 1024 * 1024
MAX_MATCHES = 500
MAX_RULES = 20
MAX_CONFLICTS = 1000
MAX_RECHECK_MATCHES = 500
MAX_ASSETS = 200
MAX_ASSET_BYTES = 32 * 1024 * 1024
MAX_ASSET_TOTAL = 64 * 1024 * 1024
TTL = 3600
OUTPUT_NAME = '개인정보 처리 결과'
SCHEMA = 'omniforge.markdown-edit.v1'
_PHONE_SEP = r'\\?[- .]'
# Area codes, 070 internet phones and 050x safe numbers. Unlike a mobile number these need their
# separators, so an order number or a date is never read as one.
_AREA = r'0(?:2|3[1-3]|4[1-4]|5[1-5]|6[1-4]|70|50[2-8]|80)'
_PHONES = re.compile(
    # Converted DOCX/HTML text escapes separators for Markdown (010\-1234\-5678).
    r'(?<![0-9])01[016789](?:' + _PHONE_SEP + r')?[0-9]{3,4}(?:' + _PHONE_SEP + r')?[0-9]{4}(?![0-9])'
    r'|(?<![0-9A-Za-z_.\-])(?:\(' + _AREA + r'\)[ \t]?|' + _AREA + r'(?:\)[ \t]?|' + _PHONE_SEP + r'))'
    r'[0-9]{3,4}' + _PHONE_SEP + r'[0-9]{4}(?![0-9])(?!\\?-[0-9])'
    # +82 10-1234-5678, +82-2-123-4567, +82 (0)10 1234 5678
    r'|(?<![0-9A-Za-z+])\+82(?:' + _PHONE_SEP + r')?(?:\(0\))?(?:' + _PHONE_SEP + r')?(?:1[016789]|2|3[1-3]|4[1-4]|5[1-5]|6[1-4]|70)'
    + _PHONE_SEP + r'[0-9]{3,4}' + _PHONE_SEP + r'[0-9]{4}(?![0-9])')
# 1588-1234 has the shape of a span of years (1592-1598), so it counts only after a contact word on its line.
_SERVICE = re.compile(r'(?<![0-9A-Za-z_.\-])1[5-8][0-9]{2}\\?-[0-9]{4}(?![0-9])(?!\\?-[0-9])')
_SERVICE_CUE = re.compile(r'(?:전화|연락처|문의|상담|고객[ \t]?센터|콜[ \t]?센터|대표[ \t]?번호|[☎☏✆]|(?i:tel|phone|call))[^\n가-힣A-Za-z0-9]{0,8}$')


# A landline written with dots or spaces (031.123.4567, 02 1234 5678) has the shape of a version, a sum or a
# count, so it needs the same contact word; one after a document-number label is that document's number.
_CONTACT_CUE = re.compile(r'(?:전화|연락처|문의|상담|팩스|[☎☏✆]|(?i:tel|phone|fax|call)|(?<![A-Za-z])[TF])[^\n가-힣A-Za-z0-9]{0,8}$')
_NUMBER_LABEL = re.compile(r'(?:(?:문서|접수|시행|등록|관리|일련|주문|승인|발급|허가)[ \t]?번호[ \t:：]*|제[ \t]?)$')
_LOOSE = re.compile(r'[0-9)][. ][0-9]')


class _PhonePattern:
    """finditer over mobile, landline, +82 and cued service numbers; yields ordinary match objects in order."""
    @staticmethod
    def finditer(text):
        def before(match):
            return text[max(0, match.start()-40):match.start()].rsplit('\n', 1)[-1]
        found = []
        for match in _PHONES.finditer(text):
            value = match[0].replace('\\', '')
            if value[:1] in '0(' and not value.startswith('01'):
                lead = before(match)
                if _NUMBER_LABEL.search(lead) or _LOOSE.search(value.replace(') ', ')')) and not _CONTACT_CUE.search(lead):
                    continue
            found.append(match)
        found.extend(match for match in _SERVICE.finditer(text) if _SERVICE_CUE.search(before(match)))
        found.sort(key=lambda m: m.start())
        end = -1
        for match in found:
            if match.start() >= end:
                end = match.end(); yield match


PATTERNS = {
    'phone': _PhonePattern,
    # YYMMDD front half; digits glued to a file or path identifier (direct-1782755249354-1.md,
    # item_900101…) are not resident numbers.
    'rrn': re.compile(r'(?<![0-9A-Za-z_])(?<![A-Za-z]-)[0-9]{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01])'
                      r'(?:\\?[- ])?[1-8][0-9]{6}(?![0-9])(?!\\?-[0-9A-Za-z])'),
    'card': re.compile(r'(?<![0-9])(?:[0-9](?:\\?[ -])?){12,18}[0-9](?![0-9])'),
}
ASSET_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.pdf', '.txt', '.csv', '.mp3', '.mp4'}


class PrivacyError(ValueError):
    pass


def fail(code):
    raise PrivacyError('MD_' + code)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def relative(value):
    if (not isinstance(value, str) or not value or len(value) > 1024 or '\\' in value
            or any(ord(c) < 32 or ord(c) == 127 for c in value)
            or Path(value).is_absolute() or any(x in ('', '.', '..') or x.startswith('.') for x in value.split('/'))):
        fail('PATH_INVALID')
    return value


def directory_fd(path, create=False):
    """Open every absolute component without following ancestor symlinks."""
    path = directory_path(path)
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    prefix = Path('/')
    try:
        for part in path.parts[1:]:
            if create:
                try: os.mkdir(part, mode=0o700, dir_fd=fd)
                except FileExistsError: pass
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            if sys.platform == 'darwin':
                # Keep descriptor ownership while giving macOS the selected
                # absolute directory identity instead of a relative openat.
                expected = os.stat(part, dir_fd=fd, follow_symlinks=False)
                prefix = prefix / part
                # The no-follow stat through the held parent rejects a symlink
                # here; the identity match rejects an ancestor swap that
                # redirects the absolute open. Re-listing every ancestor at
                # every step was O(depth^2), so the whole chain is checked once
                # after the last open instead.
                if not stat.S_ISDIR(expected.st_mode): fail('PATH_INVALID')
                child = os.open(str(prefix), flags)
                try:
                    actual = os.fstat(child)
                    after = os.stat(part, dir_fd=fd, follow_symlinks=False)
                    if not stat.S_ISDIR(after.st_mode) or (expected.st_dev, expected.st_ino) != (actual.st_dev, actual.st_ino) or (after.st_dev, after.st_ino) != (actual.st_dev, actual.st_ino): fail('SOURCE_CHANGED')
                except BaseException:
                    os.close(child); raise
            else:
                child = os.open(part, flags, dir_fd=fd)
            os.close(fd); fd = child
        if sys.platform == 'darwin' and any(x.is_symlink() for x in (prefix, *prefix.parents)): fail('SOURCE_CHANGED')
        return fd
    except BaseException:
        os.close(fd); raise


def write_file(root_fd, name, data):
    parts = relative(name).split('/')
    fd = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            try: os.mkdir(part, mode=0o700, dir_fd=fd)
            except FileExistsError: pass
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd); fd = child
        out = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        with os.fdopen(out, 'wb') as handle:
            handle.write(data); handle.flush(); os.fsync(handle.fileno())
    finally: os.close(fd)


@contextmanager
def held_directory(path):
    """One verified directory_fd shared by many reads below the same root."""
    fd = directory_fd(path)
    try: yield fd
    finally: os.close(fd)


def read_file(root, name, limit):
    """Walk directory descriptors so link substitution cannot escape root.

    root may be a directory fd from held_directory(); it is borrowed, not closed.
    """
    parts = relative(name).split('/')
    held = type(root) is int
    if not held: directory_path(root)
    descriptors = []
    try:
        fd = os.dup(root) if held else directory_fd(root)
        descriptors.append(fd)
        for part in parts[:-1]:
            fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            descriptors.append(fd)
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        descriptors.append(fd)
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode): fail('FILE_INVALID')
        if before.st_size > limit: fail('FILE_LIMIT')
        chunks = []; size = 0
        while True:
            data = os.read(fd, min(65536, limit + 1 - size))
            if not data: break
            chunks.append(data); size += len(data)
            if size > limit: fail('FILE_LIMIT')
        after = os.fstat(fd)
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns): fail('SOURCE_CHANGED')
        return b''.join(chunks)
    finally:
        for fd in reversed(descriptors): os.close(fd)


def _text(data):
    try: text = data.decode('utf-8')
    except UnicodeError: fail('UTF8_REQUIRED')
    # Converted notes keep stray NUL characters in table cells: ordinary text here, not a failure.
    return text


def _ids(values, allowed):
    if (not isinstance(values, list) or not values or len(values) > MAX_MATCHES
            or any(not isinstance(x, str) for x in values) or len(set(values)) != len(values)
            or not set(values) <= set(allowed)):
        fail('MATCH_SELECTION_INVALID')
    return set(values)


def _rule(options):
    if not isinstance(options, dict) or set(options) - {'query', 'operation', 'replacement', 'mask_style', 'kind'}:
        fail('OPTIONS_INVALID')
    rule = dict(query='', operation='find', replacement='', mask_style='first', kind='literal')
    rule.update(options)
    if any(not isinstance(v, str) for v in rule.values()): fail('OPTIONS_INVALID')
    if rule['kind']=='secret':rule['mask_style']='all'
    if rule['operation'] not in ('find', 'replace', 'delete', 'mask') or rule['mask_style'] not in (('all',) if rule['kind']=='secret' else ('first','last')):
        fail('OPTIONS_INVALID')
    if rule['kind'] not in ('literal','secret', *PATTERNS): fail('OPTIONS_INVALID')
    if len(rule['query']) > 256 or len(rule['replacement']) > 256: fail('OPTIONS_LIMIT')
    if any('\x00' in v for v in rule.values()): fail('OPTIONS_INVALID')
    if rule['kind'] == 'literal' and not rule['query']: fail('QUERY_REQUIRED')
    if rule['kind'] != 'literal' and rule['operation'] not in ('find', 'mask'): fail('PATTERN_MASK_ONLY')
    return rule


def _replacement(value, rule):
    op = rule['operation']
    if op == 'find': return value
    if op == 'replace': return rule['replacement']
    if op == 'delete': return ''
    if rule['kind'] == 'literal':
        # Exact specified strings, not inferred person names. Mask at least one.
        keep = min(1 if rule['mask_style'] == 'first' else max(0, len(value)-1), max(0, len(value)-1))
        return value[:keep] + '*' * (len(value)-keep)
    if rule['kind']=='secret':return secret_patterns.MASK
    keep = {'phone':3, 'rrn':6, 'card':4}[rule['kind']]
    count = 0; result = []
    for char in value:
        if char.isascii() and char.isdigit():
            count += 1; result.append(char if count <= keep else '*')
        else: result.append(char)
    return ''.join(result)


def _rules(options, rules):
    if rules is None: return [_rule(options)]
    if options is not None: fail('OPTIONS_INVALID')
    if not isinstance(rules,list) or not 1 <= len(rules) <= MAX_RULES: fail('RULE_LIMIT')
    values=[_rule(r) for r in rules]
    if any(r['operation']=='find' for r in values): fail('BATCH_FIND_ONLY')
    if len({json.dumps(r,sort_keys=True) for r in values}) != len(values): fail('RULE_DUPLICATE')
    return values


def _occurrences(text, rule):
    if rule['kind']=='secret':
        yield from secret_patterns.finditer(text);return
    pattern=re.compile(re.escape(rule['query'])) if rule['kind']=='literal' else PATTERNS[rule['kind']]
    for match in pattern.finditer(text):
        if rule['kind']!='card' or _luhn(match[0]): yield match


def _overlapping(a, b):
    return a['document_id']==b['document_id'] and a['start']<b['end'] and b['start']<a['end']


def _luhn(value):
    digits = [int(x) for x in value if x.isdigit()]
    total = 0
    for i, x in enumerate(reversed(digits)):
        x = x*2 if i % 2 else x
        total += x-9 if x>9 else x
    return 13 <= len(digits) <= 19 and len(set(digits)) > 1 and total % 10 == 0


def references(text):
    """Collect image and attachment destinations; never fetch remote resources."""
    from markdown_it import MarkdownIt
    values = []
    class Assets(HTMLParser):
        def handle_starttag(self, tag, attrs):
            for name, value in attrs:
                if (tag == 'img' and name == 'src') or (tag == 'a' and name == 'href'):
                    values.append(value)
    for token in MarkdownIt().parse(text):
        for child in token.children or []:
            if child.type == 'image': values.append(child.attrGet('src'))
            if child.type == 'link_open': values.append(child.attrGet('href'))
            if child.type == 'html_inline':
                parser=Assets(); parser.feed(child.content)
        if token.type == 'html_block':
            parser=Assets(); parser.feed(token.content)
    return sorted(set(v for v in values if isinstance(v, str) and v))


class Workspace:
    def __init__(self, forbidden_outputs=()):
        self.lock = threading.RLock()
        self.scopes = OrderedDict()
        self.previews = OrderedDict()
        self.exports = OrderedDict()
        self.forbidden_outputs = [Path(p).resolve() for p in forbidden_outputs]
        self.stopped = threading.Event()
        self.cleaner = threading.Thread(target=self._expire, name='markdown-preview-expiry', daemon=True)
        self.cleaner.start()

    def _prune(self):
        with self.lock:
            for mapping in (self.previews,self.scopes,self.exports):
                for key in list(mapping):
                    if time.monotonic()-mapping[key]['created']>TTL: del mapping[key]

    def _expire(self):
        while not self.stopped.wait(30): self._prune()

    def close(self):
        self.stopped.set()
        self.cleaner.join(timeout=2)
        with self.lock:
            self.previews.clear(); self.scopes.clear(); self.exports.clear()

    def _get(self, mapping, key):
        if not isinstance(key, str) or key not in mapping: fail('PREVIEW_EXPIRED')
        value = mapping[key]
        if time.monotonic() - value['created'] > TTL:
            del mapping[key]; fail('PREVIEW_EXPIRED')
        return value

    def open(self, input_root, recursive=False):
        with self.lock:
            if not isinstance(recursive, bool): fail('OPTIONS_INVALID')
            root = directory_path(input_root)
            if not root.is_dir(): fail('INPUT_NOT_FOUND')
            docs = []; count = 0
            for folder, dirs, files in os.walk(root, followlinks=False):
                count += len(dirs) + len(files)
                if count > MAX_ENTRIES: fail('CATALOG_LIMIT')
                dirs[:] = sorted(d for d in dirs if recursive and not d.startswith('.') and d != OUTPUT_NAME and not (Path(folder)/d).is_symlink())
                for name in sorted(files):
                    path = Path(folder)/name
                    if name.startswith('.') or path.suffix.lower() != '.md' or path.is_symlink() or not path.is_file(): continue
                    rel = relative(path.relative_to(root).as_posix())
                    docs.append({'id':digest(rel.encode())[:32], 'name':rel, 'bytes':path.stat().st_size})
                    if len(docs) > MAX_DOCUMENTS: fail('DOCUMENT_LIMIT')
            key = uuid.uuid4().hex
            info = root.stat()
            self.scopes[key] = {'id':key, 'root':root, 'identity':(info.st_dev,info.st_ino), 'documents':docs, 'created':time.monotonic()}
            while len(self.scopes) > 8: self.scopes.popitem(last=False)
            return {'id':key, 'documents':docs, 'input_root':str(root), 'recursive':recursive, 'default_output':str(root/OUTPUT_NAME)}

    def open_selected(self, input_root, names, *, default_output, validator, asset_hashes=None, document_hashes=None):
        """Server-owned verified derivative; paths/names never accepted by its API."""
        with self.lock:
            validator()
            public = self.open(input_root)
            scope = self.scopes[public['id']]
            docs = {d['name']: d for d in scope['documents']}
            if not isinstance(names, list) or not names or any(n not in docs for n in names): fail('DOCUMENT_SELECTION_INVALID')
            scope['documents'] = [docs[n] for n in dict.fromkeys(names)]
            scope['validator'] = validator
            scope['asset_hashes'] = dict(asset_hashes or {})
            scope['document_hashes'] = dict(document_hashes or {})
            scope['default_output'] = str(directory_path(default_output))
            return {**public, 'documents': scope['documents'], 'default_output': scope['default_output'], 'managed_result': True}

    def _root(self, scope):
        if scope.get('validator'): scope['validator']()
        root = directory_path(scope['root'])
        s = root.stat()
        if (s.st_dev, s.st_ino) != scope['identity']: fail('SOURCE_CHANGED')
        return root

    def search(self, scope_id, document_ids, options=None, *, rules=None):
        with self.lock:
            scope = self._get(self.scopes, scope_id); root = self._root(scope)
            docs = {x['id']:x for x in scope['documents']}
            selected = _ids(document_ids, docs); rule_list = _rules(options,rules)
            multiple = rules is not None; rule = rule_list[0]
            secret_enabled=any(r['kind']=='secret' for r in rule_list)
            secret_ranges={}
            matches = []; sources = {}; total = 0; asset_count = 0
            for key in sorted(selected):
                doc = docs[key]; raw = read_file(root, doc['name'], MAX_FILE_BYTES)
                expected=scope.get('document_hashes',{}).get(doc['name'])
                if expected is not None and digest(raw)!=expected: fail('SOURCE_CHANGED')
                total += len(raw)
                if total > MAX_TOTAL_BYTES: fail('TOTAL_LIMIT')
                text = _text(raw)
                refs = references(text)
                asset_count += len(refs)
                if secret_enabled:secret_ranges[key]=list(secret_patterns.finditer(text))
                sources[key] = dict(name=doc['name'], sha256=digest(raw), text=text, references=refs)
                for ri, current in enumerate(rule_list):
                    for m in _occurrences(text,current):
                        if secret_enabled and current['kind']!='secret' and any(m.start()<q.end() and m.end()>q.start() for q in secret_ranges[key]):continue
                        if len(matches) >= MAX_MATCHES: fail('MATCH_LIMIT')
                        start, end = m.span(); replacement = _replacement(m[0],current)
                        left = max(0,start-60,text.rfind('\n',0,start)+1)
                        line_end=text.find('\n',end)
                        right = min(len(text),end+60,line_end if line_end>=0 else len(text))
                        identity=f'{key}:{start}:{end}:{sources[key]["sha256"]}'
                        if multiple: identity+=f':{ri}:'+json.dumps(current,sort_keys=True,ensure_ascii=False)
                        match_id = digest(identity.encode())[:32]
                        matches.append({'id':match_id,'document_id':key,'name':doc['name'], 'start':start,'end':end,
                                        'rule_id':f'r{ri+1}','operation':current['operation'],'kind':current['kind'],
                                        'line':text.count('\n',0,start)+1,'prefix':text[left:start], 'text':m[0],
                                        'suffix':text[end:right], 'replacement':replacement,
                                        'before':text[left:right], 'after':text[left:start]+replacement+text[end:right],
                                        'clipped_before':left>0, 'clipped_after':right<len(text)})
            matches.sort(key=lambda m:(m['document_id'],m['start'],m['end'],m['rule_id']))
            conflicts=[]
            for i, a in enumerate(matches):
                for b in matches[i+1:]:
                    if _overlapping(a,b):
                        if len(conflicts)>=MAX_CONFLICTS: fail('CONFLICT_LIMIT')
                        conflicts.append([a['id'],b['id']])
            # Never show a clipped fragment of another match as unchanged context.
            # Keep contexts bounded instead of expanding through a long match.
            for match in matches:
                text = sources[match['document_id']]['text']
                left = match['start'] - len(match['prefix'])
                right = match['end'] + len(match['suffix'])
                for other in matches:
                    if other['document_id'] != match['document_id']: continue
                    if other['start'] < left < other['end']: left = min(match['start'],other['end'])
                    if other['start'] < right < other['end']: right = max(match['end'],other['start'])
                match.update(prefix=text[left:match['start']], suffix=text[match['end']:right],
                             before=text[left:right], after=text[left:match['start']]+match['replacement']+text[match['end']:right],
                             clipped_before=left>0, clipped_after=right<len(text))
            fingerprint = digest(json.dumps({'sources':{k:v['sha256'] for k,v in sources.items()},**({'rules':rule_list} if multiple else {'rule':rule})},sort_keys=True,ensure_ascii=False).encode())
            value = {'id':uuid.uuid4().hex,'created':time.monotonic(),'scope':scope,'sources':sources,'rule':rule,
                     'matches':matches,'fingerprint':fingerprint,'asset_count':asset_count,'rules':rule_list,'multiple':multiple}
            self.previews[value['id']] = value
            # At most 2 * 8 MiB decoded text; older drafts expire without disk logs.
            while len(self.previews)>2: self.previews.popitem(last=False)
            public_matches=matches
            if secret_enabled:
                public_matches=[]
                for match in matches:
                    copy=dict(match);text=sources[match['document_id']]['text'];ranges=secret_ranges[match['document_id']]
                    a,b=match['start'],match['end'];left=a-len(match['prefix']);right=b+len(match['suffix'])
                    prefix=secret_patterns.redact_slice(text,left,a,ranges);middle=secret_patterns.redact_slice(text,a,b,ranges);suffix=secret_patterns.redact_slice(text,b,right,ranges)
                    copy.update(text=middle,prefix=prefix,suffix=suffix,before=prefix+middle+suffix,after=prefix+copy['replacement']+suffix,
                        snippet_match_offset=len(prefix),snippet_match_length=len(middle),after_snippet_match_length=len(copy['replacement']))
                    if match['kind']=='secret':copy['replacement']=secret_patterns.MASK;copy['after']=prefix+secret_patterns.MASK+suffix;copy['after_snippet_match_length']=len(secret_patterns.MASK)
                    public_matches.append(copy)
            return {k:value[k] for k in ('id','fingerprint','asset_count')} | {'matches':public_matches,
                'documents':len(sources), 'candidate_only':any(r['kind']!='literal' for r in rule_list),
                'operation':'batch' if multiple else rule['operation'], 'conflicts':conflicts,
                'rules':[dict(id=f'r{i+1}',**r) for i,r in enumerate(rule_list)],
                'warnings':['본문 텍스트만 처리합니다. 이미지·첨부·파일명은 가리지 않습니다.',
                            'Markdown 소스에서 정확히 일치하는 부분을 찾습니다. 링크·서식 안의 일치도 확인하세요.']}

    def save(self, preview_id, match_ids, output_root='', include_assets=False):
        with self.lock:
            value = self._get(self.previews, preview_id)
            if value['rule']['operation']=='find': fail('FIND_ONLY')
            if not isinstance(include_assets,bool): fail('OPTIONS_INVALID')
            matches = {m['id']:m for m in value['matches']}; selected = _ids(match_ids,matches)
            edits_selected=[matches[k] for k in selected]
            if any(_overlapping(a,b) for i,a in enumerate(edits_selected) for b in edits_selected[i+1:]): fail('RULE_CONFLICT')
            root = self._root(value['scope']); files = {}; manifest_docs = []; assets = {}; total_assets = 0
            # Revalidate all searched documents, not only changed ones.
            for source in value['sources'].values():
                if digest(read_file(root,source['name'],MAX_FILE_BYTES)) != source['sha256']: fail('SOURCE_CHANGED')
            for key, source in value['sources'].items():
                edits = sorted((matches[i] for i in selected if matches[i]['document_id']==key),key=lambda m:m['start'])
                if not edits: continue
                text = source['text']; previous = 0; chunks = []
                for m in edits:
                    if m['start']<previous or text[m['start']:m['end']]!=m['text']: fail('MATCH_SELECTION_INVALID')
                    chunks.extend((text[previous:m['start']],m['replacement'])); previous=m['end']
                chunks.append(text[previous:]); content=''.join(chunks).encode('utf-8')
                if len(content)>MAX_FILE_BYTES or sum(len(d) for d in files.values())+len(content)>MAX_TOTAL_BYTES: fail('OUTPUT_LIMIT')
                files[source['name']] = content
                manifest_docs.append({'id':key,'file':source['name'],'source_sha256':source['sha256'],
                                      'result_sha256':digest(content),'replacements':len(edits)})
                if include_assets:
                    for ref in references(content.decode('utf-8')):
                        url=urlsplit(ref)
                        if url.scheme or url.netloc or not url.path: continue  # never request external resources
                        try:
                            name=relative((Path(source['name']).parent/unquote(url.path)).as_posix())
                            if not value['scope'].get('validator') and Path(name).suffix.lower() not in ASSET_EXTENSIONS: fail('ASSET_TYPE_UNSUPPORTED')
                            if name in assets: continue
                            data=read_file(root,name,MAX_ASSET_BYTES)
                            expected=value['scope'].get('asset_hashes',{}).get(name)
                            if value['scope'].get('validator') and (expected is None or digest(data)!=expected): fail('ASSET_CHANGED')
                            total_assets+=len(data)
                            if len(assets)>=MAX_ASSETS or total_assets>MAX_ASSET_TOTAL: fail('ASSET_LIMIT')
                            assets[name]=data
                        except (OSError,ValueError): fail('ASSET_UNAVAILABLE')
            if include_assets and value['scope'].get('validator'):
                for name,expected in value['scope'].get('asset_hashes',{}).items():
                    if name in assets: continue
                    data=read_file(root,name,MAX_ASSET_BYTES)
                    if digest(data)!=expected: fail('ASSET_CHANGED')
                    total_assets+=len(data)
                    if len(assets)>=MAX_ASSETS or total_assets>MAX_ASSET_TOTAL: fail('ASSET_LIMIT')
                    assets[name]=data
            if not isinstance(output_root,str): fail('OUTPUT_INVALID')
            dest=directory_path(output_root or value['scope'].get('default_output',str(root/OUTPUT_NAME)))
            from .paths import _overlap
            if any(_overlap(dest,p) for p in self.forbidden_outputs): fail('OUTPUT_OVERLAP')
            # Output may be an input descendant: only fresh uniquely owned child
            # is written, and the default subtree is excluded from future scans.
            if dest.exists() and not dest.is_dir(): fail('OUTPUT_INVALID')
            if root==dest or root.is_relative_to(dest): fail('OUTPUT_OVERLAP')
            if (set(files)&set(assets)) or {'PROCESSING.json','RECHECK.json','처리 안내.md'} & (set(files)|set(assets)): fail('OUTPUT_NAME_COLLISION')
            manifest={'schema':'omniforge.markdown-edit.v2' if value['multiple'] else SCHEMA,
                      'operation':'batch' if value['multiple'] else value['rule']['operation'],
                      'kind':'mixed' if value['multiple'] else value['rule']['kind'],
                      'selected_documents':len(value['sources']),'changed_documents':len(files),'replacements':len(selected),
                      'source_fingerprint':value['fingerprint'],'documents':manifest_docs,
                      'rules':[{'id':f'r{i+1}','operation':r['operation'],'kind':r['kind']} for i,r in enumerate(value['rules'])],
                      'recheck_file':'RECHECK.json',
                      'assets_copied':len(assets),'asset_privacy_processed':False,'images_ocr_processed':False,
                      'assets':{name:digest(data) for name,data in assets.items()}}
            files.update(assets)
            files['PROCESSING.json']=(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n').encode()
            files['처리 안내.md']=('# 내용 정리 사본\n\n선택한 본문 일치만 처리했습니다. 원본은 변경하지 않았습니다.\n'
                                  '개인정보 완전 제거를 보장하지 않습니다. 파일명·이미지·첨부 속 내용은 처리하지 않았습니다.\n'
                                  +('참조된 지원 첨부를 원래 상대 경로에 복사했습니다. 외부 링크는 가져오지 않았습니다.\n' if include_assets else
                                    'Markdown만 저장했습니다. 이미지·첨부를 복사하지 않아 사본의 일부 링크가 열리지 않을 수 있습니다.\n')+
                                  '\n[처리 목록](PROCESSING.json) · [저장된 본문 재검사](RECHECK.json)\n'
                                  +('재검사는 저장된 본문에서 지정 문구·번호와 지원하는 토큰·API키 후보를 확인합니다. 0건이어도 완전한 익명화를 보장하지 않습니다.\n' if any(r['kind']=='secret' for r in value['rules']) else
                                    '재검사는 저장된 본문에서 지정 문구와 번호 후보만 확인합니다. 0건이어도 완전한 익명화를 보장하지 않습니다.\n')).encode()
            counts={'selected_documents':len(value['sources']),'saved_documents':len(manifest_docs),
                    'not_saved_documents':len(value['sources'])-len(manifest_docs),
                    'not_selected_documents':len(value['scope']['documents'])-len(value['sources'])}
            dest_fd=directory_fd(dest,create=True)
            target_fd=None
            try:
                for n in range(1,10001):
                    target=dest/f'run-{n:03}'
                    try: os.mkdir(target.name,mode=0o700,dir_fd=dest_fd); break
                    except FileExistsError: continue
                else: fail('OUTPUT_COLLISION_LIMIT')
                target_fd=os.open(target.name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=dest_fd)
                # Failed partial output is preserved, never returned as success.
                for name,data in files.items(): write_file(target_fd,name,data)
                check_fd=directory_fd(target)
                try:
                    a,b=os.fstat(check_fd),os.fstat(target_fd)
                    if (a.st_dev,a.st_ino)!=(b.st_dev,b.st_ino): fail('OUTPUT_CHANGED')
                finally: os.close(check_fd)
                # Re-read the bytes just saved; never count a failed check as zero.
                try: check=self._recheck_saved(target,manifest_docs,value['rules'],counts)
                except (OSError,ValueError):
                    check=dict(schema='omniforge.markdown-recheck.v1',state='failed',total=None,
                               error='MD_RECHECK_FAILED',checked_documents=0,findings=[],**counts)
                files['RECHECK.json']=(json.dumps(check,ensure_ascii=False,indent=2)+'\n').encode()
                write_file(target_fd,'RECHECK.json',files['RECHECK.json'])
            finally:
                if target_fd is not None: os.close(target_fd)
                os.close(dest_fd)
            key=uuid.uuid4().hex
            self.exports[key]={'created':time.monotonic(),'path':target,'files':{n:digest(d) for n,d in files.items()},
                               'documents':manifest_docs,'rules':value['rules'],'counts':counts}
            while len(self.exports)>20: self.exports.popitem(last=False)
            return {'id':key,'path':str(target),'changed_documents':len(manifest_docs),'replacements':len(selected),
                    'assets_copied':len(assets),'files':list(files),'schema':manifest['schema'],'recheck':check}

    def _recheck_saved(self, target, documents, rules, counts):
        checks=[(f'r{i+1}',r) for i,r in enumerate(rules) if r['kind']=='literal']
        checks += [('',{'kind':kind}) for kind in PATTERNS]
        if any(r['kind']=='secret' for r in rules):checks.append(('',{'kind':'secret'}))
        found={}; checked=0
        def result(state):
            return dict(schema='omniforge.markdown-recheck.v1',state=state,scope='saved_markdown_only',
                        total=len(found) if state=='completed' else None,findings=list(found.values()),
                        checked_documents=checked,limit=MAX_RECHECK_MATCHES,**counts)
        for doc in documents:
            raw=read_file(target,doc['file'],MAX_FILE_BYTES)
            if digest(raw)!=doc['result_sha256']:fail('OUTPUT_CHANGED')
            text=_text(raw);checked+=1
            for rid,rule in checks:
                for match in _occurrences(text,rule):
                    key=(doc['id'],*match.span())
                    if key not in found:
                        if len(found)>=MAX_RECHECK_MATCHES:return result('limit_reached')
                        found[key]={'document_id':doc['id'],'file':doc['file'],'line':text.count('\n',0,match.start())+1,
                                    'start':match.start(),'end':match.end(),'kinds':[],'rule_ids':[]}
                    hit=found[key]
                    if rule['kind'] not in hit['kinds']:hit['kinds'].append(rule['kind'])
                    if rid and rid not in hit['rule_ids']:hit['rule_ids'].append(rid)
        return result('completed')

    def recheck(self, export_id):
        with self.lock:
            value=self._get(self.exports,export_id)
            for name,sha in value['files'].items():
                if digest(read_file(value['path'],name,MAX_ASSET_BYTES))!=sha:fail('OUTPUT_CHANGED')
            return self._recheck_saved(value['path'],value['documents'],value['rules'],value['counts'])

    def download(self, export_id):
        with self.lock:
            value=self._get(self.exports,export_id)
            output=io.BytesIO()
            with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as archive:
                for name,sha in value['files'].items():
                    data=read_file(value['path'],name,MAX_ASSET_BYTES)
                    if digest(data)!=sha: fail('OUTPUT_CHANGED')
                    archive.writestr(name,data)
            return output.getvalue()


def main():
    parser=argparse.ArgumentParser(description='Offline Markdown exact text edits; preview first, save separate copies.')
    parser.add_argument('--input',required=True); parser.add_argument('--recursive',action='store_true')
    parser.add_argument('--file',action='append',required=True,help='Selected relative .md name; repeat for multiple documents')
    parser.add_argument('--query',default=''); parser.add_argument('--operation',choices=['find','replace','delete','mask'],default='find')
    parser.add_argument('--kind',choices=['literal','phone','rrn','card','secret'],default='literal')
    parser.add_argument('--replacement',default=''); parser.add_argument('--mask-style',choices=['first','last'],default='first')
    parser.add_argument('--save-fingerprint',help='Exact fingerprint from a prior preview; no implicit save')
    parser.add_argument('--match',action='append',help='Selected match IDs from preview; required for saving')
    parser.add_argument('--output',default=''); parser.add_argument('--include-assets',action='store_true')
    parser.add_argument('--rules-file',help='Explicit UTF-8 JSON list of up to 20 edit rules; replaces single-rule options')
    args=parser.parse_args(); ws=Workspace()
    try:
        scope=ws.open(args.input,args.recursive)
        docs={d['name']:d['id'] for d in scope['documents']}
        if any(name not in docs for name in args.file): fail('DOCUMENT_NOT_SELECTED')
        options={k:getattr(args,k) for k in ['query','operation','kind','replacement','mask_style']}
        if args.rules_file:
            if options!=dict(query='',operation='find',kind='literal',replacement='',mask_style='first'):fail('OPTIONS_INVALID')
            rule_file=Path(args.rules_file).absolute()
            try: rules=json.loads(read_file(rule_file.parent,rule_file.name,32*1024).decode('utf-8'))
            except (UnicodeError,json.JSONDecodeError):fail('OPTIONS_INVALID')
            result=ws.search(scope['id'],[docs[n] for n in args.file],rules=rules)
        else:result=ws.search(scope['id'],[docs[n] for n in args.file],options)
        if args.save_fingerprint:
            if result['fingerprint']!=args.save_fingerprint: fail('SOURCE_CHANGED')
            result=ws.save(result['id'],args.match,args.output,args.include_assets)
        print(json.dumps(result,ensure_ascii=False,indent=2))
    finally: ws.close()


if __name__=='__main__': main()
