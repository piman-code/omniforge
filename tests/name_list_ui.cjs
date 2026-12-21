/* The name list from Excel: after an upload the screen shows which names went in and what was left out, the
 * template's example names can be taken out, the list can be emptied, a file can be dropped on the dialog, and
 * an .xlsx dropped on the native app asks whether it is the name list. The real lines of workspace.js and
 * ux_shell.js run against a small stand-in page. Synthetic names only. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const read=name=>fs.readFileSync(path.resolve(__dirname,'../src/omniforge/web_static',name),'utf8');
const source=read('workspace.js'),shell=read('ux_shell.js');
const line=prefix=>{const found=source.split('\n').find(s=>s.trim().startsWith(prefix));assert.ok(found,prefix);return found;};
const between=(text,from,to)=>{const a=text.indexOf(from),b=text.indexOf(to,a);assert.ok(a>=0&&b>a,from);return text.slice(a,b);};
class El{
 constructor(tag,text,cls){this.tag=tag;this.own=text===undefined?'':String(text);this.className=cls||'';this.children=[];this.dataset={};this.attrs={};this.listeners={};this.parent=null;this.id='';this.disabled=false;this.checked=false;}
 get textContent(){return this.own+this.children.map(c=>c.textContent).join('');}
 set textContent(value){this.own=String(value);this.children=[];}
 append(...items){for(const item of items){item.parent=this;this.children.push(item);}}
 replaceChildren(...items){this.children=[];this.own='';this.append(...items);}
 remove(){if(this.parent)this.parent.children=this.parent.children.filter(c=>c!==this);}
 setAttribute(name,value){this.attrs[name]=value;}
 addEventListener(name,fn){this.listeners[name]=fn;}
 find(id){if(this.id===id)return this;for(const child of this.children){const hit=child.find(id);if(hit)return hit;}return null;}
}
const checks=[];
const ok=async(name,fn)=>{await fn();checks.push(name);};
function page(){
 const excel=new El('button','엑셀 명단 올리기');excel.id='of-excel';
 const boxes=['name','name_list','phone'].map(value=>{const box=new El('input');box.value=value;box.checked=value==='phone';return box;});
 const page={dialog:null,title:'',invalidated:0,calls:[],answer:async()=>({}),excel,boxes};
 const ctx={Object,String,Error,Array,Uint8Array,Promise,btoa:text=>Buffer.from(text,'binary').toString('base64'),
  node:(tag,text,cls)=>new El(tag,text,cls),
  $:id=>id==='of-excel'?excel:page.dialog?.find(id)||null,
  root:{querySelectorAll:()=>boxes,querySelector:()=>boxes[1]},
  batches:{mask:{names:[],epoch:0}},state:{tab:'mask'},
  md:(operation,body)=>{page.calls.push([operation,body]);return page.answer(body);},
  invalidateBatch:b=>{b.epoch++;page.invalidated++;},
  controls:()=>{excel.textContent=ctx.batches.mask.names.length?'엑셀 명단 '+ctx.batches.mask.names.length+'명':'엑셀 명단 올리기';},
  openDialog:(title,body)=>{page.title=title;page.dialog=body;},
  templateLink:()=>new El('button','엑셀 양식 다운로드')};
 vm.createContext(ctx);
 vm.runInContext([line('const errorMessages='),...source.split('\n').filter(s=>s.trim().startsWith('Object.assign(errorMessages,')),line('function readable(error)'),between(source,'  // ---- The name list from Excel','  // The native app hands a dropped file over'),line('function importNameListPath'),
  'globalThis.api={nameListDialog,importNameListPath,nameSource,setNameList};'].join('\n'),ctx);
 page.ctx=ctx;page.open=()=>ctx.api.nameListDialog();page.get=id=>page.dialog.find(id);
 return page;
}
const file=(name,size=10)=>({name,size,arrayBuffer:async()=>new Uint8Array([80,75,3,4]).buffer});
(async()=>{
 await ok('an upload shows the file, how many went in, what was left out, and every name',async()=>{
  const p=page();p.open();assert.equal(p.title,'이름 명단 올리기');assert.equal(p.get('of-name-list'),null,'nothing to show before a list');
  assert.match(p.get('of-name-drop').textContent,/끌어놓거나/);
  p.answer=async()=>({names:['김하나','이두리','박'],count:3,duplicates:2,examples:[],short:1});
  const input=p.get('of-xlsx');input.files=[file('3학년 명단.xlsx')];await input.onchange();
  assert.deepEqual(p.calls.map(c=>[c[0],Object.keys(c[1])]),[['names-import',['xlsx_base64']]]);
  assert.equal(p.get('of-name-list-summary').textContent,'‘3학년 명단.xlsx’ · 3명 반영 · 중복 2개 제외');
  assert.deepEqual(p.get('of-name-list').children.map(c=>c.textContent),['김하나','이두리','박']);
  assert.match(p.get('of-name-short').textContent,/한 글자 이름 1개/);assert.equal(p.get('of-name-examples'),null);
  assert.equal(p.excel.textContent,'엑셀 명단 3명');assert.deepEqual(p.boxes.map(b=>b.checked),[false,true,false]);assert.equal(p.invalidated,1);
  assert.match(p.get('of-excel-status').textContent,/반영된 이름을 확인/);
  p.open();assert.equal(p.title,'이름 명단','the button shows the list again');assert.equal(p.get('of-name-list').children.length,3);assert.match(p.get('of-name-list-summary').textContent,/3학년 명단\.xlsx/);
 });
 await ok('the example names of the template are named and leave only when asked',async()=>{
  const p=page();p.open();p.answer=async()=>({names:['홍길동','허준','김하나'],count:3,duplicates:0,examples:['홍길동','허준'],short:0});
  const input=p.get('of-xlsx');input.files=[file('양식.xlsx')];await input.onchange();
  assert.match(p.get('of-name-examples').textContent,/예시 이름\(홍길동, 허준\)/);assert.deepEqual([...p.ctx.batches.mask.names],['홍길동','허준','김하나'],'never taken out by itself');
  p.get('of-name-examples-drop').onclick();
  assert.deepEqual([...p.ctx.batches.mask.names],['김하나']);assert.equal(p.get('of-name-examples'),null);assert.match(p.get('of-name-list-summary').textContent,/1명 반영/);assert.equal(p.excel.textContent,'엑셀 명단 1명');assert.equal(p.invalidated,2);
  // A list that was only the examples ends empty, and the choice goes with it.
  const q=page();q.open();q.answer=async()=>({names:['홍길동','허준'],count:2,duplicates:0,examples:['홍길동','허준'],short:0});
  const second=q.get('of-xlsx');second.files=[file('양식.xlsx')];await second.onchange();q.get('of-name-examples-drop').onclick();
  assert.deepEqual([...q.ctx.batches.mask.names],[]);assert.equal(q.boxes[1].checked,false);assert.equal(q.excel.textContent,'엑셀 명단 올리기');assert.equal(q.get('of-name-list'),null);
 });
 await ok('a long list shows 200 names and the rest on request; emptying puts everything back',async()=>{
  const p=page();p.open();const names=Array.from({length:230},(_,i)=>'가상'+i);p.answer=async()=>({names,count:230,duplicates:0,examples:[],short:0});
  const input=p.get('of-xlsx');input.files=[file('큰 명단.xlsx')];await input.onchange();
  assert.equal(p.get('of-name-list').children.length,200);assert.match(p.dialog.textContent,/외 30명/);
  p.get('of-name-list-all').onclick();assert.equal(p.get('of-name-list').children.length,230);assert.equal(p.get('of-name-list-all'),null);
  p.get('of-name-list-clear').onclick();
  assert.deepEqual([...p.ctx.batches.mask.names],[]);assert.equal(p.boxes[1].checked,false);assert.equal(p.excel.textContent,'엑셀 명단 올리기');assert.equal(p.get('of-name-list'),null);assert.match(p.get('of-excel-status').textContent,/비웠어요/);assert.equal(p.invalidated,2);
 });
 await ok('a list that came with a saved job has no file name; a replaced list forgets the old counts',async()=>{
  const p=page();p.ctx.batches.mask.names=['김하나','이'];p.open();
  assert.equal(p.get('of-name-list-summary').textContent,'불러온 명단 · 2명 반영');
  p.ctx.batches.mask.names=['홍길동','김하나'];p.open();assert.match(p.get('of-name-examples').textContent,/예시 이름\(홍길동\)/,'a restored list still names the example it holds');p.ctx.batches.mask.names=['김하나','이'];p.open();assert.match(p.get('of-name-short').textContent,/1개/);
  p.ctx.api.setNameList(['박세찬'],{file:'a.xlsx',duplicates:4,examples:[],short:0});p.ctx.batches.mask.names=['최가람'];
  assert.equal(p.ctx.api.nameSource().file,'','counts of another list are not shown for this one');
 });
 await ok('a dropped file is read like a chosen one; other files and refusals say why in plain words',async()=>{
  const p=page();p.open();const drop=files=>{const event={dataTransfer:{files,types:['Files']},preventDefault(){event.prevented=true;},stopPropagation(){event.stopped=true;}};return [p.dialog.listeners.drop(event),event];};
  const over={dataTransfer:{types:['Files']},preventDefault(){},stopPropagation(){over.stopped=true;}};p.dialog.listeners.dragover(over);
  assert.equal(over.stopped,true,'the folder drop of the page never sees it');assert.equal(p.get('of-name-drop').dataset.dropActive,'true');
  p.answer=async()=>({names:['김하나'],count:1,duplicates:0,examples:[],short:0});
  let [,event]=drop([file('명단.XLSX')]);await new Promise(r=>setTimeout(r,5));
  assert.equal(event.stopped,true);assert.deepEqual([...p.ctx.batches.mask.names],['김하나']);assert.equal(p.get('of-name-drop').dataset.dropActive,'false');
  drop([file('명단.xls')]);await new Promise(r=>setTimeout(r,5));assert.match(p.get('of-excel-status').textContent,/엑셀\(\.xlsx\) 파일만/);assert.equal(p.calls.length,1,'not sent');
  drop([file('a.xlsx'),file('b.xlsx')]);assert.match(p.get('of-excel-status').textContent,/하나만/);
  drop([file('큰.xlsx',11*1024*1024)]);await new Promise(r=>setTimeout(r,5));assert.match(p.get('of-excel-status').textContent,/크기 한도/);assert.equal(p.calls.length,1);
  for(const code of ['NAME_LIST_INVALID','NAME_LIST_TOO_LARGE','MD_BATCH_XLSX_HEADER_REQUIRED','NATIVE_MD_INPUT_OUT_OF_SCOPE']){
   p.answer=async()=>{throw Error(code);};drop([file('명단.xlsx')]);await new Promise(r=>setTimeout(r,5));
   const text=p.get('of-excel-status').textContent;assert.match(text,/[가-힣]/,code);assert.doesNotMatch(text,/NAME_LIST_|MD_BATCH_/,code);}
  assert.deepEqual([...p.ctx.batches.mask.names],['김하나'],'a refusal keeps the list that was there');
  // The list changed while the file was being read: the late answer is not adopted.
  p.answer=async()=>{p.ctx.batches.mask.epoch++;return {names:['늦은이름'],count:1};};drop([file('명단.xlsx')]);await new Promise(r=>setTimeout(r,5));
  assert.deepEqual([...p.ctx.batches.mask.names],['김하나']);assert.match(p.get('of-excel-status').textContent,/입력이 바뀌었습니다/);
  // A file that cannot be read says so; a second read while one is under way waits its turn.
  drop([{name:'사라짐.xlsx',size:10,arrayBuffer:async()=>{throw Error('NotReadableError');}}]);await new Promise(r=>setTimeout(r,5));assert.match(p.get('of-excel-status').textContent,/파일을 읽지 못했어요/);
  let release;p.answer=()=>new Promise(r=>{release=()=>r({names:['먼저'],count:1});});drop([file('a.xlsx')]);await new Promise(r=>setTimeout(r,5));
  const before=p.calls.length;drop([file('b.xlsx')]);await new Promise(r=>setTimeout(r,5));assert.equal(p.calls.length,before,'the second file is not sent');assert.match(p.get('of-excel-status').textContent,/다른 명단을 읽는 중/);
  release();await new Promise(r=>setTimeout(r,5));assert.deepEqual([...p.ctx.batches.mask.names],['먼저']);p.ctx.api.setNameList(['김하나'],{file:'명단.xlsx',duplicates:0,examples:[],short:0});
  // While a job runs the button is off; nothing changes the list then.
  p.excel.disabled=true;drop([file('명단.xlsx')]);await new Promise(r=>setTimeout(r,5));assert.match(p.get('of-excel-status').textContent,/지금은 명단을 바꿀 수 없어요/);
  p.get('of-name-list-clear').onclick();assert.deepEqual([...p.ctx.batches.mask.names],['김하나']);
 });
 await ok('the native app hands a path over: the server reads it and the dialog shows what went in',async()=>{
  const p=page();p.answer=async()=>({names:['김하나','이두리'],count:2,duplicates:1,examples:[],short:0});
  assert.equal(p.ctx.api.importNameListPath('/Users/x/명단/3학년.xlsx','3학년.xlsx'),true);await new Promise(r=>setTimeout(r,5));
  assert.equal(JSON.stringify(p.calls),JSON.stringify([['names-import',{path:'/Users/x/명단/3학년.xlsx'}]]));assert.equal(p.get('of-name-list-summary').textContent,'‘3학년.xlsx’ · 2명 반영 · 중복 1개 제외');
  p.ctx.state.tab='md';assert.equal(p.ctx.api.importNameListPath('/Users/x/a.xlsx','a.xlsx'),false);assert.equal(p.ctx.api.importNameListPath('a.xlsx','a.xlsx'),false);
  assert.match(source,/window\.OmniForgeWorkspaceTools=\{\n\s*importNameListPath,/);
 });
 await ok('an .xlsx dropped on 개인정보 가리기 asks which was meant; every other drop asks as before',async()=>{
  const said=[],parents=[],imports=[];let dialog=null,tab='mask',allowed=true,closed=0;
  const w={openDialog:(title,body)=>{dialog={title,body};},closeDialog:()=>{closed++;},importNameListPath:(p,n)=>{imports.push([p,n]);return true;}};
  const ctx={make:(tag,text,cls)=>new El(tag,text,cls),tools:()=>w,say:text=>said.push(text),currentTab:()=>tab,stillAllowed:()=>allowed,nameOf:p=>p.split('/').filter(Boolean).at(-1),
   askParent:(...args)=>{parents.push(args);return true;},root:{omniforgeFolderDropState:()=>({epoch:1})}};
  vm.createContext(ctx);vm.runInContext(between(shell,'  const nameListFile =','  root.omniforgeNativeFolderDropped = (path, fileName, point) => {')+'\nglobalThis.askFile=askFile;',ctx);
  let used=0;const then=()=>{used++;return true;};
  assert.equal(ctx.askFile('mask','/Users/x/명단','3학년.xlsx',then),true);assert.equal(dialog.title,'끌어놓은 엑셀 파일');assert.equal(parents.length,0);
  const [list,use,no]=dialog.body.children.at(-1).children;assert.deepEqual([list.textContent,use.textContent,no.textContent],['이름 명단으로 읽기','이 파일이 든 폴더 고르기','취소']);
  list.onclick();assert.deepEqual(imports,[['/Users/x/명단/3학년.xlsx','3학년.xlsx']]);assert.equal(used,0);
  use.onclick();assert.equal(used,1);assert.equal(imports.length,1);
  allowed=false;list.onclick();use.onclick();assert.equal(imports.length,1);assert.equal(used,1);assert.equal(said.length,2,'a state that changed meanwhile changes nothing');allowed=true;
  ctx.askFile('mask','/Users/x/명단','계획.md',then);ctx.askFile('convert','/Users/x/명단','3학년.xlsx',then);ctx.askFile('links','/Users/x/명단','3학년.XLSX',then);
  assert.equal(parents.length,3,'other files and other tabs keep the folder question');
  assert.equal((shell.match(/askFile\(tab, /g)||[]).length,2,'the native drop and the browser drop both ask through it');
 });
 console.log(JSON.stringify({passed:checks.length,checks,scope:'real workspace.js and ux_shell.js lines with a stand-in page; drops in the installed app are not driven here'}));
})().catch(e=>{console.error(e);process.exit(1);});
