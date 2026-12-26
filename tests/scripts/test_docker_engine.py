"""Failure paths for the test stack. Never restart the developer's daemon."""

import asyncio
import os
import subprocess
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
import yaml
from fastapi import FastAPI, Response

from scripts.testing import docker_engine
from scripts.testing.run import Run
from tests.fixtures.emulators import EmulatorServer


async def test_desktop_priority_warns_only_on_transitions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    job = Run("", reports=tmp_path)
    samples = iter([31, 4, 4, None, 4, 31, 31])
    monkeypatch.setattr("scripts.testing.run.desktop_priority", samples.__next__)
    for _ in range(7):
        await job._report_docker_priority()
    output = capsys.readouterr().out
    assert output.count("низкий приоритет macOS (PRI 4)") == 1
    assert output.count("приоритет восстановлен (PRI 31)") == 1
    assert [event["priority"] for event in job.docker_priority_events] == [4, 31]


def test_desktop_priority_ignores_remote_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCKER_HOST", "tcp://localhost:2376")
    assert docker_engine.desktop_priority() is None


@pytest.fixture
def docker_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    cli = tmp_path / "docker"
    _ = cli.write_text("#!/bin/sh\nexec /bin/sleep 30\n")
    cli.chmod(0o755)
    return cli


async def test_hung_engine_stops_before_jobs(
    docker_cli: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    assert docker_cli.exists()
    job = Run("", reports=tmp_path)
    monkeypatch.setattr(docker_engine, "PROBE_SECONDS", 1)
    # The outer pytest worker owns its signal handlers.
    monkeypatch.setattr(asyncio.get_running_loop(), "add_signal_handler", lambda *_: None)
    async with asyncio.timeout(5):
        assert await job.execute() == 1
    assert set(job.status) == {"docker", "overall"}
    assert job.status["docker"].startswith("FAILED Docker Engine не ответил")


def test_waking_engine_reprobes_version(docker_cli: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(docker_engine, "PROBE_SECONDS", 1)
    _ = docker_cli.write_text(
        '#!/bin/sh\nif [ ! -f "$0.waking" ]; then : > "$0.waking"; exec /bin/sleep 30; fi\necho 29.2.0\n'
    )
    assert docker_engine.require_docker() == "29.2.0"
    assert docker_cli.with_suffix(".waking").is_file()
    assert docker_engine.engine_failure() == ""


async def test_stack_loss_probe_is_bounded_and_does_not_restart_docker(docker_cli: Path) -> None:
    _ = docker_cli.write_text('#!/bin/sh\necho "$1" >> "$0.calls"\nexec /bin/sleep 30\n')
    async with asyncio.timeout(5):
        assert await asyncio.to_thread(docker_engine.engine_failure) == "Docker Engine не ответил за 2 с"
    assert docker_cli.with_suffix(".calls").read_text().splitlines() == ["version"]
    _ = docker_cli.write_text("#!/bin/sh\nexit 1\n")
    assert docker_engine.engine_failure() == "Docker Engine недоступен"


def test_hung_compose_after_successful_probe(docker_cli: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    docker_cli.rename(docker_cli.with_name("docker-compose"))
    _ = docker_cli.write_text("#!/bin/sh\necho 29.2.0\n")
    docker_cli.chmod(0o755)
    monkeypatch.setattr(docker_engine, "COMPOSE_SECONDS", 1)
    assert docker_engine.require_docker() == "29.2.0"
    assert docker_engine.compose(["up", "--wait"]) == 124


def test_compose_failure_survives_traceback(tmp_path: Path) -> None:
    log = tmp_path / "stack.log"
    _ = log.write_text("x" * 40000 + "\ncontainer agentlab_alloy_test exited (1)\nCalledProcessError\n")
    assert docker_engine.stack_failure(log) == "container agentlab_alloy_test exited (1)"


def _cli(*args: str) -> str:
    return subprocess.run(args, check=True, text=True, capture_output=True, timeout=20).stdout.strip()


@pytest.fixture
def isolated_alloy() -> Iterator[str]:
    # No published ports or dependencies. The unique filter excludes all live logs.
    name = f"alloy-recovery-{uuid4().hex}"
    container = _cli(
        "docker-compose", "-f", "docker-compose-test.yaml", "--env-file",
        os.environ.get("DOCKER_COMPOSE_ENV_FILE", ".env.test-compose-images"),
        "run", "-d", "--no-deps", "--name", name, "-e", f"ALLOY_PROJECT_FILTER={name}", "alloy-test",
    )
    try:
        yield container
    finally:
        _ = _cli("docker", "rm", "-f", container)


async def _healthy(container: str) -> None:
    async with asyncio.timeout(20):
        while True:
            health = await asyncio.to_thread(
                _cli, "docker", "inspect", "-f", "{{.State.Status}} {{.State.Health.Status}}", container,
            )
            if health == "running healthy":
                return
            assert health == "running starting", health
            await asyncio.sleep(0.25)


@pytest.mark.timeout(60)
async def test_alloy_survives_corrupt_cursor(isolated_alloy: str) -> None:
    await _healthy(isolated_alloy)
    _ = await asyncio.to_thread(
        _cli, "docker", "exec", isolated_alloy, "bash", "-ec",
        "cd /data-alloy; touch probe; mkdir -p loki.source.docker.docker_logs; "
        "head -c 124847 /dev/zero > loki.source.docker.docker_logs/positions.yml",
    )
    _ = await asyncio.to_thread(_cli, "docker", "kill", isolated_alloy)
    _ = await asyncio.to_thread(_cli, "docker", "start", isolated_alloy)
    await _healthy(isolated_alloy)
    _ = await asyncio.to_thread(_cli, "docker", "exec", isolated_alloy, "test", "!", "-e", "/data-alloy/probe")


async def test_alloy_healthcheck_requires_ready(emulator_server: EmulatorServer) -> None:
    config = yaml.safe_load(Path("docker-compose-test.yaml").read_text())
    command, shell, flags, script = config["services"]["alloy-test"]["healthcheck"]["test"]
    assert (command, shell, flags) == ("CMD", "/bin/bash", "-ec")
    script = str(script).replace("$$", "$")
    app = FastAPI()
    code = 503

    @app.get("/-/ready")
    async def ready() -> Response:
        return Response(status_code=code)

    with emulator_server.serve(app, strip_prefix=True) as origin:
        host, prefix = origin.removeprefix("http://").split("/", 1)
        probe = script.replace("127.0.0.1/12345", host.replace(":", "/")).replace("GET /-", f"GET /{prefix}/-")
        for code in (503, 200):
            result = await asyncio.to_thread(subprocess.run, ["/bin/bash", "-ec", probe], check=False, timeout=3)
            assert (result.returncode == 0) == (code == 200)
