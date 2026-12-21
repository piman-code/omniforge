// 빌드 123 (2026-12-04) 저장 뒤 편의: [Obsidian에서 열기], 저장한 노트마다 [열기], 앱을 다시 켰을 때 ‘지난 저장’ 한 줄.
// 화면은 job_id(와 노트 번호)만 보낸다. 경로·obsidian:// 주소는 화면에 없고 서버가 만든다.
// vault_sync_ui.cjs의 합성 DOM·API 틀을 빌려 쓴다. 서버·브라우저·파일·Obsidian 없음.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const source=fs.readFileSync(__dirname+'/vault_sync_ui.cjs','utf8');
const harness=new Function('require','__dirname','process',source.slice(0,source.indexOf('(async()=>'))+';return {setup,tick,opened,S,T,err,result};')(require,__dirname,process);
const {setup,tick,opened,S,T,err,result}=harness;
const base=path.resolve(process.argv[2]||path.join(__dirname,'../src/omniforge/web_static'));
const read=name=>fs.readFileSync(path.join(base,name),'utf8');
const all=(node,keep,out=[])=>{for(const c of node?.children||[]){if(keep(c))out.push(c);all(c,keep,out);}return out;};
const notes=['200-활동/수업/계획.md','200-활동/수업/평가.md','200-활동/동아리/활동.md'];
const finished=obsidian=>({id:'job1',state:'finished',queue_id:'q',total:3,conversion:{state:'finished',counts:{completed:3}},published:notes.map((note,i)=>({rel:'문서 '+i+'.pdf',note,attachments:[]})),failed:[],error:null,...(obsidian?{obsidian}:{})});
// 열려 있던 페이지를 다시 연 것처럼: 서버가 든 작업(live)을 따라가 끝난 화면에 이른다.
const follow=(job,extra={})=>setup({recent:()=>({last_job:{job_id:'job1',state:'finished',source_root:S,target_root:T,live:true,job},last_finished:null}),status:()=>job,
 'open-obsidian':()=>({opened:true}),'open-target-folder':()=>({opened:true}),...extra});
(async()=>{
 const checks=[];
 // ---- 저장이 끝난 화면: 맨 앞 강조 버튼, 노트마다 [열기]
 {const t=follow(finished({openable:true,reason:null})),g=t.g;await tick(60);
  assert.match(t.text('of-vault-job'),/저장을 마쳤어요/);
  assert.deepEqual(g('of-vault-after').children.map(e=>e.textContent),['이어서 할 수 있어요:','Obsidian에서 열기','볼트 폴더 열기','② 개인정보 가리기로','흩어진 그림·첨부 모으기']);
  assert.match(g('of-vault-after-obsidian').className,/of-primary/,'the first way on is the strong button');assert.equal(g('of-vault-after-obsidian-hint'),null);
  g('of-vault-after-obsidian').click();await tick();
  const rows=all(g('of-vault-job'),e=>e.className==='of-vault-note-open');assert.equal(rows.length,3,'one [열기] per saved note');
  assert.equal(rows[1].getAttribute?.('aria-label')??rows[1].attributes?.['aria-label'],'Obsidian에서 열기: '+notes[1]);
  rows[2].click();await tick();rows[0].click();await tick();
  const sent=t.calls.filter(c=>c.action==='open-obsidian').map(c=>c.body);
  assert.deepEqual(sent,[{job_id:'job1'},{job_id:'job1',index:2},{job_id:'job1',index:0}],'only the job and the number of the note are sent');
  assert.equal(JSON.stringify(sent).includes('/'),false,'no path and no link leaves the screen');
  checks.push('after a save [Obsidian에서 열기] is the first, strong way on and every saved note has [열기]; the screen sends the job and a note number only');}
 // ---- Obsidian이 이 볼트를 아직 모를 때: 버튼은 강조 없이 남고(볼트를 열고 돌아와 누르면 서버가 다시 확인한다) 한 줄 안내. Obsidian이 없거나 볼트 밖이면 버튼도 말도 없다.
 {let known=false;const t=follow(finished({openable:false,reason:'not_registered'}),{'open-obsidian':()=>known?{opened:true}:err('VAULT_SYNC_OBSIDIAN_VAULT_NOT_REGISTERED')}),g=t.g;await tick(60);
  assert.deepEqual(g('of-vault-after').children.map(e=>e.textContent),['이어서 할 수 있어요:','Obsidian에서 열기','볼트 폴더 열기','② 개인정보 가리기로','흩어진 그림·첨부 모으기']);
  assert.doesNotMatch(String(g('of-vault-after-obsidian').className||''),/of-primary/,'not the strong button while it may not work');assert.equal(all(g('of-vault-job'),e=>e.className==='of-vault-note-open').length,0);
  assert.equal(t.text('of-vault-after-obsidian-hint'),'Obsidian이 아직 이 볼트를 몰라요. Obsidian에서 이 폴더가 든 볼트를 한 번 연 뒤 [Obsidian에서 열기]를 누르세요.');
  g('of-vault-after-obsidian').click();await tick();assert.match(t.text('of-vault-step-4-state'),/Obsidian이 아직 이 볼트를 몰라요/);
  known=true;g('of-vault-after-obsidian').click();await tick();assert.equal(t.calls.filter(c=>c.action==='open-obsidian').length,2,'pressed again after opening the vault in Obsidian, the server is asked again');
  for(const reason of ['not_installed','outside_vault']){const u=follow(finished({openable:false,reason}));await tick(60);
   assert.equal(u.g('of-vault-after-obsidian'),null);assert.equal(u.g('of-vault-after-obsidian-hint'),null,reason+': people who do not use Obsidian are told nothing');}
  const old=follow(finished(null));await tick(60);assert.equal(old.g('of-vault-after-obsidian'),null,'a status without the field shows no button');
  checks.push('a vault Obsidian does not know yet keeps a plain button and one line of advice, and pressing asks the server again; no Obsidian or a folder outside a vault shows nothing');}
 // ---- 서버가 거절하면 이유를 말한다
 {const t=follow(finished({openable:true,reason:null}),{'open-obsidian':b=>err('index' in b?'VAULT_SYNC_NOTE_MISSING':'VAULT_SYNC_OBSIDIAN_VAULT_NOT_REGISTERED')}),g=t.g;await tick(60);
  g('of-vault-after-obsidian').click();await tick();assert.match(t.text('of-vault-step-4-state'),/Obsidian이 아직 이 볼트를 몰라요/);
  all(g('of-vault-job'),e=>e.className==='of-vault-note-open')[0].click();await tick();assert.match(t.text('of-vault-step-4-state'),/그 노트를 찾지 못했어요/);
  checks.push('a refusal from the server is said in plain words');}
 // ---- 앱을 다시 켰을 때 ‘지난 저장’ 한 줄
 {const done={job_id:'a'.repeat(32),published:6,updated_at:'2026-12-04T10:02:00+09:00',target_name:'200-활동',obsidian:{openable:true,reason:null}};
  const t=setup({recent:()=>({last_job:null,last_finished:done}),'open-obsidian':()=>({opened:true}),'open-target-folder':()=>({opened:true}),open:()=>opened(1),
   preview:()=>({id:'pv1',state:'running',done:0,total:2}),'preview-status':b=>({id:b.preview_id,state:'ready',done:2,total:2,result:result()})}),g=t.g;await tick(40);
  assert.equal(g('of-vault-done').hidden,false);
  assert.deepEqual(g('of-vault-done').children.map(e=>e.textContent),['지난 저장 · 노트 6개 · 12월 4일 10:02 · 볼트 폴더 ‘200-활동’','볼트 폴더 열기','Obsidian에서 열기','닫기']);
  g('of-vault-done-open').click();await tick();g('of-vault-done-obsidian').click();await tick();
  assert.deepEqual(t.calls.filter(c=>['open-target-folder','open-obsidian'].includes(c.action)).map(c=>[c.action,c.body]),[['open-target-folder',{job_id:'a'.repeat(32)}],['open-obsidian',{job_id:'a'.repeat(32)}]]);
  assert.equal(t.calls.some(c=>['open','preview','start'].includes(c.action)),false,'the line reads or saves nothing');
  // 새로 폴더를 읽으면 줄은 사라지고 다시 나오지 않는다.
  t.picks.push(S,T);g('of-vault-pick-source').click();await tick();assert.equal(g('of-vault-done').hidden,false,'one folder alone changes nothing');
  g('of-vault-pick-target').click();await tick(40);assert.equal(g('of-vault-done').hidden,true,'a new read ends the line');assert.equal(t.window.OmniForgeVaultSync.state().done,null);
  checks.push('after a restart the newest finished save is one line with [볼트 폴더 열기] and [Obsidian에서 열기] by job id; it goes away once folders are read again');}
 {const done={job_id:'b'.repeat(32),published:2,updated_at:'not a date',target_name:'노트',obsidian:{openable:false,reason:'not_registered'}};
  const t=setup({recent:()=>({last_job:null,last_finished:done}),'open-target-folder':()=>err('VAULT_SYNC_FOLDER_MISSING')}),g=t.g;await tick(40);
  assert.deepEqual(g('of-vault-done').children.map(e=>e.textContent),['지난 저장 · 노트 2개 · 볼트 폴더 ‘노트’','볼트 폴더 열기','Obsidian에서 열기','닫기','Obsidian이 아직 이 볼트를 몰라요. Obsidian에서 이 폴더가 든 볼트를 한 번 연 뒤 [Obsidian에서 열기]를 누르세요.']);
  g('of-vault-done-open').click();await tick();assert.match(t.text('of-vault-step-1-state'),/볼트 폴더를 찾지 못했어요/,'the reason shows on the open first card');
  g('of-vault-done-close').click();assert.equal(g('of-vault-done').hidden,true);
  const none=setup({recent:()=>({last_job:null,last_finished:null})});await tick(40);assert.equal(none.g('of-vault-done').hidden,true);
  const stopped=setup({recent:()=>({last_job:{job_id:'s',state:'stopped',source_root:S,target_root:T,live:false,published:1,remaining:2},last_finished:done})});await tick(40);
  assert.equal(stopped.g('of-vault-last').hidden,false,'a stopped save ([이어하기]) is still offered');
  assert.equal(stopped.g('of-vault-done').hidden,false,'the last finished save shows beside it (build 124)');
  {const box=stopped.g('of-vault-step-4').all(),at=e=>box.indexOf(e);assert.ok(at(stopped.g('of-vault-last'))>=0&&at(stopped.g('of-vault-done'))>at(stopped.g('of-vault-last')),'under the [이어하기] box, in the same card');}
  assert.deepEqual([1,2,3].map(k=>stopped.g('of-vault-step-'+k).dataset.state),['later','later','later'],'no card of this sitting is ticked: nothing was picked yet');
  checks.push('the line omits a time it cannot read, says why a folder did not open, closes, and shows under a stopped save without ticking the earlier cards');}
 {const done={job_id:'c'.repeat(32),published:203,updated_at:'2026-12-06T11:14:00+09:00',target_name:'볼트',obsidian:{openable:true,reason:null},notes:['연습 문서 1.md','회의/연습 문서 2.md'],notes_more:201};
  const t=setup({recent:()=>({last_job:null,last_finished:done}),'open-obsidian':()=>({opened:true})}),g=t.g;await tick(40);
  const more=g('of-vault-done-notes');assert.ok(more,'the notes of the last save are listed');
  assert.deepEqual(more.children.map(e=>e.textContent),['저장한 노트 보기','연습 문서 1.md열기','회의/연습 문서 2.md열기','외 201개']);
  more.all().filter(e=>e.className==='of-vault-note-open')[1].click();await tick();
  assert.deepEqual(t.calls.filter(c=>c.action==='open-obsidian').map(c=>c.body),[{job_id:'c'.repeat(32),index:1}],'a note opens by job id and its number only');
  const plain=setup({recent:()=>({last_job:null,last_finished:{...done,obsidian:{openable:false,reason:'outside_vault'}}})});await tick(40);
  assert.equal(plain.g('of-vault-done-obsidian'),null);assert.equal(plain.g('of-vault-done').all().some(e=>e.className==='of-vault-note-open'),false,'no [열기] where Obsidian cannot open the folder');
  assert.ok(plain.g('of-vault-done').children.some(e=>/아직 Obsidian 볼트가 아니에요/.test(e.textContent)),'a folder that is no vault says so');
  checks.push('after a restart the notes of the last save are listed and open by number; a folder that is not a vault says why there is no button');}
 {const js=read('vault_sync.js');
  assert.equal((js.match(/obsidian:\/\//g)||[]).length,1,'the screen builds no obsidian link (the one mention is a comment)');assert.match(js,/\/\/ 폴더·노트 경로와 obsidian:\/\/ 주소는 서버가/);
  assert.match(js,/api\('open-obsidian', Number\.isInteger\(index\) \? \{job_id:id, index\} : \{job_id:id\}\)/);
  assert.match(js,/'변환할 문서가 든 폴더 · 예: 문서\/학교\/2026 활동'/,'the example of the source field names one folder');
  checks.push('the screen never builds a link or sends a path');}
 console.log(JSON.stringify({passed:checks.length,checks,scope:'synthetic DOM and API; no server, browser, files or Obsidian'}));
})().catch(e=>{console.error(e);process.exit(1);});
