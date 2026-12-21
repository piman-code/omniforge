/* Superseded on 2026-10-20: the structure buttons moved from the right footer into the left step cards.
 * Geometry for the current layout is checked by render_structure_apply_ui.cjs; this file keeps the earlier footer contract for reference. */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright'),{install}=require('./product_ui.cjs');
const output=path.resolve(process.argv[2]);
(async()=>{
 const candidates=Array.from({length:100},(_,i)=>({id:'c'+i,path:'synthetic-'+i+'.md',target:'synthetic-'+i+'.md',selectable:true}));
 const plan={preview_id:'a'.repeat(32),fingerprint:'f',candidate_count:213,candidates,full_folder_copy:true};
 let job=null;
 const responses={'GET /api/session':{token:'fixture'},'GET /api/ui/appearance':{mode:'dark'},'POST /api/ui/appearance':b=>b,'GET /api/library-queues':{items:[]},'POST /api/markdown-batch/rules-list':{items:[]},'POST /api/markdown-batch/jobs':{items:[]},'GET /api/ai-connections/status':{providers:[],external_requests:[],network:{state:'unknown'}},'POST /api/workspace/tools':b=>{if(b.action==='grades/folders')return require('./product_ui.cjs').gradeView(b);
 if(['drafts/list','notes/jobs','notes/structure-jobs'].includes(b.action))return{items:[],jobs:[]};
 if(b.action==='notes/structure-start')return{scan_job_id:plan.preview_id,state:'completed',phase:'ready',worker_active:false,checked_documents:613,total_documents:613,options:{root:'/synthetic'},result:plan};
 if(b.action==='notes/review')return{selection_fingerprint:'s',candidates:candidates.map(c=>({...c,before:'Original',after:'Original\n[[added]]'}))};
 if(b.action==='notes/structure-start-apply')return job={scan_job_id:plan.preview_id,state:'running',phase:'copying',worker_active:true,cancel_allowed:true,resume_allowed:false,processed:22,total:613};
 if(b.action==='notes/structure-status')return job;
 if(b.action==='notes/structure-cancel')return job={...job,state:'cancelled',worker_active:false,cancel_allowed:false,resume_allowed:true};
 throw Error(b.action);
 }};
 const browser=await chromium.launch({headless:true,...(process.env.OMNIFORGE_FIXTURE_CHROMIUM?{executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM}:{})});try{const ctx=await browser.newContext({viewport:{width:1100,height:760},serviceWorkers:'block'});const a=await install(ctx,responses),page=await ctx.newPage();await page.goto(a.origin);await page.waitForFunction(()=>window.OmniForgeWorkspaceTools?.snapshot().connected);await page.locator('#of-tab-links').click();await page.locator('#of-links-root').fill('/synthetic');await page.locator('#of-link-plan-preview').click();await page.locator('#of-link-plan-next').waitFor();
 const geometry=async id=>page.evaluate(id=>{const scroll=document.getElementById('of-structure-scroll'),footer=document.getElementById('of-link-plan-footer'),button=document.getElementById(id);scroll.scrollTop=0;const f=footer.getBoundingClientRect(),b=button.getBoundingClientRect(),s=scroll.getBoundingClientRect();return{footer:{top:f.top,bottom:f.bottom},button:{top:b.top,bottom:b.bottom,width:b.width},scroll:{top:s.top,bottom:s.bottom,height:scroll.scrollHeight,client:scroll.clientHeight},height:innerHeight,overflow:document.documentElement.scrollWidth>innerWidth,outside:!scroll.contains(footer)};},id);
 const check=g=>{assert.ok(g.outside);assert.ok(g.scroll.height>g.scroll.client);assert.ok(g.footer.bottom<=760);assert.ok(g.button.top>=g.footer.top&&g.button.bottom<=g.footer.bottom);assert.ok(g.button.width>0);assert.equal(g.overflow,false);};
 const pager=await geometry('of-link-plan-next');check(pager);await page.locator('#of-link-plan-output').fill('/synthetic-copy');await page.locator('#of-link-plan-review').click();await page.locator('#of-link-plan-references').check();await page.locator('#of-link-plan-apply').click();await page.locator('#of-link-plan-stop').waitFor();const active=await geometry('of-link-plan-stop');check(active);await page.screenshot({path:path.join(output,'STRUCTURE-ACTIVE-1100.png')});await page.locator('#of-link-plan-stop').click();await page.locator('#of-link-plan-resume').waitFor();const paused=await geometry('of-link-plan-resume');check(paused);await page.screenshot({path:path.join(output,'STRUCTURE-PAUSED-1100.png')});fs.writeFileSync(path.join(output,'STRUCTURE-FOOTER.json'),JSON.stringify({passed:true,scope:'offline synthetic actual product HTML CSS JS; native separate',pager,active,paused},null,2)+'\n');}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
