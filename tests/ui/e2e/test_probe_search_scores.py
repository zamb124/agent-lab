"""Калибровочный датчик: абсолютные скоры hybrid-поиска для связных и несвязных запросов."""

from __future__ import annotations

import httpx2
import pytest

from tests.ui.e2e.networkle_activity_tasks_helpers import (
    NETWORKLE_API_PREFIX,
    networkle_api_create_entity,
    networkle_api_ensure_namespace,
    networkle_api_origin,
)
from tests.ui.e2e_worker import ui_e2e_scope_headers
from tests.ui.harness import AppUI


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120, func_only=True)
async def test_probe_search_scores(networkle_ui: AppUI, auth_token_system: str, unique_id: str) -> None:
    namespace = f"probe_{unique_id}"
    await networkle_api_ensure_namespace(networkle_ui.origin, auth_token_system, namespace=namespace, template_id="agent_memory")
    await networkle_api_create_entity(
        networkle_ui.origin,
        auth_token_system,
        entity_type="note",
        namespace=namespace,
        name="Иван: стиль отчётов",
        description="Иван предпочитает короткие отчёты: без воды, только цифры",
    )
    async with httpx2.AsyncClient(
        base_url=networkle_api_origin(networkle_ui.origin),
        cookies={"auth_token": auth_token_system},
        headers=ui_e2e_scope_headers(),
        timeout=60.0,
    ) as client:
        for mode in ("text", "semantic", "hybrid"):
            for query in (
                "короткие отчёты",
                "как Иван любит отчёты",
                "марсианские переговоры",
            ):
                response = await client.post(
                    f"{NETWORKLE_API_PREFIX}/entities/query",
                    json={
                        "query": query,
                        "entity_type": "note",
                        "search_mode": mode,
                        "limit": 10,
                        "namespace": namespace,
                    },
                )
                if response.status_code != 200:
                    print(f"PROBE {mode} {query!r}: HTTP {response.status_code} {response.text[:200]}")
                    continue
                data = response.json()
                items = data.get("items") or data.get("results") or []
                scores = [
                    (item.get("name"), item.get("score"), item.get("match_type"))
                    for item in items
                    if isinstance(item, dict)
                ]
                print(f"PROBE {mode} {query!r}: {scores}")
