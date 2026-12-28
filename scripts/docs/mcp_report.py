"""Сверка публичного отчёта после make doc. Запускается отдельно от офлайн-сборки."""

import re
from pathlib import Path
from xml.etree import ElementTree

import httpx2

from core.identity.mcp_clients import REGISTRY_NAME, RESOURCE_PATH
from core.types import JsonObject, parse_json_object, require_json_array, require_json_object
from core.utils.time import parse_instant

ROOT = Path(__file__).resolve().parents[2]
BADGE = Path("assets/images/linnex-mcp-security.svg")
SERVER = f"https://linnex.io{RESOURCE_PATH}"
BOUNCER = "https://agentbouncer.io"
SLUG = "linnex-io-mcp"


def _check_svg(content: bytes) -> str:
    if b"<!" in content or b"<?" in content:
        raise ValueError("Недопустимая декларация в SVG")
    root = ElementTree.fromstring(content)
    allowed = {
        f"{{http://www.w3.org/2000/svg}}{name}"
        for name in ("svg", "rect", "line", "path", "g", "text")
    }
    for element in root.iter():
        if element.tag not in allowed:
            raise ValueError(f"Проверьте элемент SVG {element.tag}")
        for key, value in element.attrib.items():
            if (
                key.lower().startswith("on")
                or key.endswith("href")
                or key == "style"
                or "url(" in value.lower()
            ):
                raise ValueError(f"Проверьте атрибут SVG {key}")
    score = "A+ · 100/100"
    if score not in root.attrib["aria-label"] or score not in root.itertext():
        raise ValueError("Изменилась оценка на бейдже MCP")
    return score


def _report(page: str, url: str) -> JsonObject:
    for block in re.finditer(r'<script type="application/ld\+json">(.*?)</script>', page, re.DOTALL):
        graph = parse_json_object(block.group(1))
        if "@graph" not in graph:
            continue
        for entry in require_json_array(graph["@graph"]):
            article = require_json_object(entry)
            if article.get("@type") == "TechArticle" and article.get("url") == url:
                return article
    raise ValueError(f"Не найден отчёт {url}")


def _check_locale(locale: str, article: JsonObject, url: str, score: str, badge: bytes) -> str:
    headline, description, timestamp = (
        article["headline"],
        article["description"],
        article["dateModified"],
    )
    if not isinstance(headline, str) or REGISTRY_NAME not in headline or "(A+)" not in headline:
        raise ValueError(f"Изменились имя сервера или оценка в {url}")
    if (
        not isinstance(description, str)
        or f"{SERVER} (" not in description
        or "100/100)" not in description
    ):
        raise ValueError(f"Изменились адрес или баллы в {url}")
    if not isinstance(timestamp, str) or article["inLanguage"] != locale:
        raise ValueError(f"Проверьте дату и язык отчёта {url}")
    day = parse_instant(timestamp).date()
    date_label = day.strftime("%d.%m.%Y") if locale == "ru" else f"{day:%b} {day.day}, {day.year}"
    translations = ROOT / "core/i18n/translations" / locale / "landing.json"
    footer = require_json_object(parse_json_object(translations.read_bytes())["footer"])
    folder = ROOT / "documentation-dist"
    if locale == "en":
        folder /= "en"
    if (folder / BADGE).read_bytes() != badge:
        raise ValueError(f"Проверьте копию SVG в {folder}")
    for key, expected in (("mcp_score", score), ("mcp_report", date_label)):
        text = footer[key]
        if not isinstance(text, str) or expected not in text:
            raise ValueError(f"Проверьте {translations} → footer.{key}. Ожидается {expected}")
    for guide in (folder / "mcp/index.html", folder / "memory/mcp/index.html"):
        page = guide.read_text(encoding="utf-8")
        if not all(token in page for token in (score, date_label, url, BADGE.name)):
            raise ValueError(f"Проверьте оценку, дату и ссылку в {guide}")
    return timestamp


def main() -> None:
    badge = (ROOT / "docs" / BADGE).read_bytes()
    score = _check_svg(badge)
    with httpx2.Client(base_url=BOUNCER, timeout=20.0) as client:
        if client.get(f"/api/badge/{SLUG}").raise_for_status().content != badge:
            raise ValueError("Официальный бейдж изменился. Сверьте его с отчётом перед выпуском.")
        times: set[str] = set()
        for locale in ("ru", "en"):
            url = f"{BOUNCER}/{locale}/scan/{SLUG}"
            article = _report(client.get(url).raise_for_status().text, url)
            times.add(_check_locale(locale, article, url, score, badge))
    if len(times) != 1:
        raise ValueError(f"Версии отчёта расходятся {times}")
    print(f"AgentBouncer · {SERVER} · {score} · {times.pop()} · RU + EN")


if __name__ == "__main__":
    main()
