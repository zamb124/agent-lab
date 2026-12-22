"""Предусловия search-worker для любого теста, который ходит в search: system admin и runet-индекс."""

from __future__ import annotations

from functools import partial

import pytest
import pytest_asyncio

from apps.search.config import get_search_settings, reset_search_settings
from apps.search.di import SearchDi
from core.di import open_di, require_di
from core.di.kit import ProcessIdentity
from core.files.urls import resolve_files_route_segment
from core.models.identity_models import Company
from tests.fixtures.search_runet import ensure_runet_platform_index_seeded
from tests.fixtures.shared_setup import SharedFixture, SharedSetup


@pytest_asyncio.fixture(scope="session")
async def search_worker_prerequisites(
    setup_database_before_tests: None,
    shared_setup: SharedSetup,
    search_di: SearchDi,
) -> None:
    """Worker context (build_system_admin_job_context) и seed runet требуют system admin email."""
    _ = setup_database_before_tests
    await shared_setup.once(SharedFixture.search_worker_prerequisites, partial(ensure_runet_platform_index_seeded, search_di))


async def open_search_di():
    async with open_di(
        SearchDi,
        settings=get_search_settings(),
        identity=ProcessIdentity(
            service_name="search",
            files_route_segment=resolve_files_route_segment("search"),
        ),
        database="search_url",
    ) as di:
        yield di


@pytest.fixture(scope="session")
def search_di(setup_database_before_tests, search_app) -> SearchDi:
    """Seed, API and tests share the lifespan that installs the platform token service."""
    _ = setup_database_before_tests
    return require_di(search_app, SearchDi)


@pytest.fixture
def enable_serp_rerank(monkeypatch):
    """Включает SERP refine (reranker) — в общем conftest по умолчанию выключен."""
    monkeypatch.setenv("RAG__DOCUMENT_INDEXING__SEARCH_DEFAULTS__RERANKER__ENABLED", "true")
    import core.config.base as config_base

    config_base._settings_instance = None
    reset_search_settings()
    yield
    config_base._settings_instance = None
    reset_search_settings()


@pytest_asyncio.fixture
async def search_system_context(search_di, unique_id, auth_token_system):
    from core.context.context import reset_context, set_context
    from core.models.context_models import Context
    from core.models.i18n_models import Language
    from core.models.identity_models import User
    from core.utils.tokens import get_token_service

    token_data = get_token_service().validate_token(auth_token_system)
    if token_data is None:
        raise ValueError("Invalid auth token")
    user_record = await User.get(token_data.user_id)
    if user_record is None:
        raise ValueError(f"User {token_data.user_id} not found")
    company_record = await Company.get(token_data.company_id)
    if company_record is None:
        raise ValueError(f"Company {token_data.company_id} not found")

    ctx = Context(
        user=User(
            user_id=user_record.user_id,
            name=user_record.name or user_record.user_id,
            groups=user_record.groups,
        ),
        host="system",
        session_id=f"search:{unique_id}",
        channel="test",
        language=Language.RU,
        active_company=Company(
            company_id=company_record.company_id,
            name=company_record.name,
            subdomain=company_record.subdomain,
        ),
        user_companies=[],
        trace_id=f"test:search:{unique_id}",
        auth_token=auth_token_system,
    )
    token = set_context(ctx)
    try:
        yield ctx
    finally:
        reset_context(token)
