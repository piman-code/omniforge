"""빌드 123: after a restart the finished save is still known ([볼트 폴더 열기], '지난 저장'), and a saved
folder or note opens in Obsidian. Folder, note and link always come from the server's own record."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from omniforge import convenience as c, vault_sync as vs


class Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name).resolve()
        self.vault = base / 'Notes'
        self.source, self.target = base / 'src', self.vault / '200-활동'
        self.source.mkdir(); (self.vault / '.obsidian').mkdir(parents=True); (self.target / '수업').mkdir(parents=True)
        (self.target / '수업' / '수업 계획.md').write_text('# 계획', encoding='utf-8')
        (self.target / '가.md').write_text('# 가', encoding='utf-8')
        self.app = type('App', (), {})()
        self.app.root = base / 'state'; self.app.root.mkdir()
        self.calls = []
        self.app._open_runner = lambda argv, **options: self.calls.append((argv, options)) or SimpleNamespace(returncode=0)
        self.service = vs.VaultSync(self.app)
        place = base / 'apps'; (place / 'Obsidian.app').mkdir(parents=True)
        self.place = place
        self.known(self.vault)

    def known(self, *vaults, installed=True):
        """Synthetic Obsidian install and vault list; the real ~/Library file is never read."""
        registry = self.place / 'obsidian.json'
        registry.write_text(json.dumps({'vaults': {'abc%d' % i: {'path': str(v)} for i, v in enumerate(vaults)}}))
        patcher = patch.multiple(c, OBSIDIAN_APPS=(str(self.place / ('Obsidian.app' if installed else 'none.app')),), OBSIDIAN_REGISTRY=str(registry))
        patcher.start(); self.addCleanup(patcher.stop)

    def record(self, job_id='a' * 32, state='finished', source=None, target=None, published=3, updated='2026-12-04T10:02:00+09:00', folder=None):
        """What a save left in app state (last-job.json of its folder pair)."""
        source, target = str(source or self.source), str(target or self.target)
        store = vs.Store(self.app.root, folder or vs.pair_id(source, target))
        store.record_last_job({'job_id': job_id, 'state': state, 'source_root': source, 'target_root': target, 'published': published,
                               'updated_at': updated, 'total': published, 'failed': 0, 'remaining': 0})
        return job_id

    def live(self, job_id='b' * 32, target=None, notes=('200-활동/수업/수업 계획.md',)):
        self.service.jobs[job_id] = {'id': job_id, 'target': target or self.target, 'published': [{'rel': 'x.pdf', 'note': n} for n in notes]}
        return job_id

    def refused(self, action, body, code):
        with self.assertRaises(vs.SyncError) as caught:
            self.service.operation(action, body)
        self.assertEqual(str(caught.exception), code)


class AfterRestart(Base):
    def test_the_recorded_finished_save_opens_its_folder_by_job_id_only(self):
        key, opened = self.record(), []
        run = lambda command, **options: opened.append(command) or SimpleNamespace(returncode=0)
        with patch('subprocess.run', run), patch('sys.platform', 'darwin'):
            self.assertEqual(self.service.operation('open-target-folder', {'job_id': key}), {'opened': True})
            self.assertEqual(opened, [['/usr/bin/open', '-b', 'com.apple.finder', str(self.target)]])
            self.refused('open-target-folder', {'job_id': key, 'target_root': '/'}, 'UNEXPECTED_FIELDS')
            self.refused('open-target-folder', {'job_id': 'c' * 32}, 'VAULT_SYNC_JOB_UNKNOWN')
            self.refused('open-target-folder', {}, 'VAULT_SYNC_JOB_UNKNOWN')
            self.assertEqual(len(opened), 1)

    def test_a_record_that_is_not_a_finished_save_of_its_own_pair_opens_nothing(self):
        other = Path(self.temp.name).resolve() / 'elsewhere'; other.mkdir()
        with patch('subprocess.run', lambda *a, **k: self.fail('nothing may be opened')), patch('sys.platform', 'darwin'):
            for state in ('stopped', 'interrupted', 'converting', 'publishing'):
                self.refused('open-target-folder', {'job_id': self.record('d' * 32, state=state)}, 'VAULT_SYNC_JOB_UNKNOWN')
            # A record placed in another pair's folder (its target does not belong to that folder's id).
            self.record('e' * 32, target=other, folder=vs.pair_id(str(self.source), str(self.target)))
            self.refused('open-target-folder', {'job_id': 'e' * 32}, 'VAULT_SYNC_JOB_UNKNOWN')
            self.record('f' * 32, target='relative/path', source='s2')
            self.refused('open-target-folder', {'job_id': 'f' * 32}, 'VAULT_SYNC_JOB_UNKNOWN')
            # The recorded folder is gone or became a link: refused as for a live job.
            gone = Path(self.temp.name).resolve() / 'gone'
            self.refused('open-target-folder', {'job_id': self.record('1' * 32, target=gone, source='s3')}, 'VAULT_SYNC_FOLDER_MISSING')
            link = Path(self.temp.name).resolve() / 'link'; link.symlink_to(self.target, target_is_directory=True)
            self.refused('open-target-folder', {'job_id': self.record('2' * 32, target=link, source='s4')}, 'VAULT_SYNC_FOLDER_MISSING')

    def test_recent_tells_the_newest_finished_save_without_a_path_or_a_link(self):
        self.assertIsNone(self.service.operation('recent', {})['last_finished'])
        other = Path(self.temp.name).resolve() / 'plain'; other.mkdir()
        self.record('a' * 32, published=3, updated='2026-12-04T10:02:00+09:00')
        self.record('b' * 32, target=other, source='s2', published=9, updated='2026-12-03T09:00:00+09:00')
        value = self.service.operation('recent', {})
        self.assertIsNone(value['last_job'])
        self.assertEqual(value['last_finished'], {'job_id': 'a' * 32, 'published': 3, 'updated_at': '2026-12-04T10:02:00+09:00',
                                                  'target_name': '200-활동', 'obsidian': {'openable': True, 'reason': None},
                                                  'notes': [], 'notes_more': 0})
        text = json.dumps(value, ensure_ascii=False)
        self.assertNotIn(str(self.target), text); self.assertNotIn('obsidian://', text)
        # A save that wrote no note is not offered.
        self.record('a' * 32, published=0, updated='2026-12-04T11:00:00+09:00')
        self.assertEqual(self.service.operation('recent', {})['last_finished'], None)
        self.record('a' * 32, published=3, updated='2026-12-04T10:02:00+09:00')
        # A stopped save is offered first ([이어하기]); since build 124 the finished one is told beside it.
        self.record('c' * 32, state='stopped', source='s3', target=other, updated='2026-12-01T09:00:00+09:00')
        value = self.service.operation('recent', {})
        self.assertEqual(value['last_job']['job_id'], 'c' * 32); self.assertEqual(value['last_finished']['job_id'], 'a' * 32)

    def finish(self, job_id='9' * 32, notes=('200-활동/수업/수업 계획.md', '200-활동/가.md'), state='finished'):
        """What the service itself writes when a save ends."""
        job = {'id': job_id, 'state': state, 'pair_id': vs.pair_id(str(self.source), str(self.target)), 'source': self.source,
               'target': self.target, 'items': {}, 'published': [{'rel': 'x%d.pdf' % i, 'note': n} for i, n in enumerate(notes)],
               'failed': [], 'remaining': ['left.pdf'] if state == 'stopped' else []}
        self.service._remember(job)
        return job_id

    def test_a_finished_save_keeps_its_notes_and_a_later_stopped_save_does_not_wipe_them(self):
        key = self.finish()
        store = vs.Store(self.app.root, vs.pair_id(str(self.source), str(self.target)))
        self.assertEqual(store.last_finished()['notes'], ['200-활동/수업/수업 계획.md', '200-활동/가.md'])
        self.finish('8' * 32, notes=(), state='stopped')            # the same two folders, stopped before any note
        self.assertEqual(store.last_job()['state'], 'stopped')
        value = self.service.operation('recent', {})
        self.assertEqual(value['last_job']['job_id'], '8' * 32)
        self.assertEqual((value['last_finished']['job_id'], value['last_finished']['notes'], value['last_finished']['notes_more']),
                         (key, ['200-활동/수업/수업 계획.md', '200-활동/가.md'], 0))
        self.assertNotIn(str(self.target), json.dumps(value['last_finished'], ensure_ascii=False))
        # After the restart nothing is held in memory: a note opens by its number in that record, the folder by the job.
        self.assertEqual(self.service.operation('open-obsidian', {'job_id': key, 'index': 0}), {'opened': True})
        self.assertIn('file=200-%ED%99%9C%EB%8F%99%2F%EC%88%98%EC%97%85%2F', self.calls[-1][0][-1])
        self.assertEqual(self.service.operation('open-obsidian', {'job_id': key}), {'opened': True})
        self.refused('open-obsidian', {'job_id': key, 'index': 2}, 'VAULT_SYNC_NOTE_UNKNOWN')
        self.refused('open-obsidian', {'job_id': key, 'index': 0, 'note': '/etc/hosts'}, 'UNEXPECTED_FIELDS')

    def test_a_recorded_note_that_left_the_vault_or_is_not_a_plain_file_is_not_opened(self):
        outside = Path(self.temp.name).resolve() / 'outside.md'; outside.write_text('x', encoding='utf-8')
        (self.target / 'link.md').symlink_to(outside)
        key = self.finish(notes=('../outside.md', '/etc/hosts', '200-활동/link.md', '200-활동/없음.md'))
        before = len(self.calls)
        for index in range(4):
            self.refused('open-obsidian', {'job_id': key, 'index': index}, 'VAULT_SYNC_NOTE_MISSING')
        self.assertEqual(len(self.calls), before)
        # A record whose note list was tampered with (not a list of text, or too long) gives no notes at all.
        store = vs.Store(self.app.root, vs.pair_id(str(self.source), str(self.target)))
        record = store.last_finished()
        for bad in ('200-활동/가.md', [1, 2], ['a.md'] * (vs.LAST_NOTES + 1)):
            store.record_last_job({**{k: v for k, v in record.items() if k != 'schema'}, 'notes': bad}, 'last-finished.json')
            self.assertEqual(self.service.operation('recent', {})['last_finished']['notes'], [])
            self.refused('open-obsidian', {'job_id': key, 'index': 0}, 'VAULT_SYNC_NOTE_UNKNOWN')

    def test_only_the_first_notes_are_kept_and_the_rest_is_counted(self):
        key = self.finish(notes=tuple('200-활동/n%d.md' % i for i in range(vs.LAST_NOTES + 7)))
        last = self.service.operation('recent', {})['last_finished']
        self.assertEqual((len(last['notes']), last['notes_more'], last['published']), (vs.LAST_NOTES, 7, vs.LAST_NOTES + 7))


class OpenObsidian(Base):
    def test_the_vault_folder_and_one_saved_note_open_from_the_job_record(self):
        key = self.live()
        self.assertEqual(self.service.operation('open-obsidian', {'job_id': key}), {'opened': True})
        self.assertEqual(self.service.operation('open-obsidian', {'job_id': key, 'index': 0}), {'opened': True})
        # Without a note number the first note this save wrote is shown (notes often sit in subfolders).
        self.assertEqual([call[0] for call in self.calls], [['/usr/bin/open', 'obsidian://open?vault=abc0&file=200-%ED%99%9C%EB%8F%99%2F%EC%88%98%EC%97%85%2F%EC%88%98%EC%97%85%20%EA%B3%84%ED%9A%8D.md'], ['/usr/bin/open', 'obsidian://open?vault=abc0&file=200-%ED%99%9C%EB%8F%99%2F%EC%88%98%EC%97%85%2F%EC%88%98%EC%97%85%20%EA%B3%84%ED%9A%8D.md']])
        self.assertTrue(all('shell' not in options for _, options in self.calls))
        # After a restart only the folder is known: the vault opens, a note index does not.
        done = self.record('a' * 32)
        self.assertEqual(self.service.operation('open-obsidian', {'job_id': done}), {'opened': True})
        self.assertEqual(self.calls[-1][0], ['/usr/bin/open', 'obsidian://open?vault=abc0&file=200-%ED%99%9C%EB%8F%99%2F%EA%B0%80.md'])   # the folder's own first note
        # A live save whose first note is gone still opens the folder.
        moved = self.live('e' * 32, notes=('200-활동/없음.md',))
        self.assertEqual(self.service.operation('open-obsidian', {'job_id': moved}), {'opened': True})
        self.assertEqual(self.calls[-1][0], ['/usr/bin/open', 'obsidian://open?vault=abc0&file=200-%ED%99%9C%EB%8F%99%2F%EA%B0%80.md']); self.calls.pop()
        self.refused('open-obsidian', {'job_id': done, 'index': 0}, 'VAULT_SYNC_NOTE_UNKNOWN')
        self.assertEqual(len(self.calls), 3)

    def test_the_screen_cannot_name_a_path_a_link_or_a_note_outside_the_list(self):
        key = self.live(notes=('200-활동/수업/수업 계획.md', '../밖.md', '/etc/hosts', '200-활동/없음.md', '200-활동/링크.md'))
        (self.target / '링크.md').symlink_to(self.target / '가.md')
        for extra in ({'path': '/'}, {'url': 'obsidian://open?vault=x'}, {'note': '가.md'}, {'target_root': '/'}):
            self.refused('open-obsidian', {'job_id': key, **extra}, 'UNEXPECTED_FIELDS')
        for index in (-1, 5, 1.0, '0', True, None):
            self.refused('open-obsidian', {'job_id': key, 'index': index}, 'VAULT_SYNC_NOTE_UNKNOWN')
        for index in (1, 2, 3, 4):
            self.refused('open-obsidian', {'job_id': key, 'index': index}, 'VAULT_SYNC_NOTE_MISSING')
        self.refused('open-obsidian', {'job_id': 'z' * 32}, 'VAULT_SYNC_JOB_UNKNOWN')
        self.assertEqual(self.calls, [])

    def test_a_vault_obsidian_does_not_know_is_not_opened_and_the_status_says_so(self):
        key = self.live()
        self.service.jobs[key].update(state='finished', queue_id='q', retried=False, items={}, mask_names=[], failed=[], error=None, new_versions=set(), remaining=[])
        self.assertEqual(self.service._job_view(self.service.jobs[key])['obsidian'], {'openable': True, 'reason': None})
        self.known(Path(self.temp.name).resolve() / 'another')
        self.assertEqual(self.service._job_view(self.service.jobs[key])['obsidian'], {'openable': False, 'reason': 'not_registered'})
        self.refused('open-obsidian', {'job_id': key}, 'VAULT_SYNC_OBSIDIAN_VAULT_NOT_REGISTERED')
        self.known(self.vault, installed=False)
        self.refused('open-obsidian', {'job_id': key}, 'VAULT_SYNC_OBSIDIAN_NOT_INSTALLED')
        plain = Path(self.temp.name).resolve() / 'plain'; plain.mkdir()
        self.known(self.vault)
        self.refused('open-obsidian', {'job_id': self.live('c' * 32, target=plain, notes=())}, 'VAULT_SYNC_OBSIDIAN_OUTSIDE_VAULT')
        self.assertEqual(self.calls, [])
        self.app._open_runner = lambda argv, **options: SimpleNamespace(returncode=1)
        self.refused('open-obsidian', {'job_id': key}, 'VAULT_SYNC_OBSIDIAN_OPEN_FAILED')
        gone = self.live('d' * 32, target=self.vault / '없음', notes=())
        self.refused('open-obsidian', {'job_id': gone}, 'VAULT_SYNC_FOLDER_MISSING')

    def test_the_other_tabs_link_still_opens_the_first_note(self):
        check = c.obsidian_check(self.target)
        self.assertEqual(check['url'], 'obsidian://open?vault=abc0&file=200-%ED%99%9C%EB%8F%99%2F%EA%B0%80.md')
        outside = c.obsidian_check(self.target, Path(self.temp.name).resolve() / 'src' / 'x.md')
        self.assertEqual((outside['openable'], outside['url']), (False, None))


if __name__ == '__main__':
    unittest.main()
