"""Bounded HWP5 control/cell coordinates, independent of the Kordoc renderer.

Identities follow explicit table control record order. These records do not
establish original page layout or approve cell text/meaning.
"""
from pathlib import Path
import hashlib
import re
import struct
import zlib

from .hancom_inventory import MAX_SOURCE, MAX_PART, MAX_PACKAGE, MAX_RECORDS, MAX_OBJECTS, _table_shape


def records(data):
    offset = 0
    out = []
    while offset < len(data):
        if offset + 4 > len(data) or len(out) >= MAX_RECORDS:
            raise ValueError('HWP_REFERENCE_RECORD_LIMIT_OR_TRUNCATED')
        head = struct.unpack_from('<I', data, offset)[0]
        offset += 4
        size = head >> 20
        if size == 4095:
            if offset + 4 > len(data):
                raise ValueError('HWP_REFERENCE_RECORD_TRUNCATED')
            size = struct.unpack_from('<I', data, offset)[0]
            offset += 4
        if offset + size > len(data):
            raise ValueError('HWP_REFERENCE_RECORD_TRUNCATED')
        out.append((head & 1023, (head >> 10) & 1023, data[offset:offset + size]))
        offset += size
    return out


def decompress_section(raw):
    inflater = zlib.decompressobj(-15)
    data = inflater.decompress(raw, MAX_PART + 1)
    if len(data) > MAX_PART or inflater.unconsumed_tail or not inflater.eof:
        raise ValueError('HWP_REFERENCE_DECOMPRESSION_LIMIT')
    # HWP5 streams can retain the gzip CRC32/ISIZE trailer after raw DEFLATE.
    # Accept it only when both checks match; never silently discard extra data.
    trailer = inflater.unused_data
    if trailer and (len(trailer) != 8 or struct.unpack('<II', trailer) !=
                    (zlib.crc32(data), len(data) & 0xffffffff)):
        raise ValueError('HWP_REFERENCE_INVALID_COMPRESSION_TRAILER')
    return data


def owned_cell_paragraphs(entries, start, end, level):
    """Read only a cell's direct paragraph records, never nested controls.

    HWP5's cell LIST_HEADER and its paragraph headers share a record level;
    PARA_TEXT is one level deeper. A nested table/shape/note is a separate
    story and cannot be silently concatenated to the enclosing cell.
    """
    paragraphs = []
    supported = True
    current = None
    for index in range(start, end):
        tag, child_level, payload = entries[index]
        if tag == 66 and child_level == level:
            current = {'paragraph_record': index, 'parts': []}
            paragraphs.append(current)
        elif tag == 67 and child_level == level + 1:
            if current is None:
                supported = False
            else:
                current['parts'].append(paragraph_text(payload))
                offset = 0
                while offset + 2 <= len(payload):
                    code = struct.unpack_from('<H', payload, offset)[0]
                    offset += 2
                    if code in {1,2,3,4,5,6,7,8,9,11,12,14,15,16,17,18,19,20,21,22,23}:
                        if code != 9:
                            supported = False
                        offset += 14
        elif tag == 71 and child_level == level + 1:
            # Pictures, equations, notes and nested cells need a separate
            # ownership-aware representation; retain original native output.
            supported = False
    return {'paragraphs': [{'paragraph_record': p['paragraph_record'],
                            'text': ''.join(p['parts']).rstrip('\r\n')}
                           for p in paragraphs],
            'text_verified': supported and bool(paragraphs),
            'text_scope': 'direct_cell_paragraphs',
            'unsupported_nested_control': not supported}


def table_sources(path):
    import olefile
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_SOURCE:
        raise ValueError('HWP_REFERENCE_SOURCE_INVALID')
    source_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    tables = []
    running = []
    body_paragraphs = []
    total = 0
    with olefile.OleFileIO(path, raise_defects=olefile.DEFECT_INCORRECT) as file:
        header = file.openstream('FileHeader').read(257)
        if len(header) > 256 or len(header) < 40 or not header.startswith(b'HWP Document File') or header[35] != 5:
            raise ValueError('HWP_REFERENCE_HEADER_INVALID')
        flags = struct.unpack_from('<I', header, 36)[0]
        if flags & 6:
            raise ValueError('HWP_REFERENCE_ENCRYPTED_OR_DISTRIBUTED')
        version = tuple(reversed(header[32:36]))
        parts = [p for p in file.listdir() if len(p) == 2 and p[0] == 'BodyText' and re.fullmatch(r'Section\d+', p[1])]
        if not parts or len(parts) > 128:
            raise ValueError('HWP_REFERENCE_SECTION_LIMIT')
        for part in sorted(parts, key=lambda p: int(p[1][7:])):
            if file.get_size(part) > MAX_PART:
                raise ValueError('HWP_REFERENCE_PART_LIMIT')
            raw = file.openstream(part).read()
            if flags & 1:
                data = decompress_section(raw)
            else:
                data = raw
            total += len(data)
            if total > MAX_PACKAGE:
                raise ValueError('HWP_REFERENCE_PACKAGE_LIMIT')
            entries = records(data)
            for index, (tag, level, value) in enumerate(entries):
                if tag != 66 or level != 0:
                    continue
                chunks, controls = [], []
                for child_index in range(index + 1, len(entries)):
                    child_tag, child_level, child = entries[child_index]
                    if child_level <= level:
                        break
                    if child_tag == 67 and child_level == level + 1:
                        chunks.append(paragraph_text(child).rstrip('\r\n'))
                    elif child_tag == 71 and child_level == level + 1:
                        controls.append({'control_record': child_index,
                                         'control_code_hex': child[:4].hex()})
                if len(body_paragraphs) >= MAX_OBJECTS:
                    raise ValueError('HWP_BODY_PARAGRAPH_LIMIT')
                body_paragraphs.append({'part': '/'.join(part),
                    'paragraph_record': index, 'text': ''.join(chunks),
                    'controls': controls, 'text_scope': 'direct_body_paragraph',
                    'inline_control_order_verified': not controls})
            for index, (tag, level, value) in enumerate(entries):
                if tag == 71 and value[:4] in {b'head', b'daeh', b'foot', b'toof'}:
                    role = 'header' if value[:4] in {b'head', b'daeh'} else 'footer'
                    paragraphs = []
                    supported = True
                    for child_tag, child_level, child in entries[index + 1:]:
                        if child_level <= level:
                            break
                        # A text box may wrap the running paragraph. Pictures,
                        # tables, formulas and other nested controls are held.
                        if child_tag == 71 and child[:4] not in {b'gso ', b' osg'}:
                            supported = False
                        if child_tag in {77, 84, 85, 88}:
                            supported = False
                        if child_tag == 67:
                            decoded = paragraph_text(child)
                            if decoded.strip():
                                paragraphs.append(decoded.strip())
                    if len(running) >= MAX_OBJECTS:
                        raise ValueError('HWP_RUNNING_CONTROL_LIMIT')
                    running.append({'role': role, 'part': '/'.join(part),
                                    'control_record': index,
                                    'control_sha256': hashlib.sha256(value).hexdigest(),
                                    'text': '\n'.join(paragraphs), 'supported': supported})
                if tag != 71 or value[:4] not in {b'tbl ', b' lbt'}:
                    continue
                if len(tables) >= MAX_OBJECTS:
                    raise ValueError('HWP_REFERENCE_TABLE_LIMIT')
                table = {'source_id': 't' + str(len(tables) + 1), 'part': '/'.join(part),
                         'control_record': index, 'control_sha256': hashlib.sha256(value).hexdigest(),
                         'source_sha256': source_hash, 'cells': [], 'verified': False,
                         'text_verified': False, 'page_mapping_verified': False}
                for child_index in range(index + 1, len(entries)):
                    child_tag, child_level, child = entries[child_index]
                    if child_level <= level:
                        break
                    if child_level != level + 1:
                        continue
                    if child_tag == 77:
                        if 'rows' in table:
                            raise ValueError('HWP_REFERENCE_TABLE_AMBIGUOUS')
                        shape = _table_shape(child, version)
                        table.update(rows=shape['source_rows'], cols=shape['source_columns'])
                    elif child_tag == 72 and 'rows' in table:
                        if len(child) < 42:
                            raise ValueError('HWP_REFERENCE_CELL_TRUNCATED')
                        col, row, cs, rs = struct.unpack_from('<4H', child, 8)
                        cell_end = child_index + 1
                        while cell_end < len(entries):
                            next_tag, next_level, _ = entries[cell_end]
                            if next_level < child_level or (next_tag == 72 and next_level == child_level):
                                break
                            cell_end += 1
                        cell = {'row': row, 'col': col, 'rowspan': rs, 'colspan': cs,
                                'list_record': child_index}
                        cell.update(owned_cell_paragraphs(entries, child_index + 1,
                                                         cell_end, child_level))
                        table['cells'].append(cell)
                table['verified'] = 'rows' in table and bool(table['cells'])
                table['text_verified'] = bool(table['cells']) and all(c['text_verified'] for c in table['cells'])
                tables.append(table)
    if hashlib.sha256(path.read_bytes()).hexdigest() != source_hash:
        raise ValueError('HWP_REFERENCE_SOURCE_CHANGED')
    return {'method': 'independent_hwp5_table_control_cell_records', 'verified': True,
            'source_sha256': source_hash, 'tables': tables, 'running_controls': running,
            'body_paragraphs': body_paragraphs,
            'text_evidence_version': 'hwp5-owned-paragraphs.v1',
            'text_verified': False, 'page_mapping_verified': False}


def paragraph_text(payload):
    """Decode paragraph characters; reject truncated extended controls."""
    if len(payload) % 2:
        raise ValueError('HWP_PARAGRAPH_TRUNCATED')
    chars = []
    offset = 0
    extended = {1,2,3,4,5,6,7,8,9,11,12,14,15,16,17,18,19,20,21,22,23}
    while offset < len(payload):
        value = struct.unpack_from('<H', payload, offset)[0]
        offset += 2
        if value in extended:
            if offset + 14 > len(payload):
                raise ValueError('HWP_PARAGRAPH_CONTROL_TRUNCATED')
            offset += 14
            if value == 9:
                chars.append('\t')
        elif value in (10, 13):
            chars.append(chr(value))
        elif value in (30, 31):
            chars.append(' ')
        elif value >= 32:
            chars.append(chr(value))
    # UTF-16 surrogate pairs must remain paired and decode to scalar Unicode.
    return ''.join(chars).encode('utf-16le', 'surrogatepass').decode('utf-16le')
