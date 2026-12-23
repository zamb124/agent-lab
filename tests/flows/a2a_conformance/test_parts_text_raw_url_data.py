"""Part oneof: text / raw / url (fetched) / data."""

from __future__ import annotations

import base64
import uuid

import pytest

from core.a2a.methods import SEND_MESSAGE
from tests.flows._a2a_v1 import a2a_rpc
from tests.flows.a2a_conformance.helpers.file_host import serve_file
from tests.flows.a2a_conformance.helpers.rpc import post_rpc, wait_for_task
from tests.flows.a2a_conformance.helpers.schema import assert_valid_part_dict, assert_valid_task

pytestmark = [pytest.mark.asyncio, pytest.mark.real_taskiq, pytest.mark.timeout(90, func_only=True)]


async def test_official_example_parts_parse() -> None:
    import json
    from pathlib import Path

    examples = Path(__file__).resolve().parent / "fixtures" / "official" / "examples"
    for name in ("part_text.json", "part_file_raw.json", "part_file_url.json"):
        payload = json.loads((examples / name).read_text(encoding="utf-8"))
        assert_valid_part_dict(payload)


@pytest.mark.sandbox_vm
async def test_part_raw_bytes_accepted(client, unique_id: str, echo_flow: str) -> None:
    raw_b64 = base64.b64encode(b"hello-bytes").decode("ascii")
    envelope = await post_rpc(
        client,
        echo_flow,
        SEND_MESSAGE,
        {
            "message": {
                "messageId": str(uuid.uuid4()),
                "role": "ROLE_USER",
                "contextId": f"ctx-raw-{unique_id}",
                "parts": [
                    {"text": "with-file"},
                    {
                        "raw": raw_b64,
                        "filename": "hello.txt",
                        "mediaType": "text/plain",
                    },
                ],
            }
        },
    )
    assert "error" not in envelope, envelope
    task = assert_valid_task(envelope["result"]["task"])
    final = await wait_for_task(client, echo_flow, task.id, history_length=5)
    status = final.get("status")
    assert isinstance(status, dict)
    assert status.get("state") == "TASK_STATE_COMPLETED"


@pytest.mark.sandbox_vm
async def test_part_url_external_is_fetched(client, unique_id: str, echo_flow: str) -> None:
    body = b"remote-file-body"
    async with serve_file(body=body, content_type="text/plain", path="/doc.txt") as host:
        envelope = await post_rpc(
            client,
            echo_flow,
            SEND_MESSAGE,
            {
                "message": {
                    "messageId": str(uuid.uuid4()),
                    "role": "ROLE_USER",
                    "contextId": f"ctx-url-{unique_id}",
                    "parts": [
                        {"text": "with-url"},
                        {
                            "url": host.url,
                            "filename": "doc.txt",
                            "mediaType": "text/plain",
                        },
                    ],
                }
            },
        )
        assert "error" not in envelope, envelope
        task = assert_valid_task(envelope["result"]["task"])
        final = await wait_for_task(client, echo_flow, task.id, history_length=5)
        status = final.get("status")
        assert isinstance(status, dict)
        assert status.get("state") == "TASK_STATE_COMPLETED"


async def test_send_message_rpc_helper_uses_pascal_case() -> None:
    body = a2a_rpc(
        SEND_MESSAGE,
        {
            "message": {
                "messageId": "m",
                "role": "ROLE_USER",
                "parts": [{"text": "t"}],
            }
        },
        rpc_id=1,
    )
    assert body["method"] == "SendMessage"
