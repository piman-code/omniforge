const assert=require('node:assert/strict'),{env}=require('./note_receipt_refresh.cjs');
// A replacement stopped in the final commit step must not claim "originals kept / remaining files";
// it offers finish or rollback behind one acknowledgement, using only server recovery flags.
const tick=async(n=6)=>{for(let i=0;i<n;i++)await new Promise(r=>setTimeout(r,2));};
// batch_job_id names the preview the stopped apply came from (the restored preview on screen is job1).
const stopped=(kind='mask',extra={})=>({preview_id:'p1',batch_kind:kind,batch_job_id:'job1',state:'interrupted',phase:'committing',processed:613,total:613,worker_active:false,cancel_allowed:false,resume_allowed:true,save_mode:'replace',input_root:'/synthetic/노트',options:{include_body:true,include_filenames:true,include_folders:true},error:'NOTE_OPERATIONS_IO_ERROR',...extra});
const record=(extra={})=>({preview_id:'p1',state:'recovery_needed',source_root:'/synthetic/노트',backup_root:'/synthetic/백업/p1/original',create_backup:true,can_finish:true,can_rollback:true,...extra});
function setup({kind='mask',job=stopped(kind),records=[record()],tab=kind}={}){
 const e=env(true),p='of-'+kind+'-name-plan-';let current={...job};
 e.setRecords(records);e.setTab(tab);
 e.setDurable(async(action,payload)=>{
  if(action==='notes/jobs')return{jobs:[{...current}]};
  assert.equal(payload.preview_id,'p1');
  if(action==='notes/resume'){current={...current,state:'running',worker_active:true,resume_allowed:false};return{...current};}
  if(action==='notes/job-status'&&current.worker_active)current={...current,state:'completed',phase:'completed',worker_active:false,result:{output_root:'/synthetic/노트',backup:{path:'/synthetic/백업/p1/original'}}};
  return{...current};
 });
 return {e,p,g:e.get,controller:e.context.scopeState[kind].controller};
}
(async()=>{
 const checks=[];
 {const {e,p,g,controller}=setup();e.emit('omniforge:workspace-rendered',{});await tick();
  const notice=g(p+'notice');assert.equal(notice.hidden,false);
  assert.match(g(p+'notice-title').textContent,/마지막 단계\(원래 위치로 교체\)에서 멈췄습니다/);
  const visible=notice.text()+'\n'+g(p+'state').textContent;
  assert.doesNotMatch(visible,/원본과 이미 처리한 파일을 유지|남은 파일을 처리|남은 파일 \d/);
  assert.match(g(p+'notice-step').textContent,/3단계 중 3단계/);assert.match(g(p+'notice-step').textContent,/남은 일: 원래 위치로 교체/);
  assert.equal(g(p+'receipt').children.length,0);
  assert.ok(e.calls.some(c=>c.action==='notes/recovery-list'),'recovery record loads without a manual refresh');
  assert.match(g(p+'notice-details').text(),/\/synthetic\/백업\/p1\/original/);assert.match(g(p+'notice-details').text(),/원래 위치: \/synthetic\/노트/);
  assert.equal(g(p+'resume').textContent,'교체 마무리하기');assert.equal(g(p+'resume').hidden,false);assert.equal(g(p+'rollback').hidden,false);
  assert.equal(g(p+'resume').disabled,true);assert.equal(g(p+'rollback').disabled,true);
  assert.match(g(p+'notice').text(),/원래 위치에 폴더가 없을 수 있습니다/);assert.doesNotMatch(g(p+'notice').text(),/잠시 비어/);
  assert.equal(g('of-main-action').dataset.noteBlocked,'true');assert.equal(g('of-results').hidden,true);let stopped=0;for(const f of g('of-main-action').listeners.click||[])f({preventDefault(){},stopImmediatePropagation(){stopped++;}});assert.equal(stopped,1);assert.match(g(p+'state').textContent,/안내 카드에서 먼저/);
  checks.push('commit-step stop states the final step, loads recovery record, keeps paths folded and gates both actions');
  g(p+'recovery-ack').checked=true;g(p+'recovery-ack').change();
  assert.equal(g(p+'resume').disabled,false);assert.equal(g(p+'rollback').disabled,false);
  await g(p+'resume').click();await tick();
  assert.equal(e.calls.filter(c=>c.action==='notes/resume').length,1);assert.equal(e.calls.filter(c=>c.action==='notes/recover').length,0);
  assert.equal(controller.state.complete,true);assert.match(g(p+'receipt').text(),/기존 위치 대치 완료/);
  checks.push('finish resumes the same job once and reports completion');}
 {const {e,p,g,controller}=setup();e.emit('omniforge:workspace-rendered',{});await tick();
  g(p+'recovery-ack').checked=true;g(p+'recovery-ack').change();await g(p+'rollback').click();await tick();
  const recover=e.calls.filter(c=>c.action==='notes/recover');assert.equal(recover.length,1);assert.equal(JSON.stringify(recover[0].payload),JSON.stringify({preview_id:'p1',recovery_action:'rollback',confirm:true}));
  assert.equal(e.calls.filter(c=>c.action==='notes/resume').length,0);
  assert.equal(controller.state.job,null);assert.equal(g(p+'notice').hidden,false);assert.match(g(p+'notice-title').textContent,/변경 전으로 되돌렸습니다/);
  assert.equal(g(p+'resume').hidden,true);assert.equal(g('of-main-action').dataset.noteBlocked,'false');assert.match(g(p+'notice-details').text(),/처리한 결과 보관 위치/);
  checks.push('rollback uses the recovery API once and shows its result in the same notice');}
 {const {e,p,g}=setup({records:[record({can_finish:false})]});e.emit('omniforge:workspace-rendered',{});await tick();
  g(p+'recovery-ack').checked=true;g(p+'recovery-ack').change();
  assert.equal(g(p+'resume').disabled,true);assert.equal(g(p+'rollback').disabled,false);assert.match(g(p+'notice').text(),/되돌리기만 할 수 있습니다/);
  checks.push('server can_finish=false keeps finish disabled even after acknowledgement');}
 {const {e,p,g}=setup({records:[]});e.emit('omniforge:workspace-rendered',{});await tick();
  assert.match(g(p+'notice').text(),/미확인/);assert.equal(g(p+'resume').disabled,true);assert.equal(g(p+'resume').hidden,true);assert.equal(g(p+'rollback').hidden,true);assert.equal(g(p+'rollback').disabled,true);assert.equal(g(p+'recovery-recheck').hidden,false);assert.equal(g(p+'recovery-ack').parentElement.hidden,true);
  e.setRecords([record()]);await g(p+'recovery-recheck').click();await tick();
  assert.equal(g(p+'recovery-recheck').hidden,true);assert.equal(g(p+'recovery-ack').parentElement.hidden,false);
  checks.push('missing recovery record is shown as unconfirmed with a recheck, never as safe');}
 {const {e,p,g}=setup();const api=e.context.window.OmniForgeWorkspaceTools.api;e.context.window.OmniForgeWorkspaceTools.api=async(action,payload)=>{if(action==='notes/recovery-list')throw Object.assign(Error('NOTE_OPERATIONS_BUSY'),{code:'NOTE_OPERATIONS_BUSY'});return api(action,payload);};
  e.emit('omniforge:workspace-rendered',{});await tick();
  assert.match(g(p+'notice').text(),/보관 상태 미확인/);assert.equal(g(p+'resume').disabled,true);assert.equal(g(p+'recovery-recheck').hidden,false);assert.doesNotMatch(g(p+'notice-title').textContent+g(p+'notice').children[1].textContent+g(p+'state').textContent,/보존됩니다|고르세요/);assert.match(g(p+'notice-details').text(),/NOTE_OPERATIONS_BUSY/);
  checks.push('recovery list failure keeps both actions disabled');}
 {const {e,p,g}=setup({kind:'md'});
  assert.equal(e.context.scopeState.md.filename.input.checked,false,'MD default scope is body only');
  e.emit('omniforge:workspace-rendered',{});await tick();
  assert.equal(g(p+'notice').hidden,false);assert.match(g(p+'notice-title').textContent,/마지막 단계/);
  assert.equal(g('of-mask-recovery').parentElement,g('of-md-options'));
  e.setTab('mask');e.emit('omniforge:workspace-rendered',{});await tick();assert.equal(g(p+'notice').hidden,true);assert.equal(g('of-mask-recovery').parentElement,g('of-mask-options'));
  checks.push('MD tab shows the stopped job even with body-only scope; recovery panel follows the active tab');}
 {const {e,p,g,controller}=setup({records:[record({state:'rolled_back',can_finish:false,can_rollback:false})]});e.emit('omniforge:workspace-rendered',{});await tick();
  assert.equal(controller.state.job,null);assert.equal(g(p+'notice').hidden,true);
  checks.push('a job already rolled back from its recovery record is not offered again');}
 for(const phase of ['staging','committing']){const running=stopped('mask',{state:'running',phase,processed:phase==='staging'?412:613,worker_active:true,cancel_allowed:phase==='staging',resume_allowed:false,error:''});
  const {e,p,g,controller}=setup({job:running});e.setDurable(async action=>action==='notes/jobs'?{jobs:[running]}:running);
  e.emit('omniforge:workspace-rendered',{});await tick();
  if(phase==='staging'){assert.match(g(p+'notice-step').textContent,/3단계 중 2단계 · 파일 저장 412 \/ 613/);assert.equal(g(p+'notice-progress').value,412);assert.equal(g(p+'stop').hidden,false);}
  else{assert.match(g(p+'notice-title').textContent,/원래 위치로 교체 중/);assert.match(g(p+'notice-step').textContent,/3단계 중 3단계/);assert.doesNotMatch([g(p+'notice-title'),g(p+'notice-step'),g(p+'state')].map(x=>x.textContent).join(' '),/613 \/ 613/);assert.match(g(p+'notice').text(),/중단할 수 없습니다/);}
  controller.invalidate('검사 끝');}
 checks.push('apply shows step number and bar; final step shows replacing instead of file counts');
 {const {e,p,g}=setup({job:stopped('mask',{state:'cancelled',phase:'staging',save_mode:'copy',error:''})});e.emit('omniforge:workspace-rendered',{});await tick();
  assert.match(g(p+'notice-step').textContent,/남은 일: 마지막 확정/);assert.doesNotMatch(g(p+'notice').text(),/남은 파일/);assert.equal(g(p+'resume').textContent,'이어서 적용');
  checks.push('all files processed reads as remaining final confirmation, not remaining files');}
 {const e=env(true);let opened=0;const panel=e.get('of-mask-recovery');panel.open=true;for(const f of panel.listeners.toggle||[])f();await tick();opened=e.calls.filter(c=>c.action==='notes/recovery-list').length;
  assert.equal(opened,1);for(const f of panel.listeners.toggle||[])f();await tick();assert.equal(e.calls.filter(c=>c.action==='notes/recovery-list').length,1);
  checks.push('opening the recovery panel loads records once without a manual refresh');}
 console.log(JSON.stringify({passed:checks.length,checks,scope:'actual note UI with synthetic DOM/API; no files or server'}));
})().catch(e=>{console.error(e);process.exit(1)});
