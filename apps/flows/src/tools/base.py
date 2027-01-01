"""
BaseTool - базовый класс для инструментов.

Zero-Guess: все tools принимают ExecutionState вместо Dict.

Permissions:
- Каждый tool может иметь permission (группы с доступом)
- При отсутствии прав возвращается строка агенту (не exception)
"""

from __future__ import annotations

import hashlib
import re
from abc import ABC, abstractmethod
from collections.abc import Awaitable
from copy import copy
from typing import TYPE_CHECKING, Self, TypeAlias, override

from pydantic import BaseModel

from apps.flows.src.models.enums import ReactToolRole
from apps.flows.src.models.external_api import ExternalAPIConfig, HTTPMethod
from apps.flows.src.runtime.exceptions import FlowInterrupt
from apps.flows.src.services.external_api_client import ExternalAPIClient
from apps.flows.src.state import parse_interrupt_body_from_external_dict
from apps.flows.src.tools.authz_gate import check_tool_permission
from apps.flows.src.tools.json_schema_parameters import pydantic_model_to_parameters_schema
from apps.flows.src.tools.provider_schema import compile_openai_strict_parameters
from core.logging import get_logger
from core.types import JsonObject, JsonValue, require_json_object, require_json_value


def tool_sdk_method_name(tool_id: str) -> str:
    """Один идентификатор метода в манифесте и примерах вызова SDK."""
    name = "".join(ch if ch.isalnum() else "_" for ch in tool_id).strip("_")
    if not name:
        return "tool"
    if name[0].isdigit() or name in {"call", "then"}:
        return f"tool_{name}"
    return name


def sanitize_tool_name(name: str) -> str:
    """
    Санитизирует имя tool для совместимости с OpenAI API.

    OpenAI требует pattern: ^[a-zA-Z0-9_-]+$
    """
    sanitized = re.sub(r"[^a-zA-Z0-9_-]", "_", name)
    sanitized = re.sub(r"_+", "_", sanitized)
    sanitized = sanitized.strip("_-")

    if not sanitized:
        sanitized = f"tool_{hashlib.md5(name.encode()).hexdigest()[:8]}"

    return sanitized


if TYPE_CHECKING:
    from apps.flows.src.state import ExecutionState

logger = get_logger(__name__)

# Тип для permission: строка или список строк
Permission = str | list[str] | None
ToolArguments: TypeAlias = JsonObject
ToolResult: TypeAlias = JsonValue
ToolFunctionResult: TypeAlias = ToolResult | Awaitable[ToolResult]
ToolParametersSchema: TypeAlias = JsonObject
OpenAIToolSchema: TypeAlias = JsonObject


class BaseTool(ABC):
    """
    Базовый класс для всех инструментов.

    Определение параметров:
        - parameters_model: Pydantic модель для автогенерации JSON Schema
        - parameters: JSON Schema для ручного задания схемы в наследниках

    Permissions:
        - permission: группы с доступом к tool
        - При отсутствии прав возвращается строка агенту

        listed_in_platform_tool_docs:
        Участвует ли класс в разделе platform tools у /code/documentation
        (процессный ToolRegistry после register_builtin_tools).
    """

    listed_in_platform_tool_docs: bool = True

    tool_exception_as_response: bool = True
    name: str = "base_tool"
    description: str = "Базовый инструмент"
    parameters_model: type[BaseModel] | None = None
    permission: Permission = None
    tags: list[str] = []  # Группы/категории: misc, math, docs, api, validation
    react_role: ReactToolRole = ReactToolRole.STANDARD
    is_nested_flow_tool: bool = False
    output_schema: JsonObject | None = None
    effects: list[str] = []
    confirmation_floor: str = "none"
    idempotency: str = "none"
    argument_sources: dict[str, str] = {}

    async def review_targets(self, state: "ExecutionState", args: JsonObject) -> JsonObject:
        """Only tools with authoritative metadata can resolve labels for a confirmation."""
        _ = state, args
        return {}

    _defaults: JsonObject = {}
    _conditions: JsonObject = {}

    @property
    def operation_name(self) -> str:
        """Policy checks use the actual SDK operation, independently of the LLM alias."""
        return self.name

    @property
    def has_bound_settings(self) -> bool:
        return bool(self._defaults)

    def with_defaults(self, params: JsonObject) -> Self:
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

    @property
    def input_schema(self) -> JsonObject:
        """Keep the owner's full schema. Only the LLM projection strips titles."""
        if self.parameters_model is None:
            return self.parameters
        return require_json_object(self.parameters_model.model_json_schema(), self.name)

    @property
    def result_schema(self) -> JsonObject:
        """Unconstrained JSON for operations that have no typed output yet."""
        if self.output_schema is None:
            return {"description": "JSON result with no declared shape."}
        if not self.output_schema:
            raise ValueError(f"Empty tool output schema: {self.name}")
        return self.output_schema

    def get_tags(self) -> list[str]:
        """Возвращает теги/группы тула."""
        return self.tags if self.tags else ["misc"]

    @property
    def parameters(self) -> ToolParametersSchema:
        """Генерирует JSON Schema из parameters_model или возвращает пустой объект."""
        if self.parameters_model:
            return pydantic_model_to_parameters_schema(self.parameters_model)
        return {"type": "object", "properties": {}, "required": []}

    async def _check_permission(self, state: "ExecutionState") -> str | None:
        """
        Проверяет permission на tool через OpenFGA (group membership / company).

        Аргументы:
            state: ExecutionState агента с информацией о пользователе

        Возвращает:
            None если есть доступ, иначе сообщение об ошибке для агента
        """
        return await check_tool_permission(
            self.permission,
            state.user_id,
            self.name,
        )

    async def run(self, args: ToolArguments, state: "ExecutionState") -> ToolResult:
        """
        Единственная точка входа для выполнения tool.

        Не переопределять: реализуйте только _run_impl.
        run всегда вызывает _check_before_run, затем _run_impl.

        Аргументы:
            args: Аргументы вызова
            state: ExecutionState агента

        Возвращает:
            Результат выполнения
        """
        check_result = await self._check_before_run(args, state)
        if check_result is not None:
            return check_result

        return require_json_value(
            await self._run_impl(args, state),
            f"tool.{self.name}.result",
        )

    async def _check_before_run(
        self, args: ToolArguments, state: "ExecutionState"
    ) -> ToolResult | None:
        """
        Проверки перед выполнением: permissions.

        Возвращает:
            Результат если нужно вернуть permission error, None если продолжить
        """
        _ = args
        permission_error = await self._check_permission(state)
        if permission_error:
            logger.warning("flows.tool.permission_denied", tool_name=self.name)
            return permission_error

        return None

    @abstractmethod
    async def _run_impl(self, args: ToolArguments, state: "ExecutionState") -> ToolResult:
        """
        Реальное выполнение инструмента.

        Наследники реализуют логику тула здесь.

        Аргументы:
            args: Аргументы вызова
            state: ExecutionState агента

        Возвращает:
            Результат выполнения
        """
        pass

    def to_openai_schema(self) -> OpenAIToolSchema:
        """
        Возвращает схему инструмента для OpenAI.

        Возвращает:
            схема tool OpenAI
        """
        schema: OpenAIToolSchema = {
            "type": "function",
            "function": {
                "name": sanitize_tool_name(self.name),
                "description": self.description,
                "parameters": compile_openai_strict_parameters(self.parameters),
                "strict": True,
            },
        }
        return schema

    @override
    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(name={self.name})"


class ExternalAPITool(BaseTool):
    """
    Инструмент для вызова внешнего HTTP API.

    Используется в основном в тестах; конфиг узла задаёт URL, headers, body_template (@state:, @var:).
    Схема аргументов для LLM — через canonical parameters_schema.
    """

    def __init__(
        self,
        api_id: str,
        url: str,
        method: str = "POST",
        title: str | None = None,
        description: str | None = None,
        headers: dict[str, str] | None = None,
        body_template: str = "{}",
        timeout: float = 30.0,
        response_mapping: dict[str, str] | None = None,
        permission: Permission = None,
        tags: list[str] | None = None,
        react_role: ReactToolRole = ReactToolRole.STANDARD,
        *,
        parameters_schema: JsonObject,
    ):
        self.api_id: str = api_id
        self.name: str = api_id
        self.description: str = description or f"External API: {api_id}"
        self.permission: Permission = permission
        self.tags: list[str] = tags or ["api"]
        self.react_role: ReactToolRole = react_role
        self._url: str = url
        self._method: str = method
        self._headers: dict[str, str] = headers or {}
        self._body_template: str = body_template
        self._timeout: float = timeout
        self._response_mapping: dict[str, str] = response_mapping or {}
        schema_obj = require_json_object(
            parameters_schema,
            f"ExternalAPITool.{api_id}.parameters_schema",
        )
        if schema_obj.get("type") != "object" or not isinstance(schema_obj.get("properties"), dict):
            raise ValueError(
                f"ExternalAPITool '{api_id}' parameters_schema must be object JSON Schema"
            )
        self._parameters_schema: ToolParametersSchema = schema_obj

    @property
    @override
    def parameters(self) -> ToolParametersSchema:
        """JSON Schema параметров внешнего API tool."""
        return self._parameters_schema

    @override
    async def _run_impl(self, args: ToolArguments, state: "ExecutionState") -> ToolResult:
        """Вызывает внешний API."""
        api_config = ExternalAPIConfig(
            api_id=self.api_id,
            name=self.name,
            description=self.description,
            url=self._url,
            method=HTTPMethod(self._method),
            headers=self._headers,
            body_template=self._body_template,
            timeout=self._timeout,
        )

        variables = state.variables

        client = ExternalAPIClient()
        result = require_json_object(
            await client.call(api_config, args, variables, state),
            f"external_api.{self.api_id}.response",
        )

        if result.get("status") == "waiting_input" and result.get("interrupt"):
            raw = result["interrupt"]
            if not isinstance(raw, dict):
                raise ValueError(
                    f"External API tool: interrupt must be a dict, got {type(raw)}"
                )
            body = parse_interrupt_body_from_external_dict(raw)
            raise FlowInterrupt(body=body)

        if result.get("status") == "error":
            raise ValueError(f"External API error: {result.get('error')}")

        data = result.get("data", {})

        for response_field, output_name in self._response_mapping.items():
            if isinstance(data, dict) and response_field in data:
                return require_json_value(
                    {output_name: data[response_field]},
                    f"external_api.{self.api_id}.mapped_response",
                )

        return require_json_value(data, f"external_api.{self.api_id}.data")
