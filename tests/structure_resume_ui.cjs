const fs=require('node:fs'),assert=require('node:assert/strict');
const src=fs.readFileSync(__dirname+'/note_mask_ui.cjs','utf8');
const make=new Function('require','__dirname',src.slice(0,src.indexOf('(async()=>'))+';return env;')(require,__dirname);
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const page=offset=>Array.from({length:Math.min(100,213-offset)},(_,i)=>({id:'c'+(offset+i),path:'synthetic-'+(offset+i)+'.md',target:'synthetic.md',selectable:true}));
(async()=>{
 const e=make(),g=e.get,p='of-link-plan-',c=e.context.localState,calls=[];e.context.setTimeout=setTimeout;e.setTab('links');
 let job={scan_job_id:'scan1',state:'running',phase:'scanning',worker_active:true,cancel_allowed:true,resume_allowed:false,processed:12,total:613,checked_documents:12,total_documents:613,options:{root:'/synthetic',recursive:true,skip_external_assets:true}};
 const plan={preview_id:'scan1',fingerprint:'finger',candidate_count:213,candidates:page(0)};
 let saving=false;
 e.context.window.OmniForgeWorkspaceTools.api=async(action,payload)=>{calls.push({action,payload});
 if(action==='notes/structure-start'||action==='notes/structure-status')return {...job};
 if(action==='notes/structure-jobs')return{jobs:[{...job}]};
 if(action==='notes/structure-cancel'){job={...job,state:'cancelled',worker_active:false,cancel_allowed:false,resume_allowed:true};return {...job};}
 if(action==='notes/structure-resume'){job={...job,state:'completed',phase:saving?'completed':'ready',worker_active:false,cancel_allowed:false,resume_allowed:false,checked_documents:613,processed:613,result:saving?{output_root:'/copy',document_count:613,file_count:613}:plan};return {...job};}
 if(action==='notes/structure-candidates')return{candidates:page(payload.offset),total:213,next_offset:payload.offset+100};
 if(action==='notes/review')return{selection_fingerprint:'selected',candidates:[{path:'synthetic.md',target:'synthetic.md',before:'tail',after:'tail\n[[new-link]]',preview_region:'tail',preview_truncated:true}]};
 if(action==='notes/structure-start-apply'){saving=true;job={...job,state:'running',phase:'preparing',worker_active:true,cancel_allowed:true,processed:10,total:613,result:null,preview:plan};return{...job};}
 throw Error(action);
 };
 g('of-links-save-copy').checked=true;g('of-links-save-copy').onchange();
 let pending=g(p+'preview').click();await sleep(10);assert.equal(c.state.complete,false);assert.equal(g(p+'review').disabled,true);assert.equal(e.context.window.OmniForgeNoteOperations.canReset('links'),false);assert.equal(g('of-links-skip-external-assets').disabled,true);
 await g(p+'stop').click();await pending;assert.match(g(p+'state').textContent,/전체 완료가 아닙니다/);assert.equal(c.state.complete,false);assert.equal(g(p+'resume').disabled,false);
 const snap=e.context.window.OmniForgeNoteOperations.structureSnapshot();assert.equal(snap.checked_documents,12);assert.ok(!JSON.stringify(snap).includes('/synthetic'));assert.equal(snap.resume_allowed,true);
 c.invalidate();await g(p+'restore').click();assert.equal(c.state.job.scan_job_id,'scan1');assert.equal(g('of-links-skip-external-assets').checked,true);assert.equal(calls.filter(x=>x.action==='notes/structure-resume').length,0);
 await g(p+'resume').click();assert.equal(c.state.complete,false);assert.equal(e.context.window.OmniForgeNoteOperations.structureSnapshot().ready,true);assert.match(g(p+'state').textContent,/613 \/ 613/);
 const first=g(p+'candidates').querySelectorAll('input').find(x=>x.dataset.blocked==='false');first.checked=false;first.change();await g(p+'next').click();assert.equal(c.state.scanOffset,100);await g(p+'next').click();assert.equal(c.state.scanOffset,200);assert.equal(g(p+'next').disabled,true);
 await g(p+'review').click();assert.match(g(p+'diff').text(),/원문 끝부분 보기/);assert.match(g(p+'diff').querySelectorAll('ins').map(x=>x.textContent).join('|'),/^\[\[new-link\]\]$/);assert.doesNotMatch(g(p+'diff').text(),/앞 4,000자/);const review=calls.find(x=>x.action==='notes/review').payload;assert.deepEqual(Array.from(review.selected_ids),['*']);assert.deepEqual(Array.from(review.excluded_ids),['c0']);
 g(p+'output').value='/copy';g(p+'references').checked=true;g(p+'references').change();pending=g(p+'apply').click();await sleep(10);assert.equal(c.state.complete,false);assert.equal(g(p+'stop').textContent,'저장 멈추기');await g(p+'stop').click();await pending;assert.equal(c.state.complete,false);assert.equal(g(p+'resume').textContent,'이어서 저장');
 c.invalidate();await g(p+'restore').click();await g(p+'resume').click();assert.equal(c.state.complete,true);assert.match(g(p+'receipt').text(),/저장 문서 613개/);assert.equal(e.context.window.OmniForgeNoteOperations.structureSnapshot().complete,true);
 c.invalidate();job={...job,state:'completed',phase:'ready',worker_active:false,result:{...plan,candidates:[],candidate_count:0,full_folder_copy:true}};await g(p+'restore').click();assert.equal(g(p+'review').disabled,false);assert.match(g(p+'candidates').text(),/전체 사본을 저장/);await g(p+'review').click();g(p+'output').value='/copy';g(p+'references').checked=true;g(p+'references').change();assert.equal(g(p+'apply').disabled,false);
 console.log(JSON.stringify({passed:10,checks:['active scan locks mutation','pause never reports completion','aggregate snapshot has no paths','restore retains immutable options without auto-resume','ready scan is not saved completion','all-page selection with exclusions','save pause remains incomplete','restored save completes same durable job','true tail change preview label','zero candidates allows unchanged full-folder copy']}));
})().catch(e=>{console.error(e);process.exit(1)});
