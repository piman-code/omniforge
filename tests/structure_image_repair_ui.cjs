/* Structure tab: broken image link fixes are a candidate kind of their own, chosen by default, and the review lists
 * each fixed destination old → new next to the links that are appended. Real note_operations.js in the synthetic
 * DOM of note_mask_ui.cjs; no server, files or network. */
const fs=require('node:fs'),assert=require('node:assert/strict');
const source=fs.readFileSync(__dirname+'/note_mask_ui.cjs','utf8');
const make=new Function('require','__dirname',source.slice(0,source.indexOf('(async()=>'))+';return env;')(require,__dirname);
(async()=>{
 const e=make(),g=e.get,p='of-link-plan-';e.setTab('links');
 const repair={id:'fix',path:'활동/수업.md',target:'활동/수업.md',reason:'image_link_repair',links:[],addition:'',evidence:['옛폴더/수업.parser.assets/image1.png → 수업.parser.assets/image1.png'],repairs:[{from:'옛폴더/수업.parser.assets/image1.png',to:'수업.parser.assets/image1.png',count:2}],repair_count:2,selectable:true,body_changed:true,before:'# 수업\n'};
 const link={id:'add',path:'활동/다른.md',target:'활동/다른.md',reason:'existing_link',links:['활동/수업'],addition:'\n\n- [[활동/수업]]\n',selectable:true,body_changed:true,before:'# 다른\n'};
 const calls=[];
 e.context.window.OmniForgeWorkspaceTools.api=async(action,payload)=>{calls.push({action,payload});
  if(action==='notes/structure-start')return{preview_id:'s1',fingerprint:'f1',candidates:[link,repair],candidate_count:2,reason_counts:{existing_link:1,image_link_repair:1},excluded_assets:[]};
  if(action==='notes/review')return{selection_fingerprint:'r1',candidates:[link,repair],selected_candidate_count:2,excluded_assets:[]};
  throw Error(action);};
 await g(p+'preview').click();
 const list=g(p+'candidates').text();
 assert.match(list,/끊긴 그림 링크 고치기/);assert.match(list,/옛폴더\/수업\.parser\.assets\/image1\.png → 수업\.parser\.assets\/image1\.png/);
 await g(p+'review').click();
 const asked=calls.filter(x=>x.action==='notes/review').at(-1).payload;
 assert.ok(!(asked.excluded_reasons||[]).includes('image_link_repair'),'chosen by default');assert.ok((asked.excluded_reasons||[]).length===0||asked.selected_ids?.[0]==='*');
 const diff=g(p+'diff').text();
 assert.match(diff,/노트 2개에 링크 1개를 추가하고 끊긴 그림 링크 2개를 고칩니다\./);
 assert.match(diff,/옛폴더\/수업\.parser\.assets\/image1\.png/);assert.match(diff,/→ 수업\.parser\.assets\/image1\.png \(2곳\)/);
 assert.match(diff,/끊긴 그림 링크 2개의 주소만 고침 · 나머지 원문은 그대로 둡니다/);
 assert.match(diff,/문서 끝에 추가될 줄 1개 · 나머지 원문은 그대로 둡니다/);
 console.log(JSON.stringify({passed:5,checks:['repair candidates listed with their label','fixes are chosen by default','old → new shown in the list','review sentence counts added links and fixed image links','review lists each fixed destination and keeps the added lines'],scope:'actual product JS in synthetic DOM; native separate'}));
})().catch(e=>{console.error(e);process.exit(1)});
