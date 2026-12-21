// ① 두 폴더 고르기의 자주 쓰는 폴더 연결(세트)·최근 연결·[이 폴더로 미리보기]와 화면 고침 (2026-11-04, 덜어낸 첫 화면 2026-12-03). vault_sync_ui.cjs의 합성 DOM·API 틀을 그대로 빌려 쓴다.
// 서버·브라우저·파일 없음. 세트·최근 짝은 window.OmniForgeWorkspaceTools.api('vault/*') 스텁이 답하고, 폴더 열기는 /api/vault-sync/open 합성 응답이 답한다.
const fs=require('node:fs'),assert=require('node:assert/strict');
// 합성 DOM은 vm 안 다른 realm이라 배열·객체의 prototype이 다르다: 깊은 비교는 느슨한 deepEqual로 값만 본다.
const deep=require('node:assert').deepEqual;
const source=fs.readFileSync(__dirname+'/vault_sync_ui.cjs','utf8');
const harness=new Function('require','__dirname','process',source.slice(0,source.indexOf('(async()=>'))+';return {setup,tick,opened,result,S,T,err};')(require,__dirname,process);
const {setup,tick,opened,result,S,T,err}=harness;
const S2='/Users/teacher/Documents/학교/2025 활동',T2='/Users/teacher/Notes/2025';
const pv=()=>({id:'pv',state:'ready',done:0,total:0,result:result([])});
const set=(id,name,source,target,missing=false)=>({id,name,source,target,created_at:'2026-11-04T00:00:00+00:00',missing});
// 합성 서버: 세트·최근 짝 목록을 기억하고 vault/* 요청에 답한다. 응답은 실제 서버처럼 두 목록 전체.
function pairServer(initial){
 const state={sets:[...(initial.sets||[])],recent:[...(initial.recent||[])]},calls=[];let seq=0;
 const view=()=>({sets:state.sets.map(s=>({...s})),recent:state.recent.map(p=>({...p}))});
 const api=async(action,payload)=>{calls.push(JSON.parse(JSON.stringify({action,payload:payload||{}})));
  if(action==='vault/pairs')return view();
  if(action==='vault/pair-sets-save'){if(state.sets.length>=20){const e=Error('WORKSPACE_PAIR_SETS_LIMIT');e.code='WORKSPACE_PAIR_SETS_LIMIT';throw e;}
   const same=state.sets.find(s=>s.source===payload.source&&s.target===payload.target);if(same)same.name=payload.name;else state.sets.push(set('id'+(++seq),payload.name,payload.source,payload.target));return view();}
  if(action==='vault/pair-sets-rename'){const s=state.sets.find(s=>s.id===payload.id);if(!s){const e=Error('WORKSPACE_PAIR_SET_UNKNOWN');e.code='WORKSPACE_PAIR_SET_UNKNOWN';throw e;}s.name=payload.name;return view();}
  if(action==='vault/pair-sets-remove'){state.sets=state.sets.filter(s=>s.id!==payload.id);return view();}
  if(action==='vault/recent-pairs-add'){const pair={source:payload.source,target:payload.target,missing:false};state.recent=[pair,...state.recent.filter(p=>!(p.source===pair.source&&p.target===pair.target))].slice(0,5);return view();}
  throw Error(action);};
 return {state,calls,api};
}
const chips=t=>t.g('of-vault-pair-sets').children.filter(e=>e.className.includes('of-vault-pair')).map(c=>({id:c.dataset.id,name:c.children[0].textContent,missing:c.className.includes('is-missing'),tags:c.children.filter(x=>x.tagName==='SPAN').map(x=>x.textContent)}));
const recentButtons=t=>t.g('of-vault-recent-pairs').children.filter(e=>e.tagName==='BUTTON').map(b=>b.textContent);
(async()=>{
 const checks=[];
 // ---- 순수 model: 폴더 이름·표시 이름·응답 정리·최근 짝에서 세트 빼기
 {const t=setup({open:()=>opened(1)});const m=t.window.OmniForgeVaultSync.pairs;
  assert.equal(m.folderName('/Users/teacher/Notes/200-활동/'),'200-활동');assert.equal(m.folderName(''),'');
  assert.equal(m.pairLabel(S,T),'200-활동 → 200-활동');
  const cleaned=m.cleanPairs({sets:[set('a','하나',S,T),{id:'b',name:'',source:S,target:T},{id:'c',name:'x',source:'relative',target:T},{id:'d',name:'같음',source:S,target:S},null,{id:'e',name:'없음',source:S2,target:T2,missing:true,extra:1}],recent:[{source:S2,target:T2},{source:S,target:T,missing:true},{source:'x'}]});
  deep(JSON.parse(JSON.stringify(cleaned)),{sets:[{id:'a',name:'하나',source:S,target:T,missing:false},{id:'e',name:'없음',source:S2,target:T2,missing:true}],recent:[{source:S2,target:T2,missing:false},{source:S,target:T,missing:true}]});
  deep(JSON.parse(JSON.stringify(m.visibleRecent(cleaned.sets,cleaned.recent))),[],'a recent pair that is also a set is hidden');
  deep(m.visibleRecent([],Array.from({length:7},(_,i)=>({source:'/a'+i,target:'/b',missing:false}))).length,5,'five recent pairs at most');
  deep(JSON.parse(JSON.stringify(m.cleanPairs(null))),{sets:[],recent:[]});
  checks.push('model: folder names, labels, response cleaning (bad rows dropped) and recent-minus-sets');}

 // ---- 화면 고침: 열기 전 ②는 안내 한 줄만, 빈 경로는 일반 글꼴 class, ①의 두 버튼
 {const t=setup({open:()=>opened(1),preview:pv});const srv=pairServer({});t.window.OmniForgeWorkspaceTools.api=srv.api;await tick();const {g}=t;
  assert.equal(g('of-vault-open'),null,'the separate [열기] button is gone');assert.equal(g('of-vault-open-preview').textContent,'이 폴더로 미리보기');assert.equal(g('of-vault-open-preview').dataset.stepPrimary,'true');
  assert.equal(g('of-vault-pair-hint').hidden,false);assert.equal(g('of-vault-pair-hint').textContent,'1단계 두 폴더 고르기에서 두 폴더를 고르면 여기에 폴더 연결이 나와요.');
  for(const id of ['of-vault-folders','of-vault-auto-folders','of-vault-exts','of-vault-naming','of-vault-mask'])assert.equal(g(id).hidden,true,id+' hidden before open');
  assert.equal(g('of-vault-save-folders').parentElement.hidden,true,'folder actions hidden before open');
  deep(g('of-vault-step-2-content').children.filter(e=>!e.hidden&&e.tagName!=='DATALIST').map(e=>e.id),['of-vault-pair-hint'],'only the one hint shows before open (the datalist draws nothing)');
  assert.ok(g('of-vault-source-path').className.includes('is-empty')&&g('of-vault-target-path').className.includes('is-empty'),'empty paths use the plain font class');
  assert.equal(g('of-vault-open-preview').disabled,true);assert.equal(g('of-vault-pair-save').disabled,true,'nothing to save before two folders');
  assert.match(t.text('of-vault-pair-sets'),/자주 쓰는 폴더 연결.*아직 저장한 연결이 없어요/);assert.equal(g('of-vault-recent-pairs').hidden,true,'no recent row without recent pairs');
  deep(srv.calls.map(c=>c.action),['vault/pairs'],'one list read on load');
  t.picks.push(S,T);g('of-vault-pick-source').click();await tick();deep(t.calls.map(c=>c.action),[],'one folder alone opens nothing');g('of-vault-pick-target').click();await tick();
  assert.ok(!g('of-vault-source-path').className.includes('is-empty'),'a chosen path drops the empty class');assert.equal(g('of-vault-pair-save').disabled,false);
  deep(t.calls.map(c=>c.action),['open','preview'],'choosing both folders by hand opens and previews with no further click');assert.equal(g('of-vault-open-preview').textContent,'다시 읽고 미리보기');
  assert.equal(g('of-vault-pair-hint').hidden,true);assert.equal(g('of-vault-pair-hint').parentElement.children[1].hidden,false,'intro hint shows after open');
  for(const id of ['of-vault-folders','of-vault-auto-folders','of-vault-exts','of-vault-naming','of-vault-mask'])assert.equal(g(id).hidden,false,id+' shown after open');
  assert.equal(g('of-vault-save-folders').parentElement.hidden,false);
  deep(srv.calls.at(-1),{action:'vault/recent-pairs-add',payload:{source:S,target:T}},'a successful open records the pair as recent');
  assert.equal(g('of-vault-recent-pairs').hidden,false);deep(recentButtons(t),['200-활동 → 200-활동']);
  checks.push('A: before open ② shows one hint and no empty boxes; empty paths get is-empty; a successful open records a recent pair');
  // 세트로 저장: 대화창에 기본 이름(원본 이름 → 볼트 이름), 저장하면 vault/pair-sets-save, 줄에 이름 단추가 생기고 최근 줄에서는 빠진다.
  g('of-vault-pair-save').click();const dialog=t.dialog();assert.equal(dialog.title,'이 연결 저장');
  const input=dialog.body.all().find(e=>e.id==='of-vault-pair-name');assert.equal(input.value,'200-활동 → 200-활동','default name is 원본 이름 → 볼트 이름');
  input.value='  ';dialog.body.all().find(e=>e.id==='of-vault-pair-go').click();assert.ok(t.dialog(),'an empty name keeps the dialog open');
  input.value='2026 활동';dialog.body.all().find(e=>e.id==='of-vault-pair-go').click();await tick();
  assert.equal(t.dialog(),null);deep(srv.calls.at(-1),{action:'vault/pair-sets-save',payload:{name:'2026 활동',source:S,target:T}});
  deep(chips(t).map(c=>[c.name,c.missing]),[['2026 활동',false]]);assert.match(t.text('of-vault-step-1-state'),/‘2026 활동’\(으\)로 저장했어요/);
  assert.equal(g('of-vault-recent-pairs').hidden,true,'the saved pair leaves the recent row');
  // 이름 바꾸기·빼기
  const chip=g('of-vault-pair-sets').children.find(e=>e.className.includes('of-vault-pair'));
  chip.children.find(b=>b.textContent==='이름 바꾸기').click();assert.equal(t.dialog().title,'연결 이름 바꾸기');const rename=t.dialog().body.all().find(e=>e.id==='of-vault-pair-name');assert.equal(rename.value,'2026 활동');
  rename.value='바뀐 이름';t.dialog().body.all().find(e=>e.id==='of-vault-pair-go').click();await tick();
  deep(srv.calls.at(-1),{action:'vault/pair-sets-rename',payload:{id:'id1',name:'바뀐 이름'}});deep(chips(t).map(c=>c.name),['바뀐 이름']);
  g('of-vault-pair-sets').children.find(e=>e.className.includes('of-vault-pair')).children.find(b=>b.textContent==='빼기').click();await tick();
  deep(srv.calls.at(-1),{action:'vault/pair-sets-remove',payload:{id:'id1'}});deep(chips(t),[]);assert.match(t.text('of-vault-step-1-state'),/‘바뀐 이름’ 연결을 뺐어요/);
  assert.equal(g('of-vault-recent-pairs').hidden,false,'the pair shows as recent again once it is no longer a set');
  checks.push('B: [이 연결 저장] asks a name (default 원본 → 볼트), saves, renames and removes through the server; a set hides its recent twin');}

 // ---- 세트 누르기: 두 폴더를 채우고 바로 연다. 폴더 없는 세트는 열지 않고 알려 주며 목록에 남는다. 한도 초과는 문장으로.
 {let opens=0,previews=0;const t=setup({open:()=>{opens++;return opened(opens);},preview:()=>{previews++;return pv();}});
  const srv=pairServer({sets:[set('s1','활동',S,T),set('s2','옛 세트',S2,T2,true)],recent:[{source:S,target:T,missing:false},{source:'/Users/teacher/다른',target:'/Users/teacher/Notes/다른',missing:false}]});
  t.window.OmniForgeWorkspaceTools.api=srv.api;await tick();const {g}=t;
  deep(chips(t).map(c=>[c.name,c.missing,c.tags]),[['활동',false,[]],['옛 세트',true,['폴더 없음']]]);
  deep(recentButtons(t),['다른 → 다른'],'the recent twin of a set is hidden; the other recent pair shows');
  assert.equal(t.text('of-vault-source-path'),S,'the first recent pair is filled in on load');assert.equal(t.text('of-vault-target-path'),T);assert.equal(opens,0,'but not opened');
  assert.match(t.text('of-vault-step-1-state'),/지난번에 쓴 폴더를 채워 두었어요\. 그대로 하려면 \[이 폴더로 미리보기\]를 누르세요/);assert.equal(previews,0,'nothing is read on load');assert.equal(g('of-vault-open-preview').dataset.vaultNext,'true','the one glowing button');assert.equal(g('of-vault-step-1-summary').textContent,'2 / 2 고름');
  const use=g('of-vault-pair-sets').children.find(e=>e.dataset.id==='s2').children[0];use.click();await tick();
  assert.equal(opens,0,'a set whose folder is gone does not open');assert.match(t.text('of-vault-step-1-state'),/‘옛 세트’의 폴더를 찾을 수 없어요.*목록에는 그대로 남겨 두었으니/);
  deep(chips(t).map(c=>c.name),['활동','옛 세트'],'it stays listed');
  g('of-vault-pair-sets').children.find(e=>e.dataset.id==='s1').children[0].click();await tick();
  assert.equal(opens,1,'a set with folders opens at once');assert.equal(previews,1,'and goes on to the preview');assert.equal(g('of-vault-step-3').dataset.state,'now');deep(srv.calls.at(-1),{action:'vault/recent-pairs-add',payload:{source:S,target:T}});
  // 최근 짝 누르기 → 다른 폴더로 채우고 연다(열린 설정은 비워졌다가 새로 열린다).
  g('of-vault-recent-pairs').children.find(e=>e.tagName==='BUTTON').click();await tick();
  assert.equal(opens,2);assert.equal(previews,2);assert.equal(t.text('of-vault-source-path'),'/Users/teacher/다른');assert.equal(t.text('of-vault-target-path'),'/Users/teacher/Notes/다른');
  // 한도: 서버 거절은 ①의 상태 줄에 문장으로
  srv.state.sets=Array.from({length:20},(_,i)=>set('m'+i,'세트 '+i,'/a'+i,'/b'));
  g('of-vault-pair-save').click();t.dialog().body.all().find(e=>e.id==='of-vault-pair-go').click();await tick();
  assert.match(t.text('of-vault-step-1-state'),/자주 쓰는 폴더 연결은 20개까지 저장할 수 있어요/);
  checks.push('C1·C2: the recent pair is filled in on load without opening; a set or recent pair opens and previews at once; a gone set is refused in words and kept; the server limit reads as a sentence');}

 // ---- 진행 중·멈춘 작업이 있으면 지난번 짝 채우기는 하지 않는다(그쪽이 우선).
 {const last={state:'stopped',live:false,source_root:S2,target_root:T2,selected:['a.pdf'],new_versions:[],published:1,remaining:1,updated_at:'x'};
  const t=setup({open:()=>opened(1),recent:()=>({last_job:last})});const srv=pairServer({recent:[{source:S,target:T,missing:false}]});t.window.OmniForgeWorkspaceTools.api=srv.api;await tick();
  assert.equal(t.text('of-vault-source-path'),'아직 고르지 않았어요','a stopped job keeps its [이어하기] card and the folders stay empty');assert.equal(t.g('of-vault-last').hidden,false);
  const m=setup({open:()=>opened(1)});const srv2=pairServer({recent:[{source:S,target:T,missing:true}]});m.window.OmniForgeWorkspaceTools.api=srv2.api;await tick();
  assert.equal(m.text('of-vault-source-path'),'아직 고르지 않았어요','a gone recent pair is not filled in');
  const f=setup({open:()=>opened(1)});f.window.OmniForgeWorkspaceTools.api=async()=>{throw Error('HTTP_500');};await tick();
  assert.equal(f.g('of-vault-pair-hint').hidden,false);assert.match(f.text('of-vault-pair-sets'),/아직 저장한 연결이 없어요/);f.picks.push(S,T);f.g('of-vault-pick-source').click();await tick();f.g('of-vault-pick-target').click();await tick();
  assert.equal(f.g('of-vault-step-2').dataset.state,'now','a failed list read or record never blocks choosing and opening');
  checks.push('C2: a stopped/running record wins over the prefill; a gone recent pair is skipped; list errors never block the tab');}

 // ---- 두 폴더를 고르면: 열기 뒤 ③ 미리보기를 이어서 만든다. 열기가 실패하면 미리보기는 부르지 않는다. 확인 필요 폴더 안내는 ③에 그대로.
 {let previews=0,status=0;const t=setup({open:()=>opened(1),preview:()=>{previews++;return {id:'pv1',state:'running',done:0,total:6};},'preview-status':b=>({id:b.preview_id,state:++status<2?'running':'ready',done:6,total:6,result:result(['동아리'])})});
  const srv=pairServer({});t.window.OmniForgeWorkspaceTools.api=srv.api;await tick();const {g,calls}=t;
  t.picks.push(S,T);g('of-vault-pick-source').click();await tick();g('of-vault-pick-target').click();await tick();
  await tick(40);assert.equal(g('of-vault-open-preview').disabled,false);
  deep(calls.map(c=>c.action).slice(0,2),['open','preview'],'open then preview in one go');assert.equal(previews,1);assert.ok(!calls.some(c=>c.action==='save'||c.action==='start'),'a folder that needs review is never accepted or saved on its own');
  assert.equal(g('of-vault-step-3').dataset.state,'now');assert.match(t.text('of-vault-warnings'),/폴더 연결을 먼저 확인해야 하는 문서가 있어요 · 동아리/,'the review-needed sentence sends the user to step 2');
  g('of-vault-open-preview').click();await tick(40);assert.equal(previews,2,'[다시 읽고 미리보기] reads again on request');
  const s=setup({open:()=>err('VAULT_SYNC_SOURCE_INVALID')});const srv2=pairServer({sets:[set('s1','활동',S,T)]});s.window.OmniForgeWorkspaceTools.api=srv2.api;await tick();
  s.picks.push(S,T);s.g('of-vault-pick-source').click();await tick();s.g('of-vault-pick-target').click();await tick();
  deep(s.calls.map(c=>c.action),['open'],'a failed open makes no preview');assert.match(s.text('of-vault-step-1-state'),/원본 폴더를 열 수 없어요/);
  deep(srv2.calls.map(c=>c.action),['vault/pairs','vault/pairs'],'a folder error re-reads the lists so 폴더 없음 marks follow the server');
  checks.push('C3: choosing two folders opens then previews; a review-needed folder is left for the user (hint in ③); a failed open stops there and refreshes the lists');}

 console.log(JSON.stringify({passed:checks.length,checks,scope:'actual vault_sync.js with synthetic DOM/API; no browser or server'}));
})().catch(e=>{console.error(e);process.exit(1);});
