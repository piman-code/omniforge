/* design_parts.js — 그려진 화면 위에 덧입히는 꾸밈(2026-12-26).
 * 기존 요소·id·글자는 건드리지 않고 옆에 더하기만 한다: ① 폴더 칸의 아이콘과 짧은 경로, 빈 화면의 아이콘과 할 일 순서.
 * 할 일 순서의 글은 새로 짓지 않고 그 탭의 단계 카드 제목을 읽어 쓴다. 이 파일을 빼면 예전 모양으로 돌아간다. */
(() => {
  'use strict';
  // ---- pure ----
  // 전체 경로에서 사용자 홈을 떼고 마지막 세 칸만 ' › '로 잇는다. 전체 경로는 화면에 따로 남는다.
  function breadcrumb(path) {
    let parts = String(path == null ? '' : path).trim().split('/').filter(Boolean);
    if (!parts.length) return '';
    if (parts[0] === 'Users' && parts.length > 2) parts = parts.slice(2);
    else if (parts[0] === 'Users' && parts.length === 2) parts = parts.slice(1);
    return (parts.length > 3 ? '… › ' : '') + parts.slice(-3).join(' › ');
  }
  // 첫 문장이 '…세요.'로 끝나는 글만 '기다리는 안내'로 본다. 확인 중(…)·결과·멈춤 문장에는 할 일 순서를 붙이지 않는다.
  function idleHint(text) { return new RegExp('^[^.…]*세요\\.').test(String(text == null ? '' : text).trim()); }
  // ---- dressing ----
  const root = document.getElementById('of-draft');
  if (!root) return;
  const SVG = 'http://www.w3.org/2000/svg';
  const ICONS = { folder: 'M3 7h6l2 2h10v10H3z', doc: 'M7 3h7l5 5v13H7zM14 3v5h5M10 13h6M10 17h6' };
  const icon = (name, cls) => {
    const box = document.createElement('span'), svg = document.createElementNS(SVG, 'svg'), line = document.createElementNS(SVG, 'path');
    box.className = cls; box.setAttribute('aria-hidden', 'true'); svg.setAttribute('viewBox', '0 0 24 24'); line.setAttribute('d', ICONS[name]);
    svg.append(line); box.append(svg); return box;
  };

  function dressFolders() {
    for (const box of root.querySelectorAll('.of-vault-folder')) {
      const path = box.querySelector('.of-vault-path'), label = box.querySelector(':scope>div>strong'), slot = box.querySelector('.of-vault-slot');
      if (!path || !label || !slot) continue;
      if (!label.querySelector(':scope>.of-folder-ic')) label.prepend(icon('folder', 'of-folder-ic'));
      let short = box.querySelector('.of-path-short');
      if (!short) { short = document.createElement('div'); short.className = 'of-path-short'; short.setAttribute('aria-hidden', 'true'); slot.before(short); }
      const value = path.classList.contains('is-empty') ? '' : breadcrumb(path.textContent);
      if (short.textContent !== value) short.textContent = value;
      if (short.hidden !== !value) short.hidden = !value;
    }
  }
  function dressHints() {
    for (const hint of root.querySelectorAll('.of-empty, p.of-note-hint[id$="-intro"]')) {
      if (hint.hidden || hint.querySelector(':scope>.of-empty-ic')) continue;
      const text = hint.textContent;
      hint.classList.add('of-empty-guide'); hint.prepend(icon('doc', 'of-empty-ic'));
      if (!idleHint(text)) continue;
      let scope = hint.parentElement; while (scope && scope !== root && !scope.querySelector('.of-step-card')) scope = scope.parentElement;
      const names = [...(scope || root).querySelectorAll('.of-step-card')].filter(card => !card.hidden && !card.closest('.of-steps[hidden]')).map(card => card.querySelector('.of-step-head>strong')?.textContent.trim()).filter(Boolean);
      if (names.length < 2) continue;
      const list = document.createElement('ol'); list.className = 'of-empty-steps';
      for (const name of names) { const item = document.createElement('li'); item.textContent = name; list.append(item); }
      hint.append(list);
    }
  }
  // ① 두 칸일 때 오른쪽(3단계)이 아직 비어 있으면 그 카드의 요약 문장과 다섯 단계 이름으로 안내를 채운다. 미리보기가 생기면 숨긴다.
  const wide = window.matchMedia('(min-width:1100px)');
  function dressPane() {
    const card = document.getElementById('of-vault-step-3');
    if (!card) return;
    const body = card.querySelector(':scope>.of-step-body'), sum = card.querySelector('.of-step-sum');
    const want = wide.matches && card.dataset.state === 'later' && (!body || body.hidden);
    let guide = card.querySelector(':scope>.of-pane-guide');
    if (!guide) {
      if (!want) return;
      guide = document.createElement('div'); guide.className = 'of-empty-guide of-pane-guide'; guide.setAttribute('aria-hidden', 'true');
      const line = document.createElement('span'), list = document.createElement('ol'); list.className = 'of-empty-steps';
      for (const head of card.parentElement.querySelectorAll('.of-step-card>.of-step-head>strong')) { const item = document.createElement('li'); item.textContent = head.textContent.trim(); list.append(item); }
      guide.append(icon('doc', 'of-empty-ic'), line, list); card.append(guide);
    }
    const line = guide.querySelector(':scope>span:not(.of-empty-ic)'), text = sum ? sum.textContent.trim() : '';
    if (line.textContent !== text) line.textContent = text;
    if (guide.hidden !== !want) guide.hidden = !want;
  }
  // 관찰자는 변경을 묶어서 한 번 부른다. dress는 바꿀 것이 없으면 아무것도 건드리지 않으므로 자기 변경에 한 번 더 불린 뒤 멈춘다.
  // (requestAnimationFrame은 가려진 창에서 돌지 않아 쓰지 않는다.)
  const dress = () => { dressFolders(); dressHints(); dressPane(); };
  new MutationObserver(dress).observe(root, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['class', 'hidden'] });
  wide.addEventListener('change', dress);
  dress();
})();
