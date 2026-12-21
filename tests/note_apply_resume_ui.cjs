const assert=require('node:assert/strict'),{env}=require('./note_receipt_refresh.cjs');
(async()=>{
 const e=env(),p='of-mask-name-plan-',g=e.get,checks=[];
 let job={preview_id:'p1',batch_kind:'mask',state:'running',phase:'staging',worker_active:true,cancel_allowed:true,resume_allowed:false,completed_files:2,total_files:6,save_mode:'copy'},resume=false;
 e.setDurable(async(action,payload)=>{
  if(action==='notes/jobs')return{jobs:[{...job}]};
  assert.equal(payload.preview_id,'p1');
  if(action==='notes/cancel')job={...job,state:'cancelled',worker_active:false,cancel_allowed:false,resume_allowed:true};
  if(action==='notes/resume'){resume=true;job={...job,state:'running',worker_active:true,resume_allowed:false,cancel_allowed:true};}
  else if(action==='notes/job-status'&&resume)job={...job,state:'completed',phase:'completed',worker_active:false,cancel_allowed:false,completed_files:6,result:{source_preserved:true,output_root:'/copy'}};
  return{...job};
 });
 g('of-mask-save-mode').value='copy';g('of-mask-save-mode').change();
 await g(p+'preview').click();g(p+'output').value='/copy';await g(p+'review').click();g(p+'references').checked=true;g(p+'references').change();
 const pending=g(p+'apply').click();await new Promise(r=>setTimeout(r,10));
 assert.equal(g(p+'stop').hidden,false);assert.equal(g(p+'stop').disabled,false);
 await g(p+'stop').click();await pending;
 assert.match(g(p+'state').textContent,/적용 중단.*2 \/ 6/);
 assert.equal(g(p+'resume').hidden,false);assert.equal(g(p+'resume').disabled,false);
 assert.equal(e.context.scopeState.mask.controller.state.complete,false);
 checks.push('partial cancellation is resumable and never complete');
 e.context.scopeState.mask.controller.invalidate('화면 초기화');
 await g(p+'restore').click();assert.equal(g(p+'resume').hidden,false);
 assert.equal(e.calls.filter(c=>c.action==='notes/resume').length,0);
 checks.push('durable paused job restored without automatically applying');
 await g(p+'resume').click();
 assert.equal(e.context.scopeState.mask.controller.state.complete,true);
 assert.match(g(p+'state').textContent,/적용 완료.*6 \/ 6/);
 assert.equal(e.calls.filter(c=>c.action==='notes/start-apply').length,1);
 assert.equal(e.calls.filter(c=>c.action==='notes/resume').length,1);
 checks.push('same job resumes once and completes after remaining files');
 const other=env();other.setDurable(async()=>({jobs:[]}));
 assert.equal(other.context.window.OmniForgeNoteOperations.canReset('md'),true);
 other.context.scopeState.mask.controller.state.busy=true;
 assert.equal(other.context.window.OmniForgeNoteOperations.canReset('mask'),false);
 assert.equal(other.context.window.OmniForgeNoteOperations.canReset('md'),true);
 checks.push('active note apply prevents only its own tab reset');
 console.log(JSON.stringify({passed:checks.length,checks}));
})().catch(e=>{console.error(e);process.exit(1)});
