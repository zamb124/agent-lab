"""Типизированное объявление исполняемой операции и её схемы."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass
from functools import partial
from hashlib import sha256

from pydantic import BaseModel

from core.capabilities import CAPABILITY_LANGUAGES, CapabilityCallRequest, CapabilityDefinition
from core.capabilities.models import ReadRoute
from core.capabilities.operations import CapabilityHandler
from core.context.capability import capability_context
from core.types import JsonObject, JsonValue, require_json_object


def contract_fingerprint(
    definition: CapabilityDefinition, owner: str, target: str | None, effects: tuple[str, ...]
) -> str:
    """Bind consent to the operation, destination and schemas, independent of help copy."""
    contract = definition.model_dump(mode="json", exclude={"title", "description", "tags"})
    snapshot = json.dumps(
        [owner, target, effects, contract], sort_keys=True, separators=(",", ":")
    )
    return sha256(snapshot.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class AccessTarget:
    field: str
    normalize: Callable[[str], str] = str.strip
    # При ограничении подключения одним объектом нельзя расширить поиск параметром метода.
    scoped_fields: tuple[tuple[str, str], ...] = ()
    label_key: str | None = None
    partition_field: str | None = None

    def scope(self, value: str) -> dict[str, str]:
        if self.partition_field is None:
            return {self.field: self.parse(value)}
        first, _, second = value.partition("/")
        return {self.field: self.parse(first), self.partition_field: self.parse(second)}

    def parse(self, raw: str) -> str:
        value = self.normalize(raw)
        if not 1 <= len(value) <= 256 or not value.replace("_", "").replace("-", "").isalnum():
            raise ValueError("Invalid object identifier")
        return value


@dataclass(frozen=True, slots=True)
class ConnectedMethod:
    definition: CapabilityDefinition
    call: Callable[[JsonObject], Awaitable[JsonValue]]
    target: AccessTarget | None
    effects: tuple[str, ...] = ("read",)
    api_key_scope: str | None = None

    def restricted(self, value: str) -> ConnectedMethod | None:
        """Bind a copy, never the shared definition. Discovery cannot widen a grant."""
        target = self.target
        if target is None:
            return None
        schema = self.definition.input_schema
        properties = require_json_object(schema.get("properties"), self.definition.name)
        if target.field not in properties:
            return None
        fixed = {key: item for key, item in target.scoped_fields if key in properties}
        scope = target.scope(value)
        # An absent optional ID can mean "browse the root". Never reinterpret that request.
        # Only reads with mandatory targets may infer them. Proposals name their destination.
        required = schema.get("required", [])
        if not isinstance(required, list):
            raise ValueError("Invalid required fields in connected method")
        bound_read = self.effects == ("read",) and all(key in required for key in scope)
        fields = dict(properties)
        for key, item in {**scope, **fixed}.items():
            field = require_json_object(properties[key], self.definition.name)
            narrowed_field: JsonObject = {**field, "enum": [item]}
            if bound_read or key in fixed:
                narrowed_field["default"] = item
            else:
                _ = narrowed_field.pop("default", None)
            fields[key] = narrowed_field
        narrowed: JsonObject = {**schema, "properties": fields}
        if bound_read:
            narrowed["required"] = [name for name in required if name not in scope and name not in fixed]
        else:
            narrowed["required"] = [*required, *(key for key in scope if key not in required)]

        async def invoke(args: JsonObject) -> JsonValue:
            for key, bound in scope.items():
                requested = args.get(key, bound) if bound_read else args.get(key)
                if not isinstance(requested, str) or target.parse(requested) != bound:
                    raise PermissionError("Object outside grant")
            if any(args.get(key, item) != item for key, item in fixed.items()):
                raise PermissionError("Scope outside grant")
            return await self.call({**args, **fixed, **scope})

        return ConnectedMethod(
            self.definition.model_copy(update={"input_schema": narrowed}),
            invoke,
            target,
            self.effects,
            self.api_key_scope,
        )


@dataclass(frozen=True, slots=True)
class ReviewedMethod:
    definition: CapabilityDefinition
    payload: type[BaseModel]
    describe: Callable[[JsonObject], Awaitable[JsonObject]]
    target: AccessTarget | None
    apply: Callable[[JsonObject, str, JsonObject], Awaitable[JsonObject]]
    effects: tuple[str, ...]
    observe: Callable[[JsonObject], Awaitable[JsonObject]] | None


@dataclass(frozen=True, slots=True)
class DomainMethod[Client]:
    definition: CapabilityDefinition
    payload: type[BaseModel]
    effects: tuple[str, ...]
    confirmation_floor: str
    tool_tags: tuple[str, ...]
    standard_groups: bool
    codegen: bool
    connected: bool
    public_schema: bool
    read_definition: CapabilityDefinition
    read_payload: type[BaseModel] | None
    native: bool
    review_payload: type[BaseModel] | None
    describe: Callable[[Client, JsonObject], Awaitable[JsonObject]] | None
    commit: Callable[[Client, JsonObject, str, JsonObject], Awaitable[JsonObject]] | None
    observe: Callable[[Client, JsonObject], Awaitable[JsonObject]] | None
    call: Callable[[Client, JsonObject], Awaitable[JsonValue]]
    response: type[BaseModel] | None

    async def external_call(self, client: Client, args: JsonObject) -> JsonObject:
        if not self.connected or self.response is None:
            raise ValueError("Missing external response")
        if self.read_payload is not None:
            args = require_json_object(self.read_payload.model_validate(args).model_dump(mode="json"))
        value = await self.call(client, args)
        return require_json_object(
            self.response.model_validate(value).model_dump(mode="json"), self.definition.name
        )


class CapabilityDomain[Client]:
    def __init__(
        self,
        name: str,
        *,
        tags: list[str],
        output: JsonObject | None = None,
        standard_groups: bool = False,
        tool_only: bool = False,
        target: AccessTarget | None = None,
        tool_tags: tuple[str, ...] | None = None,
        api_key_read_scope: str | None = None,
    ) -> None:
        self._api_key_read_scope: str | None = api_key_read_scope
        self.target: AccessTarget | None = target
        self.tool_only: bool = tool_only
        self._standard_groups: bool = standard_groups
        self._tool_tags: tuple[str, ...] = tuple(tags) if tool_tags is None else tool_tags
        self.name: str = name
        self._tags: list[str] = tags
        self._output: JsonObject | None = output
        self._methods: dict[str, DomainMethod[Client]] = {}

    def declare[Payload: BaseModel](
        self,
        method: str,
        title: str,
        description: str,
        payload: type[Payload],
        handler: Callable[[Client, Payload], Awaitable[JsonValue]],
        *,
        tool: bool | str = True,
        effects: tuple[str, ...] = (),
        confirmation_floor: str = "none",
        tool_tags: tuple[str, ...] | None = None,
        codegen: bool = False,
        connected: bool = False,
        public_schema: bool = False,
        read_payload: type[BaseModel] | None = None,
        native: bool = False,
        review_payload: type[Payload] | None = None,
        describe: Callable[[Client, Payload], Awaitable[JsonObject]] | None = None,
        commit: Callable[[Client, Payload, str], Awaitable[JsonObject]] | None = None,
        confirm: Callable[[Payload, JsonObject], Payload] | None = None,
        observe: Callable[[Client, JsonObject], Awaitable[JsonObject]] | None = None,
        response: type[BaseModel] | None = None,
    ) -> None:
        name = f"{self.name}.{method}"
        if not method.isidentifier() or method in self._methods:
            raise ValueError(f"Invalid or duplicate capability: {name}")

        canonical = name.replace(".", "_")
        if tool == canonical:
            raise ValueError(f"Unnecessary tool alias for {name}")
        tool_id = tool if isinstance(tool, str) else canonical if tool else None
        if (self.tool_only or connected) and tool_id != canonical:
            raise ValueError(f"Expected a canonical tool id for {name}")
        if (public_schema or read_payload) and not connected:
            raise ValueError(f"{name}: discovery requires a connected read")
        if native and not connected:
            raise ValueError(f"{name}: native read requires a connected contract")
        if connected and (effects != ("read",) or response is None or confirmation_floor != "none"):
            raise ValueError(f"{name}: connected methods require typed, side-effect-free reads")

        if (review_payload is None) != (commit is None) or (review_payload is None) != (
            describe is None
        ):
            raise ValueError(f"{name}: incomplete review contract")
        if confirm is not None and review_payload is None:
            raise ValueError(f"{name}: confirmation requires review")
        if observe is not None and (review_payload is None or response is None):
            raise ValueError(f"{name}: observation requires a typed reviewed result")
        if review_payload is not None and (
            connected
            or not effects
            or effects == ("read",)
            or confirmation_floor != "preview"
            or tool_id != canonical
            or not issubclass(review_payload, payload)
        ):
            raise ValueError(f"{name}: invalid proposal contract")

        async def describe_review(client: Client, kwargs: JsonObject) -> JsonObject:
            if describe is None or review_payload is None:
                raise ValueError("Missing review description")
            return await describe(client, review_payload.model_validate(kwargs))

        async def apply_review(
            client: Client, kwargs: JsonObject, action_id: str, preview: JsonObject
        ) -> JsonObject:
            if commit is None or review_payload is None:
                raise ValueError("Missing review handler")
            reviewed = review_payload.model_validate(kwargs)
            return await commit(client, confirm(reviewed, preview) if confirm else reviewed, action_id)

        async def call(client: Client, kwargs: JsonObject) -> JsonValue:
            return await handler(client, payload.model_validate(kwargs))

        schema = (
            self._output
            if response is None or read_payload is not None
            else require_json_object(response.model_json_schema(mode="serialization"), name)
        )
        if not schema:
            raise ValueError(f"Missing output schema for {name}")
        definition = CapabilityDefinition(
            name=name,
            title=title,
            description=description,
            input_schema=require_json_object(payload.model_json_schema(), name),
            output_schema=schema,
            languages=list(CAPABILITY_LANGUAGES),
            tags=self._tags,
            sdk_namespace=self.name,
            sdk_method=method,
            tool_id=tool_id,
        )
        read_definition = definition
        if read_payload is not None and response is not None:
            if not read_payload.model_fields.keys() <= payload.model_fields.keys():
                raise ValueError(f"{name}: read projection must narrow the original inputs")
            read_definition = definition.model_copy(update={
                "input_schema": read_payload.model_json_schema(),
                "output_schema": response.model_json_schema(mode="serialization"),
                "description": read_payload.__doc__ or description,
            })
        self._methods[method] = DomainMethod(
            public_schema=public_schema,
            read_payload=read_payload,
            read_definition=read_definition,
            definition=definition,
            payload=payload,
            response=response,
            call=call,
            effects=effects,
            confirmation_floor=confirmation_floor,
            standard_groups=self._standard_groups,
            tool_tags=self._tool_tags if tool_tags is None else tool_tags,
            codegen=codegen,
            connected=connected,
            native=native,
            review_payload=review_payload,
            describe=describe_review if describe is not None else None,
            commit=apply_review if commit is not None else None,
            observe=observe,
        )

    def __iter__(self) -> Iterator[DomainMethod[Client]]:
        return iter(self._methods.values())

    @property
    def names(self) -> frozenset[str]:
        return frozenset(self._methods)

    def __getitem__(self, method: str) -> DomainMethod[Client]:
        return self._methods[method]

    def read_route(self, method: str) -> ReadRoute:
        operation = self._methods[method]
        if not operation.connected:
            raise ValueError("Operation is not a connected read")
        owner = self.name if operation.native else "frontend"
        target = self.target.field if self.target else None
        partition = self.target.partition_field if self.target else None
        binding = f"{target}/{partition}" if partition else target
        return ReadRoute(
            owner=owner, target=target, partition_field=partition,
            fingerprint=contract_fingerprint(operation.read_definition, owner, binding, operation.effects),
        )

    def bind(
        self,
        handlers: dict[str, CapabilityHandler],
        client: Client,
        *,
        connected: dict[str, ConnectedMethod] | None = None,
        reviewed: dict[str, ReviewedMethod] | None = None,
    ) -> None:
        prefix = f"tools.{self.name}_" if self.tool_only else f"{self.name}."

        async def execute(request: CapabilityCallRequest) -> JsonValue:
            operation = self._methods[request.name.removeprefix(prefix)]
            async with capability_context(request.context):
                return await operation.call(client, request.kwargs)

        for operation in self:
            name = operation.definition.name
            target = prefix + name.split(".", 1)[1]
            if target in handlers:
                raise ValueError(f"Duplicate capability handler: {name}")
            if not operation.native:
                handlers[target] = execute
            if operation.review_payload is not None:
                key = operation.definition.require_tool_id()
                if (
                    reviewed is None
                    or key in reviewed
                    or operation.commit is None
                    or operation.describe is None
                ):
                    raise ValueError(f"Invalid reviewed binding: {key}")
                reviewed[key] = ReviewedMethod(
                    operation.definition,
                    operation.review_payload,
                    partial(operation.describe, client),
                    self.target,
                    partial(operation.commit, client),
                    operation.effects,
                    partial(operation.observe, client) if operation.observe is not None else None,
                )
        self.bind_reads(client, connected)

    def bind_reads(self, client: Client, connected: dict[str, ConnectedMethod] | None) -> None:
        for operation in self:
            if operation.connected:
                key = operation.definition.require_tool_id()
                if connected is None or key in connected or key == "linnex_help":
                    raise ValueError(f"Invalid external binding: {key}")
                connected[key] = ConnectedMethod(
                    operation.read_definition, partial(operation.external_call, client), self.target,
                    api_key_scope=self._api_key_read_scope,
                )
