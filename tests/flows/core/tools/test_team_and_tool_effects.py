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
