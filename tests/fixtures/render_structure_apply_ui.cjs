/* Offline capture and checks of the structure tab step cards (① folder → ② candidates → ③ apply to the original)
 * and the restore-point list. Product HTML/CSS/JS in headless Chromium with synthetic intercepted APIs;
 * no server, real folders or installed app.
 * Usage: NODE_PATH=<playwright modules> node render_structure_apply_ui.cjs <evidence-dir> [web_static-root]
 * Env: OMNIFORGE_CAPTURE_WIDTHS=1400,1055 OMNIFORGE_CAPTURE_THEMES=light,dark */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const contrast=process.env.OMNIFORGE_CONTRAST?require('./contrast_audit.cjs'):null;
const evidence=path.resolve(process.argv[2]||'.local-runs/structure-apply-ui/run-001');
const root=path.resolve(process.argv[3]||path.join(__dirname,'../../src/omniforge/web_static'));
const origin='http://omniforge-fixture.invalid',key='c'.repeat(32);
const notes=['수업/1단원 개요.md','수업/2단원 활동.md','수업/3단원 평가.md','수업/학습지 모음.md','수업/수행평가 안내.md','수업/참고 자료.md'];
const reasons=['existing_link','same_folder_heading','existing_link','same_folder_heading','existing_link','same_folder_heading'];
const candidates=Array.from({length:30},(_,i)=>{const from=notes[i%notes.length],to=notes[(i%notes.length+1)%notes.length].replace(/\.md$/,''),reason=reasons[i%reasons.length],before='# '+from.split('/').pop().replace(/\.md$/,'')+'\n수업 준비 내용 '+i+'\n',addition='\n\n- [['+to+']]\n';
 return {id:'c'+i,path:from,target:from,links:[to],addition,before,after:before+addition,preview_region:'whole',selectable:true,body_changed:true,reason,evidence:reason==='same_folder_heading'?['메모']:[],grade:i%3?3:2,target_grade:3};});
candidates.push({id:'guide',path:'안내.md',target:'안내.md',links:notes.map(x=>x.replace(/\.md$/,'')),addition:'# 하위 폴더 노트 안내\n\n',before:'',after:'',preview_region:'whole',selectable:true,reason:'parent_guidance_new',evidence:[],new_file:true});
const plan={preview_id:key,fingerprint:'f',candidate_count:31,reason_counts:{existing_link:15,same_folder_heading:15,parent_guidance_new:1},candidates,full_folder_copy:true,coverage:{total_documents:613,analyzed_documents:613,skipped_documents:0},unresolved_reference_count:0,unresolved_references:[],excluded_asset_count:0,excluded_assets:[],
 // Risk grades: links the rules left out and existing links that break them (2026-10-21).
 grades_checked:true,grade_counts:{1:4,2:300,3:309},grade_excluded_count:3,grade_excluded:[{source:'수업/참고 자료.md',target:'상담/학생 상담 기록.md',source_grade:3,target_grade:2,reason:'LOWER_GRADE_TARGET'},{source:'수업/학습지 모음.md',target:'학생/생활기록부 원본.md',source_grade:2,target_grade:1,reason:'TARGET_GRADE_1'},{source:'안내.md',target:'학생/생활기록부 원본.md',source_grade:2,target_grade:1,reason:'TARGET_GRADE_1'}],
 grade_violation_count:1,grade_violations:[{document:'수업/1단원 개요.md',target:'학생/생활기록부 원본.md',source_grade:2,target_grade:1,reason:'TARGET_GRADE_1'}],grade_warnings:[]};
const records=[{preview_id:key,state:'completed',kind:'structure',created_at:'2026-10-20T11:42:00+00:00',source_root:'/synthetic/수업',backup_root:'/synthetic/Library/Application Support/OmniForge/노트 백업/20261020-2042-OmniForge-노트대치-'+key+'/original',documents:6,link_count:16,create_backup:true,can_rollback:true,can_finish:false},
 {preview_id:'d'.repeat(32),state:'completed',kind:'md',created_at:'2026-10-20T09:10:00+00:00',source_root:'/synthetic/수업',backup_root:'/synthetic/Library/Application Support/OmniForge/노트 백업/20261020-1810-OmniForge-노트대치-ddd/original',documents:3,create_backup:true,can_rollback:false,can_finish:false},
 {preview_id:'e'.repeat(32),state:'rolled_back',kind:'mask',created_at:'2026-10-19T08:00:00+00:00',source_root:'/synthetic/상담',backup_root:'/synthetic/Library/Application Support/OmniForge/노트 백업/20261019-1700-OmniForge-노트대치-eee/original',documents:12,create_backup:true,can_rollback:false,can_finish:false}];
function responses(state){
 return {'GET /api/session':{token:'synthetic-token'},'GET /api/ui/appearance':{mode:state.theme},'POST /api/ui/appearance':b=>({mode:b.mode}),'GET /api/library-queues':{items:[]},
  'POST /api/markdown-batch/rules-list':{items:[],total:0},'POST /api/markdown-batch/jobs':{items:[],has_more:false},
  'GET /api/ai-connections/status':{providers:[],external_requests:[],network:{state:'unknown'}},
  'POST /api/workspace/tools':b=>{if(b.action==='grades/folders')return require('./product_ui.cjs').gradeView(b);
   if(b.action==='drafts/list')return {items:[]};if(b.action==='notes/jobs')return {jobs:[]};if(b.action==='notes/structure-jobs')return {jobs:[]};if(b.action==='notes/mappings')return {mappings:[]};
   if(b.action==='notes/recovery-list')return {records};
   if(b.action==='notes/structure-start')return {scan_job_id:key,state:'completed',phase:'ready',worker_active:false,checked_documents:613,total_documents:613,options:{root:'/synthetic/수업'},result:plan};
   if(b.action==='notes/structure-candidates')return {candidates,total:31,next_offset:null};
   if(b.action==='notes/review'){const omit=new Set(b.excluded_ids||[]),skip=new Set(b.excluded_reasons||[]);const chosen=candidates.filter(c=>!omit.has(c.id)&&!skip.has(c.reason));return {selection_fingerprint:'s',selected_candidate_count:chosen.length,candidates:chosen.slice(0,12)};}
   if(b.action==='notes/structure-start-apply'){state.request=b;return state.job=state.next(b);}
   if(b.action==='notes/structure-status'||b.action==='notes/structure-resume')return state.job;
   if(b.action==='notes/structure-cancel')return state.job;
   if(b.action==='vault/pairs')return {sets:[],recent:[]};throw Error('Unexpected synthetic action '+b.action);}};
}
const base={scan_job_id:key,preview_id:key,options:{root:'/synthetic/수업'},checked_documents:613,total_documents:613};
const done=b=>({...base,save_mode:b.save_mode||'copy',state:'completed',phase:'completed',worker_active:false,resume_allowed:false,transaction_pending:false,
 result:b.save_mode==='replace'?{state:'completed',save_mode:'replace',output_root:'/synthetic/수업',original_backed_up:true,backup:{path:'/synthetic/Library/Application Support/OmniForge/노트 백업/20261020-2042-OmniForge-노트대치-'+key+'/original',registered:true},documents:[{path:'수업/1단원 개요.md'}],link_count:16,new_documents:1}:{output_root:b.output_root+'/노트-사본-x',document_count:613,file_count:640}});
const scenarios={
 '1-folder':{},
 '1-grades':{steps:['grades']},
 '2-grade-excluded':{steps:['candidates','grade-fold']},
 '2-candidates':{steps:['candidates']},
 '3-apply':{steps:['candidates','next']},
 '3-apply-copy':{steps:['candidates','next','copy']},
 '4-running':{steps:['candidates','next','confirm','apply'],next:()=>({...base,save_mode:'replace',state:'running',phase:'staging',worker_active:true,cancel_allowed:true,processed:240,total:640})},
 '5-done':{steps:['candidates','next','confirm','apply'],next:done},
 '5-done-peek':{steps:['candidates','next','confirm','apply','peek2'],next:done},
 '6-commit-stopped':{steps:['candidates','next','confirm','apply'],next:()=>({...base,save_mode:'replace',state:'interrupted',phase:'committing',worker_active:false,resume_allowed:true,transaction_pending:true,processed:0,total:1,error:'NOTE_OPERATIONS_IO_ERROR'})},
 '7-error':{steps:['candidates','next','confirm','apply'],next:()=>({...base,save_mode:'replace',state:'stale',phase:'preparing',worker_active:false,resume_allowed:false,transaction_pending:false,error:'NOTE_OPERATIONS_SOURCE_CHANGED'})},
 '8-restore-points':{steps:['candidates','next','confirm','apply','records'],next:done}};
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
// Geometry: no overlapping boxes, 12px between cards and around panels, nothing touching the tab bar.
const inspect=page=>page.evaluate(()=>{
 const visible=el=>!!el&&el.checkVisibility(),r=el=>el.getBoundingClientRect(),panel=document.getElementById('of-links-panel'),left=document.getElementById('of-links-options'),right=document.getElementById('of-links-results'),steps=document.getElementById('of-links-steps');
 const tabs=document.querySelector('.of-top')?.getBoundingClientRect();
 const cards=[...steps.querySelectorAll(':scope>.of-step-card')].filter(visible).map(el=>({id:el.id,state:el.dataset.state,top:Math.round(r(el).top),bottom:Math.round(r(el).bottom),left:Math.round(r(el).left),right:Math.round(r(el).right)}));
 const cardGaps=cards.slice(1).map((c,i)=>c.top-cards[i].bottom);
 const overlaps=[];
 for(const host of [...steps.querySelectorAll('.of-step-content,.of-step-actions,.of-step-setup,.of-step-state,.of-step-head,#of-links-folder-slot,.of-links-kinds'),left,right]){
  const kids=[...host.children].filter(el=>visible(el)&&r(el).height>0&&getComputedStyle(el).position!=='absolute');
  for(let i=0;i<kids.length;i++)for(let j=i+1;j<kids.length;j++){const a=r(kids[i]),b=r(kids[j]);if(a.left<b.right-1&&b.left<a.right-1&&a.top<b.bottom-1&&b.top<a.bottom-1)overlaps.push((host.id||host.className)+': '+(kids[i].id||kids[i].tagName)+' × '+(kids[j].id||kids[j].tagName));}
 }
 // Buttons and inputs inside a card keep at least 8px from the card border.
 const tight=[];for(const card of steps.querySelectorAll('.of-step-card')){if(!visible(card))continue;const c=r(card);for(const el of card.querySelectorAll('button,input:not([type=checkbox]):not([type=radio]),select,progress')){if(!visible(el)||el.closest('details:not([open])'))continue;const e=r(el);const m=Math.min(e.left-c.left,c.right-e.right,e.top-c.top,c.bottom-e.bottom);if(m<8)tight.push((el.id||el.textContent.trim().slice(0,20))+':'+Math.round(m));}}
 const primary=[...document.querySelectorAll('[data-step-primary=true]')].filter(visible).map(el=>el.textContent.trim());
 const lr=r(left),rr=r(right),pr=r(panel);
 return {cards,cardGaps,overlaps,tight,primary,panelTop:Math.round(lr.top-(tabs?.bottom||0)),rightTop:Math.round(rr.top-(tabs?.bottom||0)),panelSide:Math.round(lr.left-pr.left),panelGap:Math.round(rr.left-lr.right),
  buttons:[...panel.querySelectorAll('button')].filter(visible).map(el=>el.textContent.trim()).filter(Boolean),status:document.getElementById('of-link-plan-state')?.textContent||'',overflow:document.documentElement.scrollWidth>innerWidth,
  stepState:steps.dataset.step+'/'+steps.dataset.phase,restoreRows:[...document.querySelectorAll('#of-mask-recovery .of-note-recovery-record')].filter(visible).map(el=>el.textContent.slice(0,80))};
});
(async()=>{
 fs.mkdirSync(evidence,{recursive:true});
 const browser=await chromium.launch({headless:true,...(process.env.OMNIFORGE_FIXTURE_CHROMIUM?{executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM}:{})});
 const widths=(process.env.OMNIFORGE_CAPTURE_WIDTHS||'1400,1055').split(',').map(Number),themes=(process.env.OMNIFORGE_CAPTURE_THEMES||'light,dark').split(',');
 const report={scope:'product HTML/CSS/JS in headless Chromium with synthetic structure responses; not the installed WKWebView',root,shots:[],failures:[]};
 try{
  for(const theme of themes)for(const width of widths)for(const [name,s] of Object.entries(scenarios)){
   const state={theme,next:s.next||done,job:null,request:null},context=await browser.newContext({viewport:{width,height:900},serviceWorkers:'block',colorScheme:theme}),blocked=[],errors=[];
   await context.addInitScript(mode=>{try{localStorage.setItem('omniforge-theme',mode);}catch(_){}},theme);
   await install(context,responses(state),blocked);const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
   try{
    await page.goto(origin);await page.waitForFunction(()=>window.OmniForgeWorkspaceTools?.snapshot().connected);
    await page.locator('#of-tab-links').click();await page.waitForTimeout(300);
    await page.locator('#of-links-root').fill('/synthetic/수업');await page.locator('#of-links-root').dispatchEvent('change');
    for(const step of s.steps||[]){
     if(step==='candidates'){await page.locator('#of-link-plan-preview').click();await page.locator('#of-link-plan-candidates .of-note-candidate').first().waitFor();}
     if(step==='next'){await page.locator('#of-link-plan-review').click();await page.locator('#of-link-plan-diff article').first().waitFor();}
     if(step==='copy'){await page.locator('#of-links-save-copy').check();await page.locator('#of-link-plan-references').check();await page.locator('#of-link-plan-output').fill('/synthetic/사본');assert.equal(await page.locator('#of-link-plan-references').isChecked(),false);await page.locator('#of-link-plan-references').check();assert.equal(await page.locator('#of-link-plan-apply').isEnabled(),true);}
     if(step==='confirm'){await page.locator('#of-link-plan-references').check();}
     if(step==='apply'){await page.locator('#of-link-plan-apply').click();await page.waitForTimeout(400);}
     if(step==='grades'){await page.locator('#of-links-grades-summary').click();await page.locator('#of-links-grades-folder').waitFor();}
     if(step==='grade-fold'){await page.locator('#of-link-plan-grade-excluded>summary').click();await page.locator('#of-link-plan-grade-excluded').scrollIntoViewIfNeeded();}
     if(step==='peek2'){await page.locator('#of-links-step-2 .of-step-head').click();}
     if(step==='records'){await page.locator('#of-links-show-recovery').click();await page.locator('#of-mask-recovery .of-note-recovery-record').first().waitFor();await page.locator('#of-mask-recovery').scrollIntoViewIfNeeded();}
    }
    await page.waitForTimeout(250);const file=path.join(evidence,`${name}-${width}-${theme}.png`);await page.screenshot({path:file});
    const seen=await inspect(page),entry={name,width,theme,file,blocked,errors,request:state.request,...seen};report.shots.push(entry);if(contrast)entry.contrast=await contrast.audit(page);
    assert.deepEqual(errors,[]);assert.deepEqual(blocked,[]);assert.deepEqual(seen.overlaps,[],'overlap');assert.deepEqual(seen.tight,[],'tight');assert.equal(seen.overflow,false);
    assert.ok(seen.cardGaps.every(g=>g>=12),'card gap '+seen.cardGaps);assert.ok(seen.panelTop>=12,'panel top '+seen.panelTop);assert.ok(seen.panelGap>=12,'panel gap '+seen.panelGap);
    assert.ok(seen.primary.length<=1,'primary '+seen.primary.join('|'));
    if(['1-folder','1-grades','2-grade-excluded','2-candidates','3-apply','3-apply-copy','6-commit-stopped','7-error'].includes(name))assert.equal(seen.primary.length,1,'one primary in '+name);
    if(name==='3-apply'){assert.match(seen.primary[0],/^원본에 적용하기 \(16개 링크\)$/);assert.ok(seen.buttons.every(b=>!/사본 저장 폴더 고르기/.test(b)));}
    if(name==='3-apply-copy')assert.ok(seen.buttons.includes('사본 저장 폴더 고르기'));
    if(name.startsWith('5-done'))assert.equal(state.request.save_mode,'replace');
    if(name==='5-done')assert.equal(state.request.create_backup,true);
    if(name==='8-restore-points')assert.equal(seen.restoreRows.length,3);
    if(name==='1-grades'){assert.equal(await page.locator('#of-links-grades select').count(),3,'this folder and two subfolders');assert.match(await page.locator('#of-links-grades-summary').textContent(),/이 폴더 2등급 \(기본\)/);}
    if(name==='2-grade-excluded'){const text=await page.locator('#of-link-plan-grade-excluded').textContent();assert.match(text,/등급 규칙으로 제외 3개 · 규칙에 어긋나는 기존 링크 1개/);assert.ok(await page.locator('#of-link-plan-candidates .of-grade-badge').count()>=2,'badges on candidates');}
   }catch(e){report.failures.push(`${name}-${width}-${theme}: ${e.message.split('\n')[0]}`);}
   await context.close();
  }
  report.passed=!report.failures.length;
 }finally{await browser.close();fs.writeFileSync(path.join(evidence,'STRUCTURE-APPLY-UI.json'),JSON.stringify(report,null,2)+'\n');}
 if(report.failures.length){console.error(report.failures.join('\n'));process.exit(1);}
 console.log(JSON.stringify({passed:true,shots:report.shots.length}));
})().catch(e=>{console.error(e);process.exit(1)});
