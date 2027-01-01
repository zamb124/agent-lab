"""Google Workspace auth for Docs/Sheets tools."""

from __future__ import annotations

from apps.flows.src.runtime.exceptions import FlowInterrupt
from apps.flows.src.state import ExecutionState
from apps.flows.src.state.interrupt import OAuthInterrupt
from core.clients.google_docs_client import GoogleDocsClient
from core.clients.google_sheets_client import GoogleSheetsClient
from core.clients.google_workspace_auth import (
    GoogleAuthMaterial,
    auth_material_from_execution_variables,
)
from core.clients.google_workspace_scopes import (
    GOOGLE_OAUTH_SERVICE_CANONICAL,
    GOOGLE_WORKSPACE_SCOPES,
)
from core.context import get_context
from core.integrations.company_credentials import CompanyIntegrationCredentialService
from core.integrations.constants import TOKEN_TYPE_SERVICE_ACCOUNT
from core.integrations.models import IntegrationProvider
from core.integrations.oauth_service import OAuthService
from core.logging import get_logger
from core.tracing.context import get_current_trace_context
from core.types import JsonObject

logger = get_logger(__name__)


class GoogleWorkspaceClient:
    """Auth material for Google Docs/Sheets tools."""

    _oauth_service: OAuthService
    _company_credentials: CompanyIntegrationCredentialService

    def __init__(
        self,
        *,
        oauth_service: OAuthService,
        company_credentials: CompanyIntegrationCredentialService,
    ) -> None:
        self._oauth_service = oauth_service
        self._company_credentials = company_credentials

    async def client[T: (GoogleDocsClient, GoogleSheetsClient)](
        self, kind: type[T], state: ExecutionState | None, *, interactive: bool = True,
    ) -> T:
        if state is None:
            raise ValueError("Google Workspace tools require ExecutionState")
        material = await self.resolve_auth(state, interactive=interactive)
        return kind(
            credentials_json=material.credentials_json, access_token=material.access_token, subject=material.subject,
        )

    async def resolve_auth(self, state: ExecutionState, *, interactive: bool = True) -> GoogleAuthMaterial:
        """
        Порядок: state.variables → user service=workspace →
        company user_id=__company__ SA → OAuthInterrupt (Connect Google, service=workspace).
        """
        from_vars = auth_material_from_execution_variables(state.variables)
        if from_vars is not None:
            return from_vars

        ctx = get_context()
        if ctx is None or ctx.active_company is None:
            raise ValueError("Context with an active company is required for Google Workspace auth")

        company_id = ctx.active_company.company_id
        user_id = ctx.user.user_id
        oauth = self._oauth_service

        workspace_cred = await oauth.get_valid_token(
            company_id=company_id,
            user_id=user_id,
            provider=IntegrationProvider.GOOGLE,
            service=GOOGLE_OAUTH_SERVICE_CANONICAL,
        )
        if workspace_cred is not None and workspace_cred.token_type != TOKEN_TYPE_SERVICE_ACCOUNT:
            logger.debug("flows.google.workspace.user.workspace.credential", user=user_id)
            return GoogleAuthMaterial(access_token=workspace_cred.access_token)

        company_material = await self._company_credentials.get_google_workspace_auth_material(
            company_id
        )
        if company_material is not None:
            logger.debug("flows.google.workspace.company.sa.credential", company=company_id)
            return company_material

        if not interactive:
            # Reviewing a proposed action must not initiate an OAuth flow.
            raise ValueError("Workspace is not connected")

        scopes = list(GOOGLE_WORKSPACE_SCOPES)
        flow_context: JsonObject = {
            "flow_id": state.session_flow_id,
            "session_id": state.session_id,
            "task_id": state.task_id,
            "context_id": state.context_id,
            "branch_id": state.branch_id,
            "channel": "a2a",
            "user_id": user_id,
            "context_data": ctx.model_dump(mode="json"),
        }
        saved_trace_context = get_current_trace_context()
        if saved_trace_context is not None:
            flow_context["trace_context"] = saved_trace_context

        auth_url = await oauth.build_auth_url(
            provider=IntegrationProvider.GOOGLE,
            service=GOOGLE_OAUTH_SERVICE_CANONICAL,
            scopes=scopes,
            user_id=user_id,
            company_id=company_id,
            flow_context=flow_context,
        )
        logger.info("flows.google.workspace.credential.raising.oauthinterrupt", user=user_id)
        raise FlowInterrupt(
            body=OAuthInterrupt(
                question="oauth_required.google.workspace",
                auth_url=auth_url,
                provider="google",
                service=GOOGLE_OAUTH_SERVICE_CANONICAL,
            ),
        )
