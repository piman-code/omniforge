/* ① 볼트 동기화의 [이어하기] 팝업(2026-11-11)을 실제 화면에서 누른다: 멈춘 저장 → [이어하기] → 창 하나에서 남은 문서 확인 → 저장.
 * 헤드리스 Chromium, 가상 API만(서버·폴더·볼트 없음). 넓은 폭·좁은 폭·다크에서 창이 화면 안에 들어오는지도 잰다.
 * Needs Playwright (NODE_PATH or OMNIFORGE_BROWSER_MODULES) and OMNIFORGE_FIXTURE_CHROMIUM; otherwise SKIPPED, never passed. */
const path=require('node:path'),assert=require('node:assert/strict'),os=require('node:os');
let chromium=null;
if(process.env.OMNIFORGE_FIXTURE_CHROMIUM){
 const modules=process.env.OMNIFORGE_BROWSER_MODULES||'';
 for(const name of ['playwright',path.join(modules,'playwright')]){try{({chromium}=require(name));break;}catch(_){}}
}
if(!chromium){console.log('resume_popup_ui: SKIPPED (set OMNIFORGE_FIXTURE_CHROMIUM and the Playwright modules)');return;}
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
 const s={starts:[],polls:0};
 s.table={'GET /api/session':{token:'t'},'GET /api/ui/appearance':{mode:'light'},'POST /api/ui/appearance':b=>({mode:b.mode}),'GET /api/library-queues':{items:[]},
  'GET /api/ai-connections/status':{providers:[],external_requests:[],network:{state:'unknown'}},'POST /api/markdown-batch/rules-list':{items:[],total:0,has_more:false},'POST /api/markdown-batch/jobs':{items:[],has_more:false},
  'POST /api/vault-sync/recent':{last_job:{job_id:'j',state:'stopped',live:true,job:stopped,source_root:S,target_root:T}},'POST /api/vault-sync/open':opened,
  'POST /api/vault-sync/preview':{id:'pv',state:'running',done:0,total:54},'POST /api/vault-sync/preview-status':()=>++s.polls<3?{id:'pv',state:'running',done:18*s.polls,total:54}:{id:'pv',state:'ready',done:54,total:54,result},
  'POST /api/vault-sync/start':b=>{s.starts.push(b);return {...stopped,id:'j2',state:'converting',stop_requested:false,total:b.selected.length,remaining:0,published:[],failed:[],conversion:{state:'running',counts:{}}};},
  'POST /api/vault-sync/status':()=>s.starts.length?{...stopped,id:'j2',state:'converting',stop_requested:false,total:s.starts[0].selected.length,remaining:0,published:[],failed:[],conversion:{state:'running',counts:{completed:1}}}:stopped,
  'POST /api/workspace/tools':b=>{if(b.action==='grades/folders')return gradeView(b);if(b.action==='drafts/list')return {items:[]};if(['notes/jobs','notes/structure-jobs'].includes(b.action))return {jobs:[]};if(b.action==='notes/recovery-list')return {records:[]};if(b.action==='notes/mappings')return {mappings:[]};if(b.action==='folders/favorites')return {paths:[]};
   if(b.action==='notes/attachment-check')return {include_attachments:false,attachment_name_matches:0,outside_attachment_count:0};if(b.action.startsWith('vault/'))return {sets:[],recent:[{source:S,target:T}]};throw Error('unexpected '+b.action);}};
 return s;
}
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const fit=page=>page.evaluate(()=>{const s=document.querySelector('#of-vault-resume-box')?.closest('section');if(!s||document.getElementById('of-overlay').hidden)return null;const r=s.getBoundingClientRect(),box=document.getElementById('of-vault-resume-box');
 return {inside:r.left>=0&&r.top>=0&&r.right<=innerWidth&&r.bottom<=innerHeight,overflowX:Math.max(s.scrollWidth-s.clientWidth,box.scrollWidth-box.clientWidth),title:document.getElementById('of-dialog-title').textContent,text:box.textContent};});
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM}),errors=[],checks=[];
 try{
  for(const [name,width,height,scheme,shot] of [['wide',1095,760,'light',process.env.OMNIFORGE_RESUME_SHOT],['narrow',390,800,'light',''],['dark',1095,760,'dark','']]){
   const s=server();if(scheme==='dark')s.table['GET /api/ui/appearance']={mode:'dark'};
   const context=await browser.newContext({viewport:{width,height},colorScheme:scheme,serviceWorkers:'block'});await install(context,s.table);
   const page=await context.newPage();page.on('pageerror',e=>errors.push(name+': '+e.message));
   await page.goto(origin+'/');await wait(1500);
   // 위쪽 줄의 [이어하기](좁은 폭에서는 4단계의 버튼): 창이 바로 뜨고 진행을 보인다
   await page.evaluate(wide=>document.getElementById(wide?'of-global-vault-resume':'of-vault-resume').click(),name!=='narrow');await wait(250);
   let v=await fit(page);assert.ok(v,name+': the window is open');assert.equal(v.title,'이어하기 · 준비하는 중');assert.match(v.text,/지금의 원본과 볼트를 다시 살펴보는 중이에요/);assert.ok(v.inside&&v.overflowX<=0,name+' preparing fits '+JSON.stringify(v));
   await wait(4200);v=await fit(page);assert.equal(v.title,'이어하기');assert.match(v.text,/남은 문서 40개/);assert.match(v.text,/지난번에 실패한 문서 2개도 다시 해 보기.*나머지 3개는 암호·스캔 문서처럼 다시 해도 같아서 넣지 않아요\./);
   assert.ok(v.inside&&v.overflowX<=0,name+' ready fits '+JSON.stringify(v));assert.equal((await page.locator('#of-vault-resume-go').innerText()).trim(),'40개 이어서 저장');
   if(shot)await page.screenshot({path:shot});
   await page.locator('#of-vault-resume-retry').check();await wait(150);assert.equal((await page.locator('#of-vault-resume-go').innerText()).trim(),'42개 이어서 저장');
   await page.locator('#of-vault-resume-go').click();await wait(700);
   assert.equal(await page.locator('#of-overlay').isHidden(),true);assert.equal(s.starts.length,1);assert.equal(s.starts[0].selected.length,42);assert.deepEqual([...s.starts[0].retry].sort(),['수업/문서 40.pdf','수업/문서 41.pdf']);
   assert.match(await page.locator('#of-vault-job').innerText(),/MD로 바꾸는 중/);
   await context.close();checks.push(name+': [이어하기] opens one window that fits, shows 40 left and 2 worth retrying, and its button starts exactly those');
  }
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({passed:checks.length,checks,scope:'actual workspace page in headless Chromium with a synthetic API; no server, folder or vault'}));
 }finally{await browser.close();}
})().catch(e=>{console.error(String(e.stack||e).slice(0,3000));process.exit(1);});
