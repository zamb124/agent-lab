"""Команды биллинга компании: подписка, usage, тариф, пополнение, история платежей."""

from __future__ import annotations

from datetime import timedelta

from apps.frontend.di import Di
from apps.frontend.models import (
    BillingHistoryRequest,
    BillingPlanChangeResponse,
    BillingSubscription,
    BillingUsage,
    ChangePlanRequest,
)
from core.authz.errors import AuthzDenied
from core.authz.models import AuthzObject
from core.authz.types import AuthzRelation
from core.billing.quotes import BillingQuotes, company_quotes
from core.clients.payment import PaymentProviderFactory
from core.clients.payment.tinkoff_provider import TinkoffProvider
from core.context import require_active_company
from core.errors.boundary import PlatformAccessDeniedError, PlatformUnavailableError
from core.identity.agreements import legal_session
from core.identity.legal_access import agreement_for
from core.logging import get_logger
from core.models.billing_models import TariffPlan
from core.models.identity_models import SYSTEM_COMPANY_ID, Company, User
from core.models.payment_models import (
    CreatePaymentRequest,
    CreatePaymentResponse,
    PaymentConfirmation,
    PaymentProviderType,
    PaymentQuote,
    PaymentStatus,
    TransactionResponse,
)
from core.models.payment_notification import PaymentNotification
from core.models.payment_transaction import PaymentTransaction
from core.models.sandbox_month import SandboxMonth
from core.pagination import OffsetPage
from core.payments.checkout import quote_topup
from core.payments.invoices import invoice_for
from core.platform_brand.resolver import require_brand_resolver
from core.request_scope import require_company, require_company_admin, require_system_admin
from core.websocket import EmptyPayload, raise_forbidden, raise_invalid

logger = get_logger(__name__)


async def op_billing_quotes(payload: EmptyPayload, *, user: User, di: Di) -> BillingQuotes:
    _ = payload, user
    scope = require_company()
    return await company_quotes(
        di.billing_service, company=require_active_company(), user_id=scope.user_id, voice=di.voice,
        rag=di.rag, max_rate_age=timedelta(hours=di.billing.cbr_rate_max_age_hours),
    )


def _can_change_plan(company: Company, user: User) -> bool:
    return (
        company.owner_user_id == user.user_id and "agreement_id" not in company.metadata
        and require_brand_resolver().server.env in ("test", "development")
    )


async def _payment_methods(company: Company, user: User, di: Di) -> tuple[bool, bool]:
    if "agreement_id" not in company.metadata or company.owner_user_id != user.user_id:
        return False, False
    try:
        await di.authz_service.require_company_admin(company_id=company.company_id, user_id=user.user_id)
    except AuthzDenied:
        return False, False
    agreement = await agreement_for(company)
    provider = PaymentProviderFactory.get_default_provider()
    card = bool(provider and provider.is_enabled() and provider.config.receipt_enabled)
    return card, agreement.party.business


async def op_billing_subscription(
    payload: EmptyPayload, *, user: User, di: Di
) -> BillingSubscription:
    _ = payload, user
    scope = require_company()
    company, available, held = await di.billing_service.subscription_funds(scope.company_id)
    card, invoice = await _payment_methods(company, user, di)
    return BillingSubscription(
        can_topup=card, can_invoice=invoice, needs_receipt_email=card and not user.email.strip(),
        can_change_plan=_can_change_plan(company, user),
        sandbox=await SandboxMonth.allowance(company.company_id),
        plan=company.tariff_plan.value,
        balance=company.balance,
        available_balance=float(available),
        router_held=float(held),
        monthly_budget=company.monthly_budget,
        current_month_spent=company.current_month_spent,
        billing_period_start=company.billing_period_start,
    )


async def op_billing_usage(
    payload: EmptyPayload, *, user: User, di: Di
) -> BillingUsage:
    _ = payload, user
    scope = require_company()
    stats = await di.billing_service.get_company_usage_stats(scope.company_id)
    return BillingUsage.model_validate(stats)


async def op_billing_plan_change(
    payload: ChangePlanRequest, *, user: User, di: Di
) -> BillingPlanChangeResponse:
    """Смена тарифа — только owner компании (FGA relation `owner`)."""
    scope = require_company()
    company = require_active_company()
    try:
        await di.authz_service.require_relation(
            AuthzRelation.OWNER, AuthzObject.company(scope.company_id), user_id=user.user_id
        )
    except AuthzDenied as exc:
        raise_forbidden(exc)
    try:
        tariff = TariffPlan(payload.plan)
    except ValueError:
        raise_invalid(ValueError("invalid tariff. allowed: free, basic, premium, enterprise"))
    if tariff == company.tariff_plan:
        raise_invalid(ValueError("company already uses this tariff"))
    if not _can_change_plan(company, user):
        # Contracted workspaces need an approved schedule before their pricing may change.
        raise PlatformUnavailableError("No approved tariff amendment", error_code="legal_release_required")
    company.tariff_plan = tariff
    _ = await company.save(update_fields=["tariff_plan"])
    logger.info("billing.plan_changed", company_id=company.company_id, plan=tariff.value)
    return BillingPlanChangeResponse(success=True, plan=tariff.value, message=f"Тариф успешно изменен на {tariff.value}")


async def _checkout_provider(di: Di, method: str) -> TinkoffProvider | None:
    _ = await require_company_admin(di.authz_service)
    if method == "invoice":
        return None
    provider = PaymentProviderFactory.get_default_provider()
    if provider is None or not provider.is_enabled():
        raise PlatformUnavailableError("Payment provider is not configured", error_code="unavailable")
    return provider


async def op_billing_topup_quote(payload: CreatePaymentRequest, *, user: User, di: Di) -> PaymentQuote:
    provider = await _checkout_provider(di, payload.method)
    return await quote_topup(require_active_company(), user, payload, provider)


async def op_billing_topup(
    payload: PaymentConfirmation, *, user: User, di: Di,
) -> CreatePaymentResponse:
    provider = await _checkout_provider(di, payload.method)
    return await di.payment_service.create_payment(
        company=require_active_company(), user=user, payment=payload, provider=provider,
    )


async def op_billing_invoice(number: str, *, user: User, di: Di) -> bytes:
    _ = legal_session(user)
    company = require_active_company()
    if company.company_id == SYSTEM_COMPANY_ID:
        _ = await require_system_admin(di.authz_service)
    else:
        _ = await require_company_admin(di.authz_service)
    transaction = await PaymentTransaction.by_transaction_id(number)
    if (not transaction or company.company_id != SYSTEM_COMPANY_ID and (
            company.company_id != transaction.company_id or user.user_id != transaction.user_id)):
        raise PlatformAccessDeniedError("Invoice unavailable")
    return (await invoice_for(transaction)).pdf


async def op_billing_payment_history(
    payload: BillingHistoryRequest, *, user: User, di: Di
) -> OffsetPage[TransactionResponse]:
    _ = di
    scope = require_company()
    page = await PaymentTransaction.page_for_company_by_created_at_desc(
        company_id=scope.company_id, offset=payload.offset,
    )
    orders = {
        row.transaction_id: row.external_payment_id
        for row in page.items
        if row.user_id == user.user_id and row.payment_provider == PaymentProviderType.TINKOFF
        and (row.balance_applied or row.status == PaymentStatus.REFUNDED) and row.external_payment_id
    }
    receipts = await PaymentNotification.receipts_for_orders_by_created_at_asc(orders)
    return OffsetPage[TransactionResponse](
        total=page.total, limit=page.limit, offset=page.offset,
        items=[
            TransactionResponse(
                transaction_id=transaction.transaction_id,
                company_id=transaction.company_id,
                amount=transaction.amount,
                status=transaction.status,
                payment_provider=transaction.payment_provider,
                external_payment_id=transaction.external_payment_id,
                created_at=transaction.created_at,
                completed_at=transaction.completed_at,
                receipts=receipts.get(transaction.transaction_id, []),
                receipt_status=(
                    None if transaction.transaction_id not in orders else
                    "waiting" if transaction.transaction_id not in receipts else
                    "ready" if receipts[transaction.transaction_id] else "error"
                ),
                metadata=transaction.metadata,
            )
            for transaction in page.items
        ]
    )
