"""Bounded, read-only legacy Office records: no macro, link or formula execution.

BIFF8 values are read directly, without a spreadsheet application's recalculation.
PPT uses the current persisted slide list, not physical stream record order.
This deliberately limited adapter never advertises complete visual reconstruction.
"""
import datetime
import hashlib
import html
import io
import json
import math
from pathlib import Path
import re
import struct
import subprocess
import sys
import zlib

VERSION = '1'
MAX_BYTES = 64 * 1024 * 1024
MAX_RECORDS = 500000
MAX_CELLS = 100000
MAX_SLIDES = 1000
MAX_RASTER_DIMENSION = 16000
MAX_RASTER_PIXELS = 40000000
MAX_PROJECTED_TEXT_BYTES = 8 * 1024 * 1024
END, FREE = 0xfffffffe, 0xffffffff


def _fail(code='LEGACY_CONTAINER_INVALID'):
    raise ValueError(code)


def compound_streams(data):
    """Read validated regular/mini CFB streams without third-party installation."""
    if len(data) > MAX_BYTES:
        _fail('LEGACY_RESOURCE_LIMIT')
    if len(data) < 512 or data[:8] != bytes.fromhex('d0cf11e0a1b11ae1'):
        _fail()
    major, order, shift = struct.unpack_from('<HHH', data, 26)
    mini_shift = struct.unpack_from('<H', data, 32)[0]
    if order != 0xfffe or (major, shift) not in {(3, 9), (4, 12)} or mini_shift != 6:
        _fail()
    size = 1 << shift
    if len(data) % size:
        _fail()
    count = len(data) // size - 1

    def sector(index):
        if index >= count or index < 0:
            _fail()
        return data[(index + 1) * size:(index + 2) * size]

    def chain(start, fat, limit):
        result, seen = [], set()
        while start != END:
            if start in seen or start >= len(fat) or len(result) >= limit:
                _fail()
            seen.add(start)
            result.append(start)
            start = fat[start]
        return result

    fat_count = struct.unpack_from('<I', data, 44)[0]
    difat = [n for n in struct.unpack_from('<109I', data, 76) if n != FREE]
    next_difat, difat_count = struct.unpack_from('<II', data, 68)
    seen = set()
    if fat_count > count or difat_count > count:
        _fail()
    for _ in range(difat_count):
        if next_difat in seen:
            _fail()
        seen.add(next_difat)
        values = struct.unpack('<' + str(size // 4) + 'I', sector(next_difat))
        difat.extend(n for n in values[:-1] if n != FREE)
        next_difat = values[-1]
    if len(difat) != fat_count or len(set(difat)) != len(difat):
        _fail()
    fat = [n for index in difat for n in struct.unpack('<' + str(size // 4) + 'I', sector(index))]
    directory = b''.join(sector(n) for n in chain(struct.unpack_from('<I', data, 48)[0], fat, count))
    entries = []
    for offset in range(0, len(directory), 128):
        entry = directory[offset:offset + 128]
        kind = entry[66]
        if not kind:
            continue
        length = struct.unpack_from('<H', entry, 64)[0]
        if kind not in {1, 2, 5} or not 2 <= length <= 64 or length % 2 or entry[length - 2:length] != b'\0\0':
            _fail()
        try:
            name = entry[:length - 2].decode('utf-16le')
        except UnicodeDecodeError:
            _fail()
        stream_size = struct.unpack_from('<Q', entry, 120)[0]
        if major == 3:
            stream_size &= 0xffffffff
        if stream_size > MAX_BYTES:
            _fail('LEGACY_RESOURCE_LIMIT')
        entries.append((name, kind, struct.unpack_from('<I', entry, 116)[0], stream_size))
    roots = [entry for entry in entries if entry[1] == 5]
    if len(roots) != 1:
        _fail()
    _, _, root_start, root_size = roots[0]
    mini_stream = b''.join(sector(n) for n in chain(root_start, fat, count))[:root_size] if root_size else b''
    mini_start, mini_count = struct.unpack_from('<II', data, 60)
    mini_parts = chain(mini_start, fat, count) if mini_count else []
    if len(mini_parts) != mini_count:
        _fail()
    mini_bytes = b''.join(sector(n) for n in mini_parts)
    mini_fat = list(struct.unpack('<' + str(len(mini_bytes) // 4) + 'I', mini_bytes))
    streams = {}
    cutoff = struct.unpack_from('<I', data, 56)[0]
    if cutoff != 4096:
        _fail()
    total = 0
    for name, kind, start, length in entries:
        if kind != 2:
            continue
        if name in streams:
            _fail()
        if not length:
            value = b''
        elif length < cutoff:
            pieces = chain(start, mini_fat, len(mini_stream) // 64)
            if any(n * 64 + 64 > len(mini_stream) for n in pieces):
                _fail()
            value = b''.join(mini_stream[n * 64:(n + 1) * 64] for n in pieces)
        else:
            value = b''.join(sector(n) for n in chain(start, fat, count))
        if len(value) < length:
            _fail()
        streams[name] = value[:length]
        total += length
        if total > MAX_BYTES:
            _fail('LEGACY_RESOURCE_LIMIT')
    return streams


def biff_records(data, start=0):
    result, pos = [], start
    while pos + 4 <= len(data):
        kind, length = struct.unpack_from('<HH', data, pos)
        if kind == 0 and length == 0:
            break
        if length > 8224 or pos + 4 + length > len(data):
            _fail('BIFF_RECORD_INVALID')
        result.append((kind, data[pos + 4:pos + 4 + length], pos))
        pos += length + 4
        if len(result) > MAX_RECORDS:
            _fail('LEGACY_RESOURCE_LIMIT')
        if kind == 0x000a:
            return result
    _fail('BIFF_SUBSTREAM_INCOMPLETE')


class _Segments:
    def __init__(self, segments):
        self.parts, self.index, self.pos = segments, 0, 0

    def read(self, length):
        output = bytearray()
        while length:
            if self.index >= len(self.parts):
                _fail('BIFF_STRING_INVALID')
            part = self.parts[self.index]
            take = min(length, len(part) - self.pos)
            output.extend(part[self.pos:self.pos + take])
            self.pos += take
            length -= take
            if not take:
                self.index += 1
                self.pos = 0
        return bytes(output)

    def string(self, length_size=2):
        length = int.from_bytes(self.read(length_size), 'little')
        flags = self.read(1)[0]
        if flags & ~0x0d:
            _fail('BIFF_STRING_INVALID')
        rich = int.from_bytes(self.read(2), 'little') if flags & 8 else 0
        extended = int.from_bytes(self.read(4), 'little') if flags & 4 else 0
        if length > 32767 or rich > 32767 or extended > MAX_BYTES:
            _fail('LEGACY_RESOURCE_LIMIT')
        output, wide = [], bool(flags & 1)
        remaining = length
        while remaining:
            if self.index >= len(self.parts):
                _fail('BIFF_STRING_INVALID')
            available = len(self.parts[self.index]) - self.pos
            if not available:
                self.index += 1
                self.pos = 0
                flag = self.read(1)[0]
                if flag not in (0, 1):
                    _fail('BIFF_STRING_INVALID')
                wide = bool(flag)
                continue
            take = min(remaining, available // (2 if wide else 1))
            if not take:
                _fail('BIFF_STRING_INVALID')
            value = self.read(take * (2 if wide else 1))
            # Decode the complete UTF-16 sequence once, including surrogate
            # pairs split across continuation records.
            output.append(value if wide else b''.join(bytes((n, 0)) for n in value))
            remaining -= take
        try:
            value = b''.join(output).decode('utf-16le')
        except UnicodeDecodeError:
            _fail('BIFF_STRING_INVALID')
        self.read(rich * 4 + extended)
        return value


def _unicode(data, length_size=2):
    return _Segments([data]).string(length_size)


def _address(row, col):
    out, n = '', col + 1
    while n:
        n, rest = divmod(n - 1, 26)
        out = chr(65 + rest) + out
    return out + str(row + 1)


def _rk(value):
    if value & 2:
        result = struct.unpack('<i', struct.pack('<I', value))[0] >> 2
    else:
        result = struct.unpack('<d', struct.pack('<II', 0, value & 0xfffffffc))[0]
    return result / 100 if value & 1 else result


BUILTIN_FORMATS = {0: 'General', 1: '0', 2: '0.00', 3: '#,##0', 4: '#,##0.00', 9: '0%', 10: '0.00%',
                   11: '0.00E+00', 14: 'm/d/yy', 15: 'd-mmm-yy', 16: 'd-mmm', 17: 'mmm-yy',
                   18: 'h:mm AM/PM', 19: 'h:mm:ss AM/PM', 20: 'h:mm', 21: 'h:mm:ss', 22: 'm/d/yy h:mm', 49: '@'}
ERRORS = {0: '#NULL!', 7: '#DIV/0!', 15: '#VALUE!', 23: '#REF!', 29: '#NAME?', 36: '#NUM!', 42: '#N/A'}


def _display(value, code, mode):
    """Conservative derived display; never label it source-stored display text."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return '' if value is None else str(value), None, True
    raw = str(value)
    if code == 'General':
        return raw, None, True
    if code in {'0', '0.00', '#,##0', '#,##0.00', '0%', '0.00%', '0.00E+00'}:
        if code.endswith('%'):
            return format(value * 100, '.2f' if '.' in code else '.0f') + '%', None, True
        if 'E' in code:
            return format(value, '.2E'), None, True
        return format(value, (',' if ',' in code else '') + ('.2f' if '.' in code else '.0f')), None, True
    if code in set(BUILTIN_FORMATS.values()) - {'General', '@'} and any(c in code for c in ('y', 'h', 'mmm')):
        if mode == 0 and 60 <= value < 61:
            return raw, {'excel_fictitious_1900_02_29': True}, False
        try:
            epoch = datetime.datetime(1904, 1, 1) if mode else datetime.datetime(1899, 12, 31)
            adjusted = value if mode or value < 60 else value - 1
            date = epoch + datetime.timedelta(days=adjusted)
        except (OverflowError, ValueError):
            return raw, None, False
        # ISO is an explicit derived date, not an invented Excel UI string.
        return date.isoformat(sep=' ', timespec='seconds'), {'derived_iso_datetime': date.isoformat(), 'date_system': mode}, False
    return raw, None, False


_FORMULA_FUNCTIONS={
    0:('COUNT',None),1:('IF',None),2:('ISNA',1),3:('ISERROR',1),4:('SUM',None),
    5:('AVERAGE',None),6:('MIN',None),7:('MAX',None),8:('ROW',None),9:('COLUMN',None),10:('NA',0),
    15:('SIN',1),16:('COS',1),17:('TAN',1),18:('ATAN',1),19:('PI',0),20:('SQRT',1),
    21:('EXP',1),22:('LN',1),23:('LOG10',1),24:('ABS',1),25:('INT',1),26:('SIGN',1),27:('ROUND',2),
    30:('REPT',2),31:('MID',3),32:('LEN',1),33:('VALUE',1),34:('TRUE',0),35:('FALSE',0),
    36:('AND',None),37:('OR',None),38:('NOT',1),39:('MOD',2),48:('TEXT',2),
    65:('DATE',3),66:('TIME',3),67:('DAY',1),68:('MONTH',1),69:('YEAR',1),
    70:('WEEKDAY',None),71:('HOUR',1),72:('MINUTE',1),73:('SECOND',1),
    115:('LEFT',None),116:('RIGHT',None),118:('TRIM',1)}

def reconstruct_biff_formula(tokens,row,col):
    """Bounded BIFF8 RPN projection; no evaluation or external/name lookup.

    formula_text remains None: BIFF stores tokens, not the user's typed string.
    Explicit parentheses and $ flags are a derived readable representation.
    """
    stack=[];offset=0;steps=0
    class Unsupported(Exception):pass
    def take(size):
        nonlocal offset
        if offset+size>len(tokens):raise Unsupported('BIFF_FORMULA_TOKEN_TRUNCATED')
        value=tokens[offset:offset+size];offset+=size;return value
    def pop():
        if not stack:raise Unsupported('BIFF_FORMULA_STACK_INVALID')
        return stack.pop()
    def push(value):
        if len(value)>32768:raise Unsupported('BIFF_FORMULA_TEXT_LIMIT')
        stack.append(value)
    def reference(r,c,relative):
        rr=bool(c&0x8000);cr=bool(c&0x4000);column=c&0xff
        if c&0x3f00:raise Unsupported('BIFF_FORMULA_REFERENCE_FLAGS_UNSUPPORTED')
        if relative:
            if rr:r=row+(r-65536 if r&0x8000 else r)
            if cr:column=col+(column-256 if column&0x80 else column)
        if not 0<=r<=65535 or not 0<=column<=255:raise Unsupported('BIFF_FORMULA_REFERENCE_OUT_OF_RANGE')
        address=_address(r,column);split=re.fullmatch(r'([A-Z]+)([0-9]+)',address)
        return ('' if cr else '$')+split[1]+('' if rr else '$')+split[2]
    binary={3:'+',4:'-',5:'*',6:'/',7:'^',8:'&',9:'<',10:'<=',11:'=',12:'>=',13:'>',14:'<>',15:' ',16:',',17:':'}
    try:
        if not tokens:raise Unsupported('BIFF_FORMULA_TOKENS_ABSENT')
        while offset<len(tokens):
            steps+=1
            if steps>4096:raise Unsupported('BIFF_FORMULA_TOKEN_LIMIT')
            position=offset;token=take(1)[0]
            kind=((token&0x1f)|0x20) if 0x20<=token<0x80 else token
            if kind in binary:
                right=pop();left=pop();push('('+left+binary[kind]+right+')')
            elif kind in (0x12,0x13):push(('+' if kind==0x12 else '-')+'('+pop()+')')
            elif kind==0x14:push('('+pop()+')%')
            elif kind==0x15:push('('+pop()+')')
            elif kind==0x16:push('')
            elif kind==0x17:
                size,flags=take(2)
                if flags not in (0,1):raise Unsupported('BIFF_FORMULA_STRING_FLAGS_UNSUPPORTED')
                raw=take(size*(2 if flags else 1))
                try:value=raw.decode('utf-16le' if flags else 'latin1',errors='strict')
                except UnicodeDecodeError:raise Unsupported('BIFF_FORMULA_STRING_INVALID') from None
                push('"'+value.replace('"','""')+'"')
            elif kind==0x19:
                flags=take(1)[0];take(2)
                if flags==0x10:push('SUM('+pop()+')')
                elif flags not in (0,1,2,8):raise Unsupported('BIFF_FORMULA_ATTRIBUTE_UNSUPPORTED')
            elif kind==0x1c:
                value=take(1)[0]
                if value not in ERRORS:raise Unsupported('BIFF_FORMULA_ERROR_VALUE_UNSUPPORTED')
                push(ERRORS[value])
            elif kind==0x1d:
                value=take(1)[0]
                if value not in (0,1):raise Unsupported('BIFF_FORMULA_BOOLEAN_INVALID')
                push('TRUE' if value else 'FALSE')
            elif kind==0x1e:push(str(struct.unpack('<H',take(2))[0]))
            elif kind==0x1f:
                value=struct.unpack('<d',take(8))[0]
                if not math.isfinite(value):raise Unsupported('BIFF_FORMULA_NUMBER_INVALID')
                push(repr(value))
            elif kind in (0x21,0x22):
                argc=take(1)[0] if kind==0x22 else None;fid=struct.unpack('<H',take(2))[0]
                if fid&0x8000:raise Unsupported('BIFF_MACRO_FUNCTION_NOT_EXECUTED')
                function=_FORMULA_FUNCTIONS.get(fid)
                if function is None:raise Unsupported('BIFF_FORMULA_FUNCTION_UNSUPPORTED_'+str(fid))
                name,fixed=function
                if argc is None:argc=fixed
                if argc is None or argc>127:raise Unsupported('BIFF_FORMULA_FUNCTION_ARITY_UNSUPPORTED')
                if fixed is not None and argc!=fixed:raise Unsupported('BIFF_FORMULA_FUNCTION_ARITY_INVALID')
                args=[pop() for _ in range(argc)][::-1];push(name+'('+','.join(args)+')')
            elif kind in (0x24,0x2c):
                r,c=struct.unpack('<HH',take(4));push(reference(r,c,kind==0x2c))
            elif kind in (0x25,0x2d):
                r1,r2,c1,c2=struct.unpack('<4H',take(8));push(reference(r1,c1,kind==0x2d)+':'+reference(r2,c2,kind==0x2d))
            elif kind==0x2a:take(4);push('#REF!')
            elif kind==0x2b:take(8);push('#REF!')
            elif kind in (0x39,0x3a,0x3b,0x3c,0x3d):raise Unsupported('BIFF_FORMULA_EXTERNAL_OR_3D_REFERENCE_NOT_RESOLVED')
            elif kind==0x23:raise Unsupported('BIFF_FORMULA_DEFINED_NAME_NOT_RESOLVED')
            elif kind==1:raise Unsupported('BIFF_SHARED_OR_ARRAY_SOURCE_MISSING')
            else:raise Unsupported('BIFF_FORMULA_TOKEN_UNSUPPORTED_0x'+format(token,'02x'))
        if len(stack)!=1:raise Unsupported('BIFF_FORMULA_STACK_INVALID')
        return {'formula_reconstructed_text':'='+stack[0],'formula_reconstruction_status':'supported_subset',
                'formula_reconstruction_basis':'derived_from_preserved_biff8_rpn_tokens','formula_reconstruction_reason':None,'formula_evaluated':False}
    except Unsupported as exc:
        return {'formula_reconstructed_text':None,'formula_reconstruction_status':'unsupported',
                'formula_reconstruction_basis':'preserved_biff8_tokens_only','formula_reconstruction_reason':str(exc),
                'formula_token_offset':locals().get('position',0),'formula_evaluated':False}

def biff_formula_appendix(evidence):
    def literal(value):return '<code>'+html.escape(json.dumps(value,ensure_ascii=False),quote=False).replace('|','&#124;')+'</code>'
    lines=['','## XLS 셀 값·수식 근거 부록','',
        '수식 문자열은 BIFF8 원본에 직접 저장되지 않습니다. 아래 식은 보존한 binary token의 제한된 복원 표기이며 사용자가 입력한 글자·괄호의 원형과 같다고 주장하지 않습니다. 캐시는 마지막 저장값이며 재계산·매크로·외부 링크 실행은 하지 않았습니다.','',
        '| 원문 시트·셀 | 저장값·캐시 | 복원 식 | 원문 token·그룹 | 확인 필요 이유 |','| --- | --- | --- | --- | --- |']
    size=0
    for sheet in evidence['sheets']:
        for cell in sheet['cells']:
            if 'formula_tokens_hex' not in cell:continue
            identity={'sheet':sheet['name'],'ordinal':sheet['ordinal'],'cell':cell['coordinate']}
            cache={'type':cell['cache_type'],'value':cell['stored_value'],'raw_cache_hex':cell['stored_cache_hex']}
            tokens={'hex':cell['formula_tokens_hex'],'group':cell.get('formula_source_group'),'basis':cell['formula_reconstruction_basis']}
            reason=cell.get('formula_reconstruction_reason')
            if cell['cache_type']=='empty':reason=(reason+'; ' if reason else '')+'BIFF_FORMULA_CACHE_ABSENT'
            line='| '+literal(identity)+' | '+literal(cache)+' | '+literal(cell['formula_reconstructed_text'])+' | '+literal(tokens)+' | '+literal(reason)+' |'
            size+=len(line.encode())
            if size>MAX_PROJECTED_TEXT_BYTES:raise ValueError('SPREADSHEET_APPENDIX_RESOURCE_LIMIT')
            lines.append(line)
    lines+=['','[원문 token·저장 셀 근거](spreadsheet-evidence.json) · [보존한 원본](original.xls)','']
    return '\n'.join(lines)

def parse_xls(data):
    streams = compound_streams(data)
    if 'EncryptedPackage' in streams or 'EncryptionInfo' in streams:
        _fail('DOCUMENT_ENCRYPTED')
    workbook = streams.get('Workbook', streams.get('Book'))
    if workbook is None:
        _fail('BIFF_WORKBOOK_MISSING')
    records = biff_records(workbook)
    if not records or records[0][0] != 0x0809 or len(records[0][1]) < 4 or struct.unpack_from('<HH', records[0][1]) != (0x0600, 0x0005):
        _fail('BIFF_VERSION_UNSUPPORTED')
    if any(kind == 0x002f for kind, _, _ in records):
        _fail('DOCUMENT_ENCRYPTED')
    strings, formats, xfs, bounds, mode, held = [], dict(BUILTIN_FORMATS), [], [], 0, ['xls_visual_styles_not_reconstructed', 'xls_drawings_not_extracted', 'xls_formula_reconstruction_is_limited_derived_text', 'xls_original_display_strings_not_stored']
    for i, (kind, payload, _) in enumerate(records):
        if kind == 0x00fc:
            if len(payload) < 8:
                _fail('BIFF_STRING_INVALID')
            unique = struct.unpack_from('<I', payload, 4)[0]
            if unique > MAX_CELLS:
                _fail('LEGACY_RESOURCE_LIMIT')
            chunks = [payload[8:]]
            for following, piece, _ in records[i + 1:]:
                if following != 0x003c:
                    break
                chunks.append(piece)
            reader = _Segments(chunks)
            strings = [reader.string() for _ in range(unique)]
        elif kind == 0x0085:
            if len(payload) < 8:
                _fail('BIFF_SHEET_INVALID')
            name = _unicode(payload[6:], 1)
            bounds.append({'name': name, 'offset': struct.unpack_from('<I', payload)[0], 'visibility': payload[4], 'sheet_type': payload[5]})
        elif kind == 0x00e0:
            if len(payload) < 4:
                _fail('BIFF_STYLE_INVALID')
            xfs.append({'font_index': struct.unpack_from('<H', payload)[0], 'number_format_id': struct.unpack_from('<H', payload, 2)[0], 'record_hex': payload.hex()})
        elif kind == 0x041e:
            if len(payload) < 5:
                _fail('BIFF_FORMAT_INVALID')
            formats[struct.unpack_from('<H', payload)[0]] = _unicode(payload[2:])
        elif kind == 0x0022:
            if len(payload) != 2 or struct.unpack('<H', payload)[0] not in (0, 1):
                _fail('BIFF_DATEMODE_INVALID')
            mode = struct.unpack('<H', payload)[0]
        elif kind in {0x01ae, 0x0017}:
            held.append('xls_external_links_not_followed')
    if len({b['offset'] for b in bounds}) != len(bounds):
        _fail('BIFF_SHEET_INVALID')
    if not bounds or len(bounds) > 100 or len(xfs) > 65536:
        _fail('LEGACY_RESOURCE_LIMIT')
    sheets = []
    total_cells, projected_text_bytes, total_grid_cells = 0, 0, 0
    for ordinal, bound in enumerate(bounds, 1):
        if bound['sheet_type'] != 0:
            held.append('xls_non_worksheet_sheet_not_rendered')
            sheets.append({**bound, 'ordinal': ordinal, 'cells': [], 'merges': [], 'supported': False})
            continue
        cells, merges, seen, pending = [], [], set(), None

        def add(row, col, xf, value, cell_type, **extra):
            nonlocal projected_text_bytes
            if row > 65535 or col > 255 or (row, col) in seen or xf >= len(xfs):
                _fail('BIFF_CELL_INVALID')
            seen.add((row, col))
            if len(cells) >= MAX_CELLS:
                _fail('LEGACY_RESOURCE_LIMIT')
            if isinstance(value, float) and not math.isfinite(value):
                _fail('BIFF_NONFINITE_VALUE')
            format_id = xfs[xf]['number_format_id']
            code = formats.get(format_id)
            display, date, safe = _display(value, code, mode)
            # Shared SST/FORMAT entries may expand into each cell in Markdown
            # and JSON. Bound the repeated presentation before engine execution.
            projected_text_bytes += sum(len(str(v).encode('utf-8')) for v in (value,display,code) if v is not None)
            projected_text_bytes += sum(len(str(v).encode('utf-8')) for v in extra.values() if v is not None)
            if projected_text_bytes > min(MAX_BYTES,MAX_PROJECTED_TEXT_BYTES):
                _fail('LEGACY_RESOURCE_LIMIT')
            if not safe:
                held.append('xls_display_format_requires_source_check')
            cell = {'coordinate': _address(row, col), 'row': row, 'column': col, 'type': cell_type, 'stored_value': value,
                    'xf_index': xf, 'number_format_id': format_id, 'number_format_code': code,
                    'display_text': display, 'display_basis': 'adapter_derived_not_source_stored', 'display_format_supported': safe, **extra}
            if date:
                cell['date_evidence'] = date
            cells.append(cell)
            return cell

        sheet_records = biff_records(workbook, bound['offset'])
        if sheet_records[0][0] != 0x0809 or len(sheet_records[0][1]) < 4 or struct.unpack_from('<HH', sheet_records[0][1]) != (0x0600, 0x0010):
            _fail('BIFF_SHEET_INVALID')
        groups={}
        for kind,p,_ in sheet_records[1:]:
            if kind not in (0x04bc,0x0221):continue
            start=10 if kind==0x04bc else 14
            if len(p)<start:_fail('BIFF_FORMULA_GROUP_INVALID')
            top,bottom,left,right=(*struct.unpack_from('<HH',p),p[4],p[5])
            length=struct.unpack_from('<H',p,start-2)[0]
            if top>bottom or left>right or start+length>len(p):_fail('BIFF_FORMULA_GROUP_INVALID')
            group={'kind':'shared' if kind==0x04bc else 'array','top':top,'bottom':bottom,'left':left,'right':right,
                'range':_address(top,left)+':'+_address(bottom,right),'tokens_hex':p[start:start+length].hex(),'extra_data_hex':p[start+length:].hex()}
            groups.setdefault((top,left),[]).append(group)
        for kind, p, _ in sheet_records[1:]:
            if kind in {0x0203, 0x027e, 0x00fd, 0x0201, 0x0205, 0x0204, 0x0006}:
                if len(p) < 6:
                    _fail('BIFF_CELL_INVALID')
                row, col, xf = struct.unpack_from('<HHH', p)
                if kind == 0x0203 and len(p) == 14:
                    add(row, col, xf, struct.unpack_from('<d', p, 6)[0], 'number')
                elif kind == 0x027e and len(p) == 10:
                    add(row, col, xf, _rk(struct.unpack_from('<I', p, 6)[0]), 'number')
                elif kind == 0x00fd and len(p) == 10:
                    index = struct.unpack_from('<I', p, 6)[0]
                    if index >= len(strings):
                        _fail('BIFF_STRING_INVALID')
                    add(row, col, xf, strings[index], 'text')
                elif kind == 0x0204:
                    add(row, col, xf, _unicode(p[6:]), 'text')
                elif kind == 0x0201 and len(p) == 6:
                    add(row, col, xf, None, 'explicit_blank')
                elif kind == 0x0205 and len(p) == 8 and p[7] in (0, 1):
                    add(row, col, xf, ERRORS.get(p[6], f'BIFF_ERROR_{p[6]}') if p[7] else bool(p[6]), 'error' if p[7] else 'boolean')
                elif kind == 0x0006 and len(p) >= 22:
                    length = struct.unpack_from('<H', p, 20)[0]
                    if 22 + length > len(p):
                        _fail('BIFF_FORMULA_INVALID')
                    result = p[6:14]
                    cache_type, value = 'number', struct.unpack('<d', result)[0]
                    if result[6:] == b'\xff\xff':
                        cache_type = {0: 'string', 1: 'boolean', 2: 'error', 3: 'empty'}.get(result[0])
                        if cache_type is None:
                            _fail('BIFF_FORMULA_INVALID')
                        value = (bool(result[2]) if cache_type == 'boolean' else ERRORS.get(result[2], f'BIFF_ERROR_{result[2]}') if cache_type == 'error' else None)
                    cell = add(row, col, xf, value, 'formula_cached_' + cache_type,
                               formula_tokens_hex=p[22:22+length].hex(),formula_extra_data_hex=p[22+length:].hex(), formula_text=None, formula_recalculated=False,
                               stored_cache_hex=result.hex(), cache_type=cache_type)
                    tokens=p[22:22+length]
                    formula=reconstruct_biff_formula(tokens,row,col)
                    if len(tokens)==5 and tokens[0]==1:
                        anchor=struct.unpack_from('<HH',tokens,1);matches=groups.get(anchor,[])
                        if len(matches)==1 and matches[0]['top']<=row<=matches[0]['bottom'] and matches[0]['left']<=col<=matches[0]['right']:
                            group=matches[0];cell['formula_source_group']=group
                            formula=reconstruct_biff_formula(bytes.fromhex(group['tokens_hex']),row,col)
                            if formula['formula_reconstructed_text'] is not None:formula['formula_reconstruction_basis']='derived_from_preserved_biff8_'+group['kind']+'_group_tokens'
                            if group['extra_data_hex']:formula.update(formula_reconstructed_text=None,formula_reconstruction_status='unsupported',formula_reconstruction_reason='BIFF_FORMULA_GROUP_EXTRA_DATA_UNSUPPORTED')
                        elif len(matches)>1:formula.update(formula_reconstruction_reason='BIFF_FORMULA_GROUP_AMBIGUOUS')
                        elif matches:formula.update(formula_reconstruction_reason='BIFF_FORMULA_GROUP_RANGE_INVALID')
                    if cell['formula_extra_data_hex']:formula.update(formula_reconstructed_text=None,formula_reconstruction_status='unsupported',formula_reconstruction_reason='BIFF_FORMULA_EXTRA_DATA_UNSUPPORTED')
                    cell.update(formula)
                    projected_text_bytes+=len(str(cell.get('formula_reconstructed_text') or '').encode())
                    if projected_text_bytes>MAX_PROJECTED_TEXT_BYTES:_fail('LEGACY_RESOURCE_LIMIT')
                    if cell['formula_reconstruction_status']!='supported_subset':held.append('xls_formula_reconstruction_unsupported_cells')
                    if cache_type=='empty':held.append('xls_formula_cache_absent_cells')
                    if cache_type == 'string':
                        pending = cell
                else:
                    _fail('BIFF_CELL_INVALID')
            elif kind in {0x00bd, 0x00be}:
                size = 6 if kind == 0x00bd else 2
                if len(p) < 8 or (len(p) - 6) % size:
                    _fail('BIFF_CELL_INVALID')
                row, first = struct.unpack_from('<HH', p)
                last = struct.unpack_from('<H', p, len(p) - 2)[0]
                if last - first + 1 != (len(p) - 6) // size:
                    _fail('BIFF_CELL_INVALID')
                for index in range(last - first + 1):
                    xf = struct.unpack_from('<H', p, 4 + index * size)[0]
                    value = _rk(struct.unpack_from('<I', p, 6 + index * size)[0]) if kind == 0x00bd else None
                    add(row, first + index, xf, value, 'number' if kind == 0x00bd else 'explicit_blank')
            elif kind == 0x0207:
                if pending is None:
                    _fail('BIFF_FORMULA_INVALID')
                cached_string=_unicode(p)
                projected_text_bytes += 2 * len(cached_string.encode('utf-8'))
                if projected_text_bytes > min(MAX_BYTES,MAX_PROJECTED_TEXT_BYTES):
                    _fail('LEGACY_RESOURCE_LIMIT')
                pending.update(stored_value=cached_string, display_text=cached_string)
                pending = None
            elif kind == 0x00e5:
                if len(p) < 2:
                    _fail('BIFF_MERGE_INVALID')
                count = struct.unpack_from('<H', p)[0]
                if len(p) != 2 + count * 8 or count > 1024 or len(merges) + count > 1024:
                    _fail('BIFF_MERGE_INVALID')
                for i in range(count):
                    top, bottom, left, right = struct.unpack_from('<4H', p, 2 + i * 8)
                    if top > bottom or left > right or right > 255:
                        _fail('BIFF_MERGE_INVALID')
                    if (bottom - top + 1) * (right - left + 1) > MAX_CELLS:
                        _fail('LEGACY_RESOURCE_LIMIT')
                    merges.append({'top': top, 'bottom': bottom, 'left': left, 'right': right,
                                   'range': _address(top, left) + ':' + _address(bottom, right)})
            elif kind in {0x0206, 0x00d6}:
                _fail('BIFF_CELL_RECORD_UNSUPPORTED')
        if pending:
            _fail('BIFF_FORMULA_CACHE_MISSING')
        # Overlapping spans and nonempty covered cells are ambiguous; never
        # silently discard those values while presenting a merged table.
        if sum((m['bottom'] - m['top'] + 1) * (m['right'] - m['left'] + 1) for m in merges) > MAX_CELLS:
            _fail('LEGACY_RESOURCE_LIMIT')
        if len(merges) * max(1, len(cells)) > 1000000:
            _fail('LEGACY_RESOURCE_LIMIT')
        for i, m in enumerate(merges):
            if any(not (m['right'] < n['left'] or n['right'] < m['left'] or m['bottom'] < n['top'] or n['bottom'] < m['top']) for n in merges[:i]):
                _fail('BIFF_MERGE_INVALID')
            for cell in cells:
                if m['top'] <= cell['row'] <= m['bottom'] and m['left'] <= cell['column'] <= m['right'] and (cell['row'], cell['column']) != (m['top'], m['left']) and cell['stored_value'] is not None:
                    _fail('BIFF_MERGE_NONEMPTY_COVERED_CELL')
        rows=max([cell['row']+1 for cell in cells]+[m['bottom']+1 for m in merges]+[0])
        cols=max([cell['column']+1 for cell in cells]+[m['right']+1 for m in merges]+[0])
        total_grid_cells += rows * cols
        if total_grid_cells > MAX_CELLS:
            _fail('LEGACY_RESOURCE_LIMIT')
        total_cells += len(cells)
        if total_cells > MAX_CELLS:
            _fail('LEGACY_RESOURCE_LIMIT')
        sheets.append({**bound, 'ordinal': ordinal, 'supported': True, 'cells': sorted(cells, key=lambda c: (c['row'], c['column'])), 'merges': merges})
    return {'engine': 'omniforge-biff8', 'adapter_version': VERSION, 'format': 'xls', 'biff_version': '8',
            'date_system': mode, 'formula_recalculation': False, 'macros_executed': False, 'external_links_followed': False,
            'source_stream_sha256': hashlib.sha256(workbook).hexdigest(),
            'projected_cell_text_bytes':projected_text_bytes,'projected_grid_cells':total_grid_cells,
            'resource_limits':{'projected_text_bytes':MAX_PROJECTED_TEXT_BYTES,'projected_grid_cells':MAX_CELLS},
            'global_record_types': sorted({kind for kind, _, _ in records}),
            'ignored_noncell_records_preserved_in_original': True, 'styles': xfs, 'number_formats': formats,
            'sheets': sheets, 'held': sorted(set(held)), 'support': {'values': 'stored BIFF8 scalar values and formula caches',
            'formatting': 'cell positions, explicit blanks, merges, XF/raw formats; limited derived display', 'images': 'not extracted; original workbook retained',
            'formulas': 'binary tokens and stored cache retained; bounded standard functions/operators/2D references reconstructed as derived text; unsupported cells carry exact reasons; no calculation'}}


def _new(path, data):
    if isinstance(data, (dict, list)):
        data = json.dumps(data, ensure_ascii=False, indent=2) + '\n'
    with Path(path).open('xb') as stream:
        stream.write(data.encode('utf-8') if isinstance(data, str) else data)


def convert_xls(source, output, *, runtime=None, node=None):
    if node is None:
        raise ValueError('NODE_REQUIRED')  # The caller passes the bundled Node; there is no machine default.
    source, output = Path(source), Path(output)
    if any((output / name).exists() for name in ('source.md', 'source.json', 'source.kordoc.md', 'source.anydoc.md', 'legacy-evidence.json', 'original.xls', 'original.ppt')):
        raise FileExistsError('LEGACY_OUTPUT_EXISTS')
    if source.stat().st_size > MAX_BYTES:
        _fail('LEGACY_RESOURCE_LIMIT')
    data = source.read_bytes()
    evidence = parse_xls(data)
    # The existing installation provides the primary BIFF8 conversion engine.
    # This independent ledger only validates/bounds input and records values
    # the public engine API does not expose (e.g. cache, XF and explicit blank).
    if len(evidence['sheets']) > 100:
        _fail('LEGACY_RESOURCE_LIMIT')
    if runtime is None:
        from . import tools
        receipt = tools.active('kordoc')
        if not receipt:
            _fail('KORDOC_NOT_INSTALLED')
        runtime = Path(receipt['path']) / 'runtime'
    module = Path(runtime) / 'node_modules/kordoc/dist/index.js'
    command = [str(node), str(Path(__file__).with_name('legacy_kordoc_worker.mjs')), str(module), str(source), str(output)]
    from .process import network_denied
    result = subprocess.run(network_denied(command), capture_output=True, timeout=180, check=False)
    if result.returncode:
        _fail('KORDOC_XLS_PARSE_FAILED')
    engine = json.loads((output / 'source.kordoc.json').read_text())
    evidence['engine'] = 'kordoc'
    evidence['adapter'] = 'bounded_biff8_source_ledger'
    fragments, source_cells, tables = [], [], []
    for sheet in evidence['sheets']:
        part='Workbook/sheet-' + str(sheet['ordinal'])
        fragments.append({'part':part,'locator':'name','text':sheet['name']})
        origins={(m['top'],m['left']):m for m in sheet['merges']}
        rows=max([c['row']+1 for c in sheet['cells']]+[m['bottom']+1 for m in sheet['merges']]+[0])
        cols=max([c['column']+1 for c in sheet['cells']]+[m['right']+1 for m in sheet['merges']]+[0])
        grid_cells=[]
        for cell in sheet['cells']:
            value=cell['stored_value']
            text=('TRUE' if value else 'FALSE') if isinstance(value,bool) else '' if value is None else str(int(value)) if isinstance(value,float) and value.is_integer() else str(value)
            source_cells.append({'part':part,'locator':cell['coordinate'],'text':text})
            if text:
                fragments.append({'part':part,'locator':cell['coordinate'],'text':text})
            merge=origins.get((cell['row'],cell['column']))
            covered=any(m['top']<=cell['row']<=m['bottom'] and m['left']<=cell['column']<=m['right'] and (cell['row'],cell['column'])!=(m['top'],m['left']) for m in sheet['merges'])
            if not covered:
                grid_cells.append({'row':cell['row'],'col':cell['column'],
                    'rowspan':merge['bottom']-cell['row']+1 if merge else 1,
                    'colspan':merge['right']-cell['column']+1 if merge else 1,'text':text})
        tables.append({'part':part,'rows':rows,'cols':cols,'cells':grid_cells})
    reference={'method':'independent_biff8_stored_scalar_cache_xf_coordinates',
        'fragments':fragments,'cells':source_cells,'images':[],'tables':tables,
        'limitations':evidence['held']+['raw_number_date_values_differ_from_derived_display',
                      'source_image_records_not_independently_mapped']}
    evidence['adapter_metadata'] = {
        'actual_engine': 'kordoc', 'adapter': 'bounded_biff8_source_ledger',
        'ocr_used': False, 'intermediate_conversion': False,
        'formula_recalculation': False, 'support_limits': evidence['support'],
        'resource_limits':evidence['resource_limits'],
        'original_asset': 'original.xls', 'source_evidence': 'spreadsheet-evidence.json', 'reference': reference}
    evidence['held'] += ['xls_engine_empty_rows_may_be_compacted', 'xls_engine_header_inference_requires_source_check']
    for sheet in evidence['sheets']:
        # The engine's displayed strings are retained separately from the
        # raw ledger. Neither stored scalar values nor formula caches change.
        sheet['original_display_text'] = None
    evidence['engine_blocks'] = engine.get('blocks', [])
    evidence['engine_warnings'] = engine.get('warnings', [])
    evidence['held'] = sorted(set(evidence['held']))
    evidence['adapter_metadata']['review_reasons'] = evidence['held']
    _new(output / 'source.json', {**engine, 'engine': 'kordoc', 'format': 'xls',
         'held': evidence['held'], 'adapter_metadata': evidence['adapter_metadata']})
    _new(output / 'spreadsheet-evidence.json', evidence)
    _new(output / 'legacy-evidence.json', evidence)
    _new(output / 'original.xls', data)
    return evidence


def ppt_records(data, start, end, *, depth=0, counter=None):
    if depth > 64 or not 0 <= start <= end <= len(data):
        _fail('PPT_RECORD_INVALID')
    if counter is None:
        counter = [0]
    result, pos = [], start
    while pos < end:
        if pos + 8 > end:
            _fail('PPT_RECORD_INVALID')
        options, kind, length = struct.unpack_from('<HHI', data, pos)
        stop = pos + 8 + length
        if stop > end:
            _fail('PPT_RECORD_INVALID')
        counter[0] += 1
        if counter[0] > MAX_RECORDS:
            _fail('LEGACY_RESOURCE_LIMIT')
        record = {'offset': pos, 'kind': kind, 'instance': options >> 4,
                  'payload': memoryview(data)[pos + 8:stop], 'children': []}
        if options & 15 == 15:
            record['children'] = ppt_records(data, pos + 8, stop, depth=depth + 1, counter=counter)
        result.append(record)
        pos = stop
    return result


def _ppt_record(data, offset, kind=None):
    if offset < 0 or offset + 8 > len(data):
        _fail('PPT_RECORD_INVALID')
    length = struct.unpack_from('<I', data, offset + 4)[0]
    records = ppt_records(data, offset, offset + 8 + length)
    record = records[0]
    if kind is not None and record['kind'] != kind:
        _fail('PPT_RECORD_INVALID')
    return record


def _walk(records):
    for record in records:
        yield record
        yield from _walk(record['children'])


def _texts(records, budget=None):
    fragments = []
    if budget is None:
        budget=[0]
    for record in _walk(records):
        if record['kind'] not in {4000, 4008}:
            continue
        if len(record['payload']) > 2 * min(MAX_BYTES,MAX_PROJECTED_TEXT_BYTES):
            _fail('LEGACY_RESOURCE_LIMIT')
        try:
            text = bytes(record['payload']).decode('utf-16le' if record['kind'] == 4000 else 'latin1')
        except UnicodeDecodeError:
            _fail('PPT_TEXT_INVALID')
        if text.endswith('\0'):
            text = text[:-1]
        budget[0] += len(text.encode('utf-8'))
        if budget[0] > min(MAX_BYTES,MAX_PROJECTED_TEXT_BYTES):
            _fail('LEGACY_RESOURCE_LIMIT')
        # Preserve the stored paragraphs; no textbox or run combination.
        fragments.append({'record_offset': record['offset'], 'record_type': record['kind'], 'text': text, 'raw_text_hex': bytes(record['payload']).hex(),
                          'paragraphs': text.split('\r')})
    return fragments


def _blip_budget(record, budget):
    """Aggregate native image expansion, including inline BSE metafiles."""
    payload=record['payload']
    expanded=len(payload)
    if record['kind'] in {0xf01a, 0xf01b, 0xf01c}:
        skips={0x3d4:16,0x3d5:32,0x216:16,0x217:32,0x542:16,0x543:32}
        skip=skips.get(record['instance'])
        if skip is None or len(payload)<skip+34:
            _fail('PPT_METAFILE_UNVERIFIED')
        expanded=struct.unpack_from('<I',payload,skip)[0]
        saved=struct.unpack_from('<I',payload,skip+28)[0]
        if expanded>MAX_BYTES or saved>MAX_BYTES or len(payload)!=skip+34+saved or budget[0]+expanded>MAX_BYTES:
            _fail('LEGACY_RESOURCE_LIMIT')
        compression=payload[skip+32]
        if compression==0:
            try:
                decoder=zlib.decompressobj()
                raw=decoder.decompress(payload[skip+34:],expanded+1)
            except zlib.error:
                _fail('PPT_METAFILE_INVALID')
            if len(raw)>expanded or decoder.unconsumed_tail or not decoder.eof or decoder.unused_data or len(raw)!=expanded:
                _fail('PPT_METAFILE_INVALID')
        elif compression!=0xfe or saved!=expanded:
            _fail('PPT_METAFILE_UNVERIFIED')
    budget[0]+=expanded
    if budget[0]>MAX_BYTES:
        _fail('LEGACY_RESOURCE_LIMIT')


def parse_ppt(data):
    streams = compound_streams(data)
    if {'EncryptedPackage', 'EncryptionInfo'} & streams.keys():
        _fail('DOCUMENT_ENCRYPTED')
    ppt = streams.get('PowerPoint Document')
    current = streams.get('Current User')
    if ppt is None or current is None:
        _fail('PPT_CURRENT_STATE_UNAVAILABLE')
    # Validate physical records before the native parser sees stale edits as
    # well. Padding is allowed only when the entire remaining tail is zero.
    pos, physical_count, image_budget = 0, 0, [0]
    while pos < len(ppt):
        if ppt[pos:pos+8] == b'\0'*8:
            if any(ppt[pos:]):
                _fail('PPT_RECORD_INVALID')
            break
        record = _ppt_record(ppt, pos)
        for child in _walk([record]):
            physical_count+=1
            if physical_count>MAX_RECORDS:
                _fail('LEGACY_RESOURCE_LIMIT')
            if child['kind']==0xf007:
                payload=child['payload']
                if len(payload)<36:
                    _fail('PPT_DRAWING_PROPERTY_INVALID')
                name_size=payload[33]
                inline=payload[36+name_size:]
                if inline:
                    blip=_ppt_record(inline,0)
                    if blip['kind'] not in {0xf01a,0xf01b,0xf01c,0xf01d,0xf01e,0xf01f,0xf029}:
                        _fail('PPT_METAFILE_UNVERIFIED')
                    _blip_budget(blip,image_budget)
        pos+=8+len(record['payload'])
    pictures_stream=streams.get('Pictures',b'')
    pos=0
    while pos<len(pictures_stream):
        if pictures_stream[pos:pos+8]==b'\0'*8:
            if any(pictures_stream[pos:]):
                _fail('PPT_RECORD_INVALID')
            break
        record=_ppt_record(pictures_stream,pos)
        _blip_budget(record,image_budget)
        pos+=8+len(record['payload'])
    cu = _ppt_record(current, 0, 4086)['payload']
    if len(cu) < 16:
        _fail('PPT_CURRENT_STATE_UNAVAILABLE')
    token = struct.unpack_from('<I', cu, 4)[0]
    if token == 0xf3d1c4df:
        _fail('DOCUMENT_ENCRYPTED')
    if token != 0xe391c05f:
        _fail('PPT_CURRENT_STATE_UNAVAILABLE')
    edit_offset = struct.unpack_from('<I', cu, 8)[0]
    mapping, seen, doc_id = {}, set(), None
    # Newest mapping wins. Older edits are traversed only to fill missing IDs;
    # stale physical slides never become part of the active slide list.
    while edit_offset:
        if edit_offset in seen or len(seen) >= 4096:
            _fail('PPT_PERSIST_INVALID')
        seen.add(edit_offset)
        edit = _ppt_record(ppt, edit_offset, 4085)['payload']
        if len(edit) < 28:
            _fail('PPT_PERSIST_INVALID')
        previous, directory, this_doc_id = struct.unpack_from('<III', edit, 8)
        if doc_id is None:
            doc_id = this_doc_id
        directory_record = _ppt_record(ppt, directory)
        if directory_record['kind'] not in {6001, 6002}:
            _fail('PPT_PERSIST_INVALID')
        payload, pos = directory_record['payload'], 0
        edit_ids = set()
        while pos < len(payload):
            if pos + 4 > len(payload):
                _fail('PPT_PERSIST_INVALID')
            packed = struct.unpack_from('<I', payload, pos)[0]
            first, count = packed & 0xfffff, packed >> 20
            pos += 4
            if not count or pos + 4 * count > len(payload):
                _fail('PPT_PERSIST_INVALID')
            for i in range(count):
                pid = first + i
                offset = struct.unpack_from('<I', payload, pos + i * 4)[0]
                if pid in edit_ids or offset >= len(ppt):
                    _fail('PPT_PERSIST_INVALID')
                edit_ids.add(pid)
                mapping.setdefault(pid, offset)
            pos += 4 * count
        edit_offset = previous
    if doc_id not in mapping:
        _fail('PPT_CURRENT_STATE_UNAVAILABLE')
    document = _ppt_record(ppt, mapping[doc_id], 1000)
    if any(r['kind'] == 12052 for r in _walk(document['children'])):
        _fail('DOCUMENT_ENCRYPTED')
    listings = [r for r in document['children'] if r['kind'] == 4080 and r['instance'] == 0]
    if len(listings) != 1:
        _fail('PPT_SLIDE_LIST_UNAVAILABLE')
    groups, group = [], None
    for record in listings[0]['children']:
        if record['kind'] == 1011:
            if len(record['payload']) < 20:
                _fail('PPT_SLIDE_LIST_INVALID')
            pid = struct.unpack_from('<I', record['payload'])[0]
            slide_id = struct.unpack_from('<I', record['payload'], 12)[0]
            group = {'persist_id': pid, 'source_slide_id': slide_id, 'list_records': []}
            groups.append(group)
        elif group is not None:
            group['list_records'].append(record)
    if not groups or len(groups) > MAX_SLIDES or len({g['persist_id'] for g in groups}) != len(groups):
        _fail('PPT_SLIDE_LIST_INVALID')
    slides, text_budget = [], [0]
    for ordinal, group in enumerate(groups, 1):
        if group['persist_id'] not in mapping:
            _fail('PPT_SLIDE_LIST_INVALID')
        offset = mapping[group['persist_id']]
        slide = _ppt_record(ppt, offset, 1006)
        list_text = _texts(group.pop('list_records'),text_budget)
        nested_text = _texts(slide['children'],text_budget)
        # OutlineTextRefAtom references list text. Avoid guessing a merge of
        # two representations when both contain text and references exist.
        has_refs = any(r['kind'] == 3998 for r in _walk(slide['children']))
        if list_text and nested_text and has_refs:
            _fail('PPT_TEXT_REFERENCE_AMBIGUOUS')
        fragments = list_text + nested_text
        pictures = set()
        for record in _walk(slide['children']):
            if record['kind'] != 0xf00b:
                continue
            count = record['instance']
            if count * 6 > len(record['payload']):
                _fail('PPT_DRAWING_PROPERTY_INVALID')
            for index in range(count):
                property_id, value = struct.unpack_from('<HI', record['payload'], index * 6)
                if property_id & 0x3fff == 260 and property_id & 0x4000 and not property_id & 0x8000:
                    pictures.add(value)
        slides.append({**group, 'ordinal': ordinal, 'stream_offset': offset, 'fragments': fragments,
                       'source_picture_indices': sorted(pictures)})
    # Blip store entries establish picture IDs; decode only the raw supported
    # image payload boundary and let the installed engine supply image bytes.
    picture_digests = {}
    for store in _walk(document['children']):
        if store['kind'] != 0xf001:
            continue
        entries = [r for r in store['children'] if r['kind'] == 0xf007]
        for index, entry in enumerate(entries, 1):
            p = entry['payload']
            if len(p) < 36:
                _fail('PPT_DRAWING_PROPERTY_INVALID')
            delay = struct.unpack_from('<I', p, 28)[0]
            pictures = streams.get('Pictures', b'')
            if delay == 0xffffffff:
                raw = p[36:]
                if not raw:
                    continue
                blip = _ppt_record(raw, 0)
            elif delay < len(pictures):
                blip = _ppt_record(pictures, delay)
            else:
                continue
            # PNG/JPEG/DIB have UID(s), a single tag byte and raw bytes. An
            # exact SHA against AnyDoc's asset is required before association.
            skips = {0x6e0: 16, 0x6e1: 32, 0x46a: 16, 0x46b: 32, 0x7a8: 16, 0x7a9: 32}
            uid = skips.get(blip['instance'])
            if blip['kind'] in {0xf01d, 0xf01e, 0xf01f} and uid is not None and len(blip['payload']) > uid:
                picture_digests[index] = hashlib.sha256(blip['payload'][uid + 1:]).hexdigest()
    return {'engine': 'anydoc', 'adapter': 'bounded_ppt_persisted_slide_text', 'adapter_version': VERSION,
            'format': 'ppt', 'slides': slides, 'picture_digests': picture_digests,
            'aggregate_image_expansion_bytes': image_budget[0],
            'projected_text_bytes':text_budget[0],
            'resource_limits':{'projected_text_bytes':MAX_PROJECTED_TEXT_BYTES},
            'held': ['ppt_table_cells_linearized_relationship_not_preserved', 'ppt_visual_order_and_diagram_relations_unverified',
                     'ppt_textbytes_legacy_encoding_unverified', 'ppt_master_layout_and_notes_not_extracted'],
            'support': {'content': 'active persisted slide order and stored text paragraphs',
                        'formatting': 'table text retained; row/column/merge and geometry not reconstructed',
                        'images': 'installed AnyDoc assets; same-slide association only for exact verified BSE hashes'},
            'macros_executed': False, 'external_links_followed': False, 'intermediate_conversion': False}


def _raster_header(data, media_type):
    """Header-only size check; never decode compressed raster pixels here."""
    formats={'image/png':'PNG','image/jpeg':'JPEG','image/gif':'GIF','image/bmp':'BMP','image/tiff':'TIFF'}
    expected=formats.get(media_type)
    if expected is None:
        return None
    from PIL import Image
    try:
        with Image.open(io.BytesIO(data),formats=[expected]) as image:
            width,height=image.size
            if image.format!=expected:
                _fail('LEGACY_IMAGE_INVALID')
    except Image.DecompressionBombError:
        _fail('LEGACY_RESOURCE_LIMIT')
    except ValueError:
        raise
    except Exception:
        _fail('LEGACY_IMAGE_INVALID')
    if width<=0 or height<=0 or max(width,height)>MAX_RASTER_DIMENSION or width*height>MAX_RASTER_PIXELS:
        _fail('LEGACY_RESOURCE_LIMIT')
    return {'width':width,'height':height,'pixels':width*height,'method':'Pillow_header_only_no_pixel_decode'}


def convert_ppt(source, output, *, runtime=None):
    source, output = Path(source), Path(output)
    if any((output / name).exists() for name in ('source.md', 'source.json', 'source.kordoc.md', 'source.anydoc.md', 'legacy-evidence.json', 'original.xls', 'original.ppt')):
        raise FileExistsError('LEGACY_OUTPUT_EXISTS')
    if source.stat().st_size > MAX_BYTES:
        _fail('LEGACY_RESOURCE_LIMIT')
    data = source.read_bytes()
    evidence = parse_ppt(data)
    if runtime is None:
        from . import tools
        receipt = tools.active('anydoc')
        if not receipt:
            _fail('ANYDOC_NOT_INSTALLED')
        runtime = Path(receipt['path']) / 'runtime'
    sys.path.insert(0, str(runtime))
    old_bytecode = sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = True
        import anydoc
    finally:
        sys.dont_write_bytecode = old_bytecode
    from .document_worker import serialize, render_document
    native = anydoc.to_document(data, 'ppt')
    native_json = serialize(native)
    structured = {'blocks': [], 'notes': [], 'assets': native_json['assets']}
    paths, asset_digests, total_asset_bytes, total_raster_pixels = {}, {}, 0, 0
    for asset, info in zip(native.assets, structured['assets']):
        ext = {'image/png': '.png', 'image/jpeg': '.jpg', 'image/gif': '.gif', 'image/bmp': '.bmp',
               'image/tiff': '.tiff', 'image/x-wmf': '.wmf', 'image/x-emf': '.emf'}.get(asset.media_type, '.bin')
        total_asset_bytes += len(asset.data)
        if total_asset_bytes > MAX_BYTES:
            _fail('LEGACY_RESOURCE_LIMIT')
        raster=_raster_header(asset.data,asset.media_type)
        if raster:
            total_raster_pixels+=raster['pixels']
            if total_raster_pixels>MAX_RASTER_PIXELS:
                _fail('LEGACY_RESOURCE_LIMIT')
            info['raster_header']=raster
        folder = output / 'source_images'
        folder.mkdir(exist_ok=True, mode=0o700)
        path = 'source_images/asset-' + str(info['id']).zfill(4) + ext
        _new(output / path, asset.data)
        info.update(path=path, bytes=len(asset.data))
        paths[info['id']] = path
        asset_digests.setdefault(hashlib.sha256(asset.data).hexdigest(), []).append(info['id'])
    used = set()
    for slide in evidence['slides']:
        slide['block_start'] = len(structured['blocks'])
        structured['blocks'].append({'kind': 'heading', 'level': 2,
                                    'content': [{'kind': 'text', 'text': '슬라이드 ' + str(slide['ordinal'])}]})
        for fragment in slide['fragments']:
            for paragraph in fragment['paragraphs']:
                if paragraph:
                    structured['blocks'].append({'kind': 'paragraph', 'content': [{'kind': 'text', 'text': paragraph}]})
        associated = []
        for index in slide['source_picture_indices']:
            digest = evidence['picture_digests'].get(index)
            ids = asset_digests.get(digest, [])
            if len(ids) != 1:
                evidence['held'].append('ppt_picture_slide_association_unavailable')
                continue
            asset_id = ids[0]
            if asset_id in associated:
                continue
            associated.append(asset_id)
            used.add(asset_id)
            structured['blocks'].append({'kind': 'paragraph', 'content': [{'kind': 'image',
                'alt': '이 슬라이드의 원본 이미지 — 지면 위치와 설명 연결은 원본 대조 필요',
                'source': {'kind': 'asset', 'asset_id': asset_id}}]})
        slide['asset_ids'] = associated
        slide['block_end_exclusive'] = len(structured['blocks'])
    extra = [info['id'] for info in structured['assets'] if info['id'] not in used]
    if extra:
        evidence['held'].append('ppt_unassociated_images_preserved_in_appendix')
        structured['blocks'].append({'kind': 'heading', 'level': 2, 'content': [{'kind':'text','text':'슬라이드 대응 미확인 원본 이미지'}]})
        for asset_id in extra:
            structured['blocks'].append({'kind':'paragraph','content':[{'kind':'image','alt':'원본 이미지 — 슬라이드 대응 미확인', 'source':{'kind':'asset','asset_id':asset_id}}]})
    markdown, held = render_document(structured, paths)
    evidence['held'] = sorted(set(evidence['held'] + held))
    reference={'method':'independent_ppt_current_persisted_slides_and_stored_text_atoms',
        'fragments':[{'part':'PowerPoint Document/slide-'+str(slide['ordinal']),
            'locator':str(fragment['record_offset'])+':'+str(index),'text':paragraph}
            for slide in evidence['slides'] for fragment in slide['fragments']
            for index,paragraph in enumerate(fragment['paragraphs']) if paragraph],
        'cells':[],'tables':[],
        'images':[{'part':'Pictures/'+str(index),'sha256':digest} for index,digest in evidence['picture_digests'].items()],
        'limitations':evidence['held']}
    evidence['adapter_metadata'] = {'actual_engine':'anydoc', 'adapter':evidence['adapter'], 'ocr_used':False,
        'raster_limits':{'maximum_dimension':MAX_RASTER_DIMENSION,'aggregate_pixels':MAX_RASTER_PIXELS,'header_only_check':True},
        'intermediate_conversion':False, 'support_limits':evidence['support'],
        'source_evidence':'legacy-evidence.json', 'reference':reference,
        'resource_limits':evidence['resource_limits'], 'original_asset':'original.ppt', 'review_reasons':evidence['held']}
    _new(output / 'source.md', markdown)
    _new(output / 'source.anydoc.md', anydoc._anydoc.to_markdown_bytes(data, 'ppt'))
    _new(output / 'source.json', {'engine':'anydoc', 'format':'ppt', 'document':structured,
         'native_document':native_json, 'held':evidence['held'], 'slides':evidence['slides'],
         'adapter_metadata':evidence['adapter_metadata']})
    _new(output / 'slide-map.json', evidence['slides'])
    _new(output / 'legacy-evidence.json', evidence)
    _new(output / 'original.ppt', data)
    return evidence
