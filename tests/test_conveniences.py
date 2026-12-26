"""Convenience APIs on synthetic state only: summary, search, time left, notices,
rule sets, restore comparison, backup use and result folders. No user data,
no installed app, no real notification or Finder call."""
from contextlib import contextmanager
from datetime import datetime, timezone
import http.client
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from test_note_operations import App
from omniforge import (convenience as c, job_notices as notices, job_overview as overview, note_jobs,
                       note_operations as n, restore_insight as restore, structure_jobs as s, workspace_tools as w)


class Fake(SimpleNamespace):
    def is_alive(self): return self.alive


class Runner:
    def __init__(self, code=0): self.calls, self.code = [], code
    def __call__(self, argv, **kwargs):
        self.calls.append((argv, kwargs)); return SimpleNamespace(returncode=self.code)


class Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='omniforge-conveniences-')
        self.root = Path(self.temp.name).resolve(); self.app = App(self.root)
        self.app._note_backup_root = self.root / 'synthetic-private-backups'; self.app._note_backup_root.mkdir(mode=0o700)
        self.source = self.root / 'notes'; self.source.mkdir()
        self.write('a.md', '# 수업 안내\n원문 A\n'); self.write('b.md', '# 수업 안내\n원문 B\n')
        self.write('c.md', '# 평가\n[[a]]\n'); self.write('d.md', '# 평가\n원문 D\n')
        self.write('pic.png', b'PNG')

    def tearDown(self):
        s.close(self.app); self.app.markdown_batch.close(); self.temp.cleanup()

    def write(self, name, value):
        p = self.source / name; p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(value if isinstance(value, bytes) else value.encode())

    def files(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in sorted(self.source.rglob('*')) if p.is_file()}

    def call(self, action, **body): return c.operation(self.app, action, body)

    def wait(self, key):
        for _ in range(3000):
            value = s.status(self.app, key)
            if not value['worker_active']: return value
            time.sleep(.01)
        self.fail('worker timeout')

    def scan(self):
        key = s.operation(self.app, 'notes/structure-start', {'root': str(self.source), 'skip_external_assets': True})['scan_job_id']
        value = self.wait(key); self.assertEqual(value['phase'], 'ready', value.get('error')); return key, value['result']

    def replace(self, create_backup=True):
        key, preview = self.scan()
        body = {'preview_id': key, 'fingerprint': preview['fingerprint'], 'selected_ids': ['*']}
        body = {**body, 'selection_fingerprint': n.review(self.app, body)['selection_fingerprint'], 'confirm_references': True}
        s.operation(self.app, 'notes/structure-start-apply', {**body, 'save_mode': 'replace', 'confirm_replace': True, 'create_backup': create_backup})
        value = self.wait(key); self.assertEqual(value['state'], 'completed', value.get('error')); return key, value

    def note_job(self, state, kind='md', **meta):
        key = uuid.uuid4().hex; (n.state_root(self.app) / key).mkdir()
        with note_jobs.database(self.app) as db:
            db.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?)', (key, '{}', json.dumps({'batch_kind': kind, 'input_root': str(self.source), **meta}),
                                                                    state, 'writing', 3, 10, 0, 'null', ''))
        return key


class OverviewTests(Base):
    def test_resume_summary_reports_latest_unfinished_work_per_tab(self):
        key, _ = self.scan()
        note = self.note_job('running', 'mask')  # no live thread: an app restart left it unfinished
        value = self.call('jobs/resume-summary')
        structure = value['tabs']['structure']['unfinished']
        self.assertEqual((structure['job_id'], structure['state']), (key, 'waiting_review'))
        mask = value['tabs']['mask']['unfinished']
        self.assertEqual((mask['job_id'], mask['state'], mask['processed'], mask['total']), (note, 'interrupted', 3, 10))
        self.assertTrue(mask['resume_allowed'])
        self.assertEqual(mask['resume'], {'route': '/api/workspace/tools', 'body': {'action': 'notes/resume', 'preview_id': note}})
        self.assertIsNone(value['tabs']['md']['unfinished']); self.assertIsNone(value['tabs']['convert']['unfinished'])
        with note_jobs.database(self.app) as db: db.execute("UPDATE jobs SET state='completed' WHERE id=?", (note,))
        self.assertIsNone(self.call('jobs/resume-summary')['tabs']['mask']['unfinished'])
        with self.assertRaisesRegex(ValueError, 'CONVENIENCE_FIELDS_INVALID'): self.call('jobs/resume-summary', extra=1)

    def test_md_check_continued_by_an_apply_job_is_not_reported_twice(self):
        scope = self.app.markdown_batch.open(str(self.source), True)
        job = self.app.markdown_batch.preview(scope['id'], {'all': True}, [{'query': '원문', 'replacement': '본문', 'operation': 'replace'}])['id']
        for _ in range(500):
            if self.app.markdown_batch.status(job)['state'] not in ('queued', 'reading'): break
            time.sleep(.01)
        summary = self.call('jobs/resume-summary')['tabs']['md']['unfinished']
        self.assertEqual((summary['job_id'], summary['kind'], summary['state'], summary['input_root']), (job, 'md_scan', 'waiting_review', str(self.source)))
        applied = self.note_job('completed', 'md', batch_job_id=job)
        value = self.call('jobs/resume-summary')['tabs']['md']
        self.assertEqual(value['latest_state'], 'completed'); self.assertIsNone(value['unfinished'])
        self.assertTrue(any(r['job_id'] == applied for r in self.call('jobs/search', tabs=['md'])['items']))

    def test_search_filters_by_date_tab_folder_and_state(self):
        key, _ = self.scan(); done = self.note_job('completed'); failed = self.note_job('failed', 'mask')
        today = datetime.now(timezone.utc).date().isoformat()
        ids = lambda **b: [r['job_id'] for r in self.call('jobs/search', **b)['items']]
        self.assertEqual(set(ids()), {key, done, failed})
        self.assertEqual(ids(tabs=['structure']), [key])
        self.assertEqual(ids(states=['failed']), [failed])
        self.assertEqual(set(ids(folder='NOTES')), {key, done, failed})
        self.assertEqual(ids(folder='없는폴더'), [])
        self.assertEqual(set(ids(from_date=today, to_date=today)), {key, done, failed})
        self.assertEqual(ids(to_date='2000-01-01'), [])
        page = self.call('jobs/search', limit=2)
        self.assertEqual((page['total'], len(page['items']), page['has_more']), (3, 2, True))
        for body, code in (({'from_date': '2026-13-01'}, 'FROM_DATE_INVALID'), ({'from_date': '2026-02-02', 'to_date': '2026-01-01'}, 'DATE_RANGE_INVALID'),
                           ({'tabs': ['ai']}, 'TABS_INVALID'), ({'states': ['x']}, 'STATES_INVALID'), ({'folder': 'a\x00'}, 'FOLDER_INVALID'),
                           ({'limit': 101}, 'PAGE_INVALID'), ({'path': '/'}, 'FIELDS_INVALID')):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, 'CONVENIENCE_' + code): self.call('jobs/search', **body)

    def test_convert_queue_counts_and_resume_hint_from_real_queue(self):
        from omniforge import library as lib, batch
        local = self.root / '.local-runs'; area = local / 'test'; inputs = area / 'input'; inputs.mkdir(parents=True)
        for i in range(4): (inputs / f'fixture-{i}.txt').write_text('Synthetic text.\n')
        boundary = patch.object(lib.core, 'PROJECT', self.root); boundary.start(); self.addCleanup(boundary.stop)
        manager = lib.Libraries(area / 'state'); registered = manager.register(str(inputs), str(area / 'output'))
        scan = manager.scan(registered['id']); key = uuid.uuid4().hex
        queue = manager.create_queue(registered['id'], scan['generation'], area / 'state' / 'queues', key)
        with batch.connect(queue) as db:
            db.execute("UPDATE control SET state='running' WHERE id=1")
            db.execute("UPDATE jobs SET state='completed' WHERE rowid<=2")
        registry = self.root / 'registry.sqlite'
        with sqlite3.connect(registry) as db:
            db.execute('CREATE TABLE queues(id TEXT PRIMARY KEY, path TEXT, created_at TEXT)')
            db.execute('INSERT INTO queues VALUES(?,?,?)', (key, str(queue), datetime.now(timezone.utc).isoformat()))
        @contextmanager
        def database():
            db = sqlite3.connect(registry); db.row_factory = sqlite3.Row
            try: yield db
            finally: db.close()
        self.app.db, self.app.queue, self.app.libraries, self.app.workers = database, lambda _: queue, manager, {}
        record = overview.find(self.app, 'convert', key)
        self.assertEqual((record['state'], record['processed'], record['total']), ('interrupted', 2, 4))
        self.assertEqual((record['input_root'], record['output_root']), (str(inputs), str(area / 'output')))
        self.assertEqual(record['resume'], {'route': f'/api/library-queues/{key}/resume', 'body': {}})
        self.app.workers[key] = {'done': False}
        self.assertEqual([r['job_id'] for r in overview.active_records(self.app)], [key])
        self.assertEqual(self.call('jobs/resume-summary')['tabs']['convert']['unfinished']['state'], 'running')

    def test_vault_sync_queues_stay_out_of_conversion_history(self):
        # Vault sync converts through its own library (staging under vault-sync-output); its tab shows,
        # stops and resumes that work with listed names hidden, so 문서 변환 surfaces never list it.
        from omniforge import library as lib, vault_sync as vs, web
        boundary = patch.object(lib.core, 'PROJECT', self.root); boundary.start(); self.addCleanup(boundary.stop)
        area = self.root / '.local-runs' / 'test'; app = SimpleNamespace(root=area / 'state'); app.root.mkdir(parents=True)
        manager = lib.Libraries(app.root); queues = {}
        for name, output in (('plain', area / 'converted'), ('vault', vs.staging_root(app) / ('p' * 32))):
            inputs = area / f'input-{name}'; inputs.mkdir()
            (inputs / 'fixture.txt').write_text('Synthetic text.\n')
            registered = manager.register(str(inputs), str(output), name == 'vault')
            scan = manager.scan(registered['id']); key = uuid.uuid4().hex
            queues[key] = manager.create_queue(registered['id'], scan['generation'], app.root / 'queues', key)
            queues[name] = key
        registry = self.root / 'registry.sqlite'
        with sqlite3.connect(registry) as db:
            db.execute('CREATE TABLE queues(id TEXT PRIMARY KEY, path TEXT, created_at TEXT)')
            for name in ('plain', 'vault'):
                db.execute('INSERT INTO queues VALUES(?,?,?)', (queues[name], str(queues[queues[name]]), datetime.now(timezone.utc).isoformat()))
        @contextmanager
        def database():
            db = sqlite3.connect(registry); db.row_factory = sqlite3.Row
            try: yield db
            finally: db.close()
        app.db, app.queue, app.libraries, app.workers = database, lambda key: queues[key], manager, {}
        self.assertEqual([r['job_id'] for r in overview.convert_queues(app)], [queues['plain']])
        with self.assertRaisesRegex(ValueError, 'CONVENIENCE_JOB_NOT_FOUND'): overview.find(app, 'convert', queues['vault'])
        app.workers[queues['vault']] = {'done': False}
        self.assertEqual([r['job_id'] for r in overview.convert_queues(app)], [queues['plain']],
                         'a running vault sync conversion is not 문서 변환 work either')
        listed = web.Application.library_queues(app)['items']
        self.assertEqual([i['id'] for i in listed], [queues['plain']], 'the conversion tab never restores a vault sync queue')
        self.assertTrue(vs.owns_library_output(app, str(vs.staging_root(app) / ('p' * 32))))
        self.assertFalse(vs.owns_library_output(app, str(area / 'converted')))
        self.assertFalse(vs.owns_library_output(app, None))


class TimeLeftTests(Base):
    def record(self, processed, total=20, phase='writing'):
        return {'tab': 'md', 'job_id': 'a' * 32, 'state': 'running', 'processed': processed, 'total': total, 'phase': phase}

    def test_no_estimate_until_enough_samples_then_rate_based(self):
        overview.observe(self.app, self.record(0), now=0); overview.observe(self.app, self.record(1), now=2)
        self.assertIsNone(overview.estimate(self.app, self.record(1)))
        overview.observe(self.app, self.record(2), now=5)
        self.assertIsNone(overview.estimate(self.app, self.record(2)))  # under 10 seconds of evidence
        overview.observe(self.app, self.record(6), now=20)
        value = overview.estimate(self.app, self.record(6))
        self.assertEqual((value['eta_seconds'], value['items_per_minute'], value['basis_items']), (47, 18.0, 6))
        overview.observe(self.app, self.record(6, total=30), now=21)  # total changed: old rate is not reused
        self.assertIsNone(overview.estimate(self.app, self.record(6, total=30)))
        overview.observe(self.app, {**self.record(6), 'state': 'completed'}, now=22)
        self.assertNotIn(('md', 'a' * 32), self.app.convenience_progress)

    def test_active_api_attaches_null_time_left_for_fresh_job(self):
        key = self.note_job('running'); self.app.note_job_threads = {key: Fake(alive=True)}
        items = self.call('jobs/active')['items']
        self.assertEqual([(r['job_id'], r['state'], r['time_left']) for r in items], [(key, 'running', None)])
        self.assertEqual(self.call('jobs/active', tab='md', job_id='0' * 32)['items'], [])


class NoticeTests(Base):
    def setUp(self):
        super().setUp(); self.runner = Runner(); self.app._notice_runner = self.runner

    def run_job(self, final, started=0, ended=40, kind='mask'):
        key = self.note_job('running', kind); thread = Fake(alive=True); self.app.note_job_threads = {key: thread}
        self.assertEqual(notices.tick(self.app, now=started), [])
        thread.alive = False
        with note_jobs.database(self.app) as db: db.execute('UPDATE jobs SET state=?,processed=10 WHERE id=?', (final, key))
        return key, notices.tick(self.app, now=ended)

    def test_long_job_end_sends_korean_notice_as_arguments_without_paths(self):
        key, sent = self.run_job('completed')
        self.assertEqual(len(sent), 1); self.assertEqual(sent[0]['message'], '개인정보 가리기 작업이 끝났습니다 (10/10).')
        argv, kwargs = self.runner.calls[0]
        self.assertEqual(argv[:7], notices.OSASCRIPT); self.assertEqual(argv[7:], ['OmniForge', sent[0]['message']])
        self.assertEqual((kwargs['timeout'], kwargs['check']), (10, False)); self.assertNotIn('shell', kwargs)
        self.assertFalse(any(str(self.source) in part for part in argv))
        self.assertEqual(self.call('notify/recent', after_id=0)['items'][0]['job_id'], key)
        self.assertEqual(self.call('notify/recent', after_id=sent[0]['id'])['items'], [])

    def test_failure_and_interruption_notify_but_short_cancelled_or_disabled_do_not(self):
        self.assertIn('실패', self.run_job('failed')[1][0]['message'])
        self.assertIn('멈췄습니다', self.run_job('interrupted')[1][0]['message'])
        self.assertEqual(self.run_job('cancelled')[1], [])
        self.assertEqual(self.run_job('completed', started=0, ended=5)[1], [])
        self.call('notify/settings-save', enabled=False)
        self.assertEqual(self.run_job('completed')[1], [])
        self.assertEqual(len(self.runner.calls), 2)

    def test_vault_sync_end_notifies_with_counts_but_a_user_stop_does_not(self):
        job = {'state': 'converting', 'published': [], 'failed': [], 'stop_requested': False}
        self.app.vault_sync = SimpleNamespace(jobs={'v' * 32: job})
        self.assertEqual(notices.tick(self.app, now=0), [])
        job.update(state='publishing'); self.assertEqual(notices.tick(self.app, now=20), [])
        job.update(state='finished', published=[{'rel': 'a/수업 계획.pdf'}] * 3, failed=[{'rel': 'a/깨짐.pdf'}])
        sent = notices.tick(self.app, now=45)
        self.assertEqual([(s['tab'], s['state'], s['message']) for s in sent],
                         [('vault', 'completed', '볼트에 넣기가 끝났습니다. 노트 3개 저장, 저장하지 못한 문서 1개.')])
        self.assertFalse(any('수업' in part or '깨짐' in part for part in self.runner.calls[0][0]), 'counts only, no names')
        self.assertEqual(notices.tick(self.app, now=60), [], 'announced once')
        stopped = {'state': 'converting', 'published': [], 'failed': [], 'stop_requested': False}
        self.app.vault_sync.jobs = {'w' * 32: stopped}; notices.tick(self.app, now=100)
        stopped.update(state='stopped', stop_requested=True)
        self.assertEqual(notices.tick(self.app, now=200), [], 'a stop the user pressed is not announced')
        failed = {'state': 'converting', 'published': [], 'failed': [], 'stop_requested': False}
        self.app.vault_sync.jobs = {'x' * 32: failed}; notices.tick(self.app, now=300)
        failed.update(state='failed'); self.assertIn('실패', notices.tick(self.app, now=400)[0]['message'])
        short = {'state': 'converting', 'published': [], 'failed': [], 'stop_requested': False}
        self.app.vault_sync.jobs = {'y' * 32: short}; notices.tick(self.app, now=500)
        short.update(state='finished'); self.assertEqual(notices.tick(self.app, now=505), [], 'shorter than the setting')

    def test_settings_default_save_validation_and_damage(self):
        value = self.call('notify/settings')
        self.assertEqual((value['enabled'], value['min_seconds'], value['os_permission_checked']), (True, 30, False))
        self.assertEqual(self.call('notify/settings-save', min_seconds=0), {'enabled': True, 'min_seconds': 0})
        self.assertEqual(self.call('notify/settings')['min_seconds'], 0)
        for body in ({'enabled': 'yes'}, {'min_seconds': -1}, {'min_seconds': 86401}, {'min_seconds': True}, {'sound': True}):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, 'CONVENIENCE_'): self.call('notify/settings-save', **body)
        path = self.app.root / 'conveniences' / 'notify-settings.json'
        self.assertEqual(oct(path.stat().st_mode & 0o777), '0o600')
        path.write_text('{broken')
        self.assertEqual(notices.settings(self.app), {'enabled': True, 'min_seconds': 30, 'damaged': True})
        path.write_text(json.dumps({'schema': 'other'}))
        self.assertTrue(notices.settings(self.app)['damaged'])

    def test_native_app_notifier_is_tried_first_and_osascript_is_the_fallback(self):
        import sys
        with patch.dict(os.environ, {'OMNIFORGE_NOTIFIER': sys.executable}):
            self.assertIsNone(notices.native_notifier(self.app), 'only when the native app started this process')
            self.app.native_owner = 'n' * 32
            self.assertEqual(notices.deliver(self.app, 'T', '--notify x'), (True, None))
            self.assertEqual([c[0] for c in self.runner.calls], [[sys.executable, '--notify', 'T', '--notify x']])
            self.assertEqual(self.call('notify/settings')['method'], 'app_notification_then_osascript')
            calls = []
            def refused(argv, **kwargs):
                calls.append(argv); return SimpleNamespace(returncode=4 if argv[1] == '--notify' else 0)
            self.app._notice_runner = refused
            self.assertEqual(notices.deliver(self.app, 'T', 'm'), (True, None))
            self.assertEqual([c[:2] for c in calls], [[sys.executable, '--notify'], notices.OSASCRIPT[:2]])
            def slow(argv, **kwargs):
                if argv[1] == '--notify': raise notices.subprocess.TimeoutExpired(argv, 11)
                return SimpleNamespace(returncode=1)
            self.app._notice_runner = slow
            self.assertEqual(notices.deliver(self.app, 'T', 'm'), (False, 'NOTIFY_FAILED'))
        for bad in ('', 'relative/OmniForge', str(self.app.root)):
            with patch.dict(os.environ, {'OMNIFORGE_NOTIFIER': bad}):
                self.assertIsNone(notices.native_notifier(self.app))
        self.assertEqual(self.call('notify/settings')['method'], 'osascript_display_notification')

    def test_text_is_cleaned_and_failed_delivery_is_recorded(self):
        self.app._notice_runner = Runner(code=1)
        value = self.call('notify/test'); self.assertFalse(value['delivered']); self.assertEqual(value['delivery_error'], 'NOTIFY_FAILED')
        runner = Runner(); self.app._notice_runner = runner
        notices.deliver(self.app, 'T\n', '-e "do shell script" \x07' + 'x' * 500)
        argv = runner.calls[0][0]; self.assertEqual(argv[7], 'T'); self.assertTrue(argv[8].startswith('-e "do shell script"'))
        self.assertLessEqual(len(argv[8]), notices.MAX_TEXT); self.assertNotIn('\x07', argv[8])

    def test_watcher_thread_stops_when_app_closes(self):
        thread = notices.start_watcher(self.app, interval=.01)
        self.assertIs(notices.start_watcher(self.app), thread)
        self.app.closing = True; thread.join(2); self.assertFalse(thread.is_alive())


class RuleSetTests(Base):
    def test_list_rename_and_delete_saved_rule_sets(self):
        mb = self.app.markdown_batch
        md = mb.rules_save('찾아 바꾸기', [{'query': '가', 'replacement': '나', 'operation': 'replace'}])
        mask = mb.rules_save('학생 가리기', [{'mode': 'mask', 'pattern_kind': 'phone', 'mask_style': 'all'},
                                            {'mode': 'mask', 'pattern_kind': 'name', 'mask_style': 'middle'}])
        value = self.call('rules/list')
        self.assertEqual({r['name']: r['kind'] for r in value['items']}, {'찾아 바꾸기': 'md', '학생 가리기': 'mask'})
        self.assertEqual([r['id'] for r in self.call('rules/list', kind='mask')['items']], [mask['id']])
        self.assertEqual(next(r for r in value['items'] if r['id'] == mask['id'])['mask_styles'], ['name:middle', 'phone:all'])
        renamed = self.call('rules/rename', id=md['id'], name='  학기말 정리  ')
        self.assertEqual((renamed['name'], renamed['rules']), ('학기말 정리', md['rules']))
        for body, code in (({'id': md['id'], 'name': ''}, 'RULE_NAME_INVALID'), ({'id': md['id'], 'name': 'a\nb'}, 'RULE_NAME_INVALID'),
                           ({'id': '../x', 'name': 'a'}, 'RULE_ID_INVALID'), ({'id': '0' * 32, 'name': 'a'}, 'RULE_NOT_FOUND')):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, code): self.call('rules/rename', **body)
        with self.assertRaisesRegex(ValueError, 'RULE_DELETE_CONFIRMATION_REQUIRED'): self.call('rules/delete', id=md['id'])
        before = self.files()
        self.assertEqual(self.call('rules/delete', id=md['id'], confirm=True)['deleted'], True)
        with self.assertRaisesRegex(ValueError, 'RULE_NOT_FOUND'): self.call('rules/delete', id=md['id'], confirm=True)
        self.assertEqual([r['id'] for r in self.call('rules/list')['items']], [mask['id']])
        self.assertEqual(self.files(), before)


class RestoreTests(Base):
    def test_diff_lists_operation_changes_marks_later_edits_and_reads_only(self):
        before_apply = self.files(); key, value = self.replace()
        self.write('d.md', '# 평가\n사용자가 나중에 고침\n')
        snapshot = self.files(); backups = sorted(p.as_posix() for p in self.app._note_backup_root.rglob('*'))
        diff = self.call('restore/diff', preview_id=key, diff_files=20)
        self.assertEqual(diff['state'], 'completed'); self.assertTrue(diff['backup_available'])
        rows = {r['path']: r for r in diff['changed_files']}
        operation = {p for p in rows if rows[p]['changed_by_operation']}
        changed = {Path(p).relative_to('notes').as_posix() for p in before_apply if before_apply[p] != snapshot[p]} - {'d.md'}
        self.assertEqual(operation - {'d.md'}, changed)
        for path in changed:
            self.assertEqual(rows[path]['current'], 'same_as_after'); self.assertFalse(rows[path]['changed_after'])
            self.assertTrue(rows[path]['diff_preview']['available']); self.assertIn('\n+', rows[path]['diff_preview']['diff'])
        self.assertTrue(rows['d.md']['changed_after']); self.assertIn('+사용자가 나중에 고침', rows['d.md']['diff_preview']['diff'])
        self.assertNotIn('pic.png', rows)
        one = self.call('restore/file-diff', preview_id=key, path='d.md')
        self.assertTrue(one['available']); self.assertIn('-원문 D', one['diff'])
        for body, code in (({'preview_id': key, 'path': '../outside.md'}, 'RESTORE_PATH_NOT_IN_RECORD'),
                           ({'preview_id': key, 'path': '/etc/hosts'}, 'RESTORE_PATH_NOT_IN_RECORD'),
                           ({'preview_id': '../' + key[3:], 'path': 'a.md'}, 'RESTORE_ID_INVALID'),
                           ({'preview_id': '0' * 32, 'path': 'a.md'}, 'RESTORE_NOT_FOUND')):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, code): self.call('restore/file-diff', **body)
        self.assertEqual(self.files(), snapshot)
        self.assertEqual(sorted(p.as_posix() for p in self.app._note_backup_root.rglob('*')), backups)

    def test_large_or_binary_files_are_not_diffed(self):
        key, _ = self.replace()
        (self.source / 'b.md').write_bytes(b'\xff\xfe' * 10)
        self.assertEqual(self.call('restore/file-diff', preview_id=key, path='b.md')['reason'], 'NOT_TEXT')
        with patch.object(restore, 'MAX_DIFF_SOURCE', 4):
            self.assertEqual(self.call('restore/file-diff', preview_id=key, path='a.md')['reason'], 'TOO_LARGE')
        with patch.object(restore, 'MAX_DIFF_LINES', 1):
            self.assertEqual(self.call('restore/file-diff', preview_id=key, path='a.md')['reason'], 'TOO_LARGE')
        (self.source / 'd.md').write_text('# 평가\n나중에 고침\n')
        with patch.object(restore, 'MAX_HASH_TOTAL', 0):
            diff = self.call('restore/diff', preview_id=key)
        self.assertGreater(diff['unverified_files'], 0)
        self.assertTrue(all(r['current'] in ('same_as_after', 'too_large_to_check') for r in diff['changed_files']))

    def test_rolled_back_and_backup_free_points_report_no_backup(self):
        key, _ = self.replace()
        w.workspace_tools_operation(self.app, 'notes/recover', {'preview_id': key, 'recovery_action': 'rollback', 'confirm': True})
        diff = self.call('restore/diff', preview_id=key)
        self.assertEqual((diff['state'], diff['backup_available']), ('rolled_back', False))
        self.assertTrue(all(r['current'] == 'same_as_before' for r in diff['changed_files'] if r['changed_by_operation']))
        self.assertEqual(diff['changed_after_total'], 0)  # a finished rollback is not "changed afterwards"
        other, _ = self.replace(create_backup=False)
        self.assertFalse(self.call('restore/diff', preview_id=other)['backup_available'])
        self.assertEqual(self.call('restore/file-diff', preview_id=other, path='a.md')['reason'], 'BACKUP_UNAVAILABLE')

    def test_backup_usage_reports_size_age_and_never_deletes(self):
        key, value = self.replace()
        usage = self.call('restore/usage')
        self.assertEqual((usage['count'], usage['retention_days'], usage['deletes_anything']), (1, 90, False))
        self.assertGreater(usage['total_bytes'], 0); self.assertEqual(usage['over_retention'], [])
        old = time.time() - 100 * 86400
        os.utime(n.state_root(self.app) / key / 'transaction.json', (old, old))
        usage = self.call('restore/usage')
        self.assertEqual([i['preview_id'] for i in usage['over_retention']], [key])
        self.assertGreaterEqual(usage['over_retention'][0]['age_days'], 100)
        self.assertTrue(Path(value['result']['backup']['path']).is_dir())

    def test_backup_outside_backup_base_is_not_measured_or_read(self):
        key, _ = self.replace()
        folder = n.state_root(self.app) / key
        record = json.loads((folder / 'transaction.json').read_text())
        record['backup_root'] = str(self.source)
        (folder / 'transaction.json').write_text(json.dumps(record))
        item = next(i for i in self.call('restore/usage')['items'] if i['preview_id'] == key)
        self.assertEqual((item['verified_location'], item['bytes']), (False, 0))
        self.assertFalse(self.call('restore/diff', preview_id=key)['backup_available'])


class ResultFolderTests(Base):
    def obsidian(self, vaults=None, installed=True):
        """Synthetic Obsidian install and vault list; the real ~/Library file is never read in tests."""
        place = Path(tempfile.mkdtemp())
        (place / 'Obsidian.app').mkdir()
        registry = place / 'obsidian.json'
        if vaults is not None:
            registry.write_text(json.dumps({'vaults': vaults}))
        apps = (str(place / ('Obsidian.app' if installed else 'none.app')),)
        return patch.multiple(c, OBSIDIAN_APPS=apps, OBSIDIAN_REGISTRY=str(registry))

    def test_info_and_open_folder_use_recorded_folder(self):
        key, _ = self.replace(); runner = Runner(); self.app._open_runner = runner
        with self.obsidian():
            info = self.call('result/info', tab='structure', job_id=key)
        self.assertEqual(info['path'], str(self.source)); self.assertFalse(info['auto_start'])
        self.assertEqual([(t['tab'], t['field'], t['value']) for t in info['next_tabs']],
                         [('md', 'input_root', str(self.source)), ('mask', 'input_root', str(self.source))])
        self.call('result/open-folder', tab='structure', job_id=key)
        self.assertEqual([call[0] for call in runner.calls], [['/usr/bin/open', '-b', 'com.apple.finder', str(self.source)]])
        self.assertNotIn('shell', runner.calls[0][1])

    def test_folder_outside_any_vault_gets_no_obsidian_link(self):
        key, _ = self.replace(); runner = Runner(); self.app._open_runner = runner
        elsewhere = Path(tempfile.mkdtemp()).resolve()
        with self.obsidian({'aaaa1111': {'path': str(elsewhere), 'ts': 1, 'open': True}}):
            info = self.call('result/info', tab='structure', job_id=key)
            self.assertIsNone(info['obsidian_url'])
            self.assertEqual((info['obsidian']['openable'], info['obsidian']['reason']), (False, 'outside_vault'))
            with self.assertRaisesRegex(ValueError, 'CONVENIENCE_OBSIDIAN_OUTSIDE_VAULT'):
                self.call('result/open-obsidian', tab='structure', job_id=key)
        # Another vault's path is only compared, never handed to the screen.
        self.assertNotIn(str(elsewhere), json.dumps(info))
        self.assertEqual(runner.calls, [])

    def test_vault_marker_without_registration_is_not_opened(self):
        key, _ = self.replace(); runner = Runner(); self.app._open_runner = runner
        (self.source.parent / '.obsidian').mkdir()
        with self.obsidian():
            info = self.call('result/info', tab='structure', job_id=key)
            self.assertEqual(info['obsidian'], {'installed': True, 'vault_root': str(self.source.parent), 'vault_name': None,
                                                'openable': False, 'reason': 'not_registered'})
            with self.assertRaisesRegex(ValueError, 'CONVENIENCE_OBSIDIAN_VAULT_NOT_REGISTERED'):
                self.call('result/open-obsidian', tab='structure', job_id=key)
        with self.obsidian({'aaaa1111': {'path': str(self.source.parent)}}, installed=False):
            self.assertEqual(self.call('result/info', tab='structure', job_id=key)['obsidian']['reason'], 'not_installed')
            with self.assertRaisesRegex(ValueError, 'CONVENIENCE_OBSIDIAN_NOT_INSTALLED'):
                self.call('result/open-obsidian', tab='structure', job_id=key)
        self.assertEqual(runner.calls, [])

    def test_registered_vault_opens_by_id_with_a_note_of_the_result(self):
        key, _ = self.replace(); runner = Runner(); self.app._open_runner = runner
        vault = self.source.parent
        (self.source / 'b 노트.md').write_text('b'); (self.source / 'a 노트.md').write_text('a')
        nested = {'cccc3333': {'path': str(vault / 'other')}, 'bbbb2222': {'path': str(vault)}, '../x': {'path': str(vault)}, 'dddd': {'path': 'relative'}}
        with self.obsidian(nested):
            info = self.call('result/info', tab='structure', job_id=key)
            url = 'obsidian://open?vault=bbbb2222&file=' + 'notes%2Fa%20%EB%85%B8%ED%8A%B8.md'
            self.assertEqual(info['obsidian_url'], url)
            self.assertEqual((info['obsidian']['openable'], info['obsidian']['vault_name']), (True, vault.name))
            opened = self.call('result/open-obsidian', tab='structure', job_id=key)
        self.assertEqual(opened['obsidian_url'], url)
        self.assertEqual([call[0] for call in runner.calls], [['/usr/bin/open', url]])
        # The vault root itself, with no note in it, opens just the vault.
        with self.obsidian({'bbbb2222': {'path': str(self.source)}}):
            for note in self.source.glob('*.md'):
                os.rename(note, self.root / note.name)
            self.assertEqual(self.call('result/info', tab='structure', job_id=key)['obsidian_url'], 'obsidian://open?vault=bbbb2222')

    def test_unreadable_vault_list_is_treated_as_no_vault(self):
        key, _ = self.replace(); self.app._open_runner = Runner()
        with self.obsidian({'bbbb2222': {'path': str(self.source)}}) as _:
            registry = Path(c.OBSIDIAN_REGISTRY)
            for bad in (b'{not json', b'[]', b'{"vaults": []}'):
                registry.write_bytes(bad)
                self.assertFalse(self.call('result/info', tab='structure', job_id=key)['obsidian']['openable'])
            registry.write_text(json.dumps({'vaults': {'bbbb2222': {'path': str(self.source)}}}))
            with patch.object(c, 'OBSIDIAN_REGISTRY_MAX_BYTES', 10):
                self.assertFalse(self.call('result/info', tab='structure', job_id=key)['obsidian']['openable'])
            link = registry.with_name('link.json'); link.symlink_to(registry)
            with patch.object(c, 'OBSIDIAN_REGISTRY', str(link)):
                self.assertFalse(self.call('result/info', tab='structure', job_id=key)['obsidian']['openable'])
            self.assertTrue(self.call('result/info', tab='structure', job_id=key)['obsidian']['openable'])

    def test_unfinished_unknown_or_out_of_scope_results_are_refused(self):
        key, _ = self.scan(); self.app._open_runner = Runner()
        with self.assertRaisesRegex(ValueError, 'RESULT_NOT_READY'): self.call('result/open-folder', tab='structure', job_id=key)
        with self.assertRaisesRegex(ValueError, 'JOB_NOT_FOUND'): self.call('result/info', tab='structure', job_id='0' * 32)
        with self.assertRaisesRegex(ValueError, 'TAB_INVALID'): self.call('result/info', tab='ai', job_id=key)
        with self.assertRaisesRegex(ValueError, 'FIELDS_INVALID'): self.call('result/info', tab='structure', job_id=key, path='/')
        done = self.note_job('completed', output_root='/private/tmp')
        with self.assertRaisesRegex(ValueError, 'RESULT_FOLDER'): self.call('result/open-folder', tab='md', job_id=done)
        self.assertEqual(self.app._open_runner.calls, [])
        with self.assertRaisesRegex(ValueError, 'ACTION_INVALID'): self.call('jobs/delete')


class RouteTests(unittest.TestCase):
    def test_http_route_requires_token_and_known_action(self):
        from omniforge import convert as core
        from omniforge.web import Application, Server
        root = Path(tempfile.mkdtemp(prefix='omniforge-convenience-route-')).resolve(); (root / '.local-runs').mkdir()
        with patch.object(core, 'PROJECT', root):
            app = Application(root / '.local-runs' / 'web')
            server = Server(('127.0.0.1', 0), app); thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
            try:
                port = server.server_port
                def post(path, body, token=app.token):
                    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
                    raw = json.dumps(body).encode()
                    connection.request('POST', path, raw, {'Host': f'127.0.0.1:{port}', 'Content-Type': 'application/json', 'X-Omniforge-Token': token})
                    response = connection.getresponse(); data = json.loads(response.read()); connection.close()
                    return response.status, data
                status, value = post('/api/convenience/jobs/resume-summary', {})
                self.assertEqual(status, 200); self.assertEqual(set(value['tabs']), {'convert', 'md', 'mask', 'structure'})
                self.assertEqual(post('/api/convenience/jobs/resume-summary', {}, token='wrong'), (403, {'error': 'TOKEN_REQUIRED'}))
                self.assertEqual(post('/api/convenience/jobs/delete', {}), (404, {'error': 'ROUTE_NOT_FOUND'}))
                self.assertEqual(post('/api/convenience/jobs/search', {'tabs': ['x']}), (409, {'error': 'CONVENIENCE_TABS_INVALID'}))
                self.assertEqual(post('/api/convenience/notify/settings', {})[1]['enabled'], True)
                status, value = post('/api/convenience/tidy/status', {})
                self.assertEqual((status, value['state'], value['deletes_anything']), (200, 'idle', False))
                self.assertEqual(post('/api/convenience/tidy/clean', {}), (409, {'error': 'CONVENIENCE_QUEUE_TIDY_CONFIRM_REQUIRED'}))
                self.assertEqual(post('/api/convenience/tidy/clean', {'confirm': True}), (409, {'error': 'CONVENIENCE_QUEUE_TIDY_MEASURE_FIRST'}))
            finally:
                server.shutdown(); server.server_close(); app.close()


if __name__ == '__main__':
    unittest.main()
