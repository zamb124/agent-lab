"""Контракты инструментов, публикации и исполнения программ Sandbox."""

from __future__ import annotations

from typing import Annotated, ClassVar, Literal, Self, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from core.capabilities.debug import DebugSession
from core.capabilities.diagnostic import CapabilityLanguage as CapabilityLanguage
from core.capabilities.diagnostic import CodeExecutionErrorEnvelope as CodeExecutionErrorEnvelope
from core.types import JsonObject, JsonValue
from core.ui_document.protocol import FlowUIEvent
from core.utils.time import Instant

ProgramSource: TypeAlias = Annotated[str, StringConstraints(strip_whitespace=False)]
CAPABILITY_LANGUAGES: tuple[CapabilityLanguage, ...] = (
    "python",
    "javascript",
    "typescript",
    "go",
    "csharp",
)
CAPABILITY_LANGUAGE_SET: frozenset[str] = frozenset(CAPABILITY_LANGUAGES)


def match_capability_language(language: str) -> CapabilityLanguage | None:
    for known in CAPABILITY_LANGUAGES:
        if known == language:
            return known
    return None
CapabilityExecutionMode: TypeAlias = Literal["sync", "async"]
CapabilityCallStatus: TypeAlias = Literal["ok", "interrupt"]
CodeExecutionStatus: TypeAlias = Literal["completed", "interrupted", "failed"]
CodeExecutionKind: TypeAlias = Literal["node", "tool"]
CodeSandboxProfile: TypeAlias = Literal["locked_down_v1"]
CodeSandboxNetworkMode: TypeAlias = Literal["capabilities_only"]
CodeSandboxFilesystemMode: TypeAlias = Literal["ephemeral_workspace"]


class CodeSandboxResourceLimits(BaseModel):
    """Resource limits declared for one sandbox execution."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    wall_time_limit_seconds: int = Field(..., gt=0)
    cpu_time_limit_seconds: int = Field(..., gt=0)
    memory_limit_mb: int = Field(..., gt=0)
    filesystem_limit_mb: int = Field(..., ge=0)
    stdout_stderr_limit_bytes: int = Field(..., gt=0)


class CodeSandboxNetworkPolicy(BaseModel):
    """Network egress contract for sandbox code."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    mode: CodeSandboxNetworkMode
    allowed_services: list[str] = Field(..., min_length=1)


class CodeSandboxFilesystemPolicy(BaseModel):
    """Filesystem contract for sandbox code."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    mode: CodeSandboxFilesystemMode
    read_only_root: bool
    writable_tmp: bool


class CodeSandboxPolicy(BaseModel):
    """Single explicit sandbox contract attached to every exec request."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    profile: CodeSandboxProfile
    limits: CodeSandboxResourceLimits
    network: CodeSandboxNetworkPolicy
    filesystem: CodeSandboxFilesystemPolicy
    allow_dynamic_code: bool
    allow_reflection: bool

    @model_validator(mode="after")
    def validate_locked_down(self) -> Self:
        if self.profile != "locked_down_v1":
            raise ValueError("sandbox.profile must be locked_down_v1")
        if self.network.mode != "capabilities_only":
            raise ValueError("sandbox.network.mode must be capabilities_only")
        if self.network.allowed_services != ["sandbox"]:
            raise ValueError("sandbox.network.allowed_services must be ['sandbox']")
        if self.filesystem.mode != "ephemeral_workspace":
            raise ValueError("sandbox.filesystem.mode must be ephemeral_workspace")
        if not self.filesystem.read_only_root:
            raise ValueError("sandbox.filesystem.read_only_root must be true")
        if not self.filesystem.writable_tmp:
            raise ValueError("sandbox.filesystem.writable_tmp must be true")
        if self.allow_dynamic_code:
            raise ValueError("sandbox.allow_dynamic_code must be false")
        if self.allow_reflection:
            raise ValueError("sandbox.allow_reflection must be false")
        return self


def locked_down_code_sandbox_policy(
    *,
    wall_time_limit_seconds: int,
    cpu_time_limit_seconds: int,
    memory_limit_mb: int,
    filesystem_limit_mb: int,
    stdout_stderr_limit_bytes: int,
) -> CodeSandboxPolicy:
    """Build the explicit locked-down policy flows sends to code runners."""
    return CodeSandboxPolicy(
        profile="locked_down_v1",
        limits=CodeSandboxResourceLimits(
            wall_time_limit_seconds=wall_time_limit_seconds,
            cpu_time_limit_seconds=cpu_time_limit_seconds,
            memory_limit_mb=memory_limit_mb,
            filesystem_limit_mb=filesystem_limit_mb,
            stdout_stderr_limit_bytes=stdout_stderr_limit_bytes,
        ),
        network=CodeSandboxNetworkPolicy(
            mode="capabilities_only",
            allowed_services=["sandbox"],
        ),
        filesystem=CodeSandboxFilesystemPolicy(
            mode="ephemeral_workspace",
            read_only_root=True,
            writable_tmp=True,
        ),
        allow_dynamic_code=False,
        allow_reflection=False,
    )


SANDBOX_SERVICE = "sandbox"
SANDBOX_EXEC_PATH = "/sandbox/api/v1/exec"
SANDBOX_VALIDATE_PATH = "/sandbox/api/v1/validate"
SANDBOX_ANALYZE_PATH = "/sandbox/api/v1/analyze"
SANDBOX_CAPABILITIES_PREFIX = "/sandbox/api/v1/capabilities"
SANDBOX_CAPABILITY_CALL_PATH = f"{SANDBOX_CAPABILITIES_PREFIX}/call"
SANDBOX_GUEST_PREFIX = "/sandbox/api/v1/guest"
SANDBOX_LSP_PREFIX = "/sandbox/api/v1/lsp"

FLOW_EXECUTION_MAX_SECONDS = 3600
CODE_SANDBOX_CPU_TIME_LIMIT_SECONDS = 15
CODE_SANDBOX_DEFAULT_WALL_TIME_LIMIT_SECONDS = 120
CODE_SANDBOX_MEMORY_LIMIT_MB = 512
CODE_SANDBOX_FILESYSTEM_LIMIT_MB = 64
CODE_SANDBOX_STDOUT_STDERR_LIMIT_BYTES = 1_048_576
CODE_EXEC_HTTP_TIMEOUT_SLACK_SECONDS = 60.0


def function_sandbox_policy(wall_time_limit_seconds: int) -> CodeSandboxPolicy:
    """Ресурсы функции SDK одинаковы для публикации из редактора и codegen."""
    return locked_down_code_sandbox_policy(
        wall_time_limit_seconds=wall_time_limit_seconds,
        cpu_time_limit_seconds=min(CODE_SANDBOX_CPU_TIME_LIMIT_SECONDS, wall_time_limit_seconds),
        memory_limit_mb=CODE_SANDBOX_MEMORY_LIMIT_MB,
        filesystem_limit_mb=CODE_SANDBOX_FILESYSTEM_LIMIT_MB,
        stdout_stderr_limit_bytes=CODE_SANDBOX_STDOUT_STDERR_LIMIT_BYTES,
    )


def filter_capabilities_by_allowed(
    manifest: "CapabilityManifest",
    *,
    allowed_capabilities: list[str] | None,
    restrict_capabilities: bool = False,
) -> "CapabilityManifest":
    """Match the signed grant, including an explicit denial of all capabilities."""
    if not allowed_capabilities and not restrict_capabilities:
        return manifest
    allowed = set(allowed_capabilities or ())
    return CapabilityManifest(
        version=manifest.version,
        capabilities=[
            capability for capability in manifest.capabilities if capability.name in allowed
        ],
    )


class CapabilityDefinition(BaseModel):
    """Публичное описание одной platform capability."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    execution_mode: CapabilityExecutionMode = "async"
    input_schema: JsonObject = Field(default_factory=dict)
    output_schema: JsonObject = Field(default_factory=dict)
    languages: list[CapabilityLanguage] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    sdk_namespace: str | None = Field(default=None, min_length=1)
    sdk_method: str | None = Field(default=None, min_length=1)
    tool_id: str | None = Field(default=None, min_length=1)

    def require_tool_id(self) -> str:
        if self.tool_id is None:
            raise ValueError(f"Missing tool binding for {self.name}")
        return self.tool_id


class CapabilityManifest(BaseModel):
    """Версионированный manifest capabilities для sandbox SDK."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    version: str = Field(..., min_length=1)
    capabilities: list[CapabilityDefinition] = Field(default_factory=list)


class CapabilitySchemaFieldDocumentation(BaseModel):
    """Описанное поле JSON Schema для capability docs/autocomplete."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    path: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    type: str = Field(..., min_length=1)
    required: bool = False
    description: str = ""
    has_default: bool = False
    default_value: JsonValue = None
    enum_values: list[JsonValue] | None = None


class CapabilitySdkUsage(BaseModel):
    """Общий фрагмент справки для редактора и Codegen."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    label: str = Field(..., min_length=1)
    signature: str = Field(..., min_length=1)
    insert_text: str = Field(..., min_length=1)
    documentation: str = Field(..., min_length=1)


class CapabilitySdkMethodDocumentation(CapabilitySdkUsage):
    """Языковой SDK method, построенный из capability manifest."""

    capability_name: str = Field(..., min_length=1)
    namespace: str = Field(..., min_length=1)
    method: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    tags: list[str] = Field(default_factory=list)
    input_schema: JsonObject = Field(default_factory=dict)
    output_schema: JsonObject = Field(default_factory=dict)
    input_fields: list[CapabilitySchemaFieldDocumentation] = Field(default_factory=list)
    output_fields: list[CapabilitySchemaFieldDocumentation] = Field(default_factory=list)


class CapabilityNamespaceDocumentation(BaseModel):
    """SDK namespace для языка: files/http/tools/..."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1)
    type: str = Field(..., min_length=1)
    methods: list[str] = Field(default_factory=list)
    capability_names: list[str] = Field(default_factory=list)


class CapabilityDocumentation(BaseModel):
    """Документация capability API, построенная из manifest."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    version: str = Field(..., min_length=1)
    markdown: str = Field(..., min_length=1)
    language: CapabilityLanguage | None = None
    namespaces: list[CapabilityNamespaceDocumentation] = Field(default_factory=list)
    capabilities: list[CapabilitySdkMethodDocumentation] = Field(default_factory=list)


class CapabilityExecutionContext(BaseModel):
    """Доверенный контекст текущего вызова capability."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    execution_token: str = Field(..., min_length=1)
    company_id: str = Field(..., min_length=1)
    public_embed_session_id: str | None = Field(default=None, min_length=1)
    user_id: str | None = None
    flow_id: str = Field(..., min_length=1)
    branch_id: str = Field(..., min_length=1)
    session_id: str = Field(..., min_length=1)
    task_id: str = Field(..., min_length=1)
    context_id: str = Field(..., min_length=1)
    channel: str = Field(..., min_length=1)
    request_id: str | None = None
    trace_id: str | None = None
    durable_execution_branch_id: str | None = Field(default=None, min_length=1)
    durable_node_schedule_sequence: int | None = Field(default=None, ge=0)
    durable_superstep_sequence: int | None = Field(default=None, ge=0)
    source_node_id: str | None = Field(default=None, min_length=1)
    source_tool_call_id: str | None = Field(default=None, min_length=1)
    namespace: str | None = Field(
        default=None,
        min_length=1,
        description="Active platform namespace for ServiceClient X-Platform-Namespace (wiki, documents, …).",
    )


class CapabilityInvocation(BaseModel):
    """Программа передаёт только данные вызова."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1)
    args: list[JsonValue] = Field(default_factory=list)
    kwargs: JsonObject = Field(default_factory=dict)
    state: JsonObject = Field(default_factory=dict)


class ReadRoute(BaseModel, extra="forbid", frozen=True):
    owner: str
    fingerprint: str = Field(pattern="^[a-f0-9]{64}$")
    target: str | None = None
    partition_field: str | None = None


class ToolRoutes(BaseModel, extra="forbid"):
    flows: list[str]
    platform: list[str]
    reads: dict[str, ReadRoute]
    aliases: dict[str, str]
    standalone: list[CapabilityDefinition]


class DelegatedRead(BaseModel, extra="forbid", frozen=True):
    """One signed OAuth read. No execution token, graph state or client bearer."""
    operation: str
    fingerprint: str = Field(pattern="^[a-f0-9]{64}$")
    request_id: str = Field(pattern="^[a-f0-9]{32}$")
    grant_key: str = Field(pattern="^mcp:oauth:grant:[a-f0-9]{64}$")
    issuer: str
    company_id: str
    user_id: str
    namespace: str
    trace_id: str
    expires: int
    kwargs: JsonObject


class CapabilityCallRequest(CapabilityInvocation):
    """Контекст добавляет доверенная сторона исполнения."""

    context: CapabilityExecutionContext


class CapabilityInterruptEnvelope(BaseModel):
    """Языконезависимое представление FlowInterrupt."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    kind: str = Field(..., min_length=1)
    body: JsonObject = Field(default_factory=dict)
    correlation_id: str | None = Field(default=None, min_length=1)


# Sandbox-код меняет интерфейс теми же событиями, что и tools агента: render/navigate.
PlatformEffect = FlowUIEvent


class PlatformEffectOrigin(BaseModel):
    """Cryptographic/scope binding issued only by the capability gateway."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    issuer: Literal["linnex.sandbox"] = "linnex.sandbox"
    capability_call_id: str = Field(..., min_length=1)
    causation_id: str = Field(..., min_length=1)
    capability_name: str = Field(..., min_length=1)
    execution_identity_sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")
    company_id: str = Field(..., min_length=1)
    flow_id: str = Field(..., min_length=1)
    branch_id: str = Field(..., min_length=1)
    session_id: str = Field(..., min_length=1)
    task_id: str = Field(..., min_length=1)
    context_id: str = Field(..., min_length=1)
    source_node_id: str | None = Field(default=None, min_length=1)
    source_tool_call_id: str | None = Field(default=None, min_length=1)


class PlatformEffectEnvelope(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    effect_id: str = Field(..., min_length=1)
    issued_at: Instant
    origin: PlatformEffectOrigin
    effect: PlatformEffect


class CapabilityCallResponse(BaseModel):
    """Ответ capability gateway."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    status: CapabilityCallStatus
    result: JsonValue = None
    state: JsonObject | None = None
    interrupt: CapabilityInterruptEnvelope | None = None
    platform_effects: list[PlatformEffectEnvelope] = Field(default_factory=list)


class CodeExecutionRequest(BaseModel):
    """Одно назначение опубликованной программы компании."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    debug: DebugSession | None = None
    program_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    env: dict[str, str] = Field(default_factory=dict)
    args: JsonObject = Field(default_factory=dict)
    state: JsonObject = Field(default_factory=dict)
    metadata: JsonObject = Field(default_factory=dict)
    context: CapabilityExecutionContext
    timeout_seconds: int = Field(gt=0, le=600, strict=True)


class CodeValidationRequest(BaseModel):
    """Подготовка и публикация функции без исполнения бизнес-логики."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    debug: bool = False
    kind: CodeExecutionKind
    language: CapabilityLanguage
    code: ProgramSource = Field(..., min_length=1)
    entrypoint: str | None = Field(default=None, min_length=1)
    wall_time_limit_seconds: int = Field(..., gt=0)
    sandbox: CodeSandboxPolicy
    context: CapabilityExecutionContext
    capability_manifest: CapabilityManifest

    @model_validator(mode="after")
    def validate_sandbox_wall_time(self) -> Self:
        if self.sandbox.limits.wall_time_limit_seconds != self.wall_time_limit_seconds:
            raise ValueError(
                "wall_time_limit_seconds must match sandbox.limits.wall_time_limit_seconds"
            )
        return self


class CodeExecutionLogRecord(BaseModel):
    """Лог, собранный внутри sandbox runner."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    level: Literal["debug", "info", "warning", "error"]
    message: str = Field(..., min_length=1)
    fields: JsonObject = Field(default_factory=dict)


class CodeExecutionResponse(BaseModel):
    """Ответ language runner после завершения пользовательского кода."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    status: CodeExecutionStatus
    result: JsonValue = None
    state: JsonObject = Field(default_factory=dict)
    state_returned: bool = False
    interrupt: CapabilityInterruptEnvelope | None = None
    error: CodeExecutionErrorEnvelope | None = None
    logs: list[CodeExecutionLogRecord] = Field(default_factory=list)
    platform_effects: list[PlatformEffectEnvelope] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_result(self) -> Self:
        if (self.status == "failed") != (self.error is not None):
            raise ValueError("Expected an error only on failure")
        if (self.status == "interrupted") != (self.interrupt is not None):
            raise ValueError("Expected an interrupt only on suspension")
        return self


class CodeValidationResponse(BaseModel):
    """Подготовленная программа либо диагностика сборки."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    valid: bool
    program_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    error: CodeExecutionErrorEnvelope | None = None
    warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_publication(self) -> Self:
        if self.valid != (self.program_id is not None) or self.valid == (self.error is not None):
            raise ValueError("expected a published program or a validation error")
        return self

    def invocation(self, *, args: JsonObject, state: JsonObject, context: CapabilityExecutionContext, timeout_seconds: int) -> CodeExecutionRequest:
        if self.program_id is None:
            raise ValueError("program is not published")
        return CodeExecutionRequest(
            program_id=self.program_id, args=args, state=state, context=context, timeout_seconds=timeout_seconds,
        )


class LspWorkspaceFile(BaseModel):
    """Один файл virtual workspace для language server."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    path: str = Field(..., min_length=1)
    content: str


class LspWorkspace(BaseModel):
    """Набор language-native файлов: SDK stubs + user source + конфиг LS."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    language: CapabilityLanguage
    language_id: str = Field(..., min_length=1)
    document_path: str = Field(..., min_length=1)
    files: list[LspWorkspaceFile] = Field(..., min_length=1)


class CodeLspSessionCreateRequest(BaseModel):
    """Bootstrap LSP-сессии редактора code_node."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    language: CapabilityLanguage
    source: str
    parameters_schema: JsonObject = Field(default_factory=dict)
    variable_keys: list[str] = Field(default_factory=list)


class CodeLspSession(BaseModel):
    """Живая LSP-сессия: URIs workspace и путь WS JSON-RPC."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    session_id: str = Field(..., min_length=1)
    language: CapabilityLanguage
    language_id: str = Field(..., min_length=1)
    root_uri: str = Field(..., min_length=1)
    document_uri: str = Field(..., min_length=1)
    ws_path: str = Field(..., min_length=1)
