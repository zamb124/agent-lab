"""
Фабрика для создания Context.
"""

from fastapi import HTTPException, Request

from core.authz.errors import AuthzDenied, AuthzUnavailable
from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from core.context import reset_context, set_context
from core.customers.ref import CustomerRef
from core.customers.session import CustomerSessionService
from core.identity.embed_sessions import public_embed_execution
from core.identity.mcp_access import REVIEW_PATH
from core.logging import get_logger
from core.models.context_models import Context
from core.models.i18n_models import Language
from core.models.identity_models import Company, User, UserStatus
from core.namespace import NamespaceService
from core.types import JsonObject, model_json_object
from core.utils.tokens import TokenData

from .route_config import RouteContextType, WebhookPlatform

logger = get_logger(__name__)


def _customer_ref(request: Request) -> CustomerRef | None:
    """Декодирует `customer_token` cookie — сессия покупателя витрины."""
    return CustomerSessionService().resolve_cookie(request)


class ContextFactory:
    """Единая фабрика для создания Context"""

    def __init__(self, *, namespace_service: NamespaceService, authz_service: AuthzService) -> None:
        self._namespace_service: NamespaceService = namespace_service
        self._authz: AuthzService = authz_service

    async def create(
        self,
        request: Request,
        context_type: RouteContextType,
        company: Company | None,
        user: User | None = None,
        token_data: TokenData | None = None,
        platform: WebhookPlatform | None = None,
        auth_token: str | None = None,
        trace_id: str | None = None,
    ) -> Context:
        """
        Создает Context для запроса.

        Аргументы:
            request: FastAPI Request
            context_type: Тип контекста (frontend, api, webhook, anonymous)
            company: Компания (может быть None для select-company)
            user: Пользователь (None для anonymous)
            token_data: Данные токена
            platform: Платформа (telegram)
            auth_token: JWT токен для межсервисной авторизации
            trace_id: ID трассировки для межсервисного взаимодействия
        """
        language = self.detect_language(request)
        host = request.headers.get("host", "")

        customer = _customer_ref(request)

        # Если анонимный контекст, но пользователь есть - используем его
        if context_type == "anonymous" and not user:
            return await self._create_anonymous_context(
                request, company, language, trace_id, customer=customer
            )

        if context_type == "api" and user is None and token_data is not None:
            active_cid = ""
            if company is not None:
                active_cid = company.company_id
            elif token_data.company_id:
                active_cid = token_data.company_id
            raw_name = token_data.user_id
            display_name = raw_name if len(raw_name) <= 200 else raw_name[:200]
            user = User(
                user_id=token_data.user_id,
                name=display_name,
                status=UserStatus.ACTIVE,
                groups=["guest"],
                companies={active_cid: ["guest"]} if active_cid else {},
                active_company_id=active_cid,
            )

        if user is None and token_data is None and context_type == "api":
            company_id = company.company_id if company else "system"
            user = User(
                user_id="anonymous",
                name="Anonymous",
                status=UserStatus.ACTIVE,
                groups=["guest"],
                companies={company_id: ["guest"]},
                active_company_id=company_id,
            )

        if user is None:
            raise HTTPException(status_code=401, detail="User not found")

        user_companies = await self._get_user_companies(user)

        metadata: JsonObject = {
            "context_type": context_type,
            "authenticated": True,
        }

        if platform:
            metadata["platform"] = platform

        permission_groups = self._resolve_platform_permission_groups(
            user, company, token_data
        )
        metadata["grps"] = permission_groups

        if token_data is not None:
            metadata["token_type"] = token_data.token_type.value
            publication = public_embed_execution(token_data)
            if publication is not None:
                metadata["public_embed"] = model_json_object(publication)
            impersonated_by = token_data.metadata.get("impersonated_by")
            if isinstance(impersonated_by, str) and impersonated_by:
                metadata["impersonated_by"] = impersonated_by
            for key in (
                "flow_ui_share_grant_id",
                "flow_ui_share_permission",
                "flow_ui_share_flow_id",
                "flow_ui_share_branch_id",
                "flow_ui_share_context_id",
                "flow_ui_share_origin",
            ):
                value = token_data.metadata.get(key)
                if isinstance(value, str) and value:
                    metadata[key] = value

        active_namespace = await self._resolve_active_namespace(
            request,
            company,
            user,
            user_companies,
            language,
            host,
            metadata,
            token_data,
            auth_token,
            trace_id,
            platform,
            context_type,
        )

        return Context(
            user=user,
            host=host,
            session_id=token_data.session_id if token_data else None,
            channel=platform or context_type,
            active_company=company,
            customer=customer,
            user_companies=user_companies,
            active_namespace=active_namespace,
            language=language,
            metadata=metadata,
            auth_token=auth_token,
            trace_id=trace_id,
        )

    async def _create_anonymous_context(
        self,
        request: Request,
        company: Company | None,
        language: Language,
        trace_id: str | None = None,
        customer: CustomerRef | None = None,
    ) -> Context:
        """Создает анонимный контекст"""
        company_id = company.company_id if company else "system"

        anonymous_user = User(
            user_id="anonymous",
            name="Anonymous",
            status=UserStatus.ACTIVE,
            groups=["guest"],
            companies={company_id: ["guest"]},
            active_company_id=company_id,
        )

        active_namespace = await self._resolve_active_namespace(
            request,
            company,
            anonymous_user,
            [company] if company else [],
            language,
            request.headers.get("host", ""),
            {"anonymous": True},
            None,
            None,
            trace_id,
            None,
            "anonymous",
        )

        return Context(
            user=anonymous_user,
            host=request.headers.get("host", ""),
            channel="anonymous",
            active_company=company,
            customer=customer,
            user_companies=[company] if company else [],
            active_namespace=active_namespace,
            language=language,
            metadata={"anonymous": True},
            trace_id=trace_id,
        )

    async def _resolve_active_namespace(
        self,
        request: Request,
        company: Company | None,
        user: User | None,
        user_companies: list[Company],
        language: Language,
        host: str,
        metadata: JsonObject,
        token_data: TokenData | None,
        auth_token: str | None,
        trace_id: str | None,
        platform: WebhookPlatform | None,
        context_type: RouteContextType,
    ) -> str:
        if not company or not user:
            return "default"
        raw = (request.headers.get("X-Platform-Namespace") or "").strip()
        if request.url.path.startswith(REVIEW_PATH):
            spaces = request.query_params.getlist("namespace")
            if len(spaces) != 1 or not spaces[0] or (raw and raw != spaces[0]):
                raise HTTPException(status_code=403, detail="Invalid review namespace")
            raw = spaces[0]
        if token_data and token_data.metadata.get("auth_kind") == "mcp":
            bound = token_data.metadata.get("mcp_namespace")
            if not isinstance(bound, str) or not bound or (raw and raw != bound):
                raise HTTPException(status_code=403, detail="Namespace outside grant")
            raw = bound
        if not raw or raw == "default":
            return "default"

        preliminary = Context(
            user=user,
            host=host,
            session_id=token_data.session_id if token_data else None,
            channel=platform or context_type,
            active_company=company,
            user_companies=user_companies,
            active_namespace="default",
            language=language,
            metadata=metadata,
            auth_token=auth_token,
            trace_id=trace_id,
        )
        context_token = set_context(preliminary)
        try:
            ns = await self._namespace_service.get(raw)
        finally:
            reset_context(context_token)

        if ns is None:
            raise HTTPException(
                status_code=400,
                detail=f"Namespace {raw} not found",
            )
        try:
            await self._authz.require_can_view(
                AuthzObject.platform_namespace(company.company_id, ns.name),
                user_id=user.user_id,
            )
        except AuthzDenied as exc:
            raise HTTPException(
                status_code=403,
                detail='Namespace does not belong to the active company',
            ) from exc
        except AuthzUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return ns.name

    async def _get_user_companies(self, user: User) -> list[Company]:
        """Получает все компании пользователя"""
        companies: list[Company] = []
        for company_id in user.companies.keys():
            company = await Company.get(company_id)
            if company is not None:
                companies.append(company)
        return companies

    @staticmethod
    def detect_language(request: Request) -> Language:
        """Определяет язык пользователя"""
        # 1. Заголовок HTMX Accept-Language (высший приоритет)
        htmx_lang = (request.headers.get("Accept-Language") or "").lower()
        if htmx_lang:
            for lang in Language:
                if lang.value == htmx_lang:
                    return lang

        # 2. Язык из cookie
        language_cookie = (request.cookies.get("language") or "").lower()
        if language_cookie:
            for lang in Language:
                if lang.value == language_cookie:
                    return lang

        # 3. Язык из заголовка Accept-Language браузера
        accept_lang = (request.headers.get("accept-language") or "").lower()
        if accept_lang:
            languages = [
                lang_part.split(";")[0].split("-")[0].strip()
                for lang_part in accept_lang.split(",")
            ]
            for browser_lang in languages:
                for lang in Language:
                    if lang.value == browser_lang:
                        return lang

        return Language.EN

    def _resolve_platform_permission_groups(
        self,
        user: User,
        company: Company | None,
        token_data: TokenData | None,
    ) -> list[str]:
        """
        Группы для permission/mock control: platform user.groups, роли JWT,
        membership в активной компании и внешний claim grps (Blitz).
        """
        groups: list[str] = list(user.groups)
        if token_data is not None:
            groups.extend(token_data.roles)
            raw_grps = token_data.metadata.get("grps")
            if isinstance(raw_grps, list):
                for item in raw_grps:
                    if isinstance(item, str):
                        groups.append(item)
        if company is not None:
            company_roles = user.companies.get(company.company_id)
            if company_roles is not None:
                groups.extend(company_roles)
        deduped: list[str] = []
        seen: set[str] = set()
        for group in groups:
            if group not in seen:
                seen.add(group)
                deduped.append(group)
        return deduped
