"""Portable, document-scoped Markdown exports from verified local results."""
import argparse
import hashlib
from html import escape
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import quote, unquote, urlsplit
import zipfile

from . import convert as core

INLINE_IMAGE = re.compile(r'!\[(?:\\[^\n]|[^\\\]\n])*\]\(\s*(?:<([^>\n]+)>|([^\s)]+))(?:\s+["\'][^\n]*["\'])?\s*\)')
PROFILES = ('default', 'obsidian')
MAX_COMPARISON_FILES = 10000
MAX_COMPARISON_BYTES = 256 * 1024**2


def comparison_assets(files, original, references=None, *, original_path='extracted/source.original.md'):
    """Keep relocated comparison bytes exact; supply bounded ordinary asset copies.

    Never rewrite the preserved Markdown or resolve outside verified file bytes.
    This is relocation compatibility, not validation of arbitrary extracted HTML.
    """
    if original_path not in ('extracted/source.original.md','source.original.md'):
        raise ValueError('BUNDLE_COMPARISON_PATH_INVALID')
    at_root=original_path=='source.original.md'
    pending = {original_path: original}
    aliases = []
    # The caller's already validated canonical names preserve profile-specific
    # shortcut handling and do not mistake literal code for displayed images.
    for reference in sorted(set(image_references(original.decode()) if references is None else references)):
        local_asset_path(reference)
        name = reference if references is not None else local_asset_path(reference)
        if name not in files:
            raise ValueError('BUNDLE_REFERENCED_ASSET_MISSING')
        if at_root:continue
        target = 'extracted/' + name
        pending[target] = files[name]
        aliases.append({'original': name, 'comparison_asset': target,
                        'sha256': hashlib.sha256(files[name]).hexdigest(), 'bytes': len(files[name])})
    # A relocated immutable comparison note also retains local attachment
    # links. Resolve only already verified bundle bytes; never fetch a URL.
    from .markdown_privacy import references as asset_references
    from .obsidian_export import reference_images, visible_markup
    from .reading import _local_reference
    original_text = original.decode()
    for value in asset_references(visible_markup(reference_images(original_text))):
        url = urlsplit(value)
        if url.scheme:
            if url.scheme.lower() not in {'http', 'https', 'mailto'}:
                raise ValueError('BUNDLE_UNSAFE_LINK')
            continue
        if url.netloc:
            raise ValueError('BUNDLE_NONLOCAL_ASSET')
        if value.startswith('#'):
            continue
        name = _local_reference(value.split('#', 1)[0])
        if name not in files:
            raise ValueError('BUNDLE_REFERENCED_ASSET_MISSING')
        if at_root:continue
        target = 'extracted/' + name
        if target in pending:
            continue
        pending[target] = files[name]
        aliases.append({'original': name, 'comparison_asset': target,
                        'sha256': hashlib.sha256(files[name]).hexdigest(), 'bytes': len(files[name])})
    def normalized(name):
        return unicodedata.normalize('NFC', name).casefold()
    existing = {normalized(n): n for n in files}
    for name, data in pending.items():
        local_asset_path(name)
        key = normalized(name)
        other = existing.get(key)
        if other is not None and (other != name or files[other] != data):
            raise ValueError('BUNDLE_COMPARISON_PATH_COLLISION')
        for old in (*files, *pending):
            if old != name and (normalized(old).startswith(key+'/') or key.startswith(normalized(old)+'/')):
                raise ValueError('BUNDLE_COMPARISON_PATH_COLLISION')
        existing[key] = name
    merged = {**files, **pending}
    if len(merged) > MAX_COMPARISON_FILES or sum(map(len, merged.values())) > MAX_COMPARISON_BYTES:
        raise ValueError('BUNDLE_COMPARISON_ASSET_LIMIT')
    files.update(pending)
    return aliases


class _HTMLAssets(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.paths = []

    def handle_starttag(self, tag, attrs):
        if tag == 'img':
            self.paths.extend(value for key, value in attrs if key == 'src' and value)


def image_references(markdown):
    """Read active image destinations, excluding literal code and escaped syntax."""
    from .obsidian_export import visible_markup
    markdown = visible_markup(markdown)
    paths = []
    for match in INLINE_IMAGE.finditer(markdown):
        paths.append(match[1] or match[2])
    # A definition starts on its own line. Letting the prefix consume newlines
    # rescans every following blank line at each line start (quadratic work on
    # large protected-code masks). Each real definition still matches at its
    # own line start, with the same label and destination captures.
    definitions = {m[1].strip().casefold(): m[2] or m[3] for m in re.finditer(
        r'^[^\S\r\n]*\[([^\]\n]+)\]:\s*(?:<([^>\n]+)>|(\S+))', markdown, re.M)}
    for match in re.finditer(r'!\[([^\]\n]*)\]\[([^\]\n]*)\]', markdown):
        label = (match[2] or match[1]).strip().casefold()
        if label not in definitions:
            raise ValueError('BUNDLE_IMAGE_REFERENCE_UNRESOLVED')
        paths.append(definitions[label])
    parser = _HTMLAssets()
    parser.feed(markdown)
    paths.extend(parser.paths)
    return paths


def local_asset_path(value):
    url = urlsplit(value)
    if url.scheme or url.netloc or url.query:
        raise ValueError('BUNDLE_NONLOCAL_ASSET')
    name = unquote(url.path)
    if (not name or '\\' in name or Path(name).is_absolute() or
            any(p in ('', '.', '..') for p in name.split('/'))):
        raise ValueError('BUNDLE_INVALID_ASSET_PATH')
    return name


def portable_markdown(markdown, replacements):
    """Only active image presentation changes; literal code remains byte-exact."""
    from .obsidian_export import segments
    parts, count = [], 0
    for code, part in segments(markdown):
        if code:
            parts.append(part)
        else:
            changed, images = _portable_markup(part, replacements)
            parts.append(changed)
            count += images
    return ''.join(parts), count


def _portable_markup(markdown, replacements):
    """Existing presentation adjustment applied only to active markup segments."""
    html_image_count = 0
    depth = 0
    cursor = 0
    parts = []

    def replace_image(match, inside_table=False):
        nonlocal html_image_count
        from .obsidian_export import _escaped
        if _escaped(match.string, match.start()):
            return match[0]
        destination = match[1] or match[2]
        path = replacements.get(destination, destination)
        if inside_table:
            html_image_count += 1
            alt = match[0].partition('[')[2].partition(']')[0]
            return '<img src="' + escape(path, quote=True) + '" alt="' + escape(alt, quote=True) + '">'
        group = 1 if match[1] else 2
        start, end = match.span(group)
        relative_start, relative_end = start - match.start(), end - match.start()
        return match[0][:relative_start] + path + match[0][relative_end:]

    for tag in re.finditer(r'</?table\b[^>]*>', markdown, re.I):
        parts.append(INLINE_IMAGE.sub(lambda m: replace_image(m, depth > 0), markdown[cursor:tag.start()]))
        parts.append(tag[0])
        depth = max(0, depth - 1) if tag[0].startswith('</') else depth + 1
        cursor = tag.end()
    parts.append(INLINE_IMAGE.sub(lambda m: replace_image(m, depth > 0), markdown[cursor:]))
    output = ''.join(parts)
    for original, replacement in replacements.items():
        # Engine-generated HTML image attributes and reference definitions.
        output = output.replace('src="' + original + '"', 'src="' + replacement + '"')
        output = output.replace("src='" + original + "'", "src='" + replacement + "'")
        output = re.sub(r'(^\s*\[[^\]\n]+\]:\s*)<?' + re.escape(original) + r'>?(?=\s|$)',
                        lambda m: m[1] + replacement, output, flags=re.M)
    return output, html_image_count


def validate_profile(value):
    if not isinstance(value, str) or value not in PROFILES:
        raise ValueError('BUNDLE_INVALID_PROFILE')
    return value


DOCUMENT_FILES = (
    'source.odl.md', 'source.kordoc.md', 'source.anydoc.md', 'QUALITY.md', 'quality.json',
    'selected-pages.pdf', 'page-map.json', 'spreadsheet-evidence.json', 'spreadsheet-source-appendix.md', 'slide-map.json', 'source-anydoc-provenance.json',
    'ocr-text.txt', 'ocr-evidence.json', 'ocr-candidates.json', 'ocr-regions.json', 'ocr-review.md',
    'legacy-evidence.json', 'source-image-evidence.json', 'pdf-embedded-image-evidence.json', 'hwpx-table-repair.json', 'original.xls', 'original.ppt',
    'original.txt', 'text-evidence.json')


def selection(allowed):
    """(document-wide files, asset inventory) a folder export keeps beside source.md."""
    # Public canonical engine structure is retained with the reading note.
    document = {name for name in allowed if name == 'source.json' or name in DOCUMENT_FILES}
    return document, {name for name in allowed if name.startswith(('source_images/', 'extracted/'))}


def collect(run, *, profile='default', byte_budget=None, file_budget=None, metadata_budget=None, comparison_at_root=False,
            part=None):
    """Never repair/modify a committed result or silently export missing assets.

    part (export_parts.plan row plus 'index' and 'count'): only that page range of source.md and the
    assets planned for it; the document-wide files travel with the first part.
    """
    validate_profile(profile)
    if type(comparison_at_root) is not bool:
        raise ValueError('BUNDLE_COMPARISON_OPTION_INVALID')
    if comparison_at_root and profile!='default':
        raise ValueError('BUNDLE_COMPARISON_PROFILE_INVALID')
    run = core.safe_path(Path(run), core.PROJECT)
    complete = core.is_complete(run)
    if not complete:
        from .math_preservation import is_preservation_complete
        complete = is_preservation_complete(run)
    if not complete:
        raise ValueError('BUNDLE_RESULT_NOT_COMMITTED')
    root = run / 'results'
    manifest = json.loads((root / 'manifest.json').read_text())
    from .source_image import verify_evidence
    source=None
    if any((root/n).is_file() for n in ('source-image-evidence.json','pdf-embedded-image-evidence.json')):
        sources=list((Path(run)/'input').glob('source.*'))
        if len(sources)!=1:raise ValueError('SOURCE_IMAGE_SOURCE_MISSING_OR_AMBIGUOUS')
        source=core.safe_path(sources[0],Path(run))
    verify_evidence(root,manifest,source=source)
    allowed = {a['path']: a for a in manifest['artifacts']}
    selected = {'source.md'}
    document_files, inventory = selection(allowed)
    if part is None:
        selected |= document_files | inventory
    else:
        if (comparison_at_root or manifest.get('processing',{}).get('pdf_chunks') or manifest.get('processing',{}).get('pdf_reprocess')
                or manifest.get('processing', {}).get('adapter') == 'markdown-passthrough'
                or not set(part['assets']) <= set(allowed)):
            raise ValueError('LIBRARY_OUTPUT_PART_UNSUPPORTED')
        selected |= set(part['assets']) | (document_files if part['index'] == 1 else set())
    # Library exports set a budget before any selected artifact read_bytes.
    # Preserve the legacy export policy when no new budget is requested.
    def preflight(names):
        if file_budget is not None and len(names)>file_budget:raise ValueError('LIBRARY_OUTPUT_PACKAGE_LIMIT')
        total=0; metadata_bytes=2
        for name in names:
            if name not in allowed:raise ValueError('BUNDLE_REQUIRED_FILE_MISSING')
            size=core.safe_path(root/name,root).stat().st_size
            if part is not None and name=='source.md':
                size=min(size,(part['end']-part['start'])*4)  # only this page range is carried (UTF-8: at most 4 bytes a character)
            total+=size
            if metadata_budget is not None:
                metadata_bytes+=len(json.dumps({'path':name,'bytes':size,'sha256':allowed[name]['sha256']},ensure_ascii=False).encode())+1
                if metadata_bytes>metadata_budget:raise ValueError('LIBRARY_OUTPUT_METADATA_LIMIT')
            if byte_budget is not None and total>byte_budget:raise ValueError('LIBRARY_OUTPUT_PACKAGE_LIMIT')
    passthrough = manifest.get('processing', {}).get('adapter') == 'markdown-passthrough'
    if passthrough:
        if manifest.get('processing', {}).get('actual_engine') != 'local-md':
            raise ValueError('MARKDOWN_PASSTHROUGH_CONTRACT_INVALID')
        selected = {'source.md', 'original.md.txt', 'markdown-evidence.json'}
        selected.update(name for name in allowed if name.startswith('markdown-assets/'))
        preflight(selected)
        files = {}
        for name in sorted(selected):
            local_asset_path(name)
            data = core.safe_path(root / name, root).read_bytes()
            if hashlib.sha256(data).hexdigest() != allowed[name]['sha256']:
                raise ValueError('BUNDLE_RESULT_CHANGED')
            files[name] = data
        evidence = json.loads(files['markdown-evidence.json'])
        if (evidence.get('schema') != 'omniforge.markdown-passthrough.v1'
                or manifest.get('source_id') != 'sha256:' + hashlib.sha256(files['original.md.txt']).hexdigest()):
            raise ValueError('MARKDOWN_PASSTHROUGH_CONTRACT_INVALID')
        metadata = {'schema': 'omniforge.markdown-bundle.v1', 'profile': profile,
                    'markdown_passthrough': True, 'reading_note': 'source.md',
                    'markdown': 'source.md', 'source_markdown': 'original.md.txt',
                    'source_id': manifest['source_id'],
                    'source_manifest_sha256': core.digest(root / 'manifest.json'),
                    'quality': {key: manifest.get('quality', {}).get(key)
                                for key in ('status', 'review_reasons')},
                    'files': [{'path': name, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}
                              for name, data in files.items()]}
        files['BUNDLE.json'] = (json.dumps(metadata, ensure_ascii=False, indent=2) + '\n').encode()
        if byte_budget is not None and sum(map(len, files.values())) > byte_budget:
            raise ValueError('LIBRARY_OUTPUT_PACKAGE_LIMIT')
        if file_budget is not None and len(files) > file_budget:
            raise ValueError('LIBRARY_OUTPUT_PACKAGE_LIMIT')
        if metadata_budget is not None and len(files['BUNDLE.json']) > metadata_budget:
            raise ValueError('LIBRARY_OUTPUT_METADATA_LIMIT')
        return 'document-' + manifest['source_id'].removeprefix('sha256:')[:16], files, metadata
    preflight(selected)
    markdown = (root / 'source.md').read_text()
    original = (root / 'source.md').read_bytes()
    if part is not None:
        # The whole text is checked, then only this page range is used (and kept as this part's original).
        if hashlib.sha256(original).hexdigest() != allowed['source.md']['sha256']:
            raise ValueError('BUNDLE_RESULT_CHANGED')
        markdown = markdown[part['start']:part['end']]
        original = markdown.encode()
    if manifest.get('processing',{}).get('pdf_chunks') or manifest.get('processing',{}).get('pdf_reprocess'):
        from .markdown_privacy import references as local_references
        from .note_package import _target
        pending=['source.md'];visited=set()
        while pending:
            current=pending.pop()
            if current in visited:continue
            visited.add(current)
            if len(visited)>12000:raise ValueError('BUNDLE_REFERENCE_GRAPH_LIMIT')
            preflight(selected)
            file=core.safe_path(root/current,root)
            if core.digest(file)!=allowed[current]['sha256']:raise ValueError('BUNDLE_RESULT_CHANGED')
            body=file.read_text()
            for reference in local_references(body):
                target=_target(current,reference)
                if target is None:continue
                if target not in allowed:raise ValueError('BUNDLE_REFERENCED_ATTACHMENT_MISSING')
                selected.add(target)
                if target.endswith('.md') and target not in visited:pending.append(target)
        preflight(selected)

    if profile == 'obsidian':
        from . import obsidian_export
        expanded = obsidian_export.reference_images(markdown)
        references = image_references(obsidian_export.visible_markup(expanded))
    else:
        references = image_references(markdown)
    verified_names = []
    for value in references:
        if profile == 'obsidian':
            from .reading import _local_reference
            name = _local_reference(value)
        else:
            name = local_asset_path(value)
        if name not in allowed:
            raise ValueError('BUNDLE_REFERENCED_ASSET_MISSING')
        selected.add(name)
        verified_names.append(name)
    preflight(selected)
    files = {}
    for name in sorted(selected):
        if name not in allowed:
            raise ValueError('BUNDLE_REQUIRED_FILE_MISSING')
        local_asset_path(name)
        file = core.safe_path(root / name, root)
        data = file.read_bytes()
        if hashlib.sha256(data).hexdigest() != allowed[name]['sha256']:
            raise ValueError('BUNDLE_RESULT_CHANGED')
        files[name] = data
    if part is not None:
        files['source.md'] = original
    from . import review
    card = review.present(manifest.get('quality'), manifest.get('processing'))
    files['검토와 품질 안내.md'] = review.markdown(card).encode()
    files['REVIEW.json'] = (json.dumps(card, ensure_ascii=False, indent=2) + '\n').encode()
    replacements = {}
    rasterized = []
    for value in sorted(set(references)):
        name = _local_reference(value) if profile == 'obsidian' else local_asset_path(value)
        if Path(name).suffix.lower() in ('.tif', '.tiff'):
            import pymupdf
            image = pymupdf.Pixmap(str(core.safe_path(root / name, root)))
            if image.colorspace is None:
                raise ValueError('BUNDLE_IMAGE_COLORSPACE_UNAVAILABLE')
            if image.colorspace.n > 3:
                image = pymupdf.Pixmap(pymupdf.csRGB, image)
            portable = 'source_images/portable-' + hashlib.sha256(files[name]).hexdigest()[:24] + '.png'
            files[portable] = image.tobytes('png')
            replacements[value] = portable
            rasterized.append({'original': name, 'display_copy': portable, 'method': 'lossless_decoded_pixels_to_png'})
    if profile == 'obsidian':
        from .markdown_links import transform
        projected, _ = transform(markdown, flatten_empty=True)
        obsidian_export.validate_markup(obsidian_export.reference_images(projected), files)
        reading, html_count = obsidian_export.presentation(projected, replacements)
        obsidian_export.validate_markup(reading, files)
    else:
        reading, html_count = portable_markdown(markdown, replacements)
    comparison_aliases = []
    original_path='source.original.md' if comparison_at_root else 'extracted/source.original.md'
    if comparison_at_root and reading!=markdown:
        # A self link must not silently start resolving to a changed display
        # note. Preserve the original bytes and hold this ambiguous layout.
        from .markdown_privacy import references as asset_references
        from .obsidian_export import reference_images,visible_markup
        from .reading import _local_reference
        for value in asset_references(visible_markup(reference_images(original.decode()))):
            url=urlsplit(value)
            if not url.scheme and not url.netloc and not value.startswith('#'):
                if _local_reference(value.split('#',1)[0])=='source.md':
                    raise ValueError('BUNDLE_COMPARISON_PATH_COLLISION')
    if reading != markdown or comparison_at_root:
        comparison_aliases = comparison_assets(files, original, verified_names,original_path=original_path)
    if reading != markdown:
        files['source.md'] = reading.encode()
    metadata = {key: manifest[key] for key in ('source_id', 'engine', 'input_format',
                'format_detection', 'preservation', 'processing', 'validation_context') if key in manifest}
    quality = manifest.get('quality', {})
    metadata['quality'] = {key: quality[key] for key in ('status', 'review_reasons') if key in quality}
    if part is not None:
        metadata['part'] = {'index': part['index'], 'count': part['count'],
                            'first_page': part['first'], 'last_page': part['last']}
    unrenderable = [a['path'] for a in quality.get('assets', [])
                    if a.get('decoded') is False and a.get('decode_status') == 'unsupported_or_invalid_image']
    metadata['known_undecodable_assets'] = unrenderable
    metadata['export_adjustments'] = {'html_table_image_tags': html_count, 'png_display_copies': rasterized,
        'comparison_asset_copies': comparison_aliases,
        'original_markdown': original_path if reading != markdown or comparison_at_root else 'source.md',
        'text_or_formula_reconstruction': False}
    # Metadata contains metrics/quality flags, never source-map paths or logs.
    metadata.update(schema='omniforge.markdown-bundle.v1',
        markdown='source.md', image_reference_count=len(references),
        source_manifest_sha256=core.digest(root / 'manifest.json'),
        limitations=['자동 변환 결과이며 내용 정확성 승인은 별도입니다.',
                     '원문 보존 이미지는 검색 가능한 수식 복원이 아닙니다.'],
        files=[{'path': n, 'sha256': hashlib.sha256(b).hexdigest(), 'bytes': len(b)} for n, b in files.items()])
    files['BUNDLE.json'] = (json.dumps(metadata, ensure_ascii=False, indent=2) + '\n').encode()
    files['README.md'] = (
        '# Markdown과 자산 묶음\n\n[검토와 품질 안내](<검토와%20품질%20안내.md>)\n\n'
        'source.md를 여세요. 이 폴더 전체를 함께 이동하면 상대 이미지 경로가 유지됩니다.\n'
        'ZIP은 먼저 폴더 전체를 풀어 사용하세요. 문서마다 독립 폴더여서 같은 asset 이름이 충돌하지 않습니다.\n\n'
        '출처 지문·사용 엔진·품질 상태는 BUNDLE.json에 있습니다. 원본 경로와 실행 로그는 포함하지 않습니다.\n'
        '추출 원문(source.odl.md 등 또는 extracted/)은 읽기본과 별도 비교 자료입니다.\n'
        '표 내부 이미지 태그와 TIFF의 PNG 표시용 사본만 내보내기에서 보완합니다. '
        + ('원출력은 source.original.md에 bytes 그대로 보존합니다. 읽기본과 같은 폴더에 있으므로 기존 상대 자산 경로를 공유하며 이미지·첨부를 중복 복사하지 않습니다.\n'
           '비교 원문의 상대 참조는 SHA를 확인한 기존 자산으로 연결됩니다. 원문 내용·표·이미지 bytes는 수정하지 않습니다.\n' if comparison_at_root else
           '변경이 있으면 원출력은 extracted/source.original.md와 기존 자산에 보존하고 BUNDLE.json에 기록합니다.\n'
           '비교사본의 상대 이미지에는 동일 bytes의 호환 자산 사본을 제공하며 원문은 수정하지 않습니다.\n')
        +
        '자동 검사와 변환·저장 성공은 내용 정확성 승인이 아닙니다. '
        '페이지 이미지로 보존한 수식·그래프는 검색 가능한 수식 복원으로 집계하지 않습니다.\n'
        + ('\n## 표시할 수 없는 자산\n\n' + '\n'.join('- ' + name + ': 현재 로컬 디코더에서 열리지 않습니다. 원본 문서를 확인하세요.'
             for name in unrenderable) + '\n' if unrenderable else '')
    ).encode()
    prefix = 'document-' + manifest['source_id'].removeprefix('sha256:')[:16]
    if profile == 'obsidian':
        prefix, files, metadata = obsidian_export.build(run, manifest, files, metadata, original, reading)
        metadata['export_adjustments']['original_markdown'] = 'source.md'
        metadata['files'] = [{'path': n, 'sha256': hashlib.sha256(b).hexdigest(), 'bytes': len(b)}
                             for n, b in files.items() if n != 'BUNDLE.json']
        files['BUNDLE.json'] = (json.dumps(metadata, ensure_ascii=False, indent=2) + '\n').encode()
    if profile == 'obsidian':
        from .markdown_links import flatten_empty_files
        empty_link_adjustments = flatten_empty_files(files)
        if empty_link_adjustments:
            metadata['export_adjustments']['empty_link_label_projection'] = empty_link_adjustments
            metadata['export_adjustments']['raw_markdown_policy'] = 'exact_bytes_in_inert_md_txt_v1'
            if any(record['markdown'] == 'source.md' for record in empty_link_adjustments):
                metadata['source_markdown'] = 'source.md.txt'
                metadata['export_adjustments']['original_markdown'] = 'source.md.txt'
                note = metadata['reading_note']
                footer = '\n\n---\n\n[자료와 한계](<자료와%20한계.md>) · [보존된 원출력](<source.md>)\n'
                if not files[note].endswith(footer.encode()):
                    raise ValueError('COLLECTION_READING_NOTE_CONTRACT')
                files[note] = files[note][:-len(footer.encode())] + footer.replace('<source.md>', '<source.md.txt>').encode()
                files['자료와 한계.md'] = files['자료와 한계.md'].replace(b'(<source.md>)', b'(<source.md.txt>)')
            explanation = ('\n\n## 빈 링크 표시 교정\n\n목적지가 비어 있는 링크는 라벨 문자와 서식만 표시합니다. URL은 추정하지 않았습니다. '
                           '교정 전 Markdown bytes는 실행하지 않는 텍스트 첨부로 보존합니다. 정확한 위치와 해시는 BUNDLE.json을 확인하세요.\n\n')
            explanation += ''.join('- [교정 전 Markdown ' + str(index + 1) + '](<' + quote(record['raw_markdown'], safe='/.-_') + '>)\n'
                                   for index, record in enumerate(empty_link_adjustments))
            files['검토와 품질 안내.md'] += explanation.encode()
            metadata['files'] = [{'path': n, 'sha256': hashlib.sha256(b).hexdigest(), 'bytes': len(b)}
                                 for n, b in files.items() if n != 'BUNDLE.json']
            files['BUNDLE.json'] = (json.dumps(metadata, ensure_ascii=False, indent=2) + '\n').encode()
    if (comparison_aliases or comparison_at_root) and (len(files) > MAX_COMPARISON_FILES or sum(map(len, files.values())) > MAX_COMPARISON_BYTES):
        raise ValueError('BUNDLE_COMPARISON_ASSET_LIMIT')
    if comparison_at_root:
        if byte_budget is not None and sum(map(len,files.values()))>byte_budget:
            raise ValueError('LIBRARY_OUTPUT_PACKAGE_LIMIT')
        if file_budget is not None and len(files)>file_budget:
            raise ValueError('LIBRARY_OUTPUT_PACKAGE_LIMIT')
        if metadata_budget is not None and len(files['BUNDLE.json'])>metadata_budget:
            raise ValueError('LIBRARY_OUTPUT_METADATA_LIMIT')
    return prefix, files, metadata


def archive(run, *, profile='default'):
    prefix, files, _ = collect(run, profile=profile)
    return _archive_files(prefix, files)


def _archive_files(prefix, files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as zipped:
        for name, data in files.items():
            zipped.writestr(prefix + '/' + name, data)
    return prefix + '.zip', buffer.getvalue()


def export(run, destination, *, scope=None, profile='default'):
    """Allocate a fresh export; keep originals and every earlier bundle."""
    prefix, files, metadata = collect(run, profile=profile)
    if scope is None:
        new = core.allocate_run(Path(destination))
    else:
        from .paths import allocate_export, validate_scope
        validate_scope(scope)
        if Path(destination).absolute() != Path(scope['output_root']):
            raise ValueError('OUTPUT_SCOPE_MISMATCH')
        new = allocate_export(scope)
    folder = new / prefix
    folder.mkdir(mode=0o700)
    for name, data in files.items():
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        core.write_new(target, data)
    zip_name, zip_bytes = _archive_files(prefix, files)
    core.write_new(new / zip_name, zip_bytes)
    core.write_new(new / 'export.json', {'status': 'exported', 'folder': prefix,
        'zip': zip_name, 'source_manifest_sha256': metadata['source_manifest_sha256'],
        'image_reference_count': metadata['image_reference_count'],
        'profile': profile, 'markdown': metadata['markdown'],
        'reading_note': metadata.get('reading_note'),
        'rendering_verified': False, 'quality_approved': False})
    return new


def main():
    parser = argparse.ArgumentParser(description='Verified local result → portable Markdown/assets folder and ZIP')
    parser.add_argument('run', type=Path)
    parser.add_argument('--exports', type=Path, default=core.PROJECT / '.local-runs/markdown-bundles')
    parser.add_argument('--profile', choices=('default', 'obsidian'), default='default')
    parser.add_argument('--contents', choices=('compact', 'full'), default='compact')
    args = parser.parse_args()
    if args.contents == 'compact':
        from .note_package import export as export_note
        print(export_note(args.run, args.exports, profile=args.profile))
    else:
        print(export(args.run, args.exports, profile=args.profile))


if __name__ == '__main__':
    main()
