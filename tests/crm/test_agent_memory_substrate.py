# -*- coding: utf-8 -*-
"""Инварианты substrate памяти агента."""

from datetime import UTC, datetime

import pytest
from httpx2 import AsyncClient, Response

from apps.crm.models.api import EntityCreate
from apps.crm.system_templates import NAMESPACE_TEMPLATE_SEEDS, NamespaceTemplateSeed
from core.models.identity_models import NamespaceCRMSettings
from core.types import JsonObject, parse_json_value, require_json_object


def _seed() -> NamespaceTemplateSeed:
    for seed in NAMESPACE_TEMPLATE_SEEDS:
        if seed["template_id"] == "agent_memory":
            return seed
    raise AssertionError("agent_memory template seed is missing")


def test_agent_memory_seed_types_and_settings() -> None:
    seed = _seed()
    type_ids = {item["type_id"] for item in seed["types"]}
    assert {"fact", "observation", "mental_model"} <= type_ids
    settings = seed.get("crm_settings")
    if settings is None:
        raise AssertionError("agent_memory crm_settings are required")
    assert settings["agent_memory_bank"] is True
    assert "flow_id" not in settings
    validated = NamespaceCRMSettings.model_validate(settings)
    assert validated.agent_memory_recall_mission is not None
    assert validated.agent_memory_observation_mission is not None


def test_agent_memory_bank_requires_missions() -> None:
    with pytest.raises(ValueError, match="agent_memory_recall_mission"):
        _ = NamespaceCRMSettings(agent_memory_bank=True)


def test_entity_create_accepts_occurred_window() -> None:
    start = datetime(2025, 1, 1, tzinfo=UTC)
    end = datetime(2025, 1, 2, tzinfo=UTC)
    payload = EntityCreate(
        entity_type="fact",
        namespace="agent-notes",
        name="fact",
        occurred_start=start,
        occurred_end=end,
    )
    assert payload.occurred_start == start
    assert payload.occurred_end == end


def _json_payload(response: Response) -> JsonObject:
    data = parse_json_value(response.text, "crm api response")
    return require_json_object(data, "crm api response")


def _required_str(payload: JsonObject, key: str) -> str:
    value = payload[key]
    if not isinstance(value, str) or value == "":
        raise AssertionError(f"{key} must be a non-empty string")
    return value


@pytest.mark.asyncio
async def test_agent_memory_namespace_ensure_and_types_api(
    crm_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    namespace = f"mem-{unique_id}"
    body = {
        "name": namespace,
        "description": "Память агента теста",
        "template_id": "agent_memory",
    }
    first = await crm_client.post(
        "/crm/api/v1/namespaces/ensure", json=body, headers=auth_headers_system
    )
    assert first.status_code == 200, first.text
    second = await crm_client.post(
        "/crm/api/v1/namespaces/ensure", json=body, headers=auth_headers_system
    )
    assert second.status_code == 200, second.text
    payload = _json_payload(second)
    assert payload["name"] == namespace
    settings = require_json_object(payload["crm_settings"], "crm_settings")
    assert settings["agent_memory_bank"] is True
    assert isinstance(settings["agent_memory_recall_mission"], str)
    assert isinstance(settings["agent_memory_observation_mission"], str)
    assert "flow_id" not in settings

    types_response = await crm_client.get(
        "/crm/api/v1/entity-types",
        params={"namespace": namespace},
        headers=auth_headers_system,
    )
    assert types_response.status_code == 200, types_response.text
    types_payload = require_json_object(
        parse_json_value(types_response.text, "entity types response"),
        "entity types response",
    )
    items = types_payload.get("items", types_payload.get("entity_types", []))
    assert isinstance(items, list)
    type_ids: set[str] = set()
    for item in items:
        if isinstance(item, dict):
            type_id = item.get("type_id")
            if isinstance(type_id, str):
                type_ids.add(type_id)
    assert {"note", "task", "fact", "observation", "mental_model"} <= type_ids


@pytest.mark.asyncio
async def test_fact_occurred_window_roundtrip_and_validation_api(
    crm_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    namespace = f"mem-time-{unique_id}"
    ensure = await crm_client.post(
        "/crm/api/v1/namespaces/ensure",
        json={"name": namespace, "template_id": "agent_memory"},
        headers=auth_headers_system,
    )
    assert ensure.status_code == 200, ensure.text

    start = "2026-01-10T10:00:00+00:00"
    end = "2026-01-10T11:00:00+00:00"
    created = await crm_client.post(
        "/crm/api/v1/entities",
        json={
            "entity_type": "fact",
            "namespace": namespace,
            "name": f"fact-{unique_id}",
            "attributes": {"kind": "world"},
            "occurred_start": start,
            "occurred_end": end,
        },
        headers=auth_headers_system,
    )
    assert created.status_code == 200, created.text
    payload = _json_payload(created)
    assert _required_str(payload, "occurred_start").startswith("2026-01-10T10:00:00")
    assert _required_str(payload, "occurred_end").startswith("2026-01-10T11:00:00")

    invalid = await crm_client.post(
        "/crm/api/v1/entities",
        json={
            "entity_type": "fact",
            "namespace": namespace,
            "name": f"bad-time-{unique_id}",
            "attributes": {"kind": "world"},
            "occurred_start": end,
            "occurred_end": start,
        },
        headers=auth_headers_system,
    )
    assert invalid.status_code == 400, invalid.text
