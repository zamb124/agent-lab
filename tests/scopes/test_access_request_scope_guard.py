"""Strict: access request не копирует защищённые штампом сущности cross-company (scopes.mdc § Zero-trust).

user/session-scope факт привязан к человеку или сессии исходной компании: копия в чужой
компании — zombie, невидимый всем её членам навсегда, а снятие штампа при копировании —
молчаливая деclassification приватного факта. Guard отвергает заявку на такую сущность
при создании и при approve; защищённые соседи не пересекают границу ни копией, ни именем
в metadata. Единственный путь шаринга — владелец осознанно re-scope'ит факт в agent.
"""
from __future__ import annotations

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def crm_app(service_processes):
    return await service_processes.app("crm")


async def _create_entity(
    client: AsyncClient,
    *,
    unique_id: str,
    name: str,
    attributes: dict[str, object] | None = None,
) -> str:
    resp = await client.post(
        "/crm/api/v1/entities",
        json={
            "entity_type": "note",
            "name": f"{name}-{unique_id}",
            "description": f"{name} body {unique_id}",
            **({"attributes": attributes} if attributes else {}),
        },
    )
    assert resp.status_code in (200, 201), f"entity seed failed: {resp.status_code} {resp.text[:300]}"
    body = resp.json()
    entity_id = body.get("entity_id")
    assert isinstance(entity_id, str) and entity_id
    return entity_id


async def _create_access_request(client: AsyncClient, entity_id: str, unique_id: str) -> tuple[int, dict[str, object]]:
    resp = await client.post(
        "/crm/api/v1/access-requests",
        json={
            "resource_type": "entity",
            "resource_id": entity_id,
            "message": f"need access {unique_id}",
        },
    )
    body = resp.json() if resp.status_code == 200 else {}
    return resp.status_code, body


async def test_create_access_request_on_user_scope_entity_rejected(
    crm_app,
    auth_headers_system,
    system_user_id: str,
    unique_id: str,
    setup_database_before_tests,
) -> None:
    """Заявка на user-scope сущность — 400: копия была бы zombie по построению."""
    _ = setup_database_before_tests
    transport = ASGITransport(app=crm_app)
    async with crm_app.router.lifespan_context(crm_app):
        async with AsyncClient(transport=transport, base_url="http://testserver", headers=auth_headers_system) as client:
            entity_id = await _create_entity(
                client,
                unique_id=unique_id,
                name="private-fact",
                attributes={"scope": "user", "subject_user_id": system_user_id},
            )
            status, _body = await _create_access_request(client, entity_id, unique_id)
            assert status == 400, (
                f"УЯЗВИМОСТЬ: заявка на user-scope сущность принята — zombie-копирование возможно: "
                f"{status}"
            )


async def test_create_access_request_on_unstamped_entity_allowed(
    crm_app,
    auth_headers_system,
    unique_id: str,
    setup_database_before_tests,
) -> None:
    """Контроль: незаштампованная бизнес-сущность — заявка создаётся, фича не сломана."""
    _ = setup_database_before_tests
    transport = ASGITransport(app=crm_app)
    async with crm_app.router.lifespan_context(crm_app):
        async with AsyncClient(transport=transport, base_url="http://testserver", headers=auth_headers_system) as client:
            entity_id = await _create_entity(client, unique_id=unique_id, name="business-note")
            status, body = await _create_access_request(client, entity_id, unique_id)
            assert status == 200, (
                f"заявка на обычную сущность отвергнута — guard сломал access requests: "
                f"{status} {body}"
            )
            assert body.get("status") == "pending"


async def test_approve_rejected_when_entity_stamped_after_request(
    crm_app,
    auth_headers_system,
    system_user_id: str,
    unique_id: str,
    setup_database_before_tests,
) -> None:
    """Legacy-окно: заявка создана на unstamped, затем владелец заштамповал — approve обязан отвергнуть.

    Guard только на create оставлял бы окно: штамп, появившийся после создания заявки,
    превращал бы approve в zombie-копирование. Owner re-scope своей сущности легитимен
    (mutation-ownership), поэтому состояние воспроизводимо честными шагами.
    """
    _ = setup_database_before_tests
    transport = ASGITransport(app=crm_app)
    async with crm_app.router.lifespan_context(crm_app):
        async with AsyncClient(transport=transport, base_url="http://testserver", headers=auth_headers_system) as client:
            entity_id = await _create_entity(client, unique_id=unique_id, name="later-stamped")
            status, body = await _create_access_request(client, entity_id, unique_id)
            assert status == 200, f"precondition: заявка не создана: {status}"
            access_request_id = body.get("access_request_id")
            assert isinstance(access_request_id, str)

            # владелец заштамповывает сущность user-scope (свой штамп — mutation разрешена)
            restamp = await client.put(
                f"/crm/api/v1/entities/{entity_id}",
                json={"attributes": {"scope": "user", "subject_user_id": system_user_id}},
            )
            assert restamp.status_code == 200, (
                f"precondition: owner re-scope отвергнут: {restamp.status_code} {restamp.text[:200]}"
            )

            approve = await client.put(
                f"/crm/api/v1/access-requests/{access_request_id}",
                json={"status": "approved"},
            )
            assert approve.status_code == 400, (
                f"УЯЗВИМОСТЬ: approve заштампованной после заявки сущности прошёл: "
                f"{approve.status_code} {approve.text[:200]}"
            )


async def test_re_scope_to_agent_enables_sharing_and_copy_is_stamp_free(
    crm_app,
    auth_headers_system,
    system_user_id: str,
    unique_id: str,
    setup_database_before_tests,
) -> None:
    """Путь шаринга по канону: владелец re-scope user→agent — заявка проходит, копия без штамп-ключей.

    Доказывает и позитивный сценарий, и strip инвариант: копия — новый артефакт целевой
    компании, не продолжение штампа оригинала (agent-штамп со ссылкой на чужой flow
    был бы шумом, user/session — zombie).
    """
    _ = setup_database_before_tests
    transport = ASGITransport(app=crm_app)
    async with crm_app.router.lifespan_context(crm_app):
        async with AsyncClient(transport=transport, base_url="http://testserver", headers=auth_headers_system) as client:
            entity_id = await _create_entity(
                client,
                unique_id=unique_id,
                name="resharable-fact",
                attributes={"scope": "user", "subject_user_id": system_user_id},
            )
            # заявка на user-scope — отвергнута (guard работает до re-scope)
            status, _ = await _create_access_request(client, entity_id, unique_id)
            assert status == 400, f"precondition: guard не сработал до re-scope: {status}"

            # владелец осознанно declassify: user → agent
            rescope = await client.put(
                f"/crm/api/v1/entities/{entity_id}",
                json={"attributes": {"scope": "agent"}},
            )
            assert rescope.status_code == 200, (
                f"owner re-scope user→agent отвергнут — путь шаринга закрыт: "
                f"{rescope.status_code} {rescope.text[:200]}"
            )

            # теперь заявка легитимна
            status, body = await _create_access_request(client, entity_id, unique_id)
            assert status == 200, f"заявка после re-scope отвергнута: {status} {body}"
            access_request_id = body.get("access_request_id")
            assert isinstance(access_request_id, str)

            approve = await client.put(
                f"/crm/api/v1/access-requests/{access_request_id}",
                json={"status": "approved"},
            )
            assert approve.status_code == 200, (
                f"approve шарибельной сущности отвергнут: {approve.status_code} {approve.text[:200]}"
            )

            # копия: та же компания (intra-company заявка) — ищем по source_entity_id
            entities = await client.post("/crm/api/v1/entities/query", json={"limit": 200})
            assert entities.status_code == 200, f"query: {entities.status_code} {entities.text[:200]}"
            copies = [
                item
                for item in entities.json().get("items", [])
                if item.get("source_entity_id") == entity_id
            ]
            assert len(copies) == 1, f"копия не создана или задублирована: {len(copies)}"
            copy_attributes = copies[0].get("attributes") or {}
            for stamp_key in ("scope", "subject_user_id", "session_id", "flow_id"):
                assert stamp_key not in copy_attributes, (
                    f"УЯЗВИМОСТЬ zombie: копия унаследовала штамп-ключ {stamp_key}: "
                    f"{copy_attributes}"
                )


async def test_protected_neighbor_name_absent_from_shallow_copy_metadata(
    crm_app,
    auth_headers_system,
    system_user_id: str,
    unique_id: str,
    setup_database_before_tests,
) -> None:
    """Имя защищённого соседа не утекает в external_relationships metadata shallow-копии.

    Shallow-copy переносит связи текстом — тот же cross-company канал: утечка имени
    приватного факта эквивалентна утечке факта о его существовании.
    """
    _ = setup_database_before_tests
    transport = ASGITransport(app=crm_app)
    async with crm_app.router.lifespan_context(crm_app):
        async with AsyncClient(transport=transport, base_url="http://testserver", headers=auth_headers_system) as client:
            neighbor_name = f"private-neighbor-{unique_id}"
            neighbor_id = await _create_entity(
                client,
                unique_id=unique_id,
                name="private-neighbor",
                attributes={"scope": "user", "subject_user_id": system_user_id},
            )
            root_id = await _create_entity(client, unique_id=unique_id, name="shareable-root")
            rel = await client.post(
                "/crm/api/v1/relationships",
                json={
                    "source_entity_id": root_id,
                    "target_entity_id": neighbor_id,
                    "relationship_type": "mentions",
                    "weight": 1.0,
                },
            )
            assert rel.status_code in (200, 201), f"precondition: связь не создана: {rel.status_code} {rel.text[:200]}"

            status, body = await _create_access_request(client, root_id, unique_id)
            assert status == 200, f"заявка на unstamped root отвергнута: {status}"
            access_request_id = body.get("access_request_id")
            assert isinstance(access_request_id, str)
            approve = await client.put(
                f"/crm/api/v1/access-requests/{access_request_id}",
                json={"status": "approved"},
            )
            assert approve.status_code == 200, (
                f"approve unstamped root отвергнут: {approve.status_code} {approve.text[:200]}"
            )

            entities = await client.post("/crm/api/v1/entities/query", json={"limit": 200})
            assert entities.status_code == 200, f"query: {entities.status_code} {entities.text[:200]}"
            copies = [
                item
                for item in entities.json().get("items", [])
                if item.get("source_entity_id") == root_id
            ]
            assert len(copies) == 1, f"копия root не создана: {len(copies)}"
            copy_attributes = copies[0].get("attributes") or {}
            external = copy_attributes.get("external_relationships") or []
            leaked = [entry for entry in external if isinstance(entry, dict) and entry.get("target_name") == neighbor_name]
            assert not leaked, (
                f"УЯЗВИМОСТЬ: имя защищённого соседа утекло в metadata копии: {leaked}"
            )
