// Actual web_static/engine_updates.js in a small synthetic DOM. No server, browser or network: fetch is a stand-in.
// Checks the three cards, which buttons each state offers, what is sent (an engine name and a version only),
// the plain-language failure messages, the restart notice, and that the page loads and serves the two files.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const base=process.argv[2]||path.resolve(__dirname,'../src/omniforge/web_static');
const src=fs.readFileSync(path.join(base,'engine_updates.js'),'utf8'),css=fs.readFileSync(path.join(base,'engine_updates.css'),'utf8');
const html=fs.readFileSync(path.join(base,'workspace.html'),'utf8'),web=fs.readFileSync(path.join(base,'../web.py'),'utf8'),ui=fs.readFileSync(path.join(base,'ui_product.js'),'utf8');

class El{
 constructor(tag){this.tagName=tag.toUpperCase();this.children=[];this.dataset={};this.attributes={};this.hidden=false;this.disabled=false;this.id='';this.className='';this.textContent='';}
 append(...cs){this.children.push(...cs);}
 replaceChildren(...cs){this.children=cs;}
 setAttribute(k,v){this.attributes[k]=String(v);}
 all(){return this.children.flatMap(c=>[c,...c.all()]);}
 querySelectorAll(sel){return this.all().filter(e=>e.tagName===sel.toUpperCase());}
 click(){if(!this.disabled)return this.onclick?.({target:this});}
 text(){return [this.textContent,...this.children.map(c=>c.text())].filter(Boolean).join(' | ');}
 find(cls){return this.all().filter(e=>e.className.split(' ').includes(cls));}
}
const row=(id,changes={})=>({id,bundled_version:'1.0.0',version:'1.0.0',updated:false,available_version:null,problem:null,...changes});
const state=(changes={},rows={})=>({schema:'omniforge.engine-update.v1',list_fetched:false,job:null,busy:false,restart_required:false,can_install:true,
 engines:['kordoc','opendataloader-pdf','anydoc'].map(id=>row(id,rows[id])),...changes});

function page(){
 const byId=new Map(),timers=[],calls=[],quits=[];let dialog=null,answers=[];
 const tools=new El('section');tools.id='of-more-tools';byId.set('of-more-tools',tools);
 const quit=new El('button');quit.onclick=()=>quits.push(1);byId.set('of-safe-quit',quit);
 const doc={createElement:t=>new El(t),getElementById:id=>byId.get(id)||null};
 const win={OmniForgeWorkspaceTools:{openDialog:(title,body)=>{dialog={title,body};},dialogShows:body=>dialog?.body===body}};
 async function fetch(url,options={}){
  calls.push({url,method:options.method||'GET',headers:options.headers||{},body:options.body===undefined?undefined:JSON.parse(options.body)});
  if(url==='/api/session')return {ok:true,json:async()=>({token:'T'})};
  const next=answers.shift();assert.ok(next,'unexpected request '+url);
  if(next.offline)throw new TypeError('Failed to fetch');
  return {ok:!next.error,json:async()=>next.error?{error:next.error}:next};
 }
 const ctx={document:doc,window:win,fetch,setTimeout:f=>{timers.push(f);return timers.length;},clearTimeout:()=>{},Object,String,JSON,Error,console};
 vm.createContext(ctx);vm.runInContext(src,ctx);
 const settle=async()=>{for(let i=0;i<20;i++)await new Promise(r=>setImmediate(r));};
 return {tools,win,calls,timers,quits,settle,answer:(...v)=>{answers.push(...v);},left:()=>answers.length,dialog:()=>dialog,close:()=>{dialog=null;},
  body:()=>dialog.body,cards:()=>dialog.body.find('of-eu-card'),card:id=>dialog.body.find('of-eu-card').find(c=>c.dataset.engine===id),
  button:(scope,label)=>scope.querySelectorAll('button').find(b=>b.textContent===label)||null,
  status:()=>dialog.body.find('of-eu-status')[0],restart:()=>dialog.body.find('of-eu-restart')[0],check:()=>dialog.body.querySelectorAll('button').find(b=>b.id==='of-eu-check')};
}
const checks=[];

(async()=>{
 // 1. Entry button and first look: nothing but a read.
 let p=page();const entry=p.tools.children[0];
 assert.equal(p.tools.children.length,1);assert.equal(entry.textContent,'엔진 업데이트');assert.equal(entry.dataset.closesMenu,'true');
 p.answer(state());entry.click();await p.settle();
 assert.equal(p.dialog().title,'엔진 업데이트');
 assert.deepEqual(p.calls.map(c=>[c.url,c.method]),[['/api/engine-updates','GET']],'opening the screen only reads');
 assert.equal(p.cards().length,3);
 assert.deepEqual(p.cards().map(c=>c.querySelectorAll('strong')[0].textContent),['Kordoc','OpenDataLoader PDF','AnyDoc']);
 for(const card of p.cards()){assert.ok(card.text().includes('지금 버전 1.0.0'));assert.ok(card.text().includes('동봉'));assert.equal(card.querySelectorAll('button').length,0,'a bundled engine with no news offers no button');assert.ok(card.text().includes('[새 버전 확인]을 누르면 알 수 있어요'));}
 assert.ok(p.body().find('of-eu-note')[0].textContent.includes('누를 때만')&&p.body().find('of-eu-note')[0].textContent.includes('문서는 어디로도 보내지 않아요'),'network notice');
 assert.equal(p.restart().hidden,true);assert.equal(p.check().disabled,false);
 assert.equal(p.body().querySelectorAll('input').length+p.body().querySelectorAll('textarea').length+p.body().querySelectorAll('select').length,0,'buttons only, nothing to type');
 checks.push('더보기 gets one [엔진 업데이트] button; opening reads once and shows three bundled cards, the network notice, and no typed input');

 // 2. Check: POST with the token and an empty body, then polling until the job ends.
 p.answer(state({busy:true,job:{action:'check',engine:null,version:null,state:'running',error:null}}));
 p.check().click();await p.settle();
 const post=p.calls.find(c=>c.method==='POST');
 assert.deepEqual([post.url,post.body,post.headers['X-Omniforge-Token']],['/api/engine-updates/check',{},'T']);
 assert.equal(p.check().disabled,true);assert.ok(p.status().textContent.includes('승인 목록을 받는 중'));assert.equal(p.timers.length,1,'one poll scheduled while busy');
 p.answer(state({list_fetched:true,job:{action:'check',state:'done',error:null}},{anydoc:{available_version:'1.2.0'}}));
 p.timers.shift()();await p.settle();
 assert.equal(p.timers.length,0,'no polling once the job ended');
 assert.equal(p.status().textContent,'받을 수 있는 새 버전이 있어요.');
 assert.ok(p.card('anydoc').text().includes('받을 수 있는 새 버전: 1.2.0'));assert.ok(p.button(p.card('anydoc'),'받아서 바꾸기'));
 assert.equal(p.card('kordoc').querySelectorAll('button').length,0);assert.ok(p.card('kordoc').text().includes('승인된 새 버전이 없어요'));
 checks.push('[새 버전 확인] posts {} with the session token, polls once a second only while busy, then offers [받아서 바꾸기] on the engine that has a newer approved version');

 // 3. Install: only the engine name and the version leave the screen; the restart notice follows.
 p.answer(state({list_fetched:true,busy:true,job:{action:'install',engine:'anydoc',version:'1.2.0',state:'running',error:null}},{anydoc:{available_version:'1.2.0'}}));
 p.button(p.card('anydoc'),'받아서 바꾸기').click();await p.settle();
 const install=p.calls.at(-1);
 assert.deepEqual([install.url,install.body],['/api/engine-updates/install',{engine:'anydoc',version:'1.2.0'}]);
 assert.ok(p.status().textContent.includes('AnyDoc 1.2.0')&&p.status().textContent.includes('창을 닫아도 계속돼요'));
 assert.ok(p.body().querySelectorAll('button').filter(b=>b.id!=='of-eu-quit').every(b=>b.disabled),'every action is off while an engine is fetched');
 const updated={anydoc:{version:'1.2.0',updated:true,available_version:'1.2.0'}};
 p.answer(state({list_fetched:true,restart_required:true,job:{action:'install',engine:'anydoc',version:'1.2.0',state:'done',error:null}},updated));
 p.timers.shift()();await p.settle();
 assert.ok(p.card('anydoc').text().includes('업데이트됨')&&p.card('anydoc').text().includes('지금 버전 1.2.0 · 앱에 든 버전 1.0.0'));
 assert.equal(p.button(p.card('anydoc'),'받아서 바꾸기'),null,'nothing newer left to fetch');assert.ok(p.button(p.card('anydoc'),'동봉 버전으로 되돌리기'));
 assert.equal(p.restart().hidden,false);assert.ok(p.restart().text().includes('껐다 켜면 바뀐 엔진으로 변환해요'));
 assert.ok(p.status().textContent.includes('엔진을 바꿨어요.')&&p.status().textContent.includes('껐다 켜면 적용돼요'));
 p.button(p.restart(),'저장 후 종료').click();assert.equal(p.quits.length,1,'[저장 후 종료] uses the existing safe quit button');
 checks.push('[받아서 바꾸기] sends {engine, version} only; afterwards the card says 업데이트됨, the restart notice shows and its button presses the existing 저장 후 종료');

 // 4. Revert: one request, the answer is the new state.
 p.answer(state({list_fetched:true},{anydoc:{available_version:'1.2.0'}}));
 p.button(p.card('anydoc'),'동봉 버전으로 되돌리기').click();await p.settle();
 assert.deepEqual([p.calls.at(-1).url,p.calls.at(-1).body],['/api/engine-updates/revert',{engine:'anydoc'}]);
 assert.equal(p.status().textContent,'동봉 버전으로 되돌렸어요.');assert.equal(p.restart().hidden,true);assert.ok(p.card('anydoc').text().includes('동봉'));
 assert.equal(p.left(),0);
 checks.push('[동봉 버전으로 되돌리기] sends {engine} only and repaints from the answer; back at the versions the app started with, no restart notice');

 // 5. Failures in plain words; the cards stay as they were.
 for(const [code,part] of [['WORKER_ALREADY_ACTIVE','작업이 진행 중이라 지금은 바꿀 수 없어요'],['ENGINE_UPDATE_ALREADY_RUNNING','다른 엔진 작업을 하는 중'],['SERVER_STOPPING','종료되는 중']]){
  p.answer({error:code});p.button(p.card('anydoc'),'받아서 바꾸기').click();await p.settle();
  assert.ok(p.status().textContent.includes(part),code);assert.equal(p.status().dataset.tone,'warn');
  assert.equal(p.button(p.card('anydoc'),'받아서 바꾸기').disabled,false,'buttons come back after a refusal');
 }
 p.answer({offline:true});p.check().click();await p.settle();assert.ok(p.status().textContent.includes('앱과 연결하지 못했어요'));
 for(const [error,part] of [['ENGINE_UPDATE_DOWNLOAD_FAILED','인터넷에서 받지 못했어요'],['ENGINE_APPROVALS_SCHEMA_INVALID','승인 목록이 올바르지 않아']]){
  p.answer(state({busy:true,job:{action:'check',state:'running',error:null}}));p.check().click();await p.settle();
  p.answer(state({job:{action:'check',state:'failed',error}}));p.timers.shift()();await p.settle();
  assert.ok(p.status().textContent.includes(part),error);assert.equal(p.status().dataset.tone,'warn');
 }
 const message=p.win.OmniForgeEngineUpdates.message,KEEP='지금 엔진은 그대로예요.';
 for(const code of ['ENGINE_UPDATE_PACKAGE_HASH_MISMATCH','ENGINE_UPDATE_FILES_NOT_AS_APPROVED','ENGINE_UPDATE_DEPENDENCY_NOT_PINNED','ENGINE_UPDATE_PACKAGE_ENTRY_NOT_ALLOWED','ENGINE_UPDATE_UNEXPECTED_DEPENDENCY','OFFICIAL_HTTPS_URL_REQUIRED','DOWNLOAD_SIZE_LIMIT'])
  assert.equal(message(code),'받은 파일이 승인된 것과 달라 설치하지 않았어요. '+KEEP,code);
 for(const code of ['ENGINE_UPDATE_ENGINE_START_FAILED','ENGINE_UPDATE_ENGINE_VERSION_MISMATCH'])assert.ok(message(code).includes('시험 실행에 실패')&&message(code).endsWith(KEEP),code);
 for(const code of ['ENGINE_UPDATE_NOT_APPROVED','ENGINE_UPDATE_NOT_DOWNLOADABLE','ENGINE_UPDATE_NOT_NEWER_THAN_BUNDLED'])assert.ok(message(code).includes('승인된 새 버전이 아니라서'),code);
 assert.ok(message('ENGINE_UPDATE_APP_TOO_OLD').includes('더 새로운 OmniForge'));
 assert.ok(message('ENGINE_UPDATE_FILES_CHANGED').includes('다시 받으면 고쳐져요'));
 assert.equal(message('SOMETHING_NEW'),'엔진을 바꾸지 못했어요. '+KEEP+' (코드: SOMETHING_NEW)');
 for(const code of ['ENGINE_UPDATE_DOWNLOAD_FAILED','WORKER_ALREADY_ACTIVE','ENGINE_UPDATE_PACKAGE_HASH_MISMATCH','ENGINE_UPDATE_FILES_CHANGED'])assert.ok(!/[A-Z]{3,}_[A-Z]/.test(message(code)),'no raw code in a known message: '+code);
 checks.push('refusals and failed jobs are said in plain words (busy work, no connection, bad list, wrong package, failed start, too-old app); an unknown code keeps the default sentence plus the code; buttons return');

 // 6. A selected engine that fails its check: the card says the bundled one runs, and both ways out are offered.
 p=page();p.answer(state({list_fetched:true},{kordoc:{problem:'ENGINE_UPDATE_FILES_CHANGED',available_version:'1.3.0'},anydoc:{problem:'ENGINE_UPDATE_NOT_APPROVED'}}));
 p.win.OmniForgeEngineUpdates.open();await p.settle();
 assert.ok(p.card('kordoc').text().includes('확인 필요')&&p.card('kordoc').text().includes('동봉 버전으로 변환하고 있어요')&&p.card('kordoc').text().includes('바뀌었거나 없어졌어요'));
 assert.ok(p.button(p.card('kordoc'),'받아서 바꾸기')&&p.button(p.card('kordoc'),'동봉 버전으로 되돌리기'));
 assert.ok(p.card('anydoc').text().includes('승인 목록에서 빠진 버전이에요'));assert.equal(p.button(p.card('anydoc'),'받아서 바꾸기'),null);assert.ok(p.button(p.card('anydoc'),'동봉 버전으로 되돌리기'));
 checks.push('a selected engine that fails its check shows 확인 필요 with the reason and that the bundled version is converting, and offers the buttons that repair it');

 // 7. Outside the installed app the fetch button is off and says why; a closed dialog stops polling.
 p=page();p.answer(state({list_fetched:true,can_install:false},{anydoc:{available_version:'1.2.0'}}));
 p.win.OmniForgeEngineUpdates.open();await p.settle();
 assert.equal(p.button(p.card('anydoc'),'받아서 바꾸기').disabled,true);assert.ok(p.card('anydoc').text().includes('설치된 OmniForge 앱에서만 받을 수 있어요'));
 p.answer(state({busy:true,job:{action:'check',state:'running',error:null}}));p.check().click();await p.settle();
 assert.equal(p.timers.length,1);p.close();const before=p.calls.length;p.timers.shift()();await p.settle();
 assert.equal(p.calls.length,before,'a closed dialog asks nothing more');
 checks.push('without the installed app [받아서 바꾸기] is disabled with the reason; closing the dialog ends the polling');

 // 7b. Closed and opened again while a job runs: its end is still reported. A failed poll is tried again.
 p=page();p.answer(state({list_fetched:true,busy:true,job:{action:'install',engine:'anydoc',version:'1.2.0',state:'running',error:null}}));
 p.win.OmniForgeEngineUpdates.open();await p.settle();
 assert.ok(p.status().textContent.includes('창을 닫아도 계속돼요'));assert.equal(p.timers.length,1);
 p.answer({offline:true});p.timers.shift()();await p.settle();
 assert.ok(p.status().textContent.includes('앱과 연결하지 못했어요'));assert.equal(p.timers.length,1,'a failed poll is scheduled again');
 p.answer(state({list_fetched:true,job:{action:'install',engine:'anydoc',version:'1.2.0',state:'failed',error:'ENGINE_UPDATE_PACKAGE_HASH_MISMATCH'}},{anydoc:{available_version:'1.2.0'}}));
 p.timers.shift()();await p.settle();
 assert.ok(p.status().textContent.includes('승인된 것과 달라 설치하지 않았어요'),'the failure of a job found running is shown');
 assert.equal(p.button(p.card('anydoc'),'받아서 바꾸기').disabled,false);assert.equal(p.check().disabled,false);assert.equal(p.timers.length,0);
 p=page();p.answer({offline:true});p.win.OmniForgeEngineUpdates.open();await p.settle();
 assert.equal(p.timers.length,1,'a first read that fails is tried again');p.answer(state());p.timers.shift()();await p.settle();
 assert.equal(p.cards().length,3);assert.equal(p.check().disabled,false);
 p=page();p.answer(state({list_fetched:true,job:{action:'install',engine:'anydoc',version:'1.2.0',state:'failed',error:'ENGINE_UPDATE_DOWNLOAD_FAILED'}}));
 p.win.OmniForgeEngineUpdates.open();await p.settle();assert.equal(p.status().textContent,'','an old job this window never saw running is not reported as news');
 checks.push('a job found running after reopening is reported when it ends; a failed poll or first read is retried and the buttons come back; an old finished job is not shown as news');

 // 8. Wiring and layout rules.
 assert.ok(html.includes('<link rel="stylesheet" href="/engine_updates.css"><script src="/engine_updates.js" defer></script>'));
 assert.ok(html.indexOf('<script src="/engine_updates.js" defer></script>')>html.indexOf('<script src="/ui_product.js" defer></script>'),'after the script that builds the 더보기 menu');
 assert.ok(web.includes('"/engine_updates.js", "/engine_updates.css"'),'static allow-list');
 assert.ok(ui.includes("tools.id = 'of-more-tools'")&&ui.includes("button.dataset.closesMenu === 'true'"),'the menu section and its close rule exist');
 assert.ok(css.includes('word-break:keep-all')&&css.includes('overflow-wrap:anywhere')&&css.includes('repeat(auto-fit,minmax(170px,1fr))')&&css.includes('white-space:normal'));
 assert.ok(!/https?:\/\//.test(src),'the screen holds no address: the server decides where to fetch from');
 assert.ok(!src.includes('source_url')&&!src.includes('package_hash')&&!src.includes('tree_sha256'));
 checks.push('workspace.html loads the css/js after ui_product.js; web.py serves both; cards wrap by word and stack on a narrow window; the script holds no address or hash');

 console.log(JSON.stringify({passed:checks.length,checks,scope:'actual engine_updates.js with synthetic DOM and stand-in fetch; no browser, server or network'}));
})().catch(error=>{console.error(error);process.exit(1);});
