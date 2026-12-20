"""Сборка статических страниц блога: ``blog/*.md`` → ``seo-dist/``.

Источник — ``blog/<slug>.md`` (ru) и ``blog/<slug>.en.md`` (en) с YAML-шапкой
(``title``, ``summary``, ``date``, ``updated``, ``author``, ``tags``, ``draft``,
``cover``). Кадры статьи живут в ``apps/frontend/ui/assets/images/blog/<slug>/``
(per-article shots из ``tests/ui/shots`` → ``scripts.tools.blog_shots_optimize``)
и раздаются существующим mount ``/static/frontend``: в markdown пишется только
имя файла ``![альт](frame.png "подпись")``, сборка валидирует наличие файла,
переписывает src в абсолютный путь, добавляет размеры против CLS и оборачивает
блочный кадр в ``<figure>`` с ``<figcaption>`` из подписи. У non-draft поста
обязательна обложка ``cover`` — она же og:image, JSON-LD image, карточка списка
и enclosure RSS. Внешние картинки запрещены — весь визуал свой.

Результат:

- ``seo-dist/blog/<slug>/index.html`` — полная индексируемая страница поста (ru);
- ``seo-dist/en/blog/<slug>/index.html`` — английская версия (если есть ``.en.md``);
- ``seo-dist/blog/<slug>/body.html`` / ``seo-dist/en/blog/<slug>/body.html`` —
  фрагмент тела для ``/api/public/blog/post``;
- ``seo-dist/blog/index.json`` — каталог карточек (sitemap + список API);
- ``seo-dist/blog/feed.xml`` — RSS 2.0.

Запуск: ``python -m scripts.seo.blog_build`` (make target ``seo-build``, часть ``ui-build``).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time
from email.utils import format_datetime
from html import escape
from pathlib import Path
from typing import cast

import markdown
import yaml
from PIL import Image
from pydantic import BaseModel, Field, TypeAdapter

from core.types import JsonObject, require_json_object
from scripts.seo.seo_config import platform_name, seo_base_url

REPO_ROOT = Path(__file__).resolve().parents[2]
BLOG_SOURCE_DIR = REPO_ROOT / "blog"
SEO_DIST_DIR = REPO_ROOT / "seo-dist"
SHELL_TEMPLATE_PATH = Path(__file__).resolve().parent / "blog_shell.html"
BLOG_ASSETS_DIR = REPO_ROOT / "apps" / "frontend" / "ui" / "assets" / "images" / "blog"

SEO_BASE_URL = seo_base_url()
PLATFORM_NAME = platform_name()
OG_IMAGE_URL = f"{SEO_BASE_URL}/static/frontend/assets/images/main_img.png"
_LOGO_URL = f"{SEO_BASE_URL}/static/core/assets/service_logos/frontend_logo.svg"
_TRANSLATIONS_DIR = REPO_ROOT / "core" / "i18n" / "translations"

_MD_EXTENSIONS = ["fenced_code", "tables", "attr_list", "sane_lists"]
_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_SLUG_RE = re.compile(r"\A[a-z0-9][a-z0-9-]*\Z")
_IMAGE_FILE_RE = re.compile(r"\A[a-z0-9][a-z0-9-]*\.(?:png|jpg|jpeg|webp)\Z")
_IMG_OR_FIGURE_RE = re.compile(r"<p>(<img\s+[^>]*?/>)</p>|(<img\s+[^>]*?/>)")
_ATTR_RE = re.compile(r'([a-z-]+)="([^"]*)"')

_MONTHS_RU = (
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)
_MONTHS_EN = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
_JSON_OBJECT_ADAPTER: TypeAdapter[JsonObject] = TypeAdapter(JsonObject)
_YAML_LOAD: Callable[[str], object] = yaml.safe_load


def _blog_cta(locale: str, key: str, platform: str) -> str:
    if locale not in {"ru", "en"}:
        raise ValueError(f"blog shell: unsupported locale {locale!r}")
    bundle_path = _TRANSLATIONS_DIR / locale / "landing.json"
    bundle = _JSON_OBJECT_ADAPTER.validate_json(bundle_path.read_text(encoding="utf-8"))
    section = require_json_object(bundle["blog_cta"], f"{bundle_path}: blog_cta")
    value = section[key]
    if not isinstance(value, str) or value == "":
        raise ValueError(f"{bundle_path}: blog_cta.{key} must be a non-empty string")
    return value.replace("{platformName}", platform)


def blog_image_webpath(slug: str, filename: str) -> str:
    """Публичный путь кадра статьи через mount ``/static/frontend``."""
    return f"/static/frontend/assets/images/blog/{slug}/{filename}"


def resolve_blog_image(src: str, *, slug: str, source: Path) -> tuple[str, int, int, int]:
    """Относительное имя кадра → (web-путь, width, height, размер байт).

    Кадр обязан существовать в ``apps/frontend/ui/assets/images/blog/<slug>/`` —
    иначе статья ссылается на неснятый скриншот. Внешние URL и пути с каталогами
    запрещены: визуал блога — только собственные per-article shots.
    """
    if (
        not src
        or "/" in src
        or "\\" in src
        or src.startswith(("http:", "https:", "data:", "//"))
        or _IMAGE_FILE_RE.fullmatch(src) is None
    ):
        raise ValueError(
            f"{source}: image src {src!r} — только имя файла кадра (frame.png) "
            + f"из apps/frontend/ui/assets/images/blog/{slug}/"
        )
    asset = BLOG_ASSETS_DIR / slug / src
    if not asset.is_file():
        raise ValueError(
            f"{source}: кадр {src!r} не найден ({asset}) — снимите его "
            + f"tests/ui/shots/test_blog_{slug.replace(chr(45), chr(95))}_shots.py и оптимизируйте "
            + "scripts.tools.blog_shots_optimize"
        )
    with Image.open(asset) as image:
        width, height = image.size
    return blog_image_webpath(slug, src), width, height, asset.stat().st_size


def _render_img_tag(*, src_url: str, alt: str, width: int, height: int) -> str:
    return (
        f'<img src="{src_url}" alt="{escape(alt, quote=True)}" '
        f'width="{width}" height="{height}" loading="lazy" decoding="async" />'
    )


def rewrite_body_images(body_html: str, *, slug: str, source: Path) -> str:
    """Переписать ``<img>`` markdown-вывода: валидация, абсолютные пути, размеры, figure.

    Кадр в собственном абзаце становится ``<figure>`` с ``<figcaption>`` из
    title-подписи; inline-изображение внутри текста — просто переписанный src.
    """

    def _rewrite_tag(tag: str) -> str:
        attrs = cast(dict[str, str], dict(_ATTR_RE.findall(tag)))
        src = attrs.get("src", "")
        alt = attrs.get("alt", "")
        src_url, width, height, _size = resolve_blog_image(src, slug=slug, source=source)
        return _render_img_tag(src_url=src_url, alt=alt, width=width, height=height)

    def _replace(match: re.Match[str]) -> str:
        standalone_tag = match.group(1)
        if standalone_tag is None:
            return _rewrite_tag(match.group(2))
        attrs = cast(dict[str, str], dict(_ATTR_RE.findall(standalone_tag)))
        caption = attrs.get("title", "").strip()
        rewritten = _rewrite_tag(standalone_tag)
        figcaption = f"<figcaption>{escape(caption)}</figcaption>" if caption else ""
        return f"<figure>{rewritten}{figcaption}</figure>"

    return _IMG_OR_FIGURE_RE.sub(_replace, body_html)


@dataclass(frozen=True)
class PostSource:
    slug: str
    title: str
    summary: str
    date: str
    updated: str
    author: str
    tags: tuple[str, ...]
    draft: bool
    cover: str | None
    body_html: str

    def cover_webpath(self) -> str | None:
        if self.cover is None:
            return None
        return blog_image_webpath(self.slug, self.cover)

    def cover_url(self) -> str | None:
        webpath = self.cover_webpath()
        if webpath is None:
            return None
        return f"{SEO_BASE_URL}{webpath}"


class PostFrontmatter(BaseModel):
    title: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    date: date | str
    updated: date | str | None = None
    author: str = Field(default=PLATFORM_NAME, min_length=1)
    tags: tuple[str, ...] = ()
    draft: bool = False
    cover: str | None = Field(default=None, min_length=1)


def _date_text(value: date | str) -> str:
    if isinstance(value, date):
        return value.isoformat()
    text = value.strip()
    if text == "":
        raise ValueError("Дата публикации не может быть пустой")
    return text


def _parse_post(path: Path, slug: str) -> PostSource:
    raw = path.read_text(encoding="utf-8")
    match = _FRONTMATTER_RE.match(raw)
    if match is None:
        raise ValueError(f"{path}: нет YAML-шапки (--- ... ---)")
    meta = PostFrontmatter.model_validate(_YAML_LOAD(match.group(1)))
    body = raw[match.end() :]
    title = meta.title.strip()
    summary = meta.summary.strip()
    publication_date = _date_text(meta.date)
    updated = publication_date if meta.updated is None else _date_text(meta.updated)
    body_html = markdown.markdown(body, extensions=_MD_EXTENSIONS).strip()
    if not body_html:
        raise ValueError(f"{path}: пустое тело после frontmatter")
    body_html = rewrite_body_images(body_html, slug=slug, source=path)
    cover = meta.cover.strip() if meta.cover is not None else None
    if cover is not None:
        # Валидация обложки та же, что у inline-кадров: файл обязан существовать.
        _ = resolve_blog_image(cover, slug=slug, source=path)
    return PostSource(
        slug=slug,
        title=title,
        summary=summary,
        date=publication_date,
        updated=updated,
        author=meta.author.strip(),
        tags=meta.tags,
        draft=meta.draft,
        cover=cover,
        body_html=body_html,
    )


def _human_date(iso: str, locale: str) -> str:
    parsed = date.fromisoformat(iso)
    months = _MONTHS_EN if locale == "en" else _MONTHS_RU
    return f"{parsed.day} {months[parsed.month - 1]} {parsed.year}"


def _ld_json(post: PostSource, *, locale: str, url_ru: str, url_en: str) -> str:
    canonical = url_en if locale == "en" else url_ru
    platform = PLATFORM_NAME
    image_url = post.cover_url() or OG_IMAGE_URL
    graph = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "BlogPosting",
                "headline": post.title.replace("{platformName}", platform),
                "description": post.summary.replace("{platformName}", platform),
                "datePublished": post.date,
                "dateModified": post.updated,
                "inLanguage": locale,
                "image": image_url,
                "mainEntityOfPage": {"@type": "WebPage", "@id": canonical},
                "author": {"@type": "Organization", "name": platform},
                "publisher": {
                    "@type": "Organization",
                    "@id": f"{SEO_BASE_URL}/#organization",
                    "name": platform,
                    "logo": _LOGO_URL,
                },
            },
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": 1,
                        "name": "Home" if locale == "en" else "Главная",
                        "item": f"{SEO_BASE_URL}/{'en' if locale == 'en' else ''}".rstrip("/")
                        + "/",
                    },
                    {
                        "@type": "ListItem",
                        "position": 2,
                        "name": "Blog" if locale == "en" else "Блог",
                        "item": f"{SEO_BASE_URL}/{'en/blog' if locale == 'en' else 'blog'}",
                    },
                    {
                        "@type": "ListItem",
                        "position": 3,
                        "name": post.title.replace("{platformName}", platform),
                        "item": canonical,
                    },
                ],
            },
        ],
    }
    return json.dumps(graph, ensure_ascii=False).replace("</", "<\\/")


def _render_shell(post: PostSource, *, locale: str, has_en: bool) -> str:
    template = SHELL_TEMPLATE_PATH.read_text(encoding="utf-8")
    is_en = locale == "en"
    url_ru = f"{SEO_BASE_URL}/blog/{post.slug}"
    url_en = f"{SEO_BASE_URL}/en/blog/{post.slug}"
    canonical = url_en if is_en else url_ru
    prefix = "en/" if is_en else ""
    platform = PLATFORM_NAME

    title = escape(post.title.replace("{platformName}", platform))
    summary = escape(post.summary.replace("{platformName}", platform))
    body = post.body_html.replace("{platformName}", platform)
    author = escape(post.author.replace("{platformName}", platform))

    og_image = post.cover_url() or OG_IMAGE_URL
    cover_html = ""
    if post.cover is not None:
        cover_webpath = post.cover_webpath()
        assert cover_webpath is not None
        cover_asset = BLOG_ASSETS_DIR / post.slug / post.cover
        with Image.open(cover_asset) as cover_image:
            cover_width, cover_height = cover_image.size
        cover_html = (
            '<figure class="cover">'
            f'<img src="{cover_webpath}" alt="{title}" width="{cover_width}" '
            f'height="{cover_height}" fetchpriority="high" decoding="async" />'
            "</figure>"
        )

    tokens = {
        "COVER_HTML": cover_html,
        "LANG": "en" if is_en else "ru",
        "TITLE": title,
        "DESCRIPTION": summary,
        "SUMMARY": summary,
        "CANONICAL": canonical,
        # en-alternate и x-default — только когда en-страница реально существует.
        "HREFLANG_BLOCK": (
            "\n".join(
                (
                    f'    <link rel="alternate" hreflang="ru" href="{url_ru}">',
                    f'    <link rel="alternate" hreflang="en" href="{url_en}">',
                    f'    <link rel="alternate" hreflang="x-default" href="{url_ru}">',
                )
            )
            if has_en
            else f'    <link rel="alternate" hreflang="ru" href="{url_ru}">'
        ),
        "BASE_URL": SEO_BASE_URL,
        "PLATFORM_NAME": platform,
        "OG_LOCALE": "en_US" if is_en else "ru_RU",
        "OG_IMAGE": og_image,
        "DATE": post.date,
        "UPDATED": post.updated,
        "DATE_HUMAN": _human_date(post.date, locale),
        "AUTHOR": author,
        "BODY": body,
        "LD_JSON": _ld_json(post, locale=locale, url_ru=url_ru, url_en=url_en),
        "HOME_URL": f"{SEO_BASE_URL}/{'en' if is_en else ''}".rstrip("/") + "/",
        "BLOG_URL": f"{SEO_BASE_URL}/{prefix}blog",
        "PRODUCTS_URL": f"{SEO_BASE_URL}/{prefix}products/agents",
        "DOC_PREFIX": "en/" if is_en else "",
        "YEAR": str(datetime.now(UTC).year),
        "NAV_HOME": "Home" if is_en else "Главная",
        "NAV_DOCS": "Documentation" if is_en else "Документация",
        "NAV_PRODUCTS": "Products" if is_en else "Продукты",
        "NAV_BLOG": "Blog" if is_en else "Блог",
        "FOOTER_POLICY": "Privacy policy" if is_en else "Политика конфиденциальности",
        "CTA_TITLE": _blog_cta(locale, "title", platform),
        "CTA_TEXT": _blog_cta(locale, "text", platform),
        "CTA_BUTTON": _blog_cta(locale, "button", platform),
    }
    html = template
    for key, value in tokens.items():
        html = html.replace(f"%%{key}%%", value)
    unresolved = re.findall(r"%%[A-Z_]+%", html)
    if unresolved:
        raise ValueError(f"blog shell: неразрешённые плейсхолдеры {unresolved}")
    return html


def _feed_xml(posts: list[tuple[PostSource, PostSource | None]]) -> str:
    items: list[str] = []
    for ru, _en in sorted(posts, key=lambda p: p[0].date, reverse=True)[:20]:
        pub = format_datetime(datetime.combine(date.fromisoformat(ru.date), time.min, tzinfo=UTC))
        title = escape(ru.title.replace("{platformName}", PLATFORM_NAME))
        summary = escape(ru.summary.replace("{platformName}", PLATFORM_NAME))
        enclosure = ""
        if ru.cover is not None:
            cover_asset = BLOG_ASSETS_DIR / ru.slug / ru.cover
            cover_url = ru.cover_url()
            assert cover_url is not None
            enclosure = (
                f'    <enclosure url="{cover_url}" '
                f'length="{cover_asset.stat().st_size}" type="image/png" />\n'
            )
        items.append(
            "  <item>\n"
            + f"    <title>{title}</title>\n"
            + f"    <link>{SEO_BASE_URL}/blog/{ru.slug}</link>\n"
            + f'    <guid isPermaLink="true">{SEO_BASE_URL}/blog/{ru.slug}</guid>\n'
            + f"    <description>{summary}</description>\n"
            + enclosure
            + f"    <pubDate>{pub}</pubDate>\n"
            + "  </item>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        + '<rss version="2.0">\n<channel>\n'
        + f"  <title>{PLATFORM_NAME} Blog</title>\n"
        + f"  <link>{SEO_BASE_URL}/blog</link>\n"
        + f"  <description>Статьи о платформе {PLATFORM_NAME}: AI-агенты, RAG, автоматизация.</description>\n"
        + "  <language>ru</language>\n" + "\n".join(items) + "\n</channel>\n</rss>\n"
    )


def build() -> list[dict[str, object]]:
    if not BLOG_SOURCE_DIR.is_dir():
        raise FileNotFoundError(f"нет каталога источников блога: {BLOG_SOURCE_DIR}")
    index: list[dict[str, object]] = []
    posts: list[tuple[PostSource, PostSource | None]] = []
    for path in sorted(BLOG_SOURCE_DIR.glob("*.md")):
        if path.name.endswith(".en.md"):
            continue
        slug = path.stem
        if not _SLUG_RE.match(slug):
            raise ValueError(f"{path}: slug '{slug}' не [a-z0-9-]+")
        ru = _parse_post(path, slug)
        if ru.draft:
            continue
        en_path = BLOG_SOURCE_DIR / f"{slug}.en.md"
        en = _parse_post(en_path, slug) if en_path.is_file() else None
        if ru.cover is None:
            raise ValueError(
                f"{path}: у non-draft поста обязательна обложка cover: <frame>.png "
                + f"из apps/frontend/ui/assets/images/blog/{slug}/"
            )
        if en is not None and en.cover is not None and en.cover != ru.cover:
            raise ValueError(
                f"{en_path}: cover '{en.cover}' расходится с ru-обложкой '{ru.cover}' — "
                + "обложка одна на обе локали (или опустите cover в .en.md)"
            )
        if en is not None and en.cover is None:
            en = replace(en, cover=ru.cover)
        posts.append((ru, en))

        ru_dir = SEO_DIST_DIR / "blog" / slug
        ru_dir.mkdir(parents=True, exist_ok=True)
        _ = (ru_dir / "index.html").write_text(
            _render_shell(ru, locale="ru", has_en=en is not None), encoding="utf-8"
        )
        _ = (ru_dir / "body.html").write_text(ru.body_html, encoding="utf-8")

        has_en = en is not None
        if en is not None:
            en_dir = SEO_DIST_DIR / "en" / "blog" / slug
            en_dir.mkdir(parents=True, exist_ok=True)
            _ = (en_dir / "index.html").write_text(
                _render_shell(en, locale="en", has_en=True), encoding="utf-8"
            )
            _ = (en_dir / "body.html").write_text(en.body_html, encoding="utf-8")

        index.append(
            {
                "slug": slug,
                "title_ru": ru.title,
                "title_en": en.title if en is not None else ru.title,
                "summary_ru": ru.summary,
                "summary_en": en.summary if en is not None else ru.summary,
                "date": ru.date,
                "updated": ru.updated,
                "has_en": has_en,
                "cover": ru.cover_webpath(),
                "tags": list(ru.tags),
            }
        )

    index.sort(key=lambda item: str(item["date"]), reverse=True)
    blog_dir = SEO_DIST_DIR / "blog"
    blog_dir.mkdir(parents=True, exist_ok=True)
    _ = (blog_dir / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _ = (blog_dir / "feed.xml").write_text(_feed_xml(posts), encoding="utf-8")
    return index


def main() -> int:
    index = build()
    print(f"blog_build: {len(index)} постов → {SEO_DIST_DIR.relative_to(REPO_ROOT)}/blog/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
