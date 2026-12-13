"""Desktop coverage accepts executed cases only on the requested revision."""

from pathlib import Path

from scripts.gates.desktop.coverage_matrix import check_execution

NODE = "tests/ui/desktop/test_sample.py::test_run"


def test_desktop_coverage_requires_build_and_complete_results(tmp_path: Path) -> None:
    report = tmp_path / "results.xml"
    _ = report.write_text(
        '<testsuites><testsuite name="desktop-abc">'
        + '<testcase classname="tests.ui.desktop.test_sample" name="test_run[mac]"/>'
        + "</testsuite></testsuites>",
        encoding="utf-8",
    )
    assert not check_execution(report, "abc", {NODE})
    assert check_execution(report, "abc", set())
    assert check_execution(report, "def", {NODE})
    assert check_execution(report, "abc", {NODE, "missing"})


def test_desktop_coverage_rejects_skips_and_retries(tmp_path: Path) -> None:
    report = tmp_path / "results.xml"
    for status in ("skipped", "error", "failure", "rerunFailure", "rerunError"):
        _ = report.write_text(
            '<testsuite name="desktop-abc">'
            + '<testcase classname="tests.ui.desktop.test_sample" name="test_run"/>'
            + f'<testcase classname="tests.ui.desktop.test_sample" name="test_run"><{status}/></testcase>'
            + "</testsuite>",
            encoding="utf-8",
        )
        assert check_execution(report, "abc", {NODE}), status


def test_desktop_coverage_requires_each_registered_variant_once(tmp_path: Path) -> None:
    report = tmp_path / "variants.xml"
    required = {NODE, f"{NODE}[error]", f"{NODE}[window-reload]"}

    def check(*variants: str) -> list[str]:
        cases = "".join(
            f'<testcase classname="tests.ui.desktop.test_sample" name="test_run[{name}]"/>' for name in variants
        )
        _ = report.write_text(f'<testsuite name="desktop-abc">{cases}</testsuite>', encoding="utf-8")
        return check_execution(report, "abc", required)

    assert check("error")
    assert check("error", "window-reload", "error")
    assert not check("error", "window-reload")
