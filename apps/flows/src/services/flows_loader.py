"""
Загрузчик flows (bundles) и nodes в БД flows-сервиса.

Читает ``apps/flows/registry.yaml``, для каждого id из секции ``flows`` подгружает
каталог ``apps/flows/bundles/<bundle_id>/`` с ``flow.yaml`` (или ``flow.json``) и при необходимости
``nodes.json``. Раскрывает новые ссылки через общий каталог программ.

Конфигурация тулов по пути в репозитории: ``apps/flows/tools/``.
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import mimetypes
from collections.abc import Awaitable, Callable
from graphlib import TopologicalSorter
from pathlib import Path
from types import FunctionType
from urllib.parse import urlparse

from apps.flows.src.models import (
    CodeMode,
    FlowConfig,
    FlowToolReference,
    NodeConfig,
    ToolReference,
    TriggerConfig,
)
from apps.flows.src.models.bundle_registry import FlowBundleRegistry
from apps.flows.src.models.flow_config import BranchConfig, CodeEdgeCondition
from apps.flows.src.models.node_config import NodeLLMConfig
from apps.flows.src.services.agent_memory_provisioner import AgentMemoryNamespaceProvisioner
from apps.flows.src.services.bundle_upgrade import require_safe_bundle_update
from apps.flows.src.services.flow_access_service import FlowAccessService
from apps.flows.src.tools.decorator import FunctionTool
from apps.flows.src.tools.programs import copy_program_to_node, select_tools, tool_template
from apps.flows.tools.builtin_catalog import builtin_tools
from core.context import get_context
from core.files.file_ref import stored_file_ref
from core.files.models import FileRecord
from core.files.reader import FileReader, ReadOptions
from core.files.service import FilesService
from core.llm_context import LLMContextPatch
from core.logging import get_logger
from core.request_scope import require_company
from core.types import (
    JsonArray,
    JsonObject,
    JsonValue,
    parse_json_array,
    parse_json_object,
    parse_yaml_value,
    require_json_array,
    require_json_object,
)

logger = get_logger(__name__)

FLOW_CONFIG_FILE_NAMES: tuple[str, ...] = ("flow.yaml", "flow.yml", "flow.json")
_CODE_SUFFIX_TO_LANGUAGE: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".ts": "typescript",
    ".go": "go",
    ".cs": "csharp",
}


def find_bundle_flow_config(bundle_dir: Path) -> Path | None:
    """Единственный flow-конфиг бандла: ``flow.yaml`` | ``flow.yml`` | ``flow.json``."""
    found = [bundle_dir / name for name in FLOW_CONFIG_FILE_NAMES if (bundle_dir / name).is_file()]
    if len(found) > 1:
        names = ", ".join(sorted(path.name for path in found))
        raise ValueError(f"Bundle '{bundle_dir.name}': ambiguous flow config files: {names}")
    return found[0] if found else None


def read_bundle_flow_config(config_path: Path) -> JsonObject:
    """Читает flow-конфиг бандла (YAML или JSON) в JsonObject."""
    text = config_path.read_text(encoding="utf-8")
    if config_path.suffix in {".yaml", ".yml"}:
        return require_json_object(parse_yaml_value(text, config_path.name), config_path.name)
    return parse_json_object(text, config_path.name)


def inline_bundle_prompt(node: JsonObject, bundle_dir: Path) -> JsonObject:
    """Инлайнит prompt: \"prompts/file.md\". Текст промпта после загрузки — в поле prompt."""
    if "prompt_file" in node:
        raise ValueError("node.prompt_file is forbidden; use node.prompt")
    prompt = node.get("prompt")
    if not isinstance(prompt, str) or prompt == "" or not prompt.endswith(".md"):
        return node
    prompt_path = bundle_dir / prompt
    if not prompt_path.is_file():
        raise ValueError(f"Prompt file not found: {prompt_path}")
    node["prompt"] = prompt_path.read_text(encoding="utf-8")
    return node


_INLINE_SELF_CONTAINED_TOOL_TYPES = frozenset(
    {
        "channel",
        "mcp",
        "datasource",
        "external_api",
        "remote_flow",
        "code_agent",
        "hitl_node",
        "resource",
    }
)


async def publish_catalog(
    dependencies: dict[str, list[str]], publish: Callable[[str], Awaitable[str]],
) -> list[str]:
    """Publish a topologically ordered catalog once, preserving order in the result."""
    slots = asyncio.Semaphore(8)
    ready: dict[str, asyncio.Event] = {}
    tasks: dict[str, asyncio.Task[str]] = {}

    async def save(key: str, parents: tuple[asyncio.Event, ...]) -> str:
        # Waiting for a dependency never holds a DB slot. TaskGroup cancels all
        # waiters on failure, without re-raising the same error in every child.
        for parent in parents:
            _ = await parent.wait()
        async with slots:
            result = await publish(key)
        ready[key].set()
        return result

    async with asyncio.TaskGroup() as group:
        for key, required in dependencies.items():
            parents = tuple(ready[parent] for parent in required)
            ready[key] = asyncio.Event()
            tasks[key] = group.create_task(save(key, parents), name=f"publish:{key}")
    return [task.result() for task in tasks.values()]


class FlowsLoader:
    """Загружает bundles (flows) и связанные nodes из корня каталога bundles в БД."""

    def __init__(
        self,
        bundles_dir: Path | None = None,
        registry_path: Path | None = None,
        flow_access_service: FlowAccessService | None = None,
        files_service: FilesService | None = None,
        agent_memory_provisioner: AgentMemoryNamespaceProvisioner | None = None,
    ):
        if bundles_dir is None:
            root = Path(__file__).resolve().parents[2]
            bundles_dir = root / "bundles"
            registry_path = registry_path or root / "registry.yaml"
        self.bundles_dir: Path = bundles_dir
        self.flow_access_service: FlowAccessService | None = flow_access_service
        self.files_service: FilesService | None = files_service
        self.agent_memory_provisioner: AgentMemoryNamespaceProvisioner | None = agent_memory_provisioner
        self.registry_path: Path = registry_path or (bundles_dir / "registry.yaml")
        self._registry: JsonObject = {}
        self._bundle_registry: FlowBundleRegistry = FlowBundleRegistry()
        self._defaults: JsonObject = {}
        self._loaded_nodes: list[str] = []
        self._tools_cache: dict[str, ToolReference] = {}  # session memo: tool refs для инлайнинга
        self._nodes_cache: dict[str, NodeConfig] = {}  # session memo: nodes для инлайнинга
        self._bundle_nodes: dict[str, list[NodeConfig]] = {}
        self._target_company_id: str | None = None

    async def _sync_loaded_flow(self, flow_config: FlowConfig, *, owner_user_id: str | None) -> None:
        if self.flow_access_service is None:
            raise RuntimeError("flow_access_service required for OpenFGA dual-write on flow load")
        company_id = self._resolve_target_company_id()
        await self.flow_access_service.sync_flow_saved(
            flow_config,
            company_id=company_id,
            owner_user_id=owner_user_id,
        )

    def load_registry_yaml(self) -> None:
        """Загружает ``registry.yaml`` в ``_registry`` и ``_defaults`` (секция ``defaults``)."""
        if not self.registry_path.exists():
            logger.warning("flows.loader.registry_missing", path=str(self.registry_path))
            self._registry = {}
            self._bundle_registry = FlowBundleRegistry()
            self._defaults = {}
            return
        loaded = parse_yaml_value(self.registry_path.read_text(encoding="utf-8"), "registry.yaml")
        if loaded is None:
            self._registry = {}
        else:
            self._registry = require_json_object(loaded, "registry.yaml")
        self._bundle_registry = FlowBundleRegistry.model_validate(self._registry)
        self._defaults = self._bundle_registry.defaults

    async def load_all(self) -> tuple[list[str], list[str]]:
        """
        Загружает flows из ``registry.yaml`` (секция ``flows``) и связанные nodes в БД.

        Возвращает:
            Кортеж (список загруженных flow_id, список загруженных node_id)
        """
        loaded = await self._load_registry("system", public_only=False)
        return loaded, self._loaded_nodes

    async def _load_registry(self, company_id: str, *, public_only: bool) -> list[str]:
        self._target_company_id = company_id
        self.load_registry_yaml()
        requested = [entry.id for entry in self._bundle_registry.flows if not public_only or entry.public]
        dependencies = self._bundle_dependencies(requested)

        # Cross-bundle node references must be complete before any publication.
        for bundle_id in dependencies:
            await self.preload_nodes_to_cache(bundle_id)

        async def publish(bundle_id: str) -> str:
            flow_id = await self._load_flow_bundle(bundle_id)
            if not flow_id:
                raise ValueError(f"Missing flow for registry bundle '{bundle_id}'")
            return flow_id

        loaded = await publish_catalog(dependencies, publish)
        logger.info(
            "flows.loader.flows_loaded", company_id=company_id, count=len(loaded), nodes=len(self._loaded_nodes)
        )
        return loaded

    async def preload_nodes_to_cache(self, bundle_id: str) -> None:
        """Предзагрузка nodes из каталога bundle в session memo (без сохранения flow в БД)."""
        if bundle_id in self._bundle_nodes:
            return
        bundle_dir = self.bundles_dir / bundle_id
        nodes_path = bundle_dir / "nodes.json"
        self._bundle_nodes[bundle_id] = (
            await self._load_nodes(bundle_dir, nodes_path) if nodes_path.exists() else []
        )

    async def _ensure_references_resolved(self, reference_ids: set[str]) -> None:
        """Подгружает tool/node refs по явным ID через found_unique_by_tool_ids (demand-driven)."""
        if not reference_ids:
            return

        missing_tool_lookup = [
            ref_id
            for ref_id in reference_ids
            if ref_id not in self._tools_cache and ref_id not in self._nodes_cache
        ]
        if not missing_tool_lookup:
            return

        resolved_tools = await select_tools(missing_tool_lookup)
        self._tools_cache.update(resolved_tools)

        still_missing = [
            ref_id
            for ref_id in missing_tool_lookup
            if ref_id not in self._tools_cache and ref_id not in self._nodes_cache
        ]
        if not still_missing:
            logger.info(
                "flows.loader.tool_refs_resolved",
                tool_count=len(resolved_tools),
                node_count=0,
            )
            return

        resolved_nodes = await NodeConfig.by_node_ids(still_missing)
        self._nodes_cache.update(resolved_nodes)

        logger.info(
            "flows.loader.tool_refs_resolved",
            tool_count=len(resolved_tools),
            node_count=len(resolved_nodes),
        )

    @staticmethod
    def _collect_reference_ids_from_tools(tools: JsonArray) -> set[str]:
        return {name for _, _, name in ToolReference.selections(tools)}

    def _collect_reference_ids_from_nodes(self, nodes: dict[str, JsonObject]) -> set[str]:
        reference_ids: set[str] = set()
        for node_id, node_config in nodes.items():
            if node_config.get("node_type") == "code":
                if (name := ToolReference.selection_id(node_config)) is not None:
                    reference_ids.add(name)

            tools_raw = node_config.get("tools", [])
            reference_ids.update(
                self._collect_reference_ids_from_tools(
                    require_json_array(tools_raw, f"nodes.{node_id}.tools")
                )
            )
        return reference_ids

    def _collect_reference_ids(
        self,
        nodes: dict[str, JsonObject],
        branches: dict[str, JsonObject],
    ) -> set[str]:
        reference_ids = self._collect_reference_ids_from_nodes(nodes)
        for branch_id, branch_cfg in branches.items():
            branch_nodes_raw = branch_cfg.get("nodes", {})
            if not isinstance(branch_nodes_raw, dict):
                continue
            branch_nodes = {
                node_id: require_json_object(node_payload, f"branch.{branch_id}.nodes.{node_id}")
                for node_id, node_payload in branch_nodes_raw.items()
            }
            reference_ids.update(self._collect_reference_ids_from_nodes(branch_nodes))
        return reference_ids

    async def _load_flow_bundle(
        self,
        bundle_id: str,
        *,
        target_flow_id: str | None = None,
        name: str | None = None,
        description: str | None = None,
        replace_existing: bool = False,
    ) -> str | None:
        """Provision missing agents. Only explicit reload may replace its selected target."""
        bundle = self._read_bundle(bundle_id)
        if bundle is None:
            return None
        config_path, raw, catalog_id = bundle
        previous = await FlowConfig.current_for_flow(target_flow_id or catalog_id)
        if previous is not None and not replace_existing:
            return previous.flow_id
        flow_config = await self._assemble_bundle(config_path, raw, catalog_id)

        overrides: dict[str, str] = {}
        if target_flow_id is not None and target_flow_id != flow_config.flow_id:
            # Копия из каталога под другим id — не 1:1 file-backed entry registry.
            overrides["flow_id"] = target_flow_id
            overrides["source"] = "api"
        if name is not None:
            overrides["name"] = name
        if description is not None:
            overrides["description"] = description
        if overrides:
            flow_config = flow_config.model_copy(update=overrides)

        if previous is not None:
            require_safe_bundle_update(bundle_id, previous, flow_config)

        # Comparing a bundle with an installed Flow must never publish catalog nodes.
        for definition in self._bundle_nodes[bundle_id]:
            _ = await NodeConfig.set(definition)
            self._loaded_nodes.append(definition.node_id)

        if self.agent_memory_provisioner is not None:
            # Provisioning банков памяти — та же гарантия, что API write-path:
            # bundle copy при init компании обязан материализовать namespace,
            # иначе recall/retain упадут на отсутствующем пространстве в runtime
            await self.agent_memory_provisioner.ensure_flow_shape(
                resources=flow_config.resources,
                branches=flow_config.branches,
                nodes=flow_config.nodes,
            )

        # A personal copy runs scheduled tasks as its installer. Reloading it
        # must retain the existing owner, even when a different editor updates it.
        owner_user_id: str | None = "system"
        if overrides.get("source") == "api":
            owner_user_id = require_company().user_id if previous is None else None
        async with FlowConfig.publication(flow_config, previous=previous):
            await self._sync_loaded_flow(flow_config, owner_user_id=owner_user_id)

        logger.info(
            "flows.loader.bundle_saved",
            bundle_id=bundle_id,
            flow_id=flow_config.flow_id,
            name=flow_config.name,
        )
        return flow_config.flow_id

    async def build_bundle_branches(self, bundle_id: str, *, suffix: str, names: tuple[str, ...] = ()) -> dict[str, BranchConfig]:
        """Материализует только выбранные ветки, без загрузки остального графа."""
        directory = self.bundles_dir / bundle_id
        path = find_bundle_flow_config(directory)
        if path is None:
            raise ValueError(f"Missing bundle {bundle_id}")
        raw = require_json_object(read_bundle_flow_config(path)["branches"], "branches")
        selected = {key: item for key, item in raw.items() if key.endswith(suffix) or key in names}
        branches = await self._load_branches_with_prompts(directory, {"branches": selected})
        await self._ensure_references_resolved(self._collect_reference_ids({}, branches))
        return {
            key: BranchConfig.model_validate(value)
            for key, value in self._inline_tools_in_branches(branches).items()
        }

    def _read_bundle(self, bundle_id: str) -> tuple[Path, JsonObject, str] | None:
        path = find_bundle_flow_config(self.bundles_dir / bundle_id)
        if path is None:
            logger.warning("flows.loader.flow_config_missing", bundle_dir=str(self.bundles_dir / bundle_id))
            return None
        raw = read_bundle_flow_config(path)
        flow_id = raw.get("flow_id")
        if not isinstance(flow_id, str) or not flow_id.strip():
            raise ValueError(f"{path.name}: flow_id is required and must be a non-empty string")
        return path, raw, flow_id

    async def build_flow_bundle_config(self, bundle_id: str) -> FlowConfig | None:
        """Собирает FlowConfig из bundle без сохранения в БД."""
        bundle = self._read_bundle(bundle_id)
        return await self._assemble_bundle(*bundle) if bundle is not None else None

    async def _assemble_bundle(self, config_path: Path, raw_config: JsonObject, raw_flow_id: str) -> FlowConfig:
        bundle_dir = config_path.parent
        config_label = config_path.name
        if not self._registry and self.registry_path.exists():
            self.load_registry_yaml()

        await self.preload_nodes_to_cache(bundle_dir.name)
        nodes = await self._load_nodes_with_prompts(bundle_dir, raw_config)
        nodes = self._apply_defaults(nodes)
        branches = await self._load_branches_with_prompts(bundle_dir, raw_config)
        reference_ids = self._collect_reference_ids(nodes, branches)
        await self._ensure_references_resolved(reference_ids)
        nodes = self._inline_tools_in_nodes(nodes)
        branches = self._inline_tools_in_branches(branches)

        edges = require_json_array(raw_config.get("edges", []), "flow.edges")

        triggers: dict[str, TriggerConfig] = {}
        raw_triggers = raw_config.get("triggers")
        if raw_triggers is not None:
            if not isinstance(raw_triggers, dict):
                msg = f"{config_label}: поле triggers должно быть объектом {{trigger_id: ...}}"
                raise ValueError(msg)
            for trigger_key, trigger_obj in raw_triggers.items():
                if not trigger_key.strip():
                    msg = (
                        f"{config_label}: ключ в triggers должен быть непустой строкой "
                        "(trigger_id)"
                    )
                    raise ValueError(msg)
                if not isinstance(trigger_obj, dict):
                    msg = (
                        f"{config_label}: triggers['{trigger_key}'] должен быть "
                        "объектом TriggerConfig"
                    )
                    raise ValueError(msg)
                triggers[trigger_key] = TriggerConfig.model_validate(trigger_obj)

        store_card_image_url = await self._resolve_store_card_image_url(raw_config, bundle_dir)
        raw_name = raw_config.get("name")
        if not isinstance(raw_name, str) or not raw_name.strip():
            raise ValueError(f"{config_label}: name is required and must be a non-empty string")
        raw_entry = raw_config.get("entry")
        if not isinstance(raw_entry, str) or not raw_entry.strip():
            raise ValueError(f"{config_label}: entry is required and must be a non-empty string")

        raw_hidden = raw_config.get("hidden", False)
        if not isinstance(raw_hidden, bool):
            raise ValueError(f"{config_label}: hidden must be boolean")

        depends_on_flow_ids = self._parse_bundle_depends_on_flow_ids(raw_config, bundle_dir.name)

        raw_interface = raw_config.get("interface")
        flow = FlowConfig.model_validate(
            {
                "flow_id": raw_flow_id,
                "name": raw_name,
                "description": raw_config.get("description", ""),
                "tags": raw_config.get("tags", []),
                "entry": raw_entry,
                "nodes": nodes,
                "edges": edges,
                "variables": raw_config.get("variables", {}),
                "resources": raw_config.get("resources", {}),
                "branches": branches,
                "triggers": triggers,
                "source": "file",
                "store_card_image_url": store_card_image_url,
                "hidden": raw_hidden,
                "depends_on_flow_ids": depends_on_flow_ids,
                **({"interface": raw_interface} if raw_interface is not None else {}),
            }
        )

        # Publication IDs belong to the exporting sandbox. Only source travels with the bundle.
        for graph in (flow, *flow.branches.values()):
            for node_id, node in (graph.nodes or {}).items():
                kind = node.get("node_type") or (flow.nodes or {}).get(node_id, {}).get("node_type")
                if kind in ("code", "map"):
                    _ = node.pop("program_id", None)
            for edge in graph.edges or ():
                if isinstance(edge.condition, CodeEdgeCondition):
                    edge.condition.program_id = None
        return flow

    async def _resolve_store_card_image_url(
        self,
        raw_config: JsonObject,
        bundle_dir: Path,
    ) -> str | None:
        """
        Поле bundle-only ``store_card_image``: путь к файлу относительно каталога bundle или URL (http/https).
        Файл загружается в S3 (публичный объект), в FlowConfig попадает ``store_card_image_url`` (download URL).

        Если в JSON задано ``store_card_image_url`` и путь к файлу не задан — используется как есть.
        """
        raw_path = raw_config.get("store_card_image")
        if isinstance(raw_path, str) and raw_path.strip():
            s = raw_path.strip()
            if s.startswith(("http://", "https://")):
                return s
            local_path = Path(s)
            if not local_path.is_absolute():
                local_path = bundle_dir / s
            if not local_path.is_file():
                msg = f"store_card_image: файл не найден: {local_path}"
                raise ValueError(msg)
            data = local_path.read_bytes()
            original_name = local_path.name
            guessed = mimetypes.guess_type(original_name)[0]
            content_type = (
                guessed if isinstance(guessed, str) and guessed else "application/octet-stream"
            )
            record = await self._upload_flow_asset_file(
                data=data,
                original_name=original_name,
                content_type=content_type,
                flow_id=bundle_dir.name,
                is_public=True,
            )
            url = record.download_url
            if not isinstance(url, str) or not url.strip():
                msg = "store_card_image: после загрузки в хранилище отсутствует download_url"
                raise ValueError(msg)
            return url.strip()

        raw_url = raw_config.get("store_card_image_url")
        if isinstance(raw_url, str) and raw_url.strip():
            return raw_url.strip()
        return None

    async def _load_nodes(self, bundle_dir: Path, nodes_path: Path) -> list[NodeConfig]:
        """Resolve local definitions in dependency order, without writing the shared node catalog."""
        with open(nodes_path, "r", encoding="utf-8") as f:
            nodes_list = parse_json_array(f.read(), "nodes.json")

        # Resolve local references before consulting persisted definitions. A fresh
        # bundle and an upgrade over a previous snapshot must load the same tools.
        nodes: dict[str, JsonObject] = {}
        for raw_node in nodes_list:
            if not isinstance(raw_node, dict):
                raise ValueError(f"Expected a node object in {nodes_path}")
            node_id = raw_node.get("id")
            if not isinstance(node_id, str) or not node_id.strip() or node_id in nodes:
                raise ValueError(f"Missing or duplicate node id in {nodes_path}: {node_id}")
            nodes[node_id] = raw_node
        dependencies = {
            key: sorted(self._collect_reference_ids_from_tools(
                require_json_array(node.get("tools", []), f"nodes.{key}.tools"),
            ).intersection(nodes))
            for key, node in nodes.items()
        }
        definitions: list[NodeConfig] = []
        for node_id in TopologicalSorter(dependencies).static_order():
            raw_node = nodes[node_id]
            # Инлайним промпт и схему structured output из файлов
            raw_node = inline_bundle_prompt(raw_node, bundle_dir)
            raw_node = self._inline_output_schema_file(raw_node, bundle_dir)
            raw_node = self._inline_code_from_file(raw_node, bundle_dir)
            raw_node = await self._materialize_node_files(raw_node, node_id, bundle_dir.name)

            if raw_node.get("node_type") == "code" and (name := ToolReference.selection_id(raw_node)) is not None:
                await self._ensure_references_resolved({name})
                self._copy_code_node(raw_node, node_id, name)

            tools = await self._convert_tools(
                require_json_array(raw_node.get("tools", []), f"nodes.{node_id}.tools")
            )

            llm_config = None
            if "llm" in raw_node:
                default_llm = require_json_object(
                    self._defaults.get("llm", {}), "registry.defaults.llm"
                )
                node_llm = require_json_object(raw_node["llm"], f"nodes.{node_id}.llm")
                llm_data = {**default_llm, **node_llm}
                llm_config = NodeLLMConfig.model_validate(llm_data)
            elif self._defaults.get("llm"):
                llm_config = NodeLLMConfig.model_validate(
                    require_json_object(self._defaults["llm"], "registry.defaults.llm")
                )

            llm_context = None
            if "llm_context" in raw_node:
                llm_context = LLMContextPatch.model_validate(raw_node["llm_context"])

            node_type = raw_node.get("node_type")
            if not isinstance(node_type, str) or not node_type.strip():
                raise ValueError(f"Node '{node_id}' in {nodes_path} requires 'node_type' field")

            node_config = NodeConfig.model_validate(
                {
                    "node_id": node_id,
                    "node_type": node_type,
                    "name": raw_node.get("name", node_id),
                    "description": str(raw_node.get("description") or ""),
                    "prompt": raw_node.get("prompt", ""),
                    "tools": tools,
                    "agent_skills": raw_node.get("agent_skills", []),
                    "llm": llm_config,
                    "llm_context": llm_context,
                    "llm_context_resource_key": raw_node.get("llm_context_resource_key"),
                    "llm_capability": raw_node.get("llm_capability"),
                    "structured_output": raw_node.get("structured_output", False),
                    "output_schema": raw_node.get("output_schema"),
                    "react": raw_node.get("react"),
                    **{key: raw_node[key] for key in (
                        "code", "language", "entrypoint", "input_mapping", "output_mapping", "state_mapping",
                        "tags", "resources", "public_fields",
                    ) if key in raw_node},
                    "parameters_schema": raw_node.get("parameters_schema"),
                    "files": raw_node.get("files", []),
                    "local_variables": raw_node.get("variables", {}),
                    "source": "file",
                }
            )

            self._nodes_cache[node_id] = node_config
            definitions.append(node_config)
        return definitions

    def _resolve_target_company_id(self) -> str:
        context = get_context()
        if context and context.active_company and context.active_company.company_id:
            return context.active_company.company_id
        if self._target_company_id:
            return self._target_company_id
        raise ValueError("Failed to determine company_id for bundle file materialization")

    async def _upload_flow_asset_file(
        self,
        *,
        data: bytes,
        original_name: str,
        content_type: str,
        flow_id: str,
        is_public: bool,
    ) -> FileRecord:
        if self.files_service is None:
            raise RuntimeError("files_service required to place a flow asset in Documents")
        return await self.files_service.get_or_create_flow_asset(
            data=data,
            original_name=original_name,
            content_type=content_type,
            flow_id=flow_id,
            is_public=is_public,
        )

    def _map_source_to_local_static(self, source: str) -> Path | None:
        parsed = urlparse(source)
        if parsed.scheme not in ("http", "https"):
            return None
        host = (parsed.hostname or "").strip().lower()
        if host not in {"localhost", "127.0.0.1"}:
            return None
        path = parsed.path.strip()
        if not path.startswith("/static/"):
            return None
        local_candidate = self.bundles_dir.parent / path.lstrip("/")
        if local_candidate.is_file():
            return local_candidate
        return None

    def _resolve_file_source(
        self,
        entry: JsonObject,
        node_id: str,
        index: int,
    ) -> str | Path:
        url_value = entry.get("url")
        if isinstance(url_value, str) and url_value.strip():
            url_str = url_value.strip()
            local_from_http = self._map_source_to_local_static(url_str)
            if local_from_http is not None:
                return local_from_http
            return url_str

        raise ValueError(f"Node '{node_id}': files[{index}] must contain url")

    async def _materialize_node_files(
        self,
        node: JsonObject,
        node_id: str,
        flow_id: str,
    ) -> JsonObject:
        files = node.get("files")
        if not files:
            return node
        if not isinstance(files, list):
            raise ValueError(f"Node '{node_id}': files must be a list")

        reader = FileReader()

        materialized: JsonArray = []
        for index, entry in enumerate(files):
            if not isinstance(entry, dict):
                raise ValueError(f"Node '{node_id}': files[{index}] must be an object")
            file_entry = entry
            original_name_value = file_entry.get("original_name")
            if not isinstance(original_name_value, str) or not original_name_value.strip():
                raise ValueError(
                    f"Node '{node_id}': files[{index}].original_name must be a non-empty string"
                )
            content_type = file_entry.get("content_type")
            if not isinstance(content_type, str) or not content_type.strip():
                raise ValueError(
                    f"Node '{node_id}': files[{index}].content_type must be a non-empty string"
                )

            source = self._resolve_file_source(file_entry, node_id, index)
            original_name = original_name_value.strip()
            raw_bytes, _resolved_name = await reader.resolve_source(
                source, original_name, ReadOptions()
            )
            record = await self._upload_flow_asset_file(
                data=raw_bytes,
                original_name=original_name,
                content_type=content_type.strip(),
                flow_id=flow_id,
                is_public=False,
            )
            item = stored_file_ref(record)
            materialized.append(item.to_json_object())

        node["files"] = materialized
        return node

    async def _convert_tools(self, tools_list: JsonArray) -> list[FlowToolReference | ToolReference]:
        """Bundle nodes and flow nodes own the same complete programs."""
        await self._ensure_references_resolved(self._collect_reference_ids_from_tools(tools_list))
        result: list[FlowToolReference | ToolReference] = []
        for entry in tools_list:
            raw: JsonObject = {"tool_id": entry} if isinstance(entry, str) else require_json_object(entry, "nodes.tools")
            if raw.get("node_type") == "flow":
                result.append(FlowToolReference.model_validate(raw))
                continue
            # Only graph actions stay as node references. Code is already available in topological order.
            name = ToolReference.selection_id(raw)
            node = self._nodes_cache.get(name) if name else None
            if node is None or node.node_type == "code":
                raw = self._inline_single_tool(raw, "nodes.tools", 0)
            result.append(ToolReference.model_validate(raw))
        return result

    async def _load_nodes_with_prompts(
        self, bundle_dir: Path, config: JsonObject
    ) -> dict[str, JsonObject]:
        """
        Загружает ноды и встраивает промпты из файлов.

        Если нода содержит node_id - мержит с данными из nodes.json (через _nodes_cache).
        """
        nodes: dict[str, JsonObject] = {}

        raw_nodes = require_json_object(config.get("nodes", {}), "flow.nodes")
        for node_id, node_config in raw_nodes.items():
            if not node_id.strip():
                raise ValueError("flow.nodes keys must be non-empty strings")
            node = require_json_object(node_config, f"flow.nodes.{node_id}")

            # Если нода ссылается на node_id из nodes.json - мержим с данными из кеша
            ref_node_id = node.get("node_id")
            if isinstance(ref_node_id, str) and ref_node_id:
                node = self._merge_node_with_cache(node, ref_node_id, bundle_dir)

            # Инлайним промпт из .md файла если prompt - это путь к файлу
            node = inline_bundle_prompt(node, bundle_dir)
            node = self._inline_output_schema_file(node, bundle_dir)
            node = self._inline_code_from_file(node, bundle_dir)

            # Инлайним function -> code
            self._inline_function_to_code(node, node_id)
            node = await self._materialize_node_files(node, node_id, bundle_dir.name)

            # Устанавливаем name по умолчанию если не указан
            if "name" not in node:
                node["name"] = node_id

            nodes[node_id] = node

        return nodes

    def _inline_output_schema_file(self, node: JsonObject, bundle_dir: Path) -> JsonObject:
        """Подставляет output_schema из JSON рядом с flow и удаляет output_schema_file."""
        ref = node.get("output_schema_file")
        if not isinstance(ref, str) or ref == "":
            return node
        if node.get("output_schema") is not None:
            del node["output_schema_file"]
            return node
        schema_path = bundle_dir / ref
        if not schema_path.is_file():
            raise ValueError(f"output_schema file not found: {schema_path}")
        node["output_schema"] = parse_json_object(
            schema_path.read_text(encoding="utf-8"),
            f"{schema_path}.output_schema",
        )
        del node["output_schema_file"]
        return node

    def _inline_code_from_file(self, node: JsonObject, bundle_dir: Path) -> JsonObject:
        """Инлайнит code: \"code/file.py\". Многострочный code остаётся исходником."""
        code = node.get("code")
        if not isinstance(code, str) or code == "" or "\n" in code:
            return node
        language = _CODE_SUFFIX_TO_LANGUAGE.get(Path(code).suffix)
        if language is None:
            return node
        code_path = bundle_dir / code
        if not code_path.is_file():
            raise ValueError(f"Code file not found: {code_path}")
        node["code"] = code_path.read_text(encoding="utf-8")
        if "language" not in node:
            node["language"] = language
        return node

    def _merge_node_with_cache(
        self, node_config: JsonObject, ref_node_id: str, bundle_dir: Path
    ) -> JsonObject:
        """
        Мержит ноду из flow-конфига бандла (inline) с данными из nodes.json (через _nodes_cache).

        Поля из flow-конфига бандла имеют приоритет над данными из nodes.json.
        """
        cached_node = self._nodes_cache.get(ref_node_id)
        if not cached_node:
            raise ValueError(f"Node '{ref_node_id}' not found in nodes.json")

        merged = cached_node.inline_node()

        # Переопределения из flow-конфига бандла имеют приоритет
        for key, value in node_config.items():
            if value is not None and key != "node_id":
                if key == "llm" and isinstance(value, dict):
                    base_llm = merged.get("llm")
                    if not isinstance(base_llm, dict):
                        base_llm = {}
                    merged["llm"] = {**base_llm, **value}
                else:
                    merged[key] = value

        # Инлайним prompt из файла если это путь к .md
        merged = inline_bundle_prompt(merged, bundle_dir)
        merged = self._inline_output_schema_file(merged, bundle_dir)
        return self._inline_code_from_file(merged, bundle_dir)

    def _inline_function_to_code(self, node: JsonObject, node_id: str) -> None:
        """
        Если нода имеет 'function' (путь к функции), загружает исходный код.
        Записывает в 'code' и удаляет 'function'.
        """
        function_path = node.get("function")
        if function_path is None or node.get("code"):
            return  # Уже есть code или нет function
        if not isinstance(function_path, str) or not function_path.strip():
            raise ValueError(f"Node '{node_id}': function must be a non-empty string")

        try:
            # Импортируем функцию по пути
            module_path, func_name = function_path.rsplit(".", 1)
            module = importlib.import_module(module_path)
            raw_func = module.__dict__.get(func_name)
            if not isinstance(raw_func, FunctionType):
                raise TypeError(f"{function_path} must resolve to a Python function")
            func = raw_func

            # Получаем исходный код функции
            source = inspect.getsource(func)
            node["code"] = source
            del node["function"]

            logger.debug(
                "flows.loader.node_code_inlined", node_id=node_id, function_path=function_path
            )
        except Exception as e:
            logger.error(
                "flows.loader.node_code_load_failed",
                node_id=node_id,
                function_path=function_path,
                error=str(e),
            )

    async def _load_branches_with_prompts(
        self, bundle_dir: Path, config: JsonObject
    ) -> dict[str, JsonObject]:
        """Загружает ветки (branches) и встраивает промпты для нод в каждой ветке."""
        config_path = find_bundle_flow_config(bundle_dir)
        config_label = config_path.name if config_path is not None else "flow config"
        raw_branches = config.get("branches")
        if raw_branches is None:
            raise ValueError(f"{config_label}: branches field is required (object of branches)")
        if not raw_branches:
            return {}
        if not isinstance(raw_branches, dict):
            raise ValueError(f"{config_label}: branches must be an object")

        branches: dict[str, JsonObject] = {}
        for branch_id, branch_payload in raw_branches.items():
            if not branch_id.strip():
                raise ValueError("flow.branches keys must be non-empty strings")
            branch_cfg = require_json_object(branch_payload, f"flow.branches.{branch_id}")

            branch_nodes = require_json_object(
                branch_cfg.get("nodes", {}), f"flow.branches.{branch_id}.nodes"
            )
            if branch_nodes:
                processed_nodes: JsonObject = {}
                for node_id, node_config in branch_nodes.items():
                    if not node_id.strip():
                        raise ValueError(
                            f"flow.branches.{branch_id}.nodes keys must be non-empty strings"
                        )
                    node = require_json_object(
                        node_config, f"flow.branches.{branch_id}.nodes.{node_id}"
                    )

                    ref_node_id = node.get("node_id")
                    if isinstance(ref_node_id, str) and ref_node_id:
                        node = self._merge_node_with_cache(node, ref_node_id, bundle_dir)

                    node = inline_bundle_prompt(node, bundle_dir)
                    node = self._inline_output_schema_file(node, bundle_dir)
                    node = self._inline_code_from_file(node, bundle_dir)

                    self._inline_function_to_code(node, f"{branch_id}.{node_id}")
                    node = await self._materialize_node_files(
                        node, f"{branch_id}.{node_id}", bundle_dir.name
                    )
                    processed_nodes[node_id] = node

                branch_cfg["nodes"] = processed_nodes

            branches[branch_id] = branch_cfg

        return branches

    def _apply_defaults(self, nodes: dict[str, JsonObject]) -> dict[str, JsonObject]:
        """
        Применяет defaults из registry к нодам.
        Не применяет дефолтные llm если нода ссылается на node_id - там llm уже определен в nodes.json.
        """
        default_llm = require_json_object(self._defaults.get("llm", {}), "registry.defaults.llm")

        for node_id, node_config in nodes.items():
            if node_config.get("node_type") == "llm_node":
                # Не применяем дефолтные llm если нода ссылается на node_id
                # В этом случае llm уже замержен в _merge_node_with_cache
                if node_config.get("node_id"):
                    continue
                node_llm = require_json_object(node_config.get("llm", {}), f"nodes.{node_id}.llm")
                node_config["llm"] = {**default_llm, **node_llm}

        return nodes

    def _copy_code_node(self, node: JsonObject, node_id: str, name: str) -> None:
        template = self._tools_cache.get(name)
        if template is None:
            raise ValueError(f"Node {node_id!r}: program {name!r} not found")
        copy_program_to_node(node, template)

    def _inline_tools_in_nodes(self, nodes: dict[str, JsonObject]) -> dict[str, JsonObject]:
        """Resolve only new selections, including dependencies of code nodes."""
        for node_id, node_config in nodes.items():
            node_type = node_config.get("node_type")
            if node_type == "code" and (name := ToolReference.selection_id(node_config)) is not None:
                self._copy_code_node(node_config, node_id, name)

            # В частичном описании ветки пропуск наследует tools, явный [] очищает их.
            if "tools" not in node_config:
                continue
            inlined_tools = self._inline_tools_recursive(
                require_json_array(node_config["tools"], f"nodes.{node_id}.tools"),
                context=f"node '{node_id}'",
            )
            node_config["tools"] = inlined_tools

            # Валидируем уникальность reason/exit tools
            if node_type == "llm_node":
                self._validate_llm_node_tools(node_id, inlined_tools)

        return nodes

    def _inline_tools_recursive(self, tools: JsonArray, context: str, depth: int = 0) -> JsonArray:
        """
        Рекурсивно резолвит список tools.

        Аргументы:
            tools: Список tools (строки или dict)
            context: Контекст для логирования
            depth: Глубина рекурсии (защита от бесконечной рекурсии)
        """
        if depth > 10:
            raise ValueError(f"{context}: inlining recursion depth exceeded")

        return [self._inline_single_tool(tool, context, depth) for tool in tools]

    def _inline_single_tool(self, tool: JsonValue, context: str, depth: int) -> JsonObject:
        """Expand a complete tool tree without looking up an authored program by name."""
        if isinstance(tool, str):
            item: JsonObject = {"tool_id": tool}
        elif isinstance(tool, dict):
            item = tool
        else:
            raise ValueError(f"{context}: unknown tool format: {type(tool)}")

        if item.get("node_type") == "flow":
            return FlowToolReference.model_validate(item).model_dump(mode="json", exclude_none=True)
        if item.get("node_type") in _INLINE_SELF_CONTAINED_TOOL_TYPES or item.get("code_mode") == CodeMode.MCP_TOOL.value:
            return item

        name = ToolReference.selection_id(item)
        if name is not None:
            if template := self._tools_cache.get(name):
                item = template.with_overrides(item)
            elif node := self._nodes_cache.get(name):
                item = node.inline_tool()
            else:
                raise ValueError(f"{context}: ID {name!r} not found in tools_cache or nodes_cache")
        elif not item.get("code") and not item.get("prompt") and item.get("node_type") != "llm_node":
            raise ValueError(f"{context}: inline tool requires a program or an embedded node")

        if item.get("code"):
            item = ToolReference.local_fields(item)
        if "tools" in item:
            children = self._inline_tools_recursive(
                require_json_array(item["tools"], f"{context}.tools"),
                context=f"{context}.{item.get('tool_id')}", depth=depth + 1,
            )
            item = {**item, "tools": children}
            if item.get("node_type") == "llm_node" or item.get("prompt"):
                self._validate_llm_node_tools(str(item.get("tool_id")), children)
        return item

    def _validate_llm_node_tools(self, node_id: str, tools: JsonArray) -> None:
        """
        Валидирует что в llm_node только 1 reasoning и только 1 exit tool.

        Аргументы:
            node_id: ID ноды для сообщения об ошибке
            tools: Список инлайненных tools

        Исключения:
            ValueError: Если найдено более 1 reasoning или exit tool
        """
        tool_objects = [require_json_object(t, f"nodes.{node_id}.tools[]") for t in tools]
        reason_tools = [t for t in tool_objects if t.get("react_role") == "reason"]
        exit_tools = [t for t in tool_objects if t.get("react_role") == "exit"]

        if len(reason_tools) > 1:
            names = [t.get("tool_id") or t.get("name") for t in reason_tools]
            raise ValueError(
                f"Node '{node_id}': only 1 reasoning tool is allowed, found {len(reason_tools)}: {names}"
            )

        if len(exit_tools) > 1:
            names = [t.get("tool_id") or t.get("name") for t in exit_tools]
            raise ValueError(
                f"Node '{node_id}': only 1 exit tool is allowed, found {len(exit_tools)}: {names}"
            )

    def _inline_tools_in_branches(self, branches: dict[str, JsonObject]) -> dict[str, JsonObject]:
        """Рекурсивно инлайнит tools в nodes внутри каждой ветки."""
        for _branch_id, branch_cfg in branches.items():
            branch_nodes = require_json_object(branch_cfg.get("nodes", {}), "branch.nodes")
            if branch_nodes:
                node_map: dict[str, JsonObject] = {
                    node_id: require_json_object(node_payload, f"branch.nodes.{node_id}")
                    for node_id, node_payload in branch_nodes.items()
                }
                inlined_nodes = self._inline_tools_in_nodes(node_map)
                branch_cfg["nodes"] = {
                    node_id: node_payload for node_id, node_payload in inlined_nodes.items()
                }
        return branches

    async def load_all_for_company(
        self, company_id: str, filter_public: bool = True
    ) -> dict[str, int]:
        """
        Универсальный метод загрузки для любой компании.

        Если company_id == "system" или filter_public == False:
            - Загружает ВСЕ агенты и тулы из registry

        Иначе (обычная компания с filter_public == True):
            - Загружает ТОЛЬКО PUBLIC агенты со ВСЕМИ зависимостями
            - Загружает ТОЛЬКО PUBLIC тулы

        Аргументы:
            company_id: "system" или ID компании
            filter_public: Фильтровать ли по public флагу

        Возвращает:
            {"flows": count, "tools": count, "nodes": count}
        """
        public_only = filter_public and company_id != "system"
        loaded = await self._load_registry(company_id, public_only=public_only)
        return {
            "flows": len(loaded),
            "tools": sum(1 for entry in self._bundle_registry.tools if not public_only or entry.public),
            "nodes": len(self._loaded_nodes),
        }

    @staticmethod
    def _parse_bundle_depends_on_flow_ids(raw_flow: JsonObject, bundle_name: str) -> list[str]:
        raw_deps = raw_flow.get("depends_on_flow_ids")
        if raw_deps is None:
            return []
        if not isinstance(raw_deps, list):
            raise ValueError(f"Bundle '{bundle_name}': depends_on_flow_ids must be list[str]")
        deps: list[str] = []
        for item in raw_deps:
            if not isinstance(item, str) or not item.strip():
                raise ValueError(
                    f"Bundle '{bundle_name}': depends_on_flow_ids entries must be non-empty strings"
                )
            deps.append(item.strip())
        return deps

    def _read_bundle_depends_on_flow_ids(self, bundle_dir: Path) -> list[str]:
        config_path = find_bundle_flow_config(bundle_dir)
        if config_path is None:
            return []
        raw_flow = read_bundle_flow_config(config_path)
        return self._parse_bundle_depends_on_flow_ids(raw_flow, bundle_dir.name)

    def _bundle_dependencies(self, bundle_ids: list[str]) -> dict[str, list[str]]:
        """
        Топологический порядок: зависимости раньше зависимого bundle.
        Каждый bundle_id в результате не более одного раза.
        """
        ordered: dict[str, list[str]] = {}
        visiting: set[str] = set()

        def visit(bundle_id: str, path: list[str]) -> None:
            if bundle_id in ordered:
                return
            if bundle_id in visiting:
                chain = " -> ".join(path + [bundle_id])
                raise ValueError(f"Cycle in depends_on_flow_ids: {chain}")
            visiting.add(bundle_id)
            bundle_dir = self.bundles_dir / bundle_id
            dependencies = self._read_bundle_depends_on_flow_ids(bundle_dir)
            for dep_id in dependencies:
                visit(dep_id, path + [bundle_id])
            visiting.remove(bundle_id)
            ordered[bundle_id] = dependencies

        for bundle_id in bundle_ids:
            visit(bundle_id, [])
        return ordered

    async def reload_flow_bundle(
        self,
        bundle_id: str,
        *,
        target_flow_id: str | None = None,
        name: str | None = None,
        description: str | None = None,
    ) -> str:
        """
        Перезаписывает один flow и связанные nodes из каталога ``bundles/<bundle_id>/`` в БД.

        ``target_flow_id`` / ``name`` / ``description`` — установка под другим id или с
        override метаданных (зависимости ``depends_on_flow_ids`` грузятся без remap).

        Использует тот же путь, что и полная загрузка registry: demand-driven резолв refs, defaults из registry.
        """
        context = get_context()
        if not context or not context.active_company or not context.active_company.company_id:
            raise ValueError("reload_flow_bundle requires active_company in the context")
        self._target_company_id = context.active_company.company_id

        if not self.registry_path.exists():
            raise ValueError(f"Registry not found: {self.registry_path}")

        self.load_registry_yaml()

        # Use the same cycle checks and dependency order as company provisioning.
        for dependency in self._bundle_dependencies([bundle_id]):
            if dependency == bundle_id:
                continue
            if await self._load_flow_bundle(dependency) is None:
                raise ValueError(f"Missing flow for dependency '{dependency}'")
        result = await self._load_flow_bundle(
            bundle_id, target_flow_id=target_flow_id, name=name, description=description, replace_existing=True,
        )
        if result is None:
            raise ValueError(f"Bundle directory '{bundle_id}' not found or has no flow config")
        return result


async def load_tools_to_db(
    modules: list[str] | None = None,
    *,
    flow_access_service: FlowAccessService,
    company_id: str = "system",
) -> list[str]:
    """
    Синхронизирует каталог компании и разрешения SDK. Публичные операции
    получают исходник из того же генератора, что и редактор.

    Аргументы:
        modules: Список модулей для загрузки
        flow_access_service: dual-write OpenFGA для tool tuples
        company_id: компания для company#member viewer (seed — system)

    Возвращает:
        Список загруженных tool_id
    """
    tools: list[FunctionTool]
    if modules is None:
        tools = list(builtin_tools().values())
    else:
        tools = []
        for module_path in modules:
            module = importlib.import_module(module_path)
            for attr_name in dir(module):
                attr = module.__dict__.get(attr_name)
                if isinstance(attr, FunctionTool):
                    tools.append(attr)

    # Keep the first export of each tool and preserve discovery order in the result.
    by_id: dict[str, FunctionTool] = {}
    for tool in tools:
        _ = by_id.setdefault(tool.name, tool)

    async def save(tool_id: str) -> str:
        reference = tool_template(by_id[tool_id])
        _ = await ToolReference.set(reference)
        await flow_access_service.sync_tool_saved(
            tool_id, company_id=company_id, permission=reference.permission
        )
        return tool_id

    loaded = await publish_catalog({key: [] for key in by_id}, save)
    logger.info("flows.loader.tools_loaded", count=len(loaded))
    return loaded
