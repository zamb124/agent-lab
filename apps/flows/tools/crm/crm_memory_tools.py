"""CRM memory tools — thin wrappers over CrmClient retain/recall, тот же op_*, что REST и capability."""

from __future__ import annotations

from apps.flows.src.state import ExecutionState
from apps.flows.src.tools.sandbox_tool import SandboxTool
from core.clients.crm_client import CrmClient
from core.clients.crm_models import (
    CrmMemoryReflectArgs,
    MemoryQueryBudget,
    MemoryReadScope,
)
from core.types import JsonObject

_TAGS = ["crm"]


@SandboxTool.declare(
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
