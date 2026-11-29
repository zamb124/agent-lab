"""Сверка платежей берёт окно и лимит из секции, а не из get_settings() внутри метода."""

from __future__ import annotations

import pytest

from core.config import get_settings
from core.config.models import PaymentProvidersConfig
from core.payments.service import PaymentService
from core.payments.sync_service import PaymentSyncService


def test_sync_service_keeps_payment_providers_section() -> None:
    providers = get_settings().payment_providers
    service = PaymentSyncService(PaymentService(), providers)
    assert service.sync_enabled is providers.sync_enabled


def test_sync_service_rejects_non_positive_window() -> None:
    broken = PaymentProvidersConfig.model_construct(
        sync_pending_max_age_hours=0,
        sync_check_order_limit=50,
    )
    with pytest.raises(
        ValueError,
        match="payment_providers.sync_pending_max_age_hours must be greater than 0.",
    ):
        _ = PaymentSyncService(PaymentService(), broken)


def test_sync_service_rejects_non_positive_limit() -> None:
    broken = PaymentProvidersConfig.model_construct(
        sync_pending_max_age_hours=24,
        sync_check_order_limit=0,
    )
    with pytest.raises(
        ValueError,
        match="payment_providers.sync_check_order_limit must be greater than 0.",
    ):
        _ = PaymentSyncService(PaymentService(), broken)
