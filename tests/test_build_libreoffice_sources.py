"""The build puts the pinned LibreOffice library sources into build-source/ only when every SHA-256 matches."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

P = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(P / 'scripts'))
spec = importlib.util.spec_from_file_location('build_app', P / 'scripts/build_app.py')
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)


class LibreOfficeSourceTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(__import__('shutil').rmtree, self.folder)
        self.sources = self.folder / 'libreoffice-sources'; self.sources.mkdir()
        self.data = {'a-1.0.tar.xz': b'synthetic a', 'b-2.0.tar.gz': b'synthetic b'}
        for name, data in self.data.items():
            (self.sources / name).write_bytes(data)
        pins = {name: hashlib.sha256(data).hexdigest() for name, data in self.data.items()}
        patcher = patch.object(b, 'LIBREOFFICE_SOURCES', pins); patcher.start(); self.addCleanup(patcher.stop)

    def test_matching_sources_are_copied_with_a_record(self):
        target = self.folder / 'out'
        b.libreoffice_sources(self.sources, target)
        record = json.loads((target / 'SOURCES.json').read_text())
        self.assertEqual([r['file'] for r in record['files']], sorted(self.data))
        self.assertTrue(all(r['url'] == b.LIBREOFFICE_SOURCE_URL + r['file'] for r in record['files']))
        for name, data in self.data.items():
            self.assertEqual((target / name).read_bytes(), data)

    def test_missing_or_changed_source_stops_the_build(self):
        (self.sources / 'b-2.0.tar.gz').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'LIBREOFFICE_SOURCE_CHANGED: b-2.0.tar.gz'):
            b.libreoffice_sources(self.sources, self.folder / 'out1')
        (self.sources / 'b-2.0.tar.gz').unlink()
        with self.assertRaisesRegex(ValueError, 'LIBREOFFICE_SOURCE_MISSING: b-2.0.tar.gz'):
            b.libreoffice_sources(self.sources, self.folder / 'out2')
