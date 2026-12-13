"""Ключи хода A2A: metadata.llm_selection и metadata.device_name.

Невалидное значение отклоняется ответом invalid params до запуска Task; валидное
пишется в ExecutionState на каждый ход, ход без ключа его сбрасывает.
"""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from core.a2a.methods import SEND_MESSAGE
from core.ai.requirements import LLMSelection
from core.types import JsonObject, require_json_object
from tests.flows._a2a_v1 import a2a_text_message
from tests.flows.a2a_conformance.helpers.flows import create_echo_flow, delete_flow
from tests.flows.a2a_conformance.helpers.rpc import post_rpc, send_message


@pytest.mark.parametrize(
    ("metadata", "message"),
    [
        ({"llm_selection": "openrouter/gpt-4o"}, "metadata.llm_selection must be a JSON object"),
        ({"llm_selection": {"provider": "openrouter"}}, "validation error for LLMSelection"),
        ({"llm_selection": {"provider": " ", "model": "gpt-4o"}}, "validation error for LLMSelection"),
        (
            {"llm_selection": {"provider": "openrouter", "model": "gpt-4o", "temperature": 1}},
            "validation error for LLMSelection",
        ),
        ({"workspace_revision": "unbound"}, "metadata.workspace_revision requires device_name"),
        ({"workspace_revision": "/tmp/dir", "device_name": "pc"}, "metadata.workspace_revision must be a UUID"),
        ({"device_name": 7}, "metadata.device_name must be a non-empty string"),
        ({"device_name": "   "}, "metadata.device_name must be a non-empty string"),
    ],
)
async def test_invalid_turn_metadata_is_rejected_as_invalid_params(
    client: AsyncClient,
    unique_id: str,
    metadata: JsonObject,
    message: str,
) -> None:
    flow_id = f"turn_meta_invalid_{unique_id}"
    await create_echo_flow(client, flow_id)
    try:
        envelope = await post_rpc(
            client,
            flow_id,
            SEND_MESSAGE,
            {"message": a2a_text_message("ping"), "metadata": metadata},
        )
        error = require_json_object(envelope.get("error"), "jsonrpc.error")
        assert error["code"] == -32602, envelope
        assert message in str(error["message"]), envelope
    finally:
        await delete_flow(client, flow_id)


async def test_turn_metadata_is_stored_per_turn(
    client: AsyncClient,
    di: FlowsDi,
    unique_id: str,
) -> None:
    """Выбор модели и клиент-исполнитель относятся к ходу: следующий ход без ключей их не наследует."""
    flow_id = f"turn_meta_{unique_id}"
    context_id = f"ctx-turn-meta-{unique_id}"
    session_id = f"{flow_id}:{context_id}"
    await create_echo_flow(client, flow_id)
    try:
        _ = await send_message(
            client,
            flow_id,
            "first",
            context_id=context_id,
            metadata={
                "llm_selection": {"provider": "custom:corp", "model": "corp-chat"},
                "device_name": f"ide-{unique_id}",
                "workspace_revision": "6f7cd927-f23e-4b3d-b180-a743fde06d48",
            },
        )
        first = await di.workflow_runtime.get_state(session_id)
        assert first is not None
        assert first.workspace_revision == "6f7cd927-f23e-4b3d-b180-a743fde06d48"
        assert (first.llm_selection, first.device_name) == (
            LLMSelection(provider="custom:corp", model="corp-chat"),
            f"ide-{unique_id}",
        )

        _ = await send_message(client, flow_id, "second", context_id=context_id)
        second = await di.workflow_runtime.get_state(session_id)
        assert second is not None
        assert second.workspace_revision is None
        assert (second.llm_selection, second.device_name) == (None, None)
    finally:
        await delete_flow(client, flow_id)
