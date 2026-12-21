const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const root=process.env.OMNIFORGE_STOP_SOURCE||path.resolve(__dirname,'../src/omniforge/web_static');
const source=fs.readFileSync(path.join(root,'workspace.js'),'utf8');
const elements=new Map(),$=id=>{if(!elements.has(id))elements.set(id,{});return elements.get(id);};
let stateText='',tone='';
const ctx={$ ,Number,Math,conversion:{queue:null,selectAll:false,excluded:new Set(),tools:{},detail:true},publishWorkspace(){},renderFolderAnalysis(){},document:{dispatchEvent(){}},CustomEvent:class{},count(){},progress(){},stats(){},status:(s,t)=>{stateText=s;tone=t},finish(){},protectedQueue:q=>q?.state==='stopped',selectionLockReason:()=>'',ignoredSummary:()=>'',renderDetail(){}};
vm.createContext(ctx);vm.runInContext(source.slice(source.indexOf('  function renderConversionContent(){'),source.indexOf('  async function openDetail(')),ctx);
for(const scenario of [
 {state:'finished',counts:{completed:3,skipped:510},pattern:/제외/,no:/^완료$/,tone:'warn'},
 {state:'cancelled',counts:{completed:3,waiting:510},pattern:/멈춤/,no:/완료/},
 {state:'interrupted',counts:{completed:3,waiting:510},pattern:/멈춤/,no:/완료/},
 {state:'stopped',counts:{completed:3,waiting:510},pattern:/보호 중단/,no:/완료/},
 {state:'finished',counts:{completed:513},pattern:/완료/},
]){
 ctx.conversion.queue={...scenario,total:513,worker_active:false};ctx.renderConversionContent();
 console.log(JSON.stringify({state:scenario.state,counts:scenario.counts,label:stateText,tone}));
 assert.match(stateText,scenario.pattern);if(scenario.no)assert.doesNotMatch(stateText,scenario.no);if(scenario.tone)assert.equal(tone,scenario.tone);
}
