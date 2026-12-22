"""Общий E2E harness для контекстного слоя LLM."""
from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

from apps.flows.di import FlowsDi
from apps.flows.src.models import Edge, FlowConfig, ResourceDefinition, ResourceType
from apps.flows.src.models.resource import AgentMemoryResourceConfig
from apps.flows.src.resources.rag_resource import RAGResource
from apps.flows.src.runtime.a2a_messages import build_assistant_message, build_user_message
from apps.flows.src.runtime.agent_memory_resource import resolve_agent_memory_settings_for_runtime
from apps.flows.src.state import ExecutionState
from core.clients.rag_client import RagClient
from core.clients.service_client import ServiceClient
from core.context import get_context
from core.rag.models import VectorDocument
from tests.fixtures.auth import service_client_asgi_auth_context
from tests.flows.durable_runtime_harness import run_flow
from tests.flows.fixtures.state import workflow_state

CaptureReader = Callable[[], Awaitable[list[dict[str, Any]]]]
MockQueue = Callable[[list[Any]], Any]


def context_config(
    *,
    profile: str | None = None,
    mode: str | None = None,
    retrieval_mode: str | None = None,
    compaction: str | None = None,
    max_input_tokens: int = 4_096,
    active_window_tokens: int = 20,
    rag_tokens: int = 1_200,
    tool_result_tokens: int = 64,
    cache: str | None = "provider_hints",
) -> dict[str, Any]:
    """Собирает llm_context patch.

    Если задан ``profile``, mode/retrieval/compaction не подставляются
    по умолчанию — иначе они перетирают named profile при deep-merge.
    """
    config: dict[str, Any] = {
        "budget": {
            "max_input_tokens": max_input_tokens,
            "output_reserve_tokens": 64,
            "reasoning_reserve_tokens": 0,
            "safety_buffer_tokens": 64,
            "active_window_tokens": active_window_tokens,
            "memory_tokens": 512,
            "rag_tokens": rag_tokens,
            "tool_result_tokens": tool_result_tokens,
        },
    }
    if profile is not None:
        config["profile"] = profile
    else:
        config["mode"] = mode if mode is not None else "smart"
        config["retrieval"] = {
            "mode": retrieval_mode if retrieval_mode is not None else "hybrid",
            "top_k": 4,
            "rerank": False,
        }
        config["compaction"] = compaction if compaction is not None else "auto"
    if mode is not None and profile is not None:
        config["mode"] = mode
    if retrieval_mode is not None:
        config["retrieval"] = {"mode": retrieval_mode, "top_k": 4, "rerank": False}
    if compaction is not None:
        config["compaction"] = compaction
    if cache is not None:
        config["cache"] = cache
    return config


def rag_config(*, namespace: str, collection_id: str, top_k: int = 4) -> dict[str, Any]:
    return {
        "namespace": namespace,
        "company_id": "system",
        "default_top_k": top_k,
        "filters": {"collection_id": collection_id},
        "search_options": {
            "channels": {"semantic": True, "lexical": True},
            "rerank": False,
        },
    }


def agent_node(
    *,
    prompt: str,
    resources: dict[str, Any] | None = None,
    llm_context: dict[str, Any] | None = None,
    tools: list[dict[str, Any]] | None = None,
    agent_skills: list[str] | None = None,
) -> dict[str, Any]:
    node: dict[str, Any] = {
        "node_type": "llm_node",
        "name": "Context Layer E2E Agent",
        "prompt": prompt,
        "llm": {"provider": "mock", "model": "mock-gpt-4", "temperature": 0.0},
        "tools": tools or [],
    }
    if resources is not None:
        node["resources"] = resources
    if llm_context is not None:
        node["llm_context"] = llm_context
        node["llm_context_resource_key"] = "ctx"
    if agent_skills is not None:
        node["agent_skills"] = agent_skills
    return node


def single_node_flow(
    *,
    flow_id: str,
    prompt: str,
    llm_context: dict[str, Any] | None = None,
    rag_namespace: str | None = None,
    collection_id: str | None = None,
    tools: list[dict[str, Any]] | None = None,
    agent_skills: list[str] | None = None,
) -> FlowConfig:
    resources: dict[str, Any] = {}
    if llm_context is not None:
        resources["ctx"] = {"resource_type": "llm_context", "config": llm_context}
    if rag_namespace is not None and collection_id is not None:
        resources["kb"] = {
            "resource_type": "rag",
            "config": rag_config(namespace=rag_namespace, collection_id=collection_id),
        }
    return FlowConfig(
        flow_id=flow_id,
        name="LLM context E2E",
        entry="agent",
        nodes={
            "agent": agent_node(
                prompt=prompt,
                llm_context=llm_context,
                tools=tools,
                agent_skills=agent_skills,
            )
        },
        edges=[Edge(from_node="agent", to_node=None)],
        resources=resources,
    )


async def index_rag_document(
    *,
    di: FlowsDi,
    namespace: str,
    collection_id: str,
    marker: str,
) -> None:
    rag = RAGResource(
        namespace,
        di.namespace_service,
        billing_service=di.billing_service,
        company_id="system",
        search_options={"channels": {"semantic": True, "lexical": True}, "rerank": False},
        rag_client=RagClient(ServiceClient()),
    )
    await rag.add_document(
        f"doc-{marker}",
        f"{marker} context-layer-rag-answer searchable knowledge about billing limits.",
        metadata={"collection_id": collection_id, "marker": marker},
        name=f"{marker}.md",
    )


def stale_messages(*, context_id: str, task_id: str, marker: str = "OLD_CONTEXT") -> list[Any]:
    return [
        build_user_message(
            f"{marker} " + ("obsolete " * 80),
            "agent",
            context_id=context_id,
            task_id=task_id,
            message_id=f"input:{task_id}",
        ),
        build_assistant_message(
            f"{marker}_ASSISTANT " + ("obsolete " * 80),
            "agent",
            context_id=context_id,
            task_id=task_id,
        ),
    ]


async def run_context_flow(
    *,
    di: FlowsDi,
    flow_id: str,
    query: str,
    response: str,
    capture: CaptureReader,
    mock_llm_with_queue: MockQueue,
    auth_headers_system: dict[str, str],
    context_id: str,
    initial_messages: list[Any] | None = None,
    branch_id: str = "default",
    queued_responses: list[Any] | None = None,
) -> tuple[dict[str, Any], ExecutionState]:
    task_id = f"task-{context_id}"
    before_count = len(await capture())
    mock_llm_with_queue(queued_responses or [{"type": "text", "content": response}])
    with service_client_asgi_auth_context(auth_headers_system):
        ctx = get_context()
        if ctx is None or ctx.user is None or ctx.active_company is None:
            raise ValueError("run_context_flow requires authenticated user and active_company")
        # RAG Check uses ExecutionState.user_id as OpenFGA subject. Actor must already
        # have company tuples from auth_token_system — do not invent a synthetic user.
        state = workflow_state(
            flow_id=flow_id,
            task_id=task_id,
            context_id=context_id,
            user_id=ctx.user.user_id,
            branch_id=branch_id,
            content=query,
            messages=initial_messages or [],
        )
        flow = await di.flow_factory.get_flow(flow_id, branch_id=branch_id, tool_registry=di.tool_registry)
        result = await run_flow(di=di, flow=flow, state=state)
    assert result["response"] == response
    calls = await capture()
    # Background memory and analysis prompts quote the conversation. Only
    # the agent receives the original query as its own user message.
    for call in reversed(calls[before_count:]):
        if any(message["role"] == "user" and message["text"] == query for message in call["messages"]):
            return call, result
    raise AssertionError(f"No agent call for {flow_id}/{branch_id} in {context_id}")


async def _documents_matching(
    namespace_id: str, filters: dict[str, str], *, limit: int
) -> list[VectorDocument]:
    rows = await VectorDocument.objects.filter(namespace_id=namespace_id).limit(1000).all()
    matched = [
        row
        for row in rows
        if all(row.metadata.get(key) == value for key, value in filters.items())
    ]
    return matched[:limit]


def call_text(call: dict[str, Any]) -> str:
    return "\n".join(str(message.get("text") or "") for message in call["messages"])


async def wait_for_compacted_memory(
    *,
    di: FlowsDi,
    flow_id: str,
    session_id: str,
    auth_headers_system: dict[str, str],
    timeout_seconds: float = 10.0,
) -> None:
    """Ждёт, пока retain закрытого префикса окна станет виден в recall capture-банка.

    Memory write — durable activity внутри хода, но видимость в recall зависит от
    индексации субстрата NetWorkle: следующий ход обязан читать уже compacted память,
    а не сырой префикс окна. Flow без capture-enabled agent_memory банка память не
    пишет — громкая ошибка, а не молчаливый pass: либо тест обязан прикрепить ресурс,
    либо ожидание бессмысленно.
    """
    config = await FlowConfig.current_for_flow(flow_id)
    if config is None:
        raise AssertionError(f"flow '{flow_id}' not found while waiting for compacted memory")
    banks = await resolve_agent_memory_settings_for_runtime(
        flow_resources=config.resources or {},
        skill_resources=None,
        node_resources_raw={},
    )
    capture = next((bank for bank in (banks or []) if isinstance(bank, AgentMemoryResourceConfig) and bank.capture_enabled), None)
    if capture is None:
        raise AssertionError(
            f"flow '{flow_id}' has no capture-enabled agent_memory bank: "
            "memory writes do not happen — attach the resource or drop the wait"
        )
    client = di.node_constructor.networkle_client
    deadline = time.monotonic() + timeout_seconds
    with service_client_asgi_auth_context(auth_headers_system):
        while time.monotonic() < deadline:
            response = await client.memory_recall({
                "namespace": capture.namespace,
                "query": session_id,
                "budget": "wide",
                "max_tokens": 2048,
                "include_source": True,
            })
            items = response.get("items")
            if isinstance(items, list) and len(items) > 0:
                return
            await asyncio.sleep(0.1)
    raise AssertionError(
        f"timed out waiting for compacted memory in namespace '{capture.namespace}' "
        f"for session '{session_id}'"
    )


async def cleanup_flow_context(
    *,
    di: FlowsDi,
    flow_id: str,
    namespaces: list[str],
    auth_headers_system: dict[str, str],
    resource_ids: list[str] | None = None,
) -> None:
    with service_client_asgi_auth_context(auth_headers_system):
        await FlowConfig.delete_by_flow_id(flow_id)
        for resource_id in resource_ids or []:
            await ResourceDefinition.delete_by_id(ResourceDefinition.resource_row_id_for_active_company(resource_id))
        for namespace in namespaces:
            _ = await VectorDocument.delete_by_namespace(namespace)
            _ = await di.namespace_service.delete(namespace)


async def store_context_resource(
    *, di: FlowsDi, resource_id: str, config: dict[str, Any]
) -> None:
    await ResourceDefinition.set(
        ResourceDefinition(
            resource_id=resource_id,
            resource_type=ResourceType.LLM_CONTEXT,
            name="Shared context profile",
            config=config,
        )
    )
