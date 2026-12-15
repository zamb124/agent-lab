"""Проверка публичных страниц и источников справки без сети и браузера."""

from __future__ import annotations

import json
import re
from pathlib import Path

from apps.frontend.config import get_frontend_settings
from apps.frontend.seo.meta import render_index_html
from apps.frontend.seo.pages import PUBLIC_PAGES, SEO_LOCALES, preview_path
from apps.frontend.seo.postprocess import postprocess_snapshot
from scripts.gates.kit import REPO_ROOT, report
from scripts.seo.seo_config import seo_base_url
from scripts.seo.validate_page import page_errors

_UI = REPO_ROOT / "apps/frontend/ui"
_DOCS = REPO_ROOT / "docs/scenarios"
_FILLER = re.compile(
    r"осмотрите текущий экран|проверьте исходный экран|на экране виден (?:итог выполненного|результат этого этапа)"
    r"|итоговый экран показывает пользовательский результат|вы умеете повторить маршрут"
    r"|откройте вариант default|проверьте визуальный результат|здесь компонент показан так"
    r"|check the starting screen|review the current screen before|the completed result is visible"
    r"|the outcome of this stage|open the default variant|verify the visual result"
    r"|amoNetWorkle|StockMove|platform_office|editor-config|jwt_secret|document_server_public_url|леджер|пять продуктов в одном|five products in one",
    re.I,
)


def copy_errors(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    errors = [f"{path}: {phrase!r}" for phrase in sorted(set(_FILLER.findall(text)))]
    if path.name == "README.en.md" and re.search("[а-яё]", text.splitlines()[0], re.I):
        errors.append(f"{path}: нужен английский заголовок")
    if path.suffix == ".md":
        paragraphs = [p.strip() for p in text.split("\n\n") if len(p.strip()) > 80 and not p.startswith(("!", "#", "`"))]
        if len(paragraphs) != len(set(paragraphs)):
            errors.append(f"{path}: повтор абзаца")
    return errors


def check() -> list[str]:
    errors: list[str] = []
    settings = get_frontend_settings()
    brand = settings.platform_brands[settings.primary_platform_domain]
    base = seo_base_url()
    template = (_UI / "index.html").read_text(encoding="utf-8")
    errors.extend(copy_errors(_UI / "index.html"))
    if "document.title" in template:
        errors.append("index.html: заголовком управляет сервер и контроллер маршрута")
    guides: dict[str, list[str]] = {}
    for locale in SEO_LOCALES:
        translations = REPO_ROOT / "core/i18n/translations" / locale
        source = translations / "frontend_products.json"
        products = json.loads(source.read_text(encoding="utf-8"))
        for file in (source, translations / "landing.json"):
            errors.extend(copy_errors(file))
        for page in PUBLIC_PAGES:
            label = f"{locale} /{page.path}"
            shell = render_index_html(template, brand=brand, seo_base_url=base, path=page.path, locale=locale, indexable=True)
            # Сериализатор DSD возвращает innerHTML без html, у старых клиентов встречается второй title.
            fragment = re.sub(r"</?html\b[^>]*>", "", shell).replace("</head>", "<title>duplicate</title></head>")
            snapshot = postprocess_snapshot(fragment, page=page, locale=locale, brand=brand, seo_base_url=base)
            for document in (shell, snapshot):
                errors.extend(f"{label}: {error}" for error in page_errors(document, base, page.path, locale))
            if page.kind not in {"product", "solution"}:
                continue
            image = preview_path(page.path, locale)
            if "main_img" in image or not (_UI / image.removeprefix("/static/frontend/")).is_file():
                errors.append(f"{label}: нет обложки {image}")
            section, slug = page.path.split("/")
            product = products[slug]
            if product.get("guide_section") != section:
                errors.append(f"{label}: неверный раздел ссылки на продукт")
            links = [product.get(f"guide{i}_path", "") for i in (1, 2)]
            if len(set(links)) != 2 or guides.setdefault(page.path, links) != links:
                errors.append(f"{label}: инструкции повторяются или не совпадают между языками")
            for i, link in enumerate(links, 1):
                filename = "README.en.md" if locale == "en" else "README.md"
                if not re.fullmatch(r"[\w-]+/[\w-]+", link) or not product.get(f"guide{i}_title"):
                    errors.append(f"{label}: нет ссылки или подписи инструкции {i}")
                elif len(list(_DOCS.glob(link.replace("/", "/*/") + "/" + filename))) != 1:
                    errors.append(f"{label}: не найдена инструкция {link}")
            if slug == "linnex-agent":
                for key in ("dl_step1", "dl_step2", "dl_step3"):
                    if not product.get(key):
                        errors.append(f"{label}: отсутствует {key}")
    for readme in _DOCS.glob("*/*/*/README.md"):
        for path in (readme, readme.with_name("README.en.md")):
            if not path.is_file():
                errors.append(f"Нет перевода {path}")
            else:
                errors.extend(copy_errors(path))
    return errors


if __name__ == "__main__":
    raise SystemExit(report("public_seo", check()))
