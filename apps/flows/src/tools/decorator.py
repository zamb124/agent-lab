"""
Декоратор @tool для создания tools из функций.

Zero-Guess: все tools принимают ExecutionState.
"""

from __future__ import annotations

import inspect
import re
from collections.abc import Callable, Mapping, Sequence
from copy import copy
from types import FunctionType
from typing import TYPE_CHECKING, TypeAlias, TypeVar, get_type_hints, override

from pydantic import BaseModel

from apps.flows.src.models.enums import ReactToolRole
from apps.flows.src.state import ExecutionState
from apps.flows.src.tools.base import (
    BaseTool,
    Permission,
    ToolArguments,
    ToolFunctionResult,
    ToolParametersSchema,
    ToolResult,
)
from apps.flows.src.tools.json_schema_parameters import pydantic_model_to_parameters_schema
from core.types import JsonObject, JsonValue, require_json_object, require_json_value

if TYPE_CHECKING:
    from apps.flows.src.tools.builtin_dependencies import BuiltinToolClient


def _parameter_names_with_defaults(func: FunctionType) -> set[str]:
    names: set[str] = set()
    kwdefaults = func.__kwdefaults__
    if kwdefaults is not None:
        names.update(kwdefaults)
    positional_defaults = func.__defaults__
    if positional_defaults is not None:
        positional_names = func.__code__.co_varnames[: func.__code__.co_argcount]
        names.update(positional_names[-len(positional_defaults) :])
    return names

ToolFunction: TypeAlias = Callable[..., ToolFunctionResult]
F = TypeVar("F", bound=ToolFunction)


class FunctionTool(BaseTool):
    """
    Tool созданный из функции через декоратор @tool.

    Хранит ссылку на оригинальную функцию для извлечения кода.
    """

    def __init__(
        self,
        func: ToolFunction,
        name: str,
        description: str,
        tags: list[str],
        parameters_model: type[BaseModel],
        permission: Permission = None,
        react_role: ReactToolRole = ReactToolRole.STANDARD,
        cost: float = 0.0,
        billing_name: str | None = None,
        free_for_plans: list[str] | None = None,
        tariff_limits: dict[str, int] | None = None,
        output_schema: JsonObject | None = None,
        effects: list[str] | None = None,
        confirmation_floor: str = "none",
        idempotency: str = "none",
        argument_sources: dict[str, str] | None = None,
        clients: Sequence[BuiltinToolClient] = (),
        codegen_capability: str | None = None,
    ):
        self._codegen_capability: str | None = codegen_capability
        self._defaults: JsonObject = {}
        self._conditions: JsonObject = {}
        self._func: ToolFunction = func
        self._clients: tuple[BuiltinToolClient, ...] = tuple(clients)
        self.name: str = name
        self.description: str = description
        self.tags: list[str] = tags
        self.permission: Permission = permission
        self.react_role: ReactToolRole = react_role
        self.parameters_model: type[BaseModel] | None = parameters_model
        self.output_schema: JsonObject | None = output_schema
        self.effects: list[str] = effects if effects is not None else []
        self.confirmation_floor: str = confirmation_floor
        self.idempotency: str = idempotency
        self.argument_sources: dict[str, str] = argument_sources if argument_sources is not None else {}

        self.cost: float = cost
        self.billing_name: str = billing_name or name
        self.free_for_plans: list[str] = free_for_plans or []
        self.tariff_limits: dict[str, int] = tariff_limits or {}

    @property
    @override
    def parameters(self) -> ToolParametersSchema:
        """JSON Schema параметров для LLM."""
        if self.parameters_model is None:
            raise RuntimeError(f"Tool '{self.name}' requires parameters_model")
        return pydantic_model_to_parameters_schema(self.parameters_model)

    @property
    def codegen_capability(self) -> str | None:
        """Only reviewed, unconfigured tools can be materialized again by the SDK."""
        if (
            self._defaults or self._conditions or not self.listed_in_platform_tool_docs
            or self.confirmation_floor != "none" or set(self.effects) - {"read"}
        ):
            return None
        return self._codegen_capability

    def with_defaults(self, params: JsonObject) -> FunctionTool:
        """Bind editor settings to this reference without mutating the shared tool."""
        properties = require_json_object(self.parameters.get("properties"), "tool.properties")
        defaults: JsonObject = {}
        conditions: JsonObject = {}

        def setting_value(path: str, label: JsonValue, candidate: JsonValue) -> str:
            if not isinstance(label, str) or not label:
                raise ValueError(f"{self.name}: {path} is not a configurable tool setting")
            if not isinstance(candidate, str) or not candidate.strip():
                raise ValueError(f"{self.name}: {path} requires non-empty text")
            return candidate.strip()

        for key, value in params.items():
            schema = properties.get(key)
            setting = schema.get("x-tool-setting") if isinstance(schema, dict) else None
            if isinstance(setting, dict) and isinstance(fields := setting.get("fields"), dict):
                profile = require_json_object(value, f"{self.name}.{key}")
                if profile:
                    defaults[key] = {
                        name: setting_value(f"{key}.{name}", fields.get(name), entry)
                        for name, entry in profile.items()
                    }
                    conditions[key] = setting.get("when")
            else:
                defaults[key] = setting_value(key, setting, value)
        bound = copy(self)
        bound._defaults = defaults
        bound._conditions = conditions
        return bound

    def effective_arguments(self, args: ToolArguments) -> ToolArguments:
        if not self._defaults:
            return args
        merged = args.copy()
        for key, value in self._defaults.items():
            supplied = args.get(key)
            if not isinstance(value, dict):
                if supplied in (None, ""):
                    merged[key] = value
                continue
            # Settings cannot turn on an optional operation. Fill an explicit
            # profile, or a profile already selected by a declared discriminator.
            condition = self._conditions.get(key)
            if supplied is None:
                if not isinstance(condition, dict) or not condition or not all(
                    isinstance(choices, list) and args.get(name) in choices
                    for name, choices in condition.items()
                ):
                    continue
                supplied = {}
            if isinstance(supplied, dict):
                profile = supplied.copy()
                for name, default in value.items():
                    if profile.get(name) in (None, ""):
                        profile[name] = default
                merged[key] = profile
        return merged

    @override
    async def _run_impl(self, args: ToolArguments, state: "ExecutionState") -> ToolResult:
        """Выполняет функцию. State передается как ExecutionState."""
        sig = inspect.signature(self._func)
        if self.parameters_model is None:
            raise RuntimeError(f"Tool '{self.name}' requires parameters_model")
        validated = self.parameters_model.model_validate(self.effective_arguments(args))
        call_kw = require_json_object(
            validated.model_dump(mode="json"),
            f"tool.{self.name}.validated_args",
        )

        injected: dict[str, BuiltinToolClient] = {}
        missing: list[str] = []
        names_with_defaults = _parameter_names_with_defaults(self.source_function)
        for parameter_name, parameter in sig.parameters.items():
            if parameter_name == "state" or parameter_name in call_kw:
                continue
            if parameter.kind in {
                inspect.Parameter.VAR_POSITIONAL,
                inspect.Parameter.VAR_KEYWORD,
            }:
                continue
            client = _client_of_type(
                self._clients,
                _declared_parameter_type(self.source_function, parameter_name),
            )
            if client is not None:
                injected[parameter_name] = client
                continue
            if parameter_name not in names_with_defaults:
                missing.append(parameter_name)
        if missing:
            joined = ", ".join(missing)
            raise RuntimeError(f"Tool '{self.name}' requires dependencies: {joined}")
        if "state" in sig.parameters:
            result = self._func(**call_kw, state=state, **injected)
        else:
            result = self._func(**call_kw, **injected)
        if inspect.isawaitable(result):
            result = await result
        return require_json_value(result, f"tool.{self.name}.result")

    def get_source_code(self) -> str:
        """Возвращает исходный код функции."""
        return inspect.getsource(self._func)

    def with_dependencies(
        self,
        clients: Sequence[BuiltinToolClient],
    ) -> FunctionTool:
        """Возвращает копию tool с клиентами, сопоставленными по типу параметра."""
        if self.parameters_model is None:
            raise RuntimeError(f"Tool '{self.name}' requires parameters_model")
        by_type: dict[type[BuiltinToolClient], BuiltinToolClient] = {
            type(client): client for client in self._clients
        }
        for client in clients:
            by_type[type(client)] = client
        bound = type(self)(
            func=self._func,
            name=self.name,
            description=self.description,
            tags=list(self.tags),
            parameters_model=self.parameters_model,
            permission=self.permission,
            react_role=self.react_role,
            cost=self.cost,
            billing_name=self.billing_name,
            free_for_plans=list(self.free_for_plans),
            tariff_limits=dict(self.tariff_limits),
            output_schema=self.output_schema,
            effects=list(self.effects),
            confirmation_floor=self.confirmation_floor,
            idempotency=self.idempotency,
            argument_sources=dict(self.argument_sources),
            clients=tuple(by_type.values()),
            codegen_capability=self._codegen_capability,
        )
        bound._defaults = self._defaults.copy()
        bound._conditions = self._conditions.copy()
        return bound

    @property
    def source_function(self) -> FunctionType:
        """Оригинальная Python-функция для анализа исходного модуля."""
        if not isinstance(self._func, FunctionType):
            raise TypeError(f"Tool '{self.name}' source is not a Python function")
        return self._func


def _declared_parameter_type(func: FunctionType, parameter_name: str) -> type[BuiltinToolClient] | None:
    namespace = dict(func.__globals__)
    namespace.setdefault("ExecutionState", ExecutionState)
    hints: Mapping[str, object] = get_type_hints(func, globalns=namespace)
    annotation = hints.get(parameter_name)
    if isinstance(annotation, type):
        return annotation
    return None


def _client_of_type(
    clients: Sequence[BuiltinToolClient],
    annotation: type[BuiltinToolClient] | None,
) -> BuiltinToolClient | None:
    if annotation is None:
        return None
    for client in clients:
        if type(client) is annotation:
            return client
    return None


def tool(
    name: str,
    description: str,
    tags: list[str],
    parameters_model: type[BaseModel],
    permission: Permission = None,
    react_role: ReactToolRole = ReactToolRole.STANDARD,
    cost: float = 0.0,
    billing_name: str | None = None,
    free_for_plans: list[str] | None = None,
    tariff_limits: dict[str, int] | None = None,
    listed_in_platform_tool_docs: bool = True,
    output_schema: JsonObject | None = None,
    effects: list[str] | None = None,
    confirmation_floor: str = "none",
    idempotency: str = "none",
    argument_sources: dict[str, str] | None = None,
    codegen_capability: str | None = None,
) -> Callable[[F], FunctionTool]:
    """
    Декоратор для создания tool из функции.

    Аргументы:
        name: Имя tool (обязательный)
        description: Описание для LLM (обязательный)
        tags: Теги/категории (обязательный)
        permission: Группа с доступом к tool
        codegen_capability: Имя метода SDK, разрешённого генератору при подключении этого builtin.
        react_role: Роль в ReAct (standard, reason, exit)
        cost: Стоимость использования tool (для биллинга)
        billing_name: Имя для биллинга (по умолчанию = name)
        free_for_plans: Список тарифов с бесплатным доступом
        tariff_limits: Лимиты использования по тарифам
        parameters_model: Pydantic-модель аргументов — JSON Schema для LLM (`Field(description=...)`)
            и `model_validate` перед вызовом функции.
        listed_in_platform_tool_docs: участие в разделе platform tools у markdown-документации `/code/documentation`.

    Использование:
        @tool(
            name="calculator",
            description="Вычисляет математические выражения",
            tags=["math"],
            cost=0.1,
            billing_name="math_calculator"
        )
        async def calculator(expression: str, state: dict = None) -> str:
            import math
            result = eval(expression, {'__builtins__': {}}, {'sin': math.sin})
            return f"Результат: {result}"
    """

    def decorator(func: F) -> FunctionTool:
        tool_cls: type[FunctionTool] = FunctionTool
        if not listed_in_platform_tool_docs:
            safe = re.sub(r"[^0-9a-zA-Z_]", "_", name).strip("_") or "tool"
            tool_cls = type(
                f"_FunctionTool_{safe}",
                (FunctionTool,),
                {"listed_in_platform_tool_docs": False},
            )
        return tool_cls(
            func=func,
            name=name,
            description=description,
            tags=tags,
            permission=permission,
            react_role=react_role,
            cost=cost,
            billing_name=billing_name,
            free_for_plans=free_for_plans,
            tariff_limits=tariff_limits,
            parameters_model=parameters_model,
            output_schema=output_schema,
            effects=effects,
            confirmation_floor=confirmation_floor,
            idempotency=idempotency,
            argument_sources=argument_sources,
            codegen_capability=codegen_capability,
        )

    return decorator
