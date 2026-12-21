// Actual rule builder with synthetic controls. Native rendering is separate.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const base=path.resolve(__dirname,'../src/omniforge/web_static');
const code=fs.readFileSync(path.join(base,'workspace.js'),'utf8');
const builder=code.match(/  function maskRules\(options=\{\}\)\{[^\n]+\}/)[0];
const fields={'of-mask-literal':{value:''},'of-mask-phrases':{value:''},'of-school-names':{value:'가온고등학교\n가온고\n가온고'},'of-mask-all':{checked:false},'of-mask-style':{value:'type'},'of-name-style':{value:'middle'}};
let selected=['school','document_number'];
const context={root:{querySelectorAll:()=>selected.map(value=>({value}))},$:id=>fields[id],batches:{mask:{names:[]}}};vm.createContext(context);vm.runInContext(builder,context);
let result=JSON.parse(JSON.stringify(context.maskRules()));
assert.deepEqual(result.map(r=>[r.pattern_kind,r.mask_style]),[['school','type'],['document_number','type']]);
assert.deepEqual(result[0].names,['가온고등학교','가온고']);
fields['of-mask-all'].checked=true;fields['of-mask-style'].value='marker';
assert.deepEqual(JSON.parse(JSON.stringify(context.maskRules())).map(r=>r.mask_style),['marker','marker']);
selected=['literal'];fields['of-mask-literal'].value='홍길동';fields['of-mask-all'].checked=false;
assert.equal(context.maskRules()[0].mask_style,'middle');
console.log('School/document rule builder: 4 checks passed; synthetic controls, no native claim.');
