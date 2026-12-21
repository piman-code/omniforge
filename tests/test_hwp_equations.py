"""Pinned EqEdit corrections on the installed Kordoc, and fail-closed loader contracts.

Text-level patcher checks need only Node. Engine checks use an existing verified
Kordoc receipt from an explicit registry and skip otherwise; nothing is installed.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from omniforge import tools

PRODUCT = Path(__file__).resolve().parents[1]
MODULE = PRODUCT / 'src/omniforge/hwp_equations.mjs'
WORKER = PRODUCT / 'src/omniforge/kordoc_worker.mjs'


def installed_engine():
    """Existing verified Kordoc receipt from OMNIFORGE_ENGINE_REGISTRY, the product
    registry or the repository registry. Never installs or downloads."""
    explicit = os.environ.get('OMNIFORGE_ENGINE_REGISTRY')
    candidates = [Path(explicit)] if explicit else [tools.REGISTRY, PRODUCT.parent / '.local-runs/engines']
    previous = tools.REGISTRY
    try:
        for registry in candidates:
            if not registry.is_dir():
                continue
            tools.REGISTRY = registry
            try:
                receipt = tools.active('kordoc')
            except ValueError:
                continue
            if receipt:
                return receipt
    finally:
        tools.REGISTRY = previous
    return None


def node_for(receipt):
    return receipt['launch_command'][0] if receipt else shutil.which('node')


def run_node(node, script, payload=None, argv=()):
    process = subprocess.run([node, '--input-type=module', '-e', script, *argv],
                             input=json.dumps(payload) if payload is not None else None,
                             capture_output=True, text=True, timeout=60)
    return process


# Synthetic bundle text with only the signatures the patchers look for.
FIXTURES = {
    'chunk-LT4QALSF.js': '\n'.join([
        'function replaceFrac(input) { return "orig"; }',
        'function replaceRootOf(input) { return "orig"; }',
        'function replaceAllMatrix(input) {',
        '  const outer = matElem.removeOutterBrackets ? findEnclosingBrackets(input, cursor) : null;',
        '  return outer;',
        '}',
        'function replaceAllBar(input) { return "orig"; }',
        'function replaceAllBrace(input) { return input; }',
        'function hmlToLatex(input) {',
        '  let out = input;',
        '  out = replaceFrac(out);',
        '  out = replaceRootOf(out);',
        '  out = replaceAllMatrix(out);',
        '  out = replaceAllBar(out);',
        '  return out;',
        '}', '']),
    'chunk-D5G3ZTB5.js': '\n'.join([
        'function normalizeScripts(input) {',
        '  return input.replace(/\\^([^\\s{}_^]+)/g, "^{$1}").replace(/_([^\\s{}_^]+)/g, "_{$1}");',
        '}',
        'function hwpEquationToLatex(equation) { return "orig"; }',
        '',
        '// src/hwp5/ir-assemble.ts',
        'var INLINE_TABLE_MARK = "";', '']),
    'index.js': '\n'.join([
        'import {', '  hwpEquationToLatex,', '  other', '} from "./chunk-D5G3ZTB5.js";',
        'import {', '  mapPuaText', '} from "./chunk-J6RGZQIL.js";',
        'import "./chunk-LT4QALSF.js";',
        'export { other };', '']),
}

PATCH_SCRIPT = """import fs from 'node:fs';
const m=await import(process.argv[1]);
const input=JSON.parse(fs.readFileSync(0,'utf8')),out={};
for(const [name,code] of Object.entries(input)){try{out[name]={patched:m.PATCHERS[name](code)};}catch(e){out[name]={error:e.message};}}
console.log(JSON.stringify(out));"""


class PatcherTextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = node_for(installed_engine())
        if not cls.node:
            raise unittest.SkipTest('Node unavailable; no installation attempted')

    def patch(self, fixtures):
        process = run_node(self.node, PATCH_SCRIPT, fixtures, [MODULE.resolve().as_uri()])
        self.assertEqual(process.returncode, 0, process.stderr)
        return json.loads(process.stdout)

    def test_fixtures_patch_in_place_with_exactly_one_signature_each(self):
        out = self.patch(FIXTURES)
        eqedit = out['chunk-LT4QALSF.js']['patched']
        self.assertIn('const outer = null;', eqedit)
        self.assertIn('out = replaceRootOf(out);\n  out = replaceAllBar(out);\n  out = replaceFrac(out);\n  out = replaceAllMatrix(out);', eqedit)
        for name in ('replaceFrac', 'replaceRootOf', 'replaceAllBar'):
            self.assertEqual(eqedit.count('function ' + name + '('), 1)
            self.assertNotIn('function ' + name + '(input) { return "orig"; }', eqedit)
        equation = out['chunk-D5G3ZTB5.js']['patched']
        self.assertEqual(equation.count('([^\\s{}_^&#]+)'), 2)
        self.assertIn('function prepareSourceEquation(', equation)
        self.assertIn('function hwpEquationToLatex(equation)', equation)
        self.assertNotIn('return "orig"', equation)
        self.assertTrue(out['index.js']['patched'].endswith(
            'export {hwpEquationToLatex as auditEquationToLatex, mapPuaText as auditMapPuaText};\n'))

    def test_signature_drift_fails_closed(self):
        mutations = {
            'duplicate_function': ('chunk-LT4QALSF.js', lambda c: c + 'function replaceFrac(x) {}\n'),
            'matrix_boundary_changed': ('chunk-LT4QALSF.js', lambda c: c.replace('const outer = matElem', 'const outer2 = matElem')),
            'replace_order_changed': ('chunk-LT4QALSF.js', lambda c: c.replace('  out = replaceAllMatrix(out);\n', '')),
            'script_atom_once': ('chunk-D5G3ZTB5.js', lambda c: c.replace('_([^\\s{}_^]+)', '_([^\\s]+)')),
            'assemble_marker_missing': ('chunk-D5G3ZTB5.js', lambda c: c.replace('// src/hwp5/ir-assemble.ts', '// moved')),
            'entry_without_side_effect_import': ('index.js', lambda c: c.replace('import "./chunk-LT4QALSF.js";\n', '')),
            'entry_without_equation_binding': ('index.js', lambda c: c.replace('  hwpEquationToLatex,\n', '')),
        }
        for label, (name, edit) in mutations.items():
            with self.subTest(label):
                out = self.patch({name: edit(FIXTURES[name])})
                self.assertEqual(out[name].get('error'), 'HWP_EQUATION_ENGINE_SIGNATURE_MISMATCH')


CANDIDATES = {
    'bar_context': 'rm bar BE =1 , bar EF = root{2}',
    'fraction_digits': '1 over16',
    'root_fraction': 'rm bar VI = root{2} over 2',
    'script_spacing': 'bar{rmBD``}`=ROOT{5^2`+5^2}=5ROOT2',
    'nested_fraction': 'dy over dx = {dy over dt} over {dx over dt}',
    'fraction_scripts': 'x^2 over y_1',
    'square_root': 'y=sqrt {ax+b} +c',
    'indexed_root': 'root {3} of {x+1}+z',
    'subgroup_bar': '{a+bar{BC}}=d',
    'adjacent_bars': 'bar AB = bar AC = root{2}',
    'implicit_tail': 'g(x)={2x}over{1+x^{2}',
    'redundant_closure': '=int{{1}over{2sqrt{t}}dt}}',
    'hyperbolic': 'coshx=sqrt{1+sinh^{2}x}',
    'glued_fraction': '1over3',
    'matrix_scripts': 'pmatrix {x^n-1&0#0&x^n-1}',
    'matrix_context': '{a+pmatrix {1&2#3&4}}=b',
    'literal_text': '"answer" = 16', 'empty': '', 'unsupported_accent': 'bar + x {3}',
}

# Frozen output of the Kordoc 4.18.8 patched adapter (2026-11-09), kept as the
# contract for every later engine version. The `root 3 of` quirk is intentional.
FROZEN = {
    '{a} over {b}': '\\frac{{ a }}{{ b }}', 'a over b': '\\frac{a}{b}', '1 over 2 + 3': '\\frac{1}{2} + 3',
    'sqrt {x^2 + y^2}': '\\sqrt { x ^ { 2 } + y ^ { 2 } }', 'sqrt x': '\\sqrt x',
    'root 3 of {x}': '\\sqrt { 3 } of { x }', 'root {3} of {x}': '\\sqrt[ 3 ]{ x }',
    'bar x + vec v': '\\overline{ x } + \\overrightarrow{ v }', 'barx': 'barx',
    'hat{x} over y': '\\frac{\\widehat{ x }}{y}', 'rm A cdot rm B times 2': 'A \\cdot B \\times 2', 'rmA': 'A',
    'x^2 y_i': 'x ^ { 2 } y _ { i }', 'x^{2}&y': 'x ^ { 2 } & y', 'a_i#b': 'a _ { i } #b',
    'sum _{i=1} ^{n} x_i': '\\sum _ { i=1 } ^ { n } x _ { i }', 'int _0 ^1 f(x) dx': '\\int _ { 0 } ^ { 1 } f(x) dx',
    'pmatrix {a & b # c & d}': '\\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}',
    'left [ matrix {1 & 2 # 3 & 4} right ]': '\\left [ \\begin{matrix} 1 & 2 \\\\ 3 & 4 \\end{matrix} \\right ]',
    'cases {x & x>0 # -x & x<0}': '\\begin{cases} x & x>0 \\\\ -x & x<0 \\end{cases}',
    'left ( {1} over {2} right )': '\\left ( \\frac{{ 1 }}{{ 2 }} \\right )', 'a`b`c': 'a b c',
    'sin x + cosx': '\\sin x + \\cos x', '2 times 3 cdots n': '2 \\times 3 \\cdots n',
    '{x+1} over {x-1} = 5': '\\frac{{ x+1 }}{{ x-1 }} = 5',
}

ENGINE_SCRIPT = """import fs from 'node:fs';
const [moduleUrl,engine,selfPath]=process.argv.slice(1);
const {loadSafeHwpEngine,PINNED_EQUATION_ENGINE}=await import(moduleUrl);
const {engine:k,evidence}=await loadSafeHwpEngine(engine),source=JSON.parse(fs.readFileSync(0,'utf8')),result={};
for(const [key,value] of Object.entries(source)){try{result[key]={latex:k.auditEquationToLatex(value)};}catch(e){result[key]={error:e.message};}}
try{await loadSafeHwpEngine(selfPath);result.pin={error:'UNEXPECTED_SUCCESS'};}catch(e){result.pin={error:e.message};}
console.log(JSON.stringify({evidence,result,pins:PINNED_EQUATION_ENGINE,parse:typeof k.parse,pua:k.auditMapPuaText(String.fromCodePoint(0xF02B1))}));"""

CACHED_GRAPH_SCRIPT = """import {pathToFileURL} from 'node:url';
const [moduleUrl,engine]=process.argv.slice(1);
await import(pathToFileURL(engine).href);
const {loadSafeHwpEngine}=await import(moduleUrl);
try{await loadSafeHwpEngine(engine);console.log('UNEXPECTED_SUCCESS');}catch(e){console.log(e.message);}"""


class InstalledEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.receipt = installed_engine()
        if not cls.receipt:
            raise unittest.SkipTest('Existing verified Kordoc unavailable; no installation attempted')
        cls.node = node_for(cls.receipt)
        cls.engine = Path(cls.receipt['path']) / 'runtime/node_modules/kordoc/dist/index.js'
        payload = {**CANDIDATES, **{'sample:' + key: key for key in FROZEN}}
        process = run_node(cls.node, ENGINE_SCRIPT, payload, [MODULE.resolve().as_uri(), str(cls.engine), str(MODULE.resolve())])
        if process.returncode:
            raise AssertionError('SAFE_EQUATION_MODULE_LOAD_FAILED: ' + process.stderr[-800:])
        cls.data = json.loads(process.stdout)
        cls.stderr = process.stderr

    def tex(self, key):
        self.assertNotIn('error', self.data['result'][key], self.data['result'][key])
        return re.sub(r'\s+', '', self.data['result'][key]['latex'])

    def test_loader_is_quiet_on_stderr(self):
        # documents.py parses converter stderr as JSON on failure; warnings would corrupt it.
        self.assertEqual(self.stderr, '')

    def test_version_pins_match_receipt_and_targets(self):
        self.assertEqual(self.data['evidence']['version'], tools.TARGETS['kordoc']['version'])
        self.assertEqual(self.data['evidence']['version'], self.receipt['version'])
        self.assertEqual(self.data['pins']['version'], self.receipt['version'])

    def test_pinned_hashes_match_installed_files(self):
        for name, expected in self.data['pins']['files'].items():
            self.assertRegex(name, r'^(index|chunk-[A-Z0-9]{8})\.js$')
            self.assertRegex(expected, r'^[0-9a-f]{64}$')
            self.assertEqual(hashlib.sha256((self.engine.parent / name).read_bytes()).hexdigest(), expected, name)
        self.assertEqual(self.data['evidence']['installed_bundle_sha256s'], self.data['pins']['files'])
        self.assertEqual(sorted(self.data['evidence']['patched_files']), sorted(self.data['pins']['files']))

    def test_engine_surface_and_evidence(self):
        self.assertEqual(self.data['parse'], 'function')
        self.assertEqual(self.data['pua'], '①')
        self.assertFalse(self.data['evidence']['installed_bundle_written'])
        self.assertEqual(self.data['evidence']['loader'], 'node:module.registerHooks(load)')
        self.assertEqual(len(self.data['evidence']['corrections']), 5)

    def test_frozen_sample_outputs_unchanged(self):
        for key, expected in FROZEN.items():
            with self.subTest(key):
                self.assertEqual(self.data['result']['sample:' + key].get('latex'), expected)

    def test_bar_preserves_both_segments_and_value(self): self.assertEqual(self.tex('bar_context'), r'\overline{BE}=1,\overline{EF}=\sqrt{2}')
    def test_multidigit_denominator_group(self): self.assertEqual(self.tex('fraction_digits'), r'\frac{1}{16}')
    def test_root_is_entire_fraction_numerator(self): self.assertEqual(self.tex('root_fraction'), r'\overline{VI}=\frac{\sqrt{2}}{2}')
    def test_spacing_keeps_addition_outside_exponent(self): self.assertEqual(self.tex('script_spacing'), r'\overline{BD}=\sqrt{5^{2}+5^{2}}=5\sqrt{2}')
    def test_nested_fractions_keep_derivative_relationship(self): self.assertEqual(self.tex('nested_fraction'), r'\frac{dy}{dx}=\frac{{\frac{dy}{dt}}}{{\frac{dx}{dt}}}')
    def test_scripts_belong_to_fraction_operands(self): self.assertEqual(self.tex('fraction_scripts'), r'\frac{x^{2}}{y_{1}}')
    def test_square_root_group(self): self.assertEqual(self.tex('square_root'), r'y=\sqrt{ax+b}+c')
    def test_indexed_root_preserves_next_operand(self): self.assertEqual(self.tex('indexed_root'), r'\sqrt[3]{x+1}+z')
    def test_bar_does_not_delete_enclosing_expression(self): self.assertEqual(self.tex('subgroup_bar'), r'{a+\overline{BC}}=d')
    def test_adjacent_bars_have_separate_arguments(self): self.assertEqual(self.tex('adjacent_bars'), r'\overline{AB}=\overline{AC}=\sqrt{2}')
    def test_implicit_tail_group_closes_denominator(self): self.assertEqual(self.tex('implicit_tail'), r'g(x)=\frac{{2x}}{{1+x^{2}}}')
    def test_redundant_closure_does_not_remove_operand(self): self.assertEqual(self.tex('redundant_closure'), r'=\int{\frac{{1}}{{2\sqrt{t}}}dt}')
    def test_hyperbolic_function_meaning(self): self.assertEqual(self.tex('hyperbolic'), r'\coshx=\sqrt{1+\sinh^{2}x}')
    def test_literal_text_and_empty(self):
        self.assertEqual(self.tex('literal_text'), r'\text{answer}=16'); self.assertEqual(self.tex('empty'), '')
    def test_glued_fraction_operator(self): self.assertEqual(self.tex('glued_fraction'), r'\frac{1}{3}')
    def test_matrix_script_boundaries(self): self.assertEqual(self.tex('matrix_scripts'), r'\begin{pmatrix}x^{n-1}&0\\0&x^{n-1}\end{pmatrix}')
    def test_matrix_keeps_enclosing_expression(self): self.assertEqual(self.tex('matrix_context'), r'{a+\begin{pmatrix}1&2\\3&4\end{pmatrix}}=b')
    def test_unsupported_accent_fails_closed(self): self.assertEqual(self.data['result']['unsupported_accent']['error'], 'HWP_EQUATION_ACCENT_ARGUMENT_UNSUPPORTED')
    def test_unpinned_engine_fails_closed(self): self.assertEqual(self.data['result']['pin']['error'], 'HWP_EQUATION_ENGINE_VERSION_UNSUPPORTED')

    def test_changed_bundle_file_fails_closed_before_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / 'dist'; fake.mkdir()
            for name in self.data['pins']['files']:
                (fake / name).write_bytes((self.engine.parent / name).read_bytes() + b'\n// changed\n')
            process = run_node(self.node, "const {loadSafeHwpEngine}=await import(process.argv[1]);try{await loadSafeHwpEngine(process.argv[2]);console.log('UNEXPECTED_SUCCESS');}catch(e){console.log(e.message);}",
                               None, [MODULE.resolve().as_uri(), str(fake / 'index.js')])
            self.assertEqual(process.stdout.strip(), 'HWP_EQUATION_ENGINE_VERSION_UNSUPPORTED', process.stderr)

    def test_already_cached_unpatched_graph_is_rejected(self):
        process = run_node(self.node, CACHED_GRAPH_SCRIPT, None, [MODULE.resolve().as_uri(), str(self.engine)])
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(process.stdout.strip(), 'HWP_EQUATION_ENGINE_PATCH_NOT_APPLIED')

    def test_worker_reports_unpinned_engine_as_code_and_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            process = subprocess.run([self.node, str(WORKER), str(MODULE), os.devnull, tmp, 'hwp'],
                                     capture_output=True, text=True, timeout=60)
        self.assertEqual(process.returncode, 1)
        self.assertEqual(json.loads(process.stderr.strip())['code'], 'HWP_EQUATION_ENGINE_VERSION_UNSUPPORTED')


if __name__ == '__main__':
    unittest.main()
