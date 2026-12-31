"""Подготовка зависимостей Flows через внутренние API владельцев ресурсов."""

from core.clients.service_client import ServiceClient
from core.internal_context_headers import build_internal_context_headers
from core.logging import get_logger
from core.types import require_json_object

logger = get_logger(__name__)


async def enqueue_company_flows(
    client: ServiceClient, *, company_id: str, company_name: str, subdomain: str, owner_user_id: str,
) -> str:
    """У system шаблоны подготавливает сам Networkle при запуске."""
    response = await client.post(
        "flows",
        "/flows/api/v1/internal/company/init",
        json={"company_id": company_id, "company_name": company_name, "subdomain": subdomain},
        headers=build_internal_context_headers(company_id=company_id, user_id=owner_user_id),
    )
    result = require_json_object(response, "flows /flows/api/v1/internal/company/init response")
    task_id = result.get("task_id")
    if not isinstance(task_id, str) or not task_id.strip():
        raise ValueError("flows company/init response.task_id required")
    return task_id


async def initialize_company_memory(
    client: ServiceClient, *, company_id: str, owner_user_id: str,
) -> None:
    """Prepare memory templates before the Flows registry is installed."""
    response = await client.post(
        "networkle",
        "/networkle/api/v1/internal/company/init",
        json={"company_id": company_id},
        headers=build_internal_context_headers(company_id=company_id, user_id=owner_user_id),
    )
    payload = require_json_object(response, "networkle /networkle/api/v1/internal/company/init response")
    result = require_json_object(payload.get("result"), "networkle company/init result")
    logger.info("company_init.networkle_init_done", company_id=company_id, result=result)


async def initialize_company_resources(
    client: ServiceClient, *, company_id: str, company_name: str, subdomain: str, owner_user_id: str,
) -> str:
    await initialize_company_memory(client, company_id=company_id, owner_user_id=owner_user_id)
    return await enqueue_company_flows(
        client, company_id=company_id, company_name=company_name, subdomain=subdomain,
        owner_user_id=owner_user_id,
    )
