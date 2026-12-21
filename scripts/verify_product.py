"""Run product and representative quality gates; never install or infer native proof."""
import argparse
import os
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from product_contract import PRODUCT, identity, validate_test_evidence, validate_quality_evidence


def artifact(path, scope, passed):
    return {'status': 'verified' if passed else 'failed', 'scope': scope,
            'path': str(path), 'artifact_sha256': hashlib.sha256(path.read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='New report directory')
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--quality-run', type=Path, help='New src/.local-runs/group/run-NNN quality directory')
    group.add_argument('--quality-report', type=Path, help='Reuse a source-matched representative quality report')
    args = parser.parse_args()
    out = args.output.resolve()
    if out.exists():
        raise SystemExit('OUTPUT_ALREADY_EXISTS: preserve earlier verification')
    out.mkdir(parents=True)
    before = identity()
    tests = out/'TEST-PRODUCT.json'
    proc = subprocess.run([sys.executable, '-B', str(PRODUCT/'scripts/test_product.py'), '--report', str(tests)])
    errors = []
    try:
        if proc.returncode: raise ValueError('PRODUCT_TEST_PROCESS_FAILED')
        validate_test_evidence(json.loads(tests.read_text()), before)
    except (ValueError, OSError) as exc:
        errors.append(str(exc))
    evidence = {'product-suite': artifact(tests, 'product-suite', not errors) if tests.exists() else {'status':'failed'},
                'native-synthetic': {'status':'not_run'}, 'installed-native': {'status':'not_run'}}
    if not errors:
        browser_dir = out/'ui'
        node = PRODUCT/'build-inputs/macos-arm64-v1/Contents/Resources/runtime/node/bin/node'
        # Playwright's node_modules: OMNIFORGE_BROWSER_MODULES, else whatever NODE_PATH already gives (docs/DEVELOPMENT.md).
        modules = os.environ.get('OMNIFORGE_BROWSER_MODULES')
        env = dict(os.environ, NODE_PATH=modules) if modules else dict(os.environ)
        browser = subprocess.run([str(node), str(PRODUCT/'tests/fixtures/render_product_ui.cjs'), str(browser_dir)], env=env)
        ui_path = browser_dir/'PRODUCT-UI-FIXTURE.json'
        if ui_path.is_file():
            ui = json.loads(ui_path.read_text())
            ok = browser.returncode == 0 and ui.get('passed') is True and not ui.get('errors') and not ui.get('blocked') and ui.get('historicalNegative',{}).get('detected') is True
            evidence['product-ui'] = artifact(ui_path, 'product-ui', ok)
        else:
            ok = False
            evidence['product-ui'] = {'status':'failed'}
        if not ok: errors.append('PRODUCT_UI_NOT_VERIFIED: existing Playwright/Chromium required; no automatic installation')
    else:
        evidence['product-ui'] = {'status':'not_run'}
    if not errors:
        quality = args.quality_report.resolve() if args.quality_report else args.quality_run.resolve()/'QUALITY-RESULT.json'
        quality_exit = 0
        if not args.quality_report:
            quality_exit = subprocess.run([sys.executable, '-B', str(PRODUCT/'scripts/verify_quality.py'), '--output', str(args.quality_run.resolve())]).returncode
        if quality.exists():
            value = json.loads(quality.read_text())
            try:
                validate_quality_evidence(value)
                ok = quality_exit == 0
            except ValueError:
                ok = False
            evidence['representative-quality'] = artifact(quality, 'representative-quality', ok)
        else:
            ok = False
            evidence['representative-quality'] = {'status':'failed'}
        if not ok: errors.append('REPRESENTATIVE_QUALITY_NOT_VERIFIED')
    else:
        evidence['representative-quality'] = {'status':'not_run'}
    after = identity()
    if before != after: errors.append('PRODUCT_CHANGED_DURING_VERIFICATION')
    result = {'schema':'omniforge.product-verification.v1', 'identity':before, 'identity_after':after,
              'passed':not errors, 'evidence':evidence, 'errors':errors,
              'claim':'automated product suite and four representative synthetic conversions only',
              'all_document_semantic_quality_verified':False, 'installed':False}
    (out/'VERIFICATION.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps({'passed':result['passed'], 'report':str(out/'VERIFICATION.json'), 'errors':errors}))
    return int(bool(errors))

if __name__ == '__main__':
    raise SystemExit(main())
