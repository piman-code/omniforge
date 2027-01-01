/* Local note operations: all candidates and diffs are produced by authenticated APIs. */
(()=>{'use strict';
const $=id=>document.getElementById(id),w=window.OmniForgeWorkspaceTools,root=$('of-draft');if(!w||!root)return;
const n=(tag,text,cls)=>{const el=document.createElement(tag);if(text!==undefined)el.textContent=String(text);if(cls)el.className=cls;return el;};
const button=(text,fn)=>{const el=n('button',text);el.type='button';el.onclick=fn;return el;};
const field=(label,control)=>{const el=n('label',undefined,'of-tools-field');el.append(n('span',label),control);return el;};
const help=(summary,text)=>{const el=n('details',undefined,'of-note-help');el.append(n('summary',summary),n('p',text));return el;};
const check=(id,text,checked=false)=>{const box=n('label',undefined,'of-tools-check'),input=n('input');input.type='checkbox';input.id=id;input.checked=checked;box.append(input,n('span',text));return{box,input};};
const operationMessages={AI_ANSWER_FORMAT:'약속한 형식의 답이 아니에요. AI의 답에서 JSON 부분만 그대로 붙여 넣어 주세요. 후보는 바꾸지 않았어요.',AI_ANSWER_OTHER_SCAN:'다른 검사에서 만든 요청문의 답이에요. 지금 화면에서 요청문을 다시 만들어 AI에게 물어 주세요. 후보는 바꾸지 않았어요.',AI_ANSWER_LIMIT:'답이 너무 길거나 추천이 2,000개를 넘어요. 더 적게 추천해 달라고 한 뒤 다시 붙여 넣어 주세요. 후보는 바꾸지 않았어요.',PROMPT_LIMIT:'요청문이 너무 커요. 더 작은 하위 폴더에서 연결 후보를 다시 찾아 주세요.',GRADES_CHANGED:'폴더 등급이 바뀌었어요. 바뀐 등급으로 연결 후보를 다시 찾아 주세요. 파일은 바꾸지 않았어요.',GRADES_RESCAN_REQUIRED:'등급 기능 전에 만든 후보라 적용하지 않았어요. 연결 후보를 다시 찾아 주세요.',PREVIEW_UNDONE:'이 미리보기로 적용한 작업은 되돌렸어요. 같은 미리보기로 다시 적용하지 않아요. [미리보기 다시 만들기]로 새로 확인하세요.',CONFIRMATION_REQUIRED:'확인 버튼을 한 번 더 눌러야 진행해요. 아직 아무것도 바꾸지 않았어요.',TREE_FILE_APP_LINKED:'이 폴더에는 이전 버전 앱이 만든 MD 사본이 있어요. 그 사본이 앱 내부 기록과 연결된 채 남아 있어 원본 적용을 멈췄어요. 아래 [이전 사본 연결 풀기]로 연결만 정리할 수 있어요(노트 파일 내용은 그대로예요).',DEPENDENCY_ROOT_NOT_ANCESTOR:'첨부 기준 폴더가 정리할 폴더를 품고 있지 않아요. 첨부 기준 폴더를 이 폴더로 맞추거나, 이 폴더의 상위 폴더로 다시 고르세요.',DISK_SPACE_LOW:'디스크 여유 공간이 부족해 멈췄어요. 공간을 비운 뒤 다시 하세요. 원본은 그대로예요.',DISMISS_CONFIRMATION_REQUIRED:'닫기 전에 확인을 눌러 주세요.',ENCODING_UNSUPPORTED:'UTF-8이 아닌 노트가 있어 읽지 못했어요. 그 노트를 UTF-8로 저장한 뒤 다시 찾으세요.',IO_ERROR:'파일을 읽거나 쓰지 못했어요. 디스크 연결과 접근 권한을 확인한 뒤 다시 하세요. 원본은 그대로예요.',MANAGED_SCOPE_REOPEN_REQUIRED:'이 폴더는 접근 허용을 다시 받아야 해요. 폴더를 다시 고른 뒤 이어서 하세요.',NAME_COLLISION:'같은 이름의 파일이 이미 있어 덮어쓰지 않았어요. 저장 위치나 이름을 바꿔 다시 하세요.',PATH_INVALID:'경로를 확인할 수 없어요. 폴더를 다시 고르세요.',RECOVERY_NOT_FOUND:'그 되돌리기 기록을 찾지 못했어요. 되돌리기 기록 목록을 다시 확인하세요.',RECOVERY_UNAVAILABLE:'백업 없이 적용한 작업이라 되돌릴 수 없어요.',REFERENCE_LIMIT:'한 노트 안의 링크·첨부가 너무 많아 끝까지 확인하지 못했어요. 더 작은 하위 폴더로 나눠 다시 찾으세요.',REPORT_NAME_COLLISION:'같은 이름의 보고서 파일이 이미 있어 덮어쓰지 않았어요. 저장 위치를 바꿔 다시 하세요.',RESUME_REBASE_REQUIRED:'멈춘 뒤 원본이 바뀌어 그대로 이어 갈 수 없어요. 미리보기를 새로 만들어 확인하세요.',SOURCE_SYMLINK:'폴더 안에 바로가기(심볼릭 링크) 노트가 있어 건너뛰었어요. 실제 파일로 바꾸거나 다른 폴더를 고르세요.',SOURCE_TYPE_INVALID:'일반 파일이 아닌 항목이 있어 건너뛰었어요. 폴더 안 항목을 확인하세요.',TEXT_INVALID:'읽을 수 없는 글자가 든 노트가 있어 건너뛰었어요. 그 노트를 확인한 뒤 다시 찾으세요.',DISMISS_RECOVERABLE:'이 작업은 아직 마무리하거나 되돌릴 수 있어 닫지 않았어요. 안내 카드에서 먼저 고르세요.',DISMISS_CHECK_UNCONFIRMED:'보관 폴더를 읽지 못해 닫지 않았어요. 디스크 연결을 확인한 뒤 [보관 상태 다시 확인]을 누르세요.',DISMISS_NOT_ALLOWED:'실행 중이거나 끝난 작업은 닫을 수 없어요.',CANCELLED:'적용을 중단했습니다. 처리한 파일을 보존하고 이어서 적용할 수 있습니다.',COMMIT_IN_PROGRESS:'검증된 결과를 마지막으로 확정하고 있습니다. 이 짧은 구간에서는 중단할 수 없습니다. 완료 상태를 확인하세요.',JOB_NOT_FOUND:'이어서 적용할 작업 기록을 찾지 못했습니다. 기존 파일은 변경하지 않습니다.',JOB_ALREADY_EXISTS:'이미 적용 기록이 있습니다. 중단·진행 작업 불러오기로 같은 작업을 확인하세요.',RESUME_NOT_ALLOWED:'현재 상태에서는 이어서 적용할 수 없습니다. 작업 기록과 보류 사유를 확인하세요.',WORKER_NOT_ACTIVE:'이미 작업이 멈췄거나 완료됐습니다. 최신 상태를 다시 확인하세요.',HIDDEN_MD_REFERENCE_UNVERIFIED:'숨김 폴더 안의 MD 연결을 검사하지 못해 경로 변경을 보류합니다. 연결 범위를 확인하고 처리 범위를 다시 선택하세요.',RECOVERY_BACKUP_CHANGED:'백업 내용이 바뀌어 자동 복구를 보류합니다. 현재 파일과 백업을 보존한 채 확인하세요.',TREE_ACL_UNSUPPORTED:'추가 접근 권한이 설정된 항목의 권한 보존을 지원하지 않아 경로 변경을 보류합니다.',TREE_METADATA_LIMIT:'파일 메타데이터가 검사 한도를 넘었습니다. 보존을 확인하지 못해 적용하지 않습니다.',REPLACE_CONFIRMATION_REQUIRED:'변경 경로·백업·대치 내용을 확인한 뒤 대치 확인을 선택하세요.',REPLACE_REQUIRES_COMPLETE_SCAN:'기존 위치 대치는 전체 검사를 마쳐야 합니다. 보류 문서를 해결한 뒤 새 미리보기로 검사하세요.',RECOVERY_CONFIRMATION_REQUIRED:'백업·대상 경로와 상태를 확인한 뒤 복구 실행 확인을 선택하세요.',PATH_MASK_STYLE_REQUIRED:'이 가림 모양은 파일명·하위 폴더명에 쓸 수 없습니다. 가림 모양을 다시 고르고 새 미리보기를 만드세요.',RECOVERY_REQUIRED:'이 미리보기의 대치 기록이 있습니다. 백업·복구 기록에서 상태를 확인한 뒤 이어서 처리하세요.',RECOVERY_RECORD_INVALID:'복구 기록을 확인할 수 없습니다. 현재 파일과 백업을 보존한 채 확인하세요.',RECOVERY_PARENT_CHANGED:'대치 또는 백업 부모 폴더가 바뀌었습니다. 자동 복구하지 않고 보류합니다.',RECOVERY_ROLLBACK_PENDING:'되돌리기가 시작된 기록입니다. 대치 마무리 대신 되돌리기 상태를 확인하세요.',BACKUP_PERMISSIONS_REQUIRED:'백업 폴더를 다른 사용자도 열 수 있게 되어 있어 원본에 적용하지 않았어요. 원본은 그대로예요. Finder에서 백업 폴더의 [정보 가져오기 → 공유 및 권한]을 나만 읽기/쓰기로 바꾼 뒤 다시 하거나, [사본으로 저장]을 고르세요.',TREE_SYMLINK_OR_SPECIAL:'폴더 안에 심볼릭 링크 또는 일반 파일이 아닌 항목이 있어 전체 경로 변경을 보류합니다.',TREE_DEVICE_UNSUPPORTED:'다른 저장 장치가 포함된 폴더는 전체 경로 변경을 지원하지 않습니다.',TREE_FILE_UNSUPPORTED:'일반 파일로 안전하게 확인할 수 없는 항목이 포함되어 보류합니다.',TREE_FILE_LIMIT:'폴더 안에 처리 크기 한도를 넘은 파일이 있습니다. 더 작은 범위를 선택하세요.',TREE_ENTRY_LIMIT:'폴더 안의 항목 수가 검사 한도를 넘었습니다. 더 작은 범위를 선택하세요.',TREE_BYTES_LIMIT:'전체 폴더가 처리 용량 한도를 넘었습니다. 더 작은 범위를 선택하세요.',RECOVERY_SOURCE_CHANGED:'대치 이후 원본이 바뀌었습니다. 현재 파일을 덮어쓰지 않고 복구를 보류합니다. 백업과 변경 파일을 보존한 채 확인하세요.',BACKUP_FAILED:'변경 전 백업을 확인하지 못했습니다. 대치를 완료로 처리하지 않습니다. 복구 기록을 확인하세요.',BACKUP_VOLUME_MISMATCH:'이 폴더는 백업 폴더와 다른 디스크(외장 디스크 등)에 있어 원본에 바로 적용할 수 없어요. 원본은 그대로예요. [사본으로 저장]을 고르세요.',REFERENCE_OUTSIDE_ANALYZED_SCOPE:'참조하는 MD가 현재 분석 범위 밖이거나 대상을 확인할 수 없습니다. 원본과 참조 문서를 함께 포함하는 공통 상위 폴더에서 다시 확인하세요.',REFERENCE_AMBIGUOUS:'같은 이름의 참조 대상이 여러 개입니다. 상대 경로로 대상을 구분한 뒤 다시 확인하세요.',PROVENANCE_QUEUE_LIMIT:'원본 출처 기록 수가 확인 한도를 넘었습니다. 출처를 확인하기 전에는 이름만으로 대응시키지 않습니다.',PUBLICATION_PENDING:'이 선택과 저장 위치로 진행 중이던 사본 기록이 있습니다. 선택·저장 위치를 바꾸지 말고 같은 작업의 저장 상태를 확인하세요.',PUBLICATION_UNCERTAIN:'사본 저장이 끝났는지 확인할 수 없습니다. 기존 생성 파일을 보존한 채 저장 상태를 확인하세요.',MAPPING_INVALID:'사용할 수 있는 보존 매핑 기록이 아닙니다. 매핑 목록을 다시 불러와 확인하세요.',MAPPING_CHANGED:'보존 매핑 기록이 바뀌었습니다. 원본·사본 대응을 다시 확인하기 전에는 적용하지 않습니다.',PREVIEW_INVALID:'유효한 미리보기 기록을 확인할 수 없습니다. 새 미리보기를 만드세요.',SELECTION_INVALID:'선택한 후보가 없거나 보류된 항목이 포함되어 있습니다. 선택 목록을 다시 확인하세요.',ATOMIC_PUBLICATION_UNAVAILABLE:'이 환경에서 기존 파일을 덮어쓰지 않는 사본 확정을 지원하지 않습니다. 저장하지 않고 보류합니다.',FIELDS_INVALID:'요청 항목을 확인할 수 없습니다. 화면을 다시 연 뒤 시도하세요.',OPTIONS_INVALID:'본문·파일명 처리 범위를 확인하고 미리보기를 다시 만드세요.',ACTION_INVALID:'지원하지 않는 노트 작업입니다. 화면을 다시 열어 주세요.',BUSY:'앞에서 시작한 노트 확인·적용이 기기에서 아직 끝나지 않았어요. 잠시 기다렸다가 다시 눌러 주세요.',PARTIAL_ACK_REQUIRED:'일부 문서 검사 실패 범위를 확인하고 부분 적용에 동의하세요.',PREVIEW_NOT_READY:'원본 검사가 아직 끝나지 않았습니다. 완료 후 후보를 확인하세요.',SOURCE_CHANGED:'원본이 바뀌었습니다. 새 미리보기로 다시 확인하세요.',ROOT_CHANGED:'원본 폴더가 바뀌었습니다. 폴더를 다시 선택하세요.',OUTPUT_CHANGED:'사본 저장 폴더가 바뀌었습니다. 경로를 다시 확인하세요.',ASSET_CHANGED:'첨부가 바뀌었습니다. 새 미리보기로 다시 확인하세요.',SELECTION_STALE:'선택 조합이 바뀌었습니다. 변경 전후를 다시 확인하세요.',PREVIEW_STALE:'검사 조건이 바뀌었습니다. 새 미리보기가 필요합니다.',PREVIEW_CHANGED:'미리보기 기록이 바뀌었습니다. 새 미리보기가 필요합니다.',OUTPUT_OVERLAP:'원본과 겹치지 않는 별도 사본 저장 폴더를 선택하세요.',MAPPING_ROOT_MISMATCH:'매핑의 사본 루트와 현재 B가 다릅니다. 해당 사본 폴더를 B로 선택하세요.',ALREADY_APPLIED:'이미 적용한 미리보기입니다. 이전 사본은 보존됩니다. 새 미리보기로 확인하세요.',REFERENCE_REVIEW_REQUIRED:'선택한 전후·참조 영향을 먼저 확인하세요.',FILE_LIMIT:'크기 한도를 넘는 파일이 있어 멈췄어요. 아무것도 바꾸지 않았어요. 범위를 줄여도 그 파일이 들어 있으면 같으니, 그 파일을 폴더 밖으로 옮기거나 작게 나눈 뒤 다시 하세요.',LARGE_NOTE_PATHS_UNVERIFIED:'64MB가 넘는 노트가 있어 이름을 바꾸지 않았어요. 그 노트 안의 링크를 고칠 수 없어 파일·폴더·첨부 이름을 바꾸면 링크가 끊겨요. 아무것도 바꾸지 않았어요. [파일명]·[폴더명]·[첨부 파일 이름]을 끄고 본문만 적용하면 나머지 노트는 바꿀 수 있어요.',DOCUMENT_LIMIT:'사본 저장은 한 번에 노트 1,000개까지 담을 수 있어요. 하위 폴더를 골라 다시 확인하거나 원본에 적용을 고르세요.',TRANSACTION_RECORD_LIMIT:'이름·링크를 바꿀 항목의 되돌리기 기록이 너무 커서 이 묶음은 적용하지 않았어요. 앞 묶음까지는 적용돼 있고 링크도 그대로예요. [첨부 파일 이름]을 끄고 다시 미리보기를 만들어 이름은 나눠 적용하세요.',PATH_BATCH_LIMIT:'이름이 바뀌는 파일·폴더와 그 링크를 고칠 노트가 합쳐서 20,000개를 넘어요. 링크가 끊기지 않게 한 번에 바꿔야 해서 이대로는 적용하지 않았어요. [첨부 파일 이름]을 끄거나 [본문]만 먼저 적용한 뒤 이름을 따로 적용하세요.',RECOVERY_LATER_BATCH_APPLIED:'나눠 적용한 작업은 나중 묶음부터 되돌려요. 목록에서 더 나중 묶음을 먼저 되돌린 뒤 다시 누르세요.',TOTAL_BYTES_LIMIT:'전체 문서 크기 한도입니다. 더 작은 범위에서 다시 확인하세요.',CANDIDATE_LIMIT:'후보 수 한도입니다. 하위 폴더를 선택해 다시 확인하세요.',ASSET_BYTES_LIMIT:'첨부 크기 한도입니다. 더 작은 범위에서 다시 확인하세요.'};
const readable=e=>{const text=readableText(e);return globalThis.OmniForgeUxShell?.seen?.(e,text)??text;},readableText=e=>{const code=String(e?.code||e?.message||'');if(['MD_BATCH_ASSET_OUTSIDE_ROOT','MD_BATCH_CANCELLED','NATIVE_FOLDER_PICKER_CANCELLED'].includes(code))return w.readable(e);const known=code==='FILE_NOT_FOUND'?'원본 또는 참조 파일을 찾을 수 없습니다. 경로와 파일 보존 상태를 확인하고 다시 분석하세요.':Object.hasOwn(operationMessages,code.replace(/^NOTE_OPERATIONS_/,''))?operationMessages[code.replace(/^NOTE_OPERATIONS_/,'')]:'';return known||w.readable(e)+(code&&/^[A-Z][A-Z0-9_]+$/.test(code)?' · '+code:'');};
const reasonLabels={OUTSIDE_DEPENDENCY_ROOT:'선택한 첨부 기준 폴더 밖',ABSOLUTE_PATH:'이 맥의 전체 경로로 적힌 링크 · 그대로 둠',FOLDER_LINK:'폴더를 가리키는 링크 · 그대로 둠',folder_matches:'하위 폴더명에서 선택 규칙 일치',attachment_matches:'첨부 파일 이름에서 선택 규칙 일치',attachment_links_updated:'첨부를 가리키는 링크도 함께 변경',ATTACHMENT_LINK_UNVERIFIED:'링크의 글자 표기가 파일 이름과 달라 이름 변경 보류',tree_paths_updated:'선택한 폴더·파일의 전체 상대 경로 반영',EMPTY_NAME:'이름을 바꾼 뒤 파일명이 비거나 . 또는 ..가 되어 보류합니다.',PATH_CHARACTER:'경로 구분자·제어 문자 또는 위키링크 예약 문자 [ ] # |가 이름에 있어 보류합니다.',NAME_LIMIT:'바뀐 파일명이 길이 한도를 넘어 보류합니다.',HIDDEN_OR_SPACED_NAME:'숨김 파일명 또는 앞뒤 공백이 있는 이름은 보류합니다.',RESERVED_NAME:'운영체제 예약 이름 또는 끝에 점이 있는 이름은 보류합니다.',ALREADY_APPLIED:'같은 링크를 이미 사본에 적용한 기록이 있어 중복 제외합니다.',MD_DOCUMENT_LIMIT:'문서 수 한도 · 더 작은 하위 폴더에서 다시 분석',MD_SIZE_LIMIT:'개별 문서 크기 한도 · 원본 보존',MD_TOTAL_BYTES_LIMIT:'전체 문서 크기 한도 · 더 작은 범위에서 다시 분석',MD_ENCODING_UNSUPPORTED:'지원하지 않는 텍스트 인코딩 · 보류',MD_TEXT_INVALID:'텍스트로 읽을 수 없는 내용 · 보류',MAPPING_RECORD_MISSING:'보존 매핑에 원본 대응 기록 없음 · 이름 역추정 없이 보류',MAPPING_AMBIGUOUS:'매핑이 여러 대상에 대응 · 충돌 확인 필요',MAPPING_STALE:'원본·사본 또는 루트가 바뀜 · 매핑 재확인 필요',MAPPING_SOURCE_MISMATCH:'원본 출처 근거가 현재 A와 맞지 않음 · 보류',LOCAL_MAPPING_VERIFIED:'로컬 매핑·원본 출처 대응 확인 · 변환 품질은 별도',same_folder_heading:'같은 폴더·겹치는 목차 근거',existing_link:'상대 노트의 기존 링크 근거',ai_suggestion:'AI 추천 · 제목과 목차만 보고 고름',image_link_repair:'끊긴 그림 링크 고치기 · 같은 이름 폴더에 그림이 있음',parent_guidance_new:'상위 폴더에 새 안내 노트 사본',parent_guidance:'기존 상위 안내 노트 연결',filename_matches:'파일명에서 선택 규칙 일치',body_matches:'본문 규칙 반영',NO_CHANGES:'변경 없음',REFERENCES_UPDATED:'선택 사본의 링크 경로 갱신',selected_copy_links_updated:'선택 사본 안의 링크 경로를 함께 갱신',INBOUND_ORIGINAL_UNCHANGED:'선택 범위 밖 원본의 들어오는 링크는 원본 경로 그대로 유지',DOCUMENT_NOT_CHECKED:'본문 검사 미완료 · 보류',EXISTING_LINK:'기존 링크 · 중복 제외',DUPLICATE_LINK:'기존 링크 · 중복 제외',DUPLICATE:'중복 제외',NAME_COLLISION:'바꾼 뒤 같은 폴더에 같은 이름이 생겨 보류합니다 · 덮어쓰지 않아요',OUTPUT_COLLISION:'기존 출력과 충돌 · 보류',INVALID_NAME:'사용할 수 없는 파일명 · 보류',NO_CHANGE:'변경 없음',SOURCE_CHANGED:'원본 변경 · 다시 확인 필요',SAME_FOLDER_HEADING:'같은 폴더·겹치는 목차 근거',SOURCE_SIZE_LIMIT:'문서 크기 한도 · 보류'};
const textReason=value=>Array.isArray(value)?value.map(textReason).join(' · '):value&&typeof value==='object'?[(value.path||value.from||''),textReason(value.reason||value.message||value.to||'')].filter(Boolean).join(' · '):reasonLabels[value]||String(value||'근거 확인 필요');
const noteName=x=>String(x||'').replace(/\.md$/i,''),G=window.OmniForgeGrades;
// Structure evidence kinds (server reasons grouped the way the step card shows them).
const LINK_KINDS={link:{label:'기존 링크 근거',reasons:['existing_link']},guide:{label:'상위 안내 노트',reasons:['parent_guidance','parent_guidance_new']},same:{label:'같은 제목만 겹침',reasons:['same_folder_heading']},repair:{label:'끊긴 그림 링크 고치기',reasons:['image_link_repair']},ai:{label:'AI 추천',reasons:['ai_suggestion']}};
const SAVING_PHASES=['preparing','staging','storing','copying','verifying','committing'];
const isCommitStop=job=>!!job&&!job.worker_active&&job.resume_allowed===true&&job.save_mode==='replace'&&job.phase==='committing';
const operationError=e=>/CHANGED|STALE|FINGERPRINT|MISMATCH|PREVIEW_NOT_FOUND/.test(String(e?.code||e?.message||''));
// A failed preview/review/apply is remembered for the step card; retry=false means check the recovery record before anything else.
const failureOf=(e,retry)=>({code:String(e?.code||e?.message||''),message:readable(e),retry:!!retry});
let operationBusy=0,recoveryBusy=false,recoveryLoaded=false,stepCards=null;
function publishBusy(delta){operationBusy+=delta;document.dispatchEvent(new CustomEvent('omniforge:note-operation-status',{detail:{busy:operationBusy>0}}));}
// The device runs these one at a time under its note lock. A request the screen stopped waiting for
// ([확인 멈추기]) keeps that lock until it ends, so every one is counted until its answer arrives.
const LOCKED=new Set(['notes/rename-preview','notes/review','notes/apply','notes/start-apply','notes/resume','notes/recovery-list','notes/recover','notes/recovery-check','notes/job-dismiss','notes/structure-preview','notes/legacy-copy-links','notes/mappings','notes/structure-start','notes/structure-start-apply','notes/structure-resume']);
const LOCK_WAIT='앞 작업을 기기에서 마무리하는 중이에요 · 끝나면 바로 누를 수 있어요. 파일은 아직 바꾸지 않았어요.';
let lockHeld=0;const lockSyncs=new Set(),lockWaiters=[];
function api(action,body){if(!LOCKED.has(action))return w.api(action,body);let sent;try{sent=w.api(action,body);}catch(e){return Promise.reject(e);}lockHeld++;lockChanged();return sent.finally(()=>{lockHeld--;lockChanged();});}
// A screen that fails to redraw must not leave the count stuck or turn an answer into an error.
function lockChanged(){if(!lockHeld)for(const resolve of lockWaiters.splice(0))resolve();for(const sync of lockSyncs)try{sync();}catch(e){globalThis.console?.error?.(e);}}
const lockQuiet=()=>lockHeld?new Promise(resolve=>lockWaiters.push(resolve)):Promise.resolve();
function excludedAssets(target,value){
 const items=value.excluded_assets||[];if(!items.length&&!value.excluded_assets_report)return;
 const block=n('details',undefined,'of-note-help');block.open=true;block.append(n('summary','복사에서 제외한 외부 항목 '+(value.excluded_asset_count??items.length)+'개'),n('p','원문의 문장과 링크는 그대로 유지합니다. 제외한 첨부와 MD 문서는 복사하지 않아 사본에서 링크가 열리지 않을 수 있습니다.'));
 for(const item of items)block.append(n('p',[item.kind==='markdown'?'MD 문서':item.kind==='attachment'?'첨부':'종류 미확인',item.document||'',item.reference||'',item.reason?textReason(item.reason):''].filter(Boolean).join(' · ')));
 if(Number(value.excluded_asset_count)>items.length)block.append(n('p','목록 앞 '+items.length+'개 표시 · 전체 목록은 저장 결과의 제외 내역에서 확인할 수 있습니다.'));if(value.excluded_assets_report){const report=String(value.excluded_assets_report);block.append(n('p','제외 목록 저장 위치: '+(!report.startsWith('/')&&value.output_root?String(value.output_root).replace(/\/$/,'')+'/'+report:report)));}target.append(block);
}
function unresolvedReferences(target,value){
 const items=value.unresolved_references||[],count=Number(value.unresolved_reference_count??items.length);if(!count&&!value.unresolved_references_report)return;
 const block=n('details',undefined,'of-note-help of-note-unresolved');block.open=true;block.append(n('summary','선택한 폴더에서 대상을 확인하지 못한 기존 링크 '+count+'개'),n('p','원문의 문장과 링크는 그대로 보존합니다. 외부 첨부 제외와 별개이며, 선택한 폴더 밖에 대상이 있을 수 있습니다.'));
 for(const item of items)block.append(n('p',[item.document||'',item.reference||''].filter(Boolean).join(' · ')));
 if(count>items.length)block.append(n('p','목록 앞 '+items.length+'개 표시 · 전체 목록은 저장 결과의 기존 링크 확인 내역에서 확인할 수 있습니다.'));
 if(value.unresolved_references_report){const report=String(value.unresolved_references_report);block.append(n('p','기존 링크 확인 내역 저장 위치: '+(!report.startsWith('/')&&value.output_root?String(value.output_root).replace(/\/$/,'')+'/'+report:report)));}target.append(block);
}
// Notes over the per-note limit are skipped, never edited: listed by name and size, with what they may still hold.
function sizeSkipped(value,when,cls){
 const s=value?.size_skipped,count=Number(s?.count||0);if(!count)return [];
 const size=b=>(Number(b||0)/1048576).toFixed(1)+'MB',limit=Math.round(Number(s.limit_bytes||0)/1048576)+'MB',files=(s.files||[]).slice(0,50);
 const lead={before:'크기 한도('+limit+')를 넘는 노트 '+count+'개는 건너뛰어요 · 이 노트는 바꾸지 않아서 가릴 이름·바꿀 글자가 그대로 남아요. 나머지 노트는 그대로 적용해요.',
  none:'크기 한도('+limit+')를 넘는 노트 '+count+'개는 건너뛰었어요 · 바꾸지 않아서 가릴 이름·바꿀 글자가 그대로 남아 있어요.',
  replace:'크기 한도('+limit+')로 건너뛴 노트 '+count+'개 · 이 노트는 바꾸지 않았어요. 가릴 이름·바꿀 글자가 남아 있을 수 있어요.',
  copy:'크기 한도('+limit+')로 건너뛴 노트 '+count+'개 · 사본에 넣지 않았어요. 원본에는 가릴 이름·바꿀 글자가 남아 있을 수 있어요.'}[when];
 const more=n('details',undefined,'of-step-more of-size-skipped');more.append(n('summary',(when==='before'?'건너뛸':'건너뛴')+' 노트 '+count+'개 보기'),...files.map(f=>n('p',f.path+' · '+size(f.bytes))));
 if(count>files.length)more.append(n('p','앞 '+files.length+'개만 보여요.'));
 more.append(n('p','공유하기 전에 이 노트를 빼거나, '+limit+'보다 작게 나눈 뒤 다시 하세요.'));
 return [n('p',lead,cls),more];
}
function planUI({id,options,results,previewLabel,action,payload,contextKey,available=()=>'',onchange=()=>{},saveMode=()=>'copy',createBackup=()=>true,direct=()=>false}){
 const directPrivacy=id==='of-mask-name-plan';
 const isDirect=()=>directPrivacy||direct();
 let shownUnavailable='';const state={epoch:0,busy:false,plan:null,selected:new Set(),review:null,context:'',complete:false,checking:false,applyFailed:false,job:null,scanStatus:null,scanOffset:0,scanPageBusy:false,scanAll:false,scanExcluded:new Set(),scanSkipSame:true,scanSkip:new Set(['same']),recovery:null,check:null,parked:null,auto:false,noticeResult:null,read:null,run:null,runStep:0};
 const output=n('input');output.type='text';output.id=id+'-output';output.placeholder='사본을 만들 부모 폴더 전체 경로';
 const initialStatus='미리보기 전 · 원본 보존 · AI 사용/외부 전송 없음',status=n('p',initialStatus,'of-note-operation-state');status.id=id+'-state';status.setAttribute('role','status');status.setAttribute('aria-live','polite');
 const relink=n('div',undefined,'of-note-relink');relink.id=id+'-relink';relink.hidden=true;
 // A folder holding copies an earlier build left linked to app state: offer to release them, only after the user confirms.
 function offerRelink(e){relink.replaceChildren();relink.hidden=!String(e?.code||e?.message||'').includes('TREE_FILE_APP_LINKED');if(relink.hidden)return;const p=payload(),scope=p.job_id?{job_id:p.job_id}:{root:p.root},show=(...v)=>relink.replaceChildren(...v);
  const check=button('이전 사본 연결 풀기',async()=>{check.disabled=true;try{const found=await api('notes/legacy-copy-links',scope),count=found.app_linked.length;if(!count){show(n('p','풀어야 할 연결이 없어요. 미리보기를 다시 누르세요.'));return;}
   const ok=button('확인 · 연결 풀기',async()=>{ok.disabled=true;try{const done=await api('notes/legacy-copy-links',{...scope,release:true,confirm:true});show(n('p',done.released+'개 사본의 연결을 풀었어요. 노트 파일은 그대로예요. 이제 다시 적용해 보세요.'+(done.other_linked?' 앱이 만들지 않은 연결 '+done.other_linked+'개는 손대지 않았어요.':'')));}catch(x){show(n('p',readable(x)));ok.disabled=false;}});ok.id=id+'-relink-confirm';ok.classList.add('of-primary');
   show(n('p','이전 버전 앱이 만든 사본 '+count+'개: '+found.app_linked.slice(0,5).join(', ')+(count>5?' 외':'')+'. 노트 파일 내용·이름·위치는 그대로 두고 앱 내부 기록 쪽 연결만 정리해요.'),ok);}catch(x){show(n('p',readable(x)));check.disabled=false;}});check.id=id+'-relink-check';relink.append(check);}
 const list=n('div',undefined,'of-note-candidates'),diff=n('div',undefined,'of-note-diffs'),receipt=n('div',undefined,'of-note-receipt');list.id=id+'-candidates';diff.id=id+'-diff';receipt.id=id+'-receipt';
 const partial=check(id+'-partial','보류 문서를 제외한 검사 범위만 적용함을 확인했습니다.');partial.box.hidden=true;
 const confirmed=check(id+'-references',action==='notes/structure-preview'?'추가될 링크와 자세히 보기의 복사 제외 항목을 확인했습니다.':'선택한 변경 전후와 링크·첨부 영향을 확인했습니다.');
 const replaceConfirmed=check(id+'-replace-confirm','기존 위치의 본문·이름을 대치합니다. 변경 경로와 가리지 않는 첨부·숨김 파일의 영향을 확인했습니다.');replaceConfirmed.box.hidden=true;
 const prepare=button(previewLabel,()=>requestPreview()),review=button('선택 전후 · 링크·첨부 영향 확인',()=>requestReview()),apply=button('확인한 변경을 사본에 적용',()=>isDirect()?requestDirectApply():requestApply()),discard=button('미리보기 취소',()=>abandon()||invalidate('미리보기만 닫았습니다. 저장된 결과·백업은 변경하지 않습니다.'));
 prepare.id=id+'-preview';review.id=id+'-review';apply.id=id+'-apply';discard.id=id+'-discard';apply.classList.add('of-primary');
 const scanResumable=action==='notes/structure-preview',resumable=action==='notes/rename-preview',jobControls=n('div',undefined,'of-tools-row'),jobSummary=n('div',undefined,'of-note-receipt of-note-job-summary');jobSummary.id=id+'-job-summary';jobSummary.hidden=true;const scanPager=n('div',undefined,'of-structure-pager');scanPager.id=id+'-pager';scanPager.hidden=true;const kinds=n('div',undefined,'of-step-chips of-links-kinds');kinds.id=id+'-kinds';kinds.setAttribute('role','group');kinds.setAttribute('aria-label','근거 종류');
 const stop=button(scanResumable?'검사 멈추기':'적용 중단',()=>scanResumable?cancelScan():cancelApply()),resume=button(scanResumable?'이어서 검사':'이어서 적용',()=>scanResumable?resumeScan():resumeApply()),restore=button('중단·진행 작업 불러오기',()=>restoreApply());
 stop.id=id+'-stop';resume.id=id+'-resume';jobControls.id=id+'-job-controls';if(resumable)resume.classList.add('of-primary');restore.id=id+'-restore';jobControls.hidden=!(resumable||scanResumable);if(scanResumable)jobControls.append(stop,resume);jobControls.append(restore);
 // Rename jobs show one visible notice: current state, its 1-2 actions, and folded details.
 const notice=n('section',undefined,'of-note-job-notice'),noticeTitle=n('strong'),noticeText=n('p'),noticeStep=n('p',undefined,'of-note-job-step'),noticeBar=n('progress'),noticeActions=n('div',undefined,'of-note-job-actions'),noticeDetails=n('details',undefined,'of-note-help of-note-job-details');
 const noticeAck=check(id+'-recovery-ack','안내를 확인했습니다. 고른 작업을 실행합니다.'),rollbackJob=button('변경 전으로 되돌리기',()=>rollbackStoppedJob()),recheckJob=button('보관 상태 다시 확인',()=>loadJobRecord(true).then(()=>loadCheck(true))),dismissJob=button('이 작업 닫기',()=>dismissStoppedJob()),parkedOpen=button('멈춘 작업 보기',()=>restoreApply());
 notice.id=id+'-notice';notice.hidden=true;noticeTitle.id=id+'-notice-title';noticeTitle.setAttribute('role','status');noticeStep.id=id+'-notice-step';noticeBar.id=id+'-notice-progress';noticeBar.setAttribute('aria-label','적용 진행');rollbackJob.id=id+'-rollback';recheckJob.id=id+'-recovery-recheck';dismissJob.id=id+'-dismiss';parkedOpen.id=id+'-parked-open';noticeDetails.id=id+'-notice-details';
 if(resumable){noticeActions.append(resume,rollbackJob,stop,recheckJob,dismissJob,parkedOpen);noticeDetails.append(n('summary','자세히 보기'),jobSummary);notice.append(noticeTitle,noticeText,noticeStep,noticeBar,noticeAck.box,noticeActions,noticeDetails);const pane=$('of-results').closest?.('.of-result');if(pane)pane.prepend(notice);}
 noticeAck.input.onchange=()=>sync();
 const choose=button('사본 저장 폴더 고르기',async()=>{if(state.busy)return;state.busy=true;sync();try{const selected=await w.pickFolder();if(selected?.path){output.value=selected.path;outputChanged();}else status.textContent='폴더 선택을 취소했습니다. 이전 경로는 유지합니다.';}catch(e){status.textContent=readable(e);}finally{state.busy=false;sync();}});
 const instructions=help('원본 보존 · 새 사본 폴더에 저장','기존 파일·폴더를 덮어쓰거나 이동하지 않습니다. 선택 결과는 지정 폴더 안의 새 사본 폴더에 저장합니다.');
 const storage=n('div',undefined,'of-note-storage');storage.append(field(scanResumable?'사본 저장 위치':'사본 저장 위치 · 부모 폴더',output),choose);if(!scanResumable)storage.append(instructions);
 options.append(prepare);if(!scanResumable)options.append(storage);
 const pathBrowse=n('div',undefined,'of-mask-browse'),pathQuery=n('input'),pathKind=n('select'),pathBrowseCount=n('small');
 const pathKinds={name:'이름',name_list:'엑셀 명단 이름',literal:'직접 입력한 이름',school:'학교명',document_number:'문서번호',phone:'전화번호',address:'주소',student_id:'학번·학년 반 번호',vehicle:'차량번호',id_number:'여권·운전면허',rrn:'주민등록번호',card:'카드번호',account:'계좌번호',secret:'토큰·API 키',email:'이메일',birth_date:'생년월일',phrase:'특정 문구'};
 pathQuery.type='search';pathQuery.id=id+'-path-search';pathQuery.placeholder='파일명·폴더명 검색';pathKind.id=id+'-path-kind';pathKind.append(new Option('모든 변경 후보',''));for(const [value,text]of Object.entries(pathKinds))pathKind.append(new Option(text,value));
 pathBrowse.hidden=action!=='notes/rename-preview';
 // MD rules are find/replace, not privacy types: the MD tab searches names only (QA 2-17).
 const privacyKinds=id==='of-mask-name-plan';if(privacyKinds)pathBrowse.append(field('파일명·폴더명 찾아보기',pathQuery),field('이름에서 발견한 유형',pathKind),pathBrowseCount,n('small','변경 후보 전체를 검색합니다. 유형은 파일명·폴더명에서 발견한 항목입니다. 숨긴 후보의 적용 선택은 유지됩니다.'));else pathBrowse.append(field('파일명·폴더명 찾아보기',pathQuery),pathBrowseCount,n('small','변경 후보 전체를 검색합니다. 숨긴 후보의 적용 선택은 유지됩니다.'));
 const filterPaths=()=>{renderCandidates();if(state.plan)showWarnings(state.plan);sync();};pathQuery.oninput=filterPaths;pathKind.onchange=filterPaths;
 // Renames held for a name collision: which ones, what they meet, and how to fix it (QA 2026-10-21, high 8).
 const heldBox=n('section',undefined,'of-step-state of-note-held-list');heldBox.id=id+'-held';heldBox.dataset.tone='warn';heldBox.setAttribute('role','status');heldBox.hidden=true;
 if(!scanResumable)results.append(status,relink);if(!scanResumable&&!directPrivacy)results.append(heldBox);results.append(pathBrowse,list,partial.box,review,diff);results.append(confirmed.box,replaceConfirmed.box,apply,discard);if(!scanResumable)results.append(jobControls);if(!resumable)results.append(jobSummary);results.append(receipt);
 // Structure shows one status line and three steps; buttons and the required copy folder stay in the fixed footer.
 const intro=n('p','왼쪽에서 정리할 폴더를 고른 뒤 [관련 노트 후보 보기]를 누르세요. 고른 후보만 노트 끝에 관련 노트 링크로 더해요. 후보를 보는 동안에는 파일을 바꾸지 않아요.','of-note-hint'),reselect=button('후보 다시 고르기',()=>{if(!state.busy)invalidateReview('후보 목록으로 돌아왔습니다. 고른 뒤 [추가될 링크 확인]을 누르세요.');});intro.id=id+'-intro';reselect.id=id+'-reselect';
 const steps=n('ol',undefined,'of-structure-steps');steps.id=id+'-steps';steps.dataset.linksView='local';for(const label of ['폴더 고르기','연결 후보 확인','사본 만들기'])steps.append(n('li',label));
 if(scanResumable){results.prepend(intro);const footer=n('div',undefined,'of-structure-footer');footer.id=id+'-footer';footer.dataset.linksView='local';footer.append(status,scanPager,jobControls);options.append(restore);const card=$('of-links-results');if(card){const scroll=n('div',undefined,'of-structure-scroll');scroll.id='of-structure-scroll';while(card.firstChild)scroll.append(card.firstChild);card.append(steps,scroll,footer);}else results.append(steps,footer);}
 const actionDock=n('div',undefined,'of-note-apply-dock'),applyReason=n('small');actionDock.id=id+'-actions';applyReason.id=id+'-apply-reason';applyReason.setAttribute('role','status');
 actionDock.append(prepare,review,partial.box,confirmed.box,replaceConfirmed.box,apply,applyReason);
 if(scanResumable){actionDock.append(storage,partial.box,confirmed.box,replaceConfirmed.box,prepare,review,apply,reselect,discard,applyReason);$(id+'-footer').append(actionDock,jobControls);}else{actionDock.hidden=true;root.querySelector('.of-side-bottom').append(actionDock);}
 const directReport=n('section',undefined,'of-mask-apply-report');directReport.id=id+'-report';directReport.hidden=true;
 if(directPrivacy){actionDock.append(jobControls,status);directReport.append(receipt);$('of-results').before(directReport);$('of-results').before(heldBox);restore.hidden=true;}
 function heldItems(plan){return (plan?.candidates||[]).filter(c=>c.reason==='NAME_COLLISION');}
 function renderHeld(){const plan=state.plan,items=scanResumable?[]:heldItems(plan);const shownKey=String(plan?.preview_id||'')+'|'+(items.length?selectedCount():'');if(heldBox.dataset.plan===shownKey&&!heldBox.hidden===!!items.length)return;heldBox.dataset.plan=shownKey;heldBox.hidden=!items.length;if(!items.length){heldBox.replaceChildren();return;}
  const key=c=>String(c.target||'').normalize('NFC').toLocaleLowerCase(),same={};for(const c of items)same[key(c)]=(same[key(c)]||0)+1;
  const rest=selectedCount(),list=n('ul');for(const c of items.slice(0,20)){const target=String(c.target||'').split('/').pop();list.append(n('li','‘'+c.path+'’ → ‘'+target+'’ · '+(same[key(c)]>1?'바꾸면 '+same[key(c)]+'개가 같은 이름이 돼요':'이미 있는 ‘'+target+'’과 이름이 같아져요')));}
  if(items.length>20)list.append(n('li','외 '+(items.length-20)+'개'));
  heldBox.replaceChildren(n('strong','이름이 겹쳐 '+items.length+'개는 이름을 바꾸지 않고 보류해요 · 덮어쓰지 않아요'),list,
   n('p','고치는 방법: 겹치는 쪽의 원래 파일·폴더 이름을 Finder에서 먼저 바꾸거나, 규칙(바꿀 문구·가림 방식)을 바꿔 서로 다른 이름이 되게 한 뒤 ② 미리보기부터 다시 만드세요.'),
   n('p',rest>0?'보류하지 않은 나머지 '+rest+'개는 적용할 수 있어요. 보류한 항목은 그대로 둬요.':'보류하지 않은 나머지 변경이 없어 지금은 적용할 것이 없어요.'));}
 // One click runs the three server steps in order (changed files → before/after and link impact → apply); the screen shows which one is running.
 async function requestDirectApply(){if(apply.disabled||state.run||state.busy||recoveryBusy)return;if(lockHeld){status.textContent=LOCK_WAIT;sync();return;}const run={start:Date.now()};state.run=run;state.runStep=1;
  // MD stops once when the review reports link/attachment impact; the next click applies that same reviewed selection.
  const impact=v=>!directPrivacy&&!!((v?.warnings||[]).length||(v?.reference_warnings||[]).length||(v?.supporting_documents||[]).length&&(v?.candidates||[]).some(c=>c.filename_changed||c.folder_changed||(c.references_affected||[]).length));
  try{if(state.review&&state.impactShown===state.review&&selectionValid()){state.runStep=3;confirmed.input.checked=replaceConfirmed.input.checked=partial.input.checked=true;sync();await lockQuiet();if(state.run!==run)return;await requestApply(true);return;}
   if(!(state.plan&&state.heldShown===state.plan&&selectionValid())){
    await lockQuiet();if(state.run!==run)return;await requestPreview();if(state.run!==run)return;const held=heldItems(state.plan).length;
    if(!state.plan||!selectionValid()){if(state.plan&&!selectedCount()){state.heldShown=state.plan;receipt.replaceChildren(...sizeSkipped(state.plan,'none','of-note-held'));status.textContent=held?'이름이 겹쳐 '+held+'개를 모두 보류했어요. 적용할 변경이 없어요. 아래 안내대로 고친 뒤 다시 하세요.':'선택한 범위에서 적용할 변경이 없습니다.';}return;}
    // Held renames are shown before any file changes; the next click applies the rest of this same plan.
    if(held){state.heldShown=state.plan;status.textContent='이름이 겹쳐 '+held+'개는 보류해요. 아래 목록을 확인한 뒤 [적용하기]를 한 번 더 누르면 나머지 '+selectedCount()+'개만 적용해요. 아직 파일은 바꾸지 않았어요.';return;}}
   state.runStep=2;await lockQuiet();if(state.run!==run)return;await requestReview();if(state.run!==run||!state.review||!selectionValid())return;
   if(impact(state.review)){state.impactShown=state.review;status.textContent='링크·첨부 영향이 있어요. 오른쪽 아래 내용을 확인한 뒤 [적용하기]를 한 번 더 누르면 적용해요. 아직 파일은 바꾸지 않았어요.';return;}
   confirmed.input.checked=replaceConfirmed.input.checked=partial.input.checked=true;state.runStep=3;sync();await lockQuiet();if(state.run!==run)return;await requestApply(true);}
  finally{if(state.run===run){state.run=null;state.runStep=0;sync();}}}
 // Preview/review only read and record a preview, so a request that never answers can be left; its late reply is ignored.
 function beginRead(){const ticket={open:true,start:Date.now()};state.read=ticket;state.busy=true;publishBusy(1);if(!scanResumable)tick();return ticket;}
 function endRead(ticket){if(!ticket.open)return;ticket.open=false;publishBusy(-1);if(state.read===ticket){state.read=null;state.busy=false;}sync();}
 function abandon(){if(scanResumable||!state.read&&!(state.run&&lockHeld))return false;const ticket=state.read;state.run=null;state.runStep=0;if(ticket)endRead(ticket);else sync();invalidate('화면의 기다림을 멈췄습니다. 파일은 바꾸지 않았습니다. 기기에서는 확인이 끝날 때까지 조금 더 걸릴 수 있어, 다시 누르면 그만큼 기다릴 수 있어요.');return true;}
 function planLine(p){if(!p||!Number.isFinite(Number(p.changed_documents))||p.batch_count===undefined)return '';const docs=Number(p.changed_documents),k=Number(p.batch_count||0),what=docs>0?'바뀔 문서 '+docs.toLocaleString()+'개':'이름만 바뀌는 항목 '+Number(p.renames||0).toLocaleString()+'개';const links=p.path_batch&&Number(p.path_batch.documents)>0?' · 바뀌는 이름 '+Number(p.path_batch.renames||0).toLocaleString()+'개와 이름·링크가 바뀌는 노트 '+Number(p.path_batch.documents).toLocaleString()+'개는 링크가 끊기지 않게 한 번에 바꿔요':'';return (k>1?what+' · 폴더가 커서 '+k+'번에 나눠 적용해요':what+' · 한 번에 처리할 수 있어요')+links;}
 function progressText(){if(state.run&&!state.read&&!state.busy&&lockHeld)return '적용 '+state.runStep+'/3 · '+LOCK_WAIT;const from=state.run?.start||state.read?.start||Date.now(),secs=Math.max(0,Math.round((Date.now()-from)/1000)),label={1:'바뀔 파일을 확인하고 있어요',2:'바뀌기 전후와 링크 영향을 확인하고 있어요',3:'적용하고 있어요'}[state.runStep]||'변경 후보를 확인하고 있어요';
  const plan=state.runStep>1?planLine(state.plan?.apply_plan):'';
  return (state.run?'적용 '+state.runStep+'/3 · ':'')+(plan?plan+' · ':'')+label+'… '+secs+'초'+(secs>=60&&state.read?' · 오래 걸리면 [확인 멈추기]로 화면을 풀 수 있어요(파일은 바꾸지 않음).':'');}
 let ticking=false;function tick(){if(ticking||typeof setTimeout!=='function')return;ticking=true;setTimeout(()=>{ticking=false;if(state.run||state.read){applyReason.textContent=progressText();onchange();tick();}},1000);}
 function selectedIds(){return scanResumable&&state.scanAll?['*']:[...state.selected];}
 // Same-title evidence is weak, so "all" leaves it out by kind until the user turns it on.
 function sameTitleCount(){return kindCount('same');}
 // Evidence kinds can be left out as a whole ("all except"), so a large folder never sends thousands of ids.
 // An outside AI can suggest more links: this screen only builds the text to copy and checks the pasted answer. It sends nothing.
 const aiBox=n('details',undefined,'of-note-help of-links-ai'),aiNames=n('input'),aiPrompt=n('textarea'),aiAnswer=n('textarea'),aiState=n('p','','of-note-hint');aiBox.id=id+'-ai';aiNames.id=id+'-ai-names';aiNames.placeholder='예: 가상초, 김가상 (쉼표로 구분)';aiPrompt.id=id+'-ai-prompt';aiPrompt.rows=8;aiPrompt.readOnly=true;aiPrompt.placeholder='[요청문 만들기]를 누르면 여기에 나와요.';aiAnswer.id=id+'-ai-answer';aiAnswer.rows=6;aiAnswer.placeholder='AI의 답(JSON)을 여기에 붙여 넣으세요.';aiState.id=id+'-ai-state';aiState.setAttribute('role','status');aiState.setAttribute('aria-live','polite');
 function aiReady(){return scanResumable&&!!state.plan?.preview_id&&!state.busy&&!state.job?.worker_active&&!recoveryBusy;}
 async function aiMake(){if(!aiReady())return;const key=state.plan.preview_id,epoch=state.epoch,names=aiNames.value.split(',').map(x=>x.trim()).filter(Boolean);aiState.textContent='요청문을 만드는 중…';try{const v=await api('notes/structure-prompt',{preview_id:key,fingerprint:state.plan.fingerprint,...(names.length?{names}:{})});if(epoch!==state.epoch||state.plan?.preview_id!==key)return;aiPrompt.value=v.prompt||'';aiCopy.disabled=!v.prompt;aiState.textContent=v.prompt?'3등급 노트 '+v.included+'개의 번호·제목·목차·기존 링크만 담았어요. 본문은 없어요. 가린 곳 '+v.masked_count+'곳'+(v.held?' · 1·2등급 노트 '+v.held+'개는 뺐어요':'')+'. 복사하기 전에 요청문을 읽어 보세요.':'요청문에 담을 노트가 부족해요. 3등급(일반) 노트만 담는데 지금은 '+v.included+'개예요(1·2등급 '+v.held+'개). 등급을 정하지 않은 폴더는 2등급이에요. 폴더를 3등급으로 정한 뒤 연결 후보를 다시 찾아 주세요.';}catch(e){if(epoch===state.epoch)aiState.textContent=readable(e);}}
 async function aiImport(){if(!aiReady())return;if(!aiAnswer.value.trim()){aiState.textContent='AI의 답을 먼저 붙여 넣어 주세요.';return;}const key=state.plan.preview_id,epoch=state.epoch;aiState.textContent='답을 확인하는 중…';try{const v=await api('notes/structure-import',{preview_id:key,fingerprint:state.plan.fingerprint,answer:aiAnswer.value});if(epoch!==state.epoch||state.plan?.preview_id!==key)return;const skipped=Number(v.skipped_count||0),why=skipped?' · 뺀 추천 '+skipped+'개(요청문에 없는 번호 '+v.skipped.not_in_request+', 이미 있는 링크 '+v.skipped.already_linked+', 겹침 '+(v.skipped.duplicate+v.skipped.self)+', 등급·이름 규칙 '+(v.skipped.grade+v.skipped.name)+')':'';
  if(v.added&&v.status?.preview){state.plan=v.status.preview;state.scanAll=true;state.scanExcluded.clear();state.scanOffset=0;state.scanSkip.add('ai');state.selected=new Set((state.plan.candidates||[]).filter(c=>c.selectable!==false&&!c.blocked).map(c=>c.id));aiAnswer.value='';invalidateReview('AI 추천 후보를 더했습니다. 추가될 링크를 다시 확인하세요.');renderCandidates();}
  aiState.textContent=(v.added?'AI 추천 '+v.added+'개를 후보에 더했어요. 근거 종류의 ‘AI 추천’을 켜면 선택돼요. 아직 파일은 바꾸지 않았어요.':'더할 후보가 없어요.')+why;}catch(e){if(epoch===state.epoch)aiState.textContent=readable(e);}}
 const aiMakeButton=button('요청문 만들기 · 보내지 않음',aiMake),aiCopy=button('요청문 복사',async()=>{try{await navigator.clipboard.writeText(aiPrompt.value);aiState.textContent='요청문을 복사했어요. 쓰시는 AI에 직접 붙여 넣고, 받은 답을 아래 칸에 붙여 넣으세요.';}catch(_){aiPrompt.focus?.();aiPrompt.select?.();aiState.textContent='자동 복사가 막혔어요. 요청문을 선택해 두었으니 직접 복사하세요.';}}),aiImportButton=button('답을 후보에 넣기',aiImport);aiMakeButton.id=id+'-ai-make';aiCopy.id=id+'-ai-copy';aiCopy.disabled=true;aiImportButton.id=id+'-ai-import';
 aiBox.append(n('summary','AI에게 물어 후보 더 받기 · 선택'),n('p','이 앱은 AI에 아무것도 보내지 않아요. 요청문을 만들어 드리면 쓰시는 AI에 직접 붙여 넣고, 받은 답을 여기에 붙여 넣으세요. 요청문에는 3등급 노트의 번호·제목·목차·기존 링크만 들어가고 본문은 들어가지 않아요. 제목의 이름·학교는 가려서 넣지만 자동 탐지라 빠질 수 있으니 복사하기 전에 읽어 보세요.'),field('더 가릴 말 · 선택',aiNames),aiMakeButton,aiCopy,field('요청문 · 읽기 전용',aiPrompt),field('AI의 답',aiAnswer),aiImportButton,aiState);
 function placeAi(){const key=state.plan?.preview_id||'';if(aiBox.dataset.scan!==key){aiBox.dataset.scan=key;aiPrompt.value='';aiAnswer.value='';aiState.textContent='';aiCopy.disabled=true;}list.append(aiBox);}
 function kindCount(kind){return LINK_KINDS[kind].reasons.reduce((sum,r)=>sum+Number(state.plan?.reason_counts?.[r]||0),0);}
 function skippedKinds(){return scanResumable&&state.scanAll?Object.keys(LINK_KINDS).filter(k=>state.scanSkip.has(k)&&kindCount(k)>0):[];}
 function skippedReasons(){return skippedKinds().flatMap(k=>LINK_KINDS[k].reasons);}
 function skippingSame(){return skippedKinds().includes('same');}
 function selectedCount(){return scanResumable&&state.scanAll?Math.max(0,Number(state.plan?.candidate_count??state.plan?.candidates?.length??0)-state.scanExcluded.size-skippedKinds().reduce((sum,k)=>sum+kindCount(k),0)):state.selected.size;}
 function selectionPayload(){const reasons=skippedReasons();return {selected_ids:selectedIds(),...(scanResumable&&state.scanAll?{excluded_ids:[...state.scanExcluded]}:{}),...(reasons.length?{excluded_reasons:reasons}:{})};}
 // Structure kind chips: shown in step card 2 when installed, otherwise above the candidate list.
 function renderKinds(){kinds.replaceChildren();if(!scanResumable||!state.plan)return;for(const [key,kind] of Object.entries(LINK_KINDS)){const count=kindCount(key);if(!count)continue;const chip=check(key==='same'?id+'-same-title':id+'-kind-'+key,kind.label+' '+count,state.scanAll&&!state.scanSkip.has(key));chip.input.disabled=!state.scanAll||state.busy||!!state.job?.worker_active||recoveryBusy;chip.input.onchange=()=>{if(state.busy||state.job?.worker_active||recoveryBusy)return;if(chip.input.checked)state.scanSkip.delete(key);else state.scanSkip.add(key);state.scanSkipSame=state.scanSkip.has('same');state.scanExcluded.clear();invalidateReview('근거 종류 선택이 바뀌었습니다. 추가될 링크를 다시 확인하세요.');renderCandidates();};kinds.append(chip.box);}if(sameTitleCount())kinds.append(n('small','‘같은 제목만 겹침’은 근거가 약해서 처음에는 빼 두었어요.','of-note-hint'));if(kindCount('ai'))kinds.append(n('small','‘AI 추천’은 AI가 제목과 목차만 보고 고른 것이라 처음에는 빼 두었어요. 켠 뒤 하나씩 확인하세요.','of-note-hint'));}
 function selectionValid(){return !!state.plan&&(selectedCount()>0||scanResumable&&saveMode()!=='replace'&&state.plan.full_folder_copy===true)&&!state.complete&&!state.applyFailed&&!state.job&&state.context===contextKey();}
 function sync(){const editLocked=state.busy||!!state.run||state.job?.worker_active===true||state.job?.cancel_pending===true;stop.hidden=!state.job?.worker_active;stop.disabled=!state.job?.cancel_allowed||state.job?.cancel_pending===true;resume.hidden=!state.job?.resume_allowed;resume.disabled=editLocked||recoveryBusy;restore.disabled=state.busy||recoveryBusy;if(scanResumable){const previous=$(id+'-previous'),next=$(id+'-next');if(previous)previous.disabled=editLocked||state.scanPageBusy||state.scanOffset===0;if(next)next.disabled=editLocked||state.scanPageBusy||state.scanOffset+100>=Number(state.plan?.candidate_count||0);}const unavailable=available(),replacing=saveMode()==='replace';prepare.disabled=editLocked||recoveryBusy||!!unavailable;prepare.title=unavailable||'';if(unavailable&&!state.busy&&!state.plan&&!state.job&&!directPrivacy){status.textContent=unavailable;shownUnavailable=unavailable;}else if(!unavailable&&shownUnavailable&&status.textContent===shownUnavailable){status.textContent='다음 단계: ['+previewLabel+']를 누르세요.';shownUnavailable='';}storage.hidden=replacing;prepare.hidden=!!state.plan&&!state.complete&&!state.applyFailed;review.hidden=!state.plan||!!state.review||state.complete||state.applyFailed;confirmed.box.hidden=!state.review;replaceConfirmed.box.hidden=!replacing||!state.review;replaceConfirmed.input.disabled=editLocked||recoveryBusy||!state.review;output.disabled=choose.disabled=editLocked;review.disabled=editLocked||recoveryBusy||!selectionValid();confirmed.input.disabled=editLocked||recoveryBusy||!state.review;partial.input.disabled=editLocked;apply.textContent=replacing?'선택한 항목 원본에 적용하기':'선택한 항목 사본으로 저장하기';apply.disabled=editLocked||recoveryBusy||!selectionValid()||!state.review||!confirmed.input.checked||replacing&&!scanResumable&&!replaceConfirmed.input.checked||state.plan?.partial&&!partial.input.checked||!replacing&&!output.value.trim().startsWith('/');const leavable=!scanResumable&&!!state.read;discard.textContent=leavable?'확인 멈추기':'미리보기 취소';discard.disabled=leavable?false:editLocked||recoveryBusy||!state.plan;for(const el of list.querySelectorAll('input'))el.disabled=editLocked||recoveryBusy||el.dataset.blocked==='true';applyReason.textContent=state.run||state.read&&!scanResumable?progressText():editLocked?'작업 중입니다. 검사를 멈추거나 완료한 뒤 적용할 수 있습니다.':unavailable||(!state.plan?'변경 후보 확인 → 선택 전후 확인 → 적용하기':!selectionValid()?'적용할 후보를 선택하거나 새 후보를 확인하세요.':!state.review?'선택 전후와 링크·첨부 영향을 먼저 확인하세요.':state.plan?.partial&&!partial.input.checked?'보류 문서를 제외한 적용 범위를 확인하세요.':!confirmed.input.checked||replacing&&!scanResumable&&!replaceConfirmed.input.checked?'위 확인 항목을 체크하면 적용할 수 있습니다.':!replacing&&!output.value.trim().startsWith('/')?'사본 저장 위치를 선택하세요.':'선택한 변경을 적용할 수 있습니다.');if(isDirect()){prepare.hidden=review.hidden=partial.box.hidden=confirmed.box.hidden=replaceConfirmed.box.hidden=true;apply.disabled=editLocked||recoveryBusy||!!unavailable||state.complete||!!state.job||!directPrivacy&&state.applyFailed||!replacing&&!output.value.trim().startsWith('/');applyReason.textContent=state.complete?'적용 완료 · 아래 결과와 처리 기록을 확인하세요.':state.run||state.read?progressText():!directPrivacy&&state.applyFailed?'적용이 끝나지 않았어요. 위 안내와 복구 기록을 먼저 확인하세요.':state.review&&state.impactShown===state.review?'링크·첨부 영향을 오른쪽에서 확인했으면 한 번 더 누르세요. 그때 적용해요.':editLocked?'선택한 항목을 처리하고 있습니다.':unavailable||(!replacing&&!output.value.trim().startsWith('/')?'사본 저장 위치를 선택하세요.':'현재 목록의 선택 항목과 적용 범위를 저장합니다.');}
 if(lockHeld&&!state.run&&!state.read&&!state.busy){prepare.disabled=review.disabled=true;if(!apply.disabled){apply.disabled=true;applyReason.textContent=LOCK_WAIT;}}
 renderHeld();const allHeld=!scanResumable&&!!state.plan&&state.heldShown===state.plan&&!selectedCount()&&heldItems(state.plan).length>0;
 if(isDirect()&&allHeld&&!state.run){apply.disabled=true;applyReason.textContent='이름이 겹쳐 모두 보류했어요 · 이름이나 규칙을 고친 뒤 ② 미리보기를 다시 만드세요.';}
 if(directPrivacy){jobControls.hidden=true;restore.hidden=true;directReport.hidden=!receipt.children.length;pathBrowse.hidden=true;status.hidden=!state.job&&!state.plan&&!state.busy&&!state.complete&&!state.applyFailed&&[initialStatus,unavailable].includes(status.textContent);}
 // Structure: each step shows only the buttons it can use; finished or running steps hide the rest.
 if(scanResumable){const v=structureView(),count=selectedCount().toLocaleString(),backup=createBackup();
  [...steps.children].forEach((li,i)=>{li.dataset.state=i+1<v.step||state.complete?'done':i+1===v.step?'current':'todo';li.setAttribute('aria-current',i+1===v.step&&!state.complete?'step':'false');});
  prepare.textContent=state.plan||state.job?'관련 노트 후보 다시 찾기':previewLabel;review.textContent='다음: '+(v.replacing?'원본에 적용하기':'사본 만들기')+' ('+count+'개 링크)';apply.textContent=(v.replacing?'원본에 적용하기':'사본 만들기')+' ('+count+'개 링크)';
  prepare.hidden=v.step!==1||v.running;review.hidden=v.step!==2||!state.plan||v.running||v.stopped;apply.hidden=v.step!==3||!state.review||v.running||state.complete||!!state.job;reselect.hidden=discard.hidden=true;
  confirmed.box.hidden=apply.hidden;replaceConfirmed.box.hidden=true;storage.hidden=v.replacing||v.step!==3||v.running||state.complete||!!state.job;
  const confirmText=confirmed.box.children?.[1];if(confirmText)confirmText.textContent=v.replacing?'추가될 링크 '+count+'개를 원본 노트 끝에 바로 더한다는 것을 확인했어요.'+(backup?' 바꾸기 전 원본은 백업해 둬요.':' 백업은 만들지 않아요.'):'추가될 링크 '+count+'개와 복사하지 않는 항목을 확인했어요.';
  intro.hidden=!!(state.plan||state.job||state.busy||state.complete);list.hidden=state.complete||!!state.review;diff.hidden=state.complete;if(state.complete||state.review)scanPager.hidden=true;if(state.complete)jobSummary.hidden=true;applyReason.hidden=apply.hidden||!apply.disabled;jobControls.hidden=stop.hidden&&resume.hidden;
  for(const el of kinds.querySelectorAll?.('input')||[])el.disabled=editLocked||recoveryBusy||!state.scanAll;}
 if(resumable){const job=state.job,commitStop=isCommitStop(job),rec=state.recovery?.key===job?.preview_id?state.recovery:null,record=rec?.record,settled=['rolled_back','completed'].includes(record?.state);
  syncNotice();noticeDetails.hidden=jobSummary.hidden||!jobSummary.children.length;resume.textContent=commitStop?'교체 마무리하기':'이어서 적용';
  const ready=rec?.status==='ready'&&!settled;
  const closed=commitStop&&ready&&unrecoverable(),can=recoveryFlags();
  if(commitStop){resume.hidden=!ready||closed;resume.disabled=editLocked||recoveryBusy||!noticeAck.input.checked||!can.finish;}
  rollbackJob.hidden=!commitStop||!ready||closed;dismissJob.hidden=!closed;dismissJob.disabled=editLocked||recoveryBusy;parkedOpen.hidden=!state.parked||!!state.job;parkedOpen.disabled=state.busy||recoveryBusy;
  if(commitStop&&!settled){apply.disabled=true;applyReason.textContent=closed?'결과 화면의 안내 카드에서 [이 작업 닫기]를 누르거나 이 탭을 초기화하세요.':ready?'결과 화면의 안내 카드에서 먼저 교체 마무리 또는 되돌리기를 고르세요.':'결과 화면의 안내 카드를 먼저 확인하세요.';if(directPrivacy)status.hidden=true;}rollbackJob.disabled=editLocked||recoveryBusy||!noticeAck.input.checked||!can.rollback;
  noticeAck.box.hidden=!commitStop||settled||closed||!(can.finish||can.rollback);noticeAck.input.disabled=editLocked||recoveryBusy;
  recheckJob.hidden=!commitStop||!['error','missing'].includes(rec?.status);recheckJob.disabled=editLocked||recoveryBusy;}
 onchange();}
 // Structure step: 1 folder/scan, 2 candidates (or a stopped scan), 3 apply (review, saving, result).
 function structureView(){const job=state.job,running=!!job&&(job.worker_active===true||job.cancel_pending===true),saving=!!job&&(SAVING_PHASES.includes(job.phase)||!!job.result?.output_root||!!job.transaction_pending||job.state==='rolled_back'),stopped=!!job&&!running&&job.resume_allowed===true,failed=state.applyFailed||!!job&&saving&&!running&&!stopped&&!['completed','rolled_back'].includes(job.state),replacing=job?.save_mode?job.save_mode==='replace':saveMode()==='replace';
  const auto=state.complete||state.review||state.reviewing||saving||failed?3:state.plan||stopped?2:1;if(!state.manualStep||state.manualStep>=auto||running||saving||failed)state.manualStep=null;const step=state.manualStep||auto,phase=state.complete?(job?.state==='rolled_back'?'rolled_back':'done'):failed?'error':saving&&running?'running':saving&&stopped?(job.transaction_pending||job.phase==='committing'?'commit-stopped':'paused'):'';
  return {job,running,saving,stopped,failed,replacing,step,auto,phase,count:selectedCount()};}
 function syncNotice(){if(resumable)notice.hidden=!(state.job||state.noticeResult||state.parked)||w.snapshot().tab!==(id==='of-mask-name-plan'?'mask':'md')||state.complete&&directPrivacy;}
 // Structure picks the copy folder in step 3 after the review (the review does not depend on it): only the confirmation resets.
 function outputChanged(){if(scanResumable){confirmed.input.checked=false;sync();}else invalidateReview('저장 위치가 바뀌었습니다. 선택 전후를 다시 확인하세요.');}
 function invalidateReview(message){state.review=null;confirmed.input.checked=replaceConfirmed.input.checked=false;diff.replaceChildren();if(message)status.textContent=message;sync();}
 function invalidate(message='입력·선택 조건이 바뀌었습니다. 미리보기를 다시 확인하세요.') {state.epoch++;state.plan=null;state.review=null;state.selected.clear();state.complete=false;state.applyFailed=false;state.job=null;state.scanStatus=null;state.scanAll=false;state.scanExcluded.clear();state.scanSkipSame=true;state.scanSkip=new Set(['same','ai']);state.manualStep=null;state.scanOffset=0;state.recovery=null;state.check=null;state.parked=null;state.auto=false;state.noticeResult=null;state.failure=null;noticeAck.input.checked=false;scanPager.replaceChildren();scanPager.hidden=true;jobSummary.hidden=true;jobSummary.replaceChildren();confirmed.input.checked=replaceConfirmed.input.checked=partial.input.checked=false;partial.box.hidden=true;list.replaceChildren();diff.replaceChildren();receipt.replaceChildren();const scroller=results.closest?.('.of-note-filename-results, #of-links-results');if(scroller)scroller.scrollTop=0;status.textContent=message;sync();}
 function renderCandidates(){if(directPrivacy)return;list.replaceChildren();scanPager.replaceChildren();scanPager.hidden=true;if(scanResumable&&state.plan){const all=check(id+'-all-candidates','전체 후보 선택 · 다른 페이지 포함',state.scanAll);all.input.disabled=state.busy||!!state.job?.worker_active;all.input.onchange=()=>{if(state.busy||state.job?.worker_active)return;state.scanAll=all.input.checked;state.scanExcluded.clear();state.selected.clear();invalidateReview('후보 선택이 바뀌었습니다. 선택 전후를 다시 확인하세요.');renderCandidates();};list.append(all.box);renderKinds();if(!kinds.dataset.placed)list.append(kinds);placeAi();}const candidates=state.plan?.candidates||[],query=pathQuery.value.trim().normalize('NFC').toLocaleLowerCase(),kind=pathKind.value;const all=candidates.filter(c=>(!query||[c.path,c.target].some(v=>String(v||'').normalize('NFC').toLocaleLowerCase().includes(query)))&&(!kind||(c.path_match_kinds||[]).includes(kind)));pathBrowseCount.textContent=all.length+' / '+candidates.length+'개 표시 · 전체 '+selectedCount()+'개 선택';const skipped=new Set(skippedReasons());for(const candidate of all){const weak=skipped.has(candidate.reason),blocked=candidate.blocked===true||candidate.selectable===false||weak,links=candidate.links||[];const label=n('label',undefined,'of-note-candidate'),input=n('input'),text=n('span');input.type='checkbox';input.dataset.blocked=String(blocked);input.checked=scanResumable&&state.scanAll?!weak&&!state.scanExcluded.has(candidate.id):state.selected.has(candidate.id);input.disabled=state.busy||recoveryBusy||blocked;input.setAttribute('aria-label',scanResumable?(candidate.reason==='image_link_repair'?noteName(candidate.path)+'의 끊긴 그림 링크 '+Number(candidate.repair_count||0)+'개 고치기':candidate.new_file?'새 안내 노트 '+noteName(candidate.path):noteName(candidate.path)+'에 '+(links.map(x=>'[['+x+']]').join(', ')||'링크')+' 추가'):(candidate.path||'문서')+' → '+(candidate.target||'선택 후보'));input.onchange=()=>{if(state.busy||state.job?.worker_active||state.job?.cancel_pending||recoveryBusy||blocked)return;if(scanResumable&&state.scanAll){if(input.checked)state.scanExcluded.delete(candidate.id);else state.scanExcluded.add(candidate.id);}else if(input.checked)state.selected.add(candidate.id);else state.selected.delete(candidate.id);pathBrowseCount.textContent=all.length+' / '+candidates.length+'개 표시 · 전체 '+selectedCount()+'개 선택';invalidateReview('선택이 바뀌었습니다. 변경 전후·참조 영향을 다시 확인하세요.');};if(scanResumable){text.append(n('strong',candidate.new_file?'새 안내 노트 · '+noteName(candidate.path):noteName(candidate.path)),n('small',candidate.reason==='image_link_repair'?'끊긴 그림 링크 '+Number(candidate.repair_count||0)+'개의 주소 고침':candidate.new_file?'노트 '+links.length+'개의 링크를 담아 새로 만듭니다':'→ '+(links.length?links.map(x=>'[['+x+']]').join(', '):'관련 노트')+' 링크 추가','of-note-link-line'),n('small',textReason(candidate.reason)+(candidate.reason==='same_folder_heading'&&candidate.evidence?.length?' · 겹친 제목: '+candidate.evidence.join(' · '):'')+(candidate.reason==='ai_suggestion'&&candidate.evidence?.length?' · AI가 든 이유: '+candidate.evidence[0]:''),weak?'of-note-held':''));if(candidate.reason==='image_link_repair')for(const r of (candidate.repairs||[]).slice(0,3))text.append(n('small',r.from+' → '+r.to,'of-note-link-line'));if(G&&candidate.grade!=null){const line=n('small',undefined,'of-grade-line');line.append(G.badge(document,candidate.grade),n('span',' → '),G.badge(document,candidate.target_grade));text.append(line);}label.append(input,text);list.append(label);continue;}
  text.append(n('strong',candidate.path||'문서'),n('small','→ '+(candidate.target||candidate.path||'')),n('small',textReason(candidate.reason),blocked?'of-note-held':''));if(Number.isFinite(candidate.filename_matches))text.append(n('small','파일명 일치 '+candidate.filename_matches+'곳'));if(candidate.path_match_kinds?.length)text.append(n('small','이름에서 발견: '+candidate.path_match_kinds.map(k=>pathKinds[k]||k).join(' · ')));if(candidate.kind==='folder'||candidate.folder_changed)text.append(n('small','하위 폴더 경로 변경 · 안의 파일 위치도 함께 달라집니다.'));if(candidate.evidence?.length)text.append(n('small','근거: '+candidate.evidence.join(' · ')));if(candidate.related_path)text.append(n('small','연결 노트: [['+candidate.related_path.replace(/\.md$/i,'')+']]'));if(candidate.body_changed||candidate.filename_changed||candidate.folder_changed)text.append(n('small',[candidate.body_changed?'본문 변경':'',candidate.filename_changed?'MD 파일명 변경':'',candidate.folder_changed?'하위 폴더명 변경':''].filter(Boolean).join(' · ')));label.append(input,text);list.append(label);}if(scanResumable&&state.plan?.full_folder_copy&&selectedCount()===0)list.append(n('p','고른 링크가 없어요. 원문 그대로 전체 사본을 저장할 수 있어요.'));if(!all.length)list.append(n('p',candidates.length?'검색 조건에 맞는 변경 후보가 없습니다. 숨긴 후보의 선택은 유지됩니다.':'더할 링크 후보가 없어요. 원본은 그대로예요.'));if(scanResumable&&Number(state.plan?.candidate_count)>100){const nav=n('div',undefined,'of-tools-row'),prev=button('이전 후보 100개',()=>scanPage(Math.max(0,state.scanOffset-100))),next=button('다음 후보 100개',()=>scanPage(state.scanOffset+100));prev.id=id+'-previous';next.id=id+'-next';prev.disabled=state.scanPageBusy||state.scanOffset===0;next.disabled=state.scanPageBusy||state.scanOffset+100>=state.plan.candidate_count;nav.append(prev,n('span',(state.scanOffset+1)+'–'+(state.scanOffset+candidates.length)+' / '+state.plan.candidate_count+'개 · 전체 선택 '+selectedCount()+'개'),next);scanPager.hidden=false;scanPager.append(nav);}}
 // Risk grades: links the rules left out are grouped under one fold with their reasons; existing links are only counted.
 function gradeSummary(target,value){if(!G)return;
  if(value.grades_checked===false){const old=n('p','등급 기능 전에 찾은 후보예요. 적용하려면 연결 후보를 다시 찾아 주세요.','of-note-held');old.id=id+'-grades-old';target.append(old);return;}
  if(!value.grades_checked)return;const excluded=Number(value.grade_excluded_count||0),broken=Number(value.grade_violation_count||0),counts=value.grade_counts||{},box=n('details',undefined,'of-note-help of-grade-excluded');box.id=id+'-grade-excluded';
  box.append(n('summary','등급 규칙으로 제외 '+excluded.toLocaleString()+'개'+(broken?' · 규칙에 어긋나는 기존 링크 '+broken.toLocaleString()+'개':'')));
  box.append(n('small','노트 등급: '+[1,2,3].map(k=>G.short(k)+' '+Number(counts[k]||0).toLocaleString()+'개').join(' · ')+(Number(counts[1]||0)?' · 1등급 노트는 연결 계산에서 빼요.':''),'of-step-hint'));
  box.append(n('small','링크는 더 민감한 노트에서 덜 민감한 노트로만 더해요(2→2, 2→3, 3→3). 1등급 노트로 가는 링크와 3등급에서 2등급으로 가는 링크는 만들지 않아요.','of-step-hint'));
  for(const x of value.grade_excluded||[])box.append(n('p',noteName(x.source)+' ('+G.short(x.source_grade)+') → '+noteName(x.target)+' ('+G.short(x.target_grade)+') · '+G.rule(x.reason)));
  if(excluded>(value.grade_excluded||[]).length)box.append(n('small','앞 '+(value.grade_excluded||[]).length+'개만 보여요.','of-step-hint'));
  if(broken){box.append(n('strong','규칙에 어긋나는 기존 링크 · 그대로 두었어요'));for(const x of value.grade_violations||[])box.append(n('p',noteName(x.document)+' ('+G.short(x.source_grade)+') → '+noteName(x.target)+' ('+G.short(x.target_grade)+') · '+G.rule(x.reason)));}
  for(const x of value.grade_warnings||[])box.append(n('p',noteName(x.path)+' · 머리말 등급 값을 읽지 못해 '+(x.warning==='GRADE_VALUE_INVALID'?'2등급 이상으로 봤어요':'더 민감한 쪽으로 봤어요'),'of-note-held'));
  target.append(box);}
 // Structure folds scope, exclusions and unconfirmed links under one "자세히 보기"; other tabs keep them open.
 function warningBox(target,value){if(!scanResumable){excludedAssets(target,value);unresolvedReferences(target,value);return target;}const box=n('details',undefined,'of-note-help of-structure-more'),excludedCount=Number(value.excluded_asset_count??value.excluded_assets?.length??0),unresolvedCount=Number(value.unresolved_reference_count??value.unresolved_references?.length??0);box.append(n('summary','자세히 보기 · 검사 범위'+(excludedCount?' · 복사 제외 '+excludedCount+'개':'')+(unresolvedCount?' · 확인 못 한 링크 '+unresolvedCount+'개':'')));excludedAssets(box,value);unresolvedReferences(box,value);target.append(box);return box;}
 function showWarnings(value){if(scanResumable)gradeSummary(list,value);const target=warningBox(list,value),warnings=value.warnings||[];for(const warning of warnings)target.append(n('p',textReason(warning),'of-note-held'));target.append(...sizeSkipped(value,'before','of-note-held'));if(value.coverage){const c=value.coverage;target.append(n('small','검사 범위: '+(c.analyzed_documents??c.checked_documents??c.documents??'미확인')+' / '+(c.total_documents??'미확인')+'개'+(value.partial?' · 부분 검사':'')));}}
 async function requestPreview(){if(state.busy||state.job?.worker_active||recoveryBusy)return;if(lockHeld&&!state.run){status.textContent=LOCK_WAIT;sync();return;}const unavailable=available();if(unavailable){status.textContent=unavailable;return;}invalidate(action==='notes/structure-preview'?'로컬 폴더의 목차·기존 링크를 검사해 연결 후보를 찾고 있습니다. 폴더를 재배치하거나 파일을 변경하지 않습니다…':'변경 후보를 기기에서 확인하고 있습니다…');const epoch=state.epoch,key=contextKey(),ticket=beginRead();sync();try{const value=await api(scanResumable?'notes/structure-start':action,payload());if(epoch!==state.epoch||key!==contextKey()){if(ticket.open)status.textContent='처리 중 조건이 바뀌었습니다. 이전 후보를 적용하지 않고 다시 확인합니다.';return;}if(scanResumable&&value.scan_job_id){await followScan(value,epoch);return;}state.plan=value;if(scanResumable){state.scanAll=true;state.scanExcluded.clear();state.scanSkipSame=true;state.scanSkip=new Set(['same','ai']);}state.context=key;state.selected=new Set((value.candidates||[]).filter(c=>c.selectable!==false&&!c.blocked).map(c=>c.id));offerRelink(null);partial.box.hidden=!value.partial;renderCandidates();showWarnings(value);status.textContent=(value.partial?'부분 검사 · 보류 사유를 확인하세요.':'후보 확인 완료')+' · '+selectedCount()+'개 선택 · 아직 파일을 저장하지 않았습니다.';}catch(e){if(epoch===state.epoch){status.textContent=readable(e)+' · 원본 보존. 조건을 확인한 뒤 미리보기를 다시 누르세요.';state.failure=failureOf(e,true);offerRelink(e);}}finally{endRead(ticket);}}
 async function requestReview(){if(state.busy||recoveryBusy||!selectionValid())return;if(lockHeld&&!state.run){status.textContent=LOCK_WAIT;sync();return;}const ticket=beginRead();state.review=null;state.reviewing=scanResumable;confirmed.input.checked=replaceConfirmed.input.checked=false;const epoch=state.epoch,key=state.context;status.textContent='선택 조합의 변경 전후와 참조 영향을 확인하고 있습니다…';sync();try{const value=await api('notes/review',{preview_id:state.plan.preview_id,fingerprint:state.plan.fingerprint,...selectionPayload()});if(epoch!==state.epoch||key!==contextKey())return;state.review=value;diff.replaceChildren();if(scanResumable)structureReview(value);warningBox(diff,value);if(!scanResumable&&Number(value.selected_candidate_count)>Number(value.candidates_shown))diff.append(n('p','고른 '+Number(value.selected_candidate_count).toLocaleString()+'개 중 앞 '+Number(value.candidates_shown).toLocaleString()+'개의 변경 전후를 보여 줍니다. 적용할 때는 고른 항목을 모두 반영합니다.','of-note-hint'));if(!scanResumable&&planLine(value.apply_plan))diff.append(n('p',planLine(value.apply_plan),'of-note-hint'));for(const candidate of scanResumable?[]:value.candidates||[]){const article=n('article',undefined,'of-note-diff'),panes=n('div',undefined,'of-note-diff-panes'),before=n('div'),after=n('div');before.append(n('small',((candidate.preview_scope==='tail_and_append'||candidate.preview_region==='tail')?'변경 전 · 문서 끝부분 · ':'변경 전 · ')+(candidate.path||'')),n('pre',candidate.before??''));after.append(n('small',((candidate.preview_scope==='tail_and_append'||candidate.preview_region==='tail')?'사본 변경 후 · 문서 끝부분·추가 링크 · ':saveMode()==='replace'?'대치 예정 · ':'사본 변경 후 · ')+(candidate.target||candidate.path||'')),n('pre',candidate.after??''));panes.append(before,after);article.append(n('h3',candidate.path||'선택 문서'),panes);if(candidate.preview_truncated)article.append(n('p',(candidate.preview_scope==='tail_and_append'||candidate.preview_region==='tail')?'긴 문서의 끝부분과 추가할 링크를 표시합니다. 저장할 때 원문 전체를 보존하고 선택한 링크만 덧붙입니다.':'긴 문서의 앞 4,000자만 표시합니다. 적용 전에는 전체 원본을 서버에서 다시 확인합니다.','of-note-held'));const refs=candidate.references_affected||[];article.append(n('p',refs.length?'참조 영향: '+refs.map(textReason).join(' · '):'이 후보에 대해 보고된 참조 영향 없음'));diff.append(article);}if(value.supporting_documents?.length){const supporting=n('details');supporting.open=true;supporting.append(n('summary',(saveMode()==='replace'?'참조 영향에 포함된 관련 MD ':'링크를 유지하기 위해 함께 복사할 관련 MD ')+value.supporting_documents.length+'개'));supporting.append(n('p','이 관련 사본은 원문 본문을 유지하고 선택한 이름의 참조만 갱신합니다. 개인정보 가림 완료 문서가 아닙니다.','of-note-held'));for(const path of value.supporting_documents)supporting.append(n('p',path));diff.append(supporting);}for(const warning of [...(value.warnings||[]),...(value.reference_warnings||[])])diff.append(n('p',textReason(warning),'of-note-held'));for(const [label,items] of [['검사·보존 범위 파일',value.affected_files],['검사·보존 범위 하위 폴더',value.affected_folders]])if(Number.isFinite(items))diff.append(n('p',label+' '+items+'개'));else if(Array.isArray(items)){const block=n('details');block.open=true;block.append(n('summary',label+' '+items.length+'개'));for(const item of items)block.append(n('p',typeof item==='string'?item:[item.path||item.from||'',item.target||item.to||'',item.reason?textReason(item.reason):''].filter(Boolean).join(' → ')));diff.append(block);}if(id==='of-mask-name-plan'){diff.append(n('p','선택한 기준 폴더의 이름은 유지합니다. 하위 폴더를 바꾸면 그 안의 첨부·숨김 파일 위치도 달라질 수 있지만 해당 파일의 내용은 가리지 않습니다. 선택 폴더 안의 MD 링크·첨부 경로만 검사하며 밖에서 들어오는 링크는 검사할 수 없습니다. 관련 자료를 포함한 Vault·공통 상위 폴더를 선택하고 위 검토 결과를 확인하세요. 이 결과가 모두 가려진 공유용 자료라는 뜻은 아닙니다.'));if(value.backup_required)diff.append(n('p','적용 전 백업 만들기가 선택되어 있습니다. 아직 원본에 적용하지 않았습니다.','of-note-held'));}else diff.append(n('p','선택하지 않은 원본의 링크는 변경하지 않습니다. 폴더명·확장자는 그대로 유지합니다.'));status.textContent=directPrivacy?'원본·선택 항목·경로 영향을 검사했습니다. 선택한 변경을 저장합니다.':scanResumable?(()=>{const scroll=$('of-structure-scroll');if(scroll)scroll.scrollTop=0;return '오른쪽에서 바뀔 내용(후보 '+selectedCount()+'개)을 확인하고, 왼쪽 ③에서 확인에 체크한 뒤 ['+(saveMode()==='replace'?'원본에 적용하기':'사본 만들기')+']를 누르세요.';})():'선택한 '+selectedCount()+'개 후보의 전후·참조 영향을 확인하세요. '+(saveMode()==='replace'?'대치 확인 후 적용할 수 있습니다.':'확인 체크 후 사본을 만들 수 있습니다.');}catch(e){if(epoch===state.epoch){if(operationError(e))invalidate();status.textContent=readable(e)+' · 적용하지 않았습니다. 다시 확인하세요.';state.failure=failureOf(e,true);}}finally{state.reviewing=false;endRead(ticket);}}
 // Structure review groups the selected links by note and shows only the lines that will be added.
 function structureReview(value){
  const groups=new Map();for(const c of value.candidates||[]){const key=c.path||'';if(!groups.has(key))groups.set(key,[]);groups.get(key).push(c);}
  const shown=(value.candidates||[]).length,total=Number(value.selected_candidate_count??selectedCount());
  const repairs=(value.candidates||[]).filter(c=>c.reason==='image_link_repair'),fixedLinks=repairs.reduce((sum,c)=>sum+Number(c.repair_count||0),0);
  diff.append(n('p',total>shown?'선택한 '+total+'개 중 앞 '+shown+'개를 노트별로 보여 줍니다. 저장할 때는 선택한 '+total+'개를 모두 반영합니다.':'노트 '+groups.size+'개에 '+(fixedLinks?[shown-repairs.length?'링크 '+(shown-repairs.length)+'개를 추가하고':'','끊긴 그림 링크 '+fixedLinks+'개를 고칩니다.'].filter(Boolean).join(' '):'링크 '+shown+'개를 추가합니다.'),'of-note-hint'));
  for(const [path,items] of groups){
   const article=n('article',undefined,'of-note-diff of-structure-note'),added=n('div',undefined,'of-note-added'),fresh=items.some(c=>c.new_file);added.setAttribute('aria-label','추가될 줄');
   for(const c of items){const before=String(c.before||''),after=String(c.after||''),text=c.addition??(after.startsWith(before)?after.slice(before.length):after);for(const line of String(text).split('\n'))if(line.trim())added.append(n('ins',line));}
   // A fixed image link changes only its destination where it is written; each one is listed old → new.
   const fixed=n('div',undefined,'of-note-added');fixed.setAttribute('aria-label','고칠 그림 링크');for(const c of items)for(const r of c.repairs||[])fixed.append(n('del',r.from),n('ins','→ '+r.to+(r.count>1?' ('+r.count+'곳)':'')));
   const fixCount=items.reduce((sum,c)=>sum+Number(c.repair_count||0),0);
   article.append(n('h3',(fresh?'새 노트 · ':'')+noteName(path)),n('small',fresh?'새로 만들 노트의 내용':[added.children.length?'문서 끝에 추가될 줄 '+added.children.length+'개':'',fixCount?'끊긴 그림 링크 '+fixCount+'개의 주소만 고침':''].filter(Boolean).join(' · ')+' · 나머지 원문은 그대로 둡니다'),...(added.children.length||fresh||!fixCount?[added]:[]),...(fixCount?[fixed]:[]));
   const first=items[0];if(!fresh&&first.before){const original=n('details',undefined,'of-note-help');original.append(n('summary',first.preview_region==='tail'?'원문 끝부분 보기':'원문 보기'),n('pre',first.before));article.append(original);}
   diff.append(article);
  }
 }
 async function requestApply(force=false){if(!force&&apply.disabled||state.busy||recoveryBusy)return;if(lockHeld&&!state.run){status.textContent=LOCK_WAIT;sync();return;}const epoch=state.epoch,replacing=saveMode()==='replace';let launched=false;state.busy=true;status.textContent=replacing?'원본·영향 범위를 재확인하고 선택한 백업 설정으로 기존 위치에 대치하고 있습니다. 완료 또는 복구 상태를 기다려 주세요.':'원본을 재확인하고 새 사본 폴더를 저장하고 있습니다. 이 작업이 끝날 때까지 기다려 주세요.';sync();publishBusy(1);try{const request={preview_id:state.plan.preview_id,fingerprint:state.plan.fingerprint,selection_fingerprint:state.review.selection_fingerprint,...selectionPayload(),confirm_references:true,...(replacing?{...(scanResumable?{save_mode:'replace'}:{}),confirm_replace:true,create_backup:createBackup()}:{output_root:output.value.trim()})};const value=await api(scanResumable?'notes/structure-start-apply':resumable?'notes/start-apply':'notes/apply',request);if(scanResumable&&value.scan_job_id){launched=true;await followScan(value,epoch);return;}if(resumable&&value.preview_id&&value.worker_active!==undefined){await followApply(value,epoch);return;}if(epoch!==state.epoch){status.textContent=value.state==='completed'?'이전 조건의 적용 완료 응답이 도착했습니다. 저장된 결과·백업은 보존되며 현재 후보의 결과로 표시하지 않습니다. 필요한 경우 기록을 다시 확인하세요.':'이전 조건의 적용 결과를 확인해야 합니다. 현재 후보의 완료로 표시하지 않습니다. 복구 기록을 확인하세요.';document.dispatchEvent(new CustomEvent('omniforge:note-copy-completed',{detail:{mapping_id:value.mapping_id,output_root:value.output_root,stale_context:true}}));return;}receipt.replaceChildren(n('strong',value.state==='completed'?(replacing?'기존 위치 대치 완료':'사본 저장 완료'):'적용 결과 확인 필요'),n('p',value.output_root||'결과 경로 미확인'),n('p','처리 문서 '+(value.documents||[]).length+'개'));excludedAssets(receipt,value);if(value.external_reference_selected_edits>0)receipt.append(n('p','선택한 링크 주소의 개인정보도 가렸습니다.'));if(value.preserved_external_reference_count)receipt.append(n('p',replacing?'외부 참조 '+value.preserved_external_reference_count+'곳 · 폴더 밖 파일 변경 없음':'폴더 밖 참조 '+value.preserved_external_reference_count+'곳 원문 유지 · 사본 위치에 따라 열리지 않을 수 있음'));if(replacing){if(value.create_backup===false||value.backup_requested===false)receipt.append(n('p','백업 만들지 않음 · 사용자 선택'));else receipt.append(n('p',value.original_backed_up===true?'변경 전 원본 백업 확인':'원본 백업 상태 미확인'),n('p','백업 경로: '+(value.backup?.path||'미확인')),n('p','백업 목록 등록: '+(value.backup?.registered===true?'확인':'미확인')),n('p','복구 기록: '+(value.recovery?.status||'미확인')));if(value.recovery?.rollback_available===true)receipt.append(n('p','서버 기록상 되돌리기 가능 · 복구 기록을 다시 확인한 뒤 실행하세요.'));}else receipt.append(n('p',value.source_preserved===true?'원본 보존 확인':'원본 보존 확인 상태 미확인'));for(const doc of value.documents||[])receipt.append(n('small',doc.path||doc.id||''));if(value.mapping_id)receipt.append(n('p','전후 대응 기록은 앱의 로컬 상태에 보존됩니다. 공유 사본에 원래 이름 매핑을 자동 첨부하지 않습니다.'));state.complete=value.state==='completed';state.review=null;confirmed.input.checked=replaceConfirmed.input.checked=false;status.textContent=(epoch===state.epoch?'':'화면 조건 변경 후 ')+(state.complete?'적용 결과를 아래에 보존했습니다. 다시 적용하려면 새 미리보기가 필요합니다.':'완료로 확인되지 않았습니다. 복구 기록을 확인하고 반복 적용하지 마세요.');document.dispatchEvent(new CustomEvent('omniforge:note-copy-completed',{detail:{mapping_id:value.mapping_id,output_root:value.output_root}}));}catch(e){if(scanResumable){state.failure=failureOf(e,!launched);if(!launched){state.applyFailed=true;state.review=null;confirmed.input.checked=false;}status.textContent=readable(e)+(launched?' · 진행 상태를 확인하지 못했어요. [중단·진행 작업 불러오기]로 다시 확인하세요.':' · 적용하지 않았어요. 원본은 그대로예요. 후보를 다시 찾아 주세요.');return;}if(operationError(e))invalidate();state.failure=failureOf(e,(operationError(e)||!replacing)&&!/PUBLICATION_PENDING|PUBLICATION_UNCERTAIN/.test(String(e?.code||e?.message)));if(replacing){state.applyFailed=true;state.review=null;confirmed.input.checked=replaceConfirmed.input.checked=false;}status.textContent=readable(e)+(replacing?' · 대치 완료로 처리하지 않았습니다. 복구 기록을 확인하기 전 같은 작업을 반복하지 마세요.':/PUBLICATION_PENDING|PUBLICATION_UNCERTAIN/.test(String(e?.code||e?.message))?' · 결과 확인 전 새 작업으로 반복하지 마세요.':' · 완료로 처리하지 않았습니다. 원본은 보존됩니다. 원인 확인 후 다시 미리보기/적용하세요.');}finally{state.busy=false;publishBusy(-1);sync();if(replacing&&state.applyFailed&&!scanResumable){recoveryPanel.open=true;void loadRecovery();}}}

 async function scanPage(offset){
  if(state.scanPageBusy||state.busy||state.job?.worker_active||!state.plan)return;
  const epoch=state.epoch,key=state.plan.preview_id,fingerprint=state.plan.fingerprint;state.scanPageBusy=true;renderCandidates();
  try{const value=await api('notes/structure-candidates',{preview_id:key,fingerprint,offset,limit:100});if(epoch!==state.epoch||state.plan?.preview_id!==key)return;state.scanOffset=offset;state.plan.candidates=value.candidates||[];state.plan.candidate_count=value.total;}
  catch(e){if(epoch===state.epoch)status.textContent=readable(e);}
  finally{state.scanPageBusy=false;if(epoch===state.epoch){renderCandidates();showWarnings(state.plan);sync();}}
 }
 function scanOptions(value){
  const opts=value.options;if(!opts)return;
  $('of-links-root').value=opts.root||'';$('of-links-mode').value='local';
  // The server records the folder itself as the base when none was chosen; shown empty, it follows a new folder.
  dependencies.value=opts.dependency_root&&opts.dependency_root!==opts.root?opts.dependency_root:'';guide.input.checked=opts.parent_guidance===true;skipExternal.input.checked=opts.skip_external_assets===true;
  linkFolder.restored(opts.root||'');
 }
 function showScan(value){
  state.job=value;state.scanStatus=value;state.complete=false;jobSummary.hidden=false;
  const replacing=value.save_mode==='replace',saving=SAVING_PHASES.includes(value.phase)||!!value.result?.output_root||!!value.transaction_pending||value.state==='rolled_back';
  stop.textContent=saving?(replacing?'적용 멈추기':'저장 멈추기'):'검사 멈추기';resume.textContent=saving?(value.transaction_pending||value.phase==='committing'?'이어서 마무리하기':replacing?'이어서 적용':'이어서 저장'):'이어서 검사';
  const done=Number(saving?(value.processed||0):(value.checked_documents||0)),total=Number(saving?(value.total||0):(value.total_documents||0));
  const phase=(replacing?{preparing:'원본 확인·백업 준비',staging:'바뀔 폴더 미리 만들기',verifying:'다시 확인',committing:'원본에 확정'}[value.phase]:'')||{preparing:'사본 저장 준비',discovering:'문서 목록 확인',reading:'문서 읽기',linking:'기존 링크 검사',planning:'연결 후보 구성',scanning:'문서 검사',scan:'문서 검사',indexing:'연결 근거 정리',building:'연결 후보 구성',finalizing:'검사 결과 확정',storing:'사본 저장',copying:'사본 저장',verifying:'사본 검증',committing:'사본 확정'}[value.phase]||'구조 검사';
  jobSummary.replaceChildren(n('strong',saving?(replacing?'원본 적용 기록':'사본 저장 기록'):'저장된 구조 검사'),n('p','대상: '+(value.options?.root||value.input_root||'기록된 폴더')),n('p',(saving?(replacing?'처리 파일 ':'저장 파일 '):'검사 문서 ')+done+' / '+total+'개'),n('small',replacing?'바꾸기 전 원본을 백업한 뒤 마지막 단계에서 한 번에 바꿉니다. 그 전에 멈추면 원본은 그대로예요.':'이어서 검사할 때는 저장해 둔 폴더·첨부 범위를 그대로 써요. 원본은 바꾸지 않아요.'));
  const progress=n('progress');progress.setAttribute('aria-label',saving?'적용 진행':'구조 검사 진행');progress.max=Math.max(1,total);progress.value=done;jobSummary.append(progress);
  if(value.state==='rolled_back'){
   state.complete=true;state.review=null;confirmed.input.checked=false;receipt.replaceChildren(n('strong','되돌리기 완료'),n('p',value.options?.root||'기록된 폴더'),n('p','이 적용은 되돌리기 기록에서 적용 전으로 되돌렸어요.'));status.textContent='이 적용은 되돌렸어요. 원본은 적용 전으로 돌아갔어요.';
  }else if(value.state==='completed'&&value.result?.output_root&&replacing){
   const r=value.result;state.complete=true;state.review=null;confirmed.input.checked=false;
   receipt.replaceChildren(n('strong','원본에 적용 완료'),n('p',r.output_root),n('p','추가한 링크 '+Number(r.link_count||0)+'개'+(r.fixed_link_count?' · 고친 그림 링크 '+r.fixed_link_count+'개':'')+' · 바뀐 노트 '+(r.documents||[]).length+'개'+(r.new_documents?' · 새 안내 노트 '+r.new_documents+'개':'')),n('p',r.original_backed_up===true?'바꾸기 전 원본 백업: '+(r.backup?.path||'미확인'):'백업 만들지 않음 · 되돌릴 수 없음'));
   status.textContent='원본에 링크를 더했어요. '+(r.original_backed_up===true?'바꾸기 전 원본은 되돌리기 기록에 남아 있어요.':'백업은 만들지 않았어요.');
  }else if(value.state==='completed'&&value.result?.output_root){
   state.complete=true;state.review=null;confirmed.input.checked=false;receipt.replaceChildren(n('strong','사본 저장 완료'),n('p',value.result.output_root),n('p','저장 문서 '+(value.result.document_count??0)+'개 · 파일 '+(value.result.file_count??total)+'개'));warningBox(receipt,value.result);status.textContent='사본 저장 완료 · 원본과 기존 결과는 보존했습니다.';
  }else if(value.state==='completed'&&value.result){
   scanOptions(value);state.job=null;state.plan=value.result;state.scanAll=true;state.scanExcluded.clear();state.scanSkipSame=true;state.scanSkip=new Set(['same','ai']);state.scanOffset=0;state.context=contextKey();state.review=null;
   state.selected=new Set((state.plan.candidates||[]).filter(c=>c.selectable!==false&&!c.blocked).map(c=>c.id));partial.box.hidden=!state.plan.partial;
   renderCandidates();showWarnings(state.plan);status.textContent=(state.plan.partial?'부분 검사 · 보류 사유를 확인하세요.':'검사 완료')+' · '+done+' / '+total+'개 · 변경 후보 '+selectedCount()+'개. 아직 파일을 저장하지 않았습니다.';
  }else if(value.worker_active){status.textContent=(value.cancel_pending?(saving?'멈춤 요청 처리 중':'검사 중단 요청 처리 중'):phase+' 중')+' · '+done+' / '+total+'개 · 처리 중에는 선택·적용할 수 없습니다.';}
  else if(value.resume_allowed){status.textContent=value.transaction_pending||value.phase==='committing'?'원본 적용이 마지막 단계에서 멈췄어요. [이어서 마무리하기]로 끝내거나, 되돌리기 기록에서 적용 전으로 되돌릴 수 있어요.':saving&&replacing?'적용을 멈췄어요 · 원본은 아직 그대로예요. 이어서 적용하면 남은 단계를 계속해요.':(saving?'저장 중단 · ':'검사 중단 · ')+done+' / '+total+'개 확인. 전체 완료가 아닙니다. 이어서 처리하면 남은 항목을 계속합니다.';}
  else {const error=value.error?readable(typeof value.error==='string'?{code:value.error}:value.error):'';if(saving)state.failure=failureOf({code:value.error||'NOTE_OPERATIONS_IO_ERROR'},value.phase!=='committing'&&!value.transaction_pending);status.textContent=(saving?(replacing?'적용하지 않았어요 · ':'저장하지 않았어요 · '):'검사 미완료 · '+done+' / '+total+'개. ')+(error||'처리 기록을 확인하세요.');}
  sync();document.dispatchEvent(new CustomEvent('omniforge:note-apply-progress',{detail:{tab:'links',...value}}));
 }
 async function followScan(value,epoch){
  if(epoch!==state.epoch)return;showScan(value);
  while(value.worker_active&&epoch===state.epoch){await new Promise(resolve=>setTimeout(resolve,250));value=await api('notes/structure-status',{scan_job_id:value.scan_job_id});if(epoch!==state.epoch)return;showScan(value);}
 }
 async function cancelScan(){
  if(!state.job?.cancel_allowed)return;const epoch=state.epoch,key=state.job.scan_job_id;stop.disabled=true;
  try{await api('notes/structure-cancel',{scan_job_id:key});if(epoch!==state.epoch||state.job?.scan_job_id!==key)return;if(state.job.worker_active)state.job.cancel_pending=true;sync();if(!state.busy)await restoreScan();}
  catch(e){if(epoch===state.epoch&&state.job?.scan_job_id===key)status.textContent=readable(e);}
 }
 async function resumeScan(){
  if(state.busy||recoveryBusy||!state.job?.resume_allowed)return;const epoch=state.epoch,key=state.job.scan_job_id;
  state.busy=true;publishBusy(1);sync();
  try{await followScan(await api('notes/structure-resume',{scan_job_id:key}),epoch);}catch(e){if(epoch===state.epoch)status.textContent=readable(e)+' · 검사 기록과 원본을 보존했습니다.';}finally{state.busy=false;publishBusy(-1);sync();}
 }
 async function restoreScan(quiet=false){
  if(state.busy||recoveryBusy||(quiet&&(state.job||state.plan)))return;const epoch=state.epoch;
  state.busy=true;publishBusy(1);sync();
  try{let value;if(state.job)value=await api('notes/structure-status',{scan_job_id:state.job.scan_job_id});else{const data=await api('notes/structure-jobs',{});value=(data.jobs||[]).find(x=>x.worker_active||x.resume_allowed||x.state==='completed'&&x.result&&!x.result.output_root);}
   if(epoch!==state.epoch)return;if(!value){if(!quiet)status.textContent='이어서 처리할 구조 검사가 없습니다.';return;}
   // Opening the tab brings back the last saved scan only onto an empty folder field or the same folder; a folder
   // chosen since (a relay from another tab, a picker) stays, and the saved job stays in the records.
   const chosen=$('of-links-root').value.trim();if(quiet&&chosen&&!value.worker_active&&chosen!==(value.options?.root||''))return;
   state.plan=null;state.review=null;state.selected.clear();list.replaceChildren();diff.replaceChildren();scanOptions(value);await followScan(value,epoch);
  }catch(e){if(epoch===state.epoch&&!quiet)status.textContent=readable(e);}finally{state.busy=false;publishBusy(-1);sync();}
 }
 function showJob(value){
  if(state.job?.preview_id!==value.preview_id){if(state.recovery?.key!==value.preview_id)state.recovery=null;noticeAck.input.checked=false;}
  state.job=value;state.noticeResult=null;jobSummary.hidden=false;
  const replacing=value.save_mode==='replace',commitStop=isCommitStop(value);
  const ranges=[['include_body','본문'],['include_filenames','파일명'],['include_folders','폴더명']].filter(([key])=>value.options?.[key]).map(([,label])=>label);
  jobSummary.replaceChildren(n('strong','저장된 작업 · '+(replacing?'기존 위치 대치':'새 사본 저장')),...(replacing?[n('p','원래 위치: '+(value.input_root||'미확인'))]:[n('p','대상: '+(value.input_root||'기록된 원본')),n('p','저장 위치: '+(value.result?.output_root||value.output_root||'기록된 사본 위치'))]),n('p','적용 범위: '+(ranges.join(' · ')||'기록된 범위')),n('small',commitStop?'마무리는 저장된 작업 기록대로 진행합니다.':'이어서 적용은 현재 입력칸 대신 이 작업에 저장된 선택·범위·저장 위치를 사용합니다.'));
  const done=Number(value.completed_files??value.processed??0),total=Number(value.total_files??value.total??0);
  const stepIndex={preparing:1,staging:2,committing:3}[value.phase];
  const phase={preparing:'원본·선택 다시 확인',staging:'파일 저장',committing:replacing?'원래 위치로 교체':'사본 확정',completed:'완료'}[value.phase]||'작업 확인';
  const counted=value.phase!=='committing'&&total>0,remaining=done<total?'처리 '+done+' / '+total+'개 · 남은 파일 '+(total-done)+'개':total>0?'파일 '+done+' / '+total+'개 처리 · 남은 일: 마지막 확정':'처리 수 미확인';
  if(total>0)jobSummary.append(n('p','처리 파일 '+done+' / '+total+'개'));
  const batches=value.batches&&Number(value.batches.count)>1?value.batches:null,batchText=batches?Number(batches.count)+'개 묶음으로 나눠 적용해요 · '+Math.min(Number(batches.index)+1,Number(batches.count))+'/'+Number(batches.count)+' 적용 중':'';
  if(batches){const why=n('details',undefined,'of-step-more');why.append(n('summary','왜 나눠 적용하나요?'),n('p','한 묶음에 바뀔 노트 1,000개까지 하위 폴더 단위로 묶어 적용해요.'),n('p','묶음마다 백업과 되돌리기 지점이 따로 남아요. 중간에 멈추면 끝난 묶음은 그대로 두고 다음 묶음부터 이어 가요.'),n('p','이름이 바뀌는 노트·폴더와 그 링크를 고칠 노트는 링크가 끊기지 않게 마지막 한 묶음에서 함께 바꿔요.'));jobSummary.append(n('p',batchText),why);}
  noticeText.textContent='';noticeStep.textContent='';noticeBar.hidden=true;
  const showBar=(max,current)=>{noticeBar.hidden=false;if(current===undefined){noticeBar.removeAttribute?.('value');}else{noticeBar.max=Math.max(1,max);noticeBar.value=Math.min(current,max);}};
  if(value.state==='completed'){
   const result=value.result||{};state.complete=true;state.review=null;
   confirmed.input.checked=replaceConfirmed.input.checked=false;
   receipt.replaceChildren(n('strong',replacing?'기존 위치 대치 완료':'사본 저장 완료'),n('p',result.output_root||value.output_root||''),n('p','처리 파일 '+done+' / '+total+'개'));
   if(Array.isArray(result.batches)&&result.batches.length>1)receipt.append(n('p',result.batches.length+'개 묶음으로 나눠 적용했어요 · 묶음마다 되돌리기 지점이 있어요'));
   receipt.append(...sizeSkipped(result,replacing?'replace':'copy','of-note-held'));
   if(result.external_reference_selected_edits>0)receipt.append(n('p','선택한 링크 주소의 개인정보도 가렸습니다.'));
   if(result.preserved_external_reference_count)receipt.append(n('p',replacing?'외부 참조 '+result.preserved_external_reference_count+'곳 · 폴더 밖 파일 변경 없음':'폴더 밖 참조 '+result.preserved_external_reference_count+'곳 원문 유지 · 사본 위치에 따라 열리지 않을 수 있음'));
   if(result.create_backup===false||result.backup_requested===false)receipt.append(n('p','백업 만들지 않음 · 사용자 선택'));else if(result.backup?.path)receipt.append(n('p','변경 전 원본 백업: '+result.backup.path));
   else receipt.append(n('p',result.source_preserved===true?'원본 보존 확인':'원본·처리 기록은 로컬에 보존됩니다.'));
   noticeTitle.textContent='적용 완료';noticeText.textContent=(replacing?'원래 위치에 적용했습니다.':'새 사본을 저장했습니다.')+(total>0?' 처리 파일 '+done+' / '+total+'개.':'');
   status.textContent='적용 완료 · '+done+' / '+total+'개. 결과와 처리 기록을 보존했습니다.';
   document.dispatchEvent(new CustomEvent('omniforge:note-copy-completed',{detail:{mapping_id:result.mapping_id,output_root:result.output_root}}));
  }else if(value.worker_active){
   noticeTitle.textContent=value.cancel_pending?'중단 요청 처리 중':phase+' 중';
   noticeText.textContent=value.cancel_pending?'처리한 파일까지 보존한 뒤 멈춥니다.':value.phase==='committing'?'마지막 단계라 중단할 수 없습니다. 끝날 때까지 기다려 주세요.':'';
   noticeStep.textContent=(batchText?batchText+' · ':'')+(stepIndex?'3단계 중 '+stepIndex+'단계 · ':'')+phase+(counted?' '+done+' / '+total:'');
   if(value.phase==='committing')showBar(1);else if(total>0)showBar(total,done);
   status.textContent=noticeTitle.textContent+(counted?' · '+done+' / '+total+'개':'')+(value.phase==='committing'?' · 마지막 확정 중에는 중단할 수 없습니다.':'');
  }else if(commitStop){
   receipt.replaceChildren();
   noticeTitle.textContent='마지막 단계(원래 위치로 교체)에서 멈췄습니다';
   noticeStep.textContent='3단계 중 3단계 · '+(total>0?'파일 저장 '+done+' / '+total+'개 끝남 · ':'')+'남은 일: 원래 위치로 교체';
   if(total>0)showBar(total,done);
   renderStoppedRecord();void loadJobRecord().then(()=>loadCheck());
  }else if(value.resume_allowed){
   receipt.replaceChildren();
   noticeTitle.textContent='적용을 멈췄습니다 · 아직 끝나지 않았습니다';
   const applied=Number(batches?.completed||0);
   noticeText.textContent=!replacing?'원본은 바꾸지 않았습니다. 처리한 사본 파일은 보존합니다.':applied>0?'묶음 '+applied+'개는 원래 위치에 적용했어요(묶음마다 되돌리기 기록이 있어요). 이어서 적용하면 다음 묶음부터 계속해요.':['preparing','staging'].includes(value.phase)?'원래 위치의 파일은 아직 바꾸지 않았습니다.':'';
   noticeStep.textContent=(stepIndex?'3단계 중 '+stepIndex+'단계에서 멈춤 · ':'')+remaining;
   if(total>0)showBar(total,done);
   status.textContent='적용 중단 · '+remaining+'. 이어서 적용하면 같은 선택·저장 위치로 계속합니다.';
  }else{
   const code=typeof value.error==='object'?value.error?.code:value.error;
   noticeTitle.textContent='적용이 끝나지 않았습니다';
   noticeText.textContent=(code?readable({code}):'처리 기록을 확인하세요.')+(replacing?' 왼쪽 "대치 백업·복구 기록"에서 상태를 확인하세요.':'');
   status.textContent='적용 미완료 · '+done+' / '+total+'개. '+(code?readable({code}):'처리 기록을 확인하세요.');
  }
  sync();
  document.dispatchEvent(new CustomEvent('omniforge:note-apply-progress',{detail:{tab:id==='of-mask-name-plan'?'mask':'md',...value}}));
 }
 function renderNoticeResult(){const r=state.noticeResult;if(!r)return;noticeTitle.textContent=r.title;noticeText.textContent=r.text;noticeStep.textContent='';noticeBar.hidden=true;}
 function renderStoppedRecord(){
  const job=state.job,rec=state.recovery?.key===job?.preview_id?state.recovery:null,record=rec?.record;
  const lines=[...(record?.source_root&&record.source_root!==job?.input_root?[n('p','복구 기록의 원래 위치: '+record.source_root)]:[]),n('p','변경 전 원본(백업): '+(record?.backup_root||(record&&record.create_backup===false?'백업 만들지 않음 · 앱 작업 기록 안 임시 보관':'미확인')))];
  for(const el of jobSummary.querySelectorAll('p'))if(el.dataset.recovery==='true')el.hidden=true;
  for(const el of lines){el.dataset.recovery='true';jobSummary.append(el);}
  const stopped='마지막 단계에서 멈춤 · ';
  if(!rec||rec.status==='loading'){noticeText.textContent='보관 상태를 확인하고 있습니다…';status.textContent=stopped+'보관 상태 확인 중';return;}
  if(rec.status==='error'||rec.status==='missing'){noticeText.textContent=(rec.status==='error'?'복구 기록을 읽지 못했습니다.':'이 작업의 복구 기록을 찾지 못했습니다.')+' 보관 상태 미확인 · [보관 상태 다시 확인]을 눌러 주세요.';if(rec.code){const el=n('p','확인 실패 코드: '+rec.code);el.dataset.recovery='true';jobSummary.append(el);}status.textContent=stopped+'보관 상태를 다시 확인하세요.';return;}
  const can=recoveryFlags();
  status.textContent=stopped+(record.state==='rolled_back'?'되돌리기 완료로 기록됨':record.state==='completed'?'교체 완료로 기록됨':can.finish&&can.rollback?'교체 마무리 또는 되돌리기를 고르세요.':can.finish?'교체 마무리를 누르세요.':can.rollback?'되돌리기를 누르세요.':'마무리·되돌리기 불가 · [이 작업 닫기]로 닫을 수 있어요.');
  if(record.state==='rolled_back'){noticeTitle.textContent='변경 전으로 되돌린 작업입니다';noticeText.textContent='원래 위치를 변경 전 상태로 되돌렸다고 기록되어 있습니다. 다시 하려면 새 미리보기부터 시작하세요.';return;}
  if(record.state==='completed'){noticeTitle.textContent='교체가 끝난 작업입니다';noticeText.textContent='원래 위치로 교체를 마쳤다고 기록되어 있습니다.';return;}
  if(unrecoverable()){
   // Neither finish nor rollback can pass its checks: say so and offer closing, which leaves every file and record in place.
   const c=checkValue(),codes=[c?.finish?.code,c?.rollback?.code].filter(Boolean).join(' ');
   noticeTitle.textContent='이 작업은 더 이상 마무리하거나 되돌릴 수 없어요';
   noticeText.textContent=(/CHANGED/.test(codes)?'변경 전 원본 보관 폴더나 원래 위치가 그 뒤 다른 작업으로 바뀌었어요. ':/RECORD_INVALID/.test(codes)?'복구 기록을 확인할 수 없어요. ':'')+'파일은 자세히 보기의 위치에 그대로 있어요. [이 작업 닫기]는 화면에서만 닫아요. 작업 기록·백업·파일은 지우거나 바꾸지 않고, 더보기 → 작업 기록에서 다시 볼 수 있어요.';
   if(c){const el=n('p','확인 결과 · 마무리: '+(c.finish?.code||'확인 안 됨')+' · 되돌리기: '+(c.rollback?.code||'확인 안 됨'));el.dataset.recovery='true';jobSummary.append(el);}
   return;}
  noticeText.textContent='원래 위치에 폴더가 없을 수 있습니다. 아래에서 하나를 고를 때까지 이 상태로 남습니다. '+(can.finish&&can.rollback?'변경 전 원본과 처리 결과의 보관 기록이 있으니 둘 중 하나를 고르세요.':can.finish?'교체 마무리만 할 수 있습니다. 되돌리기는 지금 할 수 없습니다.':'변경 전으로 되돌리기만 할 수 있습니다. 교체 마무리는 지금 할 수 없습니다.')+' 실행할 때 파일을 다시 검사합니다.';
 }
 // Server recovery flags, narrowed by the read-only check when it has answered (finish and rollback still check again).
 // A check that could not read the trees (IO_ERROR) proves nothing either way and is ignored.
 function checkValue(){const c=state.check;return c&&c.key===state.job?.preview_id&&c.status==='ready'&&![c.value?.finish?.code,c.value?.rollback?.code].includes('NOTE_OPERATIONS_IO_ERROR')?c.value:null;}
 function recoveryFlags(){const rec=state.recovery?.key===state.job?.preview_id?state.recovery:null,record=rec?.status==='ready'?rec.record:null,c=checkValue();
  return {finish:record?.can_finish===true&&c?.finish?.ok!==false,rollback:record?.can_rollback===true&&c?.rollback?.ok!==false};}
 function unrecoverable(){const rec=state.recovery?.key===state.job?.preview_id?state.recovery:null,record=rec?.status==='ready'?rec.record:null,can=recoveryFlags();
  return isCommitStop(state.job)&&!!record&&!['rolled_back','completed'].includes(record.state)&&!can.finish&&!can.rollback;}
 async function loadCheck(force=false){
  const key=state.job?.preview_id,rec=state.recovery?.key===key?state.recovery:null;
  if(!key||!isCommitStop(state.job)||rec?.status!=='ready'||rec.record.state!=='recovery_needed'||rec.record.can_finish!==true&&rec.record.can_rollback!==true)return;
  if(!force&&state.check?.key===key)return;
  const epoch=state.epoch;state.check={key,status:'loading',value:null};
  try{const value=await api('notes/recovery-check',{preview_id:key});if(epoch!==state.epoch||state.job?.preview_id!==key)return;state.check={key,status:'ready',value};}
  catch(_){if(epoch!==state.epoch||state.job?.preview_id!==key)return;state.check={key,status:'error',value:null};}
  renderStoppedRecord();sync();
 }
 // "이 작업 닫기": the server only marks the job closed; files, backups, the recovery record and the work history stay.
 async function dismissStoppedJob(){
  const job=state.job;if(!job||!unrecoverable()||state.busy||recoveryBusy||operationBusy)return;
  const key=job.preview_id;state.busy=true;publishBusy(1);sync();status.textContent='멈춘 작업을 닫는 중…';
  try{await api('notes/job-dismiss',{preview_id:key,confirm:true});state.busy=false;
   invalidate('멈춘 작업을 닫았어요. 작업 기록·백업·파일은 그대로 있어요.');
   state.noticeResult={title:'멈춘 작업을 닫았어요',text:'작업 기록·백업·파일은 지우거나 바꾸지 않았어요. 더보기 → 작업 기록에서 "닫음"으로 다시 볼 수 있어요.'};renderNoticeResult();}
  catch(e){status.textContent=readable(e)+' · 작업을 닫지 않았어요.';}
  finally{state.busy=false;publishBusy(-1);sync();}
 }
 // A stopped job from another folder does not take over a newer screen; it waits behind a small notice.
 function otherFolder(job){const b=w.batchSnapshot?.(id==='of-mask-name-plan'?'mask':'md');if(!b||!job)return false;
  const trim=v=>String(v||'').replace(/\/+$/,''),input=trim(b.input),jobId=b.job?.id||'';
  if(!jobId&&!input)return false;return !(jobId&&jobId===job.batch_job_id)&&input!==trim(job.input_root);}
 function renderParked(){const job=state.parked;if(!job||state.job)return;state.noticeResult=null;
  noticeTitle.textContent='다른 폴더에서 멈춘 작업이 있어요';noticeText.textContent='폴더 ‘'+(String(job.input_root||'').split('/').filter(Boolean).at(-1)||'미확인')+'’ · 지금 화면은 그대로 둬요. [멈춘 작업 보기]로 열거나 더보기 → 작업 기록에서 찾을 수 있어요.';
  noticeStep.textContent='';noticeBar.hidden=true;jobSummary.hidden=true;jobSummary.replaceChildren();sync();}
 function parkIfStale(){if(!state.auto||!state.job||state.job.worker_active||state.job.cancel_pending||state.busy||!otherFolder(state.job))return;
  const job=state.job;invalidate('다른 폴더의 새 화면을 보여 줘요. 멈춘 작업은 기록에 그대로 있어요.');state.parked=job;renderParked();}
 async function loadJobRecord(force=false){
  const key=state.job?.preview_id;if(!key||!isCommitStop(state.job))return;
  if(!force&&state.recovery?.key===key)return;
  const epoch=state.epoch;state.recovery={key,status:'loading',record:null};renderStoppedRecord();sync();
  try{const value=await api('notes/recovery-list',{});if(epoch!==state.epoch||state.job?.preview_id!==key)return;renderRecoveryRows(value);const record=(value.records||[]).find(r=>r.preview_id===key)||null;state.recovery={key,status:record?'ready':'missing',record};}
  catch(e){if(epoch!==state.epoch||state.job?.preview_id!==key)return;state.recovery={key,status:'error',record:null,code:String(e?.code||e?.message||'')};}
  renderStoppedRecord();sync();
 }
 async function rollbackStoppedJob(){
  const job=state.job,record=state.recovery?.key===job?.preview_id?state.recovery.record:null;
  if(!record||record.can_rollback!==true||!noticeAck.input.checked||state.busy||recoveryBusy||operationBusy)return;
  status.textContent='변경 전으로 되돌리는 중 · 결과를 기다려 주세요.';
  try{const result=await recoverRecord(record,'rollback');const done=result.state==='rolled_back';
   state.noticeResult={title:done?'변경 전으로 되돌렸습니다':'되돌리기 완료로 확인되지 않았습니다',text:done?'원래 위치를 변경 전 상태로 되돌렸습니다. 다시 하려면 새 미리보기부터 시작하세요.':'복구 기록을 다시 확인하세요. 같은 작업을 반복하지 마세요.'};
   jobSummary.replaceChildren(n('p','원래 위치: '+(result.output_root||record.source_root||'미확인')),n('p','처리한 결과 보관 위치: '+(result.backup?.path||'미확인')));jobSummary.hidden=false;renderNoticeResult();
   status.textContent=done?'되돌리기 완료 · 다시 하려면 새 미리보기부터 시작하세요.':'되돌리기 완료로 확인되지 않았습니다. 복구 기록을 다시 확인하세요.';}
  catch(e){status.textContent=readable(e)+' · 되돌리기 완료로 처리하지 않았습니다. 보관 상태를 다시 확인하세요.';state.recovery={...state.recovery,status:'error',code:String(e?.code||e?.message||'')};renderStoppedRecord();status.textContent='되돌리지 못했습니다'+(e?.code||e?.message?' · '+String(e.code||e.message):'')+' · 보관 상태를 다시 확인하세요.';}
  finally{sync();}
 }
 async function followApply(value,epoch){
  if(epoch!==state.epoch)return;
  showJob(value);
  while(value.worker_active&&epoch===state.epoch){
   await new Promise(resolve=>setTimeout(resolve,250));
   value=await api('notes/job-status',{preview_id:value.preview_id});
   if(epoch!==state.epoch)return;showJob(value);
  }
 }
 async function cancelApply(){
  if(!state.job?.cancel_allowed)return;
  const epoch=state.epoch,key=state.job.preview_id;stop.disabled=true;
  try{await api('notes/cancel',{preview_id:key});if(epoch!==state.epoch||state.job?.preview_id!==key)return;if(state.job.worker_active){state.job.cancel_pending=true;sync();if(!state.busy)await restoreApply();}}
  catch(e){if(epoch===state.epoch&&state.job?.worker_active)status.textContent=readable(e);}
 }

 async function resumeApply(){
  if(state.busy||recoveryBusy||!state.job?.resume_allowed)return;
  state.busy=true;publishBusy(1);sync();const epoch=state.epoch;
  try{await followApply(await api('notes/resume',{preview_id:state.job.preview_id}),epoch);}
  catch(e){status.textContent=readable(e)+' · 원본과 처리 결과를 보존했습니다.';}
  finally{state.busy=false;publishBusy(-1);sync();}
 }
 async function restoreApply(quiet=false){
  if(scanResumable)return restoreScan(quiet);
  if(!resumable||state.busy||recoveryBusy||(quiet&&state.job))return;
  const epoch=state.epoch,tab=id==='of-mask-name-plan'?'mask':'md';
  state.busy=true;publishBusy(1);sync();
  try{
   if(state.job){await followApply(await api('notes/job-status',{preview_id:state.job.preview_id}),epoch);return;}
   const data=await api('notes/jobs',{});
   if(epoch!==state.epoch)return;
   // 4단위: ② also owns the typed-rule (md) apply jobs, old and new.
   let jobs=(data.jobs||[]).filter(j=>(j.batch_kind===tab||tab==='mask'&&j.batch_kind==='md')&&(j.worker_active||!j.dismissed&&j.resume_allowed)),records=null;
   // A stopped replacement already finished or rolled back from its recovery record needs no further action.
   if(jobs.some(isCommitStop)){try{records=(await api('notes/recovery-list',{})).records||[];}catch{records=null;}if(epoch!==state.epoch)return;if(records){renderRecoveryRows({records});jobs=jobs.filter(j=>!isCommitStop(j)||!records.some(r=>r.preview_id===j.preview_id&&['rolled_back','completed'].includes(r.state)));}}
   if(!jobs.length){if(!quiet)status.textContent='이 탭에서 이어서 처리할 적용 작업이 없습니다.';return;}
   const value=quiet?jobs.find(j=>j.worker_active)||jobs[0]:jobs.find(j=>j.preview_id===state.parked?.preview_id)||jobs[0];
   if(quiet&&!value.worker_active&&otherFolder(value)){state.parked=value;renderParked();return;}
   state.parked=null;state.auto=quiet;state.plan=null;if(records&&isCommitStop(value)){const record=records.find(r=>r.preview_id===value.preview_id)||null;state.recovery={key:value.preview_id,status:record?'ready':'missing',record};}state.review=null;state.selected.clear();list.replaceChildren();diff.replaceChildren();
   await followApply(value,epoch);
  }catch(e){if(!quiet)status.textContent=readable(e);}
  finally{state.busy=false;publishBusy(-1);sync();}
 }
 // Step undo: a finished structure scan comes back only when the server still has it, unapplied, for this same folder.
 async function restoreScanJob(key,rootPath){
  if(!scanResumable||state.busy||recoveryBusy||state.job?.worker_active||!/^[a-f0-9]{32}$/.test(key||''))return false;const epoch=state.epoch;let value;
  try{value=await api('notes/structure-status',{scan_job_id:key});}catch(_){return false;}
  if(epoch!==state.epoch||value.worker_active||value.state!=='completed'||!value.result||value.result.output_root||value.options?.root!==rootPath)return false;
  state.busy=true;publishBusy(1);sync();try{state.plan=null;state.review=null;state.selected.clear();list.replaceChildren();diff.replaceChildren();await followScan(value,epoch);}catch(_){return false;}finally{state.busy=false;publishBusy(-1);sync();}
  return epoch===state.epoch&&!!state.plan;
 }
 confirmed.input.onchange=replaceConfirmed.input.onchange=partial.input.onchange=sync;output.addEventListener('input',()=>outputChanged());lockSyncs.add(sync);sync();return{state,sync,syncNotice,structureView,restoreScanJob,unconfirm:()=>{confirmed.input.checked=false;sync();},parkIfStale,controls:{kinds,review,apply,reselect,stop,resume,restore,confirmed:confirmed.box,confirmInput:confirmed.input,storage,applyReason,steps,receipt,jobSummary,list,diff},blocking:()=>{const rec=state.recovery?.key===state.job?.preview_id?state.recovery:null;return isCommitStop(state.job)&&!['rolled_back','completed'].includes(rec?.record?.state);},invalidate,abandon,output,prepare,status,restoreApply,actionDock,notice};
}
// Local structure mode has its own two-column candidate/review flow; AI prompt mode stays separate.
const guide=check('of-links-parent-guide','필요한 경우 상위 폴더 안내 노트 사본 추가');$('of-local-links-options').append(guide.box,help('목차·링크 근거와 중복 제외 안내','같은 폴더의 겹치는 목차·기존 링크 근거만 사용합니다. 의미 관련성은 검토하세요. 기존 링크/안내 중복은 제외합니다.'));
const dependencies=n('input');dependencies.id='of-links-dependency-root';dependencies.placeholder='선택 사항 · 노트와 첨부를 함께 포함하는 공통 상위 폴더';
// On by default: notes that point outside the folder (../첨부) would otherwise stop the whole scan; what is left out is listed.
const skipExternal=check('of-links-skip-external-assets','외부 첨부 제외하고 계속 (추천)');
skipExternal.input.checked=true;
// The one place where a structure folder change is settled. Every way the folder changes (picker, drop, typed path
// once confirmed, the path entry, undo, a finished tab's "이 결과로 노트끼리 잇기", a saved job brought back) ends in
// settle(), and the settings that belonged to the previous folder follow the new one: an attachment base that no longer
// holds the folder goes back to the folder itself, and options a saved job brought back (안내 노트, 외부 첨부 제외)
// return to their defaults. What the user set on this screen stays. The result says what changed, for the undo bar.
const linkFolder=(()=>{let folder='',fromJob=false;return{
 restored(root){folder=String(root||'').trim();fromJob=true;},
 // Undo puts the earlier folder back together with its own settings (step_common keeps them).
 moved(root){folder=String(root||'').trim();fromJob=false;},
 owned(){fromJob=false;},
 settle(next){
  next=String(next||'').trim();if(!next||next===folder)return '';
  const a=window.OmniForgeStepCommon?.model?.alignBase?.(dependencies.value,next),base=!!a?.changed,job=fromJob&&(guide.input.checked||!skipExternal.input.checked);
  if(base)dependencies.value=a.value;if(job){guide.input.checked=false;skipExternal.input.checked=true;}
  folder=next;fromJob=false;
  return base&&job?'dependency-options':base?'dependency':job?'options':'';
 }};})();
const dependencyKey=()=>JSON.stringify([$ ('of-links-root').value.trim(),$('of-links-mode').value,guide.input.checked,dependencies.value.trim(),skipExternal.input.checked]);
const dependencyChoose=button('첨부 기준 폴더 고르기',async()=>{if(local.state.busy||local.state.job?.worker_active||local.state.job?.cancel_pending||recoveryBusy)return;const epoch=local.state.epoch,key=dependencyKey();local.state.busy=true;local.sync();publishBusy(1);try{const selected=await w.pickFolder();if(epoch!==local.state.epoch||key!==dependencyKey())return;if(selected?.path){dependencies.value=selected.path;local.invalidate();}else local.status.textContent='폴더 선택을 취소했습니다. 이전 첨부 기준 폴더는 유지합니다.';}catch(e){if(epoch===local.state.epoch&&key===dependencyKey())local.status.textContent=readable(e);}finally{local.state.busy=false;publishBusy(-1);local.sync();}});dependencyChoose.id='of-links-dependency-choose';
const dependencyHelp=n('details',undefined,'of-note-help');dependencyHelp.append(n('summary','첨부가 노트 폴더 밖에 있을 때'),n('p','로컬 분석도 링크가 끊기지 않도록 첨부 범위를 확인합니다. ../첨부처럼 바깥을 참조하면 공통 상위 폴더를 직접 지정하세요. 분석 대상 노트 폴더는 유지합니다.'),field('첨부 포함 기준 폴더',dependencies),dependencyChoose);$('of-local-links-options').append(dependencyHelp,skipExternal.box,n('p','사본으로 저장할 때: 선택한 폴더 밖을 가리키는 상대경로 첨부와 MD 문서는 복사하지 않습니다. 원래 문장·링크는 보존하며 사본에서 해당 링크가 열리지 않을 수 있습니다.','of-note'));skipExternal.input.onchange=()=>{if(local.state.busy||local.state.job?.worker_active||local.state.job?.cancel_pending||recoveryBusy)return;local.invalidate('외부 첨부 포함 조건이 바뀌었습니다. 미리보기부터 다시 확인하세요.');};dependencies.addEventListener('input',linkFolder.owned);skipExternal.input.addEventListener('change',linkFolder.owned);dependencies.oninput=()=>{if(!local.state.busy&&!local.state.job?.worker_active&&!local.state.job?.cancel_pending&&!recoveryBusy)local.invalidate();};
// Structure save choice: the original folder by default (with a backup as the restore point); a copy stays available.
const linkSave={mode:'replace'},linkChoice=n('fieldset',undefined,'of-note-save-choice'),linkBackup=check('of-links-create-backup','적용 전 백업 만들기 (되돌리기 지점)',true);linkChoice.id='of-links-save-choice';linkChoice.append(n('legend','어디에 적용할까요?'));
for(const [value,label,hint] of [['replace','원본에 바로 적용','노트 끝에 링크를 더해 원래 파일을 바꿔요. 바꾸기 전 원본은 백업해 두고, 되돌리기 기록에서 되돌릴 수 있어요.'],['copy','사본으로 저장 (고급)','원본은 그대로 두고, 고른 폴더 안에 새 사본을 만들어요.']]){
 const option=n('label',undefined,'of-note-save-option'),radio=n('input'),text=n('span',label);radio.type='radio';radio.name='of-links-save';radio.value=value;radio.id='of-links-save-'+(value==='replace'?'original':'copy');radio.checked=value===linkSave.mode;text.append(n('small',hint));option.append(radio,text);linkChoice.append(option);
 radio.onchange=()=>{if(!radio.checked||radio.disabled||linkSave.mode===value)return;linkSave.mode=value;local.unconfirm();};
}
linkBackup.input.onchange=()=>local.unconfirm();
function setLinkSave(value){linkSave.mode=value;for(const radio of linkChoice.querySelectorAll('input'))radio.checked=radio.value===value;linkBackup.input.checked=true;}
let structureSteps=null;
let local;local=planUI({id:'of-link-plan',options:$('of-local-links-options'),results:$('of-local-links-results'),previewLabel:'관련 노트 후보 보기',action:'notes/structure-preview',payload:()=>({root:$('of-links-root').value.trim(),recursive:true,parent_guidance:guide.input.checked,skip_external_assets:skipExternal.input.checked,...(dependencies.value.trim()?{dependency_root:dependencies.value.trim()}:{})}),contextKey:dependencyKey,saveMode:()=>linkSave.mode,createBackup:()=>linkBackup.input.checked,available:()=>!$('of-links-root').value.trim().startsWith('/')?'먼저 왼쪽에서 폴더를 고르세요.':'',onchange:()=>{if(!local)return;const lock=local.state.busy||local.state.job?.worker_active||local.state.job?.cancel_pending||recoveryBusy;for(const el of [$('of-links-root'),$('of-links-mode'),guide.input,dependencies,dependencyChoose,skipExternal.input])el.disabled=lock;for(const el of [...linkChoice.querySelectorAll('input'),linkBackup.input])el.disabled=lock||!!local.state.job||local.state.complete;linkBackup.box.hidden=linkSave.mode!=='replace';structureSteps?.refresh();}});
// The error fix "첨부 기준 폴더를 이 폴더로 맞추기" (ux_shell.js): empty base = the folder itself, then look again (read only).
window.OmniForgeStructureDependency={useFolder:()=>{if(local.state.busy||local.state.job?.worker_active||local.state.job?.cancel_pending||recoveryBusy)return false;dependencies.value='';local.invalidate('첨부 기준 폴더를 정리할 폴더로 맞췄어요. 관련 노트 후보를 다시 찾아요.');if(!local.prepare.disabled)local.prepare.click();return true;}};
const structureChanged=()=>{if(!local.state.busy&&!local.state.job?.worker_active&&!local.state.job?.cancel_pending)local.invalidate(local.state.plan?'조건이 바뀌었습니다. [관련 노트 후보 보기]를 다시 누르세요.':'다음 단계: [관련 노트 후보 보기]를 누르세요.');};guide.input.onchange=structureChanged;guide.input.addEventListener('change',linkFolder.owned);document.addEventListener('omniforge:structure-input-invalidated',structureChanged);
// Filename scope reuses the existing checked MD preview/rules, without replacing the body-only flow.
const scopes={},filenameResults=n('section',undefined,'of-note-filename-results');filenameResults.id='of-note-filename-results';filenameResults.hidden=true;$('of-results').before(filenameResults);
const finishHome=$('of-finish').parentElement;let activeTab='';const showBodyByTab={md:false,mask:false};
const fileHeading=n('div',undefined,'of-note-result-heading'),fileTitle=n('h3','파일명·사본 변경 후보'),bodyToggle=button('본문 검사 목록 보기',()=>{const tab=w.snapshot().tab;showBodyByTab[tab]=!showBodyByTab[tab];syncFilenameView();});const collapseCandidates=button('카드 접기',()=>{const collapsed=filenameResults.dataset.collapsed!=='true';filenameResults.dataset.collapsed=String(collapsed);collapseCandidates.textContent=collapsed?'카드 펼치기':'카드 접기';collapseCandidates.setAttribute('aria-expanded',String(!collapsed));});collapseCandidates.id='of-candidate-collapse';collapseCandidates.setAttribute('aria-expanded','true');fileHeading.append(fileTitle,bodyToggle,collapseCandidates);filenameResults.append(fileHeading);
// MD shows its save choice on screen; the batch save mode stays the single source of truth.
function saveChoice(tab,mode){
 const box=n('fieldset',undefined,'of-note-save-choice'),settings=button('ZIP으로 받기 등 설정',()=>$('of-save-options').click());box.id='of-'+tab+'-save-choice';settings.id='of-'+tab+'-save-settings';settings.classList.add('link');box.append(n('legend','저장 방식'));
 for(const [value,label,hint] of [['original','원본에 적용','원래 파일을 바꿉니다. 적용 전 백업으로 되돌릴 수 있습니다.'],['copy','사본으로 저장','원본은 그대로 두고 고른 폴더 안 새 사본 폴더에 저장합니다.']]){
  const option=n('label',undefined,'of-note-save-option'),radio=n('input'),text=n('span',label),small=n('small',hint);radio.type='radio';radio.name='of-'+tab+'-save';radio.value=value;radio.id='of-'+tab+'-save-'+value;small.id=radio.id+'-hint';text.append(small);option.append(radio,text);box.append(option);
  radio.onchange=()=>{if(!radio.checked||radio.disabled)return;w.setBatchSaveMode?.(tab,value);mode.value=value==='original'?'replace':'copy';mode.onchange?.();};
 }
 box.append(settings);return box;
}
function syncSaveChoice(tab,snap,lock){
 const box=$('of-'+tab+'-save-choice');if(!box)return;const saveMode=snap?.saveMode||'original',s=scopes[tab],want=saveMode==='original'?'replace':'copy';
 // A change from the copy/ZIP dialog must not leave candidates prepared for the other save mode.
 if(s&&!lock&&!snap?.job?.partial_preview_available&&!s.controller.state.job&&s.mode.value!==want){s.mode.value=want;s.controller.invalidate('저장 방식이 바뀌었습니다. 변경 후보를 다시 확인하세요.');}box.hidden=$('of-md-operation')?.value==='find';
 $('of-'+tab+'-save-original').checked=saveMode==='original';$('of-'+tab+'-save-copy').checked=saveMode!=='original';$('of-'+tab+'-save-copy-hint').textContent=saveMode==='zip'?'원본은 그대로 두고 ZIP 파일로 내려받습니다.':'원본은 그대로 두고 고른 폴더 안 새 사본 폴더에 저장합니다.';
 for(const id of ['save-original','save-copy','save-settings'])$('of-'+tab+'-'+id).disabled=lock;$('of-'+tab+'-save-settings').hidden=saveMode==='original';
}
for(const tab of ['md','mask']){
 let backupHelp;const isMask=tab==='mask',section=n('section',undefined,'of-note-scope'),body=check('of-'+tab+'-scope-body','본문',true),filename=check('of-'+tab+'-scope-filename','MD 파일명',isMask),folder=check('of-'+tab+'-scope-folder','하위 폴더명',isMask),attachment=check('of-'+tab+'-scope-attachment','첨부 파일 이름 (그림·PDF 등)',false),mode=n('select'),backup=check('of-'+tab+'-create-backup','적용 전 백업 만들기',true),opts=n('div'),results=n('div');mode.id='of-'+tab+'-save-mode';mode.append(new Option('기존 위치에 적용','replace'),new Option('새 사본으로 저장','copy'));mode.value='replace';opts.hidden=!isMask;results.hidden=true;section.append(n('strong','적용 범위'),body.box,filename.box);if(isMask)section.append(folder.box,attachment.box);section.append(n('small',isMask?'선택한 범위에 같은 가림 규칙을 적용합니다.':'본문·파일명에 같은 규칙을 적용합니다.'),help('범위·저장 안내',isMask?'선택한 기준 폴더 이름은 유지하고 하위 폴더만 변경합니다. 폴더 그룹을 선택하면 그 안의 첨부·숨김 파일도 내용 가림 없이 함께 경로가 이동합니다. 선택 폴더 안의 MD 링크·첨부 경로를 검사하지만 폴더 밖에서 들어오는 링크는 검사할 수 없습니다. 첨부 파일 이름을 켜면 선택 폴더 안 그림·PDF 등의 이름도 같은 규칙으로 가리고 그 파일을 가리키는 링크를 함께 고칩니다. 폴더 밖 첨부의 이름은 바꾸지 않습니다. 관련 자료를 포함하는 Vault 또는 공통 상위 폴더를 선택하세요. 기존 위치 적용은 영향 검토 후 실행하며 백업 여부를 선택할 수 있습니다. 사본을 선택하면 원본을 유지합니다. 범위·저장 방식은 현재 화면에만 유지됩니다.':'원본에 적용하면 변경 후보와 전후를 확인한 뒤 바꿉니다. 적용 전 백업을 켜 두면 되돌릴 수 있습니다. 사본으로 저장하면 원본은 그대로 둡니다. 범위와 사본 경로는 이 화면에서만 유지되며 변환 작업 설정 파일에는 저장하지 않습니다.'));if(!isMask)section.append(saveChoice(tab,mode));section.append(field('적용 방식',mode),backup.box,backupHelp=help('대치 백업 저장 위치','백업을 선택하면 변경 전 원본을 앱 지원 폴더(~/Library/Application Support/OmniForge/노트 백업) 아래 작업별 폴더에 보존하며 경로가 결과에 표시됩니다. 선택하지 않으면 새 백업 없이 원본에 적용합니다. 기존 백업은 유지합니다.')); section.append(opts);$('of-'+tab+'-options').prepend(section);filenameResults.append(results);
 let controller,pausedModeJob='',lastBatchSaveMode='';const snapshot=()=>w.batchSnapshot?.(tab),enabled=()=>isMask||$('of-md-operation')?.value!=='find'&&(filename.input.checked||snapshot()?.job?.partial_preview_available===true||snapshot()?.saveMode==='original'||snapshot()?.saveMode==='copy'&&!snapshot()?.job?.path||mode.value==='replace'),contextKey=()=>{const b=snapshot(),j=b?.job||{};return JSON.stringify([b?.epoch,b?.input,b?.historyOnly,j.id,j.fingerprint,j.state,j.included_matches,j.excluded_matches,b?.ackPartial,body.input.checked,filename.input.checked,folder.input.checked,attachment.input.checked,mode.value,backup.input.checked]);};
 const partialHint=n('p','중단 전 확인한 문서의 선택 항목을 원본에 적용하거나 사본에 저장할 수 있습니다. 미검사 문서는 그대로 보존하며 남은 검사는 이어갈 수 있습니다.','of-note');partialHint.hidden=true;section.append(partialHint);
 const available=()=>{const b=snapshot(),paused=b?.job?.partial_preview_available===true;partialHint.hidden=!paused;if(!isMask&&b?.saveMode!==lastBatchSaveMode){lastBatchSaveMode=b?.saveMode;mode.value=b?.saveMode==='original'?'replace':'copy';}if(!isMask&&paused&&pausedModeJob!==b.job.id){pausedModeJob=b.job.id;mode.value=b.saveMode==='copy'?'copy':'replace';}mode.disabled=!!b?.locked;if(!b)return '본문 검사 상태를 읽지 못했습니다. 화면을 다시 여세요.';if(b.locked)return '본문 검사·저장 중입니다. 끝난 뒤 변경 후보를 확인하세요.';if(b.historyOnly)return '이전 작업은 읽기 전용입니다. 현재 규칙으로 새 미리보기를 먼저 만드세요.';if(!paused&&!['preview_ready','preview_partial'].includes(b.job?.state))return '먼저 ['+(($('of-main-action')?.textContent||'').trim()||'미리보기')+'] 버튼으로 원본을 검사하세요.';if(!isMask&&(paused||b.job?.state==='preview_partial')&&!b.ackPartial)return '본문 검사 목록에서 확인·미검사 범위를 확인하고 부분 적용을 선택하세요.';if(!body.input.checked&&!filename.input.checked&&!folder.input.checked)return '적용 범위를 하나 이상 선택하세요.';if(!enabled())return '적용 범위와 저장 방식을 선택하세요.';return '';};
 if(isMask)opts.append(help('가림 형식·경로 충돌 안내','홍○동·홍길○·홍○○·(가림) 등 선택한 규칙을 본문·MD 파일명·하위 폴더명에 같이 사용합니다. 이름 가림 글자는 본문·파일·폴더·첨부 이름 모두 ○입니다. 동일 이름·예약 문자·외부 참조는 실제 후보의 보류 사유를 확인하세요. 파일명과 폴더명의 변경은 파일 삭제가 아닙니다.'));
 else opts.append(help('적용 순서·보존 범위','1. [변경 미리보기]로 바뀔 곳 확인 → 2. 저장 방식·백업 선택 → 3. 확인 칸 체크 → 4. [원본에 적용하기] 또는 [사본으로 저장하기]. 적용할 때 바뀔 파일과 링크 영향을 다시 확인한 뒤 바꿉니다. 파일명 문구 삭제는 파일 삭제가 아닙니다. 확장자·상대 폴더는 유지합니다.'));
 controller=planUI({id:'of-'+tab+'-name-plan',options:opts,results,previewLabel:isMask?'가림 범위의 변경 후보 확인':'적용할 변경 후보 확인',action:'notes/rename-preview',payload:()=>({job_id:snapshot().job.id,include_body:body.input.checked,include_filenames:filename.input.checked,ack_partial:isMask||snapshot().ackPartial===true,include_folders:isMask&&folder.input.checked,...(isMask&&attachment.input.checked?{include_attachments:true}:{}),save_mode:mode.value,...(mode.value==='replace'?{create_backup:backup.input.checked}:{})}),contextKey,available,saveMode:()=>mode.value,createBackup:()=>backup.input.checked,direct:()=>!!stepCards,onchange:()=>{if(scopes[tab])syncFilenameView();}});
 const batchAck=check('of-'+tab+'-apply-partial-ack','미검사 문서를 제외하고 확인한 항목만 적용');batchAck.box.hidden=true;batchAck.input.onchange=()=>w.acknowledgePartial?.(tab,batchAck.input.checked);controller.actionDock.prepend(batchAck.box);scopes[tab]={body,filename,folder,attachment,mode,backup,backupHelp,batchAck,enabled,opts,results,controller,contextKey,lastContext:contextKey()};
 for(const control of [body.input,filename.input,folder.input,attachment.input,mode,backup.input])control.onchange=()=>{if(!body.input.checked&&!filename.input.checked&&!folder.input.checked&&!attachment.input.checked)body.input.checked=true;controller.invalidate();showBodyByTab[tab]=false;scopes[tab].lastContext=contextKey();if(!isMask&&control===mode)w.setBatchSaveMode?.(tab,mode.value==='replace'?'original':'copy');if(w.snapshot().tab===tab)$('of-tab-'+tab)?.click();syncFilenameView();};
}
function syncFilenameView(){const tab=w.snapshot().tab;for(const value of Object.values(scopes))value.controller.syncNotice();const recoveryHost=tab==='links'?structureSteps?.recoveryHost():scopes[tab]&&(stepCards?.recoveryHost()||$('of-'+tab+'-options'));if(recoveryHost&&recoveryPanel.parentElement!==recoveryHost)recoveryHost.append(recoveryPanel);const finish=$('of-finish'),finishTarget=tab==='md'?(stepCards?.finishHost()||root.querySelector('.of-side-bottom')):finishHome;if(finish.parentElement!==finishTarget)finishTarget.append(finish);const showBody=!!showBodyByTab[tab],s=scopes[tab],enabled=!!s?.enabled();activeTab=tab;for(const[key,value]of Object.entries(scopes)){const snap=w.batchSnapshot?.(key),lock=!!snap?.locked||value.controller.state.busy||value.controller.state.job?.worker_active||recoveryBusy||value.controller.blocking();for(const input of [value.body.input,value.filename.input,value.folder.input,value.attachment.input,value.mode,value.backup.input])input.disabled=lock;value.backup.box.hidden=value.backupHelp.hidden=!value.enabled()||value.mode.value!=='replace';value.opts.hidden=!value.enabled();if(key==='md'){value.mode.parentElement.hidden=true;syncSaveChoice(key,snap,lock);}value.results.hidden=key!==tab;value.controller.actionDock.hidden=key!==tab||!value.enabled();value.batchAck.box.hidden=key==='mask'||!(snap?.job?.partial_preview_available||snap?.job?.state==='preview_partial');value.batchAck.input.checked=!!snap?.ackPartial;value.batchAck.input.disabled=lock;}
 const showing=enabled&&(!!s.controller.state.plan||!!s.controller.state.job||s.controller.state.busy);filenameResults.hidden=!enabled||!!stepCards&&!showing;bodyToggle.hidden=!showing;bodyToggle.textContent=showBody?'변경 후보 보기':'본문 검사 목록 보기';fileTitle.textContent=tab==='mask'?'가림 범위 · 변경 후보':s?.mode.value==='replace'?'원본에 적용할 변경 후보':'파일명·사본 변경 후보';if(enabled){$('of-finish').hidden=true;$('of-save-options').hidden=true;for(const[key,value]of Object.entries(scopes))value.results.hidden=key!==tab||showBody;$('of-results').hidden=showing&&!showBody;}else $('of-results').hidden=false;if(tab==='mask'){filenameResults.hidden=true;bodyToggle.hidden=true;$('of-results').hidden=false;}const blocked=!!s?.controller.blocking(),main=$('of-main-action');if(blocked)$('of-results').hidden=true;if(main){main.dataset.noteBlocked=String(blocked);main.setAttribute('aria-disabled',String(blocked||main.disabled));}
 for(const[key,value]of Object.entries(scopes))if(key==='mask')$('of-mask-name-plan-report').hidden=tab!=='mask'||!$('of-mask-name-plan-receipt').children.length;
 stepCards?.refresh();
}
// While a replacement waits in its final step, a new preview would only add a second, confusing state.
$('of-main-action')?.addEventListener('click',e=>{const s=scopes[w.snapshot().tab];if(s?.controller.blocking()){e.preventDefault();e.stopImmediatePropagation();s.controller.status.textContent='결과 화면의 안내 카드에서 먼저 교체 마무리 또는 되돌리기를 고르세요.';}},true);
// A mask apply always uses reviewed notes transaction, including body-only scope.
$('of-finish').addEventListener('click',e=>{const s=scopes[w.snapshot().tab];if(s?.enabled()){e.preventDefault();e.stopImmediatePropagation();s.controller.status.textContent='왼쪽 하단의 적용하기 버튼을 사용하세요.';}},true);
document.addEventListener('omniforge:batch-status',e=>{const s=scopes[e.detail?.tab];if(!s)return;const key=s.contextKey();if(key!==s.lastContext&&(!s.controller.state.job||!s.controller.state.job.worker_active&&!s.controller.state.job.resume_allowed)){const before=JSON.parse(s.lastContext||'[]'),after=JSON.parse(key),completed=s.controller.state.complete&&s.controller.state.job?.state==='completed'&&s.controller.state.job.batch_job_id===e.detail?.job?.id&&before[0]===after[0]&&before[1]===after[1];s.lastContext=key;if(!completed)s.controller.invalidate('본문 작업·선택이 바뀌었습니다. 변경 후보를 다시 확인하세요.');}s.controller.sync();syncFilenameView();});
document.addEventListener('omniforge:workspace-rendered',()=>syncFilenameView());
document.addEventListener('omniforge:workspace-context-changed',e=>{for(const[tab,s]of Object.entries(scopes)){if(e.detail?.tab!==tab)continue;s.body.input.checked=true;s.filename.input.checked=s.folder.input.checked=tab==='mask';s.attachment.input.checked=false;if(tab==='mask'||e.detail?.cause==='new')s.mode.value='replace';s.backup.input.checked=true;s.controller.invalidate('작업 화면이 바뀌었습니다. 새 미리보기로 다시 확인하세요.');if(e.detail?.cause==='new')s.controller.output.value='';s.lastContext=s.contextKey();showBodyByTab[tab]=false;}syncFilenameView();});

function canResetNotes(tab){return tab==='links'?!local.state.busy&&!local.state.job?.worker_active&&!local.state.job?.cancel_pending:!scopes[tab]?.controller.state.busy&&!scopes[tab]?.controller.state.job?.worker_active&&!scopes[tab]?.controller.state.job?.cancel_pending&&!recoveryBusy;}
window.OmniForgeNoteOperations={canReset:canResetNotes,canNewTask:canResetNotes,structureSnapshot:()=>{const s=local.state,j=s.scanStatus||{};return {scan_job_id:j.scan_job_id||null,state:j.state||null,phase:j.phase||null,worker_active:!!j.worker_active,cancel_pending:!!j.cancel_pending,resume_allowed:!!j.resume_allowed,processed:Number(j.processed||0),total:Number(j.total||0),checked_documents:Number(j.checked_documents||0),total_documents:Number(j.total_documents||0),candidate_count:Number(s.plan?.candidate_count??s.plan?.candidates?.length??0),offset:s.scanOffset,ready:!!s.plan&&!s.job,complete:s.complete};}};
document.addEventListener('omniforge:workspace-context-changed',e=>{if(['reset','new'].includes(e.detail?.cause)&&e.detail.tab==='links'){linkFolder.owned();dependencies.value='';skipExternal.input.checked=true;setLinkSave('replace');local.invalidate(e.detail.cause==='new'?'새 노트끼리 잇기 작업 · 저장 기록은 보존했습니다.':'노트끼리 잇기 화면 입력만 초기화했습니다. 저장 결과는 유지합니다.');if(e.detail.cause==='new')local.output.value='';}});

const restoredTabs=new Set();
document.addEventListener('omniforge:workspace-rendered',()=>{const tab=w.snapshot().tab,s=tab==='links'?{controller:local}:scopes[tab];if(s&&!restoredTabs.has(tab)){restoredTabs.add(tab);void s.controller.restoreApply(true);}else s?.controller.parkIfStale?.();});
// Recovery actions only become available from explicit server capability flags.
const recoveryPanel=n('details',undefined,'of-note-help'),recoveryRows=n('div'),recoveryStatus=n('p','펼치면 기록을 확인합니다.');recoveryPanel.id='of-mask-recovery';recoveryStatus.id='of-mask-recovery-state';recoveryStatus.setAttribute('role','status');recoveryPanel.append(n('summary','되돌리기 기록 (적용 전 백업)'),recoveryStatus);
const recoveryLabel=value=>({completed:'적용 완료',rolled_back:'되돌리기 완료',prepared:'대치 준비',backed_up:'백업 완료',applying:'대치 중',pending:'확인 대기',failed:'실패 · 기록 확인 필요',uncertain:'결과 미확인',recovery_required:'복구 확인 필요',recovery_needed:'복구 확인 필요'}[value]||'상태 확인 필요 · '+String(value||'미확인'));
function recoveryLock(locked){recoveryBusy=locked;local.sync();recoveryRefresh.disabled=locked;for(const item of recoveryRows.querySelectorAll('button,input'))item.disabled=locked||item.dataset.unavailable==='true';for(const value of Object.values(scopes))value.controller.sync();syncFilenameView();}
// Batch previews whose apply was rolled back: never applied again from the same preview (the server refuses it too).
const undoneJobs=new Set(),undoneChecked=new Set();
async function recoverRecord(record,action){
 if(recoveryBusy||operationBusy)throw Object.assign(Error('NOTE_OPERATIONS_BUSY'),{code:'NOTE_OPERATIONS_BUSY'});
 recoveryLock(true);publishBusy(1);
 try{const result=await api('notes/recover',{preview_id:record.preview_id,recovery_action:action,confirm:true});if(result.state==='rolled_back'&&record.batch_job_id)undoneJobs.add(record.batch_job_id);for(const scope of Object.values(scopes))scope.controller.invalidate('복구 작업 후에는 원본을 새로 검사하세요.');if(!local.state.busy&&!local.state.job?.worker_active){setLinkSave('replace');local.invalidate('되돌리기 기록에서 작업했어요. 후보를 다시 찾아 주세요.');}return result;}
 finally{publishBusy(-1);recoveryLock(false);}
}
// Every original apply with a backup is a restore point: date, tab, folder, notes changed and where the backup is.
const restoreKind={md:'MD 정리',mask:'개인정보 가리기',structure:'노트끼리 잇기',vault_tidy:'볼트 정리'};
const restoreDate=value=>{const d=value?new Date(value):null;return d&&!Number.isNaN(d.getTime())?d.toLocaleString('ko-KR',{year:'numeric',month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'}):'날짜 미확인';};
function renderRecoveryRows(value){
 recoveryRows.replaceChildren();
 for(const record of value.records||[]){const row=n('article',undefined,'of-note-recovery-record'),ack=check('of-recovery-'+record.preview_id,'이 시점의 백업·대상 폴더를 확인했어요. 고른 작업을 실행해요.'),title=n('strong',restoreDate(record.created_at)+' · '+(restoreKind[record.kind]||'노트 정리')+(record.batch&&Number(record.batch.count)>1?' · 묶음 '+(Number(record.batch.index)+1)+'/'+Number(record.batch.count):'')+' · '+recoveryLabel(record.state));row.dataset.kind=record.kind||'unknown';row.dataset.previewId=record.preview_id||'';
  const counts=[Number.isFinite(record.documents)?'바뀐 노트 '+record.documents+'개':'',Number.isFinite(record.link_count)?'링크 '+record.link_count+'개':''].filter(Boolean).join(' · ');
  row.append(title,n('p','대상 폴더: '+(record.source_root||'미확인')),...(record.outside_root?[n('p','밖 폴더: '+record.outside_root)]:[]),...(counts?[n('p',counts)]:[]),n('p','백업 위치: '+(record.backup_root||(record.create_backup===false?'백업 없음 · 되돌릴 수 없음':'미확인'))));if(record.message)row.append(n('small',textReason(record.message)));
  const actions=[['rollback',record.can_rollback,'이 시점으로 되돌리기'],['finish',record.can_finish,'중단된 적용 마무리']].filter(([, can])=>can===true);
  if(!actions.length){row.append(n('small',record.state==='rolled_back'?'이미 되돌린 기록이에요.':record.create_backup===false?'백업이 없어 되돌릴 수 없어요.':'지금은 실행할 수 있는 작업이 없어요. 적용 뒤 노트를 고쳤다면 고친 내용을 지키려고 되돌리기를 막아요.','of-note-hint'));recoveryRows.append(row);continue;}
  row.append(ack.box);
  for(const[action,can,label]of actions){const control=button(label,async()=>{if(recoveryBusy||operationBusy||can!==true||!ack.input.checked)return;recoveryStatus.textContent=label+' 처리 중 · 결과를 기다려 주세요.';try{const result=await recoverRecord(record,action);row.replaceChildren(n('strong',restoreDate(record.created_at)+' · '+(restoreKind[record.kind]||'노트 정리')+' · '+recoveryLabel(result.state)),n('p','대상 폴더: '+(result.output_root||'미확인')),...(result.outside_root?[n('p','밖 폴더: '+result.outside_root)]:[]),n('p',(action==='rollback'?'적용했던 결과 보관 위치: ':'백업: ')+(result.backup?.path||'미확인')),n('p','백업 등록: '+(result.backup?.registered===true?'확인':'미확인')),n('p','복구 상태: '+recoveryLabel(result.recovery?.status)));recoveryStatus.textContent=['completed','rolled_back'].includes(result.state)?(action==='rollback'?'이 시점으로 되돌렸어요. 적용했던 결과도 지우지 않고 보관해요.':'중단된 적용을 마무리했어요.')+' 목록을 다시 확인하면 최신 상태를 볼 수 있어요.':'완료로 확인되지 않았어요. 기록을 다시 확인하세요.';}catch(e){recoveryStatus.textContent=readable(e)+' · 완료로 처리하지 않았어요. 같은 작업을 반복하기 전에 기록을 다시 확인하세요.';}});control.disabled=true;control.dataset.unavailable='true';control.dataset.can='true';row.append(control);ack.input.addEventListener('change',()=>{for(const el of [...row.querySelectorAll('button')].filter(b=>b.dataset.can==='true')){el.dataset.unavailable=String(el.dataset.can!=='true'||!ack.input.checked);el.disabled=recoveryBusy||el.dataset.unavailable==='true';}});}
  recoveryRows.append(row);}
 const total=(value.records||[]).length;recoveryStatus.textContent=total?'되돌리기 지점 '+total+'개 · 최근 순 · 서버가 확인한 작업만 실행할 수 있어요. 백업은 지우지 않아요.':'아직 되돌리기 지점이 없어요. 원본에 적용하면 적용 전 백업이 여기에 남아요.';recoveryLoaded=true;
 document.dispatchEvent(new CustomEvent('omniforge:recovery-rendered',{detail:{total}}));
}
async function loadRecovery(){if(recoveryBusy||operationBusy)return;recoveryLock(true);recoveryStatus.textContent='로컬 대치·백업 기록을 확인하고 있습니다…';try{renderRecoveryRows(await api('notes/recovery-list',{}));}catch(e){recoveryStatus.textContent=readable(e)+' · 기록 조회 실패. 다시 조회할 수 있습니다.';}finally{recoveryLock(false);}}
const recoveryRefresh=button('되돌리기 기록 새로 확인',loadRecovery);recoveryRefresh.id='of-mask-recovery-refresh';recoveryPanel.append(recoveryRefresh,recoveryRows);$('of-mask-options').append(recoveryPanel);
// Opening the panel loads records once; it follows the active note tab (MD or privacy).
recoveryPanel.addEventListener('toggle',()=>{if(recoveryPanel.open&&!recoveryLoaded)void loadRecovery();});

// The mapping selector never guesses old names from masked output names.
const mapping=n('select');mapping.id='of-compare-anonymization';mapping.append(new Option('매핑 사용 안 함',''));const mappingState=n('small');mappingState.id='of-compare-anonymization-state';mappingState.textContent='보존된 로컬 매핑만 사용합니다. 이름·폴더를 역추정하지 않습니다.';
let mappingBusy=false;
async function loadMappings(){if(mappingBusy)return;mappingBusy=true;mapping.disabled=true;mappingState.textContent='보존된 매핑 기록을 확인하고 있습니다…';try{const value=await api('notes/mappings',{}),chosen=mapping.value;mapping.replaceChildren(new Option('매핑 사용 안 함',''));for(const item of value.mappings||[]){const count=Array.isArray(item.documents)?item.documents.length:item.documents??'미확인';mapping.append(new Option((item.created_at?new Date(item.created_at).toLocaleString('ko-KR')+' · ':'')+count+'문서 · '+(item.status==='recorded_unverified'?'보존 기록 · 비교 시 재검증':item.status||'검증은 비교 시 실행')+' · '+item.output_root,item.id));}if(chosen&&!Array.from(mapping.options).some(x=>x.value===chosen))mapping.append(new Option('선택 기록 확인 필요 · '+chosen,chosen));mapping.value=chosen;mappingState.textContent='매핑 '+(value.mappings||[]).length+'개 · 원래 이름이 포함된 기록은 공유 결과에 자동 첨부하지 않습니다. 현재 B·파일 해시는 비교 적용 시 검증합니다.';}catch(e){mappingState.textContent=readable(e)+' · 기록 목록 확인 실패. 다시 불러올 수 있습니다.';}finally{mappingBusy=false;mapping.disabled=w.snapshot().conversionLocked;}}
const mappingRefresh=button('보존 매핑 불러오기',loadMappings);$('of-compare-options').append(field('가림 전후 A/B 대응 · 선택',mapping),mappingRefresh,mappingState,n('small','PDF 등 원본 → 변환 MD → 가림 사본의 대응은 앱의 변환 영수증·출처 기록이 있어야 확인합니다. 근거가 없으면 확인 필요로 보류하며 이름으로 역추정하지 않습니다. 폴더명 변경이 포함된 기록은 전체 상대 경로와 실제 파일 근거로 확인합니다. 현재 이름만으로 원래 경로를 추정하지 않습니다.'));mapping.onchange=()=>w.markCompareDirty();
document.addEventListener('omniforge:restored-settings',()=>{const id=w.snapshot().compare?.anonymization_mapping_id||'';if(id&&!Array.from(mapping.options).some(x=>x.value===id))mapping.append(new Option('저장된 매핑 · 비교 시 확인',id));mapping.value=id;});
document.addEventListener('omniforge:workspace-status',()=>{mapping.disabled=mappingBusy||w.snapshot().conversionLocked;mappingRefresh.disabled=mappingBusy||w.snapshot().conversionLocked;});
document.addEventListener('omniforge:note-copy-completed',()=>{mappingState.textContent='새 사본 대응 기록이 있을 수 있습니다. 보존 매핑 불러오기로 목록을 갱신하세요.';});
// Structure step cards (approved test view): ① folder → ② link candidates → ③ apply, in the left card.
// The right card keeps the candidate list and the review; controls move here unchanged (ids and handlers stay).
// Card heads keep one line; the whole folder path is the tooltip (flow_steps.js).
function summaryText(el,text,full){const F=window.OmniForgeFlowSteps;if(F?.setSummary)F.setSummary(el,text,full);else el.textContent=text;}
// Folder risk grade codes, shared by the 노트끼리 잇기 picker and the MD/privacy one.
const gradeCodes={WORKSPACE_GRADES_VALUE_INVALID:'등급은 1·2·3 중에서 고르세요.',GRADES_VALUE_INVALID:'등급은 1·2·3 중에서 고르세요.',GRADES_SETTINGS_INVALID:'등급 설정 파일을 읽지 못했어요. 안전하게 모든 노트를 등급 미확인으로 다뤄요.'};
const gradeReadable=e=>gradeCodes[String(e?.code||e?.message||'')]||readable(e);
function installStructureSteps(){
 const left=$('of-links-options'),path=$('of-links-root'),more=$('of-links-more');if(!left||!path)return null;
 const c=local.controls,memory={peek:{}},homes=new Map(),names={1:'폴더 고르기',2:'연결 후보 확인',3:'적용'},box=n('div',undefined,'of-steps of-links-steps'),cards={};box.id='of-links-steps';box.dataset.linksView='local';
 for(const k of [1,2,3]){
  const card=n('section',undefined,'of-step-card'),head=n('div',undefined,'of-step-head'),num=n('span',String(k),'of-step-num'),name=n('strong',names[k]),sum=n('span',undefined,'of-step-sum'),fix=button('고치기',()=>go(k)),peek=n('div',undefined,'of-step-peek'),body=n('div',undefined,'of-step-body'),content=n('div',undefined,'of-step-content'),actions=n('div',undefined,'of-step-actions');
  card.id='of-links-step-'+k;name.id=card.id+'-title';sum.id=card.id+'-summary';fix.id=card.id+'-fix';fix.className='of-step-fix';actions.id=card.id+'-actions';body.id=card.id+'-body';peek.id=card.id+'-peek';peek.hidden=true;num.setAttribute('aria-hidden','true');card.setAttribute('aria-labelledby',name.id);
  head.addEventListener('click',e=>{if(!e.target?.closest?.('.of-step-fix'))togglePeek(k);});head.addEventListener('keydown',e=>{if((e.key==='Enter'||e.key===' ')&&e.target===head){e.preventDefault();togglePeek(k);}});
  head.append(num,name,sum,fix);body.append(content,actions);card.append(head,peek,body);box.append(card);cards[k]={card,head,num,name,sum,fix,peek,body,content,actions};
 }
 const recoveryHost=n('div',undefined,'of-step-recovery');recoveryHost.id='of-links-recovery-host';box.append(recoveryHost);
 const ai=[...(left.children||[])].find(x=>x.dataset?.linksView==='ai');if(ai&&ai.parentElement===left&&left.insertBefore)left.insertBefore(box,ai);else left.append(box);
 function place(node,host){if(!node)return;if(!homes.has(node)&&node.parentElement&&node.before){const mark=document.createComment?.('links-step-home');if(mark){node.before(mark);homes.set(node,mark);}}if(node.parentElement!==host)host.append(node);}
 function restore(){for(const [node,mark] of homes)if(node.previousSibling!==mark)mark.after(node);}
 // Card 1: folder, folded options, scan progress.
 const pathField=path.parentElement?.classList?.contains?.('of-tools-field')?path.parentElement:null,choose=pathField?.nextElementSibling?.tagName==='BUTTON'?pathField.nextElementSibling:null;
 const hint1=n('p','서로 이을 노트(.md)가 든 폴더를 고르세요. 후보를 고르기 전에는 파일을 바꾸지 않아요.','of-step-hint'),scanState=n('div',undefined,'of-step-state'),scanText=n('strong'),scanBar=n('progress');hint1.id='of-links-step-1-hint';scanState.id='of-links-scan-state';scanBar.setAttribute('aria-label','구조 검사 진행');scanState.append(scanText,scanBar);scanState.hidden=true;
 const next1=button('다음: 연결 후보 확인',()=>{local.state.manualStep=null;local.sync();});next1.id='of-links-step-next-1';
 const folderSlot=n('div',undefined,'of-step-content');folderSlot.id='of-links-folder-slot';cards[1].content.append(hint1,folderSlot);if(more){const summary=more.querySelector?.('summary');if(summary)summary.textContent='자세히 보기 (그대로 두어도 돼요)';cards[1].content.append(more);}cards[1].content.append(scanState);
 // Folder risk grades sit folded under the folder; a change makes earlier candidates stale, so they are dropped here too.
 const grades=G?.picker(document,{id:'of-links-grades',api:w.api,readable:gradeReadable,onChange:()=>{if(local.state.plan||local.state.review)local.invalidate('등급을 바꿨어요. 바뀐 등급으로 연결 후보를 다시 찾아 주세요.');}});
 if(grades)(more&&more.parentElement===cards[1].content?more:scanState).before(grades.box);
 // Card 2: evidence kinds; a stopped scan shows its notice here.
 const hint2=n('p','오른쪽에서 추가할 링크를 고르세요. 근거 종류로 한꺼번에 넣고 뺄 수도 있어요.','of-step-hint'),stopped=n('div',undefined,'of-step-state');hint2.id='of-links-step-2-hint';stopped.id='of-links-scan-stopped';stopped.dataset.tone='warn';stopped.hidden=true;c.kinds.dataset.placed='true';cards[2].content.append(hint2,c.kinds,stopped);
 // Card 3: where to apply, backup, the one confirmation and the apply button, plus run/finish/error notices.
 const setup=n('div',undefined,'of-step-setup'),panel=n('div',undefined,'of-step-state'),notes=n('details',undefined,'of-step-more');setup.id='of-links-step-setup';panel.id='of-links-step-state';panel.hidden=true;panel.setAttribute('aria-live','polite');
 notes.id='of-links-apply-notes';notes.append(n('summary','적용 전에 알아 두기'),n('p','폴더 전체를 미리 만든 뒤 마지막에 한 번에 바꿔요. 그 전에 멈추면 원본은 그대로예요.'),n('p','백업은 앱 지원 폴더(~/Library/Application Support/OmniForge/노트 백업) 아래 작업별 폴더에 남고, 되돌리기 기록에서 이 시점으로 되돌릴 수 있어요.'),n('p','적용한 뒤 노트를 고치면 고친 내용을 지키려고 되돌리기를 막아요.'));const scope=n('p',undefined,'of-step-hint');scope.id='of-links-apply-scope';
 const storageHint=n('small','사본으로 저장하면 원본은 그대로 두고, 고른 폴더 안에 새 사본 폴더를 만들어요. 폴더 밖 첨부는 복사하지 않아요.','of-step-hint');storageHint.id='of-links-storage-hint';
 c.confirmed.classList?.add('of-step-confirm');setup.append(linkChoice,scope,linkBackup.box,c.storage,storageHint,notes,c.confirmed,c.applyReason);cards[3].content.append(panel,setup);
 const retry=button('후보 다시 찾기',()=>{if(local.state.busy)return;local.invalidate('후보를 다시 찾습니다. 원본은 바꾸지 않았어요.');void local.prepare.click();}),showRecovery=button('되돌리기 기록 보기',()=>openRestorePoints()),restart=button('새 작업 시작',()=>$('of-new-work')?.click()),recheck=button('진행 상태 다시 확인',()=>local.restoreApply());
 retry.id='of-links-retry';showRecovery.id='of-links-show-recovery';restart.id='of-links-new-work';recheck.id='of-links-recheck';
 function go(k){const v=local.structureView();if(k>=v.auto)return;memory.peek={};if(k===2&&local.state.review)c.reselect?.click?.();else{local.state.manualStep=k;local.sync();}}
 function togglePeek(k){const card=cards[k];if(card.card.dataset.peekable!=='true')return;memory.peek[k]=!memory.peek[k];refresh();}
 function peekLines(k,v){const line=(label,text)=>{const p=n('p',undefined,'of-step-peek-line');p.append(n('span',label,'of-step-peek-label'),n('span',text));return p;},plan=local.state.plan;
  if(k===1)return [line('폴더',path.value||'미확인'),...(plan?.coverage?[line('노트',Number(plan.coverage.analyzed_documents||0).toLocaleString()+'개')]:[]),line('안내 노트',$('of-links-parent-guide')?.checked?'필요하면 추가':'추가 안 함')];
  if(k===2){const kinds=Object.entries(LINK_KINDS).filter(([key])=>!local.state.scanSkip.has(key)).map(([,kind])=>kind.label);return [line('고른 후보',v.count.toLocaleString()+'개'),line('근거',local.state.scanAll?kinds.join(' · ')||'없음':'직접 고름')];}
  return [];}
 function statePanel(v){
  const job=v.job||{},r=job.result||{},f=local.state.failure||{},line=t=>n('p',t);let key='',tone='info',parts=[];
  if(v.phase==='running'){const total=Number(job.total||0),done=Number(job.processed||0),committing=job.phase==='committing';key='running|'+job.phase+'|'+done+'|'+total+'|'+!!job.cancel_pending;
   scanBar.hidden=true;const bar=n('progress');bar.setAttribute('aria-label','적용 진행');bar.max=Math.max(1,total);bar.value=Math.min(done,Math.max(1,total));if(c.stop)c.stop.textContent=committing?'마지막 단계라 멈출 수 없어요':v.replacing?'적용 멈추기':'저장 멈추기';
   parts=[n('strong',(v.replacing?'원본에 적용하는 중':'사본 만드는 중')+' · '+({preparing:v.replacing?'원본 확인·백업 준비':'사본 저장 준비',staging:'바뀔 폴더 미리 만들기',copying:'사본 저장',storing:'사본 저장',verifying:'다시 확인',committing:v.replacing?'원본에 확정':'사본 확정'}[job.phase]||'처리')),...(total>0?[line(done.toLocaleString()+' / '+total.toLocaleString()+'개')]:[]),bar,c.stop];}
  else if(v.phase==='paused'){key='paused|'+job.scan_job_id;tone='warn';parts=[n('strong',v.replacing?'적용을 멈췄어요 · 원본은 아직 그대로예요':'저장을 멈췄어요 · 원본은 그대로예요'),line('이어서 하면 남은 단계를 계속해요.'),c.resume];}
  else if(v.phase==='commit-stopped'){key='commit|'+job.scan_job_id;tone='warn';parts=[n('strong','마지막 단계에서 멈췄어요'),line('[이어서 마무리하기]로 끝내거나, 되돌리기 기록에서 적용 전으로 되돌릴 수 있어요.'),c.resume,showRecovery];}
  else if(v.phase==='done'){const backup=r.original_backed_up===true,details=n('details',undefined,'of-step-more');key='done|'+job.scan_job_id+'|'+v.replacing;tone='good';details.append(n('summary','자세히 보기'),line('결과 위치: '+(r.output_root||'미확인')));if(v.replacing)details.append(line('바꾸기 전 원본(백업): '+(backup?r.backup?.path||'미확인':'만들지 않음')));
   parts=[n('strong','✓ 끝났어요 · '+(v.replacing?'원본에 링크 '+Number(r.link_count||0).toLocaleString()+'개를 더했어요'+(r.fixed_link_count?' · 끊긴 그림 링크 '+Number(r.fixed_link_count).toLocaleString()+'개를 고쳤어요':''):'사본을 만들었어요')),line(v.replacing?(backup?'바꾸기 전 원본은 백업해 뒀어요. 되돌리기 기록에서 이 시점으로 되돌릴 수 있어요.':'백업은 만들지 않았어요(선택한 설정).'):'원본과 기존 결과는 그대로예요.'),details,...(v.replacing&&backup?[showRecovery]:[]),restart];}
  else if(v.phase==='rolled_back'){key='rolled|'+job.scan_job_id;parts=[n('strong','되돌렸어요 · 원본은 적용 전으로 돌아갔어요'),restart];}
  else if(v.phase==='error'){const message=String(f.message||'원인 미확인').replace(/ · [A-Z][A-Z0-9_]+$/,'');key='error|'+f.code+'|'+f.retry;tone='bad';
   parts=f.retry===false?[n('strong','진행 상태를 확인하지 못했어요'),line(message),recheck]:[n('strong',(v.replacing?'적용하지 않았어요':'사본을 만들지 않았어요')+' · 후보를 다시 찾아 주세요'),line(message+' 이 앱은 파일을 바꾸지 않았어요.'),retry];}
  else if(local.state.reviewing){key='reviewing';parts=[n('strong','추가될 링크를 확인하고 있어요…'),line('끝나면 오른쪽에 노트별로 보여 드려요.')];}
  panel.hidden=!key;panel.dataset.tone=tone;if(panel.dataset.key!==key){panel.dataset.key=key;panel.replaceChildren();panel.append(...parts);}
 }
 function refresh(){
  const localView=$('of-links-mode')?.value!=='ai';if(!localView){restore();for(const el of left.querySelectorAll?.('[data-step-primary]')||[])el.removeAttribute('data-step-primary');return;}
  place(pathField,folderSlot);place(choose,folderSlot);
  // A path being typed is not a folder yet; its grades load once the field is left or a picker set it.
  if(grades&&document.activeElement!==path&&grades.path!==path.value.trim())grades.load(path.value.trim());
  const v=local.structureView(),s=local.state,job=v.job,busy=s.busy,moved=box.dataset.step!==String(v.step);box.dataset.step=String(v.step);box.dataset.phase=v.phase||'setup';
  // Shared controls follow the current card.
  // Move a control only when its card changes: re-inserting a node under the pointer would drop the click.
  const put=(host,node)=>{if(node&&node.parentElement!==host)host.append(node);};put(cards[1].actions,local.prepare);put(cards[1].actions,next1);if(v.step===1)put(cards[1].actions,c.stop);put(cards[2].actions,c.review);if(v.step===2)put(cards[2].actions,c.resume);put(cards[3].actions,c.apply);
  next1.hidden=!(v.step===1&&v.auto>1&&!!s.plan);
  const scanning=v.step===1&&v.running&&!v.saving;scanState.hidden=!scanning;if(scanning){const done=Number(job.checked_documents||0),total=Number(job.total_documents||0);scanText.textContent=(job.cancel_pending?'검사 멈추는 중':'후보 찾는 중')+' · '+done.toLocaleString()+' / '+total.toLocaleString()+'개 노트';scanBar.hidden=false;scanBar.max=Math.max(1,total);scanBar.value=Math.min(done,Math.max(1,total));if(c.stop)c.stop.textContent='검사 멈추기';}
  const scanStopped=v.step===2&&v.stopped&&!v.saving;stopped.hidden=!scanStopped;if(scanStopped)stopped.replaceChildren(n('strong','검사를 멈췄어요 · '+Number(job.checked_documents||0).toLocaleString()+' / '+Number(job.total_documents||0).toLocaleString()+'개 노트'),n('p','검사 기록과 원본은 그대로예요. 이어서 검사하면 남은 노트만 확인해요.'));
  hint2.hidden=c.kinds.hidden=scanStopped||!s.plan;
  setup.hidden=!!v.phase||!s.review;const whole=s.plan?.dependency_root||s.plan?.analysis_root||path.value;scope.hidden=!v.replacing;scope.textContent='바뀌는 폴더: '+whole+(s.plan?.dependency_root&&s.plan.dependency_root!==s.plan.analysis_root?' (첨부 기준 폴더 전체를 백업하고 함께 교체해요)':' (폴더 전체를 백업해요)');storageHint.hidden=v.replacing||c.storage.hidden;notes.hidden=!v.replacing;statePanel(v);
  const docs=Number(s.plan?.coverage?.analyzed_documents||0),folderName=path.value.split('/').filter(Boolean).at(-1)||path.value;
  const sums={1:path.value?folderName+(docs>0?' · '+docs.toLocaleString()+'개 노트':''):'아직 안 고름',2:v.running&&!v.saving?'확인 중…':v.stopped&&!v.saving?'검사 멈춤':s.plan?v.count.toLocaleString()+'개 링크 선택':'후보 찾기 전',
   3:{running:v.replacing?'적용 중':'저장 중',paused:'멈춤','commit-stopped':'멈춤 · 마무리 필요',done:'완료',rolled_back:'되돌림',error:'확인 필요'}[v.phase]||(v.replacing?'원본에 적용 · '+(linkBackup.input.checked?'백업':'백업 안 함'):'사본 저장')};
  const locked=!!v.phase||busy;
  for(const k of [1,2,3]){const card=cards[k],finished=v.phase==='done'||v.phase==='rolled_back',state=finished||k<v.step?'done':k===v.step?'now':'later';
   card.card.dataset.state=state;card.num.textContent=state==='done'?'✓':String(k);summaryText(card.sum,sums[k],k===1&&path.value?path.value:'');card.body.hidden=!(k===v.step||k===3&&finished);card.fix.hidden=state!=='done'||k===v.step||k>=v.auto||locked;
   const peekable=state==='done'&&card.body.hidden&&k<3,open=peekable&&!!memory.peek[k];card.card.dataset.peekable=String(peekable);
   if(peekable){card.head.setAttribute('role','button');card.head.setAttribute('tabindex','0');card.head.setAttribute('aria-expanded',String(open));card.head.setAttribute('aria-controls',card.peek.id);card.head.title=open?'요약 접기':'고르신 내용 보기';}
   else for(const a of ['role','tabindex','aria-expanded','aria-controls','title'])card.head.removeAttribute?.(a);
   card.peek.hidden=!open;if(open)card.peek.replaceChildren(...peekLines(k,v));}
  // Exactly one primary button on screen.
  const f=s.failure||{},byPhase={running:null,paused:c.resume,'commit-stopped':c.resume,done:null,rolled_back:null,error:f.retry===false?recheck:retry},primary=v.step===1?(v.running?null:next1.hidden?local.prepare:next1):v.step===2?(v.stopped?c.resume:c.review):v.phase?byPhase[v.phase]:local.state.reviewing?null:c.apply;
  for(const el of [local.prepare,next1,c.review,c.resume,c.apply,retry,recheck,showRecovery,restart,c.stop])if(el&&el!==primary&&el.dataset)delete el.dataset.stepPrimary;if(primary)primary.dataset.stepPrimary='true';
  const dock=$('of-link-plan-actions'),controls=$('of-link-plan-job-controls');if(dock)dock.hidden=true;if(controls)controls.hidden=true;c.steps.hidden=true;
  // A new step brings its card into view inside the scrolling left card.
  if(moved)cards[v.step].card.scrollIntoView?.({block:'nearest'});
  steps?.touch();
 }
 // Shared step tools: the folder field above is the typed path; undo after a folder change; tab reset.
 // A path being typed is not a folder change yet: the folder counts once the field is left (or set by a picker or undo).
 let committed=null,aligned=null,undoing=false,confirming=false;const ref=()=>({scanJobId:local.state.plan?.preview_id||''}),prompt=id=>$(id),
  settings=()=>({guide:guide.input.checked,dependencies:dependencies.value,skipExternal:skipExternal.input.checked,save:linkSave.mode,backup:linkBackup.input.checked,mode:prompt('of-links-mode')?.value||'local',purpose:prompt('of-links-purpose')?.value||'',perspective:prompt('of-links-perspective')?.value||'',style:prompt('of-links-style')?.value||'related',moc:!!prompt('of-links-moc')?.checked}),
  setPrompt=v=>{for(const [id,value] of [['of-links-purpose',v.purpose],['of-links-perspective',v.perspective],['of-links-style',v.style]])if(prompt(id))prompt(id).value=value;if(prompt('of-links-moc'))prompt('of-links-moc').checked=v.moc;const mode=prompt('of-links-mode');if(mode){mode.value=v.mode;mode.dispatchEvent(new Event('change',{bubbles:true}));}};
 const steps=window.OmniForgeStepCommon?.register('links',{barHost:box,barKey:'of-links',
  capture:()=>{const st=local.state,v=local.structureView(),value=path.value.trim();if(!committed||document.activeElement!==path||confirming)committed={folder:value,ref:ref(),hasResult:!!st.plan};else if(value===committed.folder)Object.assign(committed,{ref:ref(),hasResult:!!st.plan});
   return {...committed,...(aligned&&aligned.folder===committed.folder?{adjusted:aligned.key}:{}),busy:st.busy||!!st.job?.worker_active||!!st.job?.cancel_pending||recoveryBusy||!!window.OmniForgeStructurePrompt?.busy()||v.phase==='running',settings:settings()};},
  stopped:()=>['paused','commit-stopped'].includes(local.structureView().phase),
  choose:value=>{path.value=value;path.dispatchEvent(new Event('input',{bubbles:true}));path.dispatchEvent(new Event('change',{bubbles:true}));local.sync();},
  restore:async e=>{aligned=null;undoing=true;try{path.value=e.folder;path.dispatchEvent(new Event('input',{bubbles:true}));}finally{undoing=false;}
   const v=e.settings;if(String(e.adjusted||'').startsWith('dependency')&&typeof v?.dependencies==='string')dependencies.value=v.dependencies;if(String(e.adjusted||'').endsWith('options')&&v){guide.input.checked=!!v.guide;skipExternal.input.checked=!!v.skipExternal;linkFolder.restored(e.folder);}if(e.adjusted)local.invalidate();
   return {restored:e.ref?.scanJobId?await local.restoreScanJob(e.ref.scanJobId,e.folder):false};},
  resetSnapshot:()=>({folder:path.value.trim(),hasResult:!!local.state.plan,ref:ref(),settings:settings()}),
  reset:async()=>{setPrompt({purpose:'',perspective:'',style:'related',moc:false,mode:'local'});guide.input.checked=false;document.dispatchEvent(new CustomEvent('omniforge:workspace-context-changed',{detail:{cause:'reset',tab:'links'}}));},
  resetRestore:async snap=>{const v=snap.settings;setPrompt(v);guide.input.checked=v.guide;dependencies.value=v.dependencies;skipExternal.input.checked=v.skipExternal;linkFolder.restored(snap.folder);setLinkSave(v.save);linkBackup.input.checked=v.backup;local.invalidate('초기화 전 설정으로 돌아왔어요.');
   return {restored:snap.ref?.scanJobId?await local.restoreScanJob(snap.ref.scanJobId,snap.folder):false};}});
 // Enter (or leaving the field) fires 'change': the typed folder counts then, so the undo bar appears at once and
 // does not push the cards down under a click that also leaves the field (the click would be lost).
 path.addEventListener('change',()=>{confirming=true;try{refresh();}finally{confirming=false;}});
 path.addEventListener('blur',()=>refresh());
 // A folder change is settled by linkFolder.settle() (above, one place for every way in); this only tells the undo bar.
 // Typing is not a folder change yet, so keystrokes are left alone; undo brings its own settings back.
 function folderChanged(){if(undoing){linkFolder.moved(path.value);return;}if(local.state.busy||local.state.job?.worker_active||local.state.job?.cancel_pending||recoveryBusy)return;const key=linkFolder.settle(path.value);if(!key)return;aligned={folder:path.value.trim(),key};local.invalidate();steps?.touch();window.OmniForgeStepCommon?.adjusted?.('links',key);}
 path.addEventListener('input',()=>{if(document.activeElement!==path)folderChanged();});dependencies.addEventListener('input',()=>{aligned=null;});path.addEventListener('change',folderChanged);
 return {refresh,recoveryHost:()=>recoveryHost};
}
function openRestorePoints(){recoveryPanel.open=true;void loadRecovery();recoveryPanel.scrollIntoView?.({block:'nearest'});}
// Step cards (approved test view A): the MD and privacy tabs show three cards — folder, check, apply.
// Existing controls move into the cards unchanged; this layer only decides which card is open and which single button is primary.
function installSteps(scroll){
 const side=scroll.parentElement,title=$('of-title'),folderButton=$('of-folder'),folderField=folderButton?.parentElement,main=$('of-main-action'),stop=$('of-stop'),folderPath=$('of-folder-path'),mdOptions=$('of-md-options'),maskOptions=$('of-mask-options');
 if(!side||!title||!folderField||!main||!stop||!folderPath||!mdOptions||!maskOptions)return null;
 const memory={md:{manual:null,auto:0,confirmKey:'',peek:{}},mask:{manual:null,auto:0,confirmKey:'',peek:{}}},homes=new Map(),stepName={1:()=>'폴더 고르기',2:tab=>tab==='mask'?'가릴 것 확인':'바꿀 것 확인',3:()=>'적용'};
 const box=n('div',undefined,'of-steps'),cards={};box.id='of-steps';box.hidden=true;title.after(box);
 for(const k of [1,2,3]){
  const card=n('section',undefined,'of-step-card'),head=n('div',undefined,'of-step-head'),num=n('span',String(k),'of-step-num'),name=n('strong'),sum=n('span',undefined,'of-step-sum'),fix=button('고치기',()=>go(k)),peek=n('div',undefined,'of-step-peek'),body=n('div',undefined,'of-step-body'),content=n('div',undefined,'of-step-content'),actions=n('div',undefined,'of-step-actions');
  card.id='of-step-'+k;name.id=card.id+'-title';sum.id=card.id+'-summary';fix.id=card.id+'-fix';fix.className='of-step-fix';actions.id=card.id+'-actions';body.id=card.id+'-body';peek.id=card.id+'-peek';peek.hidden=true;num.setAttribute('aria-hidden','true');card.setAttribute('aria-labelledby',name.id);
  // A finished card opens a read-only summary when its head is clicked; [고치기] stays the only way back into editing.
  head.addEventListener('click',e=>{if(!e.target?.closest?.('.of-step-fix'))togglePeek(k);});head.addEventListener('keydown',e=>{if((e.key==='Enter'||e.key===' ')&&e.target===head){e.preventDefault();togglePeek(k);}});
  head.append(num,name,sum,fix);body.append(content,actions);card.append(head,peek,body);box.append(card);cards[k]={card,head,num,name,sum,fix,peek,body,content,actions};
 }
 const recoveryBox=n('div',undefined,'of-step-recovery');recoveryBox.id='of-step-recovery-host';box.append(recoveryBox);
 // Shared controls (also used by the conversion tab) leave a marker so they can go back home.
 function place(node,host){if(!homes.has(node)){const mark=document.createComment('step-home');node.before(mark);homes.set(node,mark);}if(node.parentElement!==host)host.append(node);}
 function restore(){for(const [node,mark] of homes)if(node.previousSibling!==mark)mark.after(node);}
 // Card 1: folder.
 const hint=n('p',undefined,'of-step-hint');hint.id='of-step-1-hint';cards[1].content.append(hint);
 // Folder risk grades (shared picker, as in 노트끼리 잇기) for the chosen folder. MD and privacy work does not depend on them, so a change drops nothing.
 const grades=G?.picker(document,{id:'of-step-grades',api:w.api,readable:gradeReadable});
 const next1=button('',()=>{const m=memory[w.snapshot().tab];m.manual=m.auto>2?2:null;refresh();});next1.id='of-step-next-1';cards[1].actions.append(next1);
 // Card 2: what to check. Frequent choices stay visible; everything else folds into advanced settings.
 const next2=button('',()=>{memory[w.snapshot().tab].manual=null;refresh();});next2.id='of-step-next-2';cards[2].actions.append(next2);
 cards[2].content.append(mdOptions,maskOptions);
 const topChild=(host,el)=>{while(el&&el.parentElement!==host)el=el.parentElement;return el;};
 const advanced=id=>{const d=n('details',undefined,'of-step-advanced');d.id=id;d.append(n('summary','고급 설정 (그대로 두어도 돼요)'));return d;};
 // Card 3: where to save, backup, confirmation and the apply button, plus stop/finish/error notices.
 const states={},setups={},finishBox=n('div',undefined,'of-step-finish');finishBox.id='of-step-finish';
 const retry=button('미리보기 다시 만들기',()=>retryPreview()),showRecovery=button('되돌리기 기록 보기',()=>openRecovery()),restart=button('새 작업 시작',()=>$('of-new-work')?.click());retry.id='of-step-retry';showRecovery.id='of-step-recovery';restart.id='of-step-new-work';
 const confirms={};for(const tab of ['md','mask']){const box=n('label',undefined,'of-tools-check of-step-confirm'),input=n('input'),text=n('span');input.type='checkbox';input.id='of-'+tab+'-step-confirm';box.append(input,text);input.onchange=()=>scopes[tab].controller.sync();confirms[tab]={box,input,text};}
 const stops={};for(const tab of ['md','mask']){const b=button('확인 멈추기',()=>scopes[tab].controller.abandon());b.id='of-'+tab+'-step-stop';b.className='of-step-stop';b.hidden=true;stops[tab]=b;}
 const maskChoice=n('fieldset',undefined,'of-note-save-choice');maskChoice.id='of-mask-save-choice';maskChoice.append(n('legend','저장 방식'));
 for(const [value,label,hintText] of [['replace','원본에 바로 적용','원래 파일을 바꿉니다. 아래 \'적용 전 백업 만들기\'를 켜 두면 되돌릴 수 있습니다.'],['copy','사본으로 저장','원본은 그대로 두고 새 폴더에 저장합니다.']]){
  const option=n('label',undefined,'of-note-save-option'),radio=n('input'),text=n('span',label);radio.type='radio';radio.name='of-mask-save';radio.value=value;radio.id='of-mask-save-'+(value==='replace'?'original':'copy');text.append(n('small',hintText));option.append(radio,text);maskChoice.append(option);
  radio.onchange=()=>{const mode=scopes.mask.mode;if(!radio.checked||radio.disabled||mode.value===value)return;mode.value=value;mode.onchange?.();};
 }
 for(const tab of ['md','mask']){
  const s=scopes[tab],options=tab==='md'?mdOptions:maskOptions,scope=s.body.box.parentElement,partialHint=[...scope.children].find(c=>c.tagName==='P');
  const wrap=n('div',undefined,'of-step-tab'),setup=n('div',undefined,'of-step-setup'),panel=n('div',undefined,'of-step-state');wrap.id='of-step-apply-'+tab;setup.id='of-step-setup-'+tab;panel.id='of-step-state-'+tab;panel.hidden=true;panel.setAttribute('aria-live','polite');
  const storage=s.controller.output.closest?.('.of-note-storage');setup.append(n('h3','어디에 저장할까요?','of-step-heading'),tab==='md'?$('of-md-save-choice'):maskChoice,s.mode.parentElement,...(storage?[storage]:[]),s.backup.box);if(partialHint)setup.append(partialHint);setup.append(confirms[tab].box,s.controller.actionDock,stops[tab],s.backupHelp,s.opts);
  if(tab==='mask')s.mode.parentElement.hidden=true;
  wrap.append(s.controller.notice,panel);
  if(tab==='mask'){const report=$('of-mask-name-plan-report'),more=n('details',undefined,'of-step-more');more.id='of-step-receipt';more.append(n('summary','처리 기록 자세히 보기'),report);wrap.append(more);}
  wrap.append(setup);if(tab==='md')wrap.append(finishBox);
  cards[3].content.append(wrap);states[tab]=panel;setups[tab]=setup;
  // What remains in the options after card 3 took its part: basic choices on top, the rest folded.
  // ② shows everything (2026-11-18): no folded 고급 설정 there, so its rest is a plain block under the same id.
  const adv=tab==='mask'?n('div',undefined,'of-step-rest'):advanced('of-'+tab+'-advanced'),basic=[];adv.id='of-'+tab+'-advanced';
  const modeSegments=(host,withFind)=>{const op=$('of-md-operation'),segments=host.querySelector('.of-segments');if(op&&host.contains(op))topChild(host,op).hidden=true;
   if(segments){segments.hidden=false;segments.classList.add('of-step-choice');segments.setAttribute('role','group');segments.setAttribute('aria-label','내용 정리 작업');
    for(const b of segments.querySelectorAll('[data-mode]')){const [label,small]={replace:['바꾸기','찾은 글자를 다른 글자로'],delete:['지우기','찾은 글자를 삭제'],find:['찾기만','바꾸지 않고 위치만 확인']}[b.dataset.mode]||[b.textContent,''];b.replaceChildren(n('b',label),n('small',small));if(b.dataset.mode==='find'&&!withFind)b.hidden=true;}}
   return segments;};
  if(tab==='md'){
   // Key md names the older records only (4단위): its inputs live in ② now, so this pane keeps nothing on top unless they are here.
   if(options.contains($('of-find')))basic.push(n('h3','무엇을 바꿀까요?','of-step-heading'),modeSegments(options,true),topChild(options,$('of-find')),$('of-replace-field'));
  }else{
   // ② (4단위): two rule groups. Every automatic kind shows in one group, then the typed rule; what remains follows unfolded.
   const auto=$('of-mask-auto')||options,custom=$('of-mask-custom');
   const shape=n('div',undefined,'of-step-shape'),legend=auto.querySelector('legend');if(legend&&auto!==options){legend.hidden=true;auto.setAttribute('aria-label',legend.textContent);}
   shape.append(n('span','이름을 가리는 모양','of-step-label'),topChild(auto,$('of-name-style')),topChild(auto,$('of-mask-all')));
   basic.push(n('h3','자동으로 찾아 가리기 · 무엇을 가릴까요?','of-step-heading'),...(auto!==options?[auto]:[]),shape);
   // 찾기만 stays in the typed-rule group's own 고급 fold (Q5): the segments show 바꾸기 · 지우기 only.
   if(custom&&custom.contains($('of-find')))basic.push(n('h3','내가 정한 문구 · 무엇을 바꿀까요?','of-step-heading'),modeSegments(custom,false),topChild(custom,$('of-find')),$('of-replace-field'));
  }
  for(const child of [...options.children])if(!basic.includes(child)&&child!==scope)adv.append(child);adv.append(scope);
  options.replaceChildren(...basic.filter(Boolean),adv);
 }
 // Attachment names (privacy only): read-only counts once the scan is ready, shown above the step-3 confirmation.
 const attachNote=n('div',undefined,'of-step-attach-note'),attach={key:'',value:null,seq:0};attachNote.id='of-mask-attachment-note';attachNote.hidden=true;attachNote.setAttribute('aria-live','polite');confirms.mask.box.before(attachNote);
 // What the privacy step reaches beyond body text, and the text files it leaves as they are.
 function scopeLines(v){
  const count=x=>Number(x||0).toLocaleString(),out=[],names=Number(v.confirmed_names?.count||0),left=v.unmasked_files;
  out.push(...sizeSkipped(v,'before','warning'));
  if(names>0)out.push(n('p','본문에서 고른 이름 '+count(names)+'개는 고른 범위(본문의 제목·링크 글자, 파일명·폴더명)에서도 같은 표기로 가려요.'));
  const targets=Number(v.confirmed_names?.link_targets||0);if(targets>0&&!scopes.mask?.filename?.input.checked)out.push(n('p','링크가 가리키는 파일 이름에 이름 '+count(targets)+'곳이 남아요 · 파일명도 함께 가려야 링크 속 이름이 바뀌어요.','warning'));
  if(left&&Number(left.count)>0){
   const reason=f=>f.reason==='CONVERSION_RECORD_ORIGINAL'?'변환 원문 보존 사본':'MD가 아닌 파일',more=n('details',undefined,'of-step-more');more.id='of-mask-unmasked-files';
   more.append(n('summary','가리지 않는 파일 '+count(left.count)+'개 보기'),...(left.files||[]).slice(0,20).map(f=>n('p',f.path+' · '+reason(f)+' · 후보 '+count(f.candidates)+'곳')));
   if(Number(left.unchecked)>0)more.append(n('p','읽지 못해 확인하지 못한 텍스트 파일 '+count(left.unchecked)+'개도 있어요.'));
   out.push(n('p','가리지 않는 파일 '+count(left.count)+'개에 개인정보 후보 '+count(left.candidates)+'곳이 그대로 남아요 · 가리기는 MD 노트만 바꿔요. 변환 원문 사본(첨부/기록_)은 원본 보존용이라 바꾸지 않아요. 공유하기 전에 이 파일을 빼 주세요.','warning'),more);
  }
  // 노트를 골라 가릴 때(사본): 고르지 않은 노트는 검사하지 않았으므로 사본에 담지 않는다. 그 수와 끊어지는 링크 수를 알린다.
  const leftOut=Number(v.excluded_notes||0),cutLinks=Number(v.links_to_excluded||0);
  if(leftOut>0){const box=n('p','고르지 않은 노트 '+count(leftOut)+'개는 사본에 담기지 않아요'+(cutLinks>0?' · 고른 노트에서 그 노트로 가는 링크 '+count(cutLinks)+'개는 사본 안에서 끊어져요(링크 속 이름은 가려요)':'')+' · 폴더 이름·첨부 이름 가리기는 고른 노트와 상관없이 폴더 전체에 적용돼요.');box.id='of-mask-left-out';out.push(box);}
  // 가린 뒤에도 남은 이름(2026-12-06): 저장될 글을 한 번 더 훑은 개수와 노트 이름만 받는다. 저장을 막지 않는다.
  // With the protection off a link's target is masked like the text: it leads somewhere only if that name changes too.
  const guarded=w.batchSnapshot?.('mask')?.job?.protect_syntax!==false,LINK_SCOPES=['filename','folder','attachment'],unnamed=LINK_SCOPES.filter(key=>!scopes.mask?.[key]?.input.checked);
  if(!guarded&&unnamed.length){const cut=n('p','보호를 꺼서 링크 속 이름도 바뀌어요. 지금은 '+unnamed.map(key=>({filename:'파일명',folder:'폴더명',attachment:'첨부 파일 이름'})[key]).join('·')+'을 가리지 않아 그쪽으로 가는 링크가 끊어지거나 사본 저장이 멈출 수 있어요. 가릴 곳에서 함께 켜 주세요.','warning');cut.id='of-mask-links-cut';out.push(cut);}
  const clash=Number(v.name_collisions||0)+Number(v.attachment_held||0),CLASH='가린 이름이 서로 같아져 이름을 바꾸지 못하는 파일·폴더가 '+count(clash)+'개 있어요. 그쪽으로 가는 링크는 끊어지거나 다른 노트로 이어질 수 있어요. 이름 가림 형식을 가명으로 고르면 덜 겹쳐요.';
  if(!guarded&&clash>0){const box=n('p',CLASH,'warning');box.id='of-mask-links-clash';out.push(box);}
  const lo=v.leftover_names,LEFT_WAYS={list:'명단의 이름이면 미리보기의 [이름 변형]에서 체크해 주세요.',option:'명단의 이름이면 [이름 변형도 함께 찾기]를 켜고 다시 미리보기해 주세요.',names:'자동으로 찾은 이름이면 이름 후보에서 골라 [고른 이름으로 미리보기]를 누른 뒤 [이름 변형]에서 체크해 주세요.'};
  if(lo){
   const body=Number(lo.body||0),kept=Number(lo.protected||0),spaced=Number(lo.unticked_spaced||0),short=Number(lo.unticked_short||0),loose=spaced+short,ways=Array.isArray(lo.ways)?lo.ways:[],files=Array.isArray(lo.files)?lo.files:[];
   if(body>0||kept>0||loose>0){
    const box=n('div',undefined,'of-step-state of-step-leftover');box.id='of-mask-leftover';if(body>0||spaced>0)box.dataset.tone='warn';
    box.append(n('strong',body>0?'가린 뒤에도 이름이 '+count(body)+'곳 남아 있어요':loose>0?'체크하지 않은 이름 변형이 '+count(loose)+'곳 남아 있어요':'본문에서 체크한 이름은 모두 가려요'));
    if(body>0)box.append(n('p','노트 '+count(lo.notes)+'개 · 직접 체크를 푼 곳도 여기에 들어가요.','of-step-hint'));
    if(loose>0)box.append(n('p',(body>0?'체크하지 않은 이름 변형도 따로 있어요: ':'')+[spaced>0?'띄어 쓴 이름(김 하나처럼) '+count(spaced)+'곳':'',short>0?'성 뺀 이름(하나처럼) '+count(short)+'곳':''].filter(Boolean).join(' · ')+'. 보통 낱말일 수도 있어요.','of-step-hint'),...ways.filter(way=>LEFT_WAYS[way]).map(way=>n('p',LEFT_WAYS[way],'of-step-hint')));
    if(kept>0)box.append(n('p','링크·코드 안에 '+(body+loose>0?'따로 ':'')+count(kept)+'곳이 '+(body+loose>0?'더 ':'')+'있어요. '+(guarded?'머리말·링크·코드는 처음에 보호해 두는 곳이라 이대로는 실명이 남아요. 파일 이름도 함께 가리면 링크 주소의 이름은 저장할 때 바뀌어요.':ways.includes('names')?'보호를 꺼도 자동으로 찾은 이름은 이 자리까지 가리지 못해요. 이름 후보에서 골라 [고른 이름으로 미리보기]를 눌러 주세요.':ways.includes('option')?'보호를 꺼도 남은 것은 띄어 쓴 이름일 수 있어요. [이름 변형도 함께 찾기]를 켜고 다시 미리보기해 주세요.':'보호를 꺼 두었으니 미리보기에서 체크할 수 있어요.'),'of-step-hint'));
    if(kept>0&&guarded&&w.previewUnprotected){
     box.append(n('p','여기까지 가리려면 보호를 끄고 다시 미리보기해 주세요. 링크가 이어지도록 파일명·폴더명·첨부 파일 이름도 함께 가려요. 미리보기에서 바꾼 체크는 다시 골라야 해요. 코드와 수식 안의 글자도 바뀔 수 있으니 사본으로 저장하는 것이 안전해요.'+(clash>0?' '+CLASH:''),'of-step-hint'));
     const open=n('button','보호 끄고 다시 미리보기');open.type='button';open.id='of-mask-leftover-unprotect';
     open.onclick=()=>{for(const key of LINK_SCOPES){const input=scopes.mask[key].input;if(!input.disabled&&!input.checked){input.checked=true;input.onchange?.();}}return w.previewUnprotected();};box.append(open);}
    if(files.length){const more=n('details',undefined,'of-step-more');more.id='of-mask-leftover-files';
     more.append(n('summary','남은 노트 보기'),...files.slice(0,50).map(f=>n('p',f.path+[Number(f.body)>0?' · 본문 '+count(f.body)+'곳':'',Number(f.unticked)>0?' · 체크 안 한 변형 '+count(f.unticked)+'곳':'',Number(f.protected)>0?' · 링크·코드 안 '+count(f.protected)+'곳':''].join(''))));box.append(more);}
    const openPreview=()=>{const m=memory[w.snapshot().tab],c=cards[2];if(m&&c?.card.dataset.peekable==='true'&&!m.peek[2])togglePeek(2);return c?.card;};
    if(body>0){const back=n('button','미리보기에서 다시 보기');back.type='button';back.id='of-mask-leftover-back';
     back.onclick=()=>openPreview()?.scrollIntoView?.({block:'start'});box.append(back);}
    if(loose>0&&ways.includes('list')){const pick=n('button','이름 변형에서 고르기');pick.type='button';pick.id='of-mask-leftover-variants';
     pick.onclick=()=>{const card=openPreview();(document.getElementById('of-name-variants-box')||card)?.scrollIntoView?.({block:'start'});};box.append(pick);}
    out.push(box);
   }else{const none=n('p','미리보기에서 체크한 이름은 모두 가려요. 체크하지 않은 이름이나 앱이 찾지 못한 이름은 남을 수 있어요.');none.id='of-mask-leftover-none';out.push(none);}
  }
  return out;
 }
 function attachmentLines(v,on){
  if(!v)return null;const own=attachmentOnly(v,on),extra=scopeLines(v),all=[...(own||[]),...extra];return all.length?all:null;
 }
 function attachmentOnly(v,on){
  const count=x=>Number(x||0).toLocaleString();
  if(!on){if(!(Number(v.attachment_name_matches)>0))return null;
   const enable=button('첨부 파일 이름도 가리기',()=>{const a=scopes.mask.attachment.input;if(a.disabled||a.checked)return;a.checked=true;a.onchange?.();});enable.id='of-mask-attachment-enable';
   const p=n('p','그림·첨부 파일 이름에 '+count(v.attachment_name_matches)+'곳이 남아요 · ');p.append(enable);return [p];}
  const out=[n('p',Number(v.attachment_renames)>0?'첨부 파일 이름 '+count(v.attachment_renames)+'개를 바꾸고 링크 '+count(v.attachment_links)+'곳을 함께 고쳐요.':'이 폴더 안에는 이름을 바꿀 첨부 파일이 없어요.')];
  if(Number(v.attachment_held)>0)out.push(n('p',count(v.attachment_held)+'개는 같은 이름의 파일이 있거나 링크를 확인하지 못해 이름을 바꾸지 않고 보류해요.'));
  if(Number(v.outside_attachment_count)>0)out.push(n('p','폴더 밖 첨부 '+count(v.outside_attachment_count)+'개는 이름을 바꾸지 않았어요 · 노트와 첨부를 함께 담은 상위 폴더를 고르세요.'));
  const changes=(v.attachments||[]).filter(a=>!a.held);
  if(changes.length){const more=n('details',undefined,'of-step-more');more.append(n('summary','바뀔 첨부 이름 보기'),...changes.slice(0,20).map(a=>n('p',a.path+' → '+String(a.target).split('/').at(-1)+(a.links?' · 링크 '+a.links+'곳':''))));out.push(more);}
  return out;
 }
 function syncAttach(v){
  const job=v.job,on=v.s.attachment.input.checked;
  if(!v.ready||!job?.id||v.phase){attachNote.hidden=true;return;}
  const key=JSON.stringify([job.id,job.fingerprint,job.included_matches,on]);
  if(attach.key!==key){attach.key=key;attach.value=null;const seq=++attach.seq;
   Promise.resolve().then(()=>api('notes/attachment-check',{job_id:job.id,...(on?{include_attachments:true}:{})})).then(value=>{if(seq===attach.seq){attach.value=value;refresh();}},()=>{});}
  const lines=attachmentLines(attach.value,on);attachNote.hidden=!lines;
  const shownKey=attach.key+'|'+!!attach.value+'|'+!!v.s.filename?.input.checked+'|'+!!v.s.folder?.input.checked;if(lines&&attachNote.dataset.key!==shownKey){attachNote.dataset.key=shownKey;attachNote.replaceChildren(...lines);}
 }
 const tools=window.OmniForgeMoreMenu?.tools;
 if(tools){const item=button('되돌리기 기록',()=>{if(!['md','mask','links'].includes(w.snapshot().tab))$('of-tab-mask').click();if(w.snapshot().tab==='links'&&$('of-links-mode')?.value==='ai'){$('of-links-mode').value='local';$('of-links-mode').dispatchEvent?.(new Event('change'));}openRestorePoints();});item.id='of-more-recovery';item.dataset.closesMenu='true';tools.append(item);}
 function openRecovery(){openRestorePoints();}
 function retryPreview(){const tab=w.snapshot().tab,c=scopes[tab]?.controller;if(!c||c.state.busy||c.state.job?.worker_active||c.state.job?.resume_allowed)return;c.invalidate('미리보기를 다시 만듭니다. 원본은 바꾸지 않았습니다.');memory[tab].manual=2;refresh();if(!main.disabled)main.click();}
 function go(k){const m=memory[w.snapshot().tab];if(!m||k>m.auto)return;m.manual=k;m.peek={};refresh();}
 // Viewing a finished card only flips this display flag; no choice, selection or job changes.
 function togglePeek(k){const m=memory[w.snapshot().tab],c=cards[k];if(!m||c.card.dataset.peekable!=='true')return;m.peek[k]=!m.peek[k];refresh();}
 const kindNames={name:'이름',name_list:'엑셀 명단 이름',literal:'직접 입력한 이름',school:'학교명',document_number:'문서번호',phone:'전화번호',address:'주소',student_id:'학번·학년 반 번호',vehicle:'차량번호',id_number:'여권·운전면허',rrn:'주민등록번호',card:'카드번호',account:'계좌번호',secret:'토큰·API 키',email:'이메일',birth_date:'생년월일',phrase:'특정 문구'};
 const optionText=sel=>sel?[...sel.options].find(o=>o.value===sel.value)?.textContent.trim()||'':'';
 function peekLines(tab,v,k){
  const line=(label,text)=>{const p=n('p',undefined,'of-step-peek-line');p.append(n('span',label,'of-step-peek-label'),n('span',text));return p;},count=x=>Number(x||0).toLocaleString();
  if(k===1){const docs=Number(v.job?.selected_documents||v.job?.documents_total||0);return [line('폴더',v.folder||'미확인'),...(docs>0?[line('노트',count(docs)+'개')]:[])];}
  if(k===2){
   const out=[],rules=Array.isArray(v.job?.rules)?v.job.rules:[];
   if(tab==='md'){
    const op=rules[0]?.operation||$('of-md-operation')?.value||'replace';out.push(line('작업',{replace:'바꾸기',delete:'지우기',find:'찾기만'}[op]||op));
    for(const r of rules.slice(0,8))out.push(line(r.operation==='replace'?'바꾸기':r.operation==='delete'?'지우기':'찾기','“'+String(r.query||'')+'”'+(r.operation==='replace'?' → “'+String(r.replacement||'')+'”':'')+(r.ignore_whitespace?' · 띄어쓰기 무시':'')));
    if(rules.length>8)out.push(line('','외 규칙 '+(rules.length-8)+'개'));
    out.push(line('범위',[v.s.body.input.checked?'본문':'',v.s.filename.input.checked?'MD 파일명':''].filter(Boolean).join(' · ')||'미확인'));
   }else{
    const kinds=[...new Set(rules.map(r=>r.pattern_kind).filter(Boolean))];out.push(line('가릴 것',kinds.map(x=>kindNames[x]||x).join(' · ')||'미확인'));
    if($('of-mask-all')?.checked)out.push(line('모양','전체 가림 · '+(optionText($('of-mask-style'))||'(가림)')));else if(kinds.some(x=>['name','name_list','literal'].includes(x)))out.push(line('이름 모양',optionText($('of-name-style'))||'미확인'));
    out.push(line('범위',[v.s.body.input.checked?'본문':'',v.s.filename.input.checked?'MD 파일명':'',v.s.folder.input.checked?'하위 폴더명':'',v.s.attachment.input.checked?'첨부 파일 이름':''].filter(Boolean).join(' · ')||'미확인'));
   }
   out.push(line('선택',v.find?count(v.found)+'곳 찾음':count(v.included)+'곳 선택 · 찾은 곳 '+count(v.found)+'곳'));return out;}
  return [];
 }
 function applyPhase(c,job){
  const nj=c.job;if(c.failure)return 'error';
  if(nj){if(nj.worker_active||nj.cancel_pending)return 'running';if(nj.state==='rolled_back')return 'undone';if(nj.state==='completed')return 'done';if(isCommitStop(nj))return 'stopped';if(nj.resume_allowed)return 'paused';return 'failed';}
  if(c.noticeResult)return 'settled';if(c.complete)return 'done';
  if(['validating','applying'].includes(job?.state))return 'body-running';
  if(job?.path&&['completed','partial_completed'].includes(job.state))return 'body-done';
  if(job?.path&&['cancelled','interrupted'].includes(job.state)&&job.resume_allowed&&job.resume_phase==='apply')return 'body-paused';
  if(job?.path&&['partial','failed','stale','cancelled','interrupted'].includes(job.state))return 'body-failed';
  return '';
 }
 function view(tab){
  const s=scopes[tab],c=s.controller.state,snap=w.batchSnapshot?.(tab)||{},job=snap.job||null;
  // 찾기만 (② 고급): only while no automatic mask rule is in the preview; the screen refuses that mix before a preview.
  const find=(tab==='md'||tab==='mask')&&$('of-md-operation')?.value==='find'&&!(snap.rules||[]).some(r=>r?.mode==='mask'||r?.operation==='mask'),replacing=(c.job?.save_mode||s.mode.value)==='replace';
  const scanning=!job&&!!snap.locked||['queued','reading'].includes(job?.state)||!!job?.worker_active&&!['validating','applying'].includes(job?.state);
  const ready=!scanning&&!!job&&(['preview_ready','preview_partial'].includes(job.state)||job.partial_preview_available===true);
  const phase=applyPhase(c,job)||(job&&undoneJobs.has(job.id)?'undone':''),auto=phase||c.plan||c.review?3:!(snap.input||c.job?.input_root)?1:ready&&!find?3:2;
  return {s,c,snap,job,find,replacing,scanning,ready,phase,auto,folder:snap.input||c.job?.input_root||'',included:Number(job?.included_matches||0),found:Number(job?.total_matches??job?.matches??0)};
 }
 const shown=el=>!!el&&!el.hidden&&!!el.parentElement;
 function primaryFor(tab,v,step){
  const id='of-'+tab+'-name-plan-',c=v.c;
  if(step===1)return v.folder?next1:folderButton;
  if(step===2)return v.scanning?null:v.ready&&!v.find?next2:main;
  switch(v.phase){
   case 'running':case 'body-running':case 'done':case 'body-done':return null;
   case 'paused':return $(id+'resume');
   case 'stopped':return [$(id+'resume'),$(id+'rollback'),$(id+'recovery-recheck')].find(shown)||null;
   case 'error':return c.failure?.retry?retry:v.replacing?showRecovery:null;
   case 'failed':return v.replacing&&c.job?.originals_touched!==false?showRecovery:retry;
   case 'settled':case 'body-failed':case 'undone':return retry;
   case 'body-paused':return main;
  }
  if(tab==='md'&&v.s.controller.actionDock.hidden)return $('of-finish');
  return $(id+'apply');
 }
 function statePanel(tab,v){
  const panel=states[tab],c=v.c,nj=c.job,result=nj?.result||{},job=v.job;let key='',tone='info',parts=[];
  const line=text=>n('p',text);
  if(v.phase==='done'){
   const done=Number(nj?.completed_files??nj?.processed??0),total=Number(nj?.total_files??nj?.total??0),backup=result.backup?.path;
   key='done|'+(nj?.preview_id||'')+'|'+done+'|'+total+'|'+v.replacing;tone='good';
   const details=n('details',undefined,'of-step-more'),split=Array.isArray(result.batches)&&result.batches.length>1?result.batches:null;details.append(n('summary','자세히 보기'),line('결과 위치: '+(result.output_root||nj?.output_root||nj?.input_root||'미확인')));if(v.replacing&&!split)details.append(line('바꾸기 전 원본(백업): '+(backup||(result.create_backup===false||result.backup_requested===false?'만들지 않음':'미확인'))));
   if(split)for(const b of split)details.append(line('묶음 '+(Number(b.index)+1)+'/'+split.length+' · '+(b.kind==='paths'?'이름·링크 ':'')+'문서 '+Number(b.documents||0).toLocaleString()+'개'+(b.renames?' · 이름 '+Number(b.renames).toLocaleString()+'개':'')+' · 백업: '+(b.backup||'만들지 않음')));
   parts=[n('strong','✓ 끝났어요 · '+(v.replacing?'원본에 적용했어요':'사본으로 저장했어요')),...(total>0?[line('처리한 파일 '+done+' / '+total+'개')]:[]),...(split?[line(split.length+'번에 나눠 적용했어요 · 묶음마다 되돌리기 지점이 있어요')]:[]),line(v.replacing?(result.create_backup===false||result.backup_requested===false?'백업은 만들지 않았어요(선택한 설정).':result.original_backed_up===true?'바꾸기 전 원본은 백업해 뒀어요.':backup?'백업 위치가 기록돼 있어요 · 백업 확인 여부: 미확인':'백업 상태: 미확인 · 자세히 보기를 확인하세요.'):result.source_preserved===true?'원본은 그대로예요.':'원본 보존 상태: 미확인'),details,restart];
  }else if(v.phase==='body-done'){
   const saved=Number(job.saved_documents||0),mode=job.save_mode;key='body-done|'+job.id+'|'+saved+'|'+job.state;tone=job.state==='completed'?'good':'warn';
   const details=n('details',undefined,'of-step-more');details.append(n('summary','자세히 보기'),line('결과 위치: '+(job.path||'미확인')));
   parts=[n('strong',(job.state==='completed'?'✓ 끝났어요 · ':'일부만 끝났어요 · ')+saved+'개 문서를 '+(mode==='original'?'원본에 적용했어요':mode==='zip'?'ZIP으로 만들었어요':'사본으로 저장했어요')),line('오른쪽 목록에서 저장한 문서를 확인할 수 있어요.'),details,restart];
  }else if(v.phase==='error'){
   const f=c.failure||{},message=String(f.message||'원인 미확인').replace(/ · [A-Z][A-Z0-9_]+$/,'');key='error|'+f.code+'|'+message+'|'+f.retry;tone='bad';
   const details=n('details',undefined,'of-step-more');details.append(n('summary','자세히 보기'),line('오류 코드: '+(f.code||'미확인')));
   parts=[n('strong',f.retry?(f.code==='NOTE_OPERATIONS_BUSY'?'적용하지 않았어요 · 앞 작업이 끝나면 다시 눌러 주세요':'적용하지 않았어요 · 미리보기를 다시 만들어 주세요'):'결과 미확인 · 같은 작업을 반복하기 전에 확인하세요'),line(message+(f.retry?' 파일은 바꾸지 않았어요.':'')),details,...(f.retry?[retry]:v.replacing?[showRecovery]:[])];
  }else if(['failed','settled','body-failed'].includes(v.phase)){
   key=v.phase+'|'+v.replacing;tone=v.phase==='body-failed'?'warn':'info';
   parts=v.replacing&&v.phase==='failed'&&nj?.originals_touched===false?[n('strong','적용하지 않았어요 · 원본은 그대로예요'),line(readable({code:nj.error})),retry]:v.replacing&&v.phase==='failed'?[line('원래 위치의 파일이 일부만 바뀌었을 수 있어요. 먼저 복구 기록을 확인하세요.'),showRecovery,retry]:[...(v.phase==='body-failed'?[n('strong','저장이 끝나지 않았어요'),line('오른쪽 결과에서 실패한 문서를 확인하세요.')]:[]),line('다시 하려면 미리보기부터 새로 만들어요.'),retry];
  }else if(v.phase==='undone'){
    key='undone|'+(job?.id||'');tone='info';
    parts=[n('strong','되돌렸어요 · 원본은 적용 전으로 돌아갔어요'),line('이 미리보기로는 다시 적용하지 않아요. 다시 하려면 미리보기를 새로 만들어요.'),retry];
   }else if(v.phase==='body-running'){
   const saved=Number(job.saved_documents||0),changed=Number(job.changed_documents||0);key='body-running|'+saved+'|'+changed;
   parts=[n('strong','저장 중 · '+saved+' / '+changed+'개 문서'),line('끝날 때까지 기다려 주세요. 오른쪽에서 진행을 볼 수 있어요.')];
  }else if(v.phase==='body-paused'){
   key='body-paused|'+job.id;tone='warn';parts=[n('strong','저장을 멈췄어요 · 아직 끝나지 않았어요'),line('저장한 결과와 선택은 보존했어요. 아래 버튼으로 이어서 저장할 수 있어요.')];
  }
  panel.hidden=!key;panel.dataset.tone=tone;
  if(panel.dataset.key!==key){panel.dataset.key=key;panel.replaceChildren(...parts);}
 }
 function refresh(){
  const tab=w.snapshot().tab,active=tab==='md'||tab==='mask';box.hidden=!active;side.dataset.steps=String(active);
  // The note list of 개인정보 가리기 goes home with the other shared controls: it must not show there.
  if(!active){restore();if(window.OmniForgeMaskDocuments?.box)window.OmniForgeMaskDocuments.box.hidden=true;for(const el of root.querySelectorAll('[data-step-primary]'))el.removeAttribute('data-step-primary');return;}
  const v=view(tab),m=memory[tab];
   // After a restart the screen learns from the apply records whether this preview was already undone.
   if(v.ready&&v.job?.id&&!undoneChecked.has(v.job.id)){const key=v.job.id;undoneChecked.add(key);api('notes/jobs',{}).then(d=>{if((d.jobs||[]).some(j=>j.batch_job_id===key&&j.state==='rolled_back')){undoneJobs.add(key);refresh();}},()=>undoneChecked.delete(key));}
   const locked=['running','paused','stopped','done','body-running','body-paused','body-done'].includes(v.phase);
  if(v.auto!==m.auto){m.auto=v.auto;m.manual=null;}if(locked||m.manual!==null&&m.manual>v.auto)m.manual=null;
  const step=m.manual??v.auto,busy=v.c.busy||!!v.snap.locked;box.dataset.tab=tab;box.dataset.step=String(step);box.dataset.phase=v.phase||'setup';
  place(folderField,cards[1].content);place(folderPath,cards[1].content);
  const mainCard=step===3&&/^body-/.test(v.phase)?3:2;place(main,cards[mainCard].actions);place(stop,cards[mainCard].actions);if(mainCard===2&&cards[2].actions.lastChild!==next2)cards[2].actions.append(next2);
  hint.textContent=(tab==='mask'?'가릴':'정리할')+' 노트(.md)가 들어 있는 폴더를 고르세요. 폴더를 이 창에 끌어다 놓아도 돼요.'+(tab==='mask'?' 폴더를 고르면 다음 단계에서 가릴 노트만 따로 고를 수 있어요.':'');
  // 개인정보 가리기만: ② 카드 맨 위에 ‘가릴 노트’ 목록(mask_documents.js). ① 카드는 폴더를 고르면 접히므로 거기 두면 안 보인다.
  // 고른 노트만 검사하고, 사본에도 고른 노트만 담긴다.
  const noteList=window.OmniForgeMaskDocuments,picked=tab==='mask'&&noteList?.box?(noteList.sync(v.folder),noteList.setLocked(busy||locked),noteList.summary(v.folder)):null;
  if(noteList?.box){if(tab==='mask'&&noteList.box.parentElement!==cards[2].content){place(noteList.box,cards[2].content);cards[2].content.prepend(noteList.box);}noteList.box.hidden=tab!=='mask'||!v.folder;}
  next1.textContent='다음: '+stepName[2](tab);next1.hidden=!v.folder;
  next2.textContent='다음: 적용하기 ('+v.included.toLocaleString()+'곳 선택)';next2.hidden=!v.ready||v.find;next2.disabled=busy||v.included<1&&!v.s.filename.input.checked&&!v.s.folder.input.checked&&!v.s.attachment.input.checked;
  const docs=Number(v.job?.selected_documents||0),folderName=v.folder.split('/').filter(Boolean).at(-1)||v.folder;
  const summaries={1:v.folder?folderName+(picked&&picked.total>0?' · '+(picked.chosen===picked.total?picked.total.toLocaleString()+'개 노트':picked.total.toLocaleString()+'개 중 '+picked.chosen.toLocaleString()+'개 노트'):docs>0?' · '+docs.toLocaleString()+'개 노트':''):'아직 안 고름',
   2:v.scanning?'확인 중…':v.ready?(v.find?v.found.toLocaleString()+'곳 찾음':v.included.toLocaleString()+'곳 선택'):v.c.job?'기록된 작업':'미리보기 전',
   3:v.find?'찾기만 · 파일을 바꾸지 않음':{running:'적용 중',paused:'멈춤',stopped:'멈춤',done:'완료',settled:'확인 필요',failed:'확인 필요',error:'확인 필요','body-running':'저장 중','body-paused':'멈춤','body-done':'완료','body-failed':'확인 필요',undone:'되돌림'}[v.phase]||(tab==='md'?{original:'원본에 적용',zip:'ZIP 저장'}[v.snap.saveMode]||'사본 저장':v.replacing?'원본에 적용':'사본 저장')};
  for(const k of [1,2,3]){const card=cards[k],state=v.phase==='done'||v.phase==='body-done'?'done':k===step?'now':k<step||k<v.auto?'done':'later';
   card.card.dataset.state=state;card.name.textContent=stepName[k](tab);card.num.textContent=state==='done'?'✓':String(k);summaryText(card.sum,summaries[k],k===1&&v.folder?v.folder:'');
   card.body.hidden=!(k===step||k===3&&(v.phase==='done'||v.phase==='body-done'));card.fix.hidden=state!=='done'||k===step||locked||busy;
   const peekable=state==='done'&&card.body.hidden,open=peekable&&!!m.peek[k];card.card.dataset.peekable=String(peekable);
   if(peekable){card.head.setAttribute('role','button');card.head.setAttribute('tabindex','0');card.head.setAttribute('aria-expanded',String(open));card.head.setAttribute('aria-controls',card.peek.id);card.head.title=open?'요약 접기':'고르신 내용 보기';}
   else for(const a of ['role','tabindex','aria-expanded','aria-controls','title'])card.head.removeAttribute(a);
   card.peek.hidden=!open;if(open)card.peek.replaceChildren(...peekLines(tab,v,k));}
  for(const t of ['md','mask'])$('of-step-apply-'+t).hidden=t!==tab;
  const s=v.s,apply=$('of-'+tab+'-name-plan-apply');
  setups[tab].hidden=!!v.phase;statePanel(tab,v);if(tab==='mask')syncAttach(v);
  if((v.phase==='done'||v.phase==='settled')&&tab==='md')s.controller.notice.hidden=v.phase==='done';
  if(tab==='mask'){$('of-step-receipt').hidden=v.phase!=='done';for(const radio of maskChoice.querySelectorAll('input')){radio.checked=radio.value===s.mode.value;radio.disabled=s.mode.disabled;}}
  const held=(v.c.plan?.candidates||[]).filter(x=>x.reason==='NAME_COLLISION').length;
  if(apply)apply.textContent=(s.mode.value==='replace'?'원본에 적용하기':'사본으로 저장하기')+(held?' (적용 '+v.c.selected.size+'개 · 보류 '+held+'개)':v.included>0?' ('+v.included.toLocaleString()+'곳)':'');
  stops[tab].hidden=!v.c.read&&!(v.c.run&&lockHeld);
  // Before any apply attempt the privacy status line only repeats "preview again" notices from earlier screens.
  if(tab==='mask'&&!v.phase&&!v.c.busy&&!v.c.plan&&!v.c.job)$('of-mask-name-plan-state').hidden=true;
  const cf=confirms[tab];cf.box.hidden=!!v.phase||s.controller.actionDock.hidden;
  if(!v.phase&&!cf.box.hidden){
   const key=JSON.stringify([v.job?.id,v.job?.fingerprint,v.included,s.mode.value,s.backup.input.checked,s.body.input.checked,s.filename.input.checked,s.folder.input.checked,s.attachment.input.checked,s.controller.output.value]);
   if(key!==m.confirmKey){m.confirmKey=key;cf.input.checked=false;}
   cf.text.textContent='미리보기에서 고른 '+v.included.toLocaleString()+'곳을 '+(s.mode.value==='replace'?'원본 파일에 바로 적용':'새 사본 폴더에 저장')+'한다는 것을 확인했어요.'+(s.mode.value==='replace'?(s.backup.input.checked?' 바꾸기 전 원본은 백업해 둬요.':' 백업은 만들지 않아요.'):'')+(s.filename.input.checked||s.folder.input.checked?' 파일명·폴더명의 같은 내용도 함께 바뀌어요.':'')+(s.attachment.input.checked?' 첨부 파일 이름과 그 링크도 함께 바뀌어요.':'')+(held?' 이름이 겹친 '+held+'개는 보류해요(본문도 그대로).':'');
   cf.input.disabled=busy||!!v.c.job||!!v.c.run;
   if(!cf.input.checked&&apply&&!v.c.run){apply.disabled=true;const reason=$('of-'+tab+'-name-plan-apply-reason');if(reason&&/저장합니다\.$/.test(reason.textContent))reason.textContent='위 확인 칸을 체크하면 적용할 수 있어요.';}
  }
  const primary=primaryFor(tab,v,step);
  for(const el of root.querySelectorAll('[data-step-primary]'))if(el!==primary)el.removeAttribute('data-step-primary');
  if(primary)primary.dataset.stepPrimary='true';
  if(cards[1].content.lastChild!==pathSlot)cards[1].content.append(pathSlot);
  if(grades){if(pathSlot.previousSibling!==grades.box)pathSlot.before(grades.box);if(grades.path!==v.folder)grades.load(v.folder);}
  commons[tab]?.touch();
 }
 // Shared step tools (step_common.js): typed path in card 1, undo after a folder change or reset, tab reset.
 const common=window.OmniForgeStepCommon,commons={},pathSlot=n('div',undefined,'of-step-path-slot');pathSlot.id='of-step-path-slot';cards[1].content.append(pathSlot);
 for(const tab of ['md','mask']){
  const s=scopes[tab],saveOf=()=>({mode:s.mode.value,backup:s.backup.input.checked,body:s.body.input.checked,filename:s.filename.input.checked,folder:s.folder.input.checked,attachment:s.attachment.input.checked,saveMode:w.batchSnapshot(tab).saveMode});
  commons[tab]=common?.register(tab,{pathHost:pathSlot,pathKey:'of-step',pathLabel:'노트 폴더 전체 경로',barHost:box,barKey:'of-step',
   // Reset waits only for work that is running; a stopped job is only detached from the screen and stays in the records.
   capture:()=>{const c=w.stepCapture(tab),st=s.controller.state;return {...c,busy:c.busy||st.busy||!!st.run||!!st.job?.worker_active||!!st.job?.cancel_pending||!canResetNotes(tab)};},
   stopped:()=>{const j=s.controller.state.job;return !!j&&!j.worker_active&&j.state!=='completed';},
   choose:path=>w.chooseFolderPath(tab,path),
   restore:async e=>{await w.chooseFolderPath(tab,e.folder);return {restored:e.ref?.jobId?await w.restoreBatchPreview(tab,e.ref.jobId,e.folder):false};},
   resetSnapshot:()=>({...w.stepCapture(tab),save:saveOf()}),
   reset:async options=>{w.resetInputs({full:true,rules:!!options.rules});document.dispatchEvent(new CustomEvent('omniforge:workspace-context-changed',{detail:{cause:'reset',tab}}));w.detachPreview(tab,'이 탭을 초기화했어요 · 미리보기를 지웠어요. 폴더는 그대로예요.');await w.resetView();},
   resetRestore:async snap=>{w.restoreStepSettings(tab,snap.settings);const v=snap.save;if(tab==='md'&&v.saveMode)w.setBatchSaveMode(tab,v.saveMode);s.mode.value=v.mode;s.backup.input.checked=v.backup;s.body.input.checked=v.body;s.filename.input.checked=v.filename;s.folder.input.checked=v.folder;s.attachment.input.checked=!!v.attachment;
    s.controller.invalidate('초기화 전 설정으로 돌아왔어요. 바뀔 곳은 적용할 때 다시 확인해요.');s.lastContext=s.contextKey();syncFilenameView();return {restored:snap.ref?.jobId?await w.restoreBatchPreview(tab,snap.ref.jobId,snap.folder):false};},
   rules:()=>['md','mask'].includes(tab)?(w.stepCapture(tab).settings.rules||[]).length:0});
 }
 // The mask apply button only runs after the step-3 confirmation (an extra on-screen gate; server checks are unchanged).
 cards[3].card.addEventListener('click',e=>{for(const tab of ['md','mask'])if(e.target?.closest?.('#of-'+tab+'-name-plan-apply')&&!confirms[tab].input.checked){e.preventDefault();e.stopImmediatePropagation();}},true);
 return {refresh,recoveryHost:()=>recoveryBox,finishHost:()=>finishBox};
}
stepCards=root.querySelector?.('.of-side-scroll')?installSteps(root.querySelector('.of-side-scroll')):null;
structureSteps=installStructureSteps();local.sync();
syncFilenameView();
})();
