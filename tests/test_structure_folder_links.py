"""구조 정리: a wiki link that names a folder ("[[참고PDF/]]") no longer stops the whole scan.

Synthetic folders only.
"""
import tempfile, time, unittest
from pathlib import Path
from urllib.parse import unquote
from test_note_operations import App
from omniforge import note_operations as n, structure_jobs as s


class FolderLinkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='structure-folder-link-'); self.root = Path(self.temp.name).resolve()
        self.app = App(self.root); self.source = self.root / 'input'; self.output = self.root / 'output'; self.output.mkdir()
        (self.source / '연구/참고PDF').mkdir(parents=True); (self.source / '연구/참고PDF/자료.pdf').write_bytes(b'%PDF-synthetic')
        self.note = '# 공통\n[[참고PDF/]]\n[[없는폴더/하위/|별칭]]\n'
        (self.source / '연구/a.md').write_text(self.note); (self.source / '연구/b.md').write_text('# 공통\n')
        for i in range(8): (self.source / f'filler{i}.md').write_text(f'# 기타 {i}\n')
    def tearDown(self): s.close(self.app); self.app.markdown_batch.close(); self.temp.cleanup()
    def wait(self, key):
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            value = s.status(self.app, key)
            if not value['worker_active']: return value
            time.sleep(.01)
        self.fail('worker timeout')
    def scan(self, skip=True):
        return self.wait(s.operation(self.app, 'notes/structure-start', {'root': str(self.source), 'skip_external_assets': skip})['scan_job_id'])

    def test_listed_and_left_as_written(self):
        for skip in (True, False):
            with self.subTest(skip=skip):
                value = self.scan(skip)
                self.assertEqual((value['state'], value['phase']), ('completed', 'ready'), value.get('error'))
                listed = {(x['document'], unquote(x['reference']), x['reason']) for x in value['result']['excluded_assets']}
                self.assertEqual(listed, {('연구/a.md', '참고PDF/', 'FOLDER_LINK'), ('연구/a.md', '없는폴더/하위/', 'FOLDER_LINK')})
        preview = value['result']
        self.assertEqual({c['path'] for c in preview['candidates']}, {'연구/a.md', '연구/b.md'}, 'the notes are still linked to each other')
        key = preview['preview_id']; body = {'preview_id': key, 'fingerprint': preview['fingerprint'], 'selected_ids': ['*']}
        review = n.review(self.app, body)
        s.operation(self.app, 'notes/structure-start-apply', {**body, 'selection_fingerprint': review['selection_fingerprint'], 'output_root': str(self.output), 'confirm_references': True})
        done = self.wait(key)
        self.assertEqual(done['state'], 'completed', done.get('error'))
        copied = (Path(done['result']['output_root']) / '연구/a.md').read_text()
        self.assertTrue(copied.startswith(self.note), 'the folder links are kept exactly as written')
        self.assertEqual((self.source / '연구/a.md').read_text(), self.note)

    def test_other_unusual_paths_are_still_refused(self):
        for bad in ('[[/절대/]]', '[[a//b/]]', '[[없는/./노트]]'):
            with self.subTest(bad=bad):
                (self.source / '연구/a.md').write_text('# 공통\n' + bad + '\n')
                value = self.scan()
                self.assertEqual(value['state'], 'failed', bad)


if __name__ == '__main__':
    unittest.main()
