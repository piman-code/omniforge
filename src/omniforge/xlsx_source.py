"""Bounded literal XLSX inspection without expanding style-only blank cells.

Original coordinates, values, formula records and merge ranges remain exact.
Blank styles are summarized and bound to the unchanged source part; they are
not claimed as a reconstructed worksheet appearance.
"""
from contextlib import contextmanager
import hashlib
import json
import re
import xml.etree.ElementTree as ET
import zipfile

MAX_CELLS = 100000
MAX_XML_BYTES = 16 * 1024 * 1024

def local(tag):
    return tag.rsplit('}', 1)[-1]

def position(address):
    match = re.fullmatch(r'([A-Z]{1,3})([1-9][0-9]{0,6})', str(address))
    if not match:
        raise ValueError('XLSX_CELL_ADDRESS_INVALID')
    column = 0
    for char in match[1]:
        column = column * 26 + ord(char) - 64
    row = int(match[2])
    if column > 16384 or row > 1048576:
        raise ValueError('XLSX_CELL_ADDRESS_INVALID')
    return row, column

@contextmanager
def package(path):
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > 100000 or sum(e.file_size for e in entries) > 512 * 1024 * 1024:
            raise ValueError('SOURCE_PACKAGE_RESOURCE_LIMIT')
        if len({e.filename for e in entries}) != len(entries):
            raise ValueError('SOURCE_CONTAINER_INVALID')
        yield archive

def xml(archive, name):
    if archive.getinfo(name).file_size > MAX_XML_BYTES:
        raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
    return ET.fromstring(archive.read(name))

def shared_strings(archive):
    if 'xl/sharedStrings.xml' not in archive.namelist():
        return []
    if archive.getinfo('xl/sharedStrings.xml').file_size > MAX_XML_BYTES:
        raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
    strings = []
    with archive.open('xl/sharedStrings.xml') as stream:
        for _, node in ET.iterparse(stream, events=('end',)):
            if local(node.tag) == 'si':
                strings.append(''.join(n.text or '' for n in node.iter() if local(n.tag) == 't'))
                node.clear()
                if len(strings) > MAX_CELLS:
                    raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
    return strings

def sheet(archive, name, strings):
    """Keep significant serialized cells and a source-bound blank-style proof."""
    if archive.getinfo(name).file_size > MAX_XML_BYTES:
        raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
    cells, merges, seen = [], [], set()
    blank_hash = hashlib.sha256()
    serialized = blank_count = 0
    max_blank_row = max_blank_column = 0
    class HashedReader:
        def __init__(self, stream):
            self.stream = stream
            self.hash = hashlib.sha256()
        def read(self, count=-1):
            data = self.stream.read(count)
            self.hash.update(data)
            return data
    with archive.open(name) as stream:
        reader = HashedReader(stream)
        for _, node in ET.iterparse(reader, events=('end',)):
            kind = local(node.tag)
            if kind == 'c':
                serialized += 1
                address = node.get('r')
                row, column = position(address)
                children = {local(n.tag): n for n in node}
                raw = children['v'].text if 'v' in children else None
                cell_type = node.get('t', 'n')
                value = raw
                if cell_type == 'inlineStr':
                    value = ''.join(n.text or '' for n in node.iter() if local(n.tag) == 't')
                elif cell_type == 's':
                    try:
                        index = int(raw)
                        if not 0 <= index < len(strings):
                            raise ValueError()
                        value = strings[index]
                    except (ValueError, TypeError):
                        raise ValueError('INVALID_SHARED_STRING_REFERENCE') from None
                formula = children.get('f')
                significant = value not in (None, '') or formula is not None
                if significant:
                    if address in seen:
                        raise ValueError('XLSX_CELL_ADDRESS_DUPLICATE')
                    seen.add(address)
                    cells.append({'address': address, 'source_type': cell_type,
                        'raw_value': raw, 'literal_value': value, 'style_index': node.get('s', '0'),
                        'formula': formula.text if formula is not None else None,
                        'formula_attributes': dict(formula.attrib) if formula is not None else None,
                        'is_formula': formula is not None, 'cached_value_element_present': 'v' in children,
                        'cached_value_present': raw not in (None, '')})
                    if len(cells) > MAX_CELLS:
                        raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
                else:
                    blank_count += 1
                    max_blank_row = max(max_blank_row, row)
                    max_blank_column = max(max_blank_column, column)
                    # Hash a canonical, length-prefixed source cell record. No
                    # blank style is inferred or applied to the reading table.
                    proof = json.dumps({'attributes': dict(node.attrib),
                        'xml': ET.tostring(node, encoding='unicode')},
                        ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
                    blank_hash.update(len(proof).to_bytes(8, 'big'))
                    blank_hash.update(proof)
                node.clear()
            elif kind == 'mergeCell':
                reference = node.get('ref', '')
                pair = reference.split(':')
                if len(pair) != 2:
                    raise ValueError('INVALID_MERGE_REFERENCE')
                start, end = map(position, pair)
                if start[0] > end[0] or start[1] > end[1]:
                    raise ValueError('INVALID_MERGE_REFERENCE')
                merges.append(reference)
                if len(merges) > MAX_CELLS:
                    raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
                node.clear()
            elif kind in ('row', 'sheetData'):
                node.clear()
        xml_hash = reader.hash.hexdigest()
    return {'cells': cells, 'merged_ranges': merges,
        'blank_style_summary': {'part': name, 'source_xml_sha256': xml_hash,
            'serialized_cells': serialized, 'significant_cells': len(cells),
            'blank_cells_not_expanded': blank_count,
            'blank_cell_records_sha256': blank_hash.hexdigest(),
            'maximum_blank_row': max_blank_row, 'maximum_blank_column': max_blank_column,
            'original_styles_preserved_in_source_copy': True,
            'blank_visual_structure_reconstructed': False}}

def source_tables_reference(path):
    fragments, source_cells, images, tables, summaries = [], [], [], [], []
    with package(path) as archive:
        strings = shared_strings(archive)
        for name in archive.namelist():
            if re.search(r'/media/', name, re.I) and not name.endswith('/'):
                checksum = hashlib.sha256()
                with archive.open(name) as stream:
                    while chunk := stream.read(1024 * 1024):
                        checksum.update(chunk)
                images.append({'part': name, 'bytes': archive.getinfo(name).file_size,
                               'sha256': checksum.hexdigest()})
            if not re.fullmatch(r'xl/worksheets/sheet\d+\.xml', name):
                continue
            data = sheet(archive, name, strings)
            summaries.append(data['blank_style_summary'])
            values, spans, covered = {}, {}, set()
            for cell in data['cells']:
                r, c = position(cell['address'])
                text = cell['literal_value'] or ''
                if text:
                    item = {'part': name, 'locator': cell['address'], 'text': text}
                    fragments.append(item)
                    source_cells.append(dict(item))
                values[(r - 1, c - 1)] = text
            for reference in data['merged_ranges']:
                (r, c), (er, ec) = map(position, reference.split(':'))
                r -= 1; c -= 1; er -= 1; ec -= 1
                if (er - r + 1) * (ec - c + 1) > MAX_CELLS:
                    raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
                spans[(r, c)] = (er - r + 1, ec - c + 1)
                covered.update((rr, cc) for rr in range(r, er + 1) for cc in range(c, ec + 1) if (rr, cc) != (r, c))
                if len(covered) > MAX_CELLS:
                    raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
            if values or spans:
                height = max([r + 1 for r, c in values] + [r + rs for (r, c), (rs, cs) in spans.items()])
                width = max([c + 1 for r, c in values] + [c + cs for (r, c), (rs, cs) in spans.items()])
                if height * width > MAX_CELLS:
                    raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
                origins = [{'row': r, 'col': c, 'rowspan': spans.get((r, c), (1, 1))[0],
                    'colspan': spans.get((r, c), (1, 1))[1], 'text': values.get((r, c), '')}
                    for r in range(height) for c in range(width) if (r, c) not in covered]
                tables.append({'part': name, 'rows': height, 'cols': width, 'cells': origins})
            if len(source_cells) > MAX_CELLS:
                raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
    return {'method': 'independent_source_package_xml_sparse_blank_styles',
        'fragments': fragments, 'cells': source_cells, 'images': images, 'tables': tables,
        'blank_style_summary': summaries,
        'limitations': ['style_only_blank_cells_not_expanded_original_source_preserved',
            'rendered_screen_not_checked', 'equations_charts_drawing_text_and_formatting_may_be_incomplete',
            'cached_spreadsheet_values_not_formula_evaluation']}
