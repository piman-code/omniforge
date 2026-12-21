/* Notes over the per-note limit (64 MB): the step-3 note lists them before the apply and the receipt after it, with the step_cards_ui.cjs synthetic DOM. */
const fs=require('node:fs'),assert=require('node:assert/strict'),path=require('node:path');
const harness=fs.readFileSync(path.join(__dirname,'step_cards_ui.cjs'),'utf8');
const prefix=harness.slice(0,harness.indexOf('\n(async()=>{')).replace("throw Error('Unexpected '+action);","if(state.extraApi?.[action])return state.extraApi[action](payload);throw Error('Unexpected '+action);");
const {env,tick,shown,ready}=new Function('require','__dirname',prefix+';return {env,tick,shown,ready};')(require,__dirname);
const LIMIT=64*1024*1024,skipped={count:2,limit_bytes:LIMIT,files:[{path:'활동/큰 변환.parser.md',bytes:70*1024*1024},{path:'활동/더 큰.parser.md',bytes:80.5*1024*1024}]};
const texts=root=>{const out=[];const walk=el=>{if(el.textContent!==undefined&&!el.children?.length)out.push(el.textContent);for(const c of el.children||[])walk(c);};walk(root);return out.join('\n');};

(async()=>{
 const checks=[];
 const e=env(),$=e.$;e.state.extraApi={'notes/attachment-check':()=>({include_attachments:false,attachment_name_matches:0,outside_attachment_count:0,size_skipped:skipped})};
 e.state.renamePreview=payload=>({preview_id:'p1',fingerprint:'f1',save_mode:payload.save_mode,size_skipped:skipped,candidates:[{id:'doc1',kind:'document',path:'활동/a.md',target:'활동/a.md',body_changed:true,selectable:true}]});
 e.state.startApply=()=>({preview_id:'p1',batch_kind:'mask',state:'completed',phase:'completed',worker_active:false,completed_files:1,total_files:1,save_mode:'replace',input_root:'/synthetic/활동',
  result:{output_root:'/synthetic/활동',original_backed_up:true,create_backup:true,backup:{path:'/synthetic/백업'},size_skipped:skipped}});
 e.setTab('mask');e.setBatch('mask',{input:'/synthetic/활동',job:ready(8)});await tick(20);
 const note=$('of-mask-attachment-note');assert.equal(shown(note),true,'the size skip alone shows the step-3 note');
 assert.match(note.textContent,/크기 한도\(64MB\)를 넘는 노트 2개는 건너뛰어요/);
 assert.match(note.textContent,/가릴 이름·바꿀 글자가 그대로 남아요/);assert.match(note.textContent,/나머지 노트는 그대로 적용해요/);
 assert.match(note.textContent,/활동\/큰 변환\.parser\.md · 70\.0MB/);assert.match(note.textContent,/활동\/더 큰\.parser\.md · 80\.5MB/);
 assert.doesNotMatch(note.textContent,/더 작은 범위/);
 checks.push('before the apply, the step-3 note lists each skipped note with its size and says it keeps what it holds');

 await $('of-mask-step-confirm').click();await $('of-mask-name-plan-apply').click();await tick(80);
 assert.deepEqual(e.calls.map(c=>c.action).filter(a=>['notes/rename-preview','notes/review','notes/start-apply'].includes(a)),['notes/rename-preview','notes/review','notes/start-apply'],'the skip does not stop the one-click apply');
 const report=texts($('of-draft'));
 assert.match(report,/크기 한도\(64MB\)로 건너뛴 노트 2개 · 이 노트는 바꾸지 않았어요\. 가릴 이름·바꿀 글자가 남아 있을 수 있어요\./);
 assert.match(report,/건너뛴 노트 2개 보기/);assert.match(report,/활동\/큰 변환\.parser\.md · 70\.0MB/);
 checks.push('after the apply, the receipt keeps the skipped list and the warning');

 const none=env();none.state.extraApi={'notes/attachment-check':()=>({include_attachments:false,attachment_name_matches:0,outside_attachment_count:0,size_skipped:skipped})};
 none.state.renamePreview=payload=>({preview_id:'p2',fingerprint:'f2',save_mode:payload.save_mode,size_skipped:skipped,candidates:[]});
 none.setTab('mask');none.setBatch('mask',{input:'/synthetic/활동',job:ready(8)});await tick(20);
 await none.$('of-mask-step-confirm').click();await none.$('of-mask-name-plan-apply').click();await tick(20);
 assert.ok(!none.calls.some(c=>c.action==='notes/start-apply'),'nothing to apply, nothing started');
 assert.match(texts(none.$('of-draft')),/크기 한도\(64MB\)를 넘는 노트 2개는 건너뛰었어요 · 바꾸지 않아서 가릴 이름·바꿀 글자가 그대로 남아 있어요\./);
 checks.push('when every changed note is too large, nothing starts and the list still says which notes kept their text');

 const quiet=env();quiet.state.extraApi={'notes/attachment-check':()=>({include_attachments:false,attachment_name_matches:0,outside_attachment_count:0})};
 quiet.setTab('mask');quiet.setBatch('mask',{input:'/synthetic/활동',job:ready(8)});await tick(20);
 assert.equal(shown(quiet.$('of-mask-attachment-note')),false,'no size note without skipped notes');
 checks.push('no size note when nothing is skipped');
 console.log(JSON.stringify({passed:checks.length,checks,scope:'real note_operations.js + workspace.html structure in a synthetic DOM'},null,2));
})().catch(e=>{console.error(e);process.exit(1);});
