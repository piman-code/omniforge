/* 볼트 동기화 탭 (2026-10-24): 원본 폴더의 문서를 MD로 바꿔 Obsidian 볼트 폴더에 새 파일로만 저장한다.
 * 화면은 네 단계(① 두 폴더 → ② 폴더 연결 → ③ 미리보기 → ④ 저장)를 위에서 아래로 보여 준다.
 * 모든 숫자와 목록은 /api/vault-sync/* 응답에서만 온다. 이 파일은 파일을 직접 만들거나 지우지 않는다.
 * 오래된 응답 막기: 폴더를 바꾸거나 설정을 저장하면 epoch가 올라가고, 그 전에 보낸 요청의 답은 버린다. */
(() => {
  'use strict';
  const d = document, $ = id => d.getElementById(id), panel = $('of-vault-panel');
  if (!panel) return;
  const tools = () => window.OmniForgeWorkspaceTools;
  const n = (tag, text, cls) => { const el = d.createElement(tag); if (text !== undefined) el.textContent = String(text); if (cls) el.className = cls; return el; };
  const btn = (text, fn, cls) => { const el = n('button', text, cls); el.type = 'button'; el.onclick = fn; return el; };

  // ---- 사람이 읽는 문장
  const MESSAGES = {
    VAULT_SYNC_SOURCE_INVALID: '원본 폴더를 열 수 없어요. 폴더가 있는지, 접근을 허용했는지 확인해 주세요.',
    VAULT_SYNC_SOURCE_ACCESS_DENIED: '원본 폴더를 읽을 수 없어요. macOS에서 이 폴더 접근이 꺼져 있을 수 있어요.',
    VAULT_SYNC_TARGET_ACCESS_DENIED: '볼트 폴더를 읽을 수 없어요. macOS에서 이 폴더 접근이 꺼져 있을 수 있어요.',
    VAULT_SYNC_PRACTICE_ACCESS_DENIED: '연습 폴더를 만들지 못했어요. macOS에서 ‘문서’ 폴더 접근이 꺼져 있을 수 있어요.',
    VAULT_SYNC_PRACTICE_INVALID: '연습 폴더를 만들 수 없어요. ‘문서’ 폴더가 없거나, ‘OmniForge 연습’ 자리에 다른 것이 있어요.',
    VAULT_SYNC_PRACTICE_FAILED: '연습 폴더를 만들지 못했어요. 디스크 여유 공간을 확인해 주세요.',
    VAULT_SYNC_OPEN_CANCELLED: '폴더 읽기를 그만뒀어요. 파일은 바뀌지 않았어요.',
    VAULT_SYNC_TARGET_INVALID: '볼트 폴더를 열 수 없어요. 폴더가 있는지, 접근을 허용했는지 확인해 주세요.',
    VAULT_SYNC_ROOTS_OVERLAP: '원본 폴더와 볼트 폴더가 겹쳐요. 한 폴더가 다른 폴더 안에 들어 있지 않게 골라 주세요.',
    VAULT_SYNC_SCOPE_INVALID:'고른 항목을 확인할 수 없어요. 원본을 다시 골라 주세요.', VAULT_SYNC_SCOPE_MISSING:'고른 폴더나 파일 가운데 없어졌거나 열 수 없는 것이 있어요. 원본을 다시 골라 주세요.',
    VAULT_SYNC_SOURCE_LIMIT: '원본 폴더에 파일이 너무 많아요. 더 작은 하위 폴더를 골라 주세요.',
    VAULT_SYNC_TARGET_LIMIT: '볼트 폴더에 노트가 너무 많아요. 더 작은 하위 폴더를 골라 주세요.',
    VAULT_SYNC_SETTINGS_STALE: '그사이 이 폴더 연결의 설정이 바뀌었어요. 최신 설정을 다시 불러왔으니 확인한 뒤 다시 저장해 주세요.',
    VAULT_SYNC_SETTINGS_INVALID: '저장할 설정이 올바르지 않아요. 1단계 두 폴더 고르기에서 폴더를 다시 읽어 주세요.',
    VAULT_SYNC_SETTINGS_LIMIT: '저장할 연결이 너무 많아요. 폴더를 나눠서 해 주세요.',
    VAULT_SYNC_PATH_INVALID: '폴더 이름이 올바르지 않아요. 앞에 /를 붙이지 말고, 점(.)으로 시작하는 이름이나 ..은 쓰지 마세요.',
    VAULT_SYNC_EXTENSIONS_INVALID: '고른 파일 형식 중 변환할 수 없는 것이 있어요.',
    VAULT_SYNC_PREVIEW_ACTIVE: '미리보기를 이미 만드는 중이에요. 끝날 때까지 기다려 주세요.',
    VAULT_SYNC_TARGET_MISSING: '볼트 폴더를 찾지 못했어요. 옮겼거나 지웠을 수 있어요.',
    VAULT_SYNC_TARGET_OPEN_FAILED: '볼트 폴더를 열지 못했어요. Finder에서 직접 열어 주세요.',
    VAULT_SYNC_OBSIDIAN_NOT_INSTALLED: 'Obsidian을 찾지 못했어요. Obsidian을 설치한 뒤 다시 눌러 주세요.',
    VAULT_SYNC_OBSIDIAN_VAULT_NOT_REGISTERED: 'Obsidian이 아직 이 볼트를 몰라요. Obsidian에서 이 폴더가 든 볼트를 한 번 연 뒤 다시 눌러 주세요.',
    VAULT_SYNC_OBSIDIAN_OUTSIDE_VAULT: '이 폴더는 Obsidian 볼트 안에 있지 않아서 Obsidian에서 열 수 없어요. [볼트 폴더 열기]로 Finder에서 확인해 주세요.',
    VAULT_SYNC_OBSIDIAN_OPEN_FAILED: 'Obsidian을 열지 못했어요. Obsidian을 직접 열어 주세요.',
    VAULT_SYNC_NOTE_MISSING: '그 노트를 찾지 못했어요. 저장한 뒤 옮겼거나 이름을 바꿨을 수 있어요.',
    VAULT_SYNC_NOTE_UNKNOWN: '앱을 다시 켠 뒤에는 노트를 하나씩 열 수 없어요. [Obsidian에서 열기]로 볼트를 열어 주세요.',
    VAULT_SYNC_PREVIEW_UNKNOWN: '미리보기 기록을 찾지 못했어요. 앱을 다시 켰을 수 있어요. 미리보기를 다시 만들어 주세요.',
    VAULT_SYNC_PREVIEW_STALE: '미리보기를 만든 뒤 원본이나 볼트가 바뀌었어요. 아무 파일도 만들지 않았어요. 미리보기를 다시 만들어 주세요.',
    VAULT_SYNC_SELECTION_INVALID: '고른 문서가 미리보기와 맞지 않아요. 미리보기를 다시 만들어 주세요.',
    VAULT_SYNC_SELECTION_EMPTY: '저장할 문서를 하나 이상 골라 주세요.',
    VAULT_SYNC_FOLDERS_NEED_REVIEW: '폴더 연결을 먼저 확인해야 하는 문서가 골라져 있어요. 2단계 폴더 연결 확인에서 폴더 연결을 저장한 뒤 미리보기를 다시 만들어 주세요.',
    VAULT_SYNC_JOB_ACTIVE: '다른 볼트 저장 작업이 진행 중이에요. 끝난 뒤 다시 해 주세요.',
    WORKER_ALREADY_ACTIVE: '다른 변환(① 아래 ‘볼트 없이 변환만 하기’ 등)이 진행 중이라 볼트 저장을 시작하지 않았어요. 두 작업은 동시에 돌지 않아요. 그 변환이 끝나거나 멈춘 뒤 다시 해 주세요. 아무 파일도 만들지 않았어요.',
    VAULT_SYNC_JOB_UNKNOWN: '저장 작업 기록을 찾지 못했어요. 앱을 다시 켰을 수 있어요. 미리보기를 다시 만들면 이미 저장된 문서는 ‘이미 있음’으로 나와요.',
    VAULT_SYNC_SOURCE_CHANGED: '변환하는 사이 원본 파일이 바뀌어서 이 문서는 저장하지 않았어요. 미리보기를 다시 만들어 주세요.',
    VAULT_SYNC_SCAN_MISMATCH: '원본 폴더의 파일 목록이 미리보기와 달라졌어요. 미리보기를 다시 만들어 주세요.',
    VAULT_SYNC_MASK_NAMES_INVALID: '가릴 이름은 한글 2~5자로, 겹치지 않게 적어 주세요.',
    VAULT_SYNC_MASK_RULES_INVALID: '변환하면서 가리기에 고른 규칙 세트를 쓸 수 없어요. ② 개인정보 가리기에서 만든 가리기 세트만 고를 수 있어요. 끄기로 바꾸거나 다른 세트를 골라 주세요.',
    VAULT_SYNC_MASK_RULES_MISSING: '저장해 둔 규칙 세트를 찾을 수 없어요. ② 개인정보 가리기에서 지워졌을 수 있어요. ② 설정 카드의 변환하면서 가리기를 끄기로 바꾸거나 다른 세트를 고른 뒤 다시 저장해 주세요. 아무 파일도 만들지 않았어요.',
    VAULT_SYNC_CONVERSION_FAILED: '변환하지 못했어요. 다음 미리보기에서 다시 시도하거나 건너뛸 수 있어요.',
    VAULT_SYNC_CONVERSION_DEFERRED_FAILED: '변환하지 못했어요. 다음 미리보기에서 다시 시도하거나 건너뛸 수 있어요.',
    VAULT_SYNC_PUBLISHING: '볼트에 저장하는 중이라 잠시 후 종료할 수 있어요.',
    VAULT_SYNC_JOB_NOT_ACTIVE: '이 저장은 이미 끝났거나 멈췄어요.',
    VAULT_SYNC_STOP_FAILED: '지금은 멈추지 못했어요. 잠시 뒤 [멈추기]를 다시 눌러 주세요.',
    VAULT_SYNC_FOLDER_MISSING: '모아 둔 폴더를 찾지 못했어요. 옮겼거나 지웠을 수 있어요.',
    VAULT_SYNC_FOLDER_OPEN_FAILED: '폴더를 열지 못했어요. Finder에서 볼트 폴더의 ‘_변환 못한 문서’를 직접 열어 주세요.',
    NOTE_OPERATIONS_SOURCE_SYMLINK: '볼트 안에 바로가기(심볼릭 링크)가 있어 정리를 멈췄어요. 바로가기를 빼거나 다른 폴더를 골라 주세요. 파일은 바꾸지 않았어요.',
    NOTE_OPERATIONS_BUSY: '다른 노트 작업이 진행 중이에요. 끝난 뒤 다시 해 주세요.',
    VAULT_TIDY_JOB_UNKNOWN: '정리 미리보기 작업을 찾지 못했어요(앱을 다시 켰거나 새로 시작했어요). 정리 미리보기를 다시 만들어 주세요.',
    VAULT_TIDY_SCOPE_INVALID: '정리 범위를 알 수 없어요. 화면을 새로 고친 뒤 다시 골라 주세요.',
    VAULT_TIDY_PREVIEW_FAILED: '정리 미리보기를 만들지 못했어요. 파일은 바꾸지 않았어요. 다시 시도해 주세요.',
    VAULT_TIDY_ENTRY_LIMIT: '볼트에 파일·폴더가 너무 많아 다 읽지 못했어요. 파일은 바꾸지 않았어요.',
    WORKSPACE_FOLDER_NOT_FOUND: '볼트 폴더를 찾지 못했어요. 폴더가 있는지 확인해 주세요.',
    NOTE_OPERATIONS_SOURCE_CHANGED: '정리 미리보기를 만든 뒤 볼트가 바뀌었어요. 아무것도 옮기지 않았어요. 정리 미리보기를 다시 만들어 주세요.',
    NOTE_OPERATIONS_PREVIEW_STALE: '정리 미리보기가 오래됐어요. 아무것도 옮기지 않았어요. 정리 미리보기를 다시 만들어 주세요.',
    NOTE_OPERATIONS_PREVIEW_UNKNOWN: '정리 미리보기 기록을 찾지 못했어요. 앱을 다시 켰을 수 있어요. 정리 미리보기를 다시 만들어 주세요.',
    NOTE_OPERATIONS_ROOT_CHANGED: '볼트 폴더가 옮겨지거나 바뀌었어요. 아무것도 옮기지 않았어요. 정리 미리보기를 다시 만들어 주세요.',
    NOTE_OPERATIONS_ALREADY_APPLIED: '이 정리 미리보기는 이미 적용했거나 되돌렸어요. 정리 미리보기를 다시 만들어 주세요.',
    NOTE_OPERATIONS_RECOVERY_REQUIRED: '지난 정리 적용이 마지막 단계에서 멈춰 있어요. ② 개인정보 가리기 탭 아래 되돌리기 기록에서 마무리하거나 되돌린 뒤 다시 해 주세요.',
    NOTE_OPERATIONS_OUTPUT_CHANGED: '옮길 자리에 다른 파일이 끼어들어 멈췄어요. 덮어쓰지 않았고, 옮긴 것은 그 자리에서 되돌렸어요. 정리 미리보기를 다시 만들어 주세요.',
    NOTE_OPERATIONS_BACKUP_PERMISSIONS_REQUIRED: '백업 폴더가 다른 사용자도 읽을 수 있게 열려 있어 적용하지 않았어요. 백업 폴더 권한을 700으로 바꿔 주세요.',
    NOTE_OPERATIONS_BACKUP_VOLUME_MISMATCH: '백업 폴더와 볼트가 다른 디스크에 있어 한 번에 바꿀 수 없어요. 같은 디스크의 볼트에서 해 주세요.',
    NOTE_OPERATIONS_TREE_DEVICE_UNSUPPORTED: '옮길 파일이 볼트와 다른 디스크에 있어 옮길 수 없어요. 옮긴 것은 그 자리에서 되돌렸어요.',
    NOTE_OPERATIONS_RECOVERY_SOURCE_CHANGED: '옮기는 동안 볼트의 파일이 바뀌어 멈췄어요. 옮긴 것은 그 자리에서 되돌렸어요. 정리 미리보기를 다시 만들어 주세요.',
    VAULT_TIDY_TRANSACTION_RECORD_LIMIT: '옮길 파일과 고칠 노트가 너무 많아 거래 일지를 쓸 수 없어요. 아무것도 옮기지 않았어요.',
    NOTE_OPERATIONS_TREE_SYMLINK_OR_SPECIAL: '볼트 안에 바로가기나 특수 파일이 있어 적용하지 않았어요.',
    NOTE_OPERATIONS_TREE_FILE_UNSUPPORTED: '볼트 안에 다른 이름으로도 연결된(하드 링크) 파일이 있어 적용하지 않았어요.',
    NOTE_OPERATIONS_TREE_ACL_UNSUPPORTED: '볼트 안에 특수 권한(ACL)이 걸린 파일이 있어 적용하지 않았어요.',
    VAULT_TIDY_APPLY_BLOCKED: '이 미리보기는 적용할 수 없어요(한도 초과 또는 옮길 파일 없음). 미리보기의 안내를 확인해 주세요.',
    WORKSPACE_PAIR_SETS_LIMIT: '자주 쓰는 폴더 연결은 20개까지 저장할 수 있어요. 안 쓰는 연결을 뺀 뒤 다시 저장해 주세요.',
    WORKSPACE_PAIR_SET_NAME_INVALID: '연결 이름은 한 줄로 1~60자까지 적어 주세요.',
    WORKSPACE_PAIR_SET_UNKNOWN: '그 연결을 찾지 못했어요. 목록을 다시 불러왔으니 확인해 주세요.',
    WORKSPACE_PAIR_SAME_FOLDER: '원본 폴더와 볼트 폴더가 같아요. 서로 다른 두 폴더를 골라 주세요.',
    VAULT_FOLLOW_ACTIVE: '구조 미리보기를 이미 만들고 있어요. 끝난 뒤 다시 해 주세요.',
    VAULT_FOLLOW_UNKNOWN: '구조 미리보기 작업을 찾지 못했어요(앱을 다시 켰을 수 있어요). 다시 만들어 주세요.',
    SERVER_STOPPING: '앱이 종료되는 중이에요. 앱을 다시 켠 뒤 해 주세요.',
    SESSION_UNAVAILABLE: '앱 서버와 연결하지 못했어요. 앱을 다시 켜 주세요.'};
  function readable(error) {
    const code = String(error?.code || error?.message || '');
    if (/^VAULT_SYNC_(SOURCE|TARGET|PRACTICE)_ACCESS_DENIED$/.test(code)) window.OmniForgeUxShell?.folderAccess?.(code);   // 되돌리는 순서를 창으로도 보인다
    if (Object.hasOwn(MESSAGES, code)) return MESSAGES[code];
    if (code.startsWith('VAULT_SYNC_CONVERSION_')) return '문서를 MD로 바꾸지 못했어요. 원본 파일이 열리는지 확인해 주세요.';
    if (/^(FileExistsError|PermissionError|OSError)$/.test(code)) return '볼트에 파일을 쓰지 못했어요. 같은 이름 파일이 있거나 쓰기 권한이 없어요. 기존 파일은 그대로 두었어요.';
    try { const text = tools()?.readable?.(error); if (text) return text; } catch (_) { /* 아래 기본 문장 */ }
    return '처리하지 못했어요. 잠시 뒤 다시 해 주세요.' + (code ? ' (코드: ' + code + ')' : '');
  }
  // 변환 실패의 원인(라이브러리 jobs.error)별 문장과 권하는 다음 행동. 없는 코드는 readable()의 기존 문장.
  // 한도 숫자(쪽수·MB)는 서버가 코드 상수에서 읽어 open·recent 응답의 failure_limits로 주므로 여기에는 적지 않는다(문장이 함수면 그 한도를 받는다).
  const mb = bytes => Number.isFinite(bytes) && bytes > 0 ? Math.round(bytes / 1048576) + 'MB' : '';
  const gb = bytes => Number.isFinite(bytes) && bytes > 0 ? Math.round(bytes / 1073741824) + 'GB' : '';
  const limitNote = value => value ? '(' + value + ')' : '';
  const FAILURE_CAUSES = {
    secret:{text:'암호가 걸린 문서예요. 암호를 푼 사본을 원본 폴더에 넣으면 변환할 수 있어요.', advice:'skip'},
    scan:{text:'글자가 없는 스캔 PDF예요. 이 Mac 안에서 글자 인식(OCR)을 해 봤지만 읽을 수 있는 글자를 찾지 못했어요. 손글씨만 있거나 아주 흐린 스캔일 수 있어요. 건너뛰기를 권해요.', advice:'skip'},
    scanold:{text:'글자가 없는 스캔 PDF라서 예전에는 변환하지 못했어요. 이제는 이 Mac 안에서 글자 인식(OCR)으로 읽을 수 있으니 다시 시도해 보세요.', advice:'retry'},
    sparse:{text:'글자를 거의 읽어 내지 못한 PDF예요(스캔이거나 글꼴이 깨짐). 지금은 글자 인식(OCR)을 지원하지 않아요. 글자가 있는 PDF로 다시 저장한 사본을 원본 폴더에 넣거나 건너뛰어 주세요.', advice:'skip'},
    large:{text:'문서가 너무 커서 변환하지 못했어요. PDF는 [다시 시도]를 고르면 앱이 쪽을 잘게 나눠서 바꿔요. 그래도 안 되거나 다른 형식이면 쪽을 나눈 사본을 원본 폴더에 넣어 주세요.', advice:'skip'},
    pages:{text:l => '쪽수가 한도' + limitNote(l.pdf_pages ? l.pdf_pages + '쪽' : '') + '를 넘어요. 쪽을 나눈 사본을 원본 폴더에 넣으면 변환할 수 있어요.', advice:'skip'},
    // 긴 PDF는 쪽을 나눠 변환한다. 문서당 기한에 끊기면 같은 저장 안에서 끝난 부분부터 자동으로 이어가고, 그래도 남으면 이 문장이 나온다.
    long:{text:'쪽을 나눠 이어서 바꿨지만 끝내 바꾸지 못한 쪽이 있어요(한 쪽만으로도 너무 무겁거나 읽을 수 없는 쪽). 다시 시도하면 처음부터 다시 바꿔요. 그 쪽을 뺀 사본을 원본 폴더에 넣으면 더 확실해요.', advice:'retry'},
    bytes:{text:l => 'PDF 파일이 한도' + limitNote(mb(l.pdf_bytes)) + '를 넘어요. [다시 시도]를 고르면 앱이 쪽을 잘게 나눠서 바꿔요. 그래도 안 되면 그림을 줄인 사본을 원본 폴더에 넣어 주세요.', advice:'skip'},
    // 쪽 표시가 있는 PDF는 한도를 넘으면 앱이 노트 여러 개(문서 (1), 문서 (2) …)로 나눠 저장한다. 이 문장은 그렇게 나눌 수 없는 문서에만 나온다.
    package:{text:l => '변환 결과(본문과 그림)가 노트 하나의 한도' + limitNote(mb(l.package_bytes)) + '를 넘고, 쪽 단위로 나눠 저장할 수도 없는 문서예요(한글·파워포인트 문서이거나 쪽을 나눠 변환한 긴 PDF). 쪽을 나누거나 그림을 줄인 사본을 원본 폴더에 넣으면 변환할 수 있어요.', advice:'skip'},
    heavypage:{text:l => '노트 여러 개로 나눠 저장하려 했지만, 한 쪽의 그림만으로 노트 하나의 한도' + limitNote(mb(l.package_bytes)) + '를 넘어요. 그 쪽의 그림을 줄인 사본을 원본 폴더에 넣으면 변환할 수 있어요.', advice:'skip'},
    table:{text:'표(엑셀 시트)가 너무 커서 변환하지 못했어요. 시트를 나누거나 빈 행·열을 지운 사본을 원본 폴더에 넣으면 변환할 수 있어요.', advice:'skip'},
    slides:{text:'슬라이드가 너무 많거나 슬라이드 처리량이 한도를 넘었어요. 슬라이드를 나눈 사본을 원본 폴더에 넣으면 변환할 수 있어요.', advice:'skip'},
    transient:{text:'일시적인 문제일 수 있어요. 다시 시도해 보세요.', advice:'retry'},
    // 전체 메모리 한도(문서 자체 한도가 아님): 변환기가 문서를 여러 개 바꾸며 쌓은 메모리에 이 문서가 얹혀 넘었다. 새 변환기에서는 될 수 있다.
    crowded:{text:'변환기 메모리가 차서 이번에는 바꾸지 못했어요. 문서의 문제가 아닐 수 있어요. 다시 시도해 보세요.', advice:'retry'},
    format:{text:'형식을 알 수 없거나 깨진 파일이에요. 원본 파일이 다른 프로그램에서 열리는지 확인해 주세요.', advice:'skip'},
    pptx:{text:'PPTX 안의 슬라이드 연결 정보가 깨져 있어요. PowerPoint나 Keynote에서 열어 새 이름으로 저장한 사본을 원본 폴더에 넣으면 변환할 수 있어요.', advice:'skip'},
    ppt:{text:'옛 PPT 형식의 글 상자 구조를 확실히 읽지 못했어요. PowerPoint에서 .pptx로 저장한 사본을 원본 폴더에 넣으면 변환할 수 있어요.', advice:'skip'},
    internal:{text:'앱 안에서 변환 결과를 맞추지 못했어요. 원본 문서의 문제는 아니에요. 다시 시도해 보고, 또 실패하면 건너뛰어 주세요.', advice:'retry'},
    empty:{text:'내용이 없는 빈 파일이에요. 건너뛰어도 돼요.', advice:'skip'},
    // 2026-11-16: 실데이터 실패 기록에서 문장이 없던 코드(documents.py·source_formats.py·png_ocr.py·library.py)
    malformed:{text:'변환기가 문서 안의 구조를 읽지 못했어요(파일 일부가 손상됐거나 변환기가 모르는 방식으로 저장됨). 원래 프로그램(PowerPoint·한글·Word 등)에서 열어 새 이름으로 저장한 사본을 원본 폴더에 넣으면 변환될 수 있어요.', advice:'skip'},
    emptyout:{text:'변환은 됐지만 읽어 낸 글자가 없어요(그림만 있거나 스캔이거나 빈 문서). 건너뛰기를 권해요.', advice:'skip'},
    html:{text:'웹 문서(.html)가 너무 크거나 태그가 너무 깊게 겹쳐 있거나 글자 인코딩을 알 수 없어 바꾸지 못했어요. 필요한 부분만 UTF-8로 따로 저장한 사본을 원본 폴더에 넣으면 변환할 수 있어요.', advice:'skip'},
    text:{text:'글 파일(.txt) 안에 글자가 아닌 데이터가 섞여 있거나 글자 인코딩을 알 수 없어요. 메모장 등에서 UTF-8로 다시 저장한 사본을 원본 폴더에 넣으면 변환할 수 있어요.', advice:'skip'},
    image:{text:'그림 크기(가로×세로 픽셀)가 한도를 넘어요. 그림을 줄인 사본을 원본 폴더에 넣으면 변환할 수 있어요.', advice:'skip'},
    source:{text:l => '원본 파일이 한도' + limitNote(mb(l.source_bytes)) + '보다 커요. 나누거나 그림을 줄인 사본을 원본 폴더에 넣으면 변환할 수 있어요.', advice:'skip'},
    changed:{text:'변환하는 사이에 원본 파일이 바뀌었어요. 다시 시도하면 바뀐 파일로 변환해요.', advice:'retry'},
    // 2026-11-17: '일시적인 문제'로 뭉쳐 있던 원인을 그대로 말한다.
    timeout:{text:'문서 하나에 정해진 시간 안에 변환을 끝내지 못했어요. 긴 PDF는 앱이 쪽을 나눠 끝난 부분부터 이어서 바꾸고, 더 진전이 없을 때만 여기에 남아요. 다시 시도해 볼 수 있고, 쪽을 나눈 사본을 원본 폴더에 넣으면 더 확실해요.', advice:'retry'},
    crash:{text:'변환기가 이 문서를 바꾸다가 오류로 멈췄어요. 다시 시도해 보고, 또 실패하면 원래 프로그램에서 새 이름으로 저장한 사본을 원본 폴더에 넣거나 건너뛰어 주세요.', advice:'retry'},
    pdfimage:{text:'PDF 안에 이 앱이 다루지 못하는 형식의 그림이 들어 있어요. 미리보기 앱 등에서 PDF로 다시 내보낸 사본을 원본 폴더에 넣으면 변환될 수 있어요.', advice:'skip'}};
  const FAILURE_REASON_CAUSE = {PASSWORD_REQUIRED:'secret', DOCUMENT_ENCRYPTED:'secret', ANYDOC_ENCRYPTED_DOCUMENT:'secret',
    OCR_REQUIRED_NO_EXTRACTABLE_TEXT:'scanold', SCAN_TEXT_NOT_RECOGNIZED:'scan', DOCUMENT_MEMORY_BUDGET_EXCEEDED:'large', LIBRARY_MEMORY_BUDGET_EXCEEDED:'crowded',
    EXISTING_CONVERTER_MISSING:'transient', LIBRARY_FILE_TIMEOUT:'timeout', LIBRARY_FILE_CANCELLED:'transient',
    SOURCE_FORMAT_UNKNOWN:'format', DOCUMENT_FORMAT_UNKNOWN:'format', DOCUMENT_UNSUPPORTED:'format', DOCUMENT_CORRUPT:'format', SOURCE_EMPTY:'empty',
    SOURCE_CONTAINER_INVALID:'format', NATIVE_INSPECTION_DOCUMENT_FAILED:'format', SOURCE_CONTAINER_RESOURCE_LIMIT:'large',
    // 2026-11-05: 실데이터 실패 기록에서 자주 나온 코드(source_image.py·library_export.py·documents.py·document_worker.py·legacy_office.py·note_package.py)
    PDF_SOURCE_ADMISSION_PAGE_LIMIT:'pages', PDF_CHUNK_PARTIAL:'long', PDF_CHUNK_INSPECTION_FAILED:'format', PDF_SOURCE_CONTAINER_BYTE_LIMIT:'bytes', LIBRARY_OUTPUT_PACKAGE_LIMIT:'package', LIBRARY_OUTPUT_PAGE_LIMIT:'heavypage', LIBRARY_OUTPUT_PART_LIMIT:'heavypage',
    PDF_SOURCE_TEXT_PAGE_EMPTY_REVIEW_REQUIRED:'sparse', SOURCE_TABLE_RESOURCE_LIMIT:'table', PPTX_SLIDE_RESOURCE_LIMIT:'slides',
    PPTX_SLIDE_RELATIONSHIP_INVALID:'pptx', PPT_TEXT_REFERENCE_AMBIGUOUS:'ppt',
    BUNDLE_LINK_ASSET_MISSING:'internal', BUNDLE_COMPACT_REFERENCE_UNSUPPORTED:'internal', SOURCE_HANCOM_INVENTORY_BINDING_MISMATCH:'internal',
    ANYDOC_MALFORMED_DOCUMENT:'malformed', EMPTY_MARKDOWN:'emptyout', PDF_JVM_MEMORY_LIMIT:'large', CONVERTER_NONZERO_EXIT:'crash',
    TXT_BINARY_CONTROL_CHARACTER:'text', TXT_BINARY_OR_UNMARKED_WIDE_ENCODING:'text', TXT_ENCODING_UNKNOWN:'text',
    HTML_BINARY_OR_UNMARKED_WIDE_ENCODING:'html', HTML_ENCODING_UNKNOWN:'html', HTML_INPUT_RESOURCE_LIMIT:'html', HTML_NESTING_LIMIT:'html', HTML_RESOURCE_LIMIT:'html', HTML_TABLE_RESOURCE_LIMIT:'html',
    PDF_CHUNK_OUTPUT_LIMIT:'package', PAGE_RECOVERY_PACKAGE_LIMIT:'package', PNG_DECODE_FAILED:'format', PNG_PIXEL_RESOURCE_LIMIT:'image',
    LIBRARY_SOURCE_SIZE_LIMIT:'source', SELECTED_DOCUMENT_CHANGED:'changed', PDF_CHUNK_SOURCE_PAGE_CHANGED:'changed',
    LIBRARY_RSS_MONITOR_UNAVAILABLE:'transient', XLSX_FORMULA_GROUP_RESOURCE_LIMIT:'table',
    PDF_SOURCE_EMBEDDED_IMAGE_FORMAT_UNVERIFIED:'pdfimage'};
  // 변환기가 스스로 멈춘 까닭(사용자가 누른 [멈추기]가 아님). 남은 문서는 실패가 아니라 [이어하기] 대상이다.
  const STOP_REASONS = {LIBRARY_MEMORY_BUDGET_EXCEEDED:'변환기가 쓰는 메모리가 한도를 넘었어요(문서를 여러 개 바꾸는 동안 쌓여요)', DOCUMENT_MEMORY_BUDGET_EXCEEDED:'문서 하나가 너무 커서 메모리 한도를 넘었어요',
    LIBRARY_STORAGE_RESERVE:l => '디스크에 남은 공간이 ' + (gb(l.free_bytes) ? gb(l.free_bytes) + '보다 적어요' : '부족해요') + '. 휴지통을 비우는 등 공간을 늘린 뒤 이어해 주세요',
    LIBRARY_RSS_MONITOR_UNAVAILABLE:'메모리 상태를 확인하지 못했어요. 맥이 한가해진 뒤 이어해 주세요'};
  // 자동으로 이어가는 보호 멈춤은 메모리 한도 두 가지뿐이다(2026-11-11 사용자 승인). 저장 공간 부족·감시 실패·원인 모름은 사람이 확인하고 [이어하기]를 누른다.
  const AUTO_CONTINUE_REASONS = new Set(['LIBRARY_MEMORY_BUDGET_EXCEEDED', 'DOCUMENT_MEMORY_BUDGET_EXCEEDED']), AUTO_DRY_LIMIT = 3;
  // 전체 한도로 멈출 때 바꾸던 문서는 자기 한도 안이었을 수 있다: 자동으로 이어갈 때 새 변환기에서 한 번 더 바꾼다(서버의 기존 다시 시도 경로).
  const RETRY_AFTER_STOP = 'LIBRARY_MEMORY_BUDGET_EXCEEDED';
  // 멈추게 한 문서가 실패로 남았을 때만 '그 문서는 실패로 남기고'라고 말한다.
  // 이유를 모르는 멈춤도 모른다고 말한다: 아무 말이 없으면 무엇을 확인할지 알 수 없다. 서버가 준 코드가 있으면 함께 보인다.
  const stopReasonText = (code, failed, limits) => { const known = STOP_REASONS[code], why = typeof known === 'function' ? known(limits || S.limits || {}) : known;
    return '변환기가 안전을 위해 중간에 멈췄어요: ' + (why || '원인을 확인하지 못했어요. 디스크에 남은 공간과 맥의 메모리를 확인해 주세요' + (/^[A-Z][A-Z0-9_]{2,80}$/.test(String(code || '')) && !/^PROTECTIVE_STOP_/.test(code) ? ' (원인 코드: ' + code + ')' : '')) + '.'
    + (!failed ? ' [이어하기]를 누르면 남은 문서를 이어서 바꿔요.' : code === RETRY_AFTER_STOP ? ' [이어하기]를 누르면 새 변환기로 나머지를 이어서 바꿔요. 멈출 때 바꾸던 문서는 실패로 남았지만 다시 시도하면 될 수 있어요.' : ' [이어하기]를 누르면 그 문서는 실패로 남기고 나머지를 이어서 바꿔요.'); };
  const failureCause = reason => FAILURE_CAUSES[FAILURE_REASON_CAUSE[String(reason || '')]] || null;
  // 실패 문장: 원인을 알면 원인별 문장(한도가 들어가는 문장은 서버가 준 숫자를 넣고, 아직 못 받았으면 숫자 없이), 모르면(옛 기록 등) 기존 문장.
  // 원인 코드는 왔는데 문장이 아직 없으면 기존 문장 뒤에 코드를 그대로 붙여 이유가 사라지지 않게 한다.
  const failureText = (error, reason, limits) => { const c = failureCause(reason); return c ? (typeof c.text === 'function' ? c.text(limits || S.limits || {}) : c.text) : readable({code:error}) + (reason && /^[A-Z][A-Z0-9_]{2,99}$/.test(String(reason)) ? ' (원인 코드: ' + reason + ')' : ''); };
  // 기본 선택(사용자 원칙): 원인을 모르는 실패는 [다시 시도]를 기본으로 켠다. 암호·스캔·한도 초과처럼 다시 해도 같은 원인만 [건너뛰기]를 권한다.
  const failureAdvice = item => item?.last_failure ? failureCause(item.last_failure_reason)?.advice || 'retry' : '';
  const BASIS = {hash:'내용(지문)이 같은 노트가 있어요', legacy_name:'이름이 같은 기존 노트가 있어요', legacy_wildcard:'가려진 이름(○)까지 맞는 기존 노트가 있어요',
    decided_pair:'전에 이 노트와 같은 문서라고 정했어요', decided_new:'전에 새 문서로 처리하기로 정했어요', origin_path:'같은 원본 위치에서 만든 노트가 있어요',
    legacy_ambiguous:'맞을 수 있는 노트가 여러 개예요', legacy_shared:'한 노트를 여러 원본이 가리켜요', no_match:'맞는 노트가 없어요', name_elsewhere:'다른 폴더에 같은 이름 노트가 있어요',
    same_name:'이름이 같은 노트가 있어 건너뛰어요 (내용은 비교하지 않았어요)', same_name_ambiguous:'이름이 같은 노트가 여러 개예요', same_name_other_format:'이름은 같지만 다른 형식의 원본에서 만든 노트예요'};
  const REASONS = {earlier_result:'앱이 예전에 만든 변환 결과 폴더의 파일', earlier_result_part:'앱이 변환하면서 함께 만든 부속 파일', unsupported:'변환할 수 없는 형식', not_selected:'허용 형식에서 꺼 둔 형식', empty:'빈 파일', code_folder:'프로그램 폴더 안 텍스트', office_temp:'오피스 임시 파일', web_page_parts:'저장한 웹페이지의 부속 파일(…_files 폴더)', user_skipped:'건너뛰기로 표시함'};
  const FOLDER_STATUS = {same:'같은 이름', auto:'비슷한 이름', saved:'전에 저장한 연결', review:'확인 필요', new:'볼트에 없음 · 새 폴더'};
  const VIEWS = [['new', '새 문서'], ['exists', '이미 있음'], ['changed', '원본이 바뀜'], ['review', '확인 필요'], ['excluded', '제외(문서 아님)']];
  const JOB_STATE = {converting:'문서를 MD로 바꾸는 중이에요', publishing:'볼트에 저장하는 중이에요', finished:'저장을 마쳤어요', failed:'저장하지 못했어요',
    stopping:'멈추는 중이에요', stopped:'멈췄어요', interrupted:'앱이 꺼져서 저장이 중간에 멈췄어요'};
  const jobLabel = j => JOB_STATE[j.stop_requested && ['converting', 'publishing'].includes(j.state) ? 'stopping' : j.state] || j.state;
  const PAGE = 200, CUSTOM = '\u0000custom', MASK_LIMIT = 200, MASK_NAME = /^[가-힣]{2,5}$/;
  // 화면에는 서버가 가린 이름(rel_display)을 쓰고, 고르기·시작 요청에는 원래 rel을 그대로 쓴다.
  const shownRel = x => x.rel_display || x.rel;
  const scopeBody = () => S.scope?.length ? {scope:S.scope} : {};
  const shownSource = p => S.shown[p + '\u0000' + S.target] || p;
  const dirOf = rel => { const i = String(rel).lastIndexOf('/'); return i < 0 ? '' : rel.slice(0, i); };
  // 서버 검사(_relative)와 같은 기준: 비우지 않고, /로 시작하지 않고, 빈 칸·.·..·점으로 시작하는 이름이 없다.
  const relativeOk = v => typeof v === 'string' && !!v && v.length <= 1024 && !v.startsWith('/') && !v.includes('\\') && !/[\u0000-\u001f]/.test(v) && v.split('/').every(p => p && p !== '.' && p !== '..' && !p.startsWith('.'));
  // ① 자주 쓰는 짝·최근 짝 (2026-11-04): 목록은 서버(workspace-tools/vault-sync)에만 있고, 화면에는 이름과 두 폴더 이름만 보인다.
  const folderName = p => String(p || '').split('/').filter(Boolean).at(-1) || String(p || '');
  const pairLabel = (source, target) => folderName(source) + ' → ' + folderName(target);
  const samePair = (a, b) => a.source === b.source && a.target === b.target;
  const pairOk = p => !!p && typeof p.source === 'string' && p.source.startsWith('/') && typeof p.target === 'string' && p.target.startsWith('/') && p.source !== p.target;
  // 서버 응답을 화면 모양으로: 세트는 id·이름이 있어야 하고, 세트로 저장된 짝은 최근 목록에서 빼며, 최근은 5개까지.
  const cleanPairs = value => ({sets:(Array.isArray(value?.sets) ? value.sets : []).filter(s => pairOk(s) && typeof s.id === 'string' && typeof s.name === 'string' && !!s.name).map(s => ({id:s.id, name:s.name, source:s.source, target:s.target, missing:s.missing === true})),
    recent:(Array.isArray(value?.recent) ? value.recent : []).filter(pairOk).map(p => ({source:p.source, target:p.target, missing:p.missing === true}))});
  const visibleRecent = (sets, recent) => recent.filter(p => !sets.some(s => samePair(s, p))).slice(0, 5);
  // ---- 카드 접힘·실패 묶음 model(순수 함수, 시험용으로 공개. 2026-11-05)
  // flow_steps.js의 cardStates와 같은 규칙을 이 탭의 네 카드에 맞춘 것(⑤ 볼트 정리는 독립). current: 자동으로 정한 지금 단계(1~4),
  // fixing: [고치기]로 다시 연 카드(current보다 앞일 때만 뜻이 있다), locked: 작업 중이면 [고치기]를 감춘다, alerts: 오류 안내가 남은 카드는 끝났어도 접지 않는다.
  // 끝난(done) 카드는 접어 요약 한 줄 + [고치기]로 보이고, 지금(now) 카드는 본문을 그대로 보인다. 다시 연 카드에는 [접기]가 붙는다.
  // viewing(2026-11-17): 작업 중(locked)에는 고칠 수 없지만 끝난 카드를 [보기]로 펼쳐 볼 수는 있다. 지금 단계는 그대로이고 안의 버튼·입력은 잠겨 있다.
  // 덜어낸 첫 화면(2026-12-03): 아직 차례가 아닌(later) 카드도 접는다. 다음에 누를 버튼이 든 카드는 keep으로 펼쳐 두고, 접힌 later 카드는 [보기]로 펼쳐 볼 수 있다(peek).
  // undone(2026-12-06): 앱을 다시 켜 지난 멈춘 저장만 보이는 동안에는 앞 카드를 이번에 끝낸 적이 없다. ✓ 대신 숫자로 두고 [보기]로 펼친다.
  const twoColumns = typeof window.matchMedia === 'function' ? window.matchMedia('(min-width:1100px)') : null;
  // 넓은 두 칸에서 저장이 도는 동안에는 ③ 미리보기를 보기 전용으로 펼쳐 둔다(2026-12-26): 오른쪽 칸이 제목 한 줄만 남아 비지 않게.
  // 저장 작업이 실제로 돌고(active) 보여 줄 미리보기가 있을 때(hasPreview)만이다. 창을 다시 열어 미리보기가 없으면 접어 두고, 그때는 안내가 칸을 채운다.
  function pinPreview(states, wide, active, hasPreview) {
    const three = states[2];
    if (wide && active && hasPreview && three.view && !three.open) Object.assign(three, {open:true, seen:true, pinned:true});
    return states;
  }
  function cardStates(current, fixing, locked, alerts, viewing, keep, peek, undone) {
    const step = fixing > 0 && fixing < current ? fixing : current;
    return [1, 2, 3, 4].map(k => {
      const state = k === step ? 'now' : k < current && !undone?.has(k) ? 'done' : 'later', view = state === 'done' && !!locked, seen = view && viewing === k;
      const held = !!alerts?.has(k) || !!keep?.has(k), peeked = state === 'later' && !held && peek === k;
      return {k, state, open:state === 'now' || held || seen || peeked, fix:state === 'done' && !locked, back:k === step && step !== current, view, seen, peek:state === 'later' && !held, peeked};
    });
  }
  // 다음에 누를 한 곳(2026-11-12): 빛나는 버튼은 화면에 하나뿐이다. 카드의 now/later(=[고치기]로 다시 연 카드)와 따로, 실제로 일이 이어지는 버튼을 고른다.
  // 폴더를 아직 안 골랐으면 그 폴더 버튼 → 둘 다 골랐으면 [이 폴더로 미리보기](키는 'open' 그대로) → 열었으면 [미리보기 만들기](설정을 고쳐 미리보기가 낡았을 때도) → 미리보기가 준비되고 고른 문서가 있으면 [저장].
  // 저장이 멈춰 있으면(stopped: 이번 작업이 멈춤, 또는 폴더를 열지 않은 채 지난 멈춘 작업 last가 보임) ④의 [이어하기]가 다음이다.
  // 작업 중(locked)이거나 저장 작업 결과를 보는 중(job), 고른 문서가 0개면 빛나는 버튼이 없다.
  function nextAction(v) {
    if (v.locked) return '';
    if (v.stopped || !v.opened && v.last) return 'resume';
    if (v.job) return '';
    if (!v.opened) return !v.source ? 'pick-source' : !v.target ? 'pick-target' : 'open';
    if (!v.ready) return 'preview';
    return v.total > 0 ? 'start' : '';
  }
  // ③ 목록: 지난번 변환에 실패한 문서(last_failure)는 새 문서 사이에 섞지 않고 묶음으로, 나머지는 본 목록으로.
  const splitFailed = items => ({failed:items.filter(i => i.last_failure), fresh:items.filter(i => !i.last_failure)});

  // ---- 서버 요청: 다른 탭과 같은 토큰 방식(/api/session → X-Omniforge-Token)
  let token = '';
  async function session() {
    if (token) return token;
    const r = await fetch('/api/session', {credentials:'same-origin', cache:'no-store'});
    if (!r.ok) { const e = Error('SESSION_UNAVAILABLE'); e.code = 'SESSION_UNAVAILABLE'; throw e; }
    token = (await r.json()).token; return token;
  }
  async function api(action, body) {
    const t = await session();
    const r = await fetch('/api/vault-sync/' + action, {method:'POST', credentials:'same-origin', cache:'no-store', headers:{'Content-Type':'application/json', 'X-Omniforge-Token':t}, body:JSON.stringify(body)});
    let value = null; try { value = await r.json(); } catch (_) { value = null; }
    if (!r.ok) { const e = Error(value?.error || 'HTTP_' + r.status); e.code = value?.error || 'HTTP_' + r.status; throw e; }
    return value;
  }
  const cancelled = e => /CANCELLED|CANCELED/.test(String(e?.code || e?.message || ''));
  // 폴더 읽기에 붙이는 이름(32자리 16진수). [그만두기]가 이 이름으로 서버의 읽기를 멈춘다. 만들 수 없으면 이름 없이 읽고 버튼도 없다.
  const newRequestId = () => { try { const a = new Uint8Array(16); window.crypto.getRandomValues(a); return [...a].map(b => b.toString(16).padStart(2, '0')).join(''); } catch (_) { return ''; } };
  // 원본은 Finder 창에서 폴더·파일을 여러 개 고를 수 있다(2026-12-24). 앱이 {parent, items}를 준다: parent가 원본 폴더,
  // items가 그 아래에서 고른 항목(비어 있으면 폴더 전체). 즐겨찾기·경로 입력으로 고르면 지금처럼 폴더 하나다.
  const canPickSources = () => typeof window.omniforgeNative?.chooseSources === 'function';
  async function chooseFolder(which) {
    const native = typeof window.omniforgeNative?.chooseFolder === 'function', many = which === 'source' && canPickSources();
    let scope = null;
    const choose = async start => {
      scope = null;
      if (!many) return native ? window.omniforgeNative.chooseFolder('of-vault-' + which + '-native', start) : api0('/api/markdown/pick-folder');
      const picked = await window.omniforgeNative.chooseSources(start);
      if (picked?.error) { say(1, String(picked.error), 'bad'); return {path:''}; }
      const items = Array.isArray(picked?.items) ? picked.items : [];
      // 고른 항목 가운데 하나라도 쓸 수 없으면 고르지 않은 것으로 한다. 말없이 빼거나 폴더 전체로 넓히지 않는다.
      if (picked?.parent && !items.every(relativeOk)) { say(1, '고른 항목 가운데 쓸 수 없는 이름이 있어요(숨김 파일이거나 이름에 \\ 같은 문자가 있어요). 다시 골라 주세요.', 'bad'); return {path:''}; }
      if (picked?.parent && items.length) scope = items;
      return {path:typeof picked?.parent === 'string' ? picked.parent : ''};
    };
    const value = window.OmniForgeFolderFavorites?.choose ? await window.OmniForgeFolderFavorites.choose(choose) : await choose();
    return {path:value?.path || '', scope:value?.path ? scope : null};
  }
  async function api0(path) {
    const t = await session();
    const r = await fetch(path, {method:'POST', credentials:'same-origin', cache:'no-store', headers:{'Content-Type':'application/json', 'X-Omniforge-Token':t}, body:'{}'});
    const value = await r.json().catch(() => null);
    if (!r.ok) { const e = Error(value?.error || 'HTTP_' + r.status); e.code = value?.error; throw e; }
    return value;
  }

  // ---- 상태
  const S = {source:'', target:'', opened:null, epoch:0, busy:'', choices:{}, scope:null, exts:null, naming:'same', sameName:true, rulesChanged:false, handoffNote:0,
    preview:null, previewNote:'', view:'new', limit:PAGE, picks:{new:new Set(), changed:new Set()}, reviewPick:{},
    job:null, jobNote:'', timer:0, poll:0,
    auto:{count:0, published:0, failed:0, dry:0, gaveUp:false, retry:new Set(), retried:new Set()}, autoStart:false, autoFrom:null, resumeBox:null,  // 메모리 한도 보호 멈춤 뒤 자동 이어가기: 누계 · 다음 미리보기 뒤 확인창 없이 시작 · 멈춘 작업(못 이으면 되돌려 보인다)
    notes:{1:null, 2:null, 3:null, 4:null, 5:null}, last:null, done:null, resumePick:null, resumeAfterSave:null, resumeNote:'', tidy:null, tidyBackup:true, tidyResult:null,
    tidyPlace:'inside', tidyOutside:'', tidyScope:'folder', tidyJob:null,  // ⑤ 옮길 범위(2026-11-15): 'folder' = 고른 볼트 폴더 안만(기본) · 'vault' = 볼트 전체. tidyJob = 진행 중인 미리보기 작업
     // ⑤ 첨부를 둘 곳(6단위): 'inside' = 볼트 안 _attachments(기본) · 'outside' = 볼트 밖 폴더(화면 상태만, 저장하지 않음)
    shown:{},  // 원본\0볼트 폴더 연결 → 서버가 그 짝의 가릴 이름으로 가린 원본 경로
    maskBody:true, maskText:'', maskSuggestPick:new Set(), otherConversion:false,
    pairs:{sets:[], recent:[]},  // 자주 쓰는 짝(세트)·최근 짝: 서버 vault/pairs 응답 그대로
    limits:{},  // 실패 문장에 넣을 한도(쪽수·바이트): 서버 open·recent 응답의 failure_limits
    fixing:0, viewing:0, peek:0, tidyOpen:false, failedOpen:true};  // [고치기]로 다시 연 카드 번호(0이면 없음) · ③ 지난번 실패 묶음 펼침 여부
  const say = (k, text, tone = '') => { S.notes[k] = text ? {text, tone} : null; };
  // 안내문 속 "N단계 이름"(이 탭의 카드)과 "② 개인정보 가리기"(다른 탭)는 눌러서 바로 가는 버튼으로 그린다(2026-11-10).
  // 카드는 숫자+이름, 탭은 탭 막대와 같은 ①②③ 표기라 두 번호 체계가 섞이지 않는다.
  const CARD_NAMES = {1:'두 폴더 고르기', 2:'폴더 연결 확인', 3:'미리보기', 4:'볼트에 저장', 5:'볼트 정리하기'};
  const TAB_LINKS = {'① 문서를 노트로 바꾸기':'vault', '② 개인정보 가리기':'mask', '③ 노트끼리 잇기':'links'};
  const STEP_LINK = new RegExp('(' + Object.entries(CARD_NAMES).map(([k, v]) => k + '단계 ' + v).join('|') + '|[1-5]단계|' + Object.keys(TAB_LINKS).join('|') + ')');
  function goTab(name) { tools()?.selectTab?.(name); }
  // [기존 노트에도 적용]: 규칙 세트는 저장을 시작할 때만 읽으므로 이미 넣은 노트에는 적용되지 않는다. ② 개인정보 가리기를
  // 이 짝의 볼트 폴더와 같은 세트로 채워 연다. 미리보기와 적용은 ②에서 사용자가 직접 한다(여기서는 아무것도 바꾸지 않는다).
  const APPLY_HINT = '누르면 ② 개인정보 가리기가 이 볼트 폴더와 같은 세트로 채워져 열려요. 후보를 확인하고 적용하기 전에는 아무것도 바꾸지 않아요.';
  const HANDOFF_ERRORS = {WORKER_ALREADY_ACTIVE:'② 개인정보 가리기에서 작업이 진행 중이에요. 끝난 뒤 다시 눌러 주세요.',
    RULE_NOT_FOUND:'저장해 둔 규칙 세트를 찾을 수 없어요. ② 개인정보 가리기에서 지워졌을 수 있어요. 다른 세트를 고르거나 ②에서 세트를 다시 저장해 주세요.'};
  function applyExistingRow(id, lead, run) {
    const row = n('div', undefined, 'of-vault-apply-existing'), text = n('p', lead), go = btn('기존 노트에도 적용', run);
    row.id = id + '-row'; go.id = id; row.append(text, go, n('small', APPLY_HINT, 'of-step-hint'));
    return {row, text, go};
  }
  function applyToExisting(k, set) {
    const w = tools(), folder = S.target;
    if (!set?.id || !folder || locked() || !w?.maskFromVault) return;
    const tell = (text, tone) => { say(k, text, tone); S.handoffNote = text ? k : 0; render(); };
    const there = w.maskHandoffState?.() || {};
    if (there.busy) { tell(HANDOFF_ERRORS.WORKER_ALREADY_ACTIVE, 'warn'); return; }
    const open = async () => {
      try { await w.maskFromVault(folder, set.id); if (S.handoffNote === k) tell(''); }
      catch (error) { tell(HANDOFF_ERRORS[String(error?.code || error?.message || '')] || readable(error), 'bad'); }
    };
    if (!there.hasWork) { void open(); return; }
    // ②에서 보던 미리보기·적어 둔 규칙을 말없이 바꾸지 않는다.
    const text = '② 개인정보 가리기에 보던 미리보기나 적어 둔 규칙이 있어요. 이 볼트 폴더와 ‘' + set.name + '’ 세트로 바꾸면 화면에서 사라져요(지난 작업은 작업 기록에 남아요). 계속할까요?';
    if (!w.openDialog) { if (window.confirm?.(text)) void open(); return; }
    const body = n('div', undefined, 'of-vault-confirm'), actions = n('div', undefined, 'of-rule-links');
    const cancel = btn('취소', () => w.closeDialog()), go = btn('바꾸고 열기', () => { w.closeDialog(); void open(); }, 'of-primary');
    cancel.id = 'of-vault-handoff-cancel'; go.id = 'of-vault-handoff-go';
    actions.append(cancel, go); body.append(n('p', text), actions); w.openDialog('② 화면을 바꿔요', body);
  }
  function goCard(k) {
    const c = cards[k]; if (!c) return;
    if (c.body.hidden) { if (k === 5) S.tidyOpen = true; else if (locked()) S.viewing = k; else if (c.card.dataset.state === 'later') S.peek = k; else S.fixing = k; render(); }
    c.card.scrollIntoView?.({behavior:'smooth', block:'start'});
    (c.body.hidden ? c.fix : c.content.querySelector?.('button, input, select'))?.focus?.();
  }
  function richNote(text) {
    return String(text).split(STEP_LINK).filter(Boolean).map(part => {
      if (!STEP_LINK.test(part)) return part;
      const tab = TAB_LINKS[part], k = Number(part[0]);
      const link = btn(part, () => tab ? goTab(tab) : goCard(k), 'of-step-link');
      link.setAttribute('aria-label', part + (tab ? ' 탭으로 가기' : ' 카드로 가기')); return link;
    });
  }
  const ready = () => S.preview?.state === 'ready' && S.preview.result ? S.preview.result : null;
  const jobActive = () => ['converting', 'publishing'].includes(S.job?.state);
  const locked = () => !!S.busy || jobActive();
  const stopPolling = () => { clearTimeout(S.timer); S.timer = 0; S.poll++; };
  function invalidatePreview(message) {
    stopPolling(); if (S.busy === 'preview') S.busy = '';
    // 만들던 미리보기를 버릴 때(폴더를 바꿈 등)는 서버 작업도 그만두게 한다: 서버는 미리보기를 한 번에 하나만 만든다.
    if (S.preview?.state === 'running' && S.preview.id) { S.cancelSent = Date.now(); api('preview-cancel', {preview_id:S.preview.id}).catch(() => {}); }
    S.previewStopping = false;
    S.preview = null; S.previewNote = message || ''; S.picks.new.clear(); S.picks.changed.clear(); S.reviewPick = {}; S.view = 'new'; S.limit = PAGE; S.failedOpen = true;
  }

  // ---- 화면 뼈대: 네 카드는 한 번만 만들고, 안쪽 내용만 다시 그린다.
  const wrap = n('div', undefined, 'of-vault-wrap of-steps'); wrap.id = 'of-vault-steps';
  const head = n('header', undefined, 'of-vault-head'), title = n('h2', '문서를 노트로 바꿔 볼트에 넣기');
  head.append(title, n('p', '문서를 노트(.md)로 바꿔 볼트에 넣어요. 원본과 기존 노트는 그대로예요.', 'of-step-hint'));
  wrap.append(head);
  const cards = {};
  for (const [k, name] of [[1, '두 폴더 고르기'], [2, '폴더 연결 확인'], [3, '미리보기'], [4, '볼트에 저장'], [5, '볼트 정리하기']]) {
    const card = n('section', undefined, 'of-step-card'), h = n('div', undefined, 'of-step-head'), num = n('span', String(k), 'of-step-num'), label = n('strong', name), sum = n('span', '', 'of-step-sum');
    const body = n('div', undefined, 'of-step-body'), content = n('div', undefined, 'of-step-content'), note = n('div', undefined, 'of-step-state'), fix = btn('고치기', () => toggleFix(k), 'of-step-fix');
    card.id = 'of-vault-step-' + k; label.id = card.id + '-title'; sum.id = card.id + '-summary'; content.id = card.id + '-content'; note.id = card.id + '-state'; body.id = card.id + '-body'; fix.id = card.id + '-fix';
    note.setAttribute('role', 'status'); note.setAttribute('aria-live', 'polite'); note.hidden = true; num.setAttribute('aria-hidden', 'true'); card.setAttribute('aria-labelledby', label.id); fix.hidden = true;
    const viewNote = n('p', '작업이 도는 동안에는 보기만 할 수 있어요. 고치려면 작업이 끝난 뒤 [고치기]를 눌러 주세요.', 'of-vault-view-only'); viewNote.id = card.id + '-view-only'; viewNote.hidden = true;
    const extra = n('span', undefined, 'of-step-extra'); h.append(num, label, sum, extra); h.append(fix); body.append(viewNote, content, note); card.append(h, body); wrap.append(card);
    cards[k] = {card, sum, content, note, body, num, fix, viewNote, extra};
  }
  panel.append(wrap);
  // 카드 안내문 접기(2026-11-15): 50자가 넘는 안내문은 첫 문장만 보이고 [자세히]로 펼친다. 글은 그대로 두고 보이는 것만 접는다.
  function foldHint(p) {
    if (!p || p.dataset.folded || p.querySelector('button, input, select, a')) return;
    const text = p.textContent, cut = text.search(/(요|다)\.\s/);
    if (text.length <= 50 || cut < 0 || cut > text.length - 10) return;
    const rest = n('span', text.slice(cut + 2), 'of-hint-rest'), more = btn('자세히', () => {
      const open = more.getAttribute('aria-expanded') !== 'true'; more.setAttribute('aria-expanded', String(open)); more.textContent = open ? '접기' : '자세히'; rest.hidden = !open; }, 'link of-hint-more');
    rest.id = (p.id || 'of-vault-hint-' + (++hintCount)) + '-rest'; rest.hidden = true; more.setAttribute('aria-expanded', 'false'); more.setAttribute('aria-controls', rest.id);
    p.dataset.folded = 'true'; p.replaceChildren(text.slice(0, cut + 2), rest, more);
  }
  let hintCount = 0;
  const foldHints = () => { for (const p of wrap.querySelectorAll('.of-step-hint')) foldHint(p); };

  // ① 두 폴더
  const sourcePath = n('code', '', 'of-vault-path'), targetPath = n('code', '', 'of-vault-path');
  sourcePath.id = 'of-vault-source-path'; targetPath.id = 'of-vault-target-path';
  const pickSource = btn('원본 폴더 고르기', () => pick('source')), pickTarget = btn('볼트 폴더 고르기', () => pick('target'));
  pickSource.id = 'of-vault-pick-source'; pickTarget.id = 'of-vault-pick-target';
  // 빈 칸(2026-12-04): 경로가 없을 때는 점선 칸에 '끌어다 놓거나 고르기' 안내를 함께 보인다. 경로가 들어오면 안내는 사라진다.
  const row = (label, hint, path, button) => { const box = n('div', undefined, 'of-vault-folder'); const text = n('div'), slot = n('div', undefined, 'of-vault-slot'); slot.append(path, n('small', '폴더를 여기에 끌어다 놓거나 아래 버튼으로 골라요', 'of-vault-slot-hint')); text.append(n('strong', label), n('small', hint), slot); box.append(text, button); return box; };
  const where = n('p', '', 'of-step-hint'); where.id = 'of-vault-where';
  const found = n('p', '', 'of-step-hint'); found.id = 'of-vault-found';
  // 자주 쓰는 짝·최근 짝 줄(두 폴더 상자 위): 세트나 최근 짝을 누르면 두 폴더를 채우고 바로 연다. [열고 미리보기까지]는 열기 뒤 ③을 이어서 부른다.
  const pairsBox = n('div', undefined, 'of-vault-pairs'); pairsBox.id = 'of-vault-pairs';
  const setsRow = n('div', undefined, 'of-vault-pairs-row'), recentRow = n('div', undefined, 'of-vault-pairs-row');
  setsRow.id = 'of-vault-pair-sets'; recentRow.id = 'of-vault-recent-pairs'; setsRow.setAttribute('role', 'group'); setsRow.setAttribute('aria-label', '자주 쓰는 폴더 연결'); recentRow.setAttribute('role', 'group'); recentRow.setAttribute('aria-label', '최근 연결');
  const saveSetButton = btn('이 연결 저장', () => saveSetDialog()); saveSetButton.id = 'of-vault-pair-save';
  // ①이 접혀 있을 때도 [고치기] 없이 누를 수 있게 카드 머리에 같은 버튼을 하나 더 둔다. 아직 저장하지 않은 연결일 때만 보인다.
  const saveSetQuick = btn('이 연결 저장', () => saveSetDialog(), 'of-step-fix'); saveSetQuick.id = 'of-vault-pair-save-quick'; saveSetQuick.hidden = true; cards[1].extra.append(saveSetQuick);
  pairsBox.append(setsRow, recentRow);
  // 덜어낸 첫 화면(2026-12-03): [열기]는 없앴다. 두 폴더를 직접 고르면 열기와 미리보기가 저절로 이어지고, 채워져 있던 폴더는 이 버튼 하나로 미리보기까지 간다.
  const openPreviewButton = btn('이 폴더로 미리보기', () => openAndPreview(), 'of-primary'); openPreviewButton.id = 'of-vault-open-preview'; openPreviewButton.dataset.stepPrimary = 'true';
  const openStop = btn('그만두기', () => openCancel()); openStop.id = 'of-vault-open-stop'; openStop.hidden = true;
  const openRow = n('div', undefined, 'of-vault-actions'); openRow.append(openPreviewButton, openStop);
  const sourceRow = row('원본 폴더', '변환할 문서가 든 폴더 · 예: 문서/학교/2026 활동', sourcePath, pickSource),
    targetRow = row('볼트 폴더', '노트를 넣을 Obsidian 볼트 안 폴더 · 예: 업무/회의록', targetPath, pickTarget);
  sourceRow.id = 'of-vault-source-row'; targetRow.id = 'of-vault-target-row';
  // 고른 범위(2026-12-24): 폴더 전체가 아니라 그 안의 폴더·파일만 골랐을 때 무엇을 골랐는지 보여 준다.
  const sourceScope = n('details', undefined, 'of-vault-scope'), sourceScopeSummary = n('summary'), sourceScopeList = n('ul'), sourceScopeHint = n('small', '', 'of-vault-scope-hint');
  sourceScope.id = 'of-vault-source-scope'; sourceScopeHint.id = 'of-vault-source-scope-hint'; sourceScope.append(sourceScopeSummary, sourceScopeList); sourceScope.hidden = true;
  sourceRow.firstChild.append(sourceScope, sourceScopeHint);   // 글 묶음(이름·설명·경로 칸) 맨 아래
  // [연습 폴더로 해 보기](2026-12-04): 처음 쓰는 사람이 자기 자료를 고르지 않고 끝까지 해 볼 수 있게, 앱이 정한 한 곳
  // (문서/OmniForge 연습)에 폴더 둘과 연습 문서 둘을 만든다. 이미 있는 것은 바꾸지 않는다. 만든 뒤는 폴더를 고른 것과 같은 길이다.
  const practiceButton = btn('연습 폴더로 해 보기', () => practice()); practiceButton.id = 'of-vault-practice';
  const practiceRow = n('div', undefined, 'of-vault-practice'); practiceRow.id = 'of-vault-practice-row';
  practiceRow.append(practiceButton, n('small', '처음이라면: ‘문서/OmniForge 연습’ 폴더에 연습 문서 2개를 만들어 끝까지 한 번 해 볼 수 있어요. 내 자료는 건드리지 않고, 이미 있는 파일은 바꾸지 않아요.', 'of-step-hint'));
  // ‘지난 저장’ 한 줄(2026-12-04): 앱을 다시 켰을 때 끝난 마지막 저장을 알려 주고 그 볼트 폴더를 연다. 폴더는 서버가 그 기록(job_id)에서 찾는다.
  const doneTop = n('div', undefined, 'of-vault-done'), doneLast = n('div', undefined, 'of-vault-done'); doneTop.hidden = true; doneLast.hidden = true;   // ‘지난 저장’ 줄: ① 맨 위, 또는 멈춘 저장이 있으면 ④의 [이어하기] 상자 아래
  let doneRow = doneTop;
  cards[1].content.append(doneTop, pairsBox, sourceRow, targetRow, practiceRow, where, openRow, found);

  // ② 폴더 연결
  const pairIntro = n('p', '원본의 각 폴더가 볼트의 어느 폴더로 갈지 정해요. ‘확인 필요’ 폴더는 저장해야 그 안의 문서를 볼트에 넣을 수 있어요.', 'of-step-hint');
  const pairHint = n('p', undefined, 'of-step-hint'); pairHint.append(...richNote('1단계 두 폴더 고르기에서 두 폴더를 고르면 여기에 폴더 연결이 나와요.')); pairHint.id = 'of-vault-pair-hint';
  const folderList = n('div', undefined, 'of-vault-rows'); folderList.id = 'of-vault-folders';
  const autoBox = n('details', undefined, 'of-vault-more'); autoBox.id = 'of-vault-auto-folders';
  const autoSummary = n('summary'); const autoList = n('div', undefined, 'of-vault-rows'); autoBox.append(autoSummary, autoList);
  const extBox = n('fieldset', undefined, 'of-vault-exts'); extBox.id = 'of-vault-exts';
  // 노트 파일 이름(2026-11-03, 3단위): 원본과 같음이 기본. 서버 settings.naming에 저장하고, 미리보기의 '저장될 이름'에 반영된다.
  const NAMING = [['same', '원본과 같음'], ['omniforge', '뒤에 _omniforge'], ['date', '뒤에 _생성날짜']];
  const namingBox = n('fieldset', undefined, 'of-vault-naming'); namingBox.id = 'of-vault-naming';
  const namingSelect = n('select'), namingExample = n('small'); namingSelect.id = 'of-vault-naming-select'; namingExample.id = 'of-vault-naming-example';
  namingSelect.setAttribute('aria-label', '노트 파일 이름 규칙');
  for (const [v, text] of NAMING) { const o = n('option', text); o.value = v; namingSelect.append(o); }
  namingSelect.onchange = () => { S.naming = namingSelect.value; paintNamingExample(); };
  const namingLabel = n('label', undefined, 'of-tools-check'); namingLabel.append(n('span', '새 노트의 파일 이름'), namingSelect);
  // 이름이 같으면 건너뛰기(2026-12-24): 볼트 폴더 어디에든 같은 이름 노트가 있으면 '이미 있음'으로 본다. 서버 settings.skip_same_name, 기본 켬.
  const sameNameCheck = n('input'); sameNameCheck.type = 'checkbox'; sameNameCheck.id = 'of-vault-same-name';
  sameNameCheck.onchange = () => { S.sameName = sameNameCheck.checked; };
  const sameNameLabel = n('label', undefined, 'of-tools-check'); sameNameLabel.append(sameNameCheck, n('span', '볼트에 이름이 같은 노트가 있으면 건너뛰기'));
  const sameNameHelp = n('small', '노트를 다른 폴더로 옮겼어도 파일 이름이 같으면 다시 변환하지 않아요. 내용은 비교하지 않고, 같은 이름이 여러 개면 ‘확인 필요’로 물어봐요.');
  namingBox.append(n('legend', '노트 파일 이름'), namingLabel, namingExample, sameNameLabel, sameNameHelp);
  function paintNamingExample() {
    const today = new Date(), date = today.getFullYear() + '-' + String(today.getMonth() + 1).padStart(2, '0') + '-' + String(today.getDate()).padStart(2, '0');
    const tail = S.naming === 'omniforge' ? '_omniforge' : S.naming === 'date' ? '_' + date : '';
    namingExample.textContent = '예: 운영 계획.hwp → 운영 계획' + tail + '.md · 원본이 바뀐 새 판은 뒤에 _날짜를 붙여요' + (S.naming === 'date' ? '(날짜가 같으면 한 번만).' : ' (운영 계획' + tail + '_' + date + '.md).') + ' 이미 들어간 노트의 이름은 바꾸지 않아요.';
  }
  const datalist = n('datalist'); datalist.id = 'of-vault-folder-list';
  const saveFolders = btn('이 연결로 저장', () => saveSettings({repreview:true, done:'폴더 연결·파일 형식·노트 이름 규칙을 저장했어요. 미리보기를 다시 만들어요.'}), 'of-primary'); saveFolders.id = 'of-vault-save-folders'; saveFolders.dataset.stepPrimary = 'true';
  const acceptAll = btn('제안대로 모두 수락', () => acceptSuggested()); acceptAll.id = 'of-vault-accept-all';
  const folderActions = n('div', undefined, 'of-rule-links'); folderActions.append(acceptAll, saveFolders);
  // 파일 이름의 실명 가리기: 저장된 목록은 서버 settings(S.opened.settings)에서만 읽고, 바꿀 때마다 바로 저장한다.
  const maskBox = n('fieldset', undefined, 'of-vault-mask'); maskBox.id = 'of-vault-mask';
  const maskList = n('div', undefined, 'of-vault-chips'), maskSuggest = n('div', undefined, 'of-vault-suggest'), maskInput = n('input'), maskBodyBox = n('input'), maskBodyLabel = n('label', undefined, 'of-tools-check');
  maskList.id = 'of-vault-mask-list'; maskSuggest.id = 'of-vault-mask-suggest';
  maskInput.id = 'of-vault-mask-input'; maskInput.type = 'text'; maskInput.placeholder = '예: 이지서, 김민준'; maskInput.setAttribute('aria-label', '가릴 이름 직접 입력 · 쉼표로 구분');
  maskInput.oninput = () => { S.maskText = maskInput.value; };
  maskBodyBox.id = 'of-vault-mask-body'; maskBodyBox.type = 'checkbox'; maskBodyBox.onchange = () => { S.maskBody = maskBodyBox.checked; };
  maskBodyLabel.append(maskBodyBox, n('span', '노트 본문에서도 가리기'));
  const maskSave = btn('가릴 이름 저장', () => saveMaskTyped()); maskSave.id = 'of-vault-mask-save';
  const maskEntry = n('div', undefined, 'of-vault-mask-entry'); maskEntry.append(maskInput, maskSave);
  maskBox.append(n('legend', '파일 이름의 실명 가리기'),
    n('p', '파일명·머리말에 쓸 이름만 가립니다. 목록의 이름은 새 노트·첨부 파일 이름과 머리말에서 ‘이○서’처럼 가리고, 본문 체크를 켜면 그 이름을 노트 안 글에서도 가립니다. 전화번호·주민번호 같은 본문 개인정보는 ② 개인정보 가리기에서 가립니다. 기존 노트는 바꾸지 않습니다.', 'of-step-hint'),
    maskList, maskSuggest, maskEntry, maskBodyLabel);
  // 변환하면서 가리기(2026-11-10): ② 개인정보 가리기에 저장한 규칙 세트를 새 노트 본문에 바로 적용한다. 세트 id·오탐 가능 종류 허용 여부는 서버 settings에 두고, 바꾸면 바로 저장한다.
  const rulesBox = n('fieldset', undefined, 'of-vault-mask of-vault-rules'); rulesBox.id = 'of-vault-rules';
  const rulesSelect = n('select'), rulesWarn = n('p', '', 'of-vault-warn'), rulesMissing = n('p', '', 'of-vault-warn'), rulesRiskyBox = n('input'), rulesRiskyLabel = n('label', undefined, 'of-tools-check'), rulesKinds = n('small', '', 'of-step-hint');
  rulesSelect.id = 'of-vault-rules-select'; rulesWarn.id = 'of-vault-rules-warn'; rulesMissing.id = 'of-vault-rules-missing'; rulesRiskyBox.id = 'of-vault-rules-risky'; rulesKinds.id = 'of-vault-rules-kinds';
  rulesSelect.setAttribute('aria-label', '변환하면서 적용할 규칙 세트'); rulesRiskyBox.type = 'checkbox';
  rulesRiskyLabel.append(rulesRiskyBox, n('span', '오탐 가능성이 있는 종류도 적용'));
  rulesSelect.onchange = () => { void saveRules(rulesSelect.value, false); };
  rulesRiskyBox.onchange = () => { void saveRules(savedRules().id, rulesRiskyBox.checked); };
  const rulesLabel = n('label', undefined, 'of-tools-field'); rulesLabel.append(n('span', '변환하면서 적용할 규칙 세트'), rulesSelect);
  // 세트가 하나도 없으면 만들 곳으로 바로 보낸다(② 개인정보 가리기 탭).
  const rulesGoMask = btn('② 개인정보 가리기에서 세트 만들기', () => goTab('mask')); rulesGoMask.id = 'of-vault-rules-go-mask'; rulesGoMask.hidden = true;
  const rulesApply = applyExistingRow('of-vault-apply-existing-2', '', () => applyToExisting(2, ruleSets().find(s => s.id === savedRules().id)));
  rulesApply.row.hidden = true;
  rulesBox.append(n('legend', '변환하면서 가리기'),
    n('p', '변환이 끝난 노트 본문에 ② 개인정보 가리기에 저장한 규칙 세트를 바로 적용해요. 후보를 확인하는 단계가 없어서 전화번호·주민등록번호처럼 오탐이 적은 종류만 기본으로 적용하고, 가린 자리 수는 노트 머리말(가린곳)과 저장 결과에 남겨요. 원본 문서와 기존 노트는 바꾸지 않아요.', 'of-step-hint'),
    rulesLabel, rulesGoMask, rulesKinds, rulesApply.row, rulesMissing, rulesWarn, rulesRiskyLabel);
  cards[2].content.append(pairHint, pairIntro, folderList, autoBox, extBox, namingBox, datalist, folderActions, maskBox, rulesBox);

  // ③ 미리보기
  const previewButton = btn('미리보기 만들기', () => makePreview(), 'of-primary'); previewButton.id = 'of-vault-preview'; previewButton.dataset.stepPrimary = 'true';
  const progress = n('div', undefined, 'of-vault-progress'), progressText = n('small'), progressBar = n('progress');
  progress.id = 'of-vault-preview-progress'; progressBar.setAttribute('aria-label', '원본 지문 확인 진행'); const previewStop = btn('그만두기', () => previewCancel()); previewStop.id = 'of-vault-preview-stop';
  progress.append(progressText, progressBar, previewStop); progress.hidden = true;
  const counts = n('div', undefined, 'of-vault-counts'); counts.id = 'of-vault-counts'; counts.setAttribute('role', 'group'); counts.setAttribute('aria-label', '미리보기 결과 칸');
  const warnings = n('div', undefined, 'of-vault-warnings'); warnings.id = 'of-vault-warnings';
  const list = n('div', undefined, 'of-vault-list'); list.id = 'of-vault-list';
  // 결과 칸·안내·목록을 한 영역으로 묶는다: [크게 보기]는 이 같은 요소를 키우므로 체크·보기 칸 상태가 그대로 남는다.
  const listZone = n('div', undefined, 'of-vault-listzone'), listBar = n('div', undefined, 'of-vault-listbar');
  const expandButton = n('button', '크게 보기'), download = n('a', '목록 내려받기(MD)');
  listZone.id = 'of-vault-listzone'; expandButton.id = 'of-vault-expand'; download.id = 'of-vault-download'; download.setAttribute('download', '');
  listBar.append(expandButton, download); listZone.append(listBar, counts, warnings, list);
  const expander = window.OmniForgeListExpand?.attach?.(listZone, expandButton) || null;
  cards[3].content.append(n('p', '원본 문서마다 볼트에 이미 있는지, 새 문서인지 확인해요. 이 단계에서는 파일을 만들지 않아요.', 'of-step-hint'), previewButton, progress, listZone);

  // ④ 저장
  const startButton = btn('선택한 0개 볼트에 저장', () => startDirect(), 'of-primary'); startButton.id = 'of-vault-start'; startButton.dataset.stepPrimary = 'true';
  // 확인창이 하던 일(무엇을 몇 개 넣는지)을 저장 버튼 바로 위 한 줄로 옮겼다(2026-12-03).
  const startDetail = n('small', '', 'of-step-hint'); startDetail.id = 'of-vault-start-detail'; startDetail.hidden = true;
  const jobBox = n('div', undefined, 'of-vault-job'); jobBox.id = 'of-vault-job';
  const otherBusy = n('p', '① 아래 ‘볼트 없이 변환만 하기’에서 변환이 진행 중이에요. 두 작업은 동시에 돌지 않아서, 그 변환이 끝나거나 멈춘 뒤에 볼트 저장을 시작할 수 있어요.', 'of-step-hint'); otherBusy.id = 'of-vault-other-busy'; otherBusy.hidden = true;
  const lastBox = n('div', undefined, 'of-step-state of-vault-last'); lastBox.id = 'of-vault-last'; lastBox.dataset.tone = 'warn'; lastBox.hidden = true;
  // 변환하지 못한 문서 모으기(2026-11-22): 저장이 끝나면 못 바꾼 문서의 원본 사본과 이유 목록을 볼트 폴더의 ‘_변환 못한 문서/시각’에 둔다.
  // 기본 켜짐. 값은 저장 요청(start)에 실어 보내고 설정에는 넣지 않는다(설정을 바꾸면 미리보기를 다시 만들어야 하므로).
  const collectBox = n('input'), collectLabel = n('label', undefined, 'of-tools-check'); collectBox.type = 'checkbox'; collectBox.id = 'of-vault-collect-failed'; collectBox.checked = true;
  collectBox.onchange = () => { S.collectFailed = collectBox.checked; };
  collectLabel.append(collectBox, n('span', '변환하지 못한 문서의 원본과 이유를 볼트의 ‘_변환 못한 문서’ 폴더에 모으기'));
  const collectHint = n('small', '저장을 시작한 시각 이름의 폴더에 원본 사본과 ‘변환 못한 문서 목록’ 노트를 만들어요. 원본 사본은 파일 이름과 내용 모두 개인정보를 가리지 않은 그대로 복사돼요(목록 노트에 적는 이름은 ‘가릴 이름’대로 가려요). 전에 모아 둔 원본은 다시 복사하지 않아요.', 'of-step-hint'); collectHint.id = 'of-vault-collect-hint';
  cards[4].content.append(n('p', '원본과 기존 노트는 바꾸지 않고, 고른 문서의 새 노트만 만들어요.', 'of-step-hint'), collectLabel, collectHint, startDetail, startButton, otherBusy, lastBox, doneLast, jobBox);
  // ③·④ 카드 바닥 고정 줄(2026-11-05): 긴 목록 아래의 [선택한 n개 볼트에 저장]이 안 보이므로 선택 개수와 같은 핸들러의 버튼을 복제해 둔다.
  // 카드가 지금(now) 단계이고 저장할 수 있을 때만 보이고, 진짜 버튼이 화면에 보이면 숨긴다. data-step-primary는 붙이지 않는다(주 버튼은 하나).
  function makeDock(k) {
    const box = n('div', undefined, 'of-vault-dock'), count = n('span', '', 'of-vault-dock-count'), button = btn('', () => startDirect(), 'of-primary');
    box.id = 'of-vault-dock-' + k; count.id = box.id + '-count'; button.id = box.id + '-start'; box.hidden = true; box.append(count, button); cards[k].card.append(box);
    return {box, count, button};
  }
  const docks = {3:makeDock(3), 4:makeDock(4)};
  let startVisible = false;
  if (typeof IntersectionObserver === 'function') new IntersectionObserver(entries => { startVisible = entries.some(e => e.isIntersecting); paintDocks(); }, {root:panel, threshold:0.9}).observe(startButton);
  function paintDocks() {
    const c = chosen(), total = c.selected.length + c.new_versions.length, can = !!ready() && !locked() && total > 0 && !startVisible;
    for (const [k, dock] of Object.entries(docks)) {
      dock.box.hidden = !(can && cards[k].card.dataset.state === 'now');
      dock.count.textContent = '고른 문서 ' + total + '개 · 원본과 기존 노트는 그대로 둬요'; dock.button.textContent = startButton.textContent; dock.button.disabled = startButton.disabled;
    }
  }

  // ⑤ 볼트 정리하기 (보강 C, 2026-11-03): 볼트 안에 흩어진 그림·첨부 중 노트가 링크로 가리키는 것만 볼트 맨 위 _images·_attachments로 모은다.
  // 미리보기는 서버가 읽기만 해서 만든다. 큰 볼트는 수십 초가 걸려 notes/vault-tidy-start로 작업을 시작하고 vault-tidy-status로 진행을 묻는다(2026-11-15).
  // 이 화면은 파일을 만들거나 옮기지 않는다.
  const TIDY_REASONS = {no_note_links:'가리키는 노트가 없어요', link_unsupported:'고칠 수 없는 링크 표기(참조 정의·HTML·#쪽 번호·모호한 이름·캔버스)로 가리켜요', mentioned_elsewhere:'링크가 아닌 자리에서도 이름이 나와 링크가 끊길 수 있어요', dot_folder:'점(.) 폴더는 훑지 않아요',
    already_in_place:'이미 _images·_attachments 안에 있어요', too_large:'64MB를 넘어요', excluded_kind:'Obsidian 자체 파일(canvas·base)이에요', excluded_folder:'제외 폴더예요', outside_scope:'고른 폴더 밖이에요'};
  const TIDY_WARNINGS = {note_too_large:'노트가 64MB를 넘어 안의 링크를 확인하지 못했어요', note_encoding:'노트를 UTF-8로 읽지 못해 안의 링크를 확인하지 못했어요', note_unreadable_links:'노트의 코드 구간을 나누지 못해 안의 링크를 확인하지 못했어요'};
  const TIDY_BLOCKERS = {CHANGE_LIMIT:'옮길 파일과 고칠 노트를 합쳐 2만 개를 넘어 한 번에 적용할 수 없어요. 볼트 크기는 상관없어요.', NOTE_BYTES_LIMIT:'고칠 노트의 크기를 합치면 512MB를 넘어 한 번에 적용할 수 없어요.',
    NOTHING_TO_MOVE:'옮길 파일이 없어요. 볼트는 이미 정리돼 있어요.', NOTES_UNREAD:'64MB를 넘어 읽지 못한 노트가 있어 적용할 수 없어요. 그 노트의 링크를 확인할 수 없어요.',
    OUTSIDE_NOT_FOUND:'밖 폴더를 찾지 못했어요. 폴더가 있는지 확인하고 다시 골라 주세요.', OUTSIDE_DOT_FOLDER:'점(.)으로 시작하는 폴더는 밖 폴더로 쓸 수 없어요.', OUTSIDE_INSIDE_VAULT:'고른 폴더가 볼트 안이에요. 볼트 밖의 폴더를 골라 주세요.',
    OUTSIDE_CONTAINS_VAULT:'고른 폴더가 볼트를 품고 있어요. 볼트와 겹치지 않는 폴더를 골라 주세요.', OUTSIDE_DEVICE_MISMATCH:'밖 폴더가 볼트와 다른 디스크에 있어요. 파일을 복사하지 않고 그대로 옮기므로 같은 디스크의 폴더여야 해요.',
    OUTSIDE_NOT_WRITABLE:'밖 폴더에 쓸 권한이 없어요.', OUTSIDE_OVERLAP:'밖 폴더가 백업 폴더와 겹쳐요. 다른 폴더를 골라 주세요.', OUTSIDE_FOLDER_CONFLICT:'밖 폴더 안에 만들 폴더 자리에 같은 이름의 파일이 있어요. 그 파일을 옮기거나 다른 폴더를 골라 주세요.',
    TREE_FILE_UNSUPPORTED:'고칠 노트 가운데 다른 이름으로도 연결된(하드 링크) 노트가 있어 적용할 수 없어요.', TREE_DEVICE_UNSUPPORTED:'옮길 파일이 볼트와 다른 디스크에 있어 적용할 수 없어요.',
    TREE_UNREADABLE:'고칠 노트를 읽을 수 없어 적용할 수 없어요.', SOURCE_CHANGED:'미리보기를 만드는 동안 고칠 노트가 바뀌었어요. 정리 미리보기를 다시 만들어 주세요.', PATH_INVALID:'옮길 파일이나 고칠 노트에 쓸 수 없는 이름(제어 문자)이 있어 적용할 수 없어요.',
    BACKUP_PERMISSIONS_REQUIRED:'백업 폴더가 다른 사용자도 읽을 수 있게 열려 있어 적용할 수 없어요. 백업 폴더 권한을 700으로 바꿔 주세요.', BACKUP_VOLUME_MISMATCH:'백업 폴더와 볼트가 다른 디스크에 있어 한 번에 바꿀 수 없어요.'};
  const tidyButton = btn('정리 미리보기 만들기', () => tidyPreview()); tidyButton.id = 'of-vault-tidy-preview';
  const tidyZone = n('div', undefined, 'of-vault-tidy'); tidyZone.id = 'of-vault-tidy';
  // 6단위(Q4): 첨부(그림이 아닌 파일)를 둘 곳. 기본은 볼트 안 _attachments. 밖 폴더를 고르면 그림은 그대로 _images로, 첨부만 밖으로 가고 링크는 file:/// 절대 주소가 된다.
  const placeBox = n('fieldset', undefined, 'of-vault-naming of-vault-tidy-place'); placeBox.id = 'of-vault-tidy-place';
  const placeTitle = n('legend', '첨부(그림이 아닌 파일)를 어디에 둘까요'); placeTitle.id = 'of-vault-tidy-place-title';
  const placeRadio = (value, label, id) => { const lab = n('label', undefined, 'of-tools-check'), input = n('input'); input.type = 'radio'; input.name = 'of-vault-tidy-place'; input.value = value; input.id = id; input.onchange = () => { if (input.checked) setTidyPlace(value); }; lab.append(input, n('span', label)); return [lab, input]; };
  const [insideLabel, insideRadio] = placeRadio('inside', '볼트 안 _attachments (기본, 권장)', 'of-vault-tidy-place-inside');
  const [outsideLabel, outsideRadio] = placeRadio('outside', '볼트 밖 폴더', 'of-vault-tidy-place-outside');
  const outsidePick = btn('폴더 고르기', () => pickOutside()); outsidePick.id = 'of-vault-tidy-outside-pick';
  const outsidePath = n('small'); outsidePath.id = 'of-vault-tidy-outside-path';
  const outsideWarn = n('p', 'Obsidian은 볼트 밖 파일을 상대 링크로 보여 주지 못해요. 그래서 그림은 그대로 볼트 안 _images에 두고, PDF 같은 첨부만 밖으로 보내며 노트의 링크는 file:/// 절대 주소로 바꿔요. 볼트를 다른 곳으로 옮기면 그 링크는 다시 고쳐야 해요.', 'of-vault-warn'); outsideWarn.id = 'of-vault-tidy-outside-warn';
  placeBox.append(placeTitle, insideLabel, outsideLabel, outsidePick, outsidePath, outsideWarn);
  // 옮길 범위(2026-11-15): 볼트 맨 위가 아니라 고른 폴더를 기본으로. 다른 프로그램이 쓰는 폴더의 첨부까지 옮기지 않도록.
  const scopeBox = n('fieldset', undefined, 'of-vault-naming of-vault-tidy-place'); scopeBox.id = 'of-vault-tidy-scope';
  const scopeRadio = (value, label, id) => { const lab = n('label', undefined, 'of-tools-check'), input = n('input'); input.type = 'radio'; input.name = 'of-vault-tidy-scope'; input.value = value; input.id = id; input.onchange = () => { if (input.checked) setTidyScope(value); }; lab.append(input, n('span', label)); return [lab, input]; };
  const [folderScopeLabel, folderScopeRadio] = scopeRadio('folder', '고른 볼트 폴더 안의 파일만 (기본)', 'of-vault-tidy-scope-folder');
  const [vaultScopeLabel, vaultScopeRadio] = scopeRadio('vault', '볼트 전체', 'of-vault-tidy-scope-vault');
  const scopeWarn = n('p', '볼트 안 모든 폴더의 그림·첨부가 옮겨질 수 있어요. 다른 프로그램이 파일을 넣는 폴더가 있으면 \'고른 볼트 폴더 안의 파일만\'을 골라 주세요.', 'of-vault-warn'); scopeWarn.id = 'of-vault-tidy-scope-warn';
  const scopeHint = n('small', '어느 범위든 링크는 볼트 전체 노트에서 찾아 고쳐요. 그래야 다른 폴더 노트의 링크가 끊기지 않아요.'); scopeHint.id = 'of-vault-tidy-scope-hint';
  scopeBox.append(n('legend', '어느 폴더의 그림·첨부를 옮길까요'), folderScopeLabel, vaultScopeLabel, scopeWarn, scopeHint);
  function setTidyScope(value) {
    if (S.tidyScope === value) return;
    S.tidyScope = value; S.tidy = null; S.tidyResult = null; say(5, ''); render();   // 범위가 바뀌면 지난 미리보기는 더는 맞지 않는다
  }
  // 미리보기 진행: 파일 목록 → 노트 읽기(n / 전체) → 계획. [그만두기]는 다음 노트로 넘어갈 때 멈춘다.
  const tidyProgress = n('div', undefined, 'of-vault-progress'), tidyProgressText = n('small'), tidyProgressBar = n('progress');
  tidyProgress.id = 'of-vault-tidy-progress'; tidyProgressBar.setAttribute('aria-label', '정리 미리보기 진행');
  const tidyStop = btn('그만두기', () => tidyCancel()); tidyStop.id = 'of-vault-tidy-stop';
  tidyProgress.append(tidyProgressText, tidyProgressBar, tidyStop); tidyProgress.hidden = true;
  function paintTidyProgress() {
    const j = S.tidyJob; tidyProgress.hidden = !j; if (typeof publishStep === 'function' && S.stepNow) publishStep(); if (!j) return;
    tidyProgressText.textContent = j.stopping ? '그만두는 중이에요…' : j.phase === 'notes' ? '노트에서 링크를 찾는 중 · ' + (j.done || 0).toLocaleString('ko-KR') + ' / ' + (j.total || 0).toLocaleString('ko-KR') + '개'
      : j.phase === 'plan' ? '옮길 곳을 정하는 중이에요…' : '볼트의 파일 목록을 만드는 중이에요…';
    tidyProgressBar.max = Math.max(1, j.total || 0); tidyProgressBar.value = j.phase === 'plan' ? tidyProgressBar.max : j.done || 0;
    tidyStop.disabled = !!j.stopping;
  }
  async function tidyCancel() {
    const j = S.tidyJob; if (!j?.job_id || j.stopping) return;
    j.stopping = true; paintTidyProgress();
    try { await tools().api('notes/vault-tidy-cancel', {job_id:j.job_id}); } catch (_) { /* 이미 끝났으면 그대로 둔다 */ }
  }
  function setTidyPlace(value) {
    if (S.tidyPlace === value) return;
    S.tidyPlace = value; S.tidy = null; S.tidyResult = null; say(5, ''); render();   // 둘 곳이 바뀌면 지난 미리보기는 더는 맞지 않는다
  }
  async function pickOutside() {
    if (locked()) return;
    const epoch = S.epoch; S.busy = 'pick'; render();
    try {
      const {path} = await chooseFolder('tidy-outside');
      if (epoch !== S.epoch || !path) return;
      if (path !== S.tidyOutside) { S.tidyOutside = path; S.tidy = null; S.tidyResult = null; }
      S.tidyPlace = 'outside'; say(5, '');
    } catch (error) { if (!cancelled(error)) say(5, readable(error), 'bad'); }
    finally { if (S.busy === 'pick') S.busy = ''; render(); }
  }
  function paintTidyPlace() {
    const outside = S.tidyPlace === 'outside';
    insideRadio.checked = !outside; outsideRadio.checked = outside; insideRadio.disabled = outsideRadio.disabled = !S.opened || locked();
    outsidePick.hidden = !outside; outsidePick.disabled = !S.opened || locked(); outsidePath.hidden = !outside; outsideWarn.hidden = !outside;
    outsidePath.textContent = outside ? (S.tidyOutside ? '밖 폴더: ' + S.tidyOutside : '아직 폴더를 고르지 않았어요.') : '';
  }
  cards[5].content.append(n('p', '볼트 안에 흩어진 그림·첨부 파일 가운데 노트가 링크로 가리키는 것만 볼트 맨 위 _images(그림)·_attachments(그 밖)로 모으고, 그 파일을 가리키는 링크를 적힌 표기 그대로 고쳐요. 점(.)으로 시작하는 폴더는 건드리지 않아요(그 안의 북마크·플러그인 설정에 적힌 경로는 고치지 않아요). 미리보기는 아무것도 바꾸지 않아요.', 'of-step-hint'), scopeBox, placeBox, tidyButton, tidyProgress, tidyZone);
  // ⑤-나 원본 폴더 구조 따라 맞추기 (1단계, 2026-12-13): 원본에서 폴더 이름이 바뀌거나 문서가 다른 폴더로 옮겨졌을 때, 이미 변환해 둔 노트가 갈 자리를 찾아 보여 준다.
  // 서버(vault_follow.py)가 두 폴더와 앱의 저장 기록을 읽기만 한다. 이 단계에는 옮기기·지우기 버튼이 없다.
  const FOLLOW_REASONS = {name_ambiguous:'같은 이름의 문서가 원본 여러 곳에 있어요', copies_same_time:'원본에 같은 문서가 여러 개 있고 수정한 시각이 같아요', no_record:'앱이 저장한 기록이 없어 직접 옮긴 노트인지 알 수 없어요',
    duplicate_touched:'같은 문서의 노트가 여러 개인데 손댄 노트예요'};
  const FOLLOW_BASIS = {hash:'내용이 같음', name:'파일 이름이 같음(내용은 바뀜)'};
  const followBox = n('fieldset', undefined, 'of-vault-naming of-vault-tidy-place of-vault-follow'); followBox.id = 'of-vault-follow';
  const followButton = btn('구조 미리보기 만들기', () => followPreview()); followButton.id = 'of-vault-follow-preview';
  const followProgress = n('div', undefined, 'of-vault-progress'), followProgressText = n('small'), followProgressBar = n('progress'), followStop = btn('그만두기', () => followCancel());
  followProgress.id = 'of-vault-follow-progress'; followStop.id = 'of-vault-follow-stop'; followProgressBar.setAttribute('aria-label', '구조 미리보기 진행'); followProgress.append(followProgressText, followProgressBar, followStop); followProgress.hidden = true;
  const followState = n('p', '', 'of-step-hint'); followState.id = 'of-vault-follow-state'; followState.setAttribute('role', 'status'); followState.setAttribute('aria-live', 'polite'); followState.hidden = true;
  const followZone = n('div', undefined, 'of-vault-follow-zone'); followZone.id = 'of-vault-follow-zone';
  const followHint = n('p', '원본에서 폴더 이름을 바꾸거나 문서를 다른 폴더로 옮겼을 때, 이미 변환해 둔 노트가 어디로 가야 하는지 찾아 줘요. 지금은 찾아서 보여 주기만 해요. 아무것도 옮기거나 지우지 않아요.'); followHint.id = 'of-vault-follow-hint';
  followBox.append(n('legend', '원본 폴더 구조 따라 맞추기'), followHint, followButton, followProgress, followState, followZone);
  cards[5].content.append(followBox);
  function followSay(text, tone) { S.followNote = text ? {text, tone:tone || ''} : null; }
  function paintFollowProgress() {
    const j = S.followJob; followProgress.hidden = !j; if (!j) return;
    followProgressText.textContent = j.stopping ? '그만두는 중이에요…' : j.phase === 'hash' ? '원본 문서를 확인하는 중 · ' + (j.done || 0).toLocaleString('ko-KR') + ' / ' + (j.total || 0).toLocaleString('ko-KR') + '개'
      : j.phase === 'plan' ? '노트가 갈 자리를 찾는 중이에요…' : '두 폴더를 읽는 중이에요…';
    followProgressBar.max = Math.max(1, j.total || 0); followProgressBar.value = j.phase === 'plan' ? followProgressBar.max : j.phase === 'hash' ? j.done || 0 : 0;
    followStop.disabled = !!j.stopping;
  }
  async function followCancel() {
    const j = S.followJob; if (!j?.id || j.stopping) return;
    j.stopping = true; paintFollowProgress();
    try { await api('follow-cancel', {follow_id:j.id}); } catch (_) { /* 이미 끝났으면 그대로 둔다 */ }
  }
  async function followPreview() {
    if (!S.opened || locked()) return;
    const epoch = S.epoch; S.busy = 'follow'; S.follow = null; S.followJob = {phase:'scan', done:0, total:0}; followSay('두 폴더를 읽는 중이에요… 파일은 바꾸지 않아요.'); render();
    let job = null;
    try {
      job = await api('follow-preview', {source_root:S.source, target_root:S.target});
      while (job.state === 'running') {
        if (epoch !== S.epoch) { api('follow-cancel', {follow_id:job.id}).catch(() => {}); return; }
        S.followJob = {...job, stopping:S.followJob?.stopping}; paintFollowProgress();
        await new Promise(done => setTimeout(done, 500));
        job = await api('follow-status', {follow_id:job.id});
      }
      if (epoch !== S.epoch) return;
      if (job.state === 'ready') { S.follow = job.result; followSay(''); }
      else if (job.state === 'cancelled') followSay('구조 미리보기를 그만뒀어요. 파일은 바뀌지 않았어요.');
      else followSay(readable({code:job.error}), 'bad');
    }
    catch (error) { if (epoch === S.epoch) followSay(readable(error), 'bad'); }
    finally { if (epoch === S.epoch) S.followJob = null; if (S.busy === 'follow') S.busy = ''; render(); }
  }
  function paintFollow() {
    paintFollowProgress();
    followButton.disabled = !S.opened || locked(); followButton.textContent = S.follow ? '구조 미리보기 다시 만들기' : '구조 미리보기 만들기';
    const note = S.followNote; followState.hidden = !note; followState.textContent = note?.text || ''; if (note?.tone) followState.dataset.tone = note.tone; else delete followState.dataset.tone;
    followZone.replaceChildren(); const v = S.follow; if (!v) return;
    const c = v.counts || {}, more = (shown, total) => total > shown ? n('p', '처음 ' + shown + '개만 보여요. 전체는 ' + total + '개예요.', 'of-step-hint') : null;
    const summary = n('p', v.nothing_to_do ? '옮기거나 정리할 노트를 찾지 못했어요.' + (c.pinned ? ' 원본 폴더 이름이 바뀌었지만 직접 정해 둔 볼트 폴더 ' + c.pinned + '개는 그대로 뒀어요.' : '')
      : '미리보기 · 통째로 옮길 폴더 ' + (c.folders || 0) + '개 · 옮길 노트 ' + (c.moves || 0) + '개 · 휴지통으로 갈 중복 노트 ' + (c.trash || 0) + '개 · 확인이 필요한 노트 ' + (c.review || 0) + '개'); summary.id = 'of-vault-follow-summary';
    followZone.append(summary);
    const section = (id, title, heads, rows, total) => {
      if (!rows.length) return;
      const box = n('div', undefined, 'of-vault-excluded of-vault-follow-table'); box.id = id; box.append(n('strong', title), tidyTable(heads, rows));
      const tail = more(rows.length, total); if (tail) box.append(tail); followZone.append(box);
    };
    section('of-vault-follow-folders', '통째로 옮기거나 이름을 바꿀 볼트 폴더', ['지금 폴더', '바뀐 뒤', '안의 변환 노트'], (v.folders || []).map(f => [f.from, f.to, f.notes + '개']), c.folders || 0);
    section('of-vault-follow-moves', '옮길 노트', ['노트', '갈 곳', '근거', '원본의 지금 위치'], (v.moves || []).map(m => [m.note, m.to + (m.name_taken ? ' (그 자리에 같은 이름이 있어요. 옮길 때는 이름 뒤에 번호가 붙어요)' : '') + (m.parts > 1 ? ' · 노트 ' + m.parts + '개 묶음' : ''), FOLLOW_BASIS[m.basis] || m.basis, m.source]), c.moves || 0);
    section('of-vault-follow-trash', '휴지통으로 갈 중복 노트', ['노트', '남길 노트'], (v.trash || []).map(t => [t.note + (t.parts > 1 ? ' · 노트 ' + t.parts + '개 묶음' : ''), t.keep]), c.trash || 0);
    section('of-vault-follow-review', '확인이 필요한 노트 (자동으로 옮기지 않아요)', ['노트', '이유', '후보'], (v.review || []).map(r => [r.note, FOLLOW_REASONS[r.reason] || r.reason, (r.candidates || []).join(' · ')]), c.review || 0);
    const quiet = (id, title, rows, total) => {
      if (!total) return;
      const box = n('details', undefined, 'of-vault-more of-vault-excluded of-vault-follow-table'); box.id = id; box.append(n('summary', title + ' ' + total + '개 보기'), tidyTable(['노트'], rows.map(x => [x])));
      const tail = more(rows.length, total); if (tail) box.append(tail); followZone.append(box);
    };
    quiet('of-vault-follow-pinned', '직접 정해 둔 볼트 폴더라 그대로 두는 폴더', (v.pinned || []).map(k => k.folder + ' (원본: ' + k.source + ')'), c.pinned || 0);
    quiet('of-vault-follow-kept', '볼트에서 직접 옮겨서 그대로 두는 노트', (v.kept || []).map(k => k.note), c.kept || 0);
    quiet('of-vault-follow-gone', '원본에서 사라진 문서의 노트(지우지 않고 그대로 둬요)', v.gone || [], c.gone || 0);
    if (!v.nothing_to_do) followZone.append(n('p', '이 목록은 미리보기예요. 실제로 옮기고 되돌리는 기능은 다음 단계에서 들어와요.', 'of-step-hint'));
  }
  async function tidyPreview() {
    if (!S.opened || locked()) return;
    if (S.tidyPlace === 'outside' && !S.tidyOutside) { say(5, '첨부를 둘 밖 폴더를 먼저 골라 주세요.', 'bad'); render(); return; }
    const epoch = S.epoch; S.busy = 'tidy'; S.tidy = null; S.tidyJob = {phase:'walk', done:0, total:0}; say(5, '볼트를 읽는 중이에요… 파일은 바꾸지 않아요.'); render();
    const body = {target_root:S.target, scope:S.tidyScope, ...(S.tidyPlace === 'outside' ? {outside_root:S.tidyOutside} : {})};
    let job = null;
    try {
      job = await tools().api('notes/vault-tidy-start', body);
      while (job.state === 'running') {
        // 다른 짝을 열었거나 화면이 바뀌었으면 서버 작업도 그만두게 한다.
        if (epoch !== S.epoch) { tools().api('notes/vault-tidy-cancel', {job_id:job.job_id}).catch(() => {}); return; }
        S.tidyJob = {...job, stopping:S.tidyJob?.stopping}; paintTidyProgress();
        await new Promise(done => setTimeout(done, 500));
        job = await tools().api('notes/vault-tidy-status', {job_id:job.job_id});
      }
      if (epoch !== S.epoch) return;
      if (job.state === 'ready') { S.tidy = job.result; S.tidyResult = null; say(5, ''); }
      else if (job.state === 'cancelled') say(5, '정리 미리보기를 그만뒀어요. 파일은 바뀌지 않았어요.');
      else say(5, readable({code:job.error}), 'bad');
    }
    catch (error) { if (epoch === S.epoch) say(5, readable(error), 'bad'); }
    finally { if (epoch === S.epoch) S.tidyJob = null; if (S.busy === 'tidy') S.busy = ''; render(); }
  }
  // 5-다 적용: 볼트 전체가 아니라 미리보기에 나온 파일만 제자리에서 옮기고(rename) 그 파일을 가리키는 노트만 백업한 뒤 고친다. 확인창 한 번 → notes/vault-tidy-apply 한 번. 되돌리기는 ② 탭의 되돌리기 기록에서.
  function confirmTidy() {
    const v = S.tidy; if (!v || !v.apply_allowed || locked() || S.tidyResult) return;
    const outside = v.outside_root ? '그림 ' + (v.move_count - (v.outside_count || 0)) + '개는 볼트 안 _images로, 첨부 ' + (v.outside_count || 0) + '개는 밖 폴더(' + v.outside_root + ')로 옮기고' : '볼트 안 파일 ' + v.move_count + '개를 _images·_attachments로 옮기고';
    const w = tools(), text = outside + ' 노트 ' + v.note_count + '개의 링크 ' + v.link_count + '개를 고쳐요. ' + (v.converted_count ? '그중 ' + v.converted_count + '개는 위키 링크에서 file:/// 마크다운 링크로 표기가 바뀌어요. ' : '') + (S.tidyBackup ? '다른 파일은 건드리지 않아요. 고치기 전 노트는 백업해 두고, 되돌리기 기록에서 옮긴 파일과 고친 링크를 한 번에 원래대로 돌릴 수 있어요.' : '다른 파일은 건드리지 않아요. 노트 백업 없이 바꿔요. 되돌리기 기록에서는 되돌릴 수 없어요.') + ' 계속할까요?';
    if (!w?.openDialog) { if (window.confirm?.(text)) tidyApply(); return; }
    const body = n('div', undefined, 'of-vault-confirm'), actions = n('div', undefined, 'of-rule-links'), epoch = S.epoch, id = v.preview_id;
    const cancel = btn('취소', () => w.closeDialog()), go = btn('옮기고 링크 고치기', () => { w.closeDialog(); if (epoch === S.epoch && S.tidy?.preview_id === id) tidyApply(); }, 'of-primary');
    cancel.id = 'of-vault-tidy-cancel'; go.id = 'of-vault-tidy-go';
    body.append(n('p', text), n('p', 'Obsidian이 열려 있으면 먼저 닫아 주세요. 적용 중에 볼트가 바뀌면 아무것도 옮기지 않고 멈춰요.', 'of-step-hint'));
    actions.append(cancel, go); body.append(actions); w.openDialog('볼트 정리 적용', body);
  }
  async function tidyApply() {
    const v = S.tidy; if (!v || locked()) return;
    const epoch = S.epoch; S.busy = 'tidy-apply'; say(5, '노트를 백업하고 파일을 옮기는 중이에요… 끝날 때까지 볼트를 건드리지 마세요.'); render();
    try {
      const result = await tools().api('notes/vault-tidy-apply', {preview_id:v.preview_id, fingerprint:v.fingerprint, confirm_replace:true, create_backup:S.tidyBackup});
      if (epoch !== S.epoch) return; S.tidyResult = result; say(5, '');
      // 볼트가 바뀌었으니 ③의 볼트 저장 미리보기도 더는 맞지 않는다.
      if (ready() || S.preview) invalidatePreview('볼트를 정리해서 파일이 옮겨졌어요. 미리보기를 다시 만들어 주세요.');
    } catch (error) { if (epoch === S.epoch) { say(5, readable(error), 'bad'); if (/SOURCE_CHANGED|PREVIEW_STALE|PREVIEW_UNKNOWN|ROOT_CHANGED|ALREADY_APPLIED|OUTPUT_CHANGED|APPLY_BLOCKED/.test(String(error?.code || ''))) S.tidy = null; } }
    finally { if (S.busy === 'tidy-apply') S.busy = ''; render(); }
  }
  const tidyTable = (heads, rows) => { const table = n('table'), thead = n('thead'), tbody = n('tbody'), tr = n('tr'); for (const h of heads) tr.append(n('th', h)); thead.append(tr); for (const cells of rows) { const row = n('tr'); for (const c of cells) row.append(n('td', c)); tbody.append(row); } table.append(thead, tbody); return table; };
  function paintTidy() {
    paintTidyPlace(); paintTidyProgress();
    folderScopeRadio.checked = S.tidyScope !== 'vault'; vaultScopeRadio.checked = S.tidyScope === 'vault'; folderScopeRadio.disabled = vaultScopeRadio.disabled = !S.opened || locked();
    scopeWarn.hidden = S.tidyScope !== 'vault';
    tidyButton.disabled = !S.opened || locked(); tidyButton.textContent = S.tidy ? '정리 미리보기 다시 만들기' : '정리 미리보기 만들기';
    tidyZone.replaceChildren(); const v = S.tidy; cards[5].sum.textContent = v ? '옮길 파일 ' + v.move_count + '개' : '';
    if (!v) return;
    const summary = n('p', '옮길 파일 ' + v.move_count + '개' + (v.outside_root ? '(밖 폴더로 ' + (v.outside_count || 0) + '개)' : '') + ' · 고칠 링크 ' + v.link_count + '개(노트 ' + v.note_count + '개)' + (v.outside_root ? ' · 표기가 바뀌는 링크 ' + (v.converted_count || 0) + '개' : '') + ' · 제외 ' + v.excluded_count + '개' + (v.renamed_count ? ' · 이름이 겹쳐 (1)처럼 바꿔 옮길 파일 ' + v.renamed_count + '개' : '')); summary.id = 'of-vault-tidy-summary';
    tidyZone.append(summary, n('p', '볼트 맨 위 폴더: ' + v.vault_root + (v.new_folders?.length ? ' · 새로 만들 폴더: ' + v.new_folders.join(', ') : ''), 'of-step-hint'));
    if (v.outside_root) { const line = n('p', '밖 폴더: ' + v.outside_root + (v.outside_new_folders?.length ? ' · 그 안에 새로 만들 폴더: ' + v.outside_new_folders.join(', ') : '') + ' · 밖으로 가는 파일의 링크는 file:/// 절대 주소가 되고, 위키 링크는 마크다운 링크로 표기가 바뀌어요.', 'of-step-hint'); line.id = 'of-vault-tidy-outside-line'; tidyZone.append(line); }
    for (const code of v.apply_blockers || []) tidyZone.append(n('p', TIDY_BLOCKERS[code] || ('적용할 수 없어요 (코드: ' + code + ')'), 'of-vault-warn'));
    const moves = n('div', undefined, 'of-vault-excluded'); moves.id = 'of-vault-tidy-moves';
    if (v.moves?.length) moves.append(tidyTable(['옮길 파일', '갈 곳', '가리키는 노트', '고칠 링크'], v.moves.map(m => [m.path, (m.outside ? '밖 폴더 안 ' : '') + m.destination + (m.renamed ? ' (이름이 겹쳐 바꿈)' : ''), m.notes + '개', m.links + '개'])));
    else moves.append(n('p', '옮길 파일이 없어요.', 'of-step-hint'));
    if (v.move_count > (v.moves?.length || 0)) moves.append(n('p', '처음 ' + v.moves.length + '개만 보여요. 전체 ' + v.move_count + '개를 모두 옮겨요.', 'of-step-hint'));
    tidyZone.append(moves);
    if (v.excluded_count) { const more = n('details', undefined, 'of-vault-more of-vault-excluded'); more.id = 'of-vault-tidy-excluded'; more.append(n('summary', '제외한 파일 ' + v.excluded_count + '개와 이유 보기'), tidyTable(['파일', '이유'], (v.excluded || []).map(x => [x.path, TIDY_REASONS[x.reason] || x.reason]))); if (v.excluded_count > (v.excluded?.length || 0)) more.append(n('p', '처음 ' + v.excluded.length + '개만 보여요.', 'of-step-hint')); tidyZone.append(more); }
    for (const x of v.warnings || []) tidyZone.append(n('p', x.path + ' · ' + (TIDY_WARNINGS[x.reason] || x.reason), 'of-vault-warn'));
    const r = S.tidyResult;
    if (r) {
      const box = n('div', undefined, 'of-step-state'); box.id = 'of-vault-tidy-result'; box.dataset.tone = 'good';
      box.append(n('strong', '볼트를 정리했어요'), n('p', '옮긴 파일 ' + (r.moved_count || 0) + '개' + (r.outside_root ? '(밖 폴더로 ' + (r.outside_count || 0) + '개)' : '') + ' · 고친 노트 ' + (r.note_count || 0) + '개 · 고친 링크 ' + (r.link_count || 0) + '개' + (r.outside_root ? ' · 표기가 바뀐 링크 ' + (r.converted_count || 0) + '개' : '')));
      if (r.outside_root) box.append(n('p', '밖 폴더: ' + r.outside_root));
      box.append(n('p', r.original_backed_up === true ? '고치기 전 노트 백업: ' + (r.backup?.path || '') + ' (옮긴 파일은 복사하지 않고 그대로 옮겼어요)' : '노트 백업은 만들지 않았어요.'));
      box.append(n('p', r.original_backed_up === true ? '되돌리기: ② 개인정보 가리기 탭 아래 [되돌리기 기록 새로 확인]에서 ‘볼트 정리’ 시점을 고르면 옮긴 파일과 고친 링크가 한 번에 원래대로 돌아와요.' : '백업이 없어 되돌리기 기록에서는 되돌릴 수 없어요.', 'of-step-hint'));
      tidyZone.append(box); cards[5].sum.textContent = '정리 완료 · 옮긴 파일 ' + (r.moved_count || 0) + '개'; return;
    }
    if (!v.apply_allowed) return;
    const lab = n('label', undefined, 'of-tools-check'), backup = n('input'); backup.type = 'checkbox'; backup.id = 'of-vault-tidy-backup'; backup.checked = S.tidyBackup; backup.disabled = locked();
    backup.onchange = () => { S.tidyBackup = backup.checked; }; lab.append(backup, n('span', '고치기 전 노트를 백업해 두기 (되돌리기 기록에 남아요)'));
    const apply = btn('볼트에 적용 · 옮기고 링크 고치기', () => confirmTidy(), 'of-primary'); apply.id = 'of-vault-tidy-apply'; apply.disabled = locked();
    const actions = n('div', undefined, 'of-rule-links'); actions.append(apply);
    tidyZone.append(lab, actions, n('p', '적용하면 위 표의 파일만 제자리에서 옮기고 그 파일을 가리키는 노트만 고쳐요. 볼트의 다른 파일은 건드리지 않아요. 중간에 멈추면 옮긴 것을 그 자리에서 되돌리고, 앱이 꺼져 멈췄으면 되돌리기 기록에서 마무리·되돌리기를 고를 수 있어요.', 'of-step-hint'));
  }

  // ---- ① 폴더 고르기·열기
  async function pick(which) {
    if (locked()) return;
    const epoch = S.epoch; let changed = false; S.busy = 'pick'; render();
    try {
      const {path, scope} = await chooseFolder(which);
      if (epoch !== S.epoch || !path) return;
      if (which === 'source') choosePair(path, S.target, scope); else choosePair(S.source, path);
      changed = S.epoch !== epoch;
    } catch (error) { if (!cancelled(error)) say(1, readable(error), 'bad'); }
    finally { if (S.busy === 'pick') S.busy = ''; render(); }
    // 사용자가 방금 고른 폴더로 두 칸이 다 찼으면 읽기만 하는 두 단계(열기·미리보기)를 이어서 한다. 파일은 만들지 않는다.
    if (changed && S.source && S.target) await openAndPreview();
  }
  async function practice() {
    if (locked()) return;
    const epoch = S.epoch; let changed = false; S.busy = 'practice'; say(1, '연습 폴더를 만드는 중이에요…'); render();
    try {
      const made = await api('practice', {});
      if (epoch !== S.epoch || typeof made?.source_root !== 'string' || typeof made?.target_root !== 'string') return;
      choosePair(made.source_root, made.target_root); changed = S.epoch !== epoch;
      say(1, made.created ? '연습 폴더와 연습 문서 ' + made.created + '개를 만들었어요. 이어서 읽어요.' : '전에 만든 연습 폴더를 그대로 써요. 이어서 읽어요.');
    } catch (error) { if (epoch === S.epoch) say(1, readable(error), 'bad'); }
    finally { if (S.busy === 'practice') S.busy = ''; render(); }
    if (S.source && S.target && (changed || !S.opened)) await openAndPreview();
  }
  // ---- ① 끌어다 놓기(2026-12-03): 폴더를 원본 칸·볼트 칸 위에 놓으면 그 칸에, 칸 밖에 놓으면 빈 칸부터(원본 → 볼트) 넣는다.
  // 경로는 앱(또는 미리보기용 브라우저 drop)이 검사해 넘긴 것만 받고, 넣은 뒤는 [폴더 고르기]로 고른 것과 같은 길을 간다.
  const slotAt = point => {
    if (!point || !Number.isFinite(point.x) || !Number.isFinite(point.y)) return '';
    const el = d.elementFromPoint(point.x, point.y);
    return el && sourceRow.contains(el) ? 'source' : el && targetRow.contains(el) ? 'target' : '';
  };
  // 놓을 칸: 바로 그 자리의 칸 → 끄는 동안 마지막으로 올라가 있던 칸(놓는 순간 카드가 접혀도 맞게) → 빈 칸부터. 둘 다 차 있고 칸 밖이면 ''.
  function dropWhere(point) {
    if (point === 'source' || point === 'target') return point;
    const seen = S.dropOver && Date.now() - S.dropOver.at < 5000 ? S.dropOver.slot : ''; S.dropOver = null;
    return slotAt(point) || seen || (!S.source ? 'source' : !S.target ? 'target' : 'none');
  }
  function dropHover(active, point) {
    const on = !!active && !locked(), slot = on ? slotAt(point) : '', was = !!S.dragging;
    if (on && point) S.dropOver = {slot, at:Date.now()};
    S.dragging = on;
    for (const [which, box] of [['source', sourceRow], ['target', targetRow]]) { box.dataset.dropActive = String(on); box.dataset.dropOver = String(on && slot === which); }
    if (was !== on) paintCards();   // 끄는 동안에는 접혀 있던 ①의 두 칸을 펼쳐 보인다
  }
  function dropFolder(path, point) {
    if (locked() || typeof path !== 'string' || !path.startsWith('/')) return false;
    const which = dropWhere(point);
    if (which !== 'source' && which !== 'target') { say(1, '두 칸이 모두 차 있어요. 바꿀 칸(원본 폴더 또는 볼트 폴더) 위에 놓아 주세요.', 'warn'); S.fixing = 1; render(); return true; }
    const epoch = S.epoch;
    say(1, '‘' + folderName(path) + '’ 폴더를 확인하는 중이에요…'); render();
    (async () => {
      try { await tools().api('folders/validate', {path}); }
      catch (error) { if (epoch === S.epoch) { say(1, tools()?.readable?.(error) || readable(error), 'bad'); render(); } return; }
      if (epoch !== S.epoch || locked()) { say(1, '그사이 화면이 바뀌어서 끌어다 놓은 폴더는 넣지 않았어요. 다시 끌어다 놓아 주세요.', 'warn'); render(); return; }
      if (which === 'source') choosePair(path, S.target, null); else choosePair(S.source, path);   // 끌어다 놓은 원본은 폴더 전체
      const changed = S.epoch !== epoch;
      // 한 칸만 찼을 때는 어느 칸에 들어갔는지 알린다(칸 밖에 놓으면 빈 칸부터 채운다). 두 칸이 차면 바로 읽기가 이어진다.
      if (!changed) say(1, '이미 그 칸에 들어 있는 폴더예요.');
      if (changed && !(S.source && S.target)) say(1, '‘' + folderName(path) + '’ 폴더를 ' + (which === 'source' ? '원본 폴더' : '볼트 폴더') + ' 칸에 넣었어요. 나머지 한 칸도 고르거나 끌어다 놓아 주세요.');
      render();
      if (changed && S.source && S.target) await openAndPreview();
    })();
    return true;
  }
  // 두 폴더가 바뀌면 열린 설정·미리보기·작업 상태를 모두 비운다(같은 짝이면 그대로).
  // scope: 원본 폴더 아래에서 고른 폴더·파일(없으면 폴더 전체). 주지 않으면 원본이 그대로일 때만 지금 범위를 남긴다.
  function choosePair(source, target, scope) {
    const next = scope !== undefined ? (scope?.length ? [...scope] : null) : (source === S.source ? S.scope : null);
    if (S.source === source && S.target === target && JSON.stringify(next) === JSON.stringify(S.scope || null)) return;
    S.source = source; S.target = target; S.scope = next; S.epoch++; S.opened = null; S.choices = {}; S.exts = null; S.naming = 'same'; S.sameName = true; S.job = null; S.fixing = 0; S.peek = 0; S.resumeAfterSave = null; S.resumePick = null; S.keepPicks = null; S.resumeFrom = null; S.resumeNote = ''; S.rulesChanged = false; resetAuto();
    S.tidy = null; S.tidyResult = null; S.follow = null; S.followNote = null; invalidatePreview(''); say(1, ''); say(2, ''); say(3, ''); say(4, ''); say(5, '');
  }
  // keepDraft: 저장이 STALE로 거절돼 다시 불러올 때만 사용자가 고른 폴더 연결을 남긴다.
  async function openPair(keepDraft) {
    if ((locked() && S.busy !== 'save') || !S.source || !S.target) return;
    const epoch = S.epoch, roots = {source_root:S.source, target_root:S.target, ...scopeBody()}, request = keepDraft ? '' : newRequestId(); S.busy = 'open'; S.openId = request; S.openStopping = false; /* 설정 저장 뒤 다시 읽기(keepDraft)는 멈춤 버튼 없이 끝까지 읽는다 */ if (!keepDraft) say(1, '폴더를 읽는 중이에요…'); render();
    try {
      const value = await api('open', request ? {...roots, request_id:request} : roots);
      if (epoch !== S.epoch) return;
      // [그만두기]를 눌렀는데 그사이 읽기가 끝났어도 그만둔 것으로 친다: 읽은 것을 쓰지 않으니 어느 호출처도 미리보기·저장으로 넘어가지 않는다.
      if (S.openStopping) { S.opened = null; say(1, '폴더 읽기를 그만뒀어요. 파일은 바뀌지 않았어요.'); return; }
      if (value.failure_limits) S.limits = value.failure_limits;
      S.opened = value; S.shown = value.source_display ? {[roots.source_root + '\u0000' + roots.target_root]:value.source_display} : {}; if (!keepDraft) S.choices = {};
      const allowed = new Set(value.supported_extensions || []);
      const exts = keepDraft && S.exts ? [...S.exts] : Array.isArray(value.settings?.extensions) ? value.settings.extensions : value.default_extensions || [];
      S.exts = new Set(exts.filter(e => allowed.has(e)));
      if (!keepDraft || !S.naming) S.naming = NAMING.some(([v]) => v === value.settings?.naming) ? value.settings.naming : 'same';
      if (!keepDraft || typeof S.sameName !== 'boolean') S.sameName = value.settings?.skip_same_name !== false;
      if (!keepDraft) { S.maskBody = value.settings?.mask_body !== false; S.maskText = ''; maskInput.value = ''; say(1, ''); }
      void recordRecentPair(roots.source_root, roots.target_root);
    } catch (error) {
      if (epoch === S.epoch && String(error?.code || '') === 'VAULT_SYNC_OPEN_CANCELLED') { S.opened = null; say(1, '폴더 읽기를 그만뒀어요. 파일은 바뀌지 않았어요.'); }
      else if (epoch === S.epoch) { S.opened = null; say(1, readable(error), 'bad'); }
      // 폴더가 없어서 못 열었으면 세트·최근 짝의 '폴더 없음' 표시를 서버 기준으로 다시 읽는다.
      if (/^VAULT_SYNC_(SOURCE|TARGET)_INVALID$/.test(String(error?.code || ''))) void loadPairs();
    } finally { if (S.openId === request) { S.openId = ''; S.openStopping = false; } if (S.busy === 'open') S.busy = ''; render(); }
  }
  // 폴더를 읽는 동안의 [그만두기](2026-12-04): 서버의 읽기를 멈추고, 그사이 읽기가 끝났더라도 미리보기는 이어 만들지 않는다.
  async function openCancel() {
    const request = S.openId; if (S.busy !== 'open' || !request || S.openStopping) return;
    S.openStopping = true; say(1, '그만두는 중이에요…'); render();
    try { await api('open-cancel', {request_id:request}); } catch (_) { /* 이미 끝났으면 그대로 둔다 */ }
  }
  // [이 폴더로 미리보기]·폴더를 직접 고른 뒤·자주 쓰는 연결을 누른 뒤: 열기에 성공하면 ③ 미리보기 만들기를 이어서 부른다. ②에 확인 필요 폴더가 있어도 미리보기는 만들어지고, 그 안내는 ③에 그대로 나온다.
  async function openAndPreview() {
    if (locked() || !S.source || !S.target) return;
    const epoch = S.epoch; await openPair(false);
    if (epoch !== S.epoch || !S.opened) return;
    await makePreview();
  }

  // ---- ① 자주 쓰는 짝(세트)·최근 짝: 서버의 workspace-tools 목록. 못 읽거나 못 적어도 폴더 고르기·열기는 그대로 쓸 수 있다.
  async function loadPairs() {
    const w = tools(); if (!w?.api) return;
    try { S.pairs = cleanPairs(await w.api('vault/pairs', {})); } catch (_) { /* 목록 없이도 탭은 그대로 */ }
    render();
  }
  // 열기에 성공한 짝을 최근 짝으로 적는다(최대 5개, 최신순, 겹침 없음). 세트로 저장된 짝은 화면의 최근 줄에서 빠진다.
  async function recordRecentPair(source, target) {
    const w = tools(); if (!w?.api) return;
    try { S.pairs = cleanPairs(await w.api('vault/recent-pairs-add', {source, target})); render(); } catch (_) { /* 기록 실패는 열기를 막지 않는다 */ }
  }
  async function usePair(pair, label) {
    if (locked()) return;
    if (pair.missing) { say(1, '‘' + label + '’의 폴더를 찾을 수 없어요. 폴더가 옮겨졌거나 지워졌을 수 있어요. 목록에는 그대로 남겨 두었으니 [빼기]로 지우거나 폴더를 되돌려 주세요.', 'warn'); render(); return; }
    choosePair(pair.source, pair.target, null); await openAndPreview();   // 저장한 연결·최근 연결은 폴더 전체
  }
  async function pairsCall(action, payload, done) {
    const w = tools(); if (!w?.api || locked()) return;
    S.busy = 'pairs'; render();
    try { S.pairs = cleanPairs(await w.api(action, payload)); say(1, done, 'good'); }
    catch (error) { say(1, readable(error), 'bad'); if (error?.code === 'WORKSPACE_PAIR_SET_UNKNOWN') { S.busy = ''; await loadPairs(); } }
    finally { if (S.busy === 'pairs') S.busy = ''; render(); }
  }
  // 세트 이름 입력창(저장·이름 바꾸기 공용). 공통 대화창이 없으면 window.prompt.
  function nameDialog(title, initial, onSave) {
    const w = tools();
    if (!w?.openDialog) { const v = window.prompt?.(title, initial); if (typeof v === 'string' && v.trim()) onSave(v.trim()); return; }
    const body = n('div', undefined, 'of-vault-confirm'), field = n('label', undefined, 'field'), input = n('input'), actions = n('div', undefined, 'of-rule-links');
    input.type = 'text'; input.id = 'of-vault-pair-name'; input.value = initial; input.maxLength = 60; input.setAttribute('aria-label', '연결 이름');
    field.append(n('span', '연결 이름', 'of-label'), input);
    const cancel = btn('취소', () => w.closeDialog()), go = btn('저장', () => { const v = String(input.value || '').trim(); if (!v) { input.focus?.(); return; } w.closeDialog(); onSave(v); }, 'of-primary');
    cancel.id = 'of-vault-pair-cancel'; go.id = 'of-vault-pair-go';
    actions.append(cancel, go);
    body.append(field, n('p', '이름은 한 줄로 60자까지예요. 허용 형식·노트 이름 규칙·가릴 이름은 이 이름이 아니라 두 폴더에 묶여 저장돼 있어서, 저장한 연결로 열어도 그대로 따라와요.', 'of-step-hint'), actions);
    w.openDialog(title, body); input.focus?.();
  }
  function saveSetDialog() { if (!S.source || !S.target || locked()) return; nameDialog('이 연결 저장', pairLabel(S.source, S.target), name => pairsCall('vault/pair-sets-save', {name, source:S.source, target:S.target}, '‘' + name + '’(으)로 저장했어요. 다음부터는 이름만 누르면 미리보기까지 열려요.')); }
  function renameSetDialog(set) { if (locked()) return; nameDialog('연결 이름 바꾸기', set.name, name => pairsCall('vault/pair-sets-rename', {id:set.id, name}, '연결 이름을 ‘' + name + '’(으)로 바꿨어요.')); }
  function removeSet(set) { if (locked()) return; return pairsCall('vault/pair-sets-remove', {id:set.id}, '‘' + set.name + '’ 연결을 뺐어요. 폴더와 그 설정은 그대로예요.'); }

  // ---- ② 설정 저장 (폴더 연결·허용 형식·문서 짝 모두 같은 save)
  function folderChoice(f) { return Object.hasOwn(S.choices, f.source) ? S.choices[f.source] : f.vault; }
  function folderPayload() {
    const o = S.opened, folders = {...(o.settings?.folders || {})};
    for (const f of o.folders || []) {
      if (!f.source) continue;
      const value = folderChoice(f);
      if (f.status === 'review' || value !== f.vault) folders[f.source] = value;
    }
    return folders;
  }
  const savedMask = () => ({names:Array.isArray(S.opened?.settings?.mask_names) ? S.opened.settings.mask_names : [], body:S.opened?.settings?.mask_body !== false});
  // 변환하면서 가리기: 저장된 세트 id('' = 끄기)와 오탐 가능 종류 허용 여부. 서버 settings에서만 읽는다.
  const savedRules = () => ({id:typeof S.opened?.settings?.mask_rule_set === 'string' ? S.opened.settings.mask_rule_set : '', risky:S.opened?.settings?.mask_rule_risky === true});
  // options: pairs(문서 짝 덧붙이기), mask({names, body}로 바꾸기), rules({id, risky}로 바꾸기), note(알림 칸 번호), done(저장 뒤 문장)
  async function saveSettings(options = {}) {
    const o = S.opened; if (!o || locked()) return;
    const {pairs, mask} = options, rules = options.rules || savedRules();
    const folders = folderPayload(), bad = Object.entries(folders).find(([, v]) => !relativeOk(v));
    const k = options.note || (pairs ? 3 : 2);
    if (bad) { say(2, '‘' + bad[0] + '’ 폴더의 볼트 폴더 이름을 확인해 주세요. ' + MESSAGES.VAULT_SYNC_PATH_INVALID, 'bad'); render(); return; }
    const extensions = (o.supported_extensions || []).filter(e => S.exts?.has(e));
    if (!extensions.length) { say(2, '변환할 파일 형식을 하나 이상 골라 주세요.', 'bad'); render(); return; }
    const m = mask || savedMask();
    const settings = {folders, pairs:{...(o.settings?.pairs || {}), ...(pairs || {})}, extensions, mask_names:[...m.names], mask_body:m.body,
      naming:NAMING.some(([v]) => v === S.naming) ? S.naming : 'same', mask_rule_set:rules.id, mask_rule_risky:rules.risky, skip_same_name:S.sameName !== false};
    const epoch = S.epoch; S.busy = 'save'; say(k, '저장하는 중이에요…'); render();
    try {
      await api('save', {source_root:S.source, target_root:S.target, expected_version:o.settings_version, settings});
      if (epoch !== S.epoch) return;
      // 저장한 설정과 이 미리보기는 더는 맞지 않는다: 화면의 결과를 무효로 하고 최신 설정을 다시 읽는다.
      const before = options.repreview ? pickSnapshot() : null;
      S.epoch++;
      invalidatePreview(options.done || (pairs ? '고른 연결을 저장했어요. 미리보기를 다시 만들어 주세요.' : '설정을 저장해서 이전 미리보기는 맞지 않아요. 미리보기를 다시 만들어 주세요.'));
      say(k, options.done || (pairs ? '고른 연결을 저장했어요. 미리보기를 다시 만들어 주세요.' : '폴더 연결·파일 형식·노트 이름 규칙을 저장했어요.'), 'good');
      S.busy = ''; await openPair(false);
      // ②의 폴더 연결 저장(직접·제안대로): 다음 할 일은 미리보기뿐이라 이어서 다시 만든다. 이어하기가 기다리던 저장이면 아래 분기가 맡는다.
      if (options.repreview && !S.resumeAfterSave && epoch + 1 === S.epoch && S.opened && !locked()) {
        await makePreview();
        if (S.preview && epoch + 1 === S.epoch) { S.keepPicks = before; if (S.preview.state !== 'running') { S.picks.new.clear(); S.picks.changed.clear(); settlePreview(); } }
      }
      if (S.resumeAfterSave && S.opened && !locked()) {
        const pick = S.resumeAfterSave; S.resumeAfterSave = null;
        await makePreview();
        if (S.preview) { S.resumePick = pick; S.resumeNote = '폴더 연결을 저장해서 미리보기를 다시 만들었어요.'; }
        if (S.preview && S.preview.state !== 'running') settlePreview();
      }
    } catch (error) {
      if (epoch !== S.epoch) return;
      say(k, readable(error), 'bad');
      if (error?.code === 'VAULT_SYNC_SETTINGS_STALE') { S.epoch++; invalidatePreview(MESSAGES.VAULT_SYNC_SETTINGS_STALE); S.busy = ''; await openPair(true); }
    } finally { if (S.busy === 'save') S.busy = ''; render(); }
  }

  // 지금 미리보기에서 고를 수 있던 문서와 그 체크를 적어 둔다(다시 만든 미리보기에 옮겨 적기 위해).
  function pickSnapshot() {
    const r = ready(); if (!r) return null;
    const blocked = new Set(r.folders_need_review || []), seen = new Map();
    for (const item of r.items || []) if (Object.hasOwn(S.picks, item.status) && !blocked.has(dirOf(item.rel)) && !(item.status === 'new' && item.duplicate_of)) seen.set(item.rel, item.status);
    return {new:new Set(S.picks.new), changed:new Set(S.picks.changed), seen};
  }
  // ---- ③ 미리보기
  async function makePreview() {
    if (!S.opened || locked()) return;
    invalidatePreview(''); S.job = null; S.fixing = 0; say(4, '');
    const epoch = S.epoch; S.busy = 'preview'; say(3, ''); render();
    try {
      let value = null;
      // 방금 버린 미리보기가 서버에서 멈추는 데 잠깐 걸릴 수 있다: 그때만 몇 번 다시 청한다.
      for (let tries = 0; ; tries++) {
        try { value = await api('preview', {source_root:S.source, target_root:S.target, ...scopeBody()}); break; }
        catch (error) {
          if (error?.code !== 'VAULT_SYNC_PREVIEW_ACTIVE' || tries >= 10 || !(Date.now() - (S.cancelSent || 0) < 15000)) throw error;
          await new Promise(done => setTimeout(done, 500));
          if (epoch !== S.epoch) return;
        }
      }
      if (epoch !== S.epoch) return;
      S.preview = value; pollPreview(epoch, ++S.poll);
    } catch (error) { if (epoch === S.epoch) { S.busy = ''; say(3, readable(error), 'bad'); } }
    finally { render(); }
  }
  // [그만두기]: 서버가 다음 문서로 넘어갈 때 멈춘다. 멈춘 것은 상태 확인(preview-status)이 'cancelled'로 알려 준다.
  async function previewCancel() {
    const p = S.preview; if (S.busy !== 'preview' || p?.state !== 'running' || !p.id || S.previewStopping) return;
    S.previewStopping = true; render();
    try { await api('preview-cancel', {preview_id:p.id}); } catch (_) { /* 이미 끝났으면 그대로 둔다 */ }
  }
  function pollPreview(epoch, poll) {
    const id = S.preview?.id;
    if (S.preview?.state !== 'running') { settlePreview(); return; }
    S.timer = setTimeout(async () => {
      if (epoch !== S.epoch || poll !== S.poll) return;
      try {
        const value = await api('preview-status', {preview_id:id});
        if (epoch !== S.epoch || poll !== S.poll) return;
        S.preview = value; render(); pollPreview(epoch, poll);
      } catch (error) {
        if (epoch !== S.epoch || poll !== S.poll) return;
        // 상태를 못 읽어 따라가기를 그만둘 때: 서버에 홀로 남은 미리보기가 다음 미리보기를 막지 않게 그만두라고 알린다.
        S.cancelSent = Date.now(); api('preview-cancel', {preview_id:id}).catch(() => {});
        S.busy = ''; S.preview = null; S.previewStopping = false; S.keepPicks = null; say(3, readable(error), 'bad'); render();
      }
    }, 1000);
  }
  function settlePreview() {
    if (S.busy === 'preview') S.busy = '';
    // [그만두기]를 누른 뒤에는 그사이 미리보기가 다 만들어졌어도 그만둔 것으로 친다: 그만두라고 한 미리보기로는 아무것도 시작하지 않는다.
    const asked = !!S.previewStopping; S.previewStopping = false;
    if (asked && S.preview?.state === 'ready') S.preview = {...S.preview, state:'cancelled', result:null};
    const r = ready(), keep = S.keepPicks, from = S.resumeFrom; S.keepPicks = null; S.resumeFrom = null;
    if (S.preview?.state === 'failed' || S.preview?.state === 'cancelled') {
      const gaveUp = S.preview.state === 'cancelled', resuming = !S.autoStart && !!S.resumePick?.popup;
      const why = gaveUp ? '미리보기를 그만뒀어요. 파일은 바뀌지 않았어요. ' + (resuming ? '이어서 하려면 [이어하기]를 다시 눌러 주세요.' : '다시 하려면 [미리보기 만들기]를 눌러 주세요.') : readable({code:S.preview.error});
      say(3, why, gaveUp ? '' : 'bad'); S.preview = null;
      if (S.autoStart) { S.resumePick = null; autoFallback(gaveUp ? '미리보기를 그만둬서' : '미리보기를 만들지 못해서'); }
      else if (resuming) {
        // 직접 누른 [이어하기] 중이었으면 멈춘 저장을 다시 보여 [이어하기]를 또 누를 수 있게 한다. 닫아 둔 창은 다시 띄우지 않는다.
        const quiet = S.resumeBox ? S.resumeBox.quiet || tools()?.dialogShows?.(S.resumeBox.el) === false : gaveUp;
        S.resumePick = null; if (from && !S.job) S.job = from; say(4, '');
        if (quiet) { S.resumeBox = null; say(4, why, gaveUp ? 'warn' : 'bad'); } else openResumeBox({phase:'failed', text:why});
      }
      else S.resumePick = null; }
    else if (r) {
      const blocked = new Set(r.folders_need_review || []);
      for (const item of r.items || []) {
        if (blocked.has(dirOf(item.rel))) continue;
        if (item.last_failure && failureAdvice(item) !== 'retry') continue; // 지난번 변환 실패: 일시적 원인만 [다시 시도]로 미리 넣는다.
        if (item.status === 'new' && !item.duplicate_of) S.picks.new.add(item.rel);
        if (item.status === 'changed') S.picks.changed.add(item.rel);
      }
      // 폴더 연결을 저장해 미리보기를 다시 만든 경우: 전에도 고를 수 있었고 상태가 같은 문서는 사용자가 해 둔 체크 그대로 둔다. 새로 고를 수 있게 된 문서는 위 기본값.
      if (keep) for (const item of r.items || []) {
        if (!Object.hasOwn(S.picks, item.status) || keep.seen.get(item.rel) !== item.status || blocked.has(dirOf(item.rel)) || (item.status === 'new' && item.duplicate_of)) continue;
        S.picks[item.status][keep[item.status].has(item.rel) ? 'add' : 'delete'](item.rel);
      }
      S.view = ['new', 'changed', 'review', 'exists', 'excluded'].find(v => (r.counts?.[v] || 0) > 0) || 'new';
      S.maskSuggestPick = new Set(suggested(r));
      say(3, '');
      const resume = S.resumePick; S.resumePick = null;
      // 미리보기가 곧바로 끝나면 이 함수가 남은 문서 선택(resumePick)보다 먼저 한 번 불린다: 그때는 자동 시작 표시를 쓰지 않고 남겨 둔다.
      const auto = !!resume && S.autoStart; if (resume) S.autoStart = false;
      if (resume) {
        // [이어하기]: 지난번에 골랐지만 아직 저장하지 못한 문서 중 지금도 새 문서·바뀐 문서인 것만 다시 고른다.
        S.picks.new = new Set([...S.picks.new].filter(rel => resume.selected.has(rel)));
        S.picks.changed = new Set([...S.picks.changed].filter(rel => resume.new_versions.has(rel)));
        const c = chosen(), note = S.resumeNote; S.resumeNote = '';
        // 자동 이어가기: 지난번에 사용자가 확인한 선택의 남은 부분만 고른 것이므로 확인창 없이 시작한다.
        if (auto) for (const item of r.items || []) if (S.auto.retry.has(item.rel) && item.status === 'new' && item.last_failure && !blocked.has(dirOf(item.rel))) S.picks.new.add(item.rel);
        if (auto) { const a = chosen(); if (a.selected.length + a.new_versions.length) { S.view = a.selected.length ? 'new' : 'changed'; render(); void start(true); return; } }
        if (auto) S.autoFrom = null;  // 폴더 연결 확인이 남았거나 고를 문서가 없음: 아래 기존 안내대로 사람이 이어 간다.
        // 폴더 연결 확인이 남아 고르지 못한 문서: ②에서 짝을 저장하는 순간 미리보기를 다시 만들어 그 문서를 다시 고른다.
        const waiting = [...resume.selected, ...resume.new_versions].filter(rel => blocked.has(dirOf(rel)));
        // [이어하기] 팝업(2026-11-11): 남은 문서 수·다시 해 볼 실패 문서·저장 버튼을 한곳에서 보인다. 준비 중에 닫았으면 띄우지 않는다.
        if (resume.popup && !auto) {
          const quiet = S.resumeBox ? S.resumeBox.quiet || tools()?.dialogShows?.(S.resumeBox.el) === false : false;
          S.view = c.selected.length ? 'new' : 'changed';
          const again = (r.items || []).filter(i => i.status === 'new' && !i.duplicate_of && i.last_failure && failureAdvice(i) === 'retry' && !blocked.has(dirOf(i.rel)) && !S.picks.new.has(i.rel)).map(i => i.rel);
          const lasting = (r.items || []).filter(i => i.last_failure && failureAdvice(i) !== 'retry').length;
          if (waiting.length && !c.selected.length && !c.new_versions.length) S.resumeAfterSave = resume;
          if (quiet) { S.resumeBox = null; say(4, c.selected.length + c.new_versions.length ? '남은 문서 ' + (c.selected.length + c.new_versions.length) + '개를 골라 두었어요. 3단계 미리보기 아래의 저장 버튼을 누르면 이어서 저장해요.' : '', 'warn'); render(); return; }
          if (!c.selected.length && !c.new_versions.length && !waiting.length && !again.length) S.last = null;
          say(4, ''); render(); openResumeBox({phase:'ready', left:c.selected.length + c.new_versions.length, waiting:waiting.length, again, lasting, note}); return;
        }
        if (c.selected.length + c.new_versions.length) { if (note) say(4, note, 'warn'); S.view = c.selected.length ? 'new' : 'changed'; render(); confirmStart(); return; }
        if (waiting.length) { S.resumeAfterSave = resume; say(4, '이어서 저장할 문서 ' + waiting.length + '개는 폴더 연결을 먼저 확인해야 해요. 2단계 폴더 연결 확인에서 폴더 연결을 저장하면 미리보기를 다시 만들어 남은 문서를 다시 골라 드려요.', 'warn'); render(); return; }
        S.last = null;
        say(4, '이어서 저장할 문서가 없어요. 지난번에 고른 문서는 이미 볼트에 있거나, 변환에 실패해서 3단계 미리보기 목록에서 [다시 시도]를 골라야 해요.', 'good');
      }
    }
    render();
  }
  async function saveReviewPairs() {
    const r = ready(); if (!r || locked()) return;
    const pairs = {};
    for (const item of r.items || []) {
      if (item.status !== 'review' || !Object.hasOwn(S.reviewPick, item.rel)) continue;
      const note = S.reviewPick[item.rel];
      pairs[item.rel] = note ? {note, sha256:item.sha256} : {note:null};
    }
    if (!Object.keys(pairs).length) { say(3, '저장할 연결을 먼저 골라 주세요.', 'warn'); render(); return; }
    await saveSettings({pairs});
  }
  // ② 확인 필요 폴더를 서버 제안(첫 후보)대로 한 번에 저장한다. 사용자가 이미 바꾼 줄은 그 값을 그대로 둔다.
  async function acceptSuggested() {
    const o = S.opened; if (!o || locked()) return;
    const review = (o.folders || []).filter(f => f.source && f.status === 'review');
    if (!review.length) return;
    for (const f of review) if (!Object.hasOwn(S.choices, f.source)) S.choices[f.source] = f.vault || f.candidates?.[0] || '';
    await saveSettings({repreview:true, done:'제안대로 폴더 연결 ' + review.length + '개를 저장했어요. 미리보기를 다시 만들어요.'});
  }
  // ③ 지난번 변환에 실패한 문서를 다음부터 건너뛴다: pairs[rel] = {skip, sha256}
  async function skipItem(item) {
    if (!ready() || locked()) return;
    await saveSettings({pairs:{[item.rel]:{skip:true, sha256:item.sha256}}, note:3, done:'‘' + shownRel(item) + '’ 문서를 건너뛰기로 표시했어요. 원본이 바뀌면 다시 새 문서로 나옵니다. 미리보기를 다시 만들어 주세요.'});
  }
  // ③ 지난번 실패 묶음 [모두 건너뛰기로 표시]: 확인 문장 한 번 → pairs[rel]={skip,sha256}를 모아 saveSettings 한 번.
  function confirmSkipAll(failed) {
    if (!ready() || locked() || !failed.length) return;
    const pairs = Object.fromEntries(failed.map(i => [i.rel, {skip:true, sha256:i.sha256}]));
    const text = '지난번 실패 ' + failed.length + '개를 모두 건너뛰기로 표시해요. 원본이 바뀌면 다시 새 문서로 나와요. 계속할까요?';
    const go = () => saveSettings({pairs, note:3, done:'지난번 실패 ' + failed.length + '개를 건너뛰기로 표시했어요. 원본이 바뀌면 다시 새 문서로 나옵니다. 미리보기를 다시 만들어 주세요.'});
    const w = tools();
    if (!w?.openDialog) { if (window.confirm?.(text)) go(); return; }
    const body = n('div', undefined, 'of-vault-confirm'), actions = n('div', undefined, 'of-rule-links'), epoch = S.epoch;
    const cancel = btn('취소', () => w.closeDialog()), ok = btn(failed.length + '개 건너뛰기로 표시', () => { w.closeDialog(); if (epoch === S.epoch) go(); }, 'of-primary');
    cancel.id = 'of-vault-skip-all-cancel'; ok.id = 'of-vault-skip-all-go';
    actions.append(cancel, ok); body.append(n('p', text), actions); w.openDialog('모두 건너뛰기로 표시', body);
  }
  // ② 가릴 이름: 한글 2~5자, 겹치지 않게, 200개까지(서버와 같은 기준)
  const suggested = r => { const have = new Set(savedMask().names); return (Array.isArray(r?.suggested_mask_names) ? r.suggested_mask_names : []).filter(v => typeof v === 'string' && !have.has(v)); };
  function maskNames(extra) {
    const names = [...savedMask().names];
    for (const raw of extra) { const v = String(raw).trim(); if (v && !names.includes(v)) names.push(v); }
    return names;
  }
  async function saveMask(names, body) {
    if (names.some(v => !MASK_NAME.test(v)) || names.length > MASK_LIMIT || new Set(names).size !== names.length) { say(2, MESSAGES.VAULT_SYNC_MASK_NAMES_INVALID, 'bad'); render(); return; }
    await saveSettings({mask:{names, body}, done:'가릴 이름을 저장했어요. 이전 미리보기는 맞지 않아요. 미리보기를 다시 만들어 주세요.'});
  }
  function saveMaskTyped() { if (!S.opened || locked()) return; return saveMask(maskNames(S.maskText.split(/[,，、\s]+/)), S.maskBody); }
  function addSuggested() {
    const r = ready(); if (!r || locked()) return;
    const pick = suggested(r).filter(v => S.maskSuggestPick.has(v));
    if (!pick.length) { say(2, '목록에 넣을 이름을 하나 이상 골라 주세요.', 'warn'); render(); return; }
    return saveMask(maskNames(pick), savedMask().body);
  }
  function removeMask(name) { if (!S.opened || locked()) return; return saveMask(savedMask().names.filter(v => v !== name), savedMask().body); }
  // ② 변환하면서 가리기: 세트를 고르거나 끄면(id '') 바로 저장한다. 세트를 바꾸면 오탐 가능 종류 허용은 꺼진 상태로 돌아간다.
  const ruleSets = () => Array.isArray(S.opened?.mask_rule_sets) ? S.opened.mask_rule_sets.filter(s => s && typeof s.id === 'string' && typeof s.name === 'string') : [];
  const riskyKinds = s => (s?.kinds || []).filter(k => (S.opened?.risky_mask_kinds || []).includes(k));
  const kindLabel = k => (S.opened?.mask_kind_labels || {})[k] || k;
  // 종류는 ② 화면과 같은 차례(서버 라벨 사전의 차례)로 보여 준다; 모르는 종류는 뒤에.
  const kindOrder = kinds => { const order = Object.keys(S.opened?.mask_kind_labels || {}); return [...kinds].sort((a, b) => (order.indexOf(a) + 1 || 99) - (order.indexOf(b) + 1 || 99)); };
  async function saveRules(id, risky) {
    if (!S.opened || locked()) return;
    const set = ruleSets().find(s => s.id === id);
    if (id && !set) { say(2, MESSAGES.VAULT_SYNC_MASK_RULES_MISSING, 'bad'); render(); return; }
    const done = !id ? '변환하면서 가리기를 껐어요. 이전 미리보기는 맞지 않아요. 미리보기를 다시 만들어 주세요.'
      : '‘' + set.name + '’ 세트를 변환하면서 적용하도록 저장했어요' + (risky ? '(오탐 가능 종류 포함)' : '') + '. 이전 미리보기는 맞지 않아요. 미리보기를 다시 만들어 주세요.';
    const before = savedRules().id;
    await saveSettings({rules:{id, risky:!!risky && !!set && riskyKinds(set).length > 0}, done});
    // 이 화면에서 세트를 바꿔 저장했을 때만 ‘바꿨어요’ 문장을 보인다(같은 세트의 체크만 바꾼 경우는 아니다).
    // 저장하면 다음 단계로 넘어가며 이 카드가 접히므로, 방금 바꾼 세트와 그 아래 안내가 보이도록 펼쳐 둔다([접기]나 다음 단계 동작이 접는다).
    if (savedRules().id === id && id !== before) { S.rulesChanged = !!id; if (!locked()) S.fixing = 2; render(); }
  }

  // ---- ④ 저장 실행
  function chosen() {
    const r = ready(); if (!r) return {selected:[], new_versions:[], retry:[]};
    const blocked = new Set(r.folders_need_review || []), status = new Map((r.items || []).map(i => [i.rel, i.status]));
    const keep = (set, want) => [...set].filter(rel => status.get(rel) === want && !blocked.has(dirOf(rel)));
    const selected = keep(S.picks.new, 'new'), new_versions = keep(S.picks.changed, 'changed'), failed = new Set((r.items || []).filter(i => i.last_failure).map(i => i.rel));
    return {selected, new_versions, retry:[...selected, ...new_versions].filter(rel => failed.has(rel))};
  }
  function confirmStart() {
    const c = chosen(), total = c.selected.length + c.new_versions.length;
    if (!ready() || locked() || !total) return;
    const w = tools(), text = '원본과 기존 노트는 바꾸지 않고 새 파일만 만듭니다. 계속할까요?';
    if (!w?.openDialog) { if (window.confirm?.(text)) start(); return; }
    const body = n('div', undefined, 'of-vault-confirm'), actions = n('div', undefined, 'of-rule-links');
    const epoch = S.epoch, previewId = S.preview.id, pair = S.source + '\u0000' + S.target;
    // 확인창이 떠 있는 사이 두 폴더가 바뀌었으면(이제는 바꾸자마자 새 미리보기가 만들어진다) 옛 폴더에서 고른 문서를 새 폴더로 옮겨 가지 않는다: 알리기만 한다.
    const late = () => { if (pair !== S.source + '\u0000' + S.target) { say(4, '그사이 폴더가 바뀌어서 이 확인은 쓸 수 없어요. 지금 폴더의 미리보기를 확인한 뒤 저장해 주세요.', 'warn'); render(); } else void redoPreview(c, '그사이 화면이 바뀌어서 이 확인은 쓸 수 없어요.'); };
    const cancel = btn('취소', () => w.closeDialog()), go = btn(total + '개 저장하기', () => { w.closeDialog(); if (epoch === S.epoch && S.preview?.id === previewId) start(); else late(); }, 'of-primary');
    cancel.id = 'of-vault-confirm-cancel'; go.id = 'of-vault-confirm-go';
    body.append(n('p', text), n('p', '새 문서 ' + c.selected.length + '개 · 새 판 ' + c.new_versions.length + '개' + (c.retry.length ? ' · 그중 다시 시도 ' + c.retry.length + '개' : ''), 'of-step-hint'));
    actions.append(cancel, go); body.append(actions); w.openDialog('볼트에 저장', body);
  }
  // 저장 버튼을 사용자가 직접 눌렀을 때(2026-12-03): 버튼에 개수가 적혀 있고 지금 보이는 미리보기 그대로이므로 확인창 없이 시작한다.
  // 미리보기가 저절로 다시 만들어진 뒤와 [이어하기]는 사용자가 목록을 다시 보지 않았을 수 있어 confirmStart(확인창)를 그대로 쓴다.
  function startDirect() { const c = chosen(); if (!ready() || locked() || !(c.selected.length + c.new_versions.length)) return; void start(); }
  async function start(auto) {
    const c = chosen(); if (!ready() || locked() || !(c.selected.length + c.new_versions.length)) { if (auto === true) autoFallback('저장을 시작하지 못해서'); return; }
    if (auto !== true) resetAuto();  // 사용자가 직접 시작한 저장: 자동 이어가기 누계를 새로 센다.
    const epoch = S.epoch; S.busy = 'start'; S.job = null; say(4, auto === true ? autoText() : '저장을 시작하는 중이에요…'); render();
    let again = '';
    try {
      const job = await api('start', {preview_id:S.preview.id, ...c, collect_failed:S.collectFailed !== false});
      if (epoch !== S.epoch) return;
      // 저장을 시작하면 서버가 그 문서들의 폴더 연결을 기억한다(설정 버전이 오를 수 있다): 다음 저장이 낡은 버전으로 거절되지 않게 받아 둔다.
      if (S.opened && Number.isInteger(job.settings_version)) S.opened.settings_version = job.settings_version;
      S.job = job; S.last = null; S.resumeAfterSave = null; S.autoFrom = null; S.auto.pending = null; S.busy = ''; S.fixing = 0; say(4, ''); pollJob(epoch, ++S.poll);
    } catch (error) {
      if (epoch !== S.epoch) return;
      // 자동 이어가기의 시작이 거절되면 다시 시도하지 않는다: 멈춘 작업과 [이어하기]를 되돌려 보이고 까닭을 알린다.
      if (auto === true) { S.busy = ''; autoFallback(readable(error)); return; }
      say(4, readable(error), 'bad');
      if (['VAULT_SYNC_PREVIEW_STALE', 'VAULT_SYNC_PREVIEW_UNKNOWN', 'VAULT_SYNC_SCAN_MISMATCH', 'VAULT_SYNC_SELECTION_INVALID'].includes(error?.code)) invalidatePreview(readable(error));
      // 미리보기가 오래됐거나 서버가 잊었으면: 사용자가 처음부터 다시 고르지 않도록 같은 선택으로 미리보기를 다시 만든다.
      if (['VAULT_SYNC_PREVIEW_STALE', 'VAULT_SYNC_PREVIEW_UNKNOWN'].includes(error?.code)) again = readable(error);
    } finally { if (S.busy === 'start') S.busy = ''; render(); }
    if (again) await redoPreview(c, again);
  }
  // 확인이 늦었거나(화면이 바뀜) 저장 시작이 거절됐을 때(원본·볼트가 바뀜): 미리보기를 다시 만들고, 같은 문서 선택을 확인창까지 되살린다.
  async function redoPreview(c, why) {
    if (!S.opened || locked()) { say(4, why + ' 미리보기를 다시 만든 뒤 저장해 주세요.', 'warn'); render(); return; }
    await makePreview();
    if (S.preview) { S.resumePick = {selected:new Set(c.selected), new_versions:new Set(c.new_versions)}; S.resumeNote = why + ' 미리보기를 다시 만들었어요. 고른 문서를 확인한 뒤 다시 저장해 주세요.'; }
    if (S.preview && S.preview.state !== 'running') settlePreview(); render();
  }
  // live: 이 화면이 진행 중이던 작업의 다음 상태를 방금 받아 온 경우. 처음 열 때 이미 멈춰 있던 작업은 live가 아니다.
  function pollJob(epoch, poll, live) {
    if (!jobActive()) { settleJob(live === true); return; }
    S.timer = setTimeout(async () => {
      if (epoch !== S.epoch || poll !== S.poll) return;
      try {
        const job = await api('status', {job_id:S.job.id});
        if (epoch !== S.epoch || poll !== S.poll) return;
        S.job = job; render(); pollJob(epoch, poll, true);
      } catch (error) {
        if (epoch !== S.epoch || poll !== S.poll) return;
        S.jobNote = readable(error); render();
      }
    }, 1500);
  }
  function settleJob(live) {
    // 다시 시도가 실제로 돈 작업이 끝났다: 멈추게 했던 문서는 한 번 더 바꿔 본 것으로 치고 다시 넣지 않는다.
    if (S.job?.retried && S.auto.retry.size) { for (const rel of S.auto.retry) S.auto.retried.add(rel); S.auto.retry.clear(); }
    if (S.job?.state === 'finished') invalidatePreview('저장을 마쳤어요. 미리보기를 다시 만들면 방금 저장한 문서는 ‘이미 있음’으로 나와요.');
    if (S.job?.state === 'stopped' && live && autoContinue(S.job)) return;
    if (S.job?.state === 'stopped') invalidatePreview('저장을 멈췄어요. 4단계 볼트에 저장의 [이어하기]를 누르면 미리보기를 새로 만들어 남은 문서를 다시 골라 드려요.');
    render();
  }
  // ---- 메모리 한도 보호 멈춤 뒤 자동 이어가기
  // 서버의 안전장치는 그대로다(멈춘 대기열은 다시 시작할 수 없다). 사람이 [이어하기]를 누를 때와 같은 절차 —
  // 새 미리보기 → 남은 문서만 다시 고르기 → 새 저장 — 를 화면이 대신 밟는다.
  function resetAuto() { S.auto = {count:0, published:0, failed:0, dry:0, gaveUp:false, retry:new Set(), retried:new Set()}; S.autoStart = false; S.autoFrom = null; }
  const autoText = () => '변환기가 메모리 한도로 멈춰서 자동으로 이어가는 중이에요(' + S.auto.count + '번째). 멈추게 한 문서는 실패로 남겼어요. 미리보기를 새로 만들고 남은 문서를 이어서 저장해요.';
  function autoContinue(j) {
    // 사용자가 누른 [멈추기]는 잇지 않는다. 멈추게 한 문서가 실패로 기록돼 있어야 한다: 이을 때마다 남은 문서가 줄어드는 근거다.
    if (j.stop_requested || !AUTO_CONTINUE_REASONS.has(j.stop_reason) || !(j.remaining > 0) || !j.resume || !(j.failed || []).some(f => f.reason === j.stop_reason)) return false;
    const saved = j.published?.length || 0;
    S.auto.dry = saved ? 0 : S.auto.dry + 1;
    if (S.auto.dry >= AUTO_DRY_LIMIT) { S.auto.gaveUp = true; return false; }  // 한 개도 저장하지 못한 멈춤이 연달아 3번: 사람이 본다.
    S.auto.count++; S.auto.published += saved; S.auto.failed += j.failed.length; S.auto.pending = {published:saved, failed:j.failed.length}; S.autoStart = true; S.autoFrom = j;
    if (j.stop_reason === RETRY_AFTER_STOP) for (const f of j.failed) if (f.reason === RETRY_AFTER_STOP && !S.auto.retried.has(f.rel)) S.auto.retry.add(f.rel);
    void resume(true);
    return true;
  }
  // 자동으로 잇지 못함: 멈춘 작업 카드와 [이어하기]를 되돌려 보이고 까닭을 적는다. 다시 시도하지 않는다.
  function autoFallback(why) {
    const from = S.autoFrom; S.autoStart = false; S.autoFrom = null;
    // 이어가지 못했으면 '자동으로 이어갔어요' 누계에서 뺀다: 시작에 성공한 것만 센다.
    const p = S.auto.pending; if (p) { S.auto.count--; S.auto.published -= p.published; S.auto.failed -= p.failed; S.auto.pending = null; }
    if (from && !S.job) S.job = from;
    say(4, why + ' 자동으로 이어가지 못했어요. [이어하기]를 눌러 주세요.', 'warn'); render();
  }
  // ---- 멈추기·이어하기
  // 변환하지 못한 문서를 모은 폴더를 Finder로 연다. 경로는 서버가 그 저장 기록에서 찾는다(화면은 job_id만 보낸다).
  async function openFailedFolder(id) {
    const epoch = S.epoch;
    try { await api('open-failed-folder', {job_id:id}); }
    catch (error) { if (epoch === S.epoch) { say(4, readable(error), 'bad'); render(); } }
  }
  // 저장한 볼트 폴더를 Finder로 연다. 위와 같이 화면은 job_id만 보내고 경로는 서버가 그 저장 기록에서 찾는다.
  async function openTargetFolder(id, step = 4) {
    const epoch = S.epoch;
    try { await api('open-target-folder', {job_id:id}); }
    catch (error) { if (epoch === S.epoch) { const code = String(error?.code || ''); say(step, code === 'VAULT_SYNC_JOB_UNKNOWN' ? '이 저장 기록을 찾지 못했어요. Finder에서 볼트 폴더를 직접 열어 주세요.' : code === 'VAULT_SYNC_FOLDER_MISSING' ? MESSAGES.VAULT_SYNC_TARGET_MISSING : code === 'VAULT_SYNC_FOLDER_OPEN_FAILED' ? MESSAGES.VAULT_SYNC_TARGET_OPEN_FAILED : readable(error), 'bad'); render(); } }
  }
  // 저장한 볼트 폴더(또는 저장한 노트 하나)를 Obsidian에서 연다(2026-12-04). 화면은 job_id와 노트 번호만 보낸다:
  // 폴더·노트 경로와 obsidian:// 주소는 서버가 그 저장 기록에서 만들고, Obsidian이 아는 볼트일 때만 연다.
  async function openObsidian(id, index, step = 4) {
    const epoch = S.epoch;
    try { await api('open-obsidian', Number.isInteger(index) ? {job_id:id, index} : {job_id:id}); }
    catch (error) { if (epoch === S.epoch) { const code = String(error?.code || ''); say(step, code === 'VAULT_SYNC_JOB_UNKNOWN' ? '이 저장 기록을 찾지 못했어요. Obsidian을 직접 열어 주세요.' : code === 'VAULT_SYNC_FOLDER_MISSING' ? MESSAGES.VAULT_SYNC_TARGET_MISSING : readable(error), 'bad'); render(); } }
  }
  const OBSIDIAN_OUTSIDE_HINT = '이 폴더는 아직 Obsidian 볼트가 아니에요. Obsidian에서 ‘보관함으로 폴더 열기’로 이 폴더를 한 번 열면, 다음부터 여기에 [Obsidian에서 열기]가 생겨요.';
  const OBSIDIAN_HINT = 'Obsidian이 아직 이 볼트를 몰라요. Obsidian에서 이 폴더가 든 볼트를 한 번 연 뒤 [Obsidian에서 열기]를 누르세요.';
  async function stopJob() {
    const j = S.job; if (!j || !jobActive() || j.stop_requested) return;
    const epoch = S.epoch; S.jobNote = ''; S.job = {...j, stop_requested:true}; render();
    try {
      const job = await api('cancel', {job_id:j.id});
      if (epoch === S.epoch && S.job?.id === job.id) { S.job = job; render(); }
    } catch (error) {
      if (epoch !== S.epoch || S.job?.id !== j.id) return;
      S.job = {...S.job, stop_requested:false}; say(4, readable(error), 'bad'); render();
    }
  }
  // 멈춘 작업(이 화면의 S.job, 또는 앱을 다시 켠 뒤 서버 기록 S.last)의 남은 문서를 새 미리보기에서 다시 고른다.
  function resumeSource() {
    if (S.job?.state === 'stopped' && S.job.resume) return {source:S.source, target:S.target, ...S.job.resume};
    if (S.last && ['stopped', 'interrupted'].includes(S.last.state)) return {source:S.last.source_root, target:S.last.target_root, selected:S.last.selected, new_versions:S.last.new_versions};
    return null;
  }
  async function resume(auto) {
    auto = auto === true;
    const r = resumeSource(); if (!r || locked()) { if (auto) autoFallback('다른 작업이 진행 중이어서'); return; }
    if (!auto) resetAuto();  // 사용자가 직접 누른 [이어하기]
    if (S.source !== r.source || S.target !== r.target) {
      S.source = r.source; S.target = r.target; S.scope = null; S.epoch++; S.opened = null; S.choices = {}; S.exts = null; S.rulesChanged = false; S.resumePick = null; S.keepPicks = null;
      invalidatePreview(''); say(1, ''); say(2, ''); say(3, '');
    }
    const stopped = S.job; S.job = null; S.resumeFrom = auto ? null : stopped; say(4, auto ? autoText() : '이어하기: 미리보기를 새로 만드는 중이에요…');
    if (!auto) openResumeBox({phase:'preparing'});  // 누르자마자 창을 띄운다: 진행과 저장 버튼이 이 창 하나에 나온다.
    const failed = text => { if (stopped && !S.job) S.job = stopped; say(4, text, 'bad'); openResumeBox({phase:'failed', text}); };
    if (!S.opened) { await openPair(false); if (!S.opened) { if (auto) autoFallback('폴더를 열지 못해서'); else failed('폴더를 열지 못해서 이어하지 못했어요. 1단계 두 폴더 고르기의 안내를 확인해 주세요.'); render(); return; } }
    await makePreview();
    if (S.preview) { S.resumePick = {selected:new Set(r.selected || []), new_versions:new Set(r.new_versions || []), popup:!auto}; say(4, auto ? autoText() : '이어하기: 미리보기를 만드는 중이에요. 끝나면 [이어하기] 창에 남은 문서와 저장 버튼이 나와요.'); }
    else if (auto) autoFallback('미리보기를 만들지 못해서');
    else { failed((S.notes[3]?.text || '미리보기를 만들지 못했어요.') + ' 잠시 뒤 [이어하기]를 다시 눌러 주세요.'); render(); return; }
    if (S.preview?.state !== 'running') settlePreview();
    render();
  }
  // ---- [이어하기] 팝업: 기존 확인창 틀(openDialog) 안에 준비 중 → 준비됨(또는 못 함)을 차례로 보인다.
  function openResumeBox(v) {
    const w = tools(); if (!w?.openDialog) { S.resumeBox = null; if (v.phase === 'ready' && v.left) confirmStart(); return; }
    const el = n('div', undefined, 'of-vault-confirm of-vault-resume-box'); el.id = 'of-vault-resume-box';
    S.resumeBox = {...v, el, retry:false, quiet:false};
    paintResumeBox(); w.openDialog(v.phase === 'preparing' ? '이어하기 · 준비하는 중' : '이어하기', el);
    el.querySelector?.('#of-vault-resume-go:not([disabled])')?.focus?.();
  }
  function closeResumeBox(quiet) { const b = S.resumeBox; if (!b) return; if (quiet && b.phase === 'preparing') b.quiet = true; else S.resumeBox = null; tools()?.closeDialog?.(); }
  function paintResumeBox() {
    const b = S.resumeBox; if (!b) return;
    const actions = n('div', undefined, 'of-rule-links'), cancel = btn(b.phase === 'ready' || b.phase === 'preparing' ? '취소' : '닫기', () => closeResumeBox(true)); cancel.id = 'of-vault-resume-cancel';
    const parts = [];
    if (b.phase === 'preparing') {
      const done = S.preview?.done || 0, total = S.preview?.total || 0, bar = n('progress'); bar.id = 'of-vault-resume-progress'; bar.setAttribute('aria-label', '미리보기 진행');
      if (total) { bar.max = total; bar.value = done; }
      parts.push(n('p', '지금의 원본과 볼트를 다시 살펴보는 중이에요. 끝나면 여기에 저장 버튼이 나와요.'), bar,
        n('p', (total ? '살펴본 문서 ' + done.toLocaleString() + ' / ' + total.toLocaleString() + '개 · ' : '') + '아직 아무것도 바꾸지 않았어요.', 'of-step-hint'));
      actions.append(cancel);
    } else if (b.phase === 'failed') {
      parts.push(n('p', b.text)); actions.append(cancel);
    } else {
      const count = b.left + (b.retry ? b.again.length : 0);
      if (b.note) parts.push(n('p', b.note, 'of-step-hint'));
      const head = n('p', '남은 문서 ' + (b.left + b.waiting) + '개', 'of-vault-resume-count'); head.id = 'of-vault-resume-count'; parts.push(head);
      parts.push(n('p', b.left + b.waiting ? '이미 볼트에 저장한 노트는 다시 바꾸지 않아요. 원본과 기존 노트는 그대로 두고 새 파일만 만들어요.' : '지난번에 고른 문서는 이미 볼트에 있거나 변환에 실패했어요.', 'of-step-hint'));
      if (b.waiting) {
        const warn = n('div', undefined, 'of-vault-resume-warn'), go = btn('2단계 폴더 연결 확인으로 가기', () => { closeResumeBox(); goCard(2); }); go.id = 'of-vault-resume-pair';
        warn.append(n('p', b.left ? '그중 ' + b.waiting + '개는 폴더 연결을 먼저 확인해야 해서 이번에는 빼고 저장해요.' : '모두 폴더 연결을 먼저 확인해야 해요. 2단계에서 폴더 연결을 저장하면 이 창이 다시 떠요.'), go); parts.push(warn);
      }
      if (b.again.length) {
        const label = n('label', undefined, 'of-vault-resume-retry'), box = n('input'), text = n('span'); box.type = 'checkbox'; box.id = 'of-vault-resume-retry'; box.checked = b.retry;
        box.onchange = () => { b.retry = box.checked; paintResumeBox(); b.el.querySelector?.('#of-vault-resume-retry')?.focus?.(); };
        text.append(n('span', '지난번에 실패한 문서 ' + b.again.length + '개도 다시 해 보기'), n('small', '다시 하면 될 수 있는 문서예요.' + (b.lasting ? ' 나머지 ' + b.lasting + '개는 암호·스캔 문서처럼 다시 해도 같아서 넣지 않아요.' : ''), 'of-step-hint'));
        label.append(box, text); parts.push(label);
      }
      const epoch = S.epoch, previewId = S.preview?.id;
      const list = btn('목록에서 직접 고르기', () => { closeResumeBox(); say(4, '남은 문서를 골라 두었어요. 3단계 미리보기에서 고친 뒤 아래의 저장 버튼을 누르세요.'); goCard(3); render(); }); list.id = 'of-vault-resume-list';
      const go = btn(count + '개 이어서 저장', () => {
        const again = b.retry ? b.again : []; closeResumeBox();
        if (epoch !== S.epoch || S.preview?.id !== previewId) { void redoPreview(chosen(), '그사이 화면이 바뀌어서 이 확인은 쓸 수 없어요.'); return; }
        for (const rel of again) S.picks.new.add(rel);
        void start();
      }, 'of-primary'); go.id = 'of-vault-resume-go'; go.disabled = !count;
      actions.append(cancel, list, go);
    }
    b.el.replaceChildren(...parts, actions);
  }
  function recheckJob() { if (!S.job || !jobActive()) return; S.jobNote = ''; stopPolling(); S.job = {...S.job}; render(); pollJob(S.epoch, S.poll); }

  // ---- 그리기
  function paintNote(k) {
    const box = cards[k].note, v = S.notes[k];
    box.hidden = !v; const p = n('p'); if (v) p.append(...richNote(v.text)); box.replaceChildren(...(v ? [p] : [])); if (v?.tone) box.dataset.tone = v.tone; else delete box.dataset.tone;
  }
  function paintPairs() {
    const off = locked(), {sets, recent} = S.pairs, shownRecent = visibleRecent(sets, recent);
    setsRow.replaceChildren(n('strong', '자주 쓰는 폴더 연결'));
    if (!sets.length) setsRow.append(n('small', '아직 저장한 연결이 없어요. 두 폴더를 고른 뒤 [이 연결 저장]을 누르면 다음부터 이름 하나로 열 수 있어요.', 'of-step-hint'));
    for (const set of sets) {
      const chip = n('span', undefined, 'of-vault-chip of-vault-pair' + (set.missing ? ' is-missing' : '')), use = btn(set.name, () => usePair(set, set.name), 'of-vault-pair-use');
      chip.dataset.id = set.id; use.title = set.source + ' → ' + set.target; use.setAttribute('aria-label', set.name + ' 연결로 열기 · ' + set.source + ' → ' + set.target); use.disabled = off;
      chip.append(use);
      if (set.missing) chip.append(n('span', '폴더 없음', 'of-vault-tag warn'));
      const rename = btn('이름 바꾸기', () => renameSetDialog(set)), remove = btn('빼기', () => removeSet(set));
      rename.setAttribute('aria-label', set.name + ' 연결 이름 바꾸기'); remove.setAttribute('aria-label', set.name + ' 연결 빼기'); rename.disabled = remove.disabled = off;
      chip.append(rename, remove); setsRow.append(chip);
    }
    const unsaved = !!S.source && !!S.target && !sets.some(s => samePair(s, S));
    saveSetButton.disabled = off || !unsaved; saveSetButton.hidden = !!S.source && !!S.target && !unsaved; setsRow.append(saveSetButton);
    saveSetQuick.dataset.unsaved = String(unsaved); saveSetQuick.disabled = off;
    recentRow.replaceChildren(n('strong', '최근 연결')); recentRow.hidden = !shownRecent.length;
    for (const p of shownRecent) {
      const label = pairLabel(p.source, p.target), use = btn(label + (p.missing ? ' · 폴더 없음' : ''), () => usePair(p, label), 'of-vault-pair-recent');
      use.title = p.source + ' → ' + p.target; use.setAttribute('aria-label', label + ' 최근 연결로 열기 · ' + p.source + ' → ' + p.target); use.disabled = off; recentRow.append(use);
    }
  }
  const doneWhen = iso => { const d = new Date(iso || ''); return Number.isNaN(d.getTime()) ? '' : (d.getMonth() + 1) + '월 ' + d.getDate() + '일 ' + String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); };
  function paintDone() {
    if (S.done && (S.opened || S.job)) S.done = null;      // 새로 폴더를 읽었거나 저장이 돌면 지난 저장 줄은 끝
    // 멈춘 저장이 함께 있으면 ④의 [이어하기] 상자 바로 아래에, 아니면 ①의 맨 위에 둔다(2026-12-06).
    const other = S.last && !S.opened ? doneTop : doneLast; doneRow = other === doneTop ? doneLast : doneTop;
    other.replaceChildren(); other.hidden = true; other.id = ''; doneRow.id = 'of-vault-done';
    const d = S.done; doneRow.replaceChildren(); doneRow.hidden = !d;
    if (!d) return;
    const text = n('span'), when = doneWhen(d.updated_at); text.append(n('b', '지난 저장'), ' · 노트 ' + (d.published || 0) + '개' + (when ? ' · ' + when : '') + (d.target_name ? ' · 볼트 폴더 ‘' + d.target_name + '’' : ''));
    const folder = btn('볼트 폴더 열기', () => openTargetFolder(d.job_id, 1)); folder.id = 'of-vault-done-open';
    const close = btn('닫기', () => { S.done = null; render(); }, 'of-vault-done-close'); close.id = 'of-vault-done-close';
    doneRow.append(text, folder);
    if (d.obsidian?.openable || d.obsidian?.reason === 'not_registered') { const o = btn('Obsidian에서 열기', () => openObsidian(d.job_id, undefined, 1)); o.id = 'of-vault-done-obsidian'; doneRow.append(o); }
    doneRow.append(close);
    if (d.obsidian && !d.obsidian.openable && d.obsidian.reason === 'not_registered') doneRow.append(n('small', OBSIDIAN_HINT, 'of-step-hint'));
    if (d.obsidian && !d.obsidian.openable && d.obsidian.reason === 'outside_vault') doneRow.append(n('small', OBSIDIAN_OUTSIDE_HINT, 'of-step-hint'));
    const notes = Array.isArray(d.notes) ? d.notes.filter(x => typeof x === 'string') : [];
    if (notes.length) { const more = n('details', undefined, 'of-vault-more'); more.id = 'of-vault-done-notes'; more.open = !!S.doneNotesOpen; more.ontoggle = () => { S.doneNotesOpen = more.open; }; more.append(n('summary', '저장한 노트 보기'));
      notes.forEach((note, i) => { const line = n('p'); line.append(n('span', note));
        if (d.obsidian?.openable) { const o = btn('열기', () => openObsidian(d.job_id, i, 1), 'of-vault-note-open'); o.title = 'Obsidian에서 이 노트 열기'; o.setAttribute('aria-label', 'Obsidian에서 열기: ' + note); line.append(o); }
        more.append(line); });
      if (d.notes_more > 0) more.append(n('p', '외 ' + d.notes_more + '개', 'of-step-hint'));
      doneRow.append(more); }
  }
  function paintStep1() {
    sourcePath.textContent = S.source ? shownSource(S.source) : '아직 고르지 않았어요'; targetPath.textContent = S.target || '아직 고르지 않았어요';
    for (const [el, has] of [[sourcePath, !!S.source], [targetPath, !!S.target]]) { el.classList[has ? 'remove' : 'add']('is-empty'); if (el.parentElement) el.parentElement.dataset.empty = String(!has); }
    practiceRow.hidden = !!(S.source && S.target); practiceButton.disabled = locked();
    const scope = S.source && S.scope?.length ? S.scope : null;
    sourceScope.hidden = !scope; sourceScopeList.replaceChildren();
    if (scope) {
      sourceScopeSummary.textContent = '이 폴더 안에서 고른 ' + scope.length + '개 항목만 변환해요';
      for (const item of scope.slice(0, 200)) sourceScopeList.append(n('li', item));
      if (scope.length > 200) sourceScopeList.append(n('li', '… 외 ' + (scope.length - 200) + '개'));
    }
    sourceScopeHint.hidden = !canPickSources() || !!scope; sourceScopeHint.textContent = '폴더 하나를 통째로 고르거나, 여러 폴더·파일을 함께 고를 수 있어요(⌘·⇧ 누른 채 클릭).';
    paintDone(); paintPairs();
    pickSource.textContent = S.source ? '다른 원본 폴더 고르기' : '원본 폴더 고르기'; pickTarget.textContent = S.target ? '다른 볼트 폴더 고르기' : '볼트 폴더 고르기';
    const base = S.opened?.vault_base || '{볼트}';
    where.textContent = '노트는 볼트 폴더에, 그림은 ' + base + '/_images, 그 밖의 첨부는 ' + base + '/_attachments 아래 같은 폴더 구조로 저장됩니다. 기존 파일은 덮어쓰지 않습니다.';
    found.textContent = S.opened ? '문서 ' + (S.opened.document_count || 0) + '개를 찾았어요 · 문서가 아닌 파일 ' + (S.opened.excluded_count || 0) + '개는 제외해요.' : '';
    found.hidden = !S.opened;
    openPreviewButton.textContent = S.opened ? '다시 읽고 미리보기' : '이 폴더로 미리보기';
  }
  function folderRow(f) {
    const box = n('div', undefined, 'of-vault-row'), label = n('div', undefined, 'of-vault-row-text'), select = n('select'), custom = n('input');
    const id = 'of-vault-folder-' + (f.source.replace(/[^0-9A-Za-z가-힣]/g, '_') || 'root');
    select.id = id; custom.id = id + '-custom'; custom.type = 'text'; custom.setAttribute('list', datalist.id); custom.placeholder = '볼트 안 폴더 경로 · 예: 200-활동/2026 동아리';
    select.setAttribute('aria-label', f.source + '의 볼트 폴더'); custom.setAttribute('aria-label', f.source + '의 볼트 폴더 직접 입력');
    const options = [];
    for (const c of f.candidates || []) options.push([c, c === f.proposed_new ? '새 폴더 만들기: ' + c : c]);
    if (f.status === 'new' && f.proposed_new) options.push([f.proposed_new, '새 폴더 만들기: ' + f.proposed_new]);
    if (f.vault && !options.some(([v]) => v === f.vault)) options.unshift([f.vault, f.vault]);
    const value = folderChoice(f), known = options.some(([v]) => v === value);
    for (const [v, text] of [...options, [CUSTOM, '직접 입력·검색…']]) { const o = n('option', text); o.value = v; select.append(o); }
    select.value = known ? value : CUSTOM; custom.value = known ? '' : value; custom.hidden = known;
    select.onchange = () => { if (select.value === CUSTOM) { custom.hidden = false; S.choices[f.source] = custom.value.trim(); custom.focus?.(); } else { custom.hidden = true; S.choices[f.source] = select.value; } paintFolderSummary(); };
    custom.oninput = () => { S.choices[f.source] = custom.value.trim(); };
    label.append(n('strong', f.source || '(맨 위 폴더)'), n('span', FOLDER_STATUS[f.status] || f.status, 'of-vault-tag' + (f.status === 'review' ? ' warn' : '')));
    const pickBox = n('div', undefined, 'of-vault-row-pick'); pickBox.append(n('span', '→ 볼트', 'of-vault-arrow'), select, custom);
    box.dataset.status = f.status; box.append(label, pickBox); return box;
  }
  let shownFolders = null;
  function paintFolders() {
    const o = S.opened;
    if (shownFolders !== o) {
      shownFolders = o;
      const all = (o?.folders || []).filter(f => f.source), ask = all.filter(f => f.status === 'review' || f.status === 'new'), auto = all.filter(f => !ask.includes(f));
      folderList.replaceChildren(...(ask.length ? ask.map(folderRow) : o ? [n('p', '확인할 폴더가 없어요. 모든 폴더를 자동으로 맞췄어요.', 'of-step-hint')] : []));
      autoSummary.textContent = '자동으로 맞춘 폴더 ' + auto.length + '개 보기';
      autoList.replaceChildren(...auto.map(f => { const r = n('div', undefined, 'of-vault-row of-vault-row-auto'); r.append(n('span', f.source), n('span', '→ ' + f.vault, 'of-vault-path'), n('small', FOLDER_STATUS[f.status] || f.status)); return r; }));
      datalist.replaceChildren(...(o?.vault_folders || []).slice(0, 5000).map(v => { const opt = n('option'); opt.value = v; return opt; }));
      extBox.replaceChildren(n('legend', '변환할 파일 형식'));
      for (const ext of o?.supported_extensions || []) {
        const lab = n('label', undefined, 'of-tools-check'), box = n('input'); box.type = 'checkbox'; box.id = 'of-vault-ext-' + ext; box.checked = !!S.exts?.has(ext);
        box.onchange = () => { if (box.checked) S.exts.add(ext); else S.exts.delete(ext); };
        lab.append(box, n('span', ext)); extBox.append(lab);
      }
      if (o && !(o.supported_extensions || []).includes('jpg')) extBox.append(n('small', 'jpg 같은 사진 파일은 변환할 수 없어 제외됩니다.'));
      namingSelect.value = S.naming || 'same'; paintNamingExample(); sameNameCheck.checked = S.sameName !== false;
    }
    // 열기 전에는 안내 한 줄만 보이고 빈 상자(접힌 ▶·빈 테두리)는 그리지 않는다. 열린 뒤에는 모두 보인다.
    const closed = !o;
    pairHint.hidden = !closed; pairIntro.hidden = closed; folderList.hidden = closed; autoBox.hidden = closed || !autoList.children.length;
    extBox.hidden = closed; namingBox.hidden = closed; folderActions.hidden = closed;
    for (const el of [...folderList.querySelectorAll('select,input'), ...extBox.querySelectorAll('input')]) el.disabled = locked();
    namingSelect.disabled = locked();
    saveFolders.disabled = !o || locked(); saveFolders.hidden = !o;
    const review = (o?.folders || []).filter(f => f.source && f.status === 'review').length;
    acceptAll.hidden = !o || !review; acceptAll.disabled = locked(); acceptAll.textContent = '제안대로 모두 수락 (' + review + '개)';
    paintMask();
    paintFolderSummary();
  }
  // 폴링 때마다 다시 만들지 않도록: 열린 설정·미리보기 결과·잠금 상태가 바뀔 때만 다시 그린다.
  let shownMask = null;
  function paintMask() {
    const o = S.opened, r = ready(), off = locked(); maskBox.hidden = rulesBox.hidden = !o; if (!o) { shownMask = null; return; }
    if (shownMask && shownMask.o === o && shownMask.r === r && shownMask.off === off && shownMask.changed === S.rulesChanged) return;
    shownMask = {o, r, off, changed:S.rulesChanged};
    const saved = savedMask().names;
    maskList.replaceChildren(...(saved.length ? saved.map(name => { const chip = n('span', undefined, 'of-vault-chip'), x = btn('빼기', () => removeMask(name)); x.setAttribute('aria-label', name + ' 목록에서 빼기'); x.disabled = off; chip.append(n('span', name), x); return chip; }) : [n('small', '아직 가릴 이름이 없어요.', 'of-step-hint')]));
    const extra = suggested(r);
    maskSuggest.replaceChildren(); maskSuggest.hidden = !extra.length;
    if (extra.length) {
      maskSuggest.append(n('small', '기존 노트에서 ○로 가렸던 이름이에요. 고른 이름을 목록에 넣을 수 있어요.', 'of-step-hint'));
      const chips = n('div', undefined, 'of-vault-chips');
      for (const name of extra) { const lab = n('label', undefined, 'of-vault-chip of-tools-check'), box = n('input'); box.type = 'checkbox'; box.checked = S.maskSuggestPick.has(name); box.disabled = off; box.dataset.name = name; box.onchange = () => { if (box.checked) S.maskSuggestPick.add(name); else S.maskSuggestPick.delete(name); }; lab.append(box, n('span', name)); chips.append(lab); }
      const add = btn('목록에 추가', () => addSuggested()); add.id = 'of-vault-mask-add'; add.disabled = off;
      maskSuggest.append(chips, add);
    }
    maskBodyBox.checked = S.maskBody; maskBodyBox.disabled = maskInput.disabled = maskSave.disabled = off;
    paintRules(off);
  }
  // 변환하면서 가리기 칸: 세트 목록(가리기 세트만)·고른 세트의 종류·오탐 가능 종류 경고·지워진 세트 경고
  function paintRules(off) {
    const sets = ruleSets(), saved = savedRules(), set = sets.find(s => s.id === saved.id) || null;
    const options = [['', sets.length ? '끄기(기본)' : '끄기(기본) · 저장된 가리기 세트가 없어요'], ...sets.map(s => [s.id, s.name])];
    rulesSelect.replaceChildren(...options.map(([v, text]) => { const o = n('option', text); o.value = v; return o; }));
    rulesSelect.value = set ? set.id : ''; rulesSelect.disabled = off; rulesGoMask.hidden = sets.length > 0;
    const missing = !!saved.id && !set;
    rulesMissing.hidden = !missing; rulesMissing.textContent = missing ? '저장해 둔 규칙 세트를 찾을 수 없어요. ② 개인정보 가리기에서 지워졌을 수 있어요. 이대로는 저장을 시작할 수 없으니 끄기로 바꾸거나 다른 세트를 골라 주세요.' : '';
    const risky = set ? kindOrder(riskyKinds(set)) : [], safe = set ? kindOrder(set.kinds.filter(k => !risky.includes(k))) : [];
    rulesKinds.hidden = !set; rulesKinds.textContent = set ? '바로 적용하는 종류: ' + (safe.length ? safe.map(kindLabel).join(' · ') : '없음') : '';
    rulesApply.row.hidden = !set; rulesApply.go.disabled = off;
    rulesApply.text.textContent = set ? (S.rulesChanged ? '‘' + set.name + '’ 세트로 바꿨어요. 지금부터 저장하는 문서에 적용돼요. ' : '') + '이미 볼트에 넣은 노트에는 이 세트가 적용되지 않아요.' : '';
    rulesWarn.hidden = !risky.length; rulesWarn.textContent = risky.length ? '이 세트의 ‘' + risky.map(kindLabel).join('’·‘') + '’은(는) 후보 확인 없이 적용하면 엉뚱한 낱말을 가릴 수 있어요. 기본은 건너뛰고, 아래를 켜면 함께 적용해요.' : '';
    rulesRiskyLabel.hidden = !risky.length; rulesRiskyBox.checked = !!risky.length && saved.risky; rulesRiskyBox.disabled = off;
  }
  function paintFolderSummary() {
    const o = S.opened, review = (o?.folders || []).filter(f => f.status === 'review').length;
    cards[2].sum.textContent = !o ? '' : review ? '확인 필요 ' + review + '개' : '모두 맞춤';
  }
  let radioSeq = 0;
  function itemRow(item, r, blocked) {
    const box = n('div', undefined, 'of-vault-item'), text = n('div', undefined, 'of-vault-row-text');
    text.append(n('strong', shownRel(item)));
    const stopped = blocked.has(dirOf(item.rel));
    if (item.status === 'new' || item.status === 'changed') {
      const set = S.picks[item.status], check = n('input'); check.type = 'checkbox'; check.checked = set.has(item.rel) && !stopped; check.disabled = locked() || stopped;
      check.setAttribute('aria-label', shownRel(item) + ' 저장'); check.dataset.rel = item.rel;
      let retry = null;
      check.onchange = () => { if (check.checked) set.add(item.rel); else set.delete(item.rel); if (retry) retry.checked = check.checked; paintStart(); };
      box.append(check);
      if (item.status === 'new') text.append(n('small', '저장될 볼트 폴더: ' + (item.vault_dir || '(볼트 폴더 맨 위)')));
      else text.append(n('small', '기존 노트: ' + (item.note || '')), n('small', '기존 노트는 그대로 두고 새 판(이름_날짜)으로 저장해요.'));
      if (item.note_name) text.append(n('small', '저장될 이름: ' + item.note_name, 'of-vault-note-name'));
      // 지난번 변환 실패: 원인별 문장. [다시 시도]를 체크하면 이 문서도 고르고 start의 retry에 넣는다.
      if (item.last_failure) {
        const advice = failureAdvice(item);
        text.append(n('small', '지난번 변환 실패 · ' + failureText(item.last_failure, item.last_failure_reason), 'of-vault-warn'));
        const actions = n('div', undefined, 'of-vault-retry'), lab = n('label', undefined, 'of-tools-check');
        retry = n('input'); retry.type = 'checkbox'; retry.checked = check.checked; retry.disabled = check.disabled; retry.dataset.retry = item.rel; retry.setAttribute('aria-label', shownRel(item) + ' 다시 시도');
        retry.onchange = () => { check.checked = retry.checked; if (retry.checked) set.add(item.rel); else set.delete(item.rel); paintStart(); };
        lab.append(retry, n('span', advice === 'retry' ? '다시 시도 (권장)' : '다시 시도'));
        const skip = btn(advice === 'skip' ? '건너뛰기로 표시 (권장)' : '건너뛰기로 표시', () => skipItem(item)); skip.dataset.skip = item.rel; skip.disabled = locked();
        actions.append(lab, skip); text.append(actions);
      }
      if (item.duplicate_of) text.append(n('small', '같은 내용 원본이 이미 있음: ' + (item.duplicate_of_display || item.duplicate_of), 'of-vault-warn'));
      if (stopped) text.append(n('small', '폴더 연결을 먼저 확인해야 해서 지금은 저장할 수 없어요.', 'of-vault-warn'));
    } else if (item.status === 'review') {
      text.append(n('small', BASIS[item.basis] || '확인이 필요해요'));
      const group = n('div', undefined, 'of-vault-choices'), name = 'of-vault-review-' + (++radioSeq);
      group.setAttribute('role', 'radiogroup'); group.setAttribute('aria-label', shownRel(item) + ' 연결할 노트 고르기');
      const radio = (value, label) => { const lab = n('label', undefined, 'of-tools-check'), input = n('input'); input.type = 'radio'; input.name = name; input.value = value; input.disabled = locked(); input.checked = Object.hasOwn(S.reviewPick, item.rel) && S.reviewPick[item.rel] === value; input.onchange = () => { if (input.checked) S.reviewPick[item.rel] = value; }; lab.append(input, n('span', label)); group.append(lab); };
      for (const c of item.candidates || []) radio(c, '이 노트와 같은 문서: ' + c);
      radio('', '새 문서로 처리');
      text.append(group);
    } else if (item.status === 'exists') {
      if (item.note) text.append(n('small', '볼트 노트: ' + item.note));
      text.append(n('small', BASIS[item.basis] || ''));
    }
    box.append(text);
    return box;
  }
  function paintExcluded(r) {
    const box = n('div', undefined, 'of-vault-excluded of-vault-excluded-reasons'), table = n('table'), headRow = n('tr');
    for (const h of ['사유', '형식', '개수']) headRow.append(n('th', h, h === '개수' ? 'of-vault-col-count' : undefined));
    const thead = n('thead'), tbody = n('tbody'); thead.append(headRow); table.append(thead, tbody);
    for (const [reason, exts] of Object.entries(r.excluded?.groups || {})) for (const [ext, count] of Object.entries(exts)) { const tr = n('tr'); tr.append(n('td', REASONS[reason] || reason), n('td', ext), n('td', count, 'of-vault-col-count')); tbody.append(tr); }
    box.append(table);
    if (r.excluded?.groups?.user_skipped) box.append(n('p', '‘건너뛰기로 표시함’ 문서는 원본이 바뀌면 다시 새 문서로 나옵니다.', 'of-step-hint'));
    const examples = r.excluded?.examples || [];
    if (examples.length) { const more = n('details', undefined, 'of-vault-more'); more.append(n('summary', '예시 ' + Math.min(examples.length, S.limit) + '개 보기')); for (const x of examples.slice(0, S.limit)) more.append(n('p', shownRel(x) + ' · ' + (REASONS[x.reason] || x.reason))); box.append(more); }
    return box;
  }
  function paintStep3() {
    const p = S.preview, r = ready();
    previewButton.disabled = !S.opened || locked(); previewButton.textContent = r || S.previewNote ? '미리보기 다시 만들기' : '미리보기 만들기';
    // 미리보기가 준비되면 강한 버튼은 저장 하나다: [미리보기 다시 만들기]는 보통 버튼으로 내린다.
    previewButton.classList[r ? 'remove' : 'add']('of-primary');
    progress.hidden = p?.state !== 'running';
    previewStop.disabled = !!S.previewStopping || !p?.id;
    if (p?.state === 'running' && S.previewStopping) progressText.textContent = '그만두는 중이에요…';
    else if (p?.state === 'running') { progressText.textContent = '원본 지문 확인 중 · ' + (p.done || 0) + ' / ' + (p.total || 0) + '개'; progressBar.max = Math.max(1, p.total || 0); progressBar.value = p.done || 0; }
    counts.replaceChildren(); warnings.replaceChildren(); list.replaceChildren();
    const id = r && /^[a-f0-9]{32}$/.test(String(p.id || '')) ? p.id : '';
    download.hidden = !id; if (id) download.href = '/api/vault-sync/previews/' + id + '/list.md'; else download.removeAttribute('href');
    expandButton.hidden = !r || !expander; listBar.hidden = !r;
    if (!r && expander?.expanded()) expander.collapse();
    if (!r) {
      if (S.previewNote) warnings.append(n('p', S.previewNote, 'of-vault-stale'));
      cards[3].sum.textContent = ''; return;
    }
    for (const [view, label] of VIEWS) {
      const b = btn('', () => { S.view = view; S.limit = PAGE; render(); }, 'of-vault-count'); b.id = 'of-vault-count-' + view;
      b.setAttribute('aria-pressed', String(S.view === view)); b.append(n('strong', r.counts?.[view] || 0), n('span', label)); counts.append(b);
    }
    const blocked = new Set(r.folders_need_review || []);
    if (blocked.size) { const warn = n('p', undefined, 'of-vault-warn'); warn.append(...richNote('폴더 연결을 먼저 확인해야 하는 문서가 있어요 · ' + [...blocked].join(', ') + ' · 2단계 폴더 연결 확인에서 저장한 뒤 미리보기를 다시 만들면 저장할 수 있어요.')); warnings.append(warn); }
    if (r.vault_notes_without_source) warnings.append(n('p', '원본 폴더에 없는 기존 노트 ' + r.vault_notes_without_source + '개는 그대로 둡니다.', 'of-step-hint'));
    cards[3].sum.textContent = '새 ' + (r.counts?.new || 0) + ' · 바뀜 ' + (r.counts?.changed || 0) + ' · 확인 ' + (r.counts?.review || 0);
    if (S.view === 'excluded') { list.append(paintExcluded(r)); return; }
    const items = (r.items || []).filter(i => i.status === S.view);
    if (!items.length) { list.append(n('p', '이 칸에 해당하는 문서가 없어요.', 'of-step-hint')); return; }
    if (S.view === 'review') {
      const save = btn('선택한 연결 저장', () => saveReviewPairs()); save.id = 'of-vault-save-pairs'; save.disabled = locked();
      list.append(n('p', '문서마다 같은 노트를 고르거나 ‘새 문서로 처리’를 고른 뒤 저장하세요. 저장한 뒤 미리보기를 다시 만들어요.', 'of-step-hint'), save);
    }
    if (S.view === 'new' || S.view === 'changed') {
      const set = S.picks[S.view], all = btn('이 칸 모두 고르기', () => { for (const i of items) if (!blocked.has(dirOf(i.rel)) && !(S.view === 'new' && i.duplicate_of) && !(i.last_failure && failureAdvice(i) !== 'retry')) set.add(i.rel); render(); }), none = btn('이 칸 모두 빼기', () => { for (const i of items) set.delete(i.rel); render(); });
      all.id = 'of-vault-select-all'; none.id = 'of-vault-select-none'; all.disabled = none.disabled = locked();
      const bar = n('div', undefined, 'of-rule-links'); bar.append(all, none); list.append(bar);
    }
    const {failed, fresh} = splitFailed(items);
    if (failed.length) list.append(failedGroup(failed, r, blocked));
    for (const item of fresh.slice(0, S.limit)) list.append(itemRow(item, r, blocked));
    if (fresh.length > S.limit) { const more = btn('더 보기 (' + (fresh.length - S.limit) + '개 남음)', () => { S.limit += PAGE; render(); }); more.id = 'of-vault-more'; list.append(more); }
  }
  // ③ "지난번 실패 n개" 묶음(접을 수 있는 details, 기본 펼침): 묶음 머리에 [모두 다시 시도]·[모두 건너뛰기로 표시].
  function failedGroup(failed, r, blocked) {
    const box = n('details', undefined, 'of-vault-failed-group'); box.id = 'of-vault-failed-group'; box.open = S.failedOpen !== false;
    box.ontoggle = () => { S.failedOpen = !!box.open; };
    const bar = n('div', undefined, 'of-rule-links');
    const retryAll = btn('모두 다시 시도', () => { const set = S.picks[S.view]; for (const i of failed) if (!blocked.has(dirOf(i.rel)) && !(S.view === 'new' && i.duplicate_of)) set.add(i.rel); render(); });
    const skipAll = btn('모두 건너뛰기로 표시', () => confirmSkipAll(failed));
    retryAll.id = 'of-vault-retry-all'; skipAll.id = 'of-vault-skip-all'; retryAll.disabled = skipAll.disabled = locked();
    bar.append(retryAll, skipAll);
    box.append(n('summary', '지난번 실패 ' + failed.length + '개'), n('p', '지난번에 변환하지 못한 문서예요. 원인별 안내를 보고 [다시 시도]나 [건너뛰기로 표시]를 고르세요. 원인을 모르는 실패는 다시 시도가 기본이에요.', 'of-step-hint'), bar);
    for (const item of failed) box.append(itemRow(item, r, blocked));
    return box;
  }
  function paintStart() {
    const c = chosen(), total = c.selected.length + c.new_versions.length;
    startButton.textContent = '선택한 ' + total + '개 볼트에 저장'; startButton.disabled = !ready() || locked() || !total;
    startDetail.hidden = !ready() || !total; startDetail.textContent = startDetail.hidden ? '' : '새 문서 ' + c.selected.length + '개 · 새 판 ' + c.new_versions.length + '개' + (c.retry.length ? ' · 그중 다시 시도 ' + c.retry.length + '개' : '') + ' · 누르면 바로 시작해요';
    cards[4].sum.textContent = S.job ? jobLabel(S.job) : S.last ? JOB_STATE[S.last.state] || '' : ready() ? total + '개 고름' : cards[4].card.dataset.state === 'later' ? '미리보기에서 고른 문서를 넣어요' : '';
    otherBusy.hidden = !S.otherConversion || jobActive();
    paintDocks();
  }
  const placeText = p => p.name + ' (폴더: ' + (p.folder || '원본 폴더 맨 위') + ')';
  function paintJob() {
    const j = S.job; jobBox.replaceChildren(); jobBox.hidden = !j; if (!j) return;
    const box = n('div', undefined, 'of-step-state'); box.dataset.tone = j.state === 'finished' ? (j.failed?.length ? 'warn' : 'good') : j.state === 'failed' ? 'bad' : j.state === 'stopped' ? 'warn' : '';
    box.append(n('strong', jobLabel(j)));
    if (S.auto.count) { const a = n('p', '메모리 한도로 ' + S.auto.count + '번 멈췄다가 자동으로 이어갔어요. 그 전까지 볼트에 저장한 노트 ' + S.auto.published + '개 · 저장하지 못한 문서 ' + S.auto.failed + '개.' + (S.auto.retried.size ? ' 멈출 때 바꾸던 문서 ' + S.auto.retried.size + '개는 마지막에 새 변환기로 한 번 더 바꿔 봤어요.' : ''), 'of-step-hint'); a.id = 'of-vault-auto-continued'; box.append(a); }
    if (jobActive() && !j.stop_requested) { const stop = btn('멈추기', stopJob); stop.id = 'of-vault-stop'; box.append(stop, n('small', '누르면 지금까지 MD로 바꾼 문서만 볼트에 저장하고 멈춰요. 저장하던 노트는 끝까지 쓰고 멈춰요.', 'of-step-hint')); }
    if (jobActive() && j.stop_requested) box.append(n('p', j.state === 'publishing' ? '지금 저장하는 노트까지 다 쓰고 멈춰요.' : '변환을 멈추고, 이미 MD로 바꾼 문서만 볼트에 저장한 뒤 멈춰요.', 'of-vault-stopping'));
    if (j.retried && jobActive()) box.append(n('p', '실패했던 문서를 다시 변환하는 중이에요.', 'of-vault-retried'));
    if (j.long_rounds && jobActive()) { const p = n('p', '긴 PDF를 끝난 부분부터 이어서 바꾸는 중이에요(' + j.long_rounds + '번째). 끝나는 쪽이 늘어나는 동안 계속 이어가요.', 'of-vault-retried'); p.id = 'of-vault-long-rounds'; box.append(p); }
    if (j.conversion) {
      const k = j.conversion.counts || {}, done = (k.completed || 0) + (k.reused || 0), failed = (k.failed || 0) + (k.deferred_failed || 0) + (k.failure_blocked || 0);
      box.append(n('p', 'MD로 바꾼 문서 ' + done + ' / ' + (j.total || 0) + '개' + (failed ? ' · 바꾸지 못한 문서 ' + failed + '개' : '')));
      if (jobActive()) { const bar = n('progress'); bar.max = Math.max(1, j.total || 0); bar.value = done + failed; bar.setAttribute('aria-label', '볼트 저장 진행'); box.append(bar); }
      // 변환하는 동안에도 어떤 문서가 왜 안 바뀌었는지 본다. 다시 시도·건너뛰기는 끝난 뒤 ‘지난번 실패’에서 한다.
      const list = j.conversion.failed || [];
      if (j.state === 'converting' && list.length) {
        const more = n('details', undefined, 'of-vault-more'); more.id = 'of-vault-conv-failed'; more.open = !!S.convFailedOpen;
        more.ontoggle = () => { S.convFailedOpen = more.open; };
        // 이번에 바꾸다 실패한 문서와, 지난번에 실패한 그대로라 이번에는 다시 바꾸지 않은 문서를 나눠 보인다.
        const fresh = list.filter(x => !x.carried), carried = list.filter(x => x.carried);
        more.append(n('summary', '바꾸지 못한 문서 보기 (' + list.length + (failed > list.length ? ' / ' + failed : '') + '개' + (carried.length ? ' · 이번에 실패 ' + fresh.length + ' · 지난번 실패라 건너뜀 ' + carried.length : '') + ')'));
        if (fresh.length && carried.length) more.append(n('strong', '이번에 바꾸다 실패한 문서 ' + fresh.length + '개'));
        for (const x of fresh) more.append(n('p', placeText(x) + ' · ' + failureText(x.error, x.reason)));
        if (carried.length) { const head = n('strong', '지난번에 실패해서 이번에는 다시 바꾸지 않은 문서 ' + carried.length + '개'); head.id = 'of-vault-conv-carried'; more.append(head, n('small', '원본 파일이 그대로라 같은 결과가 나올 것으로 보고 건너뛰었어요. 다시 바꿔 보려면 저장이 끝난 뒤 ‘지난번 실패’에서 [다시 시도]를 고르세요.', 'of-step-hint')); }
        for (const x of carried) more.append(n('p', placeText(x) + ' · 지난번 원인: ' + failureText(x.error, x.reason)));
        more.append(n('small', '저장이 끝나면 ‘지난번 실패’에서 [다시 시도]나 [건너뛰기로 표시]를 고를 수 있어요.', 'of-step-hint'));
        box.append(more);
      }
    }
    const places = j.state === 'converting' ? (j.conversion?.active || []).filter(p => p?.name) : j.state === 'publishing' && j.saving?.name ? [j.saving] : [];
    if (places.length) { const now = n('p', (j.state === 'converting' ? '지금 바꾸는 문서: ' : '지금 저장하는 문서: ') + places.map(placeText).join(' · '), 'of-vault-current'); now.id = 'of-vault-current'; box.append(now); }
    else if (j.state === 'converting' && j.conversion?.preparing?.name) { const now = n('p', '지금 준비하는 문서: ' + placeText(j.conversion.preparing) + ' · 원본을 확인하고 문서를 살펴보는 중이에요', 'of-vault-current'); now.id = 'of-vault-current'; box.append(now); }
    if (j.state === 'converting') box.append(n('p', '이 저장이 끝날 때까지 ① 아래 ‘볼트 없이 변환만 하기’의 변환은 시작할 수 없어요.', 'of-step-hint'));
    if (j.state === 'failed' && j.error) box.append(n('p', readable({code:j.error})));
    if (j.state === 'finished' || j.published?.length) box.append(n('p', '볼트에 저장한 노트 ' + (j.published?.length || 0) + '개'));
    if (j.mask_rule_set && (j.published?.length || !jobActive())) { const hid = n('p', maskedLine(j), 'of-vault-masked'); hid.id = 'of-vault-masked'; box.append(hid); }
    if (j.mask_rule_set && !jobActive()) { const more = applyExistingRow('of-vault-apply-existing', '이번 저장보다 먼저 볼트에 넣은 노트에는 이 세트가 적용되지 않았어요.', () => applyToExisting(4, j.mask_rule_set)); more.go.disabled = locked(); box.append(more.row); }
    if (j.published?.length) { const more = n('details', undefined, 'of-vault-more'); more.append(n('summary', '저장한 노트 보기')); const canOpen = j.state === 'finished' && j.id && !S.jobNote && j.obsidian?.openable;
      j.published.slice(0, 500).forEach((x, i) => { const line = n('p'); line.append(n('span', x.note + (x.notes?.length > 1 ? ' · 노트 ' + x.notes.length + '개로 나눠 저장' : '') + (x.attachments?.length ? ' · 첨부 ' + x.attachments.length + '개' : '') + (x.masked ? ' · 가린 곳 ' + maskedCount(x.masked) + '개' : '')));
        if (canOpen) { const o = btn('열기', () => openObsidian(j.id, i), 'of-vault-note-open'); o.title = 'Obsidian에서 이 노트 열기'; o.setAttribute('aria-label', 'Obsidian에서 열기: ' + x.note); line.append(o); }
        more.append(line); }); box.append(more); }
    if (j.failed?.length) { const fail = n('div', undefined, 'of-vault-failed'); fail.id = 'of-vault-failed'; fail.append(n('p', '저장하지 못한 문서 ' + j.failed.length + '개')); for (const x of j.failed) fail.append(n('small', shownRel(x) + ' · ' + failureText(x.error, x.reason))); box.append(fail); }
    if (!jobActive() && j.failed_folder) { const f = j.failed_folder, kept = n('p', '변환하지 못한 문서 ' + f.listed + '개의 이유 목록' + (f.copied ? '과 원본 사본 ' + f.copied + '개를' : '을') + ' 볼트 폴더의 ‘' + f.folder + '’에 모았어요.'
      + (f.earlier ? ' 전에 모아 둔 원본 ' + f.earlier + '개는 다시 복사하지 않고 목록에 위치만 적었어요.' : '')
      + (f.not_copied ? ' 사본을 만들지 못한 문서가 ' + f.not_copied + '개 있어요' + (f.no_space ? '(볼트 디스크에 남은 공간 부족 등)' : '') + '. 문서마다 이유를 목록에 적었어요.' : '')); kept.id = 'of-vault-failed-folder';
      const open = btn('폴더 열기', () => openFailedFolder(j.id)); open.id = 'of-vault-failed-folder-open'; box.append(kept, open); }
    if (!jobActive() && j.failed_folder_error) { const bad = n('p', '변환하지 못한 문서를 볼트에 모으지 못했어요. 저장 결과는 그대로예요. (원인 코드: ' + j.failed_folder_error + ')', 'of-vault-warn'); bad.id = 'of-vault-failed-folder-error'; box.append(bad); }
    if (j.state === 'finished') box.append(n('p', '다음에 미리보기를 다시 만들면 방금 저장한 문서는 ‘이미 있음’으로 나옵니다.'));
    // 저장이 끝난 뒤 이어서 할 일(2026-12-03): 다른 탭·⑤로 가는 길만 보인다. 누른다고 바뀌는 파일은 없다.
    if (j.state === 'finished') {
      const nextRow = n('div', undefined, 'of-vault-after'), toMask = btn('② 개인정보 가리기로', () => goTab('mask')), toTidy = btn('흩어진 그림·첨부 모으기', () => goCard(5));
      // [볼트 폴더 열기]·[Obsidian에서 열기]는 서버가 아는 저장 기록(job_id)으로 연다. Obsidian 버튼은 서버가 '열 수 있다'고 한 볼트일 때만 보인다.
      const openVault = j.id && !S.jobNote ? btn('볼트 폴더 열기', () => openTargetFolder(j.id)) : null; if (openVault) openVault.id = 'of-vault-after-open';
      const later = j.obsidian?.reason === 'not_registered';   // Obsidian이 아직 모르는 볼트: 버튼은 두되 강조하지 않는다(누를 때 서버가 다시 확인한다)
      const openObs = j.id && !S.jobNote && (j.obsidian?.openable || later) ? btn('Obsidian에서 열기', () => openObsidian(j.id), later ? undefined : 'of-primary') : null; if (openObs) openObs.id = 'of-vault-after-obsidian';
      nextRow.id = 'of-vault-after'; toMask.id = 'of-vault-after-mask'; toTidy.id = 'of-vault-after-tidy'; nextRow.setAttribute('role', 'group'); nextRow.setAttribute('aria-label', '이어서 할 수 있는 일');
      nextRow.append(n('small', '이어서 할 수 있어요:'), ...(openObs ? [openObs] : []), ...(openVault ? [openVault] : []), toMask, toTidy); box.append(nextRow);
      if (j.id && !S.jobNote && j.obsidian && !j.obsidian.openable && j.obsidian.reason === 'not_registered') { const hint = n('small', OBSIDIAN_HINT, 'of-step-hint'); hint.id = 'of-vault-after-obsidian-hint'; box.append(hint); }
      if (j.id && !S.jobNote && j.obsidian && !j.obsidian.openable && j.obsidian.reason === 'outside_vault') { const hint = n('small', OBSIDIAN_OUTSIDE_HINT, 'of-step-hint'); hint.id = 'of-vault-after-obsidian-outside'; box.append(hint); }
    }
    if (j.state === 'stopped' && j.stop_reason && !j.stop_requested) { const why = n('p', stopReasonText(j.stop_reason, !!j.failed?.length) + (S.auto.gaveUp ? ' 한 개도 저장하지 못한 멈춤이 연달아 ' + AUTO_DRY_LIMIT + '번이어서 자동으로 잇지 않았어요.' : ''), 'of-vault-warn'); why.id = 'of-vault-stop-reason'; box.append(why); }
    if (j.state === 'stopped') box.append(n('p', '아직 저장하지 않은 문서 ' + (j.remaining || 0) + '개'), resumeButton(), resumeHint());
    if (S.jobNote) { box.append(n('p', S.jobNote)); const again = btn('진행 상황 다시 확인', recheckJob); again.id = 'of-vault-job-recheck'; box.append(again); }
    jobBox.append(box);
  }
  // 변환하면서 가리기 결과: 세트 이름·가린 곳 합계·건너뛴 종류. 가린 자리는 각 노트 머리말의 ‘가린곳’에도 적혀 있다.
  const maskedCount = m => Object.values(m || {}).reduce((a, v) => a + (Number(v) || 0), 0);
  function maskedLine(j) {
    const total = typeof j.masked_total === 'number' ? j.masked_total : (j.published || []).reduce((a, x) => a + maskedCount(x.masked), 0);
    const skipped = kindOrder(j.mask_skipped_kinds || []).map(kindLabel);
    return '‘' + j.mask_rule_set.name + '’ 세트로 가린 곳 ' + total + '개 · 어디를 가렸는지는 각 노트 머리말의 ‘가린곳’에 적혀 있어요' + (skipped.length ? ' · 건너뛴 종류: ' + skipped.join(' · ') : '');
  }
  function resumeButton() { const b = btn('이어하기', () => resume(), 'of-primary'); b.id = 'of-vault-resume'; b.disabled = locked(); return b; }
  const resumeHint = () => n('small', '누르면 [이어하기] 창이 떠요. 미리보기를 새로 만든 뒤 그 창에서 남은 문서를 한 번에 저장해요. 이미 MD로 바꾼 문서는 다시 바꾸지 않고, 이미 저장한 노트는 ‘이미 있음’으로 건너뛰어요.', 'of-step-hint');
  // 앱을 다시 켰을 때: 서버에 남은 마지막 작업 기록으로 멈춘 저장을 알려 준다.
  function paintLast() {
    lastBox.replaceChildren(); const l = S.last; lastBox.hidden = !l || !!S.job;
    if (lastBox.hidden) return;
    lastBox.append(n('strong', JOB_STATE[l.state] || l.state),
      n('p', '원본: ' + (l.source_root_display || l.source_root)), n('p', '볼트: ' + l.target_root),
      n('p', l.state === 'stopped' ? '볼트에 저장한 노트 ' + (l.published || 0) + '개 · 아직 저장하지 않은 문서 ' + (l.remaining || 0) + '개' : '고른 문서 ' + (l.total || 0) + '개 중 저장이 끝나기 전에 앱이 꺼졌어요.'),
      ...(l.mask_rule_set && typeof l.masked === 'number' ? [n('p', '‘' + l.mask_rule_set.name + '’ 세트로 가린 곳 ' + l.masked + '개')] : []),
      resumeButton(), resumeHint());
  }
  // [고치기]/[접기]: 끝난 카드를 다시 열거나, 다시 연 카드를 접어 지금 단계로 돌아간다. 다음 단계로 가는 동작(미리보기 만들기·저장 시작·다른 짝)이 저절로 접는다.
  // 작업 중에는 [보기]/[접기]: 펼쳐 보기만 한다(S.viewing). 작업이 끝나면 저절로 접힌다.
  function toggleFix(k) {
    if (k === 5) S.tidyOpen = !S.tidyOpen;
    else if (locked()) S.viewing = S.viewing === k ? 0 : k;
    else if (cards[k].card.dataset.state === 'later') S.peek = S.peek === k ? 0 : k;
    else S.fixing = S.fixing === k ? 0 : k;
    render();
  }
  // 아직 차례가 아닌 카드가 접혀 있을 때 머리 줄에 보이는 한 줄(무엇을 하는 칸인지).
  const LATER_SUMS = {2:'폴더를 고르면 자동으로 맞춰요', 3:'폴더를 고르면 자동으로 만들어요', 4:'미리보기에서 고른 문서를 넣어요'};
  function paintCards() {
    const current = S.job || (S.last && !S.opened) ? 4 : ready() ? 3 : S.preview || S.previewNote ? 3 : S.opened ? 2 : 1;
    const alerts = new Set([1, 2, 3, 4].filter(k => S.notes[k]?.tone === 'bad'));
    if (!locked()) S.viewing = 0;
    const picked = chosen(), next = nextAction({locked:locked(), job:!!S.job, stopped:S.job?.state === 'stopped', last:!!S.last, opened:!!S.opened, source:S.source, target:S.target, ready:!!ready(), total:picked.selected.length + picked.new_versions.length});
    // 다음에 누를 버튼이 든 카드는 차례가 아니어도 펼쳐 둔다(③의 [미리보기 만들기], ④의 저장 버튼·[이어하기]).
    // 저장 진행·결과나 지난번 멈춘 저장이 있으면 앞 카드를 고치는 동안에도 ④를 접지 않는다.
    const keep = new Set(next === 'preview' ? [3] : next === 'start' || next === 'resume' || S.job || S.last ? [4] : []);
    const undone = !S.job && S.last && !S.opened ? new Set([1, 2, 3].filter(k => k > 1 || !(S.source && S.target))) : null;
    const states = cardStates(current, S.fixing, locked(), alerts, S.viewing, keep, S.peek, undone);
    // 안의 체크·버튼은 [보기] 때와 같이 잠긴다(locked 기준). 좁은 창(한 칸)과 창 크기를 모르는 곳에서는 예전처럼 접힌다.
    pinPreview(states, !!twoColumns?.matches, jobActive(), !!ready());
    // ③이 접히는 순간 [크게 보기]가 켜져 있으면 함께 닫는다: 숨은 목록이 화면 스크롤을 잠근 채 남지 않게.
    if (!states[2].open && expander?.expanded()) expander.collapse();
    S.stepNow = {now:(states.find(s => s.state === 'now') || {k:current}).k, done:states.filter(s => s.state === 'done').map(s => s.k)};
    for (const s of states) {
      const c = cards[s.k];
      // 방금 끝난 카드의 ✓만 한 번 톡 튄다(처음 그릴 때와 이미 끝나 있던 카드는 그대로). 움직임 줄이기를 켠 맥에서는 CSS가 끈다.
      if (s.state !== 'done') delete c.num.dataset.justDone; else if (S.cardsPainted && c.card.dataset.state !== 'done') { c.num.dataset.justDone = 'true'; c.num.onanimationend = () => { delete c.num.dataset.justDone; }; }
      c.card.dataset.state = s.state; c.body.hidden = !s.open; c.num.textContent = s.state === 'done' ? '✓' : String(s.k);
      c.fix.hidden = !(s.fix || s.back || s.view || s.peek); c.fix.textContent = s.back || s.seen || s.peeked ? '접기' : s.view || s.peek ? '보기' : '고치기';
      if (s.pinned) c.fix.hidden = true;   // 이미 펼쳐 둔 칸에는 [보기]/[접기]가 필요 없다
      c.viewNote.hidden = !s.seen; c.fix.setAttribute('aria-expanded', String(s.open)); c.fix.setAttribute('aria-controls', c.body.id);
      if (s.state === 'later' && !c.sum.textContent) c.sum.textContent = LATER_SUMS[s.k] || '';
    }
    S.cardsPainted = true;
    // ⑤ 볼트 정리하기는 저장과 따로 쓰는 칸이라 숨기지 않고 접어 둔다: [보기]로 펼치고, 정리 미리보기·진행·결과·안내가 있으면 펼쳐 둔다.
    const five = cards[5], fiveOpen = S.tidyOpen || !!S.tidy || !!S.tidyJob || !!S.tidyResult || !!S.notes[5] || !!S.follow || !!S.followJob || !!S.followNote;
    five.card.dataset.state = S.tidy ? 'now' : 'later'; five.body.hidden = !fiveOpen;
    five.fix.hidden = fiveOpen && !S.tidyOpen; five.fix.textContent = fiveOpen ? '접기' : '보기'; five.fix.setAttribute('aria-expanded', String(fiveOpen)); five.fix.setAttribute('aria-controls', five.body.id);
    if (!five.sum.textContent) five.sum.textContent = '저장과 따로 쓸 수 있어요';
    for (const [key, button] of [['pick-source', pickSource], ['pick-target', pickTarget], ['open', openPreviewButton], ['preview', previewButton], ['start', startButton], ['resume', $('of-vault-resume')]]) {
      if (!button) continue;
      if (key === next) button.dataset.vaultNext = 'true'; else delete button.dataset.vaultNext;
    }
    S.stepNow.next = next;
    if (S.dragging) cards[1].body.hidden = false;
    saveSetQuick.hidden = !cards[1].body.hidden || saveSetQuick.dataset.unsaved !== 'true';
    cards[1].sum.textContent = S.opened ? '폴더 2개 열림' : [S.source, S.target].filter(Boolean).length + ' / 2 고름';
    paintDocks();
  }
  function render() {
    pickSource.disabled = pickTarget.disabled = locked();
    openPreviewButton.disabled = locked() || !S.source || !S.target;
    openStop.hidden = !(S.busy === 'open' && S.openId); openStop.disabled = !!S.openStopping;
    paintStep1(); paintFolders(); paintStep3(); paintStart(); paintJob(); paintLast(); paintTidy(); paintFollow(); paintCards();
    for (const k of [1, 2, 3, 4, 5]) paintNote(k);
    if (S.resumeBox?.phase === 'preparing' && !S.resumeBox.quiet) paintResumeBox();
    panel.setAttribute('aria-busy', String(!!S.busy || jobActive()));
    d.dispatchEvent(new CustomEvent('omniforge:vault-sync-status', {detail:{job:S.job, last:S.job ? null : S.last}}));
    publishStep();
  }
  // 상단 "지금 하는 일" 한 줄(ux_shell.js)에 ① 안의 위치를 알린다(2026-11-15). 카드 단계·끝난 카드·③ 미리보기와 ⑤ 정리 미리보기의 진행·다음에 누를 버튼.
  // 바뀌었을 때만 보낸다. 이 화면이 이미 그린 값만 옮기고, 새로 묻거나 시작하는 일은 없다.
  const NEXT_LABELS = {'pick-source':'원본 폴더 고르기', 'pick-target':'볼트 폴더 고르기', open:'이 폴더로 미리보기', preview:'미리보기 만들기', start:'볼트에 저장', resume:'이어하기'};
  let publishedStep = '';
  function publishStep() {
    const st = S.stepNow || {now:1, done:[], next:''}, tidy = S.tidyJob, p = S.preview;
    const detail = {step:tidy ? 5 : st.now, done:st.done, opened:!!S.opened,
      preview:p?.state === 'running' || S.busy === 'preview' ? {done:Number(p?.done) || 0, total:Number(p?.total) || 0, stopping:!!S.previewStopping, stoppable:p?.state === 'running' && !!p.id} : null,
      tidy:tidy ? {phase:tidy.phase || 'walk', done:Number(tidy.done) || 0, total:Number(tidy.total) || 0, stopping:!!tidy.stopping} : null,
      next:st.next ? {key:st.next, label:NEXT_LABELS[st.next] || ''} : null};
    const key = JSON.stringify(detail); if (key === publishedStep) return; publishedStep = key;
    d.dispatchEvent(new CustomEvent('omniforge:vault-sync-step', {detail}));
  }
  // 상단 줄의 [다음] 버튼: 지금 빛나는 그 버튼을 그대로 누른다(같은 검사).
  // 저장만은 다르다: 상단 버튼에는 개수가 없고 목록이 안 보이는 자리에서도 눌리므로 확인창을 거친다.
  function pressNext() {
    const next = S.stepNow?.next; if (!next || locked()) return;
    if (next === 'start') { if (!startButton.disabled) confirmStart(); return; }
    const button = {'pick-source':pickSource, 'pick-target':pickTarget, open:openPreviewButton, preview:previewButton, start:startButton, resume:$('of-vault-resume')}[next];
    if (!button || button.disabled) return; button.scrollIntoView?.({behavior:'smooth', block:'center'}); button.click();
  }
  function goStep(k) {
    goCard(k);
  }
  // 문서 변환과 볼트 저장은 같은 변환기를 써서 동시에 돌지 않는다. 문서 변환 쪽이 이미 보내는 상태만 듣는다(새 폴링 없음).
  const conversionSeen = active => { if (S.otherConversion === active) return; S.otherConversion = active; paintStart(); };
  d.addEventListener('omniforge:workspace-status', e => { if (e.detail && 'queue' in e.detail) conversionSeen(!!e.detail.queue?.worker_active); });
  d.addEventListener('omniforge:queue-status', e => conversionSeen(!!e.detail?.worker_active));

  // 이 탭에는 공통 ‘이 탭 초기화’가 연결돼 있지 않다: 누르면 아무 일도 안 하는 버튼을 쓰지 못하게 해 둔다.
  const reset = $('of-screen-reset');
  d.addEventListener('omniforge:tab-changed', e => {
    const tab = e.detail?.tab, previous = e.detail?.previous;
    if (reset) { if (tab === 'vault') { reset.disabled = true; reset.title = '이 탭은 [다른 원본 폴더 고르기]로 새로 시작해요.'; } else if (previous === 'vault') { reset.disabled = false; reset.title = ''; } }
    if (tab === 'vault') render();
  });
  twoColumns?.addEventListener?.('change', () => render());   // 창이 넓어지거나 좁아지면 ③의 펼침을 다시 정한다
  foldHints(); render();
  // 처음 열 때 한 번: 진행 중인 저장이 있으면 다시 따라가고, 멈춘 저장이 있으면 [이어하기]를 보여 준다.
  (async () => {
    try {
      const seen = await api('recent', {}); if (seen?.failure_limits) S.limits = seen.failure_limits;
      const last = seen?.last_job;
      const done = seen?.last_finished; if (done && typeof done.job_id === 'string' && !(last?.live && last.job) && !S.job && !S.busy && !S.opened) { S.done = done; render(); }
      if (last && !S.job && !S.busy && !S.source && !S.target) {
        if (last.source_root_display) S.shown = {[last.source_root + '\u0000' + last.target_root]:last.source_root_display};
        if (last.live && last.job) { S.source = last.source_root; S.target = last.target_root; S.job = last.job; render(); pollJob(S.epoch, ++S.poll); }
        else if (['stopped', 'interrupted'].includes(last.state)) { S.last = last; render(); }
      }
    } catch (_) { /* 기록을 못 읽어도 탭은 그대로 쓸 수 있다 */ }
    // 그다음 자주 쓰는 짝·최근 짝을 읽고, 따라갈 작업이 없으면 지난번 짝을 채워 둔다(열지는 않는다: 큰 폴더를 말없이 훑지 않게 [이 폴더로 미리보기]는 사용자가 누른다).
    await loadPairs();
    const first = S.pairs.recent[0];
    if (first && !first.missing && !S.job && !S.last && !S.busy && !S.source && !S.target) { S.source = first.source; S.target = first.target; say(1, '지난번에 쓴 폴더를 채워 두었어요. 그대로 하려면 [이 폴더로 미리보기]를 누르세요.'); render(); }
  })();
  window.OmniForgeVaultSync = Object.freeze({readable, failureText, failureAdvice, state:() => S, stop:() => stopJob(), resume:() => resume(),
    go:k => goStep(Number(k)), next:() => pressNext(), tidyCancel:() => tidyCancel(), previewCancel:() => previewCancel(),
    drop:Object.freeze({allowed:() => !locked(), epoch:() => S.epoch, hover:(active, point) => dropHover(active, point), where:point => dropWhere(point), folder:(path, point) => dropFolder(path, point)}),
    pairs:Object.freeze({folderName, pairLabel, cleanPairs, visibleRecent}), model:Object.freeze({cardStates, pinPreview, nextAction, splitFailed, failureAdvice})});
})();
