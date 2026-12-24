/* Shared tools for the five step-card tabs (2026-10-20): typed folder path in card ①, a one-click undo after a
 * folder change or a tab reset, and "이 탭 초기화". `model` holds the pure decisions and wording (node tests);
 * `register(tab, adapter)` wires one tab. Undo and reset only change what the screen holds: no file, backup,
 * recovery record, result or running job is touched here, and a restored preview is always re-asked from the server. */
(function (root) {
  'use strict';
  const TABS = {convert:'문서 변환', md:'MD 일괄 정리', mask:'개인정보 가리기', links:'노트끼리 잇기'};
  // What a folder change drops (a result that must be made again) and what stays (the user's choices).
  const RESULT = {convert:'고른 문서', md:'미리보기', mask:'미리보기', links:'연결 후보'};
  const REDO = {convert:'다시 골라야 해요', md:'다시 만들어야 해요', mask:'다시 만들어야 해요', links:'다시 찾아야 해요'};
  const KEEP = {convert:'변환 설정', md:'규칙·저장 방식', mask:'가릴 것·모양·저장 방식', links:'안내 노트·첨부·저장 방식'};
  const RESET = {
    convert:['변환 설정(이름·순서·PDF)', '목록 보기 조건', '고른 문서'],
    md:['찾기·바꾸기 입력칸', '적용 범위', '미리보기'],
    mask:['가릴 것·모양', '직접 입력한 이름·학교명', '적용 범위·저장 방식', '미리보기'],
    links:['안내 노트·첨부 기준·저장 방식', '연결 후보']};
  const KEPT = '폴더, 진행 중인 작업, 백업, 되돌리기 기록, 결과 파일은 그대로 둬요.';
  const STOPPED = '멈춘 작업은 화면에서만 떼어 내요. 작업 기록·백업·파일은 그대로 남고, 더보기 → 작업 기록에서 다시 찾을 수 있어요.';
  const RUNNING = '이 탭에서 작업이 실행 중이라 지금은 초기화할 수 없어요. 끝나거나 멈춘 뒤 다시 하세요.';

  // A typed folder path: whole local path from "/", no web address. The server checks it again before use.
  function cleanPath(text) {
    const value = String(text ?? '').trim();
    if (!value) return {ok:false, reason:'폴더 전체 경로를 입력하세요.'};
    if (/^[a-z][a-z0-9+.-]*:\/\//i.test(value)) return {ok:false, reason:'웹 주소 대신 이 컴퓨터의 폴더 경로를 입력하세요. 예: /Users/이름/문서/수업 자료'};
    if (/[\0\r\n]/.test(value)) return {ok:false, reason:'경로에 줄바꿈이나 쓸 수 없는 문자가 있어요.'};
    if (!value.startsWith('/')) return {ok:false, reason:'폴더 전체 경로를 /부터 입력하세요. 예: /Users/이름/문서/수업 자료'};
    return {ok:true, path:value.replace(/\/+$/, '') || '/'};
  }
  const folderName = path => String(path || '').split('/').filter(Boolean).at(-1) || String(path || '');
  // Korean particle after a name: (으)로, 을/를.
  function josa(word, pair) {
    const code = String(word).trim().slice(-1).charCodeAt(0) - 0xAC00;
    if (!(code >= 0 && code < 11172)) return pair === 'ro' ? '로' : '를';
    const final = code % 28;
    if (pair === 'ro') return final === 0 || final === 8 ? '로' : '으로';
    return final === 0 ? '를' : '을';
  }
  const refKey = ref => JSON.stringify(ref ?? null);
  // Is `child` the folder `parent` or inside it (whole path segments; the server checks real paths again).
  function inside(child, parent) {
    const c = String(child || '').replace(/\/+$/, '') || '/', p = String(parent || '').replace(/\/+$/, '') || '/';
    return c === p || p === '/' || c.startsWith(p + '/');
  }
  // A setting that only works for folders under it (the structure tab's attachment base) follows a new folder:
  // kept while it still contains the folder, otherwise back to the default (empty = the folder itself).
  function alignBase(base, folder) {
    const value = String(base ?? '').trim(), to = String(folder ?? '').trim();
    if (!value || !to.startsWith('/') || inside(to, value)) return {value:base ?? '', changed:false};
    return {value:'', changed:true, from:value};
  }
  // What a folder change adjusted on its own, for the undo bar; undo puts the old value back with the folder.
  const ADJUSTED = Object.freeze({
    dependency:{text:'첨부 기준 폴더도 새 폴더로 맞췄어요', keep:'안내 노트·저장 방식', undone:'첨부 기준 폴더도 이전 값으로 되돌렸어요.'},
    // Options a finished or saved structure job brought back stay with that job's folder.
    options:{text:'지난 작업의 안내 노트·외부 첨부 설정은 기본값으로 돌렸어요', keep:'첨부 기준·저장 방식', undone:'지난 작업의 안내 노트·외부 첨부 설정도 되돌렸어요.'},
    'dependency-options':{text:'첨부 기준 폴더와 지난 작업의 안내 노트·외부 첨부 설정을 새 폴더에 맞췄어요', keep:'저장 방식', undone:'첨부 기준 폴더와 안내 노트·외부 첨부 설정도 이전 값으로 되돌렸어요.'}});

  // One undo per tab. A folder change remembers where it came from; a new result in the new place retires it.
  function folderUndo(tab, before, after) {
    if (!before?.folder || !after?.folder || before.folder === after.folder) return null;
    return {kind:'folder', tab, folder:before.folder, items:before.items ?? null, to:after.folder, ref:before.ref ?? null, settings:before.settings ?? null, hadResult:!!before.hasResult, afterKey:refKey(after.ref), ...(ADJUSTED[after.adjusted] ? {adjusted:after.adjusted} : {})};
  }
  function resetUndo(tab, snapshot, after, cleared) {
    return {kind:'reset', tab, snapshot, folder:snapshot?.folder || '', hadResult:!!snapshot?.hasResult, cleared:[...(cleared || [])], afterKey:refKey(after?.ref)};
  }
  // The next screen state decides whether the undo stays offered.
  function nextUndo(entry, before, now) {
    if (before && now && now.folder !== before.folder) return {entry:folderUndo(entry?.tab || now.tab, before, now), changed:true};
    if (entry && now?.hasResult && refKey(now.ref) !== entry.afterKey) return {entry:null, changed:true};
    return {entry, changed:false};
  }
  function undoText(entry) {
    if (!entry) return null;
    if (entry.kind === 'reset') return {title:'이 탭을 초기화했어요', detail:'지운 것: ' + (entry.cleared.join(' · ') || '입력'), action:'되돌리기 · 초기화 전으로'};
    const name = folderName(entry.folder), result = RESULT[entry.tab] || '결과', adjusted = ADJUSTED[entry.adjusted];
    return {title:entry.hadResult ? '폴더가 바뀌어 ' + result + josa(result, 'reul') + ' ' + (REDO[entry.tab] || '다시 만들어야 해요') : '폴더를 바꿨어요',
      detail:adjusted ? adjusted.text + ' · ' + adjusted.keep + '은 그대로예요.' : (KEEP[entry.tab] || '설정') + '은 그대로예요.', action:'되돌리기 · 이전 폴더 ‘' + name + '’' + josa(name, 'ro')};
  }
  function restoreText(entry, outcome = {}) {
    const result = RESULT[entry.tab] || '결과';
    if (outcome.error) return '되돌리지 못했어요. ' + outcome.error + ' 파일은 바꾸지 않았어요.';
    const where = entry.kind === 'reset' ? '초기화 전 입력으로 돌아왔어요.' : '이전 폴더 ‘' + folderName(entry.folder) + '’' + josa(folderName(entry.folder), 'ro') + ' 돌아왔어요.' + (ADJUSTED[entry.adjusted] ? ' ' + ADJUSTED[entry.adjusted].undone : '');
    if (!entry.hadResult) return where;
    if (outcome.partial) return where + ' ' + result + ' ' + outcome.partial + '만 다시 확인해 되살렸어요. 나머지는 다시 골라 주세요.';
    return outcome.restored ? where + ' ' + result + '도 서버에서 다시 확인해 되살렸어요.' : where + ' 이전 ' + result + josa(result, 'reul') + ' 지금은 쓸 수 없어 ' + (REDO[entry.tab] || '다시 만들어야 해요').replace(/요$/, '요.');
  }
  function resetPlan(tab, options = {}) {
    const clears = [...(RESET[tab] || [])], rules = Math.max(0, Math.trunc(Number(options.rules) || 0));
    if ((tab === 'md' || tab === 'mask') && rules && options.clearRules !== false) clears.splice(1, 0, '지난 규칙 목록 ' + rules + '개');
    return {title:'이 탭 초기화 · ' + (TABS[tab] || ''), clears, line:'지우는 것: ' + clears.join(' · '), kept:KEPT};
  }
  // A/B: the conversion card shows two plain choices for the existing comparison mode.
  function compareChoice(compare) { return compare ? 'missing' : 'all'; }

  const model = Object.freeze({TABS, RESULT, REDO, KEEP, RESET, KEPT, STOPPED, RUNNING, cleanPath, folderName, josa, inside, alignBase, ADJUSTED, folderUndo, resetUndo, nextUndo, undoText, restoreText, resetPlan, compareChoice, refKey});

  // ---- DOM wiring. Each tab registers an adapter:
  // {capture()->{folder,hasResult,busy,ref,settings}, choose(path), restore(entry)->{restored}, resetSnapshot(), reset(options),
  //  resetRestore(snapshot)->{restored}, rules()?, pathHost?, pathEntry?, pathKey?, barHost, barKey?}
  const adapters = {}, last = {}, entries = {}, restoring = {}, bars = {}, paths = {}, notes = {};
  const doc = () => root.document;
  const make = (tag, text, cls) => { const el = doc().createElement(tag); if (text !== undefined) el.textContent = text; if (cls) el.className = cls; return el; };
  const workspace = () => root.OmniForgeWorkspaceTools;
  const currentTab = () => workspace()?.snapshot?.().tab;
  const readable = error => workspace()?.readable?.(error) || String(error?.message || error || '확인 필요');
  function safeCapture(tab) { try { return {...adapters[tab].capture(), tab}; } catch (_) { return null; } }

  function pathEntry(key, label) {
    if (paths[key]) return paths[key];
    const box = make('details', undefined, 'of-step-advanced of-path-direct'), row = make('div', undefined, 'of-path-entry'), input = make('input'), open = make('button', '이 경로 열기'), status = make('small', undefined, 'of-flow-small of-path-status');
    box.id = key + '-path-direct'; input.id = key + '-path-input'; open.id = key + '-path-open'; status.id = key + '-path-status';
    input.type = 'text'; input.autocomplete = 'off'; input.spellcheck = false; input.placeholder = '/Users/이름/문서/수업 자료'; input.setAttribute('aria-label', label || '폴더 전체 경로');
    open.type = 'button'; status.setAttribute('role', 'status'); status.hidden = true;
    box.append(make('summary', '경로 직접 입력'), row, status); row.append(input, open);
    box.addEventListener('toggle', () => { const tab = currentTab(); if (box.open && !input.value && adapters[tab]) input.value = safeCapture(tab)?.folder || ''; });
    open.onclick = () => applyPath(currentTab(), key);
    input.addEventListener('keydown', event => { if (event.isComposing || event.keyCode === 229) return; if (event.key === 'Enter') { event.preventDefault(); if (!open.disabled) open.click(); } });
    paths[key] = {box, input, open, status};
    return paths[key];
  }
  function say(entry, text) { entry.status.textContent = text; entry.status.hidden = !text; }
  async function applyPath(tab, key) {
    const a = adapters[tab], p = paths[key];
    if (!a || !p || p.open.disabled) return false;
    if (restoring[tab]) { say(p, '되돌리는 중이에요. 끝난 뒤 다시 하세요.'); return false; }
    const checked = cleanPath(p.input.value);
    if (!checked.ok) { say(p, checked.reason); return false; }
    if (safeCapture(tab)?.busy) { say(p, '작업 중에는 폴더를 바꿀 수 없어요. 끝나거나 멈춘 뒤 다시 하세요.'); return false; }
    p.open.disabled = true; say(p, '폴더를 확인하고 있어요…');
    try {
      const value = await workspace().api('folders/validate', {path:checked.path});
      if (currentTab() !== tab) return false;
      await a.choose(value.path);
      p.input.value = value.path; say(p, '이 폴더로 바꿨어요.');
      return true;
    } catch (error) {
      say(p, /INVALID_DIRECTORY|DIRECTORY_NOT_FOUND|NOT_FOUND|MD_ROOT|INPUT_ROOT|PATH/.test(String(error?.code || error?.message)) ? '폴더가 없거나 열 수 없어요. 경로와 접근 권한을 확인하세요.' : readable(error));
      return false;
    } finally { p.open.disabled = false; touch(tab); }
  }

  // A folder from outside card ① (a drop): the same server check as a typed path, then the tab's own choose().
  const canChoose = tab => !!adapters[tab] && !restoring[tab] && !!safeCapture(tab) && !safeCapture(tab).busy;
  async function chooseFolder(tab, path) {
    const a = adapters[tab], checked = cleanPath(path);
    if (!a || currentTab() !== tab) throw Error('WORKSPACE_TAB_INVALID');
    if (!checked.ok) throw Error('INVALID_DIRECTORY_PATH');
    if (!canChoose(tab)) throw Error('WORKER_ALREADY_ACTIVE');
    const value = await workspace().api('folders/validate', {path:checked.path});
    if (currentTab() !== tab || !canChoose(tab)) throw Error('WORKSPACE_TAB_INVALID');
    try { await a.choose(value.path); } finally { touch(tab); }
    return value.path;
  }

  function bar(key) {
    if (bars[key]) return bars[key];
    const box = make('div', undefined, 'of-step-state of-step-undo'), text = make('p'), title = make('strong'), detail = make('span'), actions = make('div', undefined, 'of-step-undo-actions'), run = make('button'), close = make('button', '닫기', 'link');
    box.id = key + '-undo'; run.id = key + '-undo-run'; close.id = key + '-undo-close'; run.type = close.type = 'button'; box.setAttribute('role', 'status'); box.hidden = true;
    text.append(title, ' ', detail); actions.append(run, close); box.append(text, actions);
    run.onclick = () => undo(currentTab());
    close.onclick = () => { const tab = currentTab(); delete entries[tab]; notes[tab] = ''; paint(tab); };
    bars[key] = {box, title, detail, run, close};
    return bars[key];
  }
  function paint(tab) {
    const a = adapters[tab]; if (!a || currentTab() !== tab) return;
    const b = bars[a.barKey], entry = entries[tab], now = last[tab], words = undoText(entry);
    if (!b) return;
    if (b.box.parentElement !== a.barHost || a.barHost.firstChild !== b.box) a.barHost.prepend(b.box);
    if (words) { b.title.textContent = words.title; b.detail.textContent = notes[tab] || words.detail; b.run.textContent = words.action; b.run.hidden = false; b.box.dataset.tone = notes[tab] ? 'warn' : 'info'; }
    else if (notes[tab]) { b.title.textContent = notes[tab]; b.detail.textContent = ''; b.run.hidden = true; b.box.dataset.tone = 'good'; }
    b.box.hidden = !words && !notes[tab];
    b.run.disabled = !!restoring[tab] || !!now?.busy;
    b.run.title = now?.busy ? '작업 중에는 되돌릴 수 없어요' : '';
  }
  // Each tab calls this after it paints. A changed folder offers the undo; a new result retires it.
  function touch(tab) {
    const a = adapters[tab]; if (!a) return;
    const now = safeCapture(tab); if (!now) return;
    if (!restoring[tab]) {
      const next = nextUndo(entries[tab], last[tab], now);
      if (next.changed) { notes[tab] = ''; if (next.entry) entries[tab] = next.entry; else delete entries[tab]; }
    }
    last[tab] = now; paint(tab);
  }
  // A tab reports what a folder change adjusted on its own; it joins the undo of that folder change.
  function adjusted(tab, key) {
    const entry = entries[tab], now = safeCapture(tab);
    if (!ADJUSTED[key] || entry?.kind !== 'folder' || !now || entry.to !== now.folder) return false;
    entry.adjusted = key; notes[tab] = ''; paint(tab);
    return true;
  }
  async function undo(tab) {
    const a = adapters[tab], entry = entries[tab];
    if (!a || !entry || restoring[tab] || safeCapture(tab)?.busy) return null;
    restoring[tab] = true; paint(tab);
    let outcome;
    try { outcome = entry.kind === 'reset' ? await a.resetRestore(entry.snapshot) : await a.restore(entry); }
    catch (error) { outcome = {restored:false, error:readable(error)}; }
    finally { restoring[tab] = false; }
    outcome = outcome || {restored:false};
    if (outcome.error) notes[tab] = restoreText(entry, outcome);
    else { delete entries[tab]; notes[tab] = restoreText(entry, outcome); }
    last[tab] = safeCapture(tab) || last[tab]; paint(tab);
    return outcome;
  }

  // "이 탭 초기화": one line of what goes, one line of what stays, then an undo right away.
  function openReset(tab = currentTab()) {
    const a = adapters[tab], w = workspace(); if (!a || !w?.openDialog) return;
    const body = make('div', undefined, 'of-reset-dialog'), rules = Number(a.rules?.() || 0), line = make('p'), keep = make('p', KEPT), status = make('p');
    let clearRules = null;
    const plan = () => resetPlan(tab, {rules, clearRules:clearRules ? clearRules.checked : true});
    line.id = 'of-reset-line'; keep.id = 'of-reset-kept'; status.id = 'of-reset-status'; status.setAttribute('role', 'status');
    // Only running work blocks a reset; a stopped job is detached from the screen and kept in the records.
    const busy = () => !!restoring[tab] || !!safeCapture(tab)?.busy || !!a.locked?.();
    body.append(line, keep);
    if (a.stopped?.()) { const stopped = make('p', STOPPED); stopped.id = 'of-reset-stopped'; body.append(stopped); }
    if ((tab === 'md' || tab === 'mask') && rules) {
      const label = make('label', undefined, 'of-tools-check'); clearRules = make('input'); clearRules.type = 'checkbox'; clearRules.id = 'of-reset-rules'; clearRules.checked = true;
      label.append(clearRules, make('span', '지난 규칙 목록 ' + rules + '개도 비우기')); body.append(label);
      clearRules.onchange = () => { line.textContent = plan().line; };
    }
    line.textContent = plan().line;
    const go = make('button', '이 탭 초기화'), cancel = make('button', '취소');
    go.type = cancel.type = 'button'; go.id = 'of-reset-confirm'; cancel.id = 'of-reset-cancel'; go.className = 'primary';
    if (busy()) { status.textContent = RUNNING; go.disabled = true; }
    go.onclick = async () => {
      if (currentTab() !== tab || busy()) { status.textContent = '작업이 실행 중이라 초기화하지 않았어요.'; go.disabled = true; return; }
      go.disabled = true;
      const chosen = plan();
      try {
        const snapshot = a.resetSnapshot();
        restoring[tab] = true;
        try { await a.reset({rules:chosen.clears.some(x => x.startsWith('지난 규칙 목록'))}); } finally { restoring[tab] = false; }
        const after = safeCapture(tab);
        entries[tab] = resetUndo(tab, snapshot, after, chosen.clears); notes[tab] = ''; last[tab] = after || last[tab];
        w.closeDialog(); paint(tab);
      } catch (error) { status.textContent = readable(error); go.disabled = false; }
    };
    cancel.onclick = () => w.closeDialog();
    const row = make('div', undefined, 'of-reset-actions'); row.append(go, cancel);
    body.append(status, row);
    w.openDialog(plan().title, body);
  }

  function register(tab, adapter) {
    const a = {...adapter, barKey:adapter.barKey || tab};
    adapters[tab] = a;
    bar(a.barKey);
    if (a.pathEntry) { const summary = a.pathEntry.querySelector?.('summary'); if (summary) summary.textContent = '경로 직접 입력'; }
    else if (a.pathHost) { const p = pathEntry(a.pathKey || tab, a.pathLabel); if (p.box.parentElement !== a.pathHost) a.pathHost.append(p.box); }
    last[tab] = safeCapture(tab);
    paint(tab);
    return {touch:() => touch(tab)};
  }
  // The 더보기 item names the tab it resets.
  function syncMenu() {
    const item = doc()?.getElementById?.('of-screen-reset'), tab = currentTab();
    if (item) item.textContent = TABS[tab] ? '이 탭 초기화 · ' + TABS[tab] : '이 탭 초기화';
    for (const button of doc()?.querySelectorAll?.('.of-tab-reset') || []) button.disabled = !adapters[tab];
  }
  function resetButton(id) {
    const button = make('button', '이 탭 초기화', 'of-tab-reset link'); button.type = 'button'; button.id = id;
    button.onclick = () => openReset(currentTab());
    return button;
  }

  // A small "이 탭 초기화" next to each tab's title (the 더보기 item does the same).
  function placeResetButtons() {
    const d = doc(); if (!d) return;
    for (const [title, id] of [[d.getElementById('of-title'), 'of-tab-reset'], [d.querySelector('#of-links-options>h2'), 'of-links-tab-reset']]) {
      if (!title || d.getElementById(id) || title.parentElement?.classList.contains('of-tab-head')) continue;
      const head = make('div', undefined, 'of-tab-head'); title.before(head); head.append(title, resetButton(id));
    }
    syncMenu();
  }

  const api = Object.freeze({model, register, touch, adjusted, undo, openReset, applyPath, chooseFolder, canChoose, syncMenu, resetButton, placeResetButtons, entry:tab => entries[tab] || null});
  if (typeof module === 'object' && module.exports) module.exports = api;
  else {
    root.OmniForgeStepCommon = api;
    root.document?.addEventListener?.('omniforge:tab-changed', event => { syncMenu(); const tab = event.detail?.tab; if (!adapters[tab]) return; const p = paths[adapters[tab].pathKey || tab]; if (p) { p.input.value = safeCapture(tab)?.folder || ''; say(p, ''); } touch(tab); });
    root.document?.addEventListener?.('omniforge:workspace-rendered', () => syncMenu());
    if (root.document?.readyState === 'complete') placeResetButtons(); else root.document?.addEventListener?.('DOMContentLoaded', placeResetButtons);
  }
})(globalThis);

/* Document risk grades (2026-10-21): wording for 구조 정리 (links and the AI request text), and the folder grade picker
 * in card ① (also in the MD/privacy cards and, for the result folder, conversion card ③). Grades are decided and enforced by the server (document_grades.py); this only shows them
 * and saves a folder's grade to app state. Notes: front matter "등급: 1" overrides the folder; no grade is 2. */
(function (root) {
  'use strict';
  const NAMES = {1:'1등급 · 식별 원본', 2:'2등급 · 민감', 3:'3등급 · 일반'};
  const MEANING = {1:'AI 요청문에 넣지 않고, 다른 노트에서 링크하지 않아요.', 2:'AI 요청문에 넣지 않아요. 링크는 2·3등급 노트로만 걸어요.', 3:'AI 요청문에 번호·가린 제목·목차를 넣을 수 있어요. 본문은 넣지 않아요.'};
  const short = grade => [1, 2, 3].includes(grade) ? grade + '등급' : '등급 미확인';
  const name = grade => NAMES[grade] || '등급 미확인';
  function source(item) {
    if (!item) return '';
    if (item.grade_source === 'note' || item.source === 'note') return '노트 머리말';
    if (item.grade_source === 'folder' || item.source === 'folder') return '폴더 지정';
    if (item.grade_source === 'default' || item.source === 'default') return '기본값';
    return '확인 못 함';
  }
  // Why a link was left out (structure_jobs grade_excluded / grade_violations reasons).
  const RULES = {TARGET_GRADE_1:'1등급 노트로 가는 링크', SOURCE_GRADE_1:'1등급 노트에 더하는 링크', LOWER_GRADE_TARGET:'덜 민감한 노트에서 더 민감한 노트로 가는 링크'};
  const rule = reason => RULES[reason] || '등급 규칙에 맞지 않는 링크';
  function make(doc, tag, text, cls) { const n = doc.createElement(tag); if (text !== undefined) n.textContent = String(text); if (cls) n.className = cls; return n; }
  function badge(doc, grade, extra) { const b = make(doc, 'span', short(grade) + (extra ? ' · ' + extra : ''), 'of-grade-badge'); b.dataset.grade = String(grade ?? ''); b.title = name(grade); return b; }

  // Folder grade picker for card ①. `api(action, body)` is OmniForgeWorkspaceTools.api.
  function picker(doc, {id, api, readable, onChange}) {
    const box = make(doc, 'details', undefined, 'of-step-more of-grade-box'), summary = make(doc, 'summary'), body = make(doc, 'div', undefined, 'of-grade-body'), status = make(doc, 'p', '', 'of-step-hint');
    box.id = id; summary.id = id + '-summary'; status.id = id + '-status'; status.setAttribute('role', 'status'); box.append(summary, body);
    let path = '', view = null, ticket = 0, saving = false;
    const select = (value, effective, label) => {
      const s = make(doc, 'select'); s.setAttribute('aria-label', label);
      const option = (text, value) => { const o = make(doc, 'option', text); o.value = value; return o; };
      s.append(option('따로 정하지 않음 (지금 ' + short(effective) + ')', ''));
      for (const g of [1, 2, 3]) s.append(option(NAMES[g], String(g)));
      s.value = value ? String(value) : ''; return s;
    };
    async function save(target, value) {
      if (saving) return; saving = true; status.textContent = '저장하고 있어요…'; paint();
      try { await api('grades/folders-save', {path:target, grade:value ? Number(value) : null}); status.textContent = '저장했어요. 이 폴더의 노트에 바로 적용돼요.'; await load(path, true); onChange?.(); }
      catch (error) { status.textContent = readable ? readable(error) : '등급을 저장하지 못했어요.'; }
      finally { saving = false; paint(); }
    }
    function paint() {
      // The fold stays in place without a folder, so a button below it never moves under the pointer.
      if (!path) { summary.textContent = '문서 위험 등급 · 폴더를 고르면 정할 수 있어요'; body.replaceChildren(make(doc, 'small', '정하지 않은 노트는 2등급(민감)으로 봐요. 1·2등급 노트는 AI 요청문에 넣지 않아요.', 'of-step-hint')); return; }
      summary.textContent = view ? '문서 위험 등급 · 이 폴더 ' + short(view.effective) + (view.grade ? '' : view.source === 'folder' ? ' (상위 폴더 지정)' : ' (기본)') : '문서 위험 등급 · 확인 중…';
      body.replaceChildren();
      if (!view) { body.append(status); return; }
      const own = make(doc, 'label', undefined, 'of-grade-row'), ownSelect = select(view.grade, view.effective, '이 폴더 등급');
      ownSelect.id = id + '-folder'; ownSelect.disabled = saving; ownSelect.onchange = () => save(view.path, ownSelect.value);
      own.append(make(doc, 'span', '이 폴더'), ownSelect); body.append(own, make(doc, 'small', MEANING[view.effective] || '', 'of-step-hint'));
      if ((view.subfolders || []).length) {
        const list = make(doc, 'div', undefined, 'of-grade-subfolders'); list.id = id + '-subfolders';
        list.append(make(doc, 'strong', '하위 폴더 ' + view.subfolder_count + '개' + (view.subfolder_count > view.subfolders.length ? ' (앞 ' + view.subfolders.length + '개)' : '')));
        for (const sub of view.subfolders) {
          const row = make(doc, 'label', undefined, 'of-grade-row'), s = select(sub.grade, sub.effective, sub.name + ' 폴더 등급');
          s.disabled = saving; s.onchange = () => save(sub.path, s.value); row.append(make(doc, 'span', sub.name), s); list.append(row);
        }
        body.append(list);
      }
      if (view.deeper_count) body.append(make(doc, 'small', '더 아래 폴더에 따로 정한 등급 ' + view.deeper_count + '개가 있어요.', 'of-step-hint'));
      body.append(make(doc, 'small', '노트 머리말에 등급: 1 처럼 적으면 그 노트만 따로 정해요. 정하지 않은 노트는 2등급으로 봐요.', 'of-step-hint'), status);
    }
    async function load(next, keepStatus) {
      path = String(next || ''); const mine = ++ticket; if (!keepStatus) status.textContent = '';
      if (!path) { view = null; paint(); return; }
      view = view && view.path === path ? view : null; paint();
      try { const value = await api('grades/folders', {path}); if (mine === ticket) view = value; }
      catch (error) { if (mine === ticket) { view = null; status.textContent = readable ? readable(error) : '등급을 확인하지 못했어요.'; } }
      if (mine === ticket) paint();
    }
    paint();
    return {box, load, get path() { return path; }, get view() { return view; }};
  }

  root.OmniForgeGrades = Object.freeze({NAMES, MEANING, short, name, source, rule, badge, picker});
})(globalThis);
