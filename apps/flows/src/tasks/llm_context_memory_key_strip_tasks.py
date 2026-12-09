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

from apps.flows.di import Di
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.models.resource import ResourceDefinition, ResourceType
from apps.flows.src.tasks.task_names import TASK_LLM_CONTEXT_MEMORY_KEY_STRIP
from core.context import clear_context, set_context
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
        if not isinstance(node, dict):
            continue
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


def _company_context(company_id: str, user_id: str, tag: str) -> Context:
    return Context(
        user=User(user_id=user_id, name=f"User {user_id}", groups=["admin"]),
        host="system",
        session_id=f"llm_context_strip_{tag}_{company_id}",
        channel="system",
        language=Language.RU,
        active_company=Company(company_id=company_id, name=company_id, subdomain=""),
        metadata={},
    )


@platform_task(TASK_LLM_CONTEXT_MEMORY_KEY_STRIP)
async def llm_context_memory_key_strip(*, di: Di) -> JsonObject:
    """Strip ключа memory из всех поверхностей llm_context. Идемпотентно."""
    _ = di
    stats: dict[str, int] = {
        "companies": 0,
        "resource_definitions": 0,
        "flow_configs": 0,
    }

    # 1. Company.metadata['ai_providers']['llm_context']['memory']
    companies = await Company.objects.all()
    owner_by_company: dict[str, str] = {}
    for company in companies:
        if company.owner_user_id:
            owner_by_company[company.company_id] = company.owner_user_id
        metadata = company.metadata if isinstance(company.metadata, dict) else {}
        ai = metadata.get(_COMPANY_AI_METADATA_KEY)
        if not isinstance(ai, dict):
            continue
        llm_context = ai.get("llm_context")
        if not isinstance(llm_context, dict) or _MEMORY_KEY not in llm_context:
            continue
        del llm_context[_MEMORY_KEY]
        company.metadata = metadata
        _ = await Company.set(company)
        stats["companies"] += 1

    # 2-3. Поверхности в company scope — context per company, как lara_memory_backfill
    company_ids: set[str] = set()
    definitions = await ResourceDefinition.objects.all()
    flows = await FlowConfig.objects.filter(is_current=True).all()
    for definition in definitions:
        if definition.company_id:
            company_ids.add(definition.company_id)
    for flow in flows:
        if flow.company_id:
            company_ids.add(flow.company_id)

    for company_id in sorted(company_ids):
        _ = set_context(_company_context(company_id, owner_by_company.get(company_id, "system"), "scan"))
        try:
            for definition in definitions:
                if definition.company_id != company_id:
                    continue
                if definition.resource_type != ResourceType.LLM_CONTEXT:
                    continue
                config = definition.config if isinstance(definition.config, dict) else None
                if config is None or not _strip_llm_context_dict(config):
                    continue
                definition.config = config
                _ = await ResourceDefinition.set(definition)
                stats["resource_definitions"] += 1

            for flow in flows:
                if flow.company_id != company_id:
                    continue
                # mutation in-place на deepcopy: исходные rows не трогаем до save
                payload = flow.model_copy(deep=True)
                if not _strip_flow_payload(payload):
                    continue
                _ = await FlowConfig.create_version(payload)
                stats["flow_configs"] += 1
        finally:
            clear_context()

    logger.info("flows.llm_context_memory_key_strip.completed", **stats)
    return {"status": "completed", **stats}
