/* 가명으로 바꾸기 on 개인정보 가리기: the shape is sent only for names the user gave, and the 가명 대응표 dialog
 * lists who is written as whom, rewrites one, forgets one, and empties the table only on a second press.
 * The real lines of workspace.js run against a small stand-in page. Synthetic names only. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const source=fs.readFileSync(path.resolve(__dirname,'../src/omniforge/web_static/workspace.js'),'utf8');
const html=fs.readFileSync(path.resolve(__dirname,'../src/omniforge/web_static/workspace.html'),'utf8');
const line=prefix=>{const found=source.split('\n').find(s=>s.trim().startsWith(prefix));assert.ok(found,prefix);return found;};
const between=(from,to)=>{const a=source.indexOf(from),b=source.indexOf(to,a);assert.ok(a>=0&&b>a,from);return source.slice(a,b);};
class El{
 constructor(tag,text,cls){this.tag=tag;this.own=text===undefined?'':String(text);this.className=cls||'';this.children=[];this.attrs={};this.id='';this.disabled=false;this.hidden=false;this.value='';}
 get textContent(){return this.own+this.children.map(c=>c.textContent).join('');}
 set textContent(value){this.own=String(value);this.children=[];}
 append(...items){this.children.push(...items);}
 replaceChildren(...items){this.children=[...items];}
 setAttribute(name,value){this.attrs[name]=value;}
 all(test,out=[]){if(test(this))out.push(this);for(const child of this.children)child.all(test,out);return out;}
 querySelectorAll(){return this.all(e=>e.tag==='button'||e.tag==='input');}
 click(){return this.onclick?.();}
}
function page(table){
 const button=new El('button');
 const p={calls:[],opened:null,fail:null,table:table.map(x=>({...x}))};
 const ctx={Object,String,Error,Array,Promise,dialogEpoch:0,node:(tag,text,cls)=>new El(tag,text,cls),$:id=>{assert.equal(id,'of-alias-table');return button;},
  openDialog:(title,body)=>{ctx.dialogEpoch++;p.opened={title,body};},
  md:(operation,body)=>{p.calls.push([operation,JSON.parse(JSON.stringify(body))]);if(p.fail){const code=p.fail;p.fail=null;return Promise.reject(Error(code));}
   if(body.action==='set')p.table.find(x=>x.name===body.name).alias=body.alias;
   if(body.action==='remove')p.table=p.table.filter(x=>x.name!==body.name);
   if(body.action==='clear')p.table=[];
   return Promise.resolve({aliases:p.table.map(x=>({...x})),total:p.total??p.table.length});}};
 vm.createContext(ctx);
 vm.runInContext([line('const errorMessages='),line('function readable(error)'),between('  // ---- 가명 대응표','  // ---- The name list from Excel')].join('\n'),ctx);
 p.open=async()=>{button.click();await tick();return p.opened.body;};
 p.rows=()=>p.opened.body.all(e=>e.className==='of-alias-row').map(row=>({name:row.all(e=>e.tag==='strong')[0].textContent,input:row.all(e=>e.tag==='input')[0],save:row.all(e=>e.tag==='button')[0],remove:row.all(e=>e.tag==='button')[1]}));
 p.status=()=>p.opened.body.all(e=>e.id==='of-alias-status')[0].textContent;p.clear=()=>p.opened.body.all(e=>e.id==='of-alias-clear')[0];
 return p;
}
function rules(style,types,options={}){
 const values={'of-mask-literal':{value:options.literal||''},'of-mask-phrases':{value:''},'of-school-names':{value:''},'of-mask-all':{checked:!!options.all},'of-mask-style':{value:'type'},'of-name-style':{value:style},'of-name-variants':{checked:true}};
 const ctx={Set,Error,Array,$:id=>values[id],root:{querySelectorAll:()=>types.map(value=>({value}))},batches:{mask:{names:['김하나']}}};
 vm.createContext(ctx);vm.runInContext(line('function maskRules(')+'\nglobalThis.maskRules=maskRules;',ctx);
 return JSON.parse(JSON.stringify(ctx.maskRules())).map(r=>[r.pattern_kind,r.mask_style]);
}
const tick=()=>new Promise(r=>setTimeout(r,5));
const checks=[];const ok=async(name,fn)=>{await fn();checks.push(name);};
(async()=>{
 await ok('the page offers the shape, and its table button and note stay away until it is chosen',async()=>{
  assert.match(html,/<select aria-label="이름 가림 형식" id="of-name-style">.*<option value="alias">가명으로 바꾸기 · 학생A, 학생B<\/option><\/select>/);
  assert.match(html,/<div id="of-alias-row" hidden>.*<button type="button" id="of-alias-table">가명 대응표<\/button>/);
  assert.ok(line("{const on=value=>").includes("$('of-alias-row').hidden=$('of-name-style').value!=='alias'||$('of-mask-all').checked;"));
 });
 await ok('a pseudonym is asked for a listed or typed name; a name the app only guessed is masked in the middle',async()=>{
  assert.deepEqual(rules('alias',['literal','name','name_list','phone'],{literal:'박서연'}),[['literal','alias'],['name','middle'],['name_list','alias'],['phone','type']]);
  assert.deepEqual(rules('first',['name','name_list']),[['name','first'],['name_list','first']]);
  assert.deepEqual(rules('alias',['name_list'],{all:true}),[['name_list','marker']]);
 });
 await ok('the dialog lists who is written as whom',async()=>{
  const p=page([{name:'김하나',alias:'학생A'},{name:'박서연',alias:'학생B'}]);await p.open();
  assert.equal(p.opened.title,'가명 대응표');assert.deepEqual(p.calls,[['name-alias',{action:'list'}]]);
  assert.deepEqual(p.rows().map(r=>[r.name,r.input.value]),[['김하나','학생A'],['박서연','학생B']]);
  assert.equal(p.status(),'지금 2명');assert.equal(p.clear().hidden,false);
  const said=p.opened.body.textContent;for(const part of ['이 Mac에만','결과 폴더','실명이 한 곳이라도 남으면','이미 만든 미리보기','되돌리는 기능은 없습니다','원본도 바뀝니다','조사는 고치지 않습니다'])assert.ok(said.includes(part),part);
 });
 await ok('an empty table says how one comes to be, and has nothing to empty',async()=>{
  const p=page([]);await p.open();assert.equal(p.rows().length,0);assert.ok(p.status().includes('아직 가명을 받은 사람이 없어요'));assert.equal(p.clear().hidden,true);
 });
 await ok('a pseudonym is rewritten as typed, trimmed; a refusal is said in words and the table stays',async()=>{
  const p=page([{name:'김하나',alias:'학생A'},{name:'박서연',alias:'학생B'}]);await p.open();
  let row=p.rows()[0];row.input.value='  반장 ';row.save.click();await tick();
  assert.deepEqual(p.calls.at(-1),['name-alias',{action:'set',name:'김하나',alias:'반장'}]);assert.equal(p.rows()[0].input.value,'반장');assert.ok(p.status().includes('김하나 → 반장'));assert.ok(p.status().includes('다음 미리보기부터'));
  for(const [code,part] of [['MD_BATCH_NAME_ALIAS_TAKEN','이미 쓰는 가명'],['MD_BATCH_NAME_ALIAS_HOLDS_NAME','실명'],['MD_BATCH_NAME_ALIAS_INVALID','쓸 수 없는 글자'],['MD_BATCH_NAME_ALIAS_NOT_FOUND','대응표에 없는'],['MD_BATCH_NAME_ALIAS_LIMIT','5,000명'],['MD_BATCH_NAME_ALIAS_CLASH','실명'],['MD_BATCH_NAME_ALIAS_NO_LABEL','붙일 수 없어요']]){
   p.fail=code;row=p.rows()[1];row.input.value='x';row.save.click();await tick();assert.ok(p.status().includes(part),code+': '+p.status());assert.equal(p.rows().length,2);assert.equal(p.rows()[1].save.disabled,false);}
  let pressed=false;row=p.rows()[1];row.save.onclick=()=>{pressed=true;};row.input.onkeydown({key:'Enter',preventDefault(){}});assert.ok(pressed,'Enter in the box is 고치기');
 });
 await ok('one person is forgotten; the table is emptied only on a second press',async()=>{
  const p=page([{name:'김하나',alias:'학생A'},{name:'박서연',alias:'학생B'}]);await p.open();
  p.rows()[0].remove.click();await tick();assert.deepEqual(p.calls.at(-1),['name-alias',{action:'remove',name:'김하나'}]);assert.deepEqual(p.rows().map(r=>r.name),['박서연']);
  const before=p.calls.length;p.clear().click();await tick();assert.equal(p.calls.length,before,'the first press only asks');assert.ok(p.clear().textContent.includes('한 번 더'));
  p.clear().click();await tick();assert.deepEqual(p.calls.at(-1),['name-alias',{action:'clear'}]);assert.equal(p.rows().length,0);assert.equal(p.clear().hidden,true);assert.ok(p.status().includes('학생A부터 새로'));
 });
 await ok('a long table says how many it left out, and an answer for a closed dialog is dropped',async()=>{
  const p=page([{name:'김하나',alias:'학생A'}]);p.total=2500;await p.open();assert.ok(p.opened.body.textContent.includes('전체 2500명'));
  const q=page([{name:'김하나',alias:'학생A'}]);await q.open();const first=q.opened.body;await q.open();
  assert.notEqual(q.opened.body,first);assert.equal(q.rows().length,1);
 });
 console.log('name_alias_ui: '+checks.length+' checks passed');
})().catch(error=>{console.error(error);process.exit(1);});
