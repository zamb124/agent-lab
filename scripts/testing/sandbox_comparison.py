"""Compare two local release builds of the Sandbox probe on the same Kata node."""

import argparse
import hashlib
import json
import math
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from core.capabilities import CAPABILITY_LANGUAGES
from scripts.testing.load_metrics import timings
from scripts.testing.sandbox_kata import guest_slots, local_guest_budget, local_sandbox_env
from scripts.testing.sandbox_latency import latency_plan
from scripts.testing.stack import bootstrap_test_environment
from scripts.testing.stack_lock import acquire_stack


class Measurement(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(strict=True, allow_inf_nan=False, extra="forbid")
    name: str
    run: int
    hot: bool
    refill: float = Field(ge=0)
    reserve: float = Field(ge=0)
    frame: float = Field(ge=0)
    total: float = Field(gt=0)


def summarize(language: str, rows: list[Measurement], count: int) -> dict[str, dict[str, float]]:
    if len(rows) != count + 1 or count < 1:
        raise ValueError(f"{language}: incomplete latency series")
    for index, row in enumerate(rows):
        if row.name != language or row.run != index or not row.hot:
            raise ValueError(f"{language}: unexpected assignment at {index}")
        if not math.isclose(row.total, row.reserve + row.frame, abs_tol=0.001):
            raise ValueError(f"{language}: inconsistent duration at {index}")
    # Discard the first assignment for both builds, never discard slow samples.
    measured = rows[1:]

    def stats(values: list[float]) -> dict[str, float]:
        return {**timings(values), "max": max(values)}

    return {
        "total": stats([r.total for r in measured]),
        "reserve": stats([r.reserve for r in measured]),
        "frame": stats([r.frame for r in measured]),
        "refill": stats([r.refill for r in measured]),
    }


def _run(binary: Path, payload: bytes, env: dict[str, str], count: int) -> list[Measurement]:
    output = subprocess.run(
        [str(binary)], env=env, input=payload, stdout=subprocess.PIPE, timeout=180 + count * 15, check=True,
    ).stdout
    return [Measurement.model_validate_json(line) for line in output.splitlines()]


@dataclass
class Options(argparse.Namespace):
    control: Path = Path()
    candidate: Path = Path()
    count: int = 100
    language: list[str] | None = None
    wait_for_stack: bool = False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("control", type=Path)
    _ = parser.add_argument("candidate", type=Path)
    _ = parser.add_argument("--count", type=int)
    _ = parser.add_argument("--language", action="append", choices=CAPABILITY_LANGUAGES)
    _ = parser.add_argument("--wait-for-stack", action="store_true")
    args = parser.parse_args(namespace=Options())
    if args.count < 100:
        parser.error("comparison requires at least 100 measured runs per build")
    builds = {"control": args.control.resolve(strict=True), "candidate": args.candidate.resolve(strict=True)}
    digests = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in builds.items()}
    if len(set(digests.values())) != 2:
        parser.error("comparison requires two different builds")
    bootstrap_test_environment()
    owners = min(2, guest_slots(local_guest_budget()))
    print(json.dumps({"builds": digests, "parallel": owners, "count": args.count}), flush=True)
    failed = False
    # Release the shared node between languages. Each pair gets the same freshly signed request.
    with ThreadPoolExecutor(max_workers=owners) as pool:
        for language in dict.fromkeys(args.language or CAPABILITY_LANGUAGES):
            with acquire_stack(wait=args.wait_for_stack):
                env = {**os.environ, **local_sandbox_env(testing=True)}
                plan = latency_plan([language], count=args.count + 1, markers=False, hot=True, transport=False)
                payload = json.dumps(plan).encode()
                jobs = {k: pool.submit(_run, path, payload, env, args.count) for k, path in builds.items()}
                _ = wait(jobs.values())
                samples = {k: job.result() for k, job in jobs.items()}
            summary = {k: summarize(language, rows, args.count) for k, rows in samples.items()}
            for k, rows in samples.items():
                for row in rows:
                    print(json.dumps({"build": k, **row.model_dump()}))
            ratio = summary["candidate"]["total"]["p95"] / summary["control"]["total"]["p95"]
            print(json.dumps({"language": language, "summary": summary, "p95_ratio": ratio}), flush=True)
            failed |= ratio > 1.05
    if failed:
        raise SystemExit("p95 regression exceeds 5%")


if __name__ == "__main__":
    main()
