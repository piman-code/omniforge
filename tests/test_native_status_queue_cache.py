"""The polled status remembers what a past queue's unchanged files said; quit decisions never do."""
import fcntl
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
import uuid
from unittest.mock import patch

from omniforge import convert as core, native_session, web, lifecycle


def make_queue(app, number, state='finished', jobs=(('done', 3),)):
    key = uuid.uuid4().hex
    queue = app.root / 'queues' / ('run-%03d' % number); queue.mkdir(parents=True)
    with sqlite3.connect(queue / 'queue.sqlite') as db:
        db.execute('CREATE TABLE jobs(id TEXT PRIMARY KEY,state TEXT NOT NULL)')
        db.execute('CREATE TABLE control(id INTEGER PRIMARY KEY,state TEXT NOT NULL)')
        db.execute('INSERT INTO control VALUES(1,?)', (state,))
        for name, count in jobs:
            db.executemany('INSERT INTO jobs VALUES(?,?)', [(uuid.uuid4().hex, name) for _ in range(count)])
    with app.db() as db:
        db.execute('INSERT INTO queues VALUES(?,?,?,?,?)', (key, uuid.uuid4().hex, '[]', str(queue), '2026-12-04T00:00:%02d' % (number % 60)))
    return key, queue


class QueueCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='omniforge-status-cache-')
        root = Path(self.temp.name).resolve(); (root / '.local-runs').mkdir()
        self.project = patch.object(core, 'PROJECT', root); self.project.start()
        self.app = web.Application(root / '.local-runs' / 'web')
        self.addCleanup(self.temp.cleanup); self.addCleanup(self.project.stop); self.addCleanup(self.app.close)
        # The queues of these tests are made a moment before they are asked about; the wait for a file to settle has its own test.
        self.settle = patch.object(native_session, '_SETTLE_NS', 0); self.settle.start(); self.addCleanup(self.settle.stop)

    def opened(self):
        """Count the queue databases a call opens."""
        real, seen = sqlite3.connect, []
        def connect(target, *args, **kwargs):
            if 'queue.sqlite' in str(target): seen.append(str(target))
            return real(target, *args, **kwargs)
        return patch.object(native_session.sqlite3, 'connect', connect), seen

    def test_a_hundred_past_queues_are_read_once_and_the_answer_stays_the_same(self):
        for number in range(100): make_queue(self.app, number)
        plain = native_session._lifecycle_queues(self.app)
        self.assertEqual(len(plain[0]), 100); self.assertEqual(plain[1:], ([], False))
        patcher, seen = self.opened()
        with patcher:
            first = native_session._lifecycle_queues(self.app, True); count = len(seen)
            second = native_session._lifecycle_queues(self.app, True)
            self.assertEqual((count, len(seen)), (100, 100))        # the second call opened no queue database
            self.assertEqual(first, plain); self.assertEqual(second, plain)
            native_session._lifecycle_queues(self.app)              # a quit decision reads all of them again
            self.assertEqual(len(seen), 200)
        self.assertEqual(native_session.status(self.app, cached=True)['queues'], native_session.status(self.app)['queues'])

    def test_a_changed_queue_is_read_again_and_only_that_one(self):
        keys = [make_queue(self.app, number) for number in range(5)]
        native_session._lifecycle_queues(self.app, True)
        key, queue = keys[2]
        with sqlite3.connect(queue / 'queue.sqlite') as db:
            db.execute('INSERT INTO jobs VALUES(?,?)', (uuid.uuid4().hex, 'waiting'))
        patcher, seen = self.opened()
        with patcher: value = native_session._lifecycle_queues(self.app, True)
        self.assertEqual(seen, [(queue / 'queue.sqlite').as_uri() + '?mode=ro'])
        row = next(q for q in value[0] if q['id'] == key)
        self.assertEqual((row['counts'], row['total']), ({'done': 3, 'waiting': 1}, 4))

    def test_the_lock_is_looked_at_every_time(self):
        key, queue = make_queue(self.app, 1, state='running', jobs=(('running', 1),))
        (queue / 'worker.lock').write_bytes(b'')
        holder = os.open(queue / 'worker.lock', os.O_RDONLY); self.addCleanup(os.close, holder)
        fcntl.flock(holder, fcntl.LOCK_EX)
        busy = native_session._lifecycle_queues(self.app, True)
        self.assertEqual((busy[0][0]['worker_active'], busy[0][0]['state']), (True, 'running'))
        fcntl.flock(holder, fcntl.LOCK_UN)
        patcher, seen = self.opened()
        with patcher: idle = native_session._lifecycle_queues(self.app, True)
        self.assertEqual(seen, [])                                  # remembered, yet the freed lock is reported
        self.assertEqual((idle[0][0]['worker_active'], idle[0][0]['state']), (False, 'interrupted'))
        self.assertEqual(idle, native_session._lifecycle_queues(self.app))
        fcntl.flock(holder, fcntl.LOCK_EX)
        self.assertTrue(native_session._lifecycle_queues(self.app, True)[0][0]['worker_active'])
        self.assertTrue(native_session.status(self.app, cached=True)['worker_active'])
        (queue / 'worker.lock').unlink()                            # running jobs without a lock file: unknown, as before
        self.assertEqual(native_session._lifecycle_queues(self.app, True), native_session._lifecycle_queues(self.app))
        self.assertTrue(native_session._lifecycle_queues(self.app, True)[2])

    def test_a_queue_with_an_error_is_never_remembered_and_a_replaced_folder_is_read_again(self):
        key, queue = make_queue(self.app, 1)
        native_session._lifecycle_queues(self.app, True)
        os.rename(queue / 'queue.sqlite', queue / 'gone.sqlite')
        for _ in range(2):
            broken = native_session._lifecycle_queues(self.app, True)
            self.assertEqual((broken[0][0]['state'], broken[0][0]['worker_active'], broken[2]), ('unavailable', True, True))
            self.assertEqual(broken, native_session._lifecycle_queues(self.app))
        self.assertNotIn(key, self.app._native_queue_cache)
        os.rename(queue / 'gone.sqlite', queue / 'queue.sqlite')
        self.assertEqual(native_session._lifecycle_queues(self.app, True)[0][0]['state'], 'finished')
        # The folder is swapped for another one of the same name: its files are not the remembered ones.
        os.rename(queue, queue.with_name('run-900'))
        queue.mkdir()
        with sqlite3.connect(queue / 'queue.sqlite') as db:
            db.execute('CREATE TABLE jobs(id TEXT PRIMARY KEY,state TEXT NOT NULL)')
            db.execute('CREATE TABLE control(id INTEGER PRIMARY KEY,state TEXT NOT NULL)')
            db.execute("INSERT INTO control VALUES(1,'stopped')")
        self.assertEqual(native_session._lifecycle_queues(self.app, True)[0][0]['state'], 'stopped')
        # A link in place of the folder is refused, remembered or not.
        os.rename(queue, queue.with_name('run-901')); os.symlink(queue.with_name('run-901'), queue)
        linked = native_session._lifecycle_queues(self.app, True)
        self.assertEqual((linked[0][0]['state'], linked[2]), ('unavailable', True))

    def test_the_folder_of_all_queues_swapped_for_a_link_is_refused_even_when_remembered(self):
        make_queue(self.app, 1); make_queue(self.app, 2)
        native_session._lifecycle_queues(self.app, True)
        root = self.app.root / 'queues'
        os.rename(root, root.with_name('queues-real')); os.symlink(root.with_name('queues-real'), root)
        fresh, polled = native_session._lifecycle_queues(self.app), native_session._lifecycle_queues(self.app, True)
        self.assertEqual(polled, fresh)
        self.assertTrue(polled[2]); self.assertTrue(all(q['worker_active'] and q['state'] == 'unavailable' for q in polled[0]))
        self.assertEqual(self.app._native_queue_cache, {})

    def test_a_removed_queue_is_forgotten_and_only_the_polled_status_uses_the_memory(self):
        key, queue = make_queue(self.app, 1)
        native_session._lifecycle_queues(self.app, True)
        self.assertIn(key, self.app._native_queue_cache)
        with self.app.db() as db: db.execute('DELETE FROM queues WHERE id=?', (key,))
        self.assertEqual(native_session._lifecycle_queues(self.app, True)[0], [])
        self.assertEqual(self.app._native_queue_cache, {})
        source = Path(web.__file__).read_text()
        self.assertEqual(source.count('native_status(app,cached=True)'), 1)
        quit_source = Path(lifecycle.__file__).read_text()
        self.assertEqual(quit_source.count('status(app)'), 3); self.assertNotIn('cached', quit_source)

    def test_a_commit_that_leaves_size_and_times_alone_is_still_seen(self):
        """A disk that keeps whole seconds: the same size and the same times after another commit."""
        key, queue = make_queue(self.app, 1, jobs=(('done', 3),))
        native_session._lifecycle_queues(self.app, True)
        path = queue / 'queue.sqlite'; before = os.stat(path)
        with sqlite3.connect(path) as db: db.execute("UPDATE jobs SET state='failed'")
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        after = os.stat(path)
        self.assertEqual((after.st_size, after.st_mtime_ns), (before.st_size, before.st_mtime_ns))
        real = native_session.os.lstat
        def frozen(target, *args, **kwargs):
            info = real(target, *args, **kwargs)
            if str(target) != str(path): return info
            return _Same(info, before)
        with patch.object(native_session.os, 'lstat', frozen):
            item = native_session._lifecycle_queues(self.app, True)[0][0]
        self.assertEqual(item['counts'], {'failed': 3})

    def test_a_file_stamped_far_in_the_future_does_not_stay_unsettled_for_ever(self):
        from omniforge import native_session as ns
        now = 10 ** 18; entry = lambda t: (1, 1, 1, t, t)
        self.settle.stop(); self.addCleanup(self.settle.start)
        self.assertTrue(ns._settled((entry(now + 86400 * 10 ** 9),), now)); self.assertFalse(ns._settled((entry(now + 10 ** 9),), now))
        self.assertFalse(ns._settled((entry(now - 10 ** 9),), now)); self.assertTrue(ns._settled((entry(now - 3 * 10 ** 9), None), now))

    def test_a_queue_changed_a_moment_ago_is_not_remembered_yet(self):
        self.settle.stop(); self.settle = patch.object(native_session, '_SETTLE_NS', 2_000_000_000); self.settle.start()
        make_queue(self.app, 1)
        patcher, seen = self.opened()
        with patcher:
            native_session._lifecycle_queues(self.app, True); native_session._lifecycle_queues(self.app, True)
            self.assertEqual(len(seen), 2)                          # read both times: the files are too new
            later = native_session.time.time_ns() + 3_000_000_000
            with patch.object(native_session.time, 'time_ns', lambda: later):
                native_session._lifecycle_queues(self.app, True); native_session._lifecycle_queues(self.app, True)
            self.assertEqual(len(seen), 3)                          # settled: read once more, then remembered


class _Same:
    """A file's lstat with the recorded times of an earlier moment (what a coarse clock would show)."""
    def __init__(self, info, earlier): self._info, self._earlier = info, earlier
    def __getattr__(self, name):
        if name in ('st_mtime_ns', 'st_ctime_ns'): return getattr(self._earlier, name)
        return getattr(self._info, name)


if __name__ == '__main__':
    unittest.main()
