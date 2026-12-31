"""
API эндпоинты для авторизации.

Общий роутер для авторизации, может использоваться в любом сервисе.
Компоненты — ``PlatformDi`` процесса через ``di: Di``.
"""

from __future__ import annotations

from typing import Annotated, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel
from pydantic import Field as PydanticField

from core.api.companies import current_company_membership
from core.app_state import get_request_token_data
from core.config import get_settings
from core.config.base import PLATFORM_DEFAULT_APEX
from core.di.platform import Di, PlatformDi
from core.identity.login_policy import foreign_login_allowed
from core.logging import get_logger
from core.models import AuthProvider, AuthRequest
from core.models.identity_models.contracts import MobileLogin
from core.push.models import PushSubscription
from core.push.products import product_catalog
from core.types import JsonObject, require_json_object
from core.utils.domain import (
    build_url,
    extract_company_subdomain,
    get_cookie_domain,
    get_host_with_port,
    is_local,
)
from core.utils.time import format_instant, utcnow
from core.utils.tokens import TokenData, TokenService, get_token_service

logger = get_logger(__name__)
router = APIRouter(tags=["auth"])
bootstrap_router = APIRouter()

class UserUpdate(BaseModel):
    """Обновление данных пользователя"""

    name: str | None = PydanticField(None, max_length=200)
    first_name: str | None = PydanticField(None, max_length=100)
    last_name: str | None = PydanticField(None, max_length=100)
    emails: list[str] | None = None
    phones: list[str] | None = None
    messengers: dict[str, str] | None = None
    avatar_url: str | None = None
    bio: str | None = PydanticField(None, max_length=4000)
    ui_preferences: JsonObject | None = None


class SwitchCompanyRequest(BaseModel):
    """Переключение активной компании пользователя"""

    company_id: str


class MobileCompletion(BaseModel, extra="forbid"):
    ticket: str = PydanticField(pattern=r"^[A-Za-z0-9_-]{43}$")
    verifier: str = PydanticField(pattern=r"^[0-9a-f]{64}$")


class DemoLoginRequest(BaseModel):
    email: str
    password: str


class BadgeLoginRequest(BaseModel):
    """Скан бейджа сотрудника — код с физического носителя."""

    code: str = PydanticField(min_length=1, max_length=128)


def _set_session_cookies(
    response: Response, host: str, session_id: str, token: str
) -> None:
    """Ставит `session_id`/`auth_token` — единый контракт входа платформы."""
    cookie_domain = get_cookie_domain(host)
    is_production = get_settings().server.env == "production"
    cookie_max_age = TokenService.SESSION_EXPIRES
    response.set_cookie(
        key="session_id",
        value=session_id,
        domain=cookie_domain,
        httponly=True,
        secure=is_production,
        samesite="lax",
        max_age=cookie_max_age,
    )
    response.set_cookie(
        key="auth_token",
        value=token,
        domain=cookie_domain,
        httponly=False,
        secure=is_production,
        samesite="lax",
        max_age=cookie_max_age,
    )


def _request_token_data(request: Request) -> TokenData | None:
    return get_request_token_data(request)


def _require_token_data(request: Request) -> TokenData:
    token_data = _request_token_data(request)
    if token_data is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return token_data


def _clear_platform_auth_cookies(response: JSONResponse, request: Request) -> None:
    """
    Удаляет куки входа с теми же path/domain/secure/samesite (и httponly для auth_token),
    с какими они выставляются в login/demo, OAuth callback и switch-company.
    """
    settings = get_settings()
    is_production = settings.server.env == "production"
    host = request.headers.get("host", "")
    cookie_domain = get_cookie_domain(host)
    for httponly_auth in (False, True):
        response.delete_cookie(
            key="auth_token",
            path="/",
            domain=cookie_domain,
            secure=is_production,
            httponly=httponly_auth,
            samesite="lax",
        )
    response.delete_cookie(
        key="session_id",
        path="/",
        domain=cookie_domain,
        secure=is_production,
        httponly=True,
        samesite="lax",
    )


def _append_query(url: str, params: dict[str, str]) -> str:
    parsed = urlsplit(url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query.update(params)
    next_query = urlencode(query)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, next_query, parsed.fragment))


@bootstrap_router.get("/demo/status")
async def demo_auth_status():
    """Публичный флаг: включён ли демо-вход (без утечки email, если выключено)."""
    settings = get_settings()
    demo = settings.auth.demo
    if not demo.login_enabled:
        return {"enabled": False}
    return {"enabled": True, "email": demo.email}


@router.post("/login/demo")
async def login_demo(
    request: Request,
    body: DemoLoginRequest,
    di: Di,
):
    """Вход демо-пользователя (cookies как после OAuth)."""
    settings = get_settings()
    result = await di.auth_service.login_demo(body.email, body.password)

    if not result.success or not result.session or not result.token or not result.user:
        raise HTTPException(
            status_code=401,
            detail=result.error_message or 'Invalid credentials',
        )

    target_host = request.headers.get("host", "")
    redirect_url = build_url(
        target_host,
        "/dashboard",
        settings.auth.demo.subdomain,
    )

    response = JSONResponse(
        content={"redirect_url": redirect_url, "success": True},
    )
    _set_session_cookies(
        response, target_host, result.session.session_id, result.token
    )

    return response


@router.post("/login/badge")
async def login_badge(
    request: Request,
    body: BadgeLoginRequest,
    di: Di,
) -> JSONResponse:
    """Вход по бейджу сотрудника — общий для любых терминалов платформы.

    Терминал без сессии: компания берётся из Host (subdomain), ответ
    ставит те же `session_id`/`auth_token` куки, что и OAuth/demo-вход.
    Logout — общий `/auth/logout`.
    """
    host = request.headers.get("host", "")
    company = await di.badge_service.resolve_login_company(host)
    client_ip = request.client.host if request.client is not None else ""
    result = await di.badge_service.login_badge(
        company_id=company.company_id, code=body.code, client_ip=client_ip
    )
    session = result.session
    token = result.token
    user = result.user
    if session is None or token is None or user is None:
        raise HTTPException(status_code=500, detail="badge login returned incomplete result")

    response = JSONResponse(
        content={
            "user_id": user.user_id,
            "company_id": company.company_id,
            "display_name": user.name,
        }
    )
    _set_session_cookies(response, host, session.session_id, token)
    return response


def _login_providers(request: Request, di: PlatformDi) -> list[AuthProvider]:
    settings = get_settings()
    peer_host = request.scope.get("peer_host")
    allow_foreign = foreign_login_allowed(
        settings.auth,
        settings.geoip,
        peer_host=peer_host if isinstance(peer_host, str) else None,
        forwarded_for=request.headers.getlist("x-forwarded-for"),
    )
    providers = di.auth_service.get_available_providers(allow_foreign=allow_foreign)
    if AuthProvider.SBER in providers:
        try:
            supported = get_host_with_port(request.headers.get("host", "")) == PLATFORM_DEFAULT_APEX
        except ValueError:
            supported = False
        if not supported:
            providers.remove(AuthProvider.SBER)
    return providers


def _require_login_provider(request: Request, di: PlatformDi, provider: AuthProvider) -> None:
    if provider not in _login_providers(request, di):
        raise HTTPException(
            status_code=403, detail="Login provider unavailable", headers={"Cache-Control": "no-store"}
        )


@bootstrap_router.get("/providers")
async def get_auth_providers(request: Request, response: Response, di: Di):
    """Возвращает доступные для данного запроса способы входа."""
    response.headers["Cache-Control"] = "no-store"
    providers = _login_providers(request, di)

    return {
        "providers": [
            {
                "name": provider.value,
                "display_name": {AuthProvider.VK: "VK ID", AuthProvider.SBER: "Сбер ID"}.get(
                    provider, provider.value.title()
                ),
                "auth_url": f"{request.url.path.removesuffix('/providers')}/login/{provider.value}",
            }
            for provider in providers
        ]
    }


@router.get("/login/{provider_name}")
async def start_auth(
    request: Request,
    provider_name: str,
    di: Di,
    response: Response,
    redirect_uri: str | None = None,
    return_path: str | None = None,
    mobile_app: str | None = None,
    challenge: str | None = None,
):
    """
    Начинает процесс авторизации с выбранным провайдером.

    Аргументы:
        request: FastAPI request для определения redirect_uri
        provider_name: Имя провайдера (yandex, google, etc.)
        redirect_uri: URI для возврата после авторизации (опционально)

    Возвращает:
        JSON с auth_url для редиректа на стороне клиента
    """
    try:
        provider = AuthProvider(provider_name)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Unsupported provider: {provider_name}")

    if provider == AuthProvider.DEMO:
        raise HTTPException(
            status_code=400,
            detail='For demo login use POST /login/demo with email and password fields',
        )

    _require_login_provider(request, di, provider)
    if provider == AuthProvider.SBER and redirect_uri is not None:
        raise HTTPException(status_code=400, detail="Sber ID uses a fixed redirect URI")
    response.headers["Cache-Control"] = "no-store"
    mobile = None
    if mobile_app is not None or challenge is not None:
        catalog = product_catalog()
        if not mobile_app or not challenge or redirect_uri is not None or not (
            catalog.product("apns", mobile_app) or catalog.product("fcm", mobile_app)
        ):
            raise HTTPException(status_code=400, detail="Invalid mobile login")
        try:
            mobile = MobileLogin(app_id=mobile_app, challenge=challenge)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid login challenge") from exc

    # Сохраняем оригинальный хост для редиректа после авторизации
    original_host = request.headers.get("host", "localhost:8002")

    if redirect_uri is None:
        # Определяем протокол
        forwarded_proto = request.headers.get("x-forwarded-proto")
        if forwarded_proto:
            protocol = forwarded_proto
        else:
            protocol = "http" if is_local(original_host) else "https"

        # Используем базовый домен (без субдомена) для OAuth redirect_uri
        # Это позволяет зарегистрировать один callback URL в провайдере
        try:
            base_host = get_host_with_port(original_host)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        # Единый OAuth callback на frontend gateway.
        callback_path = f"/auth/callback/{provider_name}"

        redirect_uri = f"{protocol}://{base_host}{callback_path}"

    logger.info("auth.start", original_host=original_host, redirect_uri=redirect_uri)

    try:
        auth_url = await di.auth_service.start_auth(
            provider,
            redirect_uri,
            original_host=original_host,
            return_path=return_path,
            mobile=mobile,
        )
        return {"auth_url": auth_url, "provider": provider_name}
    except ValueError as e:
        logger.error("auth.start_failed", provider=provider_name, error=str(e), exc_info=True)
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error("auth.start_failed", provider=provider_name, error=str(e), exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


async def complete_oauth_callback(
    request: Request,
    provider_name: str | None,
    code: str | None,
    state: str | None,
    di: PlatformDi,
    error: str | None = None,
    oauth_first_login_user_json: str | None = None,
    device_id: str | None = None,
    mobile_completion: bool = False,
) -> Response:
    """Общая логика GET/POST callback (Apple form_post передаёт поля в теле формы)."""
    settings = get_settings()

    if error:
        logger.error("auth.callback_provider_error", provider=provider_name, error=error)
        raise HTTPException(status_code=400, detail=f"Authorization error: {error}")

    if not code or not state:
        raise HTTPException(status_code=400, detail='Required parameters are missing')

    auth_state = await di.auth_service.peek_auth_state(state)
    if not auth_state:
        if provider_name == AuthProvider.GOOGLE.value and not mobile_completion:
            calendar_service = di.calendar_service
            try:
                return_path = await calendar_service.complete_google_oauth(state=state, code=code)
            except ValueError as err:
                raise HTTPException(status_code=400, detail=str(err)) from err
            redirect_url = _append_query(
                return_path,
                {
                    "integration_provider": "google",
                    "integration_service": "calendar",
                    "integration_status": "connected",
                },
            )
            return RedirectResponse(url=redirect_url)
        raise HTTPException(status_code=400, detail='Invalid state')

    provider = auth_state.provider
    if provider_name is not None and provider_name != provider.value:
        raise HTTPException(status_code=400, detail="Unexpected login provider")
    _require_login_provider(request, di, provider)
    if provider == AuthProvider.VK and not device_id:
        raise HTTPException(status_code=400, detail="Missing VK device_id")

    original_host = auth_state.original_host
    redirect_uri = auth_state.redirect_uri
    return_path = auth_state.return_path

    logger.info("auth.callback", redirect_uri=redirect_uri, original_host=original_host)

    auth_request = AuthRequest(
        provider=provider,
        code=code,
        state=state,
        redirect_uri=redirect_uri,
        oauth_first_login_user_json=oauth_first_login_user_json,
        device_id=device_id,
    )

    if auth_state.mobile is not None and not mobile_completion:
        callback = await di.auth_service.defer_mobile_login(auth_request, auth_state.mobile)
        return RedirectResponse(callback, status_code=303, headers={"Cache-Control": "no-store"})
    if mobile_completion and (auth_state.mobile is None or original_host != request.headers.get("host")):
        raise HTTPException(status_code=400, detail="Invalid mobile login origin")

    result = await di.auth_service.complete_auth(auth_request)

    logger.info("auth.callback_result", success=result.success, error=result.error_message)

    if not result.success:
        logger.error("auth.complete_failed", error=result.error_message)
        raise HTTPException(status_code=400, detail=result.error_message)
    if result.user is None or result.session is None or result.token is None:
        raise HTTPException(status_code=500, detail='Invalid authorization result')
    user = result.user
    session = result.session
    token = result.token

    target_host = original_host or request.headers.get("host", "")
    if return_path:
        if not return_path.startswith("/"):
            raise HTTPException(status_code=400, detail='Invalid return_path')
        redirect_url = build_url(target_host, return_path, extract_company_subdomain(target_host))
    elif not user.companies or len(user.companies) == 0:
        redirect_url = build_url(target_host, "/select-company?action=create")
    elif len(user.companies) == 1:
        company_id = list(user.companies.keys())[0]
        company = await di.auth_service.get_company(company_id)
        if not company or not company.subdomain:
            redirect_url = build_url(target_host, "/select-company?action=create")
        else:
            redirect_url = build_url(target_host, "/dashboard", company.subdomain)
    else:
        active_company_id = user.active_company_id
        if active_company_id and active_company_id in user.companies:
            company = await di.auth_service.get_company(active_company_id)
            if company and company.subdomain:
                redirect_url = build_url(target_host, "/dashboard", company.subdomain)
            else:
                redirect_url = build_url(target_host, "/select-company")
        else:
            redirect_url = build_url(target_host, "/select-company")

    # Keep the credential exchange off the navigation stack. Only the initiating
    # WebView receives the cookies and chooses when to display the destination.
    response: Response = (
        JSONResponse({"redirect_url": redirect_url}, headers={"Cache-Control": "no-store"})
        if mobile_completion else RedirectResponse(url=redirect_url, status_code=303)
    )

    logger.info(
        "auth.cookies.set",
        session_id=session.session_id,
        domain=get_cookie_domain(target_host),
        secure=settings.server.env == "production",
    )

    _set_session_cookies(response, target_host, session.session_id, token)

    logger.info("auth.completed", user_id=user.user_id)
    return response


@router.post("/login/mobile/complete")
async def complete_mobile_login(
    request: Request,
    di: Di,
    body: MobileCompletion,
) -> Response:
    pending = await di.auth_service.consume_mobile_login(body.ticket, body.verifier)
    if pending is None:
        raise HTTPException(status_code=400, detail="Mobile login expired")
    return await complete_oauth_callback(
        request, pending.provider.value, pending.code, pending.state, di,
        oauth_first_login_user_json=pending.oauth_first_login_user_json,
        device_id=pending.device_id,
        mobile_completion=True,
    )


@router.get("/callback/{provider_name}")
async def auth_callback(
    request: Request,
    provider_name: str,
    code: str,
    state: str,
    di: Di,
    error: str | None = None,
    user: str | None = None,
    device_id: str | None = None,
):
    """Callback после OAuth (query); Apple при scope name/email шлёт POST form_post."""
    return await complete_oauth_callback(
        request,
        provider_name,
        code,
        state,
        di,
        error=error,
        oauth_first_login_user_json=user,
        device_id=device_id,
    )


@router.post("/callback/{provider_name}")
async def auth_callback_post(
    request: Request,
    provider_name: str,
    di: Di,
    code: Annotated[str, Form()],
    state: Annotated[str, Form()],
    error: Annotated[str | None, Form()] = None,
    user: Annotated[str | None, Form()] = None,
    device_id: Annotated[str | None, Form()] = None,
):
    """Sign in with Apple: response_mode=form_post — code/state/user в application/x-www-form-urlencoded."""
    return await complete_oauth_callback(
        request,
        provider_name,
        code,
        state,
        di,
        error=error,
        oauth_first_login_user_json=user,
        device_id=device_id,
    )


@router.post("/logout")
async def logout(
    request: Request,
    di: Di,
    session_id: Annotated[str | None, Query()] = None,
):
    """
    Завершает сессию: берёт session_id из query (опционально) или из JWT в cookie,
    удаляет запись сессии и снимает auth_token/session_id в браузере.
    """
    token_data = _request_token_data(request)
    subscription_id = request.headers.get("X-Push-Subscription-Id")
    if token_data is not None and subscription_id and session_id is None:
        _ = await PushSubscription.delete_by_user_and_id(token_data.user_id, subscription_id)
    resolved_session_id = session_id
    if resolved_session_id is None and token_data is not None:
        resolved_session_id = token_data.session_id
    if resolved_session_id is not None:
        _ = await di.auth_service.logout(resolved_session_id)

    response = JSONResponse({"success": True, "message": "Сессия завершена"})
    _clear_platform_auth_cookies(response, request)
    return response


@router.get("/probe")
async def probe_current_session(request: Request):
    """Проверка валидной session cookie без 401: публичные страницы probing'ом не шумят console."""
    token_data = _request_token_data(request)
    return {"authenticated": token_data is not None}


@bootstrap_router.get("/me")
async def get_current_user(request: Request, di: Di, view: Literal["launch"] | None = None):
    """Профиль пользователя или минимальные данные для перехода на домен компании."""
    token_data = _require_token_data(request)

    user = await di.auth_service.get_user(token_data.user_id)

    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if view == "launch":
        # The cookie identifies this device's company. Another device may have
        # changed the profile default since sign-in.
        membership = await current_company_membership(user, token_data.company_id)
        return {
            "user_id": user.user_id,
            "company_id": membership.company_id if membership else None,
            "subdomain": membership.subdomain if membership else None,
        }

    # Sole PDP for UI admin mutate gates (not JWT roster roles).
    can_admin = await di.authz_service.check_company_admin(
        company_id=token_data.company_id,
        user_id=token_data.user_id,
    )

    return {
        "user_id": user.user_id,
        "name": user.name,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "status": user.status,
        "groups": user.groups,
        "companies": user.companies,
        "active_company_id": user.active_company_id,
        "company_id": token_data.company_id,
        "roles": token_data.roles,
        "can_admin": can_admin,
        "emails": user.emails,
        "phones": user.phones,
        "messengers": user.messengers,
        "avatar_url": user.avatar_url,
        "bio": user.bio,
        "ui_preferences": user.ui_preferences,
        "attrs": user.attributes,
        "created_at": format_instant(user.created_at) if user.created_at else None,
        "updated_at": format_instant(user.updated_at) if user.updated_at else None,
    }


@router.post("/switch-company")
async def switch_company(
    request: Request,
    payload: SwitchCompanyRequest,
    di: Di,
):
    """Переключает активную компанию пользователя и перевыпускает auth_token."""
    token_data = _require_token_data(request)

    user = await di.auth_service.get_user(token_data.user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    membership = await current_company_membership(user, payload.company_id)
    if membership is None:
        raise HTTPException(status_code=403, detail="No access to the selected company")
    user.active_company_id = membership.company_id
    _ = await di.auth_service.save_user(user)

    token_service = get_token_service()
    issued_token = token_service.create_token(
        user_id=user.user_id,
        company_id=membership.company_id,
        roles=membership.role,
        session_id=token_data.session_id,
        email=user.email,
    )

    settings = get_settings()
    response = JSONResponse(content={
        "success": True, "company_id": membership.company_id, "subdomain": membership.subdomain,
    })
    response.set_cookie(
        key="auth_token",
        value=issued_token,
        domain=get_cookie_domain(request.headers.get("host", "")),
        httponly=False,
        secure=settings.server.env == "production",
        samesite="lax",
        max_age=TokenService.SESSION_EXPIRES,
    )
    return response


@router.put("/me")
async def update_current_user(
    request: Request, updates: "UserUpdate", di: Di
):
    """
    Обновляет данные текущего пользователя.
    """
    token_data = _require_token_data(request)

    user = await di.auth_service.get_user(token_data.user_id)

    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    name_parts_changed = False
    if updates.name is not None:
        user.name = updates.name
    if updates.first_name is not None:
        user.first_name = updates.first_name
        name_parts_changed = True
    if updates.last_name is not None:
        user.last_name = updates.last_name
        name_parts_changed = True
    if updates.emails is not None:
        user.emails = updates.emails
    if updates.phones is not None:
        user.phones = updates.phones
    if updates.messengers is not None:
        user.messengers = updates.messengers
    if updates.avatar_url is not None:
        user.avatar_url = updates.avatar_url
    if updates.bio is not None:
        user.bio = updates.bio
    if updates.ui_preferences is not None:
        user.ui_preferences = updates.ui_preferences

    if name_parts_changed:
        parts: list[str] = []
        if user.first_name and user.first_name.strip():
            parts.append(user.first_name.strip())
        if user.last_name and user.last_name.strip():
            parts.append(user.last_name.strip())
        if parts:
            user.name = " ".join(parts)

    user.updated_at = utcnow()
    _ = await di.auth_service.save_user(user)

    return {"success": True, "message": "User updated"}


@router.get("/me/attrs/{service}")
async def get_service_attrs(
    request: Request, service: str, di: Di
) -> JsonObject:
    """
    Получает service-specific атрибуты для текущего пользователя.

    Аргументы:
        service: Имя сервиса (networkle, agents, rag)
    """
    token_data = _require_token_data(request)

    user = await di.auth_service.get_user(token_data.user_id)

    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    service_attrs = user.attributes.get(service)
    if service_attrs is None:
        return {}
    return require_json_object(service_attrs, f"user.attributes[{service!r}]")


@router.put("/me/attrs/{service}")
async def update_service_attrs(
    request: Request, service: str, attrs: JsonObject, di: Di
) -> JsonObject:
    """
    Обновляет service-specific атрибуты для текущего пользователя (merge).

    Аргументы:
        service: Имя сервиса (networkle, agents, rag)
        attrs: Атрибуты для обновления (merge с существующими)
    """
    token_data = _require_token_data(request)

    user = await di.auth_service.get_user(token_data.user_id)

    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    existing_attrs = user.attributes.get(service)
    if existing_attrs is None:
        service_attrs: JsonObject = {}
    else:
        service_attrs = require_json_object(existing_attrs, f"user.attributes[{service!r}]")

    user.attributes[service] = {**service_attrs, **attrs}
    user.updated_at = utcnow()
    _ = await di.auth_service.save_user(user)

    return {"success": True, "service": service, "attrs": user.attributes[service]}


@router.get("/grafana-check")
async def grafana_auth_check(request: Request):
    """
    Проверка доступа к Grafana: только пользователи company_id == 'system'.

    Вызывается Traefik ForwardAuth (Middleware на Ingress grafana), не браузером напрямую.
    AuthMiddleware уже отработал к моменту вызова и положил token_data в request.state.

    При успехе возвращает 200 + заголовок X-Auth-User (email или user_id), который Traefik
    пробрасывает в Grafana как auth.proxy (GF_AUTH_PROXY_HEADER_NAME).
    """
    token_data = _request_token_data(request)
    if token_data is None:
        return Response(status_code=401)

    if token_data.company_id != "system":
        return Response(status_code=403)

    user_email = token_data.email
    if not user_email:
        user_email = token_data.user_id
    return Response(
        status_code=200,
        headers={"X-Auth-User": str(user_email)},
    )


@router.get("/status")
async def auth_status(request: Request, response: Response, di: Di):
    """Возвращает статус системы авторизации"""
    response.headers["Cache-Control"] = "no-store"
    providers = _login_providers(request, di)
    return {
        "auth_enabled": di.auth_service.storage_configured,
        "available_providers": [p.value for p in providers],
        "total_providers": len(providers),
    }


router.include_router(bootstrap_router)
