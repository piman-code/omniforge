// 구조 정리: request text for an outside AI and its pasted answer. Synthetic API only; nothing is sent anywhere.
const fs=require('node:fs'),assert=require('node:assert/strict');
const src=fs.readFileSync(__dirname+'/note_mask_ui.cjs','utf8');
const make=new Function('require','__dirname',src.slice(0,src.indexOf('(async()=>'))+';return env;')(require,__dirname);
(async()=>{
 const e=make(),g=e.get,p='of-link-plan-';e.setTab('links');e.context.setTimeout=setTimeout;
 const local={id:'c1',path:'a.md',target:'a.md',links:['b'],reason:'existing_link',evidence:[],selectable:true,blocked:false};
 const suggested={id:'c2',path:'a.md',target:'a.md',links:['c'],reason:'ai_suggestion',evidence:['관찰과 실험이 이어짐'],selectable:true,blocked:false};
 const plan={preview_id:'scan',fingerprint:'f1',full_folder_copy:true,candidate_count:1,candidates:[local],reason_counts:{existing_link:1}};
 const plan2={...plan,fingerprint:'f2',candidate_count:2,candidates:[local,suggested],reason_counts:{existing_link:1,ai_suggestion:1}};
 const calls=[];let answer={added:1,skipped_count:2,skipped:{not_in_request:1,self:0,already_linked:1,duplicate:0,grade:0,name:0},status:{preview:plan2}};
 e.context.window.OmniForgeWorkspaceTools.api=async(action,body)=>{
  calls.push([action,body]);
  if(action==='notes/structure-start')return{scan_job_id:'scan',state:'completed',phase:'ready',checked_documents:3,total_documents:3,worker_active:false,options:{root:'/synthetic'},result:plan};
  if(action==='notes/structure-prompt')return body.names?{prompt:'',included:1,held:2,masked_count:0}:{prompt:'요청문 본문',included:4,held:2,masked_count:3};
  if(action==='notes/structure-import'){if(answer instanceof Error)throw answer;return answer;}
  if(action==='notes/review')return{selection_fingerprint:'s',candidates:[]};
  throw Error(action);
 };
 await g(p+'preview').click();
 const box=g(p+'ai');assert.ok(box,'the AI box appears once candidates are shown');assert.match(box.text(),/아무것도 보내지 않아요/);assert.match(box.text(),/본문은 들어가지 않아요/);
 assert.equal(g(p+'ai-copy').disabled,true);
 await g(p+'ai-make').click();
 assert.equal(JSON.stringify(calls.at(-1)),JSON.stringify(['notes/structure-prompt',{preview_id:'scan',fingerprint:'f1'}]));
 assert.equal(g(p+'ai-prompt').value,'요청문 본문');assert.equal(g(p+'ai-copy').disabled,false);
 assert.match(g(p+'ai-state').text(),/3등급 노트 4개/);assert.match(g(p+'ai-state').text(),/가린 곳 3곳/);assert.match(g(p+'ai-state').text(),/1·2등급 노트 2개는 뺐어요/);
 // Nothing to ask about: the screen says why instead of showing an empty request.
 g(p+'ai-names').value='가상초, 김가상';await g(p+'ai-make').click();
 assert.equal(JSON.stringify(calls.at(-1)[1].names),JSON.stringify(['가상초','김가상']));assert.equal(g(p+'ai-prompt').value,'');assert.equal(g(p+'ai-copy').disabled,true);assert.match(g(p+'ai-state').text(),/등급을 정하지 않은 폴더는 2등급/);
 // An empty answer is not sent to the device.
 const before=calls.length;await g(p+'ai-import').click();assert.equal(calls.length,before);assert.match(g(p+'ai-state').text(),/먼저 붙여 넣어/);
 // A refused answer keeps the candidates and says so in plain words.
 answer=Object.assign(Error('NOTE_OPERATIONS_AI_ANSWER_FORMAT'),{code:'NOTE_OPERATIONS_AI_ANSWER_FORMAT'});g(p+'ai-answer').value='표로 정리했습니다';await g(p+'ai-import').click();
 assert.match(g(p+'ai-state').text(),/약속한 형식의 답이 아니에요/);assert.doesNotMatch(g(p+'candidates').text(),/AI 추천 1/);
 answer={added:1,skipped_count:2,skipped:{not_in_request:1,self:0,already_linked:1,duplicate:0,grade:0,name:0},status:{preview:plan2}};
 g(p+'ai-answer').value='{"scan":"x","links":[]}';await g(p+'ai-import').click();
 assert.equal(JSON.stringify(calls.at(-1)),JSON.stringify(['notes/structure-import',{preview_id:'scan',fingerprint:'f1',answer:'{"scan":"x","links":[]}'}]));
 assert.match(g(p+'ai-state').text(),/AI 추천 1개를 후보에 더했어요/);assert.match(g(p+'ai-state').text(),/뺀 추천 2개/);assert.equal(g(p+'ai-answer').value,'');
 const chip=g(p+'kind-ai');assert.ok(chip,'the AI kind has its own chip');assert.equal(chip.checked,false,'AI suggestions start left out');
 assert.match(g(p+'candidates').text(),/AI가 든 이유: 관찰과 실험이 이어짐/);
 // Left out, the review request names the kind; switched on, it does not.
 await g(p+'review').click();let review=calls.filter(c=>c[0]==='notes/review').at(-1)[1];
 assert.equal(review.fingerprint,'f2');assert.ok(review.excluded_reasons.includes('ai_suggestion'));
 chip.checked=true;chip.onchange();await g(p+'review').click();review=calls.filter(c=>c[0]==='notes/review').at(-1)[1];
 assert.ok(!(review.excluded_reasons||[]).includes('ai_suggestion'));
 console.log(JSON.stringify({passed:6,checks:['AI box explains nothing is sent','request text shown with counts','empty request explained','refused answer leaves candidates','accepted answer adds an AI kind left out at first','review follows the AI kind chip']}));
})().catch(e=>{console.error(e);process.exit(1)});
