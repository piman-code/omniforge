/* design_parts.js: the short-path rule and the "is this an idle hint" rule run as real code; the dressing
 * rules and wiring are read from the source. Layout, observers and real clicks are browser checks, not claimed here. */
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const base=path.resolve(process.argv[2]||path.join(__dirname,'../src/omniforge/web_static'));
const read=name=>fs.readFileSync(path.join(base,name),'utf8');
const js=read('design_parts.js'),css=read('design_base.css'),html=read('workspace.html'),web=fs.readFileSync(path.join(base,'../web.py'),'utf8'),checks=[];
const start=js.indexOf('  // ---- pure ----'),end=js.indexOf('  // ---- dressing ----');
assert.ok(start>0&&end>start,'the pure block is marked');
const ctx={String,Array,RegExp};vm.createContext(ctx);
vm.runInContext(js.slice(start,end)+'\nthis.breadcrumb=breadcrumb;this.idleHint=idleHint;this.splitHint=splitHint;this.sameAsTitle=sameAsTitle;',ctx);

const b=ctx.breadcrumb;
assert.equal(b('/Users/teacher/문서/학교/2026 활동'),'문서 › 학교 › 2026 활동','the home part is dropped');
assert.equal(b('/Users/teacher/Projects/omniforge-public/src/.local-runs/demo/input/원본'),'… › demo › input › 원본','long paths keep the last three with a lead mark');
assert.equal(b('/Users/teacher/Notes/'),'Notes','a trailing slash is ignored');
assert.equal(b('/Volumes/USB/수업'),'Volumes › USB › 수업','a path outside home keeps its top folder');
assert.equal(b('/Users/teacher'),'teacher','home itself shows the home folder name, never nothing');
assert.equal(b(''),'');assert.equal(b(null),'');assert.equal(b('   '),'');
checks.push('short path: home dropped, last three folders, never empty for a real path');

const idle=ctx.idleHint;
assert.equal(idle('가릴 유형을 고르거나 찾을 문구를 입력하고 미리보기를 만드세요.'),true);
assert.equal(idle('찾을 문구를 입력하고 미리보기를 확인하세요.'),true);
assert.equal(idle('왼쪽에서 정리할 폴더를 고른 뒤 [관련 노트 후보 보기]를 누르세요. 고른 후보만 노트 끝에 관련 노트 링크로 더해요. 후보를 보는 동안에는 파일을 바꾸지 않아요.'),true,'a hint that opens with what to do counts');
assert.equal(idle('문서에서 일치 항목을 확인하고 있습니다…'),false,'a busy line gets no to-do list');
assert.equal(idle('일치하는 내용이 없습니다.'),false,'a result line gets no to-do list');
assert.equal(idle('작업이 멈췄어요. 다시 하려면 미리보기를 누르세요.'),false,'a stopped-job line gets no to-do list');
checks.push('only a waiting hint gets the to-do list');

const sp=ctx.splitHint;
assert.equal(sp('짧은 안내예요. 더 없어요.'),null,'a short hint is left whole');
assert.equal(sp('마침표가 없는 아주 긴 안내문은 자를 곳이 없어서 그대로 두어야 한다 정말로 길게 쓴 한 문장짜리 글'),null);
{const full='찾은 문구를 바꾸거나 지웁니다. 같은 글자를 위의 자동 가리기도 잡으면 가리기를 먼저 적용하고 이 문구는 건너뜁니다.',r=sp(full);
assert.equal(r[0],'찾은 문구를 바꾸거나 지웁니다.');assert.equal(r[0]+r[1],full,'folding never drops a character');}
{const long='노트(.md)로 바꿔서 볼트에 넣는 일을 설명하려고 일부러 아주 길게 늘여 쓴 글인데 끝에 가서야 문장이 끝나요. 끝.';
assert.ok(long.length>50&&long.length-long.search(/(요|다)\.\s/)<12,'the sample is over fifty characters with a short tail');
assert.equal(sp(long),null,'a tail under ten characters is not worth a button');}
assert.equal(sp('미리보기에는 앞의 200개만 보여요. 적용할 때는 보이지 않는 항목까지 찾은 곳을 모두 반영합니다.'),null,'a tail that states scope stays visible');
assert.equal(sp('이 기록은 되돌릴 수 없어요. 그 뒤에 고친 내용을 지키려고 되돌리기를 막아요. 필요하면 백업 폴더를 여세요.'),null,'a tail that says what is blocked stays visible');
assert.equal(sp('요청문을 만들어 드리면 쓰시는 AI에 직접 붙여 넣으면 돼요. 1·2등급 노트는 AI 요청문에 넣지 않아요.'),null,'a tail that says what is left out stays visible');
checks.push('hint fold: same rule as the vault tab, nothing dropped');
const same=ctx.sameAsTitle;
assert.equal(same('변환 결과/노트/1학기/회의록.md','저장될 볼트 폴더: 변환 결과/노트/1학기'),true);
assert.equal(same('변환 결과/노트/1학기/회의록.md','저장될 이름: 회의록.md'),true);
assert.equal(same('변환 결과/노트/1학기/회의록.hwp','저장될 이름: 회의록.md'),false,'a name that changes stays visible');
assert.equal(same('1학기/이하나 계획.md','저장될 이름: 이○나 계획.md'),false,'a masked name stays visible');
assert.equal(same('1학기/회의록.md','저장될 볼트 폴더: 업무/1학기'),false,'a different folder stays visible');
assert.equal(same('회의록.md','저장될 볼트 폴더: (볼트 폴더 맨 위)'),true);
assert.equal(same('1학기/회의록.md','지난번 변환 실패 · 시간 초과'),false,'failure and other lines are never hidden');
assert.equal(same('1학기/회의록.md','기존 노트: 1학기/회의록.md'),false);
checks.push('list rows: only a line that repeats the title is hidden');
assert.match(js,/p\.closest\('label, dialog, \[role=alert\], \[role=status\], \[role=dialog\], \.of-step-state, \.of-step-confirm, \.of-empty-guide, \.of-note-diffs, \.of-note-recovery-record'\)/,'warnings, results, confirmations, labels and the vault tab (folded by its own code) are not folded here');
assert.match(js,/if \(p\.children\.length \|\|/,'a hint with a button or link inside, or one already folded, is left alone');
assert.match(js,/p\.closest\('#of-vault-steps'\) && !p\.matches\('\.of-vault-done>\.of-step-hint'\)\) continue;/,'inside the vault steps only the last-save hint is folded here');
assert.match(js,/last\.nodeType !== 3 \|\| !last\.textContent\.endsWith\(' ▾'\)\) continue;/,'only a trailing letter caret is swapped, and only once');
assert.match(js,/MARKS\.indexOf\(first\.textContent\.charAt\(0\)\)/,'tab numbers come from the tab\'s own mark');
assert.ok(!/of-tab-no'[^;]*aria-hidden/.test(js),'the tab number stays readable to screen readers');
assert.match(js,/item\.classList\.toggle\('is-now', now\)/,'the pane guide marks the current step');
assert.ok(!/dataset\.folded/.test(js),'no leftover mark: a hint the app rewrites is folded again');
assert.match(js,/if \(fix && !fix\.hidden && !fix\.disabled\) fix\.click\(\);/,'the row click only presses the row\'s own visible, enabled button');
assert.match(js,/event\.target\.closest\('button, a, input, select, textarea, label, summary'\)\) return;/,'a click on a control inside the row is not taken over');
assert.match(js,/line\.hidden = same; line\.dataset\.trimmed/,'list lines are hidden, never removed or rewritten');
assert.match(js,/classList\.contains\('is-empty'\)\s*\?\s*''\s*:\s*breadcrumb\(/,'an unchosen folder shows no short path');
assert.ok(!/\.of-vault-path[^;]*\.textContent\s*=/.test(js)&&!/path\.textContent\s*=/.test(js),'the full path text is never rewritten');
assert.match(js,/if\s*\(short\.textContent\s*!==\s*value\)/,'the short path is written only when it changes, so the observer does not loop');
assert.match(js,/querySelector\(':scope>\.of-empty-ic'\)/,'an already dressed hint is not dressed twice');
assert.match(js,/\.of-step-head>strong/,'the to-do list is the tab\'s own step titles, not new wording');
assert.ok(!/innerHTML|insertAdjacentHTML|\.style\./.test(js),'no HTML strings and no inline styles (CSP)');
assert.match(js,/setAttribute\('aria-hidden',\s*'true'\)/,'icons are hidden from screen readers');
assert.match(js,/!card\.hidden && !card\.closest\('\.of-steps\[hidden\]'\)/,'steps of another tab sharing the pane are left out; a hidden whole panel is not a reason to skip');
assert.match(css,/#of-draft #of-local-links-results p\.of-empty-guide\{display:grid/,'the ③ hint beats its two-id base rule');
assert.match(js,/card\.dataset\.state === 'later' \? own : \(nowSum && nowSum\.textContent\.trim\(\)\) \|\| own/,'the ① right-pane hint says its own line while waiting and the current step\'s line afterwards');
assert.match(js,/if \(guide\.hidden !== !want\) guide\.hidden = !want;/,'and it is hidden, not removed, once the preview exists');
assert.match(js,/new MutationObserver/);
checks.push('dressing adds beside existing content and is idempotent');

assert.match(html,/<link rel="stylesheet" href="\/design_base\.css"><script src="\/design_parts\.js" defer><\/script><script src="\/list_expand\.js" defer>/,'loaded right after its stylesheet');
assert.equal(html.split('/design_parts.js').length,2,'loaded once');
assert.match(web,/"\/design_base\.css", "\/design_parts\.js"\):/,'web.py serves it');
for(const cls of ['of-path-short','of-folder-ic','of-empty-guide','of-empty-ic','of-empty-steps'])assert.ok(css.includes('#of-draft .'+cls),'styled: '+cls);
checks.push('wired into workspace.html, web.py and design_base.css');

assert.match(js,/no\.textContent = String\(at \+ 1\) \+ ' ';/,'the tab number and the tab name are read as two words');
assert.match(js,/const running = wide\.matches && card\.dataset\.state === 'done' && !!body && !body\.hidden && !!band && band\.dataset\.tone === 'run' && !!saving && saving\.dataset\.state === 'now';/,'the live line shows only while a save runs in the two-column layout');
assert.match(js,/live\.className = 'of-pane-live'; live\.setAttribute\('aria-hidden', 'true'\)/,'the live line repeats the band, so it is not read twice');
assert.match(js,/if \(live\.textContent !== text\) live\.textContent = text;/,'the live line is rewritten only when it changes');
assert.match(js,/const want = wide\.matches && \(!body \|\| body\.hidden\);/,'the pane guide fills the right column whenever its body is folded, before and after a save');
console.log(JSON.stringify({passed:true,checks,scope:'pure rules and source wiring; rendering is a browser check'}));
