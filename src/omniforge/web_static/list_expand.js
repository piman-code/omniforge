/* 목록 크게 보기 (2026-10-24): 긴 목록 영역을 화면 거의 전체로 키웠다가 되돌린다.
 * 같은 요소에 클래스만 붙였다 떼므로 체크·정렬·페이지 이동 상태와 이벤트가 그대로 남는다(복제 없음).
 * 평소에는 아무 일도 하지 않는다: Esc 감시는 키운 동안에만 붙인다. */
(() => {
  'use strict';
  const d = document, OPEN = 'of-list-expanded', LOCK = 'of-list-expand-lock';
  let current = null;
  const root = () => d.documentElement;
  // 열린 대화창(열 조건·문서 미리보기 등)이 있으면 Esc는 그 창이 먼저 받는다.
  const dialogOpen = () => { const o = d.getElementById('of-overlay'); return !!o && !o.hidden; };
  function onKey(event) {
    if (event.key !== 'Escape' || !current || dialogOpen()) return;
    event.preventDefault?.(); collapse();
  }
  function paint(entry, on) {
    entry.zone.classList[on ? 'add' : 'remove'](OPEN);
    entry.button.textContent = on ? entry.close : entry.open;
    entry.button.setAttribute('aria-pressed', String(on));
    entry.button.title = on ? '원래 크기로 돌아가요 (Esc)' : '이 목록을 화면 가득 크게 봐요';
  }
  function expand(entry) {
    if (current === entry) return;
    if (current) collapse();
    current = entry; paint(entry, true);
    root()?.classList.add(LOCK); d.addEventListener('keydown', onKey);
    entry.button.focus?.(); entry.onChange?.(true);
  }
  function collapse() {
    const entry = current; if (!entry) return;
    current = null; paint(entry, false);
    root()?.classList.remove(LOCK); d.removeEventListener('keydown', onKey);
    entry.button.focus?.(); entry.onChange?.(false);
  }
  // zone: 키울 목록 영역(같은 요소), button: 그 영역 안의 [크게 보기] 버튼
  function attach(zone, button, options = {}) {
    const entry = {zone, button, open:options.open || '크게 보기', close:options.close || '작게 보기', onChange:options.onChange};
    button.type = 'button'; button.classList.add('of-list-expand');
    if (zone.id) button.setAttribute('aria-controls', zone.id);
    paint(entry, false);
    button.onclick = () => { if (current === entry) collapse(); else expand(entry); };
    return Object.freeze({expanded:() => current === entry, collapse:() => { if (current === entry) collapse(); }});
  }
  window.OmniForgeListExpand = Object.freeze({attach, collapse, expanded:() => !!current});

  // ① 안 문서 변환(고급 영역)의 문서 목록(표·열 정렬·체크·페이지 이동이 든 오른쪽 결과 영역)
  const button = d.getElementById('of-results-expand'), zone = button?.closest?.('.of-result');
  if (button && zone) attach(zone, button);
  // 다른 탭으로 가면 원래 크기로 돌린다(탭을 바꿀 때만 한 번 실행).
  d.addEventListener('omniforge:tab-changed', () => collapse());
})();
