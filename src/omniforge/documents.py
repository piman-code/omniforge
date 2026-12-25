"""Format adapters sharing the existing safe queue, publication and PDF core."""
from collections import Counter
import datetime
import hashlib
from html.parser import HTMLParser
import json
import os
import posixpath
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from urllib.parse import urlsplit

from . import convert as core, tools
from .process import Cancelled, run_process
from .quality import check_assets, markdown_body, normalized, text_metrics
from .source_formats import detect_source_format
from .png_regions import validate_ocr_mode

EXTENSIONS = frozenset({'.pdf', '.hwp', '.hwpx', '.ppt', '.pptx', '.xls', '.xlsx', '.png', '.doc', '.docx', '.txt', '.rtf', '.odt', '.ods', '.odp', '.epub', '.csv', '.md', '.markdown', '.html', '.htm'})
OFFICE = frozenset({'.doc', '.docx', '.ppt', '.pptx', '.xlsx'})
RESULT_SCHEMA = 'omniforge.document.v1'


def select_source(source, *, source_root=None):
    path = core.safe_path(Path(source), Path(source_root) if source_root is not None else core.DATA_ROOT)
    if path.suffix.lower() not in EXTENSIONS or not path.is_file():
        raise ValueError('SUPPORTED_DOCUMENT_REQUIRED')
    return path


def _runtime(source, detection=None):
    detected = (detection or detect_source_format(source))['detected_format']
    if detected=='md':
        return {'id':'local-md','name':'Local Markdown preservation adapter','version':'1','path':str(core.PROJECT),
                'executables':[{'path':sys.executable}],'adapter':'markdown-passthrough','python_version':sys.version.split()[0]}
    if detected=='html':
        return {'id':'local-html','name':'Local HTML adapter','version':'1','path':str(core.PROJECT),
                'executables':[{'path':sys.executable}],'adapter':'html-markdown','python_version':sys.version.split()[0]}
    if detected=='txt':
        return {'id':'local-txt','name':'Local strict text adapter','version':'1','path':str(core.PROJECT),
                'executables':[{'path':sys.executable}],'adapter':'strict-text','python_version':sys.version.split()[0]}
    if detected in {'png', 'ppt'}:
        if detected == 'png':
            from .png_ocr import probe_engine
            probe = probe_engine()
            name, version = 'Tesseract', probe.get('version', 'unavailable')
        else:
            import importlib.metadata
            receipt = tools.active('anydoc')
            if receipt is None:
                raise FileNotFoundError('EXISTING_CONVERTER_MISSING')
            importlib.metadata.version('olefile')
            return {**receipt, 'name': 'AnyDoc + saved PPT records', 'adapter': 'legacy-ppt'}
        return {'id': 'local-' + detected, 'name': name, 'version': version,
                'path': str(core.PROJECT), 'probe': probe,
                'executables': [{'path': sys.executable}]}
    engine = 'kordoc' if detected in {'hwp', 'hwpx', 'hwp3', 'xls'} else 'anydoc'
    if detected not in {'hwp', 'hwpx', 'hwp3', 'xls', 'doc', 'docx', 'pptx', 'xlsx', 'encrypted_ooxml', 'rtf', 'odt', 'ods', 'odp', 'epub', 'csv'}:
        raise ValueError('UNSUPPORTED_FORMAT')
    receipt = tools.active(engine)
    if receipt is None:
        raise FileNotFoundError('EXISTING_CONVERTER_MISSING')
    return {**receipt, 'adapter': 'legacy-xls'} if detected == 'xls' else receipt


def conversion_profile(source, *, detection=None, ocr_mode='basic', markdown_with_html=False, source_root=None):
    from .source_image import profile as preservation_profile
    ocr_mode = validate_ocr_mode(ocr_mode)
    if type(markdown_with_html) is not bool:
        raise ValueError('CONVERSION_OPTIONS_INVALID')
    if Path(source).suffix.lower() == '.pdf':
        return core.conversion_profile(source, markdown_with_html=markdown_with_html)
    detection = detection or detect_source_format(source)
    receipt = _runtime(source, detection)
    receipt_hash = hashlib.sha256(json.dumps(receipt, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    modules = ['documents.py', 'source_formats.py', 'quality.py', 'spreadsheet_evidence.py', 'source_image.py', 'bounded_output.py', 'native_inspection.py', 'native_inspection_worker.py']
    if detection['detected_format'] in {'rtf','odt','ods','odp','epub','csv'}:
        modules += ['engine_extensions.py','own_engine_worker.py','engine_extension_reference.py','process.py']
    if detection['detected_format'] == 'pptx':
        modules += ['office_text_recovery.py']
    if detection['detected_format'] == 'xlsx':
        modules += ['xlsx_source.py']
    if detection['detected_format'] in {'hwp','hwpx'}:
        modules += ['hancom_inventory.py']
    if detection['detected_format'] == 'hwpx':
        modules += ['hwpx_source_order.py', 'hwpx_headers.mjs', 'hwp_tables.mjs']
    if detection['detected_format'] == 'hwp':
        modules += ['hwp_reference.py', 'hwp_tables.mjs', 'hwp_headers.mjs', 'hwp_equations.mjs']
    if detection['detected_format'] in {'txt','md','html'}:
        modules += ['local_document_worker.py']
        if detection['detected_format']=='md':modules += ['markdown_passthrough.py','markdown_links.py']
        if detection['detected_format']=='html':modules += ['html_markdown.py']
    elif detection['detected_format'] == 'png':
        modules += ['png_ocr.py', 'png_regions.py', 'local_document_worker.py']
    elif detection['detected_format'] in {'ppt', 'xls'}:
        modules += ['legacy_office.py', 'local_document_worker.py', 'legacy_kordoc_worker.mjs']
    else:
        modules += ['kordoc_worker.mjs', 'hwpx_tables.mjs'] if receipt['id'] == 'kordoc' else ['document_worker.py']
    markdown_options = {}
    if detection['detected_format'] == 'md':
        from .markdown_passthrough import inventory
        markdown_options = {'markdown_dependency_sha256': inventory(source, source_root)['sha256'], 'markdown_preserved': True}
    return {'schema': RESULT_SCHEMA,
            'engine': {'name': receipt.get('name') or ('Kordoc' if receipt['id'] == 'kordoc' else 'AnyDoc'),
                       'version': receipt['version'], 'receipt_sha256': receipt_hash},
            'options': {'format': detection['detected_format'], 'original_extension': detection['original_extension'], 'ocr': detection['detected_format'] == 'png',
                        'hosted_ocr': False, 'model_download': False,
                        'source_image_preservation': preservation_profile(),
                        'presentation_revision': 'canonical-grid-assets-bounded-v2',
                        'markdown_with_html': markdown_with_html,
                        **({'text_encoding_policy':'strict-bom-utf8-korean-v1','literal_text_preserved':True} if detection['detected_format']=='txt' else {}),
                        **({'html_policy':'no-fetch-no-script-v2','remote_resources_fetched':False} if detection['detected_format']=='html' else {}),
                        **markdown_options,
                        **({'ocr_mode': ocr_mode} if detection['detected_format'] == 'png' else {})},
            'implementation_sha256': {name: core.digest(core.PROJECT / 'omniforge' / name) for name in modules}}


def supplement_xlsx_images(source, payload, markdown, *, detected_format=None):
    """Preserve source images AnyDoc does not expose, with explicit provenance.

    Only worksheet→drawing→embedded-image relationships count. No original
    positioning is invented: this is a labelled appendix with literal anchors.
    External targets and unrecognised payloads remain unverified.
    """
    if (detected_format or source.suffix.lower()[1:]) != 'xlsx' or not zipfile.is_zipfile(source):
        return markdown, []
    supplements = []
    existing_hashes = {core.digest(p) for p in (payload / 'source_images').glob('*') if p.is_file()}
    def target(base, relative):
        if not relative or urlsplit(relative).scheme or relative.startswith('/') or '\\' in relative:
            return None
        value = posixpath.normpath(posixpath.join(posixpath.dirname(base), relative))
        return None if value == '..' or value.startswith('../') else value
    def relationships(archive, part):
        name = posixpath.join(posixpath.dirname(part), '_rels', posixpath.basename(part) + '.rels')
        if name not in archive.namelist():
            return {}
        return {n.get('Id'): target(part, n.get('Target')) for n in ET.fromstring(archive.read(name))
                if n.get('TargetMode') != 'External'}
    with zipfile.ZipFile(source) as archive:
        for sheet in archive.namelist():
            if not re.fullmatch(r'xl/worksheets/sheet\d+\.xml', sheet):
                continue
            sheet_rels = relationships(archive, sheet)
            for drawing in ET.fromstring(archive.read(sheet)).iter():
                if drawing.tag.rsplit('}', 1)[-1] != 'drawing':
                    continue
                relationship_id = next((v for k, v in drawing.attrib.items() if k.rsplit('}', 1)[-1] == 'id'), None)
                drawing_part = sheet_rels.get(relationship_id)
                if not drawing_part or drawing_part not in archive.namelist():
                    continue
                drawing_rels = relationships(archive, drawing_part)
                for anchor_index, anchor in enumerate(ET.fromstring(archive.read(drawing_part))):
                    start = next((n for n in anchor if n.tag.rsplit('}', 1)[-1] == 'from'), None)
                    coordinate = {n.tag.rsplit('}', 1)[-1]: n.text for n in start} if start is not None else {}
                    for blip in anchor.iter():
                        if blip.tag.rsplit('}', 1)[-1] != 'blip':
                            continue
                        rid = next((v for k, v in blip.attrib.items() if k.rsplit('}', 1)[-1] == 'embed'), None)
                        image_part = drawing_rels.get(rid)
                        if not image_part or image_part not in archive.namelist():
                            continue
                        data = archive.read(image_part)
                        image_hash = hashlib.sha256(data).hexdigest()
                        if image_hash in existing_hashes:
                            continue
                        extension = Path(image_part).suffix.lower()
                        if extension not in {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tiff', '.tif', '.webp'}:
                            continue
                        try:
                            import pymupdf
                            image = pymupdf.Pixmap(data)
                            if image.width <= 0 or image.height <= 0:
                                continue
                        except Exception:
                            continue
                        (payload / 'source_images').mkdir(mode=0o700, exist_ok=True)
                        relative = 'source_images/source-media-' + str(len(supplements)).zfill(4) + extension
                        core.write_new(payload / relative, data)
                        supplements.append({'path': relative, 'source_sheet_part': sheet, 'source_drawing_part': drawing_part,
                                            'source_image_part': image_part, 'source_anchor_index': anchor_index,
                                            'source_anchor': coordinate, 'sha256': image_hash,
                                            'method': 'literal_package_relationships', 'placement': 'labelled_appendix_not_original_position'})
                        existing_hashes.add(image_hash)
    if supplements:
        markdown += '\n\n## 원본 패키지 이미지 보완\n\n아래 이미지는 변환기 본문에 포함되지 않아 별도로 보존했습니다. 원래 화면 위치를 재현한 것은 아닙니다.\n'
        for item in supplements:
            markdown += '\n출처: `' + item['source_sheet_part'] + '`, 그림 연결 ' + str(item['source_anchor_index']) + '\n\n![원본 이미지](' + item['path'] + ')\n'
        core.write_new(payload / 'source-media-supplement.local.json', supplements)
    return markdown, supplements


def source_reference(path, *, detected_format=None):
    """Read source XML directly; no model/renderer/remote document service.

    This is partial content evidence, not a visual/semantic oracle. Legacy OLE
    requires separate source inspection and is explicitly not auto-qualified.
    """
    extension = '.' + detected_format if detected_format else path.suffix.lower()
    if extension == '.hwp':
        from .hwp_reference import table_sources
        try:
            evidence = table_sources(path)
        except (OSError, ValueError) as exc:
            evidence = {'verified': False, 'tables': [], 'error_type': type(exc).__name__}
        return {'method': 'independent_hwp5_table_control_cell_records',
                'fragments': [], 'cells': [], 'images': [], 'tables': [],
                'hwp_table_sources': evidence,
                'limitations': ['source_table_cell_text_and_original_page_not_verified']}
    if extension=='.md':
        from .markdown_passthrough import _text
        return {'method':'exact_local_markdown','fragments':[{'part':'original.md.txt','locator':'whole_markdown','text':_text(path.read_bytes())}],
                'cells':[],'images':[],'tables':[],'limitations':['relative_link_targets_relocated_without_visual_reapproval']}
    if extension=='.txt':
        from .source_formats import decode_text_source
        text,info=decode_text_source(path.read_bytes())
        return {'method':'strict_local_decoded_text','fragments':[{'part':'original.txt','locator':'whole_text','text':text}],
                'cells':[],'images':[],'tables':[],'limitations':info['review_reasons']+['text_encoding_semantics_not_independently_approved']}
    if extension in {'.html','.htm'}:
        # The network-denied worker reads the file and returns the reference with its result.
        return {'method':'local_html_reference_supplied_by_worker','fragments':[],'cells':[],'images':[],'tables':[],
                'limitations':['source_content_independent_check_not_available']}
    if extension not in {'.hwpx', '.docx', '.pptx', '.xlsx'}:
        return {'method': 'not_available_for_legacy_container', 'fragments': [], 'cells': [], 'images': [], 'limitations': ['source_content_independent_check_not_available']}
    if not zipfile.is_zipfile(path):
        # Encrypted OOXML uses OLE; let the actual engine classify the failure.
        return {'method': 'non_zip_container', 'fragments': [], 'cells': [], 'images': [], 'limitations': ['source_container_requires_engine_classification']}
    if extension == '.xlsx':
        from .xlsx_source import source_tables_reference
        return source_tables_reference(path)
    if extension == '.hwpx':
        from .hwpx_source_order import source_reference as hwpx_reference
        return hwpx_reference(path)
    fragments, cells, images, tables = [], [], [], []
    def raw_text(node):
        # HWPX hp:t may contain lineBreak/tab controls followed by character
        # data in child.tail. Read only text inside this exact source element;
        # its own tail belongs to the surrounding structure and is excluded.
        return ''.join(node.itertext()) if extension == '.hwpx' else node.text or ''
    with zipfile.ZipFile(path) as archive:
        if len(archive.infolist()) > 100000 or sum(i.file_size for i in archive.infolist()) > 512 * 1024 * 1024:
            raise ValueError('SOURCE_PACKAGE_RESOURCE_LIMIT')
        strings = []
        if extension == '.xlsx' and 'xl/sharedStrings.xml' in archive.namelist():
            root = ET.fromstring(archive.read('xl/sharedStrings.xml'))
            strings = [''.join(n.text or '' for n in si.iter() if n.tag.rsplit('}', 1)[-1] == 't') for si in root]
        for name in archive.namelist():
            if re.search(r'(?:/media/|BinData/)', name, re.I) and not name.endswith('/'):
                raw = archive.read(name)
                images.append({'part': name, 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()})
            relevant = ((extension == '.hwpx' and re.fullmatch(r'Contents/section\d+\.xml', name)) or
                        (extension == '.docx' and name == 'word/document.xml') or
                        (extension == '.pptx' and re.fullmatch(r'ppt/slides/slide\d+\.xml', name)) or
                        (extension == '.xlsx' and re.fullmatch(r'xl/worksheets/sheet\d+\.xml', name)))
            if not relevant:
                continue
            root = ET.fromstring(archive.read(name))
            if extension == '.xlsx':
                sheet_cells = []
                for cell in root.iter():
                    if cell.tag.rsplit('}', 1)[-1] != 'c':
                        continue
                    kind = cell.get('t')
                    raw = next((n.text or '' for n in cell if n.tag.rsplit('}', 1)[-1] == 'v'), '')
                    text = ''.join(n.text or '' for n in cell.iter() if n.tag.rsplit('}', 1)[-1] == 't') if kind == 'inlineStr' else raw
                    if kind == 's':
                        try:
                            string_index = int(raw)
                            if not 0 <= string_index < len(strings):
                                raise ValueError('INVALID_SHARED_STRING_REFERENCE')
                            text = strings[string_index]
                        except (ValueError, IndexError):
                            raise ValueError('INVALID_SHARED_STRING_REFERENCE')
                    if text:
                        fragments.append({'part': name, 'locator': cell.get('r'), 'text': text})
                        cells.append({'part': name, 'locator': cell.get('r'), 'text': text})
                    address = re.fullmatch(r'([A-Z]+)([1-9][0-9]*)', cell.get('r', ''))
                    if address:
                        column = 0
                        for char in address.group(1):
                            column = column * 26 + ord(char) - 64
                        if column > 16384 or int(address.group(2)) > 1048576:
                            raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
                        sheet_cells.append({'row': int(address.group(2)) - 1, 'col': column - 1, 'rowspan': 1, 'colspan': 1, 'text': text})
                spans = {}
                covered = set()
                def position(address):
                    match = re.fullmatch(r'([A-Z]+)([1-9][0-9]*)', address)
                    if match is None:
                        raise ValueError('INVALID_MERGE_REFERENCE')
                    column = 0
                    for char in match.group(1):
                        column = column * 26 + ord(char) - 64
                    if column > 16384 or int(match.group(2)) > 1048576:
                        raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
                    return int(match.group(2)) - 1, column - 1
                for node in root.iter():
                    if node.tag.rsplit('}', 1)[-1] == 'mergeCell':
                        pair = node.get('ref', '').split(':')
                        if len(pair) != 2:
                            raise ValueError('INVALID_MERGE_REFERENCE')
                        start, end = pair
                        r, c = position(start); er, ec = position(end)
                        if er < r or ec < c:
                            raise ValueError('INVALID_MERGE_REFERENCE')
                        if (er - r + 1) * (ec - c + 1) > 100000:
                            raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
                        spans[(r, c)] = (er - r + 1, ec - c + 1)
                        covered.update((rr, cc) for rr in range(r, er + 1) for cc in range(c, ec + 1) if (rr, cc) != (r, c))
                        if len(covered) > 100000:
                            raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
                if sheet_cells:
                    height, width = max(c['row'] for c in sheet_cells) + 1, max(c['col'] for c in sheet_cells) + 1
                    # A merge can extend beyond explicitly serialized cells.
                    # Preserve that blank structure without inventing values.
                    height = max([height] + [r + rs for (r, c), (rs, cs) in spans.items()])
                    width = max([width] + [c + cs for (r, c), (rs, cs) in spans.items()])
                    by_position = {(c['row'], c['col']): c for c in sheet_cells}
                    origins = []
                    if height * width > 100000:
                        raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
                    for row in range(height):
                        for column in range(width):
                            if (row, column) in covered:
                                continue
                            item = dict(by_position.get((row, column), {'row': row, 'col': column, 'text': ''}))
                            item['rowspan'], item['colspan'] = spans.get((row, column), (1, 1))
                            origins.append(item)
                    tables.append({'part': name, 'rows': height, 'cols': width, 'cells': origins})
            else:
                for index, node in enumerate(root.iter()):
                    if node.tag.rsplit('}', 1)[-1] == 't' and raw_text(node):
                        fragments.append({'part': name, 'locator': index, 'text': raw_text(node)})
                    if node.tag.rsplit('}', 1)[-1] == 'tc':
                        text = ''.join(raw_text(n) for n in node.iter() if n.tag.rsplit('}', 1)[-1] == 't')
                        cells.append({'part': name, 'locator': index, 'text': text})
                if extension == '.pptx':
                    for table in root.iter():
                        if table.tag.rsplit('}', 1)[-1] != 'tbl':
                            continue
                        rows = [n for n in table if n.tag.rsplit('}', 1)[-1] == 'tr']
                        origins = []
                        width = 0
                        for r, row in enumerate(rows):
                            slots = [n for n in row if n.tag.rsplit('}', 1)[-1] == 'tc']
                            width = max(width, len(slots))
                            for c, slot in enumerate(slots):
                                if slot.get('hMerge') in {'1', 'true'} or slot.get('vMerge') in {'1', 'true'}:
                                    continue
                                origins.append({'row': r, 'col': c, 'rowspan': int(slot.get('rowSpan', '1')), 'colspan': int(slot.get('gridSpan', '1')),
                                                'text': ''.join(n.text or '' for n in slot.iter() if n.tag.rsplit('}', 1)[-1] == 't')})
                        tables.append({'part': name, 'rows': len(rows), 'cols': width, 'cells': origins})
                elif extension == '.hwpx':
                    parents = {child: parent for parent in root.iter() for child in parent}
                    for table in root.iter():
                        if table.tag.rsplit('}', 1)[-1] != 'tbl':
                            continue
                        origins = []
                        for row in table:
                            if row.tag.rsplit('}', 1)[-1] != 'tr':
                                continue
                            for cell in row:
                                if cell.tag.rsplit('}', 1)[-1] != 'tc':
                                    continue
                                fields = {n.tag.rsplit('}', 1)[-1]: n for n in cell}
                                if 'cellAddr' not in fields or 'cellSpan' not in fields:
                                    raise ValueError('HWPX_CELL_RELATION_MISSING')
                                addr, span = fields['cellAddr'], fields['cellSpan']
                                r, c = int(addr.get('rowAddr', '-1')), int(addr.get('colAddr', '-1'))
                                rs, cs = int(span.get('rowSpan', '1')), int(span.get('colSpan', '1'))
                                if min(r,c)<0 or min(rs,cs)<1 or (r+rs)*(c+cs)>100000:
                                    raise ValueError('SOURCE_TABLE_RESOURCE_LIMIT')
                                origins.append({'row':r,'col':c,'rowspan':rs,'colspan':cs,
                                    'text':''.join(raw_text(n) for n in cell.iter() if n.tag.rsplit('}',1)[-1]=='t')})
                        if origins:
                            ancestors, parent = [], parents.get(table)
                            while parent is not None:
                                ancestors.append(parent.tag.rsplit('}', 1)[-1])
                                parent = parents.get(parent)
                            tables.append({'part':name,'rows':max(c['row']+c['rowspan'] for c in origins),
                                'cols':max(c['col']+c['colspan'] for c in origins),'cells':sorted(origins,key=lambda c:(c['row'],c['col'])),
                                'source_id':table.get('id'),
                                'scope':'nested' if 'tbl' in ancestors else
                                        'header_footer' if any(v in ancestors for v in ('header','footer')) else 'body'})
    return {'method': 'independent_source_package_xml', 'fragments': fragments, 'cells': cells, 'images': images, 'tables': tables,
            'limitations': ['rendered_screen_not_checked', 'equations_charts_drawing_text_and_formatting_may_be_incomplete',
                           'cached_spreadsheet_values_not_formula_evaluation']}


class _Images(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = []

    def handle_starttag(self, tag, attrs):
        if tag == 'img':
            self.paths.append(dict(attrs).get('src', ''))


class _HTMLGrids(HTMLParser):
    """Read emitted HTML table positions without assuming plain text order."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.tables = [], []

    def handle_starttag(self, tag, attrs):
        if tag == 'table':
            self.stack.append({'rows': 0, 'cols': 0, 'cells': [], 'occupied': set(), 'current': None})
        elif self.stack:
            frame = self.stack[-1]
            if tag == 'br':
                for active in self.stack:
                    if active['current'] is not None:
                        active['current']['text'] += '\n'
            if tag == 'tr':
                frame['rows'] += 1
            elif tag in {'td', 'th'}:
                row, col = frame['rows'] - 1, 0
                while (row, col) in frame['occupied']:
                    col += 1
                fields = dict(attrs)
                rs, cs = int(fields.get('rowspan', 1)), int(fields.get('colspan', 1))
                if min(rs, cs) < 1 or max(rs, cs) > 100000 or rs * cs > 100000:
                    raise ValueError('INVALID_OUTPUT_TABLE_SPAN')
                frame['occupied'].update((r, c) for r in range(row, row + rs) for c in range(col, col + cs))
                frame['cols'] = max(frame['cols'], col + cs)
                frame['current'] = {'row': row, 'col': col, 'rowspan': rs, 'colspan': cs, 'text': ''}

    def handle_data(self, data):
        for frame in self.stack:
            if frame['current'] is not None:
                frame['current']['text'] += data

    def handle_endtag(self, tag):
        if tag == 'table' and self.stack:
            frame = self.stack.pop()
            self.tables.append({k: frame[k] for k in ('rows', 'cols', 'cells')})
        elif tag in {'td', 'th'} and self.stack:
            frame = self.stack[-1]
            if frame['current'] is not None:
                frame['cells'].append(frame['current'])
                frame['current'] = None


def table_grid_evidence(document, reference, markdown=None):
    """Compare source-package cell positions/spans against canonical API grids.

    Table order is not a truth assumption: complete grid signatures form a
    multiset. Nonmatching grids remain differences requiring inspection.
    """
    observed = []
    def text(value):
        if isinstance(value, dict):
            if value.get('kind') in {'text', 'math', 'code_block'}:
                return value.get('text') or ''
            return ''.join(text(v) for k, v in value.items() if k in {'blocks', 'content', 'items'})
        if isinstance(value, list):
            return ''.join(text(v) for v in value)
        return ''
    def visit(value):
        if isinstance(value, dict):
            if isinstance(value.get('grid'), list):
                origins = []
                for r, row in enumerate(value['grid']):
                    for c, slot in enumerate(row):
                        if slot.get('kind') == 'origin':
                            cell = slot['cell']
                            origins.append({'row': r, 'col': c, 'rowspan': cell['row_span'], 'colspan': cell['col_span'], 'text': text(cell['blocks'])})
                observed.append({'rows': len(value['grid']), 'cols': max((len(r) for r in value['grid']), default=0), 'cells': origins})
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)
    visit(document.get('document', {}))
    # Kordoc uses a different IR (type/table/cells). Its rendered HTML is a
    # verifiable grid, while legacy HWP has no independent source-table oracle.
    kordoc_grid = document.get('fileType') in {'hwp','hwpx','hwp3','xls'} and markdown is not None
    if kordoc_grid:
        parser = _HTMLGrids()
        parser.feed(markdown)
        observed = parser.tables
    cell_value = normalized
    if document.get('fileType') == 'hwpx' and reference.get('hwpx_section_order') is not None:
        from .hwpx_source_order import paragraph_value
        cell_value = paragraph_value
    def signature(table):
        return (table['rows'], table['cols'], tuple((c['row'], c['col'], c['rowspan'], c['colspan'], cell_value(c['text'])) for c in table['cells']))
    expected = reference.get('tables', [])
    left, right = Counter(map(signature, expected)), Counter(map(signature, observed))
    matched = sum((left & right).values())
    def content_signature(table):
        # Keep the original coordinates and spans. Only blank origins are
        # excluded here; their omission remains a separate reported change.
        return tuple((c['row'], c['col'], c['rowspan'], c['colspan'], cell_value(c['text']))
                     for c in table['cells'] if cell_value(c['text']))
    populated_expected = [t for t in expected if content_signature(t)]
    populated_observed = [t for t in observed if content_signature(t)]
    content_left, content_right = Counter(map(content_signature, populated_expected)), Counter(map(content_signature, populated_observed))
    content_matching = sum((content_left & content_right).values())
    content_difference = sum((content_left - content_right).values()) + sum((content_right - content_left).values())
    emitted = None
    if markdown is not None and document.get('engine') == 'anydoc':
        parser = _HTMLGrids()
        parser.feed(markdown)
        html_signatures = Counter(map(signature, parser.tables))
        rendered_matches = sum((right & html_signatures).values())
        emitted = {'method': 'emitted_html_cell_positions_spans_text_vs_api_grid', 'api_tables': len(observed),
                   'html_tables': len(parser.tables), 'matching_tables': rendered_matches,
                   'status': 'matched' if rendered_matches == len(observed) and rendered_matches == len(parser.tables) else 'difference_observed'}
    return {'method': 'source_xml_vs_kordoc_html_cell_positions_spans_text_multiset' if kordoc_grid else 'source_xml_vs_canonical_api_cell_positions_spans_text_multiset',
            'source_tables_checked': len(expected), 'output_tables': len(observed), 'matching_table_grids': matched,
            'differing_or_unverified_source_tables': len(expected) - matched,
            'nonempty_cell_coordinate_span_text_matching_tables': content_matching,
            'nonempty_cell_relationship_difference_tables': content_difference,
            'empty_structure_difference_only': bool(expected and content_difference == 0 and matched != len(expected)),
            'rendered_grid_comparison': emitted,
            'cell_text_policy': ('horizontal_space_collapse_preserving_word_and_paragraph_boundaries'
                                 if cell_value is not normalized else 'legacy_normalized_fragment_signal'),
            'status': 'source_grid_matches_output_ir' if expected and matched == len(expected) and matched == len(observed) else ('difference_observed' if expected else 'not_verified'),
            'limitations': 'Does not verify visual appearance, charts, source relationships outside inspected XML grids, or overall meaning.'}


def image_dimensions(assets, payload, *, source=None):
    """Read exact existing image dimensions; native work may be process isolated."""
    assets = [dict(asset) for asset in assets]
    for asset in assets:
        try:
            from PIL import Image
            # Read dimensions before asking MuPDF for a complete pixel buffer.
            # A large image remains preserved and explicitly unverified.
            with Image.open(payload / asset['path']) as header:
                width, height = header.size
                if width * height > 16 * 1024 * 1024:
                    header.verify()
                    asset.update(decoded=False, width=width, height=height,
                                 decode_status='large_image_pixels_not_verified',
                                 file_structure_verified=True)
                    continue
        except Exception:
            pass  # Vector/legacy image formats may still be readable by MuPDF.
        try:
            import pymupdf
            image = pymupdf.Pixmap(str(payload / asset['path']))
            asset.update(decoded=True, width=image.width, height=image.height)
            del image
        except Exception:
            asset.update(decoded=False, decode_status='unsupported_or_invalid_image')
    return assets


def assess_document(markdown, document, payload, reference, *, source=None):
    body = markdown_body(markdown)
    if not normalized(body):
        raise ValueError('EMPTY_MARKDOWN')
    from .bundles import image_references
    # Office alt text may contain escaped brackets. Use the portable-export
    # reference reader, while keeping the frozen PDF checker unchanged.
    image_paths=image_references(markdown)
    if source is not None and Path(source).suffix.lower() in {'.md','.markdown'}:
        # Preserve URLs in Markdown; only a local URL's file component belongs
        # in filesystem verification. Remote images are never fetched.
        image_paths=[urlsplit(p).path for p in image_paths if not urlsplit(p).scheme and not urlsplit(p).netloc]
    image_markdown = '\n'.join('![asset](' + p + ')' for p in image_paths)
    assets = check_assets(image_markdown, payload)
    assets = list({item['path']: item for item in assets}.values())
    assets = image_dimensions(assets, payload, source=source)
    observed = normalized(body)
    fragments = reference['fragments']
    missing = [item for item in fragments if normalized(item['text']) and normalized(item['text']) not in observed]
    cells = [item for item in reference['cells'] if normalized(item['text'])]
    missing_cells = [item for item in cells if normalized(item['text']) not in observed]
    reftext = '\n'.join(item['text'] for item in fragments)
    reasons = ['semantic_and_visual_review_not_performed']
    if source is not None and Path(source).suffix.lower() in {'.md','.markdown'} and any(urlsplit(p).scheme or urlsplit(p).netloc for p in image_references(markdown)):
        reasons.append('remote_image_not_fetched_or_verified')
    if not fragments:
        reasons.append('source_content_independent_check_not_available')
    if missing:
        reasons.append('source_text_fragments_not_found')
    if missing_cells:
        reasons.append('source_cell_text_not_found')
    if body.count('\ufffd'):
        reasons.append('text_corruption_indicator')
    if any(not a['decoded'] for a in assets):
        reasons.append('image_decode_not_verified')
    if reference['images'] and not assets:
        reasons.append('source_media_without_output_image_references')
    if document.get('held'):
        reasons.extend(document['held'])
    if document.get('warnings'):
        reasons.append('engine_warnings')
    grid = table_grid_evidence(document, reference, markdown)
    if grid['status'] == 'difference_observed':
        reasons.append('source_table_grid_difference')
    if grid['rendered_grid_comparison'] and grid['rendered_grid_comparison']['status'] != 'matched':
        reasons.append('markdown_table_grid_difference')
    owned_order = None
    if document.get('fileType') == 'hwpx' and reference.get('hwpx_section_order') is not None:
        from .hwpx_source_order import reading_order_evidence
        owned_order = reading_order_evidence(reference, document)
        if owned_order['status'] in {'difference_observed', 'not_verified', 'partially_verified'}:
            reasons.append('hwpx_owned_story_order_unverified')
    structure_difference = (grid['status'] == 'difference_observed' and
                            not grid.get('empty_structure_difference_only')) or bool(
                                grid.get('rendered_grid_comparison') and
                                grid['rendered_grid_comparison']['status'] != 'matched')
    return {'status': 'needs_review', 'review_completed': False, 'review_reasons': sorted(set(reasons)), 'assets': assets,
            'assessment': {'body': 'difference' if missing or missing_cells or body.count('\ufffd') else 'checked' if fragments else 'unverified',
                'structure': 'difference' if structure_difference else 'checked' if grid['status'] == 'source_grid_matches_output_ir' else 'unverified',
                'images': 'file_checks_passed' if assets and all(a['decoded'] for a in assets) else 'unverified',
                'visual': 'unverified'},
            'dimensions': {
                'execution': {'status': 'succeeded', 'converter_exit_code': 0, 'nonempty_markdown_and_json': True},
                'text_integrity': {'status': 'difference_observed' if missing else ('no_automatic_fragment_difference_detected' if fragments else 'not_verified'),
                    'reference_method': reference['method'], 'fragments_checked': len(fragments), 'missing_fragments': len(missing),
                    'missing_locations': [{k: item[k] for k in ('part', 'locator')} for item in missing],
                    'output_replacement_characters': body.count('\ufffd'), 'review_completed': False},
                'reading_order': {'status': 'comparison_signal_only' if fragments else 'not_verified',
                    'metrics': text_metrics(reftext, markdown) if fragments else None, 'reference_is_ground_truth': False, 'review_completed': False,
                    **({'owned_story_comparison': owned_order} if owned_order is not None else {})},
                'relationships': {'status': grid['status'], 'source_cells_checked': len(cells),
                    'missing_cell_texts': len(missing_cells), 'grid_comparison': grid, 'merged_grid_saved_in_source_json': True, 'review_completed': False},
                'images': {'status': 'decoded' if assets and all(a['decoded'] for a in assets) else ('needs_review' if assets else 'no_output_image_references'),
                    'source_package_media_count': len(reference['images']), 'relative_references_checked': True,
                    'pixel_comparison': 'not_performed', 'visual_review': 'not_performed'},
                'screen_validation': {'status': 'not_performed', 'obsidian': 'not_performed'}}}


def convert(source, root, timeout=120, *, cancelled=None, on_started=None,
            lock_fd=None, expected_source_hash=None, source_root=None, ocr_mode='basic', markdown_with_html=False):
    ocr_mode = validate_ocr_mode(ocr_mode)
    source = select_source(source, source_root=source_root)
    if source.suffix.lower() == '.pdf':
        extra = {'source_root': source_root} if source_root is not None else {}
        return core.convert(source, root, timeout, cancelled=cancelled, on_started=on_started,
                            lock_fd=lock_fd, expected_source_hash=expected_source_hash,
                            markdown_with_html=markdown_with_html, **extra)

    def checkpoint():
        if cancelled and cancelled():
            raise Cancelled('CANCELLED')

    checkpoint()
    detection = detect_source_format(source)
    profile = conversion_profile(source, detection=detection, ocr_mode=ocr_mode, markdown_with_html=markdown_with_html, source_root=source_root)
    receipt = _runtime(source, detection)
    source_stat = source.stat()
    source_hash = core.digest(source)
    if expected_source_hash is not None and source_hash != expected_source_hash:
        raise ValueError('SOURCE_CHANGED_BEFORE_RUN')
    run = core.allocate_run(root)
    for name in ('input', 'staging', 'logs', 'tmp'):
        (run / name).mkdir(mode=0o700)
    payload = run / 'staging/output'
    payload.mkdir(mode=0o700)
    record = {'schema': profile['schema'], 'status': 'running', 'run_id': run.name,
              'source_id': 'sha256:' + source_hash, 'source_format': source.suffix.lower()[1:],
              'input_format': 'hwp' if detection['detected_format'] == 'hwp3' else detection['detected_format'],
              'format_detection': detection,
              'started_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
              'engine': profile['engine'], 'conversion_profile': profile,
              'processing': {'actual_engine': receipt['id'], 'ocr_used': detection['detected_format'] == 'png',
                             'intermediate_conversion': {'used': False},
                             'support_limits': {'content': 'automatic extraction; original comparison required',
                                                'formatting': 'engine-derived structure; visual reconstruction not verified',
                                                'images': 'engine-exposed and verified package assets only'}},
              'conversion_key': core.conversion_key(source_hash, profile), 'options': profile['options'],
              'security': {'additional_sandbox': False, 'network_service': None,
                           'scope': 'application path checks; existing execution restrictions retained'}}
    core.write_new(run / 'source-map.local.json', {'source_id': record['source_id'], 'original_path': str(source)})
    core.write_new(run / 'started.json', record)
    command = None
    try:
        if on_started:
            on_started(run, record)
        checkpoint()
        copy = run / ('input/source' + source.suffix.lower())
        # Copy the approved input without retaining another full source buffer.
        with source.open('rb') as incoming, copy.open('xb') as outgoing:
            while chunk := incoming.read(1024 * 1024):
                checkpoint()
                outgoing.write(chunk)
            outgoing.flush()
            os.fsync(outgoing.fileno())
        if core.digest(copy) != source_hash:
            raise ValueError('SOURCE_COPY_MISMATCH')
        if detect_source_format(copy) != detection:
            raise ValueError('SOURCE_COPY_FORMAT_MISMATCH')
        if detection['encrypted']:
            core.write_new(run / 'encryption-notice.json', {'status': 'blocked_encrypted', 'converted': False,
                'format_detection': detection, 'notice': detection['notice'], 'password_attempted': False})
            raise ValueError('DOCUMENT_ENCRYPTED')
        reference = source_reference(copy, detected_format=detection['detected_format'])
        from .bounded_output import write_json_new
        write_json_new(payload / 'source-reference.local.json', reference)
        runtime = Path(receipt['path']) / 'runtime'
        if detection['detected_format'] in {'png', 'ppt', 'xls', 'txt','md','html'}:
            node = receipt.get('launch_command', [sys.executable])[0]
            command = [sys.executable] + (['-I'] if tools.PORTABLE_RECEIPTS is not None else []) + ['-B', str(core.PROJECT / 'omniforge/local_document_worker.py'),
                       str(copy), str(payload), detection['detected_format'], str(runtime), str(node), str(timeout)]
            if detection['detected_format'] == 'png':
                command.append(ocr_mode)
            elif detection['detected_format']=='md':
                command.extend([str(source),str(source_root or source.parent),profile['options']['markdown_dependency_sha256']])
        elif detection['detected_format'] in {'rtf','odt','ods','odp','epub','csv'}:
            from .engine_extensions import worker_command
            command=worker_command(copy,payload,detection['detected_format'],receipt)
        elif receipt['id'] == 'kordoc':
            module = runtime / 'node_modules/kordoc/dist/index.js'
            command = [receipt['launch_command'][0], str(core.PROJECT / 'omniforge/kordoc_worker.mjs'), str(module), str(copy), str(payload), detection['detected_format']]
        else:
            command = [receipt['executables'][0]['path'], '-I', '-S', '-B', str(core.PROJECT / 'omniforge/document_worker.py'), str(runtime), str(copy), str(payload), detection['detected_format']]
        core.write_new(run / 'logs/command.json', command)
        env = {'PATH': '/usr/bin:/bin', 'HOME': str(run / 'tmp'), 'TMPDIR': str(run / 'tmp'), 'LANG': 'en_US.UTF-8'}
        with (run / 'logs/converter.stdout.txt').open('xb') as out, (run / 'logs/converter.stderr.txt').open('xb') as err:
            try:
                from contextlib import nullcontext
                from .process import offline_orchestration
                with offline_orchestration() if detection['detected_format'] in {'rtf','odt','ods','odp','epub','csv'} else nullcontext():
                    exit_code = run_process(command, cwd=run, env=env, stdout=out, stderr=err, timeout=timeout, cancelled=cancelled, lock_fd=lock_fd, deny_network=True)
            except (Cancelled, subprocess.TimeoutExpired) as exc:
                core.write_new(run / 'logs/process.json', {'exit_code': None, 'status': 'cancelled' if isinstance(exc, Cancelled) else 'timeout'})
                raise
        core.write_new(run / 'logs/process.json', {'exit_code': exit_code})
        if exit_code != 0:
            reason = 'CONVERTER_NONZERO_EXIT'
            try:
                error = json.loads((run / 'logs/converter.stderr.txt').read_text().strip())
                categories = {'EncryptedError': 'ANYDOC_ENCRYPTED_DOCUMENT', 'MalformedError': 'ANYDOC_MALFORMED_DOCUMENT',
                              'MissingPartError': 'ANYDOC_REQUIRED_PART_MISSING', 'UnsupportedError': 'ANYDOC_FORMAT_UNSUPPORTED',
                              'NeedsOcrError': 'ANYDOC_LOCAL_OCR_REQUIRED', 'ResourceLimitError': 'ANYDOC_RESOURCE_LIMIT'}
                if receipt['id'] == 'anydoc' and error.get('error_type') in categories:
                    reason = categories[error['error_type']]
                elif re.fullmatch(r'[A-Z][A-Z0-9_]{2,100}', str(error.get('code', ''))):
                    reason = error['code']
                if error.get('code') in {'SOURCE_FORMAT_MISMATCH', 'INVALID_TABLE_SPAN'}:
                    reason += ':' + error['code']
                if reason.startswith('CONVERTER_NONZERO_EXIT') and re.fullmatch('[A-Za-z]+Error', error.get('error_type', '')):
                    reason += ':' + error['error_type']
            except (OSError, ValueError, TypeError):
                pass
            raise RuntimeError(reason)
        checkpoint()
        if not (payload / 'source.md').is_file() or not (payload / 'source.json').is_file():
            raise ValueError('MISSING_CONVERTER_OUTPUT')
        document = json.loads((payload / 'source.json').read_text())
        adapter = document.get('adapter_metadata') or {}
        if adapter.get('reference'):
            reference = adapter['reference']
        if document.get('slides') and not (payload / 'slide-map.json').exists():
            core.write_new(payload / 'slide-map.json', {'slides':document['slides'],
                'order':document.get('slide_order', 'saved_source_order'),
                'within_slide_order':document.get('within_slide_order', 'saved_text_records_not_visual_order')})
        if (payload / 'source-reference.hwp.local.json').is_file():
            table_reference = reference.get('hwp_table_sources')
            reference = json.loads((payload / 'source-reference.hwp.local.json').read_text())
            if table_reference is not None:
                reference['hwp_table_sources'] = table_reference
        markdown = (payload / 'source.md').read_bytes().decode('utf-8') if detection['detected_format']=='md' else (payload / 'source.md').read_text()
        pptx_body_recovery = None
        if detection['detected_format'] == 'pptx':
            from .office_text_recovery import recover_pptx
            markdown, pptx_body_recovery = recover_pptx(copy, markdown, document,
                expected_source_hash=source_hash)
            write_json_new(payload / 'pptx-body-recovery.json', pptx_body_recovery)
            if pptx_body_recovery.get('recovered'):
                (payload / 'source.md').write_text(markdown)
        if detection['detected_format'] in {'xls', 'ppt'}:
            kind = detection['detected_format']
            limitation = ('저장값·수식 캐시와 표시 문자열은 다릅니다. 빈 행·표 머리글 추정과 숫자 표시 형식은 원본 대조가 필요하며 그림은 추출하지 않았습니다. 수식은 재계산하지 않았습니다.'
                          if kind == 'xls' else '슬라이드 순서는 원본 저장 구조를 따릅니다. 표의 셀 텍스트는 추출했지만 행·열·병합과 도형 배치 관계는 복원하지 않았습니다.')
            markdown += '\n\n> ' + limitation + '\n\n[저장 구조와 지원 제한](legacy-evidence.json) · [보존한 원본](original.' + kind + ')\n'
            if kind=='xls':
                from .legacy_office import biff_formula_appendix
                markdown+=biff_formula_appendix(json.loads((payload/'spreadsheet-evidence.json').read_text()))
            (payload / 'source.md').write_text(markdown)
        if detection['detected_format'] == 'xlsx':
            from .spreadsheet_evidence import spreadsheet_evidence,write_spreadsheet_appendix
            ledger = spreadsheet_evidence(copy, document)
            write_json_new(payload / 'spreadsheet-evidence.json', ledger)
            write_spreadsheet_appendix(payload / 'spreadsheet-source-appendix.md', ledger)
            ledger_summary = ledger['summary']
            del ledger
            markdown += '\n\n> 숫자·날짜는 변환기 표시 문자열입니다. 원문 값·수식 캐시·표시 형식은 [셀 값·표시 근거](spreadsheet-evidence.json)와 [셀 값·수식 원문 부록](spreadsheet-source-appendix.md)에 별도로 보존했습니다. 수식은 재계산하지 않았습니다.\n'
        markdown, supplements = supplement_xlsx_images(copy, payload, markdown, detected_format=detection['detected_format'])
        if detection['detected_format'] in {'rtf','odt','ods','odp','epub','csv'}:
            from .engine_extension_reference import supplemental_assets
            markdown,extra_supplements=supplemental_assets(copy,payload,detection['detected_format'],markdown,source_reference=reference)
            supplements+=extra_supplements
        if supplements or detection['detected_format'] == 'xlsx':
            (payload / 'source.md').write_text(markdown)
        from .source_image import apply as preserve_source_image, _math_object
        original_only = False
        try:
            quality = assess_document(markdown, document, payload, reference, source=copy)
        except ValueError as exc:
            # A source embedded-object document with no extractable normal body
            # may preserve the actual single-page source render, with an explicit
            # original-only result kind. Other empty failures remain failures.
            if str(exc) != 'EMPTY_MARKDOWN' or detection['detected_format'] not in ('doc', 'docx') or not _math_object(copy):
                raise
            quality = {'status': 'needs_review', 'review_completed': False,
                       'review_reasons': ['normal_markdown_empty_original_image_only'], 'assets': [],
                       'dimensions': {'execution': {'status': 'source_preservation_only',
                           'converter_exit_code': exit_code, 'nonempty_markdown_and_json': False,
                           'normal_markdown_conversion_complete': False},
                           'images': {'status': 'needs_review'}}}
            original_only = True
        if pptx_body_recovery is not None:
            quality['dimensions']['source_paragraph_recovery'] = pptx_body_recovery
            if pptx_body_recovery.get('recovered'):
                quality['review_reasons'].append('pptx_source_paragraph_recovery_visual_order_unverified')
            if pptx_body_recovery.get('held'):
                quality['review_reasons'].append('pptx_source_paragraph_recovery_held')
        markdown, source_image_evidence = preserve_source_image(copy, payload, markdown, quality,
            reference=reference, document=document, cancelled=cancelled, lock_fd=lock_fd,
            force_preservation=original_only)
        if original_only and source_image_evidence['status'] != 'preserved_original_only':
            raise ValueError('SOURCE_IMAGE_EMPTY_BODY_PRESERVATION_BLOCKED')
        (payload / 'source.md').write_text(markdown)
        record['result_kind'] = 'preserved_original_only' if original_only else 'markdown_with_partial_source_preservation' if source_image_evidence['assets'] else 'markdown'
        record['processing']['source_image_preservation'] = {
            'status': source_image_evidence['status'], 'images': len(source_image_evidence['assets']),
            'blocked': len(source_image_evidence['blocked']), 'quality_approved': False,
            'normal_markdown_conversion_complete': not original_only}
        for original in source_image_evidence['assets']:
            quality['assets'].append({'path': original['image'], 'sha256': original['image_sha256'],
                'decoded': True, 'width': original['dimensions'][0], 'height': original['dimensions'][1],
                'kind': 'verified_original_region'})
        if detection['detected_format'] == 'png':
            # A valid preserved image is a completed document, independently
            # of OCR success. Keep the OCR dimension and all review warnings.
            png_quality = adapter['quality']
            quality['review_reasons'] = sorted(set(quality['review_reasons'] + png_quality['review_reasons']))
            quality['dimensions'].update(png_quality['dimensions'])
        if adapter:
            record['processing'].update({key: adapter[key] for key in ('ocr', 'ocr_used', 'actual_engine', 'formula_recalculation', 'support_limits', 'intermediate_conversion', 'adapter', 'source_evidence', 'original_asset') if key in adapter})
            quality['review_reasons'] = sorted(set(quality['review_reasons'] + adapter.get('review_reasons', [])))
        record['validation_context'] = {'sample_kind': 'not_declared', 'quality_approved': False,
                                        'scope': 'this input only; no format-wide quality claim'}
        marker = source.parent / 'synthetic-fixtures.json'
        if marker.is_file() and not marker.is_symlink():
            try:
                marked = json.loads(core.safe_path(marker, source.parent).read_text())
                if marked.get('synthetic') is True and marked.get('files', {}).get(source.name) == source_hash:
                    record['validation_context']['sample_kind'] = 'declared_synthetic'
            except (OSError, ValueError, TypeError):
                pass
        if document.get('slides'):
            quality['dimensions']['slide_boundaries'] = {'status':'source_relationship_order_preserved',
                'slides':len(document['slides']),'within_slide_visual_order_verified':False}
        if detection['detected_format'] == 'xlsx':
            quality['dimensions']['spreadsheet_values'] = ledger_summary
            quality['review_reasons'].append('spreadsheet_display_not_original_screen_verified')
        if supplements:
            quality['review_reasons'].append('source_media_supplement_uses_appendix_placement')
            quality['dimensions']['images']['source_media_supplement_count'] = len(supplements)
        record.update(reference={'method': reference['method'], 'fragments': len(reference['fragments']),
                                 'source_cells': len(reference['cells']), 'limitations': reference['limitations']}, quality=quality)
        if detection['detected_format']=='md':
            from .markdown_passthrough import inventory
            if inventory(source,source_root)['sha256']!=profile['options']['markdown_dependency_sha256']:raise ValueError('MD_SOURCE_DEPENDENCY_CHANGED')
        record['source_unchanged'] = core.digest(source) == source_hash and source.stat().st_mtime_ns == source_stat.st_mtime_ns
        record['copy_unchanged'] = core.digest(copy) == source_hash
        if not record['source_unchanged'] or not record['copy_unchanged']:
            raise ValueError('INPUT_CHANGED')
        core.write_new(payload / 'quality.json', quality)
        for item in payload.rglob('*'):
            if item.is_symlink():
                raise ValueError('OUTPUT_SYMLINK')
            if item.is_file():
                with item.open('rb') as handle:
                    os.fsync(handle.fileno())
        record['artifacts'] = [{'path': str(p.relative_to(payload)), 'bytes': p.stat().st_size, 'sha256': core.digest(p)} for p in sorted(payload.rglob('*')) if p.is_file()]
        record.update(status='converted', result_directory='results', markdown='source.md')
        write_json_new(payload / 'manifest.json', record)
        checkpoint()
        core.publish(payload, run / 'results')
        core.write_new(run / 'completed.json', {'status': 'completed', 'quality_status': quality['status'], 'manifest_sha256': core.digest(run / 'results/manifest.json')})
        if not core.is_complete(run):
            raise ValueError('COMPLETION_READBACK_FAILED')
        return run, record
    except (Exception, KeyboardInterrupt) as exc:
        core.write_new(run / 'failure.json', {'status': 'cancelled' if isinstance(exc, (Cancelled, KeyboardInterrupt)) else 'failed',
            'error_type': type(exc).__name__, 'error': str(exc) if isinstance(exc, (ValueError, RuntimeError)) else type(exc).__name__,
            'format_detection': detection,
            'result_directory_exists': (run / 'results').is_dir(), 'source_unchanged': core.digest(source) == source_hash,
            'command_record': 'logs/command.json' if command else None})
        raise
