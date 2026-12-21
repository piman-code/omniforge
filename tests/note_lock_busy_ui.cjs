/* The apply button waits for note requests still running on the device (one-at-a-time note lock), with the step_cards_ui.cjs synthetic DOM.
 * Reported 2026-10-23: after [확인 멈추기] the next [적용하기] reached the device while the stopped preview still ran and got BUSY. */
const fs=require('node:fs'),assert=require('node:assert/strict'),path=require('node:path');
const harness=fs.readFileSync(path.join(__dirname,'step_cards_ui.cjs'),'utf8');
const prefix=harness.slice(0,harness.indexOf('\n(async()=>{')).replace("throw Error('Unexpected '+action);","if(state.extraApi?.[action])return state.extraApi[action](payload);throw Error('Unexpected '+action);");
const {env,tick,shown,ready}=new Function('require','__dirname',prefix+';return {env,tick,shown,ready};')(require,__dirname);
const texts=root=>{const out=[];const walk=el=>{if(el.textContent!==undefined&&!el.children?.length)out.push(el.textContent);for(const c of el.children||[])walk(c);};walk(root);return out.join('\n');};
const WAIT=/앞 작업을 기기에서 마무리하는 중이에요 · 끝나면 바로 누를 수 있어요\. 파일은 아직 바꾸지 않았어요\./;
const done={preview_id:'p2',batch_kind:'mask',state:'completed',phase:'completed',worker_active:false,completed_files:1,total_files:1,save_mode:'replace',input_root:'/synthetic/활동',result:{output_root:'/synthetic/활동',original_backed_up:true,create_backup:true,backup:{path:'/synthetic/백업'}}};

(async()=>{
 const checks=[];
 // 1. A stopped preview keeps the device busy: the button waits for its answer, then works on the next click.
 const e=env(),$=e.$,apply=$('of-mask-name-plan-apply'),reason=$('of-mask-name-plan-apply-reason');let release;
 e.state.extraApi={'notes/attachment-check':()=>({include_attachments:false,attachment_name_matches:0,outside_attachment_count:0})};
 e.state.renamePreview=()=>new Promise(r=>{release=r;});e.state.startApply=()=>done;
 e.setTab('mask');e.setBatch('mask',{input:'/synthetic/활동',job:ready(8)});await tick(20);
 await $('of-mask-step-confirm').click();const hung=apply.click();await tick();
 assert.equal(shown($('of-mask-step-stop')),true);await $('of-mask-step-stop').click();await tick();
 if(!$('of-mask-step-confirm').checked)await $('of-mask-step-confirm').click();
 assert.equal(apply.disabled,true,'apply waits while the stopped preview still runs on the device');assert.match(reason.textContent,WAIT);
 e.calls.length=0;apply.disabled=false;void apply.click();await tick();apply.disabled=true;
 assert.deepEqual(e.calls.map(c=>c.action),[],'no request reaches the device while it is still busy');
 checks.push('after [확인 멈추기] the apply button stays closed and says the earlier work is finishing');
 release({preview_id:'late',fingerprint:'x',candidates:[]});await hung;await tick(20);
 if(!$('of-mask-step-confirm').checked)await $('of-mask-step-confirm').click();
 assert.equal(apply.disabled,false,'the button opens once the stopped preview answered');assert.doesNotMatch(reason.textContent,WAIT);
 e.state.renamePreview=payload=>({preview_id:'p2',fingerprint:'f2',save_mode:payload.save_mode,candidates:[{id:'doc1',kind:'document',path:'활동/a.md',target:'활동/a.md',body_changed:true,selectable:true}]});
 e.calls.length=0;await apply.click();await tick(60);
 assert.deepEqual(e.calls.map(c=>c.action).filter(a=>a.startsWith('notes/')&&a!=='notes/attachment-check'&&a!=='notes/job-status'),['notes/rename-preview','notes/review','notes/start-apply']);
 assert.match(texts($('of-draft')),/끝났어요 · 원본에 적용했어요/);
 checks.push('when the stopped preview ends, the next click runs the whole apply');

 // 2. The attachment count is read without the note lock, so a slow count never closes the apply button.
 const a=env();let count;a.state.extraApi={'notes/attachment-check':()=>new Promise(r=>{count=r;})};a.state.startApply=()=>done;
 a.setTab('mask');a.setBatch('mask',{input:'/synthetic/활동',job:ready(8)});await tick(20);
 await a.$('of-mask-step-confirm').click();assert.ok(count,'the count is still running');
 assert.equal(a.$('of-mask-name-plan-apply').disabled,false,'a running attachment count does not close the button');
 a.calls.length=0;await a.$('of-mask-name-plan-apply').click();await tick(60);
 assert.ok(a.calls.some(c=>c.action==='notes/start-apply'),'apply runs while the count still reads');count({include_attachments:false});
 checks.push('a slow attachment count does not hold back the apply');

 // 3. If the device still answers BUSY, the card says what to wait for and that no file changed.
 const b=env();b.state.extraApi={'notes/attachment-check':()=>({include_attachments:false})};
 b.state.renamePreview=()=>{throw Object.assign(Error('NOTE_OPERATIONS_BUSY'),{code:'NOTE_OPERATIONS_BUSY'});};
 b.setTab('mask');b.setBatch('mask',{input:'/synthetic/활동',job:ready(8)});await tick(20);
 await b.$('of-mask-step-confirm').click();await b.$('of-mask-name-plan-apply').click();await tick(20);
 const card=texts(b.$('of-step-state-mask'));
 assert.match(card,/적용하지 않았어요 · 앞 작업이 끝나면 다시 눌러 주세요/);assert.match(card,/앞에서 시작한 노트 확인·적용이 기기에서 아직 끝나지 않았어요\. 잠시 기다렸다가 다시 눌러 주세요\. 파일은 바꾸지 않았어요\./);
 assert.doesNotMatch(card,/다른 노트 작업을 처리 중입니다/);
 checks.push('a BUSY answer says the earlier note work is still running, to press again, and that files did not change');
 console.log(JSON.stringify({checks},null,1));
})().catch(e=>{console.error(e);process.exit(1);});
