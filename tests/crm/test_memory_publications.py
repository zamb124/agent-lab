"""Сквозной контракт каталога для двух компаний и ограничений записи."""

import pytest
from httpx2 import AsyncClient

from tests.crm.memory_test_helpers import (
    create_memory_entity,
    ensure_memory_namespace,
    memory_json,
    memory_json_items,
)

_MEMORY = "/crm/api/v1/memory"


@pytest.mark.asyncio
async def test_publication_lifecycle(
    crm_client: AsyncClient,
    auth_headers_system: dict[str, str],
    auth_headers_company2: dict[str, str],
    unique_id: str,
) -> None:
    slug = f"book-{unique_id.lower()}"
    source = "https://example.org/book"
    data = {
        "publication_id": slug,
        "revision": 1,
        "title": "Handbook",
        "description": "Edition one",
        "manifest": {
            "articles": [
                {"title": "Entry", "text": "indicator", "source_url": source, "related": [2]},
                {"title": "Entry", "text": "linked", "source_url": source},
            ]
        },
    }
    reader = auth_headers_company2
    owner = auth_headers_system
    forbidden = await crm_client.post(f"{_MEMORY}/publish", json=data, headers=reader)
    assert forbidden.status_code == 403, forbidden.text
    created = await crm_client.post(f"{_MEMORY}/publish", json=data, headers=owner)
    assert created.status_code == 200, created.text
    duplicate = await crm_client.post(f"{_MEMORY}/publish", json=data, headers=owner)
    assert duplicate.status_code == 409, duplicate.text
    catalog = await crm_client.post(f"{_MEMORY}/catalog", json={}, headers=reader)
    assert catalog.status_code == 200, catalog.text
    assert memory_json(catalog)["can_publish"] is False
    assert memory_json(created) in memory_json_items(catalog, field="publications")
    request = {"publication_id": slug, "query": "indicator"}
    result = await crm_client.post(f"{_MEMORY}/read", json=request, headers=reader)
    assert result.status_code == 200, result.text
    assert [i["content"] for i in memory_json_items(result)] == ["indicator", "linked"]
    assert memory_json_items(result)[0]["source_url"] == source
    latest = {**data, "revision": 2, "description": "Edition two"}
    published = await crm_client.post(f"{_MEMORY}/publish", json=latest, headers=owner)
    assert published.status_code == 200, published.text
    pinned = {**request, "revision": 1}
    original = await crm_client.post(f"{_MEMORY}/read", json=pinned, headers=reader)
    assert memory_json(original)["recall_mission"] == "Edition one"
    current = await crm_client.post(f"{_MEMORY}/read", json=request, headers=reader)
    assert memory_json(current)["revision"] == 2
    ref = {"publication_id": slug, "revision": 2}
    withdrawn = await crm_client.post(f"{_MEMORY}/withdraw", json=ref, headers=owner)
    assert withdrawn.status_code == 200, withdrawn.text
    for query in (request, pinned):
        missing = await crm_client.post(f"{_MEMORY}/read", json=query, headers=reader)
        assert missing.status_code == 404, missing.text


@pytest.mark.asyncio
async def test_policy_blocks_retain(
    crm_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    headers = auth_headers_system
    name = f"protected-{unique_id}"
    await ensure_memory_namespace(crm_client, headers, name)
    first = await create_memory_entity(
        crm_client,
        headers,
        namespace=name,
        entity_type="fact",
        attributes={"kind": "world"},
        name="First",
        description="Earlier fact",
    )
    second = await create_memory_entity(
        crm_client,
        headers,
        namespace=name,
        entity_type="fact",
        attributes={"kind": "world"},
        name="Second",
        description="Later fact",
    )
    policy = {"namespace": name, "read_only": True}
    locked = await crm_client.post(f"{_MEMORY}/policy", json=policy, headers=headers)
    assert locked.status_code == 200, locked.text
    catalog = await crm_client.post(f"{_MEMORY}/catalog", json={}, headers=headers)
    assert catalog.status_code == 200, catalog.text
    assert policy in memory_json_items(catalog, field="banks")
    current = await crm_client.post(
        f"{_MEMORY}/policy/get", json={"namespace": name}, headers=headers
    )
    assert memory_json(current) == policy
    graph_write = await crm_client.post(
        "/crm/api/v1/relationships",
        headers=headers,
        json={
            "source_entity_id": first,
            "target_entity_id": second,
            "namespace": name,
            "relationship_type": "supports",
        },
    )
    assert graph_write.status_code == 409, graph_write.text
    entity_write = await crm_client.post(
        "/crm/api/v1/entities",
        headers=headers,
        json={
            "entity_type": "fact",
            "name": "Unwanted",
            "attributes": {"kind": "world"},
            "namespace": name,
        },
    )
    assert entity_write.status_code == 409, entity_write.text
    body = {"namespace": name, "content": "dialog", "idempotency_key": unique_id}
    rejected = await crm_client.post(f"{_MEMORY}/retain", json=body, headers=headers)
    assert rejected.status_code == 409, rejected.text
    unlocked = await crm_client.post(
        f"{_MEMORY}/policy", json={**policy, "read_only": False}, headers=headers
    )
    assert unlocked.status_code == 200, unlocked.text
    accepted = await crm_client.post(f"{_MEMORY}/retain", json=body, headers=headers)
    assert accepted.status_code == 202, accepted.text
