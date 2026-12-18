"""Чтение DocumentProcessingStatus по уникальному task_id."""

from __future__ import annotations

import pytest

from core.rag.models import DocumentProcessingStatus


@pytest.mark.asyncio
async def test_by_task_id_returns_row_or_none(unique_id: str) -> None:
    document_id = f"doc_{unique_id}"
    task_id = f"task_{unique_id}"
    stored = await DocumentProcessingStatus.upsert_pending(
        document_id,
        task_id,
        f"ns_{unique_id}",
        "status.txt",
    )

    found = await DocumentProcessingStatus.by_task_id(task_id)
    assert found is not None
    assert found.document_id == stored.document_id
    assert await DocumentProcessingStatus.by_task_id(f"missing_{unique_id}") is None
    with pytest.raises(ValueError, match="task_id is required"):
        _ = await DocumentProcessingStatus.by_task_id("")


@pytest.mark.asyncio
async def test_get_many_distinguishes_indexes_of_one_document(unique_id: str) -> None:
    document_id = f"doc_{unique_id}"
    rows = [
        await DocumentProcessingStatus.upsert_pending(
            document_id, f"task_{ns}_{unique_id}", f"ns_{ns}_{unique_id}", "a.txt",
        ) for ns in ("a", "b")
    ]
    keys = [row.document_processing_status_id for row in rows]
    assert len(set(keys)) == 2
    found = await DocumentProcessingStatus.get_many([*keys, keys[0], f"missing_{unique_id}"])
    assert set(found) == set(keys)
    assert [found[key].namespace_id for key in keys] == [row.namespace_id for row in rows]
    assert await DocumentProcessingStatus.get_many([]) == {}
    with pytest.raises(ValueError):
        _ = await DocumentProcessingStatus.get_many([keys[0], ""])


@pytest.mark.asyncio
async def test_by_namespace_and_document_ids_returns_found_rows(unique_id: str) -> None:
    namespace_id = f"ns_{unique_id}"
    other_namespace_id = f"other_{unique_id}"
    first_id = f"doc_a_{unique_id}"
    second_id = f"doc_b_{unique_id}"
    foreign_id = f"doc_c_{unique_id}"
    _ = await DocumentProcessingStatus.upsert_pending(first_id, f"task_a_{unique_id}", namespace_id, "a.txt")
    _ = await DocumentProcessingStatus.upsert_pending(second_id, f"task_b_{unique_id}", namespace_id, "b.txt")
    _ = await DocumentProcessingStatus.upsert_pending(
        foreign_id, f"task_c_{unique_id}", other_namespace_id, "c.txt"
    )

    found = await DocumentProcessingStatus.found_by_namespace_and_document_ids(
        namespace_id,
        [first_id, second_id, foreign_id, f"missing_{unique_id}"],
    )
    assert set(found) == {first_id, second_id}
    assert found[first_id].namespace_id == namespace_id
    assert await DocumentProcessingStatus.found_by_namespace_and_document_ids(namespace_id, []) == {}


@pytest.mark.asyncio
async def test_mark_processing_moves_pending_only(unique_id: str) -> None:
    document_id = f"doc_proc_{unique_id}"
    stored = await DocumentProcessingStatus.upsert_pending(
        document_id,
        f"task_proc_{unique_id}",
        f"ns_{unique_id}",
        "proc.txt",
    )
    assert stored.status == "pending"
    assert await DocumentProcessingStatus.mark_processing(document_id, stored.task_id)
    processing = await DocumentProcessingStatus.by_task_id(stored.task_id)
    assert processing is not None
    assert processing.status == "processing"
    assert await DocumentProcessingStatus.mark_processing(document_id, stored.task_id)
    again = await DocumentProcessingStatus.by_task_id(stored.task_id)
    assert again is not None
    assert again.status == "processing"
    assert not await DocumentProcessingStatus.mark_processing(f"missing_{unique_id}", stored.task_id)


@pytest.mark.asyncio
async def test_only_current_task_can_retry_failed_indexing(unique_id: str) -> None:
    fid, ns, previous, current = (f"{kind}_{unique_id}" for kind in ("doc", "ns", "old", "new"))
    for task_id in (previous, current):
        _ = await DocumentProcessingStatus.upsert_pending(fid, task_id, ns, "terms.txt")
        assert await DocumentProcessingStatus.mark_processing(fid, task_id)
        assert await DocumentProcessingStatus.mark_indexing_failed(fid, "unavailable", task_id=task_id)
    assert not await DocumentProcessingStatus.mark_processing(fid, previous)
    assert await DocumentProcessingStatus.mark_processing(fid, current)
    result = await DocumentProcessingStatus.mark_indexing_completed(fid, 1, task_id=current)
    assert result is not None and result.error_message is None
    assert not await DocumentProcessingStatus.mark_processing(fid, current)
