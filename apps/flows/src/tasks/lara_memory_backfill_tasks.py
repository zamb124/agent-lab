"""
Backfill памяти Lara для существующих компаний.

Новые компании получают memory resource копией bundle при init. Компании,
созданные до появления памяти, — нет. Задача точечно дописывает canonical
`resources.memory` из bundle lara в копию компании ТОЛЬКО если ключа нет:
кастомизированная память или сознательно удалённый ключ никогда не затираются.
"""

from pathlib import Path

from apps.flows.di import Di
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.services.flows_loader import FlowsLoader
from apps.flows.src.tasks.task_names import TASK_LARA_MEMORY_BACKFILL
from core.context import reset_context, set_context
from core.logging import get_logger
from core.models.context_models import Context
from core.models.i18n_models import Language
from core.models.identity_models import Company, User
from core.tasks import platform_task
from core.types import JsonObject

logger = get_logger(__name__)

_LARA_FLOW_ID = "lara"
_MEMORY_RESOURCE_KEY = "memory"


@platform_task(TASK_LARA_MEMORY_BACKFILL)
async def lara_memory_backfill(
    company_id: str,
    *,
    di: Di,
) -> JsonObject:
    """Дописывает memory resource в копию Lara компании, если ключа нет.

    Идемпотентно: повторный запуск — no-op. Кастомизация защищена правилом
    «ключ memory есть — не трогаем ничего».
    """
    company_context = Context(
        user=User(user_id="system", name="System", groups=["admin"]),
        host="system",
        session_id=f"lara_memory_backfill_{company_id}",
        channel="system",
        language=Language.RU,
        active_company=Company(company_id=company_id, name=company_id, subdomain=""),
        metadata={},
    )
    token = set_context(company_context)
    try:
        flow = await FlowConfig.current_for_flow(_LARA_FLOW_ID)
        if flow is None:
            logger.info("flows.lara_memory_backfill.no_lara", company_id=company_id)
            return {"company_id": company_id, "status": "no_lara"}

        if _MEMORY_RESOURCE_KEY in flow.resources:
            logger.info("flows.lara_memory_backfill.already_present", company_id=company_id)
            return {"company_id": company_id, "status": "already_present"}

        # canonical-источник — сам bundle: backfill не дублирует форму ресурса
        bundles_dir = Path(__file__).parent.parent.parent / 'bundles'
        loader = FlowsLoader(
            bundles_dir=bundles_dir,
            registry_path=Path(__file__).parent.parent.parent / 'registry.yaml',
            flow_access_service=di.flow_access_service,
            files_service=di.files_service,
            agent_memory_provisioner=di.agent_memory_provisioner,
        )
        canonical = await loader.build_flow_bundle_config(_LARA_FLOW_ID)
        if canonical is None or _MEMORY_RESOURCE_KEY not in canonical.resources:
            raise ValueError("lara bundle has no canonical memory resource")

        memory_reference = canonical.resources[_MEMORY_RESOURCE_KEY]
        # provisioning банка до записи версии — recall/retain не должны
        # упасть на отсутствующем namespace в runtime
        await di.agent_memory_provisioner.ensure_resource_maps({_MEMORY_RESOURCE_KEY: memory_reference})

        updated_resources = dict(flow.resources)
        updated_resources[_MEMORY_RESOURCE_KEY] = memory_reference
        updated = flow.model_copy(update={"resources": updated_resources})
        _ = await FlowConfig.create_version(updated)

        logger.info("flows.lara_memory_backfill.backfilled", company_id=company_id)
        return {"company_id": company_id, "status": "backfilled"}
    finally:
        reset_context(token)
