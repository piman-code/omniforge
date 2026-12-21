"""Canonical product identity and scoped evidence; no installation side effects."""
from pathlib import Path
import hashlib
import json

PRODUCT = Path(__file__).resolve().parents[1]
SOURCE = PRODUCT / 'src'
SCRATCH_ROOT = '.local-runs'   # only directly under the root, exactly what the build leaves out of the app


def require_source(source=None):
    path = Path(source or SOURCE).absolute()
    if path != SOURCE or any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError('WRONG_PRODUCT_SOURCE: use product/src; historical candidates are evidence only')
    return path


def fingerprint(root):
    root = Path(root)
    files = {}
    for p in sorted(root.rglob('*')):
        # <root>/.local-runs holds what a test run leaves behind (git ignores it, the build does not copy it): never source.
        parts = p.relative_to(root).parts
        if parts[0] == SCRATCH_ROOT or '__pycache__' in parts or p.suffix in ('.pyc', '.pyo'):
            continue
        if p.is_symlink():
            raise ValueError('PRODUCT_IDENTITY_SYMLINK')
        if p.is_file():
            files[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps(files, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def identity():
    return {'source_sha256': fingerprint(require_source()),
            'tests_sha256': fingerprint(PRODUCT / 'tests'),
            'native_sha256': fingerprint(PRODUCT / 'native'),
            'scripts_sha256': fingerprint(PRODUCT / 'scripts'),
            'inputs_sha256': hashlib.sha256((PRODUCT / 'build-inputs.json').read_bytes()).hexdigest()}


def validate_test_evidence(report, expected):
    if report.get('identity') != expected or report.get('identity_after') != expected:
        raise ValueError('STALE_TEST_EVIDENCE: source/tests/scripts/inputs changed; rerun affected verification')
    if report.get('passed') is not True or report.get('failures') != 0 or report.get('errors') != 0:
        raise ValueError('TESTS_NOT_VERIFIED')
    if (report.get('scope') != 'product-suite' or not report.get('js') or report.get('skipped')
            or not isinstance(report.get('python_tests'), int) or report['python_tests'] <= 0
            or any(row.get('exit_code') != 0 for row in report['js'])
            or sorted(row.get('test', '') for row in report['js']) != sorted(p.name for p in (PRODUCT / 'tests').glob('*.cjs'))):
        raise ValueError('PARTIAL_TEST_EVIDENCE: focused or skipped tests cannot claim full suite')
    # A screen test whose browser part did not run printed SKIPPED and exited 0. That is not a checked test.
    skipped = sorted(row.get('test', '') for row in report['js'] if row.get('browser_skipped') is not False)
    if skipped or report.get('browser_tests_skipped') != []:
        raise ValueError('BROWSER_TESTS_SKIPPED: ' + ', '.join(skipped or ['unrecorded']) + ' (set OMNIFORGE_FIXTURE_CHROMIUM and OMNIFORGE_BROWSER_MODULES)')


def claim_status(evidence, claim, expected_identity=None):
    """Do not promote build/automated evidence into native, installation or meaning."""
    allowed = {'product-suite', 'product-ui', 'representative-quality', 'native-synthetic', 'installed-native'}
    if claim not in allowed:
        raise ValueError('UNSUPPORTED_CLAIM_SCOPE')
    row = evidence.get(claim, {})
    status = row.get('status', 'not_run')
    if status not in {'verified', 'failed', 'not_run', 'blocked'}:
        raise ValueError('EVIDENCE_STATUS_INVALID')
    if status == 'verified':
        if row.get('scope') != claim or not row.get('artifact_sha256') or not row.get('path'):
            raise ValueError('EVIDENCE_SCOPE_MISSING')
        path = Path(row['path'])
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != row['artifact_sha256']:
            raise ValueError('EVIDENCE_ARTIFACT_INVALID')
        if claim in {'native-synthetic', 'installed-native'}:
            value = json.loads(path.read_text())
            if (value.get('scope') != claim or value.get('passed') is not True
                    or not value.get('code_sha256') or not value.get('entrypoint_sha256')
                    or not value.get('candidate_root') or not value.get('checks')
                    or claim == 'installed-native' and value.get('installed') is not True):
                raise ValueError('NATIVE_EVIDENCE_IDENTITY_MISSING')
            keys = ('code_sha256', 'entrypoint_sha256', 'candidate_root')
            if not expected_identity or any(not expected_identity.get(k) or value.get(k) != expected_identity[k] for k in keys):
                raise ValueError('NATIVE_EVIDENCE_BUILD_MISMATCH')
    return status


def validate_build_evidence(path):
    if path is None:
        raise ValueError('VERIFICATION_REQUIRED: run verify_product.py before packaging')
    report = json.loads(Path(path).read_text())
    current = identity()
    if report.get('schema') != 'omniforge.product-verification.v1' or report.get('passed') is not True:
        raise ValueError('VERIFICATION_NOT_PASSED')
    if report.get('identity') != current or report.get('identity_after') != current:
        raise ValueError('STALE_VERIFICATION: product changed after verification')
    for scope in ('product-suite', 'product-ui', 'representative-quality'):
        row = report.get('evidence', {}).get(scope, {})
        if claim_status({scope: row}, scope) != 'verified':
            raise ValueError('VERIFICATION_SCOPE_MISSING: ' + scope)
        artifact = Path(row['path'])
        if hashlib.sha256(artifact.read_bytes()).hexdigest() != row['artifact_sha256']:
            raise ValueError('VERIFICATION_ARTIFACT_CHANGED: ' + scope)
        value = json.loads(artifact.read_text())
        if scope == 'product-suite':
            validate_test_evidence(value, current)
        elif scope == 'product-ui':
            validate_ui_evidence(value)
        else:
            validate_quality_evidence(value)
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def validate_quality_evidence(value):
    current = {p.relative_to(SOURCE).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
               for p in SOURCE.rglob('*') if p.is_file() and p.relative_to(SOURCE).parts[0] != SCRATCH_ROOT and '__pycache__' not in p.parts and p.suffix != '.pyc'}
    if (value.get('passed') is not True or value.get('schema') != 'omniforge.quality-regression.v1'
            or value.get('source') != str(SOURCE) or value.get('source_sha256') != current):
        raise ValueError('QUALITY_EVIDENCE_INVALID: source identity mismatch')
    fixtures=PRODUCT/'tests/fixtures/quality-v1'
    baseline=fixtures/'baseline.json'
    pinned=json.loads(baseline.read_text())['fixtures']
    if (value.get('fixture_sha256') != pinned
            or any(hashlib.sha256((fixtures/name).read_bytes()).hexdigest()!=sha for name,sha in pinned.items())
            or value.get('baseline_sha256') != hashlib.sha256(baseline.read_bytes()).hexdigest()
            or value.get('runtime_manifest_sha256') != hashlib.sha256((PRODUCT/'build-inputs/macos-arm64-v1/Contents/Resources/portable-payload.json').read_bytes()).hexdigest()
            or value.get('worker_exit_code') != 0 or value.get('source_unchanged') is not True
            or value.get('corrupt_rejected',{}).get('passed') is not True):
        raise ValueError('QUALITY_EVIDENCE_INVALID: fixture/runtime/corrupt verification mismatch')
    checks=value.get('checks', [])
    if (sorted(row.get('format','') for row in checks) != ['.docx','.hwpx','.pdf','.xlsx']
            or any(row.get('passed') is not True for row in checks)):
        raise ValueError('QUALITY_EVIDENCE_INVALID: representative checks incomplete')


def validate_ui_evidence(value):
    views=value.get('viewports',[])
    if (value.get('passed') is not True or value.get('errors') or value.get('blocked')
            or value.get('historicalNegative',{}).get('detected') is not True
            or sorted(v.get('width',0) for v in views) != [1055,1400]):
        raise ValueError('UI_EVIDENCE_INVALID: rendering or negative fixture missing')
    for view in views:
        checkbox=view.get('checkbox',{});mask=view.get('maskCheckbox',{})
        if (sorted(view.get('tabs',[])) != ['convert','links','mask']
                or not 14<=checkbox.get('width',0)<=24 or not 14<=checkbox.get('height',0)<=24
                or not 14<=mask.get('width',0)<=24 or view.get('bodyScroll',99999)>view['width']+1
                or len(view.get('headers',[]))!=4
                or any(h.get('lines')!=1 or h.get('height',999)>40 or h.get('scrollWidth',999)>h.get('clientWidth',0)+1 for h in view['headers'])):
            raise ValueError('UI_EVIDENCE_INVALID: control geometry or required tabs failed')
