"""A library worker exports each note in a short-lived process, with unchanged results.

Synthetic text only. The export, its receipt and published bytes must equal a direct call;
only the process that holds the parse and package memory changes.
"""
import errno
import hashlib
import json
import multiprocessing
import os
import tempfile
import time
import unittest
import uuid
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from omniforge import convert as core, library, library_export, library_failure
from omniforge import library_publish_isolation as isolation
from omniforge.library_limits import file_deadline

SOURCE = Path(__file__).resolve().parents[1] / 'src'


def raise_code(connection, request):
    connection.send(('error', 'ValueError', 'LIBRARY_OUTPUT_CHANGED', None)); connection.close()


def raise_storage(connection, request):
    connection.send(('error', 'OSError', 'OSError', errno.ENOSPC)); connection.close()


def exit_silently(connection, request):
    os._exit(3)


def never_answer(connection, request):
    time.sleep(60)


def echo(connection, request):
    connection.send(('completed', {'pid': os.getpid(), 'args': [str(a) for a in request['args']], 'kwargs': request['kwargs']}))
    connection.close()


def _signalled(request):
    import signal
    os.kill(os.getpid(), signal.SIGUSR2)  # what the memory monitor sends to a document over its budget
    time.sleep(30)


def killed_by_monitor_signal(connection, request):
    import signal
    os.kill(os.getpid(), signal.SIGUSR2)  # before any handler exists: the default action ends the process
    time.sleep(30)


def over_budget(connection, request):
    isolation._export_child(connection, request, run=_signalled)


def quick(connection, request):
    isolation._export_child(connection, request, run=lambda request: {'ok': request['kwargs']})


def tree(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(Path(root).rglob('*')) if p.is_file() and '보존작업' not in p.parts}


class PublishIsolationTests(unittest.TestCase):
    def test_worker_entry_scopes_the_isolation_to_the_run(self):
        seen = []
        original = library_export.export_document
        binding = {'config': {'catalog_schema': library.CATALOG_SCHEMA}, 'failure_policy': library_failure.POLICY}
        def run(*a, **k):
            seen.append(getattr(library_export.export_document, '_isolated_export_owner_pid', None))
            return {}
        with patch.object(library, 'load_binding', return_value=binding), \
                patch('omniforge.library_limits.memory_budget', return_value=nullcontext()), \
                patch('omniforge.mp_tempdir.private_multiprocessing_dir'), \
                patch('omniforge.library_parallel.run', side_effect=run):
            library.run_queue('/unused')
        self.assertEqual(seen, [os.getpid()])
        self.assertIs(library_export.export_document, original)

    def test_restored_after_a_failed_run_and_never_nested(self):
        original = library_export.export_document
        with self.assertRaisesRegex(RuntimeError, 'boom'):
            with isolation.isolated_export():
                with self.assertRaisesRegex(RuntimeError, 'LIBRARY_PUBLISH_ISOLATION_ALREADY_ACTIVE'):
                    with isolation.isolated_export(): pass
                raise RuntimeError('boom')
        self.assertIs(library_export.export_document, original)

    def test_arguments_and_receipt_cross_the_process_boundary(self):
        export = isolation._isolated(None, target=echo)
        result = export(Path('/run'), Path('/out'), library_id='a' * 32, note_names={'a.md': 'a'})
        self.assertNotEqual(result['pid'], os.getpid())
        self.assertEqual(result['args'], ['/run', '/out'])
        self.assertEqual(result['kwargs'], {'library_id': 'a' * 32, 'note_names': {'a.md': 'a'}})
        self.assertEqual(multiprocessing.active_children(), [])

    def test_export_process_is_a_registered_document_and_fails_alone_over_budget(self):
        """2026-11-13: an unregistered export over the budget stopped the whole queue instead of one document."""
        from omniforge import library_limits as limits
        seen = []
        with patch.object(limits, 'register_document', lambda pid, budget: seen.append(('add', pid, budget))), \
                patch.object(limits, 'unregister_document', lambda pid: seen.append(('remove', pid))):
            self.assertEqual(isolation._isolated(None, target=quick)(a=1), {'ok': {'a': 1}})
            self.assertEqual([s[0] for s in seen], ['add', 'remove'])
            self.assertEqual((seen[0][1], seen[0][2]), (seen[1][1], limits.DOCUMENT_RSS_BUDGET_BYTES))
            started = time.monotonic()
            with self.assertRaises(limits.MemoryBudgetExceeded) as caught:
                isolation._isolated(None, target=over_budget)()
            self.assertEqual(str(caught.exception), 'DOCUMENT_MEMORY_BUDGET_EXCEEDED')  # a document failure, not PROCESS_/LIBRARY_
            self.assertLess(time.monotonic() - started, 15)
            self.assertEqual([s[0] for s in seen], ['add', 'remove', 'add', 'remove'], 'released after a failure too')
            # Signalled before the export could install its handler: still that document's failure.
            with self.assertRaises(limits.MemoryBudgetExceeded) as caught:
                isolation._isolated(None, target=killed_by_monitor_signal)()
            self.assertEqual(str(caught.exception), 'DOCUMENT_MEMORY_BUDGET_EXCEEDED')
        self.assertEqual(multiprocessing.active_children(), [])

    def test_child_errors_keep_their_code_and_errno(self):
        with self.assertRaises(RuntimeError) as code:
            isolation._isolated(None, target=raise_code)()
        self.assertEqual(str(code.exception), 'LIBRARY_OUTPUT_CHANGED')
        with self.assertRaises(OSError) as storage:
            isolation._isolated(None, target=raise_storage)()
        self.assertEqual(storage.exception.errno, errno.ENOSPC)
        with self.assertRaisesRegex(RuntimeError, 'PROCESS_LIBRARY_PUBLISH_EXIT'):
            isolation._isolated(None, target=exit_silently)()
        self.assertEqual(multiprocessing.active_children(), [])

    def test_real_export_error_code_survives(self):
        with isolation.isolated_export():
            with self.assertRaises(RuntimeError) as invalid:
                library_export.export_document(Path('/missing'), Path('/missing-out'), library_id='not-an-id',
                                               document_id='b' * 32, relative_path='a.txt')
        self.assertEqual(str(invalid.exception), 'LIBRARY_ID_INVALID')

    def test_file_deadline_stops_the_waiting_worker_and_the_child(self):
        started = time.monotonic()
        with self.assertRaisesRegex(TimeoutError, 'LIBRARY_FILE_TIMEOUT'):
            with file_deadline(1):
                isolation._isolated(None, target=never_answer)()
        self.assertLess(time.monotonic() - started, 15)
        self.assertEqual(multiprocessing.active_children(), [])

    def test_pinned_conversion_profile_file_is_untouched(self):
        self.assertNotIn('library_publish_isolation', (SOURCE / 'omniforge/library_parallel.py').read_text())

    @patch('omniforge.library.MIN_FREE', 1024 * 1024)
    def test_real_queue_publishes_the_same_bytes_from_another_process(self):
        base = core.PROJECT / '.local-runs'; base.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='publish-isolation-test-', dir=base) as temp:
            root = Path(temp).resolve(); source = root / 'source'; source.mkdir()
            (source / 'plain.txt').write_text('synthetic text\nsecond line\n')
            (source / 'note.md').write_text('# Synthetic note\n\nbody\n')
            manager = library.Libraries(root / 'state')
            registered = manager.register(str(source), str(root / 'output'), True)
            scan = manager.scan(registered['id'])
            queue = manager.create_queue(registered['id'], scan['generation'], root / 'state/queues', uuid.uuid4().hex, order='engine')
            # In this process the package collector must never run: the export is elsewhere.
            with patch('omniforge.bundles.collect', side_effect=AssertionError('EXPORT_RAN_IN_WORKER')):
                result = library.run_queue(queue, timeout=60)
            self.assertEqual(result['state'], 'finished', result)
            self.assertEqual(result['counts'], {'completed': 2}, result)
            binding = library.load_binding(queue)
            with library.database(queue / 'queue.sqlite') as db:
                rows = [dict(r) for r in db.execute('SELECT * FROM library_items ORDER BY job_id')]
                names = library_export.queue_note_names(queue, db, binding)
            direct = root / 'direct'
            for row in rows:
                library_export.export_document(Path(row['run_path']), direct, library_id=binding['library_id'],
                    document_id=row['document_id'], relative_path=row['relative_path'], generation=binding['generation'],
                    source_sha256=row['source_hash'], source_owner=None, naming=binding.get('naming', 'legacy'),
                    naming_date=binding.get('naming_date'),
                    collision_suffix=binding.get('naming_collisions', {}).get(row['document_id'], ''),
                    output_layout=binding.get('output_layout', 'notes'), note_names=names)
            published = tree(root / 'output')
            self.assertTrue(published)
            self.assertEqual(published, tree(direct))
            self.assertEqual(multiprocessing.active_children(), [])


if __name__ == '__main__':
    unittest.main()
