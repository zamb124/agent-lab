"""
Сервис синхронизации транзакций с платежными провайдерами.
"""

from datetime import datetime, timedelta

import httpx2

from core.clients.payment.factory import PaymentProviderFactory
from core.config.models import PaymentProvidersConfig
from core.logging import get_logger
from core.models.payment_models import (
    PaymentProviderSyncStats,
    PaymentProviderType,
    PaymentStatus,
    PaymentSyncAllCompaniesStats,
    PaymentSyncCandidate,
    PaymentSyncStats,
)
from core.models.payment_transaction import PaymentTransaction
from core.utils.chunked_async import run_bounded_map
from core.utils.time import utcnow

from .service import PaymentService

logger = get_logger(__name__)


class PaymentSyncService:
    """Сверка пополнений и возвратов при пропуске уведомлений банка."""

    def __init__(
        self,
        payment_service: PaymentService,
        payment_providers: PaymentProvidersConfig,
    ) -> None:
        if payment_providers.sync_pending_max_age_hours <= 0:
            raise ValueError(
                "payment_providers.sync_pending_max_age_hours must be greater than 0."
            )
        if payment_providers.sync_check_order_limit <= 0:
            raise ValueError("payment_providers.sync_check_order_limit must be greater than 0.")
        self._payment_service: PaymentService = payment_service
        self._payment_providers: PaymentProvidersConfig = payment_providers
        self.sync_enabled: bool = payment_providers.sync_enabled

    async def sync_pending_transactions(self, company_id: str) -> PaymentSyncStats:
        clean_company_id = company_id.strip()
        if clean_company_id == "":
            raise ValueError("company_id is required")
        stats, _company_ids = await self._sync_company(clean_company_id)
        return stats

    async def sync_all_companies(self) -> PaymentSyncAllCompaniesStats:
        if not self._payment_providers.sync_enabled:
            logger.debug("payments.pending")
            return PaymentSyncAllCompaniesStats(
                companies_checked=0,
                total_pending=0,
                total_found=0,
                total_updated=0,
            )
        if not PaymentProviderFactory.get_available_providers():
            PaymentProviderFactory.initialize(self._payment_providers)
        logger.info("payments.event")
        stats, company_ids = await self._sync_company(None)
        total_stats = PaymentSyncAllCompaniesStats(
            companies_checked=len(company_ids),
            total_pending=stats.total_pending,
            total_found=stats.found,
            total_updated=stats.updated,
        )
        if total_stats.total_updated > 0 or total_stats.total_pending > 0:
            logger.info(
                "payments.pending",
                companies_checked=total_stats.companies_checked,
                pending=total_stats.total_pending,
                total_updated=total_stats.total_updated,
            )
        else:
            logger.debug("payments.pending")
        return total_stats

    async def _sync_company(self, company_id: str | None) -> tuple[PaymentSyncStats, set[str]]:
        orders = await PaymentTransaction.due_for_reconciliation_by_due_at_asc(
            company_id, utcnow(), self._payment_providers.sync_check_order_limit,
        )
        results = await run_bounded_map(orders, self._check_order, max_concurrent=4)
        counts = PaymentProviderSyncStats(
            checked=sum(checked for checked, _, _ in results),
            found=sum(found for _, found, _ in results),
        )
        stats = PaymentSyncStats(
            total_pending=sum(t.status == PaymentStatus.PENDING for t in orders),
            checked=counts.checked, found=counts.found,
            updated=sum(updated for _, _, updated in results),
            by_provider={PaymentProviderType.TINKOFF: counts} if orders else {},
        )
        return stats, {order.company_id for order in orders}

    async def _check_order(self, order: PaymentTransaction) -> tuple[bool, bool, bool]:
        """One lease and one CheckOrder. No database lock is held during the bank request."""
        now = utcnow()
        lease = now + timedelta(minutes=5)
        if not await order.reserve_bank_check(lease):
            return False, False, False
        key = order.transaction_id
        stale = now - order.created_at >= timedelta(hours=self._payment_providers.sync_pending_max_age_hours)
        due: datetime | None = now + timedelta(hours=6) if stale else now
        checked = False
        try:
            name = order.metadata.get("provider")
            provider = (
                PaymentProviderFactory.get_provider(name) if isinstance(name, str)
                else PaymentProviderFactory.get_default_provider()
            )
            if provider is None:
                logger.error("payments.sync_provider_missing", transaction_id=key)
                return False, False, False
            candidate = PaymentSyncCandidate(
                transaction_id=key, amount=float(order.amount), created_at=order.created_at,
                external_payment_id=order.external_payment_id,
            )
            checked = True
            operations = await provider.sync_pending_transactions([candidate])
            if not operations:
                if stale:
                    logger.warning("payments.bank_confirmation_overdue", transaction_id=key)
                return True, False, False
            if len(operations) != 1 or operations[0].transaction_id != key:
                raise ValueError("Unexpected order returned by bank")
            operation = operations[0]
            current = await self._payment_service.get_transaction(key)
            if current is None:
                return True, True, False
            updated = await self._payment_service.apply_sync_operation(current, operation)
            if operation.status == PaymentStatus.SUCCESS:
                due = now + timedelta(days=1)
            elif operation.status == PaymentStatus.FAILED:
                due = None
            if updated:
                logger.info("payments.transaction_synced", transaction_id=key, status=operation.status.value)
            return True, True, updated
        except (ValueError, KeyError, TypeError) as exc:
            logger.error("payments.bank_conflict", transaction_id=key, reason=type(exc).__name__)
            return checked, False, False
        except (httpx2.HTTPError, OSError) as exc:
            logger.warning("payments.bank_check_retry", transaction_id=key, reason=type(exc).__name__)
            return checked, False, False
        finally:
            await PaymentTransaction.reschedule_bank_check(key, lease, due)
