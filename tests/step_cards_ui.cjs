/* Step cards (approved test view A) with the real workspace.html structure and note_operations.js handlers.
 * A small synthetic DOM stands in for the browser; geometry and colours are checked in fixtures/render_step_cards_ui.cjs. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const base=path.resolve(__dirname,'../src/omniforge/web_static'),source=fs.readFileSync(path.join(base,'note_operations.js'),'utf8'),markup=fs.readFileSync(path.join(base,'workspace.html'),'utf8');
const tick=async(n=8)=>{for(let i=0;i<n;i++)await new Promise(r=>setTimeout(r,1));};

// --- minimal DOM: tree, compound selectors (tag/#id/.class/[attr]/[attr=v]/:checked), events with capture ---
class Node0{constructor(doc){this.doc=doc;this.parentElement=null;this.childNodes=[];}
 get previousSibling(){const p=this.parentElement;return p?p.childNodes[p.childNodes.indexOf(this)-1]||null:null;}
 remove(){const p=this.parentElement;if(p){p.childNodes.splice(p.childNodes.indexOf(this),1);this.parentElement=null;}}
 before(...nodes){const p=this.parentElement;for(const x of nodes){const node=p.doc.wrap(x);node.remove();p.childNodes.splice(p.childNodes.indexOf(this),0,node);node.parentElement=p;}}
 after(...nodes){const p=this.parentElement;let at=p.childNodes.indexOf(this)+1;for(const x of nodes){const node=p.doc.wrap(x);node.remove();at=p.childNodes.indexOf(this)+1+nodes.indexOf(x);p.childNodes.splice(at,0,node);node.parentElement=p;}}}
class Text extends Node0{constructor(doc,text){super(doc);this.data=String(text);}get textContent(){return this.data;}}
class Comment extends Node0{constructor(doc,text){super(doc);this.data=text;}get textContent(){return '';}}
class El extends Node0{
 constructor(doc,tag){super(doc);this.localName=tag.toLowerCase();this.tagName=tag.toUpperCase();this.attrs={};this.dataset={};this.listeners=[];this.hidden=false;this.disabled=false;this.checked=false;this.value='';this.type='';this.name='';this.className='';this.open=false;this.style={};
  const el=this;this.classList={add:(...c)=>{const s=new Set(el.className.split(/\s+/).filter(Boolean));c.forEach(x=>s.add(x));el.className=[...s].join(' ');},remove:(...c)=>{el.className=el.className.split(/\s+/).filter(x=>x&&!c.includes(x)).join(' ');},contains:c=>el.className.split(/\s+/).includes(c),toggle:(c,on)=>{(on??!el.classList.contains(c))?el.classList.add(c):el.classList.remove(c);}};}
 set id(v){this._id=v;this.doc.ids.set(v,this);}get id(){return this._id||'';}
 get children(){return this.childNodes.filter(c=>c instanceof El);}
 get lastChild(){return this.childNodes.at(-1)||null;}
 get firstChild(){return this.childNodes[0]||null;}
 get textContent(){return this.childNodes.map(c=>c.textContent).join('');}
 set textContent(v){for(const c of [...this.childNodes])c.remove();if(v!==''&&v!=null)this.append(String(v));}
 get options(){return this.children.filter(c=>c.localName==='option');}
 append(...nodes){for(const x of nodes){const node=this.doc.wrap(x);node.remove();this.childNodes.push(node);node.parentElement=this;}}
 prepend(...nodes){const list=nodes.map(x=>this.doc.wrap(x));for(const node of list)node.remove();this.childNodes.unshift(...list);for(const node of list)node.parentElement=this;}
 replaceChildren(...nodes){for(const c of [...this.childNodes])c.remove();this.append(...nodes);}
 insertBefore(node,ref){if(!ref)return this.append(node);ref.before(node);}
 contains(node){for(let n=node;n;n=n.parentElement)if(n===this)return true;return false;}
 attr(name){if(name==='id')return this.id||null;if(name==='class')return this.className||null;if(name==='hidden')return this.hidden?'':null;if(['name','value','type'].includes(name))return this[name]||null;if(name.startsWith('data-')){const key=name.slice(5).replace(/-([a-z])/g,(_,c)=>c.toUpperCase());return this.dataset[key]??null;}return this.attrs[name]??null;}
 setAttribute(k,v){if(k==='id')this.id=v;else if(k==='class')this.className=v;else if(k==='hidden')this.hidden=true;else if(['name','value','type'].includes(k))this[k]=String(v);else if(k.startsWith('data-'))this.dataset[k.slice(5).replace(/-([a-z])/g,(_,c)=>c.toUpperCase())]=String(v);else this.attrs[k]=String(v);}
 getAttribute(k){return this.attr(k);}removeAttribute(k){if(k.startsWith('data-'))delete this.dataset[k.slice(5).replace(/-([a-z])/g,(_,c)=>c.toUpperCase())];else delete this.attrs[k];}
 matches(selector){return selector.split(',').some(s=>{const parts=s.trim().match(/^([a-z]*)(.*)$/);if(parts[1]&&parts[1]!==this.localName)return false;for(const m of parts[2].matchAll(/#([\w-]+)|\.([\w-]+)|\[([\w-]+)(?:=([^\]]+))?\]|:(checked)/g)){if(m[1]&&this.id!==m[1])return false;if(m[2]&&!this.classList.contains(m[2]))return false;if(m[3]){const v=this.attr(m[3]);if(v===null||m[4]!==undefined&&v!==m[4].replace(/^"|"$/g,''))return false;}if(m[5]&&!this.checked)return false;}return true;});}
 querySelectorAll(selector){const out=[];const walk=el=>{for(const c of el.children){if(c.matches(selector))out.push(c);walk(c);}};walk(this);return out;}
 querySelector(selector){return this.querySelectorAll(selector)[0]||null;}
 closest(selector){for(let n=this;n instanceof El;n=n.parentElement)if(n.matches(selector))return n;return null;}
 addEventListener(type,fn,capture){this.listeners.push({type,fn,capture:capture===true||capture?.capture===true});}
 dispatch(type){const event={type,target:this,stopped:false,preventDefault(){},stopImmediatePropagation(){this.stopped=true;},stopPropagation(){this.stopped=true;}},path=[];for(let n=this.parentElement;n;n=n.parentElement)path.unshift(n);
  for(const n of path){for(const l of n.listeners)if(l.type===type&&l.capture&&!event.stopped)l.fn(event);if(event.stopped)return event;}
  for(const l of this.listeners)if(l.type===type&&l.capture&&!event.stopped)l.fn(event);if(event.stopped)return event;
  const result=this['on'+type]?.(event);for(const l of this.listeners)if(l.type===type&&!l.capture&&!event.stopped)l.fn(event);
  for(const n of path.reverse()){for(const l of n.listeners)if(l.type===type&&!l.capture&&!event.stopped)l.fn(event);}
  event.result=result;return event;}
 async click(){if(this.disabled)return;if(this.type==='checkbox')this.checked=!this.checked;const e=this.dispatch('click');await e.result;if(this.type==='checkbox')this.dispatch('change');}
 change(){this.dispatch('change');}
 scrollIntoView(){}
}
function documentFrom(html){
 const doc={ids:new Map(),listeners:{},wrap:x=>x instanceof Node0?x:new Text(doc,x),createElement:t=>new El(doc,t),createComment:t=>new Comment(doc,t),getElementById:id=>{const el=doc.ids.get(id);return el&&doc.body.contains(el)?el:null;},addEventListener:(k,f)=>(doc.listeners[k]??=[]).push(f),dispatchEvent:e=>{for(const f of doc.listeners[e.type]||[])f(e);}};
 doc.body=new El(doc,'body');const stack=[doc.body],voids=new Set(['input','br','img','meta','link','hr']);
 const body=html.slice(html.indexOf('<body>')+6,html.indexOf('</body>'));
 for(const m of body.matchAll(/<(\/?)([a-z0-9]+)((?:\s+[\w:-]+(?:="[^"]*")?)*)\s*\/?>|([^<]+)/gi)){
  if(m[4]!==undefined){const text=m[4].replace(/&amp;/g,'&').replace(/&lt;/g,'<').replace(/&gt;/g,'>');if(text.trim())stack.at(-1).append(text);continue;}
  if(m[1]){stack.pop();continue;}
  const el=new El(doc,m[2]);for(const a of m[3].matchAll(/([\w:-]+)(?:="([^"]*)")?/g)){if(a[1]==='checked')el.checked=true;else if(a[1]==='hidden')el.hidden=true;else if(a[1]==='disabled')el.disabled=true;else if(a[1]==='open')el.open=true;else el.setAttribute(a[1],a[2]??'');}
  stack.at(-1).append(el);if(!voids.has(m[2].toLowerCase()))stack.push(el);
 }
 return doc;
}
// Shown = no hidden ancestor and no closed <details> ancestor (except its own summary).
function shown(el){for(let n=el;n instanceof El;n=n.parentElement){if(n.hidden)return false;const d=n.parentElement;if(d?.localName==='details'&&!d.open&&n.localName!=='summary')return false;}return true;}

function env({tab='mask',jobs=[],records=[],startApply=null,grades=null}={}){
 const doc=documentFrom(markup),$=id=>doc.getElementById(id),root=$('of-draft');
 // ui_product.js: the side column scrolls above a pinned bottom, and the more menu exposes a tools section.
 const side=root.querySelector('.of-side'),bottom=root.querySelector('.of-side-bottom'),scroll=doc.createElement('div');scroll.className='of-side-scroll';for(const c of [...side.children])if(c!==bottom)scroll.append(c);side.prepend(scroll);
 const tools=doc.createElement('section');tools.id='of-more-tools';root.append(tools);
 for(const id of ['of-local-links-options','of-local-links-results','of-links-root','of-links-mode','of-compare-options']){const e=doc.createElement('div');e.id=id;root.append(e);}
 $('of-links-root').value='/synthetic';$('of-links-mode').value='local';$('of-name-style').value='middle';$('of-md-operation').value='replace';
 const calls=[],state={tab,batch:{md:{epoch:1,input:'',job:null,saveMode:'original',locked:false,historyOnly:false,ackPartial:false},mask:{epoch:1,input:'',job:null,saveMode:'original',locked:false,historyOnly:false,ackPartial:false}},jobs,records,startApply,jobStatus:null};
 const candidate={id:'doc1',kind:'document',path:'상담/홍길동.md',target:'상담/홍*동.md',body_changed:true,selectable:true,before:'홍길동',after:'홍*동'};
 const w={snapshot:()=>({tab:state.tab,conversionLocked:false}),batchSnapshot:t=>state.batch[t],readable:e=>e.message,markCompareDirty(){},setBatchSaveMode:(t,v)=>{state.batch[t].saveMode=v;},acknowledgePartial(){},pickFolder:async()=>({path:'/copies'}),
  api:async(action,payload)=>{calls.push({action,payload});
   if(action==='grades/folders'&&grades)return grades(payload);
   if(action==='notes/jobs')return {jobs:state.jobs};if(action==='notes/recovery-list')return {records:state.records};if(action==='notes/mappings')return {mappings:[]};if(action==='notes/structure-jobs')return {jobs:[]};
   if(action==='notes/rename-preview')return state.renamePreview?state.renamePreview(payload):{preview_id:'p1',fingerprint:'f1',save_mode:payload.save_mode,candidates:[candidate]};
   if(action==='notes/review')return {selection_fingerprint:'s1',save_mode:payload.save_mode,candidates:[candidate],...(state.reviewExtra||{})};
   if(action==='notes/start-apply')return state.startApply(payload);
   if(action==='notes/job-status')return state.jobStatus||state.jobs[0];
   throw Error('Unexpected '+action);}};
 const mainClicks=[];$('of-main-action').addEventListener('click',()=>mainClicks.push(state.tab));
 class Option extends El{constructor(text,value){super(doc,'option');this.textContent=text;this.value=value;}}
 const context={setTimeout,document:doc,window:{OmniForgeWorkspaceTools:w,OmniForgeMoreMenu:{tools},...(grades?{OmniForgeGrades:globalThis.OmniForgeGrades}:{})},Option,CustomEvent:class{constructor(type,args){this.type=type;this.detail=args?.detail;}},Set,Map,JSON,Array,Number,String,Object,Promise,Error};
 vm.createContext(context);vm.runInContext(source.replace(/\}\)\(\);\s*$/,'globalThis.scopeState=scopes;})();'),context);
 const emit=(type,detail={})=>doc.dispatchEvent({type,detail});
 const setBatch=(t,b)=>{state.batch[t]={...state.batch[t],...b};emit('omniforge:batch-status',{tab:t});};
 const primary=()=>root.querySelectorAll('[data-step-primary]').filter(shown);
 const openCards=()=>[1,2,3].filter(k=>shown($('of-step-'+k+'-body')));
 return {doc,$,root,state,calls,emit,setBatch,primary,openCards,mainClicks,scopes:context.scopeState,setTab:t=>{state.tab=t;$('of-md-options').hidden=t!=='md';$('of-mask-options').hidden=t!=='mask';emit('omniforge:workspace-rendered',{tab:t});}};
}
const ready=(n=8)=>({id:'job1',state:'preview_ready',fingerprint:'jf',included_matches:n,excluded_matches:0,total_matches:n,selected_documents:613,preview_editable:true});

(async()=>{
 const checks=[];
 {// privacy: card 1 → 2 → 3, one primary button at a time, advanced folded
  const e=env(),$=e.$;e.setTab('mask');await tick();
  assert.equal($('of-steps').hidden,false);assert.deepEqual(e.openCards(),[1]);assert.equal($('of-step-1').dataset.state,'now');assert.equal($('of-step-2').dataset.state,'later');
  assert.deepEqual(e.primary().map(b=>b.id),['of-folder']);assert.ok($('of-step-1-body').contains($('of-folder')));
  assert.equal($('of-mask-options').querySelector('.of-step-chips'),null,'no separate chips');const kinds=$('of-mask-auto').querySelectorAll('input').filter(i=>i.name==='of-mask');assert.deepEqual(kinds.map(i=>i.value),['literal','name','name_list','phone','rrn','card','account','birth_date','email','address','student_id','vehicle','id_number','school','document_number','secret','phrase']);assert.deepEqual(kinds.filter(i=>i.checked),[],'nothing checked by default');
  const adv=$('of-mask-advanced'),auto=$('of-mask-auto');assert.equal(adv.localName,'div','nothing folds in ②');assert.equal(auto.parentElement,$('of-mask-options'));
  for(const id of ['of-excel','of-protect','of-protect-note','of-school-field','of-mask-hints'])assert.ok(auto.contains($(id)),id);for(const id of ['of-mask-scope-body','of-mask-scope-filename','of-mask-scope-folder'])assert.ok(adv.contains($(id)),id);
  assert.equal(shown($('of-protect')),false);assert.equal(shown($('of-name-style')),false,'card 2 is still closed');
  checks.push('privacy starts on card 1 with the folder button as the only primary; frequent kinds are chips and the rest (incl. Excel list, protection and name/folder scope) fold into advanced settings');
  e.setBatch('mask',{input:'/synthetic/변환 결과/노트'});await tick();
  assert.deepEqual(e.openCards(),[2]);assert.equal($('of-step-1').dataset.state,'done');assert.equal($('of-step-1-summary').textContent,'노트');assert.equal(shown($('of-step-1-fix')),true);
  assert.deepEqual(e.primary().map(b=>b.id),['of-main-action']);assert.ok($('of-step-2-body').contains($('of-main-action')));assert.equal(shown($('of-name-style')),true);assert.equal(shown($('of-card')||e.root.querySelector('input[name=of-mask][value=card]')),true,'every kind shows once card 2 is open');
  checks.push('choosing a folder completes card 1 with a summary and opens card 2 with the preview button as primary');
  e.setBatch('mask',{job:ready(8)});await tick();
  assert.deepEqual(e.openCards(),[3]);assert.equal($('of-step-2-summary').textContent,'8곳 선택');assert.equal($('of-step-1-summary').textContent,'노트 · 613개 노트');
  const apply=$('of-mask-name-plan-apply');assert.deepEqual(e.primary().map(b=>b.id),['of-mask-name-plan-apply']);assert.equal(apply.textContent,'원본에 적용하기 (8곳)');assert.equal(apply.disabled,true,'confirmation required first');
  assert.equal($('of-mask-save-original').checked,true);assert.equal($('of-mask-create-backup').checked,true);assert.equal(shown($('of-mask-create-backup')),true);assert.match($('of-mask-step-confirm').parentElement.textContent,/8곳을 원본 파일에 바로 적용/);
  e.calls.length=0;apply.disabled=false;await apply.click();await tick();assert.equal(e.calls.length,0,'apply click is blocked while the confirmation is unchecked');
  checks.push('a ready preview opens card 3: original + backup on by default, apply is the single primary and stays blocked until the confirmation is checked');
  await $('of-step-2-fix').click();assert.deepEqual(e.openCards(),[2]);assert.deepEqual(e.primary().map(b=>b.id),['of-step-next-2']);assert.equal($('of-step-next-2').textContent,'다음: 적용하기 (8곳 선택)');
  await $('of-step-next-2').click();assert.deepEqual(e.openCards(),[3]);
  checks.push('[고치기] reopens a finished card and its "다음" button returns to the apply card');
  // apply → running → stopped job notice; the notice lives in card 3
  e.state.startApply=()=>({preview_id:'p1',batch_kind:'mask',state:'running',phase:'staging',worker_active:true,cancel_allowed:true,processed:10,total:613,save_mode:'replace',input_root:'/synthetic/변환 결과/노트'});
  e.state.jobStatus={preview_id:'p1',batch_kind:'mask',state:'running',phase:'staging',worker_active:true,cancel_allowed:true,processed:300,total:613,save_mode:'replace',input_root:'/synthetic/변환 결과/노트'};
  await $('of-mask-step-confirm').click();assert.equal(apply.disabled,false);const run=apply.click();await tick(20);
  assert.deepEqual(e.calls.map(c=>c.action).slice(0,3),['notes/rename-preview','notes/review','notes/start-apply']);assert.equal(e.calls.find(c=>c.action==='notes/start-apply').payload.create_backup,true);
  assert.equal($('of-step-3-summary').textContent,'적용 중');assert.deepEqual(e.primary(),[]);assert.equal(shown($('of-step-setup-mask')),false);assert.equal(shown($('of-mask-name-plan-notice')),true);assert.ok($('of-step-3-body').contains($('of-mask-name-plan-notice')));
  assert.match($('of-mask-name-plan-notice-step').textContent,/3단계 중 2단계/);assert.equal(shown($('of-step-2-fix')),false,'no editing while applying');
  checks.push('applying runs the existing preview → review → start-apply calls with backup; card 3 shows the "3단계 중 n단계" notice and no primary button');
  e.state.jobStatus={...e.state.jobStatus,state:'completed',phase:'completed',worker_active:false,cancel_allowed:false,processed:613,completed_files:613,total_files:613,result:{output_root:'/synthetic/변환 결과/노트',original_backed_up:true,backup:{path:'/synthetic/백업/original'}}};await run;await tick();
  assert.equal($('of-step-3-summary').textContent,'완료');assert.match($('of-step-state-mask').textContent,/끝났어요 · 원본에 적용했어요/);assert.match($('of-step-state-mask').textContent,/백업해 뒀어요/);assert.ok($('of-step-state-mask').querySelector('details'),'paths fold under 자세히 보기');
  assert.equal(['of-step-1','of-step-2','of-step-3'].every(id=>$(id).dataset.state==='done'),true);assert.deepEqual(e.primary(),[]);
  checks.push('completion shows a done card (all steps ✓) with backup status and folded paths');}
 {// a replacement stopped in its last step: finish/rollback card with server flags
  const job={preview_id:'p9',batch_kind:'mask',state:'interrupted',phase:'committing',worker_active:false,resume_allowed:true,cancel_allowed:false,processed:613,total:613,save_mode:'replace',input_root:'/synthetic/노트',options:{include_body:true}};
  const e=env({jobs:[job],records:[{preview_id:'p9',state:'recovery_needed',source_root:'/synthetic/노트',backup_root:'/synthetic/백업',can_finish:true,can_rollback:true}]}),$=e.$;e.setTab('mask');await tick(20);
  assert.deepEqual(e.openCards(),[3]);assert.equal($('of-step-3-summary').textContent,'멈춤');assert.equal($('of-step-2-summary').textContent,'기록된 작업');
  assert.equal($('of-mask-name-plan-resume').textContent,'교체 마무리하기');assert.deepEqual(e.primary().map(b=>b.id),['of-mask-name-plan-resume']);assert.equal($('of-mask-name-plan-resume').disabled,true);assert.equal(shown($('of-mask-name-plan-rollback')),true);
  await $('of-mask-name-plan-recovery-ack').click();assert.equal($('of-mask-name-plan-resume').disabled,false);assert.equal(shown($('of-step-setup-mask')),false);assert.equal(shown($('of-step-1-fix')),false);
  checks.push('a stopped last step opens card 3 with [교체 마무리하기] as primary and [변경 전으로 되돌리기] beside it, both behind the existing acknowledgement');}
 {// source changed after preview: error card with one retry button
  const e=env(),$=e.$;e.setTab('mask');e.setBatch('mask',{input:'/synthetic/노트',job:ready(3)});await tick();
  e.state.startApply=()=>{throw Object.assign(Error('원본이 바뀌었습니다.'),{code:'NOTE_OPERATIONS_SOURCE_CHANGED'});};
  await $('of-mask-step-confirm').click();await $('of-mask-name-plan-apply').click();await tick();
  assert.equal($('of-step-3-summary').textContent,'확인 필요');assert.match($('of-step-state-mask').textContent,/적용하지 않았어요/);assert.match($('of-step-state-mask').textContent,/NOTE_OPERATIONS_SOURCE_CHANGED/);
  assert.equal($('of-step-state-mask').querySelector('details').open,false,'code folded');assert.deepEqual(e.primary().map(b=>b.id),['of-step-retry']);
  await $('of-step-retry').click();assert.deepEqual(e.mainClicks,['mask']);assert.deepEqual(e.openCards(),[2]);
  checks.push('a changed source shows an error card whose only primary is [미리보기 다시 만들기]; it reruns the existing preview button from card 2');}
  // copy mode whose save result is uncertain: no "files unchanged" claim and no retry push
  const e2=env(),$2=e2.$;e2.setTab('mask');e2.setBatch('mask',{input:'/synthetic/노트',job:ready(3)});await tick();e2.scopes.mask.mode.value='copy';e2.scopes.mask.controller.output.value='/copies';e2.scopes.mask.mode.onchange();await tick();
  e2.state.startApply=()=>{throw Object.assign(Error('저장 완료 여부를 확인할 수 없습니다.'),{code:'NOTE_OPERATIONS_PUBLICATION_UNCERTAIN'});};
  await $2('of-mask-step-confirm').click();await $2('of-mask-name-plan-apply').click();await tick();
  assert.match($2('of-step-state-mask').textContent,/결과 미확인/);assert.doesNotMatch($2('of-step-state-mask').textContent,/바꾸지 않았어요/);assert.deepEqual(e2.primary(),[]);
  checks.push('an uncertain copy save says "결과 미확인" and offers no retry button');
 {// MD: replace/delete/find choice, preview → review → apply one primary at a time, find-only never reaches card 3
  const e=env({tab:'md'}),$=e.$;e.setTab('md');e.setBatch('md',{input:'/synthetic/노트'});await tick();
  // 4단위 (2026-11-03): the typed rules are the "내가 정한 문구" group of ②: 바꾸기·지우기 on top, 찾기만 and the whitespace box in the folded 고급.
  const seg=$('of-mask-options').querySelector('.of-segments');assert.equal(seg.hidden,false);assert.deepEqual(seg.querySelectorAll('[data-mode]').map(b=>[b.querySelector('b').textContent,b.hidden]),[['찾기만',true],['바꾸기',false],['지우기',false]]);assert.equal($('of-md-operation').parentElement.hidden,true);
  const heads=$('of-mask-options').children.filter(c=>c.localName==='h3').map(h=>h.textContent);assert.deepEqual(heads,['자동으로 찾아 가리기 · 무엇을 가릴까요?','내가 정한 문구 · 무엇을 바꿀까요?'],'two rule groups on top of card 2');
  const adv=$('of-mask-advanced');assert.equal(adv.localName,'div');for(const id of ['of-whitespace','of-find-only','of-rule-add','of-mask-scope-filename','of-mask-custom'])assert.ok(adv.contains($(id)),id);assert.ok(!adv.contains($('of-mask-auto')),'the automatic group is on top, not in the rest');assert.ok(!adv.contains($('of-find'))&&!adv.contains($('of-replace-field')),'find and replace stay on top');
  const mdAdv=$('of-md-advanced');for(const id of ['of-md-protect','of-md-scope-filename'])assert.ok(mdAdv.contains($(id)),id+' (the md pane keeps only its own boxes)');
  e.setBatch('md',{job:{...ready(5),rules:[{operation:'replace',query:'1학기',replacement:'2학기'}]}});await tick();const p='of-md-name-plan-';
  assert.deepEqual(e.openCards(),[3]);assert.equal($('of-md-save-original').checked,true);
  // Card 3 = where to save → backup → one confirmation → [원본에 적용하기 (N곳)], like privacy; the two server checks run inside that click.
  const at=el=>{let n=el;while(n&&n.parentElement!==$('of-step-setup-md'))n=n.parentElement;return $('of-step-setup-md').children.indexOf(n);};
  assert.ok(at($('of-md-create-backup'))<at($('of-md-step-confirm'))&&at($('of-md-step-confirm'))<at($(p+'apply')),'backup → confirmation → apply in one card');
  assert.deepEqual(e.primary().map(b=>b.id),[p+'apply']);assert.equal($(p+'apply').textContent,'원본에 적용하기 (5곳)');assert.equal($(p+'apply').disabled,true,'confirmation first');
  for(const id of [p+'preview',p+'review',p+'references',p+'replace-confirm'])assert.equal(shown($(id)),false,id+' stays inside the single apply step');
  assert.match($('of-md-step-confirm').parentElement.textContent,/5곳을 원본 파일에 바로 적용/);assert.match($('of-md-step-confirm').parentElement.textContent,/백업해 둬요/);
  e.calls.length=0;$(p+'apply').disabled=false;await $(p+'apply').click();await tick();assert.equal(e.calls.length,0,'apply is blocked while the confirmation is unchecked');
  checks.push('MD card 3 shows save choice → backup → one confirmation → [원본에 적용하기 (N곳)] as the single primary; the old 후보 확인/전후 확인 buttons are not separate steps');
  // Finished cards open a read-only summary on click; nothing else changes.
  const before=JSON.stringify({step:$('of-steps').dataset.step,open:e.openCards(),calls:e.calls.length,c:Object.fromEntries(Object.entries(e.scopes.md.controller.state).filter(([k])=>!['selected','scanExcluded'].includes(k)).map(([k,v])=>[k,v&&typeof v==='object'?JSON.stringify(v):v])),inputs:e.root.querySelectorAll('input').map(i=>[i.id,i.checked,i.value])});
  const head=k=>$('of-step-'+k).querySelector('.of-step-head');
  assert.equal($('of-step-1').dataset.peekable,'true');assert.equal(head(1).getAttribute('aria-expanded'),'false');assert.equal(shown($('of-step-1-peek')),false);
  await head(1).click();await head(2).click();
  assert.equal(shown($('of-step-1-peek')),true);assert.match($('of-step-1-peek').textContent,/\/synthetic\/노트/);assert.match($('of-step-1-peek').textContent,/613개/);assert.equal(head(1).getAttribute('aria-expanded'),'true');
  assert.match($('of-step-2-peek').textContent,/“1학기” → “2학기”/);assert.match($('of-step-2-peek').textContent,/5곳 선택/);assert.match($('of-step-2-peek').textContent,/바꾸기/);
  const after=JSON.stringify({step:$('of-steps').dataset.step,open:e.openCards(),calls:e.calls.length,c:Object.fromEntries(Object.entries(e.scopes.md.controller.state).filter(([k])=>!['selected','scanExcluded'].includes(k)).map(([k,v])=>[k,v&&typeof v==='object'?JSON.stringify(v):v])),inputs:e.root.querySelectorAll('input').map(i=>[i.id,i.checked,i.value])});
  assert.equal(after,before,'viewing a finished card changes no step, choice, request or job state');assert.equal(shown($('of-step-1-fix')),true,'[고치기] stays separate');
  await $('of-step-1-fix').click();assert.deepEqual(e.openCards(),[1]);assert.equal($('of-step-1').dataset.peekable,'false','the open card has no summary toggle');
  await $('of-step-next-1').click();await tick();assert.deepEqual(e.openCards(),[2]);await $('of-step-next-2').click();await tick();assert.deepEqual(e.openCards(),[3]);await head(1).click();await head(1).click();assert.equal(shown($('of-step-1-peek')),false,'a second click folds it again');
  checks.push('clicking a ✓ card head folds/unfolds folder path·note count and the find→replace rule with the selected count, without changing any state; [고치기] still edits');
  // One click runs rename-preview → review → start-apply (backup on, then off) with 650 candidates.
  const many=Array.from({length:650},(_,i)=>({id:'d'+i,kind:'document',path:'반'+(i%111)+'/노트'+i+'.md',target:'반'+(i%111)+'/노트'+i+'.md',body_changed:i<300,selectable:i<300,blocked:i>=300,reason:i<300?'body_matches':'NO_CHANGES'}));
  e.state.renamePreview=payload=>({preview_id:'p650',fingerprint:'f650',save_mode:payload.save_mode,candidates:many,coverage:{analyzed_documents:650,total_documents:650}});
  e.state.startApply=payload=>({preview_id:'p650',batch_kind:'md',state:'completed',phase:'completed',worker_active:false,completed_files:650,total_files:650,save_mode:'replace',input_root:'/synthetic/노트',result:{output_root:'/synthetic/노트',original_backed_up:payload.create_backup,create_backup:payload.create_backup,backup:payload.create_backup?{path:'/synthetic/백업'}:undefined}});
  const t0=Date.now();await $('of-md-step-confirm').click();assert.equal($(p+'apply').disabled,false);await $(p+'apply').click();await tick(20);
  assert.deepEqual(e.calls.map(c=>c.action),['notes/rename-preview','notes/review','notes/start-apply']);const start=e.calls.at(-1).payload;
  assert.equal(start.selected_ids.length,300);assert.equal(start.confirm_replace,true);assert.equal(start.confirm_references,true);assert.equal(start.create_backup,true);
  assert.equal(e.scopes.md.results.querySelectorAll('.of-note-candidate').length,650,'all 650 candidates rendered');assert.ok(Date.now()-t0<3000,'650 candidates render quickly');
  assert.equal($('of-step-3-summary').textContent,'완료');assert.match($('of-step-state-md').textContent,/끝났어요 · 원본에 적용했어요/);assert.match($('of-step-state-md').textContent,/백업해 뒀어요/);assert.deepEqual(e.primary(),[]);
  checks.push('[원본에 적용하기] runs rename-preview → review → start-apply in one click with 650 candidates (300 selected), backup on, and ends on the done card');
  e.setBatch('md',{epoch:3,job:{...ready(5),id:'job3',rules:[{operation:'replace',query:'1학기',replacement:'2학기'}]}});await tick();
  assert.equal(e.scopes.md.controller.state.complete,false);$('of-md-create-backup').checked=false;$('of-md-create-backup').change();await tick();
  assert.match($('of-md-step-confirm').parentElement.textContent,/백업은 만들지 않아요/);assert.equal($('of-md-step-confirm').checked,false,'a changed setting asks for the confirmation again');
  e.calls.length=0;await $('of-md-step-confirm').click();await $(p+'apply').click();await tick(20);
  assert.equal(e.calls.find(c=>c.action==='notes/rename-preview').payload.create_backup,false);assert.equal(e.calls.at(-1).payload.create_backup,false);assert.match($('of-step-state-md').textContent,/백업은 만들지 않았어요/);
  checks.push('with backup off the same single click sends create_backup=false and the done card says no backup was made');
  // A preview that never answers can be left: [확인 멈추기] clears the wait, the late answer is ignored, and the next click starts over.
  e.setBatch('md',{epoch:4,job:{...ready(5),id:'job4'}});await tick();let release;e.state.renamePreview=()=>new Promise(r=>{release=r;});e.calls.length=0;
  await $('of-md-step-confirm').click();const hung=$(p+'apply').click();await tick();
  assert.match($(p+'apply-reason').textContent,/적용 1\/3 · 바뀔 파일을 확인하고 있어요… \d+초/);assert.equal(shown($('of-md-step-stop')),true);assert.equal($(p+'apply').disabled,true);assert.equal(shown($('of-step-1-fix')),false,'no editing while a check runs');
  await $('of-md-step-stop').click();await tick();
  assert.equal(e.scopes.md.controller.state.busy,false);assert.equal(e.scopes.md.controller.state.run,null);assert.equal(shown($('of-md-step-stop')),false);assert.match($('of-md-name-plan-state').textContent,/기다림을 멈췄습니다/);
  release({preview_id:'late',fingerprint:'x',candidates:many});await hung;await tick();
  assert.equal(e.scopes.md.controller.state.plan,null,'the late answer is not used');assert.deepEqual(e.calls.map(c=>c.action),['notes/rename-preview']);
  e.state.renamePreview=payload=>({preview_id:'p2',fingerprint:'f2',save_mode:payload.save_mode,candidates:many});
  if(!$('of-md-step-confirm').checked)await $('of-md-step-confirm').click();assert.equal($(p+'apply').disabled,false,'apply is available again');
  // A review with link/attachment impact stops once; the second click applies that reviewed selection without new checks.
  e.setBatch('md',{epoch:5,job:{...ready(5),id:'job5'}});await tick();e.calls.length=0;e.state.reviewExtra={reference_warnings:[{path:'수업/관련.md',target:'상담/홍길동.md',reason:'INBOUND_ORIGINAL_UNCHANGED'}]};
  if(!$('of-md-step-confirm').checked)await $('of-md-step-confirm').click();await $(p+'apply').click();await tick(20);
  assert.deepEqual(e.calls.map(c=>c.action),['notes/rename-preview','notes/review']);assert.match($('of-md-name-plan-state').textContent,/링크·첨부 영향이 있어요/);assert.match($(p+'apply-reason').textContent,/한 번 더 누르세요/);assert.equal($(p+'apply').disabled,false);
  await $(p+'apply').click();await tick(20);assert.deepEqual(e.calls.map(c=>c.action),['notes/rename-preview','notes/review','notes/start-apply']);e.state.reviewExtra=null;
  checks.push('MD shows link/attachment impact from the review before applying; the next click applies the same reviewed selection');
  checks.push('a check that never answers shows elapsed time and [확인 멈추기]; leaving it unlocks the card and ignores the late answer');
  $('of-md-operation').value='find';e.setBatch('md',{epoch:2,job:{...ready(5),id:'job2',total_matches:5}});await tick();
  assert.deepEqual(e.openCards(),[2]);assert.equal($('of-step-3-summary').textContent,'찾기만 · 파일을 바꾸지 않음');assert.equal($('of-step-3').dataset.state,'later');assert.equal(shown($('of-step-next-2')),false);
  checks.push('find-only stays on card 2 and labels card 3 as not changing files');
  e.setTab('convert');await tick();
  assert.equal($('of-steps').hidden,true);assert.ok(e.root.querySelector('.of-side-bottom').contains($('of-main-action')));assert.ok(e.root.querySelector('.of-side-bottom').contains($('of-folder-path')));assert.equal($('of-folder').parentElement.previousSibling?.data,'step-home');assert.deepEqual(e.root.querySelectorAll('[data-step-primary]'),[]);
  e.setTab('md');await tick();assert.ok($('of-step-1-body').contains($('of-folder')));
  checks.push('the conversion tab gets its folder/path/main button back in their original places; returning to MD moves them into the cards again');}
 {// risk grades: the shared folder grade picker (step_common.js) sits in card ① of both tabs and follows each tab's folder
  require(path.join(base,'step_common.js'));
  const asked=[],e=env({tab:'md',grades:p=>{asked.push(p.path);const set=p.path.endsWith('노트');return {path:p.path,grade:null,effective:set?3:2,source:set?'folder':'default',subfolders:[],subfolder_count:0,deeper_count:0};}}),$=e.$;
  e.setTab('md');await tick();
  const box=$('of-step-grades');assert.ok(box,'grade picker installed');assert.ok($('of-step-1-body').contains(box),'in card ①');assert.equal($('of-step-path-slot').previousSibling,box,'under the folder, above the typed path');
  assert.match($('of-step-grades-summary').textContent,/폴더를 고르면 정할 수 있어요/);assert.deepEqual(asked,[],'no folder, no request');
  e.setBatch('md',{input:'/synthetic/수업'});await tick();
  assert.deepEqual(asked,['/synthetic/수업']);assert.equal($('of-step-grades-summary').textContent,'문서 위험 등급 · 이 폴더 2등급 (기본)');
  e.emit('omniforge:workspace-rendered',{tab:'md'});await tick();assert.equal(asked.length,1,'a redraw does not ask again');
  e.setTab('mask');e.setBatch('mask',{input:'/synthetic/변환 결과/노트'});await tick();
  assert.deepEqual(asked,['/synthetic/수업','/synthetic/변환 결과/노트'],'each tab shows its own folder');assert.equal($('of-step-grades-summary').textContent,'문서 위험 등급 · 이 폴더 3등급 (상위 폴더 지정)');
  assert.ok($('of-step-1-body').contains(box));
  assert.doesNotMatch(source.slice(source.indexOf("id:'of-step-grades'"),source.indexOf("id:'of-step-grades'")+120),/onChange/,'MD and privacy work does not depend on grades, so a change drops nothing');
  checks.push('MD and privacy card ① show the shared folder risk grade picker for the chosen folder, once per folder, and switch with the tab');}
 console.log(JSON.stringify({passed:checks.length,checks,scope:'real note_operations.js + workspace.html structure in a synthetic DOM; browser layout in fixtures/render_step_cards_ui.cjs'},null,2));
})().catch(e=>{console.error(e);process.exit(1);});
