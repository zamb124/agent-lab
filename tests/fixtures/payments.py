"""Shared test provider setup. Checkout tests replace the external call."""

import pytest

from core.clients.payment.factory import PaymentProviderFactory
from core.clients.payment.tinkoff_provider import TinkoffProvider
from core.config import get_settings


def require_configured_provider() -> TinkoffProvider:
    if not PaymentProviderFactory.get_available_providers():
        PaymentProviderFactory.initialize(get_settings().payment_providers)
    provider = PaymentProviderFactory.get_default_provider()
    if provider is None:
        pytest.skip("платёжный провайдер Tinkoff не сконфигурирован")
    return provider
