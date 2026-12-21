"""Preserved synthetic format/queue/API units, not real conversion evidence.

Fake parser output tests orchestration and qualification rejection only. No
installed parser is invoked, no socket is bound, and no user document is read.
"""
from contextlib import redirect_stdout
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from omniforge import batch, convert as core, documents



class PreservedFixtures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        parent = Path(tempfile.mkdtemp(prefix='omniforge-queue-contract-'))
        cls.root = Path(tempfile.mkdtemp(prefix='synthetic-format-units-', dir=parent))

    def setUp(self):
        self.area = Path(tempfile.mkdtemp(prefix=self._testMethodName + '-', dir=self.root))
        self.inputs = self.area / 'synthetic-inputs'
        self.inputs.mkdir()
        core.write_new(self.inputs / 'synthetic-fixtures.json', {'synthetic': True})
        boundary = patch.object(core, 'PROJECT', self.area)
        boundary.start(); self.addCleanup(boundary.stop)
        patcher = patch.object(core, 'DATA_ROOT', self.inputs)
        patcher.start()
        self.addCleanup(patcher.stop)

    def source(self, suffix):
        result = self.inputs / ('fixture' + suffix)
        core.write_new(result, b'SYNTHETIC ONLY: invalid document parser fixture\n')
        return result


class MixedFormatQueueTests(PreservedFixtures):
    def setUp(self):
        super().setUp()
        self.executed = []
        self.profile_revision = {'.pdf': '1', '.hwp': '1', '.docx': '1'}
        for patcher in (patch.object(core, 'conversion_profile', side_effect=lambda *args, **kwargs: self.profile(Path('fixture.pdf'))),
                        patch.object(documents, 'conversion_profile', side_effect=self.profile),
                        patch.object(core, 'convert', side_effect=self.fixture_convert),
                        patch.object(documents, 'convert', side_effect=self.fixture_convert)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def profile(self, source, *, ocr_mode='basic', markdown_with_html=False):
        if source.suffix.lower() == '.xls':
            raise ValueError('ANYDOC_XLS_UNSUPPORTED')
        return {'schema': 'synthetic-format.v1',
                'engine': {'name': 'SYNTHETIC_ONLY_' + source.suffix,
                           'version': self.profile_revision[source.suffix.lower()]},
                'options': {'format': source.suffix.lower()[1:], 'synthetic_only': True},
                'implementation_sha256': {'synthetic-format-fixture': '1'}}

    def fixture_convert(self, source, root, timeout=120, **kwargs):
        self.assertEqual(core.digest(source), kwargs['expected_source_hash'])
        self.assertIsNotNone(kwargs['lock_fd'])
        self.assertFalse(kwargs['cancelled']())
        run = core.allocate_run(root)
        self.executed.append((source.suffix.lower(), run))
        profile = self.profile(source)
        record = {'status': 'converted', 'synthetic_test_only': True,
                  'source_id': 'sha256:' + core.digest(source),
                  'conversion_key': core.conversion_key(core.digest(source), profile),
                  'conversion_profile': profile, 'engine': profile['engine'],
                  'input_format': source.suffix.lower()[1:],
                  'source_unchanged': True, 'copy_unchanged': True,
                  'quality': {'status': 'needs_review'}}
        kwargs['on_started'](run, record)
        (run / 'results').mkdir()
        core.write_new(run / 'results/source.md', '# Synthetic output only\nNo real conversion was run.\n')
        core.write_new(run / 'results/quality.json', {'status': 'needs_review', 'synthetic_test_only': True})
        record['artifacts'] = [{'path': name, 'sha256': core.digest(run / 'results' / name)}
                               for name in ('source.md', 'quality.json')]
        core.write_new(run / 'results/manifest.json', record)
        core.write_new(run / 'completed.json', {'status': 'completed',
                       'manifest_sha256': core.digest(run / 'results/manifest.json')})
        return run, record

    def run_queue(self, queue, **options):
        with redirect_stdout(io.StringIO()):
            return batch.run_queue(queue, **options)

    def test_mixed_pdf_hwp_ids_independent_profiles_and_receipt_reuse(self):
        pdf, hwp = self.source('.pdf'), self.source('.hwp')
        queue = batch.create_queue([pdf, hwp], self.area / 'queues')
        first = self.run_queue(queue)
        self.assertEqual({item['id'] for item in first['items']}, {'PDF001', 'DOC002'})
        self.assertEqual(first['counts']['completed'], 2)
        self.assertEqual(first['quality_needs_review'], 2)
        db = batch.connect(queue)
        try:
            profiles = [json.loads(row['profile_json']) for row in db.execute('SELECT profile_json FROM attempts')]
        finally:
            db.close()
        self.assertEqual({value['options']['format'] for value in profiles}, {'pdf', 'hwp'})
        self.run_queue(queue)
        self.assertEqual(len(self.executed), 2, 'Valid DOC receipts reuse without invoking parser')
        self.profile_revision['.hwp'] = '2'
        changed = self.run_queue(queue)
        by_id = {value['id']: value for value in changed['items']}
        self.assertEqual(by_id['PDF001']['attempts'], 1)
        self.assertEqual(by_id['DOC002']['attempts'], 2)
        self.assertIn('engine_changed', by_id['DOC002']['reasons'])
        self.assertEqual([kind for kind, _ in self.executed], ['.hwp', '.pdf', '.hwp'])

    def test_profile_failure_isolated_and_remaining_docx_continues(self):
        xls, docx = self.source('.xls'), self.source('.docx')
        queue = batch.create_queue([xls, docx], self.area / 'queues')
        state = self.run_queue(queue)
        self.assertEqual([value['state'] for value in state['items']], ['failed', 'completed'])
        self.assertEqual(state['items'][0]['error'], 'ANYDOC_XLS_UNSUPPORTED')
        self.assertEqual(state['items'][0]['attempts'], 0)
        self.assertEqual([kind for kind, _ in self.executed], ['.docx'])

    def test_xls_adapter_loads_only_existing_kordoc_receipt(self):
        receipt = {'id': 'kordoc', 'version': 'local-existing'}
        with patch.object(documents.tools, 'active', return_value=receipt) as active:
            result = documents._runtime(self.inputs / 'synthetic.xls', {'detected_format': 'xls'})
        active.assert_called_once_with('kordoc')
        self.assertEqual(result['adapter'], 'legacy-xls')

    def test_edited_doc_markdown_preserved_with_separate_reconversion_candidate(self):
        queue = batch.create_queue([self.source('.hwp')], self.area / 'queues')
        old = Path(self.run_queue(queue)['items'][0]['run'])
        edited = 'Human edited SYNTHETIC document. Preserve exact bytes.\n'
        (old / 'results/source.md').write_text(edited)
        self.assertEqual(batch.status(queue)['items'][0]['state'], 'result_changed')
        new = Path(self.run_queue(queue)['items'][0]['run'])
        self.assertNotEqual(old, new)
        self.assertEqual((old / 'results/source.md').read_text(), edited)
        self.assertFalse(json.loads((new / 'candidate.json').read_text())['automatically_replaced_previous'])
        self.assertIn('Human edited', (new / 'comparison.diff').read_text())
        self.assertTrue(core.is_complete(new))



    def test_document_worker_error_keeps_next_document_and_completed_receipt(self):
        bad=self.source('.hwp'); good=self.source('.docx')
        queue=batch.create_queue([bad,good],self.area/'queues')
        def convert(source,*args,**kwargs):
            if source.suffix=='.hwp':raise RuntimeError('LOCAL_DOCUMENT_WORKER_FAILED')
            return self.fixture_convert(source,*args,**kwargs)
        with patch.object(documents,'convert',side_effect=convert):
            result=self.run_queue(queue)
        self.assertEqual([r['state'] for r in result['items']],['failed','completed'])
        self.assertEqual(result['items'][0]['error'],'LOCAL_DOCUMENT_WORKER_FAILED')
        run=Path(result['items'][1]['run']);before=(run/'completed.json').read_bytes()
        with patch.object(documents,'convert',side_effect=AssertionError('valid completion must reuse')):
            self.run_queue(queue)
        self.assertEqual((run/'completed.json').read_bytes(),before)

    def test_guardian_failure_is_protective_stop_not_silent_continuation(self):
        queue=batch.create_queue([self.source('.hwp'),self.source('.docx')],self.area/'queues')
        with patch.object(documents,'convert',side_effect=RuntimeError('PROCESS_GUARDIAN_UNAVAILABLE')):
            with self.assertRaisesRegex(RuntimeError,'PROCESS_GUARDIAN_UNAVAILABLE'):self.run_queue(queue)
        self.assertEqual(self.executed,[])
        with batch.connect(queue) as db:
            self.assertEqual(db.execute('SELECT state FROM control').fetchone()[0],'stopped')

if __name__=='__main__':unittest.main()
