/* ① ⑤ '원본 폴더 구조 따라 맞추기'(1단계, 2026-12-13)를 실제 화면에서 누른다: [구조 미리보기 만들기] → 진행 줄 → 표 네 개.
 * 헤드리스 Chromium, 가상 API만(서버·폴더·볼트 없음). 넓은 폭·좁은 폭·다크에서 구역이 카드 안에 들어오고 글자가 잘리지 않는지 잰다.
 * 이 단계에는 옮기기·지우기 버튼이 없어야 한다.
 * Needs Playwright (NODE_PATH or OMNIFORGE_BROWSER_MODULES) and OMNIFORGE_FIXTURE_CHROMIUM; otherwise SKIPPED, never passed. */
const path=require('node:path'),assert=require('node:assert/strict'),os=require('node:os');
let chromium=null;
if(process.env.OMNIFORGE_FIXTURE_CHROMIUM){
 const modules=process.env.OMNIFORGE_BROWSER_MODULES||'';
 for(const name of ['playwright',path.join(modules,'playwright')]){try{({chromium}=require(name));break;}catch(_){}}
}
if(!chromium){console.log('vault_follow_ui: SKIPPED (set OMNIFORGE_FIXTURE_CHROMIUM and the Playwright modules)');return;}
const {install,origin,gradeView}=require('./fixtures/product_ui.cjs');
const S='/synthetic/원본/2026 활동',T='/synthetic/볼트/2026 활동';
const long='230-연구/2026 (연구회) 고등학교 독서 연구회 운영 협의회 자료 모음/1차 직무연수 강의 자료와 참고 문서';
const plan={counts:{folders:1,moves:2,trash:1,review:2,kept:1,gone:3,source_folders:1},nothing_to_do:false,settings_version:3,created_at:'2026-12-13T10:00:00+09:00',vault_base:'/synthetic/볼트',
 folders:[{from:'220-동아리/2026 (강의) 0401 가상중',to:'220-동아리/2026 (강의) 0401 가상중학교',notes:12}],
 moves:[{note:'수업/계획서.md',to:long+'/계획서.md',basis:'hash',source:long+'/계획서.hwp'},{note:'수업/회의록.md',to:'회의/회의록.md',basis:'name',source:'회의/회의록.hwp',name_taken:true}],
 trash:[{note:'수업/사본/계획서.md',keep:'수업/계획서.md',source:'수업/계획서.hwp'}],
 review:[{note:'수업/명단.md',reason:'name_ambiguous',candidates:['a/명단.pdf','b/명단.pdf']},{note:'옛 노트.md',reason:'no_record',candidates:['회의/옛 노트.md']}],
 kept:[{note:'내 정리/직접 옮긴 노트.md',source:'회의/x.pdf'}],gone:['수업/사라짐 1.md','수업/사라짐 2.md','수업/사라짐 3.md'],source_folders:[{from:'a',to:'b'}]};
const opened={pair_id:'p',source_root:S,target_root:T,vault_base:'/synthetic/볼트',settings_version:3,settings:{folders:{'수업':'2026 활동/수업'},pairs:{},extensions:['pdf'],mask_names:[],mask_body:true,naming:'same'},supported_extensions:['pdf'],default_extensions:['pdf'],folders:[{source:'수업',vault:'수업',status:'same',candidates:[]}],vault_folders:['수업'],document_count:54,excluded_count:0,last_job:null,failure_limits:{},rule_sets:[]};
const stopped={id:'j',state:'stopped',queue_id:'q',total:54,stop_requested:true,remaining:40,retried:false,conversion:{state:'cancelled',counts:{completed:9,failed:0}},published:[],failed:[],error:null,resume:{selected:['수업/문서 1.pdf'],new_versions:[]}};
const item={rel:'수업/문서 1.pdf',ext:'pdf',bytes:10,sha256:'ab'.repeat(32),vault_dir:'수업',status:'new',basis:'no_match',candidates:[],note_name:'문서 1.md'};
const result={fingerprint:'f',settings_version:3,counts:{new:1,exists:9,changed:0,review:0,excluded:0},items:[item],excluded:{groups:{},examples:[]},folders:[],folders_need_review:[],vault_notes_without_source:0,vault_base:'/synthetic/볼트',created_at:'2026-11-11T10:00:00+09:00',mask_names:[]};
function server(mode){
 const s={follow:[],polls:0,cancelled:false,other:[]};
 s.table={'GET /api/session':{token:'t'},'GET /api/ui/appearance':{mode:'light'},'POST /api/ui/appearance':b=>({mode:b.mode}),'GET /api/library-queues':{items:[]},
  'GET /api/ai-connections/status':{providers:[],external_requests:[],network:{state:'unknown'}},'POST /api/markdown-batch/rules-list':{items:[],total:0,has_more:false},'POST /api/markdown-batch/jobs':{items:[],has_more:false},
  'POST /api/vault-sync/recent':{last_job:{job_id:'j',state:'stopped',live:true,job:stopped,source_root:S,target_root:T}},'POST /api/vault-sync/open':opened,
  'POST /api/vault-sync/preview':{id:'pv',state:'ready',done:1,total:1,result},'POST /api/vault-sync/preview-status':{id:'pv',state:'ready',done:1,total:1,result},
  'POST /api/vault-sync/status':stopped,
  'POST /api/vault-sync/follow-preview':b=>{s.follow.push(b);return {id:'f'.repeat(32),state:'running',phase:'scan',done:0,total:0,pair_id:'p',error:null};},
  'POST /api/vault-sync/follow-status':()=>{s.polls++;if(s.cancelled)return {id:'f'.repeat(32),state:'cancelled',phase:'hash',done:10,total:54,error:null};
   if(mode==='slow'||s.polls<2)return {id:'f'.repeat(32),state:'running',phase:'hash',done:Math.min(54,20*s.polls),total:54,error:null};
   return {id:'f'.repeat(32),state:'ready',phase:'plan',done:54,total:54,error:null,result:mode==='empty'?{...plan,counts:{folders:0,moves:0,trash:0,review:0,kept:0,gone:0,source_folders:0},nothing_to_do:true,folders:[],moves:[],trash:[],review:[],kept:[],gone:[]}:plan};},
  'POST /api/vault-sync/follow-cancel':()=>{s.cancelled=true;return {id:'f'.repeat(32),state:'running',phase:'hash',done:10,total:54,error:null};},
  'POST /api/workspace/tools':b=>{if(b.action==='grades/folders')return gradeView(b);if(b.action==='drafts/list')return {items:[]};if(['notes/jobs','notes/structure-jobs'].includes(b.action))return {jobs:[]};if(b.action==='notes/recovery-list')return {records:[]};if(b.action==='notes/mappings')return {mappings:[]};if(b.action==='folders/favorites')return {paths:[]};
   if(b.action==='notes/attachment-check')return {include_attachments:false,attachment_name_matches:0,outside_attachment_count:0};if(b.action.startsWith('vault/'))return {sets:[],recent:[{source:S,target:T}]};s.other.push(b.action);throw Error('unexpected '+b.action);}};
 return s;
}
const wait=ms=>new Promise(r=>setTimeout(r,ms));
// 구역이 카드 안에 들어오는지, 가로로 넘치는 요소가 없는지(표는 자기 상자 안에서만 밀린다), 글자가 한 글자씩 세로로 떨어지지 않는지.
const measure=page=>page.evaluate(()=>{const box=document.getElementById('of-vault-follow'),card=document.getElementById('of-vault-step-5'),c=card.getBoundingClientRect(),b=box.getBoundingClientRect();
 const out=[];for(const el of box.querySelectorAll('p,strong,legend,button,summary,small,.of-vault-follow-table')){if(el.closest('[hidden]'))continue;const r=el.getBoundingClientRect();if(!r.width&&!r.height)continue;if(r.right>c.right+1||r.left<c.left-1)out.push(el.id||el.tagName+':'+el.textContent.slice(0,20));}
 const thin=[];for(const td of box.querySelectorAll('td,th')){const r=td.getBoundingClientRect();if(td.textContent.length>3&&r.width<70)thin.push(td.textContent.slice(0,12));}
 const tables=[...box.querySelectorAll('.of-vault-follow-table')].map(t=>({id:t.id,inner:t.scrollWidth-t.clientWidth}));
 return {inside:b.left>=c.left-1&&b.right<=c.right+1,out,thin,tables,page:document.documentElement.scrollWidth-document.documentElement.clientWidth,text:box.textContent,
  buttons:[...box.querySelectorAll('button')].filter(x=>!x.closest('[hidden]')&&!x.hidden).map(x=>x.textContent)};});
async function openCard(page){
 await page.goto(origin+'/');await wait(1500);
 await page.evaluate(()=>document.getElementById('of-vault-resume').click());await wait(3500);
 await page.evaluate(()=>document.getElementById('of-vault-resume-cancel').click());await wait(300);
 await page.evaluate(()=>{const c=document.getElementById('of-vault-step-5');c.scrollIntoView();const fix=document.getElementById('of-vault-step-5-fix');if(fix&&!fix.hidden)fix.click();});await wait(200);
}
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM}),errors=[],checks=[];
 try{
  for(const [name,width,height,scheme,shot] of [['wide',1095,760,'light',process.env.OMNIFORGE_FOLLOW_SHOT],['narrow',390,800,'light',process.env.OMNIFORGE_FOLLOW_SHOT_NARROW],['dark',1095,760,'dark','']]){
   const s=server('plan');if(scheme==='dark')s.table['GET /api/ui/appearance']={mode:'dark'};
   const context=await browser.newContext({viewport:{width,height},colorScheme:scheme,serviceWorkers:'block'});await install(context,s.table);
   const page=await context.newPage();page.on('pageerror',e=>errors.push(name+': '+e.message));
   await openCard(page);
   assert.equal(await page.locator('#of-vault-follow-preview').isDisabled(),false,name+': the button is ready once the pair is open');
   await page.evaluate(()=>document.getElementById('of-vault-follow-preview').click());await wait(700);
   assert.match(await page.locator('#of-vault-follow-progress').textContent(),/원본 문서를 확인하는 중 · \d+ \/ 54개/,name+': progress');
   await wait(1500);
   const v=await measure(page);
   assert.deepEqual(s.follow[0],{source_root:S,target_root:T});
   assert.match(v.text,/미리보기 · 통째로 옮길 폴더 1개 · 옮길 노트 2개 · 휴지통으로 갈 중복 노트 1개 · 확인이 필요한 노트 2개/);
   for(const text of ['통째로 옮기거나 이름을 바꿀 볼트 폴더','2026 (강의) 0401 가상중학교','내용이 같음','파일 이름이 같음(내용은 바뀜)','옮길 때는 이름 뒤에 번호가 붙어요','같은 이름의 문서가 원본 여러 곳에 있어요','앱이 저장한 기록이 없어','직접 옮겨서 그대로 두는 노트 1개','원본에서 사라진 문서의 노트(지우지 않고 그대로 둬요) 3개'])assert.ok(v.text.includes(text),name+': shows '+text);
   assert.ok(v.inside&&!v.out.length,name+': the block stays inside the card '+JSON.stringify(v.out));
   assert.deepEqual(v.thin,[],name+': no cell squeezed to one letter per line');
   assert.ok(v.page<=0,name+': the page does not scroll sideways ('+v.page+')');
   assert.deepEqual(v.buttons,['구조 미리보기 다시 만들기'],name+': this step has no move or delete button');
   assert.deepEqual(s.other,[]);
   if(shot){await page.setViewportSize({width,height:2600});await wait(200);await page.locator('#of-vault-follow').screenshot({path:shot});}
   await context.close();checks.push(name+': the plan shows as four tables inside the card, nothing overflows, and there is no apply button');
  }
  { // 그만두기와 맞출 것 없음
   const s=server('slow');const context=await browser.newContext({viewport:{width:1095,height:760},serviceWorkers:'block'});await install(context,s.table);
   const page=await context.newPage();page.on('pageerror',e=>errors.push('stop: '+e.message));await openCard(page);
   await page.evaluate(()=>document.getElementById('of-vault-follow-preview').click());await wait(700);
   await page.locator('#of-vault-follow-stop').click();await wait(1200);
   assert.equal(await page.locator('#of-vault-follow-progress').isHidden(),true);
   assert.match(await page.locator('#of-vault-follow-state').textContent(),/구조 미리보기를 그만뒀어요\. 파일은 바뀌지 않았어요\./);
   assert.equal(await page.locator('#of-vault-follow-preview').isDisabled(),false);
   await context.close();checks.push('stop: [그만두기] ends the preview and says nothing changed');
  }
  {
   const s=server('empty');const context=await browser.newContext({viewport:{width:1095,height:760},serviceWorkers:'block'});await install(context,s.table);
   const page=await context.newPage();page.on('pageerror',e=>errors.push('empty: '+e.message));await openCard(page);
   await page.evaluate(()=>document.getElementById('of-vault-follow-preview').click());await wait(2200);
   assert.match(await page.locator('#of-vault-follow-summary').textContent(),/옮기거나 정리할 노트를 찾지 못했어요/);
   assert.equal(await page.locator('.of-vault-follow-table').count(),0);
   await context.close();checks.push('empty: a vault that already matches says so and shows no table');
  }
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({passed:checks.length,checks,scope:'actual workspace page in headless Chromium with a synthetic API; no server, folder or vault'}));
 }finally{await browser.close();}
})().catch(e=>{console.error(String(e.stack||e).slice(0,3000));process.exit(1);});
