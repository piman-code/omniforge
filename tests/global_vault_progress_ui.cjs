// Actual ui_product.js vault-sync line (paintVault) with synthetic job answers; plus the CSS/HTML that keep it visible on every tab.
// No server, browser or real vault. Document names are synthetic.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const dir=path.resolve(__dirname,'../src/omniforge/web_static'),source=fs.readFileSync(path.join(dir,'ui_product.js'),'utf8');
const html=fs.readFileSync(path.join(dir,'workspace.html'),'utf8'),css=fs.readFileSync(path.join(dir,'ui_product.css'),'utf8');
const elements=new Map();const make=()=>({textContent:'',title:'',hidden:false,dataset:{},style:{},attrs:{},setAttribute(k,v){this.attrs[k]=v;}});const $=id=>{if(!elements.has(id))elements.set(id,make());return elements.get(id)};
const integer=n=>Number.isFinite(Number(n))?Math.max(0,Math.trunc(Number(n))):0;
const ctx={$,integer,Number,Math,String};vm.createContext(ctx);
vm.runInContext(source.slice(source.indexOf('  const vault = {job'),source.indexOf("  document.addEventListener('omniforge:vault-sync-status'"))+';this.paintVault=paintVault;',ctx);
const checks=[];

assert.ok(html.includes('<div id="of-global-vault" hidden>')&&html.indexOf('of-global-vault')>html.indexOf('id="of-global-progress"')&&html.indexOf('of-global-vault')<html.indexOf('</section>',html.indexOf('id="of-global-progress"')));
assert.ok(css.includes('#of-draft #of-global-progress[data-vault="true"]{display:block!important}'),'vault line overrides the idle / conversion-tab hiding');
checks.push('workspace.html has a separate 볼트 동기화 line inside the global progress; CSS keeps it visible on every tab');

ctx.paintVault({job:null});assert.equal($('of-global-vault').hidden,true);assert.equal($('of-global-progress').dataset.vault,'false');
ctx.paintVault({job:{id:'j1',state:'converting',total:685,conversion:{counts:{completed:18,reused:2,failed:2},active:[{name:'계획.pdf',folder:'수업/2026'}]},published:[],failed:[]}});
assert.equal($('of-global-vault').hidden,false);assert.equal($('of-global-progress').dataset.vault,'true');
assert.equal($('of-global-vault-state').textContent,'볼트에 넣기 · MD로 바꾸는 중');assert.equal($('of-global-vault-state').dataset.tone,'info');
assert.equal($('of-global-vault-count').textContent,'MD로 바꾼 문서 20 / 685개 · 바꾸지 못한 문서 2개');
assert.equal($('of-global-vault-fill').style.width,'3%');assert.equal($('of-global-vault-track').attrs['aria-valuenow'],'3');
assert.match($('of-global-vault-detail').textContent,/^지금 계획\.pdf \(폴더: 수업\/2026\) · 끝날 때까지 문서 변환은 시작할 수 없어요\.$/);
checks.push('converting: own 볼트 동기화 label, counts, percent, current document and folder, and the no-parallel note');

ctx.paintVault({job:{id:'j1',state:'converting',total:2,conversion:{counts:{},active:[{name:'맨위.hwp',folder:''}]}}});assert.match($('of-global-vault-detail').textContent,/맨위\.hwp \(폴더: 원본 폴더 맨 위\)/);
ctx.paintVault({job:{id:'j1',state:'converting',total:2,conversion:{counts:{},active:[]}}});assert.match($('of-global-vault-detail').textContent,/^다음 문서를 준비하는 중이에요/);
ctx.paintVault({job:{id:'j1',state:'publishing',total:2,conversion:{counts:{completed:2}},saving:{name:'계획.pdf',folder:'수업'},published:[{}],failed:[]}});
assert.equal($('of-global-vault-state').textContent,'볼트에 넣기 · 저장하는 중');assert.match($('of-global-vault-detail').textContent,/^지금 계획\.pdf \(폴더: 수업\)/);assert.equal($('of-global-vault-fill').style.width,'100%');
checks.push('top-level documents read 원본 폴더 맨 위; between documents and while saving the line stays truthful');

ctx.paintVault({tab:'convert'});
ctx.paintVault({job:{id:'j1',state:'finished',total:2,conversion:{counts:{completed:2}},published:[{},{}],failed:[{rel:'x',error:'E'}]}});
assert.equal($('of-global-vault').hidden,false,'finished result stays visible on other tabs');assert.equal($('of-global-vault-state').dataset.tone,'warn');
assert.equal($('of-global-vault-count').textContent,'볼트에 저장한 노트 2개 · 저장하지 못한 문서 1개');
ctx.paintVault({tab:'vault'});assert.equal($('of-global-vault').hidden,true,'seen on the vault tab');
ctx.paintVault({tab:'convert'});assert.equal($('of-global-vault').hidden,true,'stays dismissed');
ctx.paintVault({job:{id:'j2',state:'converting',total:1,conversion:null}});assert.equal($('of-global-vault').hidden,false,'a new job shows again');
ctx.paintVault({tab:'vault'});assert.equal($('of-global-vault').hidden,false,'a running job is never dismissed');
checks.push('a finished job stays until the vault tab is opened; a new or running job always shows');

assert.ok(html.includes('<button id="of-global-vault-open" type="button">① 탭 보기</button><button id="of-global-vault-stop" type="button" hidden>멈추기</button><button id="of-global-vault-resume" type="button" hidden>이어하기</button>'));
ctx.paintVault({tab:'convert'});
ctx.paintVault({job:{id:'j3',state:'converting',total:4,conversion:{counts:{completed:1},active:[]},published:[],failed:[]}});
assert.equal($('of-global-vault-stop').hidden,false);assert.equal($('of-global-vault-resume').hidden,true);
ctx.paintVault({job:{id:'j3',state:'converting',stop_requested:true,total:4,conversion:{counts:{completed:1},active:[]},published:[],failed:[]}});
assert.equal($('of-global-vault-state').textContent,'볼트에 넣기 · 멈추는 중');assert.equal($('of-global-vault-stop').hidden,true,'no second press');
assert.match($('of-global-vault-detail').textContent,/이미 MD로 바꾼 문서만 볼트에 저장한 뒤 멈춰요/);
ctx.paintVault({job:{id:'j3',state:'publishing',stop_requested:true,total:4,saving:{name:'a.pdf',folder:''},published:[{}],failed:[]}});
assert.match($('of-global-vault-detail').textContent,/^지금 저장하는 노트까지 다 쓰고 멈춰요/);
ctx.paintVault({job:{id:'j3',state:'stopped',stop_requested:true,total:4,remaining:3,conversion:{counts:{completed:1}},published:[{}],failed:[]}});
assert.equal($('of-global-vault-state').textContent,'볼트에 넣기 · 멈췄어요');assert.equal($('of-global-vault-state').dataset.tone,'warn');
assert.equal($('of-global-vault-count').textContent,'볼트에 저장한 노트 1개 · 아직 저장하지 않은 문서 3개');assert.equal($('of-global-vault-fill').style.width,'25%');
assert.equal($('of-global-vault-resume').hidden,false);assert.equal($('of-global-vault-stop').hidden,true);
ctx.paintVault({tab:'vault'});assert.equal($('of-global-vault').hidden,false,'a stopped job stays until resumed');
checks.push('stop: [멈추기] while running, 멈추는 중 wording for converting/saving, 멈췄어요 with remaining count, [이어하기] stays');
ctx.paintVault({job:null,last:{job_id:'old',state:'stopped',total:10,published:4,remaining:6}});
assert.equal($('of-global-vault').hidden,false);assert.equal($('of-global-vault-count').textContent,'볼트에 저장한 노트 4개 · 아직 저장하지 않은 문서 6개');assert.equal($('of-global-vault-resume').hidden,false);
ctx.paintVault({last:{job_id:'old',state:'interrupted',total:10,published:0,remaining:0}});
assert.equal($('of-global-vault-state').textContent,'볼트에 넣기 · 앱이 꺼져서 멈췄어요');assert.equal($('of-global-vault-count').textContent,'고른 문서 10개 중 일부만 저장됐어요');
ctx.paintVault({last:null});assert.equal($('of-global-vault').hidden,true);
checks.push('after a restart a stopped/interrupted record shows on the top line with [이어하기]');

ctx.paintVault({job:{id:'j9',state:'converting',total:675,conversion:{counts:{completed:2},active:[],preparing:{name:'김○상 교재.pptx',folder:'210-AI/강의'}},published:[],failed:[]}});
assert.match($('of-global-vault-detail').textContent,/^지금 준비하는 문서 김○상 교재\.pptx \(폴더: 210-AI\/강의\) · 끝날 때까지 문서 변환은 시작할 수 없어요\.$/);
ctx.paintVault({job:{id:'j9',state:'converting',total:675,conversion:{counts:{completed:2},active:[]},published:[],failed:[]}});assert.match($('of-global-vault-detail').textContent,/^다음 문서를 준비하는 중이에요/);
checks.push('while no document runs yet, the top line names the document being prepared (server-hidden name)');

console.log(JSON.stringify({passed:checks.length,checks,scope:'actual ui_product.js paintVault with synthetic jobs; no server or browser'}));
