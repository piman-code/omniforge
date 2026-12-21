const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path'),{env}=require('./note_receipt_refresh.cjs');
// MD batch tab: originals are the visible default (backup on), copy/ZIP stay one click away, and labels follow the choice.
const base=path.resolve(__dirname,'../src/omniforge/web_static'),workspace=fs.readFileSync(path.join(base,'workspace.js'),'utf8');
const tick=async(n=6)=>{for(let i=0;i<n;i++)await new Promise(r=>setTimeout(r,2));};
(async()=>{
 const checks=[];
 {const ctx={structuredClone,Promise,document:{addEventListener(){}}};vm.createContext(ctx);
  vm.runInContext(workspace.split('\n').filter(s=>/^\s*const batch=\(\)=>/.test(s)||/^\s*const batches=/.test(s)||/^\s*function saveLabel\(b\)/.test(s)).join('\n')+';globalThis.out={batches,saveLabel};',ctx);
  const {batches,saveLabel}=ctx.out;assert.equal(batches.md.saveMode,'original');assert.equal(batches.mask.saveMode,'original');
  assert.equal(saveLabel(batches.md),'원본에 적용');assert.equal(saveLabel({saveMode:'copy'}),'새 사본 폴더에 저장');
  assert.match(workspace,/Object\.assign\(b,batch\(\),\{epoch,pageRequest,saveMode:'original',/);
  assert.ok(workspace.includes("b.saveMode==='original'?'선택한 항목 원본에 적용하기':b.saveMode==='zip'?'선택한 항목 ZIP으로 저장하기':'선택한 항목 사본으로 저장하기'"));
  assert.ok(workspace.includes("$('of-save-options').hidden=state.workTab!=='mask';"));
  checks.push('MD batch defaults to originals on load and on new work; bottom labels match original/copy/ZIP; hidden dialog button is mask-only');}
 {const e=env(),g=e.get,p='of-md-name-plan-',w=e.context.window.OmniForgeWorkspaceTools,modes=[];
  w.setBatchSaveMode=(tab,value)=>{modes.push([tab,value]);e.setBatch({saveMode:value});};
  e.setTab('md');e.setBatch({saveMode:'original'});e.emit('omniforge:workspace-rendered',{});await tick();
  assert.equal(g('of-md-save-choice').hidden,false);assert.equal(g('of-md-save-original').checked,true);assert.equal(g('of-md-save-copy').checked,false);
  assert.equal(g('of-md-save-mode').value,'replace');assert.equal(g('of-md-save-mode').parentElement.hidden,true);
  assert.equal(g('of-md-create-backup').checked,true);assert.equal(g('of-md-create-backup').parentElement.hidden,false);assert.equal(g('of-md-save-settings').hidden,true);
  assert.equal(g(p+'actions').hidden,false);assert.equal(g(p+'preview').textContent,'적용할 변경 후보 확인');assert.equal(g(p+'apply').textContent,'선택한 항목 원본에 적용하기');
  checks.push('MD tab shows original/copy on screen with original selected and backup on');
  await g(p+'preview').click();const plan=e.calls.filter(c=>c.action==='notes/rename-preview').at(-1).payload;
  assert.deepEqual({save_mode:plan.save_mode,create_backup:plan.create_backup,include_body:plan.include_body,include_filenames:plan.include_filenames},{save_mode:'replace',create_backup:true,include_body:true,include_filenames:false});
  await g(p+'review').click();assert.equal(g(p+'apply').disabled,true);assert.equal(g(p+'replace-confirm').parentElement.hidden,false);
  g(p+'references').checked=true;g(p+'references').change();assert.equal(g(p+'apply').disabled,true,'original apply needs the replace confirmation too');
  g(p+'replace-confirm').checked=true;g(p+'replace-confirm').change();assert.equal(g(p+'apply').disabled,false);await g(p+'apply').click();
  const start=e.calls.filter(c=>c.action==='notes/start-apply').at(-1).payload;assert.equal(start.confirm_replace,true);assert.equal(start.create_backup,true);assert.equal('output_root' in start,false);
  checks.push('original apply runs preview → review → two confirmations → start-apply with backup and no copy folder');
  g('of-md-save-copy').checked=true;g('of-md-save-original').checked=false;g('of-md-save-copy').change();e.emit('omniforge:workspace-rendered',{});await tick();
  assert.deepEqual(modes.at(-1),['md','copy']);assert.equal(g('of-md-save-mode').value,'copy');assert.equal(g('of-md-save-copy').checked,true);
  assert.equal(g('of-md-create-backup').parentElement.hidden,true);assert.equal(g('of-md-save-settings').hidden,false);assert.equal(g(p+'actions').hidden,false,'copy body-only uses the chosen-folder copy path, never the same-folder batch copy');
  assert.match(g('of-md-save-copy-hint').textContent,/고른 폴더 안 새 사본 폴더/);
  {const c=e.context.scopeState.md.controller;await g(p+'preview').click();const copyPlan=e.calls.filter(x=>x.action==='notes/rename-preview').at(-1).payload;assert.equal(copyPlan.save_mode,'copy');assert.equal('create_backup' in copyPlan,false);
   await g(p+'review').click();g(p+'references').checked=true;g(p+'references').change();assert.equal(g(p+'apply').textContent,'선택한 항목 사본으로 저장하기');
   g(p+'output').value='';c.sync();assert.equal(g(p+'apply').disabled,true,'a copy needs the chosen parent folder');
   g(p+'output').value='/synthetic/사본 위치';c.sync();assert.equal(g(p+'apply').disabled,false);await g(p+'apply').click();
   const copyStart=e.calls.filter(x=>x.action==='notes/start-apply').at(-1).payload;assert.equal(copyStart.output_root,'/synthetic/사본 위치');assert.equal('confirm_replace' in copyStart,false);}
  e.setBatch({saveMode:'zip'});e.emit('omniforge:workspace-rendered',{});assert.equal(g('of-md-save-copy').checked,true);assert.match(g('of-md-save-copy-hint').textContent,/ZIP/);
  g('of-md-save-original').checked=true;g('of-md-save-original').change();e.emit('omniforge:workspace-rendered',{});assert.deepEqual(modes.at(-1),['md','original']);assert.equal(g('of-md-save-mode').value,'replace');assert.equal(g('of-md-create-backup').checked,true);
  checks.push('copy runs preview → review → start-apply into the chosen parent folder; ZIP stays selectable; switching back restores original with backup');
  g('of-md-operation').value='find';e.emit('omniforge:workspace-rendered',{});assert.equal(g('of-md-save-choice').hidden,true);assert.equal(g(p+'actions').hidden,true);
  g('of-md-operation').value='replace';e.emit('omniforge:workspace-rendered',{});assert.equal(g('of-md-save-choice').hidden,false);
  checks.push('find-only hides the save choice because nothing is written');
  {const c=e.context.scopeState.md.controller;await g(p+'preview').click();assert.ok(c.state.plan);e.setBatch({saveMode:'copy'});e.emit('omniforge:workspace-rendered',{});
   assert.equal(g('of-md-save-mode').value,'copy');assert.equal(c.state.plan,null,'dialog change drops candidates prepared for originals');
   e.setBatch({saveMode:'original'});e.emit('omniforge:workspace-rendered',{});assert.equal(g('of-md-save-mode').value,'replace');}
  checks.push('changing the mode in the copy/ZIP dialog resyncs the on-screen choice and discards stale candidates');

  e.setBatch({locked:true});e.emit('omniforge:workspace-rendered',{});for(const id of ['of-md-save-original','of-md-save-copy','of-md-save-settings'])assert.equal(g(id).disabled,true);
  checks.push('save choice locks while a scan or save is running');}
 {const e=env(),g=e.get;e.setTab('md');e.setBatch({saveMode:'original'});e.context.scopeState.md.mode.value='copy';
  e.emit('omniforge:workspace-context-changed',{tab:'md',cause:'new'});assert.equal(g('of-md-save-mode').value,'replace');assert.equal(g('of-md-create-backup').checked,true);
  e.setBatch({saveMode:'copy'});g('of-md-save-mode').value='copy';e.emit('omniforge:workspace-context-changed',{tab:'md',cause:'reset'});assert.equal(g('of-md-save-mode').value,'copy');
  checks.push('new work returns MD to original with backup; input reset keeps the chosen save mode');}
 {const e=env(true),g=e.get;e.setTab('md');e.setBatch({saveMode:'original'});e.setRecords([{preview_id:'p1',state:'recovery_needed',source_root:'/synthetic/노트',backup_root:'/synthetic/백업',create_backup:true,can_finish:true,can_rollback:true}]);
  e.setDurable(async action=>action==='notes/jobs'?{jobs:[{preview_id:'p1',batch_kind:'md',batch_job_id:'job1',state:'interrupted',phase:'committing',worker_active:false,resume_allowed:true,save_mode:'replace',input_root:'/synthetic/노트',options:{include_body:true}}]}:{preview_id:'p1',batch_kind:'md',state:'interrupted',phase:'committing',worker_active:false,resume_allowed:true,save_mode:'replace'});
  e.emit('omniforge:workspace-rendered',{});await tick();assert.equal(g('of-md-name-plan-notice').hidden,false);
  for(const id of ['of-md-save-original','of-md-save-copy','of-md-scope-body','of-md-create-backup'])assert.equal(g(id).disabled,true,id);
  checks.push('a replacement stopped in its final step locks the save choice so the finish/rollback card cannot be cleared by accident');}
 {const e=env(),g=e.get,p='of-md-name-plan-',w=e.context.window.OmniForgeWorkspaceTools,api=w.api,seen=[];e.setTab('md');e.setBatch({saveMode:'original'});e.emit('omniforge:workspace-rendered',{});await tick();
  w.api=async(action,payload)=>{if(action==='notes/rename-preview'){const x=Error('NOTE_OPERATIONS_TREE_FILE_APP_LINKED');x.code=x.message;throw x;}if(action==='notes/legacy-copy-links'){seen.push(payload);return payload.release?{released:1,app_linked:[],other_linked:0}:{app_linked:['수업/수업계획_사본.md'],other_linked:0};}return api(action,payload);};
  await g(p+'preview').click();assert.match(g(p+'state').textContent,/이전 버전 앱이 만든 MD 사본/);assert.equal(g(p+'relink').hidden,false);
  await g(p+'relink-check').click();assert.equal(JSON.stringify(seen),JSON.stringify([{job_id:'job1'}]),'checking only lists; nothing is released yet');assert.match(g(p+'relink').text(),/수업계획_사본\.md/);
  await g(p+'relink-confirm').click();assert.equal(JSON.stringify(seen[1]),JSON.stringify({job_id:'job1',release:true,confirm:true}));assert.match(g(p+'relink').text(),/1개 사본의 연결을 풀었어요/);
  w.api=api;await g(p+'preview').click();assert.equal(g(p+'relink').hidden,true);
  checks.push('a folder holding earlier-version linked copies explains why and releases only after an explicit second click');}
 {const e=env(),g=e.get,p='of-md-name-plan-';e.setTab('md');e.setBatch({saveMode:'copy'});e.emit('omniforge:workspace-rendered',{});await tick();assert.equal(g(p+'actions').hidden,false);
  e.setBatch({job:{id:'old',state:'completed',path:'/synthetic/이전 사본',included_matches:1,excluded_matches:0}});e.emit('omniforge:workspace-rendered',{});assert.equal(g(p+'actions').hidden,true,'an earlier same-folder copy job keeps its own [결과 폴더 열기]');
  checks.push('a finished earlier batch copy keeps the result-folder button instead of the new copy flow');}
 console.log(JSON.stringify({passed:checks.length,checks,scope:'actual workspace.js/note_operations.js handlers with synthetic DOM and API; browser capture in fixtures/render_md_apply_ui.cjs'},null,2));
})().catch(e=>{console.error(e);process.exit(1);});
