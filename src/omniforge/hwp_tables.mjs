// HWP5 source IDs and native cell addresses authorize structure-only repairs.
// The installed Kordoc blocksToMarkdown remains the sole content renderer.
const MAX_CELLS = 100000;
const positive = n => Number.isSafeInteger(n) && n > 0;
const nonnegative = n => Number.isSafeInteger(n) && n >= 0;
const blank = () => ({text:'', rowSpan:1, colSpan:1});

export function renderedNativePages(blocks, pages, renderer, kordoc) {
  if(typeof kordoc?.blocksToPages==='function')return kordoc.blocksToPages(blocks,renderer)||[];
  return (pages||[]).map(p=>({pageNumber:p.pageNumber,
    markdown:renderer(blocks.filter(b=>b.pageNumber===p.pageNumber))}));
}

export function nativePagesEquivalent(blocks,pages,renderer,kordoc) {
  if(!pages)return true;
  const rendered=renderedNativePages(blocks,pages,renderer,kordoc);
  return rendered.length===pages.length && pages.every((p,i)=>
    p.pageNumber===rendered[i].pageNumber && p.markdown===rendered[i].markdown);
}

function ownedTextCheck(table, source) {
  const checked = {verified_cells:0, unverified_cells:0, empty_paragraph_cells:0, paragraph_order_checked:true,
    paragraph_order_check_scope:'verified_direct_plain_cells',
    whitespace_word_boundaries_preserved:true, whitespace_repairs:[]};
  for (const origin of source.cells) {
    if (origin.text_verified !== true || !Array.isArray(origin.paragraphs)) {
      checked.unverified_cells++; continue;
    }
    const current = table.cells?.[origin.row]?.[origin.col];
    if (!current || typeof current.text !== 'string')
      return {...checked,reason:'source_owned_cell_native_origin_missing'};
    if(origin.paragraphs.some(p=>typeof p.text!=='string' || !p.text.trim())) {
      checked.unverified_cells++;checked.empty_paragraph_cells++;continue;
    }
    const expected = origin.paragraphs.map(p=>p.text.trim()).join('\n');
    // Known-font translation needs a separate proven mapping. Never erase PUA
    // or all whitespace just to claim a source/native text match.
    if (/[\uE000-\uF8FF\u{F0000}-\u{FFFFD}]/u.test(expected) ||
        /[\uE000-\uF8FF\u{F0000}-\u{FFFFD}]/u.test(current.text)) {
      checked.unverified_cells++;continue;
    }
    const normalize = value=>value.replace(/\r\n?/g,'\n').trim();
    if (normalize(expected)!==normalize(current.text)) {
      const sourceParagraphs=expected.split('\n'), nativeParagraphs=normalize(current.text).split('\n');
      // Pair every paragraph in source order. Comparing only a document-wide
      // compact string would hide shifted paragraphs or words. Restore exact
      // source whitespace only in native cells without nested/styled blocks.
      const compact=value=>value.replace(/\s/g,'');
      if(current.blocks?.length || current.spans?.length ||
          sourceParagraphs.length!==nativeParagraphs.length ||
          sourceParagraphs.some((value,i)=>compact(value)!==compact(nativeParagraphs[i])))
        return {...checked,reason:'source_owned_cell_text_or_paragraph_order_mismatch',
          row:origin.row,col:origin.col};
      checked.whitespace_repairs.push({row:origin.row,col:origin.col,text:expected});
    }
    checked.verified_cells++;
  }
  return {...checked,paragraph_order_checked:checked.unverified_cells===0};
}

// Formatting-only counterpart of installed Kordoc 4.24.54 htmlTables (unchanged since 4.18.8).
// Require exact original whole-document and page reproduction before repair.
export function hwpHtmlTables(markdown) {
  const tag = /(<\/?(?:table|tr|th|td)\b[^>]*>)/i;
  const split = line => line.trim().replace(/^\|/, '').replace(/(?<!\\)\|$/, '')
    .split(/(?<!\\)\|/).map(c => c.trim());
  const html = cell => cell.split(/(<br>|(?<!\\)<\/?(?:u|sup|sub)>|<img\b[^>]*>)/)
    .map((part,i) => i % 2 ? part : part.replace(/\\([\\`*_{}[\]()#+\-.!|~<>$])/g, '$1')
      .replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')).join('');
  const lines = markdown.split('\n'), converted = [];
  for (let i=0;i<lines.length;i++) {
    if (!/^\s*\|.*\|\s*$/.test(lines[i]) || !lines[i+1] ||
        !/^\s*\|(?:\s*:?-{3,}:?\s*\|)+\s*$/.test(lines[i+1])) {
      converted.push(lines[i]); continue;
    }
    const rows=[split(lines[i])]; let j=i+2;
    for (;j<lines.length && /^\s*\|.*\|\s*$/.test(lines[j]);j++) rows.push(split(lines[j]));
    converted.push('<table>'+rows.map((row,r) => '<tr>'+row.map(c =>
      `<${r===0?'th':'td'}>${html(c)}</${r===0?'th':'td'}>`).join('')+'</tr>').join('')+'</table>');
    i=j-1;
  }
  const out=[];
  for (let i=0;i<converted.length;i++) {
    if (!/^\s*<table\b/i.test(converted[i])) {out.push(converted[i]);continue;}
    let depth=0,j=i,buffer='';
    for (;j<converted.length;j++) {
      buffer+=converted[j]+'\n';
      depth+=(converted[j].match(/<table\b/gi)||[]).length-(converted[j].match(/<\/table>/gi)||[]).length;
      if (depth<=0) break;
    }
    const parts=[];depth=0;
    for (const token of buffer.split(tag)) {
      if (!token) continue;
      if (tag.test(token)) {
        const closing=token.startsWith('</');if(closing)depth=Math.max(0,depth-1);
        parts.push(' '.repeat(depth)+token);if(!closing)depth++;
      } else {const value=token.replace(/\s*\n\s*/g,' ').trim();if(value)parts.push(' '.repeat(depth)+value);}
    }
    out.push(parts.join('\n'));i=j;
  }
  return out.join('\n');
}

function checkedGrid(table, source) {
  const fail=reason => ({reason});
  if (!source || !positive(source.rows) || !positive(source.cols) ||
      source.rows*source.cols>MAX_CELLS || !Array.isArray(source.cells) || !source.cells.length ||
      !positive(table.rows) || !positive(table.cols) || table.rows!==source.rows || table.cols>source.cols ||
      !Array.isArray(table.cells) || table.cells.length!==table.rows ||
      table.cells.some(row => !Array.isArray(row) || row.length!==table.cols))
    return fail('source_or_native_grid_dimensions_invalid');
  const owners=Array.from({length:source.rows},()=>Array(source.cols).fill(null)), anchors=new Map();
  for (const cell of source.cells) {
    if (!nonnegative(cell.row) || !nonnegative(cell.col) || !positive(cell.rowspan) ||
        !positive(cell.colspan) || cell.row+cell.rowspan>source.rows || cell.col+cell.colspan>source.cols)
      return fail('invalid_source_cell_address_or_span');
    const key=cell.row+','+cell.col;
    if (anchors.has(key)) return fail('overlapping_source_cells');
    anchors.set(key,cell);
    for(let r=cell.row;r<cell.row+cell.rowspan;r++)for(let c=cell.col;c<cell.col+cell.colspan;c++) {
      if(owners[r][c])return fail('overlapping_source_cells');owners[r][c]=cell;
    }
  }
  for (const cell of source.cells) if(cell.col>=table.cols) return fail('source_origin_missing_in_native_grid');
  for(let r=0;r<source.rows;r++)for(let c=table.cols;c<source.cols;c++)
    if(!owners[r][c] || owners[r][c].col>=table.cols) return fail('omitted_column_not_covered_by_retained_origin');
  const grid=Array.from({length:source.rows},()=>Array.from({length:source.cols},blank));
  let spanRepairs=0;
  for(let r=0;r<table.rows;r++)for(let c=0;c<table.cols;c++) {
    const current=table.cells[r][c], origin=anchors.get(r+','+c);
    if(!current || typeof current.text!=='string' || !positive(current.rowSpan) || !positive(current.colSpan))
      return fail('invalid_native_cell');
    if(origin) {
      if(current.rowSpan!==origin.rowspan || current.colSpan!==Math.min(origin.colspan,table.cols-c))
        return fail('source_and_native_span_mismatch');
      if(current.colSpan!==origin.colspan)spanRepairs++;
      grid[r][c]={...current,colSpan:origin.colspan};
    } else {
      if(current.text.trim() || current.blocks?.length || current.colSpan!==1 || current.rowSpan!==1)
        return fail('unexpected_native_origin_or_nonempty_covered_cell');
      grid[r][c]=current;
    }
  }
  return {table:source.cols===table.cols?table:{...table,cols:source.cols,cells:grid},
    spanRepairs,columnsRestored:source.cols-table.cols};
}

// Native blocks keep the literal source font codes. Probe only the public
// renderer to identify codes it silently drops; known Unicode mappings stay
// with that renderer. Temporary ASCII tokens never enter result.blocks.
export function literalPuaRendering(blocks, reference, renderer, evidence, hold) {
  const candidates=new Set();
  const inspect=text=> {if(typeof text==='string')for(const glyph of text)
    if(glyph.codePointAt(0)>=0xF0000 && glyph.codePointAt(0)<=0xFFFFD)candidates.add(glyph);};
  function visit(values,depth=0) {
    if(depth>64)throw new Error('NESTED_TABLE_DEPTH_LIMIT');
    for(const b of values||[]) {
      if(b.type!=='image')inspect(b.text);
      for(const s of b.spans||[])inspect(s.text);
      if(b.table) {
        inspect(b.table.caption);
        for(const row of b.table.cells)for(const cell of row) {inspect(cell.text);visit(cell.blocks,depth+1);}
        visit(b.table.captionBlocks,depth+1);
      }
      visit(b.children,depth+1);
    }
  }
  visit(blocks);
  const unknown=[...candidates].filter(glyph=>
    renderer([{type:'paragraph',text:'A'+glyph+'B'}])==='AB');
  const proof={method:'public_renderer_strip_probe_and_native_literal_retention',
    native_font_appearance_verified:false,quality_approval:false,
    preserved_occurrences:0,codepoints:[]};
  evidence.literal_pua_preservation=proof;
  if(!unknown.length)return null;
  if(reference?.verified!==true) {hold('source_literal_identity_not_verified');return null;}
  const baselineRaw=renderer(blocks), baseline=hwpHtmlTables(baselineRaw);
  function nativeContains(prefix) {
    const seen=new WeakSet();
    function search(value) {
      if(typeof value==='string')return value.includes(prefix);
      if(!value || typeof value!=='object' || ArrayBuffer.isView(value) || value instanceof ArrayBuffer || seen.has(value))return false;
      seen.add(value);
      return Object.values(value).some(search);
    }
    return search(blocks);
  }
  let counter=0,prefix;
  do {prefix='OMNIFORGELITERALPUAGUARD'+counter+++'X';}
  while(nativeContains(prefix) || baseline.includes(prefix) || baselineRaw.includes(prefix));
  const markers=new Map(unknown.map(glyph=>[glyph,prefix+glyph.codePointAt(0).toString(16).toUpperCase()+'END']));
  const protect=text=>typeof text==='string'?text.replace(/[\u{F0000}-\u{FFFFD}]/gu,glyph=>markers.get(glyph)||glyph):text;
  function clone(values,depth=0) {
    if(depth>64)throw new Error('NESTED_TABLE_DEPTH_LIMIT');
    return (values||[]).map(b=> {
      const out={...b};
      if(b.type!=='image' && typeof b.text==='string')out.text=protect(b.text);
      if(b.spans)out.spans=b.spans.map(s=>({...s,text:protect(s.text)}));
      if(b.children)out.children=clone(b.children,depth+1);
      if(b.table)out.table={...b.table,
        ...(typeof b.table.caption==='string'?{caption:protect(b.table.caption)}:{}),
        cells:b.table.cells.map(row=>row.map(cell=>({...cell,text:protect(cell.text),
          ...(cell.blocks?{blocks:clone(cell.blocks,depth+1)}:{})}))),
        ...(b.table.captionBlocks?{captionBlocks:clone(b.table.captionBlocks,depth+1)}:{})};
      return out;
    });
  }
  const protectedBlocks=clone(blocks), protectedRaw=renderer(protectedBlocks),
    protectedMarkdown=hwpHtmlTables(protectedRaw);
  const withoutMarkers=text=> {for(const marker of markers.values())text=text.split(marker).join('');return text;};
  // Marker length must not change sanitization, escaping, whitespace, headings
  // or other visible text. If it does, retain the existing result and report.
  // Check before HTML prettification: a formerly empty cell now containing a
  // retained glyph legitimately gains an indented text line in pretty HTML.
  if(withoutMarkers(protectedRaw)!==baselineRaw) {
    hold('literal_pua_protected_render_not_equivalent_when_markers_removed');return null;
  }
  for(const [glyph,marker] of markers) {
    const count=protectedMarkdown.split(marker).length-1;
    if(count) {
      proof.codepoints.push({codepoint:'U+'+glyph.codePointAt(0).toString(16).toUpperCase(),preserved_occurrences:count});
      proof.preserved_occurrences+=count;
    }
  }
  function render(values) {
    const cloned=clone(values), original=renderer(values), raw=renderer(cloned);
    if(withoutMarkers(raw)!==original)throw new Error('LITERAL_PUA_PAGE_RENDER_NOT_EQUIVALENT');
    let markdown=hwpHtmlTables(raw);
    for(const [glyph,marker] of markers)markdown=markdown.split(marker).join(glyph);
    return markdown;
  }
  return proof.preserved_occurrences?render:null;
}

export async function repairHwpTables(result, reference, kordocExports) {
  const evidence={method:'hwp5_control_id_and_cell_address_native_grid_guard',
    source_text_modified:false,inferred_values:false,quality_approval:false,
    source_cell_text_verification:'separate_independent_audit_required',
    owned_cell_text_checks:[],repairs:[],holds:[]};
  const hold=(reason,extra={})=>evidence.holds.push({reason,...extra});
  if(result?.fileType!=='hwp')return {result,evidence};
  if(!Array.isArray(reference?.tables) || !Array.isArray(result.blocks) ||
      typeof kordocExports?.blocksToMarkdown!=='function') {
    hold('source_or_renderer_unavailable');return {result,evidence};
  }
  const render=blocks=>hwpHtmlTables(kordocExports.blocksToMarkdown(blocks));
  try {
    if(render(result.blocks)!==result.markdown) {
      hold('full_engine_render_not_byte_equivalent');return {result,evidence};
    }
    if(!nativePagesEquivalent(result.blocks,result.pages,render,kordocExports)) {
      hold('page_render_not_byte_equivalent');return {result,evidence};
    }
  } catch {hold('original_native_render_failed');return {result,evidence};}
  const sourceIds=new Map(),engineIds=new Map();
  for(const source of reference.tables)if(source.source_id)
    sourceIds.set(source.source_id,[...(sourceIds.get(source.source_id)||[]),source]);
  function collect(blocks,depth=0) {
    if(depth>64)throw new Error('NESTED_TABLE_DEPTH_LIMIT');
    for(const b of blocks||[]) {
      if(b.table) {
        const id=b.table.sourceId;
        if(id)engineIds.set(id,[...(engineIds.get(id)||[]),{table:b.table,topLevel:depth===0}]);
        else hold('native_table_source_id_missing');
        for(const row of b.table.cells||[])for(const c of row)collect(c.blocks,depth+1);
        collect(b.table.captionBlocks,depth+1);
      }
      collect(b.children,depth+1);
    }
  }
  try {collect(result.blocks);}catch {hold('nested_table_depth_limit');return {result,evidence};}
  for(const [id] of sourceIds)if(!engineIds.has(id))hold('source_table_not_retained_in_native_blocks',{source_id:id});
  const updates=new Map();
  for(const [id,tables] of engineIds) {
    const sources=sourceIds.get(id)||[];
    if(tables.length!==1 || sources.length!==1) {hold('source_id_missing_or_ambiguous',{source_id:id});continue;}
    const {table,topLevel}=tables[0],source=sources[0],checked=checkedGrid(table,source);
    if(source.verified!==true) {hold('source_cell_addresses_not_independently_verified',{source_id:id});continue;}
    if(checked.reason) {hold(checked.reason,{source_id:id});continue;}
    let contentVerification='separate_independent_audit_required';
    if(reference.text_evidence_version==='hwp5-owned-paragraphs.v1') {
      const textCheck=ownedTextCheck(table,source);
      const {whitespace_repairs:whitespaceRepairs,...textEvidence}=textCheck;
      evidence.owned_cell_text_checks.push({source_id:id,...textEvidence,
        source_whitespace_restored_cells:textCheck.reason?0:whitespaceRepairs.length,
        content_verification:textCheck.reason?'not_verified':
          textCheck.unverified_cells?'partially_verified':'verified_direct_plain_cells'});
      if(textCheck.reason) {
        hold(textCheck.reason,{source_id:id,row:textCheck.row,col:textCheck.col,
          content_verification:'not_verified',existing_structure_only_repair_retained:true});
        contentVerification='not_verified';
      } else contentVerification=textCheck.unverified_cells?'partially_verified':'verified_direct_plain_cells';
      if(textCheck.unverified_cells)hold(textCheck.empty_paragraph_cells?
        'source_owned_cell_empty_paragraph_order_not_verified':'source_owned_cell_complex_or_font_text_not_verified',
        {source_id:id,unverified_cells:textCheck.unverified_cells,
         existing_structure_only_repair_retained:true});
      if(!textCheck.reason && whitespaceRepairs.length) {
        const byPosition=new Map(whitespaceRepairs.map(c=>[c.row+','+c.col,c]));
        checked.table={...checked.table,cells:checked.table.cells.map((row,r)=>row.map((cell,c)=>
          byPosition.has(r+','+c)?{...cell,text:byPosition.get(r+','+c).text}:cell))};
        updates.set(table,checked.table);
        evidence.repairs.push({source_id:id,part:source.part,
          method:'independent_owned_plain_cell_source_whitespace_restored',
          cells:whitespaceRepairs.map(({row,col})=>({row,col})),
          character_and_number_order_preserved:true,paragraph_order_preserved:true,
          word_boundaries_restored:true,source_text_modified:false,
          nested_blocks_modified:false});
      }
    }
    // Do not convert unaffected multicolumn tables, or lose native inline
    // formatting when the HTML renderer cannot represent a styled span.
    const structured=table.cells.some(row=>row.some(c=>c.colSpan>1 || c.rowSpan>1 ||
      c.blocks?.some(b=>b.type==='table' || b.type==='separator')));
    const flattened=topLevel && table.cols===1 && !table.renderAsTable && !structured;
    if(!flattened && !checked.columnsRestored)continue;
    if(flattened && table.cells.some(row=>row.some(c=>c.blocks?.some(b=>
        b.spans?.some(s=>Object.entries(s).some(([key,value])=>key!=='text' && Boolean(value))))))) {
      hold('styled_single_column_html_representation_unverified',{source_id:id});continue;
    }
    updates.set(table,{...checked.table,renderAsTable:true});
    evidence.repairs.push({source_id:id,part:source.part,rows:source.rows,
      columns_before:table.cols,columns_after:source.cols,
      origin_cells:source.cells.length,restored_colspans:checked.spanRepairs,
      method:checked.columnsRestored?'source_covered_trailing_columns_and_spans_restored':'native_single_column_structure_retained',
      all_native_origin_text_and_blocks_preserved:checked.table.cells===table.cells,
      content_verification:contentVerification,
      native_character_and_number_order_preserved:true});
  }
  function replace(blocks) {
    return (blocks||[]).map(b=> {
      const out={...b};
      if(b.children)out.children=replace(b.children);
      if(b.table) {
        const t=updates.get(b.table)||b.table;
        out.table={...t,cells:t.cells.map(row=>row.map(c=>c.blocks?{...c,blocks:replace(c.blocks)}:c)),
          ...(t.captionBlocks?{captionBlocks:replace(t.captionBlocks)}:{})};
      }
      return out;
    });
  }
  const blocks=updates.size?replace(result.blocks):result.blocks;
  let protectedRender;
  try {protectedRender=literalPuaRendering(blocks,reference,kordocExports.blocksToMarkdown,evidence,hold);}
  catch {hold('literal_pua_public_render_probe_failed');}
  if(!updates.size && !protectedRender)return {result,evidence};
  let markdown,pages;
  try {
    const finalRender=protectedRender||render;
    markdown=finalRender(blocks);
    if(result.pages) {
      const rendered=renderedNativePages(blocks,result.pages,finalRender,kordocExports);
      pages=result.pages.map((p,i)=>({...p,markdown:rendered[i].markdown}));
    }
  } catch {
    hold('literal_pua_page_render_not_equivalent');
    if(evidence.literal_pua_preservation) {
      evidence.literal_pua_preservation.preserved_occurrences=0;
      evidence.literal_pua_preservation.codepoints=[];
    }
    if(!updates.size)return {result,evidence};
    markdown=render(blocks);
    if(result.pages) {
      const rendered=renderedNativePages(blocks,result.pages,render,kordocExports);
      pages=result.pages.map((p,i)=>({...p,markdown:rendered[i].markdown}));
    }
  }
  return {result:{...result,blocks,markdown,...(pages?{pages}:{})},evidence};
}
