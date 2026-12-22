"""Environment for subprocesses that do not inherit GNU Make's jobserver descriptors."""

import os


def child_environment() -> dict[str, str]:
    env = os.environ.copy()
    for key in ("MAKEFLAGS", "MFLAGS", "MAKEOVERRIDES", "CARGO_MAKEFLAGS"):
        _ = env.pop(key, None)
    return env
