"""Тесты Agent Skills: model, service, API, runtime host."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from apps.flows.src.models.agent_skill import (
    AgentSkill,
    AgentSkillUpdatePayload,
    parse_skill_md,
)
from apps.flows.src.models.tool_reference import ToolReference
from apps.flows.src.runtime.agent_skill_runtime import (
    AgentSkillRuntimeHost,
    agent_skill_runtime_host_scope,
)
from apps.flows.src.services.platform_assistant_skills import PLATFORM_ASSISTANT_SEED_SKILL_IDS
from core.files.create_spec import FileCreateSpec
from core.files.file_ref import FileRef
from core.ui_document.document import FlowUISkillActivity
from tests.flows._flow_ui import conversation_blocks
from tests.flows.agent_skills_harness import (
    call_skill_tool,
    company_scope,
    load_skill,
    skill_execution,
)


def test_parse_skill_md_frontmatter_and_body() -> None:
    markdown = """---
name: review-pr
description: Review pull requests with a checklist
allowed-tools: calculator finish
activation: explicit
---

# Review PR

1. Read the diff
2. Leave comments
"""
    skill = parse_skill_md(markdown)
    assert skill.agent_skill_id == "review-pr"
    assert skill.name == "review-pr"
    assert "checklist" in skill.description
    assert "Read the diff" in skill.body_markdown
    assert [ref.tool_id for ref in skill.tool_refs] == ["calculator", "finish"]
    assert "activation" not in skill.model_dump()


def test_stored_agent_skill_rejects_obsolete_activation() -> None:
    raw = {
        "agent_skill_id": "invalid-skill",
        "name": "invalid-skill",
        "description": "Stored row with activation",
        "body_markdown": "## Body",
        "tool_refs": [],
        "depends_on": [],
        "references": [],
        "assets": [],
        "activation": "auto",
    }
    with pytest.raises(ValidationError):
        _ = AgentSkill.model_validate(raw)


def test_parse_skill_md_rejects_missing_frontmatter() -> None:
    with pytest.raises(ValueError, match="frontmatter"):
        parse_skill_md("# Just a body\n")


@pytest.mark.asyncio
async def test_agent_skill_crud(di, unique_id: str) -> None:
    skill_id = f"skill-crud-{unique_id}"
    async with company_scope(f"company_{unique_id}", unique_id, di=di):
        created = await AgentSkill.create(
            AgentSkill(
                agent_skill_id=skill_id,
                name=skill_id,
                description="CRUD skill for tests",
                body_markdown="## Body\n\nDo the thing.",
                tool_refs=[
                    ToolReference(
                        tool_id="calculator",
                        description="calc",
                        parameters_schema={
                            "type": "object",
                            "properties": {},
                            "additionalProperties": False,
                        },
                    )
                ],
            )
        )
        assert created.agent_skill_id == skill_id
        loaded = await AgentSkill.require_by_agent_skill_id(skill_id)
        assert loaded.body_markdown.startswith("## Body")
        index = await AgentSkill.resolve_index([skill_id])
        assert len(index) == 1
        assert index[0].agent_skill_id == skill_id
        await AgentSkill.delete_by_agent_skill_id(skill_id)
        with pytest.raises(LookupError):
            await AgentSkill.require_by_agent_skill_id(skill_id)


@pytest.mark.asyncio
async def test_agent_skill_import_md_persists(di, unique_id: str) -> None:
    skill_id = f"skill-import-{unique_id}"
    markdown = f"""---
name: {skill_id}
description: Imported skill for {unique_id}
allowed-tools: calculator
---

Imported body for {unique_id}
"""
    async with company_scope(f"company_{unique_id}", unique_id, di=di):
        imported = await AgentSkill.create(parse_skill_md(markdown))
        assert imported.agent_skill_id == skill_id
        assert imported.tool_refs[0].tool_id == "calculator"
        await AgentSkill.delete_by_agent_skill_id(skill_id)


@pytest.mark.asyncio
async def test_agent_skills_api_crud(client, unique_id: str) -> None:
    skill_id = f"skill-api-{unique_id}"
    create_resp = await client.post(
        "/flows/api/v1/agent-skills",
        json={
            "agent_skill_id": skill_id,
            "name": skill_id,
            "description": "API skill",
            "body_markdown": "API body",
            "tool_refs": [],
            "depends_on": [],
            "references": [],
            "assets": [],
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    body = create_resp.json()
    assert body["agent_skill_id"] == skill_id
    assert "activation" not in body

    get_resp = await client.get(f"/flows/api/v1/agent-skills/{skill_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["body_markdown"] == "API body"

    list_resp = await client.get("/flows/api/v1/agent-skills", params={"limit": 200})
    assert list_resp.status_code == 200
    ids = {item["agent_skill_id"] for item in list_resp.json()["items"]}
    assert skill_id in ids

    delete_resp = await client.delete(f"/flows/api/v1/agent-skills/{skill_id}")
    assert delete_resp.status_code == 200
    assert delete_resp.json() == {"status": "deleted", "agent_skill_id": skill_id}


@pytest.mark.asyncio
async def test_agent_skills_api_import(client, unique_id: str) -> None:
    skill_id = f"skill-api-import-{unique_id}"
    markdown = f"""---
name: {skill_id}
description: Import via API
allowed-tools: calculator
---

Body via import API
"""
    preview = await client.post(
        "/flows/api/v1/agent-skills/import",
        json={"markdown": markdown, "persist": False},
    )
    assert preview.status_code == 201, preview.text
    refs = preview.json()["tool_refs"]
    assert 'tools.call("calculator"' in refs[0]["code"]
    resp = await client.post(
        "/flows/api/v1/agent-skills/import",
        json={"markdown": markdown, "persist": True},
    )
    assert resp.json()["tool_refs"] == refs
    assert resp.status_code == 201, resp.text
    assert resp.json()["agent_skill_id"] == skill_id
    delete_resp = await client.delete(f"/flows/api/v1/agent-skills/{skill_id}")
    assert delete_resp.status_code == 200
    assert delete_resp.json() == {"status": "deleted", "agent_skill_id": skill_id}


@pytest.mark.asyncio
async def test_agent_skills_api_ensure_seed_idempotent(client, unique_id: str) -> None:
    _ = unique_id
    expected_seed_count = len(PLATFORM_ASSISTANT_SEED_SKILL_IDS)
    first = await client.post("/flows/api/v1/agent-skills/ensure-seed", json={})
    assert first.status_code == 200, first.text
    assert first.json()["seeded"] == expected_seed_count

    second = await client.post("/flows/api/v1/agent-skills/ensure-seed", json={})
    assert second.status_code == 200, second.text
    assert second.json()["seeded"] == expected_seed_count

    list_resp = await client.get("/flows/api/v1/agent-skills", params={"limit": 200})
    assert list_resp.status_code == 200, list_resp.text
    ids = {item["agent_skill_id"] for item in list_resp.json()["items"]}
    assert "document-workspace" in ids
    assert "documents-catalog" in ids
    assert "docx-templates" in ids
    assert "work-tracking" in ids


@pytest.mark.asyncio
async def test_load_agent_skill_tool_injects_body_and_tools(
    di,
    unique_id: str,
) -> None:
    root_id = f"skill-root-{unique_id}"
    dep_id = f"skill-dep-{unique_id}"
    async with skill_execution(di, unique_id) as state:
        await AgentSkill.create(
            AgentSkill(
                agent_skill_id=dep_id,
                name=dep_id,
                description="Dependency skill",
                body_markdown="Dep body",
            )
        )
        await AgentSkill.create(
            AgentSkill(
                agent_skill_id=root_id,
                name=root_id,
                description="Root skill",
                body_markdown="Root body with procedure",
                tool_refs=[
                    ToolReference(
                        tool_id="calculator",
                        description="calc",
                        parameters_schema={
                            "type": "object",
                            "properties": {},
                            "additionalProperties": False,
                        },
                    )
                ],
                depends_on=[dep_id],
            )
        )
        host = AgentSkillRuntimeHost(
            attached_ids=frozenset({root_id}),
            index_entries=tuple(await AgentSkill.resolve_index([root_id])),
        )
        host.ensure_index_block()
        assert any(b.stable_key == "agent_skills.index" for b in host.context_blocks)

        with agent_skill_runtime_host_scope(host):
            result = await load_skill(di, state, root_id)

        assert result["success"] is True
        assert result["already_loaded"] is False
        assert result["tools_unlocked"] == ["calculator"]
        assert any(b.stable_key == f"agent_skills.body.{root_id}" for b in host.context_blocks)
        assert len(host.pending_tool_refs) == 1
        assert host.pending_tool_refs[0].tool_id == "calculator"
        loaded = conversation_blocks(state, block_type="skill_activity")
        assert len(loaded) == 1
        assert isinstance(loaded[0], FlowUISkillActivity)
        assert loaded[0].agent_skill_id == root_id
        assert loaded[0].title == root_id
        assert loaded[0].status == "loaded"

        with agent_skill_runtime_host_scope(host):
            dep_result = await load_skill(di, state, dep_id)
        assert dep_result["depth"] == 1
        loaded = conversation_blocks(state, block_type="skill_activity")
        assert [
            block.agent_skill_id for block in loaded if isinstance(block, FlowUISkillActivity)
        ] == [root_id, dep_id]

        with agent_skill_runtime_host_scope(host):
            reload = await load_skill(di, state, root_id)
        assert reload["already_loaded"] is True
        assert len(conversation_blocks(state, block_type="skill_activity")) == 2

        foreign_id = f"skill-foreign-{unique_id}"
        await AgentSkill.create(
            AgentSkill(
                agent_skill_id=foreign_id,
                name=foreign_id,
                description="Not attached",
                body_markdown="Foreign",
            )
        )
        with agent_skill_runtime_host_scope(host):
            with pytest.raises(ValueError, match="not attached"):
                await load_skill(di, state, foreign_id)

        await AgentSkill.delete_by_agent_skill_id(root_id)
        await AgentSkill.delete_by_agent_skill_id(dep_id)
        await AgentSkill.delete_by_agent_skill_id(foreign_id)


@pytest.mark.asyncio
async def test_depends_on_arbitrary_depth_and_cycles(di, unique_id: str) -> None:
    a_id = f"skill-a-{unique_id}"
    b_id = f"skill-b-{unique_id}"
    c_id = f"skill-c-{unique_id}"
    d_id = f"skill-d-{unique_id}"
    async with skill_execution(di, unique_id) as state:
        await AgentSkill.create(
            AgentSkill(
                agent_skill_id=d_id,
                name=d_id,
                description="D",
                body_markdown="D body",
            )
        )
        await AgentSkill.create(
            AgentSkill(
                agent_skill_id=c_id,
                name=c_id,
                description="C",
                body_markdown="C body",
                depends_on=[d_id],
            )
        )
        await AgentSkill.create(
            AgentSkill(
                agent_skill_id=b_id,
                name=b_id,
                description="B",
                body_markdown="B body",
                depends_on=[c_id],
            )
        )
        await AgentSkill.create(
            AgentSkill(
                agent_skill_id=a_id,
                name=a_id,
                description="A",
                body_markdown="A body",
                depends_on=[b_id],
            )
        )
        await AgentSkill.update(
            AgentSkillUpdatePayload(
                agent_skill_id=b_id,
                name=b_id,
                description="B",
                body_markdown="B body",
                depends_on=[c_id, a_id],
            ),
        )
        host = AgentSkillRuntimeHost(
            attached_ids=frozenset({a_id}),
            index_entries=tuple(await AgentSkill.resolve_index([a_id])),
        )
        with agent_skill_runtime_host_scope(host):
            a_result = await load_skill(di, state, a_id)
            b_result = await load_skill(di, state, b_id)
            c_result = await load_skill(di, state, c_id)
            d_result = await load_skill(di, state, d_id)
            cycle_a = await load_skill(di, state, a_id)

        assert a_result["depth"] == 0
        assert b_result["depth"] == 1
        assert c_result["depth"] == 2
        assert d_result["depth"] == 3
        assert cycle_a["already_loaded"] is True
        assert cycle_a["depth"] == 0

        await AgentSkill.delete_by_agent_skill_id(a_id)
        await AgentSkill.delete_by_agent_skill_id(b_id)
        await AgentSkill.delete_by_agent_skill_id(c_id)
        await AgentSkill.delete_by_agent_skill_id(d_id)


def test_agent_skill_model_rejects_self_dependency() -> None:
    with pytest.raises(ValueError, match="depend on itself"):
        AgentSkill(
            agent_skill_id="self-skill",
            name="self-skill",
            description="x",
            body_markdown="body",
            depends_on=["self-skill"],
        )


@pytest.mark.asyncio
async def test_read_agent_skill_reference_returns_utf8(
    di,
    unique_id: str,
) -> None:
    skill_id = f"skill-ref-{unique_id}"
    content = f"reference body {unique_id}"
    async with skill_execution(di, unique_id) as state:
        record = await di.files_service.create(
            FileCreateSpec.model_validate(
                {
                    "source_kind": "platform_auxiliary",
                    "source_ref": {},
                    "retention": {"kind": "platform_default"},
                    "post_create": {"is_public": True},
                }
            ),
            content.encode("utf-8"),
            original_name=f"skill-ref-{unique_id}.md",
            content_type="text/markdown",
        )
        await AgentSkill.create(
            AgentSkill(
                agent_skill_id=skill_id,
                name=skill_id,
                description="Skill with reference file",
                body_markdown="Body",
                references=[
                    FileRef(
                        file_id=record.file_id,
                        original_name=record.original_name,
                        url=record.url,
                        content_type=record.content_type,
                        file_size=record.file_size,
                    )
                ],
            )
        )
        host = AgentSkillRuntimeHost(
            attached_ids=frozenset({skill_id}),
            index_entries=tuple(await AgentSkill.resolve_index([skill_id])),
        )
        with agent_skill_runtime_host_scope(host):
            await load_skill(di, state, skill_id)
            result = await call_skill_tool(
                di, "read_agent_skill_reference",
                {
                    "agent_skill_id": skill_id,
                    "file_id": record.file_id,
                },
                state,
            )
        assert result["success"] is True
        assert result["content"] == content
        assert result["original_name"] == record.original_name
        await AgentSkill.delete_by_agent_skill_id(skill_id)


@pytest.mark.asyncio
async def test_agent_skills_company_isolation_http(
    client,
    unique_id: str,
    di,
) -> None:
    """Skill компании A не виден HTTP-клиенту компании system."""
    company_a = f"company_skill_iso_a_{unique_id}"
    skill_id = f"iso-http-{unique_id}"

    async with company_scope(company_a, unique_id, di=di):
        await AgentSkill.create(
            AgentSkill(
                agent_skill_id=skill_id,
                name=skill_id,
                description="iso a",
                body_markdown="# A",
            )
        )

    missing = await client.get(f"/flows/api/v1/agent-skills/{skill_id}")
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_agent_skills_live_catalog_update_http(client, unique_id: str) -> None:
    """PUT skill меняет body — GET отражает live catalog."""
    skill_id = f"live-http-{unique_id}"
    calc_ref = {
        "tool_id": "calculator",
        "description": "calc",
        "parameters_schema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    }
    create_file_ref = {
        "tool_id": "create_file",
        "description": "create file",
        "parameters_schema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    }

    created = await client.post(
        "/flows/api/v1/agent-skills",
        json={
            "agent_skill_id": skill_id,
            "name": skill_id,
            "description": "v1",
            "body_markdown": "# body-v1",
            "tool_refs": [calc_ref],
            "depends_on": [],
            "references": [],
            "assets": [],
        },
    )
    assert created.status_code == 201, created.text

    updated = await client.put(
        f"/flows/api/v1/agent-skills/{skill_id}",
        json={
            "name": skill_id,
            "description": "v2",
            "body_markdown": "# body-v2",
            "tool_refs": [calc_ref, create_file_ref],
            "depends_on": [],
            "references": [],
            "assets": [],
        },
    )
    assert updated.status_code == 200, updated.text
    payload = updated.json()
    assert payload["description"] == "v2"
    assert payload["body_markdown"] == "# body-v2"
    assert [ref["tool_id"] for ref in payload["tool_refs"]] == [
        "calculator",
        "create_file",
    ]

    fetched = await client.get(f"/flows/api/v1/agent-skills/{skill_id}")
    assert fetched.status_code == 200
    assert fetched.json()["body_markdown"] == "# body-v2"
    assert [ref["tool_id"] for ref in fetched.json()["tool_refs"]] == [
        "calculator",
        "create_file",
    ]

    await client.delete(f"/flows/api/v1/agent-skills/{skill_id}")


@pytest.mark.asyncio
async def test_agent_skills_unknown_tool_ref_rejected(client, unique_id: str) -> None:
    skill_id = f"bad-tool-{unique_id}"
    response = await client.post(
        "/flows/api/v1/agent-skills",
        json={
            "agent_skill_id": skill_id,
            "name": skill_id,
            "description": "bad",
            "body_markdown": "# x",
            "tool_refs": [
                {
                    "tool_id": "definitely_not_a_builtin_tool_xyz",
                    "description": "missing",
                    "parameters_schema": {
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                }
            ],
            "depends_on": [],
            "references": [],
            "assets": [],
        },
    )
    assert response.status_code == 400
    detail = response.text.lower()
    assert "tool" in detail or "не найден" in detail or "not found" in detail or "unknown" in detail
