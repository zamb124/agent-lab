"""NetWorkle memory tools — thin wrappers over NetworkleClient retain/recall, тот же op_*, что REST и capability."""

from __future__ import annotations

from apps.flows.src.state import ExecutionState
from apps.flows.src.tools.sandbox_tool import SandboxTool
from core.clients.networkle_client import NetworkleClient
from core.clients.networkle_models import (
    MemoryQueryBudget,
    MemoryReadScope,
    NetworkleMemoryReflectArgs,
)
from core.types import JsonObject

_TAGS = ["networkle"]


@SandboxTool.declare(
    name="networkle_memory_reflect",
    description=(
        "Reasons over the named NetWorkle memory space to answer a question with citations: "
        "recalls evidence across facts, observations and mental models, then synthesizes a grounded "
        "answer where every claim cites a live entity (POST /networkle/api/v1/namespaces/reflect). "
        "Use when plain recall is not enough — contradictions, timelines, 'why' questions, or when "
        "the user expects a sourced answer. namespace is required. "
        "When insufficient_evidence is true, say so honestly instead of guessing."
    ),
    tags=_TAGS,
    parameters_model=NetworkleMemoryReflectArgs,
)
async def networkle_memory_reflect(
    namespace: str,
    query: str,
    budget: MemoryQueryBudget = "standard",
    read_scope: MemoryReadScope = "company",
    max_tokens: int = 4096,
    *,
    state: ExecutionState,
    networkle_client: NetworkleClient,
) -> JsonObject:
    # Та же zero-trust граница что recall: reflect исполнения видит ровно то же
    # evidence через propagation envelope — глаза агента согласованы (scopes.mdc).
    _ = state
    args = NetworkleMemoryReflectArgs(
        namespace=namespace,
        query=query,
        budget=budget,
        read_scope=read_scope,
        max_tokens=max_tokens,
    )
    return await networkle_client.reflect_namespace(args)
