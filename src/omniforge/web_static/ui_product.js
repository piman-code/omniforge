/* Product shell only: server-owned queue data, existing actions, no simulated progress. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const root = $('of-draft');
  if (!root) return;
  const make = (tag, text) => { const el = document.createElement(tag); if (text !== undefined) el.textContent = text; return el; };
  function installLayoutModes() {
    const header = root.querySelector('.of-top');
    if (!header) return;
    const key = 'omniforge-layout-mode', choices = ['notebook', 'monitor'];
    let mode = 'notebook';
    try { const saved = localStorage.getItem(key); if (choices.includes(saved)) mode = saved; } catch (_) {}
    const group = make('div'); group.id = 'of-layout-modes'; group.className = 'of-layout-modes';
    group.setAttribute('role', 'group'); group.setAttribute('aria-label', '작업 화면 크기');
    const message = make('small'); message.id = 'of-layout-status'; message.setAttribute('role', 'status');
    const buttons = choices.map((value, index) => {
      const button = make('button', ['좁은 화면', '넓은 화면'][index]); button.type = 'button';
      button.dataset.layoutMode = value; button.id = 'of-layout-' + value;
      button.title = value === 'notebook' ? '작은 화면에 맞게 옵션과 결과를 균형 있게 표시' : '결과를 더 넓게 표시';
      button.onclick = () => apply(value, true); group.append(button); return button;
    });
    function apply(value, save) {
      if (!choices.includes(value)) return;
      mode = value; root.dataset.layoutMode = mode;
      for (const button of buttons) button.setAttribute('aria-pressed', String(button.dataset.layoutMode === mode));
      let saved = true;
      if (save) { try { localStorage.setItem(key, mode); } catch (_) { saved = false; } }
      message.textContent = (mode === 'notebook' ? '좁은 화면' : '넓은 화면') + ' 적용' + (save ? saved ? ' · 이 기기에 저장됨' : ' · 저장 실패, 이번 화면에만 적용됨' : '');
      group.title = message.textContent; group.dataset.saveFailed = String(!saved);
      document.dispatchEvent(new CustomEvent('omniforge:layout-changed', {detail:{mode}}));
    }
    group.append(message); header.insertBefore(group, header.querySelector('.of-theme-modes'));
    apply(mode, false);
  }
  installLayoutModes();
  function wrapSide(side, pinned) {
    if (!side || !pinned) return;
    const scroll = make('div'); scroll.className = 'of-side-scroll'; scroll.tabIndex = 0;
    scroll.setAttribute('aria-label', '작업 옵션 · 내부 스크롤');
    for (const child of [...side.children]) if (child !== pinned) scroll.append(child);
    side.prepend(scroll);
  }
  wrapSide(root.querySelector('.of-side'), root.querySelector('.of-side-bottom'));
  // Tabs stay in the top row; rarely used work, screen and reset tools move into one "더보기" menu.
  function installMoreMenu(header) {
    const jobbar = root.querySelector('.of-jobbar');
    if (!header || !jobbar) return;
    const wrap = make('div'), toggle = make('button', '더보기 ▾'), menu = make('div');
    wrap.className = 'of-more'; toggle.type = 'button'; toggle.id = 'of-more';
    toggle.setAttribute('aria-expanded', 'false'); toggle.setAttribute('aria-controls', 'of-more-menu');
    menu.id = 'of-more-menu'; menu.className = 'of-more-menu'; menu.hidden = true; menu.setAttribute('role', 'group'); menu.setAttribute('aria-label', '더보기');
    const section = (key, title, ...items) => { const box = make('section'); box.dataset.more = key; box.append(make('strong', title), ...items.filter(Boolean)); menu.append(box); return box; };
    section('work', '지금 작업', jobbar);
    section('screen', '화면 설정', header.querySelector('.of-theme-modes'), $('of-layout-modes'));
    const tools = section('tools', '기타', $('of-screen-reset'));
    tools.id = 'of-more-tools';
    wrap.append(toggle, menu); header.append(wrap);
    const show = open => { menu.hidden = !open; toggle.setAttribute('aria-expanded', String(open)); };
    toggle.onclick = () => { const open = menu.hidden; show(open); if (open) window.OmniForgeMoreMenu?.focusFirst?.(); };
    // Buttons that open a dialog close the menu; theme, layout and save buttons keep it open to show their status.
    menu.addEventListener('click', event => { const button = event.target.closest?.('button'); if (button && (button.dataset.closesMenu === 'true' || ['of-job-load','of-job-storage','of-new-work','of-screen-reset','of-workspace-top','of-workspace-bottom'].includes(button.id))) show(false); });
    document.addEventListener('click', event => { if (!menu.hidden && !wrap.contains(event.target)) show(false); });
    document.addEventListener('keydown', event => { if (event.key === 'Escape' && !menu.hidden) { show(false); toggle.focus(); } });
    window.OmniForgeMoreMenu = {menu, tools, show};
  }
  installMoreMenu(root.querySelector('.of-top'));
  // ---- more-menu layout (pure) ----
  // One table decides where each 더보기 item sits and how it is described. Other scripts only add their button;
  // the arranger below moves it into its group. Item names stay whatever those scripts set.
  const MORE_GROUPS = [{key:'work',title:'지금 작업'},{key:'history',title:'기록·되돌리기'},{key:'screen',title:'화면 설정'},{key:'notify',title:'작업 끝 알림'},{key:'convert',title:'문서 변환 도구'},{key:'help',title:'엔진·도움말'},{key:'tools',title:'기타'}];
  const MORE_ITEMS = {
    'of-job-save':{group:'work',order:1,icon:'save',desc:'지금 설정을 이 이름으로 저장해 둬요'},
    'of-job-load':{group:'work',order:2,icon:'folder',desc:'저장해 둔 설정을 골라 불러와요. 변환은 자동으로 시작하지 않아요',opens:true},
    'of-job-storage':{group:'work',order:3,icon:'pin',desc:'작업이 저장되는 곳과 결과 폴더 안내',opens:true},
    'of-new-work':{group:'work',order:4,icon:'plus',desc:'이 탭의 입력·결과 화면만 비워요. 기록은 남아요',opens:true},
    'of-history-open':{group:'history',order:1,icon:'clock',desc:'지난 작업을 날짜·탭·폴더로 찾아요',opens:true},
    'of-more-recovery':{group:'history',order:2,icon:'undo',desc:'적용하기 전 백업 목록을 화면에 펼쳐요'},
    'of-screen-reset':{group:'history',order:3,icon:'reset',desc:'이 탭의 화면만 처음 상태로. 먼저 한 번 더 물어봐요',opens:true,danger:true},
    'of-workspace-top':{group:'screen',order:1,icon:'up'},
    'of-workspace-bottom':{group:'screen',order:2,icon:'down'},
    'of-notify-test':{group:'notify',order:1,icon:'send',desc:'알림이 잘 오는지 지금 확인해요'},
    'ws-convert':{group:'convert',order:1,icon:'steps'},
    'ws-quality':{group:'convert',order:2,icon:'check'},
    'ws-engines':{group:'convert',order:3,icon:'gear'},
    'ws-hangul':{group:'convert',order:4,icon:'doc'},
    'of-engine-guide':{group:'convert',order:5,icon:'book',opens:true},
    'of-engine-updates-open':{group:'help',order:1,icon:'download',desc:'변환 엔진의 새 버전을 확인하고 받아요',opens:true},
    'of-shortcut-help':{group:'help',order:2,icon:'keys',desc:'⌘ Enter · ⌘ Z · Esc',opens:true},
    'of-guide-again':{group:'help',order:3,icon:'help',desc:'이 탭의 첫 안내를 다시 띄워요',opens:true}};
  // Items present -> groups in the approved order. An item the table does not know stays under 기타, never dropped.
  function moreLayout(ids) {
    const groups = MORE_GROUPS.map(group => ({key:group.key, title:group.title, ids:[]}));
    for (const id of ids) groups.find(group => group.key === (MORE_ITEMS[id]?.group || 'tools')).ids.push(id);
    for (const group of groups) group.ids = group.ids.map((id, at) => ({id, at})).sort((a, b) => (MORE_ITEMS[a.id]?.order ?? 99) - (MORE_ITEMS[b.id]?.order ?? 99) || a.at - b.at).map(entry => entry.id);
    return groups;
  }
  // Up/down wrap around, Home/End jump; -1 means "not a menu key".
  function moreNavIndex(key, index, count) {
    if (!count) return -1;
    if (key === 'ArrowDown') return index < 0 ? 0 : (index + 1) % count;
    if (key === 'ArrowUp') return index < 0 ? count - 1 : (index - 1 + count) % count;
    if (key === 'Home') return 0;
    if (key === 'End') return count - 1;
    return -1;
  }
  // ---- more-menu arrange ----
  function installMoreArrange() {
    const more = window.OmniForgeMoreMenu, menu = more?.menu;
    if (!menu) return;
    const ICONS = {save:'M5 4h11l3 3v13H5zM8 4v5h7M8 20v-6h8v6',folder:'M3 7h6l2 2h10v10H3z',pin:'M12 21s-6-5.5-6-10a6 6 0 0 1 12 0c0 4.5-6 10-6 10zM12 9.5a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3',plus:'M12 5v14M5 12h14',clock:'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18M12 7v5l3 2',undo:'M4 9h10a5 5 0 0 1 0 10H8M4 9l4-4M4 9l4 4',reset:'M20 12a8 8 0 1 1-2.3-5.6M20 4v4h-4',sun:'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5L19 19M5 19l1.5-1.5M17.5 6.5L19 5',text:'M3 18l5-12 5 12M5 14h6M15 18l3-7 3 7M16 16h4',layout:'M3 5h18v14H3zM10 5v14',up:'M12 20V7M6 13l6-6 6 6M5 4h14',down:'M12 4v13M6 11l6 6 6-6M5 20h14',bell:'M6 16v-5a6 6 0 0 1 12 0v5l2 2H4zM10 21h4',send:'M4 12l16-8-6 16-3-7z',steps:'M4 6h16M4 12h10M4 18h13',check:'M4 12l5 5L20 6',gear:'M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6M12 2v4M12 18v4M2 12h4M18 12h4',doc:'M6 3h9l4 4v14H6zM15 3v4h4',book:'M4 5h7a2 2 0 0 1 2 2v13a2 2 0 0 0-2-2H4zM20 5h-5a2 2 0 0 0-2 2v13a2 2 0 0 1 2-2h5z',download:'M12 4v11M7 11l5 5 5-5M5 20h14',keys:'M3 7h18v10H3zM7 11h.5M11 11h.5M15 11h.5M8 14h8',help:'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.4-1 1-1 1.7M12 17h.01',chevron:'M9 6l6 6-6 6',dot:'M12 11a1 1 0 1 0 0 2 1 1 0 0 0 0-2'};
    const SVG = 'http://www.w3.org/2000/svg';
    const icon = (name, cls) => {
      const box = make('span'), svg = document.createElementNS(SVG, 'svg'), line = document.createElementNS(SVG, 'path');
      box.className = cls; box.setAttribute('aria-hidden', 'true'); svg.setAttribute('viewBox', '0 0 24 24'); line.setAttribute('d', ICONS[name] || ICONS.dot);
      svg.append(line); box.append(svg); return box;
    };
    const keyOf = button => button.id || (button.dataset.workspace ? 'ws-' + button.dataset.workspace : '');
    const sectionOf = key => key === 'notify' ? $('of-notify-section') : key === 'convert' ? $('of-more-convert') : key === 'help' ? $('of-more-help') : menu.querySelector(':scope>section[data-more="' + key + '"]');
    let seq = 0;
    // The real button stays the control; the row around it carries the icon, the one-line description and the arrow.
    function rowFor(button) {
      const existing = button.parentElement?.classList.contains('of-more-row') ? button.parentElement : null;
      if (existing) return existing;
      const item = MORE_ITEMS[keyOf(button)] || {icon:'dot'}, row = make('div');
      row.className = 'of-more-row'; if (item.danger) row.dataset.danger = 'true';
      button.before(row); row.append(icon(item.icon, 'of-more-ic'), button);
      if (item.desc) { const text = make('small', item.desc); text.className = 'of-more-desc'; text.id = 'of-more-desc-' + (++seq); if (!button.hasAttribute('aria-describedby')) button.setAttribute('aria-describedby', text.id); row.append(text); }
      if (item.opens) row.append(icon('chevron', 'of-more-chev'));
      return row;
    }
    // Move only when something is out of place: moving a focused control would drop the focus.
    function place(parent, nodes) {
      const now = [...parent.children].filter(node => nodes.includes(node));
      if (now.length === nodes.length && now.every((node, at) => node === nodes[at])) return;
      parent.append(...nodes);
    }
    // 화면 · 글자 · 작업 화면 크기: the same buttons, gathered into one track with a sliding marker.
    function pick(group, label, name) {
      if (!group || !menu.contains(group) || group.dataset.morePick) return;
      const buttons = [...group.querySelectorAll('button')];
      if (!buttons.length) return;
      let caption = [...group.children].find(node => node.tagName === 'SPAN');
      if (!caption) caption = make('span', label);
      const track = make('span'); track.className = 'of-more-seg'; track.dataset.count = String(buttons.length);
      buttons[0].before(track); track.append(...buttons);
      caption.classList.add('of-more-label'); group.prepend(icon(name, 'of-more-ic'), caption);
      group.classList.add('of-more-pick'); group.dataset.morePick = 'true';
    }
    function ensureHistory() {
      let box = sectionOf('history');
      if (!box) { box = make('section'); box.dataset.more = 'history'; box.append(make('strong', '기록·되돌리기')); menu.append(box); }
      return box;
    }
    function ensureNote(work) {
      if (!work || work.querySelector('.of-more-auto')) return;
      const note = make('div'), text = make('p'); note.className = 'of-more-auto';
      text.append(make('b', '이 탭은 자동으로 저장돼요'), make('small', '볼트에 넣기 설정은 폴더 연결마다 자동으로 저장하고 불러와요. 작업 저장·불러오기는 다른 탭에서 써요.'));
      note.append(icon('check', 'of-more-ic'), text); work.querySelector('strong')?.after(note);
    }
    function arrange() {
      const work = sectionOf('work'), screen = sectionOf('screen'), history = ensureHistory(), help = sectionOf('help'), notify = sectionOf('notify'), convert = sectionOf('convert'), tools = more.tools;
      const jobbar = work?.querySelector('.of-jobbar'), scroll = menu.querySelector('.of-workspace-tools');
      const title = (box, text) => { const strong = box?.querySelector(':scope>strong'); if (strong && strong.textContent !== text) strong.textContent = text; };
      title(help, '엔진·도움말');
      ensureNote(work);
      pick(menu.querySelector('.of-theme-modes'), '화면', 'sun'); pick($('of-text-sizes'), '글자', 'text'); pick($('of-layout-modes'), '작업 화면 크기', 'layout');
      if (screen && scroll) { place(screen, [...screen.children].filter(node => node !== scroll).concat(scroll)); scroll.classList.add('of-more-pair'); }
      const toggle = notify?.querySelector('label');
      if (toggle && !toggle.classList.contains('of-more-switch')) { toggle.classList.add('of-more-switch'); toggle.prepend(icon('bell', 'of-more-ic')); }
      // Every known button, plus anything a script dropped under 기타, becomes a row in its group.
      const buttons = [...menu.querySelectorAll('button')].filter(button => !button.closest('.of-more-seg,.of-more-pair') && (MORE_ITEMS[keyOf(button)] || button.closest('section') === tools));
      const rows = new Map(buttons.map(button => [keyOf(button) || button, rowFor(button)]));
      const homes = {work:jobbar, history, help, tools};
      for (const group of moreLayout([...rows.keys()])) {
        const home = homes[group.key];
        if (home && group.ids.length) place(home, group.ids.map(id => rows.get(id)));
      }
      if (history) history.hidden = !history.querySelector('.of-more-row');
      if (tools) tools.hidden = !tools.querySelector('.of-more-row');
      const known = [work, history, screen, notify, convert, help].filter(Boolean), rest = [...menu.children].filter(node => !known.includes(node) && node !== tools);
      const wanted = [...known, ...rest, tools].filter(Boolean);
      if (!wanted.every((node, at) => menu.children[at] === node)) menu.append(...wanted);
    }
    const observer = new MutationObserver(() => run());
    function run() { observer.disconnect(); try { arrange(); } finally { observer.observe(menu, {childList:true, subtree:true}); } }
    // One stop per row; a picker counts once (its chosen value). Disabled and hidden controls are skipped.
    const stops = () => [...menu.querySelectorAll('button,input')].filter(el => !el.disabled && el.getClientRects().length && (!el.closest('.of-more-seg') || el.getAttribute('aria-pressed') === 'true'));
    // The top row can wrap and the text size can change, so the room below the menu is measured, not assumed.
    function fit() {
      if (menu.hidden) return;
      const box = menu.getBoundingClientRect(), scale = menu.offsetWidth ? box.width / menu.offsetWidth : 1;
      if (scale > 0) menu.style.maxHeight = Math.max(160, Math.floor((window.innerHeight - box.top - 12) / scale)) + 'px';
    }
    function focusFirst() { fit(); const first = stops().find(el => el.tagName === 'BUTTON'); if (first) first.focus({preventScroll:true}); menu.scrollTop = 0; }
    window.addEventListener('resize', fit, {passive:true});
    menu.addEventListener('click', () => window.requestAnimationFrame(fit));
    menu.addEventListener('keydown', event => {
      if (event.altKey || event.metaKey || event.ctrlKey || event.isComposing || event.keyCode === 229) return;
      const active = document.activeElement, track = active?.closest?.('.of-more-seg'), typing = active?.tagName === 'INPUT' && active.type !== 'checkbox';
      if (track && (event.key === 'ArrowLeft' || event.key === 'ArrowRight')) {
        const list = [...track.querySelectorAll('button')], next = list[list.indexOf(active) + (event.key === 'ArrowRight' ? 1 : -1)];
        event.preventDefault(); if (next && !next.disabled) { next.focus(); next.click(); }
        return;
      }
      if (typing && (event.key === 'Home' || event.key === 'End')) return;
      const list = stops(), index = moreNavIndex(event.key, list.indexOf(track ? list.find(el => track.contains(el)) : active), list.length);
      if (index < 0) return;
      event.preventDefault(); list[index].focus(); list[index].scrollIntoView?.({block:'nearest'});
    });
    more.arrange = run; more.focusFirst = focusFirst;
    run();
    document.addEventListener('DOMContentLoaded', run, {once:true});
  }
  installMoreArrange();
  for (const prefix of ['of']) {
    const overlay = $(prefix + '-overlay'), body = $(prefix + '-dialog-body');
    const header = overlay?.querySelector('section > header');
    if (!header || !body) continue;
    const tools = make('div'); tools.className = 'of-dialog-scroll-tools';
    tools.setAttribute('role', 'group'); tools.setAttribute('aria-label', '팝업 스크롤');
    for (const [label, bottom] of [['맨 위로', false], ['맨 아래로', true]]) {
      const button = make('button', label); button.type = 'button';
      button.onclick = () => { body.scrollTo({top: bottom ? body.scrollHeight : 0, behavior:'instant'}); for (const pane of body.querySelectorAll('.of-review-source,.of-review-note')) pane.scrollTo({top:bottom ? pane.scrollHeight : 0, behavior:'instant'}); };
      tools.append(button);
    }
    header.insertBefore(tools, $(prefix + '-close'));
  }
  // 메뉴는 닫고, 화살표가 보이는 영역 중 가장 큰 하나만 움직인다(scroll_jump.js). 없으면 예전처럼 보이는 영역을 모두 움직인다.
  function scrollWorkspace(bottom) {
    if (window.OmniForgeScrollJump?.jumpMain(bottom)) return;
    const candidates = [$('of-panel'), $('of-smart-panel'), ...root.querySelectorAll('.of-side-scroll'), $('of-results')];
    for (const el of candidates) if (el && el.getClientRects().length) el.scrollTo({top:bottom ? el.scrollHeight : 0, behavior:'instant'});
  }
  $('of-workspace-top').onclick = () => scrollWorkspace(false);
  $('of-workspace-bottom').onclick = () => scrollWorkspace(true);
  const integer = n => Number.isFinite(Number(n)) ? Math.max(0, Math.trunc(Number(n))) : 0;
  let workspace = {queue:null,connected:false,canResume:false};
  function paintProgress(data) {
    workspace = {...workspace,...data};
    const q = workspace.queue, c = q?.counts || {}, active = !!q?.worker_active;
    const done = integer(c.completed) + integer(c.reused), failed = integer(c.failed), held = integer(c.deferred_failed) + integer(c.failure_blocked), skipped = integer(c.skipped);
    const total = integer(q?.total), settled = done + failed + held + skipped, percentage = total ? Math.min(settled < total ? 99 : 100, Math.round(settled / total * 100)) : 0;
    const protectedStop = q?.state === 'stopped' && q.resume_allowed !== true;
    const label = active ? '변환 처리 중' : protectedStop ? '보호 중단 · 원인 확인' : q?.state === 'finished' ? (skipped ? '선택 문서 처리 종료 · 제외 문서 있음' : '처리 완료') : ['cancelled','interrupted','stopped'].includes(q?.state) ? '중단 · 진행 기록 보존' : '변환 대기';
    $('of-global-state').textContent = label;
    $('of-global-state').dataset.tone = active ? 'info' : protectedStop ? 'bad' : q?.state === 'finished' ? (failed || held ? 'warn':'good') : 'muted';
    $('of-global-count').textContent = `변환 완료 ${done.toLocaleString()} / ${total.toLocaleString()} · 작업 진행 ${percentage}%`;
    $('of-global-track').setAttribute('aria-valuenow', String(percentage));
    $('of-global-fill').style.width = percentage + '%';
    const counts = [['완료',done,'good'],['보류',held,'warn'],['실패',failed,'bad'],['건너뜀',skipped,'muted']];
    $('of-global-counts').replaceChildren(...counts.map(([label,value,tone]) => { const chip=make('span',`${label} ${value}`);chip.className='of-status-chip';chip.dataset.tone=tone;return chip; }));
    if(q?.state==='finished'&&skipped)$('of-global-state').dataset.tone='muted';
    const running = (q?.items || []).filter(item => item.state === 'running');
    const names = running.map(item => item.name).filter(Boolean);
    let detail = protectedStop ? '보호 중단은 자동 재개하지 않습니다. 원인과 입력·결과를 확인해야 합니다.' : active ? `현재 ${names.join(' · ') || '문서 처리 중 · 이름 확인 대기'} · 문서 완료·검증된 구간을 저장합니다.` : q ? '완료 결과와 진행 기록을 보존합니다. 이어하기 때 원본·조건·결과를 다시 검증합니다.' : '문서 완료·검증된 PDF 구간을 저장합니다. 진행률은 품질 점수가 아닙니다.';
    if(q?.state==='finished'&&skipped)detail='전체 '+total+'개 중 '+done+'개 변환 완료, '+skipped+'개 제외. 전체 문서의 변환 완료를 뜻하지 않습니다. 남은 문서는 목록을 다시 분석해 선택할 수 있습니다.';
    if (typeof q?.protective_stop_reason === 'string' && /^[A-Z_0-9: -]{1,160}$/.test(q.protective_stop_reason)) detail += ' · ' + q.protective_stop_reason;
    $('of-global-detail').textContent = detail; $('of-global-detail').title = detail;
    // Outside the conversion tab an idle conversion bar only adds noise; active/resumable/protected states stay visible.
    $('of-global-progress').dataset.idle = String(!active && !protectedStop && !workspace.canResume && !['cancelled','interrupted','stopped'].includes(q?.state));
    $('of-global-stop').hidden = !active; $('of-global-stop').disabled = !!workspace.conversionBusy;
    $('of-global-resume').hidden = !workspace.canResume; $('of-global-resume').disabled = !!workspace.conversionBusy || !workspace.connected;
    if (typeof tellNow === 'function') tellNow({kind:'convert', shown:$('of-global-progress').dataset.idle !== 'true', active, stopped:protectedStop || ['cancelled','interrupted','stopped'].includes(q?.state),
      label, tone:$('of-global-state').dataset.tone, count:$('of-global-count').textContent, percent:percentage, detail,
      canStop:active && !workspace.conversionBusy, canResume:!!workspace.canResume && !workspace.conversionBusy && !!workspace.connected});
  }
  document.addEventListener('omniforge:workspace-status', event => paintProgress(event.detail || {}));
  document.addEventListener('omniforge:queue-status', event => paintProgress({queue:event.detail}));
  // Vault sync converts with the same library worker, so it never runs beside a document conversion: the server
  // refuses whichever starts second. It gets its own labelled line; vault_sync.js already polls the job and only
  // hands the latest answer here, so this adds no polling. A finished job stays until the vault tab is seen.
  // A stopped job (or, after a restart, the saved record of one) keeps its line and [이어하기] until resumed.
  const vault = {job:null,last:null,tab:null,seen:''};
  // 상단 "지금 하는 일" 한 줄(ux_shell.js, 2026-11-15)은 이 두 진행 줄이 이미 계산한 값을 그대로 받아 보인다. 이 줄들은 채워 두되 화면에서는 그 한 줄이 대신한다.
  function tellNow(detail) { if (typeof document !== 'undefined' && typeof CustomEvent === 'function') document.dispatchEvent(new CustomEvent('omniforge:now-job', {detail})); }
  function paintVault(data) {
    if (data && 'job' in data) vault.job = data.job || null;
    if (data && 'last' in data) vault.last = data.last || null;
    if (data && 'tab' in data) vault.tab = data.tab;
    const l = vault.last, record = !vault.job && l && ['stopped','interrupted'].includes(l.state);
    const j = vault.job || (record ? {id:'last:' + l.job_id, state:l.state, total:l.total, published:{length:integer(l.published)}, failed:[], remaining:l.remaining} : null);
    const active = ['converting','publishing'].includes(j?.state), stopping = active && !!j.stop_requested;
    const resumable = ['stopped','interrupted'].includes(j?.state);
    if (j && !active && !resumable && vault.tab === 'vault') vault.seen = j.id;
    const shown = !!j && (active || resumable || vault.seen !== j.id);
    $('of-global-vault').hidden = !shown; $('of-global-progress').dataset.vault = String(shown);
    $('of-global-vault-stop').hidden = !shown || !active || stopping; $('of-global-vault-resume').hidden = !shown || !resumable;
    if (!shown) { tellNow({kind:'vault', shown:false}); return; }
    const k = j.conversion?.counts || {}, total = integer(j.total), done = integer(k.completed) + integer(k.reused);
    const failed = integer(k.failed) + integer(k.deferred_failed) + integer(k.failure_blocked), saved = (j.published || []).length;
    const settled = j.state === 'converting' ? done + failed : resumable ? saved + (j.failed || []).length : total, percentage = total ? Math.min(settled < total ? 99 : 100, Math.round(settled / total * 100)) : 0;
    const state = $('of-global-vault-state');
    state.textContent = stopping ? '볼트에 넣기 · 멈추는 중' : {converting:'볼트에 넣기 · MD로 바꾸는 중',publishing:'볼트에 넣기 · 저장하는 중',finished:'볼트에 넣기 · 저장을 마쳤어요',failed:'볼트에 넣기 · 저장하지 못했어요',stopped:'볼트에 넣기 · 멈췄어요',interrupted:'볼트에 넣기 · 앱이 꺼져서 멈췄어요'}[j.state] || '볼트에 넣기';
    state.dataset.tone = active ? 'info' : j.state === 'finished' ? ((j.failed || []).length ? 'warn' : 'good') : resumable ? 'warn' : 'bad';
    const left = j.state === 'stopped' ? ` · 아직 저장하지 않은 문서 ${integer(j.remaining).toLocaleString()}개` : '';
    $('of-global-vault-count').textContent = j.state === 'converting' ? `MD로 바꾼 문서 ${done.toLocaleString()} / ${total.toLocaleString()}개${failed ? ` · 바꾸지 못한 문서 ${failed.toLocaleString()}개` : ''}` : j.state === 'interrupted' ? `고른 문서 ${total.toLocaleString()}개 중 일부만 저장됐어요` : `볼트에 저장한 노트 ${saved.toLocaleString()}개${(j.failed || []).length ? ` · 저장하지 못한 문서 ${j.failed.length.toLocaleString()}개` : ''}${left}`;
    $('of-global-vault-track').setAttribute('aria-valuenow', String(percentage));
    $('of-global-vault-fill').style.width = percentage + '%';
    const places = (j.state === 'converting' ? j.conversion?.active || [] : j.saving ? [j.saving] : []).filter(p => p?.name);
    const where = places.map(p => `${p.name} (폴더: ${p.folder || '원본 폴더 맨 위'})`).join(' · ');
    const detail = resumable ? '[이어하기]를 누르면 남은 문서만 다시 골라 저장해요. 이미 MD로 바꾼 문서는 다시 바꾸지 않아요.'
      : stopping ? (j.state === 'publishing' ? '지금 저장하는 노트까지 다 쓰고 멈춰요.' : '변환을 멈추고, 이미 MD로 바꾼 문서만 볼트에 저장한 뒤 멈춰요.')
      : !active ? '① 탭에서 저장한 노트와 저장하지 못한 문서를 확인할 수 있어요.'
      : (where ? `지금 ${where}` : j.state === 'converting' && j.conversion?.preparing?.name ? `지금 준비하는 문서 ${j.conversion.preparing.name} (폴더: ${j.conversion.preparing.folder || '원본 폴더 맨 위'})` : j.state === 'converting' ? '다음 문서를 준비하는 중이에요' : '저장할 노트를 확인하는 중이에요') + ' · 끝날 때까지 문서 변환은 시작할 수 없어요.';
    $('of-global-vault-detail').textContent = detail; $('of-global-vault-detail').title = detail;
    tellNow({kind:'vault', shown:true, state:j.state, active, stopping, resumable, label:state.textContent.replace(/^볼트에 넣기 · /, ''), tone:state.dataset.tone,
      count:$('of-global-vault-count').textContent, percent:percentage, detail, canStop:active && !stopping, canResume:resumable});
  }
  document.addEventListener('omniforge:vault-sync-status', event => paintVault({job:event.detail?.job, last:event.detail?.last}));
  document.addEventListener('omniforge:tab-changed', event => paintVault({tab:event.detail?.tab}));
  $('of-global-vault-open').onclick = () => $('of-tab-vault')?.click();
  $('of-global-vault-stop').onclick = () => window.OmniForgeVaultSync?.stop?.();
  $('of-global-vault-resume').onclick = () => { $('of-tab-vault')?.click(); window.OmniForgeVaultSync?.resume?.(); };
  // 문서 변환 lives inside ① as the folded 고급 area (2단위), so the progress-line buttons select it directly instead of clicking a tab.
  const showConversion = () => { window.OmniForgeWorkspaceTools?.selectTab?.('convert'); root.querySelector('[data-workspace="convert"]').click(); };
  $('of-global-stop').onclick = () => { showConversion(); if (!$('of-stop').disabled && !$('of-stop').hidden) $('of-stop').click(); };
  $('of-global-resume').onclick = () => { showConversion(); if (!$('of-main-action').disabled && workspace.canResume) $('of-main-action').click(); };
  function showInformation(title, message) {
    document.dispatchEvent(new CustomEvent('omniforge:information-dialog',{detail:{title,message}}));
  }
  $('of-product-about').onclick = () => showInformation('OmniForge 앱 정보','© 2026 파이맨. OmniForge '+(($('of-app-version')||{}).textContent||'')+'. 원본과 검증된 결과를 보존하는 문서 작업 도구입니다. 진행률은 문서 처리 건수이며 품질 점수가 아닙니다. 인증·네트워크·앱 외부 요청 표시는 각각 확인된 범위만 나타냅니다. 기존 제3자 라이선스와 고지는 배포 문서에서 확인할 수 있습니다.');
  $('of-safe-quit').onclick = () => {
    const bridge = window.webkit?.messageHandlers?.omniforgeNative;
    if (typeof bridge?.postMessage === 'function') bridge.postMessage({action:'quit'});
    else showInformation('저장 후 종료','브라우저 미리보기에서는 앱을 종료할 수 없습니다. 진행 저장·멈추기로 현재 변환의 중단을 요청한 뒤, OmniForge 앱 메뉴의 종료를 사용하세요. 저장 실패·보호 중단·작업 소유 미확인은 안전한 종료 완료로 표시하지 않습니다.');
  };
  paintProgress({});
  document.dispatchEvent(new CustomEvent('omniforge:request-workspace-status'));
})();
