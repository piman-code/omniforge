/* WCAG text contrast of everything a person can see on the current page (headless Chromium only).
 * Each visible text node: its colour and the real background under it, composed through every ancestor's
 * background and opacity. Thresholds: 4.5:1 body text, 3:1 large text (24px, or 18.66px bold) and text that is
 * meant to look dimmed or disabled (inside an opacity<1 ancestor or a disabled control). Also 3:1 for checkbox
 * and radio boundaries and step-number circles, which carry meaning without text (disabled controls are exempt,
 * as in WCAG 1.4.11; their labels are still measured as text).
 * Used by the render_*.cjs fixtures when OMNIFORGE_CONTRAST=1 and by tests/contrast_ui.cjs. */
function pageAudit(){
 const parse=s=>{
  s=String(s||'').trim();let m=s.match(/^rgba?\(([^)]+)\)$/);
  if(m){const p=m[1].split(/[\s,/]+/).filter(Boolean).map(Number);return [p[0]/255,p[1]/255,p[2]/255,p.length>3?p[3]:1];}
  m=s.match(/^color\(srgb ([^)]+)\)$/);
  if(m){const p=m[1].split(/[\s/]+/).filter(Boolean).map(Number);return [p[0],p[1],p[2],p.length>3?p[3]:1];}
  return null;};
 const over=(top,bottom)=>{const a=top[3],b=bottom[3]*(1-a),o=a+b;if(!o)return [0,0,0,0];return [0,1,2].map(i=>(top[i]*a+bottom[i]*b)/o).concat(o);};
 const fade=(c,o)=>[c[0],c[1],c[2],c[3]*o];
 const lum=c=>{const f=v=>v<=0.03928?v/12.92:((v+0.055)/1.055)**2.4;return 0.2126*f(c[0])+0.7152*f(c[1])+0.0722*f(c[2]);};
 const ratio=(a,b)=>{const x=lum(a),y=lum(b);return (Math.max(x,y)+0.05)/(Math.min(x,y)+0.05);};
 const hex=c=>'#'+c.slice(0,3).map(v=>Math.round(v*255).toString(16).padStart(2,'0')).join('');
 const chain=el=>{const list=[];for(let e=el;e&&e.nodeType===1;e=e.parentElement)list.unshift(e);return list;};
 // Paint the ancestor stack root->el (each opacity group composed onto what is below it), then an optional top layer.
 const paint=(els,top)=>{
  const inner=i=>{
   if(i===els.length)return top||[0,0,0,0];
   const cs=getComputedStyle(els[i]);let c=over(inner(i+1),parse(cs.backgroundColor)||[0,0,0,0]);
   const o=Number(cs.opacity);return o<1?fade(c,o):c;};
  return over(inner(0),[1,1,1,1]);};
 const describe=el=>{const id=el.closest('[id]');return (id?'#'+id.id+' ':'')+el.tagName.toLowerCase()+(el.className&&typeof el.className==='string'?'.'+el.className.trim().split(/\s+/).join('.'):'');};
 const shown=el=>el.checkVisibility({opacityProperty:false,visibilityProperty:true})&&!el.closest('details:not([open])>:not(summary)');
 const onTop=(el,rect)=>{const x=rect.left+Math.min(rect.width/2,8),y=rect.top+rect.height/2;if(x<0||y<0||x>=innerWidth||y>=innerHeight)return false;const hit=document.elementFromPoint(x,y);return !!hit&&(hit===el||el.contains(hit)||hit.contains(el));};
 const dimmed=el=>chain(el).some(e=>Number(getComputedStyle(e).opacity)<1)||!!el.closest(':disabled,[aria-disabled=true]');
 const results=[],seen=new Set();
 const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
 for(let n=walker.nextNode();n;n=walker.nextNode()){
  const text=n.textContent.replace(/\s+/g,' ').trim();if(!text)continue;
  const el=n.parentElement;if(!el||seen.has(el)||!shown(el))continue;
  const range=document.createRange();range.selectNodeContents(n);const rect=[...range.getClientRects()].find(r=>r.width>1&&r.height>1);if(!rect||!onTop(el,rect))continue;
  seen.add(el);
  const cs=getComputedStyle(el),fg=parse(cs.color);if(!fg||fg[3]===0)continue;
  const els=chain(el),bg=paint(els),ink=paint(els,fg);
  const size=parseFloat(cs.fontSize),bold=Number(cs.fontWeight)>=700,large=size>=24||size>=18.66&&bold,dim=dimmed(el);
  const need=large||dim?3:4.5,r=ratio(ink,bg);
  results.push({kind:'text',where:describe(el),text:text.slice(0,40),ratio:Math.round(r*100)/100,need,fg:hex(ink),bg:hex(bg),size,dim,ok:r>=need-0.005});
 }
 // Non-text: unchecked checkbox/radio border and step-number circles against the surface around them.
 for(const el of document.querySelectorAll('input[type=checkbox],input[type=radio],.of-step-num')){
  if(el.disabled||!shown(el)||!onTop(el,el.getBoundingClientRect()))continue;
  const cs=getComputedStyle(el),line=parse(cs.borderTopColor);if(!line||!parseFloat(cs.borderTopWidth))continue;
  const els=chain(el),outside=paint(els.slice(0,-1)),edge=paint(els.slice(0,-1),over(line,parse(cs.backgroundColor)||[0,0,0,0])),inside=paint(els);
  const r=Math.max(ratio(edge,outside),ratio(inside,outside));const dim=dimmed(el);
  results.push({kind:'boundary',where:describe(el),text:el.textContent.trim().slice(0,10),ratio:Math.round(r*100)/100,need:3,fg:hex(edge),bg:hex(outside),dim,ok:r>=2.995});
 }
 return {checked:results.length,fails:results.filter(x=>!x.ok),lowest:results.slice().sort((a,b)=>a.ratio-b.ratio).slice(0,5)};
}
const audit=page=>page.evaluate(pageAudit);
module.exports={audit,pageAudit};
