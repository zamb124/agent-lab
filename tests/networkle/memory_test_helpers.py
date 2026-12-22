"""Shared helpers интеграционных тестов agent memory."""

from __future__ import annotations

from httpx2 import AsyncClient, Response

from core.files.checksum import compute_content_checksum_sha256
from core.types import JsonObject, parse_json_value, require_json_array, require_json_object
from tests.office.access_helpers import upload_txt_document


def memory_json(response: Response) -> JsonObject:
    """JSON object NETWORKLE API response или assert с телом ошибки."""
    return require_json_object(parse_json_value(response.text, "networkle api response"), "networkle api response")




def memory_json_items(response: Response, *, field: str = "items") -> list[JsonObject]:
    """Строгий список object-элементов memory/search API ответа."""
    raw_items = require_json_array(memory_json(response).get(field), f"memory response {field}")
    return [require_json_object(item, f"memory response {field} item") for item in raw_items]


async def ensure_memory_namespace(networkle_client: AsyncClient, headers: dict[str, str], name: str) -> None:
    """Создаёт namespace памяти из канонического шаблона agent_memory."""
    response = await networkle_client.post(
        "/networkle/api/v1/namespaces/ensure",
        json={"name": name, "template_id": "agent_memory"},
        headers=headers,
    )
    assert response.status_code == 200, response.text


async def create_memory_entity(
    networkle_client: AsyncClient,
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
    """Создаёт NETWORKLE entity и возвращает entity_id."""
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
    response = await networkle_client.post("/networkle/api/v1/entities", json=body, headers=headers)
    assert response.status_code == 200, response.text
    entity_id = memory_json(response).get("entity_id")
    assert isinstance(entity_id, str) and entity_id
    return entity_id


async def link_memory_entities(
    networkle_client: AsyncClient,
    headers: dict[str, str],
    *,
    namespace: str,
    source_id: str,
    target_id: str,
    relationship_type: str = "supports",
) -> None:
    """Создаёт связь графа памяти."""
    response = await networkle_client.post(
        "/networkle/api/v1/relationships",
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


IMPORT = "/networkle/api/v1/memory/import"
SUBJECT = "Procurement"


async def upload_evidence(
    office_client: AsyncClient, headers: dict[str, str], catalog: str, title: str, text: str,
    *, end: int | None = None,
) -> JsonObject:
    data = text.encode()
    fid = await upload_txt_document(office_client, headers, catalog_id=catalog, title=title, content=data)
    return {
        "subject": SUBJECT, "start": 0, "end": len(text) if end is None else end,
        "ref": {"file_id": fid, "checksum": compute_content_checksum_sha256(data), "page_start": 0, "page_end": 0},
    }


async def preview_evidence(networkle_client, headers, namespace, selections):
    args = {"namespace": namespace, "selections": selections}
    response = await networkle_client.post(IMPORT, headers=headers, json=args)
    assert response.status_code == 200, response.text
    preview = response.json()
    assert not preview["committed"]
    return {**args, "preview_digest": preview["preview_digest"]}, preview["items"]


async def commit_evidence(networkle_client, headers, args):
    response = await networkle_client.post(IMPORT, headers=headers, json=args)
    assert response.status_code == 200, response.text
    assert response.json()["committed"]
    return response.json()["items"]


async def recall_evidence(networkle_client, headers, namespace):
    response = await networkle_client.post("/networkle/api/v1/memory/recall", headers=headers, json={
        "namespace": namespace, "read_scope": "bank", "query": SUBJECT, "include_source": True,
    })
    assert response.status_code == 200, response.text
    return {item["entity_id"]: item for item in response.json()["items"]}
