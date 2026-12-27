"""SEO smoke-чеклист: публичная поверхность после деплоя.

Проверяет по живому базовому URL (по умолчанию canonical origin из conf.json):
- robots.txt: 200, sitemap-директива, allow публичного, disallow приватного;
- sitemap.xml: sitemapindex с дочерними картами; дочерние карты отдаются;
- llms.txt: 200, ссылки на документацию;
- маркетинговые страницы (все PUBLIC_PAGES × RU + /en): 200, text/html,
  канонический <link canonical> на primary-домен, meta robots index,
  контент снапшота (не пустая оболочка);
- блог: /blog/feed.xml 200, первый пост 200 и содержит Article JSON-LD;
- приватные маршруты: X-Robots-Tag noindex или meta robots noindex;
- документация: /documentation/ 200, sitemap docs, llms.txt docs, .md зеркало;
- зеркала ``platform_brands`` (кроме dev-брендов): canonical на primary-домен.

Финальная строка — машинная ``{"message": "seo.smoke_ok|seo.smoke_failed"}``:
CronJob ``seo-synth`` (helm, */15м) пишет её в stdout → Loki → алерт
``seo-synth-failures``. Домен и зеркала — из ``scripts.seo.seo_config``.

Запуск:
    uv run python -m scripts.seo.seo_smoke                      # прод
    uv run python -m scripts.seo.seo_smoke --base http://localhost:8002
    uv run python -m scripts.seo.seo_smoke --host-header linnex.io --base http://127.0.0.1:8002
"""

from __future__ import annotations

import argparse
import concurrent.futures
import dataclasses
import json
import re
import sys

import httpx2

from apps.frontend.config import get_frontend_settings
from apps.frontend.seo.pages import PUBLIC_PAGES, SEO_LOCALES, localized_marketing_path
from apps.frontend.seo.validate_page import page_errors
from core.identity.mcp_clients import (
    AI_CATALOG_PATH,
    PLUGIN_REPOSITORY,
    REGISTRY_NAME,
    REGISTRY_URL,
    RESOURCE_PATH,
    SERVER_CARD_PATH,
)
from core.types import parse_json_object
from scripts.seo.seo_config import primary_platform_domain, public_mirror_domains, seo_base_url

# Страницы из реестра на холодном кэше ждут DSD-рендер через browser-сервис
# (Playwright + wait_selector): десятки секунд на страницу после выката.
# Страничные проверки идут параллельно с запросным таймаутом рендера;
# статические эндпоинты (robots/sitemap/feed/docs) — быстрый таймаут.
_PAGE_TIMEOUT = 90.0
_PAGE_WORKERS = 8

# Сырой i18n-ключ в head: `rag.meta_title | Linnex` — симптом записи
# document.meta до загрузки бандла. Человеческие тайтлы так не начинаются.
_RAW_I18N_KEY_RE = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+(\s|$)")
_TITLE_RE = re.compile(r"<title>([^<]*)</title>")
_DESCRIPTION_RE = re.compile(r'<meta[^>]*\bname="description"[^>]*\bcontent="([^"]*)"')


class Check:
    def __init__(self) -> None:
        self.failed: int = 0
        self.passed: int = 0

    def ok(self, name: str, detail: str = "") -> None:
        self.passed += 1
        print(f"  OK   {name} {detail}")

    def fail(self, name: str, detail: str = "") -> None:
        self.failed += 1
        print(f"  FAIL {name} {detail}")


def _get(
    client: httpx2.Client, path: str, host_header: str | None, timeout: float | None = None
) -> tuple[int, httpx2.Headers, str]:
    """GET с кастомным Host; сетевая ошибка → ``(0, {}, "")`` — проверка фейлится."""
    headers: dict[str, str] = {}
    if host_header:
        headers["Host"] = host_header
    try:
        response = client.get(path, headers=headers or None, timeout=timeout)
    except httpx2.HTTPError:
        return 0, httpx2.Headers(), ""
    return response.status_code, response.headers, response.text


def check_documentation(
    check: Check, client: httpx2.Client, host_header: str | None,
    *, index: str, llms: str, mcp: bool,
) -> None:
    """Check the indexed pages and catalogs on the configured origin without using any tenant data."""
    base = seo_base_url()
    if mcp:
        links = (
            REGISTRY_URL, PLUGIN_REPOSITORY, f"`{base}{RESOURCE_PATH}`",
            f"({base}{AI_CATALOG_PATH})", f"({base}{SERVER_CARD_PATH})",
        )
        if all(link in llms for link in links):
            check.ok("MCP discovery links")
        else:
            check.fail("MCP discovery links", "missing endpoint, discovery document, registry or plugin repository in llms.txt")

    for locale in SEO_LOCALES:
        root = "/documentation/" if locale == "ru" else f"/documentation/{locale}/"
        path = root + "sitemap.xml"
        status, _, sitemap = _get(client, path, host_header, timeout=12.0)
        if status == 200 and "<lastmod>" in sitemap and f"<loc>{base}{path}</loc>" in index:
            check.ok(path)
        else:
            check.fail(path, f"status={status}, expected lastmod and sitemap index entry")
        if not mcp:
            continue

        for guide in ("mcp/", "memory/mcp/", "mcp-prompts/"):
            path = root + guide
            url = base + path
            status, headers, body = _get(client, path, host_header, timeout=12.0)
            if (
                status == 200 and f"<loc>{url}</loc>" in sitemap and url in llms
                and (
                    ("prompts/list" in body and "prompts/get" in body and "contract_compare" in body)
                    if guide == "mcp-prompts/" else
                    re.search(r">" + re.escape(base + RESOURCE_PATH) + r"\s*</code>", body)
                )
                and f'rel="canonical" href="{url}"' in body
                and 'type="application/ld+json"' in body
                and "noindex" not in headers.get("x-robots-tag", "").lower()
                and not re.search(r'<meta\b(?=[^>]*\bname=["\']robots["\'])[^>]*\bnoindex\b', body, re.I)
            ):
                check.ok(path)
            else:
                check.fail(path, f"status={status}, check sitemap, llms.txt, MCP address, canonical, JSON-LD and robots")

        path = root + "mcp-tools.json"
        status, headers, body = _get(client, path, host_header, timeout=12.0)
        try:
            catalog = parse_json_object(body, path)
        except ValueError:
            check.fail(path, f"status={status}, expected a JSON catalog")
            continue
        if (
            status == 200 and headers.get("content-type", "").split(";")[0] == "application/json"
            and f"({base}{root}mcp/)" in llms and f"({base}{path})" in llms
            and catalog.get("language") == locale and catalog.get("endpoint") == base + RESOURCE_PATH
            and catalog.get("registry") == {"name": REGISTRY_NAME, "url": REGISTRY_URL}
            and catalog.get("pluginRepository") == PLUGIN_REPOSITORY
            and catalog.get("authRequiredForCalls") is True
            and catalog.get("prompts") == {"list": "prompts/list", "get": "prompts/get", "authRequiredForGet": True}
            and all(isinstance(items, list) and items for items in (catalog.get("reads"), catalog.get("kits")))
        ):
            check.ok(path)
        else:
            check.fail(path, f"status={status}, check llms.txt and MCP catalog identity")


@dataclasses.dataclass
class _Args:
    base: str | None = None
    host_header: str | None = None


def main() -> int:
    parser = argparse.ArgumentParser(description="SEO smoke checks")
    _ = parser.add_argument(
        "--base", default=None, help="базовый URL (default — canonical из conf.json)"
    )
    _ = parser.add_argument(
        "--host-header", default=None, help="Host header для проверки на IP/localhost"
    )
    args = parser.parse_args(namespace=_Args())
    base = (args.base if args.base is not None else seo_base_url()).rstrip("/")
    host_header = args.host_header
    canonical_host = primary_platform_domain()
    check = Check()
    client = httpx2.Client(
        base_url=base,
        headers={
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "User-Agent": "seo-smoke/1.0",
        },
        timeout=20.0,
        follow_redirects=True,
    )

    status, _h, body = _get(client, "/robots.txt", host_header)
    if status == 200 and "Sitemap:" in body:
        check.ok("robots.txt", "sitemap directive")
    else:
        check.fail("robots.txt", f"status={status}")
    for marker in ("Disallow: /api/", "Allow: /", "GPTBot", "ClaudeBot"):
        if marker in body:
            check.ok(f"robots {marker}")
        else:
            check.fail(f"robots {marker}")
    if f"Sitemap: https://{canonical_host}/sitemap.xml" in body:
        check.ok("robots sitemap → canonical")
    else:
        check.fail("robots sitemap → canonical", f"sitemap указывает не на {canonical_host}")

    status, _h, index = _get(client, "/sitemap.xml", host_header)
    if status == 200 and "sitemapindex" in index:
        check.ok("sitemap.xml index")
    else:
        check.fail("sitemap.xml index", f"status={status}")
    for child in ("/sitemap-marketing.xml", "/sitemap-blog.xml"):
        status, _h, body = _get(client, child, host_header)
        if status == 200 and "<urlset" in body:
            check.ok(f"sitemap {child}")
        else:
            check.fail(f"sitemap {child}", f"status={status}")

    status, _h, llms = _get(client, "/llms.txt", host_header)
    if status == 200 and "documentation" in llms:
        check.ok("llms.txt")
    else:
        check.fail("llms.txt", f"status={status}")

    # IndexNow: ключ обязан отдаваться как /<key>.txt — без верификации
    # Bing/Yandex отклоняют пуш (403). Читаем из тех же frontend-настроек,
    # что scripts.seo.index_now — расхождение ловится здесь же.
    settings = get_frontend_settings()
    indexnow_key = settings.indexnow_key
    if not indexnow_key:
        check.fail("indexnow key file", "services.frontend.indexnow_key не задан")
    else:
        status, _h, body = _get(client, f"/{indexnow_key}.txt", host_header)
        if status == 200 and body.strip() == indexnow_key:
            check.ok("indexnow key file")
        else:
            check.fail("indexnow key file", f"status={status}")

    # /favicon.ico — конвенция для иконки в выдаче Яндекса/браузеров;
    # SPA-оболочка (text/html) на этом пути = битая раздача.
    status, headers, body = _get(client, "/favicon.ico", host_header)
    if status == 200 and "image" in str(headers.get("content-type", "")):
        check.ok("favicon.ico")
    else:
        check.fail("favicon.ico", f"status={status} ct={headers.get('content-type')}")

    # Все страницы реестра × обе локали: новая PUBLIC_PAGES-запись
    # автоматически попадает в синтетику кластера. Холодный снапшот —
    # живой рендер: страницы фетчатся параллельно, иначе последовательный
    # прогон после выката упирается в дедлайн джобы.
    pages = [
        ("/" + localized, f"{page.kind} {locale} /{page.path}")
        for page in PUBLIC_PAGES
        for locale in SEO_LOCALES
        for localized in (localized_marketing_path(page.path, locale),)
    ]
    with concurrent.futures.ThreadPoolExecutor(max_workers=_PAGE_WORKERS) as pool:
        futures = [
            pool.submit(_get, client, path, host_header, timeout=_PAGE_TIMEOUT)
            for path, _name in pages
        ]
        page_responses = [future.result() for future in futures]
    for (path, name), (status, headers, body) in zip(pages, page_responses, strict=True):
        if status != 200:
            check.fail(f"page {name} {path}", f"status={status}")
            continue
        english = path == "/en" or path.startswith("/en/")
        route = path.removeprefix("/en") if english else path
        for reason in page_errors(body, f"https://{canonical_host}", route.strip("/"), "en" if english else "ru"):
            check.fail(f"page {name}", reason)
        canonical = re.search(r'rel="canonical" href="([^"]+)"', body)
        if canonical is None or canonical_host not in canonical.group(1):
            check.fail(f"page {name} canonical", str(canonical))
            continue
        if "noindex" in body:
            check.fail(f"page {name} robots", "noindex on public page")
            continue
        # Снапшот: DSD-разметка shadow DOM и реальный контент, не пустая оболочка.
        if len(body) < 20_000:
            check.fail(f"page {name} size", f"{len(body)} bytes — похоже на пустую оболочку")
            continue
        if "shadowrootmode" not in body:
            check.fail(f"page {name} snapshot", "нет DSD-разметки — снапшот не отдался")
            continue
        # Title и description локализованы: сырой i18n-ключ означает, что
        # SPA записала мету до загрузки бандла (гонка i18n-ready).
        title = _TITLE_RE.search(body)
        if title is None or _RAW_I18N_KEY_RE.match(title.group(1)):
            check.fail(
                f"page {name} title",
                repr(title.group(1)) if title is not None else "отсутствует",
            )
            continue
        description = _DESCRIPTION_RE.search(body)
        if description is None or _RAW_I18N_KEY_RE.match(description.group(1)):
            check.fail(
                f"page {name} description",
                repr(description.group(1)) if description is not None else "отсутствует",
            )
            continue
        check.ok(f"page {name}", canonical.group(1))

    status, _h, body = _get(client, "/blog/feed.xml", host_header)
    if status == 200 and "<rss" in body:
        check.ok("blog feed.xml")
    else:
        check.fail("blog feed.xml", f"status={status}")

    # Первый пост из feed: RU и EN версии отдаются со своими canonical.
    first_slug = ""
    slug_match = re.search(r"<link>[^<]*/blog/([a-z0-9-]+)</link>", body)
    if slug_match is not None:
        first_slug = slug_match.group(1)
    for post_path in (f"/blog/{first_slug}", f"/en/blog/{first_slug}"):
        if not first_slug:
            break
        status, _h, body = _get(client, post_path, host_header)
        if status != 200:
            check.fail(f"blog post {post_path}", f"status={status}")
            continue
        canonical = re.search(r'rel="canonical" href="([^"]+)"', body)
        if canonical is None or canonical.group(1) != f"https://{canonical_host}{post_path}":
            check.fail(f"blog post {post_path} canonical", str(canonical))
            continue
        if "BlogPosting" not in body:
            check.fail(f"blog post {post_path} ld", "нет BlogPosting JSON-LD")
            continue
        check.ok(f"blog post {post_path}")

    index_status, _h, _index_body = _get(client, "/api/public/site-bundle", host_header)
    if index_status == 200:
        check.ok("site-bundle api")
    else:
        check.fail("site-bundle api", f"status={index_status}")

    # Приватные маршруты не индексируются двумя способами: явный noindex
    # (shell /login) либо редирект на публичную точку входа (/settings → /) —
    # редирект-стаб краулер не индексирует. Проверяем БЕЗ follow_redirects:
    # иначе цепочка приводит на индексируемую страницу и маскирует проблему.
    private_client = httpx2.Client(
        base_url=base,
        headers={"Accept": "text/html,application/xhtml+xml", "User-Agent": "seo-smoke/1.0"},
        timeout=20.0,
        follow_redirects=False,
    )
    for path in ("/login", "/settings", "/dashboard"):
        status, headers, body = _get(private_client, path, host_header)
        robots_header = headers.get("X-Robots-Tag") or headers.get("x-robots-tag") or ""
        if status in (301, 302, 303, 307, 308):
            check.ok(f"noindex {path}", f"redirect {status}")
        elif "noindex" in robots_header or 'content="noindex' in body or "noindex,nofollow" in body:
            check.ok(f"noindex {path}")
        else:
            check.fail(f"noindex {path}", f"status={status} header={robots_header!r}")
    private_client.close()

    status, _h, body = _get(client, "/documentation/", host_header)
    if status == 200:
        check.ok("documentation index")
    else:
        check.fail("documentation index", f"status={status}")
    status, _h, body = _get(client, "/documentation/llms.txt", host_header)
    if status == 200:
        check.ok("docs llms.txt")
    else:
        check.fail("docs llms.txt", f"status={status}")
    status, _h, body = _get(client, "/documentation/quickstart/index.md", host_header)
    if status == 200 and len(body) > 200:
        check.ok("docs .md mirror")
    else:
        check.fail("docs .md mirror", f"status={status}")
    primary = settings.platform_brands.get(canonical_host)
    check_documentation(
        check, client, host_header, index=index, llms=llms,
        mcp=bool(primary and primary.mcp_registry_auth),
    )

    # Зеркала (прочие домены platform_brands) — canonical на primary-домен.
    # Отдельный клиент на зеркальный origin; проверяем только если смоук
    # бежит по canonical-хосту (внутри кластера зеркало снаружи не резолвится).
    if canonical_host in base:
        for mirror_domain in public_mirror_domains():
            mirror_client = httpx2.Client(
                base_url=f"https://{mirror_domain}", timeout=_PAGE_TIMEOUT,
                follow_redirects=True,
            )
            root_status, root_headers, _ = _get(mirror_client, "/", None)
            status, _h, body = _get(mirror_client, "/products/agents", None)
            mirror_client.close()
            # Бренд может быть описан заранее, а DNS ещё вести на внешний
            # хостинг: домен без платформенного заголовка — не зеркало.
            if root_status and "x-deployment-version" not in root_headers:
                check.ok(f"{mirror_domain}", "внешний хостинг, не платформа")
                continue
            if status == 200:
                canonical = re.search(r'rel="canonical" href="([^"]+)"', body)
                if canonical and canonical_host in canonical.group(1):
                    check.ok(f"{mirror_domain} canonical → {canonical_host}")
                else:
                    check.fail(f"{mirror_domain} canonical", str(canonical))
            elif status:
                check.fail(mirror_domain, f"status={status}")

    client.close()
    print(f"\nseo_smoke: {check.passed} passed, {check.failed} failed")
    # Машинная строка для Loki: CronJob seo-synth пишет её в stdout,
    # Alloy разбирает | json, Grafana-алерт ловит seo.smoke_failed.
    event = "seo.smoke_failed" if check.failed else "seo.smoke_ok"
    print(json.dumps({
        "message": event,
        "level": "WARNING" if check.failed else "INFO",
        "failures": check.failed,
        "passed": check.passed,
        "base": base,
    }, ensure_ascii=False))
    return 1 if check.failed else 0


if __name__ == "__main__":
    sys.exit(main())
