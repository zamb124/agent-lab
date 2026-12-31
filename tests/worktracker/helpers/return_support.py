"""Действия заявителя через настоящий клиент Flow UI."""

from core.clients.flow_ui_client import FlowUIClient, task_ui_events
from core.types import JsonObject
from core.ui_document.document import FlowUIButton
from core.ui_document.protocol import FlowUIActionMessage, FlowUIRender
from tests.fixtures.test_database_env import TEST_DATABASE_ENV


def click(task: JsonObject, name: str, amount: int | float | None = None) -> FlowUIActionMessage:
    buttons = [
        block for event in task_ui_events(task) if isinstance(event, FlowUIRender)
        for block in event.blocks if isinstance(block, FlowUIButton) and block.block_id == name
    ]
    assert len(buttons) == 1, task_ui_events(task)
    action = buttons[0].action
    assert action and action.name == name
    fields: JsonObject = {"support_form.amount": amount} if name == "preview" else {}
    return FlowUIActionMessage(action=name, source=name, payload=action.payload, fields=fields)


def request_review(ref: str) -> FlowUIActionMessage:
    return FlowUIActionMessage(action="request_review", source="tasks", payload={"work_item_id": ref})


async def open_support(flow_id: str, headers: dict[str, str], unique_id: str, *, language: str = "ru") -> FlowUIClient:
    client = FlowUIClient(
        TEST_DATABASE_ENV["SERVER__FLOWS_SERVICE_URL"] + "/flows", flow_id=flow_id, headers={**headers, "Accept-Language": language}, timeout=100.0,
    )
    _ = await client.open(context_id=f"ctx-{unique_id}")
    return client
