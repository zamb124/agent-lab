"""Control selects the adapter independently of the public model alias."""

import httpx2
import pytest

from core.types import JsonObject, parse_json_object
from tests.router.client import Router


def chat() -> JsonObject:
    return {"model": "new-company/own-model", "messages": [{"role": "user", "content": "ok"}]}


@pytest.mark.parametrize("key", ["personal", "explicit", "openrouter", "managed-openrouter"])
async def test_compatible_adapter(router_url: Router, key: str) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
        response = await client.post("chat/completions", headers={"authorization": f"Bearer {key}"}, json=chat())
    assert response.status_code == 200 and parse_json_object(response.content)["model"] == chat()["model"]
    assert sends == ["Bearer provider-key" if key == "managed-openrouter" else "Bearer client-key"]
    assert len(receipts) == 1 and receipts[0]["outcome"] == "completed"


@pytest.mark.parametrize("key", ["invalid-adapter", "incompatible"])
async def test_no_profile_guessing(router_url: Router, key: str) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
        response = await client.post("chat/completions", headers={"authorization": f"Bearer {key}"}, json=chat())
    assert response.status_code == 503 and not sends
    assert len(receipts) == 1 and receipts[0]["outcome"] == "rejected"


@pytest.mark.parametrize("key", ["openrouter", "managed-openrouter"])
@pytest.mark.parametrize("stream", [False, True])
async def test_unpriced_usage(router_url: Router, key: str, stream: bool) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
        response = await client.post("chat/completions", headers={"authorization": f"Bearer {key}"},
                                     json={**chat(), "fixture_case": "parsed", "stream": stream})
    assert response.status_code == 200 and len(sends) == 1
    assert len(receipts) == 1
    assert receipts[0]["outcome"] == ("unknown" if key == "managed-openrouter" else "completed")


async def test_no_route_overrides(router_url: Router) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, headers={"authorization": "Bearer openrouter"}, trust_env=False) as client:
        for name in ("adapter", "credential", "auth_profile", "x-api-key", "x-goog-api-key", "provider", "route", "models"):
            result = await client.post("chat/completions", json={**chat(), name: "override"})
            assert result.status_code == 400
    assert not sends and not receipts


@pytest.mark.parametrize(("key", "case", "outcome"), [
    ("openrouter", "normal", "completed"),
    ("managed-openrouter", "normal", "unknown"),
    ("managed-openrouter", "priced", "completed"),
    ("openrouter", "duplicate", "unknown"),
    ("openrouter", "missing", "unknown"),
    ("openrouter", "out-of-range", "unknown"),
    ("openrouter", "invalid", "unknown"),
])
async def test_openrouter_rerank(router_url: Router, key: str, case: str, outcome: str) -> None:
    url, sends, receipts = router_url
    body = {"model": "rag/rerank", "query": case, "passages": ["first", "second"]}
    async with httpx2.AsyncClient(base_url=url, headers={"authorization": f"Bearer {key}"}, trust_env=False) as client:
        result = await client.post("rerank", json=body)
    assert len(sends) == len(receipts) == 1
    assert receipts[0]["outcome"] == outcome
    assert "private" not in result.text and "private" not in str(receipts)
    if case in {"normal", "priced"}:
        assert result.status_code == 200
        response = parse_json_object(result.content)
        assert response["model"] == "rag/rerank"
        assert response["scores"] == [0.2, 0.8]
        usage = receipts[0]["usage"]
        assert isinstance(usage, dict) and usage["prompt_tokens"] == 12 and usage["search_units"] == 1
    else:
        assert result.status_code == 502


async def test_no_partial_rerank_parameters(router_url: Router) -> None:
    url, sends, receipts = router_url
    body = {"model": "rag/rerank", "query": "hello", "passages": ["first", "second"]}
    async with httpx2.AsyncClient(base_url=url, headers={"authorization": "Bearer openrouter"}, trust_env=False) as client:
        for field in ("documents", "top_n"):
            response = await client.post("rerank", json={**body, field: 1})
            assert response.status_code == 400
    assert not sends and not receipts
