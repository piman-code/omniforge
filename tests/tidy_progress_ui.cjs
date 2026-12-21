/* ① ⑤ 볼트 정리하기의 진행 막대와 [그만두기](2026-11-15)를 실제 화면에서 누른다. 짝은 멈춘 저장의 [이어하기] 창을 열었다 닫아서 연다.
 * 헤드리스 Chromium, 가상 API만(서버·폴더·볼트 없음). 넓은 폭·좁은 폭·다크에서 진행 줄이 카드 안에 들어오는지 잰다.
 * Needs Playwright (NODE_PATH or OMNIFORGE_BROWSER_MODULES) and OMNIFORGE_FIXTURE_CHROMIUM; otherwise SKIPPED, never passed. */
const path=require('node:path'),assert=require('node:assert/strict'),os=require('node:os');
let chromium=null;
if(process.env.OMNIFORGE_FIXTURE_CHROMIUM){
 const modules=process.env.OMNIFORGE_BROWSER_MODULES||'';
 for(const name of ['playwright',path.join(modules,'playwright')]){try{({chromium}=require(name));break;}catch(_){}}
}
if(!chromium){console.log('tidy_progress_ui: SKIPPED (set OMNIFORGE_FIXTURE_CHROMIUM and the Playwright modules)');return;}
const {install,origin,gradeView}=require('./fixtures/product_ui.cjs');
const S='/synthetic/원본/2026 활동',T='/synthetic/볼트/2026 활동',LIB='LIBRARY_MEMORY_BUDGET_EXCEEDED';
const sha=i=>i.toString(16).padStart(2,'0').repeat(32);
const item=(i,extra={})=>({rel:'수업/문서 '+i+'.pdf',ext:'pdf',bytes:10,sha256:sha(i),vault_dir:'수업',status:'new',basis:'no_match',candidates:[],note_name:'문서 '+i+'.md',...extra});
// 남은 문서 40개(0~39) · 다시 하면 될 수 있는 실패 2개(40·41) · 다시 해도 같은 실패 3개(42~44)
const items=[...Array.from({length:40},(_,i)=>item(i)),...[40,41].map(i=>item(i,{last_failure:'VAULT_SYNC_CONVERSION_FAILED',last_failure_reason:LIB})),...[42,43,44].map(i=>item(i,{last_failure:'VAULT_SYNC_CONVERSION_FAILED',last_failure_reason:'PASSWORD_REQUIRED'}))];
const result={fingerprint:'f',settings_version:3,counts:{new:45,exists:9,changed:0,review:0,excluded:0},items,excluded:{groups:{},examples:[]},folders:[],folders_need_review:[],vault_notes_without_source:0,vault_base:'/synthetic/볼트',created_at:'2026-11-11T10:00:00+09:00',mask_names:[]};
const opened={pair_id:'p',source_root:S,target_root:T,vault_base:'/synthetic/볼트',settings_version:3,settings:{folders:{'수업':'2026 활동/수업'},pairs:{},extensions:['pdf'],mask_names:[],mask_body:true,naming:'same'},supported_extensions:['pdf'],default_extensions:['pdf'],folders:[{source:'수업',vault:'수업',status:'same',candidates:[]}],vault_folders:['수업'],document_count:54,excluded_count:0};
const stopped={id:'j',state:'stopped',queue_id:'q',total:54,stop_requested:true,remaining:40,retried:false,conversion:{state:'cancelled',counts:{completed:9,failed:5}},published:Array.from({length:9},(_,i)=>({rel:'수업/끝 '+i+'.pdf',note:'수업/끝 '+i+'.md',attachments:[]})),
 failed:[40,41,42,43,44].map(i=>({rel:'수업/문서 '+i+'.pdf',rel_display:'수업/문서 '+i+'.pdf',error:'VAULT_SYNC_CONVERSION_FAILED',reason:i<42?LIB:'PASSWORD_REQUIRED'})),error:null,resume:{selected:items.slice(0,40).map(i=>i.rel),new_versions:[]}};
function server(){
 const s={starts:[],polls:0,tidy:[],tidyPolls:0,cancelled:false};
 s.table={'GET /api/session':{token:'t'},'GET /api/ui/appearance':{mode:'light'},'POST /api/ui/appearance':b=>({mode:b.mode}),'GET /api/library-queues':{items:[]},
  'GET /api/ai-connections/status':{providers:[],external_requests:[],network:{state:'unknown'}},'POST /api/markdown-batch/rules-list':{items:[],total:0,has_more:false},'POST /api/markdown-batch/jobs':{items:[],has_more:false},
  'POST /api/vault-sync/recent':{last_job:{job_id:'j',state:'stopped',live:true,job:stopped,source_root:S,target_root:T}},'POST /api/vault-sync/open':opened,
  'POST /api/vault-sync/preview':{id:'pv',state:'running',done:0,total:54},'POST /api/vault-sync/preview-status':()=>++s.polls<3?{id:'pv',state:'running',done:18*s.polls,total:54}:{id:'pv',state:'ready',done:54,total:54,result},
  'POST /api/vault-sync/start':b=>{s.starts.push(b);return {...stopped,id:'j2',state:'converting',stop_requested:false,total:b.selected.length,remaining:0,published:[],failed:[],conversion:{state:'running',counts:{}}};},
  'POST /api/vault-sync/status':()=>s.starts.length?{...stopped,id:'j2',state:'converting',stop_requested:false,total:s.starts[0].selected.length,remaining:0,published:[],failed:[],conversion:{state:'running',counts:{completed:1}}}:stopped,
  'POST /api/workspace/tools':b=>{if(b.action==='grades/folders')return gradeView(b);if(b.action==='drafts/list')return {items:[]};if(['notes/jobs','notes/structure-jobs'].includes(b.action))return {jobs:[]};if(b.action==='notes/recovery-list')return {records:[]};if(b.action==='notes/mappings')return {mappings:[]};if(b.action==='folders/favorites')return {paths:[]};
   if(b.action==='notes/vault-tidy-start'){{const {action,...rest}=b;s.tidy.push(rest);}return {job_id:'f'.repeat(32),state:'running',phase:'walk',done:0,total:0};}
   if(b.action==='notes/vault-tidy-status'){s.tidyPolls++;return s.cancelled?{job_id:'f'.repeat(32),state:'cancelled',phase:'notes',done:2400,total:5443,error:'VAULT_TIDY_CANCELLED'}:{job_id:'f'.repeat(32),state:'running',phase:'notes',done:Math.min(5443,800*s.tidyPolls),total:5443};}
   if(b.action==='notes/vault-tidy-cancel'){s.cancelled=true;return {job_id:'f'.repeat(32),state:'running',phase:'notes',done:2400,total:5443};}
   if(b.action==='notes/attachment-check')return {include_attachments:false,attachment_name_matches:0,outside_attachment_count:0};if(b.action.startsWith('vault/'))return {sets:[],recent:[{source:S,target:T}]};throw Error('unexpected '+b.action);}};
 return s;
}
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const box=page=>page.evaluate(()=>{const p=document.getElementById('of-vault-tidy-progress'),card=document.getElementById('of-vault-step-5');if(!p||p.hidden)return {hidden:true,state:document.getElementById('of-vault-step-5-state')?.textContent||''};
 const r=p.getBoundingClientRect(),c=card.getBoundingClientRect(),stop=document.getElementById('of-vault-tidy-stop').getBoundingClientRect();
 return {hidden:false,text:p.textContent,inside:r.left>=c.left-1&&r.right<=c.right+1&&stop.right<=c.right+1&&stop.left>=c.left-1,overflowX:p.scrollWidth-p.clientWidth,bar:p.querySelector('progress').value+'/'+p.querySelector('progress').max,state:document.getElementById('of-vault-step-5-state')?.textContent||''};});
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM}),errors=[],checks=[];
 try{
  for(const [name,width,height,scheme,shot] of [['wide',1095,760,'light',process.env.OMNIFORGE_TIDY_SHOT],['narrow',390,800,'light',''],['dark',1095,760,'dark','']]){
   const s=server();if(scheme==='dark')s.table['GET /api/ui/appearance']={mode:'dark'};
   const context=await browser.newContext({viewport:{width,height},colorScheme:scheme,serviceWorkers:'block'});await install(context,s.table);
   const page=await context.newPage();page.on('pageerror',e=>errors.push(name+': '+e.message));
   await page.goto(origin+'/');await wait(1500);
   // 짝 열기: [이어하기] 창을 열고 준비되면 [취소]. 멈춘 저장과 열린 짝이 남는다.
   await page.evaluate(()=>document.getElementById('of-vault-resume').click());await wait(4500);
   await page.evaluate(()=>document.getElementById('of-vault-resume-cancel').click());await wait(300);
   await page.evaluate(()=>{const c=document.getElementById('of-vault-step-5');c.scrollIntoView();const fix=document.getElementById('of-vault-step-5-fix');if(fix&&!fix.hidden)fix.click();});await wait(200);
   assert.equal(await page.locator('#of-vault-tidy-scope-folder').isChecked(),true,name+': the chosen folder is the default scope');
   await page.evaluate(()=>document.getElementById('of-vault-tidy-preview').click());await wait(1300);
   let v=await box(page);assert.equal(v.hidden,false,name+': progress shows');assert.match(v.text,/노트에서 링크를 찾는 중 · [0-9,]+ \/ 5,443개/);assert.ok(v.inside&&v.overflowX<=0,name+' progress fits '+JSON.stringify(v));
   assert.deepEqual(s.tidy[0],{target_root:T,scope:'folder'});
   if(shot){await page.locator('#of-vault-step-5').screenshot({path:shot});}
   await page.locator('#of-vault-tidy-stop').click();await wait(1200);
   v=await box(page);assert.equal(v.hidden,true,name+': progress closes after the stop');assert.match(v.state,/정리 미리보기를 그만뒀어요\. 파일은 바뀌지 않았어요\./);
   assert.equal(await page.locator('#of-vault-tidy-preview').isDisabled(),false);
   await context.close();checks.push(name+': ⑤ shows n / total notes with a fitting progress line, and [그만두기] stops it and says nothing changed');
  }
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({passed:checks.length,checks,scope:'actual workspace page in headless Chromium with a synthetic API; no server, folder or vault'}));
 }finally{await browser.close();}
})().catch(e=>{console.error(String(e.stack||e).slice(0,3000));process.exit(1);});
