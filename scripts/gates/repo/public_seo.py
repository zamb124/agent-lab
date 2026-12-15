"""Проверка публичных страниц и источников справки без сети и браузера."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from apps.frontend.config import get_frontend_settings
from apps.frontend.seo.meta import render_index_html
from apps.frontend.seo.pages import PUBLIC_PAGES, SEO_LOCALES, preview_path
from apps.frontend.seo.postprocess import postprocess_snapshot
from scripts.gates.kit import REPO_ROOT, report
from scripts.seo.seo_config import seo_base_url
from apps.frontend.seo.validate_page import page_errors

_UI = REPO_ROOT / "apps/frontend/ui"
_DOCS = REPO_ROOT / "docs/scenarios"
_FILLER = re.compile(
    r"осмотрите текущий экран|проверьте исходный экран|на экране виден (?:итог выполненного|результат этого этапа)"
    r"|итоговый экран показывает пользовательский результат|вы умеете повторить маршрут"
    r"|откройте вариант default|проверьте визуальный результат|здесь компонент показан так"
    r"|check the starting screen|review the current screen before|the completed result is visible"
    r"|the outcome of this stage|open the default variant|verify the visual result"
    r"|эта инструкция поможет|this guide helps you|эволюция вашего|за 1 день|обновления без простоя"
    r"|все данные хранятся в вашей базе|интеграция с любыми системами|zero downtime"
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


def _literal(node: ast.expr | None) -> str:
    return node.value.strip() if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def _guide_errors(path: Path, function: ast.AsyncFunctionDef | ast.FunctionDef, marker: ast.Call) -> list[str]:
    """Сверить текст теста с обеими версиями инструкции без запуска браузера."""
    fields = {item.arg: _literal(item.value) for item in marker.keywords}
    if not all(fields.get(key) for key in ("doc_slug", "service", "tag")):
        return []
    guide = _DOCS / fields["service"] / fields["tag"] / fields["doc_slug"]
    errors: list[str] = []
    calls = sorted(
        (
            call for call in ast.walk(function)
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
            and call.func.attr == "step" and isinstance(call.func.value, ast.Name)
            and call.func.value.id in {"scenario", "component_doc"}
        ),
        key=lambda call: call.lineno,
    )
    for suffix, filename in (("", "README.md"), ("_en", "README.en.md")):
        readme = guide / filename
        if not readme.is_file():
            errors.append(f"{path}:{marker.lineno}: нет {readme}")
            continue
        text = readme.read_text(encoding="utf-8")
        for key in ("title", "description"):
            value = fields.get(key + suffix)
            expected = f"# {value}\n\n" if key == "title" else f"\n\n{value}\n\n"
            if not value or expected not in text:
                errors.append(f"{path}:{marker.lineno}: {key}{suffix} не соответствует {readme}")
        # У некоторых тестов есть дополнительные кадры из общего helper.
        # Проверяем порядок и содержимое явно заданных шагов, пропускаем динамические значения.
        offset = 0
        for index, call in enumerate(calls, 1):
            values = {item.arg: _literal(item.value) for item in call.keywords}
            label = values.get("label_en") if suffix else _literal(call.args[0]) if call.args else None
            if label and fields.get("component") and not values.get("details"):
                # В справке UI Kit первый заголовок совпадает с названием компонента.
                label = f"# {label}\n" if index == 1 else f"## {label}\n"
            elif label:
                label = f". {label}\n"
            for value in (label, values.get("details" + suffix)):
                if not value:
                    continue
                pos = text.find(value, offset)
                if pos < 0:
                    errors.append(f"{path}:{call.lineno}: текст шага расходится с {readme}. Перезапустите UI-тест")
                    break
                offset = pos + len(value)
    return errors


def _source_errors() -> list[str]:
    # Проверяем и маркеры до обновления README. AST собирает литералы, разбитые на строки.
    errors: list[str] = []
    ui_tests = REPO_ROOT / "tests/ui"
    for pattern in ("e2e/**/test*.py", "desktop/**/test*.py", "design-system/components/*/playwright.spec.py"):
        for path in ui_tests.glob(pattern):
            text = path.read_text(encoding="utf-8")
            if "mark.scenario(" not in text and "mark.ui_component(" not in text:
                continue
            tree = ast.parse(text)
            for function in tree.body:
                if not isinstance(function, (ast.AsyncFunctionDef, ast.FunctionDef)):
                    continue
                for marker in function.decorator_list:
                    if isinstance(marker, ast.Call) and ast.unparse(marker.func) in {
                        "pytest.mark.scenario", "pytest.mark.ui_component",
                    }:
                        errors.extend(_guide_errors(path, function, marker))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                if node.func.attr not in {"step", "scenario", "ui_component"}:
                    continue
                for value in [*node.args, *(item.value for item in node.keywords)]:
                    if isinstance(value, ast.Constant) and isinstance(value.value, str):
                        if match := _FILLER.search(value.value):
                            errors.append(f"{path}:{value.lineno}: {match[0]!r}")
    for source in (REPO_ROOT / "docs/api").glob("*/*.md"):
        if source.name.endswith(".en.md"):
            continue
        translation = source.with_name(source.stem.removesuffix(".ru") + ".en.md")
        if not translation.exists():
            errors.append(f"Отсутствует перевод {translation}")
        else:
            prose = re.sub(r"```.*?```", "", translation.read_text(encoding="utf-8"), flags=re.S)
            if re.search("[а-яё]", prose, re.I):
                errors.append(f"Нужен перевод текста {translation}")
    return errors


def check() -> list[str]:
    errors = _source_errors()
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
                component = _UI / "components/product-landing/product-landing-page.ts"
                keys = set(re.findall(r"""['"](dl_step\d+)['"]""", component.read_text(encoding="utf-8")))
                if not keys:
                    errors.append(f"{label}: не найдены шаги установки")
                for key in sorted(keys):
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
