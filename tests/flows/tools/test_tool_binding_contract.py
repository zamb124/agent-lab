"""Контрактный тест binding'а builtin tools — класс бага «validated kwargs не влезают в сигнатуру».

Инвариант decorator._run_impl: validated = parameters_model.model_validate(args),
затем func(**validated.model_dump()) — значит КАЖДОЕ поле parameters_model обязано
быть параметром функции (или функция принимает **kwargs). Иначе любой вызов tool
в runtime падает TypeError — именно так memory-tools потеряли работоспособность
когда wire-измерения (subject_user_id/session_id) попали в модель, которую LLM
не контролирует и функция не принимает. Тест чистой интроспекции, без инфры —
ловит весь класс бага на всех builtin tools сразу.
"""

from __future__ import annotations

import importlib
import inspect

from apps.flows.tools.builtin_specs import BUILTIN_TOOL_SPECS
from core.imports import imported_attr


def _iter_tools():
    seen: set[str] = set()
    for module_name, attr_name in BUILTIN_TOOL_SPECS:
        module = importlib.import_module(module_name)
        tool_obj = imported_attr(module, attr_name, object)
        assert tool_obj is not None, f"{module_name}.{attr_name} missing"
        key = f"{module_name}.{attr_name}"
        if key in seen:
            continue
        seen.add(key)
        yield key, tool_obj


def test_every_builtin_tool_model_fields_fit_function_signature() -> None:
    violations: list[str] = []
    checked = 0
    for key, tool_obj in _iter_tools():
        model = getattr(tool_obj, "parameters_model", None)
        func = getattr(tool_obj, "_func", None) or getattr(tool_obj, "source_function", None)
        if model is None or func is None:
            continue
        checked += 1
        sig = inspect.signature(func)
        accepts_var_kw = any(
            p.kind is inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )
        if accepts_var_kw:
            continue
        accepted = set(sig.parameters.keys())
        extra = sorted(set(model.model_fields.keys()) - accepted)
        if extra:
            violations.append(
                f"{key}: поля {extra} parameters_model не принимаются функцией "
                f"— каждый вызов упадёт TypeError; server-side измерения не принадлежат "
                f"LLM-схеме (scoped slim-модель, прецедент crm_memory_tools)"
            )
    assert checked > 50, f"проверено подозрительно мало tools: {checked} — спеки не резолвятся?"
    # Ratchet (канон гейтов): pre-existing нарушения зафиксированы точно и только убывают.
    # Каждое — подтверждённый runtime-crash tool'а при любом вызове; чинятся slim-моделями
    # по прецеденту crm_memory_tools в отдельной волне. НОВОЕ нарушение роняет тест немедленно.
    known: dict[str, list[str]] = {
        "apps.flows.tools.knowledge.rag.rag_add_text": ["provider"],
        "apps.flows.tools.knowledge.rag.rag_create_namespace": ["provider"],
        "apps.flows.tools.knowledge.rag.rag_search": ["provider"],
        "apps.flows.tools.stock.stock_tools.stock_products_create": [
            "is_storable", "removal_strategy", "volume", "weight",
        ],
    }
    new_violations: list[str] = []
    stale_known: list[str] = []
    current: dict[str, list[str]] = {}
    for line in violations:
        tool_key = line.split(":", 1)[0]
        fields_part = line.split("поля [", 1)[1].split("]", 1)[0]
        current[tool_key] = sorted(f.strip().strip("'") for f in fields_part.split(","))
    for tool_key, fields in current.items():
        if tool_key not in known:
            new_violations.append(f"НОВОЕ нарушение binding-контракта: {tool_key} поля {fields}")
        elif sorted(known[tool_key]) != fields:
            new_violations.append(
                f"Изменился состав нарушения {tool_key}: было {sorted(known[tool_key])}, стало {fields}"
            )
    for tool_key in known:
        if tool_key not in current:
            stale_known.append(f"ratchet убывает: {tool_key} починен — убрать из known")
    assert not stale_known, "\n".join(stale_known)
    assert not new_violations, "\n".join(new_violations)


def test_memory_tools_server_dimensions_absent_from_llm_schema() -> None:
    """Точечный гард регрессии: LLM не видит subject/session в схемах memory-tools.

    Серверные измерения исполнения берутся из ExecutionState (scopes.mdc): их присутствие
    в parameters_model одновременно крашит binding и врёт LLM о контролируемости.
    """
    from apps.flows.tools.crm.crm_memory_tools import (
        CrmMemoryRecallToolArgs,
        CrmMemoryReflectToolArgs,
    )

    for model in (CrmMemoryRecallToolArgs, CrmMemoryReflectToolArgs):
        assert "subject_user_id" not in model.model_fields
        assert "session_id" not in model.model_fields
