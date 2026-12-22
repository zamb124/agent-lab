"""Обновление каталога редактора на настоящей версии графа компании."""

import json
from pathlib import Path
from shutil import copytree

import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.models.agent_skill import AgentSkill
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.services.flows_loader import FlowsLoader, load_tools_to_db
from deploy.scripts.editor_catalog import BUNDLES, SKILLS, editor_branches, sync
from tests.flows.agent_skills_harness import company_scope, seed_lara_skills


@pytest.mark.asyncio
async def test_editor_catalog_tracks_stock_only(di: FlowsDi, unique_id: str, tmp_path: Path) -> None:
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
        prompt = root / "lara/prompts/node_helper.md"
        _ = prompt.write_text("Installed prompt", encoding="utf-8")
        # Старая версия содержит авторский inline-инструмент. Встроенный ask_user
        # всегда хранится как контракт без исполняемого кода.
        bundle = root / "lara/flow.json"
        document = json.loads(bundle.read_bytes())
        source = "async def run(args, state):\n    return args\n"
        for name in ("node_helper", "code_helper"):
            document["branches"][name]["nodes"]["main"]["tools"].append({
                "tool_id": "archived_echo", "description": "Echo", "code": source,
                "parameters_schema": {"type": "object", "properties": {}},
            })
        _ = bundle.write_text(json.dumps(document), encoding="utf-8")
        archived = canonical.model_copy(deep=True)
        archived.branches.update(await editor_branches(tmp_path))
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
        assert await sync(di, [tmp_path], company_id, False) == 2
        untouched = await FlowConfig.current_for_flow("lara")
        assert untouched and untouched.version == archived.version
        assert await sync(di, [tmp_path], company_id, True) == 2
        assert await sync(di, [tmp_path], company_id, True) == 0
        actual = await FlowConfig.current_for_flow("lara")
        assert actual and actual.branches == canonical.branches and actual.name == archived.name
        custom = await AgentSkill.require_by_agent_skill_id("code-node")
        restored = custom.references[0].file_id
        assert restored and await di.files_service.get_optional(restored)
        custom.body_markdown = "Private instructions"
        _ = await custom.save()
        with pytest.raises(ValueError, match="Company-specific skill"):
            _ = await sync(di, [tmp_path], company_id, True)
        assert (await AgentSkill.require_by_agent_skill_id("code-node")).body_markdown == custom.body_markdown
