"""
Оркестрация инициализации компаний через idle_worker.

Контракт
--------
- Новая компания: `apps/frontend/api/companies.py::create_company` создаёт
  `Company` в БД и сразу отвечает владельцу. Дальше — `company_init_new_company`
  с `Company.metadata.initialization_status`.
- System bootstrap: при старте `idle_worker` ставится `company_init_system` —
  только `POST /flows/api/v1/internal/company/init` для `company_id=system`
  (без sync-канала). Тяжёлый init в HTTP-процессе flows запрещён.

Статусы новой компании:
- `pending`     — задача зашедулена, ещё не отработала.
- `in_progress` — задача начала работу.
- `completed`   — все шаги успешны.
- `failed`      — после исчерпания retry; `initialization_error` для UI-баннера.
"""

from __future__ import annotations

from oxyde import atomic

from apps.idle.di import Di
from apps.idle.tasks.task_names import (
    TASK_CONTRACT_ARCHIVE,
    TASK_INIT_NEW_COMPANY,
    TASK_INIT_SYSTEM_COMPANY,
)
from core.clients.service_client import NAMESPACE_HEADER, ServiceClient, ServiceClientError
from core.identity.company_membership import SYSTEM_ACTOR_USER_ID
from core.identity.company_resources import enqueue_company_flows, initialize_company_resources
from core.identity.legal_access import check_workspace
from core.internal_context_headers import build_internal_context_headers
from core.logging import get_logger
from core.models.identity_models import Company, LegalRecord, PendingProposal
from core.tasks import platform_task
from core.types import JsonObject, require_json_object
from core.worktracker.service import WorkItemService

logger = get_logger(__name__)

_DEFAULT_NAMESPACE_FOR_NEW_COMPANY = "default"
_SYSTEM_COMPANY_ID = "system"
_SYSTEM_COMPANY_NAME = "System"
_SYSTEM_COMPANY_SUBDOMAIN = "system"
_SYSTEM_USER_ID = "system"


async def initialize_company_stock(
    client: ServiceClient, *, company_id: str, owner_user_id: str,
) -> JsonObject:
    """Provision virtual locations and units for the owner of a new company."""
    response = await client.post(
        "stock",
        "/stock/api/v1/internal/company/init",
        json={"company_id": company_id},
        headers=build_internal_context_headers(company_id=company_id, user_id=owner_user_id),
    )
    return require_json_object(response, "stock /stock/api/v1/internal/company/init response")


@platform_task(TASK_INIT_NEW_COMPANY)
async def initialize_new_company_task(
    company_id: str,
    company_name: str,
    subdomain: str,
    owner_user_id: str,
    language: str,
    *,
    di: Di,
) -> JsonObject:
    """
    Инициализирует только что созданную компанию.

    Шаги:
    1. networkle: системные типы, шаблоны, personal namespace.
    2. flows: постановка задачи создания агентов и инструментов.
    3. sync: `/sync/api/v1/internal/company/init` — создаёт дефолтный topic-канал.
    4. wiki: стартовая страница и примеры в общем пространстве.
    5. stock: `/stock/api/v1/internal/company/init` — виртуальные локации и ЕИ.
    6. shop: `/shop/api/v1/internal/company/init` — ставит сид demo-витрин в очередь.

    Каждая ошибка peer-сервиса пробрасывается → TaskIQ retry. После исчерпания
    retry — задача падает, `Company.metadata.initialization_status` = "failed".
    """
    service_client = di.service_client

    company = await Company.record_initialization(company_id, "in_progress")
    if company is None:
        logger.info("company_init.inactive", company_id=company_id)
        return {"company_id": company_id, "initialization_status": "skipped"}
    if company.owner_user_id != owner_user_id:
        raise ValueError("Company owner changed before initialization")
    _ = await check_workspace(company, owner_user_id)

    try:
        flows_task_id = await initialize_company_resources(
            service_client,
            company_id=company_id,
            company_name=company_name,
            subdomain=subdomain,
            owner_user_id=owner_user_id,
        )
        logger.info("company_init.flows_init_done", company_id=company_id, flows_task_id=flows_task_id)

        channel_response = await service_client.post(
            "sync",
            "/sync/api/v1/internal/company/init",
            json={
                "company_id": company_id,
                "company_name": company_name,
            },
            headers=build_internal_context_headers(
                company_id=company_id,
                user_id=owner_user_id,
            ),
        )
        channel_payload = require_json_object(
            channel_response, "sync /sync/api/v1/internal/company/init response"
        )
        logger.info(
            "company_init.sync_init_done",
            company_id=company_id,
            topic_channel_id=channel_payload.get("topic_channel_id"),
            support_channel_id=channel_payload.get("support_channel_id"),
        )

        _ = await service_client.post(
            "wiki",
            "/wiki/api/v1/internal/company/init",
            json={"company_id": company_id, "language": language},
            headers={
                **build_internal_context_headers(company_id=company_id, user_id=owner_user_id),
                NAMESPACE_HEADER: _DEFAULT_NAMESPACE_FOR_NEW_COMPANY,
            },
        )
        logger.info("company_init.wiki_init_done", company_id=company_id)

        stock_init_payload = await initialize_company_stock(
            service_client, company_id=company_id, owner_user_id=owner_user_id,
        )
        logger.info(
            "company_init.stock_init_done",
            company_id=company_id,
            result=stock_init_payload.get("result"),
        )

        shop_response = await service_client.post(
            "shop",
            "/shop/api/v1/internal/company/init",
            json={"company_id": company_id},
            headers=build_internal_context_headers(
                company_id=company_id,
                user_id=owner_user_id,
            ),
        )
        shop_init_payload = require_json_object(
            shop_response, "shop /shop/api/v1/internal/company/init response"
        )
        logger.info(
            "company_init.shop_init_scheduled",
            company_id=company_id,
            task_id=shop_init_payload.get("task_id"),
        )
    except ServiceClientError as service_error:
        _ = await Company.record_initialization(
            company_id=company_id,
            status="failed",
            error_details={
                "error_type": type(service_error).__name__,
                "error_message": str(service_error),
            },
        )
        logger.error(
            "company_init.failed",
            company_id=company_id,
            error_message=str(service_error),
            exc_info=True,
        )
        raise

    _ = await Company.record_initialization(company_id=company_id, status="completed")
    logger.info("company_init.completed", company_id=company_id)
    return {
        "company_id": company_id,
        "initialization_status": "completed",
    }


@platform_task(TASK_INIT_SYSTEM_COMPANY)
async def initialize_system_company_task(*, di: Di) -> JsonObject:
    """
    Bootstrap компании system: tools/flows/MCP через flows_worker.

    Вызывается из `idle_worker_startup` (enqueue only). Sync-канал не создаётся.
    """
    service_client = di.service_client

    try:
        flows_task_id = await enqueue_company_flows(
            service_client,
            company_id=_SYSTEM_COMPANY_ID,
            company_name=_SYSTEM_COMPANY_NAME,
            subdomain=_SYSTEM_COMPANY_SUBDOMAIN,
            owner_user_id=_SYSTEM_USER_ID,
        )
    except ServiceClientError as service_error:
        logger.error(
            "company_init.system_failed",
            company_id=_SYSTEM_COMPANY_ID,
            error_message=str(service_error),
            exc_info=True,
        )
        raise

    logger.info(
        "company_init.system_done",
        company_id=_SYSTEM_COMPANY_ID,
        flows_task_id=flows_task_id,
    )
    return {
        "company_id": _SYSTEM_COMPANY_ID,
        "flows_task_id": flows_task_id,
        "initialization_status": "enqueued",
    }


async def file_contract(reference: str, work_items: WorkItemService) -> bool:
    """Create the deterministic ticket before acknowledging delivery in the shared journal."""
    receipt = await LegalRecord.get(reference)
    if not receipt or receipt.purpose != "accepted":
        raise ValueError("Missing workspace receipt")
    offer = await receipt.original()
    ticket = await work_items.archive_contract(offer.record_id)
    async with atomic(using="shared"):
        _ = await LegalRecord.lock(reference)
        if await LegalRecord.get("filed:" + reference) is not None:
            return False
        _ = await LegalRecord.append(
            record_id="filed:" + reference, actor_id=SYSTEM_ACTOR_USER_ID,
            purpose="filed", subject_id=reference, host=receipt.host,
            data={"receipt_sha256": receipt.digest, "ticket": ticket.work_item_id},
        )
        return True


@platform_task(TASK_CONTRACT_ARCHIVE)
async def file_accepted_contracts(
    schedule_task_id: str | None = None, company_id: str | None = None, *, di: Di,
) -> dict[str, int]:
    """Recover from either database being unavailable. One immutable receipt maps to one closed task."""
    _ = schedule_task_id, company_id
    filed = 0
    for reference in await LegalRecord.unfiled_by_recorded_at_and_record_id_asc(100):
        try:
            if await file_contract(reference, di.work_items):
                filed += 1
        except Exception:
            logger.exception("idle.contract_archive_failed", receipt_id=reference)
    return {"filed": filed, "expired": await PendingProposal.purge_expired_by_expires_at_and_proposal_id_asc()}
