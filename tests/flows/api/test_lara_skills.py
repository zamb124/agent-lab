"""Lara unified Agent Skills: attach roots, zero standing domain tools, cross-domain load."""

from __future__ import annotations

import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.models.agent_skill import AgentSkill
from apps.flows.src.runtime.agent_skill_runtime import (
    AgentSkillRuntimeHost,
    agent_skill_runtime_host_scope,
)
from apps.flows.src.services.platform_assistant_skills import (
    LARA_PLATFORM_SKILL_ROOTS,
    seed_platform_assistant_skills,
)
from core.types import JsonObject, require_json_array, require_json_object
from tests.flows.agent_skills_harness import (
    assert_lara_attach,
    company_scope,
    ensure_lara_flow,
    load_skill,
    make_skill_state,
    node_tool_ids,
)

pytestmark = [pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch, pytest.mark.real_taskiq]


def _tools_unlocked(payload: JsonObject) -> list[str]:
    return [str(item) for item in require_json_array(payload["tools_unlocked"], "tools_unlocked")]


def _assert_tools_include(payload: JsonObject, expected_tool_ids: set[str]) -> None:
    assert expected_tool_ids <= set(_tools_unlocked(payload))


@pytest.mark.asyncio
async def test_lara_flow_attaches_full_skill_roots(di: FlowsDi, unique_id: str) -> None:
    _ = unique_id
    flow = await ensure_lara_flow(di)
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
    unique_id: str,
) -> None:
    _ = unique_id
    flow = await ensure_lara_flow(di)
    branches = flow.branches
    assert branches is not None
    assert {
        "console",
        "crm",
        "flows",
        "sync",
        "documents",
        "worktracker",
        "litserve",
        "docs",
        "node_helper",
    } <= set(branches)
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
        skills = require_json_array(main_obj.get("agent_skills", []), "agent_skills")
        assert [str(item) for item in skills] == list(LARA_PLATFORM_SKILL_ROOTS)
        assert node_tool_ids(main_obj) == ["ask_user"]


@pytest.mark.asyncio
async def test_lara_cross_domain_skill_loads_from_any_root(
    di: FlowsDi,
    unique_id: str,
) -> None:
    """Flows entry can load networkle; CRM entry path can load flows-editor via chain."""
    company_id = f"company_{unique_id}"
    async with company_scope(company_id, unique_id, di=di):
        _ = await seed_platform_assistant_skills(
            di.files_service,
            company_id,
        )
        host = AgentSkillRuntimeHost(
            attached_ids=frozenset(LARA_PLATFORM_SKILL_ROOTS),
            index_entries=tuple(
                await AgentSkill.resolve_index(list(LARA_PLATFORM_SKILL_ROOTS))
            ),
        )
        state = make_skill_state(flow_id="lara", unique_id=unique_id)

        with agent_skill_runtime_host_scope(host):
            net = await load_skill(di, state, "networkle")
            assert net["depth"] == 0
            entities = await load_skill(di, state, "crm-entities")
            assert entities["depth"] == 1
            _assert_tools_include(
                entities,
                {
                    "crm_search_entities",
                    "crm_create_entity",
                    "crm_get_entity",
                    "crm_create_relationship",
                    "crm_list_entity_types",
                    "crm_daily_summary",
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

            litserve = await load_skill(di, state, "litserve-platform")
            assert litserve["depth"] == 0
            assert _tools_unlocked(litserve) == []
