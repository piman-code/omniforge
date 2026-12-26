/* design_parts.js — 그려진 화면 위에 덧입히는 꾸밈(2026-12-26).
 * 기존 요소·id·글자는 건드리지 않고 옆에 더하기만 한다: ① 폴더 칸의 아이콘과 짧은 경로, 빈 화면의 아이콘과 할 일 순서.
 * 긴 안내문은 첫 문장만 보이게 접고, 미리보기 목록에서 제목과 같은 말인 줄은 숨기고, ① 닫힌 단계 줄은 줄 전체를 누를 수 있게 한다.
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
  // 긴 안내문을 첫 문장과 나머지로 나눈다(vault_sync.js의 foldHint와 같은 규칙: 50자 넘고, '요.'·'다.' 뒤에서 자르고, 나머지가 10자 이상). 못 나누면 null.
  function splitHint(text) {
    const value = String(text == null ? '' : text), cut = value.search(/(요|다)\.\s/);
    if (value.length <= 50 || cut < 0 || cut > value.length - 10) return null;
    // 숨겨질 뒷부분에 주의·제한·범위를 알리는 말(않·못·막·바뀌·지우·삭제·모두·주의)이 있으면 접지 않는다. 그런 말은 늘 보여야 한다.
    if (/않|못|막|바뀌|바뀝|지우|지워|삭제|모두|주의/.test(value.slice(cut + 2))) return null;
    return [value.slice(0, cut + 2), value.slice(cut + 2)];
  }
  // 미리보기 목록의 '저장될 볼트 폴더'·'저장될 이름' 줄이 제목(폴더/이름)과 같은 말이면 true. 달라지면(이름 규칙 등) false라 그대로 보인다.
  function sameAsTitle(title, line) {
    const full = String(title == null ? '' : title).trim(), at = full.lastIndexOf('/'), dir = at < 0 ? '' : full.slice(0, at), name = full.slice(at + 1);
    const folder = /^저장될 볼트 폴더: (.*)$/.exec(String(line == null ? '' : line).trim()), note = /^저장될 이름: (.*)$/.exec(String(line == null ? '' : line).trim());
    if (folder) return dir ? folder[1] === dir : folder[1] === '(볼트 폴더 맨 위)';
    if (note) return !!name && note[1] === name;
    return false;
  }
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
    // 넓은 창에서 본문이 접혀 있으면(아직 전이든, 저장을 마친 뒤든) 오른쪽 칸이 제목 한 줄만 남지 않게 안내를 둔다.
    const want = wide.matches && (!body || body.hidden);
    let guide = card.querySelector(':scope>.of-pane-guide');
    if (!guide) {
      if (!want) return;
      guide = document.createElement('div'); guide.className = 'of-empty-guide of-pane-guide'; guide.setAttribute('aria-hidden', 'true');
      const line = document.createElement('span'), list = document.createElement('ol'); list.className = 'of-empty-steps';
      for (const head of card.parentElement.querySelectorAll('.of-step-card>.of-step-head>strong')) { const item = document.createElement('li'); item.textContent = head.textContent.trim(); list.append(item); }
      guide.append(icon('doc', 'of-empty-ic'), line, list); card.append(guide);
    }
    const own = sum ? sum.textContent.trim() : '', nowSum = card.parentElement.querySelector(':scope>.of-step-card[data-state=now]>.of-step-head>.of-step-sum');
    const line = guide.querySelector(':scope>span:not(.of-empty-ic)'), text = card.dataset.state === 'later' ? own : (nowSum && nowSum.textContent.trim()) || own;
    if (line.textContent !== text) line.textContent = text;
    if (guide.hidden !== !want) guide.hidden = !want;
    const cards = [...card.parentElement.querySelectorAll(':scope>.of-step-card')];
    guide.querySelectorAll('.of-empty-steps>li').forEach((item, i) => { const now = cards[i]?.dataset.state === 'now'; if (item.classList.contains('is-now') !== now) item.classList.toggle('is-now', now); });
  }
  // 설명 글 접기: ① 단계 안내는 vault_sync.js가 이미 접는다. 여기서는 같은 모양으로 ②③·변환 화면의 안내만 접는다.
  // 경고·결과·확인 문구, 버튼·링크·입력이 든 글, label 안의 글, 빈 화면 안내는 접지 않는다. 펼친 글은 다시 그려져도 펼쳐 둔다.
  // 기존 JS가 글을 다시 쓰면 자식이 사라지므로 다시 접는다(표식을 남기지 않는다: 남기면 다시 쓴 글이 영영 안 접힌다).
  const opened = new Set();
  let foldCount = 0;
  function foldNotes() {
    for (const p of root.querySelectorAll('.of-step-hint, .of-note-hint, .of-convert-advanced-note, .of-rule-group>small')) {
      if (p.children.length || p.classList.contains('of-empty-guide') || p.hasAttribute('role')) continue;
      if (p.closest('#of-vault-steps') && !p.matches('.of-vault-done>.of-step-hint')) continue;   // ① 단계 안내는 vault_sync.js가 접는다. '지난 저장' 상자의 안내만 여기서 접는다.
      if (p.closest('label, dialog, [role=alert], [role=status], [role=dialog], .of-step-state, .of-step-confirm, .of-empty-guide, .of-note-diffs, .of-note-recovery-record')) continue;
      const full = p.textContent, parts = splitHint(full);
      if (!parts) continue;
      const rest = document.createElement('span'), more = document.createElement('button'), open = opened.has(full);
      rest.className = 'of-hint-rest'; rest.textContent = parts[1]; rest.id = (p.id || 'of-fold-' + (++foldCount)) + '-rest'; rest.hidden = !open;
      more.type = 'button'; more.className = 'link of-hint-more'; more.textContent = open ? '접기' : '자세히'; more.setAttribute('aria-expanded', String(open)); more.setAttribute('aria-controls', rest.id);
      more.addEventListener('click', () => {
        const show = more.getAttribute('aria-expanded') !== 'true';
        more.setAttribute('aria-expanded', String(show)); more.textContent = show ? '접기' : '자세히'; rest.hidden = !show;
        if (show) opened.add(full); else opened.delete(full);
      });
      p.replaceChildren(parts[0], rest, more);
    }
  }
  // 미리보기 목록: 제목과 같은 말인 줄만 숨긴다. 글자는 그대로 두고 hidden만 건다.
  function trimRows() {
    for (const line of root.querySelectorAll('#of-vault-list small')) {
      const title = line.parentElement.querySelector(':scope>strong');
      if (!title) continue;
      const same = sameAsTitle(title.textContent, line.textContent);
      if (line.hidden !== same && (same || line.dataset.trimmed)) { line.hidden = same; line.dataset.trimmed = 'true'; }
    }
  }
  // ① 닫힌 단계 줄: 줄 어디를 눌러도 그 줄의 [보기]/[고치기] 버튼을 누른 것과 같다. 버튼이 숨었거나 꺼져 있으면 아무 일도 없다.
  // (②③·변환 화면의 단계 줄은 flow_steps.js가 이미 줄 전체를 받는다.)
  root.addEventListener('click', event => {
    const head = event.target.closest?.('#of-vault-steps .of-step-card:not([data-state=now])>.of-step-head');
    if (!head || event.target.closest('button, a, input, select, textarea, label, summary')) return;
    const fix = head.querySelector(':scope>.of-step-fix');
    if (fix && !fix.hidden && !fix.disabled) fix.click();
  });
  // 저장 중 진행 한 줄: 넓은 두 칸에서 저장이 도는 동안 오른쪽 미리보기 카드 머리 아래에, 위 띠가 말하는 진행 글을 그대로 옮겨 적는다.
  // 띠와 같은 말이라 낭독에서는 뺀다(aria-hidden). 띠의 글이 바뀔 때마다 관찰자가 다시 부른다.
  function dressLive() {
    const card = document.getElementById('of-vault-step-3'), head = card && card.querySelector(':scope>.of-step-head');
    if (!head) return;
    const band = document.getElementById('of-flow-step'), saving = document.getElementById('of-vault-step-4');
    const body = card.querySelector(':scope>.of-step-body');   // 펼쳐 둔 것은 볼트 저장이 돌 때뿐이라, 다른 작업의 띠 글은 옮기지 않는다
    const running = wide.matches && card.dataset.state === 'done' && !!body && !body.hidden && !!band && band.dataset.tone === 'run' && !!saving && saving.dataset.state === 'now';
    let live = card.querySelector(':scope>.of-pane-live');
    if (!live) {
      if (!running) return;
      live = document.createElement('p'); live.className = 'of-pane-live'; live.setAttribute('aria-hidden', 'true'); head.after(live);
    }
    const parts = running ? ['of-now-what', 'of-now-detail'].map(id => document.getElementById(id)).filter(el => el && !el.hidden).map(el => el.textContent.trim()).filter(Boolean) : [];
    const text = parts.join(' · ');
    if (live.textContent !== text) live.textContent = text;
    if (live.hidden !== !running) live.hidden = !running;
  }
  // 글자 기호 바꿔 끼우기: 버튼 끝의 ' ▾'는 그린 꺾쇠로, 탭 앞의 ①②③은 숫자 배지로. 소스의 글자는 그대로이고(검사·다른 코드가 읽는다) 화면에 그려진 뒤에만 바꾼다.
  // 기존 코드가 버튼 글자를 다시 쓰면 다시 끼운다. 이 버튼들의 글자를 읽어 판단하는 코드는 없다(2026-12-26 확인).
  const MARKS = '①②③';
  function swapGlyphs() {
    for (const button of root.querySelectorAll('#of-more, .of-recent-toggle, #of-ruleset-open')) {
      const last = button.lastChild;
      if (!last || last.nodeType !== 3 || !last.textContent.endsWith(' ▾')) continue;
      last.textContent = last.textContent.slice(0, -2);
      const caret = document.createElement('span'); caret.className = 'of-caret'; caret.setAttribute('aria-hidden', 'true'); button.append(caret);
    }
    for (const tab of root.querySelectorAll('#of-tab-vault, #of-tab-mask, #of-tab-links')) {
      const first = tab.firstChild, at = first && first.nodeType === 3 ? MARKS.indexOf(first.textContent.charAt(0)) : -1;
      if (at < 0 || first.textContent.charAt(1) !== ' ') continue;
      first.textContent = first.textContent.slice(2);
      const no = document.createElement('span'); no.className = 'of-tab-no'; no.textContent = String(at + 1) + ' '; tab.prepend(no);   // 끝 공백은 화면에 안 보이고 낭독 이름('1 문서를…')에만 들어간다
    }
    const tagline = document.getElementById('of-tagline');   // 탭 이름 세 개와 같은 말이라 화면에서만 뺀다
    if (tagline && !tagline.hidden) tagline.hidden = true;
  }
  // 관찰자는 변경을 묶어서 한 번 부른다. dress는 바꿀 것이 없으면 아무것도 건드리지 않으므로 자기 변경에 한 번 더 불린 뒤 멈춘다.
  // (requestAnimationFrame은 가려진 창에서 돌지 않아 쓰지 않는다.)
  const dress = () => { dressFolders(); dressHints(); dressPane(); dressLive(); foldNotes(); trimRows(); swapGlyphs(); };
  new MutationObserver(dress).observe(root, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['class', 'hidden'] });
  wide.addEventListener('change', dress);
  dress();
})();
