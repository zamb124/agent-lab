"""Параллельные назначения на локальном узле с проверкой изоляции каждого запуска."""

import argparse

from scripts.testing.sandbox_kata import node_probe
from scripts.testing.stack import bootstrap_test_environment
from scripts.testing.stack_lock import acquire_stack


class _Args(argparse.Namespace):
    count: int = 0
    clients: list[int] = []
    hold: float = 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--count", type=int, required=True)
    _ = parser.add_argument("--clients", type=int, nargs="+", required=True)
    _ = parser.add_argument("--hold", type=float, default=0)
    args = parser.parse_args(namespace=_Args())
    if not 0 <= args.hold <= 30 or not all(
        1 <= clients <= min(args.count, 256) for clients in args.clients
    ):
        parser.error("invalid concurrency, count or hold")
    with acquire_stack():
        bootstrap_test_environment()
        node_probe({
            "mode": "load", "count": args.count,
            "clients": args.clients, "hold": args.hold,
        })


if __name__ == "__main__":
    main()
