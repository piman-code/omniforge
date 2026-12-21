"""Fixed synthetic source expectations; independent of converter implementation.

These checks preserve a small observed baseline, not general semantic or visual
quality. Byte/quality equality is reported separately and deliberately strict.
"""
from html.parser import HTMLParser
import re


class TableRows(HTMLParser):
    def __init__(self):
        super().__init__(); self.rows=[]; self.row=None; self.cell=None
    def handle_starttag(self, tag, attrs):
        if tag == 'tr': self.row=[]
        if tag in ('td','th') and self.row is not None:
            self.cell={'text':'','colspan':dict(attrs).get('colspan','1')}
    def handle_data(self, data):
        if self.cell is not None: self.cell['text']+=data
    def handle_endtag(self, tag):
        if tag in ('td','th') and self.cell is not None:
            self.cell['text']=self.cell['text'].strip(); self.row.append(self.cell); self.cell=None
        if tag == 'tr' and self.row is not None:
            self.rows.append(self.row); self.row=None


def semantic_errors(result):
    errors=[]
    def expect(condition, code):
        if not condition: errors.append(code)
    expect(result.get('saved') is True, 'RESULT_NOT_SAVED')
    md=result.get('markdown',{}).get('source.md',''); kind=result.get('format')
    quality=result.get('quality',{}); dimensions=quality.get('dimensions',{})
    expect(dimensions.get('execution',{}).get('status')=='succeeded','EXECUTION_NOT_SUCCEEDED')
    expect(quality.get('review_completed') is not True,'UNSUPPORTED_REVIEW_APPROVAL')
    expect('\ufffd' not in md,'REPLACEMENT_CHARACTER')
    if kind == '.pdf':
        fragments=['Synthetic conversion quality 12345','Item A: 17','Item B: 29']
        expect('<!-- page: 1 -->' in md,'PAGE_BOUNDARY_LOST')
        expect(quality.get('human_visual_review')=='not_performed','VISUAL_LIMIT_LOST')
    elif kind in ('.docx','.hwpx','.xlsx'):
        fragments=['합성 변환 시험 中文測試 12345','병합 제목','항목 A','값 17','항목 B','값 29']
        parser=TableRows();parser.feed(md)
        rows=[[c['text'] for c in row] for row in parser.rows]
        expect(['항목 A','값 17'] in rows and ['항목 B','값 29'] in rows,'CELL_RELATIONSHIP_LOST')
        expect(any(c['text']=='병합 제목' and c['colspan']=='2' for row in parser.rows for c in row),'MERGE_SPAN_LOST')
        images=re.findall(r'!\[[^\]]*\]\(([^)]+)\)',md)
        expect(bool(images),'IMAGE_REFERENCE_LOST')
        expect(all(name in result.get('assets',{}) for name in images),'IMAGE_ASSET_MISSING')
        expect(dimensions.get('screen_validation',{}).get('obsidian')=='not_performed','VISUAL_LIMIT_LOST')
        if kind=='.hwpx':
            expect('source_image_reference_blocked' in quality.get('review_reasons',[]),'HWPX_LIMIT_LOST')
        if kind=='.xlsx':
            expect('spreadsheet_display_not_original_screen_verified' in quality.get('review_reasons',[]),'XLSX_LIMIT_LOST')
    else:
        return errors+['UNKNOWN_FIXTURE_FORMAT']
    positions=[md.find(fragment) for fragment in fragments]
    expect(all(p>=0 for p in positions),'SOURCE_FRAGMENT_LOST')
    expect(all(p>=0 for p in positions) and positions==sorted(positions),'SOURCE_ORDER_LOST')
    return errors


def compare_result(actual, baseline):
    errors=semantic_errors(actual)
    equality={
        'byte_baseline_equal':actual.get('markdown')==baseline['markdown'],
        'quality_baseline_equal':actual.get('quality')==baseline['quality'],
        'asset_baseline_equal':actual.get('assets')==baseline['assets'],
        'input_baseline_equal':actual.get('source_sha256')==baseline['source_sha256'],
    }
    return {'format':baseline['format'],'saved':actual.get('saved',False),
            'semantic_checks':not errors,'errors':errors,'observed_error':actual.get('error'),**equality,
            'passed':not errors and all(equality.values())}
