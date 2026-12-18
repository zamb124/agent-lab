"""CRM memory tools — thin wrappers over CrmClient retain/recall, тот же op_*, что REST и capability."""

from __future__ import annotations

from apps.flows.src.state import ExecutionState
from apps.flows.src.tools.decorator import tool
from core.clients.crm_client import CrmClient
from core.clients.crm_models import (
    CrmMemoryImportArgs,
    CrmMemoryRecallArgs,
    CrmMemoryReflectArgs,
    CrmMemoryRetainArgs,
    MemoryFactSelection,
    MemoryQueryBudget,
    MemoryReadScope,
)
from core.types import JsonObject

_TAGS = ["crm"]


@tool(
    name="crm_memory_import",
    description=(
        "Link verified file passages to a writable private memory bank. Use the ref from read_file or "
        "documents_find with the file checksum and a single page. Select exact Markdown character offsets "
        "[start, end) and a short topic safe for bank members. Omit preview_digest for a read-only preview. "
        "Show the destination, subjects and excerpts to the user. Only after explicit approval repeat the "
        "same request with preview_digest. A correction replaces one evidence note, never all sources."
    ),
    tags=_TAGS,
    parameters_model=CrmMemoryImportArgs,
)
async def crm_memory_import(
    namespace: str,
    selections: list[MemoryFactSelection],
    preview_digest: str | None = None,
    *,
    crm_client: CrmClient,
) -> JsonObject:
    return await crm_client.import_memory(CrmMemoryImportArgs(
        namespace=namespace, selections=selections, preview_digest=preview_digest,
    ))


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
    budget: MemoryQueryBudget = "standard",
    read_scope: MemoryReadScope = "company",
    max_tokens: int = 2048,
    include_source: bool = False,
    *,
    state: ExecutionState,
    crm_client: CrmClient,
) -> JsonObject:
    # Измерения исполнения не выражаются в вызове вовсе: propagation envelope несёт
    # initiator/session под HMAC end-to-end, CRM derive'ит scope-контекст сам (scopes.mdc).
    # LLM не может подменить скоупы — их просто нет в контракте.
    _ = state
    args = CrmMemoryRecallArgs(
        namespace=namespace,
        query=query,
        budget=budget,
        read_scope=read_scope,
        max_tokens=max_tokens,
        include_source=include_source,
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
    budget: MemoryQueryBudget = "standard",
    read_scope: MemoryReadScope = "company",
    max_tokens: int = 4096,
    *,
    state: ExecutionState,
    crm_client: CrmClient,
) -> JsonObject:
    # Та же zero-trust граница что recall: reflect исполнения видит ровно то же
    # evidence через propagation envelope — глаза агента согласованы (scopes.mdc).
    _ = state
    args = CrmMemoryReflectArgs(
        namespace=namespace,
        query=query,
        budget=budget,
        read_scope=read_scope,
        max_tokens=max_tokens,
    )
    return await crm_client.reflect_namespace(args)
