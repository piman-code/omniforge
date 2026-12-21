import {hwpHtmlTables,literalPuaRendering,nativePagesEquivalent} from './hwp_tables.mjs';
// Never classify by body-wide text search or unverified page numbers.
export function separateHwpRunningText(result,reference,kordoc) {
  const evidence={method:'source_control_exact_prefix_suffix_running_text',quality_approval:false,
    printed_page_mapping_verified:false,source_text_modified:false,headers:0,footers:0,holds:[]};
  const hold=reason=>{evidence.holds.push({reason});return {result,evidence};};
  if(result?.fileType!=='hwp')return {result,evidence};
  if(reference?.verified!==true || !Array.isArray(reference.running_controls) ||
      !Array.isArray(result.blocks) || typeof kordoc?.blocksToMarkdown!=='function')return hold('running_source_or_renderer_unavailable');
  const controls=reference.running_controls;
  if(!controls.length)return {result,evidence};
  if(controls.some(c=>!['header','footer'].includes(c.role) || typeof c.text!=='string' || (c.text && !c.supported)))return hold('complex_running_control_not_supported');
  const seen=new Set(),headers=[],footers=[];
  for(const c of controls) {
    if(!c.text)continue;
    const key=c.role+':'+c.text;if(seen.has(key))continue;seen.add(key);
    (c.role==='header'?headers:footers).push(c);
  }
  const blocks=result.blocks;
  if(headers.length+footers.length>=blocks.length)return hold('running_blocks_leave_no_body');
  const same=(b,c)=>b?.type==='paragraph' && b.text===c.text && !b.spans?.length && !b.table && !b.children?.length;
  if(headers.some((c,i)=>!same(blocks[i],c)) ||
      footers.some((c,i)=>!same(blocks[blocks.length-footers.length+i],c)))return hold('running_prefix_suffix_not_exact');
  if(Array.isArray(reference.body_paragraphs)) {
    for(const value of new Set([...headers,...footers].map(c=>c.text))) {
      // Complex paragraphs still own their literal source text. Ignoring a
      // paragraph merely because its inline controls are unverified can let
      // a missing engine header steal an identical real body paragraph.
      const bodyCount=reference.body_paragraphs.filter(p=>p.text===value).length;
      const runningCount=[...headers,...footers].filter(c=>c.text===value).length;
      const nativeCount=blocks.filter(b=>b.type==='paragraph' && b.text===value).length;
      if(nativeCount<bodyCount+runningCount)return hold('running_body_duplicate_ownership_unverified');
    }
    evidence.body_duplicate_occurrences_preserved=true;
  }
  try {
    const probes={},holds=[];
    const render=literalPuaRendering(blocks,reference,kordoc.blocksToMarkdown,probes,r=>holds.push(r)) ||
      (values=>hwpHtmlTables(kordoc.blocksToMarkdown(values)));
    if(holds.length || render(blocks)!==result.markdown)return hold('running_full_render_not_equivalent');
    if(!nativePagesEquivalent(blocks,result.pages,render,kordoc))return hold('running_page_render_not_equivalent');
    const end=blocks.length-footers.length,body=blocks.slice(headers.length,end),chunks=[render(body)];
    if(headers.length)chunks.push('## 원문 머리말\n\n'+render(blocks.slice(0,headers.length)));
    if(footers.length)chunks.push('## 원문 꼬리말\n\n'+render(blocks.slice(end)));
    const identified=blocks.map((b,i)=>i<headers.length?{...b,source_role:'header',source_control:headers[i]}:
      i>=end?{...b,source_role:'footer',source_control:footers[i-end]}:b);
    Object.assign(evidence,{headers:headers.length,footers:footers.length,body_blocks:body.length,
      body_order_preserved:true,original_blocks_and_page_order_preserved:true,all_running_text_retained:true});
    return {result:{...result,blocks:identified,markdown:chunks.join('\n\n'),
      reading_order:{mode:'body_first_running_text_appendix',native_page_order_verified:false}},evidence};
  } catch {return hold('running_render_failed');}
}
