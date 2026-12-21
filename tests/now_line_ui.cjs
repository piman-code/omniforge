/* 상단 "지금 하는 일" 한 줄(2026-11-15)을 실제 화면에서 본다: 멈춘 저장 · 도는 저장 · ⑤ 정리 미리보기 · 단계 점.
 * 헤드리스 Chromium, 가상 API만(서버·폴더·볼트 없음). 넓은 폭·좁은 폭·다크에서 한 줄이 넘치지 않는지 잰다.
 * Needs Playwright (NODE_PATH or OMNIFORGE_BROWSER_MODULES) and OMNIFORGE_FIXTURE_CHROMIUM; otherwise SKIPPED, never passed. */
const path=require('node:path'),assert=require('node:assert/strict'),os=require('node:os');
let chromium=null;
if(process.env.OMNIFORGE_FIXTURE_CHROMIUM){
 const modules=process.env.OMNIFORGE_BROWSER_MODULES||'';
 for(const name of ['playwright',path.join(modules,'playwright')]){try{({chromium}=require(name));break;}catch(_){}}
}
if(!chromium){console.log('now_line_ui: SKIPPED (set OMNIFORGE_FIXTURE_CHROMIUM and the Playwright modules)');return;}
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
  'POST /api/vault-sync/cancel':b=>{s.cancels=(s.cancels||0)+1;return {...stopped,id:'j2',state:'converting',stop_requested:true,total:298,remaining:0,published:[],failed:[],conversion:{state:'running',counts:{completed:120}}};},
  'POST /api/vault-sync/status':()=>s.starts.length?{...stopped,id:'j2',state:'converting',stop_requested:false,total:s.starts[0].selected.length,remaining:0,published:[],failed:[],conversion:{state:'running',counts:{completed:1}}}:stopped,
  'POST /api/workspace/tools':b=>{if(b.action==='grades/folders')return gradeView(b);if(b.action==='drafts/list')return {items:[]};if(['notes/jobs','notes/structure-jobs'].includes(b.action))return {jobs:[]};if(b.action==='notes/recovery-list')return {records:[]};if(b.action==='notes/mappings')return {mappings:[]};if(b.action==='folders/favorites')return {paths:[]};
   if(b.action==='notes/vault-tidy-start'){{const {action,...rest}=b;s.tidy.push(rest);}return {job_id:'f'.repeat(32),state:'running',phase:'walk',done:0,total:0};}
   if(b.action==='notes/vault-tidy-status'){s.tidyPolls++;return s.cancelled?{job_id:'f'.repeat(32),state:'cancelled',phase:'notes',done:2400,total:5443,error:'VAULT_TIDY_CANCELLED'}:{job_id:'f'.repeat(32),state:'running',phase:'notes',done:Math.min(5443,800*s.tidyPolls),total:5443};}
   if(b.action==='notes/vault-tidy-cancel'){s.cancelled=true;return {job_id:'f'.repeat(32),state:'running',phase:'notes',done:2400,total:5443};}
   if(b.action==='notes/attachment-check')return {include_attachments:false,attachment_name_matches:0,outside_attachment_count:0};if(b.action.startsWith('vault/'))return {sets:[],recent:[{source:S,target:T}]};throw Error('unexpected '+b.action);}};
 return s;
}
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const line=page=>page.evaluate(()=>{const l=document.getElementById('of-flow-step'),r=l.getBoundingClientRect();const t=id=>{const e=document.getElementById(id);return e&&!e.hidden?e.textContent:'';};
 return {hidden:l.hidden,count:(e=>e&&!e.hidden?e.textContent:'')(document.getElementById('of-flow-step-count')),chip:t('of-now-chip'),step:t('of-now-step'),what:t('of-now-what'),detail:t('of-now-detail'),actions:[...document.querySelectorAll('#of-now-actions>button')].map(b=>b.textContent),
  dots:[...document.querySelectorAll('#of-now-dots>button')].map(b=>(b.getAttribute('aria-current')?'*':'')+(b.dataset.done==='true'?'v':'')+b.textContent),overflow:l.scrollWidth-l.clientWidth,doc:document.documentElement.scrollWidth-innerWidth,
  old:getComputedStyle(document.getElementById('of-global-progress')).display,h:Math.round(r.height)};});
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM}),errors=[],checks=[];
 try{
  for(const [name,width,height,scheme,shot] of [['wide',1095,760,'light',process.env.OMNIFORGE_NOW_SHOT],['narrow',390,800,'light',''],['dark',1095,760,'dark','']]){
   const open=async(prep)=>{const s=server();if(scheme==='dark')s.table['GET /api/ui/appearance']={mode:'dark'};prep?.(s);
    const context=await browser.newContext({viewport:{width,height},colorScheme:scheme,serviceWorkers:'block'});await install(context,s.table);
    const page=await context.newPage();page.on('pageerror',e=>errors.push(name+': '+e.message));await page.goto(origin+'/');await wait(1600);return {s,context,page};};
   // 1) 멈춘 저장: [멈춤] · 4/5 볼트에 저장 · [이어하기]가 먼저, 옛 진행 줄은 숨김
   {const {context,page}=await open();let v=await line(page);
    assert.equal(v.hidden,false);assert.equal(v.chip,'멈춤');assert.equal(v.step,'볼트에 저장');assert.match(v.what,/멈췄어요/);assert.equal(v.actions[0],'이어하기');assert.equal(v.old,'none','the old progress line is hidden');
    assert.deepEqual(v.dots,['v✓','v✓','v✓','*',''],'cards 1-3 done, 4 is where the save stopped; the dots carry no numbers');assert.equal(v.count,'','the line shows no step count: numbers are on the cards only');assert.ok(v.overflow<=0&&v.doc<=0,name+' stopped fits '+JSON.stringify(v));
    await page.locator('#of-now-actions>button',{hasText:'이어하기'}).click();await wait(400);assert.equal(await page.locator('#of-vault-resume-box').count(),1,'[이어하기] in the line opens the same window');
    await context.close();}
   // 1b) 다른 탭(② 개인정보 가리기)에서는 무슨 작업이 멈췄는지 밝힌다: '① 볼트 저장 · 멈췄어요', 버튼도 '① 볼트 저장 이어하기'. 누르면 ①의 같은 창.
   {const {context,page}=await open();await page.locator('#of-tab-mask').click();await wait(500);let v=await line(page);
    assert.equal(v.chip,'멈춤');assert.equal(v.step,'','no ① card number outside ①');assert.match(v.what,/^① 볼트 저장 · 멈췄어요/);assert.deepEqual(v.actions.slice(0,2),['① 볼트 저장 이어하기','① 결과 보기']);
    assert.ok(v.overflow<=0&&v.doc<=0,name+' stopped save named on another tab fits '+JSON.stringify(v));
    await page.locator('#of-now-actions>button',{hasText:'① 볼트 저장 이어하기'}).click();await wait(500);assert.equal(await page.locator('#of-vault-resume-box').count(),1,'it goes to ① and opens the same window');
    v=await line(page);assert.doesNotMatch(v.what,/^① 볼트 저장/,'back in ① the line does not repeat the tab name');
    await context.close();}
   // 2) 도는 저장: [지금] · 숫자 · [멈추기]가 같은 멈추기 요청을 보낸다 · 단계 점 1을 누르면 그 카드로
   {const {s,context,page}=await open(s=>{const running={...s.table['POST /api/vault-sync/recent'].last_job.job,id:'j2',state:'converting',stop_requested:false,total:298,remaining:0,published:[],failed:[],conversion:{state:'running',counts:{completed:120,failed:3},active:[{name:'수업/문서 121.pdf',folder:'수업'}]}};
      s.table['POST /api/vault-sync/recent']={last_job:{job_id:'j2',state:'converting',live:true,job:running,source_root:S,target_root:T}};s.table['POST /api/vault-sync/status']=()=>s.cancels?{...running,stop_requested:true}:running;});
    let v=await line(page);assert.equal(v.chip,'지금');assert.equal(v.step,'볼트에 저장');assert.match(v.what,/^MD로 바꾸는 중 · 120 \/ 298개 · 바꾸지 못한 문서 3개$/);assert.match(v.detail,/수업\/문서 121\.pdf/);
    assert.ok(v.actions.includes('멈추기'));assert.ok(v.overflow<=0&&v.doc<=0,name+' running fits '+JSON.stringify(v));
    if(shot)await page.screenshot({path:shot,clip:{x:0,y:0,width,height:300}});
    await page.locator('#of-now-dots>button').first().click();await wait(700);
    const top=await page.evaluate(()=>document.getElementById('of-vault-step-1').getBoundingClientRect().top);assert.ok(top>=0&&top<height,name+' dot 1 goes to card 1 ('+top+')');
    await page.locator('#of-now-actions>button',{hasText:'멈추기'}).click();await wait(600);assert.equal(s.cancels,1,'[멈추기] in the line sends the same cancel');
    await context.close();}
   // 3) ⑤ 정리 미리보기: [지금] · 5/5 볼트 정리하기 · [그만두기]
   {const {s,context,page}=await open(s=>{s.table['POST /api/workspace/tools']=(orig=>b=>{if(b.action==='notes/vault-tidy-start')return {job_id:'f'.repeat(32),state:'running',phase:'walk',done:0,total:0};
      if(b.action==='notes/vault-tidy-status')return {job_id:'f'.repeat(32),state:'running',phase:'notes',done:1600,total:5443};if(b.action==='notes/vault-tidy-cancel'){s.tidyCancel=(s.tidyCancel||0)+1;return {job_id:'f'.repeat(32),state:'running',phase:'notes',done:1600,total:5443};}return orig(b);})(s.table['POST /api/workspace/tools']);});
    await page.evaluate(()=>document.getElementById('of-vault-resume').click());await wait(4500);await page.evaluate(()=>document.getElementById('of-vault-resume-cancel').click());await wait(300);
    await page.evaluate(()=>document.getElementById('of-vault-tidy-preview').click());await wait(1300);
    let v=await line(page);const old=await page.evaluate(()=>!document.getElementById('of-global-vault').hidden);
    // The line follows what the old progress line had: a stopped save it still showed comes first, otherwise the running ⑤ preview.
    if(old)assert.equal(v.chip,'멈춤',name+' stopped save first');else{assert.equal(v.step,'볼트 정리하기');assert.ok(v.actions.includes('그만두기'));}
    assert.ok(v.overflow<=0&&v.doc<=0,name+' tidy fits '+JSON.stringify(v));
    await context.close();checks.push(name+': the line shows a stopped save ([이어하기] opens the window), a running save with its numbers ([멈추기] sends cancel, a dot goes to its card), a ⑤ preview after resume is cancelled, and fits');}
  }
  // 3b) 멈춘 문서 변환·도는 볼트 저장이 다른 탭(②)에 뜰 때도 작업 이름을 붙인다. 좁은 폭에서도 넘치지 않는다.
  for(const [name,width] of [['wide',1095],['narrow',390]]){
   const s=server();s.table['POST /api/vault-sync/recent']={last_job:null};
   const context=await browser.newContext({viewport:{width,height:760},serviceWorkers:'block'});await install(context,s.table);
   const page=await context.newPage();page.on('pageerror',e=>errors.push('other-tab '+name+': '+e.message));await page.goto(origin+'/');await wait(1600);
   await page.locator('#of-tab-mask').click();await wait(400);
   const send=d=>page.evaluate(d=>document.dispatchEvent(new CustomEvent('omniforge:now-job',{detail:d})),d);
   await send({kind:'convert',shown:true,active:false,canResume:true,canStop:true,label:'멈췄어요',count:'3 / 10개',percent:30,detail:''});await wait(200);
   let v=await line(page);assert.match(v.what,/^문서 변환 · 멈췄어요/);assert.deepEqual(v.actions,['문서 변환 이어하기','문서 변환 멈추기']);assert.ok(v.overflow<=0&&v.doc<=0,name+' convert named on another tab fits '+JSON.stringify(v));
   await send({kind:'vault',shown:true,active:true,resumable:false,canResume:false,canStop:true,label:'MD로 바꾸는 중',count:'MD로 바꾼 문서 1 / 5개',percent:20,detail:'[이어하기]를 누르면 남은 문서만 다시 골라 저장해요.'});await wait(200);
   v=await line(page);assert.match(v.what,/^① 볼트 저장 · MD로 바꾸는 중/);assert.deepEqual(v.actions,['① 저장 카드 보기','① 볼트 저장 멈추기']);assert.match(v.detail,/^\[① 볼트 저장 이어하기\]를 누르면/);
   assert.ok(v.overflow<=0&&v.doc<=0,name+' running save named on another tab fits '+JSON.stringify(v));
   await context.close();}
  checks.push('on another tab a stopped conversion and a running vault save carry their own names on the line and its buttons, wide and narrow');
  // 4) ⑤만 도는 경우(저장 기록 없음): 넓은 폭 하나로 충분
  {const s=server();s.table['POST /api/vault-sync/recent']={last_job:null};
   s.table['POST /api/workspace/tools']=(orig=>b=>{if(b.action==='notes/vault-tidy-start')return {job_id:'f'.repeat(32),state:'running',phase:'walk',done:0,total:0};
     if(b.action==='notes/vault-tidy-status')return {job_id:'f'.repeat(32),state:'running',phase:'notes',done:1600,total:5443};if(b.action==='notes/vault-tidy-cancel'){s.tidyCancel=(s.tidyCancel||0)+1;return {job_id:'f'.repeat(32),state:'cancelled',error:'VAULT_TIDY_CANCELLED'};}
     if(b.action.startsWith('vault/'))return {sets:[],recent:[{source:S,target:T}]};return orig(b);})(s.table['POST /api/workspace/tools']);
   const context=await browser.newContext({viewport:{width:1095,height:760},serviceWorkers:'block'});await install(context,s.table);
   const page=await context.newPage();page.on('pageerror',e=>errors.push('tidy: '+e.message));await page.goto(origin+'/');await wait(1600);
   // ① 카드 안내문 접기: 첫 문장 + [자세히] → 펼치면 [접기]
   const fold=await page.evaluate(()=>{const p=[...document.querySelectorAll('#of-vault-steps .of-step-hint[data-folded=true]')];const b=p[0]?.querySelector('.of-hint-more');const before=p[0]?.querySelector('.of-hint-rest').hidden;b?.click();
     return {count:p.length,before,after:p[0]?.querySelector('.of-hint-rest').hidden,label:b?.textContent,expanded:b?.getAttribute('aria-expanded')};});
   assert.ok(fold.count>=5,'long ① hints are folded: '+JSON.stringify(fold));assert.deepEqual([fold.before,fold.after,fold.label,fold.expanded],[true,false,'접기','true']);
   let v=await line(page);assert.equal(v.chip,'다음');assert.match(v.what,/다음에 누를 곳: 이 폴더로 미리보기/);assert.deepEqual(v.actions,['이 폴더로 미리보기']);
   await page.locator('#of-now-actions>button',{hasText:'이 폴더로 미리보기'}).click();await wait(4500);v=await line(page);assert.match(v.what,/다음에 누를 곳: 볼트에 저장/,'the line follows the next button after a click: '+JSON.stringify(v));
   await page.evaluate(()=>document.getElementById('of-vault-tidy-preview').click());await wait(1300);
   v=await line(page);assert.equal(v.chip,'지금');assert.equal(v.step,'볼트 정리하기');assert.match(v.what,/노트에서 링크를 찾는 중 · 1,600 \/ 5,443개/);assert.ok(v.actions.includes('그만두기'));
   await page.locator('#of-now-actions>button',{hasText:'그만두기'}).click();await wait(900);assert.equal(s.tidyCancel,1);
   await context.close();checks.push('idle: long ① hints fold to their first sentence with [자세히]; the line names the next button and pressing it there does the same as the card; a ⑤ tidy preview shows 5/5 with its numbers and [그만두기]');}
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({passed:checks.length,checks,scope:'actual workspace page in headless Chromium with a synthetic API; no server, folder or vault'}));
 }finally{await browser.close();}
})().catch(e=>{console.error(String(e.stack||e).slice(0,3000));process.exit(1);});
