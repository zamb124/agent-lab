"""
HTML для ошибок универсального OAuth callback (навигация браузера).

Ветка HTML: Sec-Fetch-Dest: document и/или Accept с text/html (прокси без Fetch Metadata).
"""

from __future__ import annotations

import html as html_module
from typing import TypedDict

from starlette.requests import Request

from core.app_state import get_request_correlation_ids
from core.integrations.guided_integration_error import (
    GuidedIntegrationError,
    OAuthErrorLocale,
)


class OAuthErrorCorrelation(TypedDict, total=False):
    request_id: str
    trace_id: str
    service: str


def oauth_callback_prefers_html_response(request: Request) -> bool:
    """
    Ответ с человекочитаемой HTML-страницей вместо JSON для ошибок callback.

    Условия:
    - Sec-Fetch-Dest: document (Fetch Metadata в Chromium), или
    - Accept содержит text/html / application/xhtml+xml и первый тип не только application/json.

    JSON остаётся для явного Accept: application/json и для */* (httpx2/pytest, curl по умолчанию).
    """
    raw = request.headers.get("sec-fetch-dest")
    if isinstance(raw, str) and raw.strip().lower() == "document":
        return True
    accept = request.headers.get("accept")
    if not isinstance(accept, str) or not accept.strip():
        return False
    lowered = accept.strip().lower()
    primary = lowered.split(",", maxsplit=1)[0].strip()
    if primary.partition(";")[0].strip() == "application/json":
        return False
    return "text/html" in lowered or "application/xhtml+xml" in lowered


def _oauth_locale_from_accept_language_weighted(accept_language: str) -> OAuthErrorLocale:
    """
    ru vs en по RFC‑шному порядку тегов и качества q= (не только «первый тег в списке»).
    Иные языки не назначают локаль; если ни ru, ни en не указаны — ru по умолчанию платформы.
    """
    ru_q = 0.0
    en_q = 0.0
    for part in accept_language.split(","):
        chunk = part.strip()
        if not chunk:
            continue
        tag_segment = chunk.split(";", 1)
        tag_raw = tag_segment[0].strip().lower()
        q_val = 1.0
        if len(tag_segment) > 1:
            for param in tag_segment[1].split(";"):
                param_stripped = param.strip()
                if param_stripped.lower().startswith("q="):
                    try:
                        q_val = float(param_stripped[2:].strip())
                    except ValueError:
                        q_val = 0.0
                    break
        primary = tag_raw.split("-", maxsplit=1)[0]
        if primary == "ru":
            ru_q = max(ru_q, q_val)
        elif primary == "en":
            en_q = max(en_q, q_val)
    if ru_q == 0.0 and en_q == 0.0:
        return "ru"
    if en_q > ru_q:
        return "en"
    return "ru"


def resolve_oauth_integration_locale(
    accept_language: str | None,
    *,
    language_cookie: str | None = None,
) -> OAuthErrorLocale:
    """
    Локаль страницы ошибки OAuth: совпадает с выбором в SPA.

    Приоритет: cookie ``language`` (ru/en), затем Accept-Language с учётом q=, иначе ru.
    """
    raw_cookie = (language_cookie or "").strip().lower()
    if raw_cookie == "ru":
        return "ru"
    if raw_cookie == "en":
        return "en"
    if not isinstance(accept_language, str) or not accept_language.strip():
        return "ru"
    return _oauth_locale_from_accept_language_weighted(accept_language.strip())


def build_integration_oauth_error_html(
    exc: GuidedIntegrationError,
    *,
    locale: OAuthErrorLocale,
    correlation: OAuthErrorCorrelation | None = None,
) -> str:
    title = html_module.escape(exc.title_for_locale(locale))
    message = html_module.escape(exc.message_for_locale(locale))
    steps = [
        html_module.escape(step) for step in exc.steps_for_locale(locale)
    ]
    corr_id = correlation or {}

    buttons: list[str] = []
    for link in exc.links:
        href = html_module.escape(link.href, quote=True)
        label = html_module.escape(
            link.label_en if locale == "en" else link.label_ru,
        )
        buttons.append(
            f'<p><a class="btn" href="{href}">{label}</a></p>',
        )

    steps_html = ""
    if steps:
        items = "".join(f"<li>{s}</li>" for s in steps)
        steps_html = f"<ul class=\"steps\">{items}</ul>"

    meta_lines: list[str] = []
    rid = corr_id.get("request_id")
    tid = corr_id.get("trace_id")
    svc = corr_id.get("service")
    if isinstance(rid, str) and rid.strip():
        meta_lines.append(html_module.escape(f"request_id: {rid.strip()}"))
    if isinstance(tid, str) and tid.strip():
        meta_lines.append(html_module.escape(f"trace_id: {tid.strip()}"))
    if isinstance(svc, str) and svc.strip():
        meta_lines.append(html_module.escape(f"service: {svc.strip()}"))

    footer = ""
    if meta_lines:
        inner = "".join(f"<div class=\"mono\">{line}</div>" for line in meta_lines)
        footer = f'<div class=\"meta\">{inner}</div>'

    css = """body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#16213e;color:#eaeaea;margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px}
.panel{max-width:560px;text-align:center}
h1{font-size:1.35rem;font-weight:600;margin:0 0 12px}
p.lead{font-size:1rem;line-height:1.5;margin:0 0 16px;color:rgba(234,234,234,.92)}
.steps{text-align:left;margin:16px auto 24px;padding-left:1.25rem;max-width:480px;line-height:1.45}
.steps li{margin:6px 0}
a.btn{display:inline-block;padding:10px 20px;background:#533483;color:#fff;text-decoration:none;border-radius:var(--control-radius, 10px);font-weight:500}
a.btn:focus,a.btn:hover{background:#7b53a8}
.meta{margin-top:28px;text-align:center;font-size:12px;color:rgba(234,234,234,.55)}
.mono{font-family:ui-monospace,monospace;margin:4px 0}"""

    return f"""<!DOCTYPE html>
<html lang="{locale}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>{css}</style>
</head>
<body>
<div class="panel">
<h1>{title}</h1>
<p class="lead">{message}</p>
{steps_html}
{''.join(buttons)}
{footer}
</div>
</body>
</html>"""


def oauth_error_correlation_ids(request: Request) -> OAuthErrorCorrelation:
    out: OAuthErrorCorrelation = {}
    correlation = get_request_correlation_ids(request)
    if correlation is not None:
        out["request_id"] = correlation.request_id
        out["trace_id"] = correlation.trace_id
    path = request.url.path.strip("/")
    if path:
        first = path.split("/", 1)[0]
        if first.strip():
            out["service"] = first.strip()
    return out


def build_integration_oauth_simple_error_html(
    message: str,
    *,
    locale: OAuthErrorLocale,
    correlation: OAuthErrorCorrelation | None = None,
) -> str:
    """Минимальная страница для ValueError в complete_oauth без структуры guided."""
    if not message:
        raise ValueError('build_integration_oauth_simple_error_html: message is required')
    title_html = html_module.escape(
        "Connection failed" if locale == "en" else "Ошибка подключения",
    )
    message_html = html_module.escape(message)
    corr_id = correlation or {}

    meta_lines: list[str] = []
    rid = corr_id.get("request_id")
    tid = corr_id.get("trace_id")
    svc = corr_id.get("service")
    if isinstance(rid, str) and rid.strip():
        meta_lines.append(html_module.escape(f"request_id: {rid.strip()}"))
    if isinstance(tid, str) and tid.strip():
        meta_lines.append(html_module.escape(f"trace_id: {tid.strip()}"))
    if isinstance(svc, str) and svc.strip():
        meta_lines.append(html_module.escape(f"service: {svc.strip()}"))

    footer = ""
    if meta_lines:
        inner = "".join(f"<div class=\"mono\">{line}</div>" for line in meta_lines)
        footer = f"<div class=\"meta\">{inner}</div>"

    css = """body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#16213e;color:#eaeaea;margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px}
.panel{max-width:560px;text-align:center}
h1{font-size:1.35rem;font-weight:600;margin:0 0 12px}
p.lead{font-size:1rem;line-height:1.5;margin:0 0 16px;color:rgba(234,234,234,.92)}
.meta{margin-top:28px;text-align:center;font-size:12px;color:rgba(234,234,234,.55)}
.mono{font-family:ui-monospace,monospace;margin:4px 0}"""

    return f"""<!DOCTYPE html>
<html lang="{locale}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title_html}</title>
<style>{css}</style>
</head>
<body>
<div class="panel">
<h1>{title_html}</h1>
<p class="lead">{message_html}</p>
{footer}
</div>
</body>
</html>"""
