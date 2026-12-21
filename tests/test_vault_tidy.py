"""볼트 정리하기(보강 C): 노트가 가리키는 흩어진 그림·첨부를 `_images`/`_attachments`로 모은다. 합성 볼트만 쓴다.

5-가: 미리보기는 읽기만 한다. 5-나: 적힌 표기 그대로 링크를 고치며 되돌리기로 원상복구된다.
5-다: 적용은 볼트 전체가 아니라 미리보기의 파일 N개를 제자리에서 옮기고(rename) 노트 M개만 백업한 뒤 바꾸는 거래 일지(vault-tidy-v1)다.
"""
import hashlib, os, tempfile, unicodedata, unittest, unittest.mock
from pathlib import Path
from test_note_operations import App
from omniforge import vault_tidy as vt, workspace_tools as w

NFD = lambda s: unicodedata.normalize('NFD', s)
PLAN = ('﻿# 계획\n![](계획%20자료/그림%201.png)\n![그림](<계획 자료/그림 1.png> "제목")\n[자료](계획%20자료/자료.pdf)\n![[도표.png|300]]\n[[수업/표.xlsx|표]]\n'
        '```\n![](계획%20자료/그림%201.png)\n![[도표.png]]\n```\n`[[수업/표.xlsx]]` 는 코드\n')


class VaultTidyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='vault-tidy-'); self.root = Path(self.temp.name).resolve(); self.app = App(self.root)
        self.app._note_backup_root = self.root / 'synthetic-private-backups'; self.app._note_backup_root.mkdir(mode=0o700)
        self.vault = self.root / 'vault'; self.vault.mkdir()
        self.write('.obsidian/app.json', '{}'); self.write('.obsidian/plugins/x/main.js', 'x'); self.write('.trash/옛.png', b'OLD')
        self.write('수업/계획.md', PLAN)
        self.write('수업/계획 자료/그림 1.png', b'PNG1'); self.write('수업/계획 자료/자료.pdf', b'PDF'); self.write('수업/도표.png', b'PNG2'); self.write('수업/표.xlsx', b'XLSX')
        self.write('수업/아무도.png', b'LONELY')
        self.write('_images/기존.png', b'KEPT'); self.write('_images/수업/계획 자료/그림 1.png', b'TAKEN')
        self.write('메모/노트.md', '# 노트\n![](../수업/계획%20자료/그림%201.png)\n![](../_images/기존.png)\n![](../수업/없는.png)\n')
        self.write('수업/참고.md', '# 참고\n![](<' + NFD('계획 자료/그림 1.png') + '>)\n')
    def tearDown(self): self.app.markdown_batch.close(); self.temp.cleanup()
    def write(self, name, value):
        p = self.vault / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(value if isinstance(value, bytes) else value.encode())
    def bytes(self):
        return {p.relative_to(self.vault).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(self.vault.rglob('*')) if p.is_file()}
    def preview(self, target='수업'):
        return w.workspace_tools_operation(self.app, 'notes/vault-tidy-preview', {'target_root': str(self.vault / target)})
    def rows(self, p): return {r['path']: r for r in p['moves']}

    def test_preview_lists_moves_destinations_note_and_link_counts_without_writing(self):
        before = self.bytes(); p = self.preview(); rows = self.rows(p)
        self.assertEqual(self.bytes(), before, 'a preview writes nothing')
        self.assertEqual((p['vault_root'], p['target_root'], p['read_only']), (str(self.vault), str(self.vault / '수업'), True))
        self.assertEqual(set(rows), {'수업/계획 자료/그림 1.png', '수업/계획 자료/자료.pdf', '수업/도표.png', '수업/표.xlsx'})
        picture = rows['수업/계획 자료/그림 1.png']
        self.assertEqual((picture['destination'], picture['kind'], picture['renamed'], picture['notes'], picture['links']),
                         ('_images/수업/계획 자료/그림 1 (1).png', 'image', True, 3, 4), 'a taken name is avoided with a suffix and counted per note and link')
        self.assertEqual((rows['수업/계획 자료/자료.pdf']['destination'], rows['수업/계획 자료/자료.pdf']['kind']), ('_attachments/수업/계획 자료/자료.pdf', 'attachment'))
        self.assertEqual((rows['수업/도표.png']['destination'], rows['수업/도표.png']['links']), ('_images/수업/도표.png', 1), 'a bare wiki embed still points at the file')
        self.assertEqual(rows['수업/표.xlsx']['destination'], '_attachments/수업/표.xlsx')
        self.assertEqual((p['move_count'], p['note_count'], p['link_count'], p['renamed_count']), (4, 3, 6, 1), 'links inside code never count')
        self.assertEqual(sorted(p['new_folders']), ['_attachments', '_attachments/수업', '_attachments/수업/계획 자료'])
        excluded = {x['path']: x['reason'] for x in p['excluded']}
        self.assertEqual(excluded, {'.obsidian/': 'dot_folder', '.trash/': 'dot_folder', '수업/아무도.png': 'no_note_links', '_images/기존.png': 'already_in_place',
                                    '_images/수업/계획 자료/그림 1.png': 'already_in_place'})
        self.assertEqual(p['excluded_counts'], {'dot_folder': 2, 'no_note_links': 1, 'already_in_place': 2})
        self.assertEqual(p['apply_blockers'], []); self.assertTrue(p['apply_allowed'])
        self.assertTrue((self.root / 'state/note-operations' / p['preview_id'] / vt.RECORD).is_file(), 'the preview record is kept for the apply to check')

    def test_folder_scope_moves_only_files_in_the_chosen_folder_and_still_fixes_links_from_other_folders(self):
        """2026-11-15: a preview from Notes/2025 planned moves across the whole vault, other top folders included."""
        self.write('메모/사진.png', b'MEMO'); self.write('메모/사진 노트.md', '![](사진.png)\n')
        whole = self.rows(self.preview())
        self.assertIn('메모/사진.png', whole, 'without a scope the whole vault is planned, as before')
        p = w.workspace_tools_operation(self.app, 'notes/vault-tidy-preview', {'target_root': str(self.vault / '수업'), 'scope': 'folder'})
        rows = self.rows(p)
        self.assertEqual(set(rows), set(whole) - {'메모/사진.png'})
        self.assertEqual({x['path']: x['reason'] for x in p['excluded']}.get('메모/사진.png'), 'outside_scope')
        self.assertEqual(p['scope'], '수업')
        # 메모/노트.md (outside the folder) points at a file inside it: that note is still rewritten, or its link would break.
        self.assertEqual(rows['수업/계획 자료/그림 1.png']['notes'], 3)
        record = vt.load(self.app, {'preview_id': p['preview_id'], 'fingerprint': p['fingerprint']})[1]
        self.assertIn('메모/노트.md', record['rewrites'])
        root = w.workspace_tools_operation(self.app, 'notes/vault-tidy-preview', {'target_root': str(self.vault), 'scope': 'folder'})
        self.assertEqual((set(self.rows(root)), root['scope']), (set(whole), None), 'the vault root itself is the whole vault')
        with self.assertRaisesRegex(ValueError, 'SCOPE_INVALID'):
            w.workspace_tools_operation(self.app, 'notes/vault-tidy-preview', {'target_root': str(self.vault / '수업'), 'scope': 'all'})

    def test_preview_job_reports_progress_and_ends_with_the_same_preview(self):
        import time
        seen = []
        real = vt.analyze
        def watched(*a, **k):
            outer = k['progress']; k['progress'] = lambda *x: (seen.append(x), outer(*x))
            return real(*a, **k)
        with unittest.mock.patch.object(vt, 'analyze', watched):
            job = w.workspace_tools_operation(self.app, 'notes/vault-tidy-start', {'target_root': str(self.vault / '수업'), 'scope': 'vault'})
            self.assertEqual(job['state'], 'running')
            for _ in range(500):
                job = w.workspace_tools_operation(self.app, 'notes/vault-tidy-status', {'job_id': job['job_id']})
                if job['state'] != 'running': break
                time.sleep(0.01)
        self.assertEqual(job['state'], 'ready', job)
        notes = sum(1 for p in self.vault.rglob('*.md') if not any(x.startswith('.') for x in p.relative_to(self.vault).parts))
        self.assertEqual([x[0] for x in seen], ['walk'] + ['notes'] * notes + ['plan'])
        self.assertEqual([x[1:] for x in seen if x[0] == 'notes'], [(i, notes) for i in range(notes)])
        self.assertEqual(set(self.rows(job['result'])), set(self.rows(self.preview())), 'the job ends with the same plan as the direct preview')
        with self.assertRaisesRegex(ValueError, 'JOB_UNKNOWN'):
            w.workspace_tools_operation(self.app, 'notes/vault-tidy-status', {'job_id': 'x' * 32})
        with self.assertRaisesRegex(ValueError, 'WORKSPACE_FOLDER_NOT_FOUND'):
            w.workspace_tools_operation(self.app, 'notes/vault-tidy-start', {'target_root': str(self.vault / '없음')})

    def test_a_cancelled_preview_job_leaves_no_record_and_a_new_start_replaces_the_old_one(self):
        import threading, time
        gate, entered = threading.Event(), threading.Event()
        real = vt.analyze
        def held(*a, **k):
            entered.set(); gate.wait(5)
            return real(*a, **k)
        with unittest.mock.patch.object(vt, 'analyze', held):
            first = w.workspace_tools_operation(self.app, 'notes/vault-tidy-start', {'target_root': str(self.vault / '수업')})
            entered.wait(5)
            second = w.workspace_tools_operation(self.app, 'notes/vault-tidy-start', {'target_root': str(self.vault / '수업')})
            with self.assertRaisesRegex(ValueError, 'JOB_UNKNOWN'):
                w.workspace_tools_operation(self.app, 'notes/vault-tidy-status', {'job_id': first['job_id']})
            stopped = w.workspace_tools_operation(self.app, 'notes/vault-tidy-cancel', {'job_id': second['job_id']})
            self.assertEqual(stopped['state'], 'running', 'it stops at the next note')
            gate.set()
            for _ in range(500):
                job = w.workspace_tools_operation(self.app, 'notes/vault-tidy-status', {'job_id': second['job_id']})
                if job['state'] != 'running': break
                time.sleep(0.01)
        self.assertEqual((job['state'], job['error']), ('cancelled', 'VAULT_TIDY_CANCELLED'))
        records = list((self.root / 'state/note-operations').glob('*/' + vt.RECORD)) if (self.root / 'state/note-operations').is_dir() else []
        self.assertEqual(records, [], 'a cancelled preview writes no record')

    def test_a_vault_without_obsidian_folder_uses_the_chosen_folder_as_root(self):
        other = self.root / 'plain'; (other / '글').mkdir(parents=True); (other / '글/a.md').write_text('![](b.png)\n'); (other / '글/b.png').write_bytes(b'B')
        p = w.workspace_tools_operation(self.app, 'notes/vault-tidy-preview', {'target_root': str(other / '글')})
        self.assertEqual(p['vault_root'], str(other / '글')); self.assertEqual(p['moves'][0]['destination'], '_images/b.png')

    def test_a_file_reached_only_by_an_unsupported_link_form_is_excluded_so_no_link_breaks(self):
        self.write('수업/쪽.md', '[쪽](계획%20자료/자료.pdf#page=2)\n'); self.write('수업/html.md', '<img src="도표.png">\n'); self.write('수업/참조.md', '[x]: 표.xlsx\n')
        p = self.preview(); excluded = {x['path']: x['reason'] for x in p['excluded']}
        for path in ('수업/계획 자료/자료.pdf', '수업/도표.png', '수업/표.xlsx'): self.assertEqual(excluded.get(path), 'link_unsupported', path)
        self.assertEqual(set(self.rows(p)), {'수업/계획 자료/그림 1.png'})

    def test_obsidian_own_kinds_large_files_and_symlinks(self):
        self.write('수업/판.canvas', '{}'); self.write('수업/캔버스.md', '[[판.canvas]]\n')
        p = self.preview(); self.assertEqual({x['path']: x['reason'] for x in p['excluded']}['수업/판.canvas'], 'excluded_kind')
        with unittest.mock.patch.object(vt, 'MAX_FILE_BYTES', 3):
            p = self.preview(); self.assertEqual({x['path']: x['reason'] for x in p['excluded']}['수업/계획 자료/그림 1.png'], 'too_large')
        os.symlink(self.vault / '수업/도표.png', self.vault / '수업/링크.png')
        with self.assertRaisesRegex(ValueError, 'SOURCE_SYMLINK'): self.preview()

    def test_apply_limits_are_reported_in_the_preview(self):
        with unittest.mock.patch.object(vt, 'MAX_CHANGES', 3):
            p = self.preview(); self.assertEqual(p['apply_blockers'], ['CHANGE_LIMIT']); self.assertFalse(p['apply_allowed'])
        with unittest.mock.patch.object(vt, 'MAX_REWRITE_BYTES', 10):
            p = self.preview(); self.assertEqual(p['apply_blockers'], ['NOTE_BYTES_LIMIT'])
        p = self.preview(); self.assertEqual((p['change_count'], p['change_limit']), (p['move_count'] + p['note_count'], vt.MAX_CHANGES))
        for name in ('수업/계획.md', '메모/노트.md', '수업/참고.md'): self.write(name, '# 아무 링크 없음\n')
        p = self.preview(); self.assertEqual((p['move_count'], p['apply_blockers']), (0, ['NOTHING_TO_MOVE']))

    # ---------------------------------------------------------------- 5-나 적용
    def apply(self, p, **extra):
        return w.workspace_tools_operation(self.app, 'notes/vault-tidy-apply', {'preview_id': p['preview_id'], 'fingerprint': p['fingerprint'], 'confirm_replace': True, **extra})
    def recover(self, key, action):
        return w.workspace_tools_operation(self.app, 'notes/recover', {'preview_id': key, 'recovery_action': action, 'confirm': True})
    def record(self, key):
        return next(r for r in w.workspace_tools_operation(self.app, 'notes/recovery-list', {})['records'] if r['preview_id'] == key)
    def visible_non_notes(self):
        return sorted(p.relative_to(self.vault).as_posix() for p in self.vault.rglob('*') if p.is_file() and not any(x.startswith('.') for x in p.relative_to(self.vault).parts) and p.suffix != '.md')

    def test_apply_moves_files_fixes_links_as_written_keeps_code_and_rollback_restores_every_byte(self):
        before = self.bytes(); picture_mtime = (self.vault / '수업/계획 자료/그림 1.png').stat().st_mtime_ns
        p = self.preview(); key = p['preview_id']; result = self.apply(p)
        self.assertEqual((result['state'], result['kind'], result['moved_count'], result['link_count'], result['note_count'], result['original_backed_up']), ('completed', 'vault_tidy', 4, 6, 3, True))
        self.assertEqual(self.visible_non_notes(), ['_attachments/수업/계획 자료/자료.pdf', '_attachments/수업/표.xlsx', '_images/기존.png', '_images/수업/계획 자료/그림 1 (1).png',
                                                    '_images/수업/계획 자료/그림 1.png', '_images/수업/도표.png', '수업/아무도.png'], 'only the excluded lonely file stays outside; dot folders untouched')
        after = self.bytes()
        self.assertEqual((after['_images/수업/계획 자료/그림 1 (1).png'], after['_images/수업/계획 자료/그림 1.png']), (before['수업/계획 자료/그림 1.png'], before['_images/수업/계획 자료/그림 1.png']), 'a taken name is never overwritten')
        self.assertEqual((self.vault / '_images/수업/계획 자료/그림 1 (1).png').stat().st_mtime_ns, picture_mtime, 'a moved file keeps its timestamp')
        for name in ('.obsidian/app.json', '.obsidian/plugins/x/main.js', '.trash/옛.png', '_images/기존.png', '수업/아무도.png'): self.assertEqual(after[name], before[name], name)
        plan = (self.vault / '수업/계획.md').read_bytes().decode('utf-8')
        self.assertTrue(plan.startswith('\ufeff# 계획\n'), 'the BOM stays')
        self.assertIn('![](../_images/%EC%88%98%EC%97%85/%EA%B3%84%ED%9A%8D%20%EC%9E%90%EB%A3%8C/%EA%B7%B8%EB%A6%BC%201%20%281%29.png)\n', plan, 'a %-encoded link stays encoded')
        self.assertIn('![그림](<../_images/수업/계획 자료/그림 1 (1).png> "제목")\n', plan, 'an angled link stays angled and keeps its title')
        self.assertIn('[자료](../_attachments/%EC%88%98%EC%97%85/%EA%B3%84%ED%9A%8D%20%EC%9E%90%EB%A3%8C/%EC%9E%90%EB%A3%8C.pdf)\n', plan)
        self.assertIn('![[도표.png|300]]\n', plan, 'a bare wiki embed stays bare: the name is still unique')
        self.assertIn('[[_attachments/수업/표.xlsx|표]]\n', plan, 'a wiki path keeps its alias')
        self.assertIn('```\n![](계획%20자료/그림%201.png)\n![[도표.png]]\n```\n`[[수업/표.xlsx]]` 는 코드\n', plan, 'links inside code stay as written')
        self.assertEqual((self.vault / '메모/노트.md').read_text(), '# 노트\n![](../_images/%EC%88%98%EC%97%85/%EA%B3%84%ED%9A%8D%20%EC%9E%90%EB%A3%8C/%EA%B7%B8%EB%A6%BC%201%20%281%29.png)\n![](../_images/기존.png)\n![](../수업/없는.png)\n')
        self.assertEqual((self.vault / '수업/참고.md').read_text(), '# 참고\n![](<' + NFD('../_images/수업/계획 자료/그림 1 (1).png') + '>)\n', 'an NFD link stays NFD')
        self.assertTrue(Path(result['backup']['path']).is_relative_to(self.app._note_backup_root)); self.assertIn(key, (self.app._note_backup_root / '목록.md').read_text())
        record = self.record(key); self.assertEqual((record['kind'], record['state'], record['can_rollback'], record['documents'], record['link_count']), ('vault_tidy', 'completed', True, 3, 6))
        with self.assertRaisesRegex(ValueError, 'ALREADY_APPLIED'): self.apply(p)
        restored = self.recover(key, 'rollback')
        self.assertEqual(restored['state'], 'rolled_back'); self.assertEqual(self.bytes(), before, 'every byte comes back, moved files included')
        self.assertEqual(self.record(key)['state'], 'rolled_back')

    def test_apply_stops_when_the_vault_changed_after_the_preview(self):
        p = self.preview(); (self.vault / '메모/노트.md').write_text('# 노트\n바뀜\n'); before = self.bytes()
        with self.assertRaisesRegex(ValueError, 'SOURCE_CHANGED'): self.apply(p)
        self.assertEqual(self.bytes(), before, 'nothing moved')
        p = self.preview(); self.write('수업/새.png', b'NEW')
        with self.assertRaisesRegex(ValueError, 'SOURCE_CHANGED'): self.apply(p)
        self.assertIn('수업/새.png', self.visible_non_notes()); self.assertFalse((self.vault / '_attachments').exists())

    def test_apply_needs_a_confirmation_a_matching_preview_and_an_allowed_plan(self):
        p = self.preview()
        with self.assertRaisesRegex(ValueError, 'REPLACE_CONFIRMATION_REQUIRED'): w.workspace_tools_operation(self.app, 'notes/vault-tidy-apply', {'preview_id': p['preview_id'], 'fingerprint': p['fingerprint']})
        with self.assertRaisesRegex(ValueError, 'PREVIEW_STALE'): self.apply({**p, 'fingerprint': 'f' * 64})
        with self.assertRaisesRegex(ValueError, 'OPTIONS_INVALID'): self.apply(p, create_backup='yes')
        with unittest.mock.patch.object(vt, 'MAX_CHANGES', 3): blocked = self.preview()
        with self.assertRaisesRegex(ValueError, 'VAULT_TIDY_APPLY_BLOCKED'): self.apply(blocked)
        self.assertFalse((self.vault / '_attachments').exists())

    def test_apply_without_backup_cannot_be_rolled_back_from_the_list(self):
        p = self.preview(); result = self.apply(p, create_backup=False)
        self.assertEqual((result['state'], result['original_backed_up'], result['backup']['path']), ('completed', False, None))
        self.assertEqual(self.visible_non_notes()[0], '_attachments/수업/계획 자료/자료.pdf')
        self.assertFalse(self.record(p['preview_id'])['can_rollback']); self.assertFalse((self.app._note_backup_root / '목록.md').exists())
        work = self.root / 'state/note-operations' / p['preview_id'] / 'replace-work'
        self.assertFalse((work / 'original').exists(), 'the private note copies are discarded once the apply is complete'); self.assertTrue((work.parent / 'temporary-original-discarded.json').is_file())

    # ---------------------------------------------------------------- 5-다 파일 단위 제자리 이동 거래
    def journal(self, key):
        import json
        return json.loads((self.root / 'state/note-operations' / key / 'transaction.json').read_bytes())
    def check(self, key):
        return w.workspace_tools_operation(self.app, 'notes/recovery-check', {'preview_id': key})
    def mtimes(self):
        return {p.relative_to(self.vault).as_posix(): p.stat().st_mtime_ns for p in sorted(self.vault.rglob('*'))}

    def test_a_vault_far_over_the_old_whole_tree_limits_is_applied_file_by_file_and_nothing_else_changes(self):
        from omniforge import note_path_transaction as tx
        for i in range(300): self.write('기타/더미' + str(i) + '.txt', b'x' * (i % 7))
        self.write('기타/큰.bin', b'B' * (3 * 1024 * 1024)); self.write('기타/읽기.md', '# 아무 링크 없음\n')
        before, times = self.bytes(), self.mtimes()
        with unittest.mock.patch.object(tx, 'MAX_ENTRIES', 3), unittest.mock.patch.object(tx, 'MAX_TREE_BYTES', 1):
            p = self.preview(); self.assertEqual(p['apply_blockers'], []); self.assertTrue(p['apply_allowed'], 'the whole-tree limits no longer matter')
            result = self.apply(p)
        self.assertEqual((result['state'], result['moved_count'], result['note_count'], result['link_count']), ('completed', 4, 3, 6))
        after = self.bytes(); moved = {r['path']: r['destination'] for r in p['moves']}; notes = {'수업/계획.md', '메모/노트.md', '수업/참고.md'}
        for path, digest in before.items():
            if path in moved: self.assertEqual(after[moved[path]], digest, path); self.assertNotIn(path, after)
            elif path in notes: self.assertNotEqual(after[path], digest, path)
            else: self.assertEqual(after[path], digest, path + ' is untouched')
        self.assertEqual(len(after), len(before), 'nothing appears or disappears beyond the moves')
        later = self.mtimes()
        for path, value in times.items():
            if path in moved or path in notes or path.startswith(('.',)): continue
            if (self.vault / path).is_file(): self.assertEqual(later[path], value, path + ' keeps its time')
        self.assertEqual(later['수업/계획 자료'], times['수업/계획 자료'], 'a folder files were moved out of gets its time back')
        self.assertEqual(self.journal(p['preview_id'])['state'], 'done')
        self.recover(p['preview_id'], 'rollback'); self.assertEqual(self.bytes(), before)

    def test_a_failed_rename_restores_everything_in_the_same_call_passes_the_error_and_allows_a_retry(self):
        from omniforge import note_path_transaction as tx
        before, times = self.bytes(), self.mtimes(); p = self.preview(); key = p['preview_id']; real = tx.rename_file_exclusive; calls = []
        def flaky(a, x, b, y):
            calls.append(x)
            if len(calls) == 2: raise OSError(5, 'synthetic disk error')
            return real(a, x, b, y)
        with unittest.mock.patch.object(tx, 'rename_file_exclusive', flaky):
            with self.assertRaisesRegex(OSError, 'synthetic disk error'): self.apply(p)
        self.assertEqual(calls, ['그림 1.png', '자료.pdf', '그림 1 (1).png'], 'the first file moved, the second failed, the first was moved back')
        self.assertEqual(self.bytes(), before, 'the first file came back; every byte is as before'); self.assertFalse((self.vault / '_attachments').exists(), 'the folders this call made are gone')
        self.assertEqual({k: v for k, v in self.mtimes().items() if (self.vault / k).is_dir()}, {k: v for k, v in times.items() if (self.vault / k).is_dir()}, 'folder times are back')
        folder = self.root / 'state/note-operations' / key
        self.assertFalse((folder / 'transaction.json').exists()); self.assertEqual(len(list(folder.glob('transaction-aborted-*.json'))), 1, 'the journal is kept aside as an aborted record')
        self.assertNotIn(key, [r['preview_id'] for r in w.workspace_tools_operation(self.app, 'notes/recovery-list', {})['records']], 'nothing to recover')
        result = self.apply(p); self.assertEqual(result['state'], 'completed', 'the same preview can be retried once the vault is as it was')
        backups = [x for x in self.app._note_backup_root.iterdir() if x.is_dir()]; self.assertEqual(len(backups), 1, 'the retry reuses the registered backup folder')
        self.assertEqual(len(list(backups[0].glob('original-incomplete-*'))), 1, 'the first try note copies are set aside, not overwritten')

    def test_a_file_appearing_at_a_destination_during_the_apply_is_never_overwritten(self):
        import errno
        from omniforge import note_path_transaction as tx
        before = self.bytes(); p = self.preview(); real_move, real_rename = vt.move_file, tx.rename_file_exclusive; calls = []
        def intruder(source, m, strict):
            calls.append(m['path'])
            if len(calls) == 2: self.write('_attachments/수업/계획 자료/자료.pdf', b'INTRUDER')
            return real_move(source, m, strict)
        with unittest.mock.patch.object(vt, 'move_file', intruder):
            with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_OUTPUT_CHANGED'): self.apply(p)
        after = self.bytes(); self.assertEqual(after.pop('_attachments/수업/계획 자료/자료.pdf'), hashlib.sha256(b'INTRUDER').hexdigest(), 'the intruder stays; it was never ours to remove')
        self.assertEqual(after, before, 'the first file came back and 자료.pdf never left'); self.assertTrue((self.vault / '_attachments/수업/계획 자료').is_dir(), 'a folder that is not empty is not removed')
        (self.vault / '_attachments/수업/계획 자료/자료.pdf').unlink(); (self.vault / '_attachments/수업/계획 자료').rmdir(); (self.vault / '_attachments/수업').rmdir(); (self.vault / '_attachments').rmdir()
        # 검사와 이름 바꾸기 사이에 끼어들면 커널의 no-replace rename이 거절한다(EEXIST). 역시 덮어쓰지 않고 되돌린다.
        calls.clear()
        def late(a, x, b, y):
            calls.append(x)
            if len(calls) == 2: self.write('_attachments/수업/계획 자료/자료.pdf', b'INTRUDER')
            return real_rename(a, x, b, y)
        with unittest.mock.patch.object(tx, 'rename_file_exclusive', late):
            with self.assertRaises(OSError) as caught: self.apply(p)
        self.assertEqual(caught.exception.errno, errno.EEXIST)
        after = self.bytes(); self.assertEqual(after.pop('_attachments/수업/계획 자료/자료.pdf'), hashlib.sha256(b'INTRUDER').hexdigest()); self.assertEqual(after, before)
        (self.vault / '_attachments/수업/계획 자료/자료.pdf').unlink(); (self.vault / '_attachments/수업/계획 자료').rmdir(); (self.vault / '_attachments/수업').rmdir(); (self.vault / '_attachments').rmdir()
        # 미리보기 뒤에 갈 자리에 파일이 생기면 옮기기 전 지문 대조에서 멈춘다.
        p = self.preview(); self.write('_images/수업/도표.png', b'TAKEN3'); before = self.bytes()
        with self.assertRaisesRegex(ValueError, 'SOURCE_CHANGED'): self.apply(p)
        self.assertEqual(self.bytes(), before)

    def test_the_journal_is_on_disk_before_anything_moves_and_done_only_after_the_last_sync(self):
        from omniforge import note_path_transaction as tx
        before = self.bytes(); p = self.preview(); real_write, real_fsync = vt.set_state, os.fsync; seen = []; synced = [0]
        def counting(fd): synced[0] += 1; return real_fsync(fd)
        def watching(folder, t, state):
            seen.append((state, synced[0], self.bytes() == before)); real_write(folder, t, state)
            seen[-1] = (*seen[-1][:2], seen[-1][2], synced[0] > seen[-1][1])
        with unittest.mock.patch.object(vt, 'set_state', watching), unittest.mock.patch.object(os, 'fsync', counting): self.apply(p)
        self.assertTrue(all(s[3] for s in seen), 'each journal state is synced to disk when written')
        self.assertEqual([s for s, *_ in seen], ['staged', 'moving', 'done'])
        self.assertTrue(seen[0][2] and seen[1][2], 'the vault is untouched when staged and moving are journaled'); self.assertFalse(seen[2][2])
        self.assertGreaterEqual(seen[2][1] - seen[1][1], 2 * 4 + 2 * 3, 'every move and note swap synced both folders before done was written')
        t = self.journal(p['preview_id']); self.assertEqual((t['schema'], t['state'], len(t['moves']), len(t['notes'])), ('vault-tidy-v1', 'done', 4, 3))
        self.assertEqual(t['moves'][0], {'path': '수업/계획 자료/그림 1.png', 'destination': '_images/수업/계획 자료/그림 1 (1).png', 'identity': t['moves'][0]['identity']})
        note = next(e for e in t['notes'] if e['path'] == '메모/노트.md')
        self.assertEqual((note['before']['sha256'], note['after']['sha256']), (before['메모/노트.md'], self.bytes()['메모/노트.md']), 'each note carries its sha before and after')
        self.assertTrue((Path(t['backup_root']) / 'original/메모/노트.md').is_file())

    def test_rollback_refuses_when_a_moved_file_or_a_fixed_note_changed_since_and_names_it(self):
        p = self.preview(); key = p['preview_id']; self.apply(p); applied = self.bytes()
        (self.vault / '_images/수업/도표.png').write_bytes(b'EDITED'); (self.vault / '메모/노트.md').write_text('# 노트\n손으로 고침\n'); edited = self.bytes()
        check = self.check(key); self.assertFalse(check['rollback']['ok']); self.assertEqual(check['rollback']['code'], 'NOTE_OPERATIONS_RECOVERY_SOURCE_CHANGED')
        self.assertEqual(check['rollback']['changed'], ['_images/수업/도표.png', '메모/노트.md'], 'the changed paths are named')
        with self.assertRaisesRegex(ValueError, 'RECOVERY_SOURCE_CHANGED'): self.recover(key, 'rollback')
        self.assertEqual(self.bytes(), edited, 'nothing moved back, nothing overwritten'); self.assertEqual(self.record(key)['state'], 'completed')
        # 노트를 적용 직후 바이트로 되돌리면 노트는 sha로 통과하지만, 옮긴 파일은 inode·크기·mtime으로 대조하므로 여전히 멈춘다.
        (self.vault / '메모/노트.md').write_text('# 노트\n![](../_images/%EC%88%98%EC%97%85/%EA%B3%84%ED%9A%8D%20%EC%9E%90%EB%A3%8C/%EA%B7%B8%EB%A6%BC%201%20%281%29.png)\n![](../_images/기존.png)\n![](../수업/없는.png)\n')
        self.assertEqual(self.check(key)['rollback']['changed'], ['_images/수업/도표.png'])
        # 바꾼 파일을 원래 자리로 손으로 되돌리면(여기서는 지우고 원본 바이트를 제자리에) 되돌리기는 그 파일을 '아직 그 자리'로 보지 않는다: 도장이 다르다.
        (self.vault / '_images/수업/도표.png').unlink(); self.write('수업/도표.png', b'PNG2')
        self.assertEqual(self.check(key)['rollback']['changed'], ['_images/수업/도표.png'], 'a different inode at the old place is still a change, never guessed')

    def test_a_stop_after_the_journal_can_be_finished_or_rolled_back_from_the_recovery_list(self):
        class Crash(BaseException): pass
        before = self.bytes()
        for action in ('finish', 'rollback'):
            p = self.preview(); key = p['preview_id']
            with unittest.mock.patch.object(vt, 'publish_note', side_effect=Crash()):
                with self.assertRaises(Crash): self.apply(p)
            self.assertEqual(self.journal(key)['state'], 'moving'); self.assertTrue((self.vault / '_attachments/수업/표.xlsx').exists(), 'files moved, notes not yet')
            self.assertEqual(self.bytes()['수업/계획.md'], before['수업/계획.md'])
            record = self.record(key); self.assertEqual((record['kind'], record['state'], record['can_finish'], record['can_rollback']), ('vault_tidy', 'recovery_needed', True, True))
            check = self.check(key); self.assertEqual((check['state'], check['finish']['ok'], check['rollback']['ok']), ('recovery_needed', True, True))
            with self.assertRaisesRegex(ValueError, 'RECOVERY_REQUIRED'): self.apply(p)
            result = self.recover(key, action)
            if action == 'finish':
                self.assertEqual((result['state'], result['moved_count'], result['note_count']), ('completed', 4, 3)); self.assertIn('[[_attachments/수업/표.xlsx|표]]', (self.vault / '수업/계획.md').read_text())
                self.assertEqual(self.journal(key)['state'], 'done'); self.assertEqual(self.record(key)['state'], 'completed')
                self.recover(key, 'rollback')
            else: self.assertEqual(result['state'], 'rolled_back'); self.assertEqual(self.record(key)['state'], 'rolled_back')
            self.assertEqual(self.bytes(), before, action)

    # ---------------------------------------------------------------- 독립 검토 반영 (2026-11-04, 5-다)
    def test_notes_are_swapped_so_a_stop_during_the_in_call_restore_still_leaves_both_recovery_actions_open(self):
        # 검토 1: 노트를 복사본으로 되돌리면 inode가 바뀌어 마무리·되돌리기가 영구히 막혔다. SWAP이면 원본 inode가 돌아온다.
        before = self.bytes(); real_publish, real_back = vt.publish_note, vt.move_back
        def publish_then_fail(t, e, strict):
            real_publish(t, e, strict)
            if e['path'] == '수업/참고.md': raise OSError(5, 'synthetic disk error after the last note')
        def blocked(source, m): raise OSError(30, 'synthetic read-only disk')
        for action in ('rollback', 'finish'):
            p = self.preview(); key = p['preview_id']
            with unittest.mock.patch.object(vt, 'publish_note', publish_then_fail), unittest.mock.patch.object(vt, 'move_back', blocked):
                with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_RECOVERY_REQUIRED') as caught: self.apply(p)
            self.assertIsInstance(caught.exception.__cause__, OSError, 'the original error is kept as the cause')
            self.assertEqual(self.journal(key)['state'], 'moving'); self.assertEqual(self.bytes()['수업/계획.md'], before['수업/계획.md'], 'notes were swapped back before the move back failed')
            self.assertTrue((self.vault / '_attachments/수업/표.xlsx').exists(), 'files are still moved')
            record = self.record(key); self.assertEqual((record['state'], record['can_finish'], record['can_rollback']), ('recovery_needed', True, True))
            check = self.check(key); self.assertEqual((check['finish']['ok'], check['rollback']['ok']), (True, True), 'nothing is stuck: both ways pass their checks once the disk is writable again')
            result = self.recover(key, action)
            if action == 'rollback': self.assertEqual(result['state'], 'rolled_back'); self.assertEqual(self.bytes(), before)
            else:
                self.assertEqual(result['state'], 'completed'); self.assertIn('[[_attachments/수업/표.xlsx|표]]', (self.vault / '수업/계획.md').read_text())
                self.recover(key, 'rollback'); self.assertEqual(self.bytes(), before)

    def test_a_note_the_user_edits_while_the_apply_runs_is_left_alone_and_everything_else_is_restored(self):
        # 검토 2: 아직 바꾸지 않은 노트에 Obsidian이 자동 저장하면, 그 노트는 우리가 안 건드린 것이므로 되돌릴 때 막지 않고 건너뛴다.
        before = self.bytes(); p = self.preview(); real = vt.publish_note
        def edit_a_later_note(t, e, strict):
            if e['path'] == '수업/계획.md': (self.vault / '수업/참고.md').write_text('# 참고\n사용자가 고침\n')
            return real(t, e, strict)
        with unittest.mock.patch.object(vt, 'publish_note', edit_a_later_note):
            with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_SOURCE_CHANGED'): self.apply(p)
        after = self.bytes(); self.assertEqual(after.pop('수업/참고.md'), hashlib.sha256('# 참고\n사용자가 고침\n'.encode()).hexdigest(), 'the user edit survives')
        before.pop('수업/참고.md'); self.assertEqual(after, before, 'moved files and the other notes came back'); self.assertFalse((self.vault / '_attachments').exists())
        self.assertFalse((self.root / 'state/note-operations' / p['preview_id'] / 'transaction.json').exists(), 'nothing to recover')
        with self.assertRaisesRegex(ValueError, 'SOURCE_CHANGED'): self.apply(p)
        self.assertEqual(self.apply(self.preview())['state'], 'completed', 'a fresh preview applies')

    def test_a_stop_after_notes_were_swapped_restores_the_original_inodes_so_the_same_preview_can_be_retried(self):
        before = self.bytes(); p = self.preview(); inodes = {name: (self.vault / name).stat().st_ino for name in ('수업/계획.md', '메모/노트.md', '수업/참고.md')}
        real = vt.restore_times; calls = []
        def once(t):
            calls.append(1)
            if len(calls) == 1: raise OSError(5, 'synthetic utime error')   # 앞으로 갈 때 한 번만; 되돌릴 때는 정상
            return real(t)
        with unittest.mock.patch.object(vt, 'restore_times', once):
            with self.assertRaisesRegex(OSError, 'synthetic utime error'): self.apply(p)
        self.assertEqual(self.bytes(), before); self.assertEqual({name: (self.vault / name).stat().st_ino for name in inodes}, inodes, 'the original note inodes are back')
        result = self.apply(p); self.assertEqual(result['state'], 'completed', 'the same preview is retried without a new one')
        # 원본 inode는 백업의 옆자리(staged-result)에 그대로 남고, 사본은 original/에 있다.
        backup = Path(self.journal(p['preview_id'])['backup_root'])
        self.assertEqual(hashlib.sha256((backup / 'staged-result/메모/노트.md').read_bytes()).hexdigest(), before['메모/노트.md']); self.assertEqual(hashlib.sha256((backup / 'original/메모/노트.md').read_bytes()).hexdigest(), before['메모/노트.md'])

    def test_a_cleanup_failure_after_done_does_not_undo_a_completed_apply(self):
        # 검토 6: done 뒤 영수증·뒷정리에서 막히면 되돌리지 않고 되돌리기 기록의 '마무리'로 넘긴다.
        from omniforge import note_path_transaction as tx
        p = self.preview(); key = p['preview_id']
        with unittest.mock.patch.object(tx, 'save_receipt', side_effect=OSError(5, 'synthetic receipt error')):
            with self.assertRaises(OSError): self.apply(p)
        self.assertEqual(self.journal(key)['state'], 'done'); self.assertTrue((self.vault / '_attachments/수업/표.xlsx').exists(), 'the moves stay')
        record = self.record(key); self.assertEqual((record['state'], record['can_finish']), ('recovery_needed', True))
        self.assertEqual(self.recover(key, 'finish')['state'], 'completed'); self.assertEqual(self.record(key)['state'], 'completed')

    def test_a_failed_staging_keeps_the_registered_backup_folder_and_a_retry_moves_the_leftover_aside(self):
        from omniforge import note_path_transaction as tx
        before = self.bytes(); p = self.preview(); real = tx.restore_metadata
        def broken(path, value):
            if Path(path).name == '참고.md': raise OSError(5, 'synthetic disk error')
            return real(path, value)
        with unittest.mock.patch.object(tx, 'restore_metadata', broken):
            with self.assertRaises(OSError): self.apply(p)
        backups = [x for x in self.app._note_backup_root.iterdir() if x.is_dir()]; self.assertEqual(len(backups), 1)
        self.assertIn(backups[0].name, (self.app._note_backup_root / '목록.md').read_text(), 'registered before staging, so a leftover copy is listed')
        self.assertTrue((backups[0] / 'original').exists()); self.assertEqual(self.bytes(), before, 'the vault was not touched: the journal was never written')
        self.assertFalse((self.root / 'state/note-operations' / p['preview_id'] / 'transaction.json').exists())
        result = self.apply(p); self.assertEqual(result['state'], 'completed')
        self.assertEqual(len([x for x in self.app._note_backup_root.iterdir() if x.is_dir()]), 1, 'the same backup folder is reused')
        self.assertEqual(len(list(backups[0].glob('original-incomplete-*'))), 1); self.assertEqual(len(list(backups[0].glob('staged-result-incomplete-*'))), 1)

    def test_blockers_look_only_at_the_files_to_move_and_the_notes_to_fix(self):
        for i in range(5): self.write('.obsidian/plugins/p/' + str(i) + '.js', 'x')
        os.link(self.vault / '.obsidian/app.json', self.vault / '.obsidian/app-link.json'); self.write('수업/영상.mp4', b'V' * 10); self.write('수업/영상.md', '[[영상.mp4]]\n')
        p = self.preview(); self.assertEqual(p['apply_blockers'], [], 'hard links inside dot folders and a big vault do not block a per-file move')
        os.link(self.vault / '메모/노트.md', self.vault / '메모/노트-링크.md')
        p = self.preview(); self.assertEqual(p['apply_blockers'], ['TREE_FILE_UNSUPPORTED'], 'a note to fix that has another name would split')
        os.unlink(self.vault / '메모/노트-링크.md')
        with unittest.mock.patch.object(vt, 'MAX_NOTE_BYTES', 10):
            p = self.preview(); self.assertIn('NOTES_UNREAD', p['apply_blockers']); self.assertEqual(p['warnings'][0]['reason'], 'note_too_large')
        self.app._note_backup_root.chmod(0o755)
        try: p = self.preview(); self.assertIn('BACKUP_PERMISSIONS_REQUIRED', p['apply_blockers'])
        finally: self.app._note_backup_root.chmod(0o700)
        p = self.preview(); self.assertEqual(p['apply_blockers'], []); self.assertNotIn('tree_entries', p)

    # ---------------------------------------------------------------- 독립 검토 반영 (2026-11-04)
    def test_existing_folders_spelled_differently_are_reused_and_mkdir_never_collides(self):
        # _images/한글 (NFC) already there; the file's folder is NFD and another is `_Images`-cased: both land in the folder on disk.
        self.write('_images/한글/있던.png', b'K'); self.write(NFD('한글/새.png'), b'N'); self.write('기록/메모.md', '![](../' + NFD('한글/새.png') + ')\n')
        self.write('Images/대문자.png', b'U'); self.write('기록/대소.md', '![](../Images/대문자.png)\n')
        p = self.preview(); rows = self.rows(p)
        self.assertEqual(rows[NFD('한글/새.png')]['destination'], '_images/한글/' + NFD('새.png'), 'the NFC folder on disk is reused for an NFD source folder; the file keeps its own spelling')
        self.assertNotIn('_images/' + NFD('한글'), p['new_folders']); self.assertIn('_images/Images', p['new_folders'])
        result = self.apply(p); self.assertEqual(result['state'], 'completed')
        self.assertEqual(sorted(unicodedata.normalize('NFC', x.name) for x in (self.vault / '_images/한글').iterdir()), ['새.png', '있던.png'])
        self.assertEqual((self.vault / '기록/메모.md').read_text(), '![](../_images/' + NFD('한글/새.png') + ')\n', 'the link keeps its NFD spelling')

    def test_a_bare_wiki_embed_whose_name_stops_being_unique_gets_the_full_path_and_ambiguous_names_are_excluded(self):
        # 뿌리 x.png is embedded by name (an exact vault path, so not ambiguous); after the move x.png is no longer a unique name.
        self.write('x.png', b'ROOT'); self.write('메모/x.png', b'OTHER'); self.write('글.md', '![[x.png]]\n'); self.write('메모/글2.md', '![[메모/x.png]]\n')
        self.write('a/y.png', b'A'); self.write('b/y.png', b'B'); self.write('모호.md', '![[y.png]]\n')
        p = self.preview(); rows = self.rows(p); reasons = {x['path']: x['reason'] for x in p['excluded']}
        self.assertEqual((rows['x.png']['destination'], rows['메모/x.png']['destination']), ('_images/x.png', '_images/메모/x.png'))
        self.assertEqual((reasons['a/y.png'], reasons['b/y.png']), ('link_unsupported', 'link_unsupported'), 'a bare name that matches two files is ambiguous')
        self.apply(p)
        self.assertEqual((self.vault / '글.md').read_text(), '![[_images/x.png]]\n', 'a bare name that is no longer unique becomes the full path')
        self.assertEqual((self.vault / '메모/글2.md').read_text(), '![[_images/메모/x.png]]\n'); self.assertEqual((self.vault / '모호.md').read_text(), '![[y.png]]\n')
        self.recover(p['preview_id'], 'rollback')
        # A same-named file already at the destination makes the bare name ambiguous before any move: excluded, never guessed.
        self.write('_images/수업/도표.png', b'TAKEN2'); p = self.preview()
        self.assertEqual({x['path']: x['reason'] for x in p['excluded']}['수업/도표.png'], 'link_unsupported')

    def test_unrecognised_spellings_exclude_the_file_instead_of_breaking_a_link(self):
        self.write('표/셀.md', '| a |\n|---|\n| [[수업/표.xlsx\\|300]] |\n')  # 표 안 \| 는 인식해서 고친다
        self.write('수업/캔버스.canvas', '{"nodes":[{"type":"file","file":"수업/도표.png"}]}')  # 캔버스가 적은 이름
        self.write('수업/대문자.md', '![](계획%20자료/자료.PDF)\n')  # 대소문자만 다른 링크는 같은 파일로 푼다
        self.write('수업/글.md', '첨부는 그림 1.png 를 보세요\n')  # 링크가 아닌 자리의 이름
        self.write('수업/깨진.md', '![](도표.png<br>)\n')
        p = self.preview(); reasons = {x['path']: x['reason'] for x in p['excluded']}; rows = self.rows(p)
        self.assertEqual(rows['수업/표.xlsx']['links'], 2); self.apply_later = p
        self.assertEqual(reasons['수업/도표.png'], 'link_unsupported', 'a canvas mention is a link we cannot rewrite; the <br> spelling too')
        self.assertEqual(rows['수업/계획 자료/자료.pdf']['notes'], 2, 'case-different link resolves to the same file')
        self.assertEqual(reasons['수업/계획 자료/그림 1.png'], 'mentioned_elsewhere')
        self.apply(p); self.assertIn('| [[_attachments/수업/표.xlsx\\|300]] |', (self.vault / '표/셀.md').read_text())
        self.assertIn('![](../_attachments/%EC%88%98%EC%97%85/%EA%B3%84%ED%9A%8D%20%EC%9E%90%EB%A3%8C/%EC%9E%90%EB%A3%8C.pdf)', (self.vault / '수업/대문자.md').read_text())

    def test_a_canvas_only_mention_and_a_code_only_mention_are_treated_differently(self):
        self.write('수업/그림만.png', b'C'); self.write('수업/코드.md', '```\n![](그림만.png)\n```\n')
        p = self.preview(); self.assertEqual({x['path']: x['reason'] for x in p['excluded']}['수업/그림만.png'], 'no_note_links', 'a name only inside code is no link')

    # ---------------------------------------------------------------- 6단위 볼트 밖 보관 (Q4: 그림은 _images, 첨부만 밖으로, file:/// 링크)
    def outside_setup(self):
        self.keep = self.root / '보관'; self.keep.mkdir()
        self.write('_attachments/옛/첨부.pdf', b'OLDPDF'); self.write('옛.md', '[첨부](_attachments/옛/첨부.pdf)\n')
        self.write('수업/임베드.md', '![[계획 자료/자료.pdf]]\n[[표.xlsx#page=2|표 둘]]\n| [[수업/표.xlsx\\|표 셋]] |\n![[표.xlsx|400]]\n')
        return self.keep
    def outside_preview(self, keep=None, target='수업'):
        return w.workspace_tools_operation(self.app, 'notes/vault-tidy-preview', {'target_root': str(self.vault / target), 'outside_root': str(keep or self.keep)})
    def url(self, rel): return 'file://' + __import__('urllib.parse').parse.quote(unicodedata.normalize('NFC', str(self.keep / rel)), safe='/')  # 주소는 언제나 NFC
    def outside_files(self): return sorted(p.relative_to(self.keep).as_posix() for p in self.keep.rglob('*') if p.is_file())

    def test_outside_preview_sends_only_non_images_out_keeps_images_in_images_and_writes_nothing(self):
        keep = self.outside_setup(); before = self.bytes(); p = self.outside_preview(); rows = self.rows(p)
        self.assertEqual((self.bytes(), self.outside_files()), (before, []), 'a preview writes nothing, in the vault or the outside folder')
        self.assertEqual((p['outside_root'], p['outside_count'], p['converted_count'], p['move_count']), (str(keep), 3, 5, 5))
        self.assertEqual((rows['수업/계획 자료/그림 1.png']['destination'], rows['수업/도표.png']['destination']), ('_images/수업/계획 자료/그림 1 (1).png', '_images/수업/도표.png'), 'pictures stay in the vault')
        self.assertNotIn('outside', rows['수업/도표.png'])
        for path, destination in (('수업/계획 자료/자료.pdf', '수업/계획 자료/자료.pdf'), ('수업/표.xlsx', '수업/표.xlsx'), ('_attachments/옛/첨부.pdf', '_attachments/옛/첨부.pdf')):
            self.assertEqual((rows[path]['destination'], rows[path]['outside'], rows[path]['kind']), (destination, True, 'attachment'), path + ' keeps its vault structure under the outside folder')
        excluded = {x['path']: x['reason'] for x in p['excluded']}
        self.assertEqual((excluded['_images/기존.png'], excluded['_images/수업/계획 자료/그림 1.png']), ('already_in_place', 'already_in_place'), 'pictures already in _images stay excluded')
        self.assertNotIn('_attachments/옛/첨부.pdf', excluded, 'an attachment already in _attachments is a candidate for the outside folder')
        self.assertEqual(p['new_folders'], [], '_images/수업/계획 자료 is already there; no _attachments folder is made in the vault')
        self.assertEqual(sorted(p['outside_new_folders']), ['_attachments', '_attachments/옛', '수업', '수업/계획 자료'])
        self.assertEqual((p['apply_blockers'], p['apply_allowed']), ([], True))
        self.assertEqual(self.outside_preview(keep, target='수업')['move_count'], 5)
        plain = w.workspace_tools_operation(self.app, 'notes/vault-tidy-preview', {'target_root': str(self.vault / '수업'), 'outside_root': ''})
        self.assertNotIn('outside_root', plain); self.assertEqual({x['path']: x['reason'] for x in plain['excluded']}['_attachments/옛/첨부.pdf'], 'already_in_place', 'an empty outside_root is the default mode')

    def test_outside_apply_moves_attachments_out_rewrites_links_to_file_urls_and_rollback_restores_bytes_and_inodes(self):
        keep = self.outside_setup(); before = self.bytes(); inodes = {name: (self.vault / name).stat().st_ino for name in ('수업/계획 자료/자료.pdf', '수업/표.xlsx', '_attachments/옛/첨부.pdf', '수업/계획.md')}
        p = self.outside_preview(); key = p['preview_id']; result = self.apply(p)
        self.assertEqual((result['state'], result['moved_count'], result['outside_count'], result['converted_count'], result['link_count'], result['note_count'], result['outside_root']), ('completed', 5, 3, 5, 11, 5, str(keep)))
        self.assertEqual(self.outside_files(), ['_attachments/옛/첨부.pdf', '수업/계획 자료/자료.pdf', '수업/표.xlsx'])
        self.assertEqual((keep / '수업/표.xlsx').stat().st_ino, inodes['수업/표.xlsx'], 'an attachment is renamed out, not copied')
        self.assertEqual(self.visible_non_notes(), ['_images/기존.png', '_images/수업/계획 자료/그림 1 (1).png', '_images/수업/계획 자료/그림 1.png', '_images/수업/도표.png', '수업/아무도.png'])
        plan = (self.vault / '수업/계획.md').read_text()
        self.assertIn('[자료](' + self.url('수업/계획 자료/자료.pdf') + ')\n', plan, 'a markdown link becomes a file:/// address, percent-encoded')
        self.assertIn('[표](' + self.url('수업/표.xlsx') + ')\n', plan, 'a wiki link with an alias becomes a markdown link labelled by the alias')
        self.assertIn('![](../_images/%EC%88%98%EC%97%85/%EA%B3%84%ED%9A%8D%20%EC%9E%90%EB%A3%8C/%EA%B7%B8%EB%A6%BC%201%20%281%29.png)\n', plan, 'picture links are fixed as written, as before')
        self.assertIn('![[도표.png|300]]\n', plan); self.assertIn('```\n![](계획%20자료/그림%201.png)\n![[도표.png]]\n```\n`[[수업/표.xlsx]]` 는 코드\n', plan, 'code stays')
        self.assertEqual((self.vault / '수업/임베드.md').read_text(), '[자료.pdf](' + self.url('수업/계획 자료/자료.pdf') + ')\n[표 둘](' + self.url('수업/표.xlsx') + '#page=2)\n| [표 셋](' + self.url('수업/표.xlsx') + ') |\n[표.xlsx](' + self.url('수업/표.xlsx') + ')\n',
                         'an embed loses its !, a bare name is labelled by the file name, a fragment and a table alias survive, a size like |400 is not a label')
        self.assertEqual((self.vault / '옛.md').read_text(), '[첨부](' + self.url('_attachments/옛/첨부.pdf') + ')\n')
        self.assertIn('file://', self.url('수업/표.xlsx')); self.assertNotIn(' ', self.url('수업/계획 자료/자료.pdf'))
        record = self.record(key); self.assertEqual((record['kind'], record['outside_root'], record['can_rollback']), ('vault_tidy', str(keep), True))
        restored = self.recover(key, 'rollback'); self.assertEqual(restored['state'], 'rolled_back')
        self.assertEqual((self.bytes(), self.outside_files()), (before, []), 'every byte is back in the vault and the outside folder is empty again')
        self.assertEqual({name: (self.vault / name).stat().st_ino for name in inodes}, inodes, 'the files and the notes keep their inodes')
        self.assertEqual(sorted(x.name for x in keep.iterdir()), [], 'the folders this apply made outside are gone')

    def test_default_mode_is_unchanged_and_its_journal_stays_v1_while_outside_mode_writes_v2(self):
        self.outside_setup(); p = self.preview(); self.apply(p)
        t = self.journal(p['preview_id']); self.assertEqual(t['schema'], 'vault-tidy-v1'); self.assertNotIn('outside_root', t); self.assertTrue(all('outside' not in m for m in t['moves']))
        self.assertEqual({x['path']: x['reason'] for x in p['excluded']}['_attachments/옛/첨부.pdf'], 'already_in_place')
        self.recover(p['preview_id'], 'rollback')
        p = self.outside_preview(); self.apply(p); t = self.journal(p['preview_id'])
        self.assertEqual((t['schema'], t['outside_root'], t['outside_identity'], sorted(t['outside_created_folders'])), ('vault-tidy-v2', str(self.keep), vt.identity_of(self.keep), ['_attachments', '_attachments/옛', '수업', '수업/계획 자료']))
        self.assertEqual([(m['path'], m.get('outside', False)) for m in t['moves']], [('_attachments/옛/첨부.pdf', True), ('수업/계획 자료/그림 1.png', False), ('수업/계획 자료/자료.pdf', True), ('수업/도표.png', False), ('수업/표.xlsx', True)]); self.assertIn('', t['outside_directory_times'])
        self.assertEqual(self.check(p['preview_id'])['rollback']['ok'], True)

    def test_a_tampered_outside_journal_is_refused_before_anything_moves(self):
        import json
        from omniforge import note_path_transaction as tx
        self.outside_setup(); p = self.outside_preview(); key = p['preview_id']
        with unittest.mock.patch.object(vt, 'publish_note', side_effect=OSError(5, 'synthetic stop')), unittest.mock.patch.object(vt, 'abort', side_effect=OSError(5, 'synthetic stop')):
            with self.assertRaisesRegex(ValueError, 'RECOVERY_REQUIRED'): self.apply(p)
        folder = self.root / 'state/note-operations' / key; original = json.loads((folder / 'transaction.json').read_bytes()); moved = self.bytes()
        for change in ({'outside_root': str(self.vault / '수업')}, {'outside_root': '../보관'}, {'moves': [{**m, 'destination': '../../' + m['destination']} if m.get('outside') else m for m in original['moves']]},
                       {'moves': [{k: v for k, v in m.items() if k != 'outside'} if m.get('outside') and '/' in m['destination'] else m for m in original['moves']]}, {'outside_new_folders': ['../x']},
                       {'outside_created_folders': [*original['outside_created_folders'], '있던 폴더']}, {'created_folders': ['_images/수업']}):
            tx.journal_write(folder, 'transaction.json', {**original, **change}) if False else (folder / 'transaction.json').write_bytes(json.dumps({**original, **change}).encode())
            check = self.check(key); self.assertFalse(check['finish']['ok'] or check['rollback']['ok'], str(change)[:60])
            self.assertIn(check['rollback']['code'], ('NOTE_OPERATIONS_RECOVERY_RECORD_INVALID', 'NOTE_OPERATIONS_PATH_INVALID'), str(change)[:60])
            with self.assertRaisesRegex(ValueError, 'RECOVERY_RECORD_INVALID|PATH_INVALID'): self.recover(key, 'rollback')
            self.assertEqual(self.bytes(), moved, 'nothing moved on a bad record')
        (folder / 'transaction.json').write_bytes(json.dumps(original).encode())
        self.assertEqual(self.recover(key, 'rollback')['state'], 'rolled_back'); self.assertEqual(self.outside_files(), [])

    def test_outside_folder_conditions_block_the_preview_and_the_apply_without_writing(self):
        keep = self.outside_setup(); before = self.bytes()
        def blocked(folder, *codes, target=None, outside=()):
            p = w.workspace_tools_operation(self.app, 'notes/vault-tidy-preview', {'target_root': str(target or self.vault / '수업'), 'outside_root': str(folder)})
            self.assertEqual([c for c in p['apply_blockers'] if c.startswith('OUTSIDE')], list(codes), str(folder)); self.assertFalse(p['apply_allowed'])
            with self.assertRaisesRegex(ValueError, 'VAULT_TIDY_APPLY_BLOCKED'): self.apply(p)
            self.assertEqual(self.bytes(), before); self.assertEqual(self.outside_files(), list(outside))
            return p
        blocked(self.root / '없는 폴더', 'OUTSIDE_NOT_FOUND')
        (self.root / '.숨김/안').mkdir(parents=True); blocked(self.root / '.숨김', 'OUTSIDE_DOT_FOLDER'); self.assertEqual(self.outside_preview(self.root / '.숨김/안')['apply_blockers'], [], 'only the folder\'s own name counts, as for the vault')
        blocked(self.vault / '수업', 'OUTSIDE_INSIDE_VAULT'); blocked(self.vault, 'OUTSIDE_INSIDE_VAULT')
        (self.root / '바깥/볼트/.obsidian').mkdir(parents=True); (self.root / '바깥/볼트/a.md').write_text('[x](b.pdf)\n'); (self.root / '바깥/볼트/b.pdf').write_bytes(b'B')
        blocked(self.root / '바깥', 'OUTSIDE_CONTAINS_VAULT', target=self.root / '바깥/볼트'); self.assertEqual((self.root / '바깥/볼트/b.pdf').read_bytes(), b'B')
        self.assertEqual(blocked(unicodedata.normalize('NFD', str(self.vault / '수업')), 'OUTSIDE_INSIDE_VAULT')['apply_allowed'], False, 'the same folder spelled NFD is still inside: identity, not letters')
        real = vt.identity_of
        with unittest.mock.patch.object(vt, 'identity_of', lambda path: [real(path)[0] + (1 if Path(path) == keep else 0), real(path)[1]]): blocked(keep, 'OUTSIDE_DEVICE_MISMATCH')
        keep.chmod(0o500)
        try: blocked(keep, 'OUTSIDE_NOT_WRITABLE')
        finally: keep.chmod(0o700)
        blocked(self.app._note_backup_root, 'OUTSIDE_OVERLAP')
        (keep / '수업').mkdir(); keep.joinpath('수업').chmod(0o000)   # 있는데 열 수 없는 하위 폴더(검토 2)
        try: blocked(keep, 'OUTSIDE_NOT_WRITABLE')
        finally: (keep / '수업').chmod(0o700); (keep / '수업').rmdir()
        (keep / '수업').mkdir(); keep.joinpath('수업').chmod(0o500)   # 읽히지만 쓸 수 없는 하위 폴더
        try: blocked(keep, 'OUTSIDE_NOT_WRITABLE')
        finally: (keep / '수업').chmod(0o700); (keep / '수업').rmdir()
        self.write('../보관/수업', b'FILE')   # 폴더 자리에 파일
        p = blocked(keep, 'OUTSIDE_FOLDER_CONFLICT', outside=['수업']); (keep / '수업').unlink()
        with self.assertRaisesRegex(ValueError, 'WORKSPACE_STATE_OVERLAP'): self.outside_preview(self.root / 'state')
        with self.assertRaisesRegex(ValueError, 'ABSOLUTE_DIRECTORY_PATH_REQUIRED'): self.outside_preview('보관')
        self.assertEqual(self.outside_preview(keep)['apply_blockers'], [], 'a good folder passes once the conditions hold')

    def test_names_already_in_the_outside_folder_get_a_suffix_and_its_folders_keep_their_spelling(self):
        keep = self.outside_setup(); (keep / NFD('수업')).mkdir(); (keep / NFD('수업') / '표.xlsx').write_bytes(b'THERE'); (keep / 'SUEOP.txt').write_bytes(b'x')
        p = self.outside_preview(); rows = self.rows(p)
        self.assertEqual((rows['수업/표.xlsx']['destination'], rows['수업/표.xlsx']['renamed']), (NFD('수업') + '/표 (1).xlsx', True), 'a taken name is avoided with a suffix inside the existing (NFD-spelled) folder')
        self.assertEqual(rows['수업/계획 자료/자료.pdf']['destination'], NFD('수업') + '/계획 자료/자료.pdf'); self.assertEqual(sorted(p['outside_new_folders']), ['_attachments', '_attachments/옛', NFD('수업') + '/계획 자료'])
        self.assertEqual(p['renamed_count'], 2); self.apply(p)
        self.assertEqual((keep / NFD('수업') / '표.xlsx').read_bytes(), b'THERE', 'never overwritten'); self.assertEqual((keep / NFD('수업') / '표 (1).xlsx').read_bytes(), b'XLSX')
        self.assertIn('[표](' + self.url(NFD('수업') + '/표 (1).xlsx') + ')', (self.vault / '수업/계획.md').read_text())
        self.recover(p['preview_id'], 'rollback'); self.assertEqual(self.outside_files(), ['SUEOP.txt', NFD('수업') + '/표.xlsx']); self.assertTrue((keep / NFD('수업')).is_dir(), 'a folder that was already there stays')

    def test_a_failed_rename_in_outside_mode_restores_the_vault_and_empties_the_outside_folder(self):
        from omniforge import note_path_transaction as tx
        keep = self.outside_setup(); before, times = self.bytes(), self.mtimes(); p = self.outside_preview(); real = tx.rename_file_exclusive; calls = []
        def flaky(a, x, b, y):
            calls.append(x)
            if len(calls) == 3: raise OSError(5, 'synthetic disk error')
            return real(a, x, b, y)
        with unittest.mock.patch.object(tx, 'rename_file_exclusive', flaky):
            with self.assertRaisesRegex(OSError, 'synthetic disk error'): self.apply(p)
        self.assertEqual(calls, ['첨부.pdf', '그림 1.png', '자료.pdf', '그림 1 (1).png', '첨부.pdf'], 'two moved (one out, one in), the third failed, both came back')
        self.assertEqual((self.bytes(), self.outside_files(), sorted(x.name for x in keep.iterdir())), (before, [], []), 'the vault is as before and the outside folders this call made are gone')
        self.assertEqual({k: v for k, v in self.mtimes().items() if (self.vault / k).is_dir()}, {k: v for k, v in times.items() if (self.vault / k).is_dir()})
        self.assertEqual(self.apply(p)['state'], 'completed', 'the same preview can be retried')
        # 밖 폴더에 끼어든 파일은 덮어쓰지 않는다.
        self.recover(p['preview_id'], 'rollback'); p = self.outside_preview(); real_move = vt.move_file; calls.clear()
        def intruder(t, m, strict):
            calls.append(m['path'])
            if len(calls) == 2: (keep / '수업/계획 자료').mkdir(parents=True, exist_ok=True); (keep / '수업/계획 자료/자료.pdf').write_bytes(b'INTRUDER')
            return real_move(t, m, strict)
        with unittest.mock.patch.object(vt, 'move_file', intruder):
            with self.assertRaisesRegex(ValueError, 'NOTE_OPERATIONS_OUTPUT_CHANGED'): self.apply(p)
        self.assertEqual((keep / '수업/계획 자료/자료.pdf').read_bytes(), b'INTRUDER'); self.assertEqual(self.bytes(), before)

    def test_recovery_check_names_a_changed_outside_file_by_its_full_path_and_rollback_refuses(self):
        keep = self.outside_setup(); p = self.outside_preview(); key = p['preview_id']; self.apply(p)
        (keep / '수업/표.xlsx').write_bytes(b'EDITED OUTSIDE'); edited = self.bytes()
        check = self.check(key); self.assertEqual((check['rollback']['ok'], check['rollback']['code'], check['rollback']['changed']), (False, 'NOTE_OPERATIONS_RECOVERY_SOURCE_CHANGED', [str(keep / '수업/표.xlsx')]))
        with self.assertRaisesRegex(ValueError, 'RECOVERY_SOURCE_CHANGED'): self.recover(key, 'rollback')
        self.assertEqual(self.bytes(), edited); self.assertEqual(self.outside_files(), ['_attachments/옛/첨부.pdf', '수업/계획 자료/자료.pdf', '수업/표.xlsx'])
        # 밖 폴더 자체가 바뀌면(같은 이름의 다른 폴더) 마무리도 되돌리기도 막힌다.
        (keep / '수업/표.xlsx').write_bytes(b'XLSX'); self.write('수업/새.pdf', b'NEW'); self.write('수업/새.md', '[[새.pdf]]\n'); p2 = self.outside_preview(); self.assertTrue(p2['apply_allowed'])
        other = self.root / '다른'; keep.rename(other); keep.mkdir()
        try:
            check = self.check(key); self.assertEqual((check['finish']['code'], check['rollback']['code']), ('NOTE_OPERATIONS_RECOVERY_PARENT_CHANGED',) * 2)
            with self.assertRaisesRegex(ValueError, 'ROOT_CHANGED'): self.apply(p2)
            self.assertEqual(self.outside_files(), [], 'nothing went into the folder that took the old one\'s place')
        finally: keep.rmdir(); other.rename(keep)

    def test_a_stop_after_the_journal_in_outside_mode_can_be_finished_or_rolled_back_from_the_recovery_list(self):
        class Crash(BaseException): pass
        keep = self.outside_setup(); before = self.bytes()
        for action in ('finish', 'rollback'):
            p = self.outside_preview(); key = p['preview_id']
            with unittest.mock.patch.object(vt, 'publish_note', side_effect=Crash()):
                with self.assertRaises(Crash): self.apply(p)
            self.assertEqual((self.journal(key)['state'], self.outside_files()), ('moving', ['_attachments/옛/첨부.pdf', '수업/계획 자료/자료.pdf', '수업/표.xlsx']), 'files moved, notes not yet')
            record = self.record(key); self.assertEqual((record['state'], record['can_finish'], record['can_rollback'], record['outside_root']), ('recovery_needed', True, True, str(keep)))
            result = self.recover(key, action)
            if action == 'finish':
                self.assertEqual((result['state'], result['outside_count']), ('completed', 3)); self.assertIn('[표](' + self.url('수업/표.xlsx') + ')', (self.vault / '수업/계획.md').read_text())
                self.recover(key, 'rollback')
            else: self.assertEqual(result['state'], 'rolled_back')
            self.assertEqual((self.bytes(), self.outside_files()), (before, []), action)

    def test_a_failure_while_making_outside_folders_still_removes_the_ones_already_made(self):
        # 검토 1: 폴더를 만들다 멈추면 그때까지 만든 폴더를 일지에 남겨 역순 복구가 지운다.
        keep = self.outside_setup(); before = self.bytes(); p = self.outside_preview(); real, real_make = os.mkdir, vt.make_folders; calls = []
        def failing(*args, **kwargs):
            calls.append(args[0])
            if len(calls) == 3: raise PermissionError(13, 'synthetic permission error')
            return real(*args, **kwargs)
        def make_with_failures(folder, t, strict):   # make_folders가 도는 동안만 mkdir를 흔든다
            with unittest.mock.patch.object(os, 'mkdir', failing): return real_make(folder, t, strict)
        with unittest.mock.patch.object(vt, 'make_folders', make_with_failures):
            with self.assertRaises(PermissionError): self.apply(p)
        self.assertEqual(calls[:3], ['_attachments', '수업', '옛'], 'two outside folders were made (shallow first), the third failed')
        self.assertEqual((sorted(x.name for x in keep.iterdir()), self.bytes()), ([], before), 'the two folders are gone and nothing moved')
        self.assertEqual(self.apply(p)['state'], 'completed'); self.recover(p['preview_id'], 'rollback'); self.assertEqual(self.outside_files(), [])

    def test_a_file_appearing_in_the_outside_folder_after_the_preview_stops_the_apply(self):
        keep = self.outside_setup(); p = self.outside_preview(); before = self.bytes()
        (keep / '수업').mkdir(); (keep / '수업/표.xlsx').write_bytes(b'LATE')
        with self.assertRaisesRegex(ValueError, 'SOURCE_CHANGED'): self.apply(p)
        self.assertEqual((self.bytes(), self.outside_files()), (before, ['수업/표.xlsx']), 'nothing moved; the late file is untouched')
        self.assertEqual(self.rows(self.outside_preview())['수업/표.xlsx']['destination'], '수업/표 (1).xlsx', 'a fresh preview steps around it')


if __name__ == '__main__': unittest.main()
