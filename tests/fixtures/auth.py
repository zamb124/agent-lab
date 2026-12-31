"""
Фикстуры для авторизации в тестах NETWORKLE и E2E UI.

Две компании (`system`, `company2`), четыре пользователя с ролями owner/admin и member.
Для браузера (pytest Playwright): см. tests/ui/conftest.py — `ui_page_system`, `ui_page_system_member`,
`ui_page_company2`, `ui_page_company2_member`, `page` / `ui_page_anonymous` без cookie.

Токены:
1. auth_token_system / auth_headers_system — system, owner+admin
2. auth_token_system_user2 / auth_headers_system_user2 — system, member
3. auth_token_company2 / auth_headers_company2 — company2, owner+admin
4. auth_token_company2_user2 / auth_headers_company2_user2 — company2, member

Membership roster пишется в shared storage и dual-write в OpenFGA
(`sync_company_member_roles`) — PDP/broadcast читают только FGA.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Callable, Coroutine, Generator, Sequence
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from typing import Literal

import pytest
import pytest_asyncio
from oxyde.exceptions import UniqueViolationError

from apps.frontend.di import FrontendDi
from core.authz.company_sync import sync_company_member_roles
from core.authz.group_sync import sync_user_groups
from core.authz.service import AuthzService
from core.config.models import OpenFGAConfig
from core.context import require_context, reset_context, set_context
from core.identity.company_membership import set_company_member_roles
from core.models.context_models import Context
from core.models.i18n_models import Language
from core.models.identity_models import Company, User
from core.utils.tokens import TokenType, get_token_service
from tests.fixtures.ai_provider_defaults import (
    company_with_test_ai_provider_defaults,
    make_test_company,
)

_TEST_ADMIN_GROUPS: tuple[str, ...] = ("admin", "developers")


async def ensure_test_company_member(
    *,
    company_id: str,
    company_name: str,
    user_id: str,
    roles: list[str],
    subdomain: str | None = None,
    platform_llm: bool = False,
) -> None:
    """Членство пишется отдельно от остальной строки компании.

    Полный ``Company.set`` затирает ``members``, которых параллельный воркер
    только что добавил.
    """
    existing = await Company.get(company_id)
    if existing is None:
        company_kwargs: dict[str, str] = {}
        if subdomain is not None:
            company_kwargs["subdomain"] = subdomain
        company = make_test_company(
            company_id=company_id,
            name=company_name,
            owner_user_id=user_id,
            members={user_id: roles},
            platform_llm=platform_llm,
            **company_kwargs,
        )
        try:
            _ = await Company.create(company)
            return
        except UniqueViolationError:
            existing = await Company.get(company_id)
            if existing is None:
                raise
    if platform_llm:
        raise ValueError("Platform routing requires a fresh private company")
    if subdomain is not None and existing.subdomain != subdomain:
        existing.subdomain = subdomain
        _ = await existing.save(update_fields=["subdomain"])
    patched = company_with_test_ai_provider_defaults(existing)
    if patched.metadata != existing.metadata:
        existing.metadata = patched.metadata
        _ = await existing.save(update_fields=["metadata"])
    _ = await Company.put_member_roles(company_id, user_id, roles)


async def sync_test_company_membership(
    authz: AuthzService,
    *,
    company_id: str,
    user_id: str,
    roles: Sequence[str],
) -> None:
    await sync_company_member_roles(
        authz,
        company_id=company_id,
        user_id=user_id,
        roles=roles,
    )


async def sync_test_admin_groups(
    authz: AuthzService, *, user_id: str, company_ids: Sequence[str]
) -> None:
    """Platform groups for group-locked flows (example_react permission admin/developers)."""
    await sync_user_groups(
        authz,
        user_id=user_id,
        groups=_TEST_ADMIN_GROUPS,
        company_ids=company_ids,
        previous_groups=[],
    )


async def set_test_company_member_roles(
    authz: AuthzService,
    *,
    company_id: str,
    user_id: str,
    roles: Sequence[str],
) -> None:
    """Roster + OpenFGA dual-write for test membership mutations."""
    _ = await Company.put_member_roles(company_id, user_id, roles)
    await sync_test_company_membership(
        authz,
        company_id=company_id,
        user_id=user_id,
        roles=roles,
    )


@contextmanager
def temporary_company_context(
    company_id: str,
    *,
    subdomain: str | None = None,
) -> Generator[None, None, None]:
    """Поднимает минимальный Context с `active_company` для записи в KV.

    Префикс storage: ``company:{subdomain or company_id}:`` (см. `BaseRepository`).
    Если у компании в БД задан subdomain (UI E2E ``ui-gwN``), его нужно передать —
    иначе seed уйдёт в ключ ``company:{company_id}:``, а runtime читает
    ``company:{subdomain}:``.
    """
    company = Company(
        company_id=company_id,
        name=f"Test {company_id}",
        owner_user_id="seed_owner",
        members={},
        subdomain=subdomain,
    )
    user = User(
        user_id="seed_owner",
        name="seed",
        active_company_id=company_id,
        companies={company_id: ["owner"]},
    )
    token = set_context(
        Context(
            user=user,
            active_company=company,
            user_companies=[company],
            channel="test",
            language=Language.RU,
        )
    )
    try:
        yield
    finally:
        reset_context(token)


@dataclass(frozen=True, slots=True)
class Principal:
    """A validated session is the only source of actor, tenant and HTTP identity."""

    token: str = field(repr=False)
    user_id: str = field(init=False)
    company_id: str = field(init=False)

    def __post_init__(self) -> None:
        data = get_token_service().validate_token(self.token)
        if data is None or data.token_type != TokenType.SESSION or not data.user_id or not data.company_id:
            raise ValueError("Expected an authenticated company session")
        object.__setattr__(self, "user_id", data.user_id)
        object.__setattr__(self, "company_id", data.company_id)

    @asynccontextmanager
    async def context(self) -> AsyncIterator[Context]:
        """Bind the actual persisted account and restore the caller even on failure."""
        company = await Company.get(self.company_id)
        user = await User.get(self.user_id)
        if not company or not user or self.user_id not in company.members:
            raise ValueError("Principal requires an active membership")
        context = Context(
            user=user, active_company=company, user_companies=[company],
            session_id=uuid.uuid4().hex, channel="test",
        )
        token = set_context(context)
        try:
            yield context
        finally:
            reset_context(token)

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    @property
    def cookie_headers(self) -> dict[str, str]:
        return {"Cookie": f"auth_token={self.token}; session_id={self.user_id}"}


@dataclass(frozen=True, slots=True, kw_only=True)
class AccountCompany:
    company_id: str
    name: str
    email_domain: str
    subdomain: str | None = None
    platform_llm: bool = False

    def principal(self, token: str) -> Principal:
        actor = Principal(token)
        if actor.company_id != self.company_id:
            raise ValueError("Session belongs to a different company")
        return actor

    async def provision(
        self, di: FrontendDi, *, user_id: str, name: str, roles: list[str],
        platform_admin: bool = False, include_roles: bool = True,
    ) -> Principal:
        if not user_id or not self.company_id or not roles or (platform_admin and "admin" not in roles):
            raise ValueError("Expected a user, a company and matching membership roles")
        await ensure_test_company_member(
            company_id=self.company_id, company_name=self.name, user_id=user_id,
            roles=roles, subdomain=self.subdomain, platform_llm=self.platform_llm,
        )
        _ = await User.set(User(
            user_id=user_id, name=name, emails=[f"{user_id}@{self.email_domain}"],
            companies={self.company_id: roles}, active_company_id=self.company_id,
        ))
        await sync_test_company_membership(
            di.authz_service, company_id=self.company_id, user_id=user_id, roles=roles
        )
        if platform_admin:
            await sync_test_admin_groups(di.authz_service, user_id=user_id, company_ids=[self.company_id])
        return Principal(get_token_service().create_token(
            user_id, company_id=self.company_id, roles=roles if include_roles else [],
        ))


async def seed_principal(
    frontend_di: FrontendDi, *, unique_id: str, company_id: str | None = None, roles: list[str] | None = None,
    platform_llm: bool = False,
) -> Principal:
    """A private company by default, or an additional member of an existing company."""
    if platform_llm and company_id is not None:
        raise ValueError("Platform routing requires a fresh private company")
    tenant = company_id if company_id is not None else f"live-frontend-co-{unique_id}"
    company = AccountCompany(
        company_id=tenant, name=f"Live frontend company {unique_id}", email_domain="test.local",
        subdomain=tenant if company_id is None else None, platform_llm=platform_llm,
    )
    return await company.provision(
        frontend_di, user_id=f"live-frontend-user-{unique_id}", name=f"Live frontend {unique_id}",
        roles=roles if roles is not None else ["owner", "admin"],
    )


async def principal_without_email(frontend_di: FrontendDi, unique_id: str) -> Principal:
    principal = await seed_principal(frontend_di, unique_id=unique_id)
    user = await User.get(principal.user_id)
    assert user is not None
    user.emails = []
    _ = await User.set(user)
    return principal


async def seed_default_memberships(authz: AuthzService) -> None:
    roles = ["owner", "admin"]
    for user_id in ("test_user", "test-user", "system", "seed_owner"):
        existing = await User.get(user_id)
        if existing is None:
            _ = await User.set(
                User(
                    user_id=user_id,
                    name=user_id,
                    emails=[f"{user_id}@test.local"],
                    companies={"system": roles},
                    active_company_id="system",
                )
            )
        else:
            companies = dict(existing.companies)
            companies["system"] = roles
            existing.companies = companies
            if existing.active_company_id == "":
                existing.active_company_id = "system"
                _ = await existing.save(
                    update_fields=["companies", "active_company_id"],
                )
            else:
                _ = await existing.save(update_fields=["companies"])
        _ = await Company.put_member_roles("system", user_id, roles)
        await sync_test_company_membership(
            authz,
            company_id="system",
            user_id=user_id,
            roles=roles,
        )
        await sync_test_admin_groups(authz, user_id=user_id, company_ids=["system"])


@dataclass(frozen=True, slots=True, kw_only=True)
class CompanyAccounts:
    company: AccountCompany
    label: str
    owner_id: str
    member_id: str
    platform_admin: bool = False
    token_roles: Literal["both", "owner", "none"] = "both"

    def __post_init__(self) -> None:
        if not self.owner_id or not self.member_id or self.owner_id == self.member_id:
            raise ValueError("Owner and member require distinct IDs")

    async def owner(self, di: FrontendDi) -> Principal:
        return await self.company.provision(
            di, user_id=self.owner_id, name=f"{self.label} User 1", roles=["owner", "admin"],
            platform_admin=self.platform_admin, include_roles=self.token_roles != "none",
        )

    async def member(self, di: FrontendDi) -> Principal:
        return await self.company.provision(
            di, user_id=self.member_id, name=f"{self.label} User 2", roles=["member"],
            include_roles=self.token_roles == "both",
        )


@dataclass(frozen=True, slots=True)
class Accounts:
    primary: CompanyAccounts
    secondary: CompanyAccounts

    def __post_init__(self) -> None:
        if self.primary.company.company_id == self.secondary.company.company_id:
            raise ValueError("Cross-company scenarios require distinct companies")
        if {self.primary.owner_id, self.primary.member_id} & {self.secondary.owner_id, self.secondary.member_id}:
            raise ValueError("Cross-company scenarios require distinct users")

    def sessions(self, primary_token: str, secondary_token: str) -> CompanySessions:
        return CompanySessions(
            self.primary.company.principal(primary_token),
            self.secondary.company.principal(secondary_token),
        )


@dataclass(frozen=True, slots=True)
class CompanySessions:
    primary: Principal
    secondary: Principal

    async def prepare_companies(self, prepare: Callable[[Principal], Coroutine[object, object, object]]) -> None:
        """Each tenant gets its own task and company context. Join both before serving a client."""
        async with asyncio.TaskGroup() as jobs:
            for actor in (self.primary, self.secondary):
                _ = jobs.create_task(prepare(actor))


@pytest.fixture
def auth_principal(auth_token: str) -> Principal:
    return Principal(auth_token)


@pytest.fixture(scope="session")
def backend_accounts() -> Accounts:
    suffix = uuid.uuid4().hex[:8]
    return Accounts(
        CompanyAccounts(
            company=AccountCompany(company_id="system", name="System Company", email_domain="system.com"),
            label="System", owner_id=f"test_user_system_{suffix}", member_id=f"test_user_system2_{suffix}",
            platform_admin=True, token_roles="owner",
        ),
        CompanyAccounts(
            company=AccountCompany(
                company_id="company2", name="Company 2", email_domain="company2.com", subdomain="company2",
            ),
            label="Company2", owner_id=f"test_user_company2_{suffix}", member_id=f"test_user_company2_u2_{suffix}",
            platform_admin=True, token_roles="none",
        ),
    )


@pytest.fixture(scope="session")
def accounts(backend_accounts: Accounts) -> Accounts:
    return backend_accounts


@pytest_asyncio.fixture(scope="session")
async def system_admin_page_token(
    frontend_di: FrontendDi, openfga_settings: OpenFGAConfig, backend_accounts: Accounts,
) -> str:
    """Real system admin, including UI routes outside the worker's tenant."""
    _ = openfga_settings
    return (await backend_accounts.primary.owner(frontend_di)).token


@pytest.fixture(scope="session")
def auth_token_system(system_admin_page_token: str) -> str:
    return system_admin_page_token


@pytest.fixture
def signed_tool_actor(system_user_id: str) -> Generator[str, None, None]:
    """Persisted actor shared by the graph, Sandbox and the operation owner."""
    current = require_context()
    token = set_context(current.model_copy(update={
        "user": User(user_id=system_user_id, name="System"),
        "metadata": {**current.metadata, "user_id": system_user_id},
    }))
    try:
        yield system_user_id
    finally:
        reset_context(token)


@pytest_asyncio.fixture(scope="session", name="auth_token_system_user2")
async def issue_auth_token_system_user2(frontend_di: FrontendDi, auth_token_system: str, accounts: Accounts) -> str:
    _ = auth_token_system
    return (await accounts.primary.member(frontend_di)).token


@pytest_asyncio.fixture(scope="session", name="auth_token_company2")
async def issue_auth_token_company2(frontend_di: FrontendDi, openfga_settings: OpenFGAConfig, accounts: Accounts) -> str:
    _ = openfga_settings
    return (await accounts.secondary.owner(frontend_di)).token


@pytest_asyncio.fixture(scope="session", name="auth_token_company2_user2")
async def issue_auth_token_company2_user2(frontend_di: FrontendDi, auth_token_company2: str, accounts: Accounts) -> str:
    _ = auth_token_company2
    return (await accounts.secondary.member(frontend_di)).token


@pytest.fixture
def system_user_id(auth_token_system: str) -> str:
    return Principal(auth_token_system).user_id


@pytest.fixture
def system_user2_id(auth_token_system_user2: str) -> str:
    return Principal(auth_token_system_user2).user_id


@pytest.fixture
def auth_headers_system(auth_token_system: str) -> dict[str, str]:
    return Principal(auth_token_system).headers


@pytest.fixture
def auth_headers_system_user2(auth_token_system_user2: str) -> dict[str, str]:
    return Principal(auth_token_system_user2).headers


@pytest.fixture
def auth_headers_company2(auth_token_company2: str) -> dict[str, str]:
    return Principal(auth_token_company2).headers


@pytest.fixture
def auth_headers_company2_user2(auth_token_company2_user2: str) -> dict[str, str]:
    return Principal(auth_token_company2_user2).headers


@pytest.fixture
def ws_cookie_system(auth_token_system: str) -> dict[str, str]:
    return Principal(auth_token_system).cookie_headers


@pytest.fixture
def ws_cookie_system_user2(auth_token_system_user2: str) -> dict[str, str]:
    return Principal(auth_token_system_user2).cookie_headers


@pytest_asyncio.fixture(scope="session")
async def test_company_subdomains_initialized(
    frontend_di: FrontendDi,
    auth_token_system: str,
    auth_token_company2: str,
) -> None:
    """Subdomain system/company2 на строке Company (Host routing в agent E2E)."""
    _ = frontend_di
    _ = auth_token_system
    _ = auth_token_company2

    async def ensure_company_subdomain(company_id: str, slug: str) -> None:
        company = await Company.get(company_id)
        if company is None:
            raise ValueError(
                f"Компания {company_id} не найдена — сначала фикстуры auth_token_*"
            )
        if company.subdomain != slug:
            company.subdomain = slug
            _ = await company.save(update_fields=["subdomain"])

    await ensure_company_subdomain("system", "system")
    # UI E2E overrides auth_token_company2 → ui_e2e_*_c2. Agent desktop E2E still
    # expects literal company_id/subdomain "company2" for Host routing.
    company2 = await Company.get("company2")
    if company2 is None:
        owner_id = "test_company2_owner"
        company2 = make_test_company(
            company_id="company2",
            name="Company 2",
            owner_user_id=owner_id,
            members={owner_id: ["owner", "admin"]},
            subdomain="company2",
        )
        _ = await Company.set(company2)
    await ensure_company_subdomain("company2", "company2")


@contextmanager
def service_client_asgi_auth_context(auth_headers: dict[str, str]) -> Generator[None, None, None]:
    """
    Контекст с auth_token для ServiceClient при ASGI-вызовах другого сервиса (например flows → rag).
    """
    raw = auth_headers["Authorization"].replace("Bearer ", "").strip()
    token_data = get_token_service().validate_token(raw)
    if token_data is None:
        raise ValueError("Невалидный токен в service_client_asgi_auth_context")
    company_id = token_data.company_id
    if not company_id:
        raise ValueError("В токене нет company_id")
    previous = set_context(
        Context(
            user=User(user_id=token_data.user_id, name="test"),
            active_company=make_test_company(company_id=company_id, name="test"),
            channel="test",
            session_id="test",
            auth_token=raw,
        )
    )
    try:
        yield
    finally:
        reset_context(previous)


@contextmanager
def system_scope(system_user_id: str) -> Generator[User]:
    user = User(user_id=system_user_id, name="System")
    token = set_context(
        Context(
            user=user,
            active_company=make_test_company(company_id="system", name="System"),
            channel="api",
        )
    )
    try:
        yield user
    finally:
        reset_context(token)


async def seed_membership(
    authz_service: AuthzService, unique_id: str
) -> tuple[Company, User, str]:
    company_id = f"co-rev-{unique_id}"
    user_id = f"u-rev-{unique_id}"
    company = Company(
        company_id=company_id,
        name="Rev",
        subdomain=f"rev-{unique_id}",
        members={},
    )
    user = User(
        user_id=user_id,
        name="Rev User",
        companies={company_id: ["member"]},
        active_company_id=company_id,
    )
    _ = await Company.set(company)
    _ = await User.set(user)
    await set_company_member_roles(
        authz=authz_service, company=company, user=user, roles=["member"]
    )
    return company, user, company_id
