const fs=require('node:fs'),assert=require('node:assert/strict');
// Same synthetic DOM as note_mask_ui.cjs, plus the structure left card so the step cards install.
const src=fs.readFileSync(__dirname+'/note_mask_ui.cjs','utf8').replace("for(const id of ['of-local-links-options',","for(const id of ['of-links-options','of-local-links-options',");
const make=new Function('require','__dirname',src.slice(0,src.indexOf('(async()=>'))+';return env;')(require,__dirname);
const candidates=[
 {id:'a',path:'수업/개요.md',target:'수업/개요.md',links:['수업/활동'],reason:'existing_link',evidence:[],before:'# 개요\n',after:'# 개요\n\n\n- [[수업/활동]]\n',addition:'\n\n- [[수업/활동]]\n',selectable:true},
 {id:'b',path:'수업/개요.md',target:'수업/개요.md',links:['수업/평가'],reason:'existing_link',evidence:[],before:'# 개요\n',after:'# 개요\n\n\n- [[수업/평가]]\n',addition:'\n\n- [[수업/평가]]\n',selectable:true},
 {id:'c',path:'수업/활동.md',target:'수업/활동.md',links:['수업/평가'],reason:'same_folder_heading',evidence:['메모'],before:'# 활동\n',after:'# 활동\n\n\n- [[수업/평가]]\n',addition:'\n\n- [[수업/평가]]\n',selectable:true},
 {id:'g',path:'안내.md',target:'안내.md',links:['수업/개요','수업/활동'],reason:'parent_guidance_new',evidence:[],before:'',after:'# 하위 폴더 노트 안내\n\n- [[수업/개요]]\n- [[수업/활동]]\n',addition:'# 하위 폴더 노트 안내\n\n- [[수업/개요]]\n- [[수업/활동]]\n',selectable:true,new_file:true}];
const plan={preview_id:'scan',fingerprint:'f',candidate_count:4,reason_counts:{existing_link:2,same_folder_heading:1,parent_guidance_new:1},candidates,full_folder_copy:true,coverage:{total_documents:3,analyzed_documents:3}};
function setup(applyResult){
 const e=make(),calls=[];e.setTab('links');e.context.setTimeout=setTimeout;
 e.context.window.OmniForgeWorkspaceTools.api=async(action,payload)=>{calls.push({action,payload});
  if(action==='notes/structure-start')return{scan_job_id:'scan',state:'completed',phase:'ready',checked_documents:3,total_documents:3,worker_active:false,options:{root:'/synthetic'},result:plan};
  if(action==='notes/review'){const skip=new Set(payload.excluded_reasons||[]),omit=new Set(payload.excluded_ids||[]);const chosen=candidates.filter(x=>!skip.has(x.reason)&&!omit.has(x.id));return{selection_fingerprint:'s',selected_candidate_count:chosen.length,candidates:chosen};}
  if(action==='notes/structure-start-apply')return applyResult(payload);
  if(action==='notes/structure-status'||action==='notes/structure-resume')return applyResult(payload);
  if(action==='notes/recovery-list')return{records:[]};
  throw Error(action);
 };
 return {e,g:e.get,calls,c:e.context.localState};
}
const p='of-link-plan-',shown=(g,id)=>!g(id).hidden;
const primaries=g=>['of-link-plan-preview','of-links-step-next-1','of-link-plan-review','of-link-plan-resume','of-link-plan-apply','of-links-retry','of-links-recheck','of-links-show-recovery','of-links-new-work','of-link-plan-stop'].filter(id=>g(id)?.dataset.stepPrimary==='true');
const states=g=>[1,2,3].map(k=>g('of-links-step-'+k).dataset.state).join(',');
const replaceDone=payload=>({scan_job_id:'scan',save_mode:payload?.save_mode||'replace',state:'completed',phase:'completed',worker_active:false,resume_allowed:false,transaction_pending:false,result:{state:'completed',save_mode:'replace',output_root:'/synthetic',original_backed_up:true,backup:{path:'/backups/x/original',registered:true},documents:[{path:'수업/개요.md'},{path:'안내.md'}],link_count:3,new_documents:1}});
(async()=>{
 const checks=[];
 {const {g,calls,c}=setup(replaceDone);
  assert.ok(g('of-links-steps'));assert.equal(states(g),'now,later,later');assert.deepEqual(primaries(g),['of-link-plan-preview']);assert.equal(g(p+'preview').parentElement,g('of-links-step-1-actions'));
  for(const id of ['review','apply'])assert.equal(shown(g,p+id),false,id);assert.equal(g(p+'steps').hidden,true);assert.equal(g(p+'actions').hidden,true);
  checks.push('step 1: the three cards install in the left card; only [관련 노트 후보 보기] is primary');
  await g(p+'preview').click();
  assert.equal(states(g),'done,now,later');assert.equal(g(p+'review').textContent,'다음: 원본에 적용하기 (3개 링크)');assert.deepEqual(primaries(g),['of-link-plan-review']);assert.equal(g(p+'review').parentElement,g('of-links-step-2-actions'));
  assert.equal(g(p+'kinds').parentElement,g('of-links-step-2-body').children[0]);assert.equal(g(p+'same-title').checked,false);assert.equal(g(p+'kind-link').checked,true);assert.equal(g(p+'kind-guide').checked,true);
  const weak=g(p+'candidates').querySelectorAll('input').find(x=>x['aria-label']==='수업/활동에 [[수업/평가]] 추가');assert.equal(weak.checked,false);assert.equal(weak.disabled,true);assert.equal(c.state.scanAll,true);
  checks.push('step 2: evidence kinds sit in card 2; same-title starts off; next button names the original apply and link count');
  await g(p+'review').click();let review=calls.find(x=>x.action==='notes/review').payload;assert.deepEqual(Array.from(review.selected_ids),['*']);assert.deepEqual(Array.from(review.excluded_reasons),['same_folder_heading']);
  assert.equal(states(g),'done,done,now');assert.equal(g(p+'apply').textContent,'원본에 적용하기 (3개 링크)');assert.equal(g(p+'apply').parentElement,g('of-links-step-3-actions'));assert.deepEqual(primaries(g),['of-link-plan-apply']);
  assert.equal(g('of-links-save-original').checked,true);assert.equal(g('of-links-create-backup').checked,true);assert.equal(g(p+'output').parentElement.parentElement.hidden,true);
  assert.equal(g(p+'apply').disabled,true);assert.equal(g(p+'replace-confirm').parentElement.hidden,true);const confirm=g(p+'references').parentElement.children[1];assert.match(confirm.textContent,/원본 노트 끝에 바로 더한다.*백업해 둬요/);
  checks.push('step 3: original apply with backup is the default; one confirmation gates [원본에 적용하기 (N개 링크)]; no copy folder');
  g(p+'references').checked=true;g(p+'references').change();assert.equal(g(p+'apply').disabled,false);
  g('of-links-create-backup').checked=false;g('of-links-create-backup').onchange();assert.equal(g(p+'references').checked,false);assert.match(confirm.textContent,/백업은 만들지 않아요/);assert.equal(g(p+'apply').disabled,true);
  g('of-links-create-backup').checked=true;g('of-links-create-backup').onchange();
  checks.push('changing the backup choice clears the confirmation and rewrites it');
  g(p+'references').checked=true;g(p+'references').change();await g(p+'apply').click();
  const apply=calls.find(x=>x.action==='notes/structure-start-apply').payload;assert.equal(apply.save_mode,'replace');assert.equal(apply.confirm_replace,true);assert.equal(apply.create_backup,true);assert.equal('output_root' in apply,false);assert.deepEqual(Array.from(apply.excluded_reasons),['same_folder_heading']);
  assert.equal(c.state.complete,true);assert.equal(states(g),'done,done,done');assert.match(g('of-links-step-state').text(),/원본에 링크 3개를 더했어요/);assert.match(g('of-links-step-state').text(),/되돌리기 기록에서 이 시점으로/);assert.equal(shown(g,'of-links-show-recovery'),true);assert.deepEqual(primaries(g),[]);
  assert.match(g(p+'receipt').text(),/원본에 적용 완료/);assert.match(g(p+'receipt').text(),/\/backups\/x\/original/);
  checks.push('apply sends save_mode=replace with confirm and backup, never a copy path; done card names the restore point');
 }
 {const {g,calls}=setup(replaceDone);await g(p+'preview').click();
  g(p+'kind-guide').checked=false;g(p+'kind-guide').change();assert.equal(g(p+'review').textContent,'다음: 원본에 적용하기 (2개 링크)');await g(p+'review').click();
  assert.deepEqual(Array.from(calls.find(x=>x.action==='notes/review').payload.excluded_reasons).sort(),['parent_guidance','parent_guidance_new','same_folder_heading']);
  checks.push('a kind chip leaves out every reason of that kind');
  g('of-links-step-2-fix').click();assert.equal(states(g),'done,now,later');assert.equal(shown(g,p+'review'),true);
  checks.push('[고치기] on card 2 returns from step 3 to the candidates');
  g('of-links-save-copy').checked=true;g('of-links-save-copy').onchange();await g(p+'review').click();
  assert.equal(g(p+'apply').textContent,'사본 만들기 (2개 링크)');assert.equal(g(p+'output').parentElement.parentElement.hidden,false);g(p+'references').checked=true;g(p+'references').change();assert.equal(g(p+'apply').disabled,true);
  g(p+'output').value='/copies';g(p+'references').change();assert.equal(g(p+'apply').disabled,false);
  checks.push('copy stays available: its folder appears inside card 3 and is required');
 }
 {let job={scan_job_id:'scan',save_mode:'replace',state:'running',phase:'staging',worker_active:true,cancel_allowed:true,processed:5,total:9};const {g,c}=setup(()=>job);
  await g(p+'preview').click();await g(p+'review').click();g(p+'references').checked=true;g(p+'references').change();
  const pending=g(p+'apply').click();await new Promise(r=>setTimeout(r,20));
  assert.equal(states(g),'done,done,now');assert.equal(g(p+'stop').parentElement,g('of-links-step-state'));assert.equal(g(p+'stop').textContent,'적용 멈추기');assert.match(g('of-links-step-state').text(),/원본에 적용하는 중/);assert.deepEqual(primaries(g),[]);
  checks.push('a running apply shows progress and [적용 멈추기] in card 3');
  job={...job,state:'interrupted',phase:'committing',worker_active:false,cancel_allowed:false,resume_allowed:true,transaction_pending:true};await pending;
  assert.equal(c.state.complete,false);assert.equal(g(p+'resume').textContent,'이어서 마무리하기');assert.deepEqual(primaries(g),['of-link-plan-resume']);assert.match(g('of-links-step-state').text(),/마지막 단계에서 멈췄어요/);assert.equal(shown(g,'of-links-show-recovery'),true);
  checks.push('a stop after the commit record offers [이어서 마무리하기] and the restore-point list');
 }
 {const {g}=setup(()=>({scan_job_id:'scan',save_mode:'replace',state:'stale',phase:'preparing',worker_active:false,resume_allowed:false,error:'NOTE_OPERATIONS_SOURCE_CHANGED'}));
  await g(p+'preview').click();await g(p+'review').click();g(p+'references').checked=true;g(p+'references').change();await g(p+'apply').click();
  assert.match(g('of-links-step-state').text(),/적용하지 않았어요/);assert.match(g('of-links-step-state').text(),/이 앱은 파일을 바꾸지 않았어요/);assert.deepEqual(primaries(g),['of-links-retry']);assert.equal(g('of-links-step-1-fix').hidden,true);
  checks.push('a refused apply says nothing changed and offers [후보 다시 찾기] only');
 }
 console.log(JSON.stringify({passed:checks.length,checks,scope:'actual note_operations.js structure step cards with synthetic DOM/API; browser capture in fixtures/render_structure_apply_ui.cjs'}));
})().catch(e=>{console.error(String(e.stack||e).slice(0,2000));process.exit(1)});
