/* Privacy step cards: the optional "첨부 파일 이름" scope and its guidance, with the synthetic DOM of step_cards_ui.cjs. */
const fs=require('node:fs'),assert=require('node:assert/strict'),path=require('node:path');
// Reuse the step-card harness (everything before its own test run); unknown actions may be answered per test.
const harness=fs.readFileSync(path.join(__dirname,'step_cards_ui.cjs'),'utf8');
const prefix=harness.slice(0,harness.indexOf('\n(async()=>{')).replace("throw Error('Unexpected '+action);","if(state.extraApi?.[action])return state.extraApi[action](payload);throw Error('Unexpected '+action);").replace('const w={snapshot:','const w={previewUnprotected:()=>{state.unprotected=(state.unprotected||0)+1;},snapshot:');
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
 assert.match(kept.$('of-mask-leftover').textContent,/본문에서 체크한 이름은 모두 가려요.*링크·코드 안에 2곳이 있어요/);assert.notEqual(kept.$('of-mask-leftover').dataset.tone,'warn');assert.equal(kept.$('of-mask-leftover-back'),null);
 const loose=env();loose.state.extraApi={'notes/attachment-check':()=>({...base,leftover_names:{ways:['list'],body:0,protected:2,unticked_spaced:15,unticked_short:3,notes:0,files:[{path:'a.md',body:0,protected:2,unticked:18}]}})};
 loose.setTab('mask');loose.setBatch('mask',{input:'/synthetic/노트',job:ready(8)});await tick(20);
 const told=loose.$('of-mask-leftover');assert.equal(told.dataset.tone,'warn');assert.match(told.textContent,/체크하지 않은 이름 변형이 18곳 남아 있어요.*띄어 쓴 이름\(김 하나처럼\) 15곳 · 성 뺀 이름\(하나처럼\) 3곳.*링크·코드 안에 따로 2곳이 더 있어요/);
 assert.doesNotMatch(told.textContent,/남아 있지 않아요/);assert.match(told.textContent,/a\.md · 체크 안 한 변형 18곳/);assert.ok(loose.$('of-mask-leftover-variants'),'a way to the variant list');
 // Names in front matter, code and links: one button makes the same preview with the protection off.
 const open=kept.$('of-mask-leftover-unprotect');assert.ok(open);assert.match(kept.$('of-mask-leftover').textContent,/보호를 끄고 다시 미리보기해 주세요. 링크가 이어지도록 파일명·폴더명·첨부 파일 이름도 함께 가려요. 미리보기에서 바꾼 체크는 다시 골라야 해요/);
 assert.equal(kept.$('of-mask-links-cut'),null);assert.equal(kept.$('of-mask-scope-attachment').checked,false);await open.click();assert.equal(kept.state.unprotected,1);
 for(const key of ['filename','folder','attachment'])assert.equal(kept.scopes.mask[key].input.checked,true,'links stay whole only when the '+key+' follows');
 const bare=env();bare.state.extraApi=kept.state.extraApi;bare.setTab('mask');bare.setBatch('mask',{input:'/synthetic/노트',job:{...ready(8),protect_syntax:false}});await tick(20);
 assert.match(bare.$('of-mask-leftover').textContent,/보호를 꺼 두었으니 미리보기에서 체크할 수 있어요/);assert.equal(bare.$('of-mask-leftover-unprotect'),null,'already off');
 assert.match(bare.$('of-mask-links-cut').textContent,/지금은 첨부 파일 이름을 가리지 않아/);
 const met=env();met.state.extraApi={'notes/attachment-check':()=>({...base,name_collisions:2,leftover_names:{ways:['list'],body:0,protected:0,notes:0,files:[]}})};
 met.setTab('mask');met.setBatch('mask',{input:'/synthetic/노트',job:{...ready(8),protect_syntax:false}});await tick(20);
 assert.match(met.$('of-mask-links-clash').textContent,/이름을 바꾸지 못하는 파일·폴더가 2개 있어요/);assert.equal(kept.$('of-mask-links-clash'),null);
 const found=env();found.state.extraApi={'notes/attachment-check':()=>({...base,leftover_names:{ways:['names'],body:0,protected:3,notes:0,files:[]}})};
 found.setTab('mask');found.setBatch('mask',{input:'/synthetic/노트',job:{...ready(8),protect_syntax:false}});await tick(20);
 assert.match(found.$('of-mask-leftover').textContent,/자동으로 찾은 이름은 이 자리까지 가리지 못해요. 이름 후보에서 골라/);assert.doesNotMatch(found.$('of-mask-leftover').textContent,/미리보기에서 체크할 수 있어요/);
 assert.equal(some.$('of-mask-leftover-unprotect')!==null,true);
 // The real action in workspace.js: refused before it begins, the protection is as it was; begun, it lasts for this folder only.
 const source=fs.readFileSync(path.join(process.argv[2]||path.join(__dirname,'../src/omniforge/web_static'),'workspace.js'),'utf8'),at=source.indexOf('previewUnprotected:')+19,text=source.slice(at,source.indexOf('\n    setBatchSaveMode',at)).trim().replace(/,$/,'');
 const guard={checked:true},job={epoch:1,input:'/x'};let starts=false;
 const kept_={};const act=new Function('batches','$','state','locked','store','previewBatch','return '+text)({mask:job},()=>guard,{workTab:'mask'},x=>!!x.busy,(k,v)=>{kept_[k]=v;},()=>{if(starts)job.epoch++;return 'run';});
 assert.equal(act(),null);assert.equal(guard.checked,true);starts=true;job.busy=true;assert.equal(act(),null);assert.equal(guard.checked,true,'nothing while a job runs');
 job.busy=false;assert.equal(act(),'run');assert.equal(guard.checked,false);assert.equal(kept_['mask-unprotected'],'1');assert.match(source,/if\(owner===batches\.mask&&recalled\('mask-unprotected'\)\)\{store\('mask-unprotected',''\);\$\('of-protect'\)\.checked=true;\}/);
 const unasked=env();unasked.state.extraApi={'notes/attachment-check':()=>({...base,leftover_names:{ways:['option','names'],body:0,protected:0,unticked_spaced:1,unticked_short:0,notes:0,files:[]}})};
 unasked.setTab('mask');unasked.setBatch('mask',{input:'/synthetic/노트',job:ready(8)});await tick(20);
 assert.match(unasked.$('of-mask-leftover').textContent,/\[이름 변형도 함께 찾기\]를 켜고 다시 미리보기.*\[고른 이름으로 미리보기\]를 누른 뒤/);assert.equal(unasked.$('of-mask-leftover-variants'),null,'no variant list to go to');
 const clean=env();clean.state.extraApi={'notes/attachment-check':()=>({...base,leftover_names:{body:0,protected:0,notes:0,files:[]}})};
 clean.setTab('mask');clean.setBatch('mask',{input:'/synthetic/노트',job:ready(8)});await tick(20);
 assert.equal(clean.$('of-mask-leftover'),null);assert.match(clean.$('of-mask-leftover-none').textContent,/체크한 이름은 모두 가려요\. 체크하지 않은 이름이나 앱이 찾지 못한 이름은 남을 수 있어요/);
 assert.equal(unasked.$('of-mask-leftover-unprotect'),null,'nothing protected is left');
 checks.push('names left after masking show as a box with counts and notes before the save; inside links only is not a warning; none left says so');
 console.log(JSON.stringify({passed:checks.length,checks,scope:'real note_operations.js + workspace.html structure in a synthetic DOM'},null,2));
})().catch(e=>{console.error(e);process.exit(1);});
