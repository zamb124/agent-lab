"""OAuth callback без имени провайдера для старых ссылок входа."""

from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response

from apps.frontend.di import Di
from core.api.auth import complete_oauth_callback

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.get("/callback")
async def auth_callback(
    request: Request,
    di: Di,
    code: Annotated[str, Query()],
    state: Annotated[str, Query()],
    provider: Annotated[str | None, Query()] = None,
    apple_oauth_user_json: Annotated[str | None, Query(alias="user")] = None,
    device_id: Annotated[str | None, Query()] = None,
) -> Response:
    return await complete_oauth_callback(
        request, provider.lower() if provider is not None else None, code, state, di,
        oauth_first_login_user_json=apple_oauth_user_json, device_id=device_id,
    )
