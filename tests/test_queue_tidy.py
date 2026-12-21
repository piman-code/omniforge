"""Leftover working folders of finished queues: only those move, to one folder handed to the
system bin; results and failure records keep working afterwards. Synthetic state only."""
from contextlib import contextmanager
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from omniforge import batch, convenience, convert as core, library, queue_tidy as tidy

LEDGER = 'chunk-ledger-' + 'a' * 64


class QueueTidyTests(unittest.TestCase):
    def setUp(self):
        base = core.PROJECT / '.local-runs'; base.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix='queue-tidy-test-', dir=base)
        self.root = Path(self.temp.name).resolve()
        self.source, self.state, self.output = self.root / 'source', self.root / 'state', self.root / 'output'
        self.source.mkdir(); self.state.mkdir()
        (self.source / 'main.md').write_text('# Synthetic note\n')
        (self.source / 'blank.md').write_text('   \n')  # converts to nothing: a real failed attempt with its proof
        self.manager = library.Libraries(self.state)
        self.registered = self.manager.register(str(self.source), str(self.output), True)
        self.registry = self.root / 'registry.sqlite'
        with sqlite3.connect(self.registry) as db:
            db.execute('CREATE TABLE queues(id TEXT PRIMARY KEY, path TEXT, created_at TEXT)')
        self.binned = self.root / 'bin'
        self.app = SimpleNamespace(root=self.state, db=self.database, closing=False, workers={}, _trash_runner=self.to_bin)
        reserve = patch('omniforge.library.MIN_FREE', 1024 * 1024); reserve.start(); self.addCleanup(reserve.stop)

    def tearDown(self): self.temp.cleanup()

    @contextmanager
    def database(self):
        db = sqlite3.connect(self.registry); db.row_factory = sqlite3.Row
        try: yield db
        finally: db.close()

    def to_bin(self, argv, **kwargs):
        self.assertEqual(argv[0], '/usr/bin/trash'); self.assertEqual(len(argv), 2)
        self.binned.mkdir(exist_ok=True); os.rename(argv[1], self.binned / Path(argv[1]).name)
        return SimpleNamespace(returncode=0)

    def run_queue(self):
        scan = self.manager.scan(self.registered['id']); key = uuid.uuid4().hex
        queue = self.manager.create_queue(self.registered['id'], scan['generation'], self.state / 'queues', key, order='engine')
        with sqlite3.connect(self.registry) as db:
            db.execute('INSERT INTO queues VALUES(?,?,?)', (key, str(queue), datetime.now(timezone.utc).isoformat()))
        result = library.run_queue(queue, timeout=30)
        with library.database(queue / 'queue.sqlite') as db:
            rows = {r['relative_path']: dict(r) for r in db.execute(
                'SELECT i.relative_path,i.run_path,i.job_id,j.state,j.error FROM library_items i JOIN jobs j ON j.id=i.job_id')}
        return key, queue, result, rows

    def leftovers(self, queue, rows):
        """What a real large conversion leaves behind, next to the files that must stay."""
        made = []
        for row in rows.values():
            item = queue / 'items' / row['job_id']
            for run in sorted(item.glob('run-*')):
                (run / 'tmp').mkdir(exist_ok=True); (run / 'tmp' / 'scratch.bin').write_bytes(b'x' * 5000); made.append(run / 'tmp')
                if not (run / 'completed.json').exists():
                    (run / 'staging' / 'output').mkdir(parents=True, exist_ok=True)
                    (run / 'staging' / 'output' / 'half.md').write_bytes(b'y' * 5000); made.append(run / 'staging')
            ledger = item / LEDGER; (ledger / 'ranges').mkdir(parents=True)
            (ledger / 'ranges' / 'part.bin').write_bytes(b'z' * 5000); made.append(ledger)
        return made

    def kept(self, queue):
        skip = ('tmp', 'staging', LEDGER)
        return {p.relative_to(queue).as_posix(): p.read_bytes() for p in sorted(queue.rglob('*'))
                if p.is_file() and p.name != 'worker.lock' and not any(part in skip for part in p.relative_to(queue).parts)}

    def call(self, action, **body):
        value = convenience.operation(self.app, action, body)
        worker = tidy._tidy(self.app).thread
        if worker: worker.join(30)
        return value

    def measured(self):
        self.call('tidy/measure'); value = self.call('tidy/status')
        self.assertEqual((value['state'], value['error']), ('ready', None), value)
        return value['plan']

    def test_only_working_folders_move_and_later_queues_still_reuse_and_defer(self):
        key, queue, result, rows = self.run_queue()
        self.assertEqual(result['state'], 'finished', result)
        self.assertEqual((rows['main.md']['state'], rows['blank.md']['state']), ('completed', 'failed'), rows)
        made = self.leftovers(queue, rows); before = self.kept(queue)
        plan = self.measured()
        self.assertEqual((plan['folders'], plan['queues'], plan['skipped']), (len(made), 1, {}))
        self.assertTrue(all(plan['bytes'][kind] > 0 for kind in ('ledger', 'staging', 'tmp')), plan)
        self.assertTrue(all(p.exists() for p in made))  # measuring moves nothing
        self.assertEqual(self.call('tidy/clean', confirm=True)['state'], 'cleaning')
        done = self.call('tidy/status')
        self.assertEqual((done['state'], done['result']['moved_folders'], done['result']['failed'], done['result']['in_bin'],
                          done['result']['folder']), ('done', len(made), 0, True, None), done)
        self.assertEqual(done['result']['moved_bytes'], plan['total_bytes'])
        self.assertEqual(self.kept(queue), before)  # results, source copies, pins, proofs and the database are untouched
        for path in made:
            self.assertEqual(path.exists(), path.name != LEDGER)  # runs keep an empty working folder; the ledger is gone
            self.assertFalse(path.exists() and any(path.iterdir()))
        holder, = self.binned.iterdir()
        self.assertTrue((holder / 'moved.json').is_file())
        self.assertTrue((holder / queue.name / 'items' / rows['blank.md']['job_id'] / LEDGER / 'ranges' / 'part.bin').is_file())
        self.assertEqual(list((self.state / 'queue-tidy').iterdir()), [])
        # The point of keeping the rest: the next queue reuses the result and carries the failure forward.
        _, _, again, later = self.run_queue()
        self.assertEqual(again['state'], 'finished', again)
        self.assertEqual((later['main.md']['state'], later['blank.md']['state']), ('reused', 'deferred_failed'), later)
        self.assertEqual(later['main.md']['run_path'], rows['main.md']['run_path'])

    def test_running_unfinished_and_vault_queues_are_left_alone(self):
        key, queue, _, rows = self.run_queue(); made = self.leftovers(queue, rows)
        with batch.worker_lock(queue):
            self.assertEqual(self.measured()['skipped'], {'running': 1})
        with sqlite3.connect(queue / 'queue.sqlite') as db:
            db.execute("UPDATE jobs SET state='cancelled' WHERE id=?", (rows['blank.md']['job_id'],))
        plan = self.measured(); self.assertEqual((plan['skipped'], plan['folders']), ({'unfinished': 1}, 0))
        with self.assertRaisesRegex(ValueError, 'QUEUE_TIDY_MEASURE_FIRST'): self.call('tidy/clean', confirm=True)
        with sqlite3.connect(queue / 'queue.sqlite') as db:
            db.execute("UPDATE jobs SET state='failed' WHERE id=?", (rows['blank.md']['job_id'],))
        self.app.vault_sync = SimpleNamespace(jobs={'j': {'queue_id': key, 'state': 'finished'}})
        self.assertEqual(self.measured()['skipped'], {'vault_job': 1})
        self.app.vault_sync.jobs.clear()
        self.assertEqual(self.measured()['folders'], len(made))
        # A queue that starts between measuring and moving is skipped by the move itself.
        with batch.worker_lock(queue):
            self.call('tidy/clean', confirm=True)
            self.assertEqual(self.call('tidy/status')['result']['moved_folders'], 0)
        self.assertTrue(all(p.exists() for p in made)); self.assertFalse(self.binned.exists())

    def test_stopped_vault_save_queue_is_tidied_because_it_never_runs_again(self):
        from omniforge import vault_sync as vs
        self.registered = self.manager.register(str(self.source), str(vs.staging_root(self.app) / ('p' * 32)), True)
        key, queue, _, rows = self.run_queue(); made = self.leftovers(queue, rows)
        with sqlite3.connect(queue / 'queue.sqlite') as db:  # stopped part-way, as [멈추기] leaves it
            db.execute("UPDATE jobs SET state='waiting' WHERE id=?", (rows['blank.md']['job_id'],))
        plan = self.measured(); self.assertEqual((plan['skipped'], plan['folders']), ({}, len(made)))
        # Still held back while this app run's own vault save owns the queue (it may retry there).
        self.app.vault_sync = SimpleNamespace(jobs={'j': {'queue_id': key, 'state': 'stopped'}})
        self.assertEqual(self.measured()['skipped'], {'vault_job': 1})
        self.app.vault_sync.jobs.clear(); self.measured(); self.call('tidy/clean', confirm=True)
        self.assertEqual(self.call('tidy/status')['result']['moved_folders'], len(made))

    def test_refuses_without_confirm_or_while_work_runs_and_ignores_links(self):
        key, queue, _, rows = self.run_queue(); made = self.leftovers(queue, rows)
        outside = self.root / 'outside'; outside.mkdir(); (outside / 'keep.bin').write_bytes(b'k' * 9000)
        item = queue / 'items' / rows['main.md']['job_id']
        (item / ('chunk-ledger-' + 'b' * 64)).symlink_to(outside)
        (item / 'not-a-ledger').mkdir(); (item / 'not-a-ledger' / 'f').write_bytes(b'n')
        self.assertEqual(self.measured()['folders'], len(made))
        with self.assertRaisesRegex(ValueError, 'QUEUE_TIDY_CONFIRM_REQUIRED'): self.call('tidy/clean')
        with self.assertRaisesRegex(ValueError, 'FIELDS_INVALID'): self.call('tidy/clean', confirm=True, path='/')
        self.app.workers['w'] = {'done': False}
        self.assertTrue(self.call('tidy/status')['work_active'])
        with self.assertRaisesRegex(ValueError, 'QUEUE_TIDY_WORK_ACTIVE'): self.call('tidy/clean', confirm=True)
        self.app.workers.clear(); self.app.vault_sync = SimpleNamespace(jobs={'j': {'queue_id': 'other', 'state': 'converting'}})
        with self.assertRaisesRegex(ValueError, 'QUEUE_TIDY_WORK_ACTIVE'): self.call('tidy/clean', confirm=True)
        self.app.vault_sync.jobs.clear()
        self.call('tidy/clean', confirm=True)
        self.assertEqual(self.call('tidy/status')['result']['moved_folders'], len(made))
        self.assertTrue((outside / 'keep.bin').is_file()); self.assertTrue((item / ('chunk-ledger-' + 'b' * 64)).is_symlink())
        self.assertTrue((item / 'not-a-ledger' / 'f').is_file())

    def test_bin_failure_leaves_one_folder_and_says_where(self):
        _, queue, _, rows = self.run_queue(); made = self.leftovers(queue, rows)
        self.app._trash_runner = lambda argv, **kwargs: SimpleNamespace(returncode=1)
        self.measured(); self.call('tidy/clean', confirm=True)
        result = self.call('tidy/status')['result']
        self.assertEqual((result['in_bin'], result['moved_folders'], result['deletes_anything']), (False, len(made), False))
        holder = Path(result['folder'])
        self.assertEqual(holder.parent, self.state / 'queue-tidy'); self.assertTrue((holder / 'moved.json').is_file())
        self.assertTrue((holder / queue.name / 'items' / rows['main.md']['job_id'] / LEDGER / 'ranges' / 'part.bin').is_file())
        # Nothing left to move: the second pass says so and makes no empty folder.
        self.assertEqual(self.measured()['folders'], 0)
        self.assertEqual(len(list((self.state / 'queue-tidy').iterdir())), 1)

    def work_folders(self, queue, rows):
        """Scratch folders a PDF conversion leaves inside a run; nothing reads them once the run ended."""
        made = []
        for row in rows.values():
            for run in sorted((queue / 'items' / row['job_id']).glob('run-*')):
                for name in tidy.WORK:
                    (run / name / 'run-001').mkdir(parents=True); (run / name / 'run-001' / 'page.bin').write_bytes(b'w' * 5000)
                    made.append(run / name)
        return made

    def auto(self, key):
        self.assertEqual(tidy.auto(self.app, key), {'skipped': 'not_served'})  # an app nobody served never tidies
        self.app.queue_tidy_auto = True
        try: value = tidy.auto(self.app, key)
        finally: del self.app.queue_tidy_auto
        return value, self.call('tidy/status')['auto']

    def test_auto_tidy_after_a_finished_queue_keeps_failed_ledgers_and_results(self):
        key, queue, result, rows = self.run_queue()
        self.assertEqual((rows['main.md']['state'], rows['blank.md']['state']), ('completed', 'failed'), rows)
        made = self.leftovers(queue, rows) + self.work_folders(queue, rows); before = self.kept_auto(queue)
        failed_ledger = queue / 'items' / rows['blank.md']['job_id'] / LEDGER
        value, shown = self.auto(key)
        self.assertEqual((value['moved_folders'], value['failed'], value['in_bin'], value['folder']),
                         (len(made) - 1, 0, True, None), value)
        self.assertEqual((shown['enabled'], shown['last']), (True, value))
        # The failed document keeps its page-range work: a later retry of that document may pick it up.
        self.assertTrue((failed_ledger / 'ranges' / 'part.bin').is_file())
        self.assertFalse((queue / 'items' / rows['main.md']['job_id'] / LEDGER).exists())
        self.assertEqual(self.kept_auto(queue), before)
        for path in made:
            if path != failed_ledger:
                self.assertFalse(path.exists() and any(path.iterdir()), path)
        # The manual pass still finds the ledger the automatic one left.
        plan = self.measured(); self.assertEqual((plan['folders'], plan['bytes']['ledger'] > 0), (1, True), plan)
        _, _, again, later = self.run_queue()
        self.assertEqual((later['main.md']['state'], later['blank.md']['state']), ('reused', 'deferred_failed'), later)
        self.assertEqual(later['main.md']['run_path'], rows['main.md']['run_path'])

    def kept_auto(self, queue):
        skip = ('tmp', 'staging', LEDGER, *tidy.WORK)
        return {p.relative_to(queue).as_posix(): p.read_bytes() for p in sorted(queue.rglob('*'))
                if p.is_file() and p.name != 'worker.lock' and not any(part in skip for part in p.relative_to(queue).parts)}

    def test_auto_tidy_skips_when_off_running_unfinished_or_a_vault_save_is_not_done(self):
        key, queue, _, rows = self.run_queue(); made = self.leftovers(queue, rows)
        self.assertEqual(self.call('tidy/auto', enabled=False)['auto']['enabled'], False)
        self.assertEqual(self.auto(key)[0], {'skipped': 'off'})
        self.assertEqual(self.call('tidy/auto', enabled=True)['auto']['enabled'], True)
        with self.assertRaisesRegex(ValueError, 'QUEUE_TIDY_AUTO_INVALID'): self.call('tidy/auto', enabled='yes')
        with batch.worker_lock(queue):
            self.assertEqual(self.auto(key)[0], {'skipped': 'running'})
        self.assertEqual(self.auto('0' * 32)[0], {'skipped': 'unknown'})
        self.app.vault_sync = SimpleNamespace(jobs={'j': {'queue_id': key, 'state': 'stopped'}})
        self.assertEqual(self.auto(key)[0], {'skipped': 'vault_job'})
        self.app.vault_sync.jobs['j']['state'] = 'publishing'
        self.assertEqual(self.auto(key)[0], {'skipped': 'vault_job'})
        self.app.vault_sync.jobs.clear()
        with sqlite3.connect(queue / 'queue.sqlite') as db:
            db.execute("UPDATE jobs SET state='cancelled' WHERE id=?", (rows['blank.md']['job_id'],))
        self.assertEqual(self.auto(key)[0], {'skipped': 'unfinished'})
        self.assertTrue(all(p.exists() and any(p.iterdir()) for p in made)); self.assertFalse(self.binned.exists())
        # A finished vault save's queue is tidied by the call the save itself makes.
        with sqlite3.connect(queue / 'queue.sqlite') as db:
            db.execute("UPDATE jobs SET state='failed' WHERE id=?", (rows['blank.md']['job_id'],))
        self.app.vault_sync = SimpleNamespace(jobs={'j': {'queue_id': key, 'state': 'finished'}})
        self.assertEqual(self.auto(key)[0]['moved_folders'], len(made) - 1)

    def test_auto_tidy_failure_is_reported_and_never_raises(self):
        key, queue, _, rows = self.run_queue(); made = self.leftovers(queue, rows)
        self.app._trash_runner = lambda argv, **kwargs: SimpleNamespace(returncode=1)
        value, shown = self.auto(key)
        self.assertEqual((value['in_bin'], value['moved_folders']), (False, len(made) - 1))
        self.assertEqual(Path(value['folder']).parent, self.state / 'queue-tidy')
        with patch('omniforge.queue_tidy._move', side_effect=OSError('boom')):
            self.assertEqual(self.auto(key)[0], {'error': 'QUEUE_TIDY_FAILED'})
        # A manual pass that is measuring or moving owns the folders; the automatic one stays out.
        tidy._tidy(self.app).state = 'cleaning'
        self.assertEqual(self.auto(key)[0], {'skipped': 'busy'})

    def test_manual_pass_also_moves_run_scratch_folders(self):
        key, queue, _, rows = self.run_queue()
        made = self.leftovers(queue, rows) + self.work_folders(queue, rows); before = self.kept_auto(queue)
        plan = self.measured(); self.assertEqual((plan['folders'], plan['bytes']['work'] > 0), (len(made), True), plan)
        self.call('tidy/clean', confirm=True)
        self.assertEqual(self.call('tidy/status')['result']['moved_folders'], len(made))
        self.assertEqual(self.kept_auto(queue), before)
        _, _, again, later = self.run_queue()
        self.assertEqual((later['main.md']['state'], later['blank.md']['state']), ('reused', 'deferred_failed'), later)

    def test_a_finished_worker_and_a_finished_vault_save_start_the_automatic_pass(self):
        import threading
        from omniforge import web, vault_sync
        invocation = self.root / 'invocation'; invocation.mkdir()
        process = SimpleNamespace(poll=lambda: 0, wait=lambda: 0)
        fake = SimpleNamespace(lock=threading.Lock())
        for action, expected in (('library', [(fake, 'k')]), ('export', []), (None, [])):
            record = {'process': process, 'done': False, 'cancel': False, 'exit': None,
                      'invocation': invocation / str(action), **({'action': action} if action else {})}
            record['invocation'].mkdir()
            with patch('omniforge.queue_tidy.auto_later') as later:
                web.Application.supervise(fake, 'k', self.root, record)
            self.assertEqual(([c.args for c in later.call_args_list], record['done']), (expected, True))
        # The save calls it only after everything was saved (state 'finished'), with its own queue.
        source = Path(vault_sync.__file__).read_text()
        self.assertIn("            if job['state'] == 'finished':\n", source)
        self.assertEqual(source.count("queue_tidy.auto_later(self.app, job['queue_id'])"), 1)

    def record(self, name, *, preview=True, structure=True):
        """A 구조 정리 record as checks made before only notes were copied left it."""
        folder = self.state / 'note-operations' / (name * 32); (folder / 'sources' / 'img').mkdir(parents=True)
        if structure: (folder / 'control.sqlite').write_bytes(b'db')
        if preview: (folder / 'preview.json').write_text('{}')
        (folder / 'worker.lock').touch(); (folder / 'scan.sqlite').write_bytes(b'scan')
        (folder / 'sources' / 'a.md').write_text('# note\n'); (folder / 'sources' / 'img' / 'B.MARKDOWN').write_text('# note\n')
        (folder / 'sources' / 'img' / 'p.png').write_bytes(b'p' * 9000); (folder / 'sources' / 'data.xlsx').write_bytes(b'x' * 9000)
        return folder

    def files(self, folder):
        return {p.relative_to(folder).as_posix() for p in folder.rglob('*') if p.is_file()}

    def test_copied_images_of_finished_and_stopped_structure_checks_move_and_the_notes_stay(self):
        import fcntl
        done, stopped, other, busy = (self.record('a'), self.record('b', preview=False),
                                      self.record('c', structure=False), self.record('d'))
        outside = self.root / 'outside'; outside.mkdir(); (outside / 'keep.png').write_bytes(b'k' * 9000)
        (done / 'sources' / 'link').symlink_to(outside)
        everything = self.files(done)
        lease = os.open(busy / 'worker.lock', os.O_RDWR)
        try:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)  # a check or an apply is running on it
            plan = self.measured()
            self.assertEqual((plan['folders'], plan['records'], plan['queues'], plan['skipped']), (2, 2, 0, {'running': 1}), plan)
            self.assertEqual(plan['total_bytes'], plan['bytes']['structure']); self.assertGreater(plan['bytes']['structure'], 0)
            partial = self.files(stopped)
            self.assertEqual(self.files(done), everything)  # measuring moves nothing
            self.call('tidy/clean', confirm=True)
        finally:
            os.close(lease)
        result = self.call('tidy/status')['result']
        self.assertEqual((result['moved_folders'], result['failed'], result['in_bin'], result['moved_bytes']),
                         (2, 0, True, plan['total_bytes']), result)
        moved = {'sources/img/p.png', 'sources/data.xlsx'}
        self.assertEqual(self.files(done), everything - moved)  # both notes, the databases and the preview stay
        # A check that stopped part way never reads those copies again either: it reads them where they lie.
        self.assertEqual(self.files(stopped), partial - moved)
        self.assertTrue((outside / 'keep.png').is_file()); self.assertTrue((done / 'sources' / 'link').is_symlink())
        holder, = self.binned.iterdir()
        self.assertEqual(self.files(holder), {'moved.json'} | {'note-operations/' + f.name + '/' + m for f in (done, stopped) for m in moved})
        # A record of another kind and the one that was running keep everything.
        for folder in (other, busy):
            self.assertTrue((folder / 'sources' / 'img' / 'p.png').is_file() and (folder / 'sources' / 'data.xlsx').is_file())
        # Once free, the record that was running is found by the next pass.
        self.assertEqual(self.measured()['records'], 1)

    def test_structure_copies_move_by_themselves_when_a_worker_ends_and_once_at_start(self):
        import fcntl
        first, second, busy = self.record('a'), self.record('b', preview=False), self.record('d')
        moved = {'sources/img/p.png', 'sources/data.xlsx'}; everything = self.files(first)
        self.assertEqual(tidy.auto_records(self.app, [first]), {'skipped': 'not_served'})  # an app nobody served
        self.app.queue_tidy_auto = True
        try:
            self.call('tidy/auto', enabled=False)
            self.assertEqual(tidy.auto_records(self.app), {'skipped': 'off'}); self.assertEqual(self.files(first), everything)
            self.call('tidy/auto', enabled=True)
            # The record a worker just left: only that one.
            value = tidy.auto_records(self.app, [first])
            self.assertEqual((value['what'], value['moved_folders'], value['failed'], value['in_bin']), ('structure', 1, 0, True), value)
            self.assertEqual(self.files(first), everything - moved); self.assertTrue((second / 'sources' / 'data.xlsx').is_file())
            shown = self.call('tidy/status')
            self.assertEqual(shown['auto']['last'], value); self.assertEqual(shown['sent_bytes'], value['moved_bytes'])
            # A folder that is not a record of this app is never touched.
            stray = self.root / 'stray'; (stray / 'sources').mkdir(parents=True); (stray / 'sources' / 'p.png').write_bytes(b'p')
            self.assertEqual(tidy.auto_records(self.app, [stray])['moved_folders'], 0); self.assertTrue((stray / 'sources' / 'p.png').is_file())
            # At start: every resting record; the one with a running worker keeps everything.
            lease = os.open(busy / 'worker.lock', os.O_RDWR)
            try:
                fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
                again = tidy.auto_records(self.app)
            finally:
                os.close(lease)
            self.assertEqual((again['moved_folders'], again['failed'], again['in_bin']), (1, 0, True), again)
            self.assertFalse((second / 'sources' / 'data.xlsx').exists()); self.assertTrue((second / 'sources' / 'a.md').is_file())
            self.assertTrue((busy / 'sources' / 'img' / 'p.png').is_file())
            # The running total survives a restart of the app and starts again when the bin was emptied.
            total = value['moved_bytes'] + again['moved_bytes']
            del self.app._queue_tidy
            self.assertEqual(self.call('tidy/status')['sent_bytes'], total)
            # A pass that found nothing leaves the last report as it was.
            self.app._queue_tidy.auto = 'kept'
            self.assertEqual(tidy.auto_records(self.app, [first])['moved_folders'], 0); self.assertEqual(self.app._queue_tidy.auto, 'kept')
            self.assertEqual(self.call('tidy/emptied')['sent_bytes'], 0)
            self.assertEqual(tidy.sent_bytes(self.app), 0)
        finally:
            del self.app.queue_tidy_auto

    def test_a_structure_worker_hands_its_record_to_the_automatic_pass_when_it_ends(self):
        from omniforge import structure_jobs
        source = Path(structure_jobs.__file__).read_text()
        self.assertRegex(source, r"finally:\n  if lock is not None:os\.close\(lock\)\n  note_lock\.release\(app\)\n[^\n]*\n  try:\n   from \. import queue_tidy\n   queue_tidy\.auto_records_later\(app,\[folder\]\)")
        web = (Path(tidy.__file__).parent / 'web.py').read_text()
        self.assertIn('queue_tidy.auto_records_later(app)', web); self.assertIn('app.markdown_batch.tidy_later()', web)

    def test_source_never_removes_files_itself(self):
        source = (Path(tidy.__file__)).read_text()
        for bad in ('rmtree', 'unlink(', 'os.remove', 'shutil'):
            self.assertNotIn(bad, source)
        self.assertEqual(source.count('.rmdir()'), 1)  # only the empty folder a pass made for itself


if __name__ == '__main__':
    unittest.main()
