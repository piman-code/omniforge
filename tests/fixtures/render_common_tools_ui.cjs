/* Offline capture and checks of the shared step tools in all five tabs (2026-10-20): typed folder path in card ①,
 * undo after a folder change (server re-check of the earlier preview), "이 탭 초기화" with its undo, folder aliases and
 * the A/B choice in the conversion card. Product HTML/CSS/JS in headless Chromium with synthetic intercepted APIs;
 * no server, real folders, file writes, AI call or installed app.
 * Usage: NODE_PATH=<playwright modules> node render_common_tools_ui.cjs <evidence-dir> [web_static-root]
 * Env: OMNIFORGE_CAPTURE_WIDTHS=1400,1055 OMNIFORGE_CAPTURE_THEMES=light,dark OMNIFORGE_CAPTURE_ONLY=<name prefix> */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const evidence=path.resolve(process.argv[2]||'.local-runs/common-tools-ui/run-001');
const root=path.resolve(process.argv[3]||path.join(__dirname,'../../src/omniforge/web_static'));
const origin='http://omniforge-fixture.invalid';
const A='/synthetic/수업 자료',B='/synthetic/2학기 자료',NA='/synthetic/변환 결과/노트',NB='/synthetic/상담 기록';
const hex=c=>c.repeat(32);
// ---- conversion: one server library per folder, stable document ids ----
const names=[['1학기/수업계획서.hwpx','hwpx'],['1학기/평가 계획.hwp','hwp'],['1학기/교과서 3단원.pdf','pdf'],['2학기/가정통신문.hwp','hwp'],['연수/연수 자료.pptx','pptx']];
const library=(input,id)=>{const documents=names.map(([name,format],i)=>({id:id.slice(0,31)+String(i),document_id:id.slice(0,31)+String(i),name,format,bytes:1000*(i+1),state:'waiting',eligible:true}));
 return {id,generation:1,input_root:input,output_root:input+'/변환 결과',total:documents.length,documents,ignored_formats:{},state:'ready',analysis:{totals:{files:documents.length,bytes:15000,runnable_files:documents.length,empty_files:0,new_candidates:documents.length,reuse_candidates:0,unsupported_files:0},formats:[{format:'hwp',files:2},{format:'hwpx',files:1},{format:'pdf',files:1},{format:'pptx',files:1}],unsupported_formats:{},recommendation:{order:'small',default_order:'auto',reasons:[]},estimate:{seconds_range:[30,300],output_bytes_range:[1000,9000]}}};};
const libs={[A]:library(A,hex('a')),[B]:library(B,hex('b'))};
// ---- MD / privacy: one preview job per folder ----
const rules={md:[{operation:'replace',query:'2학년 1반',replacement:'2-1',ignore_whitespace:false}],mask:[{mode:'mask',operation:'mask',pattern_kind:'name',mask_style:'middle'},{mode:'mask',operation:'mask',pattern_kind:'phone',mask_style:'type'}]};
const samples={md:[['수업/1학기/주간계획.md','2학년 1반 수업','2-1'],['생활/학급 공지.md','2학년 1반 공지','2-1']],mask:[['상담/홍길동 상담 001.md','홍길동 학생과 면담','홍*동'],['수업/수업계획.md','담당 김철수 선생님','김*수']]};
// ---- structure / AI ----
const plan=key=>({preview_id:key,fingerprint:'f',candidate_count:2,reason_counts:{existing_link:2},candidates:[{id:'c1',path:'수업/1단원 개요.md',target:'수업/1단원 개요.md',links:['수업/2단원 활동'],addition:'\n- [[수업/2단원 활동]]\n',before:'# 1단원\n',after:'# 1단원\n- [[수업/2단원 활동]]\n',selectable:true,body_changed:true,reason:'existing_link',evidence:[]},{id:'c2',path:'수업/2단원 활동.md',target:'수업/2단원 활동.md',links:['수업/1단원 개요'],addition:'\n- [[수업/1단원 개요]]\n',before:'# 2단원\n',after:'# 2단원\n- [[수업/1단원 개요]]\n',selectable:true,body_changed:true,reason:'existing_link',evidence:[]}],full_folder_copy:true,coverage:{total_documents:12,analyzed_documents:12,skipped_documents:0},unresolved_reference_count:0,unresolved_references:[],excluded_asset_count:0,excluded_assets:[]});
const aiDocs=['수업/1학기/주간계획.md','수업/1학기/준비물 목록.md','생활/학급 공지.md'];

function responses(s){
 const jobs={},scans={},scopes={};let favorites={paths:[A,NA,B],aliases:{[A]:'3학년 수업 자료',[NA]:'변환한 노트'}};
 const batchJob=(tab,input,id)=>({id,scope:hex('5'),state:'preview_ready',fingerprint:'f'.repeat(64),input_root:input,rules:rules[tab],included_matches:samples[tab].length,excluded_matches:0,total_matches:samples[tab].length,matches:samples[tab].length,changed_documents:samples[tab].length,checked_documents:12,total_documents:12,selected_documents:12,documents_total:12,counts_complete:true,preview_editable:true,resume_allowed:false,worker_active:false,cancel_pending:false,save_mode:'original',suffix:'',protect_syntax:true});
 let openRoot='',openTab='md';
 return {'GET /api/session':{token:'synthetic-token'},'GET /api/ui/appearance':{mode:s.theme},'POST /api/ui/appearance':b=>({mode:b.mode}),
  'GET /api/library-queues':{items:[]},
  'POST /api/libraries':b=>libs[b.input_root]||libs[A],['POST /api/libraries/'+hex('a')+'/scan']:libs[A],['POST /api/libraries/'+hex('b')+'/scan']:libs[B],
  ['POST /api/libraries/'+hex('a')+'/plan']:{offset:0,total:5,documents:libs[A].documents},['POST /api/libraries/'+hex('b')+'/plan']:{offset:0,total:5,documents:libs[B].documents},
  'POST /api/vault-sync/recent':{last_job:null},'POST /api/markdown-batch/rules-list':{items:[],total:0},'POST /api/markdown-batch/jobs':{items:[],has_more:false},
  'POST /api/markdown-batch/open':b=>{openRoot=b.input_root;return {id:hex('5'),documents_total:12,total:12};},
  'POST /api/markdown-batch/preview':b=>{const tab=(b.rules||[]).some(r=>r.mode==='mask')?'mask':'md',id=(tab==='md'?'6':'7').repeat(31)+(openRoot===A||openRoot===NA?'a':'b');jobs[id]=batchJob(tab,openRoot,id);return {...jobs[id],state:'reading'};},
  'POST /api/markdown-batch/status':b=>{if(!jobs[b.job_id])throw Object.assign(Error('gone'),{code:'MD_BATCH_JOB_NOT_FOUND'});return jobs[b.job_id];},
  'POST /api/markdown-batch/matches':b=>{const tab=b.job_id?.startsWith('7')?'mask':'md';return {items:samples[tab].map(([name,before,replacement],i)=>({id:String(i+1).repeat(32),name,line:i+1,operation:tab==='mask'?'mask':'replace',pattern_kind:'name',before,replacement,snippet_match_offset:0,snippet_match_length:3})),total:samples[tab].length};},
  'POST /api/markdown-batch/cancel':{},
  'GET /api/ai-connections/status':{providers:{codex:{state:'login_required'}},login_active:false},
  'GET /api/ai-document/runtime':{ready:false,state:'login_required',installed:true,logged_in:false},
  'POST /api/ai-document/open':b=>{const id=(b.input_root===NA?'c':'d').repeat(32);scopes[id]=b.input_root;return {scope_id:id,id,input_root:b.input_root,total:aiDocs.length,documents:aiDocs.map((name,i)=>({document_id:String(i+1).repeat(31)+id[0],name})),offset:0};},
  'POST /api/ai-document/documents':b=>{if(!scopes[b.scope_id])throw Object.assign(Error('gone'),{code:'AI_DOCUMENT_ITEM_NOT_FOUND'});return {scope_id:b.scope_id,id:b.scope_id,input_root:scopes[b.scope_id],documents:aiDocs.map((name,i)=>({document_id:String(i+1).repeat(31)+b.scope_id[0],name})),total:aiDocs.length,offset:0};},
  'POST /api/workspace/tools':b=>{if(b.action==='grades/folders')return require('./product_ui.cjs').gradeView(b);
   if(b.action==='folders/validate'){if(/missing/.test(b.path))throw Object.assign(Error('missing'),{code:'INVALID_DIRECTORY_PATH'});return {path:b.path};}
   if(b.action==='folders/favorites')return favorites;
   if(b.action==='folders/favorites-save'){favorites={paths:b.paths,aliases:b.aliases||{}};return favorites;}
   if(b.action==='documents'){const lib=Object.values(libs).find(l=>l.id===b.library_id)||libs[A];return {library_id:lib.id,generation:1,documents:lib.documents,total:5,filtered_total:5,offset:0};}
   if(b.action==='drafts/list')return {items:[]};if(['notes/jobs','notes/structure-jobs'].includes(b.action))return {jobs:[]};if(b.action==='notes/mappings')return {mappings:[]};if(b.action==='notes/recovery-list')return {records:[]};
   if(b.action==='notes/structure-start'){const key=(b.root===A?'e':'f').repeat(32);scans[key]={scan_job_id:key,preview_id:key,state:'completed',phase:'ready',worker_active:false,resume_allowed:false,checked_documents:12,total_documents:12,options:{root:b.root,dependency_root:b.root,parent_guidance:false,skip_external_assets:false,recursive:true},result:plan(key)};return scans[key];}
   if(b.action==='notes/structure-status'){if(!scans[b.scan_job_id])throw Object.assign(Error('gone'),{code:'NOTE_OPERATIONS_JOB_NOT_FOUND'});return scans[b.scan_job_id];}
   if(b.action==='notes/structure-candidates')return {candidates:plan(b.scan_job_id).candidates,total:2,next_offset:null};
   if(b.action==='vault/pairs')return {sets:[],recent:[]};throw Error('Unexpected synthetic action '+b.action);}};
}
async function install(context,table,blocked){
 table={...require('./product_ui.cjs').convenienceDefaults,...table}; // ux_flow.js reads these on every screen
 await context.route('**/*',async route=>{
  const request=route.request(),url=new URL(request.url());
  if(url.origin!==origin){blocked.push(url.origin);return route.abort('blockedbyclient');}
  const name=url.pathname==='/'?'workspace.html':url.pathname.slice(1);
  if(request.method()==='GET'&&/^[a-zA-Z0-9_.-]+$/.test(name)&&fs.existsSync(path.join(root,name))){
   const type=name.endsWith('.html')?'text/html':name.endsWith('.css')?'text/css':name.endsWith('.js')?'text/javascript':'image/png';
   return route.fulfill({status:200,contentType:type,body:fs.readFileSync(path.join(root,name))});}
  const key=request.method()+' '+url.pathname;
  try{if(!Object.hasOwn(table,key))throw Error('no fixture');const v=typeof table[key]==='function'?await table[key](request.postDataJSON()):table[key];return route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(v)});}
  catch(e){const code=e.code||'FIXTURE_RESPONSE_REQUIRED';if(!e.code)blocked.push(key+' '+(request.postDataJSON()?.action||'')+' '+e.message);return route.fulfill({status:409,contentType:'application/json',body:JSON.stringify({error:code})});}
 });
}
// 4단위 (2026-11-03): key md is the typed-rule group of ② now; its scenarios open ② and read its batch.
const tabButton=tab=>tab==='md'?'mask':tab;
const prefix={convert:'of-convert',md:'of',mask:'of',ai:'ai',links:'of-links'};
const settle=page=>page.waitForTimeout(350);
async function chooseFavorite(page,trigger,folder){await page.locator(trigger).click();await page.locator('#of-favorite-picker').waitFor();await page.waitForFunction(()=>document.querySelectorAll('#of-favorite-picker .of-favorite-pick').length>0);await page.locator(`#of-favorite-picker .of-favorite-pick[data-path="${folder}"]`).click();await settle(page);}
async function typePath(page,tab,folder){
 if(tab==='links'){await page.locator('#of-links-root').fill(folder);await page.locator('#of-links-root').blur();await settle(page);return;}
 if(tab==='convert'){const more=page.locator('#of-convert-path-more');if(!(await more.evaluate(d=>d.open)))await more.locator('summary').click();await page.locator('#of-input-path').fill(folder);await page.locator('#of-analyze').click();await settle(page);return;}
 const key=tab==='ai'?'ai':'of-step',box=page.locator('#'+key+'-path-direct');if(!(await box.evaluate(d=>d.open)))await box.locator('summary').click();await page.locator('#'+key+'-path-input').fill(folder);await page.locator('#'+key+'-path-open').click();await settle(page);
}
async function fix1(page,tab){const fix=page.locator('#'+prefix[tab]+'-step-1-fix');if(await fix.isVisible())await fix.click();await settle(page);}
// Reach a state with a result in folder A.
const ready={
 convert:async page=>{await chooseFavorite(page,'#of-convert-pick',A);await page.waitForFunction(()=>!document.getElementById('of-convert-select-page')?.hidden);await page.locator('#of-convert-select-page').click();await settle(page);},
 md:async page=>{await chooseFavorite(page,'#of-folder',NA);await page.locator('#of-find').fill('2학년 1반');await page.locator('#of-replace').fill('2-1');await page.locator('#of-main-action').click();await page.waitForTimeout(900);},
 mask:async page=>{await chooseFavorite(page,'#of-folder',NA);await page.locator('#of-main-action').click();await page.waitForTimeout(900);},
 ai:async page=>{await chooseFavorite(page,'#ai-folder',NA);await page.waitForFunction(()=>document.querySelectorAll('#ai-content .ai-doc-list input').length>0);await page.locator('#ai-docs-all').click();await settle(page);},
 links:async page=>{await page.locator('#of-links-root').fill(A);await page.locator('#of-links-root').blur();await page.locator('#of-link-plan-preview').click();await page.waitForTimeout(700);},
};
// Step-2 choices a user made before changing the folder; they must survive the change (only results are dropped).
const choose={
 convert:async page=>{await page.locator('#of-convert-settings>summary').click();await page.evaluate(()=>{const n=document.getElementById('of-naming');n.value='date';n.dispatchEvent(new Event('change',{bubbles:true}));});},
 md:async page=>{},
 mask:async page=>{await page.evaluate(()=>{const n=document.getElementById('of-name-style');n.value='first';n.dispatchEvent(new Event('change',{bubbles:true}));});},
 ai:async page=>{await page.evaluate(()=>{const q=document.getElementById('ai-question');q.value='준비물 위주로';q.dispatchEvent(new Event('input',{bubbles:true}));});},
 links:async page=>{await page.evaluate(()=>{const g=document.getElementById('of-links-parent-guide');g.checked=true;});}};
const kept={
 convert:()=>document.getElementById('of-naming').value==='date'&&window.OmniForgeWorkspaceTools.stepCapture('convert').settings.naming==='date',
 md:()=>document.getElementById('of-find').value==='2학년 1반'&&document.getElementById('of-replace').value==='2-1',
 mask:()=>document.getElementById('of-name-style').value==='first'&&[...document.querySelectorAll('input[name=of-mask]:checked')].length>0,
 ai:()=>window.OmniForgeAIWorkspace.snapshot().question==='준비물 위주로',
 links:()=>document.getElementById('of-links-parent-guide').checked===true};
const resetId={convert:'of-tab-reset',md:'of-tab-reset',mask:'of-tab-reset',ai:'ai-tab-reset',links:'of-links-tab-reset'};
const other={convert:B,md:NB,mask:NB,ai:NB,links:B},first={convert:A,md:NA,mask:NA,ai:NA,links:A};
const scenarios={};
for(const tab of ['convert','md','mask','ai','links']){
 if(tab!=='links')scenarios[tab+'-1-path']={tab,act:async page=>{if(tab==='convert'){await page.locator('#of-convert-path-more>summary').click();return;}const key=tab==='ai'?'ai':'of-step';await page.locator('#'+key+'-path-direct>summary').click();await page.locator('#'+key+'-path-input').fill('/synthetic/missing');await page.locator('#'+key+'-path-open').click();await settle(page);},check:async page=>{if(tab!=='convert')assert.match(await page.locator('#'+(tab==='ai'?'ai':'of-step')+'-path-status').textContent(),/폴더가 없거나/,'server rejects a missing folder');}};
 scenarios[tab+'-2-undo']={tab,act:async page=>{await ready[tab](page);await choose[tab](page);await fix1(page,tab);await typePath(page,tab,other[tab]);},check:async page=>{const bar=page.locator('#'+(tab==='md'||tab==='mask'?'of-step':prefix[tab])+'-undo');assert.ok(await bar.isVisible(),'undo offered after the folder change');assert.match(await bar.textContent(),/이전 폴더/);
  assert.equal(await page.evaluate(kept[tab]),true,'step-2 settings kept after the folder change');assert.equal(await page.locator('#'+resetId[tab]).isVisible(),true,'tab reset next to the title');}};
 scenarios[tab+'-3-undone']={tab,act:async page=>{await ready[tab](page);await fix1(page,tab);await typePath(page,tab,other[tab]);await page.locator('#'+(tab==='md'||tab==='mask'?'of-step':prefix[tab])+'-undo-run').click();await page.waitForTimeout(900);},
  check:async page=>{const bar=page.locator('#'+(tab==='md'||tab==='mask'?'of-step':prefix[tab])+'-undo');assert.match(await bar.textContent(),/되살렸어요/,'earlier result re-checked and restored');
   const folder=await page.evaluate(tab=>tab==='ai'?window.OmniForgeAIWorkspace.snapshot().input:tab==='links'?document.getElementById('of-links-root').value:tab==='convert'?window.OmniForgeWorkspaceTools.snapshot().input:window.OmniForgeWorkspaceTools.batchSnapshot(tab==='md'?'mask':tab).input,tab);assert.equal(folder,first[tab],'earlier folder back');}};
 scenarios[tab+'-4-reset']={tab,act:async page=>{await ready[tab](page);if(tab==='md')await page.evaluate(()=>{document.getElementById('of-find').value='학급';document.getElementById('of-rule-add').click();});await page.locator('#of-more').click();await page.locator('#of-screen-reset').click();await settle(page);},
  check:async page=>{assert.match(await page.locator('#of-reset-line').textContent(),/지우는 것/);if(tab==='md')assert.ok(await page.locator('#of-reset-rules').isChecked(),'clearing the old rules is offered and on');}};
 scenarios[tab+'-5-reset-undo']={tab,act:async page=>{await ready[tab](page);await page.locator('#of-more').click();await page.locator('#of-screen-reset').click();await page.locator('#of-reset-confirm').click();await settle(page);},check:async page=>{const bar=page.locator('#'+(tab==='md'||tab==='mask'?'of-step':prefix[tab])+'-undo');assert.match(await bar.textContent(),/초기화 전으로/);}};
}
scenarios['convert-6-ab']={tab:'convert',act:async page=>{await chooseFavorite(page,'#of-convert-pick',A);await page.locator('label:has(#of-convert-ab-missing)').click();await settle(page);},check:async page=>{assert.ok(await page.locator('#of-compare-options').isVisible(),'B folder fields shown for "아직 변환 안 된 것만"');assert.equal(await page.locator('#of-compare-mode').inputValue(),'diff');}};
scenarios['favorites-alias']={tab:'convert',dialog:true,act:async page=>{await page.locator('#of-convert-pick').click();await page.waitForFunction(()=>document.querySelectorAll('#of-favorite-picker .of-favorite-pick').length>0);await page.locator(`#of-favorite-picker [data-favorite-alias="${B}"]`).click();await page.locator('#of-favorite-alias-input').fill('2학기 준비');await settle(page);},check:async page=>{assert.equal(await page.locator('#of-favorite-picker .of-favorite-pick strong').first().textContent(),'3학년 수업 자료','alias shown large');}};

async function inspect(page,tab){return page.evaluate(({tab,prefix})=>{
 const visible=el=>!!el&&el.getClientRects().length>0&&getComputedStyle(el).visibility!=='hidden';
 const r=el=>{const b=el.getBoundingClientRect();return {x:b.left,y:b.top,right:b.right,bottom:b.bottom,w:b.width,h:b.height};};
 const stepsId={convert:'of-convert-steps',md:'of-steps',mask:'of-steps',ai:'ai-steps',links:'of-links-steps'}[tab],steps=document.getElementById(stepsId);
 const strong=[...document.querySelectorAll('button')].filter(b=>visible(b)&&(b.dataset.flowPrimary==='true'||b.dataset.stepPrimary==='true')&&!b.closest('#of-overlay'));
 const boxes=steps?[...steps.children].filter(visible).map(r):[];let overlap=0,minGap=Infinity;
 for(let a=0;a<boxes.length;a++)for(let b=a+1;b<boxes.length;b++){const x=boxes[a],y=boxes[b];if(!(x.right<=y.x||y.right<=x.x||x.bottom<=y.y||y.bottom<=x.y))overlap++;minGap=Math.min(minGap,Math.max(y.x-x.right,x.x-y.right,y.y-x.bottom,x.y-y.bottom));}
 let outside=0;for(const card of steps?.querySelectorAll(':scope>.of-step-card,:scope>.of-step-undo')||[])if(visible(card)){const cb=r(card);for(const el of card.querySelectorAll('button,input,select,textarea,label,p,strong,small'))if(visible(el)){const b=r(el);if(b.w&&(b.x<cb.x-0.5||b.right>cb.right+0.5))outside++;}}
 const header=document.querySelector('.of-top'),hb=r(header),undo=steps?.querySelector(':scope>.of-step-undo');
 const side=tab==='ai'?document.querySelector('#of-ai-review .ai-work>aside'):tab==='links'?document.getElementById('of-links-options'):document.querySelector('#of-panel>.of-side');
 const sideBox=side&&visible(side)?r(side):null,dialog=document.getElementById('of-overlay'),pickerBox=document.getElementById('of-favorite-picker');
 let dialogInner=null;for(const d of [dialog&&!dialog.hidden?dialog.querySelector('section'):null,pickerBox].filter(visible)){const b=r(d);dialogInner={top:Math.round(b.y),left:Math.round(b.x),right:Math.round(innerWidth-b.right),bottom:Math.round(innerHeight-b.bottom)};}
 return {strong:strong.map(b=>b.id||b.textContent.trim()),overlap,minGap:minGap===Infinity?null:Math.round(minGap*10)/10,outside,headerToSide:sideBox?Math.round(sideBox.y-hb.bottom):null,left:sideBox?Math.round(sideBox.x):null,
  undoInset:undo&&visible(undo)&&sideBox?Math.round(Math.min(r(undo).x-sideBox.x,sideBox.right-r(undo).right)):null,undoText:undo&&visible(undo)?undo.textContent:'',dialog:dialogInner,bodyScroll:document.body.scrollWidth,viewport:innerWidth};},{tab,prefix});}
(async()=>{
 fs.mkdirSync(evidence,{recursive:true});
 const widths=(process.env.OMNIFORGE_CAPTURE_WIDTHS||'1400,1055').split(',').map(Number),themes=(process.env.OMNIFORGE_CAPTURE_THEMES||'light,dark').split(','),only=process.env.OMNIFORGE_CAPTURE_ONLY||'';
 const browser=await chromium.launch({headless:true,...(process.env.OMNIFORGE_FIXTURE_CHROMIUM?{executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM}:{})});
 const report={scope:'product HTML/CSS/JS in headless Chromium with synthetic APIs; not the installed WKWebView, real files or a real AI call',root,shots:[],failures:[]};
 try{
  for(const theme of themes)for(const width of widths)for(const [name,s] of Object.entries(scenarios)){
   if(only&&!name.startsWith(only))continue;
   const context=await browser.newContext({viewport:{width,height:900},serviceWorkers:'block',colorScheme:theme}),blocked=[],errors=[];
   await context.addInitScript(mode=>{try{localStorage.setItem('omniforge-theme',mode);}catch(_){}window.omniforgeNative={chooseFolder:async id=>({path:id==='ai-input-root'?'/synthetic/변환 결과/노트':'/synthetic/수업 자료'})};},theme);
   await install(context,responses({...s,theme}),blocked);const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
   await page.goto(origin+'/');await page.waitForFunction(()=>window.OmniForgeWorkspaceTools?.snapshot().connected);await page.locator('#of-tab-'+tabButton(s.tab)).click();await page.waitForTimeout(500);
   try{if(s.act)await s.act(page);}catch(e){errors.push('act: '+e.message.split('\n')[0]);}
   await page.waitForTimeout(250);const file=path.join(evidence,`${name}-${width}-${theme}.png`);await page.screenshot({path:file});
   const seen=await inspect(page,s.tab);const entry={name,width,theme,file,blocked,errors,...seen};report.shots.push(entry);
   try{
    assert.deepEqual(errors,[]);assert.deepEqual(blocked,[]);assert.ok(seen.bodyScroll<=width+1,'no horizontal page scroll');
    assert.equal(seen.overlap,0,'boxes overlap');assert.ok(seen.minGap===null||seen.minGap>=12,'gap between boxes '+seen.minGap);assert.equal(seen.outside,0,'element sticks out of its card');
    if(seen.headerToSide!==null)assert.ok(seen.headerToSide>=12,'space under the header '+seen.headerToSide);
    if(seen.undoInset!==null)assert.ok(seen.undoInset>=12,'undo note inset '+seen.undoInset);
    if(seen.dialog)for(const [k,v] of Object.entries(seen.dialog))assert.ok(v>=12,'dialog '+k+' margin '+v);
    assert.ok(seen.strong.length<=1,'at most one strong button: '+seen.strong);
    if(s.check)await s.check(page);
   }catch(e){report.failures.push(`${name}-${width}-${theme}: ${e.message.split('\n')[0]}`);}
   await context.close();
  }
 }finally{await browser.close();fs.writeFileSync(path.join(evidence,'COMMON-TOOLS-UI.json'),JSON.stringify(report,null,1));}
 console.log(JSON.stringify({shots:report.shots.length,failures:report.failures},null,1));
 if(report.failures.length)process.exit(1);
})().catch(e=>{console.error(e);process.exit(1);});
