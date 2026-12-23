from __future__ import annotations

import json
from pathlib import Path

from core.types import JsonValue, parse_yaml_value

BUNDLES_DIR = Path("apps/flows/bundles")


def _iter_llm_configs(value: JsonValue):
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "llm" and isinstance(child, dict) and ("provider" in child or "model" in child):
                yield child
            yield from _iter_llm_configs(child)
    elif isinstance(value, list):
        for child in value:
            yield from _iter_llm_configs(child)


def test_bundled_llm_configs_inherit_without_provider_or_model() -> None:
    offenders: list[str] = []

    registry = BUNDLES_DIR.parent / "registry.yaml"
    defaults = parse_yaml_value(registry.read_text(encoding="utf-8"), str(registry))
    assert not list(_iter_llm_configs(defaults)), "Registry must not override the selected model"

    for path in sorted(BUNDLES_DIR.rglob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        for llm in _iter_llm_configs(payload):
            offenders.append(f"{path}: unexpected model selection {sorted(llm.keys())}")

    assert offenders == []
