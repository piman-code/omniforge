const assert=require('node:assert/strict'),{env}=require('./note_receipt_refresh.cjs');
// 2026-10-21: a replacement stopped in its final step whose backup was later changed by other work (job f866 on
// 2026-10-19) can be neither finished nor rolled back. The card says so and offers closing; closing only marks the job.
// Tabs skip closed jobs and do not let an old stopped job from another folder cover a newer screen.
const tick=async(n=8)=>{for(let i=0;i<n;i++)await new Promise(r=>setTimeout(r,2));};
const stopped=(extra={})=>({preview_id:'p1',batch_kind:'mask',batch_job_id:'job1',state:'interrupted',phase:'committing',processed:613,total:613,worker_active:false,cancel_allowed:false,resume_allowed:true,save_mode:'replace',input_root:'/synthetic/노트',options:{include_body:true,include_filenames:true,include_folders:true},error:'NOTE_OPERATIONS_RECOVERY_SOURCE_CHANGED',dismissed:false,...extra});
const record=(extra={})=>({preview_id:'p1',state:'recovery_needed',source_root:'/synthetic/노트',backup_root:'/synthetic/백업/p1/original',create_backup:true,can_finish:true,can_rollback:true,...extra});
const blocked={state:'recovery_needed',finish:{ok:false,code:'NOTE_OPERATIONS_RECOVERY_SOURCE_CHANGED'},rollback:{ok:false,code:'NOTE_OPERATIONS_RECOVERY_BACKUP_CHANGED'}};
function setup({jobs=[stopped()],records=[record()],check=blocked,batch}={}){
 const e=env(true),p='of-mask-name-plan-',w=e.context.window.OmniForgeWorkspaceTools,base=w.api;let list=jobs.map(j=>({...j}));
 e.setRecords(records);e.setTab('mask');if(batch)e.setBatch(batch);
 e.setDurable(async(action,payload)=>{
  if(action==='notes/jobs')return{jobs:list.map(j=>({...j}))};
  const job=list.find(j=>j.preview_id===payload.preview_id);if(!job)throw Error('JOB_NOT_FOUND');return{...job};
 });
 w.api=async(action,payload)=>{
  if(action==='notes/recovery-check'){e.calls.push({action,payload});if(check instanceof Error)throw check;return{preview_id:payload.preview_id,...check};}
  if(action==='notes/job-dismiss'){e.calls.push({action,payload});list=list.map(j=>j.preview_id===payload.preview_id?{...j,dismissed:true}:j);return{...list.find(j=>j.preview_id===payload.preview_id)};}
  return base(action,payload);
 };
 return {e,p,g:e.get,controller:e.context.scopeState.mask.controller,jobs:()=>list};
}
const writes=e=>e.calls.filter(c=>['notes/recover','notes/resume','notes/start-apply','notes/cancel'].includes(c.action));
(async()=>{
 const checks=[];
 {const {e,p,g,controller}=setup();e.emit('omniforge:workspace-rendered',{});await tick();
  assert.ok(e.calls.findIndex(c=>c.action==='notes/recovery-check')>e.calls.findIndex(c=>c.action==='notes/recovery-list'),'the read-only check runs after the recovery list, never alongside it');
  assert.equal(JSON.stringify(e.calls.find(c=>c.action==='notes/recovery-check').payload),JSON.stringify({preview_id:'p1'}));
  assert.equal(g(p+'notice-title').textContent,'이 작업은 더 이상 마무리하거나 되돌릴 수 없어요');
  const text=g(p+'notice').text();assert.match(text,/다른 작업으로 바뀌었어요/);assert.match(text,/파일은 자세히 보기의 위치에 그대로 있어요/);assert.match(text,/더보기 → 작업 기록에서 다시 볼 수 있어요/);
  assert.equal(g(p+'resume').hidden,true);assert.equal(g(p+'rollback').hidden,true);assert.equal(g(p+'recovery-ack').parentElement.hidden,true);
  assert.equal(g(p+'dismiss').hidden,false);assert.equal(g(p+'dismiss').disabled,false);
  const details=g(p+'notice-details').text();assert.match(details,/원래 위치: \/synthetic\/노트/);assert.match(details,/\/synthetic\/백업\/p1\/original/);assert.match(details,/RECOVERY_SOURCE_CHANGED/);assert.match(details,/RECOVERY_BACKUP_CHANGED/);
  assert.match(g(p+'state').textContent,/마무리·되돌리기 불가/);assert.match(g(p+'apply-reason').textContent,/이 작업 닫기/);
  checks.push('server check failing both ways: the card says it can no longer be finished or rolled back, keeps paths in details, offers only closing');
  await g(p+'dismiss').click();await tick();
  const dismiss=e.calls.filter(c=>c.action==='notes/job-dismiss');assert.equal(dismiss.length,1);assert.equal(JSON.stringify(dismiss[0].payload),JSON.stringify({preview_id:'p1',confirm:true}));
  assert.equal(writes(e).length,0,'closing never finishes, rolls back, resumes or starts work');
  assert.equal(controller.state.job,null);assert.equal(g(p+'notice').hidden,false);assert.equal(g(p+'notice-title').textContent,'멈춘 작업을 닫았어요');assert.match(g(p+'notice').text(),/지우거나 바꾸지 않았어요/);assert.match(g(p+'notice').text(),/"닫음"/);
  assert.equal(g('of-main-action').dataset.noteBlocked,'false');
  checks.push('closing calls only notes/job-dismiss once, detaches the job and unblocks the tab');
  controller.invalidate('x');await controller.restoreApply(true);await tick();
  assert.equal(controller.state.job,null,'a closed job is not reopened');assert.equal(e.calls.filter(c=>c.action==='notes/recovery-check').length,1);
  await controller.restoreApply();await tick();assert.equal(controller.state.job,null,'not by the manual restore either');
  checks.push('closed jobs are skipped by automatic and manual restore');}
 {const {e,p,g}=setup({records:[record({can_finish:false,can_rollback:false})]});e.emit('omniforge:workspace-rendered',{});await tick();
  assert.equal(g(p+'notice-title').textContent,'이 작업은 더 이상 마무리하거나 되돌릴 수 없어요');assert.equal(g(p+'dismiss').hidden,false);assert.equal(g(p+'resume').hidden,true);
  assert.equal(e.calls.filter(c=>c.action==='notes/recovery-check').length,0,'no check needed when the record already allows nothing');
  checks.push('recovery record allowing neither action is shown the same way');}
 {const {e,p,g}=setup({check:{state:'recovery_needed',finish:{ok:false,code:'NOTE_OPERATIONS_RECOVERY_SOURCE_CHANGED'},rollback:{ok:true,code:null}}});e.emit('omniforge:workspace-rendered',{});await tick();
  assert.match(g(p+'notice-title').textContent,/마지막 단계/);assert.equal(g(p+'dismiss').hidden,true);
  g(p+'recovery-ack').checked=true;g(p+'recovery-ack').change();assert.equal(g(p+'resume').disabled,true,'finish follows the failed check');assert.equal(g(p+'rollback').disabled,false);
  assert.match(g(p+'notice').text(),/되돌리기만 할 수 있습니다/);
  checks.push('a check that still allows rollback keeps the normal card and disables only finish');}
 {const {e,p,g}=setup({check:Object.assign(Error('NOTE_OPERATIONS_BUSY'),{code:'NOTE_OPERATIONS_BUSY'})});e.emit('omniforge:workspace-rendered',{});await tick();
  assert.match(g(p+'notice-title').textContent,/마지막 단계/);assert.equal(g(p+'dismiss').hidden,true);
  g(p+'recovery-ack').checked=true;g(p+'recovery-ack').change();assert.equal(g(p+'resume').disabled,false);assert.equal(g(p+'rollback').disabled,false);
  checks.push('a check that could not run never claims the job is unrecoverable');}
 {const {e,p,g}=setup({check:{state:'recovery_needed',finish:{ok:false,code:'NOTE_OPERATIONS_IO_ERROR'},rollback:{ok:false,code:'NOTE_OPERATIONS_IO_ERROR'}}});e.emit('omniforge:workspace-rendered',{});await tick();
  assert.match(g(p+'notice-title').textContent,/마지막 단계/,'an unreadable backup is not called unrecoverable');assert.equal(g(p+'dismiss').hidden,true);
  checks.push('a check that could not read the trees (IO error) never offers closing');}
 {const running=stopped({state:'running',phase:'committing',worker_active:true,resume_allowed:false,dismissed:true,error:''});
  const {e,g,controller}=setup({jobs:[running]});e.setDurable(async action=>action==='notes/jobs'?{jobs:[running]}:running);
  e.emit('omniforge:workspace-rendered',{});await tick(3);assert.equal(controller.state.job?.preview_id,'p1','a closed job that runs again is shown');assert.equal(controller.state.job.worker_active,true);controller.invalidate('x');
  checks.push('a closed job resumed later from the history is shown while it runs');}
 {const {e,p,g,controller}=setup({jobs:[stopped({dismissed:true})]});e.emit('omniforge:workspace-rendered',{});await tick();
  assert.equal(controller.state.job,null);assert.equal(g(p+'notice').hidden,true);assert.equal(e.calls.filter(c=>c.action==='notes/recovery-list').length,0);
  checks.push('a job closed earlier is not brought back when the tab opens');}
 // Mixed screen of the report: the right side shows a newer preview of another folder, the left side the old stopped job.
 {const {e,p,g,controller}=setup({batch:{input:'/synthetic/MD 변환 폴더',job:{id:'job2',state:'preview_ready',included_matches:30,excluded_matches:0}},jobs:[stopped({batch_job_id:'old'})]});
  e.emit('omniforge:workspace-rendered',{});await tick();
  assert.equal(controller.state.job,null,'old stopped job does not cover the newer screen');assert.equal(g('of-main-action').dataset.noteBlocked,'false');
  assert.equal(g(p+'notice').hidden,false);assert.equal(g(p+'notice-title').textContent,'다른 폴더에서 멈춘 작업이 있어요');assert.match(g(p+'notice').text(),/폴더 ‘노트’/);
  assert.equal(g(p+'parked-open').hidden,false);assert.equal(g(p+'resume').hidden,true);assert.equal(g(p+'rollback').hidden,true);assert.equal(g(p+'dismiss').hidden,true);
  assert.equal(writes(e).length,0);
  checks.push('a stopped job of another folder waits behind a small notice instead of mixing with the newer preview');
  await g(p+'parked-open').click();await tick();
  assert.equal(controller.state.job?.preview_id,'p1');assert.equal(g(p+'notice-title').textContent,'이 작업은 더 이상 마무리하거나 되돌릴 수 없어요');assert.equal(g(p+'parked-open').hidden,true);
  e.emit('omniforge:workspace-rendered',{});await tick();assert.equal(controller.state.job?.preview_id,'p1','a job the user opened stays open');
  checks.push('the user can still open the waiting job on purpose');}
 {const {e,p,g,controller}=setup({batch:{input:'',job:null}});e.emit('omniforge:workspace-rendered',{});await tick();
  assert.equal(controller.state.job?.preview_id,'p1','nothing newer on screen: the stopped job is shown');
  e.setBatch({input:'/synthetic/다른 폴더',job:{id:'job9',state:'preview_ready'}});e.emit('omniforge:workspace-rendered',{});await tick();
  assert.equal(controller.state.job,null);assert.equal(g(p+'notice-title').textContent,'다른 폴더에서 멈춘 작업이 있어요');
  checks.push('a newer preview that arrives after the tab opened also moves the old stopped job aside');}
 {const running=stopped({state:'running',phase:'staging',worker_active:true,cancel_allowed:true,resume_allowed:false,error:'',batch_job_id:'old'});
  const {e,p,g,controller}=setup({jobs:[running],batch:{input:'/synthetic/다른 폴더',job:{id:'job9',state:'preview_ready'}}});
  e.setDurable(async action=>action==='notes/jobs'?{jobs:[running]}:{...running,state:'completed',phase:'completed',worker_active:false,result:{output_root:'/synthetic/노트'}});
  e.emit('omniforge:workspace-rendered',{});await tick(3);
  assert.notEqual(g(p+'notice-title').textContent,'다른 폴더에서 멈춘 작업이 있어요','running work is always shown');assert.equal(controller.state.job?.preview_id,'p1');assert.equal(controller.state.job.worker_active,true);
  checks.push('a running job is never moved aside');}
 {const {model}=require(require('node:path').resolve(__dirname,'../src/omniforge/web_static/ux_flow.js'));
  const row=model.historyRow({tab:'mask',state:'interrupted',dismissed:true,created_at:'2026-10-19T13:00:00Z',input_root:'/synthetic/노트',processed:613,total:613});
  assert.match(row.title,/개인정보 가리기 · 중간에 멈춤 · 닫음$/);assert.doesNotMatch(model.historyRow({tab:'mask',state:'interrupted'}).title,/닫음/);
  checks.push('work history shows a closed job as 닫음');}
 console.log(JSON.stringify({passed:checks.length,checks,scope:'actual note UI with synthetic DOM/API; no files or server'}));
})().catch(e=>{console.error(e);process.exit(1)});
