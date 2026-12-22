from __future__ import annotations

import aioboto3

from core.context import set_context
from core.models.context_models import Context
from core.models.identity_models import User
from tests.fixtures.ai_provider_defaults import make_test_company


async def ensure_bucket(endpoint: str, access_key: str, secret: str, bucket: str) -> None:
    session = aioboto3.Session()
    async with session.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret,
        region_name="us-east-1",
    ) as client:
        try:
            await client.head_bucket(Bucket=bucket)
        except Exception:
            await client.create_bucket(Bucket=bucket)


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
