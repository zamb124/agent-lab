"""Локальная сверка экземпляра из профиля и расчёт контрольных сроков инцидента."""

from __future__ import annotations

import hashlib
from argparse import ArgumentParser, Namespace
from datetime import timedelta
from pathlib import Path

from core.models.identity_models.legal_record import LegalRecord
from core.types import (
    JsonObject,
    JsonValue,
    parse_json_object,
    parse_json_value,
    require_json_object,
)
from core.utils.time import format_instant, parse_instant


def _load(copy: JsonObject, key: str, checksum: str) -> LegalRecord:
    raw, digest = copy.get(key), copy.get(checksum)
    if not isinstance(raw, str) or not isinstance(digest, str):
        raise ValueError("Incomplete export")
    return LegalRecord.from_envelope(raw, digest)


def verify_export(payload: JsonValue, reference: str | None = None, *, invoice: bytes | None = None) -> tuple[str, ...]:
    """Verify every pair before reporting success. A reference identifies one receipt only."""
    items = payload if isinstance(payload, list) else [payload]
    if not items:
        raise ValueError("Empty archive")
    receipts: dict[str, str] = {}
    agreements: dict[str, tuple[LegalRecord, LegalRecord]] = {}
    orders: list[LegalRecord] = []
    file_digest = hashlib.sha256(invoice).hexdigest() if invoice is not None else None
    matches: list[str] = []
    owner: tuple[str, str] | None = None
    for item in items:
        copy = require_json_object(item)
        receipt = _load(copy, "record", "sha256")
        original = _load(copy, "original", "original_sha256")
        _ = receipt.verify_original(original)
        digest = receipt.digest
        if "settlement" in copy or "settlement_sha256" in copy:
            settlement = _load(copy, "settlement", "settlement_sha256")
            _ = settlement.verify_settlement(receipt)
            digest = settlement.digest
        if receipt.purpose == "accepted":
            if receipt.subject_id in agreements:
                raise ValueError("Multiple workspace contracts")
            agreements[receipt.subject_id] = receipt, original
        elif receipt.purpose == "order":
            orders.append(receipt)
        if file_digest is not None and receipt.purpose == "order":
            manifest = receipt.verified_data().get("invoice")
            if isinstance(manifest, dict) and manifest["pdf_sha256"] == file_digest:
                matches.append(digest)
        if owner is None:
            owner = receipt.actor_id, receipt.host
        if owner != (receipt.actor_id, receipt.host) or receipt.record_id in receipts:
            raise ValueError("Mixed or repeated receipts")
        receipts[receipt.record_id] = digest
    for order in orders:
        agreement = agreements.get(order.subject_id)
        if agreement is not None:
            order.verify_agreement(*agreement)
        elif isinstance(payload, list):
            raise ValueError("Missing workspace contract in archive")
    if reference is not None and reference not in receipts.values():
        raise ValueError("Wrong receipt")
    if file_digest is not None and (len(matches) != 1 or reference is not None and matches != [reference]):
        raise ValueError("PDF does not match the confirmed invoice")
    return tuple(receipts.values())


def incident_deadlines(detected: str) -> tuple[str, str]:
    start = parse_instant(detected)
    return format_instant(start + timedelta(hours=24)), format_instant(start + timedelta(hours=72))


class Options(Namespace):
    detected: str | None = None
    copy: str | None = None
    invoice: str | None = None
    contract: str | None = None
    reference: str | None = None


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    _ = source.add_argument("--copy", help="JSON из профиля, из System или со страницы приостановки доступа")
    _ = source.add_argument("--detected", help="Время выявления в формате RFC 3339 со смещением")
    _ = parser.add_argument("--reference", help="SHA-256 квитанции из независимого доверенного источника")
    _ = parser.add_argument("--invoice", help="Проверить оригинал PDF по квитанции заказа")
    _ = parser.add_argument("--contract", help="Отдельная копия договора заказчика для сверки с заказом")
    args = parser.parse_args(namespace=Options())
    if args.detected is not None:
        if args.reference is not None or args.invoice is not None or args.contract is not None:
            parser.error("Для сверки PDF или контрольной суммы укажите --copy")
        try:
            first, final = incident_deadlines(args.detected)
        except (ValueError, OverflowError):
            raise SystemExit("Укажите допустимое время выявления с часовым поясом.") from None
        print(f"Первичное уведомление до {first}\nРезультаты расследования до {final}")
        return
    if not args.copy:
        parser.error("Нужен файл квитанции.")
    try:
        payload = parse_json_value(Path(args.copy).read_bytes())
        pdf = Path(args.invoice).read_bytes() if args.invoice is not None else None
        if args.contract is not None:
            contract = parse_json_object(Path(args.contract).read_bytes())
            order_copy = require_json_object(payload)
            if (_load(order_copy, "record", "sha256").purpose != "order"
                    or _load(contract, "record", "sha256").purpose != "accepted"):
                raise ValueError("Order and contract required")
            payload = [order_copy, contract]
        digests = verify_export(payload, args.reference, invoice=pdf)
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        raise SystemExit("Проверка не пройдена. Сверьте файл и контрольную сумму с архивом.") from None
    print(f"Проверено записей — {len(digests)}. Все подтверждения согласованы с документами.")
    if args.contract is not None:
        print("Стороны и реквизиты заказа совпадают с принятым договором.")
    if args.invoice is not None:
        print("PDF совпадает с файлом, зафиксированным при выставлении счёта.")
    for digest in digests:
        match = " · совпадает с указанным эталоном" if digest == args.reference else ""
        print(f"SHA-256 {digest}{match}")
    if len(digests) > 1 or args.reference is None:
        print("Для записей без внешнего эталона проверена только внутренняя согласованность.")


if __name__ == "__main__":
    main()
