// Preserve proven native grids and source-owned plain paragraph boundaries.
// The installed Kordoc renderer remains the sole block renderer. Never invent
// values, join words, reorder engine stories, or rewrite structured cells.
const MAX_CELLS = 100000;
const empty = () => ({text:'', colSpan:1, rowSpan:1});
const integer = value => Number.isSafeInteger(value) && value >= 0;
const text = value => typeof value === 'string' ? value.trim() : null;
// This models only the engine's disclosed plain-paragraph space trimming.
// Unlike removing all whitespace, it keeps word boundaries and paragraph
// order: "가 나" must never compare equal to "가나".
const paragraphValues = value => value.replace(/\r\n?/g, '\n').split('\n')
  .map(p => p.replace(/[ \t]+/g, ' ').trim()).filter(Boolean).join('\n');
const plainBlockKeys = new Set(['type','text','pageNumber']);
const plainCell = cell => !(cell.blocks || []).some(b =>
  !b || !['paragraph','text'].includes(b.type) || typeof b.text !== 'string' ||
  Object.keys(b).some(key => !plainBlockKeys.has(key)));
// Public Kordoc page renderer carries unnumbered running blocks into the
// preceding page. Filtering by equality silently drops those footer blocks.
function nativePages(kordoc, blocks, render) {
  return typeof kordoc.blocksToPages === 'function' ? kordoc.blocksToPages(blocks, render) : null;
}
function pagesEquivalent(kordoc, blocks, expected, render, allowPretty=false) {
  if (!expected) return true;
  const actual = nativePages(kordoc, blocks, render);
  return Array.isArray(actual) && actual.length === expected.length && actual.every((p,i) =>
    p.pageNumber === expected[i].pageNumber && (p.markdown === expected[i].markdown ||
      (allowPretty && prettyHtml(p.markdown) === expected[i].markdown)));
}

// Kordoc's htmlTables option prettifies already generated HTML tables. This
// formatting-only counterpart lets us require byte equality before changing
// any block. Pipe-table documents that cannot be reproduced are held intact.
function prettyHtml(markdown) {
  const tag = /(<\/?(?:table|tr|th|td)\b[^>]*>)/i;
  return markdown.replace(/^[ \t]*<table\b[\s\S]*?^[ \t]*<\/table>[^\S\n]*$/gm, table => {
    const parts = []; let depth = 0;
    for (const token of table.split(tag)) {
      if (!token) continue;
      if (tag.test(token)) {
        const closing = token.startsWith('</');
        if (closing) depth = Math.max(0, depth - 1);
        parts.push(' '.repeat(depth) + token);
        if (!closing) depth++;
      } else {
        const value = token.replace(/\s*\n\s*/g, ' ').trim();
        if (value) parts.push(' '.repeat(depth) + value);
      }
    }
    return parts.join('\n');
  });
}

function proposedGrid(table, source) {
  const fail = reason => ({reason});
  if (!source || !integer(source.rows) || !integer(source.cols) ||
      !source.rows || !source.cols || source.rows * source.cols > MAX_CELLS ||
      !Array.isArray(source.cells) || !source.cells.length ||
      !integer(table.rows) || !integer(table.cols) ||
      table.rows !== source.rows || table.cols < 1 || table.cols > source.cols ||
      !Array.isArray(table.cells) || table.cells.length !== table.rows ||
      table.cells.some(row => !Array.isArray(row) || row.length !== table.cols))
    return fail('unsupported_grid_dimensions');
  if (table.caption || table.captionBlocks?.length || table.cells.some(row => row.some(c =>
      !c || typeof c.text !== 'string' || c.blocks?.length)))
    return fail('structured_or_captioned_cell_unverified');
  const owner = Array.from({length:source.rows}, () => Array(source.cols).fill(null));
  const anchors = new Map();
  for (const cell of source.cells) {
    if (!integer(cell.row) || !integer(cell.col) || !integer(cell.rowspan) ||
        !integer(cell.colspan) || !cell.rowspan || !cell.colspan ||
        cell.row + cell.rowspan > source.rows || cell.col + cell.colspan > source.cols ||
        typeof cell.text !== 'string') return fail('invalid_source_cell');
    const key = cell.row + ',' + cell.col;
    if (anchors.has(key)) return fail('overlapping_source_cells');
    anchors.set(key, cell);
    for (let r = cell.row; r < cell.row + cell.rowspan; r++)
      for (let c = cell.col; c < cell.col + cell.colspan; c++) {
        if (owner[r][c]) return fail('overlapping_source_cells');
        owner[r][c] = cell;
      }
  }
  // Every omitted column must be covered by an origin that is still present.
  // An empty source origin is not equivalent to an absent covered placeholder.
  for (let r = 0; r < source.rows; r++)
    for (let c = table.cols; c < source.cols; c++)
      if (!owner[r][c] || owner[r][c].col >= table.cols)
        return fail('missing_origin_or_uncovered_column');
  const grid = Array.from({length:source.rows}, () => Array.from({length:source.cols}, empty));
  for (let r = 0; r < table.rows; r++)
    for (let c = 0; c < table.cols; c++) {
      const current = table.cells[r][c], origin = anchors.get(r + ',' + c);
      if (origin) {
        if (text(current.text) !== text(origin.text) || current.rowSpan !== origin.rowspan ||
            current.colSpan !== Math.min(origin.colspan, table.cols - c))
          return fail('origin_text_or_span_mismatch');
        grid[r][c] = {...current, colSpan:origin.colspan};
      } else {
        if (current.text.trim() || current.colSpan !== 1 || current.rowSpan !== 1)
          return fail('unexpected_engine_origin');
        grid[r][c] = {...current};
      }
    }
  if (source.cols === table.cols) return {unchanged:true};
  return {table:{...table, cols:source.cols, cells:grid}};
}

export async function repairHwpxTables(result, reference, kordocExports) {
  const evidence = {method:'source_origin_grid_vs_engine_trailing_covered_columns',
    source_text_modified:false, inferred_values:false, quality_approval:false,
    repairs:[], holds:[], paragraph_restorations:[],
    preservation:{outside_table_blocks_unchanged:true,source_images_unchanged:true,
      body_reordering_performed:false,word_boundaries_preserved:true}};
  const hold = (reason, extra={}) => evidence.holds.push({reason,...extra});
  if (result?.fileType !== 'hwpx') return {result,evidence};
  const source = reference?.tables, blocks = result.blocks;
  if (!Array.isArray(source) || !Array.isArray(blocks) ||
      typeof kordocExports?.blocksToMarkdown !== 'function') {
    hold('source_or_renderer_unavailable'); return {result,evidence};
  }
  const indices = blocks.flatMap((b,i) => b.type === 'table' && b.table ? [i] : []);
  // Native XML source IDs identify body tables even in layout page mode.
  // Matching text alone cannot establish ownership or authorize replacement.
  if (source.some(t => t.source_id)) {
    const rawRender = values => kordocExports.blocksToMarkdown(values);
    const equivalent = (values, markdown) => rawRender(values) === markdown ||
      prettyHtml(rawRender(values)) === markdown;
    if (!equivalent(blocks, result.markdown)) {
      hold('full_engine_render_not_byte_equivalent'); return {result,evidence};
    }
    if (!pagesEquivalent(kordocExports, blocks, result.pages, rawRender, true)) {
      hold('page_render_not_byte_equivalent'); return {result,evidence};
    }
    const sources = new Map(), engines = new Map();
    for (const t of source) {
      const id = t.source_id;
      if (id) sources.set(id, [...(sources.get(id) || []), t]);
      else hold('source_table_id_missing', {part:t.part});
    }
    for (const index of indices) {
      const id = blocks[index].table.sourceId;
      if (id) engines.set(id, [...(engines.get(id) || []), index]);
    }
    const updated = [...blocks];
    for (const [id, originals] of sources) {
      const hits = engines.get(id) || [];
      if (originals.length !== 1 || hits.length !== 1) {
        hold('source_id_missing_or_ambiguous', {source_id:id}); continue;
      }
      const original = originals[0], index = hits[0], table = blocks[index].table;
      if (original.scope !== 'body') {
        hold('nested_caption_or_nonbody_structure_unverified', {source_id:id}); continue;
      }
      // Geometry and content are separate acceptance gates. Existing native
      // values/objects can stay in a proven HTML grid even when source text is
      // incomplete or complex. Blank only known source anchor text for this
      // geometry check; a nonempty engine origin in an unowned/covered slot
      // must still fail rather than acquire guessed ownership.
      if (!Array.isArray(original.cells) || !Array.isArray(table.cells) ||
          table.cells.some(row => !Array.isArray(row))) {
        hold('unsupported_grid_dimensions', {source_id:id}); continue;
      }
      const anchors = new Set(original.cells.map(c => c.row + ',' + c.col));
      const geometry = proposedGrid({...table,caption:undefined,captionBlocks:undefined,
        cells:table.cells.map((row,r) => row.map((c,col) => ({...c,blocks:undefined,
          text:anchors.has(r + ',' + col) ? '' : c.text})))},
        {...original,cells:original.cells.map(c => ({...c,text:''}))});
      if (geometry.reason || !geometry.unchanged) {
        hold(geometry.reason || 'native_grid_dimension_difference', {source_id:id}); continue;
      }
      const preserveNativeStructure = reason => {
        hold(reason, {source_id:id,geometry_verification:'source_origin_addresses_and_spans_match',
          content_verification:'not_verified'});
        updated[index] = {...blocks[index],table:{...table,renderAsTable:true}};
        evidence.repairs.push({source_id:id,part:original.part,block_index:index,
          method:'native_structure_preserved_content_review_held',rows:original.rows,cols:original.cols,
          content_verification:'not_verified',native_cell_text_blocks_spans_and_assets_unchanged:true,
          paragraph_restoration_performed:false});
      };
      if (table.caption || table.captionBlocks?.length ||
          table.cells.some(row => row.some(c => c.blocks?.some(b => b.type === 'table')))) {
        preserveNativeStructure('nested_caption_or_nonbody_structure_unverified'); continue;
      }
      // Validate an unmodified native grid; image blocks remain native assets.
      // The renderer's image markdown is not source cell text.
      const withoutNativeImages = cell => {
        let value = cell.text;
        for (const b of cell.blocks || [])
          if (b.type === 'image' && b.text)
            value = value.split('![image](' + b.text + ')').join('');
        return value;
      };
      const plain = {...table, cells:table.cells.map(row => row.map(c => ({...c,
        text:withoutNativeImages(c), blocks:undefined})))};
      const normalizedSource = {...original, cells:original.cells.map(c => ({...c,
        text:paragraphValues(c.text)}))};
      plain.cells = plain.cells.map(row => row.map(c => ({...c,text:paragraphValues(c.text)})));
      const checked = proposedGrid(plain, normalizedSource);
      if (checked.reason || !checked.unchanged) {
        preserveNativeStructure(checked.reason || 'native_grid_dimension_difference'); continue;
      }
      // SourceId + exact native origin coordinates/spans establish ownership.
      // Restore only plain cells whose nonempty paragraph values already match
      // in order. Structured stories/styles remain native; missing/reordered
      // values never qualify through character/whitespace stripping.
      const cells = table.cells.map(row => row.map(c => ({...c})));
      for (const origin of original.cells) {
        const current = cells[origin.row][origin.col];
        if (!origin.plain_paragraphs_verified || !reference.hwpx_section_order?.verified ||
            !Array.isArray(origin.paragraphs)) continue;
        if (!plainCell(current)) {
          if (origin.paragraphs.map(p => p.text).join('\n') !== current.text)
            hold('plain_paragraph_structure_or_formatting_preserved',
              {source_id:id,row:origin.row,col:origin.col,paragraph_restoration_performed:false});
          continue;
        }
        const value = origin.paragraphs.map(p => p.text).join('\n');
        if (value === current.text) continue;
        // Renderer sanitization of unknown glyph/control ranges is not a
        // source-preserving representation, so retain and flag those cells.
        if (/[\u0000-\u0008\u000b-\u001f\ue000-\uf8ff]/u.test(value)) {
          hold('plain_paragraph_glyph_or_control_unverified', {source_id:id,row:origin.row,col:origin.col});
          continue;
        }
        if (paragraphValues(current.text) !== paragraphValues(value)) {
          hold('plain_paragraph_values_or_order_differ', {source_id:id,row:origin.row,col:origin.col});
          continue;
        }
        // No objects/formatting are removed: verified plain blocks carry only
        // the same paragraph text. Using native text makes the renderer retain
        // empty paragraphs as consecutive <br>, which its block path omits.
        cells[origin.row][origin.col] = {...current,text:value};
        delete cells[origin.row][origin.col].blocks;
        evidence.paragraph_restorations.push({source_id:id,row:origin.row,col:origin.col,
          paragraphs:origin.paragraphs.length,empty_paragraphs:origin.paragraphs.filter(p=>!p.text.trim()).length,
          method:'source_owned_plain_paragraph_boundaries_and_spaces',exact_source_text_restored_in_ir:true,
          rendered_horizontal_spaces:'native_renderer_normalization_not_exact_whitespace'});
      }
      updated[index] = {...blocks[index],table:{...table,cells,renderAsTable:true}};
      evidence.repairs.push({source_id:id,part:original.part,block_index:index,
        method:'verified_native_grid_render_as_html_table',rows:original.rows,
        cols:original.cols,all_origin_text_preserved:true,
        content_verification:'source_nonempty_paragraph_values_and_order_match'});
    }
    if (!evidence.repairs.length) return {result,evidence};
    const preservationFailed = updated.some((b,i) => b.type !== 'table' && b !== blocks[i]) ||
      updated.some((b,i) => b.type === 'table' && b !== blocks[i] && b.table.cells.some((row,r) => row.some((c,col) =>
        paragraphValues(c.text) !== paragraphValues(blocks[i].table.cells[r][col].text))));
    if (preservationFailed) {
      hold('post_repair_body_or_cell_value_preservation_failed');
      evidence.repairs=[]; evidence.paragraph_restorations=[];
      return {result,evidence};
    }
    return {result:{...result,blocks:updated,markdown:rawRender(updated),
      ...(result.pages ? {pages:nativePages(kordocExports, updated, rawRender).map((p,i) =>
        ({...result.pages[i],...p}))} : {})},evidence};
  }
  if (source.length !== indices.length) {
    hold('table_count_or_nested_structure_mismatch'); return {result,evidence};
  }
  const render = values => prettyHtml(kordocExports.blocksToMarkdown(values));
  if (render(blocks) !== result.markdown) {
    hold('full_engine_render_not_byte_equivalent'); return {result,evidence};
  }
  const pages = result.pages || [];
  if (!pagesEquivalent(kordocExports, blocks, result.pages, render)) {
    hold('page_render_not_byte_equivalent'); return {result,evidence};
  }
  const updated = [...blocks];
  for (let i = 0; i < indices.length; i++) {
    const index = indices[i], block = blocks[index], original = source[i];
    const part = /^Contents\/section(\d+)\.xml$/.exec(original.part || '');
    if (result.metadata?.pageMode !== 'section' || !part ||
        block.pageNumber !== Number(part[1]) + 1) {
      hold('section_to_block_order_unverified',{table_index:i,block_index:index}); continue;
    }
    const candidate = proposedGrid(block.table, original);
    if (candidate.reason) {
      hold(candidate.reason,{table_index:i,block_index:index,part:original.part}); continue;
    }
    if (candidate.unchanged) continue;
    updated[index] = {...block,table:candidate.table};
    evidence.repairs.push({table_index:i,block_index:index,part:original.part,
      page_number:block.pageNumber,rows:original.rows,
      engine_columns_before:block.table.cols,source_columns_preserved:original.cols,
      origin_cells:original.cells.length,all_origin_text_preserved:true});
  }
  if (!evidence.repairs.length) return {result,evidence};
  return {result:{...result,blocks:updated,markdown:render(updated),
    ...(result.pages ? {pages:nativePages(kordocExports, updated, render).map((p,i) =>
      ({...result.pages[i],...p}))} : {})},evidence};
}
