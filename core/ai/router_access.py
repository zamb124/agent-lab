"""Application key boundary. A key can only narrow an already authorized project route."""

import hashlib
import hmac
import json
from collections.abc import Iterator, Sequence
from itertools import groupby
from time import monotonic_ns
from typing import Literal

from core.ai.company_settings.schema import CompanyAIProviders
from core.ai.free_pool import (
    LOCAL_CHAT_ENDPOINT,
    LocalChat,
    PlatformFreeModelsCache,
    eligible_for_free_pool,
    local_chat,
)
from core.ai.free_spend import lock_free_spend_policy
from core.ai.inference_contracts import Intent, Permit
from core.ai.models import AIModelRecord
from core.ai.models.model_record import CatalogEntry
from core.ai.providers import PROVIDER_INFERENCE, ROUTER_CATALOG_METHODS, provider_display_name
from core.ai.router_control import (
    RouterCall,
    RouterControl,
    UnsupportedRouteProfile,
    image_parameters,
)
from core.ai.router_flow import (
    FLOW_PREFIX,
    FlowClaims,
    ProxyClaims,
    authenticate_turn,
    endpoint_digest,
    turn_idempotency,
)
from core.ai.router_network import has_permitted_proxy, network_policy
from core.ai.router_routes import (
    RouterConnection,
    RouterDeployment,
    RouterTarget,
    RouteScope,
    VerifiedPoolTarget,
    resolve_connection,
)
from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from core.billing.router import (
    RouterAdmission,
    RouterBinding,
    RouterModelSelection,
    RouterProjectBudget,
)
from core.capabilities.tokens import execution_token_exp, issue_execution_token
from core.config import LLMConfig, ProxyConfig
from core.config.llm_openai_compat import (
    provider_smoke_model,
    resolve_provider_openai_v1_base_url,
)
from core.config.router_egress import RouterEgressPolicy
from core.http.router_egress import NetworkPath
from core.models.api_key import ApiKeyRecord
from core.models.base import StrictBaseModel
from core.models.identity_models import SYSTEM_COMPANY_ID, Company, User, UserStatus
from core.models.router_key import (
    ROUTER_METHOD_CAPABILITIES,
    ROUTER_SCOPE,
    RouterImageParameter,
    RouterKeyPolicy,
    RouterMethod,
    RouterProjectId,
    RouterProjectMethod,
)
from core.models.router_operation import RouterOperation
from core.types import JsonObject
from core.utils.time import utcnow

_IMAGE_METHODS = {"images/generations": "image_parameters", "images/edits": "image_edit_parameters"}


class RouterProjectCatalog(StrictBaseModel):
    """One model alias may use different connections for different methods."""

    project_id: RouterProjectId
    budget: RouterProjectBudget
    byok: dict[str, list[RouterProjectMethod]]
    managed: dict[str, list[RouterProjectMethod]]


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
        self, scope: RouteScope, routing: RouterEgressPolicy, *,
        models: Sequence[str] | None = None, methods: Sequence[str] | None = None,
    ) -> Iterator[RouterTarget]:
        available: dict[str, bool] = {}
        for target in self.deployment.for_scope(scope, models):
            if target.binding is not None and not target.binding.covers(target.revision):
                continue
            if methods is not None and not any(method in methods for method in target.methods):
                continue
            policy = routing.egress_for(target.provider, target.endpoint, target.egress)
            if policy == "blocked":
                continue
            if policy in ("proxy", "proxy_then_direct"):
                if target.endpoint not in available:
                    available[target.endpoint] = has_permitted_proxy(self.proxy, routing, target.endpoint)
                if not available[target.endpoint]:
                    continue
            yield target

    def _available(
        self, scope: RouteScope, providers: CompanyAIProviders, routing: RouterEgressPolicy, *,
        models: Sequence[str] | None = None, methods: Sequence[str] | None = None,
    ) -> Iterator[tuple[RouterConnection, RouterMethod]]:
        for target in self._targets(scope, routing, models=models, methods=methods):
            connection = resolve_connection(target, providers, self.llm)
            if connection is None:
                continue
            for method in connection.methods:
                if methods is None or method in methods:
                    yield connection, method

    def _allowed_routes(
        self, company: Company, record: ApiKeyRecord, policy: RouterKeyPolicy,
        routing: RouterEgressPolicy, call: RouterCall | None = None,
    ) -> Iterator[tuple[RouterConnection, RouterMethod]]:
        if company.status != "active":
            raise RouterAccessDenied
        if call is not None and not call.permitted_by(policy):
            raise RouterAccessDenied
        scope = (record.company_id, record.created_by, policy.project_id, policy.cost_origin)
        providers = (
            CompanyAIProviders.from_metadata(company.metadata) if policy.billing_mode == "byok" else CompanyAIProviders()
        )
        models = list(policy.grants)
        if call is not None:
            models = call.chain.models if call.chain else [call.model]
        routes = self._available(scope, providers, routing, models=models, methods=[call.endpoint] if call else None)
        return (
            (connection, method) for connection, method in routes
            if policy.allows(connection.target.model_id, method)
            and self._approved(scope, policy, connection.target.model_id)
        )

    def _approved(self, scope: RouteScope, policy: RouterKeyPolicy, model: str) -> bool:
        publication = self.deployment.publication(scope, model)
        expected = (policy.publications or {}).get(model)
        return expected == (publication.publication_id if publication else None)

    @staticmethod
    def bind_selection(
        routes: Iterator[tuple[RouterConnection, RouterMethod]], call: RouterCall, targets: list[RouterTarget],
    ) -> tuple[RouterConnection, str | None]:
        # Recheck the entire plan under lock, including single-model requests.
        models = call.chain.models if call.chain else [call.model]
        connections: list[RouterConnection] = []
        for connection, method in routes:
            if method != call.endpoint or method not in connection.methods:
                raise RouterAccessDenied
            connections.append(connection)
        if [target.model_id for target in targets] != models or [item.target for item in connections] != targets:
            raise RouterAccessDenied
        if call.chain is None:
            return connections[0], None
        selected = connections[call.chain.models.index(call.model)]
        terms: list[tuple[str, str, str, str]] = []
        for item in connections:
            target = item.target
            if (target.maximum_usd is None) != (selected.target.maximum_usd is None):
                raise RouterAccessDenied
            terms.append((target.model_id, item.revision, str(target.maximum_usd), str(target.maximum_token_rub)))
        digest = hashlib.sha256(json.dumps(terms, separators=(",", ":")).encode()).hexdigest()
        return selected, digest

    @staticmethod
    def _supports(target: RouterTarget, method: str, catalog: dict[str, CatalogEntry]) -> bool:
        key = target.catalog_id
        if key is None:
            # Company capabilities are checked against the connection in resolve_connection.
            return True
        entry = catalog.get(key)
        if target.binding is not None and (
            entry is None
            or (target.binding.profile == "function_chat_v1" and not entry.supports_tools)
            or (target.binding.profile == "vision_chat_v1" and "image" not in entry.input_modalities)
        ):
            return False
        supported = ROUTER_CATALOG_METHODS.get(target.provider)
        if supported is not None and method not in supported:
            return False
        if entry is None:
            return supported is None and method not in _IMAGE_METHODS
        if method in _IMAGE_METHODS and target.provider == "openrouter":
            if image_parameters(entry.payload, editing=method == "images/edits") is None:
                return False
        return entry.usable_for(ROUTER_METHOD_CAPABILITIES[method])

    def _eligible_groups(
        self, scope: RouteScope, routes: Iterator[tuple[RouterConnection, RouterMethod]],
        catalog: dict[str, CatalogEntry], *, issuing: bool = False,
    ) -> Iterator[tuple[tuple[RouterConnection, ...], RouterMethod]]:
        """One choice per method. Only a verified publication can have multiple recipients."""
        eligible: Iterator[tuple[RouterConnection, RouterMethod]] = (
            (item, method) for item, method in routes if self._supports(item.target, method, catalog)
        )
        for model, records in groupby(eligible, lambda pair: pair[0].target.model_id):
            publication = self.deployment.publication(scope, model)
            if publication is None:
                for item, method in records:
                    yield (item,), method
                continue
            # The deployment index orders members by unique, explicit priority.
            # A new key may approve only a fully reviewable set of recipients.
            candidates = tuple(item for item, _ in records)
            if issuing and [item.target.provider for item in candidates] != publication.providers:
                continue
            yield candidates, "chat/completions"

    def _choices(
        self, scope: RouteScope, routes: Iterator[tuple[RouterConnection, RouterMethod]], catalog: dict[str, CatalogEntry],
    ) -> Iterator[tuple[RouterConnection, RouterMethod]]:
        for candidates, method in self._eligible_groups(scope, routes, catalog):
            yield candidates[0], method

    @staticmethod
    def _context_length(
        target: RouterTarget, method: RouterMethod, catalog: dict[str, CatalogEntry],
    ) -> int | None:
        if ROUTER_METHOD_CAPABILITIES[method] != "llm_chat" or not (key := target.catalog_id):
            return None
        entry = catalog.get(key)
        size = entry.context_length if entry else None
        return size if size is not None and size > 0 else None

    @staticmethod
    def _image_parameters(
        target: RouterTarget, method: RouterMethod, catalog: dict[str, CatalogEntry],
    ) -> JsonObject | None:
        if method in _IMAGE_METHODS and target.provider == "openrouter" and (key := target.catalog_id):
            return image_parameters(catalog[key].payload, editing=method == "images/edits")
        return None

    def _preview(
        self, scope: RouteScope, providers: CompanyAIProviders, catalog: dict[str, CatalogEntry],
        *, routing: RouterEgressPolicy, budget: RouterProjectBudget, models: Sequence[str] | None = None,
    ) -> dict[str, list[RouterProjectMethod]]:
        offers: dict[str, list[RouterProjectMethod]] = {}
        routes = self._available(scope, providers, routing, models=models)
        for candidates, method in self._eligible_groups(scope, routes, catalog, issuing=True):
            connection = candidates[0]
            target = connection.target
            publication = self.deployment.publication(scope, target.model_id)
            params = self._image_parameters(target, method, catalog)
            context = None if publication else self._context_length(target, method, catalog)
            label = connection.provider_label or provider_display_name(target.provider)
            # A version of this offer only. Reordering a page or publishing another
            # method must not invalidate an administrator's unrelated selections.
            terms = json.dumps([
                "router-offer-v1", scope, budget.revision, target.model_id, method, connection.revision, label,
                str(target.maximum_usd), str(target.maximum_token_rub), context, params,
                *([publication.publication_id, [(item.revision, item.provider_label) for item in candidates[1:]]]
                  if publication else []),
            ], sort_keys=True, separators=(",", ":")).encode()
            offer_id = hmac.digest(self.deployment.service_token.get_secret_value().encode(), terms, "sha256").hex()
            offers.setdefault(target.model_id, []).append(RouterProjectMethod(
                project_check=budget.check(target.cost_origin, target.maximum_token_rub),
                maximum_token_rub=target.maximum_token_rub, maximum_usd=target.maximum_usd,
                offer_id=offer_id, method=method, provider=target.provider, byok_task=target.byok_task,
                context_length=context, provider_label=label, publication=publication,
                image_parameters={name: RouterImageParameter.model_validate(rule) for name, rule in params.items()}
                if params else None,
            ))
        return offers

    async def matches_offers(
        self, company: Company, user_id: str, policy: RouterKeyPolicy, confirmed: list[str],
    ) -> bool:
        """Compare the exact grant set before issuance. Never admit, reserve or dispatch."""
        if self.deployment.draining or company.status != "active":
            return False
        count = sum(map(len, policy.grants.values()))
        if len(confirmed) != count or len(set(confirmed)) != count:
            return False
        scope = (company.company_id, user_id, policy.project_id, policy.cost_origin)
        models = list(policy.grants)
        if not all(self._approved(scope, policy, model) for model in models):
            return False
        entries = await self._project_entries(self.deployment.for_scope(scope, models))
        providers = CompanyAIProviders.from_metadata(company.metadata) if policy.billing_mode == "byok" else CompanyAIProviders()
        budgets = await self.control.billing.router_project_budgets(company.company_id, [policy.project_id], at=utcnow())
        routing = await network_policy(self.control.egress.policy, company.company_id)
        offers = self._preview(scope, providers, entries, routing=routing, budget=budgets[policy.project_id], models=models)
        current = {offer.offer_id for model, group in offers.items() for offer in group if policy.allows(model, offer.method)}
        return current == set(confirmed)

    async def project_catalogs(
        self, company: Company, user_id: str, *, offset: int, limit: int,
    ) -> tuple[list[RouterProjectCatalog], int]:
        """Console preview for the authenticated administrator. Never reads plaintext BYOK."""
        if self.deployment.draining or company.status != "active":
            return [], 0
        projects = self.deployment.projects_for(company.company_id, user_id)
        providers = CompanyAIProviders.from_metadata(company.metadata)
        page: list[RouterProjectCatalog] = []
        visible = projects[offset:offset + limit]
        catalog = await self._project_entries(
            target for project in visible
            for payer in ("company", "platform")
            for target in self.deployment.for_scope((company.company_id, user_id, project, payer))
        )
        budgets = await self.control.billing.router_project_budgets(company.company_id, visible, at=utcnow())
        routing = await network_policy(self.control.egress.policy, company.company_id)
        for project in visible:
            budget = budgets[project]
            scope = (company.company_id, user_id, project)
            page.append(RouterProjectCatalog(
                project_id=project, budget=budget,
                byok=self._preview((*scope, "company"), providers, catalog, routing=routing, budget=budget),
                managed=self._preview((*scope, "platform"), providers, catalog, routing=routing, budget=budget),
            ))
        return page, len(projects)

    @staticmethod
    async def _project_entries(targets: Iterator[RouterTarget]) -> dict[str, CatalogEntry]:
        basic: set[str] = set()
        images: set[str] = set()
        for target in targets:
            if key := target.catalog_id:
                if target.provider == "openrouter" and any(method in _IMAGE_METHODS for method in target.methods):
                    images.add(key)
                else:
                    basic.add(key)
        catalog = await AIModelRecord.catalog_entries_by_id_unordered(basic - images)
        if images:
            catalog.update(await AIModelRecord.catalog_entries_by_id_unordered(images, include_payload=True))
        return catalog

    async def catalog(self, token: str) -> list[JsonObject]:
        record, policy = await self._authenticate(token)
        company = await Company.get(record.company_id)
        if company is None:
            raise RouterAccessDenied
        routing = await network_policy(self.control.egress.policy, record.company_id)
        routes = list(self._allowed_routes(company, record, policy, routing))
        catalog = await self._project_entries(conn.target for conn, _ in routes)
        allowed: dict[str, list[RouterMethod]] = {}
        contexts: dict[str, int | None] = {}
        images: dict[str, JsonObject] = {}
        scope = (record.company_id, record.created_by, policy.project_id, policy.cost_origin)
        for connection, method in self._choices(scope, iter(routes), catalog):
            target = connection.target
            allowed.setdefault(target.model_id, []).append(method)
            # A public alias can span multiple connections. Never promise a limit from just one.
            size = None if target.binding else self._context_length(target, method, catalog)
            if contexts.setdefault(target.model_id, size) != size:
                contexts[target.model_id] = None
            if (params := self._image_parameters(target, method, catalog)) is not None:
                images.setdefault(target.model_id, {})[_IMAGE_METHODS[method]] = params
        return [
            {
                "id": model, "owned_by": "router", "created": 0, "allowed_methods": list(methods),
                "capabilities": list(dict.fromkeys(ROUTER_METHOD_CAPABILITIES[method] for method in methods)),
                **({"route_profile": pub.profile} if (pub := self.deployment.publication(scope, model)) else {}),
                **({"context_length": size} if (size := contexts[model]) is not None else {}),
                **images.get(model, {}),
            }
            for model, methods in allowed.items()
        ]

    async def authorize_inference(self, company_id: str, principal: str) -> None:
        company = await Company.get(company_id)
        user = await User.get(principal)
        if (company is None or company.status != "active" or user is None or user.status != UserStatus.ACTIVE
                or not await self.authz.can_view(AuthzObject.company(company_id), user_id=principal)):
            raise RouterAccessDenied

    async def _flow_target(
        self, claims: FlowClaims | ProxyClaims, call: RouterCall, proxy: ProxyConfig,
    ) -> RouterTarget | LocalChat:
        if (call.endpoint != claims.route.method or call.stream != (call.endpoint == "chat/completions")
                or call.model != claims.route.model
                or call.idempotency_digest is not None or not claims.user_id):
            raise RouterAccessDenied
        if call.endpoint in ("images/generations", "generateContent") and (
            claims.route.free_pool or (isinstance(claims, FlowClaims) and claims.purpose != "image")
            or (isinstance(claims, ProxyClaims) and claims.scope.kind not in (
                "image_transform", "office_editor", "execution", "evaluation",
            ))
        ):
            raise RouterAccessDenied
        for user_id in {claims.user_id, claims.executor}:
            user = await User.get(user_id)
            if user is None or user.status != UserStatus.ACTIVE or not await self.authz.can_view(
                AuthzObject.company(claims.company_id), user_id=user_id,
            ):
                raise RouterAccessDenied
        owner = (claims.company_id, claims.executor, claims.scope if isinstance(claims, ProxyClaims) else claims.flow_id)
        if not claims.route.free_pool:
            route = claims.route
            grants = self.deployment.flow_routes(*owner, route.cost_origin, route.provider, route.model, route.method)
            if len(grants) == 1:
                return grants[0]
            if not grants or route.cost_origin != "company":
                raise RouterAccessDenied
            # Two company tasks or custom endpoints can share the same model ID.
            # Only the signed generation can disambiguate. Admission checks it again under lock.
            company = await Company.get(claims.company_id)
            if company is None:
                raise RouterAccessDenied
            providers = CompanyAIProviders.from_metadata(company.metadata)
            matched = [
                grant for grant in grants
                if resolve_connection(grant, providers, self.llm, connection=route.connection) is not None
            ]
            if len(matched) != 1:
                raise RouterAccessDenied
            return matched[0]
        if claims.route.provider == PROVIDER_INFERENCE:
            # The deployment grants a single local resource to authenticated platform turns.
            # No external provider, API key, caller-supplied URL or probe may use this grant.
            if (not self.deployment.inference_project or call.chain or call.endpoint != "chat/completions"
                    or claims.route.endpoint_digest != endpoint_digest(LOCAL_CHAT_ENDPOINT)
                    or isinstance(claims, ProxyClaims) and claims.scope.kind == "provider_probe"):
                raise RouterAccessDenied
            chat = await local_chat(self.llm.platform_free_pool)
            if (chat is None or chat.entry.api_model_id != call.model or chat.connection != claims.route.connection
                    or (call.max_tokens is not None and not 0 < call.max_tokens <= chat.entry.max_tokens)):
                raise RouterAccessDenied
            return chat
        pool = self.deployment.free_pool(*owner)
        if pool is None or self.free_models is None:
            raise RouterAccessDenied
        if isinstance(claims, ProxyClaims) and claims.scope.kind == "provider_probe":
            if (claims.company_id != SYSTEM_COMPANY_ID or claims.scope.resource_id != claims.route.provider
                    or claims.route.attempt != 0
                    or not await self.authz.check_company_admin(company_id=claims.company_id, user_id=claims.user_id)
                    or provider_smoke_model(self.llm, claims.route.provider) != claims.route.model):
                raise RouterAccessDenied
        records = await self.free_models.read_records(self.llm, proxy=proxy)
        if not any(r.provider == claims.route.provider and r.id == claims.route.model for r in records):
            raise RouterAccessDenied
        return VerifiedPoolTarget(
            company_id=pool.company_id, user_id=pool.user_id, flow_id=pool.flow_id,
            proxy_scope=pool.proxy_scope, project_id=pool.project_id,
            provider=claims.route.provider, model_id=claims.route.model, provider_model=claims.route.model, methods=["chat/completions"],
            endpoint=resolve_provider_openai_v1_base_url(self.llm, claims.route.provider).rstrip("/"),
            egress=pool.egress, revision="platform_free",
        )

    @staticmethod
    def _check_members(company: Company, user: str, executor: str) -> None:
        if any(uid != company.owner_user_id and not company.members.get(uid) for uid in {user, executor}):
            raise RouterAccessDenied

    @staticmethod
    def _bind_turn(
        call: RouterCall, binding: RouterBinding, flow: FlowClaims | ProxyClaims | None, selection_digest: str | None = None,
    ) -> RouterAdmission:
        admission = call.bind(binding, selection_digest=selection_digest)
        if flow is not None and flow.route.attempt:
            prior = admission.model_copy(update={"idempotency_digest": turn_idempotency(flow, flow.route.attempt - 1)})
            admission.previous_scope = prior.scope_digest()
        return admission

    async def _admit_chat(
        self, flow: FlowClaims | ProxyClaims, call: RouterCall, chat: LocalChat, timing: AdmissionTiming,
    ) -> tuple[RouterOperation, JsonObject]:
        user, digest = flow.user_id, call.inference_digest
        scope = flow.scope if isinstance(flow, ProxyClaims) else flow.flow_id
        pool = self.deployment.free_pool(flow.company_id, flow.executor, scope)
        # Rejections and retries are scoped to a project, even across providers.
        project = pool.project_id if pool else self.deployment.inference_project
        cache = self.free_models
        if not user or not project or not digest or cache is None:
            raise RouterAccessDenied
        binding = RouterBinding(
            company_id=flow.company_id, user_id=user, principal_id=flow.principal, project_id=project,
            connection_revision=chat.connection, cost_origin="platform", free_provider=PROVIDER_INFERENCE,
        )

        def authorize(company: Company) -> tuple[RouterAdmission, None]:
            if company.status != "active":
                raise RouterAccessDenied
            self._check_members(company, user, flow.executor)
            return self._bind_turn(call, binding, flow), None

        async def before_commit(operation: RouterOperation, _: None) -> None:
            await cache.reserve_quota(
                self.llm.platform_free_pool.quotas.get(PROVIDER_INFERENCE), PROVIDER_INFERENCE, flow.company_id,
                project, operation.operation_id,
            )

        timing.begin("reserve")
        operation, _ = await self.control.admit(
            flow.company_id, self.control.egress.inference_path(), authorize, before_commit=before_commit,
        )
        expires = execution_token_exp(15)
        intent = Intent(
            exp=expires, audience="router.inference", attempt=call.operation_id.hex, company=flow.company_id,
            principal=user, method="chat/completions", model=call.model, digest=digest, purpose="execute",
        )
        permit = Permit(
            exp=expires, audience="inference.execute", intent=intent, generation=chat.generation,
            revision=chat.entry.revision,
        )
        timing.begin(None)
        return operation, {
            "operation_id": operation.operation_id, "reservation_id": operation.reservation_id,
            "permit": issue_execution_token(permit),
        }

    async def admit(
        self, token: str, call: RouterCall, timing: AdmissionTiming, *, reconnect: bool = False,
    ) -> tuple[RouterOperation, JsonObject]:
        timing.begin("identity")
        flow: FlowClaims | ProxyClaims | None = None
        proxy = self.proxy
        publication_catalog: dict[str, CatalogEntry] | None = None
        if token.startswith(FLOW_PREFIX):
            try:
                flow = authenticate_turn(token, call.wire_digest)
            except ValueError as exc:
                raise InvalidRouterKey from exc
            timing.begin("roles")
            routing = await network_policy(self.control.egress.policy, flow.company_id)
            proxy = self.proxy.model_copy(update={"router": routing})
            target = await self._flow_target(flow, call, proxy)
            call = call.model_copy(update={"idempotency_digest": turn_idempotency(flow, flow.route.attempt)})
            if isinstance(target, LocalChat):
                if reconnect:
                    raise RouterAccessDenied
                return await self._admit_chat(flow, call, target, timing)
            planned = target
            targets = [planned]
            if call.chain or flow.route.endpoint_digest != endpoint_digest(planned.endpoint):
                raise RouterAccessDenied
            principal_id = flow.principal
            if not flow.user_id:
                raise RouterAccessDenied
            user_id = flow.user_id
        else:
            principal, initial = await self._authenticate(token, timing)
            if not call.permitted_by(initial):
                raise RouterAccessDenied
            scope = (principal.company_id, principal.created_by, initial.project_id, initial.cost_origin)
            models = call.chain.models if call.chain else [call.model]
            routing = await network_policy(self.control.egress.policy, principal.company_id)
            publications = [self.deployment.publication(scope, model) for model in models]
            if any(publications):
                # The chain digest pins every chosen recipient. Billing also
                # rejects a network reconnect with a changed connection revision.
                company = await Company.get(principal.company_id)
                if company is None:
                    raise RouterAccessDenied
                if not all(self._approved(scope, initial, model) for model in models):
                    raise RouterAccessDenied
                if call.route_profile is None or (
                    call.route_profile != "text_chat_v1"
                    and any(pub is None or pub.profile != call.route_profile for pub in publications)
                ):
                    raise UnsupportedRouteProfile
                publication_catalog = await self._project_entries(self.deployment.for_scope(scope, models))
                choices = self._choices(scope, self._allowed_routes(company, principal, initial, routing, call), publication_catalog)
                targets = [connection.target for connection, _ in choices]
            else:
                targets = list(self._targets(scope, routing, models=models, methods=[call.endpoint]))
            if [target.model_id for target in targets] != models:
                raise RouterAccessDenied
            planned = targets[models.index(call.model)]
            principal_id = principal.key_id
            user_id = principal.created_by
        # Verified pool targets were checked as a batch while reading the snapshot.
        if not isinstance(planned, VerifiedPoolTarget) and publication_catalog is None:
            check_images = call.endpoint in _IMAGE_METHODS and planned.provider == "openrouter"
            catalog = await AIModelRecord.catalog_entries_by_id_unordered(
                {key for target in targets if (key := target.catalog_id)}, include_payload=check_images,
            )
            if flow and call.endpoint == "generateContent":
                inputs = call.pricing_dimensions.get("input_images")
                entry = catalog.get(planned.catalog_id or "")
                if (planned.provider != "google" or call.api_version != "v1beta" or type(inputs) is not int
                        or inputs < 0 or inputs > 14 or entry is None):
                    raise RouterAccessDenied
                capability = "image_edit" if inputs else "image_gen"
                if (planned.byok_task is not None and planned.byok_task != capability) or not entry.usable_for(capability):
                    raise RouterAccessDenied
            elif not all(self._supports(target, call.endpoint, catalog) for target in targets):
                raise RouterAccessDenied
            if check_images and (key := planned.catalog_id):
                parameters = image_parameters(catalog[key].payload, editing=call.endpoint == "images/edits")
                if parameters is None:
                    raise RouterAccessDenied
                call.check_image_parameters(parameters)
        timing.begin("egress")
        network = routing.egress_for(planned.provider, planned.endpoint, planned.egress)
        if network == "blocked" or (network in ("proxy", "proxy_then_direct") and not self.proxy.enabled):
            raise RouterAccessDenied
        previous = None
        if reconnect:
            original = await RouterOperation.get(str(call.operation_id))
            if (original is None or not original.allows_reconnect() or original.network_path is None
                    or original.company_id != planned.company_id or original.principal_id != principal_id
                    or original.request_digest != call.request_digest or network == "direct" or not self.proxy.enabled):
                raise RouterAccessDenied
            previous = NetworkPath.model_validate(original.network_path)
        # Read optional network statistics before taking the key and company locks.
        path, egress = await self.control.egress.plan(
            planned.endpoint, network, self.proxy.proxies if self.proxy.enabled else [], previous=previous,
        )
        current: ApiKeyRecord | None = None
        policy: RouterKeyPolicy | None = None
        grant: JsonObject = {}

        async def lock_principal() -> None:
            nonlocal current, policy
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
            if (company.status != "active"
                    or routing.egress_for(planned.provider, planned.endpoint, planned.egress) != network
                    or (path.proxy is not None and (
                        not self.proxy.enabled
                        or self.control.egress.candidates(planned.endpoint, self.proxy.proxies).get(path.proxy) != egress
                    ))):
                raise RouterAccessDenied
            selection_digest = None
            if flow is not None:
                self._check_members(company, user_id, flow.executor)
                providers = (CompanyAIProviders.from_metadata(company.metadata)
                             if planned.cost_origin == "company" else CompanyAIProviders())
                selected = resolve_connection(
                    planned, providers, self.llm,
                    connection=flow.route.connection,
                )
                if selected is None or call.endpoint not in selected.methods:
                    raise RouterAccessDenied
                connection = selected
            elif current is not None and policy is not None:
                routes = self._allowed_routes(company, current, policy, routing, call)
                if publication_catalog is not None:
                    routes = self._choices(
                        (current.company_id, current.created_by, policy.project_id, policy.cost_origin),
                        routes, publication_catalog,
                    )
                connection, selection_digest = self.bind_selection(
                    routes, call, targets,
                )
            else:
                raise InvalidRouterKey
            selection = None
            if planned.binding is not None:
                publication = self.deployment.publication(
                    (planned.company_id, planned.user_id, planned.project_id, planned.cost_origin), planned.model_id,
                )
                if publication is None or planned.provider not in publication.providers:
                    raise RouterAccessDenied
                selection = RouterModelSelection(
                    version=publication.version, provider=planned.provider,
                    position=publication.providers.index(planned.provider) + 1,
                )
            binding = RouterBinding(
                model_selection=selection,
                company_id=company.company_id, user_id=user_id, principal_id=principal_id,
                project_id=planned.project_id, connection_revision=connection.revision, cost_origin=planned.cost_origin,
                maximum_usd=planned.maximum_usd, maximum_token_rub=planned.maximum_token_rub,
                free_provider=planned.provider if isinstance(planned, VerifiedPoolTarget) else None,
                daily_limit_rub=policy.daily_limit_rub if policy else None,
            )
            timing.begin("reserve")
            return self._bind_turn(call, binding, flow, selection_digest), connection

        async def before_commit(operation: RouterOperation, connection: RouterConnection) -> None:
            current_policy = await network_policy(self.control.egress.policy, planned.company_id)
            if any(current_policy.egress_for(t.provider, t.endpoint, t.egress)
                   != routing.egress_for(t.provider, t.endpoint, t.egress) for t in targets):
                raise RouterAccessDenied
            # After duplicate/replay detection, before committing the grant. A
            # failed quota check rolls back the SQL operation and sends no body.
            if isinstance(planned, VerifiedPoolTarget):
                # Reconnects also need a current approval, but never a second reservation.
                spend = await lock_free_spend_policy(self.llm, planned.provider)
                if self.free_models is None or not eligible_for_free_pool(self.llm, proxy, planned.provider, spend):
                    raise RouterAccessDenied
                if previous is None:
                    await self.free_models.reserve_quota(
                        spend.quota, planned.provider, planned.company_id, planned.project_id, operation.operation_id,
                    )
            timing.begin("commit")
            if current is not None and (
                policy is None or policy.expires_at <= utcnow() or not current.accepts_router_generation(token)
            ):
                raise InvalidRouterKey
            if any(target.binding and not target.binding.covers(target.revision) for target in targets):
                raise RouterAccessDenied
            target = connection.target
            grant.update({"operation_id": operation.operation_id, "egress": egress})
            if previous is None:
                if "prompt_cache_key" in call.fields or "session_id" in call.fields:
                    grant["cache_scope"] = operation.connection_revision
                grant.update({
                    "adapter": target.adapter,
                    "provider_model": target.provider_model,
                    "endpoint": target.endpoint,
                    "credential": connection.wire_credential(),
                    "cost_origin": operation.cost_origin,
                    "free_pool": isinstance(target, VerifiedPoolTarget),
                    "reservation_id": operation.reservation_id,
                    "can_replace_proxy": path.can_replace,
                    **({"direct_backup": True} if path.alternate_direct else {}),
                })

        timing.begin("key_lock")
        operation, _ = await self.control.admit(
            planned.company_id, path, authorize, previous=previous,
            lock_principal=lock_principal, before_commit=before_commit,
        )
        timing.begin(None)
        if previous is not None and previous.proxy is not None:
            await self.control.egress.observe(previous, None, failed=True)
        return operation, grant
