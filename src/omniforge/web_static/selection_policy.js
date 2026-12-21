/* One decision for selection eligibility, visible explanation and submission.
 * Pure data only: never reads files, storage, network or document contents. */
(function (root) {
  'use strict';
  const result=(code,reason)=>Object.freeze({allowed:!code,code,reason});
  function lock(context={}) {
    const q=context.queue;
    if(context.settingsBusy)return result('SETTINGS_PENDING','작업 설정을 불러오는 중입니다. 확인이 끝나면 문서를 선택할 수 있습니다.');
    if(context.busy)return result('PREPARING','문서 목록·변환 준비를 확인 중입니다. 확인이 끝나면 선택할 수 있습니다.');
    if(q&&q.worker_active!==false)return result('WORKER_UNCONFIRMED',q.worker_active===true?'변환 실행 중에는 대상 선택을 바꿀 수 없습니다. 조회·필터는 사용할 수 있습니다.':'작업 실행 상태를 확인하지 못했습니다. 상태 확인 전에는 대상 선택을 바꾸지 않습니다.');
    if(q?.state==='stopped')return result('PROTECTED_STOP','보호 중단입니다. 원인 확인 전에는 대상 변경·일반 이어하기를 허용하지 않습니다.');
    if(['cancelled','interrupted'].includes(q?.state))return result('PRESERVED_QUEUE','중단된 큐의 대상을 보존하고 있습니다. 이어하기 또는 기록을 보존하는 새 작업을 이용하세요.');
    return result('','');
  }
  function document(item={},context={}) {
    const locked=lock(context);if(!locked.allowed)return locked;
    if(item.metadata_only)return result('HISTORY_ONLY','이전 작업의 읽기 전용 기록입니다. 새 대상으로 선택하려면 현재 폴더를 다시 분석하세요.');
    if(item.admission_error==='SOURCE_EMPTY'||item.bytes===0)return result('SOURCE_EMPTY','원본이 0바이트여서 변환 대상으로 선택할 수 없습니다.');
    if(!Number.isFinite(item.bytes)||item.bytes<0)return result('SOURCE_SIZE_UNKNOWN','원본 용량이 확인되지 않아 선택을 보류했습니다. 폴더를 다시 분석하세요.');
    if(item.comparison?.status==='matched')return result('MATCHED','B에 같은 상대 위치·이름이 있습니다. 누락 문서만 선택할 수 있습니다.');
    if(item.comparison?.status==='review')return result('COMPARISON_REVIEW','이름 중복·기존 출력 충돌 등 확인이 필요해 선택을 보류했습니다. 처리 사유를 확인하세요.');
    if(item.eligible===false||item.admission_error)return result('ADMISSION_BLOCKED','서버가 현재 변환 대상으로 허용하지 않은 문서입니다. 폴더를 다시 분석해 상태를 확인하세요.');
    if(['completed','reused','running','failure_blocked','deferred_failed'].includes(item.state))return result('PRESERVED_DOCUMENT','기존 처리 상태를 보존합니다. 실패 문서는 재시도, 새 선택은 폴더 재분석을 이용하세요.');
    if(context.compareDirty||context.compare&&item.comparison?.status!=='missing')return result('COMPARISON_PENDING','현재 A/B 비교가 확인되지 않았습니다. 비교를 다시 적용하세요.');
    return result('','현재 페이지의 변환 가능한 문서입니다.');
  }
  function page(items,selected,context={}) {
    const ids=items.filter(item=>document(item,context).allowed).map(item=>item.document_id||item.id);
    const allowed=new Set(ids),selectedIds=[...selected].filter(id=>allowed.has(id));
    return Object.freeze({ids,selectedIds,all:ids.length>0&&selectedIds.length===ids.length,mixed:selectedIds.length>0&&selectedIds.length<ids.length});
  }
  const policy=Object.freeze({lock,document,page});
  if(typeof module==='object'&&module.exports)module.exports=policy;
  else root.OmniForgeSelection=policy;
})(globalThis);
