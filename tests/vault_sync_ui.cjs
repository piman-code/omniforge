// Actual web_static/vault_sync.js in a small synthetic DOM with synthetic /api/vault-sync answers.
// No server, browser, native UI or network. Checks the four-step flow and the human error wording.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const base=process.argv[2]||path.resolve(__dirname,'../src/omniforge/web_static');
const src=fs.readFileSync(path.join(base,'vault_sync.js'),'utf8'),expandSrc=fs.readFileSync(path.join(base,'list_expand.js'),'utf8');
const html=fs.readFileSync(path.join(base,'workspace.html'),'utf8');

class El{
 constructor(tag,doc){this.tagName=String(tag).toUpperCase();this.ownerDocument=doc;this.children=[];this.parentElement=null;this._text='';this.dataset={};this.attributes={};this.hidden=false;this.disabled=false;this.value='';this.checked=false;this.type='';this.id='';this.className='';}
 _adopt(c){if(typeof c==='string'||typeof c==='number'){const t=new El('#text',this.ownerDocument);t._text=String(c);c=t;}if(c.parentElement)c.parentElement.children=c.parentElement.children.filter(x=>x!==c);c.parentElement=this;return c;}
 append(...cs){for(const c of cs)this.children.push(this._adopt(c));}
 prepend(...cs){this.children.unshift(...cs.map(c=>this._adopt(c)));}
 replaceChildren(...cs){for(const c of this.children)c.parentElement=null;this.children=[];this.append(...cs);}
 get firstChild(){return this.children[0]||null;}
 set textContent(v){this.replaceChildren();this._text=String(v);}
 get textContent(){return this._text+this.children.map(c=>c.textContent).join('');}
 setAttribute(k,v){this.attributes[k]=String(v);}getAttribute(k){return this.attributes[k]??null;}removeAttribute(k){delete this.attributes[k];}
 focus(){this.ownerDocument.activeElement=this;}
 scrollIntoView(){this.ownerDocument.scrolledTo=this;}
 get classList(){const el=this,names=()=>String(el.className||'').split(/\s+/).filter(Boolean);return {add:c=>{if(!names().includes(c))el.className=[...names(),c].join(' ');},remove:c=>{el.className=names().filter(x=>x!==c).join(' ');},contains:c=>names().includes(c)};}
 closest(sel){const c=sel.replace(/^\./,'');for(let e=this;e;e=e.parentElement)if(e.classList.contains(c))return e;return null;}
 click(){if(this.disabled)return;return this.onclick?.({target:this});}
 all(){return this.children.flatMap(c=>[c,...c.all()]);}
 querySelectorAll(sel){const tags=sel.split(',').map(s=>s.trim().toUpperCase());return this.all().filter(e=>tags.includes(e.tagName));}
 querySelector(sel){return this.querySelectorAll(sel)[0]||null;}
}
function makeDocument(){
 const listeners={},doc={listeners,createElement:tag=>new El(tag,doc),addEventListener:(k,f)=>{(listeners[k]||=[]).push(f);},removeEventListener:(k,f)=>{listeners[k]=(listeners[k]||[]).filter(x=>x!==f);},dispatchEvent:e=>{for(const f of [...(listeners[e.type]||[])])f(e);}};
 doc.body=new El('body',doc);doc.documentElement=new El('html',doc);
 doc.getElementById=id=>doc.body.all().find(e=>e.id===id)||null;
 for(const id of ['of-vault-panel','of-screen-reset']){const e=new El(id==='of-vault-panel'?'section':'button',doc);e.id=id;doc.body.append(e);}
 return doc;
}
const tick=async(n=12)=>{for(let i=0;i<n;i++)await new Promise(r=>setTimeout(r,1));};

function setup(routes){
 const doc=makeDocument(),calls=[],picks=[],recent=[],tabs=[];let dialog=null;
 const json=(status,value)=>({ok:status<400,status,json:async()=>value});
 const fetch=async(url,opts={})=>{
  if(url==='/api/session')return json(200,{token:'synthetic-token'});
  const action=url.replace('/api/vault-sync/','');const body=opts.body?JSON.parse(opts.body):undefined;
  // The one 'recent' look-up on load is kept apart so the step flow's call order stays readable.
  if(action==='recent'){recent.push(body);return json(200,routes.recent?await routes.recent(body):{last_job:null});}
  calls.push({action,body,token:opts.headers?.['X-Omniforge-Token']});
  const route=routes[action];if(!route)return json(409,{error:'FIXTURE_RESPONSE_REQUIRED'});
  const out=await route(body,calls);return out&&out.__status?json(out.__status,out.body):json(200,out);
 };
 const window={omniforgeNative:{chooseFolder:async id=>({path:picks.shift()||''})},
  OmniForgeWorkspaceTools:{selectTab:t=>{tabs.push(t);},openDialog:(title,body)=>{dialog={title,body};},closeDialog:()=>{dialog=null;},dialogShows:b=>dialog?.body===b,readable:e=>'일반 오류 문장: '+String(e?.code||e?.message)}};
 class CustomEvent{constructor(type,init){this.type=type;this.detail=init?.detail;}}
 const ctx={window,document:doc,fetch,setTimeout:(f,ms)=>setTimeout(f,0),clearTimeout,console,Error,JSON,Object,Set,Map,Math,String,Number,Array,Promise,CustomEvent};
 window.document=doc;vm.createContext(ctx);vm.runInContext(expandSrc,ctx);vm.runInContext(src,ctx);
 const g=id=>doc.getElementById(id);
 return {doc,g,calls,picks,recent,tabs,window,dialog:()=>dialog,text:id=>g(id)?.textContent||''};
}
const err=code=>({__status:409,body:{error:code}});
const S='/Users/teacher/Documents/학교/2026 활동/200-활동',T='/Users/teacher/Notes/200-활동',H='a'.repeat(64);
const opened=(version,folders)=>({pair_id:'p',source_root:S,target_root:T,vault_base:'/Users/teacher/Notes',settings_version:version,
 settings:{folders:{'기존':'200-활동/기존'},pairs:{'옛/문서.pdf':{note:'200-활동/옛 문서.md',sha256:H}},extensions:['pdf','hwp','txt']},
 supported_extensions:['pdf','hwp','txt'],default_extensions:['pdf','hwp','txt'],
 folders:folders||[{source:'동아리',vault:'동아리A',status:'review',candidates:['동아리A','동아리_2026'],proposed_new:'동아리_2026'},{source:'수업',vault:'수업',status:'same',candidates:[]},{source:'봉사',vault:'봉사_2026',status:'new',candidates:[],proposed_new:'봉사_2026'}],
 vault_folders:['동아리A','수업','기존'],document_count:5,excluded_count:2});
const items=[
 {rel:'수업/계획.pdf',ext:'pdf',bytes:10,sha256:H,vault_dir:'수업',status:'new',basis:'no_match',candidates:[]},
 {rel:'수업/계획 사본.pdf',ext:'pdf',bytes:10,sha256:H,vault_dir:'수업',status:'new',basis:'no_match',candidates:[],duplicate_of:'수업/계획.pdf'},
 {rel:'수업/평가.hwp',ext:'hwp',bytes:10,sha256:'b'.repeat(64),vault_dir:'수업',status:'changed',basis:'origin_path',note:'수업/평가.md',candidates:[]},
 {rel:'수업/모호.pdf',ext:'pdf',bytes:10,sha256:'c'.repeat(64),vault_dir:'수업',status:'review',basis:'legacy_ambiguous',candidates:['수업/모호 1.md','수업/모호 2.md']},
 {rel:'수업/있음.pdf',ext:'pdf',bytes:10,sha256:'d'.repeat(64),vault_dir:'수업',status:'exists',basis:'hash',note:'수업/있음.md',candidates:[]},
 {rel:'동아리/활동.pdf',ext:'pdf',bytes:10,sha256:'e'.repeat(64),vault_dir:'동아리A',status:'new',basis:'no_match',candidates:[]}];
const result=(blocked=[])=>({fingerprint:'f',settings_version:3,counts:{new:3,exists:1,changed:1,review:1,excluded:2},items,
 excluded:{groups:{unsupported:{jpg:1},office_temp:{docx:1}},examples:[{rel:'수업/사진.jpg',ext:'jpg',reason:'unsupported'},{rel:'수업/~$a.docx',ext:'docx',reason:'office_temp'}]},
 folders:[],folders_need_review:blocked,vault_notes_without_source:4,vault_base:'/Users/teacher/Notes',created_at:'2026-10-24T10:00:00+09:00'});

(async()=>{
 const checks=[];
 assert.ok(html.includes('<button id="of-tab-vault" role="tab" aria-selected="true" aria-controls="of-vault-panel">① 문서를 노트로 바꾸기</button>'),'the vault tab is step ① of the flow (2026-11-03) and opens first (2단위)');
 assert.ok(html.includes('<section id="of-vault-panel" role="tabpanel" aria-labelledby="of-tab-vault" hidden'));
 assert.ok(html.includes('<script src="/list_expand.js" defer></script><script src="/vault_sync.js" defer></script>')&&html.includes('href="/vault_sync.css"'));
 const web=fs.readFileSync(path.join(base,'../web.py'),'utf8');assert.ok(web.includes('"/vault_sync.js", "/vault_sync.css", "/list_expand.js"'),'static allow-list');
 checks.push('workspace.html has the 볼트 동기화 tab, its panel and assets; web.py serves them');

 let openCount=0,saveCount=0,statusCount=0,previewStatus=0,convertingText='';const vaultEvents=[];
 const routes={
  open:()=>opened(++openCount),'open-failed-folder':()=>({opened:true}),'open-target-folder':()=>({opened:true}),
  save:b=>++saveCount===1?err('VAULT_SYNC_SETTINGS_STALE'):{pair_id:'p',settings_version:b.expected_version+1},
  preview:()=>({id:'pv'+(previewStatus=0,openCount),state:'running',done:0,total:6}),
  'preview-status':b=>++previewStatus===1?{id:b.preview_id,state:'running',done:2,total:6}:{id:b.preview_id,state:'ready',done:6,total:6,result:result()},
  start:b=>({id:'job1',state:'converting',queue_id:'q',total:b.selected.length+b.new_versions.length,conversion:null,published:[],failed:[],error:null}),
  status:()=>{statusCount++;if(statusCount===2)convertingText=t.text('of-vault-job');return statusCount===1?{id:'job1',state:'converting',queue_id:'q',total:2,conversion:{state:'running',counts:{completed:1},active:[{name:'계획.pdf',folder:'수업'}]},published:[],failed:[],error:null}
   :{id:'job1',state:'finished',queue_id:'q',total:2,conversion:{state:'finished',counts:{completed:1,failed:1}},published:[{rel:'수업/계획.pdf',note:'수업/계획.md',attachments:['_images/수업/a.png'],note_sha256:H}],failed:[{rel:'수업/평가.hwp',error:'VAULT_SYNC_SOURCE_CHANGED'}],error:null,failed_folder:{folder:'_변환 못한 문서/2026-11-22 14시32분05초',listed:1,copied:1,earlier:0,not_copied:0,no_space:false}};}};
 const t=setup(routes),{g,calls}=t;t.doc.addEventListener('omniforge:vault-sync-status',e=>vaultEvents.push(e.detail.job?.state||null));

 // ① 두 폴더
 assert.equal(g('of-vault-open'),null,'no separate [열기] button');assert.equal(g('of-vault-open-preview').disabled,true);assert.equal(g('of-vault-step-1').dataset.state,'now');
 // 덜어낸 첫 화면(2026-12-03): 차례가 아닌 카드는 접혀 있고 [보기]로 펼친다. ⑤는 숨기지 않고 접어 둔다.
 assert.deepEqual([1,2,3,4,5].map(k=>g('of-vault-step-'+k+'-body').hidden),[false,true,true,true,true],'only the first card is open on the first screen');
 assert.deepEqual([2,3,4,5].map(k=>[g('of-vault-step-'+k+'-fix').hidden,g('of-vault-step-'+k+'-fix').textContent]),[[false,'보기'],[false,'보기'],[false,'보기'],[false,'보기']]);
 assert.equal(t.text('of-vault-step-5-summary'),'저장과 따로 쓸 수 있어요');
 g('of-vault-step-3-fix').click();assert.equal(g('of-vault-step-3-body').hidden,false);assert.equal(g('of-vault-step-3-fix').textContent,'접기');assert.equal(g('of-vault-step-3-view-only').hidden,true);g('of-vault-step-3-fix').click();assert.equal(g('of-vault-step-3-body').hidden,true);
 g('of-vault-step-5-fix').click();assert.equal(g('of-vault-step-5-body').hidden,false,'⑤ opens on its own, before any folder');assert.equal(g('of-vault-step-5-fix').textContent,'접기');g('of-vault-step-5-fix').click();assert.equal(g('of-vault-step-5-body').hidden,true);
 t.picks.push(S);g('of-vault-pick-source').click();await tick();assert.equal(calls.length,0,'one folder alone reads nothing');t.picks.push(T);g('of-vault-pick-target').click();await tick(30);
 assert.equal(t.text('of-vault-source-path'),S);assert.equal(t.text('of-vault-target-path'),T);assert.equal(g('of-vault-open-preview').disabled,false);
 assert.deepEqual(calls.slice(0,2).map(c=>c.action),['open','preview'],'the second folder choice opens and previews on its own');assert.ok(!calls.some(c=>c.action==='save'||c.action==='start'),'reading only: nothing is saved or started');
 assert.deepEqual(calls[0],{action:'open',body:{source_root:S,target_root:T},token:'synthetic-token'});
 assert.match(t.text('of-vault-where'),/노트는 볼트 폴더에, 그림은 \/Users\/teacher\/Notes\/_images, 그 밖의 첨부는 \/Users\/teacher\/Notes\/_attachments 아래 같은 폴더 구조로 저장됩니다\. 기존 파일은 덮어쓰지 않습니다\./);
 assert.match(t.text('of-vault-found'),/문서 5개.*2개는 제외/);assert.equal(g('of-vault-step-3').dataset.state,'now','the preview is already there');assert.equal(g('of-vault-step-2').dataset.state,'done');
 checks.push('① the first screen shows one open card and four folded ones; both folders through the native picker open and preview on their own with the session token; nothing is saved');
 // ②는 끝난 카드로 접혀 있다: [고치기]로 펼쳐서 고친다.
 g('of-vault-step-2-fix').click();assert.equal(g('of-vault-step-2').dataset.state,'now');assert.equal(g('of-vault-step-2-body').hidden,false);

 // ② 폴더 연결: review/new 위, same은 접힌 목록. 고른 값 + 형식 저장. 첫 저장은 STALE.
 const review=g('of-vault-folder-동아리'),fresh=g('of-vault-folder-봉사');assert.ok(review&&fresh);assert.equal(g('of-vault-folder-수업'),null);
 assert.equal(t.text('of-vault-auto-folders').startsWith('자동으로 맞춘 폴더 1개 보기'),true);
 assert.deepEqual(review.children.map(o=>o.textContent),['동아리A','새 폴더 만들기: 동아리_2026','직접 입력·검색…']);assert.equal(review.value,'동아리A');
 assert.deepEqual(fresh.children.map(o=>o.textContent),['새 폴더 만들기: 봉사_2026','직접 입력·검색…']);
 assert.match(t.text('of-vault-exts'),/jpg 같은 사진 파일은 변환할 수 없어 제외됩니다/);
 review.value='동아리_2026';review.onchange();const txt=g('of-vault-ext-txt');txt.checked=false;txt.onchange();
 // 2026-11-03 (3단위): 노트 파일 이름 규칙. 옛 설정(naming 없음)은 '원본과 같음'으로 보이고, 고른 값은 save의 settings.naming으로 간다.
 const naming=g('of-vault-naming-select');assert.ok(naming,'the note-name select sits in ②');assert.equal(naming.value,'same','old settings without naming read as 원본과 같음');
 assert.deepEqual(naming.children.map(o=>[o.value,o.textContent]),[['same','원본과 같음'],['omniforge','뒤에 _omniforge'],['date','뒤에 _생성날짜']]);
 assert.match(t.text('of-vault-naming-example'),/운영 계획\.hwp → 운영 계획\.md/);assert.equal(naming.hidden,false);
 naming.value='omniforge';naming.onchange();assert.match(t.text('of-vault-naming-example'),/운영 계획_omniforge\.md · 원본이 바뀐 새 판은 뒤에 _날짜를 붙여요 \(운영 계획_omniforge_\d{4}-\d{2}-\d{2}\.md\)/);
 g('of-vault-save-folders').click();await tick();
 assert.match(t.text('of-vault-step-2-state'),/그사이 이 폴더 연결의 설정이 바뀌었어요/);assert.equal(openCount,2,'STALE reloads the latest settings');assert.equal(g('of-vault-folder-동아리').value,'동아리_2026','draft kept after STALE');
 assert.equal(g('of-vault-naming-select').value,'omniforge','naming draft kept after STALE');
 checks.push('② STALE save shows the plain sentence, reloads settings and keeps the user draft');
 g('of-vault-save-folders').click();await tick();
 const save=calls.filter(c=>c.action==='save').at(-1).body;
 assert.equal(save.expected_version,2);assert.deepEqual(save.settings.folders,{'기존':'200-활동/기존','동아리':'동아리_2026'});assert.deepEqual(save.settings.extensions,['pdf','hwp']);assert.deepEqual(Object.keys(save.settings.pairs),['옛/문서.pdf']);
 assert.equal(save.settings.naming,'omniforge','the chosen note-name rule is saved with folders/pairs/extensions');
 assert.equal(openCount,3);assert.match(t.text('of-vault-step-2-state'),/저장했어요/);
 assert.equal(calls.filter(c=>c.action==='preview').length,2,'saving the folder connection makes the preview again on its own');assert.match(t.text('of-vault-step-2-state'),/미리보기를 다시 만들어요/);
 checks.push('② save merges existing folders/pairs with the confirmed review row, the extension choice and the note-name rule, then reopens');
 // 잘못된 직접 입력은 보내지 않는다.
 const r2=g('of-vault-folder-동아리');const custom=g('of-vault-folder-동아리-custom');r2.value='\u0000custom';r2.onchange();custom.value='../밖';custom.oninput();const before=calls.length;g('of-vault-save-folders').click();await tick();
 assert.equal(calls.length,before);assert.match(t.text('of-vault-step-2-state'),/폴더 이름이 올바르지 않아요/);r2.value='동아리A';r2.onchange();
 checks.push('② an invalid typed vault folder is refused on screen without a request');

 // ③ 미리보기
 g('of-vault-preview').click();await tick(2);
 assert.equal(g('of-vault-preview').disabled,true,'no double preview');
 await tick();
 const counts=Object.fromEntries(['new','exists','changed','review','excluded'].map(k=>[k,t.text('of-vault-count-'+k)]));
 assert.deepEqual(counts,{new:'3새 문서',exists:'1이미 있음',changed:'1원본이 바뀜',review:'1확인 필요',excluded:'2제외(문서 아님)'});
 assert.equal(g('of-vault-count-new').getAttribute('aria-pressed'),'true');
 const boxes=g('of-vault-list').querySelectorAll('input');const box=rel=>boxes.find(b=>b.dataset.rel===rel);
 assert.equal(box('수업/계획.pdf').checked,true);assert.equal(box('수업/계획 사본.pdf').checked,false);assert.match(t.text('of-vault-list'),/같은 내용 원본이 이미 있음: 수업\/계획\.pdf/);assert.match(t.text('of-vault-list'),/저장될 볼트 폴더: 수업/);
 assert.match(t.text('of-vault-warnings'),/원본 폴더에 없는 기존 노트 4개는 그대로 둡니다/);
 assert.equal(t.text('of-vault-start'),'선택한 3개 볼트에 저장');
 checks.push('③ preview polls to ready, shows five count cards, new rows default checked except duplicates');
 g('of-vault-count-changed').click();assert.match(t.text('of-vault-list'),/기존 노트: 수업\/평가\.md.*새 판\(이름_날짜\)/);
 g('of-vault-count-exists').click();assert.match(t.text('of-vault-list'),/내용\(지문\)이 같은 노트가 있어요/);
 g('of-vault-count-excluded').click();assert.match(t.text('of-vault-list'),/변환할 수 없는 형식jpg1/);assert.match(t.text('of-vault-list'),/오피스 임시 파일docx1/);
 checks.push('③ clicking a count card switches the list (changed / exists basis / excluded table)');
 g('of-vault-count-new').click();const dupe=g('of-vault-list').querySelectorAll('input').find(b=>b.dataset.rel==='동아리/활동.pdf');dupe.checked=false;dupe.onchange();assert.equal(t.text('of-vault-start'),'선택한 2개 볼트에 저장');

 // ③ 확인 필요: 후보를 골라 짝 저장 → 미리보기 무효
 g('of-vault-count-review').click();const radios=g('of-vault-list').querySelectorAll('input').filter(i=>i.type==='radio');assert.deepEqual(radios.map(r=>r.value),['수업/모호 1.md','수업/모호 2.md','']);
 radios[1].checked=true;radios[1].onchange();g('of-vault-save-pairs').click();await tick();
 const pairSave=calls.filter(c=>c.action==='save').at(-1).body;assert.deepEqual(pairSave.settings.pairs['수업/모호.pdf'],{note:'수업/모호 2.md',sha256:'c'.repeat(64)});assert.ok(pairSave.settings.pairs['옛/문서.pdf']);
 assert.equal(g('of-vault-count-new'),null,'old preview removed');assert.match(t.text('of-vault-warnings'),/미리보기를 다시 만들어 주세요/);assert.equal(g('of-vault-start').disabled,true);
 checks.push('③ review pairs save {note, sha256} merged with earlier pairs and invalidate the shown preview');

 // ④ 저장
 g('of-vault-preview').click();await tick(30);
 assert.equal(t.text('of-vault-start'),'선택한 3개 볼트에 저장');assert.equal(t.text('of-vault-start-detail'),'새 문서 2개 · 새 판 1개 · 누르면 바로 시작해요');assert.match(t.text('of-vault-step-4-content'),/원본과 기존 노트는 바꾸지 않고, 고른 문서의 새 노트만 만들어요/);
 assert.equal(g('of-vault-step-4-body').hidden,false,'the card that holds the next button stays open');g('of-vault-start').click();
 assert.equal(t.dialog(),null,'pressing the counted save button asks nothing more');await tick(30);
 assert.equal(g('of-vault-collect-failed').checked,true,'collecting what could not be converted is on by default');assert.match(t.text('of-vault-collect-hint'),/파일 이름과 내용 모두 개인정보를 가리지 않은 그대로 복사돼요/);
 const start=calls.find(c=>c.action==='start').body;assert.equal(start.collect_failed,true);assert.deepEqual([...start.selected].sort(),['동아리/활동.pdf','수업/계획.pdf']);assert.deepEqual(start.new_versions,['수업/평가.hwp']);assert.ok(start.preview_id.startsWith('pv'));
 assert.equal(statusCount,2);assert.match(t.text('of-vault-job'),/저장을 마쳤어요/);
 // 저장이 끝난 뒤 이어서 할 일: ②로 가기 · ⑤ 펼치기. 누른다고 요청이 나가지는 않는다.
 {assert.deepEqual(g('of-vault-after').children.map(e=>e.textContent),['이어서 할 수 있어요:','볼트 폴더 열기','② 개인정보 가리기로','흩어진 그림·첨부 모으기']);
  g('of-vault-after-open').click();await tick();const n=calls.length;assert.deepEqual(calls.filter(c=>c.action==='open-target-folder').map(c=>c.body),[{job_id:'job1'}],'the vault folder is opened by job only, never by a path from the screen');
  assert.equal(g('of-vault-step-5-body').hidden,true);g('of-vault-after-tidy').click();assert.equal(g('of-vault-step-5-body').hidden,false,'the way on to ⑤ opens that card');assert.equal(t.doc.scrolledTo?.id,'of-vault-step-5');
  g('of-vault-after-mask').click();assert.equal(t.tabs.at(-1),'mask');assert.equal(calls.length,n,'the two ways on send nothing');g('of-vault-step-5-fix').click();assert.equal(g('of-vault-step-5-body').hidden,true);}assert.match(t.text('of-vault-job'),/볼트에 저장한 노트 1개/);
 assert.match(t.text('of-vault-failed'),/수업\/평가\.hwp · 변환하는 사이 원본 파일이 바뀌어서/);assert.match(t.text('of-vault-job'),/방금 저장한 문서는 ‘이미 있음’으로 나옵니다/);
 assert.equal(t.text('of-vault-failed-folder'),'변환하지 못한 문서 1개의 이유 목록과 원본 사본 1개를 볼트 폴더의 ‘_변환 못한 문서/2026-11-22 14시32분05초’에 모았어요.');assert.equal(g('of-vault-failed-folder-error'),null);
 assert.equal(t.text('of-vault-failed-folder-open'),'폴더 열기');g('of-vault-failed-folder-open').click();await tick();
 assert.deepEqual(calls.filter(c=>c.action==='open-failed-folder').map(c=>c.body),[{job_id:'job1'}],'the screen sends the job only, never a path');
 assert.equal(g('of-vault-step-4').dataset.state,'now');assert.equal(g('of-vault-start').disabled,true,'finished job consumes the preview');
 checks.push('④ one confirmation, start sends new/changed lists, status polls to finished with saved/failed lists in plain words');
 assert.match(convertingText,/지금 바꾸는 문서: 계획\.pdf \(폴더: 수업\)/);assert.match(convertingText,/① 아래 ‘볼트 없이 변환만 하기’의 변환은 시작할 수 없어요/);assert.doesNotMatch(t.text('of-vault-job'),/지금 바꾸는 문서/,'only while converting');
 assert.ok(vaultEvents.includes('converting')&&vaultEvents.at(-1)==='finished','each painted job is handed to the global progress line');
 checks.push('④ while converting, the current document and its folder are shown; the job is published to the global progress line');
 // 문서 변환이 돌고 있으면 ④에 알리고, 서버가 거절하면 이유를 사람 말로
 assert.equal(g('of-vault-other-busy').hidden,true);
 t.doc.dispatchEvent(new CustomEvent('omniforge:workspace-status',{detail:{queue:{worker_active:true}}}));assert.equal(g('of-vault-other-busy').hidden,false);assert.match(t.text('of-vault-other-busy'),/동시에 돌지 않아서/);
 t.doc.dispatchEvent(new CustomEvent('omniforge:queue-status',{detail:{worker_active:false}}));assert.equal(g('of-vault-other-busy').hidden,true);
 assert.match(t.window.OmniForgeVaultSync.readable({code:'WORKER_ALREADY_ACTIVE'}),/동시에 돌지 않아요.*아무 파일도 만들지 않았어요/);
 checks.push('④ a running document conversion is announced, and the server refusal WORKER_ALREADY_ACTIVE reads in plain words');

 // 미리보기 뒤 원본이 바뀜(STALE) + 폴더 연결 확인이 남은 문서
 {let opens=0;const s=setup({open:()=>opened(++opens),preview:()=>({id:'pv',state:'running',done:0,total:1}),'preview-status':()=>({id:'pv',state:'ready',done:1,total:1,result:result(['동아리'])}),start:()=>err('VAULT_SYNC_PREVIEW_STALE')});
  s.picks.push(S,T);s.g('of-vault-pick-source').click();await tick();s.g('of-vault-pick-target').click();await tick();await tick(30);
  const blocked=s.g('of-vault-list').querySelectorAll('input').find(b=>b.dataset.rel==='동아리/활동.pdf');assert.equal(blocked.disabled,true);assert.equal(blocked.checked,false);
  assert.match(s.text('of-vault-warnings'),/폴더 연결을 먼저 확인해야 하는 문서가 있어요 · 동아리/);assert.match(s.text('of-vault-list'),/지금은 저장할 수 없어요/);
  s.g('of-vault-start').click();await tick(30);
  assert.ok(!s.calls.find(c=>c.action==='start').body.selected.includes('동아리/활동.pdf'));
  // 오래된 미리보기: 사용자가 처음부터 다시 고르지 않도록 미리보기를 다시 만들고 같은 선택으로 확인창을 다시 띄운다
  assert.equal(s.calls.filter(c=>c.action==='preview').length,2,'the preview is made again on its own');
  assert.match(s.text('of-vault-step-4-state'),/미리보기를 만든 뒤 원본이나 볼트가 바뀌었어요\. 아무 파일도 만들지 않았어요.*미리보기를 다시 만들었어요\. 고른 문서를 확인한 뒤 다시 저장해 주세요/);
  assert.equal(s.dialog()?.title,'볼트에 저장','the confirmation comes back');assert.match(s.dialog().body.textContent,/새 문서 1개 · 새 판 1개/);
  const retried=s.calls.filter(c=>c.action==='start');s.dialog().body.all().find(e=>e.id==='of-vault-confirm-go').click();await tick(3);
  assert.deepEqual(s.calls.filter(c=>c.action==='start').at(-1).body.selected,retried.at(-1).body.selected,'the same choice is sent again');
  checks.push('folders_need_review documents cannot be picked; PREVIEW_STALE at start says why, remakes the preview and reopens the confirmation with the same choice');
  // 안내문의 "2단계 폴더 연결 확인"은 버튼: 누르면 그 카드로 가고(스크롤·펼침), 변환하면서 가리기의 라벨은 세로 배치(of-tools-field)이며 세트가 없으면 [② 개인정보 가리기에서 세트 만들기]가 ② 탭으로 보낸다
  s.window.OmniForgeWorkspaceTools.closeDialog();
  const stepLink=s.g('of-vault-warnings').all().find(e=>e.tagName==='BUTTON'&&e.textContent==='2단계 폴더 연결 확인');assert.ok(stepLink,'the step name in the warning is a button');assert.equal(stepLink.className,'of-step-link');
  stepLink.click();assert.equal(s.doc.scrolledTo?.id,'of-vault-step-2','the link scrolls to the 2nd card');assert.equal(s.g('of-vault-step-2-body').hidden,false,'the 2nd card is open');
  assert.equal(s.g('of-vault-rules-select').parentElement.className,'of-tools-field','label above the select, not the checkbox row');
  assert.equal(s.g('of-vault-rules-go-mask').hidden,false,'no saved set: offer the way to make one');s.g('of-vault-rules-go-mask').click();assert.deepEqual(s.tabs,['mask']);
  const hint=s.g('of-vault-pair-hint').all().find(e=>e.tagName==='BUTTON');assert.equal(hint?.textContent,'1단계 두 폴더 고르기');
  checks.push('step names in notes are buttons that scroll to and open that card; the rule-set label sits above its select; with no saved set a button leads to the ② tab');
  // 폴더를 바꾸면 이전 결과는 무효
  {s.g('of-vault-start').click();await tick(30);const before=opens,late=s.dialog()?.body.all().find(e=>e.id==='of-vault-confirm-go');assert.ok(late,'a stale start brings the confirmation back');
   s.picks.push('/다른/원본');s.g('of-vault-pick-source').click();await tick(30);
   assert.equal(opens,before+1,'another folder is read afresh');assert.deepEqual(s.calls.filter(c=>c.action==='open').at(-1).body,{source_root:'/다른/원본',target_root:T});assert.equal(s.calls.at(-1).action,'preview-status','and previewed on its own');
   // 확인창이 열린 사이 폴더를 바꿈: 옛 폴더에서 고른 문서로 저장을 시작하지 않고 이유를 말한다
   const starts=s.calls.filter(c=>c.action==='start').length,previews=s.calls.filter(c=>c.action==='preview').length;late.click();await tick(30);
   assert.equal(s.calls.filter(c=>c.action==='start').length,starts,'a late confirmation starts nothing');assert.equal(s.calls.filter(c=>c.action==='preview').length,previews,'and carries no choice over to the new folder');
   assert.match(s.text('of-vault-step-4-state'),/그사이 폴더가 바뀌어서 이 확인은 쓸 수 없어요\. 지금 폴더의 미리보기를 확인한 뒤 저장해 주세요/);}
  checks.push('choosing another folder drops the old pair and preview and reads the new one; a confirmation that outlived its folders starts nothing and says so');
  // 저장 버튼을 직접 누르면 확인창 없이 시작한다. 그사이 화면이 바뀔 틈이 없다(버튼이 지금 미리보기를 그대로 쓴다).
  {const a=setup({open:()=>opened(1),preview:()=>({id:'pv',state:'ready',done:1,total:1,result:result()}),'preview-status':()=>({id:'pv',state:'ready',done:1,total:1,result:result()}),start:b=>({id:'j',state:'converting',queue_id:'q',total:b.selected.length+b.new_versions.length,conversion:null,published:[],failed:[],error:null}),status:()=>({id:'j',state:'finished',queue_id:'q',total:1,conversion:null,published:[],failed:[],error:null})});
   a.picks.push(S,T);a.g('of-vault-pick-source').click();await tick();a.g('of-vault-pick-target').click();await tick(30);
   a.g('of-vault-start').click();assert.equal(a.dialog(),null);a.g('of-vault-start').click();a.g('of-vault-dock-3-start').click();await tick(30);
   assert.equal(a.calls.filter(c=>c.action==='start').length,1,'a second press while the first is starting starts nothing');assert.equal(a.calls.find(c=>c.action==='start').body.preview_id,'pv','the save uses the preview on screen');
   checks.push('a direct press on the save button starts once with the preview on screen and no confirmation');}
  // 상단 줄의 [볼트에 저장]은 개수가 없고 목록이 안 보여도 눌리므로 확인창을 거친다. 멈춘 저장의 [이어하기]는 앞 카드를 고치는 동안에도 보인다.
  {const a=setup({open:()=>opened(1),preview:()=>({id:'pv',state:'ready',done:1,total:1,result:result()}),'preview-status':()=>({id:'pv',state:'ready',done:1,total:1,result:result()}),start:b=>({id:'j',state:'converting',queue_id:'q',total:1,conversion:null,published:[],failed:[],error:null}),status:()=>({id:'j',state:'stopped',queue_id:'q',total:1,conversion:null,published:[],failed:[],error:null})});
   a.picks.push(S,T);a.g('of-vault-pick-source').click();await tick();a.g('of-vault-pick-target').click();await tick(30);
   a.window.OmniForgeVaultSync.next();await tick(30);assert.equal(a.calls.filter(c=>c.action==='start').length,0,'the top-line save starts nothing by itself');
   const go=a.dialog()?.body.all().find(e=>e.id==='of-vault-confirm-go');assert.ok(go,'it asks first');go.click();await tick(1500);
   assert.equal(a.calls.filter(c=>c.action==='start').length,1);assert.equal(a.window.OmniForgeVaultSync.state().job?.state,'stopped');
   a.g('of-vault-step-2-fix').click();await tick(30);
   assert.equal(a.g('of-vault-step-4-content').parentElement.hidden,false,'the save card stays open while an earlier card is fixed');assert.equal(a.g('of-vault-resume').dataset.vaultNext,'true');
   checks.push('the top-line save asks before starting; a stopped save keeps its card and [이어하기] in view while an earlier card is fixed');}
  // 이어하기 문서가 폴더 연결 확인에 막힘 → ②에서 짝을 저장하면 미리보기를 다시 만들어 남은 문서로 확인창을 다시 띄운다
  {const last={job_id:'old',state:'stopped',live:false,source_root:S,target_root:T,selected:['동아리/활동.pdf'],new_versions:[],total:3,published:2,failed:0,remaining:1};
   let saves=0;const settled=()=>saves?[]:['동아리'];
   const b=setup({recent:()=>({last_job:last}),open:()=>saves?opened(2,[{source:'동아리',vault:'동아리A',status:'saved',candidates:[]},{source:'수업',vault:'수업',status:'same',candidates:[]}]):opened(1),
    save:()=>{saves++;return {pair_id:'p',settings_version:2};},preview:()=>({id:'pv'+saves,state:'ready',done:1,total:1,result:result(settled())}),'preview-status':q=>({id:q.preview_id,state:'ready',done:1,total:1,result:result(settled())})});
   await tick();b.g('of-vault-last').all().find(e=>e.id==='of-vault-resume').click();await tick(30);
   assert.equal(b.dialog()?.title,'이어하기');assert.match(b.dialog().body.textContent,/남은 문서 1개.*모두 폴더 연결을 먼저 확인해야 해요\. 2단계에서 폴더 연결을 저장하면 이 창이 다시 떠요\./);
   assert.equal(b.dialog().body.all().find(e=>e.id==='of-vault-resume-go').disabled,true,'nothing to save while the folder pair is still open');
   b.dialog().body.all().find(e=>e.id==='of-vault-resume-pair').click();await tick();assert.equal(b.dialog(),null,'the button to ② closes the window');
   b.g('of-vault-accept-all').click();await tick(30);
   assert.equal(saves,1);assert.equal(b.calls.filter(c=>c.action==='preview').length,2,'saving the pair makes the preview again');
   assert.equal(b.dialog()?.title,'이어하기');assert.match(b.dialog().body.textContent,/폴더 연결을 저장해서 미리보기를 다시 만들었어요\.남은 문서 1개/);
   b.dialog().body.all().find(e=>e.id==='of-vault-resume-go').click();await tick(3);
   assert.deepEqual(b.calls.filter(c=>c.action==='start').at(-1)?.body.selected,['동아리/활동.pdf'],'only the document that was waiting');
   checks.push('[이어하기] blocked by a folder pair: saving the pair in ② remakes the preview and brings the waiting document back in the [이어하기] window');}
 }
 // 열기 오류 문장, 탭 전환 때 공통 초기화 버튼
 {const s=setup({open:()=>err('VAULT_SYNC_ROOTS_OVERLAP')});s.picks.push(S,S+'/안');s.g('of-vault-pick-source').click();await tick();s.g('of-vault-pick-target').click();await tick();
  assert.match(s.text('of-vault-step-1-state'),/원본 폴더와 볼트 폴더가 겹쳐요/);assert.equal(s.window.OmniForgeVaultSync.readable({code:'UNKNOWN_X'}),'일반 오류 문장: UNKNOWN_X');
  s.doc.dispatchEvent({type:'omniforge:tab-changed',detail:{tab:'vault',previous:'links'}});assert.equal(s.g('of-screen-reset').disabled,true);
  s.doc.dispatchEvent({type:'omniforge:tab-changed',detail:{tab:'md',previous:'vault'}});assert.equal(s.g('of-screen-reset').disabled,false);
  checks.push('open errors read as sentences; unknown codes fall back to the shared wording; the shared reset is off only on this tab');
 }
 // ---- 2026-10-24 추가: C 한 번에 수락 · E 이름 가리기 · note_name · D 실패 문서 · F 목록 내려받기 · A 크게 보기
 const PV='0123456789abcdef0123456789abcdef',F='f'.repeat(64);
 const openedMask=v=>{const o=opened(v,[{source:'동아리',vault:'동아리A',status:'review',candidates:['동아리A','동아리_2026'],proposed_new:'동아리_2026'},{source:'방과후',vault:'방과후A',status:'review',candidates:['방과후A','방과후B']},{source:'수업',vault:'수업',status:'same',candidates:[]}]);o.settings.mask_names=['김민준'];o.settings.mask_body=true;return o;};
 const failItems=[
  {rel:'수업/이지서 계획.pdf',ext:'pdf',bytes:10,sha256:H,vault_dir:'수업',status:'new',basis:'no_match',candidates:[],note_name:'이○서 계획.md'},
  {rel:'수업/깨짐.hwp',ext:'hwp',bytes:10,sha256:F,vault_dir:'수업',status:'new',basis:'no_match',candidates:[],note_name:'깨짐.md',last_failure:'VAULT_SYNC_CONVERSION_FAILED'}];
 const failResult=()=>({...result(),counts:{new:2,exists:0,changed:0,review:0,excluded:1},items:failItems,
  excluded:{groups:{user_skipped:{pdf:1}},examples:[{rel:'수업/옛 실패.pdf',ext:'pdf',reason:'user_skipped'}]},suggested_mask_names:['이지서','김민준'],mask_names:['김민준'],mask_body:true});
 {let opens=0,stat=0,retriedText='';const s=setup({open:()=>openedMask(++opens),save:b=>({pair_id:'p',settings_version:b.expected_version+1}),
   preview:()=>({id:PV,state:'running',done:0,total:2}),'preview-status':()=>({id:PV,state:'ready',done:2,total:2,result:failResult()}),
   start:b=>({id:'job2',state:'converting',queue_id:'q',total:b.selected.length,conversion:null,published:[],failed:[],error:null,retried:false}),
   status:()=>{if(++stat===2)retriedText=s.text('of-vault-job');return {id:'job2',state:stat<2?'converting':'finished',queue_id:'q',total:1,retried:true,long_rounds:stat<2?2:0,conversion:{state:stat<2?'running':'finished',counts:{completed:stat<2?0:2}},published:[],failed:[],error:null};}});
  const saves=()=>s.calls.filter(c=>c.action==='save').map(c=>c.body);
  s.picks.push(S,T);s.g('of-vault-pick-source').click();await tick();s.g('of-vault-pick-target').click();await tick();
  // C: 사용자가 바꾼 줄(방과후)은 그 값, 손대지 않은 줄(동아리)은 서버 제안(folder.vault)
  assert.equal(s.text('of-vault-accept-all'),'제안대로 모두 수락 (2개)');assert.equal(s.g('of-vault-accept-all').hidden,false);
  const after=s.g('of-vault-folder-방과후');after.value='방과후B';after.onchange();
  s.g('of-vault-accept-all').click();await tick();
  let sv=saves().at(-1);assert.deepEqual(sv.settings.folders,{'기존':'200-활동/기존','동아리':'동아리A','방과후':'방과후B'});
  assert.deepEqual(sv.settings.mask_names,['김민준']);assert.equal(sv.settings.mask_body,true);assert.deepEqual(sv.settings.extensions,['pdf','hwp','txt']);assert.ok(sv.settings.pairs['옛/문서.pdf']);
  assert.match(s.text('of-vault-step-2-state'),/제안대로 폴더 연결 2개를 저장했어요/);
  checks.push('C [제안대로 모두 수락] saves every review row at once, keeping a row the user already changed and the saved mask settings');
  // 미리보기: note_name, 실패 문서 기본 해제, F 링크, 제외 사유
  s.g('of-vault-preview').click();await tick(30);
  assert.match(s.text('of-vault-list'),/저장될 이름: 이○서 계획\.md/);
  const inputs=()=>s.g('of-vault-list').querySelectorAll('input'),main=rel=>inputs().find(b=>b.dataset.rel===rel),retry=rel=>inputs().find(b=>b.dataset.retry===rel);
  assert.equal(main('수업/이지서 계획.pdf').checked,true);assert.equal(main('수업/깨짐.hwp').checked,true,'an unknown failure starts checked: [다시 시도] is the default (2026-11-05)');
  assert.match(s.text('of-vault-list'),/지난번 변환 실패 · 변환하지 못했어요\. 다음 미리보기에서 다시 시도하거나 건너뛸 수 있어요\./);assert.equal(retry('수업/깨짐.hwp').checked,true);
  assert.equal(s.text('of-vault-start'),'선택한 2개 볼트에 저장');
  s.g('of-vault-select-none').click();s.g('of-vault-select-all').click();assert.equal(main('수업/깨짐.hwp').checked,true,'select-all follows the same rule');
  assert.equal(s.g('of-vault-failed-group').all().find(e=>e.tagName==='SUMMARY').textContent,'지난번 실패 1개');assert.ok(main('수업/깨짐.hwp').closest('.of-vault-failed-group'),'a failed row sits in the group above the list');
  const link=s.g('of-vault-download');assert.equal(link.tagName,'A');assert.equal(link.href,'/api/vault-sync/previews/'+PV+'/list.md');assert.equal(link.getAttribute('download'),'');assert.equal(link.hidden,false);
  checks.push('note_name shows as 저장될 이름; a last_failure row without a known cause starts checked with the plain sentence inside the 지난번 실패 group; [목록 내려받기(MD)] is a download link to the preview list.md');
  s.g('of-vault-count-excluded').click();assert.match(s.text('of-vault-list'),/건너뛰기로 표시함pdf1/);assert.match(s.text('of-vault-list'),/원본이 바뀌면 다시 새 문서로 나옵니다/);
  checks.push('excluded reason user_skipped reads 건너뛰기로 표시함 with how it comes back');
  s.g('of-vault-count-new').click();
  // A: 크게 보기 → 같은 요소에 클래스만, 체크 상태 유지, Esc로 복귀(대화창이 열려 있으면 그 창이 먼저)
  const zone=s.g('of-vault-listzone'),listEl=s.g('of-vault-list'),exp=s.g('of-vault-expand'),checkBefore=main('수업/이지서 계획.pdf');
  assert.equal(exp.hidden,false);assert.equal(exp.textContent,'크게 보기');assert.equal(zone.classList.contains('of-list-expanded'),false);
  exp.click();assert.equal(zone.classList.contains('of-list-expanded'),true);assert.equal(s.doc.documentElement.classList.contains('of-list-expand-lock'),true);
  assert.equal(exp.textContent,'작게 보기');assert.equal(exp.getAttribute('aria-pressed'),'true');assert.equal(s.doc.activeElement,exp,'focus stays on the button');
  assert.equal(s.g('of-vault-list'),listEl,'same list element, not a copy');assert.equal(listEl.parentElement,zone);assert.equal(main('수업/이지서 계획.pdf'),checkBefore);assert.equal(checkBefore.checked,true);
  const overlay=new El('div',s.doc);overlay.id='of-overlay';overlay.hidden=false;s.doc.body.append(overlay);
  s.doc.dispatchEvent({type:'keydown',key:'Escape'});assert.equal(zone.classList.contains('of-list-expanded'),true,'an open dialog takes Esc first');
  overlay.hidden=true;s.doc.dispatchEvent({type:'keydown',key:'Escape'});
  assert.equal(zone.classList.contains('of-list-expanded'),false);assert.equal(s.doc.documentElement.classList.contains('of-list-expand-lock'),false);assert.equal(exp.textContent,'크게 보기');
  assert.equal((s.doc.listeners.keydown||[]).length,0,'no key listener while small');
  exp.click();exp.click();assert.equal(zone.classList.contains('of-list-expanded'),false,'[작게 보기] returns too');
  checks.push('A [크게 보기] toggles a class on the same ③ list element (state kept), locks page scroll, Esc/[작게 보기] return; Esc waits for an open dialog');
  // D: 건너뛰기로 표시 → pairs[rel] = {skip, sha256}, 미리보기 무효
  s.g('of-vault-list').all().find(e=>e.dataset?.skip==='수업/깨짐.hwp').click();await tick();
  sv=saves().at(-1);assert.deepEqual(sv.settings.pairs['수업/깨짐.hwp'],{skip:true,sha256:F});assert.ok(sv.settings.pairs['옛/문서.pdf']);assert.deepEqual(sv.settings.mask_names,['김민준']);
  assert.equal(s.g('of-vault-count-new'),null);assert.match(s.text('of-vault-warnings'),/건너뛰기로 표시했어요\. 원본이 바뀌면 다시 새 문서로 나옵니다/);
  assert.equal(s.g('of-vault-download').hidden,true,'no list link without a ready preview');
  checks.push('D [건너뛰기로 표시] saves pairs[rel]={skip:true,sha256} with the other settings and drops the preview');
  // E: 제안 칩(이미 있는 이름 제외) → [목록에 추가]
  s.g('of-vault-preview').click();await tick(30);
  const sugg=s.g('of-vault-mask-suggest');assert.equal(sugg.hidden,false);const chips=sugg.querySelectorAll('input');assert.deepEqual(chips.map(c=>c.dataset.name),['이지서']);assert.equal(chips[0].checked,true);
  assert.match(s.text('of-vault-mask'),/파일명·머리말에 쓸 이름만 가립니다\. 목록의 이름은 새 노트·첨부 파일 이름과 머리말에서 ‘이○서’처럼 가리고, 본문 체크를 켜면 그 이름을 노트 안 글에서도 가립니다\. 전화번호·주민번호 같은 본문 개인정보는 ② 개인정보 가리기에서 가립니다\. 기존 노트는 바꾸지 않습니다\./);
  assert.match(s.text('of-vault-mask-list'),/김민준/);assert.equal(s.g('of-vault-mask-body').checked,true);
  s.g('of-vault-mask-add').click();await tick();
  sv=saves().at(-1);assert.deepEqual(sv.settings.mask_names,['김민준','이지서']);assert.equal(sv.settings.mask_body,true);assert.deepEqual(sv.settings.folders,{'기존':'200-활동/기존','동아리':'동아리A','방과후':'방과후A'},'synthetic open answers the server suggestion again');assert.deepEqual(sv.settings.extensions,['pdf','hwp','txt']);assert.ok(sv.settings.pairs['옛/문서.pdf']);
  assert.equal(s.g('of-vault-count-new'),null,'mask change invalidates the preview');assert.match(s.text('of-vault-step-2-state'),/가릴 이름을 저장했어요/);
  checks.push('E suggested names (minus saved ones) become chips; [목록에 추가] saves mask_names/mask_body with folders/pairs/extensions and drops the preview');
  // E: 직접 입력(잘못된 이름은 요청 없이 막음) + 본문 체크 끄기, [빼기]
  let before=s.calls.length;const mi=s.g('of-vault-mask-input');mi.value='박서연, 최';mi.oninput();s.g('of-vault-mask-save').click();await tick();
  assert.equal(s.calls.length,before);assert.match(s.text('of-vault-step-2-state'),/가릴 이름은 한글 2~5자로, 겹치지 않게 적어 주세요/);
  mi.value='박서연,  김민준';mi.oninput();const mb=s.g('of-vault-mask-body');mb.checked=false;mb.onchange();s.g('of-vault-mask-save').click();await tick();
  sv=saves().at(-1);assert.deepEqual(sv.settings.mask_names,['김민준','박서연']);assert.equal(sv.settings.mask_body,false);
  s.g('of-vault-mask-list').all().find(e=>e.tagName==='BUTTON').click();await tick();
  sv=saves().at(-1);assert.deepEqual(sv.settings.mask_names,[]);
  assert.equal(s.window.OmniForgeVaultSync.readable({code:'VAULT_SYNC_MASK_NAMES_INVALID'}),'가릴 이름은 한글 2~5자로, 겹치지 않게 적어 주세요.');
  checks.push('E typed names (comma separated) are checked on screen, saved with the 본문 checkbox; [빼기] removes a saved name');
  // D: 다시 시도 → 선택 + start body retry, job.retried 문구
  s.g('of-vault-preview').click();await tick(30);
  const r2=retry('수업/깨짐.hwp');r2.checked=true;r2.onchange();assert.equal(main('수업/깨짐.hwp').checked,true);assert.equal(s.text('of-vault-start'),'선택한 2개 볼트에 저장');
  assert.match(s.text('of-vault-start-detail'),/그중 다시 시도 1개/);s.g('of-vault-start').click();assert.equal(s.dialog(),null);await tick(30);
  const sb=s.calls.find(c=>c.action==='start').body;assert.deepEqual(Object.keys(sb).sort(),['collect_failed','new_versions','preview_id','retry','selected']);
  assert.deepEqual([...sb.selected].sort(),['수업/깨짐.hwp','수업/이지서 계획.pdf']);assert.deepEqual(sb.retry,['수업/깨짐.hwp']);assert.deepEqual(sb.new_versions,[]);assert.equal(sb.preview_id,PV);
  assert.equal(stat,2);assert.match(retriedText,/실패했던 문서를 다시 변환하는 중/);assert.doesNotMatch(s.text('of-vault-job'),/다시 변환하는 중/,'only while the job runs');
  assert.match(retriedText,/긴 PDF를 끝난 부분부터 이어서 바꾸는 중이에요\(2번째\)/);assert.doesNotMatch(s.text('of-vault-job'),/이어서 바꾸는 중/,'long-PDF rounds are named only while the job runs');
  for(const [code,text] of [['VAULT_SYNC_CONVERSION_DEFERRED_FAILED',/다음 미리보기에서 다시 시도하거나 건너뛸 수 있어요/],['VAULT_SYNC_PUBLISHING',/볼트에 저장하는 중이라 잠시 후 종료할 수 있어요/]])assert.match(s.window.OmniForgeVaultSync.readable({code}),text);
  checks.push('D [다시 시도] selects the failed document and sends it in start retry only; a retried job reads 실패했던 문서를 다시 변환하는 중');
 }
 {
  // F: [멈추기] → 멈추는 중 → 멈췄어요 → [이어하기]: 새 미리보기에서 남은 문서만 골라 확인창
  let cancelled=false,previews=0;const events=[];
  const job=extra=>({id:'job9',state:'converting',queue_id:'q',total:3,conversion:{state:'running',counts:{completed:1},active:[{name:'활동.pdf',folder:'동아리'}]},published:[],failed:[],error:null,stop_requested:false,remaining:0,...extra});
  const s=setup({open:()=>opened(1,[{source:'수업',vault:'수업',status:'same',candidates:[]},{source:'동아리',vault:'동아리A',status:'saved',candidates:[]}]),
   preview:()=>({id:'pv'+(++previews),state:'running',done:0,total:6}),'preview-status':b=>({id:b.preview_id,state:'ready',done:6,total:6,result:result()}),
   start:b=>job({total:b.selected.length+b.new_versions.length}),
   cancel:()=>{cancelled=true;return job({stop_requested:true});},
   status:()=>cancelled?job({state:'stopped',stop_requested:true,remaining:2,conversion:{state:'cancelled',counts:{completed:1}},published:[{rel:'수업/계획.pdf',note:'수업/계획.md',attachments:[]}],resume:{selected:['동아리/활동.pdf'],new_versions:['수업/평가.hwp']}}):job()});
  s.doc.addEventListener('omniforge:vault-sync-status',e=>events.push(e.detail));
  s.picks.push(S,T);s.g('of-vault-pick-source').click();await tick();s.g('of-vault-pick-target').click();await tick(30);
  
  s.g('of-vault-start').click();await tick(3);
  // 작업 중에도 끝난 카드를 [보기]로 펼쳐 볼 수 있다(고칠 수는 없다).
  {const fix=s.g('of-vault-step-1-fix'),body=s.g('of-vault-step-1-body'),note=s.g('of-vault-step-1-view-only');
   assert.equal(fix.hidden,false,'a finished card offers [보기] while the job runs');assert.equal(fix.textContent,'보기');assert.equal(body.hidden,true);
   fix.click();assert.equal(body.hidden,false,'[보기] opens the card');assert.equal(fix.textContent,'접기');assert.equal(note.hidden,false);
   assert.equal(s.g('of-vault-pick-source').disabled,true,'its controls stay locked');assert.equal(s.g('of-vault-step-4').dataset.state,'now','④ stays the current step');
   assert.equal(s.g('of-vault-step-3-fix').textContent,'보기');s.g('of-vault-step-3-fix').click();assert.equal(s.g('of-vault-step-3-body').hidden,false);assert.equal(body.hidden,true,'one viewed card at a time');
   s.g('of-vault-step-3-fix').click();assert.equal(s.g('of-vault-step-3-body').hidden,true,'[접기] folds it again');
   s.g('of-vault-step-2-fix').click();assert.equal(s.g('of-vault-step-2-body').hidden,false);
   checks.push('while a job runs, finished cards open with [보기] (one at a time, controls locked, ④ stays current) and fold with [접기]');}
  const stop=s.g('of-vault-stop');assert.ok(stop,'[멈추기] while converting');assert.match(s.text('of-vault-job'),/지금까지 MD로 바꾼 문서만 볼트에 저장하고 멈춰요/);
  stop.click();assert.match(s.text('of-vault-job'),/^멈추는 중이에요/,'the label changes at once');assert.equal(s.g('of-vault-stop'),null,'no second press');
  await tick(30);
  assert.deepEqual(s.calls.filter(c=>c.action==='cancel').map(c=>c.body),[{job_id:'job9'}]);
  assert.match(s.text('of-vault-job'),/^멈췄어요/);assert.match(s.text('of-vault-job'),/볼트에 저장한 노트 1개/);assert.match(s.text('of-vault-job'),/아직 저장하지 않은 문서 2개/);
  assert.match(s.text('of-vault-job'),/이미 MD로 바꾼 문서는 다시 바꾸지 않고/);assert.equal(s.text('of-vault-step-4-summary'),'멈췄어요');
  assert.ok(events.some(e=>e.job?.stop_requested&&e.job.state==='converting'),'the top line hears 멈추는 중');assert.equal(events.at(-1).job.state,'stopped');
  checks.push('F [멈추기] sends cancel once, reads 멈추는 중 at once, then 멈췄어요 with saved and remaining counts and an [이어하기] button');
  const before=previews;s.g('of-vault-resume').click();await tick(30);
  assert.equal(previews,before+1,'a new preview');assert.equal(s.dialog()?.title,'이어하기');
  assert.match(s.dialog().body.textContent,/남은 문서 2개/);assert.equal(s.dialog().body.all().find(e=>e.id==='of-vault-resume-go').textContent,'2개 이어서 저장');
  s.dialog().body.all().find(e=>e.id==='of-vault-resume-go').click();await tick(3);
  const sb=s.calls.filter(c=>c.action==='start').at(-1).body;assert.deepEqual(sb.selected,['동아리/활동.pdf']);assert.deepEqual(sb.new_versions,['수업/평가.hwp']);
  checks.push('F [이어하기] makes a new preview, picks only the remaining documents still new/changed and offers them in the [이어하기] window');
  assert.equal(s.window.OmniForgeVaultSync.readable({code:'VAULT_SYNC_STOP_FAILED'}),'지금은 멈추지 못했어요. 잠시 뒤 [멈추기]를 다시 눌러 주세요.');
 }
 {
  // G: 앱을 다시 켬 · 멈춘 기록 → ④에 원본·볼트·[이어하기], 누르면 그 두 폴더를 열고 미리보기 → 남은 문서만 골라 확인창
  const last={job_id:'old',state:'stopped',live:false,source_root:S,target_root:T,selected:['수업/계획.pdf'],new_versions:[],total:3,published:2,failed:0,remaining:1};
  const events=[];
  const s=setup({recent:()=>({last_job:last}),open:()=>opened(1,[{source:'수업',vault:'수업',status:'same',candidates:[]}]),
   preview:()=>({id:'pv-g',state:'ready',done:6,total:6,result:result()}),'preview-status':b=>({id:b.preview_id,state:'ready',done:6,total:6,result:result()})});
  s.doc.addEventListener('omniforge:vault-sync-status',e=>events.push(e.detail));
  await tick();
  assert.equal(s.recent.length,1);assert.equal(s.g('of-vault-last').hidden,false);
  assert.match(s.text('of-vault-last'),/^멈췄어요원본: .*200-활동볼트: .*볼트에 저장한 노트 2개 · 아직 저장하지 않은 문서 1개이어하기/);
  assert.equal(s.g('of-vault-step-4').dataset.state,'now');assert.equal(events.at(-1).last.state,'stopped');
  s.g('of-vault-last').all().find(e=>e.id==='of-vault-resume').click();await tick(30);
  assert.deepEqual(s.calls.map(c=>c.action),['open','preview']);assert.equal(s.text('of-vault-source-path'),S);
  assert.equal(s.dialog().title,'이어하기');assert.match(s.dialog().body.textContent,/남은 문서 1개/);
  checks.push('G after a restart the stopped record shows both folders and counts; [이어하기] opens them, previews and picks only what was left');
  // interrupted wording; a live job is followed again
  const t=setup({recent:()=>({last_job:{...last,state:'interrupted',total:5}})});await tick();
  assert.match(t.text('of-vault-last'),/^앱이 꺼져서 저장이 중간에 멈췄어요.*고른 문서 5개 중 저장이 끝나기 전에 앱이 꺼졌어요/);
  let polls=0;const u=setup({recent:()=>({last_job:{...last,live:true,state:'converting',job:{id:'live',state:'converting',total:2,conversion:null,published:[],failed:[]}}}),
   status:()=>({id:'live',state:++polls<3?'converting':'finished',total:2,conversion:null,published:[],failed:[]})});await tick(1);
  assert.equal(u.text('of-vault-source-path'),S);assert.ok(u.g('of-vault-stop'),'[멈추기] on the followed job');assert.equal(u.g('of-vault-last').hidden,true);
  await tick(20);assert.equal(polls,3,'a reopened page polls the running job until it ends');assert.match(u.text('of-vault-job'),/^저장을 마쳤어요/);
  checks.push('G an interrupted record says the app was closed; a running job is followed again with its folders and [멈추기]');
  // 앱을 켠 채 멈춘 작업: 다시 연 화면이 그 작업을 따라가 [이어하기]를 보이고, 원본 경로는 서버가 가린 표시로 보인다
  const SS='/Users/teacher/Documents/김○상 자료/200-활동',RS='/Users/teacher/Documents/김가상 자료/200-활동';
  const v=setup({recent:()=>({last_job:{...last,source_root:RS,source_root_display:SS,live:true,job:{id:'old',state:'stopped',total:3,conversion:null,published:[],failed:[],remaining:1,resume:{selected:['수업/계획.pdf'],new_versions:[]}}}}),
   open:()=>({...opened(1,[{source:'수업',vault:'수업',status:'same',candidates:[]}]),source_root:RS,source_display:SS})});await tick(3);
  assert.equal(v.text('of-vault-source-path'),SS);assert.match(v.text('of-vault-job'),/^멈췄어요.*아직 저장하지 않은 문서 1개/);assert.ok(v.g('of-vault-resume'),'[이어하기] after a reload');assert.equal(v.g('of-vault-resume').dataset.vaultNext,'true','a stopped save: [이어하기] is the next button');
  assert.deepEqual(v.calls.filter(c=>c.action==='status'),[],'a stopped job is not polled');
  const w=setup({recent:()=>({last_job:{...last,source_root:RS,source_root_display:SS}})});await tick();
  assert.match(w.text('of-vault-last'),/원본: \/Users\/teacher\/Documents\/김○상 자료\/200-활동볼트/);assert.doesNotMatch(w.text('of-vault-last'),/김가상/);
  w.g('of-vault-last').all().find(e=>e.id==='of-vault-resume').click();await tick(30);
  assert.equal(w.calls.find(c=>c.action==='open').body.source_root,RS,'open sends the real folder');assert.equal(w.text('of-vault-source-path'),SS);
  w.picks.push('/Users/teacher/Other/200-활동');w.g('of-vault-pick-target').click();await tick();assert.equal(w.text('of-vault-source-path'),RS,'another vault folder: that pair\'s list is not known before [열기]');
  checks.push('G a job stopped while the app stayed open is followed again on reload with [이어하기]; the source folder shows the server-hidden path on screen and the real one in requests');
  const x=setup({recent:()=>({last_job:{...last,live:true,state:'converting',job:{id:'c',state:'finished',total:3,conversion:{state:'finished',counts:{completed:1,failed:1,failure_blocked:1}},published:[],failed:[]}}})});await tick(3);
  assert.match(x.text('of-vault-job'),/MD로 바꾼 문서 1 \/ 3개 · 바꾸지 못한 문서 2개/,'failure_blocked counts as not converted, like the top line');
  checks.push('the ④ box counts failed, deferred and blocked documents as 바꾸지 못한 문서');
  const pz=setup({recent:()=>({last_job:{...last,live:true,state:'converting',job:{id:'p',state:'converting',total:675,conversion:{state:'running',counts:{completed:2},active:[],preparing:{name:'김○상 교재.pptx',folder:'210-AI/강의'}},published:[],failed:[]}}}),
   status:()=>({id:'p',state:'finished',total:675,conversion:{state:'finished',counts:{completed:675}},published:[],failed:[]})});await tick(1);
  assert.equal(pz.text('of-vault-current'),'지금 준비하는 문서: 김○상 교재.pptx (폴더: 210-AI/강의) · 원본을 확인하고 문서를 살펴보는 중이에요');
  await tick(20);
  checks.push('④ names the document being prepared while none shows as running yet');
  const cf=setup({recent:()=>({last_job:{...last,live:true,state:'converting',job:{id:'cf',state:'converting',total:82,conversion:{state:'running',counts:{completed:5,failed:2},active:[{name:'평가.pdf',folder:'연수'}],
   failed:[{name:'큰표.xlsx',folder:'a',error:'VAULT_SYNC_CONVERSION_FAILED',reason:'LIBRARY_MEMORY_BUDGET_EXCEEDED'},{name:'옛글.hwp',folder:'',error:'VAULT_SYNC_CONVERSION_FAILED',reason:null}]},published:[],failed:[]}}}),
   status:()=>({id:'cf',state:'finished',total:82,conversion:{state:'finished',counts:{completed:80,failed:2}},published:[],failed:[]})});await tick(1);
  const cfBox=cf.g('of-vault-conv-failed');assert.ok(cfBox,'a live list of documents not converted yet');assert.equal(cfBox.open,false,'folded by default');
  assert.match(cf.text('of-vault-conv-failed'),/바꾸지 못한 문서 보기 \(2개\)/);
  assert.match(cf.text('of-vault-conv-failed'),/큰표\.xlsx \(폴더: a\) · 변환기 메모리가 차서 이번에는 바꾸지 못했어요/);
  assert.match(cf.text('of-vault-conv-failed'),/옛글\.hwp \(폴더: 원본 폴더 맨 위\) · /);
  await tick(20);assert.equal(cf.g('of-vault-conv-failed'),null,'the live list leaves once conversion is over (the finished list takes over)');
  checks.push('④ lists, while converting, which documents could not be converted and why, folded under the count');
  const cg=setup({recent:()=>({last_job:{...last,live:true,state:'converting',job:{id:'cg',state:'converting',total:26,conversion:{state:'running',counts:{failed:1,deferred_failed:2},active:[],
   failed:[{name:'요령.pdf',folder:'매뉴얼',error:'VAULT_SYNC_CONVERSION_DEFERRED_FAILED',reason:'LIBRARY_FILE_TIMEOUT',carried:true},{name:'새.pdf',folder:'매뉴얼',error:'VAULT_SYNC_CONVERSION_FAILED',reason:'CONVERTER_NONZERO_EXIT',carried:false},
    {name:'그림.pdf',folder:'매뉴얼',error:'VAULT_SYNC_CONVERSION_DEFERRED_FAILED',reason:'PDF_SOURCE_EMBEDDED_IMAGE_FORMAT_UNVERIFIED',carried:true}]},published:[],failed:[]}}}),
   status:()=>({id:'cg',state:'finished',total:26,conversion:{state:'finished',counts:{completed:23,failed:3}},published:[],failed:[]})});await tick(1);
  const cgText=cg.text('of-vault-conv-failed');
  assert.match(cgText,/바꾸지 못한 문서 보기 \(3개 · 이번에 실패 1 · 지난번 실패라 건너뜀 2\)/);
  assert.match(cgText,/이번에 바꾸다 실패한 문서 1개새\.pdf \(폴더: 매뉴얼\) · 변환기가 이 문서를 바꾸다가 오류로 멈췄어요/);
  assert.match(cgText,/지난번에 실패해서 이번에는 다시 바꾸지 않은 문서 2개/);assert.ok(cgText.indexOf('새.pdf')<cgText.indexOf('요령.pdf'),'this run first');
  assert.match(cgText,/요령\.pdf \(폴더: 매뉴얼\) · 지난번 원인: 문서 하나에 정해진 시간 안에 변환을 끝내지 못했어요/);
  assert.match(cgText,/그림\.pdf \(폴더: 매뉴얼\) · 지난번 원인: PDF 안에 이 앱이 다루지 못하는 형식의 그림/);
  await tick(20);
  checks.push('the live list separates documents that failed in this run from earlier failures skipped this time, and names timeout, converter error and PDF image format in their own words');
  const ps=setup({recent:()=>({last_job:{...last,live:true,job:{id:'ps',state:'stopped',total:3,stop_requested:false,stop_reason:'LIBRARY_MEMORY_BUDGET_EXCEEDED',remaining:2,conversion:{state:'stopped',counts:{failed:1}},published:[],failed:[{rel:'a/큰표.xlsx',error:'VAULT_SYNC_CONVERSION_FAILED',reason:'LIBRARY_MEMORY_BUDGET_EXCEEDED'}],resume:{selected:['a/남음.pdf'],new_versions:[]}}}})});await tick(3);
  assert.equal(ps.text('of-vault-stop-reason'),'변환기가 안전을 위해 중간에 멈췄어요: 변환기가 쓰는 메모리가 한도를 넘었어요(문서를 여러 개 바꾸는 동안 쌓여요). [이어하기]를 누르면 새 변환기로 나머지를 이어서 바꿔요. 멈출 때 바꾸던 문서는 실패로 남았지만 다시 시도하면 될 수 있어요.');
  assert.match(ps.text('of-vault-job'),/아직 저장하지 않은 문서 2개/);assert.match(ps.text('of-vault-failed'),/a\/큰표\.xlsx · 변환기 메모리가 차서 이번에는 바꾸지 못했어요\. 문서의 문제가 아닐 수 있어요\. 다시 시도해 보세요\./);assert.ok(ps.g('of-vault-resume'));
  const stopped=(reason,limits)=>setup({recent:()=>({failure_limits:limits,last_job:{...last,live:true,job:{id:'pr',state:'stopped',total:2,stop_requested:false,stop_reason:reason,remaining:2,conversion:{state:'stopped',counts:{}},published:[],failed:[],resume:{selected:['a/남음.pdf'],new_versions:[]}}}})});
  const pr=stopped('LIBRARY_STORAGE_RESERVE',{free_bytes:50*1024**3});await tick(3);
  assert.equal(pr.text('of-vault-stop-reason'),'변환기가 안전을 위해 중간에 멈췄어요: 디스크에 남은 공간이 50GB보다 적어요. 휴지통을 비우는 등 공간을 늘린 뒤 이어해 주세요. [이어하기]를 누르면 남은 문서를 이어서 바꿔요.');
  const pn=stopped('LIBRARY_STORAGE_RESERVE',undefined);await tick(3);assert.match(pn.text('of-vault-stop-reason'),/멈췄어요: 디스크에 남은 공간이 부족해요\. 휴지통을/);
  const pu=stopped('PROTECTIVE_STOP_REQUIRES_REVIEW',undefined);await tick(3);
  assert.equal(pu.text('of-vault-stop-reason'),'변환기가 안전을 위해 중간에 멈췄어요: 원인을 확인하지 못했어요. 디스크에 남은 공간과 맥의 메모리를 확인해 주세요. [이어하기]를 누르면 남은 문서를 이어서 바꿔요.');
  const pc=stopped('LIBRARY_SOMETHING_NEW',undefined);await tick(3);assert.match(pc.text('of-vault-stop-reason'),/확인해 주세요 \(원인 코드: LIBRARY_SOMETHING_NEW\)\. \[이어하기\]/);
  checks.push('a stop for low disk space names the free space the converter needs, and a stop with no known reason says so instead of saying nothing');
  checks.push('a protective stop reads as the converter stopping to stay safe, with its reason, [이어하기] and the remaining count; the oversized document stays a failure, and with no failed document the sentence does not mention one');
 }
 // ---- 2026-10-25 추가: 실패 원인별 문장과 기본 선택(일시적 원인만 미리 고르고 [다시 시도] 권장, 영구적 원인은 [건너뛰기] 권장)
 {const fail=(rel,reason)=>({rel,ext:'pdf',bytes:10,sha256:F,vault_dir:'수업',status:'new',basis:'no_match',candidates:[],note_name:rel.slice(3,-4)+'.md',last_failure:'VAULT_SYNC_CONVERSION_FAILED',...(reason?{last_failure_reason:reason}:{})});
  const causeItems=[fail('수업/암호.pdf','PASSWORD_REQUIRED'),fail('수업/잠김.pdf','DOCUMENT_ENCRYPTED'),fail('수업/스캔.pdf','OCR_REQUIRED_NO_EXTRACTABLE_TEXT'),
   fail('수업/큰문서.pdf','DOCUMENT_MEMORY_BUDGET_EXCEEDED'),fail('수업/도구.pdf','EXISTING_CONVERTER_MISSING'),fail('수업/시간.pdf','LIBRARY_FILE_TIMEOUT'),
   fail('수업/취소.pdf','LIBRARY_FILE_CANCELLED'),fail('수업/형식.pdf','SOURCE_FORMAT_UNKNOWN'),fail('수업/빈.pdf','SOURCE_EMPTY'),
   fail('수업/모름.pdf','SOMETHING_NEW'),fail('수업/옛기록.pdf')];
  const causeResult=()=>({...result(),counts:{new:causeItems.length,exists:0,changed:0,review:0,excluded:0},items:causeItems,excluded:{groups:{},examples:[]}});
  const s=setup({open:()=>opened(1,[{source:'수업',vault:'수업',status:'same',candidates:[]}]),preview:()=>({id:PV,state:'running',done:0,total:1}),
   'preview-status':()=>({id:PV,state:'ready',done:1,total:1,result:causeResult()}),
   start:b=>({id:'job3',state:'converting',queue_id:'q',total:b.selected.length,conversion:null,published:[],failed:[],error:null,retried:false}),
   status:()=>({id:'job3',state:'finished',queue_id:'q',total:3,retried:true,conversion:{state:'finished',counts:{failed:3}},published:[],
    failed:[{rel:'수업/시간.pdf',error:'VAULT_SYNC_CONVERSION_FAILED',reason:'LIBRARY_FILE_TIMEOUT'},{rel:'수업/스캔.pdf',error:'VAULT_SYNC_CONVERSION_FAILED',reason:'OCR_REQUIRED_NO_EXTRACTABLE_TEXT'},{rel:'수업/취소.pdf',error:'VAULT_SYNC_CONVERSION_FAILED'}],error:null})});
  s.picks.push(S,T);s.g('of-vault-pick-source').click();await tick();s.g('of-vault-pick-target').click();await tick(30);
  
  const inputs=()=>s.g('of-vault-list').querySelectorAll('input'),main=rel=>inputs().find(b=>b.dataset.rel===rel),retry=rel=>inputs().find(b=>b.dataset.retry===rel);
  const row=rel=>main(rel).parentElement,skipBtn=rel=>row(rel).all().find(e=>e.dataset?.skip===rel),rowText=rel=>row(rel).textContent;
  const PLAIN='변환하지 못했어요. 다음 미리보기에서 다시 시도하거나 건너뛸 수 있어요.';
  const expect={
   '수업/암호.pdf':['암호가 걸린 문서예요. 암호를 푼 사본을 원본 폴더에 넣으면 변환할 수 있어요.','skip'],
   '수업/잠김.pdf':['암호가 걸린 문서예요. 암호를 푼 사본을 원본 폴더에 넣으면 변환할 수 있어요.','skip'],
   '수업/스캔.pdf':['글자가 없는 스캔 PDF라서 예전에는 변환하지 못했어요. 이제는 이 Mac 안에서 글자 인식(OCR)으로 읽을 수 있으니 다시 시도해 보세요.','retry'],
   '수업/큰문서.pdf':['문서가 너무 커서 변환하지 못했어요.','skip'],
   '수업/도구.pdf':['일시적인 문제일 수 있어요. 다시 시도해 보세요.','retry'],
   '수업/시간.pdf':['문서 하나에 정해진 시간 안에 변환을 끝내지 못했어요. 긴 PDF는 앱이 쪽을 나눠 끝난 부분부터 이어서 바꾸고, 더 진전이 없을 때만 여기에 남아요. 다시 시도해 볼 수 있고, 쪽을 나눈 사본을 원본 폴더에 넣으면 더 확실해요.','retry'],
   '수업/취소.pdf':['일시적인 문제일 수 있어요. 다시 시도해 보세요.','retry'],
   '수업/형식.pdf':['형식을 알 수 없거나 깨진 파일이에요.','skip'],
   '수업/빈.pdf':['내용이 없는 빈 파일이에요.','skip'],
   '수업/모름.pdf':[PLAIN,'retry'],
   '수업/옛기록.pdf':[PLAIN,'retry']};
  for(const [rel,[sentence,advice]] of Object.entries(expect)){
   assert.ok(rowText(rel).includes('지난번 변환 실패 · '+sentence),rel+': '+rowText(rel));
   assert.equal(main(rel).checked,advice==='retry',rel+' default pick');assert.equal(retry(rel).checked,advice==='retry',rel+' retry box follows');
   assert.equal(retry(rel).parentElement.textContent,advice==='retry'?'다시 시도 (권장)':'다시 시도',rel);
   assert.equal(skipBtn(rel).textContent,advice==='skip'?'건너뛰기로 표시 (권장)':'건너뛰기로 표시',rel);
  }
  assert.equal(s.text('of-vault-start'),'선택한 6개 볼트에 저장');
  checks.push('each library cause reads as its own sentence; transient and unknown/old-record failures start checked with [다시 시도 (권장)], lasting ones start unchecked with [건너뛰기로 표시 (권장)]');
  const RETRIED=['수업/도구.pdf','수업/모름.pdf','수업/스캔.pdf','수업/시간.pdf','수업/옛기록.pdf','수업/취소.pdf'];
  s.g('of-vault-select-none').click();s.g('of-vault-select-all').click();
  assert.deepEqual(inputs().filter(b=>b.dataset.rel&&b.checked).map(b=>b.dataset.rel).sort(),RETRIED);
  assert.match(s.text('of-vault-start-detail'),/그중 다시 시도 6개/);s.g('of-vault-start').click();assert.equal(s.dialog(),null);await tick(30);
  const sb=s.calls.find(c=>c.action==='start').body;assert.deepEqual([...sb.retry].sort(),RETRIED);assert.deepEqual([...sb.selected].sort(),RETRIED);
  checks.push('[이 칸 모두 고르기] adds transient and unknown failures but not lasting ones; they go to start as retry');
  const job=s.text('of-vault-job');
  assert.match(job,/수업\/시간\.pdf · 문서 하나에 정해진 시간 안에 변환을 끝내지 못했어요/);assert.match(job,/수업\/스캔\.pdf · 글자가 없는 스캔 PDF라서 예전에는 변환하지 못했어요/);
  assert.match(job,/수업\/취소\.pdf · 변환하지 못했어요\. 다음 미리보기에서/);
  assert.equal(s.window.OmniForgeVaultSync.failureText('VAULT_SYNC_CONVERSION_FAILED','PASSWORD_REQUIRED'),'암호가 걸린 문서예요. 암호를 푼 사본을 원본 폴더에 넣으면 변환할 수 있어요.');
  assert.equal(s.window.OmniForgeVaultSync.failureText('VAULT_SYNC_CONVERSION_FAILED',undefined),PLAIN);
  const ft=s.window.OmniForgeVaultSync.failureText;
  assert.match(ft('VAULT_SYNC_CONVERSION_FAILED','ANYDOC_MALFORMED_DOCUMENT'),/^변환기가 문서 안의 구조를 읽지 못했어요/);
  assert.match(ft('VAULT_SYNC_CONVERSION_FAILURE_BLOCKED','LIBRARY_SOURCE_SIZE_LIMIT',{source_bytes:256*1048576}),/^원본 파일이 한도\(256MB\)보다 커요/);
  for(const [code,start] of [['EMPTY_MARKDOWN','변환은 됐지만'],['TXT_BINARY_CONTROL_CHARACTER','글 파일(.txt)'],['PDF_JVM_MEMORY_LIMIT','문서가 너무 커서'],['SELECTED_DOCUMENT_CHANGED','변환하는 사이에'],['PNG_PIXEL_RESOURCE_LIMIT','그림 크기']])
   assert.ok(ft('VAULT_SYNC_CONVERSION_FAILED',code).startsWith(start),code);
  assert.equal(ft('VAULT_SYNC_CONVERSION_FAILED','SOME_NEW_CODE'),PLAIN+' (원인 코드: SOME_NEW_CODE)','a code without a sentence is still shown');
  assert.equal(ft('VAULT_SYNC_CONVERSION_FAILED','free text'),PLAIN,'only code-shaped reasons are appended');
  checks.push('the finished job lists each failed document with its cause sentence (reason), falling back to the plain one; real-record codes have sentences and a code without one is shown after the plain sentence');
 }
 // ---- 2026-10-25 추가: 화면에는 서버가 가린 rel_display, 고르기·시작 요청에는 원래 rel
 {const R='수업/김가상 계획.pdf',RS='수업/김○상 계획.pdf',X='수업/김가상 깨짐.hwp',XS='수업/김○상 깨짐.hwp';let stat=0;
  const maskItems=[{rel:R,rel_display:RS,ext:'pdf',bytes:10,sha256:H,vault_dir:'수업',status:'new',basis:'no_match',candidates:[]},
   {rel:'수업/김가상 사본.pdf',rel_display:'수업/김○상 사본.pdf',ext:'pdf',bytes:10,sha256:H,vault_dir:'수업',status:'new',basis:'no_match',candidates:[],duplicate_of:R,duplicate_of_display:RS},
   {rel:X,rel_display:XS,ext:'hwp',bytes:10,sha256:F,vault_dir:'수업',status:'new',basis:'no_match',candidates:[],last_failure:'VAULT_SYNC_CONVERSION_FAILED'}];
  const maskResult=()=>({...result(),counts:{new:3,exists:0,changed:0,review:0,excluded:1},items:maskItems,
   excluded:{groups:{unsupported:{jpg:1}},examples:[{rel:'수업/김가상.jpg',rel_display:'수업/김○상.jpg',ext:'jpg',reason:'unsupported'}]},mask_names:['김가상'],mask_body:true});
  const m=setup({open:()=>openedMask(1),save:b=>({pair_id:'p',settings_version:b.expected_version+1}),
   preview:()=>({id:PV,state:'running',done:0,total:3}),'preview-status':()=>({id:PV,state:'ready',done:3,total:3,result:maskResult()}),
   start:b=>({id:'job3',state:'converting',queue_id:'q',total:b.selected.length,conversion:null,published:[],failed:[],error:null}),
   status:()=>(++stat,{id:'job3',state:'finished',queue_id:'q',total:1,conversion:{state:'finished',counts:{completed:1}},
    published:[{rel:R,rel_display:RS,note:'수업/김○상 계획.md'}],failed:[{rel:X,rel_display:XS,error:'VAULT_SYNC_SOURCE_CHANGED'}],error:null})});
  m.picks.push(S,T);m.g('of-vault-pick-source').click();await tick();m.g('of-vault-pick-target').click();await tick(30);
  
  const list=()=>m.text('of-vault-list'),inputs=()=>m.g('of-vault-list').querySelectorAll('input');
  assert.match(list(),/수업\/김○상 계획\.pdf/);assert.match(list(),/같은 내용 원본이 이미 있음: 수업\/김○상 계획\.pdf/);assert.doesNotMatch(list(),/김가상/);
  const check=inputs().find(b=>b.dataset.rel===R);assert.ok(check,'checkbox keeps the real rel');assert.equal(check.getAttribute('aria-label'),RS+' 저장');
  assert.equal(inputs().find(b=>b.dataset.retry===X).getAttribute('aria-label'),XS+' 다시 시도');
  m.g('of-vault-count-excluded').click();assert.match(list(),/수업\/김○상\.jpg/);assert.doesNotMatch(list(),/김가상/);m.g('of-vault-count-new').click();
  m.g('of-vault-list').all().find(e=>e.dataset?.skip===X).click();await tick();
  assert.deepEqual(m.calls.filter(c=>c.action==='save').at(-1).body.settings.pairs[X],{skip:true,sha256:F},'skip saves under the real rel');
  assert.match(m.text('of-vault-warnings'),/‘수업\/김○상 깨짐\.hwp’ 문서를 건너뛰기로 표시했어요/);
  m.g('of-vault-preview').click();await tick(30);m.g('of-vault-start').click();await tick(30);
  assert.deepEqual(m.calls.find(c=>c.action==='start').body.selected,[R,X],'start sends the real rel (the unknown failure is retried by default)');assert.deepEqual(m.calls.find(c=>c.action==='start').body.retry,[X]);
  assert.equal(stat,1);assert.match(m.text('of-vault-failed'),/수업\/김○상 깨짐\.hwp · /);assert.doesNotMatch(m.text('of-vault-job'),/김가상/);
  checks.push('rel_display: list rows, duplicate note, excluded examples, aria labels, skip message and failed list show the hidden name; selection, skip and start still send the real rel');
 }
 // ---- 2026-11-03 (3단위): 새 폴더 연결은 서버 기본값(md·csv 포함, png 제외)이 켜져 보이고, 저장된 naming은 선택 칸에 그대로 보인다.
 {const DEF=['pdf','hwp','txt','md','markdown','csv'],SUP=[...DEF,'png'];
  const fresh=()=>({...opened(1,[{source:'수업',vault:'수업',status:'same',candidates:[]}]),settings:{folders:{},pairs:{},extensions:DEF,mask_names:[],mask_body:true,naming:'same'},supported_extensions:SUP,default_extensions:DEF});
  const f=setup({open:fresh,save:b=>({pair_id:'p',settings_version:b.expected_version+1})});
  f.picks.push(S,T);f.g('of-vault-pick-source').click();await tick();f.g('of-vault-pick-target').click();await tick();
  assert.deepEqual(SUP.map(e=>[e,f.g('of-vault-ext-'+e).checked]),[...DEF.map(e=>[e,true]),['png',false]],'md/markdown/csv are on by default, png is off');
  assert.equal(f.g('of-vault-naming-select').value,'same');
  f.g('of-vault-save-folders').click();await tick();
  const fs1=f.calls.filter(c=>c.action==='save').at(-1).body.settings;assert.deepEqual(fs1.extensions,DEF);assert.equal(fs1.naming,'same');
  const d=setup({open:()=>({...fresh(),settings:{folders:{},pairs:{},extensions:['pdf','md'],mask_names:[],mask_body:true,naming:'date'}}),save:b=>({pair_id:'p',settings_version:b.expected_version+1})});
  d.picks.push(S,T);d.g('of-vault-pick-source').click();await tick();d.g('of-vault-pick-target').click();await tick();
  assert.equal(d.g('of-vault-naming-select').value,'date','a saved rule shows in the select');assert.match(d.text('of-vault-naming-example'),/운영 계획_\d{4}-\d{2}-\d{2}\.md · 원본이 바뀐 새 판은 뒤에 _날짜를 붙여요\(날짜가 같으면 한 번만\)/);
  assert.deepEqual(['pdf','md','csv'].map(e=>d.g('of-vault-ext-'+e).checked),[true,true,false],'a saved extension list wins over the default');
  d.g('of-vault-save-folders').click();await tick();assert.equal(d.calls.filter(c=>c.action==='save').at(-1).body.settings.naming,'date');
  checks.push('② a new pair shows md/markdown/csv on and png off from the server defaults; a saved naming/extension list is shown and re-sent as is');
 }
 // ---- 2026-11-05 (편의 2): B 실데이터 실패 코드 11개의 문장·한도 숫자, C1 끝난 카드 접힘·[고치기], C2 ③ 지난번 실패 묶음·일괄 버튼, C3 ③ 바닥 고정 줄, A 제외 표 열 class
 {const PLAIN2='변환하지 못했어요. 다음 미리보기에서 다시 시도하거나 건너뛸 수 있어요.',LIMITS={pdf_pages:128,pdf_bytes:32*1048576,package_bytes:64*1048576};
  const fail=(rel,reason)=>({rel,ext:rel.split('.').pop(),bytes:10,sha256:F,vault_dir:'수업',status:'new',basis:'no_match',candidates:[],note_name:rel.slice(3,-4)+'.md',last_failure:'VAULT_SYNC_CONVERSION_FAILED',...(reason?{last_failure_reason:reason}:{})});
  const fresh=rel=>({rel,ext:'pdf',bytes:10,sha256:H,vault_dir:'수업',status:'new',basis:'no_match',candidates:[]});
  const newItems=[fresh('수업/새1.pdf'),fail('수업/쪽수.pdf','PDF_SOURCE_ADMISSION_PAGE_LIMIT'),fresh('수업/새2.pdf'),fail('수업/용량.pdf','PDF_SOURCE_CONTAINER_BYTE_LIMIT'),fail('수업/묶음.pdf','LIBRARY_OUTPUT_PACKAGE_LIMIT'),
   fail('수업/표.xlsx','SOURCE_TABLE_RESOURCE_LIMIT'),fail('수업/슬라이드.pptx','PPTX_SLIDE_RESOURCE_LIMIT'),fail('수업/연결.pptx','PPTX_SLIDE_RELATIONSHIP_INVALID'),fail('수업/옛.ppt','PPT_TEXT_REFERENCE_AMBIGUOUS'),
   fail('수업/첨부.hwp','BUNDLE_LINK_ASSET_MISSING'),fail('수업/참조.hwp','BUNDLE_COMPACT_REFERENCE_UNSUPPORTED'),fail('수업/한글.hwp','SOURCE_HANCOM_INVENTORY_BINDING_MISMATCH'),fail('수업/희미.pdf','PDF_SOURCE_TEXT_PAGE_EMPTY_REVIEW_REQUIRED'),fail('수업/모름.pdf','SOMETHING_NEW')];
  const res=()=>({...result(),counts:{new:newItems.length,exists:0,changed:0,review:0,excluded:2},items:newItems});
  let saves=0,finish=false;
  const s=setup({open:()=>({...opened(1,[{source:'수업',vault:'수업',status:'same',candidates:[]}]),failure_limits:LIMITS}),save:b=>{saves++;return {pair_id:'p',settings_version:b.expected_version+1};},
   preview:()=>({id:PV,state:'running',done:0,total:1}),'preview-status':()=>({id:PV,state:'ready',done:1,total:1,result:res()}),
   start:b=>({id:'job5',state:'converting',queue_id:'q',total:b.selected.length,conversion:null,published:[],failed:[],error:null}),
   status:()=>({id:'job5',state:finish?'finished':'converting',queue_id:'q',total:5,conversion:{state:finish?'finished':'running',counts:{completed:finish?5:0}},published:[],failed:[],error:null})});
  const V=()=>s.window.OmniForgeVaultSync,M=V().model,J=v=>JSON.parse(JSON.stringify(v));  // vm arrays are not reference-equal to host arrays
  // model: 끝난 카드만 접고, [고치기]로 다시 연 카드는 now·그 뒤는 later; 작업 중에는 [고치기] 없음; 오류 안내가 남은 카드는 접지 않음
  assert.deepEqual(J(M.cardStates(3,0,false).map(c=>[c.state,c.open,c.fix,c.back])),[['done',false,true,false],['done',false,true,false],['now',true,false,false],['later',false,false,false]],'a card whose turn has not come is folded too');
  assert.deepEqual(J(M.cardStates(3,2,false).map(c=>[c.state,c.open,c.fix,c.back])),[['done',false,true,false],['now',true,false,true],['later',false,false,false],['later',false,false,false]]);
  assert.deepEqual(J(M.cardStates(3,3,false).map(c=>c.state)),['done','done','now','later'],'reopening the current card means nothing');
  assert.deepEqual(J(M.cardStates(4,0,true).map(c=>c.fix)),[false,false,false,false],'no [고치기] while a job runs');
  assert.deepEqual(J(M.cardStates(4,0,true,null,2).map(c=>[c.state,c.open,c.view,c.seen])),[['done',false,true,false],['done',true,true,true],['done',false,true,false],['now',true,false,false]],'while a job runs a finished card can be viewed');
  assert.deepEqual(J(M.cardStates(4,0,false,null,2).map(c=>[c.open,c.view,c.seen])),[[false,false,false],[false,false,false],[false,false,false],[true,false,false]],'viewing means nothing once unlocked');
  assert.deepEqual(J(M.cardStates(3,0,false,new Set([2])).map(c=>c.open)),[false,true,true,false],'a card with an error note stays open');
  assert.deepEqual(J(M.cardStates(3,0,false,null,0,new Set([4])).map(c=>[c.open,c.peek])),[[false,false],[false,false],[true,false],[true,false]],'the card that holds the next button stays open and needs no [보기]');
  assert.deepEqual(J(M.cardStates(1,0,false,null,0,null,3).map(c=>[c.open,c.peek,c.peeked])),[[true,false,false],[false,true,false],[true,true,true],[false,true,false]],'a folded later card opens with [보기]');
  assert.deepEqual(J(M.splitFailed(newItems).fresh.map(i=>i.rel)),['수업/새1.pdf','수업/새2.pdf']);assert.equal(M.splitFailed(newItems).failed.length,12);
  assert.equal(M.failureAdvice({last_failure:'X'}),'retry');assert.equal(M.failureAdvice({last_failure:'X',last_failure_reason:'PASSWORD_REQUIRED'}),'skip');assert.equal(M.failureAdvice({}),'');
  checks.push('model: cardStates folds finished and not-yet cards (the card of the next button stays open, [보기] peeks), reopens one with [고치기]/[접기], hides [고치기] while locked and keeps an erroring card open; splitFailed; failureAdvice defaults to retry');
  // 다음에 누를 한 곳: 폴더 → 열기 → 미리보기(낡았을 때도) → 저장; 작업 중·결과 보는 중·고른 문서 0개면 없음
  const NA=v=>M.nextAction({locked:false,job:false,opened:false,source:'',target:'',ready:false,total:0,...v});
  assert.deepEqual([NA({}),NA({source:'/s'}),NA({source:'/s',target:'/t'}),NA({opened:true}),NA({opened:true,ready:true,total:3}),NA({opened:true,ready:true}),NA({opened:true,locked:true}),NA({opened:true,ready:true,total:3,job:true}),NA({last:true}),NA({last:true,source:'/s'}),NA({last:true,opened:true}),NA({last:true,locked:true}),NA({opened:true,job:true,stopped:true})],['pick-source','pick-target','open','preview','start','','','','resume','resume','preview','','resume']);
  const nexts=()=>['of-vault-pick-source','of-vault-pick-target','of-vault-open-preview','of-vault-preview','of-vault-start'].filter(id=>s.g(id).dataset.vaultNext==='true');
  assert.deepEqual(nexts(),['of-vault-pick-source'],'before anything is picked the source folder button is next');
  // C1 카드 접힘: 고르기 전 ①은 now(본문 보임); 두 폴더를 고르면 미리보기까지 가서 ①·②는 done(본문 접힘 + [고치기]), ③은 now, ④는 다음 버튼이 있어 펼쳐 둔다
  const card=k=>s.g('of-vault-step-'+k),body=k=>s.g('of-vault-step-'+k+'-body'),fix=k=>s.g('of-vault-step-'+k+'-fix');
  assert.equal(body(1).hidden,false);assert.equal(fix(1).hidden,true);
  assert.deepEqual([2,3,4].map(k=>[body(k).hidden,s.text('of-vault-step-'+k+'-summary')]),[[true,'폴더를 고르면 자동으로 맞춰요'],[true,'폴더를 고르면 자동으로 만들어요'],[true,'미리보기에서 고른 문서를 넣어요']],'folded later cards say what they are for');
  s.picks.push(S,T);s.g('of-vault-pick-source').click();await tick();assert.deepEqual(nexts(),['of-vault-pick-target']);s.g('of-vault-pick-target').click();await tick(30);
  assert.equal(card(1).dataset.state,'done');assert.equal(body(1).hidden,true);assert.equal(fix(1).hidden,false);assert.equal(fix(1).textContent,'고치기');assert.equal(s.text('of-vault-step-1-summary'),'폴더 2개 열림');
  assert.equal(card(2).dataset.state,'done');assert.equal(body(2).hidden,true);assert.equal(fix(2).textContent,'고치기');assert.equal(card(3).dataset.state,'now');assert.equal(body(4).hidden,false,'the save card is open because its button is next');assert.equal(fix(4).hidden,true);assert.deepEqual(nexts(),['of-vault-start'],'preview ready: the save button is next');
  fix(1).click();assert.equal(card(1).dataset.state,'now');assert.equal(body(1).hidden,false);assert.equal(fix(1).textContent,'접기');assert.equal(card(3).dataset.state,'later');assert.equal(body(3).hidden,true);assert.deepEqual(nexts(),['of-vault-start'],'a reopened earlier card does not move the next button');
  fix(1).click();assert.equal(card(1).dataset.state,'done');assert.equal(body(1).hidden,true);
  fix(1).click();s.g('of-vault-preview').click();await tick(30);
  assert.equal(V().state().fixing,0,'making a preview folds the reopened card');assert.deepEqual([1,2,3,4].map(k=>card(k).dataset.state),['done','done','now','later']);assert.deepEqual([1,2,3,4].map(k=>body(k).hidden),[true,true,false,false]);
  assert.ok(nexts().length<=1&&!nexts().includes('of-vault-preview'),'with a fresh preview the preview button is no longer next');
  checks.push('next: exactly one glowing button — folder, folder, (preview), then save; none while locked or with nothing picked');
  checks.push('C1: finished cards fold to the summary line + [고치기]; [고치기] reopens one (it becomes now, later ones dim) and [접기] or moving on (preview) folds it again');
  // B + C2: ③ 지난번 실패 묶음(목록 위, 기본 펼침), 원인별 문장(한도 숫자는 서버 failure_limits), 기본 선택 규칙
  const group=s.g('of-vault-failed-group');assert.ok(group);assert.equal(group.open,true);assert.equal(group.all().find(e=>e.tagName==='SUMMARY').textContent,'지난번 실패 12개');
  const kids=s.g('of-vault-list').children.map(e=>e.id||e.className);assert.ok(kids.indexOf('of-vault-failed-group')<kids.indexOf('of-vault-item'),'the group comes before the fresh rows');
  const inputs=()=>s.g('of-vault-list').querySelectorAll('input'),main=rel=>inputs().find(b=>b.dataset.rel===rel),rowText=rel=>main(rel).parentElement.textContent;
  for(const [rel,sentence,advice] of [['수업/쪽수.pdf','쪽수가 한도(128쪽)를 넘어요. 쪽을 나눈 사본을 원본 폴더에 넣으면 변환할 수 있어요.','skip'],['수업/용량.pdf','PDF 파일이 한도(32MB)를 넘어요.','skip'],['수업/묶음.pdf','변환 결과(본문과 그림)가 노트 하나의 한도(64MB)를 넘고, 쪽 단위로 나눠 저장할 수도 없는 문서예요','skip'],
   ['수업/표.xlsx','표(엑셀 시트)가 너무 커서','skip'],['수업/슬라이드.pptx','슬라이드가 너무 많거나','skip'],['수업/연결.pptx','PPTX 안의 슬라이드 연결 정보가 깨져 있어요','skip'],['수업/옛.ppt','옛 PPT 형식의 글 상자 구조','skip'],
   ['수업/첨부.hwp','앱 안에서 변환 결과를 맞추지 못했어요','retry'],['수업/참조.hwp','앱 안에서 변환 결과를 맞추지 못했어요','retry'],['수업/한글.hwp','앱 안에서 변환 결과를 맞추지 못했어요','retry'],['수업/희미.pdf','글자를 거의 읽어 내지 못한 PDF예요','skip'],['수업/모름.pdf',PLAIN2,'retry']]){
   assert.ok(rowText(rel).includes('지난번 변환 실패 · '+sentence),rel+': '+rowText(rel));assert.equal(main(rel).checked,advice==='retry',rel+' default pick');assert.ok(main(rel).closest('.of-vault-failed-group'),rel+' sits in the group');
  }
  assert.ok(!main('수업/새1.pdf').closest('.of-vault-failed-group'));assert.equal(main('수업/새1.pdf').checked,true);assert.equal(s.text('of-vault-start'),'선택한 6개 볼트에 저장');
  assert.equal(V().failureText('VAULT_SYNC_CONVERSION_FAILED','PDF_SOURCE_ADMISSION_PAGE_LIMIT',{}),'쪽수가 한도를 넘어요. 쪽을 나눈 사본을 원본 폴더에 넣으면 변환할 수 있어요.','without the server limits the sentence has no number');
  checks.push('B: the eleven real-record codes read as their own sentence with a next step; page/byte limits quote the server failure_limits (none → no number); lasting causes start unchecked, internal ones checked');
  // A: 제외 표의 개수 열 class와 첫 열 너비 되돌림(CSS)
  s.g('of-vault-count-excluded').click();const table=s.g('of-vault-list').all().find(e=>e.tagName==='TABLE');assert.ok(table.parentElement.classList.contains('of-vault-excluded-reasons'));
  assert.deepEqual(table.all().filter(e=>e.className==='of-vault-col-count').map(e=>e.textContent),['개수','1','1']);
  const css=fs.readFileSync(path.join(base,'vault_sync.css'),'utf8');assert.ok(css.includes('#of-draft .of-vault-excluded td:first-child,#of-draft .of-vault-excluded th:first-child{width:auto}'),'the shared 27px first column is undone for the excluded tables');
  assert.ok(css.includes('#of-draft #of-vault-steps .of-step-body[hidden]{display:none}'),'a folded card body is really hidden');
  s.g('of-vault-count-new').click();
  checks.push('A: the ③ excluded table marks its count column and the stylesheet undoes the shared checkbox-column width for .of-vault-excluded');
  // C3: ③ 바닥 고정 줄 — 같은 확인창, 체크 따라 숫자 갱신, 주 버튼 표시는 안 붙음, 작업 중 숨김; ④ 줄은 ④가 now가 아니면 숨김
  const dock=s.g('of-vault-dock-3');assert.equal(dock.hidden,false);assert.equal(s.text('of-vault-dock-3-count'),'고른 문서 6개 · 원본과 기존 노트는 그대로 둬요');assert.equal(s.text('of-vault-dock-3-start'),'선택한 6개 볼트에 저장');assert.equal(s.g('of-vault-dock-4').hidden,true);
  assert.equal(s.g('of-vault-dock-3-start').dataset.stepPrimary,undefined,'the copy is not a second primary button');assert.equal(dock.parentElement,card(3));
  const m1=main('수업/새1.pdf');m1.checked=false;m1.onchange();assert.equal(s.text('of-vault-dock-3-count'),'고른 문서 5개 · 원본과 기존 노트는 그대로 둬요');assert.equal(s.text('of-vault-dock-3-start'),'선택한 5개 볼트에 저장');
  // C2: [모두 다시 시도] → 묶음 전부 선택; [모두 건너뛰기로 표시] → 확인 한 번 → save 한 번에 pairs 12개
  s.g('of-vault-retry-all').click();assert.equal(inputs().filter(b=>b.dataset.rel&&b.checked).length,13);assert.equal(s.text('of-vault-dock-3-count'),'고른 문서 13개 · 원본과 기존 노트는 그대로 둬요');
  s.g('of-vault-skip-all').click();assert.match(s.dialog().body.textContent,/지난번 실패 12개를 모두 건너뛰기로 표시해요/);
  s.dialog().body.all().find(e=>e.id==='of-vault-skip-all-go').click();await tick(30);
  assert.equal(saves,1);const sv=s.calls.filter(c=>c.action==='save').at(-1).body.settings.pairs;assert.equal(Object.keys(sv).filter(k=>sv[k].skip===true).length,12);assert.deepEqual(sv['수업/쪽수.pdf'],{skip:true,sha256:F});
  assert.match(s.text('of-vault-warnings'),/지난번 실패 12개를 건너뛰기로 표시했어요/);assert.equal(dock.hidden,true,'no preview, no dock');
  checks.push('C2: [모두 다시 시도] selects the whole group; [모두 건너뛰기로 표시] asks once and saves every pairs[rel]={skip,sha256} in one save');
  s.g('of-vault-preview').click();await tick(30);assert.equal(dock.hidden,false);
  assert.match(s.text('of-vault-start-detail'),/그중 다시 시도 4개/);s.g('of-vault-dock-3-start').click();assert.equal(s.dialog(),null,'the dock button starts at once, like the real one');await tick(5);
  assert.equal(dock.hidden,true,'hidden while the job runs');assert.equal(fix(3).textContent,'보기','no [고치기] while locked: only [보기]');finish=true;await tick(30);assert.equal(fix(3).hidden,false);assert.equal(fix(3).textContent,'고치기','[고치기] is back once the job ends');
  // 하단 고정 줄 아래로 목록이 비치지 않게: 아래 여백은 스크롤 영역(#of-vault-panel)이 아니라 안쪽 묶음(#of-vault-steps)이 갖는다.
  {const sheet=fs.readFileSync(path.join(base,'vault_sync.css'),'utf8'),panelRule=sheet.match(/#of-draft #of-vault-panel:not\(\[hidden\]\)\{[^}]*\}/)?.[0]||'';
   assert.match(panelRule,/padding:12px 14px 0[;}]/,'the scroll area has no bottom padding for the list to show through');assert.ok(sheet.includes('#of-draft #of-vault-steps{padding-bottom:12px}'),'the inner wrapper keeps the bottom space');
   assert.match(sheet,/#of-draft \.of-vault-dock\{position:sticky;bottom:0;/);}
  checks.push('C3: a sticky line at the bottom of ③ repeats the chosen count and the save button (same confirmation), follows the checkboxes and hides without a preview or while a job runs');
 }
 // 변환하면서 가리기(2026-11-10): ② 규칙 세트 선택지는 고르면 바로 저장, 오탐 가능 종류는 경고 뒤 체크로 허용, 지워진 세트는 경고, ④와 지난 기록에 가린 곳 수
 {const SETS=[{id:'1'.repeat(32),name:'학교 기본',kinds:['email','phone','rrn']},{id:'2'.repeat(32),name:'이름까지',kinds:['name','name_list','phone']}];
  const LABELS={phone:'휴대전화',rrn:'주민등록번호',email:'이메일',name:'이름 찾기-세글자',name_list:'엑셀 명단 이름'},RISKY=['name','school','document_number','birth_date','secret'];
  let saved={mask_rule_set:'',mask_rule_risky:false},version=1;
  const withRules=(sets=SETS)=>{const o=opened(version);o.settings={...o.settings,...saved};o.mask_rule_sets=sets;o.risky_mask_kinds=RISKY;o.mask_kind_labels=LABELS;return o;};
  const done={id:'j',state:'finished',queue_id:'q',total:1,conversion:{state:'finished',counts:{completed:1}},published:[{rel:'수업/계획.pdf',note:'수업/계획.md',attachments:[],note_sha256:H,masked:{phone:2,email:1}}],failed:[],error:null,mask_rule_set:{id:SETS[1].id,name:'이름까지'},mask_skipped_kinds:['name'],masked_total:3};
  const s=setup({open:()=>withRules(),save:b=>{saved={mask_rule_set:b.settings.mask_rule_set,mask_rule_risky:b.settings.mask_rule_risky};version=b.expected_version+1;return {pair_id:'p',settings_version:version};},
   preview:()=>({id:'pv',state:'ready',done:1,total:1,result:result()}),'preview-status':()=>({id:'pv',state:'ready',done:1,total:1,result:result()}),start:()=>({...done,settings_version:90}),status:()=>done});
  s.picks.push(S,T);s.g('of-vault-pick-source').click();await tick();s.g('of-vault-pick-target').click();await tick();
  const sel=s.g('of-vault-rules-select');assert.equal(s.g('of-vault-rules').hidden,false);assert.equal(sel.disabled,false);
  assert.deepEqual(sel.children.map(o=>[o.value,o.textContent]),[['','끄기(기본)'],[SETS[0].id,'학교 기본'],[SETS[1].id,'이름까지']]);assert.equal(sel.value,'','off by default');
  assert.equal(s.g('of-vault-rules-warn').hidden,true);assert.equal(s.g('of-vault-rules-missing').hidden,true);assert.equal(s.g('of-vault-rules-kinds').hidden,true);
  assert.match(s.text('of-vault-rules'),/변환이 끝난 노트 본문에 ② 개인정보 가리기에 저장한 규칙 세트를 바로 적용해요\. 후보를 확인하는 단계가 없어서 전화번호·주민등록번호처럼 오탐이 적은 종류만 기본으로 적용하고, 가린 자리 수는 노트 머리말\(가린곳\)과 저장 결과에 남겨요\. 원본 문서와 기존 노트는 바꾸지 않아요\./);
  const saves=()=>s.calls.filter(c=>c.action==='save').map(c=>c.body);
  sel.value=SETS[0].id;sel.onchange();await tick();
  let sv=saves().at(-1);assert.equal(sv.settings.mask_rule_set,SETS[0].id);assert.equal(sv.settings.mask_rule_risky,false);assert.deepEqual(sv.settings.mask_names,[]);assert.equal(sv.settings.naming,'same');assert.deepEqual(sv.settings.extensions,['pdf','hwp','txt']);
  assert.match(s.text('of-vault-step-2-state'),/‘학교 기본’ 세트를 변환하면서 적용하도록 저장했어요\. 이전 미리보기는 맞지 않아요/);
  assert.equal(s.g('of-vault-rules-select').value,SETS[0].id,'the reopened settings show the saved set');assert.equal(s.g('of-vault-rules-kinds').hidden,false);assert.equal(s.text('of-vault-rules-kinds'),'바로 적용하는 종류: 휴대전화 · 주민등록번호 · 이메일');assert.equal(s.g('of-vault-rules-warn').hidden,true);assert.equal(s.g('of-vault-rules-risky').parentElement.hidden,true);
  checks.push('H ② 변환하면서 가리기 lists the ② mask sets, is off by default, and choosing one saves mask_rule_set at once with the other settings');
  sel.value=SETS[1].id;sel.onchange();await tick();
  sv=saves().at(-1);assert.equal(sv.settings.mask_rule_set,SETS[1].id);assert.equal(sv.settings.mask_rule_risky,false,'a newly chosen set starts with its risky kinds off');
  assert.equal(s.g('of-vault-rules-warn').hidden,false);assert.match(s.text('of-vault-rules-warn'),/이 세트의 ‘이름 찾기-세글자’은\(는\) 후보 확인 없이 적용하면 엉뚱한 낱말을 가릴 수 있어요\. 기본은 건너뛰고, 아래를 켜면 함께 적용해요\./);
  assert.equal(s.text('of-vault-rules-kinds'),'바로 적용하는 종류: 휴대전화 · 엑셀 명단 이름');
  const risky=s.g('of-vault-rules-risky');assert.equal(risky.parentElement.hidden,false);assert.equal(risky.checked,false);risky.checked=true;risky.onchange();await tick();
  sv=saves().at(-1);assert.equal(sv.settings.mask_rule_set,SETS[1].id);assert.equal(sv.settings.mask_rule_risky,true);assert.match(s.text('of-vault-step-2-state'),/\(오탐 가능 종류 포함\)/);assert.equal(s.g('of-vault-rules-risky').checked,true);
  s.g('of-vault-save-folders').click();await tick();sv=saves().at(-1);assert.equal(sv.settings.mask_rule_set,SETS[1].id);assert.equal(sv.settings.mask_rule_risky,true,'the folder save carries the rule-set choice as saved');
  checks.push('H a set with heuristic kinds shows the warning and a checkbox; the checkbox saves mask_rule_risky; other saves re-send the saved choice');
  s.g('of-vault-preview').click();await tick(30);s.g('of-vault-start').click();await tick(30);
  assert.equal(s.text('of-vault-masked'),'‘이름까지’ 세트로 가린 곳 3개 · 어디를 가렸는지는 각 노트 머리말의 ‘가린곳’에 적혀 있어요 · 건너뛴 종류: 이름 찾기-세글자');
  assert.match(s.text('of-vault-job'),/수업\/계획\.md · 가린 곳 3개/);
  sel.value='';sel.onchange();await tick();sv=saves().at(-1);assert.equal(sv.settings.mask_rule_set,'');assert.equal(sv.expected_version,90,'the start remembered folder pairs under a new settings version; the next save sends that one');assert.equal(sv.settings.mask_rule_risky,false);assert.match(s.text('of-vault-step-2-state'),/변환하면서 가리기를 껐어요/);
  checks.push('H the finished job names the set, the hidden count, where to look (가린곳) and the skipped kinds; 끄기 saves an empty id');
  // 지워진 세트: 경고와 빈 선택, 시작 거절 문장. 지난 기록(멈춤)에도 가린 곳 수
  {saved={mask_rule_set:'3'.repeat(32),mask_rule_risky:true};version=4;
   const last={job_id:'old',state:'stopped',live:false,source_root:S,target_root:T,selected:['동아리/활동.pdf'],new_versions:[],total:3,published:2,failed:0,remaining:1,mask_rule_set:{id:SETS[0].id,name:'학교 기본'},masked:5};
   const m=setup({recent:()=>({last_job:last}),open:()=>withRules([SETS[0]])});await tick();
   assert.match(m.text('of-vault-last'),/‘학교 기본’ 세트로 가린 곳 5개/);
   m.picks.push(S,T);m.g('of-vault-pick-source').click();await tick();m.g('of-vault-pick-target').click();await tick();
   assert.equal(m.g('of-vault-rules-select').value,'');assert.equal(m.g('of-vault-rules-missing').hidden,false);assert.match(m.text('of-vault-rules-missing'),/저장해 둔 규칙 세트를 찾을 수 없어요\. ② 개인정보 가리기에서 지워졌을 수 있어요\. 이대로는 저장을 시작할 수 없으니 끄기로 바꾸거나 다른 세트를 골라 주세요/);
   assert.equal(m.g('of-vault-rules-warn').hidden,true);assert.equal(m.g('of-vault-rules-risky').parentElement.hidden,true);
   assert.match(m.window.OmniForgeVaultSync.readable({code:'VAULT_SYNC_MASK_RULES_MISSING'}),/저장해 둔 규칙 세트를 찾을 수 없어요.*아무 파일도 만들지 않았어요/);
   assert.match(m.window.OmniForgeVaultSync.readable({code:'VAULT_SYNC_MASK_RULES_INVALID'}),/가리기 세트만 고를 수 있어요/);
   // 세트 목록이 하나도 없으면 끄기 한 줄만, 그 사실을 적는다
   saved={mask_rule_set:'',mask_rule_risky:false};const e=setup({open:()=>withRules([])});e.picks.push(S,T);e.g('of-vault-pick-source').click();await tick();e.g('of-vault-pick-target').click();await tick();
   assert.deepEqual(e.g('of-vault-rules-select').children.map(o=>o.textContent),['끄기(기본) · 저장된 가리기 세트가 없어요']);
   checks.push('H a deleted set shows the warning with an empty select and the start refusal reads in plain words; a stopped record shows its hidden count; no sets → one 끄기 line');}
  // [기존 노트에도 적용](2026-11-10): 세트는 저장을 시작할 때만 읽는다. ② 설정 카드의 세트 칸과 ④ 결과에서 ②를 이 볼트 폴더·세트로 채워 연다.
  {saved={mask_rule_set:SETS[0].id,mask_rule_risky:false};version=6;let finished=false;
   const running={...done,state:'converting',published:[],conversion:{state:'running',counts:{completed:0}}};
   const a=setup({open:()=>withRules(),save:b=>{saved={mask_rule_set:b.settings.mask_rule_set,mask_rule_risky:b.settings.mask_rule_risky};version=b.expected_version+1;return {pair_id:'p',settings_version:version};},
    preview:()=>({id:'pv',state:'ready',done:1,total:1,result:result()}),'preview-status':()=>({id:'pv',state:'ready',done:1,total:1,result:result()}),start:()=>running,status:()=>finished?done:running});
   const handoff={calls:[],state:{busy:false,hasWork:false},fail:null},w=a.window.OmniForgeWorkspaceTools;
   w.maskHandoffState=()=>({...handoff.state});
   w.maskFromVault=async(folder,id)=>{handoff.calls.push([folder,id]);if(handoff.fail){const e=Error(handoff.fail);e.code=handoff.fail;throw e;}};
   a.picks.push(S,T);a.g('of-vault-pick-source').click();await tick();a.g('of-vault-pick-target').click();await tick();
   const row=()=>a.g('of-vault-apply-existing-2-row'),go=()=>a.g('of-vault-apply-existing-2'),lead=()=>row().children[0].textContent;
   assert.equal(row().hidden,false,'a chosen set shows the row');assert.equal(lead(),'이미 볼트에 넣은 노트에는 이 세트가 적용되지 않아요.');
   assert.match(row().textContent,/누르면 ② 개인정보 가리기가 이 볼트 폴더와 같은 세트로 채워져 열려요\. 후보를 확인하고 적용하기 전에는 아무것도 바꾸지 않아요\./);
   go().click();await tick();assert.deepEqual(handoff.calls,[[T,SETS[0].id]],'the vault folder of the pair and the saved set id go to ②');
   const sel2=a.g('of-vault-rules-select');sel2.value=SETS[1].id;sel2.onchange();await tick();
   assert.equal(lead(),'‘이름까지’ 세트로 바꿨어요. 지금부터 저장하는 문서에 적용돼요. 이미 볼트에 넣은 노트에는 이 세트가 적용되지 않아요.','a set changed here says from when it applies');
   assert.equal(a.window.OmniForgeVaultSync.state().fixing,2,'the settings card stays open after the change so the line is seen');assert.equal(a.g('of-vault-step-2-content').parentElement.hidden,false);
   sel2.value='';sel2.onchange();await tick();assert.equal(row().hidden,true,'no row while masking is off');
   sel2.value=SETS[1].id;sel2.onchange();await tick();assert.equal(row().hidden,false);
   checks.push('I ② the rule-set field tells that notes already in the vault are not covered, offers [기존 노트에도 적용], and says so after a change');
   handoff.state.busy=true;go().click();await tick();assert.equal(handoff.calls.length,1,'nothing is handed over while ② is busy');
   assert.match(a.text('of-vault-step-2-state'),/개인정보 가리기에서 작업이 진행 중이에요\. 끝난 뒤 다시 눌러 주세요\./);
   handoff.state={busy:false,hasWork:true};go().click();assert.equal(a.dialog().title,'② 화면을 바꿔요');
   assert.match(a.dialog().body.textContent,/개인정보 가리기에 보던 미리보기나 적어 둔 규칙이 있어요\. 이 볼트 폴더와 ‘이름까지’ 세트로 바꾸면 화면에서 사라져요\(지난 작업은 작업 기록에 남아요\)\. 계속할까요\?/);
   a.dialog().body.all().find(e=>e.id==='of-vault-handoff-cancel').click();assert.equal(a.dialog(),null);assert.equal(handoff.calls.length,1,'cancel hands nothing over');
   go().click();a.dialog().body.all().find(e=>e.id==='of-vault-handoff-go').click();await tick();assert.deepEqual(handoff.calls.at(-1),[T,SETS[1].id]);
   assert.doesNotMatch(a.text('of-vault-step-2-state'),/진행 중이에요/,'the busy note is cleared once the handoff worked');
   handoff.state.hasWork=false;handoff.fail='RULE_NOT_FOUND';go().click();await tick();
   assert.match(a.text('of-vault-step-2-state'),/저장해 둔 규칙 세트를 찾을 수 없어요\..*다른 세트를 고르거나 .*세트를 다시 저장해 주세요\./);handoff.fail=null;
   checks.push('I a busy ② gets a plain sentence, work on screen in ② is confirmed first ([바꾸고 열기]/[취소]), and a deleted set reads in plain words');
   a.g('of-vault-preview').click();await tick(30);a.g('of-vault-start').click();await tick(5);
   assert.ok(!a.g('of-vault-apply-existing'),'no result row while the save runs');assert.equal(go().disabled,true,'the settings button is off while the save runs');
   finished=true;await tick(30);
   const result4=a.g('of-vault-apply-existing-row');assert.ok(result4,'the finished job shows the row');
   assert.equal(result4.children[0].textContent,'이번 저장보다 먼저 볼트에 넣은 노트에는 이 세트가 적용되지 않았어요.');
   const before=handoff.calls.length;a.g('of-vault-apply-existing').click();await tick();assert.equal(handoff.calls.length,before+1);assert.deepEqual(handoff.calls.at(-1),[T,done.mask_rule_set.id],'the result row hands over the set that job used');
   // 세트 없이 끝난 저장에는 줄이 없다
   const plain=setup({recent:()=>({last_job:{job_id:'j',state:'finished',live:true,job:{...done,mask_rule_set:null,mask_skipped_kinds:[],masked_total:0},source_root:S,target_root:T}}),status:()=>({...done,mask_rule_set:null})});await tick(20);
   assert.match(plain.text('of-vault-job'),/볼트에 저장한 노트 1개/);assert.ok(!plain.g('of-vault-apply-existing'),'a save without a rule set has no row');
   checks.push('I ④ a finished save that used a set offers [기존 노트에도 적용] with that set; none while saving or without a set');}
 }
 // ---- 2026-11-11 추가: 메모리 한도 보호 멈춤 뒤 자동 이어가기(사람이 누르는 [이어하기]와 같은 절차를 화면이 대신 밟는다)
 {
  const MEM='LIBRARY_MEMORY_BUDGET_EXCEEDED',LEFT={selected:['동아리/활동.pdf'],new_versions:['수업/평가.hwp']};
  const base=extra=>({id:'j',state:'converting',queue_id:'q',total:3,conversion:{state:'running',counts:{}},published:[],failed:[],error:null,stop_requested:false,remaining:0,...extra});
  const halted=extra=>base({state:'stopped',stop_reason:MEM,remaining:2,conversion:{state:'stopped',counts:{failed:1}},failed:[{rel:'수업/계획.pdf',error:'VAULT_SYNC_CONVERSION_FAILED',reason:MEM}],resume:LEFT,...extra});
  const flow=routes=>{const c={previews:0,starts:[]};
   const s=setup({open:()=>opened(1,[{source:'수업',vault:'수업',status:'same',candidates:[]},{source:'동아리',vault:'동아리A',status:'saved',candidates:[]}]),
    preview:()=>({id:'pv'+(++c.previews),state:'running',done:0,total:6}),'preview-status':b=>({id:b.preview_id,state:'ready',done:6,total:6,result:result()}),
    start:b=>{c.starts.push(b);return base({id:'j'+c.starts.length,total:b.selected.length+b.new_versions.length});},...routes(c)});
   return {s,c};};
  const begin=async s=>{s.picks.push(S,T);s.g('of-vault-pick-source').click();await tick();s.g('of-vault-pick-target').click();await tick(30);
   s.g('of-vault-start').click();await tick(3);};
  // 1) 진행 중 → 메모리 한도 멈춤 → 클릭 없이 새 미리보기 → 확인창 없이 남은 문서만 시작 → 끝
  {const {s,c}=flow(c=>({status:()=>c.starts.length===1?halted():base({id:'j2',state:'finished',total:2,conversion:{state:'finished',counts:{completed:2}},published:[{rel:'동아리/활동.pdf',note:'동아리A/활동.md',attachments:[]},{rel:'수업/평가.hwp',note:'수업/평가.md',attachments:[]}]})}));
   await begin(s);await tick(60);
   assert.equal(c.previews,2,'one new preview without a click');assert.equal(c.starts.length,2,'one start without a click');assert.equal(s.dialog(),null,'no confirmation dialog');
   assert.deepEqual(c.starts[1].selected,LEFT.selected);assert.deepEqual(c.starts[1].new_versions,LEFT.new_versions);assert.deepEqual(c.starts[1].retry,[],'the document that stopped the converter is not retried');
   assert.match(s.text('of-vault-job'),/^저장을 마쳤어요/);
   assert.equal(s.text('of-vault-auto-continued'),'메모리 한도로 1번 멈췄다가 자동으로 이어갔어요. 그 전까지 볼트에 저장한 노트 0개 · 저장하지 못한 문서 1개.');
   checks.push('J a memory-budget stop seen while the job ran is continued without a click: one new preview, no dialog, start with only what was left, and the finished card tells how often it happened');
   // 미리보기가 곧바로 준비돼도(상태 확인 없이 ready) 확인창 없이 시작한다
   {const q=flow(c=>({preview:()=>({id:'pv'+(++c.previews),state:'ready',done:6,total:6,result:result()}),status:()=>c.starts.length===1?halted():base({id:'j2',state:'finished',total:2,conversion:{state:'finished',counts:{completed:2}},published:[]})}));
    await begin(q.s);await tick(60);assert.equal(q.c.starts.length,2,'a preview that is ready at once still starts');assert.equal(q.s.dialog(),null);assert.deepEqual(q.c.starts[1].selected,LEFT.selected);}
   // 사용자가 직접 다시 시작하면 누계를 새로 센다
   s.g('of-vault-preview').click();await tick(30);s.g('of-vault-start').click();await tick(30);
   assert.equal(s.g('of-vault-auto-continued'),null,'a save the user starts counts anew');}
  // 2) 한 개도 저장하지 못한 멈춤이 연달아 3번이면 잇지 않고 [이어하기]를 보인다
  {const {s,c}=flow(()=>({status:()=>halted()}));
   await begin(s);await tick(200);
   assert.equal(c.starts.length,3,'two automatic continuations, then none');assert.equal(c.previews,3);
   assert.match(s.text('of-vault-stop-reason'),/다시 시도하면 될 수 있어요\. 한 개도 저장하지 못한 멈춤이 연달아 3번이어서 자동으로 잇지 않았어요\.$/);
   assert.ok(s.g('of-vault-resume'),'[이어하기] is offered');assert.match(s.text('of-vault-auto-continued'),/^메모리 한도로 2번 멈췄다가/);
   s.g('of-vault-resume').click();await tick(30);assert.equal(s.dialog()?.title,'이어하기','a press of [이어하기] asks before it starts');
   checks.push('J three memory stops in a row with nothing saved end the automatic continuation: the reason says so and [이어하기] asks before it starts');}
  // 3) 잇지 않는 멈춤: 저장 공간 부족 · 원인 모름 · 실패로 남은 문서가 없음 · 사용자가 누른 [멈추기]
  for(const [name,stop] of [['storage',halted({stop_reason:'LIBRARY_STORAGE_RESERVE',failed:[]})],['unknown',halted({stop_reason:'PROTECTIVE_STOP_REQUIRES_REVIEW'})],
    ['no failed document',halted({failed:[]})],['other failure only',halted({failed:[{rel:'수업/계획.pdf',error:'VAULT_SYNC_CONVERSION_FAILED',reason:'PASSWORD_REQUIRED'}]})],['user stop',halted({stop_requested:true})],['nothing left',halted({remaining:0})]]){
   const {s,c}=flow(()=>({status:()=>stop}));await begin(s);await tick(60);
   assert.equal(c.starts.length,1,name+': no automatic start');assert.equal(c.previews,1,name+': no automatic preview');assert.match(s.text('of-vault-job'),/^멈췄어요/,name);assert.equal(s.g('of-vault-auto-continued'),null,name);}
  checks.push('J other stops are left to the user: storage, unknown reason, no failed document for that reason, a pressed [멈추기], nothing left');
  // 4) 화면을 새로 열었을 때 이미 멈춰 있던 작업은 잇지 않는다
  {let previews=0;const last={job_id:'j',state:'stopped',source_root:S,target_root:T,selected:LEFT.selected,new_versions:LEFT.new_versions,total:3,published:0,failed:1,remaining:2};
   const v=setup({recent:()=>({last_job:{...last,live:true,job:halted()}}),preview:()=>{previews++;return {id:'pv',state:'running',done:0,total:6};}});await tick(60);
   assert.equal(previews,0);assert.ok(v.g('of-vault-resume'));assert.match(v.text('of-vault-stop-reason'),/\[이어하기\]를 누르면/);
   checks.push('J a job already stopped when the screen opens is not continued: only a stop this screen watched happen is');}
  // 5) 자동 미리보기·자동 시작이 실패하면 다시 시도하지 않고 멈춘 작업과 [이어하기]를 되돌려 보인다
  {const {s,c}=flow(c=>({status:()=>halted(),'preview-status':b=>c.previews>1?{id:b.preview_id,state:'failed',error:'VAULT_SYNC_SOURCE_MISSING'}:{id:b.preview_id,state:'ready',done:6,total:6,result:result()}}));
   await begin(s);await tick(120);
   assert.equal(c.previews,2);assert.equal(c.starts.length,1,'a failed preview starts nothing');
   assert.match(s.text('of-vault-step-4-state'),/미리보기를 만들지 못해서 자동으로 이어가지 못했어요\. \[이어하기\]를 눌러 주세요\./);assert.ok(s.g('of-vault-resume'),'the stopped job and [이어하기] are back');assert.match(s.text('of-vault-job'),/아직 저장하지 않은 문서 2개/);
   assert.doesNotMatch(s.text('of-vault-job'),/자동으로 이어갔어요/,'a continuation that did not start is not counted as one');}
  {let refused=0;
   // 두 번째 start(자동)만 거절한다
   const {s:t,c:k}=flow(k=>({status:()=>halted(),start:b=>{k.starts.push(b);if(k.starts.length>1){refused++;return err('WORKER_ALREADY_ACTIVE');}return base({id:'j1',total:3});}}));
   await begin(t);await tick(120);
   assert.equal(refused,1,'the refused automatic start is not repeated');assert.equal(k.previews,2);
   assert.match(t.text('of-vault-step-4-state'),/동시에 돌지 않아요.*자동으로 이어가지 못했어요\. \[이어하기\]를 눌러 주세요\./);assert.ok(t.g('of-vault-resume'));assert.equal(t.dialog(),null);
   assert.doesNotMatch(t.text('of-vault-job'),/자동으로 이어갔어요/);
   checks.push('J when the automatic preview fails or the automatic start is refused, nothing is retried: the stopped job comes back with the reason and [이어하기], and it is not counted as continued');}
 }
 // ---- 2026-11-11 추가(2): 전체 메모리 한도로 멈출 때 바꾸던 문서를 새 변환기에서 한 번 더 · [이어하기] 팝업
 {
  const LIB='LIBRARY_MEMORY_BUDGET_EXCEEDED',DOC='DOCUMENT_MEMORY_BUDGET_EXCEEDED',LEFT={selected:['동아리/활동.pdf'],new_versions:['수업/평가.hwp']};
  const base=extra=>({id:'j',state:'converting',queue_id:'q',total:3,conversion:{state:'running',counts:{}},published:[],failed:[],error:null,stop_requested:false,remaining:0,retried:false,...extra});
  const halted=(reason,extra)=>base({state:'stopped',stop_reason:reason,remaining:2,conversion:{state:'stopped',counts:{failed:1}},published:[{rel:'수업/있음.pdf',note:'수업/있음.md',attachments:[]}],failed:[{rel:'수업/계획.pdf',error:'VAULT_SYNC_CONVERSION_FAILED',reason}],resume:LEFT,...extra});
  // 멈춘 뒤의 미리보기: 멈추게 한 문서는 '새 문서 + 지난번 실패'로 보인다
  const after=reason=>{const r=result();return {...r,items:r.items.map(i=>i.rel==='수업/계획.pdf'?{...i,last_failure:'VAULT_SYNC_CONVERSION_FAILED',last_failure_reason:reason}:i)};};
  const flow=(reason,status,more={})=>{const c={previews:0,starts:[]};
   const s=setup({open:()=>opened(1,[{source:'수업',vault:'수업',status:'same',candidates:[]},{source:'동아리',vault:'동아리A',status:'saved',candidates:[]}]),
    preview:()=>({id:'pv'+(++c.previews),state:'running',done:0,total:6}),'preview-status':b=>({id:b.preview_id,state:'ready',done:6,total:6,result:c.previews>1?after(reason):result()}),
    start:b=>{c.starts.push(b);return base({id:'j'+c.starts.length,total:b.selected.length+b.new_versions.length});},status:()=>status(c),...more});
   return {s,c};};
  const begin=async s=>{s.picks.push(S,T);s.g('of-vault-pick-source').click();await tick();s.g('of-vault-pick-target').click();await tick(30);
   s.g('of-vault-start').click();await tick(3);};
  const el=(s,id)=>s.dialog()?.body.all().find(e=>e.id===id);
  // K1: 전체 한도 멈춤 → 자동 이어가기의 start에 멈추게 한 문서가 selected와 retry로 들어가고, 한 번 다시 돈 뒤에는 다시 넣지 않는다
  {const {s,c}=flow(LIB,c=>c.starts.length===1?halted(LIB):c.starts.length===2?halted(LIB,{retried:true,remaining:1,failed:[{rel:'수업/계획.pdf',error:'VAULT_SYNC_CONVERSION_FAILED',reason:LIB}],resume:{selected:[],new_versions:['수업/평가.hwp']}}):base({id:'j3',state:'finished',total:1,conversion:{state:'finished',counts:{completed:1}},published:[{rel:'수업/평가.hwp',note:'수업/평가.md',attachments:[]}]}));
   await begin(s);await tick(120);
   assert.equal(c.starts.length,3);assert.deepEqual([...c.starts[1].selected].sort(),['동아리/활동.pdf','수업/계획.pdf'],'the document that was being converted goes along');assert.deepEqual(c.starts[1].retry,['수업/계획.pdf']);assert.deepEqual(c.starts[1].new_versions,['수업/평가.hwp']);
   assert.deepEqual(c.starts[2].selected,[],'once retried, it is not sent again');assert.deepEqual(c.starts[2].retry,[]);assert.deepEqual(c.starts[2].new_versions,['수업/평가.hwp']);
   assert.match(s.text('of-vault-auto-continued'),/^메모리 한도로 2번 멈췄다가 자동으로 이어갔어요\..*멈출 때 바꾸던 문서 1개는 마지막에 새 변환기로 한 번 더 바꿔 봤어요\.$/);
   checks.push('K a stop for the whole-converter budget sends the document it was converting along once more (selected + retry); after a job that retried, it is not sent again and the card says so');}
  // K2: 문서 자체 한도 멈춤은 다시 넣지 않는다
  {const {s,c}=flow(DOC,c=>c.starts.length===1?halted(DOC):base({id:'j2',state:'finished',total:2,conversion:{state:'finished',counts:{completed:2}},published:[]}));
   await begin(s);await tick(80);assert.equal(c.starts.length,2);assert.deepEqual(c.starts[1].selected,LEFT.selected);assert.deepEqual(c.starts[1].retry,[]);
   checks.push('K a stop for the document budget does not send that document again');}
  // K3: 문장과 기본 선택 — 전체 한도는 다시 시도 권장, 문서 한도는 건너뛰기 권장
  {const w=setup({}).window.OmniForgeVaultSync;
   assert.equal(w.failureAdvice({last_failure:'x',last_failure_reason:LIB}),'retry');assert.equal(w.failureAdvice({last_failure:'x',last_failure_reason:DOC}),'skip');
   assert.match(w.failureText('VAULT_SYNC_CONVERSION_FAILED',LIB),/^변환기 메모리가 차서 이번에는 바꾸지 못했어요/);assert.match(w.failureText('VAULT_SYNC_CONVERSION_FAILED',DOC),/^문서가 너무 커서/);
   checks.push('K the whole-converter budget reads as the converter being full with [다시 시도] advised; the document budget still reads as a document too large');}
  // L: [이어하기] 팝업 — 누르면 바로 열리고(준비 중), 준비되면 남은 문서·다시 해 볼 실패 문서·저장 버튼
  {let ready=false;const {s,c}=flow(LIB,()=>halted(LIB,{stop_requested:true,stop_reason:undefined}),{'preview-status':b=>ready||b.preview_id==='pv1'?{id:b.preview_id,state:'ready',done:6,total:6,result:b.preview_id==='pv1'?result():after(LIB)}:{id:b.preview_id,state:'running',done:2,total:6}});
   await begin(s);await tick(30);assert.match(s.text('of-vault-job'),/^멈췄어요/);assert.equal(c.starts.length,1,'a pressed stop is never continued');
   s.g('of-vault-resume').click();await tick(8);
   assert.equal(s.dialog()?.title,'이어하기 · 준비하는 중','the window opens at once');assert.match(s.dialog().body.textContent,/지금의 원본과 볼트를 다시 살펴보는 중이에요.*살펴본 문서 2 \/ 6개 · 아직 아무것도 바꾸지 않았어요\./);assert.ok(el(s,'of-vault-resume-cancel'));assert.equal(el(s,'of-vault-resume-go'),undefined);
   ready=true;await tick(30);
   assert.equal(s.dialog()?.title,'이어하기');assert.equal(el(s,'of-vault-resume-count').textContent,'남은 문서 2개');assert.equal(el(s,'of-vault-resume-go').textContent,'2개 이어서 저장');
   const box=el(s,'of-vault-resume-retry');assert.ok(box,'a failure that may work on a retry is offered');assert.equal(box.checked,false,'off by default');assert.match(s.dialog().body.textContent,/지난번에 실패한 문서 1개도 다시 해 보기다시 하면 될 수 있는 문서예요\./);
   box.checked=true;box.onchange();assert.equal(el(s,'of-vault-resume-go').textContent,'3개 이어서 저장');
   el(s,'of-vault-resume-go').click();await tick(3);assert.equal(s.dialog(),null);
   const sent=c.starts.at(-1);assert.deepEqual([...sent.selected].sort(),['동아리/활동.pdf','수업/계획.pdf']);assert.deepEqual(sent.retry,['수업/계획.pdf']);assert.deepEqual(sent.new_versions,['수업/평가.hwp']);
   checks.push('L [이어하기] opens its window at once with the preview progress, then shows what is left, an unticked offer to retry failures worth retrying, and one save button that sends exactly that');}
  // L2: [목록에서 직접 고르기] · 준비 중 [취소] · 미리보기 실패
  {const {s,c}=flow(LIB,()=>halted(LIB,{stop_requested:true}));await begin(s);await tick(30);
   s.g('of-vault-resume').click();await tick(40);el(s,'of-vault-resume-list').click();await tick();
   assert.equal(s.dialog(),null);assert.equal(c.starts.length,1,'nothing starts');assert.equal(s.text('of-vault-start'),'선택한 2개 볼트에 저장','the remaining documents stay picked in the list');assert.match(s.text('of-vault-step-4-state'),/남은 문서를 골라 두었어요/);}
  {let ready=false;const {s,c}=flow(LIB,()=>halted(LIB,{stop_requested:true}),{'preview-status':b=>ready||b.preview_id==='pv1'?{id:b.preview_id,state:'ready',done:6,total:6,result:result()}:{id:b.preview_id,state:'running',done:1,total:6}});
   await begin(s);await tick(30);s.g('of-vault-resume').click();await tick(8);el(s,'of-vault-resume-cancel').click();assert.equal(s.dialog(),null);
   ready=true;await tick(30);assert.equal(s.dialog(),null,'a window cancelled while preparing does not come back');assert.equal(c.starts.length,1);assert.match(s.text('of-vault-step-4-state'),/남은 문서 2개를 골라 두었어요/);}
  {const {s,c}=flow(LIB,()=>halted(LIB,{stop_requested:true}),{'preview-status':b=>b.preview_id==='pv1'?{id:b.preview_id,state:'ready',done:6,total:6,result:result()}:{id:b.preview_id,state:'failed',error:'VAULT_SYNC_SOURCE_MISSING'}});
   await begin(s);await tick(30);s.g('of-vault-resume').click();await tick(40);
   assert.equal(s.dialog()?.title,'이어하기');assert.equal(el(s,'of-vault-resume-go'),undefined);assert.equal(el(s,'of-vault-resume-cancel').textContent,'닫기');assert.ok(s.dialog().body.textContent.length>5,'the reason is told in the window');assert.equal(c.starts.length,1);
   checks.push('L the window leads to the list on request, stays away once cancelled while preparing (the documents stay picked), and tells a failed preview in place');}
 }
 // Several picked folders and files (2026-12-24): the Finder panel hands {parent, items}; the screen sends them as scope.
 {const s=setup({open:()=>opened(1)});let answer={parent:S,items:['1학기','계획.hwp']};s.window.omniforgeNative.chooseSources=async()=>answer;
  const opens=()=>s.calls.filter(c=>c.action==='open');
  s.picks.push(T);s.g('of-vault-pick-source').click();await tick();s.g('of-vault-pick-target').click();await tick(30);
  assert.deepEqual(JSON.parse(JSON.stringify(opens().at(-1).body.scope)),['1학기','계획.hwp'],'the picked items go to the server');assert.equal(opens().at(-1).body.source_root,S);
  assert.equal(s.g('of-vault-source-scope').hidden,false);assert.match(s.g('of-vault-source-scope').children[0].textContent,/고른 2개 항목만/);
  const before=opens().length;answer={parent:'',items:[],error:'홈 폴더 안에 있는 폴더와 파일만 고를 수 있어요.'};s.g('of-vault-pick-source').click();await tick(30);
  assert.equal(opens().length,before,'a refused pick reads nothing');assert.equal(s.g('of-vault-source-scope').hidden,false,'and keeps the earlier pick');
  for(const items of [['../밖'],['1학기',7],['.숨김'],['a\\b']]){answer={parent:S,items};s.g('of-vault-pick-source').click();await tick(30);
   assert.equal(opens().length,before,'an item that is not a plain relative path refuses the whole pick: nothing is read, nothing widens to the folder');assert.equal(s.g('of-vault-source-scope').hidden,false);}
  assert.match(s.text('of-vault-step-1-state'),/쓸 수 없는 이름/);
  answer={parent:S,items:['계획.hwp']};s.g('of-vault-pick-source').click();await tick(30);assert.deepEqual(JSON.parse(JSON.stringify(opens().at(-1).body.scope)),['계획.hwp'],'the same folder with another pick is a new read');
  answer={parent:S,items:[]};s.g('of-vault-pick-source').click();await tick(30);
  assert.equal('scope' in opens().at(-1).body,false,'one whole folder sends no scope');assert.equal(s.g('of-vault-source-scope').hidden,true);
  checks.push('M several picked folders and files travel as scope; a refused or unusable pick changes nothing; one whole folder sends none');}
 {const M=setup({}).window.OmniForgeVaultSync.model,J=v=>JSON.parse(JSON.stringify(v));
  const saving=()=>M.cardStates(4,0,true,null,0,new Set([4]),0,null),three=s=>J(s[2]);
  assert.deepEqual([three(saving()).open,three(saving()).view],[false,true],'while a save runs ③ is folded and can be viewed');
  assert.deepEqual(three(M.pinPreview(saving(),true,true,true)),{...three(saving()),open:true,seen:true,pinned:true},'wide + saving + a preview: ③ stays open, view-only');
  for(const [wide,active,has] of [[false,true,true],[true,false,true],[true,true,false]])assert.deepEqual(three(M.pinPreview(saving(),wide,active,has)),three(saving()),'narrow, not saving or no preview: ③ stays folded '+[wide,active,has]);
  const seen=M.cardStates(4,0,true,null,3,new Set([4]),0,null);assert.equal(three(M.pinPreview(seen,true,true,true)).pinned,undefined,'a ③ already opened with [보기] is left as it is');
  const idle=M.cardStates(4,0,false,null,0,new Set([4]),0,null);assert.equal(three(M.pinPreview(idle,true,true,true)).open,false,'a finished ③ that is not locked is not pinned');
  assert.match(src,/pinPreview\(states, !!twoColumns\?\.matches, jobActive\(\), !!ready\(\)\);\n\s*\/\/[^\n]*\n\s*if \(!states\[2\]\.open && expander\?\.expanded\(\)\) expander\.collapse\(\);/,'the pin follows the window, the job and the preview; a folded ③ closes [크게 보기]');
  assert.match(src,/if \(s\.pinned\) c\.fix\.hidden = true;/,'a pinned ③ needs no [보기] button');
  checks.push('wide window: ③ stays open view-only while a save with a preview runs; folded otherwise, and folding closes the expanded list');}
 console.log(JSON.stringify({passed:checks.length,checks,scope:'actual vault_sync.js with synthetic DOM/API; no browser or server'}));
})().catch(e=>{console.error(String(e.stack||e).slice(0,3000));process.exit(1);});
