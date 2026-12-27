"""변환하지 못한 문서 모으기: a vault save that ends with failures leaves them in the vault folder.

    <target>/_변환 못한 문서/<저장을 시작한 시각>/변환 못한 문서 목록.md
    <target>/_변환 못한 문서/<저장을 시작한 시각>/원본/<source-relative path>

The list note says why each document was not converted; 원본/ holds copies of the source files,
unmasked as they are. Everything is create-only (nothing existing is opened for writing), and a
source version already copied into an earlier folder is not copied again: the note points there.
The vault index and the vault tidy skip the whole `_변환 못한 문서` folder.
"""
from __future__ import annotations
import datetime
import hashlib
import json
import os
import posixpath
import re
import shutil
import stat
import uuid
from pathlib import Path
from urllib.parse import quote

from . import vault_sync as vs

FOLDER = vs.FAILED_FOLDER
NOTE = '변환 못한 문서 목록.md'
COPIES = '원본'
RESERVE = 1024**3  # free space kept on the vault's disk after the copies
CHUNK = 1024 * 1024

_mb = lambda value: f'({round(value / 1048576)}MB)' if isinstance(value, int) and value > 0 else ''
_pages = lambda value: f'({value}쪽)' if isinstance(value, int) and value > 0 else ''
# 원인별 문장. 화면(web_static/vault_sync.js FAILURE_CAUSES)과 같은 원인 이름을 쓰고, 노트에 맞게 줄였다.
CAUSES = {
    'secret': lambda l: '암호가 걸린 문서예요. 암호를 푼 사본을 원본 폴더에 넣으면 다음 저장에서 변환할 수 있어요.',
    'scan': lambda l: '글자가 없는 스캔 PDF예요. 이 Mac 안에서 글자 인식(OCR)을 해 봤지만 읽을 수 있는 글자를 찾지 못했어요. 손글씨만 있거나 아주 흐린 스캔일 수 있어요.',
    'scanold': lambda l: '글자가 없는 스캔 PDF라서 예전에는 변환하지 못했어요. 이제는 이 Mac 안에서 글자 인식(OCR)으로 읽을 수 있으니 다시 시도해 보세요.',
    'sparse': lambda l: '글자를 거의 읽어 내지 못한 PDF예요(스캔이거나 글꼴이 깨짐). 글자가 있는 PDF로 다시 저장한 사본이 필요해요.',
    'large': lambda l: '문서가 너무 커서, 앱이 쪽을 잘게 나눠 다시 해 봤지만 변환하지 못했어요. 쪽을 나눈 사본을 원본 폴더에 넣어 주세요.',
    'pages': lambda l: f"쪽수가 한도{_pages(l.get('pdf_pages'))}를 넘어요. 쪽을 나눈 사본이 필요해요.",
    'long': lambda l: '쪽을 나눠 이어서 바꿨지만 끝내 바꾸지 못한 쪽이 있어요. 그 쪽을 뺀 사본을 원본 폴더에 넣으면 더 확실해요.',
    'bytes': lambda l: f"PDF 파일이 한도{_mb(l.get('pdf_bytes'))}를 넘어요. 그림을 줄인 사본이 필요해요.",
    'package': lambda l: f"변환 결과(본문과 그림)가 노트 하나의 한도{_mb(l.get('package_bytes'))}를 넘고, 쪽 단위로 나눠 저장할 수도 없는 문서예요. 쪽을 나누거나 그림을 줄인 사본이 필요해요.",
    'heavypage': lambda l: f"한 쪽의 그림만으로 노트 하나의 한도{_mb(l.get('package_bytes'))}를 넘어요. 그 쪽의 그림을 줄인 사본이 필요해요.",
    'table': lambda l: '표(엑셀 시트)가 너무 커요. 시트를 나누거나 빈 행·열을 지운 사본이 필요해요.',
    'slides': lambda l: '슬라이드가 너무 많거나 슬라이드 처리량이 한도를 넘었어요. 슬라이드를 나눈 사본이 필요해요.',
    'transient': lambda l: '일시적인 문제일 수 있어요. 다음 미리보기의 ‘지난번 실패’에서 다시 시도해 보세요.',
    'crowded': lambda l: '변환기 메모리가 차서 이번에는 바꾸지 못했어요. 문서의 문제가 아닐 수 있어요. 다시 시도해 보세요.',
    'format': lambda l: '형식을 알 수 없거나 깨진 파일이에요. 원본 파일이 다른 프로그램에서 열리는지 확인해 주세요.',
    'pptx': lambda l: 'PPTX 안의 슬라이드 연결 정보가 깨져 있어요. PowerPoint나 Keynote에서 새 이름으로 저장한 사본이 필요해요.',
    'ppt': lambda l: '옛 PPT 형식의 글 상자 구조를 확실히 읽지 못했어요. PowerPoint에서 .pptx로 저장한 사본이 필요해요.',
    'internal': lambda l: '앱 안에서 변환 결과를 맞추지 못했어요. 원본 문서의 문제는 아니에요. 다시 시도해 보세요.',
    'empty': lambda l: '내용이 없는 빈 파일이에요.',
    'malformed': lambda l: '변환기가 문서 안의 구조를 읽지 못했어요. 원래 프로그램(PowerPoint·한글·Word 등)에서 새 이름으로 저장한 사본이 필요해요.',
    'emptyout': lambda l: '변환은 됐지만 읽어 낸 글자가 없어요(그림만 있거나 스캔이거나 빈 문서).',
    'html': lambda l: '웹 문서(.html)가 너무 크거나 태그가 너무 깊게 겹쳐 있거나 글자 인코딩을 알 수 없어 바꾸지 못했어요. 필요한 부분만 UTF-8로 따로 저장한 사본이 필요해요.',
    'text': lambda l: '글 파일(.txt) 안에 글자가 아닌 데이터가 섞여 있거나 글자 인코딩을 알 수 없어요. UTF-8로 다시 저장한 사본이 필요해요.',
    'image': lambda l: '그림 크기(가로×세로 픽셀)가 한도를 넘어요. 그림을 줄인 사본이 필요해요.',
    'source': lambda l: f"원본 파일이 한도{_mb(l.get('source_bytes'))}보다 커요. 나누거나 그림을 줄인 사본이 필요해요.",
    'changed': lambda l: '변환하는 사이에 원본 파일이 바뀌었어요. 다시 시도하면 바뀐 파일로 변환해요.',
    'timeout': lambda l: '문서 하나에 정해진 시간 안에 변환을 끝내지 못했어요. 다시 시도해 볼 수 있고, 쪽을 나눈 사본을 원본 폴더에 넣으면 더 확실해요.',
    'crash': lambda l: '변환기가 이 문서를 바꾸다가 오류로 멈췄어요. 다시 시도해 보고, 또 실패하면 원래 프로그램에서 새 이름으로 저장한 사본을 원본 폴더에 넣어 주세요.',
    'pdfimage': lambda l: 'PDF 안에 이 앱이 다루지 못하는 형식의 그림이 들어 있어요. 미리보기 앱 등에서 PDF로 다시 내보낸 사본이 필요해요.'}
# 변환기 코드(library jobs.error) → 원인. 화면의 FAILURE_REASON_CAUSE와 같아야 한다(test_vault_failed_folder가 맞춰 본다).
REASON_CAUSE = {
    'PASSWORD_REQUIRED': 'secret', 'DOCUMENT_ENCRYPTED': 'secret', 'ANYDOC_ENCRYPTED_DOCUMENT': 'secret',
    'OCR_REQUIRED_NO_EXTRACTABLE_TEXT': 'scanold', 'SCAN_TEXT_NOT_RECOGNIZED': 'scan', 'DOCUMENT_MEMORY_BUDGET_EXCEEDED': 'large',
    'LIBRARY_MEMORY_BUDGET_EXCEEDED': 'crowded', 'EXISTING_CONVERTER_MISSING': 'transient',
    'LIBRARY_FILE_TIMEOUT': 'timeout', 'LIBRARY_FILE_CANCELLED': 'transient',
    'SOURCE_FORMAT_UNKNOWN': 'format', 'DOCUMENT_FORMAT_UNKNOWN': 'format', 'DOCUMENT_UNSUPPORTED': 'format',
    'DOCUMENT_CORRUPT': 'format', 'SOURCE_EMPTY': 'empty', 'SOURCE_CONTAINER_INVALID': 'format',
    'NATIVE_INSPECTION_DOCUMENT_FAILED': 'format', 'SOURCE_CONTAINER_RESOURCE_LIMIT': 'large',
    'PDF_SOURCE_ADMISSION_PAGE_LIMIT': 'pages', 'PDF_CHUNK_PARTIAL': 'long', 'PDF_CHUNK_INSPECTION_FAILED': 'format',
    'PDF_SOURCE_CONTAINER_BYTE_LIMIT': 'bytes', 'LIBRARY_OUTPUT_PACKAGE_LIMIT': 'package',
    'LIBRARY_OUTPUT_PAGE_LIMIT': 'heavypage', 'LIBRARY_OUTPUT_PART_LIMIT': 'heavypage',
    'PDF_SOURCE_TEXT_PAGE_EMPTY_REVIEW_REQUIRED': 'sparse', 'SOURCE_TABLE_RESOURCE_LIMIT': 'table',
    'PPTX_SLIDE_RESOURCE_LIMIT': 'slides', 'PPTX_SLIDE_RELATIONSHIP_INVALID': 'pptx',
    'PPT_TEXT_REFERENCE_AMBIGUOUS': 'ppt', 'BUNDLE_LINK_ASSET_MISSING': 'internal',
    'BUNDLE_COMPACT_REFERENCE_UNSUPPORTED': 'internal', 'SOURCE_HANCOM_INVENTORY_BINDING_MISMATCH': 'internal',
    'ANYDOC_MALFORMED_DOCUMENT': 'malformed', 'EMPTY_MARKDOWN': 'emptyout', 'PDF_JVM_MEMORY_LIMIT': 'large',
    'CONVERTER_NONZERO_EXIT': 'crash', 'TXT_BINARY_CONTROL_CHARACTER': 'text',
    'TXT_BINARY_OR_UNMARKED_WIDE_ENCODING': 'text', 'TXT_ENCODING_UNKNOWN': 'text',
    'HTML_BINARY_OR_UNMARKED_WIDE_ENCODING': 'html', 'HTML_ENCODING_UNKNOWN': 'html', 'HTML_INPUT_RESOURCE_LIMIT': 'html',
    'HTML_NESTING_LIMIT': 'html', 'HTML_RESOURCE_LIMIT': 'html', 'HTML_TABLE_RESOURCE_LIMIT': 'html',
    'PDF_CHUNK_OUTPUT_LIMIT': 'package', 'PAGE_RECOVERY_PACKAGE_LIMIT': 'package', 'PNG_DECODE_FAILED': 'format',
    'PNG_PIXEL_RESOURCE_LIMIT': 'image', 'LIBRARY_SOURCE_SIZE_LIMIT': 'source', 'SELECTED_DOCUMENT_CHANGED': 'changed',
    'PDF_CHUNK_SOURCE_PAGE_CHANGED': 'changed', 'LIBRARY_RSS_MONITOR_UNAVAILABLE': 'transient',
    'XLSX_FORMULA_GROUP_RESOURCE_LIMIT': 'table', 'PDF_SOURCE_EMBEDDED_IMAGE_FORMAT_UNVERIFIED': 'pdfimage'}
# 저장 단계에서 난 실패(변환은 됐거나 변환과 무관).
SAVE_ERRORS = {
    'VAULT_SYNC_SOURCE_CHANGED': '변환하는 사이 원본 파일이 바뀌어서 저장하지 않았어요. 미리보기를 다시 만들어 주세요.',
    'VAULT_SYNC_NOTE_TOO_LARGE': '변환한 노트가 너무 커서 볼트에 저장하지 못했어요.',
    'FileExistsError': '같은 이름의 파일이 볼트에 이미 있어서 저장하지 않았어요.'}
NO_COPY = {'space': '볼트 디스크에 남은 공간이 부족해서 사본을 만들지 못했어요.',
           'write': '볼트에 사본을 쓰다가 실패했어요. 이 폴더에 같은 이름의 파일이 남아 있으면 온전하지 않을 수 있어요.',
           'missing': '원본 파일을 읽지 못해서 사본을 만들지 못했어요.',
           'name': '파일 이름을 볼트에 쓸 수 없어서 사본을 만들지 못했어요.'}


def reason_text(error, reason=None, limits=None):
    """Why one document was not converted or saved, as a sentence for the list note."""
    cause = CAUSES.get(REASON_CAUSE.get(str(reason or '')))
    if cause:
        return cause(limits or {})
    text = SAVE_ERRORS.get(str(error or ''))
    if text is None:
        text = ('문서를 MD로 바꾸지 못했어요. 원본 파일이 열리는지 확인해 주세요.'
                if str(error or '').startswith('VAULT_SYNC_CONVERSION_') else '볼트에 저장하지 못했어요.')
        code = reason or (None if str(error or '').startswith('VAULT_SYNC_CONVERSION_') else error)
        if code and vs.FAILURE_REASON.fullmatch(str(code)):
            text += f' (원인 코드: {code})'
    return text


def folder_stamp(started_at):
    """'2026-11-22 14시32분05초' from the job's start time; now when that is missing or odd."""
    try:
        moment = datetime.datetime.fromisoformat(started_at)
    except (TypeError, ValueError):
        moment = datetime.datetime.now().astimezone()
    return moment.strftime('%Y-%m-%d %H시%M분%S초')


def _key(rel, sha):
    return hashlib.sha256(f'{vs.nfc(rel)}\0{sha}'.encode()).hexdigest()[:32]


def _collected(store, rel, sha):
    """Where this exact source version was copied before (vault-base relative path), or None."""
    try:
        row = json.loads((store.folder / 'collected' / f'{_key(rel, sha)}.json').read_text())
    except (OSError, ValueError):
        return None
    copy = row.get('copy') if isinstance(row, dict) else None
    try:  # only a path this module could have written: below a `_변환 못한 문서` folder, no dots
        return copy if f'/{FOLDER}/' in '/' + vs._relative(copy) else None
    except vs.SyncError:
        return None


def _record_collected(store, rel, sha, copy):
    """App state only, replaced atomically; a failed write only means one more copy next time."""
    folder = store.folder / 'collected'
    try:
        folder.mkdir(exist_ok=True, mode=0o700)
        temp = folder / f'.{uuid.uuid4().hex}.tmp'
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'w') as handle:
            json.dump({'schema': vs.SCHEMA, 'rel': vs.nfc(rel), 'sha256': sha, 'copy': copy,
                       'recorded_at': vs._now()}, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, folder / f'{_key(rel, sha)}.json')
    except OSError:
        pass


class Unreadable(Exception):
    """The source file could not be read (gone, a symlink, not a regular file)."""


def _copy_new(base_fd, rel, source):
    """Create-only streamed copy of one source file into the vault; returns the copy's sha256.
    An existing name raises FileExistsError and is left untouched. Symlinks are not followed."""
    parts = vs._relative(rel).split('/')
    try:
        origin = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as exc:
        raise Unreadable() from exc
    try:
        if not stat.S_ISREG(os.fstat(origin).st_mode):
            raise Unreadable()
        fd = vs._open_dir(base_fd, parts[:-1], True)
        try:
            out = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=fd)
            digest = hashlib.sha256()
            with os.fdopen(out, 'wb') as handle:
                while True:
                    try:
                        chunk = os.read(origin, CHUNK)
                    except OSError as exc:
                        raise Unreadable() from exc
                    if not chunk:
                        break
                    digest.update(chunk)
                    handle.write(chunk)
                handle.flush()
                os.fsync(handle.fileno())
            return digest.hexdigest()
        finally:
            os.close(fd)
    finally:
        os.close(origin)


def _size(path):
    try:
        info = os.stat(path, follow_symlinks=False)
        return info.st_size if stat.S_ISREG(info.st_mode) else None
    except OSError:
        return None


_MD = re.compile(r'([\\`*_\[\]<>#|~])')
_plain = lambda text: _MD.sub(r'\\\1', text)  # a file name shown as text, never as Markdown or HTML


def _link(text, rel):
    from .link_paths import destination
    return f"[{_plain(text)}](<{destination(rel)}>)"


def _note(job, stamp, rows, limits):
    fresh = [r for r in rows if not r['carried']]
    carried = [r for r in rows if r['carried']]
    left = len(job.get('remaining') or [])
    copied = sum(1 for r in rows if r['copy'] == 'new')
    # Names on the note's lines are hidden like the saved notes and the screen (가릴 이름); the copies
    # themselves and the links to them keep the real file names.
    names = job.get('mask_names') or ()
    shown = lambda text: _plain(vs.apply_mask(vs.nfc(text), names))
    lines = ['# 변환 못한 문서 목록', '',
             f'- 저장을 시작한 시각: {stamp}',
             f"- 원본 폴더: {shown(str(job['source']))}",
             f"- 볼트 폴더: {shown(str(job['target']))}",
             f'- 변환하지 못한 문서 {len(rows)}개 · 이 폴더에 모은 원본 사본 {copied}개'
             + (f' · 멈춰서 끝까지 바꾸지 못한 문서 {left}개' if left else ''), '',
             f'> 이 폴더의 `{COPIES}` 안 파일은 이름과 내용 모두 개인정보를 가리지 않은 원본 그대로예요.',
             '> OmniForge가 저장을 마치며 만든 기록이에요. 이 폴더는 지워도 원본 폴더와 다른 노트에는 영향이 없어요.', '']

    def block(title, group):
        if not group:
            return
        lines.extend([f'## {title} ({len(group)}개)', ''])
        for r in group:
            name, folder = posixpath.basename(r['rel']), posixpath.dirname(r['rel'])
            lines.append(f"- [ ] **{shown(name)}** (폴더: {shown(folder) if folder else '원본 폴더 맨 위'})")
            lines.append(f"    - 이유: {reason_text(r['error'], r['reason'], limits)}")
            if r['copy'] == 'new':
                lines.append(f"    - 원본 사본: {_link(vs.apply_mask(vs.nfc(name), names), posixpath.join(COPIES, r['rel']))}"
                             + (' · 미리보기 뒤에 원본이 바뀌었어요. 사본은 지금 원본 그대로예요.' if r['changed'] else ''))
            elif r['copy'] == 'earlier':
                place = r['earlier'].split('/' + COPIES + '/')[0]  # the earlier folder, from the vault folder
                lines.append(f"    - 원본 사본: 앞서 모은 곳에 있어요 → {_link(place, posixpath.join('..', '..', r['earlier']))}")
            else:
                lines.append(f"    - 원본 사본 없음: {NO_COPY.get(r['copy'], NO_COPY['missing'])}")
        lines.append('')

    block('이번에 바꾸다 실패한 문서', fresh)
    block('지난번에 실패해서 이번에는 다시 바꾸지 않은 문서', carried)
    if left:
        lines.extend([f'## 멈춰서 끝까지 바꾸지 못한 문서 ({left}개)', '',
                      '실패가 아니에요. 앱의 [이어하기]로 이어서 저장할 수 있고, 여기에는 사본을 두지 않았어요.', ''])
    return ('\n'.join(lines)).encode('utf-8')


def collect(job, store, limits=None):
    """Write this job's failed-documents folder into the vault. Returns
    {'folder' (target-relative), 'listed', 'copied', 'earlier', 'not_copied'}, or None with no failures."""
    failed = [f for f in job.get('failed') or [] if isinstance(f.get('rel'), str)]
    if not failed:
        return None
    source, target = Path(job['source']), Path(job['target'])
    base = vs.vault_base(target)
    target_rel = target.relative_to(base).as_posix() if target != base else ''
    stamp = folder_stamp(job.get('started_at'))
    base_fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        parent = posixpath.join(target_rel, FOLDER) if target_rel else FOLDER
        folder = vs._free_name(base_fd, parent, vs._component(stamp, reserve=4), '', set())
        rows, seen = [], set()
        for f in failed:
            rel = f['rel']
            if rel in seen:
                continue
            seen.add(rel)
            sha = (job['items'].get(rel) or job['items'].get(vs.nfc(rel)) or {}).get('sha256')
            row = {'rel': rel, 'error': f.get('error'), 'reason': f.get('reason'), 'carried': bool(f.get('carried')),
                   'sha': sha, 'copy': 'missing', 'changed': False, 'earlier': None, 'size': _size(source / rel)}
            earlier = _collected(store, rel, sha) if sha else None
            try:
                found = bool(earlier) and vs._exists(base_fd, earlier)
            except OSError:
                found = False
            if found:
                row['copy'], row['earlier'] = 'earlier', (posixpath.relpath(earlier, target_rel) if target_rel else earlier)
            rows.append(row)
        wanted = [r for r in rows if r['copy'] != 'earlier' and r['size'] is not None]
        try:
            roomy = shutil.disk_usage(base).free >= sum(r['size'] for r in wanted) + RESERVE
        except OSError:  # unknown free space: the list is still written, without copies
            roomy = False
        for row in wanted:
            if not roomy:
                row['copy'] = 'space'
                continue
            copy_rel = posixpath.join(folder, COPIES, row['rel'])
            try:
                copied = _copy_new(base_fd, copy_rel, source / row['rel'])
            except vs.SyncError:
                row['copy'] = 'name'
                continue
            except Unreadable:
                continue
            except OSError:
                row['copy'] = 'write'
                continue
            row['copy'], row['changed'] = 'new', bool(row['sha']) and copied != row['sha']
            if row['sha'] and not row['changed']:
                _record_collected(store, row['rel'], row['sha'], copy_rel)
        vs._write_new(base_fd, posixpath.join(folder, NOTE), _note(job, stamp, rows, limits or {}))
    finally:
        os.close(base_fd)
    count = lambda kind: sum(1 for r in rows if r['copy'] == kind)
    return {'folder': posixpath.relpath(folder, target_rel) if target_rel else folder, 'listed': len(rows),
            'copied': count('new'), 'earlier': count('earlier'),
            'not_copied': len(rows) - count('new') - count('earlier'), 'no_space': bool(wanted) and not roomy}
