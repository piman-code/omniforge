"""A quit that waits for requests still inside their handlers (2026-11-10): the wait names the
requests, gives up without blocking new work, logs a slow wait that still finished, and the refusal
reaches the client as a reply.
Synthetic app objects only; no server, files or native app."""
from contextlib import redirect_stderr
import importlib.util
import io
import json
from pathlib import Path
import threading
import unittest
from unittest.mock import patch

from omniforge import lifecycle, native_session, problems, web

SOURCE = Path(web.__file__).resolve()


def clean_status(**extra):
    return {'queue_errors': [], 'worker_state_unknown': False, 'worker_active': False} | extra


class InflightQuitTests(unittest.TestCase):
    def app(self):
        app = type('App', (), {})()
        app.lock, app.workers, app.closing, app.native_owner = threading.RLock(), {}, False, 'a' * 32
        app.stop_owned_work = lambda: None
        lifecycle.initialize(app)
        return app

    def test_admit_and_release_name_the_requests_inside_their_handlers(self):
        app = self.app()
        lifecycle.admit(app, '/api/workspace/tools'); lifecycle.admit(app, '/api/workspace/tools'); lifecycle.admit(app, '/api/vault-sync/open')
        self.assertEqual((app.lifecycle_inflight, app.lifecycle_inflight_paths), (3, {'/api/workspace/tools': 2, '/api/vault-sync/open': 1}))
        lifecycle.release(app, '/api/workspace/tools'); lifecycle.release(app, '/api/vault-sync/open')
        self.assertEqual((app.lifecycle_inflight, app.lifecycle_inflight_paths), (1, {'/api/workspace/tools': 1}))
        lifecycle.release(app, '/api/workspace/tools')
        self.assertEqual((app.lifecycle_inflight, app.lifecycle_inflight_paths), (0, {}))

    def test_timed_out_wait_names_the_request_and_unblocks_new_work(self):
        app = self.app()
        lifecycle.admit(app, '/api/vault-sync/open')  # never released: a handler that outlives the quit wait
        with patch.object(lifecycle, 'INFLIGHT_WAIT_SECONDS', 0.3), patch.object(native_session, 'status', side_effect=lambda a: clean_status()):
            value = lifecycle.prepare_quit(app, {'nonce': app.native_owner})
            self.assertEqual((value['shutdown_state'], value['new_work_blocked']), ('saving', True), 'while waiting, new work is refused')
            with self.assertRaisesRegex(problems.Problem, '503'):
                lifecycle.admit(app, '/api/markdown-batch/preview')
            app.lifecycle_thread.join(5)
            value = lifecycle.prepare_quit(app, {'nonce': app.native_owner})
        self.assertEqual((value['shutdown_state'], value['shutdown_error']), ('blocked', 'REQUEST_SHUTDOWN_NOT_CONFIRMED'))
        self.assertEqual(value['shutdown_error_detail'], {'inflight': ['/api/vault-sync/open'], 'waited_seconds': 0.3}, 'the stuck request is named')
        self.assertFalse(value['new_work_blocked'], 'nothing was stopped, so the app keeps taking work')
        self.assertFalse(app.closing)
        lifecycle.admit(app, '/api/markdown-batch/preview')  # accepted again
        self.assertEqual(app.lifecycle_inflight_paths, {'/api/vault-sync/open': 1, '/api/markdown-batch/preview': 1})
        # The user quits again: the retry starts a new wait from the same blocked state.
        with patch.object(lifecycle, 'INFLIGHT_WAIT_SECONDS', 0.3), patch.object(native_session, 'status', side_effect=lambda a: clean_status()):
            value = lifecycle.prepare_quit(app, {'nonce': app.native_owner, 'retry': True})
            self.assertEqual((value['shutdown_state'], value['new_work_blocked'], value['shutdown_error_detail']), ('saving', True, None))
            app.lifecycle_thread.join(5)
        self.assertEqual(app.lifecycle_state, 'blocked'); self.assertFalse(app.closing)

    def test_slow_but_finished_wait_names_the_requests_in_the_log(self):
        # The wait ends inside the limit, so the quit goes on; a wait past the slow mark is still logged with what was in flight.
        app = self.app()
        lifecycle.admit(app, '/api/vault-sync/open'); lifecycle.admit(app, '/api/workspace/tools')
        lifecycle.release(app, '/api/workspace/tools')  # finished before the quit: not in the log
        timer = threading.Timer(0.5, lifecycle.release, (app, '/api/vault-sync/open')); timer.start()
        err = io.StringIO()
        with patch.object(lifecycle, 'INFLIGHT_WAIT_SECONDS', 5), patch.object(lifecycle, 'INFLIGHT_SLOW_SECONDS', 0.2), \
                patch.object(native_session, 'status', side_effect=lambda a: clean_status()), redirect_stderr(err):
            lifecycle.prepare_quit(app, {'nonce': app.native_owner})
            app.lifecycle_thread.join(5)
            value = lifecycle.prepare_quit(app, {'nonce': app.native_owner})
        timer.join(1)
        self.assertEqual((value['shutdown_state'], value['shutdown_error'], value['shutdown_error_detail']), ('ready', None, None))
        lines = [json.loads(l) for l in err.getvalue().splitlines() if l.startswith('{')]
        self.assertEqual([l['event'] for l in lines], ['quit-preparation-slow'])
        self.assertEqual(list(lines[0]['inflight_last_seen_seconds']), ['/api/vault-sync/open'])
        self.assertGreaterEqual(lines[0]['waited_seconds'], 0.5)

    def test_short_wait_logs_nothing(self):
        app = self.app()
        err = io.StringIO()
        with patch.object(native_session, 'status', side_effect=lambda a: clean_status()), redirect_stderr(err):
            lifecycle.prepare_quit(app, {'nonce': app.native_owner}); app.lifecycle_thread.join(5)
            value = lifecycle.prepare_quit(app, {'nonce': app.native_owner})
        self.assertEqual((value['shutdown_state'], err.getvalue()), ('ready', ''))

    def test_problem_is_one_class_for_the_main_copy_of_web_and_the_imported_module(self):
        # run_omniforge.py runs web.py as __main__ with runpy; lifecycle imports omniforge.web separately.
        # A second load of the same file inside the package (relative imports still resolve), as runpy's __main__ copy is.
        spec = importlib.util.spec_from_file_location('omniforge.web_main_copy', SOURCE)
        module = importlib.util.module_from_spec(spec)
        with patch.dict('sys.modules', {'omniforge.web_main_copy': module}):
            spec.loader.exec_module(module)
        self.assertIsNot(module, web)
        self.assertIs(module.Problem, web.Problem)
        self.assertIs(web.Problem, problems.Problem)
        try:
            lifecycle_raise = problems.Problem(503, 'SERVER_STOPPING')
            raise lifecycle_raise
        except module.Problem as caught:  # the __main__ handler's except clause
            self.assertEqual((caught.status, caught.code), (503, 'SERVER_STOPPING'))


if __name__ == '__main__':
    unittest.main()
