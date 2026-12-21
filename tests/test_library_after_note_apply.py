"""QA 2026-10-21 1-1: convert a folder, apply privacy masking to the conversion result in place
("원본에 적용"), then come back to the conversion tab (or reopen the app). The conversion history must
survive and say which side another tab changed; a folder replaced by anything else still stops.
Synthetic folders under the product .local-runs boundary only; backups stay in the temp folder."""
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from omniforge import convert as core, library, workspace_tools as w
from test_note_operations import App


class LibraryAfterNoteApplyTests(unittest.TestCase):
    def setUp(self):
        base = core.PROJECT / '.local-runs'; base.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix='library-note-apply-', dir=base)
        self.root = Path(self.temp.name).resolve()
        self.app = App(self.root)
        self.app._note_backup_root = self.root / 'backups'; self.app._note_backup_root.mkdir(mode=0o700)
        self.source = self.root / 'source'; self.source.mkdir()
        (self.source / '상담.md').write_text('# 상담\n김가상 학생 상담\n')
        self.manager = library.Libraries(self.app.root)
        registered = self.manager.register(str(self.source), '', True)
        self.library_id, self.output = registered['id'], Path(registered['output_root'])
        # What a finished conversion leaves in the result folder (the note the privacy tab then masks).
        (self.output / '상담.md').write_text('# 상담\n김가상 학생 상담\n')
        self.queue = self.manager.create_queue(self.library_id, self.manager.scan(self.library_id)['generation'],
                                               self.app.root / 'queues', uuid.uuid4().hex)

    def tearDown(self):
        self.app.markdown_batch.close(); self.temp.cleanup()

    def call(self, action, **body): return w.workspace_tools_operation(self.app, 'notes/' + action, body)

    def apply_in_place(self, folder, query, replacement):
        """The privacy/MD tab's original apply on folder: preview, review, start-apply with a backup."""
        batch = self.app.markdown_batch
        scope = batch.open(str(folder), True)
        job = batch.preview(scope['id'], {'all': True}, [{'query': query, 'replacement': replacement, 'operation': 'replace'}])
        for _ in range(500):
            job = batch.status(job['id'])
            if job['state'] not in ('queued', 'reading'): break
            time.sleep(.01)
        self.assertEqual(job['state'], 'preview_ready', job.get('error'))
        plan = self.call('rename-preview', job_id=job['id'], include_body=True, include_filenames=False, save_mode='replace', create_backup=True)
        ids = [c['id'] for c in plan['candidates'] if c['selectable']]
        review = self.call('review', preview_id=plan['preview_id'], fingerprint=plan['fingerprint'], selected_ids=ids)
        self.call('start-apply', preview_id=plan['preview_id'], fingerprint=plan['fingerprint'], selected_ids=ids,
                  selection_fingerprint=review['selection_fingerprint'], confirm_references=True, confirm_replace=True, create_backup=True)
        for _ in range(1000):
            value = self.call('job-status', preview_id=plan['preview_id'])
            if not value['worker_active']: break
            time.sleep(.005)
        self.assertEqual(value['state'], 'completed', value)
        return plan['preview_id']

    def reopen(self):
        """What the conversion tab reads again after a tab switch or app restart."""
        manager = library.Libraries(self.app.root)
        page = manager.page(self.library_id)
        binding = library.load_binding(self.queue)
        return manager, page, binding

    def test_result_masked_in_place_keeps_the_conversion_history(self):
        before = library.identity(self.output)
        preview = self.apply_in_place(self.output, '김가상', '(이름)')
        # A body-only original apply swaps single files: the folder keeps its identity,
        # and the in-place journal is what says another tab changed it.
        self.assertEqual(library.identity(self.output), before, 'the folder itself is not replaced')
        self.assertIn('(이름)', (self.output / '상담.md').read_text())
        manager, page, binding = self.reopen()
        self.assertEqual(page['changed_elsewhere'], {'input': False, 'output': True})
        self.assertEqual(binding['config']['output_root'], str(self.output))
        self.assertEqual(manager.list()['items'][0]['id'], self.library_id, 'not "unavailable"')
        # Undoing the apply in the restore points brings the original folder back: nothing changed elsewhere.
        self.assertEqual(self.call('recover', preview_id=preview, recovery_action='rollback', confirm=True)['state'], 'rolled_back')
        self.assertEqual(self.reopen()[1]['changed_elsewhere'], {'input': False, 'output': False})

    def test_selecting_the_same_folder_again_keeps_its_history(self):
        self.apply_in_place(self.output, '김가상', '(이름)')
        # The same history comes back instead of a fresh registration where every document is "대기".
        self.assertEqual(library.Libraries(self.app.root).register(str(self.source), '', True)['id'], self.library_id)

    def test_two_applies_in_a_row_still_trace_back(self):
        self.apply_in_place(self.output, '김가상', '(이름)')
        self.apply_in_place(self.output, '상담\n', '면담\n')
        self.assertEqual(self.reopen()[1]['changed_elsewhere'], {'input': False, 'output': True})

    def test_source_masked_in_place_is_named_as_the_source_side(self):
        self.apply_in_place(self.source, '김가상', '(이름)')
        # The result folder lives inside the source and was replaced with it; both sides are reported.
        page = self.reopen()[1]
        self.assertTrue(page['changed_elsewhere']['input'])

    def test_a_folder_replaced_outside_the_app_still_stops(self):
        self.output.rename(self.root / 'moved-aside'); self.output.mkdir()
        with self.assertRaisesRegex(ValueError, 'LIBRARY_ROOT_CHANGED'): library.Libraries(self.app.root).page(self.library_id)
        with self.assertRaisesRegex(ValueError, 'LIBRARY_ROOT_CHANGED'): library.load_binding(self.queue)


if __name__ == '__main__':
    unittest.main()
