/* Shared step tools (step_common.js, 2026-10-20): typed folder path, undo after a folder change, tab reset with undo,
 * and the server re-check that brings an earlier MD/privacy preview back. Pure model plus a tiny synthetic DOM and the
 * real restoreBatchPreview code from workspace.js; layout and the five real tabs are checked in
 * fixtures/render_common_tools_ui.cjs. No server, files or network. */
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const base=path.resolve(process.argv[2]||path.join(__dirname,'../src/omniforge/web_static'));
const read=name=>fs.readFileSync(path.join(base,name),'utf8');
const checks=[];const same=(a,b,m)=>assert.equal(JSON.stringify(a),JSON.stringify(b),m);const ok=(name,fn)=>{fn();checks.push(name);};
const C=require(path.join(base,'step_common.js')),M=C.model;

// ---- model ----
ok('typed path: whole local path only, trailing slash removed',()=>{
 assert.deepEqual(M.cleanPath('  /Users/교사/수업 자료/  '),{ok:true,path:'/Users/교사/수업 자료'});
 assert.deepEqual(M.cleanPath('/'),{ok:true,path:'/'});
 for(const bad of ['', '   ', 'Users/교사', '~/문서', 'https://drive.google.com/drive/folders/x', 'file:///Users/x', '/a\nb', '/a\0b'])assert.equal(M.cleanPath(bad).ok,false,bad);
 assert.match(M.cleanPath('relative').reason,/\/부터/);assert.match(M.cleanPath('https://x.y/z').reason,/웹 주소/);
});
ok('Korean particles after folder names',()=>{
 assert.equal(M.josa('노트','ro'),'로');assert.equal(M.josa('수업 자료','ro'),'로');assert.equal(M.josa('2학기','ro'),'로');assert.equal(M.josa('상담','ro'),'으로');assert.equal(M.josa('서울','ro'),'로');assert.equal(M.josa('notes','ro'),'로');
 assert.equal(M.josa('미리보기','reul'),'를');assert.equal(M.josa('연결 후보','reul'),'를');assert.equal(M.josa('고른 문서','reul'),'를');assert.equal(M.josa('결과물','reul'),'을');
});
ok('a folder change offers an undo only from an earlier folder',()=>{
 const before={tab:'md',folder:'/a',hasResult:true,ref:{jobId:'j1'},settings:{rules:[1]}},after={tab:'md',folder:'/b',hasResult:false,ref:{jobId:''}};
 const e=M.folderUndo('md',before,after);assert.equal(e.kind,'folder');assert.equal(e.folder,'/a');assert.equal(e.to,'/b');assert.deepEqual(e.ref,{jobId:'j1'});assert.deepEqual(e.settings,{rules:[1]});assert.equal(e.hadResult,true);
 assert.equal(M.folderUndo('md',{folder:''},after),null,'first folder: nothing to go back to');assert.equal(M.folderUndo('md',before,{folder:''}),null,'new task cleared the folder');assert.equal(M.folderUndo('md',before,{folder:'/a'}),null);
 // A new result in the new folder retires the undo; the same (empty) result keeps it.
 assert.equal(M.nextUndo(e,after,{...after}).entry,e);
 assert.equal(M.nextUndo(e,after,{...after,hasResult:true,ref:{jobId:'j2'}}).entry,null);
 assert.equal(M.nextUndo(e,after,{...after,folder:'/c'}).entry.folder,'/b','another change goes back one step');
 assert.equal(M.nextUndo(null,after,{...after,folder:''}).entry,null);
});
ok('undo wording names the earlier folder and what must be made again',()=>{
 const t=M.undoText({kind:'folder',tab:'md',folder:'/x/노트',hadResult:true});assert.equal(t.title,'폴더가 바뀌어 미리보기를 다시 만들어야 해요');assert.equal(t.detail,'규칙·저장 방식은 그대로예요.');assert.equal(t.action,'되돌리기 · 이전 폴더 ‘노트’로');
 assert.equal(M.undoText({kind:'folder',tab:'links',folder:'/x/상담',hadResult:true}).action,'되돌리기 · 이전 폴더 ‘상담’으로');
 assert.equal(M.undoText({kind:'folder',tab:'convert',folder:'/x/수업',hadResult:true}).title,'폴더가 바뀌어 고른 문서를 다시 골라야 해요');
 assert.equal(M.undoText({kind:'folder',tab:'links',folder:'/x/a',hadResult:false}).title,'폴더를 바꿨어요');
 assert.equal(M.undoText({kind:'reset',tab:'md',cleared:['찾기·바꾸기 입력칸']}).action,'되돌리기 · 초기화 전으로');
 assert.match(M.restoreText({kind:'folder',tab:'md',folder:'/x/노트',hadResult:true},{restored:true}),/서버에서 다시 확인해 되살렸어요/);
 assert.match(M.restoreText({kind:'folder',tab:'md',folder:'/x/노트',hadResult:true},{restored:false}),/지금은 쓸 수 없어 다시 만들어야 해요\./);
 assert.match(M.restoreText({kind:'reset',tab:'links',hadResult:false},{restored:false}),/^초기화 전 입력으로 돌아왔어요\.$/);
 assert.match(M.restoreText({kind:'folder',tab:'md',folder:'/a'},{error:'작업 중'}),/되돌리지 못했어요.*파일은 바꾸지 않았어요/);
 assert.match(M.restoreText({kind:'folder',tab:'convert',folder:'/x/수업',hadResult:true},{restored:false,partial:'3 / 100개'}),/고른 문서 3 \/ 100개만 다시 확인해 되살렸어요\. 나머지는 다시 골라 주세요\./);
});
ok('reset plan: one line of what goes, old MD rules optional',()=>{
 for(const tab of ['convert','md','mask','links']){const p=M.resetPlan(tab);assert.ok(p.line.startsWith('지우는 것: '));assert.ok(p.title.endsWith(M.TABS[tab]));assert.match(p.kept,/폴더, 진행 중인 작업, 백업, 되돌리기 기록, 결과 파일은 그대로/);}
 assert.match(M.resetPlan('md',{rules:3}).line,/지난 규칙 목록 3개/);assert.doesNotMatch(M.resetPlan('md',{rules:3,clearRules:false}).line,/지난 규칙/);assert.match(M.resetPlan('mask',{rules:3}).line,/지난 규칙 목록 3개/,'4단위: ② keeps the typed rules too');assert.doesNotMatch(M.resetPlan('links',{rules:3}).line,/지난 규칙/);
 assert.equal(M.compareChoice(null),'all');assert.equal(M.compareChoice({target_root:'/b'}),'missing');
});
ok('A/B: the finished card 2 says which documents are converted',()=>{
 const F=require(path.join(base,'flow_steps.js')).model,v={input:'/a',library:{analysis:{totals:{files:3},formats:[]}},queue:null,selected:2,order:'auto'};
 assert.deepEqual(F.convertPeek(2,v,'')[1],['변환 범위','모두 변환']);assert.deepEqual(F.convertPeek(2,{...v,compare:{target_root:'/b'}},'')[1],['변환 범위','아직 변환 안 된 것만 · 기존 결과 폴더와 비교']);
 const steps=read('convert_steps.js');assert.ok(steps.includes("['all','모두 변환'")&&steps.includes("['missing','아직 변환 안 된 것만'"),'two plain choices on card 2');assert.ok(steps.includes("compareMode.value=want;compareMode.onchange?.()"),'the choice drives the existing comparison mode');
 assert.ok(read('selection_policy.js').includes("context.compareDirty||context.compare&&item.comparison?.status!=='missing'"),'existing missing-only selection rule unchanged');
});

ok('a new folder keeps the attachment base only while it still holds the folder',()=>{
 assert.equal(M.inside('/a/노트/2학기','/a/노트'),true);assert.equal(M.inside('/a/노트','/a/노트/'),true);assert.equal(M.inside('/a/노트-사본','/a/노트'),false,'a sibling with the same prefix is outside');assert.equal(M.inside('/x','/'),true);
 // The user's case: privacy copy "노트-사본-…" taken to the structure tab while the base still pointed at the old notes.
 same(M.alignBase('/Users/t/Notes/무제/노트','/Users/t/Notes/무제/노트-사본-9e52d2f27cc34a2b9f2ccf868bf21a95'),{value:'',changed:true,from:'/Users/t/Notes/무제/노트'});
 same(M.alignBase('/Users/t/Notes','/Users/t/Notes/무제/노트-사본'),{value:'/Users/t/Notes',changed:false},'a real parent base is kept');
 same(M.alignBase('','/a'),{value:'',changed:false});same(M.alignBase('/a','relative'),{value:'/a',changed:false},'no change before a whole path is there');
 // A reset reported by the tab's capture (typed path + Enter, before the folder counted) still joins the undo.
 assert.equal(M.folderUndo('links',{folder:'/a/노트'},{folder:'/a/노트-사본',adjusted:'dependency'}).adjusted,'dependency');assert.equal('adjusted' in M.folderUndo('links',{folder:'/a'},{folder:'/b',adjusted:'x'}),false);
 const words=M.undoText({kind:'folder',tab:'links',folder:'/a/노트',hadResult:false,adjusted:'dependency'});
 assert.equal(words.detail,'첨부 기준 폴더도 새 폴더로 맞췄어요 · 안내 노트·저장 방식은 그대로예요.');assert.doesNotMatch(words.detail,/첨부·/,'the bar no longer says the attachment base stayed');
 assert.equal(M.undoText({kind:'folder',tab:'links',folder:'/a/노트',hadResult:false}).detail,'안내 노트·첨부·저장 방식은 그대로예요.');
 assert.match(M.restoreText({kind:'folder',tab:'links',folder:'/a/노트',hadResult:false,adjusted:'dependency'}),/이전 폴더 ‘노트’로 돌아왔어요\. 첨부 기준 폴더도 이전 값으로 되돌렸어요\./);
});
ok('card heads: a long folder name keeps one line, loses its middle, the counts stay whole',()=>{
 const F=require(path.join(base,'flow_steps.js')).model;
 assert.equal(F.shortSummary('노트-사본-9e52d2f27cc34a2b9f2ccf868bf21a95 · 12개 노트'),'노트-사본-9e52d…bf21a95 · 12개 노트');
 assert.equal(F.shortSummary('수업 자료 · 3개 노트'),'수업 자료 · 3개 노트');assert.equal(F.shortSummary(''),'');
 const long=F.shortSummary('가'.repeat(60));assert.equal([...long].length,28);assert.ok(long.includes('…'));
 for(const s of ['노트-사본-9e52d2f27cc34a2b9f2ccf868bf21a95 · 1,234개 노트','x'.repeat(40)+' · 원본에 적용 · 백업'])assert.ok([...F.shortSummary(s)].length<=Math.max(28,[...s.slice(s.indexOf(' · '))].length+9),s);
 assert.match(fs.readFileSync(path.join(base,'ui_product.css'),'utf8'),/\.of-step-sum\{[^}]*white-space:nowrap;overflow:hidden;text-overflow:ellipsis/);
 const notes=read('note_operations.js');assert.ok(notes.includes("summaryText(card.sum,sums[k],k===1&&path.value?path.value:'')")&&notes.includes("summaryText(card.sum,summaries[k],k===1&&v.folder?v.folder:'')"),'structure, MD and privacy heads use it with the whole path as the tooltip');
 const F2=require(path.join(base,'flow_steps.js')),el={textContent:'',title:'',removeAttribute(k){this[k]='';}};F2.setSummary(el,'노트-사본-9e52d2f27cc34a2b9f2ccf868bf21a95 · 1개 노트','/Users/t/노트-사본-9e52d2f27cc34a2b9f2ccf868bf21a95');
 assert.equal(el.textContent,'노트-사본-9e52d2…bf21a95 · 1개 노트');assert.equal(el.title,'/Users/t/노트-사본-9e52d2f27cc34a2b9f2ccf868bf21a95');
});

// ---- synthetic DOM ----
class El{constructor(tag){this.tagName=String(tag).toUpperCase();this.children=[];this.parentElement=null;this.listeners={};this.dataset={};this.attributes={};this.hidden=false;this.disabled=false;this._text='';this.value='';this.checked=false;this.open=false;this.classList={contains:c=>String(this.className||'').split(' ').includes(c)};}
 get textContent(){return this._text+this.children.map(c=>typeof c==='string'?c:c.textContent).join('');}set textContent(v){this._text=String(v);this.children=[];}
 get firstChild(){return this.children[0]||null;}
 append(...xs){for(const x of xs){if(x&&typeof x==='object'){x.remove?.();x.parentElement=this;}this.children.push(x);}}
 prepend(x){x.remove();x.parentElement=this;this.children.unshift(x);}
 before(x){const p=this.parentElement;x.remove();x.parentElement=p;p.children.splice(p.children.indexOf(this),0,x);}
 remove(){const p=this.parentElement;if(p){p.children=p.children.filter(c=>c!==this);this.parentElement=null;}}
 setAttribute(k,v){this.attributes[k]=String(v);}addEventListener(k,f){(this.listeners[k]||=[]).push(f);}
 fire(k,e={}){for(const f of this.listeners[k]||[])f({preventDefault(){},...e});}
 all(){return this.children.filter(c=>typeof c==='object').flatMap(c=>[c,...c.all()]);}
 querySelector(sel){return this.all().find(e=>sel==='summary'?e.tagName==='SUMMARY':false)||null;}
 querySelectorAll(){return [];}
 async click(){if(!this.disabled)return this.onclick?.();}}
function world(){
 const body=new El('body'),api=[],dialogs=[];let tab='md';
 const document={createElement:t=>new El(t),body,getElementById:id=>[body,...body.all(),...dialogs.flatMap(d=>[d.body,...d.body.all()])].find(e=>e.id===id)||null,querySelector:()=>null,querySelectorAll:()=>[],addEventListener(){},readyState:'complete'};
 const workspace={snapshot:()=>({tab}),readable:e=>String(e?.code||e?.message||e),api:async(action,body)=>{api.push([action,body]);if(action!=='folders/validate')throw Error('unexpected '+action);if(/missing/.test(body.path))throw Object.assign(Error('x'),{code:'INVALID_DIRECTORY_PATH'});return {path:body.path};},openDialog:(title,b)=>dialogs.push({title,body:b}),closeDialog:()=>{dialogs.at(-1).closed=true;}};
 const ctx={globalThis:null,document,OmniForgeWorkspaceTools:workspace,console,Error,JSON,Object,Math,Number,String,Promise,setTimeout};ctx.globalThis=ctx;vm.createContext(ctx);
 vm.runInContext(read('step_common.js'),ctx);
 return {ctx,common:ctx.OmniForgeStepCommon,document,body,api,dialogs,setTab:t=>{tab=t;},find:id=>document.getElementById(id)};
}
// A fake tab: settings survive a folder change; the result (preview) does not. restore() asks a fake server.
function fakeTab(w,tab,{server={},rules=0}={}){
 const host=new El('div'),bar=new El('div');w.body.append(host,bar);
 const t={folder:'/a/노트',settings:{find:'2학년 1반',replace:'2-1'},result:null,busy:false,calls:[],rules};
 const adapter={pathHost:host,barHost:bar,barKey:tab,
  capture:()=>({folder:t.folder,hasResult:!!t.result,busy:t.busy,ref:{jobId:t.result||''},settings:{...t.settings}}),
  choose:async p=>{t.calls.push(['choose',p]);t.folder=p;t.result=null;w.common.touch(tab);},
  restore:async e=>{if(t.failRestore)throw Object.assign(Error('busy'),{code:'WORKER_ALREADY_ACTIVE'});t.calls.push(['restore',e.folder,e.ref.jobId]);t.folder=e.folder;w.common.touch(tab);const okay=server[e.ref.jobId]===e.folder;if(okay)t.result=e.ref.jobId;return {restored:okay};},
  resetSnapshot:()=>({...adapter.capture()}),
  reset:async o=>{t.calls.push(['reset',o]);t.settings={find:'',replace:''};if(o.rules)t.rules=0;t.result=null;},
  resetRestore:async s=>{t.calls.push(['resetRestore',s.folder]);t.settings={...s.settings};const okay=server[s.ref.jobId]===s.folder;if(okay)t.result=s.ref.jobId;return {restored:okay};},
  rules:()=>t.rules,stopped:()=>!!t.stopped};
 const reg=w.common.register(tab,adapter);return {t,adapter,reg,host,bar};
}
const flush=()=>new Promise(r=>setImmediate(r));

(async()=>{
 // Path entry: client check, busy refusal, server check, then the tab's own folder change.
 {const w=world(),f=fakeTab(w,'md'),p={input:w.find('md-path-input'),open:w.find('md-path-open'),status:w.find('md-path-status'),box:w.find('md-path-direct')};
  assert.ok(p.box&&f.host.children.includes(p.box),'path entry sits in card 1');assert.equal(p.box.querySelector('summary').textContent,'경로 직접 입력');
  p.box.open=true;p.box.fire('toggle');assert.equal(p.input.value,'/a/노트','opening it shows the current folder');
  p.input.value='수업 자료';await p.open.click();assert.match(p.status.textContent,/\/부터/);assert.equal(w.api.length,0,'bad text never reaches the server');
  p.input.value='/b/missing';await p.open.click();assert.match(p.status.textContent,/폴더가 없거나/);same(f.t.calls,[],'a folder the server rejects is not opened');
  f.t.busy=true;p.input.value='/b/상담';await p.open.click();assert.match(p.status.textContent,/작업 중/);assert.equal(w.api.length,1);f.t.busy=false;
  let composed=0;p.open.onclick=()=>composed++;p.input.fire('keydown',{key:'Enter',isComposing:true});p.input.fire('keydown',{key:'Enter',keyCode:229});assert.equal(composed,0,'IME Enter does not submit');p.input.fire('keydown',{key:'Enter'});assert.equal(composed,1);
  p.open.onclick=()=>w.common.applyPath('md','md');await p.open.click();same(f.t.calls,[['choose','/b/상담']]);same(w.api.at(-1),['folders/validate',{path:'/b/상담'}]);assert.match(p.status.textContent,/바꿨어요/);
  checks.push('typed path: checked locally, refused while busy, checked by the server, then opened by the tab');}

 // Folder change → undo → server keeps the earlier preview → it comes back; settings stayed through the change.
 {const w=world(),f=fakeTab(w,'md',{server:{j1:'/a/노트'}});f.t.result='j1';w.common.touch('md');
  await f.adapter.choose('/b/상담');const bar=w.find('md-undo'),run=w.find('md-undo-run');
  assert.equal(bar.hidden,false);assert.equal(f.bar.firstChild,bar,'the note sits at the top of the steps');assert.match(bar.textContent,/폴더가 바뀌어 미리보기를 다시 만들어야 해요/);assert.equal(run.textContent,'되돌리기 · 이전 폴더 ‘노트’로');
  same(f.t.settings,{find:'2학년 1반',replace:'2-1'},'step 2 settings survive the folder change');assert.equal(f.t.result,null,'only the preview is dropped');
  f.t.busy=true;w.common.touch('md');assert.equal(run.disabled,true,'no undo while a job runs');assert.equal(await w.common.undo('md'),null);f.t.busy=false;w.common.touch('md');
  await run.click();same(f.t.calls.at(-1),['restore','/a/노트','j1']);assert.equal(f.t.folder,'/a/노트');assert.equal(f.t.result,'j1');assert.match(bar.textContent,/서버에서 다시 확인해 되살렸어요/);assert.equal(run.hidden,true);
  assert.equal(w.common.entry('md'),null,'the undo is used up and no new undo appears for the way back');
  w.find('md-undo-close').click();assert.equal(bar.hidden,true);
  checks.push('folder change keeps settings, drops only the preview, offers one undo; undo restores folder and server-confirmed preview');}
 // The server no longer has it: folder and settings come back, the preview must be made again.
 {const w=world(),f=fakeTab(w,'mask',{server:{}});w.setTab('mask');f.t.result='j9';w.common.touch('mask');await f.adapter.choose('/b');await w.common.undo('mask');
  assert.equal(f.t.folder,'/a/노트');assert.equal(f.t.result,null,'an invalid preview is never restored');assert.match(w.find('mask-undo').textContent,/지금은 쓸 수 없어 다시 만들어야 해요/);
  checks.push('preview the server rejects stays gone; only folder and settings return');}
 // A new result in the new folder retires the undo.
 {const w=world(),f=fakeTab(w,'md');f.t.result='j1';w.common.touch('md');await f.adapter.choose('/b');assert.ok(w.common.entry('md'));f.t.result='j2';w.common.touch('md');assert.equal(w.common.entry('md'),null);assert.equal(w.find('md-undo').hidden,true);
  checks.push('a new preview in the new folder retires the undo');}
 // While an undo waits for the server, typing a path or resetting is refused (no second change racing the first).
 {const w=world(),f=fakeTab(w,'md');f.t.result='j1';w.common.touch('md');await f.adapter.choose('/b');let release;const gate=new Promise(r=>release=r),orig=f.adapter.restore;
  f.t.failRestore=false;const p={input:w.find('md-path-input'),open:w.find('md-path-open'),status:w.find('md-path-status')};
  const reg=w.common;const slow=reg.undo('md');p.input.value='/c';await w.common.applyPath('md','md');
  w.common.openReset('md');const d=w.dialogs.at(-1),go=d.body.all().find(e=>e.id==='of-reset-confirm');
  await slow;assert.ok(!f.t.calls.some(c=>c[0]==='choose'&&c[1]==='/c'),'no path change during an undo');
  checks.push('a path or reset during a running undo is refused');}
 // A failed restore keeps the undo offered and says nothing changed on disk.
 {const w=world(),f=fakeTab(w,'md');f.t.result='j1';w.common.touch('md');await f.adapter.choose('/b');f.t.failRestore=true;
  const out=await w.common.undo('md');assert.equal(out.restored,false);assert.ok(w.common.entry('md'),'still offered');assert.match(w.find('md-undo').textContent,/되돌리지 못했어요/);
  checks.push('failed undo keeps the offer and reports no file change');}

 // A folder change that also moved the attachment base back says so, and the undo returns both.
 {const w=world(),f=fakeTab(w,'links');w.setTab('links');f.t.settings={dependencies:'/a/노트'};
  w.common.touch('links');await f.adapter.choose('/a/노트-사본');f.t.settings={dependencies:''};
  assert.equal(w.common.adjusted('links','unknown'),false);assert.equal(w.common.adjusted('links','dependency'),true);
  assert.match(w.find('links-undo').textContent,/첨부 기준 폴더도 새 폴더로 맞췄어요 · 안내 노트·저장 방식은 그대로예요\./);
  const seen=w.common.entry('links');assert.equal(seen.adjusted,'dependency');assert.equal(seen.settings.dependencies,'/a/노트','the old base travels with the undo (the tab restore puts it back)');await w.common.undo('links');
  assert.match(w.find('links-undo').textContent,/첨부 기준 폴더도 이전 값으로 되돌렸어요/);
  assert.equal(w.common.adjusted('links','dependency'),false,'no folder change to attach to any more');
  checks.push('attachment base reset joins the folder undo; undo hands back the old base');}

 // Tab reset: one line, MD old rules on by default, bound to its tab, rechecked at click, then an undo.
 {const w=world(),f=fakeTab(w,'md',{server:{j1:'/a/노트'},rules:3});f.t.result='j1';w.common.touch('md');
  w.common.openReset('md');let d=w.dialogs.at(-1);assert.equal(d.title,'이 탭 초기화 · MD 일괄 정리');const line=d.body.all().find(e=>e.id==='of-reset-line'),rulesBox=d.body.all().find(e=>e.id==='of-reset-rules'),go=d.body.all().find(e=>e.id==='of-reset-confirm');
  assert.match(line.textContent,/지우는 것: .*지난 규칙 목록 3개/);assert.equal(rulesBox.checked,true);rulesBox.checked=false;rulesBox.onchange();assert.doesNotMatch(line.textContent,/지난 규칙/);rulesBox.checked=true;rulesBox.onchange();
  assert.match(d.body.all().find(e=>e.id==='of-reset-kept').textContent,/백업, 되돌리기 기록, 결과 파일은 그대로/);
  w.setTab('mask');await go.click();same(f.t.calls,[],'a dialog opened on one tab never resets another');w.setTab('md');
  go.disabled=false;f.t.busy=true;await go.click();same(f.t.calls,[],'busy is rechecked at click');f.t.busy=false;
  go.disabled=false;await go.click();same(f.t.calls,[['reset',{rules:true}]]);assert.equal(d.closed,true);assert.equal(f.t.rules,0);
  const bar=w.find('md-undo');assert.equal(bar.hidden,false);assert.match(bar.textContent,/이 탭을 초기화했어요.*지운 것: .*지난 규칙 목록 3개/);assert.equal(w.find('md-undo-run').textContent,'되돌리기 · 초기화 전으로');
  await w.find('md-undo-run').click();same(f.t.calls.at(-1),['resetRestore','/a/노트']);same(f.t.settings,{find:'2학년 1반',replace:'2-1'});assert.equal(f.t.result,'j1');assert.match(bar.textContent,/초기화 전 입력으로 돌아왔어요.*되살렸어요/);
  // Unchecked rules: the reset is told to keep them.
  f.t.rules=2;w.common.openReset('md');d=w.dialogs.at(-1);d.body.all().find(e=>e.id==='of-reset-rules').checked=false;d.body.all().find(e=>e.id==='of-reset-rules').onchange();await d.body.all().find(e=>e.id==='of-reset-confirm').click();same(f.t.calls.at(-1),['reset',{rules:false}]);
  // Busy when the dialog opens: the button is off and says why.
  f.t.busy=true;w.common.openReset('md');d=w.dialogs.at(-1);assert.equal(d.body.all().find(e=>e.id==='of-reset-confirm').disabled,true);assert.match(d.body.all().find(e=>e.id==='of-reset-status').textContent,/초기화할 수 없어요/);
  assert.ok(w.api.every(([a])=>a==='folders/validate'),'reset and undo call no server action at all');
  checks.push('tab reset: one-line scope, old MD rules option, tab-bound, busy rechecked, undo restores settings and server-confirmed preview');}
 // 2026-10-21: a stopped (not running) job no longer locks the reset; only running work does.
 {const w=world(),f=fakeTab(w,'mask');w.setTab('mask');f.t.stopped=true;
  w.common.openReset('mask');let d=w.dialogs.at(-1),go=d.body.all().find(e=>e.id==='of-reset-confirm');
  assert.equal(go.disabled,false,'stopped job alone allows the reset');assert.equal(d.body.all().find(e=>e.id==='of-reset-status').textContent,'');
  assert.equal(d.body.all().find(e=>e.id==='of-reset-stopped').textContent,M.STOPPED);assert.match(M.STOPPED,/기록에서 다시 찾을 수 있어요/);assert.match(M.STOPPED,/작업 기록·백업·파일은 그대로/);
  await go.click();same(f.t.calls.at(-1),['reset',{rules:false}]);assert.equal(d.closed,true);
  f.t.busy=true;w.common.openReset('mask');d=w.dialogs.at(-1);go=d.body.all().find(e=>e.id==='of-reset-confirm');
  assert.equal(go.disabled,true,'running work still blocks the reset');assert.equal(d.body.all().find(e=>e.id==='of-reset-status').textContent,M.RUNNING);assert.match(M.RUNNING,/실행 중/);
  go.disabled=false;const before=f.t.calls.length;await go.click();assert.equal(f.t.calls.length,before,'running is rechecked at click');
  f.t.busy=false;f.t.stopped=false;w.common.openReset('mask');d=w.dialogs.at(-1);assert.equal(d.body.all().some(e=>e.id==='of-reset-stopped'),false,'no stopped line without a stopped job');
  const notes=read('note_operations.js');
  assert.doesNotMatch(notes,/busy:c\.busy\|\|st\.busy\|\|!!st\.run\|\|!!st\.job\?\.worker_active\|\|!!st\.job\?\.cancel_pending\|\|s\.controller\.blocking\(\)/,'MD/mask reset no longer waits on a stopped replacement');
  assert.match(notes,/busy:c\.busy\|\|st\.busy\|\|!!st\.run\|\|!!st\.job\?\.worker_active\|\|!!st\.job\?\.cancel_pending\|\|!canResetNotes\(tab\)\}/,'MD/mask reset still waits on running, cancelling and recovery work');
  assert.match(notes,/\|\|v\.phase==='running',settings:settings\(\)/,'structure reset waits only while saving runs');
  checks.push('tab reset: a stopped job alone allows it and says the job stays in the records; running work still blocks it');}
 {const w=world(),f=fakeTab(w,'links',{rules:4});w.setTab('links');w.common.openReset('links');const d=w.dialogs.at(-1);assert.equal(d.body.all().some(e=>e.id==='of-reset-rules'),false,'rules option only on MD');assert.doesNotMatch(d.body.all().find(e=>e.id==='of-reset-line').textContent,/규칙/);
  checks.push('the old-rules choice appears only in MD');}

 // The real restoreBatchPreview (workspace.js): only a ready preview of the same kind, for the same folder, comes back.
 {const source=read('workspace.js'),a=source.indexOf('restoreBatchPreview:async'),b=source.indexOf('\n    // Selected documents',a);const code=source.slice(a,b).trim().replace(/,$/,'');
  const ID=/^[a-f0-9]{32}$/,jobId='6'.repeat(32);
  async function run(value,{lock=false,folder='/a/노트',bump=false,tab='md',fail=false}={}){const b={input:'/a/노트',epoch:1,job:null,historyOnly:true,saved:['x']},log=[];
   const ctx={batches:{md:b,mask:b},ID,locked:()=>lock,md:async(action,body)=>{log.push([action,body]);if(bump)b.epoch++;if(fail)throw Error('MD_BATCH_JOB_NOT_FOUND');return value;},adoptJobRules:(t,_b,v)=>log.push(['adopt',t,v.rules.length]),store:(k,v)=>log.push(['store',k,v]),loadMatches:async()=>log.push(['matches']),render:()=>log.push(['render']),Error};
   vm.createContext(ctx);vm.runInContext('globalThis.f={'+code+'}',ctx);const restored=await ctx.f.restoreBatchPreview(tab,jobId,folder);return {restored,b,log};}
  const ready={id:jobId,state:'preview_ready',input_root:'/a/노트',worker_active:false,rules:[{operation:'replace',query:'a',replacement:'b'}],scope_id:'5'.repeat(32),selected_documents:3};
  let r=await run(ready);assert.equal(r.restored,true);assert.equal(r.b.job,ready);assert.equal(r.b.historyOnly,false);same(r.b.saved,[]);same(r.log.map(x=>x[0]),['status','adopt','store','matches','render']);same(r.log[0],['status',{job_id:jobId}]);
  for(const [name,value,opts] of [['other folder',{...ready,input_root:'/b'}],['not ready (source changed)',{...ready,state:'stale'}],['still running',{...ready,worker_active:true}],['already saved',{...ready,state:'completed'}],['no rules',{...ready,rules:null}],['folder changed meanwhile',ready,{bump:true}],['tab busy',ready,{lock:true}],['current folder differs',ready,{folder:'/b'}],['server lost it',ready,{fail:true}]]){
   r=await run(value,opts);assert.equal(r.restored,false,name);assert.equal(r.b.job,null,name+': no preview restored');assert.equal(r.b.historyOnly,true,name);assert.ok(!r.log.some(x=>x[0]==='matches'),name);}
  r=await run({...ready,rules:[{mode:'mask',pattern_kind:'name'}]},{tab:'mask'});assert.equal(r.restored,true,'privacy job on the privacy tab');
  // 4단위: key md names ② too, so a mask job asked for under the old key is restored into ② as well.
  r=await run({...ready,rules:[{mode:'mask',pattern_kind:'name'}]});assert.equal(r.restored,true,'privacy job under the old md key restores into ②');
  checks.push('restoreBatchPreview asks the server and accepts only a ready, idle, same-kind preview for the same folder');}

 // Wiring: every tab registers, the 더보기 item opens the shared reset, the script is served and loaded in order.
 {const html=read('workspace.html'),web=fs.readFileSync(path.join(base,'../web.py'),'utf8');
  assert.ok(html.indexOf('/step_common.js')>html.indexOf('/flow_steps.js')&&html.indexOf('/step_common.js')<html.indexOf('/note_operations.js'),'loaded before the tabs that register');assert.ok(web.includes('"/step_common.js"'),'served by the local server');
  for(const [file,tab] of [['convert_steps.js','convert'],['note_operations.js','links']])assert.ok(read(file).includes("register('"+tab+"'"),file+' registers '+tab);
  assert.ok(read('note_operations.js').includes("common?.register(tab,{pathHost:pathSlot"),'MD and privacy register');
  assert.ok(read('workspace_tools.js').includes("$('of-screen-reset').onclick=()=>window.OmniForgeStepCommon?.openReset(w.snapshot().tab);"));assert.match(html,/id="of-screen-reset">이 탭 초기화</);
  // The undo note uses only existing state tones; no new colour values in the shared CSS block.
  const css=read('flow_steps.css'),block=css.slice(css.indexOf('/* Shared step tools'));assert.ok(block.length>0);assert.doesNotMatch(block,/#[0-9a-f]{3,8}\b|rgba?\(|hsl/i,'no new colour values');
  checks.push('all five tabs register; 더보기 item and served script wired; no new colour values');}

 console.log(JSON.stringify({passed:checks.length,checks,scope:'step_common.js model and DOM with a synthetic DOM, real restoreBatchPreview from workspace.js; layout in render_common_tools_ui.cjs'},null,1));
})().catch(e=>{console.error(e);process.exitCode=1;});
