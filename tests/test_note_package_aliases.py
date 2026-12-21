"""Folder export: a generated comparison copy shares its original's file, whatever binary kind it is (synthetic)."""
import hashlib
import os
import unittest

from omniforge import note_package as package

CHUNK = 'chunks/pages-000001-000040/source_images/'


def bundle(names, size=64, changed=()):
    """A minimal verified bundle whose every asset also has its 'extracted/' comparison copy."""
    files = {'source.md': ('# t\n\n' + ''.join('![](%s)\n\n' % name for name in names)).encode(),
             'extracted/source.original.md': b'# t\n'}
    copies = []
    for name in names:
        data = os.urandom(size)
        files[name] = data
        files['extracted/' + name] = data if name not in changed else os.urandom(size)
        copies.append({'original': name, 'comparison_asset': 'extracted/' + name,
                       'sha256': hashlib.sha256(data).hexdigest(), 'bytes': size})
    return files, {'reading_note': 'source.md', 'profile': 'default',
                   'export_adjustments': {'comparison_asset_copies': copies}}


def outputs(files, public, name):
    return {row['output'] for row in public['asset_mapping'] if row['original'] in (name, 'extracted/' + name)}


class SharedComparisonCopies(unittest.TestCase):
    def test_every_binary_kind_is_written_once(self):
        names = ['source_images/a.png', 'source_images/b.bmp', 'source_images/c.emf', 'source_images/d.wmf',
                 'source_images/e.jpg', 'source_images/f.bin', 'source_images/g.pdf',
                 CHUNK + 'h.png', CHUNK + 'i.bmp', CHUNK + 'j.pdf']
        files, meta = bundle(names)
        result, public = package.project(files, meta, policy='directory')
        for name in names:
            with self.subTest(name=name):
                shared = outputs(files, public, name)
                self.assertEqual(len(shared), 1)
                self.assertEqual(result[shared.pop()], files[name])
        written = [path for path in result if path not in ('source.md', 'NOTE.json') and not path.endswith('.md')]
        self.assertEqual(len(written), len(names))

    def test_the_size_limit_counts_a_shared_copy_once(self):
        # Two 20 MiB pictures and their copies: 40 MiB is written, though 80 MiB of names exist.
        names = ['source_images/a.bmp', CHUNK + 'b.png']
        files, meta = bundle(names, size=20 * 1024**2)
        result, _ = package.project(files, meta, policy='directory')
        self.assertLess(sum(map(len, result.values())), package.MAX_BYTES)
        heavy, meta = bundle(['source_images/a.bmp', 'source_images/b.bmp'], size=33 * 1024**2)
        with self.assertRaises(ValueError) as caught:      # 66 MiB of real content is still refused
            package.project(heavy, meta, policy='directory')
        self.assertEqual(str(caught.exception), 'LIBRARY_OUTPUT_PACKAGE_LIMIT')

    def test_text_that_needs_its_links_rewritten_is_never_shared(self):
        files, meta = bundle(['source_images/a.png'])
        files['source_images/n.md'] = files['extracted/source_images/n.md'] = b'same text\n'
        meta['export_adjustments']['comparison_asset_copies'].append(
            {'original': 'source_images/n.md', 'comparison_asset': 'extracted/source_images/n.md',
             'sha256': hashlib.sha256(b'same text\n').hexdigest(), 'bytes': 10})
        _, public = package.project(files, meta, policy='directory')
        self.assertEqual(len(outputs(files, public, 'source_images/n.md')), 2)

    def test_equal_bytes_without_a_copy_record_stay_apart(self):
        files, meta = bundle(['source_images/a.bmp'])
        files['source_images/twin.bmp'] = files['source_images/a.bmp']
        _, public = package.project(files, meta, policy='directory')
        twin = {row['output'] for row in public['asset_mapping'] if row['original'] == 'source_images/twin.bmp'}
        self.assertFalse(twin & outputs(files, public, 'source_images/a.bmp'))

    def test_a_copy_that_differs_from_its_original_is_refused(self):
        for name in ('source_images/a.bmp', CHUNK + 'b.png'):
            files, meta = bundle([name], changed=(name,))
            with self.assertRaises(ValueError) as caught:
                package.project(files, meta, policy='directory')
            self.assertEqual(str(caught.exception), 'BUNDLE_COMPARISON_ALIAS_INVALID')


class ExportedOnce(unittest.TestCase):
    """Through the real folder export: each picture of the document is published once, and the note shows it."""

    def test_bmp_pictures_reach_the_output_folder_once(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from omniforge import bundles, library_export
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            results = root / 'run/results'
            (results / 'source_images').mkdir(parents=True)
            files, text = {}, ''
            for page in range(1, 5):
                name = 'source_images/p%d.bmp' % page
                files[name] = os.urandom(1000)
                text += '<!-- page: %d -->\n\ntext %d\n\n![](%s)\n\n' % (page, page, name)
            files['source.md'] = text.encode()
            manifest = {'status': 'converted', 'source_id': 'sha256:' + hashlib.sha256(b'synthetic').hexdigest(),
                        'source_format': 'pdf', 'input_format': 'pdf', 'engine': {'name': 'synthetic'},
                        'processing': {'actual_engine': 'synthetic'},
                        'quality': {'status': 'needs_review', 'review_reasons': []},
                        'artifacts': [{'path': name, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}
                                      for name, data in files.items()]}
            for name, data in files.items():
                (results / name).write_bytes(data)
            (results / 'manifest.json').write_text(json.dumps(manifest))
            with patch.object(bundles.core, 'PROJECT', root), patch.object(bundles.core, 'is_complete', return_value=True):
                receipt = library_export.export_document(
                    root / 'run', root / 'out', library_id='a' * 32, document_id='b' * 32,
                    relative_path='folder/doc.pdf', profile='obsidian', naming='plain', output_layout='flat')
            pictures = [row for row in receipt['files'] if row['path'].endswith('.bmp')]
            self.assertEqual(len(pictures), 4)
            self.assertEqual({row['sha256'] for row in pictures},
                             {hashlib.sha256(data).hexdigest() for name, data in files.items() if name.endswith('.bmp')})
            from urllib.parse import unquote
            note = unquote((root / 'out' / receipt['note_path']).read_text())
            self.assertEqual(note.count('.bmp'), 4)
            for row in pictures:       # every picture link of the note resolves to a published file
                self.assertIn(Path(row['path']).name, note)


if __name__ == '__main__':
    unittest.main()
