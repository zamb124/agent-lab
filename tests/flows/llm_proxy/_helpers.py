"""Хелперы HTTP-тестов OpenAI LLM proxy."""

from __future__ import annotations

from apps.flows.di import FlowsDi
from apps.networkle.di import NetworkleDi
from core.capabilities.tokens import (
    CapabilityExecutionTokenClaims,
    execution_token_exp,
    issue_execution_token,
)
from core.clients.onlyoffice import sign_onlyoffice_jwt_hs256
from core.context import reset_context, set_context
from core.models.context_models import Context
from core.models.i18n_models import Language
from core.models.identity_models import Company, User
from core.office.jwt_secret import resolve_onlyoffice_jwt_secret
from core.office.platform_ai_claims import OFFICE_AI_JWT_CLAIM_KEY, OfficePlatformAiClaims
from core.types import JsonObject
from core.utils.tokens import get_token_service
from tests.flows.fixtures.bundles import install_lara

FLOWS_HTTP_BASE = "http://127.0.0.1:9001"
LLM_MODELS_PATH = "/flows/api/v1/llm/v1/models"
LLM_CHAT_COMPLETIONS_PATH = "/flows/api/v1/llm/v1/chat/completions"
LLM_IMAGES_GENERATIONS_PATH = "/flows/api/v1/llm/v1/images/generations"
LLM_ONLYOFFICE_PROXY_PATH = "/flows/api/v1/llm/v1/proxy"


def office_editor_bearer(*, auth_token: str, namespace: str = "docs") -> str:
    secret = resolve_onlyoffice_jwt_secret()
    claims = OfficePlatformAiClaims(
        company_id=company_id_from_auth_token(auth_token),
        user_id=user_id_from_auth_token(auth_token),
        namespace=namespace,
        file_id="file_contract",
        viewer_scope="catalog",
    )
    payload: JsonObject = {
        "document": {"key": "k"},
        "editorConfig": {"mode": "edit"},
        OFFICE_AI_JWT_CLAIM_KEY: claims.model_dump(mode="json"),
    }
    return sign_onlyoffice_jwt_hs256(payload, secret)


def execution_bearer(
    *,
    user_id: str | None,
    company_id: str,
    unique_id: str,
    test_scope: str | None = None,
) -> str:
    claims = CapabilityExecutionTokenClaims(
        company_id=company_id,
        user_id=user_id,
        flow_id=f"flow_guest_llm_{unique_id}",
        branch_id="default",
        session_id=f"sess_guest_llm_{unique_id}",
        task_id=f"task_guest_llm_{unique_id}",
        context_id=f"ctx_guest_llm_{unique_id}",
        channel="guest_llm",
        request_id=f"req_guest_llm_{unique_id}",
        source_node_id=f"code_agent_{unique_id}",
        namespace="default",
        test_scope=test_scope,
        exp=execution_token_exp(120),
    )
    return issue_execution_token(claims)


def user_id_from_auth_token(auth_token: str) -> str:
    token_data = get_token_service().validate_token(auth_token)
    if token_data is None:
        raise AssertionError("invalid auth token")
    return token_data.user_id


def company_id_from_auth_token(auth_token: str) -> str:
    token_data = get_token_service().validate_token(auth_token)
    if token_data is None:
        raise AssertionError("invalid auth token")
    return token_data.company_id


async def public_flow_context(company_id: str) -> Context:
    if not company_id.strip():
        raise AssertionError("company_id обязателен")
    if company_id == "system":
        raise AssertionError("seed lara в company system запрещён в LLM proxy тестах")
    company = await Company.get(company_id)
    if company is None:
        raise AssertionError(f"company {company_id} not found")
    if company.owner_user_id is None or not company.owner_user_id.strip():
        raise AssertionError(f"company {company_id} без owner_user_id")
    owner = await User.get(company.owner_user_id)
    if owner is None:
        raise AssertionError(
            f"owner {company.owner_user_id!r} компании {company_id} не найден"
        )
    if company_id not in owner.companies:
        raise AssertionError(
            f"owner {owner.user_id} не состоит в company {company_id}"
        )

    return Context(
        user=owner,
        host="test",
        session_id=f"ensure_public_flows_{company_id}",
        channel="test",
        language=Language.RU,
        active_company=company,
        user_companies=[company],
        trace_id=f"test:ensure_public_flows:{company_id}",
    )


async def ensure_company_public_flows(company_id: str, di: FlowsDi, networkle_di: NetworkleDi) -> None:
    """Материализует каталог Lara в компании токена."""
    token = set_context(await public_flow_context(company_id))
    try:
        await install_lara(di, networkle_di)
    finally:
        reset_context(token)
