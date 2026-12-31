"""Неизменяемые события предъявления и принятия юридических документов."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta
from decimal import Decimal
from typing import ClassVar, Self, cast

from oxyde import Field as DbField
from oxyde import Index, execute_raw

from core.models.agreement_models import Confirmation, Party
from core.models.payment_models import BANK_OPERATION, PaymentConfirmation, invoice_reference
from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject, parse_json_object
from core.utils.time import format_instant, parse_instant, utcnow

OFFER_LIFETIME = timedelta(minutes=30)


def document_digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class LegalRecord(PlatformModel):
    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    record_id: str = DbField(db_pk=True)
    actor_id: str = DbField()
    purpose: str = DbField()
    subject_id: str = DbField()
    host: str = DbField()
    recorded_at: datetime = instant_field()
    body: str = DbField(db_type="TEXT")
    digest: str = DbField(max_length=64)

    class Meta:
        is_table: bool = True
        table_name: str = "legal_records"
        indexes: list[Index] = [
            Index(["actor_id", "purpose", "recorded_at"]),
            Index(["subject_id", "purpose"]),
        ]

    @classmethod
    async def lock(cls, record_id: str) -> Self | None:
        return await cls.objects.filter(record_id=record_id).for_update().get_or_none()

    @classmethod
    async def joined_by_recorded_at_desc(cls, actor_id: str, subject_id: str, host: str) -> Self | None:
        return await cls.objects.filter(
            actor_id=actor_id, subject_id=subject_id, host=host, purpose="joined",
        ).order_by("-recorded_at").first()

    def original_id(self) -> str:
        confirmation = self.verified_data().get("confirmation")
        if self.purpose not in {"accepted", "joined", "order"} or not isinstance(confirmation, dict):
            raise ValueError("Invalid receipt")
        order = self.purpose == "order"
        key = confirmation.get("quote_id" if order else "offer_id")
        if not isinstance(key, str) or not key or self.record_id != ("order:" if order else "accepted:") + key:
            raise ValueError("Receipt does not identify its original")
        return key

    def verify_original(self, original: Self) -> JsonObject:
        data = self.verified_data()
        body = original.verified_data()
        order = self.purpose == "order"
        confirmation = data.get("confirmation")
        if (self.original_id() != original.record_id or not isinstance(confirmation, dict)
                or original.purpose != ("quoted" if order else "offered")
                or original.digest != confirmation.get("digest") or self.actor_id != original.actor_id
                or self.subject_id != original.subject_id or self.host != original.host
                or self.recorded_at < original.recorded_at):
            raise ValueError("Wrong original document")
        received = parse_instant(data.get("received_at"))
        if (not original.recorded_at <= received < original.recorded_at + OFFER_LIFETIME
                or received > self.recorded_at or not body.get("session") or data.get("session") != body.get("session")):
            raise ValueError("Invalid confirmation time or session")
        if order:
            payment = PaymentConfirmation.model_validate(confirmation)
            invoice = body.get("provider") == "invoice"
            manifest = data.get("invoice")
            number = data.get("transaction_id")
            if (not re.fullmatch(r"accepted:[0-9a-f]{32}", str(body.get("agreement")))
                    or not re.fullmatch(r"[a-f0-9]{64}", str(body.get("agreement_sha256")))):
                raise ValueError("Invalid contract reference")
            if (not isinstance(number, str) or not number or body.get("currency") != "RUB"
                    or payment.method != ("invoice" if invoice else "card")
                    or not body.get("provider") or ("invoice" in data) != invoice):
                raise ValueError("Wrong order channel")
            if invoice and (number != "LX-" + original.record_id.upper() or not isinstance(manifest, dict)
                    or invoice_reference(str(manifest.get("purpose"))) != number
                    or not all(re.fullmatch(r"[a-f0-9]{64}", str(manifest.get(key)))
                               for key in ("pdf_sha256", "archive_sha256"))):
                raise ValueError("Invalid invoice manifest")
            if (not payment.confirmed or body != data.get("terms")
                    or Decimal(str(payment.amount)) * 100 != body.get("amount_kopecks")):
                raise ValueError("Quote differs from the confirmed order")
        else:
            party = Party.model_validate(body["party"]) if body["party"] is not None else None
            if (self.purpose == "joined") != (party is None) or not Confirmation.model_validate(confirmation).confirms(party):
                raise ValueError("Invalid confirmation")
        return body

    def verify_agreement(self, agreement: Self, offer: Self) -> None:
        """Bind an order to the owner's accepted contract, even after the active workspace changes."""
        evidence = self.verified_data()
        terms = evidence.get("terms")
        if (self.purpose != "order" or not isinstance(terms, dict) or agreement.purpose != "accepted"
                or terms.get("agreement") != agreement.record_id or terms.get("agreement_sha256") != agreement.digest
                or self.actor_id != agreement.actor_id or self.host != agreement.host
                or self.subject_id != agreement.subject_id or agreement.recorded_at > self.recorded_at):
            raise ValueError("Order does not belong to this contract")
        if offer.record_id != agreement.original_id():
            raise ValueError("Incorrect contract offer")
        party = Party.model_validate(offer.verified_data()["party"])
        if (terms.get("inn") != party.inn or terms.get("buyer") != party.registered_name
                or (terms.get("provider") == "invoice" and not party.business)):
            raise ValueError("Payer differs from the accepted contract")

    def verify_settlement(self, order: Self) -> JsonObject:
        """Link the operator's statement entry to one confirmed invoice, including offline copies."""
        bank = self.verified_data()
        evidence = order.verified_data()
        terms = evidence.get("terms")
        operation = bank.get("operation")
        number = evidence.get("transaction_id")
        if (self.purpose != "bank_receipt" or order.purpose != "order" or not self.actor_id
                or self.subject_id != order.subject_id or self.host != order.host or self.recorded_at < order.recorded_at
                or not isinstance(terms, dict) or terms.get("provider") != "invoice"
                or bank.get("order_sha256") != order.digest or bank.get("channel") != "statement"
                or self.record_id != f"settled:{number}" or bank.get("number") != number
                or bank.get("amount_kopecks") != terms.get("amount_kopecks")
                or not bank.get("payer_inn") or bank.get("payer_inn") != terms.get("inn")
                or not isinstance(operation, str) or operation != operation.upper()
                or not re.fullmatch(BANK_OPERATION, operation)
                or not re.fullmatch(r"[a-f0-9]{64}", str(bank.get("reference_sha256")))):
            raise ValueError("Settlement does not match the confirmed invoice")
        return bank

    async def original(self) -> Self:
        source = await type(self).get(self.original_id())
        if not source:
            raise ValueError("Missing original document")
        _ = self.verify_original(source)
        return source

    @classmethod
    async def for_subject_by_recorded_at_asc(cls, subject_id: str, purpose: str) -> list[Self]:
        return await cls.objects.filter(subject_id=subject_id, purpose=purpose).order_by("recorded_at", "record_id").all()

    @classmethod
    async def latest_for_subject_by_recorded_at_desc(cls, subject_id: str, purpose: str) -> Self | None:
        return await cls.objects.filter(subject_id=subject_id, purpose=purpose).order_by("-recorded_at", "-record_id").first()

    @classmethod
    async def receipts_by_recorded_at_desc(
        cls, actor_id: str, host: str, *, limit: int, offset: int,
    ) -> list[Self]:
        return await cls.objects.filter(
            actor_id=actor_id, host=host, purpose__in=["accepted", "joined", "order"],
        ).order_by("-recorded_at", "-record_id").offset(offset).limit(limit).all()

    @classmethod
    async def unfiled_by_recorded_at_and_record_id_asc(cls, limit: int) -> list[str]:
        rows = await execute_raw(
            """
            SELECT receipt.record_id FROM legal_records receipt
            WHERE receipt.purpose = 'accepted' AND NOT EXISTS (
                SELECT 1 FROM legal_records filing WHERE filing.record_id = 'filed:' || receipt.record_id
            )
            ORDER BY receipt.recorded_at, receipt.record_id LIMIT $1
            """, [limit], using="shared",
        )
        return [cast(str, row["record_id"]) for row in rows]

    @classmethod
    def from_envelope(cls, raw: str, digest: str) -> Self:
        envelope = parse_json_object(raw)
        record = cls.model_validate({
            "record_id": envelope["id"], "actor_id": envelope["actor"], "subject_id": envelope["subject"],
            "purpose": envelope["purpose"], "host": envelope["host"],
            "recorded_at": parse_instant(envelope["recorded_at"]), "body": raw, "digest": digest,
        })
        _ = record.verified_data()
        return record

    @classmethod
    def compose(
        cls, *, record_id: str, actor_id: str, purpose: str, subject_id: str, host: str, data: JsonObject,
    ) -> Self:
        now = utcnow()
        payload = {
            "id": record_id, "actor": actor_id, "subject": subject_id, "purpose": purpose,
            "host": host, "recorded_at": format_instant(now), "data": data,
        }
        body = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        return cls(
            record_id=record_id, actor_id=actor_id, purpose=purpose, subject_id=subject_id,
            host=host, recorded_at=now, body=body, digest=document_digest(body),
        )

    @classmethod
    async def append(
        cls, *, record_id: str, actor_id: str, purpose: str, subject_id: str, host: str, data: JsonObject,
    ) -> Self:
        if purpose in ("offered", "quoted"):
            raise ValueError("An unconfirmed proposal belongs in temporary storage")
        record = cls.compose(
            record_id=record_id, actor_id=actor_id, purpose=purpose, subject_id=subject_id, host=host, data=data,
        )
        return await cls.objects.create(instance=record)

    def verified_data(self) -> JsonObject:
        envelope = parse_json_object(self.body)
        data = envelope.get("data")
        if (
            document_digest(self.body) != self.digest or envelope.get("id") != self.record_id
            or envelope.get("actor") != self.actor_id or envelope.get("host") != self.host
            or envelope.get("subject") != self.subject_id or envelope.get("purpose") != self.purpose
            or envelope.get("recorded_at") != format_instant(self.recorded_at) or not isinstance(data, dict)
        ):
            raise ValueError("Invalid legal record")
        return data
