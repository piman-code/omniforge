/* Conversion step cards (approved test view, 2026-10-20): step changes, one primary button, read-only
 * summaries of finished cards, stop/error states. Pure model plus a tiny synthetic DOM;
 * real layout, colours and clicks are checked in fixtures/render_flow_cards_ui.cjs. */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=path.resolve(process.argv[2]||path.join(__dirname,'../src/omniforge/web_static'));
const F=require(path.join(base,'flow_steps.js')),M=F.model;
const read=name=>fs.readFileSync(path.join(base,name),'utf8');

// ---- Conversion: which card, which single primary button ----
const library={id:'l',total:16,output_root:'/수업 자료/변환 결과',analysis:{totals:{files:16,empty_files:1,reuse_candidates:2},formats:[{format:'pdf',files:4},{format:'hwpx',files:2},{format:'zip',files:0}],unsupported_formats:{'.zip':1,'.mp4':2}}};
const conv=(extra={})=>({input:'/수업 자료',library,queue:null,busy:false,starting:false,cancelPending:false,selectionDirty:false,selected:5,mayResume:false,retryable:false,order:'auto',naming:'plain',splitPdf:true,markdownWithHtml:true,...extra});
const queue=(state,counts,extra={})=>({id:'q',state,worker_active:state==='running',total:16,counts,...extra});
const cases=[
 ['no folder',conv({input:'',library:null}),'',1,'folder'],
 ['scanning',conv({library:null,busy:true}),'',1,null],
 ['folder analysed',conv(),'',2,'next2'],
 ['starting',conv({starting:true,busy:true}),'starting',3,null],
 ['running',conv({queue:queue('running',{completed:9,running:1,waiting:6})}),'running',3,null],
 ['stopping',conv({queue:queue('running',{completed:9}),cancelPending:true}),'stopping',3,null],
 ['paused',conv({queue:queue('cancelled',{completed:9},{resume_allowed:true}),mayResume:true}),'paused',3,'run'],
 ['protected stop',conv({queue:queue('stopped',{completed:3},{resume_allowed:false})}),'protected',3,null],
 ['finished with failures',conv({queue:queue('finished',{completed:11,reused:2,failed:3}),retryable:true}),'finished',3,'retry'],
 ['finished, retry not allowed',conv({queue:queue('finished',{completed:11,failed:3}),retryable:false}),'finished',3,'open'],
 ['finished cleanly',conv({queue:queue('finished',{completed:14,reused:2})}),'finished',3,'open'],
 ['selection changed after a run',conv({queue:queue('finished',{completed:2}),selectionDirty:true}),'',2,'next2'],
];
for(const [name,v,phase,auto,primary] of cases){
 assert.equal(M.convertPhase(v),phase,name+': phase');assert.equal(M.convertAuto(v,phase),auto,name+': card');
 assert.equal(M.convertPrimary(auto,v,phase),primary,name+': primary');
}
assert.equal(M.convertPrimary(1,conv(),''),'next1','a finished folder card offers "next"');
assert.equal(M.convertPrimary(3,conv(),''),'run','the start button is primary once the user reaches card 3');
assert.equal(M.convertSummary(1,conv({library:null,busy:true}),''),'폴더 확인 중…');
assert.equal(M.convertSummary(2,conv(),''),'5개 선택');
assert.equal(M.convertSummary(3,conv({queue:queue('finished',{completed:11,failed:3}),retryable:true}),'finished'),'끝 · 실패 3개');
assert.equal(M.convertSummary(3,conv({queue:queue('cancelled',{completed:9}),mayResume:true}),'paused'),'멈춤 · 이어하기 가능');
assert.deepEqual(M.convertFormats(conv()),['PDF 4','HWPX 2'],'formats with files only');
assert.deepEqual(M.convertUnsupported(conv()),[{name:'ZIP',files:1},{name:'MP4',files:2}]);
const peek1=M.convertPeek(1,conv(),''),peek2=M.convertPeek(2,conv(),''),peek3=M.convertPeek(3,conv({naming:'date'}),'');
assert.deepEqual(peek1[0],['입력 폴더','/수업 자료']);assert.ok(peek1.some(([l,t])=>l==='건너뜀'&&t.startsWith('3개')),'unsupported files counted');
assert.deepEqual(peek2[0],['대상','5개 선택']);assert.ok(peek2.some(([l,t])=>l==='형식'&&t==='PDF 4 · HWPX 2'));assert.ok(peek2.some(([l,t])=>l==='순서'&&t.includes('작은 파일부터')));
assert.deepEqual(peek3,[['저장 위치','/수업 자료/변환 결과'],['MD 이름','원본 파일명_생성날짜.md']]);

// ---- Card states: finished cards are viewable; [고치기] is separate and hidden while work is locked ----
const setup=M.cardStates(3,2,false,false);
assert.deepEqual(setup.map(s=>s.state),['done','done','now']);assert.deepEqual(setup.map(s=>s.open),[false,false,true]);
assert.deepEqual(setup.map(s=>s.peekable),[true,true,false]);assert.deepEqual(setup.map(s=>s.fix),[true,true,false]);
const done=M.cardStates(3,3,true,true);assert.deepEqual(done.map(s=>s.state),['done','done','done']);assert.deepEqual(done.map(s=>s.open),[false,false,true]);assert.deepEqual(done.map(s=>s.fix),[false,false,false]);assert.deepEqual(done.map(s=>s.peekable),[true,true,false]);
const back=M.cardStates(1,3,false,false);assert.deepEqual(back.map(s=>s.state),['now','done','later']);assert.equal(back.filter(s=>s.open).length,1);

// ---- Synthetic DOM: cards(), paint() and one primary per scope ----
class El{constructor(tag){this.tagName=tag.toUpperCase();this.children=[];this.attrs={};this.dataset={};this.listeners={};this.hidden=false;this.textContent='';this.className='';this.parent=null;}
 append(...n){for(const x of n){x.parent=this;this.children.push(x);}}replaceChildren(...n){this.children=[];this.append(...n);}
 setAttribute(k,v){this.attrs[k]=String(v);}removeAttribute(k){delete this.attrs[k];if(k.startsWith('data-'))delete this.dataset[k.slice(5).replace(/-([a-z])/g,(_,c)=>c.toUpperCase())];}getAttribute(k){return this.attrs[k]??null;}
 addEventListener(t,f){(this.listeners[t]??=[]).push(f);}closest(sel){for(let n=this;n;n=n.parent)if(sel==='.of-step-fix'&&n.className==='of-step-fix')return n;return null;}
 querySelectorAll(sel){const out=[],walk=n=>{for(const c of n.children){if(sel==='[data-flow-primary]'&&c.dataset.flowPrimary!==undefined)out.push(c);walk(c);}};walk(this);return out;}}
const doc={createElement:tag=>new El(tag)},calls=[];
const built=F.cards(doc,'of-convert',{fix:k=>calls.push('fix'+k),peek:k=>calls.push('peek'+k)});
assert.equal(built.box.id,'of-convert-steps');assert.equal(built.box.children.length,3);
const view=(extra={})=>({step:3,auto:3,final:true,locked:true,peek:{},names:{1:'폴더 고르기',2:'변환할 문서 확인',3:'변환하기'},summaries:{1:'16개 문서',2:'16개 대상',3:'완료'},peekLines:k=>[['라벨'+k,'값'+k]],...extra});
F.paint(doc,built,view());
assert.deepEqual([1,2,3].map(k=>built.list[k].card.dataset.state),['done','done','done']);assert.deepEqual([1,2,3].map(k=>built.list[k].body.hidden),[true,true,false]);
assert.deepEqual([1,2,3].map(k=>built.list[k].fix.hidden),[true,true,true],'no [고치기] while locked');
assert.equal(built.list[1].head.getAttribute('role'),'button');assert.equal(built.list[1].head.getAttribute('aria-expanded'),'false');assert.equal(built.list[3].head.getAttribute('role'),null);
F.paint(doc,built,view({peek:{1:true}}));assert.equal(built.list[1].peek.hidden,false);assert.equal(built.list[1].peek.children[0].children[1].textContent,'값1');assert.equal(built.list[1].head.getAttribute('aria-expanded'),'true');assert.equal(built.list[2].peek.hidden,true);
assert.equal(built.list[1].number.textContent,'✓');
// Clicking a head views; [고치기] edits and does not also toggle the view.
built.list[1].head.listeners.click[0]({target:built.list[1].name});built.list[2].fix.onclick({stopPropagation(){}});built.list[2].head.listeners.click[0]({target:built.list[2].fix});
assert.deepEqual(calls,['peek1','fix2']);
F.paint(doc,built,view({step:2,auto:2,final:false,locked:false}));
assert.deepEqual([1,2,3].map(k=>built.list[k].card.dataset.state),['done','now','later']);assert.deepEqual([1,2,3].map(k=>built.list[k].fix.hidden),[false,true,true]);assert.equal([1,2,3].filter(k=>!built.list[k].body.hidden).length,1);
const scope=new El('div'),a=new El('button'),b=new El('button');scope.append(a,b);F.markPrimary(scope,a);F.markPrimary(scope,b);
assert.equal(scope.querySelectorAll('[data-flow-primary]').length,1);assert.equal(b.dataset.flowPrimary,'true');F.markPrimary(scope,null);assert.equal(scope.querySelectorAll('[data-flow-primary]').length,0);

// ---- Source contracts: wiring, untouched MD/privacy primary flag, external-send gates kept ----
const html=read('workspace.html'),convert=read('convert_steps.js');
assert.ok(html.indexOf('/convert_steps.js')>html.indexOf('/note_operations.js'),'conversion cards load after the MD/privacy cards');
assert.ok(html.indexOf('/flow_steps.css')>html.indexOf('/ui_product.css'));
const web=fs.readFileSync(path.join(base,'../web.py'),'utf8');for(const name of ['/flow_steps.js','/flow_steps.css','/convert_steps.js'])assert.ok(web.includes('"'+name+'"'),name+' served');
assert.ok(convert.includes("v.library?.output_vault")&&convert.includes("getElementById('of-tab-vault')?.click()")&&convert.includes('이 결과 폴더는 Obsidian 볼트 안이에요'),'a result folder inside a vault points to the vault sync tab');
assert.ok(!convert.includes('stepPrimary')&&!convert.includes('data-step-primary'),'the conversion layer never touches the MD/privacy primary flag');
for(const id of ["'of-folder'","'of-main-action'","'of-stop'","'of-retry'","'of-finish'"])assert.ok(convert.includes('press('+id+')'),'card button presses the existing control '+id);
for(const name of ['aiAuto','aiConnection','aiPrimary','aiCanSend','aiSummary','aiPeek'])assert.equal(M[name],undefined,'the AI tab model is gone: '+name);
assert.ok(!html.includes('ai_document')&&!web.includes('ai_document.js')&&!web.includes('/api/ai-'),'no AI tab script or route');
console.log('flow steps ui: ok');
