"""Проверка честного ценового обещания и RU/EN-паритета публичного текста."""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import TypeAdapter

from core.types import JsonObject, JsonValue
from scripts.gates.kit import REPO_ROOT, report

_TRANSLATIONS = REPO_ROOT / "core" / "i18n" / "translations"
_PUBLIC_NAMESPACES = ("landing", "frontend_products", "auth")
_FLOOR_PRICE_RE = re.compile(
    r"(?:\bот\s+\d[\d\s.,]*\s*(?:₽|руб)|\bfrom\s+\d[\d\s.,]*\s*RUB)",
    re.IGNORECASE,
)
_LIMITED_FREE_RE = re.compile(
    r"(?:\b(?:перв\w*|first)\s+\d+[^.!?\n]*(?:бесплат\w*|free)\b)",
    re.IGNORECASE,
)
_UNSUPPORTED_CLAIM_RE = re.compile(
    r"(?:запуск за часы|за минуту|ничего не теряется|сессии не теряются|агент безопасен|не уступа\w+ лучш\w+|launch in hours|within a minute|one-minute|nothing (?:is |gets )?lost|sessions never lost|the agent is safe|match the best)",
    re.IGNORECASE,
)
_HARDCODED_BLOG_CTA_RE = re.compile(r"(?:Начать бесплатно|Start for free)")
_JSON_OBJECT_ADAPTER: TypeAdapter[JsonObject] = TypeAdapter(JsonObject)
_REQUIRED_COPY = {
    "ru": {
        ("auth", "subtitle"): ("бесплат",),
        ("landing", "hero.start_button"): ("бесплат",),
        ("landing", "meta.home_description"): ("вход", "бесплат", "премиум", "оплач"),
        ("landing", "plans.self_description"): ("без абонентской платы", "премиум", "оплач"),
        ("landing", "blog_cta.text"): ("бесплат", "без абонентской платы"),
    },
    "en": {
        ("auth", "subtitle"): ("free",),
        ("landing", "hero.start_button"): ("free",),
        ("landing", "meta.home_description"): ("sign-in", "free", "premium", "paid"),
        ("landing", "plans.self_description"): ("no subscription fee", "premium", "billed"),
        ("landing", "blog_cta.text"): ("free", "no subscription fee"),
    },
}


def _bundle(locale: str, namespace: str) -> tuple[Path, JsonObject]:
    path = _TRANSLATIONS / locale / f"{namespace}.json"
    payload = _JSON_OBJECT_ADAPTER.validate_json(path.read_text(encoding="utf-8"))
    return path, payload


def _flatten(value: JsonValue, prefix: str = "") -> dict[str, str]:
    if isinstance(value, dict):
        flattened: dict[str, str] = {}
        for key, item in value.items():
            nested_key = f"{prefix}.{key}" if prefix else key
            flattened.update(_flatten(item, nested_key))
        return flattened
    if isinstance(value, str):
        return {prefix: value}
    return {}


def _check_namespace(namespace: str, errors: list[str]) -> None:
    ru_path, ru_bundle = _bundle("ru", namespace)
    en_path, en_bundle = _bundle("en", namespace)
    ru_values = _flatten(ru_bundle)
    en_values = _flatten(en_bundle)
    ru_keys = set(ru_values)
    en_keys = set(en_values)
    for key in sorted(ru_keys & en_keys):
        pattern = r"\{[a-zA-Z_][\w.]*\}"
        if sorted(re.findall(pattern, ru_values[key])) != sorted(re.findall(pattern, en_values[key])):
            errors.append(f"{en_path}:{key}: переменные перевода не совпадают с русским текстом")
    for key in sorted(ru_keys - en_keys):
        errors.append(f"{en_path}: отсутствует ключ {key!r}")
    for key in sorted(en_keys - ru_keys):
        errors.append(f"{ru_path}: отсутствует ключ {key!r}")
    for path, values in ((ru_path, ru_values), (en_path, en_values)):
        for key, text in values.items():
            if _FLOOR_PRICE_RE.search(text):
                errors.append(f"{path}:{key}: минимальная публичная цена запрещена: {text!r}")
            if _LIMITED_FREE_RE.search(text):
                errors.append(f"{path}:{key}: бесплатный вход не совмещается с лимитом: {text!r}")
            if _UNSUPPORTED_CLAIM_RE.search(text):
                errors.append(f"{path}:{key}: неподтверждённое абсолютное обещание запрещено: {text!r}")


def _check_required_contract(errors: list[str]) -> None:
    for locale, requirements in _REQUIRED_COPY.items():
        bundles: dict[str, tuple[Path, dict[str, str]]] = {}
        for namespace, _ in requirements:
            if namespace not in bundles:
                path, payload = _bundle(locale, namespace)
                bundles[namespace] = (path, _flatten(payload))
        for (namespace, key), fragments in requirements.items():
            path, values = bundles[namespace]
            text = values.get(key)
            if text is None:
                errors.append(f"{path}: отсутствует обязательный ключ {key!r}")
                continue
            lowered = text.casefold()
            for fragment in fragments:
                if fragment.casefold() not in lowered:
                    errors.append(f"{path}:{key}: нет обязательного честного уточнения {fragment!r}")


def _check_blog_posts(errors: list[str]) -> None:
    for path in sorted((REPO_ROOT / "blog").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        for pattern, message in (
            (_FLOOR_PRICE_RE, "минимальная публичная цена запрещена"),
            (_LIMITED_FREE_RE, "бесплатный вход не совмещается с лимитом"),
            (_UNSUPPORTED_CLAIM_RE, "неподтверждённое абсолютное обещание запрещено"),
        ):
            if pattern.search(text):
                errors.append(f"{path}: {message}")


def main() -> int:
    errors: list[str] = []
    for namespace in _PUBLIC_NAMESPACES:
        _check_namespace(namespace, errors)
    _check_required_contract(errors)
    _check_blog_posts(errors)
    blog_build = REPO_ROOT / "scripts" / "seo" / "blog_build.py"
    if _HARDCODED_BLOG_CTA_RE.search(blog_build.read_text(encoding="utf-8")):
        errors.append(f"{blog_build}: CTA блога должен читаться из landing.blog_cta")
    return report("public_copy", errors)


if __name__ == "__main__":
    raise SystemExit(main())
