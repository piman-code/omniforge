/* ② 개인정보 가리기 with two rule groups (4단위, 2026-11-03): the automatic mask rules and the teacher's own
 * find/replace/delete rules (the former MD 일괄 정리 tab) in one options pane, one preview and one apply. The served
 * HTML, the rule builder, the settings record in its three shapes, job adoption and the routes/alias of key md.
 * Actual product functions in a small synthetic context; layout and clicks run in the browser fixtures. */
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const base=path.resolve(process.argv[2]||path.join(__dirname,'../src/omniforge/web_static'));
const read=name=>fs.readFileSync(path.join(base,name),'utf8');
const html=read('workspace.html'),ws=read('workspace.js'),ops=read('note_operations.js');
const checks=[];const ok=(name,fn)=>{fn();checks.push(name);};const plain=v=>JSON.parse(JSON.stringify(v)); // vm objects compare by value
const line=prefix=>{const result=ws.split('\n').find(s=>s.trim().startsWith(prefix));assert.ok(result,prefix);return result;};

ok('html: ② holds two labelled groups; the typed inputs moved into the second; 찾기만 and the whitespace box fold into its 고급; no MD tab',()=>{
 const pane=html.slice(html.indexOf('<div id="of-mask-options" hidden>'),html.indexOf('<div class="of-side-bottom">'));
 const auto=pane.indexOf('<fieldset class="of-rule-group" id="of-mask-auto"><legend>자동으로 찾아 가리기</legend>'),custom=pane.indexOf('<fieldset class="of-rule-group" id="of-mask-custom"><legend>내가 정한 문구</legend>');
 assert.ok(auto>=0&&custom>auto,'automatic group first, typed group after it');
 const autoPart=pane.slice(auto,custom),customPart=pane.slice(custom);
 for(const id of ['input[name=of-mask]','of-school-names','of-name-style','of-mask-all','of-protect','of-mask-literal','of-mask-phrases'])assert.ok(autoPart.includes(id.startsWith('input')?'name="of-mask"':'id="'+id+'"'),id+' in the automatic group');
 for(const id of ['of-md-operation','of-find','of-replace-field','of-replace','of-rule-add','of-rule-toggle','of-custom-advanced','of-find-only','of-whitespace','of-guard-info','of-rule-count'])assert.ok(customPart.includes('id="'+id+'"'),id+' in the typed group');
 const advanced=customPart.slice(customPart.indexOf('<details class="field" id="of-custom-advanced">'),customPart.indexOf('</details>',customPart.indexOf('id="of-custom-advanced"')));
 assert.ok(advanced.includes('id="of-find-only"')&&advanced.includes('id="of-whitespace"'),'찾기만 and 공백·줄바꿈 차이 무시 are the folded 고급 (Q5)');
 assert.ok(customPart.includes('<option value="find" hidden>찾기만</option>'),'the select offers 바꾸기·내용 삭제; find stays a hidden value for the box');
 const md=html.slice(html.indexOf('<div id="of-md-options" hidden>'),html.indexOf('<div id="of-mask-options" hidden>'));
 assert.ok(md.includes('id="of-md-protect"')&&!md.includes('id="of-find"'),'the old MD pane keeps only its protect box');
 assert.ok(!html.includes('of-tab-md')&&!html.includes('>MD 일괄 정리<'),'no MD tab button');
 assert.equal((html.match(/id="of-find"/g)||[]).length,1);assert.equal((html.match(/id="of-whitespace"/g)||[]).length,1);
});
ok('routes and keys: /md-batch and /cleanup both open ②; selecting the old key md opens ②; both records and both recent lists stay readable',()=>{
 assert.ok(ws.includes("initialPath==='/md-batch'||initialPath==='/cleanup'?'mask':'vault'"));assert.ok(ws.includes("if(tab==='md')tab='mask';"));
 assert.ok(ws.includes("for(const key of ['md','mask']){try{const v=(await md('view-load',{tab:key})).view;"),'both older records are read at start');
 assert.ok(ws.includes("for(const tab of ['mask']){let record,key;"),'new records go to the one key mask');
 assert.ok(ws.includes("batches.mask.input=recalled('mask-input')||recalled('md-input');"));
 const recent=read('recent_folders.js');assert.ok(recent.includes("const SOURCES = tab => tab === 'mask' ? ['mask', 'md'] : [tab];"),'② reads both recent lists');
 const py=fs.readFileSync(path.join(base,'../markdown_batch.py'),'utf8');assert.ok(py.includes("if tab not in ('md','mask') or not isinstance(live,bool)"),'the server keeps both record keys');
 assert.ok(ops.includes("$('of-tab-mask').click();")&&!ops.includes("$('of-tab-md').click()"),'되돌리기 기록 opens ②');
});

// ---- the rule builder: automatic rules first, typed rules after them ----
function builder(opts={}){
 const el=(v='')=>({value:v,checked:false,hidden:false});
 const fields={'of-mask-literal':el(opts.literal||''),'of-mask-phrases':el(),'of-school-names':el(),'of-mask-all':el(),'of-mask-style':el('type'),'of-name-style':el('middle'),'of-name-variants':el(),'of-protect':el(),'of-find':el(opts.find||''),'of-replace':el(opts.replace||''),'of-whitespace':el(),'of-md-protect':el()};
 const selected=opts.types||['literal'];
 const ctx={root:{querySelectorAll:q=>q.includes(':checked')?selected.map(value=>({value})):['literal','name','phone'].map(value=>({value,checked:selected.includes(value)}))},$:id=>fields[id],batches:{mask:{names:[]}},state:{mode:opts.mode||'replace',rules:opts.rules||[],bundleId:''},structuredClone,JSON,Set,Error};
 vm.createContext(ctx);for(const name of ['maskRules(options={})','effectiveRules()','draftRule()','mergedRules()'])vm.runInContext(line('function '+name),ctx);
 return ctx;
}
ok('mergedRules: a typed rule alone runs even with the default-checked 직접 입력한 이름 box empty; alone that box still asks for names',()=>{
 const typed=builder({find:'1학기',replace:'2학기'});
 assert.deepEqual(JSON.parse(JSON.stringify(typed.mergedRules())),[{operation:'replace',query:'1학기',replacement:'2학기',ignore_whitespace:false}]);
 assert.throws(()=>builder({}).mergedRules(),/MASK_LITERAL_REQUIRED/,'literal checked, nothing typed anywhere');
 assert.throws(()=>builder({types:[]}).mergedRules(),/MASK_RULES_REQUIRED/,'nothing chosen at all');
});
ok('mergedRules: automatic rules come first, then the typed ones; the 20-rule limit counts both',()=>{
 const both=builder({types:['phone','literal'],literal:'김가상',find:'1학기',replace:'2학기'});
 const rules=JSON.parse(JSON.stringify(both.mergedRules()));
 assert.deepEqual(rules.map(r=>[r.mode||'',r.pattern_kind||r.operation]),[['mask','phone'],['mask','literal'],['','replace']]);
 const many=builder({types:['phone'],rules:Array.from({length:19},(_,i)=>({operation:'replace',query:'q'+i,replacement:'',ignore_whitespace:false})),find:'더'});
 assert.throws(()=>many.mergedRules(),/MD_BATCH_RULE_LIMIT/);
});
ok('mergedRules: 찾기만 never goes with automatic masking; alone it turns the typed rules into find rules',()=>{
 assert.throws(()=>builder({types:['phone'],mode:'find',find:'1학기'}).mergedRules(),/MASK_FIND_ONLY_CONFLICT/);
 const alone=builder({types:[],mode:'find',find:'1학기',replace:'2학기'});
 assert.deepEqual(JSON.parse(JSON.stringify(alone.mergedRules())),[{operation:'find',query:'1학기',replacement:'',ignore_whitespace:false}]);
 const messages=line('const errorMessages=');for(const code of ['MASK_FIND_ONLY_CONFLICT','MASK_RULES_REQUIRED'])assert.ok(messages.includes(code+":'"),code+' has a plain message');
});

// ---- the settings record and job adoption ----
function screen(){
 const el=(v='')=>({value:v,checked:false,hidden:false});
 const ids={'of-find':el(),'of-replace':el(),'of-whitespace':el(),'of-protect':el(),'of-md-protect':el(),'of-mask-literal':el(),'of-mask-phrases':el(),'of-school-names':el(),'of-mask-all':el(),'of-mask-style':el('type'),'of-name-style':el('middle'),'of-name-variants':el()};
 const boxes=['name','phone','literal'].map(value=>({value,checked:false}));const calls=[];
 const ctx={state:{mode:'replace',editMode:'replace',rules:[],bundleId:'',draftDirty:false},batches:{md:{},mask:{names:[]}},$:id=>ids[id],root:{querySelectorAll:q=>q.includes(':checked')?boxes.filter(b=>b.checked):boxes},structuredClone,renderRules:()=>calls.push('renderRules'),JSON,Set,Error};
 vm.createContext(ctx);for(const name of ['stepSettings(tab)','applySettings(tab,value,fresh)','adoptJobRules(tab,b,value)'])vm.runInContext(line('function '+name),ctx);
 return Object.assign(ctx,{ids,boxes,calls});
}
const TERM={operation:'replace',query:'1학기',replacement:'2학기',ignore_whitespace:false},PHONE={mode:'mask',operation:'mask',pattern_kind:'phone',needle:'',query:'',mask_style:'type',ignore_whitespace:false,replacement:''};
ok('stepSettings(mask) is the merged record: the mask fields plus mode·rules·bundleId·find·replace·whitespace, one protect box',()=>{
 const c=screen();c.boxes[1].checked=true;c.ids['of-find'].value='쓰다 만';c.state.rules=[TERM];c.state.mode='delete';c.ids['of-protect'].checked=true;
 const s=JSON.parse(JSON.stringify(c.stepSettings('mask')));
 assert.deepEqual(Object.keys(s).sort(),['bundleId','find','literal','maskAll','maskStyle','mode','nameStyle','names','phrases','protect','replace','rules','schools','types','variants','whitespace']);
 assert.deepEqual([s.types,s.rules,s.mode,s.find,s.protect],[['phone'],[TERM],'delete','쓰다 만',true]);
 assert.deepEqual(Object.keys(c.stepSettings('md')).sort(),['bundleId','find','mode','protect','replace','rules','whitespace'],'the old MD shape is unchanged');
});
ok('applySettings(mask) reads all three shapes: an MD-tab record fills the typed group, a privacy record the mask group, the merged one both',()=>{
 const md={mode:'delete',rules:[TERM],bundleId:'b'.repeat(32),find:'쓰다 만',replace:'',whitespace:true,protect:false};
 const mask={types:['name'],literal:'김가상',phrases:'',schools:'가온고',nameStyle:'first',maskStyle:'type',maskAll:false,protect:true,names:['이가상']};
 let c=screen();c.ids['of-protect'].checked=true;c.applySettings('mask',md);
 assert.deepEqual(plain([c.state.mode,c.state.rules,c.ids['of-find'].value,c.ids['of-whitespace'].checked,c.ids['of-protect'].checked]),['delete',[TERM],'쓰다 만',true,true],'an MD-tab record leaves ②\'s protect box alone');
 assert.deepEqual(c.boxes.filter(b=>b.checked),[],'mask boxes untouched by an MD-tab record');
 c=screen();c.state.rules=[TERM];c.applySettings('mask',mask);
 assert.deepEqual([c.boxes.filter(b=>b.checked).map(b=>b.value),c.ids['of-mask-literal'].value,c.ids['of-name-style'].value,[...c.batches.mask.names],c.ids['of-protect'].checked],[['name'],'김가상','first',['이가상'],true]);
 assert.deepEqual(plain(c.state.rules),[TERM],'typed rules untouched by a privacy record');
 c=screen();c.applySettings('mask',{...mask,...md,protect:true});
 assert.deepEqual(plain([c.boxes.filter(b=>b.checked).map(b=>b.value),c.state.rules,c.state.mode,c.ids['of-protect'].checked]),[['name'],[TERM],'delete',true]);
 const old=screen();old.applySettings('md',md);assert.equal(old.ids['of-md-protect'].checked,false);assert.equal(old.ids['of-protect'].checked,false,'an md pane record leaves ② protect alone');
});
ok('adoptJobRules(mask) splits a job into its two groups; a mask-only job empties the typed list; a typed-only job clears the boxes',()=>{
 let c=screen();c.state.rules=[{operation:'find',query:'옛',replacement:'',ignore_whitespace:false}];c.boxes[0].checked=true;
 c.adoptJobRules('mask',c.batches.mask,{rules:[PHONE,TERM],protect_syntax:true});
 assert.deepEqual(plain([c.boxes.filter(b=>b.checked).map(b=>b.value),c.state.rules,c.state.mode,c.ids['of-protect'].checked]),[['phone'],[TERM],'replace',true]);
 c=screen();c.state.rules=[TERM];c.adoptJobRules('mask',c.batches.mask,{rules:[PHONE],protect_syntax:false});
 assert.deepEqual(plain([c.boxes.filter(b=>b.checked).map(b=>b.value),c.state.rules,c.ids['of-protect'].checked]),[['phone'],[],false]);
 c=screen();c.state.mode='find';c.boxes[1].checked=true;c.adoptJobRules('mask',c.batches.mask,{rules:[TERM],protect_syntax:true});
 assert.deepEqual(plain([c.boxes.filter(b=>b.checked),c.state.rules,c.state.mode]),[[],[TERM],'replace']);
 c=screen();c.state.mode='find';c.state.editMode='delete';c.adoptJobRules('mask',c.batches.mask,{rules:[PHONE],protect_syntax:true});assert.equal(c.state.mode,'delete','a mask-only job leaves 찾기만');
});
ok('step cards: the typed group sits under the automatic one on card 2 with 바꾸기·지우기 only; 찾기만 is read from the job rules',()=>{
 assert.ok(ops.includes("basic.push(n('h3','자동으로 찾아 가리기 · 무엇을 가릴까요?','of-step-heading'),...(auto!==options?[auto]:[]),shape);"));
 assert.ok(ops.includes("basic.push(n('h3','내가 정한 문구 · 무엇을 바꿀까요?','of-step-heading'),modeSegments(custom,false),topChild(custom,$('of-find')),$('of-replace-field'));"));
 assert.ok(ops.includes("if(b.dataset.mode==='find'&&!withFind)b.hidden=true;"));
 assert.ok(ops.includes("const find=(tab==='md'||tab==='mask')&&$('of-md-operation')?.value==='find'&&!(snap.rules||[]).some(r=>r?.mode==='mask'||r?.operation==='mask')"));
 assert.ok(ws.includes("rules:b.rules||[],locked:locked(b)};}"),'batchSnapshot carries the job rules for that');
 assert.ok(read('step_common.js').includes("if ((tab === 'md' || tab === 'mask') && rules && options.clearRules !== false)"),'tab reset offers to clear the typed rules in ② too');
 assert.ok(read('ux_flow.js').includes("tab === 'mask' ? ['md', 'mask', 'mixed'].includes(kind)"),'② lists typed, mask and mixed rule sets');
});
ok('① wording: the vault name mask says it is for file names and front matter, body privacy goes to ②',()=>{
 const vault=read('vault_sync.js');assert.ok(vault.includes("'파일명·머리말에 쓸 이름만 가립니다. 목록의 이름은 새 노트·첨부 파일 이름과 머리말에서 ‘이○서’처럼 가리고, 본문 체크를 켜면 그 이름을 노트 안 글에서도 가립니다. 전화번호·주민번호 같은 본문 개인정보는 ② 개인정보 가리기에서 가립니다. 기존 노트는 바꾸지 않습니다.'"));
});
console.log(JSON.stringify({passed:checks.length,checks,scope:'served HTML and actual workspace.js functions in a synthetic context; browser runs in md_restart_holds_ui.cjs, recent_folders_ui.cjs and the render fixtures'},null,1));
