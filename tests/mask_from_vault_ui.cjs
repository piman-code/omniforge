/* ① 볼트 동기화의 [기존 노트에도 적용](2026-11-10)을 실제 화면에서 누른다: ② 개인정보 가리기가 그 짝의 볼트 폴더와
 * 같은 규칙 세트로 채워져 열리고, 미리보기는 만들지 않는다. 헤드리스 Chromium, 가상 API만(서버·폴더·볼트 없음).
 * Needs Playwright (NODE_PATH or OMNIFORGE_BROWSER_MODULES) and OMNIFORGE_FIXTURE_CHROMIUM; otherwise SKIPPED, never passed. */
const path=require('node:path'),assert=require('node:assert/strict'),os=require('node:os');
let chromium=null;
if(process.env.OMNIFORGE_FIXTURE_CHROMIUM){
 const modules=process.env.OMNIFORGE_BROWSER_MODULES||'';
 for(const name of ['playwright',path.join(modules,'playwright')]){try{({chromium}=require(name));break;}catch(_){}}
}
if(!chromium){console.log('mask_from_vault_ui: SKIPPED (set OMNIFORGE_FIXTURE_CHROMIUM and the Playwright modules)');return;}
const {install,origin,gradeView}=require('./fixtures/product_ui.cjs');
const S='/synthetic/원본/2026 활동',T='/synthetic/볼트/2026 활동',H='a'.repeat(64),SCOPE='5'.repeat(32);
const SET={id:'1'.repeat(32),name:'학교 기본',kinds:['email','phone','rrn']};
const maskRules=['phone','rrn'].map(k=>({mode:'mask',operation:'mask',pattern_kind:k,mask_style:'type'}));
const done={id:'j',state:'finished',queue_id:'q',total:1,conversion:{state:'finished',counts:{completed:1}},published:[{rel:'수업/계획.pdf',note:'수업/계획.md',attachments:[],note_sha256:H,masked:{phone:2}}],failed:[],error:null,mask_rule_set:{id:SET.id,name:SET.name},mask_skipped_kinds:[],masked_total:2};
function server(){
 const s={seq:0,previews:0,loads:[],setKnown:true};
 const job=rules=>({id:String(++s.seq).padStart(32,'0'),state:'preview_ready',rules,input_root:T,scope_id:SCOPE,fingerprint:'f'.repeat(64),included_matches:1,excluded_matches:0,total_matches:1,matches:1,changed_documents:1,checked_documents:1,selected_documents:1,documents:1,counts_complete:true,preview_editable:true,resume_allowed:false,worker_active:false,cancel_pending:false,save_mode:'legacy',suffix:'',recursive:true,protect_syntax:true});
 s.table={
  'GET /api/session':{token:'synthetic-token'},'GET /api/ui/appearance':{mode:'light'},'POST /api/ui/appearance':b=>({mode:b.mode}),'GET /api/library-queues':{items:[]},
  'GET /api/ai-connections/status':{providers:[],external_requests:[],network:{state:'unknown'}},
  'POST /api/markdown-batch/rules-list':{items:[],total:0,has_more:false},'POST /api/markdown-batch/jobs':{items:[],has_more:false},
  'POST /api/markdown-batch/open':{id:SCOPE,documents_total:3,total:3},
  'POST /api/markdown-batch/preview':b=>{s.previews++;return job(b.rules);},'POST /api/markdown-batch/status':b=>job(maskRules),
  'POST /api/markdown-batch/matches':{items:[{id:'8'.repeat(32),name:'수업/계획.md',line:1,operation:'mask',pattern_kind:'phone',before:'010-0000-0000',replacement:'010-****-****',snippet_match_offset:0,snippet_match_length:13}],total:1},
  'POST /api/vault-sync/recent':{last_job:{job_id:'j',state:'finished',live:true,job:done,source_root:S,target_root:T}},'POST /api/vault-sync/status':done,
  'POST /api/workspace/tools':b=>{
   if(b.action==='grades/folders')return gradeView(b);if(b.action==='drafts/list')return {items:[]};if(['notes/jobs','notes/structure-jobs'].includes(b.action))return {jobs:[]};if(b.action==='notes/recovery-list')return {records:[]};if(b.action==='notes/mappings')return {mappings:[]};if(b.action==='folders/favorites')return {paths:[]};
   if(b.action==='notes/attachment-check')return {include_attachments:false,attachment_name_matches:0,outside_attachment_count:0};if(b.action==='vault/pairs')return {sets:[],recent:[]};
   throw Error('unexpected '+b.action);}};
 // The adapter only answers 200: a set that can no longer be used comes back with no rules.
 s.table['POST /api/markdown-batch/rules-load']=b=>{s.loads.push(b.id);return {id:SET.id,name:SET.name,rules:s.setKnown?maskRules:[],updated:1};};
 return s;
}
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const seen=page=>page.evaluate(()=>{const w=window.OmniForgeWorkspaceTools,b=w.batchSnapshot('mask'),box=document.getElementById('of-mask-from-vault'),tab=id=>document.getElementById(id).getAttribute('aria-selected')==='true';
 return {vault:tab('of-tab-vault'),mask:tab('of-tab-mask'),input:b.input,job:b.job?.id||'',notice:!!box&&!box.hidden&&box.getClientRects().length>0,text:box?.textContent||'',kinds:[...document.querySelectorAll('input[name=of-mask]:checked')].map(e=>e.value).sort()};});
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM}),errors=[],checks=[];
 try{
  const s=server(),context=await browser.newContext({viewport:{width:1280,height:1000},serviceWorkers:'block'}),fixture=await install(context,s.table);
  const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
  await page.goto(origin+'/');await wait(1500);
  // 1. ④ 결과의 버튼: ②가 볼트 폴더와 세트로 채워져 열리고 미리보기는 만들지 않는다
  assert.match(await page.locator('#of-vault-apply-existing-row').innerText(),/이번 저장보다 먼저 볼트에 넣은 노트에는 이 세트가 적용되지 않았어요\./);
  await page.locator('#of-vault-apply-existing').click();await wait(900);
  let v=await seen(page);assert.equal(v.mask,true,'② is the open tab');assert.equal(v.input,T,'the vault folder of the pair');assert.deepEqual(v.kinds,['phone','rrn'],'the kinds of the set are ticked');
  assert.equal(v.notice,true);assert.match(v.text,/문서를 노트로 바꾸기에서 넘어왔어요.*채워 둔 것: 볼트 폴더 ‘2026 활동’ · 규칙 세트 ‘학교 기본’\. \[마스킹 결과 확인\]을 눌러 후보를 본 뒤 3단계 \[적용\]을 누르세요\. 아직 아무것도 바꾸지 않았어요\./s);
  assert.equal(v.job,'');assert.equal(s.previews,0,'no preview is started');assert.deepEqual(s.loads,[SET.id]);
  checks.push('the result button opens ② with the vault folder, the set and a notice; nothing is previewed');
  // 2. 미리보기를 만들면 안내가 사라진다
  await page.locator('#of-main-action').click();await wait(1200);v=await seen(page);assert.equal(s.previews,1);assert.notEqual(v.job,'');assert.equal(v.notice,false,'the notice leaves once a preview exists');
  checks.push('the notice leaves when the user makes the preview');
  // 3. ②에 미리보기가 있으면 먼저 묻는다; [취소]는 그대로, [바꾸고 열기]는 다시 채운다
  await page.locator('#of-tab-vault').click();await wait(400);await page.locator('#of-vault-apply-existing').click();await wait(300);
  assert.match(await page.locator('#of-vault-handoff-go').locator('xpath=ancestor::*[contains(@class,"of-vault-confirm")]').innerText(),/보던 미리보기나 적어 둔 규칙이 있어요.*‘학교 기본’ 세트로 바꾸면 화면에서 사라져요/s);
  await page.locator('#of-vault-handoff-cancel').click();await wait(300);v=await seen(page);assert.equal(v.vault,true,'cancel stays on ①');assert.notEqual(v.job,'','the preview in ② is kept');
  await page.locator('#of-vault-apply-existing').click();await wait(300);await page.locator('#of-vault-handoff-go').click();await wait(900);
  v=await seen(page);assert.equal(v.mask,true);assert.equal(v.job,'');assert.equal(v.notice,true);checks.push('work on screen in ② is confirmed before it is replaced');
  // 4. [돌아가기]는 ①로; 폴더를 바꾸면 안내가 사라진다
  await page.locator('#of-mask-from-vault-back').click();await wait(400);v=await seen(page);assert.equal(v.vault,true);
  await page.locator('#of-tab-mask').click();await wait(400);assert.equal((await seen(page)).notice,true,'still there on coming back to ②');
  await page.evaluate(()=>window.OmniForgeWorkspaceTools.chooseFolderPath('mask','/synthetic/다른 폴더'));await wait(500);assert.equal((await seen(page)).notice,false,'another folder drops the notice');
  checks.push('[① 볼트 동기화로 돌아가기] returns to ①; another folder drops the notice');
  // 5. 지워진 세트: ①에 남고 문장으로 알린다
  await page.locator('#of-tab-vault').click();await wait(400);s.setKnown=false;await page.locator('#of-vault-apply-existing').click();await wait(900);
  v=await seen(page);assert.equal(v.vault,true,'a refused set leaves the screen on ①');assert.match(await page.locator('#of-vault-step-4-state').innerText(),/저장해 둔 규칙 세트를 찾을 수 없어요\..*다른 세트를 고르거나/s);
  checks.push('a set that cannot be loaded leaves ① open with a sentence');
  assert.deepEqual(errors,[],'no page errors');
 }finally{await browser.close();}
 console.log(JSON.stringify({passed:checks.length,checks,scope:'product HTML/CSS/JS in headless Chromium, synthetic APIs only'}));
})().catch(e=>{console.error(e);process.exit(1);});
