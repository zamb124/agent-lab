"""Strict: retrieval-граница скоупов в vector index — chunk-текст приватных фактов не покидает pgvector.

Memory banks — company-visible пространства: namespace-гейт FGA пропускает любого member'а,
поэтому до retrieval-фильтра прямой RAG search читал chunk-текст чужих user/session фактов —
контент, который read-path CRM уже не отдавал, утекал сырым текстом через соседний сервис.
`rag_visibility_filter` сужает выдачу ещё в SQL: attacker видит agent/unstamped контент банка,
но не приватные chunk'и; владелец-субъект видит свои.
"""
from __future__ import annotations

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def crm_app(service_processes):
    return await service_processes.app("crm")


@pytest_asyncio.fixture
async def rag_app(service_processes):
    return await service_processes.app("rag")


async def _seed_memory_bank(crm_di, bank: str, unique_id: str) -> None:
    """Precondition: company-visible memory bank из agent_memory template — типы фактов + банк."""
    from core.context import clear_context, set_context
    from core.models.context_models import Context
    from core.models.identity_models import Company, User

    _ = set_context(
        Context(
            user=User(user_id="seed-service", name="seed"),
            active_company=Company(company_id="system", name="system", subdomain=""),
            session_id=f"seed-bank-{unique_id}",
            channel="test",
            metadata={},
        )
    )
    try:
        _ = await crm_di.namespace_template_service.ensure_namespace_from_template(
            bank, None, "agent_memory"
        )
    finally:
        clear_context()


async def _create_fact(
    client: AsyncClient,
    *,
    bank: str,
    name: str,
    marker: str,
    attributes: dict[str, object] | None = None,
) -> str:
    resp = await client.post(
        "/crm/api/v1/entities",
        json={
            "entity_type": "fact",
            "name": name,
            "description": f"fact body {marker}",
            "namespace": bank,
            **({"attributes": attributes} if attributes else {}),
        },
    )
    assert resp.status_code in (200, 201), f"fact seed failed: {resp.status_code} {resp.text[:300]}"
    entity_id = resp.json().get("entity_id")
    assert isinstance(entity_id, str) and entity_id
    return entity_id


def _contents(search_json: dict[str, object]) -> list[str]:
    results = search_json.get("results")
    if not isinstance(results, list):
        return []
    return [str(item.get("content", "")) for item in results if isinstance(item, dict)]


async def test_direct_rag_search_respects_scope_stamps(
    crm_app,
    rag_app,
    crm_di,
    auth_headers_system,
    auth_headers_system_user2,
    system_user_id: str,
    unique_id: str,
    setup_database_before_tests,
) -> None:
    """Attacker-member direct search по memory bank: приватные chunk'и victim отсутствуют в SQL-выдаче.

    До retrieval-фильтра chunk-текст victim user-scope факта возвращался любому member'у
    компании в обход всей read-path изоляции CRM — единственный remaining leak-вектор памяти.
    """
    _ = setup_database_before_tests
    bank = f"rag-iso-bank-{unique_id}"
    await _seed_memory_bank(crm_di, bank, unique_id)

    ctransport = ASGITransport(app=crm_app)
    async with crm_app.router.lifespan_context(crm_app):
        async with AsyncClient(transport=ctransport, base_url="http://testserver", headers=auth_headers_system) as victim_crm:
            user_marker = f"usrsec{unique_id}"
            agent_marker = f"agtsec{unique_id}"
            plain_marker = f"plnsec{unique_id}"
            await _create_fact(
                victim_crm,
                bank=bank,
                name=f"user-fact-{unique_id}",
                marker=user_marker,
                attributes={"kind": "experience", "scope": "user", "subject_user_id": system_user_id},
            )
            await _create_fact(
                victim_crm,
                bank=bank,
                name=f"agent-fact-{unique_id}",
                marker=agent_marker,
                attributes={"kind": "world", "scope": "agent"},
            )
            await _create_fact(
                victim_crm,
                bank=bank,
                name=f"plain-fact-{unique_id}",
                marker=plain_marker,
                attributes={"kind": "world"},
            )

    rtransport = ASGITransport(app=rag_app)
    async with rag_app.router.lifespan_context(rag_app):
        # attacker — member той же компании: namespace-гейт пропускает, scope-фильтр — нет
        async with AsyncClient(transport=rtransport, base_url="http://testserver", headers=auth_headers_system_user2) as attacker:
            attack = await attacker.post(
                f"/rag/api/v1/namespaces/{bank}/search",
                json={"query": f"fact body {unique_id}", "limit": 50},
            )
            assert attack.status_code == 200, f"search гейт сломался для member'а: {attack.status_code} {attack.text[:200]}"
            contents = _contents(attack.json())
            leaked = [c for c in contents if user_marker in c]
            assert not leaked, (
                f"УТЕЧКА retrieval: chunk-текст чужого user-scope факта в выдаче attacker'а: {leaked}"
            )
            assert any(agent_marker in c for c in contents), (
                f"agent-scope control потерян — фильтр сломал шарибельный контент: {contents}"
            )
            assert any(plain_marker in c for c in contents), (
                f"unstamped control потерян — фильтр сломал доменный контент: {contents}"
            )

        # owner-control: victim видит собственный user-scope chunk
        async with AsyncClient(transport=rtransport, base_url="http://testserver", headers=auth_headers_system) as victim:
            own = await victim.post(
                f"/rag/api/v1/namespaces/{bank}/search",
                json={"query": f"fact body {unique_id}", "limit": 50},
            )
            assert own.status_code == 200, f"owner search: {own.status_code} {own.text[:200]}"
            own_contents = _contents(own.json())
            assert any(user_marker in c for c in own_contents), (
                f"владелец не видит собственный user-scope chunk — фильтр сломал owner path: {own_contents}"
            )


async def test_global_search_respects_scope_stamps(
    rag_app,
    crm_app,
    crm_di,
    auth_headers_system,
    auth_headers_system_user2,
    system_user_id: str,
    unique_id: str,
    setup_database_before_tests,
) -> None:
    """Вторая поверхность: bulk/global search по нескольким namespace'ам — та же изоляция."""
    _ = setup_database_before_tests
    bank = f"rag-glob-bank-{unique_id}"
    await _seed_memory_bank(crm_di, bank, unique_id)

    ctransport = ASGITransport(app=crm_app)
    async with crm_app.router.lifespan_context(crm_app):
        async with AsyncClient(transport=ctransport, base_url="http://testserver", headers=auth_headers_system) as victim_crm:
            user_marker = f"gusr{unique_id}"
            await _create_fact(
                victim_crm,
                bank=bank,
                name=f"global-user-fact-{unique_id}",
                marker=user_marker,
                attributes={"kind": "experience", "scope": "user", "subject_user_id": system_user_id},
            )

    rtransport = ASGITransport(app=rag_app)
    async with rag_app.router.lifespan_context(rag_app):
        async with AsyncClient(transport=rtransport, base_url="http://testserver", headers=auth_headers_system_user2) as attacker:
            attack = await attacker.post(
                "/rag/api/v1/search",
                json={"query": f"fact body {unique_id}", "namespace_ids": [bank], "limit": 50},
            )
            assert attack.status_code == 200, f"global search: {attack.status_code} {attack.text[:200]}"
            # global search группирует результаты по namespace'ам
            body = attack.json()
            all_contents: list[str] = []
            for value in body.values():
                if isinstance(value, dict) and isinstance(value.get("results"), list):
                    all_contents.extend(str(i.get("content", "")) for i in value["results"] if isinstance(i, dict))
                elif isinstance(value, list):
                    for group in value:
                        if isinstance(group, dict) and isinstance(group.get("results"), list):
                            all_contents.extend(str(i.get("content", "")) for i in group["results"] if isinstance(i, dict))
                        elif isinstance(group, dict) and "content" in group:
                            all_contents.append(str(group["content"]))
            leaked = [c for c in all_contents if user_marker in c]
            assert not leaked, (
                f"УТЕЧКА retrieval global: chunk-текст чужого user-scope факта в bulk выдаче: {leaked}"
            )
