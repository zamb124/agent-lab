"""Parallel readers must observe completed setup or a failure, never partial data."""

import asyncio
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from apps.shop.di import ShopDi
from core.di import require_di
from core.types import parse_json_array, parse_json_object
from tests.fixtures.service_processes import ServiceProcesses
from tests.fixtures.shared_setup import CatalogStep, SharedFixture, SharedSetup


async def test_one_owner_for_concurrent_consumers(tmp_path: Path) -> None:
    calls = 0

    async def seed() -> None:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0)
        (tmp_path / "result").touch()

    async def consume() -> None:
        await SharedSetup(tmp_path).once("platform", seed)
        assert (tmp_path / "result").exists()

    _ = await asyncio.gather(*(consume() for _ in range(4)))
    assert calls == 1


async def test_partial_setup_is_never_reused_or_retried(tmp_path: Path) -> None:
    async def fail() -> None:
        raise ValueError("Incomplete migration")

    with pytest.raises(ValueError, match="Incomplete migration"):
        await SharedSetup(tmp_path).once("platform", fail)
    with pytest.raises(RuntimeError, match="did not complete"):
        await SharedSetup(tmp_path).once("platform", fail)


async def test_concurrent_service_consumers_share_the_hosted_di(
    service_processes: ServiceProcesses,
    setup_database_before_tests: None,
) -> None:
    _ = setup_database_before_tests
    first, second, di = await asyncio.gather(
        service_processes.app("shop"),
        service_processes.hosted_app("shop"),
        service_processes.di(ShopDi),
    )
    assert first is second
    assert require_di(first, ShopDi) is di


async def test_waiter_names_the_owner_and_releases_on_timeout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from filelock import Timeout

    from core.types import parse_json_object
    from scripts.testing.resources import RESOURCE_DIR
    from tests.timing.contention import resource_lock

    monkeypatch.setenv(RESOURCE_DIR, str(tmp_path))
    monkeypatch.setenv("PLATFORM_TEST_TIMING_DIR", str(tmp_path))
    path = tmp_path / "window.lock"
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "test_owner (call)")
    async with resource_lock(path, timeout=1):
        monkeypatch.setenv("PYTEST_CURRENT_TEST", "test_reader (setup)")
        with pytest.raises(Timeout):
            async with resource_lock(path, timeout=0.4):
                pytest.fail("two concurrent owners")
    assert not list(tmp_path.glob("*.waiting"))
    assert not list(tmp_path.glob("*.owner"))
    (log,) = tmp_path.glob("*.waits.jsonl")
    entry = parse_json_object(log.read_text())
    assert entry["resource"] == "window" and entry["acquired"] is False
    assert "test_owner" in str(entry["held_by"])
    assert "test_reader" in str(entry["waiting"])


def test_stack_lock_reports_owner_without_replacing_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import os

    from scripts.testing import stack_lock

    monkeypatch.setattr(stack_lock, "_LOCK_PATH", str(tmp_path / "stack.lock"))
    with stack_lock.acquire_stack():
        with pytest.raises(RuntimeError, match=f"owner_pid={os.getpid()} "):
            _ = stack_lock.acquire_stack()
    with stack_lock.acquire_stack():
        pass


async def test_independent_resources_start_together_and_same_key_is_coalesced() -> None:
    from tests.fixtures.instances import Instances

    rendezvous = asyncio.Barrier(2)
    calls: list[str] = []

    async def start(key: str) -> object:
        calls.append(key)
        _ = await rendezvous.wait()
        return object()

    resources = Instances(start)
    async with asyncio.timeout(3):
        first, second, other = await asyncio.gather(
            resources.get("one"),
            resources.get("one"),
            resources.get("two"),
        )
    assert sorted(calls) == ["one", "two"]
    assert first is second and first is not other
    assert await resources.get("one") is first


async def test_instance_identity_excludes_request_local_data() -> None:
    from tests.fixtures.instances import Instances

    async def start(request: dict[str, str]) -> str:
        return request["run"]

    runs = Instances(start, identity=lambda request: request["actor"])
    assert await runs.get({"actor": "alice", "run": "one"}) == "one"
    assert await runs.get({"actor": "alice", "run": "two"}) == "one"
    assert await runs.get({"actor": "bob", "run": "three"}) == "three"


async def test_stack_queue_is_cancellable_and_never_takes_a_cancelled_turn(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts.testing import stack_lock

    monkeypatch.setattr(stack_lock, "_LOCK_PATH", str(tmp_path / "queue.lock"))
    order: list[str] = []

    async def queue(name: str) -> None:
        async with stack_lock.resource_lease(wait=True):
            with pytest.raises(stack_lock.StackBusy):
                _ = stack_lock.acquire_stack()
            order.append(name)

    async with asyncio.timeout(5), asyncio.TaskGroup() as jobs:
        with stack_lock.acquire_stack():
            cancelled = jobs.create_task(queue("cancelled"))
            _ = jobs.create_task(queue("next"))
            await asyncio.sleep(0)
            assert not order
            _ = cancelled.cancel()
            with pytest.raises(asyncio.CancelledError):
                await cancelled
            order.append("independent")
    assert order == ["independent", "next"]
    with stack_lock.acquire_stack():
        pass


@pytest.mark.parametrize("cancel", [False, True], ids=["complete", "cancel"])
async def test_coordinator_releases_only_its_own_lease(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cancel: bool,
) -> None:
    import os
    import sys

    from scripts.testing import stack_lock

    monkeypatch.setattr(stack_lock, "_LOCK_PATH", str(tmp_path / "stack.lock"))
    ready = asyncio.Future[asyncio.subprocess.Process]()

    async def run() -> None:
        async with stack_lock.resource_lease(wait=False) as owner:
            monkeypatch.setenv(stack_lock.STACK_LOCK_FD, str(os.dup(owner.fileno())))
            async with stack_lock.resource_lease(wait=False):
                pass
            with pytest.raises(stack_lock.StackBusy):
                _ = stack_lock.acquire_stack()
            child = await asyncio.create_subprocess_exec(
                sys.executable, "-I", "-S", "-c", "import sys; sys.stdin.read()",
                stdin=asyncio.subprocess.PIPE, pass_fds=(owner.fileno(),),
            )
            ready.set_result(child)
            if cancel:
                _ = await asyncio.Event().wait()

    try:
        async with asyncio.timeout(10), asyncio.TaskGroup() as jobs:
            task = jobs.create_task(run())
            child = await asyncio.shield(ready)
            if cancel:
                _ = task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
        assert child.returncode is None
        with stack_lock.acquire_stack():
            pass
    finally:
        if ready.done():
            _ = await ready.result().communicate()


async def test_web_queue_excludes_duplicate_matrix_without_consuming_stack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import os

    from scripts.testing import stack_lock

    monkeypatch.setattr(stack_lock, "_LOCK_PATH", str(tmp_path / "stack.lock"))
    monkeypatch.setattr(stack_lock, "_WEB_PATH", str(tmp_path / "web.lock"))
    monkeypatch.delenv(stack_lock.STACK_LOCK_FD, raising=False)
    waiting = asyncio.Event()
    owners: list[int] = []

    def observe(pid: int) -> None:
        owners.append(pid)
        waiting.set()

    async def next_browser() -> None:
        async with stack_lock.resource_lease(web=True, wait=True, observe=observe):
            assert owners == [os.getpid()]

    async with asyncio.timeout(5), asyncio.TaskGroup() as jobs:
        with stack_lock.acquire_stack() as stack:
            monkeypatch.setenv(stack_lock.STACK_LOCK_FD, str(stack.fileno()))
            async with stack_lock.resource_lease(web=True, wait=False):
                second = jobs.create_task(next_browser())
                _ = await waiting.wait()
                assert not second.done()
            await second
            assert os.environ[stack_lock.STACK_LOCK_FD] == str(stack.fileno())


async def test_queue_observes_a_new_owner_without_losing_its_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    import os

    from scripts.testing import stack_lock
    from scripts.testing.run import Run

    monkeypatch.setattr(stack_lock, "_LOCK_PATH", str(tmp_path / "queue.lock"))
    monkeypatch.setattr(stack_lock, "_WAIT_REPORT_SECONDS", 0.01)
    admitted = asyncio.Event()
    monkeypatch.delenv("WAIT_FOR_STACK", raising=False)
    run = Run("", reports=tmp_path)
    run.result("stack-wait", "RUNNING")

    async def queue() -> None:
        async with stack_lock.resource_lease(wait=run.wait_for_stack, observe=run.observe_stack_owner):
            admitted.set()

    async with asyncio.timeout(5), asyncio.TaskGroup() as jobs:
        with stack_lock.acquire_stack() as owner:
            _ = jobs.create_task(queue())
            await asyncio.sleep(0)
            _ = os.pwrite(owner.fileno(), f"{os.getpid() + 1:24d}".encode(), 0)
            while f"owner_pid={os.getpid() + 1} " not in capsys.readouterr().err:
                await asyncio.sleep(0.01)
            assert not admitted.is_set()
            report = parse_json_object((run.root / "summary.json").read_bytes())
            assert report["controller_pid"] == os.getpid()
            assert report["stack_wait_owner_pids"] == [os.getpid(), os.getpid() + 1]
            assert report["steps"] == {"stack-wait": "RUNNING"}
    assert admitted.is_set()


async def test_database_fanout_joins_distinct_databases_once() -> None:
    from core.db.parallel import across_databases

    rendezvous = asyncio.Barrier(2)
    calls: list[str] = []

    async def check(database: str) -> int:
        calls.append(database)
        _ = await rendezvous.wait()
        return len(database)

    async with asyncio.timeout(3):
        result = await across_databases(["shop", "flows", "shop"], check)
    assert result == {"shop": 4, "flows": 5}
    assert sorted(calls) == ["flows", "shop"]


async def test_partial_service_start_cannot_be_repeated_by_waiters() -> None:
    from tests.fixtures.instances import Instances

    started = asyncio.Event()
    release = asyncio.Event()
    attempts = 0

    async def fail(key: str) -> None:
        nonlocal attempts
        attempts += 1
        started.set()
        _ = await release.wait()
        raise RuntimeError(f"Failed {key}")

    services = Instances(fail)
    owner = asyncio.create_task(services.get("shop"))
    _ = await started.wait()
    waiting = asyncio.create_task(services.get("shop"))
    cancelled = asyncio.create_task(services.get("shop"))
    await asyncio.sleep(0)
    _ = cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    release.set()
    for consumer in (owner, waiting, services.get("shop")):
        with pytest.raises(RuntimeError, match="Failed shop"):
            await consumer
    assert attempts == 1


def test_startup_receipts_prohibit_duplicate_or_incomplete_launches(tmp_path: Path) -> None:
    import os

    from pydantic import TypeAdapter

    from scripts.testing.resources import Startup, report_startups, startup

    report = tmp_path / "resources.json"
    with startup(tmp_path, "chromium"):
        assert report_startups(tmp_path, report) == ["chromium"]
    with pytest.raises(FileExistsError), startup(tmp_path, "chromium"):
        pytest.fail("second launch")
    with pytest.raises(RuntimeError, match="failed"), startup(tmp_path, "desktop-prepare"):
        raise RuntimeError("failed")
    assert report_startups(tmp_path, report) == ["desktop-prepare"]
    records = TypeAdapter(dict[str, Startup]).validate_json(report.read_bytes(), strict=True)
    assert records["chromium"].pid == os.getpid()
    assert records["chromium"].status == "ready"
    assert records["desktop-prepare"].status == "failed"


async def test_cancelled_owner_releases_all_readers_without_restarting(tmp_path: Path) -> None:
    from scripts.testing.resources import startup_status

    started = asyncio.Event()
    attempts = 0

    async def prepare() -> None:
        nonlocal attempts
        attempts += 1
        started.set()
        await asyncio.Future[None]()

    setup = SharedSetup(tmp_path)
    owner = asyncio.create_task(setup.once("platform", prepare))
    _ = await started.wait()
    readers = [asyncio.create_task(setup.once("platform", prepare)) for _ in range(8)]
    await asyncio.sleep(0)
    _ = owner.cancel()
    with pytest.raises(asyncio.CancelledError):
        await owner
    async with asyncio.timeout(3):
        for reader in readers:
            with pytest.raises(RuntimeError, match="did not complete"):
                await reader
    receipt = startup_status(tmp_path, "platform")
    assert receipt is not None and receipt.status == "failed"
    assert attempts == 1


async def test_readers_observe_one_published_result_even_when_one_cancels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts.testing.resources import RESOURCE_DIR, startup
    from tests.timing.contention import active_waits, completed_waits

    monkeypatch.setenv(RESOURCE_DIR, str(tmp_path))
    monkeypatch.setenv("PLATFORM_TEST_TIMING_DIR", str(tmp_path))

    async def unexpected() -> None:
        pytest.fail("reader became a producer")

    with startup(tmp_path, "sdk-build", owner="sdk-producer"):
        readers = [
            asyncio.create_task(SharedSetup(tmp_path).once("sdk-build", unexpected))
            for _ in range(4)
        ]
        async with asyncio.timeout(3):
            while len(list(active_waits(tmp_path))) != len(readers):
                await asyncio.sleep(0.01)
        cancelled = readers.pop()
        _ = cancelled.cancel()
        with pytest.raises(asyncio.CancelledError):
            await cancelled
        assert all(not task.done() for task in readers)
    _ = await asyncio.gather(*readers)
    assert not list(active_waits(tmp_path))
    waits = completed_waits(tmp_path)
    assert {wait["held_by"] for wait in waits} == {"sdk-producer"}
    assert sorted(wait["acquired"] for wait in waits) == [False, True, True, True]


def test_readiness_reports_the_failed_dependency_before_a_waiting_consumer() -> None:
    from concurrent.futures import Future

    from scripts.testing.stack import first_readiness_failure

    waiting: Future[str | None] = Future()
    failure: Future[str | None] = Future()
    failure.set_result("worker failed to import")
    assert first_readiness_failure({waiting: "http/shop", failure: "taskiq/shop"}) == "worker failed to import"
    assert not waiting.done()
    waiting.set_result(None)
    assert first_readiness_failure({waiting: "http/shop"}) is None


def test_every_queue_has_one_worker_in_both_stacks() -> None:
    from apps.worker_manifest import WORKERS
    from scripts.dev.run import build_command
    from scripts.testing.stack import build_taskiq_worker_services

    workers = build_taskiq_worker_services(4)
    assert len({worker.name for worker in workers}) == len(workers) == len(WORKERS)
    assert {worker.stream_name for worker in workers} == WORKERS.keys()
    for worker in workers:
        assert worker.worker_module == WORKERS[worker.stream_name].target
        assert worker.worker_module in build_command(worker.name)


def test_independent_stack_steps_overlap_and_fail_once() -> None:
    from threading import Barrier

    from scripts.testing.stack import parallel_setup

    concurrent = Barrier(2, timeout=5)
    calls: list[str] = []

    def prepare() -> None:
        _ = concurrent.wait()
        calls.append("ready")

    def fail() -> None:
        _ = concurrent.wait()
        calls.append("failed")
        raise RuntimeError("seed failed")

    with pytest.raises(RuntimeError, match="seed failed"):
        parallel_setup(prepare, fail)
    assert sorted(calls) == ["failed", "ready"]


def test_missing_stack_stage_cannot_pass_as_ready(tmp_path: Path) -> None:
    from scripts.testing.resources import report_startups, startup
    from scripts.testing.stack import required_stack_stages

    required = required_stack_stages("")
    assert required_stack_stages(" frontend, sandbox ") == required
    partial = required_stack_stages("networkle")
    assert "router-build" in required & partial
    assert required - partial == {"sandbox-kit", "sandbox-build"}
    missing = {"seed-flows", "flows-tools", "flows-mcp-sync"}
    for stage in required - missing:
        with startup(tmp_path, stage):
            pass
    assert report_startups(tmp_path, tmp_path / "resources.json", required=required) == sorted(missing)


async def test_browser_profiles_close_concurrently_even_on_error() -> None:
    from contextlib import AsyncExitStack

    from scripts.testing.resources import close_profiles

    profiles = [AsyncExitStack(), AsyncExitStack()]
    barrier = asyncio.Barrier(len(profiles))
    closed: list[int] = []

    async def close(index: int) -> None:
        _ = await barrier.wait()
        closed.append(index)
        if index == 0:
            raise RuntimeError("browser failed")

    for index, profile in enumerate(profiles):
        _ = profile.push_async_callback(close, index)
    async with asyncio.timeout(3):
        with pytest.raises(RuntimeError, match="browser failed"):
            await close_profiles(profiles)
    assert sorted(closed) == [0, 1]


async def test_idle_client_cannot_hold_the_ui_owner_open() -> None:
    from scripts.testing.resources import run_resources

    with run_resources() as resources:
        _, writer = await asyncio.open_unix_connection(resources.directory / "ui.sock")
        try:
            resources.stop()
            async with asyncio.timeout(3):
                await resources.wait_closed()
        finally:
            writer.close()


def test_index_waits_for_other_engines_on_the_shared_cpu() -> None:
    from core.models.inference_model import InferenceModel
    from scripts.testing.service_seed import index_ready

    name = "test/embedding"
    index = InferenceModel(
        kind="embedding", api_model_id=name, hf_model_id=name, status="ready",
        generation="test", ready_until=InferenceModel.deadline(),
    )
    voice = InferenceModel(kind="tts", api_model_id="test/voice", hf_model_id="test/voice")
    assert not index_ready([], name)
    assert not index_ready([index.model_copy(update={"ready_until": None})], name)
    for status in ("pending", "downloading", "warming"):
        assert not index_ready([index, voice.model_copy(update={"status": status})], name)
    assert index_ready([index, voice.model_copy(update={"status": "ready"})], name)
    with pytest.raises(RuntimeError, match="embedding/failed"):
        _ = index_ready([index.model_copy(update={"status": "failed"})], name)


def test_networkle_seed_requires_inference_and_precedes_catalog() -> None:
    from concurrent.futures import Future

    from scripts.testing.stack import Probes, first_readiness_failure

    starts: list[str] = []

    def networkle() -> Future[str | None]:
        starts.append("networkle")
        result: Future[str | None] = Future()
        result.set_result(None)
        return result

    def catalog() -> Probes:
        starts.append("catalog")
        return {}

    for service in ("frontend", "router", "inference"):
        failure: Future[str | None] = Future()
        failure.set_result("not ready")
        assert first_readiness_failure(
            {failure: f"http/{service}"}, start_networkle=networkle, start_seeds=catalog,
        ) == "not ready"
        assert not starts
    ready: Future[str | None] = Future()
    ready.set_result(None)
    assert first_readiness_failure(
        {ready: "http/inference"}, start_networkle=networkle, start_seeds=catalog,
    ) is None
    assert starts == ["networkle", "catalog"]


def test_seed_overlaps_independent_probes_and_waits_for_peers() -> None:
    from concurrent.futures import Future

    from scripts.testing.stack import Probes, first_readiness_failure

    peer: Future[str | None] = Future()
    sandbox: Future[str | None] = Future()
    peer.set_result(None)
    probes = {peer: "http/flows", sandbox: "http/sandbox"}
    starts: list[str] = []

    def start() -> Probes:
        starts.append("catalog")
        assert not sandbox.done()
        sandbox.set_result("guest failed")
        catalog: Future[str | None] = Future()
        catalog.set_result(None)
        return {catalog: "seed-flows"}

    assert first_readiness_failure(probes, start_seeds=start) == "guest failed"
    failed: Future[str | None] = Future()
    failed.set_result("missing dependency")
    assert first_readiness_failure({failed: "http/search"}, start_seeds=start) == "missing dependency"
    assert starts == ["catalog"]


@pytest.mark.parametrize(("step", "first", "second"), [
    (SharedFixture.editor_templates, "python", "go"),
    (SharedFixture.discover_live_catalog, "openrouter", "bothub"),
])
async def test_catalog_published_once_per_key(tmp_path: Path, step: CatalogStep, first: str, second: str) -> None:
    from scripts.testing.resources import report_startups

    fetched: list[str] = []
    both = asyncio.Barrier(2)
    provider = step is SharedFixture.discover_live_catalog

    async def consume(key: str) -> str:
        async def fetch() -> str:
            fetched.append(key)
            async with asyncio.timeout(3):
                _ = await both.wait()
            return f'["{key}"]'

        setup = SharedSetup(tmp_path)
        return await setup.catalog(step, fetch, provider=key) if provider else await setup.catalog(step, fetch, language=key)

    keys = (first, first, second, second)
    results = await asyncio.gather(*(consume(key) for key in keys))
    assert results == [f'["{key}"]' for key in keys]
    assert sorted(fetched) == sorted((first, second))
    required = frozenset(f"{key}/{step.value}" for key in keys)
    assert not report_startups(tmp_path, tmp_path / "resources.json", required=required)
    for invalid in ("", "unsupported", f"../{first}"):
        with pytest.raises(ValueError, match="provider" if provider else "language"):
            _ = await consume(invalid)


def test_crawl_worker_knows_each_live_index(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.ai.router_routes import FlowPoolGrant
    from scripts.testing.stack import build_process_env, build_taskiq_worker_services
    from tests.fixtures.crawl_indexes import CrawlIndex

    monkeypatch.setenv("TEST_RUN_DIR", "reports/tests/001122334455")
    workers = build_taskiq_worker_services(2)
    (search,) = [worker for worker in workers if worker.stream_name == "search"]
    files = TypeAdapter(dict[str, str]).validate_json(search.env["CRAWL__TAXONOMY_FILES"])
    indexes = {case.slug for case in CrawlIndex}
    assert len(indexes) == len(CrawlIndex)
    assert set(files) == {"runet", *indexes}
    assert all(files[index] == files["runet"] for index in indexes)
    assert Path(files["runet"]).is_file()
    key = "ROUTER_CONTROL__FLOW_POOLS"
    monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("TEST_LIVE_CATALOG", "1")
    monkeypatch.delenv("TEST_LIVE_SCOPE", raising=False)
    assert key not in build_process_env({}, service="frontend")
    monkeypatch.setenv("TEST_LIVE_SCOPE", "test_e2e_live" + "a" * 32)
    assert key not in build_process_env({}, service="search_worker")
    grants = TypeAdapter(list[FlowPoolGrant]).validate_json(build_process_env({}, service="frontend")[key])
    assert len(grants) == len(indexes)
    assert all(g.company_id == "system" and g.proxy_scope and g.proxy_scope.kind == "crawl_enrichment" for g in grants)
    assert {g.proxy_scope.resource_id for g in grants if g.proxy_scope} == indexes
    monkeypatch.setenv("TEST_RUN_DIR", "reports/tests/112233445566")
    assert indexes.isdisjoint(case.slug for case in CrawlIndex)


@pytest.mark.parametrize("live", ["0", "1"])
def test_console_publication_only_changes_frontend(monkeypatch: pytest.MonkeyPatch, live: str) -> None:
    import os

    from scripts.testing.router_console import PROVIDER_ENDPOINT, console_routes
    from scripts.testing.stack import build_process_env

    monkeypatch.setenv("TEST_LIVE_CATALOG", live)
    monkeypatch.setenv("TEST_ROUTER_CONSOLE", "1")
    key = "ROUTER_CONTROL__ROUTES"
    monkeypatch.delenv(key, raising=False)
    frontend = build_process_env({}, service="frontend")
    expected = console_routes(os.getpid())
    assert parse_json_array(frontend[key]) == [route.model_dump(mode="json", exclude_none=True) for route in expected]
    for target in expected:
        assert frontend[f"PROXY__ROUTER__PROVIDERS__{target.provider.upper()}"] == target.egress
    assert frontend["LLM__OPENAI__BASE_URL"] == PROVIDER_ENDPOINT
    assert frontend["LLM__OPENAI__API_KEYS"] == "[]"
    for name in ("flows", "router"):
        child = build_process_env({}, service=name)
        assert key not in child and "TEST_ROUTER_CONSOLE" not in child
    monkeypatch.setenv("TEST_ROUTER_CONSOLE", "0")
    assert key not in build_process_env({}, service="frontend")


def test_proxy_scope_preserves_deployment_and_explicit_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.testing.stack import build_process_env

    key = "PROXY__ENABLED"
    monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("TEST_LIVE_CATALOG", "0")
    for service in ("browser", "search_worker"):
        assert key not in build_process_env({}, service=service)
    assert build_process_env({}, service="search")[key] == "false"
    assert build_process_env({}, service="frontend")[key] == "false"
    monkeypatch.setenv("TEST_LIVE_CATALOG", "1")
    assert key not in build_process_env({}, service="frontend")
    monkeypatch.setenv(key, "true")
    for service in ("browser", "search_worker", "frontend"):
        assert build_process_env({}, service=service)[key] == "true"
        assert build_process_env({key: "false"}, service=service)[key] == "false"
    assert build_process_env({}, service="flows")[key] == "false"


def test_live_catalog_configuration_is_scoped_to_frontend(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.testing.profiles import needs_live_catalog, selection
    from scripts.testing.stack import build_process_env
    from tests.fixtures.test_database_env import TEST_DATABASE_ENV

    assert needs_live_catalog(selection(""))
    assert not needs_live_catalog(selection("router"))
    assert needs_live_catalog(selection("crawl"))
    assert not needs_live_catalog(selection("ui"))
    flag = "TEST_LIVE_CATALOG"
    key = "LLM__OPENROUTER__API_KEY"
    monkeypatch.setenv(flag, "1")
    monkeypatch.setenv(key, TEST_DATABASE_ENV[key])
    assert key not in build_process_env({}, service="frontend")
    monkeypatch.setenv(key, "explicit")
    frontend = build_process_env({}, service="frontend")
    assert frontend[key] == "explicit"
    assert flag not in frontend
    assert build_process_env({key: "override"}, service="frontend")[key] == "override"
    assert build_process_env({}, service="flows")[key] == TEST_DATABASE_ENV[key]
    monkeypatch.setenv(flag, "0")
    assert build_process_env({}, service="frontend")[key] == TEST_DATABASE_ENV[key]


@pytest.mark.parametrize("failure", [None, "seed-networkle", "http/sandbox", "sandbox-guest"])
def test_sandbox_executes_once_after_membership_and_http(failure: str | None) -> None:
    from concurrent.futures import Future

    from scripts.testing.stack import first_readiness_failure

    starts: list[str] = []

    def start(stage: str) -> Future[str | None]:
        starts.append(stage)
        result: Future[str | None] = Future()
        result.set_result(stage if stage == failure else None)
        return result

    assert first_readiness_failure(
        {start("http/sandbox"): "http/sandbox", start("http/inference"): "http/inference"},
        start_networkle=lambda: start("seed-networkle"),
        start_guest=lambda: start("sandbox-guest"),
    ) == failure
    assert starts.count("sandbox-guest") == int(failure in (None, "sandbox-guest"))
    if "sandbox-guest" in starts:
        assert starts.index("seed-networkle") < starts.index("sandbox-guest")


async def test_mobile_registration_shares_only_the_compiled_bridge(tmp_path: Path) -> None:
    builds = 0

    async def build() -> str:
        nonlocal builds
        builds += 1
        await asyncio.sleep(0)
        return "registration.nativePushToken"

    android, ios = await asyncio.gather(*(SharedSetup(tmp_path).native_registration(build) for _ in range(2)))
    assert builds == 1
    assert android == ios == "registration.nativePushToken"


async def test_corpus_publication_is_scoped_to_the_source(tmp_path: Path) -> None:
    from core.files.reader.models import FileReadKind
    from tests.core.files.corpus.models import CorpusFile

    step = SharedFixture.corpus_reader
    published: list[str] = []

    async def consume(source: str) -> str:
        entry = CorpusFile("example.txt", FileReadKind.TEXT, directory=tmp_path / source)
        assert step.scheduled_receipt({"entry": entry}) == step.receipt(entry=entry)

        async def publish() -> str:
            published.append(source)
            await asyncio.sleep(0)
            return source

        return await SharedSetup(tmp_path).catalog(step, publish, entry=entry)

    keys = ["local", "mirror"] * 2
    assert await asyncio.gather(*(consume(key) for key in keys)) == keys
    assert sorted(published) == ["local", "mirror"]
    private = CorpusFile("video.mp4", FileReadKind.VIDEO)
    assert step.scheduled_receipt({"entry": private}) is None
    with pytest.raises(ValueError, match="shareable"):
        _ = step.receipt(entry=private)
