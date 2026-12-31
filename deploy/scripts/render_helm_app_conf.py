#!/usr/bin/env python3
"""Собирает deploy/helm/agent-lab/files/app-conf.json из корневого conf.json и overlay.

Артефакт в .gitignore; Helm читает его через .Files.Get — перед helm lint/template/upgrade
без make k8s-* выполните этот скрипт или make render-helm-app-conf.

Канон структуры: только корневой conf.json. Overlay задаёт дельты для Kubernetes;
значение null в overlay удаляет ключ из результата (как JSON Merge Patch).

Использование:
  uv run python -m deploy.scripts.render_helm_app_conf
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from core.config.models import PlatformBrandConfig, ServerConfig
from core.types import JsonObject, parse_json_object, require_json_object


def production_profile(payload: JsonObject) -> tuple[ServerConfig, dict[str, PlatformBrandConfig]]:
    server = ServerConfig.model_validate(payload.get("server", {}))
    if server.env != "production":
        raise ValueError("Ожидался производственный профиль.")
    brands = require_json_object(payload["platform_brands"])
    public = set(brands) - {"localhost", "lvh.me"}
    if not public:
        raise ValueError("Не задан домен оператора.")
    return server, {domain: PlatformBrandConfig.model_validate(brands[domain]) for domain in sorted(public)}


def _deep_overlay(base: JsonObject, overlay: JsonObject) -> JsonObject:
    merged = base.copy()
    for key, value in overlay.items():
        previous = base.get(key)
        if value is None:
            _ = merged.pop(key, None)
        elif isinstance(value, dict) and isinstance(previous, dict):
            merged[key] = _deep_overlay(dict(previous), dict(value))
        else:
            merged[key] = value
    return merged


def main() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    chart_files = repo_root / "deploy" / "helm" / "agent-lab" / "files"
    base_path = repo_root / "conf.json"
    overlay_path = chart_files / "app-conf.k8s-overlay.json"
    out_path = chart_files / "app-conf.json"

    if not base_path.is_file():
        raise SystemExit(f"Не найден канон конфигурации: {base_path}")
    if not overlay_path.is_file():
        raise SystemExit(f"Не найден overlay: {overlay_path}")

    base = parse_json_object(base_path.read_text(encoding="utf-8"))
    overlay = parse_json_object(overlay_path.read_text(encoding="utf-8"))
    merged = _deep_overlay(base, overlay)
    _ = production_profile(merged)

    _ = out_path.write_text(
        json.dumps(merged, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {out_path.relative_to(repo_root)}", file=sys.stderr)


if __name__ == "__main__":
    main()
