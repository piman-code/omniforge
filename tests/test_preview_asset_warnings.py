"""Links a preview cannot find are counted, not stored one row each; the one-time compaction of older databases."""
import fcntl
import hashlib
import importlib.util
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

import test_note_operations as fixtures
from omniforge import markdown_batch as mb
from omniforge.markdown_batch import BatchWorkspace

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/compact_markdown_batch.py'
spec = importlib.util.spec_from_file_location('product_compact_markdown_batch', SCRIPT)
compact = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compact)

RULES = [{'mode': 'mask', 'pattern_kind': 'literal', 'needle': '홍길동', 'mask_style': 'middle'}]
MISSING, OUTSIDE, NOTES = 90, 5, 3


class PreviewAssetWarningTests(unittest.TestCase):
    setUp = fixtures.NotesTests.setUp
    tearDown = fixtures.NotesTests.tearDown
    write = fixtures.NotesTests.write

    def wait(self, key):
        manager = self.app.markdown_batch
        for _ in range(4000):
            thread = manager.threads.get(key)
            if not thread or not thread.is_alive(): return manager.status(key)
            __import__('time').sleep(.005)
        self.fail('preview stalled')

    def notes(self):
        """Each note: links to files that are not there (one written twice), links leaving the folder, one real file."""
        for i in range(NOTES):
            body = '홍길동\n' + ''.join(f'![m](없는폴더/{i}-{k}.png)\n' for k in range(MISSING)) + f'![m](없는폴더/{i}-0.png)\n'
            body += ''.join(f'![o](../../밖/{i}-{k}.png)\n' for k in range(OUTSIDE)) + '![p](pic.png)\n'
            self.write(f'노트/{i}.md', body)
        self.write('노트/pic.png', b'synthetic')

    def preview(self, stop_after_first=False):
        manager = self.app.markdown_batch; scope = manager.open(str(self.source), True); real = mb._blocks; seen = []
        def stop(*args, **kwargs):
            yield from real(*args, **kwargs)
            if not seen:
                seen.append(True)
                for event in manager.events.values(): event.set()
        context = patch.object(mb, '_blocks', side_effect=stop) if stop_after_first else __import__('contextlib').nullcontext()
        with context:
            return self.wait(manager.preview(scope['id'], {'all': True}, RULES)['id'])

    def rows(self, job):
        with self.app.markdown_batch._db() as db:
            return tuple(db.execute("SELECT COALESCE(SUM(error=''),0),COALESCE(SUM(error=?),0),COALESCE(SUM(error!='' AND error!=?),0) FROM preview_assets WHERE job=?",
                                    (mb.OUTSIDE_ROOT, mb.OUTSIDE_ROOT, job)).fetchone())

    def test_a_hundred_missing_links_keep_a_row_and_every_one_is_counted(self):
        self.notes(); status = self.preview()
        self.assertEqual(status['state'], 'preview_ready')
        # Every link leaving the folder keeps its row: saving beside the originals reads them back one by one.
        self.assertEqual(self.rows(status['id']), (1, NOTES * OUTSIDE, mb.WARNING_ROWS))
        self.assertEqual(status['asset_warning_count'], NOTES * (MISSING + OUTSIDE))  # the link written twice counts once
        self.assertEqual(len(status['asset_warnings']), 100)
        self.assertEqual(status['fingerprint'], self.app.markdown_batch._fingerprint(status['id']))

    def test_a_preview_stopped_and_continued_counts_each_note_once(self):
        self.notes(); paused = self.preview(stop_after_first=True)
        self.assertEqual((paused['checked_documents'], paused['asset_warning_count']), (1, MISSING + OUTSIDE))
        self.app.markdown_batch.resume(paused['id']); done = self.wait(paused['id'])
        self.assertEqual((done['state'], done['asset_warning_count']), ('preview_ready', NOTES * (MISSING + OUTSIDE)))
        self.assertEqual(self.rows(done['id']), (1, NOTES * OUTSIDE, mb.WARNING_ROWS))

    def older(self, job, extra=400):
        """The same job as a build before the change left it: no numbers, one row per missing link."""
        with self.app.markdown_batch._db() as db:
            db.execute('UPDATE jobs SET asset_warning_legacy=NULL WHERE id=?', (job,))
            db.execute('UPDATE job_documents SET asset_warnings=NULL WHERE job=?', (job,))
            db.executemany('INSERT INTO preview_assets VALUES(?,?,?,?)',
                           ((job, f'invalid:노트/0.md:옛/{k:04d}-' + 'x' * 400 + '.png', '', "[Errno 2] No such file or directory: '옛'") for k in range(extra)))
        return sum(self.rows(job)[1:])

    def test_a_preview_from_an_older_build_still_shows_its_count_and_continues_from_it(self):
        self.notes(); paused = self.preview(stop_after_first=True); total = self.older(paused['id'])
        self.assertEqual(self.app.markdown_batch.status(paused['id'])['asset_warning_count'], total)
        self.app.markdown_batch.resume(paused['id']); done = self.wait(paused['id'])
        self.assertEqual(done['asset_warning_count'], total + (NOTES - 1) * (MISSING + OUTSIDE))

    def database(self):
        return self.app.markdown_batch.db_path

    def sha(self, path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def test_compaction_keeps_what_is_read_back_and_the_count_and_returns_the_space(self):
        self.notes(); status = self.preview(); job = status['id']; total = self.older(job, extra=3000)
        newer = self.preview()  # a preview made after the change keeps its own numbers
        before_rows = self.rows(job); matches = status['matches']
        self.app.markdown_batch.close()
        db, lock, backup = self.database(), self.root / 'native.lock', self.root / 'backup'
        server = self.root / 'state' / 'server.lock'
        lock.touch(); server.touch(); backup.mkdir(); original = self.sha(db); size = db.stat().st_size

        counted = compact.run(db, lock)  # counting only
        self.assertEqual((counted['applied'], self.sha(db)), (False, original))
        self.assertEqual(counted['summary']['rows_removed'], 3000)

        for running in (lock, server):  # the window app, or only the server that opens the database
            with running.open('r+') as held:
                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaisesRegex(compact.Refused, 'APP_RUNNING'): compact.run(db, lock, backup, apply=True)
        reading = sqlite3.connect(db); reading.execute('BEGIN'); reading.execute('SELECT COUNT(*) FROM jobs').fetchone()
        with sqlite3.connect(db) as writer: writer.execute("INSERT INTO views VALUES('probe','{}',0)")  # pages only in the log
        try:  # someone else still has the database open
            with patch.object(compact, 'BUSY_SECONDS', 0.2), self.assertRaisesRegex(compact.Refused, 'DATABASE_BUSY'):
                compact.run(db, lock, backup, apply=True)
        finally:
            reading.close()
        self.assertEqual(list(backup.iterdir()), [])
        tidy = sqlite3.connect(db, isolation_level=None)
        tidy.execute("DELETE FROM views WHERE tab='probe'"); tidy.execute('PRAGMA wal_checkpoint(TRUNCATE)'); tidy.close()
        original = self.sha(db)
        self.assertEqual((self.sha(db), list(backup.iterdir())), (original, []))
        with self.assertRaisesRegex(compact.Refused, 'BACKUP_DIR_REQUIRED'): compact.run(db, lock, apply=True)

        report = compact.run(db, lock, backup, apply=True)
        self.assertTrue(report['passed'], report)
        self.assertEqual(self.sha(backup / db.name), original)
        self.assertLess(report['bytes_after'], size // 2)
        with self.assertRaisesRegex(compact.Refused, 'BACKUP_DIR_INVALID'): compact.run(db, lock, backup, apply=True)

        self.app.markdown_batch = BatchWorkspace(self.root / 'state' / 'markdown-batch', forbidden_outputs=[self.root / 'state'])
        self.assertEqual(self.rows(job), (before_rows[0], before_rows[1], mb.WARNING_ROWS))
        after = self.app.markdown_batch.status(job)
        self.assertEqual((after['asset_warning_count'], after['matches'], after['state']), (total, matches, 'preview_ready'))
        self.assertEqual(len(after['asset_warnings']), 100)
        again = self.app.markdown_batch.status(newer['id'])
        self.assertEqual((again['asset_warning_count'], self.rows(newer['id'])), (newer['asset_warning_count'], (1, NOTES * OUTSIDE, mb.WARNING_ROWS)))
        with sqlite3.connect(db) as check:
            self.assertEqual(check.execute('PRAGMA integrity_check').fetchone()[0], 'ok')


if __name__ == '__main__': unittest.main()
