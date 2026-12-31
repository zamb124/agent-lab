"""An immutable checkout quote followed by a single bank order in the shared database."""

from __future__ import annotations

from decimal import Decimal

from oxyde import atomic
from oxyde.exceptions import UniqueViolationError

from core.clients.payment.tinkoff_provider import TinkoffProvider
from core.clients.payment.tinkoff_token import rubles_to_kopecks
from core.config import get_settings
from core.context import require_context
from core.errors.boundary import (
    PlatformAccessDeniedError,
    PlatformConflictError,
    PlatformUnavailableError,
)
from core.identity.agreements import agreement_text, legal_session
from core.identity.legal_access import agreement_for, published_edition
from core.models.identity_models import Company, LegalRecord, PendingProposal, User
from core.models.identity_models.legal_record import OFFER_LIFETIME, document_digest
from core.models.payment_models import (
    CreatePaymentRequest,
    PaymentConfirmation,
    PaymentProviderType,
    PaymentQuote,
)
from core.models.payment_transaction import PaymentTransaction
from core.payments.invoice_pdf import Issuer
from core.payments.invoices import issue_invoice
from core.payments.orders import rubles
from core.platform_brand.resolver import require_brand_resolver, resolve_brand, resolve_brand_domain
from core.types import JsonObject
from core.utils.time import format_instant, utcnow


def receipt_email(user: User, payment: CreatePaymentRequest) -> str:
    """An address supplied at checkout is for this receipt alone."""
    address = user.email.strip()
    if address and payment.receipt_email and payment.receipt_email != address:
        raise PlatformConflictError("Receipt address changed", error_code="offer_changed")
    address = address or payment.receipt_email
    if not address:
        raise PlatformConflictError("Missing receipt email", error_code="receipt_email_required")
    return address


async def _terms(
    company: Company, user: User, payment: CreatePaymentRequest, provider: TinkoffProvider | None, *, lock: bool = False,
) -> JsonObject:
    ctx = require_context()
    session = legal_session(user)
    if (not ctx.active_company or ctx.active_company.company_id != company.company_id
            or company.status != "active" or user.user_id != company.owner_user_id):
        raise PlatformAccessDeniedError("Only the contracting owner may approve an order")
    if provider is not None and not provider.config.receipt_enabled:
        raise PlatformUnavailableError("Receipt service is unavailable", error_code="unavailable")
    item = get_settings().payment_providers.receipt
    agreement = await agreement_for(company, lock=lock)
    receipt = agreement.receipt
    if receipt.host != resolve_brand_domain(ctx.host):
        raise PlatformAccessDeniedError("Order origin differs from agreement")
    cents = rubles_to_kopecks(payment.amount)
    values: JsonObject = {
        "amount": rubles(cents, ctx.language).replace(" ", "\u00a0"), "company": company.name,
        "seller": resolve_brand(ctx.host).legal.company_name_ru,
    }
    party = agreement.party
    base: JsonObject = {
        "access_revision": agreement.access_revision,
        "brand": resolve_brand(ctx.host).platform_name, "environment": require_brand_resolver().server.env,
        "agreement": receipt.record_id, "agreement_sha256": receipt.digest,
        "amount_kopecks": cents, "currency": "RUB", "plan": company.tariff_plan.value,
        "session": session, "origin": ctx.host, "locale": ctx.language.value,
        "edition": await published_edition(ctx.host), "buyer": party.registered_name, "inn": party.inn,
    }
    if provider is None:
        if not party.business or payment.receipt_email is not None:
            raise PlatformAccessDeniedError("Invoices are unavailable", error_code="payment_authority_required")
        values["buyer"] = party.registered_name
        values["inn"] = party.inn
        return {
            **base, "provider": "invoice", "vat": item.vat,
            "issuer": Issuer.from_host(ctx.host).model_dump(mode="json"),
            "text": agreement_text(ctx.language, "invoice", values),
            "action": agreement_text(ctx.language, "issue", values),
        }
    return {
        **base,
        "provider": provider.registry_name, "taxation": provider.config.taxation,
        "receipt": item.model_dump(mode="json"),
        "terminal_sha256": document_digest(provider.config.terminal_key),
        "email_sha256": document_digest(receipt_email(user, payment)),
        "text": agreement_text(ctx.language, "topup", values),
        "action": agreement_text(ctx.language, "pay", values),
    }


async def quote_topup(
    company: Company, user: User, payment: CreatePaymentRequest, provider: TinkoffProvider | None,
) -> PaymentQuote:
    data = await _terms(company, user, payment, provider)
    record = await PendingProposal.present(
        actor_id=user.user_id, subject_id=company.company_id, purpose="quoted",
        host=resolve_brand_domain(require_context().host), data=data,
    )
    return PaymentQuote(
        quote_id=record.record_id, digest=record.digest, expires_at=record.recorded_at + OFFER_LIFETIME,
        text=str(data["text"]), action=str(data["action"]),
    )


async def reserve_checkout(
    company: Company, user: User, payment: PaymentConfirmation, provider: TinkoffProvider | None, order_id: str,
) -> tuple[PaymentTransaction, bool]:
    """Commit the order before Init. A retry may read the same link, never call Init twice."""
    async with atomic(using="shared"):
        if (payment.method == "invoice") != (provider is None):
            raise PlatformAccessDeniedError("Payment channel mismatch")
        quote = await PendingProposal.lock_original(payment.quote_id)
        current = await _terms(company, user, payment, provider, lock=True)
        if (not payment.confirmed or not quote or quote.digest != payment.digest or quote.purpose != "quoted"
                or quote.actor_id != user.user_id or quote.subject_id != company.company_id
                or quote.host != resolve_brand_domain(require_context().host) or quote.verified_data() != current):
            raise PlatformAccessDeniedError("Order confirmation does not match the quote")
        receipt_id = f"order:{quote.record_id}"
        existing = await LegalRecord.get(receipt_id)
        if existing:
            _ = existing.verify_original(quote)
            stored_id = existing.verified_data()["transaction_id"]
            if not isinstance(stored_id, str):
                raise ValueError("Invalid archived transaction identifier")
            stored = await PaymentTransaction.by_transaction_id(stored_id)
            if (not stored or stored.metadata.get("order_id") != receipt_id or stored.user_id != user.user_id
                    or stored.company_id != company.company_id or stored.amount != Decimal(str(payment.amount))):
                raise PlatformConflictError("Order reconciliation required")
            return stored, False
        received = utcnow()
        if not quote.recorded_at <= received < quote.recorded_at + OFFER_LIFETIME:
            raise PlatformConflictError("Quote expired")
        await PendingProposal.archive(quote)
        evidence: JsonObject = {
            "transaction_id": order_id, "terms": current,
            "confirmation": payment.model_dump(mode="json", exclude={"receipt_email"}),
            "received_at": format_instant(received), "session": current["session"],
        }
        if provider is None:
            evidence["invoice"] = await issue_invoice(quote, current, order_id, received)
        receipt = await LegalRecord.append(
            record_id=receipt_id, actor_id=user.user_id, subject_id=company.company_id,
            host=quote.host, purpose="order", data=evidence,
        )
        _ = receipt.verify_original(quote)
        transaction = PaymentTransaction(
            transaction_id=order_id, created_at=received, company_id=company.company_id, user_id=user.user_id,
            amount=Decimal(str(payment.amount)), payment_provider=PaymentProviderType(provider.provider_name) if provider else PaymentProviderType.INVOICE,
            metadata={"order_id": receipt_id, "provider": current["provider"]},
        )
        try:
            return await PaymentTransaction.reserve(transaction), True
        except UniqueViolationError as exc:
            raise PlatformConflictError("Duplicate transaction identifier", error_code="order_in_progress") from exc
