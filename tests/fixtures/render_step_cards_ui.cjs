/* Offline capture and checks of the step-card layout (approved test view A) in the MD and privacy tabs.
 * Product HTML/CSS/JS in headless Chromium with synthetic intercepted APIs; no server, real folders or installed app.
 * Usage: NODE_PATH=<playwright modules> node render_step_cards_ui.cjs <evidence-dir> [web_static-root]
 * Env: OMNIFORGE_CAPTURE_WIDTHS=1400,1055 OMNIFORGE_CAPTURE_THEMES=light,dark */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const contrast=process.env.OMNIFORGE_CONTRAST?require('./contrast_audit.cjs'):null;
const evidence=path.resolve(process.argv[2]||'.local-runs/step-cards-ui/run-001');
const root=path.resolve(process.argv[3]||path.join(__dirname,'../../src/omniforge/web_static'));
const origin='http://omniforge-fixture.invalid',scope='5'.repeat(32),jobId='6'.repeat(32),preview='7'.repeat(32);
const samples={mask:[['상담/홍길동 상담 001.md','홍길동 학생과 면담','홍*동'],['상담/홍길동 상담 009.md','보호자 홍길동 연락','홍*동'],['수업/수업계획.md','담당 김철수 선생님','김*수'],['생활/면담 기록 12.md','이영희 제출','이*희']],
 md:[['수업/1학기/주간계획.md','2학년 1반 수업','2-1'],['수업/1학기/평가.md','대상: 2학년 1반','2-1'],['생활/학급 공지.md','2학년 1반 공지','2-1']]};
const batchJob=tab=>({id:jobId,scope,state:'preview_ready',fingerprint:'f'.repeat(64),included_matches:samples[tab].length,excluded_matches:0,total_matches:samples[tab].length,matches:samples[tab].length,changed_documents:samples[tab].length,checked_documents:613,total_documents:613,selected_documents:613,documents_total:613,counts_complete:true,preview_editable:true,resume_allowed:false,worker_active:false,cancel_pending:false,save_mode:'legacy',suffix:''});
const matches=tab=>samples[tab].map(([name,before,replacement],i)=>({id:String(i+1).repeat(32),name,line:i+1,operation:tab==='mask'?'mask':'replace',pattern_kind:'name',before,replacement,snippet_match_offset:before.indexOf(tab==='mask'?before.match(/[가-힣]{3}/)[0]:'2학년 1반'),snippet_match_length:tab==='mask'?3:6}));
const noteJob=(tab,extra)=>({preview_id:preview,batch_job_id:jobId,batch_kind:tab,state:'running',phase:'staging',processed:412,total:613,completed_files:412,total_files:613,worker_active:true,cancel_allowed:true,resume_allowed:false,cancel_pending:false,result:null,error:'',input_root:'/synthetic/변환 결과/노트',save_mode:'replace',options:{include_body:true,include_filenames:tab==='mask',include_folders:tab==='mask',create_backup:true},output_root:'',...extra});
const record={preview_id:preview,state:'recovery_needed',source_root:'/synthetic/변환 결과/노트',backup_root:'/synthetic/백업/'+preview+'/original',create_backup:true,can_finish:true,can_rollback:true};
// apply: what notes/start-apply does — 'done', 'running' (stays running), 'changed' (source changed error).
const scenarios={
 'mask-1-idle':{tab:'mask'},
 'mask-2-folder':{tab:'mask',act:pick},
 'mask-2-advanced':{tab:'mask',act:async page=>{await pick(page);for(const kind of ['account','school','secret'])await page.locator('input[name=of-mask][value='+kind+']').check();await page.locator('#of-protect').uncheck();}},
 'mask-3-ready':{tab:'mask',act:previewed},
 'mask-3-confirmed':{tab:'mask',act:async page=>{await previewed(page);await page.locator('#of-mask-step-confirm').check();}},
 'mask-3-running':{tab:'mask',apply:'running',act:applied},
 'mask-3-done':{tab:'mask',apply:'done',act:applied},
 'mask-3-error':{tab:'mask',apply:'changed',act:applied},
 'mask-3-stopped':{tab:'mask',jobs:[noteJob('mask',{state:'interrupted',phase:'committing',processed:613,completed_files:613,worker_active:false,cancel_allowed:false,resume_allowed:true,error:'NOTE_OPERATIONS_IO_ERROR'})],records:[record]},
 'mask-more-menu':{tab:'mask',act:async page=>{await page.locator('#of-more').click();}},
 // 4단위 (2026-11-03): the former MD tab is the typed-rule group of ②; these scenarios open ② and type a rule (the replace
 // samples). 찾기만 sits in the folded 고급 of that group, and the apply step is ②'s single confirmation.
 'md-1-idle':{tab:'md'},
 'md-2-folder':{tab:'md',act:pick},
 'md-3-ready':{tab:'md',act:previewed},
 'md-3-confirmed':{tab:'md',act:async page=>{await previewed(page);await page.locator('#of-mask-step-confirm').check();}},
 'md-3-stopped':{tab:'md',jobs:[noteJob('mask',{state:'interrupted',phase:'committing',processed:613,completed_files:613,worker_active:false,cancel_allowed:false,resume_allowed:true,error:'NOTE_OPERATIONS_IO_ERROR'})],records:[record]},
 'md-2-find':{tab:'md',act:async page=>{await pick(page);await page.locator('#of-custom-advanced>summary').click();await page.locator('#of-find-only').check();}},
};
async function pick(page){await page.locator('#of-folder').click();await page.locator('#of-favorite-browse').click();await page.waitForTimeout(250);}
async function previewed(page){await pick(page);if(await page.locator('#of-find').isVisible()){await page.locator('#of-find').fill('2학년 1반');await page.locator('#of-replace').fill('2-1');}await page.locator('#of-main-action').click({timeout:4000});await page.waitForTimeout(700);}
async function applied(page){await previewed(page);await page.locator('#of-mask-step-confirm').check();await page.locator('#of-mask-name-plan-apply').click();await page.waitForTimeout(700);}
function responses(tab,s){
 const job=batchJob(tab);let started=null;
 return {'GET /api/session':{token:'synthetic-token'},'GET /api/ui/appearance':{mode:s.theme},'POST /api/ui/appearance':b=>({mode:b.mode}),'GET /api/library-queues':{items:[]},
  'POST /api/vault-sync/recent':{last_job:null},'POST /api/markdown-batch/rules-list':{items:[],total:0},'POST /api/markdown-batch/jobs':{items:[],has_more:false},
  'POST /api/markdown-batch/open':{id:scope,documents_total:613,total:613},'POST /api/markdown-batch/preview':{...job,state:'reading'},
  'POST /api/markdown-batch/status':job,'POST /api/markdown-batch/matches':{items:matches(tab),total:samples[tab].length},
  'GET /api/ai-connections/status':{providers:[],external_requests:[],network:{state:'unknown'}},
  'POST /api/workspace/tools':b=>{if(b.action==='grades/folders')return require('./product_ui.cjs').gradeView(b);
   if(b.action==='drafts/list')return {items:[]};if(b.action==='notes/structure-jobs')return {jobs:[]};if(b.action==='notes/mappings')return {mappings:[]};if(b.action==='folders/favorites')return {paths:[]};
   if(b.action==='folders/recent-add')return {tab:b.tab,paths:[b.path]};if(b.action==='notes/attachment-check')return {include_attachments:false,attachment_name_matches:0,outside_attachment_count:0};
   if(b.action==='notes/jobs')return {jobs:started?[started]:s.jobs||[]};if(b.action==='notes/recovery-list')return {records:s.records||[]};
   if(b.action==='notes/job-status')return started||s.jobs[0];
   if(b.action==='notes/rename-preview')return {preview_id:preview,fingerprint:'e'.repeat(64),save_mode:b.save_mode,create_backup:b.create_backup!==false,candidates:samples[tab].map(([p],i)=>({id:String(i+1).repeat(32),kind:'document',path:p,target:p,body_changed:true,selectable:true})),candidate_count:samples[tab].length,warnings:[]};
   if(b.action==='notes/review')return {selection_fingerprint:'d'.repeat(64),save_mode:'replace',backup_required:true,candidates:samples[tab].map(([p,before,after])=>({path:p,target:p,before,after:before.replace(/[가-힣]{3}|2학년 1반/,after)}))};
   if(b.action==='notes/start-apply'){if(s.apply==='changed')throw Object.assign(Error('changed'),{code:'NOTE_OPERATIONS_SOURCE_CHANGED'});
    started=s.apply==='done'?noteJob(tab,{state:'completed',phase:'completed',processed:613,completed_files:613,worker_active:false,cancel_allowed:false,result:{output_root:'/synthetic/변환 결과/노트',original_backed_up:true,backup:{path:'/synthetic/백업/'+preview+'/original',registered:true}}}):noteJob(tab);return started;}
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
// What a beginner sees: open card, visible primary buttons, folded advanced settings, card summaries.
async function inspect(page){return page.evaluate(()=>{
 const visible=el=>!!el&&el.getClientRects().length>0&&getComputedStyle(el).visibility!=='hidden';
 const side=document.querySelector('.of-side'),primaries=[...side.querySelectorAll('button')].filter(b=>visible(b)&&(b.dataset.stepPrimary==='true'||b.classList.contains('of-primary')&&getComputedStyle(b).backgroundColor===getComputedStyle(document.querySelector('[data-step-primary=true]')||b).backgroundColor&&b.dataset.stepPrimary==='true'));
 const strong=[...side.querySelectorAll('button')].filter(b=>visible(b)&&b.dataset.stepPrimary==='true');
 const cards=[1,2,3].map(k=>{const c=document.getElementById('of-step-'+k);return {state:c?.dataset.state,open:visible(document.getElementById('of-step-'+k+'-body')),title:c?.querySelector('strong')?.textContent,summary:document.getElementById('of-step-'+k+'-summary')?.textContent,fix:visible(document.getElementById('of-step-'+k+'-fix'))};});
 const adv=['of-mask-advanced','of-md-advanced'].map(id=>document.getElementById(id)).filter(d=>visible(d)&&d.tagName==='DETAILS').map(d=>({id:d.id,open:d.open}));
 const state=[...document.querySelectorAll('.of-step-state,.of-note-job-notice')].filter(visible).map(el=>el.querySelector('strong')?.textContent||el.textContent.slice(0,60));
 return {strong:strong.map(b=>b.id||b.textContent.trim()),strongText:strong.map(b=>b.textContent.trim()),primariesSeen:primaries.length,cards,advanced:adv,state,bodyScroll:document.body.scrollWidth,viewport:innerWidth,menu:visible(document.getElementById('of-more-menu'))};});}
(async()=>{
 fs.mkdirSync(evidence,{recursive:true});
 const widths=(process.env.OMNIFORGE_CAPTURE_WIDTHS||'1400,1055').split(',').map(Number),themes=(process.env.OMNIFORGE_CAPTURE_THEMES||'light,dark').split(',');
 const browser=await chromium.launch({headless:true,...(process.env.OMNIFORGE_FIXTURE_CHROMIUM?{executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM}:{})});
 const report={scope:'product HTML/CSS/JS in headless Chromium with synthetic APIs; not the installed WKWebView',root,shots:[],failures:[]};
 try{
  for(const theme of themes)for(const width of widths)for(const [name,s] of Object.entries(scenarios)){
   const context=await browser.newContext({viewport:{width,height:960},serviceWorkers:'block',colorScheme:theme}),blocked=[],errors=[];
   await context.addInitScript(mode=>{try{localStorage.setItem('omniforge-theme',mode);}catch(_){}window.omniforgeNative={chooseFolder:async()=>({path:'/synthetic/변환 결과/노트'})};},theme);
   await install(context,responses(s.tab,{...s,theme}),blocked);const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
   await page.goto(origin+'/');await page.waitForFunction(()=>window.OmniForgeWorkspaceTools?.snapshot().connected);await page.locator('#of-tab-'+(s.tab==='md'?'mask':s.tab)).click();await page.waitForTimeout(500);
   try{if(s.act)await s.act(page);}catch(e){errors.push('act: '+e.message.split('\n')[0]);}
   await page.waitForTimeout(250);const file=path.join(evidence,`${name}-${width}-${theme}.png`);await page.screenshot({path:file});
   const seen=await inspect(page);const entry={name,width,theme,file,blocked,errors,...seen};report.shots.push(entry);if(contrast)entry.contrast=await contrast.audit(page);
   try{
    assert.deepEqual(errors,[]);assert.deepEqual(blocked,[]);assert.ok(seen.bodyScroll<=width+1,'no horizontal page scroll');
    if(name!=='mask-more-menu'){assert.ok(seen.strong.length<=1,'at most one strong button: '+seen.strong);assert.equal(seen.cards.filter(c=>c.open).length,1,'exactly one open card');}
    for(const a of seen.advanced)if(!name.endsWith('advanced')&&!name.endsWith('find'))assert.equal(a.open,false,'advanced settings folded');
    const expect={'mask-1-idle':[1,'of-folder'],'mask-2-folder':[2,'of-main-action'],'mask-3-ready':[3,'of-mask-name-plan-apply'],'mask-3-confirmed':[3,'of-mask-name-plan-apply'],'mask-3-error':[3,'of-step-retry'],'mask-3-stopped':[3,'of-mask-name-plan-resume'],'md-1-idle':[1,'of-folder'],'md-2-folder':[2,'of-main-action'],'md-3-ready':[3,'of-mask-name-plan-apply'],'md-3-confirmed':[3,'of-mask-name-plan-apply'],'md-3-stopped':[3,'of-mask-name-plan-resume'],'md-2-find':[2,'of-main-action'],'mask-3-running':[3,null],'mask-3-done':[3,null]}[name];
    if(expect){assert.equal(seen.cards.findIndex(c=>c.open)+1,expect[0],'open card');assert.equal(seen.strong[0]??null,expect[1],'primary button');}
    if(name==='mask-more-menu')assert.equal(seen.menu,true);
   }catch(e){report.failures.push(`${name}-${width}-${theme}: ${e.message.split('\n')[0]}`);}
   await context.close();
  }
 }finally{await browser.close();fs.writeFileSync(path.join(evidence,'STEP-CARDS-UI.json'),JSON.stringify(report,null,1));}
 console.log(JSON.stringify({shots:report.shots.length,failures:report.failures},null,1));
 if(report.failures.length)process.exit(1);
})().catch(e=>{console.error(e);process.exit(1);});
