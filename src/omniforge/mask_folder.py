"""Write a masked copy of a whole folder of Markdown notes into another folder.

    python3 -B -m omniforge.mask_folder --src NOTES --dst COPY [--names-xlsx LIST.xlsx] [--apply] [--json]

Every .md under --src is masked in memory with apply_mask_rules and written to the same relative
path under --dst, also when nothing in it was masked: the copy is the whole folder. Without --apply
nothing is written. A second run rewrites only the copies whose masked bytes differ. Nothing is
ever deleted; copies this run could not match to a source (gone, skipped or failed) are listed as
dst_only. Text is read as NFC, so a copy of a note written in decomposed Hangul is composed.

Nothing but the copies is kept: no state file, no log, no receipt. The name list is read into
memory and never printed; the summary holds counts and paths only.

Limits: file and folder names are not masked. A listed name is found as written in the list (a
given name alone, a nickname or a URL-encoded name is not). Kinds other than listed names are left
alone inside link, code, HTML and math syntax, as in the app. No search finds everything.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import unicodedata

from .markdown_batch import MASK_KIND_LABELS, MASK_TYPES, RISKY_MASK_KINDS, apply_mask_rules
from .markdown_privacy import PrivacyError
from . import xlsx_names

MAX_NOTE_BYTES = 64 * 1024 * 1024       # apply_mask_rules holds a note whole
NEEDS_INPUT = ('literal', 'phrase')     # kinds that need text this command does not take
DEFAULT_KINDS = tuple(k for k in MASK_TYPES if k not in RISKY_MASK_KINDS + NEEDS_INPUT + ('name_list',))
KINDS = tuple(k for k in MASK_TYPES if k not in NEEDS_INPUT)
STYLES = ('type', 'all')                # (이름)·010-****-**** or (가림); never a shape that keeps part of a value
NAME_MARK = {'type': '(이름)', 'all': '(가림)'}
# Every marker a mask may have written (markdown_batch._replacement): never searched again for a listed name.
MARKS = ('(이름)', '(가림)', '(전화번호)', '(주소)', '(학번)', '(차량번호)', '(신분번호)', '(학교명)', '(문서번호)', '(이메일)',
         '(생년월일)', '(문구)', '(계좌번호)')
TEMP_NAME = '.omniforge-mask-%d.tmp'   # short and fixed, so a long note name never pushes it past the name limit


class UsageError(Exception):
    pass


def _hidden(name):
    return name.startswith('.')


def _within(inner, outer):
    """inner is outer or lies under it; existing paths are compared as files, so case and links do not hide it."""
    inner, outer = Path(os.path.realpath(inner)), Path(os.path.realpath(outer))
    for path in (inner, *inner.parents):
        if path == outer: return True
        try:
            if os.path.samefile(path, outer): return True
        except OSError:
            pass
    return False


def _rules(kinds, style, names):
    rules = [dict(mode='mask', pattern_kind=k, mask_style=style) for k in kinds if k != 'name_list']
    if 'name_list' in kinds:
        rules.append(dict(mode='mask', pattern_kind='name_list', names=names, variants=True, mask_style=style))
    return rules


def _name_pass(text, names, style):
    """Listed names apply_mask_rules left inside link, code or HTML syntax: [[name]], [name](x), `name`, tags.

    A shared copy must not keep a listed name, so these are masked too; such a link no longer
    resolves in the copy. Markers already written are stepped over, not searched."""
    marks = set(MARKS)
    pattern = re.compile('|'.join(re.escape(n) for n in sorted(MARKS, key=len, reverse=True) + sorted(names, key=len, reverse=True)))
    count = 0
    def swap(match):
        nonlocal count
        if match.group() in marks: return match.group()
        count += 1
        return NAME_MARK[style]
    return pattern.sub(swap, text), count


def mask_text(text, rules, style):
    """(masked text, {kind: count}, listed names masked inside syntax)."""
    text, counts = apply_mask_rules(text, rules) if rules else (text, {})
    names = next((r['names'] for r in rules if r['pattern_kind'] == 'name_list'), None)
    inside = 0
    if names:
        text, inside = _name_pass(text, names, style)
        if inside: counts['name_list'] = counts.get('name_list', 0) + inside
    return text, counts, inside


def _sources(src):
    """(.md files as relative posix paths, [(path, reason)] skipped, [(path, reason)] folders that could not be listed).

    Links and hidden entries are never entered."""
    found, skipped, failed = [], [], []
    def unreadable(error):
        failed.append((Path(error.filename).relative_to(src).as_posix() if error.filename else '.', 'folder_unreadable'))
    for folder, dirs, files in os.walk(src, followlinks=False, onerror=unreadable):
        rel = Path(folder).relative_to(src)
        keep = []
        for name in sorted(dirs):
            if os.path.islink(os.path.join(folder, name)): skipped.append(((rel / name).as_posix(), 'symlink'))
            elif _hidden(name): skipped.append(((rel / name).as_posix(), 'hidden'))
            else: keep.append(name)
        dirs[:] = keep
        for name in sorted(files):
            if not name.lower().endswith('.md'): continue
            path = (rel / name).as_posix()
            full = os.path.join(folder, name)
            if os.path.islink(full): skipped.append((path, 'symlink'))
            elif _hidden(name): skipped.append((path, 'hidden'))
            elif not os.path.isfile(full): skipped.append((path, 'not_a_file'))
            else: found.append(path)
    return found, skipped, failed


def _copies(dst):
    """Relative posix paths of the .md copies already under dst (links and hidden entries left out)."""
    found = set()
    if not os.path.isdir(dst): return found
    for folder, dirs, files in os.walk(dst, followlinks=False):
        rel = Path(folder).relative_to(dst)
        dirs[:] = [d for d in sorted(dirs) if not _hidden(d) and not os.path.islink(os.path.join(folder, d))]
        for name in files:
            if name.lower().endswith('.md') and not _hidden(name) and not os.path.islink(os.path.join(folder, name)):
                found.add((rel / name).as_posix())
    return found


def _target(dst, rel, create):
    """dst/rel, refusing a link anywhere on the way so a copy never lands outside dst."""
    path = Path(dst)
    parts = Path(rel).parts
    for index, part in enumerate(parts):
        path = path / part
        if path.is_symlink(): raise OSError('SYMLINK_IN_COPY')
        last = index == len(parts) - 1
        if last:
            if path.exists() and not path.is_file(): raise OSError('COPY_NOT_A_FILE')
        elif path.exists():
            if not path.is_dir(): raise OSError('COPY_FOLDER_BLOCKED')
        elif create:
            path.mkdir()
    return path


def _write(path, data):
    temp = path.with_name(TEMP_NAME % os.getpid())
    # A file already under that name is not ours: the open fails and it is left as it is.
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(data); handle.flush(); os.fsync(handle.fileno())
        os.replace(temp, path)
    except BaseException:
        # Only the temporary file this call made; never a copy or a source.
        try: os.unlink(temp)
        except OSError: pass
        raise


def run(src, dst, *, kinds=None, style='type', names=None, apply=False):
    """Mask src into dst; returns the summary dict. Raises UsageError for arguments and paths."""
    if style not in STYLES: raise UsageError('STYLE_INVALID')
    names = list(names or [])
    if kinds is None:
        kinds = DEFAULT_KINDS + (('name_list',) if names else ())
    kinds = tuple(dict.fromkeys(kinds))
    if not kinds or any(k not in KINDS for k in kinds): raise UsageError('KINDS_INVALID')
    if 'name_list' in kinds and not names: raise UsageError('NAME_LIST_REQUIRED')
    if names and 'name_list' not in kinds: raise UsageError('NAME_LIST_UNUSED')
    src, dst = os.path.abspath(src), os.path.abspath(dst)
    if not os.path.isdir(src): raise UsageError('SRC_NOT_A_FOLDER')
    if os.path.lexists(dst) and not os.path.isdir(dst): raise UsageError('DST_NOT_A_FOLDER')
    if _within(src, dst) or _within(dst, src): raise UsageError('SRC_DST_OVERLAP')
    rules = _rules(kinds, style, names)
    try:
        mask_text('', rules, style)
    except PrivacyError as error:
        raise UsageError(str(error)) from None

    found, skipped, failed = _sources(src)
    masked, done = {}, set()
    changed = written = unchanged = inside_total = 0
    if apply:
        try: os.makedirs(dst, exist_ok=True)
        except OSError: raise UsageError('DST_NOT_WRITABLE') from None
    for rel in found:
        full = os.path.join(src, rel)
        try:
            if os.path.getsize(full) > MAX_NOTE_BYTES:
                skipped.append((rel, 'too_large')); continue
            with open(full, 'rb') as handle: raw = handle.read()
        except OSError:
            failed.append((rel, 'read_failed')); continue
        try:
            # Composed form: a name typed as separate jamo (pasted from a macOS file name) is the same name.
            text = unicodedata.normalize('NFC', raw.decode('utf-8'))
        except UnicodeDecodeError:
            skipped.append((rel, 'not_utf8')); continue
        try:
            text, counts, inside = mask_text(text, rules, style)
        except PrivacyError as error:
            failed.append((rel, str(error))); continue
        data = text.encode('utf-8')
        try:
            target = _target(dst, rel, apply)
            try: same = target.is_file() and target.stat().st_size == len(data) and target.read_bytes() == data
            except OSError: same = False   # a copy that cannot be read is replaced
            if same: unchanged += 1
            else:
                changed += 1
                if apply: _write(target, data); written += 1
        except OSError as error:
            code = error.args[0] if error.args and error.args[0] in ('SYMLINK_IN_COPY', 'COPY_NOT_A_FILE', 'COPY_FOLDER_BLOCKED') else 'write_failed'
            failed.append((rel, code)); continue
        done.add(rel)
        for kind, count in counts.items(): masked[kind] = masked.get(kind, 0) + count
        inside_total += inside
    # Copies this run neither wrote nor found up to date: the source is gone, or was skipped or failed this time.
    dst_only = sorted(_copies(dst) - done)
    rows = lambda pairs: [dict(path=p, reason=r) for p, r in sorted(pairs)]
    return dict(mode='apply' if apply else 'preview', kinds=list(kinds), style=style,
                documents=len(found), changed=changed, written=written, unchanged=unchanged,
                skipped=rows(skipped), failed=rows(failed),
                masked=dict(sorted(masked.items())), names_in_syntax=inside_total, dst_only=dst_only)


def _report(summary):
    lines = ['미리보기입니다. 아무것도 쓰지 않았습니다. 사본을 쓰려면 --apply를 붙이세요.' if summary['mode'] == 'preview'
             else '가린 사본을 썼습니다.',
             f"문서 {summary['documents']}개 · {'쓸' if summary['mode'] == 'preview' else '쓴'} 문서 "
             f"{summary['changed'] if summary['mode'] == 'preview' else summary['written']}개 · 그대로인 사본 {summary['unchanged']}개 · "
             f"건너뜀 {len(summary['skipped'])}개 · 실패 {len(summary['failed'])}개"]
    if summary['masked']:
        lines.append('가린 곳: ' + ', '.join(f'{MASK_KIND_LABELS.get(k, k)} {n}곳' for k, n in summary['masked'].items()))
        if summary['names_in_syntax']:
            lines.append(f"  이 가운데 링크·코드 안의 명단 이름 {summary['names_in_syntax']}곳(사본에서 그 링크는 끊어집니다)")
    else:
        lines.append('가린 곳: 없음')
    for title, key in (('건너뛴 것', 'skipped'), ('실패한 것', 'failed')):
        if summary[key]:
            lines.append(title + ':')
            lines.extend(f"  {row['path']} ({row['reason']})" for row in summary[key])
    if summary['dst_only']:
        lines.append('이번에 원본과 맞춰 보지 못한 사본(원본이 없거나 건너뜀·실패, 지우지 않았습니다):')
        lines.extend('  ' + path for path in summary['dst_only'])
    return '\n'.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python3 -B -m omniforge.mask_folder', description='Markdown 폴더를 가려서 다른 폴더에 전체 사본을 씁니다.')
    parser.add_argument('--src', required=True, help='원본 폴더(바꾸지 않습니다)')
    parser.add_argument('--dst', required=True, help='가린 사본을 쓸 폴더(원본과 겹치면 안 됩니다)')
    parser.add_argument('--names-xlsx', help='이름 명단 엑셀(첫 시트의 ‘이름’ 또는 ‘성명’ 열)')
    parser.add_argument('--kinds', help='가릴 종류를 쉼표로. 기본: ' + ','.join(DEFAULT_KINDS) + ' (+ 명단이 있으면 name_list). 고를 수 있는 것: ' + ','.join(KINDS))
    parser.add_argument('--style', default='type', choices=STYLES, help='type: (이름)·010-****-**** 같은 종류 표기(기본), all: (가림)')
    parser.add_argument('--apply', action='store_true', help='사본을 실제로 씁니다. 없으면 미리보기만 합니다.')
    parser.add_argument('--json', action='store_true', help='요약을 JSON 한 줄로 냅니다.')
    args = parser.parse_args(argv)   # argparse exits 2 on a bad argument
    try:
        names = None
        if args.names_xlsx:
            try:
                with open(args.names_xlsx, 'rb') as handle: data = handle.read(xlsx_names.MAX_INPUT + 1)
            except OSError:
                raise UsageError('NAMES_XLSX_UNREADABLE') from None
            try:
                names = xlsx_names.read_names(data)
            except PrivacyError as error:
                raise UsageError(str(error)) from None
            except Exception:
                raise UsageError('NAMES_XLSX_INVALID') from None
        kinds = None
        if args.kinds is not None:
            kinds = tuple(k.strip() for k in args.kinds.split(',') if k.strip())
            if names and 'name_list' not in kinds: kinds += ('name_list',)
        summary = run(args.src, args.dst, kinds=kinds, style=args.style, names=names, apply=args.apply)
    except UsageError as error:
        if args.json: print(json.dumps(dict(error=str(error)), ensure_ascii=False))
        else: print(f'실행할 수 없습니다: {error}', file=sys.stderr)
        return 2
    print(json.dumps(summary, ensure_ascii=False) if args.json else _report(summary))
    return 1 if summary['failed'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
