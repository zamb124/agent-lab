# -*- coding: utf-8 -*-
"""Reflect над графом пространства: blocking A2A, слои evidence, валидация цитат.

In-process с реальной инфраструктурой: скриптованный A2A skill (ephemeral server)
отвечает completed Task синхронно — нативный режим blocking SendMessage.
Strict-проверки: citations ⊆ реально retrieved (галлюцинации отброшены), слои
в приоритете mental_models → observations → facts, mission/disposition в variables,
generic namespace без fan-out — инвариант синергии NetWorkle.
"""

from __future__ import annotations

import json

import pytest

from apps.crm.models.api import NamespacesReflectRequest
from apps.crm.models.crm_entity import CRMEntity
from apps.crm.services.entity_service import EntityService
from core.clients.a2a_client import A2AClient
from core.config import get_settings
from core.models.identity_models.contracts import (
    AgentMemoryDisposition,
    NamespaceCRMSettings,
)
from core.models.identity_models.namespace import Namespace
from core.types import JsonObject
from tests.crm.test_memory_consolidation import (
    _completed_skill_body,
    _crm_graph,
    _memory_service,
    _skill_rpc_app,
)
from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server


def _reflect_scripted(
    answer: str,
    citations: list[JsonObject],
    *,
    confidence: float = 0.8,
    insufficient: bool = False,
) -> JsonObject:
    return {
        "answer": answer,
        "citations": citations,
        "confidence": confidence,
        "insufficient_evidence": insufficient,
    }


def _seen_variables(seen: list[JsonObject]) -> JsonObject:
    assert seen, "A2A reflect was not called"
    variables = seen[0].get("params", {}).get("metadata", {}).get("variables", {})
    assert isinstance(variables, dict)
    return variables


@pytest.mark.asyncio
async def test_memory_reflect_validates_citations_and_layers(
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    namespace = f"reflect-bank-{unique_id}"

    async with _crm_graph() as di:
        _ = await di.namespace_template_service.ensure_namespace_from_template(
            namespace, None, "agent_memory"
        )
        service = di.entity_service

        # disposition на банке — в variables скилла
        ns_row = await Namespace.by_name(namespace)
        assert ns_row is not None and ns_row.crm_settings is not None
        ns_row.crm_settings = ns_row.crm_settings.model_copy(
            update={"agent_memory_disposition": AgentMemoryDisposition(skepticism="high")}
        )
        _ = await di.namespace_service.save(ns_row)

        token = unique_id.replace("-", " ")
        fact = await service.create_entity(
            entity_type="fact",
            name=f"Reglament report fact {token}",
            description=f"Иван попросил короткий регламент отчётности {token}.",
            attributes={"kind": "world"},
            namespace=namespace,
        )
        observation = await service.create_entity(
            entity_type="observation",
            name=f"Ivan prefers short reglament {token}",
            description=f"Иван предпочитает короткие регламенты отчётности {token}.",
            namespace=namespace,
        )
        mental = await service.create_entity(
            entity_type="mental_model",
            name=f"Ivan values brevity everywhere {token}",
            description=f"Иван системно ценит краткость во всех артефактах {token}.",
            attributes={"question": "Как оформлять рабочие артефакты?", "answer": "Максимально кратко"},
            namespace=namespace,
        )

        scripted = _reflect_scripted(
            answer=f"Иван ценит краткость: регламент отчётности должен быть коротким ({token}).",
            citations=[
                {"entity_id": mental.entity_id, "quote": "ценит краткость во всех артефактах"},
                {"entity_id": observation.entity_id, "quote": "предпочитает короткие регламенты"},
                {"entity_id": fact.entity_id, "quote": "попросил короткий регламент"},
                {"entity_id": f"hallucinated-{unique_id}", "quote": "выдуманная сущность"},
            ],
        )

        seen: list[JsonObject] = []
        async with ephemeral_web_server(_skill_rpc_app(_completed_skill_body(scripted), seen)) as base_url:
            monkeypatch.setattr(
                type(get_settings().server),
                "get_flows_service_url",
                lambda _server: base_url,
            )
            test_service = _memory_service(di, A2AClient(timeout=3.0))
            response = await test_service.reflect_namespace(
                NamespacesReflectRequest(
                    namespace=namespace,
                    query=f"что мы знаем о регламенте отчётности {token}?",
                    budget="wide",
                )
            )

        # --- Blocking SendMessage дошёл до скилла с правильными variables ---
        variables = _seen_variables(seen)
        metadata = seen[0].get("params", {}).get("metadata", {})
        assert metadata.get("branch") == "reflect", f"branch missing: {metadata.keys()}"

        evidence = json.loads(str(variables.get("evidence_json", "{}")))
        mm_ids = {row["entity_id"] for row in evidence.get("mental_models", [])}
        obs_ids = {row["entity_id"] for row in evidence.get("observations", [])}
        fact_ids = {row["entity_id"] for row in evidence.get("facts", [])}
        assert mental.entity_id in mm_ids, f"mental model not in evidence layer: {evidence.keys()}"
        assert observation.entity_id in obs_ids, "observation not in evidence layer"
        assert fact.entity_id in fact_ids, "fact not in evidence layer"

        mission = variables.get("mission")
        assert isinstance(mission, str) and mission.strip() != "", "recall mission not passed"
        disposition = json.loads(str(variables.get("disposition_json", "{}")))
        assert disposition.get("skepticism") == "high", f"disposition not passed: {disposition}"

        # --- Слои в порядке приоритета ---
        assert response.layers_used[:3] == ["mental_models", "observations", "facts"], (
            f"layer priority broken: {response.layers_used}"
        )

        # --- Цитаты: реальные обогащены, галлюцинированная отброшена ---
        citation_ids = {c.entity_id for c in response.citations}
        assert mental.entity_id in citation_ids
        assert observation.entity_id in citation_ids
        assert fact.entity_id in citation_ids
        assert f"hallucinated-{unique_id}" not in citation_ids, "hallucinated citation leaked"
        assert len(response.citations) == 3, f"expected 3 valid citations: {response.citations}"
        by_id = {c.entity_id: c for c in response.citations}
        assert by_id[mental.entity_id].entity_type == "mental_model"
        assert by_id[mental.entity_id].entity_name == mental.name

        assert response.answer != ""
        assert response.confidence == pytest.approx(0.8)
        assert response.insufficient_evidence is False
        assert response.retrieved_count >= 3
        assert response.evidence_token_budget_spent > 0


@pytest.mark.asyncio
async def test_reflect_generic_namespace_no_memory_fanout(
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    """Обычное пространство продаж: reflect работает, scoped к этому namespace.

    Инвариант синергии: reflect — не памятная фича, а операция любого графа.
    """
    namespace = f"reflect-sales-{unique_id}"
    other_namespace = f"reflect-other-{unique_id}"

    async with _crm_graph() as di:
        service = di.entity_service
        token = unique_id.replace("-", " ")

        _ = await di.namespace_template_service.ensure_namespace_from_template(
            namespace, None, "sales"
        )
        _ = await di.namespace_template_service.ensure_namespace_from_template(
            other_namespace, None, "sales"
        )

        client_entity = await service.create_entity(
            entity_type="lead",
            name=f"Client Ivan Petrov {token}",
            description=f"Ключевой клиент компании, интересуется оптовыми поставками {token}.",
            attributes={"stage": "working", "source": "inbound"},
            namespace=namespace,
        )
        deal_note = await service.create_entity(
            entity_type="note",
            name=f"meeting notes {token}",
            description=f"Встреча с Иваном: обсудили контракт на поставку зелени {token}.",
            namespace=namespace,
        )
        # Шум в соседнем пространстве — не должен попасть в reflect этого namespace
        alien = await service.create_entity(
            entity_type="lead",
            name=f"Client Ivan Petrov {token}",
            description=f"Двойник в чужом пространстве {token}.",
            attributes={"stage": "new", "source": "other"},
            namespace=other_namespace,
        )

        scripted = _reflect_scripted(
            answer=f"Иван Петров — ключевой клиент, обсуждён контракт на поставку ({token}).",
            citations=[
                {"entity_id": client_entity.entity_id, "quote": "ключевой клиент"},
                {"entity_id": deal_note.entity_id, "quote": "контракт на поставку зелени"},
                {"entity_id": alien.entity_id, "quote": "двойник из чужого пространства"},
            ],
        )

        seen: list[JsonObject] = []
        async with ephemeral_web_server(_skill_rpc_app(_completed_skill_body(scripted), seen)) as base_url:
            monkeypatch.setattr(
                type(get_settings().server),
                "get_flows_service_url",
                lambda _server: base_url,
            )
            test_service = _memory_service(di, A2AClient(timeout=3.0))
            response = await test_service.reflect_namespace(
                NamespacesReflectRequest(
                    namespace=namespace,
                    query=f"что мы знаем о клиенте Иване Петрове {token}?",
                )
            )

        # --- Generic: нет миссии/disposition, слой other для всех типов ---
        variables = _seen_variables(seen)
        assert variables.get("mission") == "", f"generic namespace must have empty mission: {variables}"
        assert variables.get("disposition_json") == "{}", "generic namespace must have empty disposition"

        evidence = json.loads(str(variables.get("evidence_json", "{}")))
        assert evidence.get("mental_models", []) == []
        other_ids = {row["entity_id"] for row in evidence.get("other", [])}
        assert client_entity.entity_id in other_ids, f"client entity not in other layer: {evidence}"
        # Чужое пространство не в fan-out: скилл не увидел alien вообще
        assert alien.entity_id not in other_ids, "alien namespace leaked into retrieval"
        all_evidence_ids = {
            row["entity_id"]
            for layer in evidence.values()
            for row in layer
        }
        assert alien.entity_id not in all_evidence_ids, "alien leaked into any evidence layer"

        # --- Цитата на alien отброшена валидатором, даже если скилл её выдумал ---
        citation_ids = {c.entity_id for c in response.citations}
        assert alien.entity_id not in citation_ids, "alien citation must be dropped"
        assert client_entity.entity_id in citation_ids
        assert "other" in response.layers_used


@pytest.mark.asyncio
async def test_reflect_insufficient_evidence_honest_empty(
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    """Пустой retrieval → скилл честно отвечает insufficient_evidence, цитат нет."""
    namespace = f"reflect-empty-{unique_id}"

    async with _crm_graph() as di:
        _ = await di.namespace_template_service.ensure_namespace_from_template(
            namespace, None, "agent_memory"
        )

        scripted = _reflect_scripted(
            answer="Недостаточно данных: в памяти нет сведений по этому вопросу.",
            citations=[],
            confidence=0.0,
            insufficient=True,
        )

        seen: list[JsonObject] = []
        async with ephemeral_web_server(_skill_rpc_app(_completed_skill_body(scripted), seen)) as base_url:
            monkeypatch.setattr(
                type(get_settings().server),
                "get_flows_service_url",
                lambda _server: base_url,
            )
            test_service = _memory_service(di, A2AClient(timeout=3.0))
            response = await test_service.reflect_namespace(
                NamespacesReflectRequest(
                    namespace=namespace,
                    query=f"абсолютно непокрытая тема {unique_id} zzqq",
                )
            )

        assert response.insufficient_evidence is True
        assert response.citations == []
        assert response.retrieved_count == 0
        variables = _seen_variables(seen)
        evidence = json.loads(str(variables.get("evidence_json", "{}")))
        total = sum(len(layer) for layer in evidence.values())
        assert total == 0, f"empty bank must produce empty evidence: {evidence}"


@pytest.mark.asyncio
async def test_reflect_requires_existing_namespace(
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    """Несуществующее пространство — boundary not_found, а не молчаливый пустой ответ."""
    async with _crm_graph() as di:
        test_service = _memory_service(di, A2AClient(timeout=3.0))
        _ = monkeypatch
        with pytest.raises(Exception) as excinfo:
            await test_service.reflect_namespace(
                NamespacesReflectRequest(
                    namespace=f"no-such-ns-{unique_id}",
                    query="любой вопрос",
                )
            )
        assert getattr(excinfo.value, "error_code", None) == "namespaces_reflect_namespace_not_found"
