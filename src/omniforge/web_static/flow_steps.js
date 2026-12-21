/* Step cards for the conversion tab (approved test view, 2026-10-20).
 * `model` holds the pure decisions — which card is open, which single button is primary, card summaries and
 * the read-only lines a finished card shows. `cards()`/`paint()` build and update the same three-card markup the
 * MD and privacy tabs use. No network, storage or file access here. */
(function (root) {
  'use strict';
  const num = value => Number.isFinite(Number(value)) ? Math.max(0, Math.trunc(Number(value))) : 0;
  const count = value => num(value).toLocaleString('ko-KR');
  const ORDER = {auto:'자동 추천 · 작은 파일부터', list:'현재 목록 순서대로', engine:'엔진별로 묶어서', small:'용량 순 · 작은 파일부터', large:'용량 순 · 큰 파일부터', folder:'폴더별로 · 파일명순'};
  const NAMING = {plain:'원본 파일명.md', brand:'원본 파일명_omniforge.md', date:'원본 파일명_생성날짜.md'};
  const formatName = value => String(value || '').replace(/^\./, '').toUpperCase() || '그 외';

  // Which cards are finished, open, fixable or viewable. Same rules as the MD/privacy step cards.
  function cardStates(step, auto, final, locked) {
    return [1, 2, 3].map(k => {
      const state = final ? 'done' : k === step ? 'now' : k < step || k < auto ? 'done' : 'later';
      const open = k === step || k === 3 && final;
      return {k, state, open, fix: state === 'done' && k !== step && !locked, peekable: state === 'done' && !open};
    });
  }

  // ---- Conversion tab. Input: workspace.js conversionView() (server-owned library/queue plus local selection). ----
  function convertCounts(q) {
    const c = q?.counts || {}, done = num(c.completed) + num(c.reused), failed = num(c.failed) + num(c.deferred_failed) + num(c.failure_blocked), skipped = num(c.skipped);
    return {done, newly:num(c.completed), reused:num(c.reused), failed, skipped, total:num(q?.total), settled:done + failed + skipped};
  }
  function convertPhase(v) {
    const q = v.queue;
    if (q?.worker_active) return v.cancelPending || q.cancel_pending ? 'stopping' : 'running';
    if (v.starting) return 'starting';
    if (q && q.state === 'stopped' && q.resume_allowed !== true) return 'protected';
    if (v.mayResume) return 'paused';
    if (q && !v.selectionDirty && q.state === 'finished') return 'finished';
    return '';
  }
  function convertAuto(v, phase) {
    if (!v.input || !v.library) return 1;
    return phase ? 3 : 2;
  }
  const CONVERT_LOCKED = ['starting', 'running', 'stopping', 'paused', 'protected'];
  function convertPrimary(step, v, phase) {
    if (step === 1) return v.input && v.library ? 'next1' : v.busy ? null : 'folder';
    if (step === 2) return 'next2';
    const c = convertCounts(v.queue);
    return {'':'run', paused:'run', finished:c.failed > 0 && v.retryable ? 'retry' : c.done > 0 ? 'open' : null}[phase] ?? null;
  }
  function convertSummary(k, v, phase) {
    const totals = v.library?.analysis?.totals || {}, c = convertCounts(v.queue);
    if (k === 1) return !v.input ? '아직 안 고름' : !v.library ? (v.busy ? '폴더 확인 중…' : '다시 확인 필요') : count(totals.files ?? v.library.total) + '개 문서';
    if (k === 2) return !v.library ? '폴더 고른 뒤' : phase && v.queue ? count(c.total) + '개 대상' : count(v.selected) + '개 선택';
    return {'':'새 MD로 저장', starting:'준비 중', running:'변환 중', stopping:'멈추는 중', paused:'멈춤 · 이어하기 가능', protected:'보호 중단', finished:c.failed ? '끝 · 실패 ' + count(c.failed) + '개' : '완료'}[phase] || '확인 필요';
  }
  function convertFormats(v) {
    return (v.library?.analysis?.formats || []).filter(f => num(f.files) > 0).map(f => formatName(f.format) + ' ' + count(f.files));
  }
  function convertUnsupported(v) {
    const source = v.library?.analysis?.unsupported_formats || v.library?.ignored_formats || {};
    return Object.entries(source).filter(([, n]) => num(n) > 0).map(([format, n]) => ({name:formatName(format === 'other' ? '' : format), files:num(n)}));
  }
  function convertPeek(k, v, phase) {
    const totals = v.library?.analysis?.totals || {}, unsupported = convertUnsupported(v).reduce((sum, x) => sum + x.files, 0);
    if (k === 1) return [['입력 폴더', v.input || '미확인'], ['찾은 문서', count(totals.files ?? v.library?.total) + '개 (하위 폴더 포함)'], ...(unsupported ? [['건너뜀', count(unsupported) + '개 · 지원하지 않는 형식']] : [])];
    if (k === 2) {
      const formats = convertFormats(v);
      return [['대상', phase && v.queue ? count(convertCounts(v.queue).total) + '개' : count(v.selected) + '개 선택'], ['변환 범위', v.compare ? '아직 변환 안 된 것만 · 기존 결과 폴더와 비교' : '모두 변환'], ...(formats.length ? [['형식', formats.join(' · ')]] : []),
        ['순서', ORDER[v.order] || '자동 추천'], ['긴 PDF', v.splitPdf === false ? '나누지 않음' : '자동 분할·재결합'], ['PDF 표', v.markdownWithHtml ? 'HTML로 보존' : '기본 방식']];
    }
    return [['저장 위치', v.library?.output_root || '미확인'], ['MD 이름', NAMING[v.naming] || NAMING.plain]];
  }

  // A card head's summary stays on one line: a long folder name (the part before " · ") loses its middle,
  // the rest stays whole. The full text goes to the tooltip.
  function shortSummary(text, max = 28) {
    const value = String(text ?? ''), chars = [...value];
    if (chars.length <= max) return value;
    const cut = value.indexOf(' · '), head = [...(cut > 0 ? value.slice(0, cut) : value)], rest = cut > 0 ? value.slice(cut) : '';
    const room = Math.max(9, max - [...rest].length);
    if (head.length <= room) return value;
    const front = Math.ceil((room - 1) * 0.6), back = room - 1 - front;
    return head.slice(0, front).join('') + '…' + head.slice(head.length - back).join('') + rest;
  }

  const model = Object.freeze({shortSummary, cardStates, convertCounts, convertPhase, convertAuto, convertPrimary, convertSummary, convertPeek, convertFormats, convertUnsupported, CONVERT_LOCKED,
    ORDER, NAMING});

  // ---- DOM: three cards with a number, title, summary, [고치기], read-only peek, body (content + actions). ----
  function cards(doc, prefix, handlers) {
    const make = (tag, text, cls) => { const el = doc.createElement(tag); if (text !== undefined) el.textContent = text; if (cls) el.className = cls; return el; };
    const box = make('div', undefined, 'of-steps of-flow-steps'), list = {};
    box.id = prefix + '-steps';
    for (const k of [1, 2, 3]) {
      const card = make('section', undefined, 'of-step-card'), head = make('div', undefined, 'of-step-head'), number = make('span', String(k), 'of-step-num'), name = make('strong'), sum = make('span', undefined, 'of-step-sum'), fix = make('button', '고치기', 'of-step-fix'), peek = make('div', undefined, 'of-step-peek'), body = make('div', undefined, 'of-step-body'), content = make('div', undefined, 'of-step-content'), actions = make('div', undefined, 'of-step-actions');
      card.id = prefix + '-step-' + k; name.id = card.id + '-title'; sum.id = card.id + '-summary'; fix.id = card.id + '-fix'; fix.type = 'button'; peek.id = card.id + '-peek'; body.id = card.id + '-body'; actions.id = card.id + '-actions';
      peek.hidden = true; number.setAttribute('aria-hidden', 'true'); card.setAttribute('aria-labelledby', name.id);
      fix.onclick = event => { event.stopPropagation(); handlers.fix(k); };
      // A finished card opens a read-only summary when its head is clicked; [고치기] stays the only way back into editing.
      head.addEventListener('click', event => { if (!event.target?.closest?.('.of-step-fix')) handlers.peek(k); });
      head.addEventListener('keydown', event => { if ((event.key === 'Enter' || event.key === ' ') && event.target === head) { event.preventDefault(); handlers.peek(k); } });
      head.append(number, name, sum, fix); body.append(content, actions); card.append(head, peek, body); box.append(card);
      list[k] = {card, head, number, name, sum, fix, peek, body, content, actions};
    }
    return {box, list};
  }
  // view: {step, auto, final, locked, names{k}, summaries{k}, peek{k:bool}, peekLines(k)->[[label,text]]}
  function paint(doc, built, view) {
    const make = (tag, text, cls) => { const el = doc.createElement(tag); if (text !== undefined) el.textContent = text; if (cls) el.className = cls; return el; };
    for (const s of cardStates(view.step, view.auto, view.final, view.locked)) {
      const c = built.list[s.k], open = s.peekable && !!view.peek[s.k];
      c.card.dataset.state = s.state; c.card.dataset.peekable = String(s.peekable);
      c.name.textContent = view.names[s.k]; c.number.textContent = s.state === 'done' ? '✓' : String(s.k); setSummary(c.sum, view.summaries[s.k], view.titles?.[s.k]);
      c.body.hidden = !s.open; c.fix.hidden = !s.fix;
      if (s.peekable) { c.head.setAttribute('role', 'button'); c.head.setAttribute('tabindex', '0'); c.head.setAttribute('aria-expanded', String(open)); c.head.setAttribute('aria-controls', c.peek.id); c.head.title = open ? '요약 접기' : '고르신 내용 보기'; }
      else for (const a of ['role', 'tabindex', 'aria-expanded', 'aria-controls', 'title']) c.head.removeAttribute(a);
      c.peek.hidden = !open;
      if (open) c.peek.replaceChildren(...view.peekLines(s.k).map(([label, text]) => { const p = make('p', undefined, 'of-step-peek-line'); p.append(make('span', label, 'of-step-peek-label'), make('span', text)); return p; }));
    }
  }
  function setSummary(el, text, full) {
    const value = String(text ?? ''), short = shortSummary(value);
    el.textContent = short;
    if (full || short !== value) el.title = String(full || value); else el.removeAttribute('title');
  }
  // Exactly one strong button per tab; the attribute is separate from the MD/privacy cards' data-step-primary.
  function markPrimary(scope, button) {
    for (const el of scope.querySelectorAll('[data-flow-primary]')) if (el !== button) el.removeAttribute('data-flow-primary');
    if (button) button.dataset.flowPrimary = 'true';
  }

  const api = Object.freeze({model, cards, paint, markPrimary, setSummary});
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.OmniForgeFlowSteps = api;
})(globalThis);
