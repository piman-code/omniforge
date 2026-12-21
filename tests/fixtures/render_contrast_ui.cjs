/* Text contrast across all five tabs: runs the step-card render fixtures with OMNIFORGE_CONTRAST=1 and tabulates
 * every text below its WCAG threshold by tab, state, theme and width (see contrast_audit.cjs for the rules).
 * Usage: NODE_PATH=<playwright modules> OMNIFORGE_FIXTURE_CHROMIUM=<chrome> node render_contrast_ui.cjs <evidence-dir> [web_static-root]
 * Writes CONTRAST-UI.json and CONTRAST-UI.md; exits 1 when anything is below threshold. */
const fs=require('node:fs'),path=require('node:path'),{spawnSync}=require('node:child_process');
const evidence=path.resolve(process.argv[2]||'.local-runs/contrast-ui/run-001');
const root=path.resolve(process.argv[3]||path.join(__dirname,'../../src/omniforge/web_static'));
const runs=[['render_flow_cards_ui.cjs','FLOW-CARDS-UI.json'],['render_step_cards_ui.cjs','STEP-CARDS-UI.json'],['render_structure_apply_ui.cjs','STRUCTURE-APPLY-UI.json']];
const tabOf=name=>/^convert/.test(name)?'문서 변환':/^ai/.test(name)?'AI 문서 도우미':/^md/.test(name)?'MD 일괄 정리':/^mask/.test(name)?'개인정보 가리기':'노트끼리 잇기';
fs.mkdirSync(evidence,{recursive:true});
const rows=[],errors=[];
for(const [script,json] of runs){
 const out=path.join(evidence,script.replace(/^render_|\.cjs$/g,''));
 const proc=spawnSync(process.execPath,[path.join(__dirname,script),out,root],{env:{...process.env,OMNIFORGE_CONTRAST:'1'},encoding:'utf8'});
 if(proc.status)errors.push(script+' exit '+proc.status+': '+(proc.stderr||proc.stdout).slice(-400));
 let report;try{report=JSON.parse(fs.readFileSync(path.join(out,json),'utf8'));}catch(e){errors.push(script+': no report');continue;}
 for(const s of report.shots){if(!s.contrast){errors.push(script+' '+s.name+': not measured');continue;}rows.push({tab:tabOf(s.name),name:s.name,theme:s.theme,width:s.width,checked:s.contrast.checked,fails:s.contrast.fails,lowest:s.contrast.lowest,file:s.file});}
}
const total=rows.reduce((n,r)=>n+r.fails.length,0);
const md=['# 글자 대비 측정','',`측정 화면 ${rows.length}개, 미달 ${total}개`,'','| 탭 | 상태 | 모드 | 폭 | 검사 | 미달 | 가장 낮은 대비 |','|---|---|---|---|---|---|---|',
 ...rows.map(r=>`| ${r.tab} | ${r.name} | ${r.theme==='dark'?'밤':'낮'} | ${r.width} | ${r.checked} | ${r.fails.length} | ${r.lowest[0]?r.lowest[0].ratio+' '+r.lowest[0].where.replace(/\|/g,'/'):''} |`),'',
 '## 미달 목록','',...rows.flatMap(r=>r.fails.map(f=>`- ${r.name} ${r.theme} ${r.width}: ${f.kind} \`${f.where}\` "${f.text}" ${f.ratio} < ${f.need} (${f.fg} on ${f.bg})`))];
fs.writeFileSync(path.join(evidence,'CONTRAST-UI.json'),JSON.stringify({root,screens:rows.length,fails:total,errors,rows},null,1));
fs.writeFileSync(path.join(evidence,'CONTRAST-UI.md'),md.join('\n')+'\n');
console.log(JSON.stringify({screens:rows.length,fails:total,errors},null,1));
if(total||errors.length||!rows.length)process.exit(1);
