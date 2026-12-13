"""Один идентификатор для входящего сообщения и его копии в контексте модели."""

import hashlib


def turn_message_id(message_id: str | None, content: str, task_id: str) -> str:
    """A2A передаёт ID сообщения. Для текстового канала ID задают задача и содержимое."""
    if message_id is not None and message_id.strip():
        return message_id
    if content.strip() != "":
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
        return f"input:{task_id}:{digest}"
    return f"input:{task_id}"
