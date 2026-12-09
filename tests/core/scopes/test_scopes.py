"""Контракт триумвирата скоупов: матрица видимости, штамповка, инварианты измерений.

Чистая pure-логика без хранилища: scope_visible решает видимость артефакта в
контексте исполнения; штамп записи симметричен чтению; измерения обязательны
по скоупу (Zero-Guess: user без субъекта и session без сессии не существуют).
"""

from __future__ import annotations

import pytest

from core.scopes import (
    ScopeContext,
    ScopeDimension,
    artifact_scope_from_attributes,
    build_artifact_scope,
    scope_stamp_attributes,
    scope_visible,
)


def _ctx(
    *,
    initiator: str | None = "user-ivan",
    session: str | None = "flow-1:ctx-1",
    executor: str = "flow_employee_flow-1",
) -> ScopeContext:
    return ScopeContext(
        company_id="acme",
        executor_user_id=executor,
        initiator_user_id=initiator,
        flow_id="flow-1",
        session_id=session,
    )


# --- Матрица видимости: agent ---


def test_agent_scope_visible_to_any_execution() -> None:
    artifact = build_artifact_scope(ScopeDimension.AGENT, flow_id="flow-1")
    assert scope_visible(artifact, _ctx()) is True


def test_agent_scope_visible_without_initiator_and_session() -> None:
    # cron-trigger: ни собеседника, ни человека — agent-артефакт виден всегда.
    artifact = build_artifact_scope(ScopeDimension.AGENT, flow_id="flow-1")
    assert scope_visible(artifact, _ctx(initiator=None, session=None)) is True


# --- Матрица видимости: user ---


def test_user_scope_visible_to_subject_counterpart() -> None:
    artifact = build_artifact_scope(ScopeDimension.USER, subject_user_id="user-ivan")
    assert scope_visible(artifact, _ctx(initiator="user-ivan")) is True


def test_user_scope_hidden_from_other_counterpart() -> None:
    artifact = build_artifact_scope(ScopeDimension.USER, subject_user_id="user-ivan")
    assert scope_visible(artifact, _ctx(initiator="user-marina")) is False


def test_user_scope_hidden_without_initiator() -> None:
    # A2A/cron без человека: user-артефакт честно отсутствует, а не утекает.
    artifact = build_artifact_scope(ScopeDimension.USER, subject_user_id="user-ivan")
    assert scope_visible(artifact, _ctx(initiator=None)) is False


def test_user_scope_requires_subject() -> None:
    with pytest.raises(ValueError, match="subject_user_id"):
        build_artifact_scope(ScopeDimension.USER)


# --- Матрица видимости: session ---


def test_session_scope_visible_inside_same_session() -> None:
    artifact = build_artifact_scope(ScopeDimension.SESSION, session_id="flow-1:ctx-1")
    assert scope_visible(artifact, _ctx(session="flow-1:ctx-1")) is True


def test_session_scope_hidden_in_other_session() -> None:
    artifact = build_artifact_scope(ScopeDimension.SESSION, session_id="flow-1:ctx-1")
    assert scope_visible(artifact, _ctx(session="flow-1:ctx-2")) is False


def test_session_scope_hidden_without_context_session() -> None:
    artifact = build_artifact_scope(ScopeDimension.SESSION, session_id="flow-1:ctx-1")
    assert scope_visible(artifact, _ctx(session=None)) is False


def test_session_scope_requires_session() -> None:
    with pytest.raises(ValueError, match="session_id"):
        build_artifact_scope(ScopeDimension.SESSION)


# --- Штамповка: запись симметрична чтению ---


def test_stamp_roundtrip_preserves_all_dimensions() -> None:
    artifact = build_artifact_scope(
        ScopeDimension.USER,
        subject_user_id="user-ivan",
        session_id="flow-1:ctx-1",
        flow_id="flow-1",
    )
    attrs = scope_stamp_attributes(artifact)
    assert attrs["scope"] == "user"
    assert attrs["subject_user_id"] == "user-ivan"
    assert attrs["session_id"] == "flow-1:ctx-1"
    assert attrs["flow_id"] == "flow-1"
    restored = artifact_scope_from_attributes(attrs)
    assert restored is not None
    assert restored.scope == ScopeDimension.USER
    assert restored.subject_user_id == "user-ivan"
    assert restored.session_id == "flow-1:ctx-1"
    assert restored.flow_id == "flow-1"


def test_stamp_omits_absent_dimensions() -> None:
    artifact = build_artifact_scope(ScopeDimension.AGENT)
    attrs = scope_stamp_attributes(artifact)
    assert attrs == {"scope": "agent"}


def test_attributes_without_scope_key_are_pre_canon() -> None:
    # Факты эпохи до скоупов несут session_id, но не scope — placement-семантика.
    assert artifact_scope_from_attributes({"session_id": "flow-1:ctx-1", "kind": "experience"}) is None
    assert artifact_scope_from_attributes({}) is None


def test_invalid_scope_value_is_author_error_not_reader_guess() -> None:
    with pytest.raises(ValueError):
        artifact_scope_from_attributes({"scope": "sometimes"})


# --- scope_visible через восстановленный штамп: сквозной путь ---


def test_stamped_session_fact_visibility_roundtrip() -> None:
    artifact = build_artifact_scope(ScopeDimension.SESSION, session_id="flow-1:ctx-1", flow_id="flow-1")
    attrs = scope_stamp_attributes(artifact)
    restored = artifact_scope_from_attributes(attrs)
    assert restored is not None
    assert scope_visible(restored, _ctx(session="flow-1:ctx-1")) is True
    assert scope_visible(restored, _ctx(session="flow-1:ctx-2")) is False
