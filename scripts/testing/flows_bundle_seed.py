"""Сид каталога flows для тест-контура. Вызывает только ``scripts.testing.service_seed``."""

import asyncio
from collections.abc import Awaitable

from apps.flows.config import get_settings
from apps.flows.src.services.agent_memory_provisioner import AgentMemoryNamespaceProvisioner
from apps.flows.src.services.demo_company_variables import seed_demo_company_variables
from apps.flows.src.services.flow_access_service import FlowAccessService
from apps.flows.src.services.flows_loader import FlowsLoader, load_tools_to_db
from apps.flows.src.services.hitl_demo_queue import (
    ensure_example_hitl_queue,
    hitl_demo_operator_user_ids,
)
from apps.flows.src.services.mcp_sync import (
    ensure_default_mcp_servers_for_company,
    sync_auto_mcp_servers_for_company,
)
from apps.flows.src.services.platform_assistant_skills import seed_platform_assistant_skills
from core.authz.service import AuthzService
from core.context import reset_context, set_context
from core.db.advisory_lock import session_advisory_lock
from core.files.service import FilesService
from core.models.context_models import Context
from core.models.i18n_models import Language
from core.models.identity_models import Company, User
from core.variables.service import VariablesService
from core.worktracker.service import WorkItemService
from scripts.testing.resources import FlowSeedStage, stack_stage

_BUNDLE_SEED_LOCK_KEY = "flows.bundle_seed"
_BUNDLE_SEED_LOCK_WAIT_SECONDS = 300.0


async def _prepare[T](name: FlowSeedStage, operation: Awaitable[T]) -> T:
    with stack_stage(name, owner="seed-flows"):
        return await operation


async def seed_testing_bundle(
    files_service: FilesService,
    agent_memory_provisioner: AgentMemoryNamespaceProvisioner,
    flow_access_service: FlowAccessService,
    variables_service: VariablesService,
    authz_service: AuthzService,
    work_item_service: WorkItemService,
) -> None:
    """Один проход каталога flows под advisory lock. Повторный запуск пересобирает каталог."""
    system_context = Context(
        user=User(user_id="system", name="System", groups=["admin"]),
        host="system",
        session_id="system-startup",
        channel="system",
        language=Language.RU,
        active_company=Company(
            company_id="system",
            name="System",
            subdomain="system",
        ),
        user_companies=[],
        trace_id="system:startup",
    )

    async def catalog() -> None:
        _ = await _prepare("flows-tools", load_tools_to_db(flow_access_service=flow_access_service))
        loader = FlowsLoader(
            flow_access_service=flow_access_service, files_service=files_service,
            agent_memory_provisioner=agent_memory_provisioner,
        )
        _ = await _prepare("flows-bundles", loader.load_all())
        _ = await _prepare("flows-mcp-defaults", ensure_default_mcp_servers_for_company())
        result = await _prepare(
            "flows-mcp-sync",
            sync_auto_mcp_servers_for_company(
                variables_service=variables_service,
                flow_access_service=flow_access_service,
            ),
        )
        if result["failed"]:
            raise RuntimeError(f"Incomplete test MCP catalog: {result}")

    async def operators() -> None:
        members = await hitl_demo_operator_user_ids(authz_service, "system")
        await ensure_example_hitl_queue(work_item_service, "system", member_user_ids=members)

    startup_context = set_context(system_context)
    try:
        async with session_advisory_lock(
            get_settings().database.flows_url,
            _BUNDLE_SEED_LOCK_KEY,
            wait_timeout=_BUNDLE_SEED_LOCK_WAIT_SECONDS,
        ):
            # Только каталог требует порядка tools → bundles → MCP. Внутри
            # skills порядок зависимостей навыков сохраняет сам установщик.
            async with asyncio.TaskGroup() as tasks:
                _ = tasks.create_task(catalog())
                _ = tasks.create_task(_prepare("flows-hitl", operators()))
                _ = tasks.create_task(
                    _prepare("flows-variables", seed_demo_company_variables(variables_service, "system"))
                )
                _ = tasks.create_task(
                    _prepare("flows-skills", seed_platform_assistant_skills(files_service, "system"))
                )
    finally:
        reset_context(startup_context)
