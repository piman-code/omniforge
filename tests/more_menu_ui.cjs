/* 더보기 menu (ui_product.js): the grouping table and the arrow-key rule, run as real code; wiring and style rules
 * read from the source. Geometry, motion and real clicks are browser checks, not claimed here. */
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const base=path.resolve(process.argv[2]||path.join(__dirname,'../src/omniforge/web_static'));
const read=name=>fs.readFileSync(path.join(base,name),'utf8');
const ui=read('ui_product.js'),css=read('ui_product.css'),checks=[];
const start=ui.indexOf('  // ---- more-menu layout (pure) ----'),end=ui.indexOf('  // ---- more-menu arrange ----');
assert.ok(start>0&&end>start,'the pure layout block is marked');
const ctx={Object,Math,String,Array};vm.createContext(ctx);
vm.runInContext(ui.slice(start,end)+'\nthis.MORE_GROUPS=MORE_GROUPS;this.MORE_ITEMS=MORE_ITEMS;this.moreLayout=moreLayout;this.moreNavIndex=moreNavIndex;',ctx);

// Every item the other scripts put into the menu has a place; names here are ids set in those scripts.
const known=['of-job-save','of-job-load','of-job-storage','of-new-work','of-history-open','of-more-recovery','of-screen-reset','of-workspace-top','of-workspace-bottom','of-notify-test','of-engine-guide','of-engine-updates-open','of-shortcut-help','of-guide-again'];
for(const id of known)assert.ok(ctx.MORE_ITEMS[id],'item has a group: '+id);
for(const [id,item] of Object.entries(ctx.MORE_ITEMS)){assert.ok(ctx.MORE_GROUPS.some(g=>g.key===item.group),'known group for '+id);assert.ok(typeof item.icon==='string'&&item.icon,'icon for '+id);}
assert.deepEqual(Array.from(ctx.MORE_GROUPS,g=>g.title),['지금 작업','기록·되돌리기','화면 설정','작업 끝 알림','문서 변환 도구','엔진·도움말','기타']);
checks.push('every menu item has a group and an icon; seven groups in the approved order');

const layout=ctx.moreLayout([...known,'of-future-item']);
const of=key=>Array.from(layout.find(g=>g.key===key).ids);
assert.deepEqual(of('work'),['of-job-save','of-job-load','of-job-storage','of-new-work']);
assert.deepEqual(of('history'),['of-history-open','of-more-recovery','of-screen-reset'],'reset comes last in its group');
assert.deepEqual(of('help'),['of-engine-updates-open','of-shortcut-help','of-guide-again']);
assert.deepEqual(of('tools'),['of-future-item'],'an unknown item stays under 기타 instead of vanishing');
assert.equal(layout.flatMap(g=>Array.from(g.ids)).length,known.length+1,'no item lost or doubled');
assert.deepEqual(Array.from(ctx.moreLayout(['of-screen-reset','of-history-open']).find(g=>g.key==='history').ids),['of-history-open','of-screen-reset'],'order comes from the table, not from arrival');
assert.equal(ctx.MORE_ITEMS['of-screen-reset'].danger,true);
checks.push('layout: fixed order whatever the load order, unknown items kept under 기타, reset marked as risky');

assert.equal(ctx.moreNavIndex('ArrowDown',0,5),1);assert.equal(ctx.moreNavIndex('ArrowDown',4,5),0,'wraps at the end');
assert.equal(ctx.moreNavIndex('ArrowUp',0,5),4,'wraps at the start');assert.equal(ctx.moreNavIndex('ArrowUp',-1,5),4);assert.equal(ctx.moreNavIndex('ArrowDown',-1,5),0);
assert.equal(ctx.moreNavIndex('Home',3,5),0);assert.equal(ctx.moreNavIndex('End',1,5),4);
assert.equal(ctx.moreNavIndex('Enter',2,5),-1,'other keys are left alone');assert.equal(ctx.moreNavIndex('ArrowDown',0,0),-1);
checks.push('arrow keys: up/down wrap, Home/End jump, other keys untouched');

// Wiring that other scripts and tests rely on stays as it was.
for(const text of ["toggle.id = 'of-more'","menu.id = 'of-more-menu'","tools.id = 'of-more-tools'","button.dataset.closesMenu === 'true'","menu.hidden = !open","window.OmniForgeMoreMenu = {menu, tools, show"])assert.ok(ui.includes(text),'kept: '+text);
assert.ok(ui.includes('new MutationObserver')&&ui.includes('observer.disconnect()'),'late items are arranged too, without looping on its own changes');
assert.ok(/event\.key === 'Escape' && !menu\.hidden[^\n]*toggle\.focus\(\)/.test(ui),'Esc closes and returns focus to the 더보기 button');
assert.ok(!/innerHTML\s*=[^;]*style=/.test(ui),'no inline style attribute (the page CSP allows only served styles)');
checks.push('wiring kept: ids, close rule, hidden attribute, Esc focus return; late items observed');

const block=css.slice(css.indexOf('/* 더보기 menu (2026-12-25)'),css.indexOf('/* MD and privacy tabs: three step cards'));
assert.ok(block.length>500,'the menu style block is marked');
assert.doesNotMatch(block,/#[0-9a-f]{3,8}\b|rgba?\(|hsla?\(|light-dark\(/i,'colours only from --of-* tokens');
assert.match(block,/prefers-reduced-motion:reduce/);assert.match(block,/word-break:keep-all/);
assert.match(block,/:has\(#of-job-name:disabled\)/,'the vault tab folds the unusable job tools into one note');
checks.push('style: tokens only, reduced motion respected, Korean word wrapping, vault-tab note');
console.log(JSON.stringify({passed:true,scope:'more-menu table and key rule as real code; wiring and style from source; no geometry or click claim',checks}));
