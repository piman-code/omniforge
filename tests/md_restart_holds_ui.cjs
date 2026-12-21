/* The typed rules of ② (the former MD tab, 4단위 2026-11-03) after a restart, and name-collision holds (QA 2026-10-21, high 6 and 8), in headless Chromium.
 * The QA steps: two rules plus a half-typed one → preview → load the rule set '이름 가리기' → restart. A restart is a
 * new browser context (the app's web view keeps nothing) on the same synthetic server state; the server keeps the
 * jobs and the saved tab view. Also: a plain restart, a tab reset before the restart, [새로 시작], a held rename,
 * and the start-up history read (one job per request).
 * Synthetic intercepted APIs only: no server process, folders, backups or network.
 * Needs Playwright (NODE_PATH or OMNIFORGE_BROWSER_MODULES) and OMNIFORGE_FIXTURE_CHROMIUM; otherwise SKIPPED, never passed. */
const path=require('node:path'),assert=require('node:assert/strict'),os=require('node:os');
let chromium=null;
if(process.env.OMNIFORGE_FIXTURE_CHROMIUM){
 const modules=process.env.OMNIFORGE_BROWSER_MODULES||'';
 for(const name of ['playwright',path.join(modules,'playwright')]){try{({chromium}=require(name));break;}catch(_){}}
}
if(!chromium){console.log('md_restart_holds_ui: SKIPPED (set OMNIFORGE_FIXTURE_CHROMIUM and the Playwright modules)');return;}
const {install,origin,gradeView}=require('./fixtures/product_ui.cjs');
const FOLDER='/synthetic/수업 노트',SCOPE='5'.repeat(32);
const rule=(query,replacement)=>({operation:'replace',query,replacement,ignore_whitespace:false});
const RULE_SET={id:'c'.repeat(32),name:'이름 가리기',rules:[rule('김가상','(이름)')]};

function server(){
 const s={jobs:[],views:{},seq:0,calls:[],jobCalls:[]};
 const job=(rules)=>({id:String(++s.seq).padStart(32,'0'),state:'preview_ready',rules,input_root:FOLDER,scope_id:SCOPE,fingerprint:'f'.repeat(64),included_matches:2,excluded_matches:0,total_matches:2,matches:2,changed_documents:2,checked_documents:2,selected_documents:2,documents:2,counts_complete:true,preview_editable:true,resume_allowed:false,worker_active:false,cancel_pending:false,save_mode:'legacy',suffix:'',recursive:true,protect_syntax:true});
 const matches=[{id:'8'.repeat(32),name:'수업/1학기 계획.md',line:1,operation:'replace',before:'1학기 계획',replacement:'2학기',snippet_match_offset:0,snippet_match_length:3},{id:'9'.repeat(32),name:'수업/평가.md',line:1,operation:'replace',before:'1학기 평가',replacement:'2학기',snippet_match_offset:0,snippet_match_length:3}];
 const held={id:'1'.repeat(32),kind:'document',path:'수업/1학기 계획.md',target:'수업/2학기 계획.md',reason:'NAME_COLLISION',blocked:true,selectable:false,body_changed:true};
 const fine={id:'2'.repeat(32),kind:'document',path:'수업/평가.md',target:'수업/평가.md',reason:'body_matches',blocked:false,selectable:true,body_changed:true};
 s.table={
  'GET /api/session':{token:'synthetic-token'},'GET /api/ui/appearance':{mode:'light'},'POST /api/ui/appearance':b=>({mode:b.mode}),'GET /api/library-queues':{items:[]},
  'GET /api/ai-connections/status':{providers:[],external_requests:[],network:{state:'unknown'}},
  'POST /api/markdown-batch/rules-list':{items:[],total:0,has_more:false},
  'POST /api/markdown-batch/jobs':b=>{s.jobCalls.push({offset:b.offset,limit:b.limit});return {items:s.jobs.slice(b.offset,b.offset+b.limit),has_more:b.offset+b.limit<s.jobs.length};}, // pages like the server
  'POST /api/markdown-batch/open':{id:SCOPE,documents_total:2,total:2},
  'POST /api/markdown-batch/preview':b=>{const j=job(b.rules);s.jobs.unshift(j);return j;},
  'POST /api/markdown-batch/status':b=>s.jobs.find(j=>j.id===b.job_id),
  'POST /api/markdown-batch/matches':{items:matches,total:2},
  'POST /api/markdown-batch/view-save':b=>{s.views[b.tab]=JSON.parse(JSON.stringify(b));return {tab:b.tab,saved:true};},
  'POST /api/markdown-batch/view-load':b=>({tab:b.tab,view:s.views[b.tab]?{...s.views[b.tab],updated:1}:null}),
  'POST /api/workspace/tools':b=>{s.calls.push(b.action);
   if(b.action==='grades/folders')return gradeView(b);if(b.action==='drafts/list')return {items:[]};if(['notes/jobs','notes/structure-jobs'].includes(b.action))return {jobs:[]};if(b.action==='notes/recovery-list')return {records:[]};if(b.action==='notes/mappings')return {mappings:[]};if(b.action==='folders/favorites')return {paths:[]};
   if(b.action==='notes/rename-preview')return {preview_id:'7'.repeat(32),fingerprint:'e'.repeat(64),save_mode:b.save_mode,create_backup:b.create_backup!==false,candidates:[held,fine],candidate_count:2,warnings:[],coverage:{analyzed_documents:2,skipped_documents:0},external_references:[]};
   if(b.action==='notes/review')return {selection_fingerprint:'d'.repeat(64),selected:b.selected_ids.length,references:[],external_references:[],selected_ids:b.selected_ids,candidates:[fine]};
   if(b.action==='notes/start-apply')return {job_id:'4'.repeat(32),state:'running',worker_active:true};
   if(b.action==='notes/attachment-check')return {include_attachments:false,attachment_name_matches:0,outside_attachment_count:0}; // ② counts attachment names once a preview is ready
   if(b.action==='vault/pairs')return {sets:[],recent:[]}; // ① reads its saved and recent folder pairs once on load
   throw Error('unexpected '+b.action);}};
 return s;
}
const wait=ms=>new Promise(r=>setTimeout(r,ms));
// OMNIFORGE_SHOTS=<dir> also saves screenshots for a visual check.
const shot=async(page,name)=>{if(process.env.OMNIFORGE_SHOTS)await page.screenshot({path:path.join(process.env.OMNIFORGE_SHOTS,name+'.png'),fullPage:true});};
async function open(browser,s,errors){
 const context=await browser.newContext({viewport:{width:1400,height:1000},serviceWorkers:'block'}),fixture=await install(context,s.table);
 const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
 await page.goto(origin+'/');await page.locator('#of-tab-mask').click();await wait(900);
 return {context,page,fixture};
}
const tools=(page,fn,...args)=>page.evaluate(([fn,args])=>window.OmniForgeWorkspaceTools[fn](...args),[fn,args]);
async function type(page,id,value){await page.evaluate(([id,value])=>{const el=document.getElementById(id);el.value=value;el.dispatchEvent(new Event('input',{bubbles:true}));},[id,value]);}
async function twoRulesAndDraft(page){
 await tools(page,'chooseFolderPath','mask',FOLDER);
 for(const [find,repl] of [['1학기','2학기'],['봄','가을']]){await type(page,'of-find',find);await type(page,'of-replace',repl);await page.evaluate(()=>document.getElementById('of-rule-add').click());}
 await type(page,'of-find','쓰다 만');await type(page,'of-replace','');
 await page.locator('#of-main-action').click();await wait(900);
}
const screen=async page=>page.evaluate(()=>{const w=window.OmniForgeWorkspaceTools,b=w.batchSnapshot('mask'),c=document.getElementById('of-mask-carried');
 return {job:b.job?.id||'',input:b.input,rules:document.getElementById('of-rule-toggle').textContent.trim(),find:document.getElementById('of-find').value,carried:!!c&&!c.hidden,carriedText:c?.textContent||''};});

(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM}),errors=[],checks=[];
 try{
  // 1. The QA steps: the rule set chosen after the preview is what comes back; the older preview stays in the records only.
  {const s=server();let {context,page}=await open(browser,s,errors);await twoRulesAndDraft(page);
   assert.equal(s.jobs[0].rules.length,3,'the preview used both rules and the half-typed one');
   await tools(page,'applyRuleSet','mask',RULE_SET);await wait(700);await context.close();
   ({context,page}=await open(browser,s,errors));const after=await screen(page);
   assert.equal(after.rules,'규칙 관리 · 1','after a restart the rule set is still the rule list, not the older job: '+after.rules);
   assert.equal(after.job,'','the preview made with the old rules is not back on screen (nothing old can be applied)');
   assert.equal(after.input,FOLDER);assert.equal(after.find,'');
   assert.ok(after.carried&&/지난번에 쓰던 폴더·입력한 이름·규칙/.test(after.carriedText)&&/새로 시작/.test(after.carriedText),'the screen says these are last session\'s rules');
   await context.close();checks.push('QA 1-6: rule set loaded after a preview survives a restart; the old preview is not restored');}
  // 2. A plain restart brings back the same preview, its two rules, and the half-typed text as text (not a third rule).
  {const s=server();let {context,page}=await open(browser,s,errors);await twoRulesAndDraft(page);const id=s.jobs[0].id;await wait(500);await context.close();
   ({context,page}=await open(browser,s,errors));const after=await screen(page);
   assert.equal(after.job,id,'the preview that was on screen comes back');assert.equal(after.rules,'규칙 관리 · 2 + 입력 중 1','two saved rules and the half-typed one, told apart');assert.equal(after.find,'쓰다 만');
   assert.ok(after.carried,'with the last-session notice');await shot(page,'restart-carried');
   // [새로 시작] is the tab reset with "지난 규칙 목록도 비우기"; after it the rules are empty and the notice goes.
   await page.locator('#of-mask-carried-reset').click();await wait(300);assert.equal(await page.locator('#of-reset-rules').isChecked(),true);
   await page.locator('#of-reset-confirm').click();await wait(700);const reset=await screen(page);
   assert.equal(reset.rules,'규칙 관리 · 0');assert.equal(reset.job,'');assert.equal(reset.carried,false);await context.close();
   // 3. ...and that reset holds across the next restart too: the reset preview does not come back.
   ({context,page}=await open(browser,s,errors));const again=await screen(page);
   assert.equal(again.job,'','a reset preview is not restored on the next start');assert.equal(again.rules,'규칙 관리 · 0');assert.equal(again.input,FOLDER,'the folder stays as the reset says');
   await context.close();checks.push('plain restart restores the on-screen preview, its rules and the typed text; [새로 시작] = tab reset, and it holds across restarts');}
  // 4. Held renames: listed with the reason and the fix before anything changes; the button says how many are held.
  {const s=server();let {context,page}=await open(browser,s,errors);await tools(page,'chooseFolderPath','mask',FOLDER);await type(page,'of-find','1학기');await type(page,'of-replace','2학기');
   await page.locator('#of-main-action').click();await wait(900);
   const p='#of-mask-name-plan-';
   if(await page.locator('#of-mask-save-original').count())await page.locator('#of-mask-save-original').check();
   for(const id of ['#of-mask-scope-filename'])if(await page.locator(id).count())await page.evaluate(id=>{const el=document.querySelector(id);if(!el.checked){el.checked=true;el.dispatchEvent(new Event('change',{bubbles:true}));}},id);
   await wait(300);if(await page.locator('#of-mask-step-confirm').count())await page.locator('#of-mask-step-confirm').check();await wait(200);
   await page.locator(p+'apply').click();await wait(700);
   assert.deepEqual(s.calls.filter(a=>a.startsWith('notes/')&&!['notes/jobs','notes/structure-jobs','notes/recovery-list','notes/mappings','notes/attachment-check'].includes(a)),['notes/rename-preview'],'nothing is applied on the first click');
   const held=await page.locator(p+'held').textContent();
   assert.match(held,/1학기 계획\.md/);assert.match(held,/2학기 계획\.md/);assert.match(held,/덮어쓰지 않아요/);assert.match(held,/고치는 방법/);assert.match(held,/나머지 1개/);
   assert.match(await page.locator(p+'apply').textContent(),/적용 1개 · 보류 1개/);
   assert.ok(await page.locator(p+'held').isVisible(),'the held list is visible');await shot(page,'held');
   await context.close();checks.push('a held rename is listed with what it meets and how to fix it before any change; the apply button counts it');}
  // 6. An older preview brought back on screen (the resume card's restoreBatchPreview) is what a restart shows, not the newest job.
  {const s=server();let {context,page}=await open(browser,s,errors);await twoRulesAndDraft(page);const older=s.jobs[0].id;
   await type(page,'of-find','새 규칙');await page.locator('#of-main-action').click();await wait(900);assert.notEqual(s.jobs[0].id,older);
   assert.equal(await tools(page,'restoreBatchPreview','mask',older,FOLDER),true);await wait(500);await context.close();
   ({context,page}=await open(browser,s,errors));assert.equal((await screen(page)).job,older,'the job that was on screen comes back');await context.close();
   checks.push('the preview on screen at the end comes back even when a newer job exists');}
  // 5. When the saved view cannot be read, nothing rebuilt from old job rules is written over it.
  {const s=server();let {context,page}=await open(browser,s,errors);await twoRulesAndDraft(page);await tools(page,'applyRuleSet','mask',RULE_SET);await wait(700);await context.close();
   const kept=JSON.stringify(s.views.mask);let saves=0;const load=s.table['POST /api/markdown-batch/view-load'],save=s.table['POST /api/markdown-batch/view-save'];
   s.table['POST /api/markdown-batch/view-load']=()=>null; // an unreadable reply: the read fails
   s.table['POST /api/markdown-batch/view-save']=b=>{saves++;return save(b);};
   ({context,page}=await open(browser,s,errors));await type(page,'of-find','새 글자');await wait(800);await context.close();
   assert.equal(saves,0,'no view is saved in a session that could not read it');assert.equal(JSON.stringify(s.views.mask),kept);
   s.table['POST /api/markdown-batch/view-load']=load;s.table['POST /api/markdown-batch/view-save']=save;
   checks.push('a failed view read never overwrites the saved view');}
  // 7. The start-up history read takes one job per request (the server counts every record of each job it lists)
  //    and steps past an unusable newest job to the next one.
  {const s=server();let {context,page}=await open(browser,s,errors);await twoRulesAndDraft(page);const usable=s.jobs[0].id;await wait(500);await context.close();
   s.jobs.unshift({id:'a'.repeat(32),state:'unavailable'});s.jobCalls.length=0;
   ({context,page}=await open(browser,s,errors));
   assert.deepEqual(s.jobCalls,[{offset:0,limit:1},{offset:1,limit:1}],'one job per request; the unusable newest one is stepped past');
   assert.equal((await screen(page)).job,usable,'the newest usable job comes back');await context.close();
   checks.push('the start-up history read asks for one job at a time and skips an unusable newest job');}
  assert.deepEqual(errors,[],'no page errors');
 }finally{await browser.close();}
 console.log(JSON.stringify({passed:checks.length,checks,scope:'product HTML/CSS/JS in headless Chromium, synthetic APIs, restart = new browser context on the same synthetic server state'}));
})().catch(e=>{console.error(e);process.exit(1);});
