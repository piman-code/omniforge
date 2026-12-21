"""구조 정리: a link written as a full path on this Mac no longer stops the whole scan.

Synthetic folders only.
"""
import tempfile, time, unittest
from pathlib import Path
from urllib.parse import unquote
from test_note_operations import App
from omniforge import note_operations as n, structure_jobs as s


class AbsoluteLinkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='structure-absolute-'); self.root = Path(self.temp.name).resolve()
        self.app = App(self.root); self.source = self.root / 'input'; self.source.mkdir(); self.output = self.root / 'output'; self.output.mkdir()
        self.note = '# 공통\n[보고서](/Users/synthetic/문서/보고서.pdf)\n![그림](</Users/synthetic/그림 1.png>)\n'
        (self.source / 'a.md').write_text(self.note); (self.source / 'b.md').write_text('# 공통\n')
        for i in range(8): (self.source / f'filler{i}.md').write_text(f'# 기타 {i}\n')
    def tearDown(self): s.close(self.app); self.app.markdown_batch.close(); self.temp.cleanup()
    def wait(self, key):
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            value = s.status(self.app, key)
            if not value['worker_active']: return value
            time.sleep(.01)
        self.fail('worker timeout')
    def scan(self, skip):
        return self.wait(s.operation(self.app, 'notes/structure-start', {'root': str(self.source), 'skip_external_assets': skip})['scan_job_id'])

    def test_listed_and_left_as_written_when_outside_links_are_skipped(self):
        value = self.scan(True)
        self.assertEqual((value['state'], value['phase']), ('completed', 'ready'), value.get('error'))
        preview = value['result']
        listed = {(x['document'], unquote(x['reference']), x['reason']) for x in preview['excluded_assets']}  # stored percent-encoded
        self.assertEqual(listed, {('a.md', '/Users/synthetic/문서/보고서.pdf', 'ABSOLUTE_PATH'), ('a.md', '/Users/synthetic/그림 1.png', 'ABSOLUTE_PATH')})
        self.assertEqual({c['path'] for c in preview['candidates']}, {'a.md', 'b.md'}, 'the notes are still linked to each other')
        key = preview['preview_id']; body = {'preview_id': key, 'fingerprint': preview['fingerprint'], 'selected_ids': ['*']}
        review = n.review(self.app, body)
        s.operation(self.app, 'notes/structure-start-apply', {**body, 'selection_fingerprint': review['selection_fingerprint'], 'output_root': str(self.output), 'confirm_references': True})
        done = self.wait(key)
        self.assertEqual(done['state'], 'completed', done.get('error'))
        copied = (Path(done['result']['output_root']) / 'a.md').read_text()
        self.assertTrue(copied.startswith(self.note), 'the full-path links are kept exactly as written')
        self.assertEqual((self.source / 'a.md').read_text(), self.note)

    def test_still_refused_when_outside_links_must_be_copied(self):
        value = self.scan(False)
        self.assertEqual((value['state'], value['error']), ('failed', 'MD_BATCH_ASSET_PATH_INVALID'))

    def test_backslash_or_control_character_is_still_refused(self):
        for bad in ('[x](a\\\\b.png)', '[x](</Users/synthetic/a\x01b.png>)'):
            with self.subTest(bad=bad):
                (self.source / 'a.md').write_text('# 공통\n' + bad + '\n')
                value = self.scan(True)
                self.assertEqual((value['state'], value['error']), ('failed', 'MD_BATCH_ASSET_PATH_INVALID'))


if __name__ == '__main__':
    unittest.main()
