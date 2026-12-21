const assert=require('node:assert/strict'),{env}=require('./note_receipt_refresh.cjs');
(async()=>{
 const e=env(),g=e.get,p='of-mask-name-plan-',controller=e.context.scopeState.mask.controller;
 const job={preview_id:'p1',batch_kind:'mask',state:'running',phase:'staging',worker_active:true,cancel_allowed:true,resume_allowed:false,processed:2,total:6,save_mode:'copy',input_root:'/saved-source',output_root:'/saved-output',options:{include_body:true,include_filenames:false,include_folders:true}};
 e.setDurable(async action=>{if(action==='notes/jobs')return{jobs:[job]};throw Error('synthetic connection failure');});
 await g(p+'restore').click();
 assert.equal(controller.state.busy,false);assert.equal(controller.state.job.worker_active,true);
 assert.equal(e.context.window.OmniForgeNoteOperations.canReset('mask'),false);assert.equal(e.context.window.OmniForgeNoteOperations.canReset('md'),true);
 for(const id of ['preview','output','apply'])assert.equal(g(p+id).disabled,true,id);
 assert.equal(g(p+'restore').disabled,false);e.setBatch({epoch:20,input:'/background-new-scope'});e.emit('omniforge:batch-status',{tab:'mask'});assert.equal(controller.state.job.preview_id,'p1');assert.equal(controller.state.job.worker_active,true);
 assert.match(g(p+'job-summary').text(),/새 사본 저장/);assert.match(g(p+'job-summary').text(),/saved-source/);assert.match(g(p+'job-summary').text(),/saved-output/);
 let resolveCancel;e.setDurable(action=>{if(action==='notes/cancel')return new Promise(r=>resolveCancel=r);throw Error(action);});
 const cancelling=g(p+'stop').click();controller.invalidate('새 화면');resolveCancel({...job,state:'cancelled',worker_active:false,resume_allowed:true});await cancelling;
 assert.equal(controller.state.job,null);assert.match(g(p+'state').textContent,/새 화면/);
 // Resetting an unrelated tab leaves the body/candidate view choice intact.
 e.setDurable(async()=>({jobs:[]}));await g(p+'preview').click();
 const toggle=g('of-note-filename-results').querySelectorAll('button').find(b=>b.textContent==='본문 검사 목록 보기');assert.ok(toggle);await toggle.click();assert.equal(g('of-results').hidden,false);
 e.setTab('ai');e.emit('omniforge:workspace-context-changed',{cause:'reset',tab:'ai'});e.setTab('mask');e.emit('omniforge:workspace-rendered',{});assert.equal(toggle.textContent,'변경 후보 보기');assert.equal(g('of-results').hidden,false);
 e.setTab('md');e.emit('omniforge:workspace-rendered',{});assert.equal(toggle.textContent,'본문 검사 목록 보기');e.setTab('mask');e.emit('omniforge:workspace-rendered',{});assert.equal(toggle.textContent,'변경 후보 보기');
 const changed=env(),cg=changed.get,cc=changed.context.scopeState.mask.controller;
 const completed={...job,state:'completed',phase:'completed',worker_active:false,cancel_allowed:false,resume_allowed:false,processed:6,result:{source_preserved:true,output_root:'/completed-copy'}};
 changed.setDurable(async action=>{assert.equal(action,'notes/start-apply');return completed;});
 cg('of-mask-save-mode').value='copy';cg('of-mask-save-mode').change();await cg(p+'preview').click();cg(p+'output').value='/completed-copy';await cg(p+'review').click();cg(p+'references').checked=true;cg(p+'references').change();await cg(p+'apply').click();
 assert.equal(cc.state.complete,true);assert.match(cg(p+'receipt').text(),/사본 저장 완료/);
 const callsBefore=changed.calls.length;changed.setBatch({epoch:2,input:'/new-source'});changed.emit('omniforge:batch-status',{tab:'mask'});
 assert.equal(cc.state.job,null);assert.equal(cc.state.complete,false);assert.equal(cg(p+'receipt').children.length,0);assert.equal(cg(p+'job-summary').hidden,true);assert.equal(changed.calls.length,callsBefore);
 // A durable paused apply survives an unrelated batch context refresh.
 const paused={...job,state:'cancelled',worker_active:false,cancel_allowed:false,resume_allowed:true};changed.setDurable(async action=>{assert.equal(action,'notes/jobs');return {jobs:[paused]};});await cg(p+'restore').click();assert.equal(cc.state.job.preview_id,'p1');changed.setBatch({epoch:3,input:'/another-source'});changed.emit('omniforge:batch-status',{tab:'mask'});assert.equal(cc.state.job.preview_id,'p1');assert.equal(cg(p+'resume').hidden,false);
 console.log(JSON.stringify({passed:8,checks:['poll failure keeps active-job edit/reset lock','status restore remains available after poll failure','restored immutable save mode and roots shown','late cancel response cannot revive stale job','body view choice isolated across tabs and unrelated reset','completed receipt cleared on actual batch context change without persistence calls','paused durable job preserved across batch context changes','active durable job preserved across batch context changes'],scope:'actual note UI with synthetic DOM/API'}));
})().catch(e=>{console.error(e);process.exitCode=1});
