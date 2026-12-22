"""Application key boundary. A key can only narrow an already authorized project route."""

from collections.abc import Iterator, Sequence
from decimal import Decimal
from time import monotonic_ns
from typing import Literal

from oxyde import atomic

from core.ai.company_settings.schema import CompanyAIProviders
from core.ai.free_pool import PlatformFreeModelsCache
from core.ai.router_control import RouterCall, RouterControl
from core.ai.router_flow import FLOW_PREFIX, FlowClaims, endpoint_digest
from core.ai.router_routes import (
    RouterConnection,
    RouterDeployment,
    RouterTarget,
    RouteScope,
    resolve_connection,
)
from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from core.billing.router import RouterAdmission, RouterBinding
from core.config import LLMConfig, ProxyConfig
from core.config.llm_openai_compat import (
    provider_is_configured_for_free_pool,
    resolve_provider_openai_v1_base_url,
)
from core.http.router_egress import NetworkPath, router_proxy_urls
from core.models.api_key import ApiKeyRecord
from core.models.identity_models import Company, User, UserStatus
from core.models.router_key import ROUTER_SCOPE, RouterKeyPolicy, RouterMethod, RouterProjectCatalog
from core.models.router_operation import RouterOperation
from core.types import JsonObject
from core.utils.time import utcnow


class InvalidRouterKey(Exception):
    """Unknown, revoked or expired. Never return the presented value."""


class RouterAccessDenied(Exception):
    """The application or its owner cannot use this route."""


type AdmissionStage = Literal["identity", "roles", "egress", "key_lock", "company_lock", "resolve", "reserve", "commit"]


class AdmissionTiming:
    """Non-overlapping, request-local intervals. Only the internal control response carries them."""

    def __init__(self) -> None:
        self._start: int = 0
        self._stage: AdmissionStage | None = None
        self._durations: dict[AdmissionStage, int] = {}

    def begin(self, stage: AdmissionStage | None) -> None:
        now = monotonic_ns()
        if self._stage is not None:
            self._durations[self._stage] = now - self._start
        self._start = now
        self._stage = stage

    def server_timing(self) -> str:
        self.begin(None)
        return ", ".join(f"{name};dur={ns / 1_000_000:.3f}" for name, ns in self._durations.items())


def _policy(record: ApiKeyRecord | None) -> RouterKeyPolicy:
    if record is None or record.router_policy is None or record.scopes != [ROUTER_SCOPE]:
        raise InvalidRouterKey
    policy = RouterKeyPolicy.model_validate(record.router_policy)
    if policy.expires_at <= utcnow():
        raise InvalidRouterKey
    return policy


class RouterApplicationAccess:
    """Corporate applications inherit the issuer's current company administration grant."""

    def __init__(
        self, authz: AuthzService, control: RouterControl, deployment: RouterDeployment, llm: LLMConfig,
        proxy: ProxyConfig, free_models: PlatformFreeModelsCache | None = None,
    ) -> None:
        self.deployment: RouterDeployment = deployment
        self.llm: LLMConfig = llm
        self.proxy: ProxyConfig = proxy
        self.free_models: PlatformFreeModelsCache | None = free_models
        self.authz: AuthzService = authz
        self.control: RouterControl = control

    async def _authenticate(self, token: str, timing: AdmissionTiming | None = None) -> tuple[ApiKeyRecord, RouterKeyPolicy]:
        record = await ApiKeyRecord.active_router_key(token)
        if record is None:
            raise InvalidRouterKey
        policy = _policy(record)
        issuer = await User.get(record.created_by)
        if issuer is None or issuer.status != UserStatus.ACTIVE:
            raise RouterAccessDenied
        if timing is not None:
            timing.begin("roles")
        if not await self.authz.check_company_admin(company_id=record.company_id, user_id=record.created_by):
            raise RouterAccessDenied
        return record, policy

    def _targets(
        self, scope: RouteScope, *,
        models: Sequence[str] | None = None, methods: Sequence[str] | None = None,
    ) -> Iterator[RouterTarget]:
        allowed_proxies: list[str] | None = None
        for target in self.deployment.for_scope(scope, models):
            if methods is not None and not any(method in methods for method in target.methods):
                continue
            if target.egress == "proxy":
                if allowed_proxies is None:
                    allowed_proxies = router_proxy_urls(self.proxy.proxies) if self.proxy.enabled else []
                if not allowed_proxies:
                    continue
            yield target

    def _available(
        self, scope: RouteScope, providers: CompanyAIProviders, *,
        models: Sequence[str] | None = None, methods: Sequence[str] | None = None,
    ) -> Iterator[tuple[RouterConnection, RouterMethod]]:
        for target in self._targets(scope, models=models, methods=methods):
            connection = resolve_connection(target, providers, self.llm)
            if connection is None:
                continue
            for method in connection.methods:
                if methods is None or method in methods:
                    yield connection, method

    def _allowed_routes(
        self, company: Company, record: ApiKeyRecord, policy: RouterKeyPolicy,
        call: RouterCall | None = None,
    ) -> Iterator[tuple[RouterConnection, RouterMethod]]:
        if company.status != "active":
            raise RouterAccessDenied
        if call is not None and (call.model not in policy.models or call.endpoint not in policy.methods):
            raise RouterAccessDenied
        scope = (record.company_id, record.created_by, policy.project_id, policy.cost_origin)
        providers = (
            CompanyAIProviders.from_metadata(company.metadata) if policy.billing_mode == "byok" else CompanyAIProviders()
        )
        return self._available(
            scope, providers, models=[call.model] if call else policy.models,
            methods=[call.endpoint] if call else policy.methods,
        )

    @staticmethod
    def _models(routes: Iterator[tuple[RouterConnection, RouterMethod]]) -> dict[str, list[RouterMethod]]:
        allowed: dict[str, list[RouterMethod]] = {}
        for connection, method in routes:
            allowed.setdefault(connection.target.model_id, []).append(method)
        return allowed

    def project_catalogs(
        self, company: Company, user_id: str, *, offset: int, limit: int,
    ) -> tuple[list[RouterProjectCatalog], int]:
        """Console preview for the authenticated administrator. Never reads plaintext BYOK."""
        if self.deployment.draining or company.status != "active":
            return [], 0
        projects = self.deployment.projects_for(company.company_id, user_id)
        providers = CompanyAIProviders.from_metadata(company.metadata)
        page: list[RouterProjectCatalog] = []
        for project in projects[offset:offset + limit]:
            scope = (company.company_id, user_id, project)
            page.append(RouterProjectCatalog(
                project_id=project,
                byok=self._models(self._available((*scope, "company"), providers)),
                managed=self._models(self._available((*scope, "platform"), providers)),
            ))
        return page, len(projects)

    async def catalog(self, token: str) -> dict[str, list[RouterMethod]]:
        record, policy = await self._authenticate(token)
        company = await Company.get(record.company_id)
        if company is None:
            raise RouterAccessDenied
        return self._models(self._allowed_routes(company, record, policy))

    async def _flow_target(self, claims: FlowClaims, call: RouterCall) -> RouterTarget:
        if (call.endpoint != "chat/completions" or not call.stream or call.model != claims.model
                or call.idempotency_digest is not None or not claims.user_id):
            raise RouterAccessDenied
        for user_id in {claims.user_id, claims.executor}:
            user = await User.get(user_id)
            if user is None or user.status != UserStatus.ACTIVE or not await self.authz.can_view(
                AuthzObject.company(claims.company_id), user_id=user_id,
            ):
                raise RouterAccessDenied
        owner = (claims.company_id, claims.executor, claims.flow_id)
        if not claims.free_pool:
            target = self.deployment.flow_route(*owner, claims.provider, claims.model)
            if (target is None or target.cost_origin != claims.cost_origin
                    or target.provider_model != claims.model):
                raise RouterAccessDenied
            return target
        pool = self.deployment.free_pool(*owner)
        if pool is None or self.free_models is None or not self.llm.platform_free_pool.enabled:
            raise RouterAccessDenied
        records = await self.free_models.read_records()
        if not any(r.provider == claims.provider and r.id == claims.model for r in records):
            raise RouterAccessDenied
        if not provider_is_configured_for_free_pool(self.llm, claims.provider):
            raise RouterAccessDenied
        return RouterTarget(
            company_id=pool.company_id, user_id=pool.user_id, flow_id=pool.flow_id, project_id=pool.project_id,
            provider=claims.provider, model_id=claims.model, provider_model=claims.model, methods=["chat/completions"],
            endpoint=resolve_provider_openai_v1_base_url(self.llm, claims.provider).rstrip("/"),
            egress=pool.egress, revision="platform_free",
            maximum_usd=Decimal(0) if claims.provider == "openrouter" else None,
            maximum_token_rub=None if claims.provider == "openrouter" else Decimal(0),
        )

    async def admit(
        self, token: str, call: RouterCall, timing: AdmissionTiming, *, reconnect: bool = False,
    ) -> tuple[RouterOperation, JsonObject]:
        timing.begin("identity")
        flow: FlowClaims | None = None
        if token.startswith(FLOW_PREFIX):
            try:
                flow = FlowClaims.authenticate(token, call.wire_digest)
            except ValueError as exc:
                raise InvalidRouterKey from exc
            timing.begin("roles")
            planned = await self._flow_target(flow, call)
            if flow.endpoint_digest != endpoint_digest(planned.endpoint):
                raise RouterAccessDenied
            principal_id = f"flows:{flow.flow_id}"
            if not flow.user_id:
                raise RouterAccessDenied
            user_id = flow.user_id
            call = call.model_copy(update={"idempotency_digest": flow.idempotency(flow.attempt)})
        else:
            principal, initial = await self._authenticate(token, timing)
            if call.model not in initial.models or call.endpoint not in initial.methods:
                raise RouterAccessDenied
            scope = (principal.company_id, principal.created_by, initial.project_id, initial.cost_origin)
            planned = next(self._targets(scope, models=[call.model], methods=[call.endpoint]), None)
            if planned is None:
                raise RouterAccessDenied
            principal_id = principal.key_id
            user_id = principal.created_by
        timing.begin("egress")
        if planned.egress == "proxy" and not self.proxy.enabled:
            raise RouterAccessDenied
        previous = None
        if reconnect:
            original = await RouterOperation.get(str(call.operation_id))
            if (original is None or not original.allows_reconnect() or original.network_path is None
                    or original.company_id != planned.company_id or original.principal_id != principal_id
                    or original.request_digest != call.request_digest or planned.egress != "proxy"):
                raise RouterAccessDenied
            previous = NetworkPath.model_validate(original.network_path)
        # Read optional network statistics before taking the key and company locks.
        path, egress = await self.control.egress.select(
            planned.endpoint, self.proxy.proxies if planned.egress == "proxy" else None, previous=previous,
        )
        timing.begin("key_lock")
        async with atomic(using="shared"):
            current = None
            policy = None
            if flow is None:
                current = await ApiKeyRecord.active_router_key(token, mark_used=True)
                if current is None or current.key_id != principal_id:
                    raise InvalidRouterKey
                policy = _policy(current)
                if current.created_by != user_id or current.company_id != planned.company_id:
                    raise RouterAccessDenied
            timing.begin("company_lock")

            def authorize(company: Company) -> tuple[RouterAdmission, RouterConnection]:
                timing.begin("resolve")
                if company.status != "active" or (
                    path.proxy is not None and egress["url"] not in router_proxy_urls(self.proxy.proxies)
                ):
                    raise RouterAccessDenied
                if flow is not None:
                    if any(uid != company.owner_user_id and not company.members.get(uid)
                           for uid in {user_id, flow.executor}):
                        raise RouterAccessDenied
                    providers = (CompanyAIProviders.from_metadata(company.metadata)
                                 if planned.cost_origin == "company" else CompanyAIProviders())
                    selected = resolve_connection(planned, providers, self.llm, key_index=flow.key_index)
                    if selected is None or call.endpoint not in selected.methods:
                        raise RouterAccessDenied
                    connection = selected
                elif current is not None and policy is not None:
                    match = next(self._allowed_routes(company, current, policy, call), None)
                    if match is None or match[0].target != planned:
                        raise RouterAccessDenied
                    connection = match[0]
                else:
                    raise InvalidRouterKey
                free = flow is not None and flow.free_pool
                binding = RouterBinding(
                    company_id=company.company_id, user_id=user_id, principal_id=principal_id,
                    project_id=planned.project_id, connection_revision=connection.revision, cost_origin=planned.cost_origin,
                    maximum_usd=None if free else planned.maximum_usd,
                    maximum_token_rub=None if free else planned.maximum_token_rub, free_pool=free,
                    daily_limit_rub=policy.daily_limit_rub if policy else None,
                )
                timing.begin("reserve")
                admission = call.bind(binding)
                if flow is not None and flow.attempt:
                    prior = admission.model_copy(update={"idempotency_digest": flow.idempotency(flow.attempt - 1)})
                    admission.previous_scope = prior.scope_digest()
                return admission, connection

            operation, connection = await self.control.admit(planned.company_id, path, authorize, previous=previous)
            timing.begin("commit")
            if current is not None:
                _ = _policy(current)
            target = connection.target
            grant: JsonObject = {"operation_id": operation.operation_id, "egress": egress}
            if previous is None:
                if "prompt_cache_key" in call.fields or "session_id" in call.fields:
                    grant["cache_scope"] = operation.connection_revision
                grant.update({
                    "adapter": target.adapter,
                    "provider_model": target.provider_model,
                    "endpoint": target.endpoint,
                    "credential": connection.wire_credential(),
                    "cost_origin": operation.cost_origin,
                    "reservation_id": operation.reservation_id,
                    "can_replace_proxy": path.can_replace,
                })
        timing.begin(None)
        if previous is not None:
            await self.control.egress.observe(previous, None, failed=True)
        return operation, grant
