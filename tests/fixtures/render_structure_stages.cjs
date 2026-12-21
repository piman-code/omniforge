/* Offline capture of the structure tab steps (folder, candidates, review, saved) in the advanced copy mode.
 * The original-apply default and step-card geometry are checked by render_structure_apply_ui.cjs.
 * Uses the product HTML/CSS/JS with synthetic intercepted APIs; no server or real folders.
 * Usage: NODE_PATH=<playwright modules> node render_structure_stages.cjs <evidence-dir> [web_static-root]
 * The optional root lets the same steps render an earlier copy for before/after review. */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const evidence=path.resolve(process.argv[2]||'.local-runs/structure-ui/stages');
const root=path.resolve(process.argv[3]||path.join(__dirname,'../../src/omniforge/web_static'));
const origin='http://omniforge-fixture.invalid',key='c'.repeat(32);
const notes=['수업/1단원 개요.md','수업/2단원 활동.md','수업/3단원 평가.md','수업/학습지 모음.md','수업/수행평가 안내.md','수업/참고 자료.md'];
const reasons=['existing_link','same_folder_heading','existing_link','same_folder_heading','existing_link','same_folder_heading'];
const candidates=Array.from({length:99},(_,i)=>{const from=notes[i%notes.length],to=notes[(i%notes.length+1+Math.floor(i/notes.length)%(notes.length-1))%notes.length].replace(/\.md$/,''),reason=reasons[i%reasons.length],before='# '+from.split('/').pop().replace(/\.md$/,'')+'\n\n## 메모\n수업 준비 내용 '+i+'\n',addition='\n\n- [['+to+']]\n';
 return {id:'c'+i,path:from,target:from,links:[to],addition,before,after:before+addition,preview_region:'whole',selectable:true,body_changed:true,reason,evidence:reason==='same_folder_heading'?['메모']:[]};});
candidates.push({id:'guide',path:'안내.md',target:'안내.md',links:notes.map(x=>x.replace(/\.md$/,'')),addition:'# 하위 폴더 노트 안내\n\n'+notes.map(x=>'- [['+x.replace(/\.md$/,'')+']]\n').join(''),before:'',after:'# 하위 폴더 노트 안내\n\n'+notes.map(x=>'- [['+x.replace(/\.md$/,'')+']]\n').join(''),preview_region:'whole',selectable:true,reason:'parent_guidance_new',evidence:[],new_file:true});
const plan={preview_id:key,fingerprint:'f',candidate_count:213,reason_counts:{existing_link:110,same_folder_heading:102,parent_guidance_new:1},candidates,full_folder_copy:true,coverage:{total_documents:613,analyzed_documents:613,skipped_documents:0},
 unresolved_reference_count:1,unresolved_references:[{document:'수업/참고 자료.md',reference:'없는 노트'}],excluded_asset_count:1,excluded_assets:[{document:'수업/1단원 개요.md',reference:'../바깥/그림.png',reason:'OUTSIDE_DEPENDENCY_ROOT',kind:'attachment'}]};
function responses(){
 let job=null;
 return {'GET /api/session':{token:'synthetic-token'},'GET /api/ui/appearance':{mode:'light'},'POST /api/ui/appearance':b=>({mode:b.mode}),'GET /api/library-queues':{items:[]},
  'POST /api/markdown-batch/rules-list':{items:[],total:0},'POST /api/markdown-batch/jobs':{items:[],has_more:false},
  'GET /api/ai-connections/status':{providers:[],external_requests:[],network:{state:'unknown'}},
  'POST /api/workspace/tools':b=>{if(b.action==='grades/folders')return require('./product_ui.cjs').gradeView(b);
   if(b.action==='drafts/list')return {items:[]};if(b.action==='notes/jobs')return {jobs:[]};if(b.action==='notes/structure-jobs')return {jobs:[]};if(b.action==='notes/mappings')return {mappings:[]};
   if(b.action==='notes/structure-start')return {scan_job_id:key,state:'completed',phase:'ready',worker_active:false,checked_documents:613,total_documents:613,options:{root:'/synthetic/수업'},result:plan};
   if(b.action==='notes/structure-candidates')return {candidates,total:213,next_offset:null};
   if(b.action==='notes/review'){const omit=new Set(b.excluded_ids||[]),skip=new Set(b.excluded_reasons||[]);return {selection_fingerprint:'s',candidates:candidates.filter(c=>!omit.has(c.id)&&!skip.has(c.reason)).slice(0,12)};}
   if(b.action==='notes/structure-start-apply')return job={scan_job_id:key,state:'completed',phase:'completed',worker_active:false,result:{output_root:b.output_root+'/수업-연결-사본',document_count:613,file_count:640}};
   if(b.action==='notes/structure-status')return job;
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
   return route.fulfill({status:200,contentType:type,body:fs.readFileSync(path.join(root,name))});
  }
  const k=request.method()+' '+url.pathname;
  if(!Object.hasOwn(table,k)){blocked.push(k);return route.fulfill({status:409,contentType:'application/json',body:JSON.stringify({error:'FIXTURE_RESPONSE_REQUIRED'})});}
  try{const value=typeof table[k]==='function'?await table[k](request.postDataJSON()):table[k];return route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(value)});}
  catch(e){blocked.push(k+' '+e.message);return route.fulfill({status:409,contentType:'application/json',body:JSON.stringify({error:'FIXTURE_RESPONSE_REQUIRED'})});}
 });
}
(async()=>{
 fs.mkdirSync(evidence,{recursive:true});
 const browser=await chromium.launch({headless:true,...(process.env.OMNIFORGE_FIXTURE_CHROMIUM?{executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM}:{})});
 const width=Number(process.env.OMNIFORGE_CAPTURE_WIDTH||1400),report={scope:'product HTML/CSS/JS in headless Chromium with synthetic structure responses; not the installed WKWebView',root,width,steps:{}};
 try{
  const context=await browser.newContext({viewport:{width,height:900},serviceWorkers:'block'}),blocked=[],errors=[];
  await install(context,responses(),blocked);const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
  await page.goto(origin);await page.waitForFunction(()=>window.OmniForgeWorkspaceTools?.snapshot().connected);
  await page.locator('#of-tab-links').click();await page.waitForTimeout(400);
  const shot=async name=>{await page.waitForTimeout(250);await page.screenshot({path:path.join(evidence,name+'.png')});
   report.steps[name]=await page.evaluate(()=>{const visible=el=>!!el&&el.checkVisibility();const panel=document.getElementById('of-links-panel');
    return {buttons:[...panel.querySelectorAll('button')].filter(visible).map(el=>el.textContent.trim()).filter(Boolean),status:document.getElementById('of-link-plan-state')?.textContent||'',
     output:(()=>{const o=document.getElementById('of-link-plan-output'),f=document.getElementById('of-link-plan-footer');if(!visible(o))return null;const r=o.getBoundingClientRect();return {top:Math.round(r.top),bottom:Math.round(r.bottom),inFooter:!!f?.contains(o),viewport:innerHeight};})(),
     firstCandidate:panel.querySelector('.of-note-candidate')?.textContent||'',overflow:document.documentElement.scrollWidth>innerWidth};});};
  await shot('1-empty');
  await page.locator('#of-links-root').fill('/synthetic/수업');await page.locator('#of-links-root').dispatchEvent('change');await shot('2-folder');
  await page.locator('#of-link-plan-preview').click();await page.locator('#of-link-plan-candidates .of-note-candidate').first().waitFor();await shot('3-candidates');
  // Copy is the advanced choice since 2026-10-20; its folder field lives in step card 3.
  await page.locator('#of-link-plan-review').click();await page.locator('#of-link-plan-diff article').first().waitFor();await page.locator('#of-links-save-copy').check();await page.locator('#of-link-plan-output').fill('/synthetic/사본');await shot('4-review');
  await page.locator('#of-link-plan-references').check();await page.locator('#of-link-plan-apply').click();await page.locator('#of-link-plan-receipt strong').first().waitFor();await shot('5-saved');
  report.blocked=blocked;report.errors=errors;await context.close();
  assert.deepEqual(errors,[]);report.passed=true;
 }finally{await browser.close();fs.writeFileSync(path.join(evidence,'STRUCTURE-STAGES.json'),JSON.stringify(report,null,2)+'\n');}
})().catch(e=>{console.error(e);process.exit(1)});
