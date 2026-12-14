"""S13. Две редакции регламента, экспорт на Desktop и четыре прогона в Evaluation Lab."""

import asyncio
from pathlib import Path

import pytest
from docx import Document
from playwright.async_api import Page, expect

from apps.flows.src.models.evaluation_lab import (
    EvaluationCaseImportResult,
    EvaluationRunState,
    EvaluationRunWithCases,
    EvaluationSuite,
)
from tests.ui.desktop.native_chat import FIND, open_native_chat
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_delete_flow,
    flows_chat_send_message,
    flows_chat_wait_ready,
    flows_doc_flow_id,
    flows_open_chat_page,
)
from tests.ui.harness import AppUI

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.e2e,
    pytest.mark.no_test_doubles,
    pytest.mark.no_service_client_patch,
    pytest.mark.real_taskiq,
    pytest.mark.timeout(180),
]


async def export_cases(page: Page, origin: str, flow_id: str, tmp_path: Path, port: int, context: str) -> str:
    app = await open_native_chat(origin, page, flow_id, tmp_path, port)
    try:
        async with asyncio.timeout(70):
            while not await app.driver.execute(FIND + """
                const button = find(document,'button[data-action="resume-session"]:enabled');
                if (!button) return false;
                button.click();
                return true;
            """):
                await asyncio.sleep(.25)
            while not await app.driver.execute(FIND + """
                if (find(document,'platform-flow-ui')?.getAttribute('context-id') !== arguments[0]) return false;
                const last = find(document,'.task-feed')?.querySelector('article.task:last-of-type');
                const update = last?.querySelector('button[data-action="export_cases"]:enabled');
                if (!update) return false;
                update.click();
                return true;
            """, [context]):
                await asyncio.sleep(.25)
            while True:
                result = await app.driver.execute(FIND + """
                    const last = find(document,'.task-feed')?.querySelector('article.task:last-of-type');
                    if (!last?.textContent.includes('Четыре примера')) return null;
                    return last.querySelector('a.fu-file')?.dataset.fileId;
                """)
                if isinstance(result, str) and result:
                    return result
                await asyncio.sleep(.25)
    finally:
        _ = (tmp_path / "regression-desktop.png").write_bytes(await app.driver.screenshot())
        await app.close()


async def evaluate_versions(page: Page, root: str, flow_id: str, csv: str) -> None:
    created = await page.request.post(f"{root}/suites", data={"flow_id": flow_id, "name": flow_id})
    assert created.ok, created.status
    suite = EvaluationSuite.model_validate_json(await created.body())
    imported = await page.request.post(
        f"{root}/suites/{suite.suite_id}/cases/import", data={"format": "csv", "content": csv},
    )
    assert imported.ok, imported.status
    cases = EvaluationCaseImportResult.model_validate_json(await imported.body()).cases
    assert len(cases) == 4
    for label, expected in (("Прежняя", EvaluationRunState.FAILED), ("Новая", EvaluationRunState.PASSED)):
        ids = [case.case_id for case in cases if case.name.startswith(label)]
        assert len(set(ids)) == 2
        response = await page.request.post(f"{root}/runs", data={
            "suite_id": suite.suite_id,
            "branch_id": "default",
            "scope": {"type": "cases", "case_ids": ids},
        })
        assert response.ok, response.status
        snapshot = EvaluationRunWithCases.model_validate_json(await response.body())
        async with asyncio.timeout(60):
            while snapshot.run.state in (EvaluationRunState.QUEUED, EvaluationRunState.RUNNING):
                await asyncio.sleep(.4)
                current = await page.request.get(f"{root}/runs/{snapshot.run.run_id}")
                assert current.ok, current.status
                snapshot = EvaluationRunWithCases.model_validate_json(await current.body())
        assert snapshot.run.state == expected, snapshot.run.state
        assert len(snapshot.case_runs) == 2
        assert {row.case_id for row in snapshot.case_runs} == set(ids)
        assert all(row.state.value == expected.value and row.turns_count == 1 for row in snapshot.case_runs)


@pytest.mark.usefixtures("sandbox_services", "taskiq_worker", "office_service", "native_window_slot")
async def test_source_regression(
    flows_ui: AppUI, frontend_ui: AppUI, ui_page_system: Page, unique_id: str,
    auth_token_system: str, tmp_path: Path, unused_tcp_port: int,
) -> None:
    page = ui_page_system
    flow_id = flows_doc_flow_id("regression", unique_id)
    root = f"{flows_ui.origin}/flows/api/v1"
    installed = await page.request.post(
        f"{root}/flows/{flow_id}/reload-from-bundle",
        data={"bundle_id": "source_regression", "name": flow_id},
    )
    assert installed.ok, installed.status
    try:
        await flows_open_chat_page(page, flows_ui, flow_id)
        await flows_chat_wait_ready(page)
        last = page.locator(".task-feed article.task").last
        for days, prompt in ((14, "срок возврата\nсо дня покупки\n30 дней"), (30, "Сравнить")):
            path = tmp_path / f"Правила-{days}.docx"
            doc = Document()
            _ = doc.add_heading("Регламент магазина", level=1)
            _ = doc.add_paragraph(f"Пункт 3. Срок возврата товара — {days} дней со дня покупки.")
            doc.save(str(path))
            await page.locator("flow-ui-conversation input[type=file]").set_input_files(path)
            await flows_chat_send_message(page, prompt)
            await expect(last).to_contain_text(f"{days} дней со дня покупки", timeout=25_000)
        await expect(last).to_contain_text("Расхождение / Расхождение")
        await expect(last).to_contain_text("Совпало / Совпало")
        context = await page.locator("flows-chat-page platform-flow-ui").get_attribute("context-id")
        assert context
        fid = await export_cases(page, frontend_ui.origin, flow_id, tmp_path, unused_tcp_port, context)
        download = await page.request.get(f"{root}/files/download/{fid}")
        assert download.ok, download.status
        await evaluate_versions(page, f"{root}/evaluation", flow_id, (await download.body()).decode("utf-8-sig"))
    finally:
        _ = await page.screenshot(path=tmp_path / "regression-web.png")
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)
