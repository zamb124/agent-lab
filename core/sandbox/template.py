"""Классы шаблонов супервизора: недоверенный exec и доверенный capability."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar

from pydantic import BaseModel, ConfigDict


class TemplateClass(StrEnum):
    """Доверие шаблона. Секреты платформы есть только у capability."""

    EXEC = "exec"
    CAPABILITY = "capability"


class WorkloadView(BaseModel):
    """Порт дочернего процесса для ответа супервизора."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    template_class: TemplateClass
    name: str
    port: int


@dataclass(frozen=True, slots=True)
class WorkloadSpec:
    """Один дочерний процесс супервизора."""

    template_class: TemplateClass
    name: str
    command: tuple[str, ...]
    port: int
    health_path: str
