"""Issue one scoped session for a published conversation."""

from __future__ import annotations

import uuid
from datetime import timedelta

from core.authz.service import AuthzService
from core.context import get_context
from core.identity.embed_guest_turns import EMBED_SESSION_ID_METADATA_KEY
from core.identity.runtime_users import ensure_persisted_runtime_user
from core.models.context_models import EmbedExecution
from core.models.embed_models import EmbedConfig, EmbedStatus
from core.types import JsonObject
from core.utils.time import Instant, format_instant, utcnow
from core.utils.tokens import TokenData, TokenType, get_token_service


def generate_embed_session_id() -> str:
    return f"embsess_{uuid.uuid4().hex}"


def current_public_embed() -> EmbedExecution | None:
    context = get_context()
    return context.public_embed if context is not None else None


def public_embed_execution(token: TokenData) -> EmbedExecution | None:
    """Project only verified claims, never attach the bearer token to a Router request."""
    claims = token.metadata
    if token.token_type != TokenType.EMBED_SESSION or "public_embed_revision" not in claims:
        return None
    return EmbedExecution.model_validate({
        "embed_id": claims.get("embed_id"),
        "session_id": claims.get(EMBED_SESSION_ID_METADATA_KEY),
        "issuer": claims.get("issued_by"),
        "company_id": token.company_id,
        "visitor_id": token.user_id,
        "flow_id": claims.get("embed_flow_id"),
        "branch_id": claims.get("embed_branch_id"),
        "revision": claims.get("public_embed_revision"),
        "expires_at": token.exp,
    })


async def issue_public_embed_session(
    authz: AuthzService,
    *,
    config: EmbedConfig,
    issuer: str,
    origin: str,
    ttl: int,
    guest_prefix: str,
    guest_name: str,
    authenticated_user_id: str | None = None,
    session_id: str | None = None,
    search_action: str | None = None,
    search_reservation_id: str | None = None,
) -> tuple[str, Instant]:
    """Bind the same publication, identity and expiry to the token and the runtime guest."""
    if config.status != EmbedStatus.ACTIVE or ttl <= 0:
        raise ValueError("An active publication and a positive lifetime are required")
    metadata: JsonObject = {
        "embed_id": config.embed_id,
        "embed_flow_id": config.flow_id,
        "embed_branch_id": config.branch_id,
        "issued_by": issuer,
        "public_embed_revision": format_instant(config.updated_at),
        EMBED_SESSION_ID_METADATA_KEY: session_id or generate_embed_session_id(),
    }
    if search_action is not None:
        metadata["search_action"] = search_action
        metadata["search_anonymous"] = authenticated_user_id is None
        if search_action == "run" and authenticated_user_id is None:
            if not search_reservation_id:
                raise ValueError("Missing anonymous search reservation")
            metadata["search_reservation_id"] = search_reservation_id
    expires_at = utcnow() + timedelta(seconds=ttl)
    user_id = authenticated_user_id or f"{guest_prefix}_{uuid.uuid4().hex}"
    if authenticated_user_id is None:
        _ = await ensure_persisted_runtime_user(
            authz,
            user_id=user_id,
            company_id=config.company_id,
            name=guest_name,
            roles=["guest"],
            attributes={
                **metadata,
                "kind": "embed_session_guest",
                "token_expires_at": format_instant(expires_at),
            },
        )
    token = get_token_service().create_embed_session_token(
        user_id=user_id,
        company_id=config.company_id,
        roles=["guest"],
        expires_in=ttl,
        metadata={**metadata, "allowed_origin": origin},
    )
    return token, expires_at
