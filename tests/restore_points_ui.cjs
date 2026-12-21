const fs=require('node:fs'),assert=require('node:assert/strict');
// Restore-point list ("되돌리기 기록"): every original apply with a backup, from MD, privacy and structure.
const src=fs.readFileSync(__dirname+'/note_mask_ui.cjs','utf8');
const make=new Function('require','__dirname',src.slice(0,src.indexOf('(async()=>'))+';return env;')(require,__dirname);
const records=[
 {preview_id:'s1',state:'completed',kind:'structure',created_at:'2026-10-20T11:42:00+00:00',source_root:'/synthetic/수업',backup_root:'/backups/s1/original',documents:6,link_count:16,create_backup:true,can_rollback:true,can_finish:false},
 {preview_id:'m1',state:'recovery_needed',kind:'md',created_at:'2026-10-20T09:10:00+00:00',source_root:'/synthetic/수업',backup_root:'/backups/m1/original',documents:3,create_backup:true,can_rollback:true,can_finish:true},
 {preview_id:'k1',state:'rolled_back',kind:'mask',created_at:'2026-10-19T08:00:00+00:00',source_root:'/synthetic/상담',backup_root:'/backups/k1/original',documents:12,create_backup:true,can_rollback:false,can_finish:false},
 {preview_id:'n1',state:'completed',kind:'structure',created_at:'2026-10-18T08:00:00+00:00',source_root:'/synthetic/메모',backup_root:null,documents:2,create_backup:false,can_rollback:false,can_finish:false}];
(async()=>{
 const checks=[],e=make(),g=e.get,panel=g('of-mask-recovery');e.setRecords(records);
 await g('of-mask-recovery-refresh').click();
 const rows=panel.querySelectorAll('article'),text=rows.map(r=>r.text());
 assert.equal(rows.length,4);assert.match(text[0],/2026.*노트끼리 잇기 · 적용 완료/);assert.match(text[1],/MD 정리/);assert.match(text[2],/개인정보 가리기 · 되돌리기 완료/);
 assert.match(text[0],/대상 폴더: \/synthetic\/수업/);assert.match(text[0],/바뀐 노트 6개 · 링크 16개/);assert.match(text[0],/백업 위치: \/backups\/s1\/original/);
 assert.match(g('of-mask-recovery-state').textContent,/되돌리기 지점 4개 · 최근 순/);assert.match(g('of-mask-recovery-state').textContent,/백업은 지우지 않아요/);
 checks.push('each restore point shows date, tab, folder, changed notes and backup location');
 const buttons=rows.map(r=>r.querySelectorAll('button').map(b=>b.textContent));
 assert.deepEqual(buttons,[['이 시점으로 되돌리기'],['이 시점으로 되돌리기','중단된 적용 마무리'],[],[]]);
 assert.ok(!panel.querySelectorAll('button').some(b=>/삭제|지우기/.test(b.textContent)));
 assert.match(text[2],/이미 되돌린 기록이에요/);assert.match(text[3],/백업 없음 · 되돌릴 수 없음/);assert.match(text[3],/백업이 없어 되돌릴 수 없어요/);
 checks.push('only server-allowed actions appear; no delete action exists; no-backup and rolled-back rows explain why');
 const rollback=rows[0].querySelectorAll('button')[0];assert.equal(rollback.disabled,true);const count=e.calls.length;await rollback.click();assert.equal(e.calls.length,count);
 g('of-recovery-s1').checked=true;g('of-recovery-s1').change();assert.equal(rollback.disabled,false);
 checks.push('rollback stays disabled until its own confirmation is checked');
 const local=e.context.localState;local.state.plan={preview_id:'old',candidates:[]};e.setTab('links');
 await rollback.click();assert.deepEqual(JSON.parse(JSON.stringify(e.calls.at(-1))),{action:'notes/recover',payload:{preview_id:'s1',recovery_action:'rollback',confirm:true}});
 assert.match(rows[0].text(),/되돌리기 완료/);assert.match(g('of-mask-recovery-state').textContent,/이 시점으로 되돌렸어요/);assert.equal(local.state.plan,null);assert.match(g('of-link-plan-state').textContent,/후보를 다시 찾아/);
 checks.push('rollback calls the existing recovery API with confirm and resets the structure candidates');
 const empty=make();empty.setRecords([]);await empty.get('of-mask-recovery-refresh').click();assert.match(empty.get('of-mask-recovery-state').textContent,/아직 되돌리기 지점이 없어요/);
 checks.push('an empty list explains that applying to the original creates a restore point');
 console.log(JSON.stringify({passed:checks.length,checks,scope:'actual note_operations.js restore-point list with synthetic DOM/API'}));
})().catch(e=>{console.error(String(e.stack||e).slice(0,2000));process.exit(1)});
