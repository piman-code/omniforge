/* Privacy step cards: the optional "첨부 파일 이름" scope and its guidance, with the synthetic DOM of step_cards_ui.cjs. */
const fs=require('node:fs'),assert=require('node:assert/strict'),path=require('node:path');
// Reuse the step-card harness (everything before its own test run); unknown actions may be answered per test.
const harness=fs.readFileSync(path.join(__dirname,'step_cards_ui.cjs'),'utf8');
const prefix=harness.slice(0,harness.indexOf('\n(async()=>{')).replace("throw Error('Unexpected '+action);","if(state.extraApi?.[action])return state.extraApi[action](payload);throw Error('Unexpected '+action);");
const {env,tick,shown,ready}=new Function('require','__dirname',prefix+';return {env,tick,shown,ready};')(require,__dirname);

(async()=>{
 const checks=[];
 const counts=payload=>payload.include_attachments
  ?{include_attachments:true,attachment_name_matches:4,attachment_renames:2,attachment_links:3,attachment_held:1,outside_attachment_count:1,
    attachments:[{path:'images/가나초등학교 배치도.png',target:'images/(학교명) 배치도.png',links:2,held:null},{path:'images/가나초등학교.pdf',target:'images/(학교명).pdf',links:1,held:null},{path:'a/가나초등학교.png',target:'a/(학교명).png',links:0,held:'NAME_COLLISION'}]}
  :{include_attachments:false,attachment_name_matches:4,attachment_renames:0,attachment_links:0,attachment_held:0,outside_attachment_count:1,attachments:[]};
 const e=env(),$=e.$;e.state.extraApi={'notes/attachment-check':counts};
 let planned=null;e.state.renamePreview=payload=>{planned=payload;return {preview_id:'p1',fingerprint:'f1',save_mode:payload.save_mode,candidates:[{id:'doc1',kind:'document',path:'a.md',target:'a.md',body_changed:true,selectable:true}]};};
 e.state.startApply=()=>({preview_id:'p1',batch_kind:'mask',state:'running',phase:'staging',worker_active:true,cancel_allowed:true,processed:0,total:1,save_mode:'replace',input_root:'/synthetic'});
 e.setTab('mask');e.setBatch('mask',{input:'/synthetic/노트'});await tick();
 const scope=$('of-mask-scope-attachment');
 assert.ok($('of-mask-advanced').contains(scope),'scope lives in the rest of card 2');assert.equal(scope.checked,false,'off by default');
 assert.match(scope.parentElement.textContent,/첨부 파일 이름/);
 checks.push('card 2 advanced scope has an attachment-name choice that starts off');

 e.setBatch('mask',{job:ready(8)});await tick(20);
 const note=$('of-mask-attachment-note'),checkCalls=()=>JSON.parse(JSON.stringify(e.calls.filter(c=>c.action==='notes/attachment-check')));
 assert.deepEqual(checkCalls().map(c=>c.payload),[{job_id:'job1'}]);
 assert.ok($('of-step-3-body').contains(note));assert.equal(shown(note),true);
 assert.match(note.textContent,/그림·첨부 파일 이름에 4곳이 남아요/);
 checks.push('with the scope off, the ready preview tells how many attachment names still hold a match');

 await $('of-mask-attachment-enable').click();await tick(20);
 assert.equal(scope.checked,true);assert.deepEqual(checkCalls().at(-1).payload,{job_id:'job1',include_attachments:true});
 assert.match(note.textContent,/첨부 파일 이름 2개를 바꾸고 링크 3곳을 함께 고쳐요/);
 assert.match(note.textContent,/1개는 같은 이름의 파일이 있거나 링크를 확인하지 못해 이름을 바꾸지 않고 보류해요/);
 assert.match(note.textContent,/폴더 밖 첨부 1개는 이름을 바꾸지 않았어요 · 노트와 첨부를 함께 담은 상위 폴더를 고르세요/);
 assert.match(note.textContent,/images\/가나초등학교 배치도\.png → \(학교명\) 배치도\.png · 링크 2곳/);assert.ok(!note.textContent.includes('a/가나초등학교.png'),'held names are not listed as changes');
 assert.match($('of-mask-step-confirm').parentElement.textContent,/첨부 파일 이름과 그 링크도 함께 바뀌어요/);
 checks.push('[첨부 파일 이름도 가리기] turns the scope on and the note shows renamed attachments, link count, held names and the outside-folder guidance');

 const calls=checkCalls().length;await tick(20);assert.equal(checkCalls().length,calls,'no repeated checks without a change');
 await $('of-mask-step-confirm').click();await $('of-mask-name-plan-apply').click();await tick(20);
 assert.equal(planned.include_attachments,true);assert.equal(planned.include_folders,true);
 checks.push('apply sends include_attachments with the existing path-transaction options');

 const off=env();off.state.extraApi={'notes/attachment-check':counts};let offPlan=null;off.state.renamePreview=payload=>{offPlan=payload;return {preview_id:'p1',fingerprint:'f1',save_mode:payload.save_mode,candidates:[{id:'doc1',kind:'document',path:'a.md',target:'a.md',body_changed:true,selectable:true}]};};
 off.state.startApply=e.state.startApply;off.setTab('mask');off.setBatch('mask',{input:'/synthetic/노트',job:ready(8)});await tick(20);
 await off.$('of-mask-step-confirm').click();await off.$('of-mask-name-plan-apply').click();await tick(20);
 assert.equal('include_attachments' in offPlan,false);
 checks.push('without the choice the request carries no include_attachments field');

 const quiet=env();quiet.state.extraApi={'notes/attachment-check':()=>({include_attachments:false,attachment_name_matches:0,outside_attachment_count:0})};quiet.setTab('mask');quiet.setBatch('mask',{input:'/synthetic/노트',job:ready(8)});await tick(20);
 assert.equal(shown(quiet.$('of-mask-attachment-note')),false);
 const failing=env();failing.setTab('mask');failing.setBatch('mask',{input:'/synthetic/노트',job:ready(8)});await tick(20);
 assert.equal(shown(failing.$('of-mask-attachment-note')),false);assert.equal(shown(failing.$('of-mask-name-plan-apply')),true);
 checks.push('no note when no attachment name matches or when the check fails; apply stays available');
 const left=env();left.state.extraApi={'notes/attachment-check':()=>({include_attachments:false,attachment_name_matches:0,outside_attachment_count:0,confirmed_names:{count:2,link_targets:3},
   unmasked_files:{count:1,candidates:3,unchecked:0,files:[{path:'첨부/기록_/a/b/_attachments/c.txt',candidates:3,reason:'CONVERSION_RECORD_ORIGINAL'}]}})};
 left.setTab('mask');left.setBatch('mask',{input:'/synthetic/노트',job:ready(8)});await tick(20);
 const leftNote=left.$('of-mask-attachment-note');assert.equal(shown(leftNote),true);
 assert.match(leftNote.textContent,/본문에서 고른 이름 2개는 고른 범위\(본문의 제목·링크 글자, 파일명·폴더명\)에서도 같은 표기로 가려요/);
 assert.match(leftNote.textContent,/가리지 않는 파일 1개에 개인정보 후보 3곳이 그대로 남아요/);
 assert.match(leftNote.textContent,/첨부\/기록_\/a\/b\/_attachments\/c\.txt · 변환 원문 보존 사본 · 후보 3곳/);
 assert.ok(!leftNote.textContent.includes('링크가 가리키는 파일 이름'),'file names are masked by default, so no link-target warning');
 const fname=left.$('of-mask-scope-filename');fname.checked=false;fname.onchange?.();await tick(20);
 assert.match(leftNote.textContent,/링크가 가리키는 파일 이름에 이름 3곳이 남아요/);
 checks.push('the step-3 note names spread body names and the text files masking leaves as they are, with their reason');
 // 빌드 124: names that still stand in the masked notes are told before the save, by count and note only.
 const base={include_attachments:false,attachment_name_matches:0,outside_attachment_count:0};
 const some=env();some.state.extraApi={'notes/attachment-check':()=>({...base,leftover_names:{body:5,protected:3,notes:2,files:[{path:'3월 상담 기록.md',body:4,protected:0},{path:'학급 회의.md',body:1,protected:3}]}})};
 some.setTab('mask');some.setBatch('mask',{input:'/synthetic/노트',job:ready(8)});await tick(20);
 const box=some.$('of-mask-leftover');assert.ok(box&&shown(some.$('of-mask-attachment-note')),'the box sits in the step-3 note');assert.equal(box.dataset.tone,'warn');
 assert.match(box.textContent,/가린 뒤에도 이름이 5곳 남아 있어요/);assert.match(box.textContent,/노트 2개 · 직접 체크를 푼 곳도 여기에 들어가요/);assert.match(box.textContent,/링크·코드 안에 따로 3곳이 더 있어요/);
 assert.match(some.$('of-mask-leftover-files').textContent,/남은 노트 보기3월 상담 기록\.md · 본문 4곳학급 회의\.md · 본문 1곳 · 링크·코드 안 3곳/);
 assert.ok(some.$('of-mask-leftover-back'),'a way back to the preview');assert.equal(shown(some.$('of-mask-name-plan-apply')),true,'the save is not blocked');
 const kept=env();kept.state.extraApi={'notes/attachment-check':()=>({...base,leftover_names:{body:0,protected:2,notes:0,files:[{path:'a.md',body:0,protected:2}]}})};
 kept.setTab('mask');kept.setBatch('mask',{input:'/synthetic/노트',job:ready(8)});await tick(20);
 assert.match(kept.$('of-mask-leftover').textContent,/본문에는 남아 있지 않아요.*링크·코드 안에 2곳이 있어요/);assert.notEqual(kept.$('of-mask-leftover').dataset.tone,'warn');assert.equal(kept.$('of-mask-leftover-back'),null);
 const clean=env();clean.state.extraApi={'notes/attachment-check':()=>({...base,leftover_names:{body:0,protected:0,notes:0,files:[]}})};
 clean.setTab('mask');clean.setBatch('mask',{input:'/synthetic/노트',job:ready(8)});await tick(20);
 assert.equal(clean.$('of-mask-leftover'),null);assert.match(clean.$('of-mask-leftover-none').textContent,/가리기로 한 이름이 가린 결과에 남아 있지 않아요/);
 checks.push('names left after masking show as a box with counts and notes before the save; inside links only is not a warning; none left says so');
 console.log(JSON.stringify({passed:checks.length,checks,scope:'real note_operations.js + workspace.html structure in a synthetic DOM'},null,2));
})().catch(e=>{console.error(e);process.exit(1);});
