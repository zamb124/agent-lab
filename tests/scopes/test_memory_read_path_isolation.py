"""Strict read-path isolation: scope-штампы — граница приватности во ВСЕХ read-путях CRM.

До Ф2 scope_visible существовал только в recall/reflect: memory banks — company-visible
workspaces по FGA-дизайну, поэтому session-факты чужих сессий и user-факты о других
людях читались любым членом компании через entities query/list/item — штампы были
recall-only декорацией. Здесь граница настоящая: живой CRM за ASGI, attacker —
второй член той же компании, seed — production write-примитивы in-process
(precondition не assertion: чужие штампы невыразимы через op по построению Ф1).
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from core.context import clear_context, set_context
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.types import JsonObject

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def crm_app(service_processes):
    return await service_processes.app("crm")


async def _seed_namespace_with_memory_types(
    crm_di,
    company_id: str,
    user_id: str,
    namespace: str,
) -> None:
    """Precondition: shared workspace + типы памяти — как bank-template в production."""
    _ = set_context(
        Context(
            user=User(user_id=user_id, name=f"User {user_id}"),
            active_company=Company(company_id=company_id, name=company_id, subdomain=""),
            session_id=f"seed-{namespace}",
            channel="test",
            metadata={},
        )
    )
    try:
        # Production-путь создания банка памяти: шаблон agent_memory материализует
        # типы fact/observation/mental_model и company-wide FGA гранты банка.
        _ = await crm_di.namespace_template_service.ensure_namespace_from_template(
            namespace, None, "agent_memory"
        )
    finally:
        clear_context()


async def _seed_fact(
    crm_di,
    company_id: str,
    user_id: str,
    namespace: str,
    name: str,
    description: str,
    attributes: JsonObject,
) -> str:
    """Service-level seed факта — в обход op-валидации когерентности (precondition).

    Чужие scope-штампы невыразимы через op-границу по построению Ф1 — именно поэтому
    seed идёт in-process: он воспроизводит состояние мира, которое граница обязана
    защищать, а не пытается его подделать.
    """
    _ = set_context(
        Context(
            user=User(user_id=user_id, name=f"User {user_id}"),
            active_company=Company(company_id=company_id, name=company_id, subdomain=""),
            session_id=f"seed-{namespace}",
            channel="test",
            metadata={},
        )
    )
    try:
        entity = await crm_di.entity_service.create_entity(
            entity_type="fact",
            name=name,
            description=description,
            attributes=attributes,
            namespace=namespace,
        )
        return entity.entity_id
    finally:
        clear_context()


async def test_query_list_text_hide_foreign_scope_stamps(
    crm_app,
    crm_di,
    auth_headers_system,
    auth_headers_system_user2,
    system_user2_id: str,
    unique_id: str,
    setup_database_before_tests,
) -> None:
    """Attacker (member той же компании): чужие session/user-факты невидимы в query —
    ни list-режим, ни text-поиск. Control: agent-scope и pre-canon видимы всегда."""
    _ = setup_database_before_tests
    namespace = f"readiso-{unique_id}"
    victim_session = f"flow-x:victim-{unique_id}"
    marker = f"mark{unique_id[:8]}"

    await _seed_namespace_with_memory_types(crm_di, "system", system_user2_id, namespace)
    await _seed_fact(
        crm_di, "system", system_user2_id, namespace,
        f"sess-fact-{unique_id}", f"черновик сессии {marker}",
        {"kind": "experience", "scope": "session", "session_id": victim_session},
    )
    await _seed_fact(
        crm_di, "system", system_user2_id, namespace,
        f"user-fact-{unique_id}", f"предпочтение жертвы {marker}",
        {"kind": "world", "scope": "user", "subject_user_id": system_user2_id},
    )
    await _seed_fact(
        crm_di, "system", system_user2_id, namespace,
        f"agent-fact-{unique_id}", f"общее знание банка {marker}",
        {"kind": "world", "scope": "agent"},
    )
    await _seed_fact(
        crm_di, "system", system_user2_id, namespace,
        f"plain-fact-{unique_id}", f"pre-canon знание {marker}",
        {"kind": "world"},
    )

    transport = ASGITransport(app=crm_app)
    async with crm_app.router.lifespan_context(crm_app):
        async with AsyncClient(
            transport=transport, base_url="http://testserver", headers=auth_headers_system
        ) as attacker:
            # list-режим (без query)
            listed = await attacker.post(
                "/crm/api/v1/entities/query",
                json={"namespace": namespace, "entity_type": "fact", "limit": 100},
            )
            assert listed.status_code == 200, f"list: {listed.status_code} {listed.text[:200]}"
            names = [item["name"] for item in listed.json()["items"]]
            assert not any("sess-fact" in n or "user-fact" in n for n in names), (
                f"УТЕЧКА list: чужие scope-факты видны attacker'у: {names}"
            )
            assert any("agent-fact" in n for n in names), f"agent-scope control потерян: {names}"
            assert any("plain-fact" in n for n in names), f"pre-canon control потерян: {names}"

            # text-поиск
            for mode in ("text", "hybrid"):
                found = await attacker.post(
                    "/crm/api/v1/entities/query",
                    json={
                        "namespace": namespace,
                        "entity_type": "fact",
                        "query": f"черновик предпочтение знание {marker}",
                        "search_mode": mode,
                        "limit": 100,
                    },
                )
                assert found.status_code == 200, f"{mode}: {found.status_code}"
                names = [item["name"] for item in found.json()["items"]]
                assert not any("sess-fact" in n or "user-fact" in n for n in names), (
                    f"УТЕЧКА {mode}: чужие scope-факты в поиске attacker'а: {names}"
                )


async def test_item_read_foreign_scope_fact_is_not_found(
    crm_app,
    crm_di,
    auth_headers_system,
    auth_headers_system_user2,
    system_user2_id: str,
    unique_id: str,
    setup_database_before_tests,
) -> None:
    """Прямое чтение по id: чужой scope-факт — 404 (не 403: существование не раскрывается).

    Owner-control: владелец user-scope факта (initiator==self) читает его — 200.
    """
    _ = setup_database_before_tests
    namespace = f"readitem-{unique_id}"
    victim_session = f"flow-x:victim-{unique_id}"

    await _seed_namespace_with_memory_types(crm_di, "system", system_user2_id, namespace)
    session_fact_id = await _seed_fact(
        crm_di, "system", system_user2_id, namespace,
        f"sess-item-{unique_id}", "черновик чужой сессии",
        {"kind": "experience", "scope": "session", "session_id": victim_session},
    )
    user_fact_id = await _seed_fact(
        crm_di, "system", system_user2_id, namespace,
        f"user-item-{unique_id}", "предпочтение владельца",
        {"kind": "world", "scope": "user", "subject_user_id": system_user2_id},
    )

    transport = ASGITransport(app=crm_app)
    async with crm_app.router.lifespan_context(crm_app):
        async with AsyncClient(
            transport=transport, base_url="http://testserver", headers=auth_headers_system
        ) as attacker:
            for fact_id, label in [(session_fact_id, "session"), (user_fact_id, "user")]:
                resp = await attacker.get(f"/crm/api/v1/entities/{fact_id}")
                assert resp.status_code == 404, (
                    f"УТЕЧКА item: attacker читает чужой {label}-scope факт: "
                    f"{resp.status_code} {resp.text[:160]}"
                )

        # owner-control: user2 — subject своего факта, initiator==self по построению
        async with AsyncClient(
            transport=transport, base_url="http://testserver", headers=auth_headers_system_user2
        ) as owner:
            own = await owner.get(f"/crm/api/v1/entities/{user_fact_id}")
            assert own.status_code == 200, (
                f"владелец не читает свой user-scope факт — гейт сломал легитимное чтение: "
                f"{own.status_code} {own.text[:160]}"
            )
            # session-факт чужой flow-сессии невидим даже владельцу из браузера —
            # auth-сессия человека не flow execution session: канон честного отсутствия
            sess = await owner.get(f"/crm/api/v1/entities/{session_fact_id}")
            assert sess.status_code == 404, (
                f"session-факт виден вне своей сессии: {sess.status_code}"
            )


async def test_mentions_search_hides_foreign_scope_stamps(
    crm_app,
    crm_di,
    auth_headers_system,
    system_user2_id: str,
    unique_id: str,
    setup_database_before_tests,
) -> None:
    """Mentions-поиск (autocomplete связей) не раскрывает чужие scope-факты."""
    _ = setup_database_before_tests
    namespace = f"readmen-{unique_id}"
    marker = f"men{unique_id[:8]}"

    await _seed_namespace_with_memory_types(crm_di, "system", system_user2_id, namespace)
    await _seed_fact(
        crm_di, "system", system_user2_id, namespace,
        f"men-user-{unique_id}", f"mention цель {marker}",
        {"kind": "world", "scope": "user", "subject_user_id": system_user2_id},
    )
    await _seed_fact(
        crm_di, "system", system_user2_id, namespace,
        f"men-agent-{unique_id}", f"mention общая {marker}",
        {"kind": "world", "scope": "agent"},
    )

    transport = ASGITransport(app=crm_app)
    async with crm_app.router.lifespan_context(crm_app):
        async with AsyncClient(
            transport=transport, base_url="http://testserver", headers=auth_headers_system
        ) as attacker:
            resp = await attacker.post(
                "/crm/api/v1/entities/search/mentions",
                json={"text": marker, "namespace": namespace},
            )
            assert resp.status_code == 200, f"mentions: {resp.status_code} {resp.text[:200]}"
            names = [item["name"] for item in resp.json()["items"]]
            assert not any("men-user" in n for n in names), (
                f"УТЕЧКА mentions: чужой user-scope факт в autocomplete: {names}"
            )
            assert any("men-agent" in n for n in names), f"agent control потерян: {names}"
