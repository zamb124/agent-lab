"""Direct Web-origin IPC waves for scenarios using the real Desktop core."""

from uuid import uuid4

from playwright.async_api import ConsoleMessage, Page

from core.types import JsonObject, JsonValue, parse_json_value


def _local_tool_log(message: ConsoleMessage) -> bool:
    return message.text.startswith("local-tool-invoke ")


async def invoke(page: Page, command: str, args: JsonObject) -> JsonValue:
    """Команда IPC от имени окна — так её вызывает открытый чат."""
    async with page.expect_console_message(_local_tool_log) as logged:
        await page.evaluate(
            """async ([cmd, args]) => {
                console.log('local-tool-invoke ' + JSON.stringify(await window.__TAURI__.core.invoke(cmd, args)));
            }""",
            [command, args],
        )
    text = (await logged.value).text
    return parse_json_value(text.removeprefix("local-tool-invoke "), "local tool invoke")


def wave(calls: list[JsonObject]) -> JsonObject:
    return {
        "flowId": "lara", "contextId": "files-context", "taskId": str(uuid4()),
        "standalone": True, "calls": calls,
    }


def call(tool_call_id: str, name: str, arguments: JsonObject) -> JsonObject:
    return {
        "tool_call_id": tool_call_id, "name": name, "arguments": arguments,
        "node_id": "main", "workspace_revision": "on_device",
    }


def single(payload: JsonValue) -> tuple[str, str]:
    """(outcome, output) единственного результата волны."""
    assert isinstance(payload, list) and len(payload) == 1, f"ожидался один результат: {payload}"
    item = payload[0]
    assert isinstance(item, dict), f"результат не объект: {item}"
    outcome = item["outcome"]
    output = item["output"]
    assert isinstance(outcome, str) and isinstance(output, str), f"нет текстов outcome/output: {item}"
    return outcome, output
