const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync(require('node:path').resolve(__dirname,'../src/omniforge/web_static/workspace.js'),'utf8');
const elements=new Map();
class Element {
 constructor(tag,text='',cls=''){this.tag=tag;this.textContent=text;this.className=cls;this.children=[];this.hidden=false;this.parent=null;this.disabled=false;this.attributes={};}
 set id(v){this._id=v;elements.set(v,this);} get id(){return this._id;}
 append(...children){for(const c of children){if(c.parent)c.parent.children.splice(c.parent.children.indexOf(c),1);c.parent=this;this.children.push(c);}}
 replaceChildren(...children){this.children.forEach(c=>c.parent=null);this.children=[];this.append(...children);}
 after(child){const p=this.parent;child.parent=p;p.children.splice(p.children.indexOf(this)+1,0,child);}
 setAttribute(k,v){this.attributes[k]=v;}
}
const container=new Element('section'),results=new Element('div');results.id='of-results';container.append(results);
const state={tab:'mask'},pending=[],notices=[];let owner,rendered=0,resets=0,timers=0;
const fresh=()=>({epoch:1,job:{id:'a',state:'reading',total_matches:300},pageRequest:0,pageLoading:false,offset:0,matches:[{id:'original',excluded:true}],browseKind:'',browseTotal:300,saved:[],rules:[{mode:'mask'}]});owner=fresh();
const ctx={console,state,$:id=>elements.get(id),node:(...v)=>new Element(...v),basicTab:()=>['convert','md','mask'].includes(state.tab),current:()=>owner,resetResultsScroll:()=>resets++,setNotice:(b,v)=>notices.push(v),readable:e=>e.message,controls(){},ACTIVE:new Set(['queued','reading','validating','applying']),clearTimeout(){},setTimeout(){timers++;return timers;},md:(action,body)=>new Promise((resolve,reject)=>pending.push({action,body,resolve,reject})),renderBatch(){rendered++;ctx.pager(owner.offset,owner.browseTotal||300,()=>{},()=>{},'곳',owner.pageLoading);}};
vm.createContext(ctx);
for(const name of ['clearPager','placePager','pager','empty','loadMatches','loadSaved','batchShowsSaved','refreshBatchEditability','refreshBatch']){
 const line=source.split('\n').find(l=>new RegExp('^  (?:async )?function '+name+'\\(').test(l));assert.ok(line,name);vm.runInContext(line,ctx);
}
const flush=()=>new Promise(r=>setImmediate(r));
const take=(action)=>{const i=pending.findIndex(p=>p.action===action);assert.ok(i>=0,`pending ${action}`);return pending.splice(i,1)[0];};
const response=(p,items=[{id:'page-'+p.body.offset,excluded:true}])=>p.resolve({items,total:400,offset:p.body.offset});
(async()=>{
 // A running scan never locks navigation; only this page fetch is pending.
 ctx.pager(0,300,()=>{},()=>{},'곳');assert.equal(elements.get('of-results-pager').children[0].children[2].disabled,false);
 const selection=owner.matches[0];let p=ctx.loadMatches(owner,100);let req=take('matches');assert.equal(req.body.offset,100);assert.equal(owner.pageLoading,true);response(req);await p;assert.equal(owner.offset,100);assert.equal(owner.matches[0].excluded,true);assert.equal(selection.excluded,true);assert.equal(owner.pageLoading,false);
 // Old automatic response cannot replace a later explicit page.
 owner=fresh();const old=ctx.loadMatches(owner,0,{background:true});const oldReq=take('matches');p=ctx.loadMatches(owner,100);req=take('matches');response(req);await p;response(oldReq);await old;assert.equal(owner.offset,100);assert.equal(owner.matches[0].id,'page-100');
 // A status refresh during a manual fetch skips its own matches request.
 owner=fresh();p=ctx.loadMatches(owner,100);req=take('matches');let poll=ctx.refreshBatch(owner,1,'a');take('status').resolve({...owner.job,total_matches:400,worker_active:true});await flush();assert.equal(pending.length,0);await poll;response(req);await p;assert.equal(owner.offset,100);
 // A status begun earlier uses the now-selected offset when it finishes.
 owner=fresh();poll=ctx.refreshBatch(owner,1,'a');let status=take('status');p=ctx.loadMatches(owner,200);req=take('matches');response(req);await p;status.resolve({...owner.job,total_matches:400,worker_active:true});await flush();req=take('matches');assert.equal(req.body.offset,200);response(req);await poll;assert.equal(owner.offset,200);
 // Applying with an output path must not reset candidate browsing to zero.
 owner=fresh();owner.offset=100;owner.job.state='applying';owner.job.path='/synthetic/output';poll=ctx.refreshBatch(owner,1,'a');take('status').resolve({...owner.job,worker_active:true});await poll;assert.equal(owner.offset,100);
 // Completed output refresh loads the chosen saved page, not status page zero.
 owner=fresh();owner.offset=100;owner.job={id:'a',state:'completed',path:'/synthetic/output'};poll=ctx.refreshBatch(owner,1,'a');take('status').resolve({...owner.job,documents_artifacts:[{id:'wrong-page-zero'}]});await flush();req=take('saved-documents');assert.equal(req.body.offset,100);response(req);await poll;assert.equal(owner.saved[0].id,'page-100');assert.equal(owner.offset,100);
 // Transition to saved results invalidates an older candidate-page response.
 owner=fresh();p=ctx.loadMatches(owner,100);req=take('matches');poll=ctx.refreshBatch(owner,1,'a');take('status').resolve({id:'a',state:'completed',path:'/synthetic/output'});await flush();response(take('saved-documents'));await poll;response(req);await p;assert.equal(owner.offset,0);assert.equal(owner.saved[0].id,'page-0');
 // Stale errors and different jobs cannot write into the current screen.
 owner=fresh();p=ctx.loadMatches(owner,100);req=take('matches');owner.epoch++;owner.job={id:'new',state:'preview_ready'};req.reject(Error('OLD_ERROR'));await p;assert.equal(notices.length,0);assert.equal(owner.matches[0].id,'original');
 // Type changes reject old responses without touching per-match selection.
 owner=fresh();p=ctx.loadMatches(owner,100);req=take('matches');owner.browseKind='school';let newest=ctx.loadMatches(owner,0);let newReq=take('matches');response(newReq);await newest;response(req);await p;assert.equal(owner.offset,0);assert.equal(owner.matches[0].excluded,true);
 // Shrinking provisional counts request the final valid page once.
 owner=fresh();p=ctx.loadMatches(owner,300);req=take('matches');req.resolve({items:[],total:150});await flush();req=take('matches');assert.equal(req.body.offset,100);response(req);await p;assert.equal(owner.offset,100);
 owner=fresh();p=ctx.loadMatches(owner,100);req=take('matches');req.resolve({items:[],total:0});await flush();req=take('matches');assert.equal(req.body.offset,0);req.resolve({items:[],total:0});await p;assert.equal(owner.offset,0);assert.equal(owner.matches.length,0);assert.equal(owner.pageLoading,false);
 // A second shrink does not recurse indefinitely; previous remains reachable.
 owner=fresh();p=ctx.loadSaved(owner,300);req=take('saved-documents');req.resolve({items:[],total:150});await flush();req=take('saved-documents');req.resolve({items:[],total:20});await p;assert.equal(pending.length,0);ctx.pager(owner.offset,20,()=>{},()=>{});assert.equal(elements.get('of-results-pager').hidden,false);assert.equal(elements.get('of-results-pager').children[0].children[0].disabled,false);
 // Pager is a sibling outside the scrolling list and clears for empty/other tabs.
 ctx.pager(100,300,()=>{},()=>{},'곳');let host=elements.get('of-results-pager');assert.equal(host.parent,container);assert.equal(results.children.includes(host),false);assert.equal(container.children.indexOf(host),container.children.indexOf(results)+1);
 ctx.empty('empty');assert.equal(host.hidden,true);assert.equal(host.children.length,0);
 ctx.pager(0,20,()=>{},()=>{});assert.equal(host.hidden,true);
 state.tab='ai';ctx.pager(0,300,()=>{},()=>{});assert.equal(host.hidden,true);assert.equal(host.children.length,0);
 for(const name of ['renderConvert','renderDetail','renderBatch','renderSaved','renderTabs'])assert.match(source,new RegExp('function '+name+'\\([^)]*\\)\\{\\s*clearPager\\(\\)'));
 assert.equal(pending.length,0);console.log(JSON.stringify({passed:13,checks:['running-page-enabled','old-poll-response-discarded','manual-request-not-replaced-by-poll','late-status-uses-current-page','applying-path-keeps-offset','saved-refresh-keeps-offset','view-transition-invalidates-old-request','stale-error-job-guard','filter-race-preserves-selection','pager-outside-scroll-cleared-on-render-empty-tab','shrinking-total-last-valid-page','zero-total-resets-offset','repeated-shrink-bounded-and-previous-enabled'],scope:'actual extracted paging functions; synthetic DOM and deferred API responses; no app/server/user files touched'},null,2));
})().catch(e=>{console.error(e);process.exitCode=1;});
