# -*- coding: utf-8 -*-
"""Retain и recall памяти агентов: один op_*, обязательный namespace, четыре руки."""

import asyncio

import pytest
from httpx2 import AsyncClient

from core.types import JsonObject
from tests.networkle.memory_test_helpers import (
    create_memory_entity,
    ensure_memory_namespace,
    link_memory_entities,
    memory_json,
    memory_json_items,
)

pytestmark = [
    pytest.mark.no_test_doubles, pytest.mark.usefixtures("networkle_service"), pytest.mark.timeout(180),
]


@pytest.mark.asyncio
async def test_memory_retain_idempotent_and_requires_bank(
    networkle_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    namespace = f"mem-retain-{unique_id}"
    await ensure_memory_namespace(networkle_client, auth_headers_system, namespace)

    body = {
        "namespace": namespace,
        "content": f"User asked about pricing. Agent answered with the tariff table. marker-{unique_id}",
        "idempotency_key": f"turn-1-{unique_id}",
        "title": "LLM window",
    }
    forged = await networkle_client.post(
        "/networkle/api/v1/memory/retain", headers=auth_headers_system,
        json={**body, "metadata": {"memory_retain_task_id": "untrusted"}},
    )
    assert forged.status_code == 409, forged.text
    replies = await asyncio.gather(*(
        networkle_client.post("/networkle/api/v1/memory/retain", json=body, headers=auth_headers_system)
        for _ in range(3)
    ))
    for reply in replies:
        assert reply.status_code == 202, reply.text
    first, = [reply for reply in replies if reply.json()["created"]]
    assert len({(r.json()["note_id"], r.json()["task_id"]) for r in replies}) == 1
    first_payload = memory_json(first)
    note_id = first_payload.get("note_id")
    task_id = first_payload.get("task_id")
    assert isinstance(note_id, str) and note_id
    assert isinstance(task_id, str) and task_id
    assert first_payload.get("created") is True

    for changes in ({"content": "different event"}, {"metadata": {"order": "other"}}):
        conflict = await networkle_client.post(
            "/networkle/api/v1/memory/retain", json={**body, **changes}, headers=auth_headers_system
        )
        assert conflict.status_code == 409, conflict.text
    blank = await networkle_client.post(
        "/networkle/api/v1/memory/retain", json={**body, "content": "  "}, headers=auth_headers_system
    )
    assert blank.status_code in (400, 422), blank.text
    second = await networkle_client.post("/networkle/api/v1/memory/retain", json=body, headers=auth_headers_system)
    assert second.status_code == 202, second.text
    second_payload = memory_json(second)
    assert second_payload.get("note_id") == note_id
    assert second_payload.get("created") is False

    missing_namespace = await networkle_client.post(
        "/networkle/api/v1/memory/retain",
        json={"namespace": "", "content": "x", "idempotency_key": "k"},
        headers=auth_headers_system,
    )
    assert missing_namespace.status_code in (400, 422), missing_namespace.text

    unknown = await networkle_client.post(
        "/networkle/api/v1/memory/retain",
        json={"namespace": f"no-such-{unique_id}", "content": "x", "idempotency_key": "k2"},
        headers=auth_headers_system,
    )
    assert unknown.status_code in (400, 404, 409), unknown.text

    plain_namespace = f"plain-{unique_id}"
    plain = await networkle_client.post(
        "/networkle/api/v1/namespaces",
        json={"name": plain_namespace, "template_id": "sales"},
        headers=auth_headers_system,
    )
    if plain.status_code == 200:
        conflict = await networkle_client.post(
            "/networkle/api/v1/memory/retain",
            json={"namespace": plain_namespace, "content": "x", "idempotency_key": "k3"},
            headers=auth_headers_system,
        )
        assert conflict.status_code == 409, conflict.text


@pytest.mark.asyncio
async def test_memory_recall_four_arms_and_shape(
    networkle_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    namespace = f"mem-recall-{unique_id}"
    await ensure_memory_namespace(networkle_client, auth_headers_system, namespace)

    note_id = await create_memory_entity(
        networkle_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="note",
        name=f"note-{unique_id}",
        description=f"Исходная заметка про тарифы и скидки marker-{unique_id}",
    )
    fact_id = await create_memory_entity(
        networkle_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="fact",
        name=f"fact-pricing-{unique_id}",
        description=f"Компания даёт скидку 15 процентов на годовой тариф marker-{unique_id}",
        attributes={"kind": "world", "source_entity_id": note_id},
        occurred_start="2026-01-10T10:00:00+00:00",
        occurred_end="2026-01-10T11:00:00+00:00",
    )
    _ = await create_memory_entity(
        networkle_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="mental_model",
        name=f"mm-{unique_id}",
        description=f"Как отвечать про скидки: всегда называть точную цифру marker-{unique_id}",
        attributes={"question": f"как отвечать про скидки marker-{unique_id}"},
    )

    recall = await networkle_client.post(
        "/networkle/api/v1/memory/recall",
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
    payload = memory_json(recall)
    assert payload.get("namespace") == namespace
    assert isinstance(payload.get("recall_mission"), str) and payload["recall_mission"]
    namespaces = payload.get("namespaces")
    assert isinstance(namespaces, list)
    assert namespace in namespaces
    items = memory_json_items(recall)
    assert items

    by_id: dict[str, JsonObject] = {}
    for item in items:
        entity_id = item.get("entity_id")
        if isinstance(entity_id, str):
            by_id[entity_id] = item
    assert fact_id in by_id, items
    fact_item = by_id[fact_id]
    assert fact_item.get("entity_type") == "fact"
    match_types = fact_item.get("match_types")
    assert isinstance(match_types, list) and match_types
    assert "time" in match_types
    occurred_start = fact_item.get("occurred_start")
    assert isinstance(occurred_start, str)
    assert occurred_start.startswith("2026-01-10T10:00:00")
    assert fact_item.get("source_note_id") == note_id
    excerpt = fact_item.get("source_excerpt")
    assert isinstance(excerpt, str) and f"marker-{unique_id}" in excerpt

    assert items[0].get("entity_type") == "mental_model"

    no_namespace = await networkle_client.post(
        "/networkle/api/v1/memory/recall",
        json={"namespace": "", "query": "x"},
        headers=auth_headers_system,
    )
    assert no_namespace.status_code in (400, 422), no_namespace.text

    unknown = await networkle_client.post(
        "/networkle/api/v1/memory/recall",
        json={"namespace": f"no-such-{unique_id}", "query": "x"},
        headers=auth_headers_system,
    )
    assert unknown.status_code in (400, 404, 409), unknown.text


@pytest.mark.asyncio
async def test_memory_recall_rejects_inverted_window(
    networkle_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    namespace = f"mem-window-{unique_id}"
    await ensure_memory_namespace(networkle_client, auth_headers_system, namespace)
    inverted = await networkle_client.post(
        "/networkle/api/v1/memory/recall",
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
    networkle_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    """Вытесненное наблюдение уходит из recall; текущая формулировка остаётся."""
    namespace = f"mem-supersede-{unique_id}"
    await ensure_memory_namespace(networkle_client, auth_headers_system, namespace)
    marker = f"prefers-brevity-{unique_id}"

    superseded_obs = await create_memory_entity(
        networkle_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="observation",
        name=f"Ivan prefers short reports {marker}",
        description="Старая формулировка наблюдения о лаконичности.",
    )
    superseding_obs = await create_memory_entity(
        networkle_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="observation",
        name=f"Ivan prefers short reports on Fridays {marker}",
        description="Новая формулировка: лаконичность по пятницам.",
    )
    await link_memory_entities(
        networkle_client,
        auth_headers_system,
        namespace=namespace,
        source_id=superseding_obs,
        target_id=superseded_obs,
        relationship_type="supersedes",
    )

    recall = await networkle_client.post(
        "/networkle/api/v1/memory/recall",
        json={"namespace": namespace, "query": f"Ivan short reports {marker}", "budget": "wide"},
        headers=auth_headers_system,
    )
    assert recall.status_code == 200, recall.text
    items = memory_json_items(recall)
    ids = {
        entity_id
        for item in items
        if isinstance((entity_id := item.get("entity_id")), str)
    }
    assert superseding_obs in ids, f"current observation missing: {items}"
    assert superseded_obs not in ids, f"superseded observation leaked: {items}"


@pytest.mark.asyncio
async def test_memory_access_via_company_key(
    frontend_client: AsyncClient,
    networkle_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    keys = "/frontend/api/api-keys"
    root = "/networkle/api/v1"
    for scopes in (["networkle:read"], ["networkle:read", "networkle:write"]):
        issued = await frontend_client.post(
            keys, headers=auth_headers_system, json={"name": f"Memory {unique_id}", "scopes": scopes},
        )
        assert issued.status_code == 200
        record = memory_json(issued)
        headers = {"Authorization": f"Bearer {record['secret']}"}
        try:
            bank = f"api-{unique_id}"
            catalog = await networkle_client.post(f"{root}/memory/catalog", headers=headers, json={})
            assert catalog.status_code == 200
            result = await networkle_client.post(
                f"{root}/namespaces/ensure", json={"name": bank, "template_id": "agent_memory"}, headers=headers,
            )
            if "networkle:write" in scopes:
                assert result.status_code == 200
                refreshed = await networkle_client.post(f"{root}/memory/catalog", headers=headers, json={})
                assert any(item["namespace"] == bank for item in memory_json_items(refreshed, field="banks"))
            else:
                assert result.status_code in (401, 403)
        finally:
            revoked = await frontend_client.delete(f"{keys}/{record['key_id']}", headers=auth_headers_system)
            assert revoked.status_code in (200, 204)
