"""SEO-артефакты собранной документации: .md-зеркала, JSON-LD и lastmod в sitemap.

Запускается после ``zensical build`` и ``scripts.docs.postprocess`` (make doc,
Dockerfile docs-builder). Работает с ``build/documentation-{ru,en}`` (источники
сборки — ``shutil.copy2`` сохраняет mtime оригиналов) и ``documentation-dist``.

Для каждой страницы ``documentation-dist/**/index.html``:
- рядом кладётся ``index.md`` — исходный markdown без YAML-шапки (зеркало для LLM);
- в ``<head>`` добавляется ``<link rel="alternate" type="text/markdown">`` и
  ``<script type="application/ld+json">`` (TechArticle + BreadcrumbList);
- в ``sitemap.xml`` каждому ``<url>`` ставится ``<lastmod>`` по истории источника в Git.
"""

from __future__ import annotations

import json
import re
import subprocess
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from functools import cache
from html import unescape
from pathlib import Path
from urllib.parse import urljoin

from scripts.docs.source_dates import source_dates
from scripts.seo.seo_config import cookie_settings_link, platform_name, seo_base_url

BASE_URL = seo_base_url()
DOC_BASE_RU = f"{BASE_URL}/documentation"
DOC_BASE_EN = f"{BASE_URL}/documentation/en"
PUBLISHER_ID = f"{BASE_URL}/#organization"
PLATFORM_NAME = platform_name()
OG_IMAGE_URL = f"{BASE_URL}/static/frontend/assets/images/main_img.png"

DIST_DIR = Path("documentation-dist")
RU_BUILD = Path("build/documentation-ru")
EN_BUILD = Path("build/documentation-en")

_FRONTMATTER_RE = re.compile(r"\A---\s*\n.*?\n---\s*\n", re.DOTALL)
# Жадный захват до ПОСЛЕДНЕГО разделителя: zensical добавляет « - Site Name»
# суффиксом; тайтл может сам содержать дефис («RAG-поиск - Linnex»).
_TITLE_RE = re.compile(r"<title>(.+)\s*[-–—]\s*", re.IGNORECASE)
_SITEMAP = "http://www.sitemaps.org/schemas/sitemap/0.9"
_XHTML = "http://www.w3.org/1999/xhtml"


def _strip_frontmatter(markdown_text: str) -> str:
    return _FRONTMATTER_RE.sub("", markdown_text, count=1).lstrip()


def _page_title(html: str) -> str:
    match = _TITLE_RE.search(html)
    return unescape(match.group(1).strip()) if match else ""


def _original_source(prepared_md: Path) -> Path:
    """Resolve flat scenario URLs back to the localized recorder output, including its tag."""
    en = prepared_md.is_relative_to(EN_BUILD)
    rel = prepared_md.relative_to(EN_BUILD if en else RU_BUILD)
    scenario = rel.is_relative_to("scenarios")
    if scenario and len(rel.parts) >= 3:
        service = Path("docs") / "scenarios" / rel.parts[1]
        readme = "README.en.md" if en else "README.md"
        if rel.name == "index.md":
            if len(rel.parts) == 4:
                return service / rel.parts[2] / readme
        else:
            source = next(service.glob(f"*/{rel.stem}/README.md"))
            translated = source.with_name(readme)
            return translated if translated.is_file() else source
    if rel.name == "start-here.md" or scenario:
        return Path("docs/scenarios/taxonomy.yaml")
    return (Path("docs/en") if en else Path("docs")) / rel


@cache
def _modified_docs() -> set[str]:
    changed = subprocess.run(
        ["git", "diff", "--name-only", "-z", "HEAD", "--", "docs"],
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )
    return set(changed.stdout.split("\0"))


def _lastmod(prepared_md: Path) -> str | None:
    source = _original_source(prepared_md)
    inputs = [source if source.is_file() else prepared_md]
    if source.is_file() and source.name in {"README.md", "README.en.md"}:
        # Замена кадра без изменения текста обновляет и RU, и EN инструкцию.
        names = re.findall(r"!\[.*?\]\(([\w.-]+\.png)\)", source.read_text(encoding="utf-8"))
        inputs.extend(source.with_name(name) for name in names)
    if source.is_file() and Path(".git").exists():
        modified = [path for path in inputs if str(path) in _modified_docs()]
        if modified:
            return datetime.fromtimestamp(max(path.stat().st_mtime for path in modified), UTC).date().isoformat()
    dates = _dates()
    return max((dates[str(path)] for path in inputs if str(path) in dates), default=None)


@cache
def _dates() -> dict[str, str]:
    archive = Path(__file__).with_name("source_dates.json")
    if archive.is_file():
        return json.loads(archive.read_text(encoding="utf-8"))
    return source_dates("HEAD")


def _source_md_for(dist_html: Path, build_root: Path) -> Path | None:
    """dist/<path>/index.html → build/<path>.md или build/<path>/index.md."""
    rel = dist_html.parent.relative_to(DIST_DIR)
    if rel.parts and rel.parts[0] == "en":
        rel = Path(*rel.parts[1:])
    if str(rel) == ".":
        for candidate in (build_root / "index.md",):
            if candidate.is_file():
                return candidate
        return None
    for candidate in (build_root / f"{rel}.md", build_root / rel / "index.md"):
        if candidate.is_file():
            return candidate
    return None


def _md_mirror(dist_html: Path, source_md: Path) -> None:
    markdown = _strip_frontmatter(source_md.read_text(encoding="utf-8"))
    if source_md.name != "index.md":
        # Zensical rebases these in HTML. A reader opening the Markdown directly needs the same URLs.
        markdown = re.sub(r"(!\[[^\n]*?\]\()([\w.-]+\.png\))", r"\1../\2", markdown)
        markdown = re.sub(r'(<a [^>]*href=")(?![/#]|[a-z]+:)', r"\1../", markdown)
    dist_html.with_name("index.md").write_text(markdown, encoding="utf-8")


@cache
def _section_title(url: str) -> str:
    relative = url.removeprefix(DOC_BASE_RU + "/")
    return _page_title((DIST_DIR / relative / "index.html").read_text(encoding="utf-8"))


def _breadcrumb_items(page_url: str, locale: str, title: str) -> list[dict[str, object]]:
    rel = page_url.removeprefix(DOC_BASE_EN if locale == "en" else DOC_BASE_RU).strip("/")
    segments = [s for s in rel.split("/") if s]
    items: list[dict[str, object]] = [
        {
            "@type": "ListItem",
            "position": 1,
            "name": "Documentation" if locale == "en" else "Документация",
            "item": (DOC_BASE_EN if locale == "en" else DOC_BASE_RU) + "/",
        }
    ]
    current = DOC_BASE_EN if locale == "en" else DOC_BASE_RU
    for index, segment in enumerate(segments):
        current = f"{current}/{segment}"
        items.append(
            {
                "@type": "ListItem",
                "position": index + 2,
                "name": title if index == len(segments) - 1 else _section_title(f"{current}/"),
                "item": f"{current}/",
            }
        )
    return items


def _ld_script(page_url: str, locale: str, title: str, lastmod: str | None, md_url: str | None) -> str:
    if not title:
        return ""
    article: dict[str, object] = {
        "@type": "TechArticle",
        "headline": title,
        "url": page_url,
        "inLanguage": locale,
        "image": OG_IMAGE_URL,
        **({"dateModified": lastmod} if lastmod else {}),
        "publisher": {"@id": PUBLISHER_ID},
    }
    if md_url is not None:
        article["encoding"] = {
            "@type": "MediaObject",
            "contentUrl": md_url,
            "encodingFormat": "text/markdown",
        }
    graph = {
        "@context": "https://schema.org",
        "@graph": [
            article,
            {
                "@type": "BreadcrumbList",
                "itemListElement": _breadcrumb_items(page_url, locale, title),
            },
            {
                "@type": "Organization",
                "@id": PUBLISHER_ID,
                "name": PLATFORM_NAME,
                "url": f"{BASE_URL}/",
            },
        ],
    }
    body = json.dumps(graph, ensure_ascii=False).replace("</", "<\\/")
    return f'<script type="application/ld+json" id="docs-ld-json">{body}</script>'


def _inject_head(html: str, injection: str) -> str:
    match = re.search(r"</head>", html, re.IGNORECASE)
    if match is None:
        return html
    return html[: match.start()] + injection + "\n" + html[match.start() :]


def _alternates(relative: str) -> dict[str, str]:
    return {"ru": f"{DOC_BASE_RU}/{relative}", "en": f"{DOC_BASE_EN}/{relative}"}


def _process_tree(dist_root: Path, build_root: Path, base: str, locale: str) -> dict[str, str | None]:
    dates: dict[str, str | None] = {}
    for html_path in sorted(dist_root.rglob("index.html")):
        rel = html_path.parent.relative_to(dist_root)
        if locale == "ru" and rel.parts[:1] == ("en",):
            continue
        relative = rel.as_posix() + "/" if rel.parts else ""
        page_url = f"{base}/{relative}"
        source_md = _source_md_for(html_path, build_root)
        if source_md is None:
            raise FileNotFoundError(f"Нет источника для {html_path}")
        _md_mirror(html_path, source_md)
        dates[page_url] = _lastmod(source_md)
        html = html_path.read_text(encoding="utf-8")
        if f'rel="canonical" href="{page_url}"' not in html:
            raise ValueError(f"Некорректный canonical для {page_url}")
        title = _page_title(html)
        if not title:
            raise ValueError(f"Пустой title для {page_url}")
        if locale == "en":
            descriptions = re.findall(r'<meta name="description" content="([^"]*)"', html)
            if re.search("[а-яё]", unescape(" ".join([title, *descriptions])), re.I):
                raise ValueError(f"Нужен перевод заголовка или описания {page_url}")
        md_url = f"{page_url}index.md"
        injections = [
            f'<link rel="alternate" hreflang="{code}" href="{url}">'
            for code, url in _alternates(relative).items()
        ]
        injections.append(f'<link rel="alternate" type="text/markdown" href="{md_url}">')
        injections.append('<script type="module" src="/static/frontend/static-analytics.js"></script>')
        injections.append(_ld_script(page_url, locale, title, dates[page_url], md_url))
        html = re.sub(r"<!-- docs-seo -->.*?<!-- /docs-seo -->\n?", "", html, flags=re.S)
        if "data-cookie-settings" not in html:
            footer = '<div class="md-footer-meta__inner md-grid">'
            html = html.replace(footer, footer + cookie_settings_link(locale), 1)
        block = "\n".join(["<!-- docs-seo -->", *injections, "<!-- /docs-seo -->"])
        html_path.write_text(_inject_head(html, block), encoding="utf-8")
    return dates


def _patch_sitemap(sitemap_path: Path, dates: dict[str, str | None], base: str) -> None:
    tree = ET.parse(sitemap_path)
    ET.register_namespace("", _SITEMAP)
    ET.register_namespace("xhtml", _XHTML)
    urls = tree.findall(f"{{{_SITEMAP}}}url")
    locations = [node.findtext(f"{{{_SITEMAP}}}loc") for node in urls]
    if set(locations) != dates.keys() or len(locations) != len(dates):
        raise ValueError(
            f"{sitemap_path}: проверьте дубли и расхождения {set(locations) ^ dates.keys()}"
        )
    for node, loc in zip(urls, locations, strict=True):
        if not loc:
            raise ValueError(f"Нет loc в {sitemap_path}")
        for stale_element in node.findall(f"{{{_SITEMAP}}}lastmod") + node.findall(f"{{{_XHTML}}}link"):
            node.remove(stale_element)
        if dates[loc]:
            ET.SubElement(node, f"{{{_SITEMAP}}}lastmod").text = dates[loc]
        for lang, href in _alternates(loc.removeprefix(base + "/")).items():
            ET.SubElement(node, f"{{{_XHTML}}}link", rel="alternate", hreflang=lang, href=href)
    ET.indent(tree)
    tree.write(sitemap_path, encoding="utf-8", xml_declaration=True)


def _check_scenario_index(dist: Path, build: Path, base: str, dates: dict[str, str | None]) -> None:
    """Check every generated UI guide, even when a new test isn't part of a learning path."""
    search = json.loads((dist / "search.json").read_text(encoding="utf-8"))
    indexed = {item["location"].split("#", 1)[0] for item in search["items"]}
    home = (dist / "index.html").read_text(encoding="utf-8")
    menu = {
        urljoin(base + "/", href)
        for href in re.findall(r'<a href="([^"]*)" class="md-nav__link', home)
    }
    llms = (dist / "llms.txt").read_text(encoding="utf-8")
    for source in (build / "scenarios").glob("*/*.md"):
        if source.name == "index.md":
            continue
        relative = source.relative_to(build).with_suffix("").as_posix() + "/"
        url = base + "/" + relative
        if (
            url not in dates
            or url not in menu
            or relative not in indexed
            or f"]({url})" not in llms
        ):
            raise ValueError(f"Проверьте HTML, меню, search.json и llms.txt для {url}")


def main() -> None:
    _modified_docs.cache_clear()
    _section_title.cache_clear()
    locales = [
        (DIST_DIR, RU_BUILD, DOC_BASE_RU, "ru"),
        (DIST_DIR / "en", EN_BUILD, DOC_BASE_EN, "en"),
    ]
    routes = []
    for dist, build, base, locale in locales:
        dates = _process_tree(dist, build, base, locale)
        _patch_sitemap(dist / "sitemap.xml", dates, base)
        _check_scenario_index(dist, build, base, dates)
        routes.append({url.removeprefix(base) for url in dates})
    if routes[0] != routes[1]:
        raise ValueError(f"Нет пары hreflang для {routes[0] ^ routes[1]}")
    print(
        f"docs seo_postbuild: {sum(map(len, routes))} страниц (md+ld), sitemap и индексы проверены"
    )


if __name__ == "__main__":
    main()
