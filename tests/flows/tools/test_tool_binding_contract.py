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

import inspect

from apps.flows.tools.builtin_catalog import builtin_tools


def test_every_builtin_tool_model_fields_fit_function_signature() -> None:
    violations: list[str] = []
    checked = 0
    for key, tool_obj in builtin_tools().items():
        model = getattr(tool_obj, "parameters_model", None)
        func = getattr(tool_obj, "_func", None)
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
                f"LLM-схеме (scoped slim-модель, прецедент networkle_memory_tools)"
            )
    assert checked > 50, f"проверено подозрительно мало tools: {checked} — спеки не резолвятся?"
    assert not violations, "\n".join(violations)


def test_memory_tools_server_dimensions_absent_from_llm_schema() -> None:
    """Точечный гард регрессии: LLM не видит subject/session в схемах memory-tools.

    Серверные измерения исполнения берутся из ExecutionState (scopes.mdc): их присутствие
    в parameters_model одновременно крашит binding и врёт LLM о контролируемости.
    """
    from apps.flows.tools.networkle.networkle_memory_tools import networkle_memory_reflect
    from core.clients.networkle_models import NetworkleMemoryRecallArgs, NetworkleMemoryReflectArgs

    for tool, model in ((builtin_tools()["networkle_memory_recall"], NetworkleMemoryRecallArgs), (networkle_memory_reflect, NetworkleMemoryReflectArgs)):
        assert tool.parameters_model is model
        assert "subject_user_id" not in model.model_fields
        assert "session_id" not in model.model_fields
