"""Bounded source control inventory; never infer a page or approve a render."""
from pathlib import Path
from collections import Counter
import hashlib
import re
import struct
import xml.etree.ElementTree as ET
import zipfile
import zlib

SCHEMA = 'omniforge.hancom-source-controls.v1'
MAX_SOURCE = 64 * 1024**2
MAX_PACKAGE = 128 * 1024**2
MAX_PART = 16 * 1024**2
MAX_RECORDS = 100000
MAX_OBJECTS = 4096
MAX_TABLE_AXIS = 4096
MAX_TABLE_CELLS = 1000000
SECTION_NS = 'http://www.hancom.co.kr/hwpml/2011/section'
PARAGRAPH_NS = 'http://www.hancom.co.kr/hwpml/2011/paragraph'
PACKAGE_NS = 'http://www.idpf.org/2007/opf/'


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _xml(raw):
    if len(raw) > MAX_PART:
        raise ValueError('HANCOM_XML_RESOURCE_LIMIT')
    # Decode first so UTF-16/32 declarations cannot bypass the DTD check.
    if raw.startswith((b'\xff\xfe\0\0', b'\0\0\xfe\xff')):
        text = raw.decode('utf-32')
    elif raw.startswith((b'\xff\xfe', b'\xfe\xff')):
        text = raw.decode('utf-16')
    elif b'\0' in raw:
        raise ValueError('HANCOM_XML_ENCODING_UNVERIFIED')
    else:
        text = raw.decode('utf-8-sig')
    if re.search(r'<!\s*(?:DOCTYPE|ENTITY)\b', text, re.I):
        raise ValueError('HANCOM_XML_EXTERNAL_DECLARATION_BLOCKED')
    return ET.fromstring(text)


def _hwpx(path):
    objects, sections = [], []
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        names = [i.filename for i in infos]
        if len(infos) > 4096 or len(set(names)) != len(names):
            raise ValueError('HANCOM_PACKAGE_AMBIGUOUS_OR_RESOURCE_LIMIT')
        if sum(i.file_size for i in infos) > MAX_PACKAGE or any(i.file_size > MAX_PART or i.flag_bits & 1 for i in infos):
            raise ValueError('HANCOM_PACKAGE_RESOURCE_LIMIT_OR_ENCRYPTED')
        parts = sorted(n for n in names if re.fullmatch(r'Contents/section\d+\.xml', n))
        if not parts:
            raise ValueError('HANCOM_SECTION_MISSING')
        if not {'mimetype', 'Contents/content.hpf', 'Contents/section0.xml'} <= set(names) or archive.read('mimetype').strip() != b'application/hwp+zip':
            raise ValueError('HANCOM_SOURCE_FORMAT_UNVERIFIED')
        package = _xml(archive.read('Contents/content.hpf'))
        if package.tag != '{' + PACKAGE_NS + '}package':
            raise ValueError('HANCOM_PACKAGE_NAMESPACE_UNVERIFIED')
        identities = Counter()
        for part in parts:
            raw = archive.read(part)
            root = _xml(raw)
            if root.tag != '{' + SECTION_NS + '}sec':
                raise ValueError('HANCOM_SECTION_ROOT_UNVERIFIED')
            section_sha = _sha(raw)
            sections.append({'part': part, 'sha256': section_sha})
            def walk(node, locator):
                tag = node.tag.rsplit('}', 1)[-1]
                if tag in {'p','run','t','tbl','tc','pic','container','equation','ole','ctrl'} and node.tag != '{' + PARAGRAPH_NS + '}' + tag:
                    raise ValueError('HANCOM_CONTROL_NAMESPACE_UNVERIFIED')
                if tag in {'equation', 'ole', 'tbl'}:
                    kind = 'table' if tag == 'tbl' else tag
                    shape = {}
                    if kind == 'table':
                        # Kordoc's HWPX parser reads these source attributes.
                        # They do not establish cell relationships or page bounds.
                        dimensions = [node.get(name) for name in ('rowCnt', 'colCnt')]
                        if any(value is None or not re.fullmatch(r'[0-9]+', value)
                               for value in dimensions):
                            raise ValueError('HANCOM_TABLE_DIMENSIONS_INVALID')
                        if any(len(value) > 10 for value in dimensions):
                            raise ValueError('HANCOM_TABLE_RESOURCE_LIMIT')
                        rows, cols = map(int, dimensions)
                        if not rows or not cols:
                            raise ValueError('HANCOM_TABLE_DIMENSIONS_INVALID')
                        if rows > MAX_TABLE_AXIS or cols > MAX_TABLE_AXIS or rows * cols > MAX_TABLE_CELLS:
                            raise ValueError('HANCOM_TABLE_RESOURCE_LIMIT')
                        shape = {'source_rows': rows, 'source_columns': cols}
                    identity = node.get('id')
                    if identity:
                        identities[(kind, identity)] += 1
                    objects.append({'kind': kind, 'part': part, 'locator': locator,
                                    'source_element_id': identity, 'section_sha256': section_sha,
                                    'element_sha256': _sha(ET.tostring(node, encoding='utf-8')),
                                    'page': None, 'page_mapping_verified': False, **shape})
                    if len(objects) > MAX_OBJECTS:
                        raise ValueError('HANCOM_OBJECT_RESOURCE_LIMIT')
                sibling_counts = Counter()
                for child in node:
                    name = child.tag.rsplit('}', 1)[-1]
                    sibling_counts[name] += 1
                    walk(child, locator + '/' + name + '[' + str(sibling_counts[name]) + ']')
            walk(root, '/sec[1]')
        for obj in objects:
            identity = obj['source_element_id']
            obj['source_identity_ambiguous'] = bool(identity and identities[(obj['kind'], identity)] != 1)
    return objects, sections


def _table_shape(raw, version):
    """HWP5 TABLE(77) fixed fields, rowcols, borderfill and optional zones.

    Layout follows the installed pyhwp TableBody model (tagid61_table.py).
    These are source dimensions, never a rendered grid or page count.
    """
    if len(raw) < 20:
        raise ValueError('HANCOM_TABLE_RECORD_TRUNCATED')
    rows, cols = struct.unpack_from('<HH', raw, 4)
    if not rows or not cols:
        raise ValueError('HANCOM_TABLE_DIMENSIONS_INVALID')
    if rows > MAX_TABLE_AXIS or cols > MAX_TABLE_AXIS or rows * cols > MAX_TABLE_CELLS:
        raise ValueError('HANCOM_TABLE_RESOURCE_LIMIT')
    end = 20 + 2 * rows
    if len(raw) < end:
        raise ValueError('HANCOM_TABLE_RECORD_TRUNCATED')
    # 5.0.0.7 added a UINT16 zone count followed by 10-byte ZoneInfo entries.
    if version is not None and version < (5, 0, 0, 7):
        if len(raw) != end:
            raise ValueError('HANCOM_TABLE_LAYOUT_UNVERIFIED')
    elif version is not None or len(raw) != end:
        if len(raw) < end + 2:
            raise ValueError('HANCOM_TABLE_RECORD_TRUNCATED')
        zones = struct.unpack_from('<H', raw, end)[0]
        if zones > MAX_OBJECTS:
            raise ValueError('HANCOM_TABLE_RESOURCE_LIMIT')
        if len(raw) != end + 2 + 10 * zones:
            raise ValueError('HANCOM_TABLE_LAYOUT_UNVERIFIED')
    return {'source_rows': rows, 'source_columns': cols}


def record_objects(data, part, version=None):
    """HWP5 EQEDIT(88), TABLE(77), CTRL_HEADER(71), and native OLE(84)."""
    objects, offset, record = [], 0, 0
    section_sha = _sha(data)
    while offset < len(data):
        if offset + 4 > len(data):
            raise ValueError('HANCOM_RECORD_TRUNCATED')
        header = struct.unpack_from('<I', data, offset)[0]
        offset += 4
        tag, level, size = header & 1023, (header >> 10) & 1023, header >> 20
        if size == 4095:
            if offset + 4 > len(data):
                raise ValueError('HANCOM_RECORD_TRUNCATED')
            size = struct.unpack_from('<I', data, offset)[0]
            offset += 4
        if offset + size > len(data) or record >= MAX_RECORDS:
            raise ValueError('HANCOM_RECORD_RESOURCE_LIMIT_OR_TRUNCATED')
        raw = data[offset:offset + size]
        kind = 'equation' if tag == 88 else 'ole' if tag == 84 else 'table' if tag == 77 else None
        shape = _table_shape(raw, version) if tag == 77 else {}
        if tag == 84 and len(raw) < 26:
            raise ValueError('HANCOM_OLE_RECORD_TRUNCATED')
        control = None
        if tag == 71:
            if len(raw) < 4:
                raise ValueError('HANCOM_CONTROL_TRUNCATED')
            control = raw[:4]
            # HWP control FOURCC occurs in both byte orders in existing readers.
            if control in {b'eqed', b'deqe'}:
                kind = 'equation'
            elif control in {b'ole ', b' elo'}:
                kind = 'ole'
        if tag == 76 and (raw[:4] in {b'$ole', b'elo$'} or raw[4:8] in {b'$ole', b'elo$'}):
            kind = 'ole'
        if kind:
            objects.append({'kind': kind, 'part': part, 'locator': 'record[' + str(record) + ']',
                            'record_index': record, 'record_tag': tag, 'record_level': level,
                            'record_sha256': _sha(raw), 'section_sha256': section_sha,
                            'source_element_id': None, 'source_identity_ambiguous': False,
                            'page': None, 'page_mapping_verified': False, **shape})
            if len(objects) > MAX_OBJECTS:
                raise ValueError('HANCOM_OBJECT_RESOURCE_LIMIT')
        offset += size
        record += 1
    return objects


def _hwp(path):
    import olefile
    objects, sections, total = [], [], 0
    with olefile.OleFileIO(path, raise_defects=olefile.DEFECT_INCORRECT) as container:
        if container.get_size('FileHeader') > 256:
            raise ValueError('HANCOM_HEADER_UNVERIFIED')
        header = container.openstream('FileHeader').read()
        if len(header) < 40 or not header.startswith(b'HWP Document File') or header[35] != 5:
            raise ValueError('HANCOM_HEADER_UNVERIFIED')
        flags = struct.unpack_from('<I', header, 36)[0]
        if flags & 6:
            raise ValueError('HANCOM_ENCRYPTED_OR_DISTRIBUTED_UNVERIFIED')
        parts = [p for p in container.listdir() if len(p) == 2 and p[0] == 'BodyText' and re.fullmatch(r'Section\d+', p[1])]
        if not parts or len(parts) > 128:
            raise ValueError('HANCOM_SECTION_MISSING_OR_RESOURCE_LIMIT')
        for part in sorted(parts):
            if container.get_size(part) > MAX_PART:
                raise ValueError('HANCOM_RECORD_RESOURCE_LIMIT')
            raw = container.openstream(part).read()
            if flags & 1:
                inflater = zlib.decompressobj(-15)
                data = inflater.decompress(raw, MAX_PART + 1)
                if len(data) > MAX_PART or inflater.unconsumed_tail or not inflater.eof or inflater.unused_data:
                    raise ValueError('HANCOM_RECORD_DECOMPRESSION_LIMIT_OR_INVALID')
            else:
                data = raw
            total += len(data)
            if total > MAX_PACKAGE:
                raise ValueError('HANCOM_RECORD_RESOURCE_LIMIT')
            name = '/'.join(part)
            sections.append({'part': name, 'sha256': _sha(data), 'stream_sha256': _sha(raw)})
            objects.extend(record_objects(data, name, tuple(reversed(header[32:36]))))
            if len(objects) > MAX_OBJECTS:
                raise ValueError('HANCOM_OBJECT_RESOURCE_LIMIT')
    return objects, sections


def inspect(source):
    from .source_formats import detect_source_format
    path = Path(source)
    value = {'schema': SCHEMA, 'source_sha256': None, 'helper_sha256': _sha(Path(__file__).read_bytes()),
             'source_format': None, 'verified': False, 'objects': [], 'sections': [],
             'quality_approved': False, 'page_mapping_verified': False, 'reason': None}
    try:
        if path.is_symlink() or path.resolve() != path.absolute() or not path.is_file():
            raise ValueError('HANCOM_SOURCE_PATH_UNVERIFIED')
        if path.stat().st_size > MAX_SOURCE:
            raise ValueError('HANCOM_SOURCE_RESOURCE_LIMIT')
        value['source_sha256'] = _sha(path.read_bytes())
        # Validate every Hancom XML before the existing structural detector parses it.
        prechecked = _hwpx(path) if zipfile.is_zipfile(path) else None
        detection = detect_source_format(path)
        kind = detection['detected_format']
        value['source_format'] = kind
        if kind not in {'hwp', 'hwpx'} or detection['encrypted'] or kind != path.suffix.lower().lstrip('.'):
            raise ValueError('HANCOM_SOURCE_FORMAT_UNVERIFIED')
        value['objects'], value['sections'] = prechecked if kind == 'hwpx' else _hwp(path)
        for obj in value['objects']:
            if obj['kind'] == 'table':
                obj['source_sha256'] = value['source_sha256']
        if _sha(path.read_bytes()) != value['source_sha256']:
            raise ValueError('HANCOM_SOURCE_CHANGED')
        value['verified'] = True
    except (ValueError, OSError, ImportError, KeyError, UnicodeError, ET.ParseError, zipfile.BadZipFile, RuntimeError, RecursionError, zlib.error) as exc:
        message = str(exc)
        value['reason'] = message if re.fullmatch(r'HANCOM_[A-Z_]+', message) else 'HANCOM_SOURCE_INVENTORY_UNVERIFIED'
        value['objects'], value['sections'] = [], []
    return value
