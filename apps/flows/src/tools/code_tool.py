"""Функция SDK как инструмент конкретной ноды."""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, override

from apps.flows.src.models.enums import ReactToolRole
from apps.flows.src.runners.remote import FunctionProgram, RemoteSandboxRunner, active_debug
from apps.flows.src.runners.tool_manifest import program_bindings
from apps.flows.src.tools.base import (
    BaseTool,
    Permission,
    ToolArguments,
    ToolParametersSchema,
    ToolResult,
)
from apps.flows.src.tools.json_schema_parameters import validate_tool_args_against_parameters_schema
from core.types import JsonObject, JsonValue, require_json_object, require_json_value

if TYPE_CHECKING:
    from apps.flows.src.state import ExecutionState


class CodeTool(BaseTool):
    """Сохранённая программа и её параметры. Отладка всегда исполняет полный исходник в VM."""

    listed_in_platform_tool_docs: bool = False

    def __init__(
        self,
        tool_id: str,
        code: str,
        *,
        parameters_schema: JsonObject,
        sandbox_runner: RemoteSandboxRunner,
        description: str | None = None,
        permission: Permission = None,
        tags: list[str] | None = None,
        react_role: ReactToolRole = ReactToolRole.STANDARD,
        language: str = "python",
        entrypoint: str | None = None,
        resources: JsonObject | None = None,
        direct: BaseTool | None = None,
        program_id: str | None = None,
        tools: list[JsonValue] | None = None,
        output_schema: JsonObject | None = None,
    ):
        self.name: str = tool_id
        self.direct: BaseTool | None = direct
        self.output_schema: JsonObject | None = output_schema
        if direct is not None:
            self.effects: list[str] = list(direct.effects)
            self.confirmation_floor: str = direct.confirmation_floor
            self.argument_sources: dict[str, str] = dict(direct.argument_sources)
            self.idempotency: str = direct.idempotency
        self._source: str = code
        self.description: str = description or f"Code tool: {tool_id}"
        self.permission: Permission = permission
        self.tags: list[str] = tags or ["misc"]
        self.react_role: ReactToolRole = react_role
        self.program: FunctionProgram = FunctionProgram(
            language=language, code=code, entrypoint=entrypoint, program_id=program_id, bindings=program_bindings(tools),
        )
        self._resources_config: JsonObject = resources or {}
        self._sandbox_runner: RemoteSandboxRunner = sandbox_runner
        self._parameters: ToolParametersSchema

        schema_obj = require_json_object(parameters_schema, f"CodeTool.{tool_id}.parameters_schema")
        if schema_obj.get("type") != "object":
            raise ValueError(f"CodeTool '{tool_id}': parameters_schema must have type object")
        raw_properties = schema_obj.get("properties")
        if not isinstance(raw_properties, dict):
            raise ValueError(
                f"CodeTool '{tool_id}': parameters_schema must contain object properties"
            )
        self._parameters = require_json_object(
            copy.deepcopy(schema_obj),
            f"CodeTool.{tool_id}.parameters_schema",
        )

    def same_program(self, other: BaseTool) -> bool:
        """A skill can share a program, but cannot silently replace a local binding."""
        return (
            isinstance(other, CodeTool) and self.name == other.name
            and self._source == other._source and self.program.language == other.program.language
            and self.program.entrypoint == other.program.entrypoint
            and self.program.bindings == other.program.bindings
            and self._parameters == other._parameters and self._defaults == other._defaults
            and self.permission == other.permission and self.react_role == other.react_role
            and self.tool_exception_as_response == other.tool_exception_as_response
            and self._resources_config == other._resources_config
        )

    @property
    @override
    def operation_name(self) -> str:
        return self.direct.name if self.direct is not None else self.name

    @override
    async def review_targets(self, state: ExecutionState, args: JsonObject) -> JsonObject:
        return await self.direct.review_targets(state, args) if self.direct is not None else {}

    @property
    @override
    def parameters(self) -> ToolParametersSchema:
        """Возвращает параметры."""
        return self._parameters

    @override
    async def _check_permission(self, state: "ExecutionState") -> str | None:
        # Exact SDK forwarders run the operation's own gate through direct.run().
        # An additional ACL on the reference must still be checked here.
        if self.direct is not None and not self.permission and active_debug.get() is None:
            return None
        return await super()._check_permission(state)

    @override
    async def _run_impl(self, args: ToolArguments, state: "ExecutionState") -> ToolResult:
        """Вызывает программу с аргументами текущего шага."""
        if self._resources_config:
            message = (
                f"CodeTool '{self.name}': resources are not injected into sandbox code. "
                + "Use tools.<tool_id>(...) / tools.call('<tool_id>', ...) from the sandbox SDK or a dedicated platform capability."
            )
            raise ValueError(message)
        full_args = self.effective_arguments(args)
        validate_tool_args_against_parameters_schema(
            schema=self._parameters, arguments=dict(full_args)
        )

        if active_debug.get() is not None:
            # Debug publication must never overwrite a production binding.
            program_id = await self._sandbox_runner.bind(
                self._source, state, language=self.program.language, entrypoint=self.program.entrypoint,
                bindings=self.program.bindings,
            )
        elif self.direct is not None:
            # No guest or host execution of Python. The operation retains its own access checks.
            return await self.direct.run(full_args, state)
        else:
            program_id = await self.program.resolve(self._sandbox_runner, state)
        return require_json_value(
            await self._sandbox_runner.execute(
                program_id, full_args, state, language=self.program.language, bindings=self.program.bindings,
            ),
            f"CodeTool.{self.name}.result",
        )

    @override
    def effective_arguments(self, args: ToolArguments) -> ToolArguments:
        """Review and execution must see the same settings and schema defaults."""
        result: JsonObject = dict(super().effective_arguments(args))
        properties = self._parameters.get("properties", {})
        if not isinstance(properties, dict):
            raise ValueError(
                f"CodeTool '{self.name}': parameters_schema.properties must be an object"
            )

        for prop_name, prop_schema in properties.items():
            if not isinstance(prop_schema, dict):
                raise ValueError(
                    f"CodeTool '{self.name}': schema for parameter '{prop_name}' must be an object"
                )
            if prop_name not in result and "default" in prop_schema:
                result[prop_name] = prop_schema["default"]

        return result
