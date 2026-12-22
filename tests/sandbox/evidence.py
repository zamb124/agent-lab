"""Attach guest phases and observed tool outcomes to the owning pytest case."""

from collections.abc import Iterator
from contextlib import contextmanager
from time import perf_counter
from typing import Protocol

import pytest


class FunctionRequest(Protocol):
    @property
    def node(self) -> pytest.Item: ...


def observe(request: FunctionRequest, scope: str, tool: str, outcome: str) -> None:
    request.node.user_properties.append((f"sandbox.{scope}.{outcome}", tool))


@contextmanager
def guest_phase(request: FunctionRequest, phase: str) -> Iterator[None]:
    started = perf_counter()
    try:
        yield
    finally:
        request.node.user_properties.append((f"guest_seconds.{phase}", f"{perf_counter() - started:.6f}"))
