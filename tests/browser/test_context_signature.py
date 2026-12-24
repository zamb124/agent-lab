"""Browser control and MCP share one server-owned routing contract."""

from dataclasses import replace

import pytest
from pydantic import ValidationError

from core.clients.browser.mcp_contracts import ControlSessionCreateBody, ToolCreateSessionArgs
from tests.browser._runtime import crawl_signature


def test_context_signature_stable_hash_same_for_equal_fields() -> None:
    assert crawl_signature().stable_hash() == crawl_signature().stable_hash()


def test_context_signature_differs_on_route() -> None:
    direct = crawl_signature()
    assert replace(direct, route_id="route-a").stable_hash() != direct.stable_hash()


@pytest.mark.parametrize("contract", [ControlSessionCreateBody, ToolCreateSessionArgs])
@pytest.mark.parametrize("field", ["proxy_policy", "route_id", "proxy"])
@pytest.mark.parametrize("nested", [False, True])
def test_browser_route_is_server_owned(
    contract: type[ControlSessionCreateBody], field: str, nested: bool,
) -> None:
    untrusted = {field: "https://proxy.invalid"}
    with pytest.raises(ValidationError, match="extra_forbidden"):
        _ = contract.model_validate({"context": untrusted} if nested else untrusted)


@pytest.mark.parametrize("contract", [ControlSessionCreateBody, ToolCreateSessionArgs])
def test_browser_shared_context_defaults(contract: type[ControlSessionCreateBody]) -> None:
    body = contract.model_validate({"page_mode": "crawl", "context": {"locale": "ru-RU"}})
    assert body.context.locale == "ru-RU"
    assert body.context.page_mode == "crawl"
    assert body.context.anti_bot_tier == body.anti_bot_tier
