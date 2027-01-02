"""Публичный session endpoint для Linnex Search."""

from __future__ import annotations

import re
from typing import Annotated, ClassVar, Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from apps.frontend.api.public_session_security import (
    PUBLIC_SEARCH_FAVICON_CLIENT_DAILY_LIMIT,
    PUBLIC_SEARCH_FAVICON_CLIENT_HOURLY_LIMIT,
    PUBLIC_SEARCH_FAVICON_SCOPE_DAILY_LIMIT,
    enforce_public_session_issue_rate_limit,
    reserve_public_search_run,
)
from apps.frontend.di import Di
from apps.frontend.services.public_search_bootstrap import (
    PUBLIC_SEARCH_SPEC_BY_MODE,
    public_search_publication,
)
from core.clients.service_client import ServiceClient
from core.context import get_context
from core.identity.embed_sessions import generate_embed_session_id, issue_public_embed_session
from core.logging import get_logger
from core.models.embed_models import EmbedStatus
from core.models.identity_models import SYSTEM_COMPANY_ID, User, UserStatus
from core.search import PUBLIC_SEARCH_FLOW_ID, PUBLIC_SEARCH_SESSION_ISSUER, PublicSearchMode
from core.search.guest_quota import PUBLIC_SEARCH_RESEARCH_QUOTA_COST
from core.search.models import MetaSearchResponse, MetaSearchSerpMoreRequest, SerpClickEvent
from core.utils.time import Instant
from core.utils.tokens import TokenType, get_token_service
from core.websocket import WsCommandError, raise_not_found, raise_upstream

logger = get_logger(__name__)

router = APIRouter(prefix="/api/public/search", tags=["public_search"])


class PublicSearchSessionRequest(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    mode: PublicSearchMode = "quick"
    origin: str = Field(default="", description="window.location.origin")
    expires_in_seconds: int = Field(default=300, ge=60, le=900)
    action: Literal["run", "source", "serp"] = "run"
    run_id: str | None = Field(default=None, min_length=1, max_length=160)


class PublicSearchSessionResponse(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    token: str
    token_type: str
    remaining_units: int | None = None
    research_units: int | None = None
    expires_at: Instant
    embed_id: str
    flow_id: str
    branch_id: str


class PublicSearchSerpMoreRequestBody(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    serp_cache_key: str = Field(..., min_length=1, max_length=64)
    offset: int = Field(..., ge=0)
    limit: int = Field(default=10, ge=1, le=25)


_DOMAIN_RE = re.compile(
    r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$",
    re.IGNORECASE,
)


def _normalize_origin(raw: str) -> str:
    value = raw.strip()
    if value == "":
        return ""
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise WsCommandError("ws_invalid_payload", "origin must be an HTTP(S) origin", error_code="ws_invalid_payload")
    return f"{parsed.scheme}://{parsed.netloc}"


def _origin_from_referer(referer: str) -> str:
    parsed = urlparse(referer.strip())
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}"
    return ""


def _referer_path_allowed(referer: str) -> bool:
    if referer.strip() == "":
        return False
    path = urlparse(referer.strip()).path
    if path in {"", "/", "/frontend"}:
        return True
    return path.startswith("/search") or path.startswith("/frontend/search")


def _platform_authenticated_user() -> User | None:
    ctx = get_context()
    if ctx is None:
        return None
    user = ctx.user
    if user.user_id.startswith("search_guest_"):
        return None
    if user.attributes.get("kind") == "embed_session_guest":
        return None
    auth_token = ctx.auth_token
    if auth_token is None or auth_token.strip() == "":
        return None
    token_data = get_token_service().validate_token(auth_token)
    if token_data is None:
        return None
    if token_data.token_type != TokenType.SESSION:
        return None
    return user


async def _resolve_platform_authenticated_user(
    request: Request,
) -> User | None:
    platform_user = _platform_authenticated_user()
    if platform_user is not None:
        return platform_user

    auth_token_raw = request.cookies.get("auth_token")
    if auth_token_raw is None or auth_token_raw.strip() == "":
        return None

    token_data = get_token_service().validate_token(auth_token_raw)
    if token_data is None:
        return None
    if token_data.token_type != TokenType.SESSION:
        return None
    if token_data.user_id.startswith("search_guest_"):
        return None

    user = await User.get(token_data.user_id)
    if user is None:
        return None
    if user.attributes.get("kind") == "embed_session_guest":
        return None
    return user


@router.post("/session", response_model=PublicSearchSessionResponse)
async def issue_public_search_session(
    body: PublicSearchSessionRequest,
    request: Request,
    di: Di,
) -> PublicSearchSessionResponse:
    if body.mode not in PUBLIC_SEARCH_SPEC_BY_MODE:
        raise WsCommandError("ws_invalid_payload", "Unsupported search mode", error_code="ws_invalid_payload")

    if (body.action == "source") != (body.mode == "source"):
        raise WsCommandError("ws_invalid_payload", "Invalid search action for this mode", error_code="ws_invalid_payload")
    config = PUBLIC_SEARCH_SPEC_BY_MODE[body.mode]

    referer = request.headers.get("referer", "")
    if not _referer_path_allowed(referer):
        raise WsCommandError("forbidden", "Search is available only from the public search page", error_code="forbidden")

    origin = _normalize_origin(body.origin)
    referer_origin = _origin_from_referer(referer)
    if origin == "" and referer_origin != "":
        origin = referer_origin
    if origin != "" and referer_origin != "" and origin != referer_origin:
        raise WsCommandError("forbidden", "origin does not match the search page", error_code="forbidden")
    if origin == "":
        raise WsCommandError("forbidden", "origin is required for a public search session", error_code="forbidden")

    platform_user = await _resolve_platform_authenticated_user(request)
    if platform_user is not None and platform_user.status != UserStatus.ACTIVE:
        raise WsCommandError("forbidden", "Account is inactive", error_code="forbidden")
    persisted_config = await public_search_publication(body.mode)
    if persisted_config.company_id != SYSTEM_COMPANY_ID:
        raise WsCommandError("not_found", "Widget not found", error_code="not_found")
    if persisted_config.status != EmbedStatus.ACTIVE:
        raise WsCommandError("forbidden", "Widget is disabled", error_code="forbidden")
    if persisted_config.flow_id != PUBLIC_SEARCH_FLOW_ID:
        raise WsCommandError("internal", "Search configuration is corrupt", error_code="internal")
    if persisted_config.branch_id != config.branch_id:
        raise WsCommandError("internal", "Search branch configuration is corrupt", error_code="internal")

    session_id = generate_embed_session_id()
    remaining = reservation = None
    if platform_user is None:
        await enforce_public_session_issue_rate_limit(
            redis_client=di.redis_client, request=request, scope=f"public_search_{body.action}",
            client_hourly_limit=80 if body.action == "run" else 20,
        )
        if body.action == "run":
            reservation, remaining = await reserve_public_search_run(
                request=request, mode=body.mode, run_id=body.run_id or session_id, ttl=body.expires_in_seconds,
            )
    token, expires_at = await issue_public_embed_session(
        di.authz_service,
        config=persisted_config,
        issuer=PUBLIC_SEARCH_SESSION_ISSUER,
        origin=origin,
        ttl=body.expires_in_seconds,
        guest_prefix="search_guest",
        guest_name="Search Guest",
        authenticated_user_id=platform_user.user_id if platform_user is not None else None,
        session_id=session_id,
        search_action=body.action,
        search_reservation_id=reservation,
    )
    logger.info(
        "public_search_session_issued",
        embed_id=persisted_config.embed_id,
        flow_id=persisted_config.flow_id,
        branch_id=persisted_config.branch_id,
        origin=origin,
    )
    return PublicSearchSessionResponse(
        token=token,
        token_type="Bearer",
        remaining_units=remaining,
        research_units=PUBLIC_SEARCH_RESEARCH_QUOTA_COST if remaining is not None else None,
        expires_at=expires_at,
        embed_id=persisted_config.embed_id,
        flow_id=persisted_config.flow_id,
        branch_id=persisted_config.branch_id,
    )


def _validate_public_search_guest() -> None:
    if _platform_authenticated_user() is not None:
        return
    ctx = get_context()
    if ctx is None:
        raise WsCommandError("unauthorized", "Public search session is required", error_code="unauthorized")
    token = get_token_service().validate_token(ctx.auth_token) if ctx.auth_token else None
    if (token is None or token.token_type != TokenType.EMBED_SESSION
            or token.metadata.get("issued_by") != PUBLIC_SEARCH_SESSION_ISSUER
            or token.metadata.get("search_action") not in ("run", "serp")):
        raise WsCommandError("forbidden", "Invalid session type for SERP", error_code="forbidden")


@router.post("/serp/more", response_model=MetaSearchResponse)
async def public_search_serp_more(
    body: PublicSearchSerpMoreRequestBody,
    di: Di,
) -> MetaSearchResponse:
    _ = di
    _validate_public_search_guest()
    search_body = MetaSearchSerpMoreRequest(
        serp_cache_key=body.serp_cache_key,
        offset=body.offset,
        limit=body.limit,
    )
    client = ServiceClient()
    try:
        payload = await client.post(
            "search",
            "/search/api/v1/search/serp/more",
            json=search_body.model_dump(mode="json"),
        )
    except Exception as exc:
        message = str(exc)
        if "404" in message or "serp cache expired" in message.lower():
            raise_not_found(exc)
        raise_upstream(exc)
    return MetaSearchResponse.model_validate(payload)


@router.post("/serp/click", status_code=204)
async def public_search_serp_click(
    body: SerpClickEvent,
    di: Di,
) -> None:
    _ = di
    _validate_public_search_guest()
    client = ServiceClient()
    try:
        _ = await client.post(
            "search",
            "/search/api/v1/search/serp/click",
            json=body.model_dump(mode="json"),
        )
    except Exception as exc:
        raise_upstream(exc)


@router.get("/favicon")
async def public_search_favicon(
    request: Request,
    domain: Annotated[str, Query(min_length=1, max_length=255)],
    di: Di,
) -> Response:
    host = domain.strip().lower()
    if host.startswith("www."):
        host = host[4:]
    if not _DOMAIN_RE.match(host):
        raise WsCommandError("ws_invalid_payload", "invalid domain", error_code="ws_invalid_payload")
    service = di.public_search_favicon_service
    entry = await service.read_cached(host)
    if entry is None:
        await enforce_public_session_issue_rate_limit(
            redis_client=di.redis_client,
            request=request,
            scope="public_search_favicon",
            client_hourly_limit=PUBLIC_SEARCH_FAVICON_CLIENT_HOURLY_LIMIT,
            client_daily_limit=PUBLIC_SEARCH_FAVICON_CLIENT_DAILY_LIMIT,
            scope_daily_limit=PUBLIC_SEARCH_FAVICON_SCOPE_DAILY_LIMIT,
        )
        entry = await service.load(host)
    if entry.status != "hit" or entry.content == b"" or entry.media_type == "":
        return Response(
            content=(
                b'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" '
                b'viewBox="0 0 16 16"></svg>'
            ),
            media_type="image/svg+xml",
            headers={
                "Cache-Control": "public, max-age=3600",
                "X-Favicon-Status": "missing",
            },
        )
    return Response(
        content=entry.content,
        media_type=entry.media_type,
        headers={"Cache-Control": "public, max-age=86400, immutable", "X-Favicon-Status": "hit"},
    )
