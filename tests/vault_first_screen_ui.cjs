/* ① 덜어낸 첫 화면(2026-12-03)을 실제 화면에서 본다: 첫 화면에는 카드 하나만 펼쳐져 있고, 두 폴더를 고르면
 * 열기·미리보기가 저절로 이어지며(읽기만), 저장 버튼은 확인창 없이 한 번에 시작하고, 끝나면 이어서 할 일이 보인다.
 * 헤드리스 Chromium, 가상 API만(서버·폴더·볼트 없음). 넓은 폭·좁은 폭·휴대폰 폭·다크에서 겹침·넘침·빛나는 버튼 수를 잰다.
 * Needs Playwright (NODE_PATH or OMNIFORGE_BROWSER_MODULES) and OMNIFORGE_FIXTURE_CHROMIUM; otherwise SKIPPED, never passed.
 * OMNIFORGE_VAULT_FIRST_SHOTS=<dir> 를 주면 단계마다 그림을 남긴다. */
const path=require('node:path'),assert=require('node:assert/strict'),os=require('node:os'),fs=require('node:fs');
let chromium=null;
if(process.env.OMNIFORGE_FIXTURE_CHROMIUM){
 const modules=process.env.OMNIFORGE_BROWSER_MODULES||'';
 for(const name of ['playwright',path.join(modules,'playwright')]){try{({chromium}=require(name));break;}catch(_){}}
}
if(!chromium){console.log('vault_first_screen_ui: SKIPPED (set OMNIFORGE_FIXTURE_CHROMIUM and the Playwright modules)');return;}
const {install,origin,gradeView}=require('./fixtures/product_ui.cjs');
const S='/synthetic/원본/2026 활동',T='/synthetic/볼트/2026 활동';
const sha=i=>i.toString(16).padStart(2,'0').repeat(32);
const item=(i,extra={})=>({rel:'수업/문서 '+i+'.pdf',ext:'pdf',bytes:10,sha256:sha(i),vault_dir:'수업',status:'new',basis:'no_match',candidates:[],note_name:'문서 '+i+'.md',...extra});
const items=[...Array.from({length:6},(_,i)=>item(i)),item(6,{status:'exists',basis:'sha256',note:'수업/문서 6.md'})];
const result={fingerprint:'f',settings_version:1,counts:{new:6,exists:1,changed:0,review:0,excluded:0},items,excluded:{groups:{},examples:[]},folders:[],folders_need_review:[],vault_notes_without_source:0,vault_base:'/synthetic/볼트',created_at:'2026-12-03T10:00:00+09:00',mask_names:[]};
const opened={pair_id:'p',source_root:S,target_root:T,vault_base:'/synthetic/볼트',settings_version:1,settings:{folders:{},pairs:{},extensions:['pdf'],mask_names:[],mask_body:true,naming:'same'},supported_extensions:['pdf'],default_extensions:['pdf'],folders:[{source:'수업',vault:'수업',status:'same',candidates:[]}],vault_folders:['수업'],document_count:7,excluded_count:0};
const job=(state,extra={})=>({id:'j',state,queue_id:'q',total:6,stop_requested:false,remaining:0,retried:false,conversion:{state:state==='finished'?'finished':'running',counts:{completed:state==='finished'?6:2}},published:state==='finished'?items.slice(0,6).map(i=>({rel:i.rel,note:'수업/'+i.note_name,attachments:[]})):[],failed:[],error:null,...(state==='finished'?{obsidian:{openable:true,reason:null}}:{}),...extra});
function server(){
 const s={calls:[],picks:[S,T],starts:[],finish:false};
 const seen=(name,f)=>b=>{s.calls.push(name);return f(b);};
 s.table={'GET /api/session':{token:'t'},'GET /api/ui/appearance':{mode:'light'},'POST /api/ui/appearance':b=>({mode:b.mode}),'GET /api/library-queues':{items:[]},
  'GET /api/ai-connections/status':{providers:[],external_requests:[],network:{state:'unknown'}},'POST /api/markdown-batch/rules-list':{items:[],total:0,has_more:false},'POST /api/markdown-batch/jobs':{items:[],has_more:false},
  'POST /api/markdown/pick-folder':()=>({path:s.picks.shift()||''}),
  'POST /api/vault-sync/recent':{last_job:null},'POST /api/vault-sync/open':seen('open',()=>opened),
  'POST /api/vault-sync/preview':seen('preview',()=>({id:'a'.repeat(32),state:'ready',done:7,total:7,result})),'POST /api/vault-sync/preview-status':seen('preview-status',()=>({id:'a'.repeat(32),state:'ready',done:7,total:7,result})),
  'POST /api/vault-sync/save':seen('save',()=>({pair_id:'p',settings_version:2})),
  'POST /api/vault-sync/start':seen('start',b=>{s.starts.push(b);return job('converting');}),'POST /api/vault-sync/status':()=>job(s.finish?'finished':'converting'),
  'POST /api/workspace/tools':b=>{if(b.action==='grades/folders')return gradeView(b);if(b.action==='drafts/list')return {items:[]};if(['notes/jobs','notes/structure-jobs'].includes(b.action))return {jobs:[]};if(b.action==='notes/recovery-list')return {records:[]};if(b.action==='notes/mappings')return {mappings:[]};if(b.action==='folders/favorites')return {paths:[]};if(b.action==='folders/last')return {path:''};if(b.action==='folders/last-save')return {saved:true};
   if(b.action==='notes/attachment-check')return {include_attachments:false,attachment_name_matches:0,outside_attachment_count:0};if(b.action.startsWith('vault/'))return {sets:[],recent:[]};throw Error('unexpected '+b.action);}};
 return s;
}
const wait=ms=>new Promise(r=>setTimeout(r,ms));
// 화면에서 재는 것: 카드 본문이 보이는지, 빛나는 버튼, 누를 수 있는 것의 수, ①의 줄끼리 겹침, 가로 넘침, 글자가 잘린 버튼.
const measure=page=>page.evaluate(()=>{
 const shown=e=>{if(!e||e.closest('[hidden]'))return false;const r=e.getBoundingClientRect(),c=getComputedStyle(e);return r.width>0&&r.height>0&&c.visibility!=='hidden'&&c.display!=='none';};
 const panel=document.getElementById('of-vault-panel'),box=e=>{const r=e.getBoundingClientRect();return [Math.round(r.left),Math.round(r.top),Math.round(r.right),Math.round(r.bottom)];};
 const hit=(a,b)=>!(a[2]<=b[0]+1||b[2]<=a[0]+1||a[3]<=b[1]+1||b[3]<=a[1]+1);
 const rows=[...document.getElementById('of-vault-step-1-content').children].filter(shown).map(e=>({id:e.id||e.className,box:box(e)}));
 const clash=[];for(let i=0;i<rows.length;i++)for(let j=i+1;j<rows.length;j++)if(hit(rows[i].box,rows[j].box))clash.push(rows[i].id+' × '+rows[j].id);
 const controls=[...panel.querySelectorAll('button,input,select,summary,a[href]')].filter(shown),p=panel.getBoundingClientRect();
 const folders=[...document.querySelectorAll('#of-vault-step-1-content>.of-vault-folder')].map(box);
 return {bodies:[1,2,3,4,5].map(k=>shown(document.getElementById('of-vault-step-'+k+'-body'))),states:[1,2,3,4,5].map(k=>document.getElementById('of-vault-step-'+k).dataset.state),
  next:[...panel.querySelectorAll('[data-vault-next=true]')].filter(shown).map(e=>e.id),primary:[...panel.querySelectorAll('button.of-primary')].filter(shown).map(e=>e.id),
  controls:controls.length,clash,folders,sums:[2,3,4,5].map(k=>document.getElementById('of-vault-step-'+k+'-summary').textContent),toggles:[1,2,3,4,5].map(k=>{const f=document.getElementById('of-vault-step-'+k+'-fix');return shown(f)?f.textContent:'';}),
  outside:controls.filter(e=>{const r=e.getBoundingClientRect();return r.left<p.left-1||r.right>p.right+1;}).map(e=>e.id||e.textContent),
  cut:controls.filter(e=>e.tagName==='BUTTON'&&e.scrollWidth>e.clientWidth+1).map(e=>e.id||e.textContent),
  wide:panel.scrollWidth-panel.clientWidth,doc:document.documentElement.scrollWidth-innerWidth,dialog:!!document.querySelector('#of-vault-confirm-go'),
  text:id=>'',startText:document.getElementById('of-vault-start').textContent,detail:document.getElementById('of-vault-start-detail').textContent,after:[...document.querySelectorAll('#of-vault-after>button')].filter(shown).map(e=>e.textContent)};});
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM}),errors=[],checks=[],counts={};
 const shots=process.env.OMNIFORGE_VAULT_FIRST_SHOTS||'';if(shots)fs.mkdirSync(shots,{recursive:true});
 try{
  for(const [name,width,height,scheme] of [['wide',1400,900,'light'],['narrow',1055,900,'light'],['phone',390,800,'light'],['dark',1055,900,'dark']]){
   const s=server();if(scheme==='dark')s.table['GET /api/ui/appearance']={mode:'dark'};
   const context=await browser.newContext({viewport:{width,height},colorScheme:scheme,serviceWorkers:'block'});const fixture=await install(context,s.table);
   const page=await context.newPage();page.on('pageerror',e=>errors.push(name+': '+e.message));await page.goto(origin+'/');await wait(1600);
   const shot=async step=>{if(shots)await page.screenshot({path:path.join(shots,name+'-'+step+'.png')});};
   const fits=(v,step)=>{assert.deepEqual(v.clash,[],name+' '+step+': rows of ① overlap');assert.deepEqual(v.outside,[],name+' '+step+': a control leaves the panel');assert.deepEqual(v.cut,[],name+' '+step+': a button label is cut');assert.ok(v.wide<=0&&v.doc<=0,name+' '+step+': sideways scroll '+JSON.stringify([v.wide,v.doc]));};
   // 1) 첫 화면: 카드 하나만 펼침, 빛나는 버튼 하나(원본 폴더 고르기), 접힌 카드는 한 줄 설명과 [보기]
   let v=await measure(page);await shot('1-first');
   assert.deepEqual(v.bodies,[true,false,false,false,false],name+': only the first card is open');assert.deepEqual(v.next,['of-vault-pick-source'],name+': one glowing button');
   assert.deepEqual(v.toggles,['','보기','보기','보기','보기']);assert.deepEqual(v.sums,['폴더를 고르면 자동으로 맞춰요','폴더를 고르면 자동으로 만들어요','미리보기에서 고른 문서를 넣어요','저장과 따로 쓸 수 있어요']);
   assert.deepEqual(v.primary,['of-vault-open-preview'],name+': one strong button on the first screen');assert.equal(await page.locator('#of-vault-open').count(),0,'no separate [열기]');
   assert.ok(v.controls<=14,name+': the first screen keeps few things to press: '+v.controls);counts[name]=v.controls;fits(v,'first');
   // 2026-12-26(파이맨 결정): 1100px부터 ①은 좌우 두 칸이고 왼쪽 칸이 좁아 두 폴더 상자는 위아래로 쌓인다. 그 사이(1055~1099px)에서만 나란히 선다.
   if(width>=1055&&width<1100)assert.ok(v.folders.length===2&&v.folders[0][1]===v.folders[1][1]&&v.folders[0][2]<=v.folders[1][0],name+': the two folder boxes sit side by side '+JSON.stringify(v.folders));
   else assert.ok(v.folders.length===2&&v.folders[0][3]<=v.folders[1][1],name+': the two folder boxes stack in the narrow left column and on a phone '+JSON.stringify(v.folders));
   // ⑤는 폴더를 고르기 전에도 [보기]로 펼쳐진다(저장과 따로 쓰는 칸)
   await page.locator('#of-vault-step-5-fix').click();await wait(200);v=await measure(page);assert.equal(v.bodies[4],true,name+': ⑤ opens on its own');assert.equal(v.toggles[4],'접기');
   await page.locator('#of-vault-step-5-fix').click();await wait(200);
   // 2) 두 폴더를 고르면 열기 → 미리보기가 저절로(읽기만). 저장·시작 요청은 없다. 폴더는 앱의 폴더 고르기 창([다른 폴더 찾아보기…])을 거쳐 고른다.
   await page.locator('#of-vault-pick-source').click();await wait(500);await page.locator('#of-favorite-browse').click();await wait(500);assert.deepEqual(s.calls,[],name+': one folder alone reads nothing');
   v=await measure(page);assert.deepEqual(v.next,['of-vault-pick-target']);
   await page.locator('#of-vault-pick-target').click();await wait(500);await page.locator('#of-favorite-browse').click();await wait(1500);
   assert.deepEqual(s.calls.slice(0,2),['open','preview'],name+': the second folder opens and previews on its own');assert.ok(!s.calls.includes('save')&&!s.calls.includes('start'),name+': reading only');
   v=await measure(page);await shot('2-preview');
   assert.deepEqual(v.states.slice(0,4),['done','done','now','later']);assert.deepEqual(v.bodies,[false,false,true,true,false],name+': the preview and the save card are open');assert.deepEqual(v.next,['of-vault-start'],name+': the save button is the one glowing button');
   assert.equal(v.startText,'선택한 6개 볼트에 저장');assert.equal(v.detail,'새 문서 6개 · 새 판 0개 · 누르면 바로 시작해요');fits(v,'preview');
   // 3) 저장 버튼: 확인창 없이 한 번에 시작
   await page.locator('#of-vault-start').click();await wait(600);v=await measure(page);
   assert.equal(v.dialog,false,name+': no confirmation window');assert.equal(s.starts.length,1);assert.equal(s.starts[0].selected.length,6);assert.equal(s.starts[0].preview_id,'a'.repeat(32));await shot('3-saving');
   // 4) 끝난 뒤: 이어서 할 일. Obsidian이 아는 볼트면 [Obsidian에서 열기]가 맨 앞(2026-12-04). ⑤로 가는 버튼은 ⑤를 펼친다.
   s.finish=true;await wait(2200);v=await measure(page);await shot('4-done');
   assert.deepEqual(v.after,['Obsidian에서 열기','볼트 폴더 열기','② 개인정보 가리기로','흩어진 그림·첨부 모으기'],name+': ways on after the save');
   await page.locator('#of-vault-job details.of-vault-more>summary').click();await wait(200);v=await measure(page);fits(v,'done with the saved notes open');assert.equal(await page.locator('#of-vault-job .of-vault-note-open').count(),6,name+': one [열기] per saved note');await shot('5-notes');assert.equal(v.bodies[4],false);fits(v,'done');
   await page.locator('#of-vault-after-tidy').click();await wait(400);v=await measure(page);assert.equal(v.bodies[4],true,name+': the way on opens ⑤');
   await page.locator('#of-vault-after-mask').click();await wait(400);assert.equal(await page.locator('#of-tab-mask').getAttribute('aria-selected'),'true',name+': the other way on goes to ②');
   assert.deepEqual(fixture.blocked,[],name+': nothing left the fixture');
   await context.close();checks.push(name+': one open card and one glowing button first; two folders open and preview on their own; the save starts without a window; ways on after it; nothing overlaps or runs off');
  }
  assert.deepEqual(errors,[]);
 }finally{await browser.close();}
 console.log(JSON.stringify({passed:checks.length,checks,first_screen_controls:counts,scope:'product HTML/CSS/JS in headless Chromium with synthetic APIs; no server, folders, vault or installed app'}));
})().catch(e=>{console.error(e);process.exit(1);});
