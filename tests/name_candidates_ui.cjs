/* Name candidates under a preview of 개인정보 가리기: one line per name, sure ones ticked, everyday words left
 * unticked, words to skip remembered, and the ticked names handed to the name list for the next preview.
 * The real lines of workspace.js run against a small stand-in page. Synthetic names only. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const source=fs.readFileSync(path.resolve(__dirname,'../src/omniforge/web_static/workspace.js'),'utf8');
const line=prefix=>{const found=source.split('\n').find(s=>s.trim().startsWith(prefix));assert.ok(found,prefix);return found;};
const between=(from,to)=>{const a=source.indexOf(from),b=source.indexOf(to,a);assert.ok(a>=0&&b>a,from);return source.slice(a,b);};
class El{
 constructor(tag,text,cls){this.tag=tag;this.own=text===undefined?'':String(text);this.className=cls||'';this.children=[];this.dataset={};this.attrs={};this.id='';this.disabled=false;this.checked=false;}
 get textContent(){return this.own+this.children.map(c=>c.textContent).join('');}
 set textContent(value){this.own=String(value);this.children=[];}
 append(...items){this.children.push(...items);}
 replaceChildren(...items){this.children=[...items];}
 setAttribute(name,value){this.attrs[name]=value;}
 find(id){if(this.id===id)return this;for(const child of this.children){const hit=child.find(id);if(hit)return hit;}return null;}
 all(test,out=[]){if(test(this))out.push(this);for(const child of this.children)child.all(test,out);return out;}
}
const group=(name,tier,extra={})=>({name,places:3,notes:2,reasons:{honorific:2,column:1},score:tier==='sure'?5:2,tier,common:false,skipped:false,...extra});
function page(groups,options={}){
 const results=new El('div'),boxes=['name','name_list','phone'].map(value=>{const box=new El('input');box.value=value;box.checked=value==='name_list'?!!options.listInUse:true;return box;});
 const p={results,boxes,calls:[],previews:0,lists:[],locked:false,answer:null};
 const b={names:options.names||[],rules:options.rules||[{pattern_kind:'name'},{pattern_kind:'phone'}],job:{id:'job1',state:options.state||'preview_ready'}};
 const ctx={Object,String,Error,Array,Set,Math,Promise,NAME_EXAMPLES:['홍길동','허준'],node:(tag,text,cls)=>new El(tag,text,cls),$:id=>id==='of-results'?results:results.find(id),
  root:{querySelectorAll:()=>boxes},batches:{mask:b},current:()=>b,locked:()=>p.locked,
  md:(operation,body)=>{p.calls.push([operation,JSON.parse(JSON.stringify(body))]);if(p.answer)return p.answer(operation,body);
   return Promise.resolve(operation==='name-groups'?{groups:JSON.parse(JSON.stringify(groups)),total:options.total||groups.length,sure:0,skipped:options.skipped||[]}:{skipped:body.action==='add'?['성실한']:[]});},
  setNameList:(names,src)=>{b.names=names;p.lists.push([[...names],src.label]);p.source=src;},previewBatch:()=>{p.previews++;},
  renderBatch:()=>{results.replaceChildren();ctx.renderNameCandidates(b);}};
 vm.createContext(ctx);
 vm.runInContext([line('const errorMessages='),line('function readable(error)'),between('  // ---- Name candidates','  function renderMaskBrowse(b){'),'globalThis.renderNameCandidates=renderNameCandidates;'].join('\n'),ctx);
 p.b=b;p.ctx=ctx;p.render=()=>ctx.renderBatch();p.get=id=>results.find(id);
 p.rows=()=>results.all(e=>e.className==='of-name-candidate').map(row=>({name:row.all(e=>e.tag==='strong')[0].textContent,check:row.all(e=>e.tag==='input')[0],text:row.textContent,button:row.all(e=>e.tag==='button')[0]}));
 return p;
}
const tick=()=>new Promise(r=>setTimeout(r,5));
const checks=[];const ok=async(name,fn)=>{await fn();checks.push(name);};
(async()=>{
 await ok('one line per name; sure ones are ticked, the rest are not, and each says where and why',async()=>{
  const p=page([group('김가상','sure'),group('탁보름','sure',{places:1,notes:1,reasons:{column:1}}),group('박서연','check',{reasons:{line:1}}),group('성실한','check',{common:true,reasons:{honorific:4}}),group('옛작업','check',{reasons:{}})]);
  p.render();assert.match(p.results.textContent,/찾은 이름을 묶는 중/);await tick();
  assert.deepEqual(p.calls,[['name-groups',{job_id:'job1'}]]);
  const rows=p.rows();assert.deepEqual(rows.map(r=>[r.name,r.check.checked]),[['김가상',true],['탁보름',true],['박서연',false],['성실한',false],['옛작업',false]]);
  assert.match(p.results.textContent,/이름 후보 5개/);assert.match(p.results.textContent,/거의 확실 2개/);assert.match(p.results.textContent,/확인 필요 3개/);
  assert.match(rows[0].text,/3곳 · 노트 2개 · 근거: 호칭, 표의 이름 칸/);assert.match(rows[1].text,/1곳 · 노트 1개 · 근거: 표의 이름 칸/);
  assert.match(rows[3].text,/흔한 낱말일 수 있어요/);assert.match(rows[4].text,/근거 기록 없음/);
  assert.equal(p.get('of-name-pick-use').textContent,'고른 이름 2명으로 미리보기');
  p.render();p.render();assert.equal(p.calls.length,1,'drawn again without asking again');
 });
 await ok('a name only the model found is unticked and says so; notes the model did not read are named',async()=>{
  const rows=[group('김가상','sure'),group('박서연','check',{reasons:{model:4}}),group('서연','check',{reasons:{model:1},part_of:['박서연']})];
  const used=page(rows);used.b.job.name_detection={model:{read:3,rules_only:0,reasons:{}}};used.render();await tick();
  assert.deepEqual(used.rows().map(r=>r.check.checked),[true,false,false]);assert.match(used.rows()[1].text,/근거: 모델이 찾음/);assert.match(used.rows()[2].text,/두 글자라 고르면/);assert.doesNotMatch(used.rows()[1].text,/두 글자라/);assert.match(used.rows()[2].text,/‘박서연’에서 성을 뺀 이름일 수 있어요/);
  assert.match(used.results.textContent,/체크를 꺼 둡니다/);assert.equal(used.get('of-name-model-notice'),null);
  const none=page(rows);none.b.job.name_detection={model:{read:0,rules_only:3,reasons:{NOT_INSTALLED:3}}};none.render();await tick();
  assert.match(none.get('of-name-model-notice').textContent,/^이번에는 이름 찾기 모델을 쓰지 못해 규칙으로만 찾았어요\. 단서가 없는/);assert.doesNotMatch(none.results.textContent,/체크를 꺼 둡니다/);
  const some=page(rows);some.b.job.name_detection={model:{read:2,rules_only:1,reasons:{NOTE_TOO_LARGE:1}}};some.render();await tick();
  assert.match(some.get('of-name-model-notice').textContent,/^노트 1개는 모델이 읽지 못해 규칙으로만 찾았어요\. 글이 너무 긴 노트입니다\./);
 });
 await ok('ticks, the two shortcuts and the count on the button follow each other',async()=>{
  const p=page([group('김가상','sure'),group('박서연','check')]);p.render();await tick();
  const use=p.get('of-name-pick-use'),first=p.rows();let row=first[1];row.check.checked=true;row.check.onchange();assert.equal(use.textContent,'고른 이름 2명으로 미리보기');
  assert.equal(p.get('of-name-pick-use'),use,'a tick changes the boxes in place: the list keeps its place and the keyboard its focus');
  p.get('of-name-pick-none').onclick();assert.deepEqual(p.rows().map(r=>r.check.checked),[false,false]);assert.equal(p.get('of-name-pick-use').disabled,true);
  p.get('of-name-pick-use').onclick();assert.equal(p.previews,0,'nothing picked, nothing previewed');
  const drawn=p.rows();p.get('of-name-pick-sure').onclick();assert.deepEqual(p.rows().map(r=>r.check.checked),[true,false]);assert.ok(p.rows()[0].check===drawn[0].check&&first.length===2);
  const list=p.results.all(e=>e.className==='of-name-candidates-list')[0];list.scrollTop=120;list.onscroll();p.render();assert.equal(p.results.all(e=>e.className==='of-name-candidates-list')[0].scrollTop,120,'a redraw from elsewhere keeps the place');
 });
 await ok('the ticked names are handed to the name list (with a list in use, not with a leftover one), the kinds are switched and a preview is asked for',async()=>{
  // A list in use (its kind is ticked) is kept and the button says so.
  const p=page([group('김가상','sure'),group('탁보름','sure'),group('박서연','check')],{names:['이두리','김가상','홍길동','박'],listInUse:true});p.render();await tick();
  assert.equal(p.get('of-name-pick-use').textContent,'고른 이름 2명 + 쓰던 명단 4명으로 미리보기');
  p.get('of-name-pick-use').onclick();
  assert.deepEqual(p.lists,[[['이두리','김가상','홍길동','박','탁보름'],'후보에서 고른 이름 2명 + 쓰던 명단 4명']]);
  assert.deepEqual([[...p.source.examples],p.source.short],[['홍길동'],1],'the warnings of the kept list stay');
  assert.deepEqual(p.boxes.map(b=>[b.value,b.checked]),[['name',false],['name_list',true],['phone',true]],'other kinds stay as they were');assert.equal(p.previews,1);
  // A list left from an earlier day whose kind is not ticked is not masked along.
  const old=page([group('김가상','sure')],{names:['지난주명단','또다른이']});old.render();await tick();
  assert.equal(old.get('of-name-pick-use').textContent,'고른 이름 1명으로 미리보기');old.get('of-name-pick-use').onclick();
  assert.deepEqual(old.lists,[[['김가상'],'후보에서 고른 이름 1명']]);assert.equal(old.boxes[1].checked,true);
  const q=page([group('김가상','sure')]);q.render();await tick();q.get('of-name-pick-use').onclick();assert.deepEqual(q.lists,[[['김가상'],'후보에서 고른 이름 1명']]);
  const busy=page([group('김가상','sure')]);busy.render();await tick();busy.locked=true;busy.render();assert.equal(busy.get('of-name-pick-use').disabled,true);busy.ctx.usePickedNames?.(busy.b);busy.get('of-name-pick-use').onclick();assert.equal(busy.previews,0,'not while a job runs');
 });
 await ok('a word skipped once sinks, is remembered through the server, and can come back',async()=>{
  const p=page([group('김가상','sure'),group('성실한','sure')]);p.render();await tick();
  p.rows()[1].button.onclick();await tick();
  assert.deepEqual(p.calls.at(-1),['name-skip',{action:'add',names:['성실한']}]);
  assert.deepEqual(p.rows().filter(r=>r.check).map(r=>r.name),['김가상']);assert.match(p.get('of-name-skipped').textContent,/항상 빼는 낱말 1개/);assert.match(p.results.textContent,/이름 후보 1개/);
  assert.equal(p.get('of-name-pick-use').textContent,'고른 이름 1명으로 미리보기','a skipped word is no longer picked');
  const kept=p.get('of-name-skipped');assert.equal(!!kept.open,false);kept.open=true;kept.ontoggle();p.render();assert.equal(p.get('of-name-skipped').open,true,'the open list stays open');
  p.get('of-name-skipped').all(e=>e.tag==='button')[0].onclick();await tick();
  assert.deepEqual(p.calls.at(-1),['name-skip',{action:'remove',names:['성실한']}]);assert.equal(p.get('of-name-skipped'),null);assert.deepEqual(p.rows().map(r=>[r.name,r.check.checked]),[['김가상',true],['성실한',false]],'back, but not ticked by itself');
  p.answer=(operation)=>operation==='name-skip'?Promise.reject(Error('MD_BATCH_NAME_SKIP_LIMIT')):null;p.rows()[1].button.onclick();await tick();
  assert.match(p.results.textContent,/2,000개를 넘어요/);assert.doesNotMatch(p.results.textContent,/MD_BATCH_/);
 });
 await ok('long lists open 200 at a time; nothing is shown where the automatic search did not run',async()=>{
  const many=Array.from({length:230},(_,i)=>group('가상'+String(i).padStart(1,'0'),i<5?'sure':'check'));
  const p=page(many,{total:2400});p.render();await tick();
  assert.equal(p.rows().length,200);assert.match(p.get('of-name-candidates-more').textContent,/외 30개/);assert.match(p.results.textContent,/전체 2400개/);
  p.get('of-name-candidates-more').onclick();assert.equal(p.rows().length,230);assert.equal(p.get('of-name-candidates-more'),null);
  for(const options of [{rules:[{pattern_kind:'name_list'}]},{state:'reading'},{state:'completed'}]){const q=page([group('김가상','sure')],options);q.render();await tick();assert.equal(q.results.children.length,0);assert.equal(q.calls.length,0);}
  const empty=page([]);empty.render();await tick();assert.match(empty.results.textContent,/자동으로 찾은 이름이 없어요/);
  const failed=page([]);failed.answer=()=>Promise.reject(Error('MD_BATCH_PREVIEW_NOT_READY'));failed.render();await tick();assert.match(failed.results.textContent,/[가-힣]/);assert.doesNotMatch(failed.results.textContent,/찾은 이름을 묶는 중/);
  failed.answer=null;failed.get('of-name-candidates-retry').onclick();await tick();assert.equal(failed.calls.length,2);assert.match(failed.results.textContent,/자동으로 찾은 이름이 없어요/);
  assert.match(source,/\$\('of-results'\)\.append\(toolbar\);renderNameCandidates\(b\);renderNameVariants\(b\);\}/,'the panel hangs under the browse toolbar');
 });
 console.log(JSON.stringify({passed:checks.length,checks,scope:'real workspace.js lines with a stand-in page; the installed app screen is not driven here'}));
})().catch(e=>{console.error(e);process.exit(1);});
