"""Файлы resolution задачи — снимки FileRef."""

from __future__ import annotations

from core.files.file_ref import FileRef
from core.worktracker.models import WorkItemResolution


def test_resolution_files_are_file_refs() -> None:
    file_ref = FileRef(
        file_id="f1",
        original_name="out.pdf",
        content_type="application/pdf",
        file_size=10,
    )
    resolution = WorkItemResolution.model_validate(
        {
            "text": "ok",
            "files": [file_ref.model_dump(mode="json")],
            "resolved_by": {"actor_kind": "system"},
        }
    )
    assert resolution.files[0].file_id == "f1"
