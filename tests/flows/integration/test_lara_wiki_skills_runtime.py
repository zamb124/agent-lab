"""Lara Wiki E2E: MockLLM + run_flow; wiki ASGI/Postgres — как в проде.

Покрывает unlock skills и полный обход каждого builtin `wiki_*`.
"""

from __future__ import annotations

import pytest

from apps.flows.src.state import ExecutionState
from core.clients.llm.mock import MockLLMQueuedResponse
from core.types import JsonObject
from tests.fixtures.auth import Principal, seed_principal
from tests.flows.agent_skills_harness import (
    LaraTurn,
    load_skills,
    text_response,
    tool_call,
    tool_count,
    tool_json,
    tool_rows,
)
from tests.flows.fixtures.tools import captured_tool_names
from tests.sync.api._helpers import seed_namespace_via_repo

pytestmark = [pytest.mark.usefixtures("app", "flows_service"), pytest.mark.timeout(300, func_only=True)]

_BRANCH = "wiki"

_PAGE_SKILLS = ("wiki-platform", "wiki-pages")
WIKI_SKILL_CHAIN: tuple[str, ...] = (
    *_PAGE_SKILLS,
    "wiki-access",
    "wiki-discovery",
    "team-directory",
)

ALL_WIKI_TOOL_IDS: frozenset[str] = frozenset(
    {
        "wiki_list_tree",
        "wiki_list_namespaces",
        "wiki_get_page",
        "wiki_get_markdown",
        "wiki_create_page",
        "wiki_update_markdown",
        "wiki_update_properties",
        "wiki_move_page",
        "wiki_move_page_namespace",
        "wiki_delete_page",
        "wiki_list_deleted",
        "wiki_restore_page",
        "wiki_import_markdown",
        "wiki_parse_markdown",
        "wiki_list_revisions",
        "wiki_get_revision",
        "wiki_restore_revision",
        "wiki_list_comments",
        "wiki_create_comment",
        "wiki_resolve_comment",
        "wiki_delete_comment",
        "wiki_get_access",
        "wiki_set_company_visible",
        "wiki_set_member",
        "wiki_remove_member",
        "wiki_rotate_public_link",
        "wiki_search",
        "wiki_list_backlinks",
    }
)


def _require_str(payload: JsonObject, key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or value.strip() == "":
        raise AssertionError(f"expected non-empty str {key} in {payload}")
    return value


def _ok_tool(result: ExecutionState, tool_id: str) -> JsonObject:
    raw = result.tool_results.get(tool_id)
    if raw is None:
        raise AssertionError(f"missing tool_results[{tool_id}]; keys={sorted(result.tool_results)}")
    payload = tool_json(raw)
    if isinstance(payload, dict) and payload.get("success") is False:
        raise AssertionError(f"tool {tool_id} failed: {payload}")
    return payload


@pytest.mark.asyncio
async def test_lara_wiki_unlock_skills(
    lara_employee: LaraTurn,
    mock_llm_capture,
) -> None:
    await lara_employee(
        _BRANCH,
        [
            *load_skills(
                *WIKI_SKILL_CHAIN,
                "knowledge-rag",
                "document-workspace",
            ),
            text_response("wiki skills ready"),
        ]
    )
    calls = await mock_llm_capture()
    assert "wiki_list_tree" not in captured_tool_names(calls[0])
    unlocked = set().union(*(captured_tool_names(call) for call in calls))
    missing = ALL_WIKI_TOOL_IDS - unlocked
    assert not missing, f"wiki tools not unlocked after skills: {sorted(missing)}"
    for tool_name in ("rag_search", "create_file", "team_list_members"):
        assert tool_name in unlocked


@pytest.mark.asyncio
@pytest.mark.timeout(900, func_only=True)
async def test_lara_wiki_every_tool_full_tour(
    lara_employee: LaraTurn,
    lara_workspace: Principal,
    frontend_di,
    unique_id: str,
) -> None:
    """Каждый wiki_* вызывается хотя бы раз через Lara на реальном wiki ASGI."""
    other_namespace = f"lara_wiki_full_other_{unique_id}"
    await seed_namespace_via_repo(frontend_di, lara_workspace.company_id, other_namespace)

    reader = await seed_principal(
        frontend_di, unique_id=f"{unique_id}-reader", company_id=lara_workspace.company_id, roles=["member"],
    )
    exercised: set[str] = set()

    async def exercise(
        *calls: MockLLMQueuedResponse, extra: tuple[str, ...] = (),
    ) -> dict[str, JsonObject]:
        # A flow retains the last result per tool. Keep repeated tools in separate turns.
        expected: set[str] = set()
        for call in calls:
            assert isinstance(call, dict)
            expected.add(_require_str(call, "tool"))
        assert len(expected) == len(calls), "duplicate tool in one Wiki turn"
        result = await lara_employee(
            _BRANCH, [*load_skills(*_PAGE_SKILLS, *extra), *calls, text_response("done")],
        )
        actual = {name for name in result.tool_results if name.startswith("wiki_")}
        assert actual == expected
        exercised.update(actual)
        return {name: _ok_tool(result, name) for name in actual}

    title = f"Full tour {unique_id}"
    body_v1 = f"# {title}\n\nVersion one {unique_id}."
    body_v2 = f"# {title}\n\nVersion two {unique_id}."
    entity_id = f"ent-wiki-tour-{unique_id}"

    created_pages = await exercise(
        tool_call("wiki_list_namespaces"),
        tool_call("wiki_list_tree"),
        tool_call("wiki_create_page", title=title, markdown=body_v1),
        tool_call(
            "wiki_parse_markdown",
            markdown=f"---\ntitle: Imported {unique_id}\n---\n\n# Imported\n",
        ),
        tool_call(
            "wiki_import_markdown",
            markdown=(
                f"---\ntitle: Imported {unique_id}\n---\n\n"
                f"# Imported\n\nBody {unique_id}."
            ),
        ),
    )
    namespaces = created_pages["wiki_list_namespaces"]
    assert tool_count(namespaces) >= 1
    tree0 = created_pages["wiki_list_tree"]
    assert tool_count(tree0) >= 0
    created = created_pages["wiki_create_page"]
    wiki_page_id = _require_str(created, "wiki_page_id")
    parsed = created_pages["wiki_parse_markdown"]
    assert "notice_count" in parsed
    imported = created_pages["wiki_import_markdown"]
    imported_page_id = _require_str(imported, "wiki_page_id")

    edited = await exercise(
        tool_call("wiki_get_page", wiki_page_id=wiki_page_id),
        tool_call("wiki_get_markdown", wiki_page_id=wiki_page_id),
        tool_call(
            "wiki_update_markdown",
            wiki_page_id=wiki_page_id,
            markdown=body_v2,
            create_revision=True,
        ),
        tool_call(
            "wiki_update_properties",
            wiki_page_id=wiki_page_id,
            icon="📘",
            is_full_width=True,
        ),
        tool_call("wiki_search", query=unique_id, mode="lexical"),
        tool_call(
            "wiki_create_page",
            title=f"Child {unique_id}",
            markdown=f"# Child {unique_id}",
        ),
        extra=("wiki-discovery",),
    )
    page = edited["wiki_get_page"]
    assert page.get("can_edit") is True
    md = edited["wiki_get_markdown"]
    assert unique_id in str(md.get("markdown"))
    props = edited["wiki_update_properties"]
    assert props.get("wiki_page_id") == wiki_page_id
    searched = edited["wiki_search"]
    assert isinstance(searched.get("items"), list)
    child = edited["wiki_create_page"]
    child_page_id = _require_str(child, "wiki_page_id")

    moved_pages = await exercise(
        tool_call(
            "wiki_move_page",
            wiki_page_id=child_page_id,
            parent_page_id=wiki_page_id,
        ),
        tool_call("wiki_list_tree"),
        tool_call("wiki_list_revisions", wiki_page_id=wiki_page_id),
    )
    moved = moved_pages["wiki_move_page"]
    assert moved.get("wiki_page_id") == child_page_id
    tree = moved_pages["wiki_list_tree"]
    assert tool_count(tree) >= 2
    revisions = moved_pages["wiki_list_revisions"]
    items = revisions.get("items")
    assert isinstance(items, list) and len(items) >= 1
    first_revision = items[0]
    assert isinstance(first_revision, dict)
    wiki_revision_id = first_revision.get("wiki_revision_id")
    assert isinstance(wiki_revision_id, str) and wiki_revision_id.strip()

    commented = await exercise(
        tool_call("wiki_get_revision", wiki_revision_id=wiki_revision_id),
        tool_call("wiki_restore_revision", wiki_revision_id=wiki_revision_id),
        tool_call(
            "wiki_create_comment",
            wiki_page_id=wiki_page_id,
            body_markdown=f"Comment {unique_id}",
            anchor_text="Version",
        ),
        tool_call("wiki_list_comments", wiki_page_id=wiki_page_id),
    )
    revision = commented["wiki_get_revision"]
    assert revision.get("wiki_revision_id") == wiki_revision_id
    restored_rev = commented["wiki_restore_revision"]
    assert restored_rev.get("wiki_page_id") == wiki_page_id
    created_comment = commented["wiki_create_comment"]
    wiki_comment_id = _require_str(created_comment, "wiki_comment_id")
    listed_comments = commented["wiki_list_comments"]
    assert tool_count(listed_comments) >= 1

    published = await exercise(
        tool_call(
            "wiki_resolve_comment",
            wiki_comment_id=wiki_comment_id,
            resolved=True,
        ),
        tool_call("wiki_delete_comment", wiki_comment_id=wiki_comment_id),
        tool_call("wiki_get_access", wiki_page_id=wiki_page_id),
        tool_call(
            "wiki_set_company_visible",
            wiki_page_id=wiki_page_id,
            company_visible=False,
        ),
        tool_call(
            "wiki_set_member",
            wiki_page_id=wiki_page_id,
            user_id=reader.user_id,
            relation="viewer",
        ),
        tool_call(
            "wiki_remove_member",
            wiki_page_id=wiki_page_id,
            user_id=reader.user_id,
        ),
        tool_call(
            "wiki_update_properties",
            wiki_page_id=wiki_page_id,
            is_published=True,
        ),
        tool_call(
            "wiki_rotate_public_link",
            wiki_page_id=wiki_page_id,
            enabled=True,
            permission="viewer",
        ),
        extra=("wiki-access", "team-directory"),
    )
    resolved = published["wiki_resolve_comment"]
    assert resolved.get("wiki_comment_id") == wiki_comment_id
    deleted_comment = published["wiki_delete_comment"]
    assert deleted_comment.get("deleted") is True
    access = published["wiki_get_access"]
    assert access.get("wiki_page_id") == wiki_page_id
    rotated_on = published["wiki_rotate_public_link"]
    assert rotated_on.get("enabled") is True
    public_url = rotated_on.get("url")
    assert isinstance(public_url, str) and "/wiki/s/" in public_url

    restored = await exercise(
        tool_call(
            "wiki_rotate_public_link",
            wiki_page_id=wiki_page_id,
            enabled=False,
        ),
        tool_call(
            "wiki_update_markdown",
            wiki_page_id=wiki_page_id,
            markdown=f"# {title}\n\nSee @[Entity](entity:{entity_id}).",
        ),
        tool_call(
            "wiki_list_backlinks",
            target_kind="networkle_entity",
            target_id=entity_id,
        ),
        tool_call("wiki_delete_page", wiki_page_id=imported_page_id),
        tool_call("wiki_list_deleted"),
        tool_call("wiki_restore_page", wiki_page_id=imported_page_id),
        tool_call(
            "wiki_create_page",
            title=f"Relocate {unique_id}",
            markdown=f"# Relocate {unique_id}",
        ),
        extra=("wiki-access", "wiki-discovery"),
    )
    rotated_off = restored["wiki_rotate_public_link"]
    assert rotated_off.get("enabled") is False
    backlinks = restored["wiki_list_backlinks"]
    backlink_items = backlinks.get("items")
    assert isinstance(backlink_items, list)
    assert any(item["wiki_page_id"] == wiki_page_id for item in tool_rows(backlink_items))
    deleted = restored["wiki_delete_page"]
    assert deleted.get("deleted") is True
    deleted_list = restored["wiki_list_deleted"]
    deleted_items = deleted_list.get("items")
    assert isinstance(deleted_items, list)
    assert any(item["wiki_page_id"] == imported_page_id for item in tool_rows(deleted_items))
    restored_page = restored["wiki_restore_page"]
    assert restored_page.get("wiki_page_id") == imported_page_id
    relocate = restored["wiki_create_page"]
    relocate_page_id = _require_str(relocate, "wiki_page_id")

    relocated = await exercise(
        tool_call(
            "wiki_move_page_namespace",
            wiki_page_id=relocate_page_id,
            target_namespace=other_namespace,
        ),
    )
    ns_moved = relocated["wiki_move_page_namespace"]
    assert ns_moved.get("wiki_page_id") == relocate_page_id

    missing = ALL_WIKI_TOOL_IDS - exercised
    assert not missing, f"wiki tools not exercised: {sorted(missing)}"
    assert exercised == ALL_WIKI_TOOL_IDS


@pytest.mark.asyncio
async def test_lara_wiki_page_lifecycle(
    lara_employee: LaraTurn,
    unique_id: str,
) -> None:
    title = f"Wiki page {unique_id}"
    body_md = f"# {title}\n\nBody for {unique_id}."
    result1 = await lara_employee(
        _BRANCH,
        [
            *load_skills(*_PAGE_SKILLS),
            tool_call("wiki_create_page", title=title, markdown=body_md),
            text_response("created"),
        ],
    )
    created = _ok_tool(result1, "wiki_create_page")
    wiki_page_id = _require_str(created, "wiki_page_id")

    result2 = await lara_employee(
        _BRANCH,
        [
            *load_skills(*_PAGE_SKILLS, "wiki-discovery"),
            tool_call("wiki_get_markdown", wiki_page_id=wiki_page_id),
            tool_call(
                "wiki_update_markdown",
                wiki_page_id=wiki_page_id,
                markdown=f"{body_md}\n\nUpdated.",
            ),
            tool_call("wiki_search", query=unique_id, mode="lexical"),
            tool_call("wiki_list_tree"),
            text_response("read write search"),
        ],
    )
    md = _ok_tool(result2, "wiki_get_markdown")
    assert unique_id in str(md.get("markdown"))
    _ok_tool(result2, "wiki_update_markdown")
    _ok_tool(result2, "wiki_search")
    tree = _ok_tool(result2, "wiki_list_tree")
    assert tool_count(tree) >= 1


@pytest.mark.asyncio
async def test_lara_wiki_access_public_link(
    lara_employee: LaraTurn,
    unique_id: str,
) -> None:
    result1 = await lara_employee(
        _BRANCH,
        [
            *load_skills(*_PAGE_SKILLS, "wiki-access", "team-directory"),
            tool_call(
                "wiki_create_page",
                title=f"Public {unique_id}",
                markdown=f"# Public {unique_id}",
            ),
            text_response("page ready"),
        ],
    )
    created = _ok_tool(result1, "wiki_create_page")
    wiki_page_id = _require_str(created, "wiki_page_id")

    result2 = await lara_employee(
        _BRANCH,
        [
            *load_skills(*_PAGE_SKILLS, "wiki-access"),
            tool_call("wiki_update_properties", wiki_page_id=wiki_page_id, is_published=True),
            tool_call("wiki_get_access", wiki_page_id=wiki_page_id),
            tool_call(
                "wiki_rotate_public_link",
                wiki_page_id=wiki_page_id,
                enabled=True,
                permission="viewer",
            ),
            text_response("link ready"),
        ],
    )
    access = _ok_tool(result2, "wiki_get_access")
    assert access.get("wiki_page_id") == wiki_page_id
    rotated = _ok_tool(result2, "wiki_rotate_public_link")
    assert rotated.get("enabled") is True
    url = rotated.get("url")
    assert isinstance(url, str) and "/wiki/s/" in url
