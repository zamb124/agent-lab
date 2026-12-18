"""Check the common read-only grep contract through the actual Desktop IPC driver."""

import json
from pathlib import Path

import pytest

from apps.frontend.di import FrontendDi
from core.files.operations import GrepFilesArgs, MarkdownSearch
from core.files.selection import FileSelection
from core.types import require_json_object
from tests.core.files.golden.network import untouched_endpoint
from tests.core.files.golden.store import store_golden_file
from tests.ui.desktop import local_wave
from tests.ui.desktop.harness import CoreDriver


@pytest.mark.asyncio
@pytest.mark.timeout(300)
async def test_device_search_matches_selected_files_without_upload(tmp_path: Path, frontend_di: FrontendDi) -> None:
    folder = tmp_path / "workspace"
    folder.mkdir()
    corpus = {
        "terms.txt": "Итого\r\nСрок 10 дней\r\n\r\nСрок 30 дней".encode(),
        "акт.txt": "Поставка\nсрок 2 дня, срок 3 дня\nсрок истёк\n".encode(),
    }
    for name, body in corpus.items():
        _ = (folder / name).write_bytes(body)
    _ = (folder / "private.md").write_text("Срок 77 дней")
    _ = (tmp_path / "outside.txt").write_text("Срок 99 дней")
    local: list[str] = []
    pattern = r"срок [0-9]+"
    async with untouched_endpoint() as host:
        driver = await CoreDriver.start(tmp_path, origin=host)
        try:
            _ = (tmp_path / "credentials.json").write_text(json.dumps({
                "host": host,
                "account": {
                    "api_key": "offline", "company_id": "company", "company_name": "Company",
                    "user_id": "user", "user_name": "User",
                },
            }))
            _ = await driver.call({"op": "set_workspace", "path": str(folder)})
            for task_id, path in [("search", "."), ("outside", "..")]:
                response = require_json_object(await driver.call({
                    "op": "wave", "flow_id": "files", "context_id": "local",
                    "permission_mode": "allow_all", "task_id": task_id,
                    "calls": [local_wave.call(task_id, "local_grep", {
                        "pattern": pattern, "path": path, "case_insensitive": True,
                        "glob_pattern": "*.txt", "context_lines": 0,
                    })],
                }))
                outcome, output = local_wave.single(response["results"])
                if path == ".":
                    assert outcome == "ok", output
                    local = sorted(output.splitlines())
                else:
                    assert outcome != "ok" and "99 дней" not in output
        finally:
            await driver.close()

    inputs = [
        await store_golden_file(frontend_di.files_service, raw=body, original_name=name)
        for name, body in corpus.items()
    ]
    refs: list[FileSelection] = []
    for root in inputs:
        assert root.file_id
        refs.append(FileSelection(file_id=root.file_id, checksum=root.checksum))
    search = MarkdownSearch(GrepFilesArgs(
        refs=refs, pattern=pattern, mode="regex", ignore_case=True,
    ))
    for root, ref in zip(inputs, refs, strict=True):
        await search.scan(root, ref)
    assert search.result.complete and search.result.searched == 2
    remote = sorted(
        f"{hit.original_name}:{hit.line}: {hit.text}" for hit in search.result.matches
    )
    assert local == remote == [
        "terms.txt:2: Срок 10 дней", "terms.txt:4: Срок 30 дней",
        "акт.txt:2: срок 2 дня, срок 3 дня",
    ]
