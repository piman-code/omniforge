"""변환하지 못한 문서 모으기: a save that ends with failures leaves source copies and a list note in the vault."""
import hashlib
import re
import sqlite3
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from omniforge import vault_sync as vs, vault_tidy
from omniforge import failed_folder as ff

sha = lambda data: hashlib.sha256(data).hexdigest()
STARTED = '2026-11-22T14:32:05+09:00'
STAMP = '2026-11-22 14시32분05초'


class Collect(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name).resolve()
        self.source, self.target = base / 'src', base / 'vault'
        (self.source / 'a/b').mkdir(parents=True)
        self.target.mkdir()
        self.docs = {'a/암호.pdf': b'secret pdf', 'a/b/느림.pdf': b'slow pdf', 'a/남음.hwp': b'left'}
        for rel, data in self.docs.items():
            (self.source / rel).write_bytes(data)
        app = type('App', (), {})()
        app.root = base / 'state'
        app.root.mkdir()
        self.service = vs.VaultSync(app)
        self.store = vs.Store(app.root, vs.pair_id(self.source, self.target))
        self.limits = patch.object(vs, 'failure_limits', return_value={'pdf_pages': 128})
        self.limits.start()

    def tearDown(self):
        self.limits.stop()
        self.temp.cleanup()

    def job(self, started=STARTED, **more):
        job = {'id': 'j' * 32, 'state': 'publishing', 'queue_id': 'q', 'pair_id': vs.pair_id(self.source, self.target),
               'source': self.source, 'target': self.target,
               'items': {rel: {'sha256': sha(data)} for rel, data in self.docs.items()}, 'new_versions': set(),
               'retry': set(), 'retried': False, 'mask_names': [], 'mask_body': True,
               'published': [], 'failed': [], 'remaining': [], 'error': None,
               'stop_requested': False, 'halt': False, 'started_at': started, 'collect_failed': True}
        job.update(more)
        return job

    def publish(self, job, rows):
        db = sqlite3.connect(':memory:', check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.executescript("CREATE TABLE library_items(job_id TEXT, relative_path TEXT, export_json TEXT, run_path TEXT,"
                         " profile_key TEXT, error TEXT); CREATE TABLE jobs(id TEXT, state TEXT, error TEXT);")
        for index, (rel, state, error) in enumerate(rows):
            db.execute('INSERT INTO library_items VALUES(?,?,NULL,NULL,NULL,NULL)', (f'J{index}', rel))
            db.execute('INSERT INTO jobs VALUES(?,?,?)', (f'J{index}', state, error))
        with patch('omniforge.library.load_binding', return_value={'config': {'output_root': '/unused'}}), \
                patch('omniforge.library.provenance_database', contextmanager(lambda queue: (yield db))):
            self.service._publish(job, Path('/unused'))
        return job

    FAILED = [('a/암호.pdf', 'failed', 'PASSWORD_REQUIRED'), ('a/b/느림.pdf', 'failed', 'LIBRARY_FILE_TIMEOUT')]

    def folder(self, name=STAMP):
        return self.target / vs.FAILED_FOLDER / name

    def test_failures_are_copied_and_listed_under_the_start_time(self):
        job = self.publish(self.job(), self.FAILED)
        self.assertEqual(job['state'], 'finished')
        self.assertEqual(job['failed_folder'], {'folder': f'{vs.FAILED_FOLDER}/{STAMP}', 'listed': 2, 'copied': 2,
                                                'earlier': 0, 'not_copied': 0, 'no_space': False})
        files = sorted(p.relative_to(self.folder()).as_posix() for p in self.folder().rglob('*') if p.is_file())
        self.assertEqual(files, [ff.NOTE, '원본/a/b/느림.pdf', '원본/a/암호.pdf'])
        for rel in ('a/암호.pdf', 'a/b/느림.pdf'):
            self.assertEqual((self.folder() / '원본' / rel).read_bytes(), self.docs[rel])
            self.assertEqual((self.source / rel).read_bytes(), self.docs[rel], 'the source is only read')
        note = (self.folder() / ff.NOTE).read_text()
        self.assertIn(f'저장을 시작한 시각: {STAMP}', note)
        self.assertIn('## 이번에 바꾸다 실패한 문서 (2개)', note)
        self.assertIn('- [ ] **암호.pdf** (폴더: a)', note)
        self.assertIn('암호가 걸린 문서예요', note)
        self.assertIn('정해진 시간 안에 변환을 끝내지 못했어요', note)
        self.assertIn('[느림.pdf](<' + ff.quote('원본/a/b/느림.pdf', safe='/.-_') + '>)', note)
        self.assertIn('개인정보를 가리지 않은 원본 그대로', note)
        self.assertIn(f'- 원본 폴더: {ff._plain(str(self.source))}', note)
        view = self.service._job_view(job)
        self.assertEqual(view['failed_folder']['copied'], 2)
        self.assertEqual(self.store.last_job()['failed_folder']['listed'], 2)

    def test_nothing_is_made_without_failures_or_with_the_box_cleared(self):
        self.publish(self.job(), [])
        off = self.publish(self.job(collect_failed=False), self.FAILED)
        self.assertEqual(len(off['failed']), 2)
        self.assertNotIn('failed_folder', off)
        self.assertFalse((self.target / vs.FAILED_FOLDER).exists())

    def test_a_version_copied_before_is_listed_with_its_earlier_place(self):
        self.publish(self.job(), self.FAILED)
        later = self.publish(self.job(started='2026-11-23T09:00:00+09:00'),
                             [('a/암호.pdf', 'deferred_failed', 'PASSWORD_REQUIRED'), ('a/b/느림.pdf', 'failed', 'CONVERTER_NONZERO_EXIT')])
        self.assertEqual((later['failed_folder']['copied'], later['failed_folder']['earlier']), (0, 2))
        folder = self.folder('2026-11-23 09시00분00초')
        self.assertEqual([p.name for p in folder.iterdir()], [ff.NOTE])
        note = folder.joinpath(ff.NOTE).read_text()
        self.assertIn('## 지난번에 실패해서 이번에는 다시 바꾸지 않은 문서 (1개)', note)
        self.assertIn('앞서 모은 곳에 있어요 → [\\_변환 못한 문서/2026-11-22 14시32분05초](<../../_%EB', note)
        from urllib.parse import unquote
        linked = re.findall(r'앞서 모은 곳에 있어요 → \[[^\]]*\]\(<([^>]*)>\)', note)
        self.assertEqual(sorted((folder / unquote(l)).resolve() for l in linked),
                         sorted((self.folder() / '원본' / rel).resolve() for rel in ('a/암호.pdf', 'a/b/느림.pdf')))
        self.assertIn('오류로 멈췄어요', note)

    def test_a_changed_source_or_a_removed_earlier_copy_is_copied_again(self):
        self.publish(self.job(), self.FAILED[:1])
        (self.source / 'a/암호.pdf').write_bytes(b'edited after the preview')
        again = self.job(started='2026-11-23T09:00:00+09:00')
        again['items']['a/암호.pdf'] = {'sha256': sha(b'another version seen by the preview')}
        self.publish(again, self.FAILED[:1])
        self.assertEqual(again['failed_folder']['copied'], 1)
        folder = self.folder('2026-11-23 09시00분00초')
        self.assertEqual((folder / '원본/a/암호.pdf').read_bytes(), b'edited after the preview')
        self.assertIn('미리보기 뒤에 원본이 바뀌었어요', (folder / ff.NOTE).read_text())

    def test_no_room_or_no_source_still_writes_the_list(self):
        (self.source / 'a/암호.pdf').rename(self.source / 'a/옮김.pdf')
        with patch.object(ff.shutil, 'disk_usage', return_value=type('U', (), {'free': 10})()):
            job = self.publish(self.job(), self.FAILED)
        self.assertEqual((job['state'], job['failed_folder']['copied'], job['failed_folder']['not_copied'],
                          job['failed_folder']['no_space']), ('finished', 0, 2, True))
        self.assertEqual([p.name for p in self.folder().iterdir()], [ff.NOTE])
        note = (self.folder() / ff.NOTE).read_text()
        self.assertIn('남은 공간이 부족해서 사본을 만들지 못했어요', note)
        self.assertIn('원본 파일을 읽지 못해서 사본을 만들지 못했어요', note)

    def test_an_existing_folder_of_the_same_time_is_left_untouched(self):
        self.folder().mkdir(parents=True)
        (self.folder() / '내 메모.md').write_text('mine')
        job = self.publish(self.job(), self.FAILED[:1])
        self.assertEqual(job['failed_folder']['folder'], f'{vs.FAILED_FOLDER}/{STAMP}_2')
        self.assertEqual([p.name for p in self.folder().iterdir()], ['내 메모.md'])
        self.assertTrue((self.folder(STAMP + '_2') / ff.NOTE).is_file())

    def test_a_stopped_save_counts_what_is_left_without_copying_it(self):
        job = self.publish(self.job(), self.FAILED[:1] + [('a/남음.hwp', 'waiting', None)])
        self.assertEqual((job['state'], job['remaining'], job['failed_folder']['listed']), ('stopped', ['a/남음.hwp'], 1))
        self.assertFalse((self.folder() / '원본/a/남음.hwp').exists())
        self.assertIn('## 멈춰서 아직 시도하지 않은 문서 (1개)', (self.folder() / ff.NOTE).read_text())

    def test_collecting_that_fails_never_changes_the_save_result(self):
        with patch.object(ff, 'collect', side_effect=OSError('disk')):
            job = self.publish(self.job(), self.FAILED)
        self.assertEqual((job['state'], len(job['failed']), job['failed_folder_error']), ('finished', 2, 'OSError'))

    def test_listed_names_are_hidden_in_the_note_but_the_copy_keeps_its_name(self):
        rel = 'a/김가상 [생활] <기록>_1.hwp'
        self.docs[rel] = b'record'
        (self.source / rel).write_bytes(b'record')
        self.publish(self.job(mask_names=['김가상']), [(rel, 'failed', 'CONVERTER_NONZERO_EXIT')])
        note = (self.folder() / ff.NOTE).read_text()
        self.assertNotIn('김가상', note)
        self.assertIn(r'- [ ] **김○상 \[생활\] \<기록\>\_1.hwp** (폴더: a)', note)
        from urllib.parse import unquote
        linked = re.search(r'원본 사본: \[[^\n]*\]\(<([^>]*)>\)', note).group(1)
        self.assertEqual((self.folder() / unquote(linked)).read_bytes(), b'record')

    def test_the_document_an_automatic_continue_tries_again_is_not_kept_yet(self):
        rows = [('a/암호.pdf', 'failed', 'LIBRARY_MEMORY_BUDGET_EXCEEDED'), ('a/남음.hwp', 'waiting', None)]
        job = self.publish(self.job(stop_reason='LIBRARY_MEMORY_BUDGET_EXCEEDED'), rows)
        self.assertEqual((job['state'], len(job['failed'])), ('stopped', 1))
        self.assertNotIn('failed_folder', job)
        self.assertFalse((self.target / vs.FAILED_FOLDER).exists())
        # Another failure of the same stopped run is kept; so is everything once the user pressed stop.
        mixed = self.publish(self.job(stop_reason='LIBRARY_MEMORY_BUDGET_EXCEEDED'), rows + [('a/b/느림.pdf', 'failed', 'PASSWORD_REQUIRED')])
        self.assertEqual((len(mixed['failed']), mixed['failed_folder']['listed']), (2, 1))
        self.assertFalse((self.folder() / '원본/a/암호.pdf').exists())
        pressed = self.publish(self.job(started='2026-11-23T09:00:00+09:00', stop_reason='LIBRARY_MEMORY_BUDGET_EXCEEDED', stop_requested=True), rows)
        self.assertEqual(pressed['failed_folder']['listed'], 1)

    def test_a_failed_write_is_told_apart_from_an_unreadable_source(self):
        real, calls = ff.os.fsync, []
        def fsync(fd):  # the copy's own fsync fails (disk full); the list note written afterwards succeeds
            calls.append(fd)
            if len(calls) == 1:
                raise OSError(28, 'No space left on device')
            return real(fd)
        whole = ff.collect
        def collect(*args):
            with patch.object(ff.os, 'fsync', fsync):
                return whole(*args)
        with patch.object(ff, 'collect', collect):
            job = self.publish(self.job(), self.FAILED[:1])
        self.assertIn('볼트에 사본을 쓰다가 실패했어요', (self.folder() / ff.NOTE).read_text())
        self.assertEqual((job['failed_folder']['copied'], job['failed_folder']['not_copied']), (0, 1))

    def test_a_symlinked_source_is_not_followed(self):
        (self.source / 'a/암호.pdf').unlink()
        (self.source / 'a/암호.pdf').symlink_to(self.source / 'a/남음.hwp')
        job = self.publish(self.job(), self.FAILED[:1])
        self.assertEqual((job['failed_folder']['copied'], job['failed_folder']['not_copied']), (0, 1))

    def test_inside_a_vault_the_folder_sits_in_the_chosen_folder(self):
        (self.target / '.obsidian').mkdir()
        inner = self.target / '2024 업무'
        inner.mkdir()
        job = self.job(target=inner)
        job['pair_id'] = vs.pair_id(self.source, inner)
        self.publish(job, self.FAILED[:1])
        self.assertEqual(job['failed_folder']['folder'], f'{vs.FAILED_FOLDER}/{STAMP}')
        self.assertTrue((inner / vs.FAILED_FOLDER / STAMP / '원본/a/암호.pdf').is_file())

    def test_the_vault_index_and_tidy_skip_the_folder(self):
        self.publish(self.job(), self.FAILED)
        (self.target / '수업').mkdir()
        index = vs.index_vault(self.target)
        self.assertEqual((index['folders'], index['stamps']), (['수업'], []))
        files, folders, dotted, links = vault_tidy.walk(self.target)
        self.assertEqual((files, folders), ({}, ['수업']))

    def test_open_shows_only_the_folder_the_job_recorded(self):
        job = self.publish(self.job(), self.FAILED[:1])
        self.service.jobs[job['id']] = job
        opened = []
        run = lambda command, **options: opened.append(command) or type('R', (), {'returncode': 0})()
        with patch('subprocess.run', run), patch('sys.platform', 'darwin'):
            self.assertEqual(self.service.operation('open-failed-folder', {'job_id': job['id']}), {'opened': True})
            self.assertEqual(opened, [['/usr/bin/open', str(self.folder())]])
            for body, code in (({'job_id': 'x' * 32}, 'VAULT_SYNC_JOB_UNKNOWN'), ({'job_id': job['id'], 'path': '/'}, 'UNEXPECTED_FIELDS')):
                with self.assertRaises(vs.SyncError) as caught:
                    self.service.operation('open-failed-folder', body)
                self.assertEqual(str(caught.exception), code)
            # Moved away, or a link put in its place: nothing is opened.
            self.folder().rename(self.target / '옮김')
            for prepare in (lambda: None, lambda: self.folder().symlink_to(self.source, target_is_directory=True)):
                prepare()
                with self.assertRaises(vs.SyncError) as caught:
                    self.service.operation('open-failed-folder', {'job_id': job['id']})
                self.assertEqual(str(caught.exception), 'VAULT_SYNC_FOLDER_MISSING')
            linked = dict(job, id='l' * 32, target=self.target.parent / '링크 볼트')
            linked['target'].symlink_to(self.target, target_is_directory=True)
            self.service.jobs[linked['id']] = linked
            (self.target / '옮김').rename(self.target / vs.FAILED_FOLDER / '되돌림')
            linked['failed_folder'] = dict(job['failed_folder'], folder=f'{vs.FAILED_FOLDER}/되돌림')
            with self.assertRaises(vs.SyncError) as caught:  # the target itself turned into a link
                self.service.operation('open-failed-folder', {'job_id': linked['id']})
            self.assertEqual(str(caught.exception), 'VAULT_SYNC_FOLDER_MISSING')
            none = self.job()
            none['id'] = 'n' * 32
            self.service.jobs[none['id']] = none
            with self.assertRaises(vs.SyncError) as caught:
                self.service.operation('open-failed-folder', {'job_id': none['id']})
            self.assertEqual(str(caught.exception), 'VAULT_SYNC_FOLDER_MISSING')
            self.assertEqual(len(opened), 1)
        with patch('subprocess.run', lambda command, **options: type('R', (), {'returncode': 1})()), patch('sys.platform', 'darwin'):
            ok = self.publish(self.job(started='2026-11-24T09:00:00+09:00'), self.FAILED[1:])
            ok['id'] = 'k' * 32
            self.service.jobs[ok['id']] = ok
            with self.assertRaises(vs.SyncError) as caught:
                self.service.operation('open-failed-folder', {'job_id': ok['id']})
            self.assertEqual(str(caught.exception), 'VAULT_SYNC_FOLDER_OPEN_FAILED')

    def test_start_takes_only_a_boolean_choice(self):
        with self.assertRaises(vs.SyncError):
            self.service.operation('start', {'preview_id': 'x', 'selected': [], 'collect_failed': 'yes'})


class Wording(unittest.TestCase):
    def test_every_converter_code_the_screen_explains_has_a_sentence_here(self):
        script = (Path(vs.__file__).parent / 'web_static/vault_sync.js').read_text()
        block = re.search(r'const FAILURE_REASON_CAUSE = \{(.*?)\};', script, re.S).group(1)
        block = '\n'.join(line.split('//')[0] for line in block.splitlines())
        screen = dict(re.findall(r"([A-Z][A-Z0-9_]+):'([a-z]+)'", block))
        self.assertGreater(len(screen), 40)
        self.assertEqual(ff.REASON_CAUSE, screen)
        self.assertEqual(set(ff.REASON_CAUSE.values()) - set(ff.CAUSES), set())
        for cause in ff.CAUSES.values():
            self.assertTrue(cause({}) and cause({'pdf_pages': 128, 'pdf_bytes': 2**26, 'package_bytes': 2**26, 'source_bytes': 2**30}))

    def test_unknown_codes_keep_their_code_and_save_errors_say_so(self):
        self.assertIn('(원인 코드: NEW_CONVERTER_CODE)', ff.reason_text('VAULT_SYNC_CONVERSION_FAILED', 'NEW_CONVERTER_CODE'))
        self.assertNotIn('원인 코드', ff.reason_text('VAULT_SYNC_CONVERSION_FAILED'))
        self.assertIn('원본 파일이 바뀌어서', ff.reason_text('VAULT_SYNC_SOURCE_CHANGED'))
        self.assertIn('(원인 코드: VAULT_SYNC_WRITE_MISMATCH)', ff.reason_text('VAULT_SYNC_WRITE_MISMATCH'))
        self.assertIn('한도(128쪽)', ff.reason_text('X', 'PDF_SOURCE_ADMISSION_PAGE_LIMIT', {'pdf_pages': 128}))
        self.assertEqual(ff.folder_stamp('2026-11-22T14:32:05+09:00'), STAMP)
        self.assertRegex(ff.folder_stamp(None), r'\d{4}-\d\d-\d\d \d\d시\d\d분\d\d초\Z')


if __name__ == '__main__':
    unittest.main()
