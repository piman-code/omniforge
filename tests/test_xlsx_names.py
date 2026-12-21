"""The name list a teacher uploads as .xlsx, and the template the app saves for it. Synthetic names only."""
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
import zipfile
from types import SimpleNamespace

from omniforge import web, xlsx_names
from omniforge.markdown_privacy import PrivacyError

MAIN = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PACKAGE = 'http://schemas.openxmlformats.org/package/2006/relationships'


def cell(ref, text, formula=False):
    if formula: return '<c r="%s"><f>%s</f><v>1</v></c>' % (ref, text)
    return '<c r="%s" t="inlineStr"><is><t>%s</t></is></c>' % (ref, text)


def book(rows, *, extra=None, sheet_rels=None):
    """rows: one list per row, each cell (column letter, text) or (column letter, text, True) for a formula."""
    body = ''.join('<row r="%d">%s</row>' % (n, ''.join(cell(c[0] + str(n), *c[1:]) for c in row))
                   for n, row in enumerate(rows, 1))
    parts = {
        'xl/workbook.xml': '<workbook xmlns="%s" xmlns:r="%s"><sheets><sheet name="s" sheetId="1" r:id="rId1"/></sheets></workbook>' % (MAIN, REL),
        'xl/_rels/workbook.xml.rels': '<Relationships xmlns="%s"><Relationship Id="rId1" Type="%s/worksheet" Target="worksheets/sheet1.xml"/></Relationships>' % (PACKAGE, REL),
        'xl/worksheets/sheet1.xml': '<worksheet xmlns="%s"><sheetData>%s</sheetData></worksheet>' % (MAIN, body)}
    if sheet_rels:
        parts['xl/worksheets/_rels/sheet1.xml.rels'] = '<Relationships xmlns="%s">%s</Relationships>' % (PACKAGE, sheet_rels)
    parts.update(extra or {})
    out = BytesIO()
    with zipfile.ZipFile(out, 'w') as bundle:
        for name, text in parts.items(): bundle.writestr(name, text)
    return out.getvalue()


class NameListTests(unittest.TestCase):
    def refused(self, code, data):
        with self.assertRaises(PrivacyError) as caught: xlsx_names.read_names(data)
        self.assertEqual(str(caught.exception), 'MD_BATCH_XLSX_' + code)

    def test_template_reads_back(self):
        self.assertEqual(xlsx_names.read_names(xlsx_names.template_bytes()), ['홍길동', '허준'])

    def test_the_template_explains_itself_beside_the_names_and_the_notes_are_never_names(self):
        with zipfile.ZipFile(BytesIO(xlsx_names.template_bytes())) as bundle: sheet = bundle.read('xl/worksheets/sheet1.xml').decode()
        for line in xlsx_names.GUIDE: self.assertIn(line, sheet)
        self.assertIn('예시', sheet); self.assertIn('r="C2"', sheet)
        report = xlsx_names.read_report(xlsx_names.template_bytes())
        self.assertEqual(report, {'names': ['홍길동', '허준'], 'duplicates': 0, 'examples': ['홍길동', '허준'], 'short': 0})

    def test_a_template_saved_by_an_older_build_still_reads(self):
        self.assertEqual(xlsx_names.read_names(book([[('A', '이름')], [('A', '홍길동')], [('A', '허준')]])), ['홍길동', '허준'])

    def test_the_report_counts_what_was_left_out_and_what_to_look_at(self):
        rows = [[('A', '이름')], [('A', '김하나')], [('A', '김하나')], [('A', '')], [('A', ' 김하나 ')], [('A', '이')], [('A', '허준')], [('A', '이')]]
        self.assertEqual(xlsx_names.read_report(book(rows)), {'names': ['김하나', '이', '허준'], 'duplicates': 3, 'examples': ['허준'], 'short': 1})

    def test_title_rows_above_the_header_and_other_columns_are_skipped(self):
        rows = [[('A', '3학년 2반 명단')], [('A', '담임: 가나다')], [('A', '번호'), ('B', '이름'), ('C', '반')],
                [('A', '1'), ('B', '김하나'), ('C', '2')], [('A', '2'), ('B', ' 이두리 '), ('C', '2')], [('A', '3'), ('B', '김하나')]]
        self.assertEqual(xlsx_names.read_names(book(rows)), ['김하나', '이두리'])

    def test_a_header_called_성명_is_a_name_column(self):
        self.assertEqual(xlsx_names.read_names(book([[('A', '성명')], [('A', '박세찬')]])), ['박세찬'])

    def test_two_name_headers_in_one_row_are_refused(self):
        self.refused('HEADER_INVALID', book([[('A', '이름'), ('B', '성명')], [('A', '박세찬')]]))

    def test_no_header_within_the_first_rows_is_refused(self):
        self.refused('HEADER_REQUIRED', book([[('A', '김하나')], [('A', '이두리')]]))
        late = [[('A', '줄 %d' % n)] for n in range(xlsx_names.HEADER_ROWS)] + [[('A', '이름')], [('A', '김하나')]]
        self.refused('HEADER_REQUIRED', book(late))
        just = [[('A', '줄 %d' % n)] for n in range(xlsx_names.HEADER_ROWS - 1)] + [[('A', '이름')], [('A', '김하나')]]
        self.assertEqual(xlsx_names.read_names(book(just)), ['김하나'])

    def test_a_hyperlink_in_the_sheet_is_ignored_and_never_followed(self):
        link = '<Relationship Id="rId9" Type="%s/hyperlink" Target="mailto:someone@example.invalid" TargetMode="External"/>' % REL
        rows = [[('A', '이름'), ('B', '메일')], [('A', '김하나'), ('B', 'someone@example.invalid')]]
        self.assertEqual(xlsx_names.read_names(book(rows, sheet_rels=link)), ['김하나'])

    def test_other_outside_content_is_still_refused(self):
        rows = [[('A', '이름')], [('A', '김하나')]]
        other = '<Relationship Id="rId9" Type="%s/externalLinkPath" Target="file:///other.xlsx" TargetMode="External"/>' % REL
        self.refused('EXTERNAL_CONTENT', book(rows, sheet_rels=other))
        self.refused('EXTERNAL_CONTENT', book(rows, extra={'xl/externalLinks/externalLink1.xml': '<x/>'}))
        self.refused('EXTERNAL_CONTENT', book(rows, extra={'xl/vbaProject.bin': 'x'}))

    def test_a_formula_in_the_name_column_and_an_empty_list_are_refused(self):
        self.refused('FORMULA_IN_NAME', book([[('A', '이름')], [('A', 'B2', True)]]))
        self.assertEqual(xlsx_names.read_names(book([[('A', '이름'), ('B', '합')], [('A', '김하나'), ('B', '1+1', True)]])), ['김하나'])
        self.refused('NAMES_EMPTY', book([[('A', '이름')]]))
        self.refused('INVALID', b'not a workbook')


class TemplateSaveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='name-template-test-')
        self.folder = Path(self.temp.name).resolve() / 'Downloads' / 'OmniForge'
        self.opened = []
        self.app = SimpleNamespace(closing=False, downloads_root=self.folder, _open_runner=self.runner)

    def tearDown(self): self.temp.cleanup()

    def runner(self, argv, **kwargs):
        self.opened.append(argv); return SimpleNamespace(returncode=0)

    def save(self):
        return web.Application.markdown_batch_operation(self.app, 'names-template-save', {})

    def test_saves_under_its_plain_name_and_shows_it_in_finder_without_opening_it(self):
        result = self.save(); path = self.folder / xlsx_names.TEMPLATE_NAME
        self.assertEqual(result, {'path': str(path), 'name': 'OmniForge_이름명단_양식.xlsx', 'shown_in_finder': True})
        self.assertEqual(path.read_bytes(), xlsx_names.template_bytes())
        self.assertEqual(self.opened, [['/usr/bin/open', '-R', str(path)]])
        self.assertEqual(xlsx_names.read_names(path.read_bytes()), ['홍길동', '허준'])

    def test_same_file_is_reused_and_a_different_one_is_never_overwritten(self):
        first = Path(self.save()['path']); self.assertEqual(Path(self.save()['path']), first)
        self.assertEqual(len(list(self.folder.iterdir())), 1)
        first.write_bytes(b'my own roster')  # the user filled the template in under the same name
        second = Path(self.save()['path'])
        self.assertEqual(second.name, 'OmniForge_이름명단_양식 (2).xlsx')
        self.assertEqual(first.read_bytes(), b'my own roster'); self.assertEqual(second.read_bytes(), xlsx_names.template_bytes())

    def test_a_finder_failure_still_reports_the_saved_file(self):
        self.app._open_runner = lambda argv, **kwargs: SimpleNamespace(returncode=1)
        result = self.save()
        self.assertFalse(result['shown_in_finder']); self.assertTrue(Path(result['path']).is_file())

    def test_extra_request_fields_are_refused(self):
        with self.assertRaises(web.Problem): web.Application.markdown_batch_operation(self.app, 'names-template-save', {'path': '/tmp/x'})
        self.assertFalse(self.folder.exists())


class DroppedNameListTests(unittest.TestCase):
    """The native app hands a dropped file over as a path; the server reads only a plain .xlsx it may read."""
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='name-drop-test-')
        self.folder = Path(self.temp.name).resolve() / '명단'; self.folder.mkdir()
        self.outside = Path(self.temp.name).resolve() / '밖'; self.outside.mkdir()
        self.app = SimpleNamespace(closing=False, _native_md_path=self.scope)
        self.app._name_list_file = lambda value, limit: web.Application._name_list_file(self.app, value, limit)
        self.file = self.folder / '3학년 명단.xlsx'
        self.file.write_bytes(book([[('A', '이름')], [('A', '김하나')], [('A', '김하나')], [('A', '이두리')]]))

    def tearDown(self): self.temp.cleanup()

    def scope(self, supplied, **kwargs):
        if not Path(supplied).is_relative_to(self.folder): raise web.Problem(403, 'NATIVE_MD_INPUT_OUT_OF_SCOPE')
        return supplied

    def read(self, body):
        return web.Application.markdown_batch_operation(self.app, 'names-import', body)

    def refused(self, body, code='NAME_LIST_INVALID'):
        with self.assertRaises(web.Problem) as caught: self.read(body)
        self.assertEqual(caught.exception.code, code)

    def test_a_dropped_workbook_is_read_with_its_counts(self):
        self.assertEqual(self.read({'path': str(self.file)}), {'names': ['김하나', '이두리'], 'duplicates': 1, 'examples': [], 'short': 0, 'count': 2})

    def test_an_upload_answers_with_the_same_counts(self):
        import base64
        self.assertEqual(self.read({'xlsx_base64': base64.b64encode(self.file.read_bytes()).decode()})['duplicates'], 1)

    def test_anything_but_a_plain_workbook_the_app_may_read_is_refused(self):
        link = self.folder / 'link.xlsx'; link.symlink_to(self.file)
        other = self.folder / '명단.xls'; other.write_bytes(self.file.read_bytes())
        folder = self.folder / '폴더.xlsx'; folder.mkdir()
        away = self.outside / '명단.xlsx'; away.write_bytes(self.file.read_bytes())
        (self.folder / '바로가기').symlink_to(self.outside)
        for path in (link, other, folder, self.folder / '없음.xlsx', self.folder / '바로가기' / '명단.xlsx', '명단.xlsx', str(self.file) + '\0', str(self.folder / '..' / '명단' / self.file.name), 7):
            self.refused({'path': path if isinstance(path, int) else str(path)})
        self.refused({'path': str(away)}, 'NATIVE_MD_INPUT_OUT_OF_SCOPE')
        with self.assertRaises(web.Problem): self.read({'path': str(self.file), 'xlsx_base64': ''})
        for body in (['path'], None, 7):  # not an object: refused like every other request, never a crash
            with self.assertRaises(web.Problem): self.read(body)

    def test_a_workbook_over_the_limit_is_refused_before_it_is_read(self):
        with open(self.file, 'ab') as out: out.truncate(xlsx_names.MAX_INPUT + 1)
        self.refused({'path': str(self.file)}, 'NAME_LIST_TOO_LARGE')


if __name__ == '__main__':
    unittest.main()
