/* The three-step flow in the tab bar (2026-11-03, 설계안 1단위): ① 원본→볼트 동기화 → ② 개인정보 가리기 → ③ 구조 정리,
 * then the tools (MD 일괄 정리 · AI 문서 도우미 "맥 밖으로 보냄"). Only the order, the names, the flow line and
 * the first-use wording changed: tab ids, keys, routes, panels and saved records are the same as before.
 * 2단위: 문서 변환 left the tool group for the folded 고급 area inside ① (flow_convert_advanced_ui.cjs has its behaviour).
 * Pure model (ux_shell.js) plus the served HTML/CSS/JS text; layout and clicks run in fixtures/render_ux_shell_ui.cjs. */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=path.resolve(process.argv[2]||path.join(__dirname,'../src/omniforge/web_static'));
const read=name=>fs.readFileSync(path.join(base,name),'utf8');
const checks=[];const ok=(name,fn)=>{fn();checks.push(name);};
const M=require(path.join(base,'ux_shell.js')).model;
const html=read('workspace.html'),nav=html.slice(html.indexOf('<nav class="of-tabs"'),html.indexOf('</nav>')+6);

ok('model: three steps in order, one tool, 문서 변환 as the 고급 area inside ①, md as the alias of ② (4단위), ①②③ labels only on the steps',()=>{
 assert.deepEqual(M.FLOW,['vault','mask','links']);assert.deepEqual(M.TOOLS,[],'no tool tab: the AI tab was removed (2026-11-25)');assert.deepEqual(M.ADVANCED,{convert:'vault'});assert.deepEqual(M.ALIASES,{md:'mask'});
 assert.deepEqual([...M.FLOW,...M.TOOLS,...Object.keys(M.ADVANCED)].sort(),Object.keys(M.TABS).sort(),'every tab is a step, a tool or a 고급 area; an alias has no tab of its own');
 assert.deepEqual(M.FLOW.map(M.tabLabel),['① 문서를 노트로 바꾸기','② 개인정보 가리기','③ 노트끼리 잇기']);
 assert.equal(M.tabLabel('ai'),'','the removed AI tab has no label');assert.equal(M.tabLabel('nope'),'');assert.equal(M.tabLabel('md'),'② 개인정보 가리기','the old MD key reads as ②');
 assert.equal(M.stepOf('convert'),'vault');assert.equal(M.stepOf('mask'),'mask');assert.equal(M.stepOf('md'),'mask');
});
ok('model: flowStep says 1/3, 2/3, 3/3 and the next step; the 고급 area counts as ①; tools and unknown keys get none',()=>{
 assert.deepEqual(M.flowStep('vault'),{step:1,total:3,count:'1/3',name:'문서를 노트로 바꾸기',next:{tab:'mask',label:'② 개인정보 가리기'}});
 assert.deepEqual(M.flowStep('convert'),M.flowStep('vault'),'문서 변환 open inside ① still reads 1/3');
 assert.deepEqual(M.flowStep('mask'),{step:2,total:3,count:'2/3',name:'개인정보 가리기',next:{tab:'links',label:'③ 노트끼리 잇기'}});assert.deepEqual(M.flowStep('md'),M.flowStep('mask'),'the old MD key reads 2/3');
 assert.deepEqual(M.flowStep('links'),{step:3,total:3,count:'3/3',name:'노트끼리 잇기',next:null});
 for(const tab of ['ai','','nope',null,undefined])assert.equal(M.flowStep(tab),null,String(tab));
});
ok('tab bar: steps first in ①②③ order, then the 도구 group with AI 문서 도우미 (맥 밖으로 보냄); no 문서 변환 tab, no MD 일괄 정리 tab (4단위)',()=>{
 const ids=[...nav.matchAll(/<button id="of-tab-([a-z]+)"/g)].map(m=>m[1]);
 assert.deepEqual(ids,['vault','mask','links'],'DOM order = keyboard order');
 const flow=nav.slice(nav.indexOf('<span class="of-tab-flow">'));assert.ok(!nav.includes('of-tab-tools')&&!nav.includes('of-tab-ai')&&!html.includes('of-ai-review')&&!html.includes('ai_document')&&!html.includes('ai_connections')&&!html.includes('of-global-ai-connect'),'no tool group, AI tab, AI panel, AI scripts or AI connection button');
 assert.deepEqual([...flow.matchAll(/<button id="of-tab-([a-z]+)"/g)].map(m=>m[1]),['vault','mask','links']);
 assert.ok(!nav.includes('문서 변환'),'문서 변환 is not in the tab bar any more');assert.ok(!nav.includes('MD 일괄 정리')&&!nav.includes('of-tab-md'),'MD 일괄 정리 is not in the tab bar any more (its rules live in ②)');
 for(const [id,label] of [['vault','① 문서를 노트로 바꾸기'],['mask','② 개인정보 가리기'],['links','③ 노트끼리 잇기']])
  assert.match(nav,new RegExp('<button id="of-tab-'+id+'"[^>]*>'+label+'</button>'),id);
 assert.ok(!/<small/.test(nav),'no <small> in the tab bar (.of-top small would float right)');
});
ok('nothing else about the tabs moved: ids, keys, panels and routes are as before; ① opens first (2단위)',()=>{
 assert.ok(nav.includes('<button id="of-tab-vault" role="tab" aria-selected="true" aria-controls="of-vault-panel">'),'① opens first');
 assert.ok(nav.includes('<button id="of-tab-mask" data-tab="mask" role="tab" aria-selected="false" aria-controls="of-panel">'));
 assert.ok(nav.includes('<button id="of-tab-links" role="tab" aria-selected="false" aria-controls="of-links-panel">'));
 assert.equal((nav.match(/role="tab"/g)||[]).length,3);assert.equal((nav.match(/aria-selected="true"/g)||[]).length,1);
 for(const id of ['of-panel','of-links-panel','of-vault-panel','of-convert-advanced','of-tab-convert'])assert.ok(html.includes('id="'+id+'"'),id);
 const ws=read('workspace.js');assert.ok(ws.includes("if(!['convert','md','mask','links','vault'].includes(tab))throw Error('WORKSPACE_TAB_INVALID');"),'tab keys: the AI key is gone');
 assert.ok(ws.includes("initialPath==='/md-batch'||initialPath==='/cleanup'?'mask':'vault'"),'routes /md-batch and /cleanup both open ②; / opens ①');assert.ok(ws.includes("if(tab==='md')tab='mask';"),'selecting the old key md opens ②');
 const web=fs.readFileSync(path.join(base,'../web.py'),'utf8');assert.ok(web.includes("'/cleanup': 'workspace.html', '/md-batch': 'workspace.html'"));
 assert.ok(read('workspace_tools.js').includes("const taskLabels={convert:'문서 변환',md:'MD 일괄 정리',mask:'개인정보 가리기',links:'노트끼리 잇기',vault:'볼트에 넣기'};"),'saved-record labels');
});
ok('flow line: built by ux_shell.js under the header, repainted on tab change, its button only clicks the next tab',()=>{
 const shell=read('ux_shell.js');
 assert.ok(shell.includes("flowLine.id = 'of-flow-step'")&&shell.includes("(app.querySelector(':scope>.of-top') || app.firstElementChild)?.after(flowLine);"),'right under the header');
 assert.ok(shell.includes("flowCount.textContent = ''; flowCount.hidden = true")&&shell.includes("flowNext.textContent = '다음 단계 → ' + s.next.label")&&shell.includes("flowEnd.textContent = '마지막 단계 · 여기서 흐름이 끝나요'"));
 assert.ok(shell.includes("flowNext.onclick = () => $('of-tab-' + s.next.tab)?.click();"),'next = the tab button, nothing else');
 assert.ok(shell.includes("flowLine.hidden = !s && !m; if (flowLine.hidden) return;"),'hidden on tool tabs unless a job is running (2026-11-15: the line also carries the running job)');
 assert.ok(shell.includes("doc.addEventListener('omniforge:tab-changed', event => { dropEpoch++; const tab = event.detail?.tab; paintFlow(tab);"),'repainted on every tab change');
 assert.ok(shell.includes('paintFlow(currentTab());'),'painted once at load');
 const css=read('ux_shell.css');for(const sel of ['.of-tabs>.of-tab-flow','.of-flow-step'])assert.ok(css.includes(sel),sel);for(const sel of ['.of-tab-tools','.of-tab-badge'])assert.ok(!css.includes(sel),'no tool-group style left: '+sel);
 assert.doesNotMatch(css,/#[0-9a-f]{3,8}\b|rgba?\(|hsla?\(|light-dark\(/i,'colours only from --of-* tokens');
});
ok('first-use guide: step tabs say 1/3, 2/3, 3/3 and the next step; tools say 도구 탭; 문서 변환 says ① 안의 고급 영역; AI says it leaves the Mac',()=>{
 assert.match(M.guideFor('vault')[0].text,/^1\/3 단계예요/);assert.match(M.guideFor('vault')[2].text,/다음은 ② 개인정보 가리기예요/);
 assert.match(M.guideFor('mask')[0].text,/^2\/3 단계예요/);assert.match(M.guideFor('mask')[2].text,/다음은 ③ 노트끼리 잇기예요/);
 assert.match(M.guideFor('links')[0].text,/^3\/3 단계예요/);assert.match(M.guideFor('links')[2].text,/여기서 흐름이 끝나요/);
 for(const tab of M.TOOLS)assert.match(M.guideFor(tab)[0].text,/^도구 탭이에요/,tab);assert.deepEqual(M.guideFor('md'),[],'no guide of its own for the alias');assert.match(M.guideFor('mask')[1].text,/내가 정한 바꿀 문구/);
 assert.match(M.guideFor('convert')[0].text,/^① 아래 ‘볼트 없이 변환만 하기’예요/);
 assert.deepEqual(M.guideFor('ai'),[],'no guide for the removed AI tab');
 for(const tab of Object.keys(M.TABS))for(const c of M.guideFor(tab)){assert.ok(c.title.length<=12,c.title);assert.ok(c.text.length<=80,tab+': '+c.text.length);}
});
console.log(JSON.stringify({passed:checks.length,checks,scope:'ux_shell.js flow model and the served tab-bar text; layout and clicks in fixtures/render_ux_shell_ui.cjs'},null,1));
