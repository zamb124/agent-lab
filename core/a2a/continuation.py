"""Единая доставка результата SendMessage, push и проверки по дедлайну."""

from core.a2a.pending_call import PlatformA2APendingCall
from core.tasks import enqueue_dynamic
from core.types import JsonObject


async def enqueue_outcome(row: PlatformA2APendingCall, state: str, payload: JsonObject) -> None:
    """Отправка по уже захваченной записи. За возврат в pending отвечает владелец захвата."""
    _ = await enqueue_dynamic(
        row.continuation_task,
        {
            **row.continuation_kwargs,
            "a2a_task_id": row.a2a_task_id,
            "a2a_state": state,
            "a2a_payload": payload,
            "a2a_base_url": row.base_url,
        },
    )


async def consume_outcome(task_id: str, state: str, payload: JsonObject) -> PlatformA2APendingCall | None:
    """SendMessage и webhook могут получить один терминал в любом порядке."""
    row = await PlatformA2APendingCall.consume(task_id)
    if row is None:
        return None
    try:
        await enqueue_outcome(row, state, payload)
    except Exception:
        _ = await PlatformA2APendingCall.restore_pending(task_id)
        raise
    return row
