"""Spread slow resources over the xdist load queue without changing any nodeid."""

import asyncio
import inspect
import os
import sys
from collections import defaultdict
from collections.abc import Iterable, Sequence
from itertools import islice
from pathlib import Path
from typing import NamedTuple, Protocol, final, override, runtime_checkable
from uuid import uuid4

import pytest
from pydantic import BaseModel
from xdist.remote import Producer
from xdist.scheduler.load import LoadScheduling
from xdist.workermanage import WorkerController

from scripts.testing.local_models import required_models
from scripts.testing.paths import UI_WORKERS, call_times
from scripts.testing.resources import (
    DEFER_MODELS,
    REDUCED_DISPATCH,
    RESOURCE_DIR,
    SERIAL_DISPATCH,
    reduced_workers,
    startup,
    startup_status,
    wait_for_startup,
)
from scripts.testing.sandbox_kata import guest_slots
from tests.fixtures.shared_setup import SharedFixture

GUEST_BUDGET = pytest.StashKey[int | None]()
COLLECTED_ML_IMPORTS = pytest.StashKey[frozenset[str]]()
_EMPTY_INDICES: frozenset[int] = frozenset()


class _DispatchPlan(BaseModel):
    capacities: list[int]
    taskiq: frozenset[int]
    windows: frozenset[int]
    slow: frozenset[int]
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


GUEST_FIXTURES = frozenset({
    "vm", "sdk", "library_sdk", "sdk_actor", "queued_flows", "editor_code", "director_flow", "evaluation_flow", "slow_evaluation_flow", "share_session", "embed_stream",
    "child_agent_with_code_interrupt", "inline_subagent",
})
_PREBUILT = {
    "updater_key": "desktop-updater",
    "typescript_sdk": "sdk-build",
    "desktop_shell": "desktop-prepare",
    "native_window_slot": "desktop-binary",
}
_SANDBOX_ACCESS = frozenset({"sandbox_client", "sandbox_service", "sandbox_services"})
_SHARED_CDP = frozenset({"browser_client_http", "browser_runtime"})


def needs_native_window(item: pytest.Item) -> bool:
    return (
        isinstance(item, pytest.Function)
        and "native_window_slot" in item.fixturenames
        and item.get_closest_marker("web_only") is None
    )


def _resource(item: pytest.Item) -> str:
    fixtures = item.fixturenames if isinstance(item, pytest.Function) else ()
    if "queued_flows" in fixtures and not item.get_closest_marker("real_taskiq"):
        raise pytest.UsageError(f"queued_flows requires real_taskiq for {item.nodeid}")
    # The single CPU device queues speech behind all other calls. Keep its
    # producers together, including transitive fixtures and live voice journeys.
    if item.get_closest_marker("inference_cpu") or required_models(item):
        return "inference_cpu"
    if "clean_geo_import" in fixtures or item.get_closest_marker("geo_import"):
        return "geo_import"
    if "geo_directory_ready" in fixtures:
        return "geo_read"
    if "openai_chat_deployment" in fixtures or item.get_closest_marker("catalog_writer"):
        return "catalog_writer"
    # Different test companies still point to the same two IMAP accounts.
    # Reserve the pair through teardown, including remote marker cleanup.
    if "mail_personal_pair" in fixtures:
        return "personal_mail"
    if "telegram_poll" in fixtures:
        return "telegram"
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
    if needs_native_window(item):
        return "window"
    if not _SHARED_CDP.isdisjoint(fixtures):
        return "browser_cdp"
    if item.nodeid.startswith("tests/ui/"):
        return "ui"
    return "other"


def interleave[T](
    entries: Iterable[tuple[str, T]],
    *,
    workers: int,
    sandbox_slots: int,
    durations: dict[T, float] | None = None,
) -> list[T]:
    """Merge proportional queues. Keep constrained resources in collection order."""
    queues: dict[str, list[T]] = defaultdict(list)
    for resource, item in entries:
        queues[resource].append(item)
    if durations and "other" in queues:
        queues["other"] = spread_calls(queues["other"], durations)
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


def spread_calls[T](items: list[T], durations: dict[T, float]) -> list[T]:
    """Start long calls early with a short lookahead so one worker cannot claim both."""
    if not durations:
        return items
    slow = sorted((item for item in items if item in durations), key=durations.__getitem__, reverse=True)
    remaining = iter(item for item in items if item not in durations)
    result: list[T] = []
    for item in slow:
        result.append(item)
        result.extend(islice(remaining, 1))
    result.extend(remaining)
    return result


def _limits(guest_budget: int | None = None) -> dict[str, int]:
    try:
        slots = guest_slots(guest_budget)
    except ValueError as exc:
        raise pytest.UsageError(str(exc)) from exc
    single = ("sandbox_exclusive", "telegram", "egress", "geo_import", "catalog_writer", "inference_cpu", "personal_mail")
    # The live Geo suite shares one browser GPU process. A burst of six
    # MapLibre pages can exhaust all six call deadlines at once.
    # Browser service and direct runtime adapters drive the same CDP server.
    # Local Playwright contexts for UI use a separate browser.
    return {
        "sandbox": slots, **dict.fromkeys(single, 1), "geo_read": 3,
        "sandbox_pair": slots // 2, "browser_cdp": 2,
    }


def _codes(limits: dict[str, int]) -> dict[str, int]:
    return {name: index for index, name in enumerate(limits, 1)}


@pytest.hookimpl(tryfirst=True)
def pytest_collection_finish(session: pytest.Session) -> None:
    """Publish fixture-derived limits before xdist sends the final, unchanged node IDs."""
    # Collection runs in every worker. Record even indirect imports before any fixture runs.
    session.config.stash[COLLECTED_ML_IMPORTS] = frozenset(
        name for name in ("torch", "torchaudio", "transformers", "sentence_transformers") if name in sys.modules
    )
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
    _, history = call_times()
    if count > 1:
        session.items[:] = interleave(
            # One queue per resource. Per-file queues put every Flows module
            # at rank zero and starve other services during the cold start.
            ((resource, item) for item, resource in resources.items()),
            durations={item: history[item.nodeid] for item in resources if item.nodeid in history},
            workers=count,
            sandbox_slots=limits["sandbox"],
        )
        # A long decoder call occupies the same CPU slot as RAG requests.
        # Avoid starving other tests and keeping the extra retrieval weights
        # resident through the entire suite.
        session.items.sort(key=lambda item: resources[item] == "inference_cpu")
    # Capacity is independent of setup. A single test can depend on several publications.
    codes = _codes(limits)
    groups: dict[str, set[int]] = defaultdict(set)
    builds: dict[tuple[str, str], set[int]] = defaultdict(set)
    for index, item in enumerate(session.items):
        if isinstance(item, pytest.Function):
            params = item.callspec.params if hasattr(item, "callspec") else {}
            language = params.get("language")
            marker = item.get_closest_marker("sandbox_vm")
            if marker and (family := marker.kwargs.get("build")):
                if not isinstance(family, str) or not isinstance(language, str):
                    raise pytest.UsageError(f"Invalid Sandbox build for {item.nodeid}")
                builds[family, language].add(index)
            for name in item.fixturenames:
                if name == "native_window_slot" and not needs_native_window(item):
                    continue
                if step := SharedFixture.__members__.get(name):
                    if receipt := step.scheduled_receipt(params):
                        groups[receipt].add(index)
                elif artifact := _PREBUILT.get(name):
                    groups[artifact].add(index)
    # Full sync takes the same PostgreSQL locks as individual writers. Only
    # the first consumer publishes. After its receipt, all readers are free.
    if readers := groups.get(SharedFixture.synced_live_catalog.value):
        readers.update(i for i, item in enumerate(session.items) if resources[item] == "catalog_writer")
    plan = _DispatchPlan(
        # Keep the next model case in the current worker's lookahead even
        # when history makes the scheduler prefer short calls.
        slow=frozenset(
            i for i, item in enumerate(session.items)
            if item.nodeid in history and resources[item] != "inference_cpu"
        ),
        capacities=[codes.get(resources[item], 0) for item in session.items],
        # LiveKit employee turns reach the same Flows queue through Sync.
        # An exclusive load test must leave those producers out of its cohort.
        taskiq=frozenset(
            i for i, item in enumerate(session.items)
            if item.get_closest_marker("real_taskiq")
            or (isinstance(item, pytest.Function) and "taskiq_worker" in item.fixturenames)
            or (isinstance(item, pytest.Function) and "local_livekit" in item.fixturenames)
        ),
        # The window mutex applies independently of VM, Geo or other quotas.
        windows=frozenset(i for i, item in enumerate(session.items) if needs_native_window(item)),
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


def running_model_tail(
    pending: Sequence[int], peers: Iterable[Sequence[int]], resources: bytes, inference: int,
) -> bool:
    """A running owner with lookahead can drain the entire remaining model queue."""
    return (
        bool(pending)
        and all(resources[i] == inference for i in pending)
        and any(len(queue) >= 2 and resources[queue[0]] == inference for queue in peers)
    )


def dispatch(
    pending: list[int],
    assigned: Sequence[int],
    others: Sequence[Sequence[int]],
    resources: bytes,
    limits: tuple[int, ...],
    *,
    guests: GuestPool | None = None,
    publication: tuple[int, int] | None = None,
    defer_until_tail: int | None = None,
    blocked: frozenset[int] = _EMPTY_INDICES,
    prioritize_exclusive: bool = True,
    ui: frozenset[int] = _EMPTY_INDICES,
    ui_slots: int = 0,
    cold: Sequence[frozenset[int]] = (),
    preparing: Sequence[frozenset[int]] = (),
    slow: frozenset[int] = _EMPTY_INDICES,
) -> list[int]:
    """The two xdist lookahead positions of a worker share one resource reservation."""
    # Interleaving long/short tests alone puts one long call at the head of
    # every two-item xdist queue. Keep one worker making progress on short
    # calls while all peers have a long call reserved. This is a preference:
    # dispatch still fills every slot when only slow or constrained work remains.
    prefer_short = bool(slow and others) and all(not slow.isdisjoint(queue) for queue in others)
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

    if ui and ui_slots > 0 and sum(not ui.isdisjoint(queue) for queue in others) >= ui_slots:
        publishing.append(ui)

    def eligible(index: int) -> bool:
        nonlocal writers_pending
        if index in blocked or (publishing and any(index in group for group in publishing)):
            return False
        resource = resources[index]
        if resource == defer_until_tail and resources[pending[0]] != resource:
            return False
        if resource == reader:
            if available[reader] <= 0 or available[writer] < limits[writer]:
                return False
            # Many readers can precede the first writer. Scan once per queue state.
            if writers_pending is None:
                writers_pending = any(resources[i] == writer for i in pending)
            return not writers_pending
        return not resource or available[resource] > 0

    def select(*, ordinary: bool = False) -> int | None:
        # A controller-owned build may finish while other tests run. Keep a
        # fallback for a suite consisting solely of consumers of that build.
        waiting = long_call = None
        for i, index in enumerate(pending):
            if (ordinary and resources[index]) or not eligible(index):
                continue
            if any(index in group for group in preparing):
                if not ordinary and waiting is None:
                    waiting = i
            elif prefer_short and index in slow:
                if not ordinary and long_call is None:
                    long_call = i
            else:
                return i
        return long_call if long_call is not None else waiting

    batch: list[int] = []
    if not assigned:
        # Start a whole-pool request before other workers claim individual slots.
        first = None
        if guests and prioritize_exclusive and available[guests.exclusive]:
            first = next(
                (i for i, index in enumerate(pending) if resources[index] == guests.exclusive and eligible(index)),
                None,
            )
        if first is None:
            first = select()
        if first is None:
            return []
        batch.append(pending.pop(first))
        if resources[batch[0]] == writer:
            writers_pending = None

    # Keep a busy slot hot. Do not reserve two different scarce resources when
    # one of their tests can already start on a free worker.
    active = resources[(assigned or batch)[0]]
    if active and active != reader and available[active] > 0:
        matches = (
            i for i, index in enumerate(pending)
            if resources[index] == active and eligible(index)
            and not (prefer_short and index in slow) and not any(index in group for group in preparing)
        )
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
        second = select(ordinary=True)
    if second is None:
        second = select()
    if second is not None:
        # Do not reserve a guest behind a slow ordinary call while another
        # worker can start it now. A pair may be waiting for this last slot.
        if not active and guests and guests.slots(resources[pending[second]], total) and any(
            not queue for queue in others
        ):
            return batch
        batch.append(pending.pop(second))
    return batch


@final
class CapacityScheduling(LoadScheduling):
    """Keep xdist's collection, crash recovery and accounting. Limit only dispatch."""

    def __init__(self, config: pytest.Config, log: Producer) -> None:
        super().__init__(config, log)
        self.directory = Path(os.environ[RESOURCE_DIR])
        self.plan: _DispatchPlan | None = None
        self.resources = b""
        self.windows: frozenset[int] = frozenset()
        self.loads: frozenset[int] = frozenset()
        self.load_peers: frozenset[int] = frozenset()
        self.ui: frozenset[int] = frozenset()
        self.ui_slots: int = int(os.environ.get(UI_WORKERS, self.numnodes))
        self.preparations: dict[str, frozenset[int]] = {}
        self.builds: list[frozenset[int]] = []
        self.ready: set[str] = set()
        self.waiting: set[str] = set()
        self.constrained = False
        self.pressure_marker: Path = self.directory / REDUCED_DISPATCH
        self.waiting_on_memory: Path | None = None
        self.models_pending = False
        limits = _limits(config.stash.get(GUEST_BUDGET, None))
        self.limits = (0, *limits.values())
        codes = _codes(limits)
        self.guests = GuestPool(codes["sandbox"], codes["sandbox_pair"], codes["sandbox_exclusive"])
        self.geo = (codes["geo_import"], codes["geo_read"])
        self.inference = codes["inference_cpu"]
        self.publication: tuple[int, int] | None = None

    @override
    def add_node_collection(
        self,
        node: WorkerController,
        collection: Sequence[str],
        group_names: Sequence[str | None] | None = None,
    ) -> None:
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
            self.windows = plan.windows
            # A load cohort saturates both the VM pool and Flows workers.
            # Ordinary broker consumers can still run alongside each other.
            self.models_pending = self.inference in resources
            self.loads = frozenset(i for i, code in enumerate(resources) if code == self.guests.exclusive)
            if self.loads:
                self.load_peers = plan.taskiq | frozenset(i for i, code in enumerate(resources) if code == self.inference)
            if 0 < self.ui_slots < self.numnodes:
                # A browser test may also reserve a VM, a window or a publication.
                self.ui = frozenset(i for i, nodeid in enumerate(collection) if nodeid.startswith("tests/ui/"))
            self.constrained = any(resources) or bool(self.preparations or self.windows or self.ui)
            if self.geo[1] in resources:
                self.publication = self.geo
        super().add_node_collection(node, collection, group_names)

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
        if self.loads and index in self.load_peers:
            return True
        return index in self.windows or index in self.ui or bool(self.resources[index]) or any(
            # A consumer of an already published artifact is ordinary work.
            # Shutting it down as a publisher strands later guests on one worker.
            name not in self.ready and index in group and not group.isdisjoint(self.pending)
            for name, group in self.preparations.items()
        )

    @override
    def _send_tests(self, node: WorkerController, num: int) -> None:
        # A worker waits for a second index or shutdown before starting its last item.
        # For short suites xdist distributes singletons round-robin. A limited queue
        # still needs a lookahead when the other workers cannot take those items.
        if not self.constrained:
            if not self.pressure_marker.exists():
                return super()._send_tests(node, num)
            # Even ordinary suites can come under pressure after collection.
            self.constrained = True
        if node.shutting_down or not self.pending:
            return
        assigned = self.node2pending[node]
        if len(assigned) >= 2:
            return
        others = [
            queue for owner, queue in self.node2pending.items()
            if owner is not node and (queue or not owner.shutting_down)
        ]
        # With one pending item xdist waits for lookahead. Pause there, never
        # inside a test or while holding a scarce resource for the next call.
        # Only count runnable peers, so even a permanent warning drains the suite.
        if self.pressure_marker.exists() and (not assigned or not self._releases_capacity(assigned[0])):
            serial = self.directory / SERIAL_DISPATCH
            limit = 1 if serial.exists() else reduced_workers(self.numnodes)
            if sum(len(queue) >= 2 for queue in others) >= limit:
                self.waiting_on_memory = serial if limit == 1 else self.pressure_marker
                return
        # A validation may run inside the test call. Keep other workers off
        # that program until the first invocation completes, including codegen.
        cold = self.builds.copy()
        if self.windows:
            cold.append(self.windows)
        blocked = _EMPTY_INDICES
        if self.loads:
            if any(not self.loads.isdisjoint(queue) for queue in others):
                blocked = self.load_peers
            elif any(not self.load_peers.isdisjoint(queue) for queue in others):
                blocked = self.loads
        preparing: list[frozenset[int]] = []
        for name, group in self.preparations.items():
            if name in self.ready:
                continue
            if name in _PREBUILT.values() and not self._published(name):
                preparing.append(group)
                cold.append(group)
            elif any(not group.isdisjoint(queue) for queue in others) and not self._published(name):
                cold.append(group)
        # Collection puts inference last. When every VM is busy the scan can
        # jump over thousands of queued tests and start warming speech models.
        # Under pressure defer only that first placement, never a running owner.
        defer = self.models_pending and (self.directory / DEFER_MODELS).exists()
        batch = dispatch(
            self.pending,
            assigned,
            others,
            self.resources,
            self.limits,
            defer_until_tail=self.inference if defer else None,
            blocked=blocked,
            prioritize_exclusive=bool(self.loads),
            guests=self.guests,
            publication=self.publication,
            ui=self.ui,
            ui_slots=self.ui_slots,
            cold=cold,
            preparing=preparing,
            slow=self.plan.slow if self.plan else _EMPTY_INDICES,
        )
        assigned.extend(batch)
        if batch:
            if self.models_pending and any(self.resources[index] == self.inference for index in batch):
                self.models_pending = False
            node.send_runtest_some(batch)
        if len(assigned) != 1:
            return
        # A peer reserves capacity in either queue position. Its next test may
        # publish the shared setup after an ordinary call. Shutdown is irreversible.
        if self.pending and not self._releases_capacity(assigned[0]) and any(
            self._releases_capacity(index) for queue in others for index in queue
        ):
            # xdist starts its final assigned item only on lookahead or shutdown.
            # Do not keep it waiting behind a long speech synthesis on another
            # worker when that worker already owns all remaining model calls.
            if running_model_tail(
                self.pending,
                (q for peer, q in self.node2pending.items() if peer is not node and not peer.shutting_down),
                self.resources, self.inference,
            ):
                node.shutdown()
                return
            # When only guests remain, surplus workers can run their last ordinary
            # check immediately. Keeping them alive cannot increase VM throughput.
            slots = self.limits[self.guests.single]
            # A final window owner needs shutdown to run its last item.
            # Only count peers that can still take a VM job after this owner releases.
            ready = sum(
                not peer.shutting_down and (
                    not queue
                    or bool(self.guests.slots(self.resources[queue[0]], slots))
                    or (len(queue) == 1 and not self._releases_capacity(queue[0]))
                )
                for peer, queue in self.node2pending.items()
            )
            if ready <= slots or any(not self.guests.slots(self.resources[index], slots) for index in self.pending):
                return
        if not self.pending or any(peer is not node and not peer.shutting_down for peer in self.node2pending):
            node.shutdown()

    @override
    def mark_test_complete(self, node: WorkerController, item_index: int, duration: float = 0) -> None:
        if not self.constrained or not self._releases_capacity(item_index):
            super().mark_test_complete(node, item_index, duration)
            if self.waiting_on_memory and not self.waiting_on_memory.exists():
                self.waiting_on_memory = None
                self._wake_idle(exclude=node)
            return
        self.node2pending[node].remove(item_index)
        # Once the last cohort completes, stop scanning the full queue for it
        # on each assignment. Keep reservations until completion, not dispatch.
        if item_index in self.loads:
            self.loads = self.loads.difference((item_index,))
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
