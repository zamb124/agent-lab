"""Инструменты редактора FLOWS. Применение требует подтверждённого действия ActionEngine."""

from __future__ import annotations

import json
from typing import Literal, Self

from pydantic import Field, model_validator

from apps.flows.src.services.flow_editor_session import (
    editor_target,
    propose_agent_patch,
    propose_editor_patch,
    request_editor,
)
from apps.flows.src.services.flows_client import FlowsClient
from apps.flows.src.state import ExecutionState
from apps.flows.src.tools.sandbox_tool import SandboxTool
from core.capabilities import match_capability_language
from core.clients.sandbox_client import SandboxClient
from core.models import StrictBaseModel
from core.types import JsonObject, require_json_object


class FlowsListNodesArgs(StrictBaseModel):
    flow_id: str = Field(..., min_length=1, description="ID flow в сервисе flows.")
    branch_id: str | None = Field(
        None,
        description="ID ветки (branch). Для базового графа передай base или оставь пустым.",
    )


class FlowsReadContextArgs(FlowsListNodesArgs):
    node_id: str | None = Field(
        None,
        description=(
            "ID ноды: если передан, в ответе будет полное тело этой ноды. "
            "Полный graph не возвращается — для одной ноды предпочитай flows_get_node."
        ),
    )


class FlowsGetNodeArgs(FlowsListNodesArgs):
    sdk_namespace: str | None = Field(
        None, min_length=1, description="Первое чтение и любые ноды кроме code и map требуют null. Только для повторного чтения code или map укажи имя из sdk.namespaces.",
    )
    node_id: str = Field(..., min_length=1, description="ID ноды в выбранной ветке.")


class _FlowsPatchArgs(StrictBaseModel):
    flow_id: str | None = Field(None, description="ID flow (обязателен при mode=propose).")
    patch_json: str | None = None
    mode: Literal["propose", "apply"] = Field(
        "propose",
        description=(
            "propose — подготовить действие и ждать подтверждения; "
            "apply — применить по pending_action_id из prior propose. "
            "mode is not authorization: server validates pending_action_id."
        ),
    )
    pending_action_id: str | None = Field(
        None, min_length=1,
        description="ID действия из propose. Обязателен для mode=apply.",
    )
    idempotency_key: str | None = Field(
        None,
        description="Идемпотентный ключ выполнения. Если не передан, используется pending_action_id.",
    )

    @model_validator(mode="after")
    def _validate_mode(self) -> Self:
        if self.mode == "apply":
            if not self.pending_action_id:
                raise ValueError("pending_action_id is required when mode='apply'")
            return self
        if not self.flow_id:
            raise ValueError("flow_id is required when mode='propose'")
        if not self.patch_json:
            raise ValueError("patch_json is required when mode='propose'")
        return self


class FlowsPatchNodeArgs(_FlowsPatchArgs):
    node_id: str | None = Field(None, description="ID ноды (обязателен при mode=propose).")
    patch_json: str | None = Field(
        None,
        description="При mode=propose строка с сериализованным JSON изменений ноды. Передай pending_action_id=null и idempotency_key=null.",
    )
    branch_id: str | None = Field(
        None,
        description="ID ветки (branch). Для base можно не передавать.",
    )

    @model_validator(mode="after")
    def _require_node_for_proposal(self) -> Self:
        if self.mode == "propose" and not self.node_id:
            raise ValueError("node_id is required when mode='propose'")
        return self


class FlowsPatchFlowArgs(_FlowsPatchArgs):
    patch_json: str | None = Field(
        None,
        description=(
            "JSON-объект изменений flow при mode=propose. Разрешённые поля: name, description, tags, variables."
        ),
    )


@SandboxTool.declare(
    name="flows_get_node",
    description=(
        "Точечно возвращает одну ноду flow по flow_id + branch_id + node_id "
        "(конфигурация, включая prompt/code). Для code и map возвращает SDK языка ноды. "
        "Первый вызов всегда с sdk_namespace=null."
    ),
    tags=["flows"],
    parameters_model=FlowsGetNodeArgs,
    effects=["read"],
)
async def flows_get_node(
    flow_id: str,
    node_id: str,
    branch_id: str | None = None,
    sdk_namespace: str | None = None,
    *,
    state: ExecutionState,
    flows_client: FlowsClient,
    sandbox_client: SandboxClient,
) -> str:
    target = editor_target(state, flow_id, branch_id, node_id)
    if target is not None:
        payload = target
        node: JsonObject = {"node_type": state.variables.get("node_type"), "language": state.variables.get("node_language")}
    else:
        payload = await flows_client.get_node(flow_id, node_id, branch_id=branch_id)
        node = require_json_object(payload["node"], "flows_get_node.node")
    if node.get("node_type") in ("code", "map"):
        language = node.get("language", "python")
        known = match_capability_language(language) if isinstance(language, str) else None
        if known is None:
            raise ValueError("Unsupported SDK language")
        docs = await sandbox_client.get_documentation(known)
        sdk: JsonObject = {
            "language": known,
            "version": docs.version,
            "namespaces": [namespace.name for namespace in docs.namespaces],
        }
        if sdk_namespace is not None:
            methods: list[JsonObject] = [
                {"method": item.method, "signature": item.signature, "description": item.description}
                for item in docs.capabilities if item.namespace == sdk_namespace
            ]
            if not methods:
                raise ValueError(f"Unknown SDK namespace: {sdk_namespace}")
            sdk["namespace"] = sdk_namespace
            sdk["methods"] = [*methods]
        payload["sdk"] = sdk
    elif sdk_namespace is not None:
        raise ValueError("sdk_namespace requires a code or map node")
    if target is not None:
        request_editor(state, payload)
    return json.dumps(payload, ensure_ascii=False)


@SandboxTool.declare(
    name="flows_list_nodes",
    description=(
        "Индекс нод ветки flow: node_id, name, node_type, description, tools[]. "
        "Без prompt/code тел нод. Для полного тела одной ноды — flows_get_node."
    ),
    tags=["flows"],
    parameters_model=FlowsListNodesArgs,
    effects=["read"],
)
async def flows_list_nodes(
    flow_id: str,
    branch_id: str | None = None,
    *,
    state: ExecutionState,
    flows_client: FlowsClient,
) -> str:
    target = editor_target(state, flow_id, branch_id)
    if target is not None:
        request_editor(state, target)
    payload = await flows_client.list_nodes(flow_id, branch_id=branch_id)
    return json.dumps(payload, ensure_ascii=False)


@SandboxTool.declare(
    name="flows_read_context",
    description=(
        "Лёгкий обзор flow: метаданные + индекс нод выбранной ветки. "
        "Опционально — полное тело одной ноды (node_id). "
        "Не возвращает полный FlowConfig; для одной ноды предпочитай flows_get_node."
    ),
    tags=["flows"],
    parameters_model=FlowsReadContextArgs,
    effects=["read"],
)
async def flows_read_context(
    flow_id: str,
    branch_id: str | None = None,
    node_id: str | None = None,
    *,
    state: ExecutionState,
    flows_client: FlowsClient,
) -> str:
    target = editor_target(state, flow_id, branch_id, node_id)
    if target is not None:
        request_editor(state, target)
    payload = await flows_client.read_context(
        flow_id, branch_id=branch_id, node_id=node_id
    )
    return json.dumps(payload, ensure_ascii=False)


@SandboxTool.declare(
    name="flows_patch_node",
    description=(
        "Предлагает правку ноды после flows_get_node. В редакторе propose ждёт решения пользователя. "
        "applied_to_draft означает принятие в черновик без публикации. "
        "Вне редактора propose возвращает pending_action_id для apply после подтверждения."
    ),
    tags=["flows"],
    parameters_model=FlowsPatchNodeArgs,
    effects=["update"],
)
async def flows_patch_node(
    flow_id: str | None = None,
    node_id: str | None = None,
    patch_json: str | None = None,
    branch_id: str | None = None,
    mode: Literal["propose", "apply"] = "propose",
    pending_action_id: str | None = None,
    idempotency_key: str | None = None,
    *,
    state: ExecutionState,
    flows_client: FlowsClient,
) -> str:
    target = editor_target(state, flow_id, branch_id, node_id)
    if target is not None:
        if mode != "propose" or not patch_json or pending_action_id is not None:
            raise ValueError("Only the user can apply a proposal in the editor.")
        propose_editor_patch(state, target, patch_json)
    client = flows_client
    if mode == "propose":
        if flow_id is None or node_id is None or patch_json is None:
            raise ValueError("flow_id, node_id and patch_json are required for mode=propose")
        payload = await client.propose_node_patch(
            flow_id=flow_id,
            node_id=node_id,
            patch_json=patch_json,
            state=state,
            branch_id=branch_id,
            idempotency_key=idempotency_key,
        )
        return json.dumps(payload, ensure_ascii=False)
    if not pending_action_id:
        raise ValueError("pending_action_id is required for mode=apply")
    payload = await client.apply_node_patch(
        pending_action_id=pending_action_id,
        state=state,
        idempotency_key=idempotency_key,
    )
    return json.dumps(payload, ensure_ascii=False)


@SandboxTool.declare(
    name="flows_patch_flow",
    description=(
        "В редакторе после flows_read_context предложи name, description или tags через propose. "
        "Пользователь решает во вкладке, applied_to_draft не публикует. "
        "Вне редактора также доступны variables. Только там после подтверждения используй apply с pending_action_id."
    ),
    tags=["flows"],
    parameters_model=FlowsPatchFlowArgs,
    effects=["update"],
)
async def flows_patch_flow(
    flow_id: str | None = None,
    patch_json: str | None = None,
    mode: Literal["propose", "apply"] = "propose",
    pending_action_id: str | None = None,
    idempotency_key: str | None = None,
    *,
    state: ExecutionState,
    flows_client: FlowsClient,
) -> str:
    if state.variables.get("lara_request_kind") == "node_ai_helper" or state.variables.get("screen") == "flow_editor_node_ai_helper":
        raise ValueError("Flow-level actions cannot overwrite the open draft.")
    branch = state.variables.get("target_branch_id")
    target = editor_target(state, flow_id, branch if isinstance(branch, str) else None)
    if target is not None:
        if mode != "propose" or not patch_json or pending_action_id is not None:
            raise ValueError("Only the user can apply a proposal in the editor.")
        propose_agent_patch(state, target, patch_json)
    client = flows_client
    if mode == "propose":
        if flow_id is None or patch_json is None:
            raise ValueError("flow_id and patch_json are required for mode=propose")
        payload = await client.propose_flow_patch(
            flow_id=flow_id,
            patch_json=patch_json,
            state=state,
            idempotency_key=idempotency_key,
        )
        return json.dumps(payload, ensure_ascii=False)
    if not pending_action_id:
        raise ValueError("pending_action_id is required for mode=apply")
    payload = await client.apply_flow_patch(
        pending_action_id=pending_action_id,
        state=state,
        idempotency_key=idempotency_key,
    )
    return json.dumps(payload, ensure_ascii=False)
