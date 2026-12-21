// Exercise the actual asynchronous product functions with controlled response order.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync(path.resolve(__dirname,'../src/omniforge/web_static/workspace.js'),'utf8');
const line=prefix=>source.split('\n').find(s=>s.trim().startsWith(prefix));
const b={epoch:1,job:{id:'job',state:'reading'},pageRequest:0,offset:0,matches:[]};
let pending=[],renders=0,timers=0;
const ctx={current:()=>b,md:(operation,payload)=>new Promise(resolve=>pending.push({operation,payload,resolve})),renderBatch:()=>renders++,resetResultsScroll(){},controls(){},setNotice(){},readable:()=>'',ACTIVE:new Set(['queued','reading','validating','applying']),clearTimeout(){},setTimeout(){timers++;return timers;}};
vm.createContext(ctx);vm.runInContext([line('async function loadMatches('),line('async function loadSaved('),line('function batchShowsSaved('),line('function refreshBatchEditability('),line('async function refreshBatch(')].join('\n'),ctx);
(async()=>{
 const first=ctx.loadMatches(b,0),second=ctx.loadMatches(b,100);
 pending[1].resolve({items:[{id:'new-page'}]});await second;const rendersAfterLatest=renders;pending[0].resolve({items:[{id:'old-page'}]});await first;
 assert.equal(b.matches[0].id,'new-page');assert.equal(b.offset,100);assert.equal(renders,rendersAfterLatest);assert.equal(b.pageLoading,false);
 pending=[];const old=ctx.loadMatches(b,0);b.epoch++;pending[0].resolve({items:[{id:'stale'}]});await old;assert.equal(b.matches[0].id,'new-page');b.pageRequest++;b.pageLoading=false;
 // Partial results become visible while reading, then cancellation preserves them.
 pending=[];b.offset=0;b.matches=[];b.job={id:'job',state:'reading',total_matches:0};
 const reading=ctx.refreshBatch(b,b.epoch,'job');pending[0].resolve({id:'job',state:'reading',total_matches:1});await new Promise(setImmediate);
 assert.equal(pending[1].operation,'matches');pending[1].resolve({items:[{id:'partial',before:'synthetic'}]});await reading;
 assert.equal(b.matches[0].id,'partial');assert.equal(timers,1);
 pending=[];const cancel=ctx.refreshBatch(b,b.epoch,'job');pending[0].resolve({id:'job',state:'cancelled',total_matches:1});await cancel;
 assert.equal(b.matches[0].id,'partial');assert.equal(b.job.state,'cancelled');assert.equal(timers,1);
 console.log(JSON.stringify({passed:true,checks:['late page response discarded','changed epoch discarded','reading displays partial results','cancel preserves partial results and does not poll'],scope:'actual async functions; synthetic transport, no native UI'}));
})().catch(e=>{console.error(e);process.exitCode=1;});
