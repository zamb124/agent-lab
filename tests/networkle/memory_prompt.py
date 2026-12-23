"""Inspect actual prompts rendered in Flows, with only the model response scripted."""

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from typing import cast

from httpx2 import AsyncClient

from core.types import JsonObject
from tests.networkle.e2e._json_helpers import json_object, object_list, object_str

type QueueModel = Callable[[list[object]], Awaitable[None]]
type CaptureModel = Callable[[], Awaitable[list[JsonObject]]]


async def queue_response(queue: QueueModel, data: JsonObject) -> None:
    await queue([{"type": "text", "content": json.dumps(data, ensure_ascii=False)}])


def reflect_response(
    answer: str,
    citations: list[JsonObject],
    *,
    confidence: float = 0.8,
    insufficient: bool = False,
) -> JsonObject:
    return {
        "answer": answer,
        "citations": citations,
        "confidence": confidence,
        "insufficient_evidence": insufficient,
    }


async def queue_analysis(
    queue: QueueModel, title: str, *, entities: list[JsonObject] | None = None,
    relationships: list[JsonObject] | None = None,
) -> None:
    """Full analyze.output_schema response sent through the same Flows branch as production."""
    await queue_response(queue, {
        "note": {
            "entity_type": "note", "name": title, "description": "Итоги обсуждения с клиентом.",
            "attributes": {}, "confidence": 0.9,
        },
        "entities": [*entities] if entities else [],
        "relationships": [*relationships] if relationships else [],
        "metadata": {"dates_mentioned": [], "places_mentioned": [], "key_topics": []},
        "attachment_summaries": [],
    })


def _message_text(message: dict[str, object]) -> str:
    text = message.get("text")
    if isinstance(text, str) and text:
        return text
    chunks: list[str] = []
    for part_raw in object_list(message.get("parts")):
        if part_raw.get("type") == "text":
            part_text = part_raw.get("text")
            if isinstance(part_text, str):
                chunks.append(part_text)
    return "\n".join(chunks)


def all_messages_text(call: dict[str, object]) -> str:
    """Склейка текстов всех сообщений вызова — для подстрочного поиска маркеров."""
    messages = object_list(call.get("messages"))
    chunks: list[str] = []
    for message in messages:
        message_text = _message_text(message)
        if message_text:
            chunks.append(message_text)
    return "\n\n".join(chunks)


async def last_prompt(capture: CaptureModel) -> str:
    calls = await capture()
    assert calls, "No MockLLM call reached Flows"
    return all_messages_text(cast(dict[str, object], calls[-1]))


async def reflect_variables(capture: CaptureModel) -> dict[str, str]:
    prompt = await last_prompt(capture)
    mission, rest = prompt.split("(`mission`)", 1)[1].split("Настройки ответа (`disposition_json`)", 1)
    disposition, evidence = rest.split("Свидетельства (`evidence_json`)", 1)
    raw = evidence.lstrip()
    _, end = json.JSONDecoder().raw_decode(raw)
    return {"mission": mission.strip(), "disposition_json": disposition.strip(), "evidence_json": raw[:end]}


async def analyze_note(
    networkle_client: AsyncClient,
    headers: dict[str, str],
    note_id: str,
) -> None:
    start = await networkle_client.post(
        "/networkle/api/v1/tasks/note-analyze",
        json={"note_id": note_id, "check_duplicates": False, "include_attachments": False},
        headers=headers,
    )
    assert start.status_code == 202, start.text
    task_id = object_str(json_object(start.json()).get("task_id"), field="task_id")
    deadline = time.monotonic() + 90.0
    last: dict[str, object] = {}
    while time.monotonic() < deadline:
        response = await networkle_client.get(
            f"/networkle/api/v1/tasks/{task_id}",
            headers=headers,
        )
        assert response.status_code == 200, response.text
        last = json_object(response.json())
        status = last.get("status")
        if status in ("completed", "failed", "cancelled"):
            break
        await asyncio.sleep(0.4)
    assert last.get("status") == "completed", last
