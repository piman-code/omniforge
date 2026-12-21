"""Independent literal source evidence for installed additional formats.

Evidence reads container XML/CSV, never the converter's IR as an oracle.
Referenced pictures can be retained in a labelled appendix; their original
placement and the document's visual equivalence remain unverified.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path
import posixpath
import re
import urllib.parse
import xml.etree.ElementTree as ET

from .engine_extensions import _archive, MAX_OUTPUT_BYTES
from .source_formats import decode_text_source
from .bounded_output import write_json_new

MAX_XML_BYTES = 16 * 1024**2
MAX_CELLS = 100000
MAX_FRAGMENTS = 100000
MAX_XML_NODES = 250000


def _local(node):
    return node.tag.rsplit('}', 1)[-1]


def _attribute(node, name, default=None):
    return next((value for key, value in node.attrib.items() if key.rsplit('}', 1)[-1] == name), default)


def _integer(value, *, maximum=MAX_CELLS):
    if not isinstance(value, str) or not re.fullmatch(r'[1-9][0-9]*', value):
        raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
    number = int(value)
    if number > maximum:
        raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
    return number


def _xml(archive, name):
    if archive.getinfo(name).file_size > MAX_XML_BYTES:
        raise ValueError('SOURCE_PACKAGE_RESOURCE_LIMIT')
    raw = archive.read(name)
    if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
        raise ValueError('SOURCE_XML_ENTITY_NOT_ALLOWED')
    root = ET.fromstring(raw)
    if sum(1 for _ in root.iter()) > MAX_XML_NODES:
        raise ValueError('SOURCE_XML_NODE_LIMIT')
    return root


def _text(node, *, exclude_tables=False):
    pieces = [node.text or '']
    for child in node:
        name = _local(child)
        if name == 's': pieces.append(' ' * _integer(_attribute(child, 'c', '1'), maximum=4096))
        elif name == 'tab': pieces.append('\t')
        elif name in {'line-break', 'br'}: pieces.append('\n')
        elif name not in {'script', 'style'} and not (exclude_tables and name == 'table'):
            pieces.append(_text(child, exclude_tables=exclude_tables))
        pieces.append(child.tail or '')
    return ''.join(pieces)


def _internal_part(base, target, names):
    """Resolve URI references within the package; external refs never fetched."""
    if not isinstance(target, str) or not target or len(target) > 4096 or '\\' in target:
        raise ValueError('SOURCE_MEDIA_REFERENCE_INVALID')
    parsed = urllib.parse.urlsplit(target)
    if parsed.scheme or parsed.netloc:
        return None
    path = urllib.parse.unquote(parsed.path)
    if '\\' in path or '\0' in path or path.startswith('/'):
        raise ValueError('SOURCE_MEDIA_REFERENCE_INVALID')
    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(base), path))
    if resolved == '..' or resolved.startswith('../') or resolved not in names:
        raise ValueError('SOURCE_MEDIA_REFERENCE_INVALID')
    return resolved


def _image(archive, part, locator):
    info = archive.getinfo(part)
    if info.file_size > MAX_OUTPUT_BYTES:
        raise ValueError('SOURCE_MEDIA_RESOURCE_LIMIT')
    raw = archive.read(part)
    return {'part': part, 'locator': locator, 'bytes': len(raw),
            'sha256': hashlib.sha256(raw).hexdigest(), 'reference_verified': True}


def _odf_table(node, part):
    rows = []
    def descend(parent):
        for child in parent:
            name = _local(child)
            if name == 'table-row': rows.append(child)
            elif name in {'table-header-rows', 'table-rows', 'table-row-group'}: descend(child)
    descend(node)
    cells, occupied = [], set()
    row_index, width = 0, 0
    for row in rows:
        row_repeat = _integer(_attribute(row, 'number-rows-repeated', '1'))
        for _ in range(row_repeat):
            column = 0
            for cell in row:
                name = _local(cell)
                if name not in {'table-cell', 'covered-table-cell'}: continue
                repeat = _integer(_attribute(cell, 'number-columns-repeated', '1'))
                rowspan = _integer(_attribute(cell, 'number-rows-spanned', '1'))
                colspan = _integer(_attribute(cell, 'number-columns-spanned', '1'))
                for _ in range(repeat):
                    if name == 'covered-table-cell':
                        column += 1; continue
                    if (row_index, column) in occupied:
                        raise ValueError('SOURCE_TABLE_OVERLAPPING_SPAN')
                    text = _text(cell, exclude_tables=True)
                    cells.append({'row': row_index, 'col': column, 'rowspan': rowspan,
                                  'colspan': colspan, 'text': text})
                    if len(cells) > MAX_CELLS or (row_index + rowspan) * (column + colspan) > MAX_CELLS:
                        raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
                    for rr in range(row_index, row_index + rowspan):
                        for cc in range(column, column + colspan):
                            if (rr, cc) != (row_index, column): occupied.add((rr, cc))
                    column += 1  # covered-table-cell XML consumes remaining merged positions
                    width = max(width, cells[-1]['col'] + colspan)
            row_index += 1
            width = max(width, column)
            if row_index * max(width, 1) > MAX_CELLS:
                raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
    height = max([row_index] + [cell['row'] + cell['rowspan'] for cell in cells])
    return {'part': part, 'rows': height, 'cols': width, 'cells': cells}


def _html_table(node, part):
    rows = []
    def descend(parent):
        for child in parent:
            name = _local(child)
            if name == 'tr': rows.append(child)
            elif name in {'thead', 'tbody', 'tfoot'}: descend(child)
    descend(node)
    cells, occupied, width = [], set(), 0
    for r, row in enumerate(rows):
        col = 0
        for cell in row:
            if _local(cell) not in {'td', 'th'}: continue
            while (r, col) in occupied: col += 1
            rs, cs = _integer(cell.get('rowspan', '1')), _integer(cell.get('colspan', '1'))
            if (r + rs) * (col + cs) > MAX_CELLS:
                raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
            cells.append({'row': r, 'col': col, 'rowspan': rs, 'colspan': cs,
                          'text': _text(cell, exclude_tables=True)})
            for rr in range(r, r + rs):
                for cc in range(col, col + cs):
                    if (rr, cc) in occupied: raise ValueError('SOURCE_TABLE_OVERLAPPING_SPAN')
                    occupied.add((rr, cc))
            col += cs; width = max(width, col)
        if len(cells) > MAX_CELLS: raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
    height = max([len(rows)] + [c['row'] + c['rowspan'] for c in cells])
    return {'part': part, 'rows': height, 'cols': width, 'cells': cells}


def reference(source, kind):
    """Return independent fragments/grids/asset hashes in literal source order."""
    path = Path(source)
    value = {'format': kind, 'fragments': [], 'cells': [], 'images': [], 'tables': [],
             'verification_scope': 'literal_source_content_structure_only_visual_unverified',
             'limitations': ['visual_layout_not_verified', 'source_reference_not_semantic_ground_truth']}
    if kind == 'rtf':
        value.update(method='independent_rtf_reference_unavailable',
                     verification_scope='unavailable',
                     limitations=value['limitations'] + ['independent_rtf_parser_not_available'])
        return value
    if kind == 'csv':
        if path.stat().st_size > 32 * 1024**2: raise ValueError('CSV_RESOURCE_LIMIT')
        text, encoding = decode_text_source(path.read_bytes())
        rows, cell_count = [], 0
        for row in csv.reader(io.StringIO(text)):
            rows.append(row)
            cell_count += len(row)
            if cell_count > MAX_CELLS or len(rows) > MAX_CELLS:
                raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
        width = max((len(row) for row in rows), default=0)
        if width * len(rows) > MAX_CELLS: raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
        cells = [{'row': r, 'col': c, 'rowspan': 1, 'colspan': 1,
                  'text': row[c] if c < len(row) else ''} for r, row in enumerate(rows) for c in range(width)]
        value.update(method='independent_csv_literal_grid', encoding=encoding, formulas_calculated=False,
                     tables=[{'part': 'original.csv', 'rows': len(rows), 'cols': width, 'cells': cells}])
        for index, cell in enumerate(cells):
            value['cells'].append({'part': 'original.csv', 'locator': index, 'text': cell['text']})
            if cell['text']: value['fragments'].append({'part': 'original.csv', 'locator': index, 'text': cell['text']})
        return value
    if kind not in {'odt', 'ods', 'odp', 'epub'}:
        from .documents import source_reference
        return source_reference(path, detected_format=kind)
    archive, names = _archive(path)
    with archive:
        if kind == 'epub':
            container = _xml(archive, 'META-INF/container.xml')
            rootfiles = [n for n in container.iter() if _local(n) == 'rootfile']
            if len(rootfiles) != 1: raise ValueError('EPUB_PACKAGE_REFERENCE_INVALID')
            package_name = _internal_part('', rootfiles[0].get('full-path'), names)
            if package_name is None: raise ValueError('EPUB_PACKAGE_REFERENCE_INVALID')
            package = _xml(archive, package_name)
            manifest = {n.get('id'): n for n in package.iter() if _local(n) == 'item'}
            spine = [n for n in package.iter() if _local(n) == 'itemref']
            if not spine or len(spine) > 10000: raise ValueError('EPUB_SPINE_RESOURCE_LIMIT')
            parts = []
            for item in spine:
                entry = manifest.get(item.get('idref'))
                if entry is None or entry.get('media-type') not in {'application/xhtml+xml', 'text/html'}:
                    raise ValueError('EPUB_SPINE_REFERENCE_INVALID')
                name = _internal_part(package_name, entry.get('href'), names)
                if name is None: raise ValueError('EPUB_EXTERNAL_SPINE_NOT_SUPPORTED')
                parts.append(name)
            value['method'] = 'independent_epub_spine_xhtml_grid'
            value['spine_order'] = parts
        else:
            parts = ['content.xml']; value['method'] = 'independent_odf_xml_grid'
        for part in parts:
            root = _xml(archive, part)
            body = next((n for n in root.iter() if _local(n) in {'body'}), None)
            if body is None: raise ValueError('SOURCE_DOCUMENT_BODY_MISSING')
            for index, node in enumerate(body.iter()):
                name = _local(node)
                if name in ({'p', 'h', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6'} if kind == 'epub' else {'p', 'h'}):
                    text = _text(node)
                    if text: value['fragments'].append({'part': part, 'locator': index, 'text': text})
                if name == 'table':
                    table = _html_table(node, part) if kind == 'epub' else _odf_table(node, part)
                    value['tables'].append(table)
                    for cell_index, cell in enumerate(table['cells']):
                        value['cells'].append({'part': part, 'locator': str(index) + ':' + str(cell_index), 'text': cell['text']})
                if name in {'image', 'img'}:
                    target = _attribute(node, 'href') if name == 'image' else node.get('src')
                    image_part = _internal_part(part, target, names)
                    if image_part is None:
                        value['limitations'].append('external_picture_not_fetched')
                    else: value['images'].append(_image(archive, image_part, str(part) + ':' + str(index)))
                if len(value['fragments']) > MAX_FRAGMENTS or len(value['cells']) > MAX_CELLS or len(value['images']) > 10000:
                    raise ValueError('SOURCE_REFERENCE_RESOURCE_LIMIT')
    return value


def supplemental_assets(source, payload, kind, markdown, *, source_reference=None):
    """Preserve referenced source media missing from the engine's saved assets.

    Returns (new_markdown, supplements). Appendix references state provenance;
    they do not claim reconstruction of the original image's placement.
    """
    value = source_reference if source_reference is not None else reference(source, kind)
    if kind not in {'odt', 'ods', 'odp', 'epub'} or not value.get('images'):
        return markdown, []
    root = Path(payload)
    existing, existing_total = {}, 0
    from .bundles import image_references
    linked_paths = set(image_references(markdown))
    for path in (root / 'source_images').glob('*'):
        if path.is_symlink(): raise ValueError('SOURCE_MEDIA_OUTPUT_SYMLINK')
        if path.is_file():
            if path.stat().st_size > MAX_OUTPUT_BYTES: raise ValueError('SOURCE_MEDIA_RESOURCE_LIMIT')
            existing_total += path.stat().st_size
            if existing_total > MAX_OUTPUT_BYTES: raise ValueError('SOURCE_MEDIA_RESOURCE_LIMIT')
            existing[hashlib.sha256(path.read_bytes()).hexdigest()] = path.relative_to(root).as_posix()
    archive, names = _archive(source)
    supplements, total = [], 0
    with archive:
        for image in value['images']:
            saved_path = existing.get(image['sha256'])
            if saved_path in linked_paths: continue
            part = image['part']
            if part not in names: raise ValueError('SOURCE_MEDIA_REFERENCE_INVALID')
            data = archive.read(part)
            if hashlib.sha256(data).hexdigest() != image['sha256']: raise ValueError('SOURCE_MEDIA_CHANGED')
            total += len(data)
            if existing_total + total > MAX_OUTPUT_BYTES: raise ValueError('SOURCE_MEDIA_RESOURCE_LIMIT')
            suffix = Path(part).suffix.lower()
            if suffix not in {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tif', '.tiff', '.svg', '.wmf', '.emf', '.webp'}:
                suffix = '.bin'
            (root / 'source_images').mkdir(mode=0o700, exist_ok=True)
            relative = saved_path or 'source_images/source-preserved-' + str(len(supplements)).zfill(4) + suffix
            if saved_path is None:
                with (root / relative).open('xb') as stream: stream.write(data)
            item = {'path': relative, 'source_image_part': part, 'source_locator': image['locator'],
                    'sha256': image['sha256'], 'bytes': len(data), 'source_format': kind,
                    'placement': 'labelled_appendix_original_placement_unverified',
                    'copied': saved_path is None}
            supplements.append(item); existing[image['sha256']] = relative; linked_paths.add(relative)
            markdown += '\n\n원본에 연결된 그림 보존 · 원래 배치는 확인이 필요합니다.\n\n![보존한 원본 그림](' + relative + ')\n'
    if supplements: write_json_new(root / 'source-media-supplement.local.json', supplements)
    return markdown, supplements
