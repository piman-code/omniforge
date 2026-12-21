"""② 개인정보 가리기 as one tab (4단위, 2026-11-03): automatic mask rules and the teacher's own find/replace/delete
rules go through one preview, one original apply with a backup, and one undo; an undone preview is not applied again.
The merged screen record is saved and read back, and both records from before the merge (an MD-tab record and a
privacy-tab record) still load. A saved rule set of one kind loads unchanged. Synthetic folders and state only."""
import time
import unittest
from pathlib import Path
import test_note_operations as fixtures
import test_md_original_apply
from omniforge import markdown_batch as mb, note_path_transaction as tx, workspace_tools as w

PHONE = {'mode': 'mask', 'pattern_kind': 'phone', 'needle': '', 'mask_style': 'type'}
TERM = {'query': '1학기', 'replacement': '2학기', 'operation': 'replace'}
NOTE = '# 1학기 연락처\n담임 010-1234-5678\n1학기 상담 안내\n'
ID = 'a' * 32
TERM_SAVED = {**TERM, 'ignore_whitespace': False}  # the server keeps the typed rule in its canonical form
MD_RECORD = {'mode': 'replace', 'rules': [TERM_SAVED], 'bundleId': '', 'find': '쓰다 만', 'replace': '', 'whitespace': False, 'protect': True}
MASK_RECORD = {'types': ['phone', 'name'], 'literal': '', 'phrases': '', 'schools': '', 'nameStyle': 'middle', 'maskStyle': 'type', 'maskAll': False, 'protect': True, 'names': ['김가상']}
MERGED_RECORD = {**MASK_RECORD, **{k: v for k, v in MD_RECORD.items() if k != 'protect'}}


class MergedTabApplyTests(unittest.TestCase):
    tearDown = fixtures.NotesTests.tearDown
    write = fixtures.NotesTests.write
    call = fixtures.NotesTests.call
    batch = fixtures.NotesTests.batch
    review = fixtures.NotesTests.review
    start = test_md_original_apply.MarkdownOriginalApplyTests.start

    def setUp(self):
        fixtures.NotesTests.setUp(self)
        self.app._note_backup_root = self.root / 'synthetic-private-backups'
        self.app._note_backup_root.mkdir(mode=0o700)
        self.write('명단/연락처.md', NOTE)
        self.write('명단/관련 없음.md', '바꿀 내용 없음\n')

    # The same request ② sends: body, file names and folder names, original location, backup on.
    def plan(self, job_id, **extra):
        args = dict(job_id=job_id, include_body=True, include_filenames=True, include_folders=True, save_mode='replace', create_backup=True)
        args.update(extra)
        return self.call('rename-preview', **args)

    def test_mixed_rules_preview_copy_original_apply_and_undo(self):
        manager = self.app.markdown_batch
        key = self.batch([PHONE, TERM])
        status = manager.status(key)
        self.assertEqual((status['included_matches'], status['semantics']), (3, 'mask_rules_then_user_rules_no_cascade'))
        # 1. A copy next to the originals: both groups applied, originals untouched.
        manager.apply(key, status['fingerprint'], save_mode='copy', suffix='_사본', include_assets=False)
        for _ in range(1000):
            if manager.status(key)['state'] not in ('queued', 'validating', 'applying'): break
            time.sleep(.005)
        self.assertEqual(manager.status(key)['state'], 'completed')
        self.assertEqual((self.source / '명단/연락처_사본.md').read_text(), '# 2학기 연락처\n담임 010-****-****\n2학기 상담 안내\n')
        self.assertEqual((self.source / '명단/연락처.md').read_text(), NOTE)
        (self.source / '명단/연락처_사본.md').unlink()
        # 2. The originals through the notes review (one preview, one apply, backup on).
        before = tx.snapshot(self.source)
        key = self.batch([PHONE, TERM])
        plan = self.plan(key)
        self.assertEqual({c['path'] for c in plan['candidates'] if c['selectable']}, {'명단/연락처.md'})
        result = self.start(plan)
        self.assertEqual(result['state'], 'completed', result)
        self.assertEqual((self.source / '명단/연락처.md').read_text(), '# 2학기 연락처\n담임 010-****-****\n2학기 상담 안내\n')
        self.assertEqual((self.source / '명단/관련 없음.md').read_text(), '바꿀 내용 없음\n')
        backup = Path(result['result']['backup']['path'])
        self.assertTrue(backup.is_relative_to(self.app._note_backup_root))
        self.assertEqual(set(test_md_original_apply.kept(tx.snapshot(backup))['files']), {'명단/연락처.md'})
        # 3. Undo brings the folder back exactly; the undone preview cannot be applied again.
        record = next(r for r in self.call('recovery-list')['records'] if r['preview_id'] == plan['preview_id'])
        self.assertTrue(record['can_rollback'])
        self.assertEqual(self.call('recover', preview_id=plan['preview_id'], recovery_action='rollback', confirm=True)['state'], 'rolled_back')
        self.assertEqual(test_md_original_apply.kept(tx.snapshot(self.source)), test_md_original_apply.kept(before))
        with self.assertRaisesRegex(Exception, 'PREVIEW_UNDONE'):
            self.plan(key)

    def test_a_typed_rule_alone_and_mask_rules_alone_still_work_the_same_way(self):
        for rules, semantics, expected in (([TERM], 'original_source_first_rule_wins_no_cascade', '# 2학기 연락처\n담임 010-1234-5678\n2학기 상담 안내\n'),
                                           ([PHONE], 'selected_mask_union_full_coverage_no_cascade', '# 1학기 연락처\n담임 010-****-****\n1학기 상담 안내\n')):
            with self.subTest(rules=rules):
                (self.source / '명단/연락처.md').write_text(NOTE)
                key = self.batch(rules)
                self.assertEqual(self.app.markdown_batch.status(key)['semantics'], semantics, 'one-group jobs keep their earlier semantics')
                self.assertEqual(self.start(self.plan(key))['state'], 'completed')
                self.assertEqual((self.source / '명단/연락처.md').read_text(), expected)


class MergedRecordsTests(unittest.TestCase):
    setUp, tearDown = fixtures.NotesTests.setUp, fixtures.NotesTests.tearDown

    def store(self, op, **body): return self.app.markdown_batch.dispatch(op, body)

    def test_merged_record_round_trips_under_the_privacy_key(self):
        self.store('view-save', tab='mask', job_id=ID, live=False, folder='/synthetic/볼트', settings=MERGED_RECORD)
        view = self.store('view-load', tab='mask')['view']
        self.assertEqual(view['settings'], MERGED_RECORD)
        self.assertEqual(self.store('view-load', tab='md')['view'], None, 'nothing new is written under the old MD key')

    def test_both_records_from_before_the_merge_still_load(self):
        self.store('view-save', tab='md', job_id='', live=False, folder='/synthetic/정리', settings=MD_RECORD)
        self.store('view-save', tab='mask', job_id=ID, live=False, folder='/synthetic/볼트', settings=MASK_RECORD)
        md, mask = self.store('view-load', tab='md')['view'], self.store('view-load', tab='mask')['view']
        self.assertEqual((md['folder'], md['settings']), ('/synthetic/정리', MD_RECORD))
        self.assertEqual((mask['folder'], mask['settings']), ('/synthetic/볼트', MASK_RECORD))
        self.assertTrue(mask['updated'] >= md['updated'], 'the screen takes the newer one for folder and job')

    def test_merged_record_keeps_the_typed_list_free_of_mask_rules(self):
        bad = [{**MERGED_RECORD, 'rules': [PHONE]}, {**MERGED_RECORD, 'mode': 'mask'}, {**MERGED_RECORD, 'types': ['nope']},
               {k: v for k, v in MERGED_RECORD.items() if k != 'find'}, {**MERGED_RECORD, 'extra': 1}]
        for settings in bad:
            with self.subTest(settings=settings), self.assertRaises(Exception):
                self.store('view-save', tab='mask', job_id='', live=False, folder='', settings=settings)
        self.assertIsNone(self.store('view-load', tab='mask')['view'])

    def test_a_rule_set_of_one_kind_or_mixed_loads_unchanged(self):
        for name, rules in (('문구만', [TERM]), ('가리기만', [PHONE]), ('섞임', [PHONE, TERM])):
            saved = self.store('rules-save', name=name, rules=rules)
            loaded = self.store('rules-load', id=saved['id'])
            self.assertEqual([r['operation'] for r in loaded['rules']], [r.get('operation', 'mask') if 'mode' in r else r['operation'] for r in rules], name)
        self.assertEqual({item['name'] for item in self.store('rules-list', offset=0, limit=100)['items']}, {'문구만', '가리기만', '섞임'})

    def test_both_recent_folder_keys_stay_readable(self):
        for tab in ('md', 'mask'):
            self.assertEqual(w.workspace_tools_operation(self.app, 'folders/recent', {'tab': tab}), {'tab': tab, 'paths': []})


if __name__ == '__main__':
    unittest.main()
