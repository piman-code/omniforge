"""Appearance preference: day/night and text size are saved side by side; each save keeps the other value."""
import json
from pathlib import Path
import tempfile
import unittest
from omniforge.ui_preferences import read, write, NAME


class AppearancePreferenceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='omniforge-appearance-')).resolve()

    def test_defaults_and_old_files_without_text_size(self):
        self.assertEqual(read(self.root), {'version': 1, 'mode': 'system'})
        (self.root / NAME).write_text(json.dumps({'version': 1, 'mode': 'dark'}))
        self.assertEqual(read(self.root), {'version': 1, 'mode': 'dark'})

    def test_text_size_and_mode_keep_each_other(self):
        self.assertEqual(write(self.root, {'mode': 'dark'}), {'version': 1, 'mode': 'dark'})
        self.assertEqual(write(self.root, {'text_size': 'large'}), {'version': 1, 'mode': 'dark', 'text_size': 'large'})
        self.assertEqual(write(self.root, {'mode': 'light'}), {'version': 1, 'mode': 'light', 'text_size': 'large'})
        self.assertEqual(read(self.root), {'version': 1, 'mode': 'light', 'text_size': 'large'})

    def test_every_guided_tab_can_be_marked_seen(self):
        # The screen sends the tab key of the guide it closed. ① 문서를 노트로 바꾸기 is 'vault'; it was refused until build 122.
        import re
        shell = (Path(__file__).resolve().parents[1] / 'src/omniforge/web_static/ux_shell.js').read_text()
        guides = shell[shell.index('const GUIDES'):]
        keys = set(re.findall(r"^\s{4}(\w+):\[\[", guides[:guides.index('};')], re.M))
        self.assertIn('vault', keys)
        for key in sorted(keys):
            self.assertIn(key, write(self.root, {'guides_seen': [key]}).get('guides_seen', []), key)
        self.assertIn('vault', read(self.root)['guides_seen'])
        with self.assertRaises(ValueError):
            write(self.root, {'guides_seen': ['nope']})

    def test_invalid_requests_and_files_are_refused(self):
        for body in ({}, {'mode': 'sepia'}, {'text_size': 'huge'}, {'text_size': 'large', 'path': '/x'}, [], {'mode': 'dark', 'token': 't'}):
            with self.assertRaises(ValueError, msg=body):
                write(self.root, body)
        (self.root / NAME).write_text(json.dumps({'version': 1, 'mode': 'dark', 'text_size': 'giant'}))
        with self.assertRaises(ValueError):
            read(self.root)
        with self.assertRaises(ValueError):
            write(self.root, {'text_size': 'small'})


if __name__ == '__main__':
    unittest.main()
