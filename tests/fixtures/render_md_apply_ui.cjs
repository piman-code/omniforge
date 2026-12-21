/* Offline capture of the typed-rule save choice (original vs copy) in ② 개인정보 가리기 (4단위: the former MD tab's
 * find/replace rules are the "내가 정한 문구" group there) with synthetic intercepted APIs.
 * No server, real folders or installed app. Captures: idle, preview ready, review ready and confirm step.
 * Usage: NODE_PATH=<playwright modules> node render_md_apply_ui.cjs <evidence-dir> [web_static-root] */
const fs=require('node:fs'),path=require('node:path');
const {chromium}=require('playwright');
const evidence=path.resolve(process.argv[2]||'.local-runs/md-apply-ui/run-001');
const root=path.resolve(process.argv[3]||path.join(__dirname,'../../src/omniforge/web_static'));
const origin='http://omniforge-fixture.invalid',scope='5'.repeat(32),jobId='6'.repeat(32),preview='7'.repeat(32);
const rules=[{operation:'replace',query:'1학기',replacement:'2학기',ignore_whitespace:false}];
const job={id:jobId,scope:scope,state:'preview_ready',rules,fingerprint:'f'.repeat(64),included_matches:2,excluded_matches:0,total_matches:2,matches:2,changed_documents:2,checked_documents:2,total_documents:2,documents_total:2,counts_complete:true,preview_editable:true,resume_allowed:false,worker_active:false,cancel_pending:false,save_mode:'legacy',suffix:''};
const matches=[{id:'8'.repeat(32),name:'수업/수업계획.md',line:3,operation:'replace',before:'1학기 수업계획',replacement:'2학기',snippet_match_offset:0,snippet_match_length:3},{id:'9'.repeat(32),name:'수업/평가.md',line:1,operation:'replace',before:'1학기 평가 안내',replacement:'2학기',snippet_match_offset:0,snippet_match_length:3}];
const candidates=matches.map((m,i)=>({id:String(i+1).repeat(32),kind:'document',path:m.name,target:m.name,body_changed:true,filename_changed:false,folder_changed:false,selectable:true,before:m.before,after:m.before.replace('1학기','2학기')}));
const plan={preview_id:preview,fingerprint:'e'.repeat(64),save_mode:'replace',create_backup:true,candidates,candidate_count:2,warnings:[],coverage:{analyzed_documents:2,skipped_documents:0},external_references:[]};
function responses(){
 return {'GET /api/session':{token:'synthetic-token'},'GET /api/ui/appearance':{mode:'light'},'POST /api/ui/appearance':b=>({mode:b.mode}),'GET /api/library-queues':{items:[]},
  'POST /api/vault-sync/recent':{last_job:null},'POST /api/markdown-batch/rules-list':{items:[],total:0},'POST /api/markdown-batch/jobs':{items:[],has_more:false},
  'POST /api/markdown-batch/open':{id:scope,documents_total:2,total:2},'POST /api/markdown-batch/preview':{...job,state:'reading'},
  'POST /api/markdown-batch/status':job,'POST /api/markdown-batch/matches':{items:matches,total:2},
  'GET /api/ai-connections/status':{providers:[],external_requests:[],network:{state:'unknown'}},
  'POST /api/workspace/tools':b=>{if(b.action==='grades/folders')return require('./product_ui.cjs').gradeView(b);if(b.action==='drafts/list')return {items:[]};if(['notes/jobs','notes/structure-jobs'].includes(b.action))return {jobs:[]};if(b.action==='notes/recovery-list')return {records:[]};if(b.action==='notes/mappings')return {mappings:[]};
   if(b.action==='notes/rename-preview')return {...plan,save_mode:b.save_mode,create_backup:b.create_backup!==false};if(b.action==='notes/review')return {selection_fingerprint:'d'.repeat(64),selected:b.selected_ids.length,references:[],external_references:[],selected_ids:b.selected_ids};
   if(b.action==='folders/favorites')return {paths:[]};if(b.action==='vault/pairs')return {sets:[],recent:[]};throw Error('Unexpected synthetic action '+b.action);}};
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
  catch(e){blocked.push(key+' '+(request.postDataJSON()?.action||'')+' '+e.message);return route.fulfill({status:409,contentType:'application/json',body:JSON.stringify({error:'FIXTURE_RESPONSE_REQUIRED'})});}
 });
}
const p='of-mask-name-plan-';
async function ready(page){await page.locator('#of-folder').click();await page.locator('#of-favorite-browse').click();await page.waitForTimeout(200);await page.locator('#of-find').fill('1학기');await page.locator('#of-replace').fill('2학기');await page.locator('#of-main-action').click({timeout:4000});await page.waitForTimeout(600);}
async function chooseOriginal(page){if(await page.locator('#of-mask-save-original').count()){await page.locator('#of-mask-save-original').check();return;}await page.locator('#of-save-options').click();await page.locator('#of-dialog-body input[value=original]').check();await page.locator('#of-dialog-body button.of-primary').click();await page.waitForTimeout(200);}
const shots=[
 ['md-idle',async()=>{}],
 ['md-preview-ready',ready],
 ['md-original-confirm',async page=>{await ready(page);await chooseOriginal(page);await page.waitForTimeout(200);await page.locator('#of-mask-step-confirm').check();await page.waitForTimeout(300);}],
 ['md-find-only',async page=>{await page.locator('#of-folder').click();await page.locator('#of-favorite-browse').click();await page.waitForTimeout(200);await page.locator('#of-custom-advanced>summary').click();await page.locator('#of-find-only').check();await page.waitForTimeout(200);}],
 ['md-copy-choice',async page=>{await ready(page);if(await page.locator('#of-mask-save-copy').count())await page.locator('#of-mask-save-copy').check();await page.waitForTimeout(200);}],
];
(async()=>{
 fs.mkdirSync(evidence,{recursive:true});
 const browser=await chromium.launch({headless:true,...(process.env.OMNIFORGE_FIXTURE_CHROMIUM?{executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM}:{})});
 const report={scope:'product HTML/CSS/JS in headless Chromium with synthetic APIs; not the installed WKWebView',root,shots:[],blocked:[],errors:[]};
 try{
  for(const [name,act] of shots){
   const context=await browser.newContext({viewport:{width:1400,height:1000},serviceWorkers:'block'}),blocked=[];
   await context.addInitScript(()=>{window.omniforgeNative={chooseFolder:async()=>({path:'/synthetic/수업 노트'})};});
   await install(context,responses(),blocked);const page=await context.newPage();page.on('pageerror',e=>report.errors.push(name+': '+e.message));
   await page.goto(origin+'/');await page.locator('#of-tab-mask').click();await page.waitForTimeout(300);try{await act(page);}catch(e){report.errors.push(name+' act: '+e.message.split('\n')[0]);report.errors.push(name+' state: '+await page.locator('#of-selection').textContent()+' | '+await page.locator('#of-folder-path').textContent());}
   const file=path.join(evidence,name+'.png');await page.screenshot({path:file,fullPage:true});
   report.shots.push({name,file,finish:(await page.locator('#of-finish').textContent().catch(()=>''))?.trim(),saveOptions:(await page.locator('#of-save-options').textContent().catch(()=>''))?.trim(),apply:(await page.locator('#'+p+'apply').textContent().catch(()=>''))?.trim(),dock:(await page.locator('#'+p+'actions').isVisible().catch(()=>false))});report.blocked.push(...blocked.map(b=>name+': '+b));await context.close();
  }
 }finally{await browser.close();fs.writeFileSync(path.join(evidence,'report.json'),JSON.stringify(report,null,1));}
 console.log(JSON.stringify(report,null,1));
})().catch(e=>{console.error(e);process.exit(1);});
