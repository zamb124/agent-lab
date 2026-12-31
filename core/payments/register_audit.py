"""Reconcile immutable day packages from a read-only mount. No payment authority."""

import asyncio
import json
import re
from collections.abc import Iterator
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import ClassVar
from zoneinfo import ZoneInfo

from oxyde.exceptions import UniqueViolationError
from pydantic import BaseModel, ConfigDict, Field

from core.config.models import PaymentProvidersConfig
from core.logging import get_logger
from core.models.identity_models.legal_record import LegalRecord, document_digest
from core.models.payment_transaction import PaymentTransaction
from core.payments.reimbursement import BankReport, RegisterControl, reconcile_registers
from core.types import JsonObject, parse_json_object
from core.utils.time import parse_calendar_day, utcnow
from core.worktracker.service import WorkItemService

logger = get_logger(__name__)
_MOSCOW = ZoneInfo("Europe/Moscow")


class RegisterSource(BaseModel):
    """The terminal number in a register is distinct from the acquiring API password."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")
    terminal: str = Field(min_length=1)
    first: date = Field(ge=date(2000, 1, 1))
    delay_days: int = Field(ge=1, le=31, strict=True)
    window_days: int = Field(ge=1, le=31, strict=True)
    invoices: bool = Field(default=False, strict=True)
    recheck_days: frozenset[date] = Field(default_factory=frozenset, max_length=31)

    def due(self, today: date) -> Iterator[date]:
        last = today - timedelta(days=self.delay_days)
        for offset in reversed(range(self.window_days)):
            day = last - timedelta(days=offset)
            if day >= self.first:
                yield day


def _package(
    directory: Path, source: RegisterSource, provider: str, day: date,
) -> tuple[RegisterControl, list[Path]]:
    folder = directory / day.isoformat()
    control = RegisterControl.model_validate_json((folder / "control.json").read_bytes())
    if (control.provider != provider or control.terminal != source.terminal
            or control.first != day or control.last != day):
        raise ValueError("Mismatched register package")
    if source.invoices and control.incoming_rows is None:
        raise ValueError("Missing invoice controls")
    if control.incoming_rows is None and (folder / "incoming.json").exists():
        raise ValueError("Unexpected invoice file without controls")
    return control, sorted(folder.glob("*.txt"))


def _reasons(report: BankReport) -> list[str]:
    reasons = set(report.control_errors)
    if not report.statement_checked:
        reasons.add("missing_statement")
    reasons.update(item.reason for item in report.differences)
    return sorted(reasons)


_PURPOSE = "acquiring_daily"


async def _history(provider: str) -> dict[date, LegalRecord]:
    """Recover the latest result per day. A discontinuity in the evidence is itself an error."""
    history = await LegalRecord.for_subject_by_recorded_at_asc(f"register:{provider}", _PURPOSE)
    latest: dict[date, LegalRecord] = {}
    for record in history:
        data = record.verified_data()
        day = parse_calendar_day(data["day"])
        previous = latest.get(day)
        if data["previous"] != (previous.digest if previous else None):
            raise ValueError("Invalid register history")
        latest[day] = record
    return latest


async def _archive(
    provider: str, day: date, previous: LegalRecord | None, reasons: list[str],
    control: RegisterControl | None, report: BankReport | None,
) -> LegalRecord:
    """Keep immutable totals and hashes only. Concurrent runs compete for the same successor."""
    data: JsonObject = {"format": 1, "day": day.isoformat(), "issues": list(reasons)}
    if control:
        canonical = json.dumps(control.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        data["control_sha256"] = document_digest(canonical)
    if report:
        data["totals"] = parse_json_object(report.model_dump_json(exclude={"differences", "incoming"}))
        data["differences"] = len(report.differences)
        data["report_sha256"] = document_digest(report.model_dump_json())
        if report.incoming_sha256:
            data["matched_invoices"] = sorted(
                document_digest(check.number) for check in report.incoming
                if check.outcome == "matched" and check.number
            )
    if previous:
        prior = previous.verified_data()
        _ = prior.pop("previous")
        if prior == data:
            return previous
    data["previous"] = previous.digest if previous else None
    key = document_digest(f"{provider}|{day}|{data['previous']}")
    record_id = f"register:{key}"
    try:
        return await LegalRecord.append(
            record_id=record_id, actor_id="idle", subject_id=f"register:{provider}",
            purpose=_PURPOSE, host="idle", data=data,
        )
    except UniqueViolationError:
        winner = await LegalRecord.get(record_id)
        if not winner or winner.verified_data() != data:
            raise ValueError("Concurrent register versions disagree") from None
        return winner


async def _report(
    work_items: WorkItemService, provider: str, day: date, reasons: list[str],
) -> None:
    for reason in reasons:
        # Never put raw register fields, URLs or terminal credentials in logs or tickets.
        reference = document_digest(f"register|{provider}|{day}|{reason}")[:32]
        logger.error("payments.register_conflict", day=day.isoformat(), reason=reason, reference=reference)
        _ = await work_items.open_payment_case(
            reference=reference,
            title=f"Сверка эквайринга за {day:%d.%m.%Y} · {provider}",
            description=(
                f"Проверка за {day:%d.%m.%Y} не пройдена ({reason}). "
                "Сопоставьте реестр, банковскую выписку и журнал в закрытом отчёте. "
                "Не зачисляйте платёж повторно. Укажите результат повторной проверки."
            ),
            due_date=utcnow() + timedelta(hours=1),
        )


async def invoice_gaps(
    first: date, last: date, verified: dict[date, LegalRecord],
) -> dict[date, set[str]]:
    """One consolidated feed. Bank credit and the System posting can occur on different days."""
    observed: dict[str, date] = {}
    gaps: dict[date, set[str]] = {}
    for day, record in verified.items():
        if not first <= day <= last:
            continue
        matched = record.verified_data().get("matched_invoices", [])
        if not isinstance(matched, list):
            raise ValueError("Invalid invoice coverage")
        for key in matched:
            if not isinstance(key, str):
                raise ValueError("Invalid invoice fingerprint")
            previous = observed.setdefault(key, day)
            if previous != day:
                for conflict in (previous, day):
                    gaps.setdefault(conflict, set()).add("duplicate_statement_days")
    credits = await PaymentTransaction.settled_invoices_by_completed_at_asc(
        datetime.combine(first, time.min, _MOSCOW),
        datetime.combine(last + timedelta(days=1), time.min, _MOSCOW),
    )
    for credit in credits:
        if credit.completed_at and document_digest(credit.transaction_id) not in observed:
            posted = credit.completed_at.astimezone(_MOSCOW).date()
            gaps.setdefault(posted, set()).add("invoice_missing_in_statement")
    return gaps


async def audit_registers(config: PaymentProvidersConfig, work_items: WorkItemService) -> int:
    """Check each expected day independently. A later successful day never masks a gap."""
    if not config.register_directory:
        raise ValueError("Missing register mount")
    today = utcnow().astimezone(_MOSCOW).date()
    failures = 0
    providers = [key for key, entry in config.providers.items() if entry.enabled]
    if not providers:
        raise ValueError("No active register provider")
    for provider in providers:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", provider):
            raise ValueError("Invalid register provider")
        folder = Path(config.register_directory) / provider
        try:
            data = await asyncio.to_thread((folder / "source.json").read_bytes)
            source = RegisterSource.model_validate_json(data)
        except (ValueError, OSError):
            await _report(work_items, provider, today, ["invalid_register_source"])
            failures += 1
            continue
        latest = await _history(provider)
        current = list(source.due(today))
        if not current:
            continue
        days = [source.first + timedelta(days=i) for i in range((current[-1] - source.first).days + 1)]
        unresolved: set[date] = set()
        for day in days:
            evidence = latest[day].verified_data() if day in latest else None
            if (not evidence or evidence["issues"]
                    or (source.invoices and "matched_invoices" not in evidence)):
                unresolved.add(day)
        # Always check the current window. Catch up older days even after a scheduler outage.
        older = sorted(unresolved.difference(current))
        # Rotate retries. A permanently missing early day must not starve more recent gaps.
        if len(older) > source.window_days:
            offset = (today.toordinal() * source.window_days) % len(older)
            older = older[offset:] + older[:offset]
        # A corrected statement can arrive long after its original package was verified.
        requested = sorted(day for day in source.recheck_days if source.first <= day <= current[-1])
        for day in dict.fromkeys(current + older[:source.window_days] + requested):
            control = None
            report = None
            try:
                control, files = await asyncio.to_thread(_package, folder, source, provider, day)
                incoming = folder / day.isoformat() / "incoming.json" if control.incoming_rows is not None else None
                report = await reconcile_registers(control, files, incoming=incoming)
            except FileNotFoundError:
                reasons = ["missing_package"]
            except (OSError, ValueError):
                reasons = ["invalid_package"]
            else:
                reasons = _reasons(report)
                logger.info(
                    "payments.register_checked", day=day.isoformat(), rows=report.rows, matched=report.matched,
                    historical=report.historical_rows, differences=len(report.differences),
                    file_digests=report.file_digests, issues=len(reasons),
                )
            latest[day] = await _archive(provider, day, latest.get(day), reasons, control, report)
            if reasons:
                unresolved.add(day)
                await _report(work_items, provider, day, reasons)
            else:
                unresolved.discard(day)
        if source.invoices:
            for day, issues in (await invoice_gaps(source.first, current[-1], latest)).items():
                unresolved.add(day)
                await _report(work_items, provider, day, sorted(issues))
        failures += len(unresolved)
        through = min(unresolved) - timedelta(days=1) if unresolved else current[-1]
        logger.info(
            "payments.register_coverage", provider=provider, outstanding=len(unresolved),
            through=through.isoformat() if through >= source.first else None,
        )
        if unresolved:
            logger.error("payments.register_incomplete", provider=provider, oldest=min(unresolved).isoformat())
    return failures
