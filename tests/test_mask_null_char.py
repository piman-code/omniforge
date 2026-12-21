"""A stray NUL left in a converted note's table cell (valid UTF-8 text) is read and masked
like any other character, so one such note no longer blocks the original-location apply."""
import unittest
import test_note_operations as fixtures
import test_md_original_apply

NOTE = '| 이름 | 연락처 |\n|---|---|\n| <td>가\x00 나\x00</td> | 010-1234-5678 |\n'


class MaskNullCharTests(unittest.TestCase):
    tearDown = fixtures.NotesTests.tearDown
    write = fixtures.NotesTests.write
    call = fixtures.NotesTests.call
    batch = fixtures.NotesTests.batch
    review = fixtures.NotesTests.review
    plan = test_md_original_apply.MarkdownOriginalApplyTests.plan
    start = test_md_original_apply.MarkdownOriginalApplyTests.start

    def setUp(self):
        fixtures.NotesTests.setUp(self)
        self.app._note_backup_root = self.root / 'synthetic-private-backups'
        self.app._note_backup_root.mkdir(mode=0o700)
        self.write('명단/연락처.md', NOTE)
        self.write('명단/보통.md', '연락 010-9876-5432\n')

    def test_nul_note_is_scanned_masked_and_keeps_its_nul(self):
        plan = self.plan([{'mode': 'mask', 'pattern_kind': 'phone', 'needle': '', 'mask_style': 'type'}])
        self.assertEqual({c['path'] for c in plan['candidates'] if c['selectable']}, {'명단/연락처.md', '명단/보통.md'})
        result = self.start(plan)
        self.assertEqual(result['state'], 'completed', result)
        changed = (self.source / '명단/연락처.md').read_text()
        self.assertNotIn('010-1234-5678', changed)
        self.assertEqual(changed.count('\x00'), 2)
        self.assertEqual(changed.replace('010-****-****', '010-1234-5678'), NOTE)


if __name__ == '__main__':
    unittest.main()
