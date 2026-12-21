"""MD tab (QA 2026-10-21, high 6 and 8): the screen the teacher last saw comes back after a restart, and a name
collision holds only the renames that would meet, never a note that keeps its name.
Synthetic folders and state only; no operating app, backups or user documents."""
from pathlib import Path
import re
import unittest
import test_note_operations as old
from omniforge import markdown_batch as mb

SRC = Path(__file__).resolve().parents[1] / 'src/omniforge'
ID = 'a' * 32
SETTINGS = {'mode': 'replace', 'rules': [{'operation': 'replace', 'query': '이름 가리기', 'replacement': '(이름)', 'ignore_whitespace': False}],
            'bundleId': 'b' * 32, 'find': '쓰다 만', 'replace': '', 'whitespace': False, 'protect': True}


class Synthetic(unittest.TestCase):
    """The synthetic app and folder helpers of test_note_operations, without re-running its tests."""
    setUp, tearDown, write, call, batch, review = (old.NotesTests.setUp, old.NotesTests.tearDown, old.NotesTests.write,
                                                    old.NotesTests.call, old.NotesTests.batch, old.NotesTests.review)


class ViewStore(Synthetic):
    def store(self, op, **body): return self.app.markdown_batch.dispatch(op, body)

    def test_last_screen_round_trips_and_survives_a_restart(self):
        self.assertEqual(self.store('view-load', tab='md'), {'tab': 'md', 'view': None})
        self.store('view-save', tab='md', job_id=ID, live=False, folder=str(self.source), settings=SETTINGS)
        # A restart is a new server on the same state folder.
        self.app.markdown_batch.close(); self.app.markdown_batch = mb.BatchWorkspace(self.app.root / 'markdown-batch', forbidden_outputs=[self.app.root])
        view = self.store('view-load', tab='md')['view']
        self.assertEqual((view['job_id'], view['live'], view['folder'], view['settings']), (ID, False, str(self.source), SETTINGS))
        self.assertIsNone(self.store('view-load', tab='mask')['view'], 'the other tab keeps its own record')

    def test_privacy_tab_view_and_clearing(self):
        mask = {'types': ['phone', 'name'], 'literal': '', 'schools': '', 'nameStyle': 'middle', 'maskStyle': 'type', 'maskAll': False, 'protect': True, 'names': ['김가상']}
        self.store('view-save', tab='mask', job_id='', live=False, folder='', settings=mask)
        self.assertEqual(self.store('view-load', tab='mask')['view']['settings'], mask)
        self.store('view-save', tab='md', job_id='', live=False, folder='', settings={**SETTINGS, 'rules': []})
        self.assertEqual(self.store('view-load', tab='md')['view']['settings']['rules'], [], 'an emptied rule list is a saved choice too')

    def test_inputs_that_do_not_fit_still_record_the_screen(self):
        self.store('view-save', tab='md', job_id=ID, live=False, folder='', settings=None)
        self.assertEqual(self.store('view-load', tab='md')['view']['settings'], None)

    def test_invalid_views_are_refused(self):
        bad = [dict(tab='ai'), dict(job_id='x'), dict(live='yes'), dict(folder=3), dict(settings={**SETTINGS, 'mode': 'mask'}),
               dict(settings={**SETTINGS, 'rules': [{'operation': 'mask', 'pattern_kind': 'phone'}]}), dict(settings={**SETTINGS, 'find': 'x' * 5000}),
               dict(settings={**SETTINGS, 'extra': 1}), dict(tab='mask', settings={'types': ['nope']}), dict(live=True, job_id='')]
        for change in bad:
            with self.subTest(change=change), self.assertRaises(Exception):
                self.store('view-save', **{'tab': 'md', 'job_id': ID, 'live': True, 'folder': '', 'settings': SETTINGS, **change})
        self.assertIsNone(self.store('view-load', tab='md')['view'], 'nothing half-saved')

    def test_route_and_body_size_cover_the_view_store(self):
        web = (SRC / 'web.py').read_text()
        route = re.search(r"/api/markdown-batch/\(([a-z|-]+)\)', path\)", web)[1].split('|')
        self.assertTrue({'view-save', 'view-load'} <= set(route))
        self.assertIn("'/api/markdown-batch/view-save'", web, 'a privacy name list fits in one saved view')


class CollisionHolds(Synthetic):
    """1학기 계획 → 2학기 계획 meets the note already called 2학기 계획: only the rename is held."""
    def setUp(self):
        super().setUp(); self.app._note_backup_root = self.root / 'synthetic-private-backups'; self.app._note_backup_root.mkdir(mode=0o700)

    def data(self):
        self.write('수업/1학기 계획.md', '1학기 계획\n')
        self.write('수업/2학기 계획.md', '지난 1학기 정리\n')
        self.write('수업/평가.md', '1학기 평가\n')

    def plan(self, mode, folders):
        self.data()
        rules = [{'operation': 'replace', 'query': '1학기', 'replacement': '2학기', 'ignore_whitespace': False}]
        return self.call('rename-preview', job_id=self.batch(rules), include_body=True, include_filenames=True, include_folders=folders, save_mode=mode)

    def check(self, p):
        by = {c['path']: c for c in p['candidates']}
        self.assertEqual(by['수업/1학기 계획.md']['reason'], 'NAME_COLLISION')
        self.assertTrue(by['수업/1학기 계획.md']['blocked'])
        for path in ('수업/2학기 계획.md', '수업/평가.md'):
            self.assertFalse(by[path]['blocked'], path + ' keeps its name, so its body change goes ahead')
            self.assertTrue(by[path]['selectable'])
        return by

    def test_replace_tree_holds_only_the_rename(self):
        self.check(self.plan('replace', True))

    def test_copy_holds_only_the_rename(self):
        self.check(self.plan('copy', False))

    def test_held_rename_never_overwrites_the_note_it_meets(self):
        p = self.plan('replace', True); before = (self.source / '수업/2학기 계획.md').read_text()
        ids = [c['id'] for c in p['candidates'] if c['selectable'] and not c['blocked']]
        ids, r = self.review(p, ids)
        self.call('apply', preview_id=p['preview_id'], fingerprint=p['fingerprint'], selected_ids=ids,
                  selection_fingerprint=r['selection_fingerprint'], confirm_references=True, confirm_replace=True)
        self.assertEqual((self.source / '수업/1학기 계획.md').read_text(), '1학기 계획\n', 'the held note is untouched')
        self.assertEqual((self.source / '수업/2학기 계획.md').read_text(), before.replace('1학기', '2학기'))
        self.assertEqual((self.source / '수업/평가.md').read_text(), '2학기 평가\n')


if __name__ == '__main__':
    unittest.main()
