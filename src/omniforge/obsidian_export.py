"""Presentation-only Obsidian notes; committed source text stays untouched."""
from html import escape
from html.parser import HTMLParser
from bisect import bisect_left
import hashlib
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import quote, urlsplit

from . import reading

PROFILE = 'obsidian'
RESERVED = {'source', 'readme', 'bundle', 'quality', '자료와 한계'}
WINDOWS_RESERVED = re.compile(r'^(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\..*)?$', re.I)
ALT = r'(?:\\[^\n]|[^\\\]\n])*'
REFERENCE = re.compile(r'!\[(' + ALT + r')\]\[(' + ALT + r')\]')
SHORT_REFERENCE = re.compile(r'!\[(' + ALT + r')\](?![\[(])')
DEFINITION = re.compile(r'^ {0,3}\[(' + ALT + r')\]:\s*(?:<([^>\n]+)>|(\S+))(?:\s+.*)?$', re.M)
HTML_IMAGE = r'<img\b(?:[^>"\']|"[^"]*"|\'[^\']*\')*>'


def _escaped(value, position):
    count = 0
    while position and value[position - 1] == '\\':
        count += 1
        position -= 1
    return count % 2 == 1


_SEGMENTS = None


def segments(markdown):
    """Protect fenced/indented code and inline code using installed Markdown parser."""
    global _SEGMENTS
    if _SEGMENTS is None:
        from .text_memo import TextMemo
        _SEGMENTS = TextMemo(32 * 1024 * 1024)
    yield from _SEGMENTS.get(markdown, _segments)


def _segments(markdown):
    from markdown_it import MarkdownIt
    # CommonMark normalizes CR/LF; other Unicode separators remain contents.
    # Python splitlines also splits those separators and shifts token maps.
    offsets = [0] + [match.end() for match in re.finditer(r'\r\n|\r|\n', markdown)]
    if offsets[-1] != len(markdown):
        offsets.append(len(markdown))
    protected = []
    inline_windows = set()
    table_rows = set()
    in_table = False
    parser = MarkdownIt('commonmark').enable('table')
    environment, blocks = {}, []
    normalized = markdown.replace('\r\n', '\n').replace('\r', '\n').replace('\x00', '\ufffd')
    # Only block maps are needed here; inline rules run once per raw window.
    parser.block.parse(normalized, parser, environment, blocks)
    for token in blocks:
        if token.type == 'table_open':
            in_table = True
        elif token.type == 'table_close':
            in_table = False
        if token.type in {'fence', 'code_block'} and token.map:
            protected.append((offsets[token.map[0]], offsets[token.map[1]]))
        elif token.type == 'inline' and token.map:
            start, end = offsets[token.map[0]], offsets[token.map[1]]
            if not in_table:
                inline_windows.add((start, end))
            elif (start, end) not in table_rows:
                table_rows.add((start, end))
                # Table inline tokens share row maps. Bound matches to the
                # actual cells; an unescaped pipe separates cells in this
                # parser, including an unmatched backtick in another cell.
                begin, slashes = start, 0
                for index in range(start, end):
                    char = markdown[index]
                    if char == '|' and slashes % 2 == 0:
                        inline_windows.add((begin, index)); begin = index + 1
                    slashes = slashes + 1 if char == '\\' else 0
                inline_windows.add((begin, end))
    # Use the installed inline rule's successful code tokens, rather than
    # matching raw marks inside HTML attributes or link destinations. Rules
    # belong to this parser instance only; nested image-alt states have their
    # own source coordinates and cannot contribute ranges to this window.
    from markdown_it.rules_inline.backticks import backtick
    current_source = None
    current_start = 0
    deleted_cr = []
    def capture_backticks(state, silent):
        begin, count = state.pos, len(state.tokens)
        matched = backtick(state, silent)
        if not silent and state.src is current_source and any(
                token.type == 'code_inline' for token in state.tokens[count:]):
            raw_begin = begin + bisect_left(deleted_cr, begin)
            raw_end = state.pos + bisect_left(deleted_cr, state.pos)
            protected.append((current_start + raw_begin, current_start + raw_end))
        return matched
    parser.inline.ruler.at('backticks', capture_backticks)
    for start, end in sorted(inline_windows):
        raw = markdown[start:end]
        # CRLF loses one character during normalization. Keep a sparse
        # boundary map so yielded code spans still contain the exact source.
        deleted_cr = [match.start() - index
                      for index, match in enumerate(re.finditer(r'\r\n', raw))]
        current_source = raw.replace('\r\n', '\n').replace('\r', '\n').replace('\x00', '\ufffd')
        current_start = start
        parser.inline.parse(current_source, parser, environment, [])
    cursor = 0
    for start, end in sorted(set(protected)):
        if start < cursor:
            raise ValueError('BUNDLE_CODE_RANGE_OVERLAP')
        if cursor < start:
            yield False, markdown[cursor:start]
        yield True, markdown[start:end]
        cursor = end
    if cursor < len(markdown):
        yield False, markdown[cursor:]


def visible_markup(markdown):
    def mask(value):
        return ''.join(' ' if c == '!' and _escaped(value, index) else c for index, c in enumerate(value))
    return ''.join(''.join('\n' if c == '\n' else ' ' for c in value) if code else mask(value)
                   for code, value in segments(markdown))


def _label(value):
    return re.sub(r'\s+', ' ', re.sub(r'\\([!"#$%&\'()*+,\-./:;<=>?@\[\]\\^_`{|}~])', r'\1', value)).strip().casefold()


def _alt(value):
    return re.sub(r'\\([!"#$%&\'()*+,\-./:;<=>?@\[\]\\^_`{|}~])', r'\1', value)


def _plain_alt(value):
    from markdown_it import MarkdownIt
    tokens = MarkdownIt('commonmark').parseInline('![' + value + '](alt)')[0].children or []
    image = next((token for token in tokens if token.type == 'image'), None)
    def text(items):
        return ''.join(token.content if token.type in {'text', 'text_special', 'code_inline'} else
                       '\n' if token.type in {'softbreak', 'hardbreak'} else
                       text(token.children or []) if token.type == 'image' else '' for token in items)
    return text(image.children or []) if image is not None else _alt(value)


def _image(alt, path):
    # Angle destinations preserve spaces; escaped alt remains literal Markdown.
    alt = re.sub(r'([!"#$%&\'()*+,\-./:;<=>?@\[\]\\^_`{|}~])', r'\\\1', alt)
    from .link_paths import destination
    return '![' + alt + '](<' + destination(path, safe='/.-_%') + '>)'


def reference_images(markdown):
    # Every reference image form begins with this literal marker. With no
    # candidate, returning the same immutable text needs no protection parse.
    if '![' not in markdown:
        return markdown
    visible = visible_markup(markdown)
    definitions = {_label(m[1]): m[2] or m[3] for m in DEFINITION.finditer(visible)}
    def replace(match):
        if _escaped(match.string, match.start()):
            return match[0]
        label = _label(match[2] or match[1]) if match.re is REFERENCE else _label(match[1])
        if label not in definitions:
            if match.re is SHORT_REFERENCE:
                return match[0]  # Undefined shortcut is ordinary Markdown text.
            raise ValueError('BUNDLE_IMAGE_REFERENCE_UNRESOLVED')
        return _image(_plain_alt(match[1]), definitions[label])
    return ''.join(value if code else SHORT_REFERENCE.sub(replace, REFERENCE.sub(replace, value))
                   for code, value in segments(markdown))


def validate_markup(markdown, names):
    """Fail clearly rather than silently rewriting active or unsafe authored content."""
    from markdown_it import MarkdownIt
    class Guard(HTMLParser):
        def handle_starttag(self, tag, attrs):
            if tag.lower() in reading.DROP:
                raise ValueError('BUNDLE_UNSAFE_HTML')
            if tag.lower() == 'col':
                widths = [value for key, value in attrs if key.lower() == 'width']
                if len(widths) > 1:
                    raise ValueError('BUNDLE_UNSAFE_COLUMN_WIDTH')
                for width in widths:
                    # Converter-authored inert layout hints only. No CSS, URLs,
                    # exponent notation or guessed replacement of zero widths.
                    from decimal import Decimal
                    if (not isinstance(width, str) or len(width) > 32 or
                            not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?%?', width) or
                            Decimal(width.rstrip('%')) > (100 if width.endswith('%') else 16384)):
                        raise ValueError('BUNDLE_UNSAFE_COLUMN_WIDTH')
            allowed = {'id', 'class', 'title', 'lang', 'dir'} | {
                'img': {'src', 'alt', 'width', 'height'}, 'a': {'href'},
                'table': {'border', 'cellspacing', 'cellpadding'},
                'td': {'rowspan', 'colspan', 'align', 'valign'},
                'th': {'rowspan', 'colspan', 'align', 'valign'},
                'ol': {'start'}, 'li': {'value'}, 'col': {'width'},
            }.get(tag.lower(), set())
            for key, value in attrs:
                if key.lower() not in allowed and not re.fullmatch(r'data-[a-z0-9_-]+', key.lower()):
                    raise ValueError('BUNDLE_UNSAFE_HTML')
                if key.lower() in {'src', 'href', 'xlink:href', 'action', 'formaction', 'poster', 'srcset'}:
                    if key.lower() == 'src' and tag.lower() == 'img':
                        if reading._local_reference(value) not in names:
                            raise ValueError('BUNDLE_REFERENCED_ASSET_MISSING')
                    elif tag.lower() == 'a' and key.lower() == 'href':
                        check_link(value)
                    else:
                        raise ValueError('BUNDLE_UNSAFE_HTML')
        handle_startendtag = handle_starttag
    def check_link(value):
        if not value or any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError('BUNDLE_UNSAFE_LINK')
        url = urlsplit(value)
        if url.scheme:
            if url.scheme.lower() not in {'http', 'https', 'mailto'}:
                raise ValueError('BUNDLE_UNSAFE_LINK')
            return
        if value.startswith('#'):
            return
        path = reading._local_reference(value.split('#', 1)[0])
        if path not in names:
            raise ValueError('BUNDLE_LINK_ASSET_MISSING')
    visible = visible_markup(markdown)
    parser = MarkdownIt('commonmark', {'html': True}).enable('table')
    # Raw HTML tables do not parse nested Markdown images. Mask those already
    # validated destinations here so <angle-paths> cannot look like HTML attrs.
    from .bundles import INLINE_IMAGE
    inspected = INLINE_IMAGE.sub(' image ', markdown)
    # Only the Markdown parser may consume actual reference definitions. A
    # definition-shaped line can still render active HTML as ordinary text.
    inspected_env = {}
    inspected_tokens = parser.parse(inspected, inspected_env)
    Guard(convert_charrefs=True).feed(parser.renderer.render(inspected_tokens, parser.options, inspected_env))
    # Invalid Markdown destinations can be inactive in one parser and active in
    # another. Fail closed for explicit dangerous destinations too.
    if re.search(r'\]\(\s*<?\s*(?:javascript|vbscript|data|file):', visible, re.I):
        raise ValueError('BUNDLE_UNSAFE_LINK')
    tokens = inspected_tokens if inspected == markdown else parser.parse(markdown)
    for token in tokens:
        for child in token.children or []:
            if child.type == 'link_open':
                check_link(child.attrGet('href'))


class _ImageTag(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.attrs = {}
    def handle_starttag(self, tag, attrs):
        self.attrs = dict(attrs)
    handle_startendtag = handle_starttag


def presentation(markdown, replacements):
    """Use standard images outside raw HTML blocks; keep their rendered structure."""
    from .bundles import INLINE_IMAGE
    from markdown_it import MarkdownIt
    # Without images or destination replacements the presentation transform
    # has nothing to change. Validation remains the caller's separate step.
    if not replacements and '![' not in markdown and not re.search(r'<img\b', markdown, re.I):
        return markdown, 0
    expanded = reference_images(markdown)
    depth = 0
    wrappers = 0
    count = 0
    output = []
    for code, segment in segments(expanded):
        if code:
            output.append(segment)
            continue
        # A sole image wrapped in HTML p must become a Markdown block too;
        # Markdown inside a raw HTML p would otherwise remain literal text.
        segment = re.sub(r'<p\b[^>]*>\s*(' + HTML_IMAGE + r')\s*</p>', r'\n\n\1\n\n', segment, flags=re.I)
        offsets = [0]
        for line in segment.splitlines(keepends=True):
            offsets.append(offsets[-1] + len(line))
        html_blocks = []
        for token in MarkdownIt('commonmark', {'html': True}).parse(segment):
            if token.type == 'html_block' and token.map:
                # Standalone images (including the unwrapped sole p image) can
                # become standard Markdown. Images within any other raw block
                # must remain HTML: Markdown is not parsed inside that block.
                if re.sub(HTML_IMAGE, '', token.content, flags=re.I).strip():
                    html_blocks.append((offsets[token.map[0]], offsets[token.map[1]]))
        def tag(match):
            nonlocal depth, wrappers, count
            value = match[0]
            raw_block = any(start <= match.start() < end for start, end in html_blocks)
            if re.match(r'</?table\b', value, re.I):
                depth = max(0, depth - 1) if value.startswith('</') else depth + 1
                return value
            if re.match(r'</?(?:p|div)\b', value, re.I):
                wrappers = max(0, wrappers - 1) if value.startswith('</') else wrappers + 1
                return value
            if value.startswith('!['):
                if _escaped(match.string, match.start()):
                    return value
                image = INLINE_IMAGE.fullmatch(value)
                alt = _plain_alt(re.match(r'!\[(' + ALT + r')\]', value)[1])
                destination = image[1] or image[2]
                destination = replacements.get(destination, destination)
                if depth or wrappers or raw_block:
                    count += 1
                    return '<img src="' + escape(destination, quote=True) + '" alt="' + escape(alt, quote=True) + '">'
                return _image(alt, destination)
            parser = _ImageTag()
            parser.feed(value)
            if depth or wrappers or raw_block:
                destination = parser.attrs.get('src', '')
                if destination not in replacements:
                    return value
                return re.sub(r'(\bsrc\s*=\s*)(["\']).*?\2', lambda m: m[1] + m[2] +
                              escape(replacements[destination], quote=True) + m[2], value, flags=re.I)
            return _image(parser.attrs.get('alt', '이미지'), replacements.get(parser.attrs.get('src'), parser.attrs.get('src', '')))
        combined = re.compile(r'</?(?:table|p|div)\b[^>]*>|' + HTML_IMAGE + '|' + INLINE_IMAGE.pattern, re.I)
        segment = combined.sub(tag, segment)
        for original, replacement in replacements.items():
            segment = re.sub(r'(^\s*\[[^\]\n]+\]:\s*)<?' + re.escape(original) + r'>?(?=\s|$)',
                             lambda m: m[1] + replacement, segment, flags=re.M)
        output.append(segment)
    return ''.join(output), count


def safe_filename(title, identity):
    """Cross-platform deterministic names; no case-sensitive overwrite assumptions."""
    normalized = unicodedata.normalize('NFC', title)
    normalized = ''.join('_' if unicodedata.category(c) in {'Cc', 'Cf'} else c for c in normalized)
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', '_', normalized).strip(' .')
    stem = re.sub(r'\s+', ' ', stem) or '문서'
    if stem.casefold() in RESERVED or WINDOWS_RESERVED.fullmatch(stem):
        stem = '문서-' + stem
    # Safe under common 255-byte filenames, including Korean UTF-8 and suffix.
    stem = stem.encode('utf-8')[:120].decode('utf-8', errors='ignore').rstrip(' .')
    suffix = hashlib.sha256((unicodedata.normalize('NFC', title) + '\0' + identity).encode()).hexdigest()[:16]
    return stem + '-' + suffix


def build(run, manifest, files, metadata, original, display):
    """Augment verified existing files, with a separate note and private-path boundary."""
    source_map = Path(run) / 'source-map.local.json'
    original_name = ''
    if source_map.is_file() and not source_map.is_symlink():
        mapping = json.loads(source_map.read_text())
        value = mapping.get('original_path', '')
        if isinstance(value, str):
            original_name = value.replace('\\', '/').rsplit('/', 1)[-1]
    # Never use body snippets as a title, and never expose private parent paths.
    original_name = original_name or 'document.' + str(manifest.get('input_format', 'unknown'))
    title = unicodedata.normalize('NFC', Path(original_name).stem) or '문서'
    prefix = safe_filename(title, manifest['source_id'])
    note = prefix + '.md'
    while note.casefold() in {name.casefold() for name in files}:
        note = prefix + '-note.md'
        prefix += '-note'
    engine = manifest.get('engine', {})
    engine_name = engine.get('name', 'unknown') if isinstance(engine, dict) else str(engine)
    detection = manifest.get('format_detection') or {}
    detected = detection.get('detected_format', manifest.get('input_format', 'unknown'))
    generated = manifest.get('started_at', manifest.get('created_at', 'unknown'))
    status = metadata.get('quality', {}).get('status', 'unknown')
    frontmatter = {'title': title, 'original_filename': original_name, 'detected_format': detected,
                   'engine': engine_name, 'generated_at': generated, 'quality_status': status}
    for key in ('engine', 'detected_format', 'generated_at', 'quality_status'):
        value = str(frontmatter[key])
        if '/Users/' in value or '\\Users\\' in value or value.startswith(('~/', '/')):
            raise ValueError('BUNDLE_PRIVATE_METADATA')
    # JSON quoted strings are YAML scalars, including colon, newline, quote and #.
    def scalar(value):
        return (json.dumps(str(value), ensure_ascii=False).replace('\u0085', '\\u0085')
                .replace('\u2028', '\\u2028').replace('\u2029', '\\u2029'))
    header = '---\n' + ''.join(key + ': ' + scalar(value) + '\n' for key, value in frontmatter.items()) + '---\n\n'
    def literal(value):
        return re.sub(r'([\\`*_{}\[\]<>!#])', r'\\\1', re.sub(r'[\r\n\u0085\u2028\u2029]', ' ', str(value)))
    literal_title = literal(title)
    warning = ('> 품질 상태: ' + literal(status) + '. 원문 대조가 필요한 자동 변환 결과입니다.\n\n'
               if status not in {'ok', 'passed'} else '')
    if detection.get('extension_mismatch'):
        warning += '> 원본 확장자와 내부 형식이 다릅니다. 원본 이름을 유지하고 감지 형식으로 변환했습니다.\n\n'
    if metadata['known_undecodable_assets']:
        warning += '> 표시할 수 없는 기존 자산 ' + str(len(metadata['known_undecodable_assets'])) + '개가 있습니다. 자료와 한계를 확인하세요.\n\n'
    text = (header + '# ' + literal_title + '\n\n출처: ' + literal(original_name) +
            ' · 감지 형식: ' + literal(detected) + '\n\n' + warning + display +
            '\n\n---\n\n[자료와 한계](<자료와%20한계.md>) · [보존된 원출력](<source.md>)\n')
    files['source.md'] = original
    files[note] = text.encode()
    guidance = ('# 자료와 한계\n\n'
                '[읽기 노트](<' + quote(note, safe='.-_') + '>) · [보존된 원출력](<source.md>) · [기계 판독 근거](<BUNDLE.json>) · [검토 안내](<검토와%20품질%20안내.md>)\n\n'
                '폴더 전체를 함께 이동하거나 ZIP 전체를 풀어 Obsidian 볼트에 가져가세요. 개인 볼트의 자동 복사·설정 변경은 하지 않습니다.\n\n'
                '본문은 요약·재작성·수식 복원을 하지 않았습니다. 상대 이미지 표시 문법과 필요한 표시용 사본만 보완합니다. '
                'HTML 병합 표는 셀·병합 관계를 유지하며 앱의 Markdown 처리에 따라 표시 차이가 있을 수 있습니다.\n\n'
                '표의 숫자 열 너비는 안전 범위의 원래 HTML 속성으로 보존합니다. 제품 읽기 화면에서는 열 너비를 적용하지 않으며, 앱마다 표 배치가 다를 수 있습니다. 원문·셀·수식은 변경하지 않습니다.\n\n'
                '설명과 이미지가 섞인 HTML 문단·상자는 이미지 연결을 유지하기 위해 안전한 HTML 형태로 보존합니다.\n\n'
                '이미지로 보존된 수식·그림의 내용은 텍스트 검색·편집이 되지 않습니다. '
                '변환·내보내기 성공과 실제 내용 정확성·사용자 승인은 별개이며 needs_review는 그대로 유지됩니다. '
                'Obsidian 실제 읽기보기·라이브 프리뷰 검증은 별도 판정입니다.\n\n'
                '원본 경로와 source.local.json, 실행 로그는 공개 번들에 넣지 않습니다. '
                '공개 근거에 담긴 기존 추출 내용은 원문과 같은 취급으로 관리하세요.\n\n'
                'frontmatter의 generated_at는 원변환 manifest의 started_at 또는 created_at 기록이며 이번 내보내기 실행 시각이 아닙니다. 기록이 없으면 unknown으로 남깁니다.\n\n'
                '품질 상태: ' + literal(status) + '\n\n' +
                ('[기존 품질 안내](<QUALITY.md>)\n\n' if 'QUALITY.md' in files else '') +
                ('표시할 수 없는 기존 자산: ' + ', '.join(metadata['known_undecodable_assets']) + '\n' if metadata['known_undecodable_assets'] else ''))
    files['자료와 한계.md'] = guidance.encode()
    files['README.md'] = ('# Obsidian용 노트 번들\n\n[읽기 노트](<' + quote(note, safe='.-_') +
                          '>)를 여세요. [자료와 한계](<자료와%20한계.md>)와 자산 폴더를 함께 보관하세요.\n').encode()
    metadata.update(schema='omniforge.obsidian-bundle.v1', profile=PROFILE,
                    markdown=note, reading_note=note, source_markdown='source.md',
                    provenance='자료와 한계.md', generated_at=generated,
                    generated_at_basis=('source_manifest.started_at' if 'started_at' in manifest else
                                        'source_manifest.created_at' if 'created_at' in manifest else 'unknown'),
                    names={'original_filename': original_name, 'title': title, 'note_filename': note,
                           'folder': prefix, 'rule': 'NFC-safe-stem-120-UTF8-bytes-and-title-source-sha256-16'},
                    source_markdown_sha256=hashlib.sha256(original).hexdigest())
    return prefix, files, metadata
