"""Stable keys and safe storage of verified acquiring notifications."""

import json
import re

from core.models.identity_models.legal_record import document_digest
from core.models.payment_models import PaymentProviderType, TinkoffNotificationPayload
from core.models.payment_notification import PaymentNotification
from core.payments.orders import rubles
from core.utils.time import utcnow


def verified_event(provider_name: str, data: TinkoffNotificationPayload) -> PaymentNotification:
    """One fact per delivery key. Never persist credentials, buyer data or unverified links."""
    fiscal = data.Status == "RECEIPT"
    event = PaymentNotification(
        notification_id="", provider=PaymentProviderType.TINKOFF, provider_name=provider_name,
        transaction_id=data.OrderId, external_payment_id=data.PaymentId,
        raw_data=data.model_copy(update={"Token": "[redacted]", "TerminalKey": "[redacted]"}),
        next_attempt_at=utcnow(),
    )
    link = event.receipt_link() if fiscal else None
    event.raw_data.Url = link.url if link else None
    # A correction of the amount or kind must not be swallowed by a previous malformed delivery.
    key = (provider_name, data.OrderId, data.PaymentId)
    if fiscal:
        reference = (
            (str(data.FnNumber), str(data.FiscalDocumentNumber)) if data.FnNumber and data.FiscalDocumentNumber
            else (data.Type, event.raw_data.Url, data.ReceiptDatetime)
        )
        identity = (*key, reference, data.Amount, event.receipt_refund(), bool(link))
    else:
        identity = (*key, data.Status, data.Amount, data.Success, data.ErrorCode)
    prefix = "fiscal_" if fiscal else "bank_"
    event.notification_id = prefix + document_digest(json.dumps(identity, separators=(",", ":")))
    return event


_REVIEW_REASONS = {
    "unknown_receipt_type": "Касса передала неизвестный вид чека",
    "unknown_status": "Банк передал неизвестный статус",
    "missing_order": "В Linnex нет заказа",
    "operation_mismatch": "Банковская операция не совпала с заказом",
    "amount_mismatch": "Суммы не совпали",
    "confirmation_conflict": "После отказа пришло подтверждение",
    "inconsistent_status": "Банк передал противоречивый результат",
    "duplicate_claim": "Операция уже привязана к другому заказу",
    "partial_return": "Нужно сверить сумму возврата",
    "receipt_unavailable": "Касса не передала доступную копию чека",
}


def payment_case(
    *, order_id: str, payment_id: str, amount_kopecks: int, issue: str,
    refund_receipt: bool | None = None, expected_kopecks: int | None = None,
) -> tuple[str, str, str]:
    """One case for a missing copy and a failed delivery of the same kind for this order."""
    case_kind = "receipt_unavailable" if refund_receipt is not None else issue
    identity = (order_id, payment_id, case_kind, refund_receipt)
    reference = document_digest(json.dumps(identity, separators=(",", ":")))[:32]
    source = "Платёж"
    if refund_receipt is not None:
        source = "Чек возврата" if refund_receipt else "Чек"
    amount = rubles(amount_kopecks)
    title = f"{source} · {amount} ₽ · {_REVIEW_REASONS[issue]}"
    order = order_id if re.fullmatch(r"[a-zA-Z0-9_:-]{1,50}", order_id) else "уточнить в банке"
    bank = payment_id if re.fullmatch(r"[0-9]{1,32}", payment_id) else "уточнить в банке"
    action = (
        "Проверьте документ в кассе и запросите копию. Не формируйте чек повторно."
        if refund_receipt is not None else
        "Сверьте списания и возвраты в банке с историей пополнений. Не проводите платёж грантом."
    )
    description = ""
    if expected_kopecks is not None and expected_kopecks != amount_kopecks:
        description = f"В заказе {rubles(expected_kopecks)} ₽\nВ уведомлении {amount} ₽\n\n"
    description += f"Заказ {order}\nОперация Т-Банка {bank}"
    description += f"\n\n{action} Укажите результат сверки при закрытии задачи."
    return reference, title, description
