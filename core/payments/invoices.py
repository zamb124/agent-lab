"""Wire invoices share checkout, claims and crediting with online acquiring."""

from __future__ import annotations

import asyncio
import hashlib
from base64 import b64decode, b64encode
from dataclasses import dataclass

from oxyde import atomic
from pydantic import Field, StrictBool

from core.clients.payment.tinkoff_token import rubles_to_kopecks
from core.errors.boundary import PlatformAccessDeniedError, PlatformConflictError
from core.identity.legal_access import require_release
from core.models import StrictBaseModel
from core.models.external_payment_claim import ExternalPaymentClaim
from core.models.identity_models import LegalRecord
from core.models.payment_models import (
    BANK_OPERATION,
    INVOICE_NUMBER,
    PaymentProviderType,
    PaymentStatus,
    invoice_reference,
)
from core.models.payment_transaction import PaymentTransaction
from core.payments.invoice_pdf import Invoice, Issuer, render_invoice
from core.payments.orders import verified_order
from core.types import JsonObject, require_json_object
from core.utils.time import Instant, utcnow


async def issue_invoice(quote: LegalRecord, terms: JsonObject, number: str, issued: Instant) -> JsonObject:
    """Archive the exact file inside the same transaction as the order. Never regenerate it."""
    invoice = Invoice.model_validate({**terms, "number": number, "issued": issued})
    pdf = await asyncio.to_thread(render_invoice, invoice)
    archive = await LegalRecord.append(
        record_id=f"invoice:{number}", actor_id=quote.actor_id, subject_id=quote.subject_id,
        purpose="invoice_pdf", host=quote.host,
        data={"quote_sha256": quote.digest, "pdf": b64encode(pdf).decode("ascii")},
    )
    return {"archive_sha256": archive.digest, "pdf_sha256": hashlib.sha256(pdf).hexdigest(),
            "purpose": invoice.purpose}


@dataclass(frozen=True, slots=True)
class ArchivedInvoice:
    order: LegalRecord
    purpose: str
    pdf: bytes
    inn: str
    amount_kopecks: int


async def invoice_for(transaction: PaymentTransaction) -> ArchivedInvoice:
    if transaction.payment_provider != PaymentProviderType.INVOICE:
        raise PlatformAccessDeniedError("Invoice unavailable")
    order, terms = await verified_order(transaction)
    evidence = order.verified_data()
    manifest = require_json_object(evidence["invoice"])
    archive = await LegalRecord.get(f"invoice:{transaction.transaction_id}")
    if (not archive or archive.purpose != "invoice_pdf" or archive.actor_id != order.actor_id
            or archive.subject_id != order.subject_id or archive.host != order.host
            or archive.digest != manifest["archive_sha256"]):
        raise PlatformConflictError("Missing or mismatched invoice")
    document = archive.verified_data()
    pdf = b64decode(str(document["pdf"]), validate=True)
    if (hashlib.sha256(pdf).hexdigest() != manifest["pdf_sha256"]
            or document["quote_sha256"] != require_json_object(evidence["confirmation"])["digest"]):
        raise PlatformConflictError("Invalid invoice archive")
    return ArchivedInvoice(order, str(manifest["purpose"]), pdf, str(terms["inn"]), rubles_to_kopecks(transaction.amount))


class BankReceipt(StrictBaseModel):
    amount: float = Field(ge=100, le=1000000, allow_inf_nan=False, strict=True, multiple_of=0.01)
    number: str = Field(pattern="^" + INVOICE_NUMBER + "$")
    operation: str = Field(pattern=BANK_OPERATION)
    payer_inn: str = Field(pattern=r"^[0-9]{10}([0-9]{2})?$")
    reference: str = Field(min_length=35, max_length=512)
    confirmed: StrictBool


async def settlement_for(transaction: PaymentTransaction, invoice: ArchivedInvoice) -> LegalRecord:
    """Never acknowledge a replay or issue a confirmation without both accounting records."""
    operation = transaction.external_payment_id
    receipt = await LegalRecord.get(f"settled:{transaction.transaction_id}")
    claim = await ExternalPaymentClaim.get(f"{PaymentProviderType.INVOICE.value}:{operation}")
    if (transaction.status != PaymentStatus.SUCCESS or not transaction.balance_applied
            or not operation or not transaction.completed_at or not receipt or not claim
            or claim.transaction_id != transaction.transaction_id or claim.external_payment_id != operation
            or claim.payment_provider != transaction.payment_provider or receipt.recorded_at < transaction.completed_at):
        raise PlatformConflictError("Missing or incomplete settlement", error_code="invoice_mismatch")
    try:
        data = receipt.verify_settlement(invoice.order)
    except ValueError as exc:
        raise PlatformConflictError("Invalid settlement", error_code="invoice_mismatch") from exc
    if data["operation"] != operation:
        raise PlatformConflictError("Settlement operation mismatch", error_code="invoice_mismatch")
    return receipt


async def reconcile_transfer(bank: BankReceipt, actor_id: str) -> bool:
    """One bank entry, one order, one posting. Fail closed on partial and third-party transfers."""
    async with atomic(using="shared"):
        transaction = await PaymentTransaction.lock_by_transaction_id(bank.number)
        if not transaction or transaction.payment_provider != PaymentProviderType.INVOICE:
            raise PlatformConflictError("Unknown invoice", error_code="invoice_mismatch")
        invoice = await invoice_for(transaction)
        if (not bank.confirmed or invoice_reference(bank.reference) != bank.number
                or invoice.inn != bank.payer_inn
                or invoice.amount_kopecks != rubles_to_kopecks(bank.amount)):
            raise PlatformConflictError("Transfer mismatch", error_code="invoice_mismatch")
        operation = bank.operation.upper()
        if transaction.balance_applied and transaction.external_payment_id == operation:
            _ = await settlement_for(transaction, invoice)
            return False
        if transaction.balance_applied or transaction.status != PaymentStatus.PENDING:
            raise PlatformConflictError("Invoice already closed", error_code="invoice_closed")
        order = invoice.order
        release = await require_release(order.host, payments=True)
        terms = require_json_object(order.verified_data()["terms"])
        if (not release or not release.invoice_vat or release.invoice_vat != terms["vat"]
                or release.payments != terms["payment_approval"]
                or terms["issuer"] != Issuer.from_host(order.host).model_dump(mode="json")):
            raise PlatformAccessDeniedError("Invoice payments unavailable", error_code="legal_release_required")
        transaction.external_payment_id = operation
        transaction.completed_at = utcnow()
        try:
            applied = await PaymentTransaction.finalize_credit(transaction)
        except ValueError as exc:
            raise PlatformConflictError("Bank operation already claimed", error_code="invoice_claimed") from exc
        if not applied:
            raise PlatformConflictError("Invoice changed", error_code="invoice_closed")
        settlement = await LegalRecord.append(
            record_id=f"settled:{bank.number}", actor_id=actor_id, subject_id=transaction.company_id,
            host=order.host, purpose="bank_receipt",
            data={"order_sha256": order.digest, "operation": operation, "amount_kopecks": invoice.amount_kopecks,
                  "payer_inn": invoice.inn, "number": bank.number, "channel": "statement",
                  "reference_sha256": hashlib.sha256(bank.reference.strip().encode()).hexdigest()},
        )
        _ = settlement.verify_settlement(order)
        return True
