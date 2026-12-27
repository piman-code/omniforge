"""글자 없는 스캔 PDF의 글자 인식 길. 합성 자료만 쓴다: 인식 결과는 지어낸 줄, 실제 인식은 이 검사가 그린 그림 한 장."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from omniforge import failed_folder, pdf_scan_ocr, review, vision_text
from omniforge.quality import PAGE_PATTERN


def line(text, x, y, w=.2, h=.02, confidence=.9):
    return {'text': text, 'confidence': confidence, 'x': x, 'y': y, 'w': w, 'h': h}


class LiteralText(unittest.TestCase):
    def test_recognized_characters_never_become_markup(self):
        cases = {'<script>x</script>': '&lt;script&gt;x&lt;/script&gt;', '# 제목': '\\# 제목', '![a](b)': '\\!\\[a\\]\\(b\\)',
                 '- 항목': '\\- 항목', '1. 첫째': '1\\. 첫째', '---': '\\---', '[[노트]]': '\\[\\[노트\\]\\]',
                 'a | b': 'a \\| b', '50%% 숨김 %%': '50\\%\\% 숨김 \\%\\%', '-': '\\-', '--': '\\--', '3.': '3\\.', '===': '\\=\\=\\=',
                 'https://example.com www.example.com': 'https:\\/\\/example.com www\\.example.com', '가\t나\u202e다': '가 나다', '`code`': '\\`code\\`', '$x^2$': '\\$x\\^2\\$', '<!-- page: 9 -->': '&lt;\\!-- page: 9 --&gt;'}
        for raw, expected in cases.items():
            self.assertEqual(pdf_scan_ocr._literal(raw), expected, raw)
        self.assertEqual(pdf_scan_ocr._literal('3.42초, 2026-12-26 (월)'), '3.42초, 2026-12-26 \\(월\\)', 'numbers and dates stay readable')
        self.assertEqual(pdf_scan_ocr._literal('a\x00b\x1bc'), 'abc')


class PageText(unittest.TestCase):
    def test_two_columns_keep_the_recognizer_order(self):
        lines = [line('왼쪽 1', .1, .1), line('왼쪽 2', .1, .2), line('오른쪽 1', .6, .1), line('오른쪽 2', .6, .2)]
        self.assertEqual(pdf_scan_ocr.page_text(lines), ('왼쪽 1\n왼쪽 2\n오른쪽 1\n오른쪽 2', 0))

    def test_grid_read_column_by_column_is_written_row_by_row(self):
        cells = [['이름', '국어', '수학'], ['가', '90', '85'], ['나', '70', '95']]
        columns = [line(cells[r][c], .1 + .3 * c, .3 + .05 * r) for c in range(3) for r in range(3)]   # column order, as Vision reads a grid
        text, rows = pdf_scan_ocr.page_text([line('성적표', .1, .1)] + columns + [line('끝.', .1, .8)])
        self.assertEqual(text, '성적표\n이름 \\| 국어 \\| 수학\n가 \\| 90 \\| 85\n나 \\| 70 \\| 95\n끝.')
        self.assertEqual(rows, 3)

    def test_text_set_in_three_columns_is_not_a_table(self):
        columns = [line('단 %d의 %d째 줄 본문이 이어진다' % (c, r), .05 + .32 * c, .2 + .03 * r, w=.29) for c in range(3) for r in range(4)]
        text, rows = pdf_scan_ocr.page_text(columns)
        self.assertEqual((rows, text.splitlines()[:5]), (0, [row['text'] for row in columns[:5]]))

    def test_blank_lines_are_dropped(self):
        self.assertEqual(pdf_scan_ocr.page_text([line('  ', .1, .1), line('글', .1, .2)]), ('글', 0))


class ConvertScanned(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.run = Path(self.temp.name) / 'run'; self.payload = self.run / 'out'; self.payload.mkdir(parents=True)
        self.copy = self.run / 'source.pdf'; self.copy.write_bytes(b'%PDF-synthetic scan')

    def result(self, pages):
        return {'page_count': len(pages), 'pymupdf_version': 'x', 'engine': {'name': 'Apple Vision VNRecognizeTextRequest', 'revision': 3},
                'pages': [{'page': n, 'width': 1654, 'height': 2339, 'dpi': 200, 'page_rotation': 0, 'pixel_sha256': 'p' * 64,
                           'source_text_characters': 0, 'seconds': .4, 'lines': lines} for n, lines in enumerate(pages, 1)]}

    def convert(self, document, **change):
        result = {**self.result(document), **change}
        with patch.object(pdf_scan_ocr, '_recognize', return_value=result):
            return pdf_scan_ocr.convert_scanned(self.copy, self.payload, self.run, page_count=len(document), timeout=60)

    def test_result_always_needs_review_and_says_so_in_the_note(self):
        quality, summary = self.convert([[line('가정통신문', .1, .1), line('# 2026학년도', .1, .2)], [], [line('끝', .1, .1, confidence=.3)]])
        self.assertEqual((quality['status'], quality['review_reasons']),
                         ('needs_review', [pdf_scan_ocr.REASON, pdf_scan_ocr.EMPTY_REASON]))
        text = (self.payload / 'source.md').read_text()
        self.assertTrue(text.startswith('> [!warning] 글자 인식(OCR)으로 읽은 문서입니다\n'))
        self.assertEqual([int(m.group(1)) for m in PAGE_PATTERN.finditer(text)], [1, 2, 3])
        self.assertIn('가정통신문\n\\# 2026학년도', text)
        self.assertIn('이 쪽에서는 글자를 인식하지 못했습니다', text)
        document = json.loads((self.payload / 'source.json').read_text())
        self.assertEqual((document['schema'], [p['page'] for p in document['pages']]), ('omniforge.pdf-source-text.v1', [1, 2, 3]))
        evidence = json.loads((self.payload / 'scan-text-evidence.json').read_text())
        self.assertEqual((evidence['quality_approved'], evidence['ocr_used'], evidence['pages'][0]['lines']), (False, True, 2))
        self.assertEqual((summary['pages_without_recognized_text'], summary['low_confidence_pages'], summary['network_denied']), ([2], [3], True))
        guidance = review.markdown(review.present(quality, {}))
        self.assertIn('글자 인식(OCR)으로 읽었습니다', guidance)
        self.assertIn('글자를 인식하지 못한 쪽이 있습니다', guidance)

    def test_nothing_recognized_is_a_failure_with_a_plain_cause(self):
        with self.assertRaisesRegex(ValueError, '^SCAN_TEXT_NOT_RECOGNIZED$'):
            self.convert([[], [line('   ', .1, .1)]])
        self.assertEqual(list(self.payload.iterdir()), [])
        self.assertEqual((failed_folder.REASON_CAUSE['OCR_REQUIRED_NO_EXTRACTABLE_TEXT'], '다시 시도해 보세요' in failed_folder.CAUSES['scanold']({})),
                         ('scanold', True), 'a scan refused by an earlier version is no longer told that recognition was tried')
        with patch.object(pdf_scan_ocr, '_recognize', return_value=self.result([[], []])):
            quality, _ = pdf_scan_ocr.convert_scanned(self.copy, self.payload, self.run, page_count=2, timeout=60, allow_unrecognized=True)
        self.assertEqual(quality['dimensions']['text_integrity']['pages_without_recognized_text'], [1, 2], 'a blank page range is passed on to the merger')
        self.assertEqual(failed_folder.REASON_CAUSE['SCAN_TEXT_NOT_RECOGNIZED'], 'scan')
        self.assertIn('글자 인식(OCR)을 해 봤지만', failed_folder.CAUSES['scan']({}))

    def test_the_worker_keeps_the_account_home(self):
        # 조립된 앱에서 작업 프로세스는 데이터 폴더를 계정 홈과 대조한다. HOME을 작업 폴더로 주면 그 대조가 깨진다.
        seen = {}
        def run(command, **options):
            seen.update(options); return 1
        def allocate(path):
            path.mkdir(parents=True); return path
        with patch('omniforge.convert.allocate_run', allocate), patch('omniforge.process.run_process', run), \
                self.assertRaisesRegex(ValueError, '^PDF_SCAN_OCR_FAILED$'):
            pdf_scan_ocr._recognize(self.copy, self.run, 60, None, None)
        self.assertNotIn('HOME', seen['env'])
        self.assertTrue(seen['deny_network'])

    def test_a_result_that_does_not_match_the_document_is_refused(self):
        for change in ({'page_count': 3}, {'pages': self.result([[line('가', .1, .1)]])['pages'] * 2}):
            with self.assertRaisesRegex(ValueError, '^PDF_SCAN_OCR_PROOF_CHANGED$'):
                self.convert([[line('가', .1, .1)], []], **change)
        layered = self.result([[line('가', .1, .1)]]); layered['pages'][0]['source_text_characters'] = 5
        with patch.object(pdf_scan_ocr, '_recognize', return_value=layered), self.assertRaisesRegex(ValueError, '^PDF_SCAN_OCR_PROOF_CHANGED$'):
            pdf_scan_ocr.convert_scanned(self.copy, self.payload, self.run, page_count=1, timeout=60)

    def test_page_limit(self):
        with self.assertRaisesRegex(ValueError, '^PDF_SCAN_OCR_PAGE_LIMIT$'):
            pdf_scan_ocr.convert_scanned(self.copy, self.payload, self.run, page_count=pdf_scan_ocr.MAX_PAGES + 1, timeout=60)


class ConverterBranch(unittest.TestCase):
    def test_only_a_pdf_without_any_text_layer_takes_the_recognition_route(self):
        text = (Path(__file__).resolve().parents[1] / 'src/omniforge/convert.py').read_text()
        guard = text.index("if (not any(text.strip() for text in pages)")
        route = text.index('pdf_scan_ocr.convert_scanned(', guard)
        after = text.index("if profile['options'].get('resource_admission',{}).get('route')=='bounded_source_text_and_image':", guard)
        self.assertLess(route, after, 'the recognition call sits inside the no-text branch')
        self.assertEqual(text.count('pdf_scan_ocr.convert_scanned('), 1)
        worker = (Path(__file__).resolve().parents[1] / 'src/omniforge/pdf_scan_ocr.py').read_text()
        self.assertIn('deny_network=True', worker, 'the recognizing process is started with the network denied')


@unittest.skipUnless(sys.platform == 'darwin' and __import__('platform').machine() == 'arm64', 'macOS Vision on Apple silicon')
class VisionRecognition(unittest.TestCase):
    def test_reads_korean_and_numbers_from_a_drawn_page(self):
        import pymupdf
        font = '/System/Library/Fonts/Supplemental/AppleGothic.ttf'
        if not Path(font).is_file():
            self.skipTest('font for the synthetic page is not on this Mac')
        with pymupdf.open() as doc:
            page = doc.new_page(width=595, height=842)
            page.insert_text((60, 100), '학부모 상담 주간 운영 안내', fontsize=16, fontfile=font, fontname='kf')
            page.insert_text((60, 140), '평균 처리 시간은 3.42초이다. Total 1,250 pages.', fontsize=12, fontfile=font, fontname='kf')
            image = page.get_pixmap(matrix=pymupdf.Matrix(200 / 72, 200 / 72), alpha=False).tobytes('png')
        read = vision_text.recognize(image)
        text = '\n'.join(row['text'] for row in read['lines'])
        for expected in ('학부모 상담 주간 운영 안내', '3.42', '1,250'):
            self.assertIn(expected, text)
        first = read['lines'][0]
        self.assertTrue(0 <= first['x'] <= 1 and 0 <= first['y'] < .2 and 0 < first['confidence'] <= 1, first)

    def test_unreadable_image_is_an_error(self):
        with self.assertRaisesRegex(RuntimeError, '^VISION_IMAGE_UNREADABLE$'):
            vision_text.recognize(b'not an image')


if __name__ == '__main__':
    unittest.main()
