"""A2A 1.0: неизвестный метод, неизвестное поле Part, роль вне ROLE_* и неподдерживаемая версия — ошибка JSON-RPC."""

from __future__ import annotations

import uuid

import pytest

from tests.flows.a2a_conformance.helpers.rpc import post_rpc

pytestmark = [pytest.mark.asyncio]


def _message(role: str, part: dict[str, str]) -> dict[str, object]:
    return {"message": {"messageId": str(uuid.uuid4()), "role": role, "parts": [part]}}


async def test_unknown_method_is_rejected(client, echo_flow: str) -> None:
    envelope = await post_rpc(client, echo_flow, "UnknownMethod", _message("ROLE_USER", {"text": "x"}))
    assert "error" in envelope, envelope
    assert envelope["error"]["code"] == -32601


async def test_unknown_part_field_is_rejected(client, echo_flow: str) -> None:
    envelope = await post_rpc(
        client, echo_flow, "SendMessage", _message("ROLE_USER", {"text": "x", "unexpected": "x"})
    )
    assert "error" in envelope, envelope
    assert envelope["error"]["code"] in {-32602, -32000, -32600}


async def test_role_outside_enum_is_rejected(client, echo_flow: str) -> None:
    envelope = await post_rpc(client, echo_flow, "SendMessage", _message("speaker", {"text": "x"}))
    assert "error" in envelope, envelope


async def test_unsupported_a2a_version_header(client, echo_flow: str) -> None:
    response = await client.post(
        f"/flows/api/v1/{echo_flow}",
        headers={"A2A-Version": "0.3"},
        json={
            "jsonrpc": "2.0",
            "id": "1",
            "method": "SendMessage",
            "params": _message("ROLE_USER", {"text": "x"}),
        },
    )
    assert response.status_code == 200, response.text
    envelope = response.json()
    assert envelope["error"]["code"] == -32009
