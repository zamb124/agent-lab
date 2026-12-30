"""Shared display and evidence checks for card and wire orders."""

from core.clients.payment.tinkoff_token import rubles_to_kopecks
from core.errors.boundary import PlatformConflictError
from core.models.i18n_models import Language
from core.models.identity_models import LegalRecord
from core.models.payment_models import PaymentProviderType
from core.models.payment_transaction import PaymentTransaction
from core.types import JsonObject


def rubles(cents: int, language: Language = Language.RU) -> str:
    if language == Language.EN:
        return f"{cents // 100:,}.{cents % 100:02d}"
    return f"{cents // 100:,}".replace(",", " ") + f",{cents % 100:02d}"


async def verified_order(transaction: PaymentTransaction) -> tuple[LegalRecord, JsonObject]:
    reference = transaction.metadata.get("order_id")
    receipt = await LegalRecord.get(reference) if isinstance(reference, str) else None
    if (not receipt or receipt.purpose != "order" or transaction.company_id != receipt.subject_id
            or receipt.actor_id != transaction.user_id or receipt.verified_data()["transaction_id"] != transaction.transaction_id):
        raise PlatformConflictError("Missing or mismatched order")
    quote = await receipt.original()
    terms = quote.verified_data()
    agreement = await LegalRecord.get(str(terms["agreement"]))
    if not agreement:
        raise PlatformConflictError("Missing order agreement")
    receipt.verify_agreement(agreement, await agreement.original())
    if terms["amount_kopecks"] != rubles_to_kopecks(transaction.amount):
        raise PlatformConflictError("Order amount mismatch")
    if (terms["provider"] != transaction.metadata.get("provider")
            or (terms["provider"] == "invoice") != (transaction.payment_provider == PaymentProviderType.INVOICE)):
        raise PlatformConflictError("Order channel mismatch")
    return receipt, terms
