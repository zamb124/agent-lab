"""Resume semantics для flow.ask_user из прямого CodeNode sandbox."""

from __future__ import annotations

from typing import cast

import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.runtime.flow import Flow
from apps.flows.src.state.interrupt import UserMessageInterrupt
from tests.flows.durable_runtime_harness import run_flow
from tests.flows.fixtures.state import workflow_state

pytestmark = [pytest.mark.timeout(120, func_only=True)]


async def test_code_node_flow_ask_user_can_resume_with_idempotent_checkpoint(
    di: FlowsDi,
    unique_id: str,
    sandbox_services: object,
    system_user_id: str,
) -> None:
    """Первый заход interrupt, второй заход видит checkpoint/state.content и завершает ноду."""
    _ = sandbox_services
    flow_id = f"ask_code_{unique_id}"
    marker = f"asked_{unique_id}"
    answer = f"answer_{unique_id}"
    code = (
        "async def run(args, state):\n"
        f"    if state.get('{marker}'):\n"
        "        return {'answer': state.content}\n"
        f"    state['{marker}'] = True\n"
        f"    await flow.ask_user(question='Question {unique_id}')\n"
        "    return {'unreachable': True}\n"
    )
    _ = await FlowConfig.create_version(
        FlowConfig.model_validate(
            {
                "flow_id": flow_id,
                "name": "CodeNode ask_user resume",
                "entry": "main",
                "nodes": {
                    "main": {
                        "node_type": "code",
                        "language": "python",
                        "code": code,
                    }
                },
                "edges": [{"from_node": "main", "to_node": None}],
            }
        )
    )
    state = workflow_state(
        flow_id=flow_id,
        unique_id=unique_id,
        content=f"start {unique_id}",
        user_id=system_user_id,
    )
    flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
    if flow is None:
        raise RuntimeError(f"ask_user code flow {flow_id} missing after create")
    runtime_flow = cast(Flow, flow)

    parked = await run_flow(di=di, flow=runtime_flow, state=state)
    assert parked.interrupt is not None
    assert isinstance(parked.interrupt.body, UserMessageInterrupt)
    assert parked.get(marker) is True

    persisted = await di.workflow_runtime.get_state(parked.session_id)
    assert persisted is not None
    assert persisted.interrupt is not None
    persisted.content = answer
    resumed = await runtime_flow.run(persisted)

    assert resumed.interrupt is None
    assert resumed.get("answer") == answer
