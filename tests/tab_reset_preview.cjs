/* "이 탭 초기화" says it clears the preview (QA 2026-10-21, 2-4): the MD and privacy reset takes the preview off the screen
 * (job, matches, selection) while the folder stays and the job stays in the records for the reset undo.
 * Real invalidateBatch/detachPreview lines of workspace.js in a vm with a synthetic DOM; the full screen is in the
 * browser run. No server, files or network. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const base=path.resolve(process.argv[2]||path.join(__dirname,'../src/omniforge/web_static'));
const source=fs.readFileSync(path.join(base,'workspace.js'),'utf8'),notes=fs.readFileSync(path.join(base,'note_operations.js'),'utf8');
const line=p=>{const found=source.split('\n').find(s=>s.trim().startsWith(p));assert.ok(found,'workspace.js has '+p);return found;};
const el=()=>({hidden:false,value:''}),elements={};let rendered=0,cancelled=[];
const job={id:'a'.repeat(32),state:'preview_ready',included_matches:8};
const batches={md:{input:'/교사/노트',job,matches:[{id:'m1'},{id:'m2'}],saved:[],offset:100,epoch:3,pageRequest:1,timer:null,historyOnly:true,error:''},mask:{input:'/교사/상담',job:{...job,id:'b'.repeat(32)},matches:[{id:'x'}],saved:[],offset:0,epoch:1,pageRequest:0,timer:null,error:''}};
// 4단위: key md names ②, so detaching under the old key empties the ② batch (batches.mask); the md batch is a record only.
const ctx={batches,current:()=>batches.mask,locked:b=>!!b.busy,$:id=>elements[id]??=el(),md:async(action,body)=>{cancelled.push([action,body]);},resetResultsScroll(){},renderBatch(){rendered++;},controls(){},clearTimeout(){},Error};
vm.createContext(ctx);
vm.runInContext(line('function invalidateBatch(')+'\nglobalThis.w={'+line('detachPreview:')+'};',ctx);
const checks=[];
ctx.w.detachPreview('md','이 탭을 초기화했어요 · 미리보기를 지웠어요. 폴더는 그대로예요.');
const b=batches.mask;
assert.equal(b.job,null,'the preview job leaves the screen');assert.deepEqual([...b.matches],[]);assert.equal(b.offset,0);assert.equal(b.historyOnly,false);
assert.equal(b.input,'/교사/상담','the folder stays');assert.match(b.error,/미리보기를 지웠어요/);assert.equal(rendered,1);
assert.deepEqual(cancelled,[],'a finished preview is not cancelled on the server: it stays in the records for the undo');
assert.equal(batches.md.job.id,'a'.repeat(32),'the old md batch is a record only and is not touched');
checks.push('② reset under the old md key: preview, matches and selection leave the screen; folder and server record stay');
batches.mask.job={...job,id:'c'.repeat(32)};batches.mask.busy=true;assert.throws(()=>ctx.w.detachPreview('mask','x'),/WORKER_ALREADY_ACTIVE/);assert.ok(batches.mask.job,'running work is never detached');
checks.push('running work is never detached');
// The step-card reset of both note tabs goes through it (the shared reset undo brings the job back by its id).
const reset=notes.split('\n').find(s=>s.trim().startsWith('reset:async options=>{w.resetInputs({full:true'));
assert.ok(reset&&reset.includes('w.detachPreview(tab,'),'MD/privacy "이 탭 초기화" detaches the preview');
assert.ok(notes.includes("resetRestore:async snap=>{w.restoreStepSettings(tab,snap.settings)")&&notes.includes('restoreBatchPreview(tab,snap.ref.jobId,snap.folder)'),'undo of the reset asks the server for the same preview again');
checks.push('MD and privacy tab reset use it; the reset undo restores the preview from the server');
console.log(JSON.stringify({passed:checks.length,checks,scope:'workspace.js invalidateBatch/detachPreview in a vm; note_operations.js wiring'}));
