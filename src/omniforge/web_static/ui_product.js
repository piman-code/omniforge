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
    const section = (title, ...items) => { const box = make('section'); box.append(make('strong', title), ...items.filter(Boolean)); menu.append(box); return box; };
    section('작업 저장·불러오기', jobbar);
    section('화면 설정', header.querySelector('.of-theme-modes'), $('of-layout-modes'));
    const tools = section('기타', $('of-screen-reset'));
    tools.id = 'of-more-tools';
    wrap.append(toggle, menu); header.append(wrap);
    const show = open => { menu.hidden = !open; toggle.setAttribute('aria-expanded', String(open)); };
    toggle.onclick = () => show(menu.hidden);
    // Buttons that open a dialog close the menu; theme, layout and save buttons keep it open to show their status.
    menu.addEventListener('click', event => { const button = event.target.closest?.('button'); if (button && (button.dataset.closesMenu === 'true' || ['of-job-load','of-job-storage','of-new-work','of-screen-reset','of-workspace-top','of-workspace-bottom'].includes(button.id))) show(false); });
    document.addEventListener('click', event => { if (!menu.hidden && !wrap.contains(event.target)) show(false); });
    document.addEventListener('keydown', event => { if (event.key === 'Escape' && !menu.hidden) { show(false); toggle.focus(); } });
    window.OmniForgeMoreMenu = {menu, tools, show};
  }
  installMoreMenu(root.querySelector('.of-top'));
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
