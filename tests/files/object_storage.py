from __future__ import annotations

from core.context import set_context
from core.models.context_models import Context
from core.models.identity_models import User
from tests.fixtures.ai_provider_defaults import make_test_company


def bind_company(company_id: str):
    return set_context(
        Context(
            user=User(user_id=f"user_{company_id}", name="Storage Test"),
            active_company=make_test_company(company_id=company_id, name=company_id),
            session_id="storage-test",
            channel="test",
            metadata={},
        )
    )
