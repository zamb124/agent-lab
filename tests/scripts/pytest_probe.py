"""Isolated pytest plugin checks. No project conftests, services or parent worker IDs."""

import os
import subprocess
import sys
from pathlib import Path

from scripts.testing.inventory import capture_pytest_inventory, verify_pytest
from scripts.testing.resources import RESOURCE_DIR


def run_pytest_probe(
    path: Path, plugin: str, *, workers: int = 0, subtests: int = 0, env: dict[str, str] | None = None,
    expected_exit: int = 0,
) -> str:
    path = path.resolve()
    report = path.parent / "report"
    report.mkdir()
    inventory = capture_pytest_inventory(path.parent, report, (path.name,))
    root = Path(__file__).resolve().parents[2]
    child = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    child.update({
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        RESOURCE_DIR: str(path.parent),
        **(env or {}),
    })
    options = ("-n", str(workers), "--maxschedchunk=1") if workers else ()
    result = subprocess.run(
        (
            sys.executable, "-m", "pytest", "--noconftest", "--rootdir", str(path.parent),
            "-o", "addopts=", "-o", f"cache_dir={path.parent / 'cache'}", "-q", "--tb=short",
            "-p", "xdist.plugin", "-p", "scripts.testing.evidence", "--evidence-dir", str(report),
            "--junitxml", str(report / "junit.xml"), "-p", plugin, *options, str(path),
        ),
        cwd=root, env=child, capture_output=True, text=True, timeout=120, check=False,
    )
    output = result.stdout + result.stderr
    assert result.returncode == expected_exit, output
    if expected_exit:
        return output
    receipt = verify_pytest(path.parent, report, inventory)
    assert sum(map(len, receipt.subtests.values())) == subtests
    return output
