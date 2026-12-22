"""Request identity includes normalized transport content, never a filename or MIME boundary."""

import httpx2
import pytest

from core.ai.router_control import RouterCall
from tests.router.client import Router
from tests.router.media import WAV


@pytest.mark.parametrize("keys", [["same", "same"], ["a,b"], ["inner space"], ["x" * 256], [""]])
async def test_invalid_retry_key_before_control(
    router_url: Router, admissions: list[RouterCall], keys: list[str]
) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
        headers = [("authorization", "Bearer personal"), *(("idempotency-key", key) for key in keys)]
        result = await client.post(
            "chat/completions", headers=headers,
            json={"model": "test/chat", "messages": [{"role": "user", "content": "private"}]},
        )
    assert result.status_code == 400 and "invalid_idempotency_key" in result.text
    assert not admissions and not sends and not receipts


async def test_multipart_digest(router_url: Router, admissions: list[RouterCall]) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
        for name, audio in (("private.wav", WAV), ("new.WAV", WAV), ("new.WAV", WAV[:-1] + bytes([WAV[-1] ^ 1]))):
            response = await client.post(
                "audio/transcriptions", headers={"authorization": "Bearer denied", "idempotency-key": "private-token"},
                data={"model": "test/asr", "language": "ru", "prompt": "example audio"},
                files={"file": (name, audio, "audio/wav")},
            )
            assert response.status_code == 403
    first, renamed, changed = admissions
    assert first.request_digest == renamed.request_digest != changed.request_digest
    assert first.idempotency_digest and first.idempotency_digest == changed.idempotency_digest
    assert "private" not in str(admissions) and not sends and not receipts
