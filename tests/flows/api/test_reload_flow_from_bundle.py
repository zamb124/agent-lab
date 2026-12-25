"""
Интеграционные тесты POST /api/v1/flows/{flow_id}/reload-from-bundle.

Проверяют перезапись flow в БД из каталога bundle без моков: реальный ASGI-клиент,
репозиторий flows и файлы apps/flows/bundles/.
"""

from collections.abc import AsyncIterator

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.models import FlowConfig
from apps.frontend.di import FrontendDi
from core.types import parse_json_object, require_json_array, require_json_object
from tests.fixtures.auth import seed_principal
from tests.flows.fixtures.bundles import install_bundle

pytestmark = [pytest.mark.asyncio, pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch]


@pytest.fixture
async def react_headers(
    di: FlowsDi, frontend_di: FrontendDi, unique_id: str,
) -> AsyncIterator[dict[str, str]]:
    """Each destructive reload owns both the HTTP session and the DB tenant."""
    owner = await seed_principal(frontend_di, unique_id=unique_id, roles=["owner"])
    async with owner.context():
        await install_bundle(di, "example_react")
        yield owner.headers


async def test_reload_from_bundle_restores_config_from_disk(
    client: AsyncClient, react_headers: dict[str, str]
) -> None:
    """
    После порчи имени flow в БД reload подтягивает данные из bundle с диска обратно.
    """
    flow_id = "example_react"
    cfg = await FlowConfig.current_for_flow(flow_id)
    if cfg is None:
        pytest.fail(f"Ожидался загруженный при старте flow {flow_id} (registry / lifespan)")
    assert cfg.source == "file"
    original_name = cfg.name
    corrupted = "__CORRUPTED_BY_TEST_RELOAD__"
    cfg.name = corrupted
    assert await FlowConfig.create_version(cfg)
    after_corrupt = await FlowConfig.current_for_flow(flow_id)
    assert after_corrupt is not None
    assert after_corrupt.name == corrupted
    response = await client.post(
        f"/flows/api/v1/flows/{flow_id}/reload-from-bundle", headers=react_headers
    )
    assert response.status_code == 200, response.text
    payload = parse_json_object(response.content)
    assert payload["flow_id"] == flow_id
    message = payload["message"]
    assert isinstance(message, str) and flow_id in message
    restored = await FlowConfig.current_for_flow(flow_id)
    assert restored is not None
    assert restored.name == original_name
    assert restored.source == "file"
    get_response = await client.get(f"/flows/api/v1/flows/{flow_id}", headers=react_headers)
    assert get_response.status_code == 200
    body = parse_json_object(get_response.content)
    assert body["name"] == original_name
    assert body.get("source") == "file"
    assert body.get("has_bundle_update") is False


async def test_get_flow_has_no_bundle_update_after_reload_matches_disk(
    client: AsyncClient, react_headers: dict[str, str]
) -> None:
    """После reload GET не помечает flow как отстающий от bundle (флаг в API)."""
    flow_id = "example_react"
    response = await client.post(
        f"/flows/api/v1/flows/{flow_id}/reload-from-bundle", headers=react_headers
    )
    assert response.status_code == 200, response.text
    get_response = await client.get(f"/flows/api/v1/flows/{flow_id}", headers=react_headers)
    assert get_response.status_code == 200
    assert parse_json_object(get_response.content).get("has_bundle_update") is False


async def test_has_bundle_update_false_when_only_metadata_differs_from_bundle(
    client: AsyncClient, react_headers: dict[str, str]
) -> None:
    """Одни заметки редактора не включают индикатор обновления из каталога."""
    flow_id = "example_react"
    reload_resp = await client.post(
        f"/flows/api/v1/flows/{flow_id}/reload-from-bundle", headers=react_headers
    )
    assert reload_resp.status_code == 200, reload_resp.text
    cfg = await FlowConfig.current_for_flow(flow_id)
    if cfg is None:
        pytest.fail(f"Ожидался загруженный при старте flow {flow_id} (registry / lifespan)")
    assert cfg.source == "file"
    original_meta = dict(cfg.metadata) if cfg.metadata else {}
    try:
        cfg.metadata = {
            "sticky_notes": [{"id": "test-note-only-metadata", "x": 0, "y": 0, "text": "n"}]
        }
        assert await FlowConfig.create_version(cfg)
        get_response = await client.get(
            f"/flows/api/v1/flows/{flow_id}", headers=react_headers
        )
        assert get_response.status_code == 200
        assert parse_json_object(get_response.content).get("has_bundle_update") is False
    finally:
        cfg.metadata = original_meta
        assert await FlowConfig.create_version(cfg)


async def test_reload_from_bundle_is_idempotent(
    client: AsyncClient, auth_headers_system: dict[str, str]
) -> None:
    """Повторный reload неизменённого bundle не создаёт новых версий и файлов.

    ``psy`` — bundle с ``store_card_image``: материализация файлов тоже идемпотентна,
    иначе новый file_id на каждом прогоне делал бы версию отличной.
    """
    flow_id = "psy"
    first_resp = await client.post(
        f"/flows/api/v1/flows/{flow_id}/reload-from-bundle", headers=auth_headers_system
    )
    assert first_resp.status_code == 200, first_resp.text
    first = await FlowConfig.current_for_flow(flow_id)
    assert first is not None
    versions_first = await FlowConfig.list_version_strings_by_version_desc(flow_id)

    second_resp = await client.post(
        f"/flows/api/v1/flows/{flow_id}/reload-from-bundle", headers=auth_headers_system
    )
    assert second_resp.status_code == 200, second_resp.text
    versions_second = await FlowConfig.list_version_strings_by_version_desc(flow_id)

    assert versions_second == versions_first, (
        f"Повторный reload создал дубли версий: {versions_first} → {versions_second}"
    )
    second = await FlowConfig.current_for_flow(flow_id)
    assert second is not None
    assert second.version == first.version
    assert second.store_card_image_url == first.store_card_image_url


async def test_reload_from_bundle_returns_403_when_flow_absent(
    client: AsyncClient, auth_headers_system: dict[str, str]
) -> None:
    response = await client.post(
        "/flows/api/v1/flows/nonexistent_flow_id_xyz999/reload-from-bundle",
        headers=auth_headers_system,
    )
    assert response.status_code == 403


async def test_reload_from_bundle_installs_under_custom_flow_id(
    client: AsyncClient, unique_id: str, react_headers: dict[str, str]
) -> None:
    """Установка bundle под новым flow_id не перезаписывает исходный flow."""
    bundle_id = "example_react"
    target_id = f"example_react_copy_{unique_id}"
    name = f"Copy {unique_id}"
    description = f"Installed as copy {unique_id}"

    source_before = await client.get(
        f"/flows/api/v1/flows/{bundle_id}", headers=react_headers
    )
    assert source_before.status_code == 200, source_before.text
    source_body = parse_json_object(source_before.content)
    source_name = source_body["name"]
    source_version = source_body["version"]

    try:
        response = await client.post(
            f"/flows/api/v1/flows/{target_id}/reload-from-bundle",
            headers=react_headers,
            json={
                "bundle_id": bundle_id,
                "name": name,
                "description": description,
            },
        )
        assert response.status_code == 200, response.text
        assert parse_json_object(response.content)["flow_id"] == target_id

        installed = await client.get(
            f"/flows/api/v1/flows/{target_id}", headers=react_headers
        )
        assert installed.status_code == 200, installed.text
        body = parse_json_object(installed.content)
        assert body["flow_id"] == target_id
        assert body["name"] == name
        assert body["description"] == description
        assert body["source"] == "api"

        source_after = await client.get(
            f"/flows/api/v1/flows/{bundle_id}", headers=react_headers
        )
        assert source_after.status_code == 200, source_after.text
        assert parse_json_object(source_after.content)["name"] == source_name
        assert parse_json_object(source_after.content)["version"] == source_version
    finally:
        delete = await client.delete(
            f"/flows/api/v1/flows/{target_id}", headers=react_headers
        )
        assert delete.status_code in (200, 404), delete.text


async def test_list_flows_returns_200_for_system_company(
    client: AsyncClient, auth_headers_system: dict[str, str]
) -> None:
    """GET /flows/api/v1/flows не падает 500 при сборке bundle update flags."""
    response = await client.get("/flows/api/v1/flows", headers=auth_headers_system)
    assert response.status_code == 200, response.text
    payload = parse_json_object(response.content)
    assert isinstance(payload.get("items"), list)
    assert isinstance(payload.get("total"), int)


async def test_reload_from_bundle_returns_404_when_no_bundle_directory(
    client: AsyncClient, unique_id: str, auth_headers_system: dict[str, str]
) -> None:
    """
    Flow создан только через API (source=api); каталога bundle с таким id нет — 404.
    """
    flow_id = f"api_only_agent_{unique_id}"
    create = await client.post(
        "/flows/api/v1/flows/",
        headers=auth_headers_system,
        json={
            "flow_id": flow_id,
            "name": "API only",
            "entry": "main",
            "nodes": {"main": {"node_type": "llm_node", "prompt": "test", "tools": []}},
            "edges": [{"from_node": "main", "to_node": None}],
        },
    )
    assert create.status_code == 200, create.text
    assert parse_json_object(create.content).get("source") == "api"
    response = await client.post(
        f"/flows/api/v1/flows/{flow_id}/reload-from-bundle", headers=auth_headers_system
    )
    assert response.status_code == 404
    detail = parse_json_object(response.content).get("detail", "")
    assert isinstance(detail, str)
    assert len(detail) > 0
    delete = await client.delete(f"/flows/api/v1/flows/{flow_id}", headers=auth_headers_system)
    assert delete.status_code == 200


async def test_reload_handoff_demo_parent_installs_parent_and_child(
    client: AsyncClient, auth_headers_system: dict[str, str]
) -> None:
    """Store install: parent bundle + depends_on_flow_ids companion без nodes.json."""
    flow_id = "handoff_demo_parent"
    child_id = "handoff_demo_child"
    for fid in (flow_id, child_id):
        existing = await client.get(f"/flows/api/v1/flows/{fid}", headers=auth_headers_system)
        if existing.status_code == 200:
            delete = await client.delete(f"/flows/api/v1/flows/{fid}", headers=auth_headers_system)
            assert delete.status_code == 200, delete.text

    response = await client.post(
        f"/flows/api/v1/flows/{flow_id}/reload-from-bundle", headers=auth_headers_system
    )
    assert response.status_code == 200, response.text
    assert parse_json_object(response.content)["flow_id"] == flow_id

    parent = await client.get(f"/flows/api/v1/flows/{flow_id}", headers=auth_headers_system)
    assert parent.status_code == 200, parent.text
    assert parse_json_object(parent.content).get("source") == "file"

    child = await client.get(f"/flows/api/v1/flows/{child_id}", headers=auth_headers_system)
    assert child.status_code == 200, child.text
    assert parse_json_object(child.content).get("source") == "file"


async def test_get_flow_returns_source_for_listed_flows(
    client: AsyncClient, auth_headers_system: dict[str, str]
) -> None:
    """Список и GET отдают поле source для bundle-агента."""
    list_resp = await client.get("/flows/api/v1/flows/", headers=auth_headers_system)
    assert list_resp.status_code == 200
    items = [
        require_json_object(item)
        for item in require_json_array(parse_json_object(list_resp.content)["items"])
    ]
    example = next((x for x in items if x.get("flow_id") == "example_react"), None)
    assert example is not None, "example_react должен быть в списке после загрузки registry"
    assert example.get("source") == "file"
    get_resp = await client.get("/flows/api/v1/flows/example_react", headers=auth_headers_system)
    assert get_resp.status_code == 200
    assert parse_json_object(get_resp.content).get("source") == "file"
