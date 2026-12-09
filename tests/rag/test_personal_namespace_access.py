"""Strict cross-user enforcement personal RAG namespace (scopes.mdc).

Owner-only hardening namespace.access verified structurally (require_can_view
на platform_namespace), но не было ни одного strict-теста с реальным вторым
caller'ом. Здесь: user2 аутентифицируется своей сессией и пытается искать
в personal namespace владельца — FGA обязан отказать до любой поисковой работы.
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from core.namespace import ensure_personal_namespace_for_user, personal_namespace_name
from core.models.identity_models import User

pytestmark = pytest.mark.asyncio


async def test_personal_namespace_search_forbidden_for_non_owner(
    rag_app,
    rag_client,
    crm_di,
    auth_headers_system,
    auth_headers_system_user2,
    system_user_id: str,
    setup_database_before_tests,
) -> None:
    """Чужой caller не ищет в personal namespace владельца; владелец — ищет.

    Negative: user2 → 403 на чужой personal namespace. Positive control: владелец
    проходит FGA-гейт и поиск исполняется (200), т.е. отказ специфичен владению,
    а не общей поломке endpoint'а.
    """
    _ = setup_database_before_tests
    owner_ns = personal_namespace_name(system_user_id)
    await ensure_personal_namespace_for_user(
        crm_di.namespace_service,
        User(user_id=system_user_id, name=f"Owner {system_user_id}"),
    )

    # Positive control: владелец ищет в своём personal namespace — гейт пропускает.
    owner_resp = await rag_client.post(
        f"/rag/api/v1/namespaces/{owner_ns}/search",
        json={"query": "личные заметки владельца"},
        headers=auth_headers_system,
    )
    assert owner_resp.status_code == 200, (
        f"владелец не прошёл собственный personal namespace gate: "
        f"{owner_resp.status_code} {owner_resp.text[:200]}"
    )

    # Negative: реальный второй caller — FGA отказывает до поисковой работы.
    transport = ASGITransport(app=rag_app)
    async with rag_app.router.lifespan_context(rag_app):
        async with AsyncClient(
            transport=transport,
            base_url="http://testserver",
            headers=auth_headers_system_user2,
        ) as user2_client:
            foreign_resp = await user2_client.post(
                f"/rag/api/v1/namespaces/{owner_ns}/search",
                json={"query": "чужие личные заметки"},
            )
    assert foreign_resp.status_code == 403, (
        f"УТЕЧКА: чужой personal namespace доступен non-owner caller'у: "
        f"{foreign_resp.status_code} {foreign_resp.text[:200]}"
    )


async def test_personal_namespace_contraband_in_global_search(
    rag_app,
    crm_di,
    auth_headers_system_user2,
    system_user_id: str,
    setup_database_before_tests,
) -> None:
    """Abuse-вектор: контрабанда чужого personal namespace в bulk global search.

    user2 подмешивает personal namespace владельца в namespace_ids глобального
    поиска рядом со своим — op_search_global обязан отказать на per-namespace
    гейте до любой поисковой работы, а не silently фильтровать.
    """
    _ = setup_database_before_tests
    owner_ns = personal_namespace_name(system_user_id)
    await ensure_personal_namespace_for_user(
        crm_di.namespace_service,
        User(user_id=system_user_id, name=f"Owner {system_user_id}"),
    )

    transport = ASGITransport(app=rag_app)
    async with rag_app.router.lifespan_context(rag_app):
        async with AsyncClient(
            transport=transport,
            base_url="http://testserver",
            headers=auth_headers_system_user2,
        ) as user2_client:
            foreign_resp = await user2_client.post(
                "/rag/api/v1/search",
                json={"query": "чужие заметки", "namespace_ids": [owner_ns]},
            )
    assert foreign_resp.status_code == 403, (
        f"УТЕЧКА: global search подпустил чужой personal namespace: "
        f"{foreign_resp.status_code} {foreign_resp.text[:200]}"
    )
