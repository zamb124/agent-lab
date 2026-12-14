"""Сопоставимость диагностических программ и нагрузки через HTTP."""

from apps.sandbox.services.sdk import function_project
from core.capabilities import CAPABILITY_LANGUAGES, CapabilityManifest
from scripts.testing.sandbox_load import programs


def test_profile_measures_the_same_functions_as_http() -> None:
    manifest = CapabilityManifest(version="load", capabilities=[])
    baseline = dict(programs())
    probes = dict(programs(markers=True))
    assert set(baseline) == set(probes) == set(CAPABILITY_LANGUAGES)
    for language, code in baseline.items():
        measured = probes[language]
        assert measured.count("probe.enter") == measured.count("probe.leave") == 1
        assert measured.index("probe.enter") < measured.index("probe.leave")
        assert "".join(line for line in measured.splitlines(keepends=True) if "probe." not in line) == code
        original = function_project(language, code, None, manifest)
        instrumented = function_project(language, measured, None, manifest)
        assert original["sandbox.toml"] == instrumented["sandbox.toml"]
        assert original.keys() == instrumented.keys()
