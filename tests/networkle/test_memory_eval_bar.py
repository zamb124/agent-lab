# -*- coding: utf-8 -*-
"""Планка качества recall (Hindsight bar): два хопа графа, имя собственное, experience.

Вопрос про время и смена убеждения проверены в test_agent_memory_retain_recall.py:
time match в four_arms и drops_superseded. Здесь — оставшиеся три вопроса планки.
"""

import pytest
from httpx2 import AsyncClient

from tests.networkle.memory_test_helpers import (
    create_memory_entity,
    ensure_memory_namespace,
    link_memory_entities,
    memory_json_items,
)


async def _recall_ids(
    networkle_client: AsyncClient,
    headers: dict[str, str],
    *,
    namespace: str,
    query: str,
) -> dict[str, str]:
    response = await networkle_client.post(
        "/networkle/api/v1/memory/recall",
        json={"namespace": namespace, "query": query},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    items = memory_json_items(response)
    result: dict[str, str] = {}
    for item in items:
        entity_id = item.get("entity_id")
        if not isinstance(entity_id, str):
            continue
        match_types = item.get("match_types")
        if isinstance(match_types, list):
            result[entity_id] = ",".join(match_type for match_type in match_types if isinstance(match_type, str))
        else:
            result[entity_id] = ""
    return result


@pytest.mark.asyncio
async def test_eval_bar_two_hop_graph_question(
    networkle_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    """Вопрос на два хопа: сущность второго хопа всплывает через графовую руку."""
    namespace = f"mem-eval2hop-{unique_id}"
    await ensure_memory_namespace(networkle_client, auth_headers_system, namespace)

    anchor = await create_memory_entity(
        networkle_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="fact",
        name=f"anchor-{unique_id}",
        description=f"Переговоры с клиентом прошли в четверг marker-{unique_id}",
        attributes={"kind": "world"},
    )
    middle = await create_memory_entity(
        networkle_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="fact",
        name=f"middle-{unique_id}",
        description="zqk xvwg jjjj hhhf",
        attributes={"kind": "world"},
    )
    leaf = await create_memory_entity(
        networkle_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="fact",
        name=f"leaf-{unique_id}",
        description="pqrz mmmv kkkx wwzw",
        attributes={"kind": "world"},
    )
    await link_memory_entities(networkle_client, auth_headers_system, namespace=namespace, source_id=anchor, target_id=middle, relationship_type="related_to")
    await link_memory_entities(networkle_client, auth_headers_system, namespace=namespace, source_id=middle, target_id=leaf, relationship_type="related_to")

    ids = await _recall_ids(
        networkle_client,
        auth_headers_system,
        namespace=namespace,
        query=f"marker-{unique_id}",
    )
    assert anchor in ids, ids
    assert "graph" in ids.get(middle, ""), f"middle should arrive via graph arm: {ids}"
    assert "graph" in ids.get(leaf, ""), f"leaf (two hops) should arrive via graph arm: {ids}"


@pytest.mark.asyncio
async def test_eval_bar_proper_name_and_experience(
    networkle_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    """Имя собственное всплывает по тексту; вопрос «что я сам сделал» — experience-факт."""
    namespace = f"mem-evalexp-{unique_id}"
    await ensure_memory_namespace(networkle_client, auth_headers_system, namespace)

    person_fact = await create_memory_entity(
        networkle_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="fact",
        name=f"person-{unique_id}",
        description=f"Иван Тарасюкmarker{unique_id} предпочитает короткие письма",
        attributes={"kind": "world"},
    )
    experience_fact = await create_memory_entity(
        networkle_client,
        auth_headers_system,
        namespace=namespace,
        entity_type="fact",
        name=f"exp-{unique_id}",
        description=f"Агент отправил черновик контракта клиенту marker-{unique_id}",
        attributes={"kind": "experience"},
    )

    by_name = await _recall_ids(
        networkle_client,
        auth_headers_system,
        namespace=namespace,
        query=f"Иван Тарасюкmarker{unique_id}",
    )
    assert person_fact in by_name, by_name

    by_action = await _recall_ids(
        networkle_client,
        auth_headers_system,
        namespace=namespace,
        query=f"что агент сделал отправил черновик marker-{unique_id}",
    )
    assert experience_fact in by_action, by_action
