"""Постобработка DSD-снапшота публичной страницы перед отдачей краулеру и пользователю.

Снапшот рендерится по canonical origin, поэтому absolute-URL уже верные;
постобработка выставляет canonical/robots/og-теги, hreflang-альтернативы,
JSON-LD граф страницы и корректный robots. Для en-локали root-relative
ссылки на публичные страницы получают префикс ``/en``.
"""

from __future__ import annotations

import re
from html import escape

from apps.frontend.seo.ld_json import product_document_meta, render_ld_script
from apps.frontend.seo.pages import (
    PUBLIC_PAGE_PATHS,
    PublicPage,
    SeoLocale,
    page_url,
    preview_path,
)
from core.config.models import PlatformBrandConfig

_INDEX_ROBOTS = "index,follow,max-image-preview:large,max-snippet:-1,max-video-preview:-1"

_HTML_LANG_RE = re.compile(r'(<html[^>]*\blang=")[^"]*(")', re.IGNORECASE)
_CANONICAL_RE = re.compile(r'(<link[^>]*\brel="canonical"[^>]*\bhref=")[^"]*(")', re.IGNORECASE)
_ROBOTS_RE = re.compile(r'(<meta[^>]*\bname="robots"[^>]*\bcontent=")[^"]*(")', re.IGNORECASE)
_OG_URL_RE = re.compile(r'(<meta[^>]*\bproperty="og:url"[^>]*\bcontent=")[^"]*(")', re.IGNORECASE)
_OG_IMAGE_RE = re.compile(
    r'(<meta[^>]*\bproperty="og:image"[^>]*\bcontent=")[^"]*(")', re.IGNORECASE
)
_META_NAME_IMG_RE = re.compile(
    r'(<meta[^>]*\bname="twitter:image"[^>]*\bcontent=")[^"]*(")', re.IGNORECASE
)
_OG_LOCALE_RE = re.compile(
    r'(<meta[^>]*\bproperty="og:locale"[^>]*\bcontent=")[^"]*(")', re.IGNORECASE
)
_TITLE_RE = re.compile(r"<title>[^<]*</title>", re.IGNORECASE)
_DESCRIPTION_RE = re.compile(
    r'(<meta[^>]*\bname="description"[^>]*\bcontent=")[^"]*(")', re.IGNORECASE
)
_OG_TITLE_RE = re.compile(
    r'(<meta[^>]*\bproperty="og:title"[^>]*\bcontent=")[^"]*(")', re.IGNORECASE
)
_OG_DESCRIPTION_RE = re.compile(
    r'(<meta[^>]*\bproperty="og:description"[^>]*\bcontent=")[^"]*(")', re.IGNORECASE
)
_TWITTER_TITLE_RE = re.compile(
    r'(<meta[^>]*\bname="twitter:title"[^>]*\bcontent=")[^"]*(")', re.IGNORECASE
)
_TWITTER_DESCRIPTION_RE = re.compile(
    r'(<meta[^>]*\bname="twitter:description"[^>]*\bcontent=")[^"]*(")', re.IGNORECASE
)
_EXISTING_LD_RE = re.compile(
    r'<script[^>]*type="application/ld\+json"[^>]*>.*?</script>', re.IGNORECASE | re.DOTALL
)
_EXISTING_HREFLANG_RE = re.compile(r'<link[^>]*\bhreflang="[^"]*"[^>]*/?>', re.IGNORECASE)
_HEAD_CLOSE_RE = re.compile(r"</head>", re.IGNORECASE)
# href публичной страницы: root-relative и canonical-absolute, с опциональным
# подпутём (/blog/<slug>) и суффиксом ?query/#anchor.
_HREF_PUBLIC_RE_TEMPLATE = r'href="({base})?(/{path}(?:/[^"#?]*)?)([#?"])'
_HREF_ROOT_RE = re.compile(r'href="/([#?"])')


def _set(pattern: re.Pattern[str], html: str, value: str) -> str:
    return pattern.sub(lambda m: m.group(1) + value + m.group(2), html, count=1)


def _set_or_inject(
    pattern: re.Pattern[str], html: str, value: str, tag: str, injections: list[str]
) -> str:
    """Переписать существующий meta-тег или поставить его в head-инъекции.

    Продуктовая мета владеется сервером: если SPA не успел дорисовать og:* —
    тег обязан появиться из postprocess, а не пропасть из снапшота.
    """
    if pattern.search(html):
        return _set(pattern, html, value)
    injections.append(tag)
    return html


def _set_title(html: str, title: str | None) -> str:
    """Первый ``<title>`` → заданный текст, остальные удаляются.

    В снапшоте встречается пара тегов (шаблонный + записанный SPA через
    ``document.title``) — документ с одним title и без дублей.
    """
    seen = False

    def _repl(_match: re.Match[str]) -> str:
        nonlocal seen
        if seen:
            return ""
        seen = True
        return _match[0] if title is None else f"<title>{title}</title>"

    result = _TITLE_RE.sub(_repl, html)
    if not seen and title is not None:
        return result + f"<title>{title}</title>"
    return result



def _en_href(match: re.Match[str]) -> str:
    """``href="/x"``/``href="<seo_base_url>/x"`` → ``href="<origin>/en/x"``."""
    origin = match.group(1)
    return f'href="{origin if origin is not None else ""}/en{match.group(2)}{match.group(3)}'


def _rewrite_en_hrefs(html: str, seo_base_url: str) -> str:
    """Публичные href → ``/en``-локаль в en-снапшоте.

    Покрывает root-relative (``/products/rag``), canonical-absolute
    (``<seo_base_url>/products/rag``), подпути (``/blog/<slug>``) и
    суффиксы ``?query``/``#anchor``.
    """
    paths = sorted(PUBLIC_PAGE_PATHS - {""}, key=len, reverse=True)
    base = re.escape(seo_base_url)
    for path in paths:
        html = re.sub(
            _HREF_PUBLIC_RE_TEMPLATE.format(base=base, path=re.escape(path)),
            _en_href,
            html,
        )
    html = _HREF_ROOT_RE.sub(r'href="/en\1', html)
    return html


def postprocess_snapshot(
    html: str,
    *,
    page: PublicPage,
    locale: SeoLocale,
    brand: PlatformBrandConfig,
    seo_base_url: str,
) -> str:
    """Отрендеренный DSD-HTML → канонический индексируемый документ."""
    canonical = page_url(seo_base_url, page.path, locale)
    out, body = _HEAD_CLOSE_RE.split(html, maxsplit=1)
    # Chromium может сериализовать только содержимое корневого элемента.
    if not re.search(r"<html\b", out, re.I):
        out = re.sub(r"<head\b", f'<html lang="{locale}">\n<head', out, count=1, flags=re.I)
    elif _HTML_LANG_RE.search(out):
        out = _set(_HTML_LANG_RE, out, locale)
    else:
        out = re.sub(r"<html\b", f'<html lang="{locale}"', out, count=1, flags=re.I)
    if not re.search(r"</html>", body, re.I):
        body += "</html>"
    out = _set(_CANONICAL_RE, out, canonical)
    out = _set(_ROBOTS_RE, out, _INDEX_ROBOTS)
    out = _set(_OG_LOCALE_RE, out, "en_US" if locale == "en" else "ru_RU")
    out = _set(_OG_URL_RE, out, canonical)
    og_image = seo_base_url + preview_path(page.path, locale)
    out = _set(_OG_IMAGE_RE, out, og_image)
    out = _set(_META_NAME_IMG_RE, out, og_image)

    head_injections: list[str] = []

    # Продуктовая страница: SPA синкает meta после загрузки i18n-бандла и в
    # снапшот запечатывался сырой i18n-ключ — title/description/og/twitter
    # владеются сервером: отсутствующие в снапшоте теги инжектятся в head.
    if page.kind in ("product", "solution"):
        title, description = product_document_meta(page, brand, locale)
        doc_title, doc_description = escape(title), escape(description)
        out = _set_title(out, doc_title)
        out = _set_or_inject(
            _OG_TITLE_RE, out, doc_title,
            f'<meta property="og:title" content="{doc_title}">', head_injections,
        )
        out = _set_or_inject(
            _TWITTER_TITLE_RE, out, doc_title,
            f'<meta name="twitter:title" content="{doc_title}">', head_injections,
        )
        out = _set_or_inject(
            _DESCRIPTION_RE, out, doc_description,
            f'<meta name="description" content="{doc_description}">', head_injections,
        )
        out = _set_or_inject(
            _OG_DESCRIPTION_RE, out, doc_description,
            f'<meta property="og:description" content="{doc_description}">', head_injections,
        )
        out = _set_or_inject(
            _TWITTER_DESCRIPTION_RE, out, doc_description,
            f'<meta name="twitter:description" content="{doc_description}">', head_injections,
        )

    else:
        out = _set_title(out, None)
    out = _EXISTING_LD_RE.sub("", out)
    out = _EXISTING_HREFLANG_RE.sub("", out)

    ru_url = page_url(seo_base_url, page.path, "ru")
    en_url = page_url(seo_base_url, page.path, "en")
    head_injections.append(f'<link rel="alternate" hreflang="ru" href="{ru_url}"/>')
    head_injections.append(f'<link rel="alternate" hreflang="en" href="{en_url}"/>')
    head_injections.append(f'<link rel="alternate" hreflang="x-default" href="{ru_url}"/>')
    ld_script = render_ld_script(page, brand=brand, seo_base_url=seo_base_url, locale=locale)
    if ld_script:
        head_injections.append(ld_script)
    if locale == "en":
        body = _rewrite_en_hrefs(body, seo_base_url)
    return out.rstrip() + "\n" + "\n".join(head_injections) + "\n</head>" + body
