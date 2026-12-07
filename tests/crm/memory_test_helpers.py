"""Shared helpers интеграционных тестов agent memory."""

from __future__ import annotations

from httpx2 import AsyncClient, Response

from core.types import JsonObject, parse_json_value, require_json_array, require_json_object


def memory_json(response: Response) -> JsonObject:
    """JSON object CRM API response или assert с телом ошибки."""
    return require_json_object(parse_json_value(response.text, "crm api response"), "crm api response")




def memory_json_items(response: Response, *, field: str = "items") -> list[JsonObject]:
    """Строгий список object-элементов memory/search API ответа."""
    raw_items = require_json_array(memory_json(response).get(field), f"memory response {field}")
    return [require_json_object(item, f"memory response {field} item") for item in raw_items]


async def ensure_memory_namespace(crm_client: AsyncClient, headers: dict[str, str], name: str) -> None:
    """Создаёт namespace памяти из канонического шаблона agent_memory."""
    response = await crm_client.post(
        "/crm/api/v1/namespaces/ensure",
        json={"name": name, "template_id": "agent_memory"},
        headers=headers,
    )
    assert response.status_code == 200, response.text


async def create_memory_entity(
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
    """Создаёт CRM entity и возвращает entity_id."""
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
    entity_id = memory_json(response).get("entity_id")
    assert isinstance(entity_id, str) and entity_id
    return entity_id


async def link_memory_entities(
    crm_client: AsyncClient,
    headers: dict[str, str],
    *,
    namespace: str,
    source_id: str,
    target_id: str,
    relationship_type: str = "supports",
) -> None:
    """Создаёт связь графа памяти."""
    response = await crm_client.post(
        "/crm/api/v1/relationships",
        json={
            "source_entity_id": source_id,
            "target_entity_id": target_id,
            "relationship_type": relationship_type,
            "namespace": namespace,
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text


__all__ = [
    "create_memory_entity",
    "ensure_memory_namespace",
    "link_memory_entities",
    "memory_json",
    "memory_json_items",
]
