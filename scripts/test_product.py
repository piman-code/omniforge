"""Run current product tests with an asserted source origin, never legacy root."""
import argparse
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from product_contract import identity

PRODUCT = Path(__file__).resolve().parents[1]
SOURCE = PRODUCT / "src"
TESTS = PRODUCT / "tests"

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python-only", action="store_true")
    parser.add_argument("--pattern", default="test_*.py")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--require-browser", action="store_true", help="exit 1 when a screen test skipped its browser part")
    args = parser.parse_args()
    if args.report: args.report = args.report.resolve()
    before = identity()
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(SOURCE))
    sys.path.insert(1, str(TESTS))
    os.chdir(PRODUCT)
    package = importlib.import_module("omniforge")
    assert Path(package.__file__).resolve() == SOURCE / "omniforge/__init__.py", "WRONG_PRODUCT_SOURCE"
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.discover(str(TESTS), pattern=args.pattern))
    js_results = []
    if not args.python_only:
        node = PRODUCT / "build-inputs/macos-arm64-v1/Contents/Resources/runtime/node/bin/node"
        if not node.is_file():
            raise SystemExit("Explicit local Node build input missing; no installation or fallback")
        # The browser parts of the screen tests need Playwright. OMNIFORGE_BROWSER_MODULES names its node_modules; it is
        # handed on as NODE_PATH so every test finds it the same way. A test that could not open a browser says SKIPPED
        # and still exits 0: that is recorded per test, so a skipped browser part is never counted as checked.
        env = dict(os.environ)
        modules = os.environ.get("OMNIFORGE_BROWSER_MODULES")
        if modules:
            env["NODE_PATH"] = os.pathsep.join(part for part in (modules, env.get("NODE_PATH")) if part)
        for test in sorted(TESTS.glob("*.cjs")):
            proc = subprocess.run([str(node), str(test), str(SOURCE / "omniforge/web_static")], check=False, env=env,
                                  stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
            sys.stdout.write(proc.stdout); sys.stdout.flush()
            js_results.append({"test":test.name,"exit_code":proc.returncode,"browser_skipped":"SKIPPED" in proc.stdout})
    imported = {name: module.__file__ for name,module in list(sys.modules.items()) if name.startswith("omniforge") and getattr(module,"__file__",None)}
    assert all(Path(path).resolve().is_relative_to(SOURCE) for path in imported.values()), "MIXED_PRODUCT_IMPORTS"
    report = {"source":str(SOURCE),"python":sys.executable,"python_tests":result.testsRun,"failures":len(result.failures),"errors":len(result.errors),"skipped":len(result.skipped),"js":js_results,"imported_modules":imported,"passed":result.wasSuccessful() and all(x["exit_code"]==0 for x in js_results)}
    report['browser_tests_skipped'] = [row["test"] for row in js_results if row["browser_skipped"]]
    if report['browser_tests_skipped']:
        print("\nBROWSER TESTS SKIPPED (%d): %s\n  Their browser part did not run. Set OMNIFORGE_FIXTURE_CHROMIUM and OMNIFORGE_BROWSER_MODULES; the gate does not accept this report."
              % (len(report['browser_tests_skipped']), ", ".join(report['browser_tests_skipped'])), flush=True)
    report['identity'] = before
    report['identity_after'] = identity()
    report['scope'] = 'product-suite' if not args.python_only and args.pattern == 'test_*.py' else 'focused-tests'
    report['passed'] = report['passed'] and report['identity_after'] == before
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2))
    if args.require_browser and report['browser_tests_skipped']:
        return 1
    return 0 if report["passed"] else 1

if __name__ == "__main__":
    raise SystemExit(main())
