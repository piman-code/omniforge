// Privacy defaults and the account kind: no automatic kind is checked by default
// (2026-11-18), a restart never brings the boxes back checked, and 계좌번호 is wired through the
// rule builder and labels. Synthetic controls; native rendering is separate.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const base=process.argv[2]||path.resolve(__dirname,'../src/omniforge/web_static');
const code=fs.readFileSync(path.join(base,'workspace.js'),'utf8'),html=fs.readFileSync(path.join(base,'workspace.html'),'utf8'),ops=fs.readFileSync(path.join(base,'note_operations.js'),'utf8');
const box=v=>html.match(new RegExp('<input type="checkbox" name="of-mask" value="'+v+'"[^>]*>'))[0];
assert.doesNotMatch(box('name'),/checked/,'name detection is off by default');
assert.doesNotMatch(box('literal'),/checked/,'typed names are off by default');
assert.deepEqual([...html.matchAll(/name="of-mask" value="([a-z_]+)"[^>]* checked/g)].map(m=>m[1]),[],'no kind is checked by default');
assert.equal(html.split('name="of-mask"').length-1,17);assert.match(html,/id="of-protect" checked/,'protection is on by default');
assert.equal(html.split('토큰·API 키는').length-1,0,'the token sentence lives in one place (workspace.js)');assert.equal(code.split('토큰·API 키는 보호와 관계없이').length-1,1);
assert.ok(code.includes("($('of-protect').checked?'보호 구간은 적용에서 제외합니다.':'보호 끔 · 머리말과 링크도 변경합니다.')+(on('secret')?"),'the protection-off warning shows with tokens checked too');
assert.match(html,/value="card">카드번호<\/label><label class="of-check"><input type="checkbox" name="of-mask" value="account">계좌번호<\/label>/);
assert.match(html,/계좌번호는 '계좌·통장·은행 이름' 표시/);
assert.ok(!ops.includes("chips.append(input.closest('label'))")&&!ops.includes("advanced('of-mask-advanced')"),'② shows every kind in one group, nothing folded');
for(const [src,label,n] of [[code,"account:'계좌번호'",2],[ops,"account:'계좌번호'",2]])assert.equal(src.split(label).length-1,n,label);
const pick=name=>code.match(new RegExp('  function '+name+'\\([^)]*\\)\\{[^\\n]+\\}'))[0];
const el=(v='')=>({value:v,checked:false,hidden:false});
const fields={'of-mask-literal':el('김가상'),'of-mask-phrases':el(),'of-school-names':el(),'of-mask-all':el(),'of-mask-style':el('type'),'of-name-style':el('middle'),'of-name-variants':el(),'of-protect':el()};
let selected=['literal','account'];
const inputs=['name','literal','account'].map(value=>({value,checked:value==='name'}));
for(const id of ['of-find','of-replace','of-whitespace','of-md-protect'])fields[id]=el();
// 4단위: ② keeps the typed rules (state.rules/mode) beside the mask fields; the sliced functions read and write both.
const context={root:{querySelectorAll:q=>q.includes(':checked')?selected.map(value=>({value})):inputs},$:id=>fields[id],batches:{mask:{names:[]}},state:{mode:'replace',editMode:'replace',rules:[],bundleId:'',draftDirty:false},renderRules(){},structuredClone};
vm.createContext(context);for(const name of ['maskRules','adoptJobRules','stepSettings','applySettings'])vm.runInContext(pick(name),context);
const rules=JSON.parse(JSON.stringify(context.maskRules()));
assert.deepEqual(rules.map(r=>[r.pattern_kind,r.mask_style,r.needle]),[['literal','middle','김가상'],['account','type','']]);
// A checked typed-name box with no names asks for them instead of guessing.
fields['of-mask-literal'].value='';assert.throws(()=>context.maskRules(),/MASK_LITERAL_REQUIRED/);
// A record applied for a preview still on screen keeps its kinds; at startup (fresh) no box comes back checked and protection is on.
const saved={...JSON.parse(JSON.stringify(context.stepSettings('mask'))),types:['name','phone']};
context.applySettings('mask',saved);assert.deepEqual(inputs.filter(i=>i.checked).map(i=>i.value),['name']);
fields['of-mask-all'].checked=true;context.applySettings('mask',{...saved,literal:'김가상',maskAll:true,maskStyle:'marker',protect:false},true);
assert.deepEqual(inputs.filter(i=>i.checked),[],'startup: nothing checked');assert.equal(fields['of-protect'].checked,true);assert.equal(fields['of-mask-all'].checked,false);assert.equal(fields['of-mask-style'].value,'type');assert.equal(fields['of-mask-literal'].value,'김가상','typed names still come back');
assert.ok(code.includes('for(const s of settingsList)applySettings(tab,s,true);')&&code.includes("view.job_id===value.id&&!ACTIVE.has(value.state))applySettings(tab,view.settings);"),'only the no-preview startup path clears the boxes');
context.adoptJobRules('mask',{},{rules:[{mode:'mask',pattern_kind:'account',mask_style:'type'}],protect_syntax:true});
assert.deepEqual(inputs.filter(i=>i.checked).map(i=>i.value),['account']);
console.log('Privacy defaults/account controls: all checks passed; synthetic controls, no native claim.');
