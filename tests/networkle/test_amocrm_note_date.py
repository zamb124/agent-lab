"""AmoCRM: дата заметки (note_date) для ежедневника и upsert без пропусков."""

from __future__ import annotations

from tests.fixtures.billing import make_test_billing_service
from datetime import date, datetime, timezone

import pytest

from apps.networkle.integrations.amocrm.mapping import AMO_PROVIDER_ID
from apps.networkle.integrations.amocrm.service import AmoCRMIntegrationService
from apps.networkle.integrations.entity_upsert import upsert_canonical_by_external_ref
from apps.networkle.integrations.external_ref import external_ref_now, merge_external_refs
from apps.networkle.models.networkle_entity import NetworkleEntity, index_networkle_entity
from core.context import clear_context, set_context
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.rag.constants import RAG_IN_PROCESS_PROVIDER_ID
from core.rag.factory import get_rag_provider

pytestmark = pytest.mark.timeout(30, func_only=True)


def test_note_date_from_amo_unix_int() -> None:
    got = AmoCRMIntegrationService._note_date_from_amo_created_at(  # pyright: ignore[reportPrivateUsage]
        1_704_067_200
    )
    assert got == date(2024, 1, 1)


def test_note_date_from_amo_unix_string() -> None:
    got = AmoCRMIntegrationService._note_date_from_amo_created_at(  # pyright: ignore[reportPrivateUsage]
        "1704067200"
    )
    assert got == date(2024, 1, 1)


def test_note_date_from_amo_iso_z() -> None:
    got = AmoCRMIntegrationService._note_date_from_amo_created_at(  # pyright: ignore[reportPrivateUsage]
        "2024-06-15T12:00:00Z",
    )
    assert got == date(2024, 6, 15)


def test_note_date_invalid_input_raises() -> None:
    invalid_values: list[object] = ["not-a-date", None, []]
    for value in invalid_values:
        with pytest.raises(ValueError):
            _ = AmoCRMIntegrationService._note_date_from_amo_created_at(  # pyright: ignore[reportPrivateUsage]
                value
            )


@pytest.mark.asyncio
async def test_upsert_note_without_note_date_sets_today(
    networkle_di,
    unique_id: str,
    system_user_id: str,
) -> None:
    ns = f"amo_nd_{unique_id}"
    ctx = Context(
        user=User(user_id=system_user_id, name="Test"),
        active_company=Company(company_id="system", name="System"),
        channel="test",
        active_namespace=ns,
    )
    set_context(ctx)
    try:
        ent, created = await upsert_canonical_by_external_ref(
            rag=get_rag_provider(RAG_IN_PROCESS_PROVIDER_ID, billing_service=make_test_billing_service()),
            entity_access=networkle_di.networkle_entity_access_service,
            namespace=ns,
            company_id="system",
            user_id=system_user_id,
            entity_type="note",
            source_id=AMO_PROVIDER_ID,
            record_id=f"nd-{unique_id}",
            name="Note without explicit note_date",
            patch_attributes={},
            account_key="sub_amocrm",
            note_date=None,
        )
        assert created is True
        assert ent.note_date is not None
        assert ent.note_date == datetime.now(timezone.utc).date()
    finally:
        clear_context()


@pytest.mark.asyncio
async def test_upsert_note_update_backfills_null_note_date(
    networkle_di,
    unique_id: str,
    system_user_id: str,
) -> None:
    ns = f"amo_nd2_{unique_id}"
    record_id = f"nd2-{unique_id}"
    ctx = Context(
        user=User(user_id=system_user_id, name="Test"),
        active_company=Company(company_id="system", name="System"),
        channel="test",
        active_namespace=ns,
    )
    set_context(ctx)
    try:
        ref = external_ref_now(record_id=record_id, account_key="sub_amocrm")
        attrs = merge_external_refs({}, source_id=AMO_PROVIDER_ID, ref=ref)
        ent0 = NetworkleEntity(
            entity_id=f"manual_{unique_id}",
            company_id="system",
            namespace=ns,
            entity_type="note",
            name="Legacy null note_date",
            description="x",
            attributes=attrs,
            tags=[],
            user_id=system_user_id,
            note_date=None,
        )
        ent0 = await NetworkleEntity.create(ent0)
        await index_networkle_entity(
            get_rag_provider(RAG_IN_PROCESS_PROVIDER_ID, billing_service=make_test_billing_service()),
            ent0,
            replace=False,
        )

        ent1, created1 = await upsert_canonical_by_external_ref(
            rag=get_rag_provider(RAG_IN_PROCESS_PROVIDER_ID, billing_service=make_test_billing_service()),
            entity_access=networkle_di.networkle_entity_access_service,
            namespace=ns,
            company_id="system",
            user_id=system_user_id,
            entity_type="note",
            source_id=AMO_PROVIDER_ID,
            record_id=record_id,
            name="Patched name",
            patch_attributes={},
            account_key="sub_amocrm",
            note_date=None,
        )
        assert created1 is False
        assert ent1.entity_id == ent0.entity_id
        assert ent1.note_date is not None
        assert ent1.note_date == datetime.now(timezone.utc).date()
    finally:
        clear_context()
