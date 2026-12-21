// 빌드 122 (2026-12-04): 접근이 막힌 폴더는 되돌리는 순서를 창으로 보이고, 느린 앱 상태 확인은 '바빠요'라고 말한다.
// vault_sync_ui.cjs의 합성 DOM·API 틀을 빌려 쓴다. 서버·브라우저·파일 없음.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const source=fs.readFileSync(__dirname+'/vault_sync_ui.cjs','utf8');
const harness=new Function('require','__dirname','process',source.slice(0,source.indexOf('(async()=>'))+';return {setup,tick,opened,S,T,err,result};')(require,__dirname,process);
const {setup,tick,opened,S,T,err,result}=harness;
const base=path.resolve(process.argv[2]||path.join(__dirname,'../src/omniforge/web_static'));
const read=name=>fs.readFileSync(path.join(base,name),'utf8');
(async()=>{
 const checks=[];
 // ---- ① 끌어다 놓기: 놓자마자 확인 중이라고 말하고, 막힌 폴더는 넣지 않는다.
 {let deny=true;const t=setup({open:()=>deny?err('VAULT_SYNC_SOURCE_ACCESS_DENIED'):opened(1),preview:()=>({id:'pv1',state:'running',done:0,total:6}),'preview-status':b=>({id:b.preview_id,state:'ready',done:6,total:6,result:result()})});
  const asked=[];t.window.OmniForgeUxShell={folderAccess:code=>{asked.push(code);return true;}};
  let release;t.window.OmniForgeWorkspaceTools.api=async(action,payload)=>{assert.equal(action,'folders/validate');await new Promise(r=>{release=r;});if(/막힌/.test(payload.path))throw Object.assign(Error('WORKSPACE_FOLDER_ACCESS_DENIED'),{code:'WORKSPACE_FOLDER_ACCESS_DENIED'});return {path:payload.path};};
  const api=t.window.OmniForgeVaultSync,drop=api.drop;t.doc.elementFromPoint=()=>null;
  assert.equal(drop.folder('/Users/teacher/Desktop/막힌',{x:1,y:1}),true);
  assert.match(t.text('of-vault-step-1-state'),/‘막힌’ 폴더를 확인하는 중이에요/,'the drop is acknowledged at once');
  release();await tick();
  assert.equal(api.state().source,'','a folder the app cannot read is not put in the field');assert.match(t.text('of-vault-step-1-state'),/일반 오류 문장: WORKSPACE_FOLDER_ACCESS_DENIED/,'the tab-wide readable() (which opens the window) words it');
  checks.push('a dropped folder is acknowledged at once; a folder closed to the app is not used');
  // 같은 폴더를 다시 놓으면 '확인하는 중'으로 남지 않는다.
  assert.equal(drop.folder(S,{x:1,y:1}),true);release();await tick();assert.equal(api.state().source,S);
  assert.equal(drop.folder(S,'source'),true);release();await tick();assert.match(t.text('of-vault-step-1-state'),/이미 그 칸에 들어 있는 폴더예요/);
  // 폴더를 여는 단계에서 막혔으면: 문장 + 창(어느 칸인지 코드로 넘긴다).
  assert.equal(drop.folder(T,'target'),true);release();await tick(30);
  assert.match(t.text('of-vault-step-1-state'),/원본 폴더를 읽을 수 없어요\. macOS에서 이 폴더 접근이 꺼져 있을 수 있어요/);assert.deepEqual(asked,['VAULT_SYNC_SOURCE_ACCESS_DENIED'],'the window is asked for once, with the field');
  assert.equal(t.calls.some(c=>c.action==='preview'||c.action==='start'),false,'nothing is previewed or saved from a folder that could not be read');
  checks.push('a chosen folder that cannot be read says which field it is and asks for the how-to-allow window; nothing is previewed');}
 // ---- 창과 [시스템 설정 열기]: 화면은 동작 이름만 보내고, 여는 곳은 앱이 정해 둔 한 곳이다.
 {const shell=read('ux_shell.js'),swift=fs.readFileSync(path.join(__dirname,'../native/OmniForge.swift'),'utf8'),ws=read('workspace.js');
  const fn=shell.slice(shell.indexOf('function folderAccess('),shell.indexOf('function stepFix('));
  assert.match(fn,/bridge\.postMessage\(\{action:'openFolderPrivacy'\}\)/);assert.doesNotMatch(fn,/systempreferences|https?:|url:|path:/,'the page sends no address or path');
  assert.match(fn,/typeof bridge\?\.postMessage === 'function'/,'no button without the app');assert.match(fn,/!overlay\.hidden/,'an open window is not replaced');assert.match(fn,/doc\.querySelector\('dialog\[open\]'\)/,'nor is it opened under the folder picker');
  assert.match(shell,/if \(ACCESS_DENIED\.test\(code\)\) folderAccess\(code\);/,'every tab’s readable() reaches it through seen()');
  assert.match(shell,/WORKSPACE_FOLDER_ACCESS_DENIED\|VAULT_SYNC_\(\?:SOURCE\|TARGET\|PRACTICE\)_ACCESS_DENIED/);
  assert.match(ws,/WORKSPACE_FOLDER_ACCESS_DENIED:'이 폴더를 읽을 수 없어요/);
  const native=swift.slice(swift.indexOf('"openFolderPrivacy"'),swift.indexOf('guard body["action"] as? String == "chooseFolder"'));
  assert.match(native,/isMainFrame/);assert.match(native,/host == "127\.0\.0\.1"/);assert.match(native,/port == 18885/);
  assert.match(native,/URL\(string:"x-apple\.systempreferences:com\.apple\.preference\.security\?Privacy_FilesAndFolders"\)/,'one fixed pane');
  assert.doesNotMatch(native,/body\["(url|path|pane)"\]/,'nothing from the page chooses what opens');assert.doesNotMatch(swift,/tccutil/,'the app does not reset permissions');
  checks.push('the window posts only the action name; the app opens one fixed System Settings pane after the same origin checks as quit');
  // 느린 상태 확인: 신원 확인은 그대로, 기다리는 시간만 길고 이유를 말한다.
  const finish=swift.slice(swift.indexOf('func finishFolderDrop('),swift.indexOf('func performFolderDrop('));
  assert.match(finish,/timeoutInterval = 6/);assert.match(finish,/rejectFolderDrop\("DROP_SLOW"\)/);assert.match(finish,/self\.validStatusIdentity\(payload,config:c,backend:p\) else \{ self\.rejectFolderDrop\("DROP_UNAVAILABLE"\)/,'the identity check still refuses');
  for(const text of [shell,ws])assert.match(text,/DROP_SLOW:'앱 상태를 제때 확인하지 못해 폴더를 받지 못했어요\. 잠깐 뒤 다시 끌어놓아 주세요\.'/);
  checks.push('a slow status answer is reported as busy, in every tab; the identity check is unchanged');}
 // ---- 폴더를 읽는 동안의 [그만두기]: 읽기에 이름을 붙여 보내고, 그 이름으로 멈춘다. 멈춘 뒤 미리보기는 만들지 않는다.
 {let finish,refuse;const t=setup({open:()=>new Promise((res,rej)=>{finish=()=>res(opened(1));refuse=()=>res(err('VAULT_SYNC_OPEN_CANCELLED'));}),'open-cancel':b=>({request_id:b.request_id,stopping:true}),
   preview:()=>({id:'pv1',state:'running',done:0,total:6}),'preview-status':b=>({id:b.preview_id,state:'ready',done:6,total:6,result:result()})});
  t.window.crypto=require('node:crypto').webcrypto;const g=t.g,stop=g('of-vault-open-stop');
  assert.equal(stop.hidden,true,'no stop button while nothing is read');
  t.picks.push(S,T);g('of-vault-pick-source').click();await tick();g('of-vault-pick-target').click();await tick();
  const open=t.calls.find(c=>c.action==='open');assert.match(open.body.request_id,/^[a-f0-9]{32}$/);assert.deepEqual(Object.keys(open.body).sort(),['request_id','source_root','target_root']);
  assert.equal(stop.hidden,false,'[그만두기] shows while the folders are read');assert.equal(stop.disabled,false);
  stop.click();await tick();assert.deepEqual(t.calls.filter(c=>c.action==='open-cancel').map(c=>c.body),[{request_id:open.body.request_id}]);
  assert.equal(stop.disabled,true);assert.match(t.text('of-vault-step-1-state'),/그만두는 중이에요/);stop.click();await tick();assert.equal(t.calls.filter(c=>c.action==='open-cancel').length,1,'asked once');
  refuse();await tick(30);
  assert.match(t.text('of-vault-step-1-state'),/폴더 읽기를 그만뒀어요\. 파일은 바뀌지 않았어요/);assert.equal(stop.hidden,true);assert.equal(t.calls.some(c=>c.action==='preview'),false,'no preview after a stopped read');
  assert.equal(g('of-vault-open-preview').disabled,false,'the read can be started again');
  // 그만두기를 눌렀는데 그사이 읽기가 끝난 경우: 읽은 것은 두되 미리보기는 잇지 않는다.
  g('of-vault-open-preview').click();await tick();g('of-vault-open-stop').click();await tick();finish();await tick(30);
  assert.match(t.text('of-vault-step-1-state'),/폴더 읽기를 그만뒀어요/);assert.equal(t.calls.some(c=>c.action==='preview'),false);assert.ok(!t.window.OmniForgeVaultSync.state().opened,'what was read after the stop is not used by any caller (openPair itself drops it)');
  // 다시 누르면 평소대로 읽고 미리보기까지 간다.
  g('of-vault-open-preview').click();await tick();finish();await tick(30);assert.equal(t.calls.filter(c=>c.action==='preview').length,1);
  checks.push('reading the folders can be stopped by its own request id; a stopped read, or one that finished after the stop was asked, makes no preview');}
 console.log(JSON.stringify({passed:checks.length,checks,scope:'synthetic DOM/API for the vault tab; source wiring for the window and the native handler. The window itself is checked in a browser by hand.'}));
})().catch(e=>{console.error(e);process.exit(1);});
