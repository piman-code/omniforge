"""Whole-job read-only masking browse, including pagination and no selection mutation."""
import unittest
import test_note_operations as base

class MaskBrowseTests(unittest.TestCase):
    setUp=base.NotesTests.setUp
    tearDown=base.NotesTests.tearDown
    write=base.NotesTests.write
    batch=base.NotesTests.batch
    def test_browse_full_job_does_not_change_selection(self):
        self.write('합성.md', ('가온고등학교 010-1234-5678\n'*105)+'문서번호: 교무부-2026-1234\n')
        rules=[{'mode':'mask','pattern_kind':kind,'mask_style':'type'} for kind in ['school','phone','document_number']]
        job=self.batch(rules); workspace=self.app.markdown_batch
        before=workspace.status(job)
        page=workspace.matches(job,pattern_kind='school',limit=100)
        self.assertEqual(page['total'],105)
        self.assertEqual(len(page['items']),100)
        self.assertTrue(all(m['pattern_kind']=='school' for m in page['items']))
        self.assertEqual(len(workspace.matches(job,offset=100,pattern_kind='school')['items']),5)
        self.assertEqual(workspace.matches(job,pattern_kind='document_number')['total'],1)
        self.assertEqual(workspace.matches(job,pattern_kind='name')['items'],[])
        self.assertEqual(workspace.status(job)['included_matches'],before['included_matches'])
        with self.assertRaises(ValueError):workspace.matches(job,pattern_kind='school OR 1=1')
