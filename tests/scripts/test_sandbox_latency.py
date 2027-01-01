"""Сопоставимость диагностических программ и нагрузки через HTTP."""

import pytest
from pydantic import ValidationError

from core.capabilities import CAPABILITY_LANGUAGES
from scripts.testing.sandbox_comparison import Measurement, summarize
from scripts.testing.sandbox_load import programs


def test_profile_measures_the_same_functions_as_http() -> None:
    baseline = dict(programs())
    probes = dict(programs(markers=True))
    assert set(baseline) == set(probes) == set(CAPABILITY_LANGUAGES)
    for language, code in baseline.items():
        measured = probes[language]
        assert measured.count("probe.enter") == measured.count("probe.leave") == 1
        assert measured.index("probe.enter") < measured.index("probe.leave")
        assert "".join(line for line in measured.splitlines(keepends=True) if "probe." not in line) == code


def _series() -> list[Measurement]:
    return [
        Measurement(name="python", run=i, hot=True, refill=10, reserve=0.25, frame=t - 0.25, total=t)
        for i, t in enumerate([1000, *range(1, 100), 200])
    ]


def test_comparison_discards_only_first_assignment_and_includes_outliers() -> None:
    metrics = summarize("python", _series(), 100)
    assert metrics["total"] == {"p50": 50, "p95": 95, "p99": 99, "max": 200}
    assert metrics["frame"]["p95"] == 94.75


@pytest.mark.parametrize("change", [{"name": "go"}, {"run": 11}, {"hot": False}, {"total": 42.0}])
def test_comparison_rejects_mixed_series(change: dict[str, object]) -> None:
    rows = _series()
    rows[10] = rows[10].model_copy(update=change)
    with pytest.raises(ValueError, match="at 10"):
        _ = summarize("python", rows, 100)


def test_comparison_rejects_incomplete_or_nonfinite_series() -> None:
    rows = _series()
    with pytest.raises(ValueError, match="incomplete"):
        _ = summarize("python", rows[:-1], 100)
    with pytest.raises(ValidationError):
        _ = Measurement.model_validate({**rows[1].model_dump(), "total": float("nan")})
