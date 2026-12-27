"""Contract for xdist's two positions per worker and shared resource limits."""

import json
from itertools import product
from pathlib import Path

import pytest

from tests.fixtures.shared_setup import SharedFixture
from tests.scheduling import COLLECTED_ML_IMPORTS, GuestPool, dispatch, running_model_tail
from tests.scripts.pytest_probe import run_pytest_probe


@pytest.mark.parametrize(
    ("mark", "reason"),
    [
        ("sandbox_vm(slots=0)", "Invalid sandbox_vm reservation"),
        ("sandbox_vm(slots=2, exclusive=True)", "Invalid sandbox_vm reservation"),
        ("usefixtures('queued_flows')", "queued_flows requires real_taskiq"),
    ],
)
def test_invalid_reservation_fails_before_dispatch(tmp_path: Path, mark: str, reason: str) -> None:
    probe = tmp_path / "test_invalid.py"
    _ = probe.write_text(f"""import pytest

@pytest.fixture
def queued_flows():
    raise AssertionError("unexpected setup")

@pytest.mark.{mark}
def test_invalid():
    raise AssertionError("unexpected dispatch")
""")
    output = run_pytest_probe(probe, "tests.scheduling", expected_exit=4)
    assert reason in output


def test_personal_mail_pair_does_not_block_independent_work() -> None:
    from tests.scheduling import _codes, _limits

    limits = _limits()
    mail = _codes(limits)["personal_mail"]
    resources = bytes([mail, mail, 0, 0])
    pending = [1, 2, 3]
    assert dispatch(pending, [], [[0]], resources, (0, *limits.values())) == [2, 3]
    assert pending == [1]
    assert dispatch(pending, [], [], resources, (0, *limits.values())) == [1]


def test_nested_virtualization_caps_dispatch_without_resizing_the_pool(tmp_path: Path) -> None:
    from scripts.testing.sandbox_kata import local_guest_budget
    from tests.scheduling import _limits

    profile = tmp_path / "lima.yaml"
    assert local_guest_budget(profile) is None
    physical = _limits()
    for cpus, expected in ((2, 2), (4, 2), (6, 3), (16, 8)):
        _ = profile.write_text(f"nestedVirtualization: true\ncpus: {cpus}\n")
        budget = local_guest_budget(profile)
        assert budget == expected
        limits = _limits(budget)
        assert limits["sandbox"] == min(physical["sandbox"], expected)
        assert limits["sandbox_pair"] == limits["sandbox"] // 2
        assert limits["sandbox_exclusive"] == 1
    _ = profile.write_text("nestedVirtualization: false\ncpus: 4\n")
    assert _limits(local_guest_budget(profile)) == physical


@pytest.mark.parametrize("workers", [5, 10])
def test_local_guests_leave_all_other_workers_free_for_independent_calls(workers: int) -> None:
    guests = GuestPool(1, 2, 3)
    resources = bytes([1] * 8 + [0] * (workers * 2))
    pending = list(range(len(resources)))
    queues: list[list[int]] = [[] for _ in range(workers)]
    for worker in range(workers):
        peers = queues[:worker] + queues[worker + 1:]
        queues[worker] = dispatch(pending, [], peers, resources, (0, 2, 1, 1), guests=guests)
    assert all(len(queue) == 2 for queue in queues)
    assert sum(any(resources[i] for i in queue) for queue in queues) == 2
    assert sorted(pending + [i for queue in queues for i in queue]) == list(range(len(resources)))


def test_flow_modules_share_one_position_in_the_initial_round(tmp_path: Path) -> None:
    import json

    suite = tmp_path / "suite"
    suite.mkdir()
    for index in range(8):
        _ = (suite / f"test_flow_{index}.py").write_text(
            "import pytest\n@pytest.fixture\ndef require_sandbox(): return True\n"
            "def test_agent(require_sandbox): assert require_sandbox\n"
        )
    _ = (suite / "test_other.py").write_text(
        "import pytest\n@pytest.mark.parametrize('case', range(8))\ndef test_api(case): assert case >= 0\n"
    )
    _ = run_pytest_probe(suite, "tests.scheduling", workers=2)
    ids = json.loads((tmp_path / "report/collected.json").read_text())
    assert len(ids) == 16
    assert sum("::test_api" in node for node in ids[:4]) == 2


def test_free_slot_goes_to_an_idle_worker() -> None:
    pending = [0, 1, 2, 3]
    resources = bytes([1, 1, 0, 0])
    first = dispatch(pending, [], [[]], resources, (0, 2))
    assert first == [0, 2]
    assert dispatch(pending, [], [first], resources, (0, 2)) == [1, 3]
    assert not pending


def test_blocked_work_stays_in_queue() -> None:
    pending = [1, 2, 3]
    resources = bytes([1, 1, 0, 0])
    assert dispatch(pending, [], [[0]], resources, (0, 1)) == [2, 3]
    assert pending == [1]
    assert dispatch(pending, [0], [], resources, (0, 1)) == [1]


def test_short_queues_keep_every_item_and_never_overbook() -> None:
    limits = (0, 2, 1)
    for size in range(1, 7):
        for layout in product(range(len(limits)), repeat=size):
            resources = bytes(layout)
            pending = list(range(size))
            queues: list[list[int]] = [[], [], []]
            completed: list[int] = []

            def send(queue: list[int]) -> None:
                others = [q for q in queues if q is not queue]
                queue.extend(dispatch(pending, queue, others, resources, limits))
                assert len(queue) <= 2
                for resource, limit in enumerate(limits):
                    if resource:
                        owners = sum(any(layout[i] == resource for i in q) for q in queues)
                        assert owners <= limit

            for queue in queues:
                send(queue)
            while any(queues):
                for queue in queues:
                    if queue:
                        completed.append(queue.pop(0))
                        if queue and pending:
                            send(queue)
            assert sorted(completed) == list(range(size))
            assert not pending


def test_parallel_scenario_needs_the_whole_guest_pool() -> None:
    resources = bytes([1, 2, 1, 0, 0])
    limits = (0, 3, 1, 1)
    pending = [1, 2, 3, 4]
    assert dispatch(pending, [], [[0]], resources, limits, guests=GuestPool(1, 3, 2)) == [2, 3]
    assert pending == [1, 4]
    pending = [0, 2, 3, 4]
    assert dispatch(pending, [], [[1]], resources, limits, guests=GuestPool(1, 3, 2)) == [3, 4]
    assert pending == [0, 2]
    # If each idle worker took one item, both would shut down before the
    # queued exclusive request could be sent. One worker must receive both.
    pending = [0, 1]
    assert dispatch(pending, [], [[]], resources, limits, guests=GuestPool(1, 3, 2)) == [1, 0]
    assert not pending


def test_nested_guests_leave_room_for_child_calls() -> None:
    pool = GuestPool(single=1, pair=2, exclusive=3)
    resources = bytes([1, 1, 2, 2, 3, 0, 0])
    limits = (0, 3, 1, 1)
    # One parent and its child leave a real slot for an unrelated browser.
    assert dispatch([3, 4, 1, 5], [], [[2, 0]], resources, limits, guests=pool) == [1, 5]
    assert dispatch([3, 4, 1, 5], [], [[2], [0]], resources, limits, guests=pool) == [5]
    assert dispatch([3, 4, 5, 6], [], [[0], [1]], resources, limits, guests=pool) == [5, 6]
    # Two parents cannot consume the last slot while waiting on their children.
    assert dispatch([2, 3], [], [[]], resources, limits, guests=pool) == [2, 3]
    assert dispatch([2, 3, 5], [], [[0]], resources, limits, guests=pool) == [2, 3]


def test_browser_lookahead_leaves_the_last_guest_for_an_idle_worker() -> None:
    pool = GuestPool(single=1, pair=2, exclusive=3)
    resources = bytes([0, 1, 1, 2])
    limits = (0, 2, 1, 1)
    pending = [2, 3]
    assert dispatch(pending, [0], [[1], []], resources, limits, guests=pool) == []
    assert dispatch(pending, [], [[0], [1]], resources, limits, guests=pool) == [2]
    assert pending == [3]


def test_live_directory_is_published_before_parallel_ui_readers() -> None:
    # Readers may arrive first. The final writer may hold the next reader, but
    # a second worker must never open a map while its rows can still be deleted.
    resources = bytes([2, 1, 2, 0, 1, 2])
    pending = list(range(len(resources)))

    def send(assigned: list[int], other: list[int]) -> list[int]:
        return dispatch(pending, assigned, [other], resources, (0, 1, 3), publication=(1, 2))

    writer = send([], [])
    assert writer == [1, 4]
    assert send([], writer) == [3]
    assert send([], writer) == []
    assert send([4], []) == [0]
    assert send([], [4, 0]) == []
    assert send([], [0]) == [2, 5]
    assert not pending


def test_busy_map_readers_leave_ordinary_work_dispatchable() -> None:
    pending = [1, 2, 3, 4, 5]
    queues = [[0], [1], [2]]
    resources = bytes([2, 2, 2, 2, 0, 0])
    # Two slots are free, but the first reader is still preparing the directory.
    cold = [frozenset({0, 1, 2, 3})]
    assert dispatch(pending, [], [[0]], resources, (0, 1, 3), publication=(1, 2), cold=cold) == [4, 5]
    assert dispatch(pending, [], [[0]], resources, (0, 1, 3), publication=(1, 2)) == [1, 2]
    assert pending == [3]
    assert dispatch(pending, [], queues, resources, (0, 1, 3), publication=(1, 2)) == []
    assert dispatch(pending, [], queues[1:], resources, (0, 1, 3), publication=(1, 2)) == [3]


def test_last_publisher_with_one_reader_keeps_a_worker_alive() -> None:
    pending = [0, 1]
    batch = dispatch(pending, [], [[]], bytes([2, 1]), (0, 1, 3), publication=(1, 2))
    assert batch == [1, 0]
    assert not pending


@pytest.mark.parametrize(
    ("producer", "consumer", "workers", "ordinary", "background"),
    [
        ("sandbox_vm(exclusive=True)", "sandbox_vm", 3, 0, ""),
        ("sandbox_vm(exclusive=True)", "usefixtures('sdk_actor')", 3, 0, ""),
        ("sandbox_vm(exclusive=True)", "usefixtures('sandbox_service')", 3, 0, ""),
        ("sandbox_vm(exclusive=True)", "sandbox_vm", 3, 3, ""),
        ("sandbox_vm(exclusive=True)", "sandbox_vm", 5, 7, ""),
        ("sandbox_vm(exclusive=True)", "sandbox_vm", 5, 7, "router"),
        ("sandbox_vm(exclusive=True)", "sandbox_vm", 5, 20, "desktop"),
        ("geo_import", "usefixtures('geo_directory_ready')", 3, 0, ""),
    ],
)
def test_idle_workers_rejoin_after_exclusive_setup(
    tmp_path: Path, producer: str, consumer: str, workers: int, ordinary: int, background: str,
) -> None:
    """Retain the last ordinary index even between consecutive whole-pool reservations."""
    probe = tmp_path / "test_release.py"
    shared = background == "router"
    windows = ""
    if background == "desktop":
        from scripts.testing.resources import startup

        with startup(tmp_path, "desktop-binary"):
            pass
        # Hold the window until peers are about to run out of ordinary jobs.
        windows = """
@pytest.fixture
def native_window_slot():
    return True

@pytest.mark.parametrize("case", range(4))
def test_window(native_window_slot, case):
    asyncio.run(wait_for_files("ordinary-*", 12))
    (root / f"window-{case}").touch()
"""

    work = f"""
@pytest.mark.parametrize("case", range({ordinary}))
def test_ordinary(case{", usd_rub_rate" if shared else ""}):
    (root / f"ordinary-{{case}}").touch()
    if {shared} and case == 0:
        # This worker stays busy until the other workers have drained the guests.
        asyncio.run(wait_for_files("worker-*", 3))
""" if ordinary else ""
    _ = probe.write_text(f"""import asyncio
from pathlib import Path
import pytest
from scripts.testing.resources import startup

root = Path(__file__).parent

@pytest.fixture
def geo_directory_ready():
    return (root / "ready").read_text()

@pytest.fixture
def sdk_actor():
    return object()

@pytest.fixture
def sandbox_service():
    assert (root / "ready").exists()

async def wait_for_files(pattern, count):
    async with asyncio.timeout(5):
        while len(list(root.glob(pattern))) < count:
            await asyncio.sleep(0.01)

@pytest.fixture
def usd_rub_rate():
    with startup(root, "usd-rub", join=True):
        return True

@pytest.mark.{producer}
@pytest.mark.parametrize("batch", range({2 if ordinary else 1}))
def test_exclusive(batch):
    assert not list(root.glob("worker-*"))
    if {ordinary} and batch == 0:
        if {bool(windows)}:
            asyncio.run(wait_for_files("window-*", 4))
        else:
            asyncio.run(wait_for_files("ordinary-*", {ordinary - 2 - int(shared)}))
        return
    with startup(root, "geo" if "{producer}" == "geo_import" else "sandbox"):
        (root / "ready").touch()

{windows}
{work}
@pytest.mark.{consumer}
@pytest.mark.parametrize("case", range(3))
def test_consumer(case, worker_id):
    assert (root / "ready").exists()
    (root / f"worker-{{case}}").write_text(worker_id)
""")
    _ = run_pytest_probe(probe, "tests.scheduling", workers=workers)
    assert len({(tmp_path / f"worker-{i}").read_text() for i in range(3)}) == 3


def test_embed_publication_leaves_other_kata_slots_available() -> None:
    resources = bytes([1, 1, 1, 1, 0])
    pending = [1, 2, 3, 4]
    # Worker 0 publishes for 0, 1 and 2. Worker 1 can run independent VM 3,
    # then ordinary work 4, without sitting in the shared setup fixture.
    assert dispatch(pending, [], [[0]], resources, (0, 2), cold=[frozenset({0, 1, 2})]) == [3, 4]
    assert dispatch(pending, [], [[0]], resources, (0, 2)) == [1, 2]
    assert not pending


def test_ordinary_lookahead_respects_only_pending_preparations() -> None:
    # Worker 0 initializes Networkle. Search has no publisher and is runnable.
    pending = [1, 2, 3]
    cold = [frozenset({0, 1}), frozenset({2})]
    assert dispatch(pending, [], [[0], []], bytes(4), (0,), cold=cold) == [2, 3]
    assert pending == [1]


@pytest.mark.parametrize("succeeds", [True, False])
def test_collection_overlaps_service_probes_but_dispatch_waits(tmp_path: Path, succeeds: bool) -> None:
    import time
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import nullcontext

    from scripts.testing.resources import startup, startup_status

    path = tmp_path / "test_readiness.py"
    _ = path.write_text(
        "from pathlib import Path\n"
        "from scripts.testing.resources import startup_status\n"
        "def test_after_manifest():\n"
        "    root = Path(__file__).parent\n"
        "    (root / 'ran').touch()\n"
        "    assert startup_status(root, 'readiness').status == 'ready'\n"
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        probe = None
        failure = nullcontext() if succeeds else pytest.raises(ConnectionError, match="service failed")
        with failure, startup(tmp_path, "readiness"):
            probe = pool.submit(
                run_pytest_probe, path, "tests.scheduling", workers=2, expected_exit=0 if succeeds else 4,
            )
            deadline = time.monotonic() + 30
            while not (dispatching := startup_status(tmp_path, "pytest-dispatch")):
                if probe.done():
                    pytest.fail(probe.result())
                assert time.monotonic() < deadline, "xdist never completed collection"
                time.sleep(0.02)
            assert dispatching.status == "starting"
            assert not (tmp_path / "ran").exists()
            if not succeeds:
                raise ConnectionError("service failed")
        assert probe is not None
        output = probe.result()
    assert (tmp_path / "ran").exists() is succeeds
    if not succeeds:
        assert "Stack unavailable before dispatch" in output


@pytest.mark.parametrize("publication", [SharedFixture.geo_directory_ready, SharedFixture.synced_live_catalog])
def test_waiting_readers_start_before_the_publisher_finishes(tmp_path: Path, publication: SharedFixture) -> None:
    """A ready publication lets all three readers proceed during the first test's call."""
    probe = tmp_path / "test_readers.py"
    _ = probe.write_text(f"""import socket
from pathlib import Path

import pytest
from scripts.testing.resources import startup, startup_status

root = Path(__file__).parent

@pytest.fixture(scope="session")
def {publication.name}():
    with socket.socket() as listener:
        with startup(root, "{publication.value}", join=True) as owner:
            if owner:
                listener.bind(("127.0.0.1", 0))
                listener.listen()
                listener.settimeout(5)
                (root / "port").write_text(str(listener.getsockname()[1]))
        assert startup_status(root, "{publication.value}").status == "ready"
        yield listener if owner else None

@pytest.mark.parametrize("case", range(3))
def test_reader(case, {publication.name}, worker_id):
    (root / f"worker-{{case}}").write_text(worker_id)
    if {publication.name} is not None:
        for _ in range(2):
            peer, _ = {publication.name}.accept()
            peer.close()
    else:
        port = int((root / "port").read_text())
        with socket.create_connection(("127.0.0.1", port), timeout=5):
            pass
""")
    _ = run_pytest_probe(probe, "tests.scheduling", workers=3, managed_plugins=True)
    assert len({(tmp_path / f"worker-{i}").read_text() for i in range(3)}) == 3


def test_last_worker_keeps_blocked_lookahead(tmp_path: Path) -> None:
    """One worker drains two exclusive jobs while its peer publishes the third job's prerequisite."""
    probe = tmp_path / "test_tail.py"
    _ = probe.write_text("""import asyncio
from pathlib import Path

import pytest
from scripts.testing.resources import startup

root = Path(__file__).parent
exclusive = pytest.mark.sandbox_vm(exclusive=True)

@exclusive
@pytest.mark.parametrize("index", range(2))
def test_exclusive(index):
    if index == 0:
        (root / "started").touch()

@pytest.fixture
def storefront_loopback():
    async def prepare():
        with startup(root, "storefront-loopback", join=True) as owner:
            if owner:
                async with asyncio.timeout(5):
                    while not (root / "started").exists():
                        await asyncio.sleep(0.01)
    asyncio.run(prepare())

@exclusive
def test_last(storefront_loopback):
    pass

def test_publisher(storefront_loopback):
    pass
""")
    _ = run_pytest_probe(probe, "tests.scheduling", workers=2)


def test_first_build_reserves_only_its_own_language() -> None:
    go = frozenset({0, 1})
    csharp = frozenset({2, 3})
    pending = [1, 2, 3, 4]
    resources = bytes([1, 1, 1, 1, 0])
    assert dispatch(pending, [], [[0]], resources, (0, 3), cold=[go, csharp]) == [2, 4]
    assert pending == [1, 3]
    assert dispatch(pending, [], [[0], [2, 4]], resources, (0, 3), cold=[go, csharp]) == []
    assert dispatch(pending, [], [[2, 4]], resources, (0, 3), cold=[csharp]) == [1]
    assert pending == [3]


def test_controller_build_releases_workers_for_ready_tests() -> None:
    pending = [0, 1, 2, 3]
    resources = bytes([0, 0, 0, 0])
    building = [frozenset({0, 2})]
    assert dispatch(pending, [], [[]], resources, (0,), preparing=building) == [1, 3]
    assert dispatch(pending, [], [], resources, (0,), preparing=building) == [0, 2]
    assert not pending


def test_ui_quota_counts_workers_and_keeps_guest_limits() -> None:
    ui = frozenset({0, 1, 2, 3, 4})
    resources = bytes([0, 0, 0, 1, 0, 0, 0, 0, 1])
    pending = [3, 4, 5, 6]
    # One UI pair uses one slot. A UI lookahead on another worker uses the second.
    assert dispatch(pending, [], [[0, 1], [7, 2]], resources, (0, 1), ui=ui, ui_slots=2) == [5, 6]
    assert pending == [3, 4]
    # Released UI capacity admits the browser case, but its peer still owns the VM.
    assert dispatch(pending.copy(), [], [[0, 1], [8]], resources, (0, 1), ui=ui, ui_slots=2) == [4]
    assert dispatch(pending, [], [[0, 1]], resources, (0, 1), ui=ui, ui_slots=2) == [3, 4]


def test_native_guest_holds_window_and_sandbox_together() -> None:
    guests = GuestPool(1, 2, 3)
    resources = bytes([1, 0, 3, 1, 0])
    pending = [1, 2, 3, 4]
    windows = [frozenset({0, 1})]
    assert dispatch(pending, [], [[0]], resources, (0, 3, 1, 1), guests=guests, cold=windows) == [3, 4]
    assert pending == [1, 2]
    assert dispatch(pending, [], [], resources, (0, 3, 1, 1), guests=guests, cold=windows) == [2, 1]


def test_long_calls_leave_room_for_short_work_without_idling() -> None:
    resources = bytes(10)
    slow = frozenset({0, 2, 4, 6, 8})
    pending = [6, 7, 8, 9]
    peers = [[0, 1], [3, 2], [4, 5]]
    assert dispatch(pending, [], peers, resources, (0,), slow=slow) == [7, 9]
    assert dispatch(pending, [], peers, resources, (0,), slow=slow) == [6, 8]
    assert not pending
    assert dispatch([6, 7, 8, 9], [], [[0], [1]], resources, (0,), slow=slow) == [6, 7]
    assert dispatch([7, 6, 8], [], peers, resources, (0,), slow=slow, preparing=[frozenset({7})]) == [6, 8]


def test_slow_calls_do_not_share_the_same_lookahead() -> None:
    from tests.scheduling import spread_calls

    items = list("abcdef")
    durations = {"b": 10.0, "c": 60.0, "d": 20.0}
    assert spread_calls(items, {}) == items
    assert spread_calls(items, durations) == list("cadebf")
    assert spread_calls(list("bcd"), durations) == list("cdb")


def test_idle_worker_rejoins_when_publisher_is_second_in_peer_queue(tmp_path: Path) -> None:
    """One ordinary test before publication must not strand all consumers on the publisher."""
    probe = tmp_path / "test_lookahead.py"
    _ = probe.write_text("""from pathlib import Path

import pytest
from scripts.testing.resources import startup

root = Path(__file__).parent

def test_first():
    pass

@pytest.fixture(scope="session")
def networkle_companies_initialized():
    with startup(root, "networkle-companies", join=True):
        pass

@pytest.mark.parametrize("case", range(4))
def test_read(case, networkle_companies_initialized, worker_id):
    (root / f"reader-{case}").write_text(worker_id)

def test_spare():
    pass
""")
    _ = run_pytest_probe(probe, "tests.scheduling", workers=2)
    assert len({(tmp_path / f"reader-{i}").read_text() for i in range(4)}) == 2


def test_collection_leaves_ml_libraries_unloaded(pytestconfig: pytest.Config) -> None:
    assert not pytestconfig.stash[COLLECTED_ML_IMPORTS], "Import ML engines only inside inference_cpu tests or fixtures"


def test_real_model_consumers_share_one_worker(tmp_path: Path) -> None:
    probe = tmp_path / "test_models.py"
    _ = probe.write_text("""import os
from pathlib import Path
import pytest

@pytest.fixture(scope="session")
def retrieval_weights():
    with Path(__file__).with_suffix(".owner").open("x") as owner:
        owner.write(str(os.getpid()))
    return os.getpid()

@pytest.fixture
def live_speech_ready():
    return True

@pytest.fixture
def speech_models(live_speech_ready):
    return live_speech_ready

@pytest.mark.parametrize("index", range(6))
def test_text(index, retrieval_weights):
    assert retrieval_weights == os.getpid()

@pytest.mark.parametrize("index", range(6))
def test_voice(index, speech_models):
    assert speech_models
    assert Path(__file__).with_suffix(".owner").read_text() == str(os.getpid())

@pytest.mark.inference_cpu
@pytest.mark.parametrize("index", range(4))
def test_local_runtime(index):
    Path(__file__).with_suffix(f".runtime-{index}").write_text(str(os.getpid()))

@pytest.mark.parametrize("index", range(18))
def test_unrelated(index):
    assert index >= 0
""")
    _ = run_pytest_probe(probe, "tests.scheduling", workers=3)
    owner = probe.with_suffix(".owner").read_text()
    assert {probe.with_suffix(f".runtime-{i}").read_text() for i in range(4)} == {owner}


@pytest.mark.parametrize("recover", [True, False])
@pytest.mark.parametrize("serial", [False, True])
def test_pressure_limits_dispatch_and_drains_every_item(tmp_path: Path, recover: bool, serial: bool) -> None:
    from scripts.testing.resources import REDUCED_DISPATCH, SERIAL_DISPATCH

    marker = tmp_path / REDUCED_DISPATCH
    if not recover:
        marker.touch()
        if serial:
            (tmp_path / SERIAL_DISPATCH).touch()
    probe = tmp_path / "test_pressure.py"
    _ = probe.write_text(f"""from pathlib import Path
import pytest
import time

root = Path(__file__).parent
marker = root / {REDUCED_DISPATCH!r}
serial = root / {SERIAL_DISPATCH!r}

@pytest.mark.parametrize("case", range(104))
def test_item(case, worker_id):
    if case == 8 and {recover!r}:
        marker.touch()
        if {serial!r}:
            serial.touch()
    if 24 <= case < 48:
        assert marker.exists()
        (root / ("limited-" + worker_id)).touch()
    if case == 52 and {recover and serial!r}:
        serial.unlink()
    if 60 <= case < 76:
        (root / ("partial-" + worker_id)).touch()
    if case == 80 and {recover!r}:
        marker.unlink()
    time.sleep(0.01)
    if case > 88:
        (root / ("worker-" + worker_id)).touch()
""")
    _ = run_pytest_probe(probe, "tests.scheduling", workers=4)
    target = 1 if serial else 2
    assert len(list(tmp_path.glob("limited-*"))) == target
    assert len(list(tmp_path.glob("partial-*"))) == (2 if recover else target)
    assert len(list(tmp_path.glob("worker-*"))) == (4 if recover else target)


def test_warning_keeps_model_warmup_behind_saturated_guests() -> None:
    guests = GuestPool(1, 2, 3)
    resources = bytes([1] * 2402 + [0, 4, 4])
    peers = [[0], [1]]
    pending = list(range(2, len(resources)))
    limits = (0, 2, 1, 1, 1)
    assert dispatch(pending, [], peers, resources, limits, guests=guests, defer_until_tail=4) == [2402]
    assert not dispatch(pending, [], peers, resources, limits, guests=guests, defer_until_tail=4)
    assert dispatch(pending.copy(), [], peers, resources, limits, guests=guests) == [2403, 2404]
    # The last ordinary job and the first model can share the same worker's
    # lookahead. Otherwise a single remaining worker could wait forever.
    assert dispatch([2402, 2403], [], [], resources, limits, defer_until_tail=4) == [2402, 2403]


def test_pool_load_excludes_taskiq_and_model_setup(tmp_path: Path) -> None:
    probe = tmp_path / "test_pool_load.py"
    _ = probe.write_text("""from pathlib import Path
import pytest

root = Path(__file__).parent

@pytest.mark.sandbox_vm(exclusive=True)
@pytest.mark.parametrize("index", range(2))
def test_ladder(index):
    (root / f"ladder-{index}").touch()

@pytest.mark.real_taskiq
@pytest.mark.parametrize("index", range(6))
def test_flow_queue(index):
    assert len(list(root.glob("ladder-*"))) == 2

@pytest.fixture
def local_livekit():
    assert len(list(root.glob("ladder-*"))) == 2

def test_meeting(local_livekit):
    pass

@pytest.fixture(scope="session")
def live_speech_ready():
    assert len(list(root.glob("ladder-*"))) == 2
    return True

@pytest.mark.parametrize("index", range(4))
def test_voice(live_speech_ready, index):
    assert live_speech_ready
""")
    _ = run_pytest_probe(probe, "tests.scheduling", workers=4)


def test_worker_loss_preserves_failure_and_drains_unstarted_items(tmp_path: Path) -> None:
    probe = tmp_path / "test_crash.py"
    _ = probe.write_text("""import os
from pathlib import Path
import pytest

root = Path(__file__).parent

def test_crash():
    with (root / "attempts").open("a") as log:
        print("started", file=log)
    os._exit(17)

@pytest.mark.parametrize("case", range(12))
def test_remaining(case, worker_id):
    with (root / str(case)).open("x") as log:
        print(worker_id, file=log)
""")
    _ = run_pytest_probe(probe, "tests.scheduling", workers=1, expected_exit=1)
    report = json.loads((tmp_path / "report/results.json").read_text())
    assert report["complete"] is False
    assert report["lost_workers"] == ["gw0"]
    assert report["missing"] == []
    assert len(report["failed"]) == 1 and report["failed"][0].endswith("::test_crash")
    assert (tmp_path / "attempts").read_text().splitlines() == ["started"]
    assert all((tmp_path / str(case)).read_text().strip() == "gw1" for case in range(12))


def test_model_tail_requires_an_active_owner_and_no_other_pending_work() -> None:
    resources = bytes([0, 4, 4, 4, 4, 0])
    assert running_model_tail([3, 4], [[1, 2]], resources, 4)
    assert not running_model_tail([3, 4, 5], [[1, 2]], resources, 4)
    assert not running_model_tail([3, 4], [[1], [0, 2]], resources, 4)
    assert not running_model_tail([3, 4], [], resources, 4)
