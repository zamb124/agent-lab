from __future__ import annotations

import uuid

from a2a.types import Message, Part
from a2a.types.a2a_pb2 import ROLE_USER, Role


def text_message(text: str, role: Role = ROLE_USER) -> Message:
    """Создаёт A2A Message для тестов."""
    return Message(
        message_id=str(uuid.uuid4()),
        role=role,
        parts=[Part(text=text)],
    )
