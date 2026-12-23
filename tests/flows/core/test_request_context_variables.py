"""Переменные flow из Context (JWT → user / company)."""

import pytest

from apps.flows.src.channels.request_context_variables import (
    flow_identity_variables,
    flow_variables_from_request_context,
)
from core.models.context_models import Context
from core.models.i18n_models import Language
from core.models.identity_models import Company, User, UserStatus
from tests.flows.fixtures.state import workflow_state


def test_none_context() -> None:
    assert flow_variables_from_request_context(None) == {}


def test_flow_variables_from_request_context() -> None:
    user = User(
        user_id="u_1",
        name="Alex",
        first_name="Alex",
        last_name="Test",
        status=UserStatus.ACTIVE,
        emails=["a@example.com", "b@example.com"],
        active_company_id="c1",
    )
    company = Company(company_id="c1", name="Acme")
    ctx = Context(
        user=user,
        host="localhost",
        channel="a2a",
        active_company=company,
        active_namespace="sales",
        language=Language.EN,
        auth_token="synthetic-session-marker",
        session_id="synthetic-session-id",
        trace_id="synthetic-trace-id",
    )
    assert flow_variables_from_request_context(ctx) == {
        "user_id": "u_1",
        "user_name": "Alex",
        "user_email": "a@example.com",
        "user_first_name": "Alex",
        "user_last_name": "Test",
        "company_id": "c1",
        "company_name": "Acme",
        "active_namespace": "sales",
        "user_language": "en",
        "interface_language_code": "en",
        "interface_language_name": "английском",
    }


def test_employee_profile_has_only_template_fields() -> None:
    employee = User(
        user_id="flow_employee_f1",
        name="AI Worker",
        emails=["worker@bot.local", "secondary@bot.local"],
        first_name="AI",
        active_company_id="c1",
        companies={"c1": ["member"], "c2": ["admin"]},
    )
    assert flow_identity_variables(employee, role="employee") == {
        "employee_id": "flow_employee_f1",
        "employee_name": "AI Worker",
        "employee_email": "worker@bot.local",
        "employee_first_name": "AI",
        "employee_last_name": "",
    }


def test_workflow_state_uses_request_identity(test_context: Context) -> None:
    state = workflow_state(request_context=test_context, variables={"user_id": "stale", "ticket": "A"})
    assert state.user_id == test_context.user.user_id
    assert state.variables == {"ticket": "A", **flow_variables_from_request_context(test_context)}
    with pytest.raises(ValueError, match="user_id is derived"):
        workflow_state(request_context=test_context, user_id="conflict")
