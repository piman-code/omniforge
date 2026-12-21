const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync(require('node:path').join(__dirname,'../src/omniforge/web_static/workspace.js'),'utf8');
const calls=[],b={job:{id:'a'.repeat(32),state:'cancelled',resume_allowed:true,resume_phase:'preview',worker_active:false},epoch:3,busy:false,historyOnly:true};
const ctx={ACTIVE:new Set(['queued','reading','validating','applying']),state:{workTab:'mask',mode:'replace'},batches:{mask:b,md:{}},current:()=>b,controls(){},renderBatch(){},readable:e=>String(e),setNotice:(b,t)=>b.error=t,store:(k,v)=>calls.push(['store',k,v]),md:async(op,data)=>{calls.push([op,data]);return {...b.job,state:'reading',resume_allowed:false,worker_active:true};},refreshBatch:async(...args)=>calls.push(['refresh',args[1],args[2]])};
vm.createContext(ctx);
vm.runInContext(source.slice(source.indexOf('  function locked('),source.indexOf('  function batchSnapshot(')),ctx);
vm.runInContext(source.slice(source.indexOf('  async function resumeBatch('),source.indexOf('  async function previewBatch(')),ctx);
(async()=>{assert.equal(ctx.batchActionLabel(b),'이어서 확인');b.job.resume_phase='apply';assert.equal(ctx.batchActionLabel(b),'이어서 저장');b.job.cancel_pending=true;assert.equal(ctx.resumableBatch(b),false);assert.equal(ctx.locked(b),true);assert.equal(ctx.batchActionLabel(b),'중단 중…');b.job.cancel_pending=false;b.job.worker_active=true;assert.equal(ctx.resumableBatch(b),false);b.job.worker_active=false;await ctx.resumeBatch();assert.equal(calls[0][0],'resume');assert.equal(calls[0][1].job_id,'a'.repeat(32));assert.deepEqual(Object.keys(calls[0][1]),['job_id']);assert.equal(b.historyOnly,false);assert.equal(b.busy,false);assert.equal(b.job.id,'a'.repeat(32));assert.equal(ctx.locked(b),true);console.log('PASS resume same job, preview/apply labels, pending lock, history recovery');})().catch(e=>{console.error(e);process.exitCode=1;});

// Restoring an inspected preview must not confuse resumability with editability.
const restoreCtx={b:{},value:{resume_allowed:false,preview_editable:true}};vm.createContext(restoreCtx);
const restoreAssignment=source.match(/b\.historyOnly=\!\(value\.resume_allowed===true\|\|value\.preview_editable===true\);/);assert.ok(restoreAssignment);vm.runInContext(restoreAssignment[0],restoreCtx);assert.equal(restoreCtx.b.historyOnly,false);
restoreCtx.value={resume_allowed:false,preview_editable:false};vm.runInContext(restoreAssignment[0],restoreCtx);assert.equal(restoreCtx.b.historyOnly,true);
vm.runInContext(source.split('\n').find(line=>line.includes('function refreshBatchEditability(')),restoreCtx);
const restored={historyOnly:true,error:'old hold'};restoreCtx.refreshBatchEditability(restored,{preview_editable:true});assert.equal(restored.historyOnly,false);assert.equal(restored.error,'');
restoreCtx.refreshBatchEditability(restored,{resume_allowed:false,preview_editable:false,resume_blocked_reason:'MD_BATCH_NOTE_APPLY_PENDING'});assert.equal(restored.historyOnly,true);
restoreCtx.refreshBatchEditability(restored,{resume_allowed:true,preview_editable:true});assert.equal(restored.historyOnly,false);
const reset={historyOnly:true,resumeSuppressed:true,error:'user reset'};restoreCtx.refreshBatchEditability(reset,{preview_editable:true,resume_allowed:true});assert.equal(reset.historyOnly,true);assert.equal(reset.error,'user reset');
assert.ok(source.includes('value.batch_job_id!==b.job.id||b.resumeSuppressed'));console.log('PASS restored preview editable, pending apply locked then released, explicit reset preserved; no write or automatic resume');
