/* Recent folders (recent_folders.js, 2026-10-22): the "최근 폴더 ▾" list after each tab's folder button.
 * Plain node: the list checks (clean, gone, folder name). In headless Chromium with synthetic intercepted APIs only:
 * empty state, recording a dialog pick, newest first without repeats, five per tab, tabs kept apart, choosing from
 * the list, a folder that is gone (not chosen, told, dropped), long paths shown as name + small path, placement.
 * Needs Playwright (NODE_PATH or OMNIFORGE_BROWSER_MODULES) and OMNIFORGE_FIXTURE_CHROMIUM for the browser part. */
const path=require('node:path'),assert=require('node:assert/strict'),os=require('node:os');
const {model}=require(path.resolve(process.argv[2]||path.join(__dirname,'../src/omniforge/web_static'),'recent_folders.js'));

assert.deepEqual(model.clean(['/a','/b']),['/a','/b']);
assert.deepEqual(model.clean(['/1','/2','/3','/4','/5','/6']),['/1','/2','/3','/4','/5'],'five at most');
for(const bad of [null,'/a',['/a','/a'],['relative'],['/a\nb'],[7]])assert.equal(model.clean(bad),null,'rejects '+JSON.stringify(bad));
for(const code of ['WORKSPACE_FOLDER_NOT_FOUND','DIRECTORY_REQUIRED'])assert.equal(model.gone({code}),true);
for(const code of ['WORKSPACE_FOLDER_UNREADABLE','WORKSPACE_FOLDER_ACCESS_DENIED','WORKER_ALREADY_ACTIVE','SYMLINK_NOT_ALLOWED'])assert.equal(model.gone({code}),false,code+' keeps the folder listed');
assert.equal(model.folderName('/Users/가상/문서/3학년 수업/'),'3학년 수업');assert.equal(model.LIMIT,5);
const plain=['clean: absolute, unique, five at most','only a missing folder leaves the list','folder name from a long path'];

let chromium=null;
if(process.env.OMNIFORGE_FIXTURE_CHROMIUM){
 const modules=process.env.OMNIFORGE_BROWSER_MODULES||'';
 for(const name of ['playwright',path.join(modules,'playwright')]){try{({chromium}=require(name));break;}catch(_){}}
}
if(!chromium){console.log(JSON.stringify({test:'recent_folders_ui',passed:plain.length,browser:'SKIPPED (set OMNIFORGE_FIXTURE_CHROMIUM and the Playwright modules)',checks:plain}));return;}
const {install,origin,gradeView}=require('./fixtures/product_ui.cjs');
const BASE='/synthetic/아주 긴 상위 폴더 이름/2026학년도/수업 자료 보관함';
const folder=i=>BASE+'/폴더 '+i;

// The server side of folders/recent*: same rules as workspace_tools.recent_operation, kept per tab.
function server(){
 const s={recent:{},missing:new Set(),next:null,calls:[]};
 const fail=(route,code)=>route.fulfill({status:400,contentType:'application/json',body:JSON.stringify({error:code})});
 const ok=(route,value)=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(value)});
 s.tools=async route=>{const b=route.request().postDataJSON();s.calls.push(b.action);
  if(b.action==='grades/folders')return ok(route,gradeView(b));if(b.action==='drafts/list')return ok(route,{items:[]});
  if(['notes/jobs','notes/structure-jobs'].includes(b.action))return ok(route,{jobs:[]});if(b.action==='notes/recovery-list')return ok(route,{records:[]});if(b.action==='notes/mappings')return ok(route,{mappings:[]});
  if(b.action==='folders/favorites')return ok(route,{paths:[],aliases:{}});
  if(b.action==='folders/validate')return s.missing.has(b.path)?fail(route,'WORKSPACE_FOLDER_NOT_FOUND'):ok(route,{path:b.path});
  if(b.action.startsWith('folders/recent')){const list=s.recent[b.tab]||[];
   if(b.action==='folders/recent')return ok(route,{tab:b.tab,paths:list});
   if(b.action==='folders/recent-add'){if(s.missing.has(b.path))return fail(route,'WORKSPACE_FOLDER_NOT_FOUND');s.recent[b.tab]=[b.path,...list.filter(p=>p!==b.path)].slice(0,5);}
   else s.recent[b.tab]=list.filter(p=>p!==b.path);
   return ok(route,{tab:b.tab,paths:s.recent[b.tab]});}
  return fail(route,'FIXTURE_RESPONSE_REQUIRED');};
 s.table={'GET /api/session':{token:'synthetic-token'},'GET /api/ui/appearance':{mode:'light'},'POST /api/ui/appearance':b=>({mode:b.mode}),'GET /api/library-queues':{items:[]},
  'POST /api/markdown-batch/rules-list':{items:[],total:0,has_more:false},
  'POST /api/markdown-batch/jobs':{items:[],has_more:false},'POST /api/markdown/pick-folder':()=>s.next?{path:s.next}:{}};
 return s;
}
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const shot=async(page,name)=>{if(process.env.OMNIFORGE_SHOTS)await page.screenshot({path:path.join(process.env.OMNIFORGE_SHOTS,name+'.png'),fullPage:true});};
async function open(browser,s,errors){
 const context=await browser.newContext({viewport:{width:1400,height:1000},serviceWorkers:'block'});await install(context,s.table);
 await context.route('**/api/workspace/tools',s.tools);
 const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
 await page.goto(origin+'/');await wait(700);await tab(page,'convert');return {context,page};
}
// 2단위 (2026-11-03): 문서 변환 is the folded 고급 area inside ① (the app opens on ①), so it opens through ① and not a tab button.
// 4단위 (2026-11-03): key md opens ②, whose list shows the older MD-tab list after the privacy list and records picks under mask.
const tab=async(page,name)=>{if(name==='md')name='mask';if(name==='convert'){if(!await page.locator('#of-tab-convert').isVisible())await page.locator('#of-tab-vault').click();if((await page.locator('#of-tab-convert').getAttribute('aria-expanded'))!=='true')await page.locator('#of-tab-convert').click();}else await page.locator('#of-tab-'+name).click();await wait(500);};
// A pick through the real folder button: the favorites dialog, then "다른 폴더 선택…" (the OS dialog, faked).
// After a folder is chosen card ① folds; [고치기] opens it again (the folder button and the list fold with it).
const card1=async page=>{if(!(await page.locator('#of-folder').isVisible()))await page.locator('#of-step-1-fix').click();await wait(200);};
async function pick(page,s,p){s.next=p;await card1(page);await page.locator('#of-folder').click();await page.locator('#of-favorite-browse').click();await wait(400);}
const menu=page=>page.evaluate(()=>{const box=document.getElementById('of-recent-folder'),items=[...box.querySelectorAll('.of-recent-item')];
 return {after:document.getElementById('of-folder').nextElementSibling===box,hidden:box.hidden,open:!box.querySelector('.of-recent-menu').hidden,empty:box.querySelector('.of-recent-empty')?.textContent||'',status:box.querySelector('.of-recent-status').textContent,
  items:items.map(b=>({path:b.dataset.path,name:b.querySelector('.of-recent-name').textContent,small:b.querySelector('.of-recent-path').textContent,title:b.title,nameCut:getComputedStyle(b.querySelector('.of-recent-name')).textOverflow,
   pathSize:parseFloat(getComputedStyle(b.querySelector('.of-recent-path')).fontSize),nameSize:parseFloat(getComputedStyle(b.querySelector('.of-recent-name')).fontSize),fits:b.scrollWidth<=b.clientWidth+1}))};});
const openMenu=async page=>{await card1(page);if(!(await menu(page)).open)await page.locator('#of-recent-folder-toggle').click();await wait(250);return menu(page);};
const input=(page,t)=>page.evaluate(t=>window.OmniForgeWorkspaceTools.batchSnapshot(t==='md'?'mask':t).input,t);

(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM}),errors=[],checks=[];
 try{
  const s=server(),{context,page}=await open(browser,s,errors);
  // Placement on every tab: right after that tab's folder button, and only on the open tab.
  const placed=()=>page.evaluate(()=>Object.fromEntries([['of-convert-pick','of-recent-convert-pick'],['of-folder','of-recent-folder'],['of-links-pick','of-recent-links-pick']].map(([a,b])=>{const el=document.getElementById(b);return [b,{after:document.getElementById(a)?.nextElementSibling===el,shown:!!el&&!el.hidden&&el.offsetParent!==null}];})));
  let where=await placed();assert.ok(where['of-recent-convert-pick'].after&&where['of-recent-convert-pick'].shown,'convert: after 폴더 고르기 '+JSON.stringify(where));
  assert.equal(s.calls.filter(a=>a.startsWith('folders/recent')).length,0,'nothing is read before the list is opened');
  await shot(page,'place-convert');
  await tab(page,'links');where=await placed();await shot(page,'place-links');assert.ok(where['of-recent-links-pick'].after&&where['of-recent-links-pick'].shown,'links '+JSON.stringify(where));
  await tab(page,'md');where=await placed();assert.ok(where['of-recent-folder'].after&&where['of-recent-folder'].shown,'md '+JSON.stringify(where));
  checks.push('list sits right after each tab\'s folder button (convert, MD, privacy, AI, structure) and shows on the open tab only; nothing read until opened');
  // Empty: a short line, nothing to choose.
  let m=await openMenu(page);assert.equal(m.items.length,0);assert.equal(m.empty,model.EMPTY);await shot(page,'recent-empty');
  await page.keyboard.press('Escape');assert.equal((await menu(page)).open,false,'Escape closes the list');
  checks.push('no record: "아직 최근 폴더가 없어요."');
  // Dialog picks are recorded: newest first, a repeat goes to the top once, five at most.
  for(const i of [1,2,3])await pick(page,s,folder(i));
  await pick(page,s,folder(1));
  assert.deepEqual(s.recent.mask,[folder(1),folder(3),folder(2)],'repeat goes to the top, no duplicate (recorded under the one key mask)');assert.equal(s.recent.md,undefined,'nothing new is written under the old md key');
  for(const i of [4,5,6])await pick(page,s,folder(i));
  m=await openMenu(page);assert.deepEqual(m.items.map(x=>x.path),[folder(6),folder(5),folder(4),folder(1),folder(3)],'five newest; the oldest left');
  const first=m.items[0];assert.equal(first.name,'폴더 6');assert.equal(first.small,folder(6));assert.equal(first.title,folder(6));assert.ok(first.pathSize<first.nameSize,'path is smaller than the name');assert.equal(first.nameCut,'ellipsis');assert.ok(m.items.every(x=>x.fits),'long paths stay inside the list');
  await shot(page,'recent-five');
  checks.push('dialog pick recorded; repeat moves to the top once; five per tab, oldest dropped','long path: folder name first, full path small + tooltip, no overflow');
  // Choosing from the list selects the folder and moves it to the top.
  await page.locator('#of-recent-folder .of-recent-item[data-path="'+folder(3)+'"]').click();await wait(400);
  assert.equal(await input(page,'md'),folder(3));assert.equal(s.recent.mask[0],folder(3));assert.match((await menu(page)).status,/‘폴더 3’ 폴더를 골랐어요/);
  checks.push('choosing from the list selects that folder and puts it first');
  // A folder that is gone: not chosen, told, and dropped from the list.
  s.missing.add(folder(4));m=await openMenu(page);
  await page.locator('#of-recent-folder .of-recent-item[data-path="'+folder(4)+'"]').click();await wait(400);
  await card1(page);m=await menu(page);assert.equal(await input(page,'md'),folder(3),'the current folder stays');assert.equal(m.status,model.GONE);assert.ok(!s.recent.mask.includes(folder(4)));
  m=await openMenu(page);assert.ok(!m.items.some(x=>x.path===folder(4)),'gone from the list on screen too');await shot(page,'recent-gone');
  checks.push('missing folder: not selected, "폴더를 찾을 수 없어요", removed from the list');
  // 4단위: an older MD-tab list (from before the merge) shows in ② after the privacy picks; a gone folder leaves both lists.
  await page.keyboard.press('Escape');s.recent.md=[folder(8),folder(3)];m=await openMenu(page);assert.deepEqual(m.items.map(x=>x.path),[folder(3),folder(6),folder(5),folder(1),folder(8)],'privacy list first, then the older MD list without repeats, five at most');
  s.missing.add(folder(8));await page.locator('#of-recent-folder .of-recent-item[data-path="'+folder(8)+'"]').click();await wait(400);await card1(page);assert.equal((await menu(page)).status,model.GONE);assert.ok(!s.recent.md.includes(folder(8))&&!s.recent.mask.includes(folder(8)),'gone from both lists');
  m=await openMenu(page);assert.ok(!m.items.some(x=>x.path===folder(8)));
  checks.push('② shows the older MD-tab list after the privacy list; new picks go to the one key; a gone folder leaves both lists');
  // Typed paths are not recorded.
  const before=JSON.stringify(s.recent);await page.evaluate(p=>window.OmniForgeStepCommon.chooseFolder('mask',p),folder(7));await wait(300);assert.equal(JSON.stringify(s.recent),before,'a typed/dropped folder is not recorded');
  checks.push('typed or dropped folders are not recorded');
  // Narrow window: still inside the card.
  await page.setViewportSize({width:760,height:900});await wait(300);m=await openMenu(page);assert.ok(m.items.every(x=>x.fits));await shot(page,'recent-narrow');
  await context.close();
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({test:'recent_folders_ui',passed:plain.length+checks.length,checks:[...plain,...checks]}));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
