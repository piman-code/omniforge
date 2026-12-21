"""The version shown on screen is the one in omniforge/__init__.py (the build copies it into Info.plist)."""
from pathlib import Path
import re
import unittest

SOURCE = Path(__file__).resolve().parents[1] / 'src'


class VersionSingleSourceTests(unittest.TestCase):
    def test_screen_shows_the_package_version(self):
        version = re.search(r'^__version__ = "([0-9.]+)"$', (SOURCE / 'omniforge/__init__.py').read_text(), re.M)[1]
        html = (SOURCE / 'omniforge/web_static/workspace.html').read_text()
        self.assertIn(f'<span id="of-app-version">{version}</span>', html)


if __name__ == '__main__':
    unittest.main()
