"""Native Claude Messages over HTTP with a local upstream."""

import httpx2
import pytest

from core.types import parse_json_object, require_json_array, require_json_object
from tests.router.client import Router
from tests.router.native import check_claude_usage, claude_payload


@pytest.mark.parametrize("key", ["personal", "managed"])
@pytest.mark.parametrize("version", ["2023-06-01", "2026-10-21"])
async def test_claude_message_and_followup(router_url: Router, key: str, version: str) -> None:
    url, sends, receipts = router_url
    headers = {"x-api-key": key, "anthropic-version": version}
    async with httpx2.AsyncClient(base_url=url, headers=headers, trust_env=False) as client:
        response = await client.post("messages", json=claude_payload("normal", stream=False))
        assert response.status_code == 200
        message = parse_json_object(response.content)
        assert message["model"] == "test/opus"
        content = require_json_array(message["content"])
        assert require_json_object(content[0])["signature"] == "opaque-sig"
        assert require_json_object(content[1])["data"] == "opaque-data"
        followup = claude_payload("followup", stream=False)
        followup["messages"] = [
            {"role": "user", "content": "hello"}, {"role": "assistant", "content": content},
            {"role": "user", "content": "continue"},
        ]
        result = await client.post("messages", json=followup)
        assert result.status_code == 200
    assert sends == ["provider-key" if key == "managed" else "client-key"] * 2
    assert len(receipts) == 2
    for receipt in receipts:
        check_claude_usage(receipt)


@pytest.mark.parametrize("case", ["normal", "unfinished", "error", "rollback", "mismatch"])
async def test_messages_stream(router_url: Router, case: str) -> None:
    url, sends, receipts = router_url
    headers = {"x-api-key": "managed", "anthropic-version": "2023-06-01"}
    async with httpx2.AsyncClient(base_url=url, headers=headers, trust_env=False) as client:
        result = await client.post("messages", json=claude_payload(case))
    assert result.status_code == 200 and "private" not in result.text
    assert sends == ["provider-key"] and len(receipts) == 1
    events = [parse_json_object(line[6:]) for line in result.text.splitlines() if line.startswith("data: ")]
    assert require_json_object(events[0]["message"])["model"] == "test/opus"
    if case == "normal":
        assert events[-1]["type"] == "message_stop"
        assert require_json_object(events[4]["delta"])["signature"] == "opaque-sig"
        assert require_json_object(events[6]["content_block"])["data"] == "opaque-data"
        assert "".join(str(require_json_object(events[i]["delta"])["partial_json"]) for i in (9, 10)) == '{"q":1}'
        check_claude_usage(receipts[0])
    else:
        assert events[-1]["type"] == "error" and "message_stop" not in result.text
        assert receipts[0]["outcome"] == "unknown"


@pytest.mark.parametrize(("extra", "status"), [
    ({"anthropic-version": "unsupported"}, 400),
    ({"authorization": "Bearer managed"}, 401),
    ({"x-api-key": "wrong-profile"}, 503),
])
async def test_native_auth_profile_before_send(router_url: Router, extra: dict[str, str], status: int) -> None:
    url, sends, receipts = router_url
    headers = {"x-api-key": "personal", "anthropic-version": "2023-06-01", **extra}
    async with httpx2.AsyncClient(base_url=url, headers=headers, trust_env=False) as client:
        result = await client.post("messages", json=claude_payload("normal"))
    assert result.status_code == status and not sends
    assert [item["outcome"] for item in receipts] == (["rejected"] if status == 503 else [])
