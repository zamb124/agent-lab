"""Market shell — публичная страница агрегатора по всем витринам.

Отдаётся анонимно на ``/shop/api/v1/public/market``: снапшот опубликованных
магазинов встроен в HTML, поиск товаров идёт в ``/aggregate/search`` без
перезагрузки. Та же SSR-lite модель, что и у storefront/shell.py.
"""

from __future__ import annotations

import json
from html import escape

from core.types import JsonObject

_PAGE = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{title}</title>
<meta name="description" content="{description}">
{seo_head}
<link rel="stylesheet" href="/static/core/assets/css/tokens.css">
<style>
:root{{--accent:{accent};--bg:var(--bg-primary);--card:var(--bg-surface);--card2:var(--bg-elevated);--text:var(--text-primary);--muted:var(--text-secondary);--line:var(--glass-border-subtle);--radius:var(--radius-lg)}}
*{{box-sizing:border-box;margin:0;padding:0;-webkit-tap-highlight-color:transparent}}
body{{font-family:var(--font-sans);background:var(--bg);color:var(--text);min-height:100vh}}
.serif{{font-family:ui-serif,Georgia,'Times New Roman',serif}}
.wrap{{max-width:960px;margin:0 auto;padding:0 16px 120px}}
.hero{{position:relative;margin:0 -16px;padding:96px 24px 72px;text-align:center;background:radial-gradient(120% 140% at 50% 0%,color-mix(in srgb,var(--accent) 26%,transparent) 0%,var(--bg) 68%);overflow:hidden}}
.hero h1{{font-size:clamp(30px,6vw,46px);font-weight:700;letter-spacing:-.02em}}
.hero .sub{{margin-top:12px;color:var(--muted);font-size:15.5px;max-width:520px;margin-left:auto;margin-right:auto;line-height:1.55}}
.search{{position:sticky;top:10px;z-index:5;max-width:560px;margin:26px auto 0;display:flex;align-items:center;gap:10px;background:var(--card);border:1px solid var(--control-border);border-radius:var(--radius-full);padding:8px 8px 8px 20px;box-shadow:var(--glass-shadow-medium)}}
.search svg{{flex-shrink:0;opacity:.55}}
.search input{{flex:1;min-width:0;font:inherit;font-size:16px;background:transparent;border:0;color:var(--text);outline:none}}
:focus-visible{{outline:2px solid var(--border-focus);outline-offset:2px}}
.search:focus-within,.addrbar:focus-within{{box-shadow:var(--focus-ring)}}
.search input::placeholder{{color:var(--muted)}}
.search .go{{font:inherit;font-size:14.5px;font-weight:650;padding:10px 20px;border-radius:var(--radius-full);min-height:var(--control-height-compact);border:0;background:var(--platform-btn-primary-bg);color:var(--platform-btn-primary-text);cursor:pointer}}
.sec{{margin-top:40px}}
.sec h2{{font-size:21px;letter-spacing:-.01em;margin-bottom:14px}}
.filters{{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px}}
.chip{{font:inherit;font-size:13.5px;font-weight:600;padding:8px 16px;border-radius:var(--radius-full);border:1px solid var(--line);background:var(--card);color:var(--muted);cursor:pointer;transition:all .15s ease}}
.chip:hover{{border-color:color-mix(in srgb,var(--accent) 50%,var(--line));color:var(--text)}}
.chip.on{{background:var(--accent);border-color:var(--accent);color:#fff}}
.shops{{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,220px),1fr));gap:14px}}
.shop{{display:block;background:var(--card);border:1px solid var(--line);border-radius:var(--radius);overflow:hidden;text-decoration:none;color:var(--text);transition:transform .15s ease,border-color .15s ease}}
.shop:hover{{transform:translateY(-2px);border-color:color-mix(in srgb,var(--accent) 55%,var(--line))}}
.shop .cover{{height:110px;background:linear-gradient(150deg,color-mix(in srgb,var(--accent) 30%,var(--card2)),var(--card2));position:relative}}
.shop .cover img{{width:100%;height:100%;object-fit:cover}}
.shop .b{{padding:12px 14px 14px;display:flex;gap:10px;align-items:flex-start}}
.shop .logo{{width:40px;height:40px;border-radius:var(--radius-md);object-fit:cover;background:var(--card2);flex-shrink:0}}
.shop h3{{font-size:15px;font-weight:650}}
.shop .meta{{font-size:12.5px;color:var(--muted);margin-top:3px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;line-height:1.45}}
.results{{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,200px),1fr));gap:14px}}
.pcard{{display:block;background:var(--card);border:1px solid var(--line);border-radius:var(--radius);overflow:hidden;text-decoration:none;color:var(--text);animation:fade .25s ease}}
@keyframes fade{{from{{opacity:0;transform:translateY(6px)}}to{{opacity:1}}}}
.pcard img{{width:100%;aspect-ratio:4/3;object-fit:cover;background:var(--card2)}}
.pcard .b{{padding:11px 13px 13px}}
.pcard h3{{font-size:14.5px;font-weight:600}}
.pcard .portion{{font-size:12px;font-weight:500;color:var(--muted);margin-left:6px;white-space:nowrap}}
.pcard .ptag{{display:inline-flex;align-items:center;gap:3px;margin-left:5px;padding:2px 8px;border-radius:var(--radius-full);background:color-mix(in srgb,var(--accent) 12%,transparent);color:var(--accent);font-size:10px;font-weight:700;vertical-align:middle;white-space:nowrap}}
.pcard .ptag svg{{width:11px;height:11px;fill:currentColor;flex-shrink:0}}
.pcard .price{{margin-top:6px;font-size:15px;font-weight:650;font-variant-numeric:tabular-nums}}
.pcard .from{{margin-top:6px;font-size:12px;color:var(--muted);display:inline-block;background:var(--card2);border-radius:var(--radius-full);padding:3px 10px;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.empty{{text-align:center;color:var(--muted);padding:56px 20px;font-size:15px}}
.addrwrap{{position:relative;max-width:560px;margin:12px auto 0}}
.addrbar{{display:flex;align-items:center;gap:8px;background:rgba(255,255,255,.06);border:1px solid var(--control-border);border-radius:var(--control-radius);padding:6px 6px 6px 18px}}
.addrbar input{{flex:1;min-width:0;font:inherit;font-size:14px;background:transparent;border:0;color:var(--text);outline:none}}
.addrbar input::placeholder{{color:var(--muted)}}
.addrbar button{{font:inherit;font-size:13px;font-weight:650;padding:8px 16px;border-radius:var(--control-radius-compact);min-height:var(--control-height-compact);border:0;background:var(--card);color:var(--text);cursor:pointer}}
.asug{{position:absolute;top:calc(100% + 6px);left:0;right:0;background:var(--card);border:1px solid var(--line);border-radius:var(--radius-lg);overflow:hidden;display:none;box-shadow:0 14px 44px rgba(0,0,0,.5);z-index:8;text-align:left}}
.asug.open{{display:block}}
.asugrow{{padding:11px 16px;font-size:14px;font-weight:550;cursor:pointer;border-bottom:1px solid var(--line);line-height:1.35}}
.asugrow:last-child{{border-bottom:0}}
.asugrow:hover{{background:color-mix(in srgb,var(--accent) 10%,transparent)}}
.asugrow small{{display:block;font-size:11.5px;color:var(--muted);font-weight:500}}
.cov{{display:inline-block;margin-top:6px;padding:3px 10px;border-radius:var(--radius-full);font-size:11px;font-weight:700}}
.cov.yes{{background:rgba(31,157,85,.15);color:#3ddc84}}
.cov.no{{background:rgba(210,69,69,.13);color:#ff8f8f}}
.foot{{margin-top:64px;text-align:center;color:var(--muted);font-size:12.5px;line-height:1.7}}
.foot b{{color:var(--text)}}
@media(max-width:520px){{.hero{{padding:64px 20px 48px}}.shops{{grid-template-columns:1fr 1fr}}.results{{grid-template-columns:1fr 1fr}}}}
</style>
</head>
<body>
<div class="wrap">
  <div class="hero">
    <h1 class="serif">{headline}</h1>
    <div class="sub">{subline}</div>
    <form class="search" onsubmit="return runSearch()">
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
      <input id="q" aria-label="{search_placeholder}" type="search" placeholder="{search_placeholder}" autocomplete="off" oninput="debounced()">
      <button class="go" type="submit">Найти</button>
    </form>
    <div class="addrwrap">
      <div class="addrbar">
        <input id="addr" aria-label="Адрес доставки" type="text" placeholder="Ваш адрес — покажем, кто доставит" autocomplete="off" oninput="onAddrIn()" onkeydown="if(event.key==='Enter'){{event.preventDefault();applyAddress();}}">
        <button type="button" onclick="applyAddress()">Показать</button>
      </div>
      <div class="asug" id="addrSug"></div>
    </div>
  </div>
  <div id="hits" class="sec" style="display:none"><h2 id="hitsTitle"></h2><div class="results" id="hitsGrid"></div>
    <button class="chip" id="moreBtn" style="display:none;margin:16px auto 0" onclick="loadMore()">Показать ещё</button></div>
  <div class="sec" id="shopsSec">
    <h2>{shops_title}</h2>
    <div class="filters" id="kindChips"></div>
    <div class="filters" id="cityChips"></div>
    <div class="shops" id="shops"></div>
  </div>
  <div class="foot">Сделано на <b>{brand}</b> — собери свою витрину и продавай без комиссий агрегаторов</div>
</div>
<script id="snapshot" type="application/json">{snapshot}</script>
<script>
const S=JSON.parse(document.getElementById('snapshot').textContent);
const fmt=v=>(v/100).toLocaleString('ru-RU')+' ₽';
const IMG=(u,v)=>u?`/shop/api/v1/files/download/${{u}}${{v?`?v=${{v}}`:''}}`:'';
const LINK=s=>`/shop/api/v1/public/s/${{s}}`;
function esc(s){{return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}}
const KIND={{restaurant:'Ресторан',cafe:'Кафе',bakery:'Пекарня',shop:'Магазин',other:'Заведение'}};
const COVB={{yes:['yes','Доставит к вам'],no:['no','Не доставляет по адресу']}};
function shopCard(s){{const cov=COVB[s.delivery_coverage];
  return `<a class="shop" href="${{LINK(s.slug)}}">
  <span class="cover">${{s.cover_file_id?`<img src="${{IMG(s.cover_file_id,'md')}}" loading="lazy" alt="">`:''}}</span>
  <span class="b">${{s.logo_file_id?`<img class="logo" src="${{IMG(s.logo_file_id,'sm!sq')}}" alt="">`:''}}<span>
    <h3>${{esc(s.name)}}</h3>
    <span class="meta">${{esc([KIND[s.kind]||KIND.other,s.city].filter(Boolean).join(' · '))}}${{s.description?`<br>${{esc(s.description)}}`:''}}</span>
    ${{cov?`<span class="cov ${{cov[0]}}">${{cov[1]}}</span>`:''}}
  </span></span></a>`;}}
let fKind='',fCity='';
function renderShops(){{
  const list=S.shops.filter(s=>(!fKind||s.kind===fKind)&&(!fCity||s.city===fCity));
  document.getElementById('shops').innerHTML=list.length?list.map(shopCard).join(''):`<div class="empty">Под фильтр ничего не подходит</div>`;
}}
function chips(elId,values,cur,set){{
  const el=document.getElementById(elId);
  if(values.length<2){{el.style.display='none';return;}}
  el.innerHTML=values.map(v=>`<button class="chip${{v.k===cur?' on':''}}" data-v="${{esc(v.k)}}">${{esc(v.t)}}</button>`).join('');
  el.querySelectorAll('.chip').forEach(c=>c.onclick=()=>{{set(c.dataset.v===cur?'':c.dataset.v);renderChips();renderShops();runSearch();}});
}}
function renderChips(){{
  const kinds=[...new Set(S.shops.map(s=>s.kind))].map(k=>({{k,t:KIND[k]||KIND.other}}));
  const cities=[...new Set(S.shops.map(s=>s.city).filter(Boolean))].sort().map(c=>({{k:c,t:c}}));
  chips('kindChips',[{{k:'',t:'Все'}},...kinds],fKind,v=>fKind=v);
  chips('cityChips',[{{k:'',t:'Все города'}},...cities],fCity,v=>fCity=v);
}}
renderChips();renderShops();
// ——— «Кто доставит сюда»: автокомплит geo → точка → coverage от сервера ———
let userPoint=null;
let addrSugItems=[],addrSugTimer=0,addrSugReq=0;
function hideAddrSug(){{const el=document.getElementById('addrSug');if(el)el.classList.remove('open');}}
window.onAddrIn=()=>{{
  userPoint=null;
  clearTimeout(addrSugTimer);
  const q=(document.getElementById('addr').value||'').trim();
  if(q.length<3){{hideAddrSug();return;}}
  addrSugTimer=setTimeout(addrSuggest,250);
}};
async function addrSuggest(){{
  const el=document.getElementById('addrSug');if(!el)return;
  const q=(document.getElementById('addr').value||'').trim();
  const my=++addrSugReq;
  try{{
    const r=await fetch(`/shop/api/v1/public/aggregate/address-suggest?q=${{encodeURIComponent(q)}}`);
    if(my!==addrSugReq)return;
    const d=await r.json();
    const items=Array.isArray(d.items)?d.items:[];
    addrSugItems=items;
    if(!items.length){{hideAddrSug();return;}}
    el.innerHTML=items.map((a,i)=>`<div class="asugrow" onclick="pickAddrSug(${{i}})">${{esc(a.display_name||'')}}<small>${{esc(a.city||'')}}</small></div>`).join('');
    el.classList.add('open');
  }}catch(e){{hideAddrSug();}}
}}
window.pickAddrSug=i=>{{
  const it=addrSugItems[i];if(!it)return;
  document.getElementById('addr').value=it.display_name||'';
  userPoint={{lat:it.lat,lng:it.lng}};
  localStorage.setItem('mkt_addr',it.display_name||'');
  localStorage.setItem('mkt_pt',JSON.stringify(userPoint));
  hideAddrSug();
  loadCoverage();
}};
document.addEventListener('click',e=>{{
  const t=e.target;
  if(t&&t.id!=='addr'&&!t.closest?.('#addrSug'))hideAddrSug();
}});
window.applyAddress=async()=>{{
  const q=(document.getElementById('addr').value||'').trim();
  hideAddrSug();
  if(q.length<5)return;
  if(userPoint){{loadCoverage();return;}}
  try{{
    const r=await fetch(`/shop/api/v1/public/aggregate/geocode?address=${{encodeURIComponent(q)}}`);
    if(!r.ok){{toastAddr('Адрес не найден — попробуйте точнее');return;}}
    const d=await r.json();
    userPoint={{lat:d.lat,lng:d.lng}};
    localStorage.setItem('mkt_addr',q);
    localStorage.setItem('mkt_pt',JSON.stringify(userPoint));
    loadCoverage();
  }}catch(e){{}}
}};
function toastAddr(t){{const el=document.getElementById('addr');el.placeholder=t;el.value='';}}
async function loadCoverage(){{
  if(!userPoint)return;
  try{{
    const r=await fetch(`/shop/api/v1/public/aggregate/shops?lat=${{userPoint.lat}}&lng=${{userPoint.lng}}`);
    if(!r.ok)return;
    const d=await r.json();
    const cov={{}};
    (d.items||[]).forEach(s=>cov[s.slug]=s.delivery_coverage);
    const order={{yes:0,unknown:1,no:2}};
    S.shops.forEach(s=>s.delivery_coverage=cov[s.slug]||'unknown');
    S.shops.sort((a,b)=>(order[a.delivery_coverage]??1)-(order[b.delivery_coverage]??1));
    renderShops();
  }}catch(e){{}}
}}
(function(){{
  const saved=localStorage.getItem('mkt_addr');
  if(saved)document.getElementById('addr').value=saved;
  const pt=localStorage.getItem('mkt_pt');
  if(pt){{try{{userPoint=JSON.parse(pt);}}catch(e){{}}}}
  if(userPoint&&userPoint.lat!=null){{loadCoverage();}}
  else if(saved){{applyAddress();}}
}})();
let timer=0,req=0;
function debounced(){{clearTimeout(timer);timer=setTimeout(runSearch,350);}}
let lastQ='';
const PTAGS=b=>`<span class="ptag">${{b.icon_path?`<svg viewBox="0 -960 960 960"><path d="${{b.icon_path}}"/></svg>`:''}}${{esc(b.label)}}</span>`;
const pcardHtml=p=>`<a class="pcard" href="${{LINK(p.shop_slug)}}?p=${{esc(p.product_id)}}">
  ${{p.photo_file_id?`<img src="${{IMG(p.photo_file_id,'md!sq')}}" loading="lazy" alt="">`:''}}
  <span class="b"><h3>${{esc(p.name)}}${{(p.badges||[]).map(PTAGS).join('')}}${{p.portion?`<span class="portion">${{esc(p.portion)}}</span>`:''}}</h3><div class="price">${{fmt(p.price_minor)}}</div><span class="from">${{esc(p.shop_name)}}</span></span></a>`;
function searchUrl(q,offset){{let url=`/shop/api/v1/public/aggregate/search?q=${{encodeURIComponent(q)}}&limit=24&offset=${{offset}}`;
  if(fKind)url+=`&kind=${{fKind}}`;if(fCity)url+=`&city=${{encodeURIComponent(fCity)}}`;return url;}}
function syncMore(total){{const g=document.getElementById('hitsGrid');
  document.getElementById('moreBtn').style.display=g.children.length<total?'block':'none';}}
async function runSearch(){{
  const q=document.getElementById('q').value.trim();
  const sec=document.getElementById('hits');
  if(!q){{sec.style.display='none';return false;}}
  const my=++req;
  try{{
    const r=await fetch(searchUrl(q,0));
    if(my!==req||!r.ok)return false;
    const d=await r.json();
    lastQ=q;
    document.getElementById('hitsTitle').textContent=`«${{q}}» — найдено ${{d.total}}`;
    document.getElementById('hitsGrid').innerHTML=d.items.length?d.items.map(pcardHtml).join('')
      :`<div class="empty">Ничего не нашлось — попробуйте другое название</div>`;
    syncMore(d.total);
    sec.style.display='block';
    document.getElementById('hits').scrollIntoView({{behavior:'smooth',block:'start'}});
  }}catch(e){{}}
  return false;
}}
window.loadMore=async()=>{{
  const g=document.getElementById('hitsGrid');
  const my=req;
  try{{
    const r=await fetch(searchUrl(lastQ,g.children.length));
    if(my!==req||!r.ok)return;
    const d=await r.json();
    g.insertAdjacentHTML('beforeend',d.items.map(pcardHtml).join(''));
    syncMore(d.total);
  }}catch(e){{}}
}};
</script>
</body>
</html>"""


def _market_jsonld(snapshot: JsonObject, canonical_url: str) -> JsonObject:
    """ItemList опубликованных витрин для rich-результатов агрегатора."""
    raw = snapshot.get("shops")
    shops = raw if isinstance(raw, list) else []
    items = [
        {
            "@type": "ListItem",
            "position": index + 1,
            "url": shop.get("url", ""),
            "name": shop.get("name", ""),
        }
        for index, shop in enumerate(shops)
        if isinstance(shop, dict) and isinstance(shop.get("name"), str)
    ]
    doc: JsonObject = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": snapshot.get("title", ""),
        "url": canonical_url,
        "mainEntity": {"@type": "ItemList", "itemListElement": items},
    }
    description = snapshot.get("description")
    if isinstance(description, str) and description:
        doc["description"] = description
    return doc


def market_html(snapshot: JsonObject, *, brand: str, canonical_url: str = "") -> str:
    """HTML агрегатора с inline-снапшотом магазинов."""
    title = str(snapshot.get("title", "Витрины рядом"))
    description = str(
        snapshot.get(
            "description",
            "Единая витрина ресторанов и магазинов — заказ напрямую, без комиссий",
        )
    )[:200]
    tags = [
        '<meta property="og:type" content="website">',
        f'<meta property="og:title" content="{escape(title)}">',
        f'<meta property="og:description" content="{escape(description)}">',
        '<meta property="og:locale" content="ru_RU">',
        '<meta name="twitter:card" content="summary">',
    ]
    if canonical_url:
        tags.append(f'<link rel="canonical" href="{escape(canonical_url)}">')
        tags.append(f'<meta property="og:url" content="{escape(canonical_url)}">')
    ld = json.dumps(_market_jsonld(snapshot, canonical_url), ensure_ascii=False).replace(
        "</", "<\\/"
    )
    tags.append(f'<script type="application/ld+json">{ld}</script>')
    return _PAGE.format(
        title=escape(title),
        description=escape(description),
        seo_head="\n".join(tags),
        headline=escape(str(snapshot.get("headline", "Закажите у лучших мест рядом"))),
        subline=escape(
            str(
                snapshot.get(
                    "subline",
                    "Единая витрина ресторанов и магазинов — заказ напрямую, без комиссий",
                )
            )
        ),
        search_placeholder=escape(str(snapshot.get("search_placeholder", "Пицца, суши, цветы…"))),
        shops_title=escape(str(snapshot.get("shops_title", "Витрины"))),
        accent=escape(str(snapshot.get("accent", "#e2553f"))),
        brand=escape(brand),
        snapshot=json.dumps(snapshot, ensure_ascii=False).replace("</", "<\\/"),
    )
