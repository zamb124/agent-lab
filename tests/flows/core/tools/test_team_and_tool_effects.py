"""Team input and wiki and scheduling tool effects."""

from __future__ import annotations

import pytest

from apps.flows.tools.builtin_catalog import builtin_tools
from apps.flows.tools.scheduling.scheduling import list_scheduled_tasks, schedule_cron_task
from core.identity.team_operations import TeamResolveUserArgs


def test_team_resolve_requires_query() -> None:
    with pytest.raises(ValueError, match="query"):
        _ = TeamResolveUserArgs(query="   ", limit=5)


def test_wiki_and_scheduling_tool_effects_metadata() -> None:
    assert builtin_tools()["wiki_list_tree"].effects == ["read"]
    assert builtin_tools()["wiki_create_page"].effects == ["create"]
    assert builtin_tools()["wiki_create_page"].confirmation_floor == "preview"
    assert builtin_tools()["wiki_update_markdown"].effects == ["update"]
    assert builtin_tools()["wiki_delete_page"].effects == ["delete"]
    assert builtin_tools()["wiki_delete_page"].confirmation_floor == "approval"
    assert schedule_cron_task.effects == ["create"]
    assert schedule_cron_task.confirmation_floor == "preview"
    assert list_scheduled_tasks.effects == ["read"]


def test_removing_data_or_changing_access_requires_a_decision() -> None:
    tools = builtin_tools()
    for name in (
        "documents_delete",
        "documents_permanent_delete",
        "documents_add_catalog_member",
        "documents_patch_access",
        "documents_rotate_public_link",
        "wiki_delete_comment",
        "wiki_set_company_visible",
        "wiki_set_member",
        "wiki_remove_member",
        "wiki_rotate_public_link",
        "networkle_delete_entity",
        "networkle_delete_relationship",
        "networkle_merge_entities",
        "sync_delete_message",
        "sync_add_channel_member",
        "tables_delete_rows",
        "sheets_share",
        "sheets_batch_clear_values",
        "sheets_clear_values",
        "sheets_delete_sheet",
        "work_queue_add_member",
        "work_queue_remove_member",
    ):
        assert tools[name].confirmation_floor == "approval", name
        assert set(tools[name].effects) & {"update", "delete"}, name


def test_effects_outside_the_run_require_review() -> None:
    # These update the current run or use an explicit proposal in the editor or chat.
    run_state = {"agent_plan_write", "state_set"}
    proposals = {"flows_patch_flow", "flows_patch_node", "flows_editor_propose_interface", "networkle_create_note"}
    # Computation, UI and control flow have no storage effect in ToolEffect.
    no_effect = {
        "ask_user", "calculator", "final_answer", "finish", "flows_editor_focus_node",
        "flows_editor_highlight_dataflow", "format_text_markdown", "handback_to_parent",
        "handoff_to_flow", "hitl_operator_task", "load_agent_skill", "networkle_memory_reflect",
        "reason", "summarize_text", "ui_navigate", "ui_render", "wiki_parse_markdown",
    }
    tools = builtin_tools()
    assert {name for name, tool in tools.items() if not tool.effects} == no_effect
    for name, tool in tools.items():
        if set(tool.effects) - {"read"} and name not in run_state and name not in proposals:
            assert tool.confirmation_floor in {"preview", "approval"}, name
