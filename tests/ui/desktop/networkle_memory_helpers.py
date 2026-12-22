"""NETWORKLE-seeding для desktop E2E памяти Lara через реальный NetWorkle REST API."""

from __future__ import annotations

import httpx2

from tests.ui.e2e.networkle_activity_tasks_helpers import NETWORKLE_API_PREFIX, networkle_api_origin
from tests.ui.e2e_worker import ui_e2e_scope_headers

_TIMEOUT_SECONDS = 60.0


async def ensure_agent_memory_namespace(origin: str, auth_token: str, *, namespace: str) -> None:
    """Создаёт банк памяти по каноническому шаблону; существующий банк — норма для Lara."""
    async with httpx2.AsyncClient(
        base_url=networkle_api_origin(origin),
        cookies={"auth_token": auth_token},
        headers=ui_e2e_scope_headers(),
        timeout=_TIMEOUT_SECONDS,
    ) as client:
        response = await client.post(
            f"{NETWORKLE_API_PREFIX}/namespaces",
            json={
                "name": namespace,
                "description": "Память Lara для desktop E2E",
                "template_id": "agent_memory",
            },
        )
    if response.status_code not in (200, 201, 409):
        raise AssertionError(f"POST namespaces failed: {response.status_code} {response.text}")


async def seed_agent_memory_fact(
    origin: str,
    auth_token: str,
    *,
    namespace: str,
    name: str,
    description: str,
) -> None:
    """Пишет уникальный факт, который recall находит по точному ключевому слову."""
    async with httpx2.AsyncClient(
        base_url=networkle_api_origin(origin),
        cookies={"auth_token": auth_token},
        headers=ui_e2e_scope_headers(),
        timeout=_TIMEOUT_SECONDS,
    ) as client:
        response = await client.post(
            f"{NETWORKLE_API_PREFIX}/entities",
            json={
                "entity_type": "fact",
                "namespace": namespace,
                "name": name,
                "description": description,
                "attributes": {"kind": "world"},
            },
        )
    if response.status_code != 200:
        raise AssertionError(f"POST entities failed: {response.status_code} {response.text}")
