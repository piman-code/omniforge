/* 스크롤 이동 화살표 (2026-10-24): 실제로 스크롤할 수 있는 큰 영역마다 오른쪽 가운데에 ↑/↓를 띄운다.
 * 맨 위에서는 ↓만, 맨 아래에서는 ↑만, 넘치는 내용이 없으면 숨긴다. 누르면 그 영역 하나만 움직인다.
 * 버튼은 대상 안에 넣지 않고 #of-draft 끝의 고정 층에 둔다(목록은 다시 그려지면 자식이 바뀌므로).
 * 주기 폴링은 없다: 스크롤(passive)·창 크기·탭/화면 변경·DOM 변화가 있을 때만 rAF 한 번으로 다시 잰다. */
(() => {
  'use strict';
  const d = document, w = window;
  // 큰 작업 영역만. 작은 상자(비교 칸·보고서 등)는 넣지 않는다.
  const TARGETS = [
    ['#of-dialog-body', '팝업 내용'], ['.of-review-source', '원문'], ['.of-review-note', '변환 결과'],
    ['.of-list-expanded', '크게 본 목록'], ['#of-results', '목록'], ['#of-note-filename-results', '결과'], ['#of-smart-panel', '추천'],
    ['.of-structure-scroll', '구조 미리보기'], ['#of-links-panel .of-tools-card', '노트끼리 잇기'], ['#of-links-panel', '노트끼리 잇기'],
    ['#of-vault-panel', '볼트에 넣기'], ['.of-side-scroll', '작업 옵션'], ['#of-panel', '작업 화면'],
  ];
  const SELECTOR = TARGETS.map(([s]) => s).join(','), EDGE = 4, MIN_H = 160, MIN_W = 120, MIN_OVER = 40, MIN_VISIBLE = 80, GAP = 8;
  const app = d.getElementById('of-draft');
  if (!app) return;
  const layer = d.createElement('div');
  layer.id = 'of-scroll-jump-layer';
  app.append(layer);
  const groups = new Map(), sized = new WeakSet();
  const resize = typeof w.ResizeObserver === 'function' ? new w.ResizeObserver(() => schedule()) : null;
  let frame = 0;

  function labelOf(el) {
    for (const [sel, label] of TARGETS) if (matches(el, sel)) return label;
    return '이 영역';
  }
  function matches(el, sel) { try { return !!el.matches?.(sel); } catch { return false; } }
  function setHidden(el, hidden) { if (el.hidden !== hidden) el.hidden = hidden; }
  // 넘치는 내용이 있고 화면에 보이는 큰 스크롤 영역인가
  function scrollable(el) {
    if (!el.getClientRects().length) return false;
    const overflow = w.getComputedStyle(el).overflowY;
    if (overflow !== 'auto' && overflow !== 'scroll') return false;
    return el.clientHeight >= MIN_H && el.clientWidth >= MIN_W && el.scrollHeight - el.clientHeight > MIN_OVER;
  }
  function edge(el) {
    const max = el.scrollHeight - el.clientHeight;
    if (max <= MIN_OVER) return 'none';
    if (el.scrollTop <= EDGE) return 'top';
    if (el.scrollTop >= max - EDGE) return 'bottom';
    return 'middle';
  }
  // 대화창이 열려 있으면 그 안만, 크게 보기 중이면 키운 목록 안만 버튼을 둔다(뒤쪽 화면은 가려져 있으므로).
  function scope() {
    for (const id of ['of-overlay']) { const o = d.getElementById(id); if (o && !o.hidden) return o; }
    return app.querySelector('.of-list-expanded') || app;
  }
  function jump(el, bottom) { el.scrollTop = bottom ? el.scrollHeight : 0; schedule(); }
  function group(el) {
    let g = groups.get(el);
    if (g) return g;
    const box = d.createElement('div'), up = d.createElement('button'), down = d.createElement('button'), label = labelOf(el);
    box.className = 'of-scroll-jump'; box.setAttribute('role', 'group'); box.setAttribute('aria-label', label + ' 스크롤 이동');
    for (const [button, text, bottom] of [[up, '↑', false], [down, '↓', true]]) {
      button.type = 'button'; button.textContent = text;
      button.setAttribute('aria-label', label + ' 맨 ' + (bottom ? '아래로' : '위로')); button.title = label + ' 맨 ' + (bottom ? '아래로' : '위로');
      button.onclick = () => {
        jump(el, bottom);
        // 누른 버튼이 끝에 닿아 사라지면 키보드 포커스를 반대쪽 버튼으로 옮긴다.
        if (d.activeElement === button) w.requestAnimationFrame(() => { if (button.hidden) (bottom ? up : down).focus?.(); });
      };
    }
    box.append(up, down); layer.append(box);
    g = {box, up, down}; groups.set(el, g);
    if (resize && !sized.has(el)) { resize.observe(el); sized.add(el); }
    return g;
  }
  function depth(el) { let n = 0; for (let e = el.parentElement; e; e = e.parentElement) n++; return n; }
  function measure() {
    frame = 0;
    const root = scope(), seen = new Set(), placed = [];
    // 안쪽 영역부터 자리를 잡고, 바깥 영역 버튼이 같은 자리에 겹치면 바깥 쪽을 숨긴다.
    const found = [...app.querySelectorAll(SELECTOR)].filter(el => !layer.contains(el) && root.contains(el) && scrollable(el)).sort((a, b) => depth(b) - depth(a));
    // 층은 #of-draft 안에 있어 글자 크기(zoom)를 함께 받는다. 화면 좌표를 층 좌표로 바꾸는 배율.
    const base = layer.getBoundingClientRect(), scale = (layer.offsetWidth && base.width / layer.offsetWidth) || 1;
    for (const el of found) {
      const state = edge(el), g = group(el);
      seen.add(el);
      const r = el.getBoundingClientRect();
      let top = Math.max(r.top, base.top), bottom = Math.min(r.bottom, base.bottom), right = Math.min(r.right, base.right);
      // 바깥 스크롤 영역에 잘린 부분은 보이는 구간에서 뺀다.
      for (const outer of found) if (outer !== el && outer.contains(el)) { const o = outer.getBoundingClientRect(); top = Math.max(top, o.top); bottom = Math.min(bottom, o.bottom); right = Math.min(right, o.right); }
      setHidden(g.up, state === 'top'); setHidden(g.down, state === 'bottom');
      const scroll = Math.max(0, el.offsetWidth - el.clientWidth) * scale;
      // 숨어 있던 묶음은 잴 수 없으므로 보일 버튼 수(1개/2개)와 CSS 크기(760px 이하 26px)로 계산한다.
      const size = (w.innerWidth || 1200) <= 760 ? 26 : 30, buttons = state === 'middle' ? 2 : 1;
      const width = (g.box.offsetWidth || size) * scale, height = (g.box.offsetHeight || buttons * size + (buttons - 1) * 4) * scale;
      const x = right - scroll - GAP * scale - width, y = (top + bottom) / 2 - height / 2;
      const box = {x, y, x2:x + width, y2:y + height};
      const clash = placed.some(p => p.x < box.x2 && box.x < p.x2 && p.y < box.y2 && box.y < p.y2);
      if (state === 'none' || bottom - top < MIN_VISIBLE || clash) { setHidden(g.box, true); continue; }
      placed.push(box);
      g.box.style.transform = 'translate(' + Math.round((x - base.left) / scale) + 'px,' + Math.round((y - base.top) / scale) + 'px)';
      setHidden(g.box, false);
    }
    for (const [el, g] of groups) if (!seen.has(el)) {
      if (el.isConnected === false) { g.box.remove(); groups.delete(el); resize?.unobserve(el); sized.delete(el); }
      else setHidden(g.box, true);
    }
  }
  function schedule() { if (!frame) frame = w.requestAnimationFrame(measure); }
  // 상단 [더보기]의 [맨 위로]/[맨 아래로]: 지금 화살표가 보이는 영역 가운데 가장 큰 하나만 움직인다.
  function jumpMain(bottom) {
    if (frame) { w.cancelAnimationFrame?.(frame); measure(); }
    let best = null, area = 0;
    for (const [el, g] of groups) if (!g.box.hidden) { const r = el.getBoundingClientRect(), a = r.width * r.height; if (a > area) { area = a; best = el; } }
    if (best) jump(best, bottom);
    return !!best;
  }

  d.addEventListener('scroll', schedule, {capture:true, passive:true});
  w.addEventListener('resize', schedule, {passive:true});
  for (const type of ['omniforge:tab-changed', 'omniforge:workspace-rendered', 'omniforge:layout-changed']) d.addEventListener(type, schedule);
  if (typeof w.MutationObserver === 'function') {
    // 화살표 층 안의 변화(위치·숨김)는 다시 재지 않는다(되먹임 방지).
    new w.MutationObserver(records => { if (records.some(r => !layer.contains(r.target))) schedule(); })
      .observe(app, {childList:true, subtree:true, attributes:true, attributeFilter:['hidden', 'class']});
  }
  schedule();
  w.OmniForgeScrollJump = Object.freeze({refresh:schedule, measure, edge, jumpMain});
})();
