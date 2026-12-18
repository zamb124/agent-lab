# -*- coding: utf-8 -*-
"""Strict recall со скоупами триумвирата: user-fan-out в personal и session-фильтрация.

Доказываем на реальной инфраструктуре (CRM, OpenFGA, pgvector):
1. session-scope: факты со штампом session вечны, но видны только внутри своей сессии
2. user-scope: subject_user_id открывает personal namespace собеседника в веер recall
3. backward compat: без subject/session поведение чисто agent-scope, как прежде
"""

from __future__ import annotations

import pytest

from apps.crm.di import CrmDi
from apps.crm.models.api import MemoryRecallRequest
from apps.flows.di import FlowsDi
from core.clients.crm_models import CrmMemoryReflectArgs
from core.context import clear_context, get_context, set_context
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
    crm_di: CrmDi,
    query: str,
    namespace: str,
    *,
    session_id: str | None = None,
    initiator_user_id: str | None = None,
) -> list[str]:
    """Recall в контексте исполнения с заданными измерениями.

    Zero-trust модель: измерения не передаются в wire — они derive'ятся из platform
    context. Тест воспроизводит execution context честно: session_id — измерение
    сессии исполнения, initiator_user_id — metadata employee-контекста (initiator
    отличен от executor только у flow-сотрудника); без metadata initiator ==
    caller — человек всегда видит собственный user-scope слой.
    """
    current = get_context()
    assert current is not None, "recall harness requires an active test context"
    if session_id is not None:
        current.session_id = session_id
    if initiator_user_id is not None:
        current.metadata = {**current.metadata, "initiator_user_id": initiator_user_id}
    response = await crm_di.entity_service.recall_memory(
        MemoryRecallRequest(
            namespace=namespace,
            query=query,
            budget="wide",
            max_tokens=4096,
        )
    )
    return [item.name for item in response.items]


async def _setup_company_with_bank(
    di: FlowsDi,
    crm_di: CrmDi,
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

    _ = set_context(_user_context(company_id, owner_id, f"init_{unique_id}"))
    try:
        _ = await crm_di.company_init_service.initialize_company(company_id)
        _ = await crm_di.namespace_template_service.ensure_namespace_from_template(
            bank, None, "agent_memory"
        )
    finally:
        clear_context()


async def _seed_fact(
    crm_di: CrmDi,
    name: str,
    description: str,
    namespace: str,
    attributes: JsonObject | None = None,
) -> None:
    _ = await crm_di.entity_service.create_entity(
        entity_type="fact",
        name=name,
        description=description,
        attributes=attributes or {"kind": "world"},
        namespace=namespace,
    )


async def test_session_scope_facts_visible_only_inside_own_session(
    di: FlowsDi,
    crm_di: CrmDi,
    unique_id: str,
) -> None:
    company = f"sessa-{unique_id}"
    owner = f"sess-owner-{unique_id}"
    bank = f"sess-bank-{unique_id}"
    session_a = f"flow-1:ctx-a-{unique_id}"
    session_b = f"flow-1:ctx-b-{unique_id}"

    await _setup_company_with_bank(di, crm_di, company, owner, [], bank, unique_id)

    _ = set_context(_user_context(company, owner, f"seed_{unique_id}"))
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
    _ = set_context(_user_context(company, owner, f"recall_{unique_id}"))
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
    di: FlowsDi,
    crm_di: CrmDi,
    unique_id: str,
) -> None:
    company = f"usco-{unique_id}"
    user_1 = f"uscope1-{unique_id}"
    user_2 = f"uscope2-{unique_id}"
    bank = f"uscope-bank-{unique_id}"

    await _setup_company_with_bank(di, crm_di, company, user_1, [user_2], bank, unique_id)

    # user-scope факт о user1 живёт в ЕГО personal namespace — placement есть скоуп
    _ = set_context(_user_context(company, user_1, f"seedu_{unique_id}"))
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
    _ = set_context(_user_context(company, user_1, f"recu_{unique_id}"))
    try:
        # беседа с user1: его personal слой открыт — предпочтение видно, общее знание тоже
        names_subject1 = await _recall_names(crm_di, query, bank, initiator_user_id=user_1)
        assert any(f"ivan-preference-{unique_id}" in n for n in names_subject1), (
            f"user-scope факт не найден при беседе с субъектом: {names_subject1}"
        )
        assert any(f"shared-supplier-{unique_id}" in n for n in names_subject1), (
            f"agent-scope слой потерян при subject: {names_subject1}"
        )

        # беседа с user2: personal user1 закрыт placement'ом — предпочтение невидимо
        names_subject2 = await _recall_names(crm_di, query, bank, initiator_user_id=user_2)
        assert any(f"shared-supplier-{unique_id}" in n for n in names_subject2), (
            f"agent-scope слой потерян для user2: {names_subject2}"
        )
        assert not any("ivan-preference" in n for n in names_subject2), (
            f"УТЕЧКА user-scope: факты user1 видны при беседе с user2: {names_subject2}"
        )

        # исполнение user_2 без metadata initiator ( initiator==executor==user_2 ):
        # user-слой user1 закрыт, agent-слой работает
        names_no_subject = await _recall_names(crm_di, query, bank)
        assert any(f"shared-supplier-{unique_id}" in n for n in names_no_subject), (
            f"agent-scope слой потерян без subject: {names_no_subject}"
        )
        assert not any("ivan-preference" in n for n in names_no_subject), (
            f"УТЕЧКА user-scope: факты user1 видны без subject: {names_no_subject}"
        )
    finally:
        clear_context()

    # контроль новой семантики: recall от самого user_1 без metadata — initiator==user_1,
    # его user-scope слой виден ему всегда (человек видит свою память по построению)
    _ = set_context(_user_context(company, user_1, f"self_{unique_id}"))
    try:
        names_self = await _recall_names(crm_di, query, bank)
        assert any(f"ivan-preference-{unique_id}" in n for n in names_self), (
            f"свой user-scope слой невидим владельцу без metadata initiator: {names_self}"
        )
    finally:
        clear_context()


async def test_personal_namespace_owner_only_enforcement(
    di: FlowsDi,
    crm_di: CrmDi,
    unique_id: str,
) -> None:
    """Owner-only hardening: OpenFGA — реальная граница personal, не конвенция веера.

    Матрица: spoofed subject закрыт FGA, owner видит включая agent-written,
    грант владельца открывает доступ — канонический путь shared-агентов.
    """
    company = f"enfc-{unique_id}"
    user_1 = f"enf-u1-{unique_id}"
    user_2 = f"enf-u2-{unique_id}"
    agent = f"flow_employee_enf-{unique_id}"
    bank = f"enf-bank-{unique_id}"

    await _setup_company_with_bank(di, crm_di, company, user_1, [user_2], bank, unique_id)

    personal_ns = f"user-{user_1}"
    _ = set_context(_user_context(company, user_1, f"eseed_{unique_id}"))
    try:
        from core.namespace.membership import ensure_personal_namespace_for_user

        await ensure_personal_namespace_for_user(
            crm_di.namespace_service,
            User(user_id=user_1, name=f"User {user_1}"),
        )
        await crm_di.namespace_template_service.ensure_memory_types_in_namespace(personal_ns)
        # факт, записанный самим user1 — owner-цепь
        await _seed_fact(
            crm_di,
            f"own-fact-{unique_id}",
            "Иван любит короткие статусы по пятницам",
            personal_ns,
            {"kind": "world", "scope": "user", "subject_user_id": user_1},
        )
    finally:
        clear_context()

    # факт, записанный АГЕНТОМ в пространство user1 — TTU namespace-цепь:
    # владелец обязан видеть и сущности, где он не entity.owner
    agent_user = User(user_id=agent, name=f"Agent {agent}")
    _ = await User.set(agent_user)
    _ = await set_company_member_roles(
        authz=di.authz_service,
        company=Company(company_id=company, name=f"Company {company}", subdomain=""),
        user=agent_user,
        roles=["member"],
    )
    _ = set_context(_user_context(company, agent, f"aseed_{unique_id}"))
    try:
        await _seed_fact(
            crm_di,
            f"agent-written-{unique_id}",
            "Агент узнал: Иван предпочитает демо по вторникам",
            personal_ns,
            {"kind": "world", "scope": "user", "subject_user_id": user_1},
        )
    finally:
        clear_context()

    query = "Иван любит предпочитает статусы демо"
    _ = set_context(_user_context(company, user_1, f"er1_{unique_id}"))
    try:
        # 1. владелец при беседе от своего имени — видит ОБА факта:
        # и свой (owner-цепь), и agent-written (TTU namespace owner-viewer)
        names_owner = await _recall_names(crm_di, query, bank, initiator_user_id=user_1)
        assert any(f"own-fact-{unique_id}" in n for n in names_owner), (
            f"владелец не видит свой факт: {names_owner}"
        )
        assert any(f"agent-written-{unique_id}" in n for n in names_owner), (
            f"владелец не видит agent-written факт своего пространства (TTU сломана): {names_owner}"
        )
    finally:
        clear_context()

    _ = set_context(_user_context(company, user_2, f"er2_{unique_id}"))
    try:
        # 2. SPOOF: user2 подменяет subject на user1 — OpenFGA закрывает вектор:
        # веер включает пространство, но batch_filter_readable режет всё
        names_spoof = await _recall_names(crm_di, query, bank, initiator_user_id=user_1)
        assert not any("own-fact" in n or "agent-written" in n for n in names_spoof), (
            f"УТЕЧКА через spoofed subject: personal user1 читается user2: {names_spoof}"
        )
        # 3. честный subject=user2 — тем более пусто
        names_honest = await _recall_names(crm_di, query, bank, initiator_user_id=user_2)
        assert not any("own-fact" in n or "agent-written" in n for n in names_honest), (
            f"УТЕЧКА personal без гранта: {names_honest}"
        )
    finally:
        clear_context()

    # 4. владелец выдаёт грант user2 — канонический путь «агенты работают с пространством Ивана»
    from apps.crm.authz.tuples import crm_namespace_user_viewer_tuple

    await di.authz_service.write([crm_namespace_user_viewer_tuple(company, personal_ns, user_2)])
    _ = set_context(_user_context(company, user_2, f"er3_{unique_id}"))
    try:
        names_granted = await _recall_names(crm_di, query, bank, initiator_user_id=user_1)
        assert any(f"own-fact-{unique_id}" in n for n in names_granted), (
            f"грант не открыл доступ: {names_granted}"
        )
    finally:
        clear_context()


async def _reflect_names(
    crm_di: CrmDi,
    query: str,
    namespace: str,
    *,
    session_id: str | None = None,
    initiator_user_id: str | None = None,
) -> list[str]:
    """Evidence-имена reflect retrieval — граница scope-фильтрации без LLM-синтеза.

    Zero-trust: измерения derive'ятся из platform context — тест честно воспроизводит
    execution context (session_id — сессия исполнения, metadata initiator — собеседник).
    """
    current = get_context()
    assert current is not None, "reflect harness requires an active test context"
    if session_id is not None:
        current.session_id = session_id
    if initiator_user_id is not None:
        current.metadata = {**current.metadata, "initiator_user_id": initiator_user_id}
    request = CrmMemoryReflectArgs(
        namespace=namespace,
        query=query,
        budget="wide",
        max_tokens=4096,
    )
    _, ranked = await crm_di.entity_service._retrieve_memory_items(
        request, namespace, is_memory_bank=True
    )
    return [item.name for item in ranked]


async def test_reflect_session_scope_filters_evidence_like_recall(
    di: FlowsDi,
    crm_di: CrmDi,
    unique_id: str,
) -> None:
    """Reflect видит ровно то же evidence что recall — согласованность глаз агента.

    Session-штампованные факты исключены из evidence вне своей сессии; без фильтра
    reflect рассуждал бы над скрытыми данными и цитировал их в ответе — де-скопификация
    через синтез, даже если recall честно фильтрует.
    """
    company = f"rfsess-{unique_id}"
    owner = f"rfsess-owner-{unique_id}"
    bank = f"rfsess-bank-{unique_id}"
    session_a = f"flow-1:ctx-a-{unique_id}"
    session_b = f"flow-1:ctx-b-{unique_id}"

    await _setup_company_with_bank(di, crm_di, company, owner, [], bank, unique_id)

    _ = set_context(_user_context(company, owner, f"rfseed_{unique_id}"))
    try:
        await _seed_fact(
            crm_di,
            f"rf-sess-a-fact-{unique_id}",
            "Сессия А: черновик стратегии переговоров",
            bank,
            {"kind": "experience", "scope": "session", "session_id": session_a},
        )
        await _seed_fact(
            crm_di,
            f"rf-sess-b-fact-{unique_id}",
            "Сессия Б: оценка рисков контракта",
            bank,
            {"kind": "experience", "scope": "session", "session_id": session_b},
        )
        await _seed_fact(
            crm_di,
            f"rf-shared-fact-{unique_id}",
            "Общее знание: поставщик Василек",
            bank,
        )
    finally:
        clear_context()

    query = "сессия черновик стратегия оценка риски поставщик"
    _ = set_context(_user_context(company, owner, f"reflect_{unique_id}"))
    try:
        # без session_id — session-факты невидимы, общий на месте
        names_none = await _reflect_names(crm_di, query, bank)
        assert any(f"rf-shared-fact-{unique_id}" in n for n in names_none), (
            f"reflect потерял общий факт: {names_none}"
        )
        assert not any("rf-sess-a-fact" in n or "rf-sess-b-fact" in n for n in names_none), (
            f"DE-SCOPE через reflect: session-факты в evidence без session_id: {names_none}"
        )

        # session A — свой факт виден, чужой скрыт
        names_a = await _reflect_names(crm_di, query, bank, session_id=session_a)
        assert any(f"rf-sess-a-fact-{unique_id}" in n for n in names_a), (
            f"reflect не нашёл факт своей сессии: {names_a}"
        )
        assert not any("rf-sess-b-fact" in n for n in names_a), (
            f"УТЕЧКА session через reflect: факт сессии Б в evidence сессии А: {names_a}"
        )

        # зеркально session Б
        names_b = await _reflect_names(crm_di, query, bank, session_id=session_b)
        assert any(f"rf-sess-b-fact-{unique_id}" in n for n in names_b), (
            f"reflect не нашёл факт сессии Б: {names_b}"
        )
        assert not any("rf-sess-a-fact" in n for n in names_b), (
            f"УТЕЧКА session через reflect: факт сессии А в evidence сессии Б: {names_b}"
        )
    finally:
        clear_context()


async def test_reflect_subject_fanout_includes_personal_layer(
    di: FlowsDi,
    crm_di: CrmDi,
    unique_id: str,
) -> None:
    """Reflect с subject_user_id включает personal namespace собеседника в evidence.

    Без fan-out reflect агента о человеке рассуждал бы только над общим банком —
    user-scope слой был бы виден recall, но невидим рассуждению: раскол глаз агента.
    """
    company = f"rfsubj-{unique_id}"
    user_1 = f"rfsubj1-{unique_id}"
    user_2 = f"rfsubj2-{unique_id}"
    bank = f"rfsubj-bank-{unique_id}"

    await _setup_company_with_bank(di, crm_di, company, user_1, [user_2], bank, unique_id)

    _ = set_context(_user_context(company, user_1, f"rfsubjseed_{unique_id}"))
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
            f"rf-personal-fact-{unique_id}",
            "Личное предпочтение: короткие резюме вместо длинных отчётов",
            personal_ns,
            {"kind": "preference", "scope": "user", "subject_user_id": user_1},
        )
        await _seed_fact(
            crm_di,
            f"rf-bank-fact-{unique_id}",
            "Банк: регламент отчётности компании",
            bank,
        )
    finally:
        clear_context()

    query = "предпочтение резюме отчёт регламент"
    # позитив zero-trust: user1 рассуждает от своего имени — initiator==caller по
    # построению, его personal-слой входит в evidence вместе с банком
    _ = set_context(_user_context(company, user_1, f"rfsubjrecall_{unique_id}"))
    try:
        names_subject = await _reflect_names(crm_di, query, bank)
        assert any(f"rf-personal-fact-{unique_id}" in n for n in names_subject), (
            f"reflect не включил personal-слой собеседника: {names_subject}"
        )
        assert any(f"rf-bank-fact-{unique_id}" in n for n in names_subject), (
            f"reflect потерял банк при fan-out: {names_subject}"
        )
    finally:
        clear_context()

    # негатив: user2 (initiator==user2) — personal-слой user1 вне evidence, банк на месте
    _ = set_context(_user_context(company, user_2, f"rfsubjrec2_{unique_id}"))
    try:
        names_no_subject = await _reflect_names(crm_di, query, bank)
        assert any(f"rf-bank-fact-{unique_id}" in n for n in names_no_subject), (
            f"reflect потерял банковский факт: {names_no_subject}"
        )
        assert not any("rf-personal-fact" in n for n in names_no_subject), (
            f"personal-слой user1 в evidence постороннего: {names_no_subject}"
        )
    finally:
        clear_context()


async def test_entity_move_between_namespaces_rewrites_fga_access(
    di: FlowsDi,
    crm_di: CrmDi,
    unique_id: str,
) -> None:
    """Move company↔personal мгновенно переписывает доступ через TTU-переход.

    До fix update_entity молча оставлял stale link-тюпл: переехавшая в personal
    сущность оставалась company-visible (утечка), переехавшая в company — невидимой.
    """
    company = f"move-{unique_id}"
    user_1 = f"move-u1-{unique_id}"
    user_2 = f"move-u2-{unique_id}"
    bank = f"move-bank-{unique_id}"

    await _setup_company_with_bank(di, crm_di, company, user_1, [user_2], bank, unique_id)

    _ = set_context(_user_context(company, user_1, f"mvseed_{unique_id}"))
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
            f"move-fact-{unique_id}",
            "Переезжающее знание: условия аренды офиса",
            bank,
        )
    finally:
        clear_context()

    query = "переезжающее знание аренда офиса"

    async def visible_for(user_id: str, initiator: str | None = None) -> bool:
        _ = set_context(_user_context(company, user_id, f"mv{user_id[-4:]}_{unique_id}"))
        try:
            names = await _recall_names(crm_di, query, bank, initiator_user_id=initiator)
            return any(f"move-fact-{unique_id}" in n for n in names)
        finally:
            clear_context()

    async def move_to(namespace: str) -> None:
        _ = set_context(_user_context(company, user_1, f"mvmove_{unique_id}"))
        try:
            entity_rows = await crm_di.entity_service.text_search(query, namespace=None, limit=5)
            target = next((e for e, _s in entity_rows if f"move-fact-{unique_id}" in e.name), None)
            assert target is not None, "сущность для переезда не найдена"
            _ = await crm_di.entity_service.update_entity(
                target.entity_id, {"namespace": namespace}
            )
        finally:
            clear_context()

    # 1. в company workspace — user2 видит (company-wide доступ банка)
    assert await visible_for(user_2), "company-visible факт не виден user2 до переезда"

    # 2. переезд в personal user1 — user2 мгновенно теряет доступ, владелец сохраняет
    await move_to(personal_ns)
    assert not await visible_for(user_2, initiator=user_1), (
        "УТЕЧКА move: сущность переехала в personal, но осталась видимой user2 — stale link-тюпл"
    )
    assert await visible_for(user_1, initiator=user_1), (
        "владелец потерял сущность после переезда в своё personal"
    )

    # 3. обратно в company workspace — user2 снова видит
    await move_to(bank)
    assert await visible_for(user_2), (
        "сущность не вернулась в company-visible после обратного переезда"
    )


@pytest.mark.asyncio
async def test_backfill_legacy_drop_idempotent_and_enforces(
    di: FlowsDi,
    crm_di: CrmDi,
    unique_id: str,
) -> None:
    """B7 strict: backfill legacy-drop идемпотентен на реальной FGA и восстанавливает enforcement.

    Воспроизводим pre-hardening состояние: вручную пишем legacy company viewer/editor
    тюплы на personal namespace — утечка реальна (user2 видит чужое пространство).
    Первый прогон drop'а: legacy сняты, user2 отрезан. Второй прогон: ноль удалений,
    состояние неизменно — идемпотентность re-run доказана строго, а не по построению.
    """
    company = f"bfl-{unique_id}"
    user_1 = f"bfl-u1-{unique_id}"
    user_2 = f"bfl-u2-{unique_id}"
    bank = f"bfl-bank-{unique_id}"

    await _setup_company_with_bank(di, crm_di, company, user_1, [user_2], bank, unique_id)

    personal_ns = f"user-{user_1}"
    _ = set_context(_user_context(company, user_1, f"bseed_{unique_id}"))
    try:
        from core.namespace.membership import ensure_personal_namespace_for_user

        await ensure_personal_namespace_for_user(
            crm_di.namespace_service,
            User(user_id=user_1, name=f"User {user_1}"),
        )
        await crm_di.namespace_template_service.ensure_memory_types_in_namespace(personal_ns)
        await _seed_fact(
            crm_di,
            f"bfl-fact-{unique_id}",
            "Иван держит личную заметку про сделку",
            personal_ns,
            {"kind": "world", "scope": "user", "subject_user_id": user_1},
        )
    finally:
        clear_context()

    # Pre-hardening состояние: legacy company viewer/editor тюплы на personal namespace —
    # именно они до hardening делали «личное» видимым всей компании.
    from apps.crm.authz.tuples import (
        crm_namespace_company_editor_tuple,
        crm_namespace_company_viewer_tuple,
    )

    authz = crm_di.authz_service
    await authz.write(
        [
            crm_namespace_company_viewer_tuple(company, personal_ns),
            crm_namespace_company_editor_tuple(company, personal_ns),
        ]
    )

    async def user2_can_read() -> bool:
        from core.authz.models import AuthzObject, AuthzRelation, AuthzSubject

        return await authz.check(
            AuthzSubject.user(user_2),
            AuthzRelation.VIEWER,
            AuthzObject.crm_namespace(company, personal_ns),
        )

    assert await user2_can_read(), (
        "setup не воспроизвёл legacy-утечку: user2 должен видеть personal через company тюплы"
    )

    # Первый прогон drop — legacy снимаются.
    from apps.crm.authz.backfill import _drop_legacy_company_tuples

    personal_map = {(company, personal_ns): user_1}
    dropped_first = await _drop_legacy_company_tuples(authz, personal_map)
    assert dropped_first == 2, f"первый прогон обязан снять ровно 2 legacy-тюпла, снято {dropped_first}"
    assert not await user2_can_read(), (
        "enforcement не восстановлен: user2 всё ещё видит personal после drop"
    )

    # Второй прогон — идемпотентность: ноль удалений, состояние неизменно.
    dropped_second = await _drop_legacy_company_tuples(authz, personal_map)
    assert dropped_second == 0, (
        f"re-run не идемпотентен: второй прогон снял {dropped_second} тюплов"
    )
    assert not await user2_can_read(), "состояние изменилось после re-run"

    # Owner-цепь не пострадала от drop: владелец по-прежнему видит своё пространство.
    from core.authz.models import AuthzObject, AuthzRelation, AuthzSubject

    owner_sees = await authz.check(
        AuthzSubject.user(user_1),
        AuthzRelation.VIEWER,
        AuthzObject.crm_namespace(company, personal_ns),
    )
    assert owner_sees, "drop снёс owner-доступ — критическая регрессия идемпотентности"
