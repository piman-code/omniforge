/* Recent folders (2026-10-22): a small "최근 폴더 ▾" list right after each tab's folder button, five per tab, newest first.
 * The list lives on the local server (folders/recent*), never in browser storage. Only a folder picked in the folder
 * dialog or from this list is recorded; typed and dropped paths are not. A listed folder that is gone is not
 * chosen: the user is told and it leaves the list. Choosing goes through step_common.chooseFolder (same server check
 * and undo bar as a drop). The list is read when it is opened, so a screen that never opens it makes no request. */
(function (root) {
  'use strict';
  const LIMIT = 5, TABS = ['convert', 'md', 'mask', 'links'];
  const EMPTY = '아직 최근 폴더가 없어요.', GONE = '폴더를 찾을 수 없어요. 최근 목록에서 뺐어요.', BUSY = '지금은 폴더를 바꿀 수 없어요. 작업이 끝나거나 멈춘 뒤 다시 하세요.';
  const folderName = path => String(path || '').split('/').filter(Boolean).at(-1) || String(path || '');
  // The server's list, checked again on screen: absolute, one line, no repeats, five at most.
  function clean(paths) {
    if (!Array.isArray(paths)) return null;
    const seen = new Set();
    for (const p of paths) if (typeof p !== 'string' || !p.startsWith('/') || /[\0-\x1f\x7f]/.test(p) || seen.has(p)) return null; else seen.add(p);
    return paths.slice(0, LIMIT);
  }
  // A folder that is no longer there (or is not a folder any more) leaves the list; other errors keep it.
  const gone = error => /^(?:WORKSPACE_FOLDER_NOT_FOUND|DIRECTORY_NOT_FOUND|DIRECTORY_REQUIRED|INPUT_ROOT_NOT_FOUND)$/.test(String(error?.code || error?.message || ''));
  const model = Object.freeze({LIMIT, TABS, EMPTY, GONE, BUSY, folderName, clean, gone});
  if (typeof module === 'object' && module.exports) { module.exports = {model}; return; }

  const doc = root.document;
  const $ = id => doc.getElementById(id);
  const make = (tag, text, cls) => { const el = doc.createElement(tag); if (text !== undefined) el.textContent = text; if (cls) el.className = cls; return el; };
  const tools = () => root.OmniForgeWorkspaceTools, steps = () => root.OmniForgeStepCommon;
  const currentTab = () => tools()?.snapshot?.().tab;
  const readable = error => tools()?.readable?.(error) || String(error?.message || error || '확인 필요');
  const cache = {};
  // Only real changes are written: the page watches these attributes, and a same-value write would wake it again.
  const set = (el, prop, value) => { if (el[prop] !== value) el[prop] = value; };
  // Each tab's folder button. MD and privacy share one button, so its list follows the open tab.
  const ANCHORS = [['of-convert-pick', () => 'convert'], ['of-folder', tab => (tab === 'md' || tab === 'mask') ? tab : null], ['of-links-pick', () => 'links']];
  const boxes = new Map();

  // ② (4단위, 2026-11-03) shows the folders of both older lists, the privacy tab's first and then the MD tab's;
  // a new pick is recorded under the one key `mask`, and a gone folder leaves both lists.
  const SOURCES = tab => tab === 'mask' ? ['mask', 'md'] : [tab];
  async function load(tab) {
    const merged = [];
    for (const key of SOURCES(tab)) {
      const value = await tools().api('folders/recent', {tab:key});
      const paths = clean(value?.paths);
      if (!paths) throw Error('WORKSPACE_RECENT_INVALID');
      for (const p of paths) if (!merged.includes(p)) merged.push(p);
    }
    return (cache[tab] = merged.slice(0, LIMIT));
  }
  // Called by each tab's own picker once the folder is really chosen. A failed record never blocks the choice.
  async function record(tab, path) {
    if (!TABS.includes(tab) || typeof path !== 'string' || !path.startsWith('/')) return null;
    try { const value = await tools().api('folders/recent-add', {tab, path}); const paths = clean(value?.paths); if (paths) cache[tab] = paths; return paths; }
    catch (_) { return null; }
  }
  async function forget(tab, path) {
    for (const key of SOURCES(tab)) { try { await tools().api('folders/recent-remove', {tab:key, path}); } catch (_) {} }
    if (cache[tab]) cache[tab] = cache[tab].filter(p => p !== path);
  }

  function control(anchorId) {
    const box = make('div', undefined, 'of-recent'), toggle = make('button', '최근 폴더 ▾', 'of-recent-toggle'), menu = make('div', undefined, 'of-recent-menu'), status = make('small', undefined, 'of-recent-status');
    const key = anchorId.replace(/^of-/, '');
    box.id = 'of-recent-' + key; toggle.id = box.id + '-toggle'; menu.id = box.id + '-menu'; status.id = box.id + '-status';
    toggle.type = 'button'; toggle.setAttribute('aria-expanded', 'false'); toggle.setAttribute('aria-controls', menu.id); toggle.setAttribute('aria-haspopup', 'true');
    menu.hidden = true; menu.setAttribute('role', 'group'); menu.setAttribute('aria-label', '최근 폴더'); status.setAttribute('role', 'status'); status.hidden = true;
    box.append(toggle, menu, status);
    const self = {box, toggle, menu, status, tab:null, pending:false, epoch:0};
    const say = text => { if (status.textContent !== (text || '')) status.textContent = text || ''; set(status, 'hidden', !text); };
    function close() { set(menu, 'hidden', true); if (toggle.getAttribute('aria-expanded') !== 'false') toggle.setAttribute('aria-expanded', 'false'); }
    function paint(tab, paths) {
      menu.replaceChildren();
      if (!paths.length) { menu.append(make('p', EMPTY, 'of-recent-empty')); return; }
      for (const path of paths) {
        const item = make('button', undefined, 'of-recent-item');
        item.type = 'button'; item.title = path; item.dataset.path = path; item.setAttribute('aria-label', folderName(path) + ' · ' + path);
        item.append(make('strong', folderName(path), 'of-recent-name'), make('small', path, 'of-recent-path'));
        item.onclick = () => use(tab, path);
        menu.append(item);
      }
    }
    async function open() {
      const tab = self.tab, epoch = ++self.epoch; if (!tab) return;
      menu.hidden = false; toggle.setAttribute('aria-expanded', 'true'); say('');
      if (cache[tab]) paint(tab, cache[tab]); else menu.replaceChildren(make('p', '최근 폴더를 불러오고 있어요…', 'of-recent-empty'));
      try { const paths = await load(tab); if (epoch === self.epoch && self.tab === tab && !menu.hidden) paint(tab, paths); }
      catch (_) { if (epoch === self.epoch && !menu.hidden && !cache[tab]) menu.replaceChildren(make('p', '최근 폴더를 읽지 못했어요. [폴더 고르기]는 그대로 쓸 수 있어요.', 'of-recent-empty')); }
    }
    async function use(tab, path) {
      close();
      if (self.pending) return;
      const s = steps(), anchor = $(anchorId);
      if (currentTab() !== tab || !s?.canChoose?.(tab) || anchor?.disabled) { say(BUSY); return; }
      self.pending = true; sync(); say('폴더를 확인하고 있어요…');
      try {
        const chosen = await s.chooseFolder(tab, path);
        say('‘' + folderName(chosen) + '’ 폴더를 골랐어요.');
        await record(tab, chosen || path);
      } catch (error) {
        if (gone(error)) { await forget(tab, path); say(GONE); }
        else say(readable(error));
      } finally { self.pending = false; sync(); }
    }
    toggle.onclick = () => { if (menu.hidden) void open(); else close(); };
    box.addEventListener('keydown', event => { if (event.key === 'Escape' && !menu.hidden) { event.stopPropagation(); close(); toggle.focus(); } });
    doc.addEventListener('click', event => { if (!menu.hidden && !box.contains(event.target)) close(); });
    self.close = close; self.say = say;
    return self;
  }

  // Keep each list right after its folder button (cards move the buttons) and in step with the button's state.
  function sync() {
    const tab = currentTab();
    for (const [anchorId, tabOf] of ANCHORS) {
      const anchor = $(anchorId); let self = boxes.get(anchorId);
      if (!anchor) { if (self) self.box.hidden = true; continue; }
      if (!self) { self = control(anchorId); boxes.set(anchorId, self); }
      if (anchor.nextElementSibling !== self.box) anchor.after(self.box);
      const owner = tabOf(tab);
      if (owner !== self.tab) { self.epoch++; self.close(); self.say(''); self.tab = owner; }
      set(self.box, 'hidden', !owner || anchor.hidden);
      if (self.box.dataset.recentTab !== (owner || '')) self.box.dataset.recentTab = owner || '';
      set(self.toggle, 'disabled', anchor.disabled || self.pending);
      if (self.toggle.disabled) self.close();
    }
  }
  let queued = false;
  function schedule() { if (queued) return; queued = true; Promise.resolve().then(() => { queued = false; sync(); }); }
  root.OmniForgeRecentFolders = Object.freeze({model, record, sync});
  function start() {
    sync();
    const app = $('of-draft') || doc.body;
    new MutationObserver(schedule).observe(app, {subtree:true, childList:true, attributes:true, attributeFilter:['disabled', 'hidden']});
    for (const name of ['omniforge:tab-changed', 'omniforge:workspace-rendered']) doc.addEventListener(name, schedule);
  }
  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', start); else start();
})(globalThis);
