"""Обновление каталога редактора на настоящей версии графа компании."""

import json
from pathlib import Path
from shutil import copytree

import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.models.agent_skill import AgentSkill
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.services.flows_loader import FlowsLoader, load_tools_to_db
from core.types import parse_json_object
from deploy.scripts.editor_catalog import BUNDLES, SKILLS, editor_branches, sync
from tests.flows.agent_skills_harness import company_scope, seed_lara_skills


@pytest.mark.asyncio
async def test_editor_catalog_updates_verified_defaults_and_preserves_company_edits(di: FlowsDi, unique_id: str, tmp_path: Path) -> None:
    company_id = f"company_{unique_id}"
    async with company_scope(company_id, unique_id, di):
        _ = await load_tools_to_db(flow_access_service=di.flow_access_service, company_id=company_id)
        await seed_lara_skills(di, company_id)
        canonical = await FlowsLoader(BUNDLES).build_flow_bundle_config("lara")
        assert canonical and await FlowConfig.create_version(canonical)
        root = tmp_path / BUNDLES
        _ = copytree(BUNDLES / "lara", root / "lara")
        for key in SKILLS:
            relative = Path("_seed/agent_skills") / key
            _ = copytree(BUNDLES / relative, root / relative)
        for name in ("node_helper", "flows"):
            prompt = root / f"lara/prompts/{name}.md"
            _ = prompt.write_text("Installed prompt", encoding="utf-8")
        # Архивная ветка содержит и выбранные шаблоны, и авторский исходник.
        bundle = root / "lara/flow.json"
        document = parse_json_object(bundle.read_text(encoding="utf-8"))
        branches = document["branches"]
        assert isinstance(branches, dict)
        source = "async def run(args, state):\n    return args\n"
        for name in ("node_helper", "code_helper"):
            branch = branches[name]
            assert isinstance(branch, dict) and isinstance(branch["nodes"], dict)
            main = branch["nodes"]["main"]
            assert isinstance(main, dict) and isinstance(main["tools"], list)
            main["tools"].append({
                "tool_id": "archived_echo", "description": "Echo", "code": source,
                "parameters_schema": {"type": "object", "properties": {}},
            })
        archived = canonical.model_copy(deep=True)
        for key in ("stock", "networkle"):
            del branches[key]
            del archived.branches[key]
        assert archived.nodes
        assert isinstance(document["nodes"], dict)
        default_node = document["nodes"]["main"]
        assert isinstance(default_node, dict)
        roots = default_node["agent_skills"]
        assert isinstance(roots, list)
        roots.remove("business-services")
        archived.nodes["main"]["agent_skills"] = roots
        await AgentSkill.delete_by_agent_skill_id("warehouse-operations")
        _ = bundle.write_text(json.dumps(document), encoding="utf-8")
        previous = await editor_branches(tmp_path)
        assert {"flows", "node_helper", "code_helper"} <= previous.keys()
        archived.branches.update(previous)
        for name in ("node_helper", "code_helper"):
            nodes = archived.branches[name].nodes
            assert nodes
            tools = nodes["main"]["tools"]
            assert isinstance(tools, list)
            tool = tools[-1]
            assert isinstance(tool, dict) and tool["code"] == source
            tool["code"] = source.removesuffix("\n")
            tool["tools"] = []
        archived.name = "Company assistant"
        assert await FlowConfig.create_version(archived, base_version=canonical.version)
        skill = await AgentSkill.require_by_agent_skill_id("code-node")
        markdown = root / "_seed/agent_skills/code-node/SKILL.md"
        _ = markdown.write_text(markdown.read_text(encoding="utf-8").replace(skill.body_markdown, "Local policy"), encoding="utf-8")
        skill.references[0].file_id = f"missing_{unique_id}"
        skill.references[0].checksum = None
        skill.body_markdown = "Local policy"
        _ = await skill.save()
        assert await sync(di, [tmp_path], company_id, False) == 3
        untouched = await FlowConfig.current_for_flow("lara")
        assert untouched and untouched.version == archived.version
        assert await sync(di, [tmp_path], company_id, True) == 3
        assert await sync(di, [tmp_path], company_id, True) == 0
        actual = await FlowConfig.current_for_flow("lara")
        assert actual and actual.branches == canonical.branches and actual.name == archived.name
        assert actual.nodes == canonical.nodes
        assert await AgentSkill.require_by_agent_skill_id("warehouse-operations")
        editor = await AgentSkill.require_by_agent_skill_id("flows-editor")
        original = editor.tool_refs[0].code
        assert original
        editor.tool_refs[0].code = source
        _ = await editor.save()
        with pytest.raises(ValueError, match="Company-specific skill flows-editor"):
            _ = await sync(di, [tmp_path], company_id, True)
        protected = await AgentSkill.require_by_agent_skill_id("flows-editor")
        assert protected.tool_refs[0].code == source
        assert protected.tool_refs[0].tool_id == editor.tool_refs[0].tool_id
        protected.tool_refs[0].code = original
        _ = await protected.save()
        custom = await AgentSkill.require_by_agent_skill_id("code-node")
        restored = custom.references[0].file_id
        assert restored and await di.files_service.get_optional(restored)
        custom.body_markdown = "Private instructions"
        _ = await custom.save()
        with pytest.raises(ValueError, match="Company-specific skill"):
            _ = await sync(di, [tmp_path], company_id, True)
        assert (await AgentSkill.require_by_agent_skill_id("code-node")).body_markdown == custom.body_markdown
        assert actual.nodes
        actual.nodes["main"]["agent_skills"] = ["flows-code"]
        assert await FlowConfig.create_version(actual, base_version=actual.version)
        with pytest.raises(ValueError, match="Company-specific Lara skill roots"):
            _ = await sync(di, [tmp_path], company_id, True)
