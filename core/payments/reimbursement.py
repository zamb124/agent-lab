"""Read-only comparison with T-Bank reimbursement bodies, including optional fiscal fees.

Reference: https://developer.tbank.ru/eacq/intro/refunds. Never persist or log the source text.
"""

import csv
import hashlib
import io
import re
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import ClassVar
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from core.models.balance_entry import AcquiringMovement, BalanceEntry


class RegisterRow(AcquiringMovement):
    operation: str
    business_day: date
    bank_fee: int
    fiscal_fee: int
    net: int


class RegisterControl(BaseModel):
    """Independent totals from the bank, not inferred from the file being checked."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", frozen=True)
    provider: str = Field(min_length=1)
    terminal: str = Field(min_length=1)
    first: date
    last: date
    rows: int = Field(ge=0)
    gross: int
    net: int


class Difference(BaseModel):
    order: str
    payment: str
    reason: str
    bank: list[int]
    ledger: list[int]


class BankReport(BaseModel):
    first: date
    last: date
    provider: str
    file_digests: list[str]
    rows: int
    gross: int
    bank_fee: int
    fiscal_fee: int
    net: int
    matched: int
    differences: list[Difference]
    control_errors: list[str]


def _kopecks(text: str) -> int:
    if re.fullmatch(r"[+-]?[0-9]{1,14}\.[0-9]{2}", text) is None:
        raise ValueError("Invalid money")
    return int(text.replace(".", ""))


def read_register(body: bytes, control: RegisterControl) -> list[RegisterRow]:
    """Fail closed on unexpected formats, partial rows and mismatched terminal or period."""
    if not body or not body.endswith(b"\r\n") or b"\x00" in body:
        raise ValueError("Incomplete reimbursement file")
    result: list[RegisterRow] = []
    try:
        reader = csv.reader(io.StringIO(body.decode("cp1251"), newline=""), delimiter=";", strict=True)
        for line in reader:
            if len(line) not in (21, 22) or line[0] != str(len(result) + 1):
                raise ValueError("Invalid register layout")
            if len(line) == 21:
                line.insert(13, "0.00")
            if line[6] != "MSK" or line[8] != control.terminal:
                raise ValueError("Invalid terminal")
            day = datetime.strptime(line[4] + " " + line[5], "%d.%m.%Y %H:%M:%S").date()
            if day < control.first or day > control.last:
                raise ValueError("Invalid day")
            if not re.fullmatch(r"[A-Za-z0-9_:-]{1,50}", line[3]) or not re.fullmatch(r"[0-9]{1,32}", line[17]):
                raise ValueError("Invalid reference")
            if not re.fullmatch(r"[a-zA-Z0-9_]{1,48}", line[15]):
                raise ValueError("Invalid operation")
            result.append(RegisterRow(
                order=line[3], payment=line[17], operation=line[15], business_day=day,
                kopecks=_kopecks(line[11]), bank_fee=_kopecks(line[12]),
                fiscal_fee=_kopecks(line[13]), net=_kopecks(line[14]),
            ))
    except (csv.Error, ValueError):
        # The source contains card data and may contain email and phone in DATA.
        raise ValueError(f"Invalid reimbursement record at row {len(result)+1}") from None
    return result


async def reconcile_registers(control: RegisterControl, files: list[Path]) -> BankReport:
    """Compare both sides over a half-open MSK interval. Never use a match as payment authority."""
    if control.last < control.first or not files:
        raise ValueError("Missing or reversed register period")
    digests: set[str] = set()
    rows: list[RegisterRow] = []
    for path in files:
        body = path.read_bytes()
        digest = hashlib.sha256(body).hexdigest()
        if digest not in digests:
            rows.extend(read_register(body, control))
            digests.add(digest)

    tz = ZoneInfo("Europe/Moscow")
    recorded = await BalanceEntry.acquiring_movements(
        control.provider, datetime.combine(control.first, time.min, tz),
        datetime.combine(control.last + timedelta(days=1), time.min, tz),
    )
    return compare_movements(control, rows, recorded, digests)


def compare_movements(
    control: RegisterControl, rows: list[RegisterRow], recorded: list[AcquiringMovement], digests: set[str],
) -> BankReport:
    bank: dict[tuple[str, str], list[int]] = defaultdict(list)
    ledger: dict[tuple[str, str], list[int]] = defaultdict(list)
    reasons: dict[tuple[str, str], str] = {}
    gross = net = bank_fee = fiscal_fee = 0
    for row in rows:
        key = row.order, row.payment
        if row.operation == "AUTH_FAIL" and row.net == row.bank_fee == row.fiscal_fee == 0:
            continue
        gross += row.kopecks
        net += row.net
        bank_fee += row.bank_fee
        fiscal_fee += row.fiscal_fee
        bank[key].append(row.kopecks)
        if row.operation not in {"Debit", "Credit"}:
            reasons[key] = "dispute_or_adjustment"
        elif not row.kopecks or (row.operation == "Debit") != (row.kopecks > 0):
            reasons[key] = "unexpected_sign"
        elif row.kopecks - row.bank_fee - row.fiscal_fee != row.net:
            reasons[key] = "fee_mismatch"
    for entry in recorded:
        ledger[entry.order, entry.payment].append(entry.kopecks)
    errors: list[str] = []
    if len(rows) != control.rows:
        errors.append("row_count")
    if gross != control.gross:
        errors.append("gross")
    if net != control.net:
        errors.append("net")
    matched = 0
    differences: list[Difference] = []
    for key in sorted(bank.keys() | ledger.keys()):
        actual, expected = sorted(bank[key]), sorted(ledger[key])
        reason = reasons.get(key)
        if not reason:
            if not actual:
                reason = "missing_in_register"
            elif not expected:
                reason = "missing_in_ledger"
            elif len(actual) != len(set(actual)) or len(expected) != len(set(expected)):
                reason = "ambiguous_duplicate"
            elif actual != expected:
                reason = "refund_mismatch" if min(actual + expected) < 0 else "amount_mismatch"
            else:
                matched += len(actual)
                continue
        differences.append(Difference(order=key[0], payment=key[1], reason=reason, bank=actual, ledger=expected))
    return BankReport(
        first=control.first, last=control.last, provider=control.provider, file_digests=sorted(digests),
        rows=len(rows), gross=gross, bank_fee=bank_fee, fiscal_fee=fiscal_fee, net=net, matched=matched,
        differences=differences, control_errors=errors,
    )
