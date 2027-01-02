"""A missing sample cannot make a release appear faster."""

import pytest

from scripts.testing.router_latency import latency_report


def _snapshot(fast: int, within: int, total: int) -> str:
    return "\n".join(
        f'router_{stage}_seconds_bucket{{le="0.008"}} {fast}\n'
        + f'router_{stage}_seconds_bucket{{le="{limit}"}} {within}\n'
        + f'router_{stage}_seconds_count {total}'
        for stage, limit in (("admission", "0.012"), ("confirmation", "0.015"))
    )


def test_router_latency_aggregates_deltas_and_keeps_exact_limits() -> None:
    report = latency_report(
        [_snapshot(20, 20, 21), _snapshot(0, 0, 0)],
        [_snapshot(25, 29, 31), _snapshot(90, 90, 90)],
        mode="managed", samples=[10, 90],
    )
    for stage in report.values():
        assert stage["within_p95"] == 95 and stage["within_p99"] == 99 and stage["samples"] == 100
        assert stage["p95_pass"] and stage["p99_pass"]
    result = latency_report([_snapshot(0, 0, 0)], [_snapshot(94, 98, 100)], mode="managed", samples=[100])
    assert not result["confirmation"]["p95_pass"] and not result["admission"]["p99_pass"]


@pytest.mark.parametrize("after", [
    "", _snapshot(1, 2, 2), _snapshot(10, 11, 12), _snapshot(4, 8, 16),
    _snapshot(16, 15, 16), _snapshot(11, 15, 16) + "\n" + _snapshot(11, 15, 16),
    _snapshot(11, 15, 16).replace("0.012", "0.01"),
])
def test_router_latency_rejects_missing_reset_or_inconsistent_metrics(after: str) -> None:
    with pytest.raises(ValueError):
        _ = latency_report([_snapshot(5, 6, 6)], [after], mode="managed", samples=[10])
