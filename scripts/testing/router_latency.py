"""Measure Router SLOs from matching Prometheus counters, without interpolating percentiles."""

from collections.abc import Sequence
from decimal import Decimal
from typing import Literal

type BillingMode = Literal["byok", "managed"]

_ADMISSION_MS: dict[BillingMode, tuple[int, int]] = {"byok": (5, 10), "managed": (8, 12)}


def _counts(snapshot: str, stage: str, limits: tuple[int, int]) -> tuple[int, int, int]:
    prefix = f"router_{stage}_seconds"
    targets = [f'{prefix}_bucket{{le="{Decimal(limit) / 1000}"}}' for limit in limits]
    names = [*targets, f"{prefix}_count"]
    found: dict[str, int] = {}
    for line in snapshot.splitlines():
        if not line.startswith(prefix):
            continue
        name, _, value = line.partition(" ")
        if name in names:
            if name in found:
                raise ValueError(f"duplicate {stage} series")
            found[name] = int(value)
    if len(found) != len(names):
        raise ValueError(f"missing {stage} series")
    lower, upper, count = (found[name] for name in names)
    if not 0 <= lower <= upper <= count:
        raise ValueError(f"inconsistent {stage} counters")
    return lower, upper, count


def latency_report(
    before: Sequence[str], after: Sequence[str], *, mode: BillingMode, samples: Sequence[int],
) -> dict[str, dict[str, int | bool]]:
    """Include every reply from every replica exactly once. Preserve replica order across snapshots."""
    if not samples or any(n <= 0 for n in samples):
        raise ValueError("no measurements for a Router replica")
    report: dict[str, dict[str, int | bool]] = {}
    for stage, limits in (("admission", _ADMISSION_MS[mode]), ("confirmation", (8, 15))):
        lower = upper = 0
        for start, end, size in zip(before, after, samples, strict=True):
            left, right, count = _counts(start, stage, limits)
            current_left, current_right, current_count = _counts(end, stage, limits)
            if current_count - count != size or not 0 <= current_left - left <= current_right - right <= size:
                raise ValueError(f"{stage} counters do not match the measured requests")
            lower += current_left - left
            upper += current_right - right
        total = sum(samples)
        report[stage] = {
            "samples": total, "p95_limit_ms": limits[0], "p99_limit_ms": limits[1],
            "within_p95": lower, "within_p99": upper,
            "p95_pass": 100 * lower >= 95 * total, "p99_pass": 100 * upper >= 99 * total,
        }
    return report
