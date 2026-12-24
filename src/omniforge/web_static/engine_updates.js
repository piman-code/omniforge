/* 엔진 업데이트 창 (더보기 → 엔진 업데이트).
   세 변환 엔진의 지금 버전을 보이고, 승인 목록에 오른 새 버전만 받아 바꾸거나 동봉 버전으로 되돌린다.
   서버에는 엔진 이름과 버전만 보낸다. 주소·경로·지문은 화면이 정하지 않는다.
   네트워크는 [새 버전 확인]과 [받아서 바꾸기]를 눌렀을 때만 쓴다. */
(() => {
  'use strict';
  const doc = document, $ = id => doc.getElementById(id), W = () => window.OmniForgeWorkspaceTools;
  const make = (tag, text, cls) => { const el = doc.createElement(tag); if (text !== undefined) el.textContent = String(text); if (cls) el.className = cls; return el; };
  const ENGINES = {'kordoc':['Kordoc', '한글(HWP·HWPX) 문서'], 'opendataloader-pdf':['OpenDataLoader PDF', 'PDF 문서'], 'anydoc':['AnyDoc', 'Word·PPT·Excel 문서']};
  const KEEP = ' 지금 엔진은 그대로예요.';
  const NETWORK = '평소에는 인터넷을 쓰지 않아요. 아래 [새 버전 확인]과 [받아서 바꾸기]를 누를 때만 OmniForge 공식 저장소와 엔진 공식 배포처에 연결해요. 문서는 어디로도 보내지 않아요.';
  const DAMAGED = '받아 둔 엔진 파일이 바뀌었거나 없어졌어요.';
  const MESSAGES = {
    ENGINE_UPDATE_DOWNLOAD_FAILED:'인터넷에서 받지 못했어요. 연결을 확인하고 다시 눌러 주세요.' + KEEP,
    ENGINE_UPDATE_LIST_NOT_FOR_THIS_APP:'받은 승인 목록이 올바르지 않아 쓰지 않았어요. 잠시 뒤 다시 확인해 주세요.',
    ENGINE_UPDATE_NOT_APPROVED:'승인된 새 버전이 아니라서 받지 않았어요. [새 버전 확인]을 다시 눌러 주세요.',
    ENGINE_UPDATE_NOT_DOWNLOADABLE:'승인된 새 버전이 아니라서 받지 않았어요. [새 버전 확인]을 다시 눌러 주세요.',
    ENGINE_UPDATE_NOT_NEWER_THAN_BUNDLED:'승인된 새 버전이 아니라서 받지 않았어요. [새 버전 확인]을 다시 눌러 주세요.',
    ENGINE_UPDATE_APP_TOO_OLD:'이 버전은 더 새로운 OmniForge에서 쓸 수 있어요. 앱을 먼저 새 버전으로 바꿔 주세요.',
    ENGINE_UPDATE_APP_ONLY:'설치된 OmniForge 앱에서만 받을 수 있어요.',
    ENGINE_UPDATE_ALREADY_RUNNING:'다른 엔진 작업을 하는 중이에요. 끝난 뒤 다시 눌러 주세요.',
    ENGINE_UPDATE_ACTIVE:'엔진을 받는 중이라 지금은 변환을 시작할 수 없어요. 다 받은 뒤 다시 해 주세요.',
    ENGINE_UPDATE_RESTART_REQUIRED:'엔진을 바꿨어요. OmniForge를 껐다 켠 뒤 변환해 주세요. (더보기 → 엔진 업데이트)',
    ENGINE_UPDATE_ENGINE_START_FAILED:'받은 엔진이 시험 실행에 실패해 바꾸지 않았어요.' + KEEP,
    ENGINE_UPDATE_ENGINE_VERSION_MISMATCH:'받은 엔진이 시험 실행에 실패해 바꾸지 않았어요.' + KEEP,
    WORKER_ALREADY_ACTIVE:'작업이 진행 중이라 지금은 바꿀 수 없어요. 끝나거나 멈춘 뒤 다시 하세요.',
    ENGINE_INSTALL_ALREADY_ACTIVE:'작업이 진행 중이라 지금은 바꿀 수 없어요. 끝나거나 멈춘 뒤 다시 하세요.',
    SERVER_STOPPING:'앱이 종료되는 중이에요. 앱을 다시 켠 뒤 해 주세요.',
    SESSION_UNAVAILABLE:'앱과 연결하지 못했어요. 앱을 다시 켜 주세요.'};
  const DAMAGE = /^ENGINE_UPDATE_(FILES_CHANGED|INSTALLATION_MISSING|RECEIPT_NOT_FOR_APPROVED_VERSION|RECORD_INVALID|RUNTIME_|ODL_JAR_MISSING|SYMLINK_NOT_ALLOWED|PATH_OUTSIDE_ROOT|UNREADABLE|NOT_INSTALLED)/;
  const NOT_AS_APPROVED = /^(ENGINE_UPDATE_(PACKAGE_|FILES_NOT_AS_APPROVED|DEPENDENCY_NOT_PINNED|UNEXPECTED_DEPENDENCY|APPROVED_PACKAGE_NOT_OFFERED)|OFFICIAL_HTTPS_URL_REQUIRED|DOWNLOAD_SIZE_LIMIT|WHEEL_)/;
  // 실패 코드를 쉬운 말로. 모르는 코드는 기본 문장 뒤에 코드를 붙여 보인다.
  function message(code) {
    code = String(code || '');
    if (Object.hasOwn(MESSAGES, code)) return MESSAGES[code];
    if (/^ENGINE_APPROVALS_/.test(code)) return MESSAGES.ENGINE_UPDATE_LIST_NOT_FOR_THIS_APP;
    if (NOT_AS_APPROVED.test(code)) return '받은 파일이 승인된 것과 달라 설치하지 않았어요.' + KEEP;
    if (DAMAGE.test(code)) return DAMAGED + ' 다시 받으면 고쳐져요.';
    return '엔진을 바꾸지 못했어요.' + KEEP + (code ? ' (코드: ' + code + ')' : '');
  }
  // 카드에 보이는 문제: 받은 엔진을 쓰지 못해 동봉 버전으로 변환하고 있는 이유.
  function problemText(code) {
    const why = code === 'ENGINE_UPDATE_NOT_APPROVED' || code === 'ENGINE_UPDATE_NOT_DOWNLOADABLE' ? '승인 목록에서 빠진 버전이에요.'
      : code === 'ENGINE_UPDATE_APP_TOO_OLD' ? '더 새로운 OmniForge가 필요한 버전이에요.'
      : DAMAGE.test(String(code)) ? DAMAGED + ' [받아서 바꾸기]로 다시 받거나 [동봉 버전으로 되돌리기]를 누르면 고쳐져요.'
      : '(코드: ' + code + ')';
    return '받아 둔 엔진을 쓸 수 없어 동봉 버전으로 변환하고 있어요. ' + why;
  }
  let token = null;
  async function api(path, body) {
    let response;
    try {
      if (body !== undefined && !token) token = (await (await fetch('/api/session', {credentials:'same-origin', cache:'no-store'})).json()).token;
      response = await fetch(path, body === undefined ? {credentials:'same-origin', cache:'no-store'}
        : {method:'POST', credentials:'same-origin', cache:'no-store', headers:{'Content-Type':'application/json', 'X-Omniforge-Token':token}, body:JSON.stringify(body)});
    } catch (_) { throw Error('SESSION_UNAVAILABLE'); }
    const value = await response.json().catch(() => ({}));
    if (!response.ok) throw Error(value.error || 'ENGINE_UPDATE_REQUEST_FAILED');
    return value;
  }
  function open() {
    const w = W(); if (!w) return;
    const body = make('div', undefined, 'of-eu'), note = make('p', NETWORK, 'of-eu-note'), restart = make('div', undefined, 'of-eu-restart'),
      cards = make('div', undefined, 'of-eu-cards'), foot = make('div', undefined, 'of-eu-foot'),
      check = make('button', '새 버전 확인', 'of-primary'), status = make('span', '엔진 상태를 읽고 있어요…', 'of-eu-status');
    body.id = 'of-engine-updates'; check.type = 'button'; check.id = 'of-eu-check'; status.id = 'of-eu-status'; status.setAttribute('role', 'status');
    restart.id = 'of-eu-restart'; restart.hidden = true; restart.setAttribute('role', 'alert');
    const quit = make('button', '저장 후 종료', 'of-primary'); quit.type = 'button'; quit.id = 'of-eu-quit'; quit.onclick = () => $('of-safe-quit')?.click();
    restart.append(make('strong', 'OmniForge를 껐다 켜면 바뀐 엔진으로 변환해요'),
      make('small', '다시 켤 때까지 새 변환은 시작하지 않아요. 개인정보 가리기 같은 다른 작업은 그대로 할 수 있어요.'), quit);
    foot.append(check, status); body.append(note, restart, cards, foot);
    let state = null, mine = false, timer = null;
    const shown = () => w.dialogShows(body);
    const say = (text, tone) => { status.textContent = text; status.dataset.tone = tone || 'muted'; };
    function paint() {
      const busy = !!state?.busy; cards.replaceChildren(); check.disabled = busy || !state; restart.hidden = !state?.restart_required;
      for (const row of state?.engines || []) {
        const [name, kind] = ENGINES[row.id] || [row.id, ''], card = make('article', undefined, 'of-eu-card'), head = make('header'),
          chip = make('span', row.problem ? '확인 필요' : row.updated ? '업데이트됨' : '동봉', 'of-status' + (row.problem ? ' warn' : row.updated ? ' blue' : '')),
          actions = make('div', undefined, 'of-eu-actions');
        card.dataset.engine = row.id; head.append(make('strong', name), chip);
        card.append(head, make('small', kind), make('p', '지금 버전 ' + row.version + (row.updated ? ' · 앱에 든 버전 ' + row.bundled_version : ''), 'of-eu-version'));
        if (row.problem) card.append(make('small', problemText(row.problem), 'of-eu-problem'));
        const fresh = row.available_version && (row.available_version !== row.version || row.problem) ? row.available_version : null;
        card.append(make('small', fresh ? '받을 수 있는 새 버전: ' + fresh : state.list_fetched ? '승인된 새 버전이 없어요' : '[새 버전 확인]을 누르면 알 수 있어요', 'of-eu-new'));
        if (fresh) {
          const install = make('button', '받아서 바꾸기', 'of-primary'); install.type = 'button'; install.disabled = busy || !state.can_install;
          install.onclick = () => run('install', {engine:row.id, version:fresh}, name + ' ' + fresh + ' 버전을 받는 중이에요…');
          actions.append(install);
          if (!state.can_install) card.append(make('small', MESSAGES.ENGINE_UPDATE_APP_ONLY, 'of-eu-problem'));
        }
        if (row.updated || row.problem) {
          const revert = make('button', '동봉 버전으로 되돌리기'); revert.type = 'button'; revert.disabled = busy;
          revert.onclick = () => run('revert', {engine:row.id}, '되돌리는 중이에요…');
          actions.append(revert);
        }
        if (actions.children.length) card.append(actions);
        cards.append(card);
      }
    }
    function report() {
      const job = state?.job;
      if (state?.busy) return say(job?.action === 'check' ? '승인 목록을 받는 중이에요…' : (ENGINES[job?.engine]?.[0] || '엔진') + ' ' + (job?.version || '') + ' 버전을 받아 검사하는 중이에요. 창을 닫아도 계속돼요.', 'info');
      if (!mine || !job) return say(state?.list_fetched ? '' : '아직 새 버전을 확인하지 않았어요.');
      if (job.state === 'failed') return say(message(job.error), 'warn');
      if (job.state !== 'done') return say('');
      if (job.action === 'check') return say(state.engines.some(row => row.available_version && row.available_version !== row.version) ? '받을 수 있는 새 버전이 있어요.' : '확인했어요. 승인된 새 버전이 없어요.', 'good');
      say('엔진을 바꿨어요.' + (state.restart_required ? ' OmniForge를 껐다 켜면 적용돼요.' : ''), 'good');
    }
    function accept(value) {
      state = value; paint(); report(); clearTimeout(timer);
      if (value.busy && shown()) timer = setTimeout(refresh, 1000);
    }
    async function refresh() {
      if (!shown()) return;
      // A job seen running in this window is reported when it ends, also after the window was closed and opened again.
      try { const value = await api('/api/engine-updates'); if (shown()) { if (value.busy) mine = true; accept(value); } }
      catch (error) { if (shown()) { say(message(error.message), 'warn'); clearTimeout(timer); if (!state || state.busy) timer = setTimeout(refresh, 3000); } }
    }
    async function run(action, payload, waiting) {
      if (state?.busy) return;
      mine = true; say(waiting, 'info'); check.disabled = true;
      for (const button of cards.querySelectorAll('button')) button.disabled = true;
      try {
        const value = await api('/api/engine-updates/' + action, payload); if (!shown()) return;
        if (action === 'revert') { state = value; paint(); say('동봉 버전으로 되돌렸어요.' + (value.restart_required ? ' OmniForge를 껐다 켜면 적용돼요.' : ''), 'good'); }
        else accept(value);
      } catch (error) { if (shown()) { paint(); say(message(error.message), 'warn'); } }
    }
    check.onclick = () => run('check', {}, '승인 목록을 받는 중이에요…');
    w.openDialog('엔진 업데이트', body); refresh();
  }
  window.OmniForgeEngineUpdates = {open, message, problemText};
  const tools = $('of-more-tools');
  if (tools) { const entry = make('button', '엔진 업데이트'); entry.type = 'button'; entry.id = 'of-engine-updates-open'; entry.dataset.closesMenu = 'true'; entry.onclick = open; tools.append(entry); }
})();
