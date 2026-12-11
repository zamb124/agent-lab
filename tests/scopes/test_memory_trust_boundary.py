"""Strict abuse: memory trust boundary — клиент не управляет scope-измерениями (scopes.mdc).

Класс уязвимости, закрытый zero-trust рефакторингом (зеркало secrets hardening):
до него recall/reflect принимали subject_user_id/session_id из клиентского payload
verbatim, а retain/entities — scope-штампы в свободной metadata. Атакующий читал
session-факты чужих сессий и подделывал штампы (memory poisoning).

Здесь — граница настоящая: живой CRM за ASGI, attacker — второй пользователь с
собственной auth-сессией, никаких моков. Каждый тест — отдельный abuse-вектор
плюс позитивный контроль: честная запись/чтение продолжают работать.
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


async def _seed_memory_types(crm_di, company_id: str, user_id: str, namespace: str) -> None:
    """Precondition: типы памяти материализованы в namespace — как делает bank-template
    в production. Без этого lazy materialization в retain не находит donor-типы."""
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
        await crm_di.namespace_template_service.ensure_memory_types_in_namespace(namespace)
    finally:
        clear_context()


async def test_recall_wire_scope_fields_rejected(
    crm_app,
    auth_headers_system_user2,
    setup_database_before_tests,
) -> None:
    """V1: subject_user_id/session_id в теле recall — 422 по extra=forbid.

    Вектор кражи чужих session-фактов и fan-out в чужой personal слой устранён
    невыразимостью: полей нет в wire-модели — клиент физически не может их передать.
    """
    _ = setup_database_before_tests
    transport = ASGITransport(app=crm_app)
    async with crm_app.router.lifespan_context(crm_app):
        async with AsyncClient(
            transport=transport, base_url="http://testserver", headers=auth_headers_system_user2
        ) as attacker:
            for field, value in [
                ("session_id", "flow-1:victim-session"),
                ("subject_user_id", "victim-user-id"),
            ]:
                resp = await attacker.post(
                    "/crm/api/v1/memory/recall",
                    json={
                        "namespace": "any-bank",
                        "query": "чужие секреты",
                        "budget": "wide",
                        field: value,
                    },
                )
                assert resp.status_code == 422, (
                    f"УЯЗВИМОСТЬ: wire-поле {field} принято recall — клиент управляет "
                    f"scope-измерением: {resp.status_code} {resp.text[:200]}"
                )


async def test_reflect_wire_scope_fields_rejected(
    crm_app,
    auth_headers_system_user2,
    setup_database_before_tests,
) -> None:
    """V2: reflect — тот же вектор + запись дистиллированной памяти. Поля отвергнуты."""
    _ = setup_database_before_tests
    transport = ASGITransport(app=crm_app)
    async with crm_app.router.lifespan_context(crm_app):
        async with AsyncClient(
            transport=transport, base_url="http://testserver", headers=auth_headers_system_user2
        ) as attacker:
            for field, value in [
                ("session_id", "flow-1:victim-session"),
                ("subject_user_id", "victim-user-id"),
            ]:
                resp = await attacker.post(
                    "/crm/api/v1/namespaces/reflect",
                    json={
                        "namespace": "any-bank",
                        "query": "чужие секреты",
                        "budget": "wide",
                        field: value,
                    },
                )
                assert resp.status_code == 422, (
                    f"УЯЗВИМОСТЬ: wire-поле {field} принято reflect: "
                    f"{resp.status_code} {resp.text[:200]}"
                )


async def test_retain_forged_scope_stamps_rejected(
    crm_app,
    frontend_app,
    crm_di,
    auth_headers_system_user2,
    system_user2_id: str,
    unique_id: str,
    setup_database_before_tests,
) -> None:
    """V3: retain с подделанным scope-штампом — 400; честный штамп — 202.

    Штамп чужой сессии или чужого subject — memory poisoning жертвы: фальшивые
    «факты о ней» всплыли бы в её recall. Когерентность проверяется против
    propagated identity, которая под HMAC — подделка невыразима для любого caller'а.
    """
    _ = setup_database_before_tests
    transport = ASGITransport(app=crm_app)
    ftransport = ASGITransport(app=frontend_app)
    async with crm_app.router.lifespan_context(crm_app), frontend_app.router.lifespan_context(frontend_app):
        async with AsyncClient(
            transport=ftransport, base_url="http://testserver", headers=auth_headers_system_user2
        ) as user2_frontend:
            ensure = await user2_frontend.get("/frontend/api/namespaces/me/personal")
            assert ensure.status_code == 200
            personal_ns = ensure.json()["name"]

        await _seed_memory_types(crm_di, "system", system_user2_id, personal_ns)

        async with AsyncClient(
            transport=transport, base_url="http://testserver", headers=auth_headers_system_user2
        ) as attacker:
            # подделка чужой сессии
            forged_session = await attacker.post(
                "/crm/api/v1/memory/retain",
                json={
                    "namespace": personal_ns,
                    "content": f"forged session note {unique_id}",
                    "idempotency_key": f"forged-session-{unique_id}",
                    "metadata": {"scope": "session", "session_id": "flow-9:victim-session"},
                },
            )
            assert forged_session.status_code == 400, (
                f"УЯЗВИМОСТЬ: retain принял штамп чужой сессии: "
                f"{forged_session.status_code} {forged_session.text[:200]}"
            )

            # подделка чужого subject (жертва — любой другой пользователь)
            forged_subject = await attacker.post(
                "/crm/api/v1/memory/retain",
                json={
                    "namespace": personal_ns,
                    "content": f"forged subject note {unique_id}",
                    "idempotency_key": f"forged-subject-{unique_id}",
                    "metadata": {"scope": "user", "subject_user_id": f"victim-{unique_id}"},
                },
            )
            assert forged_subject.status_code == 400, (
                f"УЯЗВИМОСТЬ: retain принял штамп чужого subject: "
                f"{forged_subject.status_code} {forged_subject.text[:200]}"
            )

            # позитивный контроль: штамп своим измерением (initiator==сам attacker) — принят
            honest = await attacker.post(
                "/crm/api/v1/memory/retain",
                json={
                    "namespace": personal_ns,
                    "content": f"honest note {unique_id}",
                    "idempotency_key": f"honest-{unique_id}",
                    "metadata": {"scope": "user", "subject_user_id": system_user2_id},
                },
            )
            assert honest.status_code == 202, (
                f"честный штамп отвергнут — гейт сломал легитимную запись: "
                f"{honest.status_code} {honest.text[:200]}"
            )


async def test_entities_create_forged_scope_stamp_rejected(
    crm_app,
    frontend_app,
    crm_di,
    auth_headers_system_user2,
    system_user2_id: str,
    unique_id: str,
    setup_database_before_tests,
) -> None:
    """V3 вторая поверхность: entity create/update с подделанным штампом — 400.

    Write-вектор всей entity-поверхности, не только retain: experience-факты runtime
    идут через entities create — граница обязана держать и здесь.
    """
    _ = setup_database_before_tests
    transport = ASGITransport(app=crm_app)
    ftransport = ASGITransport(app=frontend_app)
    async with crm_app.router.lifespan_context(crm_app), frontend_app.router.lifespan_context(frontend_app):
        async with AsyncClient(
            transport=ftransport, base_url="http://testserver", headers=auth_headers_system_user2
        ) as user2_frontend:
            ensure = await user2_frontend.get("/frontend/api/namespaces/me/personal")
            assert ensure.status_code == 200
            personal_ns = ensure.json()["name"]

        await _seed_memory_types(crm_di, "system", system_user2_id, personal_ns)

        async with AsyncClient(
            transport=transport, base_url="http://testserver", headers=auth_headers_system_user2
        ) as attacker:
            forged = await attacker.post(
                "/crm/api/v1/entities",
                json={
                    "entity_type": "fact",
                    "name": f"forged-fact-{unique_id}",
                    "description": "подделанный факт чужой сессии",
                    "namespace": personal_ns,
                    "attributes": {
                        "kind": "experience",
                        "scope": "session",
                        "session_id": "flow-9:victim-session",
                    },
                },
            )
            assert forged.status_code == 400, (
                f"УЯЗВИМОСТЬ: entities create принял штамп чужой сессии: "
                f"{forged.status_code} {forged.text[:200]}"
            )

            # позитивный контроль: факт без scope-штампа — обычная запись работает
            plain = await attacker.post(
                "/crm/api/v1/entities",
                json={
                    "entity_type": "fact",
                    "name": f"plain-fact-{unique_id}",
                    "description": "факт без scope-штампа",
                    "namespace": personal_ns,
                    "attributes": {"kind": "world"},
                },
            )
            assert plain.status_code in (200, 201), (
                f"запись без штампа отвергнута — гейт сломал обычные entities: "
                f"{plain.status_code} {plain.text[:200]}"
            )


async def _seed_stamped_fact(
    crm_di,
    namespace: str,
    name: str,
    attributes: JsonObject,
) -> str:
    """Precondition: факт со штампом жертвы — service-level, в обход op-валидации.

    Чужие штампы невыразимы через op по построению Ф1 — seed воспроизводит состояние
    мира, которое mutation-граница обязана защищать, а не подделывает его.
    """
    _ = set_context(
        Context(
            user=User(user_id="seed-service", name="seed"),
            active_company=Company(company_id="system", name="system", subdomain=""),
            session_id=f"seed-{namespace}",
            channel="test",
            metadata={},
        )
    )
    try:
        entity = await crm_di.entity_service.create_entity(
            entity_type="fact",
            name=name,
            description="факт жертвы для mutation abuse",
            attributes=attributes,
            namespace=namespace,
        )
        return entity.entity_id
    finally:
        clear_context()


async def test_scope_protection_mutation_requires_ownership(
    crm_app,
    crm_di,
    auth_headers_system,
    auth_headers_system_user2,
    system_user2_id: str,
    unique_id: str,
    setup_database_before_tests,
) -> None:
    """De-scoping/lateral/removal — 400: мутация чужой scope-защиты запрещена (Ф2.4).

    Три формы снятия/перенаправления защиты, которые голая coherence-валидация
    пропускала: перезапись scope:agent (всегда когерентен), удаление штамп-ключей
    (early return), lateral move user/victim → user/attacker (когерентен для
    attacker'а — initiator==subject!). Плюс owner-контроль: victim мутирует
    собственный штамп свободно.
    """
    _ = setup_database_before_tests
    namespace = f"mutbank-{unique_id}"
    _ = set_context(
        Context(
            user=User(user_id=system_user2_id, name="u2"),
            active_company=Company(company_id="system", name="system", subdomain=""),
            session_id=f"seed-{namespace}",
            channel="test",
            metadata={},
        )
    )
    try:
        _ = await crm_di.namespace_template_service.ensure_namespace_from_template(
            namespace, None, "agent_memory"
        )
    finally:
        clear_context()

    victim_stamp: JsonObject = {"kind": "world", "scope": "user", "subject_user_id": system_user2_id}

    transport = ASGITransport(app=crm_app)
    async with crm_app.router.lifespan_context(crm_app):
        async with AsyncClient(
            transport=transport, base_url="http://testserver", headers=auth_headers_system
        ) as attacker:
            # de-scoping: перезапись user/victim → agent
            fact1 = await _seed_stamped_fact(crm_di, namespace, f"mut-descope-{unique_id}", victim_stamp)
            resp = await attacker.put(
                f"/crm/api/v1/entities/{fact1}",
                json={"attributes": {"kind": "world", "scope": "agent"}},
            )
            assert resp.status_code == 400, (
                f"УЯЗВИМОСТЬ de-scoping: attacker снял user-защиту перезаписью agent: "
                f"{resp.status_code} {resp.text[:200]}"
            )

            # removal: полное удаление штамп-ключей
            fact2 = await _seed_stamped_fact(crm_di, namespace, f"mut-remove-{unique_id}", victim_stamp)
            resp = await attacker.put(
                f"/crm/api/v1/entities/{fact2}",
                json={"attributes": {"kind": "world"}},
            )
            assert resp.status_code == 400, (
                f"УЯЗВИМОСТЬ removal: attacker удалил штамп-ключи: "
                f"{resp.status_code} {resp.text[:200]}"
            )

            # lateral move: user/victim → user/attacker (когерентен для attacker'а!)
            fact3 = await _seed_stamped_fact(crm_di, namespace, f"mut-lateral-{unique_id}", victim_stamp)
            resp = await attacker.put(
                f"/crm/api/v1/entities/{fact3}",
                json={"attributes": {"kind": "world", "scope": "user", "subject_user_id": "system"}},
            )
            assert resp.status_code == 400, (
                f"УЯЗВИМОСТЬ lateral: attacker присвоил факт жертвы: "
                f"{resp.status_code} {resp.text[:200]}"
            )

            # bulk update — тот же de-scoping через batch-поверхность
            fact4 = await _seed_stamped_fact(crm_di, namespace, f"mut-bulk-{unique_id}", victim_stamp)
            resp = await attacker.put(
                "/crm/api/v1/entities/bulk",
                json={"items": [{"entity_id": fact4, "updates": {"attributes": {"kind": "world", "scope": "agent"}}}]},
            )
            assert resp.status_code == 200, f"bulk envelope: {resp.status_code}"
            body = resp.json()
            assert not body.get("updated"), (
                f"УЯЗВИМОСТЬ bulk de-scoping: batch принял снятие защиты: {body}"
            )
            assert body.get("errors"), f"batch обязан вернуть per-item error: {body}"

        # owner-контроль: victim (initiator==self) мутирует собственный штамп — легитимно
        fact5 = await _seed_stamped_fact(crm_di, namespace, f"mut-owner-{unique_id}", victim_stamp)
        async with AsyncClient(
            transport=transport, base_url="http://testserver", headers=auth_headers_system_user2
        ) as owner:
            resp = await owner.put(
                f"/crm/api/v1/entities/{fact5}",
                json={"attributes": {"kind": "world", "scope": "agent"}},
            )
            assert resp.status_code == 200, (
                f"владелец не может мутировать свой штамп — гейт сломал легитимную запись: "
                f"{resp.status_code} {resp.text[:200]}"
            )

        # echo-контроль: правка description без изменения штампа — не мутация
        fact6 = await _seed_stamped_fact(crm_di, namespace, f"mut-echo-{unique_id}", victim_stamp)
        async with AsyncClient(
            transport=transport, base_url="http://testserver", headers=auth_headers_system_user2
        ) as owner:
            resp = await owner.put(
                f"/crm/api/v1/entities/{fact6}",
                json={"description": "обновлено", "attributes": victim_stamp},
            )
            assert resp.status_code == 200, (
                f"echo-сохранение сломано — легитимное редактирование отвергнуто: "
                f"{resp.status_code} {resp.text[:200]}"
            )


async def test_attribution_forgery_rejected(
    crm_app,
    crm_di,
    auth_headers_system,
    system_user2_id: str,
    unique_id: str,
    setup_database_before_tests,
) -> None:
    """A5: entity create с чужим user_id — 400; self-атрибуция легитимна.

    Attribution forgery: клиентское user_id атрибутировало сущность произвольной
    жертве — victim выглядел бы автором контента attacker'а, а pipeline (voice
    resolution, work items) уходил бы в чужое измерение.
    """
    _ = setup_database_before_tests
    namespace = f"attrbank-{unique_id}"
    _ = set_context(
        Context(
            user=User(user_id=system_user2_id, name="u2"),
            active_company=Company(company_id="system", name="system", subdomain=""),
            session_id=f"seed-{namespace}",
            channel="test",
            metadata={},
        )
    )
    try:
        _ = await crm_di.namespace_template_service.ensure_namespace_from_template(
            namespace, None, "agent_memory"
        )
    finally:
        clear_context()

    transport = ASGITransport(app=crm_app)
    async with crm_app.router.lifespan_context(crm_app):
        async with AsyncClient(
            transport=transport, base_url="http://testserver", headers=auth_headers_system
        ) as attacker:
            forged = await attacker.post(
                "/crm/api/v1/entities",
                json={
                    "entity_type": "fact",
                    "name": f"attr-forged-{unique_id}",
                    "description": "атрибутировано жертве",
                    "namespace": namespace,
                    "attributes": {"kind": "world"},
                    "user_id": system_user2_id,
                },
            )
            assert forged.status_code == 400, (
                f"УЯЗВИМОСТЬ attribution: чужой user_id принят: "
                f"{forged.status_code} {forged.text[:200]}"
            )

            honest = await attacker.post(
                "/crm/api/v1/entities",
                json={
                    "entity_type": "fact",
                    "name": f"attr-honest-{unique_id}",
                    "description": "self-атрибуция",
                    "namespace": namespace,
                    "attributes": {"kind": "world"},
                },
            )
            assert honest.status_code in (200, 201), (
                f"честное создание сломано: {honest.status_code} {honest.text[:200]}"
            )

            bulk = await attacker.post(
                "/crm/api/v1/entities/bulk",
                json={"items": [{
                    "entity_type": "fact",
                    "name": f"attr-bulk-{unique_id}",
                    "namespace": namespace,
                    "attributes": {"kind": "world"},
                    "user_id": system_user2_id,
                }]},
            )
            assert bulk.status_code in (200, 201), f"bulk envelope: {bulk.status_code}"
            body = bulk.json()
            assert not body.get("created"), f"УЯЗВИМОСТЬ bulk attribution: {body}"
            assert body.get("errors"), f"batch обязан вернуть per-item error: {body}"
