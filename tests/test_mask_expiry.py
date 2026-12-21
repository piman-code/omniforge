"""Previews of 개인정보 가리기 nobody saved are retired by themselves and the database file shrinks. Synthetic notes only."""
import sqlite3
import threading
import time
import unittest
from unittest.mock import patch

import test_note_operations as fixtures
from omniforge import markdown_batch as mb
from omniforge.markdown_privacy import PrivacyError

RULES = [{'mode': 'mask', 'pattern_kind': 'literal', 'needle': '홍길동', 'mask_style': 'middle'}]
DAY = 86400


class MaskExpiryTests(unittest.TestCase):
    setUp = fixtures.NotesTests.setUp
    tearDown = fixtures.NotesTests.tearDown
    write = fixtures.NotesTests.write

    def preview(self, age_days=0):
        self.write('노트/a.md', '홍길동\n![p](pic.png)\n![m](없는폴더/x.png)\n'); self.write('노트/pic.png', b'synthetic')
        job = fixtures.NotesTests.batch(self, RULES)
        if age_days: self.sql('UPDATE jobs SET created=? WHERE id=?', (time.time() - age_days * DAY, job))
        return job

    def sql(self, text, values=()):
        with self.app.markdown_batch._db() as db: return db.execute(text, values).fetchall()

    def rows(self, job):
        return tuple(self.sql(f'SELECT COUNT(*) FROM {table} WHERE job=?', (job,))[0][0] for table in ('preview_assets', 'matches', 'job_documents'))

    def test_an_old_preview_nobody_saved_is_retired_and_only_its_image_records_go(self):
        manager = self.app.markdown_batch
        job = self.preview(age_days=31); before = self.rows(job); status = manager.status(job)
        self.assertGreater(before[0], 0); self.assertGreater(before[1], 0)
        self.sql('INSERT INTO asset_queue VALUES(?,?)', (job, 'left.png'))
        with patch.object(mb, 'EXPIRE_CHUNK', 1):  # every row in a step of its own
            self.assertEqual(manager.expire_previews(), {'retired': 1, 'removed_rows': before[0] + 1})
        self.assertEqual(self.rows(job), (0, before[1], before[2]))  # what it found and its documents stay
        self.assertEqual(self.sql('SELECT COUNT(*) FROM asset_queue WHERE job=?', (job,))[0][0], 0)
        after = manager.status(job)
        self.assertEqual((after['state'], after['error'], after['resume_allowed'], after['preview_editable']), ('stale', mb.EXPIRED, False, False))
        self.assertEqual((after['documents'], after['input_root']), (status['documents'], status['input_root']))
        self.assertIn(job, [item['id'] for item in manager.jobs()['items']])
        with self.assertRaisesRegex(PrivacyError, 'PREVIEW_NOT_READY'): manager.apply(job, status['fingerprint'], str(self.output))
        with self.assertRaisesRegex(PrivacyError, 'PREVIEW_NOT_READY'): manager.exclude(job, ['1'])
        self.assertEqual(manager.expire_previews(), {'retired': 0, 'removed_rows': 0})  # nothing twice
        fresh = self.preview()  # the same folder previews again as before
        self.assertEqual(manager.status(fresh)['state'], 'preview_ready'); self.assertEqual(self.rows(fresh), before)

    def test_recent_shown_and_saved_previews_stay(self):
        manager = self.app.markdown_batch
        recent, shown, saved, applying = self.preview(29), self.preview(40), self.preview(40), self.preview(40)
        # A newer preview of the folder exists for all of them, so only "younger than a day" protects by age.
        newest = self.preview(0.5)
        self.sql('UPDATE jobs SET created=? WHERE id=?', (time.time() - 0.6 * DAY, recent))
        self.sql('INSERT INTO views VALUES(?,?,?)', ('mask', mb._json({'job_id': shown, 'live': True}), time.time()))
        self.sql("UPDATE jobs SET state='completed',export_id=? WHERE id=?", ('e' * 32, saved))
        self.sql("UPDATE jobs SET state='interrupted',resume_phase='apply' WHERE id=?", (applying,))
        before = {job: self.rows(job) for job in (recent, shown, saved, applying, newest)}
        self.assertEqual(manager.expire_previews(), {'retired': 0, 'removed_rows': 0})
        self.assertEqual({job: self.rows(job) for job in before}, before)
        self.assertEqual({manager.status(job)['state'] for job in (recent, shown, newest)}, {'preview_ready'})

    def test_an_older_preview_of_a_folder_goes_after_a_day_once_a_newer_one_exists(self):
        manager = self.app.markdown_batch
        older = self.preview(2)
        self.assertEqual(manager.expire_previews()['retired'], 0)  # the only preview of its folder: kept for 30 days
        newer = self.preview()
        self.assertEqual(manager.expire_previews()['retired'], 1)
        self.assertEqual((manager.status(older)['state'], manager.status(newer)['state']), ('stale', 'preview_ready'))
        self.assertEqual(self.rows(older)[0], 0); self.assertGreater(self.rows(newer)[0], 0)

    def test_stopped_and_failed_previews_go_after_thirty_days_and_a_running_one_never(self):
        manager = self.app.markdown_batch
        stopped, failed, young, running = self.preview(31), self.preview(31), self.preview(0.5), self.preview(31)
        self.sql("UPDATE jobs SET state='cancelled',resume_phase='preview' WHERE id IN (?,?)", (stopped, young))
        self.sql("UPDATE jobs SET state='failed' WHERE id=?", (failed,))
        gate = threading.Event(); worker = threading.Thread(target=gate.wait, daemon=True); worker.start()
        manager.threads[running] = worker
        try:
            self.assertEqual(manager.expire_previews()['retired'], 1)
            self.assertFalse(manager.compact())  # never while a job runs
        finally:
            gate.set(); worker.join()
        self.assertEqual([manager.status(job)['state'] for job in (stopped, failed, young, running)], ['stale', 'failed', 'cancelled', 'preview_ready'])
        self.assertEqual([self.rows(job)[0] > 0 for job in (stopped, failed, young, running)], [False, False, True, True])
        self.assertFalse(manager.status(stopped)['resume_allowed'])

    def test_the_file_shrinks_only_when_it_is_worth_it_and_there_is_room(self):
        manager = self.app.markdown_batch
        job = self.preview(31)
        with manager._db() as db:
            db.executemany('INSERT INTO preview_assets VALUES(?,?,?,?)', ((job, f'폴더/{i:06d}-' + 'x' * 200 + '.png', 'a' * 64, '') for i in range(20000)))
        self.assertGreater(manager.expire_previews()['removed_rows'], 20000)
        size = manager.storage(); self.assertGreater(size['free_bytes'], 1024 * 1024)
        self.assertFalse(manager.compact())  # far below the amount worth a rewrite
        with patch.object(mb, 'COMPACT_FREE_BYTES', 1024):
            with patch.object(manager, '_disk_space', side_effect=PrivacyError('DISK_SPACE_LOW')):
                self.assertFalse(manager.compact())
            self.assertEqual(manager.storage(), size)
            self.assertTrue(manager.compact())
        after = manager.storage()
        self.assertEqual(after['free_bytes'], 0); self.assertLess(after['db_bytes'], size['db_bytes'] - size['free_bytes'] + 4096 * 8)
        with sqlite3.connect(manager.db_path) as db: self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
        self.assertEqual(manager.status(job)['state'], 'stale')

    def test_only_the_served_app_tidies_and_the_switch_turns_it_off(self):
        manager = self.app.markdown_batch
        job = self.preview(31)
        self.assertIsNone(manager.tidy_later()); self.assertIsNone(manager.tidy())  # an app nobody served
        manager.auto_tidy = lambda: False
        self.assertIsNone(manager.tidy()); self.assertEqual(manager.status(job)['state'], 'preview_ready')
        manager.auto_tidy = lambda: True
        manager.tidy_later().join(timeout=30)
        value = manager.tidy_last
        self.assertEqual((value['retired'], value['compacted'], value['db_bytes'] > 0), (1, False, True), value)
        self.assertEqual(manager.tidy()['retired'], 1)  # the total of this app run, not "0" after a quiet pass
        with patch.object(manager, 'expire_previews', side_effect=sqlite3.OperationalError('x')):
            self.assertEqual(manager.tidy(), {'error': 'MD_BATCH_TIDY_FAILED'})
        # A preview that finishes starts the next pass by itself.
        manager.tidy_thread = None; self.preview()
        self.assertIsNotNone(manager.tidy_thread); manager.tidy_thread.join(timeout=30)


if __name__ == '__main__':
    unittest.main()
