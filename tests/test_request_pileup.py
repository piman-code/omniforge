"""Polled reads must not pile up: shared slow reads, a bounded request pool, a status
answer that stays quick, and a TERM that ends the server. Synthetic state only."""
from contextlib import contextmanager
import http.client
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from omniforge import convenience as c, job_overview as overview, native_session, restore_insight, single_flight, web


def busy(seconds):
    """CPU work that holds the interpreter like a real scan (not a sleep)."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        sum(range(2000))


@contextmanager
def served():
    from omniforge import convert as core
    root = Path(tempfile.mkdtemp(prefix='omniforge-pileup-')).resolve(); (root / '.local-runs').mkdir()
    with patch.object(core, 'PROJECT', root):
        app = web.Application(root / '.local-runs' / 'web')
        server = web.Server(('127.0.0.1', 0), app)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        try:
            yield app, server
        finally:
            server.shutdown(); server.server_close(); app.close()


def request(server, path, body=None, timeout=30, token=None):
    port = server.server_port
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=timeout)
    try:
        headers = {'Host': f'127.0.0.1:{port}'}
        if body is None:
            connection.request('GET', path, headers=headers)
        else:
            connection.request('POST', path, json.dumps(body).encode(),
                               {**headers, 'Content-Type': 'application/json', 'X-Omniforge-Token': token or server.app.token})
        response = connection.getresponse()
        return response.status, json.loads(response.read() or b'null')
    finally:
        connection.close()


class CoalescedTests(unittest.TestCase):
    def test_overlapping_callers_share_fresh_runs(self):
        runs, starts = [], []
        def compute():
            starts.append(time.monotonic()); runs.append(1); time.sleep(.2); return starts[-1]
        shared = single_flight.Coalesced()
        arrived, answers = {}, {}
        def call(i):
            arrived[i] = time.monotonic(); answers[i] = shared.run(compute, 10)
        threads = [threading.Thread(target=call, args=(i,)) for i in range(20)]
        for t in threads: t.start(); time.sleep(.002)
        for t in threads: t.join()
        # Twenty overlapping requests: one run in progress plus one shared run after it.
        self.assertLessEqual(len(runs), 2)
        for i in answers:  # never an answer computed before the request arrived
            self.assertGreaterEqual(answers[i], arrived[i] - .001)

    def test_error_reaches_waiters_and_wait_is_bounded(self):
        shared = single_flight.Coalesced()
        def fail(): time.sleep(.1); raise ValueError('BROKEN')
        with self.assertRaises(ValueError): shared.run(fail, 5)
        gate = threading.Event()
        holder = threading.Thread(target=lambda: shared.run(lambda: gate.wait(5), 5)); holder.start(); time.sleep(.05)
        began = time.monotonic()
        with self.assertRaises(single_flight.Busy): shared.run(lambda: None, .2)
        self.assertLess(time.monotonic() - began, 1)
        gate.set(); holder.join()


class ConvenienceReadTests(unittest.TestCase):
    def test_slow_read_computed_once_for_overlapping_polls(self):
        calls = []
        def slow(app, body):
            calls.append(1); busy(.4); return {'tabs': {}, 'unavailable_sources': [], 'read_only': True}
        app = type('App', (), {'lock': threading.RLock(), 'closing': False})()
        # The polls start together, so a loaded machine cannot spread them past the first read.
        gate = threading.Barrier(12)
        def poll():
            gate.wait(); c.operation(app, 'jobs/resume-summary', {})
        with patch.object(overview, 'resume_summary', slow):
            threads = [threading.Thread(target=poll) for _ in range(12)]
            for t in threads: t.start()
            for t in threads: t.join()
        self.assertLessEqual(len(calls), 2)

    def test_waiting_read_leaves_when_server_stops(self):
        shared, gate = single_flight.Coalesced(), threading.Event()
        holder = threading.Thread(target=lambda: shared.run(lambda: gate.wait(5), 5)); holder.start(); time.sleep(.05)
        stopping = threading.Event(); threading.Timer(.3, stopping.set).start()
        began = time.monotonic()
        with self.assertRaises(single_flight.Stopping): shared.run(lambda: None, 10, stopping.is_set)
        self.assertLess(time.monotonic() - began, 1.5)
        gate.set(); holder.join()

    def test_reads_stop_at_shutdown(self):
        app = type('App', (), {'lock': threading.RLock(), 'closing': True})()
        with self.assertRaisesRegex(ValueError, 'SERVER_STOPPING'): c.operation(app, 'jobs/resume-summary', {})
        app.closing = False
        root = Path(tempfile.mkdtemp(prefix='omniforge-measure-'))
        for i in range(5): (root / f'd{i}').mkdir(); (root / f'd{i}' / 'f').write_bytes(b'x')
        self.assertEqual(restore_insight._measure(root, 100)[1], 5)
        with self.assertRaisesRegex(ValueError, 'SERVER_STOPPING'): restore_insight._measure(root, 100, lambda: True)


class FingerprintTests(unittest.TestCase):
    def test_same_digest_as_full_hash_and_follows_changes(self):
        import hashlib
        root = Path(tempfile.mkdtemp(prefix='omniforge-fingerprint-')).resolve()
        (root / 'omniforge' / 'web_static').mkdir(parents=True)
        (root / 'omniforge' / 'a.py').write_text('a = 1\n'); (root / 'omniforge' / 'web_static' / 'b.js').write_text('b\n')
        (root / 'omniforge' / 'skip.txt').write_text('x'); (root / 'run_omniforge.py').write_text('run\n')
        def full():
            value = hashlib.sha256()
            for p in sorted((root / 'omniforge').rglob('*')):
                if p.is_file() and p.suffix in ('.py', '.js', '.mjs', '.html', '.css'):
                    value.update(p.relative_to(root).as_posix().encode()); value.update(hashlib.sha256(p.read_bytes()).digest())
            return value.hexdigest()
        stack = patch.object(native_session, 'FINGERPRINT_RECHECK', 0); stack.start(); self.addCleanup(stack.stop)
        first = native_session.code_fingerprint(root)
        self.assertEqual(first, (full(), hashlib.sha256(b'run\n').hexdigest()))
        with patch.object(Path, 'read_bytes', side_effect=AssertionError('rehashed unchanged code')):
            self.assertEqual(native_session.code_fingerprint(root), first)
        (root / 'omniforge' / 'a.py').write_text('a = 22\n')
        self.assertNotEqual(native_session.code_fingerprint(root)[0], first[0])
        self.assertEqual(native_session.code_fingerprint(root)[0], full())


class JournalTests(unittest.TestCase):
    def test_root_checks_parse_each_journal_version_once(self):
        from omniforge import library, note_path_transaction as tx
        state = Path(tempfile.mkdtemp(prefix='omniforge-journal-')).resolve(); ops = state / 'note-operations'
        receipt = {'state': 'completed', 'save_mode': 'replace', 'recovery': {'status': 'completed'}}
        for name, source, before, after in (('a' * 32, '/s/notes', [1, 10], [1, 11]), ('b' * 32, '/s/other', [1, 20], [1, 21])):
            folder = ops / name; folder.mkdir(parents=True)
            t = {'source_root': source, 'original_manifest': {'root_identity': before, 'directories': {}, 'files': {f'{i}.md': {} for i in range(500)}},
                 'staged_manifest': {'root_identity': after, 'directories': {}, 'files': {}}}
            (folder / 'transaction.json').write_text(json.dumps(t)); (folder / 'transaction-completed.json').write_text(json.dumps(receipt))
        real, reads = tx.read_json, []
        def counted(folder, name):
            reads.append(name); return real(folder, name)
        with patch.object(tx, 'read_json', counted):
            self.assertEqual(library._note_swaps(state, '/s/notes'), [([1, 10], [1, 11])])
            first = reads.count('transaction.json')
            for _ in range(5): self.assertEqual(library._note_swaps(state, '/s/notes'), [([1, 10], [1, 11])])
            self.assertEqual(reads.count('transaction.json'), first, 'unchanged journals are not parsed again')
            self.assertEqual(reads.count('transaction-completed.json'), 6, 'receipts are read every time')
            # A journal that changes is read again, and a removed field fails as before (record skipped).
            (ops / ('a' * 32) / 'transaction.json').write_text(json.dumps({'source_root': '/s/notes', 'original_manifest': {}, 'staged_manifest': {}}))
            self.assertEqual(library._note_swaps(state, '/s/notes'), [])


    def test_cached_checks_match_a_fresh_read_for_every_journal_shape(self):
        import unicodedata
        from omniforge import library, note_path_transaction as tx
        def swaps(state, root):  # the checks as they read transaction.json before the cache
            pairs, target = [], unicodedata.normalize('NFC', str(root))
            for record in sorted((state / 'note-operations').iterdir()):
                try:
                    t = tx.read_json(record, 'transaction.json')
                    source = unicodedata.normalize('NFC', t['source_root'])
                    if target == source: rel = ''
                    elif target.startswith(source.rstrip('/') + '/'): rel = target[len(source.rstrip('/')) + 1:]
                    else: continue
                    sides = []
                    for manifest in (t['original_manifest'], t['staged_manifest']):
                        if not rel: sides.append(manifest['root_identity']); continue
                        entry = next((v for k, v in manifest['directories'].items() if unicodedata.normalize('NFC', k) == rel), None)
                        sides.append(entry['identity'][:2] if entry else None)
                    if None in sides: continue
                    if tx.receipt(record, 'transaction-completed.json', 'completed') is not None: pairs.append(tuple(sides))
                except (OSError, ValueError, KeyError, TypeError, AttributeError): continue
            return pairs
        def inplace(state, root):
            target = unicodedata.normalize('NFC', str(root)).rstrip('/')
            for record in sorted((state / 'note-operations').iterdir()):
                try:
                    t = tx.read_json(record, 'transaction.json')
                    if t.get('schema') != 'inplace-v1' or tx.receipt(record, 'transaction-completed.json', 'completed') is None: continue
                    source = unicodedata.normalize('NFC', t['source_root']).rstrip('/')
                    if target == source: return True
                    if target.startswith(source + '/') and any(unicodedata.normalize('NFC', e['final']).startswith(target[len(source) + 1:] + '/') for e in t['entries']): return True
                except (OSError, ValueError, KeyError, TypeError, AttributeError): continue
            return False
        good = {'root_identity': [1, 2], 'directories': {'a': {'identity': [1, 3, 9]}, 'e': {}, 'b': {'x': 1}}}
        shapes = [
            {'source_root': '/s', 'original_manifest': good, 'staged_manifest': {**good, 'root_identity': [1, 4]}},
            {'source_root': '/s', 'original_manifest': good},
            {'source_root': '/s', 'original_manifest': [], 'staged_manifest': good},
            {'source_root': '/s', 'original_manifest': {'root_identity': None}, 'staged_manifest': good},
            {'source_root': 5, 'original_manifest': good, 'staged_manifest': good},
            {'source_root': '/s', 'original_manifest': {'root_identity': [1, 2], 'directories': []}, 'staged_manifest': good},
            [1, 2],
            {'schema': 'inplace-v1', 'source_root': '/s', 'entries': [{'final': 'a/n.md'}, {'nofinal': 1}]},
            {'schema': 'inplace-v1', 'source_root': '/s', 'entries': [{'nofinal': 1}, {'final': 'b/n.md'}]},
            {'schema': 'inplace-v1', 'source_root': '/s', 'entries': 7},
            {'schema': 'inplace-v1', 'source_root': '/s/'},
        ]
        receipt = {'state': 'completed', 'save_mode': 'replace', 'recovery': {'status': 'completed'}}
        for index, shape in enumerate(shapes):
            state = Path(tempfile.mkdtemp(prefix='omniforge-journal-shape-')).resolve()
            folder = state / 'note-operations' / ('%032x' % index); folder.mkdir(parents=True)
            (folder / 'transaction.json').write_text(json.dumps(shape)); (folder / 'transaction-completed.json').write_text(json.dumps(receipt))
            for root in ('/s', '/s/a', '/s/b', '/s/e', '/s/x', '/t'):
                for _ in range(2):  # a fresh parse, then the cached summary
                    self.assertEqual([tuple(p) for p in library._note_swaps(state, root)], swaps(state, root), (index, root))
                    self.assertEqual(library._note_inplace(state, root), inplace(state, root), (index, root))


class ServerTests(unittest.TestCase):
    def test_status_answers_within_a_second_during_heavy_reads(self):
        def heavy(app, body):
            busy(3); return {'items': []}
        with served() as (app, server), patch.object(restore_insight, 'usage', heavy):
            readers = [threading.Thread(target=request, args=(server, '/api/convenience/restore/usage', {})) for _ in range(6)]
            for t in readers: t.start()
            time.sleep(.3)
            worst = 0
            for _ in range(5):
                began = time.monotonic()
                status, value = request(server, '/api/native/status', timeout=5)
                worst = max(worst, time.monotonic() - began); time.sleep(.2)
                self.assertEqual(status, 200); self.assertEqual(value['schema'], 'omniforge.native-session.v1')
            for t in readers: t.join()
        self.assertLess(worst, 1.0)

    def test_status_answers_while_a_note_preview_holds_the_workspace_lock(self):
        # An original-apply preview of an 85,000-file vault holds markdown_batch.lock for 40+ s.
        with served() as (app, server):
            app.markdown_batch.threads['synthetic-scan'] = threading.Thread(target=lambda: None)
            held, release = threading.Event(), threading.Event()
            def preview():
                with app.markdown_batch.lock:
                    held.set(); release.wait(10)
            holder = threading.Thread(target=preview); holder.start(); held.wait(2)
            try:
                began = time.monotonic()
                status, value = request(server, '/api/native/status', timeout=5)
                took = time.monotonic() - began
            finally:
                release.set(); holder.join(); app.markdown_batch.threads.pop('synthetic-scan')
        self.assertEqual(status, 200)
        self.assertEqual(value['markdown_batch_workers']['active_count'], 0)
        self.assertLess(took, 1.0)

    def test_status_polls_that_give_up_do_not_pile_up_threads(self):
        """The host polls every second and gives up after two; here a slow status is polled 10x faster."""
        real = native_session._lifecycle_queues
        computed = []
        def slow(app, *rest):
            computed.append(1); busy(.5); return real(app, *rest)
        with served() as (app, server), patch.object(native_session, '_lifecycle_queues', slow):
            before, peak = threading.active_count(), 0
            end = time.monotonic() + 4
            while time.monotonic() < end:
                try: request(server, '/api/native/status', timeout=.2)
                except OSError: pass
                peak = max(peak, threading.active_count() - before)
                time.sleep(.1)
            # About 27 abandoned polls: without sharing each one kept a thread scanning (27+ threads).
            self.assertLess(peak, 12)
            self.assertLessEqual(len(computed), 10)

    def test_request_threads_are_capped(self):
        release = threading.Event()
        def stuck(app, body):
            release.wait(10); return {'items': []}
        with patch.object(web, 'MAX_REQUEST_THREADS', 4), served() as (app, server), \
                patch.object(overview, 'search', stuck), patch.object(c, 'READ_LIMIT', 8):
            results = []
            def ask(i):
                results.append(request(server, '/api/convenience/jobs/search', {'limit': i + 1}, timeout=10)[0])
            threads = [threading.Thread(target=ask, args=(i,)) for i in range(4)]
            for t in threads: t.start()
            time.sleep(.5)
            began = time.monotonic()
            status, value = request(server, '/api/native/status', timeout=5)
            self.assertEqual((status, value), (503, {'error': 'SERVER_BUSY'}))
            self.assertLess(time.monotonic() - began, 1)
            release.set()
            for t in threads: t.join()
            self.assertEqual(results, [200] * 4); time.sleep(.3)
            self.assertEqual(request(server, '/api/native/status')[0], 200)


SERVER = r'''
import sys, os, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from omniforge import convert as core, restore_insight, web
root = Path(sys.argv[2]); core.PROJECT = root
def usage(app, body):  # a read that would run for a minute, checking the stop flag like _measure does
    end = time.monotonic() + 60
    while time.monotonic() < end:
        if app.closing: raise ValueError('CONVENIENCE_SERVER_STOPPING')
        sum(range(5000))
    return {}
restore_insight.usage = usage
_init = web.Application.__init__
def init(self, *a, **k):
    _init(self, *a, **k); (root / 'token').write_text(self.token)
web.Application.__init__ = init
sys.argv = ['omniforge', '--port', '0', '--state-root', str(root / '.local-runs' / 'web')]
web.main()
'''


class TerminateTests(unittest.TestCase):
    def test_term_ends_server_while_reads_run(self):
        root = Path(tempfile.mkdtemp(prefix='omniforge-term-')).resolve(); (root / '.local-runs').mkdir()
        script = root / 'serve.py'; script.write_text(SERVER)
        source = str(Path(web.__file__).resolve().parents[1])
        process = subprocess.Popen([sys.executable, '-I', '-B', str(script), source, str(root)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            port = json.loads(process.stdout.readline())['url'].rsplit(':', 1)[1]
            token = (root / 'token').read_text()
            def read():
                try:
                    connection = http.client.HTTPConnection('127.0.0.1', int(port), timeout=90)
                    connection.request('POST', '/api/convenience/restore/usage', b'{}', {'Host': f'127.0.0.1:{port}', 'Content-Type': 'application/json', 'X-Omniforge-Token': token})
                    connection.getresponse().read()
                except OSError:
                    pass
            for _ in range(4): threading.Thread(target=read, daemon=True).start()
            time.sleep(1)
            began = time.monotonic()
            process.send_signal(signal.SIGTERM)
            process.wait(timeout=15)
            self.assertLess(time.monotonic() - began, 10)
            self.assertEqual(process.returncode, 0, process.stderr.read())
        finally:
            if process.poll() is None:
                process.kill(); process.wait()


if __name__ == '__main__':
    unittest.main()
