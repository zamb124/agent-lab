"""
Перед сборкой Zensical: деревья build/documentation-ru и build/documentation-en.
Исходники сценариев: docs/scenarios/<service>/<tag>/<slug>/README.md.
В сборке тег — группировка на hub-страницах; URL сценария: …/scenarios/<service>/<slug>/.
Hub тега (например platform/ui-kit): …/scenarios/<service>/<tag>/.
Навигация и learning paths — docs/scenarios/taxonomy.yaml.
"""

from __future__ import annotations

import html
import json
import logging
import re
import shutil
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from core.identity.mcp_clients import (
    AI_CATALOG_PATH,
    PLUGIN_REPOSITORY,
    REGISTRY_NAME,
    REGISTRY_URL,
    RESOURCE_PATH,
    SERVER_CARD_PATH,
)
from core.types import (
    JsonValue,
    parse_json_object,
    parse_json_value,
    require_json_array,
    require_json_object,
)
from scripts.docs.scenario_taxonomy import (
    ScenarioTaxonomy,
    load_scenario_taxonomy,
    service_label,
    tag_label,
    validate_service_tag,
)
from scripts.seo.seo_config import platform_name, seo_base_url

SCENARIOS_ROOT = "scenarios"
MEMORY_PAGES = ("memory/index.md", "memory/api.md", "memory/mcp.md")
ROOT_MARKDOWN_PAGES = ("quickstart.md", "ai-router.md", "mcp.md", *MEMORY_PAGES)
PLATFORM_LOGO_SVG = Path("core/frontend/static/assets/service_logos/frontend_logo.svg")
SERVICE_LOGOS_SRC = Path("core/frontend/static/assets/service_logos")

# Сервис → его логотип из UI-платформы (SPA launcher использует те же SVG).
SERVICE_LOGO_FILES: dict[str, str] = {
    "platform": "frontend_logo.svg",
    "desktop": "frontend_logo.svg",
    "sync": "sync_logo.svg",
    "flows": "agents_logo.svg",
    "worktracker": "worktracker_logo.svg",
    "networkle": "networkle_logo.svg",
    "rag": "rag_logo.svg",
    "frontend": "frontend_logo.svg",
    "office": "documents_logo.svg",
    "wiki": "wiki_logo.svg",
    "shop": "shop_logo.svg",
    "stock": "stock_logo.svg",
    "geo": "geo_logo.svg",
}

RU_BUILD = Path("build/documentation-ru")
EN_BUILD = Path("build/documentation-en")

_NETWORKLE_BRAND_TOKEN_RE = re.compile(r"(?<!Amo)NETWORKLE")


@dataclass(frozen=True)
class ScenarioEntry:
    src_dir: Path
    service: str
    tag: str
    slug: str


def _brand_openapi_json(value: JsonValue) -> JsonValue:
    if isinstance(value, Mapping):
        return {_NETWORKLE_BRAND_TOKEN_RE.sub("NetWorkle", key): _brand_openapi_json(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_brand_openapi_json(item) for item in value]
    if isinstance(value, str):
        return _NETWORKLE_BRAND_TOKEN_RE.sub("NetWorkle", value)
    return value


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _readme_body_after_h1(text: str, fallback_title: str) -> tuple[str, str]:
    lines = text.splitlines()
    title = ""
    body_start = 0
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("#"):
            title = s.lstrip("#").strip()
            body_start = i + 1
            break
    if not title:
        return fallback_title.replace("_", " "), text.strip()
    body = "\n".join(lines[body_start:]).lstrip("\n")
    return title[:200], body


def _write_index_md_from_readme(readme: Path, out: Path) -> None:
    raw = readme.read_text(encoding="utf-8")
    if raw.strip().startswith("---"):
        raise ValueError(
            f"README с YAML-frontmatter не поддерживается для автогенерации index.md: {readme}"
        )
    title, body = _readme_body_after_h1(raw, readme.parent.name)
    title_json = json.dumps(title, ensure_ascii=False)
    out.parent.mkdir(parents=True, exist_ok=True)
    purpose = re.sub(r"^\*\*[^*]+\*\*\s*", "", body.split("\n\n", 1)[0])
    description = _plain_text_excerpt(purpose.replace("**", "").replace("`", ""), limit=165)
    description = description[:1].upper() + description[1:]
    # Учебные маркеры нужны для проверки структуры исходника. На сайте оставляем
    # само действие и способ проверить его результат.
    body = re.sub(
        r"^\*\*(?:Для чего:|Какие проблемы решает:|Purpose:|What for:|Problems it solves:|Problems solved:|"
        + r"Демонстрация результата\.|Result demonstration\.)\*\* +(.)",
        lambda match: match[1].upper(),
        body,
        flags=re.MULTILINE,
    )
    body = re.sub(r"\n{3,}", "\n\n", body)
    _ = out.write_text(
        f"---\ntitle: {title_json}\ndescription: {json.dumps(description, ensure_ascii=False)}\n---\n\n{body}",
        encoding="utf-8",
    )


def _tag_hub_readme(scenarios_src: Path, service: str, tag: str, *, language: str) -> Path | None:
    tag_dir = scenarios_src / service / tag
    if not tag_dir.is_dir():
        return None
    if language == "en":
        en_readme = tag_dir / "README.en.md"
        if en_readme.is_file():
            return en_readme
    readme = tag_dir / "README.md"
    if readme.is_file():
        return readme
    return None


def _publish_tag_hub_pages(
    scenarios_src: Path,
    scenarios_dst: Path,
    *,
    language: str,
) -> None:
    """Публикует hub-страницы тегов (docs/scenarios/<service>/<tag>/README.md → …/<tag>/index.md)."""
    for service_dir in sorted(p for p in scenarios_src.iterdir() if p.is_dir() and not p.name.startswith(".")):
        service = service_dir.name
        for tag_dir in sorted(p for p in service_dir.iterdir() if p.is_dir() and not p.name.startswith(".")):
            tag = tag_dir.name
            if service != "platform" or tag != "ui-kit":
                continue
            readme = _tag_hub_readme(scenarios_src, service, tag, language=language)
            if readme is None:
                continue
            _write_index_md_from_readme(readme, scenarios_dst / service / tag / "index.md")


def _scenario_page_md(svc_dir: Path, slug: str) -> Path:
    """Плоский page-файл: Zensical не делает из dir/index.md отдельную секцию sidebar."""
    return svc_dir / f"{slug}.md"


def _page_title(page_path: Path) -> str:
    """Title из frontmatter сгенерированной markdown-страницы — для titled leaf в sidebar."""
    text = page_path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        raise ValueError(f"страница без YAML frontmatter: {page_path}")
    frontmatter_end = text.find("\n---", 3)
    if frontmatter_end < 0:
        raise ValueError(f"страница: не закрыт YAML frontmatter: {page_path}")
    for line in text[3:frontmatter_end].splitlines():
        if not line.startswith("title:"):
            continue
        raw_title = line.removeprefix("title:").strip()
        if not raw_title:
            raise ValueError(f"страница: пустой title: {page_path}")
        if raw_title.startswith(("'", '"')):
            loaded_title = parse_json_value(raw_title)
            if not isinstance(loaded_title, str):
                raise ValueError(f"страница: title должен быть строкой: {page_path}")
            if not loaded_title.strip():
                raise ValueError(f"страница: пустой title: {page_path}")
            return loaded_title
        return raw_title
    raise ValueError(f"страница: нет поля title: {page_path}")


def _nav_section(title: str, items: list[str]) -> str:
    """TOML inline table, children are serialized project.nav entries."""
    return "{ " + json.dumps(title, ensure_ascii=False) + " = [" + ", ".join(items) + "] }"


def _dest_parts_for_scenario(service: str, slug_name: str) -> tuple[str, ...]:
    return (service, slug_name)


def _collect_scenario_entries(scenarios_root: Path) -> dict[tuple[str, ...], ScenarioEntry]:
    out: dict[tuple[str, ...], ScenarioEntry] = {}
    for service_dir in sorted(p for p in scenarios_root.iterdir() if p.is_dir() and not p.name.startswith(".")):
        service = service_dir.name
        if service == "taxonomy.yaml":
            continue
        for tag_dir in sorted(p for p in service_dir.iterdir() if p.is_dir() and not p.name.startswith(".")):
            tag = tag_dir.name
            for slug_dir in sorted(p for p in tag_dir.iterdir() if p.is_dir() and not p.name.startswith(".")):
                readme = slug_dir / "README.md"
                if not readme.is_file():
                    continue
                slug_name = slug_dir.name
                parts = _dest_parts_for_scenario(service, slug_name)
                if parts in out:
                    raise ValueError(
                        f"Коллизия пути сценариев в сборке: {Path(*parts)!s} — "
                        + f"{out[parts].src_dir} и {slug_dir}"
                    )
                out[parts] = ScenarioEntry(
                    src_dir=slug_dir,
                    service=service,
                    tag=tag,
                    slug=slug_name,
                )
    return out


def _title_from_index_md(page_path: Path) -> str:
    try:
        return _page_title(page_path)
    except ValueError:
        if page_path.name in {"index.md", "README.md"}:
            return page_path.parent.name
        return page_path.stem


def _service_card(service: str, title: str, intro: str, *, home: bool) -> str:
    href = f"scenarios/{service}/" if home else f"{service}/"
    prefix = "" if home else "../"
    icon = ""
    if service in SERVICE_LOGO_FILES:
        logo = SERVICE_LOGO_FILES[service]
        icon = f'<img src="{prefix}assets/service_logos/{logo}" alt="" width="32" height="32">'
    return (
        f'<a class="docs-service" href="{href}">'
        f"{icon}"
        f"<span><strong>{html.escape(title)}</strong>{html.escape(intro)}</span></a>"
    )


def _grouped_sections_for_service(
    taxonomy: ScenarioTaxonomy,
    service: str,
    entries: list[ScenarioEntry],
    scenarios_dst: Path,
    *,
    language: str,
) -> list[tuple[str, list[tuple[str, str]]]]:
    spec = taxonomy.services[service]
    svc_dir = scenarios_dst / service
    by_tag: dict[str, list[ScenarioEntry]] = {}
    for entry in entries:
        by_tag.setdefault(entry.tag, []).append(entry)

    ordered_tags = sorted(
        spec.tags.keys(),
        key=lambda tag_key: (spec.tags[tag_key].order, tag_key),
    )

    sections: list[tuple[str, list[tuple[str, str]]]] = []
    featured = spec.featured_slug
    if featured is not None:
        featured_page = _scenario_page_md(svc_dir, featured)
        if featured_page.is_file():
            featured_heading = "Start here" if language == "en" else "С чего начать"
            sections.append(
                (
                    featured_heading,
                    [(_title_from_index_md(featured_page), f"{featured}/")],
                )
            )

    # Within a topic, put lessons in learning order before standalone reference material.
    sequence = [step.href for path in taxonomy.learning_paths for step in path.steps]
    rank = {href: i for i, href in enumerate(sequence)}

    def lesson_order(entry: ScenarioEntry) -> tuple[int, str]:
        return rank.get(f"scenarios/{service}/{entry.slug}/", len(rank)), entry.slug

    for tag_key in ordered_tags:
        tag_entries = by_tag.get(tag_key, [])
        section_title = tag_label(taxonomy, service, tag_key, language=language)
        tag_hub_index = svc_dir / tag_key / "index.md"
        links: list[tuple[str, str]] = []
        if tag_hub_index.is_file():
            links.append((_title_from_index_md(tag_hub_index), f"{tag_key}/"))
        for entry in sorted(tag_entries, key=lesson_order):
            if featured is not None and entry.slug == featured:
                continue
            page = _scenario_page_md(svc_dir, entry.slug)
            if not page.is_file():
                continue
            links.append((_title_from_index_md(page), f"{entry.slug}/"))
        if not links:
            continue
        sections.append((section_title, links))

    return sections


def _write_scenario_hub_indices(
    taxonomy: ScenarioTaxonomy,
    scenarios_dst: Path,
    entries: dict[tuple[str, ...], ScenarioEntry],
    *,
    language: str,
) -> list[str]:
    """Build the service directory, page sections and sidebar from the same ordered links."""
    ru = language == "ru"
    guides = "Инструкции" if ru else "Guides"
    summary = (
        "Пошаговые инструкции по сервисам Linnex со скриншотами и примерами."
        if ru
        else "Step-by-step guides to Linnex services with screenshots and examples."
    )
    directory = [
        f'---\ntitle: "{guides}"\ndescription: "{summary}"\n---',
        '<div class="docs-services">',
    ]
    home_cards: list[str] = []
    services = ['"scenarios/index.md"']
    developer: list[str] = []
    for service in taxonomy.service_order:
        service_entries = [entry for entry in entries.values() if entry.service == service]
        if not service_entries:
            continue
        spec = taxonomy.services[service]
        title = service_label(taxonomy, service, language=language)
        intro = spec.intro_ru if ru else spec.intro_en
        directory.append(_service_card(service, title, intro, home=False))
        home_cards.append(_service_card(service, title, intro, home=True))
        prefix = f"scenarios/{service}/"
        menu = [json.dumps(prefix + "index.md")]
        lines = [
            "---",
            f"title: {json.dumps(title, ensure_ascii=False)}",
            f"description: {json.dumps(intro, ensure_ascii=False)}",
            "---",
            "",
            intro,
            "",
        ]
        sections = _grouped_sections_for_service(
            taxonomy, service, service_entries, scenarios_dst, language=language
        )
        for heading, links in sections:
            children: list[str] = []
            for _, href in links:
                slug = href.rstrip("/")
                page = (
                    href + "index.md"
                    if (scenarios_dst / service / href / "index.md").is_file()
                    else slug + ".md"
                )
                children.append(json.dumps(prefix + page))
            if links[0][1] == "ui-kit/":
                developer.append(_nav_section(heading, children))
                continue
            menu.append(children[0] if len(children) == 1 else _nav_section(heading, children))
            lines.extend([f"## {heading}", "", '<div class="docs-link-grid">'])
            for label, href in links:
                lines.append(
                    f'<a class="docs-link-card" href="{html.escape(href, quote=True)}">'
                    + f"<span>{html.escape(label)}</span></a>"
                )
            lines.extend(["</div>", ""])
        services.append(_nav_section(title, menu))
        _ = (scenarios_dst / service / "index.md").write_text("\n".join(lines), encoding="utf-8")
    directory.append("</div>")
    _ = (scenarios_dst / "index.md").write_text("\n".join(directory), encoding="utf-8")
    home = scenarios_dst.parent / "index.md"
    _ = home.write_text(
        home.read_text(encoding="utf-8").replace("<!-- services -->", "\n".join(home_cards)),
        encoding="utf-8",
    )
    return [_nav_section(guides, services), *developer]


def _guide_links(language: str) -> dict[str, list[str]]:
    """Страницы продукта и инструкции ссылаются друг на друга из одного списка."""
    source = Path("core/i18n/translations") / language / "frontend_products.json"
    products = parse_json_object(source.read_bytes())
    links: dict[str, list[str]] = {}
    prefix = "/en" if language == "en" else ""
    for slug, product in products.items():
        if not isinstance(product, Mapping) or "guide1_path" not in product:
            continue
        section = product["guide_section"]
        meta_title = product["meta_title"]
        if not isinstance(section, str) or not isinstance(meta_title, str):
            raise ValueError(f"{source}: неверный раздел или заголовок продукта {slug}")
        title = html.escape(meta_title.replace("{platformName}", platform_name()))
        for key in ("guide1_path", "guide2_path"):
            guide = product[key]
            if not isinstance(guide, str):
                raise ValueError(f"{source}: неверный путь {slug}.{key}")
            links.setdefault(guide, []).append(
                f'<a href="{prefix}/{section}/{html.escape(slug)}">{title}</a>'
            )
    return links


def _populate_scenario_index_tree(
    taxonomy: ScenarioTaxonomy,
    scenarios_src: Path,
    scenarios_dst: Path,
    *,
    language: str,
) -> list[str]:
    scenarios_dst.mkdir(parents=True, exist_ok=True)
    entries = _collect_scenario_entries(scenarios_src)
    for entry in entries.values():
        validate_service_tag(taxonomy, entry.service, entry.tag)
        if entry.service not in taxonomy.service_order:
            raise ValueError(f"Нет {entry.service} в service_order")
    _copy_service_screenshots(scenarios_src, scenarios_dst)
    guide_links = _guide_links(language)
    for parts in sorted(entries, key=lambda t: (len(t), t)):
        entry = entries[parts]
        svc_dir = scenarios_dst / entry.service
        svc_dir.mkdir(parents=True, exist_ok=True)
        readme = entry.src_dir / "README.md"
        if language == "en":
            readme = entry.src_dir / "README.en.md"
        page_md = _scenario_page_md(svc_dir, entry.slug)
        _write_index_md_from_readme(readme, page_md)
        related = guide_links.get(f"{entry.service}/{entry.slug}")
        if related:
            heading = "Related products" if language == "en" else "Продукты и решения"
            with page_md.open("a", encoding="utf-8") as stream:
                _ = stream.write(f"\n\n## {heading}\n\n" + "\n".join(f"- {link}" for link in related) + "\n")
        copy_scenario_images(entry.src_dir, svc_dir, slug=entry.slug)
    _publish_tag_hub_pages(scenarios_src, scenarios_dst, language=language)
    return _write_scenario_hub_indices(taxonomy, scenarios_dst, entries, language=language)


def _write_start_here_page(out: Path, taxonomy: ScenarioTaxonomy, *, language: str) -> None:
    ru = language == "ru"
    title = "Маршруты обучения" if ru else "Learning paths"
    intro = (
        "Выберите задачу и пройдите шаги по порядку. В конце каждой инструкции есть ссылка на следующий шаг."
        if ru
        else "Choose a goal and follow the steps in order. Each guide links to the next step."
    )
    lines = ["---", f'title: "{title}"', f'description: "{intro}"', "---", "", intro, ""]
    for path in taxonomy.learning_paths:
        label = path.label_ru if ru else path.label_en
        summary = path.intro_ru if ru else path.intro_en
        lines.extend(
            [f"## {label} {{#{path.path_id}}}", "", summary, "", '<ol class="docs-steps">']
        )
        for i, step in enumerate(path.steps):
            text = html.escape(step.label_ru if ru else step.label_en)
            lines.append(f'<li><a href="{html.escape(step.href, quote=True)}">{text}</a></li>')
            page = out.parent / (step.href.rstrip("/") + ".md")
            if not page.is_file():
                page = out.parent / step.href / "index.md"
            if not page.is_file():
                raise FileNotFoundError(f"{path.path_id}: нет страницы {step.href}")
            if i + 1 < len(path.steps):
                following = path.steps[i + 1]
                caption = following.label_ru if ru else following.label_en
                href = following.href
            else:
                caption = "Все маршруты" if ru else "All learning paths"
                href = "start-here/"
            position = (
                f"Шаг {i + 1} из {len(path.steps)}" if ru else f"Step {i + 1} of {len(path.steps)}"
            )
            relative = Path(href).relative_to(page.parent.relative_to(out.parent), walk_up=True)
            back = Path("start-here").relative_to(page.parent.relative_to(out.parent), walk_up=True)
            with page.open("a", encoding="utf-8") as target:
                _ = target.write(
                    '\n\n<div class="docs-continue">\n'
                    + f'<a href="{back}/#{path.path_id}">{html.escape(label)} · {position}</a>\n'
                    + f'<a href="{relative}/">{html.escape(caption)}</a>\n</div>\n'
                )
        lines.extend(["</ol>", ""])
    _ = out.write_text("\n".join(lines), encoding="utf-8")


def _sync_platform_logo(docs_assets_dir: Path) -> None:
    """Документация использует тот же logo, что platform_brands / frontend SPA."""
    logo_src = _repo_root() / PLATFORM_LOGO_SVG
    if not logo_src.is_file():
        raise FileNotFoundError(f"Нет platform logo для документации: {logo_src}")
    docs_assets_dir.mkdir(parents=True, exist_ok=True)
    _ = shutil.copy2(logo_src, docs_assets_dir / "logo.svg")


def _sync_service_logos(docs_assets_dir: Path) -> None:
    """Иконки сервисов для карточек документации — те же SVG, что в SPA."""
    logos_src = _repo_root() / SERVICE_LOGOS_SRC
    dst_dir = docs_assets_dir / "service_logos"
    dst_dir.mkdir(parents=True, exist_ok=True)
    for logo_name in set(SERVICE_LOGO_FILES.values()):
        src = logos_src / logo_name
        if not src.is_file():
            raise FileNotFoundError(f"Нет логотипа сервиса для документации: {src}")
        _ = shutil.copy2(src, dst_dir / logo_name)


def _copy_optional_subdir(src_root: Path, name: str, dst_root: Path) -> None:
    src = src_root / name
    if src.is_dir():
        _ = shutil.copytree(
            src,
            dst_root / name,
            dirs_exist_ok=False,
            ignore=shutil.ignore_patterns("*.ts"),
        )


DOCS_SHELL_TS = Path("docs/assets/javascripts/documentation-shell.ts")
DOCS_SHELL_OUT = Path("assets/javascripts/documentation-shell.js")


def _transpile_docs_javascripts(dst_root: Path) -> None:
    """docs/assets хранит .ts источники; zensical отдаёт .js — esbuild при стейдже build-дерева."""
    src = _repo_root() / DOCS_SHELL_TS
    if not src.is_file():
        raise FileNotFoundError(f"Нет исходника документационного shell: {src}")
    esbuild = _repo_root() / "node_modules" / ".bin" / "esbuild"
    if not esbuild.is_file():
        # Нативный бинарь платформенного пакета (docs-стейдж образа без node-рантайма)
        candidates = sorted((_repo_root() / "node_modules" / "@esbuild").glob("*/bin/esbuild"))
        esbuild = candidates[0] if candidates else esbuild
    if not esbuild.is_file():
        raise FileNotFoundError(f"Нет esbuild для docs javascripts: {esbuild}; нужен npm install")
    out = dst_root / DOCS_SHELL_OUT
    out.parent.mkdir(parents=True, exist_ok=True)
    _ = subprocess.run(
        [str(esbuild), str(src), "--format=iife", f"--outfile={out}"],
        check=True,
        capture_output=True,
    )


def _copy_openapi_subdir(src_root: Path, dst_root: Path) -> None:
    src = src_root / "openapi"
    if not src.is_dir():
        return
    dst = dst_root / "openapi"
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    for item in src.iterdir():
        target = dst / item.name
        if item.is_dir():
            _ = shutil.copytree(item, target, dirs_exist_ok=False)
            continue
        if item.suffix == ".json":
            try:
                payload = parse_json_object(item.read_bytes())
            except ValueError:
                _ = shutil.copy2(item, target)
                continue
            _ = target.write_text(
                json.dumps(_brand_openapi_json(payload), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        else:
            _ = shutil.copy2(item, target)


def _router_model_examples() -> str:
    """Render the console's read-only examples for both language editions."""
    source = Path("core/ai/router_quickstart.json")
    rows = require_json_array(parse_json_value(source.read_text(encoding="utf-8")))
    tabs: list[str] = []
    for row in map(require_json_object, rows):
        code = require_json_array(row["code"])
        lines = "\n".join(f"    {line}" if line else "" for line in code)
        tabs.append(f'=== "{row["label"]}"\n\n    ```{row["language"]}\n{lines}\n    ```')
    return "\n\n".join(tabs)


def _mcp_endpoint() -> str:
    return seo_base_url() + RESOURCE_PATH


def build_mcp_catalog(language: str, dst_root: Path) -> str:
    """Use the consent labels and the exact public read selection, never tenant data."""
    from core.capabilities.catalog import read_definitions, read_kit_tools
    from core.capabilities.reviews import review_definitions

    labels = parse_json_object(
        (Path("core/i18n/translations") / language / "agent_access.json").read_text(encoding="utf-8")
    )
    header = ("Раздел", "Инструмент", "Действие") if language == "ru" else ("Service", "Tool", "Action")
    kits_header = "| Задача | Права чтения |" if language == "ru" else "| Task | Read permissions |"
    lines = [kits_header, "|---|---|"]
    kits = read_kit_tools()
    examples: list[str] = []
    for key, names in kits.items():
        tools = ", ".join(f"`{tool}`" for tool in names)
        lines.append(f"| [{labels[key]}](mcp-prompts.md#{key}) | {tools} |")
        examples.extend([
            f"### {labels[key]} {{#{key}}}", "",
            f"`{key}` · {tools}", "",
            str(labels["prompt_" + key]), "",
            f"> {labels['example_' + key]}", "",
        ])
    src = Path("docs/en" if language == "en" else "docs") / "mcp-prompts.md"
    guide = src.read_text(encoding="utf-8").replace("<!-- prompt-examples -->", "\n".join(examples))
    _ = (dst_root / src.name).write_text(guide, encoding="utf-8")
    lines.extend(["", "| " + " | ".join(header) + " |", "|---|---|---|"])
    reads = read_definitions(public_only=True)
    proposals = review_definitions()
    catalog = {
        "language": language,
        "endpoint": _mcp_endpoint(),
        "authRequiredForCalls": True,
        "prompts": {"list": "prompts/list", "get": "prompts/get", "authRequiredForGet": True},
        "registry": {"name": REGISTRY_NAME, "url": REGISTRY_URL},
        "pluginRepository": PLUGIN_REPOSITORY,
        "kits": [
            {
                "id": key, "title": labels[key], "tools": list(names),
                "description": labels["prompt_" + key],
                "example": {"name": key, "arguments": {"question": labels["example_" + key]}},
            }
            for key, names in kits.items()
        ],
        "reads": [
            {
                "name": tool,
                "title": labels[tool],
                "description": op.description,
                "inputSchema": op.input_schema,
                "outputSchema": op.output_schema,
            }
            for tool, op in sorted(reads.items())
        ],
        "proposals": [
            {"name": op.require_tool_id(), "title": labels[op.require_tool_id()]}
            for op in proposals
        ],
    }
    _ = (dst_root / "mcp-tools.json").write_text(
        json.dumps(catalog, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    for op in sorted([*reads.values(), *proposals], key=lambda item: item.name):
        tool = op.require_tool_id()
        group = labels["domain_" + str(op.sdk_namespace)]
        lines.append(f"| {group} | `{tool}` | {labels[tool]} |")
    return "\n".join(lines)


def _copy_root_markdown_pages(src_root: Path, dst_root: Path) -> None:
    for page in ROOT_MARKDOWN_PAGES:
        src = src_root / page
        if src.is_file():
            text = src.read_text(encoding="utf-8")
            if src.name == "mcp.md":
                text = text.replace("{{MCP_ENDPOINT}}", _mcp_endpoint())
                text = text.replace("{{MCP_PATH}}", RESOURCE_PATH)
            if page == "mcp.md":
                language = "en" if src_root.name == "en" else "ru"
                text = text.replace("<!-- mcp-catalog -->", build_mcp_catalog(language, dst_root))
                text = text.replace("{{MCP_REGISTRY}}", f"[{REGISTRY_NAME}]({REGISTRY_URL})")
                text = text.replace("{{MCP_PLUGINS}}", PLUGIN_REPOSITORY)
                text = text.replace("{{AI_CATALOG}}", seo_base_url() + AI_CATALOG_PATH)
                text = text.replace("{{SERVER_CARD}}", seo_base_url() + SERVER_CARD_PATH)
            if "<!-- router-models-examples -->" in text:
                text = text.replace("<!-- router-models-examples -->", _router_model_examples())
            target = dst_root / page
            target.parent.mkdir(parents=True, exist_ok=True)
            _ = target.write_text(text, encoding="utf-8")


def _prepare_assets(docs_dir: Path, build_dir: Path) -> None:
    _copy_optional_subdir(docs_dir, "assets", build_dir)
    _sync_platform_logo(build_dir / "assets")
    _sync_service_logos(build_dir / "assets")
    _transpile_docs_javascripts(build_dir)


def _prepare_ru_build_tree(docs_dir: Path, ru_dir: Path, taxonomy: ScenarioTaxonomy) -> list[str]:
    if ru_dir.exists():
        shutil.rmtree(ru_dir)
    ru_dir.mkdir(parents=True)

    index_src = docs_dir / "index.md"
    if not index_src.is_file():
        raise FileNotFoundError(f"Нет корневой страницы документации: {index_src}")
    _ = shutil.copy2(index_src, ru_dir / "index.md")
    _copy_root_markdown_pages(docs_dir, ru_dir)

    scenarios_src = docs_dir / SCENARIOS_ROOT
    scenarios_dst = ru_dir / SCENARIOS_ROOT
    nav = _populate_scenario_index_tree(taxonomy, scenarios_src, scenarios_dst, language="ru")

    _copy_openapi_subdir(docs_dir, ru_dir)
    _prepare_assets(docs_dir, ru_dir)
    return nav


def _prepare_en_build_tree(docs_dir: Path, en_dir: Path, taxonomy: ScenarioTaxonomy) -> list[str]:
    if en_dir.exists():
        shutil.rmtree(en_dir)
    en_dir.mkdir(parents=True)

    en_src = docs_dir / "en"
    en_index = en_src / "index.md"
    if not en_index.is_file():
        raise FileNotFoundError(f"Нет английской корневой страницы: {en_index}")
    _ = shutil.copy2(en_index, en_dir / "index.md")
    _copy_root_markdown_pages(en_src, en_dir)

    _copy_openapi_subdir(docs_dir, en_dir)
    _prepare_assets(docs_dir, en_dir)

    scenarios_src = docs_dir / SCENARIOS_ROOT
    scenarios_dst = en_dir / SCENARIOS_ROOT
    nav = _populate_scenario_index_tree(taxonomy, scenarios_src, scenarios_dst, language="en")
    return nav


def copy_scenario_images(
    src_slug_dir: Path,
    dst_dir: Path,
    *,
    slug: str | None = None,
) -> None:
    """Копировать соседние с README PNG рядом с плоским `{slug}.md` сервиса."""
    legacy_dir = src_slug_dir / "screenshots"
    if legacy_dir.exists():
        raise ValueError(
            f"Legacy screenshot layout запрещён: {legacy_dir}. PNG должны лежать рядом с README.md."
        )
    slug_name = slug if slug is not None else src_slug_dir.name
    src_images = sorted(image for image in src_slug_dir.glob("*.png") if image.is_file())
    src_names = {image.name for image in src_images}
    for stale_image in dst_dir.glob(f"{slug_name}--*.png"):
        if stale_image.name not in src_names:
            stale_image.unlink()
    for image in src_images:
        _ = shutil.copy2(image, dst_dir / image.name)


def _copy_service_screenshots(scenarios_src: Path, scenarios_dst: Path) -> None:
    for service_dir in sorted(p for p in scenarios_src.iterdir() if p.is_dir() and not p.name.startswith(".")):
        shots = service_dir / "screenshots"
        if not shots.is_dir():
            continue
        dst_service_dir = scenarios_dst / service_dir.name
        dst_service_dir.mkdir(parents=True, exist_ok=True)
        dst_shots = dst_service_dir / "screenshots"
        if dst_shots.exists():
            shutil.rmtree(dst_shots)
        _ = shutil.copytree(shots, dst_shots)


def _generate_api_docs() -> None:
    from scripts.docs.openapi_to_markdown import main as generate_markdown

    logger = logging.getLogger(__name__)
    logger.info("Генерация документации API из OpenAPI схем...")

    try:
        generate_markdown()
        logger.info("Документация API сгенерирована")
    except Exception as e:
        logger.warning(f"Не удалось сгенерировать документацию API: {e}")


def _markdown_without_frontmatter(text: str) -> str:
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            return text[end + 4 :].lstrip()
    return text


def _title_from_markdown(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            fm = text[3:end]
            for line in fm.splitlines():
                stripped = line.strip()
                if stripped.startswith("title:"):
                    raw = stripped.split(":", 1)[1].strip()
                    try:
                        return str(parse_json_value(raw))[:200]
                    except ValueError:
                        return raw.strip("'\"")[:200]

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            return stripped.lstrip("#").strip()[:200]
    return path.parent.name.replace("-", " ").title()


def _plain_text_excerpt(markdown: str, limit: int = 220) -> str:
    text = _markdown_without_frontmatter(markdown)
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"^[#>*\-\s`]+", "", text, flags=re.M)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _page_url_for_markdown(path: Path, docs_root: Path, base_url: str) -> str:
    rel = path.relative_to(docs_root)
    if rel.name == "index.md":
        url_path = rel.parent.as_posix()
    else:
        url_path = rel.with_suffix("").as_posix()
    if not url_path or url_path == ".":
        return base_url.rstrip("/") + "/"
    return base_url.rstrip("/") + "/" + url_path.rstrip("/") + "/"


def _iter_llms_pages(docs_root: Path) -> list[Path]:
    pages: list[Path] = []
    for path in sorted(docs_root.rglob("*.md")):
        rel_parts = path.relative_to(docs_root).parts
        if any(part.startswith(".") for part in rel_parts):
            continue
        pages.append(path)
    return pages


def _generate_llms_files(docs_root: Path, language: str, base_url: str) -> None:
    if not docs_root.is_dir():
        return

    platform = platform_name()
    title = (
        f"{platform} Documentation"
        if language == "en"
        else f"Документация {platform}"
    )
    description = (
        f"Explore {platform} learning paths, step-by-step guides and the API reference."
        if language == "en"
        else f"Маршруты обучения, пошаговые инструкции и справочник API платформы {platform}."
    )
    pages = _iter_llms_pages(docs_root)

    llms_lines = [
        f"# {title}",
        "",
        f"> {description}",
        "",
        "## Pages",
        "",
    ]
    full_lines = [f"# {title}", "", description, ""]

    for path in pages:
        markdown = path.read_text(encoding="utf-8")
        page_title = _title_from_markdown(path)
        url = _page_url_for_markdown(path, docs_root, base_url)
        excerpt = _plain_text_excerpt(markdown)
        if excerpt:
            llms_lines.append(f"- [{page_title}]({url}): {excerpt}")
        else:
            llms_lines.append(f"- [{page_title}]({url})")

        full_lines.extend(
            [
                f"## {page_title}",
                "",
                f"Source: {url}",
                "",
                _markdown_without_frontmatter(markdown).strip(),
                "",
            ]
        )

    _ = (docs_root / "llms.txt").write_text(
        "\n".join(llms_lines).rstrip() + "\n", encoding="utf-8"
    )
    _ = (docs_root / "llms-full.txt").write_text(
        "\n".join(full_lines).rstrip() + "\n", encoding="utf-8"
    )


_SITE_URL_RE = re.compile(r'(?m)^site_url = "[^"]*"')
_SITE_NAME_RE = re.compile(r'(?m)^site_name = "[^"]*"')
_SITE_AUTHOR_RE = re.compile(r'(?m)^site_author = "[^"]*"')
_COPYRIGHT_RE = re.compile(r'(?m)^copyright = "[^"]*"')


def _render_zensical_configs(root: Path, menus: dict[str, list[str]]) -> None:
    """``build-zensical.<locale>.toml`` в корне репо: site_url/site_name/
    site_author/copyright из ``scripts.seo.seo_config`` (conf.json) — домен
    и бренд не дублируются в checked-in toml, который становится шаблоном.
    Конфиг рендерится именно в корень: zensical резолвит относительные пути
    (docs_dir, site_dir, custom_dir, extra_css, логотипы) от каталога
    конфига."""
    platform = platform_name()
    base = seo_base_url()
    for locale, site_url in (
        ("ru", f"{base}/documentation/"),
        ("en", f"{base}/documentation/en/"),
    ):
        text = (root / f"zensical.{locale}.toml").read_text(encoding="utf-8")
        docs = root / (RU_BUILD if locale == "ru" else EN_BUILD)
        api = ['"api/index.md"']
        for index in sorted((docs / "api").glob("*/index.md")):
            pages = [index, *sorted(p for p in index.parent.glob("*.md") if p != index)]
            links = [json.dumps(p.relative_to(docs).as_posix()) for p in pages]
            api.append(
                _nav_section(_title_from_markdown(index), links) if len(links) > 1 else links[0]
            )
        guides, *components = menus[locale]
        items = [
            '"index.md"',
            '"start-here.md"',
            guides,
            '"mcp.md"',
            '"mcp-prompts.md"',
            _nav_section("Linnex Memory", [json.dumps(path) for path in MEMORY_PAGES]),
            '"ai-router.md"',
            '"quickstart.md"',
            _nav_section("API", api),
            *components,
        ]
        text = text.replace("[project]", "[project]\nnav = [\n  " + ",\n  ".join(items) + "\n]")
        text = _SITE_URL_RE.sub(f'site_url = "{site_url}"', text)
        text = _SITE_NAME_RE.sub(f'site_name = "{platform}"', text)
        text = _SITE_AUTHOR_RE.sub(f'site_author = "{platform}"', text)
        text = _COPYRIGHT_RE.sub(f'copyright = "{platform}"', text)
        _ = (root / f"build-zensical.{locale}.toml").write_text(text, encoding="utf-8")


def main() -> None:
    root = _repo_root()
    docs_dir = root / "docs"
    if not docs_dir.is_dir():
        raise FileNotFoundError(f"Нет каталога документации: {docs_dir}")

    taxonomy = load_scenario_taxonomy(root)

    ru_path = root / RU_BUILD
    en_path = root / EN_BUILD
    ru_nav = _prepare_ru_build_tree(docs_dir, ru_path, taxonomy)
    en_nav = _prepare_en_build_tree(docs_dir, en_path, taxonomy)

    _generate_api_docs()
    _write_start_here_page(ru_path / "start-here.md", taxonomy, language="ru")
    _write_start_here_page(en_path / "start-here.md", taxonomy, language="en")
    base = seo_base_url()
    _generate_llms_files(ru_path, "ru", f"{base}/documentation/")
    _generate_llms_files(en_path, "en", f"{base}/documentation/en/")
    _render_zensical_configs(root, {"ru": ru_nav, "en": en_nav})


if __name__ == "__main__":
    main()
