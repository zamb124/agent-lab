from __future__ import annotations

from core.integrations.models import IntegrationCredential, IntegrationProvider


async def cleanup_google_credentials(
    company_id: str,
    user_id: str,
) -> None:
    for service in ("workspace", "docs", "sheets"):
        await IntegrationCredential.delete_by_user_provider_service(
            company_id=company_id,
            user_id=user_id,
            provider=IntegrationProvider.GOOGLE,
            service=service,
        )
