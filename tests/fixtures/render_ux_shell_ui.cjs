/* Offline capture and checks of the screen-wide helpers (ux_shell.js, 2026-10-21) in all five tabs: text size
 * small/normal/large × day/night (layout: no overlap, no touching the header, ≥12px gaps, the app fits the window),
 * the first-use guide, shortcuts (⌘Enter never presses a hard-to-undo button, ⌘Z undoes a folder change but not
 * while typing, Esc closes), fix buttons next to errors (no write request), and folder/file drop in every tab.
 * Product HTML/CSS/JS in headless Chromium with synthetic intercepted APIs (the data, routes and step helpers are
 * copied from render_common_tools_ui.cjs); no server, real folders, file writes, AI call or installed app.
 * Usage: NODE_PATH=<playwright modules> node render_ux_shell_ui.cjs <evidence-dir> [web_static-root]
 * Env: OMNIFORGE_CAPTURE_WIDTHS=1400,1055 OMNIFORGE_CAPTURE_THEMES=light,dark OMNIFORGE_CAPTURE_ONLY=<name prefix,...> */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const evidence=path.resolve(process.argv[2]||'.local-runs/ux-shell-ui/run-001');
const root=path.resolve(process.argv[3]||path.join(__dirname,'../../src/omniforge/web_static'));
const origin='http://omniforge-fixture.invalid';
// ---- copied from render_common_tools_ui.cjs: synthetic folders, APIs, route adapter and step helpers ----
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
  'POST /api/vault-sync/recent':{last_job:null},'POST /api/markdown-batch/rules-list':{items:[],total:0},'POST /api/markdown-batch/view-load':{view:null},'POST /api/markdown-batch/view-save':{saved:true},'POST /api/markdown-batch/jobs':{items:[],has_more:false},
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
// ---- end of copy ----
const TABS=['convert','mask','ai','links'],SIZES=['small','normal','large'];
// 2단위 (2026-11-03): 문서 변환 is the folded 고급 area inside ① (the app opens on ①), so it opens through ① and not a tab button.
const openTab=async(page,tab)=>{if(tab!=='convert'){await page.locator('#of-tab-'+tabButton(tab)).click();return;}if(!await page.locator('#of-tab-convert').isVisible())await page.locator('#of-tab-vault').click();if((await page.locator('#of-tab-convert').getAttribute('aria-expanded'))!=='true')await page.locator('#of-tab-convert').click();};
// Requests that write files or send content out. Shortcuts, fix buttons and drops must never cause one.
const WRITES=/\/(apply|commit|send|save|restore|rollback|delete|rename)(\/|$)|rules-save|structure-apply|notes\/(apply|commit|restore|rollback)|ai-document\/(send|save)/;
function table(s){
 const base=responses(s),t={...base};
 // Read-only convenience polls (ux_flow.js) answer "nothing to show" here.
 Object.assign(t,{'POST /api/convenience/jobs/resume-summary':{tabs:{},unavailable_sources:[],read_only:true},'POST /api/convenience/notify/settings':{enabled:true,min_seconds:30,watcher_active:true,watcher_error:null},
  'POST /api/convenience/notify/recent':{items:[]},'POST /api/convenience/jobs/active':{items:[],read_only:true},'POST /api/convenience/jobs/search':{items:[],total:0,offset:0,limit:50,has_more:false,unavailable_sources:[],read_only:true}});
 t['GET /api/ui/appearance']={mode:s.theme,...(s.size&&s.size!=='normal'?{text_size:s.size}:{})};
 t['POST /api/ui/appearance']=b=>({mode:b.mode||s.theme,text_size:b.text_size||s.size||'normal'});
 // The app's settings file remembers seen guides across launches (its web view keeps no browser storage).
 if(s.serverGuides){t['GET /api/ui/appearance']=()=>({mode:s.theme,guides_seen:[...s.serverGuides]});t['POST /api/ui/appearance']=b=>{for(const g of b.guides_seen||[])if(!s.serverGuides.includes(g))s.serverGuides.push(g);return {mode:s.theme,guides_seen:[...s.serverGuides]};};}
 const tools=base['POST /api/workspace/tools'];
 // A path with a file extension is a file: the server's folder check refuses it.
 t['POST /api/workspace/tools']=b=>{if(b.action==='folders/validate'&&/\.[a-z0-9]{1,5}$/i.test(b.path))throw Object.assign(Error('file'),{code:'INVALID_DIRECTORY_PATH'});return tools(b);};
 for(const [key,code] of Object.entries(s.failOnce||{})){const real=t[key];let failed=false;t[key]=b=>{if(!failed&&(!s.failWhen||s.failWhen(b))){failed=true;throw Object.assign(Error('injected'),{code});}return typeof real==='function'?real(b):real;};}
 return t;
}
async function inspect(page,tab){return page.evaluate(({tab})=>{
 const visible=el=>!!el&&el.getClientRects().length>0&&getComputedStyle(el).visibility!=='hidden';
 const r=el=>{const b=el.getBoundingClientRect();return {x:b.left,y:b.top,right:b.right,bottom:b.bottom,w:b.width,h:b.height};};
 const stepsId={convert:'of-convert-steps',md:'of-steps',mask:'of-steps',ai:'ai-steps',links:'of-links-steps'}[tab],steps=document.getElementById(stepsId);
 const strong=[...document.querySelectorAll('button')].filter(b=>visible(b)&&(b.dataset.flowPrimary==='true'||b.dataset.stepPrimary==='true')&&!b.closest('#of-overlay,#of-guide'));
 const boxes=steps?[...steps.children].filter(visible).map(r):[];let overlap=0,minGap=Infinity;
 for(let a=0;a<boxes.length;a++)for(let b=a+1;b<boxes.length;b++){const x=boxes[a],y=boxes[b];if(!(x.right<=y.x||y.right<=x.x||x.bottom<=y.y||y.bottom<=x.y))overlap++;minGap=Math.min(minGap,Math.max(y.x-x.right,x.x-y.right,y.y-x.bottom,x.y-y.bottom));}
 let outside=0;for(const card of steps?.querySelectorAll(':scope>.of-step-card,:scope>.of-step-undo')||[])if(visible(card)){const cb=r(card);for(const el of card.querySelectorAll('button,input,select,textarea,label,p,strong,small'))if(visible(el)){const b=r(el);if(b.w&&(b.x<cb.x-0.5||b.right>cb.right+0.5))outside++;}}
 const header=document.querySelector('.of-top'),hb=r(header);
 const side=tab==='ai'?document.querySelector('#of-ai-review .ai-work>aside'):tab==='links'?document.getElementById('of-links-options'):document.querySelector('#of-panel>.of-side');
 const sideBox=side&&visible(side)?r(side):null,app=r(document.getElementById('of-draft'));
 let dialog=null;for(const d of [document.querySelector('#of-overlay:not([hidden])>section'),document.getElementById('of-favorite-picker'),document.querySelector('#of-guide:not([hidden])>section'),document.querySelector('#of-more-menu:not([hidden])')].filter(visible)){const b=r(d);dialog={top:Math.round(b.y),left:Math.round(b.x),right:Math.round(innerWidth-b.right),bottom:Math.round(innerHeight-b.bottom)};}
 const fix=[...document.querySelectorAll('.of-fix-action')].filter(visible).map(b=>b.textContent);
 return {strong:strong.map(b=>b.id||b.textContent.trim()),overlap,minGap:minGap===Infinity?null:Math.round(minGap*10)/10,outside,headerToSide:sideBox?Math.round((sideBox.y-hb.bottom)*10)/10:null,
  app:{bottom:Math.round(app.bottom),right:Math.round(app.right)},dialog,fix,toast:document.getElementById('of-ux-toast')?.hidden?'':document.getElementById('of-ux-toast')?.textContent||'',
  size:document.documentElement.dataset.textSize,zoom:getComputedStyle(document.getElementById('of-draft')).zoom,bodyScroll:document.documentElement.scrollWidth,viewport:{w:innerWidth,h:innerHeight}};},{tab});}
const key=(page,combo)=>page.keyboard.press(combo);
const blur=page=>page.evaluate(()=>document.activeElement?.blur?.());
const snap=(page,tab)=>page.evaluate(tab=>tab==='ai'?window.OmniForgeAIWorkspace.snapshot().input:tab==='links'?document.getElementById('of-links-root').value:tab==='convert'?window.OmniForgeWorkspaceTools.snapshot().input:window.OmniForgeWorkspaceTools.batchSnapshot(tab==='md'?'mask':tab).input,tab);
const scenarios={};
// 7. Text size: every tab in a working state, three sizes.
for(const tab of TABS)for(const size of SIZES)scenarios[`size-${tab}-${size}`]={tab,size,act:async page=>{await ready[tab](page);},check:async(page,seen)=>{assert.equal(seen.size,size);}};
for(const size of SIZES)scenarios[`size-menu-${size}`]={tab:'mask',size,act:async page=>{await page.locator('#of-more').click();await settle(page);},check:async(page,seen)=>{assert.ok(await page.locator('#of-text-sizes').isVisible(),'text size in 더보기');assert.equal(await page.locator('#of-text-size-'+size).getAttribute('aria-pressed'),'true');assert.ok(await page.locator('#of-more-help').isVisible(),'help section in 더보기');}};
scenarios['size-choose-large']={tab:'mask',act:async page=>{await page.locator('#of-more').click();await page.locator('#of-text-size-large').click();await settle(page);},check:async(page,seen,log)=>{assert.equal(seen.size,'large');assert.ok(log.some(x=>x.key==='POST /api/ui/appearance'&&x.body?.text_size==='large'),'saved with the day/night setting');assert.equal(await page.evaluate(()=>localStorage.getItem('omniforge-text-size')),'large');assert.match(await page.locator('#of-text-size-status').textContent(),/저장됨/);}};
// Large text: a long dialog and the folder picker still end inside the window (100dvh limits divided by the zoom).
scenarios['size-dialog-large']={tab:'mask',size:'large',act:async page=>{await page.evaluate(()=>{const body=document.createElement('div');for(let i=0;i<80;i++){const p=document.createElement('p');p.textContent='긴 안내 문단 '+i;body.append(p);}window.OmniForgeWorkspaceTools.openDialog('긴 대화상자',body);});await settle(page);},check:async(page,seen)=>{assert.ok(seen.dialog,'dialog measured');}};
scenarios['size-picker-large']={tab:'mask',size:'large',act:async page=>{await page.locator('#of-folder').click();await page.locator('#of-favorite-picker').waitFor();await settle(page);},check:async(page,seen)=>{assert.ok(seen.dialog,'picker measured');}};
// 9. First-use guide.
for(const tab of TABS)scenarios[`guide-${tab}`]={tab,size:'large',guide:true,act:async page=>{await page.locator('#of-guide').waitFor();},check:async page=>{assert.ok(await page.locator('#of-guide').isVisible(),'guide shown on first open');assert.match(await page.locator('#of-guide-count').textContent(),/1 \/ 3/);
 for(const n of [2,3]){await page.locator('#of-guide-next').click();assert.match(await page.locator('#of-guide-count').textContent(),new RegExp(n+' / 3'));}assert.equal(await page.locator('#of-guide-next').textContent(),'시작하기');await page.locator('#of-guide-next').click();assert.equal(await page.locator('#of-guide').isVisible(),false);}};
scenarios['guide-never']={tab:'mask',guide:true,act:async page=>{await page.locator('#of-guide').waitFor();await page.locator('#of-guide-never').click();await page.reload();await page.waitForFunction(()=>window.OmniForgeWorkspaceTools?.snapshot().connected);await page.locator('#of-tab-mask').click();await page.waitForTimeout(700);},
 check:async page=>{assert.equal(await page.locator('#of-guide').isVisible(),false,'not shown again after 다시 보지 않기');await page.locator('#of-more').click();await page.locator('#of-guide-again').click();assert.ok(await page.locator('#of-guide').isVisible(),'shown again from 더보기');await key(page,'Escape');assert.equal(await page.locator('#of-guide').isVisible(),false,'Esc closes the guide');}};
// A dialog the work opens (save confirmation after [이어하기]) comes before a guide that opened by itself; the guide
// is not counted as seen. A guide opened from 더보기 stays.
scenarios['guide-yields']={tab:'mask',guide:true,serverGuides:[],act:async page=>{await page.locator('#of-guide').waitFor();await page.evaluate(()=>document.dispatchEvent(new CustomEvent('omniforge:information-dialog',{detail:{title:'볼트에 저장',message:'합성 확인창'}})));await page.waitForTimeout(200);},
 check:async(page,seen,log)=>{assert.equal(await page.locator('#of-guide').isVisible(),false,'auto guide steps aside for the work dialog');assert.equal(await page.evaluate(()=>!!document.activeElement?.closest('#of-overlay')),true,'focus stays in the work dialog');await page.locator('#of-close').click();assert.ok(!log.some(x=>x.key==='POST /api/ui/appearance'&&(x.body?.guides_seen||[]).includes('mask')),'not counted as seen');
  await page.evaluate(()=>{document.getElementById('of-overlay').hidden=true;});await page.locator('#of-more').click();await page.locator('#of-guide-again').click();await page.evaluate(()=>{document.getElementById('of-overlay').hidden=false;});await page.waitForTimeout(200);
  assert.ok(await page.locator('#of-guide').isVisible(),'a guide the user opened stays');await page.evaluate(()=>{document.getElementById('of-overlay').hidden=true;});await page.locator('#of-guide-close').click();}};
// A guide closed with 닫기 or 시작하기 does not open again by itself after the app restarts (fresh browser storage).
scenarios['guide-remembered']={tab:'mask',guide:true,serverGuides:[],act:async page=>{await page.locator('#of-guide').waitFor();await page.locator('#of-guide-close').click();await page.waitForTimeout(300);
  await page.evaluate(()=>{for(const k of Object.keys(localStorage))if(k!=='omniforge-guide-auto'&&k!=='omniforge-theme')localStorage.removeItem(k);});await page.reload();await page.waitForFunction(()=>window.OmniForgeWorkspaceTools?.snapshot().connected);await page.waitForTimeout(600);await page.locator('#of-tab-mask').click();await page.waitForTimeout(700);},
 check:async(page,seen,log)=>{assert.ok(log.some(x=>x.key==='POST /api/ui/appearance'&&(x.body?.guides_seen||[]).includes('mask')),'closing saves the seen guide');assert.equal(await page.locator('#of-guide').isVisible(),false,'not shown again after a restart');
  await page.locator('#of-more').click();await page.locator('#of-guide-again').click();assert.ok(await page.locator('#of-guide').isVisible(),'still available from 더보기');}};
// 8. Shortcuts.
scenarios['keys-help']={tab:'mask',act:async page=>{await page.locator('#of-more').click();await page.locator('#of-shortcut-help').click();await settle(page);},check:async page=>{assert.match(await page.locator('#of-dialog-title').textContent(),/단축키 안내/);assert.match(await page.locator('#of-dialog-body').textContent(),/⌘ Enter.*⌘ Z.*Esc/s);}};
scenarios['keys-enter-folder']={tab:'mask',act:async page=>{await blur(page);await key(page,'Meta+Enter');await settle(page);},check:async page=>{assert.ok(await page.locator('#of-favorite-picker').isVisible(),'⌘Enter on step 1 opens the folder choice');}};
scenarios['keys-enter-preview']={tab:'mask',act:async page=>{await chooseFavorite(page,'#of-folder',NA);await key(page,'Meta+Enter');await page.waitForTimeout(400);await key(page,'Meta+Enter');await page.waitForTimeout(900);},check:async(page,seen,log)=>{assert.ok(log.some(x=>x.key==='POST /api/markdown-batch/preview'),'⌘Enter made the preview (safe, reads only)');}};
for(const tab of ['md','mask'])scenarios[`keys-enter-apply-${tab}`]={tab,act:async page=>{await ready[tab](page);for(let i=0;i<3;i++){await blur(page);await key(page,'Meta+Enter');await page.waitForTimeout(350);}
  for(const box of await page.locator('#of-steps input[type=checkbox]:visible').all())if(!(await box.isChecked()))await box.check().catch(()=>{});await blur(page);await key(page,'Meta+Enter');await page.waitForTimeout(400);},
 check:async(page,seen,log)=>{const label=await page.evaluate(()=>[...document.querySelectorAll('[data-step-primary=true]')].find(b=>b.getClientRects().length)?.textContent||'');assert.match(label,/원본|사본|저장/,'reached the apply step: '+label);
  assert.ok(!log.some(x=>WRITES.test(x.key)),'no write request from ⌘Enter: '+log.filter(x=>WRITES.test(x.key)).map(x=>x.key));assert.match(seen.toast,/직접 눌러|아직 누를 수 없어요/,'explains why the shortcut did not press it');}};
scenarios['keys-undo']={tab:'md',act:async page=>{await ready.md(page);await fix1(page,'md');await typePath(page,'md',NB);await page.locator('#of-find').click();await key(page,'Meta+z');await settle(page);
  if(!(await page.evaluate(()=>!!window.OmniForgeStepCommon.entry('mask'))))throw Error('⌘Z while typing undid the step');await blur(page);await key(page,'Meta+z');await page.waitForTimeout(900);},
 check:async page=>{assert.match(await page.locator('#of-step-undo').textContent(),/되살렸어요/);assert.equal(await snap(page,'md'),NA,'earlier folder back');}};
scenarios['keys-undo-nothing']={tab:'convert',act:async page=>{await blur(page);await key(page,'Meta+z');await settle(page);},check:async(page,seen)=>{assert.match(seen.toast,/되돌릴 단계 변경이 없어요/);}};
// 10. Fix buttons next to errors.
const noWrites=log=>assert.ok(!log.some(x=>WRITES.test(x.key)),'no write request: '+log.filter(x=>WRITES.test(x.key)).map(x=>x.key));
scenarios['fix-preview-md']={tab:'md',failOnce:{'POST /api/markdown-batch/preview':'MD_BATCH_SOURCE_CHANGED'},act:async page=>{await chooseFavorite(page,'#of-folder',NA);await page.locator('#of-find').fill('2학년 1반');await page.locator('#of-replace').fill('2-1');await page.locator('#of-main-action').click();await page.waitForTimeout(900);},
 check:async(page,seen,log)=>{assert.ok(seen.fix.includes('미리보기 다시 만들기'),'fix button shown: '+seen.fix);const before=log.filter(x=>x.key==='POST /api/markdown-batch/preview').length;await page.locator('.of-fix-action[data-fix=preview]').first().click();await page.waitForTimeout(900);
  assert.equal(log.filter(x=>x.key==='POST /api/markdown-batch/preview').length,before+1,'preview made again');noWrites(log);assert.equal(await page.locator('.of-fix-action:visible').count(),0,'fix button gone with the error');}};
scenarios['fix-folder-md']={tab:'md',failOnce:{'POST /api/markdown-batch/open':'INPUT_DIRECTORY_NOT_FOUND'},act:async page=>{await chooseFavorite(page,'#of-folder',B);await page.locator('#of-find').fill('2학년 1반');await page.locator('#of-main-action').click();await page.waitForTimeout(800);},
 check:async(page,seen,log)=>{assert.ok(seen.fix.includes('폴더 다시 고르기'),'fix button shown: '+seen.fix);await page.locator('.of-fix-action[data-fix=folder]').first().click();await settle(page);assert.ok(await page.locator('#of-favorite-picker').isVisible(),'folder choice opened');noWrites(log);}};
scenarios['fix-ai-connect']={tab:'ai',failOnce:{'POST /api/ai-document/open':'AI_DOCUMENT_LOGIN_REQUIRED'},act:async page=>{await chooseFavorite(page,'#ai-folder',NA);await page.waitForTimeout(600);},
 check:async(page,seen,log)=>{assert.ok(seen.fix.includes('AI 연결 열기'),'fix button shown: '+seen.fix);await page.locator('.of-fix-action[data-fix=ai]').first().click();await settle(page);assert.ok(await page.locator('#of-overlay').isVisible(),'AI connection dialog opened');noWrites(log);}};
// 12. Drop in every tab: a folder path, and a file that asks before using its folder.
const dropText=(page,text,type='text/uri-list')=>page.evaluate(({text,type})=>{const dt=new DataTransfer();dt.setData(type,text);const target=document.querySelector('#of-draft .of-result,#of-draft #of-ai-review .ai-results,#of-draft #of-links-panel')||document.getElementById('of-draft');for(const name of ['dragover','drop'])(document.querySelector('[role=tabpanel]:not([hidden])')||target).dispatchEvent(new DragEvent(name,{bubbles:true,cancelable:true,dataTransfer:dt}));},{text,type});
for(const tab of TABS){
 const target=tab==='convert'||tab==='links'?B:NB,file=(tab==='convert'||tab==='links'?A:NA)+'/계획.md',parent=tab==='convert'||tab==='links'?A:NA;
 scenarios[`drop-folder-${tab}`]={tab,act:async page=>{await dropText(page,'file://'+encodeURI(target));await page.waitForTimeout(900);},check:async page=>{assert.equal(await snap(page,tab),target,'dropped folder chosen');}};
 scenarios[`drop-file-${tab}`]={tab,dialogShot:true,act:async page=>{await dropText(page,file,'text/plain');await page.waitForTimeout(500);},check:async page=>{assert.match(await page.locator('#of-dialog-title').textContent(),/이 파일이 든 폴더를 쓸까요/);await page.locator('#of-drop-use-folder').click();await page.waitForTimeout(900);assert.equal(await snap(page,tab),parent,'file’s folder chosen after asking');}};
 scenarios[`drop-native-file-${tab}`]={tab,act:async page=>{const ok=await page.evaluate(p=>window.omniforgeNativeFolderDropped(p,'계획.md'),parent);if(ok!==true)throw Error('native drop not accepted');await settle(page);},
  check:async page=>{const s=await page.evaluate(()=>window.omniforgeFolderDropState?.());assert.equal(s?.tab,tab,'drop state names this tab');assert.match(await page.locator('#of-dialog-body').textContent(),/계획\.md/);await page.locator('#of-drop-cancel').click();await settle(page);assert.notEqual(await snap(page,tab),parent,'cancel keeps the folder');}};
}

(async()=>{
 fs.mkdirSync(evidence,{recursive:true});
 const widths=(process.env.OMNIFORGE_CAPTURE_WIDTHS||'1400,1055').split(',').map(Number),themes=(process.env.OMNIFORGE_CAPTURE_THEMES||'light,dark').split(','),only=(process.env.OMNIFORGE_CAPTURE_ONLY||'').split(',').filter(Boolean);
 const browser=await chromium.launch({headless:true,...(process.env.OMNIFORGE_FIXTURE_CHROMIUM?{executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM}:{})});
 const report={scope:'product HTML/CSS/JS in headless Chromium with synthetic APIs; not the installed WKWebView, real files, native drag or a real AI call',root,shots:[],failures:[]};
 try{
  for(const theme of themes)for(const width of widths)for(const [name,s] of Object.entries(scenarios)){
   if(only.length&&!only.some(p=>name.startsWith(p)))continue;
   // Behaviour scenarios run once (first theme, first width); the size matrix runs in every theme and width.
   if(!name.startsWith('size-')&&!name.startsWith('guide-')&&(theme!==themes[0]||width!==widths[0]))continue;
   const context=await browser.newContext({viewport:{width,height:900},serviceWorkers:'block',colorScheme:theme}),blocked=[],errors=[],log=[];
   await context.addInitScript(({mode,size,guide})=>{try{localStorage.setItem('omniforge-theme',mode);if(size)localStorage.setItem('omniforge-text-size',size);if(guide)localStorage.setItem('omniforge-guide-auto','on');}catch(_){}window.omniforgeNative={chooseFolder:async id=>({path:id==='ai-input-root'?'/synthetic/변환 결과/노트':'/synthetic/수업 자료'})};},{mode:theme,size:s.size||'',guide:!!s.guide});
   await install(context,table({...s,theme,...(s.serverGuides?{serverGuides:[...s.serverGuides]}:{})}),blocked);const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
   page.on('request',request=>{const url=new URL(request.url());if(url.origin!==origin||request.method()==='GET'&&!url.pathname.startsWith('/api/'))return;let body=null;try{body=request.postDataJSON();}catch(_){}log.push({key:request.method()+' '+url.pathname+(body?.action?'/'+body.action:''),body});});
   await page.goto(origin+'/');await page.waitForFunction(()=>window.OmniForgeWorkspaceTools?.snapshot().connected);
   if(!s.guide)await openTab(page,s.tab);else{await page.waitForTimeout(600);if(await page.locator('#of-guide').isVisible())await page.locator('#of-guide-close').click();await openTab(page,s.tab);}
   await page.waitForTimeout(s.guide?700:500);
   try{if(s.act)await s.act(page);}catch(e){errors.push('act: '+e.message.split('\n')[0]);}
   await page.waitForTimeout(250);const file=path.join(evidence,`${name}-${width}-${theme}.png`);await page.screenshot({path:file});
   const seen=await inspect(page,s.tab);const entry={name,width,theme,file,blocked:blocked.filter(b=>!Object.keys(s.failOnce||{}).some(k=>b.startsWith(k))),errors,...seen};report.shots.push(entry);
   try{
    assert.deepEqual(errors,[]);assert.deepEqual(entry.blocked,[]);assert.ok(seen.bodyScroll<=width+1,'no horizontal page scroll');
    assert.ok(seen.app.bottom<=seen.viewport.h+1&&seen.app.right<=seen.viewport.w+1,'app fits the window '+JSON.stringify(seen.app));
    assert.equal(seen.overlap,0,'boxes overlap');assert.ok(seen.minGap===null||seen.minGap>=12,'gap between boxes '+seen.minGap);assert.equal(seen.outside,0,'element sticks out of its card');
    if(seen.headerToSide!==null)assert.ok(seen.headerToSide>=12,'space under the header '+seen.headerToSide);
    if(seen.dialog)for(const [k,v] of Object.entries(seen.dialog))assert.ok(v>=12,'dialog '+k+' margin '+v);
    assert.ok(seen.strong.length<=1,'at most one strong button: '+seen.strong);
    if(s.check)await s.check(page,seen,log);
   }catch(e){report.failures.push(`${name}-${width}-${theme}: ${e.message.split('\n')[0]}`);}
   await context.close();
  }
 }finally{await browser.close();fs.writeFileSync(path.join(evidence,'UX-SHELL-UI.json'),JSON.stringify(report,null,1));}
 console.log(JSON.stringify({shots:report.shots.length,failures:report.failures},null,1));
 if(report.failures.length)process.exit(1);
})().catch(e=>{console.error(e);process.exit(1);});
