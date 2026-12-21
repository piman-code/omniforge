const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const root=path.resolve(__dirname,'../src/omniforge/web_static'),policy=require(path.join(root,'selection_policy.js'));
const valid={id:'a',bytes:20,state:'waiting',eligible:true};
assert.equal(policy.document(valid).allowed,true);
for(const [item,code] of [[{bytes:0},'SOURCE_EMPTY'],[{bytes:null},'SOURCE_SIZE_UNKNOWN'],[{bytes:undefined},'SOURCE_SIZE_UNKNOWN'],[{bytes:-1},'SOURCE_SIZE_UNKNOWN'],[{metadata_only:true},'HISTORY_ONLY'],[{state:'completed'},'PRESERVED_DOCUMENT'],[{state:'reused'},'PRESERVED_DOCUMENT'],[{state:'running'},'PRESERVED_DOCUMENT'],[{admission_error:'INVALID'},'ADMISSION_BLOCKED'],[{comparison:{status:'matched'}},'MATCHED'],[{comparison:{status:'review'}},'COMPARISON_REVIEW']]){
 const decision=policy.document({...valid,...item});assert.equal(decision.allowed,false,code);assert.equal(decision.code,code);assert.ok(decision.reason);
}
for(const context of [{busy:true},{settingsBusy:true},{queue:{state:'running',worker_active:true}},{queue:{state:'finished'}},{queue:{state:'stopped',worker_active:false}},{queue:{state:'cancelled',worker_active:false}},{queue:{state:'interrupted',worker_active:false}}])assert.equal(policy.document(valid,context).allowed,false);
assert.equal(policy.document(valid,{queue:{state:'finished',worker_active:false}}).allowed,true);
assert.equal(policy.document(valid,{compare:true}).allowed,false);
assert.equal(policy.document({...valid,comparison:{status:'missing'}},{compare:true}).allowed,true);
assert.equal(policy.document(valid,{compareDirty:true}).allowed,false);
let decision=policy.page([valid,{...valid,id:'zero',bytes:0},{...valid,id:'unknown',bytes:null}],new Set(['a','zero','unknown','hidden']));assert.deepEqual(decision.selectedIds,['a']);assert.equal(decision.all,true);
decision=policy.page([{...valid,id:'next'}],new Set(['a']));assert.deepEqual(decision.selectedIds,[]);assert.equal(decision.all,false);
const source=fs.readFileSync(path.join(root,'workspace.js'),'utf8');
const lines=prefix=>source.split('\n').find(line=>line.trim().startsWith(prefix));
let calls=[],notices=[];
const conversion={tools:{page:{documents:[valid]},compare:null},excluded:new Set(['hidden']),input:'/synthetic',queue:null,library:{input_root:'/synthetic'},selectionDirty:true};
const context={window:{OmniForgeSelection:policy},conversion,state:{vaultBusy:false},VAULT_BUSY:'볼트에 넣기가 끝날 때까지 문서 변환은 시작할 수 없어요.',Set,resumableQueue:()=>false,defaultConversionOutput:()=>true,protectedQueue:()=>false,setNotice:(o,t)=>notices.push(t),controls(){},api:async(...args)=>calls.push(args)};
vm.createContext(context);vm.runInContext(['function selectionContext','function selectionLocked','function selectionLockReason','function eligibleDocument','function conversionSelection','function mayResumeConversion'].map(lines).join('\n'),context);
const begin=source.indexOf('  async function runConversion()'),end=source.indexOf('  async function retryConversion()',begin);vm.runInContext(source.slice(begin,end),context);
(async()=>{
 await context.runConversion();assert.equal(calls.length,0);assert.ok(notices.length); // Hidden/stale IDs cannot create a queue.
 context.state.vaultBusy=true;conversion.tools.page.documents=[valid];conversion.excluded=new Set();await context.runConversion();assert.equal(calls.length,0,'a running vault sync holds the worker: no folder registration');assert.equal(notices.at(-1),context.VAULT_BUSY);context.state.vaultBusy=false;conversion.excluded=new Set(['hidden']);
 conversion.tools.page.documents=[{...valid,bytes:null}];conversion.excluded=new Set(['a']);await context.runConversion();assert.equal(calls.length,0);
 // Same components as production; every non-fixture request is denied, never forwarded.
 const fixture=require('./fixtures/product_ui.cjs');let handler;
 const state=await fixture.install({route:async(pattern,h)=>{assert.equal(pattern,'**/*');handler=h;}},{'GET /api/session':{token:'synthetic'}});
 const request=(url,method='GET')=>({request:()=>({url:()=>url,method:()=>method}),fulfill:async value=>value,abort:async reason=>({abort:reason})});
 const html=await handler(request(fixture.origin+'/'));assert.equal(html.body.toString(),fs.readFileSync(path.join(root,'workspace.html'),'utf8'));assert.match(html.body.toString(),/selection_policy.js/);
 assert.equal((await handler(request('https://example.com/private'))).abort,'blockedbyclient');
 assert.equal((await handler(request(fixture.origin+'/api/markdown-batch/apply','POST'))).status,409);
 assert.equal((await handler(request(fixture.origin+'/api/session'))).status,200);assert.equal(state.blocked.length,2);
 console.log(JSON.stringify({passed:true,scope:'selection policy and actual submit guard; offline adapter contract, not browser/native rendering',cases:27}));
})().catch(error=>{console.error(error);process.exitCode=1;});
