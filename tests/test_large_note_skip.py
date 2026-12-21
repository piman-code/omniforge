"""Large notes in a privacy apply (2026-10-22, build 44: "개별 문서 크기 한도" stopped a
1,852-note folder because eight converter notes were 8.3-51.7 MB).

A find/replace or privacy apply now edits notes up to 64 MB, one at a time. A larger
note is skipped and listed before and after the apply; it is never edited, and the
rest of the folder still applies. Synthetic temporary folders only.
"""
import hashlib
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import test_note_inplace_large as large
from omniforge import note_operations as notes

FILLER = '| 2024-03-01 | 반복된 변환 줄입니다 내용 없음 |\n'


def converted(size, every=2000):
    """A converter-style note of about `size` bytes: repeated lines, a name now and then."""
    count = size // len(FILLER.encode())
    return ''.join('| 홍길동 학생 상담 |\n' if i % every == 0 else FILLER for i in range(count)).encode()


class LargeNoteTests(unittest.TestCase):
    base = large.InplaceApplyTests
    setUp, tearDown, write, call = base.setUp, base.tearDown, base.write, base.call
    state, notes_in, plan, reviewed, start, wait = base.state, base.notes_in, base.plan, base.reviewed, base.start, base.wait

    def scan(self, stop_after=None):
        job = self.base.scan(self, stop_after)
        manager = self.app.markdown_batch
        for _ in range(1200):
            job = manager.status(job['id'])
            if not job['worker_active'] and job['state'] not in ('queued', 'reading'): return job
            time.sleep(.05)
        self.fail('scan stalled')

    def fingerprint(self, name):
        p = self.source / name; info = p.stat()
        return hashlib.sha256(p.read_bytes()).hexdigest(), info.st_ino, info.st_mtime_ns, info.st_ctime_ns

    def test_limits(self):
        self.assertEqual(notes.MAX_NOTE_FILE, 64 * 1024 * 1024)
        self.assertEqual(notes.MAX_FILE, 8 * 1024 * 1024, 'the links tab and copied attachments keep their limit')

    def test_note_between_8_and_64_mb_is_masked_and_can_be_undone(self):
        self.notes_in({'활동': (2, 1)})
        self.write('활동/큰 변환.parser.md', converted(9 * 1024 * 1024))
        before = self.state()
        plan = self.plan(self.scan())
        self.assertNotIn('size_skipped', plan)
        self.assertEqual(plan['apply_plan']['changed_documents'], 3)
        result = self.start(plan)
        self.assertEqual(result['state'], 'completed', result)
        self.assertNotIn('size_skipped', result['result'])
        text = (self.source / '활동/큰 변환.parser.md').read_text()
        self.assertNotIn('홍길동', text); self.assertIn('홍○동', text)
        backup = Path(result['result']['backup']['path'])
        self.assertEqual(hashlib.sha256((backup / '활동/큰 변환.parser.md').read_bytes()).hexdigest(), before['활동/큰 변환.parser.md'][0])
        self.assertEqual(self.call('recover', preview_id=plan['preview_id'], recovery_action='rollback', confirm=True)['state'], 'rolled_back')
        self.assertEqual(self.state(), before)

    def test_note_over_the_limit_is_listed_skipped_and_left_byte_for_byte(self):
        self.notes_in({'활동': (2, 1)})
        self.write('활동/큰 변환.parser.md', converted(200 * 1024, every=50))
        with patch.object(notes, 'MAX_NOTE_FILE', 64 * 1024):
            job = self.scan()
            check = self.call('attachment-check', job_id=job['id'])
            self.assertEqual(check['size_skipped']['count'], 1)
            self.assertEqual(check['size_skipped']['files'], [{'path': '활동/큰 변환.parser.md', 'bytes': (self.source / '활동/큰 변환.parser.md').stat().st_size}])
            self.assertEqual(check['size_skipped']['limit_bytes'], 64 * 1024)
            plan = self.plan(job)
            self.assertEqual(plan['size_skipped']['count'], 1)
            self.assertEqual(plan['size_skipped']['files'][0]['path'], '활동/큰 변환.parser.md')
            self.assertEqual(plan['coverage']['size_skipped_documents'], 1)
            self.assertEqual(plan['apply_plan']['changed_documents'], 2)
            self.assertNotIn('활동/큰 변환.parser.md', [c['path'] for c in plan['candidates']])
            big = self.fingerprint('활동/큰 변환.parser.md')
            result = self.start(plan)
        self.assertEqual(result['state'], 'completed', result)
        self.assertEqual(self.fingerprint('활동/큰 변환.parser.md'), big, 'bytes, inode and times of the skipped note are unchanged')
        self.assertIn('홍○동', (self.source / '활동/변경0.md').read_text())
        self.assertEqual(result['result']['size_skipped']['files'][0]['path'], '활동/큰 변환.parser.md')
        self.assertEqual(self.call('job-status', preview_id=plan['preview_id'])['result']['size_skipped']['count'], 1, 'the job record keeps the list')
        backup = Path(result['result']['backup']['path'])
        self.assertFalse((backup / '활동/큰 변환.parser.md').exists(), 'a note that is not changed is not backed up')

    def test_skipped_note_edited_before_the_apply_keeps_the_edit(self):
        self.notes_in({'활동': (1, 0)})
        self.write('활동/큰.md', converted(200 * 1024, every=50))
        with patch.object(notes, 'MAX_NOTE_FILE', 64 * 1024):
            plan = self.plan(self.scan())
            reviewed = self.reviewed(plan)
            with open(self.source / '활동/큰.md', 'ab') as f: f.write('사용자가 덧붙임 홍길동\n'.encode())
            edited = self.fingerprint('활동/큰.md')
            result = self.start(plan, reviewed)
        self.assertEqual(result['state'], 'completed', result)
        self.assertEqual(self.fingerprint('활동/큰.md'), edited)

    def test_every_changed_note_too_large_leaves_nothing_to_apply(self):
        self.write('큰.md', converted(200 * 1024, every=50))
        with patch.object(notes, 'MAX_NOTE_FILE', 64 * 1024):
            plan = self.plan(self.scan())
        self.assertEqual([c for c in plan['candidates'] if c['selectable']], [])
        self.assertEqual(plan['size_skipped']['count'], 1)

    def test_copy_leaves_the_large_note_out_and_says_so(self):
        self.notes_in({'활동': (2, 0)})
        self.write('활동/큰.md', converted(200 * 1024, every=50))
        with patch.object(notes, 'MAX_NOTE_FILE', 64 * 1024):
            plan = self.plan(self.scan(), save_mode='copy')
            self.assertEqual(plan['size_skipped']['count'], 1)
            ids, review = self.reviewed(plan)
            self.call('start-apply', preview_id=plan['preview_id'], fingerprint=plan['fingerprint'], selected_ids=ids,
                      selection_fingerprint=review['selection_fingerprint'], confirm_references=True, output_root=str(self.output))
            result = self.wait(plan['preview_id'])
        self.assertEqual(result['state'], 'completed', result)
        out = Path(result['result']['output_root'])
        self.assertTrue((out / '활동/변경0.md').is_file()); self.assertFalse((out / '활동/큰.md').exists())
        self.assertEqual(result['result']['size_skipped']['files'][0]['path'], '활동/큰.md')

    def test_copy_keeps_a_link_to_the_large_note_as_written(self):
        self.write('활동/상담.md', '# 상담\n홍길동 학생 · [[큰]] · [원문](큰.md)\n')
        self.write('활동/큰.md', converted(200 * 1024, every=50))
        with patch.object(notes, 'MAX_NOTE_FILE', 64 * 1024):
            plan = self.plan(self.scan(), save_mode='copy')
            ids, review = self.reviewed(plan)
            self.call('start-apply', preview_id=plan['preview_id'], fingerprint=plan['fingerprint'], selected_ids=ids,
                      selection_fingerprint=review['selection_fingerprint'], confirm_references=True, output_root=str(self.output))
            result = self.wait(plan['preview_id'])
        self.assertEqual(result['state'], 'completed', result)
        out = Path(result['result']['output_root'])
        self.assertEqual((out / '활동/상담.md').read_text(), '# 상담\n홍○동 학생 · [[큰]] · [원문](큰.md)\n')
        self.assertFalse((out / '활동/큰.md').exists(), 'the unmasked large note is not copied as a linked note')

    def test_renames_with_a_large_note_are_refused_before_anything_changes(self):
        self.notes_in({'활동': (1, 0)})
        self.write('활동/홍길동 상담.md', '# 상담\n홍길동\n')
        self.write('활동/큰.md', converted(200 * 1024, every=50))
        before = self.state()
        with patch.object(notes, 'MAX_NOTE_FILE', 64 * 1024):
            job = self.scan()
            with self.assertRaisesRegex(ValueError, 'LARGE_NOTE_PATHS_UNVERIFIED'):
                self.plan(job, include_filenames=True)
            plan = self.plan(job)
        self.assertEqual(self.state(), before)
        self.assertEqual(plan['size_skipped']['count'], 1, 'the body-only apply still goes ahead')


if __name__ == '__main__':
    unittest.main()
