"""PDF page ranges: a range file holds only its own pages, and still matches the source page for page (synthetic)."""
import os
import tempfile
import unittest
from pathlib import Path

import pymupdf

from omniforge import pdf_chunks as pc


def picture_pdf(path, pages, side=160, tagged=False):
    """A synthetic PDF whose every page carries its own incompressible picture and a line of text."""
    with pymupdf.open() as doc:
        for number in range(pages):
            page = doc.new_page()
            pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, side, side), False)
            pix.set_rect(pix.irect, (0, 0, 0))
            pix.samples_mv[:] = os.urandom(len(pix.samples_mv))
            page.insert_image(pymupdf.Rect(72, 120, 372, 420), pixmap=pix)
            page.insert_text((72, 72), 'synthetic page %d' % (number + 1))
        if tagged:
            root = doc.get_new_xref()
            doc.update_object(root, '<</Type/StructTreeRoot>>')
            doc.xref_set_key(doc.pdf_catalog(), 'StructTreeRoot', '%d 0 R' % root)
        doc.save(path, garbage=0, deflate=False)
    return Path(path)


class TrimmedRanges(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)

    def piece(self, source, first, last, name='piece.pdf'):
        target = self.base / name
        with pymupdf.open(source) as original:
            trimmed = pc._save_page_range(source, target, first, last, original=original)
            with pymupdf.open(target) as derived:
                pc._verify_page_range(original, derived, first, last)
        return target, trimmed

    def test_range_file_holds_only_its_own_pages(self):
        source = picture_pdf(self.base / 'source.pdf', 60)
        target, trimmed = self.piece(source, 21, 30)
        self.assertTrue(trimmed)
        # 10 of 60 equally heavy pages: far below the whole source, not a copy of it.
        self.assertLess(target.stat().st_size, source.stat().st_size / 3)
        one, _ = self.piece(source, 60, 60, 'one.pdf')
        self.assertLess(one.stat().st_size, source.stat().st_size / 20)

    def test_tagged_pdf_keeps_its_whole_object_graph(self):
        source = picture_pdf(self.base / 'tagged.pdf', 12, tagged=True)
        target, trimmed = self.piece(source, 1, 4)
        self.assertFalse(trimmed)
        self.assertGreater(target.stat().st_size, source.stat().st_size * .9)

    def test_range_that_does_not_match_after_trimming_falls_back(self):
        source = picture_pdf(self.base / 'source.pdf', 12)
        calls = []
        real = pc._verify_page_range

        def refuse_once(*args):
            calls.append(args)
            if len(calls) == 1:
                raise ValueError('PDF_CHUNK_SOURCE_PAGE_CHANGED')
            return real(*args)
        pc._verify_page_range = refuse_once
        self.addCleanup(setattr, pc, '_verify_page_range', real)
        target = self.base / 'piece.pdf'
        with pymupdf.open(source) as original:
            self.assertFalse(pc._save_page_range(source, target, 1, 4, original=original))
        self.assertGreater(target.stat().st_size, source.stat().st_size * .9)

    def test_without_the_original_nothing_is_dropped(self):
        source = picture_pdf(self.base / 'source.pdf', 12)
        target = self.base / 'piece.pdf'
        self.assertFalse(pc._save_page_range(source, target, 1, 4))
        self.assertGreater(target.stat().st_size, source.stat().st_size * .9)


class PlannedRanges(unittest.TestCase):
    def test_usual_boundaries_without_character_loss_pages(self):
        self.assertEqual(pc._planned_ranges(100, 40, []), [(1, 40), (41, 80), (81, 100)])

    def test_neighbouring_character_loss_pages_share_one_range(self):
        native = [3, 4, 5, 9, 41, 42]
        ranges = pc._planned_ranges(90, 40, native)
        self.assertEqual(ranges, [(1, 2), (3, 5), (6, 8), (9, 9), (10, 40), (41, 42), (43, 80), (81, 90)])
        for first, last in ranges:      # never mixed with ordinary pages
            self.assertEqual(len({page in native for page in range(first, last + 1)}), 1)

    def test_mostly_character_loss_document_is_a_few_ranges_not_hundreds(self):
        native = [page for page in range(1, 217) if page % 30]
        ranges = pc._planned_ranges(216, 40, native)
        self.assertLess(len(ranges), 20)
        self.assertEqual([page for first, last in ranges for page in range(first, last + 1)], list(range(1, 217)))

    def test_invalid_input_is_refused(self):
        for count, chunk, native in ((0, 40, []), (10, 0, []), (10, 40, [11]), (10, 40, [2, 2]), (10, 40, [3, 2])):
            with self.assertRaises(ValueError):
                pc._planned_ranges(count, chunk, native)


class NativeTextAdmission(unittest.TestCase):
    """A range of nothing but character-loss pages takes the text-preserving route as a whole."""

    def route(self, orders):
        from unittest.mock import patch
        from omniforge import source_image as si
        with tempfile.TemporaryDirectory() as folder:
            source = picture_pdf(Path(folder) / 'source.pdf', len(orders), side=8)
            answers = iter(orders)
            with patch.object(si, '_preserved_pdf_page_text',
                              lambda page, expected=None: ('', {'selected_order': next(answers)})):
                return si.pdf_admission(source)

    def test_all_native_pages_take_the_preserving_route_together(self):
        admission = self.route(['native'] * 3)
        self.assertEqual(admission['route'], 'bounded_source_text_and_image')
        self.assertEqual(admission['actualtext_sort_preservation']['pages'], [1, 2, 3])

    def test_single_native_page_is_unchanged(self):
        admission = self.route(['native'])
        self.assertEqual(admission['actualtext_sort_preservation']['policy'], 'singleton-native-text-character-preservation-v1')
        self.assertEqual(admission['actualtext_sort_preservation']['pages'], [1])

    def test_mixed_or_ordinary_pages_keep_the_existing_converter(self):
        for orders in (['native', 'sorted', 'native'], ['sorted', 'sorted']):
            admission = self.route(orders)
            self.assertEqual(admission['route'], 'existing_opendataloader')
            self.assertNotIn('actualtext_sort_preservation', admission)


class SmallSplitProfile(unittest.TestCase):
    """Under the one-call page limit a PDF is converted in ranges only when asked to (after it failed whole)."""

    def profile(self, pages, **options):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder:
            source = picture_pdf(Path(folder) / 'source.pdf', 1, side=8)
            from omniforge import convert as core
            whole = {'engine': {}, 'options': {}, 'implementation_sha256': {}}     # the converter runtime is not needed here
            with patch.object(pc, '_worker_inspect', lambda *a, **k: {'page_count': pages, 'native_text_pages': []}), \
                    patch.object(core, 'conversion_profile', lambda *a, **k: whole):
                return pc.conversion_profile(source, **options)

    def test_whole_by_default_and_ranges_when_asked(self):
        self.assertIsNone(self.profile(60))
        chunks = self.profile(60, pdf_chunk_pages=16, split_small=True)['options']['pdf_chunks']
        self.assertEqual(chunks['planned_ranges'], [[1, 16], [17, 32], [33, 48], [49, 60]])
        self.assertIs(chunks['split_small'], True)

    def test_single_page_stays_whole_and_long_documents_are_unmarked(self):
        self.assertIsNone(self.profile(1, split_small=True))
        self.assertNotIn('split_small', self.profile(200, split_small=True)['options']['pdf_chunks'])


if __name__ == '__main__':
    unittest.main()
