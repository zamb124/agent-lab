"""ASGI handshake through the Office proxy and the stack's Frontend."""

import pytest

from core.types import ASGIApp, ASGIReceiveMessage, ASGISendMessage


@pytest.mark.usefixtures("frontend_service")
@pytest.mark.parametrize("disconnected", [False, True])
async def test_office_proxy_reads_handshake_before_upstream_rejection(
    office_app: ASGIApp, disconnected: bool, unique_id: str,
) -> None:
    """A closed client gets no reply. A missing upstream route rejects after connect."""
    events: list[str] = []

    async def receive() -> ASGIReceiveMessage:
        assert events == []
        if disconnected:
            events.append("websocket.disconnect")
            return {"type": "websocket.disconnect", "code": 1001}
        events.append("websocket.connect")
        return {"type": "websocket.connect"}

    async def send(message: ASGISendMessage) -> None:
        events.append(message["type"])

    await office_app(
        {"type": "websocket", "scheme": "ws", "headers": [(b"host", b"localhost")],
         "path": f"/frontend/missing-{unique_id}", "query_string": b""},
        receive, send,
    )
    assert events == (["websocket.disconnect"] if disconnected else ["websocket.connect", "websocket.close"])
