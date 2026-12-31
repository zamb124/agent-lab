"""RFC 8414/9728, client registration and browser consent for remote MCP."""

import hashlib
import secrets
from html import escape
from urllib.parse import parse_qs, urlencode, urlsplit

from fastapi import APIRouter, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from starlette.datastructures import QueryParams

from apps.frontend.di import Di
from core.app_state import get_request_token_data
from core.capabilities.catalog import READ_DOMAINS, read_definitions, read_kits
from core.capabilities.models import CapabilityDefinition
from core.capabilities.reviews import REVIEW_SECONDS, review_definitions
from core.clients.flows_models import ASSISTANT_LIMIT, AssistantBinding
from core.clients.service_client import ServiceClientError
from core.context import require_active_company, require_context
from core.files.http_range import if_none_match_matches
from core.i18n import t
from core.identity.mcp_access import (
    AUTHORIZATION_METADATA,
    PROPOSE_SCOPE,
    PROTECTED_METADATA,
    PROTECTED_ROOT,
    REVIEW_PATH,
    SCOPE,
    SCOPES,
    Authorization,
    RegisteredClient,
    grant_reference,
    review_path,
)
from core.identity.mcp_clients import (
    AI_CATALOG_PATH,
    AI_CATALOG_TYPE,
    CLIENTS,
    EDITORS,
    HOSTED,
    OAUTH_PATH,
    PLUGIN_REPOSITORY,
    REGISTRY_NAME,
    RESOURCE_PATH,
    SERVER_CARD_PATH,
    SERVER_CARD_TYPE,
    SERVER_INFO,
    SETTINGS,
    WELL_KNOWN_MCP_PATH,
)
from core.integrations.mcp import MCP_SERVER_VERSIONS
from core.middleware.auth.company_resolver import mcp_issuer, public_mcp_issuer
from core.platform_brand import resolve_brand, supported_domains
from core.request_scope import require_company_viewer
from core.utils.domain import is_local
from core.utils.time import utcnow
from core.utils.tokens import TokenType

router = APIRouter(tags=["MCP OAuth"])
_PRIVATE = {
    "Cache-Control": "no-store",
    "Pragma": "no-cache",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'",
}
_GRANTS = ["authorization_code", "refresh_token"]


class Registration(BaseModel):
    client_name: str = Field(default="Local MCP client", min_length=1, max_length=96)
    redirect_uris: list[str] = Field(min_length=1, max_length=8)
    token_endpoint_auth_method: str = "none"
    grant_types: list[str] = Field(default_factory=lambda: ["authorization_code"])
    response_types: list[str] = Field(default_factory=lambda: ["code"])


def _error(reason: str = "invalid_request") -> Response:
    return JSONResponse({"error": reason}, status_code=400, headers=_PRIVATE)


async def _form(request: Request) -> dict[str, list[str]]:
    if (
        request.headers.get("content-type", "").split(";")[0].strip()
        != "application/x-www-form-urlencoded"
    ):
        raise ValueError("Invalid form")
    data = await request.body()
    if len(data) > 16384:
        raise ValueError("Form too large")
    fields = parse_qs(data.decode(), max_num_fields=128, keep_blank_values=True)
    if any(len(values) != 1 for key, values in fields.items() if key not in {"methods", "assistant"}):
        raise ValueError("Duplicate parameter")
    return fields


def _label(key: str, **params: str) -> str:
    return escape(t("agent_access." + key).format(**params))


def _page(content: str) -> HTMLResponse:
    headers = _PRIVATE.copy()
    # Keep Origin on the same-origin form POST, suppress referrers off site.
    headers["Referrer-Policy"] = "same-origin"
    nonce = secrets.token_hex(16)
    headers["Content-Security-Policy"] += f"; script-src 'nonce-{nonce}'; connect-src 'self'"
    script = f"""<script nonce="{nonce}">
const audience=document.querySelector('[data-audience]');
if(audience) {{
  const role=audience.querySelector('[data-role]');
  const group=audience.querySelector('[data-group]');
  const apply=audience.querySelector('[data-apply]');
  const more=audience.querySelector('[data-next]');
  const status=audience.querySelector('[role=status]');
  const base='/flows/api/v1/flows/assistants/';
  const headers={{'X-Platform-Namespace':audience.dataset.space}};
  const items=[];
  let offset=0, confirm=false;
  const busy=(active)=>{{
    audience.setAttribute('aria-busy',String(active));
    for(const field of [role,group,more,apply]) field.disabled=active;
  }};
  const reset=()=>{{
    const item=items[role.selectedIndex];
    confirm=false;
    apply.textContent=group.value ? apply.dataset.share : apply.dataset.unshare;
    apply.disabled=!item || (item.group_name||'')===group.value;
    status.textContent='';
  }};
  const select=()=>{{
    const item=items[role.selectedIndex];
    audience.querySelector('[data-version]').textContent=item ? item.version+' · '+item.flow_id : '';
    group.value=item?.group_name||'';
    reset();
  }};
  const load=async()=>{{
    if(audience.getAttribute('aria-busy')==='true') return;
    if(offset===null) {{
      items.length=0;
      role.replaceChildren();
      offset=0;
    }}
    busy(true);
    try {{
      const res=await fetch(base+'choices?manage=true&offset='+offset,{{headers,cache:'no-store',referrerPolicy:'no-referrer'}});
      if(!res.ok) throw new Error();
      const page=await res.json();
      group.replaceChildren(new Option(group.dataset.private,''));
      for(const name of page.groups) group.add(new Option(name,name));
      for(const item of page.items) {{
        if(items.some(row=>row.flow_id===item.flow_id)) continue;
        items.push(item);
        role.add(new Option(item.name+' · '+item.flow_id.slice(-6),item.flow_id));
      }}
      offset=page.next_offset;
      more.textContent=offset===null ? more.dataset.reload : more.dataset.more;
      busy(false);
      select();
      if(!items.length) status.textContent=status.dataset.empty;
    }} catch {{
      busy(false);
      apply.disabled=true;
      status.textContent=status.dataset.error;
    }}
  }};
  role.onchange=select;
  group.onchange=reset;
  more.onclick=load;
  audience.addEventListener('toggle',()=>{{if(audience.open && items.length===0) load()}});
  apply.onclick=async()=>{{
    const item=items[role.selectedIndex];
    if(!item) return;
    if(!confirm) {{
      status.textContent=item.name+' · '+(item.group_name||group.dataset.private)+' → '+(group.value||group.dataset.private);
      apply.textContent=apply.dataset.confirm;
      confirm=true;
      return;
    }}
    busy(true);
    const change={{flow_id:item.flow_id,version:item.version,publication_id:item.publication_id,group_name:group.value||null}};
    try {{
      const res=await fetch(base+'audience',{{method:'POST',headers:{{...headers,'Content-Type':'application/json'}},
        referrerPolicy:'no-referrer',body:JSON.stringify(change)}});
      if(!res.ok) throw new Error();
      const result=await res.json();
      item.publication_id=result.publication_id;
      item.group_name=result.group_name;
      busy(false);
      select();
      status.textContent=status.dataset.done;
    }} catch {{
      busy(false);
      reset();
      offset=null;
      more.textContent=more.dataset.reload;
      apply.disabled=true;
      status.textContent=status.dataset.error;
    }}
  }};
}}
const approve=document.querySelector('button[value="allow"]');
if(approve) {{
  const picker=approve.form.querySelector('.assistants');
  const trial=approve.form.querySelector('input[value="flows.run_assistant"]');
  const pins=()=>Array.from(approve.form.querySelectorAll('input[name=assistant]:checked'));
  const search=document.getElementById('kit-query');
  const more=document.getElementById('kit-more');
  const kits=Array.from(approve.form.querySelectorAll('[data-preset]'));
  const words=new Map(Array.from(approve.form.querySelectorAll('.permission'),row=>[
    row.querySelector('input').value,row.querySelector('label').textContent+' '+row.closest('section').querySelector('h2').textContent
  ]));
  const index=kits.map(btn=>[btn.textContent,btn.dataset.preset,...btn.dataset.preset.split(' ').map(key=>words.get(key))]
    .join(' ').toLowerCase().replaceAll('_','.'));
  const filter=()=>{{
    const query=search.value.toLowerCase().trim().replaceAll('_','.').split(/\\s+/);
    const expanded=more.getAttribute('aria-expanded')==='true';
    let count=0;
    kits.forEach((btn,i)=>{{
      const match=query.every(term=>index[i].includes(term));
      btn.hidden=!match || !(query[0] || expanded || i<4 || btn.getAttribute('aria-pressed')==='true');
      if(!btn.hidden) count++;
    }});
    more.hidden=!!query[0] || kits.length<=4;
    more.textContent=expanded ? more.dataset.less : more.dataset.all+' ('+kits.length+')';
    document.getElementById('kit-none').hidden=count>0;
  }};
  more.onclick=()=>{{
    more.setAttribute('aria-expanded',String(more.getAttribute('aria-expanded')!=='true'));
    filter();
  }};
  search.addEventListener('keydown',event=>{{if(event.key==='Enter') event.preventDefault()}});
  const reveal=approve.form.querySelector('#show-limits');
  let showAll=false;
  const limits=approve.form.querySelectorAll('[data-limit-for]');
  const sync=()=>{{
    if(picker) {{
      if(!trial.checked) for(const field of pins()) field.checked=false;
      const chosen=pins();
      for(const field of picker.querySelectorAll('input')) {{
        field.disabled=!field.checked && chosen.length>=Number(picker.dataset.limit);
      }}
    }}
    for(const row of document.querySelectorAll('[data-inventory]')) {{
      const field=document.getElementsByName('target.' + row.dataset.inventory)[0];
      row.hidden=!!field?.value.trim();
      if(row.hidden) row.querySelector('input').checked=false;
    }}
    const selected=document.querySelectorAll('input[name="methods"]:checked');
    const domains=new Set(Array.from(selected,box=>box.value.split('.')[0]));
    let hidden=0;
    for(const limit of limits) {{
      const field=limit.querySelector('input[type=text]');
      limit.hidden=domains.size>0 && !domains.has(limit.dataset.limitFor) &&
        !field.value.trim() && !limit.contains(document.activeElement) && !showAll;
      if(limit.hidden) hidden++;
    }}
    reveal.hidden=hidden===0;
    for(const row of approve.form.querySelectorAll('[data-scope]')) {{
      const domain=row.dataset.scope;
      const active=domains.has(domain);
      row.hidden=!active;
      if(!active) continue;
      const fields=approve.form.elements;
      const field=fields.namedItem('target.'+domain);
      const objectId=field.value.trim();
      const partition=fields.namedItem('partition.'+domain);
      const value=partition ? (objectId && partition.value.trim() ? [objectId,partition.value.trim()].join(' / ') : '') : objectId;
      const chosen=domain==='flows' && trial?.checked ? pins().map(field=>field.dataset.name) : [];
      const trialOnly=chosen.length && !Array.from(selected).some(box=>box!==trial && box.value.startsWith('flows.'));
      const folder=field.dataset.folder;
      const grant=trialOnly ? [] : [folder && value ? folder+' · '+value : value || row.dataset.empty];
      row.querySelector('dd').textContent=[...grant,...chosen].join(' · ');
    }}
    approve.disabled=selected.length===0;
    document.getElementById('count').textContent=String(selected.length);
    for(const preset of document.querySelectorAll('[data-preset]')) {{
      const names=preset.dataset.preset.split(' ');
      preset.setAttribute('aria-pressed',String(selected.length===names.length &&
        Array.from(selected).every(input=>names.includes(input.value))));
    }}
    filter();
  }};
  reveal.addEventListener('click',()=>{{
    const first=Array.from(limits).find(limit=>limit.hidden);
    showAll=true;
    sync();
    first?.querySelector('input[type=text]').focus();
  }});
  for(const preset of document.querySelectorAll('[data-preset]')) {{
    preset.addEventListener('click',()=>{{
      showAll=false;
      const names=preset.dataset.preset.split(' ');
      for(const field of approve.form.elements.namedItem('methods')) {{
        field.checked=names.includes(field.value) && !field.closest('[hidden]');
      }}
      sync();
      const targets=names.map(name=>approve.form.elements.namedItem('target.'+name.split('.')[0]));
      const first=targets.find(input=>input);
      if(first) {{
        const section=first.closest('details');
        if(section) section.open=true;
        first.focus();
      }} else {{
        approve.form.querySelector('input[name=methods]:checked')?.focus();
      }}
    }});
  }}
  for(const panel of approve.form.querySelectorAll('[data-source]')) {{
    const domain=panel.dataset.source;
    const bank=domain==='networkle', folders=domain==='documents';
    const target=approve.form.elements.namedItem('target.'+domain);
    const status=panel.querySelector('[role=status]');
    const queryInput=panel.querySelector('input');
    const list=panel.querySelector('[data-list]');
    const load=panel.querySelector('[data-next]');
    const options=new Map();
    const pageSize=40;
    let offset=0, pending=false, done=false, visible=pageSize, remaining=false;
    const render=()=>{{
      const query=queryInput.value.trim().toLowerCase();
      const items=document.createDocumentFragment();
      let count=0;
      remaining=false;
      for(const [id,entry] of options) {{
        if(!entry.search.includes(query)) continue;
        if(count===visible) {{ remaining=true; break; }}
        const option=document.createElement('button');
        option.type='button';
        option.textContent=entry.title;
        option.setAttribute('aria-pressed',String(id===target.value.trim()));
        if(entry.detail) {{
          const badge=document.createElement('small');
          badge.textContent=entry.detail;
          option.append(badge);
        }}
        option.onclick=()=>{{
          const partition=approve.form.elements.namedItem('partition.'+domain);
          if(partition && id!==target.value.trim()) partition.value='';
          panel.open=false;
          target.value=id;
          target.dispatchEvent(new Event('input',{{bubbles:true}}));
          (partition || target).focus();
        }};
        items.append(option);
        count++;
      }}
      list.replaceChildren(items);
      status.textContent=count ? '' : status.dataset.empty;
      queryInput.hidden=options.size===0;
      load.hidden=done && !remaining;
    }};
    const fetchPage=async()=>{{
      if(pending || done) return;
      pending=true;
      load.disabled=true;
      status.textContent=status.dataset.loading;
      try {{
        const path=folders ? '/documents/api/v1/catalogs' : bank ? '/networkle/api/v1/memory/catalog' :
          '/rag/api/v1/namespaces?limit=100&offset='+offset;
        const response=await fetch(path,{{
          ...(bank ? {{method:'POST',body:'{{}}'}} : {{}}),
          headers:{{'X-Platform-Namespace':panel.dataset.space,'Content-Type':'application/json'}},
          redirect:'error',cache:'no-store',referrerPolicy:'no-referrer',signal:AbortSignal.timeout(12000)
        }});
        if(!response.ok) throw new Error();
        const data=await response.json();
        const rows=bank ? data.banks : data.items;
        if(!Array.isArray(rows) || (domain==='rag' && data.offset!==offset)) throw new Error();
        const parents=new Map(folders ? rows.map(row=>[row.catalog_id,row]) : []);
        for(const row of rows) {{
          const id=folders ? row.catalog_id : bank ? row.namespace : row.name;
          if(typeof id!=='string' || options.has(id) || !/^[\\p{{L}}\\p{{N}}_-]{{1,256}}$/u.test(id)) continue;
          let title=id, detail=bank && row.read_only ? panel.dataset.readonly : '';
          if(folders) {{
            const names=[row.title], seen=new Set([id]);
            let parent=parents.get(row.parent_catalog_id);
            while(parent && !seen.has(parent.catalog_id) && names.length<8) {{
              seen.add(parent.catalog_id);
              names.unshift(parent.title);
              parent=parents.get(parent.parent_catalog_id);
            }}
            if(parent) names.unshift('…');
            title=names.join(' / ');
            detail=(row.rag_index_enabled ? panel.dataset.indexed : panel.dataset.basic)+' · '+id;
          }}
          options.set(id,{{title,detail,search:(title+' '+id).toLowerCase()}});
        }}
        offset+=rows.length;
        done=folders || bank || !rows.length || offset>=data.total;
        render();
      }} catch {{
        status.textContent=status.dataset.error;
        load.hidden=false;
      }} finally {{
        pending=false;
        load.disabled=false;
      }}
    }};
    panel.addEventListener('toggle',()=>{{
      if(!panel.open) return;
      if(offset===0 && !done) fetchPage();
      else render();
    }});
    load.onclick=()=>{{
      visible+=pageSize;
      if(remaining) render();
      else fetchPage();
    }};
    queryInput.oninput=()=>{{ visible=pageSize; list.scrollTop=0; render(); }};
    queryInput.onkeydown=event=>{{ if(event.key==='Enter') event.preventDefault(); }};
    target.addEventListener('input',()=>{{
      if(folders) target.dataset.folder=options.get(target.value.trim())?.title || '';
      if(panel.open && !pending) render();
    }});
  }}
  if(picker && trial) {{
    const options=picker.querySelector('[data-options]');
    const load=picker.querySelector('[data-load]');
    const info=picker.querySelector('[data-info]');
    let offset=0;
    async function more() {{
      if(load.disabled || offset===null) return;
      load.disabled=true;
      picker.setAttribute('aria-busy','true');
      try {{
        const response=await fetch('/flows/api/v1/flows/assistants/choices?offset='+offset,{{
          headers:{{'X-Platform-Namespace':picker.dataset.space}},cache:'no-store',referrerPolicy:'no-referrer'
        }});
        if(!response.ok) throw new Error();
        const page=await response.json();
        for(const item of page.items) {{
          if(Array.from(options.querySelectorAll('input')).some(field=>field.dataset.id===item.flow_id)) continue;
          const input=document.createElement('input');
          input.type='checkbox';
          input.name='assistant';
          input.dataset.id=item.flow_id;
          input.dataset.name=item.name;
          input.value=JSON.stringify({{flow_id:item.flow_id,version:item.version,publication_id:item.publication_id}});
          const label=document.createElement('label');
          const caption=document.createElement('span');
          const version=document.createElement('small');
          caption.textContent=item.name;
          version.textContent=item.flow_id+' · '+item.version;
          caption.append(version);
          label.append(input,caption);
          options.append(label);
        }}
        offset=page.next_offset;
        load.hidden=offset===null;
        info.textContent=load.hidden && !options.children.length ? info.dataset.empty : '';
        sync();
      }} catch {{
        info.textContent=info.dataset.error;
      }} finally {{
        picker.removeAttribute('aria-busy');
        load.disabled=false;
      }}
    }}
    picker.addEventListener('toggle',()=>{{ if(picker.open && offset===0) more(); }});
    load.addEventListener('click',more);
    options.addEventListener('input',()=>{{
      trial.checked=pins().length>0;
      sync();
    }});
  }}
  approve.form.addEventListener('submit',event=>{{
    const submitter=event.submitter;
    if(!submitter || submitter.value==='deny') return;
    if(trial && (submitter.value==='flows.run_assistant' || (submitter===approve && trial.checked))) {{
      const source=approve.form.elements.namedItem('target.flows');
      const chosen=pins();
      const conflict=source.value.trim() && chosen.some(input=>input.dataset.id!==source.value.trim());
      source.setCustomValidity(conflict ? picker.dataset.conflict : '');
      if(conflict) {{
        source.closest('details').open=true;
        source.reportValidity();
        event.preventDefault();
        return;
      }}
    }}
    for(const group of approve.form.querySelectorAll('[data-bound]')) {{
      const active=submitter===approve ? group.querySelector('input[name=methods]:checked') :
        group.contains(submitter);
      if(!active) continue;
      for(const input of group.querySelectorAll('input[type=text]')) {{
        input.value=input.value.trim();
        input.required=true;
        const valid=input.reportValidity();
        input.required=false;
        if(!valid) {{
          event.preventDefault();
          return;
        }}
      }}
    }}
  }});
  document.addEventListener('input',sync);
  document.addEventListener('change',sync);
  window.addEventListener('pageshow',sync);
  sync();
}}
for(const button of document.querySelectorAll('[data-command]')) {{
  button.addEventListener('click', async () => {{
    const status=document.getElementById('copy-status');
    try {{
      await navigator.clipboard.writeText(button.dataset.command);
      status.textContent=button.dataset.next;
    }} catch {{
      status.textContent=button.dataset.command;
    }}
  }});
}}
</script>"""
    return HTMLResponse(
        f"""<!doctype html><html lang="{require_context().language.value}"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{_label("title")}</title>
<style>
:root{{font:16px/1.48 system-ui;color-scheme:light dark;--line:light-dark(#e1e6eb,#393d46);
 --ink:light-dark(#1d2633,#f4f6f9);--muted:light-dark(#526072,#bac2ce);
 --soft:light-dark(#f2f5f8,#272b34);--accent:light-dark(#115a49,#8edcc5);accent-color:var(--accent)}}
*{{box-sizing:border-box}}
body{{margin:0;padding:1rem;display:grid;place-items:center;min-height:100dvh;color:var(--ink);background:var(--soft)}}
main{{width:min(34rem,100%);min-width:0;padding:clamp(1rem,4vw,2rem);background:Canvas;
 border:1px solid var(--line);border-radius:var(--radius-2xl, 24px);box-shadow:0 .8rem 3rem #13293a0a;overflow-wrap:anywhere}}
main:has(.choices){{width:min(60rem,100%)}}
h1{{font-size:clamp(1.35rem,3vw,1.8rem);letter-spacing:-.025em;line-height:1.2;margin:.6rem 0}}
h2{{font-size:1rem;margin:1.6rem 0 .5rem}}
p{{margin:.6rem 0}}
small{{display:block;font-size:.84rem;color:var(--muted)}}
main>small:first-child{{font-weight:650;color:var(--accent)}}
label{{display:flex;align-items:center;gap:.7rem;cursor:pointer;min-width:0;padding:.8rem 0}}
[hidden]{{display:none!important}}
#kit-query{{width:100%;margin-top:.7rem}}
#kit-more,#show-limits{{background:transparent;color:var(--accent);border-style:dashed;font-weight:600}}
[data-source]{{margin:.2rem 0 .6rem;font-size:.92rem}}
[data-source] summary{{padding:.45rem 0}}
[data-source] input{{width:100%;font-size:1rem}}
[data-list]{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(13rem,100%),1fr));gap:.4rem;max-height:14rem;overflow:auto}}
[data-list]:not(:empty){{padding:.25rem;margin:.5rem -.25rem}}
[data-list] button{{text-align:start;overflow-wrap:anywhere;unicode-bidi:plaintext}}
[data-list] [aria-pressed=true]{{box-shadow:inset 0 0 0 2px var(--accent);color:var(--accent);font-weight:600}}
[data-source] [role=status]:not(:empty){{margin-block:.45rem}}
[data-audience]{{margin:1rem 0;padding:.85rem;border:1px solid var(--line);border-radius:var(--radius-lg, 16px)}}
[data-audience] label{{display:grid;grid-template-columns:1fr;gap:.3rem}}
[data-audience] select{{width:100%;max-width:100%;appearance:base-select}}
[data-version]{{font:.78rem/1.45 ui-monospace,monospace;margin-bottom:.6rem}}
[data-audience] [role=status]{{margin:.45rem 0;font-weight:600}}
[data-apply]:enabled{{background:var(--accent);color:Canvas}}
select,input[type=search],input[type=text]{{flex:1;min-width:0;border:1px solid var(--line);padding:.65rem;border-radius:var(--control-radius, 10px);font:inherit}}
input[type=checkbox]{{width:1.15rem;height:1.15rem;flex:none;margin:0}}
footer,.copy{{display:flex;align-items:center;gap:.5rem;flex-wrap:wrap}}
footer{{position:sticky;bottom:0;background:Canvas;border-top:1px solid var(--line);margin-top:1rem;padding:.8rem 0}}
button,.copy a{{background:var(--soft);color:inherit;min-height:44px;padding:.65rem 1rem;border:0;border-radius:var(--control-radius, 10px);font:inherit;cursor:pointer}}
button:hover:not(:disabled),.copy a:hover{{box-shadow:inset 0 0 0 1px var(--accent)}}
button:disabled{{opacity:.5;cursor:default}}
pre{{font:inherit;white-space:pre-wrap;overflow-wrap:anywhere;padding:1rem;border-radius:var(--radius-md, 12px);background:var(--soft);unicode-bidi:plaintext}}
button[value=allow],button[value=approve]{{flex:1;background:var(--accent);color:Canvas}}
a,summary{{color:var(--accent);font-weight:600}}
summary{{cursor:pointer;padding:.7rem 0}}
article{{border-top:1px solid var(--line);padding-block:1rem}}
.disconnect{{margin-top:.6rem}}
.copy{{margin:.6rem 0}}
.presets{{display:flex;flex-wrap:wrap;gap:.45rem;margin:.75rem 0}}
.presets button{{font-size:.92rem;border:1px solid var(--line);text-align:left}}
.presets button[aria-pressed=true]{{border-color:var(--accent);color:var(--accent);font-weight:600}}
.presets button[aria-pressed=true]::before{{content:"✓" / "";margin-inline-end:.4rem}}
.scopes{{margin:0;font-size:.88rem}}
.scopes div:not([hidden]){{display:flex;justify-content:space-between;align-items:baseline;gap:.2rem 1rem;
 flex-wrap:wrap;border-bottom:1px solid var(--line);padding:.5rem 0}}
.scopes dt{{color:var(--muted)}}
.scopes dd{{margin:0;font-weight:600;unicode-bidi:plaintext}}
section:has(input:checked){{border-color:var(--accent)}}
.assistants [data-options]{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(19rem,100%),1fr));gap:.5rem;margin:.75rem 0}}
.assistants [data-options] label{{display:flex;padding:.7rem;border:1px solid var(--line);border-radius:var(--radius-md, 12px)}}
.assistants label:has(:checked){{border-color:var(--accent);color:var(--accent)}}
.assistants input[type=checkbox]{{width:1.15rem}}
.assistants label span{{min-width:0}}
.assistants label small{{font-size:.76rem}}
section[data-bound] > label{{display:grid;gap:.3rem;font-size:.88rem;padding:.3rem 0}}
section[data-bound] > small{{margin:.45rem 0 .85rem}}
section[data-bound] input[type=text]{{width:100%;font-size:1rem}}
input{{scroll-margin-block:6rem}}
details label{{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.3fr);padding:.45rem 0}}
details input{{width:100%}}
.choices{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(22rem,100%),1fr));gap:1rem;margin-block:1.2rem;align-items:start}}
section{{min-width:0;border:1px solid var(--line);border-radius:var(--radius-lg, 16px);padding:0 .9rem}}
section header{{display:flex;align-items:center;justify-content:space-between;gap:.4rem;min-height:3.5rem}}
section h2{{margin:0}}
section header button{{font-weight:600;font-size:.85rem;padding:.5rem;color:var(--accent);background:transparent}}
section header button:hover{{background:var(--soft)}}
main:has(pre) footer{{position:static}}
.permission:not([hidden]){{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:.4rem;border-top:1px solid var(--line)}}
.permission small{{font: .75rem ui-monospace,monospace;margin-top:.25rem}}
.permission button{{font-size:.83rem;padding-inline:.7rem;color:var(--accent);font-weight:600}}
.permission:has(input:checked) label{{color:var(--accent)}}
:focus-visible{{outline:2px solid var(--accent);outline-offset:3px}}
@media(max-width:30rem){{
 body{{padding:0}}
 main{{border:0;border-radius:0}}
 details label{{grid-template-columns:1fr;gap:.25rem}}
 .permission button{{max-width:6.4rem}}
 footer{{padding-bottom:max(.65rem,env(safe-area-inset-bottom))}}
}}
</style><main><small>{escape(require_context().user.name)} · {escape(require_active_company().name)}</small>
{content}</main>{script}</html>""",
        headers=headers,
    )


_INVENTORIES = {
    op.definition.name: domain.name
    for domain in READ_DOMAINS
    if domain.target is not None
    for op in domain
    if (op.review_payload is not None or op.connected)
    and domain.target.field not in (op.review_payload or op.payload).model_fields
}


@router.get(OAUTH_PATH + "/connections")
async def connections(request: Request, di: Di) -> Response:
    # A device only needs opaque references for revocation detection. The browser
    # session remains mandatory for the full list, consent and disconnect forms.
    device = request.query_params.get("view") == "status"
    if device:
        claims = get_request_token_data(request)
        if (
            claims is None or claims.token_type != TokenType.API
            or claims.metadata.get("auth_kind") != "api_key"
            or claims.company_id != require_active_company().company_id
            or claims.user_id != require_context().user.user_id
        ):
            return Response(status_code=403)
        scopes = claims.metadata.get("api_key_scopes")
        if not isinstance(scopes, list) or "agents:read" not in scopes:
            return Response(status_code=403)
    elif not _session(request):
        return Response(status_code=403)
    scope = await require_company_viewer(di.authz_service)
    try:
        issuer = mcp_issuer(request)
    except ValueError:
        return _error()
    entries = await di.mcp_access.connections(issuer, scope.company_id, scope.user_id)
    if device:
        return JSONResponse(
            {grant_reference(entry.grant_id): entry.connected for entry in entries},
            headers=_PRIVATE,
        )
    resource = issuer + RESOURCE_PATH
    links = "".join(
        f'<a href="{escape(editor.link(resource))}">{_label("install", client=name)} ↗</a>'
        for name, editor in EDITORS.items()
    )

    def copy_button(label: str, value: str, message: str) -> str:
        return f'<button type="button" data-command="{escape(value)}" data-next="{message}">{escape(label)}</button>'

    buttons = "".join(
        copy_button(name, command.command(resource), _label("client_copied", client=name))
        for name, command in CLIENTS.items()
    )
    settings = "".join(
        copy_button(name, profile.payload(resource), _label("settings_copied", client=name))
        for name, profile in SETTINGS.items()
    )
    url_label = _label("other")
    url_hint = _label("url_copied")
    if issuer.startswith("https://"):
        url_label = _label("hosted_url", clients=", ".join(HOSTED.values()))
        url_hint = _label("hosted_copied")
    rows: list[str] = []
    for entry in entries:
        status = _label("seen" if entry.connected else "waiting")
        activity = ""
        if entry.last_action is not None:
            last = entry.last_action
            activity = _label(
                "last_action",
                method=last.method,
                time=last.completed_at.strftime("%Y-%m-%d %H:%M UTC"),
            )
        limits = " · ".join(
            [f"{service} → {value}" for service, value in entry.grant.targets.items()]
            + [f"{item.flow_id} · {item.version}" for item in entry.grant.assistants]
        )
        rows.append(f"""<article><bdi>{escape(entry.client_name)}</bdi><small>{status} · {_label("until")} {entry.grant.expires:%Y-%m-%d}</small>
<small>{activity}</small><small>{escape(", ".join(entry.grant.methods))}</small><small>{escape(limits)}</small>
<form action="{OAUTH_PATH}/disconnect" method="post">
<button class="disconnect" name="grant" value="{escape(entry.grant_id)}">{_label("revoke")}</button></form></article>""")
    manager = ""
    if await di.authz_service.check_company_admin(company_id=scope.company_id, user_id=scope.user_id):
        manager = f"""<details data-audience data-space="{escape(require_context().active_namespace)}">
<summary>{_label("assistant_publish")}</summary><small>{_label("assistant_policy")}</small>
<label>{_label("assistant_role")}<select disabled data-role aria-describedby="revision"></select></label><small id="revision" data-version></small>
<label>{_label("assistant_group")}<select disabled data-group data-private="{_label("assistant_private")}"></select></label>
<small role="status" data-error="{_label("assistant_retry")}" data-done="{_label("assistant_done")}" data-empty="{_label("assistant_empty")}"></small>
<div class="copy"><button type="button" disabled data-apply data-share="{_label("assistant_share")}" data-unshare="{_label("assistant_unshare")}" data-confirm="{_label("assistant_change")}">{_label("assistant_share")}</button>
<button type="button" data-next data-reload="{_label("assistant_reload")}" data-more="{_label("assistant_more")}">{_label("assistant_reload")}</button></div>
</details>"""
    return _page(
        f"""<h1>{_label("my_agents")}</h1>
<p>{_label("select")}</p>
<div class="copy">{links}</div>
<h2>{_label("copy")}</h2>
<div class="copy">{buttons}</div>
<small>{_label("terminal")}</small>
<h2>{_label("settings")}</h2>
<div class="copy">{settings}{copy_button(url_label, resource, url_hint)}</div>
<small role="status" id="copy-status"></small>
{manager}
<h2>{_label("grants")}</h2>
{"".join(rows) or _label("empty")}""",
    )


@router.post(OAUTH_PATH + "/disconnect")
async def disconnect(request: Request, di: Di) -> Response:
    if not _session(request):
        return Response(status_code=403)
    scope = await require_company_viewer(di.authz_service)
    try:
        issuer = mcp_issuer(request)
        if request.headers.get("origin") != issuer:
            return Response(status_code=403)
        fields = await _form(request)
        await di.mcp_access.disconnect(issuer, scope.company_id, scope.user_id, fields["grant"][0])
    except ValueError, KeyError:
        return _error()
    return RedirectResponse(OAUTH_PATH + "/connections", status_code=303, headers=_PRIVATE)


@router.get("/.well-known/mcp-registry-auth")
async def registry_proof(request: Request) -> Response:
    """Only the exact apex can attest its own MCP Registry publisher."""
    host = request.headers.get("host", "").lower()
    if host not in supported_domains():
        return Response(status_code=404)
    proof = resolve_brand(host).mcp_registry_auth
    if proof is None:
        return Response(status_code=404)
    return Response(f"{proof}\n", media_type="text/plain")


@router.get(AI_CATALOG_PATH)
@router.head(AI_CATALOG_PATH, include_in_schema=False)
@router.get(SERVER_CARD_PATH)
@router.head(SERVER_CARD_PATH, include_in_schema=False)
@router.get(WELL_KNOWN_MCP_PATH, include_in_schema=False)
@router.head(WELL_KNOWN_MCP_PATH, include_in_schema=False)
async def mcp_server_document(request: Request, di: Di) -> Response:
    """SEP-2127 discovery. Only the validated public origin varies between tenants."""
    try:
        issuer = await public_mcp_issuer(request)
    except ValueError:
        return _error()
    host = request.headers["host"]
    if not is_local(host) and not resolve_brand(host).mcp_registry_auth:
        return Response(status_code=404)
    peer = request.client.host if request.client else "local"
    if not await di.mcp_access.allow_discovery(issuer, peer):
        return Response(status_code=429, headers={"Retry-After": "60"})
    if request.url.path == AI_CATALOG_PATH:
        identity = REGISTRY_NAME.partition("/")[2]
        response = JSONResponse({
            "specVersion": "1.0",
            "entries": [{
                "identifier": f"urn:air:{urlsplit(issuer).hostname}:mcp:{identity}",
                "type": SERVER_CARD_TYPE,
                "url": issuer + SERVER_CARD_PATH,
            }],
        }, media_type=AI_CATALOG_TYPE)
    else:
        response = JSONResponse({
            "$schema": "https://static.modelcontextprotocol.io/schemas/v1/server-card.schema.json",
            **SERVER_INFO,
            "repository": {"url": PLUGIN_REPOSITORY, "source": "github"},
            "remotes": [{
                "type": "streamable-http",
                "url": issuer + RESOURCE_PATH,
                "supportedProtocolVersions": list(MCP_SERVER_VERSIONS),
            }],
        }, media_type=SERVER_CARD_TYPE)
    etag = '"' + hashlib.sha256(response.body).hexdigest() + '"'
    response.headers["ETag"] = etag
    response.headers["Cache-Control"] = "public, max-age=60, must-revalidate"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if if_none_match_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": response.headers["Cache-Control"]})
    return response


@router.get(PROTECTED_ROOT)
@router.get(PROTECTED_METADATA)
async def protected_resource(request: Request) -> Response:
    try:
        issuer = await public_mcp_issuer(request)
    except ValueError:
        return _error()
    return JSONResponse(
        {
            "resource": issuer + RESOURCE_PATH,
            "authorization_servers": [issuer],
            "scopes_supported": [SCOPE, PROPOSE_SCOPE],
            "bearer_methods_supported": ["header"],
        }
    )


@router.get(AUTHORIZATION_METADATA)
async def authorization_server(request: Request) -> Response:
    try:
        issuer = await public_mcp_issuer(request)
    except ValueError:
        return _error()
    base = issuer + OAUTH_PATH
    return JSONResponse(
        {
            "issuer": issuer,
            "authorization_endpoint": base + "/authorize",
            "token_endpoint": base + "/token",
            "registration_endpoint": base + "/register",
            "revocation_endpoint": base + "/revoke",
            "response_types_supported": ["code"],
            "grant_types_supported": _GRANTS,
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"],
            "scopes_supported": [SCOPE, PROPOSE_SCOPE],
            "authorization_response_iss_parameter_supported": True,
        }
    )


_EDITOR_CALLBACKS = {
    "http://localhost:8787/callback": (
        "cursor://anysphere.cursor-mcp/oauth/callback",
        "https://www.cursor.com/agents/mcp/oauth/callback",
    ),
    "http://127.0.0.1:33418/": ("https://vscode.dev/redirect",),
}


@router.post(OAUTH_PATH + "/register")
async def register_client(request: Request, registration: Registration, di: Di) -> Response:
    if (
        registration.token_endpoint_auth_method != "none"
        or registration.response_types != ["code"]
        or "authorization_code" not in registration.grant_types
        or set(registration.grant_types) - set(_GRANTS)
    ):
        return _error("invalid_client_metadata")
    if not await di.mcp_access.allow_registration(
        request.client.host if request.client else "local"
    ):
        return Response(status_code=429, headers={"Retry-After": "60"})
    # Editors can advertise desktop and hosted callbacks together. Only
    # register the exact loopback URI. Other mixed sets still fail closed.
    for local, alternatives in _EDITOR_CALLBACKS.items():
        if sorted(registration.redirect_uris) == sorted([local, *alternatives]):
            registration = registration.model_copy(update={"redirect_uris": [local]})
            break
    try:
        registered = RegisteredClient(
            issuer=await public_mcp_issuer(request),
            name=registration.client_name,
            redirects=registration.redirect_uris,
        )
        client_id = await di.mcp_access.register(registered)
    except ValueError:
        return _error("invalid_redirect_uri")
    return JSONResponse(
        {
            **registration.model_dump(mode="json"),
            "client_name": registered.display_name,
            "client_id": client_id,
        },
        status_code=201,
        headers=_PRIVATE,
    )


def _session(request: Request) -> bool:
    claims = get_request_token_data(request)
    return (
        claims is not None
        and claims.token_type == TokenType.SESSION
        and claims.company_id == require_active_company().company_id
        and claims.user_id == require_context().user.user_id
    )


def _requested_scope(value: str) -> str:
    scopes = set(value.split())
    if scopes == {SCOPE}:
        return SCOPE
    if scopes == {SCOPE, PROPOSE_SCOPE}:
        return SCOPES
    raise ValueError("Unsupported MCP scope")


@router.get(OAUTH_PATH + "/authorize")
async def authorize(request: Request, di: Di) -> Response:
    if not _session(request):
        return Response(status_code=403)
    scope = await require_company_viewer(di.authz_service)
    query = request.query_params
    methods = list(read_definitions().values())
    try:
        issuer = mcp_issuer(request)
        if "resume" in query:
            if len(query.multi_items()) != 1:
                return _error()
            query = QueryParams(await di.mcp_access.resume_login(issuer, query["resume"]))
        if (
            len(query) != len(query.multi_items())
            or query["response_type"] != "code"
            or query["code_challenge_method"] != "S256"
            or query["resource"] != issuer + RESOURCE_PATH
        ):
            return _error()
        propose = _requested_scope(query.get("scope", SCOPES)) == SCOPES
        if propose:
            methods.extend(review_definitions())
        auth = Authorization(
            started_at=utcnow(),
            resource=query["resource"],
            scope=SCOPES if propose else SCOPE,
            issuer=issuer,
            client_id=query["client_id"],
            company_id=scope.company_id,
            user_id=scope.user_id,
            redirect_uri=query["redirect_uri"],
            challenge=query["code_challenge"],
            state=query["state"],
            namespace=require_context().active_namespace,
            contracts={item.name: di.action_reviews.contracts[item.name] for item in methods},
            targets={},
        )
        ticket, client_name = await di.mcp_access.begin(auth)
    except ValueError, KeyError:
        return _error()
    return _consent_page(methods, auth, client_name, ticket)


def _read_group(name: str) -> list[str]:
    return [
        op.definition.name
        for domain in READ_DOMAINS
        if domain.name == name
        for op in domain
        if op.connected
    ]


def _source_picker(domain: str, namespace: str) -> str:
    if domain not in {"networkle", "rag", "documents"}:
        return ""
    return f"""<details data-source="{domain}" data-indexed="{_label("folder_indexed")}" data-basic="{_label("folder_basic")}" data-space="{escape(namespace)}" data-readonly="{_label("bank_readonly")}">
<summary>{_label("pick_" + domain)}</summary>
<input hidden type="search" autocomplete="off" aria-label="{_label("source_filter")}" placeholder="{_label("source_filter")}">
<div data-list></div><small role="status" data-loading="{_label("source_loading")}" data-empty="{_label("source_empty")}" data-error="{_label("source_error")}"></small>
<button type="button" hidden data-next>{_label("source_load")}</button></details>"""


def _consent_page(
    methods: list[CapabilityDefinition], auth: Authorization, client_name: str, ticket: str
) -> HTMLResponse:
    limits = "".join(
        (
            f'<div data-limit-for="{escape(domain.name)}"><label>{_label(domain.target.label_key or domain.target.field)}'
            f'<input type="text" name="target.{escape(domain.name)}" maxlength="1024" autocomplete="off"></label>'
            f'{_source_picker(domain.name, auth.namespace)}</div>'
        )
        for domain in READ_DOMAINS
        if domain.target is not None and not domain.target.partition_field
    )
    picker = ""
    if "flows.run_assistant" in auth.contracts:
        picker = f"""<details class="assistants" data-conflict="{_label("assistant_conflict")}" data-limit="{ASSISTANT_LIMIT}" data-space="{escape(auth.namespace)}">
<summary>{_label("assistant_choices")}</summary>
<small>{_label("assistant_pin", limit=str(ASSISTANT_LIMIT))}</small>
<div data-options></div><small role="status" data-info data-empty="{_label("assistant_empty")}" data-error="{_label("assistant_error")}"></small>
<button type="button" data-load>{_label("assistant_more")}</button></details>"""
    checks: dict[str, list[str]] = {}
    for item in methods:
        key = item.require_tool_id()
        title = t("agent_access." + key)
        if title == "agent_access." + key:
            title = item.title
        domain_name = item.sdk_namespace or ""
        checks.setdefault(domain_name, []).append(
            f'<div class="permission" data-inventory="{escape(_INVENTORIES.get(item.name, ""))}"><label><input type="checkbox" name="methods" value="{escape(item.name)}">'
            + f"<span>{escape(title)}<small>{escape(item.name)}</small></span></label>"
            + f'<button name="only" value="{escape(item.name)}" aria-label="{_label("only_label", action=title)}">{_label("only")}</button></div>'
        )
    presets = "".join(
        f'<button type="button" aria-pressed="false" data-preset="{" ".join(op.name for op in kit)}">{_label(key)}</button>'
        for key, kit in read_kits().items()
        if all(op.name in auth.contracts for op in kit)
    )
    groups: list[str] = []
    scopes: list[str] = []
    for name, rows in checks.items():
        label = _label("domain_" + name)
        shortcut = ""
        if len(_read_group(name)) > 1:
            shortcut = f'<button name="read_group" value="{escape(name)}" aria-label="{_label("read_service", service=label)}">{_label("read_only")}</button>'
        limit = ""
        target = next(domain.target for domain in READ_DOMAINS if domain.name == name)
        if target:
            empty = _label("collection_required" if target.partition_field else "all_visible")
            scopes.append(
                f'<div hidden data-scope="{escape(name)}" data-empty="{empty}"><dt>{label}</dt><dd></dd></div>'
            )
        if target and target.partition_field:
            limit = (
                f'<label>{_label(target.label_key or target.field)}'
                f'<input type="text" name="target.{escape(name)}" maxlength="256" pattern="[\\p{{L}}\\p{{N}}_\\-]+" autocomplete="off"></label>'
                f'{_source_picker(name, auth.namespace)}'
                f'<label>{_label(target.partition_field)}'
                f'<input type="text" name="partition.{escape(name)}" maxlength="256" pattern="[\\p{{L}}\\p{{N}}_\\-]+" autocomplete="off"></label>'
                f'<small>{_label("collection_hint")}</small>'
            )
        groups.append(
            f"<section{' data-bound' if limit else ''}><header><h2>{label}</h2>{shortcut}</header>{limit}{''.join(rows)}</section>"
        )
    return _page(f"""<h1>{_label("question")} <bdi>{escape(client_name)}</bdi>?</h1>
<p>{_label("hosted_warning" if auth.redirect_uri in HOSTED else "warning")}</p>
<small>{_label("return")} {escape(auth.redirect_uri)}</small>
<form action="{OAUTH_PATH}/consent" method="post" novalidate><button type="submit" hidden disabled></button><input type="hidden" name="ticket" value="{ticket}">
<p>{_label("policy")} {_label("namespace")} <bdi>{escape(auth.namespace)}</bdi>. {_label("scope")}</p>
<h2>{_label("kits")}</h2><small>{_label("kits_hint")}</small>
<input type="search" id="kit-query" aria-label="{_label("kit_query")}" placeholder="{_label("kit_sample")}" autocomplete="off">
<div class="presets" id="kits">{presets}<button hidden id="kit-more" aria-controls="kits" type="button" aria-expanded="false" data-less="{_label("kit_less")}" data-all="{_label("kit_more")}"></button></div>
<small hidden id="kit-none" role="status">{_label("kit_none")}</small>
<dl class="scopes">{"".join(scopes)}</dl>
<details><summary>{_label("narrow")}</summary>
<small>{_label("explain")}</small>{limits}
<button hidden type="button" id="show-limits">{_label("all_limits")}</button></details>
{picker}
<div class="choices">{"".join(groups)}</div>
<small>{_label("read")} <a href="{OAUTH_PATH}/connections" target="_blank" rel="noreferrer">{_label("portal")}</a>.</small>
<footer><small aria-live="polite">{_label("selected")} <span id="count">0</span></small><button name="decision" value="deny">{_label("cancel")}</button><button name="decision" value="allow">{_label("allow")}</button></footer></form>""")


@router.post(OAUTH_PATH + "/consent")
async def consent(request: Request, di: Di) -> Response:
    if not _session(request):
        return Response(status_code=403)
    scope = await require_company_viewer(di.authz_service)
    try:
        issuer = mcp_issuer(request)
        if request.headers.get("origin") != issuer:
            return Response(status_code=403)
        fields = await _form(request)
        if len(fields.keys() & {"only", "read_group", "decision"}) != 1:
            return _error()
        if "read_group" in fields:
            choices = _read_group(fields["read_group"][0])
            if not choices:
                return _error()
        elif "only" in fields:
            if not fields["only"][0]:
                return _error()
            choices = fields["only"]
        elif fields.get("decision") == ["allow"] and fields.get("methods"):
            choices = fields["methods"]
        elif fields.get("decision") == ["deny"]:
            choices = []
        else:
            return _error()
        targets: dict[str, str] = {}
        for domain in READ_DOMAINS:
            if domain.target is None:
                continue
            raw = fields.get("target." + domain.name, [""])[0].strip()
            if not any(name.startswith(domain.name + ".") for name in choices):
                continue
            if domain.target.partition_field:
                part = fields.get("partition." + domain.name, [""])[0]
                targets[domain.name] = domain.target.parse(raw) + "/" + domain.target.parse(part)
            elif raw:
                targets[domain.name] = domain.target.parse(raw)
            else:
                continue
            choices = [name for name in choices if _INVENTORIES.get(name) != domain.name]
        assistants: list[AssistantBinding] = []
        if "flows.run_assistant" in choices:
            if "assistant_version" in fields:
                return _error()
            assistants = [AssistantBinding.model_validate_json(raw) for raw in fields.get("assistant", [])]
        auth, code = await di.mcp_access.consent(
            fields["ticket"][0],
            issuer=issuer,
            company_id=scope.company_id,
            user_id=scope.user_id,
            selected=choices,
            propose=any(method.name in choices for method in review_definitions()),
            targets=targets,
            assistants=assistants,
        )
    except ValueError, KeyError:
        return _error()
    params = {"state": auth.state, "iss": issuer}
    if code:
        params["code"] = code
    else:
        params["error"] = "access_denied"
    return RedirectResponse(
        auth.redirect_uri + "?" + urlencode(params), status_code=303, headers=_PRIVATE
    )


@router.post(OAUTH_PATH + "/token")
async def token(request: Request, di: Di) -> Response:
    try:
        issuer = mcp_issuer(request)
        fields = await _form(request)
        requested_scope = _requested_scope(fields["scope"][0]) if "scope" in fields else None
        if fields["resource"] != [issuer + RESOURCE_PATH]:
            return _error("invalid_target")
        client_id = fields["client_id"][0]
        if fields["grant_type"] == ["authorization_code"]:
            data = await di.mcp_access.exchange(
                issuer=issuer,
                client_id=client_id,
                code=fields["code"][0],
                verifier=fields["code_verifier"][0],
                redirect=fields["redirect_uri"][0],
                scope=requested_scope,
            )
        elif fields["grant_type"] == ["refresh_token"]:
            data = await di.mcp_access.refresh(
                issuer=issuer,
                client_id=client_id,
                refresh_token=fields["refresh_token"][0],
                scope=requested_scope,
            )
        else:
            return _error("unsupported_grant_type")
    except ValueError, KeyError:
        return _error("invalid_grant")
    return JSONResponse(data, headers=_PRIVATE)


@router.post(OAUTH_PATH + "/revoke")
async def revoke(request: Request, di: Di) -> Response:
    try:
        fields = await _form(request)
        await di.mcp_access.revoke(mcp_issuer(request), fields["client_id"][0], fields["token"][0])
    except ValueError, KeyError:
        return _error()
    return Response(status_code=200, headers=_PRIVATE)


@router.api_route(REVIEW_PATH + "{proposal}", methods=["GET", "POST"])
async def review(request: Request, proposal: str, di: Di) -> Response:
    if (
        not _session(request)
        or not request.cookies.get("auth_token")
        or "authorization" in request.headers
    ):
        return Response(status_code=403)
    _ = await require_company_viewer(di.authz_service)
    issuer = mcp_issuer(request)
    path = review_path(proposal, require_context().active_namespace)
    try:
        if request.method == "POST":
            if request.headers.get("origin") != issuer:
                return Response(status_code=403)
            form = await _form(request)
            if set(form) != {"version", "decision"} or form["decision"] not in (
                ["approve"],
                ["reject"],
            ):
                return _error()
            _ = await di.action_reviews.decide(
                issuer, proposal, form["version"][0], approve=form["decision"] == ["approve"]
            )
            return RedirectResponse(path, status_code=303, headers=_PRIVATE)
        action = await di.action_reviews.inspect(issuer, proposal)
        client = await di.mcp_access.client(issuer, str(action.target["client_id"]))
    except ValueError, PermissionError:
        response = _page(f"<h1>{_label('expired')}</h1>")
        response.status_code = 410
        return response
    except ServiceClientError as exc:
        if exc.status_code in {403, 404, 410}:
            response = _page(f"<h1>{_label('expired')}</h1>")
            response.status_code = 410
            return response
        if exc.status_code == 409:
            response = _page(f"<h1>{_label('changed')}</h1><p>{_label('read_again')}</p>")
            response.status_code = 409
            return response
        response = _page(f"<h1>{_label('failed')}</h1>")
        response.status_code = 503
        return response
    key = action.operation.replace(".", "_")
    body = action.preview.get("live_body")
    if body is None:
        body = action.payload[str(action.preview["body_field"])]
    details = "".join(
        f"<small>{_label('review_' + name)} <bdi>{escape(str(value))}</bdi></small>"
        for name, value in action.preview.items()
        if name not in {"subject", "body_field", "previous", "live_body", "preview_digest"}
    )
    if "previous" in action.preview:
        details += (
            f'<h3>{_label("previous")}</h3><pre>{escape(str(action.preview["previous"]))}</pre>'
            f'<h3>{_label("replacement")}</h3>'
        )
    content = f"""<h1>{_label(key + "_" + action.status)}</h1>
<small><bdi>{escape(client.display_name)}</bdi> · {_label("namespace")} <bdi>{escape(str(action.target["namespace"]))}</bdi></small>
<p>{_label(key + "_audience")}</p>
<article><h2><bdi>{escape(str(action.preview["subject"]))}</bdi></h2>
{details}<pre>{escape(str(body))}</pre></article>"""
    if action.status == "previewed":
        content += f"""<small>{_label("duration", minutes=str(REVIEW_SECONDS // 60))}</small>
<form method="post" action="{escape(path)}">
<input type="hidden" name="version" value="{escape(action.action_id)}">
<footer><button name="decision" value="reject">{_label("reject")}</button>
<button name="decision" value="approve">{_label(key + "_publish")}</button></footer></form>"""
    return _page(content)
