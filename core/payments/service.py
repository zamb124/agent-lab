"""
Сервис для обработки платежей и пополнения баланса компаний.
"""

import json
import re
import uuid

import httpx2
from oxyde import atomic

from core.clients.payment.base_provider import (
    PaymentRequest,
    WebhookVerificationResult,
)
from core.clients.payment.tinkoff_provider import TinkoffProvider
from core.clients.payment.tinkoff_token import (
    TINKOFF_ORDER_ID_MAX_LEN,
    TINKOFF_TRANSACTION_SUFFIX_HEX_LEN,
    rubles_to_kopecks,
)
from core.context import require_context
from core.errors.boundary import PlatformConflictError
from core.logging import get_logger
from core.models.identity_models import Company, User
from core.models.identity_models.legal_record import document_digest
from core.models.payment_models import (
    INVOICE_NUMBER,
    BalanceGrantResult,
    CreatePaymentResponse,
    PaymentConfirmation,
    PaymentProviderType,
    PaymentStatus,
    PaymentSyncOperation,
    ReceiptTerms,
    TinkoffNotificationPayload,
)
from core.models.payment_notification import PaymentNotification
from core.models.payment_transaction import PaymentTransaction
from core.payments.checkout import receipt_email, reserve_checkout
from core.payments.invoices import invoice_for
from core.payments.orders import verified_order
from core.short_links.service import require_platform_public_base_url
from core.types import JsonObject
from core.utils.domain import build_company_subdomain_absolute_url, get_protocol
from core.utils.time import utcnow

logger = get_logger(__name__)


def generate_payment_transaction_id(company_id: str) -> str:
    clean_company_id = company_id.strip()
    if clean_company_id == "":
        raise ValueError("company_id is required")
    if ":" in clean_company_id:
        raise ValueError("company_id must not contain ':'")
    suffix_len = TINKOFF_TRANSACTION_SUFFIX_HEX_LEN
    max_suffix = TINKOFF_ORDER_ID_MAX_LEN - len(clean_company_id) - 1
    if max_suffix < 8:
        raise ValueError(
            f"company_id too long for Tinkoff OrderId limit {TINKOFF_ORDER_ID_MAX_LEN}: "
            + clean_company_id
        )
    if suffix_len > max_suffix:
        suffix_len = max_suffix
    transaction_id = f"{clean_company_id}:{uuid.uuid4().hex[:suffix_len]}"
    if len(transaction_id) > TINKOFF_ORDER_ID_MAX_LEN:
        raise ValueError(
            f"transaction_id length {len(transaction_id)} exceeds Tinkoff OrderId limit "
            + str(TINKOFF_ORDER_ID_MAX_LEN)
        )
    return transaction_id


def _payment_provider_type(provider_name: str) -> PaymentProviderType:
    if provider_name in ("tinkoff", "tinkoff_main"):
        return PaymentProviderType.TINKOFF
    if provider_name == "grant":
        return PaymentProviderType.GRANT
    raise ValueError(f"Unknown provider: {provider_name}")


def payment_browser_return_url(
    *,
    host: str,
    company_subdomain: str,
    payment_result: str,
    transaction_id: str,
) -> str:
    if host.strip() == "":
        raise ValueError("host is required for payment redirects")
    if company_subdomain.strip() == "":
        raise ValueError("company.subdomain is required for payment redirects")
    if payment_result not in ("success", "fail"):
        raise ValueError(f"unsupported payment_result: {payment_result}")
    if transaction_id.strip() == "":
        raise ValueError("transaction_id is required for payment redirects")
    return build_company_subdomain_absolute_url(
        host_header=host,
        url_scheme=get_protocol(host),
        path="/billing",
        query=f"payment={payment_result}&transaction_id={transaction_id}",
        company_subdomain=company_subdomain,
    )


class PaymentService:
    """Сервис для работы с платежами"""

    async def create_payment(
        self,
        company: Company,
        user: User,
        payment: PaymentConfirmation,
        provider: TinkoffProvider | None,
    ) -> CreatePaymentResponse:
        host = require_context().host
        amount = payment.amount
        if provider is None:
            number = "LX-" + payment.quote_id.upper()
            invoice, _ = await reserve_checkout(company, user, payment, None, number)
            if invoice.status not in (PaymentStatus.PENDING, PaymentStatus.SUCCESS):
                raise PlatformConflictError("Check the existing order", error_code="order_in_progress")
            archive = await invoice_for(invoice)
            return CreatePaymentResponse(
                payment_purpose=archive.purpose if invoice.status == PaymentStatus.PENDING else None,
                transaction_id=invoice.transaction_id, payment_url=f"/frontend/api/billing/invoices/{number}",
                provider=PaymentProviderType.INVOICE.value, status=invoice.status.value, amount=invoice.amount,
            )
        transaction_id = generate_payment_transaction_id(company.company_id)

        logger.info(
            "payments.create_requested",
            company_id=company.company_id,
            user_id=user.user_id,
            amount=amount,
            provider=provider.provider_name,
        )

        if company.subdomain is None:
            raise ValueError("company.subdomain is required for payment redirects")
        success_url = payment_browser_return_url(
            host=host,
            company_subdomain=company.subdomain,
            payment_result="success",
            transaction_id=transaction_id,
        )
        fail_url = payment_browser_return_url(
            host=host,
            company_subdomain=company.subdomain,
            payment_result="fail",
            transaction_id=transaction_id,
        )
        public_base = require_platform_public_base_url()
        notification_url = f"{public_base}/api/v1/payments/webhook/{provider.registry_name}"

        payment_request = PaymentRequest(
            amount=amount,
            company_id=company.company_id,
            user_id=user.user_id,
            transaction_id=transaction_id,
            success_url=success_url,
            fail_url=fail_url,
            notification_url=notification_url,
            customer_email=receipt_email(user, payment),
            language="ru",
            metadata={},
        )
        transaction, reserved = await reserve_checkout(company, user, payment, provider, transaction_id)
        if reserved:
            _, terms = await verified_order(transaction)
            payment_request.receipt = ReceiptTerms.model_validate(terms["receipt"])
            if terms.get("inn"):
                payment_request.customer_name = str(terms["buyer"])
                payment_request.customer_inn = str(terms["inn"])
            try:
                payment_response = await provider.create_payment(payment_request)
            except (httpx2.HTTPError, OSError) as exc:
                logger.warning("payments.init_uncertain", transaction_id=transaction_id, reason=type(exc).__name__)
                raise PlatformConflictError("Check the existing order", error_code="order_in_progress") from exc
            if not payment_response.external_payment_id:
                raise ValueError("Payment identifier missing")
            transaction = await PaymentTransaction.bind_checkout(
                transaction_id, payment_response.external_payment_id, payment_response.payment_url,
            )
        if transaction.status != PaymentStatus.PENDING or not transaction.payment_url:
            raise PlatformConflictError("Check the existing order", error_code="order_in_progress")
        return CreatePaymentResponse(
            transaction_id=transaction.transaction_id,
            payment_url=transaction.payment_url,
            provider=provider.provider_name,
            status=transaction.status.value,
            amount=amount,
        )

    async def apply_balance_grant(
        self,
        *,
        company_id: str,
        amount: float,
        grantor_user_id: str,
        operation_id: uuid.UUID,
        note: str | None = None,
    ) -> BalanceGrantResult:
        """
        Начисление баланса без платёжного провайдера (грант из админки system).
        Транзакция сразу success; источник — payment_provider=grant.
        """
        if amount < 0.01:
            raise ValueError("amount must be at least 0.01")
        now = utcnow()
        transaction_id = f"{company_id}:grant-{operation_id.hex}"
        meta: JsonObject = {
            "granted_by_user_id": grantor_user_id,
        }
        if note is not None and note != "":
            meta["note"] = note
        transaction = PaymentTransaction(
            transaction_id=transaction_id,
            company_id=company_id,
            user_id=grantor_user_id,
            amount=amount,
            status=PaymentStatus.SUCCESS,
            payment_provider=PaymentProviderType.GRANT,
            external_payment_id=None,
            payment_url=None,
            created_at=now,
            completed_at=now,
            metadata=meta,
        )
        # A retry may arrive while the first grant is committing. Serialize before
        # looking for the operation so both calls observe the same result.
        async with atomic(using="shared"):
            company = await Company.lock_by_id(company_id)
            existing = await PaymentTransaction.by_transaction_id(transaction_id)
            if existing is None:
                credited = await PaymentTransaction.finalize_credit(transaction)
                if credited is None:
                    raise RuntimeError("Grant was not posted")
                company = credited
            elif (existing.payment_provider != PaymentProviderType.GRANT or not existing.balance_applied
                  or existing.user_id != grantor_user_id or existing.amount != amount or existing.metadata != meta):
                raise PlatformConflictError("Grant operation mismatch", error_code="idempotency_key_reused")
        logger.info(
            "payments.balance_grant_applied",
            company_id=company_id,
            amount=round(amount, 2),
            grantor_user_id=grantor_user_id,
            transaction_id=transaction_id,
        )
        return BalanceGrantResult(
            transaction_id=transaction_id,
            company_id=company_id,
            amount=amount,
            balance=company.balance,
        )

    async def process_webhook(
        self,
        verification_result: WebhookVerificationResult,
        provider_name: str,
        raw_data: TinkoffNotificationPayload,
    ) -> None:
        logger.info(
            "payments.webhook_processing",
            provider=provider_name,
            transaction_id=verification_result.transaction_id,
            amount=verification_result.amount,
            status=verification_result.status,
        )

        if not verification_result.is_valid:
            raise ValueError("Payment notification was not verified")
        notification_id = f"notif_{uuid.uuid4().hex[:16]}"
        provider_type = _payment_provider_type(provider_name)
        notification = PaymentNotification(
            notification_id=notification_id,
            provider=provider_type,
            transaction_id=verification_result.transaction_id,
            external_payment_id=verification_result.external_payment_id,
            raw_data=raw_data.model_copy(update={"Token": "[redacted]"}),
            processed=False,
        )

        transaction_id = verification_result.transaction_id
        amount = verification_result.amount
        status = verification_result.status
        if transaction_id is None or transaction_id == "":
            raise ValueError("Payment webhook missing transaction_id")
        if amount is None:
            raise ValueError("Payment webhook missing amount")
        if status is None or status == "":
            raise ValueError("Payment webhook missing status")

        if status == "receipt":
            await self._record_receipt(notification, provider_name)
            return

        _ = await PaymentNotification.set(notification)

        if ":" not in transaction_id:
            logger.warning(
                "payments.webhook_unknown_order_id",
                transaction_id=transaction_id,
            )
            notification.processed = True
            _ = await PaymentNotification.set(notification)
            return

        transaction = await self.get_transaction(transaction_id)

        if transaction is None:
            logger.warning(
                "payments.webhook_unknown_order_id",
                transaction_id=transaction_id,
            )
            notification.processed = True
            _ = await PaymentNotification.set(notification)
            return

        if (transaction.payment_provider != provider_type
                or transaction.metadata.get("provider", provider_name) != provider_name
                or not verification_result.external_payment_id
                or transaction.external_payment_id and transaction.external_payment_id != verification_result.external_payment_id):
            raise ValueError("Payment webhook order mismatch")
        if status in (PaymentStatus.SUCCESS.value, PaymentStatus.REFUNDED.value, PaymentStatus.REVIEW.value):
            if not raw_data.Success or raw_data.ErrorCode != "0":
                raise ValueError("Bank operation was not successful")
        if status in (PaymentStatus.REFUNDED.value, PaymentStatus.REVIEW.value):
            transaction.external_payment_id = verification_result.external_payment_id
            _ = await self._apply_return(transaction, PaymentStatus(status), amount)
            notification.processed = True
            _ = await PaymentNotification.set(notification)
            return
        if transaction.amount != amount or raw_data.Amount != rubles_to_kopecks(transaction.amount):
            raise ValueError(
                "Payment webhook amount mismatch: "
                + f"transaction={transaction.amount} webhook={amount}"
            )

        if status == PaymentStatus.PENDING.value:
            notification.processed = True
            _ = await PaymentNotification.set(notification)
            return

        if transaction.status == PaymentStatus.FAILED and status == PaymentStatus.SUCCESS.value:
            logger.warning("payments.contradictory_confirmation", transaction_id=transaction_id)
            _ = await PaymentTransaction.finalize_credit(transaction)
        if transaction.status != PaymentStatus.PENDING:
            logger.warning(
                "payments.transaction_already_processed",
                transaction_id=transaction.transaction_id,
                status=transaction.status,
            )
            notification.processed = True
            _ = await PaymentNotification.set(notification)
            return

        transaction.external_payment_id = verification_result.external_payment_id
        transaction.completed_at = utcnow()

        if status == PaymentStatus.FAILED.value:
            transaction.status = PaymentStatus.FAILED
            await self.close_unsuccessful_payment(transaction)
            notification.processed = True
            _ = await PaymentNotification.set(notification)
            return

        if status != PaymentStatus.SUCCESS.value:
            raise ValueError(f"Unexpected payment webhook status: {status}")

        transaction.status = PaymentStatus.SUCCESS
        balance_updated = await self.finalize_successful_payment(transaction)

        notification.processed = True
        _ = await PaymentNotification.set(notification)

        if not balance_updated:
            return

        logger.info(
            "payments.payment_processed",
            transaction_id=transaction.transaction_id,
            company_id=transaction.company_id,
            amount=transaction.amount,
        )

    async def _record_receipt(self, notification: PaymentNotification, provider_name: str) -> None:
        """A fiscal notification can precede CONFIRMED. It can never post a credit or a refund."""
        data = notification.raw_data
        if (data.Status != "RECEIPT" or notification.provider != PaymentProviderType.TINKOFF
                or data.OrderId != notification.transaction_id or data.PaymentId != notification.external_payment_id):
            raise ValueError("Invalid receipt notification")
        if ":" not in data.OrderId:
            logger.warning("payments.unknown_receipt")
            return
        transaction = await self.get_transaction(data.OrderId)
        if transaction is None:
            logger.warning("payments.unknown_receipt")
            return
        if (transaction.payment_provider != notification.provider
                or transaction.metadata.get("provider", provider_name) != provider_name
                or transaction.external_payment_id and transaction.external_payment_id != data.PaymentId
                or data.Amount < 0 or data.Amount > rubles_to_kopecks(transaction.amount)):
            raise ValueError("Receipt does not match payment")
        link = notification.receipt_link()
        if not link:
            logger.warning("payments.fiscal_receipt_unavailable", transaction_id=data.OrderId)
        reference = (
            (str(data.FnNumber), str(data.FiscalDocumentNumber)) if data.FnNumber and data.FiscalDocumentNumber
            else (data.Type, data.Url, data.ReceiptDatetime)
        )
        identity = (provider_name, data.OrderId, data.PaymentId, reference, bool(link))
        notification.notification_id = "fiscal_" + document_digest(json.dumps(identity, separators=(",", ":")))
        notification.processed = True
        notification.raw_data = data.model_copy(update={"TerminalKey": "[redacted]", "Url": link.url if link else None})
        _ = await PaymentNotification.set(notification)

    async def get_transaction(self, transaction_id: str) -> PaymentTransaction | None:
        """Получает транзакцию по ID"""
        if ":" not in transaction_id and not re.fullmatch(INVOICE_NUMBER, transaction_id):
            raise ValueError("Expected a company-prefixed transaction ID or invoice number")
        return await PaymentTransaction.by_transaction_id(transaction_id)

    async def close_unsuccessful_payment(self, transaction: PaymentTransaction) -> None:
        if transaction.status != PaymentStatus.FAILED:
            raise ValueError("Expected failed payment")
        _ = await PaymentTransaction.close_pending(transaction)

    @staticmethod
    async def _apply_return(transaction: PaymentTransaction, status: PaymentStatus, amount: float) -> bool:
        full = status == PaymentStatus.REFUNDED and transaction.amount == amount
        if not full:
            logger.warning("payments.return_requires_review", transaction_id=transaction.transaction_id)
        return await PaymentTransaction.apply_return(
            transaction, full=full, reported_kopecks=rubles_to_kopecks(amount),
        )

    async def apply_sync_operation(
        self,
        transaction: PaymentTransaction,
        operation: PaymentSyncOperation,
    ) -> bool:
        if transaction.payment_provider != PaymentProviderType.TINKOFF:
            raise ValueError("This order does not support acquiring sync")
        if operation.transaction_id != transaction.transaction_id or operation.amount is None:
            raise ValueError("Bank operation does not match the order")
        operation_id = operation.operation_id
        if operation_id is None or operation_id.strip() == "":
            raise ValueError("payment sync operation_id is required")
        if transaction.external_payment_id and transaction.external_payment_id != operation_id:
            raise ValueError("Bank payment identifier mismatch")
        transaction.external_payment_id = operation_id
        if operation.status in (PaymentStatus.REFUNDED, PaymentStatus.REVIEW):
            return await self._apply_return(transaction, operation.status, operation.amount)
        if operation.amount != transaction.amount:
            raise ValueError("Bank operation does not match the order")
        if transaction.status not in (PaymentStatus.PENDING, PaymentStatus.FAILED):
            return False
        transaction.completed_at = utcnow()
        if operation.status == PaymentStatus.SUCCESS:
            transaction.status = PaymentStatus.SUCCESS
            return await self.finalize_successful_payment(transaction, bank_reconciled=True)
        if operation.status == PaymentStatus.FAILED:
            transaction.status = operation.status
            return await PaymentTransaction.close_pending(transaction)
        raise ValueError(f"unexpected payment sync status: {operation.status.value}")

    async def finalize_successful_payment(
        self, transaction: PaymentTransaction, *, bank_reconciled: bool = False,
    ) -> bool:
        """
        Атомарно фиксирует успешную транзакцию и зачисляет средства.

        Запись транзакции, claim внешней операции и изменение баланса выполняются в
        одной DB-транзакции. Повторные webhook/sync вызовы возвращают False после
        проверки balance_applied под row lock.
        """
        company = await PaymentTransaction.finalize_credit(transaction, bank_reconciled=bank_reconciled)
        if company is None:
            logger.warning(
                "payments.balance_already_applied",
                transaction_id=transaction.transaction_id,
                company_id=transaction.company_id,
                amount=transaction.amount,
            )
            return False
        logger.info(
            "payments.balance_updated",
            company_id=transaction.company_id,
            balance_before=round(company.balance - transaction.amount, 2),
            balance_after=round(company.balance, 2),
            delta=round(transaction.amount, 2),
        )
        return True
