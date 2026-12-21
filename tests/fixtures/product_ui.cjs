/* Playwright-compatible offline route adapter. Uses the exact product HTML/CSS/JS.
 * Call only in a fresh browser context ({serviceWorkers:'block'}); no local server.
 * All requests are intercepted; missing synthetic responses fail closed. */
const fs=require('node:fs'),path=require('node:path');
const root=path.resolve(__dirname,'../../src/omniforge/web_static');
const origin='http://omniforge-fixture.invalid';
// The convenience reads every screen makes on its own (ux_flow.js): empty synthetic state unless a fixture supplies its own.
const convenienceDefaults={'POST /api/convenience/jobs/resume-summary':{tabs:{},unavailable_sources:[],read_only:true},'POST /api/convenience/notify/settings':{enabled:true,min_seconds:30,watcher_active:true,watcher_error:null},
 'POST /api/convenience/notify/recent':{items:[]},'POST /api/convenience/restore/usage':{count:0,records:0,total_bytes:0,oldest_created_at:null,retention_days:90,over_retention:[],items:[],items_truncated:false,complete:true,deletes_anything:false,read_only:true},'POST /api/convenience/jobs/active':{items:[],read_only:true},'POST /api/convenience/jobs/search':{items:[],total:0,offset:0,limit:50,has_more:false,unavailable_sources:[],read_only:true},
 // The MD/privacy tabs read and keep their last view (workspace.js saveViews): nothing saved yet.
 'POST /api/markdown-batch/view-load':b=>({tab:b?.tab,view:null}),'POST /api/markdown-batch/view-save':b=>({tab:b?.tab,saved:true}),
 // 개인정보 가리기 lists a folder's notes under ① (mask_documents.js): an empty page unless a fixture supplies its own.
 'POST /api/markdown-batch/documents':b=>({items:[],total:0,scope_total:0,offset:0,limit:b?.limit||100,has_more:false}),'POST /api/markdown-batch/discard':{discarded:false},
 // The 볼트 동기화 tab looks for a stopped or running sync once on open (vault_sync.js): none yet.
 'POST /api/vault-sync/recent':{last_job:null}};
async function install(context,responses={}) {
  responses={...convenienceDefaults,...responses};
  const requests=[],blocked=[];
  await context.route('**/*',async route=>{
    const request=route.request(),url=new URL(request.url());
    requests.push({method:request.method(),path:url.pathname});
    if(url.origin!==origin){blocked.push(url.origin);return route.abort('blockedbyclient');}
    const name=url.pathname==='/'?'workspace.html':url.pathname.slice(1);
    if(request.method()==='GET'&&/^[a-zA-Z0-9_.-]+$/.test(name)&&fs.existsSync(path.join(root,name))){
      const contentType=name.endsWith('.html')?'text/html':name.endsWith('.css')?'text/css':name.endsWith('.js')?'text/javascript':'image/png';
      return route.fulfill({status:200,contentType,body:fs.readFileSync(path.join(root,name))});
    }
    const key=request.method()+' '+url.pathname;
    if(!Object.hasOwn(responses,key)){blocked.push(key);return route.fulfill({status:409,contentType:'application/json',body:JSON.stringify({error:'FIXTURE_RESPONSE_REQUIRED'})});}
    const response=typeof responses[key]==='function'?await responses[key](request.postDataJSON()):responses[key];
    return route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(response)});
  });
  return {origin,requests,blocked};
}
// Folder risk grades (step card ①): no folder set, two plain subfolders. Fixtures answer this unless a test sets its own.
const gradeView=b=>({path:b.path,grade:null,effective:2,source:'default',from_folder:null,default:2,subfolders:[{name:'수업',path:b.path+'/수업',grade:null,effective:2,source:'default'},{name:'상담',path:b.path+'/상담',grade:null,effective:2,source:'default'}],subfolder_count:2,deeper:[],deeper_count:0});
module.exports={install,origin,convenienceDefaults,gradeView};
