# -*- coding: utf-8 -*-
"""Strict isolation и sharing банка памяти Lara — ядро гарантий per-company.

Доказываем на реальной инфраструктуре (NETWORKLE, OpenFGA, pgvector):
1. cross-company: recall компании A никогда не видит факты банка компании B
2. sharing: факт, записанный user1, читаем user2 той же компании — память общая
3. denial: пользователь вне компании не имеет доступа к её банку
4. personal-изоляция: personal namespace user1 не протекает в recall user2
"""

from __future__ import annotations

import pytest

from apps.networkle.models.api import MemoryRecallRequest
from core.authz.models import AuthzObject, AuthzSubject
from core.authz.types import AuthzRelation
from core.context import clear_context, set_context
from core.identity.company_membership import set_company_member_roles
from core.models.context_models import Context
from core.models.identity_models import Company, User

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(180)]

_BANK = "lara-memory"


def _user_context(company_id: str, user_id: str, tag: str) -> Context:
    return Context(
        user=User(user_id=user_id, name=f"User {user_id}"),
        active_company=Company(company_id=company_id, name=f"Company {company_id}", subdomain=""),
        session_id=f"iso_{tag}",
        channel="test",
        metadata={},
    )


async def _recall_names(networkle_di, query: str, namespace: str = _BANK) -> list[str]:
    response = await networkle_di.entity_service.recall_memory(
        MemoryRecallRequest(namespace=namespace, query=query, budget="wide", max_tokens=4096)
    )
    return [item.name for item in response.items]


async def _seed_bank(networkle_di, namespace: str = _BANK) -> None:
    _ = await networkle_di.namespace_template_service.ensure_namespace_from_template(
        namespace, None, "agent_memory"
    )


async def _seed_fact(networkle_di, name: str, description: str, namespace: str = _BANK) -> None:
    await networkle_di.entity_service.create_entity(
        entity_type="fact",
        name=name,
        description=description,
        attributes={"kind": "world"},
        namespace=namespace,
    )


async def _setup_company(
    di,
    networkle_di,
    company_id: str,
    owner_id: str,
    member_ids: list[str],
    fact_name: str | None,
    fact_description: str | None,
    unique_id: str,
) -> None:
    """Полный контур новой компании: identity, членство, init, банк памяти, факт."""
    company = Company(
        company_id=company_id,
        name=f"Company {company_id}",
        subdomain=f"iso-{unique_id}-{company_id[:8]}",
        owner_user_id=owner_id,
        members={},
    )
    _ = await Company.set(company)
    for uid, roles in [(owner_id, ["owner"]), *[(m, ["member"]) for m in member_ids]]:
        user = User(user_id=uid, name=f"User {uid}")
        _ = await User.set(user)
        _ = await set_company_member_roles(
            authz=di.authz_service, company=company, user=user, roles=roles
        )

    set_context(_user_context(company_id, owner_id, f"init_{unique_id}"))
    try:
        _ = await networkle_di.company_init_service.initialize_company(company_id)
        await _seed_bank(networkle_di)
        if fact_name is not None and fact_description is not None:
            await _seed_fact(networkle_di, fact_name, fact_description)
    finally:
        clear_context()


async def test_cross_company_isolation_and_intra_company_sharing(
    di,
    networkle_di,
    unique_id: str,
) -> None:
    company_a = f"isoa-{unique_id}"
    company_b = f"isob-{unique_id}"
    user_a1 = f"user-a1-{unique_id}"
    user_a2 = f"user-a2-{unique_id}"
    user_b1 = f"user-b1-{unique_id}"

    # полный init каждой компании — тот самый контур, что проходит реальная новая.
    # банк A пишет user_a1, банк B пишет user_b1 — разные факты
    await _setup_company(
        di, networkle_di, company_a, user_a1, [user_a2],
        "alpha-regulation", "Альфа: отчётность сдаётся до 5 числа", unique_id,
    )
    await _setup_company(
        di, networkle_di, company_b, user_b1, [],
        "beta-regulation", "Бета: поставщик зелени Луч", unique_id,
    )

    # (1) strict cross-company: recall user_a1 — alpha виден, beta НЕВИДИМ никогда
    set_context(_user_context(company_a, user_a1, f"a1r_{unique_id}"))
    try:
        names_a = await _recall_names(networkle_di, "отчётность поставщик регламент")
        assert any("alpha-regulation" in n for n in names_a), f"alpha потерян в своей компании: {names_a}"
        assert not any("beta-regulation" in n for n in names_a), f"УТЕЧКА cross-company: beta виден в A: {names_a}"
    finally:
        clear_context()

    # зеркало: recall user_b1 — beta виден, alpha НЕВИДИМ
    set_context(_user_context(company_b, user_b1, f"b1r_{unique_id}"))
    try:
        names_b = await _recall_names(networkle_di, "отчётность поставщик регламент")
        assert any("beta-regulation" in n for n in names_b), f"beta потерян в своей компании: {names_b}"
        assert not any("alpha-regulation" in n for n in names_b), f"УТЕЧКА cross-company: alpha виден в B: {names_b}"
    finally:
        clear_context()

    # (2) strict sharing: user_a2 — НЕ автор факта — читает его в той же компании.
    # Память компании общая: кто бы ни записал, читают все члены
    set_context(_user_context(company_a, user_a2, f"a2r_{unique_id}"))
    try:
        names_a2 = await _recall_names(networkle_di, "отчётность регламент")
        assert any("alpha-regulation" in n for n in names_a2), (
            f"sharing сломан: user2 не видит факт user1 своей компании: {names_a2}"
        )
        assert not any("beta-regulation" in n for n in names_a2), f"УТЕЧКА cross-company в sharing: {names_a2}"
    finally:
        clear_context()


async def test_outsider_denied_access_to_bank(
    di,
    networkle_di,
    unique_id: str,
) -> None:
    company_a = f"denya-{unique_id}"
    user_member = f"member-{unique_id}"
    user_outsider = f"outsider-{unique_id}"

    await _setup_company(
        di, networkle_di, company_a, user_member, [],
        "secret-fact", "Секрет компании A", unique_id,
    )
    # outsider членства в company_a НЕ имеет — никакой грант
    _ = await User.set(User(user_id=user_outsider, name=f"User {user_outsider}"))

    # strict denial: OpenFGA check outsider'а на namespace — deny.
    # Чужой пользователь не читает и не пишет банк компании
    allowed_view = await di.authz_service.check(
        AuthzSubject.user(user_outsider),
        AuthzRelation.VIEWER,
        AuthzObject.networkle_namespace(company_a, _BANK),
    )
    assert allowed_view is False, "УТЕЧКА: outsider читает namespace банка"

    allowed_edit = await di.authz_service.check(
        AuthzSubject.user(user_outsider),
        AuthzRelation.EDITOR,
        AuthzObject.networkle_namespace(company_a, _BANK),
    )
    assert allowed_edit is False, "УТЕЧКА: outsider пишет в namespace банка"

    # Даже прямой вызов сервиса не раскрывает факты, миссию и список пространств.
    set_context(_user_context(company_a, user_outsider, f"o_{unique_id}"))
    try:
        response = await networkle_di.entity_service.recall_memory(
            MemoryRecallRequest(namespace=_BANK, query="секрет компании", budget="wide", max_tokens=4096)
        )
        assert response.items == []
        assert response.namespaces == []
        assert response.recall_mission is None
    finally:
        clear_context()


async def test_personal_namespace_does_not_leak_into_other_users_recall(
    di,
    networkle_di,
    unique_id: str,
) -> None:
    company_a = f"persa-{unique_id}"
    user_1 = f"puser1-{unique_id}"
    user_2 = f"puser2-{unique_id}"

    await _setup_company(
        di, networkle_di, company_a, user_1, [user_2],
        "shared-fact", "Общий факт компании", unique_id,
    )

    # личная заметка user1 в ЕГО personal namespace — не для компании
    set_context(_user_context(company_a, user_1, f"p1_{unique_id}"))
    try:
        from core.namespace.membership import ensure_personal_namespace_for_user

        await ensure_personal_namespace_for_user(
            networkle_di.namespace_service,
            User(user_id=user_1, name=f"User {user_1}"),
        )
        personal_ns = f"user-{user_1}"
        await networkle_di.entity_service.create_entity(
            entity_type="note",
            name="private-secret",
            description="Личный секрет user1 — не для компании",
            namespace=personal_ns,
        )
    finally:
        clear_context()

    # strict personal-изоляция: recall user2 видит общий факт, НО не личный секрет user1.
    # personal namespace — не company_workspace, веер recall туда не ходит
    set_context(_user_context(company_a, user_2, f"p2_{unique_id}"))
    try:
        names = await _recall_names(networkle_di, "факт секрет личный общий")
        assert any("shared-fact" in n for n in names), f"общий факт потерян: {names}"
        assert not any("private-secret" in n for n in names), (
            f"УТЕЧКА personal: секрет user1 виден user2: {names}"
        )
    finally:
        clear_context()
