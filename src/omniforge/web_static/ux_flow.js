/* Work-flow conveniences (2026-10-21) on top of the convenience API (docs/CONVENIENCE-API-20261020.md):
 * 1 job-end notices, 2 "하던 작업 이어서", 3 rule sets, 4 next-tab relay, 5 open the result, 6 what a restore point
 * changed, 11 time left, 13 backup space, 14 job history search.
 * `model` holds the pure decisions and wording (node tests). The DOM part only reads app state, asks the local server
 * and fills existing inputs. It never deletes a file, a backup or a restore record, never starts or resumes a job by
 * itself, and the restore buttons of the 되돌리기 기록 keep their own conditions. */
(function (root) {
  'use strict';
  const TAB_NAME = {convert:'문서 변환', md:'MD 일괄 정리', mask:'개인정보 가리기', structure:'노트끼리 잇기'};
  // 4단위 (2026-11-03): the server's md records (typed find/replace rules) open ②, where those rules live now.
  const UI_TAB = {convert:'convert', md:'mask', mask:'mask', structure:'links'};
  const SERVER_TAB = {convert:'convert', md:'md', mask:'mask', links:'structure'};
  const STATE_NAME = {running:'진행 중', waiting_review:'확인 기다림', completed:'완료', failed:'실패', cancelled:'멈춤', interrupted:'중간에 멈춤',
    stale:'원본이 바뀌어 멈춤', rolled_back:'되돌림', not_started:'시작 전', unavailable:'기록 확인 불가'};
  const NEXT_LABEL = {md:'이 결과로 MD 일괄 정리', mask:'이 결과로 개인정보 가리기', structure:'이 결과로 노트끼리 잇기'};
  const num = value => Number.isFinite(Number(value)) ? Math.max(0, Math.trunc(Number(value))) : 0;
  const count = value => num(value).toLocaleString('ko-KR');
  const folderName = path => String(path || '').split('/').filter(Boolean).at(-1) || String(path || '');
  const samePath = (a, b) => !!a && !!b && String(a).replace(/\/+$/, '') === String(b).replace(/\/+$/, '');
  function when(value) {
    const d = value instanceof Date ? value : new Date(value);
    return Number.isNaN(d.getTime()) ? '' : d.toLocaleString('ko-KR', {month:'numeric', day:'numeric', hour:'2-digit', minute:'2-digit'});
  }
  const pad = n => String(n).padStart(2, '0');
  const localDay = value => { const d = new Date(value); return Number.isNaN(d.getTime()) ? '' : d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()); };

  // ---- 11. time left: shown only when the server has an estimate ----
  function etaText(timeLeft) {
    if (!timeLeft || timeLeft.estimate === false) return null;
    const seconds = Number(timeLeft.eta_seconds);
    if (!Number.isFinite(seconds) || seconds < 0) return null;
    if (seconds < 60) return '1분 미만 남음';
    const minutes = Math.round(seconds / 60);
    if (minutes < 60) return '약 ' + minutes + '분 남음';
    const hours = Math.floor(minutes / 60), rest = minutes % 60;
    return '약 ' + hours + '시간' + (rest ? ' ' + rest + '분' : '') + ' 남음';
  }
  function etaFor(items, tab) {
    const servers = tab === 'mask' ? ['md', 'mask'] : [SERVER_TAB[tab]];
    const item = (items || []).find(x => servers.includes(x?.tab) && x.worker_active !== false);
    return item ? etaText(item.time_left) : null;
  }

  // ---- 2. unfinished work, one per tab ----
  const dismissKey = r => [r?.tab, r?.job_id, r?.state].join(':');
  function resumeItems(summary, dismissed = new Set()) {
    const out = [];
    for (const server of ['convert', 'md', 'mask', 'structure']) {
      const r = summary?.tabs?.[server]?.unfinished;
      if (!r || typeof r !== 'object' || dismissed.has(dismissKey(r))) continue;
      const counted = Number.isFinite(r.processed) && Number.isFinite(r.total) && r.total > 0;
      out.push({key:dismissKey(r), server, tab:UI_TAB[server], record:r,
        title:TAB_NAME[server] + ' · ' + (STATE_NAME[r.state] || '확인 필요'),
        detail:[r.input_root ? '폴더 ‘' + folderName(r.input_root) + '’' : '', counted ? '처리 ' + count(r.processed) + ' / ' + count(r.total) + '개' : '', when(r.updated_at || r.created_at)].filter(Boolean).join(' · ')});
    }
    return out;
  }
  function unavailableText(summary) {
    const names = (summary?.unavailable_sources || []).map(x => TAB_NAME[x?.source] || '일부').filter(Boolean);
    return names.length ? '기록을 읽지 못한 곳: ' + [...new Set(names)].join(', ') + '. 그 탭은 직접 열어 확인하세요.' : '';
  }
  // What the user is told after [이어서 하기] took them to the tab. Nothing restarts on its own.
  function resumeGuide(record, outcome = {}) {
    if (outcome.error) return '그 탭으로 옮겼지만 폴더를 바꾸지 못했어요. ' + outcome.error;
    switch (record?.state) {
      case 'running': return '작업이 아직 진행 중이에요. ③ 카드에서 진행 상황을 보세요.';
      case 'waiting_review': return outcome.restored ? '미리보기를 다시 불러왔어요. ② 카드에서 확인한 뒤 적용하세요.' : '그 폴더로 옮겼어요. 미리보기를 새로 만들어 확인하세요.';
      // A stopped MD/가리기 check resumes from card ② ([이어서 확인]); apply, structure and conversion jobs from card ③.
      case 'interrupted': case 'cancelled': case 'not_started': return (record.kind === 'md_scan' ? '② 카드의 [이어서 확인]' : '③ 카드의 이어서 하기 버튼') + '을 누르면 멈춘 곳부터 계속해요. 앱이 저절로 시작하지는 않아요.';
      case 'stale': return '원본이 바뀌어 멈춘 작업이에요. 미리보기를 새로 만들어 확인하세요.';
      case 'failed': return '끝나지 못한 작업이에요. ③ 카드에서 이유를 확인하세요.';
      default: return '그 탭으로 옮겼어요.';
    }
  }

  // ---- 1. notices ----
  function noticeView(item) {
    const tone = item?.state === 'completed' ? 'good' : item?.state === 'failed' ? 'bad' : 'warn';
    const missed = item?.delivered === false || !!item?.delivery_error;
    return {tone, text:String(item?.message || '작업 상태가 바뀌었어요.'), extra:missed ? 'macOS 알림은 보내지 못해 앱 안에만 보여요.' : ''};
  }
  function notifyStatus(settings) {
    if (!settings) return '알림 설정을 확인하지 못했어요.';
    if (settings.damaged) return '알림 설정 파일이 손상돼 기본값(켬)으로 보여요. 다시 고르면 새로 저장해요.';
    if (settings.watcher_active === false) return '알림 감시가 꺼져 있어 지금은 알림이 오지 않아요. 앱을 다시 켜 보세요.';
    return settings.enabled ? num(settings.min_seconds) + '초 넘게 걸린 작업이 끝나거나 멈추면 알려요. 직접 멈춘 작업은 알리지 않아요.' : '알림이 꺼져 있어요.';
  }
  const TEST_NOTE = '시험 알림을 보냈어요. 화면 위에 보이지 않으면 시스템 설정 → 알림에서 ‘OmniForge’ 알림을 허용하세요. 목록에 OmniForge가 없으면 ‘스크립트 편집기’를 허용하세요.';

  // ---- 3. rule sets: loading replaces the current rules, never merges ----
  const RULE_KIND = {md:'찾기·바꾸기', mask:'가리기', mixed:'찾기·가리기 섞임'};
  // ② (4단위) takes every kind: a saved 찾기·바꾸기 set, a 가리기 set or a mixed one; loading still replaces all current rules.
  const ruleSetFits = (tab, kind) => tab === 'md' ? kind === 'md' : tab === 'mask' ? ['md', 'mask', 'mixed'].includes(kind) : false;
  function ruleSetLine(item) {
    return [RULE_KIND[item?.kind] || '규칙', '규칙 ' + count(item?.rule_count) + '개', item?.updated ? when(Number(item.updated) * 1000) + ' 저장' : ''].filter(Boolean).join(' · ');
  }
  function replaceNotice(current, item) {
    return '불러오면 지금 규칙 ' + count(current) + '개를 빼고 ‘' + String(item?.name || '') + '’의 규칙 ' + count(item?.rule_count) + '개로 바꿔요. 두 규칙을 합치지 않아요. 지금 미리보기는 다시 만들어야 해요.';
  }
  function ruleName(text) {
    const value = String(text ?? '').trim();
    if (!value) return {ok:false, reason:'세트 이름을 입력하세요.'};
    if (value.length > 100) return {ok:false, reason:'세트 이름은 100자까지 쓸 수 있어요.'};
    if (/[\u0000-\u001f\u007f]/.test(value)) return {ok:false, reason:'이름에 줄바꿈이나 쓸 수 없는 문자가 있어요.'};
    return {ok:true, name:value};
  }
  const undoRuleText = (name, before) => ({title:'규칙 세트 ‘' + name + '’로 바꿨어요', detail:'이전 규칙 ' + count(before) + '개는 되돌리기로 되살릴 수 있어요.', action:'되돌리기 · 불러오기 전 규칙으로'});

  // ---- 4/5. the result of a finished job ----
  function pickFinished(records, folder) {
    const latest = (records || []).find(r => samePath(r?.input_root, folder));
    return latest && latest.state === 'completed' && latest.output_root ? latest : null;
  }
  // Obsidian opens only a vault it already knows (its own vault list); the server says whether this folder is in one.
  const obsidianOpenable = o => o?.openable === true;
  function obsidianHint(o) {
    if (!o) return '';
    const finder = ' · Finder에서 보기를 쓰세요.';
    if (o.installed === false || o.reason === 'not_installed') return 'Obsidian이 이 Mac에 설치되어 있지 않아 열 수 없어요' + finder;
    if (obsidianOpenable(o)) return 'Obsidian 볼트 ‘' + (o.vault_name || folderName(o.vault_root)) + '’ 안의 폴더예요.';
    if (o.reason === 'not_registered' && o.vault_root) return '이 폴더는 볼트 ‘' + folderName(o.vault_root) + '’ 안에 있지만 Obsidian에 아직 등록되지 않아 열 수 없어요. Obsidian에서 그 폴더를 볼트로 한 번 연 뒤 다시 확인하거나' + finder.replace(' · ', ' ');
    return '이 폴더는 Obsidian 볼트 밖이라 열 수 없어요' + finder;
  }
  function resultView(info) {
    return {path:String(info?.path || ''), name:folderName(info?.path),
      // md and mask both open ②: one button, the privacy label.
      next:(info?.next_tabs || []).filter(t => UI_TAB[t?.tab] && NEXT_LABEL[t.tab] && !(t.tab === 'md' && (info?.next_tabs || []).some(x => x?.tab === 'mask'))).map(t => ({tab:UI_TAB[t.tab], label:NEXT_LABEL[t.tab], value:String(t.value || '')})),
      obsidian:obsidianHint(info?.obsidian), obsidianOpen:obsidianOpenable(info?.obsidian), vault:String(info?.obsidian?.vault_name || '')};
  }

  // ---- 6. what a restore point changed (read only) ----
  const CHANGE = {modified:'내용 바뀜', added:'새로 생김', removed:'지워짐', unchanged:'이 작업은 안 바꿈'};
  const CURRENT = {same_as_after:'지금: 작업 직후 그대로', same_as_before:'지금: 작업 전과 같음', changed_after:'지금: 그 뒤 또 바뀜', missing:'지금: 파일 없음', unreadable:'지금: 읽을 수 없음', too_large_to_check:'지금: 너무 커서 확인 못 함'};
  const REASON = {BACKUP_UNAVAILABLE:'백업이 없어 줄 비교를 볼 수 없어요.', CURRENT_UNAVAILABLE:'지금 파일이 없어 줄 비교를 볼 수 없어요.', BACKUP_UNREADABLE:'백업 파일을 읽지 못했어요.',
    CURRENT_UNREADABLE:'지금 파일을 읽지 못했어요.', TOO_LARGE:'파일이 커서 줄 비교를 보여 주지 않아요.', NOT_TEXT:'글자 파일이 아니라 줄 비교를 할 수 없어요.'};
  function diffSummary(d) {
    const lines = [];
    const after = num(d?.changed_after_total);
    if (after) lines.push({tone:'warn', text:'그 뒤 다른 작업이나 사람이 또 바꾼 파일 ' + count(after) + '개 · 이 시점으로 되돌리면 그 변경이 사라질 수 있어요.'});
    if (d?.backup_available === false) lines.push({tone:'info', text:d.state === 'rolled_back' ? '이미 되돌린 기록이라 지금 상태만 보여요.' : '백업이 없어 줄 비교는 볼 수 없어요. 파일 목록과 지금 상태만 보여요.'});
    if (d?.current_readable === false) lines.push({tone:'warn', text:'원본 폴더를 읽지 못해 이 작업이 바꾼 파일만 보여요.'});
    if (num(d?.unverified_files)) lines.push({tone:'info', text:'확인하지 못한 파일 ' + count(d.unverified_files) + '개 · 읽지 못했거나 너무 커요.'});
    return {title:'바뀐 파일 ' + count(d?.changed_total) + '개' + (num(d?.unchanged_files) ? ' · 그대로인 파일 ' + count(d.unchanged_files) + '개' : ''), lines, readOnly:'읽기 전용이에요. 보기만 하고 파일은 바꾸지 않아요.'};
  }
  function diffFile(f) {
    const p = f?.diff_preview || {};
    return {path:String(f?.path || ''), change:CHANGE[f?.operation_change] || '변경 확인 필요', current:CURRENT[f?.current] || '지금: 확인 필요', after:f?.changed_after === true,
      text:p.available ? (p.identical ? '' : String(p.diff || '')) : '', truncated:!!p.truncated, note:p.available ? (p.identical ? '백업과 지금 내용이 같아요.' : '') : (REASON[p.reason] || (p.reason ? '줄 비교를 볼 수 없어요.' : ''))};
  }

  // ---- 13. backup space (never deletes) ----
  function bytes(value) {
    let n = Math.max(0, Number(value) || 0), unit = 0;
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    while (n >= 1024 && unit < units.length - 1) { n /= 1024; unit++; }
    return (unit === 0 ? String(Math.round(n)) : n.toFixed(n >= 10 ? 0 : 1)) + units[unit];
  }
  function usageView(u) {
    const over = (u?.over_retention || []).filter(Boolean);
    const lines = ['백업 ' + count(u?.count) + '개 · 모두 ' + bytes(u?.total_bytes) + (u?.complete === false ? ' 넘음(일부만 셈)' : '')];
    if (u?.oldest_created_at) lines.push('가장 오래된 백업: ' + (localDay(u.oldest_created_at) || '날짜 미확인'));
    if (over.length) lines.push('보관 기간 ' + num(u.retention_days) + '일이 지난 백업 ' + count(over.length) + '개 · 휴지통으로 옮길지 검토해 보세요.');
    return {tone:over.length ? 'warn' : 'info', lines, advice:'앱은 백업을 지우지 않아요. 정리하려면 Finder에서 백업 폴더를 직접 휴지통으로 옮기세요.',
      over:over.map(i => ({path:String(i.backup_root || '위치 미확인'), detail:num(i.age_days) + '일 지남 · ' + bytes(i.bytes) + (i.review_date ? ' · 검토일 ' + localDay(i.review_date) : '')}))};
  }

  // ---- 13b. leftover working folders of finished conversions (moved to the system bin on request) ----
  const TIDY_ERRORS = {CONVENIENCE_QUEUE_TIDY_WORK_ACTIVE:'변환이나 볼트 저장이 도는 중이에요. 끝난 뒤에 다시 눌러 주세요.', CONVENIENCE_QUEUE_TIDY_MEASURE_FIRST:'먼저 [용량 재기]를 눌러 주세요.', CONVENIENCE_QUEUE_TIDY_BUSY:'지금 재거나 옮기는 중이에요.'};
  function tidyView(t) {
    const state = String(t?.state || 'idle'), p = t?.plan, r = t?.result, done = num(t?.progress?.done), total = num(t?.progress?.total);
    const view = {state, tone:'info', lines:[], measure:state !== 'measuring' && state !== 'cleaning', clean:false, measureLabel:'용량 재기'};
    const parts = b => '나눠 변환하던 조각 ' + bytes(b?.ledger) + ' · 만들다 만 결과 ' + bytes(b?.staging) + ' · 임시 파일 ' + bytes(num(b?.tmp) + num(b?.work))
      + (num(b?.structure) ? ' · 노트끼리 잇기 검사가 복사해 둔 그림·첨부 ' + bytes(b.structure) : '');
    // The automatic pass after each finished conversion: its switch and what the last one did.
    const a = t?.auto?.last;
    view.auto = {enabled:t?.auto?.enabled !== false, line:''};
    const what = a?.what === 'structure' ? '노트끼리 잇기 검사가 복사해 둔 그림·첨부' : '방금 끝난 변환의 중간 파일';
    if (a?.error) view.auto.line = what + '는 자동으로 정리하지 못했어요. 아래 [용량 재기]로 직접 정리할 수 있어요.';
    else if (a && num(a.moved_folders)) view.auto.line = a.in_bin ? what + ' 약 ' + bytes(a.moved_bytes) + '를 자동으로 휴지통으로 옮겼어요.'
      : what + ' 약 ' + bytes(a.moved_bytes) + '를 한 폴더로 모았지만 휴지통으로 보내지 못했어요. Finder에서 직접 옮겨 주세요: ' + String(a.folder || '위치 미확인');
    if (a?.error || (a && num(a.moved_folders) && !a.in_bin)) view.tone = 'warn';
    // 개인정보 가리기: previews nobody saved are retired by themselves; the file shrinks while nothing runs.
    const m = t?.mask, last = m?.last;
    view.mask = '';
    if (last?.error) view.mask = '개인정보 가리기의 오래된 미리보기 기록은 자동으로 정리하지 못했어요. 앱을 다시 켜면 다시 해 봐요.';
    else if (last && (num(last.retired) || num(last.removed_rows))) {
      view.mask = '저장하지 않고 둔 오래된 미리보기 ' + count(last.retired) + '개의 기록을 정리했어요. 필요하면 다시 미리보기 하면 돼요.';
      if (num(last.before_bytes) > num(m.db_bytes)) view.mask += ' 가리기 기록 파일 ' + bytes(last.before_bytes) + ' → ' + bytes(m.db_bytes);
      else if (num(m.free_bytes) >= 200 * 1024 * 1024) view.mask += ' 기록 파일의 빈 자리 약 ' + bytes(m.free_bytes) + '는 작업이 쉬는 때 줄여요.';
    }
    // What the app put into the bin so far: the disk gets the room back only when the bin is emptied.
    view.sent = num(t?.sent_bytes) > 0 ? '지금까지 앱이 휴지통으로 보낸 것 약 ' + bytes(t.sent_bytes) + ' · Finder에서 휴지통을 비워야 그만큼 자리가 생겨요.' : '';
    if (state === 'measuring') view.lines.push('지난 변환 묶음을 살펴보고 있어요… ' + (total ? done + '/' + total : ''));
    else if (state === 'cleaning') view.lines.push('옮기고 있어요… ' + (total ? done + '/' + total : ''));
    else if (state === 'ready' && p) {
      view.measureLabel = '다시 재기';
      if (num(p.folders)) { view.lines.push('치울 수 있는 용량 약 ' + bytes(p.total_bytes), parts(p.bytes)); view.clean = !t?.work_active; }
      else view.lines.push('지금은 치울 것이 없어요.');
      const skipped = Object.values(p.skipped || {}).reduce((a, n) => a + num(n), 0);
      if (skipped) view.lines.push('돌고 있거나 아직 끝나지 않은 묶음 ' + count(skipped) + '개는 건드리지 않아요.');
      if (t?.work_active && num(p.folders)) view.lines.push('변환이나 볼트 저장이 도는 동안에는 옮길 수 없어요.');
    } else if (state === 'done' && r) {
      view.measureLabel = '다시 재기';
      if (!num(r.moved_folders)) view.lines.push('옮긴 것이 없어요.');
      else if (r.in_bin) view.lines.push('약 ' + bytes(r.moved_bytes) + '를 휴지통으로 옮겼어요.', 'Finder에서 휴지통을 비우면 그만큼 용량이 줄어요. 비우기 전에는 되돌려 놓을 수 있어요.');
      else { view.tone = 'warn'; view.lines.push('약 ' + bytes(r.moved_bytes) + '를 한 폴더로 모았지만 휴지통으로 보내지 못했어요.', 'Finder에서 이 폴더를 직접 휴지통으로 옮겨 주세요: ' + String(r.folder || '위치 미확인')); }
      if (num(r.failed)) { view.tone = 'warn'; view.lines.push('옮기지 못한 곳 ' + count(r.failed) + '군데는 그대로 두었어요.'); }
    } else if (state === 'failed') { view.tone = 'warn'; view.lines.push('살펴보다가 멈췄어요. 다시 눌러 주세요.'); }
    else view.lines.push('끝난 변환이 남긴 중간 파일이 얼마나 되는지 재 볼 수 있어요.');
    return view;
  }

  // ---- 14. history search ----
  const HISTORY_STATES = {all:[], completed:['completed'], failed:['failed'], stopped:['cancelled', 'interrupted', 'stale'], running:['running'], waiting:['waiting_review'], rolled:['rolled_back']};
  const DAY = /^\d{4}-\d{2}-\d{2}$/;
  function shiftDay(day, delta) {
    const [y, m, d] = day.split('-').map(Number), t = new Date(Date.UTC(y, m - 1, d + delta));
    return t.getUTCFullYear() + '-' + pad(t.getUTCMonth() + 1) + '-' + pad(t.getUTCDate());
  }
  // The server filters by UTC days; ask one day wider and keep the user's local days on screen.
  function historyBody(form = {}, offset = 0) {
    const from = String(form.from || ''), to = String(form.to || ''), body = {offset:num(offset), limit:50};
    if (from && !DAY.test(from) || to && !DAY.test(to)) return {ok:false, reason:'날짜를 다시 골라 주세요.'};
    if (from && to && from > to) return {ok:false, reason:'시작 날짜가 끝 날짜보다 늦어요.'};
    if (from) body.from_date = shiftDay(from, -1);
    if (to) body.to_date = shiftDay(to, 1);
    if (form.tab && SERVER_TAB[form.tab]) body.tabs = [SERVER_TAB[form.tab]];
    if (HISTORY_STATES[form.state]?.length) body.states = [...HISTORY_STATES[form.state]];
    const folder = String(form.folder || '').trim();
    if (folder) body.folder = folder.slice(0, 512);
    return {ok:true, body};
  }
  function inDays(record, form = {}) {
    const day = localDay(record?.created_at || record?.updated_at);
    if (!day) return !form.from && !form.to;
    return (!form.from || day >= form.from) && (!form.to || day <= form.to);
  }
  function historyRow(r) {
    const counted = Number.isFinite(r?.processed) && Number.isFinite(r?.total) && r.total > 0;
    const replaced = ['replace', 'original'].includes(r?.save_mode) && ['note_apply', 'structure'].includes(r?.kind);
    return {title:[when(r?.created_at) || '날짜 미확인', TAB_NAME[r?.tab] || '작업', STATE_NAME[r?.state] || '확인 필요', r?.dismissed ? '닫음' : ''].filter(Boolean).join(' · '),
      detail:['폴더: ' + (r?.input_root || '미확인'), counted ? '처리 ' + count(r.processed) + ' / ' + count(r.total) + '개' : ''].filter(Boolean).join(' · '),
      tab:UI_TAB[r?.tab] || '', canOpen:r?.state === 'completed' && !!r?.output_root, canRestore:replaced};
  }

  // Readable messages for the convenience error codes (others go through the workspace wording).
  const ERRORS = {CONVENIENCE_RESULT_NOT_READY:'아직 끝나지 않은 작업이라 결과 폴더가 없어요.', CONVENIENCE_RESULT_FOLDER_MISSING:'결과 폴더가 없어졌어요. 옮기거나 이름을 바꿨는지 확인하세요.',
    CONVENIENCE_RESULT_FOLDER_OUT_OF_SCOPE:'앱이 열 수 있는 범위 밖의 폴더라 열지 않았어요.', CONVENIENCE_RESULT_FOLDER_INVALID:'결과 폴더를 확인할 수 없어요.',
    CONVENIENCE_OPEN_UNAVAILABLE:'이 컴퓨터에서는 열 수 없어요.', CONVENIENCE_OPEN_TIMEOUT:'여는 데 너무 오래 걸려 멈췄어요. 다시 눌러 보세요.',
    CONVENIENCE_OPEN_FAILED:'열지 못했어요. 그 앱이 설치되어 있는지 확인하세요.',
    CONVENIENCE_OBSIDIAN_OUTSIDE_VAULT:'이 폴더는 Obsidian 볼트 밖이라 열 수 없어요 · Finder에서 보기를 쓰세요.',
    CONVENIENCE_OBSIDIAN_VAULT_NOT_REGISTERED:'Obsidian에 아직 등록되지 않은 볼트라 열 수 없어요. Obsidian에서 그 폴더를 볼트로 한 번 연 뒤 다시 누르세요.',
    CONVENIENCE_OBSIDIAN_NOT_INSTALLED:'Obsidian이 이 Mac에 설치되어 있지 않아 열 수 없어요 · Finder에서 보기를 쓰세요.', CONVENIENCE_JOB_NOT_FOUND:'그 작업 기록을 찾지 못했어요.',
    CONVENIENCE_RULE_NOT_FOUND:'그 규칙 세트를 찾지 못했어요. 목록을 새로 확인하세요.', CONVENIENCE_RULE_NAME_INVALID:'세트 이름을 다시 확인하세요(1~100자).',
    CONVENIENCE_RESTORE_NOT_FOUND:'그 되돌리기 기록을 찾지 못했어요.', CONVENIENCE_RESTORE_RECORD_UNREADABLE:'되돌리기 기록을 읽지 못했어요.',
    CONVENIENCE_DATE_RANGE_INVALID:'시작 날짜가 끝 날짜보다 늦어요.', RULE_SET_KIND_MISMATCH:'이 탭에 맞지 않는 규칙 세트예요.',
    WORKER_ALREADY_ACTIVE:'작업이 진행 중이라 지금은 바꿀 수 없어요. 끝나거나 멈춘 뒤 다시 하세요.',
    CONVENIENCE_BUSY:'앱이 같은 확인을 아직 하고 있어요. 잠시 뒤 다시 해 보세요.', SERVER_BUSY:'앱이 바빠서 지금은 답하지 못했어요. 잠시 뒤 다시 해 보세요.'};
  const errorCode = error => String(error?.code || error?.message || error || '');
  // A timer read never overlaps itself: the next one waits for the answer, and a slow or failed
  // answer (read returns false) stretches the gap, up to 30 s, so a busy server is not asked again and again.
  function paced(read, now = () => Date.now()) {
    let busy = false, notBefore = 0, failures = 0;
    return async () => {
      if (busy || now() < notBefore) return false;
      busy = true;
      const began = now();
      let failed = false;
      try { failed = (await read()) === false; } catch (_) { failed = true; }
      finally {
        failures = failed ? failures + 1 : 0;
        notBefore = now() + Math.min(30000, Math.max((now() - began) * 2, failures ? 3000 * 2 ** Math.min(failures - 1, 3) : 0));
        busy = false;
      }
      return true;
    };
  }

  const model = Object.freeze({TAB_NAME, UI_TAB, SERVER_TAB, STATE_NAME, NEXT_LABEL, HISTORY_STATES, ERRORS, folderName, samePath, localDay, etaText, etaFor, dismissKey, resumeItems, unavailableText, resumeGuide,
    paced, noticeView, notifyStatus, TEST_NOTE, ruleSetFits, ruleSetLine, replaceNotice, ruleName, undoRuleText, pickFinished, obsidianHint, obsidianOpenable, resultView, diffSummary, diffFile, bytes, usageView, tidyView, TIDY_ERRORS, shiftDay, historyBody, inDays, historyRow});

  if (typeof module === 'object' && module.exports) { module.exports = {model}; return; }

  // ======================= DOM =======================
  const doc = root.document;
  if (!doc) return;
  const $ = id => doc.getElementById(id);
  const make = (tag, text, cls) => { const el = doc.createElement(tag); if (text !== undefined) el.textContent = String(text); if (cls) el.className = cls; return el; };
  const btn = (text, fn, cls) => { const el = make('button', text, cls); el.type = 'button'; el.onclick = fn; return el; };
  const W = () => root.OmniForgeWorkspaceTools;
  const call = (action, body = {}) => W().convenience(action, body);
  const readable = error => ERRORS[errorCode(error)] || W()?.readable?.(error) || '확인이 필요해요.';
  const currentTab = () => W()?.snapshot?.().tab;
  function store(key, value) { try { root.localStorage.setItem('omniforge:flow:' + key, value); } catch (_) {} }
  function recalled(key) { try { return root.localStorage.getItem('omniforge:flow:' + key) || ''; } catch (_) { return ''; } }
  function folderOf(tab) {
    if (tab === 'links') return String($('of-links-root')?.value || '').trim();
    try { return W().stepCapture(tab).folder || ''; } catch (_) { return ''; }
  }
  function status(el, text) { el.textContent = text || ''; el.hidden = !text; }

  // A top band for the resume card and in-app notices, between the header and the work area.
  let band = null;
  function bandHost() {
    if (band) return band;
    band = make('div', undefined, 'of-flow-band'); band.id = 'of-flow-band';
    const top = doc.querySelector('#of-draft .of-top');
    if (top) top.after(band); else $('of-draft')?.prepend(band);
    return band;
  }

  // ---- 2. resume card ----
  const resume = {box:null, list:null, note:null, dismissed:new Set(recalled('dismissed').split('|').filter(Boolean))};
  function resumeBox() {
    if (resume.box) return resume.box;
    const box = make('section', undefined, 'of-step-state of-flow-resume'), head = make('div', undefined, 'of-flow-head'), title = make('strong', '하던 작업 이어서'), close = btn('닫기', () => {
      for (const row of resume.list.querySelectorAll('[data-key]')) resume.dismissed.add(row.dataset.key);
      store('dismissed', [...resume.dismissed].slice(-40).join('|')); box.hidden = true;
    }, 'link');
    box.id = 'of-resume-card'; box.dataset.tone = 'info'; box.setAttribute('aria-label', '하던 작업 이어서'); close.id = 'of-resume-close';
    resume.list = make('div', undefined, 'of-flow-rows'); resume.note = make('small', undefined, 'of-flow-small'); resume.note.id = 'of-resume-note'; resume.note.setAttribute('role', 'status');
    head.append(title, close); box.append(head, resume.list, resume.note); box.hidden = true;
    bandHost().append(box); resume.box = box;
    return box;
  }
  async function loadResume() {
    let summary;
    try { summary = await call('jobs/resume-summary'); } catch (_) { return false; }
    const items = resumeItems(summary, resume.dismissed), extra = unavailableText(summary), box = resumeBox();
    // Re-read while the card is up so its counts follow the tabs; rows are rebuilt only when they changed.
    const sig = JSON.stringify([items.map(i => [i.key, i.title, i.detail]), extra]);
    if (sig === resume.sig) return;
    resume.sig = sig;
    resume.list.replaceChildren();
    for (const item of items) {
      const row = make('div', undefined, 'of-flow-row'), text = make('p'), go = btn('이어서 하기', () => continueWork(item, go));
      row.dataset.key = item.key; row.dataset.tab = item.tab; go.id = 'of-resume-go-' + item.server;
      text.append(make('strong', item.title), make('span', item.detail, 'of-flow-small'));
      row.append(text, go); resume.list.append(row);
    }
    status(resume.note, extra);
    box.hidden = !items.length && !extra;
  }
  async function continueWork(item, button) {
    const w = W(), r = item.record;
    button.disabled = true;
    let outcome = {};
    try {
      w.selectTab(item.tab);
      // Only a waiting preview needs its folder back; stopped apply, structure and conversion jobs are restored by
      // their own tab, and changing the folder there would hide them.
      if (r.kind === 'md_scan' && r.state === 'waiting_review' && ['md', 'mask'].includes(item.tab) && r.input_root) {
        if (!samePath(folderOf(item.tab), r.input_root)) outcome = await chooseFolder(item.tab, r.input_root);
        if (!outcome.error) outcome.restored = await w.restoreBatchPreview(item.tab, r.job_id, folderOf(item.tab) || r.input_root).catch(() => false);
      }
    } catch (error) { outcome = {error:readable(error)}; }
    finally { button.disabled = false; }
    status(resume.note, resumeGuide(r, outcome));
  }
  // Fill card ① of a tab with a folder the same way the folder picker does (step_common offers the undo).
  async function chooseFolder(tab, path) {
    try {
      if (tab === 'links') {
        const input = $('of-links-root');
        // Opening the tab checks its saved jobs for a moment; wait for that, never for a running job.
        for (let waited = 0; input?.disabled && waited < 3000; waited += 100) await new Promise(resolve => root.setTimeout(resolve, 100));
        if (!input || input.disabled) return {error:'노트끼리 잇기 작업이 진행 중이라 폴더를 바꾸지 않았어요.'};
        input.value = path; input.dispatchEvent(new Event('input', {bubbles:true})); input.dispatchEvent(new Event('change', {bubbles:true}));
        return {};
      }
      await W().chooseFolderPath(tab, path);
      return {};
    } catch (error) { return {error:readable(error)}; }
  }

  // ---- 1. notices: a 더보기 section plus in-app lines (OS notices can be blocked) ----
  const notify = {after:null, list:null, settings:null};
  function noticeList() {
    if (notify.list) return notify.list;
    notify.list = make('div', undefined, 'of-flow-notices'); notify.list.id = 'of-flow-notices'; notify.list.setAttribute('role', 'status'); notify.list.setAttribute('aria-live', 'polite');
    bandHost().append(notify.list);
    return notify.list;
  }
  function showNotice(item) {
    const view = noticeView(item), box = make('div', undefined, 'of-step-state of-flow-notice'), text = make('p'), close = btn('닫기', () => box.remove(), 'link');
    box.dataset.tone = view.tone; text.append(make('strong', view.text));
    if (view.extra) text.append(make('span', view.extra, 'of-flow-small'));
    box.append(text, close);
    const list = noticeList(); list.prepend(box);
    while (list.children.length > 3) list.lastElementChild.remove();
    root.setTimeout(() => box.remove(), 20000);
  }
  async function pollNotices() {
    let value;
    try { value = await call('notify/recent', {after_id:notify.after ?? 0}); } catch (_) { return false; }
    const items = (value.items || []).filter(x => Number.isInteger(x?.id)).sort((a, b) => a.id - b.id);
    // Notices from before this screen opened are not replayed.
    if (notify.after !== null) for (const item of items) showNotice(item);
    notify.after = items.reduce((m, x) => Math.max(m, x.id), notify.after ?? 0);
  }
  function installNotifyMenu() {
    const more = root.OmniForgeMoreMenu;
    if (!more?.menu || $('of-notify-section')) return;
    const section = make('section'), label = make('label', undefined, 'of-tools-check'), box = make('input'), state = make('small', undefined, 'of-flow-small'), test = btn('시험 알림 보내기', async () => {
      test.disabled = true;
      try { const item = await call('notify/test'); status(state, item?.delivery_error ? '시험 알림을 보내지 못했어요. 이 Mac에서 알림을 쓸 수 있는지 확인하세요.' : TEST_NOTE); }
      catch (error) { status(state, readable(error)); } finally { test.disabled = false; }
    }, 'link');
    section.id = 'of-notify-section'; box.type = 'checkbox'; box.id = 'of-notify-enabled'; box.checked = true; test.id = 'of-notify-test'; state.id = 'of-notify-state'; state.setAttribute('role', 'status');
    label.append(box, make('span', '오래 걸린 작업이 끝나면 알림'));
    box.onchange = async () => {
      box.disabled = true;
      try { notify.settings = {...notify.settings, ...(await call('notify/settings-save', {enabled:box.checked}))}; status(state, notifyStatus(notify.settings)); }
      catch (error) { box.checked = !box.checked; status(state, readable(error)); } finally { box.disabled = false; }
    };
    section.append(make('strong', '작업 끝 알림'), label, state, test);
    more.menu.insertBefore(section, more.tools || null);
    call('notify/settings').then(value => { notify.settings = value; box.checked = value.enabled !== false; status(state, notifyStatus(value)); }).catch(() => status(state, notifyStatus(null)));
  }

  // ---- 11. time left beside the progress bar of the tab in view ----
  const eta = {el:null, items:[], fast:false};
  function etaEl() { if (!eta.el) { eta.el = make('small', undefined, 'of-flow-eta'); eta.el.id = 'of-flow-eta'; eta.el.setAttribute('aria-live', 'polite'); } return eta.el; }
  function visibleBar(tab) {
    const scope = tab === 'convert' ? $('of-panel') : tab === 'links' ? $('of-links-panel') : $('of-steps');
    if (!scope) return null;
    const bars = [...scope.querySelectorAll(tab === 'convert' ? '#of-progress' : 'progress')];
    return bars.find(bar => bar.offsetParent !== null) || null;
  }
  function placeEta() {
    const tab = currentTab(), text = etaFor(eta.items, tab), el = etaEl(), bar = text ? visibleBar(tab) : null;
    if (!text || !bar) { el.remove(); return; }
    el.textContent = text;
    if (bar.nextSibling !== el) bar.after(el);
  }
  async function pollActive() {
    let ok = true;
    try { eta.items = (await call('jobs/active')).items || []; } catch (_) { eta.items = []; ok = false; }
    eta.fast = eta.items.length > 0;
    placeEta();
    return ok;
  }

  // ---- 4/5. result bar in card ③ of a finished job ----
  const result = {box:null, key:'', request:0, record:null};
  function cardThree(tab) { return tab === 'convert' ? $('of-convert-step-3') : tab === 'links' ? $('of-links-step-3') : ['md', 'mask'].includes(tab) ? $('of-step-3') : null; }
  function resultBox() {
    if (result.box) return result.box;
    const box = make('div', undefined, 'of-step-state of-flow-result');
    box.id = 'of-flow-result'; box.dataset.tone = 'good'; box.hidden = true;
    result.box = box; return box;
  }
  function resultKey(tab) {
    const card = cardThree(tab);
    return [tab, folderOf(tab), card?.dataset.state || '', $(card?.id + '-summary')?.textContent || ''].join('|');
  }
  async function refreshResult(force = false) {
    const tab = currentTab(), server = SERVER_TAB[tab], card = cardThree(tab), box = resultBox();
    if (!server || !card) { box.hidden = true; return; }
    const key = resultKey(tab);
    if (!force && key === result.key) return;
    result.key = key; box.hidden = true;
    const content = card.querySelector('.of-step-content');
    if (content && box.parentElement !== content) content.append(box);
    const folder = folderOf(tab), request = ++result.request;
    // Only a finished card ③ shows a result: a newer preview or a running job of the same folder never shows an old one.
    if (!folder || card.dataset.state !== 'done') return;
    let record = null, info = null;
    try {
      record = pickFinished((await call('jobs/search', {tabs:[server], folder:folder.slice(0, 512), limit:20})).items, folder);
      if (record) info = await call('result/info', {tab:server, job_id:record.job_id});
    } catch (_) { info = null; result.key = ''; }
    if (request !== result.request || currentTab() !== tab) return;
    if (!info) { box.hidden = true; return; }
    paintResult(tab, record, resultView(info));
  }
  function paintResult(tab, record, view) {
    const box = resultBox(), note = make('small', undefined, 'of-flow-small'), row = make('div', undefined, 'of-flow-actions');
    note.id = 'of-flow-result-note'; note.setAttribute('role', 'status'); note.hidden = true;
    const open = (action, ok) => async event => {
      const b = event.currentTarget; b.disabled = true;
      try { await call(action, {tab:record.tab, job_id:record.job_id}); status(note, ok); }
      catch (error) { status(note, readable(error)); } finally { b.disabled = false; }
    };
    const finder = btn('Finder에서 보기', open('result/open-folder', 'Finder에서 결과 폴더를 열었어요.')), obsidian = btn('Obsidian에서 열기', open('result/open-obsidian', 'Obsidian에 볼트 ‘' + view.vault + '’를 열어 달라고 보냈어요.'));
    finder.id = 'of-flow-open-finder'; obsidian.id = 'of-flow-open-obsidian';
    // Outside a known vault the link would only end in Obsidian's "Vault not found" alert, so there is no button;
    // the hint below says why and points to Finder.
    obsidian.hidden = !view.obsidianOpen;
    row.append(finder, obsidian);
    const head = make('p'); head.append(make('strong', '결과 폴더 ‘' + view.name + '’'), make('span', view.path, 'of-flow-small of-flow-path'));
    const parts = [head, row];
    if (view.obsidian) { const hint = make('small', view.obsidian, 'of-flow-small'); hint.id = 'of-flow-obsidian-hint'; parts.push(hint); }
    if (view.next.length) {
      const next = make('div', undefined, 'of-flow-actions'); next.id = 'of-flow-next';
      for (const item of view.next) {
        const b = btn(item.label, async () => {
          b.disabled = true;
          try {
            W().selectTab(item.tab);
            const outcome = await chooseFolder(item.tab, item.value);
            if (outcome.error) showNotice({state:'failed', message:outcome.error, delivered:true});
          } finally { b.disabled = false; }
        });
        b.id = 'of-flow-next-' + item.tab; b.dataset.closesMenu = 'false'; next.append(b);
      }
      parts.push(make('small', '다음 작업 · 결과 폴더를 다음 탭 ① 카드에 채워요. 자동으로 시작하지 않아요.', 'of-flow-small'), next);
    }
    parts.push(note);
    box.replaceChildren(...parts); box.hidden = false;
  }

  // ---- 3. rule sets beside card ② of the MD and privacy tabs ----
  const rules = {button:null, undo:null, entries:{}};
  function placeRuleSets() {
    const tab = currentTab(), content = $('of-step-2')?.querySelector('.of-step-content');
    if (!content) return;
    if (!rules.button) {
      const row = make('div', undefined, 'of-flow-ruleset'), open = btn('규칙 세트 ▾', () => openRuleSets(currentTab()));
      open.id = 'of-ruleset-open'; open.setAttribute('aria-haspopup', 'dialog'); row.id = 'of-ruleset-row';
      const undo = make('div', undefined, 'of-step-state of-step-undo'), text = make('p'), title = make('strong'), detail = make('span'), actions = make('div', undefined, 'of-step-undo-actions'), run = btn('', () => undoRuleSet(currentTab())), close = btn('닫기', () => { delete rules.entries[currentTab()]; paintRuleUndo(); }, 'link');
      undo.id = 'of-ruleset-undo'; run.id = 'of-ruleset-undo-run'; undo.dataset.tone = 'info'; undo.setAttribute('role', 'status'); undo.hidden = true;
      text.append(title, ' ', detail); actions.append(run, close); undo.append(text, actions);
      row.append(open); rules.button = row; rules.undo = {box:undo, title, detail, run};
    }
    if (rules.button.parentElement !== content || content.firstChild !== rules.button) content.prepend(rules.button);
    if (rules.undo.box.previousSibling !== rules.button) rules.button.after(rules.undo.box);
    rules.button.hidden = !['md', 'mask'].includes(tab);
    paintRuleUndo();
  }
  function paintRuleUndo() {
    const tab = currentTab(), entry = rules.entries[tab], u = rules.undo;
    if (!u) return;
    // The undo is offered only while the loaded rules and folder are untouched; an edit, reset or new folder retires it.
    if (entry && !entry.message && entry.after !== settingsKey(tab)) delete rules.entries[tab];
    if (!rules.entries[tab]) { u.box.hidden = true; return; }
    const words = entry.message ? {title:entry.message, detail:'', action:''} : undoRuleText(entry.name, entry.before);
    u.title.textContent = words.title; u.detail.textContent = words.detail; u.run.textContent = words.action; u.run.hidden = !words.action;
    u.run.disabled = !!W().snapshot().locked; u.box.dataset.tone = entry.message ? 'good' : 'info'; u.box.hidden = false;
  }
  function settingsKey(tab) { try { const c = W().stepCapture(tab); return JSON.stringify([c.folder, c.settings]); } catch (_) { return ''; } }
  function currentRuleCount(tab) { try { return W().ruleSetRules(tab).length; } catch (_) { return 0; } }
  function undoRuleSet(tab) {
    const entry = rules.entries[tab];
    if (!entry?.settings || entry.after !== settingsKey(tab)) { delete rules.entries[tab]; paintRuleUndo(); return; }
    try { W().undoRuleSet(tab, entry.settings); rules.entries[tab] = {message:'불러오기 전 규칙으로 돌아왔어요. 미리보기를 새로 만들어 확인하세요.'}; }
    catch (error) { rules.entries[tab] = {...entry}; rules.undo.detail.textContent = readable(error); return; }
    paintRuleUndo();
  }
  async function openRuleSets(tab) {
    const w = W();
    if (!['md', 'mask'].includes(tab)) return;
    const body = make('div', undefined, 'of-flow-dialog'), lead = make('p', '세트를 불러오면 지금 규칙을 그 세트로 바꿔요. 두 규칙을 합치지 않아요.', 'of-flow-lead'), list = make('div', undefined, 'of-flow-rows'), state = make('p', '저장한 세트를 확인하고 있어요…', 'of-flow-small');
    state.id = 'of-ruleset-status'; state.setAttribute('role', 'status'); list.id = 'of-ruleset-list'; lead.id = 'of-ruleset-lead';
    const saveRow = make('div', undefined, 'of-path-entry'), name = make('input'), save = btn('지금 규칙을 새 세트로 저장', async () => {
      const checked = ruleName(name.value);
      if (!checked.ok) { status(state, checked.reason); return; }
      let current;
      try { current = w.ruleSetRules(tab); } catch (error) { status(state, readable(error)); return; }
      if (!current.length) { status(state, '저장할 규칙이 없어요. 규칙을 먼저 정하세요.'); return; }
      save.disabled = true;
      try { await w.ruleSetApi('rules-save', {name:checked.name, rules:current}); name.value = ''; await fill(); status(state, '‘' + checked.name + '’ 세트로 저장했어요. 지금 규칙은 그대로예요.'); }
      catch (error) { status(state, readable(error)); } finally { save.disabled = false; }
    });
    name.id = 'of-ruleset-name'; name.placeholder = '새 세트 이름 · 예: 학기말 정리'; name.maxLength = 100; name.setAttribute('aria-label', '새 규칙 세트 이름'); save.id = 'of-ruleset-save';
    saveRow.append(name, save);
    const saveNote = make('small', tab === 'mask' ? '가릴 것·모양·직접 입력한 이름과 학교명도 함께 저장해요. 이 컴퓨터의 앱 기록에만 남아요.' : '찾기·바꾸기 규칙 목록을 저장해요. 이 컴퓨터의 앱 기록에만 남아요.', 'of-flow-small');
    async function fill() {
      list.replaceChildren();
      let value;
      try { value = await w.convenience('rules/list', {kind:tab, limit:100}); }
      catch (error) { status(state, readable(error)); return; }
      const items = (value.items || []).filter(item => ruleSetFits(tab, item.kind));
      status(state, items.length ? '이 탭에 맞는 세트 ' + count(items.length) + '개' + (value.has_more ? ' · 최근 100개만 보여요' : '') : '아직 이 탭에 저장한 세트가 없어요.');
      for (const item of items) list.append(ruleRow(tab, item, state, fill));
    }
    body.append(lead, list, state, make('strong', '새로 저장'), saveRow, saveNote);
    w.openDialog('규칙 세트 · ' + (tab === 'mask' ? '개인정보 가리기' : 'MD 일괄 정리'), body);
    await fill();
  }
  function ruleRow(tab, item, state, refill) {
    const w = W(), row = make('div', undefined, 'of-flow-row'), text = make('p'), actions = make('div', undefined, 'of-flow-actions');
    row.dataset.ruleId = item.id; text.append(make('strong', item.name), make('span', ruleSetLine(item), 'of-flow-small'));
    const load = btn('불러오기', () => confirmLoad()), rename = btn('이름 바꾸기', () => renameRow(), 'link'), remove = btn('세트 지우기', () => confirmDelete(), 'link');
    load.className = 'of-ruleset-load'; actions.append(load, rename, remove); row.append(text, actions);
    const confirmBox = (message, okText, run) => {
      const box = make('div', undefined, 'of-step-state of-flow-confirm'), go = btn(okText, run), cancel = btn('취소', () => box.remove(), 'link');
      box.dataset.tone = 'warn'; box.append(make('p', message), make('div', undefined, 'of-flow-actions')); box.lastChild.append(go, cancel);
      row.querySelector('.of-flow-confirm')?.remove(); row.append(box); go.focus?.();
      return go;
    };
    function confirmLoad() {
      if (w.snapshot().locked) { status(state, ERRORS.WORKER_ALREADY_ACTIVE); return; }
      const go = confirmBox(replaceNotice(currentRuleCount(tab), item), '바꾸기', async () => {
        go.disabled = true;
        try {
          if (currentTab() !== tab) throw Error('WORKSPACE_TAB_INVALID');
          const value = await w.ruleSetApi('rules-load', {id:item.id});
          const before = w.stepCapture(tab), previous = currentRuleCount(tab);
          w.applyRuleSet(tab, value);
          rules.entries[tab] = {name:value.name, before:previous, settings:before.settings, after:settingsKey(tab)};
          w.closeDialog(); paintRuleUndo();
        } catch (error) { go.disabled = false; status(state, readable(error)); }
      });
      go.id = 'of-ruleset-confirm';
    }
    function renameRow() {
      const input = make('input'), go = confirmBox('새 이름을 입력하세요.', '이름 바꾸기', async () => {
        const checked = ruleName(input.value);
        if (!checked.ok) { status(state, checked.reason); return; }
        go.disabled = true;
        try { await w.convenience('rules/rename', {id:item.id, name:checked.name}); await refill(); status(state, '이름을 ‘' + checked.name + '’(으)로 바꿨어요.'); }
        catch (error) { go.disabled = false; status(state, readable(error)); }
      });
      input.value = item.name; input.maxLength = 100; input.setAttribute('aria-label', '새 세트 이름'); go.before(input); input.focus?.();
    }
    function confirmDelete() {
      const go = confirmBox('‘' + item.name + '’ 세트를 앱의 저장 목록에서 지워요. 노트 파일과 이미 만든 결과는 바뀌지 않아요.', '세트 지우기', async () => {
        go.disabled = true;
        try { await w.convenience('rules/delete', {id:item.id, confirm:true}); await refill(); status(state, '세트를 저장 목록에서 지웠어요. 파일은 바꾸지 않았어요.'); }
        catch (error) { go.disabled = false; status(state, readable(error)); }
      });
      go.id = 'of-ruleset-delete-confirm';
    }
    return row;
  }

  // ---- 6/13. restore points: [바뀐 내용 보기] per record and the backup space line ----
  const usage = {box:null, at:0};
  function decorateRecovery() {
    for (const row of doc.querySelectorAll('#of-mask-recovery .of-note-recovery-record[data-preview-id]')) {
      const id = row.dataset.previewId;
      if (!/^[a-f0-9]{32}$/.test(id) || row.querySelector('.of-flow-diff-open')) continue;
      const open = btn('바뀐 내용 보기', () => openDiff(id, row.querySelector('strong')?.textContent || ''), 'of-flow-diff-open link');
      open.dataset.previewId = id;
      const firstAction = row.querySelector('label,button');
      if (firstAction) firstAction.before(open); else row.append(open);
    }
    void loadUsage(); void loadTidy();
  }
  async function loadUsage(force = false) {
    const panel = $('of-mask-recovery');
    if (!panel || !panel.open && !force) return;
    if (!usage.box) { usage.box = make('div', undefined, 'of-step-state of-flow-usage'); usage.box.id = 'of-backup-usage'; usage.box.hidden = true; }
    const anchor = $('of-mask-recovery-state');
    if (anchor && usage.box.previousSibling !== anchor) anchor.after(usage.box);
    // One read at a time; a forced refresh asked during a read runs once that read ends.
    if (usage.busy) { usage.again = usage.again || force; return; }
    if (!force && Date.now() - usage.at < 15000) return;
    usage.at = Date.now(); usage.busy = true;
    let value;
    try { value = usageView(await call('restore/usage')); } catch (_) { usage.box.hidden = true; return; }
    finally { usage.busy = false; usage.at = Date.now(); if (usage.again) { usage.again = false; root.setTimeout(() => loadUsage(true), 0); } }
    const parts = value.lines.map((line, i) => make(i ? 'span' : 'strong', line, i ? 'of-flow-small' : undefined));
    parts.push(make('span', value.advice, 'of-flow-small'));
    if (value.over.length) {
      const more = make('details', undefined, 'of-step-advanced'), list = make('ul', undefined, 'of-flow-list');
      more.append(make('summary', '검토할 백업 위치 보기'), list);
      for (const item of value.over) { const li = make('li'); li.append(make('span', item.path, 'of-flow-path'), make('span', item.detail, 'of-flow-small')); list.append(li); }
      parts.push(more);
    }
    usage.box.replaceChildren(...parts); usage.box.dataset.tone = value.tone; usage.box.hidden = false;
  }
  // Leftover working folders: measured and moved only when the user presses the buttons here.
  const tidy = {box:null, timer:0};
  function paintTidy(value, note) {
    const view = tidyView(value), parts = [make('strong', '작업이 남긴 중간 파일 정리')];
    for (const line of view.lines) parts.push(make('span', line, 'of-flow-small'));
    parts.push(make('span', '변환 결과와 실패 기록은 그대로 남아서, 이미 바꾼 문서를 다시 바꾸지 않아요. 노트끼리 잇기 기록은 노트 사본을 그대로 두고, 원본 폴더는 건드리지 않아요. 앱이 바로 지우지 않고 휴지통으로만 옮겨요.', 'of-flow-small'));
    const row = make('div', undefined, 'of-flow-actions'), measure = btn(view.measureLabel, () => tidyAct('tidy/measure'), 'secondary');
    measure.id = 'of-queue-tidy-measure'; measure.disabled = !view.measure; row.append(measure);
    if (view.clean) {
      const label = make('label'), box = make('input'), go = btn('휴지통으로 옮기기', () => tidyAct('tidy/clean', {confirm:true}));
      box.type = 'checkbox'; box.id = 'of-queue-tidy-confirm'; go.id = 'of-queue-tidy-clean'; go.disabled = true;
      box.addEventListener('change', () => { go.disabled = !box.checked; });
      label.append(box, make('span', '위 중간 파일을 휴지통으로 옮겨요'));
      row.append(label, go);
    }
    parts.push(row);
    const autoLabel = make('label'), autoBox = make('input');
    autoBox.type = 'checkbox'; autoBox.id = 'of-queue-tidy-auto'; autoBox.checked = view.auto.enabled;
    autoBox.addEventListener('change', () => tidyAct('tidy/auto', {enabled:autoBox.checked}));
    autoLabel.append(autoBox, make('span', '변환·개인정보 가리기·노트끼리 잇기가 남긴 중간 파일을 자동으로 정리하기'));
    parts.push(autoLabel);
    if (view.auto.line) parts.push(make('span', view.auto.line, 'of-flow-small'));
    if (view.mask) parts.push(make('span', view.mask, 'of-flow-small'));
    if (view.sent) {
      const sentRow = make('div', undefined, 'of-flow-actions'), emptied = btn('휴지통을 비웠어요', () => tidyAct('tidy/emptied'), 'secondary');
      emptied.id = 'of-queue-tidy-emptied'; sentRow.append(make('span', view.sent, 'of-flow-small'), emptied); parts.push(sentRow);
    }
    if (note) { const state = make('span', note, 'of-flow-small'); state.setAttribute('role', 'status'); parts.push(state); }
    tidy.box.replaceChildren(...parts); tidy.box.dataset.tone = view.tone; tidy.box.hidden = false;
    root.clearTimeout(tidy.timer);
    if (view.state === 'measuring' || view.state === 'cleaning') tidy.timer = root.setTimeout(() => loadTidy(), 2000);
  }
  async function tidyAct(action, body) {
    try { paintTidy(await call(action, body)); }
    catch (error) { let now = null; try { now = await call('tidy/status'); } catch (_) {} paintTidy(now, TIDY_ERRORS[errorCode(error)] || '지금은 할 수 없어요. 잠시 뒤 다시 눌러 주세요.'); }
  }
  async function loadTidy() {
    const panel = $('of-mask-recovery');
    if (!panel || !panel.open) return;
    if (!tidy.box) { tidy.box = make('div', undefined, 'of-step-state of-flow-usage'); tidy.box.id = 'of-queue-tidy'; tidy.box.hidden = true; }
    const anchor = $('of-backup-usage') || $('of-mask-recovery-state');
    if (anchor && tidy.box.previousSibling !== anchor) anchor.after(tidy.box);
    try { paintTidy(await call('tidy/status')); } catch (_) { tidy.box.hidden = true; }
  }
  async function openDiff(id, label) {
    const w = W(), body = make('div', undefined, 'of-flow-dialog'), head = make('div'), files = make('div', undefined, 'of-flow-rows'), state = make('p', '바뀐 내용을 확인하고 있어요…', 'of-flow-small'), more = btn('다음 파일 더 보기', () => page(offset));
    state.id = 'of-diff-status'; state.setAttribute('role', 'status'); files.id = 'of-diff-files'; more.id = 'of-diff-more'; more.hidden = true;
    let offset = 0;
    body.append(make('p', label, 'of-flow-lead'), head, files, more, state);
    w.openDialog('바뀐 내용 보기', body);
    async function page(from) {
      more.disabled = true;
      let d;
      try { d = await call('restore/diff', {preview_id:id, offset:from, limit:50, diff_files:10}); }
      catch (error) { status(state, readable(error)); more.disabled = false; return; }
      if (from === 0) {
        const s = diffSummary(d);
        head.replaceChildren(make('strong', s.title), ...s.lines.map(line => { const p = make('p', line.text, 'of-step-state of-flow-line'); p.dataset.tone = line.tone; return p; }), make('small', s.readOnly, 'of-flow-small'));
      }
      for (const raw of d.changed_files || []) files.append(diffRow(id, diffFile(raw)));
      offset = from + (d.changed_files || []).length;
      more.hidden = !d.has_more; more.disabled = false;
      status(state, (d.changed_files || []).length || from ? '' : '이 기록에는 바뀐 파일이 없어요.');
    }
    await page(0);
  }
  function diffRow(id, f) {
    const box = make('details', undefined, 'of-flow-diff'), summary = make('summary'), pre = make('pre', f.text, 'of-flow-pre'), note = make('small', f.note, 'of-flow-small');
    summary.append(make('strong', f.path), make('span', f.change + ' · ' + f.current, 'of-flow-small'));
    if (f.after) { const tag = make('span', '그 뒤 또 바뀜', 'of-flow-tag'); tag.dataset.tone = 'warn'; summary.append(tag); box.dataset.after = 'true'; }
    pre.hidden = !f.text; note.hidden = !f.note;
    box.append(summary, note, pre);
    if (f.text) {
      const full = btn(f.truncated ? '전체 비교 보기' : '비교 다시 읽기', async () => {
        full.disabled = true;
        try { const v = await call('restore/file-diff', {preview_id:id, path:f.path}); pre.textContent = v.available ? String(v.diff || '') : ''; status(note, v.available ? (v.truncated ? '아주 길어서 앞부분만 보여요.' : '') : (REASON[v.reason] || '줄 비교를 볼 수 없어요.')); pre.hidden = !v.available; }
        catch (error) { status(note, readable(error)); } finally { full.disabled = false; }
      }, 'link');
      box.append(full);
    }
    return box;
  }

  // ---- 14. 더보기 → 작업 기록 ----
  function installHistoryMenu() {
    const more = root.OmniForgeMoreMenu;
    if (!more?.tools || $('of-history-open')) return;
    const open = btn('작업 기록', () => openHistory());
    open.id = 'of-history-open'; open.dataset.closesMenu = 'true';
    more.tools.append(open);
  }
  function openHistory() {
    const w = W(), body = make('div', undefined, 'of-flow-dialog'), form = make('div', undefined, 'of-flow-filters'), list = make('div', undefined, 'of-flow-rows'), state = make('p', '', 'of-flow-small'), more = btn('더 보기', () => search(next));
    const field = (label, input) => { const box = make('label', undefined, 'of-tools-field'); box.append(make('span', label), input); return box; };
    const from = make('input'), to = make('input'), tab = make('select'), st = make('select'), folder = make('input'), go = btn('찾기', () => search(0), 'primary');
    from.type = to.type = 'date'; from.id = 'of-history-from'; to.id = 'of-history-to'; tab.id = 'of-history-tab'; st.id = 'of-history-state'; folder.id = 'of-history-folder'; go.id = 'of-history-search'; list.id = 'of-history-list'; state.id = 'of-history-status'; more.id = 'of-history-more';
    folder.placeholder = '폴더 이름 일부 · 예: 수업 자료'; folder.maxLength = 512; state.setAttribute('role', 'status'); more.hidden = true;
    for (const [v, t] of [['', '모든 탭'], ['convert', '문서 변환'], ['md', 'MD 일괄 정리'], ['mask', '개인정보 가리기'], ['links', '노트끼리 잇기']]) tab.append(new Option(t, v));
    for (const [v, t] of [['all', '모든 상태'], ['completed', '완료'], ['failed', '실패'], ['stopped', '멈춤'], ['running', '진행 중'], ['waiting', '확인 기다림'], ['rolled', '되돌림']]) st.append(new Option(t, v));
    folder.addEventListener('keydown', event => { if (event.isComposing || event.keyCode === 229) return; if (event.key === 'Enter') { event.preventDefault(); go.click(); } });
    form.append(field('시작 날짜', from), field('끝 날짜', to), field('탭', tab), field('상태', st), field('폴더', folder), go);
    body.append(form, state, list, more);
    w.openDialog('작업 기록', body);
    let next = 0, request = 0;
    async function search(offset) {
      const values = {from:from.value, to:to.value, tab:tab.value, state:st.value, folder:folder.value}, query = historyBody(values, offset);
      if (!query.ok) { status(state, query.reason); return; }
      const mine = ++request; go.disabled = more.disabled = true;
      if (!offset) list.replaceChildren();
      try {
        const value = await call('jobs/search', query.body);
        if (mine !== request) return;
        const items = (value.items || []).filter(r => inDays(r, values));
        for (const r of items) list.append(historyItem(r, state));
        next = offset + (value.items || []).length; more.hidden = !value.has_more;
        const shown = list.children.length, missing = unavailableText(value);
        status(state, (shown ? '찾은 기록 ' + count(shown) + '개' + (value.has_more ? ' · 더 있어요' : '') : '조건에 맞는 기록이 없어요.') + (missing ? ' · ' + missing : ''));
      } catch (error) { if (mine === request) status(state, readable(error)); }
      finally { if (mine === request) { go.disabled = false; more.disabled = false; } }
    }
    void search(0);
  }
  function historyItem(r, state) {
    const w = W(), v = historyRow(r), row = make('div', undefined, 'of-flow-row'), text = make('p'), actions = make('div', undefined, 'of-flow-actions');
    row.dataset.jobId = r.job_id; text.append(make('strong', v.title), make('span', v.detail, 'of-flow-small of-flow-path'));
    if (v.tab) actions.append(btn('그 탭으로 가기', async () => {
      w.closeDialog(); w.selectTab(v.tab);
      if (r.input_root && !samePath(folderOf(v.tab), r.input_root)) { const outcome = await chooseFolder(v.tab, r.input_root); if (outcome.error) showNotice({state:'failed', message:outcome.error, delivered:true}); }
    }, 'link'));
    if (v.canOpen) actions.append(btn('결과 폴더 보기', async event => {
      const b = event.currentTarget; b.disabled = true;
      try { await call('result/open-folder', {tab:r.tab, job_id:r.job_id}); status(state, 'Finder에서 결과 폴더를 열었어요.'); } catch (error) { status(state, readable(error)); } finally { b.disabled = false; }
    }, 'link'));
    if (v.canRestore) actions.append(btn('되돌리기 기록 보기', () => {
      w.closeDialog(); w.selectTab(v.tab);
      root.setTimeout(() => { const panel = $('of-mask-recovery'); if (!panel) return; panel.open = true; panel.dispatchEvent(new Event('toggle')); panel.scrollIntoView?.({block:'nearest'}); }, 0);
    }, 'link'));
    row.append(text, actions);
    return row;
  }

  // ---- wiring ----
  const pacedActive = paced(pollActive), pacedNotices = paced(pollNotices), pacedResume = paced(loadResume);
  let started = false, ticks = 0;
  function tick() {
    ticks++;
    if (doc.hidden) return;
    if (eta.fast || ticks % 5 === 0) void pacedActive();
    if (ticks % 2 === 0) void pacedNotices();
    if (ticks % 2 === 1 && resume.box && !resume.box.hidden) void pacedResume();
    void refreshResult();
    placeRuleSets();
  }
  function start() {
    if (started) return;
    if (!W()?.snapshot?.().connected || typeof W().convenience !== 'function') { root.setTimeout(start, 300); return; }
    started = true;
    installNotifyMenu(); installHistoryMenu(); placeRuleSets();
    void loadResume(); void pollNotices(); void pollActive(); void refreshResult(true);
    root.setInterval(tick, 3000);
    const soon = () => root.setTimeout(() => { placeRuleSets(); placeEta(); void refreshResult(); }, 0);
    for (const name of ['omniforge:tab-changed', 'omniforge:workspace-rendered', 'omniforge:note-apply-progress', 'omniforge:queue-status', 'omniforge:note-copy-completed']) doc.addEventListener(name, soon);
    for (const name of ['omniforge:note-apply-progress', 'omniforge:queue-status']) doc.addEventListener(name, event => { const d = event.detail || {}; if (d.worker_active && !eta.fast) { eta.fast = true; void pollActive(); } });
    doc.addEventListener('omniforge:recovery-rendered', () => decorateRecovery());
    $('of-mask-recovery')?.addEventListener('toggle', () => { if ($('of-mask-recovery').open) { void loadUsage(); void loadTidy(); } });
  }
  root.OmniForgeFlow = Object.freeze({model, refreshResult, loadResume, openHistory, openRuleSets, openDiff, loadUsage, pollActive, pollNotices});
  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', start); else start();
})(globalThis);
