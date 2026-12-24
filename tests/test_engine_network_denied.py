"""Every conversion engine runs with the network denied by the OS (2026-12-24): the leaf refuses a real connection,
run_process(deny_network=True) starts the command through it, and each engine call site asks for it.
The probes pass -B: the bundled runtime folder is verified byte for byte, so a test must not leave .pyc files in it."""
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from omniforge import process

SRC = Path(process.__file__).resolve().parent
PROBE = ("import socket,sys\n"
         "s=socket.socket();s.settimeout(3)\n"
         "try:\n s.connect(('127.0.0.1',int(sys.argv[1])));print('connected')\n"
         "except OSError as e:print('refused',e.errno)\n")


class NetworkDenied(unittest.TestCase):
    def setUp(self):
        self.server = socket.socket()
        self.server.bind(('127.0.0.1', 0))
        self.server.listen(4)
        self.port = str(self.server.getsockname()[1])
        self.temp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.server.close()
        self.temp.cleanup()

    def probe(self, wrap):
        command = [sys.executable, '-I', '-S', '-B', '-c', PROBE, self.port]
        return subprocess.run(wrap(command), capture_output=True, text=True, timeout=30).stdout.strip()

    def test_the_leaf_refuses_a_connection_the_plain_command_makes(self):
        self.assertEqual(self.probe(list), 'connected')
        self.assertTrue(self.probe(process.network_denied).startswith('refused'))

    def test_wrapping_twice_is_one_leaf(self):
        once = process.network_denied(['/bin/echo', 'x'])
        self.assertEqual(process.network_denied(once), once)
        self.assertEqual(once[-2:], ['/bin/echo', 'x'])
        with self.assertRaises(ValueError):
            process.network_denied([])

    def test_run_process_denies_from_any_thread(self):
        work = Path(self.temp.name)
        result = {}

        def run():
            with (work / 'out').open('xb') as out, (work / 'err').open('xb') as err:
                result['code'] = process.run_process([sys.executable, '-I', '-S', '-B', '-c', PROBE, self.port], cwd=work,
                                                     env={'PATH': '/usr/bin:/bin'}, stdout=out, stderr=err, timeout=30,
                                                     deny_network=True)
        thread = threading.Thread(target=run)
        thread.start()
        thread.join(40)
        self.assertEqual(result.get('code'), 0)
        self.assertTrue((work / 'out').read_text().startswith('refused'), (work / 'err').read_text()[:200])

    def test_every_engine_call_site_asks_for_it(self):
        sites = {'documents.py': 1, 'convert.py': 1, 'pdf_page_recovery.py': 1, 'png_ocr.py': 2}
        for name, count in sites.items():
            self.assertEqual((SRC / name).read_text(encoding='utf-8').count('deny_network=True'), count, name)
        legacy = (SRC / 'legacy_office.py').read_text(encoding='utf-8')
        self.assertIn('subprocess.run(network_denied(command)', legacy)
        self.assertNotIn('subprocess.run(command', legacy)


if __name__ == '__main__':
    unittest.main()
