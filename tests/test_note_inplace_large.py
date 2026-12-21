"""Original applies on large folders (2026-10-21, build 36: "문서 수 한도" on a 3,229-note folder).

Limits count the notes that change, not every note in the folder. A body-only apply
swaps single files (note_inplace) and backs up only those; a folder too big for the
whole-tree transaction renames in place; a large selection runs in subfolder batches,
each with its own backup and restore point, resuming at the next batch after a stop.
Synthetic temporary folders only.
"""
import hashlib
import os
import time
import unicodedata
import unittest
from pathlib import Path
from urllib.parse import quote, unquote
from unittest.mock import patch

import test_note_operations as fixtures
from omniforge import markdown_batch as mb, note_inplace as inplace, note_jobs, note_operations as notes, note_path_transaction as tx

RULE = {'mode': 'mask', 'pattern_kind': 'literal', 'needle': '홍길동', 'mask_style': 'middle'}


class InplaceApplyTests(unittest.TestCase):
    tearDown = fixtures.NotesTests.tearDown
    write = fixtures.NotesTests.write
    call = fixtures.NotesTests.call

    def setUp(self):
        fixtures.NotesTests.setUp(self)
        self.app._note_backup_root = self.root / 'synthetic-private-backups'
        self.app._note_backup_root.mkdir(mode=0o700)

    def state(self):
        """Bytes and identity of every file under the source (change times excluded)."""
        found = {}
        for p in sorted(self.source.rglob('*')):
            if p.is_file():
                info = p.stat()
                found[p.relative_to(self.source).as_posix()] = (hashlib.sha256(p.read_bytes()).hexdigest(), info.st_ino, info.st_mtime_ns)
        return found

    def folders(self):
        return sorted(p.relative_to(self.source).as_posix() for p in self.source.rglob('*') if p.is_dir())

    def scan(self, stop_after=None):
        manager = self.app.markdown_batch
        scope = manager.open(str(self.source), True)
        real, seen = mb._blocks, []
        def stop(*args, **kwargs):
            yield from real(*args, **kwargs)
            seen.append(True)
            if stop_after and len(seen) == stop_after:
                for event in manager.events.values(): event.set()
        with patch.object(mb, '_blocks', side_effect=stop):
            job = manager.preview(scope['id'], {'all': True}, [RULE])
            for _ in range(2000):
                job = manager.status(job['id'])
                if not job['worker_active'] and job['state'] not in ('queued', 'reading'): break
                time.sleep(.005)
        return job

    def plan(self, job, **extra):
        body = dict(job_id=job['id'], include_body=True, include_filenames=False, include_folders=False,
                    save_mode='replace', create_backup=True, ack_partial=True)
        body.update(extra)
        return self.call('rename-preview', **body)

    def reviewed(self, plan):
        ids = [c['id'] for c in plan['candidates'] if c['selectable']]
        return ids, self.call('review', preview_id=plan['preview_id'], fingerprint=plan['fingerprint'], selected_ids=ids)

    def start(self, plan, reviewed=None):
        ids, review = reviewed or self.reviewed(plan)
        self.call('start-apply', preview_id=plan['preview_id'], fingerprint=plan['fingerprint'], selected_ids=ids,
                  selection_fingerprint=review['selection_fingerprint'], confirm_references=True, confirm_replace=True, create_backup=True)
        return self.wait(plan['preview_id'])

    def wait(self, key):
        for _ in range(4000):
            value = self.call('job-status', preview_id=key)
            if not value['worker_active']: return value
            time.sleep(.005)
        self.fail('worker stalled')

    def records(self):
        return self.call('recovery-list')['records']

    def notes_in(self, layout):
        """layout: folder -> (changed count, unchanged count)."""
        for folder, (changed, unchanged) in layout.items():
            prefix = folder + '/' if folder else ''
            for i in range(changed): self.write(f'{prefix}변경{i}.md', f'# 상담 {i}\n홍길동 학생과 상담\n![그림](그림.png)\n')
            for i in range(unchanged): self.write(f'{prefix}그대로{i}.md', f'# 기록 {i}\n바꿀 내용 없음\n')
            self.write(f'{prefix}그림.png', b'PNG ' + folder.encode())

    # ------------------------------------------------------------ body only

    def test_limit_counts_changed_notes_and_backs_up_only_those(self):
        self.notes_in({'1반': (2, 6), '2반': (1, 7), '': (0, 2)})
        with patch.object(notes, 'MAX_NOTES', 5):
            job = self.scan()
            with self.assertRaisesRegex(ValueError, 'DOCUMENT_LIMIT'):
                self.plan(job, save_mode='copy')
            plan = self.plan(job)
        self.assertEqual(plan['apply_plan']['changed_documents'], 3)
        self.assertEqual(plan['apply_plan']['batch_count'], 1)
        self.assertEqual(len([c for c in plan['candidates'] if c['selectable']]), 3)
        self.assertNotIn('before', plan['candidates'][0])
        record = notes.read_file(notes.state_root(self.app) / plan['preview_id'], 'preview.json', 32 * 1024 * 1024)
        self.assertNotIn('바꿀 내용 없음'.encode(), record, 'an unchanged note is not kept in private state')
        before, dirs = self.state(), self.folders()
        result = self.start(plan)
        self.assertEqual(result['state'], 'completed', result)
        after = self.state()
        changed = {k for k in before if before[k] != after[k]}
        self.assertEqual(changed, {'1반/변경0.md', '1반/변경1.md', '2반/변경0.md'})
        self.assertIn('홍○동', (self.source / '1반/변경0.md').read_text())
        for name in changed: self.assertEqual(before[name][2], after[name][2], 'the note keeps its modification time')
        backup = Path(result['result']['backup']['path'])
        self.assertEqual(sorted(p.relative_to(backup).as_posix() for p in backup.rglob('*.md')), sorted(changed))
        for name in changed:
            info = (backup / name).stat()
            self.assertEqual((hashlib.sha256((backup / name).read_bytes()).hexdigest(), info.st_ino), before[name][:2], 'the backup is the original file itself')
        self.assertEqual(tx.read_json(notes.state_root(self.app) / plan['preview_id'], 'transaction.json')['schema'], 'inplace-v1')
        self.assertEqual(self.folders(), dirs)
        restored = self.call('recover', preview_id=plan['preview_id'], recovery_action='rollback', confirm=True)
        self.assertEqual(restored['state'], 'rolled_back')
        self.assertEqual(self.state(), before)

    def test_edit_between_preview_and_apply_changes_nothing(self):
        self.notes_in({'1반': (3, 1)})
        plan = self.plan(self.scan())
        reviewed = self.reviewed(plan)
        (self.source / '1반/변경1.md').write_text('# 상담 1\n홍길동 학생과 상담 · 사용자가 고침\n')
        before = self.state()
        value = self.start(plan, reviewed)
        self.assertNotEqual(value['state'], 'completed')
        self.assertIn('SOURCE_CHANGED', value['error'])
        self.assertEqual(self.state(), before)

    def test_edit_after_apply_blocks_rollback_and_keeps_the_edit(self):
        self.notes_in({'1반': (2, 1)})
        plan = self.plan(self.scan())
        self.assertEqual(self.start(plan)['state'], 'completed')
        (self.source / '1반/변경0.md').write_text('적용 뒤 사용자가 고친 노트\n')
        before = self.state()
        check = self.call('recovery-check', preview_id=plan['preview_id'])
        self.assertFalse(check['rollback']['ok'])
        with self.assertRaisesRegex(ValueError, 'RECOVERY_SOURCE_CHANGED'):
            self.call('recover', preview_id=plan['preview_id'], recovery_action='rollback', confirm=True)
        self.assertEqual(self.state(), before)

    def test_stop_inside_a_batch_can_finish_or_roll_back(self):
        for action in ('finish', 'rollback'):
            with self.subTest(action=action):
                self.source = self.root / ('source-' + action); self.source.mkdir()
                self.notes_in({'1반': (4, 1)})
                plan = self.plan(self.scan())
                before = self.state()
                real, calls = inplace.exchange, []
                def stop(*args):
                    calls.append(args)
                    if len(calls) == 3: raise OSError('synthetic power loss')
                    return real(*args)
                with patch.object(inplace, 'exchange', side_effect=stop):
                    value = self.start(plan)
                self.assertEqual((value['state'], value['phase']), ('interrupted', 'committing'))
                half = self.state()
                self.assertEqual(len([k for k in before if before[k] != half[k]]), 2, 'two notes swapped, the rest untouched')
                check = self.call('recovery-check', preview_id=plan['preview_id'])
                self.assertTrue(check['finish']['ok'] and check['rollback']['ok'], check)
                done = self.call('recover', preview_id=plan['preview_id'], recovery_action=action, confirm=True)
                if action == 'rollback':
                    self.assertEqual(done['state'], 'rolled_back'); self.assertEqual(self.state(), before)
                else:
                    self.assertEqual(done['state'], 'completed')
                    self.assertTrue(all('홍○동' in (self.source / f'1반/변경{i}.md').read_text() for i in range(4)))

    # ------------------------------------------------------------- batches

    def test_batches_by_subfolder_stop_resume_and_undo_newest_first(self):
        self.notes_in({'1반': (4, 2), '2반': (3, 1), '3반': (3, 0)})
        with patch.object(inplace, 'BATCH_LIMIT', 4):
            plan = self.plan(self.scan())
            self.assertEqual(plan['apply_plan']['batch_count'], 3)
            self.assertEqual([b['folders'] for b in plan['apply_plan']['batches']], [['1반'], ['2반'], ['3반']])
            before = self.state()
            real, seen = inplace.finish, []
            def stop_after_first(app, folder, t, **kw):
                value = real(app, folder, t, **kw)
                if not seen: seen.append(True); note_jobs.update(app, plan['preview_id'], cancel=1)
                return value
            with patch.object(inplace, 'finish', side_effect=stop_after_first):
                value = self.start(plan)
            self.assertEqual(value['state'], 'cancelled', value)
            self.assertEqual(value['batches']['count'], 3)
            now = self.state()
            changed = {k for k in before if before[k] != now[k]}
            self.assertEqual(changed, {f'1반/변경{i}.md' for i in range(4)}, 'only the first batch applied; nothing mixed in')
            self.assertEqual(len(self.records()), 1)
            self.assertTrue(self.call('resume', preview_id=plan['preview_id'])['worker_active'])
            value = self.wait(plan['preview_id'])
        self.assertEqual(value['state'], 'completed', value)
        self.assertEqual(len(value['result']['batches']), 3)
        self.assertEqual(len(value['result']['documents']), 10)
        records = sorted(self.records(), key=lambda r: r['batch']['index'])
        self.assertEqual([(r['batch']['index'], r['batch']['count'], r['kind']) for r in records], [(0, 3, 'mask'), (1, 3, 'mask'), (2, 3, 'mask')])
        self.assertEqual(len({r['backup_root'] for r in records}), 3, 'each batch has its own backup')
        with self.assertRaisesRegex(ValueError, 'RECOVERY_LATER_BATCH_APPLIED'):
            self.call('recover', preview_id=records[0]['preview_id'], recovery_action='rollback', confirm=True)
        for record in reversed(records):
            self.assertEqual(self.call('recover', preview_id=record['preview_id'], recovery_action='rollback', confirm=True)['state'], 'rolled_back')
        self.assertEqual(self.state(), before)

    def test_undoing_a_split_apply_stops_its_preview_from_applying_again(self):
        self.notes_in({'1반': (3, 0), '2반': (3, 0)})
        job = self.scan()
        with patch.object(inplace, 'BATCH_LIMIT', 3):
            plan = self.plan(job)
            self.assertEqual(self.start(plan)['state'], 'completed')
        records = sorted(self.records(), key=lambda r: r['batch']['index'])
        self.assertEqual([r['batch_job_id'] for r in records], [job['id']] * 2)
        self.call('recover', preview_id=records[-1]['preview_id'], recovery_action='rollback', confirm=True)
        with self.assertRaisesRegex(ValueError, 'PREVIEW_UNDONE'): self.plan(job)
        self.assertEqual(self.call('job-status', preview_id=plan['preview_id'])['state'], 'completed', 'one batch is still applied')
        self.call('recover', preview_id=records[0]['preview_id'], recovery_action='rollback', confirm=True)
        self.assertEqual(self.call('job-status', preview_id=plan['preview_id'])['state'], 'rolled_back')
        self.assertTrue(self.call('job-status', preview_id=plan['preview_id'])['originals_touched'])

    def test_paused_scan_continues_after_a_split_apply(self):
        self.notes_in({'1반': (3, 0), '2반': (3, 0)})
        job = self.scan(stop_after=4)
        self.assertEqual(job['state'], 'cancelled'); self.assertEqual(job['checked_documents'], 4)
        with patch.object(inplace, 'BATCH_LIMIT', 2):
            plan = self.plan(job)
            self.assertEqual(plan['apply_plan']['batch_count'], 2)
            self.assertEqual(self.start(plan)['state'], 'completed')
        manager = self.app.markdown_batch
        self.assertEqual(manager.status(job['id'])['included_matches'], 0)
        manager.resume(job['id'])
        for _ in range(2000):
            final = manager.status(job['id'])
            if not final['worker_active'] and final['state'] not in ('queued', 'reading'): break
            time.sleep(.005)
        self.assertEqual(final['state'], 'preview_ready'); self.assertEqual(final['checked_documents'], 6)
        self.assertEqual(final['included_matches'], 2, 'the two notes the stop left unchecked still show their names')

    # --------------------------------------------------------------- paths

    def path_folder(self):
        self.write('홍길동 상담/기록.md', '# 기록\n홍길동 학생\n![사진](사진.png)\n')
        self.write('홍길동 상담/사진.png', b'PNG PHOTO')
        self.write('목차.md', '# 목차\n[[홍길동 상담/기록]]\n![사진](홍길동%20상담/사진.png)\n')
        self.write('홍길동.md', '# 홍길동\n개인 노트\n')
        self.write('다른 반/메모.md', '# 메모\n홍길동 언급\n')
        self.write('다른 반/그대로.md', '# 그대로\n')

    def test_folder_too_big_for_the_whole_tree_renames_in_place(self):
        self.path_folder()
        with patch.object(tx, 'MAX_ENTRIES', 5), patch.object(inplace, 'BATCH_LIMIT', 1):
            plan = self.plan(self.scan(), include_filenames=True, include_folders=True)
            self.assertEqual(plan['apply_plan']['mode'], 'inplace')
            self.assertGreaterEqual(plan['apply_plan']['renames'], 2)
            kinds = [b['kind'] for b in plan['apply_plan']['batches']]
            self.assertEqual(kinds[-1], 'paths'); self.assertIn('body', kinds)
            before, dirs = self.state(), self.folders()
            result = self.start(plan)
        self.assertEqual(result['state'], 'completed', result)
        self.assertTrue((self.source / '홍○동 상담/기록.md').is_file())
        self.assertTrue((self.source / '홍○동.md').is_file())
        self.assertFalse((self.source / '홍길동 상담').exists())
        toc = (self.source / '목차.md').read_text()
        self.assertIn('[[홍○동 상담/기록]]', toc); self.assertIn('(홍○동 상담/사진.png)', unquote(toc))
        self.assertIn('홍○동 언급', (self.source / '다른 반/메모.md').read_text())
        self.assertEqual((self.source / '홍○동 상담/사진.png').read_bytes(), b'PNG PHOTO')
        records = sorted(self.records(), key=lambda r: r['batch']['index'])
        for record in reversed(records):
            self.assertEqual(self.call('recover', preview_id=record['preview_id'], recovery_action='rollback', confirm=True)['state'], 'rolled_back')
        self.assertEqual(self.state(), before); self.assertEqual(self.folders(), dirs)

    def path_plan_reviewed(self):
        """A reviewed in-place path apply; Obsidian's workspace file exists before the preview."""
        self.path_folder()
        self.write('.obsidian/workspace.json', '{"open":"목차.md"}')
        with patch.object(tx, 'MAX_ENTRIES', 5):
            plan = self.plan(self.scan(), include_filenames=True, include_folders=True)
        self.assertEqual(plan['apply_plan']['mode'], 'inplace')
        return plan, self.reviewed(plan)

    def test_unrelated_edits_after_preview_do_not_stop_a_path_apply(self):
        plan, reviewed = self.path_plan_reviewed()
        # Obsidian saves its workspace, another tool saves a new note, the user edits an untouched note.
        self.write('.obsidian/workspace.json', '{"open":"새 기록.md"}')
        self.write('새 기록.md', '# 새 기록\n오늘 회의 정리\n')
        self.write('다른 반/그대로.md', '# 그대로\n사용자가 덧붙임\n')
        with patch.object(tx, 'MAX_ENTRIES', 5):
            result = self.start(plan, reviewed)
        self.assertEqual(result['state'], 'completed', result)
        self.assertTrue((self.source / '홍○동 상담/기록.md').is_file())
        self.assertIn('[[홍○동 상담/기록]]', (self.source / '목차.md').read_text())
        self.assertEqual((self.source / '새 기록.md').read_text(), '# 새 기록\n오늘 회의 정리\n')
        self.assertEqual((self.source / '다른 반/그대로.md').read_text(), '# 그대로\n사용자가 덧붙임\n')
        self.assertEqual((self.source / '.obsidian/workspace.json').read_text(), '{"open":"새 기록.md"}')

    def test_new_note_linking_a_renamed_path_still_stops_the_apply(self):
        plan, reviewed = self.path_plan_reviewed()
        # Its link would break: the apply never rewrites a note it did not preview.
        self.write('새 목차.md', '[[홍길동 상담/기록]]\n')
        before = self.state()
        with patch.object(tx, 'MAX_ENTRIES', 5):
            result = self.start(plan, reviewed)
        self.assertNotEqual(result['state'], 'completed')
        self.assertIn('SOURCE_CHANGED', result['error'])
        self.assertEqual(self.state(), before)

    def test_new_note_with_a_differently_encoded_link_still_stops(self):
        plan, reviewed = self.path_plan_reviewed()
        # Lowercase %-hex of the NFD spelling a Mac file name can carry.
        link = quote(unicodedata.normalize('NFD', '홍길동 상담')).lower()
        self.write('새 목차.md', f'[기록]({link}/기록.md)\n')
        with patch.object(tx, 'MAX_ENTRIES', 5):
            result = self.start(plan, reviewed)
        self.assertIn('SOURCE_CHANGED', result['error'])

    def test_note_whose_links_get_rewritten_stops_before_any_batch(self):
        plan, reviewed = self.path_plan_reviewed()
        # 목차 links the renamed folder; the user removes the link after the preview.
        self.write('목차.md', '# 목차\n링크는 지웠음\n')
        before = self.state()
        with patch.object(tx, 'MAX_ENTRIES', 5):
            result = self.start(plan, reviewed)
        self.assertIn('SOURCE_CHANGED', result['error'])
        self.assertEqual(self.state(), before)
        self.assertEqual(self.records(), [])

    def test_paused_preview_keeps_the_whole_folder_check(self):
        self.assertIsNone(notes.change_guard({'paused_preview': True, 'candidates': []}))
        self.assertFalse(notes.unrelated_change(self.source, None, '.obsidian/workspace.json'))

    def test_edit_to_a_written_note_or_a_new_file_at_a_new_name_still_stops(self):
        for change in ('edit', 'collision'):
            with self.subTest(change=change):
                self.tearDown(); self.setUp()
                plan, reviewed = self.path_plan_reviewed()
                if change == 'edit':self.write('다른 반/메모.md', '# 메모\n홍길동 언급 · 사용자가 고침\n')
                else:self.write('홍○동.md', '같은 이름의 새 노트\n')
                before = self.state()
                with patch.object(tx, 'MAX_ENTRIES', 5):
                    result = self.start(plan, reviewed)
                self.assertNotEqual(result['state'], 'completed')
                self.assertIn('SOURCE_CHANGED', result['error'])
                self.assertEqual(self.state(), before)

    def test_stop_between_renames_finishes_from_the_journal(self):
        self.path_folder()
        with patch.object(tx, 'MAX_ENTRIES', 5):
            plan = self.plan(self.scan(), include_filenames=True, include_folders=True)
            real, calls = inplace._do_rename, []
            def stop(*args):
                calls.append(args)
                if len(calls) == 2: raise OSError('synthetic power loss')
                return real(*args)
            with patch.object(inplace, '_do_rename', side_effect=stop):
                value = self.start(plan)
            self.assertEqual(value['state'], 'interrupted', value)
            self.assertTrue(value['resume_allowed'])
            self.assertTrue(self.call('resume', preview_id=plan['preview_id'])['worker_active'])
            value = self.wait(plan['preview_id'])
        self.assertEqual(value['state'], 'completed', value)
        self.assertTrue((self.source / '홍○동 상담/기록.md').is_file())
        self.assertIn('[[홍○동 상담/기록]]', (self.source / '목차.md').read_text())

    def test_stop_mid_swap_of_the_paths_batch_still_finishes(self):
        self.path_folder()
        with patch.object(tx, 'MAX_ENTRIES', 5):
            plan = self.plan(self.scan(), include_filenames=True, include_folders=True)
            self.assertEqual([b['kind'] for b in plan['apply_plan']['batches']], ['body', 'paths'])
            real, calls = inplace.write_progress, []
            def stop(folder, applied):
                calls.append(folder)
                # The body batch journals first; the paths batch stops after all its swaps
                # (홍길동.md is already its new inode) and before its first journal entry.
                if len(calls) == 2: raise OSError('synthetic power loss')
                return real(folder, applied)
            with patch.object(inplace, 'write_progress', side_effect=stop):
                value = self.start(plan)
            self.assertEqual(value['state'], 'interrupted', value)
            key = next(r['preview_id'] for r in self.records() if r['batch']['kind'] == 'paths')
            check = self.call('recovery-check', preview_id=key)
            self.assertTrue(check['finish']['ok'] and check['rollback']['ok'], check)
            self.assertTrue(self.call('resume', preview_id=plan['preview_id'])['worker_active'])
            value = self.wait(plan['preview_id'])
        self.assertEqual(value['state'], 'completed', value)
        self.assertTrue((self.source / '홍○동.md').is_file())
        self.assertIn('[[홍○동 상담/기록]]', (self.source / '목차.md').read_text())

    def test_notes_over_the_staging_limit_rename_in_place_even_when_the_folder_fits(self):
        # 2026-10-23: a 71 MB note folder (no attachments) fit the 512 MB tree transaction,
        # then rename-preview staged every note against the 64 MB limit: TOTAL_BYTES_LIMIT.
        self.path_folder()
        notes_bytes = sum(p.stat().st_size for p in self.source.rglob('*.md'))
        with patch.object(notes, 'MAX_BYTES', notes_bytes - 1):
            plan = self.plan(self.scan(), include_filenames=True, include_folders=True)
            self.assertEqual(plan['apply_plan']['mode'], 'inplace')
            before, dirs = self.state(), self.folders()
            result = self.start(plan)
        self.assertEqual(result['state'], 'completed', result)
        self.assertTrue((self.source / '홍○동 상담/기록.md').is_file())
        self.assertIn('[[홍○동 상담/기록]]', (self.source / '목차.md').read_text())
        for record in sorted(self.records(), key=lambda r: -r['batch']['index'] if r['batch'] else 0):
            self.assertEqual(self.call('recover', preview_id=record['preview_id'], recovery_action='rollback', confirm=True)['state'], 'rolled_back')
        self.assertEqual(self.state(), before); self.assertEqual(self.folders(), dirs)

    def test_folder_that_fits_keeps_the_whole_tree_transaction(self):
        self.path_folder()
        plan = self.plan(self.scan(), include_filenames=True, include_folders=True)
        self.assertEqual(plan['apply_plan']['mode'], 'tree')
        self.assertEqual(self.start(plan)['state'], 'completed')
        self.assertIn('original_manifest', tx.read_json(notes.state_root(self.app) / plan['preview_id'], 'transaction.json'))

    def test_attachments_beyond_the_workspace_list_limit_still_apply(self):
        # Build 39: 3,190 notes with 85,299 attachments stopped at WORKSPACE_SCAN_LIMIT (20,000)
        # before anything was staged, for every scope choice.
        from omniforge import workspace_tools as w
        self.path_folder()
        for i in range(12): self.write(f'첨부/img-{i}.png', b'PNG %d' % i)
        with patch.object(w, 'MAX_SCAN_ENTRIES', 8), patch.object(tx, 'MAX_ENTRIES', 5):
            with self.assertRaisesRegex(ValueError, 'WORKSPACE_SCAN_LIMIT'): w._walk(self.source)
            job = self.scan()
            self.assertEqual(self.call('attachment-check', job_id=job['id'], include_attachments=True)['attachment_renames'], 0)
            self.assertEqual(self.plan(job)['apply_plan']['mode'], 'inplace', 'body only')
            plan = self.plan(self.scan(), include_filenames=True, include_folders=True)
            self.assertEqual(plan['apply_plan']['mode'], 'inplace')
            record = tx.read_json(notes.state_root(self.app) / plan['preview_id'], 'preview.json')
            self.assertEqual(record['inventory'], [], 'the folder list is kept once, as tree_manifest')
            self.assertIn('첨부/img-11.png', record['tree_manifest']['files'])
            before = self.state()
            self.assertEqual(self.start(plan)['state'], 'completed')
        self.assertIn('[[홍○동 상담/기록]]', (self.source / '목차.md').read_text())
        for record in sorted(self.records(), key=lambda r: -r['batch']['index'] if r['batch'] else 0):
            self.call('recover', preview_id=record['preview_id'], recovery_action='rollback', confirm=True)
        self.assertEqual(self.state(), before)

    def test_transaction_record_too_big_to_read_back_is_refused_before_any_swap(self):
        self.notes_in({'1반': (3, 0)})
        plan = self.plan(self.scan())
        before = self.state()
        with patch.object(inplace, 'MAX_TRANSACTION_RECORD', 1024):
            value = self.start(plan)
        self.assertIn('TRANSACTION_RECORD_LIMIT', value['error'])
        self.assertEqual(self.state(), before)
        self.assertFalse((notes.state_root(self.app) / plan['preview_id'] / 'transaction.json').exists())

    def test_indexed_relocation_matches_the_sequential_scan(self):
        import posixpath, random
        def sequential(path, renames):
            for r in renames:
                old = posixpath.join(r['parent'], r['old']) if r['parent'] else r['old']
                if path == old or path.startswith(old + '/'):
                    path = (posixpath.join(r['parent'], r['new']) if r['parent'] else r['new']) + path[len(old):]
            return path
        rnd = random.Random(3); names = ['a', 'b', 'c', 'a2', 'b2']
        for _ in range(300):
            paths = ['/'.join(rnd.choice(names) for _ in range(rnd.randint(1, 4))) for _ in range(8)]
            renames = []
            for _ in range(rnd.randint(0, 12)):
                parts = rnd.choice(paths).split('/'); depth = rnd.randint(1, len(parts))
                renames.append({'parent': '/'.join(parts[:depth - 1]), 'old': parts[depth - 1], 'new': rnd.choice(names), 'kind': 'dir'})
            moves = inplace.Relocation(renames)
            for path in paths:
                start = rnd.randint(0, len(renames)); end = rnd.randint(start, len(renames))
                self.assertEqual(moves.at(path, start, end), sequential(path, renames[start:end]), (path, renames, start, end))
                self.assertEqual(inplace.relocate(path, renames), sequential(path, renames))

    def test_split_by_folder_keeps_whole_subfolders(self):
        items = [{'path': p} for p in ['a/1.md', 'a/2.md', 'a/x/3.md', 'a/x/4.md', 'a/x/5.md', 'b/1.md', 'c.md']]
        groups = [[c['path'] for c in g] for g in inplace.split_by_folder(items, 3)]
        self.assertEqual(groups, [['a/1.md', 'a/2.md'], ['a/x/3.md', 'a/x/4.md', 'a/x/5.md'], ['b/1.md', 'c.md']])
        self.assertTrue(all(len(g) <= 3 for g in groups))


if __name__ == '__main__':
    unittest.main()
