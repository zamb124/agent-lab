# -*- coding: utf-8 -*-
"""Retain и recall памяти агентов: один op_*, обязательный namespace, четыре руки."""

import pytest
from httpx2 import AsyncClient, Response

from core.types import JsonObject, parse_json_value, require_json_object


def _json(response: Response) -> JsonObject:
    return require_json_object(parse_json_value(response.text, "crm api response"), "crm api response")


async def _ensure_memory_namespace(crm_client: AsyncClient, headers: dict[str, str], name: str) -> None:
    response = await crm_client.post(
        "/crm/api/v1/namespaces/ensure",
        json={"name": name, "template_id": "agent_memory"},
        headers=headers,
    )
    assert response.status_code == 200, response.text


async def _create_entity(
    crm_client: AsyncClient,
    headers: dict[str, str],
    *,
    namespace: str,
    entity_type: str,
    name: str,
    description: str,
    attributes: JsonObject | None = None,
    occurred_start: str | None = None,
    occurred_end: str | None = None,
) -> str:
    body: JsonObject = {
        "entity_type": entity_type,
        "namespace": namespace,
        "name": name,
        "description": description,
    }
    if attributes:
        body["attributes"] = attributes
    if occurred_start:
        body["occurred_start"] = occurred_start
    if occurred_end:
        body["occurred_end"] = occurred_end
    response = await crm_client.post("/crm/api/v1/entities", json=body, headers=headers)
    assert response.status_code == 200, response.text
    entity_id = _json(response).get("entity_id")
    assert isinstance(entity_id, str) and entity_id
    return entity_id


@pytest.mark.asyncio
async def test_memory_retain_idempotent_and_requires_bank(
    crm_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    namespace = f"mem-retain-{unique_id}"
    await _ensure_memory_namespace(crm_client, auth_headers_system, namespace)

    body = {
        "namespace": namespace,
        "content": f"User asked about pricing. Agent answered with the tariff table. marker-{unique_id}",
        "idempotency_key": f"turn-1-{unique_id}",
        "title": "LLM window",
    }
    first = await crm_client.post("/crm/api/v1/memory/retain", json=body, headers=auth_headers_system)
    assert first.status_code == 202, first.text
    first_payload = _json(first)
    note_id = first_payload.get("note_id")
    task_id = first_payload.get("task_id")
    assert isinstance(note_id, str) and note_id
    assert isinstance(task_id, str) and task_id
    assert first_payload.get("created") is True

    second = await crm_client.post("/crm/api/v1/memory/retain", json=body, headers=auth_headers_system)
    assert second.status_code == 202, second.text
    second_payload = _json(second)
    assert second_payload.get("note_id") == note_id
    assert second_payload.get("created") is False

    missing_namespace = await crm_client.post(
        "/crm/api/v1/memory/retain",
        json={"namespace": "", "content": "x", "idempotency_key": "k"},
        headers=auth_headers_system,
    )
    assert missing_namespace.status_code in (400, 422), missing_namespace.text

    unknown = await crm_client.post(
        "/crm/api/v1/memory/retain",
        json={"namespace": f"no-such-{unique_id}", "content": "x", "idempotency_key": "k2"},
        headers=auth_headers_system,
    )
    assert unknown.status_code in (400, 404, 409), unknown.text

    plain_namespace = f"plain-{unique_id}"
    plain = await crm_client.post(
        "/crm/api/v1/namespaces",
        json={"name": plain_namespace, "template_id": "sales"},
        headers=auth_headers_system,
    )
    if plain.status_code == 200:
        conflict = await crm_client.post(
            "/crm/api/v1/memory/retain",
            json={"namespace": plain_namespace, "content": "x", "idempotency_key": "k3"},
            headers=auth_headers_system,
        )
        assert conflict.status_code == 409, conflict.text


@pytest.mark.asyncio
async def test_memory_recall_four_arms_and_shape(
    crm_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    namespace = f"mem-recall-{unique_id}"
    await _ensure_memory_namespace(crm_client, auth_headers_system, namespace)

    note_id = await _create_entity(
        crm_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="note",
        name=f"note-{unique_id}",
        description=f"Исходная заметка про тарифы и скидки marker-{unique_id}",
    )
    fact_id = await _create_entity(
        crm_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="fact",
        name=f"fact-pricing-{unique_id}",
        description=f"Компания даёт скидку 15 процентов на годовой тариф marker-{unique_id}",
        attributes={"kind": "world", "source_entity_id": note_id},
        occurred_start="2026-01-10T10:00:00+00:00",
        occurred_end="2026-01-10T11:00:00+00:00",
    )
    await _create_entity(
        crm_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="mental_model",
        name=f"mm-{unique_id}",
        description=f"Как отвечать про скидки: всегда называть точную цифру marker-{unique_id}",
        attributes={"question": f"как отвечать про скидки marker-{unique_id}"},
    )

    recall = await crm_client.post(
        "/crm/api/v1/memory/recall",
        json={
            "namespace": namespace,
            "query": f"скидка тариф marker-{unique_id}",
            "include_source": True,
            "occurred_start": "2026-01-09T00:00:00+00:00",
            "occurred_end": "2026-01-11T00:00:00+00:00",
        },
        headers=auth_headers_system,
    )
    assert recall.status_code == 200, recall.text
    payload = _json(recall)
    assert payload.get("namespace") == namespace
    assert isinstance(payload.get("recall_mission"), str) and payload["recall_mission"]
    assert namespace in payload.get("namespaces", [])
    items = payload.get("items")
    assert isinstance(items, list) and items

    by_id = {item.get("entity_id"): item for item in items if isinstance(item, dict)}
    assert fact_id in by_id, items
    fact_item = by_id[fact_id]
    assert fact_item.get("entity_type") == "fact"
    assert isinstance(fact_item.get("match_types"), list) and fact_item["match_types"]
    assert "time" in fact_item["match_types"]
    assert fact_item.get("occurred_start", "").startswith("2026-01-10T10:00:00")
    assert fact_item.get("source_note_id") == note_id
    excerpt = fact_item.get("source_excerpt")
    assert isinstance(excerpt, str) and f"marker-{unique_id}" in excerpt

    assert items[0].get("entity_type") == "mental_model"

    no_namespace = await crm_client.post(
        "/crm/api/v1/memory/recall",
        json={"namespace": "", "query": "x"},
        headers=auth_headers_system,
    )
    assert no_namespace.status_code in (400, 422), no_namespace.text

    unknown = await crm_client.post(
        "/crm/api/v1/memory/recall",
        json={"namespace": f"no-such-{unique_id}", "query": "x"},
        headers=auth_headers_system,
    )
    assert unknown.status_code in (400, 404, 409), unknown.text


@pytest.mark.asyncio
async def test_memory_recall_rejects_inverted_window(
    crm_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    namespace = f"mem-window-{unique_id}"
    await _ensure_memory_namespace(crm_client, auth_headers_system, namespace)
    inverted = await crm_client.post(
        "/crm/api/v1/memory/recall",
        json={
            "namespace": namespace,
            "query": "x",
            "occurred_start": "2026-01-11T00:00:00+00:00",
            "occurred_end": "2026-01-10T00:00:00+00:00",
        },
        headers=auth_headers_system,
    )
    assert inverted.status_code in (400, 422), inverted.text


@pytest.mark.asyncio
async def test_memory_recall_drops_superseded_observations(
    crm_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    """Вытесненное наблюдение уходит из recall; текущая формулировка остаётся."""
    namespace = f"mem-supersede-{unique_id}"
    await _ensure_memory_namespace(crm_client, auth_headers_system, namespace)
    marker = f"prefers-brevity-{unique_id}"

    superseded_obs = await _create_entity(
        crm_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="observation",
        name=f"Ivan prefers short reports {marker}",
        description="Старая формулировка наблюдения о лаконичности.",
    )
    superseding_obs = await _create_entity(
        crm_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="observation",
        name=f"Ivan prefers short reports on Fridays {marker}",
        description="Новая формулировка: лаконичность по пятницам.",
    )
    edge = await crm_client.post(
        "/crm/api/v1/relationships",
        json={
            "source_entity_id": superseding_obs,
            "target_entity_id": superseded_obs,
            "relationship_type": "supersedes",
            "namespace": namespace,
        },
        headers=auth_headers_system,
    )
    assert edge.status_code == 200, edge.text

    recall = await crm_client.post(
        "/crm/api/v1/memory/recall",
        json={"namespace": namespace, "query": f"Ivan short reports {marker}", "budget": "wide"},
        headers=auth_headers_system,
    )
    assert recall.status_code == 200, recall.text
    items = _json(recall).get("items")
    assert isinstance(items, list)
    ids = {item.get("entity_id") for item in items if isinstance(item, dict)}
    assert superseding_obs in ids, f"current observation missing: {items}"
    assert superseded_obs not in ids, f"superseded observation leaked: {items}"
