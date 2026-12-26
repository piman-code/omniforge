"""Startup preparation speed without weaker checks: the eight tool checks run at
once with their own environment and old error codes, the repeat payload hash
walk is skipped only for this bundle's own native shell as direct parent, and
the shell polls quickly only until the backend answers."""
from pathlib import Path
import json
import os
import platform
import plistlib
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from omniforge import portable, process

PRODUCT = Path(__file__).resolve().parents[1]
PIN = 'a' * 64


class Bundle:
    def __init__(self, base):
        self.contents = base / 'OmniForge.app/Contents'
        self.resources = self.contents / 'Resources'
        (self.contents / 'MacOS').mkdir(parents=True)
        self.resources.mkdir()
        self.native = self.contents / 'MacOS/OmniForge'
        self.native.write_bytes(b'native')
        (self.contents / 'Info.plist').write_bytes(plistlib.dumps({'CFBundleExecutable': 'OmniForge'}))
        (self.resources / 'portable-payload.json').write_text('{}')
        self.pin = portable.digest(self.resources / 'portable-payload.json')
        (self.resources / 'native-config.json').write_text(json.dumps({'portable_manifest_sha256': self.pin}))


class NativeVerifiedTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.bundle = Bundle(Path(self.tmp.name).resolve())

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_claim_never_skips(self):
        with mock.patch.object(portable, '_process_path', return_value=self.bundle.native):
            self.assertFalse(portable.native_verified(self.bundle.resources, None))

    def test_claim_without_native_parent_keeps_full_check(self):
        # A person or test running Python directly has some other parent.
        self.assertFalse(portable.native_verified(self.bundle.resources, self.bundle.pin))
        with mock.patch.object(portable, '_process_path', return_value=Path('/sbin/launchd')):
            self.assertFalse(portable.native_verified(self.bundle.resources, self.bundle.pin))
        with mock.patch.object(portable, '_process_path', return_value=None):
            self.assertFalse(portable.native_verified(self.bundle.resources, self.bundle.pin))

    def test_parent_path_is_real(self):
        own = portable._process_path(os.getpid())
        self.assertTrue(own.is_absolute() and own.is_file())
        self.assertEqual(portable._process_path(1), Path('/sbin/launchd'))

    def test_native_parent_with_same_manifest_skips(self):
        with mock.patch.object(portable, '_process_path', return_value=self.bundle.native):
            self.assertTrue(portable.native_verified(self.bundle.resources, self.bundle.pin))

    def test_other_manifest_claim_fails_closed(self):
        with mock.patch.object(portable, '_process_path', return_value=self.bundle.native):
            with self.assertRaisesRegex(ValueError, 'PORTABLE_MANIFEST_CHANGED'):
                portable.native_verified(self.bundle.resources, 'b' * 64)
            (self.bundle.resources / 'portable-payload.json').write_text('{"changed":1}')
            with self.assertRaisesRegex(ValueError, 'PORTABLE_MANIFEST_CHANGED'):
                portable.native_verified(self.bundle.resources, self.bundle.pin)


class EngineScopeTest(unittest.TestCase):
    """The web backend's one startup scope may skip the repeat walk; nothing else."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.bundle = Bundle(Path(self.tmp.name).resolve())
        self.manifest = {'files': [], 'java': 'runtime/java/bin/java', 'renderer': {'app': 'runtime/lo.app'}}

    def tearDown(self):
        self.tmp.cleanup()

    def scope(self, parent, **kw):
        from omniforge import convert
        with mock.patch.object(portable, 'load', return_value=(self.bundle.resources, self.manifest)), \
             mock.patch.object(portable, 'bindings', return_value={}), \
             mock.patch.object(portable, 'resource_file', side_effect=lambda r, n, **_: r / n), \
             mock.patch.object(convert, 'load_installed_runtime'), \
             mock.patch.object(portable, '_process_path', return_value=parent), \
             mock.patch.object(portable, 'verify_files') as verify:
            with portable.engine_scope(PRODUCT / 'src', Path('/x'), **kw):
                inner = verify.call_count
                # A later scope in the same long-running process carries no claim.
                with portable.engine_scope(PRODUCT / 'src', Path('/x')):
                    pass
            return inner, verify.call_count

    def test_default_scope_always_walks(self):
        self.assertEqual(self.scope(self.bundle.native), (1, 2))

    def test_native_parent_claim_skips_only_that_scope(self):
        self.assertEqual(self.scope(self.bundle.native, native_manifest_sha256=self.bundle.pin), (0, 1))

    def test_claim_without_native_parent_walks(self):
        for parent in (None, Path('/sbin/launchd'), Path(sys.executable)):
            self.assertEqual(self.scope(parent, native_manifest_sha256=self.bundle.pin), (1, 2))

    def test_local_worker_never_skips(self):
        self.assertEqual(self.scope(self.bundle.native, _local_worker=True,
                                    native_manifest_sha256=self.bundle.pin), (1, 2))

    def test_wrong_pin_fails_with_same_code(self):
        with self.assertRaisesRegex(ValueError, 'PORTABLE_MANIFEST_CHANGED'):
            self.scope(self.bundle.native, native_manifest_sha256='b' * 64)

    def test_python_run_by_hand_with_claim_still_walks(self):
        # Real parent lookup in a separate Python process: its parent is this
        # test's Python, never the bundle's native executable.
        code = (
            'import sys,json;from pathlib import Path;from unittest import mock;'
            'from omniforge import portable,convert;'
            'res=Path(sys.argv[1]);m={"files":[],"java":"j","renderer":{"app":"a"}};'
            'p=[mock.patch.object(portable,"load",return_value=(res,m)),mock.patch.object(portable,"bindings",return_value={}),'
            'mock.patch.object(portable,"resource_file",side_effect=lambda r,n,**_:r/n),'
            'mock.patch.object(convert,"load_installed_runtime"),mock.patch.object(portable,"verify_files")];'
            '[x.start() for x in p];'
            'cm=portable.engine_scope(Path("/p"),Path("/x"),native_manifest_sha256=sys.argv[2]);cm.__enter__();'
            'print(json.dumps([portable.verify_files.call_count,str(portable._process_path(__import__("os").getppid()))]))')
        out = subprocess.run([sys.executable, '-B', '-c', code, str(self.bundle.resources), self.bundle.pin],
                             cwd=PRODUCT / 'src', capture_output=True, text=True, timeout=60,
                             env={**os.environ, 'PYTHONPATH': str(PRODUCT / 'src')})
        self.assertEqual(out.returncode, 0, out.stderr)
        calls, parent = json.loads(out.stdout.strip().splitlines()[-1])
        self.assertEqual(calls, 1)
        self.assertNotEqual(Path(parent), self.bundle.native)


OUTPUTS = {'kordoc': ('1.0.0\n', ''), 'opendataloader-pdf': ('', ''), 'anydoc': ('AnyDoc 2\n', ''),
           'node': ('v22.0.0\n', ''), 'java': ('', 'openjdk version "21.0.1"\n'),
           'ocr-version': ('tesseract 5.5.2\n', ''), 'ocr-languages': ('List\neng\nkor\n', '')}


class PrepareChecksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name).resolve()
        self.bundle = Bundle(base)
        self.root = base / 'data'
        self.manifest = {
            'architecture': 'arm64', 'node': 'runtime/node/bin/node', 'java': 'runtime/java/bin/java',
            'ocr': {'executable': 'runtime/ocr/bin/tesseract', 'tessdata': 'runtime/ocr/tessdata', 'version': '5.5.2'},
            # Still in older payloads; the app neither requires nor runs it.
            'codex': {'executable': 'runtime/codex/bin/codex', 'version': '0.155.1'},
            'runtime_versions': {'python': platform.python_version(), 'node': '22.0.0', 'java': '21.0.1'},
            'libraries': {}}
        self.receipts = {name: {'id': name, 'version': '1.0.0' if name == 'kordoc' else '2',
                                'command': ['/bin/echo', name]}
                         for name in ('kordoc', 'opendataloader-pdf', 'anydoc')}
        self.calls, self.lock, self.outputs = [], threading.Lock(), dict(OUTPUTS)

    def tearDown(self):
        self.tmp.cleanup()

    def fake_run(self, barrier=None):
        def run(command, *, cwd, env, stdout, stderr, timeout):
            label = Path(stdout.name).name[:-len('-stdout.txt')]
            record = {'label': label, 'env': dict(env), 'timeout': timeout, 'thread': threading.get_ident()}
            with self.lock:
                self.calls.append(record)
            if barrier:
                barrier.wait(timeout=5)
            out, err = self.outputs[label]
            stdout.write(out.encode()); stderr.write(err.encode())
            time.sleep(0.05)
            record['done'] = True
            return 0
        return run

    def prepare(self, run, verified=False):
        with mock.patch.object(portable, 'data_root', side_effect=lambda v: Path(v)), \
             mock.patch.object(portable, 'load', return_value=(self.bundle.resources, self.manifest)), \
             mock.patch.object(portable, 'bindings', return_value=self.receipts), \
             mock.patch.object(portable, 'native_verified', return_value=verified) as native, \
             mock.patch.object(portable, 'verify_files') as verify, \
             mock.patch.object(process, 'run_process', side_effect=run):
            try:
                return portable.prepare(PRODUCT / 'src', self.root, native_manifest_sha256=self.bundle.pin)
            finally:
                self.native_args, self.verified_calls = native.call_args, verify.call_count

    def test_all_checks_run_at_once_with_own_environment(self):
        report = self.prepare(self.fake_run(threading.Barrier(7)))
        self.assertTrue(report['ready'])
        self.assertEqual(len({c['thread'] for c in self.calls}), 7)
        by_label = {c['label']: c for c in self.calls}
        self.assertEqual(set(by_label), set(OUTPUTS))
        tess = str(self.bundle.resources / 'runtime/ocr/tessdata')
        for label, call in by_label.items():
            self.assertEqual(call['env'].get('TESSDATA_PREFIX'), tess if label.startswith('ocr-') else None, label)
            self.assertEqual(call['timeout'], 60 if label in self.receipts else 30, label)
        logs = next((self.root / 'logs').glob('setup-checks-*'))
        self.assertEqual({p.name for p in logs.iterdir()},
                         {f'{label}-{kind}.txt' for label in OUTPUTS for kind in ('stdout', 'stderr')})
        self.assertEqual(self.verified_calls, 1)
        self.assertEqual(self.native_args.args, (self.bundle.resources, self.bundle.pin))

    def test_native_verified_skips_only_the_repeat_walk(self):
        self.assertTrue(self.prepare(self.fake_run(), verified=True)['ready'])
        self.assertEqual(self.verified_calls, 0)
        self.assertEqual(len(self.calls), 7)

    def test_first_failure_in_old_order_wins_after_all_finish(self):
        self.outputs['node'] = ('v1\n', '')
        self.outputs['ocr-version'] = ('tesseract 9\n', '')
        with self.assertRaisesRegex(ValueError, 'PORTABLE_NODE_VERSION_CHANGED'):
            self.prepare(self.fake_run())
        self.assertEqual(len(self.calls), 7)
        self.assertTrue(all(c.get('done') for c in self.calls))
        self.assertFalse(list((self.root / 'logs').glob('setup-*.json')))

    def test_exit_code_and_output_size_keep_start_failed(self):
        run = self.fake_run()
        def failing(command, **kw):
            code = run(command, **kw)
            return 3 if Path(kw['stdout'].name).name.startswith('java-') else code
        with self.assertRaisesRegex(ValueError, 'PORTABLE_ENGINE_START_FAILED'):
            self.prepare(failing)
        self.outputs['ocr-languages'] = ('x' * (1024 * 1024 + 1), '')
        with self.assertRaisesRegex(ValueError, 'PORTABLE_ENGINE_START_FAILED'):
            self.prepare(self.fake_run())


class ConcurrentRunProcessTest(unittest.TestCase):
    def children(self):
        out = subprocess.run(['/usr/bin/pgrep', '-P', str(os.getpid())], capture_output=True, text=True).stdout
        return set(out.split())

    def test_threads_keep_env_and_leave_no_children(self):
        # Other suite tests may own long-lived children; only new ones count.
        before = self.children()
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp).resolve()
            def one(i):
                with (tmp / f'{i}.out').open('xb') as out, (tmp / f'{i}.err').open('xb') as err:
                    return process.run_process(['/bin/sh', '-c', 'sleep 0.4; echo "$MARK"; exit $CODE'], cwd=tmp,
                                               env={'PATH': '/usr/bin:/bin', 'MARK': f'm{i}', 'CODE': str(i % 2)},
                                               stdout=out, stderr=err, timeout=20)
            from concurrent.futures import ThreadPoolExecutor
            started = time.monotonic()
            with ThreadPoolExecutor(max_workers=6) as pool:
                codes = list(pool.map(one, range(6)))
            self.assertLess(time.monotonic() - started, 6 * 0.4)
            self.assertEqual(codes, [i % 2 for i in range(6)])
            self.assertEqual([(tmp / f'{i}.out').read_text() for i in range(6)], [f'm{i}\n' for i in range(6)])
        self.assertEqual(self.children() - before, set())


class EntrypointAndShellTest(unittest.TestCase):
    def test_entrypoint_accepts_only_exact_claim(self):
        import run_omniforge
        for extra in (['--native-verified-manifest', 'bad'], ['--native-verified-manifest'],
                      ['--native-verified-manifest', PIN, 'x'], ['--other', PIN]):
            with mock.patch('sys.stdout') as out, mock.patch.object(portable, 'main') as main:
                self.assertEqual(run_omniforge.main(['portable-prepare', '--state-project-root', '/x', *extra]), 2)
                main.assert_not_called()
        with mock.patch.object(portable, 'main', return_value=0) as main:
            self.assertEqual(run_omniforge.main(['portable-prepare', '--state-project-root', '/x',
                                                 '--native-verified-manifest', PIN]), 0)
            main.assert_called_once_with(run_omniforge.PROJECT, '/x', PIN)
        with mock.patch.object(portable, 'main', return_value=0) as main:
            run_omniforge.main(['portable-prepare', '--state-project-root', '/x'])
            main.assert_called_once_with(run_omniforge.PROJECT, '/x', None)

    def test_web_claim_reaches_only_the_startup_scope(self):
        import run_omniforge
        seen = []
        def scope(value, *, native_manifest_sha256=None):
            seen.append((value, native_manifest_sha256, list(sys.argv[1:])))
            from contextlib import nullcontext
            return nullcontext()
        with mock.patch.object(run_omniforge, 'project_scope', side_effect=scope), \
             mock.patch.object(run_omniforge.runpy, 'run_module', side_effect=lambda *a, **k: seen.append(list(sys.argv[1:]))), \
             mock.patch.object(sys, 'argv', list(sys.argv)):
            self.assertEqual(run_omniforge.main(['web', '--state-project-root', '/x', '--port', '1',
                                                  '--native-verified-manifest', PIN]), 0)
        self.assertEqual(seen[0][:2], ('/x', PIN))
        self.assertEqual(seen[1], ['--port', '1'])
        refused = (['web', '--state-project-root', '/x', '--native-verified-manifest', 'bad'],
                   ['web', '--state-project-root', '/x', '--native-verified-manifest'],
                   ['web', '--state-project-root', '/x', '--native-verified-manifest', PIN, '--native-verified-manifest', PIN],
                   ['web', '--native-verified-manifest', PIN],
                   ['flow', '--state-project-root', '/x', '--native-verified-manifest', PIN],
                   ['check', '--state-project-root', '/x', '--native-verified-manifest', PIN])
        for argv in refused:
            with mock.patch('sys.stderr'), mock.patch.object(run_omniforge, 'project_scope') as ps, \
                 mock.patch.object(run_omniforge.runpy, 'run_module') as run:
                self.assertEqual(run_omniforge.main(argv), 2, argv)
                ps.assert_not_called(); run.assert_not_called()

    def test_workers_reenter_project_scope_without_a_claim(self):
        # Workers and later scopes call project_scope/engine_scope with defaults.
        src = PRODUCT / 'src'
        for path in (src / 'omniforge').glob('*.py'):
            if path.name != 'portable.py':
                text = path.read_text()
                self.assertNotIn('native_manifest_sha256', text, path.name)
                self.assertNotIn('native-verified-manifest', text, path.name)
        self.assertEqual((src / 'run_omniforge.py').read_text().count('native_manifest_sha256=native_manifest)'), 1)
        self.assertEqual((src / 'omniforge/portable.py').read_text().count('native_verified(resources, native_manifest_sha256)'), 2)

    def test_notice_mode_ends_before_any_other_mode_or_the_app_can_start(self):
        source = (PRODUCT / 'native/OmniForge.swift').read_text()
        start = source.index('if CommandLine.arguments.count > 1, CommandLine.arguments[1] == "--notify" {')
        block = source[start:source.index('if let index=CommandLine.arguments.firstIndex(of:"--native-identity-check")')]
        self.assertIn('guard CommandLine.arguments.count == 4, Bundle.main.bundleIdentifier != nil else { exit(3) }', block)
        self.assertTrue(block.rstrip().endswith('exit(helper.code ?? 3)\n}'), 'every path through the notice mode exits')
        self.assertLess(start, source.index('let application = NSApplication.shared'))
        backend = source[source.index('func startBackend()'):source.index('func scheduleStatusPolling')]
        self.assertLess(backend.index('process.environment=portableEnvironment()'), backend.index('process.environment?["OMNIFORGE_NOTIFIER"]=own'))

    def test_shell_passes_pin_to_backend_only_after_preparation(self):
        source = (PRODUCT / 'native/OmniForge.swift').read_text()
        backend = source[source.index('func startBackend()'):source.index('func scheduleStatusPolling')]
        self.assertIn('guard !c.portable || portablePrepared else', backend)
        self.assertIn('if c.portable { process.arguments?.insert("-I",at:0); process.arguments?.append(contentsOf:'
                      '["--native-verified-manifest",c.portable_manifest_sha256 ?? ""]) }', backend)
        self.assertEqual(source.count('self.portablePrepared=true'), 1)
        self.assertLess(source.index('self.portablePrepared=true'), source.index('self.startBackend()'))

    def test_shell_passes_verified_pin_and_polls_fast_until_connected(self):
        source = (PRODUCT / 'native/OmniForge.swift').read_text()
        verify, launch = source.index('_=try PortablePayloadVerifier.verify(c,resources:resources)'), source.index('self.launchPortablePreparation(c)')
        self.assertLess(verify, launch)
        self.assertIn('"portable-prepare","--state-project-root",c.preservedState ? c.preparationRoot : c.state_project_root,'
                      '"--native-verified-manifest",c.portable_manifest_sha256 ?? ""]', source)
        self.assertIn('scheduleStatusPolling(0.25); pollStatus()', source)
        poll = source[source.index('func pollStatus()'):]
        settle = poll.index('if (self.timer?.timeInterval ?? 1) < 1 && !self.shutdownInProgress && p.isRunning { self.scheduleStatusPolling(1) }')
        self.assertLess(settle, poll.index('guard valid else'))
        self.assertIn('request.timeoutInterval = 2', source)
        self.assertEqual(source.count('launchPortablePreparation(c)'), 1)


if __name__ == '__main__':
    unittest.main()
