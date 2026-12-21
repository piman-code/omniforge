"""A document whose result exceeds one package is exported per page range and saved as several notes (synthetic)."""
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from omniforge import bundles, export_parts, library_export, vault_sync as vs

MB = 1024**2
KW = dict(library_id='a' * 32, document_id='b' * 32, profile='obsidian', naming='plain', output_layout='flat')


def result_folder(root, pages, picture_bytes):
    """A committed-looking conversion result: one picture and one line of text per page."""
    results = root / 'run/results'
    (results / 'source_images').mkdir(parents=True)
    files, text = {'source.json': b'{"kids": []}'}, ''
    for page in range(1, pages + 1):
        name = 'source_images/p%d.png' % page
        files[name] = os.urandom(picture_bytes)
        text += '<!-- page: %d -->\n\ntext of page %d\n\n![](%s)\n\n' % (page, page, name)
    files['source.md'] = text.encode()
    source = hashlib.sha256(b'synthetic source').hexdigest()
    manifest = {'status': 'converted', 'source_id': 'sha256:' + source, 'source_format': 'pdf', 'input_format': 'pdf',
                'engine': {'name': 'synthetic'}, 'processing': {'actual_engine': 'synthetic'},
                'quality': {'status': 'needs_review', 'review_reasons': []},
                'artifacts': [{'path': name, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}
                              for name, data in files.items()]}
    for name, data in files.items():
        (results / name).write_bytes(data)
    (results / 'manifest.json').write_text(json.dumps(manifest))
    return root / 'run', source


class Fixture(unittest.TestCase):
    """One 80 MiB result (4 pages of 20 MiB) exported once for the whole class."""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name).resolve()
        cls.converted, cls.source = result_folder(cls.root, 4, 20 * MB)
        cls.staging = cls.root / 'staging'
        cls.patches = [patch.object(bundles.core, 'PROJECT', cls.root), patch.object(bundles.core, 'is_complete', return_value=True)]
        for item in cls.patches:
            item.start()
        cls.receipt = library_export.export_in_parts(cls.converted, cls.staging, relative_path='수업/계획.pdf', **KW)

    @classmethod
    def tearDownClass(cls):
        for item in cls.patches:
            item.stop()
        cls.temp.cleanup()

    def vault(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        vault = Path(folder.name).resolve() / 'Notes'
        (vault / '.obsidian').mkdir(parents=True)
        (vault / '200-활동').mkdir()
        return vault

    def save(self, vault, receipt=None):
        return vs.publish_parts(receipt or self.receipt, staging=self.staging, target=vault / '200-활동', base=vault,
                                vault_dir='240-모임', source_name='원본', source_rel='수업/계획.pdf',
                                source_sha=self.source, new_version_date=None, mask_names=(), mask_body=True,
                                naming='same', naming_date='2026-11-17', mask_rules=(), mask_rule_set=None)


class ExportInParts(Fixture):
    def test_whole_pages_in_order_each_part_a_bounded_package(self):
        first = self.receipt
        self.assertEqual(first['part'], {'index': 1, 'count': 2, 'first_page': 1, 'last_page': 2})
        self.assertEqual([(row['index'], row['first_page'], row['last_page']) for row in first['parts']], [(2, 3, 4)])
        self.assertEqual(first['note_path'], '수업/계획 (1).md')
        self.assertEqual(first['parts'][0]['note_path'], '수업/계획 (2).md')
        second = library_export.part_receipt(self.staging, first['parts'][0], first)
        for receipt, pages in ((first, ('1', '2')), (second, ('3', '4'))):
            self.assertLessEqual(sum(row['bytes'] for row in receipt['files']), library_export.MAX_PACKAGE_BYTES)
            note = (self.staging / receipt['note_path']).read_text()
            for page in ('1', '2', '3', '4'):
                self.assertEqual('text of page ' + page in note, page in pages)
            self.assertEqual(sum(row['path'].endswith('.png') for row in receipt['files']), 2)

    def test_a_second_export_reuses_every_part(self):
        before = {path: path.stat().st_mtime_ns for path in self.staging.rglob('*') if path.is_file()}
        again = library_export.export_in_parts(self.converted, self.staging, relative_path='수업/계획.pdf', **KW)
        self.assertEqual(again['status'], 'reused')
        self.assertEqual(again['parts'], self.receipt['parts'])
        self.assertEqual(before, {path: path.stat().st_mtime_ns for path in self.staging.rglob('*') if path.is_file()})

    def test_a_changed_part_receipt_is_refused(self):
        row = dict(self.receipt['parts'][0], receipt_sha256='0' * 64)
        with self.assertRaises(ValueError) as caught:
            library_export.part_receipt(self.staging, row, self.receipt)
        self.assertEqual(str(caught.exception), 'LIBRARY_EXPORT_PART_CHANGED')
        other = dict(self.receipt, source_sha256='f' * 64)
        with self.assertRaises(ValueError):
            library_export.part_receipt(self.staging, self.receipt['parts'][0], other)

    def test_a_result_that_fits_is_one_ordinary_package(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            run, _ = result_folder(root, 3, 1000)
            with patch.object(bundles.core, 'PROJECT', root):
                self.assertIsNone(export_parts.for_run(run, profile='obsidian', budget=64 * MB))
                parted = library_export.export_in_parts(run, root / 'a', relative_path='수업/작은.pdf', **KW)
                plain = library_export.export_document(run, root / 'b', relative_path='수업/작은.pdf', **KW)
            self.assertEqual(parted, plain)
            self.assertNotIn('parts', parted)
            self.assertNotIn('part', parted)

    def test_the_stored_receipt_keeps_its_parts(self):
        # What the queue pins and stores (plain and prefix-compacted) still names the other parts.
        from omniforge import library_receipt
        receipt = {**self.receipt, 'status': 'exported', 'generation': None}
        self.assertEqual(library_receipt.expand(json.loads(library_receipt.dumps(receipt)))['parts'], receipt['parts'])
        extra = [('첨부/수업/images_/x%05d.png' % n, hashlib.sha256(str(n).encode()).hexdigest()) for n in range(4000)]
        large = {**receipt,
                 'files': receipt['files'] + [{'path': path, 'sha256': digest, 'bytes': 1} for path, digest in extra],
                 'mapping': receipt['mapping'] + [{'original': 'source_images/' + Path(path).name, 'output': path, 'sha256': digest}
                                                  for path, digest in extra]}
        packed = library_receipt.pack(large)
        self.assertIn('inventory', packed)
        self.assertEqual(library_receipt.expand(packed)['parts'], receipt['parts'])

    def test_the_source_pdf_copy_travels_with_the_first_part(self):
        text = ''.join('<!-- page: %d -->\n\n![](source_images/p%d.png)\n\n' % (n, n) for n in range(1, 5))
        sizes = {'source_images/p%d.png' % n: 20 * MB for n in range(1, 5)}
        sizes['source_images/original-source.pdf'] = 30 * MB
        import re
        planned = export_parts.plan(text, sizes, references=lambda part: re.findall(r'\(([^)]+)\)', part), budget=64 * MB,
                                    loose=list(sizes), first=['source_images/original-source.pdf'])
        self.assertIn('source_images/original-source.pdf', planned[0]['assets'])
        self.assertEqual((planned[0]['first'], planned[0]['last']), (1, 1))      # 30 + 20 MiB, no room for page 2
        self.assertEqual(sum('source_images/original-source.pdf' in part['assets'] for part in planned), 1)

    def test_the_isolated_export_reports_the_limit_as_another_error_type(self):
        # In the real worker the export runs in a child process and its failure comes back as RuntimeError.
        real = library_export.export_document

        def isolated(*args, **options):
            try:
                return real(*args, **options)
            except ValueError as exc:
                raise RuntimeError(str(exc)) from None
        with patch.object(library_export, 'export_document', isolated):
            again = library_export.export_in_parts(self.converted, self.staging, relative_path='수업/계획.pdf', **KW)
        self.assertEqual(again['parts'], self.receipt['parts'])

    def test_only_a_queue_that_asked_gets_parts(self):
        with tempfile.TemporaryDirectory() as folder:
            queue = Path(folder).resolve()
            with patch.object(bundles.core, 'PROJECT', queue):
                self.assertFalse(library_export.parts_allowed(queue))
                library_export.allow_parts(queue)
                self.assertTrue(library_export.parts_allowed(queue))

    def test_part_failures_are_the_documents_own_not_the_queues(self):
        # A 'LIBRARY_' code outside these lists stops the whole queue as an integrity failure.
        source = Path(library_export.__file__).parent
        for name in ('library_parallel.py', 'library.py'):
            text = (source / name).read_text()
            for code in library_export.PART_FAILURES:
                self.assertIn("'" + code + "'", text, name)


class SavedAsSeveralNotes(Fixture):
    def test_numbered_notes_that_link_each_other_and_keep_their_own_pictures(self):
        vault = self.vault()
        result = self.save(vault)
        self.assertEqual(result['notes'], ['200-활동/240-모임/계획 (1).md', '200-활동/240-모임/계획 (2).md'])
        self.assertEqual(result['note'], result['notes'][0])
        first, second = ((vault / note).read_text() for note in result['notes'])
        self.assertIn('나눔: "1/2"', first)
        self.assertIn('나눔쪽: "1-2"', first)
        self.assertIn('나눔: "2/2"', second)
        self.assertIn('나눔쪽: "3-4"', second)
        for text in (first, second):
            self.assertIn('원본sha256: "' + self.source + '"', text)
            self.assertIn('노트 2개로 나뉘어 있어요', text)
        self.assertIn('다음: [[계획 (2)]]', first)
        self.assertNotIn('이전:', first)
        self.assertIn('이전: [[계획 (1)]]', second)
        self.assertIn('text of page 1', first)
        self.assertNotIn('text of page 3', first)
        self.assertIn('text of page 4', second)
        pictures = [path for path in result['attachments'] if path.endswith('.png')]
        self.assertEqual(len(pictures), 4)
        self.assertEqual(sum('계획 (1)' in path for path in pictures), 2)
        for path in result['attachments']:
            self.assertTrue((vault / path).is_file())

    def test_the_first_note_alone_stands_for_the_document(self):
        vault = self.vault()
        result = self.save(vault)
        index = vs.index_vault(vault / '200-활동')
        self.assertEqual([note['path'] for note in index['notes']], ['240-모임/계획 (1).md'])
        documents = [{'rel': '수업/계획.pdf', 'ext': 'pdf', 'bytes': 1}]
        folders = {'수업': {'vault': '240-모임', 'status': 'saved'}}
        items, _ = vs.classify(Path('/원본'), documents, {'수업/계획.pdf': self.source}, index, folders, {})
        self.assertEqual((items[0]['status'], items[0]['note']), ('exists', '240-모임/계획 (1).md'))
        self.assertEqual(len(result['notes']), 2)

    def test_a_save_that_fails_half_way_leaves_the_document_new(self):
        vault = self.vault()
        real = vs._write_new

        def refuse_first_note(base_fd, rel, data):
            if rel.endswith('계획 (1).md'):
                raise OSError('synthetic write failure')
            return real(base_fd, rel, data)
        with patch.object(vs, '_write_new', refuse_first_note):
            with self.assertRaises(OSError):
                self.save(vault)
        self.assertTrue((vault / '200-활동/240-모임/계획 (2).md').is_file())      # written before the first
        self.assertFalse((vault / '200-활동/240-모임/계획 (1).md').exists())
        index = vs.index_vault(vault / '200-활동')
        self.assertEqual(index['notes'], [])
        again = self.save(vault)                                                   # nothing is overwritten
        self.assertEqual(again['notes'], ['200-활동/240-모임/계획 (1).md', '200-활동/240-모임/계획 (2)_2.md'])
        self.assertIn('다음: [[계획 (2)_2]]', (vault / again['notes'][0]).read_text())

    def test_parts_of_another_source_are_refused(self):
        vault = self.vault()
        with self.assertRaises(vs.SyncError) as caught:
            vs.publish_parts(self.receipt, staging=self.staging, target=vault / '200-활동', base=vault,
                             vault_dir='240-모임', source_name='원본', source_rel='수업/계획.pdf',
                             source_sha='e' * 64, new_version_date=None, mask_names=(), mask_body=True,
                             naming='same', naming_date='2026-11-17', mask_rules=(), mask_rule_set=None)
        self.assertEqual(str(caught.exception), 'VAULT_SYNC_SOURCE_CHANGED')


if __name__ == '__main__':
    unittest.main()
