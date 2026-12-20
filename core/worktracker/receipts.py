"""Pair Worktracker creation results with the calling tool, in history and live streams."""

from __future__ import annotations

from core.types import parse_json_object

CREATE_WORK_ITEM = "work_item_create"


class WorkItemReceipts:
    """One projection. Model messages, past turns and unpaired results cannot confirm a write."""

    def __init__(self) -> None:
        self._pending: set[tuple[str, str]] = set()
        self._created: dict[str, int] = {}
        self._unconfirmed: bool = False

    def reset_pending(self) -> None:
        self._pending.clear()

    def called(self, task_id: str, call_id: str, name: str) -> None:
        if name == CREATE_WORK_ITEM and call_id:
            self._pending.add((task_id, call_id))

    def completed(self, task_id: str, call_id: str, content: str, *, position: int = 0) -> None:
        key = (task_id, call_id)
        if key in self._pending:
            self._pending.remove(key)
            if item := _created_work_item(content):
                _ = self._created.setdefault(item, position)
            else:
                self._unconfirmed = True

    @property
    def unconfirmed(self) -> bool:
        return self._unconfirmed or bool(self._pending)

    @property
    def count(self) -> int:
        return len(self._created)

    def before(self, position: int) -> list[str]:
        return [item for item, index in self._created.items() if index < position]


def _created_work_item(content: str) -> str | None:
    """Only use the projected result of a paired work_item_create, never dictated IDs."""
    try:
        result = parse_json_object(content)
    except ValueError:
        return None
    item = result.get("work_item_id")
    if (
        not result.get("error")
        and isinstance(item, str)
        and item.startswith("wi_")
        and len(item) == 35
        and all(c in "0123456789abcdef" for c in item[3:])
    ):
        return item
    return None
