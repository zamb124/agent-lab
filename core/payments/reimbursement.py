"""Read-only comparison with T-Bank reimbursement bodies, including optional fiscal fees.

Reference: https://developer.tbank.ru/eacq/intro/refunds. Never persist or log the source text.
"""

import asyncio
import csv
import hashlib
import io
import re
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import ClassVar
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, StrictInt, TypeAdapter, model_validator

from core.models.balance_entry import AcquiringMovement, BalanceEntry
from core.payments.invoices import StatementTransfer, TransferCheck, check_transfers


class RegisterRow(AcquiringMovement):
    operation: str
    business_day: date
    transfer_day: date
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
    rows: StrictInt = Field(ge=0)
    gross: StrictInt
    net: StrictInt
    zero_days: frozenset[date] = frozenset()
    statement: dict[date, StrictInt] | None = None
    incoming_rows: StrictInt | None = Field(default=None, ge=0)
    incoming_gross: StrictInt | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def check_period(self) -> "RegisterControl":
        if (self.incoming_rows is None) != (self.incoming_gross is None):
            raise ValueError("Both incoming transfer totals are required")
        if self.last < self.first or (self.last - self.first).days >= 366 or self.last == date.max:
            raise ValueError("Invalid register period")
        if any(day < self.first or day > self.last for day in self.zero_days):
            raise ValueError("Zero day outside register period")
        return self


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
    missing_days: list[date]
    statement_checked: bool
    incoming_sha256: str | None = None
    incoming: list[TransferCheck] = Field(default_factory=list)
    transfer_totals: dict[date, int]
    historical_rows: int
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
                transfer_day=datetime.strptime(line[10], "%d.%m.%Y").date(),
                kopecks=_kopecks(line[11]), bank_fee=_kopecks(line[12]),
                fiscal_fee=_kopecks(line[13]), net=_kopecks(line[14]),
            ))
    except (csv.Error, ValueError):
        # The source contains card data and may contain email and phone in DATA.
        raise ValueError(f"Invalid reimbursement record at row {len(result)+1}") from None
    return result


def _load_registers(control: RegisterControl, files: list[Path]) -> tuple[list[RegisterRow], set[str]]:
    """Compare both sides over a half-open MSK interval. Never use a match as payment authority."""
    if not files and (control.rows or control.gross or control.net or not control.zero_days):
        raise ValueError("Register required unless the bank confirmed zero activity")
    digests: set[str] = set()
    rows: list[RegisterRow] = []
    for path in files:
        body = path.read_bytes()
        digest = hashlib.sha256(body).hexdigest()
        if digest not in digests:
            rows.extend(read_register(body, control))
            digests.add(digest)

    return rows, digests


def _load_incoming(path: Path) -> tuple[str, list[StatementTransfer]]:
    body = path.read_bytes()
    try:
        return hashlib.sha256(body).hexdigest(), TypeAdapter(list[StatementTransfer]).validate_json(body)
    except ValueError:
        raise ValueError("Malformed incoming statement") from None


async def reconcile_registers(
    control: RegisterControl, files: list[Path], *, incoming: Path | None = None,
) -> BankReport:
    """Compare both sides over a half-open MSK interval. Never use a match as payment authority."""
    rows, digests = await asyncio.to_thread(_load_registers, control, files)
    tz = ZoneInfo("Europe/Moscow")
    recorded = await BalanceEntry.acquiring_movements(
        control.provider, datetime.combine(control.first, time.min, tz),
        datetime.combine(control.last + timedelta(days=1), time.min, tz),
    )
    report = compare_movements(control, rows, recorded, digests)
    if incoming is not None:
        report.incoming_sha256, transfers = await asyncio.to_thread(_load_incoming, incoming)
        if (len(transfers) != control.incoming_rows
                or sum(item.amount_kopecks for item in transfers) != control.incoming_gross):
            report.control_errors.append("incoming_totals")
        if any(not control.first <= item.day <= control.last for item in transfers):
            report.control_errors.append("incoming_period")
        report.incoming = await check_transfers(transfers)
        report.control_errors.extend(sorted({c.outcome for c in report.incoming if c.outcome != "matched"}))
    elif control.incoming_rows is not None:
        report.control_errors.append("missing_incoming_statement")
    return report


def compare_movements(
    control: RegisterControl, rows: list[RegisterRow], recorded: list[AcquiringMovement], digests: set[str],
) -> BankReport:
    bank: dict[tuple[str, str], list[int]] = defaultdict(list)
    ledger: dict[tuple[str, str], list[int]] = defaultdict(list)
    reasons: dict[tuple[str, str], str] = {}
    transfers: dict[date, int] = defaultdict(int)
    gross = net = bank_fee = fiscal_fee = 0
    for row in rows:
        key = row.order, row.payment
        if row.operation == "AUTH_FAIL" and row.net == row.bank_fee == row.fiscal_fee == 0:
            continue
        transfers[row.transfer_day] += row.net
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
        key = entry.order, entry.payment
        ledger[key].append(entry.kopecks)
        if entry.issue:
            reasons[key] = entry.issue
    errors: list[str] = []
    observed = {row.business_day for row in rows}
    covered = observed | control.zero_days
    missing = [
        control.first + timedelta(days=index) for index in range((control.last - control.first).days + 1)
        if control.first + timedelta(days=index) not in covered
    ]
    if missing:
        errors.append("missing_days")
    if observed & control.zero_days:
        errors.append("unexpected_activity")
    if control.statement is not None and transfers != control.statement:
        errors.append("statement_mismatch")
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
        differences=differences, control_errors=errors, missing_days=missing,
        transfer_totals=dict(transfers), statement_checked=control.statement is not None,
        historical_rows=sum(entry.historical for entry in recorded),
    )
