/* Structure tab: every folder change is settled in one place (QA 2026-10-21, 1-2). A saved structure job brought back
 * on opening the tab (or after the app reopens), then a new folder by a picker, a typed path, a finished tab's relay
 * or undo: the attachment base the server recorded for the old folder and the old job's options (안내 노트, 외부 첨부
 * 제외) must not ride along into the new folder's preview (NOTE_OPERATIONS_DEPENDENCY_ROOT_NOT_ANCESTOR, silent
 * guide notes). A base the user chose and still holds the folder stays. Real note_operations.js and step_common.js
 * model in the synthetic DOM of note_mask_ui.cjs; no server, files or network. */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=path.resolve(process.argv[2]||path.join(__dirname,'../src/omniforge/web_static'));
const common=require(path.join(base,'step_common.js'));
let src=fs.readFileSync(__dirname+'/note_mask_ui.cjs','utf8')
 .replace("for(const id of ['of-local-links-options',","for(const id of ['of-links-options','of-local-links-options',")
 .replace("change(){this.onchange?.();","dispatchEvent(e){for(const f of this.listeners[e.type]||[])f(e);}change(){this.onchange?.();")
 .replace("window:{OmniForgeWorkspaceTools:w}","window:{OmniForgeWorkspaceTools:w,OmniForgeStepCommon:globalThis.__structureStepCommon}")
 .replace("Option,CustomEvent:","Option,Event:class{constructor(type){this.type=type}},CustomEvent:");
if(process.argv[2])src=src.replace("require('node:path').resolve(__dirname,'../src/omniforge/web_static')",JSON.stringify(base));
const make=new Function('require','__dirname',src.slice(0,src.indexOf('(async()=>'))+';return env;')(require,__dirname);
const tick=()=>new Promise(r=>setTimeout(r,0));
const plan={preview_id:'scan',fingerprint:'f',candidate_count:0,reason_counts:{},candidates:[],full_folder_copy:true,coverage:{total_documents:1,analyzed_documents:1}};
const OLD='/교사/2학기/노트';
// What the server returns for the structure job finished earlier (it records the folder itself as the base).
const savedJob={scan_job_id:'old',state:'completed',phase:'ready',checked_documents:3,total_documents:3,worker_active:false,resume_allowed:false,
 options:{root:OLD,dependency_root:OLD,parent_guidance:true,skip_external_assets:true},result:plan};
function setup({saved=true}={}){
 const adapters={};
 globalThis.__structureStepCommon={model:common.model,register:(tab,a)=>{adapters[tab]=a;return {touch(){}};},adjusted:()=>true,touch(){}};
 const e=make(),g=e.get,calls=[];e.setTab('links');e.context.setTimeout=setTimeout;
 e.context.window.OmniForgeWorkspaceTools.api=async(action,payload)=>{calls.push({action,payload});
  if(action==='notes/structure-jobs')return{jobs:saved?[savedJob]:[]};
  if(action==='notes/structure-status')return payload.scan_job_id==='old'?savedJob:{...savedJob,scan_job_id:payload.scan_job_id,options:{root:payload.root}};
  if(action==='notes/structure-start')return{scan_job_id:'new',state:'completed',phase:'ready',checked_documents:1,total_documents:1,worker_active:false,options:{root:payload.root,dependency_root:payload.dependency_root||payload.root,parent_guidance:payload.parent_guidance,skip_external_assets:payload.skip_external_assets},result:plan};
  if(action==='notes/recovery-list')return{records:[]};
  throw Error(action);
 };
 const root=g('of-links-root');root.value='';
 return {e,g,calls,adapters,root,dep:g('of-links-dependency-root'),guide:g('of-links-parent-guide'),skip:g('of-links-skip-external-assets')};
}
async function openTab(t){t.e.emit('omniforge:workspace-rendered',{});for(let i=0;i<20;i++)await tick();}
// A picker, drop or the path entry sets the field and fires input; a typed path counts on change.
function choose(t,folder){t.root.value=folder;t.root.dispatchEvent({type:'input'});t.root.change();}
async function preview(t){await t.g('of-link-plan-preview').click();for(let i=0;i<10;i++)await tick();return t.calls.filter(x=>x.action==='notes/structure-start').at(-1)?.payload;}
(async()=>{
 const checks=[];
 // Reopened app: the saved job comes back as it was. Its base equals its folder, so it is shown as the default (empty).
 {const t=setup();await openTab(t);
  assert.equal(t.root.value,OLD);assert.equal(t.guide.checked,true);assert.equal(t.skip.checked,true);
  assert.equal(t.dep.value,'','a base the server filled in with the folder itself is the default, not a user choice');
  // [고치기] → a folder inside the old one: the old folder must not stay the hidden attachment base.
  choose(t,OLD+'/상담');const sent=await preview(t);
  assert.equal(sent.root,OLD+'/상담');assert.equal('dependency_root' in sent,false,'no old base rides along');
  assert.equal(sent.parent_guidance,false,'the old job\'s guide-note option stays with the old job');assert.equal(sent.skip_external_assets,true,'back to the default');
  checks.push('reopened app → new folder inside the old one: no old attachment base, old job options back to default');}
 // Same, but an unrelated folder (the QA failure: DEPENDENCY_ROOT_NOT_ANCESTOR).
 {const t=setup();await openTab(t);choose(t,'/교사/다른 학교/노트B');const sent=await preview(t);
  assert.equal('dependency_root' in sent,false);assert.equal(sent.parent_guidance,false);
  checks.push('reopened app → unrelated folder: preview carries no old base');}
 // A folder chosen for new work before the tab finished opening (a finished tab's "이 결과로 구조 정리하기"):
 // the saved job may not put its own folder and options back over it.
 {const t=setup();choose(t,'/교사/MD 결과/노트C');await openTab(t);
  assert.equal(t.root.value,'/교사/MD 결과/노트C','the relayed folder stays');assert.equal(t.guide.checked,false);
  const sent=await preview(t);assert.equal(sent.root,'/교사/MD 결과/노트C');assert.equal('dependency_root' in sent,false);assert.equal(sent.parent_guidance,false);
  checks.push('relay into the tab: the saved job never replaces the chosen folder or brings its options');}
 // A scan finished on this screen: changing the folder afterwards starts clean too (the finished job keeps its options).
 {const t=setup({saved:false});await openTab(t);choose(t,OLD);t.guide.checked=true;t.guide.change();
  let sent=await preview(t);assert.equal(sent.parent_guidance,true,'the user\'s own choice is sent');assert.equal(t.dep.value,'');
  choose(t,'/교사/다른 학교/노트B');sent=await preview(t);assert.equal('dependency_root' in sent,false);assert.equal(sent.parent_guidance,false);
  checks.push('after a finished scan, a new folder drops the finished job\'s options and base');}
 // A base the user chose stays while it still holds the new folder; one that does not goes back to the folder itself.
 {const t=setup({saved:false});await openTab(t);choose(t,'/교사/2학기/노트');t.dep.value='/교사/2학기';for(const f of t.dep.listeners.input||[])f();t.guide.checked=true;t.guide.change();
  choose(t,'/교사/2학기/수업');let sent=await preview(t);assert.equal(sent.dependency_root,'/교사/2학기','a real parent base is kept');
  t.dep.value='/교사/2학기';for(const f of t.dep.listeners.input||[])f();
  choose(t,'/교사/다른 학교/노트B');sent=await preview(t);assert.equal('dependency_root' in sent,false,'a base that no longer holds the folder is dropped');
  checks.push('user-chosen attachment base: kept while it holds the folder, dropped otherwise');}
 // Undo of a folder change puts the old folder, its base and the old job's options back together.
 {const t=setup();await openTab(t);const a=t.adapters.links;assert.ok(a,'structure tab registers with the shared step tools');
  const before=a.capture();choose(t,'/교사/다른 학교/노트B');const after=a.capture();
  assert.equal(after.adjusted,'options','the undo bar learns what the folder change reset');
  await a.restore({kind:'folder',tab:'links',folder:before.folder,ref:{scanJobId:''},settings:before.settings,adjusted:after.adjusted});
  assert.equal(t.root.value,OLD);assert.equal(t.guide.checked,true);assert.equal(t.skip.checked,true);
  choose(t,'/교사/다른 학교/노트B');const sent=await preview(t);assert.equal(sent.parent_guidance,false,'after undo, the next change settles again');assert.equal('dependency_root' in sent,false);
  checks.push('undo restores folder, base and old options; the next change is settled again');}
 // A drop or the path entry while the cursor is still in the folder field is a folder change too.
 {const t=setup();await openTab(t);t.e.context.document.activeElement=t.root;t.adapters.links.choose('/교사/다른 학교/노트B');
  assert.equal(t.guide.checked,false,'settled although the field has focus');const sent=await preview(t);assert.equal(sent.root,'/교사/다른 학교/노트B');assert.equal('dependency_root' in sent,false);
  checks.push('a folder set while the field has focus (drop, path entry) is settled the same way');}
 // A job saved with 외부 첨부 제외 off comes back as it was; a new folder starts from the recommended default (on).
 {const kept={...savedJob.options};Object.assign(savedJob.options,{parent_guidance:false,skip_external_assets:false});
  const t=setup();await openTab(t);assert.equal(t.skip.checked,false);
  choose(t,'/교사/다른 학교/노트D');const sent=await preview(t);assert.equal(sent.skip_external_assets,true);
  savedJob.options=kept;checks.push('old job without 외부 첨부 제외 → new folder starts from the recommended default');}
 console.log(JSON.stringify({passed:checks.length,checks,scope:'real note_operations.js and step_common.js model; synthetic DOM and API'}));
})().catch(error=>{console.error(error);process.exitCode=1;});
