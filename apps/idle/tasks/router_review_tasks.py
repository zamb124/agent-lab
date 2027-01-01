"""Report uncertain Router outcomes to the existing System reconciliation queue."""

from datetime import timedelta

from apps.idle.di import Di
from apps.idle.tasks.task_names import TASK_ROUTER_REVIEW_TICK
from core.logging import get_logger
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.models.identity_models.legal_record import document_digest
from core.models.router_operation import RouterOperation
from core.tasks import platform_task
from core.worktracker.service import WorkItemService

logger = get_logger(__name__)


async def open_review_case(operation: RouterOperation, work_items: WorkItemService) -> str:
    """One deterministic System case even if the worker dies before the shared acknowledgement."""
    reference = operation.operation_id
    if operation.receipt is None:
        reason = "Ждём подтверждения расхода" if operation.pending_receipt else "Нет квитанции о расходе"
    elif operation.receipt.get("outcome") == "unknown":
        reason = "Неизвестен результат запроса"
    else:
        reason = "Не удалось подтвердить стоимость"
    amount = format(operation.held_rub, "f").replace(".", ",")
    if "," in amount:
        amount = amount.rstrip("0").rstrip(",")
    ticket = await work_items.open_payment_case(
        reference=document_digest(f"router/{reference}")[:32],
        title=f"ИИ · {reason} · {reference[:8].upper()}",
        description=(
            f"Операция {reference}. При создании задачи в резерве было {amount} ₽.\n\n"
            "Проверьте текущий статус в журнале биллинга. Если расчёт уже завершён, закройте задачу. "
            "Иначе сверьте расход с данными поставщика. Не отправляйте запрос к модели повторно. "
            "Закрытие задачи не меняет баланс."
        ),
        due_date=operation.created_at + timedelta(minutes=35),
    )
    return ticket.work_item_id


@platform_task(TASK_ROUTER_REVIEW_TICK)
async def router_review_tick(
    schedule_task_id: str | None = None, company_id: str | None = None, *, di: Di,
) -> dict[str, int]:
    _ = schedule_task_id
    tenant = None if company_id == SYSTEM_COMPANY_ID else company_id
    stats = await di.billing_service.flag_overdue_router_operations(company_id=tenant)
    # A previous invocation may have stopped after flagging or after creating the ticket.
    for operation_id in await RouterOperation.claim_review_delivery_by_retry_at_asc(tenant):
        try:
            current = await RouterOperation.get(operation_id)
            if current is None or current.state != "reconciliation" or current.review_reported_at is not None:
                continue
            ticket_id = await open_review_case(current, di.work_items)
            await RouterOperation.acknowledge_review(operation_id, ticket_id)
        except Exception as exc:
            logger.error("router.review_delivery_failed", operation_id=operation_id, reason=type(exc).__name__)
    return stats
