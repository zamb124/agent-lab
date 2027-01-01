"""Single access check for uploading and reading a public search attachment."""

from core.context import get_context, require_active_company
from core.models.context_models import EmbedExecution
from core.models.embed_models import EmbedConfig
from core.search.public import PUBLIC_SEARCH_FLOW_ID, PUBLIC_SEARCH_SESSION_ISSUER
from core.utils.time import utcnow


async def can_use_search_attachments(scope: EmbedExecution) -> bool:
    context = get_context()
    if (context is None or scope.issuer != PUBLIC_SEARCH_SESSION_ISSUER
            or scope.flow_id != PUBLIC_SEARCH_FLOW_ID or scope.company_id != require_active_company().company_id
            or scope.visitor_id != context.user.user_id or scope.expires_at <= utcnow()):
        return False
    config = await EmbedConfig.get(scope.embed_id)
    return config is not None and config.matches_publication(scope)
