"""Reject stale, partial and overstated release evidence."""
import importlib.util
from pathlib import Path
import unittest
import tempfile
import hashlib
import json
from unittest.mock import patch

P = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('product_contract', P/'scripts/product_contract.py')
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)


class ProductEvidenceTests(unittest.TestCase):
    def test_actual_historical_source_not_admitted(self):
        # Any other copy of the source (an old candidate, a checkout elsewhere) is refused; a temporary one stands in for it.
        with tempfile.TemporaryDirectory() as folder:
            historic = Path(folder)/'run-001/candidate'
            (historic/'omniforge').mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, 'WRONG_PRODUCT_SOURCE'):
                c.require_source(historic)
        self.assertEqual(c.require_source(), P/'src')

    def test_partial_or_stale_report_not_release_evidence(self):
        identity = {'source_sha256': 'current'}
        report = dict(identity=identity, identity_after=identity, passed=True, failures=0,
                      errors=0, skipped=0, python_tests=1, js=[{'test':p.name,'exit_code':0,'browser_skipped':False} for p in (P/'tests').glob('*.cjs')],
                      browser_tests_skipped=[], scope='product-suite')
        c.validate_test_evidence(report, identity)
        for fields, reason in [({'identity_after': {}}, 'STALE_TEST'),
                               ({'scope': 'focused-tests'}, 'PARTIAL_TEST'),
                               ({'skipped': 1}, 'PARTIAL_TEST'),
                               ({'js':[{'test':'fake.cjs','exit_code':1}]}, 'PARTIAL_TEST'),
                               ({'passed': False}, 'TESTS_NOT'),
                               # a screen test whose browser part did not run, or a report that does not say
                               ({'js':[dict(row, browser_skipped=row['test'] == 'contrast_ui.cjs') for row in report['js']]}, 'BROWSER_TESTS_SKIPPED: contrast_ui.cjs'),
                               ({'js':[{'test':row['test'],'exit_code':0} for row in report['js']]}, 'BROWSER_TESTS_SKIPPED'),
                               ({'browser_tests_skipped': ['now_line_ui.cjs']}, 'BROWSER_TESTS_SKIPPED')]:
            with self.subTest(fields=fields), self.assertRaisesRegex(ValueError, reason):
                c.validate_test_evidence(dict(report, **fields), identity)

    def test_native_and_installed_cannot_be_inferred(self):
        path = Path(tempfile.mkdtemp())/'evidence.json'
        path.write_text('{}')
        evidence = {'product-suite': dict(status='verified', scope='product-suite', path=str(path), artifact_sha256=hashlib.sha256(path.read_bytes()).hexdigest())}
        self.assertEqual(c.claim_status(evidence, 'product-suite'), 'verified')
        self.assertEqual(c.claim_status(evidence, 'installed-native'), 'not_run')
        with self.assertRaisesRegex(ValueError, 'UNSUPPORTED_CLAIM'):
            c.claim_status(evidence, 'all-documents-perfect')
        with self.assertRaisesRegex(ValueError, 'EVIDENCE_SCOPE'):
            c.claim_status({'native-synthetic': {'status': 'verified'}}, 'native-synthetic')

    def test_build_rejects_stale_and_tampered_evidence(self):
        root=Path(tempfile.mkdtemp());report=root/'verification.json'
        current={'source_sha256':'current'}
        test=root/'tests.json';test.write_text(json.dumps(dict(identity=current,identity_after=current,
            passed=True,failures=0,errors=0,skipped=0,python_tests=1,scope='product-suite',
            js=[dict(test=p.name,exit_code=0,browser_skipped=False) for p in (P/'tests').glob('*.cjs')], browser_tests_skipped=[])))
        quality=root/'quality.json';quality.write_text(json.dumps(dict(passed=True,schema='omniforge.quality-regression.v1')))
        ui=root/'ui.json';ui.write_text(json.dumps(dict(passed=True,errors=[],blocked=[],historicalNegative={'detected':True},viewports=[{'width':1055},{'width':1400}])))
        evidence={k:dict(status='verified',scope=k,path=str(p),artifact_sha256=hashlib.sha256(p.read_bytes()).hexdigest())
            for k,p in [('product-suite',test),('product-ui',ui),('representative-quality',quality)]}
        report.write_text(json.dumps(dict(schema='omniforge.product-verification.v1',passed=True,
            identity=current,identity_after=current,evidence=evidence)))
        with patch.object(c,'identity',return_value=current), patch.object(c,'validate_quality_evidence'), patch.object(c,'validate_ui_evidence'):
            self.assertEqual(len(c.validate_build_evidence(report)),64)
            quality.write_text('{}')
            with self.assertRaisesRegex(ValueError,'EVIDENCE_ARTIFACT_INVALID'):
                c.validate_build_evidence(report)
        with patch.object(c,'identity',return_value={'source_sha256':'changed'}):
            with self.assertRaisesRegex(ValueError,'STALE_VERIFICATION'):
                c.validate_build_evidence(report)
        with self.assertRaisesRegex(ValueError,'VERIFICATION_REQUIRED'):
            c.validate_build_evidence(None)

    def test_quality_success_flag_without_source_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'QUALITY_EVIDENCE_INVALID'):
            c.validate_quality_evidence({'schema':'omniforge.quality-regression.v1','passed':True})

    def test_what_a_test_run_left_in_local_runs_is_not_source(self):
        # A cut-off test run leaves files in src/.local-runs. They are not source: the identity does not move,
        # and anything else that appears next to the source still does.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root/'omniforge').mkdir(); (root/'omniforge/a.py').write_text('x=1\n')
            before = c.fingerprint(root)
            left = root/'.local-runs/md-name-links-x/state'; left.mkdir(parents=True); (left/'q.sqlite').write_bytes(b'left')
            (left/'link').symlink_to(root/'omniforge/a.py')
            self.assertEqual(c.fingerprint(root), before)
            (root/'omniforge/.local-runs').mkdir(); (root/'omniforge/.local-runs/b.py').write_text('y=2\n')
            nested = c.fingerprint(root)
            self.assertNotEqual(nested, before)   # only the top one is scratch: this file would be shipped
            before = nested
            (root/'stray.py').write_text('z=3\n')
            self.assertNotEqual(c.fingerprint(root), before)
        spec = importlib.util.spec_from_file_location('build_app_for_test', P/'scripts/build_app.py')
        import sys
        sys.path.insert(0, str(P/'scripts'))
        try:
            b = importlib.util.module_from_spec(spec); spec.loader.exec_module(b)
        finally:
            sys.path.remove(str(P/'scripts'))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root/'omniforge').mkdir(); (root/'omniforge/a.py').write_text('x=1\n'); (root/'run_omniforge.py').write_text('')
            clean = b.source_files(root)
            (root/'.local-runs/t').mkdir(parents=True); (root/'.local-runs/t/x.json').write_text('{}')
            self.assertEqual(b.source_files(root), clean)
            (root/'stray.txt').write_text('no')
            with self.assertRaisesRegex(Exception, 'SOURCE_LAYOUT_INVALID'): b.source_files(root)
        script = (P/'scripts/test_product.py').read_text()
        self.assertIn('--require-browser', script)
        self.assertIn("if args.require_browser and report['browser_tests_skipped']:\n        return 1", script)

    def test_old_native_build_cannot_verify_current_build(self):
        path=Path(tempfile.mkdtemp())/'native.json'
        observed=dict(code_sha256='old',entrypoint_sha256='entry',candidate_root='/installed/candidate')
        path.write_text(json.dumps(dict(scope='installed-native',passed=True,installed=True,checks=[{'passed':True}],**observed)))
        evidence={'installed-native':dict(status='verified',scope='installed-native',path=str(path),artifact_sha256=hashlib.sha256(path.read_bytes()).hexdigest())}
        with self.assertRaisesRegex(ValueError,'NATIVE_EVIDENCE_BUILD_MISMATCH'):
            c.claim_status(evidence,'installed-native',dict(observed,code_sha256='new'))
        self.assertEqual(c.claim_status(evidence,'installed-native',observed),'verified')

    def test_ui_pass_flag_without_real_geometry_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'UI_EVIDENCE_INVALID'):
            c.validate_ui_evidence({'passed':True,'errors':[],'blocked':[],
                'historicalNegative':{'detected':True},'viewports':[{'width':1055},{'width':1400}]})
