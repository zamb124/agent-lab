"""Калибровочный датчик: абсолютные скоры hybrid-поиска для связных и несвязных запросов."""

from __future__ import annotations

import httpx2
import pytest

from tests.ui.e2e.crm_activity_tasks_helpers import CRM_API_PREFIX, crm_api_origin
from tests.ui.e2e.test_crm_doc_memory_capture import _ensure_memory_namespace
from tests.ui.e2e.test_crm_doc_memory_recall import _create_memory_note
from tests.ui.e2e_worker import ui_e2e_scope_headers
from tests.ui.harness import AppUI


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120, func_only=True)
async def test_probe_search_scores(crm_ui: AppUI, auth_token_system: str, unique_id: str) -> None:
    namespace = f"probe_{unique_id}"
    await _ensure_memory_namespace(crm_ui.origin, auth_token_system, namespace=namespace)
    await _create_memory_note(
        crm_ui.origin,
        auth_token_system,
        namespace=namespace,
        name="Иван: стиль отчётов",
        description="Иван предпочитает короткие отчёты: без воды, только цифры",
    )
    async with httpx2.AsyncClient(
        base_url=crm_api_origin(crm_ui.origin),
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
                    f"{CRM_API_PREFIX}/entities/query",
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
