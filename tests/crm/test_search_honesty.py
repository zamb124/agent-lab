# -*- coding: utf-8 -*-
"""Честность поиска: несвязный запрос обязан возвращать пусто, а не векторный шум.

RRF-фьюжн rank-based: без отсечки по абсолютному скору semantic-канала мусор
на rank 1 получает 50% как релевантный хит. Память, которая фантазирует, —
хуже памяти, которая честно молчит.
"""

import pytest
from httpx2 import AsyncClient

from tests.crm.test_agent_memory_retain_recall import (
    _create_entity,
    _ensure_memory_namespace,
    _json,
)


async def _query(
    crm_client: AsyncClient,
    headers: dict[str, str],
    *,
    namespace: str,
    query: str,
    mode: str,
) -> list[dict]:
    response = await crm_client.post(
        "/crm/api/v1/entities/query",
        json={
            "query": query,
            "entity_type": "note",
            "search_mode": mode,
            "limit": 10,
            "namespace": namespace,
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    items = _json(response).get("items")
    assert isinstance(items, list)
    return [item for item in items if isinstance(item, dict)]


@pytest.mark.asyncio
async def test_hybrid_search_drops_unrelated_noise(
    crm_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    """Мусорный запрос в hybrid-режиме — пусто; связный по смыслу — находит."""
    namespace = f"honest-{unique_id}"
    await _ensure_memory_namespace(crm_client, auth_headers_system, namespace)
    await _create_entity(
        crm_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="note",
        name="Иван: стиль отчётов",
        description=f"Иван предпочитает короткие отчёты без воды marker-{unique_id}",
    )

    relevant = await _query(
        crm_client, auth_headers_system,
        namespace=namespace, query="короткие отчёты", mode="hybrid",
    )
    assert len(relevant) == 1, f"связный запрос обязан находить заметку: {relevant}"

    noise = await _query(
        crm_client, auth_headers_system,
        namespace=namespace, query="марсианские переговоры зелёные человечки", mode="hybrid",
    )
    assert noise == [], f"несвязный запрос обязан быть пустым, получено: {[(i.get('name'), i.get('score')) for i in noise]}"


@pytest.mark.asyncio
async def test_text_mode_is_honest_baseline(
    crm_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    """Текстовый режим — эталон честности: нет слов — нет ответа."""
    namespace = f"honest-txt-{unique_id}"
    await _ensure_memory_namespace(crm_client, auth_headers_system, namespace)
    await _create_entity(
        crm_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="note",
        name="Заметка про поставщика",
        description=f"Договорились о скидке marker-{unique_id}",
    )
    noise = await _query(
        crm_client, auth_headers_system,
        namespace=namespace, query="марсианские переговоры зелёные человечки", mode="text",
    )
    assert noise == []
