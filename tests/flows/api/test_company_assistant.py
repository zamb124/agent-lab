"""Creation from a role must preserve Lara's capabilities, never its tenant data."""

from pathlib import Path
from uuid import uuid4

import pytest
from httpx2 import AsyncClient
from pydantic import ValidationError

from apps.flows.di import FlowsDi
from apps.flows.realtime.operations import (
    graph_nodes_payload,
    op_flows_create_assistant,
)
from apps.flows.src.models.agent_skill import AgentSkill, parse_skill_md
from apps.flows.src.models.flow_api import AssistantCreateRequest, FlowResponse
from apps.flows.src.runtime.agent_skill_runtime import (
    AgentSkillRuntimeHost,
    agent_skill_runtime_host_scope,
)
from apps.flows.src.runtime.flow import Flow
from apps.flows.src.runtime.nodes import LlmNode
from apps.flows.src.services.assistant_template import build_assistant_flow
from apps.flows.src.services.flow_skill_catalog import skill_operation
from apps.flows.src.services.flow_validator import FlowValidator
from apps.flows.src.services.platform_assistant_skills import (
    LARA_PLATFORM_SKILL_ROOTS,
    PLATFORM_ASSISTANT_SEED_SKILL_IDS,
)
from apps.flows.src.services.tool_preview import build_tool_preview
from apps.flows.src.tools.authz_gate import check_tool_permission, permission_groups
from apps.flows.src.tools.programs import tool_template
from apps.flows.tools.builtin_catalog import builtin_tools
from apps.flows.tools.builtin_specs import builtin_tool_ids
from apps.flows.tools.files.files import delete_file
from apps.flows.tools.flows.agent_skill_tools import load_agent_skill
from apps.flows.tools.google_docs.google_docs import gdocs_share_document
from apps.flows.tools.stock.stock_tools import stock_transfers_validate
from apps.networkle.di import NetworkleDi
from core.authz.ids import PLATFORM_ADMIN_GROUP
from core.authz.models import AuthzObject
from core.context import reset_context, set_context
from core.identity.company_membership import set_company_member_roles
from core.models.identity_models import Company, User
from core.types import JsonObject, require_json_object
from core.ui_document.interface import FlowInterfaceResponse
from core.variables.resolver import VariableResolver
from tests.flows.agent_skills_harness import company_context
from tests.flows.fixtures.state import workflow_state

_BUNDLES = Path(__file__).resolve().parents[3] / "apps/flows/bundles"
_ROLE = "Сравнивай две недели. Формат ответа {отчёт}."
pytestmark = [pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch]


@pytest.mark.asyncio
async def test_company_assistant_template() -> None:
    payload = AssistantCreateRequest(name="  Аналитик  ", instructions=_ROLE)
    first = build_assistant_flow(payload, _BUNDLES)
    second = build_assistant_flow(payload, _BUNDLES)
    assert first.flow_id != second.flow_id
    assert first.name == "Аналитик"
    assert not first.branches and not first.triggers
    assert first.variables["assistant_memory_namespace"] != second.variables["assistant_memory_namespace"]
    assert first.variables["assistant_memory_namespace"] != "lara-memory"
    memory = first.resources["memory"].config
    assert memory and memory["namespace"] == first.variables["assistant_memory_namespace"]
    assert memory["capture_enabled"] and memory["reflect_enabled"] and memory["show_in_chat"]
    node = first.nodes[first.entry]
    assert node.agent_skills == list(LARA_PLATFORM_SKILL_ROOTS)
    assert node.prompt
    prompt = VariableResolver.render_template(node.prompt, first.variables, include_system=False)
    assert _ROLE in prompt and first.name in prompt
    assert "lara-memory" not in prompt and "Ты Lara" not in prompt
    nodes = graph_nodes_payload(first.nodes)
    tools = nodes["main"]["tools"]
    assert isinstance(tools, list) and len(tools) == 1
    assert require_json_object(tools[0], "tool")["tool_id"] == "ask_user"
    validation = await FlowValidator().validate(
        nodes=nodes, edges=[edge.model_dump(mode="json", by_alias=True) for edge in first.edges],
        entry=first.entry, variables=first.variables,
    )
    assert validation.valid, validation.errors


def test_platform_skills_have_installable_dependencies_and_real_tools() -> None:
    token = set_context(company_context("skills_template", "template"))
    try:
        installed: set[str] = set()
        builtin = builtin_tool_ids()
        for name in PLATFORM_ASSISTANT_SEED_SKILL_IDS:
            path = _BUNDLES / "_seed" / "agent_skills" / name / "SKILL.md"
            skill = parse_skill_md(path.read_text(encoding="utf-8"))
            assert skill.agent_skill_id == name and name not in installed
            assert set(skill.depends_on) <= installed, name
            assert {ref.tool_id for ref in skill.tool_refs} <= builtin, name
            installed.add(name)
        assert set(LARA_PLATFORM_SKILL_ROOTS) <= installed
    finally:
        reset_context(token)


def test_skill_catalog_recognizes_exact_programs_without_trusting_their_names() -> None:
    token = set_context(company_context("skills_template", "template"))
    try:
        for name, tool in builtin_tools().items():
            ref = tool_template(tool)
            assert skill_operation(ref) == name
            if ref.code is not None:
                assert skill_operation(ref.model_copy(update={"tool_id": "alias"})) == name
                assert skill_operation(ref.model_copy(update={"code": ref.code + " "})) is None
                assert skill_operation(ref.model_copy(update={"entrypoint": "different"})) is None
    finally:
        reset_context(token)


def test_service_write_previews_require_approval() -> None:
    for tool in (builtin_tools()["mail_send"], delete_file, gdocs_share_document, stock_transfers_validate, builtin_tools()["db_execute"]):
        plan = build_tool_preview(tool, binding_overrides=None, model_args=None).execution_plan
        assert plan.requires_approval and plan.confirmation_floor == "approval", tool.name


def test_assistant_author_controls_only_name_and_role() -> None:
    cases: tuple[JsonObject, ...] = (
        {"name": "  "}, {"instructions": "\t"}, {"name": "a" * 101},
        {"instructions": "я" * 8001}, {"flow_id": "lara"}, {"company_id": "other"},
        {"resources": {}}, {"permission": ["admin"]}, {"tools": ["local_shell"]},
    )
    for invalid in cases:
        with pytest.raises(ValidationError):
            _ = AssistantCreateRequest.model_validate({"name": "A", "instructions": "B", **invalid})


@pytest.mark.asyncio
async def test_assistant_created_in_company_catalog(client: AsyncClient, unique_id: str) -> None:
    base = "/flows/api/v1/flows"
    name = f"Report {unique_id}"
    role = {"name": name, "instructions": _ROLE, "request_id": str(uuid4())}
    response = await client.post(f"{base}/assistants", json=role)
    assert response.status_code == 200, response.text
    created = FlowResponse.model_validate_json(response.content)
    assert created.flow_id.startswith("agent_")
    try:
        replay = await client.post(f"{base}/assistants", json=role)
        assert replay.status_code == 200 and replay.json()["flow_id"] == created.flow_id
        assert replay.json()["version"] == created.version
        changed = await client.post(f"{base}/assistants", json={**role, "instructions": "Changed"})
        assert changed.status_code == 409
        loaded = await client.get(f"{base}/{created.flow_id}")
        assert loaded.status_code == 200, loaded.text
        actual = FlowResponse.model_validate_json(loaded.content)
        assert actual.name == name and actual.entry == "main" and actual.nodes
        assert actual.nodes["main"]["agent_skills"] == list(LARA_PLATFORM_SKILL_ROOTS)
        assert actual.interface and not actual.hidden
        assert actual.variables["assistant_memory_namespace"].value != "lara-memory"
        assert actual.resources == created.resources
        path = f"/flows/api/v1/{created.flow_id}/interface"
        default = await client.get(path)
        assert default.status_code == 200 and "skill_catalog" not in default.json()
        assert default.json()["capabilities"]["model_selection"] is True
        response = await client.get(path, params={"include_skills": "true"})
        assert response.status_code == 200, response.text
        catalog = FlowInterfaceResponse.model_validate_json(response.content).skill_catalog
        assert catalog is not None and catalog.missing == 0
        assert any("local_read" in skill.actions for skill in catalog.skills)
        assert not any("mail_connect_personal" in skill.actions for skill in catalog.skills)
        assert "body_markdown" not in catalog.model_dump_json()
        # Even with a fresh version, a template-only grant cannot modify custom graphs.
        graph = loaded.json()
        graph["base_version"] = created.version
        graph["nodes"]["main"]["prompt"] = "Custom instructions from the editor"
        custom = await client.put(f"{base}/{created.flow_id}", json=graph)
        assert custom.status_code == 200, custom.text
        version = custom.json()["version"]
        for preview in (True, False):
            denied = await client.patch(f"{base}/assistants", json={
                "flow_id": created.flow_id, "version": version, "preview": preview,
                "instructions": "Overwrite the role",
            })
            assert denied.status_code in (400, 422), denied.text
            trial = await client.post(f"{base}/assistants/trial", json={
                "flow_id": created.flow_id, "version": version, "message": "Test the new role",
                **({} if preview else {"request_id": str(uuid4())}),
            })
            assert trial.status_code in (400, 422), trial.text
            assert "differs from the platform template" in trial.text
        latest = await client.get(f"{base}/{created.flow_id}")
        assert latest.json()["version"] == version
    finally:
        removed = await client.delete(f"{base}/{created.flow_id}")
        assert removed.status_code in (200, 204), removed.text


@pytest.mark.asyncio
@pytest.mark.timeout(180)
async def test_member_can_create_independent_assistants(
    di: FlowsDi, networkle_di: NetworkleDi, unique_id: str,
) -> None:
    company_id = f"agents_{unique_id}"
    company = Company(
        company_id=company_id, name="Authoring", subdomain=f"agents-{unique_id}",
        owner_user_id=f"owner_{unique_id}", members={},
    )
    _ = await Company.set(company)
    assert company.owner_user_id
    owner = User(user_id=company.owner_user_id, name="Owner")
    ctx = company_context(company_id, unique_id)
    for user, role in ((owner, "owner"), (ctx.user, "member")):
        _ = await User.set(user)
        _ = await set_company_member_roles(
            authz=di.authz_service, company=company, user=user, roles=[role],
        )

    token = set_context(ctx.model_copy(update={"user": owner}))
    try:
        _ = await networkle_di.company_init_service.initialize_company(company_id)
        _ = await AgentSkill.create(AgentSkill(
            agent_skill_id="console-platform", name="console-platform",
            description="Company policy", body_markdown="Company procedure",
        ))
    finally:
        reset_context(token)

    token = set_context(ctx)
    try:
        assert permission_groups(PLATFORM_ADMIN_GROUP) == (PLATFORM_ADMIN_GROUP,)
        denial = await check_tool_permission(PLATFORM_ADMIN_GROUP, ctx.user.user_id, "restricted")
        assert denial is not None and PLATFORM_ADMIN_GROUP in denial
        assert denial == await check_tool_permission([PLATFORM_ADMIN_GROUP], ctx.user.user_id, "restricted")
        request = AssistantCreateRequest(name="Analyst", instructions=_ROLE)
        first = await op_flows_create_assistant(request, user=ctx.user, di=di)
        second = await op_flows_create_assistant(request, user=ctx.user, di=di)
        assert first.flow_id != second.flow_id
        runtime = await di.flow_factory.get_flow(first.flow_id, branch_id="default", tool_registry=di.tool_registry)
        assert isinstance(runtime, Flow)
        state = workflow_state(
            flow_id=first.flow_id, user_id=ctx.user.user_id, unique_id=unique_id, content="run",
        )
        node = runtime.nodes["main"]
        assert isinstance(node, LlmNode)
        tools = {tool.name for tool in await node.get_tools(state)}
        assert {"ask_user", "load_agent_skill", "read_agent_skill_reference"} <= tools
        assert "local_read" not in tools and "networkle_memory_reflect" in tools
        isolated = await di.flow_factory.get_flow(
            first.flow_id, config_version=first.version, assistant_trial=True, tool_registry=di.tool_registry,
        )
        assert isinstance(isolated, Flow)
        trial_node = isolated.nodes["main"]
        assert isinstance(trial_node, LlmNode)
        assert await trial_node.get_tools(state) == []
        assert not trial_node.agent_skill_ids and not isolated.config["resources"]
        assert await trial_node.resolve_resource_maps(state) == ({}, None)
        assert await node.resolve_resource_maps(state) != ({}, None)
        assert "networkle_memory_reflect" in {tool.name for tool in await node.get_tools(state)}
        roots = list(LARA_PLATFORM_SKILL_ROOTS)
        assert first.nodes and first.nodes["main"]["agent_skills"] == roots
        host = AgentSkillRuntimeHost(
            attached_ids=frozenset(roots), index_entries=tuple(await AgentSkill.resolve_index(roots)),
        )
        loader = load_agent_skill.with_dependencies([di.sandbox_client])
        with agent_skill_runtime_host_scope(host):
            for skill_id in (
                "desktop-workspace", "document-workspace", "work-tracking", "documents-platform",
                "documents-catalog", "business-services", "mail-workspace", "google-docs",
                "warehouse-operations", "company-files", "company-data", "image-workspace", "regional-sources",
            ):
                result = await loader.run({"agent_skill_id": skill_id}, state)
                assert require_json_object(result, "skill result")["success"] is True
        enabled = {ref.tool_id for ref in host.pending_tool_refs}
        assert {
            "local_read", "local_upload_file", "read_file", "work_item_create",
            "mail_save_draft", "gdocs_read_document", "stock_quants_list", "db_schema",
            "list_files", "images_generate", "pravo_catalog_search", "runet_search",
        } <= enabled
        assert not enabled.intersection({"mail_connect_personal", "mail_create_mailbox", "mail_patch_binding"})
        skill = await AgentSkill.require_by_agent_skill_id("console-platform")
        assert skill.body_markdown == "Company procedure"
        banks: set[str] = set()
        for agent in (first, second):
            assert await di.authz_service.can_edit(
                AuthzObject.flow(agent.flow_id, company_id=company_id), user_id=ctx.user.user_id,
            )
            assert not await di.authz_service.can_view(
                AuthzObject.flow(agent.flow_id, company_id=company_id), user_id=f"outsider_{unique_id}",
            )
            bank = agent.variables["assistant_memory_namespace"].value
            assert isinstance(bank, str) and bank != "lara-memory"
            assert await networkle_di.namespace_service.get(bank) is not None
            banks.add(bank)
        assert len(banks) == 2
    finally:
        reset_context(token)
