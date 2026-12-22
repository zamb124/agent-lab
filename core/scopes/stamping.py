"""Штамповка скоупов на артефактах: канонические ключи атрибутов и сборка штампа.

Одни ключи для всех доменов — memory-факты в NETWORKLE attributes, метаданные файлов,
секреты. Чтение штампа симметрично записи; отсутствие ключа scope означает
pre-canon артефакт (agent-scope по placement, см. scopes.mdc), а не ошибку.
"""

from __future__ import annotations

from collections.abc import Mapping

from core.scopes.models import ArtifactScope, ScopeDimension
from core.types import JsonValue

SCOPE_ATTR = "scope"
SCOPE_SUBJECT_USER_ID_ATTR = "subject_user_id"
SCOPE_SESSION_ID_ATTR = "session_id"
SCOPE_FLOW_ID_ATTR = "flow_id"


def scope_stamp_attributes(artifact: ArtifactScope) -> dict[str, str]:
    """Плоские атрибуты штампа для записи в attributes/metadata артефакта.

    Только присутствующие измерения — отсутствующие ключи не пишутся,
    чтобы не плодить null-мусор в JSONB.
    """
    stamp: dict[str, str] = {SCOPE_ATTR: str(artifact.scope)}
    if artifact.subject_user_id is not None:
        stamp[SCOPE_SUBJECT_USER_ID_ATTR] = artifact.subject_user_id
    if artifact.session_id is not None:
        stamp[SCOPE_SESSION_ID_ATTR] = artifact.session_id
    if artifact.flow_id is not None:
        stamp[SCOPE_FLOW_ID_ATTR] = artifact.flow_id
    return stamp


def artifact_scope_from_attributes(attributes: Mapping[str, JsonValue]) -> ArtifactScope | None:
    """Штамп из атрибутов артефакта; None — артефакт до эпохи скоупов.

    Невалидное значение scope — ошибка автора записи, не читателя: Zero-Guess
    требует упасть, а не угадать.
    """
    raw = attributes.get(SCOPE_ATTR)
    if raw is None:
        return None
    scope = ScopeDimension(str(raw))
    subject = attributes.get(SCOPE_SUBJECT_USER_ID_ATTR)
    session = attributes.get(SCOPE_SESSION_ID_ATTR)
    flow = attributes.get(SCOPE_FLOW_ID_ATTR)
    return ArtifactScope(
        scope=scope,
        subject_user_id=str(subject) if isinstance(subject, str) and subject else None,
        session_id=str(session) if isinstance(session, str) and session else None,
        flow_id=str(flow) if isinstance(flow, str) and flow else None,
    )


def build_artifact_scope(
    scope: ScopeDimension,
    *,
    subject_user_id: str | None = None,
    session_id: str | None = None,
    flow_id: str | None = None,
) -> ArtifactScope:
    """Сборка штампа с инвариантами измерений: каждый scope требует своё измерение.

    - user-scope без субъекта — невозможен: некому принадлежать;
    - session-scope без сессии — невозможен: негде существовать;
    - agent-scope измерений не требует: контейнер несёт affinity.
    """
    if scope == ScopeDimension.USER and not subject_user_id:
        raise ValueError("user-scope artifact requires subject_user_id")
    if scope == ScopeDimension.SESSION and not session_id:
        raise ValueError("session-scope artifact requires session_id")
    return ArtifactScope(
        scope=scope,
        subject_user_id=subject_user_id,
        session_id=session_id,
        flow_id=flow_id,
    )


def artifact_scope_is_protected(artifact: ArtifactScope) -> bool:
    """Штамп несёт привязанную к человеку или сессии защиту владения.

    user/session-scope приватны по построению; agent-scope защиты не несёт —
    видимость артефакта определяется контейнером. Единственная каноническая
    формулировка правила: mutation-валидация, cross-company копирование и
    любые новые потребители опираются на неё, а не на перечисление измерений.
    """
    return artifact.scope != ScopeDimension.AGENT


def strip_scope_stamp_attributes(attributes: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """Атрибуты без штамп-ключей — для рождения нового артефакта из существующего.

    Копия в другой компании или контексте — новый артефакт со своей скоуп-историей,
    а не продолжение штампа оригинала: перенос ключей создавал бы zombie (чужой
    subject/session не существует в новом контексте) или шум (agent-штамп без
    flow-affinity). Существующий артефакт так не редактируется — снятие защиты
    с живого артефакта это мутация под validate_scope_stamp_mutation, не strip.
    """
    return {
        key: value
        for key, value in attributes.items()
        if key not in (SCOPE_ATTR, SCOPE_SUBJECT_USER_ID_ATTR, SCOPE_SESSION_ID_ATTR, SCOPE_FLOW_ID_ATTR)
    }


__all__ = [
    "SCOPE_ATTR",
    "SCOPE_FLOW_ID_ATTR",
    "SCOPE_SESSION_ID_ATTR",
    "SCOPE_SUBJECT_USER_ID_ATTR",
    "artifact_scope_from_attributes",
    "artifact_scope_is_protected",
    "strip_scope_stamp_attributes",
    "build_artifact_scope",
    "scope_stamp_attributes",
]
