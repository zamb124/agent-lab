"""Evaluation graphs own one API resource and reserve Sandbox for their lifetime."""

from collections.abc import AsyncIterator
from typing import Literal

import pytest
from httpx2 import AsyncClient


def evaluation_fixture(kind: Literal["echo", "matrix", "slow"]):
    entry = "slow" if kind == "slow" else "echo"
    structured = "    state['structured_output'] = {'answer': '42', 'ok': True}\n" if kind == "matrix" else ""
    code = (
        "import asyncio\n"
        "async def run(args, state):\n"
        "    await asyncio.sleep(5.0)\n"
        "    state['response'] = 'slow done'\n"
        "    return state\n"
    ) if kind == "slow" else (
        "async def run(args, state):\n"
        "    content = state['content']\n"
        "    state['answer'] = '42'\n"
        f"{structured}"
        "    state['response'] = f'Echo: {content} / answer=42'\n"
        "    return state\n"
    )

    @pytest.fixture
    async def evaluation_flow(client: AsyncClient, unique_id: str) -> AsyncIterator[str]:
        flow_id = f"eval_{unique_id}"
        response = await client.post(
            "/flows/api/v1/flows/",
            json={
                "flow_id": flow_id,
                "name": f"Evaluation Lab {kind}",
                "entry": entry,
                "nodes": {entry: {"node_type": "code", "code": code}},
                "edges": [{"from_node": entry, "to_node": None}],
            },
        )
        assert response.status_code == 200, response.text
        try:
            yield flow_id
        finally:
            deleted = await client.delete(f"/flows/api/v1/flows/{flow_id}")
            assert deleted.is_success, deleted.text

    return evaluation_flow
