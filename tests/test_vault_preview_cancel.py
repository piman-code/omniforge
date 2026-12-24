"""빌드 121: [그만두기] for a preview being made, and [볼트 폴더 열기] for a finished save."""
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from omniforge import vault_sync as vs


class Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name).resolve()
        self.source, self.target = base / 'src', base / 'vault'
        (self.source / 'a').mkdir(parents=True)
        self.target.mkdir()
        for name in ('하나.pdf', '둘.pdf', '셋.pdf'):
            (self.source / 'a' / name).write_bytes(name.encode())
        app = type('App', (), {})()
        app.root = base / 'state'
        app.root.mkdir()
        self.service = vs.VaultSync(app)
        self.roots = {'source_root': str(self.source), 'target_root': str(self.target)}

    def settled(self, preview_id):
        for _ in range(500):
            view = self.service.operation('preview-status', {'preview_id': preview_id})
            if view['state'] != 'running':
                return view
            time.sleep(0.01)
        self.fail('the preview never settled')

    def refused(self, action, body, code):
        with self.assertRaises(vs.SyncError) as caught:
            self.service.operation(action, body)
        self.assertEqual(str(caught.exception), code)


class StopsSooner(Base):
    """빌드 122: [그만두기] is heard while the folders are walked and inside one large file."""

    def test_the_folder_walks_stop_when_asked(self):
        with self.assertRaises(vs.PreviewCancelled):
            vs.scan_source(self.source, vs.DEFAULT_EXTENSIONS, lambda: True)
        with self.assertRaises(vs.PreviewCancelled):
            vs.index_vault(self.target, lambda: True)
        # not asked: the same answer as before
        self.assertEqual(vs.scan_source(self.source, vs.DEFAULT_EXTENSIONS, lambda: False), vs.scan_source(self.source, vs.DEFAULT_EXTENSIONS))

    def test_one_large_file_stops_between_chunks(self):
        big = self.source / 'big.bin'
        big.write_bytes(b'x' * (3 * 1024 * 1024))
        info, reads = big.stat(), []
        stamp = [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]

        def asked():
            reads.append(1)
            return len(reads) >= 2

        with self.assertRaises(vs.PreviewCancelled):
            vs.file_sha256(big, stamp, asked)
        self.assertEqual(len(reads), 2, 'stopped after the second megabyte, not at the end of the file')
        self.assertEqual(vs.file_sha256(big, stamp), vs.file_sha256(big, stamp, lambda: False))

    def test_a_folder_read_is_stopped_by_its_request_id(self):
        entered, go, rid = threading.Event(), threading.Event(), 'a' * 32
        real, answer = vs.scan_source, {}

        def slow(source, extensions, cancelled=None, scope=None):
            entered.set()
            self.assertTrue(go.wait(5))
            return real(source, extensions, cancelled, scope)

        def read():
            try:
                answer['value'] = self.service.operation('open', dict(self.roots, request_id=rid))
            except vs.SyncError as exc:
                answer['error'] = str(exc)

        with patch.object(vs, 'scan_source', slow):
            thread = threading.Thread(target=read)
            thread.start()
            self.assertTrue(entered.wait(5))
            self.refused('open', dict(self.roots, request_id=rid), 'VAULT_SYNC_REQUEST_INVALID')  # the same id twice
            self.assertEqual(self.service.operation('open-cancel', {'request_id': rid}), {'request_id': rid, 'stopping': True})
            go.set()
            thread.join(5)
        self.assertEqual(answer, {'error': 'VAULT_SYNC_OPEN_CANCELLED'})
        self.assertEqual(self.service.opening, {}, 'nothing is left registered')
        # finished or unknown: not an error, nothing to stop. The next read works, with or without an id.
        self.assertEqual(self.service.operation('open-cancel', {'request_id': rid}), {'request_id': rid, 'stopping': False})
        self.assertIn('pair_id', self.service.operation('open', dict(self.roots, request_id=rid)))
        self.assertIn('pair_id', self.service.operation('open', self.roots))
        for bad in ('x', 'A' * 32, 7, None):
            self.refused('open-cancel', {'request_id': bad}, 'VAULT_SYNC_REQUEST_INVALID')
        self.refused('open', dict(self.roots, request_id='zz'), 'VAULT_SYNC_REQUEST_INVALID')
        self.refused('open-cancel', {'request_id': rid, 'path': '/'}, 'UNEXPECTED_FIELDS')


class PreviewCancel(Base):
    def test_a_running_preview_stops_between_documents_and_the_next_one_is_accepted(self):
        entered, go, hashed = threading.Event(), threading.Event(), []
        real = vs.file_sha256

        def slow(path, stamp, cancelled=None):
            hashed.append(path)
            entered.set()
            self.assertTrue(go.wait(5))
            return real(path, stamp, cancelled)

        with patch.object(vs, 'file_sha256', slow):
            first = self.service.operation('preview', self.roots)
            self.assertEqual(first['state'], 'running')
            self.assertTrue(entered.wait(5))
            # Only one preview is made at a time: until this one has stopped a second is still refused.
            self.refused('preview', self.roots, 'VAULT_SYNC_PREVIEW_ACTIVE')
            asked = self.service.operation('preview-cancel', {'preview_id': first['id']})
            self.assertEqual((asked['id'], asked['state']), (first['id'], 'running'))
            go.set()
            view = self.settled(first['id'])
        self.assertEqual(view['state'], 'cancelled')
        self.assertNotIn('result', view)
        self.assertIsNone(view['error'])
        self.assertEqual(len(hashed), 1, 'it stopped before the next document')
        # Nothing can be started from it.
        self.refused('start', {'preview_id': first['id'], 'selected': [], 'new_versions': [], 'request_id': 'r' * 32},
                     'VAULT_SYNC_PREVIEW_UNKNOWN')
        second = self.service.operation('preview', self.roots)
        self.assertEqual(self.settled(second['id'])['state'], 'ready')

    def test_asking_after_the_end_changes_nothing_and_odd_requests_are_refused(self):
        done = self.service.operation('preview', self.roots)
        self.assertEqual(self.settled(done['id'])['state'], 'ready')
        self.assertEqual(self.service.operation('preview-cancel', {'preview_id': done['id']})['state'], 'ready')
        self.assertEqual(self.service.operation('preview-status', {'preview_id': done['id']})['state'], 'ready')
        self.refused('preview-cancel', {'preview_id': 'x' * 32}, 'VAULT_SYNC_PREVIEW_UNKNOWN')
        self.refused('preview-cancel', {'preview_id': done['id'], 'path': '/'}, 'UNEXPECTED_FIELDS')
        self.refused('preview-cancel', {}, 'VAULT_SYNC_PREVIEW_UNKNOWN')

    def test_a_stop_asked_during_the_last_step_never_becomes_startable(self):
        real = vs.classify

        def late(*args, **kwargs):
            record = next(iter(self.service.previews.values()))
            record['cancel'].set()
            return real(*args, **kwargs)

        with patch.object(vs, 'classify', late):
            view = self.settled(self.service.operation('preview', self.roots)['id'])
        self.assertEqual(view['state'], 'cancelled')
        self.assertNotIn('result', view)


class OpenTargetFolder(Base):
    def job(self, job_id, target):
        self.service.jobs[job_id] = {'id': job_id, 'target': target}
        return job_id

    def test_only_the_folder_the_job_recorded_is_shown_in_finder(self):
        opened = []
        run = lambda command, **options: opened.append(command) or type('R', (), {'returncode': 0})()
        with patch('subprocess.run', run), patch('sys.platform', 'darwin'):
            ok = self.job('j' * 32, self.target)
            self.assertEqual(self.service.operation('open-target-folder', {'job_id': ok}), {'opened': True})
            # Finder is named, so a folder called x.app is shown and never launched.
            self.assertEqual(opened, [['/usr/bin/open', '-b', 'com.apple.finder', str(self.target)]])
            self.refused('open-target-folder', {'job_id': 'x' * 32}, 'VAULT_SYNC_JOB_UNKNOWN')
            self.refused('open-target-folder', {'job_id': ok, 'path': '/'}, 'UNEXPECTED_FIELDS')
            self.refused('open-target-folder', {'job_id': ok, 'target_root': '/'}, 'UNEXPECTED_FIELDS')
            link = self.target.parent / '링크 볼트'
            link.symlink_to(self.target, target_is_directory=True)
            self.refused('open-target-folder', {'job_id': self.job('l' * 32, link)}, 'VAULT_SYNC_FOLDER_MISSING')
            a_file = self.target / '노트.md'
            a_file.write_text('x', encoding='utf-8')
            self.refused('open-target-folder', {'job_id': self.job('f' * 32, a_file)}, 'VAULT_SYNC_FOLDER_MISSING')
            self.refused('open-target-folder', {'job_id': self.job('g' * 32, self.target / '없음')}, 'VAULT_SYNC_FOLDER_MISSING')
            self.assertEqual(len(opened), 1)
        with patch('subprocess.run', lambda command, **options: type('R', (), {'returncode': 1})()), patch('sys.platform', 'darwin'):
            self.refused('open-target-folder', {'job_id': ok}, 'VAULT_SYNC_FOLDER_OPEN_FAILED')
        with patch('sys.platform', 'linux'):
            self.refused('open-target-folder', {'job_id': ok}, 'VAULT_SYNC_FOLDER_OPEN_FAILED')

    def test_the_web_route_knows_both_new_actions(self):
        web = (Path(__file__).resolve().parents[1] / 'src/omniforge/web.py').read_text(encoding='utf-8')
        self.assertIn('open-failed-folder|preview-cancel|open-target-folder|open-cancel|practice|open-obsidian)', web)


if __name__ == '__main__':
    unittest.main()
