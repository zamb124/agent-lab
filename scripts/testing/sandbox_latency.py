"""Измерение одноразовых программ напрямую на изолированном стенде Linux/KVM."""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from apps.sandbox.services.pool import ProgramPool
from apps.sandbox.services.sdk import function_project
from core.capabilities import CAPABILITY_LANGUAGES, CapabilityManifest
from core.config.models import SandboxExecConfig
from core.context.scope import company_scope
from core.sandbox.build import ProgramBuild
from core.sandbox.program import ProgramStore
from scripts.testing.sandbox_kata import LOCAL_NODE_PYTHON, check_idle, local_kit, local_worker
from scripts.testing.sandbox_load import programs
from scripts.testing.sandbox_probe import Probe

_COMPANY = "bench-latency"


async def _hot(
    count: int, store: ProgramStore, jobs: dict[str, tuple[ProgramBuild, str]], *, markers: bool,
) -> None:
    worker = local_worker(store)
    with company_scope(_COMPANY):
        async with ProgramPool.open(SandboxExecConfig()) as pool:
            for language, (job, digest) in jobs.items():
                program = await asyncio.to_thread(job.publication, digest)
                for index in range(count):
                    probe = Probe(index, markers=markers)
                    async with asyncio.timeout(90):
                        start = time.monotonic()
                        pool.warm(program, store, worker)
                        await pool.wait_ready(program.program_id)
                        ready = time.monotonic()
                        async with pool.reserve(program, store, worker) as (attempt, hot):
                            if not hot:
                                raise RuntimeError("missing warm reservation")
                            raw = await attempt.assign(probe.payload, call=probe.mark if markers else None)
                        end = time.monotonic()
                    probe.report(language, raw, ready, refill=(ready - start) * 1000, total=(end - ready) * 1000)
    await asyncio.to_thread(check_idle, worker)


async def run(count: int, *, markers: bool, transport: bool, hot: bool, languages: list[str]) -> None:
    kit = local_kit()
    store = ProgramStore(kit / "test-programs", company_id=_COMPANY, max_bytes=1 << 30)
    worker = local_worker(store)
    manifest = CapabilityManifest(version="load", capabilities=[])
    jobs: dict[str, tuple[ProgramBuild, str]] = {}
    for language, code in programs(markers=markers):
        if languages and language not in languages:
            continue
        files = function_project(language, code, None, manifest)
        job = ProgramBuild.from_directory(kit / "sdk" / language, store, files, is_function=True)
        jobs[language] = job, await job.deploy(worker, timeout=240)
    check_idle(worker)
    if hot:
        await _hot(count, store, jobs, markers=markers)
        return
    digests = {language: digest for language, (_, digest) in jobs.items()}
    if transport:
        for index in range(count):
            for language, digest in digests.items():
                start = time.monotonic()
                if not await worker.installed(digest):
                    raise RuntimeError("missing published program")
                elapsed = (time.monotonic() - start) * 1000
                print(json.dumps({"name": language, "run": index, "installed": round(elapsed, 3)}), flush=True)
        return
    probe = Path(__file__).with_name("sandbox_probe.py")
    release = json.dumps({"scope": worker.scope, **digests})
    with probe.open("rb") as script:
        process = await asyncio.create_subprocess_exec(
            *LOCAL_NODE_PYTHON, "-I", "-", release, str(count), str(int(markers)), stdin=script,
        )
        try:
            if await process.wait() != 0:
                raise RuntimeError("node measurement failed")
        finally:
            if process.returncode is None:
                process.kill()
                _ = await process.wait()
    check_idle(worker)


@dataclass
class _Args(argparse.Namespace):
    count: int = 0
    language: list[str] = field(default_factory=list)
    hot: bool = False
    markers: bool = False
    transport: bool = False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--count", type=int, required=True)
    _ = parser.add_argument("--language", action="append", choices=CAPABILITY_LANGUAGES)
    mode = parser.add_mutually_exclusive_group()
    _ = mode.add_argument("--hot", action="store_true")
    _ = parser.add_argument("--markers", action="store_true")
    _ = mode.add_argument("--transport", action="store_true")
    args = parser.parse_args(namespace=_Args())
    if args.markers and args.transport:
        parser.error("--markers requires program execution")
    if args.count < 1:
        parser.error("--count must be positive")
    with (local_kit() / f"{_COMPANY}.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error("another latency measurement owns the benchmark namespace")
        asyncio.run(run(
            args.count, markers=args.markers, transport=args.transport, hot=args.hot, languages=args.language,
        ))


if __name__ == "__main__":
    main()
