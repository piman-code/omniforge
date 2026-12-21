/* Screen-wide helpers for the six tabs (2026-10-21): text size, keyboard shortcuts, a short first-use guide per tab,
 * the three-step flow line (2026-11-03),
 * a fix button next to known errors, and folder drop in every tab. `model` holds the pure decisions and wording
 * (node tests); the rest wires them to the page. Nothing here writes files: a shortcut clicks only the button a
 * mouse would and never one that is hard to undo, a fix button only opens a picker or dialog or remakes a preview,
 * and a dropped path goes through the server's folder check (step_common.js) or the tab's own folder handler. */
(function (root) {
  'use strict';
  const TABS = {vault:'문서를 노트로 바꾸기', mask:'개인정보 가리기', links:'노트끼리 잇기', convert:'문서 변환'};

  // ---- 13. The three-step flow (2026-11-03): ① 문서를 노트로 바꾸기 → ② 개인정보 가리기 → ③ 노트끼리 잇기. The other tabs are
  // tools beside it. Only the order, the names and a "1/3 · 다음 단계 →" line change; tab keys, routes and saved records stay.
  // 2단위: 문서 변환 (key `convert`) is no tab of its own any more but the folded "볼트 없이 변환만 하기"
  // area inside ①; its key, route and saved records stay, and the flow line keeps showing ① while it is open.
  // 4단위: MD 일괄 정리 (key `md`) is no tab of its own any more: its find/replace/delete rules are the "내가 정한 문구"
  // group inside ② 개인정보 가리기. The key, its routes (/md-batch) and saved records stay and open ②.
  const FLOW = Object.freeze(['vault', 'mask', 'links']), TOOLS = Object.freeze([]), ADVANCED = Object.freeze({convert:'vault'}), ALIASES = Object.freeze({md:'mask'}), MARKS = Object.freeze(['①', '②', '③']);
  const stepOf = tab => ADVANCED[tab] || ALIASES[tab] || tab;
  const tabLabel = tab => FLOW.includes(stepOf(tab)) ? MARKS[FLOW.indexOf(stepOf(tab))] + ' ' + TABS[stepOf(tab)] : (TABS[tab] || '');
  // {step, total, count:'1/3', name, next:{tab,label}|null} for a step tab (or the 고급 area inside one); null for a tool tab or an unknown key.
  function flowStep(tab) {
    const i = FLOW.indexOf(stepOf(tab));
    if (i < 0) return null;
    const next = FLOW[i + 1];
    return {step:i + 1, total:FLOW.length, count:(i + 1) + '/' + FLOW.length, name:TABS[FLOW[i]], next:next ? {tab:next, label:tabLabel(next)} : null};
  }
  // The one line beside the folded 고급 header: what the conversion inside it is doing. null when there is nothing to say
  // (idle, finished): the folded header then shows only its own name. `queue` is the conversion queue the workspace publishes.
  function advancedState(queue, canResume) {
    const int = v => Number.isFinite(Number(v)) ? Math.max(0, Math.trunc(Number(v))) : 0, c = queue?.counts || {};
    const done = int(c.completed) + int(c.reused), total = int(queue?.total);
    if (queue?.worker_active) return {tone:'info', text:'문서 변환 진행 중 · 처리 ' + done.toLocaleString() + ' / ' + total.toLocaleString() + '개 · 끝날 때까지 볼트 저장은 시작할 수 없어요'};
    if (queue?.state === 'stopped' && queue.resume_allowed !== true) return {tone:'warn', text:'문서 변환이 보호를 위해 멈췄어요 · 열어서 원인을 확인하세요'};
    if (canResume) return {tone:'warn', text:'멈춘 문서 변환이 있어요 · 열어서 이어할 수 있어요'};
    return null;
  }

  // ---- 7. Text size: the whole app scales together (letters and spacing). Stored with the day/night choice.
  const SIZES = Object.freeze({small:{label:'작게', zoom:0.9}, normal:{label:'보통', zoom:1}, large:{label:'크게', zoom:1.15}});
  const sizeOf = value => Object.hasOwn(SIZES, value) ? value : 'normal';

  // ---- 8. Shortcuts. ⌘Enter presses the current step's strong button only when that button is safe to repeat:
  // moving to the next card, choosing a folder, looking or checking. Writing to originals, saving, sending out,
  // undoing applied changes and unknown labels stay mouse-only, so a confirmation tick can never be skipped.
  const SAFE_END = /(보기|확인|고르기|폴더 선택|찾기|만들기|열기|변환하기|분석)$/;
  const RISKY = /원본|사본|전송|대체|삭제|덮어|보내기|저장|적용하기|에 적용|되돌리기|재시도|이어서|멈추|중단/;
  const buttonLabel = text => String(text ?? '').replace(/\s+/g, ' ').trim().replace(/\s*\([^()]*\)$/, '').trim();
  function shortcutSafe(text, never) {
    const label = buttonLabel(text);
    if (never || !label) return false;
    if (/^다음\s*:/.test(label)) return !/원본|전송|대체|삭제|덮어/.test(label);
    return SAFE_END.test(label) && !RISKY.test(label);
  }
  // ctx: {typing, open}. Returns what the key means here, or null to leave it to the page / text field.
  function shortcutAction(event, ctx = {}) {
    if (!event || event.isComposing || event.keyCode === 229) return null;
    const mod = !!(event.metaKey || event.ctrlKey), key = String(event.key || '');
    if (key === 'Escape') return !mod && ctx.open ? 'close' : null;
    if (!mod || event.altKey || event.shiftKey) return null;
    if (key === 'Enter') return ctx.open ? 'blocked' : 'primary';
    if (key.toLowerCase() === 'z') return ctx.typing || ctx.open ? null : 'undo';
    return null;
  }
  const SHORTCUTS = Object.freeze([
    ['⌘ Enter', '지금 단계의 강조된 버튼 누르기', '원본 적용·사본 저장·AI로 보내기처럼 되돌리기 어려운 버튼은 누르지 않고 그 버튼으로 옮겨만 줘요. 확인 체크 뒤 직접 누르세요.'],
    ['⌘ Z', '방금 바꾼 단계 되돌리기', '폴더 변경이나 이 탭 초기화를 되돌려요. 글자를 입력하는 중이면 글자 되돌리기가 먼저예요.'],
    ['Esc', '열린 창 닫기', '안내·대화상자·더보기 메뉴를 닫아요.']]);

  // ---- 9. First-use guide: up to three cards per tab, the same ①②③ as the step cards.
  const GUIDES = Object.freeze({
    vault:[['두 폴더 고르기','1/3 단계예요. 원본 문서 폴더와 볼트 폴더를 고르면 미리보기까지 저절로 만들어져요.'],['미리보기 확인','새 문서·이미 있는 문서를 나눠 봐요. 확인이 필요한 폴더 연결만 2단계에서 저장해요.'],['볼트에 저장','고른 문서만 MD 노트로 새로 저장해요. 원본은 안 바꿔요. 마지막 카드 ⑤에서 그림·첨부를 모아요. 다음은 ② 개인정보 가리기예요.']],
    mask:[['폴더 고르기','2/3 단계예요. 개인정보를 가릴 MD 폴더(보통 볼트)를 고르세요. 끌어다 놓아도 돼요.'],['가릴 것 확인','자동으로 가릴 것과 내가 정한 바꿀 문구를 고르고 미리보기로 바뀔 곳을 확인해요.'],['적용','사본으로 저장하거나, 확인 체크를 한 뒤 원본을 바꿔요. 백업을 남겨요. 다음은 ③ 노트끼리 잇기예요.']],
    links:[['폴더 고르기','3/3 단계예요. 연결을 정리할 노트 폴더를 고르세요. 끌어다 놓아도 돼요.'],['연결 후보 확인','함께 묶을 노트 후보와 끊긴 그림 링크를 찾아 하나씩 확인해요.'],['적용','확인한 것만 사본에 적용하거나, 확인 체크 뒤 원본에 적용해요. 되돌리기 기록을 남겨요. 여기서 흐름이 끝나요.']],
    convert:[['폴더 고르기','① 아래 ‘볼트 없이 변환만 하기’예요. 볼트에 넣지 않고 변환 결과만 따로 둘 때 써요. 폴더를 고르거나 끌어다 놓으세요.'],['변환할 문서 확인','변환할 문서를 고르고 이름·순서 설정을 확인해요.'],['변환하기','원본은 그대로 두고 ‘변환 결과’ 폴더에 MD를 새로 만들어요.']]});
  const guideFor = tab => (GUIDES[tab] || []).slice(0, 3).map(([title, text], i) => ({step:i + 1, title, text}));
  // Shown once per tab per app start until "다시 보지 않기". Automated browsers skip it unless a test asks for it.
  function guideAuto(tab, {hidden = [], shown = [], automated = false, forced = false} = {}) {
    if (!GUIDES[tab] || hidden.includes(tab) || shown.includes(tab)) return false;
    return forced || !automated;
  }

  // ---- 10. Error → next step. One table: codes (exact or pattern) to one of four actions that only call
  // existing buttons. Remaking a preview reads files; choosing a folder or opening a dialog changes nothing; the
  // attachment-base fix only empties that screen setting (= the chosen folder) and looks for candidates again.
  const ACTIONS = Object.freeze({
    preview:{label:'미리보기 다시 만들기'}, folder:{label:'폴더 다시 고르기'}, recovery:{label:'되돌리기 기록 열기'},
    dependency:{label:'첨부 기준 폴더를 이 폴더로 맞추기'}});
  const FIXES = Object.freeze([
    {action:'dependency', codes:['NOTE_OPERATIONS_DEPENDENCY_ROOT_NOT_ANCESTOR','DEPENDENCY_ROOT_NOT_ANCESTOR']},
    {action:'preview', codes:['MD_BATCH_SOURCE_CHANGED','MD_BATCH_PREVIEW_STALE','WORKSPACE_DOCUMENT_CHANGED','WORKSPACE_GENERATION_CHANGED','LIBRARY_NOTE_CHANGED','MD_SOURCE_DEPENDENCY_CHANGED'],
      pattern:/^(NOTE_OPERATIONS_)?[A-Z_]*(SOURCE_CHANGED|PREVIEW_STALE|PLAN_STALE|PREVIEW_CHANGED)$/},
    {action:'folder', codes:['INVALID_DIRECTORY_PATH','INPUT_DIRECTORY_NOT_FOUND','WORKSPACE_ROOT_MISSING','FOLDER_INVALID','ABSOLUTE_DIRECTORY_PATH_REQUIRED','RESULT_FOLDER_MISSING'],
      pattern:/^[A-Z_]*(DIRECTORY_NOT_FOUND|ROOT_NOT_FOUND|FOLDER_NOT_FOUND|NOT_A_DIRECTORY)$/},
    {action:'recovery', codes:['RECOVERY_REQUIRED','RECOVERY_ROLLBACK_PENDING'], pattern:/^NOTE_OPERATIONS_RECOVERY_(REQUIRED|ROLLBACK_PENDING)$/}]);
  function fixFor(code) {
    const value = String(code ?? '');
    if (!/^[A-Z][A-Z0-9_]{1,119}$/.test(value)) return null;
    for (const fix of FIXES) if (fix.codes.includes(value) || fix.pattern?.test(value)) return fix.action;
    return null;
  }

  // ---- 12. Drop: a whole local path from a file:// link or plain text; a file asks before using its folder.
  function dropPath(text) {
    let value = String(text ?? '').split(/\r?\n/).map(s => s.trim()).find(s => s && !s.startsWith('#')) || '';
    if (/^file:/i.test(value)) {
      try { const url = new URL(value); if (url.hostname && url.hostname !== 'localhost') return null; value = decodeURIComponent(url.pathname); } catch (_) { return null; }
    }
    if (!value.startsWith('/') || /[\0\r\n]/.test(value)) return null;
    return value.length > 1 ? value.replace(/\/+$/, '') : value;
  }
  const parentOf = path => { const parts = String(path || '').split('/').filter(Boolean); parts.pop(); return '/' + parts.join('/'); };
  const nameOf = path => String(path || '').split('/').filter(Boolean).at(-1) || String(path || '');
  // slot: ① 문서를 노트로 바꾸기에서 놓은 칸('source'·'target'). 폴더 칸이 둘이라 어느 칸에 넣을지 물음에 적는다.
  // only: 개인정보 가리기에 노트(.md)를 놓았을 때. 그 폴더를 열되 놓은 노트만 고른 채로 시작한다.
  function fileQuestion(fileName, folder, slot, only) {
    if (only) return {title:'이 노트만 가릴까요?', line:'‘' + fileName + '’은(는) 폴더가 아니라 노트 파일이에요.', ask:'들어 있는 폴더 ‘' + nameOf(folder) + '’를 ① 폴더로 쓰고, 이 노트만 고른 채로 열까요? 다른 노트는 목록에서 더 고를 수 있어요.', yes:'이 노트만 고르기', no:'취소'};
    const where = slot === 'source' ? '원본 폴더 칸에 넣을까요?' : slot === 'target' ? '볼트 폴더 칸에 넣을까요?' : '이 탭의 ① 폴더로 쓸까요?';
    return {title:'이 파일이 든 폴더를 쓸까요?', line:'‘' + fileName + '’은(는) 폴더가 아니라 파일이에요.', ask:'들어 있는 폴더 ‘' + nameOf(folder) + '’를 ' + where, yes:'이 폴더 쓰기', no:'취소'};
  }

  const model = Object.freeze({TABS, FLOW, TOOLS, ADVANCED, ALIASES, MARKS, tabLabel, stepOf, flowStep, advancedState, SIZES, sizeOf, buttonLabel, shortcutSafe, shortcutAction, SHORTCUTS, GUIDES, guideFor, guideAuto, ACTIONS, FIXES, fixFor, dropPath, parentOf, nameOf, fileQuestion});
  if (typeof module === 'object' && module.exports) { module.exports = {model}; return; }

  // =================================================================== page wiring
  const doc = root.document, $ = id => doc.getElementById(id), app = $('of-draft');
  if (!app) { root.OmniForgeUxShell = {model}; return; }
  const make = (tag, text, cls) => { const el = doc.createElement(tag); if (text !== undefined) el.textContent = text; if (cls) el.className = cls; return el; };
  const tools = () => root.OmniForgeWorkspaceTools;
  const steps = () => root.OmniForgeStepCommon;
  const currentTab = () => tools()?.snapshot?.().tab || 'convert';
  const visible = el => !!el && el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
  const store = {get(key) { try { return localStorage.getItem(key); } catch (_) { return null; } }, set(key, value) { try { localStorage.setItem(key, value); return true; } catch (_) { return false; } }};

  // A short line at the bottom of the window for shortcut and drop feedback.
  const toast = make('div', undefined, 'of-ux-toast'); toast.id = 'of-ux-toast'; toast.setAttribute('role', 'status'); toast.setAttribute('aria-live', 'polite'); toast.hidden = true; app.append(toast);
  let toastTimer = 0;
  function say(text) { toast.textContent = text; toast.hidden = !text; clearTimeout(toastTimer); if (text) toastTimer = setTimeout(() => { toast.hidden = true; }, 5000); }

  // ---- 7. text size
  let size = sizeOf(store.get('omniforge-text-size')), sizeEpoch = 0, tokenPromise;
  const sizeGroup = make('div', undefined, 'of-text-sizes'), sizeStatus = make('small');
  sizeGroup.id = 'of-text-sizes'; sizeGroup.setAttribute('role', 'group'); sizeGroup.setAttribute('aria-label', '글자 크기'); sizeStatus.id = 'of-text-size-status'; sizeStatus.setAttribute('role', 'status');
  sizeGroup.append(make('span', '글자'));
  const sizeButtons = Object.entries(SIZES).map(([value, s]) => { const b = make('button', s.label); b.type = 'button'; b.dataset.textSize = value; b.id = 'of-text-size-' + value; b.onclick = () => chooseSize(value); sizeGroup.append(b); return b; });
  sizeGroup.append(sizeStatus);
  function applySize() {
    doc.documentElement.dataset.textSize = size;
    for (const b of sizeButtons) b.setAttribute('aria-pressed', String(b.dataset.textSize === size));
    root.dispatchEvent(new Event('resize'));
  }
  const session = () => tokenPromise || (tokenPromise = fetch('/api/session', {credentials:'same-origin'}).then(async r => { if (!r.ok) throw Error('SESSION_UNAVAILABLE'); return (await r.json()).token; }));
  function chooseSize(value) {
    size = sizeOf(value); const own = ++sizeEpoch; applySize(); store.set('omniforge-text-size', size); sizeStatus.textContent = '저장 중…';
    session().then(token => fetch('/api/ui/appearance', {method:'POST', credentials:'same-origin', headers:{'Content-Type':'application/json', 'X-Omniforge-Token':token}, body:JSON.stringify({text_size:size})}))
      .then(async r => { if (!r.ok) throw Error('APPEARANCE_SAVE_FAILED'); const v = await r.json(); if (v.text_size !== size) throw Error('APPEARANCE_SAVE_FAILED'); if (own === sizeEpoch) sizeStatus.textContent = '저장됨'; })
      .catch(() => { if (own === sizeEpoch) sizeStatus.textContent = '저장 실패 · 이 창에만 적용'; });
  }
  applySize();
  const firstSize = sizeEpoch;
  // The app's web view forgets browser storage at every launch; the server file also says which guides were seen.
  const savedGuides = fetch('/api/ui/appearance', {credentials:'same-origin'}).then(async r => { if (!r.ok) return []; const v = await r.json(); if (firstSize === sizeEpoch && Object.hasOwn(SIZES, v?.text_size) && v.text_size !== size) { size = v.text_size; store.set('omniforge-text-size', size); applySize(); } return Array.isArray(v?.guides_seen) ? v.guides_seen : []; }).catch(() => []);

  // ---- 13. "지금 하는 일" line under the header (2026-11-15; was the flow line "1/3 단계 · 원본→볼트 동기화 · 다음 단계 →").
  // One line says where the user is and what is running: [지금/멈춤/다음/끝] · 1/3 단계 탭 이름 · in ① the five cards as dots
  // (a click goes to that card) · "n/5 카드" · the running job with its numbers · its buttons · a bar · one detail line, and a
  // "함께" line when another job runs too. It replaces the separate progress line (#of-global-progress, still filled by
  // ui_product.js and hidden here). It only repeats what other parts already publish (omniforge:now-job, vault-sync-step,
  // batch-status, tab-changed): no polling, and its buttons call the same functions the cards and the old line called.
  const CARDS = ['두 폴더 고르기', '폴더 연결 확인', '미리보기', '볼트에 저장', '볼트 정리하기'];
  const flowLine = make('section', undefined, 'of-flow-step of-now'), flowCount = make('strong'), flowName = make('span'), flowNext = make('button', undefined, 'link'), flowEnd = make('span');
  flowLine.id = 'of-flow-step'; flowLine.setAttribute('aria-label', '지금 하는 일'); flowLine.setAttribute('aria-live', 'polite'); flowLine.hidden = true;
  flowCount.id = 'of-flow-step-count'; flowName.id = 'of-flow-step-name'; flowNext.id = 'of-flow-step-next'; flowNext.type = 'button'; flowEnd.id = 'of-flow-step-end'; flowEnd.textContent = '마지막 단계 · 여기서 흐름이 끝나요';
  const nowRow = make('div', undefined, 'of-now-line'), nowChip = make('span', '', 'of-now-chip'), nowWhere = make('span', undefined, 'of-now-where'), nowDots = make('span', undefined, 'of-now-dots');
  const nowStep = make('span', '', 'of-now-step'), nowWhat = make('span', '', 'of-now-what'), nowActions = make('span', undefined, 'of-now-actions');
  const nowBar = make('div', undefined, 'of-now-bar'), nowFill = make('i'), nowDetail = make('small', '', 'of-now-detail'), nowAlso = make('div', undefined, 'of-now-also');
  nowChip.id = 'of-now-chip'; nowDots.id = 'of-now-dots'; nowStep.id = 'of-now-step'; nowWhat.id = 'of-now-what'; nowActions.id = 'of-now-actions'; nowBar.id = 'of-now-bar'; nowDetail.id = 'of-now-detail'; nowAlso.id = 'of-now-also';
  nowDots.setAttribute('aria-label', '① 안의 다섯 단계'); nowBar.setAttribute('role', 'progressbar'); nowBar.setAttribute('aria-valuemin', '0'); nowBar.setAttribute('aria-valuemax', '100'); nowBar.append(nowFill);
  nowWhere.append(flowCount, flowName); nowRow.append(nowChip, nowWhere, nowDots, nowStep, nowWhat, nowActions, flowNext, flowEnd);
  flowLine.append(nowRow, nowBar, nowDetail, nowAlso);
  (app.querySelector(':scope>.of-top') || app.firstElementChild)?.after(flowLine);
  const globalProgress = $('of-global-progress'); if (globalProgress) globalProgress.dataset.now = 'on';
  const now = {tab:currentTab(), vault:null, convert:null, step:null, batches:{}};
  const vaultApi = () => root.OmniForgeVaultSync;
  const toVault = () => { if (stepOf(currentTab()) !== 'vault') $('of-tab-vault')?.click(); };
  const nowButton = (text, onclick, primary) => { const b = make('button', text, primary ? 'primary' : undefined); b.type = 'button'; b.onclick = onclick; return b; };
  const pct = (done, total) => total > 0 ? Math.min(100, Math.round(done / total * 100)) : 0;
  const fmt = v => (Number(v) || 0).toLocaleString('ko-KR');
  // The one thing to show first: a vault save (running, stopped or just finished), then a document conversion, then what ① is
  // doing on its own (the ⑤ tidy preview, the ③ preview), then the next button of ①. Everything else running goes to "함께".
  function nowModel() {
    const tab = now.tab, s = flowStep(tab), inVault = stepOf(tab) === 'vault', v = now.vault, c = now.convert, st = now.step;
    const busy = Object.values(now.batches).filter(b => b?.locked).map(b => ({text:tabLabel(b.tab) + ' · 작업 진행 중', tab:b.tab}));
    let m = null;
    if (v?.shown) {
      const tone = v.active ? 'run' : v.resumable ? 'warn' : v.tone === 'good' ? 'good' : 'warn';
      const actions = [];
      // On another tab the line says whose job this is: read under "2/3 단계 개인정보 가리기", a bare [이어하기] looked like that tab's own.
      const own = inVault ? '' : '① ';
      if (v.canResume) actions.push(nowButton(inVault ? '이어하기' : '① 볼트 저장 이어하기', () => { toVault(); vaultApi()?.resume?.(); }, true));
      actions.push(nowButton(own + (v.active ? '저장 카드 보기' : '결과 보기'), () => { toVault(); vaultApi()?.go?.(4); }));
      if (v.canStop) actions.push(nowButton(inVault ? '멈추기' : '① 볼트 저장 멈추기', () => vaultApi()?.stop?.()));
      m = {tone, chip:{run:'지금', warn:'멈춤', good:'끝'}[tone], step:v.active || v.resumable ? 4 : 0, what:(inVault ? '' : '① 볼트 저장 · ') + v.label + ' · ' + String(v.count || '').replace(/^MD로 바꾼 문서 /, ''), percent:v.percent, detail:inVault ? v.detail : String(v.detail || '').replace('[이어하기]', '[① 볼트 저장 이어하기]'), actions};
    } else if (c?.shown) {
      const actions = [];
      const own = inVault ? '' : '문서 변환 ';
      if (c.canResume) actions.push(nowButton(own + '이어하기', () => $('of-global-resume')?.click(), true));
      if (c.canStop) actions.push(nowButton(own + '멈추기', () => $('of-global-stop')?.click()));
      m = {tone:c.active ? 'run' : 'warn', chip:c.active ? '지금' : '멈춤', what:'문서 변환 · ' + c.label + ' · ' + c.count, percent:c.percent, detail:c.detail, actions};
    } else if (inVault && st?.tidy) {
      const t = st.tidy, what = t.stopping ? '그만두는 중이에요' : t.phase === 'notes' ? '노트에서 링크를 찾는 중 · ' + fmt(t.done) + ' / ' + fmt(t.total) + '개' : t.phase === 'plan' ? '옮길 곳을 정하는 중이에요' : '볼트의 파일 목록을 만드는 중이에요';
      m = {tone:'run', chip:'지금', step:5, what, percent:t.phase === 'plan' ? 100 : pct(t.done, t.total), detail:'읽기만 해요. 파일은 바뀌지 않아요.',
        actions:[nowButton('정리 카드 보기', () => vaultApi()?.go?.(5)), ...(t.stopping ? [] : [nowButton('그만두기', () => vaultApi()?.tidyCancel?.())])]};
    } else if (inVault && st?.preview) {
      m = {tone:'run', chip:'지금', step:3, what:st.preview.stopping ? '그만두는 중이에요' : '원본 지문 확인 중 · ' + fmt(st.preview.done) + ' / ' + fmt(st.preview.total) + '개', percent:pct(st.preview.done, st.preview.total),
        detail:'읽기만 해요. 파일은 바뀌지 않아요.',
        actions:[nowButton('미리보기 카드 보기', () => vaultApi()?.go?.(3)), ...(st.preview.stoppable && !st.preview.stopping ? [nowButton('그만두기', () => vaultApi()?.previewCancel?.())] : [])]};
    } else if (inVault && st?.next) {
      m = {tone:'idle', chip:'다음', step:st.step, what:'다음에 누를 곳: ' + st.next.label, actions:[nowButton(st.next.label, () => vaultApi()?.next?.(), true)]};
    }
    if (m && !inVault) m.step = 0;
    if (m && inVault && !m.step) m.step = st?.step || 0;
    if (!m && inVault && st) m = {tone:'', chip:'', step:st.step, what:'', actions:[]};
    if (m) m.also = (v?.shown && c?.shown && c.active ? [{text:'문서 변환 · ' + c.count, tab:'convert'}] : []).concat(busy);
    return {s, inVault, m: m || (busy.length ? {tone:'run', chip:'지금', what:busy[0].text, actions:[nowButton('보기', () => $('of-tab-' + busy[0].tab)?.click())], also:busy.slice(1)} : null)};
  }
  let dotsSeen = null;
  function paintFlow(tab) {
    if (tab !== undefined) now.tab = tab;
    const {s, inVault, m} = nowModel(), st = now.step;
    flowLine.hidden = !s && !m; if (flowLine.hidden) return;
    flowLine.dataset.tone = m?.tone || '';
    // 숫자는 카드에만(2026-12-04): 위쪽 줄은 탭 이름·점·카드 이름으로만 위치를 말한다. 탭 번호는 탭의 ①②③이, 카드 번호는 카드가 보인다.
    flowCount.textContent = ''; flowCount.hidden = true; flowName.textContent = s ? s.name : (TABS[now.tab] || '');
    nowChip.hidden = !m?.chip; nowChip.textContent = m?.chip || '';
    nowDots.hidden = !inVault; nowDots.replaceChildren();
    const doneNow = inVault ? (st?.done || []).filter(k => k >= 1 && k <= 5) : [];
    if (inVault) CARDS.forEach((name, i) => { const k = i + 1, done = doneNow.includes(k), b = make('button', done ? '✓' : ''); b.type = 'button'; b.title = name + ' 카드로 가기'; b.setAttribute('aria-label', name + (done ? ' (끝남)' : '') + ' 카드로 가기');
      b.dataset.done = String(done); if (done && dotsSeen && !dotsSeen.includes(k)) b.dataset.justDone = 'true'; if (m?.step === k) b.setAttribute('aria-current', 'step'); b.onclick = () => vaultApi()?.go?.(k); nowDots.append(b); });
    if (inVault) dotsSeen = doneNow;   // 방금 끝난 점만 한 번 채워지는 연출을 받는다(처음 그릴 때는 없음)
    nowStep.hidden = !inVault || !m?.step; nowStep.textContent = m?.step ? CARDS[m.step - 1] : '';
    nowWhat.hidden = !m?.what; nowWhat.textContent = m?.what || '';
    nowActions.replaceChildren(...(m?.actions || []));
    const running = !!m && ['run', 'warn', 'good'].includes(m.tone) && Number.isFinite(m.percent);
    nowBar.hidden = !running; nowFill.style.width = (running ? m.percent : 0) + '%'; nowBar.setAttribute('aria-valuenow', String(running ? m.percent : 0));
    nowDetail.hidden = !m?.detail; nowDetail.textContent = m?.detail || ''; nowDetail.title = m?.detail || '';
    nowAlso.replaceChildren(); nowAlso.hidden = !m?.also?.length;
    for (const a of m?.also || []) nowAlso.append(make('span', '함께', 'of-now-chip'), make('span', a.text), make('small', '두 작업이 같이 돌면 둘 다 느려져요.'), nowButton('보기', () => $('of-tab-' + a.tab)?.click()));
    // "다음 단계 →" stays for the flow tabs while nothing waits on a button of this line.
    const quiet = !m || !m.actions?.length || m.tone === 'good';
    flowNext.hidden = !s?.next || !quiet; flowEnd.hidden = !s || !!s.next || !quiet;
    if (s?.next) { flowNext.textContent = '다음 단계 → ' + s.next.label; flowNext.onclick = () => $('of-tab-' + s.next.tab)?.click(); }
  }
  doc.addEventListener('omniforge:now-job', event => { const d = event.detail; if (d?.kind === 'vault' || d?.kind === 'convert') { now[d.kind] = d; paintFlow(); } });
  doc.addEventListener('omniforge:vault-sync-step', event => { now.step = event.detail || null; paintFlow(); });
  doc.addEventListener('omniforge:batch-status', event => { const d = event.detail; if (d?.tab) { now.batches[d.tab] = d; paintFlow(); } });
  paintFlow(currentTab());
  // 2단위: the state line beside the folded 고급 header inside ①. It only repeats what the workspace already publishes
  // (omniforge:workspace-status / queue-status), so this adds no polling and never starts or stops anything.
  const advancedLine = $('of-convert-advanced-state');
  let advancedQueue = null, advancedResume = false;
  function paintAdvanced() {
    if (!advancedLine) return;
    const s = advancedState(advancedQueue, advancedResume);
    advancedLine.hidden = !s; advancedLine.textContent = s ? s.text : '';
    if (s) advancedLine.dataset.tone = s.tone; else delete advancedLine.dataset.tone;
  }
  doc.addEventListener('omniforge:workspace-status', event => { const d = event.detail; if (!d || !('queue' in d)) return; advancedQueue = d.queue; advancedResume = !!d.canResume; paintAdvanced(); });
  doc.addEventListener('omniforge:queue-status', event => { if (event.detail) advancedQueue = event.detail; paintAdvanced(); });

  // ---- 9. guide
  const guide = make('div', undefined, 'of-guide'), card = make('section', undefined, 'of-guide-card');
  guide.id = 'of-guide'; guide.hidden = true; card.setAttribute('role', 'dialog'); card.setAttribute('aria-modal', 'true'); card.setAttribute('aria-labelledby', 'of-guide-title');
  const gHead = make('header'), gCount = make('small'), gClose = make('button', '닫기'), gStep = make('div', undefined, 'of-guide-step'), gNum = make('span', '', 'of-guide-num'), gTitle = make('h3'), gText = make('p'), gDots = make('div', undefined, 'of-guide-dots'), gFoot = make('footer'), gNever = make('button', '다시 보지 않기', 'link'), gPrev = make('button', '이전'), gNext = make('button', '다음', 'primary');
  gTitle.id = 'of-guide-title'; gCount.id = 'of-guide-count'; gClose.id = 'of-guide-close'; gNever.id = 'of-guide-never'; gPrev.id = 'of-guide-prev'; gNext.id = 'of-guide-next'; gText.id = 'of-guide-text';
  for (const b of [gClose, gNever, gPrev, gNext]) b.type = 'button';
  gDots.setAttribute('aria-hidden', 'true'); gHead.append(gCount, gClose); gStep.append(gNum, gTitle); gFoot.append(gNever, make('span', undefined, 'of-guide-gap'), gPrev, gNext);
  card.append(gHead, gStep, gText, gDots, gFoot); guide.append(card); app.append(guide);
  let gTab = '', gIndex = 0, gReturn = null, gAuto = false;
  const shownGuides = [];
  const hiddenGuides = () => { try { const v = JSON.parse(store.get('omniforge-guide-hidden') || '[]'); return Array.isArray(v) ? v.filter(t => Object.hasOwn(TABS, t)) : []; } catch (_) { return []; } };
  function paintGuide() {
    const cards = guideFor(gTab), c = cards[gIndex];
    gCount.textContent = TABS[gTab] + ' 처음 안내 · ' + (gIndex + 1) + ' / ' + cards.length;
    gNum.textContent = String(c.step); gTitle.textContent = c.title; gText.textContent = c.text;
    gDots.replaceChildren(...cards.map((_, i) => { const d = make('span'); d.dataset.on = String(i === gIndex); return d; }));
    gPrev.hidden = gIndex === 0; gNext.textContent = gIndex === cards.length - 1 ? '시작하기' : '다음';
  }
  function openGuide(tab = currentTab()) {
    if (!GUIDES[tab]) return false;
    if (guide.hidden) gReturn = doc.activeElement;
    gTab = tab; gIndex = 0; gAuto = false; if (!shownGuides.includes(tab)) shownGuides.push(tab);
    paintGuide(); guide.hidden = false; gNext.focus(); return true;
  }
  function closeGuide() { if (guide.hidden) return; guide.hidden = true; if (gReturn?.isConnected) gReturn.focus?.(); gReturn = null; }
  // Closing the guide by the user (닫기, 시작하기, Esc, outside click, 다시 보지 않기) means it was seen: it no longer opens by itself.
  const seenGuides = [];
  function rememberGuide(tab) {
    if (!seenGuides.includes(tab)) seenGuides.push(tab);
    return session().then(token => fetch('/api/ui/appearance', {method:'POST', credentials:'same-origin', headers:{'Content-Type':'application/json', 'X-Omniforge-Token':token}, body:JSON.stringify({guides_seen:[tab]})}))
      .then(r => r.ok).catch(() => false);
  }
  function dismissGuide() { if (guide.hidden) return; void rememberGuide(gTab); closeGuide(); }
  gClose.onclick = dismissGuide;
  gPrev.onclick = () => { if (gIndex > 0) { gIndex--; paintGuide(); gNext.focus(); } };
  gNext.onclick = () => { if (gIndex < guideFor(gTab).length - 1) { gIndex++; paintGuide(); } else dismissGuide(); };
  gNever.onclick = async () => { const tab = gTab, list = hiddenGuides(); if (!list.includes(tab)) list.push(tab); store.set('omniforge-guide-hidden', JSON.stringify(list)); const saved = rememberGuide(tab); closeGuide(); say(await saved ? TABS[tab] + ' 처음 안내를 다시 띄우지 않아요. 더보기 → 처음 안내 다시 보기에서 볼 수 있어요.' : '설정을 저장하지 못해 다음에 다시 보일 수 있어요.'); };
  guide.addEventListener('click', event => { if (event.target === guide) dismissGuide(); });
  guide.addEventListener('keydown', event => {
    if (event.key !== 'Tab') return;
    const items = [...card.querySelectorAll('button')].filter(b => !b.disabled && visible(b)), first = items[0], last = items.at(-1);
    if (event.shiftKey && doc.activeElement === first) { event.preventDefault(); last.focus(); } else if (!event.shiftKey && doc.activeElement === last) { event.preventDefault(); first.focus(); }
  });
  const automated = !!root.navigator?.webdriver, forcedGuide = store.get('omniforge-guide-auto') === 'on';
  let guideAsk = 0;
  async function maybeGuide(tab) {
    const ask = ++guideAsk, saved = await savedGuides;
    if (ask !== guideAsk || !guide.hidden || !$('of-overlay')?.hidden || !guideAuto(tab, {hidden:[...hiddenGuides(), ...saved, ...seenGuides], shown:shownGuides, automated, forced:forcedGuide})) return;
    if (openGuide(tab)) gAuto = true;
  }
  // A dialog the work itself opens (for example the save confirmation after [이어하기]) comes first:
  // a guide that opened by itself steps aside without counting as seen, so it can come back later.
  // Focus stays where the dialog put it.
  const workDialog = $('of-overlay');
  if (workDialog && typeof root.MutationObserver === 'function')
    new root.MutationObserver(() => { if (!workDialog.hidden && !guide.hidden && gAuto) { gReturn = null; closeGuide(); } }).observe(workDialog, {attributes:true, attributeFilter:['hidden']});

  // ---- 8. shortcuts
  function dialogOpen() {
    return !guide.hidden || !$('of-overlay')?.hidden || visible($('of-favorite-picker')) || !$('of-more-menu')?.hidden;
  }
  function typing() {
    const el = doc.activeElement;
    if (!el) return false;
    if (el.isContentEditable || el.tagName === 'TEXTAREA') return true;
    return el.tagName === 'INPUT' && !['checkbox', 'radio', 'button', 'submit', 'reset', 'range', 'color', 'file'].includes(String(el.type).toLowerCase());
  }
  function currentPrimary() {
    return [...app.querySelectorAll('[data-flow-primary=true],[data-step-primary=true]')].find(b => visible(b) && !b.closest('#of-overlay,#of-guide,#of-more-menu')) || null;
  }
  function pressPrimary() {
    const button = currentPrimary();
    if (!button) { say('지금 누를 단계 버튼이 없어요.'); return; }
    const label = buttonLabel(button.textContent);
    if (button.disabled) { say('‘' + label + '’ 버튼은 아직 누를 수 없어요. 단계 안의 안내를 먼저 확인하세요.'); return; }
    if (!shortcutSafe(label, button.dataset.shortcut === 'never')) {
      button.scrollIntoView?.({block:'nearest'}); button.focus();
      say('‘' + label + '’은(는) 되돌리기 어려워 단축키로 누르지 않아요. 확인한 뒤 직접 눌러 주세요.');
      return;
    }
    button.click();
  }
  function undoStep() {
    const common = steps(), tab = currentTab();
    if (!common?.entry?.(tab)) { say('되돌릴 단계 변경이 없어요. (폴더 변경·이 탭 초기화만 되돌릴 수 있어요)'); return; }
    Promise.resolve(common.undo(tab)).then(outcome => { if (outcome == null) say('지금은 되돌릴 수 없어요. 작업이 끝난 뒤 다시 하세요.'); }).catch(() => say('되돌리지 못했어요. 파일은 바꾸지 않았어요.'));
  }
  doc.addEventListener('keydown', event => {
    const action = shortcutAction(event, {typing:typing(), open:dialogOpen()});
    if (!action) return;
    if (action === 'close') { if (!guide.hidden) { event.preventDefault(); dismissGuide(); } return; }   // other dialogs close themselves on Esc
    event.preventDefault();
    if (action === 'primary') pressPrimary(); else if (action === 'undo') undoStep();
  });
  function openShortcuts() {
    const body = make('div', undefined, 'of-shortcut-list'), list = make('dl');
    for (const [keys, what, note] of SHORTCUTS) { const dt = make('dt'), dd = make('dd'); dt.append(make('kbd', keys)); dd.append(make('strong', what), make('small', note)); list.append(dt, dd); }
    body.append(list, make('small', '입력칸에서 한글을 조합하는 중에는 단축키가 동작하지 않아요.'));
    tools()?.openDialog?.('단축키 안내', body);
  }

  // ---- 10. error fixes: readable() in each tab reports code → text; the text on screen gets a button next to it.
  const learned = new Map();
  function seen(error, text) {
    const code = String(error?.code || error?.message || error || ''), action = fixFor(code), words = String(text ?? '').trim();
    if (action && words.length >= 8) { learned.delete(words); learned.set(words, {code, action}); while (learned.size > 60) learned.delete(learned.keys().next().value); schedule(); }
    if (ACCESS_DENIED.test(code)) folderAccess(code);
    return text;
  }
  // ---- 10b. 접근이 막힌 폴더(2026-12-04): macOS에서 폴더 접근을 한 번 거절하면 다시 묻지 않는다. 한 줄 안내만으로는
  // 어디서 되돌리는지 알 수 없어, 되돌리는 순서와 [시스템 설정 열기]를 창으로 보인다. 여는 곳은 앱이 정해 둔 한 곳뿐이고
  // 화면은 주소를 보내지 않는다. 앱이 권한을 대신 바꾸지는 않는다.
  const ACCESS_DENIED = /^(?:WORKSPACE_FOLDER_ACCESS_DENIED|VAULT_SYNC_(?:SOURCE|TARGET|PRACTICE)_ACCESS_DENIED)$/;
  let accessAt = 0;
  function folderAccess(code) {
    const w = tools(), overlay = $('of-overlay'), now = Date.now();
    if (!w?.openDialog || (overlay && !overlay.hidden) || doc.querySelector('dialog[open]') || now - accessAt < 1500) return false;   // 열려 있는 창(폴더 고르기 창 포함)은 덮지 않는다
    accessAt = now;
    const which = /SOURCE/.test(String(code)) ? '원본 폴더' : /TARGET/.test(String(code)) ? '볼트 폴더' : /PRACTICE/.test(String(code)) ? '‘문서’ 폴더' : '이 폴더';
    const body = make('div', undefined, 'of-drop-ask'), steps = make('ol'), row = make('div', undefined, 'of-reset-actions'), close = make('button', '닫기');
    for (const line of ['시스템 설정 → 개인정보 보호 및 보안 → 파일 및 폴더를 열어요.', '목록에서 OmniForge를 찾아, 막힌 폴더(데스크탑·문서·다운로드 등)를 켜요.', 'OmniForge를 껐다가 다시 켠 뒤 폴더를 다시 골라요.']) steps.append(make('li', line));
    const bridge = root.webkit?.messageHandlers?.omniforgeNative;
    if (typeof bridge?.postMessage === 'function') {
      const open = make('button', '시스템 설정 열기', 'primary'); open.type = 'button'; open.id = 'of-folder-access-open';
      open.onclick = () => { bridge.postMessage({action:'openFolderPrivacy'}); say('시스템 설정을 여는 중이에요. 폴더를 켠 뒤 OmniForge를 다시 켜 주세요.'); };
      row.append(open);
    }
    close.type = 'button'; close.id = 'of-folder-access-close'; close.onclick = () => w.closeDialog(); row.append(close);
    body.id = 'of-folder-access';
    body.append(make('p', which + '는 지금 OmniForge가 읽을 수 없게 막혀 있어요.'),
      make('p', '전에 macOS가 “폴더에 접근하도록 허용할까요?”라고 물었을 때 ‘허용 안 함’을 눌렀다면 그럴 수 있어요. macOS는 다시 묻지 않아서, 아래 순서로 직접 켜야 해요.'),
      steps, make('small', '목록에 OmniForge가 없으면 폴더 자체의 읽기 권한을 확인해 주세요.'), row);
    w.openDialog('폴더를 읽을 수 없어요', body);
    return true;
  }
  function stepFix(tab, k) {
    const id = {convert:'of-convert', md:'of', mask:'of', links:'of-links'}[tab] + '-step-' + k + '-fix';
    const fix = $(id); if (visible(fix) && !fix.disabled) { fix.click(); return true; } return false;
  }
  const PREVIEW_LABEL = /미리보기|후보 (다시 )?찾기|후보 보기|후보 확인|결과 확인|폴더 분석|가림 내용 (다시 )?확인|보낼 내용 (다시 )?보기|^찾기$/;
  function previewButton(tab) {
    const scope = {convert:$('of-panel'), md:$('of-panel'), mask:$('of-panel'), links:$('of-links-panel')}[tab] || app;
    return [...scope.querySelectorAll('button')].find(b => visible(b) && !b.disabled && !b.closest('.of-fix-action') && PREVIEW_LABEL.test(buttonLabel(b.textContent)) && shortcutSafe(b.textContent)) || null;
  }
  const RUN = {
    preview:tab => {
      let button = previewButton(tab);
      if (!button && stepFix(tab, 2)) button = previewButton(tab);
      if (button) { button.click(); return; }
      say('② 단계에서 미리보기를 다시 만들어 주세요.');
    },
    folder:tab => {
      stepFix(tab, 1);
      const pick = {convert:$('of-convert-pick'), md:$('of-folder'), mask:$('of-folder')}[tab];
      if (pick && !pick.disabled) { pick.click(); return; }
      const input = tab === 'links' ? $('of-links-root') : null;
      if (input && visible(input)) { input.focus(); input.select?.(); say('폴더 전체 경로를 다시 입력하거나 고르세요.'); return; }
      say('① 단계에서 폴더를 다시 골라 주세요.');
    },
    dependency:tab => { if (tab === 'links' && root.OmniForgeStructureDependency?.useFolder?.()) say('첨부 기준 폴더를 정리할 폴더로 맞췄어요.'); else say('① 단계 ‘자세히 보기’에서 첨부 기준 폴더를 비우거나 다시 고르세요.'); },
    recovery:() => { const b = $('of-more-recovery'); if (b && !b.disabled) b.click(); else say('더보기 → 되돌리기 기록에서 확인하세요.'); }};
  function fixButton(action) {
    const b = make('button', ACTIONS[action].label, 'of-fix-action'); b.type = 'button'; b.dataset.fix = action;
    b.addEventListener('click', event => { event.stopPropagation(); event.preventDefault(); RUN[action]?.(currentTab()); });
    return b;
  }
  const SKIP = 'button,select,option,textarea,script,style,label,#of-overlay,#of-guide,#of-ux-toast,.of-fix-action,[aria-hidden=true]';
  function textOf(el) { let text = ''; for (const n of el.childNodes) if (n.nodeType === 3) text += n.data; else if (n.nodeType === 1 && !n.matches?.('.of-fix-action')) text += n.textContent; return text; }
  let scanTimer = 0, scanning = false;
  function scan() {
    scanTimer = 0; if (scanning) return; scanning = true;
    try {
      const wanted = new Map();   // anchor element → action
      if (learned.size) {
        const walker = doc.createTreeWalker(app, 4);
        for (let n = walker.nextNode(); n; n = walker.nextNode()) {
          const el = n.parentElement; if (!el || el.closest(SKIP) || wanted.has(el)) continue;
          for (const [words, info] of learned) if (n.data.includes(words)) { if (visible(el)) wanted.set(el, info.action); break; }
        }
      }
      for (const b of [...app.querySelectorAll('.of-fix-action')]) { const host = b.parentElement; if (!host || wanted.get(host) !== b.dataset.fix || !textOf(host).trim()) b.remove(); }
      for (const [el, action] of wanted) if (!el.querySelector(':scope>.of-fix-action[data-fix="' + action + '"]')) el.append(fixButton(action));
    } finally { scanning = false; }
  }
  function schedule() { if (!scanTimer) scanTimer = setTimeout(scan, 120); }
  new MutationObserver(() => { if (!scanning && learned.size) schedule(); }).observe(app, {subtree:true, childList:true, characterData:true, attributes:true, attributeFilter:['hidden']});

  // ---- 12. drop: every tab. The native app hands over one checked folder (or a file's folder); a browser drop
  // gives a path as text. Both use the tab's own folder handler; the structure tab goes through step_common.
  let dropEpoch = 0;
  const prior = {state:root.omniforgeFolderDropState, dropped:root.omniforgeNativeFolderDropped, rejected:root.omniforgeNativeFolderDropRejected, drag:root.omniforgeFolderDragActive};
  const linksTarget = () => $('of-links-root');
  const linksAllowed = () => currentTab() === 'links' && !!steps()?.canChoose?.('links');
  // ① 문서를 노트로 바꾸기(vault)는 폴더 칸이 둘이라 놓은 자리(point)까지 그 탭에 넘긴다: 어느 칸에 넣을지는 vault_sync.js가 정한다.
  const vaultDrop = () => vaultApi()?.drop;
  root.omniforgeFolderDropState = () => currentTab() === 'links' ? {allowed:linksAllowed(), tab:'links', epoch:dropEpoch}
    : currentTab() === 'vault' ? {allowed:vaultDrop()?.allowed?.() === true, tab:'vault', epoch:Number(vaultDrop()?.epoch?.()) || 0} : prior.state?.();
  root.omniforgeFolderDragActive = (active, point) => {
    const target = linksTarget(); if (target) target.dataset.dropActive = String(!!active && currentTab() === 'links');
    vaultDrop()?.hover?.(!!active && currentTab() === 'vault', point);
    return currentTab() === 'links' || currentTab() === 'vault' ? undefined : prior.drag?.(active);
  };
  root.omniforgeNativeFolderDropRejected = code => currentTab() === 'links' || currentTab() === 'vault' ? say(({DROP_FOLDER_ONLY:'폴더 하나를 끌어놓으세요.', DROP_SYMLINK:'바로가기가 아닌 원본 폴더를 끌어놓으세요.', DROP_SCOPE:'선택할 수 있는 로컬 폴더를 끌어놓으세요.', DROP_BUSY:'지금 작업이 끝난 뒤 폴더를 끌어놓으세요.', DROP_SLOW:'앱 상태를 제때 확인하지 못해 폴더를 받지 못했어요. 잠깐 뒤 다시 끌어놓아 주세요.', DROP_STALE:'탭을 확인하고 다시 끌어놓으세요.'})[code] || '폴더를 읽지 못했어요. 폴더 위치와 접근 허용을 확인하세요.') : prior.rejected?.(code);
  function deliver(tab, path, point) {
    if (tab === 'vault') return vaultDrop()?.folder?.(path, point) === true;
    if (tab === 'links') {
      if (!linksAllowed()) return false;
      steps().chooseFolder('links', path).then(() => say('‘' + nameOf(path) + '’ 폴더를 골랐어요.')).catch(error => say(tools()?.readable?.(error) || '폴더를 열 수 없어요.'));
      return true;
    }
    return prior.dropped?.(path) === true;
  }
  function stillAllowed(tab, epoch) { const s = root.omniforgeFolderDropState?.(); return !!s?.allowed && s.tab === tab && (epoch === undefined || s.epoch === epoch); }
  const maskNote = (tab, fileName) => tab === 'mask' && /\.md$/i.test(fileName || '') && typeof root.OmniForgeMaskDocuments?.preselect === 'function';
  function askParent(tab, folder, fileName, then, slot) {
    const only = maskNote(tab, fileName), w = tools(), q = fileQuestion(fileName, folder, slot, only), epoch = root.omniforgeFolderDropState?.()?.epoch;
    if (!w?.openDialog) return false;
    const body = make('div', undefined, 'of-drop-ask'), row = make('div', undefined, 'of-reset-actions'), yes = make('button', q.yes, 'primary'), no = make('button', q.no), path = make('small', folder, 'of-path');
    yes.type = no.type = 'button'; yes.id = 'of-drop-use-folder'; no.id = 'of-drop-cancel';
    yes.onclick = () => { w.closeDialog(); if (currentTab() !== tab || !stillAllowed(tab, epoch)) { say('탭이나 작업 상태가 바뀌어 폴더를 바꾸지 않았어요.'); return; } if (only) root.OmniForgeMaskDocuments.preselect([fileName]); if (!then()) { if (only) root.OmniForgeMaskDocuments.preselect(null); say('지금은 폴더를 바꿀 수 없어요.'); } };
    no.onclick = () => w.closeDialog();
    row.append(yes, no); body.append(make('p', q.line), make('p', q.ask), path, row);
    w.openDialog(q.title, body); return true;
  }
  // An .xlsx dropped on 개인정보 가리기 is most likely the name list: ask which of the two the user meant.
  const nameListFile = (tab, fileName) => tab === 'mask' && /\.xlsx$/i.test(fileName || '') && !!tools()?.importNameListPath;
  function askNameList(tab, folder, fileName, then) {
    const w = tools(), epoch = root.omniforgeFolderDropState?.()?.epoch;
    if (!w?.openDialog) return false;
    const body = make('div', undefined, 'of-drop-ask'), row = make('div', undefined, 'of-reset-actions'), list = make('button', '이름 명단으로 읽기', 'primary'), use = make('button', '이 파일이 든 폴더 고르기'), no = make('button', '취소');
    list.type = use.type = no.type = 'button'; list.id = 'of-drop-name-list'; use.id = 'of-drop-use-folder'; no.id = 'of-drop-cancel';
    const current = () => currentTab() === tab && stillAllowed(tab, epoch);
    list.onclick = () => { w.closeDialog(); if (!current() || !w.importNameListPath((folder === '/' ? '' : folder) + '/' + fileName, fileName)) say('탭이나 작업 상태가 바뀌어 명단을 읽지 않았어요.'); };
    use.onclick = () => { w.closeDialog(); if (!current()) { say('탭이나 작업 상태가 바뀌어 폴더를 바꾸지 않았어요.'); return; } if (!then()) say('지금은 폴더를 바꿀 수 없어요.'); };
    no.onclick = () => w.closeDialog();
    row.append(list, use, no); body.append(make('p', '‘' + fileName + '’은(는) 엑셀 파일이에요.'), make('p', '가릴 이름 명단으로 읽을까요, 아니면 이 파일이 든 폴더 ‘' + nameOf(folder) + '’를 ① 폴더로 쓸까요?'), make('small', folder, 'of-path'), row);
    w.openDialog('끌어놓은 엑셀 파일', body); return true;
  }
  const askFile = (tab, folder, fileName, then, slot) => (nameListFile(tab, fileName) ? askNameList : askParent)(tab, folder, fileName, then, slot);
  root.omniforgeNativeFolderDropped = (path, fileName, point) => {
    const tab = currentTab();
    if (typeof path !== 'string' || !path.startsWith('/') || path.includes('\0')) return false;
    // ①에서는 묻는 동안 칸이 다시 접힐 수 있어, 어느 칸인지는 묻기 전에 정해 둔다.
    const at = tab === 'vault' ? vaultDrop()?.where?.(point) : point;
    if (typeof fileName === 'string' && fileName) return stillAllowed(tab) && askFile(tab, path, fileName, () => deliver(tab, path, at), tab === 'vault' ? at : undefined);
    return deliver(tab, path, at);
  };
  // Browser drop (preview builds and pasted paths). Text fields keep their own drop.
  const editable = el => !!el?.closest?.('input,textarea,[contenteditable=true]');
  app.addEventListener('dragover', event => {
    if (editable(event.target) || !event.dataTransfer) return;
    const types = [...(event.dataTransfer.types || [])];
    if (!types.some(t => t === 'Files' || t === 'text/uri-list' || t === 'text/plain')) return;
    event.preventDefault(); event.dataTransfer.dropEffect = 'copy';
  });
  app.addEventListener('drop', async event => {
    if (editable(event.target) || !event.dataTransfer) return;
    event.preventDefault();
    const tab = currentTab(), path = dropPath(event.dataTransfer.getData('text/uri-list') || event.dataTransfer.getData('text/plain'));
    const at = tab === 'vault' ? vaultDrop()?.where?.({x:event.clientX, y:event.clientY}) : undefined;
    if (!path) { say(event.dataTransfer.files?.length ? '여기서는 끌어놓은 폴더의 위치를 알 수 없어요. ① 단계의 ‘경로 직접 입력’을 쓰세요.' : '폴더의 전체 경로를 받지 못했어요.'); return; }
    if (!stillAllowed(tab)) { say('지금은 폴더를 바꿀 수 없어요. 작업이 끝난 뒤 다시 끌어놓으세요.'); return; }
    // The server says whether it is a folder; a file (or anything not a folder) asks about its parent.
    try { await tools().api('folders/validate', {path}); if (!deliver(tab, path, at)) say('지금은 폴더를 바꿀 수 없어요.'); }
    catch (_) { const folder = parentOf(path); if (folder === '/' || !askFile(tab, folder, nameOf(path), () => deliver(tab, folder, at), tab === 'vault' ? at : undefined)) say('폴더가 없거나 열 수 없어요. 경로와 접근 권한을 확인하세요.'); }
  });

  // ---- 더보기: text size beside day/night, and a help section.
  function installMenu() {
    const more = root.OmniForgeMoreMenu, theme = more?.menu?.querySelector('.of-theme-modes');
    if (theme) theme.after(sizeGroup); else (doc.querySelector('.of-top') || app).append(sizeGroup);
    if (!more?.menu) return;
    const box = make('section'), row = make('div', undefined, 'of-help-row'), keys = make('button', '단축키 안내'), again = make('button', '처음 안내 다시 보기');
    box.id = 'of-more-help'; keys.id = 'of-shortcut-help'; again.id = 'of-guide-again'; keys.type = again.type = 'button'; keys.dataset.closesMenu = again.dataset.closesMenu = 'true';
    keys.onclick = openShortcuts; again.onclick = () => { const tab = currentTab(); const list = hiddenGuides().filter(t => t !== tab); store.set('omniforge-guide-hidden', JSON.stringify(list)); openGuide(tab); };
    row.append(keys, again); box.append(make('strong', '도움말'), row); more.menu.append(box);
  }
  installMenu();
  doc.addEventListener('omniforge:tab-changed', event => { dropEpoch++; const tab = event.detail?.tab; paintFlow(tab); closeGuide(); setTimeout(() => maybeGuide(tab), 0); });
  const start = () => setTimeout(() => maybeGuide(currentTab()), 400);
  if (doc.readyState === 'complete') start(); else root.addEventListener('load', start, {once:true});

  root.OmniForgeUxShell = Object.freeze({model, seen, folderAccess, openGuide, closeGuide, openShortcuts, chooseSize, pressPrimary, undoStep, scan, size:() => size});
})(globalThis);
