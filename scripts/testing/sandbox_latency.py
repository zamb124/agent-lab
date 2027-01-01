"""Измерение одноразовых программ напрямую на изолированном стенде Linux/KVM."""

from __future__ import annotations

import argparse
import json
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

from core.capabilities import CAPABILITY_LANGUAGES
from core.secrets.signing import derive_execution_token_keypair_from_secret
from scripts.testing.sandbox_kata import node_probe
from scripts.testing.sandbox_load import programs, request
from scripts.testing.stack import bootstrap_test_environment
from scripts.testing.stack_lock import acquire_stack


@dataclass
class _Args(argparse.Namespace):
    export: Path | None = None
    count: int = 0
    wait_for_stack: bool = False
    language: list[str] = field(default_factory=list)
    hot: bool = False
    markers: bool = False
    transport: bool = False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--export", type=Path, help="Write a short-lived signed plan for sandbox-rehearsal.sh")
    _ = parser.add_argument("--count", type=int, required=True)
    _ = parser.add_argument("--language", action="append", choices=CAPABILITY_LANGUAGES)
    mode = parser.add_mutually_exclusive_group()
    _ = mode.add_argument("--hot", action="store_true")
    _ = parser.add_argument("--markers", action="store_true")
    _ = mode.add_argument("--transport", action="store_true")
    _ = parser.add_argument("--wait-for-stack", action="store_true")
    args = parser.parse_args(namespace=_Args())
    if args.markers and args.transport:
        parser.error("--markers requires program execution")
    if args.count < 1:
        parser.error("--count must be positive")
    if args.export is not None:
        private, public = derive_execution_token_keypair_from_secret(secrets.token_hex(32))
        os.environ["SANDBOX_EXEC__EXECUTION_TOKEN_PRIVATE_KEY"] = private
        os.environ["SANDBOX_EXEC__EXECUTION_TOKEN_PUBLIC_KEY"] = public
        args.export.mkdir(mode=0o700)
        _ = (args.export / "public.key").write_text(public + "\n")
        _ = (args.export / "plan.json").write_text(json.dumps(_plan(args)))
        return
    with acquire_stack(wait=args.wait_for_stack):
        node_probe(_plan(args))


def _plan(args: _Args) -> dict[str, object]:
    bootstrap_test_environment()
    return latency_plan(args.language, count=args.count, markers=args.markers, transport=args.transport, hot=args.hot)


def latency_plan(
    languages: list[str], *, count: int, markers: bool, transport: bool, hot: bool,
) -> dict[str, object]:
    requests = [
        request(language, code).model_dump(mode="json")
        for language, code in programs(markers=markers)
        if not languages or language in languages
    ]
    return {
        "mode": "latency", "count": count, "requests": requests,
        "markers": markers, "transport": transport, "hot": hot,
    }


if __name__ == "__main__":
    main()
