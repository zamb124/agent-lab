"""Подпись и проверка execution token (Ed25519) для sandbox capability calls."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import ClassVar

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from linnex_native import sign_payload, verify_signed_payload
from pydantic import BaseModel, ConfigDict, Field

from core.capabilities.models import CapabilityExecutionContext
from core.config import get_settings
from core.models.flow_speech_settings import FlowSpeechSettings
from core.search.public import PUBLIC_SEARCH_FLOW_ID
from core.secrets.signing import derive_execution_key
from core.secrets.signing import encode as _b64url_encode
from core.secrets.signing import private_key as _decode_private_key
from core.secrets.signing import public_key as _decode_public_key

SANDBOX_CAPABILITY_TOKEN_AUDIENCE = "sandbox.capability"


class SignedClaims(BaseModel):
    """Strict, expiring envelope. Each caller verifies its own audience and schema."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")
    exp: int = Field(..., gt=0)

    def expired(self) -> bool:
        return self.exp < int(time.time())


class CapabilityExecutionTokenClaims(SignedClaims):
    """Claims, которые подписывает flows перед запуском в sandbox."""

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
    # Opaque, invocation-local handle issued only by the owner of the saved program.
    tool_scope: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    approved_argument_hash: str | None = Field(default=None, min_length=1)
    audience: str = Field(default=SANDBOX_CAPABILITY_TOKEN_AUDIENCE, min_length=1)
    test_scope: str | None = Field(default=None, min_length=1)

    @property
    def is_search_attachment_reader(self) -> bool:
        return (self.public_embed_session_id is not None and self.user_id is not None
                and self.flow_id == PUBLIC_SEARCH_FLOW_ID and self.allowed_capabilities == ["tools.read_file"])


def derive_ed25519_public_key_b64(private_key_b64: str) -> str:
    """Возвращает base64url публичного ключа Ed25519 по base64url 32-байтного seed."""
    private_key = _decode_private_key(private_key_b64)
    public_bytes = private_key.public_key().public_bytes_raw()
    return _b64url_encode(public_bytes)


def active_execution_token_public_key_b64() -> str:
    """Возвращает актуальный base64url публичного ключа Ed25519 текущих настроек процесса."""
    public_bytes = _verifying_key().public_bytes_raw()
    return _b64url_encode(public_bytes)


def sign_sandbox_request(scope: str, payload: str) -> dict[str, str]:
    """Bind the exact serialized request to its endpoint and a short validity window."""
    message = f"{scope}\n{int(time.time()) + 120}\n{payload}"
    return {"message": message, "signature": _b64url_encode(_signing_key().sign(message.encode()))}


def issue_execution_token(claims: SignedClaims) -> str:
    return sign_claims(claims, _signing_key())


def sign_claims(claims: SignedClaims, issuer: Ed25519PrivateKey) -> str:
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
    if payload.get("audience") == "inference.execute":
        raise ValueError("Only Router can issue Inference permits")
    return sign_payload(issuer.private_bytes_raw(), payload_bytes)


def verify_execution_token(token: str) -> CapabilityExecutionTokenClaims:
    return verify_execution_claims(token, CapabilityExecutionTokenClaims)


def verify_execution_claims[T: SignedClaims](token: str, schema: type[T]) -> T:
    """Verify the envelope before decoding the audience-specific payload."""
    return verify_signed_claims(token, schema, _verifying_key())


def verify_signed_claims[T: SignedClaims](token: str, schema: type[T], issuer: Ed25519PublicKey) -> T:
    payload_bytes = verify_signed_payload(issuer.public_bytes_raw(), token)
    claims = schema.model_validate_json(payload_bytes)
    if claims.expired():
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
    if claims.public_embed_session_id != context.public_embed_session_id:
        mismatches.append("public_embed_session_id")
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
    if context.public_embed_session_id:
        payload["public_embed_session_id"] = context.public_embed_session_id
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def execution_token_exp(ttl_seconds: int) -> int:
    if ttl_seconds <= 0:
        raise ValueError("ttl_seconds must be positive")
    return int(time.time()) + ttl_seconds


def _signing_key() -> Ed25519PrivateKey:
    settings = get_settings()
    configured_private = settings.sandbox_exec.execution_token_private_key.strip()
    if configured_private:
        private_key = _decode_private_key(configured_private)
        configured_public = settings.sandbox_exec.execution_token_public_key.strip()
        if configured_public:
            expected_pub = private_key.public_key().public_bytes_raw()
            actual_pub = _decode_public_key(configured_public).public_bytes_raw()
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
    return derive_execution_key(fallback_secret)


def _verifying_key() -> Ed25519PublicKey:
    settings = get_settings()
    configured_public = settings.sandbox_exec.execution_token_public_key.strip()
    configured_private = settings.sandbox_exec.execution_token_private_key.strip()
    if configured_public and not configured_private:
        return _decode_public_key(configured_public)
    # The signing path validates any configured public half against its seed.
    return _signing_key().public_key()
