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
        for name in ('licenses/Apache-2.0.txt', 'site/onnxruntime/LICENSE', 'site/onnxruntime/ThirdPartyNotices.txt', 'site/numpy-2.3.5.dist-info/LICENSE.txt'):
            self.assertIn(name, files)
        self.assertFalse([k for k in files if k.endswith(('.pth', '.pyc')) or '/tests/' in k])


if __name__ == '__main__':
    unittest.main()
