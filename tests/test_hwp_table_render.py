"""Structure repair exercises the installed public Kordoc renderer, no mocks.

Uses an existing verified receipt (see test_hwp_equations.installed_engine);
skips when none is available and never installs.
"""
import json
from pathlib import Path
import subprocess
import unittest

from test_hwp_equations import installed_engine, node_for


class HwpTableRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        receipt = installed_engine()
        cls.node = node_for(receipt)
        if not receipt or not cls.node:
            raise unittest.SkipTest('Existing verified Kordoc and Node required; never auto-install')
        cls.engine = Path(receipt['path']) / 'runtime/node_modules/kordoc/dist/index.js'
        cls.repair = Path(__file__).resolve().parents[1] / 'src/omniforge/hwp_tables.mjs'

    def evaluate(self, body):
        prelude = f"""
import assert from 'node:assert/strict';
import * as k from {json.dumps(self.engine.as_uri())};
import {{repairHwpTables,hwpHtmlTables}} from {json.dumps(self.repair.as_uri())};
const c=(text,rowSpan=1,colSpan=1)=>({{text,rowSpan,colSpan}});
const block=(table,pageNumber=1)=>({{type:'table',table,pageNumber}});
const result=blocks=>({{success:true,fileType:'hwp',blocks,markdown:hwpHtmlTables(k.blocksToMarkdown(blocks)),
 pages:[{{pageNumber:1,markdown:hwpHtmlTables(k.blocksToMarkdown(blocks.filter(b=>b.pageNumber===1)))}}]}});
const source=(id,rows,cols,cells)=>({{source_id:id,part:'BodyText/Section0',rows,cols,cells,verified:true}});
const origin=(row,col,rowspan=1,colspan=1)=>({{row,col,rowspan,colspan}});
"""
        process = subprocess.run([self.node, '--input-type=module', '-'],
            input=prelude + body + "\nconsole.log('PASS');\n", text=True,
            capture_output=True, timeout=30)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(process.stdout.strip(), 'PASS')

    def test_single_column_retains_three_rows_without_editing_native_text(self):
        self.evaluate("""
const table={sourceId:'t1',rows:3,cols:1,cells:[[c('first')],[c('second')],[c('third')]]};
const original=result([block(table)]), before=JSON.stringify(original);
assert(!original.markdown.includes('<table>'));
const repaired=await repairHwpTables(original,{tables:[source('t1',3,1,[origin(0,0),origin(1,0),origin(2,0)])]},k);
assert.equal(repaired.evidence.repairs.length,1);assert.equal(repaired.evidence.holds.length,0);
assert.equal(repaired.result.markdown.match(/<tr>/g).length,3);
assert.equal(JSON.stringify(original),before);assert.deepEqual(repaired.result.blocks[0].table.cells,table.cells);
assert.equal(repaired.result.pages[0].markdown,repaired.result.markdown);
assert.equal(repaired.evidence.source_text_modified,false);assert.equal(repaired.evidence.quality_approval,false);
""")

    def test_covered_trailing_column_and_native_clamped_span_are_restored(self):
        self.evaluate("""
const table={sourceId:'t1',rows:2,cols:2,cells:[[c('one'),c('two')],[c('three'),c('four')]]};
const original=result([block(table)]);
const repaired=await repairHwpTables(original,{tables:[source('t1',2,3,
 [origin(0,0),origin(0,1,1,2),origin(1,0),origin(1,1,1,2)])]},k);
const fixed=repaired.result.blocks[0].table;
assert.equal(fixed.cols,3);assert.equal(fixed.cells[0][1].colSpan,2);
assert.equal(repaired.evidence.repairs[0].restored_colspans,2);
assert.equal(repaired.result.markdown.match(/colspan="2"/g).length,2);
for(let r=0;r<2;r++)for(let col=0;col<2;col++)assert.equal(fixed.cells[r][col].text,table.cells[r][col].text);
assert.equal(table.cols,2);
""")

    def test_nested_caption_and_image_blocks_are_preserved_without_false_flatten_repairs(self):
        self.evaluate("""
const nested={sourceId:'t2',rows:1,cols:1,cells:[[c('inside')]]};
const cell={...c('outside'),blocks:[{type:'text',text:'outside'},block(nested),{type:'image',text:'image-1.png'}]};
const table={sourceId:'t1',rows:1,cols:1,cells:[[cell]],captionBlocks:[{type:'text',text:'caption'}]};
const original=result([block(table)]);
const repaired=await repairHwpTables(original,{tables:[source('t1',1,1,[origin(0,0)]),source('t2',1,1,[origin(0,0)])]},k);
assert.strictEqual(repaired.result,original);assert.equal(repaired.evidence.repairs.length,0);
assert.equal(original.markdown.match(/<table>/g).length,2);assert(original.markdown.includes('image-1.png'));
assert(original.markdown.includes('caption'));
""")

    def test_missing_origin_and_overlapping_source_cells_hold_without_guessing(self):
        self.evaluate("""
const original=result([block({sourceId:'t1',rows:1,cols:1,cells:[[c('retained')]]})]);
for(const cells of [[origin(0,0),origin(0,1)],[origin(0,0,1,2),origin(0,1)]]) {
 const repaired=await repairHwpTables(original,{tables:[source('t1',1,2,cells)]},k);
 assert.strictEqual(repaired.result,original);assert.equal(repaired.evidence.repairs.length,0);
 assert.equal(repaired.evidence.holds.length,1);
}
""")

    def test_source_id_ambiguity_and_native_span_disagreement_hold(self):
        self.evaluate("""
const original=result([block({sourceId:'t1',rows:1,cols:1,cells:[[c('retained')]]})]);
for(const tables of [[source('t1',1,1,[origin(0,0)]),source('t1',1,1,[origin(0,0)])],
 [source('t1',2,1,[origin(0,0,2,1)])]]) {
 const repaired=await repairHwpTables(original,{tables},k);
 assert.strictEqual(repaired.result,original);assert.equal(repaired.evidence.holds.length,1);
}
""")

    def test_whole_and_page_render_must_be_byte_equivalent(self):
        self.evaluate("""
const tables=[source('t1',1,1,[origin(0,0)])];
for(const where of ['markdown','page']) {
 const original=result([block({sourceId:'t1',rows:1,cols:1,cells:[[c('retained')]]})]);
 if(where==='markdown')original.markdown+='changed';else original.pages[0].markdown+='changed';
 const repaired=await repairHwpTables(original,{tables},k);
 assert.strictEqual(repaired.result,original);assert.equal(repaired.evidence.repairs.length,0);
 assert.equal(repaired.evidence.holds[0].reason,where==='markdown'?'full_engine_render_not_byte_equivalent':'page_render_not_byte_equivalent');
}
""")

    def test_styled_flattened_content_stays_intact_until_html_style_can_be_verified(self):
        self.evaluate("""
const cell={...c('styled'),blocks:[{type:'text',text:'styled',spans:[{text:'styled',bold:true}]}]};
const original=result([block({sourceId:'t1',rows:1,cols:1,cells:[[cell]]})]);
const repaired=await repairHwpTables(original,{tables:[source('t1',1,1,[origin(0,0)])]},k);
assert.strictEqual(repaired.result,original);
assert.equal(repaired.evidence.holds[0].reason,'styled_single_column_html_representation_unverified');
""")

    def test_missing_independent_source_does_not_claim_repaired_structure(self):
        self.evaluate("""
const original=result([block({sourceId:'t1',rows:1,cols:1,cells:[[c('retained')]]})]);
const repaired=await repairHwpTables(original,null,k);
assert.strictEqual(repaired.result,original);assert.equal(repaired.evidence.holds[0].reason,'source_or_renderer_unavailable');
""")

    def test_unverified_source_coordinates_are_held(self):
        self.evaluate("""
const original=result([block({sourceId:'t1',rows:1,cols:1,cells:[[c('retained')]]})]);
const table=source('t1',1,1,[origin(0,0)]);table.verified=false;
const repaired=await repairHwpTables(original,{tables:[table]},k);
assert.strictEqual(repaired.result,original);
assert.equal(repaired.evidence.holds[0].reason,'source_cell_addresses_not_independently_verified');
""")

    def test_unknown_native_pua_is_retained_and_known_circled_digits_still_map(self):
        self.evaluate("""
const glyph=String.fromCodePoint(0xF0028), known=String.fromCodePoint(0xF02B1,0xF02B2);
assert.equal(k.blocksToMarkdown([{type:'paragraph',text:'A'+glyph+'B'}]),'AB');
assert.equal(k.blocksToMarkdown([{type:'paragraph',text:known}]),'①②');
const blocks=[{type:'paragraph',text:'known '+known+' literal A'+glyph+'B',pageNumber:1}];
const original=result(blocks), before=JSON.stringify(original);
const repaired=await repairHwpTables(original,{verified:true,tables:[]},k);
assert(repaired.result.markdown.includes('①②'));assert(repaired.result.markdown.includes('A'+glyph+'B'));
assert(!repaired.result.markdown.includes(known));assert.strictEqual(repaired.result.blocks,original.blocks);
assert.equal(JSON.stringify(original),before);assert.equal(repaired.evidence.holds.length,0);
assert.equal(repaired.evidence.literal_pua_preservation.preserved_occurrences,1);
assert.equal(repaired.evidence.literal_pua_preservation.native_font_appearance_verified,false);
assert.equal(repaired.evidence.quality_approval,false);
""")

    def test_ascii_marker_collision_keeps_original_literal_marker_text(self):
        self.evaluate("""
const glyph=String.fromCodePoint(0xF0028), literal='OMNIFORGELITERALPUAGUARD0XF0028END';
const original=result([{type:'paragraph',text:literal+' A'+glyph+'B',pageNumber:1}]);
const repaired=await repairHwpTables(original,{verified:true,tables:[]},k);
assert(repaired.result.markdown.includes(literal));assert(repaired.result.markdown.includes('A'+glyph+'B'));
assert(!repaired.result.markdown.includes('OMNIFORGELITERALPUAGUARD1X'));
assert.equal(repaired.evidence.literal_pua_preservation.preserved_occurrences,1);
assert.equal(repaired.evidence.holds.length,0);
""")

    def test_glyph_only_cells_and_span_text_retain_codepoints_in_each_page(self):
        self.evaluate("""
const glyph=String.fromCodePoint(0xF0023);
const table={sourceId:'t1',rows:1,cols:2,cells:[[c(glyph),c('visible')]]};
const paragraph={type:'paragraph',text:'A'+glyph+'B',spans:[{text:'A'+glyph+'B',bold:true}],pageNumber:2};
const original=result([block(table),paragraph]);
original.pages.push({pageNumber:2,markdown:hwpHtmlTables(k.blocksToMarkdown([paragraph]))});
const before=JSON.stringify(original);
const repaired=await repairHwpTables(original,{verified:true,tables:[source('t1',1,2,[origin(0,0),origin(0,1)])]},k);
assert.equal(repaired.evidence.literal_pua_preservation.preserved_occurrences,2);
assert.equal([...repaired.result.markdown].filter(ch=>ch===glyph).length,2);
assert.equal(repaired.result.pages.map(p=>[...p.markdown].filter(ch=>ch===glyph).length).reduce((a,b)=>a+b),2);
assert(repaired.result.pages[1].markdown.includes('**A'+glyph+'B**'));
assert.equal(JSON.stringify(original),before);assert.strictEqual(repaired.result.blocks,original.blocks);
assert.deepEqual(repaired.result.blocks[0].table.cells,table.cells);assert.equal(repaired.evidence.holds.length,0);
""")

    def test_unverified_source_or_different_original_page_blocks_literal_repair(self):
        self.evaluate("""
const glyph=String.fromCodePoint(0xF0026);
for(const change of ['source','page']) {
 const original=result([{type:'paragraph',text:'A'+glyph+'B',pageNumber:1}]);
 if(change==='page')original.pages[0].markdown+=' changed';
 const before=JSON.stringify(original);
 const repaired=await repairHwpTables(original,{verified:change!=='source',tables:[]},k);
 assert.strictEqual(repaired.result,original);assert.equal(JSON.stringify(original),before);
 assert.equal(repaired.evidence.holds[0].reason,change==='source'?'source_literal_identity_not_verified':'page_render_not_byte_equivalent');
}
""")


if __name__ == '__main__':
    unittest.main()
