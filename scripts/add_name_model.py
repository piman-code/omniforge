"""Make build inputs v2 = v1 + the name model and its libraries (runtime/name-model). v1 is only read.

    python3 -B scripts/add_name_model.py --wheels <folder> --model <folder> --rust <folder> [--manifest build-inputs.json]

Downloads nothing: the wheels and model files below, and the Rust archives rust_notices.py lists, must already be there,
and each is checked against its SHA-256.
Writes build-inputs/macos-arm64-v2 (an APFS clone; it must not exist yet) and the manifest that pins it. --manifest must
pin v1: the copy in git from before the name model (`git show dee96f6:build-inputs.json`) does.
"""
from pathlib import Path, PurePosixPath
import argparse
import json
import subprocess
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_app import inventory, require, sha, write
import rust_notices

PRODUCT = Path(__file__).resolve().parents[1]
OLD, NEW = 'build-inputs/macos-arm64-v1', 'build-inputs/macos-arm64-v2'
FOLDER = 'runtime/name-model'
PYPI = 'https://files.pythonhosted.org/packages/'
WHEELS = {
    'onnxruntime-1.32.0-cp314-cp314-macosx_14_0_arm64.whl': ('MIT', 'ab327b736552324af8d2a38bef5a65ed773f67184a36ff642beec7f5b4e9b03f', PYPI + '39/d7/2aaaf8e62912c222cbda5779ffacbea026e4953682680ca3eddd41075774/'),
    'numpy-2.3.5-cp314-cp314-macosx_14_0_arm64.whl': ('BSD-3-Clause', '1ed1ec893cff7040a02c8aa1c8611b94d395590d553f6b53629a4461dc7f7b63', PYPI + '45/98/2fe46c5c2675b8306d0b4a3ec3494273e93e1226a490f766e84298576956/'),
    'tokenizers-0.22.2-cp39-abi3-macosx_11_0_arm64.whl': ('Apache-2.0', '1e418a55456beedca4621dbab65a318981467a2b188e982a23e117f115ce5001', PYPI + '2e/47/174dca0502ef88b28f1c9e06b73ce33500eedfac7a7692108aec220464e7/'),
    'flatbuffers-26.12.11-py3-none-any.whl': ('Apache-2.0', 'd66fbef33012bcb895eed8254f91ced8c3d5ef4ed6019ae3fe96195edd53e6b3', PYPI + 'e6/7f/bcc7654037a71c703a330be75a85a76b0b548c8d0edbfe092a662d268724/'),
}
MODEL = {'name': '1T/veil-pii-ko-lite', 'license': 'Apache-2.0', 'revision': 'a8343030ef774ad78d6f0481a6877a971cef759d',
         'url': 'https://huggingface.co/1T/veil-pii-ko-lite/tree/a8343030ef774ad78d6f0481a6877a971cef759d',
         'base_model': 'monologg/koelectra-base-v3-discriminator'}
# Left out: tests, and onnxruntime's tools for training and converting models. Finding names uses none of them.
UNUSED = tuple('onnxruntime/' + name + '/' for name in ('transformers', 'tools', 'quantization', 'datasets', 'backend'))


def wanted(name):
    path = PurePosixPath(name)
    require(not path.is_absolute() and '..' not in path.parts and path.suffix != '.pth', 'WHEEL_PATH_INVALID: ' + name)
    return not name.endswith('/') and 'tests' not in path.parts and not name.startswith(UNUSED)


def model_files():
    """The pins the app's worker checks before it loads the model (one list, kept there)."""
    sys.path.insert(0, str(PRODUCT / 'src'))
    from omniforge.name_model_worker import MODEL_FILES
    return MODEL_FILES


def put(path, data):
    require(not path.exists(), 'NAME_MODEL_FILE_TWICE: ' + path.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data); path.chmod(0o644)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wheels', type=Path, required=True)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--rust', type=Path, required=True)
    parser.add_argument('--manifest', type=Path, default=PRODUCT / 'build-inputs.json')
    args = parser.parse_args()
    pins = model_files()
    for name, (_, digest, _) in WHEELS.items(): require(sha(args.wheels / name) == digest, 'WHEEL_CHANGED: ' + name)
    for name, digest in pins.items(): require(sha(args.model / name) == digest, 'MODEL_CHANGED: ' + name)
    notices = rust_notices.collect(args.rust)
    old, new = PRODUCT / OLD, PRODUCT / NEW
    manifest = json.loads(args.manifest.read_text())
    require(manifest['root'] == OLD, 'MANIFEST_NOT_V1')
    require(inventory(old) == (manifest['files'], manifest['symlinks']), 'INPUTS_CHANGED')
    require(not new.exists(), 'OUTPUT_ALREADY_EXISTS')
    subprocess.run(['/bin/cp', '-cR', str(old), str(new)], check=True)

    resources = new / 'Contents/Resources'; folder = resources / FOLDER
    for wheel in WHEELS:
        with zipfile.ZipFile(args.wheels / wheel) as archive:
            for name in archive.namelist():
                if wanted(name): put(folder / 'site' / name, archive.read(name))
    for name in pins: put(folder / 'model' / name, (args.model / name).read_bytes())
    # Neither the tokenizers wheel nor the model carries the text of its licence, Apache-2.0; flatbuffers has the plain text.
    text = next((folder / 'site').glob('flatbuffers-*.dist-info/licenses/LICENSE')).read_bytes()
    put(folder / 'licenses/Apache-2.0.txt', text)
    for name, data in notices.items(): put(folder / 'licenses' / name, data)

    path = resources / 'portable-payload.json'; payload = json.loads(path.read_text())
    rows = [{'path': FOLDER + '/' + name, 'sha256': row['sha256'], 'size': (folder / name).stat().st_size, 'mode': row['mode']}
            for name, row in sorted(inventory(folder)[0].items())]
    payload['files'] += rows
    payload['name_model'] = {'path': FOLDER, 'model': dict(MODEL, files=pins),
                             'libraries': [{'name': name, 'license': row[0], 'sha256': row[1], 'url': row[2] + name} for name, row in WHEELS.items()]}
    write(path, payload)
    manifest['root'] = NEW
    manifest['files'], manifest['symlinks'] = inventory(new)
    write(args.manifest, manifest)
    print(json.dumps({'root': NEW, 'added_files': len(rows), 'added_bytes': sum(row['size'] for row in rows)}))


if __name__ == '__main__':
    main()
