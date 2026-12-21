"""Exact source prefix classification, original preservation and public renderer."""
import json
from pathlib import Path
import unittest

import test_hwp_table_render as table_tests
from omniforge.hwp_reference import paragraph_text


class HwpHeaderRoleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        table_tests.HwpTableRenderTests.setUpClass.__func__(cls)

    def evaluate(self, body):
        header = Path(__file__).resolve().parents[1] / 'src/omniforge/hwp_headers.mjs'
        table_tests.HwpTableRenderTests.evaluate(self, f"import {{separateHwpRunningText}} from {json.dumps(header.as_uri())};\n" + """
const para=text=>({type:'paragraph',text,pageNumber:1});
const control=(role,text)=>({role,text,supported:true,part:'BodyText/Section0',control_record:1,control_sha256:'a'});
const ref=running_controls=>({verified:true,tables:[],running_controls});
""" + body)

    def test_body_same_phrase_kept_and_headers_footers_appended(self):
        self.evaluate("""
const original=result([para('same phrase'),para('cover'),para('same phrase'),para('footer')]), before=JSON.stringify(original);
const done=separateHwpRunningText(original,ref([control('header','same phrase'),control('footer','footer')]),k);
assert.equal(done.evidence.holds.length,0);assert(done.result.markdown.startsWith('cover'));
assert.equal(done.result.markdown.match(/same phrase/g).length,2);
assert(done.result.markdown.includes('## 원문 머리말'));assert(done.result.markdown.includes('## 원문 꼬리말'));
assert.equal(JSON.stringify(original),before);assert.deepEqual(done.result.pages,original.pages);
assert.equal(done.result.blocks[0].source_role,'header');assert.equal(done.result.blocks[1].text,'cover');
""")

    def test_repeated_running_controls_deduped_without_body_deletion(self):
        self.evaluate("""
const original=result([para('header'),para('body'),para('header')]);
const done=separateHwpRunningText(original,ref([control('header','header'),control('header','header')]),k);
assert.equal(done.evidence.headers,1);assert.equal(done.result.markdown.match(/header/g).length,2);
""")

    def test_mismatch_whitespace_nested_spans_and_complex_are_held(self):
        self.evaluate("""
for(const original of [result([para(' header'),para('body')]),result([{...para('header'),spans:[{text:'header',bold:true}]},para('body')])]) {
 const done=separateHwpRunningText(original,ref([control('header','header')]),k);
 assert.strictEqual(done.result,original);assert.equal(done.evidence.holds[0].reason,'running_prefix_suffix_not_exact');
}
const original=result([para('header'),para('body')]);
const done=separateHwpRunningText(original,ref([{...control('header','header'),supported:false}]),k);
assert.strictEqual(done.result,original);assert.equal(done.evidence.holds[0].reason,'complex_running_control_not_supported');
""")

    def test_absent_reference_no_controls_and_no_body(self):
        self.evaluate("""
const original=result([para('body')]);
assert.strictEqual(separateHwpRunningText(original,ref([]),k).result,original);
assert.strictEqual(separateHwpRunningText(original,null,k).result,original);
assert.strictEqual(separateHwpRunningText(original,ref([control('header','body')]),k).result,original);
""")

    def test_bad_whole_or_page_render_held(self):
        self.evaluate("""
for(const where of ['whole','page']) {
 const original=result([para('header'),para('body')]);
 if(where==='whole')original.markdown+='extra';else original.pages[0].markdown+='extra';
 const done=separateHwpRunningText(original,ref([control('header','header')]),k);
 assert.strictEqual(done.result,original);assert.equal(done.evidence.holds.length,1);
}
""")

    def test_repaired_table_unknown_pua_and_known_unicode_mapping_retained(self):
        self.evaluate("""
const glyph=String.fromCodePoint(0xF0028), known=String.fromCodePoint(0xF02B1);
const native=result([para('header'),block({sourceId:'t1',rows:1,cols:1,cells:[[c('A'+glyph+'B '+known)]]})]);
const reference={...ref([control('header','header')]),tables:[source('t1',1,1,[origin(0,0)])]};
const fixed=await repairHwpTables(native,reference,k);
const done=separateHwpRunningText(fixed.result,reference,k);
assert.equal(done.evidence.holds.length,0);assert(done.result.markdown.startsWith('<table>'));
assert(done.result.markdown.includes('A'+glyph+'B'));assert(done.result.markdown.includes('①'));
assert.deepEqual(done.result.pages,fixed.result.pages);assert.deepEqual(done.result.blocks[1],fixed.result.blocks[1]);
""")

    def test_reapplication_holds_and_empty_engine_omitted_control_is_ignored(self):
        self.evaluate("""
const original=result([para('header'),para('body')]);
const reference=ref([control('header','header'),{...control('footer',''),supported:false}]);
const first=separateHwpRunningText(original,reference,k);
assert.equal(first.evidence.headers,1);assert.equal(first.evidence.footers,0);
const second=separateHwpRunningText(first.result,reference,k);
assert.strictEqual(second.result,first.result);assert.equal(second.evidence.holds[0].reason,'running_full_render_not_equivalent');
""")


class HwpParagraphTests(unittest.TestCase):
    def test_scalar_unicode_and_truncated_inline_control(self):
        self.assertEqual(paragraph_text('literal \U000f0028'.encode('utf-16le')), 'literal \U000f0028')
        for data in (b'x', b'\x09\x00', b'\x00\xd8'):
            with self.assertRaises((ValueError, UnicodeError)):
                paragraph_text(data)


if __name__ == '__main__':
    unittest.main()
