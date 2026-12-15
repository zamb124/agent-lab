#!/usr/bin/env python3
"""Generate UI Kit hub pages and sync component README stubs into docs/scenarios."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
DS_ROOT = ROOT / "tests" / "ui" / "design-system"
DOCS_HUB = ROOT / "docs" / "scenarios" / "platform" / "ui-kit"


def _load_catalog() -> list[dict[str, str]]:
    raw = yaml.safe_load((DS_ROOT / "catalog.yaml").read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("catalog.yaml root must be a mapping")
    entries = raw.get("components")
    if not isinstance(entries, list):
        raise ValueError("catalog.yaml components must be a list")
    out: list[dict[str, str]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("catalog entry must be a mapping")
        fields: dict[str, str] = {}
        for key in ("component", "status", "tier", "doc_slug"):
            value = entry.get(key)
            if not isinstance(value, str) or not value:
                raise ValueError(f"invalid catalog entry: {entry!r}")
            fields[key] = value
        out.append(fields)
    return out


def _write_hub(*, lang: str) -> None:
    entries = _load_catalog()
    DOCS_HUB.mkdir(parents=True, exist_ok=True)
    en = lang == "en"
    filename = "README.en.md" if en else "README.md"
    title = "Interface reference" if en else "Справочник по интерфейсу"
    intro = (
        "Choose a control to see where it appears and how to read it."
        if en else "Выберите элемент, чтобы увидеть его на экране и разобраться, как им пользоваться."
    )
    links: list[str] = []
    for entry in entries:
        slug = entry["doc_slug"]
        heading = (DOCS_HUB / slug / filename).read_text(encoding="utf-8").splitlines()[0]
        links.append(f"- [{heading.removeprefix('# ')}](../{slug}/)")
    lines = [f"# {title}", "", intro, "", *sorted(links), ""]
    (DOCS_HUB / filename).write_text("\n".join(lines), encoding="utf-8")


def _sync_component_readmes() -> None:
    for entry in _load_catalog():
        slug = entry["doc_slug"]
        src = DS_ROOT / "components" / entry["component"]
        dst = DOCS_HUB / slug
        dst.mkdir(parents=True, exist_ok=True)
        for name in ("README.md", "README.en.md"):
            source = src / name
            target = dst / name
            # Playwright пишет обе локали с кадрами. Заглушки нужны только до
            # первого прогона, иначе make doc стирает ссылки на все снимки.
            if target.is_file() and "![Step " in target.read_text(encoding="utf-8"):
                continue
            if source.is_file():
                target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")


def main() -> None:
    _write_hub(lang="ru")
    _write_hub(lang="en")
    _sync_component_readmes()
    print(f"generate_ui_kit_docs: hub at {DOCS_HUB}")


if __name__ == "__main__":
    main()
