# -*- coding: utf-8 -*-
"""Strict recall со скоупами триумвирата: user-fan-out в personal и session-фильтрация.

Доказываем на реальной инфраструктуре (NETWORKLE, OpenFGA, pgvector):
1. session-scope: факты со штампом session вечны, но видны только внутри своей сессии
2. user-scope: subject_user_id открывает personal namespace собеседника в веер recall
3. backward compat: без subject/session поведение чисто agent-scope, как прежде
"""

from __future__ import annotations

import asyncio

import pytest

from apps.flows.di import FlowsDi
from apps.networkle.di import NetworkleDi
from apps.networkle.models.api import EntityCreate, MemoryRecallRequest
from apps.networkle.models.entity_type import EntityType
from apps.networkle.models.memory_month import (
    SEARCH_LIMIT,
    STORAGE_LIMIT,
    WRITE_LIMIT,
    MemoryMonth,
    write_units,
)
from apps.networkle.models.networkle_entity import NetworkleEntity
from apps.networkle.realtime.operations import op_entities_create
from core.clients.networkle_models import NetworkleMemoryReflectArgs
from core.context import clear_context, get_context, set_context
from core.errors.boundary import PlatformConflictError, PlatformUnavailableError
from core.identity.company_membership import set_company_member_roles
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.types import JsonObject
from core.utils.time import utcnow
from tests.fixtures.scope import bind_attempt

pytestmark = [
    pytest.mark.no_test_doubles, pytest.mark.usefixtures("networkle_service"),
    pytest.mark.asyncio, pytest.mark.timeout(180),
]


def _user_context(company_id: str, user_id: str, tag: str) -> Context:
    return Context(
        user=User(user_id=user_id, name=f"User {user_id}"),
        active_company=Company(company_id=company_id, name=f"Company {company_id}", subdomain=""),
        session_id=f"scope_{tag}",
        channel="test",
        metadata={},
    )


async def _recall_names(
    networkle_di: NetworkleDi,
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
    response = await networkle_di.entity_service.recall_memory(
        MemoryRecallRequest(
            namespace=namespace,
            query=query,
            budget="wide",
            max_tokens=4096,
        )
    )
    return [item.name for item in response.items]


async def _setup_company(
    di: FlowsDi,
    networkle_di: NetworkleDi,
    company_id: str,
    owner_id: str,
    member_ids: list[str],
    bank: str | None,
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
        _ = await networkle_di.company_init_service.initialize_company(company_id)
        if bank is not None:
            _ = await networkle_di.namespace_template_service.ensure_namespace_from_template(
                bank, None, "agent_memory"
            )
    finally:
        clear_context()


async def test_personal_memory_before_first_bank(
    di: FlowsDi, networkle_di: NetworkleDi, unique_id: str,
) -> None:
    from core.namespace.membership import ensure_personal_namespace_for_user

    company = f"fresh-{unique_id}"
    owner = f"owner-{unique_id}"
    await _setup_company(di, networkle_di, company, owner, [], None, unique_id)
    _ = set_context(_user_context(company, owner, f"fresh_{unique_id}"))
    try:
        await ensure_personal_namespace_for_user(
            networkle_di.namespace_service, User(user_id=owner, name=f"User {owner}")
        )
        personal = f"user-{owner}"
        required = {"fact", "observation", "mental_model"}
        before = await EntityType.catalog_by_is_system_desc_and_type_id_asc()
        assert not any(row.type_id in required for row in before)
        ensure = networkle_di.namespace_template_service.ensure_memory_types_in_namespace
        _ = await asyncio.gather(ensure(personal), ensure(personal))
        await ensure(personal)
        after = await EntityType.catalog_by_is_system_desc_and_type_id_asc()
        rows = [row for row in after if row.type_id in required]
        assert sorted(row.type_id for row in rows) == sorted(required)
        assert all(row.company_id == company and row.namespace == personal for row in rows)
    finally:
        clear_context()


async def _seed_fact(
    networkle_di: NetworkleDi,
    name: str,
    description: str,
    namespace: str,
    attributes: JsonObject | None = None,
) -> None:
    _ = await networkle_di.entity_service.create_entity(
        entity_type="fact",
        name=name,
        description=description,
        attributes=attributes or {"kind": "world"},
        namespace=namespace,
    )


async def test_session_scope_facts_visible_only_inside_own_session(
    di: FlowsDi,
    networkle_di: NetworkleDi,
    unique_id: str,
) -> None:
    company = f"sessa-{unique_id}"
    owner = f"sess-owner-{unique_id}"
    bank = f"sess-bank-{unique_id}"
    session_a = f"flow-1:ctx-a-{unique_id}"
    session_b = f"flow-1:ctx-b-{unique_id}"

    await _setup_company(di, networkle_di, company, owner, [], bank, unique_id)

    _ = set_context(_user_context(company, owner, f"seed_{unique_id}"))
    try:
        await _seed_fact(
            networkle_di,
            f"sess-a-fact-{unique_id}",
            "Сессия А: черновик анализа контракта",
            bank,
            {"kind": "experience", "scope": "session", "session_id": session_a},
        )
        await _seed_fact(
            networkle_di,
            f"sess-b-fact-{unique_id}",
            "Сессия Б: расчёт маржи по сделке",
            bank,
            {"kind": "experience", "scope": "session", "session_id": session_b},
        )
        await _seed_fact(
            networkle_di,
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
        names_no_session = await _recall_names(networkle_di, query, bank)
        assert any(f"shared-fact-{unique_id}" in n for n in names_no_session), (
            f"общий факт потерян без session: {names_no_session}"
        )
        assert not any("sess-a-fact" in n or "sess-b-fact" in n for n in names_no_session), (
            f"session-факты видны без session_id в контексте: {names_no_session}"
        )

        # session A: виден свой факт и общий, чужая сессия Б скрыта — вечность без протечки
        names_a = await _recall_names(networkle_di, query, bank, session_id=session_a)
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
        names_b = await _recall_names(networkle_di, query, bank, session_id=session_b)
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
    networkle_di: NetworkleDi,
    unique_id: str,
) -> None:
    company = f"usco-{unique_id}"
    user_1 = f"uscope1-{unique_id}"
    user_2 = f"uscope2-{unique_id}"
    bank = f"uscope-bank-{unique_id}"

    await _setup_company(di, networkle_di, company, user_1, [user_2], bank, unique_id)

    # user-scope факт о user1 живёт в ЕГО personal namespace — placement есть скоуп
    _ = set_context(_user_context(company, user_1, f"seedu_{unique_id}"))
    try:
        from core.namespace.membership import ensure_personal_namespace_for_user

        await ensure_personal_namespace_for_user(
            networkle_di.namespace_service,
            User(user_id=user_1, name=f"User {user_1}"),
        )
        personal_ns = f"user-{user_1}"
        await networkle_di.namespace_template_service.ensure_memory_types_in_namespace(personal_ns)
        await _seed_fact(
            networkle_di,
            f"ivan-preference-{unique_id}",
            "Иван предпочитает короткие отчёты без воды",
            personal_ns,
            {"kind": "world", "scope": "user", "subject_user_id": user_1},
        )
        await _seed_fact(
            networkle_di,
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
        names_subject1 = await _recall_names(networkle_di, query, bank, initiator_user_id=user_1)
        assert any(f"ivan-preference-{unique_id}" in n for n in names_subject1), (
            f"user-scope факт не найден при беседе с субъектом: {names_subject1}"
        )
        assert any(f"shared-supplier-{unique_id}" in n for n in names_subject1), (
            f"agent-scope слой потерян при subject: {names_subject1}"
        )

        # беседа с user2: personal user1 закрыт placement'ом — предпочтение невидимо
        names_subject2 = await _recall_names(networkle_di, query, bank, initiator_user_id=user_2)
        assert any(f"shared-supplier-{unique_id}" in n for n in names_subject2), (
            f"agent-scope слой потерян для user2: {names_subject2}"
        )
        assert not any("ivan-preference" in n for n in names_subject2), (
            f"УТЕЧКА user-scope: факты user1 видны при беседе с user2: {names_subject2}"
        )

        # исполнение user_2 без metadata initiator ( initiator==executor==user_2 ):
        # user-слой user1 закрыт, agent-слой работает
        names_no_subject = await _recall_names(networkle_di, query, bank)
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
        names_self = await _recall_names(networkle_di, query, bank)
        assert any(f"ivan-preference-{unique_id}" in n for n in names_self), (
            f"свой user-scope слой невидим владельцу без metadata initiator: {names_self}"
        )
    finally:
        clear_context()


async def test_personal_namespace_owner_only_enforcement(
    di: FlowsDi,
    networkle_di: NetworkleDi,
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

    await _setup_company(di, networkle_di, company, user_1, [user_2], bank, unique_id)

    personal_ns = f"user-{user_1}"
    _ = set_context(_user_context(company, user_1, f"eseed_{unique_id}"))
    try:
        from core.namespace.membership import ensure_personal_namespace_for_user

        await ensure_personal_namespace_for_user(
            networkle_di.namespace_service,
            User(user_id=user_1, name=f"User {user_1}"),
        )
        await networkle_di.namespace_template_service.ensure_memory_types_in_namespace(personal_ns)
        # факт, записанный самим user1 — owner-цепь
        await _seed_fact(
            networkle_di,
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
            networkle_di,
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
        names_owner = await _recall_names(networkle_di, query, bank, initiator_user_id=user_1)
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
        names_spoof = await _recall_names(networkle_di, query, bank, initiator_user_id=user_1)
        assert not any("own-fact" in n or "agent-written" in n for n in names_spoof), (
            f"УТЕЧКА через spoofed subject: personal user1 читается user2: {names_spoof}"
        )
        # 3. честный subject=user2 — тем более пусто
        names_honest = await _recall_names(networkle_di, query, bank, initiator_user_id=user_2)
        assert not any("own-fact" in n or "agent-written" in n for n in names_honest), (
            f"УТЕЧКА personal без гранта: {names_honest}"
        )
    finally:
        clear_context()

    # 4. владелец выдаёт грант user2 — канонический путь «агенты работают с пространством Ивана»
    from apps.networkle.authz.tuples import networkle_namespace_user_viewer_tuple

    await di.authz_service.write([networkle_namespace_user_viewer_tuple(company, personal_ns, user_2)])
    _ = set_context(_user_context(company, user_2, f"er3_{unique_id}"))
    try:
        names_granted = await _recall_names(networkle_di, query, bank, initiator_user_id=user_1)
        assert any(f"own-fact-{unique_id}" in n for n in names_granted), (
            f"грант не открыл доступ: {names_granted}"
        )
    finally:
        clear_context()


async def _reflect_names(
    networkle_di: NetworkleDi,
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
    request = NetworkleMemoryReflectArgs(
        namespace=namespace,
        query=query,
        budget="wide",
        max_tokens=4096,
    )
    _, ranked = await networkle_di.entity_service._retrieve_memory_items(
        request, namespace, is_memory_bank=True
    )
    return [item.name for item in ranked]


async def test_reflect_session_scope_filters_evidence_like_recall(
    di: FlowsDi,
    networkle_di: NetworkleDi,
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

    await _setup_company(di, networkle_di, company, owner, [], bank, unique_id)

    _ = set_context(_user_context(company, owner, f"rfseed_{unique_id}"))
    try:
        await _seed_fact(
            networkle_di,
            f"rf-sess-a-fact-{unique_id}",
            "Сессия А: черновик стратегии переговоров",
            bank,
            {"kind": "experience", "scope": "session", "session_id": session_a},
        )
        await _seed_fact(
            networkle_di,
            f"rf-sess-b-fact-{unique_id}",
            "Сессия Б: оценка рисков контракта",
            bank,
            {"kind": "experience", "scope": "session", "session_id": session_b},
        )
        await _seed_fact(
            networkle_di,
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
        names_none = await _reflect_names(networkle_di, query, bank)
        assert any(f"rf-shared-fact-{unique_id}" in n for n in names_none), (
            f"reflect потерял общий факт: {names_none}"
        )
        assert not any("rf-sess-a-fact" in n or "rf-sess-b-fact" in n for n in names_none), (
            f"DE-SCOPE через reflect: session-факты в evidence без session_id: {names_none}"
        )

        # session A — свой факт виден, чужой скрыт
        names_a = await _reflect_names(networkle_di, query, bank, session_id=session_a)
        assert any(f"rf-sess-a-fact-{unique_id}" in n for n in names_a), (
            f"reflect не нашёл факт своей сессии: {names_a}"
        )
        assert not any("rf-sess-b-fact" in n for n in names_a), (
            f"УТЕЧКА session через reflect: факт сессии Б в evidence сессии А: {names_a}"
        )

        # зеркально session Б
        names_b = await _reflect_names(networkle_di, query, bank, session_id=session_b)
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
    networkle_di: NetworkleDi,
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

    await _setup_company(di, networkle_di, company, user_1, [user_2], bank, unique_id)

    _ = set_context(_user_context(company, user_1, f"rfsubjseed_{unique_id}"))
    try:
        from core.namespace.membership import ensure_personal_namespace_for_user

        await ensure_personal_namespace_for_user(
            networkle_di.namespace_service,
            User(user_id=user_1, name=f"User {user_1}"),
        )
        personal_ns = f"user-{user_1}"
        await networkle_di.namespace_template_service.ensure_memory_types_in_namespace(personal_ns)
        await _seed_fact(
            networkle_di,
            f"rf-personal-fact-{unique_id}",
            "Личное предпочтение: короткие резюме вместо длинных отчётов",
            personal_ns,
            {"kind": "preference", "scope": "user", "subject_user_id": user_1},
        )
        await _seed_fact(
            networkle_di,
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
        names_subject = await _reflect_names(networkle_di, query, bank)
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
        names_no_subject = await _reflect_names(networkle_di, query, bank)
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
    networkle_di: NetworkleDi,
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

    await _setup_company(di, networkle_di, company, user_1, [user_2], bank, unique_id)

    _ = set_context(_user_context(company, user_1, f"mvseed_{unique_id}"))
    try:
        from core.namespace.membership import ensure_personal_namespace_for_user

        await ensure_personal_namespace_for_user(
            networkle_di.namespace_service,
            User(user_id=user_1, name=f"User {user_1}"),
        )
        personal_ns = f"user-{user_1}"
        await networkle_di.namespace_template_service.ensure_memory_types_in_namespace(personal_ns)
        await _seed_fact(
            networkle_di,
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
            names = await _recall_names(networkle_di, query, bank, initiator_user_id=initiator)
            return any(f"move-fact-{unique_id}" in n for n in names)
        finally:
            clear_context()

    async def move_to(namespace: str) -> None:
        _ = set_context(_user_context(company, user_1, f"mvmove_{unique_id}"))
        try:
            entity_rows = await networkle_di.entity_service.text_search(query, namespace=None, limit=5)
            target = next((e for e, _s in entity_rows if f"move-fact-{unique_id}" in e.name), None)
            assert target is not None, "сущность для переезда не найдена"
            _ = await networkle_di.entity_service.update_entity(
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
    networkle_di: NetworkleDi,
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

    await _setup_company(di, networkle_di, company, user_1, [user_2], bank, unique_id)

    personal_ns = f"user-{user_1}"
    _ = set_context(_user_context(company, user_1, f"bseed_{unique_id}"))
    try:
        from core.namespace.membership import ensure_personal_namespace_for_user

        await ensure_personal_namespace_for_user(
            networkle_di.namespace_service,
            User(user_id=user_1, name=f"User {user_1}"),
        )
        await networkle_di.namespace_template_service.ensure_memory_types_in_namespace(personal_ns)
        await _seed_fact(
            networkle_di,
            f"bfl-fact-{unique_id}",
            "Иван держит личную заметку про сделку",
            personal_ns,
            {"kind": "world", "scope": "user", "subject_user_id": user_1},
        )
    finally:
        clear_context()

    # Pre-hardening состояние: legacy company viewer/editor тюплы на personal namespace —
    # именно они до hardening делали «личное» видимым всей компании.
    from apps.networkle.authz.tuples import (
        networkle_namespace_company_editor_tuple,
        networkle_namespace_company_viewer_tuple,
    )

    authz = networkle_di.authz_service
    await authz.write(
        [
            networkle_namespace_company_viewer_tuple(company, personal_ns),
            networkle_namespace_company_editor_tuple(company, personal_ns),
        ]
    )

    async def user2_can_read() -> bool:
        from core.authz.models import AuthzObject, AuthzRelation, AuthzSubject

        return await authz.check(
            AuthzSubject.user(user_2),
            AuthzRelation.VIEWER,
            AuthzObject.networkle_namespace(company, personal_ns),
        )

    assert await user2_can_read(), (
        "setup не воспроизвёл legacy-утечку: user2 должен видеть personal через company тюплы"
    )

    # Первый прогон drop — legacy снимаются.
    from apps.networkle.authz.backfill import _drop_legacy_company_tuples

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
        AuthzObject.networkle_namespace(company, personal_ns),
    )
    assert owner_sees, "drop снёс owner-доступ — критическая регрессия идемпотентности"

async def test_note_embedding_denial_does_not_consume_write_or_leave_duplicate(
    di: FlowsDi, networkle_di: NetworkleDi, unique_id: str,
) -> None:
    company, owner, bank = f"embed-{unique_id}", f"owner-{unique_id}", f"bank-{unique_id}"
    await _setup_company(di, networkle_di, company, owner, [], bank, unique_id)
    payload = EntityCreate(entity_type="note", name="Draft", description="Test note", namespace=bank)
    denied = _user_context(company, f"unknown-{unique_id}", unique_id)
    _ = set_context(denied)
    try:
        before = await MemoryMonth.allowance(company)
        with pytest.raises(PlatformUnavailableError) as failure:
            _ = await op_entities_create(payload, user=denied.user, di=networkle_di)
        assert failure.value.error_code == "embedding_request_failed"
        assert failure.value.error_params["status"] == 403
        assert (await MemoryMonth.allowance(company)).writes_used == before.writes_used
        assert not await NetworkleEntity.list_by_namespace_and_entity_type(
            company_id=company, namespace=bank, entity_type="note",
        )
        allowed = _user_context(company, owner, unique_id)
        _ = set_context(allowed)
        created = await op_entities_create(payload, user=allowed.user, di=networkle_di)
        notes = await NetworkleEntity.list_by_namespace_and_entity_type(
            company_id=company, namespace=bank, entity_type="note",
        )
        assert [note.entity_id for note in notes] == [created.entity_id]
        assert (await MemoryMonth.allowance(company)).writes_used == before.writes_used + 1
    finally:
        clear_context()


async def test_monthly_allowance_isolated_between_attempts(unique_id: str) -> None:
    now = utcnow()
    with bind_attempt(f"test_{unique_id}_first"):
        key = MemoryMonth.key("system", now)
        assert MemoryMonth.key("another", now) != key
        assert MemoryMonth.key("system", now.replace(day=1)) == key
        assert MemoryMonth.key("system", now.replace(year=now.year + 1, day=1)) != key
        with bind_attempt(f"test_{unique_id}_second"):
            assert MemoryMonth.key("system", now) != key
        assert MemoryMonth.key("system", now) == key


async def test_company_memory_allowance(di: FlowsDi, networkle_di: NetworkleDi, unique_id: str) -> None:
    company = f"quota-{unique_id}"
    owner = f"owner-{unique_id}"
    bank = f"bank-{unique_id}"
    await _setup_company(di, networkle_di, company, owner, [], bank, unique_id)
    _ = set_context(_user_context(company, owner, f"quota_{unique_id}"))
    try:
        assert write_units("я" * 4096) == 1
        assert write_units("я" * 4097) == 2
        _ = await MemoryMonth.set(MemoryMonth(
            memory_month_id=MemoryMonth.key(company, utcnow()),
            searches=SEARCH_LIMIT - 1, writes=WRITE_LIMIT - 1,
        ))
        with pytest.raises(ValueError, match="cancelled"):
            async with MemoryMonth.search(company):
                raise ValueError("cancelled")

        async def take_last_search() -> bool:
            try:
                async with MemoryMonth.search(company):
                    return True
            except PlatformConflictError as exc:
                assert exc.error_code == "memory_search_limit"
                return False

        assert sum(await asyncio.gather(*(take_last_search() for _ in range(6)))) == 1
        await _seed_fact(networkle_di, "Shipment", "March 19", bank)
        with pytest.raises(PlatformConflictError) as limit:
            await _seed_fact(networkle_di, "Another shipment", "March 21", bank)
        assert limit.value.error_code == "memory_write_limit"
        result = await MemoryMonth.allowance(company)
        assert result.searches_used == SEARCH_LIMIT
        assert result.writes_used == WRITE_LIMIT
        assert result.storage_used_bytes > 0
    finally:
        clear_context()


async def test_full_bank_rolls_back_write_and_reclaims_space(
    di: FlowsDi, networkle_di: NetworkleDi, unique_id: str,
) -> None:
    company = f"storage-{unique_id}"
    owner = f"owner-{unique_id}"
    bank = f"bank-{unique_id}"
    await _setup_company(di, networkle_di, company, owner, [], bank, unique_id)
    _ = set_context(_user_context(company, owner, f"storage_{unique_id}"))
    try:
        # Fill only the space left after company initialization, including the name and JSON in each chunk.
        initial = await MemoryMonth.allowance(company)
        chunk = 1024 * 1024
        text = "x" * (chunk - len(b"old{}"))
        assert initial.storage_used_bytes < len(text)
        for index in range(STORAGE_LIMIT // chunk):
            _ = await NetworkleEntity.create(NetworkleEntity(
                entity_id=f"archive-{unique_id}-{index}", company_id=company, namespace=bank,
                entity_type="fact", name="old", user_id=owner, attributes={},
                description=text[initial.storage_used_bytes:] if index == 0 else text,
            ))
        full = await MemoryMonth.allowance(company)
        assert full.storage_used_bytes == full.storage_limit_bytes == 50 * chunk
        with pytest.raises(PlatformConflictError) as rejected:
            await _seed_fact(networkle_di, "Новый заказ", "Отгрузка 19 марта", bank)
        assert rejected.value.error_code == "memory_storage_limit"
        after = await MemoryMonth.allowance(company)
        assert after.storage_used_bytes == full.storage_used_bytes
        assert after.writes_used == full.writes_used
        assert await NetworkleEntity.delete_returning(f"archive-{unique_id}-0") is not None
        await _seed_fact(networkle_di, "Новый заказ", "Отгрузка 19 марта", bank)
        restored = await MemoryMonth.allowance(company)
        assert restored.writes_used == full.writes_used + 1
        assert STORAGE_LIMIT - chunk < restored.storage_used_bytes < STORAGE_LIMIT
    finally:
        clear_context()
