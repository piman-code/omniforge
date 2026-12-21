// Actual web_static/scroll_jump.js in a small synthetic DOM. No server, browser or network.
// Checks that ↑/↓ appear only on a scrollable area (↓ at the top, both in the middle, ↑ at the bottom, none without overflow),
// that a press moves only that area, that an open dialog or [크게 보기] keeps only its own arrows, and that scroll work is one rAF with no polling.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const base=process.argv[2]||path.resolve(__dirname,'../src/omniforge/web_static');
const src=fs.readFileSync(path.join(base,'scroll_jump.js'),'utf8'),css=fs.readFileSync(path.join(base,'scroll_jump.css'),'utf8');
const html=fs.readFileSync(path.join(base,'workspace.html'),'utf8'),web=fs.readFileSync(path.join(base,'../web.py'),'utf8'),ui=fs.readFileSync(path.join(base,'ui_product.js'),'utf8');

class El{
 constructor(tag,doc){this.tagName=String(tag).toUpperCase();this.ownerDocument=doc;this.children=[];this.parentElement=null;this.attributes={};this.hidden=false;this.id='';this.className='';this.textContent='';this.style={};
  this.scrollTop=0;this.scrollHeight=0;this.clientHeight=0;this.clientWidth=0;this.offsetWidth=0;this.offsetHeight=0;this.rect={left:0,top:0,right:0,bottom:0};this.overflowY='visible';}
 append(...cs){for(const c of cs){c.parentElement=this;this.children.push(c);}}
 remove(){if(this.parentElement)this.parentElement.children=this.parentElement.children.filter(c=>c!==this);this.parentElement=null;}
 get isConnected(){let e=this;while(e.parentElement)e=e.parentElement;return e===this.ownerDocument.body;}
 setAttribute(k,v){this.attributes[k]=String(v);}getAttribute(k){return this.attributes[k]??null;}
 focus(){this.ownerDocument.activeElement=this;}
 click(){return this.onclick?.({target:this});}
 get classList(){const el=this,names=()=>String(el.className||'').split(/\s+/).filter(Boolean);return {add:c=>{if(!names().includes(c))el.className=[...names(),c].join(' ');},remove:c=>{el.className=names().filter(x=>x!==c).join(' ');},contains:c=>names().includes(c)};}
 one(s){return s.startsWith('#')?this.id===s.slice(1):s.startsWith('.')?this.classList.contains(s.slice(1)):this.tagName===s.toUpperCase();}
 matches(sel){return sel.split(',').some(part=>{const [a,b]=part.trim().split(/\s+/);if(!b)return this.one(a);if(!this.one(b))return false;for(let e=this.parentElement;e;e=e.parentElement)if(e.one(a))return true;return false;});}
 contains(x){for(let e=x;e;e=e.parentElement)if(e===this)return true;return false;}
 all(){return this.children.flatMap(c=>[c,...c.all()]);}
 querySelectorAll(sel){return this.all().filter(e=>e.matches(sel));}
 querySelector(sel){return this.querySelectorAll(sel)[0]||null;}
 visible(){for(let e=this;e;e=e.parentElement)if(e.hidden)return false;return true;}
 getClientRects(){return this.visible()?[this.rect]:[];}
 getBoundingClientRect(){const r=this.rect;return {...r,width:r.right-r.left,height:r.bottom-r.top};}
}
function page(){
 const listeners={},frames=[],observed=[],doc={listeners,createElement:t=>new El(t,doc),addEventListener:(k,f,o)=>{(listeners[k]||=[]).push({f,o});},dispatchEvent:e=>{for(const {f} of [...(listeners[e.type]||[])])f(e);}};
 doc.body=new El('body',doc);doc.getElementById=id=>doc.body.all().find(e=>e.id===id)||null;
 const mk=(tag,id,cls,parent,setup={})=>{const e=new El(tag,doc);e.id=id||'';e.className=cls||'';Object.assign(e,setup);parent.append(e);return e;};
 const app=mk('div','of-draft','',doc.body);
 const area=(x,y,w,h)=>({rect:{left:x,top:y,right:x+w,bottom:y+h},clientWidth:w-12,offsetWidth:w,clientHeight:h,overflowY:'auto'});
 const panel=mk('main','of-panel','of-main',app,{...area(0,60,1200,700),scrollHeight:700,overflowY:'hidden'});
 const side=mk('div','','of-side-scroll',panel,{...area(0,60,400,600),scrollHeight:600});
 const result=mk('section','','of-result',panel,{rect:{left:410,top:60,right:1200,bottom:760}});
 const list=mk('div','of-results','of-list',result,{...area(410,100,790,600),scrollHeight:3000});
 const overlay=mk('div','of-overlay','',app,{hidden:true});const dialog=mk('div','of-dialog-body','',overlay,{...area(200,100,800,500),scrollHeight:1600});
 const win={innerWidth:1200,innerHeight:800,requestAnimationFrame:f=>{frames.push(f);return frames.length;},cancelAnimationFrame:()=>{},getComputedStyle:e=>({overflowY:e.overflowY}),addEventListener:(k,f,o)=>{(listeners['window:'+k]||=[]).push({f,o});},
  MutationObserver:class{constructor(cb){this.cb=cb;}observe(t,o){observed.push({kind:'mutation',t,o,cb:this.cb});}},ResizeObserver:class{constructor(cb){this.cb=cb;}observe(t){observed.push({kind:'resize',t});}unobserve(){}}};
 const ctx={window:win,document:doc,console,Object,Math,Set,Map,WeakSet};vm.createContext(ctx);vm.runInContext(src,ctx);
 const layer=doc.getElementById('of-scroll-jump-layer');layer.rect={left:0,top:0,right:1200,bottom:800};layer.offsetWidth=1200;
 const flush=()=>{const n=frames.length;for(const f of frames.splice(0))f();return n;};
 const arrows=el=>{const g=layer.children.find(b=>b.getAttribute('aria-label')?.startsWith(label(el)));return g?{box:g,up:g.children[0],down:g.children[1]}:null;};
 const label=el=>({'of-results':'목록','of-dialog-body':'팝업 내용'})[el.id]||(el.className==='of-side-scroll'?'작업 옵션':'?');
 const shown=el=>{const a=arrows(el);if(!a||a.box.hidden)return '';return (a.up.hidden?'':'↑')+(a.down.hidden?'':'↓');};
 return {doc,app,win,ctx,frames,flush,observed,layer,panel,side,result,list,overlay,dialog,arrows,shown};
}

const checks=[];
assert.ok(html.includes('<script src="/vault_sync.js" defer></script><link rel="stylesheet" href="/scroll_jump.css"><script src="/scroll_jump.js" defer></script></head>'),'loaded last in head');
assert.ok(web.includes('"/list_expand.js", "/scroll_jump.js", "/scroll_jump.css"'),'static allow-list');
assert.match(css,/#of-scroll-jump-layer\{position:fixed;inset:0;pointer-events:none;z-index:55\}/);assert.match(css,/@media \(max-width:760px\)/);assert.match(css,/var\(--of-panel\)/);
assert.ok(!/setInterval|setTimeout/.test(src),'no polling or timers');
assert.ok(ui.includes("'of-workspace-top','of-workspace-bottom']"),'menu closes after 맨 위로/맨 아래로');assert.ok(ui.includes('window.OmniForgeScrollJump?.jumpMain(bottom)'),'menu buttons move one area');
checks.push('workspace.html loads scroll_jump.css/js after vault_sync.js; web.py serves both; the layer sits between dialogs (50) and the 더보기 menu (60); no timers; 더보기 buttons close the menu and move one area');

const p=page(),{flush,list,side,panel,shown,arrows,layer}=p;
assert.equal(flush(),1,'first measure');
assert.equal(shown(list),'↓','top: only ↓');assert.equal(shown(side),'','no overflow: hidden');assert.equal(arrows(panel),null,'overflow hidden: no arrows');
const a=arrows(list);assert.equal(a.down.getAttribute('aria-label'),'목록 맨 아래로');assert.equal(a.up.getAttribute('aria-label'),'목록 맨 위로');assert.equal(a.box.getAttribute('role'),'group');
assert.match(a.box.style.transform,/^translate\(\d+px,\d+px\)$/);
const [x,y]=a.box.style.transform.match(/-?\d+/g).map(Number);assert.ok(x>list.rect.left+list.clientWidth/2&&x<list.rect.right,'right side');assert.ok(Math.abs(y+15-(list.rect.top+list.rect.bottom)/2)<=1,'vertical middle for one 30px arrow');
checks.push('only the overflowing list shows arrows (↓ at the top), on its right middle, with Korean aria-labels; areas without overflow or with overflow:hidden show none');

list.scrollTop=1200;side.scrollTop=0;
const scrolls=p.doc.listeners.scroll;assert.equal(scrolls.length,1);assert.deepEqual({...scrolls[0].o},{capture:true,passive:true});
for(let i=0;i<5;i++)scrolls[0].f({target:list});assert.equal(p.frames.length,1,'many scroll events, one frame');flush();
assert.equal(shown(list),'↑↓','middle: both');
list.scrollTop=list.scrollHeight-list.clientHeight;scrolls[0].f({});flush();assert.equal(shown(list),'↑','bottom: only ↑');
checks.push('scroll is watched once (capture, passive) and many events collapse into one animation frame; middle shows ↑↓, bottom shows ↑');

side.scrollHeight=1400;side.scrollTop=300;p.doc.dispatchEvent({type:'omniforge:layout-changed'});flush();assert.equal(shown(side),'↑↓');
arrows(list).up.click();assert.equal(list.scrollTop,0);assert.equal(side.scrollTop,300,'other area untouched');flush();assert.equal(shown(list),'↓');
arrows(list).down.focus();arrows(list).down.click();assert.equal(list.scrollTop,list.scrollHeight);list.scrollTop=list.scrollHeight-list.clientHeight;flush();flush();assert.equal(p.doc.activeElement,arrows(list).up,'focus moves to the remaining arrow');
checks.push('a press moves only its own area (the other keeps its place); when the pressed arrow disappears at the end, keyboard focus moves to the other arrow');

p.overlay.hidden=false;p.doc.dispatchEvent({type:'omniforge:workspace-rendered'});flush();
assert.equal(shown(list),'','behind an open dialog: hidden');assert.equal(shown(side),'');assert.equal(shown(p.dialog),'↓','dialog body arrows');
p.overlay.hidden=true;p.result.classList.add('of-list-expanded');p.result.overflowY='auto';Object.assign(p.result,{clientHeight:700,clientWidth:778,offsetWidth:790,scrollHeight:700});flush();p.doc.dispatchEvent({type:'omniforge:tab-changed'});flush();
assert.equal(shown(side),'','outside [크게 보기]: hidden');assert.ok(shown(list),'expanded list keeps arrows');
checks.push('with a dialog open only the dialog body keeps arrows; with [크게 보기] only the expanded list keeps arrows');

p.result.classList.remove('of-list-expanded');side.hidden=true;flush();p.doc.dispatchEvent({type:'omniforge:tab-changed'});flush();assert.equal(shown(side),'','hidden tab: no arrows');
list.scrollTop=900;flush();assert.equal(p.ctx.window.OmniForgeScrollJump.jumpMain(true),true);assert.equal(list.scrollTop,list.scrollHeight,'largest visible area');
list.scrollHeight=list.clientHeight;flush();assert.equal(shown(list),'','content shrinks: hidden');
const mutation=p.observed.find(o=>o.kind==='mutation');assert.equal(mutation.t,p.app);assert.deepEqual([...mutation.o.attributeFilter],['hidden','class']);
mutation.cb([{target:arrows(list).up}]);assert.equal(p.frames.length,0,'own arrow changes do not re-measure');mutation.cb([{target:list}]);assert.equal(p.frames.length,1);flush();
assert.ok(p.observed.some(o=>o.kind==='resize'&&o.t===list),'size changes observed');
checks.push('hidden tabs and shrunk content show no arrows; [더보기] jump moves the largest visible area; DOM changes re-measure except the arrow layer itself; area size is observed');
console.log(JSON.stringify({passed:checks.length,checks,scope:'actual scroll_jump.js with synthetic DOM; no browser or server'}));
