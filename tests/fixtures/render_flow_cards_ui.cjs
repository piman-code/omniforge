/* Offline capture and checks of the conversion and AI step cards (approved test view, 2026-10-20).
 * Product HTML/CSS/JS in headless Chromium with synthetic intercepted APIs; no server, real folders, AI call or installed app.
 * Usage: NODE_PATH=<playwright modules> node render_flow_cards_ui.cjs <evidence-dir> [web_static-root]
 * Env: OMNIFORGE_CAPTURE_WIDTHS=1400,1055 OMNIFORGE_CAPTURE_THEMES=light,dark OMNIFORGE_CAPTURE_ONLY=<name prefix> */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const contrast=process.env.OMNIFORGE_CONTRAST?require('./contrast_audit.cjs'):null;
const evidence=path.resolve(process.argv[2]||'.local-runs/flow-cards-ui/run-001');
const root=path.resolve(process.argv[3]||path.join(__dirname,'../../src/omniforge/web_static'));
const origin='http://omniforge-fixture.invalid',LIB='a'.repeat(32),Q='b'.repeat(32),SCOPE='c'.repeat(32),PREVIEW='d'.repeat(32),JOB='e'.repeat(32);
const input='/synthetic/수업 자료',output=input+'/변환 결과';
const names=[['1학기/수업계획서.hwpx','hwpx',188416],['1학기/평가 계획.hwp','hwp',98304],['1학기/교과서 3단원.pdf','pdf',13002342],['1학기/학습지 01.docx','docx',49152],['1학기/학습지 02.docx','docx',53248],['1학기/단원 발표.pptx','pptx',3250585],['1학기/출석부.xlsx','xlsx',31744],['2학기/수업계획서.hwpx','hwpx',190464],['2학기/가정통신문.hwp','hwp',77824],['2학기/실험 안내.pdf','pdf',2202009],['2학기/암호 걸린 성적표.pdf','pdf',120832],['2학기/스캔 공문.pdf','pdf',4404019],['2학기/빈 메모.txt','txt',1024],['연수/연수 자료.pptx','pptx',8598323],['연수/참고 링크.txt','txt',2048],['연수/설문 결과.xlsx','xlsx',45056]];
const id=i=>String((i%9)+1).repeat(31)+String.fromCharCode(97+i%6);
const documents=names.map(([name,format,bytes],i)=>({id:id(i),document_id:id(i),name,format,bytes,state:'waiting',eligible:true}));
const formats=Object.entries(names.reduce((m,[,f])=>(m[f]=(m[f]||0)+1,m),{})).map(([format,files])=>({format,files,bytes:1000,engine:'x'}));
const library={id:LIB,generation:1,input_root:input,output_root:output,total:16,documents,ignored_formats:{'.zip':1,'.mp4':1},state:'ready',
 analysis:{totals:{files:16,bytes:31000000,runnable_files:16,empty_files:0,new_candidates:14,reuse_candidates:2,unsupported_files:2},formats,unsupported_formats:{'.zip':1,'.mp4':1},recommendation:{order:'small',default_order:'auto',reasons:['SMALL_FILES_FIRST','MIXED_FORMATS']},estimate:{seconds_range:[60,900],output_bytes_range:[3000000,90000000]}}};
const failReason={10:'DOCUMENT_ENCRYPTED',11:'OCR_REQUIRED_NO_EXTRACTABLE_TEXT',12:'SOURCE_EMPTY'};
function queueFor(kind){
 const items=documents.map((d,i)=>({...d,id:d.id,state:kind==='running'?(i<9?'completed':i===9?'running':'waiting'):kind==='paused'?(i<9?'completed':'waiting'):kind==='failed'?(failReason[i]?'failed':i<2?'reused':'completed'):'completed',...(kind==='failed'&&failReason[i]?{error:failReason[i]}:{})}));
 const counts=kind==='running'?{completed:9,running:1,waiting:6}:kind==='paused'?{completed:9,cancelled:7}:kind==='failed'?{completed:11,reused:2,failed:3}:{completed:14,reused:2};
 return {id:Q,library_id:LIB,state:kind==='running'?'running':kind==='paused'?'cancelled':'finished',worker_active:kind==='running',resume_allowed:kind==='paused',total:16,counts,items,naming:'plain',processing_order:{requested:'auto'},conversion_options:{split_pdf:true,markdown_with_html:true}};
}
const aiDocs=[['수업/1학기/주간계획.md','3월 2주: 2학년 1반 실험 준비물 — 비커, 리트머스 종이.\n담임 홍길동 010-1234-5678'],['수업/1학기/준비물 목록.md','공동 준비물: 보안경, 장갑, 기록지.'],['수업/1학기/평가 계획.md','수행평가 2회: 실험 보고서 40%, 발표 20%.'],['생활/학급 공지.md','4월 11일까지 보고서 제출.']];
const scenarios={
 'convert-1-idle':{tab:'convert'},
 'convert-2-folder':{tab:'convert',act:pickConvert},
 'convert-2-settings':{tab:'convert',act:async p=>{await pickConvert(p);await p.locator('#of-convert-settings>summary').click();}},
 'convert-3-ready':{tab:'convert',act:readyConvert},
 'convert-3-running':{tab:'convert',queue:'running'},
 'convert-3-stopped':{tab:'convert',queue:'paused'},
 'convert-3-error':{tab:'convert',queue:'failed'},
 'convert-3-peek':{tab:'convert',queue:'failed',act:async p=>{await p.locator('#of-convert-step-1-title').click();await p.locator('#of-convert-step-2-title').click();}},
 'convert-3-grades':{tab:'convert',queue:'done',act:async p=>{await p.locator('#of-convert-grade-summary').click();await p.waitForTimeout(150);}},
 'convert-more-menu':{tab:'convert',act:async p=>{await p.locator('#of-more').click();}},
 'ai-1-idle':{tab:'ai',expect:[1,'ai-folder']},
 'ai-1-folder':{tab:'ai',act:pickAi,expect:[1,'ai-next-1']},
 'ai-2-request':{tab:'ai',act:async p=>{await pickAi(p);await p.locator('#ai-next-1').click();},expect:[2,'ai-next-2']},
 'ai-3-ready':{tab:'ai',runtime:'ready',act:toAi3,expect:[3,'ai-preview']},
 'ai-3-preview':{tab:'ai',runtime:'ready',act:async p=>{await toAi3(p);await p.locator('#ai-preview').click();await p.waitForTimeout(250);},expect:[3,'ai-send']},
 'ai-3-confirmed':{tab:'ai',runtime:'ready',act:async p=>{await toAi3(p);await p.locator('#ai-preview').click();await p.waitForTimeout(250);await p.locator('#ai-confirm').check();},expect:[3,'ai-send'],sendEnabled:true},
 'ai-3-done':{tab:'ai',runtime:'ready',act:async p=>{await toAi3(p);await p.locator('#ai-preview').click();await p.waitForTimeout(250);await p.locator('#ai-confirm').check();await p.locator('#ai-send').click();await p.waitForTimeout(500);},expect:[3,'ai-save']},
 'ai-3-peek':{tab:'ai',runtime:'ready',act:async p=>{await toAi3(p);await p.locator('#ai-preview').click();await p.waitForTimeout(250);await p.locator('#ai-confirm').check();await p.locator('#ai-send').click();await p.waitForTimeout(500);await p.locator('#ai-step-1-title').click();await p.locator('#ai-step-2-title').click();},expect:[3,'ai-save']},
 'ai-3-stopped':{tab:'ai',runtime:'ready',aiJob:'interrupted',act:async p=>{await toAi3(p);await p.locator('#ai-preview').click();await p.waitForTimeout(250);await p.locator('#ai-confirm').check();await p.locator('#ai-send').click();await p.waitForTimeout(500);},expect:[3,'ai-preview']},
 'ai-3-privacy':{tab:'ai',runtime:'ready',blocked:true,act:async p=>{await toAi3(p);await p.locator('#ai-preview').click();await p.waitForTimeout(250);await p.locator('#ai-privacy-again').click();await p.locator('#ai-dialog-body button.primary').click();await p.waitForTimeout(250);await p.locator('#ai-close').click();await p.waitForTimeout(150);},expect:[3,'ai-preview']},
 'ai-3-dialog':{tab:'ai',runtime:'ready',blocked:true,act:async p=>{await toAi3(p);await p.locator('#ai-preview').click();await p.waitForTimeout(250);await p.locator('#ai-privacy-again').click();await p.waitForTimeout(250);}},
 'ai-1-grades':{tab:'ai',grades:true,act:async p=>{await pickAi(p);await p.locator('#ai-grades-summary').click();},expect:[1,'ai-next-1']},
 'ai-3-grade-blocked':{tab:'ai',runtime:'ready',grades:true,gradeBlock:'GRADE_1_BLOCKED',act:async p=>{await toAi3(p);await p.locator('#ai-preview').click();await p.waitForTimeout(250);},expect:[3,null]},
 'ai-3-grade-cloud':{tab:'ai',runtime:'ready',grades:true,gradeBlock:'GRADE_2_CLOUD_BLOCKED',act:async p=>{await toAi3(p);await p.locator('#ai-preview').click();await p.waitForTimeout(250);},expect:[3,null]},
 'ai-3-error':{tab:'ai',runtime:'login',act:async p=>{await toAi3(p);await p.locator('#ai-preview').click();await p.waitForTimeout(250);},expect:[3,'ai-send'],sendEnabled:false},
};
async function pickAi(page){await page.locator('#ai-folder').click();await page.locator('#of-favorite-browse').click();await page.waitForFunction(()=>document.querySelectorAll('#ai-content .ai-doc-list input').length>0,null,{timeout:4000});await page.locator('#ai-docs-all').click();await page.waitForTimeout(150);}
async function toAi3(page){await pickAi(page);await page.locator('#ai-next-1').click();await page.locator('#ai-next-2').click();await page.waitForTimeout(250);}
async function pickConvert(page){await page.locator('#of-convert-pick').click();await page.locator('#of-favorite-browse').click();await page.waitForFunction(()=>document.getElementById('of-convert-next-1')?.dataset.flowPrimary==='true'||document.getElementById('of-convert-next-2')&&!document.getElementById('of-convert-step-2-body').hidden,null,{timeout:4000});await page.waitForTimeout(250);}
async function readyConvert(page){await pickConvert(page);await page.locator('#of-convert-select-page').click();await page.locator('#of-convert-next-2').click();await page.waitForTimeout(150);}
function responses(s){
 let queue=s.queue?queueFor(s.queue):null;
 const docsPage=()=>({library_id:LIB,generation:1,documents:queue?queue.items:documents,total:16,filtered_total:16,offset:0,...(queue?{queue_summary:{...queue,items:undefined}}:{})});
 return {'GET /api/session':{token:'synthetic-token'},'GET /api/ui/appearance':{mode:s.theme},'POST /api/ui/appearance':b=>({mode:b.mode}),
  'GET /api/library-queues':()=>({items:queue?[{id:Q,library_id:LIB,state:queue.state,worker_active:queue.worker_active}]:[]}),
  ['GET /api/libraries/'+LIB+'/page/0']:library,'POST /api/libraries':library,['POST /api/libraries/'+LIB+'/scan']:library,['POST /api/libraries/'+LIB+'/plan']:{offset:0,total:16,documents},
  ['POST /api/libraries/'+LIB+'/queues']:()=>(queue=queueFor('running'),{...queue,worker_active:false,state:'ready'}),['POST /api/library-queues/'+Q+'/run']:()=>queue,
  ['POST /api/library-queues/'+Q+'/cancel']:()=>(queue=queueFor('paused'),queue),['POST /api/library-queues/'+Q+'/resume']:()=>(queue=queueFor('running'),queue),['POST /api/library-queues/'+Q+'/retry']:()=>(queue=queueFor('running'),queue),
  'POST /api/workspace/open-folder':{path:output},
  'POST /api/vault-sync/recent':{last_job:null},'POST /api/markdown-batch/rules-list':{items:[],total:0},'POST /api/markdown-batch/jobs':{items:[],has_more:false},
  'GET /api/ai-connections/status':{providers:{codex:{state:s.runtime==='ready'?'ready':'login_required'},claude:{state:'unknown'},minimax:{state:'not_configured'}},login_active:false},
  'GET /api/ai-document/runtime':()=>s.runtime==='ready'?{ready:true,state:'ready',installed:true,logged_in:true}:{ready:false,state:'login_required',installed:true,logged_in:false},
  'POST /api/ai-document/open':{scope_id:SCOPE,input_root:'/synthetic/변환 결과/노트',total:aiDocs.length},
  'POST /api/ai-document/documents':{documents:aiDocs.map(([name],i)=>({document_id:String(i+1).repeat(32),name,...(s.grades?{grade:[3,2,1][i%3],grade_source:i%3===2?'note':'folder'}:{})})),total:aiDocs.length,offset:0,transport:{provider:'codex',location:'cloud'}},
  'POST /api/ai-document/preview':b=>s.gradeBlock?{blocked:true,grade_blocked:true,block_reason:s.gradeBlock,grade:s.gradeBlock==='GRADE_1_BLOCKED'?1:2,documents:[],transport:{provider:'codex',location:'cloud'},
   document_grades:b.document_ids.map((x,i)=>({name:aiDocs[Number(x[0])-1][0],grade:[3,2,1][i%3],grade_source:i%3===2?'note':'folder'})),warnings:[]}:({grade:3,preview_id:PREVIEW,payload_sha256:'f'.repeat(64),blocked:!!s.blocked,redaction_count:2,question:b.question||'문서의 내용을 요약해 줘.',documents:b.document_ids.map(x=>({name:aiDocs[Number(x[0])-1][0],masked_text:aiDocs[Number(x[0])-1][1].replace('홍길동','홍*동').replace(/010-\d{4}-\d{4}/,'010-****-****')})),warnings:[],transmission_text:'(합성 전송 내용)'}),
  'POST /api/ai-document/privacy':{redaction_count:2,documents:[{name:aiDocs[0][0],masked_text:'담임 홍*동'}],question:'',warnings:[]},
  'POST /api/ai-document/start':()=>({job_id:JOB,state:'running'}),
  'POST /api/ai-document/status':()=>s.aiJob==='interrupted'?{job_id:JOB,state:'interrupted',error:'AI_DOCUMENT_RESTARTED'}:{job_id:JOB,state:'completed',answer:'선택한 문서는 2학년 1반 1학기 실험 수업 계획과 평가, 준비물을 다룹니다.',evidence:[{evidence_id:'1'.repeat(32),name:aiDocs[0][0],start_line:1,end_line:2},{evidence_id:'2'.repeat(32),name:aiDocs[1][0],start_line:1,end_line:1}]},
  'POST /api/ai-document/save':{path:'/synthetic/변환 결과/노트/AI 노트/주간계획_AI 요약.md'},
  'POST /api/workspace/tools':b=>{if(b.action==='grades/folders')return require('./product_ui.cjs').gradeView(b);if(b.action==='documents')return docsPage();if(b.action==='drafts/list')return {items:[]};if(['notes/jobs','notes/structure-jobs'].includes(b.action))return {jobs:[]};if(b.action==='notes/mappings')return {mappings:[]};if(b.action==='folders/favorites')return {paths:[]};if(b.action==='vault/pairs')return {sets:[],recent:[]};throw Error('Unexpected synthetic action '+b.action);}};
}
async function install(context,table,blocked){
 table={...require('./product_ui.cjs').convenienceDefaults,...table}; // ux_flow.js reads these on every screen
 await context.route('**/*',async route=>{
  const request=route.request(),url=new URL(request.url());
  if(url.origin!==origin){blocked.push(url.origin);return route.abort('blockedbyclient');}
  const name=url.pathname==='/'?'workspace.html':url.pathname.slice(1);
  if(request.method()==='GET'&&/^[a-zA-Z0-9_.-]+$/.test(name)&&fs.existsSync(path.join(root,name))){
   const type=name.endsWith('.html')?'text/html':name.endsWith('.css')?'text/css':name.endsWith('.js')?'text/javascript':'image/png';
   return route.fulfill({status:200,contentType:type,body:fs.readFileSync(path.join(root,name))});}
  const key=request.method()+' '+url.pathname;
  try{if(!Object.hasOwn(table,key))throw Error('no fixture');const v=typeof table[key]==='function'?await table[key](request.postDataJSON()):table[key];return route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(v)});}
  catch(e){const code=e.code||'FIXTURE_RESPONSE_REQUIRED';if(!e.code)blocked.push(key+' '+(request.postDataJSON()?.action||'')+' '+e.message);return route.fulfill({status:409,contentType:'application/json',body:JSON.stringify({error:code})});}
 });
}
// What a beginner sees, plus box geometry: overlap between sibling boxes, gaps and distance from the window edges.
async function inspect(page,tab){return page.evaluate(tab=>{
 const visible=el=>!!el&&el.getClientRects().length>0&&getComputedStyle(el).visibility!=='hidden';
 const scope=tab==='ai'?document.getElementById('of-ai-review'):document.getElementById('of-panel');
 const prefix=tab==='ai'?'ai':'of-convert';
 const strong=[...document.querySelectorAll('button')].filter(b=>visible(b)&&(b.dataset.flowPrimary==='true'||b.dataset.stepPrimary==='true'));
 const cards=[1,2,3].map(k=>{const c=document.getElementById(prefix+'-step-'+k);return {state:c?.dataset.state,open:visible(document.getElementById(prefix+'-step-'+k+'-body')),peek:visible(document.getElementById(prefix+'-step-'+k+'-peek')),summary:document.getElementById(prefix+'-step-'+k+'-summary')?.textContent,fix:visible(document.getElementById(prefix+'-step-'+k+'-fix'))};});
 const r=el=>{const b=el.getBoundingClientRect();return {x:b.left,y:b.top,right:b.right,bottom:b.bottom,w:b.width,h:b.height};};
 const header=document.querySelector('.of-top'),hb=r(header);
 const side=tab==='ai'?scope.querySelector('.ai-work>aside'):scope.querySelector('.of-side'),result=tab==='ai'?scope.querySelector('.ai-results'):scope.querySelector('.of-result');
 const panes=[side,result].filter(visible).map(r);
 const cardBoxes=[...document.querySelectorAll('#'+prefix+'-steps>.of-step-card')].filter(visible).map(r);
 let overlap=0,minGap=Infinity;
 for(const list of [panes,cardBoxes])for(let a=0;a<list.length;a++)for(let b=a+1;b<list.length;b++){const x=list[a],y=list[b];const sep=x.right<=y.x||y.right<=x.x||x.bottom<=y.y||y.bottom<=x.y;if(!sep)overlap++;const gap=Math.max(y.x-x.right,x.x-y.right,y.y-x.bottom,x.y-y.bottom);minGap=Math.min(minGap,gap);}
 // Elements inside open cards must not stick out of their card.
 let outside=0;for(const card of document.querySelectorAll('#'+prefix+'-steps>.of-step-card'))if(visible(card)){const cb=r(card);for(const el of card.querySelectorAll('button,input,select,textarea,label,p,strong,small,div')){if(!visible(el))continue;const b=r(el);if(b.w&&(b.x<cb.x-0.5||b.right>cb.right+0.5))outside++;}}
 const sideBox=side?r(side):null,scroll=side?.querySelector('.of-side-scroll'),firstCard=document.getElementById(prefix+'-step-1');
 return {strong:strong.map(b=>b.id||b.textContent.trim()),strongText:strong.map(b=>b.textContent.trim()),cards,overlap,minGap:minGap===Infinity?null:Math.round(minGap*10)/10,outside,
  headerToPane:panes.length?Math.round(Math.min(...panes.map(p=>p.y))-hb.bottom):null,left:panes.length?Math.round(Math.min(...panes.map(p=>p.x))):null,right:panes.length?Math.round(innerWidth-Math.max(...panes.map(p=>p.right))):null,
  bottomGap:panes.length?Math.round(Math.min(...[...document.querySelectorAll('.of-bottom,.ai-status')].filter(visible).map(e=>r(e).y),innerHeight)-Math.max(...panes.map(p=>p.bottom))):null,
  cardInset:firstCard&&visible(firstCard)&&sideBox?Math.round(Math.min(r(firstCard).x-sideBox.x,sideBox.right-r(firstCard).right)):null,
  cardText:document.getElementById(prefix+'-step-3')?.textContent||'',bodyScroll:document.body.scrollWidth,viewport:innerWidth,menu:visible(document.getElementById('of-more-menu')),convertTools:visible(document.getElementById('of-more-convert'))};},tab);}
(async()=>{
 fs.mkdirSync(evidence,{recursive:true});
 const widths=(process.env.OMNIFORGE_CAPTURE_WIDTHS||'1400,1055').split(',').map(Number),themes=(process.env.OMNIFORGE_CAPTURE_THEMES||'light,dark').split(','),only=process.env.OMNIFORGE_CAPTURE_ONLY||'';
 const browser=await chromium.launch({headless:true,...(process.env.OMNIFORGE_FIXTURE_CHROMIUM?{executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM}:{})});
 const report={scope:'product HTML/CSS/JS in headless Chromium with synthetic APIs; not the installed WKWebView, real files or a real AI call',root,shots:[],failures:[]};
 try{
  for(const theme of themes)for(const width of widths)for(const [name,s] of Object.entries(scenarios)){
   if(only&&!name.startsWith(only))continue;
   const context=await browser.newContext({viewport:{width,height:900},serviceWorkers:'block',colorScheme:theme}),blocked=[],errors=[];
   await context.addInitScript(mode=>{try{localStorage.setItem('omniforge-theme',mode);}catch(_){}window.omniforgeNative={chooseFolder:async id=>({path:id==='ai-input-root'?'/synthetic/변환 결과/노트':'/synthetic/수업 자료'})};},theme);
   await install(context,responses({...s,theme}),blocked);const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
   await page.goto(origin+'/');await page.waitForFunction(()=>window.OmniForgeWorkspaceTools?.snapshot().connected);await page.locator('#of-tab-'+s.tab).click();await page.waitForTimeout(500);
   try{if(s.act)await s.act(page);}catch(e){errors.push('act: '+e.message.split('\n')[0]);}
   await page.waitForTimeout(300);const file=path.join(evidence,`${name}-${width}-${theme}.png`);await page.screenshot({path:file});
   const seen=await inspect(page,s.tab);const entry={name,width,theme,file,blocked,errors,...seen};report.shots.push(entry);if(contrast)entry.contrast=await contrast.audit(page);
   try{
    assert.deepEqual(errors,[]);assert.deepEqual(blocked,[]);assert.ok(seen.bodyScroll<=width+1,'no horizontal page scroll');
    assert.equal(seen.overlap,0,'boxes overlap');assert.ok(seen.minGap===null||seen.minGap>=12,'gap between boxes '+seen.minGap);assert.equal(seen.outside,0,'element sticks out of its card');
    assert.ok(seen.headerToPane>=12,'space under the header '+seen.headerToPane);assert.ok(seen.left>=12&&seen.right>=12,'window side margins '+seen.left+'/'+seen.right);assert.ok(seen.bottomGap>=12,'space above the bottom bar '+seen.bottomGap);
    if(!name.endsWith('more-menu')){assert.equal(seen.strong.length<=1,true,'at most one strong button: '+seen.strong);assert.equal(seen.cards.filter(c=>c.open).length,1,'exactly one open card');}
    const expect=s.expect||{'convert-1-idle':[1,'of-convert-pick'],'convert-2-folder':[2,'of-convert-next-2'],'convert-2-settings':[2,'of-convert-next-2'],'convert-3-ready':[3,'of-convert-run'],'convert-3-running':[3,null],'convert-3-stopped':[3,'of-convert-run'],'convert-3-error':[3,'of-convert-retry'],'convert-3-peek':[3,'of-convert-retry']}[name];
    if(expect){assert.equal(seen.cards.findIndex(c=>c.open)+1,expect[0],'open card');assert.equal(seen.strong[0]??null,expect[1],'primary button');}
    if(s.sendEnabled!==undefined)assert.equal(await page.locator('#ai-send').isEnabled(),s.sendEnabled,'send button enabled only after confirmation with a ready connection');
    if(['ai-3-preview','ai-3-confirmed','ai-3-error'].includes(name))assert.ok(!seen.cardText.includes('답변 작성 중'),'preview is not described as answering');
    if(name.startsWith('ai-3-grade')){assert.equal(await page.locator('#ai-send').isVisible(),false,'no send button when grades block');assert.match(seen.cardText,name.endsWith('blocked')?/1등급\(식별 원본\) 문서가 있어 보낼 수 없어요/:/2등급\(민감\) 문서는 클라우드 AI로 보낼 수 없어요/);assert.ok(await page.locator('#ai-grade-list .of-grade-badge').count()>=3,'grade per document');}
    if(name==='ai-1-grades'){assert.ok(await page.locator('#ai-content .of-grade-badge').count()>=3,'badges in the document list');assert.equal(await page.locator('#ai-grades select').count(),3);}
    if(name==='ai-3-error')assert.equal(await page.locator('#ai-confirm').isEnabled(),false,'confirmation locked without a connection');
    if(name==='ai-3-peek')assert.deepEqual(seen.cards.map(c=>c.peek),[true,true,false],'finished cards open their read-only summary');
    if(name==='convert-3-peek')assert.deepEqual(seen.cards.map(c=>c.peek),[true,true,false],'finished cards open their read-only summary');
    // The result folder's risk grade (shared picker) appears once notes were saved, never before.
    if(name==='convert-3-grades'){assert.equal(await page.locator('#of-convert-grades').isVisible(),true,'grade box after finishing');assert.equal(await page.locator('#of-convert-grade-summary').textContent(),'문서 위험 등급 · 이 폴더 2등급 (기본)');assert.equal(await page.locator('#of-convert-grade select').count(),3,'result folder + two subfolders');}
    if(name==='convert-3-ready'||name==='convert-3-running')assert.equal(await page.locator('#of-convert-grades').isVisible(),false,'no grade box before notes exist');
    if(name==='convert-more-menu')assert.equal(seen.convertTools,true,'conversion tools listed in 더보기');
   }catch(e){report.failures.push(`${name}-${width}-${theme}: ${e.message.split('\n')[0]}`);}
   await context.close();
  }
 }finally{await browser.close();fs.writeFileSync(path.join(evidence,'FLOW-CARDS-UI.json'),JSON.stringify(report,null,1));}
 console.log(JSON.stringify({shots:report.shots.length,failures:report.failures},null,1));
 if(report.failures.length)process.exit(1);
})().catch(e=>{console.error(e);process.exit(1);});
