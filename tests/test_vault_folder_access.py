"""A chosen folder that is closed to the app is reported, not read as an empty folder (build 122)."""
import os, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from omniforge import vault_sync as vs


@unittest.skipIf(os.geteuid() == 0, 'root ignores folder permissions')
class VaultFolderAccess(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()

    def closed(self, name):
        folder = self.root / name; folder.mkdir(); (folder / '문서.hwpx').write_bytes(b'x'); folder.chmod(0o000)
        self.addCleanup(folder.chmod, 0o700)
        return folder

    def test_closed_source_is_reported(self):
        with self.assertRaisesRegex(vs.SyncError, '^VAULT_SYNC_SOURCE_ACCESS_DENIED$'):
            vs.scan_source(self.closed('원본'), vs.DEFAULT_EXTENSIONS)

    def test_closed_vault_is_reported(self):
        with self.assertRaisesRegex(vs.SyncError, '^VAULT_SYNC_TARGET_ACCESS_DENIED$'):
            vs.index_vault(self.closed('볼트'))

    def test_closed_folder_further_down_is_skipped(self):
        source = self.root / '원본'; source.mkdir(); (source / '열림.hwpx').write_bytes(b'x')
        inner = source / '잠김'; inner.mkdir(); (inner / '안.hwpx').write_bytes(b'x'); inner.chmod(0o000)
        self.addCleanup(inner.chmod, 0o700)
        documents, _, _ = vs.scan_source(source, vs.DEFAULT_EXTENSIONS)
        self.assertEqual(len(documents), 1)


if __name__ == '__main__':
    unittest.main()
