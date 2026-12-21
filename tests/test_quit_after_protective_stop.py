"""Native quit after a protective stop: the ended worker's stop is saved, so quit
is allowed; a live, unowned or unsaved worker still blocks it. Synthetic state only."""
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from omniforge import convert as core, lifecycle, native_session

SWIFT = Path(__file__).resolve().parents[1] / 'native' / 'OmniForge.swift'
OWNER = 'a' * 32


def clean_status(**extra):
    return {'queue_errors': [], 'worker_state_unknown': False, 'worker_active': False} | extra


class QuitAfterProtectiveStopTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='omniforge-quit-stop-')).resolve()
        (self.root / '.local-runs').mkdir()
        boundary = patch.object(core, 'PROJECT', self.root); boundary.start(); self.addCleanup(boundary.stop)
        self.queue = self.root / '.local-runs' / 'state' / 'queues' / 'run-001'
        self.queue.mkdir(parents=True)
        self.set_state('stopped')
        (self.queue / 'stops' / 'run-001').mkdir(parents=True)
        (self.queue / 'stops' / 'run-001' / 'reason.json').write_text(json.dumps({'state': 'stopped', 'reason': 'PROCESS_LIBRARY_CHILD_EXIT'}))
        self.status = patch.object(native_session, 'status', side_effect=lambda app: clean_status())
        self.status.start(); self.addCleanup(self.status.stop)

    def set_state(self, state):
        with sqlite3.connect(self.queue / 'queue.sqlite') as db:
            db.execute('CREATE TABLE IF NOT EXISTS control(id INTEGER PRIMARY KEY, state TEXT)')
            db.execute('INSERT OR REPLACE INTO control VALUES(1, ?)', (state,))

    def state(self):
        with sqlite3.connect(self.queue / 'queue.sqlite') as db:
            return db.execute('SELECT state FROM control WHERE id=1').fetchone()[0]

    def app(self, record):
        lock = threading.RLock()
        app = type('App', (), {})()
        app.lock, app.workers, app.queue = lock, {'q': record}, lambda key: self.queue
        app.closing, app.native_owner, app.stopped = False, OWNER, 0
        def stop_owned_work():
            app.stopped += 1
        app.stop_owned_work = stop_owned_work
        lifecycle.initialize(app)
        return app

    def verify(self, record):
        return lifecycle._verify_stopped(self.app(record), [('q', record)])

    def test_protective_stop_after_worker_exit_allows_quit_and_keeps_record(self):
        for code in (1, 2):
            value = self.verify({'done': True, 'exit': code, 'action': 'library'})
            self.assertEqual(value['protective_stops'], [{'id': 'q', 'reason': 'PROCESS_LIBRARY_CHILD_EXIT'}])
        self.assertEqual(self.state(), 'stopped')
        self.assertTrue((self.queue / 'stops' / 'run-001' / 'reason.json').is_file())

    def test_unreadable_stop_reason_does_not_block_quit(self):
        (self.queue / 'stops' / 'run-001' / 'reason.json').write_text('[]')
        value = self.verify({'done': True, 'exit': 1, 'action': 'library'})
        self.assertEqual(value['protective_stops'], [{'id': 'q', 'reason': 'PROTECTIVE_STOP_REASON_UNAVAILABLE'}])

    def test_prepare_quit_reports_protective_stop_and_does_not_resume(self):
        app = self.app({'done': True, 'exit': 1, 'action': 'library'})
        first = lifecycle.prepare_quit(app, {'nonce': OWNER, 'retry': True})
        self.assertTrue(first['new_work_blocked'])
        app.lifecycle_thread.join(5)
        value = lifecycle.prepare_quit(app, {'nonce': OWNER, 'retry': False})
        self.assertTrue(value['ready_to_quit'])
        self.assertIsNone(value['shutdown_error'])
        self.assertEqual([row['reason'] for row in value['protective_stops']], ['PROCESS_LIBRARY_CHILD_EXIT'])
        self.assertEqual(self.state(), 'stopped')
        self.assertEqual(app.stopped, 1)

    def test_ordinary_quit_reports_no_protective_stop(self):
        self.set_state('finished')
        app = self.app({'done': True, 'exit': 0, 'action': 'library'})
        lifecycle.prepare_quit(app, {'nonce': OWNER})
        app.lifecycle_thread.join(5)
        value = lifecycle.prepare_quit(app, {'nonce': OWNER})
        self.assertTrue(value['ready_to_quit'])
        self.assertEqual(value['protective_stops'], [])

    def test_unended_or_unrecorded_worker_still_blocks(self):
        for record in ({'done': False, 'exit': None}, {'done': True, 'exit': None},
                       {'done': True, 'exit': True}, {'done': True, 'exit': 1, 'log_error': 'WORKER_EXIT_RECORD_FAILED'}):
            with self.subTest(record=record), self.assertRaises(RuntimeError):
                self.verify(record | {'action': 'library'})

    def test_nonzero_exit_without_saved_stop_still_blocks(self):
        for state in ('running', 'starting', 'finished', 'cancelled'):
            self.set_state(state)
            with self.subTest(state=state), self.assertRaisesRegex(RuntimeError, 'WORKER_TERMINATION_NOT_CONFIRMED'):
                self.verify({'done': True, 'exit': 1, 'action': 'library'})

    def test_failed_export_is_not_treated_as_protective_stop(self):
        with self.assertRaisesRegex(RuntimeError, 'WORKER_TERMINATION_NOT_CONFIRMED'):
            self.verify({'done': True, 'exit': 1, 'action': 'export'})

    def test_clean_exit_with_stopped_queue_keeps_existing_block(self):
        with self.assertRaisesRegex(RuntimeError, 'QUEUE_PROTECTIVE_STOP'):
            self.verify({'done': True, 'exit': 0, 'action': 'library'})

    def test_live_or_unowned_worker_still_blocks(self):
        for status, code in ((clean_status(worker_active=True), 'OWNED_WORKER_SHUTDOWN_NOT_CONFIRMED'),
                             (clean_status(worker_state_unknown=True), 'OWNED_WORKER_SHUTDOWN_NOT_CONFIRMED'),
                             (clean_status(queue_errors=[{'error': 'LIBRARY_OWNER_CHANGED'}]), 'NATIVE_QUEUE_OWNER_UNVERIFIED')):
            with self.subTest(code=code), patch.object(native_session, 'status', return_value=status), \
                    self.assertRaisesRegex(RuntimeError, code):
                self.verify({'done': True, 'exit': 1, 'action': 'library'})

    def test_held_worker_lock_still_blocks(self):
        fd = os.open(self.queue / 'worker.lock', os.O_CREAT | os.O_RDWR)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        with self.assertRaisesRegex(RuntimeError, 'OWNED_WORKER_SHUTDOWN_NOT_CONFIRMED'):
            self.verify({'done': True, 'exit': 1, 'action': 'library'})

    def test_damaged_queue_database_still_blocks(self):
        (self.queue / 'queue.sqlite').write_bytes(b'not a database' * 100)
        with self.assertRaises(Exception):
            self.verify({'done': True, 'exit': 1, 'action': 'library'})

    def test_native_window_says_protective_stop_is_saved(self):
        text = SWIFT.read_text()
        start = text.index('func pollQuitPreparation')
        body = text[start:text.index('func stopPortableSetup', start)]
        self.assertIn('payload["protective_stops"]', body)
        self.assertIn('보호 중단 상태로 저장하고 종료합니다.', body)
        self.assertIn('자동으로 이어 하지 않습니다', body)
        # The message is shown only after the core confirmed it is ready to quit.
        self.assertLess(body.index('payload["ready_to_quit"]'), body.index('보호 중단 상태로 저장하고 종료합니다.'))


if __name__ == '__main__':
    unittest.main()
