"""Последовательные code-ноды с проверкой состояния каждого шага и финальной записи."""

from __future__ import annotations

import time

import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.flow_ui.templates import default_chat_document
from apps.flows.src.runtime.flow import Flow
from tests.flows.durable_runtime_harness import run_flow
from tests.flows.fixtures.state import workflow_state


@pytest.mark.parametrize("length", [
    1, 10,
    # 100 разных программ требуют 100 последовательных загрузок VM на однослотовом KVM.
    pytest.param(100, marks=pytest.mark.timeout(900, func_only=True)),
])
async def test_code_sequence_persists_every_step_in_order(
    di: FlowsDi, unique_id: str, sandbox_services: dict[str, str], length: int,
) -> None:
    """Каждая нода получает результат предшественника, все шаги сохраняются ровно один раз."""
    _ = sandbox_services
    flow_id = f"sequence_{unique_id}"
    names = [f"step_{i}" for i in range(length)]
    nodes = {
        name: {
            "node_type": "code", "language": "python",
            "code": (
                "async def run(args, state):\n"
                f"    return {{'sequence': [*state['sequence'], {i}]}}\n"
            ),
        }
        for i, name in enumerate(names)
    }
    flow = await Flow.from_config(
        {
            "flow_id": flow_id,
            "name": "Ordered sequence",
            "entry": names[0],
            "nodes": nodes,
            "edges": [
                {"from_node": name, "to_node": names[i+1] if i+1 < length else None}
                for i, name in enumerate(names)
            ],
            "interface": default_chat_document().model_dump(mode="json"),
        },
        node_constructor=di.node_constructor, tool_registry=di.tool_registry, flow_factory=di.flow_factory,
    )
    state = workflow_state(flow_id=flow_id, unique_id=unique_id, content="start", sequence=[])
    started = time.monotonic()
    result = await run_flow(di=di, flow=flow, state=state)
    print(f"code_sequence steps={length} duration_ms={(time.monotonic() - started) * 1000:.3f}")
    expected = list(range(length))
    assert result["sequence"] == expected
    saved = await di.workflow_runtime.get_state(result.session_id)
    assert saved is not None
    assert saved["sequence"] == expected


async def test_polyglot_flow_preserves_state_between_languages(
    di: FlowsDi, unique_id: str, sandbox_services: dict[str, str],
) -> None:
    """Одна сессия передаёт результат следующей ноде на другом языке."""
    _ = sandbox_services
    steps = [
        ("python", """async def run(args, state):
    return {'sequence': state['sequence'] + 'python/'}
"""),
        ("go", """package main

func Run(args map[string]any, state map[string]any) (any, error) {
    return map[string]any{"sequence": state["sequence"].(string) + "go/"}, nil
}
"""),
        ("javascript", """async function run(args, state) {
    return {sequence: state.sequence + "javascript/"};
}
"""),
        ("typescript", """async function run(args: Record<string, unknown>, state: {sequence: string}) {
    return {sequence: state.sequence + "typescript/"};
}
"""),
        ("csharp", """using System.Collections.Generic;
using System.Threading.Tasks;

Task<object?> Run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    return Task.FromResult<object?>(new Dictionary<string, object?> {
        ["sequence"] = System.Convert.ToString(state["sequence"]) + "csharp/"
    });
}
"""),
    ]
    flow_id = f"polyglot_{unique_id}"
    languages = [language for language, _ in steps]
    flow = await Flow.from_config(
        {
            "flow_id": flow_id,
            "name": "Polyglot sequence",
            "entry": languages[0],
            "nodes": {
                language: {"node_type": "code", "language": language, "code": source}
                for language, source in steps
            },
            "edges": [
                {"from_node": name, "to_node": languages[i + 1] if i + 1 < len(steps) else None}
                for i, name in enumerate(languages)
            ],
            "interface": default_chat_document().model_dump(mode="json"),
        },
        node_constructor=di.node_constructor, tool_registry=di.tool_registry, flow_factory=di.flow_factory,
    )
    state = workflow_state(flow_id=flow_id, unique_id=unique_id, content="start", sequence="begin/")
    result = await run_flow(di=di, flow=flow, state=state)
    expected = "begin/python/go/javascript/typescript/csharp/"
    assert result["sequence"] == expected
    saved = await di.workflow_runtime.get_state(result.session_id)
    assert saved is not None
    assert saved["sequence"] == expected
