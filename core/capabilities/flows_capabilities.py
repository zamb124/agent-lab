"""Операции с агентами через API владельца Flows."""

from dataclasses import dataclass
from uuid import uuid4

from pydantic import BaseModel, Field

from core.capabilities.domain import AccessTarget, CapabilityDomain
from core.clients.a2a_client import A2AClient, A2AClientError, A2ATaskFailed
from core.clients.flows_models import (
    TRIAL_MAX_TOKENS,
    TRIAL_TIMEOUT_SECONDS,
    AssistantRevision,
    AssistantRevisionRequest,
    AssistantRevisionResult,
    AssistantRole,
    AssistantTask,
    AssistantTrial,
    AssistantTrialPreview,
)
from core.clients.service_client import ServiceClient
from core.config import get_settings
from core.models.base import StrictBaseModel
from core.types import JsonObject, model_json_object


@dataclass(frozen=True, slots=True)
class FlowClients:
    api: ServiceClient
    a2a: A2AClient


class FlowWindow(StrictBaseModel):
    limit: int = Field(default=25, ge=1, le=100, description="Maximum visible agents per page.")
    offset: int = Field(default=0, ge=0, description="Use next_offset from the previous result.")


class AgentReference(BaseModel):
    flow_id: str
    version: str


class AgentSummary(AgentReference):
    name: str
    description: str | None


class AgentPage(StrictBaseModel):
    items: list[AgentSummary]
    next_offset: int | None


class FlowSelection(StrictBaseModel):
    flow_id: str = Field(
        min_length=1, max_length=256, pattern=r"^[a-zA-Z0-9_-]+$",
        description="ID of a visible agent returned by flows_list.",
    )
    node_id: str | None = Field(
        None, min_length=1, max_length=256, description="Omit to see all node IDs and types."
    )
    version: str | None = Field(
        None, min_length=1, description="Fail if the current version no longer matches."
    )


class NodeSummary(StrictBaseModel):
    node_id: str
    node_type: str


class FlowStructure(StrictBaseModel):
    flow_id: str
    version: str
    entry: str | None
    nodes: list[NodeSummary]


class _Node(BaseModel):
    node_type: str


class _VisibleGraph(AgentReference):
    entry: str | None
    nodes: dict[str, _Node] | None


async def _inspect(client: FlowClients, selection: FlowSelection) -> JsonObject:
    graph = _VisibleGraph.model_validate(
        await client.api.get("flows", f"/flows/api/v1/flows/{selection.flow_id}")
    )
    if graph.flow_id != selection.flow_id or (
        selection.version is not None and graph.version != selection.version
    ):
        raise ValueError("Agent version changed")
    nodes = graph.nodes or {}
    if selection.node_id is not None and selection.node_id not in nodes:
        raise ValueError("Unknown node")
    return model_json_object(
        FlowStructure(
            flow_id=graph.flow_id,
            version=graph.version,
            entry=graph.entry,
            nodes=[
                NodeSummary(node_id=name, node_type=node.node_type)
                for name, node in nodes.items()
                if selection.node_id is None or name == selection.node_id
            ],
        )
    )


class _VisibleFlows(BaseModel):
    items: list[AgentSummary]


async def _list(client: FlowClients, window: FlowWindow) -> JsonObject:
    result = await client.api.get(
        "flows",
        "/flows/api/v1/flows",
        params={"limit": str(window.limit + 1), "offset": str(window.offset)},
    )
    items = _VisibleFlows.model_validate(result).items
    # The REST total includes inaccessible graphs. Only count rows checked by the owner.
    return model_json_object(
        AgentPage(
            items=items[: window.limit],
            next_offset=window.offset + window.limit if len(items) > window.limit else None,
        )
    )


async def _assistant_preview(_client: FlowClients, role: AssistantRole) -> JsonObject:
    return {"subject": role.name, "body_field": "instructions"}


async def _create_assistant(
    client: FlowClients, role: AssistantRole, action_id: str | None = None
) -> JsonObject:
    payload = model_json_object(role)
    if action_id is not None:
        payload["request_id"] = action_id
    result = await client.api.post("flows", "/flows/api/v1/flows/assistants", json=payload)
    return model_json_object(AgentReference.model_validate(result))


async def _revise(
    client: FlowClients, change: AssistantRevision, *, preview: bool
) -> AssistantRevisionResult:
    request = AssistantRevisionRequest.model_validate({**model_json_object(change), "preview": preview})
    result = await client.api.patch("flows", "/flows/api/v1/flows/assistants", json=model_json_object(request))
    return AssistantRevisionResult.model_validate(result)


async def _revision_preview(client: FlowClients, change: AssistantRevision) -> JsonObject:
    result = await _revise(client, change, preview=True)
    return {
        "subject": result.name, "body_field": "instructions", "flow_id": change.flow_id,
        "version": result.version, "previous": result.previous_instructions,
    }


async def _revise_assistant(
    client: FlowClients, change: AssistantRevision, _action_id: str | None = None
) -> JsonObject:
    result = await _revise(client, change, preview=False)
    return {"flow_id": change.flow_id, "version": result.version}


_TRIAL_PATH = "/flows/api/v1/flows/assistants/trial"


async def _trial_preview(client: FlowClients, trial: AssistantTrial) -> JsonObject:
    preview = AssistantTrialPreview.model_validate(
        await client.api.post("flows", _TRIAL_PATH, json=model_json_object(trial))
    )
    return {
        "subject": preview.name, "body_field": "message",
        "flow_id": trial.flow_id, "version": trial.version,
        "instructions": preview.instructions, "max_tokens": TRIAL_MAX_TOKENS,
        "timeout_seconds": TRIAL_TIMEOUT_SECONDS,
    }


async def _run_assistant(
    client: FlowClients, trial: AssistantTrial, action_id: str | None = None
) -> JsonObject:
    payload = model_json_object(trial)
    payload["request_id"] = action_id if action_id is not None else str(uuid4())
    task = AssistantTask.model_validate(await client.api.post("flows", _TRIAL_PATH, json=payload))
    if task.flow_id != trial.flow_id or task.version != trial.version:
        raise ValueError("Assistant trial does not match the requested version")
    return model_json_object(task)


async def _trial_status(client: FlowClients, receipt: JsonObject) -> JsonObject:
    reference = AssistantTask.model_validate(receipt)
    base = get_settings().server.get_service_url("flows")
    snapshot = model_json_object(reference)
    try:
        task = await client.a2a.get_task(
            f"{base}/flows/api/v1/{reference.flow_id}", reference.task_id,
        )
    except A2ATaskFailed as exc:
        raw = exc.task
        snapshot["state"] = "failed"
    except A2AClientError as exc:
        raise PermissionError("Task unavailable") from exc
    else:
        raw = task.task
        snapshot["state"] = task.status
        if task.status == "completed":
            snapshot["response"] = task.response
    if raw.get("id") != reference.task_id or raw.get("contextId") != reference.context_id:
        raise PermissionError("Task outside the approved context")
    return snapshot


FLOWS = CapabilityDomain[FlowClients](
    "flows", tags=["flows"], target=AccessTarget("flow_id"), tool_only=True
)
FLOWS.declare(
    "list",
    "Flows · агенты",
    "Список доступных агентов Flows. Returns their names, IDs, descriptions and versions. Follow next_offset until null. Excludes code, prompts and variables.",
    FlowWindow,
    _list,
    response=AgentPage,
    effects=("read",),
    connected=True,
    public_schema=True,
)

FLOWS.declare(
    "inspect",
    "Flows · структура агента",
    "Inspect a visible agent by flow_id. Returns its version, entry and node identifiers and types. No prompts, code, credentials or execution rights.",
    FlowSelection,
    _inspect,
    response=FlowStructure,
    effects=("read",),
    connected=True,
    public_schema=True,
)

FLOWS.declare(
    "create_assistant",
    "Flows · создать ассистента",
    "Create a company assistant from a name and role instructions. The first 240 characters become its description. Uses the platform template with independent memory. Does not run the assistant or grant extra tools. Returns flow_id and version.",
    AssistantRole,
    _create_assistant,
    response=AgentReference,
    review_payload=AssistantRole,
    describe=_assistant_preview,
    commit=_create_assistant,
    effects=("create",),
    confirmation_floor="preview",
)

FLOWS.declare(
    "revise_assistant",
    "Flows · изменить инструкции ассистента",
    "Replace instructions on a template assistant. Pass flow_id and current version from flows.inspect. The first 240 characters become its description. Does not run the agent.",
    AssistantRevision,
    _revise_assistant,
    response=AgentReference,
    review_payload=AssistantRevision,
    describe=_revision_preview,
    commit=_revise_assistant,
    effects=("update",),
    confirmation_floor="preview",
)

FLOWS.declare(
    "run_assistant",
    "Flows · пробный запуск ассистента",
    "Test one published assistant role with a single message. Runs as the connected user, without tools or company memory. Returns the task ID, context ID and version.",
    AssistantTrial,
    _run_assistant,
    response=AssistantTask,
    review_payload=AssistantTrial,
    describe=_trial_preview,
    commit=_run_assistant,
    observe=_trial_status,
    effects=("create", "code_execute"),
    confirmation_floor="preview",
)
