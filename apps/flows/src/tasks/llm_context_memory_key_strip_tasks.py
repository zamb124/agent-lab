"""
Санитизация residue мёртвого скоупа памяти: strip ключа memory из llm_context JSON.

Ключ memory (off/session/node/flow/company) — артефакт старой инжекции истории,
не имеющий ни одного потребителя и отвергаемый строгой LLMContextPatch с
extra_forbidden. Через текущие API записать его невозможно, но данные могли
остаться с эпохи до строгой валидации — такой ключ ломает ноду в runtime.
Задача вырезает ключ из поверхностей хранения, не трогая остальные поля.
Идемпотентна: create_version дедуплицирует по content_signature, повторный
прогон не плодит версии.
"""

import asyncio

from apps.flows.di import Di
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.models.resource import ResourceDefinition, ResourceType
from apps.flows.src.tasks.task_names import TASK_LLM_CONTEXT_MEMORY_KEY_STRIP
from core.context import reset_context, set_context
from core.logging import get_logger
from core.models.context_models import Context
from core.models.i18n_models import Language
from core.models.identity_models import Company, User
from core.tasks import platform_task
from core.types import JsonObject

logger = get_logger(__name__)

_MEMORY_KEY = "memory"
_COMPANY_AI_METADATA_KEY = "ai_providers"


def _strip_llm_context_dict(raw: JsonObject) -> bool:
    """Убирает memory из llm_context-словаря in-place. True если изменено."""
    if _MEMORY_KEY in raw:
        del raw[_MEMORY_KEY]
        return True
    return False


def _strip_node_tree(nodes: dict[str, JsonObject] | None) -> bool:
    """Strip llm_context.memory внутри дерева нод (dict node_id → node config)."""
    if not isinstance(nodes, dict):
        return False
    changed = False
    for node in nodes.values():
        llm_context = node.get("llm_context")
        if isinstance(llm_context, dict) and _strip_llm_context_dict(llm_context):
            changed = True
    return changed


def _strip_flow_payload(flow: FlowConfig) -> bool:
    """Strip во всех llm_context-поверхностях flow: nodes и branches."""
    changed = _strip_node_tree(flow.nodes)
    for branch in flow.branches.values():
        if _strip_node_tree(branch.nodes):
            changed = True
    return changed


async def _strip_company(company: Company, stats: dict[str, int]) -> None:
    providers = company.metadata.get(_COMPANY_AI_METADATA_KEY)
    patch = providers.get("llm_context") if isinstance(providers, dict) else None
    if isinstance(patch, dict) and _strip_llm_context_dict(patch):
        _ = await company.save(update_fields=["metadata"])
        stats["companies"] += 1

    # The ORM binds both reads and writes to the active company.
    actor = company.owner_user_id or "system"
    token = set_context(Context(
        user=User(user_id=actor, name=f"User {actor}", groups=["admin"]),
        host="system",
        session_id=f"llm_context_strip_{company.company_id}",
        channel="system",
        language=Language.RU,
        active_company=company,
    ))
    try:
        for definition in await ResourceDefinition.objects.filter(resource_type=ResourceType.LLM_CONTEXT).all():
            if _strip_llm_context_dict(definition.config):
                _ = await definition.save(update_fields=["config"])
                stats["resource_definitions"] += 1
        for flow in await FlowConfig.objects.filter(is_current=True).all():
            if _strip_flow_payload(flow):
                _ = await FlowConfig.create_version(flow, base_version=flow.version)
                stats["flow_configs"] += 1
    finally:
        reset_context(token)


@platform_task(TASK_LLM_CONTEXT_MEMORY_KEY_STRIP)
async def llm_context_memory_key_strip(*, di: Di, company_id: str | None = None) -> JsonObject:
    """Migrate a selected company or, for the maintenance job, the full roster."""
    _ = di
    stats = {"companies": 0, "resource_definitions": 0, "flow_configs": 0}
    if company_id is not None:
        company = await Company.get(company_id)
        if company is not None:
            await _strip_company(company, stats)
    else:
        slots = asyncio.Semaphore(8)

        async def migrate(tenant: Company) -> None:
            async with slots:
                await _strip_company(tenant, stats)

        async with asyncio.TaskGroup() as group:
            for tenant in await Company.objects.all():
                _ = group.create_task(migrate(tenant))

    logger.info("flows.llm_context_memory_key_strip.completed", **stats)
    return {"status": "completed", **stats}
