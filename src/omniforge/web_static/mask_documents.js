/* ② 개인정보 가리기 · ② 단계 카드 맨 위의 ‘가릴 노트’ 목록.
 * 폴더를 고르면 그 안의 노트(.md)를 보여 주고, 가릴 노트만 고를 수 있게 한다. 기본은 전체 선택.
 * 평소에는 한 줄(‘가릴 노트 · 12개 모두 선택’)로 접혀 있고, 일부만 고른 상태면 펼쳐서 보여 준다.
 * 선택은 폴더 전체 기준으로 기억한다(쪽을 넘기거나 이름으로 찾아도 유지).
 *   전체에서 몇 개만 뺀 상태: {all:true,  excluded_ids:[…]}
 *   몇 개만 고른 상태:        {all:false, ids:[…]}
 * 노트 id는 상대 경로의 해시라서, 같은 폴더를 다시 열어도 같은 노트는 같은 id다.
 * 목록을 보려고 연 범위(scope)는 더 쓰지 않게 되면 서버에서 지운다(discard).
 */
(function (root) {
  'use strict';
  const PAGE = 100, LIMIT = 10000;

  // ------------------------------------------------------------------ model (pure; also loaded by the Node tests)
  const fresh = () => ({all:true, picked:new Set()});
  function chosen(sel, total) { return sel.all ? Math.max(0, total - sel.picked.size) : sel.picked.size; }
  function isOn(sel, id) { return sel.all ? !sel.picked.has(id) : sel.picked.has(id); }
  // Keeps the shorter of the two lists when a choice reaches everything or nothing.
  function toggle(sel, id, on, total) {
    const next = {all:sel.all, picked:new Set(sel.picked)};
    if (next.all === on) next.picked.delete(id); else next.picked.add(id);
    if (!next.all && total > 0 && next.picked.size >= total) return fresh();
    if (next.all && total > 0 && next.picked.size >= total) return {all:false, picked:new Set()};
    return next;
  }
  function payload(sel) { return sel.all ? {all:true, ids:[], excluded_ids:[...sel.picked]} : {all:false, ids:[...sel.picked], excluded_ids:[]}; }
  function fromPayload(value) {
    if (!value || typeof value !== 'object' || value.all !== false && value.all !== true) return fresh();
    const list = value.all ? value.excluded_ids : value.ids;
    return {all:value.all, picked:new Set(Array.isArray(list) ? list.filter(x => typeof x === 'string') : [])};
  }
  function issue(sel, total) {
    if (total > 0 && chosen(sel, total) < 1) return '가릴 노트를 하나 이상 고르세요.';
    if (sel.picked.size > LIMIT) return '노트를 하나씩 고르거나 뺄 수 있는 수는 ' + LIMIT.toLocaleString() + '개까지예요. 폴더를 나누거나 전체 선택으로 진행하세요.';
    return '';
  }
  function countText(sel, total, found, query) {
    const n = chosen(sel, total), base = n === total ? '노트 ' + total.toLocaleString() + '개 모두 선택' : total.toLocaleString() + '개 중 ' + n.toLocaleString() + '개 선택';
    return query ? base + ' · ‘' + query + '’ ' + found.toLocaleString() + '개 찾음' : base;
  }
  function sizeText(bytes) { const n = Number(bytes) || 0; return n < 1024 ? n + ' B' : n < 1048576 ? (n / 1024).toFixed(n < 10240 ? 1 : 0) + ' KB' : (n / 1048576).toFixed(1) + ' MB'; }
  const model = Object.freeze({PAGE, LIMIT, fresh, chosen, isOn, toggle, payload, fromPayload, issue, countText, sizeText});
  if (typeof module === 'object' && module.exports) { module.exports = {model}; return; }

  // ------------------------------------------------------------------ page wiring
  const doc = root.document, host = doc.getElementById('of-draft');
  if (!host) { root.OmniForgeMaskDocuments = {model}; return; }
  const tools = () => root.OmniForgeWorkspaceTools;
  const md = (operation, body) => tools().mdBatch(operation, body);
  const make = (tag, text, cls) => { const el = doc.createElement(tag); if (text !== undefined) el.textContent = text; if (cls) el.className = cls; return el; };
  const nfc = s => String(s ?? '').normalize('NFC');

  const s = {folder:'', scope:'', owned:false, total:0, found:0, items:[], offset:0, query:'', sel:fresh(), loading:false, error:'', note:'', seq:0, locked:false, wanted:null};

  const box = make('details', undefined, 'of-mask-docs'); box.id = 'of-mask-docs'; box.hidden = true;
  const head = make('div', undefined, 'of-mask-docs-head');
  const allLabel = make('label', undefined, 'of-check'), allBox = make('input'), count = make('span', '', 'of-mask-docs-count');
  allBox.type = 'checkbox'; allBox.id = 'of-mask-docs-all'; allLabel.append(allBox, make('span', '전체 선택'));
  count.id = 'of-mask-docs-count'; count.setAttribute('role', 'status');
  const search = make('input'); search.type = 'search'; search.id = 'of-mask-docs-search'; search.placeholder = '노트 이름으로 찾기'; search.setAttribute('aria-label', '노트 이름으로 찾기'); search.autocomplete = 'off';
  const onlyFound = make('button', '찾은 노트만 고르기'); onlyFound.type = 'button'; onlyFound.id = 'of-mask-docs-only-found';
  const again = make('button', '목록 새로 읽기'); again.type = 'button'; again.id = 'of-mask-docs-reload';
  head.append(allLabel, search, onlyFound, again);
  const title = make('summary'); title.id = 'of-mask-docs-title'; title.append(make('strong', '가릴 노트'), count, make('span', '골라서 가리기', 'of-mask-docs-open'));
  const list = make('ul', undefined, 'of-mask-docs-list'); list.id = 'of-mask-docs-list'; list.setAttribute('aria-label', '가릴 노트');
  const foot = make('div', undefined, 'of-mask-docs-foot');
  const prev = make('button', '이전'), next = make('button', '다음'), range = make('span', '', 'of-mask-docs-range'), status = make('small', '', 'of-note');
  prev.type = next.type = 'button'; prev.id = 'of-mask-docs-prev'; next.id = 'of-mask-docs-next'; range.id = 'of-mask-docs-range'; status.id = 'of-mask-docs-status'; status.setAttribute('role', 'status');
  foot.append(prev, range, next, status);
  box.append(title, head, list, foot);
  host.append(box);

  // picked: the choice itself changed (a preview made for the old choice no longer fits); otherwise only the counts did.
  function changed(picked = true) { tools()?.maskDocumentsChanged?.(picked); }
  function release(scope, owned) { if (scope && owned) md('discard', {scope_id:scope}).catch(() => {}); }

  function render() {
    const total = s.total, n = chosen(s.sel, total), busy = s.locked || s.loading;
    allBox.checked = total > 0 && n === total; allBox.indeterminate = n > 0 && n < total; allBox.disabled = busy || !total;
    count.textContent = s.loading && !s.items.length ? '노트를 읽고 있어요…' : total ? countText(s.sel, total, s.found, s.query) : s.error ? '' : '이 폴더에 노트(.md)가 없어요.';
    search.disabled = s.locked || !total; onlyFound.hidden = !s.query || !s.found; onlyFound.disabled = busy; again.disabled = busy || !s.folder;
    list.replaceChildren();
    for (const item of s.items) {
      const li = make('li'), label = make('label', undefined, 'of-check'), check = make('input'), name = make('span', undefined, 'of-mask-docs-name');
      const cut = item.name.lastIndexOf('/') + 1;
      check.type = 'checkbox'; check.checked = isOn(s.sel, item.id); check.disabled = busy; check.dataset.id = item.id;
      // The list is rebuilt on every change: the keyboard stays on the box it just pressed.
      check.onchange = () => { s.sel = toggle(s.sel, item.id, check.checked, s.total); s.note = ''; render(); list.querySelector('input[data-id="' + item.id + '"]')?.focus(); changed(); };
      if (cut) name.append(make('small', item.name.slice(0, cut), 'of-subpath'));
      name.append(item.name.slice(cut));
      label.append(check, name); li.append(label, make('small', sizeText(item.bytes), 'of-mask-docs-size')); list.append(li);
    }
    if (!s.items.length && total && s.query && !s.loading) list.append(make('li', '‘' + s.query + '’이(가) 이름에 든 노트가 없어요.', 'of-mask-docs-empty'));
    const pages = s.found > PAGE;
    prev.hidden = next.hidden = range.hidden = !pages;
    prev.disabled = busy || s.offset < 1; next.disabled = busy || s.offset + PAGE >= s.found;
    range.textContent = pages ? (s.offset + 1).toLocaleString() + '–' + Math.min(s.offset + PAGE, s.found).toLocaleString() + ' / ' + s.found.toLocaleString() : '';
    status.textContent = s.error || issue(s.sel, total) || s.note;
    status.dataset.kind = s.error || issue(s.sel, total) ? 'warn' : '';
    // A partial choice, or anything the user must read, is never left folded away.
    if (total && n < total || s.error || s.note) box.open = true;
  }

  async function page(offset) {
    if (!s.scope) return;
    const seq = ++s.seq, scope = s.scope; s.loading = true; render();
    try {
      const value = await md('documents', {scope_id:scope, offset, limit:PAGE, query:s.query});
      if (seq !== s.seq) return;
      s.items = value.items || []; s.offset = value.offset || 0; s.found = value.total || 0; s.total = value.scope_total ?? s.total; s.error = '';
    } catch (error) {
      if (seq !== s.seq) return;
      s.items = []; s.error = tools()?.readable?.(error) || '노트 목록을 읽지 못했어요.';
    } finally { if (seq === s.seq) { s.loading = false; render(); } }
  }

  // Opens the folder afresh. keep: the current choice stays (ids are stable for the same paths).
  async function open(keep) {
    const folder = s.folder, seq = ++s.seq, before = [s.scope, s.owned];
    if (!keep) s.sel = fresh();
    s.items = []; s.offset = 0; s.found = 0; s.error = ''; s.note = ''; s.loading = true; s.scope = ''; s.owned = false; render();
    release(...before);
    if (!folder) { s.loading = false; s.total = 0; render(); return; }
    try {
      const value = await md('open', {input_root:folder, recursive:true});
      if (seq !== s.seq || folder !== s.folder) { release(value.id, true); return; }
      s.scope = value.id; s.owned = true; s.total = value.total || 0;
      if (s.wanted) await only(s.wanted, seq);
      if (seq !== s.seq) return;
      s.loading = false; await page(0);
      // The step summary reads the new count; a first load changes nothing a preview depends on.
      changed(false);
    } catch (error) {
      if (seq !== s.seq) return;
      s.total = 0; s.loading = false; s.error = tools()?.readable?.(error) || '폴더를 읽지 못했어요.'; render();
    }
  }

  // File drop: start with just the dropped notes ticked (names are relative to the folder).
  async function only(names, seq) {
    const wanted = new Set(names.map(nfc)), ids = new Set(); s.wanted = null;
    for (const name of wanted) {
      // Many notes can hold the same words: read on until the exact name turns up.
      for (let offset = 0, found = false; !found && offset < 50 * PAGE; offset += PAGE) {
        const value = await md('documents', {scope_id:s.scope, offset, limit:PAGE, query:name});
        if (seq !== s.seq) return;
        for (const item of value.items || []) if (nfc(item.name) === name) { ids.add(item.id); found = true; }
        if (!value.has_more) break;
      }
    }
    if (ids.size && ids.size < s.total) { s.sel = {all:false, picked:ids}; s.note = '끌어온 노트만 골라 두었어요. 다른 노트도 체크하면 함께 가려요.'; }
    else if (!ids.size) s.note = '끌어온 파일을 노트 목록에서 찾지 못해 전체를 골라 두었어요.';
  }

  async function pickFound() {
    if (!s.query || s.locked || s.loading) return;
    const seq = ++s.seq, ids = new Set(), was = JSON.stringify(payload(s.sel)); s.loading = true; render();
    try {
      for (let offset = 0; offset < LIMIT + PAGE; offset += PAGE) {
        const value = await md('documents', {scope_id:s.scope, offset, limit:PAGE, query:s.query});
        if (seq !== s.seq) return;
        for (const item of value.items || []) ids.add(item.id);
        if (!value.has_more) break;
      }
      if (ids.size) { s.sel = ids.size >= s.total ? fresh() : {all:false, picked:ids}; s.note = ''; }
    } catch (error) { if (seq === s.seq) s.error = tools()?.readable?.(error) || '노트 목록을 읽지 못했어요.'; }
    finally { if (seq === s.seq) { s.loading = false; render(); if (JSON.stringify(payload(s.sel)) !== was) changed(); } }
  }

  allBox.onchange = () => { s.sel = allBox.checked ? fresh() : {all:false, picked:new Set()}; s.note = ''; render(); changed(); };
  let typing = 0;
  search.oninput = () => { clearTimeout(typing); typing = setTimeout(() => { const q = search.value.trim(); if (q === s.query) return; s.query = q; page(0); }, 200); };
  onlyFound.onclick = pickFound;
  again.onclick = () => { if (!s.locked && !s.loading) open(true); };
  prev.onclick = () => page(Math.max(0, s.offset - PAGE));
  next.onclick = () => page(s.offset + PAGE);

  const api = {
    model, box,
    // Called on every step render with the tab's folder: a new folder starts over with everything ticked.
    sync(folder) { folder = folder || ''; if (folder === s.folder && !s.wanted) return; s.folder = folder; s.query = ''; search.value = ''; open(false); },
    setLocked(value) { value = !!value; if (value === s.locked) return; s.locked = value; render(); },
    // Kept until the next folder is opened (the drop chooses the folder right after this).
    preselect(names) { s.wanted = Array.isArray(names) && names.length ? names : null; },
    selection: () => payload(s.sel),
    issue: () => s.loading && !s.scope ? '노트 목록을 읽는 중이에요. 잠시 뒤 다시 눌러 주세요.' : issue(s.sel, s.total),
    summary: folder => folder === s.folder && s.scope && !s.error ? {total:s.total, chosen:chosen(s.sel, s.total)} : null,
    // A preview opened the folder again: list from that scope now (its job keeps it), and drop ours.
    rebind(scope) {
      if (!scope?.id || scope.id === s.scope) return;
      release(s.scope, s.owned); s.scope = scope.id; s.owned = false; s.total = scope.total ?? s.total; page(s.offset);
    },
    // A preview brought back from the records: its folder, its scope and the notes it was made for.
    restore(folder, job) {
      if (!job?.scope_id) return;
      ++s.seq; release(s.scope, s.owned);
      s.folder = folder || ''; s.scope = job.scope_id; s.owned = false; s.total = job.scope_total || job.selected_documents || 0;
      s.sel = fromPayload(job.selection); s.query = ''; search.value = ''; s.error = ''; s.note = ''; s.wanted = null; page(0);
    },
    // The server refused the choice: the folder's notes changed since the list was read.
    stale() { s.note = '폴더의 노트가 바뀌어 목록을 새로 읽고 전체를 골라 두었어요. 고른 노트를 확인한 뒤 다시 눌러 주세요.'; const note = s.note; open(false).then(() => { s.note = note; render(); }); },
  };
  root.OmniForgeMaskDocuments = api;
  render();
})(typeof window === 'object' ? window : globalThis);
