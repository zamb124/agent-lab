"""Сид каталога flows для тест-контура. Вызывает только ``scripts.testing.service_seed``."""

from apps.flows.config import get_settings
from apps.flows.src.services.demo_company_variables import seed_demo_company_variables
from apps.flows.src.services.flow_access_service import FlowAccessService
from apps.flows.src.services.flows_loader import load_flows_to_db, load_tools_to_db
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
from core.identity.company_membership import ensure_system_actor_membership
from core.logging import get_logger
from core.models.context_models import Context
from core.models.i18n_models import Language
from core.models.identity_models import Company, User
from core.variables.service import VariablesService
from core.worktracker.service import WorkItemService

logger = get_logger(__name__)

_BUNDLE_SEED_LOCK_KEY = "flows.bundle_seed"
_BUNDLE_SEED_LOCK_WAIT_SECONDS = 300.0


async def seed_testing_bundle(
    files_service: FilesService,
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
    startup_context = set_context(system_context)
    try:
        async with session_advisory_lock(
            get_settings().database.flows_url,
            _BUNDLE_SEED_LOCK_KEY,
            wait_timeout=_BUNDLE_SEED_LOCK_WAIT_SECONDS,
        ):
            await ensure_system_actor_membership(authz=authz_service, company_id="system")
            loaded_tools = await load_tools_to_db(
                flow_access_service=flow_access_service,
            )
            logger.info("flows.startup.tools_loaded", tools=loaded_tools)
            logger.info("flows.bundles.testing.true")
            loaded_flow_ids = await load_flows_to_db(
                flow_access_service,
                files_service=files_service,
            )
            logger.info("flows.startup.flows_loaded", flow_ids=loaded_flow_ids)
            try:
                _ = await ensure_default_mcp_servers_for_company()
                synced = await sync_auto_mcp_servers_for_company(
                    variables_service=variables_service,
                    flow_access_service=flow_access_service,
                )
                logger.info(
                    "flows.mcp.system.servers.tools",
                    servers=synced["servers"],
                    tools=synced["tools"],
                )
            except Exception as mcp_err:
                logger.warning("flows.mcp", mcp_err=mcp_err, exc_info=True)
            seeded_variables = await seed_demo_company_variables(
                variables_service,
                "system",
            )
            logger.info("flows.system.count", count=seeded_variables)
            seeded_skills = await seed_platform_assistant_skills(
                files_service,
                "system",
            )
            logger.info("flows.platform_assistant", count=seeded_skills)
            stored_company = await Company.get("system")
            member_user_ids = (
                await hitl_demo_operator_user_ids(authz_service, "system")
                if stored_company is not None
                else []
            )
            await ensure_example_hitl_queue(
                work_item_service,
                "system",
                member_user_ids=member_user_ids,
            )
    finally:
        reset_context(startup_context)
