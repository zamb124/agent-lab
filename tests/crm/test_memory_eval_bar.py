# -*- coding: utf-8 -*-
"""Планка качества recall (Hindsight bar): два хопа графа, имя собственное, experience.

Вопрос про время и смена убеждения проверены в test_agent_memory_retain_recall.py:
time match в four_arms и drops_superseded. Здесь — оставшиеся три вопроса планки.
"""

import pytest
from httpx2 import AsyncClient

from tests.crm.test_agent_memory_retain_recall import (
    _create_entity,
    _ensure_memory_namespace,
    _json,
)


async def _link(
    crm_client: AsyncClient,
    headers: dict[str, str],
    *,
    source: str,
    target: str,
    rel_type: str,
    namespace: str,
) -> None:
    response = await crm_client.post(
        "/crm/api/v1/relationships",
        json={
            "source_entity_id": source,
            "target_entity_id": target,
            "relationship_type": rel_type,
            "namespace": namespace,
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text


async def _recall_ids(
    crm_client: AsyncClient,
    headers: dict[str, str],
    *,
    namespace: str,
    query: str,
) -> dict[str, str]:
    response = await crm_client.post(
        "/crm/api/v1/memory/recall",
        json={"namespace": namespace, "query": query},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    payload = _json(response)
    items = payload.get("items")
    assert isinstance(items, list)
    result: dict[str, str] = {}
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("entity_id"), str):
            match_types = item.get("match_types")
            result[item["entity_id"]] = ",".join(match_types) if isinstance(match_types, list) else ""
    return result


@pytest.mark.asyncio
async def test_eval_bar_two_hop_graph_question(
    crm_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    """Вопрос на два хопа: сущность второго хопа всплывает через графовую руку."""
    namespace = f"mem-eval2hop-{unique_id}"
    await _ensure_memory_namespace(crm_client, auth_headers_system, namespace)

    anchor = await _create_entity(
        crm_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="fact",
        name=f"anchor-{unique_id}",
        description=f"Переговоры с клиентом прошли в четверг marker-{unique_id}",
        attributes={"kind": "world"},
    )
    middle = await _create_entity(
        crm_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="fact",
        name=f"middle-{unique_id}",
        description="zqk xvwg jjjj hhhf",
        attributes={"kind": "world"},
    )
    leaf = await _create_entity(
        crm_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="fact",
        name=f"leaf-{unique_id}",
        description="pqrz mmmv kkkx wwzw",
        attributes={"kind": "world"},
    )
    await _link(crm_client, auth_headers_system, source=anchor, target=middle, rel_type="related_to", namespace=namespace)
    await _link(crm_client, auth_headers_system, source=middle, target=leaf, rel_type="related_to", namespace=namespace)

    ids = await _recall_ids(
        crm_client,
        auth_headers_system,
        namespace=namespace,
        query=f"marker-{unique_id}",
    )
    assert anchor in ids, ids
    assert "graph" in ids.get(middle, ""), f"middle should arrive via graph arm: {ids}"
    assert "graph" in ids.get(leaf, ""), f"leaf (two hops) should arrive via graph arm: {ids}"


@pytest.mark.asyncio
async def test_eval_bar_proper_name_and_experience(
    crm_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    """Имя собственное всплывает по тексту; вопрос «что я сам сделал» — experience-факт."""
    namespace = f"mem-evalexp-{unique_id}"
    await _ensure_memory_namespace(crm_client, auth_headers_system, namespace)

    person_fact = await _create_entity(
        crm_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="fact",
        name=f"person-{unique_id}",
        description=f"Иван Тарасюкmarker{unique_id} предпочитает короткие письма",
        attributes={"kind": "world"},
    )
    experience_fact = await _create_entity(
        crm_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="fact",
        name=f"exp-{unique_id}",
        description=f"Агент отправил черновик контракта клиенту marker-{unique_id}",
        attributes={"kind": "experience"},
    )

    by_name = await _recall_ids(
        crm_client,
        auth_headers_system,
        namespace=namespace,
        query=f"Иван Тарасюкmarker{unique_id}",
    )
    assert person_fact in by_name, by_name

    by_action = await _recall_ids(
        crm_client,
        auth_headers_system,
        namespace=namespace,
        query=f"что агент сделал отправил черновик marker-{unique_id}",
    )
    assert experience_fact in by_action, by_action
