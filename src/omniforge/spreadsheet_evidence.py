"""Literal XLSX values/styles and converter displays, without recalculation.

Source cell addresses and API-grid positions are kept separate: an engine may
trim blank structure or format numbers. A textual match is not a value oracle.
"""
import posixpath
import html
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from urllib.parse import urlsplit
from . import xlsx_source

def _position(address):
    match=re.fullmatch(r'([A-Z]{1,3})([1-9][0-9]{0,6})',str(address))
    if not match:raise ValueError('XLSX_CELL_ADDRESS_INVALID')
    col=0
    for c in match[1]:col=col*26+ord(c)-64
    row=int(match[2])
    if col>16384 or row>1048576:raise ValueError('XLSX_CELL_ADDRESS_INVALID')
    return row,col

def _range_contains(reference,address):
    pair=str(reference).split(':')
    if len(pair)==1:pair*=2
    if len(pair)!=2:raise ValueError('XLSX_FORMULA_RANGE_INVALID')
    a,b=map(_position,pair);p=_position(address)
    if a[0]>b[0] or a[1]>b[1]:raise ValueError('XLSX_FORMULA_RANGE_INVALID')
    return a[0]<=p[0]<=b[0] and a[1]<=p[1]<=b[1]

def _formula_relations(cells):
    """Associate explicit package groups; never invent expanded follower text."""
    shared={};arrays=[];addresses=set()
    for cell in cells:
        _position(cell['address'])
        if cell['address'] in addresses:raise ValueError('XLSX_CELL_ADDRESS_DUPLICATE')
        addresses.add(cell['address'])
        attrs=cell['formula_attributes'] or {}
        if attrs.get('t')=='shared' and cell['formula'] is not None:
            shared.setdefault(attrs.get('si'),[]).append(cell)
        if attrs.get('t')=='array':arrays.append(cell)
    if len(cells)*len(arrays)>1000000:raise ValueError('XLSX_FORMULA_GROUP_RESOURCE_LIMIT')
    for cell in cells:
        attrs=cell['formula_attributes'] or {};reasons=[]
        relation={'literal_formula_text_present':cell['formula'] is not None,'expanded_formula':None,'formula_evaluated':False}
        if attrs.get('t') not in (None,'normal','shared','array'):reasons.append('XLSX_FORMULA_KIND_NOT_RECONSTRUCTED')
        if attrs.get('t')=='array' and cell['formula'] is None:reasons.append('XLSX_ARRAY_FORMULA_LITERAL_MISSING')
        if attrs.get('t')=='shared':
            candidates=shared.get(attrs.get('si'),[]) if attrs.get('si') is not None else []
            if len(candidates)!=1:reasons.append('XLSX_SHARED_FORMULA_ANCHOR_MISSING_OR_AMBIGUOUS')
            else:
                anchor=candidates[0]
                try:within=_range_contains((anchor['formula_attributes'] or {}).get('ref'),cell['address'])
                except ValueError:within=False
                if not within:reasons.append('XLSX_SHARED_FORMULA_RANGE_INVALID')
                else:relation['shared_anchor']={'address':anchor['address'],'formula':anchor['formula'],'attributes':anchor['formula_attributes']}
            if cell['formula'] is None:reasons.append('XLSX_SHARED_FOLLOWER_LITERAL_FORMULA_NOT_STORED')
        if cell['is_formula'] and not cell['cached_value_present']:reasons.append('XLSX_FORMULA_CACHE_ABSENT')
        array_refs=[]
        for anchor in arrays:
            try:within=_range_contains((anchor['formula_attributes'] or {}).get('ref'),cell['address'])
            except ValueError:
                if anchor is cell:reasons.append('XLSX_ARRAY_FORMULA_RANGE_INVALID')
                continue
            if within:array_refs.append({'anchor':anchor['address'],'range':anchor['formula_attributes']['ref'],'formula':anchor['formula']})
        if array_refs:relation['array_ranges']=array_refs
        if len(array_refs)>1:reasons.append('XLSX_ARRAY_FORMULA_RANGE_AMBIGUOUS')
        cell['formula_source_relation']=relation;cell['formula_review_reasons']=reasons

def iter_spreadsheet_appendix(evidence):
    """Human-readable literal source ledger, separate from converter displays."""
    def literal(value):
        raw=json.dumps(value,ensure_ascii=False,separators=(',',':'))
        return '<code>'+html.escape(raw,quote=False).replace('|','&#124;')+'</code>'
    lines=['','## 셀 값·수식 원문 부록','',
        '아래는 원본 패키지의 시트·셀 주소에 저장된 값과 수식입니다. 위 변환기 표의 행·열과 대응한다고 가정하지 않습니다. 저장 캐시는 마지막 저장 결과이며 재계산하지 않았습니다. 매크로·외부 참조는 실행하거나 따라가지 않습니다.',
        '', '날짜 체계: '+literal(evidence.get('date_system'))+' · 숫자·날짜·통화·백분율의 화면 표시를 원문 값으로 바꾸지 않습니다.','']
    yield from lines
    total=0
    for sheet in evidence['source_sheets']:
        yield from ['시트 '+literal(sheet['name'])+' · 원문 part '+literal(sheet['part'])+' · 상태 '+literal(sheet['state']),
                '', '병합 범위: '+literal(sheet['merged_ranges']),'',
                '| 원문 셀 | 원문 값/저장 캐시 | 값 형식·표시 형식 | 원문 수식·속성 | 원문 연결·확인 필요 |',
                '| --- | --- | --- | --- | --- |']
        for cell in sheet['cells']:
            source={'type':cell['source_type'],'numFmtId':cell['number_format_id'],'customFormat':cell['custom_format_code']}
            formula={'text':cell['formula'],'attributes':cell['formula_attributes'],'cache_present':cell['cached_value_present']}
            relation={**cell['formula_source_relation'],'review_reasons':cell['formula_review_reasons']}
            line='| '+literal(cell['address'])+' | '+literal(cell['literal_value'])+' | '+literal(source)+' | '+literal(formula)+' | '+literal(relation)+' |'
            total+=len(line.encode())
            if total>32*1024*1024:raise ValueError('SPREADSHEET_APPENDIX_RESOURCE_LIMIT')
            yield line
        yield ''
    yield from ['공유 follower에 직접 수식 문자열이 없으면 원문 anchor 식과 범위를 별도로 표시합니다. 배열 범위 연결도 원문 메타데이터이며 각 셀의 새 계산식·값을 만들어내지 않습니다.',
            '', '[기계가 읽는 원문 근거](spreadsheet-evidence.json)','']


def spreadsheet_appendix(evidence):
    return '\n'.join(iter_spreadsheet_appendix(evidence))


def write_spreadsheet_appendix(path, evidence):
    """Exclusive sidecar publication; no whole-cell-ledger string in memory."""
    import os
    with Path(path).open('x', encoding='utf-8') as stream:
        first = True
        for line in iter_spreadsheet_appendix(evidence):
            if not first:
                stream.write('\n')
            stream.write(line)
            first = False
        stream.flush()
        os.fsync(stream.fileno())


def spreadsheet_evidence(path, document):
    def local(tag): return tag.rsplit('}', 1)[-1]
    def text(value):
        if isinstance(value, list): return ''.join(text(v) for v in value)
        if not isinstance(value, dict): return ''
        if value.get('kind') in {'text', 'math', 'code_block'}: return value.get('text') or ''
        return ''.join(text(v) for k,v in value.items() if k in {'content','blocks','items'})
    with xlsx_source.package(path) as z:
        def xml(name):
            if z.getinfo(name).file_size > 16*1024*1024: raise ValueError('SOURCE_PACKAGE_RESOURCE_LIMIT')
            return ET.fromstring(z.read(name))
        workbook = xml('xl/workbook.xml')
        date1904 = any(local(n.tag)=='workbookPr' and n.get('date1904') in {'1','true'} for n in workbook)
        relationships = {}
        for node in xml('xl/_rels/workbook.xml.rels'):
            target = node.get('Target','')
            if node.get('TargetMode') == 'External' or urlsplit(target).scheme or '\\' in target: continue
            part = target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join('xl',target))
            if not part.startswith('xl/') or '..' in part.split('/'): continue
            relationships[node.get('Id')] = part
        shared=xlsx_source.shared_strings(z)
        formats,styles={},[]
        if 'xl/styles.xml' in z.namelist():
            root=xml('xl/styles.xml')
            formats={int(n.get('numFmtId')):n.get('formatCode') for n in root.iter() if local(n.tag)=='numFmt'}
            group=next((n for n in root if local(n.tag)=='cellXfs'),None)
            if group is not None: styles=[dict(n.attrib) for n in group]
        sheets=[]
        for sheet in workbook.iter():
            if local(sheet.tag)!='sheet':continue
            rid=next((v for k,v in sheet.attrib.items() if local(k)=='id'),None)
            part=relationships.get(rid)
            if not part or part not in z.namelist():raise ValueError('XLSX_SHEET_RELATIONSHIP_INVALID')
            source_sheet=xlsx_source.sheet(z,part,shared);cells=[]
            for source_cell in source_sheet['cells']:
                style_index=int(source_cell['style_index'])
                if style_index < 0 or (styles and style_index >= len(styles)):
                    raise ValueError('INVALID_CELL_STYLE_REFERENCE')
                style=styles[style_index] if style_index<len(styles) else None
                fmt_id=int(style.get('numFmtId','0')) if style else None
                cells.append({**source_cell,'style_index':style_index,'style':style,
                    'number_format_id':fmt_id,'custom_format_code':formats.get(fmt_id),
                    'original_display_string':None,'original_display_status':'not_available_in_source_xml'})
                if len(cells)>100000:raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
            _formula_relations(cells)
            sheets.append({'ordinal':len(sheets)+1,'name':sheet.get('name'),'part':part,
                'state':sheet.get('state','visible'),'cells':cells,
                'merged_ranges':source_sheet['merged_ranges'],
                'blank_style_summary':source_sheet['blank_style_summary']})
    observed=[];current=None
    for block in document.get('document',{}).get('blocks',[]):
        if block.get('kind')=='heading':current=text(block)
        elif block.get('kind')=='table':
            grid=block['table']['grid'];origins=[]
            for row,slots in enumerate(grid):
                for col,slot in enumerate(slots):
                    if slot.get('kind')!='origin':continue
                    cell=slot['cell'];origins.append({'api_row_0based':row,'api_col_0based':col,
                        'row_span':cell['row_span'],'col_span':cell['col_span'],'converter_display_string':text(cell['blocks'])})
            observed.append({'sheet_heading':current,'grid_rows':len(grid),'grid_cols':max(map(len,grid),default=0),
                'cells':origins,'coordinate_status':'API grid positions; source-cell correspondence is not assumed'})
    return {'method':'literal_xlsx_package_values_styles_and_separate_converter_displays',
        'date_system':'1904' if date1904 else '1900','source_sheets':sheets,'converter_tables':observed,
        'formula_recalculated':False,'source_values_changed':False,
        'summary':{'status':'source_values_and_converter_displays_saved_separately',
            'source_sheets':len(sheets),'converter_tables':len(observed),
            'sheet_heading_order_matches': [s['name'] for s in sheets]==[t['sheet_heading'] for t in observed],
            'source_cells':sum(len(s['cells']) for s in sheets),
            'formula_cells':sum(c['is_formula'] for s in sheets for c in s['cells']),
            'formulas_without_cached_values':sum(c['is_formula'] and not c['cached_value_present'] for s in sheets for c in s['cells']),
            'original_display_strings_verified':False,'formula_recalculated':False},
        'limitations':['Raw values/cached values are not formatted display strings.',
            'No original application-screen check or number/date formatter is inferred.',
            'Cell styles include IDs/custom codes; built-in formats depend on application and locale.',
            'Literal formula text/attributes/cache and explicit shared/array source groups are retained without evaluation or expanded follower formulas.',
            'Style-only blank cells are not expanded; source XML and canonical blank-cell record hashes bind their summary to the preserved source copy.',
            'Blank-grid trimming and numeric display differences remain separate review issues.']}
