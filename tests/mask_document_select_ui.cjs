/* ② 개인정보 가리기 · ② 카드 맨 위의 ‘가릴 노트’ 목록(mask_documents.js, 2026-12-10)을 실제 화면에서 누른다:
 * 폴더를 고르면 노트가 보이고(기본 전체 선택), 고른 노트만 미리보기 요청에 실리며, 쪽을 넘기거나 이름으로 찾아도
 * 선택이 유지되고, 하나도 안 고르면 요청하지 않고, 노트 파일을 끌어다 놓으면 그 노트만 고른 채로 열린다.
 * 앞부분은 모델만(브라우저 없이) 확인한다. 화면 부분은 헤드리스 Chromium, 가상 API만(서버·폴더 없음).
 * Needs Playwright (NODE_PATH or OMNIFORGE_BROWSER_MODULES) and OMNIFORGE_FIXTURE_CHROMIUM; otherwise SKIPPED, never passed. */
const path=require('node:path'),fs=require('node:fs'),assert=require('node:assert/strict'),os=require('node:os');
const base=process.argv[2]||path.resolve(__dirname,'../src/omniforge/web_static');
const {model:m}=require(path.resolve(base,'mask_documents.js')),checks=[];

// ---- model
let sel=m.fresh();assert.equal(m.chosen(sel,5),5);assert.deepEqual(m.payload(sel),{all:true,ids:[],excluded_ids:[]});
sel=m.toggle(sel,'a',false,5);assert.deepEqual(m.payload(sel),{all:true,ids:[],excluded_ids:['a']});assert.equal(m.chosen(sel,5),4);assert.equal(m.isOn(sel,'a'),false);assert.equal(m.isOn(sel,'b'),true);
sel=m.toggle(sel,'a',true,5);assert.deepEqual(m.payload(sel),{all:true,ids:[],excluded_ids:[]});
sel={all:false,picked:new Set()};assert.equal(m.issue(sel,5),'가릴 노트를 하나 이상 고르세요.');assert.equal(m.issue(sel,0),'');
sel=m.toggle(sel,'a',true,2);assert.deepEqual(m.payload(sel),{all:false,ids:['a'],excluded_ids:[]});
sel=m.toggle(sel,'b',true,2);assert.deepEqual(m.payload(sel),{all:true,ids:[],excluded_ids:[]},'every note picked one by one is the whole folder');
sel=m.toggle(m.toggle(m.fresh(),'a',false,2),'b',false,2);assert.deepEqual(m.payload(sel),{all:false,ids:[],excluded_ids:[]},'every note left out is an empty choice');
assert.deepEqual(m.payload(m.fromPayload({all:false,ids:['x'],excluded_ids:[]})),{all:false,ids:['x'],excluded_ids:[]});
assert.deepEqual(m.payload(m.fromPayload({all:true})),{all:true,ids:[],excluded_ids:[]});assert.deepEqual(m.payload(m.fromPayload(null)),{all:true,ids:[],excluded_ids:[]});
assert.equal(m.countText(m.fresh(),12,12,''),'노트 12개 모두 선택');assert.equal(m.countText({all:false,picked:new Set(['a'])},12,3,'상담'),'12개 중 1개 선택 · ‘상담’ 3개 찾음');
assert.match(m.issue({all:false,picked:new Set(Array.from({length:m.LIMIT+1},(_,i)=>String(i)))},20000),/10,000개까지/);
checks.push('model: the shorter list is kept, an empty choice is named, a saved choice comes back');
const html=fs.readFileSync(path.join(base,'workspace.html'),'utf8'),web=fs.readFileSync(path.join(base,'../web.py'),'utf8');
assert.ok(html.includes('<script src="/mask_documents.js" defer></script><script src="/note_operations.js" defer>'),'loaded before the step cards');
assert.ok(web.includes('"/mask_documents.js"'),'static allow-list');assert.ok(web.includes('documents|discard|preview'),'discard route');
checks.push('workspace.html loads mask_documents.js and web.py serves it');

let chromium=null;
if(process.env.OMNIFORGE_FIXTURE_CHROMIUM){
 const modules=process.env.OMNIFORGE_BROWSER_MODULES||'';
 for(const name of ['playwright',path.join(modules,'playwright')]){try{({chromium}=require(name));break;}catch(_){}}
}
if(!chromium){console.log('mask_document_select_ui: SKIPPED (set OMNIFORGE_FIXTURE_CHROMIUM and the Playwright modules)');return;}
const {install,origin,gradeView}=require('./fixtures/product_ui.cjs');
const F='/synthetic/상담 노트',BIG='/synthetic/큰 폴더';
const id=n=>n.toString(16).padStart(32,'0');
const folders={[F]:['김가상 상담.md','이허구 상담.md','기록/학급일지.md'].map((name,i)=>({id:id(i+1),name,bytes:1200*(i+1)})),
 [BIG]:Array.from({length:230},(_,i)=>({id:id(1000+i),name:'노트-'+String(i).padStart(3,'0')+'.md',bytes:100}))};
function server(){
 const s={seq:0,scopes:{},previews:[],discarded:[],opens:0,last:null};
 const job=(rules,scope,selection)=>{const docs=s.scopes[scope]||[],n=selection?.all===false?selection.ids.length:docs.length-(selection?.excluded_ids?.length||0);
  return {id:String(++s.seq).padStart(32,'0'),state:'preview_ready',rules,input_root:Object.keys(folders).find(k=>folders[k]===docs)||F,scope_id:scope,scope_total:docs.length,selection:selection||{all:true},fingerprint:'f'.repeat(64),included_matches:1,excluded_matches:0,total_matches:1,matches:1,changed_documents:1,checked_documents:n,selected_documents:n,documents:n,counts_complete:true,preview_editable:true,resume_allowed:false,worker_active:false,cancel_pending:false,save_mode:'legacy',suffix:'',recursive:true,protect_syntax:true};};
 s.table={
  'GET /api/session':{token:'synthetic-token'},'GET /api/ui/appearance':{mode:'light'},'POST /api/ui/appearance':b=>({mode:b.mode}),'GET /api/library-queues':{items:[]},
  'GET /api/ai-connections/status':{providers:[],external_requests:[],network:{state:'unknown'}},
  'POST /api/markdown-batch/rules-list':{items:[],total:0,has_more:false},'POST /api/markdown-batch/jobs':{items:[],has_more:false},
  'POST /api/markdown-batch/open':b=>{const key='5'+String(++s.opens).padStart(31,'0'),docs=folders[b.input_root]||[];s.scopes[key]=docs;return {id:key,scope_id:key,input_root:b.input_root,total:docs.length,document_count:docs.length,recursive:true,documents:docs.slice(0,100)};},
  'POST /api/markdown-batch/documents':b=>{const all=s.scopes[b.scope_id]||[],q=(b.query||'').toLowerCase(),hit=q?all.filter(d=>d.name.toLowerCase().includes(q)):all,items=hit.slice(b.offset,b.offset+b.limit);
   return {items,total:hit.length,scope_total:all.length,offset:b.offset,limit:b.limit,has_more:b.offset+items.length<hit.length};},
  'POST /api/markdown-batch/discard':b=>{s.discarded.push(b.scope_id);return {discarded:true};},
  'POST /api/markdown-batch/preview':b=>{s.previews.push(b.selection);s.last=job(b.rules,b.scope_id,b.selection);return s.last;},'POST /api/markdown-batch/status':()=>s.last,
  'POST /api/markdown-batch/matches':{items:[{id:'8'.repeat(32),name:'김가상 상담.md',line:1,operation:'mask',pattern_kind:'phone',before:'010-0000-0000',replacement:'010-****-****',snippet_match_offset:0,snippet_match_length:13}],total:1},
  'POST /api/markdown-batch/cancel':{},
  'POST /api/workspace/tools':b=>{
   if(b.action==='grades/folders')return gradeView(b);if(b.action==='drafts/list')return {items:[]};if(['notes/jobs','notes/structure-jobs'].includes(b.action))return {jobs:[]};if(b.action==='notes/recovery-list')return {records:[]};if(b.action==='notes/mappings')return {mappings:[]};if(b.action==='folders/favorites')return {paths:[]};
   if(b.action==='folders/recent')return {items:[]};if(b.action==='folders/recent-add')return {items:[]};
   if(b.action==='notes/attachment-check')return {include_attachments:false,attachment_name_matches:0,outside_attachment_count:0};if(b.action==='vault/pairs')return {sets:[],recent:[]};
   throw Error('unexpected '+b.action);}};
 return s;
}
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const seen=page=>page.evaluate(()=>{const box=document.getElementById('of-mask-docs'),q=s=>box.querySelector(s);
 return {shown:!box.hidden&&box.getClientRects().length>0,open:box.open,inStep:!!box.closest('[data-step],.of-step-card,section'),count:q('#of-mask-docs-count').textContent,all:q('#of-mask-docs-all').checked,mixed:q('#of-mask-docs-all').indeterminate,
  rows:[...box.querySelectorAll('#of-mask-docs-list li')].map(li=>({name:li.querySelector('.of-mask-docs-name')?.textContent||li.textContent,on:li.querySelector('input')?.checked??null,off:li.querySelector('input')?.disabled??null})),
  range:q('#of-mask-docs-range').textContent,cardSum:document.getElementById('of-step-1-summary')?.textContent||'',status:q('#of-mask-docs-status').textContent,notice:document.getElementById('of-selection').textContent,job:window.OmniForgeWorkspaceTools.batchSnapshot('mask').job?.id||''};});
const choose=(page,folder)=>page.evaluate(f=>window.OmniForgeWorkspaceTools.chooseFolderPath('mask',f),folder);
const tick=(page,i)=>page.locator('#of-mask-docs-list li input').nth(i).click();
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM}),errors=[];
 try{
  const s=server(),context=await browser.newContext({viewport:{width:1280,height:1000},serviceWorkers:'block'}),fixture=await install(context,s.table);
  const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
  await page.goto(origin+'/');await wait(1200);await page.locator('#of-tab-mask').click();await wait(500);
  let v=await seen(page);assert.equal(v.shown,false,'no list before a folder is chosen');
  // 1. 폴더를 고르면 노트가 보이고 모두 체크돼 있다
  await choose(page,F);await wait(700);v=await seen(page);
  assert.equal(v.shown,true);assert.equal(v.count,'노트 3개 모두 선택');assert.equal(v.open,false,'folded to one line while every note is chosen');
  await page.locator('#of-mask-docs-title').click();await wait(200);v=await seen(page);assert.equal(v.open,true);assert.equal(v.all,true);assert.deepEqual(v.rows.map(r=>[r.name,r.on]),[['김가상 상담.md',true],['이허구 상담.md',true],['기록/학급일지.md',true]]);
  checks.push('choosing a folder lists its notes, all ticked');
  // 1b. 다른 탭으로 가면 목록은 보이지 않는다(공용 컨트롤과 함께 제자리로 돌아갈 뿐)
  for(const tab of ['of-tab-vault','of-tab-links']){await page.locator('#'+tab).click();await wait(400);assert.equal((await seen(page)).shown,false,tab+' does not show the note list');}
  await page.locator('#of-tab-mask').click();await wait(400);v=await seen(page);assert.equal(v.shown,true);assert.equal(v.count,'노트 3개 모두 선택');
  checks.push('the list is not shown on the other tabs and comes back with its choice');
  // 2. 하나를 빼면 그 노트만 빠진 채로 검사한다
  await page.locator('#of-mask-docs-list li input').nth(1).focus();await page.keyboard.press('Space');await wait(200);v=await seen(page);assert.equal(v.count,'3개 중 2개 선택');assert.equal(v.mixed,true);
  assert.equal(await page.evaluate(()=>document.activeElement?.dataset?.id||''),id(2),'the keyboard stays on the box it pressed');
  await page.locator('input[name=of-mask][value=phone]').check();await page.locator('#of-main-action').click();await wait(1200);
  assert.deepEqual(s.previews.at(-1),{all:true,ids:[],excluded_ids:[id(2)]});v=await seen(page);assert.notEqual(v.job,'');assert.equal(v.count,'3개 중 2개 선택','the choice stays after the preview');
  assert.ok(s.discarded.length>=1,'the scope opened only for the list is dropped once the preview has its own');
  checks.push('a note left out is sent as excluded_ids; the list keeps the choice');
  // 3. 선택을 바꾸면 그 미리보기는 내려간다
  v=await seen(page);assert.equal(v.cardSum,'상담 노트 · 3개 중 2개 노트','① says how many notes were chosen');
  await page.locator('#of-step-2-fix').click();await wait(300);   // 미리보기가 생기면 ② 카드는 접힌다: [고치기]로 다시 연다
  await tick(page,1);await wait(400);v=await seen(page);assert.equal(v.job,'','a preview made for another choice is taken down');assert.match(v.notice,/고른 노트가 바뀌었어요\. 다시 미리보기를 만들어 주세요\./);
  checks.push('changing the choice takes the old preview down');
  // 4. 전체 선택을 풀면 요청하지 않고 알린다; 하나만 고르면 ids로 간다
  const before=s.previews.length;await page.locator('#of-mask-docs-all').click();await wait(200);v=await seen(page);assert.equal(v.count,'3개 중 0개 선택');assert.equal(v.status,'가릴 노트를 하나 이상 고르세요.');
  await page.locator('#of-main-action').click();await wait(600);assert.equal(s.previews.length,before,'nothing is asked of the server');assert.match((await seen(page)).notice,/가릴 노트를 하나 이상 고르세요\./);
  await tick(page,2);await wait(200);await page.locator('#of-main-action').click();await wait(1200);assert.deepEqual(s.previews.at(-1),{all:false,ids:[id(3)],excluded_ids:[]});
  checks.push('an empty choice is refused on the page; one note alone goes as ids');
  // 5. 이름으로 찾기 + [찾은 노트만 고르기]
  await page.locator('#of-step-2-fix').click();await wait(300);await page.locator('#of-mask-docs-search').fill('상담');await wait(600);v=await seen(page);assert.deepEqual(v.rows.map(r=>r.name),['김가상 상담.md','이허구 상담.md']);assert.match(v.count,/‘상담’ 2개 찾음/);
  await page.locator('#of-mask-docs-only-found').click();await wait(500);await page.locator('#of-mask-docs-search').fill('');await wait(600);v=await seen(page);
  assert.deepEqual(v.rows.map(r=>r.on),[true,true,false]);assert.equal(v.count,'3개 중 2개 선택');
  checks.push('search narrows the list; [찾은 노트만 고르기] ticks exactly those');
  // 6. 큰 폴더: 쪽을 넘겨도 선택이 유지된다
  await choose(page,BIG);await wait(800);v=await seen(page);assert.equal(v.count,'노트 230개 모두 선택');if(!v.open){await page.locator('#of-mask-docs-title').click();await wait(200);v=await seen(page);}assert.equal(v.rows.length,100);assert.equal(v.range,'1–100 / 230');
  await tick(page,0);await page.locator('#of-mask-docs-next').click();await wait(500);v=await seen(page);assert.equal(v.range,'101–200 / 230');assert.equal(v.count,'230개 중 229개 선택');
  await tick(page,5);await page.locator('#of-mask-docs-prev').click();await wait(500);v=await seen(page);assert.equal(v.rows[0].on,false,'the first page still shows the note left out');assert.equal(v.count,'230개 중 228개 선택');
  await page.locator('input[name=of-mask][value=phone]').check();await page.locator('#of-main-action').click();await wait(1200);assert.deepEqual([...s.previews.at(-1).excluded_ids].sort(),[id(1000),id(1105)].sort());
  checks.push('230 notes: paging keeps the choice and both exclusions reach the server');
  // 7. 노트 파일을 끌어다 놓으면 그 노트만 고른 채로 열린다
  const asked=await page.evaluate(([folder,name])=>window.omniforgeNativeFolderDropped(folder,name),[F,'이허구 상담.md']);assert.equal(asked,true);await wait(300);
  assert.match(await page.locator('#of-dialog-body').innerText(),/이 노트만 고른 채로 열까요\?/);await page.locator('#of-drop-use-folder').click();await wait(900);v=await seen(page);
  assert.deepEqual(v.rows.map(r=>[r.name,r.on]),[['김가상 상담.md',false],['이허구 상담.md',true],['기록/학급일지.md',false]]);assert.equal(v.count,'3개 중 1개 선택');assert.match(v.status,/끌어온 노트만 골라 두었어요/);
  assert.equal(v.open,true,'a partial choice is shown unfolded');
  checks.push('a dropped note file opens its folder with only that note ticked');
  // 8. 화면: 목록이 ② 카드 안에 있고 옆으로 넘치지 않는다
  const fit=await page.evaluate(()=>{const box=document.getElementById('of-mask-docs'),card=box.parentElement.getBoundingClientRect(),r=box.getBoundingClientRect();
   return {inside:r.left>=card.left-1&&r.right<=card.right+1,overflow:box.scrollWidth-box.clientWidth,rows:[...box.querySelectorAll('li')].every(li=>li.scrollWidth<=li.clientWidth+1)};});
  assert.deepEqual(fit,{inside:true,overflow:0,rows:true});
  assert.deepEqual(fixture.blocked,[],'no request without a synthetic answer');assert.deepEqual(errors,[],'no page errors');
  checks.push('the list sits inside the ② card without sideways overflow');
 }finally{await browser.close();}
 console.log(JSON.stringify({passed:checks.length,checks,scope:'model in Node; product HTML/CSS/JS in headless Chromium, synthetic APIs only'}));
})().catch(e=>{console.error(e);process.exit(1);});
