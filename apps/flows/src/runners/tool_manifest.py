"""Build the guest SDK from the calling program's saved documents."""

import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from functools import cache
from uuid import uuid4

from apps.flows.src.models.tool_reference import ToolReference
from apps.flows.src.tools.base import tool_sdk_method_name
from apps.flows.tools.builtin_specs import builtin_tool_ids
from core.capabilities import CAPABILITY_LANGUAGES, CapabilityDefinition
from core.capabilities.models import CapabilityExecutionContext
from core.capabilities.tokens import issue_execution_token, verify_execution_context
from core.clients.redis_client import RedisClient
from core.types import JsonObject, JsonValue, parse_json_object, require_json_object


def tool_capability_definition(
    *,
    tool_id: str,
    title: str | None,
    description: str | None,
    input_schema: JsonObject,
    tags: list[str],
    output_schema: JsonObject,
) -> CapabilityDefinition:
    return CapabilityDefinition(
        name=f"tools.{tool_id}",
        title=title or tool_id,
        description=description or f"Platform tool {tool_id}",
        input_schema=input_schema,
        output_schema=output_schema,
        languages=list(CAPABILITY_LANGUAGES),
        tags=["tools", *tags],
        sdk_namespace="tools",
        sdk_method=tool_sdk_method_name(tool_id),
    )


@cache
def _reserved_methods() -> frozenset[str]:
    return frozenset(tool_sdk_method_name(name) for name in builtin_tool_ids())


def program_bindings(raw: JsonValue, *, path: tuple[str, ...] = ()) -> dict[str, JsonObject]:
    """Only explicit, complete child programs are addressable. Never trust a client pin."""
    if raw is None or raw == []:
        return {}
    if not isinstance(raw, list) or len(raw) > 100 or len(path) >= 8:
        raise ValueError(f"Invalid program dependencies at {path!r} (limit 100 per program, depth 8)")
    result: dict[str, JsonObject] = {}
    reserved = _reserved_methods()
    methods: set[str] = set()
    for entry in raw:
        item = require_json_object(entry, "tool dependency")
        name = item.get("tool_id")
        if not isinstance(name, str) or not name.strip() or name != name.strip() or name == "call":
            raise ValueError(f"Reserved or invalid dependency {name!r} at {path!r}")
        if name in path:
            raise ValueError(f"Cyclic program dependency: {' -> '.join((*path, name))}")
        method = tool_sdk_method_name(name)
        if method in reserved:
            raise ValueError(f"Reserved SDK method {method!r} at {path!r}")
        if name in result or method in methods:
            raise ValueError(f"Duplicate dependency {name!r} at {path!r}")
        methods.add(method)
        ref = ToolReference.model_validate(item)
        if not ref.code or not ref.code.strip() or ref.code_mode.value != "inline_code":
            raise ValueError(f"Missing dependency program {name!r} at {path!r}")
        _ = ref.effective_parameters_schema()
        document = ref.document()
        if ref.tools:
            nested = program_bindings(ref.tools, path=(*path, name))
            document["tools"] = list(nested.values())
        result[name] = document
    if not path and len(json.dumps(result, ensure_ascii=False).encode()) > 2 * 1024 * 1024:
        raise ValueError("Program dependencies exceed 2 MiB")
    return result


def program_capabilities(bindings: dict[str, JsonObject]) -> list[CapabilityDefinition]:
    definitions: list[CapabilityDefinition] = []
    for document in bindings.values():
        tool = ToolReference.model_validate(document)
        definitions.append(tool_capability_definition(
            tool_id=tool.tool_id, title=tool.title or tool.name, description=tool.description,
            input_schema=tool.effective_parameters_schema(), output_schema=tool.output_schema or {},
            tags=tool.tags or ["misc"],
        ))
    return definitions


def _scope_key(company: str, scope: str) -> str:
    return f"sandbox:program-tools:{company}:{scope}"


@asynccontextmanager
async def program_scope(
    redis: RedisClient, context: CapabilityExecutionContext, bindings: dict[str, JsonObject] | None,
    ttl: int,
) -> AsyncGenerator[CapabilityExecutionContext]:
    """Send only a signed handle through Sandbox. Preserve parent identity, grants and deadline."""
    claims = verify_execution_context(context)
    if not bindings and claims.tool_scope is None:
        yield context
        return
    scope = uuid4().hex if bindings else None
    token = issue_execution_token(claims.model_copy(update={"tool_scope": scope}))
    scoped = context.model_copy(update={"execution_token": token})
    if scope is None:
        yield scoped
        return
    key = _scope_key(claims.company_id, scope)
    if not await redis.set_nx(key, json.dumps(bindings, ensure_ascii=False), ttl):
        raise RuntimeError("Program invocation scope already in use")
    try:
        yield scoped
    finally:
        _ = await redis.delete(key)


async def scoped_program(redis: RedisClient, company: str, scope: str | None, name: str) -> JsonObject:
    data = await redis.get(_scope_key(company, scope)) if scope else None
    if data is None:
        raise ValueError("No active program scope")
    programs = parse_json_object(data, "program scope")
    if name not in programs:
        raise ValueError(f"Undeclared tool {name!r}")
    return require_json_object(programs[name], "declared tool")
