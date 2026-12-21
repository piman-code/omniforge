// Actual web_static/list_expand.js on the 문서 변환 result area in a small synthetic DOM.
// No server, browser or network. Checks that [크게 보기] grows the same .of-result element (table, checks and pager kept),
// locks page scroll, and returns with [작게 보기], Esc (after an open dialog) and a tab change.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const base=process.argv[2]||path.resolve(__dirname,'../src/omniforge/web_static');
const src=fs.readFileSync(path.join(base,'list_expand.js'),'utf8'),html=fs.readFileSync(path.join(base,'workspace.html'),'utf8');
const css=fs.readFileSync(path.join(base,'workspace.css'),'utf8'),web=fs.readFileSync(path.join(base,'../web.py'),'utf8');

class El{
 constructor(tag,doc){this.tagName=String(tag).toUpperCase();this.ownerDocument=doc;this.children=[];this.parentElement=null;this.attributes={};this.hidden=false;this.id='';this.className='';this.textContent='';this.checked=false;this.type='';}
 append(...cs){for(const c of cs){c.parentElement=this;this.children.push(c);}}
 setAttribute(k,v){this.attributes[k]=String(v);}getAttribute(k){return this.attributes[k]??null;}
 focus(){this.ownerDocument.activeElement=this;}
 click(){return this.onclick?.({target:this});}
 get classList(){const el=this,names=()=>String(el.className||'').split(/\s+/).filter(Boolean);return {add:c=>{if(!names().includes(c))el.className=[...names(),c].join(' ');},remove:c=>{el.className=names().filter(x=>x!==c).join(' ');},contains:c=>names().includes(c)};}
 closest(sel){const c=sel.replace(/^\./,'');for(let e=this;e;e=e.parentElement)if(e.classList.contains(c))return e;return null;}
 all(){return this.children.flatMap(c=>[c,...c.all()]);}
}
function page(){
 const listeners={},doc={listeners,createElement:t=>new El(t,doc),addEventListener:(k,f)=>{(listeners[k]||=[]).push(f);},removeEventListener:(k,f)=>{listeners[k]=(listeners[k]||[]).filter(x=>x!==f);},dispatchEvent:e=>{for(const f of [...(listeners[e.type]||[])])f(e);}};
 doc.body=new El('body',doc);doc.documentElement=new El('html',doc);doc.getElementById=id=>doc.body.all().find(e=>e.id===id)||null;
 const mk=(tag,id,cls,parent)=>{const e=new El(tag,doc);e.id=id||'';e.className=cls||'';parent.append(e);return e;};
 const panel=mk('main','of-panel','of-main',doc.body),result=mk('section','','of-result',panel),heading=mk('div','','of-heading',result);
 mk('h2','of-result-title','',heading);const button=mk('button','of-results-expand','of-list-expand',heading);mk('span','of-state','of-status',heading);
 const list=mk('div','of-results','of-list',result),table=mk('table','','of-table',list),box=mk('input','of-page-select','',table);box.type='checkbox';box.checked=true;
 const pager=mk('nav','of-results-pager','of-results-pager',result);mk('div','of-overlay','',doc.body).hidden=true;
 const ctx={window:{},document:doc,console,Object,String};vm.createContext(ctx);vm.runInContext(src,ctx);
 return {doc,ctx,result,button,list,table,box,pager};
}

const checks=[];
assert.ok(html.includes('<h2 id="of-result-title">변환 준비</h2><button id="of-results-expand" type="button" class="of-list-expand" aria-pressed="false">크게 보기</button>'),'button sits in the result heading');
assert.ok(html.indexOf('<script src="/list_expand.js" defer></script>')>html.indexOf('<script src="/workspace.js" defer></script>')&&html.indexOf('<script src="/list_expand.js" defer></script>')<html.indexOf('<script src="/vault_sync.js" defer></script>'));
assert.ok(web.includes('"/list_expand.js"'),'static allow-list');
assert.match(css,/\.of-list-expanded\{position:fixed!important;inset:16px!important;z-index:45!important/);assert.match(css,/html\.of-list-expand-lock[^{]*\{overflow:hidden!important\}/);
checks.push('workspace.html puts [크게 보기] in the 문서 변환 result heading; list_expand.js is served and loaded before vault_sync.js; CSS sits under the dialog layer');

const p=page(),{doc,result,button,list,table,box,pager}=p;
assert.equal(button.textContent,'크게 보기');assert.equal(button.getAttribute('aria-pressed'),'false');assert.equal((doc.listeners.keydown||[]).length,0,'nothing watched while small');
button.click();
assert.equal(result.classList.contains('of-list-expanded'),true);assert.equal(doc.documentElement.classList.contains('of-list-expand-lock'),true);
assert.equal(button.textContent,'작게 보기');assert.equal(button.getAttribute('aria-pressed'),'true');assert.equal(doc.activeElement,button);
assert.equal(doc.getElementById('of-results'),list);assert.equal(list.parentElement,result);assert.equal(table.parentElement,list);assert.equal(pager.parentElement,result);assert.equal(box.checked,true);
assert.equal(doc.body.all().filter(e=>e.id==='of-results').length,1,'no copy of the list');
checks.push('[크게 보기] adds a class to the same .of-result (table, page checkbox and pager stay the same elements) and locks page scroll');
doc.getElementById('of-overlay').hidden=false;doc.dispatchEvent({type:'keydown',key:'Escape'});assert.equal(result.classList.contains('of-list-expanded'),true,'open dialog closes first');
doc.getElementById('of-overlay').hidden=true;doc.dispatchEvent({type:'keydown',key:'Enter'});assert.equal(result.classList.contains('of-list-expanded'),true);
doc.dispatchEvent({type:'keydown',key:'Escape'});
assert.equal(result.classList.contains('of-list-expanded'),false);assert.equal(doc.documentElement.classList.contains('of-list-expand-lock'),false);assert.equal(button.textContent,'크게 보기');assert.equal((doc.listeners.keydown||[]).length,0);
checks.push('Esc returns to normal size (an open dialog takes Esc first) and removes the key listener');
button.click();button.click();assert.equal(result.classList.contains('of-list-expanded'),false,'[작게 보기]');
button.click();doc.dispatchEvent({type:'omniforge:tab-changed',detail:{tab:'md',previous:'convert'}});assert.equal(result.classList.contains('of-list-expanded'),false,'tab change returns');
assert.equal(p.ctx.window.OmniForgeListExpand.expanded(),false);
checks.push('[작게 보기] and a tab change also return to normal size');
console.log(JSON.stringify({passed:checks.length,checks,scope:'actual list_expand.js with synthetic DOM; no browser or server'}));
