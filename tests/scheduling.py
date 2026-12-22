"""Spread slow resources over the xdist load queue without changing any nodeid."""

import asyncio
import inspect
import os
import tomllib
from collections import defaultdict
from collections.abc import Iterable, Sequence
from itertools import islice
from pathlib import Path
from typing import NamedTuple, Protocol, override, runtime_checkable
from uuid import uuid4

import pytest
from pydantic import BaseModel
from xdist.remote import Producer
from xdist.scheduler.load import LoadScheduling
from xdist.workermanage import WorkerController

from scripts.testing.resources import RESOURCE_DIR, startup, startup_status, wait_for_startup
from tests.fixtures.shared_setup import SharedFixture

GUEST_BUDGET = pytest.StashKey[int | None]()


class _DispatchPlan(BaseModel):
    capacities: list[int]
    preparations: dict[str, frozenset[int]]
    builds: list[frozenset[int]]


@runtime_checkable
class _Worker(Protocol):
    workerinput: dict[str, object]


class _Node(_Worker, Protocol):
    config: pytest.Config


def pytest_configure_node(node: _Node) -> None:
    # xdist sets dist=no on the worker itself. Use the controller's actual policy.
    if node.config.getoption("dist") == "load" and RESOURCE_DIR in os.environ:
        directory = Path(os.environ[RESOURCE_DIR])
        node.workerinput["guest_budget"] = node.config.stash.get(GUEST_BUDGET, None)
        node.workerinput["dispatch_file"] = str(directory / f"{uuid4().hex}.dispatch")


GUEST_FIXTURES = frozenset({"vm", "sdk", "queued_flows", "editor_code", "director_flow", "share_session", "embed_stream"})
_SANDBOX_ACCESS = frozenset({"sandbox_client", "sandbox_services"})


def _resource(item: pytest.Item) -> str:
    fixtures = item.fixturenames if isinstance(item, pytest.Function) else ()
    if "queued_flows" in fixtures and not item.get_closest_marker("real_taskiq"):
        raise pytest.UsageError(f"queued_flows requires real_taskiq for {item.nodeid}")
    if "clean_geo_import" in fixtures or item.get_closest_marker("geo_import"):
        return "geo_import"
    if "geo_directory_ready" in fixtures:
        return "geo_read"
    if "telegram_poll" in fixtures:
        return "telegram"
    if "native_window_slot" in fixtures or item.path.name == "desktop_mcp_pilot.py":
        return "window"
    if item.get_closest_marker("livekit_egress"):
        return "egress"
    marker = item.get_closest_marker("sandbox_vm")
    paired = "cross_language_tools" in fixtures
    if marker:
        options = marker.kwargs
        slots = options.get("slots", 2 if paired else 1)
        exclusive = options.get("exclusive", False)
        if (
            marker.args or options.keys() - {"build", "slots", "exclusive"}
            or type(slots) is not int or slots not in (1, 2) or (paired and slots < 2)
            or type(exclusive) is not bool or (exclusive and "slots" in options)
        ):
            raise pytest.UsageError(f"Invalid sandbox_vm reservation for {item.nodeid}")
        if exclusive:
            return "sandbox_exclusive"
        paired = slots == 2
    if paired:
        return "sandbox_pair"
    if marker or not GUEST_FIXTURES.isdisjoint(fixtures):
        return "sandbox"
    # Catalogs and readiness use the same HTTP client without starting a guest.
    if isinstance(item, pytest.Function) and not _SANDBOX_ACCESS.isdisjoint(fixtures):
        if not _SANDBOX_ACCESS.isdisjoint(inspect.signature(item.obj).parameters) or any(
            not _SANDBOX_ACCESS.isdisjoint(marker.args) for marker in item.iter_markers("usefixtures")
        ):
            return "sandbox"
    if "require_sandbox" in fixtures and item.path.stem.startswith("test_sandbox_"):
        return "sandbox"
    if "require_sandbox" in fixtures:
        return "flows"
    if item.nodeid.startswith("tests/ui/"):
        return "ui"
    return "other"


def interleave[T](
    entries: Iterable[tuple[str, T]],
    *,
    workers: int,
    sandbox_slots: int,
) -> list[T]:
    """Merge in proportion to queue size. Preserve order within each resource."""
    queues: dict[str, list[T]] = defaultdict(list)
    for resource, item in entries:
        queues[resource].append(item)
    # Load gives each worker a pair on initial dispatch (maxschedchunk=1).
    # For a short VM queue keep those pairs on the available physical slots.
    # Otherwise time spent waiting for a guest consumes the other workers.
    count = sum(map(len, queues.values()))
    guests = len(queues.get("sandbox", ()))
    start: list[T] = []
    if (
        workers > sandbox_slots
        and count >= workers * 2
        and sandbox_slots < guests <= sandbox_slots * 2
    ):
        start = queues.pop("sandbox")
    # Rare resources go first on ties. The first test in each queue starts early.
    ordered = sorted(queues.values(), key=len)
    ranked = [(index / len(queue), item) for queue in ordered for index, item in enumerate(queue)]
    ranked.sort(key=lambda pair: pair[0])
    return start + [item for _, item in ranked]


def _limits(guest_budget: int | None = None) -> dict[str, int]:
    capacity = Path(__file__).resolve().parents[1] / "deploy/sandbox/capacity.toml"
    with capacity.open("rb") as stream:
        slots = tomllib.load(stream)["slots"]
    if not isinstance(slots, int) or slots < 1:
        raise pytest.UsageError(f"Invalid Sandbox capacity in {capacity}")
    if guest_budget is not None:
        slots = min(slots, guest_budget)
    single = ("sandbox_exclusive", "telegram", "window", "egress", "geo_import")
    # The live Geo suite shares one browser GPU process. A burst of six
    # MapLibre pages can exhaust all six call deadlines at once.
    return {"sandbox": slots, **dict.fromkeys(single, 1), "geo_read": 3, "sandbox_pair": slots // 2}


def _codes(limits: dict[str, int]) -> dict[str, int]:
    return {name: index for index, name in enumerate(limits, 1)}


@pytest.hookimpl(tryfirst=True)
def pytest_collection_finish(session: pytest.Session) -> None:
    """Publish fixture-derived limits before xdist sends the final, unchanged node IDs."""
    if not isinstance(session.config, _Worker) or "dispatch_file" not in session.config.workerinput:
        # With no scheduler the shared UI directory must still outlive all publishers.
        session.items.sort(key=lambda item: _resource(item) == "geo_read")
        return
    worker = session.config.workerinput
    path = worker.get("dispatch_file")
    count = worker["workercount"]
    if not isinstance(path, str) or not isinstance(count, int):
        return
    budget = worker.get("guest_budget")
    limits = _limits(budget if isinstance(budget, int) else None)
    resources = {item: _resource(item) for item in session.items}
    if not limits["sandbox_pair"] and "sandbox_pair" in resources.values():
        raise pytest.UsageError("Paired Sandbox calls require at least two Kata slots")
    if count > 1:
        session.items[:] = interleave(
            # One queue per resource. Per-file queues put every Flows module
            # at rank zero and starve other services during the cold start.
            ((resource, item) for item, resource in resources.items()),
            workers=count,
            sandbox_slots=limits["sandbox"],
        )
    # Capacity is independent of setup. A single test can depend on several publications.
    codes = _codes(limits)
    groups: dict[str, set[int]] = defaultdict(set)
    builds: dict[tuple[str, str], set[int]] = defaultdict(set)
    for index, item in enumerate(session.items):
        if isinstance(item, pytest.Function):
            language = item.callspec.params.get("language") if hasattr(item, "callspec") else None
            marker = item.get_closest_marker("sandbox_vm")
            if marker and (family := marker.kwargs.get("build")):
                if not isinstance(family, str) or not isinstance(language, str):
                    raise pytest.UsageError(f"Invalid Sandbox build for {item.nodeid}")
                builds[family, language].add(index)
            for name in item.fixturenames:
                if step := SharedFixture.__members__.get(name):
                    groups[step.receipt(language)].add(index)
    plan = _DispatchPlan(
        capacities=[codes.get(resources[item], 0) for item in session.items],
        builds=[frozenset(group) for group in builds.values() if len(group) > 1],
        preparations={step: frozenset(indices) for step, indices in groups.items()},
    )
    _ = Path(path).write_text(plan.model_dump_json())


class GuestPool(NamedTuple):
    single: int
    pair: int
    exclusive: int

    def slots(self, resource: int, total: int) -> int:
        if resource == self.exclusive:
            return total
        if resource == self.pair:
            return 2
        return int(resource == self.single)


def dispatch(
    pending: list[int],
    assigned: Sequence[int],
    others: Sequence[Sequence[int]],
    resources: bytes,
    limits: tuple[int, ...],
    *,
    guests: GuestPool | None = None,
    publication: tuple[int, int] | None = None,
    cold: Sequence[frozenset[int]] = (),
) -> list[int]:
    """The two xdist lookahead positions of a worker share one resource reservation."""
    available = list(limits)
    total = limits[guests.single] if guests else 0
    free = total
    for queue in others:
        reserved = {resources[index] for index in queue}
        for resource in reserved:
            available[resource] -= 1
        if guests and reserved:
            # The parent guest remains live during a nested call. The worker's
            # lookahead runs later and shares the larger of the two reservations.
            free -= max(guests.slots(resource, total) for resource in reserved)
    if guests:
        available[guests.single] = free
        available[guests.pair] = free // 2
        available[guests.exclusive] = int(free == total)

    # All consumers share one session receipt. A later publisher would invalidate it.
    # The final publisher may carry the first reader as its sequential lookahead.
    writer, reader = publication or (-1, -1)
    writers_pending: bool | None = None

    publishing = [group for group in cold if any(not group.isdisjoint(queue) for queue in others)]

    def eligible(index: int) -> bool:
        nonlocal writers_pending
        if publishing and any(index in group for group in publishing):
            return False
        resource = resources[index]
        if resource == reader:
            if available[reader] <= 0 or available[writer] < limits[writer]:
                return False
            # Many readers can precede the first writer. Scan once per queue state.
            if writers_pending is None:
                writers_pending = any(resources[i] == writer for i in pending)
            return not writers_pending
        return not resource or available[resource] > 0

    batch: list[int] = []
    if not assigned:
        # Start a whole-pool request before other workers claim individual slots.
        first = None
        if guests and available[guests.exclusive]:
            first = next(
                (i for i, index in enumerate(pending) if resources[index] == guests.exclusive and eligible(index)),
                None,
            )
        if first is None:
            first = next((i for i, index in enumerate(pending) if eligible(index)), None)
        if first is None:
            return []
        batch.append(pending.pop(first))
        if resources[batch[0]] == writer:
            writers_pending = None

    # Keep a busy slot hot. Do not reserve two different scarce resources when
    # one of their tests can already start on a free worker.
    active = resources[(assigned or batch)[0]]
    if active and active != reader and available[active] > 0:
        matches = (i for i, index in enumerate(pending) if resources[index] == active and eligible(index))
        same = list(islice(matches, available[active]))
        if len(same) == available[active]:
            batch.append(pending.pop(same[0]))
            return batch
    has_readers = publication and active == publication[0] and any(resources[i] == reader for i in pending)
    if not assigned and not has_readers and len(pending) <= sum(not queue for queue in others):
        if not guests or not guests.slots(active, total) or not any(
            guests.slots(resources[index], total) + guests.slots(active, total) > free for index in pending
        ):
            return batch
    # Fill the lookahead with ordinary work before taking the last free slot
    # that could be used immediately on another idle worker.
    second = None
    if active or any(not queue for queue in others):
        second = next((i for i, index in enumerate(pending) if not resources[index] and eligible(index)), None)
    if second is None:
        second = next((i for i, index in enumerate(pending) if eligible(index)), None)
    if second is not None:
        batch.append(pending.pop(second))
    return batch


class CapacityScheduling(LoadScheduling):
    """Keep xdist's collection, crash recovery and accounting. Limit only dispatch."""

    def __init__(self, config: pytest.Config, log: Producer) -> None:
        super().__init__(config, log)
        self.directory = Path(os.environ[RESOURCE_DIR])
        self.plan: _DispatchPlan | None = None
        self.resources = b""
        self.preparations: dict[str, frozenset[int]] = {}
        self.builds: list[frozenset[int]] = []
        self.ready: set[str] = set()
        self.waiting: set[str] = set()
        self.constrained = False
        limits = _limits(config.stash.get(GUEST_BUDGET, None))
        self.limits = (0, *limits.values())
        codes = _codes(limits)
        self.guests = GuestPool(codes["sandbox"], codes["sandbox_pair"], codes["sandbox_exclusive"])
        self.geo = (codes["geo_import"], codes["geo_read"])
        self.publication: tuple[int, int] | None = None

    @override
    def add_node_collection(self, node: WorkerController, collection: Sequence[str]) -> None:
        path = Path(str(node.workerinput["dispatch_file"]))
        plan = _DispatchPlan.model_validate_json(path.read_bytes(), strict=True)
        path.unlink()
        resources = bytes(plan.capacities)
        if len(resources) != len(collection) or (self.plan is not None and self.plan != plan):
            raise pytest.UsageError(f"Inconsistent resource collection on {node.gateway.id}")
        if self.plan is None:
            self.plan = plan
            self.builds = plan.builds
            self.preparations = plan.preparations
            self.resources = resources
            self.constrained = any(resources) or bool(self.preparations)
            if self.geo[1] in resources:
                self.publication = self.geo
        super().add_node_collection(node, collection)

    @override
    def schedule(self) -> None:
        if self.collection is None:
            # Standalone pytest can attach to an already prepared test-up stack.
            readiness = startup_status(self.directory, "readiness")
            if readiness is not None:
                with startup(self.directory, "pytest-dispatch", owner="xdist"):
                    try:
                        asyncio.run(wait_for_startup(self.directory, "readiness", readiness, timeout=600))
                    except (RuntimeError, TimeoutError) as error:
                        raise pytest.UsageError(f"Stack unavailable before dispatch: {error}") from error
            if self.preparations:
                _ = self.config.pluginmanager.register(self)
        super().schedule()

    def _published(self, name: str) -> bool:
        record = startup_status(self.directory, name)
        if record is None or record.status != "ready":
            self.waiting.add(name)
            return False
        self.waiting.discard(name)
        self.ready.add(name)
        return True

    def _wake_idle(self, *, exclude: WorkerController | None = None) -> None:
        if self.pending:
            for node, queue in self.node2pending.items():
                if node is not exclude and len(queue) < 2:
                    self.check_schedule(node)

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        # A publisher can be running a long call (or waiting for its peers).
        # A successful setup alone does not authorize readers. Check the receipt.
        if not self.waiting or not self.pending or report.when != "setup" or not report.passed:
            return
        if any(self._published(name) for name in tuple(self.waiting)):
            self._wake_idle()

    def _releases_capacity(self, index: int) -> bool:
        return bool(self.resources[index]) or any(index in group for group in self.preparations.values())

    @override
    def _send_tests(self, node: WorkerController, num: int) -> None:
        # A worker waits for a second index or shutdown before starting its last item.
        # For short suites xdist distributes singletons round-robin. A limited queue
        # still needs a lookahead when the other workers cannot take those items.
        if not self.constrained:
            return super()._send_tests(node, num)
        if node.shutting_down or not self.pending:
            return
        assigned = self.node2pending[node]
        if len(assigned) >= 2:
            return
        others = [
            queue for owner, queue in self.node2pending.items()
            if owner is not node and (queue or not owner.shutting_down)
        ]
        # A validation may run inside the test call. Keep other workers off
        # that program until the first invocation completes, including codegen.
        cold = self.builds.copy()
        for name, group in self.preparations.items():
            if name in self.ready or all(group.isdisjoint(queue) for queue in others):
                continue
            if not self._published(name):
                cold.append(group)
        batch = dispatch(
            self.pending,
            assigned,
            others,
            self.resources,
            self.limits,
            guests=self.guests,
            publication=self.publication,
            cold=cold,
        )
        assigned.extend(batch)
        if batch:
            node.send_runtest_some(batch)
        if len(assigned) != 1:
            return
        # Shutdown is irreversible. Keep an ordinary lookahead while a running
        # owner can wake this worker. Between consecutive reservations the owner
        # has just one index until mark_test_complete refills its lookahead.
        if self.pending and not self._releases_capacity(assigned[0]) and any(
            queue and self._releases_capacity(queue[0]) for queue in others
        ):
            # When only guests remain, surplus workers can run their last ordinary
            # check immediately. Keeping them alive cannot increase VM throughput.
            slots = self.limits[self.guests.single]
            if sum(not peer.shutting_down for peer in self.node2pending) <= slots or any(
                not self.guests.slots(self.resources[index], slots) for index in self.pending
            ):
                return
        if not self.pending or any(peer is not node and not peer.shutting_down for peer in self.node2pending):
            node.shutdown()

    @override
    def mark_test_complete(self, node: WorkerController, item_index: int, duration: float = 0) -> None:
        if not self.constrained or not self._releases_capacity(item_index):
            return super().mark_test_complete(node, item_index, duration)
        self.node2pending[node].remove(item_index)
        if self.builds:
            self.builds = [group for group in self.builds if item_index not in group]
        # Give newly released capacity to idle workers before reserving the
        # current worker's next lookahead. This applies to both Kata and Geo.
        self._wake_idle(exclude=node)
        self.check_schedule(node, duration=duration)


def pytest_xdist_make_scheduler(config: pytest.Config, log: Producer) -> CapacityScheduling | None:
    if config.getoption("dist") == "load" and RESOURCE_DIR in os.environ:
        return CapacityScheduling(config, log)
    return None
