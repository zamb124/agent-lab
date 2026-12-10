"""Strict fallback-контракт capture_scope: деградация приватности никогда не врёт (scopes.mdc).

Худший путь скоупов: пользователь просил user-scope (личное), но personal недоступен —
память пишется в общий банк. Контракт честности: штамп обязан говорить scope=agent
(не притворяться user), причина фиксируется в capture_fallback_reason. Ложный user-штамп
на общей памяти был бы худшим исходом: видимость шире обещанной при скрытой деградации.
"""

from __future__ import annotations

import pytest

from apps.flows.src.runtime.llm_context_memory import build_memory_capture_placement
from apps.flows.src.models.resource import AgentMemoryResourceConfig

pytestmark = pytest.mark.asyncio


def _config(bank: str = "memory-bank") -> AgentMemoryResourceConfig:
    return AgentMemoryResourceConfig(namespace=bank, capture_scope="user")


def test_user_scope_happy_path_writes_personal() -> None:
    placement = build_memory_capture_placement(
        config=_config(),
        session_id="flow1:ctx1",
        initiator_user_id="ivan",
        personal_namespace_available=True,
    )
    assert placement.namespace == "user-ivan"
    assert placement.stamp["scope"] == "user"
    assert placement.stamp["subject_user_id"] == "ivan"
    assert placement.effective_scope == "user"
    assert placement.fallback_reason is None
    assert "capture_fallback_reason" not in placement.stamp


def test_fallback_no_initiator_stamps_honest_agent() -> None:
    """Cron/A2A без человека-собеседника: память в банк, штамп честный agent, не ложный user."""
    placement = build_memory_capture_placement(
        config=_config(),
        session_id="flow1:ctx1",
        initiator_user_id=None,
        personal_namespace_available=True,
    )
    assert placement.namespace == "memory-bank", "fallback обязан писать в банк, не в personal"
    assert placement.stamp["scope"] == "agent", "деградация не врёт: штамп честный agent"
    assert placement.stamp["capture_fallback_reason"] == "no_initiator"
    assert placement.effective_scope == "agent"
    assert placement.requested_scope == "user", "запрос фиксируется для аудита"
    assert placement.fallback_reason == "no_initiator"
    # Ложное обещание приватности — худший исход: subject_user_id не выдумывается
    assert "subject_user_id" not in placement.stamp


def test_fallback_no_personal_namespace_stamps_honest_agent() -> None:
    """Внешний гость без personal: та же честная деградация с иной причиной."""
    placement = build_memory_capture_placement(
        config=_config(),
        session_id="flow1:ctx1",
        initiator_user_id="guest",
        personal_namespace_available=False,
    )
    assert placement.namespace == "memory-bank"
    assert placement.stamp["scope"] == "agent"
    assert placement.stamp["capture_fallback_reason"] == "no_personal_namespace"
    assert placement.fallback_reason == "no_personal_namespace"


def test_session_scope_stamps_session_dimension() -> None:
    config = AgentMemoryResourceConfig(namespace="memory-bank", capture_scope="session")
    placement = build_memory_capture_placement(
        config=config,
        session_id="flow1:ctx1",
        initiator_user_id="ivan",
        personal_namespace_available=True,
    )
    assert placement.namespace == "memory-bank", "session пишет в банк — recall фильтрует по session_id"
    assert placement.stamp["scope"] == "session"
    assert placement.stamp["session_id"] == "flow1:ctx1"
    assert placement.fallback_reason is None


def test_agent_scope_is_plain_bank_write() -> None:
    config = AgentMemoryResourceConfig(namespace="memory-bank", capture_scope="agent")
    placement = build_memory_capture_placement(
        config=config,
        session_id="flow1:ctx1",
        initiator_user_id="ivan",
        personal_namespace_available=True,
    )
    assert placement.namespace == "memory-bank"
    assert placement.stamp["scope"] == "agent"
    assert "session_id" not in placement.stamp
    assert "subject_user_id" not in placement.stamp
    assert placement.fallback_reason is None


def test_invariant_bank_write_never_claims_user_scope() -> None:
    """Инвариант честности по построению: ни одна комбинация не даёт scope=user на памяти в банке.

    Перебор всех путей placement: если namespace == банк, штамп не может обещать user-scope.
    Ложное обещание приватности хуже отказа — recall поверил бы штампу и показал общее как личное.
    """
    for initiator in (None, "", "ivan"):
        for available in (True, False):
            for scope in ("user", "agent", "session"):
                config = AgentMemoryResourceConfig(namespace="memory-bank", capture_scope=scope)
                placement = build_memory_capture_placement(
                    config=config,
                    session_id="flow1:ctx1",
                    initiator_user_id=initiator,
                    personal_namespace_available=available,
                )
                if placement.namespace == "memory-bank":
                    assert placement.stamp["scope"] != "user", (
                        f"ЛОЖНОЕ ОБЕЩАНИЕ: банк с user-штампом при {scope=}/{initiator=}/{available=}"
                    )
                if placement.stamp["scope"] == "user":
                    assert placement.namespace.startswith("user-"), (
                        f"user-штамм вне personal namespace: {placement.namespace}"
                    )
