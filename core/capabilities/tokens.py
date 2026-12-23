"""Подпись и проверка execution token (Ed25519) для sandbox capability calls."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import ClassVar

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)
from pydantic import BaseModel, ConfigDict, Field

from core.capabilities.models import CapabilityExecutionContext
from core.config import get_settings
from core.models.flow_speech_settings import FlowSpeechSettings

_ED25519_DERIVATION_CONTEXT = b"platform.capability.execution_token.ed25519.v1"
SANDBOX_CAPABILITY_TOKEN_AUDIENCE = "sandbox.capability"


class SignedClaims(BaseModel):
    """Strict, expiring envelope. Each caller verifies its own audience and schema."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")
    exp: int = Field(..., gt=0)


class CapabilityExecutionTokenClaims(SignedClaims):
    """Claims, которые подписывает flows перед запуском в sandbox."""

    company_id: str = Field(..., min_length=1)
    user_id: str | None = None
    flow_id: str = Field(..., min_length=1)
    branch_id: str = Field(..., min_length=1)
    session_id: str = Field(..., min_length=1)
    task_id: str = Field(..., min_length=1)
    context_id: str = Field(..., min_length=1)
    channel: str = Field(..., min_length=1)
    request_id: str | None = None
    durable_execution_branch_id: str | None = Field(default=None, min_length=1)
    durable_node_schedule_sequence: int | None = Field(default=None, ge=0)
    durable_superstep_sequence: int | None = Field(default=None, ge=0)
    source_node_id: str | None = Field(default=None, min_length=1)
    source_tool_call_id: str | None = Field(default=None, min_length=1)
    namespace: str | None = Field(default=None, min_length=1)
    speech: FlowSpeechSettings | None = None
    allowed_capabilities: list[str] = Field(default_factory=list)
    restrict_capabilities: bool = False
    max_calls: int = Field(default=0, ge=0)
    approved_argument_hash: str | None = Field(default=None, min_length=1)
    audience: str = Field(default=SANDBOX_CAPABILITY_TOKEN_AUDIENCE, min_length=1)
    test_scope: str | None = Field(default=None, min_length=1)


def derive_execution_token_keypair_from_secret(secret: str) -> tuple[str, str]:
    """Детерминированно выводит (private_key_b64, public_key_b64) Ed25519 из строки секрета."""
    normalized = secret.strip()
    if not normalized:
        raise ValueError("secret must be non-empty to derive execution token keypair")
    seed = hmac.new(
        normalized.encode("utf-8"),
        _ED25519_DERIVATION_CONTEXT,
        hashlib.sha256,
    ).digest()
    private_key = Ed25519PrivateKey.from_private_bytes(seed)
    public_bytes = private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return _b64url_encode(seed), _b64url_encode(public_bytes)


def derive_ed25519_public_key_b64(private_key_b64: str) -> str:
    """Возвращает base64url публичного ключа Ed25519 по base64url 32-байтного seed."""
    private_key = _decode_private_key(private_key_b64)
    public_bytes = private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return _b64url_encode(public_bytes)


def active_execution_token_public_key_b64() -> str:
    """Возвращает актуальный base64url публичного ключа Ed25519 текущих настроек процесса."""
    public_bytes = _verifying_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return _b64url_encode(public_bytes)


def sign_sandbox_request(scope: str, payload: str) -> dict[str, str]:
    """Bind the exact serialized request to its endpoint and a short validity window."""
    message = f"{scope}\n{int(time.time()) + 120}\n{payload}"
    return {"message": message, "signature": _b64url_encode(_signing_key().sign(message.encode()))}


def issue_execution_token(claims: SignedClaims) -> str:
    payload = claims.model_dump(mode="json", exclude_none=True)
    if isinstance(claims, CapabilityExecutionTokenClaims):
        if not claims.restrict_capabilities:
            payload.pop("restrict_capabilities", None)
            if not claims.allowed_capabilities:
                payload.pop("allowed_capabilities", None)
        if not claims.max_calls:
            payload.pop("max_calls", None)
        if claims.audience == SANDBOX_CAPABILITY_TOKEN_AUDIENCE:
            payload.pop("audience", None)
    payload_bytes = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload_part = _b64url_encode(payload_bytes)
    signature_bytes = _signing_key().sign(payload_part.encode("ascii"))
    signature_part = _b64url_encode(signature_bytes)
    return f"{payload_part}.{signature_part}"


def verify_execution_token(token: str) -> CapabilityExecutionTokenClaims:
    return verify_execution_claims(token, CapabilityExecutionTokenClaims)


def verify_execution_claims[T: SignedClaims](token: str, schema: type[T]) -> T:
    """Verify the envelope before decoding the audience-specific payload."""
    parts = token.split(".")
    if len(parts) != 2:
        raise ValueError("Invalid execution token format")
    payload_part, signature_part = parts
    signature_bytes = _b64url_decode(signature_part)
    if len(signature_bytes) != 64:
        raise ValueError("Invalid execution token signature")
    try:
        _verifying_key().verify(signature_bytes, payload_part.encode("ascii"))
    except InvalidSignature as exc:
        raise ValueError("Invalid execution token signature") from exc
    payload_bytes = _b64url_decode(payload_part)
    claims = schema.model_validate_json(payload_bytes)
    if claims.exp < int(time.time()):
        raise ValueError("Execution token expired")
    return claims


def assert_capability_allowed(
    claims: CapabilityExecutionTokenClaims,
    capability_name: str,
) -> None:
    if not claims.allowed_capabilities and not claims.restrict_capabilities:
        return
    if capability_name not in claims.allowed_capabilities:
        raise ValueError(
            f"Capability not allowed by execution token: {capability_name}"
        )


def verify_execution_context(context: CapabilityExecutionContext) -> CapabilityExecutionTokenClaims:
    claims = verify_execution_token(context.execution_token)
    if claims.audience != SANDBOX_CAPABILITY_TOKEN_AUDIENCE:
        raise ValueError(
            f"Invalid execution token audience: {claims.audience!r}"
        )
    mismatches: list[str] = []
    if claims.company_id != context.company_id:
        mismatches.append("company_id")
    if claims.user_id != context.user_id:
        mismatches.append("user_id")
    if claims.flow_id != context.flow_id:
        mismatches.append("flow_id")
    if claims.branch_id != context.branch_id:
        mismatches.append("branch_id")
    if claims.session_id != context.session_id:
        mismatches.append("session_id")
    if claims.task_id != context.task_id:
        mismatches.append("task_id")
    if claims.context_id != context.context_id:
        mismatches.append("context_id")
    if claims.channel != context.channel:
        mismatches.append("channel")
    if claims.request_id != context.request_id:
        mismatches.append("request_id")
    if claims.durable_execution_branch_id != context.durable_execution_branch_id:
        mismatches.append("durable_execution_branch_id")
    if claims.durable_node_schedule_sequence != context.durable_node_schedule_sequence:
        mismatches.append("durable_node_schedule_sequence")
    if claims.durable_superstep_sequence != context.durable_superstep_sequence:
        mismatches.append("durable_superstep_sequence")
    if claims.source_node_id != context.source_node_id:
        mismatches.append("source_node_id")
    if claims.source_tool_call_id != context.source_tool_call_id:
        mismatches.append("source_tool_call_id")
    if claims.namespace != context.namespace:
        mismatches.append("namespace")
    if mismatches:
        joined = ", ".join(mismatches)
        raise ValueError(f"Execution token context mismatch: {joined}")
    return claims


def execution_identity_digest(context: CapabilityExecutionContext) -> str:
    """Детерминированный digest идентичности исполнения для binding platform effects.

    Вход — только инвариантные поля логического исполнения: они одинаковы в pass
    постановки lease и в pass верификации durable-resume. Токен, request_id, channel,
    exp, user_id и durable-счётчики прогресса меняются между проходами и в digest
    не входят; набор полей совпадает с identity-полями PlatformEffectOrigin.
    """
    payload = {
        "company_id": context.company_id,
        "flow_id": context.flow_id,
        "branch_id": context.branch_id,
        "session_id": context.session_id,
        "task_id": context.task_id,
        "context_id": context.context_id,
        "source_node_id": context.source_node_id,
        "source_tool_call_id": context.source_tool_call_id,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def execution_token_exp(ttl_seconds: int) -> int:
    if ttl_seconds <= 0:
        raise ValueError("ttl_seconds must be positive")
    return int(time.time()) + ttl_seconds


def _decode_private_key(encoded: str) -> Ed25519PrivateKey:
    raw = _b64url_decode(encoded.strip())
    if len(raw) != 32:
        raise ValueError("Ed25519 execution_token_private_key must decode to 32 raw bytes")
    return Ed25519PrivateKey.from_private_bytes(raw)


def _decode_public_key(encoded: str) -> Ed25519PublicKey:
    raw = _b64url_decode(encoded.strip())
    if len(raw) != 32:
        raise ValueError("Ed25519 execution_token_public_key must decode to 32 raw bytes")
    return Ed25519PublicKey.from_public_bytes(raw)


def _signing_key() -> Ed25519PrivateKey:
    settings = get_settings()
    configured_private = settings.sandbox_exec.execution_token_private_key.strip()
    if configured_private:
        private_key = _decode_private_key(configured_private)
        configured_public = settings.sandbox_exec.execution_token_public_key.strip()
        if configured_public:
            expected_pub = private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
            actual_pub = _decode_public_key(configured_public).public_bytes(
                Encoding.Raw, PublicFormat.Raw
            )
            if not hmac.compare_digest(expected_pub, actual_pub):
                raise ValueError(
                    "sandbox_exec.execution_token_public_key does not match execution_token_private_key"
                )
        return private_key
    if settings.server.env == "production":
        raise ValueError(
            "sandbox_exec.execution_token_private_key is required to issue execution tokens in production"
        )
    fallback_secret = settings.auth.jwt_secret_key or settings.auth.secret_key
    if fallback_secret is None or not fallback_secret.strip():
        raise ValueError(
            "sandbox_exec.execution_token_private_key or auth.jwt_secret_key is required for execution tokens"
        )
    seed = hmac.new(
        fallback_secret.encode("utf-8"),
        _ED25519_DERIVATION_CONTEXT,
        hashlib.sha256,
    ).digest()
    private_key = Ed25519PrivateKey.from_private_bytes(seed)
    _ = private_key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    return private_key


def _verifying_key() -> Ed25519PublicKey:
    settings = get_settings()
    configured_public = settings.sandbox_exec.execution_token_public_key.strip()
    configured_private = settings.sandbox_exec.execution_token_private_key.strip()
    if configured_public:
        public_key = _decode_public_key(configured_public)
        if configured_private:
            expected_pub = (
                _decode_private_key(configured_private)
                .public_key()
                .public_bytes(Encoding.Raw, PublicFormat.Raw)
            )
            actual_pub = public_key.public_bytes(Encoding.Raw, PublicFormat.Raw)
            if not hmac.compare_digest(expected_pub, actual_pub):
                raise ValueError(
                    "sandbox_exec.execution_token_public_key does not match execution_token_private_key"
                )
        return public_key
    return _signing_key().public_key()


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64url_decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode((value + padding).encode("ascii"))
