"""Synthetic checks of text masking (links, paths, numbers, secrets). No AI is involved."""
from pathlib import Path
import unittest

from omniforge import text_masking
from omniforge.text_masking import MaskError, sanitize


NO_PERSONAL_RULES = dict(name=False, phone=False, rrn=False, card=False, email=False, account=False, birth_date=False, secret=False)


class SanitizationTests(unittest.TestCase):
    def test_module_is_stable_product(self):
        expected = Path(__file__).resolve().parents[1] / 'src/omniforge/text_masking.py'
        self.assertEqual(Path(text_masking.__file__).resolve(), expected)

    def test_wiki_targets_aliases_and_embeds_are_removed(self):
        for token in ('![[attachments/private-scan.png]]',
                      '[[records/private-note|private-alias]]',
                      '[[records/private-note#private-heading]]',
                      '![[records/private-note#^private-block|300]]'):
            with self.subTest(token=token):
                result, count = sanitize('before ' + token + ' after', NO_PERSONAL_RULES)
                self.assertEqual(count, 1)
                self.assertNotIn('private', result)
                self.assertTrue(result.startswith('before '))
                self.assertTrue(result.endswith(' after'))

    def test_common_local_paths_are_removed_without_eating_prose(self):
        paths = ['/Volumes/private-vault/records/private-note.md',
                 '/Users/synthetic/private.md', '/home/synthetic/private.md',
                 '/private/tmp/private.md', '/tmp/private.md', '/etc/private.conf',
                 '/mnt/private/note.md', '~/private/note.md',
                 r'C:\private\note.md', 'C:/private/note.md',
                 r'\\synthetic-server\private\note.md',
                 '"/Volumes/private vault/private note.md"',
                 "'/Users/private user/private note.md'",
                 '`C:\\private folder\\private note.md`']
        for path in paths:
            with self.subTest(path=path):
                result, count = sanitize('before (' + path + ') after\nnext', NO_PERSONAL_RULES)
                self.assertEqual(result, 'before ([주소 제외]) after\nnext')
                self.assertEqual(count, 1)

    def test_ordinary_slash_content_is_preserved(self):
        source = '1/2, 2026/10/18, input/output, km/h, yes/no, A:B, word/home/example'
        self.assertEqual(sanitize(source, NO_PERSONAL_RULES), (source, 0))

    def test_multiline_tokens_preserve_evidence_line_numbers(self):
        source = 'first\n![[private\nattachment.png]]\n[[private\nnote|alias]]\nlast evidence\n'
        result, _ = sanitize(source, NO_PERSONAL_RULES)
        self.assertEqual(result.count('\n'), source.count('\n'))
        self.assertEqual(result.splitlines()[5], 'last evidence')
        self.assertNotIn('private', result)

    def test_existing_markdown_and_url_exclusions_still_work(self):
        source = ('![private](attachments/private.png)\n'
                  '[private](relative/private.md)\n'
                  '[private-ref]: relative/private.md\n'
                  'https://example.invalid/private\nfile:///Volumes/private/note.md\n')
        result, _ = sanitize(source, NO_PERSONAL_RULES)
        self.assertNotIn('private', result)
        self.assertEqual(result.count('\n'), source.count('\n'))


    def test_account_birth_date_and_secret_are_hidden_by_default_like_the_privacy_tab(self):
        token = 'sk-proj-' + ('Ab3D' * 20)
        source = ('입금 계좌: 신한은행 110-123-456789\n생년월일: 2001.4.7.\n'
                  '| 생년월일 |\n| --- |\n| 2001. 4. 7. |\nOPENAI_API_KEY=' + token + '\n회의 2001. 4. 7.\n')
        result, _ = sanitize(source, {})
        for value in ('110-123-456789', '2001.4.7', '2001. 4. 7. |', token):
            self.assertNotIn(value, result)
        self.assertIn('회의 2001. 4. 7.', result, 'a date with no birth cue is not a birth date')
        self.assertEqual(result.count('\n'), source.count('\n'))
        kept, _ = sanitize(source, dict(account=False, birth_date=False, secret=False))
        for value in ('110-123-456789', '2001.4.7', token):
            self.assertIn(value, kept)

    def test_mask_rules_accept_the_new_kinds_and_keep_rejecting_unknown_ones(self):
        self.assertEqual(text_masking.mask_rules({'account': False, 'birth_date': True, 'secret': True})['account'], False)
        listed = text_masking.mask_rules([{'pattern_kind': 'account'}, {'pattern_kind': 'secret'}])
        self.assertEqual((listed['account'], listed['secret'], listed['birth_date']), (True, True, False))
        for bad in ({'school': True}, [{'pattern_kind': 'school'}], {'secret': 'yes'}):
            with self.assertRaises(MaskError):
                text_masking.mask_rules(bad)


if __name__ == '__main__':
    unittest.main()
