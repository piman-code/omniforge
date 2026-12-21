// E-mail, birth date and exact phrase controls: actual rule builder and step
// settings with synthetic controls. Native rendering is separate.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const base=process.argv[2]||path.resolve(__dirname,'../src/omniforge/web_static');
const code=fs.readFileSync(path.join(base,'workspace.js'),'utf8'),html=fs.readFileSync(path.join(base,'workspace.html'),'utf8');
const pick=name=>code.match(new RegExp('  function '+name+'\\([^)]*\\)\\{[^\\n]+\\}'))[0];
for(const kind of ['email','birth_date','phrase'])assert.match(html,new RegExp('name="of-mask" value="'+kind+'"'));
assert.match(html,/id="of-phrase-edit"/);assert.match(html,/<textarea id="of-mask-phrases" hidden><\/textarea>/);
assert.match(html,/일반 날짜는 제외/);
for(const label of ["email:'이메일'","birth_date:'생년월일'","phrase:'특정 문구'","phrase:'특정문구'","MASK_PHRASE_REQUIRED:"])assert.ok(code.includes(label),label);
assert.match(code,/\$\('of-phrase-edit'\)\.onclick=/);
const el=(v='')=>({value:v,checked:false,hidden:false});
const fields={'of-mask-literal':el(),'of-mask-phrases':el('비밀 계획\n가, 나 모임\n비밀 계획\n  '),'of-school-names':el(),'of-mask-all':el(),'of-mask-style':el('type'),'of-name-style':el('middle'),'of-name-variants':el(),'of-protect':el()};
let selected=['email','birth_date','phrase'];
const inputs=['name','email','birth_date','phrase'].map(value=>({value,checked:false}));
for(const id of ['of-find','of-replace','of-whitespace','of-md-protect'])fields[id]=el();
// 4단위: ② keeps the typed rules (state.rules/mode) beside the mask fields; the sliced functions read and write both.
const context={root:{querySelectorAll:q=>q.includes(':checked')?selected.map(value=>({value})):inputs},$:id=>fields[id],batches:{mask:{names:[]}},state:{mode:'replace',editMode:'replace',rules:[],bundleId:'',draftDirty:false},renderRules(){},structuredClone};
vm.createContext(context);for(const name of ['maskRules','adoptJobRules','stepSettings','applySettings'])vm.runInContext(pick(name),context);
let rules=JSON.parse(JSON.stringify(context.maskRules()));
assert.deepEqual(rules.map(r=>[r.pattern_kind,r.mask_style]),[['email','type'],['birth_date','type'],['phrase','type']]);
assert.deepEqual(rules[2].names,['비밀 계획','가, 나 모임']);assert.equal(rules.length,3);
fields['of-mask-all'].checked=true;fields['of-mask-style'].value='marker';
assert.deepEqual(JSON.parse(JSON.stringify(context.maskRules())).map(r=>r.mask_style),['marker','marker','marker']);
fields['of-mask-phrases'].value=' \n ';assert.throws(()=>context.maskRules(),/MASK_PHRASE_REQUIRED/);
// A loaded job restores its phrases and checked types.
context.adoptJobRules('mask',{},{rules,protect_syntax:true});
assert.equal(fields['of-mask-phrases'].value,'비밀 계획\n가, 나 모임');
assert.deepEqual(inputs.filter(i=>i.checked).map(i=>i.value),['email','birth_date','phrase']);
// Step settings carry the phrases; an earlier record without them clears the box.
const saved=JSON.parse(JSON.stringify(context.stepSettings('mask')));assert.equal(saved.phrases,'비밀 계획\n가, 나 모임');
fields['of-mask-phrases'].value='다른 문구';context.applySettings('mask',saved);assert.equal(fields['of-mask-phrases'].value,'비밀 계획\n가, 나 모임');
const {phrases,...old}=saved;context.applySettings('mask',old);assert.equal(fields['of-mask-phrases'].value,'');
console.log('E-mail/birth date/phrase controls: all checks passed; synthetic controls, no native claim.');
