"""Память агента в runtime: recall из NetWorkle в блок kind=memory и retain закрытого префикса окна."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from datetime import timedelta
from typing import Literal, Protocol

from a2a.types import Message
from pydantic import Field

from apps.flows.src.models.resource import (
    AgentMemoryResourceConfig,
    MemoryResourceConfig,
    PublishedMemoryConfig,
)
from apps.flows.src.state import ExecutionState
from core.clients.llm.messages import messages_to_openai
from core.clients.networkle_client import NetworkleClient
from core.llm_context import LLMContextProfile
from core.llm_context.models import LLMContextBlock
from core.llm_context.sources import LLMContextSourceRequest
from core.llm_context.token_counter import SimpleTokenCounter
from core.models import StrictBaseModel
from core.namespace.service import personal_namespace_name
from core.scopes.models import ScopeDimension
from core.scopes.stamping import build_artifact_scope, scope_stamp_attributes
from core.types import (
    JsonObject,
    JsonValue,
    parse_json_value,
    require_json_array,
    require_json_object,
)
from core.utils.time import format_instant, utcnow

RuntimeMemoryCompaction = Literal["raw"]


class MemoryRecallHook(Protocol):
    """Подписчик факта recall: runner выпускает событие памяти в A2A-стрим."""

    async def __call__(
        self,
        *,
        namespace: str,
        query_preview: str,
        hit_count: int,
        channels: JsonObject,
        top: list[JsonObject],
        duration_ms: int,
    ) -> None: ...


def _content_to_text(content: JsonValue) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                text = part.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "\n".join(parts)
    return ""


class NetworkleContextMemorySource:
    """Источник блока kind=memory: recall NetWorkle по имени пространства из agent_memory resource."""

    def __init__(
        self,
        *,
        networkle_client: NetworkleClient,
        namespace: str,
        session_id: str,
        recall_budget: str = "standard",
        max_tokens: int = 2048,
        freshness_days: int | None = None,
        include_sources: bool = True,
        on_recall: MemoryRecallHook | None = None,
        subject_user_id: str | None = None,
        read_scope: str = "bank",
        publication: PublishedMemoryConfig | None = None,
        state: ExecutionState | None = None,
    ) -> None:
        clean = namespace.strip()
        if clean == "":
            raise ValueError("memory namespace is required")
        self._networkle_client: NetworkleClient = networkle_client
        self._namespace: str = clean
        self._publication: PublishedMemoryConfig | None = publication
        self._state: ExecutionState | None = state
        self._read_scope: str = read_scope
        self._session_id: str = session_id
        # Триумвират скоупов (scopes.mdc): subject — человек-собеседник, чей personal
        # namespace добавляется в веер recall; session_id открывает session-факты этой
        # сессии. Оба — честный контекст исполнения, не конфиг ресурса.
        self._subject_user_id: str | None = subject_user_id
        self._recall_budget: str = recall_budget
        self._max_tokens: int = max_tokens
        self._freshness_days: int | None = freshness_days
        self._include_sources: bool = include_sources
        # Hook активности памяти: runner-контур подписывается на факт recall,
        # чтобы выпустить событие в A2A-стрим — чаты видят работу памяти живьём
        self._on_recall: MemoryRecallHook | None = on_recall
        # Дедупликация событий внутри одного прогона ноды: агентный цикл
        # пересобирает контекст на каждой итерации с тем же запросом —
        # пользователю нужен один чип recall на запрос, а не стопка дублей
        self._recall_emitted_queries: set[str] = set()

    @property
    def name(self) -> str:
        # Мультибанк: источник на банк, имена обязаны быть уникальны в реестре —
        # namespace в имени заодно честно маркирует provenance блоков памяти
        slug = "".join(
            ch if ch.isalnum() or ch in ("_", "-", ".") else "-" for ch in self._namespace
        )
        if slug != self._namespace:
            slug += "." + hashlib.sha256(self._namespace.encode()).hexdigest()[:12]
        return f"memory.{slug}"

    async def collect(self, request: LLMContextSourceRequest) -> list[LLMContextBlock]:
        query = request.query
        if query is None or query.strip() == "":
            return []
        clean_query = query.strip()
        # Измерения исполнения не выражаются в wire: propagation envelope несёт
        # initiator/session под HMAC end-to-end — NETWORKLE derive'ит scope-контекст сам.
        # Wire их не несёт по построению — подделка скоупов невыразима (scopes.mdc).
        recall_request: JsonObject = {
            "query": clean_query[:16000],
            "budget": self._recall_budget,
            "max_tokens": self._max_tokens,
        }
        started = utcnow()
        publication = self._publication
        if publication is not None:
            if self._state is None:
                raise ValueError("Publication requires session state")
            pins = self._state.memory_publication_revisions
            pinned = pins.get(publication.publication_id)
            if pinned and publication.revision and pinned != publication.revision:
                raise ValueError("Conflicting publication revision in this session")
            recall_request["publication_id"] = publication.publication_id
            recall_request["revision"] = pinned or publication.revision
            response = await self._networkle_client.memory_read(recall_request)
            revision = response.get("revision")
            if type(revision) is not int or revision < 1:
                raise ValueError("Invalid publication revision")
            expected = pinned or publication.revision
            if expected is not None and revision != expected:
                raise ValueError("Unexpected publication revision")
            self._state.memory_publication_revisions = {
                **self._state.memory_publication_revisions, publication.publication_id: revision,
            }
        else:
            recall_request.update({
                "namespace": self._namespace,
                "include_source": self._include_sources,
                "read_scope": self._read_scope,
            })
            if self._freshness_days is not None:
                now = utcnow()
                recall_request["occurred_start"] = format_instant(
                    now - timedelta(days=self._freshness_days)
                )
                recall_request["occurred_end"] = format_instant(now)
            response = await self._networkle_client.memory_recall(recall_request)
        mission = response.get("recall_mission")
        items = require_json_array(response.get("items"), "networkle.memory_recall.items")
        on_recall = self._on_recall
        if on_recall is not None and clean_query not in self._recall_emitted_queries:
            self._recall_emitted_queries.add(clean_query)
            channel_counts: dict[str, int] = {}
            top: list[JsonObject] = []
            for raw in items:
                if not isinstance(raw, dict):
                    continue
                match_types = raw.get("match_types")
                for match in match_types if isinstance(match_types, list) else []:
                    if isinstance(match, str):
                        channel_counts[match] = channel_counts.get(match, 0) + 1
                if len(top) < 3:
                    top.append(
                        {
                            "name": str(raw.get("name") or ""),
                            "entity_id": raw.get("entity_id"),
                            "source_url": raw.get("source_url"),
                            "entity_type": str(raw.get("entity_type") or ""),
                            "score": raw.get("score")
                            if isinstance(raw.get("score"), (int, float))
                            else 0,
                        }
                    )
            duration_ms = int((utcnow() - started).total_seconds() * 1000)
            await on_recall(
                namespace=self._namespace,
                query_preview=clean_query[:200],
                hit_count=len(items),
                channels={channel: count for channel, count in channel_counts.items()},
                top=top,
                duration_ms=duration_ms,
            )
        if not items:
            return []
        counter = SimpleTokenCounter()
        lines: list[str] = []
        if isinstance(mission, str) and mission.strip() != "":
            if counter.count_text(mission) < self._max_tokens // 4:
                lines.append("Memory mission: " + mission.strip())
        source_links: dict[str, str] = {}
        initial = len(lines)
        for raw in items:
            item = require_json_object(raw, "networkle.memory_recall.item")
            memory_type = str(item.get("entity_type") or "")
            content = str(item.get("content") or "").strip()
            if content == "":
                continue
            header = f"[{memory_type}] {str(item.get('name') or '')}".rstrip()
            parts = [header, content]
            citation = None
            for field in ("entity_id", "source_excerpt", "source_url"):
                value = item.get(field)
                if isinstance(value, str) and value:
                    if field == "source_url" and request.policy.source_links_only:
                        if publication is not None and value.startswith(("https://", "http://")):
                            citation = "source:" + hashlib.sha256(value.encode()).hexdigest()[:10]
                            parts.append(f"source_url: {citation}")
                        continue
                    parts.append(f"{field}: {value}")
            if publication is None:
                for field in ("file_evidence", "alternative_fact_ids"):
                    if field == "file_evidence" and not self._include_sources:
                        continue
                    if item.get(field):
                        values = require_json_array(item[field], f"networkle.memory_recall.item.{field}")
                        parts.append(f"{field}: " + json.dumps(values, ensure_ascii=False, separators=(",", ":")))
            entry = "\n".join(parts)
            if counter.count_text("\n\n".join([*lines, entry])) <= self._max_tokens:
                lines.append(entry)
                if citation is not None:
                    source_links[citation] = str(item["source_url"])
        if len(lines) == initial:
            return []
        body = "\n\n".join(lines)
        return [
            LLMContextBlock(
                kind="memory",
                budget_scope="memory",
                content=body,
                source_links=source_links,
                stable_key=f"agent-memory:{self._namespace}",
                priority=10,
                score=1.0,
                provenance={
                    "namespace": self._namespace,
                    **({"revision": response["revision"]} if publication is not None else {}),
                },
            )
        ]


def resolve_memory_context_source_for_runtime(
    *,
    networkle_client: NetworkleClient,
    settings: MemoryResourceConfig | None,
    state: ExecutionState | None,
    on_recall: MemoryRecallHook | None = None,
) -> NetworkleContextMemorySource | None:
    """Memory source есть только когда resource после склейки дал настройки банка."""
    if state is None or settings is None:
        return None
    return NetworkleContextMemorySource(
        networkle_client=networkle_client,
        namespace=settings.address,
        publication=settings if isinstance(settings, PublishedMemoryConfig) else None,
        state=state,
        read_scope=settings.effective_read_scope if isinstance(settings, AgentMemoryResourceConfig) else "bank",
        session_id=state.session_id,
        recall_budget=settings.recall_budget,
        max_tokens=settings.max_tokens,
        freshness_days=settings.freshness_days if isinstance(settings, AgentMemoryResourceConfig) else None,
        include_sources=settings.include_sources if isinstance(settings, AgentMemoryResourceConfig) else True,
        on_recall=on_recall,
        subject_user_id=state.initiator_user_id,
    )


class RuntimeMemoryCloseDecision(StrictBaseModel):
    """Решение о закрытии префикса окна: текст для retain и границы cursor."""

    cursor_key: str = Field(..., min_length=1)
    cursor: int = Field(..., ge=0)
    next_cursor: int = Field(..., ge=0)
    content: str = Field(..., min_length=1)
    idempotency_key: str = Field(..., min_length=1)


class RuntimeMemoryWriteResult(StrictBaseModel):
    """Результат retain-записи для проекции runtime state."""

    note_id: str = Field(..., min_length=1)
    cursor_key: str = Field(..., min_length=1)
    next_cursor: int = Field(..., ge=0)
    written: Literal[True] = True


def memory_cursor_key(node_id: str) -> str:
    return f"agent-memory:{node_id}"


def build_state_messages_memory_close_decision(
    *,
    state: ExecutionState,
    node_id: str,
    policy: LLMContextProfile | None,
    messages: Sequence[Message | JsonObject | str],
    namespace: str,
) -> RuntimeMemoryCloseDecision | None:
    """Собирает детерминированное решение о закрытии префикса окна без I/O."""
    if policy is None:
        return None
    if policy.mode == "off" or policy.compaction == "off":
        return None
    if namespace.strip() == "":
        raise ValueError("memory namespace is required")

    key = memory_cursor_key(node_id)
    cursor_map = dict(state.llm_context_memory_cursor)
    cursor = cursor_map.get(key, 0)
    openai_messages = messages_to_openai(messages)
    rendered: list[str] = []
    next_cursor = cursor
    for index, message in enumerate(openai_messages):
        if index < cursor:
            continue
        role = str(message.get("role") or "user")
        text = _content_to_text(message.get("content")).strip()
        if text == "":
            continue
        rendered.append(f"{role}: {text}")
        next_cursor = index + 1
    if next_cursor == cursor or len(rendered) == 0:
        return None
    content = "\n\n".join(rendered)
    digest = hashlib.sha256(
        f"{state.session_id}:{node_id}:{cursor}:{next_cursor}:{content}".encode()
    ).hexdigest()
    return RuntimeMemoryCloseDecision(
        cursor_key=key,
        cursor=cursor,
        next_cursor=next_cursor,
        content=content,
        idempotency_key=f"llm-window:{digest}",
    )


class MemoryCapturePlacement(StrictBaseModel):
    """Единый адрес записи заметки и факта опыта."""

    namespace: str = Field(..., min_length=1)
    stamp: dict[str, str] = Field(..., min_length=1)


async def write_runtime_memory_close(
    *,
    networkle_client: NetworkleClient,
    placement: MemoryCapturePlacement,
    decision: RuntimeMemoryCloseDecision,
    session_id: str,
    node_id: str,
) -> RuntimeMemoryWriteResult:
    """Retain закрытого префикса в названное пространство. Сбой — исключение, не пустой результат."""
    response = await networkle_client.memory_retain(
        {
            "namespace": placement.namespace,
            "content": decision.content,
            "idempotency_key": decision.idempotency_key,
            "title": f"LLM window {session_id}",
            "metadata": {
                # scope-штамп первым: явные технические ключи записи ниже
                # перекрывают совпадения — session_id записи всегда честный
                **placement.stamp,
                "session_id": session_id,
                "node_id": node_id,
                "source": "llm_context_window",
            },
        }
    )
    note_id = response.get("note_id")
    if not isinstance(note_id, str) or note_id == "":
        raise RuntimeError("networkle.memory_retain returned no note_id")
    return RuntimeMemoryWriteResult(
        note_id=note_id,
        cursor_key=decision.cursor_key,
        next_cursor=decision.next_cursor,
        written=True,
    )


def apply_runtime_memory_write_result(
    state: ExecutionState,
    result: RuntimeMemoryWriteResult,
) -> None:
    """Продвигает cursor закрытого префикса в проекции state."""
    cursor_map = dict(state.llm_context_memory_cursor)
    cursor_map[result.cursor_key] = max(
        cursor_map.get(result.cursor_key, 0),
        result.next_cursor,
    )
    state.llm_context_memory_cursor = cursor_map




class RuntimeExperienceDecision(StrictBaseModel):
    """Решение о записи experience-факта хода: содержимое, затронутые сущности, ключ."""

    content: str
    touched_entity_ids: list[str] = Field(default_factory=list)
    tool_names: list[str] = Field(default_factory=list)
    experience_key: str


def _collect_entity_ids_from_json(value: JsonValue, found: set[str], *, limit: int = 50) -> None:
    """Рекурсивно собирает значения ключей entity_id/entity_ids из JSON журнала."""
    if len(found) >= limit:
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if len(found) >= limit:
                return
            if key == "entity_id" and isinstance(item, str) and item.strip() != "":
                found.add(item)
                continue
            if key == "entity_ids" and isinstance(item, list):
                for element in item:
                    if isinstance(element, str) and element.strip() != "":
                        found.add(element)
                continue
            _collect_entity_ids_from_json(item, found, limit=limit)
        return
    if isinstance(value, list):
        for item in value:
            _collect_entity_ids_from_json(item, found, limit=limit)


def build_state_experience_decision(
    *,
    state: ExecutionState,
    node_id: str,
    messages: Sequence[JsonObject],
) -> RuntimeExperienceDecision | None:
    """Experience-факт хода из журнала исполнения: tool calls и затронутые сущности.

    Журнал — источник истины: имена инструментов и entity id берутся из metadata
    сообщений хода, LLM-извлечение для структурного факта не нужно. Пустой ход
    (ни инструментов, ни ответа) решения не даёт.
    """
    tool_names: list[str] = []
    touched: set[str] = set()
    answer_excerpt = ""
    for message in messages:
        role = message.get("role")
        metadata = message.get("metadata")
        raw_calls = None
        if (
            role == "assistant"
            and isinstance(metadata, dict)
            and isinstance(metadata.get("tool_calls"), list)
        ):
            raw_calls = metadata.get("tool_calls")
        elif role == "assistant" and isinstance(message.get("tool_calls"), list):
            raw_calls = message.get("tool_calls")
        if role == "assistant" and isinstance(raw_calls, list):
            for raw_call in raw_calls:
                if not isinstance(raw_call, dict):
                    continue
                name = raw_call.get("name")
                arguments = raw_call.get("arguments")
                function = raw_call.get("function")
                if isinstance(function, dict):
                    name = function.get("name") if name is None else name
                    if arguments is None:
                        raw_arguments = function.get("arguments")
                        if isinstance(raw_arguments, str) and raw_arguments.strip() != "":
                            try:
                                arguments = parse_json_value(raw_arguments, "tool arguments")
                            except ValueError:
                                arguments = None
                if isinstance(name, str) and name.strip() != "":
                    if name not in tool_names:
                        tool_names.append(name)
                if isinstance(arguments, dict):
                    _collect_entity_ids_from_json(arguments, touched)
        if role == "assistant" and answer_excerpt == "":
            text = _content_to_text(message.get("content"))
            if text.strip() != "":
                answer_excerpt = text.strip()[:400]
        if role == "tool":
            content = message.get("content")
            if isinstance(content, str) and content.strip().startswith("{"):
                try:
                    parsed = parse_json_value(content, "tool result")
                except ValueError:
                    parsed = None
                if parsed is not None:
                    _collect_entity_ids_from_json(parsed, touched)

    if len(tool_names) == 0 and answer_excerpt == "":
        return None

    actions = ", ".join(tool_names) if tool_names else "без вызовов инструментов"
    content_parts = [
        f"Ход ноды {node_id} завершён успешно.",
        f"Действия: {actions}.",
    ]
    if answer_excerpt != "":
        content_parts.append(f"Ответ агента: {answer_excerpt}")
    content = "\n".join(content_parts)

    digest = hashlib.sha256(
        f"{state.session_id}:{node_id}:experience:{content}".encode()
    ).hexdigest()
    return RuntimeExperienceDecision(
        content=content,
        touched_entity_ids=sorted(touched),
        tool_names=tool_names,
        experience_key=f"llm-experience:{digest}",
    )


async def write_runtime_experience_fact(
    *,
    networkle_client: NetworkleClient,
    placement: MemoryCapturePlacement,
    decision: RuntimeExperienceDecision,
    session_id: str,
    node_id: str,
) -> str:
    """Experience-факт в названное пространство каноническим create_entity + рёбра к затронутым.

    Тот же путь записи, что у любой сущности NetWorkle; второго контура нет.
    Сбой — исключение, не тихий пропуск.
    """
    entity = await networkle_client.create_entity(
        entity_type="fact",
        name=decision.content.split("\n", 1)[0][:200],
        namespace=placement.namespace,
        description=decision.content,
        attributes={
            "kind": "experience",
            "source": "llm_turn_journal",
            **placement.stamp,
            "session_id": session_id,
            "node_id": node_id,
            "experience_key": decision.experience_key,
            "touched_entity_ids": decision.touched_entity_ids,
        },
    )
    entity_payload = entity.get("entity")
    if not isinstance(entity_payload, dict):
        raise RuntimeError("networkle.create_entity for experience returned no entity payload")
    entity_id = entity_payload.get("entity_id")
    if not isinstance(entity_id, str) or entity_id == "":
        raise RuntimeError("networkle.create_entity for experience returned no entity_id")
    for target_id in decision.touched_entity_ids:
        if target_id == entity_id:
            continue
        _ = await networkle_client.create_relationship(
            source_entity_id=entity_id,
            target_entity_id=target_id,
            relationship_type="related_to",
            namespace=placement.namespace,
            weight=1.0,
            confidence=1.0,
        )
    return entity_id


def flow_id_from_session_id(session_id: str) -> str | None:
    """flow_id из канонического session_id формата flow_id:context_id; None если формат иной."""
    if ":" not in session_id:
        return None
    prefix = session_id.split(":", 1)[0].strip()
    return prefix or None


def build_memory_capture_placement(
    *,
    config: AgentMemoryResourceConfig,
    session_id: str,
    initiator_user_id: str | None,
    personal_namespace_available: bool,
) -> MemoryCapturePlacement | None:
    """Для личной памяти без адресата запись пропускается."""
    namespace = config.namespace.strip()
    if not namespace:
        raise ValueError("memory bank namespace is required")
    flow_id = flow_id_from_session_id(session_id)
    scope = ScopeDimension(config.capture_scope)
    if scope == ScopeDimension.USER:
        if not personal_namespace_available or initiator_user_id is None or not initiator_user_id.strip():
            return None
        namespace = personal_namespace_name(initiator_user_id)
        artifact = build_artifact_scope(scope, subject_user_id=initiator_user_id, flow_id=flow_id)
    elif scope == ScopeDimension.SESSION:
        artifact = build_artifact_scope(scope, session_id=session_id, flow_id=flow_id)
    else:
        artifact = build_artifact_scope(scope, flow_id=flow_id)
    return MemoryCapturePlacement(namespace=namespace, stamp=scope_stamp_attributes(artifact))


__all__ = [
    "NetworkleContextMemorySource",
    "MemoryCapturePlacement",
    "build_memory_capture_placement",
    "flow_id_from_session_id",
    "MemoryRecallHook",
    "RuntimeMemoryCloseDecision",
    "RuntimeMemoryWriteResult",
    "apply_runtime_memory_write_result",
    "build_state_messages_memory_close_decision",
    "memory_cursor_key",
    "resolve_memory_context_source_for_runtime",
    "write_runtime_memory_close",
    "RuntimeExperienceDecision",
    "build_state_experience_decision",
    "write_runtime_experience_fact",
]
