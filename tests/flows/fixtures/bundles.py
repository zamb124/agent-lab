"""Install one real bundle and its declared dependencies in the active tenant."""

from apps.flows.di import FlowsDi
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.services.flows_loader import FlowsLoader, load_tools_to_db
from apps.networkle.di import NetworkleDi
from core.request_scope import require_company


async def install_bundle(di: FlowsDi, bundle_id: str) -> None:
    company = require_company()
    _ = await load_tools_to_db(flow_access_service=di.flow_access_service, company_id=company.company_id)
    loader = FlowsLoader(
        flow_access_service=di.flow_access_service,
        files_service=di.files_service,
        agent_memory_provisioner=di.agent_memory_provisioner,
    )
    loaded = await loader.reload_flow_bundle(bundle_id)
    if loaded != bundle_id:
        raise AssertionError(f"Expected {bundle_id}, installed {loaded} in {company.company_id}")


async def install_lara(di: FlowsDi, networkle_di: NetworkleDi) -> None:
    """Prepare the active tenant once, preserving any existing Lara versions."""
    company_id = require_company().company_id
    if company_id == "system":
        raise AssertionError("Only the stack may install the system Lara catalog")
    if await FlowConfig.current_for_flow("lara") is not None:
        return
    _ = await networkle_di.company_init_service.initialize_company(company_id)
    await install_bundle(di, "lara")
    assert await FlowConfig.current_for_flow("lara") is not None, company_id
