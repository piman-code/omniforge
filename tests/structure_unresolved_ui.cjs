const fs=require('node:fs'),assert=require('node:assert/strict');
const src=fs.readFileSync(__dirname+'/note_mask_ui.cjs','utf8');
const make=new Function('require','__dirname',src.slice(0,src.indexOf('(async()=>'))+';return env;')(require,__dirname);
(async()=>{
 const e=make(),g=e.get,p='of-link-plan-';e.setTab('links');e.context.setTimeout=setTimeout;
 const warnings={unresolved_reference_count:2,unresolved_references:[{document:'synthetic.md',reference:'missing-note',reason:'TARGET_NOT_FOUND_IN_SELECTED_SCOPE',kind:'markdown'}],excluded_asset_count:1,excluded_assets:[{document:'synthetic.md',reference:'../outside.md',reason:'OUTSIDE_DEPENDENCY_ROOT',kind:'markdown'}]};
 const plan={preview_id:'scan',fingerprint:'f',full_folder_copy:true,candidate_count:0,candidates:[],...warnings};
 e.context.window.OmniForgeWorkspaceTools.api=async action=>{
  if(action==='notes/structure-start')return{scan_job_id:'scan',state:'completed',phase:'ready',checked_documents:613,total_documents:613,worker_active:false,options:{root:'/synthetic'},result:plan};
  if(action==='notes/review')return{selection_fingerprint:'s',candidates:[],...warnings};
  if(action==='notes/structure-start-apply')return{scan_job_id:'scan',state:'completed',phase:'completed',worker_active:false,result:{output_root:'/copies/result',document_count:613,file_count:615,...warnings,unresolved_references_report:'existing-links.json',excluded_assets_report:'excluded-assets.json'}};
  throw Error(action);
 };
 const verify=el=>{const t=el.text();assert.match(t,/선택한 폴더에서 대상을 확인하지 못한 기존 링크 2개/);assert.match(t,/원문의 문장과 링크는 그대로 보존/);assert.match(t,/선택한 폴더 밖에 대상이 있을 수/);assert.match(t,/목록 앞 1개 표시/);assert.doesNotMatch(t,/TARGET_NOT_FOUND_IN_SELECTED_SCOPE|ORIGINAL_REFERENCE_UNRESOLVED|OUTSIDE_DEPENDENCY_ROOT/);const blocks=el.querySelectorAll('details').filter(x=>!x.className?.includes('of-structure-more')&&!x.className?.includes('of-links-ai')),unresolved=blocks.find(x=>x.className?.includes('of-note-unresolved')),excluded=blocks.find(x=>x!==unresolved);assert.ok(unresolved);assert.match(unresolved.text(),/missing-note/);assert.doesNotMatch(unresolved.text(),/outside.md/);assert.match(excluded.text(),/outside.md/);assert.doesNotMatch(excluded.text(),/missing-note/);};
 g('of-links-save-copy').checked=true;g('of-links-save-copy').onchange();
 await g(p+'preview').click();verify(g(p+'candidates'));await g(p+'review').click();verify(g(p+'diff'));g(p+'output').value='/copies';g(p+'references').checked=true;g(p+'references').change();await g(p+'apply').click();verify(g(p+'receipt'));assert.match(g(p+'receipt').text(),/\/copies\/result\/existing-links.json/);assert.match(g(p+'receipt').text(),/\/copies\/result\/excluded-assets.json/);
 console.log(JSON.stringify({passed:4,checks:['preview scope-limited unresolved warning distinct from excluded assets','review preserves distinction and safe labels','completed receipt retains both warnings','both relative report paths resolved under output']}));
})().catch(e=>{console.error(e);process.exit(1)});
