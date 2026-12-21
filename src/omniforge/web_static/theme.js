/* Appearance only: no document paths, contents or authentication values saved. */
(() => {
  'use strict';
  const modes=['system','light','dark'],accents=['blue','teal','purple','rose','amber'];
  const stored=(key,fallback,allowed)=>{try{const v=localStorage.getItem(key);return allowed.includes(v)?v:fallback;}catch(_){return fallback;}};
  let mode=stored('omniforge-theme','system',modes),accent=stored('omniforge-accent','blue',accents),epoch=0;
  const media=matchMedia('(prefers-color-scheme: dark)');
  const notify=(text,title=text)=>{const el=document.getElementById('of-theme-save-status');if(el){el.textContent=text;el.title=title;}};
  function apply(){
    const actual=mode==='system'?(media.matches?'dark':'light'):mode;
    document.documentElement.dataset.theme=actual;document.documentElement.dataset.themeMode=mode;document.documentElement.dataset.accent=accent;
    for(const b of document.querySelectorAll('[data-theme-mode]'))b.setAttribute('aria-pressed',String(b.dataset.themeMode===mode));
    for(const s of document.querySelectorAll('[data-appearance-theme]'))s.value=mode;
  }
  apply();media.addEventListener('change',apply);
  let saveChain=Promise.resolve(),tokenPromise;
  const sessionToken=()=>tokenPromise||(tokenPromise=fetch('/api/session',{credentials:'same-origin'}).then(async r=>{if(!r.ok)throw Error('SESSION_UNAVAILABLE');return (await r.json()).token;}));
  function selectMode(next){
    if(!modes.includes(next))return;mode=next;const own=++epoch;apply();notify('저장 중…','화면 설정 저장 중…');
    try{localStorage.setItem('omniforge-theme',mode);}catch(_){}
    saveChain=saveChain.catch(()=>{}).then(async()=>{
      const token=await sessionToken();const r=await fetch('/api/ui/appearance',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Omniforge-Token':token},body:JSON.stringify({mode:next})});
      if(!r.ok)throw Error('APPEARANCE_SAVE_FAILED');const v=await r.json();if(v.mode!==next)throw Error('APPEARANCE_SAVE_FAILED');if(own===epoch)notify('저장됨','화면 설정 저장됨');
    }).catch(()=>{if(own===epoch)notify('저장 실패','화면 설정 저장 실패 · 현재 창에만 적용');});
  }
  for(const b of document.querySelectorAll('[data-theme-mode]'))b.addEventListener('click',()=>selectMode(b.dataset.themeMode));
  for(const [index,host] of [...document.querySelectorAll('.appearance-controls')].entries()){
    const d=document.createElement('details'),summary=document.createElement('summary');summary.textContent='화면 설정';d.append(summary);const panel=document.createElement('div');panel.className='appearance-panel';
    for(const [name,title,values,labels] of [['theme','화면 밝기',modes,['시스템','낮','밤']],['accent','강조색',accents,['파랑','청록','보라','장미','호박']]]){
      const label=document.createElement('label');label.textContent=title;const select=document.createElement('select');select.id=`appearance-${name}-${index}`;select.setAttribute('aria-label',title);
      if(name==='theme')select.dataset.appearanceTheme='true';values.forEach((value,i)=>{const o=document.createElement('option');o.value=value;o.textContent=labels[i];select.append(o);});select.value=name==='theme'?mode:accent;
      select.addEventListener('change',()=>{if(name==='theme')selectMode(select.value);else{accent=select.value;try{localStorage.setItem('omniforge-accent',accent);}catch(_){}apply();}});label.append(select);panel.append(label);
    }d.append(panel);host.append(d);
  }
  const initial=epoch;
  fetch('/api/ui/appearance',{credentials:'same-origin'}).then(async r=>{if(!r.ok)throw Error('APPEARANCE_READ_FAILED');const v=await r.json();if(!modes.includes(v.mode))throw Error('APPEARANCE_READ_FAILED');if(initial===epoch){mode=v.mode;apply();notify('');}}).catch(()=>notify('읽기 실패','화면 설정을 읽지 못했습니다. 현재 창의 모드를 사용합니다.'));
})();
