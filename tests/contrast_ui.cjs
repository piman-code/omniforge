/* Text contrast in light and dark themes (WCAG: 4.5:1 text, 3:1 large or intentionally dimmed text and boundaries).
 * 1. Always: the --of-* light-dark() tokens in workspace.css and the dimming opacities in the shared CSS, computed
 *    for the pairs the step cards use (text on panels, dimmed later cards, disabled buttons, excluded rows).
 * 2. When Playwright and OMNIFORGE_FIXTURE_CHROMIUM are available (NODE_PATH as in verify_product.py): the first
 *    step of the three tabs and the conversion area rendered in headless Chromium in both themes, every visible text measured by
 *    fixtures/contrast_audit.cjs. Without them this part is reported as skipped, never as passed.
 * The full matrix (all states, both widths) is fixtures/render_contrast_ui.cjs. */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=path.resolve(process.argv[2]||path.join(__dirname,'../src/omniforge/web_static'));
const css=name=>fs.readFileSync(path.join(base,name),'utf8');
const workspace=css('workspace.css'),product=css('ui_product.css'),flow=css('flow_steps.css');

// ---- 1. tokens ----
const hex=h=>{h=h.replace('#','');if(h.length===3)h=[...h].map(c=>c+c).join('');return [0,2,4].map(i=>parseInt(h.slice(i,i+2),16)/255);};
const lum=c=>{const f=v=>v<=0.03928?v/12.92:((v+0.055)/1.055)**2.4;return 0.2126*f(c[0])+0.7152*f(c[1])+0.0722*f(c[2]);};
const ratio=(a,b)=>{const x=lum(a),y=lum(b);return (Math.max(x,y)+0.05)/(Math.min(x,y)+0.05);};
const mix=(top,bottom,a)=>top.map((v,i)=>v*a+bottom[i]*(1-a));
const tokens={light:{},dark:{}};
for(const [,name,l,d] of workspace.matchAll(/--of-([a-z]+):light-dark\((#[0-9a-f]+),(#[0-9a-f]+)\)/gi)){tokens.light[name]=hex(l);tokens.dark[name]=hex(d);}
for(const k of ['panel','ink','sub','line','input','active','blue','btn','btnink','warn','bad','good','bg'])assert.ok(tokens.light[k]&&tokens.dark[k],'token --of-'+k);
const opacity=(source,selector)=>{const m=source.match(new RegExp(selector.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+'\\{[^}]*opacity:([.0-9]+)'));assert.ok(m,'opacity for '+selector);return Number(m[1]);};
const dims={later:opacity(product,'.of-step-card[data-state=later]'),disabled:opacity(workspace,'#of-draft button:disabled'),excluded:opacity(workspace,'#of-draft .excluded')};
const checks=[];
for(const theme of ['light','dark']){
 const t=tokens[theme],need=(label,fg,bg,min)=>{const r=ratio(fg,bg);checks.push({theme,label,ratio:Math.round(r*100)/100,min});assert.ok(r>=min,`${theme} ${label}: ${r.toFixed(2)} < ${min}`);};
 for(const surface of ['panel','input','active','bg']){need('ink on '+surface,t.ink,t[surface],4.5);need('sub on '+surface,t.sub,t[surface],4.5);}
 for(const tone of ['blue','warn','bad','good'])for(const surface of ['panel','input','active'])need(tone+' on '+surface,t[tone],t[surface],4.5);
 need('primary button ink',t.btnink,t.btn,4.5);
 for(const surface of ['panel','input'])need('checkbox and step-number ring (sub) on '+surface,t.sub,t[surface],3);
 // Dimmed but readable: the whole element is faded over the panel, so text and its own surface fade together.
 // Disabled buttons carry ink-coloured labels (disabled primaries switch to sub with opacity 1).
 for(const [key,surfaces,inks] of [['later',['panel'],['ink','sub']],['disabled',['panel','input'],['ink']],['excluded',['panel'],['ink','sub']]])
  for(const surface of surfaces)for(const ink of inks){const a=dims[key],bg=mix(t[surface],t.panel,a);need(`${key} (${a}) ${ink} on ${surface}`,mix(t[ink],bg,a),bg,3);}
}
console.log(JSON.stringify({tokens:checks.length,lowest:checks.sort((a,b)=>a.ratio/a.min-b.ratio/b.min).slice(0,4)}));

// ---- 2. rendered first step of every tab, both themes ----
let chromium=null;
try{if(process.env.OMNIFORGE_FIXTURE_CHROMIUM)({chromium}=require('playwright'));}catch(_){}
if(!chromium){console.log('contrast_ui: browser audit SKIPPED (set NODE_PATH to the Playwright modules and OMNIFORGE_FIXTURE_CHROMIUM); token checks passed');return;}
const {audit}=require('./fixtures/contrast_audit.cjs');
const origin='http://omniforge-fixture.invalid';
const empty={items:[],total:0,jobs:[],records:[],mappings:[],paths:[],has_more:false};
const table={'GET /api/session':{token:'synthetic-token'},'GET /api/library-queues':{items:[]},'POST /api/markdown-batch/rules-list':empty,'POST /api/markdown-batch/jobs':empty,'POST /api/markdown-batch/view-load':{view:null},'POST /api/markdown-batch/view-save':{saved:true},
};
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.OMNIFORGE_FIXTURE_CHROMIUM});const failures=[];let screens=0;
 try{
  for(const theme of ['light','dark'])for(const tab of ['vault','mask','links','convert']){
   const context=await browser.newContext({viewport:{width:1055,height:900},serviceWorkers:'block',colorScheme:theme}),errors=[];
   await context.addInitScript(mode=>{try{localStorage.setItem('omniforge-theme',mode);}catch(_){}},theme);
   await context.route('**/*',async route=>{
    const request=route.request(),url=new URL(request.url());if(url.origin!==origin)return route.abort('blockedbyclient');
    const name=url.pathname==='/'?'workspace.html':url.pathname.slice(1);
    if(request.method()==='GET'&&/^[a-zA-Z0-9_.-]+$/.test(name)&&fs.existsSync(path.join(base,name)))
     return route.fulfill({status:200,contentType:name.endsWith('.html')?'text/html':name.endsWith('.css')?'text/css':name.endsWith('.js')?'text/javascript':'image/png',body:fs.readFileSync(path.join(base,name))});
    const key=request.method()+' '+url.pathname;
    if(key==='GET /api/ui/appearance'||key==='POST /api/ui/appearance')return route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({mode:theme})});
    const body=Object.hasOwn(table,key)?table[key]:key==='POST /api/workspace/tools'?empty:null;
    return route.fulfill({status:body?200:409,contentType:'application/json',body:JSON.stringify(body||{error:'FIXTURE_RESPONSE_REQUIRED'})});
   });
   const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
   await page.goto(origin+'/');await page.waitForFunction(()=>window.OmniForgeWorkspaceTools?.snapshot().connected);
   await page.locator('#of-tab-'+tab).click();await page.waitForTimeout(400);
   const result=await audit(page);screens++;
   assert.equal(await page.evaluate(()=>document.documentElement.dataset.theme||getComputedStyle(document.getElementById('of-draft')).colorScheme),theme);
   assert.ok(result.checked>20,`${tab} ${theme}: only ${result.checked} texts measured`);
   for(const f of result.fails)failures.push(`${tab} ${theme}: ${f.kind} ${f.where} "${f.text}" ${f.ratio} < ${f.need} (${f.fg} on ${f.bg})`);
   if(errors.length)failures.push(`${tab} ${theme}: page error ${errors[0]}`);
   await context.close();
  }
 }finally{await browser.close();}
 assert.deepEqual(failures,[],'contrast below threshold');
 console.log(JSON.stringify({browserScreens:screens,failures:0}));
})().catch(e=>{console.error(e.message);process.exit(1);});
