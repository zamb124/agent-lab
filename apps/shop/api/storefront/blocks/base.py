"""Базовое состояние и тема: snapshot, форматирование, часы работы, css-токены.

Блок собирается реестром STOREFRONT_BLOCKS; css/js вставляются
в shell как есть — без экранирования скобок.
"""

CSS: str = """*{box-sizing:border-box;margin:0;padding:0;-webkit-tap-highlight-color:transparent}
.store-action{width:var(--toolbar-action-height);height:var(--toolbar-action-height);flex:none;
  display:grid;place-items:center;border:0;border-radius:var(--radius-full);cursor:pointer}
.store-action svg{width:var(--icon-size-sm);height:var(--icon-size-sm);fill:currentColor}
.store-badge{display:inline-flex;align-items:center;justify-content:center;gap:var(--space-1);
  min-height:var(--badge-min-height);max-width:100%;margin-inline-start:var(--space-1);
  padding:1px var(--space-2);border-radius:var(--radius-full);font-size:var(--text-xs);
  font-weight:var(--font-semibold);line-height:1.25;vertical-align:middle;overflow-wrap:anywhere}
.store-badge svg{width:12px;height:12px;fill:currentColor;flex:none}
.pbadge{background:var(--accent);color:var(--on-accent)}
.ptag{background:color-mix(in srgb,var(--accent) 13%,transparent);color:var(--afg)}
::selection{background:color-mix(in srgb,var(--accent) 32%,transparent)}
:focus-visible{outline:2px solid var(--afg);outline-offset:2px}
img{background:var(--card2);transition:opacity .35s ease}
img:not(.ld){opacity:0}
body.lock{overflow:hidden}
body{font-family:var(--font-sans);background:var(--bg);color:var(--text);min-height:100vh;overscroll-behavior:none;touch-action:pan-x pan-y;overflow-x:hidden;overflow-x:clip;text-rendering:optimizeLegibility;-webkit-font-smoothing:antialiased}
.wrap{max-width:720px;margin:0 auto;padding:0 16px calc(150px + env(safe-area-inset-bottom))}"""

JS: str = """const S=JSON.parse(document.getElementById('snapshot').textContent);
const PRESET=(S.theme&&S.theme.preset)||'menu';
const EMBED=new URLSearchParams(location.search).has('embed');
const TABLE_ID=new URLSearchParams(location.search).get('table')||'';
const TABLES=Array.isArray(S.tables)?S.tables:[];
const fmt=v=>(v/100).toLocaleString('ru-RU')+' ₽';
const IMG=(u,v)=>u?`/shop/api/v1/files/download/${u}${v?`?v=${v}`:''}`:'';
const DAYS=['Пн','Вт','Ср','Чт','Пт','Сб','Вс'];
function hoursBadge(){
  const wh=S.working_hours||{};
  if(!Object.keys(wh).length)return null;
  const tz=S.timezone||'Europe/Moscow';
  let now;
  try{now=new Date(new Date().toLocaleString('en-US',{timeZone:tz}));}catch(e){now=new Date();}
  const day=(now.getDay()+6)%7;
  const mins=now.getHours()*60+now.getMinutes();
  const hm=v=>{const p=v.split(':');return (+p[0])*60+(+p[1]||0);};
  const range=v=>{if(typeof v!=='string')return null;const p=v.split('-');
    if(p.length<2)return null;const r={o:p[0],c:p[1],om:hm(p[0]),cm:hm(p[1])};
    return r.om===r.cm?null:r;};
  const span=r=>r.o+'–'+r.c;
  const prev=range(wh[String((day+6)%7)]);
  if(prev&&prev.om>prev.cm&&mins<prev.cm)return{t:'Открыто '+span(prev),open:true};
  const today=range(wh[String(day)]);
  if(today){
    if(today.om<today.cm){
      if(mins>=today.om&&mins<today.cm)return{t:'Открыто '+span(today),open:true};
      if(mins<today.om)return{t:'Откроемся '+span(today),open:false};
    }else{
      if(mins>=today.om)return{t:'Открыто '+span(today),open:true};
      return{t:'Откроемся '+span(today),open:false};
    }
  }
  for(let d=1;d<=7;d++){
    const nd=(day+d)%7,tr=range(wh[String(nd)]);
    if(tr)return{t:'Откроемся '+DAYS[nd]+' '+span(tr),open:false};
  }
  return{t:'Временно не работает',open:false};
}
/* Запрет зума на мобиле — витрина должна вести себя как приложение.
   maximum-scale/user-scalable Safari игнорирует, поэтому глушим и
   жесты; пинч внутри <platform-map> — легальный зум карты, пропускаем. */
document.addEventListener('gesturestart',e=>e.preventDefault());
document.addEventListener('gesturechange',e=>e.preventDefault());
document.addEventListener('gestureend',e=>e.preventDefault());
document.addEventListener('touchmove',e=>{
  if(e.touches.length>1&&!e.target.closest('platform-map'))e.preventDefault();
},{passive:false});"""
