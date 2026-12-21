/* Screen-wide helpers (ux_shell.js, 2026-10-21): text size, shortcuts, first-use guide, error fix buttons, drop.
 * Pure model plus wiring checks (scripts served and loaded, readable() reporters, native drop for every tab).
 * Layout in three sizes × two themes, the guide, real key presses, fix buttons and drops are checked in headless
 * Chromium by fixtures/render_ux_shell_ui.cjs. No server, files or network. */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=path.resolve(process.argv[2]||path.join(__dirname,'../src/omniforge/web_static'));
const read=name=>fs.readFileSync(path.join(base,name),'utf8');
const checks=[];const ok=(name,fn)=>{fn();checks.push(name);};
const M=require(path.join(base,'ux_shell.js')).model;

ok('text size: three steps, unknown values fall back to normal (zoom 1 keeps today\'s layout)',()=>{
 assert.deepEqual(Object.keys(M.SIZES),['small','normal','large']);assert.equal(M.SIZES.normal.zoom,1);assert.ok(M.SIZES.small.zoom<1&&M.SIZES.large.zoom>1);
 for(const v of ['small','normal','large'])assert.equal(M.sizeOf(v),v);for(const v of [undefined,null,'','huge','__proto__','toString'])assert.equal(M.sizeOf(v),'normal');
});
ok('⌘Enter presses only buttons that are safe to repeat; hard-to-undo labels never',()=>{
 const safe=['폴더 고르기','▱ 폴더 고르기','변경 미리보기','마스킹 결과 확인','찾기','다른 폴더 고르기','다음: 변환할 문서 확인','다음: 변환하기 (3개)','다음: 요청 정하기 (2개)','다음: 보낼 내용 확인','다음: 적용하기 (12곳 선택)','선택 문서 변환하기 (3개)','가림 내용 확인','가림 적용해 보낼 내용 보기','적용할 변경 후보 확인','관련 노트 후보 보기','관련 노트 후보 다시 찾기','미리보기 다시 만들기','결과 폴더 열기','폴더 분석'];
 const risky=['선택한 항목 원본에 적용하기','선택한 항목 사본으로 저장하기','원본에 적용하기 (3곳)','사본으로 저장하기 (3곳)','사본 만들기 (2개 링크)','원본에 적용하기 (2개 링크)','확인한 변경을 사본에 적용','확인한 내용 보내기','답변을 새 노트로 저장','변경 전으로 되돌리기','실패 문서 재시도 (2개)','이어서 변환','진행 저장·멈추기','중단하기','선택 문서 원본 대체','다음: 원본 대체','미리보기 취소','이어서 저장','이어서 확인','','   ','알 수 없는 버튼'];
 for(const label of safe)assert.equal(M.shortcutSafe(label),true,label);
 for(const label of risky)assert.equal(M.shortcutSafe(label),false,label);
 assert.equal(M.shortcutSafe('폴더 고르기',true),false,'data-shortcut=never wins');
 assert.equal(M.buttonLabel('  선택 문서  변환하기 (3개) '),'선택 문서 변환하기');
});
ok('keys: ⌘Enter / ⌘Z / Esc, text fields keep ⌘Z, IME composition and open dialogs win',()=>{
 const k=(key,o={})=>({key,metaKey:true,...o});
 assert.equal(M.shortcutAction(k('Enter')),'primary');assert.equal(M.shortcutAction(k('Enter',{metaKey:false,ctrlKey:true})),'primary');
 assert.equal(M.shortcutAction(k('Enter'),{open:true}),'blocked','no page button behind a dialog');
 assert.equal(M.shortcutAction(k('Enter',{shiftKey:true})),null);assert.equal(M.shortcutAction(k('Enter',{altKey:true})),null);assert.equal(M.shortcutAction({key:'Enter'}),null,'plain Enter untouched');
 assert.equal(M.shortcutAction(k('z')),'undo');assert.equal(M.shortcutAction(k('Z')),'undo');
 assert.equal(M.shortcutAction(k('z'),{typing:true}),null,'text undo first while typing');assert.equal(M.shortcutAction(k('z',{shiftKey:true})),null,'⌘⇧Z (redo) untouched');assert.equal(M.shortcutAction(k('z'),{open:true}),null);
 assert.equal(M.shortcutAction({key:'Escape'},{open:true}),'close');assert.equal(M.shortcutAction({key:'Escape'}),null);
 for(const e of [k('Enter',{isComposing:true}),k('z',{keyCode:229}),{key:'Escape',isComposing:true}])assert.equal(M.shortcutAction(e,{open:true}),null,'IME composition');
 assert.equal(M.shortcutAction(null),null);assert.equal(M.SHORTCUTS.length,3);
});
ok('first-use guide: every tab has three short cards in step order; shown once, hidden for good, off for automation',()=>{
 for(const tab of Object.keys(M.TABS)){const cards=M.guideFor(tab);assert.equal(cards.length,3,tab);assert.deepEqual(cards.map(c=>c.step),[1,2,3]);for(const c of cards){assert.ok(c.title.length<=12,c.title);assert.ok(c.text.length<=80,tab+': '+c.text.length);}}
 assert.deepEqual(M.guideFor('nope'),[]);
 assert.equal(M.guideAuto('mask'),true);assert.equal(M.guideAuto('mask',{shown:['mask']}),false);assert.equal(M.guideAuto('mask',{hidden:['mask']}),false);assert.equal(M.guideAuto('nope'),false);assert.equal(M.guideAuto('md'),false,'4단위: key md has no guide of its own (it opens ②)');
 assert.equal(M.guideAuto('mask',{automated:true}),false);assert.equal(M.guideAuto('mask',{automated:true,forced:true}),true);assert.equal(M.guideAuto('mask',{hidden:['mask'],forced:true}),false);
 assert.match(M.guideFor('mask')[2].text,/확인 체크/);assert.deepEqual(M.guideFor('md'),[]);assert.deepEqual(M.guideFor('ai'),[],'the AI tab was removed (2026-11-25)');
});
ok('error table: main codes map to one of four actions; unknown or malformed codes get none',()=>{
 const want={MD_BATCH_SOURCE_CHANGED:'preview',MD_BATCH_PREVIEW_STALE:'preview',WORKSPACE_DOCUMENT_CHANGED:'preview',NOTE_OPERATIONS_SOURCE_CHANGED:'preview',
  INVALID_DIRECTORY_PATH:'folder',INPUT_DIRECTORY_NOT_FOUND:'folder',WORKSPACE_ROOT_MISSING:'folder',

  RECOVERY_REQUIRED:'recovery',RECOVERY_ROLLBACK_PENDING:'recovery',NOTE_OPERATIONS_RECOVERY_REQUIRED:'recovery'};
 for(const [code,action] of Object.entries(want))assert.equal(M.fixFor(code),action,code);
 for(const code of ['','x','MD_BATCH_CANCELLED','WORKER_ALREADY_ACTIVE','AI_DOCUMENT_ALREADY_SAVED','md_batch_source_changed','MD BATCH','A'.repeat(130),null,undefined,{}])assert.equal(M.fixFor(code),null,String(code));
 assert.deepEqual(Object.keys(M.ACTIONS).sort(),['dependency','folder','preview','recovery']);assert.deepEqual([...new Set(M.FIXES.map(f=>f.action))].sort(),['dependency','folder','preview','recovery']);
 // The structure tab's attachment base that no longer holds the chosen folder gets its own fix, not a folder picker.
 assert.equal(M.fixFor('NOTE_OPERATIONS_DEPENDENCY_ROOT_NOT_ANCESTOR'),'dependency');assert.equal(M.ACTIONS.dependency.label,'첨부 기준 폴더를 이 폴더로 맞추기');
 assert.deepEqual(Object.values(M.ACTIONS).map(a=>a.label),['미리보기 다시 만들기','폴더 다시 고르기','되돌리기 기록 열기','첨부 기준 폴더를 이 폴더로 맞추기']);
});
ok('drop text: whole local paths only; a file asks before its folder is used',()=>{
 assert.equal(M.dropPath('file:///Users/%EA%B5%90%EC%82%AC/%EC%88%98%EC%97%85%20%EC%9E%90%EB%A3%8C/'),'/Users/교사/수업 자료');
 assert.equal(M.dropPath('# comment\nfile://localhost/Users/a/b'),'/Users/a/b');assert.equal(M.dropPath('  /Users/a/b/  '),'/Users/a/b');assert.equal(M.dropPath('/'),'/');
 for(const bad of ['','https://example.com/x','file://server/share/x','relative/x','~/x','/a\0b','file:///%zz'])assert.equal(M.dropPath(bad),null,bad);
 assert.equal(M.parentOf('/Users/a/계획.md'),'/Users/a');assert.equal(M.parentOf('/x'),'/');assert.equal(M.nameOf('/Users/a/수업 자료'),'수업 자료');
 const q=M.fileQuestion('계획.md','/Users/a/수업 자료');assert.match(q.line,/‘계획\.md’은\(는\) 폴더가 아니라 파일이에요/);assert.match(q.ask,/‘수업 자료’를 이 탭의 ① 폴더로 쓸까요/);assert.match(M.fileQuestion('계획.md','/Users/a/수업 자료','source').ask,/‘수업 자료’를 원본 폴더 칸에 넣을까요/);assert.match(M.fileQuestion('계획.md','/Users/a/수업 자료','target').ask,/볼트 폴더 칸에 넣을까요/);assert.match(M.fileQuestion('계획.md','/Users/a/수업 자료','none').ask,/이 탭의 ① 폴더로 쓸까요/);assert.equal(q.yes,'이 폴더 쓰기');
});
ok('wiring: served, loaded after the tabs, readable() reporters, step_common drop entry, no new colour values',()=>{
 const html=read('workspace.html'),web=fs.readFileSync(path.join(base,'../web.py'),'utf8');
 assert.ok(html.indexOf('/ux_shell.js')>html.indexOf('/convert_steps.js')&&html.indexOf('/ux_shell.js')>html.indexOf('/ui_product.js'),'loaded after the tabs and the 더보기 menu it wraps');
 assert.ok(html.indexOf('/ux_shell.css')>html.indexOf('/ui_product.css')&&html.indexOf('/ux_shell.css')>html.indexOf('/flow_steps.css'));
 assert.ok(web.includes('"/ux_shell.js"')&&web.includes('"/ux_shell.css"'),'served by the local server');
 assert.ok(read('workspace.js').includes('function readable(error){return globalThis.OmniForgeUxShell?.seen?.(error,readableText(error))??readableText(error);}'));
 assert.ok(read('note_operations.js').includes('const readable=e=>{const text=readableText(e);return globalThis.OmniForgeUxShell?.seen?.(e,text)??text;}'));
 const common=read('step_common.js');assert.match(common,/async function chooseFolder\(tab, path\)[\s\S]*?folders\/validate/,'drops go through the server folder check');assert.ok(common.includes('chooseFolder, canChoose'));
 const css=read('ux_shell.css');assert.doesNotMatch(css,/#[0-9a-f]{3,8}\b|rgba?\(|hsla?\(|light-dark\(/i,'colours only from --of-* tokens');
 const swift=fs.readFileSync(path.join(base,'../../../native/OmniForge.swift'),'utf8');
 assert.ok(swift.includes('["convert","md","mask","ai","links","vault"].contains(tab)'),'native drop reaches the structure tab and the vault tab');
 assert.ok(swift.includes('window.omniforgeNativeFolderDropped?.(path,file,point)===true'),'a dropped file hands over its folder and name');
 assert.ok(swift.includes('"from_file":context.file != nil'),'diagnostics record only that it was a file, not its name');
 const shell=read('ux_shell.js');assert.doesNotMatch(shell,/\.click\(\)[^;]*apply|requestApply|requestDirectApply|\/send|\/apply/,'no direct write calls');
});
console.log(JSON.stringify({passed:checks.length,checks,scope:'ux_shell.js model and wiring; browser behaviour in fixtures/render_ux_shell_ui.cjs'},null,1));
