"""Small synthetic packaging input checks; no signing, runtime or app launch."""
import importlib.util
import json
import os
import re
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/build_app.py'
spec = importlib.util.spec_from_file_location('product_build_app', SCRIPT)
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class BuildInputTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix='omniforge-build-input-test-')).resolve()
        self.root = self.base / 'build-inputs/synthetic'
        self.runtime = self.root / 'Contents/Resources/runtime/python/bin'
        self.runtime.mkdir(parents=True)
        self.binary = self.runtime / 'python3.14'
        self.binary.write_text('synthetic runtime; never executed\n')
        self.binary.chmod(0o755)
        (self.runtime / 'python3').symlink_to('python3.14')
        self.manifest = self.base / 'manifest.json'
        files, links = builder.inventory(self.root)
        self.value = dict(schema='omniforge.build-inputs.v1', root='build-inputs/synthetic',
                          files=files, symlinks=links, source_native='reused binary not compiled')
        self.save()
        self.output = self.base / '.local-runs/synthetic/run-001/build/OmniForge.app'

    def save(self):
        self.manifest.write_text(json.dumps(self.value))

    def assert_preflight_rejects(self, message):
        with patch.object(builder.subprocess, 'run', side_effect=AssertionError('No process allowed')) as run:
            with self.assertRaisesRegex((ValueError, FileNotFoundError), message):
                builder.build(self.manifest, self.output, '20261018.6')
            run.assert_not_called()
        self.assertFalse(self.output.parent.exists())

    def test_valid_inventory_with_internal_symlink(self):
        root, value = builder.validate_inputs(self.manifest)
        self.assertEqual(root, self.root)
        self.assertEqual(value, self.value)

    def test_tampered_bytes_rejected_before_output(self):
        self.binary.write_text('tampered')
        self.assert_preflight_rejects('INPUT_FILES_CHANGED')

    def test_tampered_mode_rejected_before_output(self):
        self.binary.chmod(0o644)
        self.assert_preflight_rejects('INPUT_FILES_CHANGED')

    def test_missing_file_rejected_before_output(self):
        self.value['files']['Contents/MacOS/missing'] = {'sha256': '0' * 64, 'mode': 493}
        self.save()
        self.assert_preflight_rejects('INPUT_FILES_CHANGED')

    def test_unlisted_file_rejected_before_output(self):
        (self.runtime / 'extra').write_text('extra')
        self.assert_preflight_rejects('INPUT_FILES_CHANGED')

    def test_manifest_root_escape_rejected(self):
        self.value['root'] = '../outside'
        self.save()
        self.assert_preflight_rejects('INPUT_PATH_INVALID')

    def test_manifest_member_escape_rejected(self):
        self.value['files']['Contents/../outside'] = {'sha256': '0' * 64, 'mode': 420}
        self.save()
        self.assert_preflight_rejects('INPUT_PATH_INVALID')

    def test_symlink_escape_rejected_without_following_file_content(self):
        outside = self.base / 'outside'
        outside.write_text('synthetic outside')
        escape = self.runtime / 'escape'
        escape.symlink_to(os.path.relpath(outside, self.runtime))
        self.value['symlinks'][escape.relative_to(self.root).as_posix()] = os.readlink(escape)
        self.save()
        self.assert_preflight_rejects('INPUT_SYMLINK_ESCAPE')

    def test_existing_output_preserved_before_input_reads(self):
        self.output.mkdir(parents=True)
        marker = self.output / 'keep'
        marker.write_text('keep')
        with patch.object(builder, 'validate_inputs', side_effect=AssertionError('Must reject output first')):
            with self.assertRaisesRegex(ValueError, 'OUTPUT_ALREADY_EXISTS'):
                builder.build(self.manifest, self.output, '20261018.6')
        self.assertEqual(marker.read_text(), 'keep')

    def test_operating_state_config_forbidden(self):
        p = self.root / 'Contents/Resources/native-config.json'
        p.write_text('{}')
        self.value['files'], self.value['symlinks'] = builder.inventory(self.root)
        self.save()
        self.assert_preflight_rejects('INPUT_STATE_FORBIDDEN')

    def test_input_symlink_target_change_detected(self):
        self.value['symlinks']['Contents/Resources/runtime/python/bin/python3'] = 'different-target'
        self.save()
        self.assert_preflight_rejects('INPUT_SYMLINKS_CHANGED')


class NameModelInputTests(unittest.TestCase):
    """The build pins the model files the app's worker accepts, and carries the licences. Reads the manifest only."""

    def test_the_build_ships_the_model_the_worker_accepts(self):
        root = SCRIPT.parents[1]
        text = (root / 'src/omniforge/name_model_worker.py').read_text('utf-8')
        pins = dict(re.findall(r"^    '([\w.]+)': '([0-9a-f]{64})',$", text, re.M)); self.assertEqual(len(pins), 4)
        base = 'Contents/Resources/runtime/name-model/'
        files = {k[len(base):]: v['sha256'] for k, v in json.loads((root / 'build-inputs.json').read_text())['files'].items() if k.startswith(base)}
        self.assertEqual({k[6:]: v for k, v in files.items() if k.startswith('model/')}, pins)
        for name in ('licenses/Apache-2.0.txt', 'licenses/tokenizers-rust.txt', 'licenses/rust-standard-library.html', 'site/onnxruntime/LICENSE', 'site/onnxruntime/ThirdPartyNotices.txt', 'site/numpy-2.3.5.dist-info/LICENSE.txt'):
            self.assertIn(name, files)
        self.assertFalse([k for k in files if k.endswith(('.pth', '.pyc')) or '/tests/' in k])

    def test_every_rust_library_named_in_tokenizers_has_its_notice(self):
        folder = SCRIPT.parents[1] / 'build-inputs/macos-arm64-v2/Contents/Resources/runtime/name-model'
        if not folder.is_dir(): self.skipTest('the build inputs are not here')
        data = (folder / 'site/tokenizers/tokenizers.abi3.so').read_bytes()
        named = {tuple(part.decode() for part in row) for row in re.findall(rb'/index\.crates\.io-[^/]+/([\w-]+?)-(\d+\.\d+\.\d+[\w.+-]*)/', data)}
        self.assertGreater(len(named), 30)
        text = (folder / 'licenses/tokenizers-rust.txt').read_text('utf-8')
        official = (folder / 'licenses/rust-standard-library.html').read_text('utf-8')
        self.assertEqual([row for row in sorted(named) if '\n{} {} ('.format(*row) not in text], [])
        # The standard library's own parts: in Rust's notice file, or added to ours.
        inside = {tuple(part.decode() for part in row) for row in re.findall(rb'/rust/deps/([\w-]+?)-(\d+\.\d+\.\d+[\w.+-]*)/', data)}
        self.assertGreater(len(inside), 3)
        self.assertEqual([row for row in sorted(inside) if '{}-{}<'.format(*row) not in official and '\n{} {} ('.format(*row) not in text], [])
        parts = text.split('\n' + '=' * 100 + '\n')[1:]
        self.assertEqual(len(parts), 117 + 4)  # the libraries, tokenizers, the standard library and the two it leaves out
        self.assertEqual([part[:40] for part in parts if '\n--- ' not in part], [])
        import rust_notices
        self.assertEqual(set(re.findall(rb'rustc/([0-9a-f]{40})/', data)), {rust_notices.RUST_COMMIT.encode()})

    def test_a_licence_written_only_in_a_source_file_is_collected(self):
        import rust_notices
        grant = 'Permission is hereby granted, free of charge.\nIN CONNECTION WITH THE SOFTWARE OR OTHER DEALINGS IN THE SOFTWARE.'
        head = '// Copyright (c) 2001 Gana\n//\n// ' + grant.replace('\n', '\n// ') + '\nfn a() {}\n'
        written, holders = rust_notices.in_sources({'a.rs': head, 'b.rs': '/* Copyright 2002 Nara */\n', 'c.rs': '// Copyright 2003 Dara\n'}, 'copyright 2003 dara')
        self.assertEqual(written, ['Copyright (c) 2001 Gana\n\n' + grant]); self.assertEqual(holders, ['Copyright 2002 Nara'])
        isc = 'Copyright © 2004 Mara\n\nPermission to use, copy, modify is granted.\nOR OTHER TORTIOUS ACTION, ARISING OUT OF THE USE OF THIS SOFTWARE.'
        self.assertEqual(rust_notices.in_sources({'a.hxx': '/*\n * ' + isc.replace('\n', '\n * ') + '\n */'}, '')[0], [isc])
        with self.assertRaisesRegex(ValueError, 'RUST_LICENCE_NOT_READ'):
            rust_notices.in_sources({'a.rs': '// Permission is hereby granted to nobody we can name\n'}, '')


if __name__ == '__main__':
    unittest.main()
