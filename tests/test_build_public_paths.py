"""The build keeps local home folder paths out of the app; third-party build machine paths may stay."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

P = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(P / 'scripts'))
spec = importlib.util.spec_from_file_location('build_app', P / 'scripts/build_app.py')
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)


class BuildPublicPathTests(unittest.TestCase):
    def test_local_home_is_replaced_and_build_machine_paths_stay(self):
        self.assertEqual(b.without_home({'a': ['/Users/teacher/Library/x', '/Users/ec2-user/work/y']}),
                         {'a': ['~/Library/x', '/Users/ec2-user/work/y']})

    def test_gate_fails_on_a_local_home_path_anywhere(self):
        with tempfile.TemporaryDirectory() as folder:
            app = Path(folder) / 'OmniForge.app'
            (app / 'Contents/Resources').mkdir(parents=True)
            (app / 'Contents/Resources/ok.txt').write_bytes(b'built on /Users/runner/work/ and /Users/admin/x/')
            b.require_no_home_paths(app)
            (app / 'Contents/Resources/bad.bin').write_bytes(b'\0' * (4 * 1024 * 1024 - 5) + b'/Users/teacher/x')
            with self.assertRaisesRegex(ValueError, 'HOME_PATH_IN_APP: Contents/Resources/bad.bin'):
                b.require_no_home_paths(app)


if __name__ == '__main__':
    unittest.main()
