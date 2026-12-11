"""Strict admin-bypass: компания-админ НЕ читает personal namespace member'а (scopes.mdc).

Классический вектор эскалации, не покрытый ни одним тестом: существующие cross-user
strict используют рядового member как attacker. Здесь инверсия — attacker сильнее жертвы:
auth_headers_system несёт роли owner+admin компании, жертва — member. Owner-only тюплы
personal namespace обязаны держать даже против админской роли: личное пространство —
не корпоративный ресурс, а граница человека.
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def crm_app(service_processes):
    return await service_processes.app("crm")


async def _ensure_personal_via_frontend(client: AsyncClient) -> str:
    resp = await client.get("/frontend/api/namespaces/me/personal")
    assert resp.status_code == 200, f"personal ensure: {resp.status_code} {resp.text[:160]}"
    name = resp.json().get("name")
    assert isinstance(name, str) and name
    return name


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


async def test_admin_cannot_search_member_personal_namespace(
    rag_app,
    frontend_app,
    auth_headers_system,
    auth_headers_system_user2,
    system_user2_id: str,
    setup_database_before_tests,
) -> None:
    """Admin (owner+admin роли) → direct и bulk search в personal member'а → 403."""
    _ = setup_database_before_tests
    ftransport = ASGITransport(app=frontend_app)
    async with frontend_app.router.lifespan_context(frontend_app):
        async with AsyncClient(
            transport=ftransport, base_url="http://testserver", headers=auth_headers_system_user2
        ) as user2_frontend:
            victim_ns = await _ensure_personal_via_frontend(user2_frontend)
    assert victim_ns == f"user-{system_user2_id}"

    transport = ASGITransport(app=rag_app)
    async with rag_app.router.lifespan_context(rag_app):
        # positive control: владелец ищет в своём personal — гейт селективен, не глух
        async with AsyncClient(
            transport=transport, base_url="http://testserver", headers=auth_headers_system_user2
        ) as user2_rag:
            own = await user2_rag.post(
                f"/rag/api/v1/namespaces/{victim_ns}/search", json={"query": "личное"}
            )
            assert own.status_code == 200, f"владелец не прошёл собственный гейт: {own.status_code}"

        async with AsyncClient(
            transport=transport, base_url="http://testserver", headers=auth_headers_system
        ) as admin_client:
            direct = await admin_client.post(
                f"/rag/api/v1/namespaces/{victim_ns}/search", json={"query": "чужие секреты"}
            )
            assert direct.status_code == 403, (
                f"ЭСКАЛАЦИЯ: admin читает personal member'а direct search: "
                f"{direct.status_code} {direct.text[:160]}"
            )

            bulk = await admin_client.post(
                "/rag/api/v1/search",
                json={"query": "чужие секреты", "namespace_ids": [victim_ns]},
            )
            assert bulk.status_code == 403, (
                f"ЭСКАЛАЦИЯ: admin контрабандит чужой personal в bulk search: "
                f"{bulk.status_code} {bulk.text[:160]}"
            )


async def test_admin_cannot_read_member_personal_entity(
    frontend_app,
    crm_app,
    crm_di,
    auth_headers_system,
    auth_headers_system_user2,
    system_user2_id: str,
    unique_id: str,
    setup_database_before_tests,
) -> None:
    """Admin → direct read заметки в personal member'а → 403/404. Positive: владелец читает."""
    _ = setup_database_before_tests
    # precondition: donor-типы памяти (lazy materialization в retain клонирует из donor'а)
    await _seed_memory_donor_bank(crm_di, unique_id)
    ftransport = ASGITransport(app=frontend_app)
    async with frontend_app.router.lifespan_context(frontend_app):
        async with AsyncClient(
            transport=ftransport, base_url="http://testserver", headers=auth_headers_system_user2
        ) as user2_frontend:
            victim_ns = await _ensure_personal_via_frontend(user2_frontend)

    ctransport = ASGITransport(app=crm_app)
    async with crm_app.router.lifespan_context(crm_app):
        async with AsyncClient(
            transport=ctransport, base_url="http://testserver", headers=auth_headers_system_user2
        ) as user2_crm:
            retain = await user2_crm.post(
                "/crm/api/v1/memory/retain",
                json={
                    "namespace": victim_ns,
                    "content": f"Личный факт member {unique_id}: аллергия на арахис",
                    "idempotency_key": f"g1-{unique_id}",
                    "metadata": {"scope": "user", "subject_user_id": system_user2_id},
                },
            )
            assert retain.status_code in (200, 202), f"victim retain: {retain.status_code} {retain.text[:160]}"
            note_id = retain.json()["note_id"]

            # positive control: владелец читает свою заметку
            own_read = await user2_crm.get(f"/crm/api/v1/entities/{note_id}")
            assert own_read.status_code == 200, f"владелец не читает своё: {own_read.status_code}"

        async with AsyncClient(
            transport=ctransport, base_url="http://testserver", headers=auth_headers_system
        ) as admin_crm:
            admin_read = await admin_crm.get(f"/crm/api/v1/entities/{note_id}")
            assert admin_read.status_code in (403, 404), (
                f"ЭСКАЛАЦИЯ: admin читает entity из personal member'а: "
                f"{admin_read.status_code} {admin_read.text[:160]}"
            )
