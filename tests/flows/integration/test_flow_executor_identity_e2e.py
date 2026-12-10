# -*- coding: utf-8 -*-
"""Strict e2e executor-идентичности: резолв секретов внутри исполнения flow — от employee, не инициатора.

Production-цепочка без единого мока:
  resolve_execution_context (employee) → set_context → variables_service.get_company_variables_map()
  → SecretsClient → secrets service → access gate

Это точный вызов flow_factory._resolve_variables в реальном исполнении (apps/flows/src/services/flow_factory.py).
Доказываем:
1. user-scope секрет инициатора НЕ материализуется под employee-контекстом — executor ≠ владелец
2. agent-scope секрет компании материализуется — employee легитимный член компании
3. контроль: под контекстом инициатора-владельца оба секрета резолвятся — разница именно в identity
4. abuse: employee того же flow не видит user-scope секрет ДРУГОГО члена компании — нет попутного расширения
"""

from __future__ import annotations

from typing import Literal

import pytest

from apps.flows.src.models.flow_config import FlowConfig, FlowEmployeeConfig
from apps.flows.src.services.execution_identity import resolve_execution_context
from core.context import clear_context, set_context
from core.identity.flow_employee import ensure_flow_employee
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.secrets.models import VariableWriteRequest
from core.secrets.models.secret_variable import SecretVariable
from core.variables.models import PlatformVariable
from core.variables.models import VariableValueKind, VariableValuePayload, VariableValueSpec

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(180)]


def _user_context(company_id: str, user_id: str, tag: str) -> Context:
    return Context(
        user=User(user_id=user_id, name=f"User {user_id}"),
        active_company=Company(company_id=company_id, name=f"Company {company_id}", subdomain=""),
        session_id=f"execid_{tag}",
    )


async def _seed_secret(secrets_client, *, key: str, scope: Literal["user", "agent"], value: str) -> None:
    payload = VariableWriteRequest(
        variable_key=key,
        secret=True,
        scope=scope,
        payload=VariableValuePayload(
            base=VariableValueSpec(value_kind=VariableValueKind.STATIC, value=value)
        ),
    )
    resp = await secrets_client.post("/secrets/api/v1/variables", json=payload.model_dump(mode="json"))
    assert resp.status_code in (200, 201), resp.text


async def test_flow_executor_identity_resolves_secrets_as_employee(
    secrets_client,
    secrets_app,
    di,
    unique_id: str,
    system_user_id: str,
    setup_database_before_tests,
) -> None:
    _ = setup_database_before_tests, secrets_app
    flow_id = f"execid_flow_{unique_id}"
    user_key = f"execid_user_{unique_id}"
    agent_key = f"execid_agent_{unique_id}"
    user_value = f"user-secret-{unique_id}"
    agent_value = f"agent-secret-{unique_id}"

    # Посев от имени инициатора: его user-scope секрет и agent-scope секрет компании
    await _seed_secret(secrets_client, key=user_key, scope="user", value=user_value)
    await _seed_secret(secrets_client, key=agent_key, scope="agent", value=agent_value)

    # Provisioning employee — production-путь ensure_flow_employee
    employee = await ensure_flow_employee(
        di.authz_service,
        flow_id=flow_id,
        company_id="system",
        name=f"ExecId {unique_id}",
        roles=["member"],
        curator_user_ids=[system_user_id],
    )
    assert employee is not None

    # Реальный resolve_execution_context: инициатор-человек запускает flow с employee
    flow_config = FlowConfig.model_construct(
        flow_id=flow_id,
        company_id="system",
        employee=FlowEmployeeConfig(
            enabled=True, roles=["member"], curator_user_ids=[system_user_id]
        ),
    )
    initiator_context = _user_context("system", system_user_id, f"init_{unique_id}")
    identity = await resolve_execution_context(
        flow_config=flow_config, initiator_context=initiator_context
    )
    assert identity.is_employee is True
    assert identity.initiator_user_id == system_user_id
    executor_user_id = identity.context.user.user_id
    assert executor_user_id != system_user_id  # executor — НЕ инициатор

    try:
        # Акт 1: резолв под employee-контекстом — точный вызов flow_factory
        _ = set_context(identity.context)
        executor_vars = await di.variables_service.get_company_variables_map()

        assert executor_vars.get(agent_key) == agent_value, (
            "agent-scope секрет компании обязан резолвиться employee-членом компании"
        )
        assert user_key not in executor_vars or executor_vars.get(user_key) is None, (
            f"user-scope секрет инициатора протёк в runtime исполнителя: {executor_vars.get(user_key)!r}"
        )

        # Акт 2 (контроль): под контекстом инициатора-владельца user-scope резолвится —
        # разница актов именно в identity, а не в посеве или инфраструктуре
        _ = set_context(_user_context("system", system_user_id, f"ctrl_{unique_id}"))
        initiator_vars = await di.variables_service.get_company_variables_map()
        assert initiator_vars.get(user_key) == user_value, (
            "контроль сломан: владелец не видит собственный user-scope секрет — посев или инфра невалидны"
        )
        assert initiator_vars.get(agent_key) == agent_value
    finally:
        clear_context()


async def test_flow_executor_user_scope_of_other_member_never_leaks(
    secrets_client,
    secrets_app,
    di,
    unique_id: str,
    system_user_id: str,
    system_user2_id: str,
    setup_database_before_tests,
) -> None:
    """Abuse-вектор: user-scope секрет члена user2 невидим employee даже когда инициатор — owner.

    Employee — член компании, но user-scope привязан к конкретному человеку: ни owner-initiator,
    ни членство employee в компании не открывают чужой личный секрет в runtime.
    """
    _ = setup_database_before_tests, secrets_app
    flow_id = f"execid2_flow_{unique_id}"
    user2_key = f"execid2_u2_{unique_id}"

    # Precondition: user-scope секрет с created_by=user2. Write API требует can_admin —
    # member не может сеять через REST, поэтому посев идёт production write-примитивом
    # append_version (тот же путь, что op_variables_write). Assertion-контур полностью production.
    _ = secrets_client
    await SecretVariable.append_version(
        PlatformVariable(
            variable_key=user2_key,
            company_id="system",
            secret=True,
            scope="user",
            created_by=system_user2_id,
            payload=VariableValuePayload(
                base=VariableValueSpec(value_kind=VariableValueKind.STATIC, value=f"u2-val-{unique_id}")
            ),
        )
    )

    _ = await ensure_flow_employee(
        di.authz_service,
        flow_id=flow_id,
        company_id="system",
        name=f"ExecId2 {unique_id}",
        roles=["member"],
        curator_user_ids=[system_user_id],
    )
    flow_config = FlowConfig.model_construct(
        flow_id=flow_id,
        company_id="system",
        employee=FlowEmployeeConfig(
            enabled=True, roles=["member"], curator_user_ids=[system_user_id]
        ),
    )
    identity = await resolve_execution_context(
        flow_config=flow_config, initiator_context=_user_context("system", system_user_id, f"i2_{unique_id}")
    )
    try:
        _ = set_context(identity.context)
        executor_vars = await di.variables_service.get_company_variables_map()
        assert user2_key not in executor_vars or executor_vars.get(user2_key) is None, (
            "user-scope секрет чужого члена компании протёк в runtime flow-исполнителя"
        )
    finally:
        clear_context()
