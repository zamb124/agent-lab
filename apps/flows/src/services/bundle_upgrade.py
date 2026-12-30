"""Проверенные переходы между поставками без перезаписи локальных изменений."""

from __future__ import annotations

import hashlib
import json

from apps.flows.src.models.flow_config import FlowConfig
from core.errors.boundary import PlatformConflictError

# Отпечатки загруженных конфигураций, включая интерфейс, права и метаданные.
# Идентификатор установки и источник проверяются отдельно (каталог или копия).
_RETURN_SUPPORT = "return_support"
_PREVIOUS = frozenset({
    # The archived 95edd5f6096e bundle with current FlowConfig defaults.
    "90071efcc68752be66ba1beef5005a20ed248dd121203bc43e47af0cdc50dce8",
    "b3222b9a7a005190140d902b230993fb3c9cf86b7a84f538f44a72ce6178369f",
    "37bb247babdfdf2d323eababcf7c06b2f3d36f7297dba81ab9a428bf4b4989cb",
})
_RELEASE = "b41f830a73e78b375d68a1465c769a170bce2e39554762348bb3f826a4cc9b06"


def _revision(config: FlowConfig) -> str:
    content = config.content_signature()
    del content["flow_id"], content["source"]
    encoded = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def _is_previous(config: FlowConfig) -> bool:
    expected_source = "file" if config.flow_id == _RETURN_SUPPORT else "api"
    return config.source == expected_source and _revision(config) in _PREVIOUS


def _section_groups(sections: list[str]) -> str:
    groups = {
        "identity": {"name", "description", "tags"},
        "interface": {"interface"},
        "logic": {"entry", "nodes", "edges", "branches"},
        "notes": {"metadata"},
        "permissions": {"permission", "hidden"},
    }
    selected = [key for key, fields in groups.items() if fields.intersection(sections)]
    if set(sections).difference(*groups.values()):
        selected.append("settings")
    return ",".join(selected)


def require_safe_bundle_update(bundle_id: str, installed: FlowConfig, candidate: FlowConfig) -> None:
    """Вызывается до побочных эффектов. Версию при записи сверяет FlowConfig.publication."""
    if _RETURN_SUPPORT not in (bundle_id, installed.flow_id):
        return
    before = installed.content_signature()
    after = candidate.content_signature()
    if before == after:
        return
    if (
        bundle_id == _RETURN_SUPPORT
        and _is_previous(installed)
        and _revision(candidate) == _RELEASE
    ):
        return
    # Владелец видит разделы расхождения, но не значения переменных и тексты узлов.
    sections = sorted(key for key in before if before[key] != after[key])
    raise PlatformConflictError(
        "Installed flow differs from the approved bundle revision",
        error_code="flow_bundle_modified",
        error_params={
            "sections": ", ".join(sections),
            "change_groups": _section_groups(sections),
            "current_version": installed.version,
        },
    )


async def config_for_next_turn(pinned: FlowConfig) -> FlowConfig:
    """Только новый пользовательский ход. Возобновление прерывания сохраняет снимок."""
    if pinned.is_current or not _is_previous(pinned):
        return pinned
    current = await FlowConfig.current_for_flow(pinned.flow_id)
    if current is None or current.source != pinned.source or _revision(current) != _RELEASE:
        return pinned
    return current
