"""QA 2026-10-21 2-9: a typed folder path that does not exist (or cannot be opened) is answered with its reason,
not a server error the screen can only call "처리하지 못했습니다". Synthetic temp folders only."""
import os
import tempfile
import unittest
from pathlib import Path
from omniforge import workspace_tools as w
from test_note_operations import App


class FolderValidateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='omniforge-folder-validate-')
        self.root = Path(self.temp.name).resolve(); self.app = App(self.root)

    def tearDown(self):
        self.app.markdown_batch.close(); self.temp.cleanup()

    def validate(self, path): return w.workspace_tools_operation(self.app, 'folders/validate', {'path': str(path)})

    def test_existing_folder(self):
        (self.root / '수업 자료').mkdir()
        self.assertEqual(self.validate(self.root / '수업 자료'), {'path': str(self.root / '수업 자료')})

    def test_missing_folder_says_so(self):
        with self.assertRaisesRegex(ValueError, '^WORKSPACE_FOLDER_NOT_FOUND$'): self.validate(self.root / '없는 폴더')
        with self.assertRaisesRegex(ValueError, '^WORKSPACE_FOLDER_NOT_FOUND$'): self.validate(self.root / '없는 폴더' / '아래')

    @unittest.skipIf(os.geteuid() == 0, 'root ignores folder permissions')
    def test_closed_folder_says_so(self):
        closed = self.root / '잠김'; closed.mkdir(); (closed / '안').mkdir(); closed.chmod(0o000)
        try:
            with self.assertRaisesRegex(ValueError, '^WORKSPACE_FOLDER_ACCESS_DENIED$'): self.validate(closed / '안')
        finally: closed.chmod(0o700)


if __name__ == '__main__':
    unittest.main()
