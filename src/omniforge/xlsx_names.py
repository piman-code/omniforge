"""Offline XLSX name-list intake; never execute formulas or external links."""
from io import BytesIO
import posixpath
import re
import unicodedata
import zipfile
from xml.etree import ElementTree as ET

MAX_INPUT = 10 * 1024 * 1024
MAX_EXPANDED = 64 * 1024 * 1024
MAX_PART = 32 * 1024 * 1024
MAX_NAMES = 10000
HEADERS = ('이름', '성명')
HEADER_ROWS = 20  # a title or two may sit above the header row
TEMPLATE_NAME = 'OmniForge_이름명단_양식.xlsx'
EXAMPLES = ('홍길동', '허준')  # the names the template shows; a list that still holds them is told so
GUIDE = ('A열 ‘이름’ 아래에 이름을 한 줄에 하나씩 적으세요.',
         '2~3행의 홍길동·허준은 예시예요. 지우고 실제 이름을 적으세요.',
         '저장한 뒤 OmniForge의 [엑셀 명단 올리기]에 올리거나 끌어놓으세요.')
NS = {'m':'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
      'r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
REL = 'http://schemas.openxmlformats.org/package/2006/relationships'


def _error(code):
    from .markdown_privacy import PrivacyError
    raise PrivacyError('MD_BATCH_XLSX_' + code)


def _xml(bundle, name):
    try: raw=bundle.read(name)
    except (KeyError,RuntimeError,zipfile.BadZipFile): _error('INVALID')
    try:
        text=raw.decode('utf-16') if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else raw.decode('utf-8-sig')
    except UnicodeError: _error('XML_UNSAFE')
    if '<!DOCTYPE' in text.upper() or '<!ENTITY' in text.upper() or '\x00' in text: _error('XML_UNSAFE')
    try: return ET.fromstring(text)
    except ET.ParseError: _error('INVALID')


def _text(element):
    return ''.join(t.text or '' for t in element.findall('.//m:t',NS))


def read_report(data):
    """The names of the list in order, and what the reader left out or noticed: how often a name came again,
    which of the template's example names are still in it, and how many names are one letter long."""
    if not isinstance(data,bytes) or not data or len(data)>MAX_INPUT: _error('SIZE')
    try: bundle=zipfile.ZipFile(BytesIO(data))
    except (ValueError,zipfile.BadZipFile): _error('INVALID')
    with bundle:
        entries=bundle.infolist(); names={i.filename for i in entries}
        if len(entries)>512 or len(names)!=len(entries): _error('PACKAGE')
        if sum(i.file_size for i in entries)>MAX_EXPANDED or any(i.file_size>MAX_PART for i in entries): _error('SIZE')
        for info in entries:
            name=info.filename
            if name.startswith('/') or '\\' in name or '..' in name.split('/') or info.flag_bits&1: _error('PACKAGE')
            if name.startswith('xl/externalLinks/') or name.lower().endswith('vbaproject.bin'): _error('EXTERNAL_CONTENT')
            if name.endswith('.rels'):
                for rel in _xml(bundle,name):
                    # A hyperlink in a cell is never followed: only the text of the name column is read.
                    if rel.get('TargetMode')=='External' and not (rel.get('Type') or '').endswith('/relationships/hyperlink'): _error('EXTERNAL_CONTENT')
        book=_xml(bundle,'xl/workbook.xml')
        first=book.find('m:sheets/m:sheet',NS)
        if first is None: _error('SHEET_MISSING')
        rid=first.get('{'+NS['r']+'}id')
        targets={r.get('Id'):r.get('Target') for r in _xml(bundle,'xl/_rels/workbook.xml.rels')}
        target=targets.get(rid,'')
        if not target or ':' in target or '\\' in target or '..' in target.split('/'): _error('PACKAGE')
        if target.startswith('/'):
            if not target.startswith('/xl/worksheets/'): _error('PACKAGE')
            path=posixpath.normpath(target[1:])
        else: path=posixpath.normpath(posixpath.join('xl',target))
        if not path.startswith('xl/worksheets/') or path not in names: _error('PACKAGE')
        shared=[]
        if 'xl/sharedStrings.xml' in names:
            for si in _xml(bundle,'xl/sharedStrings.xml').findall('m:si',NS):
                shared.append(_text(si))
                if len(shared)>100000: _error('SIZE')
        sheet=_xml(bundle,path); column=None; result=[]; seen=set(); rows=0; filled=0; duplicates=0
        for row in sheet.findall('m:sheetData/m:row',NS):
            rows+=1
            if rows>100002: _error('SIZE')
            values=[]
            for cell in row.findall('m:c',NS):
                ref=cell.get('r',''); match=re.fullmatch(r'([A-Z]{1,3})[1-9][0-9]*',ref)
                if not match: _error('CELL_INVALID')
                cell_column=match.group(1)
                if column is not None and cell_column!=column: continue
                if cell.find('m:f',NS) is not None:
                    if column is not None: _error('FORMULA_IN_NAME')
                    continue
                typ=cell.get('t',''); value=cell.find('m:v',NS)
                if typ=='inlineStr': text=_text(cell)
                elif typ=='s':
                    try:
                        if value is None or not re.fullmatch(r'[0-9]+',value.text or ''): _error('CELL_INVALID')
                        text=shared[int(value.text)]
                    except (AttributeError,ValueError,IndexError,TypeError): _error('CELL_INVALID')
                elif typ in ('str',''): text=value.text if value is not None else ''
                else: text=''
                text=unicodedata.normalize('NFC',(text or '').strip().lstrip('\ufeff'))
                values.append((cell_column,text))
            if column is None:
                headers=[c for c,t in values if t in HEADERS]
                if headers:
                    if len(headers)!=1: _error('HEADER_INVALID')
                    column=headers[0]
                elif any(t for c,t in values):
                    filled+=1
                    if filled>=HEADER_ROWS: _error('HEADER_REQUIRED')
                continue
            for c,text in values:
                if not text: continue
                if len(text.encode())>256 or any(ord(ch)<32 for ch in text): _error('NAME_INVALID')
                if text in seen: duplicates+=1
                else:
                    seen.add(text);result.append(text)
                    if len(result)>MAX_NAMES: _error('NAME_LIMIT')
        if column is None: _error('HEADER_REQUIRED')
        if not result: _error('NAMES_EMPTY')
        return {'names':result,'duplicates':duplicates,'examples':[n for n in EXAMPLES if n in seen],'short':sum(1 for n in result if len(n)==1)}


def read_names(data):
    return read_report(data)['names']


def template_bytes():
    parts={
    '[Content_Types].xml':'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>',
    '_rels/.rels':'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
    'xl/workbook.xml':'<workbook xmlns="'+NS['m']+'" xmlns:r="'+NS['r']+'"><sheets><sheet name="이름 명단" sheetId="1" r:id="rId1"/></sheets></workbook>',
    'xl/_rels/workbook.xml.rels':'<Relationships xmlns="'+REL+'"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
    'xl/worksheets/sheet1.xml':'<worksheet xmlns="'+NS['m']+'"><cols><col min="1" max="1" width="18" customWidth="1"/><col min="3" max="3" width="64" customWidth="1"/></cols><sheetData>'+''.join('<row r="%d"><c r="A%d" t="inlineStr"><is><t>%s</t></is></c><c r="C%d" t="inlineStr"><is><t>%s</t></is></c></row>'%(n,n,name,n,note) for n,(name,note) in enumerate(zip(('이름',)+EXAMPLES,GUIDE),1))+'</sheetData></worksheet>'}
    out=BytesIO()
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as bundle:
        for path,xml in parts.items(): bundle.writestr(path,xml.encode('utf-8'))
    return out.getvalue()

def save_template(folder):
    """Write the name-list template into the downloads folder under its plain name and return the path.
    A file already there is never overwritten: the same bytes are reused, anything else gets ' (2)', ' (3)'…"""
    import os
    from pathlib import Path
    folder=Path(folder); folder.mkdir(parents=True,exist_ok=True); data=template_bytes()
    stem,suffix=TEMPLATE_NAME.rsplit('.',1)
    for number in range(1,100):
        path=folder/(TEMPLATE_NAME if number==1 else stem+' ('+str(number)+').'+suffix)
        try:
            fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        except FileExistsError:
            try:
                if path.is_file() and not path.is_symlink() and path.stat().st_size==len(data) and path.read_bytes()==data: return path
            except OSError: pass
            continue
        with os.fdopen(fd,'wb') as out: out.write(data)
        return path
    _error('TEMPLATE_SAVE')

names_from_xlsx=read_names
template_xlsx=template_bytes
