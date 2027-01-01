"""A port override must reach the launcher, HTTP clients and browser tests together."""

import asyncio
import os
import subprocess
import sys
from pathlib import Path

import pytest

from core.types import parse_json_object, require_json_array, require_json_object


@pytest.mark.parametrize("change", ["create", "replace", "delete", "rewrite"])
async def test_stack_config_must_stay_consistent(tmp_path: Path, change: str) -> None:
    from scripts.testing.run import guard_config

    path = tmp_path / "conf.local.json"
    original = '{"field":"never-print-this"}'
    if change != "create":
        _ = path.write_text(original)

    async def run() -> None:
        if change == "delete":
            path.unlink()
        else:
            _ = path.write_text(original if change == "rewrite" else "{}")
        if change != "rewrite":
            await asyncio.Event().wait()

    async with asyncio.TaskGroup() as jobs:
        job = jobs.create_task(run())
        reason = await asyncio.wait_for(guard_config(job, [path]), timeout=5)
    if change == "rewrite":
        assert reason is None and not job.cancelled()
    else:
        assert job.cancelled()
        assert reason and path.name in reason and "never-print-this" not in reason


def test_stack_port_overrides() -> None:
    _ = subprocess.run(
        [
            sys.executable,
            "-c",
            """
from scripts.testing.stack import COMMON_TEST_ENV, build_granian_services
from tests.ui.apps import SERVICE_UI_REGISTRY
from tests.fixtures.test_database_env import TEST_DATABASE_ENV

ports = {service.name: service.port for service in build_granian_services(1)}
for name, expected in (("flows", 39001), ("rag", 39002), ("networkle", 39003), ("sandbox", 39029)):
    key = f"SERVER__{name.upper()}_SERVICE_URL"
    assert ports[name] == expected
    assert COMMON_TEST_ENV[key] == TEST_DATABASE_ENV[key]
    assert COMMON_TEST_ENV[key].endswith(f":{expected}")
    if name != "sandbox":
        assert SERVICE_UI_REGISTRY[name].port == expected
""",
        ],
        env=dict(
            os.environ, TEST_FLOWS_PORT="39001", TEST_RAG_PORT="39002",
            TEST_NETWORKLE_PORT="39003", TEST_SANDBOX_PORT="39029",
        ),
        check=True,
    )


@pytest.mark.parametrize("port", ["0", "65536", "39003"])
def test_invalid_service_ports_rejected(port: str) -> None:
    result = subprocess.run(
        [sys.executable, "-c", "import tests.fixtures.test_database_env"],
        env=dict(os.environ, TEST_RAG_PORT=port, TEST_NETWORKLE_PORT="39003", TEST_SANDBOX_PORT="39029"),
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    assert "ValueError: TEST_RAG_PORT" in result.stderr


def test_duplicate_ports_name_only_the_colliding_services() -> None:
    result = subprocess.run(
        [sys.executable, "-c", "import tests.fixtures.test_database_env"],
        env=dict(os.environ, TEST_FLOWS_PORT="19081", TEST_ROUTER_PROVIDER_PORT="19081"),
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    assert result.stderr.strip().endswith("ValueError: TEST_FLOWS_PORT and TEST_ROUTER_PROVIDER_PORT must differ (both 19081)")


def test_preflight_refuses_running_controller() -> None:
    # 'preflight' only checks readiness. Never invoke a destructive cleanup from a test.
    result = subprocess.run(
        [sys.executable, "-m", "scripts.testing.stack", "preflight"],
        env=dict(os.environ, WORKERS="1"),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "Тестовый стек занят" in result.stderr


def test_parallel_browser_servers_receive_distinct_ports() -> None:
    from scripts.testing.ports import local_ports

    ports = local_ports(2)
    assert len(set(ports)) == 2
    assert all(0 < port < 65536 for port in ports)
    with pytest.raises(ValueError):
        _ = local_ports(0)


def test_only_the_ready_stack_can_supply_clients() -> None:
    from scripts.testing.resources import Startup
    from scripts.testing.stack import StackManifest, StackProcess
    from tests.fixtures.services import LiveStack

    pid = os.getpid()
    http = StackProcess("flows", "granian", pid, 39100, None, "", "")
    worker = StackProcess("flows_worker", "taskiq", pid, None, "flows", "", "")
    manifest = StackManifest(controller_pid=pid, processes=[http, worker], external={})
    for status in ("starting", "failed"):
        with pytest.raises(RuntimeError, match="not ready"):
            _ = LiveStack(manifest, Startup(pid=pid, status=status))
    with pytest.raises(RuntimeError, match="replaced"):
        _ = LiveStack(manifest, Startup(pid=pid + 1, status="ready"))

    stack = LiveStack(manifest, Startup(pid=pid, status="ready"))
    assert stack.http("flows") == "http://127.0.0.1:39100"
    stack.worker("flows_worker")
    with pytest.raises(ValueError, match="not a TaskIQ"):
        stack.worker("flows")
    with pytest.raises(ValueError, match="not an HTTP"):
        _ = stack.http("flows_worker")
    with pytest.raises(RuntimeError, match="centrifugo"):
        _ = stack.http("centrifugo")
    with pytest.raises(RuntimeError, match="missing"):
        _ = stack.http("missing")
    manifest.processes.append(http)
    with pytest.raises(RuntimeError, match="one running"):
        _ = stack.http("flows")


@pytest.mark.parametrize("phase", ["functional", "k6-smoke"])
async def test_readiness_does_not_mask_process_exit(tmp_path: Path, phase: str) -> None:
    from scripts.testing.resources import Startup
    from scripts.testing.stack import StackManifest, StackProcess, TaskiqTrace, record_taskiq
    from tests.fixtures.services import LiveStack

    pid = os.getpid()
    with subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE) as child:
        worker = StackProcess("worker", "taskiq", child.pid, None, "queue", "", "")
        stack = LiveStack(
            StackManifest(controller_pid=pid, processes=[worker], external={}), Startup(pid=pid, status="ready"),
        )
        stack.worker("worker")
        metrics = TaskiqTrace(phase=phase)
        async def dependent() -> None:
            with record_taskiq(tmp_path / "trace.jsonl", [worker], metrics):
                _ = await asyncio.to_thread(child.communicate, timeout=5)
                _ = await asyncio.Event().wait()

        async with asyncio.timeout(10), asyncio.TaskGroup() as jobs:
            suite = jobs.create_task(dependent())
        assert suite.cancelled()
        assert metrics.exited == {child.pid: f"worker pid={child.pid} phase={phase}"}
        assert metrics.functional_loss is (phase == "functional")
        with pytest.raises(RuntimeError, match="one running"):
            stack.worker("worker")


async def test_taskiq_readiness_waits_for_each_worker(unique_id: str, tmp_path: Path) -> None:
    from scripts.testing.stack import (
        StackProcess,
        TaskiqTrace,
        record_taskiq,
        taskiq_redis,
        taskiq_stream_ready,
        wait_for_taskiq_idle,
    )

    stream = f"test:readiness:{unique_id}"
    with taskiq_redis() as client:
        assert not taskiq_stream_ready(client, stream)
        _ = client.xgroup_create(stream, "taskiq", mkstream=True)
        try:
            _ = client.xgroup_createconsumer(stream, "taskiq", "first")
            assert taskiq_stream_ready(client, stream)
            assert not taskiq_stream_ready(client, stream, workers=2)
            _ = client.xgroup_createconsumer(stream, "taskiq", "second")
            assert taskiq_stream_ready(client, stream, workers=2)
            entry = client.xadd(stream, {"data": "test"})
            with pytest.raises(TimeoutError, match="lag=1"):
                await wait_for_taskiq_idle(stream, timeout=0)
            _ = client.xreadgroup("taskiq", "first", {stream: ">"})
            with pytest.raises(TimeoutError, match="pending=1"):
                await wait_for_taskiq_idle(stream, timeout=0)
            # Cancelling a wait must neither acknowledge nor redeliver the pending task.
            with pytest.raises(TimeoutError, match="^$"):
                async with asyncio.timeout(0.1):
                    await wait_for_taskiq_idle(stream)
            trace = tmp_path / "taskiq.jsonl"
            metrics = TaskiqTrace()

            def check_snapshot(lag: int) -> None:
                worker = StackProcess("worker", "taskiq", os.getpid(), None, stream, "", "")
                with record_taskiq(trace, [worker], metrics):
                    pass
                assert not metrics.exited
                snapshot = trace.read_text()
                row = parse_json_object(snapshot.splitlines()[0])
                assert row[stream] == {"consumers": 2, "pending": 1, "lag": lag}
                item, = require_json_array(row[f"{stream}_pending"])
                pending = require_json_object(item)
                idle = pending["idle_ms"]
                assert isinstance(idle, int) and idle >= 0
                assert pending == {"consumer": "first", "id": entry, "idle_ms": idle, "deliveries": 1}
                assert metrics.peaks["functional"][stream]["max_sampled_idle_ms"] >= idle
                assert metrics.peaks["functional"][stream]["max_sampled_deliveries"] == 1
                assert "never-log-payloads" not in snapshot

            check_snapshot(0)
            assert metrics.peaks["functional"][stream]["max_pending"] == 1
            assert metrics.peaks["functional"][stream]["backlogged_samples"] == 0
            waiting = client.xadd(stream, {"data": "never-log-payloads"})
            check_snapshot(1)
            _ = client.xreadgroup("taskiq", "second", {stream: ">"})
            assert client.xack(stream, "taskiq", waiting) == 1
            _ = client.xack(stream, "taskiq", entry)
            await wait_for_taskiq_idle(stream, timeout=0)
        finally:
            _ = client.delete(stream)

def test_taskiq_splits_waiting_work_from_running_and_unknown_samples() -> None:
    from scripts.testing.stack import TaskiqGroup, TaskiqTrace

    metrics = TaskiqTrace()
    for phase, lag in (("functional", 0), ("k6-local", 4), ("k6-local", None), ("k6-local", 2)):
        metrics.observe(phase, "flows_worker", TaskiqGroup(consumers=2, pending=3, lag=lag))
    metrics.observe("k6-local", "flows_worker", None)
    assert metrics.peaks["functional"]["flows_worker"]["max_lag"] == 0
    assert metrics.peaks["k6-local"]["flows_worker"] == {
        "samples": 4, "unknown": 2, "max_lag": 4, "max_pending": 3, "backlogged_samples": 2,
    }


def test_small_listen_queue_only_limits_automatic_network_workers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts.testing.run import Run

    for key in ("WORKERS", "XDIST_WORKERS", "TEST_STACK_PROFILE"):
        monkeypatch.delenv(key, raising=False)
    job = Run("tests/scripts", reports=tmp_path)
    builds = job.build_workers
    job._apply_listen_backlog(1024)
    assert job.workers > 1
    job._apply_listen_backlog(128)
    assert (job.workers, job.stack_workers, job.env["WORKERS"]) == (1, 1, "1")
    assert job.build_workers == builds
    monkeypatch.setenv("WORKERS", "3")
    explicit = Run("tests/scripts", reports=tmp_path)
    explicit._apply_listen_backlog(128)
    assert explicit.workers == 3


def test_small_stack_keeps_nested_capacity_and_all_queues(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.testing.stack import build_taskiq_worker_services

    monkeypatch.delenv("TEST_STACK_PROFILE", raising=False)
    small = {s.stream_name: s.workers for s in build_taskiq_worker_services(1)}
    large = {s.stream_name: s.workers for s in build_taskiq_worker_services(10)}
    assert small.keys() == large.keys()
    for queue in ("search", "sync", "networkle_summary", "idle"):
        assert small[queue] == 1 and large[queue] == 2
    for queue in ("flows_worker", "networkle"):
        assert small[queue] >= 2


@pytest.mark.parametrize("failure", ["timeout", "disconnect", "burst"])
async def test_consumer_recovers_after_redis_read_failure(unique_id: str, failure: str) -> None:
    from redis.asyncio.retry import Retry
    from redis.backoff import NoBackoff

    from core.config import get_settings
    from core.tasks.broker import RecoveringStreamBroker
    from scripts.testing.stack import taskiq_redis

    stream = f"test:read-{failure}:{unique_id}"
    broker = RecoveringStreamBroker(
        get_settings().tasks.broker_url, queue_name=stream, xread_block=10_000,
        socket_timeout={"timeout": 0.5, "burst": 0.1, "disconnect": 10}[failure],
        retry=Retry(NoBackoff(), 0),
    )
    with taskiq_redis() as client:
        await broker.startup()
        messages = broker.listen()
        try:
            async with asyncio.timeout(12), asyncio.TaskGroup() as tasks:
                read = tasks.create_task(anext(messages))
                while not await asyncio.to_thread(client.xinfo_consumers, stream, "taskiq"):
                    await asyncio.sleep(0.02)
                if failure == "disconnect":
                    # Close only this consumer's socket while XREADGROUP is blocked.
                    await broker.connection_pool.disconnect()
                else:
                    # Four empty reads with a 100 ms timeout outlast the old three retries.
                    done, _ = await asyncio.wait({read}, timeout=4.5 if failure == "burst" else 0.75)
                    assert not done
                _ = await asyncio.to_thread(client.xadd, stream, {"data": "after recovery"})
                delivery = await read
                assert delivery.data == b"after recovery"
                ack = delivery.ack()
                assert ack is not None
                await ack
                pending = await asyncio.to_thread(client.xpending, stream, "taskiq")
                assert pending["pending"] == 0
        finally:
            await messages.aclose()
            await broker.shutdown()
            _ = await asyncio.to_thread(client.delete, stream)
