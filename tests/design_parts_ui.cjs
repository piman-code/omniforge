/* design_parts.js: the short-path rule and the "is this an idle hint" rule run as real code; the dressing
 * rules and wiring are read from the source. Layout, observers and real clicks are browser checks, not claimed here. */
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const base=path.resolve(process.argv[2]||path.join(__dirname,'../src/omniforge/web_static'));
const read=name=>fs.readFileSync(path.join(base,name),'utf8');
const js=read('design_parts.js'),css=read('design_base.css'),html=read('workspace.html'),web=fs.readFileSync(path.join(base,'../web.py'),'utf8'),checks=[];
const start=js.indexOf('  // ---- pure ----'),end=js.indexOf('  // ---- dressing ----');
assert.ok(start>0&&end>start,'the pure block is marked');
const ctx={String,Array,RegExp};vm.createContext(ctx);
vm.runInContext(js.slice(start,end)+'\nthis.breadcrumb=breadcrumb;this.idleHint=idleHint;',ctx);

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

assert.match(js,/classList\.contains\('is-empty'\)\s*\?\s*''\s*:\s*breadcrumb\(/,'an unchosen folder shows no short path');
assert.ok(!/\.of-vault-path[^;]*\.textContent\s*=/.test(js)&&!/path\.textContent\s*=/.test(js),'the full path text is never rewritten');
assert.match(js,/if\s*\(short\.textContent\s*!==\s*value\)/,'the short path is written only when it changes, so the observer does not loop');
assert.match(js,/querySelector\(':scope>\.of-empty-ic'\)/,'an already dressed hint is not dressed twice');
assert.match(js,/\.of-step-head>strong/,'the to-do list is the tab\'s own step titles, not new wording');
assert.ok(!/innerHTML|insertAdjacentHTML|\.style\./.test(js),'no HTML strings and no inline styles (CSP)');
assert.match(js,/setAttribute\('aria-hidden',\s*'true'\)/,'icons are hidden from screen readers');
assert.match(js,/!card\.hidden && !card\.closest\('\.of-steps\[hidden\]'\)/,'steps of another tab sharing the pane are left out; a hidden whole panel is not a reason to skip');
assert.match(css,/#of-draft #of-local-links-results p\.of-empty-guide\{display:grid/,'the ③ hint beats its two-id base rule');
assert.match(js,/wide\.matches && card\.dataset\.state === 'later' && \(!body \|\| body\.hidden\)/,'the ① right-pane hint shows only while the preview step is still waiting, on a wide window');
assert.match(js,/if \(guide\.hidden !== !want\) guide\.hidden = !want;/,'and it is hidden, not removed, once the preview exists');
assert.match(js,/new MutationObserver/);
checks.push('dressing adds beside existing content and is idempotent');

assert.match(html,/<link rel="stylesheet" href="\/design_base\.css"><script src="\/design_parts\.js" defer><\/script><script src="\/list_expand\.js" defer>/,'loaded right after its stylesheet');
assert.equal(html.split('/design_parts.js').length,2,'loaded once');
assert.match(web,/"\/design_base\.css", "\/design_parts\.js"\):/,'web.py serves it');
for(const cls of ['of-path-short','of-folder-ic','of-empty-guide','of-empty-ic','of-empty-steps'])assert.ok(css.includes('#of-draft .'+cls),'styled: '+cls);
checks.push('wired into workspace.html, web.py and design_base.css');

console.log(JSON.stringify({passed:true,checks,scope:'pure rules and source wiring; rendering is a browser check'}));
