"""
Минимальная HTML-страница ошибок доступа к компании по Host/subdomain (без SPA).
Тема: localStorage platform:core:theme, иначе prefers-color-scheme, иначе dark.
"""

import html

from fastapi.responses import HTMLResponse

from core.frontend.standalone import STANDALONE_CONTROLS
from core.i18n import t
from core.models.i18n_models import Language
from core.types import JsonValue
from core.utils.time import utcnow


def build_company_access_error_html(
    status_code: int,
    message: str,
    platform_name: str,
    *,
    notice_language: Language | None = None,
) -> str:
    """message — отображаемый текст, уже безопасно не считаем (экранируем)."""
    safe_message = html.escape(message, quote=True)
    safe_platform_name = html.escape(platform_name, quote=True)
    year = utcnow().year
    language = notice_language.value if notice_language else "ru"
    title = "Доступ ограничен"
    help_text = '<p class="en">If you need access, ask your organization administrator. / Если нужен доступ, обратитесь к администратору организации.</p>'
    if notice_language:
        def label(key: str) -> str:
            return html.escape(t(f"access_notice.{key}", notice_language), quote=True)

        title = label("title")
        help_text = f"""
        <section>
          <h2>{label("archive")}</h2>
          <p>{label("description")}</p>
          <a class="btn download" href="/frontend/api/companies/documents?limit=50" download>{label("download")}</a>
        </section>
        <a class="support" href="/support">{label("support")}</a>"""
    return f"""<!DOCTYPE html>
<html lang="{language}">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{title}</title>
  <script>
  (function() {{
    var t = null;
    try {{ t = localStorage.getItem('platform:core:theme'); }} catch (e) {{}}
    var m;
    if (t === 'light' || t === 'dark') {{
      m = t;
    }} else if (window.matchMedia('(prefers-color-scheme: light)').matches) {{
      m = 'light';
    }} else {{
      m = 'dark';
    }}
    if (m !== 'light' && m !== 'dark') m = 'dark';
    document.documentElement.setAttribute('data-theme', m);
  }})();
  </script>
  <style>
  {STANDALONE_CONTROLS}
  :root, [data-theme="dark"] {{
    --page-bg: #0a0a0c;
    --page-text: #e8e8ef;
    --page-muted: #9a9aaa;
  }}
  [data-theme="light"] {{
    --page-bg: #f5f5f7;
    --page-text: #1a1a1e;
    --page-muted: #5a5a66;
  }}
  body {{
    margin: 0;
    min-height: 100vh;
    display: flex;
    align-items: center;
    justify-content: center;
    font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
    background: var(--page-bg);
    color: var(--page-text);
  }}
  .box {{
    max-width: 28rem;
    padding: 1.5rem 1.25rem;
    line-height: 1.5;
  }}
  h1 {{ font-size: clamp(1.5rem, 5vw, 2rem); letter-spacing: -.03em; line-height: 1.15; margin: 0 0 1rem; text-wrap: balance; }}
  h2 {{ font-size: 1.05rem; line-height: 1.3; margin: 0 0 .5rem; }}
  section {{ margin: 1.5rem 0 .75rem; border-radius: var(--radius-lg, 16px); background: color-mix(in srgb, currentColor 6%, transparent); padding: 1rem; }}
  section p {{ font-size: .925rem; color: var(--page-muted); }}
  a {{ color: inherit; display: block; padding: .8rem .5rem; text-align: center; font-weight: 600; font-size: .95rem; text-underline-offset: .22em; }}
  .download {{ width: 100%; padding-block: .5rem; background: var(--page-text); color: var(--page-bg); margin-top: 1rem; text-decoration: none; }}
  a:focus-visible {{ outline: 3px solid #8277ef; outline-offset: 3px; }}
  .code {{
    font-size: 0.75rem;
    color: var(--page-muted);
    margin-bottom: 0.75rem;
  }}
  p {{ margin: 0 0 0.5rem; }}
  .en {{ margin-top: 1rem; font-size: 0.9rem; color: var(--page-muted); }}
  .footer {{ margin-top: 2rem; font-size: 0.7rem; color: var(--page-muted); }}
  </style>
</head>
<body>
  <main class="box">
    <div class="code">{safe_platform_name} &middot; HTTP {status_code}</div>
    <h1>{title}</h1>
    <p>{safe_message}</p>
    {help_text}
    <p class="footer">{safe_platform_name} &middot; {year}</p>
  </main>
</body>
</html>
"""


def build_company_access_error_response(
    status_code: int,
    message: str,
    platform_name: str,
    *,
    notice_language: Language | None = None,
) -> HTMLResponse:
    return HTMLResponse(
        content=build_company_access_error_html(status_code, message, platform_name, notice_language=notice_language),
        status_code=status_code,
        headers={"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex"},
    )


def http_exception_detail_to_str(detail: JsonValue) -> str:
    if isinstance(detail, str):
        return detail
    return str(detail)
