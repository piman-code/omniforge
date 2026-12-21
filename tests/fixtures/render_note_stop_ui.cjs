/* Offline capture of note apply states (idle, running, stopped while replacing).
 * Uses the product HTML/CSS/JS with synthetic intercepted APIs; no server or real folders.
 * Usage: NODE_PATH=<playwright modules> node render_note_stop_ui.cjs <evidence-dir> [web_static-root]
 * The optional root lets the same scenarios render an earlier copy for before/after review. */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const evidence=path.resolve(process.argv[2]||'.local-runs/note-stop-ui/run-001');
const root=path.resolve(process.argv[3]||path.join(__dirname,'../../src/omniforge/web_static'));
const origin='http://omniforge-fixture.invalid',preview='b'.repeat(32);
const job=(kind,extra)=>({preview_id:preview,batch_job_id:'',batch_kind:kind,state:'interrupted',phase:'committing',processed:613,total:613,
 worker_active:false,cancel_allowed:false,resume_allowed:true,cancel_pending:false,result:null,error:'NOTE_OPERATIONS_IO_ERROR',
 input_root:'/synthetic/노트',save_mode:'replace',options:{include_body:true,include_filenames:true,include_folders:true,create_backup:true},output_root:'',...extra});
const record={preview_id:preview,state:'recovery_needed',source_root:'/synthetic/노트',backup_root:'/synthetic/백업/'+preview+'/original',create_backup:true,can_finish:true,can_rollback:true,message:'복구 시 원본·백업·결과 변경 여부를 다시 확인합니다.'};
const scenarios={
 'mask-idle':{tab:'mask',jobs:[]},
 'mask-running':{tab:'mask',jobs:[job('mask',{state:'running',phase:'staging',processed:412,worker_active:true,cancel_allowed:true,resume_allowed:false,error:''})]},
 'mask-commit-stopped':{tab:'mask',jobs:[job('mask')],records:[record]},
 'md-idle':{tab:'mask',jobs:[]}, // 4단위: key md opens ②
 'mask-commit-ready':{tab:'mask',jobs:[job('mask')],records:[record],act:async page=>{await page.locator('#of-mask-name-plan-recovery-ack').check();await page.locator('#of-mask-name-plan-notice-details summary').click();}},
 'mask-commit-rolled-back':{tab:'mask',jobs:[job('mask')],records:[record],act:async page=>{await page.locator('#of-mask-name-plan-recovery-ack').check();await page.locator('#of-mask-name-plan-rollback').click();await page.waitForTimeout(300);}},
 'mask-commit-record-error':{tab:'mask',jobs:[job('mask')],recordsError:true},
 'mask-paused-staging':{tab:'mask',jobs:[job('mask',{state:'cancelled',phase:'staging',processed:412,error:''})]},
 'md-commit-stopped':{tab:'mask',jobs:[job('mask')],records:[record]},
};
function responses(s){
 return {'GET /api/session':{token:'synthetic-token'},'GET /api/ui/appearance':{mode:'light'},'POST /api/ui/appearance':b=>({mode:b.mode}),'GET /api/library-queues':{items:[]},
  'POST /api/markdown-batch/rules-list':{items:[],total:0},'POST /api/markdown-batch/jobs':{items:[],has_more:false},
  'GET /api/ai-connections/status':{providers:[],external_requests:[],network:{state:'unknown'}},
  'POST /api/workspace/tools':b=>{if(b.action==='grades/folders')return require('./product_ui.cjs').gradeView(b);if(b.action==='drafts/list')return {items:[]};if(b.action==='notes/structure-jobs')return {jobs:[]};if(b.action==='notes/jobs')return {jobs:s.jobs};
   if(b.action==='notes/job-status')return s.jobs[0];if(b.action==='notes/recovery-list'){if(s.recordsError)throw Error('synthetic recovery list failure');return {records:s.records||[]};}if(b.action==='notes/recover')return {state:'rolled_back',output_root:record.source_root,backup:{path:record.backup_root,registered:true},recovery:{status:'rolled_back'}};if(b.action==='notes/mappings')return {mappings:[]};if(b.action==='vault/pairs')return {sets:[],recent:[]};throw Error('Unexpected synthetic action '+b.action);}};
}
async function install(context,table,blocked){
 table={...require('./product_ui.cjs').convenienceDefaults,...table}; // ux_flow.js reads these on every screen
 await context.route('**/*',async route=>{
  const request=route.request(),url=new URL(request.url());
  if(url.origin!==origin){blocked.push(url.origin);return route.abort('blockedbyclient');}
  const name=url.pathname==='/'?'workspace.html':url.pathname.slice(1);
  if(request.method()==='GET'&&/^[a-zA-Z0-9_.-]+$/.test(name)&&fs.existsSync(path.join(root,name))){
   const type=name.endsWith('.html')?'text/html':name.endsWith('.css')?'text/css':name.endsWith('.js')?'text/javascript':'image/png';
   return route.fulfill({status:200,contentType:type,body:fs.readFileSync(path.join(root,name))});
  }
  const key=request.method()+' '+url.pathname;
  if(!Object.hasOwn(table,key)){blocked.push(key);return route.fulfill({status:409,contentType:'application/json',body:JSON.stringify({error:'FIXTURE_RESPONSE_REQUIRED'})});}
  try{const value=typeof table[key]==='function'?await table[key](request.postDataJSON()):table[key];return route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(value)});}
  catch(e){blocked.push(key+' '+e.message);return route.fulfill({status:409,contentType:'application/json',body:JSON.stringify({error:'FIXTURE_RESPONSE_REQUIRED'})});}
 });
}
(async()=>{
 fs.mkdirSync(evidence,{recursive:true});
 const browser=await chromium.launch({headless:true,...(process.env.OMNIFORGE_FIXTURE_CHROMIUM?{executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM}:{})});
 const report={scope:'product HTML/CSS/JS in headless Chromium with synthetic note job responses; not the installed WKWebView',root,scenarios:{}};
 try{
  for(const [name,s] of Object.entries(scenarios)){
   const context=await browser.newContext({viewport:{width:Number(process.env.OMNIFORGE_CAPTURE_WIDTH||1400),height:900},serviceWorkers:'block'}),blocked=[],errors=[];
   await install(context,responses(s),blocked);const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
   await page.goto(origin);await page.waitForFunction(()=>window.OmniForgeWorkspaceTools?.snapshot().connected);
   await page.locator('#of-tab-'+s.tab).click();await page.waitForTimeout(700);let acted=!s.act;if(s.act&&await page.locator('#of-mask-name-plan-recovery-ack').count()){await s.act(page);acted=true;}
   await page.screenshot({path:path.join(evidence,name+'.png')});
   const text=await page.evaluate(()=>{const visible=el=>!!el&&el.getClientRects().length>0;return [...document.querySelectorAll('#of-panel [role=status], #of-panel strong, #of-panel button')].filter(visible).map(el=>el.textContent.trim()).filter(Boolean);});
   report.scenarios[name]={blocked,errors,acted,visibleText:text};await context.close();
  }
  report.passed=Object.values(report.scenarios).every(x=>!x.errors.length);
  assert.equal(report.passed,true);
 }finally{await browser.close();fs.writeFileSync(path.join(evidence,'NOTE-STOP-UI.json'),JSON.stringify(report,null,2));}
 console.log(JSON.stringify({passed:report.passed,evidence}));
})().catch(e=>{console.error(e);process.exitCode=1;});
