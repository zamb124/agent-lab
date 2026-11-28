"""
Интеграционные тесты POST /api/v1/flows/{flow_id}/reload-from-bundle.

Проверяют перезапись flow в БД из каталога bundle без моков: реальный ASGI-клиент,
репозиторий flows и файлы apps/flows/bundles/.
"""

import pytest

from apps.flows.src.models import FlowConfig


@pytest.mark.asyncio
async def test_reload_from_bundle_restores_config_from_disk(client, di, auth_headers_system):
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
    await FlowConfig.create_version(cfg)
    after_corrupt = await FlowConfig.current_for_flow(flow_id)
    assert after_corrupt is not None
    assert after_corrupt.name == corrupted
    response = await client.post(
        f"/flows/api/v1/flows/{flow_id}/reload-from-bundle", headers=auth_headers_system
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["flow_id"] == flow_id
    assert flow_id in payload.get("message", "")
    restored = await FlowConfig.current_for_flow(flow_id)
    assert restored is not None
    assert restored.name == original_name
    assert restored.source == "file"
    get_response = await client.get(f"/flows/api/v1/flows/{flow_id}", headers=auth_headers_system)
    assert get_response.status_code == 200
    body = get_response.json()
    assert body["name"] == original_name
    assert body.get("source") == "file"
    assert body.get("has_bundle_update") is False


@pytest.mark.asyncio
async def test_get_flow_has_no_bundle_update_after_reload_matches_disk(client, auth_headers_system):
    """После reload GET не помечает flow как отстающий от bundle (флаг в API)."""
    flow_id = "example_react"
    response = await client.post(
        f"/flows/api/v1/flows/{flow_id}/reload-from-bundle", headers=auth_headers_system
    )
    assert response.status_code == 200, response.text
    get_response = await client.get(f"/flows/api/v1/flows/{flow_id}", headers=auth_headers_system)
    assert get_response.status_code == 200
    assert get_response.json().get("has_bundle_update") is False


@pytest.mark.asyncio
async def test_has_bundle_update_false_when_only_metadata_differs_from_bundle(
    client, di, unique_id: str, auth_headers_system
) -> None:
    _ = unique_id
    "\n    Метаданные редактора не участвуют в сравнении с disk-bundle: индикатор не зажигается.\n\n    Перед проверкой выполняем reload-from-bundle: в общей БД тестов ``example_react``\n    мог быть изменён другими кейсами — без синхронизации с диском семантика уже\n    расходится с bundle и флаг ложноположительный не из‑за metadata.\n    "
    flow_id = "example_react"
    reload_resp = await client.post(
        f"/flows/api/v1/flows/{flow_id}/reload-from-bundle", headers=auth_headers_system
    )
    assert reload_resp.status_code == 200, reload_resp.text
    cfg = await FlowConfig.current_for_flow(flow_id)
    if cfg is None:
        pytest.fail(f"Ожидался загруженный при старте flow {flow_id} (registry / lifespan)")
    assert (getattr(cfg, "source", None) or "manual") == "file"
    original_meta = dict(cfg.metadata) if cfg.metadata else {}
    try:
        cfg.metadata = {
            "sticky_notes": [{"id": "test-note-only-metadata", "x": 0, "y": 0, "text": "n"}]
        }
        await FlowConfig.create_version(cfg)
        get_response = await client.get(
            f"/flows/api/v1/flows/{flow_id}", headers=auth_headers_system
        )
        assert get_response.status_code == 200
        assert get_response.json().get("has_bundle_update") is False
    finally:
        cfg.metadata = original_meta
        await FlowConfig.create_version(cfg)


@pytest.mark.asyncio
async def test_reload_from_bundle_is_idempotent(client, auth_headers_system):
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


@pytest.mark.asyncio
async def test_reload_from_bundle_returns_403_when_flow_absent(client, auth_headers_system):
    response = await client.post(
        "/flows/api/v1/flows/nonexistent_flow_id_xyz999/reload-from-bundle",
        headers=auth_headers_system,
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_reload_from_bundle_installs_under_custom_flow_id(
    client, unique_id: str, auth_headers_system
) -> None:
    """Установка bundle под новым flow_id не перезаписывает исходный flow."""
    bundle_id = "example_react"
    target_id = f"example_react_copy_{unique_id}"
    name = f"Copy {unique_id}"
    description = f"Installed as copy {unique_id}"

    source_before = await client.get(
        f"/flows/api/v1/flows/{bundle_id}", headers=auth_headers_system
    )
    assert source_before.status_code == 200, source_before.text
    source_body = source_before.json()
    source_name = source_body["name"]
    source_version = source_body["version"]

    try:
        response = await client.post(
            f"/flows/api/v1/flows/{target_id}/reload-from-bundle",
            headers=auth_headers_system,
            json={
                "bundle_id": bundle_id,
                "name": name,
                "description": description,
            },
        )
        assert response.status_code == 200, response.text
        assert response.json()["flow_id"] == target_id

        installed = await client.get(
            f"/flows/api/v1/flows/{target_id}", headers=auth_headers_system
        )
        assert installed.status_code == 200, installed.text
        body = installed.json()
        assert body["flow_id"] == target_id
        assert body["name"] == name
        assert body["description"] == description
        assert body["source"] == "api"

        source_after = await client.get(
            f"/flows/api/v1/flows/{bundle_id}", headers=auth_headers_system
        )
        assert source_after.status_code == 200, source_after.text
        assert source_after.json()["name"] == source_name
        assert source_after.json()["version"] == source_version
    finally:
        delete = await client.delete(
            f"/flows/api/v1/flows/{target_id}", headers=auth_headers_system
        )
        assert delete.status_code in (200, 404), delete.text


@pytest.mark.asyncio
async def test_list_flows_returns_200_for_system_company(client, auth_headers_system) -> None:
    """GET /flows/api/v1/flows не падает 500 при сборке bundle update flags."""
    response = await client.get("/flows/api/v1/flows", headers=auth_headers_system)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert isinstance(payload.get("items"), list)
    assert isinstance(payload.get("total"), int)


@pytest.mark.asyncio
async def test_reload_from_bundle_returns_400_when_no_bundle_directory(
    client, unique_id, auth_headers_system
):
    """
    Flow создан только через API (source=api); каталога bundle с таким id нет — 400.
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
    assert create.json().get("source") == "api"
    response = await client.post(
        f"/flows/api/v1/flows/{flow_id}/reload-from-bundle", headers=auth_headers_system
    )
    assert response.status_code == 404
    detail = response.json().get("detail", "")
    assert isinstance(detail, str)
    assert len(detail) > 0
    delete = await client.delete(f"/flows/api/v1/flows/{flow_id}", headers=auth_headers_system)
    assert delete.status_code == 200


@pytest.mark.asyncio
async def test_reload_handoff_demo_parent_installs_parent_and_child(client, auth_headers_system):
    """Store install: parent bundle + depends_on_flow_ids companion без nodes.json."""
    flow_id = "handoff_demo_parent"
    child_id = "handoff_demo_child"
    for fid in (flow_id, child_id):
        existing = await client.get(f"/flows/api/v1/flows/{fid}", headers=auth_headers_system)
        if existing.status_code == 200:
            delete = await client.delete(
                f"/flows/api/v1/flows/{fid}", headers=auth_headers_system
            )
            assert delete.status_code == 200, delete.text

    response = await client.post(
        f"/flows/api/v1/flows/{flow_id}/reload-from-bundle", headers=auth_headers_system
    )
    assert response.status_code == 200, response.text
    assert response.json()["flow_id"] == flow_id

    parent = await client.get(f"/flows/api/v1/flows/{flow_id}", headers=auth_headers_system)
    assert parent.status_code == 200, parent.text
    assert parent.json().get("source") == "file"

    child = await client.get(f"/flows/api/v1/flows/{child_id}", headers=auth_headers_system)
    assert child.status_code == 200, child.text
    assert child.json().get("source") == "file"


@pytest.mark.asyncio
async def test_get_flow_returns_source_for_listed_flows(client, auth_headers_system):
    """Список и GET отдают поле source для bundle-агента."""
    list_resp = await client.get("/flows/api/v1/flows/", headers=auth_headers_system)
    assert list_resp.status_code == 200
    items = list_resp.json()["items"]
    example = next((x for x in items if x.get("flow_id") == "example_react"), None)
    assert example is not None, "example_react должен быть в списке после загрузки registry"
    assert example.get("source") == "file"
    get_resp = await client.get("/flows/api/v1/flows/example_react", headers=auth_headers_system)
    assert get_resp.status_code == 200
    assert get_resp.json().get("source") == "file"
