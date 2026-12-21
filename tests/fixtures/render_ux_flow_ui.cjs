/* Offline capture and checks of the work-flow conveniences (ux_flow.js, 2026-10-21): resume card, job-end notices,
 * rule sets (load = replace, undo), result bar with Finder/Obsidian and the next-tab relay, time left, changed files of
 * a restore point, backup space and the job history. Product HTML/CSS/JS in headless Chromium with synthetic
 * intercepted APIs; no server, real folders, files, notices or installed app.
 * Usage: NODE_PATH=<playwright modules> node render_ux_flow_ui.cjs <evidence-dir> [web_static-root]
 * Env: OMNIFORGE_CAPTURE_WIDTHS=1400,1055 OMNIFORGE_CAPTURE_THEMES=light,dark OMNIFORGE_CAPTURE_ONLY=<name prefix> */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright'),{audit}=require('./contrast_audit.cjs');
const evidence=path.resolve(process.argv[2]||'.local-runs/ux-flow-ui/run-001');
const root=path.resolve(process.argv[3]||path.join(__dirname,'../../src/omniforge/web_static'));
const origin='http://omniforge-fixture.invalid',hex=c=>c.repeat(32),scope=hex('5'),jobId=hex('6'),preview=hex('7');
const NOTES='/synthetic/변환 결과/노트';
const samples={mask:[['상담/홍길동 상담 001.md','홍길동 학생과 면담','홍*동'],['수업/수업계획.md','담당 김철수 선생님','김*수']],md:[['수업/1학기/주간계획.md','2학년 1반 수업','2-1'],['생활/학급 공지.md','2학년 1반 공지','2-1']]};
const mdRules=[{operation:'replace',query:'2학년 1반',replacement:'2-1',ignore_whitespace:false}];
const batchJob=tab=>({id:jobId,scope,state:'preview_ready',input_root:NOTES,rules:tab==='mask'?[{mode:'mask',operation:'mask',pattern_kind:'name',mask_style:'middle',needle:''}]:mdRules,fingerprint:'f'.repeat(64),included_matches:2,excluded_matches:0,total_matches:2,matches:2,changed_documents:2,checked_documents:40,total_documents:40,selected_documents:40,documents_total:40,counts_complete:true,preview_editable:true,resume_allowed:false,worker_active:false,cancel_pending:false,save_mode:'original',suffix:'',protect_syntax:true});
const matches=tab=>(samples[tab]||samples.md).map(([name,before,replacement],i)=>({id:String(i+1).repeat(32),name,line:i+1,operation:tab==='mask'?'mask':'replace',pattern_kind:'name',before,replacement,snippet_match_offset:0,snippet_match_length:3}));
const noteJob=(tab,extra)=>({preview_id:preview,batch_job_id:jobId,batch_kind:tab,state:'running',phase:'staging',processed:12,total:40,completed_files:12,total_files:40,worker_active:true,cancel_allowed:true,resume_allowed:false,cancel_pending:false,result:null,error:'',input_root:NOTES,save_mode:'replace',options:{include_body:true,include_filenames:false,include_folders:false,create_backup:true},output_root:'',...extra});
const record={preview_id:preview,state:'completed',kind:'mask',created_at:'2026-10-20T11:42:00+00:00',source_root:NOTES,backup_root:'/synthetic/Library/Application Support/OmniForge/노트 백업/20261020-2042-OmniForge-노트대치-'+preview+'/original',documents:2,create_backup:true,can_rollback:true,can_finish:false};
const at=(day,h)=>new Date(2026,9,day,h,5).toISOString();
const jobRecord=(tab,kind,state,extra={})=>({tab,kind,job_id:extra.job_id||hex(tab==='md'?'a':tab==='mask'?'b':tab==='structure'?'c':'d'),state,raw_state:state,phase:null,processed:40,total:40,input_root:NOTES,output_root:NOTES,save_mode:'replace',created_at:at(20,10),updated_at:at(20,10),error:null,worker_active:false,resume_allowed:false,resume:null,...extra});
const ruleSets=[{id:hex('8'),name:'학기말 정리',updated:1760900000,kind:'md',rule_count:2,mask_styles:[]},{id:hex('9'),name:'학생 가리기',updated:1760800000,kind:'mask',rule_count:2,mask_styles:['phone:all','school:type']}];
const ruleBodies={[hex('8')]:{id:hex('8'),name:'학기말 정리',rules:[{operation:'replace',query:'1학기',replacement:'2학기',ignore_whitespace:false},{operation:'delete',query:'(초안)',replacement:'',ignore_whitespace:false}],updated:1760900000},
 [hex('9')]:{id:hex('9'),name:'학생 가리기',rules:[{mode:'mask',operation:'mask',pattern_kind:'phone',needle:'',mask_style:'all'},{mode:'mask',operation:'mask',pattern_kind:'school',needle:'',mask_style:'type',names:['가온고등학교']}],updated:1760800000}};
const diff={preview_id:preview,state:'completed',source_root:NOTES,backup_available:true,current_readable:true,changed_total:2,unchanged_files:38,changed_after_total:1,unverified_files:0,offset:0,limit:50,has_more:false,read_only:true,
 changed_files:[{path:'상담/홍길동 상담 001.md',changed_by_operation:true,operation_change:'modified',current:'same_as_after',changed_after:false,diff_preview:{available:true,diff:'--- 백업/상담/홍길동 상담 001.md\n+++ 지금/상담/홍길동 상담 001.md\n@@ -1 +1 @@\n-홍길동 학생과 면담\n+홍*동 학생과 면담',truncated:false,identical:false}},
  {path:'수업/수업계획.md',changed_by_operation:true,operation_change:'modified',current:'changed_after',changed_after:true,diff_preview:{available:true,diff:'--- 백업/수업/수업계획.md\n+++ 지금/수업/수업계획.md\n@@ -1,2 +1,2 @@\n-담당 김철수 선생님\n+담당 김*수 선생님\n+(그 뒤 고친 줄)',truncated:true,identical:false}}]};
const usage={count:3,records:4,total_bytes:7340032,oldest_created_at:'2026-06-01T02:00:00+00:00',retention_days:90,over_retention:[{preview_id:hex('e'),kind:'md',created_at:'2026-06-01T02:00:00+00:00',backup_root:'/synthetic/Library/Application Support/OmniForge/노트 백업/20260601-1100-OmniForge-노트대치-eee/original',verified_location:true,exists:true,bytes:4096,files:5,complete:true,age_days:142,review_date:'2026-08-30T02:00:00+00:00',over_retention:true,readable:true}],items:[],items_truncated:false,complete:true,deletes_anything:false,read_only:true};

const scenarios={
 'resume-card':{tab:'convert',resume:true},
 'resume-go':{tab:'convert',resume:true,act:async page=>{await page.locator('#of-resume-go-md').click();await page.waitForTimeout(900);}},
 'resume-go-stopped':{tab:'convert',resume:true,act:async page=>{await page.locator('#of-resume-go-mask').click();await page.waitForTimeout(600);}},
 'notify-menu':{tab:'mask',act:async page=>{await page.locator('#of-more').click();await page.locator('#of-notify-section').scrollIntoViewIfNeeded();}},
 'notify-toast':{tab:'mask',notice:true,act:async page=>{await page.evaluate(()=>window.OmniForgeFlow.pollNotices());await page.waitForTimeout(200);}},
 'ruleset-dialog':{tab:'md',act:async page=>{await pick(page);await page.locator('#of-ruleset-open').click();await page.waitForTimeout(300);}},
 'ruleset-confirm':{tab:'md',act:async page=>{await pick(page);await addRule(page);await page.locator('#of-ruleset-open').click();await page.waitForTimeout(300);await page.locator('#of-ruleset-list .of-ruleset-load').first().click();}},
 'ruleset-loaded':{tab:'md',act:loadMd},
 'ruleset-undone':{tab:'md',act:async page=>{await loadMd(page);await page.locator('#of-ruleset-undo-run').click();await page.waitForTimeout(200);}},
 'ruleset-retired':{tab:'md',act:async page=>{await loadMd(page);await page.locator('#of-find').fill('새로 고친 규칙');await page.waitForTimeout(3300);}},
 'ruleset-mask':{tab:'mask',act:async page=>{await pick(page);await page.locator('#of-ruleset-open').click();await page.waitForTimeout(300);await page.locator('#of-ruleset-list .of-ruleset-load').first().click();await page.locator('#of-ruleset-confirm').click();await page.waitForTimeout(300);}},
 'result-done':{tab:'mask',apply:'done',finished:true,act:async page=>{await applied(page);await page.locator('#of-flow-result').waitFor({timeout:6000});await page.locator('#of-flow-open-finder').click();await page.waitForTimeout(200);}},
 'result-next':{tab:'mask',apply:'done',finished:true,act:async page=>{await applied(page);await page.locator('#of-flow-next-links').click({timeout:6000});await page.waitForTimeout(400);}},
 'result-vault':{tab:'mask',apply:'done',finished:true,vault:true,act:async page=>{await applied(page);await page.locator('#of-flow-open-obsidian').click({timeout:6000});await page.waitForTimeout(200);}},
 // The user's case: the structure tab still had an earlier folder and an attachment base above it; the privacy copy
 // sits elsewhere, so the base follows the new folder, the bar says so, and undo brings both back.
 'result-next-base':{tab:'mask',apply:'done',finished:true,act:async page=>{await earlierStructure(page);await applied(page);await page.locator('#of-flow-next-links').click({timeout:6000});await page.waitForTimeout(400);}},
 'typed-base':{tab:'mask',act:async page=>{await earlierStructure(page);await page.locator('#of-tab-links').click();await page.waitForTimeout(300);const r=page.locator('#of-links-root');await r.click();await r.fill(NOTES);await r.press('Enter');await page.waitForTimeout(150);await page.locator('#of-links-step-1-hint').click();await page.waitForTimeout(300);}},
 'result-next-base-undo':{tab:'mask',apply:'done',finished:true,act:async page=>{await earlierStructure(page);await applied(page);await page.locator('#of-flow-next-links').click({timeout:6000});await page.waitForTimeout(400);await page.locator('#of-links-undo-run').click();await page.waitForTimeout(300);}},
 'eta-running':{tab:'mask',apply:'running',eta:true,act:async page=>{await applied(page);await page.evaluate(()=>window.OmniForgeFlow.pollActive());await page.waitForTimeout(200);}},
 'restore-usage':{tab:'mask',records:[record],act:async page=>{await openRecovery(page);}},
 'restore-diff':{tab:'mask',records:[record],act:async page=>{await openRecovery(page);await page.locator('.of-flow-diff-open').first().click();await page.waitForTimeout(400);await page.locator('#of-diff-files details').nth(1).locator('summary').click();}},
 'history-restore':{tab:'convert',history:true,act:async page=>{await page.locator('#of-more').click();await page.locator('#of-history-open').click();await page.waitForTimeout(500);await page.locator('#of-history-list button:has-text("되돌리기 기록 보기")').nth(1).click();await page.waitForTimeout(800);}},
 'history':{tab:'convert',history:true,act:async page=>{await page.locator('#of-more').click();await page.locator('#of-history-open').click();await page.waitForTimeout(500);}},
};
const EARLIER='/synthetic/이전 노트',EARLIER_BASE='/synthetic/이전 노트';
async function earlierStructure(page){await page.locator('#of-tab-links').click();await page.waitForTimeout(300);await page.evaluate(([folder,base])=>{const r=document.getElementById('of-links-root'),d=document.getElementById('of-links-dependency-root');r.value=folder;r.dispatchEvent(new Event('input',{bubbles:true}));r.dispatchEvent(new Event('change',{bubbles:true}));d.value=base;d.dispatchEvent(new Event('input',{bubbles:true}));},[EARLIER,EARLIER_BASE]);await page.waitForTimeout(200);await page.locator('#of-tab-mask').click();await page.waitForTimeout(400);}
async function pick(page){await page.locator('#of-folder').click();await page.locator('#of-favorite-browse').click();await page.waitForTimeout(300);}
async function addRule(page){await page.locator('#of-find').fill('2학년 1반');await page.locator('#of-replace').fill('2-1');await page.waitForTimeout(100);}
async function loadMd(page){await pick(page);await addRule(page);await page.locator('#of-ruleset-open').click();await page.waitForTimeout(300);await page.locator('#of-ruleset-list .of-ruleset-load').first().click();await page.locator('#of-ruleset-confirm').click();await page.waitForTimeout(300);}
async function previewed(page){await pick(page);await page.locator('#of-main-action').click({timeout:4000});await page.waitForTimeout(700);}
async function applied(page){await previewed(page);await page.locator('#of-mask-step-confirm').check();await page.locator('#of-mask-name-plan-apply').click();await page.waitForTimeout(800);}
async function openRecovery(page){const panel=page.locator('#of-mask-recovery');await panel.scrollIntoViewIfNeeded();if(!await panel.evaluate(d=>d.open))await panel.locator('summary').click();await page.waitForTimeout(500);await page.locator('#of-backup-usage').scrollIntoViewIfNeeded();}

function responses(tab,s,log){
 const job=batchJob(tab);let started=null,noticeCalls=0;
 const c={
  'jobs/resume-summary':()=>s.resume?{tabs:{convert:{latest_state:'completed',unfinished:null},md:{latest_state:'waiting_review',unfinished:jobRecord('md','md_scan','waiting_review',{job_id:jobId,processed:40,total:40,save_mode:null,output_root:null})},
   mask:{latest_state:'interrupted',unfinished:jobRecord('mask','note_apply','interrupted',{processed:12,total:40,resume_allowed:true})},structure:{latest_state:null,unfinished:null}},unavailable_sources:[],read_only:true}:{tabs:{},unavailable_sources:[],read_only:true},
  'notify/settings':()=>({enabled:true,min_seconds:30,watcher_active:true,watcher_error:null,method:'osascript_display_notification',os_permission_checked:false}),
  'notify/settings-save':b=>({enabled:b.enabled!==false,min_seconds:30}),
  'notify/recent':()=>({items:s.notice&&noticeCalls++>0?[{id:1,tab:'mask',job_id:hex('b'),state:'completed',title:'OmniForge',message:'개인정보 가리기 작업이 끝났습니다 (40/40).',delivered:true,delivery_error:null,at:at(21,9)},{id:2,tab:'convert',job_id:hex('d'),state:'failed',title:'OmniForge',message:'문서 변환 작업이 실패했습니다. 앱에서 이유를 확인하세요.',delivered:false,delivery_error:'NOTIFY_FAILED',at:at(21,9)}]:[]}),
  'jobs/active':()=>({items:s.eta?[{...jobRecord('mask','note_apply','running',{processed:12,total:40,worker_active:true}),time_left:{eta_seconds:150,items_per_minute:9,basis_seconds:40,basis_items:6,estimate:true}}]:[],read_only:true}),
  'jobs/search':b=>{
   if(s.history)return {items:[jobRecord('mask','note_apply','completed',{created_at:at(20,15)}),jobRecord('convert','convert_queue','failed',{input_root:'/synthetic/수업 자료',output_root:'/synthetic/수업 자료/변환 결과',save_mode:null,created_at:at(19,11),processed:4,total:5}),jobRecord('structure','structure','interrupted',{processed:3,total:10,created_at:at(18,9)})],total:3,offset:0,limit:50,has_more:false,unavailable_sources:[],read_only:true};
   const finished=s.finished&&started?.state==='completed'&&(b.tabs||[]).includes('mask');
   return {items:finished?[jobRecord('mask','note_apply','completed',{job_id:preview})]:[],total:finished?1:0,offset:0,limit:b.limit||50,has_more:false,unavailable_sources:[],read_only:true};},
  'result/info':b=>({tab:b.tab,job_id:b.job_id,path:NOTES,obsidian_url:s.vault?'obsidian://open?vault=abcd1234&file=%EB%85%B8%ED%8A%B8':null,next_tabs:[{tab:'structure',route:'/api/workspace/tools',action:'notes/structure-start',field:'root',value:NOTES}],auto_start:false,
   obsidian:s.vault?{installed:true,vault_root:'/synthetic/변환 결과',vault_name:'변환 결과',openable:true,reason:null}:{installed:true,vault_root:null,vault_name:null,openable:false,reason:'outside_vault'}}),
  'result/open-folder':()=>({opened:true,path:NOTES}),'result/open-obsidian':()=>{if(!s.vault)throw Object.assign(Error('x'),{code:'CONVENIENCE_OBSIDIAN_OUTSIDE_VAULT'});return {opened:true,path:NOTES,obsidian_url:'obsidian://open?vault=abcd1234',vault_name:'변환 결과'};},
  'rules/list':b=>{const items=ruleSets.filter(x=>!b.kind||x.kind===b.kind);return {items,total:items.length,offset:0,limit:100,has_more:false};},
  'restore/diff':()=>diff,'restore/file-diff':b=>({preview_id:preview,path:b.path,available:true,diff:diff.changed_files.find(f=>f.path===b.path).diff_preview.diff+'\n (전체)',truncated:false,identical:false,read_only:true}),
  'restore/usage':()=>usage};
 const table={'GET /api/session':{token:'synthetic-token'},'GET /api/ui/appearance':{mode:s.theme},'POST /api/ui/appearance':b=>({mode:b.mode}),'GET /api/library-queues':{items:[]},
  'POST /api/vault-sync/recent':{last_job:null},'POST /api/markdown-batch/rules-list':{items:[],total:0},'POST /api/markdown-batch/view-load':{view:null},'POST /api/markdown-batch/view-save':{saved:true},'POST /api/markdown-batch/jobs':{items:[],has_more:false},
  'POST /api/markdown-batch/rules-load':b=>ruleBodies[b.id],'POST /api/markdown-batch/rules-save':b=>({id:hex('f'),name:b.name,rules:b.rules,updated:1}),
  'POST /api/markdown-batch/open':{id:scope,documents_total:40,total:40},'POST /api/markdown-batch/preview':{...job,state:'reading'},
  'POST /api/markdown-batch/status':job,'POST /api/markdown-batch/matches':{items:matches(tab),total:2},
  'GET /api/ai-connections/status':{providers:[],external_requests:[],network:{state:'unknown'}},
  'POST /api/workspace/tools':b=>{if(b.action==='grades/folders')return require('./product_ui.cjs').gradeView(b);
   if(b.action==='drafts/list')return {items:[]};if(b.action==='notes/structure-jobs')return {jobs:[]};if(b.action==='notes/mappings')return {mappings:[]};if(b.action==='folders/favorites')return {paths:[]};
   if(b.action==='notes/jobs')return {jobs:started?[started]:[]};if(b.action==='notes/recovery-list')return {records:s.records||[]};if(b.action==='notes/job-status')return started;
   if(b.action==='notes/rename-preview')return {preview_id:preview,fingerprint:'e'.repeat(64),save_mode:b.save_mode,create_backup:b.create_backup!==false,candidates:samples[tab].map(([p],i)=>({id:String(i+1).repeat(32),kind:'document',path:p,target:p,body_changed:true,selectable:true})),candidate_count:2,warnings:[]};
   if(b.action==='notes/review')return {selection_fingerprint:'d'.repeat(64),save_mode:'replace',backup_required:true,candidates:samples[tab].map(([p,before,after])=>({path:p,target:p,before,after}))};
   if(b.action==='notes/start-apply'){started=s.apply==='done'?noteJob(tab,{state:'completed',phase:'completed',processed:40,completed_files:40,worker_active:false,cancel_allowed:false,result:{output_root:NOTES,original_backed_up:true,backup:{path:record.backup_root,registered:true}}}):noteJob(tab);return started;}
   if(b.action==='vault/pairs')return {sets:[],recent:[]};throw Error('Unexpected synthetic action '+b.action);}};
 for(const [action,fn] of Object.entries(c))table['POST /api/convenience/'+action]=b=>{log.push({action,body:b});return fn(b||{});};
 return table;
}
async function install(context,table,blocked){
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
// Geometry of the new pieces: at least 12px from the box above/below in the same column, no overlap, no top contact.
async function inspect(page){return page.evaluate(()=>{
 const visible=el=>!!el&&el.getClientRects().length>0&&el.checkVisibility({visibilityProperty:true,contentVisibilityAuto:true})&&!el.closest('details:not([open])>:not(summary)');
 const box=el=>{const r=el.getBoundingClientRect();return {x:Math.round(r.x),y:Math.round(r.y),right:Math.round(r.right),bottom:Math.round(r.bottom)};};
 // The neighbour's drawn edge: its parts with a border, a background, own text or a control. Wrappers only pad.
 const draws=e=>{const cs=getComputedStyle(e),bg=cs.backgroundColor;return parseFloat(cs.borderTopWidth)>0||parseFloat(cs.borderBottomWidth)>0||bg&&bg!=='rgba(0, 0, 0, 0)'&&bg!=='transparent'||e.matches('button,input,select,textarea,progress')||[...e.childNodes].some(n=>n.nodeType===3&&n.textContent.trim());};
 const edge=(el,last)=>{const parts=[el,...el.querySelectorAll('*')].filter(e=>visible(e)&&!['absolute','fixed'].includes(getComputedStyle(e).position)&&draws(e)).map(e=>e.getBoundingClientRect());if(!parts.length)return last?el.getBoundingClientRect().bottom:el.getBoundingClientRect().top;return last?Math.max(...parts.map(r=>r.bottom)):Math.min(...parts.map(r=>r.top));};
 const ids=['of-flow-band','of-resume-card','of-flow-notices','of-flow-result','of-ruleset-row','of-ruleset-undo','of-backup-usage','of-flow-eta'];
 const pieces=[];
 for(const id of ids){const el=document.getElementById(id);if(!visible(el))continue;
  const sib=dir=>{let s=el[dir];while(s&&(!visible(s)||['absolute','fixed'].includes(getComputedStyle(s).position)))s=s[dir];return s;};
  const prev=sib('previousElementSibling'),next=sib('nextElementSibling'),r=box(el);
  const inline=getComputedStyle(el).display.startsWith('inline');
  pieces.push({id,box:r,line:el.tagName==='SMALL',gapAbove:prev&&!inline?Math.round(r.y-edge(prev,true)):null,gapBelow:next&&!inline?Math.round(edge(next,false)-r.bottom):null,above:prev?.id||prev?.className||null,below:next?.id||next?.className||null});}
 const header=document.querySelector('.of-top'),band=document.getElementById('of-flow-band');
 const bandTop=visible(band)?Math.round(band.getBoundingClientRect().y-header.getBoundingClientRect().bottom):null;
 const dialog=document.getElementById('of-overlay');const dialogOpen=visible(dialog)&&!dialog.hidden;
 const strong=[...document.querySelectorAll('button')].filter(b=>visible(b)&&(b.dataset.stepPrimary==='true'||b.dataset.flowPrimary==='true')&&!b.closest('#of-overlay')).map(b=>b.id||b.textContent.trim());
 const dialogPrimary=dialogOpen?[...document.querySelectorAll('#of-dialog-body button')].filter(b=>visible(b)&&(b.classList.contains('primary')||b.classList.contains('of-primary'))).map(b=>b.id||b.textContent.trim()):[];
 const flowStrong=[...document.querySelectorAll('[id^=of-flow],[id^=of-resume],[id^=of-ruleset],[id^=of-notify],[id^=of-diff],.of-flow-diff-open')].filter(b=>b.tagName==='BUTTON'&&visible(b)&&(b.dataset.stepPrimary==='true'||b.dataset.flowPrimary==='true'||b.classList.contains('of-primary'))).map(b=>b.id);
 const debug=(()=>{const el=document.getElementById('of-flow-result');const prev=el?.previousElementSibling;if(!prev||!visible(el))return null;const top=el.getBoundingClientRect().top;return [prev,...prev.querySelectorAll('*')].filter(e=>visible(e)&&draws(e)&&e.getBoundingClientRect().bottom>top).slice(0,5).map(e=>e.tagName+'#'+e.id+'.'+e.className+' '+Math.round(e.getBoundingClientRect().bottom)+' '+getComputedStyle(e).position);})();
 return {debug,pieces,bandTop,strong,dialogOpen,dialogPrimary,flowStrong,bodyScroll:document.documentElement.scrollWidth,viewport:innerWidth,tab:window.OmniForgeWorkspaceTools.snapshot().tab};});}
const texts=(page,sel)=>page.locator(sel).allTextContents().catch(()=>[]);
(async()=>{
 fs.mkdirSync(evidence,{recursive:true});
 const widths=(process.env.OMNIFORGE_CAPTURE_WIDTHS||'1400,1055').split(',').map(Number),themes=(process.env.OMNIFORGE_CAPTURE_THEMES||'light,dark').split(','),only=process.env.OMNIFORGE_CAPTURE_ONLY||'';
 const browser=await chromium.launch({headless:true,...(process.env.OMNIFORGE_FIXTURE_CHROMIUM?{executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM}:{})});
 const report={scope:'product HTML/CSS/JS in headless Chromium with synthetic APIs; not the installed WKWebView, real notices, Finder or Obsidian',root,shots:[],failures:[]};
 try{
  for(const theme of themes)for(const width of widths)for(const [name,s] of Object.entries(scenarios)){
   if(only&&!name.startsWith(only))continue;
   const context=await browser.newContext({viewport:{width,height:960},serviceWorkers:'block',colorScheme:theme}),blocked=[],errors=[],log=[];
   await context.addInitScript(mode=>{try{localStorage.setItem('omniforge-theme',mode);}catch(_){}window.omniforgeNative={chooseFolder:async()=>({path:'/synthetic/변환 결과/노트'})};},theme);
   await install(context,responses(s.tab,{...s,theme},log),blocked);const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
   await page.goto(origin+'/');await page.waitForFunction(()=>window.OmniForgeWorkspaceTools?.snapshot().connected&&window.OmniForgeFlow);await page.locator('#of-tab-'+(s.tab==='md'?'mask':s.tab)).click();await page.waitForTimeout(500);
   try{if(s.act)await s.act(page);}catch(e){errors.push('act: '+e.message.split('\n')[0]);}
   await page.waitForTimeout(250);const file=path.join(evidence,`${name}-${width}-${theme}.png`);await page.screenshot({path:file});
   const seen=await inspect(page),contrast=await audit(page);
   const entry={name,width,theme,file,blocked,errors,calls:log.map(x=>x.action),notices:await texts(page,'#of-flow-notices .of-flow-notice'),...seen,contrast:{checked:contrast.checked,fails:contrast.fails,lowest:contrast.lowest.slice(0,2)}};report.shots.push(entry);
   try{
    assert.deepEqual(errors,[]);assert.deepEqual(blocked,[]);assert.ok(seen.bodyScroll<=width+1,'no horizontal page scroll');
    assert.deepEqual(contrast.fails,[],'contrast');assert.ok(seen.strong.length<=1,'at most one strong step button: '+seen.strong);assert.deepEqual(seen.flowStrong,[],'new buttons are never the strong one');
    assert.ok(seen.dialogPrimary.length<=1,'one primary in a dialog');
    if(seen.bandTop!==null)assert.ok(seen.bandTop>=12,'band keeps 12px under the header: '+seen.bandTop);
    for(const p of seen.pieces){const need=p.line?6:12;if(p.gapAbove!==null)assert.ok(p.gapAbove>=need,p.id+' gap above '+p.gapAbove+' ('+p.above+')');if(p.gapBelow!==null)assert.ok(p.gapBelow>=need,p.id+' gap below '+p.gapBelow+' ('+p.below+')');}
    const v=await page.evaluate(()=>({tools:['convert','md','mask'].includes(window.OmniForgeWorkspaceTools.snapshot().tab)?window.OmniForgeWorkspaceTools.stepCapture(window.OmniForgeWorkspaceTools.snapshot().tab):null,find:document.getElementById('of-find')?.value,links:document.getElementById('of-links-root')?.value}));
    if(name==='resume-card'){assert.deepEqual(await texts(page,'#of-resume-card .of-flow-row strong'),['MD 일괄 정리 · 확인 기다림','개인정보 가리기 · 중간에 멈춤']);}
    if(name==='resume-go'){assert.equal(seen.tab,'mask','4단위: an MD record opens ②');assert.equal(v.tools.folder,NOTES);assert.match(await page.locator('#of-resume-note').textContent(),/미리보기를 다시 불러왔어요/);assert.ok(!log.some(x=>/resume$|apply/.test(x.action)),'nothing restarted');}
    if(name==='resume-go-stopped'){assert.equal(seen.tab,'mask');assert.equal(v.tools.folder,'','a stopped apply keeps its tab as it restores itself');assert.match(await page.locator('#of-resume-note').textContent(),/저절로 시작하지는 않아요/);}
    if(name==='notify-menu'){await page.locator('#of-notify-enabled').uncheck();await page.waitForTimeout(200);assert.deepEqual(log.filter(x=>x.action==='notify/settings-save').map(x=>x.body),[{enabled:false}]);assert.ok(!log.some(x=>x.action==='notify/test'),'test notice only on click');}
    if(name==='notify-toast'){assert.equal(await page.locator('#of-flow-notices .of-flow-notice').count(),2);assert.match((await texts(page,'#of-flow-notices'))[0],/앱 안에만/);}
    if(name==='ruleset-dialog'){assert.deepEqual(await texts(page,'#of-ruleset-list .of-flow-row strong'),['학기말 정리','학생 가리기'],'4단위: ② lists the typed, mask and mixed sets');assert.match(await page.locator('#of-ruleset-lead').textContent(),/합치지 않아요/);}
    if(name==='ruleset-confirm')assert.match(await page.locator('.of-flow-confirm').textContent(),/지금 규칙 1개를 빼고 ‘학기말 정리’의 규칙 2개로 바꿔요/);
    if(name==='ruleset-loaded'){assert.deepEqual(v.tools.settings.rules.map(r=>r.query),['1학기','(초안)'],'replaced, not merged');assert.equal(v.find,'');assert.match(await page.locator('#of-ruleset-undo').textContent(),/학기말 정리.*이전 규칙 1개/);}
    if(name==='ruleset-undone'){assert.deepEqual(v.tools.settings.rules,[],'earlier (empty) rule list back');assert.equal(v.find,'2학년 1반','earlier draft back');}
    if(name==='ruleset-mask'){assert.deepEqual(v.tools.settings.types.sort(),['phone','school']);assert.equal(v.tools.settings.schools,'가온고등학교');}
    if(name==='result-done'){assert.match(await page.locator('#of-flow-result').textContent(),/결과 폴더 ‘노트’/);assert.equal(await page.locator('#of-flow-obsidian-hint').textContent(),'이 폴더는 Obsidian 볼트 밖이라 열 수 없어요 · Finder에서 보기를 쓰세요.');assert.equal(await page.locator('#of-flow-open-obsidian').isVisible(),false,'no link that would end in Obsidian\'s Vault not found');assert.equal(await page.locator('#of-flow-open-finder').isVisible(),true);assert.match(await page.locator('#of-flow-result-note').textContent(),/Finder/);assert.ok(log.some(x=>x.action==='result/open-folder'));}
    if(name==='result-vault'){assert.match(await page.locator('#of-flow-obsidian-hint').textContent(),/볼트 ‘변환 결과’ 안의 폴더예요/);assert.match(await page.locator('#of-flow-result-note').textContent(),/볼트 ‘변환 결과’를 열어 달라고 보냈어요/);assert.ok(log.some(x=>x.action==='result/open-obsidian'));}
    if(name==='result-next-base'){const base=await page.locator('#of-links-dependency-root').inputValue();assert.equal(seen.tab,'links');assert.equal(v.links,NOTES);assert.equal(base,'','the base that did not hold the new folder goes back to the folder itself');
     assert.match(await page.locator('#of-links-undo').textContent(),/첨부 기준 폴더도 새 폴더로 맞췄어요 · 안내 노트·저장 방식은 그대로예요/);assert.equal(await page.locator('#of-links-step-1-summary').evaluate(e=>getComputedStyle(e).whiteSpace),'nowrap');}
    if(name==='typed-base'){assert.equal(await page.locator('#of-links-dependency-root').inputValue(),'');assert.match(await page.locator('#of-links-undo').textContent(),/첨부 기준 폴더도 새 폴더로 맞췄어요/,'a typed path + Enter also says the base moved: '+await page.locator('#of-links-undo').textContent()+' hidden='+await page.locator('#of-links-undo').isHidden());}
    if(name==='result-next-base-undo'){assert.equal(v.links,EARLIER);assert.equal(await page.locator('#of-links-dependency-root').inputValue(),EARLIER_BASE,'undo returns the old base with the old folder');assert.match(await page.locator('#of-links-undo').textContent(),/첨부 기준 폴더도 이전 값으로 되돌렸어요/);}
    if(name==='result-next'){assert.equal(seen.tab,'links');assert.equal(v.links,NOTES);assert.ok(!log.some(x=>/start|apply/.test(x.action)),'next tab is filled, not started');}
    if(name==='eta-running')assert.equal(await page.locator('#of-flow-eta').textContent(),'약 3분 남음');
    if(name==='restore-usage'){assert.match(await page.locator('#of-backup-usage').textContent(),/백업 3개 · 모두 7.0MB.*90일이 지난 백업 1개.*앱은 백업을 지우지 않아요/);assert.equal(await page.locator('.of-flow-diff-open').count(),1);
     assert.equal(await page.locator('#of-mask-recovery button:has-text("이 시점으로 되돌리기")').isDisabled(),true,'restore keeps its confirm checkbox');}
    if(name==='restore-diff'){assert.match(await page.locator('#of-dialog-body').textContent(),/바뀐 파일 2개.*또 바꾼 파일 1개/);assert.equal(await page.locator('#of-diff-files details[data-after=true]').count(),1);assert.ok(!log.some(x=>/recover/.test(x.action)));}
    if(name==='ruleset-retired')assert.equal(await page.locator('#of-ruleset-undo').isVisible(),false,'an edit after loading retires the undo');
    if(name==='history-restore'){assert.equal(seen.tab,'links');assert.equal(await page.locator('#of-mask-recovery').isVisible(),true,'restore points visible in the structure tab');assert.equal(await page.locator('#of-mask-recovery').evaluate(d=>d.open),true);}
    if(name==='history'){assert.equal(await page.locator('#of-history-list .of-flow-row').count(),3);assert.equal(await page.locator('#of-history-list button:has-text("결과 폴더 보기")').count(),1);assert.equal(await page.locator('#of-history-list button:has-text("되돌리기 기록 보기")').count(),2);}
   }catch(e){report.failures.push(`${name}-${width}-${theme}: ${e.message.split('\n')[0]}`);}
   await context.close();
  }
 }finally{await browser.close();fs.writeFileSync(path.join(evidence,'UX-FLOW-UI.json'),JSON.stringify(report,null,1));}
 console.log(JSON.stringify({shots:report.shots.length,failures:report.failures},null,1));
 if(report.failures.length)process.exit(1);
})().catch(e=>{console.error(e);process.exit(1);});
