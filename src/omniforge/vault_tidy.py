"""볼트 정리하기(보강 C): 노트 옆에 흩어진 그림·첨부 파일을 볼트 뿌리의 `_images`/`_attachments`로 모은다.

① 원본→볼트 동기화의 마지막 하위 단계. 미리보기(`preview`)는 볼트를 읽기만 하고 미리보기 기록 말고는 어떤 파일도 쓰지 않는다.
적용(`apply`, 5-다)은 볼트 전체를 복사·교체하지 않는다. 미리보기에 나온 파일 N개만 같은 볼륨 안에서 이름을 바꿔(rename) 옮기고, 그 파일을
가리키는 노트 M개만 백업한 뒤 바꾼다. 거래 일지(`transaction.json`, 스키마 `vault-tidy-v1`)를 먼저 디스크에 쓰고(fsync) 옮기므로, 중간에
멈추면 같은 호출 안에서 역순으로 되돌리고, 꺼져 버린 뒤에는 되돌리기 기록(`notes/recover`)이 일지를 읽어 마무리하거나 되돌린다.
한도는 볼트 크기가 아니라 N+M(`MAX_CHANGES`)과 고칠 노트의 바이트 합(`MAX_REWRITE_BYTES`)에만 걸린다.

규칙
- 볼트 뿌리 = 고른 볼트 폴더에서 가장 가까운 `.obsidian`이 있는 폴더(없으면 고른 폴더). 갈 곳은 뿌리 기준 `_images/{원래 폴더 구조}/`(그림)와
  `_attachments/{원래 폴더 구조}/`(그 밖). 이미 있는 폴더는 디스크 철자(NFC/NFD·대소문자)를 그대로 쓴다.
- 점(.)으로 시작하는 폴더는 훑지도 옮기지도 않는다(거래 한도를 재는 lstat 한 번만). 뿌리 바로 아래 `_images`·`_attachments` 안은 이미 제자리다.
- 볼트 안 어떤 노트가 링크로 가리키는 파일만 옮긴다(설계 결정 Q3). 아무 노트도 가리키지 않는 파일은 "제외" 줄로만 보인다.
- 링크는 코드 구간 밖에서, 노트에 적힌 표기 그대로(`%20`·`<…>`·NFC/NFD 유지) 주소만 바꾼다(`structure_jobs.repair_spans` 방식).
  고칠 수 없는 표기(참조 정의, HTML 속성, 물음표·#가 붙은 주소, 모호한 이름)로 가리키거나, 링크가 아닌 자리(코드·본문·캔버스·읽지 못한 노트)에
  이름이 나오는 파일은 링크가 끊길 수 있으므로 옮기지 않는다.
- 이름이 겹치면 덮어쓰지 않고 ` (1)` 같은 접미로 피하고 미리보기에 적는다. 이름만 적은 위키 링크는 옮긴 뒤에도 이름이 유일할 때만 그대로 둔다.

볼트 밖 보관(6단위, 설계 결정 Q4): 미리보기에 `outside_root`(볼트 밖 폴더)를 주면 그림(`IMAGE_EXTENSIONS`)은 지금처럼 `_images`로 가고,
그림이 아닌 링크된 파일만 `{밖 폴더}/{볼트 안 원래 경로}`로 간다(이미 `_attachments` 안에 있던 것도 `{밖 폴더}/_attachments/…`로). Obsidian은 볼트 밖
파일을 상대 링크로 보여 주지 못하므로 밖으로 가는 파일의 링크는 `file:///절대경로`(percent-encoding, NFC)로 바꾸고, `file://`를 담을 수 없는
위키 링크 `[[…]]`/`![[…]]`는 `[별명 또는 파일 이름](file:///…)` 마크다운 링크로 표기를 바꾼다(임베드 `!`는 뗀다). 볼트 안으로 가는 파일의 링크는
그대로 "적힌 표기 그대로"다. 밖 폴더는 허용 범위 안의 실제 폴더이고, 볼트 안도 볼트를 품지도 않으며, 점 폴더가 아니고, 볼트와 같은 장치(rename
거래라 복사하지 않는다)이며, 쓸 수 있어야 한다. 아니면 미리보기가 `apply_blockers`의 `OUTSIDE_*` 코드로 막는다. 밖 모드의 거래 일지는 스키마
`vault-tidy-v2`(옮김 항목의 `outside`, `outside_root`·`outside_identity`·`outside_new_folders`·`outside_directory_times`)이고, 기본 모드의 일지는
5-다의 `vault-tidy-v1` 그대로다. 되돌리기는 밖으로 간 파일을 역-rename으로 볼트 안 원자리에 돌려놓는다.
"""
import bisect, functools, json, os, posixpath, re, stat, threading, unicodedata, uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote, urlsplit

from . import note_operations as n
from .markdown_privacy import directory_fd, read_file
from .structure_jobs import repair_spans
from .vault_sync import FAILED_FOLDER, IMAGE_EXTENSIONS, vault_base

KIND = 'vault_tidy'
RECORD = 'vault-tidy-preview.json'
PLAN = 'tidy-plan.json'
IMAGES, ATTACHMENTS = '_images', '_attachments'
NOTE_SUFFIXES = ('.md', '.markdown')
# 옮기면 스스로 깨지는 형식: 캔버스·베이스는 노트처럼 제자리, 웹 문서류는 옆 파일을 상대 경로로 참조한다.
EXCLUDED_EXTENSIONS = frozenset({'.canvas', '.base', '.html', '.htm', '.css', '.js'})
EXCLUDED_FOLDERS = frozenset()
OBSIDIAN_TEXT = ('.canvas', '.base')
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_NOTE_BYTES = 64 * 1024 * 1024
MAX_ENTRIES = 200000
ROW_LIMIT = 500
# 적용 거래의 한도: 옮길 파일 + 고칠 노트 수, 고칠 노트 바이트 합, 되돌리기 기록이 다시 읽을 일지 크기(32MB 읽기 한도 아래).
SCHEMA = 'vault-tidy-v1'
SCHEMA_OUTSIDE = 'vault-tidy-v2'   # 밖 폴더를 담는 일지. 옛 v1 일지는 그대로 읽힌다.
SCHEMAS = (SCHEMA, SCHEMA_OUTSIDE)
MAX_CHANGES = 20000
MAX_REWRITE_BYTES = 512 * 1024 * 1024
MAX_TRANSACTION_RECORD = 24 * 1024 * 1024
RECORD_KEYS = ('moves', 'notes', 'new_folders')

REASONS = ('no_note_links', 'link_unsupported', 'mentioned_elsewhere', 'dot_folder', 'already_in_place', 'too_large', 'excluded_kind', 'excluded_folder',
           'outside_scope')
SCOPES = ('vault', 'folder')  # 옮길 후보: 볼트 전체 / 고른 볼트 폴더 안의 파일만(링크는 어느 범위든 볼트 전체 노트에서 찾는다)
# 밖 폴더가 적용을 막는 이유(미리보기 apply_blockers). 미리보기는 이 폴더에 아무것도 쓰지 않는다.
OUTSIDE_BLOCKERS = ('OUTSIDE_NOT_FOUND', 'OUTSIDE_DOT_FOLDER', 'OUTSIDE_INSIDE_VAULT', 'OUTSIDE_CONTAINS_VAULT', 'OUTSIDE_DEVICE_MISMATCH', 'OUTSIDE_NOT_WRITABLE',
                    'OUTSIDE_OVERLAP', 'OUTSIDE_FOLDER_CONFLICT')

NFC = lambda s: unicodedata.normalize('NFC', s)
NFD = lambda s: unicodedata.normalize('NFD', s)
key = n.normalized  # NFC + casefold: APFS는 정규화·대소문자를 구분하지 않는다
# 같은 주소가 볼트 곳곳에 되풀이된다(2026-11-15 실측: unquote가 분석 시간의 절반). 같은 글에는 같은 결과다.
_unquote = functools.lru_cache(maxsize=1 << 16)(unquote)


def fail(code): raise ValueError('VAULT_TIDY_' + code)


def stamp(info): return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]  # ctime은 제외: rename만으로 바뀌어, 되돌린 뒤 같은 미리보기로 다시 시도할 수 없게 된다


def kind_of(path):
    return 'image' if PurePosixPath(path).suffix.lower() in IMAGE_EXTENSIONS else 'attachment'


def in_place(path):
    """뿌리 바로 아래 `_images`/`_attachments` 안의 파일."""
    return key(PurePosixPath(path).parts[0]) in (IMAGES, ATTACHMENTS)


# ---------------------------------------------------------------- 훑기 (읽기 전용)

def walk(root):
    """점 폴더를 내려가지 않는 디스크립터 기준 훑기. 파일 → stamp, 폴더 목록, 만난 점 폴더, 심볼릭 링크."""
    files, folders, dotted, links = {}, [], [], []
    seen = 0

    def visit(fd, prefix):
        nonlocal seen
        for name in sorted(os.listdir(fd)):
            seen += 1
            if seen > MAX_ENTRIES: fail('ENTRY_LIMIT')
            rel = prefix + name
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if stat.S_ISLNK(info.st_mode):
                links.append(rel); continue
            if stat.S_ISDIR(info.st_mode):
                if name.startswith('.'):
                    dotted.append(rel); continue
                # 볼트 저장이 변환하지 못한 원본을 모아 둔 폴더: 그 안의 사본은 제자리이므로 훑지도 옮기지도 않는다.
                if unicodedata.normalize('NFC', name) == FAILED_FOLDER: continue
                folders.append(rel)
                child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                try: visit(child, rel + '/')
                finally: os.close(child)
            elif stat.S_ISREG(info.st_mode):
                if name.startswith('.'): continue
                files[rel] = stamp(info)
    fd = directory_fd(root)
    try: visit(fd, '')
    finally: os.close(fd)
    return files, folders, dotted, links


def audit(root, plan):
    """적용이 멈출 이유(코드)를 옮길 파일·고칠 노트에 대해서만 잰다. 볼트 전체는 훑지 않고 내용도 읽지 않는다.

    옮기기는 같은 볼륨 안의 rename이라 파일이 볼트와 다른 디스크에 있으면 안 되고, 고칠 노트는 다른 이름으로도 연결돼(하드 링크) 있으면
    안 된다(바꾼 뒤 두 이름의 내용이 갈라진다). 옮기는 파일의 하드 링크는 rename이 끊지 않으므로 그대로 둔다.
    """
    from . import note_path_transaction as tx
    issues = set()
    device = root.lstat().st_dev
    for path in [*plan['moves'], *plan['moves'].values(), *plan['rewrites']]:
        try: tx.safe_parts(path)
        except ValueError: issues.add('PATH_INVALID')
    if 'PATH_INVALID' in issues: return sorted(issues)
    for path in [*plan['moves'], *plan['rewrites']]:
        if plan['files'][path][0] != device: issues.add('TREE_DEVICE_UNSUPPORTED')
    for note in plan['rewrites']:
        try: info = stat_at(root, note)
        except OSError: issues.add('TREE_UNREADABLE'); continue
        if info is None or not stat.S_ISREG(info.st_mode): issues.add('SOURCE_CHANGED')
        elif info.st_nlink != 1: issues.add('TREE_FILE_UNSUPPORTED')
    return sorted(issues)


def leaf_fd(root, rel, create=False):
    """(부모 폴더 fd, 마지막 이름). 부모는 심볼릭 링크를 따라가지 않는 디스크립터 사슬로 연다."""
    from . import note_path_transaction as tx
    parts = tx.safe_parts(rel)
    return directory_fd(Path(root).joinpath(*parts[:-1]), create=create), parts[-1]


def stat_at(root, rel):
    """root/rel의 no-follow stat. 파일이나 그 폴더가 없으면 None(사슬 안의 바로가기 같은 이상은 그대로 오류)."""
    try: fd, leaf = leaf_fd(root, rel)
    except (FileNotFoundError, NotADirectoryError): return None
    try:
        try: return os.stat(leaf, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError: return None
    finally: os.close(fd)


# ---------------------------------------------------------------- 링크 읽기

def literal_spans(text):
    """코드 구간(펜스·들여쓰기·인라인 코드)의 (시작, 끝). `obsidian_export.segments`가 자르는 그대로."""
    from .obsidian_export import segments
    spans, offset = [], 0
    for code, part in segments(text):
        if code: spans.append((offset, offset + len(part)))
        offset += len(part)
    return spans


class Literals:
    """코드 구간 밖인지 답한다. markdown-it 파싱은 비싸서, 후보 파일을 가리키는 링크가 처음 나올 때만 계산한다."""

    def __init__(self, text):
        self.text = text; self._spans = None

    @property
    def spans(self):
        if self._spans is None: self._spans = literal_spans(self.text); self._starts = [a for a, _ in self._spans]
        return self._spans

    def outside(self, position):
        spans = self.spans; i = bisect.bisect_right(self._starts, position) - 1
        return not (i >= 0 and position < spans[i][1])


CONTROL = re.compile('[\x00-\x1f]')
MARKDOWN_LINK = re.compile(r'\]\(<([^<>\n]+)>|\]\(([^\s()<>]+)')
WIKI_LINK = re.compile(r'(?<!\\)\[\[([^\[\]\n]+)\]\]')
REFERENCE_DEFINITION = re.compile(r'^\s*\[[^\]\n]+\]:\s*<?([^\s>]+)>?', re.M)
HTML_ATTRIBUTE = re.compile(r'\b(?:src|href)\s*=\s*["\']([^"\'\n]+)["\']', re.I)


class Resolver:
    """노트에 적힌 주소 → 볼트 안 파일(디스크 표기). APFS·Obsidian처럼 정규화·대소문자를 구분하지 않는다."""

    def __init__(self, files):
        self.by_key, self.by_suffix = {}, {}
        for path in files:
            self.by_key.setdefault(key(path), []).append(path)
            parts = key(path).split('/')
            for i in range(len(parts)): self.by_suffix.setdefault('/'.join(parts[i:]), []).append(path)

    def exact(self, path): return self.by_key.get(key(path), [])

    def markdown(self, note, written):
        """`](…)` 주소 → ([파일들], 노트 기준인지). 바깥·절대·외부 주소·물음표·#은 None. 둘 이상이면 모호한 것."""
        if ':' in written or '?' in written or '#' in written or written.startswith('//'):
            parts = urlsplit(written)
            if parts.scheme or parts.netloc or not parts.path or parts.query or parts.fragment: return None
            written = parts.path
        decoded = _unquote(written) if '%' in written else written
        if not decoded or decoded.startswith('/') or '\\' in decoded or CONTROL.search(decoded): return None
        for relative in (True, False):
            candidate = posixpath.normpath(posixpath.join(posixpath.dirname(note) if relative else '', decoded))
            if candidate.startswith('../') or candidate == '..': continue
            found = self.exact(candidate)
            if found: return found, relative
        return None

    def wiki(self, note, path):
        """`[[…]]` 경로 → [파일들]. 상대(./ ../)면 노트 기준, 아니면 볼트 경로 또는 Obsidian의 가장 짧은 꼬리 경로."""
        if not path or '\\' in path or CONTROL.search(path): return []
        if path.startswith(('./', '../')):
            candidate = posixpath.normpath(posixpath.join(posixpath.dirname(note), path))
            return [] if candidate.startswith('../') else self.exact(candidate)
        found = self.exact(path.lstrip('/'))
        return found if found else self.by_suffix.get(key(path.lstrip('/')), [])


class Mentions:
    """후보 파일 이름이 노트 글 어디에 나오는지. 인식한 링크 밖에서 나오면 그 파일은 옮기지 않는다(인식 못 한 표기일 수 있다)."""

    def __init__(self, candidates):
        self.names, self.by_ext = {}, {}
        for path in candidates:
            name = key(PurePosixPath(path).name); ext = key(PurePosixPath(path).suffix)
            if not ext: continue
            self.names.setdefault(name, []).append(path)
            self.by_ext.setdefault(ext, set()).add(len(name))

    def find(self, text):
        """[(시작, 끝, [파일들])]: text는 이미 key()로 맞춘 글. 이름 앞에 글자·숫자·_-.이 붙어 있으면 다른 이름의 일부다."""
        hits = []
        for ext, lengths in self.by_ext.items():
            at = text.find(ext)
            while at >= 0:
                end = at + len(ext)
                for length in lengths:
                    start = end - length
                    if start < 0 or start and (text[start - 1].isalnum() or text[start - 1] in '_-.'): continue
                    paths = self.names.get(text[start:end])
                    if paths: hits.append((start, end, paths))
                at = text.find(ext, at + 1)
        return hits

    def anywhere(self, text):
        return {p for _, _, paths in self.find(key(text)) for p in paths}

    def outside(self, text, ranges, literals):
        """인식한 링크 자리(ranges: (시작, 끝, 파일들)) 밖, 코드 구간 밖에 이름이 나오는 파일.

        자리를 맞출 수 없는 글(NFC가 아니거나 casefold로 길이가 바뀜)은 이름 단위 개수로 본다: 어떤 이름이 나온 횟수가
        그 이름을 담은 링크 자리 수보다 많으면 그 이름의 파일 전부를 언급으로 친다.
        """
        folded = text.casefold()
        if NFC(text) == text and len(folded) == len(text):
            spans = sorted((a, b) for a, b, _ in ranges); starts = [a for a, _ in spans]; extra = set()
            for s, e, paths in self.find(folded):
                i = bisect.bisect_right(starts, s) - 1
                if i >= 0 and e <= spans[i][1] or not literals.outside(s): continue
                extra.update(paths)
            return extra
        seen, explained, folded = Counter(), Counter(), key(text)
        for s, e, _ in self.find(folded): seen[folded[s:e]] += 1
        if not seen: return set()
        for a, b, _ in ranges:
            written = key(_unquote(text[a:b]))
            for name in seen:
                if name in written: explained[name] += 1
        return {p for name, count in seen.items() if count > explained[name] for p in self.names[name]}


def note_links(text, note, resolver, candidates):
    """한 노트에서 후보 파일을 가리키는 링크. ({파일: [(종류, 적힌 글, 부가 정보)]}, 고칠 수 없는 표기로 가리킨 파일, 링크 꼴의 자리들).

    링크 꼴이면 어디로 풀리든(풀리지 않아도) 자리를 기록한다: 다른 파일이나 없는 파일로 가는 링크 안의 이름은 후보의 언급이 아니다.
    """
    literals = Literals(text)
    found, unsupported, ranges = {}, set(), []
    for m in MARKDOWN_LINK.finditer(text):
        written = m[1] or m[2]; start = m.start() + 2 + (1 if m[1] else 0)
        resolved = resolver.markdown(note, written)
        hits = [p for p in resolved[0] if p in candidates] if resolved else []
        ranges.append((start, start + len(written), hits))
        if hits and literals.outside(start):
            if len(resolved[0]) > 1: unsupported.update(hits)
            else: found.setdefault(hits[0], []).append(('markdown', written, resolved[1]))
        elif not resolved and (urlsplit(written).query or urlsplit(written).fragment):
            plain = resolver.markdown(note, written.split('?', 1)[0].split('#', 1)[0])
            hits = [p for p in plain[0] if p in candidates] if plain else []
            if hits and literals.outside(start): unsupported.update(hits)
    for m in WIKI_LINK.finditer(text):
        path = re.split(r'\\\||\|', m[1], 1)[0].partition('#')[0]; start = m.start() + 2
        matches = resolver.wiki(note, path); hits = [p for p in matches if p in candidates]
        ranges.append((start, start + len(path), hits))
        if hits and literals.outside(start):
            if len(matches) > 1: unsupported.update(hits)
            else: found.setdefault(hits[0], []).append(('wiki', path, start))
    for pattern in (REFERENCE_DEFINITION, HTML_ATTRIBUTE):
        for m in pattern.finditer(text):
            ranges.append((m.start(1), m.end(1), []))
            for written in (m[1], m[1].split('?', 1)[0].split('#', 1)[0]):
                resolved = resolver.markdown(note, written)
                hits = [p for p in resolved[0] if p in candidates] if resolved else []
                if hits and literals.outside(m.start(1)): unsupported.update(hits); break
    # 찾은 마크다운 링크마다 repair_spans가 같은 자리를 다시 찾아야 고칠 수 있다(뒤에 `)`나 공백이 와야 한다).
    for target, uses in found.items():
        for written, expected in Counter(w for k, w, _ in uses if k == 'markdown').items():
            if len(repair_spans(text, [(written, 'x')], literals.spans)) != expected: unsupported.add(target)
    return found, unsupported, ranges, literals


def spelled_like(written, new):
    """새 주소를 노트의 유니코드 표기(NFC/NFD)에 맞춘다. 섞인 표기면 디스크 표기 그대로."""
    plain = unquote(written)
    if plain == NFC(plain): return NFC(new)
    if plain == NFD(plain): return NFD(new)
    return new


def file_url(absolute):
    """볼트 밖으로 간 파일의 `file:///` 절대 주소: NFC, percent-encoding(`/`만 그대로)."""
    return 'file://' + quote(NFC(absolute), safe='/')


def wiki_to_markdown(text, start, written, url):
    """`[[path#frag|alias]]`/`![[…]]` 전체 자리를 `[alias 또는 파일 이름](url#frag)`로. (시작, 끝, 바꿀 글). 임베드의 `!`는 뗀다."""
    opening = start - 2; closing = text.index(']]', start)
    if opening > 0 and text[opening - 1] == '!': opening -= 1
    parts = re.split(r'\\\||\|', text[start:closing], 1)
    head, alias = parts[0], (parts[1] if len(parts) > 1 else '')
    if head.partition('#')[0] != written: fail('REWRITE_MISMATCH')
    fragment = head.partition('#')[2]
    embed = text[opening] == '!'
    if embed and re.fullmatch(r'\d+(?:x\d+)?', alias.strip()): alias = ''   # `![[x.pdf|400]]`의 숫자는 별명이 아니라 크기(검토 3)
    label = alias.strip() or PurePosixPath(written).name
    return opening, closing + 2, '[' + label + '](' + url + ('#' + quote(fragment, safe='=&/') if fragment else '') + ')'


def rewrite(text, note, moves, links, name_counts, outside=None):
    """옮겨지는 파일로 가는 링크의 주소만 바꾼 본문과 (고친 개수, 표기가 바뀐 개수). 적힌 표기 그대로, 코드 구간 밖.

    outside({볼트 안 경로: 밖 절대 경로})에 있는 파일로 가는 링크는 `file:///` 주소가 된다: 마크다운 링크는 주소만, 위키 링크는 마크다운 링크로 표기가 바뀐다.
    """
    literals = Literals(text)
    items, wiki_spans, expected, converted = set(), {}, 0, 0
    outside = outside or {}
    for target, uses in links.items():
        new = moves[target]
        for kind, written, extra in uses:
            if target in outside:
                url = file_url(outside[target])
                if kind == 'markdown':
                    for a, b, _ in repair_spans(text, [(written, 'x')], literals.spans): wiki_spans[a] = (a, b, url)
                else:
                    a, b, replacement = wiki_to_markdown(text, extra, written, url); wiki_spans[a] = (a, b, replacement); converted += 1
                expected += 1
                continue
            if kind == 'markdown':
                # 링크가 쓰던 기준(노트 기준 / 볼트 뿌리 기준)을 그대로 둔다.
                fresh = posixpath.relpath(new, posixpath.dirname(note) or '.') if extra else new
                items.add((written, spelled_like(written, fresh))); expected += 1
                continue
            start = extra; base = PurePosixPath(new).name; unique = name_counts.get(key(base), 0) == 1
            if '/' not in written and not written.startswith(('./', '../')):
                if key(base) == key(PurePosixPath(target).name) and unique: continue  # 이름만 적은 링크는 옮긴 뒤에도 그 이름이 하나뿐이면 그대로
                replacement = base if unique else new
            elif written.startswith(('./', '../')):
                replacement = posixpath.relpath(new, posixpath.dirname(note) or '.')
                if not replacement.startswith('../'): replacement = './' + replacement
            else: replacement = new
            wiki_spans[start] = (start, start + len(written), spelled_like(written, replacement)); expected += 1
    spans = repair_spans(text, sorted(items), literals.spans) if items else []
    spans = sorted(spans + list(wiki_spans.values()))
    out, cursor = [], 0
    for a, b, r in spans:
        if a < cursor: fail('REWRITE_MISMATCH')
        out.append(text[cursor:a]); out.append(r); cursor = b
    out.append(text[cursor:])
    if len(spans) != expected: fail('REWRITE_MISMATCH')
    return ''.join(out), len(spans), converted


# ---------------------------------------------------------------- 계획

def free_destination(destination, taken):
    """겹치는 이름은 ` (1)`, ` (2)`…로 비켜 간다(대소문자·NFC 무시)."""
    if key(destination) not in taken: return destination, False
    path = PurePosixPath(destination); number = 1
    while True:
        candidate = str(path.with_name(path.stem + ' (' + str(number) + ')' + path.suffix))
        if key(candidate) not in taken: return candidate, True
        number += 1


def place(prefix, path, existing):
    """`prefix/원래 폴더/이름`(prefix가 None이면 `원래 폴더/이름`). 이미 있는 폴더는 디스크 철자를 쓴다."""
    parts = PurePosixPath(path).parts; out = []
    for part in ((prefix,) if prefix else ()) + parts[:-1]:
        trial = '/'.join([*out, part])
        out.append(existing[key(trial)].rsplit('/', 1)[-1] if key(trial) in existing else part)
    return '/'.join([*out, parts[-1]])


def outside_index(outside, dirs):
    """밖 폴더 안에서 갈 폴더들의 디스크 철자와 그 안에 이미 있는 이름(읽기만, 필요한 폴더만 연다). ({key: 디스크 철자}, {있는 이름 key}, 막힘 코드).

    폴더 자리에 파일·바로가기가 있으면 그 아래로는 만들 수 없으므로 `OUTSIDE_FOLDER_CONFLICT`. 없는 폴더는 새로 만들 폴더가 된다.
    """
    existing, taken, issues, listings = {}, set(), set(), {}
    seen = 0

    def listing(rel):
        nonlocal seen
        if rel in listings: return listings[rel]
        try: fd = directory_fd(outside / rel if rel else outside)
        except (OSError, ValueError):
            if rel: issues.add('OUTSIDE_NOT_WRITABLE')   # 있는 폴더인데 열지 못한다(검토 2): 그 안의 이름을 모르니 적용할 수 없다
            listings[rel] = None; return None
        try:
            if not os.access(outside / rel if rel else outside, os.W_OK | os.X_OK): issues.add('OUTSIDE_NOT_WRITABLE')
            out = {}
            for name in os.listdir(fd):
                seen += 1
                if seen > MAX_ENTRIES: fail('ENTRY_LIMIT')
                try: info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                except OSError: out[key(name)] = (name, False); continue
                out[key(name)] = (name, stat.S_ISDIR(info.st_mode))
                taken.add(key(rel + '/' + name if rel else name))
        finally: os.close(fd)
        listings[rel] = out; return out
    listing('')
    for folder in sorted({d for d in dirs if d}, key=lambda v: (v.count('/'), v)):
        disk = ''
        for part in folder.split('/'):
            names = listing(disk)
            if names is None: break
            hit = names.get(key(part))
            if hit is None: break
            if not hit[1]: issues.add('OUTSIDE_FOLDER_CONFLICT'); break
            disk = disk + '/' + hit[0] if disk else hit[0]
            existing[key(disk)] = disk; listing(disk)
    return existing, taken, sorted(issues)


def analyze(root, outside=None, *, scope=None, progress=None, cancelled=None):
    """볼트를 읽기만 해서 옮길 계획을 만든다. 파일은 하나도 쓰지 않는다. outside(볼트 밖 폴더)를 주면 그림이 아닌 파일은 그리로 간다.

    scope: 볼트 뿌리 기준 폴더(posix). 주면 그 폴더 안의 파일만 옮길 후보다. 그 파일을 가리키는 링크는 볼트 어느 노트에 있든 고친다.
    progress(phase, done, total): 'walk' → 'notes'(노트 하나마다) → 'plan'. cancelled(): 참이면 다음 노트로 넘어갈 때 VAULT_TIDY_CANCELLED.
    """
    report = progress or (lambda phase, done, total: None)
    def check():
        if cancelled and cancelled(): fail('CANCELLED')
    report('walk', 0, 0)
    files, folders, dotted, links = walk(root)
    check()
    inside = key(scope).rstrip('/') + '/' if scope else None
    if links: n.fail('SOURCE_SYMLINK')
    notes = sorted(p for p in files if PurePosixPath(p).suffix.lower() in NOTE_SUFFIXES)
    excluded, warnings, unread = [], [], []
    for folder in dotted: excluded.append({'path': folder + '/', 'reason': 'dot_folder'})
    candidates = {}
    for path, info in sorted(files.items()):
        if PurePosixPath(path).suffix.lower() in NOTE_SUFFIXES: continue
        if inside and not key(path).startswith(inside): excluded.append({'path': path, 'reason': 'outside_scope'}); continue
        if in_place(path) and (outside is None or kind_of(path) == 'image'): excluded.append({'path': path, 'reason': 'already_in_place'}); continue
        if PurePosixPath(path).parts[0] in EXCLUDED_FOLDERS: excluded.append({'path': path, 'reason': 'excluded_folder'}); continue
        if PurePosixPath(path).suffix.lower() in EXCLUDED_EXTENSIONS: excluded.append({'path': path, 'reason': 'excluded_kind'}); continue
        if info[2] > MAX_FILE_BYTES: excluded.append({'path': path, 'reason': 'too_large'}); continue
        candidates[path] = {'notes': {}, 'unsupported': False, 'mentioned': False}
    resolver = Resolver(files); mentions = Mentions(candidates)
    texts, note_links_by = {}, {}
    for done, note in enumerate(notes):
        check(); report('notes', done, len(notes))
        if files[note][2] > MAX_NOTE_BYTES: warnings.append({'path': note, 'reason': 'note_too_large'}); unread.append(note); continue
        raw = read_file(root, note, MAX_NOTE_BYTES)
        try: text = raw.decode('utf-8-sig')
        except UnicodeError:
            warnings.append({'path': note, 'reason': 'note_encoding'})
            for target in mentions.anywhere(raw.decode('utf-8', 'replace') + raw.decode('utf-16', 'replace')): candidates[target]['mentioned'] = True
            continue
        try: found, unsupported, ranges, literals = note_links(text, note, resolver, candidates); mentioned = mentions.outside(text, ranges, literals)
        except ValueError:
            warnings.append({'path': note, 'reason': 'note_unreadable_links'})
            for target in mentions.anywhere(text): candidates[target]['mentioned'] = True
            continue
        for target in mentioned: candidates[target]['mentioned'] = True
        if found: texts[note] = (raw, text); note_links_by[note] = found
        for target, uses in found.items(): candidates[target]['notes'][note] = uses
        for target in unsupported: candidates[target]['unsupported'] = True
    report('plan', len(notes), len(notes)); check()
    # 캔버스·베이스 같은 Obsidian 자체 파일이 적은 파일 이름도 링크다.
    for path in files:
        if PurePosixPath(path).suffix.lower() in OBSIDIAN_TEXT and files[path][2] <= MAX_NOTE_BYTES:
            for target in mentions.anywhere(read_file(root, path, MAX_NOTE_BYTES).decode('utf-8', 'replace')): candidates[target]['mentioned'] = True
    existing = {key(f): f for f in folders}
    taken = {key(p) for p in files} | set(existing)
    moves, rows, away, outside_issues = {}, [], {}, []
    if outside is not None:
        wanted = [posixpath.dirname(p) for p, c in candidates.items() if kind_of(p) != 'image' and c['notes'] and not c['unsupported'] and not c['mentioned']]
        existing_out, taken_out, outside_issues = outside_index(outside, wanted)
    for path, info in sorted(candidates.items()):
        if info['unsupported']: excluded.append({'path': path, 'reason': 'link_unsupported'}); continue
        if info['mentioned']: excluded.append({'path': path, 'reason': 'mentioned_elsewhere'}); continue
        if not info['notes']: excluded.append({'path': path, 'reason': 'no_note_links'}); continue
        kind = kind_of(path)
        if outside is not None and kind != 'image':
            # 밖 폴더 안에 볼트의 원래 폴더 구조 그대로. 밖 폴더에 이미 있는 이름은 피한다.
            destination, renamed = free_destination(place(None, path, existing_out), taken_out)
            taken_out.add(key(destination)); away[path] = str(outside / destination)
        else:
            destination, renamed = free_destination(place(IMAGES if kind == 'image' else ATTACHMENTS, path, existing), taken)
            taken.add(key(destination))
        moves[path] = destination
        rows.append({'path': path, 'destination': destination, 'kind': kind, 'bytes': files[path][2], 'renamed': renamed,
                     'notes': len(info['notes']), 'links': sum(len(v) for v in info['notes'].values()), **({'outside': True} if path in away else {})})
    name_counts = Counter(key(PurePosixPath(moves.get(p, p)).name) for p in files if p not in away)
    rewrites, link_count, converted_count = {}, 0, 0
    for note, found in note_links_by.items():
        uses = {t: v for t, v in found.items() if t in moves}
        if not uses: continue
        raw, text = texts[note]
        new_text, count, converted = rewrite(text, note, moves, uses, name_counts, away)
        if count:
            rewrites[note] = {'sha256': n.digest(raw), 'text': ('﻿' if raw.startswith(b'\xef\xbb\xbf') else '') + new_text, 'links': count, 'converted': converted}
            link_count += count; converted_count += converted
    new_folders = sorted({str(p) for s, d in moves.items() if s not in away for p in PurePosixPath(d).parents if str(p) != '.' and key(str(p)) not in existing})
    plan = {'files': files, 'folders': folders, 'moves': moves, 'rows': rows, 'rewrites': rewrites, 'excluded': excluded, 'warnings': warnings,
            'unread': unread, 'link_count': link_count, 'note_count': len(rewrites), 'new_folders': new_folders, 'bytes': sum(v[2] for v in files.values())}
    if outside is not None:
        plan.update({'outside_root': str(outside), 'outside': sorted(away), 'converted_count': converted_count, 'outside_issues': outside_issues,
                     'outside_new_folders': sorted({str(p) for s, d in moves.items() if s in away for p in PurePosixPath(d).parents if str(p) != '.' and key(str(p)) not in existing_out})})
    return plan


def signature(plan):
    """미리보기와 적용이 같은 계획인지 대조하는 지문: 파일 도장, 옮김 짝, 고친 노트의 새 본문(밖 모드면 밖 폴더와 밖으로 가는 파일도)."""
    value = {'files': plan['files'], 'moves': plan['moves'], 'rewrites': {k: [v['sha256'], n.digest(v['text'].encode()), v['links']] for k, v in plan['rewrites'].items()}}
    if plan.get('outside_root'): value.update({'outside_root': plan['outside_root'], 'outside': plan['outside']})
    return n.digest(n.encoded(value))


def blockers(app, root, plan, checked):
    """적용이 멈출 이유. 한도는 옮길 파일 + 고칠 노트 수와 고칠 노트의 바이트 합에만 걸린다(볼트 크기와 무관)."""
    from . import note_path_transaction as tx
    out = list(checked)
    if len(plan['moves']) + len(plan['rewrites']) > MAX_CHANGES: out.append('CHANGE_LIMIT')
    if sum(plan['files'][note][2] for note in plan['rewrites']) > MAX_REWRITE_BYTES: out.append('NOTE_BYTES_LIMIT')
    if plan['unread']: out.append('NOTES_UNREAD')
    if not plan['moves']: out.append('NOTHING_TO_MOVE')
    issue = tx.backup_issue(app, root, True)
    if issue: out.append(issue)
    return sorted(set(out))


def public(record, plan):
    reasons = Counter(x['reason'] for x in plan['excluded'])
    value = {'preview_id': record['preview_id'], 'fingerprint': record['fingerprint'], 'kind': KIND,
             'vault_root': record['root'], 'target_root': record['target_root'],
             'moves': plan['rows'][:ROW_LIMIT], 'move_count': len(plan['rows']), 'link_count': plan['link_count'], 'note_count': plan['note_count'],
             'renamed_count': sum(1 for r in plan['rows'] if r['renamed']), 'new_folders': plan['new_folders'][:ROW_LIMIT],
             'excluded': plan['excluded'][:ROW_LIMIT], 'excluded_count': len(plan['excluded']), 'excluded_counts': dict(reasons),
             'warnings': plan['warnings'][:ROW_LIMIT], 'warning_count': len(plan['warnings']),
             'file_count': len(plan['files']), 'note_total': sum(1 for p in plan['files'] if PurePosixPath(p).suffix.lower() in NOTE_SUFFIXES),
             'change_count': len(plan['moves']) + len(plan['rewrites']), 'change_limit': MAX_CHANGES,
             'apply_blockers': record['apply_blockers'], 'apply_allowed': not record['apply_blockers'], 'read_only': True,
             'scope': record.get('scope')}
    if plan.get('outside_root'):
        value.update({'outside_root': plan['outside_root'], 'outside_count': len(plan['outside']), 'converted_count': plan['converted_count'],
                      'outside_new_folders': plan['outside_new_folders'][:ROW_LIMIT]})
    return value


def identity_of(path):
    info = os.lstat(path); return [info.st_dev, info.st_ino]


def outside_check(app, root, outside):
    """밖 폴더가 적용을 막는 이유(읽기만). 실제 폴더이고, 점 폴더가 아니고, 볼트 안도 볼트를 품지도 않고, 볼트와 같은 장치이고, 쓸 수 있어야 한다."""
    from . import note_path_transaction as tx
    if not outside.is_dir(): return ['OUTSIDE_NOT_FOUND']
    issues = set()
    if outside.name.startswith('.'): issues.add('OUTSIDE_DOT_FOLDER')   # 볼트처럼 폴더 자기 이름만 본다(조상은 사용자의 선택)
    # 같은 폴더인지는 글자가 아니라 장치·inode로 본다(대소문자·NFC/NFD만 다른 길도 같은 폴더다).
    root_identity, outside_identity = identity_of(root), identity_of(outside)
    if any(identity_of(p) == root_identity for p in (outside, *outside.parents)): issues.add('OUTSIDE_INSIDE_VAULT')
    elif any(identity_of(p) == outside_identity for p in (root, *root.parents)): issues.add('OUTSIDE_CONTAINS_VAULT')
    if outside_identity[0] != root_identity[0]: issues.add('OUTSIDE_DEVICE_MISMATCH')
    if not os.access(outside, os.W_OK): issues.add('OUTSIDE_NOT_WRITABLE')
    if tx.backup_root(app).exists() and n._overlap(outside, tx.backup_root(app)): issues.add('OUTSIDE_OVERLAP')
    return sorted(issues)


def _inputs(app, body):
    """요청을 검사해 (고른 폴더, 볼트 뿌리, 밖 폴더, 밖 폴더 문제, 범위 폴더)를 낸다. 범위를 안 주면 지금까지처럼 볼트 전체."""
    from .workspace_tools import _keys, _path, _text
    _keys(body, {'target_root', 'outside_root', 'scope'})
    if body.get('scope', 'vault') not in SCOPES: fail('SCOPE_INVALID')
    target = _path(app, _text(body.get('target_root'), 4096))
    if not target.is_dir(): raise ValueError('WORKSPACE_FOLDER_NOT_FOUND')
    root = vault_base(target)
    _path(app, str(root))
    outside, checked = None, []
    if body.get('outside_root') not in (None, ''):
        outside = _path(app, _text(body.get('outside_root'), 4096)); checked = outside_check(app, root, outside)
    scope = target.relative_to(root).as_posix() if body.get('scope') == 'folder' and target != root else None
    return target, root, outside, checked, scope


def preview(app, body, progress=None, cancelled=None):
    target, root, outside, checked, scope = _inputs(app, body)
    return _preview(app, target, root, outside, checked, scope, progress, cancelled)


def _preview(app, target, root, outside, checked, scope, progress=None, cancelled=None):
    plan = analyze(root, outside, scope=scope, progress=progress, cancelled=cancelled); checked = checked + plan.get('outside_issues', []) + audit(root, plan)
    if cancelled and cancelled(): fail('CANCELLED')
    folder, record = n.begin(app, KIND, root)
    info = root.stat()
    record = {'preview_id': record['preview_id'], 'kind': KIND, 'root': str(root), 'target_root': str(target), 'created_at': record['created_at'],
              'root_identity': [info.st_dev, info.st_ino], 'source_parent_identity': record['source_parent_identity'],
              'signature': signature(plan), 'moves': plan['moves'], 'rewrites': {k: {'sha256': v['sha256'], 'links': v['links']} for k, v in plan['rewrites'].items()},
              'new_folders': plan['new_folders'], 'move_count': len(plan['rows']), 'link_count': plan['link_count'], 'note_count': plan['note_count'],
              'apply_blockers': blockers(app, root, plan, checked), 'scope': scope}
    if outside is not None:
        record.update({'outside_root': str(outside), 'outside_identity': identity_of(outside) if outside.is_dir() else None, 'outside': plan['outside'],
                       'outside_new_folders': plan['outside_new_folders'], 'converted_count': plan['converted_count']})
    raw = n.encoded(record)
    n.write(folder, RECORD, raw)
    record['fingerprint'] = n.digest(raw)
    return public(record, plan)


# ---------------------------------------------------------------- 적용 (5-다: 파일 단위 제자리 이동 거래)

def load(app, body):
    identifier = body.get('preview_id')
    if not isinstance(identifier, str) or not re.fullmatch('[a-f0-9]{32}', identifier): n.fail('PREVIEW_INVALID')
    folder = n.state_root(app) / identifier
    if not (folder / RECORD).is_file(): n.fail('PREVIEW_UNKNOWN')
    raw = read_file(folder, RECORD, 32 * 1024 * 1024)
    if n.digest(raw) != body.get('fingerprint'): n.fail('PREVIEW_STALE')
    record = json.loads(raw)
    if record.get('kind') != KIND: n.fail('PREVIEW_INVALID')
    return folder, record


ORIGINAL, STAGED = 'original', 'staged-result'


def backup_plan(app, folder, root, create_backup):
    """한 미리보기에 백업 폴더 하나: 만들자마자 목록에 올리고, 다시 시도하면 같은 폴더를 쓰되 지난 시도의 사본은 옆으로 치운다."""
    from . import note_path_transaction as tx
    if (folder / PLAN).exists():
        plan = tx.read_json(folder, PLAN)
        if plan['create_backup'] != create_backup: n.fail('OPTIONS_INVALID')
        backup = Path(plan['backup'])
        if tx.identity(backup.stat()) != plan['backup_identity']: n.fail('OUTPUT_CHANGED')
        for name in (ORIGINAL, STAGED):
            leftover = backup / name
            if leftover.exists(): tx.move_exclusive(leftover, backup / (name + '-incomplete-' + uuid.uuid4().hex), tx.identity(leftover.stat()))
        return backup
    if create_backup:
        backup = tx.backup_folder(app, folder.name, root); tx.register_backup(backup, root, '볼트 안 그림·첨부를 _images·_attachments로 옮기기 전, 링크를 고칠 노트 보존')
    else:
        backup = folder / 'replace-work'
        if folder.stat().st_dev != root.stat().st_dev: n.fail('BACKUP_VOLUME_MISMATCH')
        backup.mkdir(mode=0o700, exist_ok=True)
        fd = directory_fd(backup)
        try:
            if os.listdir(fd) or stat.S_IMODE(os.fstat(fd).st_mode) != 0o700 or os.fstat(fd).st_dev != root.stat().st_dev: n.fail('OUTPUT_CHANGED')
        finally: os.close(fd)
    tx.journal_write(folder, PLAN, {'backup': str(backup), 'backup_identity': tx.identity(backup.stat()), 'create_backup': create_backup})
    return backup


def paths(t):
    backup = Path(t['backup_root']); return Path(t['source_root']), backup / ORIGINAL, backup / STAGED


def outside_of(t):
    """밖 모드 일지의 밖 폴더, 아니면 None."""
    return Path(t['outside_root']) if t.get('schema') == SCHEMA_OUTSIDE else None


def target_root(t, m):
    """옮김 항목 하나의 갈 곳 뿌리: 밖으로 가는 항목은 밖 폴더, 그 밖은 볼트."""
    return Path(t['outside_root']) if m.get('outside') else Path(t['source_root'])


def shown_destination(t, m):
    """사람에게 보일 갈 곳: 밖으로 간 파일은 절대 경로, 볼트 안은 상대 경로."""
    return str(Path(t['outside_root']) / m['destination']) if m.get('outside') else m['destination']


def folder_sets(t):
    """(뿌리, 새 폴더 목록 키, 만든 폴더 목록 키, 폴더 권한, 폴더 시각 키): 볼트와(밖 모드면) 밖 폴더."""
    out = [(Path(t['source_root']), 'new_folders', 'created_folders', t['root_mode'], 'directory_times')]
    if outside_of(t) is not None: out.append((outside_of(t), 'outside_new_folders', 'outside_created_folders', t['outside_mode'], 'outside_directory_times'))
    return out


def fields(info): return stamp(info)


def check_record(t):
    """일지의 모든 경로가 볼트 안(밖 항목은 밖 폴더 안)의 평범한 상대 경로여야 한다. 아니면 아무것도 움직이지 않는다."""
    from . import note_path_transaction as tx
    if t.get('schema') not in SCHEMAS or not isinstance(t.get('preview_id'), str): fail_tx('RECOVERY_RECORD_INVALID')
    outside = outside_of(t)
    if outside is not None:
        source = Path(t['source_root'])
        if not isinstance(t['outside_root'], str) or not outside.is_absolute() or any(v in ('', '..', '.') for v in t['outside_root'].split('/')[1:]): fail_tx('RECOVERY_RECORD_INVALID')
        if outside == source or outside.is_relative_to(source) or source.is_relative_to(outside): fail_tx('RECOVERY_RECORD_INVALID')
        t['outside_identity'][:2]; t['outside_mode']
    for m in t['moves']:
        tx.safe_parts(m['path']); tx.safe_parts(m['destination']); m['identity'][:4]
        if m.get('outside'):
            if outside is None or m['outside'] is not True: fail_tx('RECOVERY_RECORD_INVALID')
        elif not in_place(m['destination']): fail_tx('RECOVERY_RECORD_INVALID')
    for e in t['notes']: tx.safe_parts(e['path']); e['before']['sha256']; e['after']['sha256']; e['before']['identity']; e['after']['identity'][:2]
    for rel in [*t['new_folders'], *t.get('created_folders', [])]:
        tx.safe_parts(rel)
        if not in_place(rel): fail_tx('RECOVERY_RECORD_INVALID')
    for rel in [*t.get('outside_new_folders', []), *t.get('outside_created_folders', [])]:
        tx.safe_parts(rel)
        if outside is None: fail_tx('RECOVERY_RECORD_INVALID')
    # 이번 거래가 만들기로 한 폴더만 만들었다고 적을 수 있다(변조된 일지로 기존 빈 폴더를 지우지 않는다, 검토 4).
    for planned, made in (('new_folders', 'created_folders'), ('outside_new_folders', 'outside_created_folders')):
        if not set(t.get(made, [])) <= set(t.get(planned, [])): fail_tx('RECOVERY_RECORD_INVALID')
    for name in ('directory_times', 'outside_directory_times'):
        for rel in t.get(name, {}):
            if rel: tx.safe_parts(rel)


fail_tx = n.fail  # 거래 쪽 오류 코드도 NOTE_OPERATIONS_ 접두를 쓴다(되돌리기 기록 화면이 같은 사전으로 읽는다)


def check_parents(t):
    """볼트·볼트의 부모·백업 폴더(밖 모드면 밖 폴더도)가 일지를 쓸 때의 그 폴더(장치·inode)여야 한다."""
    from . import note_path_transaction as tx
    source, original, staged = paths(t)
    places = [(source.parent, 'source_parent_identity'), (original.parent, 'backup_identity'), (source, 'root_identity')]
    if outside_of(t) is not None: places.append((outside_of(t), 'outside_identity'))
    for path, key in places:
        if key not in t: fail_tx('RECOVERY_RECORD_INVALID')
        fd = directory_fd(path)
        try:
            if tx.identity(os.fstat(fd)) != t[key]: fail_tx('RECOVERY_PARENT_CHANGED')
        finally: os.close(fd)


def where_move(t, m):
    """옮길 파일 하나의 현재 자리.

    'old' = 아직 그 자리, 도장 그대로 · 'old_edited' = 그 자리의 같은 inode인데 크기·mtime이 다름(우리는 안 건드렸고 사용자가 고침)
    'new' = 옮겨짐, 같은 inode·크기·mtime · 그 밖은 None. rename은 바이트를 바꾸지 않으므로 같은 장치·inode·크기·mtime이면 같은 파일이다.
    """
    source = Path(t['source_root'])
    at_old = stat_at(source, m['path'])
    if at_old is not None and stat.S_ISREG(at_old.st_mode) and fields(at_old)[:2] == m['identity'][:2]: return 'old' if fields(at_old) == m['identity'] else 'old_edited'
    at_new = stat_at(target_root(t, m), m['destination'])
    if at_new is not None and stat.S_ISREG(at_new.st_mode) and fields(at_new) == m['identity'] and at_old is None: return 'new'
    return None


def where_note(source, e):
    """고칠 노트 하나의 현재 자리: 'before'(원본 inode, 도장 그대로) · 'before_edited'(원본 inode인데 사용자가 고침) · 'after'(바꾼 inode) · None."""
    info = stat_at(source, e['path'])
    if info is None or not stat.S_ISREG(info.st_mode): return None
    if fields(info)[:2] == e['before']['identity'][:2]: return 'before' if fields(info) == e['before']['identity'] else 'before_edited'
    if fields(info)[:2] == e['after']['identity'][:2] and info.st_size == e['after']['bytes']: return 'after'
    return None


def note_bytes_match(root, rel, expected):
    """root/rel의 바이트가 expected['sha256']인지(읽어서 대조). 없거나 읽지 못하면 False."""
    from . import note_path_transaction as tx
    try: raw, pin = tx.file_bytes(root, rel)
    except (OSError, ValueError): return False
    return pin['sha256'] == expected['sha256']


def stage(app, folder, record, root, plan, backup, create_backup, fingerprint):
    """바꾸기 전 준비만 한다: 고칠 노트의 원본 바이트를 백업에, 새 본문을 옆자리에 쓰고, 거래 일지를 디스크에(fsync) 남긴다. 볼트는 그대로."""
    from . import note_path_transaction as tx
    source_parent = directory_fd(root.parent); root_fd = directory_fd(root); backup_fd = directory_fd(backup)
    try:
        if tx.identity(os.fstat(source_parent)) != record['source_parent_identity'] or tx.identity(os.fstat(root_fd)) != record['root_identity']: n.fail('ROOT_CHANGED')
        root_mode = stat.S_IMODE(os.fstat(root_fd).st_mode)
        parents = {'source_parent_identity': record['source_parent_identity'], 'root_identity': record['root_identity'], 'backup_identity': tx.identity(os.fstat(backup_fd))}
    finally: os.close(backup_fd); os.close(root_fd); os.close(source_parent)
    original, staged = backup / ORIGINAL, backup / STAGED
    notes = []
    for note, value in sorted(plan['rewrites'].items()):
        raw, pin = tx.file_bytes(root, note)
        if pin['sha256'] != value['sha256'] or pin['identity'][:4] != plan['files'][note]: n.fail('SOURCE_CHANGED')
        tx.write_file(original, note, raw, 0o600); tx.restore_metadata(original / note, pin['metadata'])
        if not note_bytes_match(original, note, pin): n.fail('OUTPUT_CHANGED')
        new = value['text'].encode()
        tx.write_file(staged, note, new, 0o600); tx.restore_metadata(staged / note, pin['metadata'])
        after = stat_at(staged, note)
        if after is None or after.st_size != len(new): n.fail('OUTPUT_CHANGED')
        notes.append({'path': note, 'links': value['links'], 'before': {'sha256': pin['sha256'], 'identity': pin['identity'][:4], 'metadata': pin['metadata']},
                      'after': {'sha256': n.digest(new), 'identity': fields(after)[:2], 'bytes': len(new)}})
    away = set(plan.get('outside', []))
    moves = [{'path': old, 'destination': new, 'identity': plan['files'][old], **({'outside': True} if old in away else {})} for old, new in sorted(plan['moves'].items())]
    # 옮기기·바꾸기가 건드릴 폴더의 시각: 옮기는 파일의 원래 폴더, 이미 있는 갈 폴더, 노트 폴더, 새 폴더를 만들 부모(뿌리 포함).
    def folder_times(base, paths_, new_folders):
        fresh = {key(f) for f in new_folders}; times = {}
        for path in paths_:
            for parent in PurePosixPath(path).parents:
                rel = '' if str(parent) == '.' else str(parent)
                if rel and key(rel) in fresh or rel in times: continue
                fd = directory_fd(base / rel if rel else base)
                try: times[rel] = os.fstat(fd).st_mtime_ns
                finally: os.close(fd)
        return times
    times = folder_times(root, [*plan['moves'], *(d for s, d in plan['moves'].items() if s not in away), *plan['rewrites']], plan['new_folders'])
    # 일지를 쓰기 직전에 볼트 전체 도장(stat만, 읽지 않음)을 미리보기와 한 번 더 대조한다: 노트를 복사하는 동안 어떤 노트가 새 링크로
    # 옮길 파일을 가리키기 시작했으면 그 링크가 끊길 수 있으므로 멈춘다. (이 확인과 옮기기 사이의 틈은 남는다: 한계로 기록.)
    files, folders, dotted, links = walk(root)
    if links or files != plan['files'] or folders != plan['folders']: n.fail('SOURCE_CHANGED')
    t = {'schema': SCHEMA, 'state': 'staged', **parents, 'preview_id': folder.name, 'source_root': str(root), 'backup_root': str(backup), 'root_mode': root_mode,
         'moves': moves, 'notes': notes, 'new_folders': plan['new_folders'], 'created_folders': [], 'directory_times': times, 'link_count': plan['link_count'],
         'selection_fingerprint': fingerprint, 'create_backup': create_backup, 'created_at': datetime.now(timezone.utc).isoformat()}
    if plan.get('outside_root'):
        outside = Path(plan['outside_root']); outside_fd = directory_fd(outside)
        try:
            if tx.identity(os.fstat(outside_fd)) != record['outside_identity']: n.fail('ROOT_CHANGED')
            outside_mode = stat.S_IMODE(os.fstat(outside_fd).st_mode)
        finally: os.close(outside_fd)
        t.update({'schema': SCHEMA_OUTSIDE, 'outside_root': str(outside), 'outside_identity': record['outside_identity'], 'outside_mode': outside_mode,
                  'outside_new_folders': plan['outside_new_folders'], 'outside_created_folders': [], 'converted_count': plan['converted_count'],
                  'outside_directory_times': folder_times(outside, [d for s, d in plan['moves'].items() if s in away], plan['outside_new_folders'])})
    t['result'] = result(t)
    # 되돌리기 기록이 이 일지를 다시 읽어야 하므로(32MB 읽기 한도), 읽지 못할 크기면 옮기기 전에 멈춘다.
    if len(tx.encoded(t)) > MAX_TRANSACTION_RECORD: fail('TRANSACTION_RECORD_LIMIT')
    rewrite_journal(backup, 'operation.json', {'preview_id': folder.name, 'source_root': str(root), 'state_record': str(folder), 'kind': KIND})
    set_state(folder, t, 'staged')
    return t


def result(t, state='completed'):
    source, original, staged = paths(t); backup = t.get('create_backup', True)
    value = {'state': state, 'save_mode': 'replace', 'output_root': str(source), 'source_preserved': False,
             'create_backup': backup, 'original_backed_up': backup, 'backup': {'path': str(original) if backup else None, 'registered': backup},
             'recovery': {'id': t['preview_id'], 'status': state, 'rollback_available': backup},
             'documents': [{'id': n.digest(e['path'].encode())[:32], 'path': e['path']} for e in t['notes']],
             'kind': KIND, 'vault_root': str(source), 'moved_count': len(t['moves']), 'note_count': len(t['notes']), 'link_count': t['link_count'],
             'new_folders': t['new_folders'][:ROW_LIMIT], 'moves': [{'path': m['path'], 'destination': m['destination'], **({'outside': True} if m.get('outside') else {})} for m in t['moves'][:ROW_LIMIT]],
             'created_at': t.get('created_at')}
    if outside_of(t) is not None:
        value.update({'outside_root': t['outside_root'], 'outside_count': sum(1 for m in t['moves'] if m.get('outside')), 'converted_count': t.get('converted_count', 0)})
    return value


def rewrite_journal(folder, name, value):
    """일지를 통째로 다시 쓴다: 임시 파일에 쓰고 fsync한 뒤 같은 폴더 안에서 원자적으로 바꿔 끼운다(꺼져도 옛 일지나 새 일지 중 하나만 남는다)."""
    from . import note_path_transaction as tx
    temporary = '.journal-' + uuid.uuid4().hex + '.json'
    tx.write_file(folder, temporary, tx.encoded(value))
    fd = directory_fd(folder)
    try: os.rename(temporary, name, src_dir_fd=fd, dst_dir_fd=fd); os.fsync(fd)
    finally: os.close(fd)


def set_state(folder, t, state):
    """일지의 상태(staged → moving → done)를 바꾼다. 처음(staged)은 새 파일, 그 뒤는 교체."""
    from . import note_path_transaction as tx
    t['state'] = state
    if state == 'staged': tx.journal_write(folder, 'transaction.json', t)
    else: rewrite_journal(folder, 'transaction.json', t)


def make_folders(folder, t, strict):
    """계획된 새 폴더를 볼트 맨 위 폴더와 같은 권한으로 만들고, 실제로 만든 것만 일지에 적는다(되돌릴 때 그것만 지운다).

    strict(첫 적용)면 이미 있는 이름은 끼어든 것으로 본다. 밖 모드면 밖 폴더의 새 폴더도 같은 방식으로(밖 폴더의 권한으로) 만든다.
    """
    changed = False
    try:
        for base, planned, made, mode, _ in folder_sets(t):
            created = list(t.get(made, []))
            try:
                for rel in sorted(t[planned], key=lambda v: v.count('/')):
                    fd, leaf = leaf_fd(base, rel)
                    try:
                        try: os.mkdir(leaf, mode, dir_fd=fd); os.fsync(fd); created.append(rel)
                        except FileExistsError:
                            info = os.stat(leaf, dir_fd=fd, follow_symlinks=False)
                            if strict or not stat.S_ISDIR(info.st_mode): n.fail('OUTPUT_CHANGED')
                    finally: os.close(fd)
            finally:
                # 도중에 멈춰도 그때까지 만든 폴더는 기억해야 역순 복구·되돌리기가 그것만 지운다(검토 1, 2026-11-05).
                if created != t.get(made, []): t[made] = created; changed = True
    finally:
        if changed: rewrite_journal(folder, 'transaction.json', t)


def move_file(t, m, strict):
    """파일 하나를 같은 볼륨 안에서 이름만 바꿔 옮긴다(밖 항목은 밖 폴더로). 갈 자리에 무엇이든 있으면(대소문자·NFC/NFD만 달라도) 절대 덮어쓰지 않는다."""
    from . import note_path_transaction as tx
    a, x = leaf_fd(Path(t['source_root']), m['path'])
    try:
        b, y = leaf_fd(target_root(t, m), m['destination'])
        try:
            info = os.stat(x, dir_fd=a, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or fields(info) != m['identity']: fail_tx('SOURCE_CHANGED' if strict else 'RECOVERY_SOURCE_CHANGED')
            if os.fstat(b).st_dev != info.st_dev: fail_tx('TREE_DEVICE_UNSUPPORTED')
            try: os.stat(y, dir_fd=b, follow_symlinks=False)
            except FileNotFoundError: pass
            else: fail_tx('OUTPUT_CHANGED' if strict else 'RECOVERY_SOURCE_CHANGED')
            tx.rename_file_exclusive(a, x, b, y)
            if fields(os.stat(y, dir_fd=b, follow_symlinks=False)) != m['identity']: fail_tx('RECOVERY_SOURCE_CHANGED')
        finally: os.close(b)
    finally: os.close(a)


def move_back(t, m):
    """옮긴 파일을 (밖 폴더에서라도) 볼트 안 원래 자리로. 원래 자리에 무엇이든 있으면 덮어쓰지 않는다."""
    from . import note_path_transaction as tx
    a, x = leaf_fd(target_root(t, m), m['destination'])
    try:
        b, y = leaf_fd(Path(t['source_root']), m['path'])
        try:
            info = os.stat(x, dir_fd=a, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or fields(info) != m['identity']: fail_tx('RECOVERY_SOURCE_CHANGED')
            try: os.stat(y, dir_fd=b, follow_symlinks=False)
            except FileNotFoundError: pass
            else: fail_tx('RECOVERY_SOURCE_CHANGED')
            tx.rename_file_exclusive(a, x, b, y)
            if fields(os.stat(y, dir_fd=b, follow_symlinks=False)) != m['identity']: fail_tx('RECOVERY_SOURCE_CHANGED')
        finally: os.close(b)
    finally: os.close(a)


def swap_files(a, x, b, y):
    """두 파일을 한 번에 맞바꾼다(macOS renameatx_np RENAME_SWAP / Linux renameat2 RENAME_EXCHANGE). 둘 다 같은 볼륨이어야 한다."""
    import ctypes, sys
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == 'darwin': fn = libc.renameatx_np
    elif hasattr(libc, 'renameat2'): fn = libc.renameat2
    else: fail_tx('ATOMIC_PUBLICATION_UNAVAILABLE')
    fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]; fn.restype = ctypes.c_int
    if fn(a, os.fsencode(x), b, os.fsencode(y), 2):
        code = ctypes.get_errno(); raise OSError(code, os.strerror(code))
    os.fsync(a); os.fsync(b)


def publish_note(t, e, strict):
    """옆자리(staged-result)에 미리 써 둔 새 본문과 노트를 커널 SWAP으로 맞바꾼다(같은 볼륨, 원자적). 원본 inode는 옆자리에 그대로 남는다.

    맞바꾼 뒤 옆자리로 간 원본의 바이트가 일지의 '전' sha와 다르면(확인과 교체 사이에 누가 썼으면) 다시 맞바꿔 놓고 멈춘다.
    """
    source, original, staged = paths(t)
    if not note_bytes_match(staged, e['path'], e['after']): fail_tx('RECOVERY_BACKUP_CHANGED')
    a, x = leaf_fd(staged, e['path'])
    try:
        b, y = leaf_fd(source, e['path'])
        try:
            if fields(os.stat(x, dir_fd=a, follow_symlinks=False))[:2] != e['after']['identity'][:2]: fail_tx('RECOVERY_BACKUP_CHANGED')
            current = os.stat(y, dir_fd=b, follow_symlinks=False)
            if not stat.S_ISREG(current.st_mode) or fields(current) != e['before']['identity']: fail_tx('SOURCE_CHANGED' if strict else 'RECOVERY_SOURCE_CHANGED')
            swap_files(a, x, b, y)
            if fields(os.stat(y, dir_fd=b, follow_symlinks=False))[:2] != e['after']['identity'][:2] or not note_bytes_match(staged, e['path'], e['before']):
                swap_files(a, x, b, y); fail_tx('SOURCE_CHANGED' if strict else 'RECOVERY_SOURCE_CHANGED')
        finally: os.close(b)
    finally: os.close(a)


def restore_note(t, e):
    """옆자리에 남은 원본 inode와 노트를 다시 맞바꾼다. 노트가 이 거래가 쓴 inode이고, 옆자리 원본의 바이트가 '전' sha 그대로일 때만."""
    source, original, staged = paths(t)
    if not note_bytes_match(staged, e['path'], e['before']): fail_tx('RECOVERY_BACKUP_CHANGED')
    a, x = leaf_fd(staged, e['path'])
    try:
        b, y = leaf_fd(source, e['path'])
        try:
            if fields(os.stat(x, dir_fd=a, follow_symlinks=False))[:2] != e['before']['identity'][:2]: fail_tx('RECOVERY_BACKUP_CHANGED')
            current = os.stat(y, dir_fd=b, follow_symlinks=False)
            if not stat.S_ISREG(current.st_mode) or fields(current)[:2] != e['after']['identity'][:2]: fail_tx('RECOVERY_SOURCE_CHANGED')
            swap_files(a, x, b, y)
            if fields(os.stat(y, dir_fd=b, follow_symlinks=False)) != e['before']['identity']: fail_tx('RECOVERY_SOURCE_CHANGED')
        finally: os.close(b)
    finally: os.close(a)


def remove_new_folders(t):
    """이번 거래가 만든 폴더만(볼트 안과 밖 폴더 안), 비어 있을 때만, 깊은 것부터 지운다(rmdir). 다른 파일이 들어왔으면 그대로 둔다."""
    for base, _, made, _, _ in folder_sets(t):
        for rel in sorted(t.get(made, []), key=lambda v: (-v.count('/'), v)):
            try: fd, leaf = leaf_fd(base, rel)
            except (OSError, ValueError): continue
            try:
                try: info = os.stat(leaf, dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError: continue
                if not stat.S_ISDIR(info.st_mode): continue
                try: os.rmdir(leaf, dir_fd=fd); os.fsync(fd)
                except OSError: pass
            finally: os.close(fd)


def restore_times(t):
    for base, _, _, _, times in folder_sets(t):
        for rel, value in t.get(times, {}).items():
            try: fd = directory_fd(base / rel if rel else base)
            except (OSError, ValueError): continue
            try: os.utime(fd, ns=(value, value))
            finally: os.close(fd)


def forward_plan(folder, t):
    """마무리(finish)가 움직이기 전에 하는 모든 확인. 각 파일·노트가 '아직'인지 '이미'인지 돌려주고, 그 밖이면 멈춘다."""
    check_record(t); check_parents(t)
    source = paths(t)[0]
    if (folder / 'rollback-intent.json').exists(): fail_tx('RECOVERY_ROLLBACK_PENDING')
    fresh = t['state'] == 'staged'
    states = {'moves': [], 'notes': []}
    for m in t['moves']:
        where = where_move(t, m)
        if where not in ('old', 'new') or fresh and where != 'old': fail_tx('SOURCE_CHANGED' if fresh else 'RECOVERY_SOURCE_CHANGED')
        if where == 'old' and stat_at(target_root(t, m), m['destination']) is not None: fail_tx('OUTPUT_CHANGED' if fresh else 'RECOVERY_SOURCE_CHANGED')
        states['moves'].append(where)
    for e in t['notes']:
        where = where_note(source, e)
        if where not in ('before', 'after') or fresh and where != 'before': fail_tx('SOURCE_CHANGED' if fresh else 'RECOVERY_SOURCE_CHANGED')
        if where == 'before' and not note_bytes_match(paths(t)[2], e['path'], e['after']): fail_tx('RECOVERY_BACKUP_CHANGED')
        states['notes'].append(where)
    return states


def verify_final(t):
    """모든 파일이 갈 자리에(같은 inode), 모든 노트가 바꾼 inode로 있어야 한다."""
    source = paths(t)[0]
    for m in t['moves']:
        if where_move(t, m) != 'new': fail_tx('RECOVERY_SOURCE_CHANGED')
    for e in t['notes']:
        if where_note(source, e) != 'after': fail_tx('RECOVERY_SOURCE_CHANGED')


def forward(folder, t):
    """일지대로 앞으로: 새 폴더 → 파일 옮기기(순서대로) → 노트 바꾸기 → 폴더 시각 복원 → 일지 done. 영수증과 뒷정리는 complete()."""
    if t['state'] == 'done': check_record(t); check_parents(t); verify_final(t); return
    states = forward_plan(folder, t); strict = t['state'] == 'staged'
    if strict: set_state(folder, t, 'moving')
    make_folders(folder, t, strict)
    for m, where in zip(t['moves'], states['moves']):
        if where == 'old': move_file(t, m, strict)
    for e, where in zip(t['notes'], states['notes']):
        if where == 'before': publish_note(t, e, strict)
    restore_times(t)
    verify_final(t)
    set_state(folder, t, 'done')


def complete(folder, t):
    """done 뒤의 마무리: 영수증을 남기고, 백업 없이 적용했으면 사사로운 사본을 치운다. 여기서 막히면 되돌리지 않고 되돌리기 기록의 '마무리'로 넘긴다."""
    from . import note_path_transaction as tx
    value = t['result']
    tx.save_receipt(folder, 'transaction-completed.json', value)
    discard_temporary_original(folder, t)
    return value


def rollback_plan(folder, t):
    """되돌리기 전의 모든 확인(읽기만). 바뀐 파일·노트의 경로 목록을 함께 돌려준다: 하나라도 있으면 아무것도 움직이지 않는다."""
    check_record(t); check_parents(t)
    source, original, staged = paths(t)
    states = {'moves': [], 'notes': []}; changed = []
    for m in t['moves']:
        where = where_move(t, m)   # 'old'/'old_edited'는 우리가 안 건드린 것: 할 일 없음. 'new'인데 옛 자리가 차 있으면 못 돌린다.
        if where == 'new' and stat_at(source, m['path']) is not None: where = None
        if where is None: changed.append(shown_destination(t, m))
        states['moves'].append(where)
    for e in t['notes']:
        where = where_note(source, e)   # 'before'/'before_edited'는 우리가 안 건드린 것: 할 일 없음.
        if where == 'after' and not note_bytes_match(source, e['path'], e['after']): where = None
        if where is None: changed.append(e['path'])
        elif where == 'after' and not note_bytes_match(staged, e['path'], e['before']): fail_tx('RECOVERY_BACKUP_CHANGED')
        states['notes'].append(where)
    return states, changed


def rollback(app, folder, t):
    """되돌리기 기록에서: 일지를 역순으로 되돌리고 영수증을 남긴다. 호출자(notes/recover)가 잠금을 쥔다."""
    from . import note_path_transaction as tx
    done = tx.receipt(folder, 'transaction-rolled-back.json', 'rolled_back')
    if done is not None: return done
    if not t.get('create_backup', True) and tx.receipt(folder, 'transaction-completed.json', 'completed') is not None: fail_tx('RECOVERY_UNAVAILABLE')
    states, changed = rollback_plan(folder, t)
    if changed: fail_tx('RECOVERY_SOURCE_CHANGED')
    if not (folder / 'rollback-intent.json').exists(): tx.journal_write(folder, 'rollback-intent.json', {'confirmed': True, 'changed': []})
    reverse(t, states)
    source, original, staged = paths(t)
    value = {**result(t, 'rolled_back'), 'source_preserved': True,
             'backup': {'path': str(original) if t.get('create_backup', True) else None, 'registered': t.get('create_backup', True)},
             'recovery': {'id': t['preview_id'], 'status': 'rolled_back', 'rollback_available': False}}
    tx.save_receipt(folder, 'transaction-rolled-back.json', value)
    return value


def reverse(t, states):
    """역순 복구: 바꾼 노트를 백업에서 → 옮긴 파일을 제자리로 → 이번에 만든 빈 폴더 → 폴더 시각. 끝나면 모든 것이 원래 도장인지 확인."""
    source, original, staged = paths(t)
    for e, where in reversed(list(zip(t['notes'], states['notes']))):
        if where == 'after': restore_note(t, e)
    for m, where in reversed(list(zip(t['moves'], states['moves']))):
        if where == 'new': move_back(t, m)
    remove_new_folders(t)
    restore_times(t)
    for m in t['moves']:
        if where_move(t, m) not in ('old', 'old_edited'): fail_tx('RECOVERY_SOURCE_CHANGED')
    for e in t['notes']:
        if where_note(source, e) not in ('before', 'before_edited'): fail_tx('RECOVERY_SOURCE_CHANGED')


def abort(folder, t, error):
    """같은 호출 안의 실패: 디스크 상태를 읽어 역순 복구하고, 일지를 '중단' 기록으로 옆에 치워 같은 미리보기로 다시 시도할 수 있게 한다."""
    from . import note_path_transaction as tx
    states, changed = rollback_plan(folder, t)
    if changed: fail_tx('RECOVERY_SOURCE_CHANGED')
    reverse(t, states)
    tx.journal_write(folder, 'transaction-aborted-' + uuid.uuid4().hex + '.json', {**t, 'state': 'aborted', 'error': str(error)[:200]})
    fd = directory_fd(folder)
    try: os.unlink('transaction.json', dir_fd=fd); os.fsync(fd)
    finally: os.close(fd)


def discard_temporary_original(folder, t):
    """백업 없이 적용한 거래가 끝나면, 앱 상태 폴더 안의 사사로운 원본 사본만(바이트 확인 뒤) 치운다. 사용자 볼트는 건드리지 않는다."""
    from . import note_path_transaction as tx
    if t.get('create_backup', True): return
    source, original, staged = paths(t)
    if Path(t['backup_root']) != folder / 'replace-work': fail_tx('RECOVERY_RECORD_INVALID')
    if tx.receipt(folder, 'transaction-completed.json', 'completed') is None: fail_tx('RECOVERY_REQUIRED')
    check_parents(t); verify_final(t)
    for base in (original, staged):
        for e in t['notes']:
            if stat_at(base, e['path']) is None: continue
            if not note_bytes_match(base, e['path'], e['before']): fail_tx('RECOVERY_BACKUP_CHANGED')
            fd, leaf = leaf_fd(base, e['path'])
            try: os.unlink(leaf, dir_fd=fd); os.fsync(fd)
            finally: os.close(fd)
    made = {str(p) for e in t['notes'] for p in (PurePosixPath(e['path']).parent, *PurePosixPath(e['path']).parents) if str(p) != '.'}
    for base in (original, staged):
        for rel in sorted(made, key=lambda v: (-v.count('/'), v)) + ['']:
            target = base / rel if rel else base
            if not target.exists(): continue
            fd = directory_fd(target.parent)
            try:
                try: os.rmdir(target.name, dir_fd=fd); os.fsync(fd)
                except OSError: pass
            finally: os.close(fd)
    tx.journal_write(folder, 'temporary-original-discarded.json', {'completed': True})


def finish(app, folder, t):
    """되돌리기 기록의 '마무리': 멈춘 자리부터 일지대로 계속한다."""
    from . import note_path_transaction as tx
    completed = tx.receipt(folder, 'transaction-completed.json', 'completed')
    if completed is not None:
        if not t.get('create_backup', True) and not (folder / 'temporary-original-discarded.json').exists(): discard_temporary_original(folder, t)
        return completed
    forward(folder, t)
    return complete(folder, t)


def list_record(folder, t):
    from . import note_path_transaction as tx
    source, original, staged = paths(t)
    rolled = tx.receipt(folder, 'transaction-rolled-back.json', 'rolled_back') is not None
    done = tx.receipt(folder, 'transaction-completed.json', 'completed') is not None
    intent = (folder / 'rollback-intent.json').exists(); backup = t.get('create_backup', True)
    return {'preview_id': t['preview_id'], 'state': 'rolled_back' if rolled else 'completed' if done else 'recovery_needed',
            'source_root': str(source), 'backup_root': str(original) if backup else None, 'create_backup': backup,
            'can_finish': not rolled and not intent and (not done or not backup and not (folder / 'temporary-original-discarded.json').exists()),
            'can_rollback': not rolled and not (done and not backup), 'transaction_kind': KIND,
            'moved_count': len(t['moves']), 'note_count': len(t['notes']), 'outside_root': t.get('outside_root') if outside_of(t) is not None else None,
            'message': '복구 시 옮긴 파일과 고친 노트, 백업이 그대로인지 다시 확인합니다. 바뀐 것이 있으면 아무것도 움직이지 않습니다.'}


def check(folder, t):
    """읽기만: 지금 마무리·되돌리기가 확인을 통과할지. 되돌리기 쪽은 바뀐 경로 목록도 돌려준다."""
    from . import note_path_transaction as tx
    state = ('rolled_back' if tx.receipt(folder, 'transaction-rolled-back.json', 'rolled_back') is not None
             else 'completed' if tx.receipt(folder, 'transaction-completed.json', 'completed') is not None else 'recovery_needed')
    value = {'state': state}

    def finish_probe():
        if state == 'completed': check_record(t); check_parents(t); verify_final(t); return
        forward_plan(folder, t)

    def rollback_probe():
        if not t.get('create_backup', True) and state == 'completed': fail_tx('RECOVERY_UNAVAILABLE')
        states, changed = rollback_plan(folder, t)
        if changed: return {'ok': False, 'code': 'NOTE_OPERATIONS_RECOVERY_SOURCE_CHANGED', 'changed': changed[:ROW_LIMIT], 'changed_count': len(changed)}
    for name, probe in (('finish', finish_probe), ('rollback', rollback_probe)):
        if state == 'rolled_back': value[name] = {'ok': False, 'code': 'NOTE_OPERATIONS_RECOVERY_UNAVAILABLE'}; continue
        try: value[name] = probe() or {'ok': True, 'code': None}
        except ValueError as exc: value[name] = {'ok': False, 'code': str(exc) if re.fullmatch(r'NOTE_OPERATIONS_[A-Z0-9_]+', str(exc)) else 'NOTE_OPERATIONS_RECOVERY_RECORD_INVALID'}
        except (OSError, KeyError, TypeError, IndexError): value[name] = {'ok': False, 'code': 'NOTE_OPERATIONS_IO_ERROR'}
    return value


def apply(app, body):
    """미리보기 그대로 옮기고 링크를 고친다. 미리보기 지문 대조 → 노트 백업·새 본문 준비 → 일지(fsync) → 옮기기 → 노트 바꾸기 → done.

    어느 단계에서든 예외가 나면 같은 호출 안에서 역순으로 되돌린 뒤 그 예외를 그대로 올린다. 역순 복구마저 막히면 일지가 남아
    되돌리기 기록에서 마무리·되돌리기를 고를 수 있다.
    """
    from . import note_path_transaction as tx
    from .workspace_tools import _keys, _path
    _keys(body, {'preview_id', 'fingerprint', 'confirm_replace', 'create_backup'})
    if body.get('confirm_replace') is not True: n.fail('REPLACE_CONFIRMATION_REQUIRED')
    create_backup = body.get('create_backup', True)
    if type(create_backup) is not bool: n.fail('OPTIONS_INVALID')
    folder, record = load(app, body)
    if (folder / 'completed.json').exists() or tx.receipt(folder, 'transaction-rolled-back.json', 'rolled_back') is not None: n.fail('ALREADY_APPLIED')
    if (folder / 'transaction.json').exists(): n.fail('RECOVERY_REQUIRED')
    if record['apply_blockers']: fail('APPLY_BLOCKED')
    root = _path(app, record['root'])
    if n._overlap(root, Path(app.root)) or tx.backup_root(app).exists() and n._overlap(root, tx.backup_root(app)): n.fail('OUTPUT_OVERLAP')
    info = root.stat()
    if [info.st_dev, info.st_ino] != record['root_identity']: n.fail('ROOT_CHANGED')
    outside, checked = None, []
    if record.get('outside_root'):
        # 밖 폴더도 미리보기 때의 그 폴더(장치·inode)여야 하고, 막는 이유를 다시 잰다.
        outside = _path(app, record['outside_root']); checked = outside_check(app, root, outside)
        if checked: fail('APPLY_BLOCKED')
        if identity_of(outside) != record['outside_identity']: n.fail('ROOT_CHANGED')
    # 미리보기와 같은 계획이 아니면(파일 도장·옮김 짝·고친 본문 하나라도 다르면) 아무것도 하지 않는다.
    plan = analyze(root, outside)
    if signature(plan) != record['signature'] or not plan['moves']: n.fail('SOURCE_CHANGED')
    if blockers(app, root, plan, checked + plan.get('outside_issues', []) + audit(root, plan)): fail('APPLY_BLOCKED')
    backup = backup_plan(app, folder, root, create_backup)
    t = stage(app, folder, record, root, plan, backup, create_backup, body['fingerprint'])
    # 여기부터는 멈춤이 취소가 아니다: 같은 호출 안에서 역순 복구하거나, 역순 복구마저 막히면 되돌리기 기록에서 마무리·되돌린다.
    try: forward(folder, t)
    except Exception as error:
        try: abort(folder, t, error)
        except Exception: raise ValueError('NOTE_OPERATIONS_RECOVERY_REQUIRED') from error
        raise
    return n.finalize_tree(folder, complete(folder, t))


# ---------------------------------------------------------------- 미리보기 작업 (2026-11-15: 진행률·그만두기)
# 큰 볼트는 미리보기에 수십 초가 걸리고 같은 앱의 다른 작업과 CPU를 나눈다. 화면은 작업을 시작하고 진행을 묻는다.
# 앱에 하나만 돈다: 새로 시작하면 앞의 것은 그만둔다. 끝나면 지금의 미리보기 결과(public)를 그대로 담는다.
_JOBS = threading.Lock()


def start(app, body):
    target, root, outside, checked, scope = _inputs(app, body)   # 폴더 오류는 작업을 만들기 전에 바로 돌려준다
    job = {'job_id': uuid.uuid4().hex, 'state': 'running', 'phase': 'walk', 'done': 0, 'total': 0, 'cancel': threading.Event()}
    with _JOBS:
        old = getattr(app, '_vault_tidy_job', None)
        if old is not None: old['cancel'].set()
        app._vault_tidy_job = job

    def progress(phase, done, total):
        job.update(phase=phase, done=done, total=total)

    def run():
        try:
            result = _preview(app, target, root, outside, checked, scope, progress, job['cancel'].is_set)
            job.update(state='ready', result=result)
        except BaseException as exc:
            code = str(exc) if isinstance(exc, ValueError) and re.fullmatch(r'[A-Z][A-Z0-9_]{2,99}', str(exc)) else 'VAULT_TIDY_PREVIEW_FAILED'
            job.update(state='cancelled' if code == 'VAULT_TIDY_CANCELLED' else 'failed', error=code)
    threading.Thread(target=run, name='vault-tidy-preview', daemon=True).start()
    return _view(job)


def _job(app, body):
    from .workspace_tools import _keys
    _keys(body, {'job_id'})
    job = getattr(app, '_vault_tidy_job', None)
    if job is None or body.get('job_id') != job['job_id']: fail('JOB_UNKNOWN')
    return job


def _view(job):
    return {k: job[k] for k in ('job_id', 'state', 'phase', 'done', 'total', 'result', 'error') if k in job}


def operation(app, action, body):
    if action == 'notes/vault-tidy-preview': return preview(app, body)
    if action == 'notes/vault-tidy-start': return start(app, body)
    if action == 'notes/vault-tidy-status': return _view(_job(app, body))
    if action == 'notes/vault-tidy-cancel':
        job = _job(app, body); job['cancel'].set(); return _view(job)
    if action == 'notes/vault-tidy-apply':
        from . import note_lock
        note_lock.acquire(app, action)
        try:
            with app.markdown_batch.lock: return apply(app, body)
        finally: note_lock.release(app)
    n.fail('ACTION_INVALID')
