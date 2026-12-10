# -*- coding: utf-8 -*-
"""Strict capture_scope триумвирата: placement-резолв и retain в personal namespace.

Доказываем на реальной инфраструктуре (CRM, OpenFGA):
1. placement-матрица: agent в банк, session в банк со штампом, user в personal,
   fallback в банк с честной причиной при отсутствии инициатора или пространства
2. retain в personal namespace: write-path принимает личное пространство,
   типы памяти материализуются лениво, заметка создаётся идемпотентно
3. round-trip: записанное в personal читается recall'ом с subject_user_id
   и невидимо без него — полный контур user-scope
"""

from __future__ import annotations

import pytest

from apps.crm.di import CrmDi
from apps.crm.models.api import MemoryRecallRequest, MemoryRetainRequest
from apps.flows.di import FlowsDi
from apps.flows.src.models.resource import AgentMemoryResourceConfig
from apps.flows.src.runtime.llm_context_memory import build_memory_capture_placement
from core.context import clear_context, get_context, set_context
from core.identity.company_membership import set_company_member_roles
from core.models.context_models import Context
from core.models.identity_models import Company, User

pytestmark = [pytest.mark.timeout(180)]


def _config(scope: str, namespace: str = "bank") -> AgentMemoryResourceConfig:
    return AgentMemoryResourceConfig.model_validate({"namespace": namespace, "capture_scope": scope})


def test_placement_agent_scope_writes_bank_with_agent_stamp() -> None:
    placement = build_memory_capture_placement(
        config=_config("agent"),
        session_id="flow-1:ctx-1",
        initiator_user_id="user-1",
        personal_namespace_available=True,
    )
    assert placement.namespace == "bank"
    assert placement.effective_scope == "agent"
    assert placement.fallback_reason is None
    assert placement.stamp["scope"] == "agent"
    assert placement.stamp["flow_id"] == "flow-1"
    assert "session_id" not in placement.stamp
    assert "subject_user_id" not in placement.stamp


def test_placement_session_scope_writes_bank_with_session_stamp() -> None:
    placement = build_memory_capture_placement(
        config=_config("session"),
        session_id="flow-1:ctx-9",
        initiator_user_id=None,
        personal_namespace_available=False,
    )
    assert placement.namespace == "bank"
    assert placement.effective_scope == "session"
    assert placement.stamp["scope"] == "session"
    assert placement.stamp["session_id"] == "flow-1:ctx-9"
    assert placement.stamp["flow_id"] == "flow-1"


def test_placement_user_scope_writes_personal_namespace() -> None:
    placement = build_memory_capture_placement(
        config=_config("user"),
        session_id="flow-1:ctx-1",
        initiator_user_id="ivan-42",
        personal_namespace_available=True,
    )
    assert placement.namespace == "user-ivan-42"
    assert placement.effective_scope == "user"
    assert placement.stamp["scope"] == "user"
    assert placement.stamp["subject_user_id"] == "ivan-42"


def test_placement_user_scope_fallback_without_initiator() -> None:
    placement = build_memory_capture_placement(
        config=_config("user"),
        session_id="flow-1:ctx-1",
        initiator_user_id=None,
        personal_namespace_available=False,
    )
    assert placement.namespace == "bank"
    assert placement.effective_scope == "agent"
    assert placement.fallback_reason == "no_initiator"
    assert placement.stamp["scope"] == "agent"
    assert placement.stamp["capture_fallback_reason"] == "no_initiator"


def test_placement_user_scope_fallback_without_personal_namespace() -> None:
    placement = build_memory_capture_placement(
        config=_config("user"),
        session_id="flow-1:ctx-1",
        initiator_user_id="guest-ext",
        personal_namespace_available=False,
    )
    assert placement.namespace == "bank"
    assert placement.fallback_reason == "no_personal_namespace"
    assert placement.stamp["capture_fallback_reason"] == "no_personal_namespace"


def _user_context(company_id: str, user_id: str, tag: str) -> Context:
    return Context(
        user=User(user_id=user_id, name=f"User {user_id}"),
        active_company=Company(company_id=company_id, name=f"Company {company_id}", subdomain=""),
        session_id=f"cap_{tag}",
        channel="test",
        metadata={},
    )


@pytest.mark.asyncio
async def test_retain_into_personal_namespace_round_trip(
    di: FlowsDi,
    crm_di: CrmDi,
    unique_id: str,
) -> None:
    company = f"capco-{unique_id}"
    user_1 = f"capuser1-{unique_id}"
    bank = f"cap-bank-{unique_id}"

    company_row = Company(
        company_id=company,
        name=f"Company {company}",
        subdomain=f"cap-{unique_id}",
        owner_user_id=user_1,
        members={},
    )
    _ = await Company.set(company_row)
    user_row = User(user_id=user_1, name=f"User {user_1}")
    _ = await User.set(user_row)
    _ = await set_company_member_roles(
        authz=di.authz_service, company=company_row, user=user_row, roles=["owner"]
    )

    _ = set_context(_user_context(company, user_1, f"init_{unique_id}"))
    try:
        _ = await crm_di.company_init_service.initialize_company(company)
        _ = await crm_di.namespace_template_service.ensure_namespace_from_template(
            bank, None, "agent_memory"
        )
        from core.namespace.membership import ensure_personal_namespace_for_user

        await ensure_personal_namespace_for_user(crm_di.namespace_service, user_row)
        personal_ns = f"user-{user_1}"

        # retain в personal namespace — раньше 409 conflict, теперь user-scope write-path.
        # Типы памяти материализуются лениво внутри retain, явный вызов не нужен.
        key = f"cap-retain-{unique_id}"
        marker = f"маркер-предпочтения-{unique_id}"
        first = await crm_di.task_service.retain_memory(
            MemoryRetainRequest(
                namespace=personal_ns,
                content=f"Иван любит короткие демо по вторникам. {marker}",
                idempotency_key=key,
                title="LLM window user-scope",
                metadata={"scope": "user", "subject_user_id": user_1},
            )
        )
        assert first.created is True
        assert first.namespace == personal_ns

        # идемпотентность: повтор с тем же ключом — та же заметка, не вторая
        second = await crm_di.task_service.retain_memory(
            MemoryRetainRequest(
                namespace=personal_ns,
                content=f"Иван любит короткие демо по вторникам. {marker}",
                idempotency_key=key,
                title="LLM window user-scope",
            )
        )
        assert second.created is False
        assert second.note_id == first.note_id

        # типы памяти материализовались: fact записывается без ручного ensure
        _ = await crm_di.entity_service.create_entity(
            entity_type="fact",
            name=f"materialized-proof-{unique_id}",
            description="тип доступен после retain",
            attributes={"kind": "world"},
            namespace=personal_ns,
        )

        # round-trip: recall с subject видит personal слой, без subject — нет.
        # Ищем fact: заметка retain — сырой материал для асинхронного разбора,
        # а experience-контур runtime пишет fact напрямую — он recallable сразу.
        response_subject = await crm_di.entity_service.recall_memory(
            MemoryRecallRequest(
                namespace=bank,
                query="materialized proof тип доступен после retain",
                budget="wide",
                max_tokens=4096,
            )
        )
        names_subject = [item.name for item in response_subject.items]
        assert any(f"materialized-proof-{unique_id}" in n for n in names_subject), (
            f"факт personal слоя не найден в recall субъекта: {names_subject}"
        )

        outsider_context = get_context()
        assert outsider_context is not None
        outsider_context.metadata = {
            **outsider_context.metadata,
            "initiator_user_id": f"capuser-outsider-{unique_id}",
        }
        response_plain = await crm_di.entity_service.recall_memory(
            MemoryRecallRequest(
                namespace=bank,
                query="materialized proof тип доступен после retain",
                budget="wide",
                max_tokens=4096,
            )
        )
        names_plain = [item.name for item in response_plain.items]
        assert not any("materialized-proof" in n for n in names_plain), (
            f"УТЕЧКА: personal факт виден без subject: {names_plain}"
        )
    finally:
        clear_context()
