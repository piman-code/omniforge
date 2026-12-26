/* Work-flow conveniences (ux_flow.js, 2026-10-21): the pure model with synthetic server responses, the rule-set
 * replacement code of workspace.js run on stubs, and source guards (no delete path, no automatic start or restore).
 * Layout, both themes and the real screens are checked in fixtures/render_ux_flow_ui.cjs. No server, files or network. */
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const base=path.resolve(process.argv[2]||path.join(__dirname,'../src/omniforge/web_static'));
const read=name=>fs.readFileSync(path.join(base,name),'utf8'),read_=read;
const checks=[];const ok=(name,fn)=>{fn();checks.push(name);};
const M=require(path.join(base,'ux_flow.js')).model;
const hex=c=>c.repeat(32);

ok('11 time left: only a server estimate is shown',()=>{
 assert.equal(M.etaText(null),null);assert.equal(M.etaText({eta_seconds:30,estimate:false}),null);assert.equal(M.etaText({eta_seconds:'x'}),null);
 assert.equal(M.etaText({eta_seconds:47,estimate:true}),'1분 미만 남음');assert.equal(M.etaText({eta_seconds:120,estimate:true}),'약 2분 남음');
 assert.equal(M.etaText({eta_seconds:3700,estimate:true}),'약 1시간 2분 남음');assert.equal(M.etaText({eta_seconds:7200,estimate:true}),'약 2시간 남음');
 const items=[{tab:'mask',worker_active:true,time_left:{eta_seconds:150,estimate:true}},{tab:'structure',worker_active:true,time_left:null}];
 assert.equal(M.etaFor(items,'mask'),'약 3분 남음');assert.equal(M.etaFor(items,'links'),null,'null estimate → nothing');assert.equal(M.etaFor(items,'md'),null);
});
ok('2 resume card: unfinished work per tab, closable, never restarts',()=>{
 const job=(tab,state,extra={})=>({tab,kind:'note_apply',job_id:hex('a'),state,processed:3,total:10,input_root:'/s/수업 노트',updated_at:'2026-10-20T01:02:03+00:00',...extra});
 const summary={tabs:{convert:{latest_state:'completed',unfinished:null},md:{latest_state:'waiting_review',unfinished:job('md','waiting_review',{kind:'md_scan'})},mask:{latest_state:'interrupted',unfinished:job('mask','interrupted')},structure:{latest_state:null,unfinished:null}},unavailable_sources:[{source:'convert',error:'OperationalError'}]};
 const items=M.resumeItems(summary);assert.deepEqual(items.map(i=>[i.tab,i.title]),[['mask','MD 일괄 정리 · 확인 기다림'],['mask','개인정보 가리기 · 중간에 멈춤']],'4단위: an md record opens ②');
 assert.match(items[1].detail,/폴더 ‘수업 노트’ · 처리 3 \/ 10개/);
 assert.equal(M.resumeItems(summary,new Set([items[1].key])).length,1,'closed items stay closed for the same state');
 assert.equal(M.resumeItems({tabs:{mask:{unfinished:job('mask','failed')}}},new Set([items[1].key])).length,1,'a new state shows again');
 assert.match(M.unavailableText(summary),/문서 변환/);assert.equal(M.unavailableText({}),'');
 for(const state of ['running','waiting_review','interrupted','cancelled','stale','failed','not_started']){const text=M.resumeGuide({state});assert.ok(text.length>5);assert.doesNotMatch(text,/시작했어요|이어서 했어요/);}
 assert.match(M.resumeGuide({state:'interrupted'}),/저절로 시작하지는 않아요/);assert.match(M.resumeGuide({state:'interrupted',kind:'md_scan'}),/② 카드의 \[이어서 확인\]/);assert.match(M.resumeGuide({state:'cancelled',kind:'note_apply'}),/③ 카드/);assert.match(M.resumeGuide({state:'waiting_review'},{restored:true}),/다시 불러왔어요/);
 assert.match(M.resumeGuide({state:'running'},{error:'작업 중'}),/폴더를 바꾸지 못했어요/);
});
ok('1 notices: in-app line, honest when macOS did not deliver',()=>{
 assert.deepEqual(M.noticeView({state:'completed',message:'개인정보 가리기 작업이 끝났습니다 (10/10).',delivered:true}),{tone:'good',text:'개인정보 가리기 작업이 끝났습니다 (10/10).',extra:''});
 assert.match(M.noticeView({state:'failed',message:'x',delivered:false,delivery_error:'NOTIFY_FAILED'}).extra,/앱 안에만/);
 assert.match(M.notifyStatus({enabled:true,min_seconds:30,watcher_active:true}),/30초/);assert.match(M.notifyStatus({enabled:false,watcher_active:true}),/꺼져/);
 assert.match(M.notifyStatus({enabled:true,watcher_active:false}),/감시가 꺼져/);assert.match(M.notifyStatus({damaged:true}),/손상/);assert.match(M.TEST_NOTE,/‘OmniForge’ 알림을 허용/);assert.match(M.TEST_NOTE,/스크립트 편집기/);
});
ok('3 rule sets: loading names the replacement, kinds match their tab',()=>{
 assert.equal(M.ruleSetFits('md','md'),true);assert.equal(M.ruleSetFits('md','mask'),false);assert.equal(M.ruleSetFits('mask','mask'),true);assert.equal(M.ruleSetFits('mask','mixed'),true,'4단위: ② loads mixed sets');assert.equal(M.ruleSetFits('mask','md'),true,'4단위: ② loads the old MD sets');assert.equal(M.ruleSetFits('convert','md'),false);
 const text=M.replaceNotice(3,{name:'학기말 정리',rule_count:2});assert.match(text,/지금 규칙 3개를 빼고 ‘학기말 정리’의 규칙 2개로 바꿔요/);assert.match(text,/합치지 않아요/);
 assert.match(M.ruleSetLine({kind:'mask',rule_count:2,updated:1760900000}),/^가리기 · 규칙 2개 · .+ 저장$/);
 assert.deepEqual(M.ruleName('  학생 가리기 '),{ok:true,name:'학생 가리기'});for(const bad of ['','  ','a\nb','x'.repeat(101)])assert.equal(M.ruleName(bad).ok,false);
 const undo=M.undoRuleText('학기말 정리',3);assert.match(undo.title,/학기말 정리/);assert.match(undo.detail,/이전 규칙 3개/);
});
ok('4/5 result: latest job of this folder, honest Obsidian hint, next tabs fill only',()=>{
 const rec=(state,input,extra={})=>({tab:'mask',job_id:hex('b'),state,input_root:input,output_root:input,...extra});
 assert.equal(M.pickFinished([rec('waiting_review','/a'),rec('completed','/a')],'/a'),null,'a newer unfinished job hides the old result');
 assert.equal(M.pickFinished([rec('completed','/b'),rec('completed','/a/')],'/a').input_root,'/a/');assert.equal(M.pickFinished([rec('completed','/a',{output_root:null})],'/a'),null);
 assert.match(M.obsidianHint({installed:false,vault_root:null,openable:false,reason:'not_installed'}),/설치되어 있지 않아 열 수 없어요 · Finder에서 보기를 쓰세요/);
 assert.equal(M.obsidianHint({installed:true,vault_root:null,openable:false,reason:'outside_vault'}),'이 폴더는 Obsidian 볼트 밖이라 열 수 없어요 · Finder에서 보기를 쓰세요.');
 assert.match(M.obsidianHint({installed:true,vault_root:'/s/노트 보관함',openable:false,reason:'not_registered'}),/‘노트 보관함’ 안에 있지만 Obsidian에 아직 등록되지 않아 열 수 없어요/);
 assert.match(M.obsidianHint({installed:true,vault_root:'/s/노트 보관함',vault_name:'노트 보관함',openable:true}),/볼트 ‘노트 보관함’ 안의 폴더예요/);assert.equal(M.obsidianHint(undefined),'');
 // A marker folder alone (old server, no vault list answer) is never shown as openable.
 assert.equal(M.obsidianOpenable({installed:true,vault_root:'/s/v'}),false);assert.equal(M.obsidianOpenable({openable:true}),true);
 assert.equal(M.resultView({path:'/s/x',obsidian:{installed:true,vault_root:null,openable:false,reason:'outside_vault'}}).obsidianOpen,false);
 assert.deepEqual([M.resultView({path:'/s/x',obsidian:{openable:true,vault_name:'v'}}).obsidianOpen,M.resultView({path:'/s/x',obsidian:{openable:true,vault_name:'v'}}).vault],[true,'v']);
 const view=M.resultView({path:'/s/변환 결과',next_tabs:[{tab:'md',value:'/s/변환 결과'},{tab:'mask',value:'/s/변환 결과'},{tab:'structure',value:'/s/변환 결과'},{tab:'ai',value:'/x'}],obsidian:{installed:true,vault_root:null}});
 assert.deepEqual(view.next.map(n=>[n.tab,n.label]),[['mask','이 결과로 개인정보 가리기'],['links','이 결과로 노트끼리 잇기']],'4단위: md and mask both open ② — one button');
 assert.deepEqual(M.resultView({path:'/s/x',next_tabs:[{tab:'md',value:'/s/x'}]}).next.map(n=>n.tab),['mask'],'an md-only list still offers ②');assert.equal(view.name,'변환 결과');
});
ok('6 changed files: read only, later edits flagged',()=>{
 const d={state:'completed',backup_available:true,current_readable:true,changed_total:2,unchanged_files:3,changed_after_total:1,unverified_files:0,changed_files:[
  {path:'a.md',operation_change:'modified',current:'same_as_after',changed_after:false,diff_preview:{available:true,diff:'--- 백업/a.md\n+++ 지금/a.md',truncated:false,identical:false}},
  {path:'d.md',operation_change:'unchanged',current:'changed_after',changed_after:true,diff_preview:{available:false,reason:'NOT_TEXT'}}]};
 const s=M.diffSummary(d);assert.equal(s.title,'바뀐 파일 2개 · 그대로인 파일 3개');assert.match(s.lines[0].text,/또 바꾼 파일 1개 · 이 시점으로 되돌리면 그 변경이 사라질 수 있어요/);assert.match(s.readOnly,/파일은 바꾸지 않아요/);
 const [a,b]=d.changed_files.map(M.diffFile);assert.equal(a.change,'내용 바뀜');assert.equal(a.after,false);assert.match(a.text,/백업\/a\.md/);
 assert.equal(b.after,true);assert.equal(b.current,'지금: 그 뒤 또 바뀜');assert.match(b.note,/글자 파일이 아니라/);
 assert.match(M.diffSummary({state:'rolled_back',backup_available:false,changed_total:1}).lines[0].text,/이미 되돌린/);
 assert.match(M.diffSummary({state:'completed',backup_available:false,changed_total:1}).lines[0].text,/백업이 없어/);
});
ok('13 backup space: counts and advice, no delete',()=>{
 assert.equal(M.bytes(0),'0B');assert.equal(M.bytes(1536),'1.5KB');assert.equal(M.bytes(123456789),'118MB');
 const u=M.usageView({count:3,total_bytes:5*1024*1024,oldest_created_at:'2026-06-01T00:00:00+00:00',retention_days:90,over_retention:[{backup_root:'/s/백업/1',age_days:101,bytes:4096,review_date:'2026-09-01T00:00:00+00:00'}],complete:true,deletes_anything:false});
 assert.equal(u.tone,'warn');assert.match(u.lines[0],/백업 3개 · 모두 5.0MB/);assert.match(u.lines[2],/90일이 지난 백업 1개/);assert.match(u.advice,/앱은 백업을 지우지 않아요.*Finder.*휴지통/);
 assert.equal(u.over[0].path,'/s/백업/1');assert.match(u.over[0].detail,/101일 지남/);
 assert.equal(M.usageView({count:0,total_bytes:0,over_retention:[]}).tone,'info');assert.match(M.usageView({count:1,total_bytes:10,complete:false}).lines[0],/일부만 셈/);
});
ok('13b leftover working folders: sizes, what stays, moved only on request',()=>{
 const idle=M.tidyView({state:'idle'});assert.equal(idle.clean,false);assert.equal(idle.measure,true);assert.match(idle.lines[0],/재 볼 수 있어요/);
 const G=1024**3,plan={folders:12,total_bytes:56*G,bytes:{ledger:43*G,staging:10*G,tmp:3*G},skipped:{running:1,unfinished:2}};
 const ready=M.tidyView({state:'ready',plan,work_active:false});
 assert.equal(ready.clean,true);assert.equal(ready.measureLabel,'다시 재기');assert.match(ready.lines[0],/약 56GB/);assert.match(ready.lines[1],/조각 43GB · 만들다 만 결과 10GB · 임시 파일 3.0GB/);assert.match(ready.lines[2],/묶음 3개는 건드리지 않아요/);
 const busy=M.tidyView({state:'ready',plan,work_active:true});assert.equal(busy.clean,false);assert.match(busy.lines.at(-1),/도는 동안에는 옮길 수 없어요/);
 assert.equal(M.tidyView({state:'ready',plan:{folders:0,bytes:{},skipped:{}}}).clean,false);
 for(const state of ['measuring','cleaning']){const v=M.tidyView({state,progress:{done:3,total:98}});assert.equal(v.measure,false);assert.equal(v.clean,false);assert.match(v.lines[0],/3\/98/);}
 const done=M.tidyView({state:'done',result:{moved_folders:12,moved_bytes:56*G,in_bin:true,failed:0}});assert.equal(done.tone,'info');assert.match(done.lines[0],/56GB를 휴지통으로 옮겼어요/);assert.match(done.lines[1],/휴지통을 비우면/);
 const left=M.tidyView({state:'done',result:{moved_folders:12,moved_bytes:G,in_bin:false,folder:'/s/queue-tidy/20261118-000000',failed:2}});
 assert.equal(left.tone,'warn');assert.match(left.lines[1],/직접 휴지통으로 옮겨 주세요: \/s\/queue-tidy\/20261118-000000/);assert.match(left.lines[2],/2군데는 그대로/);
 assert.equal(M.tidyView({state:'failed'}).tone,'warn');assert.match(M.TIDY_ERRORS.CONVENIENCE_QUEUE_TIDY_WORK_ACTIVE,/끝난 뒤/);
 // scratch folders of a run are counted with the temporary files
 assert.match(M.tidyView({state:'ready',plan:{folders:2,total_bytes:5*G,bytes:{ledger:0,staging:0,tmp:2*G,work:3*G},skipped:{}}}).lines[1],/임시 파일 5.0GB/);
 // copies of images and attachments that old structure checks kept are named only when there are any
 assert.doesNotMatch(ready.lines[1],/노트끼리 잇기/);
 assert.match(M.tidyView({state:'ready',plan:{folders:1,total_bytes:38*G,bytes:{ledger:0,staging:0,tmp:0,work:0,structure:38*G},skipped:{}}}).lines[1],/임시 파일 0B · 노트끼리 잇기 검사가 복사해 둔 그림·첨부 38GB$/);
 // automatic pass: on unless switched off; says what the last one did
 assert.deepEqual(idle.auto,{enabled:true,line:''});assert.equal(M.tidyView({state:'idle',auto:{enabled:false,last:null}}).auto.enabled,false);
 const auto=M.tidyView({state:'idle',auto:{enabled:true,last:{moved_folders:7,moved_bytes:22*G,in_bin:true,failed:0}}});
 assert.equal(auto.tone,'info');assert.match(auto.auto.line,/약 22GB를 자동으로 휴지통으로 옮겼어요/);
 const autoLeft=M.tidyView({state:'idle',auto:{enabled:true,last:{moved_folders:1,moved_bytes:G,in_bin:false,folder:'/s/queue-tidy/x-auto-run-001'}}});
 assert.equal(autoLeft.tone,'warn');assert.match(autoLeft.auto.line,/직접 옮겨 주세요: \/s\/queue-tidy\/x-auto-run-001/);
 const autoFail=M.tidyView({state:'idle',auto:{enabled:true,last:{error:'QUEUE_TIDY_FAILED'}}});assert.equal(autoFail.tone,'warn');assert.match(autoFail.auto.line,/자동으로 정리하지 못했어요/);
 assert.equal(M.tidyView({state:'idle',auto:{enabled:true,last:{moved_folders:0,moved_bytes:0,in_bin:false}}}).auto.line,'');
 // copies of structure checks moved by themselves are named as such
 assert.match(M.tidyView({state:'idle',auto:{enabled:true,last:{what:'structure',moved_folders:3,moved_bytes:13*G,in_bin:true}}}).auto.line,/^노트끼리 잇기 검사가 복사해 둔 그림·첨부 약 13GB를 자동으로 휴지통으로 옮겼어요/);
 assert.match(auto.auto.line,/^방금 끝난 변환의 중간 파일/);
 // previews of 개인정보 가리기 nobody saved: how many were retired and what the file shrank to
 assert.equal(idle.mask,'');assert.equal(idle.sent,'');
 const M0=1024**2,mask=M.tidyView({state:'idle',mask:{db_bytes:500*M0,free_bytes:0,last:{retired:152,removed_rows:1343803,compacted:true,before_bytes:2300*M0}}});
 assert.match(mask.mask,/오래된 미리보기 152개의 기록을 정리했어요.*다시 미리보기.*가리기 기록 파일 2\.2GB → 500MB/);
 assert.match(M.tidyView({state:'idle',mask:{db_bytes:2300*M0,free_bytes:1800*M0,last:{retired:2,removed_rows:9,compacted:false,before_bytes:2300*M0}}}).mask,/빈 자리 약 1\.8GB는 작업이 쉬는 때 줄여요/);
 assert.equal(M.tidyView({state:'idle',mask:{db_bytes:9,free_bytes:0,last:{retired:0,removed_rows:0,compacted:false,before_bytes:9}}}).mask,'');
 assert.match(M.tidyView({state:'idle',mask:{db_bytes:9,free_bytes:0,last:{error:'MD_BATCH_TIDY_FAILED'}}}).mask,/자동으로 정리하지 못했어요/);
 // the running total of what went to the bin, until the user says the bin was emptied
 assert.match(M.tidyView({state:'idle',sent_bytes:53*G}).sent,/휴지통으로 보낸 것 약 53GB · Finder에서 휴지통을 비워야/);
});
ok('14 history: local days asked one day wider, filters mapped',()=>{
 assert.equal(M.shiftDay('2026-03-01',-1),'2026-02-28');assert.equal(M.shiftDay('2026-12-31',1),'2027-01-01');
 const q=M.historyBody({from:'2026-10-01',to:'2026-10-21',tab:'links',state:'stopped',folder:'  수업 자료 '});
 assert.deepEqual(q,{ok:true,body:{offset:0,limit:50,from_date:'2026-09-30',to_date:'2026-10-22',tabs:['structure'],states:['cancelled','interrupted','stale'],folder:'수업 자료'}});
 assert.deepEqual(M.historyBody({},100),{ok:true,body:{offset:100,limit:50}});
 assert.equal(M.historyBody({from:'2026-10-22',to:'2026-10-21'}).ok,false);assert.equal(M.historyBody({from:'10/21'}).ok,false);
 const local=new Date(2026,9,21,8,30).toISOString();assert.equal(M.inDays({created_at:local},{from:'2026-10-21',to:'2026-10-21'}),true);assert.equal(M.inDays({created_at:local},{from:'2026-10-22'}),false);
 const row=M.historyRow({tab:'mask',kind:'note_apply',state:'completed',save_mode:'replace',input_root:'/s/a',output_root:'/s/a',processed:2,total:2,created_at:local});
 assert.equal(row.tab,'mask');assert.equal(row.canOpen,true);assert.equal(row.canRestore,true);assert.match(row.title,/개인정보 가리기 · 완료$/);
 assert.equal(M.historyRow({tab:'convert',kind:'convert_queue',state:'failed'}).canOpen,false);assert.equal(M.historyRow({tab:'md',kind:'md_scan',state:'completed',save_mode:'copy',output_root:'/o'}).canRestore,false);
});

// ---- workspace.js: a rule set replaces the tab's rules, never merges, and drops the old preview ----
function hook(source,name){const start=source.indexOf(name+':(tab');assert.ok(start>0,name);let depth=0,i=source.indexOf('{',start);for(;i<source.length;i++){if(source[i]==='{')depth++;else if(source[i]==='}'&&--depth===0)break;}return source.slice(start+name.length+1,i+1);}
const workspace=read('workspace.js');
const adopt=workspace.slice(workspace.indexOf('function adoptJobRules'),workspace.indexOf('function draftRule'));
function stage(tab){
 const el=()=>({value:'',checked:false,hidden:false});const ids={'of-find':el(),'of-replace':el(),'of-whitespace':el(),'of-protect':{...el(),checked:false},'of-md-protect':el(),'of-mask-literal':el(),'of-mask-phrases':el(),'of-school-names':el(),'of-mask-all':el(),'of-mask-style':el(),'of-name-style':el()};
 const boxes=['name','phone','school','literal','name_list'].map(value=>({value,checked:true}));
 const calls=[];const ctx={state:{tab,rules:[{operation:'replace',query:'옛 규칙',replacement:'x'}],bundleId:'old',mode:'replace',draftDirty:true,pick:null},batches:{md:{busy:false},mask:{busy:false,names:['기존']}},
  locked:b=>!!b.busy,$:id=>ids[id],root:{querySelectorAll:()=>boxes},structuredClone,renderRules:()=>calls.push('renderRules'),invalidateBatch:(b,m)=>calls.push('invalidate:'+m),render:()=>calls.push('render'),Error,String,Array,Set,window:{}};
 vm.createContext(ctx);vm.runInContext(adopt+';this.adoptJobRules=adoptJobRules;this.apply='+hook(workspace,'applyRuleSet'),ctx);ctx.ids=ids;ctx.boxes=boxes;ctx.calls=calls;
 ids['of-find'].value='임시 찾기';ids['of-replace'].value='임시 바꾸기';ids['of-whitespace'].checked=true;return ctx;
}
ok('rule set replaces MD rules and clears the draft inputs',()=>{
 // 4단위: the typed rules live in ②; a set applied under the old key md goes to ② (state.tab mask).
 const c=stage('mask'),set={id:hex('c'),name:'학기말 정리',rules:[{operation:'delete',query:'(초안)',replacement:''}]};c.apply('md',set);
 assert.deepEqual(JSON.parse(JSON.stringify(c.state.rules)),set.rules,'old rules are gone, nothing merged');assert.equal(c.state.bundleId,hex('c'));assert.equal(c.state.mode,'delete');
 assert.equal(c.ids['of-find'].value,'');assert.equal(c.ids['of-replace'].value,'');assert.equal(c.ids['of-whitespace'].checked,false);
 assert.ok(c.calls.some(x=>x.startsWith('invalidate:규칙 세트 ‘학기말 정리’로 바꿨어요')),'old preview dropped');
 set.rules[0].query='changed later';assert.equal(c.state.rules[0].query,'(초안)','a copy, not the dialog object');
});
ok('rule set replaces privacy kinds and styles; wrong kinds and busy tabs refused',()=>{
 const c=stage('mask');c.state.tab='mask';
 c.apply('mask',{id:hex('d'),name:'학생 가리기',rules:[{mode:'mask',operation:'mask',pattern_kind:'phone',mask_style:'all',needle:''},{mode:'mask',operation:'mask',pattern_kind:'school',mask_style:'type',names:['가온고']}]});
 assert.deepEqual(c.boxes.filter(b=>b.checked).map(b=>b.value),['phone','school'],'kinds not in the set are unchecked');
 assert.equal(c.ids['of-school-names'].value,'가온고');assert.equal(c.ids['of-mask-all'].checked,true);assert.equal(c.ids['of-mask-style'].value,'all');assert.equal(c.ids['of-mask-literal'].value,'');
 assert.deepEqual([...c.batches.mask.names],[],'old name list is not kept');assert.equal(c.ids['of-protect'].checked,false,'protect choice stays as the user set it');
 const md=stage('mask');md.apply('md',{id:hex('a'),name:'가리기',rules:[{mode:'mask',operation:'mask',pattern_kind:'name',mask_style:'middle',needle:''}]});assert.deepEqual(md.boxes.filter(b=>b.checked).map(b=>b.value),['name'],'a mask set under the old key md loads into ②');
 // 4단위 (2026-11-03): ② takes a mixed set and splits it into its two groups; a typed-only set empties the mask boxes.
 const mixed=stage('mask');mixed.state.tab='mask';mixed.apply('mask',{id:hex('e'),name:'섞임',rules:[{mode:'mask',operation:'mask',pattern_kind:'name',mask_style:'middle',needle:''},{operation:'replace',query:'a',replacement:'b',ignore_whitespace:false}]});
 assert.deepEqual(mixed.boxes.filter(b=>b.checked).map(b=>b.value),['name']);assert.deepEqual(JSON.parse(JSON.stringify(mixed.state.rules)),[{operation:'replace',query:'a',replacement:'b',ignore_whitespace:false}]);assert.equal(mixed.state.bundleId,hex('e'));assert.equal(mixed.ids['of-find'].value,'');
 const typedOnly=stage('mask');typedOnly.state.tab='mask';typedOnly.apply('mask',{id:hex('f'),name:'문구만',rules:[{operation:'delete',query:'x',replacement:'',ignore_whitespace:false}]});assert.deepEqual(typedOnly.boxes.filter(b=>b.checked),[],'an old MD-only set loads and clears the mask boxes');assert.equal(typedOnly.state.mode,'delete');
 const busy=stage('mask');busy.batches.mask.busy=true;assert.throws(()=>busy.apply('md',{rules:[{operation:'find',query:'a'}]}),/WORKER_ALREADY_ACTIVE/);assert.equal(busy.state.rules[0].query,'옛 규칙');
 const other=stage('md');assert.throws(()=>other.apply('mask',{rules:[{mode:'mask'}]}),/WORKSPACE_TAB_INVALID/);assert.throws(()=>other.apply('md',{rules:[]}),/WORKSPACE_TAB_INVALID/);
});
ok('undo restores the earlier rules through the step snapshot and drops the preview again',()=>{
 const body=hook(workspace,'undoRuleSet');assert.match(body,/restoreStepSettings\(tab,settings\)/);assert.match(body,/invalidateBatch\(b,/);
 assert.match(workspace,/ruleSetApi:\(operation,body\)=>\{if\(!\['rules-save','rules-load'\]\.includes\(operation\)\)/,'only save and load go through the rule-set door');
});

{
 let clock=0,release,calls=0;const now=()=>clock;
 const read=M.paced(()=>{calls++;return new Promise(r=>{release=r;});},now);
 const first=read();assert.equal(calls,1);
 // Still waiting for the answer: later ticks do not send another request.
 read();read();assert.equal(calls,1);
 clock=5000;release(true);
 (async()=>{await first;
  clock=9999;await read();assert.equal(calls,1,'a 5 s answer waits 10 s before the next read');
  clock=15000;const second=read();assert.equal(calls,2);release(false);await second;
  clock=17999;await read();assert.equal(calls,2,'a failed read waits at least 3 s');
  clock=18000;const third=read();assert.equal(calls,3);release(false);await third;
  clock=23999;await read();assert.equal(calls,3,'two failures in a row wait 6 s');
  const src=read_('ux_flow.js');
  for(const name of ['pollActive','pollNotices','loadResume'])assert.match(src,new RegExp('paced\\('+name+'\\)'),name+' goes through paced');
  assert.match(src,/if \(usage\.busy\) \{ usage\.again = usage\.again \|\| force; return; \}/,'backup use is read one at a time; a forced refresh waits for it');
  console.log(JSON.stringify({ux_flow_paced:true}));
 })().catch(error=>{console.error(error);process.exitCode=1;});
}

// ---- source guards ----
ok('ux_flow never deletes files or backups, never restores or starts work by itself',()=>{
 const src=read('ux_flow.js');
 const actions=[...src.matchAll(/call\('([a-z/-]+)'/g)].map(m=>m[1]).concat([...src.matchAll(/convenience\('([a-z/-]+)'/g)].map(m=>m[1]));
 const allowed=new Set(['jobs/resume-summary','jobs/active','jobs/search','notify/settings','notify/settings-save','notify/recent','notify/test','rules/list','rules/rename','rules/delete','result/info','result/open-folder','result/open-obsidian','restore/diff','restore/file-diff','restore/usage','tidy/status','tidy/measure','tidy/clean']);
 // tidyAct() is the only other caller: the switch and "the bin was emptied" change a setting, nothing else
 assert.deepEqual([...src.matchAll(/tidyAct\('([a-z/-]+)'/g)].map(m=>m[1]).sort(),['tidy/auto','tidy/clean','tidy/emptied','tidy/measure']);
 assert.match(src,/emptied\.id = 'of-queue-tidy-emptied'/);
 assert.ok(actions.length>10);for(const a of actions)assert.ok(allowed.has(a),'unexpected action '+a);
 assert.match(src,/'rules\/delete', \{id:item\.id, confirm:true\}/,'rule-set removal only after its own confirm box');
 assert.match(src,/go\.disabled = true;\n      box\.addEventListener\('change', \(\) => \{ go\.disabled = !box\.checked; \}\);/,'leftover files move only after the tick box');
 assert.equal((src.match(/'tidy\/clean'/g)||[]).length,1);assert.match(src,/tidyAct\('tidy\/clean', \{confirm:true\}\)/);
 for(const bad of ['notes/recover','notes/resume','resume.route','resume?.route','resume.body','structure-start','notes/apply','md(\'apply','trash','unlink','rmdir'])assert.ok(!src.includes(bad),'ux_flow must not call '+bad);
 assert.ok(!/fetch\(/.test(src),'all requests go through the workspace door with its token');
 assert.match(read('note_operations.js'),/row\.dataset\.previewId=record\.preview_id\|\|'';/);assert.match(read('note_operations.js'),/omniforge:recovery-rendered/);
 // The restore buttons keep their own confirm checkbox; ux_flow only adds a read-only view next to them.
 assert.match(read('note_operations.js'),/ack\.input\.addEventListener\('change',\(\)=>\{for\(const el of \[\.\.\.row\.querySelectorAll\('button'\)\]\.filter\(b=>b\.dataset\.can==='true'\)\)/,'the confirm checkbox gates only the restore buttons, not the read-only view');
 assert.match(read('note_operations.js'),/control\.disabled=true;control\.dataset\.unavailable='true'/);
 const html=read('workspace.html');assert.ok(html.includes('<script src="/ux_flow.js" defer></script>')&&html.includes('href="/ux_flow.css"'));
 const css=read('ux_flow.css');assert.ok(!/#[0-9a-f]{3,8}\b|rgb\(|hsl\(/i.test(css),'no new colour values, tokens only');
});
console.log(JSON.stringify({ux_flow:checks.length}));
