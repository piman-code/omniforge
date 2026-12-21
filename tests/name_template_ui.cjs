/* The name-list template button saves through the server and says where the file is; every refusal of an
 * uploaded list has plain wording. Real lines of workspace.js run with small stand-ins. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const source=fs.readFileSync(path.resolve(__dirname,'../src/omniforge/web_static/workspace.js'),'utf8');
const line=prefix=>{const found=source.split('\n').find(s=>s.trim().startsWith(prefix));assert.ok(found,prefix);return found;};
(async()=>{
 const calls=[];let answer=async()=>({path:'/Users/x/Downloads/OmniForge/OmniForge_이름명단_양식.xlsx',shown_in_finder:true});
 const ctx={md:(operation,body)=>{calls.push([operation,body]);return answer();},node:(tag,text)=>({tag,textContent:text||'',type:'',onclick:null}),Object,String,Error};
 vm.createContext(ctx);
 vm.runInContext([line('const errorMessages='),...source.split('\n').filter(s=>s.trim().startsWith('Object.assign(errorMessages,')),line('function readable(error)'),line('async function saveTemplate'),line('function templateLink'),'globalThis.saveTemplate=saveTemplate;globalThis.templateLink=templateLink;globalThis.readable=readable;globalThis.messages=errorMessages;'].join('\n'),ctx);
 const status={textContent:''},button=ctx.templateLink(status);
 assert.equal(button.tag,'button');assert.equal(button.type,'button');assert.equal(button.href,undefined,'no browser download: the app saved those under a random name without a word');
 await button.onclick();
 assert.deepEqual(calls,[['names-template-save',undefined]]);
 assert.match(status.textContent,/다운로드 › OmniForge 폴더에 저장했어요: \/Users\/x\/Downloads\/OmniForge\/OmniForge_이름명단_양식\.xlsx/);assert.match(status.textContent,/Finder/);
 answer=async()=>({path:'/p/a.xlsx',shown_in_finder:false});await ctx.saveTemplate(status);assert.match(status.textContent,/\/p\/a\.xlsx$/);
 answer=async()=>{throw Error('NAME_TEMPLATE_SAVE_FAILED');};await ctx.saveTemplate(status);assert.match(status.textContent,/저장하지 못했어요/);assert.doesNotMatch(status.textContent,/NAME_TEMPLATE/);
 assert.doesNotMatch(source,/name-template\.xlsx/,'the screen no longer starts the silent download');
 for(const code of ['HEADER_REQUIRED','HEADER_INVALID','EXTERNAL_CONTENT','INVALID','PACKAGE','SHEET_MISSING','CELL_INVALID','XML_UNSAFE','NAME_INVALID','NAME_LIMIT','NAMES_EMPTY','FORMULA_IN_NAME','SIZE','TEMPLATE_SAVE']){
  const text=ctx.readable(Error('MD_BATCH_XLSX_'+code));assert.doesNotMatch(text,/MD_BATCH_/,code);assert.match(text,/[가-힣]/,code);}
 assert.match(ctx.messages.MD_BATCH_XLSX_HEADER_REQUIRED,/성명/);
 console.log(JSON.stringify({passed:4,scope:'real workspace.js lines with stand-ins for the server and the page'}));
})().catch(e=>{console.error(e);process.exit(1);});
