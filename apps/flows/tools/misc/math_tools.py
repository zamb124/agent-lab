"""Контракт калькулятора для графа."""

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from apps.flows.src.tools.sandbox_tool import sandbox_tool
from apps.flows.tools.tool_access import STANDARD_USER_TOOL_GROUPS


class CalculatorArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    expression: str = Field(
        ...,
        min_length=1,
        description=(
            "Одно математическое выражение: +, -, *, /, //, %, **, скобки; "
            "функции sin, cos, tan, asin, acos, atan, sqrt, pow, exp, log, log10, log2, ceil, floor, abs, round, min, max; "
            "константы pi, e, tau. Без произвольных имён переменных кроме перечисленных констант."
        ),
    )


calculator = sandbox_tool(
    name="calculator",
    codegen_capability="tools.calculator",
    description="Вычисляет математические выражения. Поддерживает: +, -, *, /, **, %, sqrt, sin, cos, tan, log, exp, pi, e",
    tags=["misc"],
    parameters_model=CalculatorArgs,
    permission=list(STANDARD_USER_TOOL_GROUPS),
)
