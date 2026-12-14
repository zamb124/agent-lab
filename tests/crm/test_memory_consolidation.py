# -*- coding: utf-8 -*-
"""Консолидация памяти агента в каноническом контуре разбора заметок.

In-process с реальной инфраструктурой: скриптованный A2A skill (ephemeral server),
существующая память инжектируется в known_entities, extraction строит supports/supersedes
к реальным узлам, supersedes порождает CRMSuggest, recall отдаёт только текущее наблюдение.
"""

from __future__ import annotations

import pytest

from apps.crm.di import CrmDi
from apps.crm.models.api import AIAnalyzeRequest
from apps.crm.models.crm_entity import CRMEntity
from apps.crm.models.relationship import Relationship
from core.types import JsonObject, require_json_object
from tests.fixtures.crm_a2a import crm_skill_endpoint, resume_crm_skill


@pytest.mark.asyncio
async def test_memory_consolidation_builds_supports_supersedes_and_suggest(
    crm_di: CrmDi,
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    company_id = "system"
    namespace = f"mem-bank-{unique_id}"

    _ = await crm_di.namespace_template_service.ensure_namespace_from_template(
        namespace, None, "agent_memory"
    )
    service = crm_di.entity_service

    fact_name = f"Ivan asked for a short report {unique_id}"
    superseded_obs_name = f"Ivan prefers short reports {unique_id}"
    fact = await service.create_entity(
        entity_type="fact",
        name=fact_name,
        description="Иван попросил короткий отчёт по проекту.",
        attributes={"kind": "world"},
        namespace=namespace,
    )
    superseded_obs = await service.create_entity(
        entity_type="observation",
        name=superseded_obs_name,
        description="Иван предпочитает короткие отчёты.",
        namespace=namespace,
    )
    note = await service.create_entity(
        entity_type="note",
        name=f"window {unique_id}",
        description=(
            f"Иван снова просил short report, на этот раз уместиться в одну страницу по пятницам. {unique_id}"
        ),
        namespace=namespace,
    )

    superseding_obs_name = f"Ivan wants one-page reports on Fridays {unique_id}"
    scripted: JsonObject = {
        "note": {
            "entity_type": "note",
            "name": f"window {unique_id}",
            "description": "окно диалога",
        },
        "entities": [
            {
                "entity_type": "observation",
                "name": superseding_obs_name,
                "description": "Иван хочет одностраничные отчёты по пятницам.",
                "attributes": {},
            }
        ],
        "relationships": [
            {
                "source_type": "observation",
                "source_name": superseding_obs_name,
                "target_type": "fact",
                "target_name": fact_name,
                "relationship_type": "supports",
                "weight": 1.0,
                "confidence": 0.9,
            },
            {
                "source_type": "observation",
                "source_name": superseding_obs_name,
                "target_type": "observation",
                "target_name": superseded_obs_name,
                "relationship_type": "supersedes",
                "weight": 1.0,
                "confidence": 0.9,
            },
        ],
    }

    seen: list[JsonObject] = []
    async with crm_skill_endpoint(monkeypatch, scripted, seen):
        _ = await resume_crm_skill(
            service.analyze_text_with_ai,
            AIAnalyzeRequest(
                text=note.description or "",
                namespace=namespace,
            ),
            check_duplicates=False,
            note_id=note.entity_id,
        )

    # --- Инъекция памяти дошла до входа LLM ---
    assert len(seen) == 1
    params = require_json_object(seen[0]["params"], "params")
    metadata = require_json_object(params["metadata"], "metadata")
    variables = metadata["variables"]
    assert isinstance(variables, dict)
    known = variables.get("known_entities")
    assert isinstance(known, list), f"known_entities missing in analyze variables: {variables.keys()}"
    known_ids = [item.get("entity_id") for item in known if isinstance(item, dict)]
    assert fact.entity_id in known_ids, "existing fact not injected into analyze context"
    assert superseded_obs.entity_id in known_ids, "existing observation not injected into analyze context"

    # --- Применение черновика: рёбра к реальным существующим узлам ---
    apply_result = await service.apply_analysis_draft(note.entity_id)
    created_facts = await CRMEntity.objects.filter(
        company_id=company_id, namespace=namespace, entity_type="fact"
    ).all()
    assert len(created_facts) == 1, f"fact duplicated: {[f.name for f in created_facts]}"

    superseding_obs_rows = await CRMEntity.objects.filter(
        company_id=company_id, namespace=namespace, entity_type="observation", name=superseding_obs_name
    ).all()
    assert len(superseding_obs_rows) == 1, f"new observation not created: {superseding_obs_rows}"
    superseding_obs_id = superseding_obs_rows[0].entity_id

    incident = await Relationship.incident_edges_by_entity_id(
        [superseding_obs_id], relationship_types=["supports", "supersedes"]
    )
    edges = incident.get(superseding_obs_id, [])
    supports_targets = {e.target_entity_id for e in edges if e.relationship_type == "supports"}
    supersedes_targets = {e.target_entity_id for e in edges if e.relationship_type == "supersedes"}
    assert fact.entity_id in supports_targets, f"supports edge missing: {edges}"
    assert superseded_obs.entity_id in supersedes_targets, f"supersedes edge missing: {edges}"

    # --- CRMSuggest на противоречие: скан идемпотентен ---
    created_count = await crm_di.suggest_service.create_memory_contradiction_suggests_for_note(
        note.entity_id, apply_result.created_relationship_ids
    )
    assert created_count == 1, f"expected one contradiction suggest, got {created_count}"
    again = await crm_di.suggest_service.create_memory_contradiction_suggests_for_note(
        note.entity_id, apply_result.created_relationship_ids
    )
    assert again == 0, "contradiction suggest duplicated"

    # --- Recall отдаёт только текущее наблюдение ---
    from apps.crm.models.api import MemoryRecallRequest

    recall = await service.recall_memory(
        MemoryRecallRequest(namespace=namespace, query=f"short reports {unique_id}", budget="wide")
    )
    ids = {item.entity_id for item in recall.items}
    assert superseded_obs.entity_id not in ids, "superseded observation leaked into recall"
    assert fact.entity_id in ids or superseding_obs_id in ids, f"memory missing in recall: {ids}"



@pytest.mark.asyncio
async def test_memory_exact_name_match_merges_instead_of_duplicating(
    crm_di: CrmDi,
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    """Exact-match guard: одноимённый факт банка не дублируется при разборе.

    Вероятностные слои (known_entities injection, semantic dedupe) ненадёжны для точных
    совпадений: LLM может проигнорировать known_entities, а similarity падает в серую зону
    при разном description. Детерминированный guard в apply-пути обязан слить extraction
    в существующую сущность — включая case/whitespace-вариации написания.
    """
    company_id = "system"
    namespace = f"mem-exact-{unique_id}"

    _ = await crm_di.namespace_template_service.ensure_namespace_from_template(
        namespace, None, "agent_memory"
    )
    service = crm_di.entity_service

    fact_name = f"Регламент отчётности пятницы {unique_id}"
    fact = await service.create_entity(
        entity_type="fact",
        name=fact_name,
        description="Первичное описание регламента.",
        attributes={"kind": "world"},
        namespace=namespace,
    )
    note = await service.create_entity(
        entity_type="note",
        name=f"window {unique_id}",
        description=f"Снова обсудили регламент отчётности пятницы. {unique_id}",
        namespace=namespace,
    )

    # Extraction извлекает тот же факт в другом написании: lowercase + двойной пробел.
    # Точное нормализованное совпадение обязано слить его в существующую сущность.
    variant_name = f"регламент  отчётности пятницы {unique_id}"
    scripted: JsonObject = {
        "note": {
            "entity_type": "note",
            "name": f"window {unique_id}",
            "description": "окно диалога",
        },
        "entities": [
            {
                "entity_type": "fact",
                "name": variant_name,
                "description": "Обогащённое описание регламента из новой заметки.",
                "attributes": {"kind": "world"},
            }
        ],
        "relationships": [],
    }

    async with crm_skill_endpoint(monkeypatch, scripted):
        _ = await resume_crm_skill(
            service.analyze_text_with_ai,
            AIAnalyzeRequest(
                text=note.description or "",
                namespace=namespace,
            ),
            check_duplicates=False,
            note_id=note.entity_id,
        )

    apply_result = await service.apply_analysis_draft(note.entity_id)

    # --- Ровно одна сущность fact с этим нормализованным именем: merge, не дубликат ---
    fact_rows = await CRMEntity.objects.filter(
        company_id=company_id, namespace=namespace, entity_type="fact"
    ).all()
    assert len(fact_rows) == 1, (
        f"exact-match guard не сработал, фактов в банке: {[(f.entity_id, f.name) for f in fact_rows]}"
    )
    survivor = fact_rows[0]
    assert survivor.entity_id == fact.entity_id, (
        f"выжившая сущность — не исходная: {survivor.entity_id} vs {fact.entity_id}"
    )
    assert fact.entity_id in apply_result.updated_entity_ids, (
        f"merge не отражён в updated_entity_ids: {apply_result}"
    )
    created_facts = [
        eid for eid in apply_result.created_entity_ids
        if any(row.entity_id == eid for row in fact_rows)
    ]
    assert created_facts == [], f"одноимённый факт создан заново: {created_facts}"
    assert survivor.description == "Обогащённое описание регламента из новой заметки.", (
        f"merge не обогатил description: {survivor.description!r}"
    )


@pytest.mark.asyncio
async def test_memory_consolidation_forms_mental_model_with_evidence(
    crm_di: CrmDi,
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    """Reflect-вертикаль: консолидация формирует ментальную модель из паттерна.

    Hindsight reflect формирует убеждения о клиенте; у нас ментальная модель —
    обычная сущность NetWorkle, связанная supports-рёбрами с наблюдениями-
    свидетельствами. Черновик с mental_model применяется конвейером наравне с
    остальными типами, а recall ставит модель первой в контекст агента.
    """
    company_id = "system"
    namespace = f"mem-reflect-{unique_id}"

    _ = await crm_di.namespace_template_service.ensure_namespace_from_template(
        namespace, None, "agent_memory"
    )
    service = crm_di.entity_service

    evidence_obs_names: list[str] = []
    evidence_obs_ids: list[str] = []
    for marker in ("risks first", "risks before speed"):
        obs_name = f"Ivan weighs {marker} {unique_id}"
        obs = await service.create_entity(
            entity_type="observation",
            name=obs_name,
            description=f"В переговорах Иван снова начал с рисков: {marker}.",
            namespace=namespace,
        )
        evidence_obs_names.append(obs_name)
        evidence_obs_ids.append(obs.entity_id)

    note = await service.create_entity(
        entity_type="note",
        name=f"window {unique_id}",
        description=f"Иван третий раз подряд сначала спросил про риски и только потом про сроки. {unique_id}",
        namespace=namespace,
    )

    mm_name = f"Ivan evaluates risks before speed {unique_id}"
    scripted: JsonObject = {
        "note": {
            "entity_type": "note",
            "name": f"window {unique_id}",
            "description": "окно диалога",
        },
        "entities": [
            {
                "entity_type": "mental_model",
                "name": mm_name,
                "description": "Иван принимает решения, сначала оценивая риски и лишь затем скорость.",
                "attributes": {
                    "question": "Как Иван принимает решения по поставщикам?",
                    "answer": "Сначала оцениваю риски, потом скорость.",
                },
            }
        ],
        "relationships": [
            {
                "source_type": "observation",
                "source_name": evidence_obs_names[0],
                "target_type": "mental_model",
                "target_name": mm_name,
                "relationship_type": "supports",
                "weight": 1.0,
                "confidence": 0.85,
            },
            {
                "source_type": "observation",
                "source_name": evidence_obs_names[1],
                "target_type": "mental_model",
                "target_name": mm_name,
                "relationship_type": "supports",
                "weight": 1.0,
                "confidence": 0.85,
            },
        ],
    }

    async with crm_skill_endpoint(monkeypatch, scripted):
        _ = await resume_crm_skill(
            service.analyze_text_with_ai,
            AIAnalyzeRequest(
                text=note.description or "",
                namespace=namespace,
            ),
            check_duplicates=False,
            note_id=note.entity_id,
        )

    _ = await service.apply_analysis_draft(note.entity_id)

    # --- Ментальная модель создана конвейером как обычная сущность графа ---
    mm_rows = await CRMEntity.objects.filter(
        company_id=company_id, namespace=namespace, entity_type="mental_model", name=mm_name
    ).all()
    assert len(mm_rows) == 1, f"mental model not created: {mm_rows}"
    mm_id = mm_rows[0].entity_id

    # --- Evidence-рёбра связали наблюдения с моделью ---
    incident = await Relationship.incident_edges_by_entity_id([mm_id], relationship_types=["supports"])
    edges = incident.get(mm_id, [])
    evidence_sources = {
        e.source_entity_id if e.target_entity_id == mm_id else e.target_entity_id for e in edges
    }
    for obs_id in evidence_obs_ids:
        assert obs_id in evidence_sources, f"evidence edge missing for {obs_id}: {edges}"

    # --- Recall: ментальная модель первой попадает в контекст агента ---
    from apps.crm.models.api import MemoryRecallRequest

    recall = await service.recall_memory(
        MemoryRecallRequest(namespace=namespace, query=f"risks {unique_id}", budget="wide")
    )
    assert recall.items, f"recall empty: {recall}"
    assert recall.items[0].entity_type == "mental_model", (
        f"mental model must lead recall context, got {[i.entity_type for i in recall.items]}"
    )
    assert recall.items[0].entity_id == mm_id
