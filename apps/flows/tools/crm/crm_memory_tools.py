"""CRM memory tools — thin wrappers over CrmClient retain/recall, тот же op_*, что REST и capability."""

from __future__ import annotations

from apps.flows.src.state import ExecutionState
from apps.flows.src.tools.decorator import tool
from core.clients.crm_client import CrmClient
from core.clients.crm_models import CrmMemoryRecallArgs, CrmMemoryReflectArgs, CrmMemoryRetainArgs
from core.types import JsonObject

_TAGS = ["crm"]


@tool(
    name="crm_memory_retain",
    description=(
        "Writes text into the named NetWorkle memory space and queues its analysis "
        "(POST /crm/api/v1/memory/retain). namespace (Namespace.name of an agent_memory space) "
        "is required; repeats with the same idempotency_key never duplicate the note."
    ),
    tags=_TAGS,
    parameters_model=CrmMemoryRetainArgs,
)
async def crm_memory_retain(
    namespace: str,
    content: str,
    idempotency_key: str,
    title: str | None = None,
    metadata: JsonObject | None = None,
    *,
    state: ExecutionState,
    crm_client: CrmClient,
) -> JsonObject:
    _ = state
    args = CrmMemoryRetainArgs(
        namespace=namespace,
        content=content,
        idempotency_key=idempotency_key,
        title=title,
        metadata=metadata,
    )
    return await crm_client.retain_memory(args)


@tool(
    name="crm_memory_recall",
    description=(
        "Recalls agent memory from the named NetWorkle memory space and readable company spaces: "
        "full-text, semantic, graph expansion (1-2 hops) and occurred-time window arms, reranked and "
        "token-trimmed (POST /crm/api/v1/memory/recall). namespace is required."
    ),
    tags=_TAGS,
    parameters_model=CrmMemoryRecallArgs,
)
async def crm_memory_recall(
    namespace: str,
    query: str,
    budget: str = "standard",
    max_tokens: int = 2048,
    include_source: bool = False,
    *,
    state: ExecutionState,
    crm_client: CrmClient,
) -> JsonObject:
    # Честный контекст исполнения сервер-side: LLM не может подменить subject/session —
    # измерения берутся из ExecutionState, а не из аргументов tool (scopes.mdc)
    args = CrmMemoryRecallArgs(
        namespace=namespace,
        query=query,
        budget=budget,
        max_tokens=max_tokens,
        include_source=include_source,
        subject_user_id=state.initiator_user_id,
        session_id=state.session_id,
    )
    return await crm_client.recall_memory(args)


@tool(
    name="crm_memory_reflect",
    description=(
        "Reasons over the named NetWorkle memory space to answer a question with citations: "
        "recalls evidence across facts, observations and mental models, then synthesizes a grounded "
        "answer where every claim cites a live entity (POST /crm/api/v1/namespaces/reflect). "
        "Use when plain recall is not enough — contradictions, timelines, 'why' questions, or when "
        "the user expects a sourced answer. namespace is required. "
        "When insufficient_evidence is true, say so honestly instead of guessing."
    ),
    tags=_TAGS,
    parameters_model=CrmMemoryReflectArgs,
)
async def crm_memory_reflect(
    namespace: str,
    query: str,
    budget: str = "standard",
    max_tokens: int = 2048,
    *,
    state: ExecutionState,
    crm_client: CrmClient,
) -> JsonObject:
    # Тот же честный контекст что recall: reflect исполнения видит ровно то же
    # evidence — глаза агента согласованы между recall и reflect (scopes.mdc)
    args = CrmMemoryReflectArgs(
        namespace=namespace,
        query=query,
        budget=budget,
        max_tokens=max_tokens,
        subject_user_id=state.initiator_user_id,
        session_id=state.session_id,
    )
    return await crm_client.reflect_namespace(args)
