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
from core.scopes.models import ArtifactScope, ScopeContext, ScopeDimension, scope_visible
from core.scopes.stamping import (
    SCOPE_ATTR,
    SCOPE_FLOW_ID_ATTR,
    SCOPE_SESSION_ID_ATTR,
    SCOPE_SUBJECT_USER_ID_ATTR,
    artifact_scope_from_attributes,
    artifact_scope_is_protected,
)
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


def validate_scope_stamp_mutation(
    existing_attributes: Mapping[str, JsonValue],
    incoming_attributes: Mapping[str, JsonValue],
    context: Context,
) -> None:
    """Zero-trust правило мутации: существующую защиту изменяет только её владелец.

    Дополняет coherence-валидацию, которая сама по себе пропускает de-scoping:
    перезапись чужого session/user штампа на agent (agent когерентен всегда) или
    полное удаление штамп-ключей снимало бы защиту без всякой проверки, а lateral
    move user/X → user/attacker когерентен для attacker'а (initiator==subject) —
    кража через легитимную форму. Поэтому любая мутация существующего user/session
    штампа (изменение или удаление любого штамп-ключа) требует владения штампом:

    - user-scope: initiator текущего исполнения обязан быть subject существующего штампа;
    - session-scope: сессия текущего исполнения обязана быть сессией существующего штампа;
    - agent-scope и отсутствие штампа — защиты нет, мутация свободна (incoming при этом
      всё равно обязан быть когерентен — проверяется отдельно validate_scope_stamp_coherence).

    Echo (штамп-ключи не изменились) — не мутация: сохранение сущности с полным JSONB
    attributes не является заявлением скоупа. Внутренний pipeline не проходит через
    op-границу и не затрагивается.
    """
    existing = artifact_scope_from_attributes(existing_attributes)
    if existing is None or not artifact_scope_is_protected(existing):
        return
    if not _stamp_keys_for_comparison(existing_attributes, incoming_attributes):
        return
    if existing.scope == ScopeDimension.USER:
        initiator = initiator_from_context(context)
        if existing.subject_user_id is not None and existing.subject_user_id == initiator:
            return
        raise ValueError(
            "scope protection mutation forbidden: user-scope stamp is owned by its subject"
        )
    if existing.scope == ScopeDimension.SESSION:
        session = context.session_id or None
        if existing.session_id is not None and session is not None and existing.session_id == session:
            return
        raise ValueError(
            "scope protection mutation forbidden: session-scope stamp is owned by its session"
        )


def _stamp_keys_for_comparison(
    existing_attributes: Mapping[str, JsonValue],
    incoming_attributes: Mapping[str, JsonValue],
) -> bool:
    """True — штамп-ключи изменились мутацией (значение или удаление); False — echo."""
    for key in (SCOPE_ATTR, SCOPE_SUBJECT_USER_ID_ATTR, SCOPE_SESSION_ID_ATTR, SCOPE_FLOW_ID_ATTR):
        if incoming_attributes.get(key) != existing_attributes.get(key):
            return True
    return False


def scope_context_for_execution(context: Context | None, *, company_id: str | None = None) -> ScopeContext | None:
    """ScopeContext пользовательского исполнения; None — внутренний pipeline без user context.

    Внутренний pipeline (consolidation, distillation, system writes) не несёт контекста
    исполнения — фильтр скоупов к нему не применяется: он читает граф целиком по контракту,
    а граница приватности стоит на read-путях исполнения (scopes.mdc).
    """
    if context is None or not context.user.user_id:
        return None
    cid = company_id
    if cid is None and context.active_company is not None:
        cid = context.active_company.company_id
    if cid is None:
        return None
    return scope_context_from_context(context, company_id=cid)


def artifact_visible_in_context(
    attributes: Mapping[str, JsonValue],
    scope_ctx: ScopeContext | None,
) -> bool:
    """Видимость scope-штампованного артефакта в контексте исполнения.

    None контекст — внутренний pipeline: фильтр не применяется. Артефакт без штампа —
    доменный контент вне scope-модели (бизнес-сущности NETWORKLE, wiki, файлы): его видимость
    определяется контейнером и FGA, scope-фильтр к нему неприменим по построению.
    """
    if scope_ctx is None:
        return True
    artifact = artifact_scope_from_attributes(attributes)
    if artifact is None:
        return True
    return scope_visible(artifact, scope_ctx)


def rag_visibility_filter(scope_ctx: ScopeContext) -> dict[str, JsonValue]:
    """Metadata-фильтр видимости для RAG retrieval — зеркало ``scope_visible`` в where-форме.

    Единственная каноническая формулировка retrieval-правила; применяется на search-границе
    и объединяется с клиентским фильтром через ``$and``, так что клиент не может ослабить
    приватность. Ветки ``$or``:

    - штампа нет — доменный контент вне scope-модели (wiki, файлы, бизнес-документы);
    - agent — виден любому исполнению компании, а tenancy уже гарантирована namespace'ом;
    - user — только субъекту-инициатору; без инициатора ветка не строится вовсе;
    - session — только той же сессии; без session_id ветка не строится вовсе.

    Контекст без инициатора и сессии (cron, A2A без человека) получает честный минимум:
    unstamped + agent — чужие приватные chunk'и для такого исполнения не существуют.
    """
    branches: list[dict[str, JsonValue]] = [
        {SCOPE_ATTR: {"$exists": False}},
        {SCOPE_ATTR: ScopeDimension.AGENT.value},
    ]
    if scope_ctx.initiator_user_id:
        branches.append(
            {SCOPE_ATTR: ScopeDimension.USER.value, SCOPE_SUBJECT_USER_ID_ATTR: scope_ctx.initiator_user_id}
        )
    if scope_ctx.session_id:
        branches.append(
            {SCOPE_ATTR: ScopeDimension.SESSION.value, SCOPE_SESSION_ID_ATTR: scope_ctx.session_id}
        )
    return {"$or": branches}


def combine_rag_filters(
    client_filter: Mapping[str, JsonValue] | None,
    visibility_filter: Mapping[str, JsonValue],
) -> dict[str, JsonValue]:
    """Клиентский metadata-фильтр, суженный visibility-фильтром через ``$and``.

    Порядок не commutative по смыслу: visibility — обязательная граница, клиентский —
    опциональное сужение внутри неё. Клиент без фильтра получает чистую visibility-форму.
    """
    if not client_filter:
        return dict(visibility_filter)
    return {"$and": [dict(client_filter), dict(visibility_filter)]}


__all__ = [
    "artifact_visible_in_context",
    "combine_rag_filters",
    "initiator_from_context",
    "rag_visibility_filter",
    "scope_context_for_execution",
    "scope_context_from_context",
    "validate_scope_stamp_coherence",
]
