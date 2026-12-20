"""
Контракт функции инструмента и привязка типизированных зависимостей.

Zero-Guess: все tools принимают ExecutionState.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Mapping, Sequence
from copy import copy
from types import FunctionType
from typing import TYPE_CHECKING, Self, TypeAlias, TypeVar, get_type_hints, override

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
    Tool с моделью параметров и зависимостями из реестра.

    Хранит ссылку на оригинальную функцию для извлечения кода.
    """

    def __init__(
        self,
        func: ToolFunction | None,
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
        self._func: ToolFunction | None = func
        self._declaration: object = object()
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

    @classmethod
    def declare(
        cls,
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
    ) -> Callable[[F], Self]:
        """Declare an action with one argument schema for the UI, SDK and graph."""
        def decorator(func: F) -> Self:
            action = cls(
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
            action.listed_in_platform_tool_docs = listed_in_platform_tool_docs
            return action

        return decorator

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

    def validated_arguments(self, args: ToolArguments) -> JsonObject:
        if self.parameters_model is None:
            raise RuntimeError(f"Tool '{self.name}' requires parameters_model")
        validated = self.parameters_model.model_validate(self.effective_arguments(args))
        return require_json_object(
            validated.model_dump(mode="json"),
            f"tool.{self.name}.validated_args",
        )

    @override
    async def _run_impl(self, args: ToolArguments, state: "ExecutionState") -> ToolResult:
        return await self._invoke_validated(self.validated_arguments(args), state)

    async def _invoke_validated(self, call_kw: JsonObject, state: ExecutionState) -> ToolResult:
        if self._func is None:
            raise RuntimeError(f"Tool {self.name} has no flow operation")
        sig = inspect.signature(self._func)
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

    def same_declaration(self, other: FunctionTool) -> bool:
        """Only dependency and settings bindings retain the original identity."""
        return self._declaration is other._declaration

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
        bound = copy(self)
        bound._clients = tuple(by_type.values())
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
