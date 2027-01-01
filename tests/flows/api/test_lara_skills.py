"""Lara unified Agent Skills: attach roots, zero standing domain tools, cross-domain load."""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from apps.flows.di import FlowsDi
from apps.flows.src.models import FlowConfig
from apps.flows.src.models.agent_skill import parse_skill_md
from apps.flows.src.runtime.agent_skill_runtime import (
    agent_skill_runtime_host_scope,
)
from apps.flows.src.services.flows_loader import read_bundle_flow_config
from apps.flows.src.services.platform_assistant_skills import (
    LARA_PLATFORM_SKILL_ROOTS,
)
from core.types import JsonObject, require_json_array, require_json_object
from tests.fixtures.auth import temporary_company_context
from tests.flows.agent_skills_harness import (
    assert_lara_attach,
    lara_skill_session,
    load_skill,
    node_agent_skills,
    node_tool_ids,
)

pytestmark = [pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch, pytest.mark.real_taskiq]


def test_local_models_share_console_entry_and_workspace_skill() -> None:
    root = Path(__file__).resolve().parents[3] / "apps/flows/bundles"
    for bundle in ("lara", "workspace_agent"):
        config = read_bundle_flow_config(root / bundle / "flow.json")
        nodes = require_json_object(config["nodes"], "nodes")
        main = require_json_object(nodes["main"], "main")
        assert node_agent_skills(main).count("inference-platform") == 1
        if bundle == "lara":
            branches = require_json_object(config["branches"], "branches")
            assert "inference" not in branches
            console = require_json_object(branches["console"], "console")
            overrides = require_json_object(console["nodes"], "nodes")
            prompt = require_json_object(overrides["main"], "main")["prompt"]
            assert isinstance(prompt, str)
            assert "inference-platform" in (root / bundle / prompt).read_text(encoding="utf-8")

    seed = root / "_seed/agent_skills"
    for name in ("console-platform", "inference-platform"):
        with temporary_company_context("local-models"):
            skill = parse_skill_md((seed / name / "SKILL.md").read_text(encoding="utf-8"))
        assert skill.agent_skill_id == name
        assert not skill.tool_refs
        if name == "console-platform":
            assert "inference-platform" in skill.body_markdown
        else:
            assert "/ai-router/models" in skill.body_markdown
            assert "/ai-router/providers" in skill.body_markdown


def _tools_unlocked(payload: JsonObject) -> list[str]:
    return [str(item) for item in require_json_array(payload["tools_unlocked"], "tools_unlocked")]


def _assert_tools_include(payload: JsonObject, expected_tool_ids: set[str]) -> None:
    assert expected_tool_ids <= set(_tools_unlocked(payload))


@pytest_asyncio.fixture
async def lara_flow() -> FlowConfig:
    flow = await FlowConfig.current_for_flow("lara")
    assert flow is not None
    return flow


@pytest.mark.asyncio
async def test_lara_flow_attaches_full_skill_roots(lara_flow: FlowConfig) -> None:
    flow = lara_flow
    assert_lara_attach(flow)
    assert {key for key in (flow.branches or {}) if key.endswith("_helper")} == {
        "code_helper", "node_helper",
    }
    main = flow.nodes["main"] if flow.nodes is not None else None
    main_obj = require_json_object(main, "lara.main")
    skills = require_json_array(main_obj.get("agent_skills", []), "lara.main.agent_skills")
    assert [str(item) for item in skills] == list(LARA_PLATFORM_SKILL_ROOTS)


@pytest.mark.asyncio
async def test_lara_every_effective_branch_keeps_full_roots(
    di: FlowsDi,
    lara_flow: FlowConfig,
) -> None:
    flow = lara_flow
    branches = flow.branches
    assert branches is not None
    assert {
        "console",
        "networkle",
        "flows",
        "sync",
        "documents",
        "worktracker",
        "docs",
        "node_helper",
        "code_helper",
        "stock",
    } <= set(branches)
    assert "inference" not in branches
    docs_branch = branches["docs"]
    assert docs_branch.entry == "docs_lookup"
    assert docs_branch.edges is not None
    assert any(
        edge.from_node == "docs_lookup" and edge.to_node == "main" for edge in docs_branch.edges
    )
    factory = di.flow_factory
    for branch_id in sorted(branches):
        effective = factory.apply_branch(flow, branch_id)
        main = effective["nodes"]["main"]
        main_obj = require_json_object(main, f"effective.{branch_id}.main")
        assert node_agent_skills(main_obj) == list(LARA_PLATFORM_SKILL_ROOTS)
        assert node_tool_ids(main_obj) == ["ask_user"]


@pytest.mark.asyncio
async def test_lara_cross_domain_skill_loads_from_any_root(
    di: FlowsDi,
    unique_id: str,
) -> None:
    """Flows entry can load networkle; NETWORKLE entry path can load flows-editor via chain."""
    async with lara_skill_session(di, unique_id) as (state, host):
        with agent_skill_runtime_host_scope(host):
            net = await load_skill(di, state, "networkle")
            assert net["depth"] == 0
            entities = await load_skill(di, state, "networkle-entities")
            assert entities["depth"] == 1
            _assert_tools_include(
                entities,
                {
                    "networkle_search_entities",
                    "networkle_create_entity",
                    "networkle_get_entity",
                    "networkle_create_relationship",
                    "networkle_list_entity_types",
                    "networkle_daily_summary",
                },
            )

            flows_root = await load_skill(di, state, "flows-platform")
            assert flows_root["depth"] == 0
            editor = await load_skill(di, state, "flows-editor")
            assert editor["depth"] == 1
            _assert_tools_include(
                editor,
                {
                    "flows_patch_node",
                    "flows_patch_flow",
                    "flows_editor_read_interface",
                    "flows_editor_propose_interface",
                    "flows_read_context",
                    "flows_get_node",
                    "flows_list_nodes",
                },
            )

            assert "ui_render" not in _tools_unlocked(editor)
            cards = await load_skill(di, state, "conversation-cards")
            _assert_tools_include(cards, {"ui_render"})

            docs = await load_skill(di, state, "docs-knowledge")
            assert docs["depth"] == 0
            assert "docs_prepare_context" in _tools_unlocked(docs)

            workspace = await load_skill(di, state, "platform-workspace")
            assert workspace["depth"] == 0
            assert set(require_json_array(workspace["depends_on"])) == {
                "document-workspace",
                "diagrams-viz",
                "web-research",
                "work-tracking",
                "agent-planning",
                "google-sheets",
                "team-directory",
            }
            work = await load_skill(di, state, "work-tracking")
            assert work["depth"] == 1
            planning = await load_skill(di, state, "agent-planning")
            assert planning["depth"] == 1
            _assert_tools_include(
                planning,
                {"agent_plan_write", "agent_plan_get"},
            )
            _assert_tools_include(
                work,
                {
                    "work_item_create",
                    "work_item_list",
                    "work_item_list_mine",
                    "work_item_complete",
                    "schedule_cron_task",
                    "schedule_interval_task",
                    "schedule_one_time_task",
                    "list_scheduled_tasks",
                    "cancel_scheduled_task",
                },
            )

            sync = await load_skill(di, state, "sync-platform")
            assert sync["depth"] == 0
            assert set(require_json_array(sync["depends_on"])) == {
                "sync-messaging",
                "sync-channels",
                "sync-threads",
                "team-directory",
            }
            assert _tools_unlocked(sync) == []
            sync_messaging = await load_skill(di, state, "sync-messaging")
            assert set(_tools_unlocked(sync_messaging)) >= {
                "sync_list_messages",
                "sync_send_message",
            }

            documents = await load_skill(di, state, "documents-platform")
            assert documents["depth"] == 0
            assert set(require_json_array(documents["depends_on"])) == {
                "document-workspace",
                "documents-catalog",
                "diagrams-viz",
                "knowledge-rag",
                "team-directory",
            }
            documents_catalog = await load_skill(di, state, "documents-catalog")
            _assert_tools_include(
                documents_catalog,
                {
                    "documents_list_catalog",
                    "documents_find",
                    "read_file",
                    "documents_get_link",
                },
            )
            knowledge = await load_skill(di, state, "knowledge-rag")
            assert knowledge["depth"] == 1
            assert "rag_search" in _tools_unlocked(knowledge)
            document_workspace = await load_skill(di, state, "document-workspace")
            _assert_tools_include(
                document_workspace,
                {
                    "read_file",
                    "create_file",
                    "documents_open_file",
                    "documents_replace_text",
                    "documents_append_text",
                    "documents_update_cells",
                },
            )
            diagrams = await load_skill(di, state, "diagrams-viz")
            _assert_tools_include(
                diagrams, {"create_viz", "update_viz", "export_viz", "viz_open_file"}
            )

            worktracker = await load_skill(di, state, "worktracker-platform")
            assert worktracker["depth"] == 0
            assert set(require_json_array(worktracker["depends_on"])) == {
                "work-tracking",
                "work-items",
                "work-queues",
                "work-boards",
                "team-directory",
            }

            console = await load_skill(di, state, "console-platform")
            assert console["depth"] == 0
            assert _tools_unlocked(console) == []

            inference = await load_skill(di, state, "inference-platform")
            assert inference["depth"] == 0
            assert _tools_unlocked(inference) == []
