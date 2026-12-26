"""Vault sync: convert only new source documents into an existing Obsidian vault folder.

The vault is read to decide what already exists; nothing in it is modified or
removed. Conversion reuses the library pipeline into an app-owned staging
folder, then each finished note and its images/files are copied create-only:

    <target>/<mapped folder>/<name>.md
    <vault base>/_images/<target rel>/<mapped folder>/<name>(n).png
    <vault base>/_attachments/<target rel>/<mapped folder>/<name>(n).ext

Conversion records (EXPORT.json, evidence) stay in the staging folder.
Saved folder pairs and user decisions are new versioned files in app state.
"""
from __future__ import annotations
import datetime
import difflib
import hashlib
import json
import os
import posixpath
import re
import stat
import threading
import unicodedata
import uuid
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote, urlsplit

SCHEMA = 'omniforge.vault-sync.v1'
SUPPORTED = ('pdf', 'hwp', 'hwpx', 'ppt', 'pptx', 'doc', 'docx', 'xls', 'xlsx', 'txt',
             'png', 'csv', 'md', 'markdown', 'rtf', 'odt', 'ods', 'odp', 'epub', 'html', 'htm')
# Since 2026-11-03 Markdown and CSV sources are converted by default (PNG stays off: OCR is slow and uneven).
# A folder pair saved earlier keeps its own extension list; only a pair without one gets this default.
# HTML is on by default since 2026-12-26; the pieces a saved web page keeps in its '_files' folder are left out by the scan.
DEFAULT_EXTENSIONS = ('pdf', 'hwp', 'hwpx', 'ppt', 'pptx', 'doc', 'docx', 'xls', 'xlsx', 'txt', 'md', 'markdown', 'csv', 'html', 'htm')
# A browser's "save page as" leaves the page's own pieces (frames, ads) in a folder next to it: 'name_files' or 'name.files'.
# Web documents in there are parts of a page, not documents, so the scan lists them as excluded instead of making notes of them.
WEB_DOCUMENTS = frozenset({'html', 'htm'})


def _in_saved_page_folder(parent):
    return any(part.endswith(('_files', '.files')) for part in parent.split('/') if part)
# Note file name: same as the source, or with _omniforge / _<date the note was made> appended.
NAMING = ('same', 'omniforge', 'date')
CODE_EXTENSIONS = frozenset({'py', 'pyc', 'pyi', 'pyd', 'ipynb', 'java', 'c', 'h', 'cpp', 'ino', 'js', 'ts'})
IMAGE_EXTENSIONS = frozenset({'.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.tif', '.tiff', '.bmp'})
TEXT_IN_CODE = frozenset({'txt', 'csv', 'md', 'markdown', 'html', 'htm'})
WILDCARDS = '○*'
MAX_SOURCE_ENTRIES = 50000
MAX_VAULT_ENTRIES = 50000
MAX_HEAD = 16 * 1024
MAX_NOTE_BYTES = 64 * 1024**2
TERMINAL = ('finished', 'cancelled', 'stopped', 'interrupted')
NOT_ATTEMPTED = ('waiting', 'running', 'starting', 'cancelled', 'interrupted')
STATUSES = ('new', 'exists', 'changed', 'review', 'excluded')
DEFAULT_SETTINGS = {'folders': {}, 'pairs': {}, 'extensions': list(DEFAULT_EXTENSIONS),
                    'mask_names': [], 'mask_body': True, 'naming': 'same',
                    # 변환하면서 가리기 (2026-11-10): a ② rule set id ('' = off) applied to each new note's
                    # body, and whether its heuristic kinds (three-letter names, ...) are applied too.
                    'mask_rule_set': '', 'mask_rule_risky': False,
                    # 이름이 같으면 건너뛰기 (2026-12-24): a note of the document's own name anywhere below the vault
                    # folder stands for it when no fingerprint or origin path matched (notes moved or made elsewhere).
                    'skip_same_name': True}
RULE_SET_ID = re.compile(r'[a-f0-9]{32}\Z')
HEX64 = re.compile(r'[0-9a-f]{64}\Z')
FAILURE_REASON = re.compile(r'[A-Z][A-Z0-9_]{2,99}\Z')
PART_MARK = re.compile(r'[1-9]\d{0,2}/[1-9]\d{0,2}\Z')
# Where a save leaves the documents it could not convert (failed_folder.py): source copies and a list note.
# Not notes of the vault: the index and the tidy skip it.
FAILED_FOLDER = '_변환 못한 문서'
# The stop the screen continues from by itself, converting the document it stopped at once more (vault_sync.js RETRY_AFTER_STOP).
RETRY_AFTER_STOP = 'LIBRARY_MEMORY_BUDGET_EXCEEDED'


def failure_limits():
    """The limits behind the converter's failure codes (page count, PDF bytes, output package bytes), read from
    the modules that enforce them so the vault screen can quote the number without a second copy. Lazy import:
    those modules are heavier than this one and are loaded by every conversion anyway."""
    from . import library, source_image, library_export, library_limits
    return {'pdf_pages': source_image.MAX_PAGES, 'pdf_bytes': source_image.MAX_RENDER_BYTES,
            'package_bytes': library_export.MAX_PACKAGE_BYTES, 'source_bytes': library_limits.MAX_SOURCE_BYTES,
            'free_bytes': library.MIN_FREE}  # the converter stops itself below this much free disk space


YEAR = re.compile(r'(?<!\d)(20\d\d)(?!\d)')
CATEGORY = re.compile(r'\d{3}-')


class PreviewCancelled(Exception):
    """Raised inside a running preview (or a folder read) when [그만두기] was asked."""


def _stop_if(cancelled):
    if cancelled is not None and cancelled():
        raise PreviewCancelled()


class SyncError(ValueError):
    pass


def nfc(value):
    return unicodedata.normalize('NFC', value)


# ---------------------------------------------------------------- names

def name_key(name):
    """Comparable file name: NFC, case-folded, single spaces, no .parser/.md tail."""
    value = nfc(name).casefold()
    value = re.sub(r'\.parser\.md\Z', '', value)
    return re.sub(r'\s+', ' ', value).strip()


def name_variants(name):
    """The name with and without a leading year, since either side may carry it."""
    key = name_key(name)
    bare = re.sub(r'\A20\d\d\s+', '', key)
    return {key, bare}


def _wildcard_pattern(key):
    return re.compile(''.join('.' if c in WILDCARDS else re.escape(c) for c in key) + r'\Z')


def folder_key(name):
    """Folder comparison ignores spacing and year position."""
    value = nfc(name).casefold()
    value = YEAR.sub('', value)
    return re.sub(r'[\s,·]+', '', value)


def proposed_folder_name(name, parent_name, year):
    """Vault rule: the year comes first, e.g. '2026 (연구회) 고등학교 …'."""
    name = nfc(name)
    moved = re.fullmatch(r'(\([^)]*\))\s*(20\d\d)\s+(.*)', name)
    if moved:
        return f'{moved[2]} {moved[1]} {moved[3]}'
    if YEAR.match(name) or CATEGORY.match(name):
        return name
    if year and parent_name is not None and CATEGORY.match(nfc(parent_name)):
        return f'{year} {name}'
    return name


MASK = '○'
HANGUL_NAME = re.compile(r'[가-힣]{2,5}')


def mask_name(name):
    """Vault style: keep the first and last letter, hide the rest (이준서 -> 이○서)."""
    return name[0] + MASK if len(name) == 2 else name[0] + MASK * (len(name) - 2) + name[-1]


def apply_mask(text, names):
    """Hide each listed name wherever it appears, longest names first."""
    for name in sorted(names, key=len, reverse=True):
        text = text.replace(name, mask_name(name))
    return text


def note_stem(source_rel, mask_names=(), naming='same', naming_date=None, new_version_date=None):
    """File name (without .md) of the note made from one source document.

    같은 이름 / 이름_omniforge / 이름_날짜 by the pair's naming setting; a new version of a changed
    source adds _날짜 after that (이름_omniforge_2026-11-03). With date naming the date is already
    there, so it is not written twice. The fingerprint index never looks at names, so changing the
    setting later still recognizes the notes already in the vault.
    """
    stem = apply_mask(PurePosixPath(nfc(source_rel)).stem, mask_names)
    if naming == 'omniforge':
        stem += '_omniforge'
    elif naming == 'date' and naming_date:
        stem += '_' + naming_date
    if new_version_date and not (naming == 'date' and naming_date == new_version_date):
        stem += '_' + new_version_date
    return stem


def same_name_keys(source_rel, mask_names=()):
    """Note names (no .md) one source document is saved under by name alone: its own name, the name with
    the listed names hidden, and either with the _omniforge tail. Dated names and _2 copies are left out:
    those tails also end ordinary document names."""
    stem = PurePosixPath(nfc(source_rel)).stem
    names = {s + tail for s in (stem, apply_mask(stem, mask_names)) for tail in ('', '_omniforge')}
    # A save respells names the vault cannot hold (왜 배우는가? -> 왜 배우는가_--지문); look for that spelling too.
    return {name_key(n) for name in names for n in (name, _component(name, 16))}


def revealed_names(source_key, legacy_key):
    """Names an old note hid with ○/*: the Hangul run of the source name at those positions."""
    found = set()
    if len(source_key) != len(legacy_key):
        return found
    for index, char in enumerate(legacy_key):
        if char not in WILDCARDS:
            continue
        for match in HANGUL_NAME.finditer(source_key):
            if match.start() <= index < match.end() and match.end() - match.start() <= 4:
                found.add(match[0])
    return found


def source_year(source_root):
    for part in reversed(Path(source_root).parts):
        found = re.match(r'(20\d\d)(?!\d)', nfc(part))
        if found:
            return found[1]
    return None


# ---------------------------------------------------------------- roots

def _absolute_dir(value, code):
    if not isinstance(value, str) or not value or '\x00' in value or len(value) > 4096:
        raise SyncError(code)
    path = Path(value)
    if not path.is_absolute() or '..' in path.parts:
        raise SyncError(code)
    if path.is_symlink() or not path.is_dir():
        raise SyncError(code)
    return path


def validate_roots(source_root, target_root):
    source = _absolute_dir(source_root, 'VAULT_SYNC_SOURCE_INVALID')
    target = _absolute_dir(target_root, 'VAULT_SYNC_TARGET_INVALID')
    a, b = source.resolve(), target.resolve()
    if a == b or a.is_relative_to(b) or b.is_relative_to(a):
        raise SyncError('VAULT_SYNC_ROOTS_OVERLAP')
    return source, target


# -- 연습 폴더 (빌드 122): a first-time user can try the whole flow without pointing at their own documents.
PRACTICE_FOLDER = 'OmniForge 연습'
PRACTICE_FILES = {
    '연습 문서 1 - 수업 계획.md': '# 수업 계획 (연습 문서)\n\n이 문서는 OmniForge가 만든 연습용이에요. 지워도 괜찮아요.\n\n- 1주차: 단원 소개\n- 2주차: 모둠 활동\n- 3주차: 발표와 정리\n',
    '회의/연습 문서 2 - 회의 메모.md': '# 회의 메모 (연습 문서)\n\n이 문서는 OmniForge가 만든 연습용이에요. 지워도 괜찮아요.\n\n| 안건 | 정한 것 |\n| --- | --- |\n| 일정 | 다음 주 화요일 |\n| 준비물 | 발표 자료 |\n',
}


def practice_root(app):
    """Where the practice folders go: ~/Documents/OmniForge 연습 (a test host names its own place)."""
    return Path(getattr(app, 'practice_root', None) or Path.home() / 'Documents' / PRACTICE_FOLDER)


def make_practice(root):
    """Create root/원본 (two small notes) and root/볼트, and return the two folders.

    Nothing that is already there is replaced: folders are reused, a file that exists is left as it is.
    A symlink at any of the places written to is refused, so the write cannot be led elsewhere.
    """
    root = Path(root)
    if not root.is_absolute() or '..' in root.parts:
        raise SyncError('VAULT_SYNC_PRACTICE_INVALID')
    source, target = root / '원본', root / '볼트'
    created = []
    try:
        if not root.parent.is_dir():
            raise SyncError('VAULT_SYNC_PRACTICE_INVALID')
        for folder in (root, source, target, *sorted({(source / rel).parent for rel in PRACTICE_FILES})):
            if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
                raise SyncError('VAULT_SYNC_PRACTICE_INVALID')
            folder.mkdir(exist_ok=True)
        for rel, text in PRACTICE_FILES.items():
            try:
                fd = os.open(source / rel, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            except FileExistsError:
                continue
            with os.fdopen(fd, 'w', encoding='utf-8') as out:
                out.write(text)
            created.append(rel)
    except PermissionError:
        raise SyncError('VAULT_SYNC_PRACTICE_ACCESS_DENIED') from None
    except OSError:
        raise SyncError('VAULT_SYNC_PRACTICE_FAILED') from None
    return source, target, created


LAST_NOTES = 200   # notes of a finished save kept for the '지난 저장' line


def vault_base(target):
    """Nearest folder holding .obsidian; attachments go beside it, not inside notes."""
    for folder in (target, *target.parents):
        if (folder / '.obsidian').is_dir():
            return folder
    return target


def obsidian_vault(path):
    """The Obsidian vault folder containing path (a parent with .obsidian), or None."""
    try:
        path = Path(path)
        for folder in (path, *path.parents):
            if (folder / '.obsidian').is_dir():
                return folder
    except (OSError, ValueError):
        pass
    return None


def staging_root(app):
    """Where vault sync registers its own conversion libraries (one per folder pair)."""
    return Path(app.root).parent / 'vault-sync-output'


def owns_library_output(app, output_root):
    """A library vault sync registered: its queues belong to the 볼트 동기화 tab
    (own progress, [멈추기]·[이어하기], hidden names), not to 문서 변환 history."""
    if not isinstance(output_root, str) or not output_root:
        return False
    try:
        return Path(output_root).resolve().is_relative_to(staging_root(app).resolve())
    except (OSError, ValueError, RuntimeError):
        return False


def pair_id(source, target):
    return hashlib.sha256(f'{source}\0{target}'.encode()).hexdigest()[:32]


# ---------------------------------------------------------------- source scan

MAX_SCOPE_ITEMS = 2000


def validate_scope(scope):
    """The folders and files picked below the source folder (2026-12-24), or None for the whole folder.
    Relative paths in NFC, without repeats; an item below a picked folder is already covered and dropped."""
    if scope is None:
        return None
    if not isinstance(scope, list) or not scope or len(scope) > MAX_SCOPE_ITEMS:
        raise SyncError('VAULT_SYNC_SCOPE_INVALID')
    for value in scope:
        try:
            _relative(value)
        except SyncError:
            raise SyncError('VAULT_SYNC_SCOPE_INVALID') from None
    items = sorted({nfc(value) for value in scope}, key=lambda v: (v.count('/'), v))
    kept = []
    for value in items:
        if not any(value.startswith(parent + '/') for parent in kept):
            kept.append(value)
    return sorted(kept)


def _scope_starts(source, scope):
    """Where a scoped walk starts: (folder, None) for a picked folder, (parent folder, names) for picked files.
    A picked item that is gone, or reached through a link, refuses the scan: its documents must not silently
    drop out of the list."""
    starts, files, listed = [], {}, {}
    for rel in scope:
        path = source
        for part in rel.split('/'):
            # The disk may spell the name in the other Unicode form; open it as it is stored.
            try:
                if path not in listed:
                    listed[path] = {nfc(name): name for name in os.listdir(path)}
                names = listed[path]
            except PermissionError:
                raise SyncError('VAULT_SYNC_SOURCE_ACCESS_DENIED') from None
            except OSError:
                raise SyncError('VAULT_SYNC_SCOPE_MISSING') from None
            if part not in names:
                raise SyncError('VAULT_SYNC_SCOPE_MISSING')
            parent, path = path, path / names[part]
            if path.is_symlink():
                raise SyncError('VAULT_SYNC_SCOPE_MISSING')
        if path.is_dir():
            starts.append((path, None))
        elif path.is_file():
            files.setdefault(parent, set()).add(path.name)
        else:
            raise SyncError('VAULT_SYNC_SCOPE_MISSING')
    return starts + sorted(files.items())


def _folder_identity(path):
    info = os.stat(path, follow_symlinks=False)
    return (info.st_dev, info.st_ino)


def scan_source(source, extensions, cancelled=None, scope=None, result_folders=(), result_parts=None):
    """Walk the source tree read-only; return (documents, excluded, directories).
    scope (validate_scope): only the picked folders and files below source are read.
    result_folders: (st_dev, st_ino) of folders the app itself wrote earlier results into. The conversion scan
    leaves those out, so their files are listed as excluded ('earlier_result') instead of offered as documents:
    a document offered here that conversion will not take could never be saved (2026-12-26).
    result_parts: {NFC relative path: {(st_dev, st_ino, st_size, st_mtime_ns, st_ctime_ns)}} of files the app
    wrote beside its notes (library_export.authenticated_generated_assets). When the source is such a result
    folder the conversion scan leaves a file out while it still is exactly that file, so it is listed as
    excluded ('earlier_result_part') here too; an edited or replaced one stays a document on both sides."""
    allowed = set(extensions)
    documents, excluded, code_dirs, directories = [], [], set(), set()
    pending, seen = ([(source, None)] if scope is None else _scope_starts(source, scope)), 0
    chosen = {directory for directory, _ in pending}
    results, in_result = frozenset(tuple(pin) for pin in result_folders), set()
    parts = result_parts or {}
    if results:
        for directory in chosen:  # a picked folder or file may itself sit inside a result folder
            folder = directory
            while folder != source and folder != folder.parent:
                try:
                    if _folder_identity(folder) in results:
                        in_result.add(directory)
                        break
                except OSError:
                    break
                folder = folder.parent
    while pending:
        directory, only = pending.pop()
        _stop_if(cancelled)  # [그만두기] is heard between folders, and every 256 entries of one big folder
        try:
            entries = list(os.scandir(directory))
        except PermissionError:
            # The chosen folder itself is closed to the app (macOS folder access off): say so instead of
            # reading it as an empty folder. A closed folder further down is skipped as before.
            if directory in chosen:
                raise SyncError('VAULT_SYNC_SOURCE_ACCESS_DENIED') from None
            continue
        except OSError:
            continue
        for entry in entries:
            if only is not None and entry.name not in only:
                continue  # beside a picked file: not read, and not counted against the limit
            seen += 1
            if not seen % 256:
                _stop_if(cancelled)
            if seen > MAX_SOURCE_ENTRIES:
                raise SyncError('VAULT_SYNC_SOURCE_LIMIT')
            if entry.is_symlink():
                continue
            rel = Path(entry.path).relative_to(source).as_posix()
            if entry.name.startswith('.'):
                continue
            if entry.is_dir(follow_symlinks=False):
                if results:
                    try:
                        if directory in in_result or _folder_identity(entry.path) in results:
                            in_result.add(Path(entry.path))
                    except OSError:
                        pass
                pending.append((Path(entry.path), None))
                continue
            if not entry.is_file(follow_symlinks=False):
                continue
            ext = entry.name.rsplit('.', 1)[-1].lower() if '.' in entry.name else ''
            parent = posixpath.dirname(rel)
            if ext in CODE_EXTENSIONS:
                code_dirs.add(parent)
            info = entry.stat(follow_symlinks=False)
            row = {'rel': rel, 'ext': ext, 'bytes': info.st_size,
                   'stamp': [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]}
            if directory in in_result:
                excluded.append({**row, 'reason': 'earlier_result'})
            elif parts and tuple(row['stamp']) in parts.get(nfc(rel), ()):
                excluded.append({**row, 'reason': 'earlier_result_part'})
            elif entry.name.startswith('~$'):
                excluded.append({**row, 'reason': 'office_temp'})
            elif ext not in allowed:
                excluded.append({**row, 'reason': 'unsupported' if ext not in SUPPORTED else 'not_selected'})
            elif ext in WEB_DOCUMENTS and _in_saved_page_folder(parent):
                excluded.append({**row, 'reason': 'web_page_parts'})
            elif info.st_size == 0:
                excluded.append({**row, 'reason': 'empty'})
            else:
                documents.append(row)
    # Text files that live with program code (README, requirements.txt) are not documents.
    def in_code_folder(rel):
        parent = posixpath.dirname(rel)
        while True:
            if parent in code_dirs:
                return True
            if not parent:
                return False
            parent = posixpath.dirname(parent)
    kept = []
    for row in documents:
        if row['ext'] in TEXT_IN_CODE and in_code_folder(row['rel']):
            excluded.append({**row, 'reason': 'code_folder'})
        else:
            kept.append(row)
            parent = posixpath.dirname(row['rel'])
            while parent:
                directories.add(parent)
                parent = posixpath.dirname(parent)
    kept.sort(key=lambda r: r['rel'])
    excluded.sort(key=lambda r: r['rel'])
    return kept, excluded, directories


def file_sha256(path, stamp, cancelled=None):
    checksum = hashlib.sha256()
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        before = os.fstat(fd)
        while chunk := os.read(fd, 1024 * 1024):
            _stop_if(cancelled)  # one very large file stops within a megabyte, not at its end
            checksum.update(chunk)
        after = os.fstat(fd)
    finally:
        os.close(fd)
    current = [after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns]
    if current != stamp or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise SyncError('VAULT_SYNC_SOURCE_CHANGED')
    return checksum.hexdigest()


# ---------------------------------------------------------------- vault index

def parse_frontmatter(head):
    """Flat 'key: value' frontmatter only; values may be JSON/YAML quoted strings."""
    if not head.startswith('---'):
        return None
    match = re.match(r'---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)', head, re.S)
    if not match:
        return None
    values = {}
    for line in match[1].splitlines():
        if ':' not in line or line[:1] in (' ', '\t', '-', '#'):
            continue
        key, value = line.split(':', 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] == '"':
            try:
                value = json.loads(value)
            except ValueError:
                value = value[1:-1]
        elif len(value) >= 2 and value[0] == value[-1] == "'":
            value = value[1:-1].replace("''", "'")
        values[key.strip()] = value if isinstance(value, str) else str(value)
    return values


def index_vault(target, cancelled=None):
    """Read-only index of Markdown notes below target (frontmatter head only)."""
    notes, stamps, folders, parts = [], [], set(), []
    pending, seen = [target], 0
    while pending:
        directory = pending.pop()
        _stop_if(cancelled)  # [그만두기] is heard between folders, and every 256 entries of one big folder
        try:
            entries = list(os.scandir(directory))
        except PermissionError:
            # The chosen folder itself is closed to the app (macOS folder access off): say so instead of
            # reading it as an empty folder. A closed folder further down is skipped as before.
            if directory is target:
                raise SyncError('VAULT_SYNC_TARGET_ACCESS_DENIED') from None
            continue
        except OSError:
            continue
        for entry in entries:
            seen += 1
            if not seen % 256:
                _stop_if(cancelled)
            if seen > MAX_VAULT_ENTRIES:
                raise SyncError('VAULT_SYNC_TARGET_LIMIT')
            if entry.name.startswith('.') or entry.is_symlink():
                continue
            rel = nfc(Path(entry.path).relative_to(target).as_posix())
            if entry.is_dir(follow_symlinks=False):
                if not entry.name.endswith(('.assets', '_images')) and nfc(entry.name) != FAILED_FOLDER:
                    folders.add(rel)
                    pending.append(Path(entry.path))
                continue
            if not entry.name.lower().endswith('.md') or not entry.is_file(follow_symlinks=False):
                continue
            info = entry.stat(follow_symlinks=False)
            stamps.append([rel, info.st_size, info.st_mtime_ns])
            try:
                with open(entry.path, 'rb') as handle:
                    head = handle.read(MAX_HEAD).decode('utf-8', 'replace')
            except OSError:
                continue
            meta = parse_frontmatter(head) or {}
            # A document saved as several notes is stood for by its first note alone (written last,
            # so it exists only when the whole set does); the later parts are not documents of their own.
            if PART_MARK.fullmatch(meta.get('나눔', '')) and not meta['나눔'].startswith('1/'):
                parts.append(rel)
                continue
            note = {'path': rel, 'dir': posixpath.dirname(rel)}
            sha = str(meta.get('원본sha256', '')).lower()
            if HEX64.fullmatch(sha):
                note['sha256'] = sha
            for key in ('원본경로', 'original_filename'):
                if meta.get(key):
                    note.setdefault('origin', nfc(meta[key]))
            if meta.get('변환시각'):
                note['converted_at'] = meta['변환시각']
            if 'sha256' in note or 'origin' in note:
                notes.append(note)
    stamps.sort()
    return {'notes': notes, 'folders': sorted(folders), 'stamps': stamps, 'parts': sorted(parts)}


# ---------------------------------------------------------------- folders

def propose_folders(directories, source, target_folders, saved, mask_names=()):
    """Source folder -> vault folder proposals, parents first. New folder names hide listed names."""
    year = source_year(source)
    target_set = set(target_folders)
    children = {}
    for folder in target_folders:
        children.setdefault(posixpath.dirname(folder), []).append(folder)
    by_depth_key = {}
    for folder in target_folders:
        depth = folder.count('/')
        by_depth_key.setdefault((depth, folder_key(posixpath.basename(folder))), []).append(folder)
    result = {}
    for rel in sorted(directories, key=lambda d: (d.count('/'), d)):
        key = nfc(rel)
        name = posixpath.basename(key)
        parent_src = posixpath.dirname(key)
        parent = result[parent_src]['vault'] if parent_src else ''
        parent_name = posixpath.basename(parent_src) if parent_src else None
        if key in saved:
            # A confirmed folder that does not exist yet is still created with names hidden.
            vault = saved[key] if saved[key] in target_set else apply_mask(saved[key], mask_names)
            result[key] = {'source': key, 'vault': vault, 'status': 'saved', 'candidates': []}
            continue
        joined = posixpath.join(parent, name) if parent else name
        siblings = children.get(parent, [])
        exact = [f for f in siblings if folder_key(posixpath.basename(f)) == folder_key(name)]
        # Yearly activities share a name; keep the one from the same year.
        wanted = _folder_year(name) or (year if parent_name is not None and CATEGORY.match(nfc(parent_name)) else None)
        if len(exact) > 1 and wanted:
            same_year = [f for f in exact if _folder_year(posixpath.basename(f)) == wanted]
            if len(same_year) == 1:
                exact = same_year
        if joined in target_set:
            result[key] = {'source': key, 'vault': joined, 'status': 'same', 'candidates': []}
        elif len(exact) == 1:
            result[key] = {'source': key, 'vault': exact[0], 'status': 'auto', 'candidates': []}
        else:
            proposal = apply_mask(proposed_folder_name(name, parent_name, year), mask_names)
            new = posixpath.join(parent, proposal) if parent else proposal
            # Same name in another category (moved folder) or a close spelling.
            moved = [f for f in by_depth_key.get((joined.count('/'), folder_key(name)), []) if f not in exact]
            close = sorted(siblings, key=lambda f: -difflib.SequenceMatcher(
                None, folder_key(name), folder_key(posixpath.basename(f))).ratio())
            close = [f for f in close if difflib.SequenceMatcher(
                None, folder_key(name), folder_key(posixpath.basename(f))).ratio() >= 0.6]
            candidates = list(dict.fromkeys(exact + moved + close))
            if wanted:
                candidates = [f for f in candidates if _folder_year(posixpath.basename(f)) in (wanted, None)]
            candidates = candidates[:5]
            # The best same-year candidate is the default, still to be confirmed.
            result[key] = {'source': key, 'vault': candidates[0] if candidates else new,
                           'status': 'review' if candidates else 'new',
                           'candidates': candidates + ([new] if candidates else []), 'proposed_new': new}
    return result


def _folder_year(name):
    found = YEAR.search(nfc(name))
    return found[1] if found else None


def _unsettled(folder, folders):
    """True when this folder or any parent still waits for the user's pairing."""
    while folder:
        if folders[folder]['status'] == 'review':
            return True
        folder = posixpath.dirname(folder)
    return False


def _vault_dir(rel, folders):
    parent = nfc(posixpath.dirname(rel))
    return folders[parent]['vault'] if parent else ''


# ---------------------------------------------------------------- classification

def _related(note_dir, vault_dir):
    if not vault_dir:
        return note_dir == ''
    # Same folder, a subfolder of it, or (below category level) one of its parents.
    return (note_dir == vault_dir or note_dir.startswith(vault_dir + '/')
            or (vault_dir.startswith(note_dir + '/') and note_dir.count('/') >= 1))


def classify(source, documents, hashes, index, folders, pairs, mask_names=(), failures=None,
             naming='same', naming_date=None, skip_same_name=False):
    """Assign each document one status. hashes: rel -> sha256.

    A same-named legacy note in another activity folder is only a question
    when this document's own vault folder is not settled yet.

    skip_same_name: a document nothing else matched is 'exists' when exactly one note below the vault folder
    carries its name (any folder, frontmatter or not). Contents are not compared. More than one such note, a
    note made from another file format, or one note for two different documents is a question ('review').
    """
    origin_prefix = nfc(source.name)
    by_sha, by_origin, by_masked_origin = {}, {}, {}
    legacy_exact, legacy_wild = {}, []
    for note in index['notes']:
        if 'sha256' in note:
            by_sha.setdefault(note['sha256'], []).append(note)
            if 'origin' in note:
                by_origin.setdefault(note['origin'], []).append(note)
                by_masked_origin.setdefault(apply_mask(note['origin'], mask_names), []).append(note)
            continue
        if 'origin' not in note:
            continue
        for key in name_variants(posixpath.basename(note['origin'])):
            if any(c in key for c in WILDCARDS):
                legacy_wild.append((_wildcard_pattern(key), note))
            else:
                legacy_exact.setdefault(key, []).append(note)
    stamped = {note['path']: note for note in index['notes']}
    # A decided pair may name any note of the vault, also one without OmniForge frontmatter.
    note_paths = set(stamped) | {stamp[0] for stamp in index['stamps']}
    by_name = {}
    if skip_same_name:
        # A note that is a listed document's by fingerprint or by origin path (plain or with names hidden)
        # already stands for that document, and the later notes of a split document stand for nothing.
        listed = set(hashes.values())
        listed_origins = {origin_prefix + '/' + nfc(row['rel']) for row in documents}
        listed_origins |= {apply_mask(o, mask_names) for o in listed_origins}
        later_parts = set(index.get('parts', ()))
        for stamp in index['stamps']:
            note = stamped.get(stamp[0], {})
            if (note.get('sha256') not in listed and note.get('origin') not in listed_origins
                    and stamp[0] not in later_parts):
                by_name.setdefault(name_key(PurePosixPath(stamp[0]).stem), []).append(stamp[0])
    failures = failures or {}
    learned = set()
    # Hidden names can make two people's paths look alike (이준서·이민서 -> 이○서).
    masked_sources = {}
    for row in documents:
        key = apply_mask(origin_prefix + '/' + nfc(row['rel']), mask_names)
        masked_sources[key] = masked_sources.get(key, 0) + 1
    items = []
    for row in documents:
        rel, sha = row['rel'], hashes[row['rel']]
        vault_dir = _vault_dir(rel, folders)
        parent = nfc(posixpath.dirname(rel))
        settled = not parent or (folders[parent]['status'] in ('same', 'auto', 'saved')
                                 and not _unsettled(parent, folders))
        item = {'rel': rel, 'ext': row['ext'], 'bytes': row['bytes'], 'sha256': sha,
                'vault_dir': vault_dir, 'candidates': []}
        origin = origin_prefix + '/' + nfc(rel)
        masked = apply_mask(origin, mask_names)
        pair = pairs.get(nfc(rel))
        if pair is not None and pair.get('skip') and pair.get('sha256') == sha:
            item.update(status='skipped', basis='decided_skip')
        elif sha in by_sha:
            item.update(status='exists', basis='hash', note=by_sha[sha][0]['path'])
        elif pair is not None and pair.get('note') is None:
            item.update(status='new', basis='decided_new')
        elif pair is not None and pair['note'] in note_paths:
            same = pair.get('sha256') in (None, sha)
            item.update(status='exists' if same else 'changed', basis='decided_pair', note=pair['note'])
        elif origin in by_origin:
            latest = max(by_origin[origin], key=lambda n: n.get('converted_at', ''))
            item.update(status='changed', basis='origin_path', note=latest['path'])
        elif masked != origin and masked in by_masked_origin:
            notes = by_masked_origin[masked]
            # Only a note saved with this very hidden path, for the only source that hides to it,
            # is the same document; anything else may be another person and needs a decision.
            if masked_sources[masked] == 1 and {n['origin'] for n in notes} == {masked}:
                latest = max(notes, key=lambda n: n.get('converted_at', ''))
                item.update(status='changed', basis='origin_path', note=latest['path'])
            else:
                item.update(status='review', basis='masked_origin_ambiguous',
                            candidates=sorted(n['path'] for n in notes)[:8])
        else:
            keys = name_variants(posixpath.basename(rel))
            found = {}
            for key in keys:
                for note in legacy_exact.get(key, []):
                    found[note['path']] = ('legacy_name', note)
            if not found:
                for pattern, note in legacy_wild:
                    for key in keys:
                        if pattern.match(key):
                            found[note['path']] = ('legacy_wildcard', note)
                            legacy = next((k for k in name_variants(posixpath.basename(note['origin']))
                                           if len(k) == len(key)), None)
                            learned |= revealed_names(key, legacy) if legacy else set()
            local = [v for v in found.values() if v[1]['dir'] == vault_dir]
            if not local:
                local = [v for v in found.values() if _related(v[1]['dir'], vault_dir)]
            # Two notes made from the very same old origin are one document converted twice.
            if len(local) > 1 and len({v[1]['origin'] for v in local}) == 1:
                local = sorted(local, key=lambda v: v[1]['path'])[:1]
            if len(local) == 1:
                item.update(status='exists', basis=local[0][0], note=local[0][1]['path'])
            elif local or (found and not settled):
                item.update(status='review', basis='legacy_ambiguous',
                            candidates=sorted(v[1]['path'] for v in (local or found.values()))[:8])
            elif found:
                item.update(status='new', basis='name_elsewhere', candidates=sorted(found)[:3])
            else:
                item.update(status='new', basis='no_match')
            named = sorted({p for key in same_name_keys(rel, mask_names) for p in by_name.get(key, [])})
            if named and item['status'] == 'new':
                other_format = any(PurePosixPath(stamped[p]['origin']).suffix.lower().lstrip('.') != str(row['ext']).lower()
                                   for p in named if 'origin' in stamped.get(p, {}))
                if len(named) == 1 and not other_format:
                    item.update(status='exists', basis='same_name', note=named[0], candidates=[])
                else:
                    item.update(status='review', basis='same_name_other_format' if other_format else 'same_name_ambiguous',
                                candidates=named[:8])
        if item['status'] in ('new', 'changed'):
            item['note_name'] = note_stem(rel, mask_names, naming, naming_date) + '.md'
            failure = failures.get((nfc(rel), sha))
            if failure:
                item['last_failure'] = failure['error']
                if failure.get('reason'):
                    item['last_failure_reason'] = failure['reason']
        items.append(item)
    # One legacy note can stand for only one source document.
    claimed = {}
    for item in items:
        if item['status'] == 'exists' and (item['basis'].startswith('legacy') or item['basis'] == 'same_name'):
            claimed.setdefault(item['note'], []).append(item)
    for group in claimed.values():
        # Byte-identical copies in two source folders are the same document.
        if len(group) > 1 and len({item['sha256'] for item in group}) > 1:
            for item in group:
                item.update(status='review', basis='legacy_shared', candidates=[item.pop('note')])
    # A note found by name alone is not this document's when another document already has it for a
    # stronger reason (a decided pair, an old origin): ask instead of leaving the document out.
    holders = {}
    for item in items:
        if item['status'] in ('exists', 'changed') and item.get('note') and item['basis'] != 'same_name':
            holders.setdefault(item['note'], set()).add(item['sha256'])
    for item in items:
        if item['status'] == 'exists' and item['basis'] == 'same_name' and holders.get(item['note'], set()) - {item['sha256']}:
            item.update(status='review', basis='legacy_shared', candidates=[item.pop('note')])
    # A second identical copy among new documents would only duplicate a note.
    first = {}
    for item in items:
        if item['status'] == 'new':
            if item['sha256'] in first:
                item['duplicate_of'] = first[item['sha256']]
            else:
                first[item['sha256']] = item['rel']
    return items, sorted(learned - set(mask_names))


def fingerprint(source_docs, excluded, index, settings_version, extensions):
    payload = {'documents': [[r['rel'], r['stamp']] for r in source_docs],
               'excluded': [[r['rel'], r['reason']] for r in excluded],
               'vault': index['stamps'], 'folders': index['folders'],
               'settings': settings_version, 'extensions': sorted(extensions)}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


# ---------------------------------------------------------------- settings store

class Store:
    """Versioned, create-only settings per (source, target) pair."""

    def __init__(self, root, pair):
        self.folder = Path(root) / 'vault-sync' / pair
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)

    def versions(self):
        return sorted(int(p.name[9:13]) for p in self.folder.glob('settings-[0-9][0-9][0-9][0-9].json'))

    def load(self):
        versions = self.versions()
        if not versions:
            return 0, json.loads(json.dumps(DEFAULT_SETTINGS))
        data = json.loads((self.folder / f'settings-{versions[-1]:04d}.json').read_text())
        if data.get('schema') != SCHEMA:
            raise SyncError('VAULT_SYNC_SETTINGS_INVALID')
        # Settings saved before name masking existed keep working with its defaults.
        settings = {**json.loads(json.dumps(DEFAULT_SETTINGS)), **data['settings']}
        # Settings saved before web documents were on by default get them once. A later save carries the mark,
        # so switching them off afterwards stays off.
        if not data.get('html_offered') and isinstance(settings.get('extensions'), list):
            settings['extensions'] = settings['extensions'] + [e for e in ('html', 'htm') if e not in settings['extensions']]
        return versions[-1], settings

    def save(self, expected, settings):
        from . import convert as core
        current, _ = self.load()
        if expected != current:
            raise SyncError('VAULT_SYNC_SETTINGS_STALE')
        version = current + 1
        if version > 9999:
            raise SyncError('VAULT_SYNC_SETTINGS_LIMIT')
        core.write_new(self.folder / f'settings-{version:04d}.json',
                       {'schema': SCHEMA, 'version': version, 'saved_at': _now(), 'html_offered': True, 'settings': settings})
        return version

    def published(self, key):
        path = self.folder / 'published' / f'{key}.json'
        return json.loads(path.read_text()) if path.is_file() else None

    def record_published(self, key, value):
        from . import convert as core
        (self.folder / 'published').mkdir(exist_ok=True, mode=0o700)
        core.write_new(self.folder / 'published' / f'{key}.json', value)

    def record_failure(self, rel, sha, error, reason=None):
        """Remember a conversion failure for this exact source version (first record wins).
        reason is the library's own failure code (PASSWORD_REQUIRED, OCR_REQUIRED_...), when known."""
        from . import convert as core
        folder = self.folder / 'failures'
        folder.mkdir(exist_ok=True, mode=0o700)
        key = hashlib.sha256(f'{nfc(rel)}\0{sha}'.encode()).hexdigest()[:32]
        row = {'schema': SCHEMA, 'rel': nfc(rel), 'sha256': sha, 'error': error, 'recorded_at': _now()}
        if reason:
            row['reason'] = reason
        try:
            core.write_new(folder / f'{key}.json', row)
        except FileExistsError:
            # A record from before reasons were kept stays as is; the reason goes beside it once.
            if reason and 'reason' not in self._failure_row(folder / f'{key}.json'):
                try:
                    core.write_new(folder / f'{key}-reason.json', row)
                except FileExistsError:
                    pass

    @staticmethod
    def _failure_row(path):
        try:
            row = json.loads(path.read_text())
            return row if isinstance(row, dict) else {}
        except (OSError, ValueError):
            return {}

    def last_job(self, name='last-job.json'):
        try:
            data = json.loads((self.folder / name).read_text())
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) and data.get('schema') == SCHEMA else None

    def last_finished(self):
        """The newest finished save of this pair with the notes it wrote; a later stopped save does not replace it."""
        return self.last_job('last-finished.json')

    def record_last_job(self, value, name='last-job.json'):
        """The newest sync job of this pair, so a stopped one can be resumed after the app restarts.
        App state only; replaced atomically like the hash cache."""
        temp = self.folder / f'.last-job-{uuid.uuid4().hex}.tmp'
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'w') as handle:
            json.dump({'schema': SCHEMA, **value}, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, self.folder / name)

    def failures(self):
        """{(rel, sha256): {'error', 'reason'}}; records without a reason (older ones) read as reason None."""
        result = {}
        folder = self.folder / 'failures'
        if folder.is_dir():
            # Plain records first ('-' sorts before '.', so '<key>-reason.json' would come first).
            paths = sorted(folder.glob('*.json'), key=lambda p: (p.name.endswith('-reason.json'), p.name))
            for path in paths[:20000]:
                try:
                    row = json.loads(path.read_text())
                    key = (row['rel'], row['sha256'])
                    reason = row.get('reason')
                    reason = reason if isinstance(reason, str) and FAILURE_REASON.fullmatch(reason) else None
                    if key not in result:
                        result[key] = {'error': row['error'], 'reason': reason}
                    elif reason and not result[key]['reason']:
                        result[key]['reason'] = reason
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    continue
        return result


class HashCache:
    """Remembered source fingerprints keyed by device/inode/size/times; app-owned state only."""

    LIMIT = 200000

    def __init__(self, root):
        self.path = Path(root) / 'vault-sync' / 'hash-cache.json'
        self.values = None
        self.lock = threading.Lock()

    def _load(self):
        if self.values is None:
            try:
                data = json.loads(self.path.read_text())
                self.values = {k: v for k, v in data.get('hashes', {}).items()
                               if isinstance(v, str) and HEX64.fullmatch(v)} if data.get('schema') == SCHEMA else {}
            except (OSError, ValueError, AttributeError):
                self.values = {}
        return self.values

    @staticmethod
    def key(stamp):
        return ':'.join(str(v) for v in stamp)

    def get(self, stamp):
        with self.lock:
            return self._load().get(self.key(stamp))

    def put(self, stamp, value):
        with self.lock:
            self._load()[self.key(stamp)] = value

    def save(self, keep):
        """Write only the stamps seen in the latest preview, replacing the cache file atomically."""
        with self.lock:
            values = self._load()
            kept = {k: values[k] for k in (self.key(s) for s in keep) if k in values}
            kept = dict(list(kept.items())[:self.LIMIT])
            self.values = kept
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            temp = self.path.with_name(f'.hash-cache-{uuid.uuid4().hex}.tmp')
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'w') as handle:
                json.dump({'schema': SCHEMA, 'hashes': kept}, handle)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, self.path)


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec='seconds')


def validate_settings(settings, target_folders=None):
    if (not isinstance(settings, dict) or not {'folders', 'pairs', 'extensions'} <= set(settings)
            or set(settings) - set(DEFAULT_SETTINGS)):
        raise SyncError('VAULT_SYNC_SETTINGS_INVALID')
    folders, pairs, extensions = settings['folders'], settings['pairs'], settings['extensions']
    names = settings.get('mask_names', [])
    body = settings.get('mask_body', True)
    if (not isinstance(names, list) or len(names) > 200 or type(body) is not bool
            or any(not isinstance(n, str) or not HANGUL_NAME.fullmatch(n) for n in names)
            or len(set(names)) != len(names)):
        raise SyncError('VAULT_SYNC_MASK_NAMES_INVALID')
    if not isinstance(folders, dict) or not isinstance(pairs, dict) or not isinstance(extensions, list):
        raise SyncError('VAULT_SYNC_SETTINGS_INVALID')
    if len(folders) > 5000 or len(pairs) > 20000:
        raise SyncError('VAULT_SYNC_SETTINGS_LIMIT')
    for key, value in folders.items():
        _relative(key)
        _relative(value)
    for key, value in pairs.items():
        _relative(key)
        if not isinstance(value, dict) or set(value) - {'note', 'sha256', 'skip'}:
            raise SyncError('VAULT_SYNC_SETTINGS_INVALID')
        if 'skip' in value and (value['skip'] is not True or 'note' in value
                                or not HEX64.fullmatch(str(value.get('sha256')))):
            raise SyncError('VAULT_SYNC_SETTINGS_INVALID')
        if value.get('note') is not None:
            _relative(value['note'])
        if value.get('sha256') is not None and not HEX64.fullmatch(str(value['sha256'])):
            raise SyncError('VAULT_SYNC_SETTINGS_INVALID')
    if any(e not in SUPPORTED for e in extensions) or len(set(extensions)) != len(extensions):
        raise SyncError('VAULT_SYNC_EXTENSIONS_INVALID')
    naming = settings.get('naming', 'same')
    if naming not in NAMING:
        raise SyncError('VAULT_SYNC_NAMING_INVALID')
    rule_set, risky = settings.get('mask_rule_set', ''), settings.get('mask_rule_risky', False)
    if (not isinstance(rule_set, str) or (rule_set and not RULE_SET_ID.fullmatch(rule_set))
            or type(risky) is not bool):
        raise SyncError('VAULT_SYNC_MASK_RULES_INVALID')
    same_name = settings.get('skip_same_name', True)
    if type(same_name) is not bool:
        raise SyncError('VAULT_SYNC_SETTINGS_INVALID')
    return {'folders': {nfc(k): nfc(v) for k, v in folders.items()},
            'pairs': {nfc(k): v for k, v in pairs.items()}, 'extensions': list(extensions),
            'mask_names': [nfc(n) for n in names], 'mask_body': body, 'naming': naming,
            'mask_rule_set': rule_set, 'mask_rule_risky': risky, 'skip_same_name': same_name}


def select_mask_rules(rules, risky):
    """The rules of a saved set that 변환하면서 가리기 applies: every mask rule when risky is on,
    otherwise only the kinds with few false hits. Returns (applied, skipped_kinds)."""
    from .markdown_batch import RISKY_MASK_KINDS, _is_mask_rule
    if not all(_is_mask_rule(r) for r in rules):
        raise SyncError('VAULT_SYNC_MASK_RULES_INVALID')  # a find/replace set belongs to MD 일괄 정리, not here
    applied = [r for r in rules if risky or r.get('pattern_kind') not in RISKY_MASK_KINDS]
    skipped = sorted({r.get('pattern_kind') for r in rules if r not in applied})
    return applied, skipped


def masked_summary(counts):
    """'휴대전화 2 · 이메일 1' for the note's frontmatter and the screen; '없음' when nothing was hidden."""
    from .markdown_batch import MASK_KIND_LABELS
    order = list(MASK_KIND_LABELS)
    kinds = sorted(counts, key=lambda k: (order.index(k) if k in order else len(order), k))
    return ' · '.join(f'{MASK_KIND_LABELS.get(k, k)} {counts[k]}' for k in kinds) or '없음'


def _relative(value):
    if (not isinstance(value, str) or not value or len(value) > 1024 or value.startswith('/')
            or '\\' in value or any(ord(c) < 32 for c in value)):
        raise SyncError('VAULT_SYNC_PATH_INVALID')
    parts = value.split('/')
    if any(p in ('', '.', '..') or p.startswith('.') for p in parts):
        raise SyncError('VAULT_SYNC_PATH_INVALID')
    return value


# ---------------------------------------------------------------- vault writes

def _open_dir(base_fd, parts, create):
    fd = os.dup(base_fd)
    try:
        for part in parts:
            if create:
                try:
                    os.mkdir(part, 0o755, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def _exists(base_fd, rel):
    parts = rel.split('/')
    try:
        fd = _open_dir(base_fd, parts[:-1], False)
    except FileNotFoundError:
        return False
    try:
        os.stat(parts[-1], dir_fd=fd, follow_symlinks=False)
        return True
    except FileNotFoundError:
        return False
    finally:
        os.close(fd)


def _write_new(base_fd, rel, data):
    """Create-only write; an existing name raises FileExistsError and is left untouched."""
    parts = _relative(rel).split('/')
    fd = _open_dir(base_fd, parts[:-1], True)
    try:
        out = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=fd)
        with os.fdopen(out, 'wb') as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        check = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
        with os.fdopen(check, 'rb') as handle:
            if hashlib.sha256(handle.read()).hexdigest() != hashlib.sha256(data).hexdigest():
                raise SyncError('VAULT_SYNC_WRITE_MISMATCH')
    finally:
        os.close(fd)


def _free_name(base_fd, folder, stem, ext, taken):
    """First unused '<stem><ext>', then '<stem>_2<ext>', ... in folder."""
    for index in range(1, 1000):
        name = stem + ('' if index == 1 else f'_{index}') + ext
        rel = posixpath.join(folder, name) if folder else name
        if rel.casefold() not in taken and not _exists(base_fd, rel):
            taken.add(rel.casefold())
            return rel
    raise SyncError('VAULT_SYNC_NAME_LIMIT')


def _component(value, reserve=0):
    from .library_export import _visible_component
    return _visible_component(value, max_bytes=255 - reserve)


MD_LINK = re.compile(r'(!?)\[([^\]\n]*)\]\((<[^>\n]*>|[^)\s]*)\)')


def rewrite_links(text, note_from, moves, dropped):
    """Rewrite note-relative links: moved targets get new paths, dropped ones become plain text.

    note_from: staging note path; moves: staging path -> (new path relative to note dir).
    """
    from .obsidian_export import segments
    from .link_paths import destination as link_destination
    base = posixpath.dirname(note_from)

    def resolve(raw):
        inner = raw[1:-1] if raw.startswith('<') and raw.endswith('>') else raw
        parts = urlsplit(inner)
        if parts.scheme or parts.netloc or not parts.path:
            return None, ''
        return posixpath.normpath(posixpath.join(base, unquote(parts.path))), parts.fragment

    def markdown(match):
        bang, label, raw = match.groups()
        target, fragment = resolve(raw)
        if target in moves:
            new = link_destination(moves[target]) + ('#' + fragment if fragment else '')
            return f'{bang}[{label}](<{new}>)' if raw.startswith('<') else f'{bang}[{label}]({new})'
        if target in dropped:
            return label
        return match[0]

    def html(match):
        target, fragment = resolve(match[3])
        if target in moves:
            return match[1] + match[2] + quote(moves[target], safe='/.-_') + ('#' + fragment if fragment else '') + match[4]
        return match[0]

    parts = []
    for code, part in segments(text):
        if not code:
            part = MD_LINK.sub(markdown, part)
            part = re.sub(r'(?i)(\b(?:src|href)\s*=\s*)(["\'])([^"\']*)(\2)', html, part)
        parts.append(part)
    return ''.join(parts)


def add_provenance(text, values):
    """Append provenance keys to the leading frontmatter, or create one."""
    lines = ''.join(f'{key}: {json.dumps(value, ensure_ascii=False)}\n' for key, value in values.items())
    match = re.match(r'---\n(.*?\n)?---\n', text, re.S)
    if match:
        body = match[1] or ''
        return '---\n' + body + lines + '---\n' + text[match.end():]
    return '---\n' + lines + '---\n\n' + text


def publish_document(*, staging, receipt, target, base, vault_dir, source_name, source_rel,
                     source_sha, new_version_date=None, converted_at=None, mask_names=(), mask_body=True,
                     naming='same', naming_date=None, mask_rules=(), mask_rule_set=None, part=None):
    """Copy one verified staging package into the vault; returns created paths.

    part (one note of a document saved as several): {'index', 'count', 'first_page', 'last_page',
    'note_rel' (the name reserved for it), 'previous', 'next' (neighbouring note names or None)}.

    Nothing existing is opened for writing. The note is written last so a
    partial failure leaves only attachments, never a note with broken links.
    mask_rules (변환하면서 가리기): saved ② mask rules applied to the note text after the listed
    names; how many places each kind hid goes into the frontmatter (가린곳) and the result.
    """
    from .library_export import _verify_file
    target_rel = Path(target).relative_to(base).as_posix() if Path(target) != Path(base) else ''
    note_from = receipt['note_path']
    files = {item['path']: item for item in receipt['files']}
    if note_from not in files:
        raise SyncError('VAULT_SYNC_NOTE_MISSING')
    payload = {}
    for name, item in files.items():
        if '/기록_/' in '/' + name or name.endswith('/EXPORT.json'):
            continue
        sink = _Sink()
        _verify_file(staging, item, sink=sink)
        payload[name] = sink.data()
    dropped = set(files) - set(payload)
    stem_from = PurePosixPath(note_from).stem
    stem = note_stem(source_rel, mask_names, naming, naming_date, new_version_date)
    base_fd = os.open(str(base), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        taken = set()
        notes_folder = posixpath.join(target_rel, vault_dir) if target_rel else vault_dir
        if part is None:
            note_rel = _free_name(base_fd, notes_folder, _component(stem, 16), '.md', taken)
        else:
            note_rel = part['note_rel']
            taken.add(note_rel.casefold())
        new_stem = PurePosixPath(note_rel).stem
        planned = {}
        for name in sorted(payload):
            if name == note_from:
                continue
            leaf = PurePosixPath(name).name
            tail = leaf[len(stem_from):] if leaf.startswith(stem_from) else '_' + leaf
            ext = PurePosixPath(leaf).suffix
            root = '_images' if ext.lower() in IMAGE_EXTENSIONS else '_attachments'
            folder = posixpath.join(root, notes_folder) if notes_folder else root
            planned[name] = _free_name(base_fd, folder, _component(new_stem + tail[:-len(ext)] if ext else new_stem + tail, 16), ext, taken)
        note_dir = posixpath.dirname(note_rel)
        moves = {name: posixpath.relpath(rel, note_dir or '.') for name, rel in planned.items()}
        text = rewrite_links(payload[note_from].decode('utf-8'), note_from, moves, dropped)
        if mask_names:
            text = apply_mask(text, mask_names) if mask_body else _mask_frontmatter(text, mask_names)
        provenance = {'원본경로': apply_mask(source_name + '/' + nfc(source_rel), mask_names),
                      '원본sha256': source_sha,
                      '변환시각': converted_at or _now(),
                      '볼트동기화': 'OmniForge'}
        masked = None
        if mask_rules:
            from .markdown_batch import apply_mask_rules
            text, masked = apply_mask_rules(text, list(mask_rules))
            provenance['가림규칙'] = (mask_rule_set or {}).get('name') or '규칙 세트'
            provenance['가린곳'] = masked_summary(masked)
        if part is not None:
            provenance['나눔'] = f"{part['index']}/{part['count']}"
            provenance['나눔쪽'] = f"{part['first_page']}-{part['last_page']}"
            text = _with_part_line(text, part)
        text = add_provenance(text, provenance)
        created = []
        for name, rel in planned.items():
            _write_new(base_fd, rel, payload[name])
            created.append(rel)
        note_bytes = text.encode('utf-8')
        if len(note_bytes) > MAX_NOTE_BYTES:
            raise SyncError('VAULT_SYNC_NOTE_TOO_LARGE')
        _write_new(base_fd, note_rel, note_bytes)
        result = {'note': note_rel, 'attachments': created,
                  'note_sha256': hashlib.sha256(note_bytes).hexdigest()}
        if masked is not None:
            result['masked'] = masked
        return result
    finally:
        os.close(base_fd)


def part_names(base, target, vault_dir, stem, count):
    """Free note names '<stem> (1).md' ... '<stem> (count).md' for one document saved as several notes."""
    target_rel = Path(target).relative_to(base).as_posix() if Path(target) != Path(base) else ''
    folder = posixpath.join(target_rel, vault_dir) if target_rel else vault_dir
    base_fd = os.open(str(base), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        taken = set()
        return [_free_name(base_fd, folder, _component(stem, 24) + f' ({index})', '.md', taken)
                for index in range(1, count + 1)]
    finally:
        os.close(base_fd)


def _with_part_line(text, part):
    """Say at the top of the note that it is one of several, which pages it holds, and link its neighbours."""
    link = lambda name: '[[' + PurePosixPath(name).stem + ']]'
    line = (f"> 이 문서는 노트 {part['count']}개로 나뉘어 있어요. 이 노트는 {part['index']}번째"
            f"({part['first_page']}~{part['last_page']}쪽)입니다.")
    if part.get('previous'):
        line += ' 이전: ' + link(part['previous'])
    if part.get('next'):
        line += ' 다음: ' + link(part['next'])
    match = re.match(r'---\n(.*?\n)?---\n', text, re.S)
    head, body = (match[0], text[match.end():]) if match else ('', text)
    return head + '\n' + line + '\n\n' + body.lstrip('\n')


def publish_parts(first, *, staging, **options):
    """One document whose export came as several page-range packages: one note per package.

    Names are reserved for all notes first (they link each other). The notes are written from the
    last to the first: the first note is the one the vault index takes for the document, so a save
    that fails half way leaves no note that says the document is there.
    """
    from .library_export import part_receipt
    receipts = [first] + [part_receipt(staging, row, first) for row in first['parts']]
    count = len(receipts)
    if [r['part']['index'] for r in receipts] != list(range(1, count + 1)) or first['part']['count'] != count:
        raise SyncError('VAULT_SYNC_PARTS_INVALID')
    if any(r['source_sha256'] != options['source_sha'] for r in receipts):
        raise SyncError('VAULT_SYNC_SOURCE_CHANGED')
    stem = note_stem(options['source_rel'], options['mask_names'], options['naming'], options['naming_date'],
                     options['new_version_date'])
    names = part_names(options['base'], options['target'], options['vault_dir'], stem, count)
    results = [None] * count
    for index in range(count, 0, -1):
        page = receipts[index - 1]['part']
        results[index - 1] = publish_document(
            staging=staging, receipt=receipts[index - 1], **options,
            part={'index': index, 'count': count, 'first_page': page['first_page'], 'last_page': page['last_page'],
                  'note_rel': names[index - 1], 'previous': names[index - 2] if index > 1 else None,
                  'next': names[index] if index < count else None})
    result = {'note': results[0]['note'], 'note_sha256': results[0]['note_sha256'],
              'notes': [r['note'] for r in results],
              'attachments': [path for r in results for path in r['attachments']]}
    if any('masked' in r for r in results):
        result['masked'] = {}
        for r in results:
            for kind, number in (r.get('masked') or {}).items():
                result['masked'][kind] = result['masked'].get(kind, 0) + number
    return result


def _mask_frontmatter(text, names):
    match = re.match(r'---\n.*?\n---\n', text, re.S)
    return apply_mask(match[0], names) + text[match.end():] if match else text


class _Sink:
    def __init__(self):
        self.parts = []

    def write(self, chunk):
        self.parts.append(chunk)

    def data(self):
        return b''.join(self.parts)


# ---------------------------------------------------------------- application service

class VaultSync:
    """Owns previews and sync jobs for the web application (one at a time)."""

    def __init__(self, app):
        self.app = app
        self.lock = threading.RLock()
        self.previews = {}
        self.opening = {}  # request_id -> Event of a folder read the screen may stop
        self.jobs = {}
        self.hash_cache = HashCache(app.root)

    # -- helpers
    def _context(self, body):
        source, target = validate_roots(body.get('source_root'), body.get('target_root'))
        pair = pair_id(source, target)
        return source, target, pair, Store(self.app.root, pair)

    def _result_folders(self, source, target):
        """Folders below the source that the app wrote earlier results into, by the conversion scan's own rule
        (LibraryManager._generated_output_roots: registrations and verified receipts, never a folder name)."""
        try:
            roots = self.app.libraries._generated_output_roots(
                {'input_root': str(source), 'output_root': str(staging_root(self.app) / pair_id(source, target))})
            return frozenset(_folder_identity(root) for root in roots if Path(root).is_dir())
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return frozenset()  # unknown: the walk offers them as before and the start still refuses a mismatch

    def _result_parts(self, source):
        """Files the app wrote beside its notes, when the source is (inside) a folder of earlier results: the
        conversion scan's own answer, so the preview and the save leave out the same files."""
        try:
            from .library_export import authenticated_generated_assets
            return authenticated_generated_assets(self.app.libraries.state, source)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {}  # unknown: offered as before, and the start still refuses a mismatch

    def _scan(self, source, target, store, cancelled=None, scope=None):
        version, settings = store.load()
        # Named only when there are any: most sources hold no earlier results.
        results, parts = self._result_folders(source, target), self._result_parts(source)
        known = {**({'result_folders': results} if results else {}), **({'result_parts': parts} if parts else {})}
        docs, excluded, directories = scan_source(source, settings['extensions'], cancelled, scope, **known)
        index = index_vault(target, cancelled)
        folders = propose_folders(directories, source, index['folders'], settings['folders'],
                                  settings['mask_names'])
        return version, settings, docs, excluded, index, folders

    # -- operations
    def operation(self, action, body):
        if not isinstance(body, dict):
            raise SyncError('JSON_OBJECT_REQUIRED')
        handler = {'open': self.open, 'save': self.save, 'preview': self.preview,
                   'preview-status': self.preview_status, 'start': self.start,
                   'status': self.status, 'cancel': self.cancel, 'recent': self.recent,
                   'open-failed-folder': self.open_failed_folder,
                   'preview-cancel': self.preview_cancel, 'open-cancel': self.open_cancel,
                   'practice': self.practice, 'open-obsidian': self.open_obsidian,
                   'open-target-folder': self.open_target_folder}.get(action)
        if handler is None and action in ('follow-preview', 'follow-status', 'follow-cancel'):
            from . import vault_follow  # 구조 맞추기: read-only preview of notes that should follow the source
            return vault_follow.operation(self, action, body)
        if handler is None:
            raise SyncError('ROUTE_NOT_FOUND')
        return handler(body)

    def open(self, body):
        # request_id (optional): the screen's name for this read, so [그만두기] can stop it (open-cancel).
        _keys(body, {'source_root', 'target_root', 'request_id', 'scope'})
        scope = validate_scope(body.get('scope'))
        request = body.get('request_id')
        if request is not None and (not isinstance(request, str) or not re.fullmatch('[a-f0-9]{32}', request)):
            raise SyncError('VAULT_SYNC_REQUEST_INVALID')
        source, target, pair, store = self._context(body)
        stop = threading.Event()
        if request is not None:
            with self.lock:
                if request in self.opening or len(self.opening) >= 16:
                    raise SyncError('VAULT_SYNC_REQUEST_INVALID')
                self.opening[request] = stop
        try:
            version, settings, docs, excluded, index, folders = self._scan(source, target, store, stop.is_set, scope)
        except PreviewCancelled:
            raise SyncError('VAULT_SYNC_OPEN_CANCELLED') from None
        finally:
            if request is not None:
                with self.lock:
                    self.opening.pop(request, None)
        base = vault_base(target)
        return {'pair_id': pair, 'source_root': str(source), 'target_root': str(target),
                'source_display': apply_mask(nfc(str(source)), settings['mask_names']),
                'vault_base': str(base), 'settings_version': version, 'settings': settings,
                'supported_extensions': list(SUPPORTED), 'default_extensions': list(DEFAULT_EXTENSIONS),
                'folders': list(folders.values()), 'vault_folders': index['folders'],
                'document_count': len(docs), 'excluded_count': len(excluded),
                'last_job': self._last_job(store), 'failure_limits': failure_limits(),
                **self._rule_sets()}

    def _rule_sets(self):
        """The ② rule sets the screen can pick for 변환하면서 가리기 (mask-only sets), with the kinds
        that are skipped unless the teacher turns them on and the Korean names of all kinds."""
        from .markdown_batch import RISKY_MASK_KINDS, MASK_KIND_LABELS
        batch = getattr(self.app, 'markdown_batch', None)
        sets = []
        if batch is not None:
            try:
                sets = [{'id': s['id'], 'name': s['name'], 'kinds': s['kinds']} for s in batch.rules_summary() if s['mask_only']]
            except Exception:  # the list only fills a select; opening the pair must still work
                sets = []
        return {'mask_rule_sets': sets, 'risky_mask_kinds': list(RISKY_MASK_KINDS), 'mask_kind_labels': dict(MASK_KIND_LABELS)}

    def _job_mask_rules(self, settings):
        """What a new job applies from the pair's chosen rule set, read once at start so an edit in ②
        meanwhile never changes a running job. A set that was deleted refuses the start before any file."""
        set_id = settings.get('mask_rule_set') or ''
        if not set_id:
            return {'mask_rules': [], 'mask_rule_set': None, 'mask_skipped_kinds': []}
        batch = getattr(self.app, 'markdown_batch', None)
        try:
            saved = batch.rules_load(set_id) if batch is not None else None
        except Exception:
            saved = None
        if saved is None:
            raise SyncError('VAULT_SYNC_MASK_RULES_MISSING')
        applied, skipped = select_mask_rules(saved['rules'], bool(settings.get('mask_rule_risky')))
        return {'mask_rules': applied, 'mask_rule_set': {'id': saved['id'], 'name': saved['name']},
                'mask_skipped_kinds': skipped}

    def save(self, body):
        _keys(body, {'source_root', 'target_root', 'expected_version', 'settings'})
        source, target, pair, store = self._context(body)
        settings = validate_settings(body.get('settings'))
        expected = body.get('expected_version')
        if type(expected) is not int or expected < 0:
            raise SyncError('VAULT_SYNC_SETTINGS_STALE')
        with self.lock:
            version = store.save(expected, settings)
        return {'pair_id': pair, 'settings_version': version}

    def preview(self, body):
        _keys(body, {'source_root', 'target_root', 'scope'})
        source, target, pair, store = self._context(body)
        preview_id = uuid.uuid4().hex
        record = {'id': preview_id, 'state': 'running', 'done': 0, 'total': 0, 'pair_id': pair,
                  'source': source, 'target': target, 'scope': validate_scope(body.get('scope')),
                  'result': None, 'error': None,
                  'cancel': threading.Event()}
        with self.lock:
            if any(p['state'] == 'running' for p in self.previews.values()):
                raise SyncError('VAULT_SYNC_PREVIEW_ACTIVE')
            self.previews = {k: v for k, v in self.previews.items() if v['state'] == 'running'}
            self.previews[preview_id] = record
        threading.Thread(target=self._run_preview, args=(record, store), daemon=True).start()
        return self._preview_view(record)

    def _document_hashes(self, source, docs, record=None):
        hashes = {}
        for row in docs:
            if record is not None and record['cancel'].is_set():
                raise PreviewCancelled()  # [그만두기]: stop between documents; nothing was written but the cache.
            value = self.hash_cache.get(row['stamp'])
            if value is None:
                value = file_sha256(source / row['rel'], row['stamp'], record['cancel'].is_set if record is not None else None)
                self.hash_cache.put(row['stamp'], value)
            hashes[row['rel']] = value
            if record is not None:
                record['done'] += 1
        try:
            self.hash_cache.save([row['stamp'] for row in docs])
        except OSError:
            pass  # The cache only saves time; a failed write never blocks the preview.
        return hashes

    def _run_preview(self, record, store):
        try:
            source, target = record['source'], record['target']
            version, settings, docs, excluded, index, folders = self._scan(source, target, store, record['cancel'].is_set, record['scope'])
            scanned_excluded = excluded
            record['total'] = len(docs)
            if record['cancel'].is_set():
                raise PreviewCancelled()
            hashes = self._document_hashes(source, docs, record)
            items, learned = classify(source, docs, hashes, index, folders, settings['pairs'],
                                      settings['mask_names'], store.failures(),
                                      settings['naming'], datetime.date.today().isoformat(), settings['skip_same_name'])
            skipped = [i for i in items if i['status'] == 'skipped']
            items = [i for i in items if i['status'] != 'skipped']
            excluded = excluded + [{'rel': i['rel'], 'ext': i['ext'], 'reason': 'user_skipped'} for i in skipped]
            for row in items:  # The screen shows rel_display; rel stays the key for selecting and starting.
                row['rel_display'] = apply_mask(nfc(row['rel']), settings['mask_names'])
                if row.get('duplicate_of'):
                    row['duplicate_of_display'] = apply_mask(nfc(row['duplicate_of']), settings['mask_names'])
            used = {nfc(posixpath.dirname(i['rel'])) for i in items if i['status'] in ('new', 'changed')}
            pending_folders = sorted(k for k in used if k and _unsettled(k, folders))
            counts = {s: 0 for s in STATUSES}
            for item in items:
                counts[item['status']] += 1
            counts['excluded'] = len(excluded)
            reasons = {}
            for row in excluded:
                group = reasons.setdefault(row['reason'], {})
                group[row['ext'] or '(없음)'] = group.get(row['ext'] or '(없음)', 0) + 1
            matched_notes = {i.get('note') for i in items}
            unmatched = sum(1 for n in index['notes'] if n['path'] not in matched_notes)
            record['result'] = {
                'fingerprint': fingerprint(docs, scanned_excluded, index, version, settings['extensions']),
                'settings_version': version, 'counts': counts, 'items': items,
                'excluded': {'groups': reasons, 'examples': [
                    {**{k: r[k] for k in ('rel', 'ext', 'reason')},
                     'rel_display': apply_mask(nfc(r['rel']), settings['mask_names'])} for r in excluded[:200]]},
                'folders': list(folders.values()), 'folders_need_review': pending_folders,
                'vault_notes_without_source': unmatched, 'vault_base': str(vault_base(target)),
                'suggested_mask_names': learned, 'mask_names': settings['mask_names'],
                'mask_body': settings['mask_body'], 'naming': settings['naming'], 'created_at': _now()}
            with self.lock:  # With preview_cancel under the same lock, a stop that was answered never ends as 'ready'.
                if record['cancel'].is_set():  # Asked to stop while the last step ran: it never becomes startable.
                    raise PreviewCancelled()
                record['state'] = 'ready'
        except PreviewCancelled:
            record['result'], record['state'] = None, 'cancelled'
        except Exception as exc:  # A preview that cannot finish must not block the next one.
            record['state'], record['error'] = 'failed', _error(exc)

    def _preview_view(self, record, full=False):
        view = {k: record[k] for k in ('id', 'state', 'done', 'total', 'pair_id', 'error')}
        if record['result'] is not None:
            view['result'] = record['result'] if full else {
                k: v for k, v in record['result'].items() if k != 'items'}
        return view

    def preview_status(self, body):
        _keys(body, {'preview_id'})
        record = self.previews.get(body.get('preview_id'))
        if record is None:
            raise SyncError('VAULT_SYNC_PREVIEW_UNKNOWN')
        return self._preview_view(record, full=record['state'] == 'ready')

    def practice(self, body):
        """[연습 폴더로 해 보기]: make the practice folders (never replacing anything) and name them.
        The place is fixed here; the screen sends nothing. Reading and saving then go the usual way."""
        _keys(body, set())
        source, target, created = make_practice(practice_root(self.app))
        validate_roots(str(source), str(target))
        return {'source_root': str(source), 'target_root': str(target), 'created': len(created)}

    def open_cancel(self, body):
        """[그만두기] while the two folders are being read. The read only looks at files; stopping it
        leaves nothing behind. An id that is not being read (already finished) is not an error."""
        _keys(body, {'request_id'})
        request = body.get('request_id')
        if not isinstance(request, str) or not re.fullmatch('[a-f0-9]{32}', request):
            raise SyncError('VAULT_SYNC_REQUEST_INVALID')
        with self.lock:
            stop = self.opening.get(request)
            if stop is not None:
                stop.set()
        return {'request_id': request, 'stopping': stop is not None}

    def preview_cancel(self, body):
        """[그만두기] for a preview being made. It stops between documents (the folder scan before them
        is finished first); the screen keeps asking preview-status until the state is 'cancelled'."""
        _keys(body, {'preview_id'})
        record = self.previews.get(body.get('preview_id'))
        if record is None:
            raise SyncError('VAULT_SYNC_PREVIEW_UNKNOWN')
        with self.lock:
            if record['state'] == 'running':
                record['cancel'].set()
            return self._preview_view(record)

    def start(self, body):
        _keys(body, {'preview_id', 'selected', 'new_versions', 'request_id', 'retry', 'collect_failed'})
        # 변환하지 못한 문서 모으기 (2026-11-22): on unless the screen's check box was cleared.
        collect_failed = body.get('collect_failed', True)
        if type(collect_failed) is not bool:
            raise SyncError('VAULT_SYNC_SELECTION_INVALID')
        record = self.previews.get(body.get('preview_id'))
        if record is None or record['state'] != 'ready':
            raise SyncError('VAULT_SYNC_PREVIEW_UNKNOWN')
        selected, versions = body.get('selected'), body.get('new_versions', [])
        if (not isinstance(selected, list) or not isinstance(versions, list)
                or any(not isinstance(v, str) for v in selected + versions)
                or len(set(selected)) != len(selected) or set(selected) & set(versions)):
            raise SyncError('VAULT_SYNC_SELECTION_INVALID')
        result = record['result']
        items = {i['rel']: i for i in result['items']}
        for rel in selected:
            if items.get(rel, {}).get('status') != 'new':
                raise SyncError('VAULT_SYNC_SELECTION_INVALID')
        for rel in versions:
            if items.get(rel, {}).get('status') != 'changed':
                raise SyncError('VAULT_SYNC_SELECTION_INVALID')
        chosen = selected + versions
        if not chosen:
            raise SyncError('VAULT_SYNC_SELECTION_EMPTY')
        retry = body.get('retry', [])
        if (not isinstance(retry, list) or len(set(retry)) != len(retry)
                or any(rel not in chosen or not items[rel].get('last_failure') for rel in retry)):
            raise SyncError('VAULT_SYNC_SELECTION_INVALID')
        if any(nfc(posixpath.dirname(rel)) in result['folders_need_review'] for rel in chosen):
            raise SyncError('VAULT_SYNC_FOLDERS_NEED_REVIEW')
        source, target = record['source'], record['target']
        store = Store(self.app.root, record['pair_id'])
        with self.lock:
            if any(j['state'] in ('converting', 'publishing') for j in self.jobs.values()):
                raise SyncError('VAULT_SYNC_JOB_ACTIVE')
            version, settings, docs, excluded, index, folders = self._scan(source, target, store, scope=record['scope'])
            # Only what this run touches has to match the preview: the chosen documents, the notes they
            # answer to and their vault folders. A note edited in Obsidian elsewhere in the vault or a
            # document added in another folder does not refuse the start (2026-11-10; fingerprint() still
            # names the preview as a whole).
            if version != result['settings_version']:
                raise SyncError('VAULT_SYNC_PREVIEW_STALE')
            fresh, _ = classify(source, docs, self._document_hashes(source, docs), index, folders, settings['pairs'],
                                settings['mask_names'], store.failures(), settings['naming'], datetime.date.today().isoformat(), settings['skip_same_name'])
            now = {i['rel']: i for i in fresh}
            for rel in chosen:
                then, item = items[rel], now.get(rel)
                if (item is None or item['status'] != then['status'] or item['sha256'] != then['sha256']
                        or item.get('note') != then.get('note') or item['vault_dir'] != then['vault_dir']
                        or _unsettled(nfc(posixpath.dirname(rel)), folders)):
                    raise SyncError('VAULT_SYNC_PREVIEW_STALE')
            masking = self._job_mask_rules(settings)
            staging = staging_root(self.app) / record['pair_id']
            library = self.app.libraries.register(str(source), str(staging), True)
            # An existing registration returns its old scan; documents added since need a new one.
            library = self.app.libraries.scan(library['id'])
            from .library import database
            with database(self.app.libraries.db_path(library['id'])) as db:
                rows = db.execute('SELECT document_id,relative_path FROM entries WHERE generation=?',
                                  (library['generation'],)).fetchall()
            ids = {nfc(r['relative_path']): r['document_id'] for r in rows}
            missing = [rel for rel in chosen if nfc(rel) not in ids]
            if missing:
                raise SyncError('VAULT_SYNC_SCAN_MISMATCH')
            request = body.get('request_id') or uuid.uuid4().hex
            queue_status = self.app.library_queue(library['id'], {
                'request_id': request, 'generation': library['generation'],
                'selected_ids': sorted({ids[nfc(rel)] for rel in chosen}),
                'naming': 'plain', 'output_layout': 'flat',
                # PDFs over the one-call page limit are converted in page ranges and merged, as in the convert tab.
                'split_pdf': True})
            queue_id = queue_status['id']
            try:    # a document over the note size limit is saved as several notes
                from .library_export import allow_parts
                allow_parts(self.app.queue(queue_id))
            except FileExistsError:
                pass
            job = {'id': uuid.uuid4().hex, 'state': 'converting', 'queue_id': queue_id,
                   'pair_id': record['pair_id'], 'source': source, 'target': target,
                   'staging': staging, 'date': datetime.date.today().isoformat(),
                   'items': {rel: items[rel] for rel in chosen}, 'new_versions': set(versions),
                   'retry': set(retry), 'retried': False,
                   'mask_names': list(settings['mask_names']), 'mask_body': settings['mask_body'],
                   'naming': settings['naming'], 'folders': {k['source']: k['vault'] for k in result['folders']},
                   **masking,
                   'published': [], 'failed': [], 'remaining': [], 'error': None,
                   'stop_requested': False, 'halt': False, 'started_at': _now(),
                   'collect_failed': collect_failed}
            self.jobs[job['id']] = job
        try:
            self.app.start_library(queue_id, 'run', {})
        except Exception:
            # Conversions never run side by side (WORKER_ALREADY_ACTIVE): nothing started, so no job stays 'converting'.
            with self.lock:
                self.jobs.pop(job['id'], None)
            raise
        with self.lock:  # Only once the conversion really started: a refused start keeps its preview usable.
            version = self._remember_folders(store, version, settings, folders, chosen)
        self._remember(job)
        return {**self._job_view(job), 'settings_version': version}

    @staticmethod
    def _remember_folders(store, version, settings, folders, chosen):
        """Keep the vault folder of every source folder this save writes into (parents too) that the user
        never had to confirm. Saving creates vault folders, and a later preview would take them for
        candidates of the source folders still waiting and ask for a pairing in the middle of a save.
        Returns the settings version, a new one only when something was added."""
        saved = dict(settings['folders'])
        for rel in chosen:
            key = nfc(posixpath.dirname(rel))
            while key:
                row = folders.get(key)
                if key not in saved and row and row['status'] in ('new', 'auto', 'same'):
                    saved[key] = row['vault']
                key = posixpath.dirname(key)
        if len(saved) == len(settings['folders']):
            return version
        try:
            return store.save(version, validate_settings({**settings, 'folders': saved}))
        except SyncError:  # Remembering is a convenience; it never refuses a save that passed its checks.
            return version

    def cancel(self, body):
        """Stop a sync: conversion is cancelled and only documents already converted are saved;
        while saving, the note being written is finished and the rest wait for [이어하기]."""
        _keys(body, {'job_id'})
        with self.lock:
            job = self.jobs.get(body.get('job_id'))
            if job is None:
                raise SyncError('VAULT_SYNC_JOB_UNKNOWN')
            if job['state'] not in ('converting', 'publishing'):
                raise SyncError('VAULT_SYNC_JOB_NOT_ACTIVE')
            if job['stop_requested']:
                return self._job_view(job)
            job['stop_requested'] = True
            # Read under the lock that status() holds while it moves converting -> publishing.
            converting = job['state'] == 'converting'
            if not converting:
                job['halt'] = True
        if converting:
            try:
                self.app.cancel(job['queue_id'], {})
            except Exception:
                # Refused when the worker has just finished: the converted documents are saved as usual.
                state = self.app.status(job['queue_id'])
                if state.get('worker_active') and state.get('state') not in TERMINAL:
                    job['stop_requested'] = False
                    raise SyncError('VAULT_SYNC_STOP_FAILED')
        return self._job_view(job)

    def _remember(self, job):
        """Last job summary in app state; it only helps resuming, so a failed write never stops a job."""
        items, versions = job.get('items', {}), job.get('new_versions', set())
        if job['state'] == 'stopped':  # only what the stop left; failures are not retried by [이어하기]
            items = job.get('remaining', [])
            versions = {r for r in items if r in versions}
        try:
            store = Store(self.app.root, job['pair_id'])
            record = {
                'job_id': job.get('id'), 'state': job['state'], 'source_root': str(job.get('source')),
                'target_root': str(job.get('target')), 'started_at': job.get('started_at'), 'updated_at': _now(),
                'selected': sorted(r for r in items if r not in versions), 'new_versions': sorted(versions),
                'total': len(job.get('items', {})), 'published': len(job.get('published', [])),
                'failed': len(job.get('failed', [])), 'remaining': len(job.get('remaining', [])),
                'mask_rule_set': job.get('mask_rule_set'), 'masked': _masked_total(job.get('published', [])),
                'failed_folder': job.get('failed_folder')}
            store.record_last_job(record)
            if job['state'] == 'finished' and job.get('published'):
                # Kept apart so that a later stopped save of the same two folders leaves it alone; the notes
                # (paths inside the vault, the first LAST_NOTES of them) let one be opened after a restart.
                notes = [row.get('note') for row in job['published'] if isinstance(row.get('note'), str)]
                store.record_last_job({**record, 'notes': notes[:LAST_NOTES], 'notes_more': max(0, len(notes) - LAST_NOTES)},
                                      'last-finished.json')
        except OSError:
            pass

    def _last_job(self, store):
        last = store.last_job()
        if last is None:
            return None
        try:  # The source folder is shown with listed names hidden, like the preview list MD.
            last['source_root_display'] = apply_mask(nfc(str(last.get('source_root'))), store.load()[1]['mask_names'])
        except (OSError, ValueError, TypeError, AttributeError, SyncError):  # an odd file only loses the hiding
            last['source_root_display'] = None
        live = self.jobs.get(last.get('job_id'))
        if live is not None:
            return {**last, 'live': True, 'job': self._job_view(live)}
        if last.get('state') in ('converting', 'publishing'):
            last['state'] = 'interrupted'  # the app was closed before this job ended
        return {**last, 'live': False}

    def recent(self, body):
        """The newest stopped or interrupted sync of any folder pair, for the [이어하기] hint after a restart."""
        _keys(body, set())
        found = None
        for path in sorted((Path(self.app.root) / 'vault-sync').glob('*/last-job.json'))[:1000]:
            if not re.fullmatch(r'[0-9a-f]{32}', path.parent.name):
                continue
            last = self._last_job(Store(self.app.root, path.parent.name))
            if last and last['live'] and last['job']['state'] in ('converting', 'publishing'):
                return {'last_job': last, 'failure_limits': failure_limits()}  # a page opened again follows the running job (it advances by polling)
            # Stopped while the app stayed open (live) or before a restart: a reloaded page still offers [이어하기].
            left = last and (last['job']['state'] == 'stopped' if last['live']
                             else last.get('state') in ('stopped', 'interrupted'))
            if left and (found is None or str(last.get('updated_at')) > str(found.get('updated_at'))):
                found = last
        # A stopped save does not hide the last finished one: the page shows it under [이어하기].
        return {'last_job': found, 'last_finished': self._last_finished(), 'failure_limits': failure_limits()}

    def _finished_records(self):
        """Finished saves this app recorded (one per folder pair), as (record, target folder). A record whose
        folder name is not the id of its own two folders is not one of ours and is skipped."""
        folders = {path.parent.name for kind in ('last-finished.json', 'last-job.json')
                   for path in (Path(self.app.root) / 'vault-sync').glob('*/' + kind)}
        for name in sorted(folders)[:1000]:
            if not re.fullmatch(r'[0-9a-f]{32}', name):
                continue
            store = Store(self.app.root, name)
            # last-finished.json (build 124 on) survives a later stopped save; older saves only have last-job.json.
            last = next((one for one in (store.last_finished(), store.last_job())
                         if one and one.get('state') == 'finished'), None)
            if not last:
                continue
            source, target, key = last.get('source_root'), last.get('target_root'), last.get('job_id')
            if not (isinstance(source, str) and isinstance(target, str) and target.startswith('/') and '\0' not in target
                    and isinstance(key, str) and re.fullmatch(r'[0-9a-f]{32}', key) and pair_id(source, target) == name):
                continue
            yield last, Path(target)

    def _last_finished(self):
        """The newest finished save, for the '지난 저장' line after a restart: counts, time and the folder's
        name only. The folder itself is opened by job id (open-target-folder, open-obsidian)."""
        newest = None
        for last, target in self._finished_records():
            if newest is None or str(last.get('updated_at')) > str(newest[0].get('updated_at')):
                newest = (last, target)
        if newest is None:
            return None
        last, target = newest
        if not isinstance(last.get('published'), int) or isinstance(last.get('published'), bool) or last['published'] < 1:
            return None   # a save that wrote no note has nothing to go and look at
        count, check, notes = last.get('published'), self._obsidian(target), self._record_notes(last)
        more = last.get('notes_more')
        return {'job_id': last['job_id'], 'published': count if isinstance(count, int) and not isinstance(count, bool) else 0,
                'updated_at': last.get('updated_at') if isinstance(last.get('updated_at'), str) else None,
                'target_name': nfc(target.name), 'obsidian': {'openable': check['openable'], 'reason': check['reason']},
                'notes': [nfc(note) for note in notes],
                'notes_more': more if isinstance(more, int) and not isinstance(more, bool) and more > 0 else 0}

    @staticmethod
    def _record_notes(record):
        """The note paths a finished save recorded (inside the vault), or [] for a record without them."""
        notes = record.get('notes') if isinstance(record, dict) else None
        if not isinstance(notes, list) or len(notes) > LAST_NOTES or not all(isinstance(note, str) for note in notes):
            return []
        return notes

    def _job_target(self, key):
        """(target folder, live job or None, its record when it is not live) of a save this server knows: one it holds, or after a restart a
        finished one it recorded. The screen names the job only; it never sends a path."""
        job = self.jobs.get(key) if isinstance(key, str) else None
        if job is not None:
            return Path(job['target']), job, None
        for last, target in self._finished_records():
            if last['job_id'] == key:
                return target, None, last
        raise SyncError('VAULT_SYNC_JOB_UNKNOWN')

    @staticmethod
    def _obsidian(target, note=None):
        """Can Obsidian open this folder (or this note in it)? Read-only; the link itself stays on the server."""
        from . import convenience
        try:
            check = convenience.obsidian_check(Path(target).resolve(), note)
        except (OSError, RuntimeError, ValueError):
            return {'openable': False, 'reason': 'outside_vault', 'url': None}
        return {'openable': bool(check['openable']), 'reason': check['reason'], 'url': check['url']}

    def open_obsidian(self, body):
        """Open in Obsidian the vault folder a save went into, or one note it saved (index in the job's list of
        saved notes). Folder and note come from the server's own record of the job; the link is built here
        and only for a vault Obsidian already knows (anything else ends in its 'Vault not found' alert)."""
        from . import convenience
        _keys(body, {'job_id', 'index'})
        target, job, record = self._job_target(body.get('job_id'))
        saved = list(job['published']) if job is not None else [{'note': note} for note in self._record_notes(record)]
        try:
            mode = os.lstat(target).st_mode
        except OSError:
            raise SyncError('VAULT_SYNC_FOLDER_MISSING') from None
        if not stat.S_ISDIR(mode):
            raise SyncError('VAULT_SYNC_FOLDER_MISSING')
        note = None
        if 'index' in body:
            index, rows = body['index'], saved
            if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(rows):
                raise SyncError('VAULT_SYNC_NOTE_UNKNOWN')
            rel = rows[index].get('note')
            try:
                base = vault_base(target.resolve())
                if not isinstance(rel, str) or not rel or rel.startswith('/') or '\0' in rel or '..' in PurePosixPath(rel).parts:
                    raise OSError
                note = base / rel
                # The note this save wrote, still a plain file where it was written (not a link, not moved out).
                if note.is_symlink() or not note.is_file() or note.resolve() != note:
                    raise OSError
            except (OSError, RuntimeError, ValueError):
                raise SyncError('VAULT_SYNC_NOTE_MISSING') from None
        if note is None and saved:
            # No note named: show the first note this save wrote (notes often sit in subfolders of the chosen folder).
            try:
                base = vault_base(target.resolve())
                for row in saved[:20]:
                    rel = row.get('note')
                    if isinstance(rel, str) and rel and not rel.startswith('/') and '\0' not in rel and '..' not in PurePosixPath(rel).parts:
                        first = base / rel
                        if not first.is_symlink() and first.is_file() and first.resolve() == first:
                            note = first
                            break
            except (OSError, RuntimeError, ValueError):
                note = None
        check = self._obsidian(target, note)
        if not check['openable'] and note is not None and 'index' not in body:
            check = self._obsidian(target)
        if not check['openable']:
            raise SyncError({'not_installed': 'VAULT_SYNC_OBSIDIAN_NOT_INSTALLED',
                             'not_registered': 'VAULT_SYNC_OBSIDIAN_VAULT_NOT_REGISTERED'}.get(check['reason'], 'VAULT_SYNC_OBSIDIAN_OUTSIDE_VAULT'))
        try:
            convenience._open(self.app, check['url'])
        except Exception:
            raise SyncError('VAULT_SYNC_OBSIDIAN_OPEN_FAILED') from None
        return {'opened': True}

    def status(self, body):
        _keys(body, {'job_id'})
        job = self.jobs.get(body.get('job_id'))
        if job is None:
            raise SyncError('VAULT_SYNC_JOB_UNKNOWN')
        if job['state'] == 'converting':
            state = self.app.status(job['queue_id'])
            active = [_place(r.get('name')) for r in state.get('active_items') or [] if isinstance(r, dict) and r.get('name')]
            # Before a document shows as running, the worker fingerprints and inspects it, which takes a
            # while for large PDF/PPTX files: name the document it is preparing instead of nothing.
            preparing = (_preparing(self.app.queue(job['queue_id']))
                         if not active and state.get('worker_active') and state.get('state') in ('starting', 'running') else None)
            counts = state.get('counts', {})
            # Documents already given up on in this run, named while the rest still convert (only when there are any).
            failed = _failed_so_far(self.app.queue(job['queue_id'])) if any(
                counts.get(k) for k in FAILED_STATES) else []
            job['conversion'] = {'state': state.get('state'), 'counts': counts,
                                 'active': active, 'preparing': preparing, 'failed': failed}
            if state.get('state') in TERMINAL and not state.get('worker_active') and (
                    self._retry_once(job) or self._retry_deferred(job, state) or self._split_small(job, state)
                    or self._continue_long(job, state)):
                return self._job_view(job)
            if state.get('state') in TERMINAL and not state.get('worker_active'):
                if state.get('state') == 'stopped' and not job.get('stop_requested'):
                    # The converter stopped itself to stay safe (for example one document over the memory budget).
                    job['stop_reason'] = state.get('protective_stop_reason') or 'PROTECTIVE_STOP_REQUIRES_REVIEW'
                queue = self.app.queue(job['queue_id'])
                with self.lock:
                    if job['state'] == 'converting':
                        job['state'] = 'publishing'
                        job['conversion']['active'] = []
                        threading.Thread(target=self._publish, args=(job, queue), daemon=True).start()
        return self._job_view(job)

    def _retry_once(self, job):
        """Documents the user asked to retry are skipped as past failures by a plain run;
        one explicit library retry converts them again."""
        from .library import provenance_database
        # Held until the retry worker is registered, so a stop pressed meanwhile either prevents
        # the retry or reaches the started worker (cancel() reads stop_requested under this lock).
        with self.lock:
            if not job['retry'] or job['retried'] or job.get('stop_requested'):
                return False
            job['retried'] = True
            try:
                with provenance_database(self.app.queue(job['queue_id'])) as db:
                    rows = db.execute('SELECT i.relative_path,j.state FROM library_items i JOIN jobs j ON j.id=i.job_id'
                                      " WHERE j.state IN ('failed','deferred_failed')").fetchall()
                wanted = {nfc(x) for x in job['retry']}
                if not any(nfc(r['relative_path']) in wanted for r in rows):
                    return False
                # A PDF that failed whole for its size is retried in page ranges, not the same way again.
                # When that cannot be arranged the retry still runs, the same way as before.
                try:
                    import sqlite3
                    queue = self.app.queue(job['queue_id'])
                    for job_id, rel in _small_split_candidates(queue, ('failed', 'deferred_failed')):
                        if nfc(rel) in wanted:
                            request_small_split(queue, job_id)
                except (OSError, ValueError, sqlite3.Error):
                    pass
                self.app.start_library(job['queue_id'], 'retry', {})
                return True
            except Exception as exc:  # A retry that cannot start must not stall saving the rest.
                job['retry_error'] = _error(exc) if not hasattr(exc, 'code') else exc.code
                return False

    def _retry_deferred(self, job, state):
        """A PDF this run skipped because the same version failed before for its size, memory or time, and
        was never tried in small page ranges, is converted in small ranges now without being asked for.
        So is a scan an earlier version refused for having no text: it is read with text recognition now.
        Once per saving run; a document that already failed in small ranges waits for the user as before."""
        with self.lock:
            if job.get('deferred_tried') or job.get('stop_requested') or state.get('state') == 'stopped':
                return False
            job['deferred_tried'] = True
            try:
                queue = self.app.queue(job['queue_id'])
                split = sorted(job_id for job_id, _ in _small_split_candidates(queue, ('deferred_failed',))
                               if not _split_tried_before(queue, job_id))
                targets = sorted(set(split) | set(_refused_scans(queue)))
                if not targets:
                    return False
                for job_id in split:
                    request_small_split(queue, job_id)
                self.app.start_library(job['queue_id'], 'retry', {}, only_jobs=targets)
                job['split_small'] = job.get('split_small', 0) + len(targets)
                return True
            except Exception as exc:  # Must not stall saving the rest.
                job['retry_error'] = _error(exc) if not hasattr(exc, 'code') else exc.code
                return False

    def _split_small(self, job, state):
        """A PDF under the one-call page limit that failed whole for its size, memory or time is converted
        once more in this queue, in small page ranges (the limits themselves are unchanged). Each document
        is asked for once: the request stays in the queue."""
        with self.lock:
            if job.get('stop_requested') or state.get('state') == 'stopped':
                return False
            try:
                queue = self.app.queue(job['queue_id'])
                targets = sorted(job_id for job_id, _ in _small_split_candidates(queue))
                if not targets:
                    return False
                for job_id in targets:
                    request_small_split(queue, job_id)
                self.app.start_library(job['queue_id'], 'retry', {}, only_jobs=targets)
                job['split_small'] = job.get('split_small', 0) + len(targets)
                return True
            except Exception as exc:  # Splitting must not stall saving the rest.
                job['retry_error'] = _error(exc) if not hasattr(exc, 'code') else exc.code
                return False

    def _continue_long(self, job, state):
        """A long PDF converted in page ranges can outlast the per-document deadline. Its finished ranges
        stay in this queue, so a retry of just those documents goes on from there. Repeated for as long as
        a round gets somewhere (see _long_pdf_progress), LONG_PDF_ROUNDS at most; the deadline itself is unchanged."""
        with self.lock:
            if job.get('stop_requested') or state.get('state') == 'stopped' or job.get('long_rounds', 0) >= LONG_PDF_ROUNDS:
                return False
            try:
                queue = self.app.queue(job['queue_id'])
                now = _long_pdf_progress(queue)
                seen = job.setdefault('long_progress', {})
                merges = job.setdefault('long_merges', {})
                targets = []
                for key, row in sorted(now.items()):
                    before = seen.get(key, {})
                    if row['done'] > before.get('done', 0) or row['tried'] > before.get('tried', 0):
                        targets.append(key)
                    elif row['covered'] and merges.get(key, 0) < LONG_PDF_MERGE_ROUNDS:
                        # Every range is finished; only putting them together was cut. Nothing new can show
                        # up in the ledger for this, so it gets a fixed number of further rounds.
                        merges[key] = merges.get(key, 0) + 1
                        targets.append(key)
                seen.update(now)
                if not targets:
                    return False
                self.app.start_library(job['queue_id'], 'retry', {}, only_jobs=targets)
                job['long_rounds'] = job.get('long_rounds', 0) + 1
                return True
            except Exception as exc:  # Continuing must not stall saving the rest.
                job['retry_error'] = _error(exc) if not hasattr(exc, 'code') else exc.code
                return False

    def busy(self):
        return any(j['state'] in ('converting', 'publishing') for j in self.jobs.values())

    def wait_published(self, deadline):
        """Quit preparation waits for vault writes in progress; conversion stops by itself."""
        import time
        while any(j['state'] == 'publishing' for j in self.jobs.values()):
            if time.monotonic() >= deadline:
                raise RuntimeError('VAULT_SYNC_PUBLISHING')
            time.sleep(0.2)

    def preview_markdown(self, preview_id):
        """A readable list of one ready preview, for the user's own review."""
        record = self.previews.get(preview_id)
        if record is None or record['state'] != 'ready':
            raise SyncError('VAULT_SYNC_PREVIEW_UNKNOWN')
        result = record['result']
        hide = lambda v: apply_mask(nfc(str(v)), result['mask_names'])
        names = {'new': '새 문서', 'changed': '원본이 바뀜', 'review': '확인 필요', 'exists': '이미 있음'}
        cell = lambda v: str(v).replace('|', '\\|').replace('\n', ' ')
        lines = ['# 볼트에 넣기 미리보기', '', f"- 만든 시각: {result['created_at']}",
                 f"- 원본 폴더: {cell(hide(record['source']))}", f"- 볼트 폴더: {cell(record['target'])}", '']
        lines += ['| 칸 | 개수 |', '|---|---|'] + [
            f"| {names.get(k, '제외')} | {v} |" for k, v in result['counts'].items()] + ['']
        for status, title in names.items():
            rows = [i for i in result['items'] if i['status'] == status]
            if not rows:
                continue
            lines += [f'## {title} ({len(rows)})', '', '| 원본 | 볼트 폴더 | 노트·후보 | 비고 |', '|---|---|---|---|']
            for i in rows:
                note = i.get('note') or ', '.join(i.get('candidates', [])) or i.get('note_name', '')
                memo = ' · '.join(x for x in (i.get('basis', ''), '같은 내용 사본' if i.get('duplicate_of') else '',
                                              '지난번 변환 실패' if i.get('last_failure') else '') if x)
                lines.append(f"| {cell(hide(i['rel']))} | {cell(i['vault_dir'])} | {cell(note)} | {cell(memo)} |")
            lines.append('')
        lines += ['## 제외 (사유·형식별)', '', '| 사유 | 형식 | 개수 |', '|---|---|---|']
        for reason, group in result['excluded']['groups'].items():
            lines += [f'| {reason} | {ext} | {n} |' for ext, n in sorted(group.items(), key=lambda x: -x[1])]
        return ('\n'.join(lines) + '\n').encode('utf-8')

    def _publish(self, job, queue):
        from .library import provenance_database, verified_export_pin, load_binding
        store = Store(self.app.root, job['pair_id'])
        try:
            binding = load_binding(queue)
            staging = Path(binding['config']['output_root'])
            with provenance_database(queue) as db:
                rows = db.execute('SELECT i.job_id,i.relative_path,i.export_json,i.run_path,i.profile_key,j.state,j.error'
                                  ' FROM library_items i JOIN jobs j ON j.id=i.job_id').fetchall()
            base = vault_base(job['target'])
            for row in rows:
                rel = row['relative_path']
                item = job['items'].get(rel) or job['items'].get(nfc(rel))
                if item is None:
                    continue
                job['current'] = rel
                key = f"{job['queue_id']}-{row['job_id']}"
                done = store.published(key)
                if done:
                    job['published'].append({'rel': rel, **done['result']})
                    continue
                converted = row['state'] in ('completed', 'reused') and row['export_json']
                # Stopped: the note being written was finished; the rest, and documents whose
                # conversion was cancelled or never started, wait for [이어하기] (not failures).
                # A failed conversion is still reported (and remembered) as a failure, never as left over.
                # Documents the converter never got to (it stopped to protect itself, or the app closed)
                # are left over too, not failures.
                if (job.get('halt') and converted) or (not converted and (
                        row['state'] in NOT_ATTEMPTED or job.get('stop_requested')
                        and row['state'] not in ('failed', 'deferred_failed', 'failure_blocked'))):
                    job['remaining'].append(rel)
                    continue
                reason = None
                try:
                    if not converted:
                        error = 'VAULT_SYNC_CONVERSION_' + str(row['state']).upper()
                        # The library's own code says why (password, scanned PDF, too large, ...).
                        if isinstance(row['error'], str) and FAILURE_REASON.fullmatch(row['error']):
                            reason = row['error']
                        # Blocked before conversion too (unknown format, password): same version fails again.
                        if row['state'] in ('failed', 'deferred_failed', 'failure_blocked'):
                            store.record_failure(rel, item['sha256'], error, reason)
                        raise SyncError(error)
                    receipt = json.loads(row['export_json'])
                    verified_export_pin(queue, row['job_id'], receipt, row['run_path'], row['profile_key'])
                    if receipt['source_sha256'] != item['sha256']:
                        raise SyncError('VAULT_SYNC_SOURCE_CHANGED')
                    options = dict(
                        staging=staging, target=job['target'], base=base,
                        vault_dir=item['vault_dir'], source_name=nfc(job['source'].name), source_rel=rel,
                        source_sha=item['sha256'],
                        new_version_date=job['date'] if rel in job['new_versions'] else None,
                        mask_names=job['mask_names'], mask_body=job['mask_body'],
                        naming=job.get('naming', 'same'), naming_date=job['date'],
                        mask_rules=job.get('mask_rules') or (), mask_rule_set=job.get('mask_rule_set'))
                    if receipt.get('parts'):
                        result = publish_parts(receipt, **options)
                    else:
                        result = publish_document(receipt=receipt, **options)
                    store.record_published(key, {'schema': SCHEMA, 'rel': nfc(rel), 'sha256': item['sha256'],
                                                 'published_at': _now(), 'result': result})
                    job['published'].append({'rel': rel, **result})
                except Exception as exc:  # One document's failure never stops the others.
                    job['failed'].append({'rel': rel, 'error': _error(exc), **({'reason': reason} if reason else {}),
                                          # the same version failed before, so this run did not convert it again
                                          **({'carried': True} if row['state'] == 'deferred_failed' else {})})
            self._collect_failed(job, store)
            job['state'] = 'stopped' if job['remaining'] else 'finished'
        except Exception as exc:  # Any failure ends the job so later saves and quitting are not blocked.
            job['state'], job['error'] = 'failed', _error(exc)
        finally:
            job['current'] = None
            if job['state'] == 'publishing':
                job['state'] = 'failed'
            self._remember(job)
            if job['state'] == 'finished':
                # Everything was saved: the conversion queue's leftover working folders go to the bin.
                from . import queue_tidy
                queue_tidy.auto_later(self.app, job['queue_id'])

    def open_failed_folder(self, body):
        """Show in Finder the folder this job left its unconverted documents in. The path comes from the
        job the server holds, never from the screen; a folder moved, removed or turned into a link is refused."""
        import subprocess
        import sys
        _keys(body, {'job_id'})
        job = self.jobs.get(body.get('job_id'))
        if job is None:
            raise SyncError('VAULT_SYNC_JOB_UNKNOWN')
        rel = (job.get('failed_folder') or {}).get('folder')
        if not isinstance(rel, str):
            raise SyncError('VAULT_SYNC_FOLDER_MISSING')
        folder = Path(job['target'])
        # The target and every step below it a real folder, no links, so what opens stays inside the target.
        for part in ('', *_relative(rel).split('/')):
            folder = folder / part if part else folder
            try:
                mode = os.lstat(folder).st_mode
            except OSError:
                raise SyncError('VAULT_SYNC_FOLDER_MISSING') from None
            if not stat.S_ISDIR(mode):
                raise SyncError('VAULT_SYNC_FOLDER_MISSING')
        if sys.platform != 'darwin':
            raise SyncError('VAULT_SYNC_FOLDER_OPEN_FAILED')
        try:
            result = subprocess.run(['/usr/bin/open', str(folder)], capture_output=True, timeout=10, check=False)
        except (OSError, subprocess.TimeoutExpired):
            raise SyncError('VAULT_SYNC_FOLDER_OPEN_FAILED') from None
        if result.returncode:
            raise SyncError('VAULT_SYNC_FOLDER_OPEN_FAILED')
        return {'opened': True}

    def open_target_folder(self, body):
        """Show in Finder the vault folder this job saved into. As with open_failed_folder the path comes
        from the job the server holds, never from the screen; a folder gone or turned into a link is refused."""
        import subprocess
        import sys
        _keys(body, {'job_id'})
        folder, _, _ = self._job_target(body.get('job_id'))   # after a restart: the finished save this app recorded
        try:
            mode = os.lstat(folder).st_mode
        except OSError:
            raise SyncError('VAULT_SYNC_FOLDER_MISSING') from None
        if not stat.S_ISDIR(mode):
            raise SyncError('VAULT_SYNC_FOLDER_MISSING')
        if sys.platform != 'darwin':
            raise SyncError('VAULT_SYNC_FOLDER_OPEN_FAILED')
        try:
            # Finder is named so a folder called "x.app" is shown, never launched.
            result = subprocess.run(['/usr/bin/open', '-b', 'com.apple.finder', str(folder)],
                                    capture_output=True, timeout=10, check=False)
        except (OSError, subprocess.TimeoutExpired):
            raise SyncError('VAULT_SYNC_FOLDER_OPEN_FAILED') from None
        if result.returncode:
            raise SyncError('VAULT_SYNC_FOLDER_OPEN_FAILED')
        return {'opened': True}

    @staticmethod
    def _collect_failed(job, store):
        """Leave the documents this save could not convert in the vault folder (copies and a list note).
        Still 'publishing', so quitting waits for it; its own failure never changes the save's result."""
        if not job.get('collect_failed') or not job['failed']:
            return
        failed = job['failed']
        # The converter stopped itself at its memory limit and the screen goes on by itself with a new
        # converter, trying the document it stopped at once more: that one is not a failure to keep yet.
        if job['remaining'] and not job.get('stop_requested') and job.get('stop_reason') == RETRY_AFTER_STOP:
            failed = [f for f in failed if f.get('reason') != RETRY_AFTER_STOP]
            if not failed:
                return
        try:
            from . import failed_folder
            try:
                limits = failure_limits()
            except Exception:  # the sentences only lose their numbers
                limits = {}
            job['failed_folder'] = failed_folder.collect({**job, 'failed': failed}, store, limits)
        except Exception as exc:
            job['failed_folder_error'] = _error(exc)

    def _job_view(self, job):
        current = job.get('current')  # read once: the publishing thread clears it
        names = job['mask_names']  # Names on screen are hidden like the saved notes; rel stays as is.
        conversion = job.get('conversion')
        if conversion:
            hide = lambda p: {k: apply_mask(v, names) for k, v in p.items()}
            conversion = {**conversion, 'active': [hide(p) for p in conversion.get('active') or []]}
            if conversion.get('preparing'):
                conversion['preparing'] = hide(conversion['preparing'])
            if 'failed' in conversion:
                conversion['failed'] = [{**f, 'name': apply_mask(f['name'], names), 'folder': apply_mask(f['folder'], names)}
                                        for f in conversion['failed'] or []]
        shown = lambda rows: [{**r, 'rel_display': apply_mask(nfc(r['rel']), names)} for r in list(rows)]
        view = {'id': job['id'], 'state': job['state'], 'queue_id': job['queue_id'], 'retried': job['retried'],
                'long_rounds': job.get('long_rounds', 0),
                'retry_error': job.get('retry_error'),
                'total': len(job['items']), 'conversion': conversion,
                'saving': _place(apply_mask(nfc(current), names)) if current and job['state'] == 'publishing' else None,
                'published': shown(job['published']), 'failed': shown(job['failed']), 'error': job['error'],
                'stop_requested': bool(job.get('stop_requested')), 'remaining': len(job.get('remaining', [])),
                'stop_reason': job.get('stop_reason'),
                'failed_folder': job.get('failed_folder'), 'failed_folder_error': job.get('failed_folder_error'),
                'mask_rule_set': job.get('mask_rule_set'), 'mask_skipped_kinds': list(job.get('mask_skipped_kinds') or []),
                'masked_total': _masked_total(job['published'])}
        if job['state'] == 'finished':
            check = self._obsidian(job['target'])    # whether [Obsidian에서 열기] can work; the link is not sent
            view['obsidian'] = {'openable': check['openable'], 'reason': check['reason']}
        if job['state'] == 'stopped':
            # What [이어하기] picks again once a new preview still shows these documents as new or changed.
            left = job['remaining']
            view['resume'] = {'selected': sorted(r for r in left if r not in job['new_versions']),
                              'new_versions': sorted(r for r in left if r in job['new_versions'])}
        return view


# Whole-document failures a smaller input can avoid. Not the output-size limit: the merged result of the
# ranges is as large as the whole result.
SMALL_SPLIT_CODES = ('DOCUMENT_MEMORY_BUDGET_EXCEEDED', 'PDF_JVM_MEMORY_LIMIT', 'PDF_SOURCE_CONTAINER_BYTE_LIMIT',
                     'LIBRARY_FILE_TIMEOUT')


def request_small_split(queue, job_id):
    from .conversion_options import request_small_split as record
    return record(queue, job_id)


def _refused_scans(queue):
    """PDFs this run skipped because an earlier version refused them for having no text layer. Read-only."""
    import sqlite3
    try:
        with sqlite3.connect((Path(queue) / 'queue.sqlite').as_uri() + '?mode=ro', uri=True, timeout=1) as db:
            rows = db.execute("SELECT j.id, i.relative_path FROM jobs j JOIN library_items i ON i.job_id=j.id "
                              "WHERE j.state='deferred_failed' AND j.error='OCR_REQUIRED_NO_EXTRACTABLE_TEXT' ORDER BY j.id").fetchall()
    except (OSError, sqlite3.Error):
        return []
    return [job_id for job_id, rel in rows if isinstance(rel, str) and rel.lower().endswith('.pdf')
            and re.fullmatch(r'[A-Za-z0-9_-]{1,80}', str(job_id))]


def _split_tried_before(queue, job_id):
    """Whether the earlier failure this queue item was skipped for came from a run that had already been asked
    to convert the document in small page ranges. True also when that cannot be read: then nothing is retried
    unasked. Read-only."""
    import sqlite3
    try:
        with sqlite3.connect((Path(queue) / 'queue.sqlite').as_uri() + '?mode=ro', uri=True, timeout=1) as db:
            row = db.execute('SELECT reference_json FROM prior_failures WHERE job_id=?', (job_id,)).fetchone()
        ref = json.loads(row[0])
        earlier, attempt = Path(ref['queue_path']), ref['attempt_id']
        if (not earlier.is_absolute() or type(attempt) is not int or earlier.parent != Path(queue).parent
                or earlier.is_symlink()):
            return True
        with sqlite3.connect((earlier / 'queue.sqlite').as_uri() + '?mode=ro', uri=True, timeout=1) as db:
            found = db.execute('SELECT job_id FROM attempts WHERE id=?', (attempt,)).fetchone()
        if not found or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', str(found[0])):
            return True
        return (earlier / 'split-requests' / (str(found[0]) + '.json')).is_file()
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
        return True


def _small_split_candidates(queue, states=('failed',)):
    """[(job id, relative path)] of PDFs in this queue that failed whole with a size, memory or time code and
    were neither converted in page ranges nor asked to be yet. Read-only."""
    import sqlite3
    queue = Path(queue)
    with sqlite3.connect((queue / 'queue.sqlite').as_uri() + '?mode=ro', uri=True, timeout=1) as db:
        rows = db.execute('SELECT j.id,i.relative_path FROM jobs j JOIN library_items i ON i.job_id=j.id'
                          f" WHERE j.state IN ({','.join('?' * len(states))}) AND j.error IN ({','.join('?' * len(SMALL_SPLIT_CODES))})"
                          ' ORDER BY j.id', (*states, *SMALL_SPLIT_CODES)).fetchall()
    return [(job_id, rel) for job_id, rel in rows
            if str(rel).lower().endswith('.pdf')
            and not any((queue / 'items' / job_id).glob('chunk-ledger-*'))
            and not (queue / 'split-requests' / (job_id + '.json')).is_file()]


# A runaway guard only: a round goes on from the finished ranges for as long as it gets somewhere.
LONG_PDF_ROUNDS = 48
LONG_PDF_MERGE_ROUNDS = 2
# The memory code: a range that met the per-document memory budget is recorded as failed in the ledger, and
# the next round converts it as two halves (pdf_chunks.convert), so a retry gets somewhere.
LONG_PDF_CUT = ('LIBRARY_FILE_TIMEOUT', 'PDF_CHUNK_PARTIAL', 'DOCUMENT_MEMORY_BUDGET_EXCEEDED')


def _long_pdf_progress(queue):
    """{job id: {'done', 'tried', 'covered'}} for the failed documents of this queue that were being converted
    in page ranges when the deadline cut them. done: finished ranges. tried: ranges with any outcome; it grows
    when a failed range is retried as two halves, down to single pages. covered: the finished ranges hold every
    page, so only merging is left. Read-only; a document with no finished or tried range is not listed."""
    import sqlite3
    queue = Path(queue)
    with sqlite3.connect((queue / 'queue.sqlite').as_uri() + '?mode=ro', uri=True, timeout=1) as db:
        rows = db.execute(f"SELECT id FROM jobs WHERE state='failed' AND error IN ({','.join('?' * len(LONG_PDF_CUT))})",
                          LONG_PDF_CUT).fetchall()
    found = {}
    for (job_id,) in rows:
        done = tried = pages = total = 0
        for ledger in (queue / 'items' / job_id).glob('chunk-ledger-*'):
            try:
                total = max(total, int(json.loads((ledger / 'binding.json').read_text()).get('page_count') or 0))
            except (OSError, ValueError, TypeError, AttributeError):
                pass
            for ranges in (ledger / 'ranges').glob('pages-*'):
                receipts = sorted(ranges.glob('receipt-*.json'))
                try:
                    last = json.loads(receipts[-1].read_text()) if receipts else None
                except (OSError, ValueError):
                    continue
                if not isinstance(last, dict):
                    continue
                tried += 1
                if last.get('status') == 'completed':
                    done += 1
                    first_page, last_page = last.get('first_page'), last.get('last_page')
                    if type(first_page) is int and type(last_page) is int and last_page >= first_page:
                        pages += last_page - first_page + 1
        if tried:
            found[job_id] = {'done': done, 'tried': tried, 'covered': bool(total) and pages >= total}
    return found


def _preparing(queue):
    """The next document in the queue's processing order still waiting: the one the worker is
    fingerprinting and inspecting. Read-only, one row; None when it cannot be read."""
    import sqlite3
    from .library import database, load_binding
    from .library_plan import has_schedule
    try:
        binding = load_binding(queue)
        with database(Path(queue) / 'queue.sqlite', timeout=1) as db:
            ordered = has_schedule(binding, db)
            join, order = (' JOIN processing_schedule s ON s.job_id=j.id', 's.ordinal') if ordered else ('', 'j.id')
            row = db.execute('SELECT i.relative_path AS name FROM jobs j JOIN library_items i ON i.job_id=j.id'
                             f"{join} WHERE j.state='waiting' ORDER BY {order} LIMIT 1").fetchone()
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
        return None
    return _place(row['name']) if row and row['name'] else None


FAILED_STATES = ('failed', 'deferred_failed', 'failure_blocked')
FAILED_SHOWN = 500


def _failed_so_far(queue):
    """Documents this queue could not convert so far, with the library's reason code, for the list
    under the ④ count. Read-only, at most FAILED_SHOWN rows; [] when it cannot be read."""
    import sqlite3
    from .library import database
    try:
        with database(Path(queue) / 'queue.sqlite', timeout=1) as db:
            rows = db.execute('SELECT i.relative_path AS name,j.state,j.error FROM jobs j JOIN library_items i ON i.job_id=j.id'
                              f" WHERE j.state IN ({','.join('?' * len(FAILED_STATES))}) ORDER BY j.id LIMIT ?",
                              (*FAILED_STATES, FAILED_SHOWN)).fetchall()
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
        return []
    # carried: the same version failed in an earlier run, so this run did not convert it again (deferred_failed).
    return [{**_place(r['name']), 'error': 'VAULT_SYNC_CONVERSION_' + str(r['state']).upper(),
             'reason': r['error'] if isinstance(r['error'], str) and FAILURE_REASON.fullmatch(r['error']) else None,
             'carried': r['state'] == 'deferred_failed'}
            for r in rows if r['name']]


def _masked_total(published):
    """How many places 변환하면서 가리기 hid across the saved notes; None when no rule set was applied."""
    rows = [p.get('masked') for p in list(published) if isinstance(p, dict) and isinstance(p.get('masked'), dict)]
    return sum(sum(m.values()) for m in rows) if rows else None


def _place(rel):
    """The document being worked on, as file name and the folder it sits in (relative to the source)."""
    rel = nfc(rel)
    return {'name': posixpath.basename(rel), 'folder': posixpath.dirname(rel)}


def _keys(body, allowed):
    if set(body) - allowed:
        raise SyncError('UNEXPECTED_FIELDS')


def _error(exc):
    text = str(exc) if exc.args else type(exc).__name__
    return text if re.fullmatch(r'[A-Z0-9_]{3,80}', text) else type(exc).__name__
