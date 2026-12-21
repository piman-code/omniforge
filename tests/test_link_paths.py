"""Link destinations Obsidian can resolve: a comma in a folder name is written as a comma, never %2C."""
import unittest
from urllib.parse import unquote

from omniforge import structure_jobs, vault_sync
from omniforge.link_paths import destination


class LinkPathTests(unittest.TestCase):
    def test_reserved_characters_stay_as_written_and_the_rest_is_encoded(self):
        self.assertEqual(destination('_images/2025, 연수 자료/그림 (1).png'),
                         '_images/2025,%20%EC%97%B0%EC%88%98%20%EC%9E%90%EB%A3%8C/%EA%B7%B8%EB%A6%BC%20%281%29.png')
        self.assertEqual(destination('R&D/A+B=C;@$.png'), 'R&D/A+B=C;@$.png')
        for name in ('_images/2025, 연수 자료/그림 (1).png', 'R&D/A+B=C;@$.png', 'a#b/c?.png', 'a:b/c.png', 'x&amp;y/a.png'):
            with self.subTest(name=name):
                written = destination(name)
                self.assertEqual(unquote(written), name, 'the path reads back unchanged')
                for kept in ('%2C', '%3B', '%40', '%3D', '%2B', '%24'): self.assertNotIn(kept, written)

    def test_what_would_change_the_link_stays_encoded(self):
        self.assertEqual(destination('a#b/c?.png'), 'a%23b/c%3F.png')
        self.assertEqual(destination('a:b/c.png'), 'a%3Ab/c.png', 'never a URL scheme')
        self.assertEqual(destination('x&amp;y/a.png'), 'x%26amp;y/a.png', 'never an HTML entity')
        self.assertEqual(destination('a b<c>.png'), 'a%20b%3Cc%3E.png')

    def test_vault_save_writes_a_comma_folder_with_its_comma(self):
        moves = {'문서_images/그림.png': '_images/2025, 연수/그림.png'}
        text = '앞\n![그림](<문서_images/그림.png>)\n![둘](문서_images/그림.png)\n'
        result = vault_sync.rewrite_links(text, '문서.md', moves, set())
        result = result[0] if isinstance(result, tuple) else result
        self.assertNotIn('%2C', result)
        self.assertIn('](<_images/2025,%20%EC%97%B0%EC%88%98/', result)
        self.assertIn('](_images/2025,%20%EC%97%B0%EC%88%98/', result)

    def test_image_link_repair_writes_a_comma_folder_with_its_comma(self):
        self.assertEqual(structure_jobs.destination('old%20name.png', '_images/가, 나/그림.png', False),
                         '_images/%EA%B0%80,%20%EB%82%98/%EA%B7%B8%EB%A6%BC.png')


if __name__ == '__main__':
    unittest.main()
