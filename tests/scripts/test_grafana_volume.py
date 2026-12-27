"""Minimum volume must be enforced before Grafana evaluates a ratio."""

from scripts.gates.repo.grafana_alerts import needs_volume_query


def test_volume_filter_requires_positive_denominator_threshold() -> None:
    total = 'sum by (service) (rate({namespace="platform"} [5m]))'
    assert not needs_volume_query(f"errors / ({total} > 0.2) * 100")
    assert needs_volume_query(f"errors / {total} * 100")
    assert needs_volume_query(f"errors / ({total} > 0) * 100")
    assert needs_volume_query(f"errors / ({total} > bool 0.2) * 100")
    assert needs_volume_query("quantile_over_time(0.99, latency)")
