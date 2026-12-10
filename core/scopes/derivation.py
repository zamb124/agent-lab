"""Деривация ScopeContext из platform context — единственный легитимный источник.

Zero-trust зеркало секретов: измерения исполнения (initiator/session) никогда не
приходят из клиентского payload — они выводятся из контекста, который для
service-to-service вызовов восстановлен из подписанного HMAC envelope
(core/internal_context_headers). Внешний caller физически не может подменить
ни initiator, ни session: envelope подписан, а в своей сессии он — сам initiator.
"""

from __future__ import annotations

from collections.abc import Mapping

from core.models.context_models import Context
from core.scopes.models import ArtifactScope, ScopeContext, ScopeDimension
from core.scopes.stamping import artifact_scope_from_attributes
from core.types import JsonValue

_INITIATOR_METADATA_KEY = "initiator_user_id"


def initiator_from_context(context: Context) -> str | None:
    """Человек-инициатор исполнения: employee — из metadata envelope, человек — сам себе.

    Для cron/A2A исполнения без человека — None: user-scope память честно невидима,
    а не деградирует в чужую.
    """
    raw = context.metadata.get(_INITIATOR_METADATA_KEY)
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return context.user.user_id


def scope_context_from_context(context: Context, *, company_id: str, flow_id: str | None = None) -> ScopeContext:
    """Единая точка сборки ScopeContext для read/write путей доменов.

    session — из контекста исполнения (worker восстанавливает из envelope или task data);
    у человека в браузере session_id — его auth-сессия, которая никогда не совпадает
    с flow execution session ids: session-факты честно невидимы ему — по построению.
    """
    return ScopeContext(
        company_id=company_id,
        executor_user_id=context.user.user_id,
        initiator_user_id=initiator_from_context(context),
        flow_id=flow_id,
        session_id=context.session_id or None,
    )


def validate_scope_stamp_coherence(
    attributes: Mapping[str, JsonValue],
    context: Context,
) -> ArtifactScope | None:
    """Проверяет что клиентский scope-штамп когерентен propagated identity.

    Zero-trust правило записи: никто не может штамповать артефакт чужим измерением —
    - user-scope: subject обязан быть initiator текущего исполнения (память о собеседнике
      пишется только в его измерении; для человека-initiator — о нём самом);
    - session-scope: session штампа обязана быть сессией текущего исполнения;
    - agent-scope: базовый уровень, когерентен всегда.

    Подделка невозможна даже через trusted service-to-service цепочку: envelope несёт
    честные initiator/session, а пользовательский код (sandbox capabilities) не управляет
    конвертом. Возвращает разобранный штамп или None (штампа нет — писатель не заявлял
    скоуп, домен применяет честный дефолт).
    """
    artifact = artifact_scope_from_attributes(attributes)
    if artifact is None:
        return None
    if artifact.scope == ScopeDimension.AGENT:
        return artifact
    if artifact.scope == ScopeDimension.USER:
        initiator = initiator_from_context(context)
        if artifact.subject_user_id is not None and artifact.subject_user_id == initiator:
            return artifact
        raise ValueError(
            "scope stamp forgery: user-scope subject does not match the execution initiator"
        )
    if artifact.scope == ScopeDimension.SESSION:
        session = context.session_id or None
        if artifact.session_id is not None and session is not None and artifact.session_id == session:
            return artifact
        raise ValueError(
            "scope stamp forgery: session-scope session_id does not match the execution session"
        )
    raise ValueError(f"unknown scope dimension: {artifact.scope}")


__all__ = ["initiator_from_context", "scope_context_from_context", "validate_scope_stamp_coherence"]
