/* Document risk grades on screen (2026-10-21): wording (step_common.js), the folder grade
 * picker, grade badges and the "등급 규칙으로 제외" fold in 구조 정리.
 * Synthetic DOM and synthetic API answers only; the server decides and enforces grades (test_document_grades.py).
 */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=path.resolve(process.argv[2]||path.join(__dirname,'../src/omniforge/web_static'));
const read=name=>fs.readFileSync(path.join(base,name),'utf8');
require(path.join(base,'step_common.js'));const G=globalThis.OmniForgeGrades;assert.ok(G,'step_common.js publishes OmniForgeGrades');
const checks=[];const ok=async(name,fn)=>{await fn();checks.push(name);};
const tick=()=>new Promise(r=>setTimeout(r,0));

// A tiny DOM: enough for the picker's details/select rows.
class El{constructor(tag,doc){this.tag=tag;this.doc=doc;this.children=[];this.dataset={};this.attrs={};this.hidden=false;this.disabled=false;this.value='';this._text='';}
 set id(v){this._id=v;this.doc.ids.set(v,this);}get id(){return this._id;}
 set textContent(v){this._text=String(v);this.children=[];}get textContent(){return this._text+this.children.map(c=>c.textContent).join('');}
 append(...v){for(const c of v){c.parent=this;this.children.push(c);}}replaceChildren(...v){this.children=[];this.append(...v);}setAttribute(k,v){this.attrs[k]=String(v);}
 all(){return this.children.flatMap(c=>[c,...c.all()]);}find(tag){return this.all().filter(c=>c.tag===tag);}}
function makeDoc(){const doc={ids:new Map(),createElement:tag=>new El(tag,doc),getElementById:id=>doc.ids.get(id)};return doc;}

(async()=>{
await ok('wording: grade names, sources and link rules',()=>{
 assert.equal(G.short(1),'1등급');assert.equal(G.short(null),'등급 미확인');assert.equal(G.name(2),'2등급 · 민감');
 assert.equal(G.source({grade_source:'note'}),'노트 머리말');assert.equal(G.source({source:'folder'}),'폴더 지정');assert.equal(G.source({grade_source:'default'}),'기본값');
 assert.equal(G.rule('TARGET_GRADE_1'),'1등급 노트로 가는 링크');assert.equal(G.rule('LOWER_GRADE_TARGET'),'덜 민감한 노트에서 더 민감한 노트로 가는 링크');
 const doc=makeDoc(),b=G.badge(doc,3,'머리말');assert.equal(b.textContent,'3등급 · 머리말');assert.equal(b.dataset.grade,'3');
});
await ok('folder picker: shows this folder and its subfolders, saves one change and reloads',async()=>{
 const doc=makeDoc(),calls=[];let changed=0,grades={};
 const view=p=>({path:p,grade:grades[p]??null,effective:grades[p]??2,source:grades[p]?'folder':'default',subfolder_count:2,deeper_count:0,
  subfolders:['상담','수업'].map(n=>({name:n,path:p+'/'+n,grade:grades[p+'/'+n]??null,effective:grades[p+'/'+n]??grades[p]??2}))});
 const api=async(action,body)=>{calls.push([action,body]);if(action==='grades/folders')return view(body.path);if(action==='grades/folders-save'){grades[body.path]=body.grade;return {};}throw Error(action);};
 const picker=G.picker(doc,{id:'t-grades',api,onChange:()=>changed++});
 assert.match(doc.getElementById('t-grades-summary').textContent,/폴더를 고르면 정할 수 있어요/,'the fold stays in place before a folder is chosen');
 await picker.load('/v');
 assert.equal(doc.getElementById('t-grades-summary').textContent,'문서 위험 등급 · 이 폴더 2등급 (기본)');
 const selects=picker.box.find('select');assert.equal(selects.length,3,'this folder + two subfolders');
 assert.deepEqual(selects[0].find('option').map(o=>o.value),['','1','2','3']);assert.match(selects[0].find('option')[0].textContent,/따로 정하지 않음 \(지금 2등급\)/);
 assert.match(picker.box.textContent,/등급: 1 처럼 적으면 그 노트만/);
 selects[1].value='1';await selects[1].onchange();await tick();
 assert.deepEqual(calls.filter(c=>c[0]==='grades/folders-save'),[['grades/folders-save',{path:'/v/상담',grade:1}]]);assert.equal(changed,1);
 assert.equal(picker.box.find('select')[1].value,'1','reloaded after saving');
 selects[0].value='';await picker.box.find('select')[0].onchange();await tick();
 assert.deepEqual(calls.at(-2),['grades/folders-save',{path:'/v',grade:null}],'"따로 정하지 않음" clears the setting');
 // A failed save says so and changes nothing else.
 const failing=G.picker(makeDoc(),{id:'f',api:async a=>{if(a==='grades/folders')return view('/w');throw Object.assign(Error('x'),{code:'GRADES_VALUE_INVALID'});},readable:e=>'읽은 '+e.code});
 await failing.load('/w');await failing.box.find('select')[0].onchange();await tick();assert.match(failing.box.textContent,/읽은 GRADES_VALUE_INVALID/);
});

// 구조 정리: the synthetic structure tab from structure_steps_ui.cjs, with the shared grade tools present.
await ok('구조 정리: grade badges per candidate, one fold for excluded links and broken existing links, picker in card ①',async()=>{
 const src=fs.readFileSync(__dirname+'/note_mask_ui.cjs','utf8').replace("for(const id of ['of-local-links-options',","for(const id of ['of-links-options','of-local-links-options',").replace('window:{OmniForgeWorkspaceTools:w}','window:{OmniForgeWorkspaceTools:w,OmniForgeGrades:globalThis.__grades}');
 globalThis.__grades=G;const make=new Function('require','__dirname',src.slice(0,src.indexOf('(async()=>'))+';return env;')(require,__dirname);
 const candidates=[{id:'a',path:'수업/개요.md',target:'수업/개요.md',links:['수업/활동'],reason:'same_folder_heading',evidence:['단원'],selectable:true,grade:2,target_grade:3},
  {id:'b',path:'수업/활동.md',target:'수업/활동.md',links:['수업/평가'],reason:'same_folder_heading',evidence:['단원'],selectable:true,grade:3,target_grade:3}];
 const plan={preview_id:'scan',fingerprint:'f',candidate_count:2,reason_counts:{same_folder_heading:2},candidates,full_folder_copy:true,coverage:{total_documents:5,analyzed_documents:5},
  grades_checked:true,grade_counts:{1:1,2:2,3:2},grade_excluded_count:2,grade_excluded:[{source:'수업/평가.md',target:'수업/상담.md',source_grade:3,target_grade:2,reason:'LOWER_GRADE_TARGET'},{source:'수업/상담.md',target:'학생/원본.md',source_grade:2,target_grade:1,reason:'TARGET_GRADE_1'}],
  grade_violation_count:1,grade_violations:[{document:'수업/평가.md',target:'수업/상담.md',source_grade:3,target_grade:2,reason:'LOWER_GRADE_TARGET'}],grade_warnings:[{path:'수업/이상.md',warning:'GRADE_VALUE_INVALID'}]};
 const e=make(),calls=[];e.setTab('links');e.context.setTimeout=setTimeout;
 e.context.window.OmniForgeWorkspaceTools.api=async(action,payload)=>{calls.push({action,payload});
  if(action==='grades/folders')return {path:payload.path,grade:3,effective:3,source:'folder',subfolders:[],subfolder_count:0,deeper_count:0};
  if(action==='notes/structure-start')return{scan_job_id:'scan',state:'completed',phase:'ready',checked_documents:5,total_documents:5,worker_active:false,options:{root:'/synthetic'},result:plan};
  if(action==='notes/recovery-list')return{records:[]};throw Error(action);};
 const g=e.get;assert.ok(g('of-links-grades'),'grade picker is in card ①');
 // The folder field already holds /synthetic when the tab installs: its grades are asked for once.
 assert.equal(e.calls.filter(c=>c.action==='grades/folders'&&c.payload.path==='/synthetic').length,1,'the chosen folder\'s grades are read');
 e.context.localState.sync();assert.equal(e.calls.filter(c=>c.action==='grades/folders').length,1,'a redraw does not ask again');
 await g('of-link-plan-preview').click();await tick();await tick();
 const list=g('of-link-plan-candidates').text();
 assert.match(list,/2등급\n → \n3등급/,'each candidate shows its grade → the target grade');
 const fold=g('of-link-plan-grade-excluded');assert.ok(fold,'one fold for the grade rules');
 assert.match(fold.text(),/등급 규칙으로 제외 2개 · 규칙에 어긋나는 기존 링크 1개/);
 assert.match(fold.text(),/1등급 1개/);assert.match(fold.text(),/수업\/상담 \(2등급\) → 학생\/원본 \(1등급\) · 1등급 노트로 가는 링크/);
 assert.match(fold.text(),/그대로 두었어요/,'existing links are only reported');assert.match(fold.text(),/수업\/이상 · 머리말 등급 값을 읽지 못해 2등급 이상으로 봤어요/);
 assert.match(read('note_operations.js'),/onChange:\(\)=>\{if\(local\.state\.plan\|\|local\.state\.review\)local\.invalidate\('등급을 바꿨어요/,'a grade change drops candidates found under the old grades');
});
await ok('구조 정리: a scan from before grades says it must be found again, and the server codes have wording',()=>{
 const src=read('note_operations.js');assert.match(src,/grades_checked===false/);assert.match(src,/GRADES_CHANGED:'폴더 등급이 바뀌었어요/);assert.match(src,/GRADES_RESCAN_REQUIRED:/);
});
await ok('wiring: the grade tools load before the structure tab; badges use the shared tokens',()=>{
 const html=read('workspace.html');assert.ok(html.indexOf('/step_common.js')<html.indexOf('/note_operations.js'));assert.ok(!html.includes('ai_document'),'no AI tab script');
 const css=read('ui_product.css');assert.match(css,/\.of-grade-badge\[data-grade="1"\]\{border-color:var\(--of-bad\)/);assert.doesNotMatch(css.slice(css.indexOf('Document risk grades')),/#[0-9a-f]{3,6}\b/i,'no new colour values');
});
console.log(JSON.stringify({passed:checks.length,checks,scope:'step_common.js grade tools with a tiny DOM; note_operations.js structure tab with the synthetic DOM'},null,1));
})().catch(e=>{console.error(e);process.exit(1);});
