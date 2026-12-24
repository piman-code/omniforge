"""The engine update screen's API over real HTTP: look, check, install, go back, and every refusal.

No network: the registry is the synthetic one from test_engine_updates. No installed app: the place the engines
go to and the runtimes they run with are handed to the jobs object, as the installed app's engine scope would.
"""
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest.mock import patch

from omniforge import engine_updates as updates
from omniforge.engine_jobs import InstallationProblem
from omniforge.problems import Problem
from test_engine_updates import ANYDOC, KORDOC, NODE, Registry
from test_request_pileup import request, served


class Case(unittest.TestCase):
    def setUp(self):
        self.context = served()
        self.app, self.server = self.context.__enter__()
        self.addCleanup(self.context.__exit__, None, None, None)
        self.root = self.app.root.parent / 'engine-updates'
        python = Path(sys.executable)
        runtimes = dict(python=(python, updates._sha256(python)), node=(NODE, updates._sha256(NODE)),
                        java=(Path('/usr/bin/false'), '0' * 64))
        self.registry = Registry()
        self.jobs = self.app.engine_updates
        self.jobs.place, self.jobs.fetch = (self.root, lambda: runtimes), self.registry

    def get(self):
        status, value = request(self.server, '/api/engine-updates')
        self.assertEqual(status, 200)
        return value

    def post(self, action, body, expected, **kwargs):
        status, value = request(self.server, '/api/engine-updates/' + action, body, **kwargs)
        self.assertEqual(status, expected, value)
        return value

    def settled(self):
        for _ in range(3000):
            value = self.get()
            if not value['busy']: return value
            time.sleep(.01)
        self.fail('engine update job did not end')

    def row(self, value, engine='anydoc'):
        return next(row for row in value['engines'] if row['id'] == engine)

    def conversion_start_refused(self):
        """The code one of the guarded starts answers with ({} is not a valid request, so nothing ever starts)."""
        with self.assertRaises((Problem, InstallationProblem)) as raised: self.app.install_engines({})
        return raised.exception.code


class FlowTests(Case):
    def test_the_screen_starts_with_three_bundled_engines_and_no_request(self):
        value = self.get()
        self.assertEqual([row['id'] for row in value['engines']], ['kordoc', 'opendataloader-pdf', 'anydoc'])
        self.assertTrue(all(not row['updated'] and row['version'] == row['bundled_version'] and row['problem'] is None
                            and row['available_version'] is None for row in value['engines']))
        self.assertEqual((value['list_fetched'], value['busy'], value['job'], value['restart_required'], value['can_install']),
                         (False, False, None, False, True))
        self.assertEqual(self.registry.calls, [])

    def test_check_then_install_then_back_to_bundled(self):
        self.assertTrue(self.post('check', {}, 202)['job']['action'] == 'check')
        value = self.settled()
        self.assertEqual(self.registry.calls, [updates.LIST_URL])
        self.assertEqual((value['job']['state'], self.row(value)['available_version'], self.row(value)['updated'],
                          self.row(value, 'kordoc')['available_version'], value['restart_required']),
                         ('done', ANYDOC, False, KORDOC, False))

        self.post('install', {'engine': 'anydoc', 'version': ANYDOC}, 202)
        value = self.settled()
        self.assertEqual((value['job']['state'], value['job']['error']), ('done', None))
        self.assertEqual((self.row(value)['version'], self.row(value)['updated'], value['restart_required']), (ANYDOC, True, True))
        # This run of the app bound the old engine: no conversion starts until the app is opened again.
        self.assertEqual(self.conversion_start_refused(), 'ENGINE_UPDATE_RESTART_REQUIRED')

        value = self.post('revert', {'engine': 'anydoc'}, 200)
        self.assertEqual((self.row(value)['updated'], self.row(value)['version'], value['restart_required']),
                         (False, self.row(value)['bundled_version'], False))
        self.assertNotEqual(self.conversion_start_refused(), 'ENGINE_UPDATE_RESTART_REQUIRED')

        # The version is already on disk and still as approved: choosing it again asks the network for nothing.
        asked = list(self.registry.calls)
        self.post('install', {'engine': 'anydoc', 'version': ANYDOC}, 202)
        value = self.settled()
        self.assertEqual((self.row(value)['updated'], self.registry.calls), (True, asked))

    def test_every_start_that_runs_a_replaceable_engine_waits_for_the_restart(self):
        self.post('check', {}, 202); self.settled()
        self.post('install', {'engine': 'anydoc', 'version': ANYDOC}, 202); self.settled()
        app, missing = self.app, '0' * 32
        starts = {'conversion': lambda: app.start(missing, 'start', {}),
                  'engine tool': lambda: app.engine_tool_operation('start', {'request_id': missing}),
                  'quality recheck': lambda: app.quality_operation('start', {'request_id': missing}),
                  'development install': lambda: app.install_engines({})}
        with patch.object(app.engine_tools, 'status', lambda request: {'operation': 'engine-group'}):
            for name, start in starts.items():
                with self.subTest(start=name):
                    with self.assertRaises(Problem) as raised: start()
                    self.assertEqual(raised.exception.code, 'ENGINE_UPDATE_RESTART_REQUIRED')
        # Page previews and page OCR use the app's own tools, so they go on (and fail here only for the made-up request).
        for operation in ('pdf-preview', 'pdf-ocr'):
            with self.subTest(operation=operation), patch.object(app.engine_tools, 'status', lambda request: {'operation': operation}):
                with self.assertRaises(Exception) as raised: starts['engine tool']()
                self.assertNotIn('ENGINE_UPDATE', str(getattr(raised.exception, 'code', raised.exception)))

    def test_the_first_request_of_a_run_may_be_the_install_itself(self):
        # No look at the screen first: the versions this run started with are still recorded before the change.
        updates.fetch_list(self.root, fetch=self.registry)
        self.post('install', {'engine': 'anydoc', 'version': ANYDOC}, 202)
        value = self.settled()
        self.assertEqual((self.row(value)['updated'], value['restart_required']), (True, True))

    def test_the_same_version_fetched_again_is_another_installation(self):
        self.post('check', {}, 202); self.settled()
        self.post('install', {'engine': 'anydoc', 'version': ANYDOC}, 202); self.settled()
        first = next((self.root / 'anydoc' / ANYDOC).glob('attempt-*'))
        fresh = type(self.jobs)(self.app)  # the app opened again: it starts with the updated engine
        fresh.place, fresh.fetch = self.jobs.place, self.registry
        self.app.engine_updates = fresh
        self.assertEqual((self.row(self.get())['updated'], self.get()['restart_required']), (True, False))
        (first / 'runtime/anydoc/extra.py').write_text('changed = True\n')
        self.assertEqual(self.row(self.get())['problem'], 'ENGINE_UPDATE_FILES_CHANGED')
        self.post('install', {'engine': 'anydoc', 'version': ANYDOC}, 202)
        value = self.settled()
        self.assertEqual((self.row(value)['version'], self.row(value)['problem']), (ANYDOC, None))
        self.assertNotEqual(self.row(value)['attempt'], first.name)
        self.assertTrue(value['restart_required'], 'this run still holds the damaged folder')

    def test_a_selection_changed_outside_the_screen_is_noticed_before_a_conversion_starts(self):
        self.post('check', {}, 202); self.settled()
        self.post('install', {'engine': 'anydoc', 'version': ANYDOC}, 202); self.settled()
        self.post('revert', {'engine': 'anydoc'}, 200)
        self.assertNotEqual(self.conversion_start_refused(), 'ENGINE_UPDATE_RESTART_REQUIRED')
        updates.select(self.root, 'anydoc', ANYDOC)  # not through this screen: no cache was cleared
        self.assertEqual(self.conversion_start_refused(), 'ENGINE_UPDATE_RESTART_REQUIRED')

    def test_kordoc_goes_through_the_same_buttons(self):
        self.post('check', {}, 202); self.settled()
        self.post('install', {'engine': 'kordoc', 'version': KORDOC}, 202)
        value = self.settled()
        self.assertEqual((value['job']['state'], self.row(value, 'kordoc')['version']), ('done', KORDOC))


class FailureTests(Case):
    def test_a_package_that_is_not_the_approved_one_leaves_the_bundled_engine(self):
        self.post('check', {}, 202); self.settled()
        self.registry.wheel = b'not the approved package'
        self.post('install', {'engine': 'anydoc', 'version': ANYDOC}, 202)
        value = self.settled()
        self.assertEqual((value['job']['state'], value['job']['error']), ('failed', 'ENGINE_UPDATE_PACKAGE_HASH_MISMATCH'))
        self.assertEqual((self.row(value)['updated'], value['restart_required']), (False, False))
        self.assertNotEqual(self.conversion_start_refused(), 'ENGINE_UPDATE_RESTART_REQUIRED')

    def test_no_connection_is_reported_and_changes_nothing(self):
        def offline(url, hosts, maximum): raise OSError('no route')
        self.jobs.fetch = offline
        self.post('check', {}, 202)
        value = self.settled()
        self.assertEqual((value['job']['state'], value['job']['error'], value['list_fetched']),
                         ('failed', 'ENGINE_UPDATE_DOWNLOAD_FAILED', False))

    def test_a_network_that_never_answers_ends_the_job_instead_of_hanging(self):
        from omniforge import engine_update_jobs, tools
        release = threading.Event()
        self.addCleanup(release.set)
        self.jobs.fetch = engine_update_jobs.bounded_fetch
        with patch.object(tools, '_fetch', lambda url, hosts, maximum: release.wait(60)), \
                patch.object(engine_update_jobs, 'SMALL_FETCH_SECONDS', .2):
            started = time.monotonic()
            self.post('check', {}, 202)
            value = self.settled()
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual((value['job']['state'], value['job']['error'], value['list_fetched']),
                         ('failed', 'ENGINE_UPDATE_DOWNLOAD_FAILED', False))

    def test_the_real_fetch_is_the_default_and_passes_answers_and_errors_through(self):
        from omniforge import engine_update_jobs, tools
        self.assertIs(type(self.app.engine_updates)(self.app).fetch, engine_update_jobs.bounded_fetch)
        with patch.object(tools, '_fetch', lambda url, hosts, maximum: b'data'):
            self.assertEqual(engine_update_jobs.bounded_fetch(updates.LIST_URL, updates.LIST_HOSTS, 1024), b'data')
        def refuse(url, hosts, maximum): raise ValueError('OFFICIAL_HTTPS_URL_REQUIRED')
        with patch.object(tools, '_fetch', refuse), self.assertRaisesRegex(ValueError, 'OFFICIAL_HTTPS_URL_REQUIRED'):
            engine_update_jobs.bounded_fetch('http://example.invalid/', updates.LIST_HOSTS, 1024)

    def test_a_list_that_does_not_read_is_not_kept(self):
        self.registry.listing = b'{"schema": "something else"}'
        self.post('check', {}, 202)
        value = self.settled()
        self.assertEqual(value['job']['state'], 'failed')
        self.assertRegex(value['job']['error'], r'^ENGINE_APPROVALS_')
        self.assertFalse(value['list_fetched'])

    def test_an_installed_engine_that_changed_on_disk_is_shown_as_a_problem(self):
        self.post('check', {}, 202); self.settled()
        self.post('install', {'engine': 'anydoc', 'version': ANYDOC}, 202); self.settled()
        attempt = next((self.root / 'anydoc' / ANYDOC).glob('attempt-*'))
        (attempt / 'runtime/anydoc/extra.py').write_text('changed = True\n')
        row = self.row(self.get())
        self.assertEqual((row['updated'], row['version'], row['problem']), (False, row['bundled_version'], 'ENGINE_UPDATE_FILES_CHANGED'))
        self.assertIsNone(self.row(self.post('revert', {'engine': 'anydoc'}, 200))['problem'])


class RefusalTests(Case):
    def test_a_request_without_the_session_token_is_refused(self):
        for action, body in (('check', {}), ('install', {'engine': 'anydoc', 'version': ANYDOC}), ('revert', {'engine': 'anydoc'})):
            self.assertEqual(self.post(action, body, 403, token='not-the-token'), {'error': 'TOKEN_REQUIRED'})
        self.assertEqual(self.registry.calls, [])

    def test_only_an_engine_name_and_a_version_are_accepted(self):
        self.post('check', {}, 202); self.settled()
        asked = list(self.registry.calls)
        good = {'engine': 'anydoc', 'version': ANYDOC}
        for action, body, status, code in (
                ('install', {**good, 'source_url': 'https://example.invalid/x.whl'}, 400, 'INVALID_REQUEST_FIELDS'),
                ('install', {**good, 'package_hash': '0' * 64}, 400, 'INVALID_REQUEST_FIELDS'),
                ('install', {'engine': 'anydoc'}, 400, 'INVALID_REQUEST_FIELDS'),
                ('install', [], 400, 'INVALID_REQUEST_FIELDS'),
                ('install', {**good, 'engine': 'tesseract'}, 400, 'ENGINE_UPDATE_UNKNOWN_ENGINE'),
                ('install', {**good, 'engine': ['anydoc']}, 400, 'ENGINE_UPDATE_UNKNOWN_ENGINE'),
                ('install', {**good, 'version': '../../etc'}, 400, 'ENGINE_UPDATE_VERSION_INVALID'),
                ('install', {**good, 'version': 7}, 400, 'ENGINE_UPDATE_VERSION_INVALID'),
                ('install', {**good, 'version': '98.0.0'}, 409, 'ENGINE_UPDATE_NOT_APPROVED'),
                ('install', {**good, 'version': '0.0.1'}, 409, 'ENGINE_UPDATE_NOT_APPROVED'),
                ('revert', {'engine': 'anydoc', 'version': ANYDOC}, 400, 'INVALID_REQUEST_FIELDS'),
                ('revert', {'engine': '../anydoc'}, 400, 'ENGINE_UPDATE_UNKNOWN_ENGINE'),
                ('check', {'url': 'https://example.invalid/list.json'}, 400, 'INVALID_REQUEST_FIELDS')):
            with self.subTest(action=action, body=body):
                self.assertEqual(self.post(action, body, status), {'error': code})
        value = self.get()
        self.assertEqual((self.registry.calls, value['busy'], self.row(value)['updated']), (asked, False, False))

    def test_the_bundled_version_itself_cannot_be_installed_over(self):
        self.post('check', {}, 202); value = self.settled()
        body = {'engine': 'anydoc', 'version': self.row(value)['bundled_version']}
        self.assertIn(self.post('install', body, 409)['error'], ('ENGINE_UPDATE_NOT_DOWNLOADABLE', 'ENGINE_UPDATE_NOT_NEWER_THAN_BUNDLED'))

    def test_engines_are_not_replaced_while_work_is_running_but_the_list_can_be_checked(self):
        with patch.object(type(self.app), 'engine_work_active', lambda app: True):
            self.post('check', {}, 202); self.settled()
            self.assertEqual(self.post('install', {'engine': 'anydoc', 'version': ANYDOC}, 409), {'error': 'WORKER_ALREADY_ACTIVE'})
            self.assertEqual(self.post('revert', {'engine': 'anydoc'}, 409), {'error': 'WORKER_ALREADY_ACTIVE'})
        self.assertEqual(self.registry.calls, [updates.LIST_URL])

    def test_while_an_engine_is_being_fetched_no_conversion_and_no_second_job_starts(self):
        self.post('check', {}, 202); self.settled()
        entered, release, registry = threading.Event(), threading.Event(), self.registry
        def slow(url, hosts, maximum):
            entered.set(); release.wait(30)
            return registry(url, hosts, maximum)
        self.jobs.fetch = slow
        self.post('install', {'engine': 'anydoc', 'version': ANYDOC}, 202)
        try:
            self.assertTrue(entered.wait(30))
            self.assertEqual(self.conversion_start_refused(), 'ENGINE_UPDATE_ACTIVE')
            self.assertEqual(self.post('install', {'engine': 'kordoc', 'version': KORDOC}, 409), {'error': 'ENGINE_UPDATE_ALREADY_RUNNING'})
            self.assertEqual(self.post('revert', {'engine': 'anydoc'}, 409), {'error': 'ENGINE_UPDATE_ALREADY_RUNNING'})
            self.assertEqual(self.post('check', {}, 409), {'error': 'ENGINE_UPDATE_ALREADY_RUNNING'})
            self.assertTrue(self.get()['busy'])
        finally:
            release.set()
        self.assertEqual(self.settled()['job']['state'], 'done')

    def test_outside_the_installed_app_engines_can_be_seen_but_not_fetched(self):
        self.jobs.place = None
        value = self.get()
        self.assertEqual((value['can_install'], len(value['engines'])), (False, 3))
        self.assertEqual(self.post('install', {'engine': 'anydoc', 'version': ANYDOC}, 409), {'error': 'ENGINE_UPDATE_APP_ONLY'})
        self.assertEqual(self.registry.calls, [])

    def test_the_old_development_install_route_is_untouched_by_the_new_one(self):
        self.assertEqual(request(self.server, '/api/engine-updates/delete', {})[0], 404)
        self.assertEqual(request(self.server, '/api/engine-updates/install')[0], 404)


if __name__ == '__main__':
    unittest.main()
