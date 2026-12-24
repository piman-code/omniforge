/* Conversion tab step cards (approved test view, 2026-10-20): ① 폴더 고르기 ② 변환할 문서 확인 ③ 변환하기.
 * Conversion-only controls move into the cards unchanged (ids and handlers kept). Controls shared with the
 * MD/privacy tabs (folder, start, stop, retry, result folder) stay where they are, hidden on this tab; the cards
 * show buttons that press them, so the MD/privacy card layer keeps sole ownership of their position. */
(()=>{'use strict';
const $=id=>document.getElementById(id),root=$('of-draft'),w=window.OmniForgeWorkspaceTools,F=window.OmniForgeFlowSteps;
if(!root||!w?.conversionView||!F)return;
const side=root.querySelector('#of-panel>.of-side'),title=$('of-title');if(!side||!title)return;
const M=F.model,count=x=>Number(x||0).toLocaleString('ko-KR');
const make=(tag,text,cls)=>{const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(cls)el.className=cls;return el;};
const button=(label,fn,id)=>{const b=make('button',label);b.type='button';if(id)b.id=id;b.onclick=fn;return b;};
const press=id=>{const el=$(id);if(el&&!el.disabled)el.click();};
const details=(id,summary,...children)=>{const d=make('details',undefined,'of-step-advanced');d.id=id;d.append(make('summary',summary),...children.filter(Boolean));return d;};
const memory={manual:null,auto:0,peek:{}};
const built=F.cards(document,'of-convert',{fix:go,peek:togglePeek}),C=built.list;built.box.hidden=true;title.after(built.box);

// Card 1: folder. The typed path stays available, folded.
const found=make('div',undefined,'of-step-state');found.id='of-convert-found';found.hidden=true;found.setAttribute('role','status');
const pick=button('폴더 고르기',()=>press('of-folder'),'of-convert-pick');
const pathField=$('of-input-path')?.closest('.field');
C[1].content.append(make('p','MD로 바꿀 문서가 들어 있는 폴더를 고르세요. 원본 파일은 바뀌지 않아요.','of-step-hint'),found,pick,make('small','폴더를 이 창에 끌어다 놓아도 돼요.','of-flow-small'),details('of-convert-path-more','경로 직접 입력',pathField));
const next1=button('다음: 변환할 문서 확인',()=>{memory.manual=memory.auto>2?2:null;refresh();},'of-convert-next-1');C[1].actions.append(next1);

// Card 2: what will be converted. Counts come from the server's folder analysis; settings fold away.
const chips=make('div',undefined,'of-flow-chips');chips.id='of-convert-formats';chips.setAttribute('aria-label','찾은 문서 형식');
const notes=make('div',undefined,'of-flow-notes');notes.id='of-convert-notes';
const pageAll=button('이 쪽 문서 모두 고르기',()=>{const box=$('of-page-select');if(box&&!box.disabled&&!box.checked)box.click();},'of-convert-select-page');
const options=$('of-convert-options'),leftovers=options?[...options.querySelectorAll(':scope>small')]:[];
const settings=details('of-convert-settings','변환 설정 (그대로 두어도 돼요)',$('of-analysis'),$('of-html-tables')?.closest('.field'),$('of-compare-controls'),...leftovers);
// A/B: two plain choices drive the existing comparison mode (#of-compare-mode); the B-folder fields follow the choice.
const abChoice=make('fieldset',undefined,'of-note-save-choice of-convert-ab'),compareBox=settings.querySelector('#of-compare-controls'),compareMode=compareBox?.querySelector('#of-compare-mode');abChoice.id='of-convert-ab';abChoice.append(make('legend','무엇을 변환할까요?'));
for(const [value,label,hint] of [['all','모두 변환','오른쪽에서 고른 문서를 모두 변환해요.'],['missing','아직 변환 안 된 것만','기존 결과 폴더(B)와 비교해 B에 없는 문서만 고를 수 있어요.']]){const option=make('label',undefined,'of-note-save-option'),radio=make('input'),text=make('span',label);radio.type='radio';radio.name='of-convert-ab';radio.value=value;radio.id='of-convert-ab-'+value;text.append(make('small',hint));option.append(radio,text);abChoice.append(option);
 radio.onchange=()=>{if(!radio.checked||!compareMode||w.snapshot().conversionLocked){refresh();return;}const want=value==='missing'?'diff':'normal';if(compareMode.value!==want){compareMode.value=want;compareMode.onchange?.();}refresh();};}
if(compareMode?.closest('.of-tools-field'))compareMode.closest('.of-tools-field').hidden=true;
C[2].content.append(make('p','오른쪽 목록에서 변환할 문서를 체크하세요. 맨 위 칸을 누르면 이 쪽 문서를 모두 고를 수 있어요.','of-step-hint'),chips,notes,abChoice,...(compareBox?[compareBox]:[]),pageAll,settings);
const next2=button('',()=>{memory.manual=3;refresh();},'of-convert-next-2');C[2].actions.append(next2);
// Fewer documents than before came back (other pages, or gone after the rescan): say how many.
const restoredOf=(n,ref)=>{const total=(ref?.selected||[]).length;return n>0&&n<total?{restored:false,partial:count(n)+' / '+count(total)+'개'}:{restored:n>0};};
// Shared step tools: typed path (the existing field below), undo after a folder change, tab reset.
const steps=window.OmniForgeStepCommon?.register('convert',{pathEntry:$('of-convert-path-more'),barHost:built.box,barKey:'of-convert',capture:()=>w.stepCapture('convert'),choose:path=>w.chooseFolderPath('convert',path),
 restore:async e=>{await w.chooseFolderPath('convert',e.folder,e.items);return restoredOf(w.restoreConversionSelection(e.ref),e.ref);},
 resetSnapshot:()=>w.stepCapture('convert'),reset:async()=>{w.resetInputs();await w.resetView();},
 resetRestore:async snap=>{w.restoreStepSettings('convert',snap.settings);if(w.snapshot().library)await w.query(snap.settings.filters,snap.settings.sort,snap.settings.direction);return restoredOf(w.restoreConversionSelection(snap.ref),snap.ref);}});

// Card 3: where results go, then progress, stop/resume, failures and retry.
const panel=make('div',undefined,'of-step-state');panel.id='of-convert-state';panel.hidden=true;panel.setAttribute('aria-live','polite');
const out=make('div',undefined,'of-step-state');out.id='of-convert-output';
const setup=make('div',undefined,'of-step-setup');setup.id='of-convert-setup';
setup.append(make('h3','어디에 저장하나요?','of-step-heading'),out,$('of-naming')?.closest('.field'),details('of-convert-more','자세히 보기',$('of-structure'),make('small','진행률은 처리한 문서 수이며 품질 점수가 아니에요. 이미 변환한 문서는 원본·엔진·옵션이 같은지 다시 확인한 뒤에만 기존 결과를 써요.','of-flow-small')));
// Risk grades of the converted notes (shared picker, as in 구조 정리): the source documents carry no grade, so this is the
// result folder's — what its notes follow unless their front matter names one. Shown once notes were saved there.
const G=window.OmniForgeGrades,gradeWrap=make('div',undefined,'of-convert-grades');gradeWrap.id='of-convert-grades';gradeWrap.hidden=true;
const grades=G&&w.api?G.picker(document,{id:'of-convert-grade',api:w.api}):null;
if(grades)gradeWrap.append(make('small','변환한 노트는 머리말에 등급이 없으면 결과 폴더의 등급을 따라요. ③ 노트끼리 잇기가 링크와 AI 요청문에서 이 등급을 지켜요.','of-flow-small'),grades.box);
C[3].content.append(panel,gradeWrap,setup);
const run=button('',()=>press('of-main-action'),'of-convert-run'),stop=button('진행 저장·멈추기',()=>press('of-stop'),'of-convert-stop'),retry=button('',()=>press('of-retry'),'of-convert-retry'),open=button('결과 폴더 열기',()=>press('of-finish'),'of-convert-open'),restart=button('새 작업 시작',()=>$('of-new-work')?.click(),'of-convert-new');
C[3].actions.append(run,retry,open,stop,restart);

// Rarely used conversion tools move from the sub-menu above the tab into "더보기" (approved choice 1).
const more=window.OmniForgeMoreMenu,nav=$('of-conversion-nav');let toolsSection=null;
if(more?.menu&&nav){toolsSection=make('section');toolsSection.id='of-more-convert';toolsSection.append(make('strong','문서 변환 도구'),nav);const guide=$('of-engine-guide');if(guide){guide.dataset.closesMenu='true';toolsSection.append(guide);}
 for(const b of nav.querySelectorAll('[data-workspace]')){b.dataset.closesMenu='true';if(b.dataset.workspace==='convert')b.textContent='폴더·진행 (기본 화면)';}
 more.menu.insertBefore(toolsSection,more.tools||null);}
const smart=$('of-smart-panel');if(smart){const back=button('← 문서 변환 단계로 돌아가기',()=>root.querySelector('[data-workspace="convert"]')?.click(),'of-smart-back');back.className='of-smart-back';smart.prepend(back);}

function go(k){const v=w.conversionView(),phase=M.convertPhase(v);if(k>memory.auto||M.CONVERT_LOCKED.includes(phase)||phase==='finished')return;memory.manual=k;memory.peek={};refresh();}
function togglePeek(k){if(C[k].card.dataset.peekable!=='true')return;memory.peek[k]=!memory.peek[k];refresh();}
function tone(el,value,...parts){el.dataset.tone=value;el.replaceChildren(...parts.filter(Boolean));el.hidden=!parts.some(Boolean);}
const line=text=>make('p',text);
function track(percent){const bar=make('div',undefined,'of-flow-track'),fill=make('i');fill.style.width=Math.max(0,Math.min(100,percent))+'%';bar.setAttribute('role','progressbar');bar.setAttribute('aria-label','문서 처리 진행률 · 품질 점수 아님');bar.setAttribute('aria-valuemin','0');bar.setAttribute('aria-valuemax','100');bar.setAttribute('aria-valuenow',String(Math.round(percent)));bar.append(fill);return bar;}
// Another tab's "원본에 적용" replaced a folder of this conversion in place; the server verified it was the app's own apply.
function elsewhereLine(v){const e=v.library?.changed_elsewhere||{};return e.output?line('결과가 다른 탭에서 바뀌었어요 · 원본에 적용한 가리기·정리가 결과 폴더에 들어 있어요. 변환 기록은 그대로예요.'):e.input?line('원본 폴더가 다른 탭에서 바뀌었어요 · 바뀐 문서는 다시 변환할 수 있어요. 변환 기록은 그대로예요.'):null;}
function statePanel(v,phase){
 const q=v.queue,c=M.convertCounts(q),pct=c.total?c.settled/c.total*100:0;let key=phase+'|'+c.settled+'|'+c.total+'|'+c.failed+'|'+(v.error||'')+'|'+JSON.stringify(v.library?.changed_elsewhere||{}),parts=[],kind='info';
 if(phase==='starting')parts=[make('strong','변환을 준비하고 있어요…'),line('입력 폴더와 고른 문서를 확인한 뒤 시작해요.')];
 else if(phase==='running'||phase==='stopping'){const names=(q?.items||[]).filter(x=>x.state==='running').map(x=>x.name).filter(Boolean);key+='|'+names.join('/');
  parts=[make('strong',(phase==='stopping'?'멈추는 중 · ':'변환 중 · ')+count(c.settled)+' / '+count(c.total)+'개'),line(phase==='stopping'?'지금 문서를 정리하고 멈춰요. 끝난 문서와 확인된 구간은 저장해요.':names.length?'지금: '+names.join(' · '):'다음 문서를 준비하고 있어요.'),track(pct),make('small','진행률은 처리한 문서 수이며 품질 점수가 아니에요.','of-flow-small')];}
 else if(phase==='paused'){kind='warn';parts=[make('strong','진행을 저장하고 멈췄어요 · '+count(c.settled)+' / '+count(c.total)+'개'),line('끝난 문서는 저장돼 있어요. 이어서 변환하면 남은 문서만 처리해요. 이어할 때 원본·조건·결과를 다시 확인해요.'),track(pct)];}
 else if(phase==='protected'){kind='bad';const reason=typeof q?.protective_stop_reason==='string'&&/^[A-Z_0-9: -]{1,160}$/.test(q.protective_stop_reason)?q.protective_stop_reason:'';
  parts=[make('strong','보호를 위해 멈췄어요 · 원인 확인이 필요해요'),line('보호 중단은 자동으로 이어하지 않아요. 원본과 결과 폴더를 확인한 뒤 새 작업으로 시작하세요.'),reason?details('of-convert-protected-more','자세히 보기',make('p','기록된 원인: '+reason)):null];}
 else if(phase==='finished'){kind=c.failed?'warn':c.done?'good':'info';
  const counts='새로 변환 '+count(c.newly)+'개 · 기존 결과 재사용 '+count(c.reused)+'개'+(c.failed?' · 실패 '+count(c.failed)+'개':'')+(c.skipped?' · 제외 '+count(c.skipped)+'개':'')+'. 원본은 그대로예요.';
  parts=[make('strong',c.failed?'변환은 끝났어요 · '+count(c.failed)+'개는 변환하지 못했어요':c.done?'✓ 끝났어요 · '+count(c.done)+'개 문서를 MD로 저장했어요':'처리한 문서가 없어요'),line(counts),c.failed?line('실패 이유는 오른쪽 목록에서 ‘실패’ 상태를 누르면 볼 수 있어요.'+(v.retryable?'':' 이 결과 폴더에서는 재시도할 수 없어요.')):null,
   elsewhereLine(v),details('of-convert-done-more','자세히 보기',make('p','결과 위치: '+(v.library?.output_root||'미확인')),make('p','표·수식·그림이 중요한 문서는 원문과 함께 열어 확인하세요. 진행률은 처리한 문서 수이며 품질 점수가 아니에요.'))];}
 else if(v.error&&!v.busy){kind='warn';parts=[line(v.error)];}
 if(panel.dataset.key!==key||panel.hidden===!parts.length){panel.dataset.key=key;tone(panel,kind,...parts);}
}
function refresh(){
 const active=w.snapshot().tab==='convert';built.box.hidden=!active;root.dataset.convertSteps=String(active);if(toolsSection)toolsSection.hidden=!active;
 if(!active){F.markPrimary(built.box,null);return;}
 const v=w.conversionView(),phase=M.convertPhase(v),auto=M.convertAuto(v,phase);
 if(auto!==memory.auto){memory.auto=auto;memory.manual=null;}
 if(memory.manual!==null&&(memory.manual>auto&&!(memory.manual===3&&auto===2&&v.selected>0)))memory.manual=null;
 const step=memory.manual??auto,final=phase==='finished'&&step===3,locked=M.CONVERT_LOCKED.includes(phase)||phase==='finished'||v.busy;
 built.box.dataset.step=String(step);built.box.dataset.phase=phase||'setup';
 F.paint(document,built,{step,auto,final,locked,peek:memory.peek,names:{1:'폴더 고르기',2:'변환할 문서 확인',3:'변환하기'},summaries:{1:M.convertSummary(1,v,phase),2:M.convertSummary(2,v,phase),3:M.convertSummary(3,v,phase)},peekLines:k=>M.convertPeek(k,v,phase)});
 // Card 1
 const totals=v.library?.analysis?.totals||{},folder=$('of-folder');
 pick.textContent=v.input?'다른 폴더 고르기':'폴더 고르기';pick.disabled=!folder||folder.disabled;pick.dataset.dropActive=folder?.dataset.dropActive||'false';
 if(!v.input)tone(found,'info');
 else if(!v.library)tone(found,v.busy?'info':'warn',make('strong',v.busy?'폴더 안의 문서를 확인하고 있어요…':'폴더를 확인하지 못했어요'),make('p',v.input,'of-flow-path'),!v.busy&&v.error?line(v.error):null);
 else tone(found,'good',make('strong','✓ '+count(totals.files??v.library.total)+'개 문서를 찾았어요'),make('p',v.input,'of-flow-path'),elsewhereLine(v));
 next1.hidden=!v.library;next1.disabled=v.busy;
 // Card 2
 const formats=M.convertFormats(v),unsupported=M.convertUnsupported(v);chips.replaceChildren(...formats.map(text=>make('span',text,'of-flow-chip')));chips.hidden=!formats.length;
 const noteParts=[];
 if(unsupported.length)noteParts.push(make('strong','지원하지 않는 형식 '+count(unsupported.reduce((s,x)=>s+x.files,0))+'개는 건너뛰어요'),line(unsupported.map(x=>x.name+' '+count(x.files)).join(' · ')+' · 원본은 그대로 둬요.'));
 if(Number(totals.empty_files)>0)noteParts.push(line('빈 원본(0바이트) '+count(totals.empty_files)+'개는 변환할 수 없어요.'));
 if(Number(totals.reuse_candidates)>0)noteParts.push(line('이미 변환한 문서 '+count(totals.reuse_candidates)+'개는 원본이 같으면 다시 변환하지 않고 기존 결과를 써요.'));
 if(v.lockReason&&step===2)noteParts.push(line(v.lockReason));
 const noteKey=noteParts.map(x=>x.textContent).join('|');if(notes.dataset.key!==noteKey){notes.dataset.key=noteKey;notes.replaceChildren(...noteParts);}notes.hidden=!noteParts.length;notes.className='of-step-state of-flow-notes';notes.dataset.tone=unsupported.length?'warn':'info';
 const pageBox=$('of-page-select');pageAll.hidden=!v.library||!v.pageEligible||v.selected>=v.pageEligible;pageAll.disabled=!pageBox||pageBox.disabled;
 next2.textContent='다음: 변환하기 ('+count(v.selected)+'개)';next2.disabled=v.busy||v.selected<1;
 // Card 3
 statePanel(v,phase);setup.hidden=!!phase;
 const output=v.library?.output_root||'';
 // A result folder inside an Obsidian vault would add 노트·첨부 folders and record files there and
 // cannot recognise the vault's existing notes; the vault sync tab is made for that case.
 const vault=v.library?.output_vault||'',outKey=vault?'vault|'+vault+'|'+output:'';
 if(vault){if(out.dataset.key!==outKey){out.dataset.key=outKey;const go=make('button','① 탭 열기');go.type='button';go.id='of-convert-vault-sync';go.onclick=()=>document.getElementById('of-tab-vault')?.click();
  tone(out,'warn',make('strong','이 결과 폴더는 Obsidian 볼트 안이에요'),make('p',output,'of-flow-path'),line('볼트에 쌓으려면 ① ‘문서를 노트로 바꾸기’ 탭을 써 주세요. 볼트에 이미 있는 노트를 알아보고 새 문서만 넣어요.'),line('여기서 변환하면 볼트 안에 노트·첨부 폴더와 기록 파일이 새로 생기고, 이미 있는 문서도 다시 만들어질 수 있어요.'),go);}}
 else{out.dataset.key='';tone(out,'info',make('strong',v.compare?'지정한 결과 폴더에 저장해요 (A/B 비교)':'입력 폴더 안에 ‘변환 결과’ 폴더를 만들어요'),make('p',output||(v.input?v.input+'/변환 결과':''),'of-flow-path'),make('small','원본 파일은 바뀌지 않아요. 노트와 첨부는 원래 하위 폴더 구조대로 저장해요.','of-flow-small'));}
 const main=$('of-main-action'),c=M.convertCounts(v.queue);
 const showGrades=!!grades&&phase==='finished'&&c.done>0&&!!output;gradeWrap.hidden=!showGrades;if(showGrades&&grades.path!==output)grades.load(output);
 run.textContent=phase==='paused'?'이어서 변환':'선택 문서 변환하기 ('+count(v.selected)+'개)';run.hidden=!(phase===''||phase==='paused');run.disabled=!main||main.disabled;run.title=main?.title||'';
 stop.hidden=!(phase==='running'||phase==='stopping');stop.disabled=!$('of-stop')||$('of-stop').disabled;
 const retryable=Number(v.queue?.counts?.failed||0)+Number(v.queue?.counts?.deferred_failed||0);retry.textContent='실패 문서 재시도 ('+count(retryable)+'개)';retry.hidden=!(phase==='finished'&&c.failed>0&&v.retryable);retry.disabled=!$('of-retry')||$('of-retry').disabled;retry.title=$('of-retry')?.title||'';
 open.hidden=!(phase==='finished'&&c.done>0);open.disabled=!$('of-finish')||$('of-finish').disabled;
 restart.hidden=!['finished','paused','protected'].includes(phase);
 const snap=w.snapshot(),wantMissing=compareMode?.value==='diff';for(const radio of abChoice.querySelectorAll('input')){radio.checked=radio.value===(wantMissing?'missing':'all');radio.disabled=!compareMode||snap.conversionLocked;}if(compareBox)compareBox.hidden=!wantMissing;
 const compareApply=$('of-compare-apply'),comparePending=step===2&&wantMissing&&(!snap.compare||!!snap.compareDirty);
 const key=M.convertPrimary(step,v,phase);
 F.markPrimary(built.box,comparePending&&compareApply&&!compareApply.disabled?compareApply:{folder:pick,next1,next2,run,retry,open}[key]||null);
 steps?.touch();
}
for(const name of ['omniforge:workspace-status','omniforge:workspace-rendered','omniforge:tab-changed','omniforge:queue-status'])document.addEventListener(name,refresh);
// The native drag highlight targets the shared folder button; mirror it on the card's button.
const dragActive=window.omniforgeFolderDragActive;if(typeof dragActive==='function')window.omniforgeFolderDragActive=value=>{const result=dragActive(value);pick.dataset.dropActive=String(!!value&&w.snapshot().tab==='convert');return result;};
refresh();
})();
