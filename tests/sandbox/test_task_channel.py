"""Контракт потока попытки на реальных межпроцессных каналах."""

from __future__ import annotations

import sys

import pytest
from pydantic import ValidationError

from apps.sandbox.worker import invoke_node
from core.capabilities.models import CapabilityInvocation

_PEER = r"""
import sys
line = sys.stdin.buffer.readline()
attempt, payload = line.split(b":0:invoke ", 1)
assert len(attempt) == 32 and payload == b"{}\n"

def send(frame):
    sys.stdout.buffer.write(attempt + b":" + frame + b"\n")
    sys.stdout.buffer.flush()
"""


@pytest.mark.parametrize(
    "source",
    [
        'attempt = b"foreign"; send(b"1:call {}")',
        'send(b"2:call {}")',
        'send(b"1:reply {}")',
        'send(b"1:result ")',
        'send(b"1:result {}\\r")',
        'send(b"1:result " + b"x" * ((1 << 20) + 1))',
    ],
)
async def test_reject_invalid_frame_before_dispatch(source: str) -> None:
    async def call(_: bytes) -> bytes:
        pytest.fail("unexpected capability invocation")

    with pytest.raises(ValueError):
        _ = await invoke_node(
            (sys.executable, "-c", _PEER + source), build=False, payload=b"{}", timeout=3, call=call
        )


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        ("", "closed without a result"),
        ('send(b"1:result {}"); send(b"2:result {}")', "invalid node completion"),
        ('send(b"1:result {}"); sys.exit(1)', "invalid node completion"),
    ],
)
async def test_terminal_frame_and_exit_required(source: str, reason: str) -> None:
    with pytest.raises(RuntimeError, match=reason):
        _ = await invoke_node(
            (sys.executable, "-c", _PEER + source), build=False, payload=b"{}", timeout=3, call=None
        )


async def test_build_has_no_tool_channel() -> None:
    with pytest.raises(ValueError, match="unexpected task frame"):
        _ = await invoke_node(
            (sys.executable, "-c", _PEER + 'send(b"1:call {}")'), build=True, payload=b"", timeout=3, call=None
        )


async def test_cannot_repeat_capability_call() -> None:
    source = _PEER + r"""
send(b"1:call {}")
assert sys.stdin.buffer.readline() == attempt + b":1:reply {}\n"
send(b"1:call {}")
"""
    calls: list[bytes] = []

    async def call(body: bytes) -> bytes:
        calls.append(body)
        return b"{}"

    with pytest.raises(ValueError, match="unexpected task frame"):
        _ = await invoke_node((sys.executable, "-c", source), build=False, payload=b"{}", timeout=3, call=call)
    assert calls == [b"{}"]


def test_guest_cannot_supply_execution_context() -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        _ = CapabilityInvocation.model_validate_json(b'{"name":"state.get_nested","context":{}}')
