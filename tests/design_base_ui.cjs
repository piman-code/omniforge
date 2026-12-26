// design_base.css: the last-loaded sheet that sets the shared type scale, button kinds and press feedback.
// Wiring and style rules are checked as text; real layout is checked by hand in the preview.
const fs=require('fs'),path=require('path'),assert=require('assert');
const base=path.resolve(process.argv[2]||path.join(__dirname,'..','src','omniforge','web_static'));
const css=fs.readFileSync(path.join(base,'design_base.css'),'utf8');
const html=fs.readFileSync(path.join(base,'workspace.html'),'utf8');
const web=fs.readFileSync(path.join(base,'..','web.py'),'utf8');
const checks=[];
const body=css.replace(/\/\*[\s\S]*?\*\//g,'');

assert.ok(!/#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(|light-dark\(/.test(body),'no new colour values: tokens and color-mix only');
checks.push('colours come from the existing --of-* tokens');

const weights=[...new Set([...body.matchAll(/font-weight:\s*([^;}!]+)/g)].map(m=>m[1].trim()))].sort();
assert.ok(weights.length>0&&weights.every(w=>['400','600','700'].includes(w)),'weights are 400/600/700 only: '+weights);
checks.push('three font weights');

const sizes=[...new Set([...body.matchAll(/font-size:\s*([^;}!]+)/g)].map(m=>m[1].trim()))];
assert.ok(sizes.every(s=>/^var\(--of-fs-(xs|sm|md|base|h3|title)\)$/.test(s)),'sizes use the scale tokens: '+sizes);
assert.match(body,/--of-fs-title:22px/);
checks.push('type scale 12/14/16/22 through tokens');

assert.match(body,/@media \(prefers-reduced-motion:reduce\)/,'motion can be turned off');
assert.ok(!/word-break:(?!keep-all)/.test(body),'Korean keeps breaking by word');
assert.ok(!/display:none|visibility:hidden|\[hidden\]/.test(body.replace(/:not\(\[hidden\]\)/g,'').replace('#of-draft summary::-webkit-details-marker{display:none}','')),'this sheet hides nothing; it may only read whether a step body is open');
assert.match(body,/\.of-tabs>\.of-tab-flow\{[^}]*padding:3px[^}]*background:var\(--of-tint\)/,'the three tabs sit in one pill');
assert.match(body,/\.of-tab-flow>button\[role=tab\]\[aria-selected=true\]\{[^}]*background:var\(--of-panel\)/,'the chosen tab is the raised one');
assert.match(body,/\.of-now-dots>button\{width:28px;height:20px;color:transparent;/,'step bars keep a 28x20 click area and do not draw the ✓ letter over the bar');
assert.match(body,/\.of-step-card:not\(\[data-state=now\]\):not\(:has\(>\.of-step-body:not\(\[hidden\]\)\)\):not\(:has\(>\.of-step-peek:not\(\[hidden\]\)\)\)\{border-color:transparent;background:transparent/,'a closed step is a plain line; an opened one keeps its box');
assert.match(body,/\[data-state=now\]>\.of-vault-dock\{margin:10px -18px -16px\}/,'the docked save row still reaches the edge of the wider card');
assert.match(body,/@media\(max-width:1050px\)\{[^}]*button\[role=tab\]\{padding:0 6px\}/,'narrow windows keep tight tab padding');
const selectors=body.replace(/@media[^{]*\{/g,'').replace(/@keyframes[^{]*\{[\s\S]*?\}\s*\}/g,'').split('}').map(r=>r.split('{')[0].trim()).filter(Boolean).flatMap(sel=>sel.split(/,(?![^(]*\))/).map(x=>x.trim()));
assert.ok(selectors.length>20&&selectors.every(x=>x.startsWith('#of-draft')),'every selector stays inside #of-draft: '+selectors.filter(x=>!x.startsWith('#of-draft')));
assert.ok(!/button:active[^{]*\{transform:scale/.test(body)||/button:active[^{]*:not\(\.of-more-row>button\)\{transform:scale/.test(body),'the press scale skips 더보기 rows, whose ::after click area would shrink with it');
assert.ok([...body.matchAll(/([^{}]*):hover:not\(:disabled\)([^{},]*)[,{]/g)].filter(m=>/input|select|textarea/.test(m[1])).every(m=>m[2].includes(':not(:focus-visible)')),'a hovered field keeps its focus edge');
assert.match(body,/\.of-vault-folder:not\(\[data-drop-over=true\]\)\{/,'the drop target keeps its own background');
assert.match(body,/:not\(\[aria-pressed=true\]\):not\(\[aria-expanded=true\]\):not\(\.of-fix-action\)\{border-color/,'pressed, open and fix buttons keep their own edge on hover');
assert.match(body,/::placeholder\{color:var\(--of-sub\)\}/,'placeholder text uses the audited secondary colour');
checks.push('reduced motion, keep-all, nothing hidden, scoped to #of-draft');

assert.ok(html.includes('<script src="/engine_updates.js" defer></script><link rel="stylesheet" href="/design_base.css"><script src="/design_parts.js" defer></script><script src="/list_expand.js" defer></script><script src="/vault_sync.js" defer></script><link rel="stylesheet" href="/scroll_jump.css">'),'loaded after every feature sheet; only the scroll buttons\' own sheet follows');
assert.equal(html.split('/design_base.css').length,2,'linked once');
assert.ok(web.includes('"/engine_updates.css", "/design_base.css", "/design_parts.js"):'),'static allow-list');
checks.push('workspace.html loads it after the feature sheets; web.py serves it');

assert.match(body,/@media\(min-width:1100px\)\{\s*#of-draft #of-vault-steps\{display:grid;grid-template-columns:minmax\(360px,420px\) minmax\(0,1fr\)/,'① is two columns only on a wide window');
assert.match(body,/#of-vault-steps>#of-vault-step-3\{grid-column:2;grid-row:1\/span 6;/,'the preview step is the right column; DOM order is untouched');
assert.ok(!/#of-vault-step-3\{[^}]*(position:sticky|overflow-y|max-height)/.test(body),'the preview card is not its own scroller: the save dock, the expanded list and the jump arrows all rely on the panel scroll');
assert.ok(!/\border:/.test(body),'no visual reordering by order:, so reading order stays 1 to 5');
assert.match(body,/\.of-step-sum::after,[^{]*summary::before\{content:"";/,'drawn chevrons replace the letter arrows');
assert.match(body,/details\[open\]>summary::before\{transform:rotate\(45deg\)\}/,'the chevron turns when open');
assert.match(body,/@media \(prefers-reduced-motion:reduce\)\{#of-draft \.of-step-body,#of-draft \[role=tabpanel\],#of-draft \.of-empty-guide\{animation:none\}/,'the new motion is off under reduced motion');
assert.match(body,/\.of-step-state,#of-draft \.of-step-confirm,[^{]*\{border-left:0\}/,'no coloured left bands');
assert.ok(!/border-left:[2-9]px/.test(body),'and none are added back');
assert.match(body,/:not\(\[data-tone=run\]\):not\(\[data-tone=warn\]\):not\(\[data-tone=good\]\) \.of-now-line>\.of-now-chip\{padding:0;background:transparent/,'the chip is a pill only for running, warning and done');
assert.match(body,/>\.of-step-head:has\(>\.of-step-fix:not\(\[hidden\]\):not\(:disabled\)\)\{cursor:pointer/,'a closed step row looks clickable only when its button can be pressed');
assert.match(body,/#of-draft \.of-caret,#of-draft \.of-convert-advanced-mark::before\{content:"";/,'carets are drawn, not letters');
assert.match(body,/\[role=tab\]\[aria-selected=true\]>\.of-tab-no\{background:var\(--of-btn\)/,'the selected tab has the filled number badge');
assert.match(body,/\.of-vault-done>\.of-vault-done-close\{position:absolute;top:6px;right:6px;/,'the close button of the last-save box sits in its corner');
assert.match(body,/\.of-step-state\.of-carried\{flex-direction:row;flex-wrap:wrap/,'the carried-settings box is one row that wraps');
assert.match(body,/\.of-note-candidates>p:not\(\.of-note-held\)\{color:var\(--of-sub\)\}/,'held warnings keep their warning colour');
assert.match(body,/#of-draft \.of-note-job-summary,#of-draft \.of-note-job-details \.of-note-job-summary\{margin-top:12px;padding:12px 14px;/,'the job summary box gets its padding inside and outside the details');
assert.match(body,/#of-vault-step-3\{min-height:420px;align-self:stretch;display:flex;flex-direction:column\}/,'the preview card ends where the left column ends');
assert.match(body,/#of-draft \[role=tabpanel\]\{word-break:keep-all\}/,'panel text breaks by word');
assert.match(body,/#of-vault-steps \.of-step-head>strong\{flex:none;white-space:nowrap\}/,'a step title is never split');
assert.match(body,/#of-vault-steps \.of-step-head button\{flex:none;white-space:nowrap\}/,'head buttons keep one line');
console.log(JSON.stringify({passed:true,checks,scope:'style rules and wiring as text; layout checked in the preview, not here'}));
