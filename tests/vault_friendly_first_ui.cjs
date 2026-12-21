// 빌드 122 (2026-12-04) 더 친절한 첫 화면: 빈 칸 안내, [연습 폴더로 해 보기], 방금 끝난 카드의 ✓ 연출, 숫자는 카드에만.
// vault_sync_ui.cjs의 합성 DOM·API 틀을 빌려 쓴다. 서버·브라우저·파일 없음.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const source=fs.readFileSync(__dirname+'/vault_sync_ui.cjs','utf8');
const harness=new Function('require','__dirname','process',source.slice(0,source.indexOf('(async()=>'))+';return {setup,tick,opened,S,T,err,result};')(require,__dirname,process);
const {setup,tick,opened,S,T,err,result}=harness;
const base=path.resolve(process.argv[2]||path.join(__dirname,'../src/omniforge/web_static'));
const read=name=>fs.readFileSync(path.join(base,name),'utf8');
const PS='/Users/teacher/Documents/OmniForge 연습/원본',PT='/Users/teacher/Documents/OmniForge 연습/볼트';
const ready={preview:()=>({id:'pv1',state:'running',done:0,total:2}),'preview-status':b=>({id:b.preview_id,state:'ready',done:2,total:2,result:result()})};
(async()=>{
 const checks=[];
 // ---- 빈 칸 안내와 ✓ 연출
 {const t=setup({open:()=>opened(1),...ready}),g=t.g;
  const slot=id=>g(id).parentElement;
  assert.equal(slot('of-vault-source-path').dataset.empty,'true');assert.equal(slot('of-vault-target-path').dataset.empty,'true');
  assert.match(slot('of-vault-source-path').textContent,/아직 고르지 않았어요.*폴더를 여기에 끌어다 놓거나 아래 버튼으로 골라요/);
  assert.equal(g('of-vault-practice-row').hidden,false,'the practice offer shows while a field is empty');
  for(let k=1;k<=5;k++)assert.equal(g('of-vault-step-'+k).querySelector?.('.of-step-num')?.dataset?.justDone,undefined,'nothing pops on the first paint');
  t.picks.push(S,T);g('of-vault-pick-source').click();await tick();
  assert.equal(slot('of-vault-source-path').dataset.empty,'false');assert.equal(slot('of-vault-target-path').dataset.empty,'true');assert.equal(g('of-vault-practice-row').hidden,false);
  g('of-vault-pick-target').click();await tick(30);
  assert.equal(slot('of-vault-target-path').dataset.empty,'false');assert.equal(g('of-vault-practice-row').hidden,true,'with both folders chosen the practice offer is gone');
  checks.push('an empty field says to drop or pick a folder; the note goes away once a folder is in; the practice offer shows only while a field is empty');}
 {const css=read('vault_sync.css'),js=read('vault_sync.js');
  assert.match(js,/if \(s\.state !== 'done'\) delete c\.num\.dataset\.justDone; else if \(S\.cardsPainted && c\.card\.dataset\.state !== 'done'\) \{ c\.num\.dataset\.justDone = 'true'; c\.num\.onanimationend = \(\) => \{ delete c\.num\.dataset\.justDone; \}; \}/,'only a card that just became done is marked, never on the first paint');
  assert.match(css,/\.of-step-num\[data-just-done=true\]\{animation:of-step-pop \.38s ease-out 1\}/,'the check mark pops once');
  assert.match(css,/@media \(prefers-reduced-motion:reduce\)\{#of-draft \.of-step-num\[data-just-done=true\]\{animation:none\}\}/,'not for people who turned motion down');
  const shellCss=read('ux_shell.css');assert.match(shellCss,/@media \(prefers-reduced-motion:reduce\)\{#of-draft \.of-now-dots>button\[data-just-done="true"\]\{animation:none\}/);
  assert.equal((css.match(/animation:[^;}]*infinite/g)||[]).length+(shellCss.match(/animation:[^;}]*infinite/g)||[]).length,0,'no new endless motion: the one glowing button stays the only one');
  checks.push('a step that has just finished gets one short check-mark pop; reduced motion turns it off');}
 // ---- 연습 폴더: 화면은 아무 경로도 보내지 않고, 받은 두 폴더는 고른 것과 같은 길을 간다.
 {const t=setup({practice:()=>({source_root:PS,target_root:PT,created:2}),open:()=>opened(1),...ready}),g=t.g;
  g('of-vault-practice').click();await tick(40);
  assert.deepEqual(t.calls.map(c=>c.action).slice(0,3),['practice','open','preview']);assert.deepEqual(t.calls[0].body,{},'the screen names no place');
  const st=t.window.OmniForgeVaultSync.state();assert.equal(st.source,PS);assert.equal(st.target,PT);assert.equal(t.calls.some(c=>c.action==='start'),false,'practice never starts a save by itself');
  checks.push('[연습 폴더로 해 보기] asks the app for its fixed practice folders, then reads and previews them as a pick does; nothing is saved by itself');}
 {const asked=[];const t=setup({practice:()=>err('VAULT_SYNC_PRACTICE_ACCESS_DENIED'),open:()=>opened(1),...ready}),g=t.g;t.window.OmniForgeUxShell={folderAccess:c=>{asked.push(c);return true;}};
  g('of-vault-practice').click();await tick(20);
  assert.match(t.text('of-vault-step-1-state'),/연습 폴더를 만들지 못했어요\. macOS에서 ‘문서’ 폴더 접근이 꺼져 있을 수 있어요/);assert.deepEqual(asked,['VAULT_SYNC_PRACTICE_ACCESS_DENIED']);
  assert.deepEqual(t.calls.map(c=>c.action),['practice'],'nothing is read after a refusal');assert.equal(g('of-vault-practice').disabled,false,'it can be tried again');
  const t2=setup({practice:()=>err('VAULT_SYNC_PRACTICE_INVALID'),open:()=>opened(1),...ready});t2.g('of-vault-practice').click();await tick(20);assert.match(t2.text('of-vault-step-1-state'),/‘OmniForge 연습’ 자리에 다른 것이 있어요/);
  checks.push('when the Documents folder is closed to the app the practice button says so and opens the how-to-allow window');}
 // ---- 숫자는 카드에만: 위쪽 줄은 단계 수·n/5·점 안의 숫자를 쓰지 않는다. 카드 번호와 안내 문장의 ‘k단계 이름’은 그대로다.
 {const shell=read('ux_shell.js'),paint=shell.slice(shell.indexOf('function paintFlow('),shell.indexOf('// "다음 단계 →" stays'));
  assert.match(paint,/flowCount\.textContent = ''; flowCount\.hidden = true;/);assert.doesNotMatch(paint,/'\/5 '|s\.count/);assert.match(paint,/make\('button', done \? '✓' : ''\)/);assert.match(paint,/nowStep\.textContent = m\?\.step \? CARDS\[m\.step - 1\] : ''/);
  assert.doesNotMatch(paint,/b\.title = k \+/,'the dot tooltip names the card, without a number');
  const js=read('vault_sync.js');assert.match(js,/c\.num\.textContent = s\.state === 'done' \? '✓' : String\(s\.k\)/,'cards keep their numbers');
  checks.push('the top line carries no step counts or numbered dots; card numbers stay');}
 console.log(JSON.stringify({passed:checks.length,checks,scope:'synthetic DOM/API and source wiring; the top line in a real browser is in now_line_ui.cjs'}));
})().catch(e=>{console.error(e);process.exit(1);});
