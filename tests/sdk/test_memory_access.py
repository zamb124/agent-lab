"""Один банк через NetWorkle API, SDK и ограниченное подключение MCP."""

import json

import httpx
import httpx2
import pytest
from platform_sdk.actions import AgentClient
from platform_sdk.context_store import PlatformContext
from platform_sdk.http import PlatformClient
from pydantic import ValidationError

from apps.flows.di import FlowsDi
from core.capabilities.networkle_capabilities import MemoryProposal
from core.types import parse_json_object, require_json_object
from tests.networkle.memory_test_helpers import create_memory_entity, ensure_memory_namespace

pytestmark = [
    pytest.mark.no_test_doubles, pytest.mark.usefixtures("networkle_service"), pytest.mark.timeout(180),
]


@pytest.mark.asyncio
async def test_created_bank_visible_in_running_mcp_session(
    client: httpx.AsyncClient,
    auth_token_system: str,
    networkle_client: httpx2.AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    transport = PlatformClient(
        PlatformContext("test", "http://test", auth_token_system, "system"), http=client, timeout=30,
    )
    memory = AgentClient(transport).networkle
    bank = f"orders-{unique_id}"
    assert all(entry["namespace"] != bank for entry in (await memory.memory_catalog())["banks"])
    await ensure_memory_namespace(networkle_client, auth_headers_system, bank)
    assert {"namespace": bank, "read_only": False} in (await memory.memory_catalog())["banks"]
    fact = await create_memory_entity(
        networkle_client, auth_headers_system, namespace=bank, entity_type="fact",
        name="Отгрузка заказа 417", description="Клиент подтвердил перенос отгрузки на 19 марта",
        attributes={"kind": "world"},
    )
    result = await memory.memory_recall(
        namespace=bank, query="Отгрузка заказа 417", read_scope="bank", include_source=True,
    )
    assert result["namespaces"] == [bank]
    assert any(item["entity_id"] == fact for item in result.get("items", []))


@pytest.mark.asyncio
async def test_scoped_memory_methods(di: FlowsDi) -> None:
    methods = di.platform_domains.connected
    assert methods["networkle_memory_catalog"].restricted("orders") is None
    assert methods["networkle_memory_read"].restricted("orders") is None
    assert "networkle_memory_retain" not in methods
    assert "networkle_memory_retain" in di.platform_domains.reviewed
    recall = methods["networkle_memory_recall"]
    scoped = recall.restricted("orders")
    assert scoped is not None
    fields = require_json_object(scoped.definition.input_schema["properties"], "bank grant")
    field = require_json_object(fields["read_scope"], "scope")
    assert field["enum"] == ["bank"] and field["default"] == "bank"
    original = require_json_object(recall.definition.input_schema["properties"], "unrestricted")
    assert require_json_object(original["read_scope"], "scope")["default"] == "company"
    for scope in ("company", "bank_and_personal"):
        with pytest.raises(PermissionError):
            _ = await scoped.call({"namespace": "orders", "query": "417", "read_scope": scope})
    with pytest.raises(PermissionError):
        _ = await scoped.call({"namespace": "other", "query": "417"})


def test_proposal_covers_only_displayed_text_and_destination() -> None:
    fields = parse_json_object(json.dumps(MemoryProposal.model_json_schema()["properties"]), "proposal")
    assert set(fields) == {"namespace", "content"}
    body = {"namespace": "orders", "content": "Ship on March 19"}
    assert MemoryProposal.model_validate(body).model_dump(exclude_none=True) == body
    for key, value in (("title", "Other"), ("metadata", {"x": "y"}), ("idempotency_key", "other")):
        with pytest.raises(ValidationError):
            _ = MemoryProposal.model_validate({**body, key: value})
