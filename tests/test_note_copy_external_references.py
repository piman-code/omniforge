"""Copy saves keep outside-folder link bytes without outside I/O.

Synthetic layout matches converted output: notes in `노트/`, images in the
sibling `../첨부/`. No operating app, state or user documents are used.
"""
import hashlib
import os
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import test_note_operations as fixtures

RULE = [{'mode':'mask','pattern_kind':'literal','needle':'홍길동','mask_style':'middle'}]
OUTSIDE = ('![사진](../첨부/a.png)\n![[../첨부/a.png]]\n<img src="../첨부/a.png">\n'
           '[설명](../첨부/설명.md)\n[[../첨부/설명|설명]]\n')
NESTED = '![사진](../../첨부/a.png)\n![[../../첨부/b.png|작게]]\n'


class CopyExternalReferencesTests(unittest.TestCase):
    setUp = fixtures.NotesTests.setUp
    tearDown = fixtures.NotesTests.tearDown
    write = fixtures.NotesTests.write
    call = fixtures.NotesTests.call
    batch = fixtures.NotesTests.batch
    review = fixtures.NotesTests.review
    apply = fixtures.NotesTests.apply

    def prepare(self):
        self.workspace = self.source
        self.attachments = self.workspace/'첨부'; self.attachments.mkdir()
        for name, raw in (('a.png', b'OUTSIDE IMAGE NEVER OPEN'), ('b.png', b'OUTSIDE IMAGE B'), ('설명.md', b'OUTSIDE MD NEVER OPEN')):
            (self.attachments/name).write_bytes(raw)
        self.source = self.workspace/'노트'; self.source.mkdir()
        self.write('홍길동 1.md', '홍길동 메모\n' + OUTSIDE + '![내부](pic.png)\n[[b]]\n')
        self.write('b.md', '다른 메모 홍길동\n' + OUTSIDE)
        self.write('홍길동 자료/c.md', '하위 홍길동\n' + NESTED)
        self.write('pic.png', b'INTERNAL IMAGE')

    def stamps(self):
        return {p.relative_to(self.workspace).as_posix(): (p.stat().st_ino, p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
                for p in self.workspace.rglob('*') if p.is_file()}

    def run_copy(self, **options):
        self.prepare(); before = self.stamps(); real = os.open
        def guarded(path, *args, **kwargs):
            if isinstance(path, (str, bytes, Path)):
                self.assertNotIn('첨부', os.fsdecode(path), 'outside-folder file opened')
            return real(path, *args, **kwargs)
        with patch('os.open', side_effect=guarded):
            job = self.batch(RULE)
            plan = self.call('rename-preview', job_id=job, include_body=True, include_filenames=True,
                             save_mode='copy', ack_partial=True, **options)
            ids, review = self.review(plan)
            out = self.apply(plan, ids, review)
        self.assertEqual(self.stamps(), before)
        return plan, review, out, Path(out['output_root'])

    def assert_copy(self, plan, review, out, target, nested):
        self.assertEqual(out['state'], 'completed')
        for value in (plan, review, out):
            self.assertGreaterEqual(value['preserved_external_reference_count'], 7)
            self.assertTrue(value['external_files_untouched'])
            self.assertTrue(value['external_link_strings_preserved'])
        self.assertEqual((target/'홍○동 1.md').read_text(), '홍○동 메모\n' + OUTSIDE + '![내부](pic.png)\n[[b]]\n')
        self.assertEqual((target/'b.md').read_text(), '다른 메모 홍○동\n' + OUTSIDE)
        self.assertEqual((target/'pic.png').read_bytes(), b'INTERNAL IMAGE')
        self.assertEqual((target/nested).read_text(), '하위 홍○동\n' + NESTED)
        self.assertFalse(any(p.name in ('a.png', 'b.png', '설명.md') for p in self.output.rglob('*')))
        self.assertFalse((self.output/'첨부').exists())

    def test_default_copy_keeps_outside_links_and_copies_inside_assets(self):
        plan, review, out, target = self.run_copy()
        self.assert_copy(plan, review, out, target, '홍길동 자료/c.md')

    def test_mask_copy_with_folder_names_keeps_outside_links(self):
        plan, review, out, target = self.run_copy(include_folders=True)
        self.assert_copy(plan, review, out, target, '홍○동 자료/c.md')

    def test_masked_outside_link_string_is_reported_not_opened(self):
        self.prepare()
        self.write('d.md', '![](../첨부/홍길동.png)\n')
        before = self.stamps()
        manager = self.app.markdown_batch
        job = manager.preview(manager.open(str(self.source), True)['id'], {'all': True}, RULE, protect_syntax=False)
        for _ in range(500):
            job = manager.status(job['id'])
            if job['state'] not in ('queued', 'reading'): break
            time.sleep(.01)
        plan = self.call('rename-preview', job_id=job['id'], include_body=True, include_filenames=False,
                         save_mode='copy', ack_partial=True)
        d = next(c for c in plan['candidates'] if c['path'] == 'd.md')
        ids, review = self.review(plan, [d['id']])
        self.assertEqual(review['external_reference_selected_edits'], 1)
        self.assertFalse(review['external_link_strings_preserved'])
        out = self.apply(plan, ids, review)
        self.assertEqual((Path(out['output_root'])/'d.md').read_text(), '![](../첨부/홍○동.png)\n')
        self.assertEqual(self.stamps(), before)


if __name__ == '__main__':
    unittest.main()
