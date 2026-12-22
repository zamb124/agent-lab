"""Общие helpers для HTTP-тестов sync.

Тесты создают namespace через `NamespaceService` (таблица `namespaces` в shared).
Менеджер фильтрует активную компанию, поэтому seed поднимает `Context` и потом
сбрасывает его.
"""

from __future__ import annotations

from typing import Any

from core.di.platform import PlatformDi
from core.models.identity_models import Company, User
from core.namespace.authz.tuples import (
    platform_namespace_company_editor_tuple,
    platform_namespace_company_link,
    platform_namespace_company_viewer_tuple,
)
from core.utils.tokens import get_token_service
from tests.files.chunked_upload_helpers import platform_auxiliary_upload_spec_json
from tests.fixtures.auth import set_test_company_member_roles, temporary_company_context


async def seed_namespace_via_repo(
    di: PlatformDi,
    company_id: str,
    name: str,
    *,
    subdomain: str | None = None,
) -> str:
    """Создаёт namespace через NamespaceService (SQL + OpenFGA dual-write) DI вызывающего теста."""
    resolved_subdomain = subdomain
    if resolved_subdomain is None:
        company = await Company.get(company_id)
        if (
            company is not None
            and company.subdomain is not None
            and company.subdomain.strip() != ""
        ):
            resolved_subdomain = company.subdomain

    with temporary_company_context(company_id, subdomain=resolved_subdomain):
        existing = await di.namespace_service.get(name)
        if existing is None:
            _ = await di.namespace_service.create(
                name=name,
                description="sync test namespace",
            )
        else:
            await di.authz_service.write(
                [
                    platform_namespace_company_link(company_id, name),
                    platform_namespace_company_viewer_tuple(company_id, name),
                    platform_namespace_company_editor_tuple(company_id, name),
                ]
            )
    return name


async def create_topic_channel_via_http(
    sync_client,
    sync_auth_headers: dict[str, str] | None = None,
    *,
    company_id: str,
    unique_id: str,
    suffix: str = "",
    channel_name: str = "TopicChannel",
) -> str:
    """Создаёт topic-канал через REST sync, предварительно засеяв namespace."""
    from tests.sync.conftest import require_sync_di

    namespace = f"ns_{unique_id}_{suffix}" if suffix else f"ns_{unique_id}"
    await seed_namespace_via_repo(require_sync_di(), company_id, namespace)
    cr = await sync_client.post(
        "/sync/api/v1/channels/",
        headers=sync_auth_headers,
        json={
            "namespace": namespace,
            "type": "topic",
            "name": channel_name,
            "is_private": False,
        },
    )
    assert cr.status_code == 201, cr.text
    return cr.json()["channel_id"]


async def upload_platform_file(
    frontend_client,
    auth_headers,
    *,
    filename: str,
    content: bytes,
    content_type: str,
    is_public: bool = True,
):
    from tests.files.chunked_upload_helpers import chunked_upload_file

    return await chunked_upload_file(
        frontend_client,
        auth_headers,
        content=content,
        original_name=filename,
        content_type=content_type,
        spec_json=platform_auxiliary_upload_spec_json(is_public=is_public),
    )


_FRONTEND_HTTP_BASE_URL = "http://127.0.0.1:9004"


async def upload_platform_file_http(
    auth_token: str,
    *,
    filename: str,
    content: bytes,
    content_type: str,
    is_public: bool = True,
):
    """Upload через реальный frontend_service — нужен sync_worker и transcribe/STT."""
    from httpx2 import AsyncClient

    from tests.files.chunked_upload_helpers import chunked_upload_file

    headers = {"Authorization": f"Bearer {auth_token}"}
    async with AsyncClient(base_url=_FRONTEND_HTTP_BASE_URL, timeout=60.0) as client:
        return await chunked_upload_file(
            client,
            headers,
            content=content,
            original_name=filename,
            content_type=content_type,
            spec_json=platform_auxiliary_upload_spec_json(is_public=is_public),
        )


async def make_company_user(
    unique_id: str,
    label: str,
) -> tuple[str, str, dict[str, str]]:
    """Компания с subdomain и пользователь-владелец: (company_id, user_id, headers)."""
    from tests.sync.conftest import require_sync_di

    di = require_sync_di()
    company_id = f"test_company_{label}_{unique_id}"
    user_id = f"sync_{label}_{unique_id}"
    await Company.set(
        Company(
            company_id=company_id,
            name=f"{label} {company_id}",
            owner_user_id=user_id,
            members={user_id: ["owner", "admin"]},
            balance=1000.0,
            subdomain=f"{label}-{unique_id}".replace("_", "-"),
        )
    )
    await set_test_company_member_roles(
        di.authz_service, company_id=company_id, user_id=user_id, roles=["owner", "admin"]
    )
    await User.set(
        User(
            user_id=user_id,
            name=label,
            emails=[f"{user_id}@test.local"],
            companies={company_id: ["owner", "admin"]},
            active_company_id=company_id,
        )
    )
    token = get_token_service().create_token(user_id, company_id=company_id)
    return company_id, user_id, {"Authorization": f"Bearer {token}"}


def audio_content_block(file_payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "file/audio",
        "order": 0,
        "data": {
            "file_id": file_payload["file_id"],
            "original_name": "note.wav",
            "content_type": "audio/wav",
            "file_size": file_payload["file_size"],
            "duration_ms": 800,
        },
    }
