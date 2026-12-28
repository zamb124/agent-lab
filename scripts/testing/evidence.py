"""Controller-only pytest evidence, identified by native nodeid including parameters."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Generator, Sequence
from pathlib import Path
from typing import final

import pytest

from scripts.testing.local_models import MISSING_MODEL, MODEL_SKIP_PROPERTY
from scripts.testing.paths import ReportNode, worker_label, write_json

NODE_PROPERTY = "linnex.nodeid"
SUBTEST_PROPERTY = "linnex.subtests"
MODEL_SKIP = [("setup", "skipped"), ("teardown", "passed")]
SUCCESS = [("setup", "passed"), ("call", "passed"), ("teardown", "passed")]


def failed_nodes(
    phases: dict[str, list[tuple[str, str]]], subtests: dict[str, list[str]],
    unavailable_models: dict[str, str] | None = None,
) -> list[str]:
    skips = unavailable_models or {}
    failed = {node for node, steps in phases.items() if steps != (MODEL_SKIP if node in skips else SUCCESS)}
    for node, reason in skips.items():
        if node not in phases or node in subtests or not reason.startswith(MISSING_MODEL) or reason == MISSING_MODEL:
            failed.add(node)
    for node, outcomes in subtests.items():
        if node not in phases or not outcomes or any(value != "passed" for value in outcomes):
            failed.add(node)
    return sorted(failed)


@final
class Evidence:
    def __init__(self, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self.directory = directory
        self.collection = directory / "collected.json"
        self.collection.touch(exist_ok=False)
        self.ids: tuple[str, ...] | None = None
        self.lost_workers: list[str] = []
        self.phases: dict[str, list[tuple[str, str]]] = defaultdict(list)
        self.subtests: dict[str, list[str]] = defaultdict(list)
        self.unavailable_models: dict[str, str] = {}

    def collect(self, ids: Sequence[str]) -> None:
        if self.ids is None:
            self.ids = tuple(ids)
            write_json(self.collection, self.ids, indent=None)
        elif self.ids != tuple(ids):
            missing = Counter(self.ids) - Counter(ids)
            added = Counter(ids) - Counter(self.ids)
            if missing or added:
                detail = f"missing={missing.most_common(3)}, added={added.most_common(3)}"
            else:
                first = next(i for i, node in enumerate(ids) if self.ids[i] != node)
                detail = f"order at {first}: expected {self.ids[first]!r}, got {ids[first]!r}"
            raise ValueError(f"Inconsistent worker collection: {detail}")

    def record(self, nodeid: str, phase: str, outcome: str) -> None:
        self.phases[nodeid].append((phase, outcome))

    @property
    def missing(self) -> list[str]:
        return sorted(set(self.ids or ()) - self.phases.keys())

    @property
    def failed(self) -> list[str]:
        return failed_nodes(self.phases, self.subtests, self.unavailable_models)

    @property
    def complete(self) -> bool:
        ids = self.ids
        return (
            bool(ids)
            and len(ids) == len(self.phases)
            and set(ids) == self.phases.keys()
            and not self.lost_workers
            and not self.failed
        )

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node: ReportNode, error: object | None) -> None:
        # Allow xdist to finish the inventory, but never certify a recovered crash.
        if error is not None:
            self.lost_workers.append(worker_label(node))

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, ids: Sequence[str]) -> None:
        self.collect(ids)

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        if session.items:
            self.collect([item.nodeid for item in session.items])

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        outcome = "xfail" if hasattr(report, "wasxfail") else report.outcome
        if report.when == "setup" and outcome == "skipped" and isinstance(report.longrepr, tuple):
            for key, reason in report.user_properties:
                if key == MODEL_SKIP_PROPERTY and isinstance(reason, str) and report.longrepr[2] == f"Skipped: {reason}":
                    self.unavailable_models[report.nodeid] = reason
        if outcome != "passed" and not (outcome == "skipped" and report.nodeid in self.unavailable_models):
            # The controller is the only writer. Keep failures even if a later
            # worker restart aborts the session before pytest prints its summary.
            match report:
                case pytest.TestReport(worker_id=str(worker_id)):
                    worker = worker_id
                case _:
                    worker = "master"
            entry = {
                "nodeid": report.nodeid,
                "worker": worker,
                "phase": report.when,
                "outcome": outcome,
                "detail": str(report.longrepr),
            }
            with (self.directory / "failures.jsonl").open("a", encoding="utf-8") as stream:
                _ = stream.write(json.dumps(entry, ensure_ascii=False) + "\n")
        # xdist may deliver subtests before the parent's setup report.
        if isinstance(report, pytest.SubtestReport):
            self.subtests[report.nodeid].append(outcome)
            return
        # JUnit finalizes the case from the teardown report, including under xdist.
        if report.when == "teardown":
            report.user_properties.append((NODE_PROPERTY, report.nodeid))
            if outcomes := self.subtests.get(report.nodeid):
                report.user_properties.append((SUBTEST_PROPERTY, str(len(outcomes))))
        self.record(report.nodeid, report.when, outcome)

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_sessionfinish(
        self, session: pytest.Session, exitstatus: int,
    ) -> Generator[None, None, None]:
        """Preserve phase evidence even if a reporter fails during shutdown."""
        finished = False
        try:
            yield
            finished = True
        finally:
            self.write_result(session, finished and exitstatus == session.exitstatus == 0)

    def write_result(self, session: pytest.Session, success: bool) -> None:
        ids = self.ids or ()
        result = {
            "collected": len(ids),
            "executed": len(self.phases) - len(self.unavailable_models),
            "unavailable_models": self.unavailable_models,
            "missing": self.missing,
            "unexpected": sorted(self.phases.keys() - set(ids)),
            "duplicates": len(ids) - len(set(ids)),
            "failed": self.failed,
            "lost_workers": self.lost_workers,
            "phases": self.phases,
            "subtests": self.subtests,
            "complete": self.complete and success,
        }
        write_json(self.directory / "results.json", result, indent=None)
        if not result["complete"]:
            if session.exitstatus == 0:
                session.exitstatus = pytest.ExitCode.TESTS_FAILED
            print(
                f"Неполный прогон: {len(self.missing)} не начато, {len(self.failed)} без успеха. "
                + f"Потеряно воркеров {len(self.lost_workers)}. {self.directory}"
            )


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--evidence-dir", type=Path, help="Fresh directory for strict run evidence")


def pytest_configure(config: pytest.Config) -> None:
    directory = config.getoption("--evidence-dir")
    if (
        isinstance(directory, Path)
        and not hasattr(config, "workerinput")
        and not config.getoption("collectonly")
    ):
        _ = config.pluginmanager.register(Evidence(directory))


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> Generator[None, None, None]:
    """Detect plugins or CLI filters dropping individual parameter variants before xdist."""
    if config.getoption("--evidence-dir") is None:
        yield
        return
    expected = Counter(item.nodeid for item in items)
    yield
    actual = Counter(item.nodeid for item in items)
    if expected != actual:
        raise pytest.UsageError(
            f"Collection changed: removed {expected - actual}, added {actual - expected}"
        )
