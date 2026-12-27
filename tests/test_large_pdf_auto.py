"""큰 PDF가 사람 손 없이 끝까지 가는 길: 나누기 요청이 붙은 재시도, 메모리로 실패한 범위 이어 가기,
지난번 실패의 자동 재변환, 잘라 낸 범위 대조의 메모리, 쪽 경계 안내. 합성 자료만 쓴다."""
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from omniforge import library_failure, pdf_chunks, review, vault_sync as vs
from omniforge.conversion_options import SMALL_SPLIT_PAGES, request_small_split


class RetryWithSplitRequest(unittest.TestCase):
    """The worker checks a frozen retry request against the profile it computes itself. A document asked to be
    converted in small ranges was frozen with that option, so the check has to apply it too."""

    def validate(self, split):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        queue = Path(temp.name) / 'queue'; queue.mkdir()
        source = Path(temp.name) / 'in' / 'a.pdf'; source.parent.mkdir(); source.write_bytes(b'%PDF-synthetic')
        with sqlite3.connect(queue / 'queue.sqlite') as db:
            db.execute('CREATE TABLE retry_targets(request_id TEXT, job_id TEXT, state TEXT, attempt_id INTEGER)')
            db.execute("INSERT INTO retry_targets VALUES('r','PDF000001','pending',NULL)")
        if split:
            request_small_split(queue, 'PDF000001')
        options = {'markdown_with_html': False, 'split_pdf': True, 'pdf_chunk_pages': 40}
        profile = lambda source, **kwargs: {'options': dict(sorted(kwargs.items()))}
        frozen = profile(source, **library_failure._item_options(queue, 'PDF000001', options))
        binding = {'state_root': temp.name, 'library_id': 'L', 'config': {'input_root': str(source.parent)}, 'conversion_options': options}

        @contextmanager
        def database(path):
            db = sqlite3.connect(path)
            try: yield db
            finally: db.close()
        lib = type('Lib', (), {'load_binding': staticmethod(lambda q: binding), 'Libraries': staticmethod(lambda root: object()),
                               'database': staticmethod(database), 'snapshot': staticmethod(lambda p: {'s': 1}),
                               'source_digest': staticmethod(lambda p, cancelled: 'h')})
        item = {'document_id': 'D', 'relative_path': 'a.pdf', 'snapshot_json': json.dumps({'s': 1})}
        request = {'request_id': 'r', 'targets': [{'job_id': 'PDF000001', 'document_id': 'D', 'relative_path': 'a.pdf',
                                                   'source_hash': 'h', 'profile': frozen, 'prior_failure': {}}]}
        with patch.object(library_failure, '_lib', return_value=lib), \
                patch.object(library_failure, 'frozen_item', return_value=(None, item)), \
                patch.object(library_failure, 'verify_reference'), \
                patch.object(library_failure.batch, 'source_profile', side_effect=profile):
            library_failure._validate_targets(queue, request)
        return frozen

    def test_request_frozen_with_small_ranges_is_accepted(self):
        frozen = self.validate(split=True)
        self.assertEqual((frozen['options']['pdf_chunk_pages'], frozen['options']['split_small']), (SMALL_SPLIT_PAGES, True))

    def test_request_without_a_split_is_unchanged(self):
        self.assertEqual(self.validate(split=False)['options'], {'markdown_with_html': False, 'pdf_chunk_pages': 40, 'split_pdf': True})


class Queue(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.queue = self.make('queue', [])
        self.calls = []
        app = type('App', (), {})()
        app.root = self.root
        app.queue = lambda key: self.queue
        app.start_library = lambda key, action, body, only_jobs=None: self.calls.append((action, only_jobs))
        self.service = vs.VaultSync(app)

    def make(self, name, rows, attempts=(), prior=()):
        queue = self.root / name; queue.mkdir()
        with sqlite3.connect(queue / 'queue.sqlite') as db:
            db.executescript('CREATE TABLE jobs(id TEXT, state TEXT, error TEXT);'
                             'CREATE TABLE library_items(job_id TEXT, relative_path TEXT);'
                             'CREATE TABLE attempts(id INTEGER, job_id TEXT);'
                             'CREATE TABLE prior_failures(job_id TEXT PRIMARY KEY, reference_json TEXT NOT NULL);')
            db.executemany('INSERT INTO jobs VALUES(?,?,?)', [r[:3] for r in rows])
            db.executemany('INSERT INTO library_items VALUES(?,?)', [(r[0], r[3]) for r in rows])
            db.executemany('INSERT INTO attempts VALUES(?,?)', attempts)
            db.executemany('INSERT INTO prior_failures VALUES(?,?)', [(job, json.dumps(ref)) for job, ref in prior])
        return queue

    def receipt(self, queue, job, first, last, status, ledger='chunk-ledger-abc'):
        folder = queue / 'items' / job / ledger / 'ranges' / ('pages-%06d-%06d' % (first, last))
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'receipt-000001.json').write_text(json.dumps({'first_page': first, 'last_page': last, 'status': status}))


class MemoryFailedRangeGoesOn(Queue):
    """2026-12-26: a 170-page, 197 MB PDF met the memory budget in its first 40-page range and nothing went on."""

    def test_a_range_that_met_the_memory_budget_is_retried_smaller(self):
        self.queue = self.make('q1', [('PDF000006', 'failed', 'DOCUMENT_MEMORY_BUDGET_EXCEEDED', 'a/큰.pdf')])
        self.receipt(self.queue, 'PDF000006', 1, 40, 'failed')
        job = {'queue_id': 'q'}
        self.assertEqual(vs._small_split_candidates(self.queue), [], 'already in ranges: its ledger goes on instead')
        self.assertTrue(self.service._continue_long(job, {'state': 'finished'}))
        self.assertEqual(self.calls, [('retry', ['PDF000006'])])
        self.assertFalse(self.service._continue_long(job, {'state': 'finished'}), 'no new range outcome: no further round')
        self.receipt(self.queue, 'PDF000006', 1, 20, 'completed')   # the halves the retry made
        self.receipt(self.queue, 'PDF000006', 21, 40, 'failed')
        self.assertTrue(self.service._continue_long(job, {'state': 'finished'}))
        self.assertEqual(job['long_rounds'], 2)

    def test_whole_document_memory_failure_without_ranges_is_not_a_long_round(self):
        self.queue = self.make('q2', [('PDF000001', 'failed', 'DOCUMENT_MEMORY_BUDGET_EXCEEDED', 'a/통째.pdf')])
        self.assertEqual(vs._long_pdf_progress(self.queue), {})
        self.assertEqual(vs._small_split_candidates(self.queue), [('PDF000001', 'a/통째.pdf')])


class EarlierFailureIsRetriedInSmallRanges(Queue):
    def earlier(self, name, split):
        queue = self.make(name, [], attempts=[(7, 'PDF000006')])
        if split:
            request_small_split(queue, 'PDF000006')
        return {'queue_path': str(queue), 'attempt_id': 7, 'error': 'DOCUMENT_MEMORY_BUDGET_EXCEEDED'}

    def current(self, refs):
        rows = [('PDF000001', 'deferred_failed', 'DOCUMENT_MEMORY_BUDGET_EXCEEDED', 'a/큰.pdf'),
                ('PDF000002', 'deferred_failed', 'OCR_REQUIRED_NO_EXTRACTABLE_TEXT', 'a/다른 이유.pdf'),
                ('PDF000003', 'deferred_failed', 'LIBRARY_FILE_TIMEOUT', 'a/이미 작게 해 본.pdf')]
        self.queue = self.make('now', rows, prior=refs)

    def test_size_failure_never_tried_small_is_retried_once_without_asking(self):
        self.current([('PDF000001', self.earlier('old-a', split=False)), ('PDF000003', self.earlier('old-b', split=True))])
        job = {'queue_id': 'q'}
        self.assertTrue(self.service._retry_deferred(job, {'state': 'finished'}))
        self.assertEqual(self.calls, [('retry', ['PDF000001', 'PDF000002'])])
        self.assertTrue((self.queue / 'split-requests' / 'PDF000001.json').is_file())
        self.assertFalse((self.queue / 'split-requests' / 'PDF000002.json').exists())
        self.assertFalse((self.queue / 'split-requests' / 'PDF000003.json').exists(), 'failed in small ranges before: left to the user')
        self.assertFalse(self.service._retry_deferred(job, {'state': 'finished'}), 'once per saving run')
        self.assertEqual(len(self.calls), 1)

    def test_scan_refused_by_an_earlier_version_is_read_now(self):
        self.current([])
        job = {'queue_id': 'q'}
        self.assertEqual(vs._refused_scans(self.queue), ['PDF000002'])
        self.assertTrue(self.service._retry_deferred(job, {'state': 'finished'}))
        self.assertEqual(self.calls, [('retry', ['PDF000002'])])
        self.assertFalse((self.queue / 'split-requests').exists(), 'a scan is retried whole, not in small ranges')
        self.assertFalse(self.service._retry_deferred(job, {'state': 'finished'}))

    def test_history_outside_the_queues_folder_is_not_read(self):
        elsewhere = self.root / 'other'; elsewhere.mkdir()
        outside = self.make('other/old', [], attempts=[(7, 'PDF000006')])
        self.current([('PDF000001', {'queue_path': str(outside), 'attempt_id': 7})])
        self.assertTrue(vs._split_tried_before(self.queue, 'PDF000001'))

    def test_unreadable_history_retries_nothing(self):
        self.current([('PDF000001', {'queue_path': str(self.root / 'gone'), 'attempt_id': 7}),
                      ('PDF000003', {'queue_path': 'relative', 'attempt_id': 7})])
        self.assertTrue(vs._split_tried_before(self.queue, 'PDF000001'))
        self.assertTrue(vs._split_tried_before(self.queue, 'PDF000003'))
        self.assertTrue(vs._split_tried_before(self.queue, 'PDF000009'), 'no record at all')
        self.assertTrue(self.service._retry_deferred({'queue_id': 'q'}, {'state': 'finished'}))
        self.assertEqual(self.calls, [('retry', ['PDF000002'])], 'only the refused scan; no size failure is retried')

    def test_not_after_a_stop(self):
        self.current([('PDF000001', self.earlier('old-c', split=False))])
        self.assertFalse(self.service._retry_deferred({'queue_id': 'q', 'stop_requested': True}, {'state': 'finished'}))
        self.assertFalse(self.service._retry_deferred({'queue_id': 'q'}, {'state': 'stopped'}))
        self.assertEqual(self.calls, [])


class RangeCheckMemory(unittest.TestCase):
    def ranges(self, picture):
        import pymupdf
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        source = Path(temp.name) / 's.pdf'
        with pymupdf.open() as doc:
            for n in range(5):
                page = doc.new_page()
                page.insert_text((72, 72), 'synthetic page %d' % (n + 1))
                if picture:   # 1200 x 1200 gray noise differing per page: 2 * 1200 * 1200 * 4 bytes counted for each
                    pix = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 1200, 1200), False); pix.clear_with(40 + n)
                    page.insert_image(pymupdf.Rect(72, 100, 300, 328), pixmap=pix)
            doc.save(source)
        shrunk = []
        real = pymupdf.TOOLS.store_shrink
        with pymupdf.open(source) as original, patch.object(pdf_chunks, 'STORE_RELEASE_BYTES', 20 * 1024**2), \
                patch.object(pymupdf.TOOLS, 'store_shrink', side_effect=lambda n: shrunk.append(n) or real(n)):
            self.assertTrue(pdf_chunks._save_page_range(source, Path(temp.name) / 'part.pdf', 2, 4, original=original))
            with pymupdf.open(Path(temp.name) / 'part.pdf') as derived:
                self.assertEqual([page.get_text().strip() for page in derived], ['synthetic page 2', 'synthetic page 3', 'synthetic page 4'])
        return shrunk

    def test_image_pages_release_the_cache_as_they_go(self):
        self.assertEqual(self.ranges(picture=True), [100], 'three image pages: 11 MB counted each, released once past 20 MB')

    def test_text_pages_keep_their_fonts_cached(self):
        self.assertEqual(self.ranges(picture=False), [])
        self.assertGreaterEqual(pdf_chunks.STORE_RELEASE_BYTES, 32 * 1024**2)

    def test_a_changed_page_is_still_reported(self):
        import pymupdf
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        with pymupdf.open() as original, pymupdf.open() as other:
            original.new_page().insert_text((72, 72), 'one'); other.new_page().insert_text((72, 72), 'two')
            with self.assertRaises(ValueError) as caught:
                pdf_chunks._verify_page_range(original, other, 1, 1)
        self.assertEqual((str(caught.exception), caught.exception.document_context['check']), ('PDF_CHUNK_SOURCE_PAGE_CHANGED', 'text'))


class ScanFitsTheDocumentBudget(unittest.TestCase):
    """글자 인식으로 읽는 스캔 문서가 문서 한도 안에 들어간다. 숫자는 2026-12-27 측정값(MiB)."""
    AROUND_RANGES = 340      # 쪽 나누기 길에서 인식 프로세스를 감싸는 프로세스들
    RECOGNIZING_A3 = 500     # 인식 프로세스, A3 쪽 (A4는 약 430)

    def test_a_scan_read_in_ranges_fits_with_room(self):
        from omniforge import library_limits as limits
        self.assertGreaterEqual(limits.DOCUMENT_RSS_BUDGET_BYTES, (self.AROUND_RANGES + self.RECOGNIZING_A3 + 128) * 1024**2)

    def test_one_heavy_document_inside_its_budget_leaves_room_for_the_queue(self):
        from omniforge import library_limits as limits
        queue_itself = 125   # 대기열 자신의 프로세스들
        self.assertGreaterEqual(limits.RSS_BUDGET_BYTES, limits.DOCUMENT_RSS_BUDGET_BYTES + (queue_itself + 128) * 1024**2)


class SameCauseEndsTheDocument(unittest.TestCase):
    """쪽 범위가 전부 같은, 크기와 무관한 까닭으로 실패하면 반씩 줄이며 더 돌지 않고 그 까닭으로 끝낸다."""
    def test_three_ranges_with_one_cause_end_with_that_cause(self):
        from omniforge.pdf_chunks import shared_cause
        self.assertEqual(shared_cause(['PORTABLE_DATA_ROOT_INVALID'] * 3, 0), 'PORTABLE_DATA_ROOT_INVALID')
        self.assertEqual(shared_cause(['PORTABLE_DATA_ROOT_INVALID'] * 5, 0), 'PORTABLE_DATA_ROOT_INVALID')

    def test_fewer_ranges_or_different_causes_go_on(self):
        from omniforge.pdf_chunks import shared_cause
        self.assertIsNone(shared_cause(['PORTABLE_DATA_ROOT_INVALID'] * 2, 0))
        self.assertIsNone(shared_cause(['PORTABLE_DATA_ROOT_INVALID', 'PORTABLE_DATA_ROOT_INVALID', 'PASSWORD_REQUIRED'], 0))
        self.assertIsNone(shared_cause([None, None, None], 0))

    def test_a_size_cause_is_left_to_smaller_ranges(self):
        from omniforge.pdf_chunks import shared_cause
        for code in ('DOCUMENT_MEMORY_BUDGET_EXCEEDED', 'LIBRARY_FILE_TIMEOUT', 'LIBRARY_OUTPUT_PACKAGE_LIMIT', 'PDF_SCAN_OCR_PIXEL_LIMIT'):
            self.assertIsNone(shared_cause([code] * 4, 0), code)

    def test_once_a_range_has_finished_the_rest_go_on(self):
        from omniforge.pdf_chunks import shared_cause
        self.assertIsNone(shared_cause(['PORTABLE_DATA_ROOT_INVALID'] * 3, 1))

    def test_a_converter_that_died_is_left_to_smaller_ranges(self):
        from omniforge.pdf_chunks import shared_cause
        self.assertIsNone(shared_cause(['CONVERTER_NONZERO_EXIT'] * 3, 0))

    def test_a_code_the_queue_stops_on_never_becomes_the_documents_failure(self):
        # library_parallel._failure는 이 코드들을 다시 던져 대기열 전체를 멈춘다. 쪽 범위의 실패가 그 코드로 문서 실패가 되면 안 된다.
        import ast
        from omniforge.pdf_chunks import shared_cause
        source = (Path(__file__).resolve().parents[1] / 'src/omniforge/library_parallel.py').read_text()
        function = next(n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef) and n.name == '_failure')
        codes = next(ast.literal_eval(n.value) for n in ast.walk(function) if isinstance(n, ast.Assign)
                     and getattr(n.targets[0], 'id', '') == 'integrity')
        self.assertGreater(len(codes), 20)
        for code in (*codes, 'LIBRARY_RSS_MONITOR_UNAVAILABLE', 'LIBRARY_ANYTHING', 'BUNDLE_RESULT_X', 'PROCESS_X'):
            self.assertIsNone(shared_cause([code] * 3, 0), code)

    def test_a_range_that_failed_for_another_cause_is_not_halved(self):
        from omniforge.pdf_chunks import halves_help
        self.assertFalse(halves_help({'status': 'failed', 'reason': 'PORTABLE_DATA_ROOT_INVALID'}))
        self.assertTrue(halves_help({'status': 'failed', 'reason': 'DOCUMENT_MEMORY_BUDGET_EXCEEDED'}))
        self.assertTrue(halves_help({'status': 'failed', 'error': 'ValueError'}))  # 까닭을 적기 전의 기록

    def test_finished_ranges_of_earlier_runs_are_counted(self):
        import tempfile
        from omniforge import pdf_chunks
        with tempfile.TemporaryDirectory() as temp:
            ledger = Path(temp)
            for name, status in (('pages-000001-000016', 'failed'), ('pages-000017-000032', 'completed'), ('pages-000033-000048', 'completed')):
                (ledger / 'ranges' / name).mkdir(parents=True)
                (ledger / 'ranges' / name / 'receipt-000001.json').write_text(json.dumps({'status': status}))
            (ledger / 'ranges' / 'pages-000049-000064').mkdir()
            self.assertEqual(pdf_chunks._finished_ranges(ledger), 2)

    def test_the_cause_is_not_one_the_save_goes_on_from(self):
        from omniforge import vault_sync
        self.assertNotIn('PORTABLE_DATA_ROOT_INVALID', vault_sync.LONG_PDF_CUT)


class BoundaryNote(unittest.TestCase):
    def test_note_names_the_boundaries(self):
        quality = {'review_reasons': ['pdf_chunk_boundaries_require_original_review'],
                   'boundary_review': [{'last_page': 40, 'next_page': 41}, {'last_page': 80, 'next_page': 81}, {'last_page': 'x'}]}
        text = review.markdown(review.present(quality, {}))
        self.assertIn('쪽을 넘는 표·문장이 끊겼을 수 있으니', text)
        self.assertIn('나눈 경계: 40~41쪽, 80~81쪽.', text)

    def test_whole_document_has_no_boundary_line(self):
        self.assertNotIn('나눈 경계', review.markdown(review.present({'review_reasons': ['text_difference']}, {})))


if __name__ == '__main__':
    unittest.main()
