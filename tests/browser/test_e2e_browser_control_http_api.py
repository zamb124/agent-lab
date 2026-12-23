"""
E2E: Browser Control HTTP API по реальному CDP.

Цель: проверить «все варианты обращения» к browser runtime через публичный HTTP:
- создание control-сессии
- navigate (fetch) с разными wait_policy и артефактами
- observe (ссылки в тексте и опциональная карта элементов)
- legacy action явно запрещён без in-process исполнения кода
- закрытие сессии

"""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from core.files.models import FileRecord
from tests.fixtures.auth import Principal
from tests.fixtures.clients import ServiceClients
from tests.fixtures.office_files import download_flow_file


@pytest.mark.e2e
@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.timeout(300, func_only=True)
async def test_control_http_api_full_flow(
    browser_client_http: AsyncClient, frontend_client_http: AsyncClient,
    auth_token_system: str, unique_id: str,
) -> None:
    actor = Principal(auth_token_system)
    create_body = {
        "session_id": f"sess-http-{unique_id}",
        "run_id": f"run-http-{unique_id}",
        "task_id": f"task-http-{unique_id}",
        "page_mode": "crawl",
        "timeout_ms": 60_000,
        "session_mode": "warm",
        "context": {
            "page_mode": "crawl",
        },
    }
    r = await browser_client_http.post("/browser/api/v1/control/sessions", json=create_body)
    assert r.status_code == 200, r.text
    session_id = create_body["session_id"]
    try:
        created = r.json()
        assert created["session_id"] == create_body["session_id"]
        assert created["endpoint_key"]
        assert isinstance(created["features"], dict)

        # navigate: domcontentloaded, screenshot + snapshot
        nav_body = {
            "url": "https://example.com",
            "wait_policy": "domcontentloaded",
            "screenshot": True,
            "snapshot": True,
            "capture_pdf": False,
            "navigation_timeout_ms": 60_000,
        }
        r2 = await browser_client_http.post(f"/browser/api/v1/control/sessions/{session_id}/navigate", json=nav_body)
        assert r2.status_code == 200, r2.text
        nav = r2.json()
        assert nav["status_code"] == 200
        assert "example.com" in (nav["final_url"] or "")
        assert isinstance(nav["response_headers"], dict)
        assert isinstance(nav["screenshot_ref"], str) and nav["screenshot_ref"]
        assert isinstance(nav["snapshot_ref"], str) and nav["snapshot_ref"]
        assert nav["pdf_ref"] is None

        for key, content_type in (("screenshot_ref", "image/png"), ("snapshot_ref", "text/html")):
            record = await FileRecord.get(nav[key])
            assert record is not None and record.file_size > 0 and not record.is_public
            assert record.company_id == actor.company_id
            assert record.content_type == content_type
            data = await download_flow_file(frontend_client_http, actor.headers, record.file_id)
            assert len(data) == record.file_size
            if key == "screenshot_ref":
                assert data.startswith(b"\x89PNG\r\n\x1a\n")
            else:
                assert b"Example Domain" in data

        # Both representations use the same accessibility snapshot.
        endpoint = f"/browser/api/v1/control/sessions/{session_id}/observe"
        full = await browser_client_http.post(endpoint, json={"include_snapshot_refs": True})
        assert full.status_code == 200, full.text
        observation = full.json()
        assert observation["session_id"] == session_id
        assert observation["url"] == nav["final_url"]
        snapshot = observation["snapshot"]
        assert snapshot["schema"] == "browser.control.snapshot.v1"
        assert snapshot["mode"] == "interactive"
        assert snapshot["refs"]
        for ref, node in snapshot["refs"].items():
            assert f"[ref={ref}]" in snapshot["text"]
            assert node["role"] and node["role"] in snapshot["text"]

        compact = await browser_client_http.post(endpoint, json={"include_snapshot_refs": False})
        assert compact.status_code == 200, compact.text
        assert compact.json()["snapshot"] == {k: v for k, v in snapshot.items() if k != "refs"}

        # Произвольный in-process код запрещён
        ra = await browser_client_http.post(
            f"/browser/api/v1/control/sessions/{session_id}/action",
            json={"code": "print(page.url)", "timeout_ms": 30_000},
        )
        assert ra.status_code == 501, ra.text
        detail = ra.json()["error_params"]
        assert detail["code"] == "browser_action_disabled"
    finally:
        rd = await browser_client_http.delete(f"/browser/api/v1/control/sessions/{session_id}")
        assert rd.status_code == 200, rd.text
        assert rd.json()["status"] == "closed"

    # навигация после удаления → 404
    r404 = await browser_client_http.post(
        f"/browser/api/v1/control/sessions/{session_id}/navigate",
        json={"url": "https://example.com"},
    )
    assert r404.status_code == 404


@pytest.mark.e2e
@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.timeout(120, func_only=True)
async def test_control_http_api_validation_page_mode_mismatch(browser_client_http: AsyncClient, unique_id: str) -> None:
    body = {
        "session_id": f"sess-bad-{unique_id}",
        "page_mode": "crawl",
        "context": {
            "page_mode": "interactive",
        },
    }
    r = await browser_client_http.post("/browser/api/v1/control/sessions", json=body)
    assert r.status_code == 422


@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.parametrize("artifact", ["screenshot", "snapshot", "capture_pdf"])
async def test_artifact_requires_company(service_clients: ServiceClients, unique_id: str, artifact: str) -> None:
    async with service_clients.open("browser") as client:
        response = await client.post(
            f"/browser/api/v1/control/sessions/{unique_id}/navigate",
            json={"url": "https://example.com", artifact: True},
        )
        assert response.status_code == 403, response.text
