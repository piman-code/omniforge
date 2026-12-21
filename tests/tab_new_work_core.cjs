const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const src=fs.readFileSync(path.join(__dirname,'../src/omniforge/web_static/workspace.js'),'utf8');
const methods=src.slice(src.indexOf('    canNewTask:'),src.indexOf('    resetView:'));
const batchLine=src.split('\n').find(l=>l.trim().startsWith('const batch=()=>'));
function setup(tab){
 const fields=new Map(),stores=[],published=[];const state={tab,folderEpoch:0,mode:'delete',rules:['old'],bundleId:'old',draftDirty:true};
 const ctx={state,window:{},root:{querySelectorAll:()=>[]},$:id=>{if(!fields.has(id))fields.set(id,{});return fields.get(id)},clearTimeout:()=>{},store:(k,v)=>stores.push([k,v]),renderRules:()=>{},publishBatch:t=>published.push(t),resetResultsScroll:()=>{},render:()=>{},locked:b=>!!b.busy||!!b.job?.worker_active||!!b.job?.cancel_pending||['reading','applying','queued','validating'].includes(b.job?.state),Set,Promise};
 vm.createContext(ctx);vm.runInContext(batchLine+';globalThis.makeBatch=batch;',ctx);
 ctx.batches={md:ctx.makeBatch(),mask:ctx.makeBatch()};for(const [name,b] of Object.entries(ctx.batches))Object.assign(b,{input:'/source/'+name,epoch:5,pageRequest:8,pageLoading:true,offset:100,matches:[{id:name}],job:{id:name,state:'cancelled',worker_active:false},saved:[{name}],rules:[name],names:[name]});
 ctx.conversion={input:'/source/convert',output:'/out',queue:{id:'queue',worker_active:false},busy:false,settingsBusy:false,epoch:4,pageRequest:9,detailEpoch:2,planEpoch:6,excluded:new Set(['id']),tools:{request:2,page:{documents:[1]},filters:{search:'old'}}};
 vm.runInContext('window.OmniForgeWorkspaceTools={'+methods+'};',ctx);return {...ctx,api:ctx.window.OmniForgeWorkspaceTools,stores,published};
}
for(const tab of ['convert','md','mask']){
 const c=setup(tab),other=tab==='mask'?'md':'mask';c.batches[other].busy=true;c.batches[other].job={id:'active-other',state:'reading',worker_active:true};const previous=JSON.stringify(c.batches[other]);
 assert.equal(c.api.canNewTask(tab),true);const original=tab==='convert'?c.conversion:c.batches[tab],epoch=original.epoch,page=original.pageRequest;
 c.api.newView(tab);assert.equal(c.state.tab,tab);assert.equal(JSON.stringify(c.batches[other]),previous);assert.equal(original.input,'');assert.equal(original.epoch,epoch+1);assert.equal(original.pageRequest,page+1);assert.equal(tab==='convert'?original.queue:original.job,null);assert.ok(original.epoch!==epoch&&original.pageRequest!==page,'late request ownership invalidated');
 if(tab!=='convert'){assert.equal(c.batches[tab],original);assert.equal(original.matches.length,0);assert.equal(original.saved.length,0);assert.equal(original.pageLoading,false);assert.deepEqual(c.published,[tab]);}
 assert.ok(c.stores.every(([key])=>tab==='convert'?['input','output','queue'].includes(key):key.startsWith(tab+'-')));
}
for(const tab of ['convert','md','mask']){
 const c=setup(tab),owner=tab==='convert'?c.conversion:c.batches[tab];owner.cancelPending=true;assert.equal(c.api.canNewTask(tab),false);assert.throws(()=>c.api.newView(tab),/WORKER_ALREADY_ACTIVE/);owner.cancelPending=false;c.state.pick={tab};assert.equal(c.api.canNewTask(tab),false);c.state.pick=null;assert.throws(()=>c.api.newView(tab==='convert'?'md':'convert'),/WORKSPACE_TAB_INVALID/);
}
console.log(JSON.stringify({passed:6,scope:'actual core newView/canNewTask extracted methods',checks:['convert/md/mask own epoch/page reset and current tab retained','other active worker state and page preserved','only own persistent pointers cleared','same batch identity keeps stale response guards meaningful','current cancel/picker blocked','confirmation tab mismatch blocked']}));
