"""Лёгкий exit tool для ReAct."""

from __future__ import annotations

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from apps.flows.src.models.enums import ReactToolRole
from apps.flows.src.tools.sandbox_tool import sandbox_tool


class FinishArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    answer: str = Field(..., min_length=1, description="Финальный текст, который увидит пользователь.")


finish = sandbox_tool(
    name="finish",
    description="Завершает выполнение и возвращает финальный ответ пользователю",
    tags=["misc"],
    react_role=ReactToolRole.EXIT,
    parameters_model=FinishArgs,
)


__all__ = ["FinishArgs", "finish"]
