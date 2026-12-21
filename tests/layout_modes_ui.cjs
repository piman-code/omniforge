/* Real layout preference and splitter functions in a minimal synthetic DOM.
 * Native geometry and actual-browser interaction are separate acceptance checks. */
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const base=path.resolve(__dirname,'../src/omniforge/web_static');
const shell=fs.readFileSync(path.join(base,'ui_product.js'),'utf8'),tools=fs.readFileSync(path.join(base,'workspace_tools.js'),'utf8');
function fixture(saved,failWrite=false){
 const nodes=new Map(),events=new Map(),storage=new Map(saved?[['omniforge-layout-mode',saved]]:[]);
 class Element{
  constructor(){this.children=[];this.dataset={};this.attributes={};this.style={setProperty:(k,v)=>this.style[k]=v};this.classList={toggle(){}};this.clientWidth=1100;}
  set id(value){this._id=value;nodes.set(value,this);}get id(){return this._id;}
  append(...items){this.children.push(...items);}insertBefore(item){this.children.push(item);}
  setAttribute(k,v){this.attributes[k]=v;}querySelector(s){return this.selectors?.[s]||null;}
 }
 const make=(tag,text)=>{const e=new Element();e.tag=tag;e.textContent=text;return e;};
 const root=new Element(),header=new Element(),panel=new Element(),side=new Element(),right=new Element();
 root.selectors={'.of-top':header};header.selectors={'.of-theme-modes':new Element()};panel.selectors={'.of-side':side,'.of-result':right};nodes.set('of-panel',panel);
 const document={addEventListener:(name,fn)=>{if(!events.has(name))events.set(name,[]);events.get(name).push(fn);},dispatchEvent:event=>{for(const fn of events.get(event.type)||[])fn(event);}};
 const ctx={root,make,n:make,$:id=>nodes.get(id),document,CustomEvent:class{constructor(type,options){this.type=type;this.detail=options.detail;}},localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>{if(failWrite)throw Error('storage unavailable');storage.set(k,v);}},Object,Math,String};
 vm.createContext(ctx);
 vm.runInContext(shell.slice(shell.indexOf('  function installLayoutModes()'),shell.indexOf('  function wrapSide(')),ctx);
 vm.runInContext(tools.slice(tools.indexOf('let structureEpoch='),tools.indexOf('const notice='))+tools.slice(tools.indexOf('function splitter(){'),tools.indexOf('const structureReasons=')),ctx);
 const tab=name=>document.dispatchEvent({type:'omniforge:workspace-rendered',detail:{tab:name}});
 const grip=panel.children[0];return {root,panel,nodes,storage,tab,grip};
}
const f=fixture();assert.equal(f.root.dataset.layoutMode,'notebook');assert.equal(f.nodes.get('of-layout-notebook').attributes['aria-pressed'],'true');
f.tab('mask');assert.equal(f.panel.style['--of-split-left'],'50fr');
f.grip.onkeydown({key:'ArrowLeft',preventDefault(){}});assert.equal(f.panel.style['--of-split-left'],'48fr');
f.nodes.get('of-layout-monitor').onclick();assert.equal(f.root.dataset.layoutMode,'monitor');assert.equal(f.panel.style['--of-split-left'],'38fr');assert.equal(f.storage.get('omniforge-layout-mode'),'monitor');
f.grip.onkeydown({key:'ArrowRight',preventDefault(){}});assert.equal(f.panel.style['--of-split-left'],'40fr');
f.nodes.get('of-layout-notebook').onclick();assert.equal(f.panel.style['--of-split-left'],'48fr');
f.nodes.get('of-layout-monitor').onclick();assert.equal(f.panel.style['--of-split-left'],'40fr');
f.tab('md');assert.equal(f.panel.style['--of-split-left'],'38fr');f.tab('mask');assert.equal(f.panel.style['--of-split-left'],'40fr');
f.grip.ondblclick();assert.equal(f.panel.style['--of-split-left'],'38fr');
const restored=fixture(f.storage.get('omniforge-layout-mode'));assert.equal(restored.root.dataset.layoutMode,'monitor');restored.tab('mask');assert.equal(restored.panel.style['--of-split-left'],'38fr');
assert.equal(fixture('invalid').root.dataset.layoutMode,'notebook');
const failed=fixture(null,true);failed.nodes.get('of-layout-monitor').onclick();assert.equal(failed.root.dataset.layoutMode,'monitor');assert.equal(failed.nodes.get('of-layout-modes').dataset.saveFailed,'true');assert.match(failed.nodes.get('of-layout-status').textContent,/저장 실패/);
console.log(JSON.stringify({passed:true,scope:'real layout/splitter functions; synthetic DOM; no native geometry claim',checks:['default','direct selection','local persistence','restoration','per-mode drag preservation','per-tab preservation','mode reset','invalid saved fallback','storage failure feedback']}));
