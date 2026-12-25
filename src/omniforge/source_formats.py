"""Bounded local container inspection. Names alone never select a parser."""
from pathlib import Path
import struct
import xml.etree.ElementTree as ET
import zipfile
import unicodedata

OLE = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'
END = 0xfffffffe
FREE = 0xffffffff
TXT_MAX_BYTES = 32 * 1024 * 1024
TXT_ENCODING_POLICY = 'strict-bom-utf8-korean-v1'


def decode_text_source(data):
    """Strict bounded decoding; never discard or replace undecodable bytes."""
    if len(data)>TXT_MAX_BYTES:raise ValueError('TXT_INPUT_RESOURCE_LIMIT')
    encoding=None;body=data;bom=b'';confidence='declared_bom'
    for marker,name in ((b'\xff\xfe\0\0','utf-32-le'),(b'\0\0\xfe\xff','utf-32-be'),
                        (b'\xef\xbb\xbf','utf-8'),(b'\xff\xfe','utf-16-le'),(b'\xfe\xff','utf-16-be')):
        if data.startswith(marker):bom=marker;body=data[len(marker):];encoding=name;break
    warnings=[]
    if encoding:
        try:text=body.decode(encoding,errors='strict')
        except UnicodeDecodeError:raise ValueError('TXT_ENCODING_INVALID') from None
    else:
        if b'\0' in data:raise ValueError('TXT_BINARY_OR_UNMARKED_WIDE_ENCODING')
        try:
            text=data.decode('utf-8',errors='strict');encoding='utf-8'
            confidence='ascii_compatible' if data.isascii() else 'strict_utf8'
        except UnicodeDecodeError:
            try:text=data.decode('cp949',errors='strict')
            except UnicodeDecodeError:raise ValueError('TXT_ENCODING_UNKNOWN') from None
            if not any('\uac00'<=c<='\ud7a3' for c in text):raise ValueError('TXT_ENCODING_UNKNOWN')
            encoding='cp949';confidence='inferred_korean_encoding';warnings.append('txt_encoding_inferred_requires_source_check')
    if any(unicodedata.category(c)=='Cc' and c not in '\t\n\r\f' for c in text):raise ValueError('TXT_BINARY_CONTROL_CHARACTER')
    if '\ufffd' in text:warnings.append('txt_source_contains_literal_replacement_character')
    if not text.strip():warnings.append('txt_source_has_no_nonspace_text')
    if '\f' in text:warnings.append('txt_source_contains_form_feed')
    if any(c in text for c in ('\u202a','\u202b','\u202d','\u202e','\u2066','\u2067','\u2068')):warnings.append('txt_bidirectional_controls_preserved')
    return text,{'encoding':encoding,'encoding_basis':confidence,'bom_hex':bom.hex(),'encoding_policy':TXT_ENCODING_POLICY,
                 'input_bytes':len(data),'decoded_characters':len(text),'replacement_or_ignore_used':False,
                 'newline_counts':{'crlf':text.count('\r\n'),'cr_only':text.count('\r')-text.count('\r\n'),'lf_only':text.count('\n')-text.count('\r\n')},
                 'review_reasons':warnings}


def ole_directory(path):
    """Read only the validated CFB directory, not document/password contents."""
    with path.open('rb') as handle:
        header = handle.read(512)
        if len(header) != 512 or header[:8] != OLE:
            raise ValueError('SOURCE_CONTAINER_INVALID')
        major, order, shift = struct.unpack_from('<HHH', header, 26)
        if order != 0xfffe or (major, shift) not in {(3, 9), (4, 12)}:
            raise ValueError('SOURCE_CONTAINER_INVALID')
        sector_size = 1 << shift
        length = path.stat().st_size
        sectors = length // sector_size - 1
        if sectors <= 0 or sectors > 1048576 or length % sector_size:
            raise ValueError('SOURCE_CONTAINER_RESOURCE_LIMIT')

        def sector(index):
            if not 0 <= index < sectors:
                raise ValueError('SOURCE_CONTAINER_INVALID')
            handle.seek((index + 1) * sector_size)
            data = handle.read(sector_size)
            if len(data) != sector_size:
                raise ValueError('SOURCE_CONTAINER_INVALID')
            return data

        fat_count = struct.unpack_from('<I', header, 44)[0]
        difat = [n for n in struct.unpack_from('<109I', header, 76) if n != FREE]
        next_difat, difat_count = struct.unpack_from('<II', header, 68)
        visited = set()
        if fat_count > 8192 or difat_count > 8192:
            raise ValueError('SOURCE_CONTAINER_RESOURCE_LIMIT')
        for _ in range(difat_count):
            if next_difat in visited:
                raise ValueError('SOURCE_CONTAINER_INVALID')
            visited.add(next_difat)
            values = struct.unpack('<' + str(sector_size // 4) + 'I', sector(next_difat))
            difat.extend(n for n in values[:-1] if n != FREE)
            next_difat = values[-1]
        if len(difat) != fat_count or len(set(difat)) != len(difat):
            raise ValueError('SOURCE_CONTAINER_INVALID')
        fat = []
        for index in difat:
            fat.extend(struct.unpack('<' + str(sector_size // 4) + 'I', sector(index)))
        current = struct.unpack_from('<I', header, 48)[0]
        visited, names = set(), set()
        while current != END:
            if current in visited or current >= len(fat) or len(visited) >= 8192:
                raise ValueError('SOURCE_CONTAINER_INVALID')
            visited.add(current)
            data = sector(current)
            for offset in range(0, sector_size, 128):
                entry = data[offset:offset + 128]
                kind = entry[66]
                if kind == 0:
                    continue
                size = struct.unpack_from('<H', entry, 64)[0]
                if kind not in {1, 2, 5} or not 2 <= size <= 64 or size % 2 or entry[size - 2:size] != b'\0\0':
                    raise ValueError('SOURCE_CONTAINER_INVALID')
                try:
                    names.add(entry[:size - 2].decode('utf-16le'))
                except UnicodeDecodeError:
                    raise ValueError('SOURCE_CONTAINER_INVALID') from None
            current = fat[current]
        return names


def detect_source_format(source):
    path = Path(source)
    if path.stat().st_size == 0: raise ValueError('SOURCE_EMPTY')
    original = path.suffix.lower().lstrip('.')
    with path.open('rb') as handle:
        magic = handle.read(32)
    encrypted = False
    evidence = []
    if original in {'rtf','odt','ods','odp','epub','csv'} or magic.startswith(b'{\\rtf'):
        from .engine_extensions import detect_format
        detected=detect_format(path)
        if detected not in {'rtf','odt','ods','odp','epub','csv','docx','pptx','xlsx'}:raise ValueError('SOURCE_FORMAT_UNKNOWN')
        mismatch=original!=detected
        return {'original_extension':'.'+original,'detected_format':detected,
                'container':'zip' if zipfile.is_zipfile(path) else 'rtf' if detected=='rtf' else 'text',
                'engine':'anydoc','extension_mismatch':mismatch,'encrypted':False,
                'structure_evidence':['bounded installed extension container identification'],
                'notice':f'확장자 .{original}와 실제 {detected.upper()} 형식이 다릅니다. 원본은 보존합니다.' if mismatch else ''}

    if magic.startswith(b'\x89PNG\r\n\x1a\n'):
        if len(magic) < 24 or magic[8:16] != b'\x00\x00\x00\rIHDR':
            raise ValueError('PNG_CONTAINER_INVALID')
        width, height = struct.unpack_from('>II', magic, 16)
        if not width or not height or max(width, height) > 16000 or width * height > 40000000:
            raise ValueError('PNG_PIXEL_RESOURCE_LIMIT')
        if path.stat().st_size > 32 * 1024 * 1024:
            raise ValueError('PNG_INPUT_RESOURCE_LIMIT')
        detected, container, evidence = 'png', 'png', ['PNG signature', 'IHDR dimensions bounded; decoding checked by image adapter']
    elif magic.startswith(b'%PDF-'):
        detected, container = 'pdf', 'pdf'
        evidence = ['PDF header']
    elif magic.startswith(OLE):
        names = ole_directory(path)
        container = 'ole'
        if {'EncryptionInfo', 'EncryptedPackage'} <= names:
            detected, encrypted = 'encrypted_ooxml', True
            evidence = ['EncryptionInfo', 'EncryptedPackage']
        elif {'FileHeader', 'BodyText'} <= names and any(n.startswith('Section') for n in names):
            detected = 'hwp'
            evidence = ['FileHeader', 'BodyText', 'Section stream']
        elif 'PowerPoint Document' in names:
            detected, evidence = 'ppt', ['PowerPoint Document']
        elif names & {'Workbook', 'Book'}:
            detected, evidence = 'xls', ['Workbook/Book stream']
        elif 'WordDocument' in names:
            detected, evidence = 'doc', ['WordDocument']
        else:
            raise ValueError('SOURCE_FORMAT_UNKNOWN')
    elif zipfile.is_zipfile(path):
        container = 'zip'
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) > 100000 or sum(i.file_size for i in infos) > 512 * 1024 * 1024:
                raise ValueError('SOURCE_PACKAGE_RESOURCE_LIMIT')
            names = {i.filename for i in infos}
            if len(names) != len(infos) or any(i.flag_bits & 1 for i in infos):
                raise ValueError('SOURCE_CONTAINER_INVALID')
            def xml(name):
                if archive.getinfo(name).file_size > 16 * 1024 * 1024:
                    raise ValueError('SOURCE_PACKAGE_RESOURCE_LIMIT')
                try:
                    return ET.fromstring(archive.read(name))
                except ET.ParseError:
                    raise ValueError('SOURCE_CONTAINER_INVALID') from None
            if 'Contents/content.hpf' in names and 'Contents/section0.xml' in names:
                if 'mimetype' not in names or archive.read('mimetype').strip() != b'application/hwp+zip':
                    raise ValueError('SOURCE_CONTAINER_INVALID')
                xml('Contents/content.hpf'); xml('Contents/section0.xml')
                detected, evidence = 'hwpx', ['mimetype=application/hwp+zip', 'Contents/content.hpf', 'Contents/section0.xml']
            else:
                if '[Content_Types].xml' not in names:
                    raise ValueError('SOURCE_FORMAT_UNKNOWN')
                types = xml('[Content_Types].xml')
                if types.tag.rsplit('}', 1)[-1] != 'Types':
                    raise ValueError('SOURCE_CONTAINER_INVALID')
                definitions = {n.get('PartName'): n.get('ContentType', '') for n in types}
                candidates = []
                for kind, part, suffix in [('pptx', 'ppt/presentation.xml', 'presentationml.presentation.main+xml'),
                                           ('xlsx', 'xl/workbook.xml', 'spreadsheetml.sheet.main+xml'),
                                           ('docx', 'word/document.xml', 'wordprocessingml.document.main+xml')]:
                    if part in names and definitions.get('/' + part, '').endswith(suffix):
                        expected_root = {'pptx': 'presentation', 'xlsx': 'workbook', 'docx': 'document'}[kind]
                        if xml(part).tag.rsplit('}', 1)[-1] != expected_root:
                            raise ValueError('SOURCE_CONTAINER_INVALID')
                        candidates.append((kind, part))
                if len(candidates) != 1:
                    raise ValueError('SOURCE_FORMAT_UNKNOWN')
                detected, part = candidates[0]
                evidence = ['[Content_Types].xml', part]
    elif magic.startswith(b'HWP Document File V3.00'):
        detected, container, evidence = 'hwp3', 'hwp3', ['HWP Document File V3.00 header']
    elif original in {'txt','md','markdown'}:
        if path.stat().st_size>TXT_MAX_BYTES:raise ValueError('TXT_INPUT_RESOURCE_LIMIT')
        if original in {'md','markdown'}:
            from .markdown_privacy import read_file
            data=read_file(path.parent,path.name,TXT_MAX_BYTES)
        else:
            data=path.read_bytes()
        _,info=decode_text_source(data)
        detected,container=('md' if original in {'md','markdown'} else 'txt'),'plain-text'
        evidence=['Strict local text decoding',info['encoding_policy'],info['encoding'],info['encoding_basis']]
    elif original in {'html','htm'}:
        from .html_markdown import MAX_BYTES, POLICY, decode
        if path.stat().st_size>MAX_BYTES:raise ValueError('HTML_INPUT_RESOURCE_LIMIT')
        _,info=decode(path.read_bytes())
        detected,container='html','html-text'
        evidence=['Strict local HTML decoding',POLICY,info['encoding'],info['encoding_basis']]
    else:
        raise ValueError('SOURCE_FORMAT_UNKNOWN')
    mismatch = not encrypted and original != detected and not (original == 'hwp' and detected == 'hwp3') and not (original=='markdown' and detected=='md') and not (original=='htm' and detected=='html')
    engine = ('local-md' if detected == 'md' else 'local-html' if detected == 'html' else 'local-txt' if detected == 'txt' else 'opendataloader-pdf' if detected == 'pdf' else 'tesseract' if detected == 'png' else
              'kordoc' if detected in {'hwp', 'hwpx', 'hwp3', 'xls'} else
              'legacy-ppt-records' if detected == 'ppt' else 'anydoc')
    return {'original_extension': '.' + original, 'detected_format': detected, 'container': container,
            'engine': engine, 'extension_mismatch': mismatch, 'encrypted': encrypted,
            'structure_evidence': evidence,
            'notice': ('암호화된 Office 문서입니다. 사용자가 직접 암호를 해제한 새 사본이 필요합니다. 변환 성공으로 집계하지 않습니다.' if encrypted else
                       f'확장자 .{original}와 실제 {detected.upper()} 형식이 다릅니다. 원본 이름은 유지하고 내부 구조에 맞는 {engine} 엔진으로 처리합니다.' if mismatch else '')}
