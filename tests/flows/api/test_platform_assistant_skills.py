"""Подготовка и подключение навыков Lara."""

from __future__ import annotations

import asyncio

import pytest

from apps.flows.src.models.agent_skill import AgentSkill
from apps.flows.src.runtime.agent_skill_runtime import (
    agent_skill_runtime_host_scope,
)
from apps.flows.src.services.platform_assistant_skills import (
    LARA_PLATFORM_SKILL_ROOTS,
    PLATFORM_ASSISTANT_SEED_SKILL_IDS,
    seed_platform_assistant_skills,
)
from apps.flows.tools.builtin_specs import builtin_tool_ids
from core.types import require_json_array
from tests.flows.agent_skills_harness import (
    call_skill_tool,
    company_scope,
    lara_skill_session,
    load_skill,
)
from tests.sandbox.evidence import FunctionRequest, observe


@pytest.mark.asyncio
async def test_concurrent_install_preserves_company_skills(di, unique_id: str) -> None:
    company_id = f"company_{unique_id}"
    async with company_scope(company_id, unique_id, di=di):
        counts = await asyncio.gather(
            seed_platform_assistant_skills(di.files_service, company_id),
            seed_platform_assistant_skills(di.files_service, company_id),
        )
        assert sorted(counts) == [0, len(PLATFORM_ASSISTANT_SEED_SKILL_IDS)]
        installed = await AgentSkill.by_ids(PLATFORM_ASSISTANT_SEED_SKILL_IDS)
        assert set(installed) == set(PLATFORM_ASSISTANT_SEED_SKILL_IDS)
        skill = installed["documents-platform"]
        skill.body_markdown = "Company instructions"
        _ = await skill.save()
        assert await seed_platform_assistant_skills(di.files_service, company_id) == 0
        current = await AgentSkill.require_by_agent_skill_id(skill.agent_skill_id)
        assert current.body_markdown == skill.body_markdown
        assert current.references == skill.references
        editor = installed["flows-editor"]
        local_code = "async def run(args, state):\n    return 'company'\n"
        editor.tool_refs[0].code = local_code
        _ = await editor.save()
        assert await seed_platform_assistant_skills(di.files_service, company_id) == 0
        preserved = await AgentSkill.require_by_agent_skill_id(editor.agent_skill_id)
        assert preserved.tool_refs[0].code == local_code


@pytest.mark.asyncio
async def test_seed_platform_assistant_skills_idempotent(di, unique_id: str) -> None:
    expected_seed_ids = PLATFORM_ASSISTANT_SEED_SKILL_IDS
    assert "google-sheets" in expected_seed_ids
    assert expected_seed_ids.index("google-sheets") > expected_seed_ids.index("web-research")
    assert expected_seed_ids.index("google-sheets") < expected_seed_ids.index("networkle-notes")
    seed_count = len(expected_seed_ids)
    company_id = f"company_{unique_id}"
    async with company_scope(company_id, unique_id, di=di):
        first = await seed_platform_assistant_skills(
            di.files_service,
            company_id,
        )
        second = await seed_platform_assistant_skills(
            di.files_service,
            company_id,
        )
        assert first == seed_count
        assert second == 0
        for skill_id in LARA_PLATFORM_SKILL_ROOTS:
            skill = await AgentSkill.require_by_agent_skill_id(skill_id)
            assert skill.agent_skill_id == skill_id
        documents_platform = await AgentSkill.require_by_agent_skill_id("documents-platform")
        assert "knowledge-rag" in documents_platform.depends_on
        assert "document-workspace" in documents_platform.depends_on
        assert "documents-catalog" in documents_platform.depends_on
        assert "diagrams-viz" in documents_platform.depends_on
        assert "team-directory" in documents_platform.depends_on
        assert documents_platform.references
        documents_catalog = await AgentSkill.require_by_agent_skill_id("documents-catalog")
        catalog_tool_ids = {ref.tool_id for ref in documents_catalog.tool_refs}
        assert catalog_tool_ids == {
            "documents_list_catalog",
            "documents_find",
            "read_file",
            "documents_get_link",
            "documents_create_catalog",
            "documents_update_catalog",
            "documents_list_catalog_members",
            "documents_add_catalog_member",
            "documents_get_access",
            "documents_patch_access",
            "documents_rotate_public_link",
            "documents_catalog_rag_status",
            "documents_catalog_rag_enable",
            "documents_catalog_rag_disable",
            "documents_catalog_rag_rebuild",
        }
        networkle = await AgentSkill.require_by_agent_skill_id("networkle")
        assert "networkle-entities" in networkle.depends_on
        assert "networkle-notes" in networkle.depends_on
        assert "networkle-graph" in networkle.depends_on
        assert "networkle-ops" in networkle.depends_on
        assert "work-items" in networkle.depends_on
        assert "document-workspace" in networkle.depends_on
        assert "team-directory" in networkle.depends_on
        networkle_entities = await AgentSkill.require_by_agent_skill_id("networkle-entities")
        entity_tools = {ref.tool_id for ref in networkle_entities.tool_refs}
        assert "networkle_update_entity" in entity_tools
        assert "networkle_delete_entity" in entity_tools
        assert "networkle_merge_entities" in entity_tools
        assert "networkle_period_summary" in entity_tools
        assert "networkle_create_activity_task" in entity_tools
        networkle_notes = await AgentSkill.require_by_agent_skill_id("networkle-notes")
        note_tools = {ref.tool_id for ref in networkle_notes.tool_refs}
        assert "networkle_list_notes" in note_tools
        assert "networkle_apply_analysis_draft" in note_tools
        assert "networkle_discard_analysis_draft" in note_tools
        networkle_graph = await AgentSkill.require_by_agent_skill_id("networkle-graph")
        graph_tools = {ref.tool_id for ref in networkle_graph.tool_refs}
        assert graph_tools == {
            "networkle_list_relationships",
            "networkle_delete_relationship",
            "networkle_list_relationship_types",
            "networkle_entity_related",
            "networkle_shortest_path",
        }
        networkle_ops = await AgentSkill.require_by_agent_skill_id("networkle-ops")
        ops_tools = {ref.tool_id for ref in networkle_ops.tool_refs}
        assert ops_tools == {
            "networkle_list_suggests",
            "networkle_resolve_suggest",
            "networkle_dismiss_suggest",
            "networkle_knowledge_import_status",
            "networkle_memory_import",
            "networkle_memory_recall",
            "read_file",
        }
        addon = await AgentSkill.require_by_agent_skill_id("docx-templates")
        assert addon.depends_on == []
        assert "fill_docx_template" in [ref.tool_id for ref in addon.tool_refs]
        docs = await AgentSkill.require_by_agent_skill_id("document-workspace")
        assert docs.depends_on == ["docx-templates"]
        docs_tool_ids = {ref.tool_id for ref in docs.tool_refs}
        assert "create_file" in docs_tool_ids
        assert "documents_create_empty" in docs_tool_ids
        assert "documents_delete" in docs_tool_ids
        assert "documents_move" in docs_tool_ids
        assert docs.references
        sync = await AgentSkill.require_by_agent_skill_id("sync-platform")
        assert sync.tool_refs == []
        assert set(sync.depends_on) == {
            "sync-messaging",
            "sync-channels",
            "sync-threads",
            "team-directory",
        }
        sync_messaging = await AgentSkill.require_by_agent_skill_id("sync-messaging")
        sync_msg_tools = {ref.tool_id for ref in sync_messaging.tool_refs}
        assert "sync_list_messages" in sync_msg_tools
        assert "sync_send_message" in sync_msg_tools
        assert sync.references
        work = await AgentSkill.require_by_agent_skill_id("work-tracking")
        work_tool_ids = [ref.tool_id for ref in work.tool_refs]
        assert "schedule_cron_task" in work_tool_ids
        assert "schedule_interval_task" in work_tool_ids
        planning = await AgentSkill.require_by_agent_skill_id("agent-planning")
        planning_tool_ids = {ref.tool_id for ref in planning.tool_refs}
        assert planning_tool_ids == {"agent_plan_write", "agent_plan_get"}
        assert planning.references
        workspace = await AgentSkill.require_by_agent_skill_id("platform-workspace")
        assert "agent-planning" in workspace.depends_on
        assert "google-sheets" in workspace.depends_on
        sheets = await AgentSkill.require_by_agent_skill_id("google-sheets")
        sheets_tool_ids = {ref.tool_id for ref in sheets.tool_refs}
        assert "sheets_get_values" in sheets_tool_ids
        assert "sheets_append_rows" in sheets_tool_ids
        web = await AgentSkill.require_by_agent_skill_id("web-research")
        web_tool_ids = [ref.tool_id for ref in web.tool_refs]
        assert "browser_duckduckgo_links_batch" in web_tool_ids
        assert "browser_page_snapshot" in web_tool_ids

        seeded_skills = await AgentSkill.list_by_agent_skill_id_asc(
            limit=100,
            offset=0,
        )
        registered_tool_ids = builtin_tool_ids()
        for seeded_skill in seeded_skills:
            assert {
                tool_ref.tool_id for tool_ref in seeded_skill.tool_refs
            } <= registered_tool_ids

@pytest.mark.asyncio
async def test_platform_assistant_skill_load_docs_viz_and_depends_on(
    request: FunctionRequest,
    di,
    unique_id: str,
) -> None:
    async with lara_skill_session(di, unique_id) as (state, host):
        host.ensure_index_block()
        assert any(b.stable_key == "agent_skills.index" for b in host.context_blocks)
        assert not any(
            b.stable_key == "agent_skills.body.document-workspace" for b in host.context_blocks
        )

        with agent_skill_runtime_host_scope(host):
            workspace_result = await load_skill(di, state, "platform-workspace")
            assert workspace_result["success"] is True
            assert workspace_result["depth"] == 0
            observe(request, "graph", "load_agent_skill", "completed")

            docs_result = await load_skill(di, state, "document-workspace")
            assert docs_result["success"] is True
            assert docs_result["depth"] == 1
            assert "create_file" in require_json_array(docs_result["tools_unlocked"])
            assert any(
                b.stable_key == "agent_skills.body.document-workspace"
                for b in host.context_blocks
            )

            ref_result = await call_skill_tool(
                di, "read_agent_skill_reference",
                {
                    "agent_skill_id": "document-workspace",
                    "original_name": "document-workspace-reference.md",
                },
                state,
            )
            assert ref_result["success"] is True
            content = ref_result["content"]
            assert isinstance(content, str) and "create_file" in content
            observe(request, "graph", "read_agent_skill_reference", "completed")

            addon_result = await load_skill(di, state, "docx-templates")
            assert addon_result["depth"] == 2
            assert "fill_docx_template" in require_json_array(addon_result["tools_unlocked"])

            viz_result = await load_skill(di, state, "diagrams-viz")
            assert viz_result["depth"] == 1
            assert "create_viz" in require_json_array(viz_result["tools_unlocked"])

            with pytest.raises(ValueError, match="not attached"):
                await load_skill(di, state, "foreign-skill")
