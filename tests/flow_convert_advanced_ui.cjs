/* 2단위 (2026-11-03): 문서 변환 (tab key `convert`) is the folded "고급: 변환 결과를 볼트 밖 폴더에 따로 저장" area inside
 * ① 원본→볼트 동기화. Opening it shows the whole conversion screen (sub-menu with 품질 다시 확인 · 엔진·출력 · 한글 도구,
 * panel, extension panels); folding it returns to the sync screen. The key, the route, the saved records and the
 * no-parallel rule (WORKER_ALREADY_ACTIVE) are untouched. Actual workspace.js tab code in a synthetic DOM, the served
 * HTML/CSS/JS text, and the ux_shell.js model; layout in a real browser is in fixtures/render_product_ui.cjs. */
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const base=path.resolve(process.argv[2]||path.join(__dirname,'../src/omniforge/web_static'));
const read=name=>fs.readFileSync(path.join(base,name),'utf8');
const checks=[];const ok=(name,fn)=>{fn();checks.push(name);};
const html=read('workspace.html'),src=read('workspace.js'),shell=read('ux_shell.js'),M=require(path.join(base,'ux_shell.js')).model;
const nav=html.slice(html.indexOf('<nav class="of-tabs"'),html.indexOf('</nav>')+6);
const advanced=html.slice(html.indexOf('<section id="of-convert-advanced"'),html.indexOf('</section>',html.indexOf('<section id="of-convert-advanced"'))+10);

ok('served page: the 고급 header (id of-tab-convert, key convert) sits inside ① right above the conversion sub-menu, folded, not in the tab bar',()=>{
 assert.ok(!nav.includes('of-tab-convert')&&!nav.includes('문서 변환'),'no 문서 변환 tab button');
 assert.ok(advanced.startsWith('<section id="of-convert-advanced" class="of-convert-advanced" hidden data-open="false"'),'hidden until ① is shown, folded');
 assert.ok(html.indexOf('<section id="of-convert-advanced"')<html.indexOf('<nav id="of-conversion-nav"')&&html.indexOf('<nav id="of-conversion-nav"')-html.indexOf('</section>',html.indexOf('<section id="of-convert-advanced"'))===10,'directly above the conversion sub-menu, so the open screen follows the header');
 assert.ok(advanced.includes('<button id="of-tab-convert" data-tab="convert" type="button" aria-expanded="false" aria-controls="of-panel"'),'same key as before, a disclosure button now');
 assert.ok(advanced.includes('볼트 없이 변환만 하기</button>'),'the agreed wording');
 assert.ok(advanced.includes('<small id="of-convert-advanced-state" role="status" hidden></small>'),'a state line for a running or stopped conversion');
 assert.ok(advanced.includes('Obsidian을 안 써도 돼요. 원본 폴더 안 ‘변환 결과’에 노트만 만들어요. 품질 다시 확인·엔진·한글 도구도 여기 있어요.'));
 for(const label of ['품질 다시 확인','엔진·출력','한글 도구'])assert.ok(html.includes('>'+label+'</button>'),label+' still in the conversion sub-menu');
 assert.ok(html.includes('<button id="of-tab-vault" role="tab" aria-selected="true"'),'① opens first');
 assert.ok(src.includes("initialPath==='/md-batch'||initialPath==='/cleanup'?'mask':'vault'")&&src.includes("state.workTab=['convert','md','mask'].includes(state.tab)?state.tab:'convert';"),'/ opens ①; the left pane owner starts as convert');
 assert.ok(src.includes("if($('of-tab-convert'))$('of-tab-convert').onclick=()=>selectTab(state.tab==='convert'?'vault':'convert');"),'header toggles convert ↔ vault');
 assert.ok(read('smart.js').includes("document.getElementById('of-tab-convert').getAttribute('aria-expanded')==='true'"),'the sub-menu reads the disclosure state');
 assert.ok(read('ui_product.js').includes("const showConversion = () => { window.OmniForgeWorkspaceTools?.selectTab?.('convert');"),'the progress-line buttons select convert directly (works from any tab)');
 const css=read('ux_shell.css');for(const sel of ['.of-convert-advanced{','.of-convert-advanced[data-open=true]>button','.of-convert-advanced-mark::before','#of-convert-advanced-state[data-tone=info]','[data-open=true]>.of-convert-advanced-note{display:none}'])assert.ok(css.includes(sel),sel);
 assert.doesNotMatch(css,/#[0-9a-f]{3,8}\b|rgba?\(|hsla?\(|light-dark\(/i,'colours only from --of-* tokens');
 assert.ok(shell.includes("doc.addEventListener('omniforge:workspace-status', event => { const d = event.detail; if (!d || !('queue' in d)) return; advancedQueue = d.queue; advancedResume = !!d.canResume; paintAdvanced(); });")&&shell.includes("doc.addEventListener('omniforge:queue-status', event => { if (event.detail) advancedQueue = event.detail; paintAdvanced(); });"),'state line repeats published status; no polling of its own');
});

// ---- Actual workspace.js tab functions (renderTabs, selectTab, render) in a synthetic DOM, as workspace_tabs.cjs does.
const elements=new Map(),listeners=new Map(),events=[];let closed=0;
function el(id){if(!elements.has(id))elements.set(id,{id,dataset:{},hidden:false,value:'',listeners:{},attrs:{},setAttribute(k,v){this.attrs[k]=v},getAttribute(k){return this.attrs[k]},addEventListener(k,f){this.listeners[k]=f},focus(){},click(){this.onclick?.()}});return elements.get(id);}
// 4단위: no MD tab button; key md selects ② (workspace_tabs.cjs covers the alias).
const navIds=['vault','mask','links'],buttons=navIds.map(id=>el('of-tab-'+id)),header=el('of-tab-convert');
const state={tab:'vault',workTab:'convert',tabEpoch:0,folderEpoch:0,mode:'replace'},conversion={epoch:1,tools:{filters:{},request:0},excluded:new Set(),queue:null},batches={md:{epoch:7,job:{id:'md'}},mask:{epoch:8,job:{id:'mask'}}};
const document={dispatchEvent(e){events.push(e);for(const f of listeners.get(e.type)||[])f(e)},addEventListener(k,f){listeners.set(k,[...(listeners.get(k)||[]),f])}};
const ctx={state,conversion,batches,document,$:el,root:{dataset:{},querySelectorAll(q){return q.includes('role=tab')?buttons:[]}},CustomEvent:class{constructor(type,{detail}){this.type=type;this.detail=detail}},clearPager(){},resetResultsScroll(){},closeDialog(){closed++},folderLabel(){},renderConvert(){},renderBatch(){},controls(){},selectionLocked:()=>false,locked:()=>false,store(){},clearTimeout(){},current:()=>state.workTab==='convert'?conversion:batches[state.workTab],window:{},Object,Error};
vm.createContext(ctx);
const line=prefix=>{const r=src.split('\n').find(s=>s.trim().startsWith(prefix));assert.ok(r,prefix);return r;};
const start=src.indexOf('  function renderTabs()'),end=src.indexOf("  for(const button of root.querySelectorAll('[data-mode]'))",start);
vm.runInContext([line('const basicTab='),src.slice(start,end),line('function render(){'),'globalThis.w={'+line('snapshot:')+'selectTab};'].join('\n'),ctx);
ctx.window.OmniForgeWorkspaceTools=ctx.w;
const shown=()=>({tab:ctx.w.snapshot().tab,selected:buttons.filter(b=>b.attrs['aria-selected']==='true').map(b=>b.id),header:{hidden:el('of-convert-advanced').hidden,open:el('of-convert-advanced').dataset.open,expanded:header.attrs['aria-expanded']},
 panel:!el('of-panel').hidden,subMenu:!el('of-conversion-nav').hidden,vault:!el('of-vault-panel').hidden,links:!el('of-links-panel').hidden,conversion:ctx.root.dataset.conversion});
const SYNC={tab:'vault',selected:['of-tab-vault'],header:{hidden:false,open:'false',expanded:'false'},panel:false,subMenu:false,vault:true,links:false,conversion:'false'};
const CONVERT={tab:'convert',selected:['of-tab-vault'],header:{hidden:false,open:'true',expanded:'true'},panel:true,subMenu:true,vault:false,links:false,conversion:'true'};

ok('① shows the folded header and the sync screen; opening it shows the conversion screen under the header with ① still the selected tab; folding returns to the sync screen',()=>{
 ctx.render();assert.deepEqual(shown(),SYNC);
 const before=events.length;header.click();assert.deepEqual(shown(),CONVERT);
 const plain=v=>JSON.parse(JSON.stringify(v)),opened=events.slice(before).find(e=>e.type==='omniforge:tab-changed');assert.deepEqual(plain(opened.detail),{tab:'convert',previous:'vault'},'other modules hear the usual tab change');
 assert.equal(state.workTab,'convert');ctx.render();assert.deepEqual(shown(),CONVERT,'a background render keeps it open');
 header.click();assert.deepEqual(shown(),SYNC);assert.deepEqual(plain(events.at(-2).detail),{tab:'vault',previous:'convert'});
 assert.equal(batches.md.job.id,'md');assert.equal(batches.mask.job.id,'mask');assert.equal(conversion.epoch,1,'feature state untouched by folding');
});
ok('the header belongs to ① only: hidden on ②, ③ and the tools; selecting convert from elsewhere (progress-line buttons) opens ① with the area open',()=>{
 for(const tab of ['mask','links']){el('of-tab-'+tab).click();const s=shown();assert.equal(s.tab,tab);assert.equal(s.header.hidden,true,tab);assert.deepEqual(s.selected,['of-tab-'+tab]);assert.equal(s.panel,['md','mask'].includes(tab));}
 ctx.w.selectTab('convert');assert.deepEqual(shown(),CONVERT);
 el('of-tab-vault').click();assert.deepEqual(shown(),SYNC,'the ① tab button itself shows the sync screen');
 assert.throws(()=>ctx.selectTab('nope'),/WORKSPACE_TAB_INVALID/);
});
ok('model: the state line says running / protected stop / resumable, and nothing when idle or finished; the flow line counts the open area as ①',()=>{
 assert.deepEqual(M.advancedState({worker_active:true,total:12,counts:{completed:3,reused:1}},false),{tone:'info',text:'문서 변환 진행 중 · 처리 4 / 12개 · 끝날 때까지 볼트 저장은 시작할 수 없어요'});
 assert.deepEqual(M.advancedState({worker_active:false,state:'stopped',resume_allowed:false,total:5,counts:{}},false),{tone:'warn',text:'문서 변환이 보호를 위해 멈췄어요 · 열어서 원인을 확인하세요'});
 assert.deepEqual(M.advancedState({worker_active:false,state:'cancelled',resume_allowed:true,total:5,counts:{completed:2}},true),{tone:'warn',text:'멈춘 문서 변환이 있어요 · 열어서 이어할 수 있어요'});
 for(const [q,r] of [[null,false],[{state:'finished',counts:{completed:5},total:5},false],[undefined,false],[{worker_active:false,state:'cancelled'},false]])assert.equal(M.advancedState(q,r),null,JSON.stringify(q));
 assert.deepEqual(M.flowStep('convert'),M.flowStep('vault'));assert.equal(M.ADVANCED.convert,'vault');assert.deepEqual(M.TOOLS,[]);
});
console.log(JSON.stringify({passed:checks.length,checks,scope:'actual workspace.js tab functions in a synthetic DOM, served HTML/CSS/JS text and the ux_shell.js model; real layout in fixtures/render_product_ui.cjs'},null,1));
