"""Фикстуры для тестов voice сервиса."""

from collections.abc import Iterator

import pytest

from core.context import reset_context, set_context
from core.models.context_models import Context
from core.models.i18n_models import Language
from core.models.identity_models import Company, User


@pytest.fixture(autouse=True)
def voice_billing_context(unique_id: str) -> Iterator[None]:
    token = set_context(
        Context(
            user=User(user_id="system", name="System"),
            host="test",
            session_id=f"voice-test:{unique_id}",
            channel="test",
            language=Language.RU,
            active_company=Company(
                company_id="system",
                name="System",
                subdomain="system",
            ),
            user_companies=[],
            trace_id=unique_id,
            auth_token="voice-test-token",
        )
    )
    try:
        yield
    finally:
        reset_context(token)
