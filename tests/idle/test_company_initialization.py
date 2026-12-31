"""Provisioning uses real HTTP, durable checkpoints and the idle worker's dependencies."""

import pytest
from aiohttp import web

from apps.frontend.di import FrontendDi
from apps.idle.di import IdleDi
from apps.idle.tasks.company_init_tasks import initialize_new_company_task
from core.clients.service_client import ServiceClientError
from core.config import get_settings
from core.models.identity_models import Company
from core.types import JsonObject
from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server
from tests.fixtures.auth import seed_principal
from tests.fixtures.service_processes import ServiceProcesses

pytestmark = pytest.mark.no_service_client_patch


async def test_resume_retries_transient_errors_and_skips_completed_steps(
    frontend_di: FrontendDi, service_processes: ServiceProcesses, monkeypatch: pytest.MonkeyPatch, unique_id: str,
) -> None:
    principal = await seed_principal(frontend_di, unique_id=unique_id)
    di = await service_processes.di(IdleDi)
    cid = principal.company_id
    previous: JsonObject = {"flows": True, "sync": True, "stock": True, "shop": True}
    company = await Company.record_initialization(cid, "failed", progress=previous)
    assert company and company.owner_user_id == principal.user_id
    calls: list[str] = []

    async def respond(request: web.Request) -> web.Response:
        step = request.match_info["service"]
        calls.append(step)
        if step == "networkle" and calls.count(step) == 1:
            return web.json_response({"detail": "temporary"}, status=503)
        if step == "wiki":
            if calls.count(step) == 1:
                return web.json_response({"detail": "private details"}, status=400)
            return web.Response(status=204)
        return web.json_response({"result": {}})

    async def run() -> JsonObject:
        return await initialize_new_company_task(
            company_id=cid, company_name="Original", subdomain="original", owner_user_id=principal.user_id,
            language="ru", di=di,
        )

    app = web.Application()
    _ = app.router.add_post("/{service}/api/v1/internal/company/init", respond)
    async with ephemeral_web_server(app) as base_url:
        server = get_settings().server
        monkeypatch.setattr(server, "networkle_service_url", base_url)
        monkeypatch.setattr(server, "wiki_service_url", base_url)
        with pytest.raises(ServiceClientError) as failure:
            _ = await run()
        assert failure.value.status_code == 400
        assert calls == ["networkle", "networkle", "wiki"]
        failed = await Company.get(cid)
        assert failed and failed.metadata["initialization_status"] == "failed"
        assert failed.metadata["initialization_progress"] == {**previous, "networkle": True}
        assert failed.metadata["initialization_error"] == {"step": "wiki", "error_type": "ServiceClientError"}
        assert (await run())["initialization_status"] == "completed"
        assert (await run())["initialization_status"] == "completed"
        assert calls == ["networkle", "networkle", "wiki", "wiki"]
        completed = await Company.get(cid)
        assert completed and completed.metadata["initialization_status"] == "completed"
        assert "initialization_progress" not in completed.metadata
        assert "initialization_error" not in completed.metadata
