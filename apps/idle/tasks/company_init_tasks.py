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

import asyncio

from oxyde import atomic

from apps.flows.src.tasks.task_names import TASK_INIT_COMPANY_RESOURCES
from apps.idle.di import Di
from apps.idle.tasks.task_names import (
    TASK_CONTRACT_ARCHIVE,
    TASK_INIT_NEW_COMPANY,
    TASK_INIT_SYSTEM_COMPANY,
)
from apps.shop.tasks.task_names import SHOP_SEED_DEMO_COMPANY
from core.clients.service_client import NAMESPACE_HEADER, ServiceClient, ServiceClientError
from core.db.advisory_lock import session_advisory_lock
from core.identity.company_membership import SYSTEM_ACTOR_USER_ID
from core.identity.company_resources import enqueue_company_flows, initialize_company_memory
from core.identity.legal_access import check_workspace
from core.internal_context_headers import build_internal_context_headers
from core.logging import get_logger
from core.models.identity_models import Company, LegalRecord, PendingProposal
from core.tasks import ChildTaskFailed, platform_task, wait_task_result
from core.tasks.broker import TASK_RESULT_TTL_SECONDS
from core.types import JsonObject, require_json_object
from core.utils.time import epoch_seconds, utcnow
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


_STEPS = ("networkle", "flows", "sync", "wiki", "stock", "shop")
_CHILDREN = {"flows": TASK_INIT_COMPANY_RESOURCES, "shop": SHOP_SEED_DEMO_COMPANY}
_RECEIPT_TIMEOUT = 300.0


async def _start_step(
    client: ServiceClient, step: str, company: Company, owner: str, language: str,
) -> str | None:
    cid = company.company_id
    if step == "networkle":
        await initialize_company_memory(client, company_id=cid, owner_user_id=owner)
    elif step == "flows":
        return await enqueue_company_flows(
            client, company_id=cid, company_name=company.name, subdomain=company.subdomain or "", owner_user_id=owner,
        )
    elif step == "stock":
        _ = await initialize_company_stock(client, company_id=cid, owner_user_id=owner)
    else:
        body: JsonObject = {"company_id": cid}
        headers = build_internal_context_headers(company_id=cid, user_id=owner)
        if step == "sync":
            body["company_name"] = company.name
        elif step == "wiki":
            body["language"] = language
            headers[NAMESPACE_HEADER] = _DEFAULT_NAMESPACE_FOR_NEW_COMPANY
        elif step != "shop":
            raise ValueError(f"Unknown provisioning step {step}")
        response = await client.post(step, f"/{step}/api/v1/internal/company/init", json=body, headers=headers)
        if step == "wiki":
            # Wiki acknowledges initialization with HTTP 204.
            return None
        payload = require_json_object(response, f"{step} company/init")
        if step == "shop":
            task_id = payload.get("task_id")
            if not isinstance(task_id, str) or not task_id.strip():
                raise ValueError("shop company/init response.task_id required")
            return task_id
    return None


async def _run_step(
    client: ServiceClient, step: str, company: Company, owner: str, language: str, progress: JsonObject,
) -> None:
    cid = company.company_id
    spec = _CHILDREN.get(step)
    attempts = spec.max_retries if spec else TASK_INIT_NEW_COMPANY.max_retries
    for attempt in range(1, attempts + 1):
        try:
            receipt = progress.get(step)
            task_id = None
            if receipt is not None:
                details = require_json_object(receipt, "company initialization receipt")
                expiry = details.get("expires_at")
                if not isinstance(expiry, int) or not isinstance(details.get("task_id"), str):
                    raise ValueError("Invalid provisioning receipt")
                # The two provisioning jobs are idempotent. A lost receipt must not
                # block all future attempts after Redis has discarded its result.
                if expiry > epoch_seconds(utcnow()):
                    task_id = details["task_id"]
            if task_id is None:
                task_id = await _start_step(client, step, company, owner, language)
                if spec is None:
                    return
                progress[step] = {"task_id": task_id, "expires_at": epoch_seconds(utcnow()) + TASK_RESULT_TTL_SECONDS}
                if not await Company.record_initialization(cid, "in_progress", progress=progress):
                    raise ValueError("Inactive workspace")
            if not spec or not isinstance(task_id, str):
                raise ValueError("Invalid provisioning receipt")
            result = await wait_task_result(spec, task_id, timeout=_RECEIPT_TIMEOUT)
            if result.get("company_id") != cid or not (
                result.get("status") == "completed" or (step == "shop" and result.get("status") == "disabled")
            ):
                _ = progress.pop(step, None)
                raise ValueError(f"Unexpected {step} provisioning result")
            return
        except ChildTaskFailed:
            # Only a definitive failure permits another submission. On a timeout keep the receipt.
            _ = progress.pop(step, None)
            if attempt == attempts:
                raise
        except ServiceClientError as exc:
            if attempt == attempts or exc.status_code not in (None, 408, 429, 500, 502, 503, 504):
                raise
        logger.warning("company_init.retry", company_id=cid, step=step, attempt=attempt)
        await asyncio.sleep(1 << (attempt - 1))
        _ = await check_workspace(company, owner)


@platform_task(TASK_INIT_NEW_COMPANY)
async def initialize_new_company_task(
    company_id: str, company_name: str, subdomain: str, owner_user_id: str, language: str, *, di: Di,
) -> JsonObject:
    """Resume unfinished steps. Queuing a task does not complete the step."""
    _ = company_name, subdomain  # Use the current workspace identity on redelivery.
    async with session_advisory_lock(di.database.shared_url, "company:init", company_id, wait_timeout=60):
        current = await Company.get(company_id)
        if current and current.metadata.get("initialization_status") == "completed":
            return {"company_id": company_id, "initialization_status": "completed"}
        company = await Company.record_initialization(company_id, "in_progress")
        if not company:
            return {"company_id": company_id, "initialization_status": "skipped"}
        step = "workspace"
        progress: JsonObject = {}
        try:
            progress = require_json_object(company.metadata.get("initialization_progress", {}), "initialization_progress").copy()
            if company.owner_user_id != owner_user_id:
                raise ValueError("Company owner changed before initialization")
            _ = await check_workspace(company, owner_user_id)
            for step in _STEPS:
                if progress.get(step) is True:
                    continue
                await _run_step(di.service_client, step, company, owner_user_id, language, progress)
                progress[step] = True
                if not await Company.record_initialization(company_id, "in_progress", progress=progress):
                    raise ValueError("Inactive workspace")
                logger.info("company_init.step_done", company_id=company_id, step=step)
        except Exception as exc:
            _ = await Company.record_initialization(
                company_id, "failed", {"step": step, "error_type": type(exc).__name__}, progress=progress,
            )
            logger.exception("company_init.failed", company_id=company_id, step=step)
            raise
        _ = await Company.record_initialization(company_id, "completed")
        logger.info("company_init.completed", company_id=company_id)
        return {"company_id": company_id, "initialization_status": "completed"}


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
