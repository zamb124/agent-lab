"""Capability registry — единственный trusted каталог platform capabilities."""

from __future__ import annotations

import asyncio
import base64
import fnmatch
import json
import re
import uuid
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from math import log
from typing import Literal

from a2a.types import Message, Part, Role
from pydantic import BaseModel

from apps.sandbox.capability.services.crm_capabilities import (
    CRM_CAPABILITY_SPECS,
    crm_capability_definitions,
    invoke_crm_client,
)
from apps.sandbox.capability.services.db_capabilities import (
    DB_CAPABILITY_SPECS,
    db_capability_definitions,
    invoke_db_client,
)
from apps.sandbox.capability.services.documents_capabilities import (
    DOCUMENTS_CAPABILITY_SPECS,
    documents_capability_definitions,
    invoke_documents_client,
)
from apps.sandbox.capability.services.execution_budget import ExecutionBudget
from apps.sandbox.capability.services.invoke_helpers import (
    invoke_llm_complete,
    invoke_text_format_markdown,
    invoke_text_summarize,
)
from apps.sandbox.capability.services.rag_capabilities import (
    RAG_CAPABILITY_SPECS,
    invoke_rag_client,
    rag_capability_definitions,
)
from apps.sandbox.capability.services.sandbox_codegen import invoke_sandbox_codegen
from apps.sandbox.capability.services.sync_capabilities import (
    SYNC_CAPABILITY_SPECS,
    invoke_sync_client,
    sync_capability_definitions,
)
from apps.sandbox.capability.services.tables_capabilities import (
    TABLES_CAPABILITY_SPECS,
    invoke_tables_client,
    tables_capability_definitions,
)
from apps.sandbox.capability.services.wiki_capabilities import (
    WIKI_CAPABILITY_SPECS,
    invoke_wiki_client,
    wiki_capability_definitions,
)
from apps.sandbox.capability.services.worktracker_capabilities import (
    WORKTRACKER_CAPABILITY_SPECS,
    invoke_worktracker_client,
    worktracker_capability_definitions,
)
from apps.sandbox.services.code import CodeService
from apps.sandbox.services.sdk import sdk_binding, sdk_member_name
from core.a2a import message_to_json_dict, struct_from_mapping
from core.ai.runtime import LLMRuntime, synthesize_speech_audio, transcribe_audio_bytes
from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from core.billing.service import COST_ORIGIN_PLATFORM, BillingService
from core.billing.speech_usage import record_stt_usage_span, record_tts_usage_span
from core.capabilities import (
    CAPABILITY_LANGUAGES,
    CapabilityCallRequest,
    CapabilityCallResponse,
    CapabilityDefinition,
    CapabilityDocumentation,
    CapabilityInterruptEnvelope,
    CapabilityLanguage,
    CapabilityManifest,
    CapabilityNamespaceDocumentation,
    CapabilitySchemaFieldDocumentation,
    CapabilitySdkMethodDocumentation,
    PlatformEffect,
    PlatformEffectEnvelope,
    PlatformEffectOrigin,
    sandbox_modules_for_language,
    verify_execution_context,
    verify_execution_token,
)
from core.capabilities.cancellation import TaskCancellation
from core.capabilities.codegen import SandboxCodegenCapabilityArgs
from core.capabilities.tokens import assert_capability_allowed, execution_identity_digest
from core.clients.crm_client import CrmClient
from core.clients.datasource_client import DatasourceClient
from core.clients.documents_client import DocumentsClient
from core.clients.image_gen import (
    ImageGenClient,
    ImageGenReference,
    ImageGenSpec,
    ImagesEditArgs,
    ImagesGenerateArgs,
    require_image_gen_enabled,
)
from core.clients.rag_client import RagClient
from core.clients.redis_client import RedisClient
from core.clients.service_client import ServiceClient
from core.clients.speech_override import SpeechOverride, SpeechProviderName, SpeechResponseFormat
from core.clients.speech_provider_catalog import STT_TTS_PROVIDER_IDS, VOICE_RESPONSE_FORMAT_IDS
from core.clients.sync_client import SyncClient
from core.clients.tool_runtime_client import load_tool_manifest
from core.clients.wiki_client import WikiClient
from core.config.models import ImageGenConfig, LLMConfig
from core.context import require_active_company
from core.context.capability import capability_context
from core.data_tables.service import DataTableService
from core.errors.boundary import PlatformAccessDeniedError, PlatformNotFoundError
from core.files.audio_probe import probe_audio_duration_seconds_from_upload
from core.files.comparison import (
    CompareFilesArgs,
    ComparisonAnalysis,
    FileComparisonResult,
    compare_markdown,
    comparison_changes,
    section_moves,
)
from core.files.create_spec import (
    FileCreateSpec,
    FilePostCreate,
    FileSourceKind,
    FileSourceRef,
)
from core.files.docx_template import DocxTemplater
from core.files.file_ref import FileRef, stored_file_ref
from core.files.image_region import (
    LocateImageRegionsArgs,
    MaterializeImageRegionsArgs,
    locate_image_regions,
    materialize_image_regions,
    persist_page_reference,
    photo_source_ids,
)
from core.files.markdown import markdown_parser, markdown_part
from core.files.models import FileRecord
from core.files.object_store.gate import FileGate
from core.files.object_store.policy import (
    authorize_file,
    authorize_file_mutation,
    principal_can_view_file,
)
from core.files.object_store.principals import ExecutionPrincipal
from core.files.operations import (
    MAX_FILE_PARTS,
    CatalogPart,
    CreateFileArgs,
    DocumentPart,
    EditFileArgs,
    FilePart,
    FillTemplateRequest,
    GrepFilesArgs,
    GrepResult,
    MarkdownSearch,
    MarkdownSource,
    ReplaceFileArgs,
    materialize_member,
    read_selection,
)
from core.files.reader import FileReader, FileReadError
from core.files.reader.archive import ArchiveBudget
from core.files.reader.engine import failed_file_result, read_files_to_envelope, resolve_selection
from core.files.reader.markdown import file_uri, selection_from_uri
from core.files.reader.models import (
    ReadFileArgs,
    ReadFileEnvelope,
    ReadFileInput,
    RecognitionOptions,
)
from core.files.reader.service import read_stored_file_by_id
from core.files.registry import default_retention_for_source
from core.files.retention import FileRetentionKind, FileRetentionSpec
from core.files.selection import FileSelection
from core.files.service import FilesService, GeneratedContent
from core.files.writer import ContentMode, FileWriteError, FileWriter, WriteOptions
from core.files.writer.md_parse import image_source, image_tokens
from core.files.writer.service import DOCUMENT_IMAGE_TYPES
from core.http.client import HttpRequestKwargs
from core.http.ssrf import OutboundSsrfError, request_outbound_http
from core.logging import get_logger
from core.text_transforms import TextTransformService
from core.tracing import attributes as tracing_attr
from core.tracing.context import (
    reset_current_trace_context,
    set_current_trace_context,
)
from core.tracing.operation_span import traced_operation
from core.tracing.tracer import get_tracer
from core.types import (
    JsonArray,
    JsonObject,
    JsonValue,
    OtelAttributeValue,
    parse_json_value,
    require_json_object,
    require_json_value,
)
from core.ui_document.document import FlowUISuggestedPrompts
from core.ui_document.protocol import CONVERSATION_SLOT_ID, FlowUINavigate, FlowUIRender


@dataclass(frozen=True)
class _CapabilityResult:
    result: JsonValue
    platform_effects: list[PlatformEffectEnvelope]


CapabilityHandler = Callable[[CapabilityCallRequest], Awaitable[JsonValue | _CapabilityResult]]
MESSAGE_SOURCE_CAPABILITY = "__capability__"
HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD")
LogLevel = Literal["debug", "info", "warning", "error"]
LOG_LEVELS: tuple[LogLevel, ...] = ("debug", "info", "warning", "error")
logger = get_logger(__name__)


def _write_sandbox_log(level: LogLevel, message: str, fields: JsonObject) -> None:
    if level == "debug":
        logger.debug("sandbox.capability.sandbox_log", message=message, **fields)
        return
    if level == "info":
        logger.info("sandbox.capability.sandbox_log", message=message, **fields)
        return
    if level == "warning":
        logger.warning("sandbox.capability.sandbox_log", message=message, **fields)
        return
    logger.error("sandbox.capability.sandbox_log", message=message, **fields)


class _CapabilityInterruptFromTool(Exception):
    def __init__(
        self,
        interrupt: JsonObject,
        platform_effects: list[PlatformEffectEnvelope] | None = None,
    ):
        self.interrupt: JsonObject = interrupt
        self.platform_effects: list[PlatformEffectEnvelope] = (
            [] if platform_effects is None else list(platform_effects)
        )
        super().__init__("Tool capability interrupted")


def _schema_object(properties: JsonObject, required: list[str]) -> JsonObject:
    required_json: list[JsonValue] = list(required)
    schema: JsonObject = {
        "type": "object",
        "properties": properties,
        "required": required_json,
        "additionalProperties": False,
    }
    return schema


def _string_schema(description: str) -> JsonObject:
    return {"type": "string", "description": description}


def _integer_schema(description: str) -> JsonObject:
    return {"type": "integer", "description": description}


def _boolean_schema(description: str) -> JsonObject:
    return {"type": "boolean", "description": description}


def _trace_event_attribute_value(key: str, value: JsonValue) -> OtelAttributeValue:
    if isinstance(value, bool):
        return value
    if isinstance(value, (str, float)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, list):
        if not value:
            empty_values: list[str] = []
            return empty_values
        if all(isinstance(item, bool) for item in value):
            return [item for item in value if isinstance(item, bool)]
        if all(isinstance(item, str) for item in value):
            return [item for item in value if isinstance(item, str)]
        if all(isinstance(item, int) and not isinstance(item, bool) for item in value):
            return [item for item in value if isinstance(item, int) and not isinstance(item, bool)]
        if all(isinstance(item, float) for item in value):
            return [item for item in value if isinstance(item, float)]
    raise ValueError(f"trace.event attributes.{key} must be an OTel AttributeValue")


def _object_schema(description: str) -> JsonObject:
    return {"type": "object", "description": description, "additionalProperties": True}


class _ReadPosition(BaseModel):
    selection: FileSelection
    args: ReadFileArgs
    remaining_archive_bytes: int | None = None


def _position_key(request: CapabilityCallRequest, cursor: str) -> str:
    context = request.context
    scope = json.dumps(
        [context.company_id, context.user_id, context.flow_id, context.session_id, cursor]
    )
    return "files:read:" + sha256(scope.encode()).hexdigest()


def files_read_input_schema() -> JsonObject:
    """ReadFileArgs с выборкой по ID, адресам или курсорам."""
    raw = require_json_object(ReadFileInput.model_json_schema(), "ReadFileArgs.json_schema")
    properties = require_json_object(
        raw.get("properties") if isinstance(raw.get("properties"), dict) else {},
        "ReadFileArgs.properties",
    )
    properties = {key: value for key, value in properties.items() if key != "names"}
    properties["file_ids"] = {
        "type": "array",
        "description": "Список persisted file_id для чтения",
        "items": {"type": "string", "minLength": 1},
        "minItems": 1,
    }
    required: list[str] = []
    required_raw = raw.get("required")
    if isinstance(required_raw, list):
        for item in required_raw:
            if isinstance(item, str) and item != "names" and item not in required:
                required.append(item)
    schema: JsonObject = {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }
    defs = raw.get("$defs")
    if isinstance(defs, dict):
        schema["$defs"] = defs
    return schema


def _files_read_output_schema() -> JsonObject:
    return require_json_object(
        ReadFileEnvelope.model_json_schema(),
        "ReadFileEnvelope.json_schema",
    )


def _array_schema(description: str, items: JsonObject | None = None) -> JsonObject:
    schema: JsonObject = {"type": "array", "description": description, "items": {}}
    if items is not None:
        schema["items"] = items
    return schema


def _json_schema(description: str) -> JsonObject:
    return {"description": description}


_SPEECH_PROVIDERS = STT_TTS_PROVIDER_IDS
_SPEECH_RESPONSE_FORMATS = VOICE_RESPONSE_FORMAT_IDS


def _speech_provider(value: str | None) -> SpeechProviderName | None:
    if value is None:
        return None
    for provider in _SPEECH_PROVIDERS:
        if value == provider:
            return provider
    raise ValueError(f"Unknown speech provider: {value}")


def _speech_response_format(value: str | None) -> SpeechResponseFormat | None:
    if value is None:
        return None
    for response_format in _SPEECH_RESPONSE_FORMATS:
        if value == response_format:
            return response_format
    raise ValueError(f"Unknown speech response format: {value}")


def _supported_languages() -> list[CapabilityLanguage]:
    return list(CAPABILITY_LANGUAGES)


def _json_schema_block(schema: JsonObject) -> str:
    return json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True)


def _schema_required(schema: JsonObject) -> set[str]:
    raw_required = schema.get("required")
    if not isinstance(raw_required, list):
        return set()
    return {item for item in raw_required if isinstance(item, str)}


def _schema_properties(schema: JsonObject) -> dict[str, dict[str, JsonValue]]:
    raw_properties = schema.get("properties")
    if not isinstance(raw_properties, dict):
        return {}
    properties: dict[str, dict[str, JsonValue]] = {}
    for name, raw_schema in raw_properties.items():
        if isinstance(raw_schema, dict):
            properties[name] = raw_schema
    return properties


def _schema_enum_values(schema: dict[str, JsonValue]) -> list[JsonValue] | None:
    raw_enum = schema.get("enum")
    if isinstance(raw_enum, list):
        return raw_enum
    return None


def _schema_type(schema: dict[str, JsonValue]) -> str:
    if "$ref" in schema:
        ref = schema.get("$ref")
        if isinstance(ref, str) and "/" in ref:
            return ref.rsplit("/", 1)[-1]
        return "object"
    if "const" in schema:
        return "literal"
    enum_values = _schema_enum_values(schema)
    if enum_values:
        return "enum"
    raw_any_of = schema.get("anyOf") or schema.get("oneOf")
    if isinstance(raw_any_of, list):
        types: list[str] = []
        for item in raw_any_of:
            if isinstance(item, dict):
                item_type = _schema_type(item)
                if item_type not in types:
                    types.append(item_type)
        return " | ".join(types) if types else "any"
    raw_type = schema.get("type")
    if isinstance(raw_type, list):
        return " | ".join(str(item) for item in raw_type)
    if raw_type == "array":
        raw_items = schema.get("items")
        if isinstance(raw_items, dict):
            return f"array<{_schema_type(raw_items)}>"
        return "array"
    if isinstance(raw_type, str):
        return raw_type
    if schema.get("properties"):
        return "object"
    return "any"


def _schema_description(schema: dict[str, JsonValue]) -> str:
    raw_description = schema.get("description")
    return raw_description.strip() if isinstance(raw_description, str) else ""


def _schema_default(schema: dict[str, JsonValue]) -> tuple[bool, JsonValue]:
    if "default" not in schema:
        return False, None
    return True, schema.get("default")


def _schema_field_docs(schema: JsonObject) -> list[CapabilitySchemaFieldDocumentation]:
    fields: list[CapabilitySchemaFieldDocumentation] = []

    def visit(current_schema: JsonObject, *, prefix: str, required_names: set[str]) -> None:
        for name, prop_schema in _schema_properties(current_schema).items():
            path = f"{prefix}.{name}" if prefix else name
            has_default, default_value = _schema_default(prop_schema)
            fields.append(
                CapabilitySchemaFieldDocumentation(
                    path=path,
                    name=name,
                    type=_schema_type(prop_schema),
                    required=name in required_names,
                    description=_schema_description(prop_schema),
                    has_default=has_default,
                    default_value=default_value,
                    enum_values=_schema_enum_values(prop_schema),
                )
            )
            child_required = _schema_required(prop_schema)
            if _schema_properties(prop_schema):
                visit(prop_schema, prefix=path, required_names=child_required)
                continue
            raw_items = prop_schema.get("items")
            if isinstance(raw_items, dict) and _schema_properties(raw_items):
                visit(raw_items, prefix=f"{path}[]", required_names=_schema_required(raw_items))

    visit(schema, prefix="", required_names=_schema_required(schema))
    return fields


def _format_json_value(value: JsonValue) -> str:
    if value is None:
        return "`null`"
    return f"`{json.dumps(value, ensure_ascii=False, sort_keys=True)}`"


def _fields_table(
    fields: list[CapabilitySchemaFieldDocumentation], *, empty_text: str
) -> list[str]:
    if not fields:
        return [empty_text]
    lines = [
        "| Field | Required | Type | Default | Description |",
        "|---|---:|---|---|---|",
    ]
    for field in fields:
        default_text = _format_json_value(field.default_value) if field.has_default else "—"
        description = field.description.replace("\n", " ").strip()
        if field.enum_values:
            enum_text = ", ".join(_format_json_value(item) for item in field.enum_values)
            description = f"{description} Enum: {enum_text}.".strip()
        lines.append(
            f"| `{field.path}` | {'yes' if field.required else 'no'} | `{field.type}` | {default_text} | {description or '—'} |"
        )
    return lines


_FILES_LIST_DEFAULT_LIMIT = 50
_FILES_LIST_MAX_LIMIT = 100


def _files_query_limit(value: JsonValue) -> int:
    if value is None:
        return _FILES_LIST_DEFAULT_LIMIT
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("limit must be an integer")
    if value < 1 or value > _FILES_LIST_MAX_LIMIT:
        raise ValueError("limit must be between 1 and 100")
    return value


def _glob_literal(pattern: str) -> str:
    if "[" in pattern:
        return ""
    best = ""
    current: list[str] = []
    for char in pattern:
        if char in "*?":
            if len(current) > len(best):
                best = "".join(current)
            current = []
            continue
        current.append(char)
    if len(current) > len(best):
        best = "".join(current)
    return best


def _optional_string(value: JsonValue, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be string")
    stripped = value.strip()
    return stripped if stripped else None


def _required_string(value: JsonValue, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise TypeError(f"{name} must be non-empty string")
    return value.strip()


def _optional_int(value: JsonValue, name: str) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int):
        raise TypeError(f"{name} must be integer")
    return value


def _optional_object(value: JsonValue, name: str) -> JsonObject | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise TypeError(f"{name} must be object")
    return dict(value)


def _optional_array(value: JsonValue, name: str) -> list[JsonValue] | None:
    if value is None:
        return None
    if not isinstance(value, list):
        raise TypeError(f"{name} must be array")
    return list(value)


def _http_headers(headers: JsonObject) -> dict[str, str]:
    encoded: dict[str, str] = {}
    for key, value in headers.items():
        if not isinstance(value, str | int | float | bool):
            raise TypeError("headers values must be strings, numbers or booleans")
        encoded[key] = str(value)
    return encoded


def _http_query_params(params: JsonObject) -> dict[str, str]:
    encoded: dict[str, str] = {}
    for key, value in params.items():
        if not isinstance(value, str | int | float | bool):
            raise TypeError("params values must be strings, numbers or booleans")
        encoded[key] = str(value)
    return encoded


def _session_output_spec(
    request: CapabilityCallRequest, *, inputs: tuple[FileSelection, ...] = (), delivery_id: str | None = None
) -> FileCreateSpec:
    """Generated documents belong to the originating session. Keep durable output permanent."""
    return FileCreateSpec(
        source_kind=FileSourceKind.FLOW_SESSION,
        source_ref=FileSourceRef(
            flow_id=request.context.flow_id, session_id=request.context.session_id, delivery_id=delivery_id,
        ),
        retention=FileRetentionSpec(kind=FileRetentionKind.PERMANENT),
        metadata={
            "inputs": [
                require_json_object(item.model_dump(mode="json"), "source") for item in inputs
            ]
        } if inputs else None,
    )


def _get_nested(data: JsonObject, path: str, default: JsonValue = None) -> JsonValue:
    current: JsonValue = data
    for key in path.split("."):
        if isinstance(current, dict):
            current = current.get(key)
        else:
            return default
        if current is None:
            return default
    return current


def _set_nested(data: JsonObject, path: str, value: JsonValue) -> None:
    keys = [key for key in path.split(".") if key]
    if not keys:
        raise ValueError("path must be non-empty")
    current: JsonObject = data
    for key in keys[:-1]:
        next_value = current.get(key)
        if not isinstance(next_value, dict):
            next_object: JsonObject = {}
            current[key] = next_object
            current = next_object
            continue
        current = next_value
    current[keys[-1]] = value


def _deep_merge(base: JsonObject, updates: JsonObject) -> JsonObject:
    merged: JsonObject = dict(base)
    for key, value in updates.items():
        existing = merged.get(key)
        if isinstance(existing, dict) and isinstance(value, dict):
            merged[key] = _deep_merge(existing, value)
        else:
            merged[key] = value
    return merged


def _find_file(files: list[JsonValue], original_name: str | None) -> JsonValue:
    candidates = [item for item in files if isinstance(item, dict)]
    if not candidates:
        return None
    if original_name is None:
        return candidates[-1]
    for item in candidates:
        if item.get("original_name") == original_name:
            return item
    name_lower = original_name.lower()
    for item in candidates:
        candidate_name = str(item.get("original_name") or "").lower()
        if name_lower in candidate_name:
            return item
    return None


def _message_dict(*, role: Role, content: str, task_id: str | None) -> JsonObject:
    message = Message(
        message_id=str(uuid.uuid4()),
        role=role,
        parts=[Part(text=content)],
        task_id=task_id,
    )
    message.metadata.CopyFrom(struct_from_mapping({"node_id": MESSAGE_SOURCE_CAPABILITY}))
    return require_json_object(message_to_json_dict(message), "capability.message")


def _assert_external_platform_path(path: str) -> None:
    if not path.startswith("/"):
        raise ValueError("path must start with /")
    clean_path = path.split("?", 1)[0].split("#", 1)[0]
    segments = [segment for segment in clean_path.split("/") if segment]
    if ".." in segments or "." in segments:
        raise PermissionError("Path traversal segments are forbidden in platform.request")
    if "internal" in segments:
        raise PermissionError("Internal platform endpoints are forbidden in platform.request")


class CapabilityRegistry:
    """Регистрирует и исполняет platform capabilities."""

    def __init__(
        self,
        *,
        code_service: CodeService,
        service_client: ServiceClient,
        wiki_client: WikiClient,
        crm_client: CrmClient,
        sync_client: SyncClient,
        rag_client: RagClient,
        documents_client: DocumentsClient,
        datasource_client: DatasourceClient,
        data_table_service: DataTableService,
        files_service: FilesService,
        text_transform_service: TextTransformService,
        billing_service: BillingService,
        authz_service: AuthzService,
        redis_client: RedisClient,
        llm_runtime: LLMRuntime,
        llm: LLMConfig,
        image_gen: ImageGenConfig,
    ) -> None:
        self._code_service: CodeService = code_service
        self._service_client: ServiceClient = service_client
        self._wiki_client: WikiClient = wiki_client
        self._crm_client: CrmClient = crm_client
        self._sync_client: SyncClient = sync_client
        self._rag_client: RagClient = rag_client
        self._documents_client: DocumentsClient = documents_client
        self._datasource_client: DatasourceClient = datasource_client
        self._data_table_service: DataTableService = data_table_service
        self._files_service: FilesService = files_service
        self._text_transform_service: TextTransformService = text_transform_service
        self._billing_service: BillingService = billing_service
        self._authz_service: AuthzService = authz_service
        self._redis_client: RedisClient = redis_client
        self._llm_runtime: LLMRuntime = llm_runtime
        self._llm: LLMConfig = llm
        self._image_gen: ImageGenConfig = image_gen
        self._static_definitions: dict[str, CapabilityDefinition] = self._build_static_definitions()
        self._handlers: dict[str, CapabilityHandler] = {
            "files.create": self._files_create,
            "files.replace": self._files_replace,
            "files.edit": self._files_edit,
            "files.delete": self._files_delete,
            "files.list": self._files_list,
            "files.glob": self._files_glob,
            "files.grep": self._files_grep,
            "files.compare": self._files_compare,
            "files.get_bytes": self._files_get_bytes,
            "files.get_metadata": self._files_get_metadata,
            "files.read": self._files_read,
            "files.locate_image_regions": self._files_locate_image_regions,
            "files.materialize_image_regions": self._files_materialize_image_regions,
            "images.generate": self._images_generate,
            "images.edit": self._images_edit,
            "files.fill_docx_template": self._files_fill_docx_template,
            "http.request": self._http_request,
            "llm.complete": self._llm_complete,
            "text.summarize": self._text_summarize,
            "text.format_markdown": self._text_format_markdown,
            "voice.transcribe_audio": self._voice_transcribe_audio,
            "voice.synthesize_speech": self._voice_synthesize_speech,
            "platform.request": self._platform_request,
            "trace.event": self._trace_event,
            "state.get_nested": self._state_get_nested,
            "state.set_nested": self._state_set_nested,
            "state.merge": self._state_merge,
            "state.get_files": self._state_get_files,
            "state.find_file": self._state_find_file,
            "state.get_user": self._state_get_user,
            "state.get_tool_result": self._state_get_tool_result,
            "state.get_messages": self._state_get_messages,
            "state.add_user_message": self._state_add_user_message,
            "state.add_agent_message": self._state_add_agent_message,
            "ui.render": self._ui_render,
            "ui.navigate": self._ui_navigate,
            "state.extract_json": self._state_extract_json,
            "channel.send": self._channel_send,
            "channel.send_with_buttons": self._channel_send_with_buttons,
            "flow.ask_user": self._flow_ask_user,
            "sandbox.codegen": self._sandbox_codegen,
            "tools.call": self._tools_call,
        }
        for method in HTTP_METHODS:
            self._handlers[f"http.{method.lower()}"] = self._make_http_method_handler(method)
        for level in LOG_LEVELS:
            self._handlers[f"log.{level}"] = self._make_log_handler(level)
        for method, _title, _description, _args_model in WIKI_CAPABILITY_SPECS:
            self._handlers[f"wiki.{method}"] = self._make_wiki_handler(method)
        for method, _title, _description, _args_model in DOCUMENTS_CAPABILITY_SPECS:
            self._handlers[f"documents.{method}"] = self._make_documents_handler(method)
        for method, _title, _description, _args_model in CRM_CAPABILITY_SPECS:
            self._handlers[f"crm.{method}"] = self._make_crm_handler(method)
        for method, _title, _description, _args_model in SYNC_CAPABILITY_SPECS:
            self._handlers[f"sync.{method}"] = self._make_sync_handler(method)
        for method, _title, _description, _args_model in RAG_CAPABILITY_SPECS:
            self._handlers[f"rag.{method}"] = self._make_rag_handler(method)
        for method, _title, _description, _args_model in WORKTRACKER_CAPABILITY_SPECS:
            self._handlers[f"worktracker.{method}"] = self._make_worktracker_handler(method)
        for method, _title, _description, _args_model in TABLES_CAPABILITY_SPECS:
            self._handlers[f"tables.{method}"] = self._make_tables_handler(method)
        for method, _title, _description, _args_model in DB_CAPABILITY_SPECS:
            self._handlers[f"db.{method}"] = self._make_db_handler(method)
        definition_names = set(self._static_definitions)
        handler_names = set(self._handlers)
        if not definition_names.issubset(handler_names):
            missing_handlers = sorted(definition_names - handler_names)
            message = f"Capability registry mismatch: missing_handlers={missing_handlers}"
            raise ValueError(message)

    async def manifest(self, *, names: frozenset[str] | None = None) -> CapabilityManifest:
        """Only an omitted selection means the full catalog. Enforce it again after transport."""
        definitions = {
            name: item for name, item in self._static_definitions.items() if names is None or name in names
        }
        tools = await load_tool_manifest(
            self._service_client, names=names, timeout=30.0, retry_delays=(0.2, 0.5, 1.0),
        )
        definitions.update({item.name: item for item in tools.capabilities})
        return CapabilityManifest(
            version="capabilities.v1",
            capabilities=[definitions[name] for name in sorted(definitions)],
        )

    async def documentation(
        self, *, language: CapabilityLanguage | None = None
    ) -> CapabilityDocumentation:
        manifest = await self.manifest()
        language_note = "all languages" if language is None else language
        method_docs = self._sdk_method_docs(manifest, language=language)
        namespace_docs = self._namespace_docs(method_docs, language=language)
        lines = [
            "# Capability API",
            "",
            f"Version: `{manifest.version}`",
            f"Language: `{language_note}`",
            "",
            "User code calls platform SDK namespaces generated from the same manifest: "
            + ", ".join(f"`{namespace.name}`" for namespace in namespace_docs) + ".",
            "The structured `capabilities` and `namespaces` fields in this response are the backend source for editor autocomplete.",
            "If `entrypoint` is omitted, the runner executes the first function declared in the source. "
            + "Node/tool configs may set any valid language function name via `entrypoint`.",
            "State access: Python and JS use attribute style (`state.session_id`, `state.my_field = value`; "
            + '`state["key"]` and `state.get(...)` also work on the same object); Go and C# use map access '
            + '`state["key"]`. Reading a missing field in Python raises `AttributeError`.',
        ]
        if language is not None:
            lines.extend(self._imports_markdown(language))
            lines.extend(["", "Entry point:", "", *self._entrypoint_block(language)])
        if namespace_docs:
            lines.extend(["", "## SDK namespaces", ""])
            for namespace in namespace_docs:
                methods = ", ".join(f"`{method}`" for method in namespace.methods)
                lines.append(f"- `{namespace.name}` ({namespace.type}): {methods}")
        by_name = {cap.name: cap for cap in manifest.capabilities}
        for method_doc in method_docs:
            capability = by_name[method_doc.capability_name]
            lines.extend(
                self._capability_markdown_section(capability, method_doc, language=language)
            )
        return CapabilityDocumentation(
            version=manifest.version,
            markdown="\n".join(lines),
            language=language,
            namespaces=namespace_docs,
            capabilities=method_docs,
        )

    def _sdk_method_docs(
        self,
        manifest: CapabilityManifest,
        *,
        language: CapabilityLanguage | None,
    ) -> list[CapabilitySdkMethodDocumentation]:
        docs: list[CapabilitySdkMethodDocumentation] = []
        for capability in manifest.capabilities:
            if language is not None and language not in capability.languages:
                continue
            effective_language = language or "python"
            docs.append(self._sdk_method_doc(capability, language=effective_language))
        return docs

    def _namespace_docs(
        self,
        method_docs: list[CapabilitySdkMethodDocumentation],
        *,
        language: CapabilityLanguage | None,
    ) -> list[CapabilityNamespaceDocumentation]:
        grouped: dict[str, list[CapabilitySdkMethodDocumentation]] = {}
        for doc in method_docs:
            grouped.setdefault(doc.namespace, []).append(doc)
        namespace_type = self._namespace_type(language or "python")
        namespaces: list[CapabilityNamespaceDocumentation] = []
        for namespace, docs in sorted(grouped.items()):
            docs_sorted = sorted(docs, key=lambda item: item.method)
            namespaces.append(
                CapabilityNamespaceDocumentation(
                    name=namespace,
                    type=namespace_type,
                    methods=[item.method for item in docs_sorted],
                    capability_names=[item.capability_name for item in docs_sorted],
                )
            )
        return namespaces

    def _imports_markdown(self, language: CapabilityLanguage) -> list[str]:
        modules = sandbox_modules_for_language(language)
        listed = ", ".join(f"`{name}`" for name in modules)
        lines = ["", "## Imports", "", listed, ""]
        if language == "python":
            lines.extend(
                [
                    "`import wiki` / `import crm` / `import rag` / `import worktracker` / `from files import read` resolve to the same SDK objects as the injected globals.",
                    "HTTP goes through the `http` namespace (`await http.get/post/put/patch/delete/head(url=...)` or `http.request`) with SSRF filtering — `requests`, `httpx`, `httpx2`, and `urllib.request` are rejected.",
                    "`pathlib.Path` supports path math (`.suffix`, `/`); `Path.read_text()` / `open()` are forbidden — platform files go through `files.*`.",
                    '`raise FlowInterrupt(question="...")` is a sandbox builtin; `from apps.flows...` is rejected.',
                    "Playground POST `/flows/api/v1/code/execute` accepts `args`; without it the entrypoint receives `{}`. Graph runs fill `args` from node inputs.",
                ]
            )
            return lines
        if language in {"javascript", "typescript"}:
            lines.extend(
                [
                    "`JSON`, `Date`, `Map`, `Object`, `Array`, `ArrayBuffer`/`Uint8Array`, `Intl` and the other listed builtins are injected into the vm.",
                    "Allowlisted packages: `import lodash from 'lodash'` and `import { parse } from 'csv-parse/sync'`.",
                    "Dynamic `import()`, `require()`, `fetch`, and `process` are forbidden. HTTP goes through the `http` namespace: `await http.get({ url })` and the other methods.",
                ]
            )
            return lines
        if language == "go":
            lines.extend(
                [
                    "Only modules listed above are allowed (the same allowlist as completions).",
                    "`net/http` is forbidden — use `http.Get`.",
                ]
            )
            return lines
        if language == "csharp":
            lines.extend(
                [
                    "`System.Text.Json.JsonSerializer` and `System.Text.RegularExpressions` are allowed.",
                    "`System.IO`, `HttpClient`, `Process`, and `DllImport` are forbidden.",
                ]
            )
            return lines
        raise ValueError(f"Unsupported language: {language}")

    def _namespace_type(self, language: CapabilityLanguage) -> str:
        if language == "go":
            return "generated Go package-level namespace value"
        if language == "csharp":
            return "generated C# static namespace property"
        if language == "python":
            return "generated async namespace object"
        return "generated async namespace proxy"

    def _sdk_method_doc(
        self,
        capability: CapabilityDefinition,
        *,
        language: CapabilityLanguage,
    ) -> CapabilitySdkMethodDocumentation:
        namespace, method = sdk_binding(capability)
        input_fields = _schema_field_docs(capability.input_schema)
        output_fields = _schema_field_docs(capability.output_schema)
        label = f"{namespace}.{self._language_method_name(language, method)}"
        signature = self._signature(language, namespace, method, input_fields)
        insert_text = self._insert_text(language, namespace, method, capability)
        documentation = "\n".join(
            [
                f"### `{label}`",
                "",
                capability.description,
                "",
                f"Capability: `{capability.name}`",
                "",
                "Parameters:",
                "",
                *_fields_table(input_fields, empty_text="No named parameters."),
                "",
                "Returns:",
                "",
                *_fields_table(
                    output_fields, empty_text="Free-form JSON result. See output_schema."
                ),
            ]
        )
        return CapabilitySdkMethodDocumentation(
            capability_name=capability.name,
            namespace=namespace,
            method=self._language_method_name(language, method),
            label=label,
            title=capability.title,
            description=capability.description,
            signature=signature,
            insert_text=insert_text,
            documentation=documentation,
            tags=capability.tags,
            input_schema=capability.input_schema,
            output_schema=capability.output_schema,
            input_fields=input_fields,
            output_fields=output_fields,
        )

    def _language_method_name(self, language: CapabilityLanguage, method: str) -> str:
        if language in {"go", "csharp"}:
            return sdk_member_name(method)
        return method

    def _top_level_fields(
        self,
        fields: list[CapabilitySchemaFieldDocumentation],
    ) -> list[CapabilitySchemaFieldDocumentation]:
        return [field for field in fields if "." not in field.path and "[]" not in field.path]

    def _signature(
        self,
        language: CapabilityLanguage,
        namespace: str,
        method: str,
        fields: list[CapabilitySchemaFieldDocumentation],
    ) -> str:
        method_name = self._language_method_name(language, method)
        top_fields = self._top_level_fields(fields)
        args = ", ".join(
            f"{field.name}{'' if field.required else '?'}: {field.type}" for field in top_fields
        )
        if language == "python":
            return f"await {namespace}.{method_name}({args})"
        if language in {"javascript", "typescript"}:
            return f"await {namespace}.{method_name}({{{args}}})"
        if language == "go":
            return f"{namespace}.{method_name}(map[string]any{{...}}) (any, error)"
        return f"await {namespace}.{method_name}(new Dictionary<string, object?> {{ ... }})"

    def _insert_text(
        self,
        language: CapabilityLanguage,
        namespace: str,
        method: str,
        capability: CapabilityDefinition,
    ) -> str:
        kwargs = self._sample_kwargs(capability, language)
        method_name = self._language_method_name(language, method)
        if language == "python":
            python_kwargs = ", ".join(f"{key}={value}" for key, value in kwargs.items())
            return f"await {namespace}.{method_name}({python_kwargs})"
        if language in {"javascript", "typescript"}:
            js_kwargs = ", ".join(f"{key}: {value}" for key, value in kwargs.items())
            return f"await {namespace}.{method_name}({{{js_kwargs}}})"
        if language == "go":
            go_kwargs = ", ".join(f'"{key}": {value}' for key, value in kwargs.items())
            return f"{namespace}.{method_name}(map[string]any{{{go_kwargs}}})"
        csharp_kwargs = ", ".join(f'["{key}"] = {value}' for key, value in kwargs.items())
        return f"await {namespace}.{method_name}(new Dictionary<string, object?> {{ {csharp_kwargs} }})"

    def _capability_markdown_section(
        self,
        capability: CapabilityDefinition,
        method_doc: CapabilitySdkMethodDocumentation,
        *,
        language: CapabilityLanguage | None,
    ) -> list[str]:
        lines = [
            "",
            f"## `{capability.name}`",
            "",
            capability.description,
            "",
            f"SDK: `{method_doc.label}`",
            "",
            f"Signature: `{method_doc.signature}`",
            "",
            f"Languages: {', '.join(capability.languages)}",
        ]
        if language is not None:
            lines.extend(["", "Usage:", "", *self._usage_block(language, capability)])
        lines.extend(
            [
                "",
                "### Parameters",
                "",
                *_fields_table(method_doc.input_fields, empty_text="No named parameters."),
                "",
                "### Returns",
                "",
                *_fields_table(
                    method_doc.output_fields, empty_text="Free-form JSON result. See output schema."
                ),
                "",
                "<details>",
                "<summary>Input JSON Schema</summary>",
                "",
                "```json",
                _json_schema_block(capability.input_schema),
                "```",
                "",
                "</details>",
                "",
                "<details>",
                "<summary>Output JSON Schema</summary>",
                "",
                "```json",
                _json_schema_block(capability.output_schema),
                "```",
                "",
                "</details>",
            ]
        )
        return lines

    def _entrypoint_block(self, language: CapabilityLanguage) -> list[str]:
        if language == "python":
            return [
                "```python",
                "async def run(args, state):",
                '    result = await tools.calculator(expression="2+2")',
                "    state.calculation = result",
                '    return {"result": result}',
                "```",
            ]
        if language == "go":
            return [
                "```go",
                "package main",
                "",
                "func run(args map[string]any, state map[string]any) (any, error) {",
                '    result, err := tools.Calculator(map[string]any{"expression": "2+2"})',
                "    if err != nil {",
                "        return nil, err",
                "    }",
                '    return map[string]any{"result": result}, nil',
                "}",
                "```",
            ]
        if language == "csharp":
            return [
                "```csharp",
                "using System.Collections.Generic;",
                "using System.Threading.Tasks;",
                "",
                "async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)",
                "{",
                '    var result = await tools.Calculator(new Dictionary<string, object?> { ["expression"] = "2+2" });',
                '    return new Dictionary<string, object?> { ["result"] = result };',
                "}",
                "```",
            ]
        fence = "typescript" if language == "typescript" else "javascript"
        return [
            f"```{fence}",
            "async function run(args, state) {",
            '  const result = await tools.calculator({expression: "2+2"});',
            "  return {result};",
            "}",
            "```",
        ]

    def _usage_block(
        self, language: CapabilityLanguage, capability: CapabilityDefinition
    ) -> list[str]:
        kwargs = self._sample_kwargs(capability, language)
        namespace, method = sdk_binding(capability)
        if language == "python":
            python_kwargs = ", ".join(f"{key}={value}" for key, value in kwargs.items())
            return [
                "```python",
                f"result = await {namespace}.{method}({python_kwargs})",
                "```",
            ]
        if language == "go":
            go_kwargs = ", ".join(f'"{key}": {value}' for key, value in kwargs.items())
            return [
                "```go",
                f"result, err := {namespace}.{sdk_member_name(method)}(map[string]any{{{go_kwargs}}})",
                "```",
            ]
        if language == "csharp":
            csharp_kwargs = ", ".join(f'["{key}"] = {value}' for key, value in kwargs.items())
            return [
                "```csharp",
                f"var result = await {namespace}.{sdk_member_name(method)}(new Dictionary<string, object?> {{ {csharp_kwargs} }});",
                "```",
            ]
        js_kwargs = ", ".join(f"{key}: {value}" for key, value in kwargs.items())
        fence = "typescript" if language == "typescript" else "javascript"
        return [
            f"```{fence}",
            f"const result = await {namespace}.{method}({{{js_kwargs}}});",
            "```",
        ]

    def _sample_kwargs(
        self,
        capability: CapabilityDefinition,
        language: CapabilityLanguage,
    ) -> dict[str, str]:
        properties = capability.input_schema.get("properties")
        required = capability.input_schema.get("required")
        if not isinstance(properties, dict) or not isinstance(required, list):
            return {}
        kwargs: dict[str, str] = {}
        for raw_name in required:
            if not isinstance(raw_name, str):
                continue
            raw_schema = properties.get(raw_name)
            schema = raw_schema if isinstance(raw_schema, dict) else {}
            kwargs[raw_name] = self._sample_literal(schema, language)
        return kwargs

    def _sample_literal(self, schema: dict[str, JsonValue], language: CapabilityLanguage) -> str:
        schema_type = schema.get("type")
        if schema_type == "integer":
            return "1"
        if schema_type == "number":
            return "1.0"
        if schema_type == "boolean":
            return "True" if language == "python" else "true"
        if schema_type == "object":
            if language == "go":
                return "map[string]any{}"
            if language == "csharp":
                return "new Dictionary<string, object?>()"
            return "{}"
        if schema_type == "array":
            if language == "go":
                return "[]any{}"
            if language == "csharp":
                return "new List<object?>()"
            return "[]"
        return '"value"'

    def _execution_file_principal(self, request: CapabilityCallRequest) -> ExecutionPrincipal:
        return ExecutionPrincipal(
            session_id=request.context.session_id,
            company_id=request.context.company_id,
            flow_id=request.context.flow_id,
            user_id=request.context.user_id,
        )

    async def _require_authorized_file(
        self,
        request: CapabilityCallRequest,
        file_id: str,
    ) -> FileRecord:
        record = await FileRecord.get(file_id)
        if record is None:
            user_id = request.context.user_id
            if (
                user_id is not None
                and user_id.strip() != ""
                and not user_id.strip().startswith("flow-ui-share-")
            ):
                await self._authz_service.require_can_view(
                    AuthzObject.company(request.context.company_id),
                    user_id=user_id.strip(),
                )
            raise PlatformNotFoundError(f"File not found: {file_id}")
        await authorize_file(
            record,
            self._execution_file_principal(request),
            self._authz_service,
        )
        return record

    async def call(self, request: CapabilityCallRequest) -> CapabilityCallResponse:
        claims = verify_execution_context(request.context)
        assert_capability_allowed(claims, request.name)
        self._reject_positional_args(request)
        handler = self._handlers.get(request.name)
        if handler is None and request.name.startswith("tools."):
            handler = self._tool_capability_call
        if handler is None:
            raise ValueError(f"Unknown capability: {request.name}")
        budget = await ExecutionBudget.admit(self._redis_client, request, claims)
        # Platform-атрибуты вызова (session/task/flow) — для span и для вложенных
        # операций (files.read, llm.*) через ContextVar; OTEL-родитель — из
        # входящего traceparent (extract в api слое).
        exec_ctx = request.context
        trace_ctx = get_tracer().create_trace_context(
            user_id=exec_ctx.user_id,
            session_agent=exec_ctx.session_id,
            task_id=exec_ctx.task_id,
            context_id=exec_ctx.context_id,
            flow_id=exec_ctx.flow_id,
            branch_id=exec_ctx.branch_id,
            channel=exec_ctx.channel,
        )
        ambient_token = set_current_trace_context(trace_ctx.to_dict())
        try:
            async with traced_operation(
                "sandbox.capability.call",
                event_type="capability.call",
                operation_category="capability",
                resource_type="flow",
                resource_id=exec_ctx.flow_id,
                trace_ctx=trace_ctx,
                extra_attributes={
                    tracing_attr.ATTR_CAPABILITY_NAME: request.name,
                    "platform.flow.branch_id": exec_ctx.branch_id,
                    "platform.flow.session_id": exec_ctx.session_id,
                    "platform.flow.task_id": exec_ctx.task_id,
                    "platform.flow.context_id": exec_ctx.context_id,
                },
            ):
                try:
                    if request.name == "sandbox.codegen":
                        capability_result = await budget.run(lambda: handler(request))
                    else:
                        capability_result = await handler(request)
                except _CapabilityInterruptFromTool as exc:
                    return CapabilityCallResponse(
                        status="interrupt",
                        state=request.state,
                        interrupt=CapabilityInterruptEnvelope.model_validate(exc.interrupt),
                        platform_effects=exc.platform_effects,
                    )
        finally:
            reset_current_trace_context(ambient_token)
        if isinstance(capability_result, _CapabilityResult):
            return CapabilityCallResponse(
                status="ok",
                result=capability_result.result,
                state=request.state,
                platform_effects=capability_result.platform_effects,
            )
        return CapabilityCallResponse(status="ok", result=capability_result, state=request.state)

    async def _tool_capability_call(self, request: CapabilityCallRequest) -> JsonValue:
        tool_id = request.name.removeprefix("tools.")
        if not tool_id:
            raise ValueError("Tool capability name must be tools.<tool_id>")
        forwarded = request.model_copy(
            update={
                "name": "tools.call",
                "kwargs": {
                    "tool_id": tool_id,
                    "arguments": dict(request.kwargs),
                },
            }
        )
        return await self._tools_call(forwarded)

    def _build_static_definitions(self) -> dict[str, CapabilityDefinition]:
        definitions = {
            "files.create": CapabilityDefinition(
                name="files.create",
                title="Create persisted platform file",
                description=(
                    "Создаёт файл в платформенном S3/FileRepository и возвращает file_id/url. "
                    "Режимы raw, markdown, base64 и auto. Для отчёта Excel (.xlsx) можно передать таблицу Markdown."
                ),
                input_schema=require_json_object(CreateFileArgs.model_json_schema(), "create"),
                output_schema=_schema_object(
                    properties={
                        "file_id": _string_schema("ID файла в FileRepository"),
                        "url": _string_schema("Относительный URL скачивания"),
                        "original_name": _string_schema("Оригинальное имя"),
                        "content_type": _string_schema("MIME type"),
                        "file_size": _integer_schema("Размер в байтах"),
                    },
                    required=["file_id", "url", "original_name", "content_type", "file_size"],
                ),
                languages=_supported_languages(),
                tags=["files", "s3", "storage"],
                sdk_namespace="files",
                sdk_method="create",
            ),
            "files.replace": CapabilityDefinition(
                name="files.replace",
                title="Overwrite persisted platform file",
                description=(
                    "Заменяет байты существующего файла в S3, сохраняя file_id. "
                    "Доступ есть только у компании и пользователя запуска."
                ),
                input_schema=require_json_object(ReplaceFileArgs.model_json_schema(), "replace"),
                output_schema=_schema_object(
                    properties={
                        "file_id": _string_schema("Тот же ID файла"),
                        "url": _string_schema("Относительный URL скачивания"),
                        "original_name": _string_schema("Оригинальное имя"),
                        "content_type": _string_schema("MIME type"),
                        "file_size": _integer_schema("Новый размер в байтах"),
                    },
                    required=["file_id", "url", "original_name", "content_type", "file_size"],
                ),
                languages=_supported_languages(),
                tags=["files", "s3", "storage"],
                sdk_namespace="files",
                sdk_method="replace",
            ),
            "files.edit": CapabilityDefinition(
                name="files.edit",
                title="Edit text inside a persisted file",
                description=(
                    "Заменяет точную подстроку в UTF-8 файле и записывает байты обратно в тот же file_id. "
                    "Для одного совпадения из нескольких укажи occurrence и ожидаемую версию."
                ),
                input_schema=require_json_object(EditFileArgs.model_json_schema(), "files.edit"),
                output_schema=_schema_object(
                    properties={
                        "file_id": _string_schema("Тот же ID файла"),
                        "checksum": _string_schema("SHA-256 новой версии"),
                        "replacements": _integer_schema("Сколько вхождений заменено"),
                        "file_size": _integer_schema("Новый размер в байтах"),
                    },
                    required=["file_id", "replacements", "file_size"],
                ),
                languages=_supported_languages(),
                tags=["files", "s3", "storage"],
                sdk_namespace="files",
                sdk_method="edit",
            ),
            "files.delete": CapabilityDefinition(
                name="files.delete",
                title="Delete persisted platform file",
                description=(
                    "Удаляет файл из S3 и реестра. "
                    "Чужая компания и пользователь без доступа к компании файла получают отказ."
                ),
                input_schema=_schema_object(
                    properties={
                        "file_id": _string_schema("ID файла в FileRepository"),
                    },
                    required=["file_id"],
                ),
                output_schema=_schema_object(
                    properties={
                        "file_id": _string_schema("ID удалённого файла"),
                        "deleted": _boolean_schema("Файл удалён"),
                    },
                    required=["file_id", "deleted"],
                ),
                languages=_supported_languages(),
                tags=["files", "s3", "storage"],
                sdk_namespace="files",
                sdk_method="delete",
            ),
            "files.list": CapabilityDefinition(
                name="files.list",
                title="List visible company files",
                description=(
                    "Возвращает живые файлы компании запуска, которые пользователь может читать. "
                    "name — подстрока original_name без учёта регистра. limit от 1 до 100, по умолчанию 50. "
                    "Чужие компании в список не входят."
                ),
                input_schema=_schema_object(
                    properties={
                        "name": _string_schema("Подстрока имени. Пустая строка не фильтрует"),
                        "limit": _integer_schema("Сколько файлов вернуть, от 1 до 100"),
                    },
                    required=[],
                ),
                output_schema=_schema_object(
                    properties={
                        "items": _array_schema(
                            "Файлы, которые пользователь может читать",
                            _schema_object(
                                properties={
                                    "file_id": _string_schema("ID файла"),
                                    "original_name": _string_schema("Имя файла"),
                                    "content_type": _string_schema("MIME type"),
                                    "file_size": _integer_schema("Размер в байтах"),
                                },
                                required=["file_id", "original_name", "content_type", "file_size"],
                            ),
                        ),
                    },
                    required=["items"],
                ),
                languages=_supported_languages(),
                tags=["files", "s3", "storage"],
                sdk_namespace="files",
                sdk_method="list",
            ),
            "files.glob": CapabilityDefinition(
                name="files.glob",
                title="Glob visible company files by name",
                description=(
                    "Как files.list, но pattern — fnmatch по original_name (* и ?). "
                    "Сравнение имени чувствительно к регистру."
                ),
                input_schema=_schema_object(
                    properties={
                        "pattern": _string_schema("Шаблон fnmatch, например notes/*.md"),
                        "limit": _integer_schema("Сколько файлов вернуть, от 1 до 100"),
                    },
                    required=["pattern"],
                ),
                output_schema=_schema_object(
                    properties={
                        "items": _array_schema(
                            "Файлы, которые пользователь может читать",
                            _schema_object(
                                properties={
                                    "file_id": _string_schema("ID файла"),
                                    "original_name": _string_schema("Имя файла"),
                                    "content_type": _string_schema("MIME type"),
                                    "file_size": _integer_schema("Размер в байтах"),
                                },
                                required=["file_id", "original_name", "content_type", "file_size"],
                            ),
                        ),
                    },
                    required=["items"],
                ),
                languages=_supported_languages(),
                tags=["files", "s3", "storage"],
                sdk_namespace="files",
                sdk_method="glob",
            ),
            "files.compare": CapabilityDefinition(
                name="files.compare",
                title="Compare Markdown from two file selections",
                description="Точное сравнение извлечённого Markdown. Отчёт сохраняется в документах сессии.",
                input_schema=require_json_object(CompareFilesArgs.model_json_schema(), "compare"),
                output_schema=require_json_object(FileComparisonResult.model_json_schema(), "compare"),
                languages=_supported_languages(),
                tags=["files"],
                sdk_namespace="files",
                sdk_method="compare",
            ),
            "files.grep": CapabilityDefinition(
                name="files.grep",
                title="Search Markdown in selected files",
                description="Ищет в Markdown выбранных файлов по refs, имени, маске glob или company=true. Укажите pattern строкой или списком.",
                input_schema=require_json_object(GrepFilesArgs.model_json_schema(), "grep"),
                output_schema=require_json_object(GrepResult.model_json_schema(), "grep.result"),
                languages=_supported_languages(),
                tags=["files", "s3", "storage"],
                sdk_namespace="files",
                sdk_method="grep",
            ),
            "files.get_bytes": CapabilityDefinition(
                name="files.get_bytes",
                title="Read persisted file bytes",
                description="Возвращает содержимое persisted-файла как base64 и метаданные FileRepository.",
                input_schema=_schema_object(
                    properties={
                        "file_id": _string_schema("ID файла в FileRepository"),
                    },
                    required=["file_id"],
                ),
                output_schema=_schema_object(
                    properties={
                        "content_base64": _string_schema("Base64 содержимого файла"),
                        "content_type": _string_schema("MIME type файла"),
                        "file_name": _string_schema("Оригинальное имя файла"),
                    },
                    required=["content_base64", "content_type", "file_name"],
                ),
                languages=_supported_languages(),
                tags=["files"],
                sdk_namespace="files",
                sdk_method="get_bytes",
            ),
            "files.get_metadata": CapabilityDefinition(
                name="files.get_metadata",
                title="Get persisted file metadata",
                description="Возвращает metadata persisted-файла из FileRepository без скачивания содержимого.",
                input_schema=_schema_object(
                    properties={
                        "file_id": _string_schema("ID файла в FileRepository"),
                    },
                    required=["file_id"],
                ),
                output_schema=_schema_object(
                    properties={
                        "file_id": _string_schema("ID файла"),
                        "url": _string_schema("Относительный URL скачивания"),
                        "original_name": _string_schema("Оригинальное имя"),
                        "content_type": _string_schema("MIME type"),
                        "file_size": _integer_schema("Размер в байтах"),
                    },
                    required=["file_id", "url", "original_name", "content_type", "file_size"],
                ),
                languages=_supported_languages(),
                tags=["files", "metadata"],
                sdk_namespace="files",
                sdk_method="get_metadata",
            ),
            "files.read": CapabilityDefinition(
                name="files.read",
                title="Read persisted files as ReadFileEnvelope",
                description=(
                    "Читает файл или несколько файлов по file_ids, включая CSV, Excel (.xlsx), PDF и DOCX, через read_files_to_envelope "
                    "(тот же контракт, что tool read_file): forced_lane=vision — страница "
                    "как фото (page_raster + OCR); page_summarizations, "
                    "summarization_schema (forced submit_page_summary), nested_mode, "
                    "budget, max_depth, image_mode, compression, vision_*. Ответ — ReadFileEnvelope "
                    "(files[].results, continuation, nested)."
                ),
                input_schema=files_read_input_schema(),
                output_schema=_files_read_output_schema(),
                languages=_supported_languages(),
                tags=["files", "reader", "documents"],
                sdk_namespace="files",
                sdk_method="read",
            ),
            "files.locate_image_regions": CapabilityDefinition(
                name="files.locate_image_regions",
                title="Locate image regions",
                description=(
                    "Crop dish photos via image edit (ImageGenClient, resolved image_edit model). "
                    "Each item.photo must be {file_id, page} of the source page; photo=null skips. "
                    "Prompt — crop_prompt_template (placeholders {name}, {page}, {ingredients}); "
                    "optional studio_prompt_template is a second edit pass. "
                    "Returns photo={file_id, content_type, already_cropped} and optional bytes_b64. "
                    "Тот же контракт, что tool files_locate_image_regions."
                ),
                input_schema=require_json_object(LocateImageRegionsArgs.model_json_schema(), "files.locate_image_regions"),
                output_schema=_schema_object(
                    properties={
                        "sections": _array_schema(
                            "Секции с photo={file_id, content_type, already_cropped}"
                        ),
                    },
                    required=["sections"],
                ),
                languages=_supported_languages(),
                tags=["files", "images"],
                sdk_namespace="files",
                sdk_method="locate_image_regions",
            ),
            "files.materialize_image_regions": CapabilityDefinition(
                name="files.materialize_image_regions",
                title="Materialize image regions",
                description=(
                    "Crop photo regions from attachments by normalized bbox "
                    "(file_id, page, x0,y0,x1,y1 fractions) into separate ephemeral JPEG files. "
                    "already_cropped photos are kept (optional bytes_b64). "
                    "Returns sections with photo={file_id}; failed crops become photo=null. "
                    "Тот же контракт, что tool files_materialize_image_regions."
                ),
                input_schema=require_json_object(MaterializeImageRegionsArgs.model_json_schema(), "files.materialize_image_regions"),
                output_schema=_schema_object(
                    properties={
                        "sections": _array_schema("Секции с photo={file_id}"),
                    },
                    required=["sections"],
                ),
                languages=_supported_languages(),
                tags=["files", "images"],
                sdk_namespace="files",
                sdk_method="materialize_image_regions",
            ),
            "images.generate": CapabilityDefinition(
                name="images.generate",
                title="Generate images",
                description=(
                    "Generate images from a text prompt via universal image API "
                    "(AICapability.IMAGE_GEN): prompt → file_ids of generated images. "
                    "Geometry/format hints (aspect_ratio, image_size, output_format) are "
                    "validated against the resolved model transport — unsupported parameters "
                    "fail with unsupported_parameter. "
                    "Тот же контракт, что tool images_generate."
                ),
                input_schema=require_json_object(ImagesGenerateArgs.model_json_schema(), "images.generate"),
                output_schema=_schema_object(
                    properties={
                        "files": _array_schema(
                            "Сгенерированные файлы: {file_id, content_type, original_name, bytes_b64?}"
                        ),
                        "text": _string_schema("Сопроводительный текст модели, если был"),
                    },
                    required=["files"],
                ),
                languages=_supported_languages(),
                tags=["images"],
                sdk_namespace="images",
                sdk_method="generate",
            ),
            "images.edit": CapabilityDefinition(
                name="images.edit",
                title="Edit images",
                description=(
                    "Edit images from a prompt plus reference images via "
                    "universal image API (AICapability.IMAGE_EDIT). references[] items are "
                    "{file_id} or {file_id, page} — PDF page is rasterized to an image "
                    "first. crop/mask/instruction edits are prompt-driven (no bbox). "
                    "Returns files[{file_id, content_type, original_name, bytes_b64?}]. "
                    "Тот же контракт, что tool images_edit."
                ),
                input_schema=require_json_object(ImagesEditArgs.model_json_schema(), "images.edit"),
                output_schema=_schema_object(
                    properties={
                        "files": _array_schema(
                            "Результат: {file_id, content_type, original_name, bytes_b64?}"
                        ),
                        "text": _string_schema("Сопроводительный текст модели, если был"),
                    },
                    required=["files"],
                ),
                languages=_supported_languages(),
                tags=["images"],
                sdk_namespace="images",
                sdk_method="edit",
            ),
            "files.fill_docx_template": CapabilityDefinition(
                name="files.fill_docx_template",
                title="Fill .docx template",
                description=(
                    "Заполняет persisted .docx-шаблон (docxtpl, Jinja2-плейсхолдеры) "
                    "данными variables и создаёт заполненный файл. "
                    "Тот же контракт, что tool fill_docx_template."
                ),
                input_schema=require_json_object(FillTemplateRequest.model_json_schema(), "files.fill_docx_template"),
                output_schema=_schema_object(
                    properties={
                        "file_id": _string_schema("ID созданного файла"),
                        "url": _string_schema("Относительный URL скачивания"),
                        "original_name": _string_schema("Оригинальное имя"),
                        "content_type": _string_schema("MIME type"),
                        "file_size": _integer_schema("Размер в байтах"),
                    },
                    required=["file_id", "url", "original_name", "content_type", "file_size"],
                ),
                languages=_supported_languages(),
                tags=["files", "docx", "template"],
                sdk_namespace="files",
                sdk_method="fill_docx_template",
            ),
            "sandbox.codegen": CapabilityDefinition(
                name="sandbox.codegen",
                title="Generate and execute code in Sandbox",
                description=(
                    "Задайте task для генерации функции SDK или code для однократного чистого вычисления "
                    "на run_args без модели и инструментов. После обращения к SDK автоматического повтора нет."
                ),
                input_schema=require_json_object(
                    SandboxCodegenCapabilityArgs.model_json_schema(), "sandbox.codegen.schema"
                ),
                output_schema=_schema_object(
                    properties={
                        "success": _boolean_schema("Код исполнен успешно"),
                        "interrupted": _boolean_schema("Исполнение прервано FlowInterrupt"),
                        "language": _string_schema("Target runtime language"),
                        "result": _json_schema("Результат entrypoint"),
                        "state": _object_schema("Финальный serialized state view"),
                        "interrupt": _object_schema("Прерванный вызов"),
                        "platform_effects": _array_schema(
                            "Эффекты интерфейса", _object_schema("PlatformEffectEnvelope")
                        ),
                        "final_code": _string_schema("Исходник успешной попытки"),
                        "attempts": _integer_schema("Число попыток"),
                        "trace": _array_schema("История попыток", _object_schema("Попытка")),
                    },
                    required=["success", "language", "state", "attempts", "trace"],
                ),
                languages=_supported_languages(),
                tags=["sandbox", "codegen", "llm", "billing"],
                sdk_namespace="sandbox",
                sdk_method="codegen",
            ),
            "http.request": CapabilityDefinition(
                name="http.request",
                title="HTTP request",
                description=(
                    "Выполняет внешний HTTP/HTTPS запрос из Sandbox. "
                    "Для platform services используй tools.<tool_id>/ServiceClient-backed tools, не raw HTTP."
                ),
                input_schema=_schema_object(
                    properties={
                        "method": _string_schema(
                            "HTTP method: GET, POST, PUT, PATCH, DELETE, HEAD"
                        ),
                        "url": _string_schema("Абсолютный http/https URL"),
                        "headers": _object_schema("Опциональные HTTP headers"),
                        "params": _object_schema("Опциональные query parameters"),
                        "json": _object_schema("Опциональное JSON body"),
                        "body": _string_schema("Опциональное string body"),
                        "timeout_seconds": _integer_schema("Timeout in seconds"),
                    },
                    required=["method", "url"],
                ),
                output_schema=_schema_object(
                    properties={
                        "status_code": _integer_schema("HTTP status code"),
                        "headers": _object_schema("Response headers"),
                        "body_text": _string_schema("Response body decoded as text"),
                    },
                    required=["status_code", "headers", "body_text"],
                ),
                languages=_supported_languages(),
                tags=["http", "web"],
                sdk_namespace="http",
                sdk_method="request",
            ),
            "llm.complete": CapabilityDefinition(
                name="llm.complete",
                title="LLM completion",
                description="Свободное LLM-дополнение prompt (+опциональный system) через платформенный routing с billing.",
                input_schema=_schema_object(
                    properties={
                        "prompt": _string_schema("Промпт пользователя"),
                        "system": _string_schema("Опциональная системная инструкция"),
                        "provider": _string_schema("Опциональный LLM provider"),
                        "model": _string_schema("Опциональная модель"),
                        "max_output_tokens": _integer_schema("Лимит выходных токенов"),
                    },
                    required=["prompt"],
                ),
                output_schema=_schema_object(
                    properties={
                        "text": _string_schema("Ответ модели"),
                    },
                    required=["text"],
                ),
                languages=_supported_languages(),
                tags=["llm", "text", "billing", "popular"],
                sdk_namespace="llm",
                sdk_method="complete",
            ),
            "text.summarize": CapabilityDefinition(
                name="text.summarize",
                title="Summarize text",
                description="Суммаризирует текст через платформенный LLM routing с billing.",
                input_schema=_schema_object(
                    properties={
                        "text": _string_schema("Текст для суммаризации"),
                        "instruction": _string_schema("Опциональная инструкция"),
                        "provider": _string_schema("Опциональный LLM provider"),
                        "model": _string_schema("Опциональная модель"),
                        "max_output_tokens": _integer_schema("Лимит выходных токенов"),
                    },
                    required=["text"],
                ),
                output_schema=_schema_object(
                    properties={
                        "summary": _string_schema("Суммаризация"),
                    },
                    required=["summary"],
                ),
                languages=_supported_languages(),
                tags=["text", "llm", "billing"],
                sdk_namespace="text",
                sdk_method="summarize",
            ),
            "text.format_markdown": CapabilityDefinition(
                name="text.format_markdown",
                title="Format text as Markdown",
                description="Форматирует plain text в Markdown через company capability llm_format_markdown с billing.",
                input_schema=_schema_object(
                    properties={
                        "text": _string_schema("Исходный текст"),
                    },
                    required=["text"],
                ),
                output_schema=_schema_object(
                    properties={
                        "markdown": _string_schema("Markdown результат"),
                    },
                    required=["markdown"],
                ),
                languages=_supported_languages(),
                tags=["text", "markdown", "llm", "billing"],
                sdk_namespace="text",
                sdk_method="format_markdown",
            ),
            "voice.transcribe_audio": CapabilityDefinition(
                name="voice.transcribe_audio",
                title="Transcribe persisted audio",
                description=(
                    "Распознаёт persisted-аудио из FileRepository/S3 через core.ai.runtime "
                    "и записывает STT usage/billing."
                ),
                input_schema=_schema_object(
                    properties={
                        "file_id": _string_schema("ID аудио-файла в FileRepository"),
                        "language": _string_schema("Опциональный BCP-47 язык распознавания"),
                        "provider": _string_schema("Опциональный STT provider"),
                        "model": _string_schema("Опциональная STT модель"),
                    },
                    required=["file_id"],
                ),
                output_schema=_schema_object(
                    properties={
                        "text": _string_schema("Распознанный текст"),
                    },
                    required=["text"],
                ),
                languages=_supported_languages(),
                tags=["voice", "stt", "billing"],
                sdk_namespace="voice",
                sdk_method="transcribe_audio",
            ),
            "voice.synthesize_speech": CapabilityDefinition(
                name="voice.synthesize_speech",
                title="Synthesize speech",
                description=(
                    "Синтезирует речь через core.ai.runtime, сохраняет аудио в FileRepository/S3 "
                    "и записывает TTS usage/billing."
                ),
                input_schema=_schema_object(
                    properties={
                        "text": _string_schema("Текст для озвучивания"),
                        "voice": _string_schema("Опциональный голос"),
                        "language": _string_schema("Опциональный BCP-47 язык"),
                        "provider": _string_schema("Опциональный TTS provider"),
                        "model": _string_schema("Опциональная TTS модель"),
                        "response_format": _string_schema("wav, mp3, ogg, pcm или lpcm"),
                        "file_name": _string_schema("Опциональное имя сохраняемого файла"),
                    },
                    required=["text"],
                ),
                output_schema=_schema_object(
                    properties={
                        "file_id": _string_schema("ID созданного аудио-файла"),
                    },
                    required=["file_id"],
                ),
                languages=_supported_languages(),
                tags=["voice", "tts", "billing", "files"],
                sdk_namespace="voice",
                sdk_method="synthesize_speech",
            ),
        }
        for method in HTTP_METHODS:
            name = f"http.{method.lower()}"
            definitions[name] = CapabilityDefinition(
                name=name,
                title=f"HTTP {method}",
                description=f"Удобная обёртка над http.request с method={method}.",
                input_schema=_schema_object(
                    properties={
                        "url": _string_schema("Абсолютный http/https URL"),
                        "headers": _object_schema("Опциональные HTTP headers"),
                        "params": _object_schema("Опциональные query parameters"),
                        "json": _object_schema("Опциональное JSON body"),
                        "body": _string_schema("Опциональное string body"),
                        "timeout_seconds": _integer_schema("Timeout in seconds"),
                    },
                    required=["url"],
                ),
                output_schema=definitions["http.request"].output_schema,
                languages=_supported_languages(),
                tags=["http", "web"],
                sdk_namespace="http",
                sdk_method=method.lower(),
            )
        definitions.update(
            {
                "platform.request": CapabilityDefinition(
                    name="platform.request",
                    title="ServiceClient platform request",
                    description=(
                        "Выполняет HTTP-запрос к внутреннему platform service через ServiceClient "
                        "с context headers (trace/request/company/user/auth)."
                    ),
                    input_schema=_schema_object(
                        properties={
                            "service": _string_schema(
                                "Имя сервиса из конфигурации, например flows или sandbox"
                            ),
                            "method": _string_schema("HTTP method"),
                            "path": _string_schema("Путь с ведущим /"),
                            "headers": _object_schema("Опциональные headers"),
                            "params": _object_schema("Опциональные query parameters"),
                            "json": _object_schema("Опциональное JSON body"),
                            "body": _string_schema("Опциональное string body"),
                            "timeout_seconds": _integer_schema("Timeout in seconds"),
                        },
                        required=["service", "method", "path"],
                    ),
                    output_schema=_json_schema("JSON-ответ platform service или null"),
                    languages=_supported_languages(),
                    tags=["platform", "http", "service-client"],
                    sdk_namespace="platform",
                    sdk_method="request",
                ),
                "trace.event": CapabilityDefinition(
                    name="trace.event",
                    title="Record custom trace event span",
                    description="Создаёт короткий traced span с developer-defined event_type и attributes.",
                    input_schema=_schema_object(
                        properties={
                            "event_type": _string_schema("Тип события trace"),
                            "attributes": _object_schema("Дополнительные JSON attributes"),
                        },
                        required=["event_type"],
                    ),
                    output_schema=_schema_object(
                        properties={"recorded": _boolean_schema("True если span создан")},
                        required=["recorded"],
                    ),
                    languages=_supported_languages(),
                    tags=["trace", "observability"],
                    sdk_namespace="trace",
                    sdk_method="event",
                ),
                "flow.ask_user": CapabilityDefinition(
                    name="flow.ask_user",
                    title="Interrupt flow and ask user",
                    description="Останавливает выполнение и возвращает FlowInterrupt envelope с вопросом пользователю.",
                    input_schema=_schema_object(
                        properties={"question": _string_schema("Вопрос пользователю")},
                        required=["question"],
                    ),
                    output_schema=_schema_object(
                        properties={"interrupt": _object_schema("Capability interrupt envelope")},
                        required=[],
                    ),
                    languages=_supported_languages(),
                    tags=["flow", "interrupt", "user"],
                    sdk_namespace="flow",
                    sdk_method="ask_user",
                ),
            }
        )
        for level in LOG_LEVELS:
            name = f"log.{level}"
            definitions[name] = CapabilityDefinition(
                name=name,
                title=f"Log {level}",
                description=f"Пишет structured log уровня {level} из sandbox-кода с request_id/trace_id.",
                input_schema=_schema_object(
                    properties={
                        "message": _string_schema("Сообщение"),
                        "fields": _object_schema("Дополнительные JSON-поля"),
                    },
                    required=["message"],
                ),
                output_schema=_schema_object(
                    properties={"logged": _boolean_schema("True если log записан")},
                    required=["logged"],
                ),
                languages=_supported_languages(),
                tags=["logging", "observability"],
                sdk_namespace="log",
                sdk_method=level,
            )
        definitions.update(self._state_definitions())
        definitions.update(self._ui_definitions())
        definitions.update(wiki_capability_definitions())
        definitions.update(documents_capability_definitions())
        definitions.update(crm_capability_definitions())
        definitions.update(sync_capability_definitions())
        definitions.update(rag_capability_definitions())
        definitions.update(worktracker_capability_definitions())
        definitions.update(tables_capability_definitions())
        definitions.update(db_capability_definitions())
        definitions.update(
            {
                "channel.send": CapabilityDefinition(
                    name="channel.send",
                    title="Queue user-visible channel message",
                    description=(
                        "Добавляет стандартное A2A agent Message в state.messages. "
                        "Универсальный Flow UI проецирует его без отдельного chat-протокола."
                    ),
                    input_schema=_schema_object(
                        properties={"content": _string_schema("Текст сообщения")},
                        required=["content"],
                    ),
                    output_schema=_schema_object(
                        properties={
                            "queued": _boolean_schema("True если сообщение поставлено в state")
                        },
                        required=["queued"],
                    ),
                    languages=_supported_languages(),
                    tags=["channel", "messages", "streaming"],
                    sdk_namespace="channel",
                    sdk_method="send",
                ),
                "channel.send_with_buttons": CapabilityDefinition(
                    name="channel.send_with_buttons",
                    title="Queue user-visible channel message with buttons",
                    description=(
                        "Добавляет A2A agent Message и trusted Flow UI effect, который обновляет "
                        "suggested prompts текущего документа."
                    ),
                    input_schema=_schema_object(
                        properties={
                            "content": _string_schema("Текст сообщения"),
                            "buttons": _array_schema("Список строк-кнопок"),
                        },
                        required=["content", "buttons"],
                    ),
                    output_schema=_schema_object(
                        properties={
                            "queued": _boolean_schema("True если сообщение поставлено в state")
                        },
                        required=["queued"],
                    ),
                    languages=_supported_languages(),
                    tags=["channel", "messages", "streaming"],
                    sdk_namespace="channel",
                    sdk_method="send_with_buttons",
                ),
            }
        )
        return definitions

    def _state_definitions(self) -> dict[str, CapabilityDefinition]:
        specs: list[tuple[str, str, str, JsonObject, JsonObject]] = [
            (
                "get_nested",
                "Get nested state value",
                "Возвращает значение из state по dot-path.",
                _schema_object(
                    properties={
                        "path": _string_schema("Dot-path, например user.profile.name"),
                        "default": _json_schema("Значение по умолчанию"),
                    },
                    required=["path"],
                ),
                _json_schema("Найденное значение или default"),
            ),
            (
                "set_nested",
                "Set nested state value",
                "Мутирует state по dot-path и возвращает установленное значение.",
                _schema_object(
                    properties={
                        "path": _string_schema("Dot-path"),
                        "value": _json_schema("JSON-значение"),
                    },
                    required=["path", "value"],
                ),
                _schema_object(
                    properties={"value": _json_schema("Установленное значение")},
                    required=["value"],
                ),
            ),
            (
                "merge",
                "Deep merge state",
                "Глубоко мержит JSON object в state.",
                _schema_object(
                    properties={"updates": _object_schema("Обновления state")},
                    required=["updates"],
                ),
                _schema_object(
                    properties={"state": _object_schema("Обновленный state")},
                    required=["state"],
                ),
            ),
            (
                "get_files",
                "Get state files",
                "Возвращает state.files как список JSON объектов.",
                _schema_object(properties={}, required=[]),
                _array_schema("Список файлов"),
            ),
            (
                "find_file",
                "Find state file",
                "Ищет файл в state.files по original_name; без имени возвращает последний файл.",
                _schema_object(
                    properties={
                        "original_name": _string_schema("Опциональное original_name файла")
                    },
                    required=[],
                ),
                _json_schema("Найденный file object или null"),
            ),
            (
                "get_user",
                "Get state user summary",
                "Возвращает user_id и user_groups из state.",
                _schema_object(properties={}, required=[]),
                _object_schema("User summary"),
            ),
            (
                "get_tool_result",
                "Get tool result from state",
                "Возвращает state.tool_results[tool_name].",
                _schema_object(
                    properties={"tool_name": _string_schema("Имя tool")},
                    required=["tool_name"],
                ),
                _json_schema("Результат tool или null"),
            ),
            (
                "get_messages",
                "Get state messages",
                "Возвращает state.messages.",
                _schema_object(properties={}, required=[]),
                _array_schema("A2A messages"),
            ),
            (
                "add_user_message",
                "Append user message",
                "Добавляет A2A user message в state.messages.",
                _schema_object(
                    properties={"content": _string_schema("Текст сообщения")},
                    required=["content"],
                ),
                _object_schema("Созданное сообщение"),
            ),
            (
                "add_agent_message",
                "Append agent message",
                "Добавляет A2A agent message в state.messages.",
                _schema_object(
                    properties={"content": _string_schema("Текст сообщения")},
                    required=["content"],
                ),
                _object_schema("Созданное сообщение"),
            ),
            (
                "extract_json",
                "Extract JSON from text",
                "Извлекает JSON object/array из текста или fenced markdown блока.",
                _schema_object(
                    properties={"text": _string_schema("Текст с JSON")},
                    required=["text"],
                ),
                _json_schema("JSON object/array или null"),
            ),
        ]
        return {
            f"state.{method}": CapabilityDefinition(
                name=f"state.{method}",
                title=title,
                description=description,
                input_schema=input_schema,
                output_schema=output_schema,
                languages=_supported_languages(),
                tags=["state", "utility"],
                sdk_namespace="flow_state",
                sdk_method=method,
            )
            for method, title, description, input_schema, output_schema in specs
        }

    def _ui_definitions(self) -> dict[str, CapabilityDefinition]:
        specs: list[tuple[str, str, str, JsonObject, JsonObject]] = [
            (
                "render",
                "Render Flow UI blocks",
                "Показывает результат в чате блоками Flow UI. Заменяет содержимое слота или дополняет ленту conversation.",
                _schema_object(
                    properties={
                        "slot_id": _string_schema("block_id блока slot или 'conversation'"),
                        "blocks": _array_schema("FlowUIBlock objects"),
                    },
                    required=["slot_id", "blocks"],
                ),
                _object_schema("Issued platform effect"),
            ),
            (
                "navigate",
                "Navigate Flow UI page",
                "Переключает активную страницу интерфейса flow.",
                _schema_object(
                    properties={"page_id": _string_schema("Page ID")},
                    required=["page_id"],
                ),
                _object_schema("Issued platform effect"),
            ),
        ]
        return {
            f"ui.{method}": CapabilityDefinition(
                name=f"ui.{method}",
                title=title,
                description=description,
                input_schema=input_schema,
                output_schema=output_schema,
                languages=_supported_languages(),
                tags=["flow-ui", "trusted-effect"],
                sdk_namespace="ui",
                sdk_method=method,
            )
            for method, title, description, input_schema, output_schema in specs
        }

    def _make_wiki_handler(self, method: str) -> CapabilityHandler:
        async def _handler(request: CapabilityCallRequest) -> JsonValue:
            async with capability_context(request.context):
                return await invoke_wiki_client(self._wiki_client, method, request.kwargs)

        return _handler

    def _make_documents_handler(self, method: str) -> CapabilityHandler:
        async def _handler(request: CapabilityCallRequest) -> JsonValue:
            async with capability_context(request.context):
                return await invoke_documents_client(self._documents_client, method, request.kwargs)

        return _handler

    def _make_crm_handler(self, method: str) -> CapabilityHandler:
        async def _handler(request: CapabilityCallRequest) -> JsonValue:
            async with capability_context(request.context):
                return await invoke_crm_client(self._crm_client, method, request.kwargs)

        return _handler

    def _make_sync_handler(self, method: str) -> CapabilityHandler:
        async def _handler(request: CapabilityCallRequest) -> JsonValue:
            async with capability_context(request.context):
                return await invoke_sync_client(self._sync_client, method, request.kwargs)

        return _handler

    def _make_rag_handler(self, method: str) -> CapabilityHandler:
        async def _handler(request: CapabilityCallRequest) -> JsonValue:
            async with capability_context(request.context):
                return await invoke_rag_client(self._rag_client, method, request.kwargs)

        return _handler

    def _make_worktracker_handler(self, method: str) -> CapabilityHandler:
        async def _handler(request: CapabilityCallRequest) -> JsonValue:
            async with capability_context(request.context):
                return await invoke_worktracker_client(method, request.kwargs)

        return _handler

    def _make_tables_handler(self, method: str) -> CapabilityHandler:
        async def _handler(request: CapabilityCallRequest) -> JsonValue:
            async with capability_context(request.context):
                return await invoke_tables_client(method, request.kwargs, self._data_table_service)

        return _handler

    def _make_db_handler(self, method: str) -> CapabilityHandler:
        async def _handler(request: CapabilityCallRequest) -> JsonValue:
            async with capability_context(request.context):
                return await invoke_db_client(self._datasource_client, method, request.kwargs)

        return _handler

    async def _file_media(
        self, request: CapabilityCallRequest, content: str, mode: ContentMode, options: WriteOptions,
        *, inputs: list[FileSelection] | None = None,
    ) -> dict[str, tuple[bytes, str]]:
        media: dict[str, tuple[bytes, str]] = {}
        if mode in ("raw", "base64") or "!" not in content:
            return media
        total = 0
        limits = ArchiveBudget()
        for token in image_tokens(markdown_parser().parse(content)):
            uri = image_source(token)
            if uri in media:
                continue
            selection = selection_from_uri(uri)
            record = await self._require_authorized_file(request, selection.file_id)
            if selection.checksum is not None and selection.checksum != record.checksum:
                raise ValueError("Image version changed")
            if inputs is not None:
                pinned = selection.model_copy(update={"checksum": record.checksum})
                if pinned not in inputs:
                    inputs.append(pinned)
            if selection.path:
                child, raw = await resolve_selection(
                    FileReader(), stored_file_ref(record), selection, limits
                )
                if raw is None or len(raw) > options.max_image_bytes:
                    raise ValueError("Image size limit exceeded")
                total += len(raw)
                if total > 64 * 1024 * 1024:
                    raise ValueError("Image size limit exceeded")
                if child.content_type not in DOCUMENT_IMAGE_TYPES:
                    raise ValueError("Unsupported image MIME type")
                media[uri] = (raw, child.content_type)
                continue
            total += record.file_size
            if (
                record.file_size > options.max_image_bytes
                or total > 64 * 1024 * 1024
            ):
                raise ValueError("Image size limit exceeded")
            if record.content_type not in DOCUMENT_IMAGE_TYPES:
                raise ValueError("Unsupported image MIME type")
            handle = await FileGate(self._authz_service).open_record(
                record, self._execution_file_principal(request)
            )
            media[uri] = (await handle.read_bytes(), record.content_type)
        return media

    async def _resolve_parts(
        self, request: CapabilityCallRequest, selection: list[FilePart]
    ) -> list[str | DocumentPart]:
        parts: list[str | DocumentPart] = []
        for part in selection:
            if not isinstance(part, CatalogPart):
                parts.append(part)
            else:
                matches: list[tuple[str, str, DocumentPart]] = []
                async for record in self._iter_visible_files(
                    request, name_query=_glob_literal(part.glob), catalog_id=part.catalog_id
                ):
                    if not fnmatch.fnmatchcase(record.original_name, part.glob):
                        continue
                    if len(parts) + len(matches) >= MAX_FILE_PARTS:
                        raise ValueError(f"Select at most {MAX_FILE_PARTS} parts")
                    matches.append(
                        (
                            record.original_name.casefold(),
                            record.file_id,
                            DocumentPart(file_id=record.file_id, checksum=record.checksum),
                        )
                    )
                if not matches:
                    raise ValueError("No matching files in the selected catalog")
                parts.extend(ref for _, _, ref in sorted(matches, key=lambda row: row[:2]))
            if len(parts) > MAX_FILE_PARTS:
                raise ValueError(f"Select at most {MAX_FILE_PARTS} parts")
        return parts

    def _session_writer(
        self,
        request: CapabilityCallRequest,
        inputs: tuple[FileSelection, ...],
        *,
        delivery_id: str | None = None,
        options: WriteOptions | None = None,
        media: dict[str, tuple[bytes, str]] | None = None,
    ) -> FileWriter:
        """Recheck permissions and pinned versions after conversion, before persisting any bytes."""
        async def verify_sources() -> None:
            claims = verify_execution_context(request.context)
            await TaskCancellation(claims.company_id, claims.task_id, self._redis_client).check(user_id=claims.user_id)
            verified: set[tuple[str, str]] = set()
            for ref in inputs:
                if not ref.checksum:
                    raise FileReadError("Source version unavailable")
                key = (ref.file_id, ref.checksum)
                if key in verified:
                    continue
                latest = await self._require_authorized_file(request, ref.file_id)
                if latest.deleted_at is not None:
                    raise PlatformNotFoundError("Source no longer available")
                if latest.checksum != ref.checksum:
                    raise FileReadError("Source changed during assembly")
                verified.add(key)

        return FileWriter(
            files_service=self._files_service,
            default_spec=_session_output_spec(request, inputs=inputs, delivery_id=delivery_id),
            options=options,
            media=media,
            before_upload=verify_sources,
        )

    async def _files_create(
        self, request: CapabilityCallRequest, *, sources: tuple[FileSelection, ...] = ()
    ) -> JsonObject:
        inputs = list(sources)
        args = CreateFileArgs.model_validate(request.kwargs)
        content_value: str | bytes | GeneratedContent | None = args.content
        if args.source is not None:
            async with capability_context(request.context):
                root = await self._require_authorized_file(request, args.source.file_id)
                inputs.append(args.source)
                replacement = None
                if args.replace_with is not None:
                    record = await self._require_authorized_file(request, args.replace_with.file_id)
                    replacement = (stored_file_ref(record), args.replace_with)
                    inputs.append(args.replace_with)
                if args.source.path:
                    content_value = await materialize_member(
                        stored_file_ref(root), args.source, args.original_name, replacement
                    )
                else:
                    version = args.source.checksum
                    if not version or root.checksum != version or not root.original_name.lower().endswith(".docx"):
                        raise FileReadError("Native PDF conversion requires the current DOCX version")

                    async def render_pdf() -> bytes:
                        return await self._documents_client.render_pdf(root.file_id, checksum=version)

                    content_value = GeneratedContent(f"pdf:{root.file_id}:{version}", render_pdf)
        if args.search is not None:
            report = await self._search_files(request, args.search, export=True)
            if not report.result.complete:
                raise FileReadError("Incomplete search. Review skipped sources with grep_files.")
            inputs.extend(report.sources)
            if args.original_name.lower().endswith(".xlsx"):
                content_value = await asyncio.to_thread(
                    FileWriter.build_spreadsheet, report.result.spreadsheet_rows(args.search.output)
                )
            else:
                content_value = report.result.model_dump_json()
        parts = args.parts
        if parts is not None:
            chunks: list[str] = []
            anchors: set[str] = set()
            async with capability_context(request.context):
                for part in await self._resolve_parts(request, parts):
                    if isinstance(part, str):
                        chunks.append(await asyncio.to_thread(markdown_part, part, anchors))
                    else:
                        source = await self._selected_source(
                            request, part, embed_images=True, recognition=args.recognition
                        )
                        if source.warnings:
                            raise FileReadError("Incomplete input: " + " ".join(source.warnings))
                        chunks.append(
                            await asyncio.to_thread(markdown_part, source.editable_text(), anchors, section=part.section)
                        )
                        inputs.append(source.ref)
            content_value = "\n\n".join(chunks)
        if content_value is None or (isinstance(content_value, str) and not content_value.strip()):
            raise TypeError("content must be non-empty")
        content = content_value
        original_name = _required_string(args.original_name, "original_name")
        content_mode: ContentMode = (
            "raw" if args.search or args.source else "markdown" if parts is not None else args.content_mode
        )
        async with capability_context(request.context):
            options = WriteOptions.model_validate(args, from_attributes=True)
            media = (
                await self._file_media(request, content, content_mode, options, inputs=inputs)
                if isinstance(content, str) else {}
            )
            delivery_id = f"create:{args.delivery_id}" if args.delivery_id else None
            writer = self._session_writer(
                request, tuple(inputs), delivery_id=delivery_id, options=options, media=media,
            )
            warnings: list[str] = []
            try:
                record = await writer.write(
                    content=content,
                    original_name=original_name,
                    content_mode=content_mode,
                    public=False,
                    warnings=warnings,
                )
            except FileWriteError as exc:
                raise ValueError(str(exc)) from exc

        file_item = stored_file_ref(record, warnings=warnings)
        return require_json_object(file_item.model_dump(mode="json"), "files.create.response")

    async def _require_mutable_file(
        self,
        request: CapabilityCallRequest,
        file_id: str,
    ) -> FileRecord:
        record = await self._require_authorized_file(request, file_id)
        await authorize_file_mutation(
            record, self._execution_file_principal(request), self._authz_service
        )
        expected = request.kwargs.get("expected_checksum")
        if expected is not None and (not isinstance(expected, str) or record.checksum != expected):
            raise ValueError("File changed since read")
        return record

    async def _files_replace(self, request: CapabilityCallRequest) -> JsonObject:
        args = ReplaceFileArgs.model_validate(request.kwargs)
        record = await self._require_mutable_file(request, args.file_id)
        options = WriteOptions.model_validate(args, from_attributes=True)
        try:
            built = FileWriter(
                options=options,
                media=await self._file_media(request, args.content, args.content_mode, options),
            ).build_bytes(
                args.content,
                record.original_name,
                content_mode=args.content_mode,
            )
        except FileWriteError as exc:
            raise ValueError(str(exc)) from exc
        updated = await self._files_service.replace_content(
            record,
            built.data,
            content_type=built.content_type,
            expected_checksum=record.checksum,
        )
        return require_json_object(
            stored_file_ref(updated, warnings=built.warnings).model_dump(mode="json"),
            "files.replace.response",
        )

    async def _files_edit(self, request: CapabilityCallRequest) -> JsonObject:
        file_id = _required_string(request.kwargs.get("file_id"), "file_id")
        patch = EditFileArgs.model_validate(request.kwargs)
        record = await self._require_mutable_file(request, file_id)
        handle = await FileGate(self._authz_service).open_record(
            record,
            self._execution_file_principal(request),
        )
        raw = await handle.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("files.edit supports UTF-8 text files") from exc
        edited, replacements = patch.apply(text)
        updated = await self._files_service.replace_content(
            record,
            edited.encode("utf-8"),
            content_type=record.content_type,
            expected_checksum=record.checksum,
        )
        return {
            "file_id": updated.file_id,
            "replacements": replacements,
            "file_size": updated.file_size,
            "checksum": updated.checksum,
        }

    async def _files_delete(self, request: CapabilityCallRequest) -> JsonObject:
        file_id = _required_string(request.kwargs.get("file_id"), "file_id")
        _ = await self._require_mutable_file(request, file_id)
        deleted = await self._files_service.delete(file_id)
        if not deleted:
            raise PlatformNotFoundError(f"File not found: {file_id}")
        return {"file_id": file_id, "deleted": True}

    def _file_list_item(self, record: FileRecord) -> JsonObject:
        return {
            "file_id": record.file_id,
            "original_name": record.original_name,
            "content_type": record.content_type,
            "file_size": record.file_size,
        }

    def _optional_file_name(self, request: CapabilityCallRequest) -> str:
        raw_name = request.kwargs.get("name")
        if raw_name is None:
            return ""
        if not isinstance(raw_name, str):
            raise ValueError("name must be a string")
        return raw_name

    async def _iter_visible_files(
        self, request: CapabilityCallRequest, *, name_query: str, catalog_id: str | None = None
    ) -> AsyncIterator[FileRecord]:
        principal = self._execution_file_principal(request)
        async for record in FileRecord.iter_alive(
            request.context.company_id, name_query=name_query, catalog_id=catalog_id
        ):
            if await principal_can_view_file(record, principal, self._authz_service):
                yield record

    async def _visible_company_files(
        self,
        request: CapabilityCallRequest,
        *,
        name_query: str,
        limit: int,
        glob: str | None = None,
    ) -> list[FileRecord]:
        result: list[FileRecord] = []
        async for record in self._iter_visible_files(request, name_query=name_query):
            if glob and not fnmatch.fnmatchcase(record.original_name, glob):
                continue
            result.append(record)
            if len(result) == limit:
                break
        return result

    async def _files_list(self, request: CapabilityCallRequest) -> JsonObject:
        limit = _files_query_limit(request.kwargs.get("limit"))
        visible = await self._visible_company_files(
            request,
            name_query=self._optional_file_name(request),
            limit=limit,
        )
        return {"items": [self._file_list_item(record) for record in visible]}

    async def _files_glob(self, request: CapabilityCallRequest) -> JsonObject:
        pattern = request.kwargs.get("pattern")
        if not isinstance(pattern, str) or pattern == "":
            raise ValueError("pattern must be a non-empty string")
        limit = _files_query_limit(request.kwargs.get("limit"))
        visible = await self._visible_company_files(
            request, name_query=_glob_literal(pattern), limit=limit, glob=pattern
        )
        return {"items": [self._file_list_item(record) for record in visible]}

    async def _selected_source(
        self,
        request: CapabilityCallRequest,
        ref: FileSelection,
        *,
        embed_images: bool = False,
        archive_depth: int = 0,
        recognition: RecognitionOptions | None = None,
    ) -> MarkdownSource:
        record = await self._require_authorized_file(request, ref.file_id)
        return await read_selection(
            stored_file_ref(record), ref, embed_images=embed_images, recognition=recognition,
            archive_depth=archive_depth,
        )

    async def _files_compare(self, request: CapabilityCallRequest) -> JsonObject:
        args = CompareFilesArgs.model_validate(request.kwargs)
        async with capability_context(request.context):
            left = await self._selected_source(
                request, args.left, recognition=args.recognition, archive_depth=args.archive_depth
            )
            right = await self._selected_source(
                request, args.right, recognition=args.recognition, archive_depth=args.archive_depth
            )
            analysis = args.analysis or (ComparisonAnalysis() if args.mode != "exact" else None)
            diff = await asyncio.to_thread(
                compare_markdown, left, right,
                **({"context_lines": analysis.context_lines} if analysis else {}),
            )
            moves = await asyncio.to_thread(section_moves, left, right) if diff else []
            warnings = list(dict.fromkeys([*left.warnings, *right.warnings]))
            source_changed = (
                left.source_checksum != right.source_checksum
                if left.source_checksum and right.source_checksum else None
            )
            image_changed = (
                left.image_checksums != right.image_checksums
                if left.image_checksums or right.image_checksums else None
            )
            text_available = left.text_available and right.text_available
            if not diff and source_changed:
                warnings.append("Байты файлов различаются. Извлечённый Markdown не отражает все изменения в оригиналах.")
            if image_changed and any("не распознан" in warning for warning in warnings):
                warnings.append("Изменились байты изображений. Смысл изменений без распознавания неизвестен.")
            if not text_available:
                warnings.append("Текст не извлечён хотя бы с одной стороны. Смысловое совпадение не установлено.")
            explanations: list[str] = []
            if diff and analysis and text_available:
                changes = comparison_changes(diff)
                if len(changes) > analysis.max_changes or any(
                    len(change.evidence) > analysis.max_chars_per_change for change in changes
                ):
                    warnings.append(
                        "Объём изменений превышает лимит смыслового анализа. Сохранён полный точный отчёт."
                    )
                else:
                    for change in changes:
                        text = await self._text_transform_service.complete(
                            change.evidence,
                            system=analysis.instruction,
                            model=analysis.model,
                            max_output_tokens=analysis.max_output_tokens,
                        )
                        explanations.append(f"{change.address}\n{text}")
        body = diff if diff else "Различий в извлечённом Markdown нет."
        if explanations:
            explanation = "\n\n".join(explanations)
            body = f"Смысловые изменения. Выводы модели требуют проверки по указанным строкам.\n\n{explanation}"
            if args.mode == "both":
                body += f"\n\nТочные изменения\n\n{diff}"
        if moves:
            body = (
                "Перемещённые разделы с новой нумерацией. Текст совпадает, проверьте ссылки на номера.\n"
                + "\n".join(moves) + "\n\n" + body
            )
        links = "\n".join(f"{source.name} — {file_uri(source.ref)}" for source in (left, right))
        body = f"{links}\n\n{body}"
        if image_changed is not None:
            visual = "различаются" if image_changed else "совпадают"
            body = f"Байты извлечённых изображений {visual}.\n\n{body}"
        if warnings:
            body = "Сравнение неполное. " + " ".join(warnings) + "\n\n" + body
        if not args.original_name.endswith(".txt"):
            fence = "~" * (max([2, *[len(s.group()) for s in re.finditer("~+", body)]]) + 1)
            if not body.endswith("\n"):
                body += "\n"
            body = f"{fence}diff\n{body}{fence}"
        report = await self._files_create(
            request.model_copy(
                update={
                    "kwargs": {
                        "original_name": args.original_name,
                        "content": body,
                        "content_mode": "raw"
                        if args.original_name.endswith(".txt")
                        else "markdown",
                    }
                }
            ),
            sources=(left.ref, right.ref),
        )
        result = FileComparisonResult(
            file=FileRef.model_validate(report),
            changed=bool(diff),
            source_bytes_changed=source_changed,
            image_bytes_changed=image_changed,
            text_available_on_both_sides=text_available,
            moved_sections=len(moves),
            complete=not warnings,
            warnings=warnings,
            left=left.ref,
            right=right.ref,
        )
        return require_json_object(result.model_dump(mode="json", exclude_unset=True), "files.compare.response")

    async def _grep_inputs(
        self, request: CapabilityCallRequest, args: GrepFilesArgs
    ) -> AsyncIterator[tuple[FileSelection, FileRecord]]:
        if args.refs:
            for ref in args.refs:
                yield ref, await self._require_authorized_file(request, ref.file_id)
            return
        name = "" if args.archive_depth else args.name
        if not args.archive_depth and not name and args.glob:
            name = _glob_literal(args.glob)
        async for record in self._iter_visible_files(
            request, name_query=name, catalog_id=args.catalog_id
        ):
            yield FileSelection(file_id=record.file_id, checksum=record.checksum), record

    async def _search_files(
        self, request: CapabilityCallRequest, args: GrepFilesArgs, *, export: bool = False
    ) -> MarkdownSearch:
        search = MarkdownSearch(args, export=export)
        async with capability_context(request.context):
            async for ref, record in self._grep_inputs(request, args):
                await search.scan(stored_file_ref(record), ref)
                if search.finished:
                    break
        if args.output == "exists" and search.result.complete and not search.result.exists:
            search.result.exists = False
        return search

    async def _files_grep(self, request: CapabilityCallRequest) -> JsonObject:
        search = await self._search_files(request, GrepFilesArgs.model_validate(request.kwargs))
        return require_json_object(search.result.model_dump(mode="json"), "files.grep.response")

    async def _files_get_bytes(self, request: CapabilityCallRequest) -> JsonObject:
        file_id = _required_string(request.kwargs.get("file_id"), "file_id")
        record = await self._require_authorized_file(request, file_id)
        handle = await FileGate(self._authz_service).open_record(
            record,
            self._execution_file_principal(request),
        )
        content = await handle.read_bytes()

        return {
            "content_base64": base64.b64encode(content).decode("ascii"),
            "content_type": record.content_type,
            "file_name": record.original_name,
        }

    async def _files_get_metadata(self, request: CapabilityCallRequest) -> JsonObject:
        file_id = _required_string(request.kwargs.get("file_id"), "file_id")
        record = await self._require_authorized_file(request, file_id)
        return require_json_object(
            stored_file_ref(record).model_dump(mode="json"),
            "files.get_metadata.response",
        )

    async def _files_read(self, request: CapabilityCallRequest) -> JsonObject:
        payload = dict(request.kwargs)
        if "names" in payload:
            raise ValueError("files.read does not accept names; pass file_ids")
        if "file_id" in payload:
            raise ValueError("files.read does not accept file_id; pass file_ids")
        file_ids_raw = payload.pop("file_ids", None)
        args = ReadFileArgs.model_validate(ReadFileInput.model_validate(payload).model_dump())
        selections = list(args.refs)
        if file_ids_raw is not None:
            if selections or args.cursors or not isinstance(file_ids_raw, list):
                raise ValueError("Select by file_ids, refs or cursors")
            for fid in file_ids_raw:
                if not isinstance(fid, str) or not fid.strip():
                    raise ValueError("file_ids items must be non-empty strings")
                selections.append(
                    FileSelection(file_id=fid, page_start=args.page_start, page_end=args.page_end)
                )
        positions: list[_ReadPosition] = []
        for cursor in args.cursors:
            stored = await self._redis_client.get(_position_key(request, cursor))
            if stored is None:
                raise ValueError("Unknown or expired read cursor")
            saved = _ReadPosition.model_validate_json(stored)
            if not args.allow_models and saved.args.allow_models:
                raise ValueError("Start a new read with allow_models=false")
            positions.append(saved)
        if not positions and not selections:
            raise ValueError("file_ids, refs or cursors must be a non-empty list")
        if 0 < args.budget < len(positions or selections):
            raise ValueError("Provide at least one character per file or use budget=0 for overview")
        if not positions:
            positions = [
                _ReadPosition(
                    selection=ref,
                    args=args.model_copy(
                        update={
                            "refs": [],
                            "page_start": ref.page_start,
                            "page_end": ref.page_end,
                        }
                    ),
                )
                for ref in selections
            ]

        async with capability_context(request.context):
            envelope = ReadFileEnvelope(
                success=True,
                tool="read_file",
                files_processed=len(positions),
                budget=args.budget,
                result_chars_returned=0,
            )
            left = args.budget
            limits = ArchiveBudget()
            for index, position in enumerate(positions):
                ref = position.selection
                try:
                    record = await self._require_authorized_file(request, ref.file_id)
                except (PlatformAccessDeniedError, PlatformNotFoundError):
                    if len(positions) == 1:
                        raise
                    envelope.files.append(failed_file_result(ref.file_id, "File unavailable"))
                    envelope.names.append("")
                    continue
                if ref.checksum and record.checksum != ref.checksum:
                    if len(positions) == 1:
                        raise ValueError("File changed since read")
                    envelope.files.append(failed_file_result(
                        ref.file_id, "File changed since read", name=record.original_name
                    ))
                    envelope.names.append(record.original_name)
                    continue
                budget = left // (len(positions) - index)
                if args.cursors:
                    budget = min(budget, position.args.budget)
                options = position.args.model_copy(
                    update={"budget": budget, "names": [record.original_name]}
                )
                if ref.path or ref.ocr_id:
                    options = options.model_copy(update={"refs": [ref]})
                # Resuming a page must not grant fresh expansion bytes. Directory metadata is
                # counted per request so that listing a large archive can still be paginated.
                with limits.window(position.remaining_archive_bytes) as window:
                    batch = await read_files_to_envelope(
                        [stored_file_ref(record)], options, tool_name="read_file", archive_budget=window
                    )
                file = batch.files[0]
                if file.continuation.has_more and file.truncated and budget:
                    cursor = uuid.uuid4().hex
                    start = file.continuation.next_page_start
                    resume = _ReadPosition(
                        remaining_archive_bytes=window.remaining_bytes,
                        selection=ref.model_copy(
                            update={"checksum": record.checksum, "page_start": start}
                        ),
                        args=options.model_copy(
                            update={
                                "refs": [],
                                "page_start": start,
                                "page_offset": file.continuation.next_offset,
                                "budget": max(options.budget, file.continuation.minimum_budget or 0),
                            }
                        ),
                    )
                    if not await self._redis_client.set(
                        _position_key(request, cursor), resume.model_dump_json(), ttl=3600
                    ):
                        raise FileReadError("Cannot save read cursor")
                    file.continuation.cursor = cursor
                    minimum = file.continuation.minimum_budget
                    extra = f", budget={minimum}" if minimum and minimum > budget else ""
                    file.continuation.next_actions = [f'read_file(cursors=["{cursor}"]{extra})']
                envelope.files.append(file)
                envelope.names.append(record.original_name)
                left -= batch.result_chars_returned
                envelope.result_chars_returned += batch.result_chars_returned
            envelope.success = all(file.success for file in envelope.files)
        return require_json_object(envelope.model_dump(mode="json"), "files.read.response")

    def _session_image_client(
        self, request: CapabilityCallRequest, model: str | None
    ) -> ImageGenClient:
        return ImageGenClient(
            self._llm_runtime, self._image_gen, model=model, output_spec=_session_output_spec(request)
        )

    async def _files_locate_image_regions(self, request: CapabilityCallRequest) -> JsonObject:
        args = LocateImageRegionsArgs.model_validate(request.kwargs)
        require_image_gen_enabled(self._image_gen, usage="files.locate_image_regions")
        async with capability_context(request.context):
            for file_id in photo_source_ids(args.sections):
                _ = await self._require_authorized_file(request, file_id)
            located = await locate_image_regions(
                self._session_image_client(request, args.model),
                sections=args.sections,
                crop_prompt_template=args.crop_prompt_template,
                files_service=self._files_service,
                studio_prompt_template=args.studio_prompt_template,
                include_bytes_b64=args.include_bytes_b64,
            )
        return {"sections": located}

    async def _files_materialize_image_regions(self, request: CapabilityCallRequest) -> JsonObject:
        args = MaterializeImageRegionsArgs.model_validate(request.kwargs)
        async with capability_context(request.context):
            for file_id in photo_source_ids(args.sections).union(args.attachment_file_ids):
                _ = await self._require_authorized_file(request, file_id)
            materialized = await materialize_image_regions(
                self._files_service,
                sections=args.sections,
                attachment_file_ids=args.attachment_file_ids,
                include_bytes_b64=args.include_bytes_b64,
                output_spec=_session_output_spec(request),
            )
        return {"sections": materialized}

    async def _resolve_image_gen_reference_ids(
        self,
        refs: list[ImageGenReference],
    ) -> list[str]:
        """references[{file_id,page?}] → file_ids картинок; page растризует PDF-страницу."""
        company_id = require_active_company().company_id
        record_cache: dict[str, FileRecord] = {}
        page_ref_cache: dict[tuple[str, int], str] = {}
        file_ids: list[str] = []
        for ref in refs:
            if ref.page is None:
                file_ids.append(ref.file_id)
                continue
            file_ids.append(
                await persist_page_reference(
                    self._files_service,
                    source_file_id=ref.file_id,
                    page=ref.page,
                    company_id=company_id,
                    record_cache=record_cache,
                    page_ref_cache=page_ref_cache,
                )
            )
        return file_ids

    async def _image_gen_result_files(
        self,
        file_ids: list[str],
        *,
        include_bytes_b64: bool,
    ) -> JsonArray:
        out: JsonArray = []
        for file_id in file_ids:
            record = await FileRecord.get(file_id)
            if record is None:
                raise ValueError(f"images.*: produced file not found: {file_id}")
            entry: JsonObject = require_json_object(
                stored_file_ref(record).model_dump(mode="json"),
                "images.result.file",
            )
            if include_bytes_b64:
                raw, _name = await read_stored_file_by_id(file_id)
                entry["bytes_b64"] = base64.b64encode(raw).decode("ascii")
            out.append(entry)
        return out

    def _require_image_gen_enabled(self) -> None:
        require_image_gen_enabled(self._image_gen, usage="images.*")

    async def _images_generate(self, request: CapabilityCallRequest) -> JsonObject:
        return await self._run_image_operation(request, ImagesGenerateArgs.model_validate(request.kwargs))

    async def _images_edit(self, request: CapabilityCallRequest) -> JsonObject:
        return await self._run_image_operation(request, ImagesEditArgs.model_validate(request.kwargs))

    async def _run_image_operation(
        self, request: CapabilityCallRequest, args: ImagesGenerateArgs
    ) -> JsonObject:
        self._require_image_gen_enabled()
        async with capability_context(request.context):
            client = self._session_image_client(request, args.model)
            spec_kwargs = args.model_dump(exclude={"model", "include_bytes_b64", "references"})
            if isinstance(args, ImagesEditArgs):
                if args.mask_file_id:
                    _ = await self._require_authorized_file(request, args.mask_file_id)
                for ref in args.references:
                    _ = await self._require_authorized_file(request, ref.file_id)
                spec_kwargs["references"] = tuple(await self._resolve_image_gen_reference_ids(args.references))
                result = await client.edit(ImageGenSpec.model_validate(spec_kwargs))
            else:
                result = await client.generate(ImageGenSpec.model_validate(spec_kwargs))
            files = await self._image_gen_result_files(
                result.file_ids, include_bytes_b64=args.include_bytes_b64
            )
        response: JsonObject = {"files": files}
        if result.text is not None:
            response["text"] = result.text
        return response

    async def _files_fill_docx_template(self, request: CapabilityCallRequest) -> JsonObject:
        args = FillTemplateRequest.model_validate(request.kwargs)
        async with capability_context(request.context):
            template = await self._require_authorized_file(request, args.file_id)
            if args.expected_checksum and args.expected_checksum != template.checksum:
                raise ValueError("Template changed since read")
            source = FileSelection(file_id=template.file_id, checksum=template.checksum)
            delivery_id = input_digest = None
            if args.row_key:
                version = sha256(source.model_dump_json().encode()).hexdigest()
                delivery_id = f"docx:{version}:{args.row_key}"
                values = json.dumps([args.variables, args.strict], sort_keys=True, allow_nan=False)
                input_digest = sha256(values.encode()).hexdigest()
            writer = self._session_writer(request, (source,), delivery_id=delivery_id)
            try:
                record = await DocxTemplater().fill_and_create(
                    file_ref=stored_file_ref(template),
                    context=args.variables,
                    output_original_name=args.output_original_name,
                    strict=args.strict,
                    public=False,
                    writer=writer,
                    input_digest=input_digest,
                )
            except FileWriteError as exc:
                raise ValueError(str(exc)) from exc
        file_item = stored_file_ref(record)
        return require_json_object(
            file_item.model_dump(mode="json"), "files.fill_docx_template.response"
        )

    def _make_http_method_handler(self, method: str) -> CapabilityHandler:
        async def _handler(request: CapabilityCallRequest) -> JsonValue:
            forwarded = request.model_copy(
                update={"kwargs": {"method": method, **dict(request.kwargs)}}
            )
            return await self._http_request(forwarded)

        return _handler

    async def _http_request(self, request: CapabilityCallRequest) -> JsonObject:
        method = _required_string(request.kwargs.get("method"), "method").upper()
        url = _required_string(request.kwargs.get("url"), "url")
        if method not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"}:
            raise ValueError(f"Unsupported HTTP method: {method}")
        headers = _optional_object(request.kwargs.get("headers"), "headers") or {}
        params = _optional_object(request.kwargs.get("params"), "params") or {}
        json_body = _optional_object(request.kwargs.get("json"), "json")
        body = _optional_string(request.kwargs.get("body"), "body")
        timeout_seconds = (
            _optional_int(request.kwargs.get("timeout_seconds"), "timeout_seconds") or 30
        )
        if timeout_seconds <= 0 or timeout_seconds > 120:
            raise ValueError("timeout_seconds must be between 1 and 120")
        if json_body is not None and body is not None:
            raise ValueError("Pass either json or body, not both")
        try:
            response = await request_outbound_http(
                method,
                url,
                headers=_http_headers(headers),
                params=_http_query_params(params),
                json_body=json_body,
                body=body,
                timeout_seconds=float(timeout_seconds),
                allow_testing_gateway_loopback=True,
            )
        except OutboundSsrfError as exc:
            raise PlatformAccessDeniedError(str(exc)) from exc
        return {
            "status_code": response.status_code,
            "headers": dict(response.headers),
            "body_text": response.text,
        }

    async def _platform_request(self, request: CapabilityCallRequest) -> JsonValue:
        service = _required_string(request.kwargs.get("service"), "service")
        method = _required_string(request.kwargs.get("method"), "method").upper()
        path = _required_string(request.kwargs.get("path"), "path")
        _assert_external_platform_path(path)
        if method not in HTTP_METHODS:
            raise ValueError(f"Unsupported HTTP method: {method}")
        headers = _optional_object(request.kwargs.get("headers"), "headers")
        params = _optional_object(request.kwargs.get("params"), "params")
        json_body = _optional_object(request.kwargs.get("json"), "json")
        body = _optional_string(request.kwargs.get("body"), "body")
        timeout_seconds = (
            _optional_int(request.kwargs.get("timeout_seconds"), "timeout_seconds") or 30
        )
        if timeout_seconds <= 0 or timeout_seconds > 120:
            raise ValueError("timeout_seconds must be between 1 and 120")
        kwargs: HttpRequestKwargs = {}
        if headers is not None:
            kwargs["headers"] = _http_headers(headers)
        if params is not None:
            kwargs["params"] = _http_query_params(params)
        if json_body is not None:
            kwargs["json"] = json_body
        if body is not None:
            kwargs["content"] = body
        async with capability_context(request.context):
            result = await self._service_client.request(
                service,
                method,
                path,
                timeout=float(timeout_seconds),
                **kwargs,
            )
        return require_json_value(result, "platform.request.response")

    def _make_log_handler(self, level: LogLevel) -> CapabilityHandler:
        async def _handler(request: CapabilityCallRequest) -> JsonValue:
            message = _required_string(request.kwargs.get("message"), "message")
            fields = _optional_object(request.kwargs.get("fields"), "fields") or {}
            log_fields = {
                **fields,
                "capability_request_id": request.context.request_id,
                "capability_trace_id": request.context.trace_id,
                "capability_flow_id": request.context.flow_id,
                "capability_task_id": request.context.task_id,
            }
            _write_sandbox_log(level, message, log_fields)
            return {"logged": True}

        return _handler

    async def _trace_event(self, request: CapabilityCallRequest) -> JsonObject:
        event_type = _required_string(request.kwargs.get("event_type"), "event_type")
        attributes = _optional_object(request.kwargs.get("attributes"), "attributes") or {}
        trace_attributes: dict[str, OtelAttributeValue] = {
            "platform.capability.trace.event_type": event_type,
        }
        for key, value in attributes.items():
            trace_attributes[f"platform.capability.attr.{key}"] = _trace_event_attribute_value(
                key, value
            )
        async with traced_operation(
            "sandbox.capability.trace.event",
            event_type=event_type,
            operation_category="developer",
            resource_type="flow",
            resource_id=request.context.flow_id,
            extra_attributes=trace_attributes,
        ):
            return {"recorded": True}

    async def _state_get_nested(self, request: CapabilityCallRequest) -> JsonValue:
        path = _required_string(request.kwargs.get("path"), "path")
        default = request.kwargs.get("default")
        return _get_nested(request.state, path, default)

    async def _state_set_nested(self, request: CapabilityCallRequest) -> JsonObject:
        path = _required_string(request.kwargs.get("path"), "path")
        value = request.kwargs.get("value")
        _set_nested(request.state, path, value)
        return {"value": value}

    async def _state_merge(self, request: CapabilityCallRequest) -> JsonObject:
        updates = _optional_object(request.kwargs.get("updates"), "updates")
        if updates is None:
            raise TypeError("updates must be object")
        merged = _deep_merge(dict(request.state), updates)
        request.state.clear()
        request.state.update(merged)
        return {"state": request.state}

    async def _state_get_files(self, request: CapabilityCallRequest) -> JsonValue:
        files = request.state.get("files")
        return files if isinstance(files, list) else []

    async def _state_find_file(self, request: CapabilityCallRequest) -> JsonValue:
        original_name = _optional_string(request.kwargs.get("original_name"), "original_name")
        files = request.state.get("files")
        return _find_file(files if isinstance(files, list) else [], original_name)

    async def _state_get_user(self, request: CapabilityCallRequest) -> JsonObject:
        groups = request.state.get("user_groups")
        return {
            "id": request.state.get("user_id") or request.context.user_id or "",
            "groups": groups if isinstance(groups, list) else [],
        }

    async def _state_get_tool_result(self, request: CapabilityCallRequest) -> JsonValue:
        tool_name = _required_string(request.kwargs.get("tool_name"), "tool_name")
        results = request.state.get("tool_results")
        if not isinstance(results, dict):
            return None
        return results.get(tool_name)

    async def _state_get_messages(self, request: CapabilityCallRequest) -> JsonValue:
        messages = request.state.get("messages")
        return messages if isinstance(messages, list) else []

    async def _state_add_user_message(self, request: CapabilityCallRequest) -> JsonObject:
        content = _required_string(request.kwargs.get("content"), "content")
        message = _message_dict(
            role=Role.ROLE_USER,
            content=content,
            task_id=request.context.task_id,
        )
        messages = request.state.get("messages")
        if not isinstance(messages, list):
            messages = []
            request.state["messages"] = messages
        messages.append(message)
        return message

    async def _state_add_agent_message(self, request: CapabilityCallRequest) -> JsonObject:
        content = _required_string(request.kwargs.get("content"), "content")
        message = _message_dict(
            role=Role.ROLE_AGENT,
            content=content,
            task_id=request.context.task_id,
        )
        messages = request.state.get("messages")
        if not isinstance(messages, list):
            messages = []
            request.state["messages"] = messages
        messages.append(message)
        return message

    @staticmethod
    def _issue_platform_effect(
        request: CapabilityCallRequest,
        effect: PlatformEffect,
    ) -> _CapabilityResult:
        effect_id = str(uuid.uuid4())
        call_id = str(uuid.uuid4())
        context = request.context
        causation_id = context.source_tool_call_id or call_id
        envelope = PlatformEffectEnvelope(
            effect_id=effect_id,
            issued_at=datetime.now(UTC),
            origin=PlatformEffectOrigin(
                capability_call_id=call_id,
                causation_id=causation_id,
                capability_name=request.name,
                execution_identity_sha256=execution_identity_digest(context),
                company_id=context.company_id,
                flow_id=context.flow_id,
                branch_id=context.branch_id,
                session_id=context.session_id,
                task_id=context.task_id,
                context_id=context.context_id,
                source_node_id=context.source_node_id,
                source_tool_call_id=context.source_tool_call_id,
            ),
            effect=effect,
        )
        result: JsonObject = {
            "issued": True,
            "effect_id": effect_id,
            "kind": effect.kind,
            "capability_call_id": call_id,
        }
        return _CapabilityResult(result=result, platform_effects=[envelope])

    async def _ui_render(self, request: CapabilityCallRequest) -> _CapabilityResult:
        return self._issue_platform_effect(
            request,
            FlowUIRender.model_validate(
                {
                    "slot_id": _required_string(request.kwargs.get("slot_id"), "slot_id"),
                    "blocks": _optional_array(request.kwargs.get("blocks"), "blocks"),
                }
            ),
        )

    async def _ui_navigate(self, request: CapabilityCallRequest) -> _CapabilityResult:
        return self._issue_platform_effect(
            request,
            FlowUINavigate(page_id=_required_string(request.kwargs.get("page_id"), "page_id")),
        )

    async def _state_extract_json(self, request: CapabilityCallRequest) -> JsonValue:
        text = _required_string(request.kwargs.get("text"), "text")
        fenced = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
        candidates = [fenced.group(1)] if fenced else []
        candidates.append(text)
        for candidate in candidates:
            stripped = candidate.strip()
            if not stripped:
                continue
            try:
                return parse_json_value(stripped, "state.extract_json.result")
            except ValueError:
                continue
        return None

    async def _channel_send(self, request: CapabilityCallRequest) -> JsonObject:
        content = _required_string(request.kwargs.get("content"), "content")
        message = await self._state_add_agent_message(
            request.model_copy(update={"kwargs": {"content": content}})
        )
        return {"queued": True, "message": message}

    async def _channel_send_with_buttons(self, request: CapabilityCallRequest) -> _CapabilityResult:
        content = _required_string(request.kwargs.get("content"), "content")
        buttons = _optional_array(request.kwargs.get("buttons"), "buttons")
        button_labels: list[str] = []
        if buttons is not None:
            for button in buttons:
                if not isinstance(button, str):
                    raise TypeError("buttons must be array of strings")
                button_labels.append(button)
        if buttons is None:
            raise TypeError("buttons must be array of strings")
        message = await self._state_add_agent_message(
            request.model_copy(update={"kwargs": {"content": content}})
        )
        issued = self._issue_platform_effect(
            request,
            FlowUIRender(
                slot_id=CONVERSATION_SLOT_ID,
                blocks=[
                    FlowUISuggestedPrompts(
                        block_id="suggested-prompts",
                        items=button_labels,
                    )
                ],
            ),
        )
        return _CapabilityResult(
            result={"queued": True, "message": message},
            platform_effects=issued.platform_effects,
        )

    async def _flow_ask_user(self, request: CapabilityCallRequest) -> JsonValue:
        question = _required_string(request.kwargs.get("question"), "question")
        raise _CapabilityInterruptFromTool(
            {
                "kind": "user_message",
                "body": {
                    "kind": "user_message",
                    "question": question,
                },
            }
        )

    async def _llm_complete(self, request: CapabilityCallRequest) -> JsonObject:
        prompt = _required_string(request.kwargs.get("prompt"), "prompt")
        system = _optional_string(request.kwargs.get("system"), "system")
        provider = _optional_string(request.kwargs.get("provider"), "provider")
        model = _optional_string(request.kwargs.get("model"), "model")
        max_output_tokens = _optional_int(
            request.kwargs.get("max_output_tokens"),
            "max_output_tokens",
        )
        async with capability_context(request.context):
            return await invoke_llm_complete(
                self._text_transform_service,
                prompt=prompt,
                system=system,
                provider=provider,
                model=model,
                max_output_tokens=max_output_tokens,
            )

    async def _text_summarize(self, request: CapabilityCallRequest) -> JsonObject:
        text = _required_string(request.kwargs.get("text"), "text")
        instruction = _optional_string(request.kwargs.get("instruction"), "instruction")
        provider = _optional_string(request.kwargs.get("provider"), "provider")
        model = _optional_string(request.kwargs.get("model"), "model")
        max_output_tokens = _optional_int(
            request.kwargs.get("max_output_tokens"),
            "max_output_tokens",
        )
        async with capability_context(request.context):
            return await invoke_text_summarize(
                self._text_transform_service,
                text=text,
                instruction=instruction,
                provider=provider,
                model=model,
                max_output_tokens=max_output_tokens,
            )

    async def _text_format_markdown(self, request: CapabilityCallRequest) -> JsonObject:
        text = _required_string(request.kwargs.get("text"), "text")
        async with capability_context(request.context):
            return await invoke_text_format_markdown(
                self._text_transform_service,
                text=text,
            )

    async def _voice_transcribe_audio(self, request: CapabilityCallRequest) -> JsonObject:
        file_id = _required_string(request.kwargs.get("file_id"), "file_id")
        language = _optional_string(request.kwargs.get("language"), "language")
        provider = _optional_string(request.kwargs.get("provider"), "provider")
        model = _optional_string(request.kwargs.get("model"), "model")

        async with capability_context(request.context) as context:
            company = require_active_company()
            record = await self._require_authorized_file(request, file_id)
            handle = await FileGate(self._authz_service).open_record(
                record,
                self._execution_file_principal(request),
            )
            audio_bytes = await handle.read_bytes()

            result = await transcribe_audio_bytes(
                company_id=company.company_id,
                audio_bytes=audio_bytes,
                file_name=record.original_name,
                content_type=record.content_type,
                override=SpeechOverride(
                    provider=_speech_provider(provider),
                    model=model,
                    language=language,
                ),
                language=language,
            )

            try:
                audio_seconds = await probe_audio_duration_seconds_from_upload(
                    data=audio_bytes,
                    file_name=record.original_name,
                )
            except ValueError:
                audio_seconds = 0.0
            if audio_seconds > 0:
                await record_stt_usage_span(
                    user=context.user,
                    company=company,
                    provider=result.provider,
                    audio_seconds=audio_seconds,
                    cost_origin=COST_ORIGIN_PLATFORM,
                    extra_attributes={
                        "endpoint": "sandbox.capability.voice.transcribe_audio",
                        "file_id": file_id,
                    },
                )

        return {"text": result.text or ""}

    async def _voice_synthesize_speech(self, request: CapabilityCallRequest) -> JsonObject:
        text = _required_string(request.kwargs.get("text"), "text")
        voice = _optional_string(request.kwargs.get("voice"), "voice")
        language = _optional_string(request.kwargs.get("language"), "language")
        provider = _optional_string(request.kwargs.get("provider"), "provider")
        model = _optional_string(request.kwargs.get("model"), "model")
        response_format = _optional_string(request.kwargs.get("response_format"), "response_format")
        file_name = _optional_string(request.kwargs.get("file_name"), "file_name")

        async with capability_context(request.context) as context:
            company = require_active_company()
            result = await synthesize_speech_audio(
                company_id=company.company_id,
                text=text,
                override=SpeechOverride(
                    provider=_speech_provider(provider),
                    model=model,
                    voice=voice,
                    language=language,
                    response_format=_speech_response_format(response_format),
                ),
            )

            ext = result.response_format or "wav"
            original_name = file_name if file_name else f"tts_{uuid.uuid4().hex[:12]}.{ext}"
            spec = FileCreateSpec(
                source_kind=FileSourceKind.GENERATED_EPHEMERAL,
                source_ref=FileSourceRef(),
                retention=default_retention_for_source(FileSourceKind.GENERATED_EPHEMERAL),
                post_create=FilePostCreate(is_public=False),
            )
            record = await self._files_service.create(
                spec=spec,
                data=result.audio_bytes,
                original_name=original_name,
                content_type=result.mime_type,
            )
            await record_tts_usage_span(
                user=context.user,
                company=company,
                provider=result.provider,
                char_count=len(text),
                cost_origin=COST_ORIGIN_PLATFORM,
                extra_attributes={
                    "endpoint": "sandbox.capability.voice.synthesize_speech",
                    "file_id": record.file_id,
                },
            )

        return {"file_id": record.file_id}

    def codegen_documentation(
        self, manifest: CapabilityManifest, *, task: str, language: CapabilityLanguage, limit: int,
    ) -> str:
        """Select whole SDK entries from the exact manifest published with this function."""
        identifiers = re.compile(r"\w+(?:\.\w+)+")
        names = set(identifiers.findall(task.casefold()))
        words = {m.group() for m in re.finditer(r"[^\W_]{3,}", identifiers.sub(" ", task.casefold()))}
        words.difference_update({"and", "the", "this", "that", "for", "with", "from", "into", "для", "или", "как", "что"})
        words.update([word + "s" for word in words if word.isascii() and word.isalpha()])
        if "://" in task:
            words.add("http")

        # Weight uncommon terms in this particular authorized catalog. The same query
        # can rank differently for companies with different tools.
        frequency: Counter[str] = Counter()
        matches: dict[str, tuple[set[str], set[str]]] = {}
        for cap in manifest.capabilities:
            title = words.intersection(re.findall(r"[^\W_]+", f"{cap.name} {cap.title}".casefold()))
            description = words.intersection(re.findall(r"[^\W_]+", cap.description.casefold()))
            frequency.update(title | description)
            matches[cap.name] = title, description - title
        weights = {word: log(1 + len(matches) / count) for word, count in frequency.items()}

        def relevance(cap: CapabilityDefinition) -> tuple[bool, float, str]:
            namespace, method = sdk_binding(cap)
            label = f"{namespace}.{self._language_method_name(language, method)}".casefold()
            exact = label in names or cap.name.casefold() in names
            title, description = matches[cap.name]
            score = 2 * sum(weights[w] for w in sorted(title)) + sum(weights[w] for w in sorted(description))
            return not exact, -score, cap.name

        # Keep signatures of explicitly requested methods ahead of all extended examples.
        entries: list[str] = []
        remaining = limit
        ranked = sorted(((relevance(cap), cap) for cap in manifest.capabilities), key=lambda item: item[0])
        explicit_count = sum(not score[0] for score, _ in ranked)
        details: list[tuple[int, CapabilitySdkMethodDocumentation]] = []
        others: list[str] = []
        for (implicit, negative_weight, _), cap in ranked:
            namespace, method = sdk_binding(cap)
            label = f"{namespace}.{self._language_method_name(language, method)}"
            if implicit and (negative_weight == 0 or len(details) >= 16):
                others.append(label)
                continue
            doc = self._sdk_method_doc(cap, language=language)
            signature = doc.signature
            cost = len(signature) + (2 if entries else 0)
            if cost > remaining:
                continue
            details.append((len(entries), doc))
            entries.append(signature)
            remaining -= cost
        for index, doc in details[:max(explicit_count, 4)]:
            for extra in (doc.insert_text, doc.documentation):
                if len(extra) + 1 <= remaining:
                    entries[index] += "\n" + extra
                    remaining -= len(extra) + 1
        for label in others:
            cost = len(label) + (2 if entries else 0)
            if cost <= remaining:
                entries.append(label)
                remaining -= cost
        return "\n\n".join(entries)

    @staticmethod
    def codegen_manifest(manifest: CapabilityManifest, language: CapabilityLanguage) -> CapabilityManifest:
        return CapabilityManifest(version=manifest.version, capabilities=[
            cap for cap in manifest.capabilities
            if language in cap.languages
            and cap.name not in {"sandbox.codegen", "tools.sandbox_codegen", "platform.request", "tools.call"}
            and not cap.name.startswith("tools.local_")
        ])

    async def _sandbox_codegen(self, request: CapabilityCallRequest) -> JsonObject:
        args = SandboxCodegenCapabilityArgs.model_validate(request.kwargs)
        async with capability_context(request.context):
            docs = ""
            manifest = CapabilityManifest(version="capabilities.v1")
            if args.task is not None:
                claims = verify_execution_token(request.context.execution_token)
                # An empty grant allows generated code to call no capabilities.
                scoped = await self.manifest(names=frozenset(claims.allowed_capabilities))
                manifest = self.codegen_manifest(scoped, args.language)
                docs = self.codegen_documentation(
                    manifest, task=args.task, language=args.language, limit=args.max_doc_chars,
                )
            return await invoke_sandbox_codegen(
                request, args=args, llm_runtime=self._llm_runtime, llm=self._llm,
                code_service=self._code_service, gateway=self.call, manifest=manifest, docs=docs,
                cancellation=TaskCancellation(request.context.company_id, request.context.task_id, self._redis_client),
            )

    async def _tools_call(self, request: CapabilityCallRequest) -> JsonValue:
        tool_id = _required_string(request.kwargs.get("tool_id"), "tool_id")
        arguments_raw = request.kwargs.get("arguments")
        if not isinstance(arguments_raw, dict):
            raise TypeError("arguments must be object")

        payload: JsonObject = {
            "context": require_json_object(
                request.context.model_dump(mode="json"),
                "tools.call.context",
            ),
            "tool_id": tool_id,
            "arguments": arguments_raw,
            "state": request.state,
        }
        # Как у Sandbox: один tool (image edit / read_file + summarization) может
        # идти дольше 120s; лимит = оставшийся TTL execution token, не хардкод.
        claims = verify_execution_token(request.context.execution_token)
        tool_runtime_timeout = max(1.0, float(claims.exp) - datetime.now(UTC).timestamp())
        async with capability_context(request.context):
            raw_response = await self._service_client.post(
                "flows",
                "/flows/api/v1/tool-runtime/call",
                json=payload,
                timeout=tool_runtime_timeout,
            )

        response = require_json_object(raw_response, "flows tool-runtime response")

        returned_state = response.get("state")
        if isinstance(returned_state, dict):
            request.state.clear()
            request.state.update(returned_state)

        status = response.get("status")
        if status == "interrupt":
            interrupt = require_json_object(
                response.get("interrupt"),
                "flows tool-runtime interrupt",
            )
            raise _CapabilityInterruptFromTool(interrupt)
        if status != "ok":
            raise RuntimeError(f"flows tool-runtime returned invalid status: {status!r}")
        return response.get("result")

    def _reject_positional_args(self, request: CapabilityCallRequest) -> None:
        if request.args:
            raise ValueError(f"Capability {request.name} accepts keyword arguments only")
