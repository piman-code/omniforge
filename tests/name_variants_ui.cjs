/* Name variants under a preview of 개인정보 가리기: one line per other way a listed name is written, doubtful ones
 * unticked with the reason, and a tick that puts every place of a variant in or out at once.
 * The real lines of workspace.js run against a small stand-in page. Synthetic names only. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const source=fs.readFileSync(path.resolve(__dirname,'../src/omniforge/web_static/workspace.js'),'utf8');
const html=fs.readFileSync(path.resolve(__dirname,'../src/omniforge/web_static/workspace.html'),'utf8');
const line=prefix=>{const found=source.split('\n').find(s=>s.trim().startsWith(prefix));assert.ok(found,prefix);return found;};
const between=(from,to)=>{const a=source.indexOf(from),b=source.indexOf(to,a);assert.ok(a>=0&&b>a,from);return source.slice(a,b);};
class El{
 constructor(tag,text,cls){this.tag=tag;this.own=text===undefined?'':String(text);this.className=cls||'';this.children=[];this.attrs={};this.id='';this.disabled=false;this.checked=false;}
 get textContent(){return this.own+this.children.map(c=>c.textContent).join('');}
 append(...items){this.children.push(...items);}
 replaceChildren(...items){this.children=[...items];}
 setAttribute(name,value){this.attrs[name]=value;}
 find(id){if(this.id===id)return this;for(const child of this.children){const hit=child.find(id);if(hit)return hit;}return null;}
 all(test,out=[]){if(test(this))out.push(this);for(const child of this.children)child.all(test,out);return out;}
}
const variant=(kind,text,extra={})=>({kind,text,given:text,bases:['김하나'],places:2,notes:1,included:2,apart:0,risk:'',...extra});
function page(variants,options={}){
 const results=new El('div');
 const p={results,calls:[],locked:false,answer:null,controls:0,loads:[]};
 const b={epoch:1,offset:100,rules:options.rules||[{pattern_kind:'name_list',variants:true}],job:{id:'job1',state:options.state||'preview_ready',included_matches:5}};
 const ctx={Object,String,Error,Array,Set,Math,Promise,node:(tag,text,cls)=>new El(tag,text,cls),$:id=>id==='of-results'?results:results.find(id),
  batches:{mask:b},current:()=>b,locked:()=>p.locked||b.excludeBusy===true,controls:()=>{p.controls++;},loadMatches:(batch,offset)=>{p.loads.push(offset);return Promise.resolve();},
  md:(operation,body)=>{p.calls.push([operation,JSON.parse(JSON.stringify(body))]);if(p.answer)return p.answer(operation,body);
   if(operation==='name-variants')return Promise.resolve({variants:JSON.parse(JSON.stringify(variants)),total:options.total||variants.length});
   const next=variants.map(v=>v.kind===body.kind&&v.text===body.text?{...v,included:body.include?v.places:0}:v);variants=next;
   return Promise.resolve({variants:JSON.parse(JSON.stringify(next)),total:next.length,status:{id:'job1',state:'preview_ready',included_matches:body.include?8:3}});},
  renderBatch:()=>{results.replaceChildren();ctx.renderNameVariants(b);}};
 vm.createContext(ctx);
 vm.runInContext([line('const errorMessages='),line('function readable(error)'),between('  // ---- Name variants','  function renderMaskBrowse(b){'),'globalThis.renderNameVariants=renderNameVariants;'].join('\n'),ctx);
 p.b=b;p.render=()=>ctx.renderBatch();p.get=id=>results.find(id);
 p.rows=()=>results.all(e=>e.className==='of-name-candidate').map(row=>({name:row.all(e=>e.tag==='strong')[0].textContent,check:row.all(e=>e.tag==='input')[0],text:row.textContent}));
 return p;
}
const tick=()=>new Promise(r=>setTimeout(r,5));
const checks=[];const ok=async(name,fn)=>{await fn();checks.push(name);};
(async()=>{
 await ok('one line per variant: what shape, where, whose, and why a doubtful one is unticked',async()=>{
  const p=page([variant('v_spaced','김 하나',{places:1,included:1}),variant('v_call','하나'),variant('v_given','하나',{places:14,notes:5,included:0,risk:'common'}),
                variant('v_given','서연',{bases:['박서연'],places:12,notes:2,included:11,apart:1,risk:'apart'}),variant('v_spaced','이 나은',{bases:['이나은'],places:4,included:0,risk:'word'}),variant('v_given','도윤',{bases:['박도윤'],places:4,included:1})]);
  p.render();assert.match(p.results.textContent,/묶는 중/);await tick();
  assert.deepEqual(p.calls,[['name-variants',{job_id:'job1'}]]);assert.match(p.results.textContent,/이름 변형 6개/);assert.match(p.results.textContent,/파일 이름은 그 노트 본문에서 체크된 변형을 따릅니다/);
  const rows=p.rows();assert.deepEqual(rows.map(r=>[r.name,r.check.checked,!!r.check.indeterminate]),[['김 하나',true,false],['하나',true,false],['하나',false,false],['서연',true,true],['이 나은',false,false],['도윤',true,true]]);
  assert.match(rows[0].text,/띄어 쓴 꼴 · 1곳 · 노트 1개 · 김하나/);assert.match(rows[1].text,/부르는 꼴/);
  assert.match(rows[2].text,/성 뺀 이름 · 14곳 · 노트 5개 · 김하나 · 흔한 낱말일 수 있어 빼 두었어요/);assert.match(rows[3].text,/그중 11곳만 체크 · 실명이 없는 노트의 1곳은 빼 두었어요/);assert.match(rows[4].text,/앞 글자가 낱말일 수 있어 빼 두었어요/);
  assert.match(rows[5].text,/그중 1곳만 체크$/);
  p.render();assert.equal(p.calls.length,1,'drawing again asks nothing');
 });
 await ok('a tick puts every place of the variant in at once, the preview counts follow, and a doubtful one keeps its warning',async()=>{
  const p=page([variant('v_call','하나'),variant('v_given','하나',{places:14,included:0,risk:'common'})]);p.render();await tick();
  const row=p.rows()[1];row.check.checked=true;row.check.onchange();await tick();
  assert.deepEqual(p.calls.at(-1),['name-variant-pick',{job_id:'job1',kind:'v_given',text:'하나',include:true}]);
  assert.equal(p.b.job.included_matches,8,'the preview status is the one the server sent back');assert.deepEqual(p.loads,[100],'the list of places is read again where it was');
  assert.deepEqual(p.rows().map(r=>r.check.checked),[true,true]);assert.match(p.rows()[1].text,/일반 낱말도 함께 걸릴 수 있어요/);assert.equal(p.b.excludeBusy,false);
  p.rows()[0].check.checked=false;p.rows()[0].check.onchange();await tick();
  assert.deepEqual(p.calls.at(-1),['name-variant-pick',{job_id:'job1',kind:'v_call',text:'하나',include:false}]);assert.deepEqual(p.rows().map(r=>r.check.checked),[false,true]);
 });
 await ok('nothing is sent while the preview is locked, an answer for an older preview is dropped, and a failure is said in words',async()=>{
  const p=page([variant('v_call','하나')]);p.render();await tick();
  p.locked=true;p.render();assert.equal(p.rows()[0].check.disabled,true);p.rows()[0].check.onchange();await tick();assert.equal(p.calls.length,1);p.locked=false;p.render();
  let release;p.answer=()=>new Promise(r=>{release=r;});p.rows()[0].check.checked=false;p.rows()[0].check.onchange();p.b.epoch++;const kept=p.b.job;
  release({variants:[],total:0,status:{id:'job1',state:'preview_ready',included_matches:0}});await tick();assert.equal(p.b.job,kept,'the newer state of the screen is not overwritten');
  const q=page([variant('v_call','하나')]);q.render();await tick();q.answer=()=>Promise.reject(Error('MD_BATCH_PREVIEW_NOT_READY'));q.rows()[0].check.checked=false;q.rows()[0].check.onchange();await tick();
  assert.match(q.results.textContent,/[가-힣]/);assert.doesNotMatch(q.results.textContent,/MD_BATCH_/);assert.equal(q.b.excludeBusy,false);assert.equal(q.rows()[0].check.checked,true,'the row shows what the server last said');
 });
 await ok('shown only for a ready preview of a list that asked for variants; empty and failed states say so',async()=>{
  for(const options of [{rules:[{pattern_kind:'name_list'}]},{rules:[{pattern_kind:'name'}]},{state:'reading'},{state:'completed'}]){const q=page([variant('v_call','하나')],options);q.render();await tick();assert.equal(q.results.children.length,0);assert.equal(q.calls.length,0);}
  const empty=page([]);empty.render();await tick();assert.match(empty.results.textContent,/찾은 이름 변형이 없어요/);
  const many=page([variant('v_call','하나')],{total:2400});many.render();await tick();assert.match(many.results.textContent,/전체 2400개/);
  const failed=page([]);failed.answer=()=>Promise.reject(Error('MD_BATCH_PREVIEW_NOT_READY'));failed.render();await tick();assert.doesNotMatch(failed.results.textContent,/묶는 중/);
  failed.answer=null;failed.get('of-name-variants-retry').onclick();await tick();assert.equal(failed.calls.length,2);assert.match(failed.results.textContent,/찾은 이름 변형이 없어요/);
 });
 await ok('the option is on the screen, travels with the list rule, is saved with the step and locks with it',async()=>{
  assert.match(html,/<input type="checkbox" id="of-name-variants" checked>이름 변형도 함께 찾기/);
  assert.match(source,/pattern_kind==='name_list'\?\{names:batches\.mask\.names,\.\.\.\(\$\('of-name-variants'\)\.checked\?\{variants:true\}:\{\}\)\}/,'only a ticked option adds the field, so an older preview still matches its rules');
  assert.match(source,/variants:\$\('of-name-variants'\)\.checked,\.\.\.typed/);assert.match(source,/\$\('of-name-variants'\)\.checked=value\.variants\?\?true/);
  assert.match(source,/\$\('of-name-variants'\)\.onchange=\(\)=>\{invalidateBatch\(batches\.mask\);controls\(\);\}/);assert.match(source,/'of-name-style','of-name-variants',/);
  assert.match(source,/renderNameCandidates\(b\);renderNameVariants\(b\);\}/);
  assert.equal(source.split("input.checked=input.defaultChecked;$('of-name-variants').checked=true;").length,3,'both resets of the step turn the option back on');
 });
 console.log(JSON.stringify({passed:checks.length,checks,scope:'real workspace.js lines with a stand-in page; the installed app screen is not driven here'}));
})().catch(e=>{console.error(e);process.exit(1);});
