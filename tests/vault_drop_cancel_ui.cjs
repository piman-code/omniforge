// ① 문서를 노트로 바꾸기 — 빌드 121 (2026-12-03): 폴더 끌어다 놓기, 미리보기 [그만두기], 다시 만든 미리보기의 체크 유지, 접힌 ①의 [이 연결 저장].
// vault_sync_ui.cjs의 합성 DOM·API 틀을 빌려 쓴다. 서버·브라우저·파일 없음.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const source=fs.readFileSync(__dirname+'/vault_sync_ui.cjs','utf8');
const harness=new Function('require','__dirname','process',source.slice(0,source.indexOf('(async()=>'))+';return {setup,tick,opened,S,T,err,result};')(require,__dirname,process);
const {setup,tick,opened,S,T,err,result}=harness;
const base=path.resolve(process.argv[2]||path.join(__dirname,'../src/omniforge/web_static'));
// 화면 하나: 미리보기는 states가 내는 순서대로 답한다. validate는 폴더 검사, vault/*는 관심 밖.
function screen(extra={}){
 let pv=0;const live={cancelled:new Set(),ready:true};
 const t=setup({open:()=>opened(1),save:b=>({pair_id:'p',settings_version:b.expected_version+1}),
  preview:()=>({id:'pv'+(++pv),state:'running',done:0,total:6}),
  'preview-status':b=>live.cancelled.has(b.preview_id)?{id:b.preview_id,state:'cancelled',done:1,total:6,error:null}:live.ready?{id:b.preview_id,state:'ready',done:6,total:6,result:result()}:{id:b.preview_id,state:'running',done:1,total:6},
  'preview-cancel':b=>{live.cancelled.add(b.preview_id);return {id:b.preview_id,state:'running',done:1,total:6};},...extra});
 const validated=[];
 t.window.OmniForgeWorkspaceTools.api=async(action,payload)=>{if(action==='folders/validate'){validated.push(payload.path);if(/없는/.test(payload.path))throw Object.assign(Error('FOLDER_INVALID'),{code:'FOLDER_INVALID'});return {path:payload.path};}throw Error(action);};
 // 합성 DOM에 없는 두 가지: 포함 관계와 좌표로 요소 찾기(시험이 정한 요소를 돌려준다).
 Object.getPrototypeOf(t.g('of-vault-panel')).contains=function(o){for(let e=o;e;e=e.parentElement)if(e===this)return true;return false;};
 let under=null;t.doc.elementFromPoint=()=>under;
 return {...t,live,validated,api:t.window.OmniForgeVaultSync,state:()=>t.window.OmniForgeVaultSync.state(),over:id=>{under=id?t.g(id):null;},acts:()=>t.calls.map(c=>c.action)};
}
(async()=>{
 const checks=[];
 // ---- 끌어다 놓기
 {const s=screen(),{g,api}=s,drop=api.drop;
  assert.equal(drop.allowed(),true);assert.equal(typeof drop.epoch(),'number');
  // 볼트 칸 위에 놓으면 볼트 칸에 들어간다(원본이 비어 있어도).
  s.over('of-vault-target-path');assert.equal(drop.folder(T,{x:10,y:10}),true);await tick();
  assert.equal(s.state().target,T);assert.equal(s.state().source,'');assert.deepEqual(s.validated,[T],'the dropped path goes through the server folder check');assert.deepEqual(s.acts(),[],'one folder alone reads nothing');
  // 칸 밖에 놓으면 빈 칸부터: 원본이 채워지고, 두 칸이 차면 고른 것과 같이 열기 → 미리보기가 이어진다.
  s.over(null);assert.equal(drop.folder(S,{x:500,y:500}),true);await tick(30);
  assert.equal(s.state().source,S);assert.deepEqual(s.acts().slice(0,2),['open','preview'],'both folders filled by a drop: open, then preview, nothing written');
  assert.ok(s.state().preview?.result,'the preview is ready');assert.equal(s.calls.some(c=>c.action==='start'),false,'a drop never starts a save');
  checks.push('a folder dropped on a field goes into that field; dropped elsewhere it fills the empty field first; two filled fields open and preview as a pick does');
  // 둘 다 차 있고 칸 밖: 바꾸지 않고 안내한다.
  const n=s.calls.length,epoch=drop.epoch();assert.equal(drop.folder('/Users/teacher/Documents/다른',{x:500,y:500}),true);await tick();
  assert.equal(s.state().source,S);assert.equal(s.state().target,T);assert.equal(drop.epoch(),epoch);assert.equal(s.calls.length,n);assert.match(s.text('of-vault-step-1-state'),/두 칸이 모두 차 있어요/);assert.equal(g('of-vault-step-1-body').hidden,false,'the two fields are shown so the user can aim');
  // 원본 칸 위에 놓으면 원본만 바뀌고 다시 읽는다.
  s.over('of-vault-source-row');assert.equal(drop.folder('/Users/teacher/Documents/다른',{x:10,y:10}),true);await tick(30);
  assert.equal(s.state().source,'/Users/teacher/Documents/다른');assert.equal(s.state().target,T);assert.deepEqual(s.acts().slice(n,n+2),['open','preview']);
  checks.push('with both fields filled a drop outside them changes nothing and says where to drop; a drop on a field replaces only that field');
  // 서버가 폴더가 아니라고 하면 넣지 않는다. 경로 꼴이 아니면 받지 않는다.
  s.over('of-vault-target-row');const before=s.state().target;assert.equal(drop.folder('/Users/teacher/없는',{x:10,y:10}),true);await tick();assert.equal(s.state().target,before);assert.match(s.text('of-vault-step-1-state'),/일반 오류 문장: FOLDER_INVALID/);
  assert.equal(drop.folder('relative/path',{x:10,y:10}),false);assert.equal(drop.folder(null),false);
  checks.push('a path the server refuses is not used; a value that is not an absolute path is not taken');}
 // ---- 끄는 동안: 두 칸 강조, 접힌 ①이 펼쳐지고, 놓는 순간 접혀도 마지막으로 올라가 있던 칸에 들어간다.
 {const s=screen(),{g,api}=s,drop=api.drop;
  s.picks.push(S,T);g('of-vault-pick-source').click();await tick();g('of-vault-pick-target').click();await tick(30);
  assert.equal(g('of-vault-step-1-body').hidden,true,'① is folded once both folders are read');
  s.over('of-vault-target-row');drop.hover(true,{x:10,y:10});
  assert.equal(g('of-vault-step-1-body').hidden,false,'dragging shows the two fields');assert.equal(g('of-vault-source-row').dataset.dropActive,'true');assert.equal(g('of-vault-target-row').dataset.dropOver,'true');assert.equal(g('of-vault-source-row').dataset.dropOver,'false');
  drop.hover(false);assert.equal(g('of-vault-step-1-body').hidden,true);assert.equal(g('of-vault-target-row').dataset.dropActive,'false');
  s.over(null);assert.equal(drop.where({x:10,y:10}),'target','the field last under the pointer is used when the card has folded again');
  s.over('of-vault-target-row');drop.hover(true,{x:10,y:10});drop.hover(false);s.over(null);
  assert.equal(drop.folder('/Users/teacher/Notes/300',{x:10,y:10}),true);await tick(30);assert.equal(s.state().target,'/Users/teacher/Notes/300');assert.equal(s.state().source,S);
  // where가 미리 정한 칸 이름도 그대로 받는다(파일을 놓아 먼저 묻는 경우).
  assert.equal(drop.folder('/Users/teacher/Documents/새원본','source'),true);await tick(30);assert.equal(s.state().source,'/Users/teacher/Documents/새원본');
  checks.push('while dragging the two fields are marked and a folded ① opens; the field under the pointer is remembered for the moment of the drop');}
 // ---- 잠긴 동안에는 받지 않는다. [그만두기]는 서버에 알리고 멈춘 것이 확인된 뒤 풀린다.
 {const s=screen(),{g,api}=s,drop=api.drop;s.live.ready=false;
  s.picks.push(S,T);g('of-vault-pick-source').click();await tick();g('of-vault-pick-target').click();await tick(20);
  assert.equal(s.state().busy,'preview');assert.equal(drop.allowed(),false);assert.equal(drop.folder('/Users/teacher/Documents/다른',{x:1,y:1}),false,'no drop while a preview is being made');
  const stop=g('of-vault-preview-stop');assert.ok(stop,'the progress box has a stop button');assert.equal(stop.textContent,'그만두기');assert.equal(stop.disabled,false);assert.equal(g('of-vault-preview-progress').hidden,false);
  let step=null;s.doc.addEventListener('omniforge:vault-sync-step',e=>{step=e.detail;});
  stop.click();await tick(2);assert.equal(g('of-vault-preview-stop').disabled,true);
  await tick(30);
  assert.deepEqual(s.calls.filter(c=>c.action==='preview-cancel').map(c=>c.body),[{preview_id:'pv1'}],'the server is asked to stop that preview, once');
  assert.equal(s.state().busy,'');assert.equal(s.state().preview,null);assert.match(s.text('of-vault-step-3-state'),/미리보기를 그만뒀어요\. 파일은 바뀌지 않았어요/);
  assert.equal(g('of-vault-preview').disabled,false);assert.equal(g('of-vault-start').disabled,true,'nothing can be saved from a preview that was given up');assert.equal(s.calls.some(c=>c.action==='start'),false);
  assert.equal(drop.allowed(),true);
  // 다시 만들면 새 미리보기가 준비된다.
  s.live.ready=true;g('of-vault-preview').click();await tick(30);assert.ok(s.state().preview?.result);assert.equal(s.state().preview.id,'pv2');
  checks.push('[그만두기] asks the server to stop, waits for the cancelled state, leaves nothing startable, and a new preview can follow');
  // 만드는 중에 미리보기를 버리는 길(다른 연결을 누름 등)은 서버 작업도 그만두게 한다.
  s.live.ready=false;g('of-vault-preview').click();await tick(20);assert.equal(s.state().preview?.state,'running');const id=s.state().preview.id;
  const src=fs.readFileSync(path.join(base,'vault_sync.js'),'utf8');
  assert.match(src,/function invalidatePreview\(message\) \{[\s\S]{0,400}api\('preview-cancel', \{preview_id:S\.preview\.id\}\)/,'a preview thrown away while running is cancelled on the server');
  assert.match(src,/error\?\.code !== 'VAULT_SYNC_PREVIEW_ACTIVE' \|\| tries >= 10/,'the next preview waits briefly for the old one to stop');
  assert.ok(id);s.live.ready=true;await tick(30);assert.ok(s.state().preview?.result,'the polling ends when the preview is ready');checks.push('a running preview that is thrown away is cancelled on the server too');}
 // ---- [그만두기]를 누른 사이 미리보기가 다 만들어졌어도 그만둔 것으로 친다. 상태를 못 읽으면 서버 미리보기를 그만두게 하고, 다음 미리보기는 잠깐 기다렸다 다시 청한다.
 {let n=0,active=0,fail=false;const s=screen({'preview-cancel':b=>({id:b.preview_id,state:'ready',done:6,total:6}),
   preview:()=>active-->0?err('VAULT_SYNC_PREVIEW_ACTIVE'):{id:'pv'+(++n),state:'running',done:0,total:6},
   'preview-status':b=>fail?err('HTTP_500'):s.live.ready?{id:b.preview_id,state:'ready',done:6,total:6,result:result()}:{id:b.preview_id,state:'running',done:1,total:6}}),{g}=s;s.live.ready=false;
  s.picks.push(S,T);g('of-vault-pick-source').click();await tick();g('of-vault-pick-target').click();await tick(20);
  g('of-vault-preview-stop').click();await tick(2);s.live.ready=true;await tick(30);
  assert.equal(s.state().preview,null,'a preview that became ready after [그만두기] is not used');assert.match(s.text('of-vault-step-3-state'),/미리보기를 그만뒀어요/);
  assert.equal(g('of-vault-start').disabled,true);assert.equal(s.state().picks.new.size,0);assert.equal(s.calls.some(c=>c.action==='start'),false);
  // 상태 확인이 실패하면 따라가기를 그만두면서 서버에도 알린다.
  s.live.ready=false;g('of-vault-preview').click();await tick(20);const id=s.state().preview.id;fail=true;await tick(20);
  assert.equal(s.state().preview,null);assert.equal(s.state().busy,'');assert.equal(s.calls.filter(c=>c.action==='preview-cancel').at(-1).body.preview_id,id,'the preview left alone on the server is told to stop');
  // 그 미리보기가 아직 멈추는 중이라 한 번 거절돼도 다시 청해 만들어진다.
  fail=false;s.live.ready=true;active=2;const before=s.calls.filter(c=>c.action==='preview').length;g('of-vault-preview').click();await tick(60);
  assert.equal(s.calls.filter(c=>c.action==='preview').length,before+3,'two refusals, then accepted');assert.ok(s.state().preview?.result);assert.equal(s.text('of-vault-step-3-state'),'');
  checks.push('a preview that finished after [그만두기] is dropped; a lost preview is cancelled on the server and the next one waits for it to stop');}
 // ---- 한 칸만 찼을 때는 어느 칸에 넣었는지 알린다.
 {const s=screen();s.over(null);s.api.drop.folder(S,{x:1,y:1});await tick();
  assert.match(s.text('of-vault-step-1-state'),/‘200-활동’ 폴더를 원본 폴더 칸에 넣었어요/);checks.push('a single dropped folder says which field it went into');}
 // ---- 위쪽 줄: 미리보기 가지에 [그만두기]
 {const shell=fs.readFileSync(path.join(base,'ux_shell.js'),'utf8');
  assert.match(shell,/st\.preview\.stoppable && !st\.preview\.stopping \? \[nowButton\('그만두기', \(\) => vaultApi\(\)\?\.previewCancel\?\.\(\)\)\]/);
  assert.match(shell,/currentTab\(\) === 'vault' \? \{allowed:vaultDrop\(\)\?\.allowed\?\.\(\) === true, tab:'vault'/,'the drop state names the vault tab');
  assert.match(shell,/if \(tab === 'vault'\) return vaultDrop\(\)\?\.folder\?\.\(path, point\) === true;/);
  const swift=fs.readFileSync(path.join(base,'../../../native/OmniForge.swift'),'utf8');
  assert.match(swift,/func validatedDropFolder[\s\S]*?DROP_SYMLINK[\s\S]*?DROP_SCOPE/,'native checks (one folder, no links, inside the allowed root) stay');
  assert.ok(swift.includes('context.point = folderDragPoint(sender)'));
  checks.push('the top line offers [그만두기] for a running preview; the shell and the native app hand a drop on ① to this tab with its position');}
 // ---- 폴더 연결을 저장해 다시 만든 미리보기: 해 둔 체크가 남는다. 저장은 시작하지 않는다.
 {const s=screen(),{g}=s;
  s.picks.push(S,T);g('of-vault-pick-source').click();await tick();g('of-vault-pick-target').click();await tick(30);
  const picks=()=>({new:[...s.state().picks.new].sort(),changed:[...s.state().picks.changed].sort()});
  assert.deepEqual(picks(),{new:['동아리/활동.pdf','수업/계획.pdf'],changed:['수업/평가.hwp']},'defaults');
  s.state().picks.new.delete('동아리/활동.pdf');s.state().picks.changed.delete('수업/평가.hwp');s.state().picks.new.add('수업/계획 사본.pdf');
  g('of-vault-step-2-fix').click();await tick();g('of-vault-save-folders').click();await tick(40);
  assert.equal(s.state().preview?.id,'pv2','the preview was made again');assert.ok(s.state().preview.result);
  assert.deepEqual(picks(),{new:['수업/계획.pdf'],changed:[]},'ticks cleared by the user stay cleared; a duplicate is never carried over as ticked');
  assert.equal(s.calls.some(c=>c.action==='start'),false,'the save still waits for the button');assert.equal(s.dialog(),null);
  checks.push('after a folder-connection save the new preview keeps the ticks the user had set, and starts nothing');}
 // ---- 접힌 ①의 [이 연결 저장]: 아직 저장하지 않은 연결일 때만, ①이 접혀 있을 때만.
 {const s=screen(),{g}=s;const quick=g('of-vault-pair-save-quick');
  assert.ok(quick);assert.equal(quick.hidden,true,'not on the first screen');
  s.picks.push(S,T);g('of-vault-pick-source').click();await tick();assert.equal(quick.hidden,true);g('of-vault-pick-target').click();await tick(30);
  assert.equal(g('of-vault-step-1-body').hidden,true);assert.equal(quick.hidden,false);assert.equal(quick.disabled,false);assert.equal(quick.textContent,'이 연결 저장');
  quick.click();assert.ok(s.dialog(),'the same name window opens');
  g('of-vault-step-1-fix').click();assert.equal(g('of-vault-step-1-body').hidden,false);assert.equal(quick.hidden,true,'the open card shows its own button');assert.equal(g('of-vault-pair-save').hidden,false);
  s.state().pairs={sets:[{id:'s1',name:'활동',source:S,target:T,missing:false}],recent:[]};g('of-vault-step-1-fix').click();
  assert.equal(quick.hidden,true,'a connection already saved is not offered again');assert.equal(g('of-vault-pair-save').hidden,true);
  checks.push('a folded ① offers [이 연결 저장] without unfolding, only for a connection not saved yet');}
 console.log(JSON.stringify({passed:checks.length,checks,scope:'actual vault_sync.js with synthetic DOM/API; source checks for the shell and the native app; no browser, server or Finder drag'}));
})().catch(e=>{console.error(String(e.stack||e).slice(0,3000));process.exit(1);});
