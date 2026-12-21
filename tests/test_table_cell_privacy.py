"""Table cells: birth dates under an HTML header cell, and header cells are not names.

Converted PDFs keep tables as HTML (one <tr> per line, <th> headers, rowspan),
so a 생년월일 column there must be read like a Markdown one. A header label such
as 이메일 is a column name, never a person. All data is synthetic.
"""
import unittest
import test_note_operations as base
from omniforge import name_detection, personal_patterns


def birth(text):
    return [text[a:b] for a, b in personal_patterns.occurrences(text, 'birth_date')]


def names(text):
    return [text[a:b] for a, b in name_detection.name_candidates(text)]


HTML = ('<table>\n'
        '<tr><th>이름</th><th>생년월일</th><th rowspan="2">비고</th><th>시행일</th></tr>\n'
        '<tr><td>김가상</td><td>2008-03-15</td><td>2026-10-24</td></tr>\n'
        '<tr><td>박서연</td><td><p>2009.04.02</p></td><td>메모</td><td>2026.10.25</td></tr>\n'
        '</table>\n')


class HtmlBirthColumn(unittest.TestCase):
    def test_dates_under_a_birth_header_cell_count_and_other_dates_do_not(self):
        # Row 2 shifts left of the rowspan cell; 시행일 dates stay unmasked.
        self.assertEqual(birth(HTML), ['2008-03-15', '2009.04.02'])

    def test_td_header_row_colspan_and_form_layout(self):
        td_header = ('<table><tr><td colspan="2">학생</td><td>생년월일</td></tr>'
                     '<tr><td>1</td><td>김가상</td><td>2008. 3. 15.</td></tr></table>')
        self.assertEqual(birth(td_header), ['2008. 3. 15'])
        self.assertEqual(birth('| 생년월일 |\n|---|\n| 2008. 3. 15. |\n'), ['2008. 3. 15'])
        form = '<table><tr><td>성명</td><td>김가상</td><td>생년월일</td><td>2008.03.15</td></tr></table>'
        self.assertEqual(birth(form), ['2008.03.15'])

    def test_no_header_no_candidate_and_no_dates_assembled_across_tags(self):
        self.assertEqual(birth('<table><tr><th>시행일</th></tr><tr><td>2026-10-24</td></tr></table>'), [])
        split = '<table><tr><th>생년월일</th></tr><tr><td>2008<b>-03-15</b></td></tr></table>'
        self.assertEqual(birth(split), [])
        self.assertEqual(birth('<table><tr><th>생년월일</th></tr><tr><td>2008-03-15 오전</td></tr></table>'), [])


class HeaderCellsAreNotNames(unittest.TestCase):
    def test_markdown_header_row_and_html_th_are_skipped(self):
        markdown = '| 이메일 | 이름 |\n|---|---|\n| kim@ex.org | 김가상 |\n'
        self.assertEqual(names(markdown), ['김가상'])
        html = '<table><tr><th>이메일</th><th>강사명</th></tr><tr><td>kim@ex.org</td><td>김가상</td></tr></table>'
        self.assertEqual(names(html), ['김가상'])

    def test_header_words_inside_td_rows_are_ordinary_words(self):
        self.assertEqual(names('<table><tr><td>이메일</td><td>휴대폰</td></tr><tr><td>김가상</td><td>-</td></tr></table>'),
                         ['김가상'])

    def test_a_name_in_the_first_data_row_is_still_found(self):
        self.assertEqual(names('| 김가상 | 박서연 |\n| 최민준 | 비고 |\n'), ['김가상', '박서연', '최민준'])


class PreviewPath(unittest.TestCase):
    """The real preview splits notes into blocks; a multi-line HTML table keeps its header."""
    tearDown = base.NotesTests.tearDown; write = base.NotesTests.write; call = base.NotesTests.call
    batch = base.NotesTests.batch; review = base.NotesTests.review

    def setUp(self):
        base.NotesTests.setUp(self)
        self.app._note_backup_root = self.root / 'backups'
        self.app._note_backup_root.mkdir(mode=0o700)

    def test_html_table_birth_column_and_names_in_preview(self):
        rows = ''.join(f'<tr><td>학생{i}</td><td>2008.03.{i % 28 + 1:02d}</td><td>2026.10.24</td></tr>\n' for i in range(60))
        self.write('명단.md', '# 명단\n\n<table>\n<tr><th>이름</th><th>생년월일</th><th>작성일</th></tr>\n' + rows +
                   '<tr><td>김가상</td><td>2009-04-02</td><td>2026.10.24</td></tr>\n</table>\n\n'
                   '| 이메일 | 연락 |\n|---|---|\n| kim@ex.org | 김가상 |\n')
        job = self.batch([{'mode': 'mask', 'pattern_kind': 'birth_date', 'mask_style': 'type'},
                          {'mode': 'mask', 'pattern_kind': 'name', 'mask_style': 'type'}])
        manager = self.app.markdown_batch
        self.assertEqual(manager.status(job)['state'], 'preview_ready')
        births = {m['text'] for m in manager.matches(job, pattern_kind='birth_date')['items']}
        self.assertEqual(manager.matches(job, pattern_kind='birth_date')['total'], 61)
        self.assertNotIn('2026.10.24', births)
        found = {m['text'] for m in manager.matches(job, pattern_kind='name')['items']}
        self.assertIn('김가상', found)
        self.assertNotIn('이메일', found)

    def preview_births(self, body):
        self.write('표.md', body)
        job = self.batch([{'mode': 'mask', 'pattern_kind': 'birth_date', 'mask_style': 'type'}])
        manager = self.app.markdown_batch
        self.assertEqual(manager.status(job)['state'], 'preview_ready')
        return manager.matches(job, pattern_kind='birth_date')['total']

    @staticmethod
    def cell_per_line(rows):
        """Converter-like layout: every <tr>/<td> on its own line."""
        head = '<table>\n<tr>\n<th>이름</th>\n<th>생년월일</th>\n<th>비고</th>\n</tr>\n'
        return head + ''.join(f'<tr>\n<td>학생{i}</td>\n<td>2008.03.{i % 28 + 1:02d}</td>\n<td>{note}</td>\n</tr>\n'
                              for i, note in enumerate(rows)) + '</table>\n'

    def test_a_cell_with_a_pipe_does_not_hide_the_table(self):
        # A line with a literal '|' is its own preview block, cutting the table in two.
        notes = ['메모'] * 3 + ['가 | 나'] + ['메모'] * 2
        self.assertEqual(self.preview_births(self.cell_per_line(notes)), 6)

    def test_a_table_larger_than_one_preview_block_keeps_its_header(self):
        notes = ['긴 설명 ' * 30] * 1200
        body = self.cell_per_line(notes)
        self.assertGreater(len(body.encode()), 256 * 1024 + 64 * 1024)  # more than one block plus overlap
        self.assertEqual(self.preview_births(body), 1200)


    @staticmethod
    def lines(rows):
        """Rows as lists of (attributes, text) cells, one tag per line like the converter."""
        out = ['<table>']
        for row in rows:
            out.append('<tr>')
            out.extend(f'<td{attrs}>{text}</td>' for attrs, text in row)
            out.append('</tr>')
        return '\n'.join(out + ['</table>']) + '\n'

    def births_in_preview(self, body):
        self.write('표.md', body)
        job = self.batch([{'mode': 'mask', 'pattern_kind': 'birth_date', 'mask_style': 'type'}])
        manager = self.app.markdown_batch
        self.assertEqual(manager.status(job)['state'], 'preview_ready')
        found, offset = [], 0
        while True:  # the list is paged
            page = manager.matches(job, offset=offset, pattern_kind='birth_date')
            found.extend(m['text'] for m in page['items'])
            offset += len(page['items'])
            if not page['items'] or offset >= page['total']:
                return sorted(found)

    def test_two_row_header_split_by_a_pipe_line(self):
        head = [[(' rowspan="2"', '이름'), (' colspan="2"', '정보')], [('', '생년월일'), ('', '입학일')]]
        data = [[('', '학생 | 반장' if i == 1 else f'학생{i}'), ('', f'2008.03.1{i}'), ('', '2024.03.02')] for i in range(3)]
        self.assertEqual(self.births_in_preview(self.lines(head + data)), ['2008.03.10', '2008.03.11', '2008.03.12'])

    def test_admission_date_first_is_never_taken_for_a_birth_date(self):
        head = [[(' rowspan="2"', '이름'), (' colspan="2"', '정보')], [('', '입학일'), ('', '생년월일')]]
        data = [[('', '학생 | 반장' if i == 1 else f'학생{i}'), ('', '2024.03.02'), ('', f'2008.03.1{i}')] for i in range(3)]
        self.assertEqual(self.births_in_preview(self.lines(head + data)), ['2008.03.10', '2008.03.11', '2008.03.12'])

    def test_a_merged_cell_crossing_the_split_keeps_columns(self):
        head = [[('', '반'), ('', '이름'), ('', '생년월일')]]
        data = [[(' rowspan="3"', '1반'), ('', '학생0'), ('', '2008.03.10')],
                [('', '학생 | 반장'), ('', '2008.03.11')],
                [('', '학생2'), ('', '2008.03.12')]]
        self.assertEqual(self.births_in_preview(self.lines(head + data)), ['2008.03.10', '2008.03.11', '2008.03.12'])


    def test_a_large_class_list_with_merged_class_cells(self):
        # Over one preview block: the next block repeats the previous block's tail,
        # which must not count twice against the 30-row class cells.
        rows = [[('', '반'), ('', '이름'), ('', '생년월일'), ('', '입학일'), ('', '비고')]]
        for group in range(40):
            for i in range(30):
                cells = [(' rowspan="30"', f'{group + 1}반')] if i == 0 else []
                rows.append(cells + [('', f'학생{i}'), ('', f'2008.0{group % 9 + 1}.{i % 28 + 1:02d}'),
                                     ('', '2024.03.02'), ('', '비고 ' * 40)])
        body = self.lines(rows)
        self.assertGreater(len(body.encode()), 256 * 1024 + 64 * 1024)
        found = self.births_in_preview(body)
        self.assertEqual(len(found), 1200)
        self.assertNotIn('2024.03.02', found)


class HeadAcrossBlocks(unittest.TestCase):
    def test_header_row_is_carried_until_the_table_closes(self):
        synthetic = '<table><tr><td></td><td>생년월일</td></tr>'
        head = personal_patterns.html_table_head('', '<table>\n<tr><th>이름</th><th>생년월일</th></tr>\n<tr><td>a</td>')
        self.assertEqual(head, synthetic + '<tr><td>a</td>')  # the open row travels with it
        head = personal_patterns.html_table_head(head, '<td>2008-03-15</td></tr>\n<tr><td>b</td><td>2009-04-02</td></tr>\n')
        self.assertEqual(head, synthetic)
        self.assertEqual(birth(head + '<tr><td>c</td><td>2008-03-15</td></tr>\n'), ['2008-03-15'])
        self.assertEqual(personal_patterns.html_table_head(head, '</table>\n본문'), '')
        self.assertEqual(personal_patterns.html_table_head('', '본문만 있음'), '')

    def test_a_rowspan_still_open_is_carried_with_its_remaining_rows(self):
        text = '<table><tr><td>반</td><td>생년월일</td></tr><tr><td rowspan="3">1반</td><td>2008-03-15</td></tr>'
        self.assertEqual(personal_patterns.html_table_head('', text),
                         '<table><tr><td rowspan="3"></td><td>생년월일</td></tr>')

if __name__ == '__main__':
    unittest.main()
