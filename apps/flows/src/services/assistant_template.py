"""Construct an editable company assistant from the shipped assistant's capabilities."""

from pathlib import Path
from uuid import uuid4

from apps.flows.src.models.flow_api import AssistantCreateRequest, FlowCreateRequest
from apps.flows.src.services.flows_loader import (
    builtin_tool_reference,
    inline_bundle_prompt,
    read_bundle_flow_config,
)
from apps.flows.tools.misc.agent_session_tools import ask_user
from core.types import require_json_object


def build_assistant_flow(
    request: AssistantCreateRequest, bundles: Path, *, instance_id: str | None = None,
) -> FlowCreateRequest:
    # Only the packaged template, never a tenant's installed Lara or its grants.
    directory = bundles / "lara"
    template = read_bundle_flow_config(directory / "flow.json")
    nodes = require_json_object(template["nodes"], "nodes")
    main = require_json_object(nodes["main"], "nodes.main")
    if main["tools"] != [ask_user.name]:
        raise ValueError("The platform assistant must have only ask_user as a standing tool")
    resources = require_json_object(template["resources"], "resources")
    memory = require_json_object(resources["memory"], "resources.memory")
    config = require_json_object(memory["config"], "memory.config")
    suffix = instance_id or uuid4().hex
    namespace = f"agent-{suffix}"
    prompt = inline_bundle_prompt(main, directory)["prompt"]
    # User text is a value, never interpolated into the template source.
    return FlowCreateRequest.model_validate({
        "flow_id": f"agent_{suffix}",
        "name": request.name,
        "description": request.description(),
        "entry": "main",
        "nodes": {"main": {
            **{key: main[key] for key in (
                "node_type", "llm", "llm_context", "agent_skills", "output_key",
            )},
            "name": request.name,
            "prompt": prompt,
            "tools": [builtin_tool_reference(ask_user).model_dump(mode="json", exclude_none=True)],
        }},
        "edges": [{"from_node": "main", "to_node": None}],
        "variables": {
            **require_json_object(template["variables"], "variables"),
            "assistant_identity": request.identity(),
            "assistant_memory_namespace": namespace,
        },
        "resources": {"memory": {
            "resource_type": memory["resource_type"],
            "config": {**config, "namespace": namespace},
        }},
    })
