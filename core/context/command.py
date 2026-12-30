"""Контекст исполняемой realtime-команды.

``command_event_id`` — ``event_id`` входящего ``PlatformEvent``, который
``execute_realtime_command`` ставит на время ``dispatch_ws_command``. ``op_*``
и сервисы читают его как causation-id исходящих событий и как ключ
идемпотентности по умолчанию для команд с эффектом в леджере.
"""

from __future__ import annotations

import contextvars
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.events.contract import DeliveryRequirement


@dataclass(slots=True)
class _Command:
    event_id: str
    requirements: dict[DeliveryRequirement, None] = field(default_factory=dict)


_command: contextvars.ContextVar[_Command | None] = contextvars.ContextVar("command", default=None)


def current_command_event_id() -> str | None:
    """``event_id`` исполняемой WS-команды, вне команды — ``None``."""
    current = _command.get()
    return current.event_id if current else None


def set_command_event_id(event_id: str) -> contextvars.Token[_Command | None]:
    return _command.set(_Command(event_id))


def reset_command_event_id(token: contextvars.Token[_Command | None]) -> None:
    _command.reset(token)


def protect_command_reply(*requirements: DeliveryRequirement) -> None:
    """Владелец данных указывает обязательные права для отложенного чтения результата WS."""
    current = _command.get()
    if current:
        current.requirements.update(dict.fromkeys(requirements))


def command_reply_requirements() -> tuple[DeliveryRequirement, ...]:
    current = _command.get()
    return tuple(current.requirements) if current else ()
