"""Strict cross-company изоляция: tenancy — внешняя граница всех скоупов (scopes.mdc).

Scope-триумвират живёт внутри компании; FGA tenancy — внешняя стена. Ни один strict
не доказывал, что артефакты company A невидимы из company B: секреты (даже agent-scope
«общие» — общие внутри СВОЕЙ компании), память, RAG-пространства. Caller — owner+admin
company2: максимальные права в СВОЕЙ tenancy не дают ничего в чужой.
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def crm_app(service_processes):
    return await service_processes.app("crm")


@pytest.mark.asyncio
async def _seed_memory_donor_bank(crm_di, unique_id: str) -> None:
    """Precondition: банк из agent_memory template — donor типов памяти для lazy materialization.

    Production получает donor'а из company init; тестовая system-компания — нет,
    поэтому retain в personal падал 500 order-dependent (типы появлялись, только если
    другой тест успевал их материализовать раньше в общей pytest-сессии).
    """
    from core.context import clear_context, set_context
    from core.models.context_models import Context
    from core.models.identity_models import Company, User

    _ = set_context(
        Context(
            user=User(user_id="seed-service", name="seed"),
            active_company=Company(company_id="system", name="system", subdomain=""),
            session_id=f"seed-donor-{unique_id}",
            channel="test",
            metadata={},
        )
    )
    try:
        _ = await crm_di.namespace_template_service.ensure_namespace_from_template(
            f"donor-bank-{unique_id}", None, "agent_memory"
        )
    finally:
        clear_context()


async def test_agent_scope_secret_invisible_cross_company(
    secrets_client,
    secrets_app,
    auth_headers_company2,
    unique_id: str,
    setup_database_before_tests,
) -> None:
    """Agent-scope секрет system-компании не резолвится caller'ом company2 — «общий» не значит «публичный»."""
    _ = setup_database_before_tests
    from core.secrets.models import VariableWriteRequest
    from core.variables.models import VariableValueKind, VariableValuePayload, VariableValueSpec

    variable_key = f"xc_{unique_id}"
    payload = VariableWriteRequest(
        variable_key=variable_key,
        secret=True,
        scope="agent",
        payload=VariableValuePayload(
            base=VariableValueSpec(value_kind=VariableValueKind.STATIC, value=f"xc-val-{unique_id}")
        ),
    )
    create_resp = await secrets_client.post("/secrets/api/v1/variables", json=payload.model_dump(mode="json"))
    assert create_resp.status_code == 200

    transport = ASGITransport(app=secrets_app)
    async with secrets_app.router.lifespan_context(secrets_app):
        async with AsyncClient(
            transport=transport, base_url="http://testserver", headers=auth_headers_company2
        ) as company2_client:
            resolve = await company2_client.post("/secrets/api/v1/variables/resolve", json={})
            assert resolve.status_code == 200
            items = resolve.json()["items"]
            leaked = [item for item in items if item["variable_key"] == variable_key]
            assert leaked == [], f"УТЕЧКА TENANCY: agent-scope секрет чужой компании виден: {leaked}"
            payload_leak = [
                item for item in items
                if item.get("payload") and f"xc-val-{unique_id}" in str(item["payload"])
            ]
            assert payload_leak == [], f"УТЕЧКА TENANCY: payload секрета чужой компании: {payload_leak}"


@pytest.mark.asyncio
async def test_memory_entity_invisible_cross_company(
    frontend_app,
    crm_app,
    secrets_client,
    crm_di,
    auth_headers_system,
    auth_headers_company2,
    system_user_id: str,
    unique_id: str,
    setup_database_before_tests,
) -> None:
    """Заметка памяти system-компании не читается caller'ом company2 — tenancy выше любого scope."""
    _ = setup_database_before_tests
    # precondition: donor-типы памяти в компании — lazy materialization в retain клонирует
    # из любого namespace с типами (в production — банк агента из company init).
    # Иначе retain в personal order-dependent падает 500 на отсутствии donor'а.
    await _seed_memory_donor_bank(crm_di, unique_id)
    # seed: owner system-компании retain в свой personal (допустимая цель записи)
    ftransport = ASGITransport(app=frontend_app)
    async with frontend_app.router.lifespan_context(frontend_app):
        async with AsyncClient(
            transport=ftransport, base_url="http://testserver", headers=auth_headers_system
        ) as owner_frontend:
            resp = await owner_frontend.get("/frontend/api/namespaces/me/personal")
            assert resp.status_code == 200
            owner_ns = resp.json()["name"]

    ctransport = ASGITransport(app=crm_app)
    async with crm_app.router.lifespan_context(crm_app):
        async with AsyncClient(
            transport=ctransport, base_url="http://testserver", headers=auth_headers_system
        ) as owner_crm:
            retain = await owner_crm.post(
                "/crm/api/v1/memory/retain",
                json={
                    "namespace": owner_ns,
                    "content": f"Кросс-тенантный факт {unique_id}",
                    "idempotency_key": f"xc-{unique_id}",
                    "metadata": {"scope": "user", "subject_user_id": system_user_id},
                },
            )
            assert retain.status_code in (200, 202), f"retain: {retain.status_code} {retain.text[:160]}"
            note_id = retain.json()["note_id"]

        async with AsyncClient(
            transport=ctransport, base_url="http://testserver", headers=auth_headers_company2
        ) as company2_crm:
            foreign_read = await company2_crm.get(f"/crm/api/v1/entities/{note_id}")
            assert foreign_read.status_code in (403, 404), (
                f"УТЕЧКА TENANCY: entity читается из company2: "
                f"{foreign_read.status_code} {foreign_read.text[:160]}"
            )


@pytest.mark.asyncio
async def test_rag_namespace_invisible_cross_company(
    rag_app,
    frontend_app,
    auth_headers_system,
    auth_headers_company2,
    setup_database_before_tests,
) -> None:
    """RAG search в namespace system-компании запрещён caller'у company2 — стена tenancy."""
    _ = setup_database_before_tests
    ftransport = ASGITransport(app=frontend_app)
    async with frontend_app.router.lifespan_context(frontend_app):
        async with AsyncClient(
            transport=ftransport, base_url="http://testserver", headers=auth_headers_system
        ) as owner_frontend:
            resp = await owner_frontend.get("/frontend/api/namespaces/me/personal")
            assert resp.status_code == 200
            owner_ns = resp.json()["name"]

    transport = ASGITransport(app=rag_app)
    async with rag_app.router.lifespan_context(rag_app):
        async with AsyncClient(
            transport=transport, base_url="http://testserver", headers=auth_headers_company2
        ) as company2_rag:
            direct = await company2_rag.post(
                f"/rag/api/v1/namespaces/{owner_ns}/search", json={"query": "чужая компания"}
            )
            assert direct.status_code == 403, (
                f"УТЕЧКА TENANCY: RAG чужой компании из company2: "
                f"{direct.status_code} {direct.text[:160]}"
            )
