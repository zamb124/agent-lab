# -*- coding: utf-8 -*-
"""Strict recall со скоупами триумвирата: user-fan-out в personal и session-фильтрация.

Доказываем на реальной инфраструктуре (CRM, OpenFGA, pgvector):
1. session-scope: факты со штампом session вечны, но видны только внутри своей сессии
2. user-scope: subject_user_id открывает personal namespace собеседника в веер recall
3. backward compat: без subject/session поведение чисто agent-scope, как прежде
"""

from __future__ import annotations

import pytest

from apps.crm.models.api import MemoryRecallRequest
from core.context import clear_context, set_context
from core.identity.company_membership import set_company_member_roles
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.types import JsonObject

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(180)]


def _user_context(company_id: str, user_id: str, tag: str) -> Context:
    return Context(
        user=User(user_id=user_id, name=f"User {user_id}"),
        active_company=Company(company_id=company_id, name=f"Company {company_id}", subdomain=""),
        session_id=f"scope_{tag}",
        channel="test",
        metadata={},
    )


async def _recall_names(
    crm_di,
    query: str,
    namespace: str,
    *,
    subject_user_id: str | None = None,
    session_id: str | None = None,
) -> list[str]:
    response = await crm_di.entity_service.recall_memory(
        MemoryRecallRequest(
            namespace=namespace,
            query=query,
            budget="wide",
            max_tokens=4096,
            subject_user_id=subject_user_id,
            session_id=session_id,
        )
    )
    return [item.name for item in response.items]


async def _setup_company_with_bank(
    di,
    crm_di,
    company_id: str,
    owner_id: str,
    member_ids: list[str],
    bank: str,
    unique_id: str,
) -> None:
    company = Company(
        company_id=company_id,
        name=f"Company {company_id}",
        subdomain=f"scope-{unique_id}-{company_id[:8]}",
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
        _ = await crm_di.company_init_service.initialize_company(company_id)
        _ = await crm_di.namespace_template_service.ensure_namespace_from_template(
            bank, None, "agent_memory"
        )
    finally:
        clear_context()


async def _seed_fact(
    crm_di,
    name: str,
    description: str,
    namespace: str,
    attributes: JsonObject | None = None,
) -> None:
    await crm_di.entity_service.create_entity(
        entity_type="fact",
        name=name,
        description=description,
        attributes=attributes or {"kind": "world"},
        namespace=namespace,
    )


async def test_session_scope_facts_visible_only_inside_own_session(
    di,
    crm_di,
    unique_id: str,
) -> None:
    company = f"sessa-{unique_id}"
    owner = f"sess-owner-{unique_id}"
    bank = f"sess-bank-{unique_id}"
    session_a = f"flow-1:ctx-a-{unique_id}"
    session_b = f"flow-1:ctx-b-{unique_id}"

    await _setup_company_with_bank(di, crm_di, company, owner, [], bank, unique_id)

    set_context(_user_context(company, owner, f"seed_{unique_id}"))
    try:
        await _seed_fact(
            crm_di,
            f"sess-a-fact-{unique_id}",
            "Сессия А: черновик анализа контракта",
            bank,
            {"kind": "experience", "scope": "session", "session_id": session_a},
        )
        await _seed_fact(
            crm_di,
            f"sess-b-fact-{unique_id}",
            "Сессия Б: расчёт маржи по сделке",
            bank,
            {"kind": "experience", "scope": "session", "session_id": session_b},
        )
        await _seed_fact(
            crm_di,
            f"shared-fact-{unique_id}",
            "Общее знание банка: поставщик Ромашка",
            bank,
        )
    finally:
        clear_context()

    query = "сессия черновик анализ расчёт маржа поставщик"
    set_context(_user_context(company, owner, f"recall_{unique_id}"))
    try:
        # без session_id: session-факты невидимы никому, общий факт на месте
        names_no_session = await _recall_names(crm_di, query, bank)
        assert any(f"shared-fact-{unique_id}" in n for n in names_no_session), (
            f"общий факт потерян без session: {names_no_session}"
        )
        assert not any("sess-a-fact" in n or "sess-b-fact" in n for n in names_no_session), (
            f"session-факты видны без session_id в контексте: {names_no_session}"
        )

        # session A: виден свой факт и общий, чужая сессия Б скрыта — вечность без протечки
        names_a = await _recall_names(crm_di, query, bank, session_id=session_a)
        assert any(f"sess-a-fact-{unique_id}" in n for n in names_a), (
            f"факт своей сессии не найден: {names_a}"
        )
        assert any(f"shared-fact-{unique_id}" in n for n in names_a), (
            f"общий факт потерян в сессии А: {names_a}"
        )
        assert not any("sess-b-fact" in n for n in names_a), (
            f"УТЕЧКА session: факт чужой сессии Б виден в сессии А: {names_a}"
        )

        # зеркально session Б
        names_b = await _recall_names(crm_di, query, bank, session_id=session_b)
        assert any(f"sess-b-fact-{unique_id}" in n for n in names_b), (
            f"факт сессии Б не найден: {names_b}"
        )
        assert not any("sess-a-fact" in n for n in names_b), (
            f"УТЕЧКА session: факт чужой сессии А виден в сессии Б: {names_b}"
        )
    finally:
        clear_context()


async def test_user_scope_personal_namespace_fanout(
    di,
    crm_di,
    unique_id: str,
) -> None:
    company = f"usco-{unique_id}"
    user_1 = f"uscope1-{unique_id}"
    user_2 = f"uscope2-{unique_id}"
    bank = f"uscope-bank-{unique_id}"

    await _setup_company_with_bank(di, crm_di, company, user_1, [user_2], bank, unique_id)

    # user-scope факт о user1 живёт в ЕГО personal namespace — placement есть скоуп
    set_context(_user_context(company, user_1, f"seedu_{unique_id}"))
    try:
        from core.namespace.membership import ensure_personal_namespace_for_user

        await ensure_personal_namespace_for_user(
            crm_di.namespace_service,
            User(user_id=user_1, name=f"User {user_1}"),
        )
        personal_ns = f"user-{user_1}"
        await crm_di.namespace_template_service.ensure_memory_types_in_namespace(personal_ns)
        await _seed_fact(
            crm_di,
            f"ivan-preference-{unique_id}",
            "Иван предпочитает короткие отчёты без воды",
            personal_ns,
            {"kind": "world", "scope": "user", "subject_user_id": user_1},
        )
        await _seed_fact(
            crm_di,
            f"shared-supplier-{unique_id}",
            "Общее знание: поставщик зелени Луч",
            bank,
        )
    finally:
        clear_context()

    query = "предпочитает отчёты поставщик зелени"
    set_context(_user_context(company, user_1, f"recu_{unique_id}"))
    try:
        # беседа с user1: его personal слой открыт — предпочтение видно, общее знание тоже
        names_subject1 = await _recall_names(crm_di, query, bank, subject_user_id=user_1)
        assert any(f"ivan-preference-{unique_id}" in n for n in names_subject1), (
            f"user-scope факт не найден при беседе с субъектом: {names_subject1}"
        )
        assert any(f"shared-supplier-{unique_id}" in n for n in names_subject1), (
            f"agent-scope слой потерян при subject: {names_subject1}"
        )

        # беседа с user2: personal user1 закрыт placement'ом — предпочтение невидимо
        names_subject2 = await _recall_names(crm_di, query, bank, subject_user_id=user_2)
        assert any(f"shared-supplier-{unique_id}" in n for n in names_subject2), (
            f"agent-scope слой потерян для user2: {names_subject2}"
        )
        assert not any("ivan-preference" in n for n in names_subject2), (
            f"УТЕЧКА user-scope: факты user1 видны при беседе с user2: {names_subject2}"
        )

        # без subject вообще (cron/A2A): user-слой честно отсутствует, agent-слой работает
        names_no_subject = await _recall_names(crm_di, query, bank)
        assert any(f"shared-supplier-{unique_id}" in n for n in names_no_subject), (
            f"agent-scope слой потерян без subject: {names_no_subject}"
        )
        assert not any("ivan-preference" in n for n in names_no_subject), (
            f"УТЕЧКА user-scope: факты user1 видны без subject: {names_no_subject}"
        )
    finally:
        clear_context()
