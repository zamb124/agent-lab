"""Decision races and idempotency against the real Redis queue."""

import asyncio
from uuid import uuid4

import pytest

from apps.flows.di import FlowsDi
from core.capabilities.action_engine import ActionEngine, PendingAction

pytestmark = [pytest.mark.asyncio, pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch]


@pytest.fixture
def engine(di: FlowsDi) -> ActionEngine:
    return ActionEngine(redis_client=di.node_constructor.redis_client, ttl_seconds=60)


@pytest.fixture
async def proposal(engine: ActionEngine) -> PendingAction:
    return await engine.preview_action(
        company_id="c1",
        user_id="u1",
        context_id="ctx1",
        capability="queue",
        operation="append",
        target={"queue": f"test:decisions:{uuid4()}"},
        payload={"item": "accepted"},
        preview={"summary": "Append one item"},
        risk="low",
        idempotency_key="golden",
    )


@pytest.fixture
def append(di: FlowsDi):
    async def enqueue(action: PendingAction):
        size = await di.node_constructor.redis_client.rpush(
            str(action.target["queue"]), str(action.payload["item"]), ttl_seconds=60
        )
        return {"size": size}

    return enqueue


async def test_concurrent_approval_and_replay_append_once(engine, proposal, append, di):
    async def approve():
        return await engine.decide_action(
            **proposal.owner.model_dump(),
            pending_action_id=proposal.pending_action_id,
            idempotency_key="golden",
            expected_version=proposal.action_id,
            apply_fn=append,
        )

    first, second = await asyncio.gather(approve(), approve())
    assert first == second == await approve()
    assert first.status == "applied" and first.result == {"size": 1}
    with pytest.raises(ValueError, match="Conflicting"):
        await engine.decide_action(
            **proposal.owner.model_dump(),
            pending_action_id=proposal.pending_action_id,
            apply_fn=None,
        )
    with pytest.raises(ValueError, match="idempotency_key mismatch for already applied"):
        await engine.decide_action(
            **proposal.owner.model_dump(),
            pending_action_id=proposal.pending_action_id,
            idempotency_key="wrong",
            apply_fn=append,
        )
    queue = await di.node_constructor.redis_client.lrange(proposal.target["queue"], 0, -1)
    assert queue == ["accepted"]


@pytest.mark.parametrize("approve", [False, True])
async def test_only_current_owner_can_decide(engine, proposal, append, approve, di):
    fields = dict(
        pending_action_id=proposal.pending_action_id, apply_fn=append if approve else None
    )
    with pytest.raises(PermissionError):
        await engine.decide_action(**{**proposal.owner.model_dump(), "user_id": "u2"}, **fields)
    with pytest.raises(ValueError, match="Expired decision"):
        await engine.decide_action(**proposal.owner.model_dump(), **fields, expected_version="old")
    with pytest.raises(ValueError, match="idempotency_key mismatch"):
        await engine.decide_action(**proposal.owner.model_dump(), **fields, idempotency_key="wrong")
    assert not await di.node_constructor.redis_client.exists(proposal.target["queue"])
    rejected = await engine.decide_action(
        **proposal.owner.model_dump(),
        pending_action_id=proposal.pending_action_id,
        apply_fn=None,
        reason="cancelled",
    )
    assert rejected.status == "rejected" and rejected.reject_reason == "cancelled"


async def test_expired_proposal_cannot_be_replaced_during_write(engine, proposal, append, di):
    redis = di.node_constructor.redis_client
    key = ActionEngine._pending_key("c1", proposal.pending_action_id)

    async def write(action: PendingAction):
        # Expire the preview while the worker still owns the decision lease.
        assert await redis.delete(key)
        with pytest.raises(ValueError, match="expired"):
            await engine.preview_action(
                **action.owner.model_dump(),
                capability=action.capability,
                operation=action.operation,
                target=action.target,
                payload=action.payload,
                preview=action.preview,
                risk=action.risk,
                proposal_id=action.pending_action_id,
                idempotency_key=action.idempotency_key,
            )
        return await append(action)

    applied = await engine.decide_action(
        **proposal.owner.model_dump(), pending_action_id=proposal.pending_action_id, apply_fn=write
    )
    assert applied.status == "applied" and applied.result == {"size": 1}
    assert (
        await engine.get_action(company_id="c1", pending_action_id=proposal.pending_action_id)
        == applied
    )
