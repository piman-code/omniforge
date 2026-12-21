"""MD batch tab applies body rules to the originals through the reviewed notes transaction (backup, confirmation, recovery)."""
import time
import unittest
from pathlib import Path
import test_note_operations as fixtures
from omniforge import note_path_transaction as tx


def kept(tree):
    """A snapshot without change times: an in-place apply renames the original note
    into the backup and back, which the kernel stamps; identity, bytes, mode,
    modification time and extended attributes must still match exactly."""
    def file(pin):return {**pin,'identity':pin['identity'][:4]+pin['identity'][5:]}
    return {**tree,'files':{k:file(v) for k,v in tree['files'].items()}}


class MarkdownOriginalApplyTests(unittest.TestCase):
    tearDown = fixtures.NotesTests.tearDown
    write = fixtures.NotesTests.write
    call = fixtures.NotesTests.call
    batch = fixtures.NotesTests.batch
    review = fixtures.NotesTests.review

    def setUp(self):
        fixtures.NotesTests.setUp(self)
        self.app._note_backup_root = self.root / 'synthetic-private-backups'
        self.app._note_backup_root.mkdir(mode=0o700)
        self.write('수업/수업계획.md', '# 1학기 수업계획\n1학기 평가 안내\n![그림](pic.png)\n')
        self.write('수업/pic.png', b'PNG ORIGINAL')
        self.write('수업/관련 없음.md', '바꿀 내용 없음\n')

    # Same requests the MD tab sends: body only, original location, backup on by default.
    def plan(self, rules, **extra):
        args = dict(job_id=self.batch(rules), include_body=True, include_filenames=False, save_mode='replace', create_backup=True)
        args.update(extra)
        return self.call('rename-preview', **args)

    def start(self, plan, **extra):
        ids, review = self.review(plan)
        body = dict(preview_id=plan['preview_id'], fingerprint=plan['fingerprint'], selected_ids=ids,
                    selection_fingerprint=review['selection_fingerprint'], confirm_references=True, confirm_replace=True, create_backup=True)
        body.update(extra)
        self.call('start-apply', **body)
        for _ in range(1000):
            value = self.call('job-status', preview_id=plan['preview_id'])
            if not value['worker_active']: return value
            time.sleep(.005)
        self.fail('worker stalled')

    def test_replace_changes_originals_keeps_backup_and_rolls_back(self):
        before = tx.snapshot(self.source)
        plan = self.plan([{'query': '1학기', 'replacement': '2학기', 'operation': 'replace'}])
        self.assertEqual(plan['save_mode'], 'replace')
        self.assertEqual({c['path'] for c in plan['candidates'] if c['selectable']}, {'수업/수업계획.md'})
        result = self.start(plan)
        self.assertEqual(result['state'], 'completed', result)
        self.assertEqual((self.source / '수업/수업계획.md').read_text(), '# 2학기 수업계획\n2학기 평가 안내\n![그림](pic.png)\n')
        self.assertEqual((self.source / '수업/관련 없음.md').read_text(), '바꿀 내용 없음\n')
        self.assertEqual((self.source / '수업/pic.png').read_bytes(), b'PNG ORIGINAL')
        backup = Path(result['result']['backup']['path'])
        self.assertTrue(backup.is_relative_to(self.app._note_backup_root))
        # Body-only: the backup holds exactly the notes that changed, as the same files.
        self.assertEqual(kept(tx.snapshot(backup))['files'], {'수업/수업계획.md': kept(before)['files']['수업/수업계획.md']})
        record = next(r for r in self.call('recovery-list')['records'] if r['preview_id'] == plan['preview_id'])
        self.assertTrue(record['can_rollback'])
        restored = self.call('recover', preview_id=plan['preview_id'], recovery_action='rollback', confirm=True)
        self.assertEqual(restored['state'], 'rolled_back')
        self.assertEqual(kept(tx.snapshot(self.source)), kept(before))

    def test_delete_changes_originals_and_keeps_backup(self):
        before = tx.snapshot(self.source)
        plan = self.plan([{'query': '1학기 평가 안내\n', 'operation': 'delete'}])
        result = self.start(plan)
        self.assertEqual(result['state'], 'completed', result)
        self.assertEqual((self.source / '수업/수업계획.md').read_text(), '# 1학기 수업계획\n![그림](pic.png)\n')
        self.assertEqual(kept(tx.snapshot(Path(result['result']['backup']['path'])))['files'], {'수업/수업계획.md': kept(before)['files']['수업/수업계획.md']})

    def test_original_apply_requires_replace_confirmation(self):
        before = tx.snapshot(self.source)
        plan = self.plan([{'query': '1학기', 'replacement': '2학기', 'operation': 'replace'}])
        result = self.start(plan, confirm_replace=False)
        self.assertEqual((result['state'], result['error']), ('failed', 'NOTE_OPERATIONS_REPLACE_CONFIRMATION_REQUIRED'))
        self.assertEqual(tx.snapshot(self.source), before)
        self.assertEqual([p for p in self.app._note_backup_root.iterdir()], [])

    def test_copy_choice_still_keeps_originals(self):
        before = fixtures.NotesTests.pins(self)
        manager = self.app.markdown_batch
        key = self.batch([{'query': '1학기', 'replacement': '2학기', 'operation': 'replace'}])
        manager.apply(key, manager.status(key)['fingerprint'], save_mode='copy', suffix='_사본')
        for _ in range(1000):
            job = manager.status(key)
            if job['state'] not in ('queued', 'validating', 'applying'): break
            time.sleep(.005)
        self.assertEqual(job['state'], 'completed', job)
        after = fixtures.NotesTests.pins(self)
        self.assertEqual({k: after[k] for k in before}, before)
        self.assertIn('2학기', (self.source / '수업/수업계획_사본.md').read_text())
        self.assertEqual([p for p in self.app._note_backup_root.iterdir()], [])

if __name__ == '__main__':
    unittest.main()
