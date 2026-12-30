"""Lara Documents E2E: MockLLM loads skills and exercises Documents employee tools via run_flow."""

from __future__ import annotations

import json

import pytest

from core.files.create_spec import FileCreateSpec
from tests.fixtures.auth import Principal
from tests.flows.agent_skills_harness import (
    LaraTurn,
    load_skills,
    text_response,
    tool_call,
    tool_json,
    tool_rows,
)
from tests.flows.fixtures.tools import captured_tool_names

pytestmark = [pytest.mark.usefixtures("app", "flows_service"), pytest.mark.timeout(180, func_only=True)]

_BRANCH = "documents"


@pytest.mark.asyncio
async def test_lara_recovers_from_wrong_skill_reference_and_reads_csv(
    lara_as_owner: LaraTurn, mock_llm_capture,
) -> None:
    with lara_as_owner.context():
        record = await lara_as_owner.di.files_service.create(
            FileCreateSpec.model_validate({
                "source_kind": "platform_auxiliary", "source_ref": {},
                "retention": {"kind": "platform_default"}, "post_create": {"is_public": False},
            }),
            b"item,count\nblueberry,129\n", original_name="report.csv", content_type="text/csv",
        )
    done = await lara_as_owner(_BRANCH, [
        tool_call("read_agent_skill_reference", agent_skill_id="desktop-workspace",
                  file_id=record.file_id, original_name=record.original_name),
        *load_skills("documents-platform", "documents-catalog"),
        tool_call("read_file", refs=[{"file_id": record.file_id}]),
        text_response("CSV read"),
    ])
    failure, = done.execution_exceptions
    assert failure.tool_name == "read_agent_skill_reference"
    assert "not loaded" in failure.message
    calls = await mock_llm_capture()
    observed = json.dumps(calls[1]["messages"], ensure_ascii=False)
    assert failure.tool_call_id and failure.tool_call_id in observed
    assert "not loaded" in observed and "read_file" in observed
    assert "read_file" in captured_tool_names(calls[3])
    assert "blueberry" in str(done.tool_results["read_file"])
    assert "129" in str(calls[-1]["messages"])
    assert done.response == "CSV read"


@pytest.mark.asyncio
async def test_lara_documents_unlock_skills(
    lara_employee: LaraTurn,
    mock_llm_capture,
) -> None:
    await lara_employee(
        _BRANCH,
        [
            *load_skills(
                "documents-platform",
                "documents-catalog",
                "document-workspace",
                "diagrams-viz",
                "knowledge-rag",
            ),
            text_response("documents skills ready"),
        ]
    )
    calls = await mock_llm_capture()
    assert "documents_list_catalog" not in captured_tool_names(calls[0])
    unlocked = set().union(*(captured_tool_names(call) for call in calls))
    for tool_name in (
        "documents_list_catalog",
        "documents_create_empty",
        "documents_create_catalog",
        "documents_rotate_public_link",
        "create_viz",
        "rag_search",
    ):
        assert tool_name in unlocked


@pytest.mark.asyncio
async def test_lara_documents_lifecycle(
    lara_employee: LaraTurn,
    unique_id: str,
) -> None:
    folder_a = f"folder-a-{unique_id}"
    folder_b = f"folder-b-{unique_id}"
    result1 = await lara_employee(
        _BRANCH,
        [
            *load_skills("documents-platform", "documents-catalog", "document-workspace"),
            tool_call(
                "documents_create_catalog",
                company_visible=False,
                title=folder_a,
            ),
            tool_call(
                "documents_create_catalog",
                company_visible=False,
                title=folder_b,
            ),
            text_response("catalogs ready"),
        ]
    )
    assert "documents_create_catalog" in result1.tool_results, result1.tool_results
    # last create overwrites tool_results key — list catalogs to get both
    listed = await lara_employee(
        _BRANCH,
        [
            *load_skills("documents-platform", "documents-catalog"),
            tool_call("documents_list_catalog"),
            text_response("listed"),
        ]
    )
    roots = tool_json(listed.tool_results["documents_list_catalog"])
    catalogs = roots["catalogs"]
    assert isinstance(catalogs, list)
    by_title = {
        item["title"]: item["catalog_id"]
        for item in catalogs
        if isinstance(item, dict) and isinstance(item.get("title"), str)
    }
    catalog_a = by_title[folder_a]
    catalog_b = by_title[folder_b]
    assert isinstance(catalog_a, str) and isinstance(catalog_b, str)

    result2 = await lara_employee(
        _BRANCH,
        [
            *load_skills("documents-platform", "document-workspace", "documents-catalog"),
            tool_call(
                "documents_create_empty",
                title=f"doc-{unique_id}",
                document_type="word",
                catalog_id=catalog_a,
            ),
            text_response("created"),
        ]
    )
    created = tool_json(result2.tool_results["documents_create_empty"])
    file_id = created["file_id"]
    assert isinstance(file_id, str)

    result3 = await lara_employee(
        _BRANCH,
        [
            *load_skills("documents-platform", "document-workspace", "documents-catalog"),
            tool_call("documents_rename", file_id=file_id, title=f"renamed-{unique_id}"),
            tool_call("documents_move", file_id=file_id, catalog_id=catalog_b),
            tool_call(
                "documents_copy",
                file_id=file_id,
                catalog_id=catalog_a,
                title=f"copy-{unique_id}",
            ),
            tool_call("documents_get_link", file_id=file_id, kind="editor"),
            text_response("lifecycle mid"),
        ]
    )
    renamed = tool_json(result3.tool_results["documents_rename"])
    assert renamed.get("title") == f"renamed-{unique_id}"
    moved = tool_json(result3.tool_results["documents_move"])
    assert moved.get("catalog_id") == catalog_b
    copied = tool_json(result3.tool_results["documents_copy"])
    copy_id = copied["file_id"]
    assert isinstance(copy_id, str) and copy_id != file_id
    link = tool_json(result3.tool_results["documents_get_link"])
    assert link.get("kind") == "editor"
    assert isinstance(link.get("url"), str) and "/documents/edit/" in str(link["url"])

    result4 = await lara_employee(
        _BRANCH,
        [
            *load_skills("documents-platform", "document-workspace"),
            tool_call("documents_delete", file_id=copy_id),
            tool_call("documents_list_deleted"),
            tool_call("documents_restore", file_id=copy_id),
            tool_call("documents_delete", file_id=copy_id),
            tool_call("documents_permanent_delete", file_id=copy_id),
            text_response("trash done"),
        ]
    )
    permanent = tool_json(result4.tool_results["documents_permanent_delete"])
    assert permanent.get("permanently_deleted") is True


@pytest.mark.asyncio
async def test_lara_documents_catalog_access_and_rag_status(
    lara_employee: LaraTurn,
    lara_workspace: Principal,
    unique_id: str,
) -> None:
    result1 = await lara_employee(
        _BRANCH,
        [
            *load_skills("documents-platform", "documents-catalog", "team-directory"),
            tool_call(
                "documents_create_catalog",
                company_visible=False,
                title=f"acl-{unique_id}",
            ),
            text_response("catalog"),
        ]
    )
    assert "documents_create_catalog" in result1.tool_results, result1.tool_results
    catalog = tool_json(result1.tool_results["documents_create_catalog"])
    catalog_id = catalog["catalog_id"]
    assert isinstance(catalog_id, str)

    result2 = await lara_employee(
        _BRANCH,
        [
            *load_skills("documents-platform", "documents-catalog", "team-directory"),
            tool_call(
                "documents_update_catalog",
                catalog_id=catalog_id,
                title=f"acl-renamed-{unique_id}",
            ),
            tool_call(
                "documents_add_catalog_member",
                catalog_id=catalog_id,
                user_id=lara_workspace.user_id,
            ),
            tool_call("documents_list_catalog_members", catalog_id=catalog_id),
            tool_call(
                "documents_get_access",
                resource_kind="catalog",
                resource_id=catalog_id,
            ),
            text_response("members done"),
        ]
    )
    updated = tool_json(result2.tool_results["documents_update_catalog"])
    assert updated.get("title") == f"acl-renamed-{unique_id}"
    members = tool_json(result2.tool_results["documents_list_catalog_members"])
    assert any(item["user_id"] == lara_workspace.user_id for item in tool_rows(members["items"]))
    _ = tool_json(result2.tool_results["documents_get_access"])

    result3 = await lara_employee(
        _BRANCH,
        [
            *load_skills("documents-platform", "documents-catalog"),
            tool_call(
                "documents_patch_access",
                resource_kind="catalog",
                resource_id=catalog_id,
                link_enabled=True,
                link_permission="viewer",
            ),
            tool_call(
                "documents_rotate_public_link",
                resource_kind="catalog",
                resource_id=catalog_id,
            ),
            tool_call("documents_catalog_rag_status", catalog_id=catalog_id),
            text_response("acl done"),
        ]
    )
    rotated = tool_json(result3.tool_results["documents_rotate_public_link"])
    public_url = rotated.get("public_url")
    assert isinstance(public_url, str) and "/documents/p/" in public_url
    rag_status = tool_json(result3.tool_results["documents_catalog_rag_status"])
    assert rag_status.get("enabled") is False
