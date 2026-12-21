"""Library workers keep their multiprocessing socket folder in an app-owned cache folder.

A document child receives the queue lock through that socket; when the shared system
temp folder lost the pymp-* folder mid-run, the child could not start. Synthetic only:
a separate interpreter with HOME pointed at a temporary folder.
"""
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'src'

SCRIPT = textwrap.dedent('''
    import multiprocessing, os, sys
    from multiprocessing.reduction import DupFd
    sys.path.insert(0, sys.argv[1])

    def child(shared, out):
        fd = shared.detach()  # connects to the parent's socket in the pymp folder
        os.close(fd)
        out.value = 1

    if __name__ == '__main__':
        from omniforge.mp_tempdir import private_multiprocessing_dir
        folder = private_multiprocessing_dir()
        again = private_multiprocessing_dir()
        context = multiprocessing.get_context('spawn')
        out = context.RawValue('b', 0)
        with open(__file__, 'rb') as handle:
            process = context.Process(target=child, args=(DupFd(handle.fileno()), out))
            process.start()
            process.join(60)
        print(folder)
        print(again)
        print(process.exitcode, out.value)
''')


class PrivateMultiprocessingFolder(unittest.TestCase):
    def test_children_connect_through_the_app_cache_folder(self):
        # A short HOME, like a real one: longer socket paths make Python fall back to /tmp.
        with tempfile.TemporaryDirectory(prefix='mp-home-', dir='/tmp') as home, \
                tempfile.TemporaryDirectory(prefix='mp-script-') as scripts:
            home = Path(home).resolve()
            script = Path(scripts) / 'spawn_check.py'
            script.write_text(SCRIPT)
            env = {**os.environ, 'HOME': str(home), 'PYTHONDONTWRITEBYTECODE': '1'}
            result = subprocess.run([sys.executable, '-B', str(script), str(SOURCE)], env=env,
                                    capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr)
            folder, again, outcome = result.stdout.strip().splitlines()[-3:]
            base = home / 'Library/Caches/OmniForge/mp'
            self.assertEqual(Path(folder).parent, base)
            self.assertTrue(Path(folder).name.startswith('pymp-'))
            self.assertEqual(again, 'None')  # created once per worker process
            self.assertEqual(outcome, '0 1')  # the spawned child reached the parent's socket
            self.assertEqual(oct(base.stat().st_mode & 0o777), '0o700')
            self.assertEqual(list(base.iterdir()), [])  # multiprocessing removed its own folder at exit

    def test_the_worker_entry_sets_it_before_running_the_queue(self):
        from contextlib import nullcontext
        from unittest.mock import patch
        from omniforge import library, library_failure
        order = []
        binding = {'config': {'catalog_schema': library.CATALOG_SCHEMA}, 'failure_policy': library_failure.POLICY}
        with patch.object(library, 'load_binding', return_value=binding), \
                patch('omniforge.library_limits.memory_budget', return_value=nullcontext()), \
                patch('omniforge.mp_tempdir.private_multiprocessing_dir', side_effect=lambda: order.append('folder')), \
                patch('omniforge.library_parallel.run', side_effect=lambda *a, **k: order.append('run') or {}):
            library.run_queue('/unused')
        self.assertEqual(order, ['folder', 'run'])

    def test_conversion_profile_files_are_untouched(self):
        # library_parallel.py is pinned in split-PDF and inspection profiles; the folder setup
        # lives elsewhere so earlier conversions stay reusable.
        source = (SOURCE / 'omniforge/library_parallel.py').read_text()
        self.assertNotIn('private_multiprocessing_dir', source)


if __name__ == '__main__':
    unittest.main()
