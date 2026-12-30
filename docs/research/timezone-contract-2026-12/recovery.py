"""Проверка восстановления в одноразовых контейнерах. Никаких адресов рабочего стенда."""

import asyncio
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from contextlib import ExitStack

from .rehearse import connect

CASE = (sys.executable, "-m", f"{__package__}.recovery_case")


def docker(*args: str, **env: str) -> str:
    return subprocess.check_output(
        ["docker", *args], text=True, timeout=300, env={**os.environ, **env}
    ).strip()


def port(cid: str, internal: int) -> int:
    host, number = docker("port", cid, f"{internal}/tcp").split(":")
    assert host == "127.0.0.1"
    return int(number)


def ready(number: int) -> None:
    for _ in range(120):
        try:
            with socket.create_connection(("127.0.0.1", number), timeout=1):
                return
        except OSError:
            time.sleep(0.25)
    raise TimeoutError(number)


def start(stack: ExitStack, image: str, internal: int, *args: str, **env: str) -> str:
    flags = [flag for key in env for flag in ("-e", key)]
    # Register cleanup before Docker starts. Even a timed-out client can leave a container.
    cid = "linnex-recovery-" + secrets.token_hex(12)
    _ = stack.callback(docker, "rm", "-f", "-v", cid)
    _ = docker(
        "create",
        "--name",
        cid,
        "--label",
        "linnex.test=calendar-recovery",
        "-p",
        f"127.0.0.1::{internal}",
        *flags,
        image,
        *args,
        **env,
    )
    _ = docker("start", cid)
    ready(port(cid, internal))
    return cid


async def interrupt(env: dict[str, str], cursor: int) -> None:
    """Потерять подтверждение реального транспорта до COMMIT следующего шага."""
    url = env["PROBE_PG"] + "realtime"
    guard = await connect(url)
    observer = await connect(url)
    try:
        async with guard.transaction():
            _ = await guard.execute("LOCK TABLE platform_event_log IN SHARE MODE")
            child = await asyncio.create_subprocess_exec(
                *CASE, "publish", env=env
            )
            try:
                async with asyncio.timeout(90):
                    while not await observer.fetchval(
                        """SELECT EXISTS (SELECT FROM pg_locks
                           WHERE relation='platform_event_log'::regclass AND NOT granted
                           AND mode='RowExclusiveLock' AND $1=ANY(pg_blocking_pids(pid)))""",
                        guard.get_server_pid(),
                    ):
                        assert child.returncode is None, child.returncode
                        await asyncio.sleep(0.02)
                    assert (
                        await observer.fetchval("SELECT publication_cursor FROM platform_event_log")
                        == cursor
                    )
            finally:
                if child.returncode is None:
                    child.kill()
                status = await child.wait()
            assert status == -9
            # PostgreSQL может закончить UPDATE после разрыва TCP. Прервать только
            # запрос убитого дочернего процесса в одноразовой БД до снятия барьера.
            _ = await observer.fetch(
                """
                SELECT pg_terminate_backend(pid, 5000) FROM pg_locks
                WHERE relation='platform_event_log'::regclass AND NOT granted
                AND mode='RowExclusiveLock' AND $1=ANY(pg_blocking_pids(pid))
            """,
                guard.get_server_pid(),
            )
            assert (
                await observer.fetchval(
                    "SELECT count(*) FROM pg_locks WHERE relation='platform_event_log'::regclass AND NOT granted"
                )
                == 0
            )
        assert (
            await observer.fetchval("SELECT publication_cursor FROM platform_event_log") == cursor
        )
        print("OK SIGKILL before PostgreSQL acknowledgement, cursor", cursor)
    finally:
        await observer.close()
        await guard.close()


def postgres(stack: ExitStack, secret: str) -> str:
    pg = start(stack, "agentlab-postgres:local", 5432, POSTGRES_PASSWORD=secret)
    for _ in range(120):
        if (
            subprocess.run(
                ["docker", "exec", pg, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"],
                capture_output=True,
            ).returncode
            == 0
        ):
            break
        time.sleep(0.25)
    else:
        raise TimeoutError("postgres")
    return pg


def launch() -> None:
    secret = secrets.token_hex(24)
    with ExitStack() as stack:
        pg = postgres(stack, secret)
        redis = start(stack, "redis:8.8.4-alpine", 6379)
        centrifugo = start(
            stack,
            "centrifugo/centrifugo:v6.10.2",
            8000,
            CENTRIFUGO_HTTP_API_KEY=secret,
            CENTRIFUGO_CHANNEL_NAMESPACES=json.dumps(
                [{"name": "user", "history_size": 100, "history_ttl": "5m"}]
            ),
        )
        fga = start(stack, "openfga/openfga:v1.22.1", 8080, "run")
        for name in ("shared", "sync", "realtime"):
            _ = docker("exec", pg, "createdb", "-U", "postgres", name)
        env = {
            **os.environ,
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
            "PROBE_PG": f"postgresql://postgres:{secret}@127.0.0.1:{port(pg, 5432)}/",
            "PROBE_REDIS": redis,
            "PROBE_CF": centrifugo,
            "PROBE_FGA": fga,
            "REALTIME__CENTRIFUGO_API_URL": f"http://127.0.0.1:{port(centrifugo, 8000)}/api",
            "REALTIME__CENTRIFUGO_API_KEY": secret,
            "SERVER__ENV": "test",
            "SERVER__PLATFORM_PUBLIC_BASE_URL": "https://calendar.example.test",
        }
        _ = subprocess.run(
            [*CASE, "exercise"], check=True, env=env
        )
        _ = docker("start", redis)
        ready(port(redis, 6379))
        asyncio.run(interrupt(env, 0))
        _ = subprocess.run(
            [*CASE, "outage"], check=True, env=env
        )
        _ = docker("start", centrifugo)
        ready(port(centrifugo, 8000))
        env["REALTIME__CENTRIFUGO_API_URL"] = f"http://127.0.0.1:{port(centrifugo, 8000)}/api"
        asyncio.run(interrupt(env, 1))
        _ = subprocess.run(
            [*CASE, "restart"], check=True, env=env
        )


if __name__ == "__main__" and len(sys.argv) == 1:
    if not __debug__:
        raise RuntimeError("Требуются включённые assert")
    launch()
    raise SystemExit(0)
