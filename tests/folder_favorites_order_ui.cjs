/* Folder favorites order (2026-11-02): [위로]/[아래로] on every row of the folder dialog swap a folder with its neighbour
 * and save the whole list through folders/favorites-save, so the saved order is the shown order in every tab's picker.
 * The first row's [위로] and the last row's [아래로] stay disabled, also after any other server round trip. Actual
 * favoriteFolders() code with a synthetic DOM and API; no server, browser or installed app. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../src/omniforge/web_static/workspace_tools.js'),'utf8');
const code=source.slice(source.indexOf('function favoriteFolders(){'),source.indexOf('window.OmniForgeFolderFavorites='));
let focused=null;
class El{constructor(tag,text){this.tag=tag;this.textContent=text||'';this.children=[];this.listeners={};this.disabled=false;this.dataset={};}append(...xs){this.children.push(...xs);for(const x of xs)x.parent=this;}replaceChildren(...xs){this.children=[];this.append(...xs);}setAttribute(k,v){this[k]=v;}addEventListener(k,v){this.listeners[k]=v;}querySelectorAll(){return this.children.flatMap(x=>[...(x.tag==='button'?[x]:[]),...x.querySelectorAll()]);}showModal(){}close(){}focus(){focused=this;}remove(){this.parent.children=this.parent.children.filter(x=>x!==this);}async click(){if(!this.disabled)return this.onclick?.();}}
const KEY='omniforge:favorite-folders',ALIASES='omniforge:favorite-aliases';
function setup(store){const root=new El('root');let reject=false,denied=false,saves=0;const ctx={root,n:(t,v)=>new El(t,v),btn:(v,fn)=>{const b=new El('button',v);b.onclick=fn;return b;},w:{rawPickFolder:async()=>null,api:async(a,payload)=>{if(a==='folders/favorites')return {paths:JSON.parse(store[KEY]||'[]'),aliases:JSON.parse(store[ALIASES]||'{}')};if(a==='folders/favorites-save'){saves++;if(denied)throw Error('write failed');store[KEY]=JSON.stringify(payload.paths);store[ALIASES]=JSON.stringify(payload.aliases||{});return {paths:payload.paths,aliases:payload.aliases||{}};}assert.equal(a,'folders/validate');if(reject)throw Error('INVALID_DIRECTORY_PATH');return {path:payload.path};},readable:()=>'접근 오류'},notice(){},console};vm.createContext(ctx);vm.runInContext(code+'globalThis.f=favoriteFolders();',ctx);
 const buttons=()=>root.querySelectorAll(),find=id=>{const walk=e=>[e,...e.children.flatMap(walk)];return walk(root).find(e=>e.id===id);};
 return {root,find,open:()=>ctx.f.choose(async()=>null),setReject:v=>reject=v,setDenied:v=>denied=v,get saves(){return saves},
  shown:()=>buttons().filter(b=>b.className==='of-favorite-pick').map(b=>b.title),
  move:(p,dir)=>buttons().find(b=>b.dataset.favoriteMove===dir&&b.dataset.path===p),
  status:()=>find('of-favorite-status').textContent,settle:()=>new Promise(r=>setImmediate(r))};}
const saved=store=>JSON.parse(store[KEY]);
(async()=>{
 const store={[KEY]:JSON.stringify(['/one','/two','/three']),[ALIASES]:JSON.stringify({'/two':'둘째'})},e=setup(store);let p=e.open();await e.settle();
 // Rows come in the saved order; only the ends are disabled.
 assert.deepEqual(e.shown(),['/one','/two','/three']);
 assert.equal(e.move('/one','up').disabled,true);assert.equal(e.move('/one','down').disabled,false);
 assert.equal(e.move('/two','up').disabled,false);assert.equal(e.move('/two','down').disabled,false);
 assert.equal(e.move('/three','up').disabled,false);assert.equal(e.move('/three','down').disabled,true);
 assert.equal(e.move('/one','up')['aria-label'],'/one · 위로');assert.equal(e.move('/one','down')['aria-label'],'/one · 아래로');
 assert.equal(e.move('/one','up').textContent,'위로');assert.equal(e.move('/three','down').textContent,'아래로');
 // A disabled end button does nothing, not even a save.
 await e.move('/one','up').click();assert.equal(e.saves,0);assert.deepEqual(saved(store),['/one','/two','/three']);
 // [아래로] on the first row swaps it with the second and saves the whole list, aliases included.
 await e.move('/one','down').click();assert.deepEqual(saved(store),['/two','/one','/three']);assert.deepEqual(JSON.parse(store[ALIASES]),{'/two':'둘째'});assert.deepEqual(e.shown(),['/two','/one','/three']);assert.match(e.status(),/순서를 저장/);
 assert.equal(e.find('of-favorite-picker')['aria-busy'],'false');assert.equal(e.move('/two','up').disabled,true,'the new first row');assert.equal(e.move('/one','up').disabled,false,'the moved row is now in the middle');assert.equal(e.move('/one','down').disabled,false);
 assert.equal(focused,e.move('/one','down'),'focus stays on the moved folder\'s button');
 // [위로] twice on the last row takes it to the top; focus falls to [아래로] once [위로] is disabled there.
 await e.move('/three','up').click();assert.deepEqual(saved(store),['/two','/three','/one']);
 await e.move('/three','up').click();assert.deepEqual(saved(store),['/three','/two','/one']);assert.deepEqual(e.shown(),['/three','/two','/one']);
 assert.equal(e.move('/three','up').disabled,true);assert.equal(focused,e.move('/three','down'));assert.equal(e.saves,3);
 // Another server round trip (a refused pick) re-enables the controls, except the end buttons.
 e.setReject(true);await e.root.querySelectorAll().find(b=>b.title==='/two').click();e.setReject(false);assert.match(e.status(),/폴더를 확인하지 못/);
 assert.equal(e.move('/three','up').disabled,true);assert.equal(e.move('/one','down').disabled,true);assert.equal(e.move('/two','up').disabled,false);assert.equal(e.move('/two','down').disabled,false);assert.equal(e.find('of-favorite-add').disabled,false);
 // A failed save keeps the shown and saved order.
 e.setDenied(true);await e.move('/two','up').click();e.setDenied(false);assert.match(e.status(),/저장하지 못/);assert.deepEqual(saved(store),['/three','/two','/one']);assert.deepEqual(e.shown(),['/three','/two','/one']);
 // Deleting the first row: the next one becomes first and its [위로] is disabled.
 await e.root.querySelectorAll().find(b=>b['aria-label']==='/three · 목록에서 삭제').click();assert.deepEqual(e.shown(),['/two','/one']);assert.equal(e.move('/two','up').disabled,true);assert.equal(e.move('/one','down').disabled,true);
 await e.find('of-favorite-cancel').click();assert.equal(await p,null);
 // Reopened later (another tab, or after a restart) the dialog shows the saved order.
 const again=setup(store);p=again.open();await again.settle();assert.deepEqual(again.shown(),['/two','/one']);await again.root.querySelectorAll().find(b=>b.title==='/one').click();assert.equal((await p).path,'/one');
 // One folder: both buttons disabled. No folder: no buttons.
 const one=setup({[KEY]:JSON.stringify(['/only'])});p=one.open();await one.settle();assert.equal(one.move('/only','up').disabled,true);assert.equal(one.move('/only','down').disabled,true);await one.find('of-favorite-cancel').click();await p;
 const none=setup({});p=none.open();await none.settle();assert.equal(none.root.querySelectorAll().filter(b=>b.dataset.favoriteMove).length,0);await none.find('of-favorite-cancel').click();await p;
 console.log(JSON.stringify({passed:12,checks:['rows in saved order with only the end buttons disabled','disabled end button saves nothing','down on the first row swaps and saves list and aliases','end state recomputed after a move','focus follows the moved folder, falling to the other button at an end','up twice reaches the top','end buttons stay disabled after another server round trip','failed save keeps shown and saved order','delete recomputes the ends','reopened dialog shows the saved order','single folder both disabled','empty list no move buttons'],scope:'actual favoriteFolders with synthetic DOM/API; browser layout separate'}));
})().catch(e=>{console.error(e);process.exitCode=1});
