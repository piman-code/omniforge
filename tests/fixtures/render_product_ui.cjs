/* Explicit offline browser verification. No server, API backend, native app or login.
 * NODE_PATH must point to the preinstalled Playwright dependency. */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright'),{install}=require('./product_ui.cjs');
const evidence=path.resolve(process.argv[2]||'.local-runs/pitfalls-implementation-20261018/run-001');
const id='a'.repeat(32),documents=[{id:'1'.repeat(32),name:'수업/합성 연수 운영 계획 및 자료 안내_검토 결과_교과별 수업 자료_프로젝트 설명서_장문 파일명 사례.pdf',bytes:2048,state:'waiting',eligible:true},{id:'2'.repeat(32),name:'수업/빈 원본.pdf',bytes:0,state:'waiting',eligible:false,admission_error:'SOURCE_EMPTY'},{id:'3'.repeat(32),name:'수업/용량 미확인.pdf',bytes:null,state:'waiting',eligible:false}];
const library={id,generation:1,input_root:'/synthetic/input',output_root:'/synthetic/output',total:3,documents,ignored_formats:{}};
const responses={
 'GET /api/session':{token:'synthetic-token'},'GET /api/ui/appearance':{mode:'dark'},'POST /api/ui/appearance':body=>({mode:body.mode}),'GET /api/library-queues':{items:[]},
 'POST /api/markdown-batch/rules-list':{items:[],total:0},'POST /api/markdown-batch/jobs':{items:[],has_more:false},
 'POST /api/libraries':library,['POST /api/libraries/'+id+'/scan']:library,
 ['POST /api/libraries/'+id+'/plan']:{offset:0,total:3,documents},
 'POST /api/workspace/tools':body=>{if(body.action==='grades/folders')return require('./product_ui.cjs').gradeView(body);if(body.action==='documents')return {library_id:id,generation:1,documents,total:3,filtered_total:3,offset:0};if(body.action==='drafts/list')return {items:[]};if(['notes/jobs','notes/structure-jobs'].includes(body.action))return {jobs:[]};if(body.action==='vault/pairs')return {sets:[],recent:[]};throw Error('Unexpected synthetic action '+body.action);}
};
// 2단위 (2026-11-03): 문서 변환 is the folded 고급 area inside ①, so the conversion screen opens through ① and stays open on a second call.
const openConvert=async page=>{if(!await page.locator('#of-tab-convert').isVisible())await page.locator('#of-tab-vault').click();if((await page.locator('#of-tab-convert').getAttribute('aria-expanded'))!=='true')await page.locator('#of-tab-convert').click();};
(async()=>{
 fs.mkdirSync(evidence,{recursive:true});const browser=await chromium.launch({headless:true,...(process.env.OMNIFORGE_FIXTURE_CHROMIUM?{executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM}:{})});let context;
 const report={scope:'actual product HTML/CSS/JS rendered in headless Chromium with synthetic intercepted APIs; not backend conversion or installed WKWebView',viewports:[],errors:[]};
 try{
 context=await browser.newContext({viewport:{width:1400,height:1090},serviceWorkers:'block'});
 const adapter=await install(context,responses),page=await context.newPage();page.on('pageerror',e=>report.errors.push(e.message));
 await page.goto(adapter.origin);await page.waitForFunction(()=>window.OmniForgeWorkspaceTools?.snapshot().connected);await openConvert(page);
 await page.locator('#of-convert-path-more>summary').click();await page.locator('#of-input-path').fill('/synthetic/input');await page.locator('#of-analyze').click();await page.locator('#of-page-select').waitFor();
 await page.waitForFunction(()=>!document.querySelector('#of-page-select').disabled);
 const boxes=page.locator('#of-results tbody input[type=checkbox]');assert.equal(await boxes.count(),3);assert.equal(await boxes.nth(0).isEnabled(),true);assert.equal(await boxes.nth(1).isEnabled(),false);assert.equal(await boxes.nth(2).isEnabled(),false);
 await page.locator('#of-page-select').check();assert.equal(await boxes.nth(0).isChecked(),true);assert.equal(await page.locator('#of-main-action').isEnabled(),true);
 assert.deepEqual(await page.locator('#of-results-pager select option').allTextContents(),['100개씩','300개씩','500개씩']);
 report.layoutModes=[];
 for(const width of [1100,1600]){
   await page.setViewportSize({width,height:790});await page.locator('#of-tab-mask').click();
   for(const mode of ['notebook','monitor']){
     if(!await page.locator('#of-layout-'+mode).isVisible())await page.locator('#of-more').click();await page.locator('#of-layout-'+mode).click();
     const g=await page.evaluate(()=>{const ids=['of-layout-notebook','of-layout-monitor','of-tab-mask'];const boxes=ids.map(id=>{let e=document.getElementById(id),r=e.getBoundingClientRect();return {id,x:r.x,y:r.y,right:r.right,bottom:r.bottom,width:r.width,height:r.height};});return {mode:document.documentElement.dataset.layoutMode||document.body.dataset.layoutMode,stored:localStorage.getItem('omniforge-layout-mode'),overflow:document.documentElement.scrollWidth>innerWidth,boxes};});
     assert.equal(g.stored,mode);assert.equal(g.overflow,false);assert.ok(g.boxes.every(x=>x.width>0&&x.right<=width&&x.x>=0));
     for(let a=0;a<g.boxes.length;a++)for(let b=a+1;b<g.boxes.length;b++){let x=g.boxes[a],y=g.boxes[b];assert.ok(x.right<=y.x||y.right<=x.x||x.bottom<=y.y||y.bottom<=x.y,'layout buttons overlap');}
     report.layoutModes.push({width,mode,geometry:g});await page.screenshot({path:path.join(evidence,'layout-'+width+'-'+mode+'.png')});
   }
 }
 await page.reload();await page.waitForFunction(()=>window.OmniForgeWorkspaceTools?.snapshot().connected);assert.equal(await page.locator('#of-layout-monitor').getAttribute('aria-pressed'),'true');
 await page.locator('#of-more').click();await page.locator('#of-layout-notebook').click();await openConvert(page);await page.locator('#of-convert-path-more>summary').click();await page.locator('#of-input-path').fill('/synthetic/input');await page.locator('#of-analyze').click();await page.locator('#of-page-select').waitFor();
 for(const width of [1400,1055]){
 await page.setViewportSize({width,height:1090});await openConvert(page);
 const geometry=await page.evaluate(()=>{const rect=id=>{const r=document.querySelector(id).getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height,right:r.right,bottom:r.bottom};};return {checkbox:rect('#of-page-select'),headers:[...document.querySelectorAll('#of-results th button')].map(n=>({text:n.textContent,width:n.getBoundingClientRect().width,height:n.getBoundingClientRect().height,scrollWidth:n.scrollWidth,clientWidth:n.clientWidth,lines:(()=>{const r=document.createRange();r.selectNodeContents(n);return r.getClientRects().length;})()})),bodyScroll:document.body.scrollWidth,viewport:innerWidth};});
 assert.ok(geometry.checkbox.width>=14&&geometry.checkbox.width<=24);assert.ok(geometry.checkbox.height>=14&&geometry.checkbox.height<=24);assert.ok(geometry.bodyScroll<=width+1);
 assert.ok(geometry.headers.every(x=>x.height<=40&&x.scrollWidth<=x.clientWidth+1&&x.lines===1),JSON.stringify(geometry.headers));
 const pagerGeometry=await page.evaluate(()=>{
   const list=document.getElementById('of-results'),pager=document.getElementById('of-results-pager');
   const spacer=document.createElement('div');spacer.style.height='1600px';spacer.style.flexShrink='0';list.append(spacer);
   const originalScroll=list.scrollTop,listRect=list.getBoundingClientRect(),before=pager.getBoundingClientRect();
   list.scrollTop=list.scrollHeight;const actualScroll=list.scrollTop,after=pager.getBoundingClientRect();
   const sibling=list.nextElementSibling===pager,outside=!list.contains(pager),viewport=innerHeight;
   list.hidden=true;const hiddenTogether=getComputedStyle(pager).display==='none';list.hidden=false;
   const restored=getComputedStyle(pager).display!=='none';spacer.remove();list.scrollTop=originalScroll;
   return {sibling,outside,actualScroll,topBefore:before.top,topAfter:after.top,bottom:after.bottom,listBottom:listRect.bottom,viewport,hiddenTogether,restored};
 });
 assert.equal(pagerGeometry.sibling,true);assert.equal(pagerGeometry.outside,true);assert.ok(pagerGeometry.actualScroll>0,'fixture must actually scroll results');
 assert.ok(Math.abs(pagerGeometry.topBefore-pagerGeometry.topAfter)<1,'pager must stay fixed while results scroll');
 assert.ok(pagerGeometry.topAfter>=pagerGeometry.listBottom-1);assert.ok(pagerGeometry.bottom<=pagerGeometry.viewport,'pager remains inside viewport');
 assert.equal(pagerGeometry.hiddenTogether,true);assert.equal(pagerGeometry.restored,true);geometry.pager=pagerGeometry;

 // Conversion step cards: card 2 is open after the folder analysis, with one strong button; shared controls stay hidden at home.
 const flow=await page.evaluate(()=>{const visible=el=>!!el&&el.getClientRects().length>0;return {strong:[...document.querySelectorAll('#of-panel button')].filter(b=>visible(b)&&(b.dataset.flowPrimary==='true'||b.dataset.stepPrimary==='true')).map(b=>b.id),open:[1,2,3].filter(k=>visible(document.getElementById('of-convert-step-'+k+'-body'))),homeHidden:!visible(document.getElementById('of-main-action'))&&!visible(document.getElementById('of-folder'))};});
 assert.deepEqual(flow.strong,['of-convert-next-2'],JSON.stringify(flow));assert.deepEqual(flow.open,[2]);assert.equal(flow.homeHidden,true);geometry.flow=flow;
 // A running vault sync holds the conversion worker: the conversion tab's start button waits and says why, then comes back.
 const vault=await page.evaluate(()=>{const b=document.getElementById('of-main-action'),before=b.disabled,send=job=>document.dispatchEvent(new CustomEvent('omniforge:vault-sync-status',{detail:{job,last:null}}));
  send({id:'v',state:'converting'});const busy={disabled:b.disabled,title:b.title};send({id:'v',state:'finished'});return {before,busy,after:{disabled:b.disabled,title:b.title}};});
 assert.deepEqual(vault.busy,{disabled:true,title:'볼트에 넣기가 끝날 때까지 문서 변환은 시작할 수 없어요.'},JSON.stringify(vault));assert.deepEqual(vault.after,{disabled:vault.before,title:''},JSON.stringify(vault));
 // 4단위: MD 일괄 정리 is no tab any more (its rules live in ②), so the tab bar holds ① ② ③ (the AI tool tab was removed, 2026-11-25).
 for(const tab of ['mask','links','vault']){await page.locator('#of-tab-'+tab).click();assert.equal(await page.locator('#of-tab-'+tab).getAttribute('aria-selected'),'true');assert.equal(await page.locator('[role=tab][aria-selected=true]').count(),1);}
 // 2단위: 문서 변환 opens inside ① as the 고급 area; ① stays the one selected tab while it is open.
 await openConvert(page);assert.equal(await page.locator('#of-tab-convert').getAttribute('aria-expanded'),'true');assert.equal(await page.locator('#of-tab-vault').getAttribute('aria-selected'),'true');assert.equal(await page.locator('[role=tab][aria-selected=true]').count(),1);assert.equal(await page.locator('#of-panel').isVisible(),true,'conversion screen under the header');assert.equal(await page.locator('#of-vault-panel').isVisible(),false);
 await page.locator('#of-tab-mask').click();
 // Step cards: one open card, one strong button; rarer kinds (school, document number) fold into advanced settings of card 2.
 const steps=await page.evaluate(()=>{const visible=el=>!!el&&el.getClientRects().length>0;const strong=[...document.querySelectorAll('.of-side button[data-step-primary=true]')].filter(visible).map(b=>b.id);const adv=document.getElementById('of-mask-advanced');
  const school=document.querySelector('input[name=of-mask][value=school]'),doc=document.querySelector('input[name=of-mask][value=document_number]'),body=document.getElementById('of-step-2-body'),wasHidden=body.hidden,wasOpen=adv.open;body.hidden=false;adv.open=true;const r=school.getBoundingClientRect(),box={width:r.width,height:r.height},both=visible(school)&&visible(doc);body.hidden=wasHidden;adv.open=wasOpen;
  return {strong,open:[1,2,3].filter(k=>visible(document.getElementById('of-step-'+k+'-body'))),folded:adv.tagName==='DETAILS'||adv.contains(school)||adv.contains(doc),both,box};});
 assert.equal(steps.strong.length,1,JSON.stringify(steps.strong));assert.equal(steps.open.length,1);assert.equal(steps.folded,false,'② shows every kind, nothing folded');assert.equal(steps.both,true);
 const maskGeometry=steps.box;assert.ok(maskGeometry.width>=14&&maskGeometry.width<=24);
 await page.screenshot({path:path.join(evidence,'fixture-mask-'+width+'.png')});
 await openConvert(page);await page.screenshot({path:path.join(evidence,'fixture-convert-'+width+'.png')});
 report.viewports.push({width,...geometry,maskCheckbox:maskGeometry,tabs:['mask','links','convert']});
 }
 // Re-render the same current markup with the actual pre-repair stylesheet set.
 const historical=path.resolve(__dirname,'historical-styles-20261018');  // pre-repair stylesheets, kept as a fixture
 const styles=['workspace.css','document_markdown.css','ai_document.css','workspace_tools.css','note_operations.css','ui_product.css'];
 await page.evaluate(()=>document.querySelectorAll('link[rel=stylesheet]').forEach(n=>n.disabled=true));
 for(const name of styles)await page.addStyleTag({content:fs.readFileSync(path.join(historical,name),'utf8')});
 const oldHeaders=await page.locator('#of-results th button').evaluateAll(nodes=>nodes.map(n=>({text:n.textContent,height:n.getBoundingClientRect().height,width:n.getBoundingClientRect().width,lines:(()=>{const r=document.createRange();r.selectNodeContents(n);return r.getClientRects().length;})()})));
 report.historicalNegative={source:historical,kind:'actual historical stylesheet set applied to identical current product DOM and synthetic documents',headers:oldHeaders,detected:oldHeaders.some(n=>n.lines>1)};
 await page.screenshot({path:path.join(evidence,'fixture-historical-style-negative.png')});
 assert.equal(report.historicalNegative.detected,true,'Historical narrow table headings should fail the current geometry contract');
 report.requests=adapter.requests;report.blocked=adapter.blocked;assert.deepEqual(report.errors,[]);assert.deepEqual(adapter.blocked,[]);report.passed=true;
 }catch(e){report.passed=false;report.failure=e.stack;throw e;}finally{await context?.close();await browser.close();fs.writeFileSync(path.join(evidence,'PRODUCT-UI-FIXTURE.json'),JSON.stringify(report,null,2));}
 console.log(JSON.stringify({passed:report.passed,viewports:report.viewports.length}));
})().catch(e=>{console.error(e);process.exitCode=1;});
