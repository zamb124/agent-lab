"""Повторное сохранение той же версии не удаляет принятые байты из S3."""

import hashlib

import pytest

from apps.frontend.di import FrontendDi
from core.errors.boundary import PlatformConflictError
from core.files.object_store.principals import SystemPrincipal
from tests.fixtures.s3 import require_s3_configured


@pytest.mark.asyncio
@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
async def test_duplicate_write_preserves_winning_object(frontend_di: FrontendDi, unique_id: str) -> None:
    require_s3_configured()
    files = frontend_di.files_service
    original = await files.get_or_create_flow_asset(
        flow_id=f"report_{unique_id}", original_name=f"sales-{unique_id}.csv",
        data=b"orders\n1\n", content_type="text/csv", is_public=False,
    )
    try:
        second = await files.get(original.file_id)
        data = b"orders\n2\n"
        accepted = await files.replace_content(
            original, data, content_type="text/csv", expected_checksum=original.checksum,
        )
        with pytest.raises(PlatformConflictError):
            _ = await files.replace_content(
                second, data, content_type="text/csv", expected_checksum=second.checksum,
            )
        stored = await files.get(original.file_id)
        assert stored.company_id and stored.s3_key == accepted.s3_key
        assert stored.checksum == hashlib.sha256(data).hexdigest()
        assert await files.read_bytes(stored, SystemPrincipal(company_id=stored.company_id)) == data
    finally:
        _ = await files.delete(original.file_id)
