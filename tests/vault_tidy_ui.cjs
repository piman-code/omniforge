// ① 원본→볼트 동기화의 마지막 하위 단계 ⑤ 볼트 정리하기 (보강 C, 2026-11-03; 5-다 파일 단위 거래 문구 2026-11-04). vault_sync_ui.cjs의 합성 DOM·API 틀을 그대로 빌려 쓴다.
// 서버·브라우저·파일 없음. 미리보기 표(옮길 파일·갈 곳·가리키는 노트·고칠 링크)와 제외 표, 적용 막힘 문장을 확인한다.
const fs=require('node:fs'),assert=require('node:assert/strict');
const source=fs.readFileSync(__dirname+'/vault_sync_ui.cjs','utf8');
const harness=new Function('require','__dirname','process',source.slice(0,source.indexOf('(async()=>'))+';return {setup,tick,opened,S,T,err};')(require,__dirname,process);
const {setup,tick,opened,S,T,err}=harness;
// 2026-11-15: 화면은 notes/vault-tidy-start로 작업을 시작하고 상태를 묻는다. 끝난 작업은 지금까지의 미리보기 결과를 result로 담는다.
const job=result=>({job_id:'0123456789abcdef0123456789abcdef',state:'ready',phase:'plan',done:1,total:1,result});
const preview=()=>({preview_id:'0123456789abcdef0123456789abcdef',fingerprint:'fp',kind:'vault_tidy',vault_root:'/Users/teacher/Notes',target_root:T,read_only:true,
 moves:[{path:'200-활동/수업/계획 자료/그림 1.png',destination:'_images/200-활동/수업/계획 자료/그림 1 (1).png',kind:'image',bytes:4,renamed:true,notes:3,links:4},
        {path:'200-활동/수업/자료.pdf',destination:'_attachments/200-활동/수업/자료.pdf',kind:'attachment',bytes:3,renamed:false,notes:1,links:1}],
 move_count:2,link_count:5,note_count:3,renamed_count:1,new_folders:['_attachments/200-활동','_attachments/200-활동/수업'],
 excluded:[{path:'.obsidian/',reason:'dot_folder'},{path:'200-활동/아무도.png',reason:'no_note_links'},{path:'_images/기존.png',reason:'already_in_place'},{path:'200-활동/쪽.pdf',reason:'link_unsupported'}],
 excluded_count:4,excluded_counts:{dot_folder:1,no_note_links:1,already_in_place:1,link_unsupported:1},warnings:[{path:'200-활동/깨진.md',reason:'note_encoding'}],warning_count:1,
 file_count:40,note_total:12,apply_blockers:[],apply_allowed:true});
(async()=>{
 const checks=[];
 const t=setup({open:()=>opened(1)});const {g}=t;const tools=[];
 // ① 자주 쓰는 짝(2026-11-04)의 vault/* 읽기·기록은 이 시험의 관심 밖: 거절하면 화면이 목록 없이 그대로 간다.
 t.window.OmniForgeWorkspaceTools.api=async(action,payload)=>{if(action.startsWith('vault/'))throw Error(action);tools.push({action,payload});if(action==='notes/vault-tidy-start')return job(tools.length===1?preview():{...preview(),moves:[],move_count:0,link_count:0,note_count:0,renamed_count:0,new_folders:[],apply_blockers:['NOTHING_TO_MOVE'],apply_allowed:false});throw Error(action);};
 // 카드가 ① 안 마지막 단계로 있고, 폴더를 열기 전에는 버튼이 꺼져 있다.
 const card=g('of-vault-step-5');assert.ok(card,'step 5 card exists');assert.equal(g('of-vault-step-5-title').textContent,'볼트 정리하기');assert.equal(card.dataset.state,'later');
 assert.equal(g('of-vault-tidy-preview').disabled,true);assert.match(g('of-vault-step-5-content').textContent,/노트가 링크로 가리키는 것만.*_images\(그림\)·_attachments\(그 밖\).*점\(\.\)으로 시작하는 폴더는 건드리지 않아요.*미리보기는 아무것도 바꾸지 않아요/);
 checks.push('⑤ 볼트 정리하기 sits in ① as the last card; the preview button waits for an opened pair');
 t.picks.push(S,T);g('of-vault-pick-source').click();await tick();g('of-vault-pick-target').click();await tick();
 assert.equal(g('of-vault-tidy-preview').disabled,false);assert.equal(g('of-vault-tidy-preview').textContent,'정리 미리보기 만들기');
 g('of-vault-tidy-preview').click();await tick();
 assert.deepEqual(JSON.parse(JSON.stringify(tools[0])),{action:'notes/vault-tidy-start',payload:{target_root:T,scope:'folder'}},'the vault folder chosen in ① is sent with the default scope (that folder only); the server finds the vault root');
 assert.equal(card.dataset.state,'now');assert.equal(g('of-vault-step-5-summary').textContent,'옮길 파일 2개');
 assert.equal(g('of-vault-tidy-summary').textContent,'옮길 파일 2개 · 고칠 링크 5개(노트 3개) · 제외 4개 · 이름이 겹쳐 (1)처럼 바꿔 옮길 파일 1개');
 assert.match(t.text('of-vault-tidy'),/볼트 맨 위 폴더: \/Users\/teacher\/Notes · 새로 만들 폴더: _attachments\/200-활동, _attachments\/200-활동\/수업/);
 const moves=g('of-vault-tidy-moves'),rows=moves.querySelectorAll('tr').map(r=>r.children.map(c=>c.textContent));
 assert.deepEqual(rows,[['옮길 파일','갈 곳','가리키는 노트','고칠 링크'],['200-활동/수업/계획 자료/그림 1.png','_images/200-활동/수업/계획 자료/그림 1 (1).png (이름이 겹쳐 바꿈)','3개','4개'],['200-활동/수업/자료.pdf','_attachments/200-활동/수업/자료.pdf','1개','1개']]);
 checks.push('the preview table lists each file, its destination (a renamed one says so), the notes pointing at it and the links to fix');
 const excluded=g('of-vault-tidy-excluded');assert.equal(excluded.tagName,'DETAILS');assert.match(excluded.querySelector('summary').textContent,/제외한 파일 4개와 이유 보기/);
 const reasons=excluded.querySelectorAll('tr').slice(1).map(r=>r.children.map(c=>c.textContent));
 assert.deepEqual(reasons,[['.obsidian/','점(.) 폴더는 훑지 않아요'],['200-활동/아무도.png','가리키는 노트가 없어요'],['_images/기존.png','이미 _images·_attachments 안에 있어요'],['200-활동/쪽.pdf','고칠 수 없는 링크 표기(참조 정의·HTML·#쪽 번호·모호한 이름·캔버스)로 가리켜요']]);
 assert.match(t.text('of-vault-tidy'),/200-활동\/깨진\.md · 노트를 UTF-8로 읽지 못해 안의 링크를 확인하지 못했어요/);
 assert.equal(g('of-vault-tidy-preview').textContent,'정리 미리보기 다시 만들기');
 checks.push('excluded files are folded away with a plain reason each; unread notes are warned about');
 // 옮길 것이 없으면 그렇게 말한다. 폴더를 바꾸면 정리 미리보기도 사라진다.
 g('of-vault-tidy-preview').click();await tick();
 assert.match(t.text('of-vault-tidy'),/옮길 파일이 없어요\. 볼트는 이미 정리돼 있어요\./);assert.equal(g('of-vault-step-5-summary').textContent,'옮길 파일 0개');
 t.picks.push('/다른/볼트');g('of-vault-pick-target').click();await tick();assert.equal(t.text('of-vault-tidy'),'');assert.equal(card.dataset.state,'later');assert.equal(g('of-vault-tidy-preview').disabled,false,'the new pair is read on its own, so ⑤ is ready for it');assert.equal(g('of-vault-step-5-body').hidden,true,'and ⑤ folds again until asked');
 checks.push('NOTHING_TO_MOVE reads as a sentence; choosing another folder clears the tidy preview');
 // 서버 거절은 사람 말로 ⑤ 상태 줄에.
 {const s=setup({open:()=>opened(1)});s.window.OmniForgeWorkspaceTools.api=async()=>{const e=Error('NOTE_OPERATIONS_SOURCE_SYMLINK');e.code='NOTE_OPERATIONS_SOURCE_SYMLINK';throw e;};
  s.picks.push(S,T);s.g('of-vault-pick-source').click();await tick();s.g('of-vault-pick-target').click();await tick();s.g('of-vault-tidy-preview').click();await tick();
  assert.match(s.text('of-vault-step-5-state'),/바로가기\(심볼릭 링크\)가 있어 정리를 멈췄어요.*파일은 바꾸지 않았어요/);assert.equal(s.text('of-vault-tidy'),'');
  checks.push('a refused preview reads as a sentence in the ⑤ status line and shows no table');}
 // 5-나 적용: 백업 체크(기본 켜짐) + [볼트에 적용] → 확인창 한 번 → notes/vault-tidy-apply → 결과 상자와 되돌리기 안내.
 {const s=setup({open:()=>opened(1)});const calls=[];let fail='';
  s.window.OmniForgeWorkspaceTools.api=async(action,payload)=>{calls.push(JSON.parse(JSON.stringify({action,payload})));if(action==='notes/vault-tidy-start')return job(preview());if(fail){const e=Error(fail);e.code=fail;throw e;}
   return {state:'completed',kind:'vault_tidy',moved_count:2,link_count:5,note_count:3,original_backed_up:payload.create_backup,backup:{path:payload.create_backup?'/Users/teacher/Library/Application Support/OmniForge/노트 백업/20261103-OmniForge-노트대치-0123/original':null,registered:payload.create_backup}};};
  s.picks.push(S,T);s.g('of-vault-pick-source').click();await tick();s.g('of-vault-pick-target').click();await tick();s.g('of-vault-tidy-preview').click();await tick();
  const backup=s.g('of-vault-tidy-backup'),apply=s.g('of-vault-tidy-apply');assert.ok(backup&&apply,'backup choice and apply button after a preview');assert.equal(backup.checked,true,'backup is on by default');
  assert.match(s.text('of-vault-tidy'),/고치기 전 노트를 백업해 두기 \(되돌리기 기록에 남아요\)/);assert.equal(apply.textContent,'볼트에 적용 · 옮기고 링크 고치기');
  assert.match(s.text('of-vault-tidy'),/적용하면 위 표의 파일만 제자리에서 옮기고 그 파일을 가리키는 노트만 고쳐요\. 볼트의 다른 파일은 건드리지 않아요\. 중간에 멈추면 옮긴 것을 그 자리에서 되돌리고/,'the hint says only the listed files move and a stop restores them in place');
  apply.click();assert.match(s.dialog().title,/볼트 정리 적용/);assert.match(s.dialog().body.textContent,/파일 2개를 _images·_attachments로 옮기고 노트 3개의 링크 5개를 고쳐요\. 다른 파일은 건드리지 않아요\. 고치기 전 노트는 백업해 두고, 되돌리기 기록에서 옮긴 파일과 고친 링크를 한 번에 원래대로 돌릴 수 있어요\. 계속할까요\?/);
  assert.match(s.dialog().body.textContent,/Obsidian이 열려 있으면 먼저 닫아 주세요/);
  s.dialog().body.all().find(e=>e.id==='of-vault-tidy-cancel').click();assert.equal(s.dialog(),null);assert.equal(calls.filter(c=>c.action==='notes/vault-tidy-apply').length,0,'cancel sends nothing');
  apply.click();s.dialog().body.all().find(e=>e.id==='of-vault-tidy-go').click();await tick();
  assert.deepEqual(calls.at(-1),{action:'notes/vault-tidy-apply',payload:{preview_id:'0123456789abcdef0123456789abcdef',fingerprint:'fp',confirm_replace:true,create_backup:true}},'one apply with the preview id, its fingerprint, confirm and backup');
  const result=s.g('of-vault-tidy-result');assert.ok(result);assert.match(result.textContent,/볼트를 정리했어요.*옮긴 파일 2개 · 고친 노트 3개 · 고친 링크 5개.*고치기 전 노트 백업: \/Users\/teacher\/Library\/Application Support\/OmniForge\/노트 백업\/20261103-OmniForge-노트대치-0123\/original \(옮긴 파일은 복사하지 않고 그대로 옮겼어요\)/);
  assert.match(result.textContent,/되돌리기: ② 개인정보 가리기 탭 아래 \[되돌리기 기록 새로 확인\]에서 ‘볼트 정리’ 시점을 고르면 옮긴 파일과 고친 링크가 한 번에 원래대로 돌아와요/);
  assert.equal(s.g('of-vault-tidy-apply'),null,'an applied preview cannot be applied twice');assert.equal(s.g('of-vault-step-5-summary').textContent,'정리 완료 · 옮긴 파일 2개');
  checks.push('5-다: backup on by default, one confirmation, one apply call, a receipt with moved files · fixed notes · fixed links · the note backup path, and where to roll back');
  // 백업을 끄면 확인창과 결과가 그렇게 말한다. 서버가 SOURCE_CHANGED로 멈추면 사람 말로 알리고 미리보기를 거둔다.
  s.g('of-vault-tidy-preview').click();await tick();const off=s.g('of-vault-tidy-backup');off.checked=false;off.onchange();s.g('of-vault-tidy-apply').click();
  assert.match(s.dialog().body.textContent,/노트 백업 없이 바꿔요\. 되돌리기 기록에서는 되돌릴 수 없어요/);s.dialog().body.all().find(e=>e.id==='of-vault-tidy-go').click();await tick();
  assert.equal(calls.at(-1).payload.create_backup,false);assert.match(s.g('of-vault-tidy-result').textContent,/노트 백업은 만들지 않았어요.*백업이 없어 되돌리기 기록에서는 되돌릴 수 없어요/);
  s.g('of-vault-tidy-preview').click();await tick();fail='NOTE_OPERATIONS_SOURCE_CHANGED';s.g('of-vault-tidy-apply').click();s.dialog().body.all().find(e=>e.id==='of-vault-tidy-go').click();await tick();
  assert.match(s.text('of-vault-step-5-state'),/정리 미리보기를 만든 뒤 볼트가 바뀌었어요\. 아무것도 옮기지 않았어요\. 정리 미리보기를 다시 만들어 주세요/);assert.equal(s.text('of-vault-tidy'),'','a stale preview is taken off the screen');
  s.g('of-vault-tidy-preview').click();await tick();fail='NOTE_OPERATIONS_OUTPUT_CHANGED';s.g('of-vault-tidy-apply').click();s.dialog().body.all().find(e=>e.id==='of-vault-tidy-go').click();await tick();
  assert.match(s.text('of-vault-step-5-state'),/옮길 자리에 다른 파일이 끼어들어 멈췄어요\. 덮어쓰지 않았고, 옮긴 것은 그 자리에서 되돌렸어요/);assert.equal(s.text('of-vault-tidy'),'','OUTPUT_CHANGED also drops the preview so the apply button cannot repeat it');
  s.g('of-vault-tidy-preview').click();await tick();fail='NOTE_OPERATIONS_RECOVERY_SOURCE_CHANGED';s.g('of-vault-tidy-apply').click();s.dialog().body.all().find(e=>e.id==='of-vault-tidy-go').click();await tick();
  assert.match(s.text('of-vault-step-5-state'),/옮기는 동안 볼트의 파일이 바뀌어 멈췄어요\. 옮긴 것은 그 자리에서 되돌렸어요/);assert.equal(s.text('of-vault-tidy'),'','a stop with in-call restore also drops the preview');
  checks.push('5-다: no-backup wording in the confirmation and result; SOURCE_CHANGED/OUTPUT_CHANGED/RECOVERY_SOURCE_CHANGED read as sentences (restored in place) and drop the preview');
  // 검토 반영: 새 제외 이유와 막힘 이유가 사람 말로 보인다.
  fail='';const blocked={...preview(),excluded:[{path:'200-활동/본문.png',reason:'mentioned_elsewhere'}],excluded_count:1,apply_blockers:['CHANGE_LIMIT','NOTE_BYTES_LIMIT','TREE_FILE_UNSUPPORTED','NOTES_UNREAD','BACKUP_PERMISSIONS_REQUIRED'],apply_allowed:false};
  s.window.OmniForgeWorkspaceTools.api=async()=>job(blocked);s.g('of-vault-tidy-preview').click();await tick();
  assert.match(s.text('of-vault-tidy-excluded'),/200-활동\/본문\.png링크가 아닌 자리에서도 이름이 나와 링크가 끊길 수 있어요/);
  assert.match(s.text('of-vault-tidy'),/옮길 파일과 고칠 노트를 합쳐 2만 개를 넘어 한 번에 적용할 수 없어요\. 볼트 크기는 상관없어요/);assert.match(s.text('of-vault-tidy'),/고칠 노트의 크기를 합치면 512MB를 넘어/);assert.ok(!/1만 개를 넘어|볼트가 512MB를 넘어/.test(s.text('of-vault-tidy')),'the old whole-tree limits are gone');
  assert.match(s.text('of-vault-tidy'),/고칠 노트 가운데 다른 이름으로도 연결된\(하드 링크\) 노트가 있어 적용할 수 없어요/);assert.match(s.text('of-vault-tidy'),/64MB를 넘어 읽지 못한 노트/);assert.match(s.text('of-vault-tidy'),/백업 폴더 권한을 700으로/);assert.equal(s.g('of-vault-tidy-apply'),null,'no apply button while blocked');
  checks.push('mentioned_elsewhere and the per-change blockers (change count, note bytes, hard-linked notes, unread notes, backup permissions) read as sentences and hide the apply button');
  // 복구 목록의 종류 이름표
  const noteOps=fs.readFileSync(__dirname+'/../src/omniforge/web_static/note_operations.js','utf8');assert.ok(noteOps.includes("vault_tidy:'볼트 정리'"),'the restore-point list names this kind');
  checks.push('the restore-point list labels vault_tidy records as 볼트 정리');}
 // 6단위(2026-11-05, Q4): 첨부를 둘 곳 선택 — 기본은 볼트 안 _attachments, 밖 폴더를 고르면 경고와 폴더 고르기가 보이고 요청 본문에 outside_root가 실린다.
 {const s=setup({open:()=>opened(1)});const calls=[];let answer=null;
  const outsidePreview=()=>({...preview(),outside_root:'/Users/teacher/보관',outside_count:1,converted_count:2,outside_new_folders:['200-활동','200-활동/수업'],
   moves:[preview().moves[0],{...preview().moves[1],destination:'200-활동/수업/자료.pdf',outside:true}]});
  s.window.OmniForgeWorkspaceTools.api=async(action,payload)=>{if(action.startsWith('vault/'))throw Error(action);calls.push(JSON.parse(JSON.stringify({action,payload})));
   if(action==='notes/vault-tidy-start')return job(answer||preview());
   return {state:'completed',kind:'vault_tidy',moved_count:2,outside_count:1,converted_count:2,link_count:5,note_count:3,outside_root:'/Users/teacher/보관',original_backed_up:true,backup:{path:'/Users/teacher/Library/Application Support/OmniForge/노트 백업/x/original',registered:true}};};
  s.picks.push(S,T);s.g('of-vault-pick-source').click();await tick();s.g('of-vault-pick-target').click();await tick();
  const inside=s.g('of-vault-tidy-place-inside'),outside=s.g('of-vault-tidy-place-outside'),pick=s.g('of-vault-tidy-outside-pick'),warn=s.g('of-vault-tidy-outside-warn'),path=s.g('of-vault-tidy-outside-path');
  assert.ok(inside&&outside&&pick&&warn&&path,'the place choice sits in the ⑤ card');assert.equal(s.text('of-vault-tidy-place-title'),'첨부(그림이 아닌 파일)를 어디에 둘까요');
  assert.equal(inside.checked,true,'inside is the default');assert.equal(outside.checked,false);assert.equal(pick.hidden,true);assert.equal(warn.hidden,true,'no warning while inside');
  assert.match(s.text('of-vault-tidy-place'),/볼트 안 _attachments \(기본, 권장\).*볼트 밖 폴더/);
  s.g('of-vault-tidy-preview').click();await tick();assert.deepEqual(calls.at(-1),{action:'notes/vault-tidy-start',payload:{target_root:T,scope:'folder'}},'inside sends no outside_root');
  assert.ok(!/밖 폴더/.test(s.text('of-vault-tidy-summary')),'the default summary says nothing about an outside folder');assert.equal(s.g('of-vault-tidy-outside-line'),null);
  checks.push('6단위: the default place is 볼트 안 _attachments, the pick button and warning are hidden, and the preview request carries no outside_root');
  // 밖 폴더를 고르면: 경고 한 문단 + [폴더 고르기]. 폴더 없이 미리보기를 누르면 보내지 않는다. 둘 곳을 바꾸면 지난 미리보기는 사라진다.
  outside.checked=true;outside.onchange();await tick();
  assert.equal(s.text('of-vault-tidy'),'','changing the place drops the old preview');assert.equal(pick.hidden,false);assert.equal(warn.hidden,false);assert.equal(pick.textContent,'폴더 고르기');
  assert.match(warn.textContent,/Obsidian은 볼트 밖 파일을 상대 링크로 보여 주지 못해요\. 그래서 그림은 그대로 볼트 안 _images에 두고, PDF 같은 첨부만 밖으로 보내며 노트의 링크는 file:\/\/\/ 절대 주소로 바꿔요\. 볼트를 다른 곳으로 옮기면 그 링크는 다시 고쳐야 해요\./);
  assert.equal(path.textContent,'아직 폴더를 고르지 않았어요.');
  const before=calls.length;s.g('of-vault-tidy-preview').click();await tick();assert.equal(calls.length,before,'no preview without a folder');assert.match(s.text('of-vault-step-5-state'),/첨부를 둘 밖 폴더를 먼저 골라 주세요/);
  s.picks.push('/Users/teacher/보관');pick.click();await tick();assert.equal(path.textContent,'밖 폴더: /Users/teacher/보관');
  answer=outsidePreview();s.g('of-vault-tidy-preview').click();await tick();
  assert.deepEqual(calls.at(-1),{action:'notes/vault-tidy-start',payload:{target_root:T,scope:'folder',outside_root:'/Users/teacher/보관'}},'the chosen folder rides along as outside_root');
  assert.equal(s.text('of-vault-tidy-summary'),'옮길 파일 2개(밖 폴더로 1개) · 고칠 링크 5개(노트 3개) · 표기가 바뀌는 링크 2개 · 제외 4개 · 이름이 겹쳐 (1)처럼 바꿔 옮길 파일 1개','the summary counts the links whose spelling changes');
  assert.match(s.text('of-vault-tidy-outside-line'),/밖 폴더: \/Users\/teacher\/보관 · 그 안에 새로 만들 폴더: 200-활동, 200-활동\/수업 · 밖으로 가는 파일의 링크는 file:\/\/\/ 절대 주소가 되고, 위키 링크는 마크다운 링크로 표기가 바뀌어요/);
  const rows=s.g('of-vault-tidy-moves').querySelectorAll('tr').slice(1).map(r=>r.children[1].textContent);
  assert.deepEqual(rows,['_images/200-활동/수업/계획 자료/그림 1 (1).png (이름이 겹쳐 바꿈)','밖 폴더 안 200-활동/수업/자료.pdf'],'a picture still goes to _images; an attachment row says it goes into the outside folder');
  checks.push('6단위: choosing 볼트 밖 폴더 shows the one-paragraph warning and [폴더 고르기], refuses a preview without a folder, sends outside_root, and the preview says how many links change spelling and which rows go outside');
  // 확인창·영수증은 밖 폴더와 표기 변경을 말한다.
  s.g('of-vault-tidy-apply').click();assert.match(s.dialog().body.textContent,/그림 1개는 볼트 안 _images로, 첨부 1개는 밖 폴더\(\/Users\/teacher\/보관\)로 옮기고 노트 3개의 링크 5개를 고쳐요\. 그중 2개는 위키 링크에서 file:\/\/\/ 마크다운 링크로 표기가 바뀌어요\./);
  s.dialog().body.all().find(e=>e.id==='of-vault-tidy-go').click();await tick();
  assert.deepEqual(calls.at(-1).payload,{preview_id:'0123456789abcdef0123456789abcdef',fingerprint:'fp',confirm_replace:true,create_backup:true},'the apply body is unchanged: the outside folder is in the preview record');
  assert.match(s.g('of-vault-tidy-result').textContent,/옮긴 파일 2개\(밖 폴더로 1개\) · 고친 노트 3개 · 고친 링크 5개 · 표기가 바뀐 링크 2개밖 폴더: \/Users\/teacher\/보관/);
  checks.push('6단위: the confirmation and the receipt name the outside folder and the links whose spelling changed; the apply body is unchanged');
  // 막힘: 다른 디스크·볼트 안 폴더는 사람 말로, 적용 버튼 없이.
  answer={...outsidePreview(),apply_blockers:['OUTSIDE_DEVICE_MISMATCH','OUTSIDE_INSIDE_VAULT'],apply_allowed:false};s.g('of-vault-tidy-preview').click();await tick();
  assert.match(s.text('of-vault-tidy'),/밖 폴더가 볼트와 다른 디스크에 있어요\. 파일을 복사하지 않고 그대로 옮기므로 같은 디스크의 폴더여야 해요/);assert.match(s.text('of-vault-tidy'),/고른 폴더가 볼트 안이에요/);assert.equal(s.g('of-vault-tidy-apply'),null);
  // 다시 볼트 안으로 돌리면 미리보기가 사라지고 경고도 접힌다. 폴더 연결을 바꿔도 둘 곳 선택은 화면 상태로 남는다(저장하지 않음).
  inside.checked=true;inside.onchange();await tick();assert.equal(s.text('of-vault-tidy'),'');assert.equal(warn.hidden,true);assert.equal(pick.hidden,true);
  outside.checked=true;outside.onchange();await tick();s.picks.push('/다른/볼트');s.g('of-vault-pick-target').click();await tick();assert.equal(outside.checked,true);assert.equal(path.textContent,'밖 폴더: /Users/teacher/보관');assert.equal(outside.disabled,false,'the new pair is read on its own, so the choice is usable again');
  const noteOps=fs.readFileSync(__dirname+'/../src/omniforge/web_static/note_operations.js','utf8');assert.ok(noteOps.includes("n('p','밖 폴더: '+record.outside_root)"),'the restore-point list shows the outside folder of a vault_tidy record');
  checks.push('6단위: OUTSIDE_* blockers read as sentences without an apply button; switching back to inside clears the preview and hides the warning; the restore-point list shows the outside folder');}
 // 2026-11-15: 범위(기본 고른 폴더만) · 진행 막대 · [그만두기].
 {const s=setup({open:()=>opened(1)});const calls=[];let polls=0,seen=[],stopAt=0;
  s.window.OmniForgeWorkspaceTools.api=async(action,payload)=>{if(action.startsWith('vault/'))throw Error(action);calls.push(JSON.parse(JSON.stringify({action,payload})));
   if(action==='notes/vault-tidy-start')return {job_id:'f'.repeat(32),state:'running',phase:'walk',done:0,total:0};
   if(action==='notes/vault-tidy-cancel'){stopAt=polls;return {job_id:'f'.repeat(32),state:'running',phase:'notes',done:2,total:5443};}
   if(action==='notes/vault-tidy-status'){polls++;seen.push({text:s.text('of-vault-tidy-progress'),hidden:s.g('of-vault-tidy-progress').hidden,max:s.g('of-vault-tidy-progress').querySelector('progress').max,
      value:s.g('of-vault-tidy-progress').querySelector('progress').value,locked:s.g('of-vault-tidy-preview').disabled,stop:s.g('of-vault-tidy-stop').disabled});
     if(stopAt)return {job_id:'f'.repeat(32),state:'cancelled',phase:'notes',done:3,total:5443,error:'VAULT_TIDY_CANCELLED'};
     if(polls<3)return {job_id:'f'.repeat(32),state:'running',phase:'notes',done:polls*1000,total:5443};
     if(polls===3){s.g('of-vault-tidy-stop').click();return {job_id:'f'.repeat(32),state:'running',phase:'notes',done:3000,total:5443};}
     return {job_id:'f'.repeat(32),state:'running',phase:'notes',done:3000,total:5443};}
   throw Error(action);};
  s.picks.push(S,T);s.g('of-vault-pick-source').click();await tick();s.g('of-vault-pick-target').click();await tick();
  const folder=s.g('of-vault-tidy-scope-folder'),vault=s.g('of-vault-tidy-scope-vault'),warn=s.g('of-vault-tidy-scope-warn');
  assert.equal(folder.checked,true,'the chosen folder is the default scope');assert.equal(vault.checked,false);assert.equal(warn.hidden,true);
  assert.match(s.text('of-vault-tidy-scope'),/어느 폴더의 그림·첨부를 옮길까요.*고른 볼트 폴더 안의 파일만 \(기본\).*볼트 전체.*링크는 볼트 전체 노트에서 찾아 고쳐요/);
  vault.checked=true;vault.onchange();await tick();assert.equal(warn.hidden,false);assert.match(s.text('of-vault-tidy-scope-warn'),/볼트 안 모든 폴더의 그림·첨부가 옮겨질 수 있어요/);
  checks.push('⑤ scope: the chosen vault folder only by default; the whole vault warns that every folder can be moved and links are always fixed vault-wide');
  s.g('of-vault-tidy-preview').click();await tick(40);
  assert.deepEqual(calls.find(c=>c.action==='notes/vault-tidy-start').payload,{target_root:T,scope:'vault'},'the chosen scope rides along');
  assert.equal(seen[0].hidden,false);assert.match(seen[0].text,/볼트의 파일 목록을 만드는 중이에요/);assert.equal(seen[0].locked,true,'the preview button waits while it runs');
  assert.match(seen[1].text,/노트에서 링크를 찾는 중 · 1,000 \/ 5,443개/);assert.equal(seen[1].max,5443);assert.equal(seen[1].value,1000);assert.equal(seen[1].stop,false);
  checks.push('⑤ the preview shows what it reads and how far (n / total notes) while it runs');
  assert.equal(calls.filter(c=>c.action==='notes/vault-tidy-cancel').length,1);assert.deepEqual(calls.find(c=>c.action==='notes/vault-tidy-cancel').payload,{job_id:'f'.repeat(32)});
  assert.match(seen.at(-1).text,/그만두는 중이에요/);assert.equal(seen.at(-1).stop,true,'[그만두기] is pressed once');
  assert.equal(s.g('of-vault-tidy-progress').hidden,true);assert.match(s.text('of-vault-step-5-state'),/정리 미리보기를 그만뒀어요\. 파일은 바뀌지 않았어요\./);
  assert.equal(s.text('of-vault-tidy'),'');assert.equal(s.g('of-vault-tidy-preview').disabled,false);
  checks.push('⑤ [그만두기] sends cancel once, reads 그만두는 중, then says nothing changed and frees the preview button');}
 console.log(JSON.stringify({passed:checks.length,checks,scope:'actual vault_sync.js in the vault_sync_ui synthetic DOM; no server, browser or files'}));
})().catch(e=>{console.error(String(e.stack||e).slice(0,3000));process.exit(1);});
