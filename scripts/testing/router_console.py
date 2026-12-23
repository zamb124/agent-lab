"""One project pair for the stack Frontend and isolated Router contract cases."""

from decimal import Decimal
from typing import TYPE_CHECKING

from tests.fixtures.test_database_env import TEST_ROUTER_PROVIDER_PORT

if TYPE_CHECKING:
    from core.ai.router_routes import RouterTarget

PROVIDER_ENDPOINT = f"http://127.0.0.1:{TEST_ROUTER_PROVIDER_PORT}/v1"


def project_pair(company: str, issuer: str, endpoint: str) -> tuple[RouterTarget, RouterTarget]:
    from core.ai.router_routes import RouterTarget

    own = RouterTarget(
        company_id=company, user_id=issuer, project_id="support",
        model_id="test/chat", methods=["chat/completions"], revision="v1", provider="custom:lab",
        provider_model="upstream", endpoint=endpoint, egress="direct",
    )
    paid = RouterTarget.model_validate({
        **own.model_dump(), "project_id": "paid", "provider": "openai", "maximum_token_rub": Decimal(1),
    })
    return own, paid


def console_routes(controller_pid: int) -> tuple[RouterTarget, RouterTarget]:
    return project_pair(f"router-ui-{controller_pid}", f"router-admin-{controller_pid}", PROVIDER_ENDPOINT)
