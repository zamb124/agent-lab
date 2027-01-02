"""Синхронизация штатных веток и навыков редактора. Запуск через sync-editor-catalog.sh."""

import asyncio
import hashlib
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

from apps.flows.config import FlowSettings
from apps.flows.di import FlowsDi
from apps.flows.src.models.agent_skill import AgentSkill
from apps.flows.src.models.flow_config import BranchConfig, FlowConfig
from apps.flows.src.services.flows_loader import FlowsLoader, read_bundle_flow_config
from apps.flows.src.services.platform_assistant_skills import (
    LARA_PLATFORM_SKILL_ROOTS,
    PLATFORM_ASSISTANT_SEED_SKILL_IDS,
    install_platform_skill,
    read_platform_skill,
)
from core.app.factory import prepare_service_settings
from core.context import reset_context, set_context
from core.di.kit import ProcessIdentity
from core.di.process import open_di
from core.models.context_models import Context
from core.models.i18n_models import Language
from core.models.identity_models import Company, User
from core.types import JsonArray, require_json_array, require_json_object

BUNDLES = Path("apps/flows/bundles")
SKILLS = ("code-node", "flows-node-edit", "flows-editor", "flows-platform", "llm-node-config")


async def editor_branches(root: Path) -> dict[str, BranchConfig]:
    loader = FlowsLoader(root / BUNDLES, registry_path=Path("apps/flows/registry.yaml"))
    return await loader.build_bundle_branches("lara", suffix="_helper", names=("flows", "stock", "networkle"))


def skill_roots(root: Path) -> JsonArray:
    raw = read_bundle_flow_config(root / BUNDLES / "lara/flow.json")
    nodes = require_json_object(raw["nodes"], "nodes")
    main = require_json_object(nodes["main"], "main")
    return require_json_array(main["agent_skills"], "agent_skills")


def normalized(branch: BranchConfig) -> BranchConfig:
    copy = branch.model_copy(deep=True)
    if copy.nodes and "main" in copy.nodes:
        main = copy.nodes["main"]
        prompt = main.get("prompt")
        if isinstance(prompt, str):
            main["prompt"] = prompt.strip()
        tools = main.get("tools")
        if not isinstance(tools, list):
            return copy
        for tool in tools:
            if not isinstance(tool, dict):
                continue
            if tool.get("tools") == []:
                del tool["tools"]
            code = tool.get("code")
            if isinstance(code, str):
                tool["code"] = code.removesuffix("\n")
    return copy


async def editor_skill(root: Path, key: str) -> tuple[AgentSkill, dict[str, tuple[int, str]]]:
    directory = root / BUNDLES / "_seed/agent_skills" / key
    skill = read_platform_skill(directory)
    # Compare complete programs using the same snapshot boundary as AgentSkill.pre_save.
    _ = await AgentSkill.resolve_tool_refs(skill.tool_refs)
    return skill, {
        path.name: (path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest())
        for path in (directory / "references").glob("*.md")
    }


async def sync(di: FlowsDi, roots: list[Path], company_id: str, apply: bool) -> int:
    flow = await FlowConfig.current_for_flow("lara")
    if flow is None or flow.source != "file":
        return 0
    target = await editor_branches(Path.cwd())
    originals = [await editor_branches(root) for root in roots]
    updated = dict(flow.branches)
    for key in set(target).union(*originals):
        current = updated.get(key)
        if current and not any(
            key in catalog and normalized(current) == normalized(catalog[key])
            for catalog in [target, *originals]
        ):
            raise ValueError(f"Company-specific branch {key}")
        if key in target:
            updated[key] = target[key]
        else:
            _ = updated.pop(key, None)
    if not flow.nodes or "main" not in flow.nodes:
        raise ValueError("Missing Lara main node")
    main = flow.nodes["main"]
    current_roots = main.get("agent_skills")
    desired_roots: JsonArray = [*LARA_PLATFORM_SKILL_ROOTS]
    if skill_roots(Path.cwd()) != desired_roots:
        raise ValueError("Bundled Lara skill roots do not match the platform catalog")
    if current_roots != desired_roots and not any(current_roots == skill_roots(root) for root in roots):
        raise ValueError("Company-specific Lara skill roots")
    nodes = {**flow.nodes, "main": {**main, "agent_skills": desired_roots}}
    changed = updated != flow.branches or nodes != flow.nodes
    changes = int(changed)
    async with AgentSkill.seed_catalog(company_id, PLATFORM_ASSISTANT_SEED_SKILL_IDS) as skills:
        for key in PLATFORM_ASSISTANT_SEED_SKILL_IDS:
            installed = skills.get(key)
            if installed is None:
                changes += 1
                if apply:
                    await install_platform_skill(di.files_service, key, None)
                continue
            if key not in SKILLS:
                continue
            refs: dict[str, tuple[int, str]] = {}
            missing: dict[str, tuple[int, str | None]] = {}
            for ref in installed.references:
                if not ref.file_id or not ref.original_name:
                    raise ValueError(f"Invalid reference in {key}")
                if ref.original_name in refs or ref.original_name in missing:
                    raise ValueError(f"Duplicate reference in {key}")
                record = await di.files_service.get_optional(ref.file_id)
                if record is None:
                    missing[ref.original_name] = ref.file_size, ref.checksum
                    continue
                if not record.checksum:
                    raise ValueError(f"Missing checksum in {key}")
                refs[ref.original_name] = record.file_size, record.checksum
            current_skill = installed.model_copy(update={"references": []})
            desired, files = await editor_skill(Path.cwd(), key)
            if not missing and current_skill == desired and refs == files:
                continue
            # Восстанавливаем отсутствующий файл только из той же поставки, что и весь навык.
            for root in [Path.cwd(), *roots]:
                skill, manifest = (desired, files) if root == Path.cwd() else await editor_skill(root, key)
                if (
                    current_skill == skill
                    and refs.keys() | missing.keys() == manifest.keys()
                    and refs.items() <= manifest.items()
                    and all(
                        size == manifest[name][0] and (digest is None or digest == manifest[name][1])
                        for name, (size, digest) in missing.items()
                    )
                ):
                    break
            else:
                raise ValueError(f"Company-specific skill {key}")
            changes += 1
            if apply:
                await install_platform_skill(di.files_service, key, installed)
        if apply and changed:
            revision = flow.model_copy(update={"branches": updated, "nodes": nodes})
            _ = await FlowConfig.create_version(revision, base_version=flow.version)
    return changes


async def main(roots: list[Path], apply: bool) -> None:
    settings, _, segment = prepare_service_settings("flows", FlowSettings, documentation_gateway_prefix=None)
    async with open_di(
        FlowsDi, settings=settings, database="flows_url",
        identity=ProcessIdentity(service_name="flows", files_route_segment=segment),
    ) as di:
        companies = await FlowConfig.list_distinct_current_company_ids_by_company_id_asc()
        pending = 0
        for write in ([False, True, False] if apply else [False]):
            pending = 0
            for company_id in companies:
                token = set_context(Context(
                    user=User(user_id="system", name="System", groups=["admin"]),
                    host="system", session_id="editor-catalog", channel="system", language=Language.RU,
                    active_company=Company(company_id=company_id, name=company_id, subdomain=""),
                ))
                try:
                    pending += await sync(di, roots, company_id, write)
                finally:
                    reset_context(token)
            print("editor_catalog", "applied" if write else "pending", pending)
        if apply and pending:
            raise RuntimeError("Catalog verification failed")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=sys.stdin.buffer, mode="r|gz", ignore_zeros=True) as tar:
            tar.extractall(tmp, filter="data")
        sources = [Path(tmp) / str(index) for index in range(int(sys.argv[2]))]
        asyncio.run(main(sources, sys.argv[1] == "apply"))
