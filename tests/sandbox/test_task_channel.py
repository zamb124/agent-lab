"""Контракт потока попытки на реальных межпроцессных каналах."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from apps.sandbox.worker import reserve_node
from core.capabilities.models import CapabilityInvocation

_PEER = r"""
import sys
print('{"ready":"program"}', flush=True)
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
        'send(b"1:error {}")',
        'send(b"1:error " + bytes([34]) * 2)',
        'send(b"1:error " + bytes([34]) + b"x" * 4097 + bytes([34]))',
        'send(b"1:result ")',
        'send(b"1:result {}\\r")',
        'send(b"1:result " + b"x" * ((1 << 20) + 1))',
    ],
)
async def test_reject_invalid_frame_before_dispatch(source: str) -> None:
    async def call(_: bytes) -> bytes:
        pytest.fail("unexpected capability invocation")

    with pytest.raises(ValueError):
        async with reserve_node((sys.executable, "-c", _PEER + source), build=False, timeout=3) as attempt:
            _ = await attempt.assign(b"{}", call=call)


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        ("", "closed without a result"),
        ('send(b"1:result {}"); send(b"2:result {}")', "invalid task completion"),
        ('send(b"1:result {}"); sys.exit(1)', "invalid task completion"),
    ],
)
async def test_terminal_frame_and_exit_required(source: str, reason: str) -> None:
    with pytest.raises(RuntimeError, match=reason):
        async with reserve_node((sys.executable, "-c", _PEER + source), build=False, timeout=3) as attempt:
            _ = await attempt.assign(b"{}")


async def test_build_has_no_tool_channel() -> None:
    source = _PEER.replace('"program"', '"build"') + 'send(b"1:call {}")'
    with pytest.raises(ValueError, match="unexpected task frame"):
        async with reserve_node((sys.executable, "-c", source), build=True, timeout=3) as attempt:
            _ = await attempt.assign(b"")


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
        async with reserve_node((sys.executable, "-c", source), build=False, timeout=3) as attempt:
            _ = await attempt.assign(b"{}", call=call)
    assert calls == [b"{}"]


def test_guest_cannot_supply_execution_context() -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        _ = CapabilityInvocation.model_validate_json(b'{"name":"state.get_nested","context":{}}')


@pytest.mark.parametrize("stage", ["build", "unexpected"])
async def test_wrong_readiness_never_releases_input(stage: str) -> None:
    source = _PEER.replace('"program"', f'"{stage}"')
    with pytest.raises(RuntimeError, match="unexpected guest readiness"):
        async with reserve_node((sys.executable, "-c", source), build=False, timeout=3):
            pytest.fail("attempt accepted incorrect readiness")


async def test_program_error_reaches_the_caller() -> None:
    source = _PEER + """send(b'1:error "guest failed"')"""
    async with reserve_node((sys.executable, "-c", source), build=False, timeout=3) as ready:
        with pytest.raises(RuntimeError, match="^guest failed$"):
            _ = await ready.assign(b"{}")


async def test_ready_attempt_has_one_owner_and_expires_on_release() -> None:
    source = _PEER + 'send(b"1:result {}")'
    async with reserve_node((sys.executable, "-c", source), build=False, timeout=3) as ready:
        assert await ready.assign(b"{}") == b"{}"
        with pytest.raises(RuntimeError, match="already assigned"):
            _ = await ready.assign(b"{}")
    silent = """import sys
print('{"ready":"program"}', flush=True)
assert not sys.stdin.buffer.read()
"""
    async with reserve_node((sys.executable, "-c", silent), build=False, timeout=3) as unused:
        pass
    with pytest.raises(RuntimeError, match="closed"):
        _ = await unused.assign(b"{}")


async def test_result_precedes_transport_shutdown(tmp_path: Path) -> None:
    gate = tmp_path / "finish"
    source = _PEER + """
import time
from pathlib import Path
send(b"1:result {}")
deadline = time.monotonic() + 2
while not Path(sys.argv[1]).exists():
    if time.monotonic() >= deadline:
        sys.exit(1)
    time.sleep(0.01)
"""
    async with reserve_node((sys.executable, "-c", source, str(gate)), build=False, timeout=5) as attempt:
        assert await attempt.assign(b"{}") == b"{}"
        assert attempt.result_received
        assert attempt.completion_ms is None
        gate.touch()
    assert attempt.completion_ms is not None
