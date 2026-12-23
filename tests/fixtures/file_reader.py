"""Read real corpus files through the registered Flows tool and Office lifecycle."""

from typing import Protocol

import pytest
from fastapi import FastAPI

from apps.flows.tools.files.files import read_file
from apps.frontend.di import FrontendDi
from core.files.reader.models import FileExtract, FileResult, ReadFileEnvelope
from core.types import JsonValue, require_json_object
from tests.core.files.corpus.helpers import require_heic_entry_supported
from tests.core.files.corpus.manifest import POSITIVE
from tests.core.files.corpus.models import CorpusFile
from tests.core.files.corpus.read_helpers import (
    MockLlmQueue,
    read_corpus_extract,
    store_corpus_in_files_service,
)
from tests.fixtures.s3 import require_s3_configured
from tests.fixtures.sandbox import BuiltinTool
from tests.fixtures.shared_setup import SharedFixture, SharedSetup
from tests.flows.fixtures.state import workflow_state


def _example(source: str | CorpusFile) -> CorpusFile:
    return source if isinstance(source, CorpusFile) else next(e for e in POSITIVE if e.relative_path == source)


class CorpusReader(Protocol):
    async def __call__(self, source: str | CorpusFile) -> tuple[CorpusFile, FileExtract]: ...


@pytest.fixture
def corpus_reader(
    office_app: FastAPI, shared_setup: SharedSetup, unique_id: str, mock_llm_with_queue: MockLlmQueue,
) -> CorpusReader:
    """Publish the full OCR result once. Every consumer receives its own model."""
    _ = office_app

    async def read(source: str | CorpusFile) -> tuple[CorpusFile, FileExtract]:
        entry = _example(source)
        if entry.skip_reason:
            pytest.skip(entry.skip_reason)
        require_heic_entry_supported(entry.relative_path)

        async def extract() -> FileExtract:
            return await read_corpus_extract(entry, unique_id=unique_id, mock_llm_with_queue=mock_llm_with_queue)

        if not entry.share_extract:
            return entry, await extract()

        async def publish() -> str:
            return (await extract()).model_dump_json()

        data = await shared_setup.catalog(SharedFixture.corpus_reader, publish, entry=entry)
        return entry, FileExtract.model_validate_json(data, strict=True)

    return read


class ReadCorpusFile(Protocol):
    async def __call__(self, source: str | CorpusFile, **options: JsonValue) -> FileResult: ...


@pytest.fixture
def read_corpus_file(
    office_app: FastAPI, frontend_di: FrontendDi, builtin_tool: BuiltinTool, signed_tool_actor: str,
) -> ReadCorpusFile:
    _ = office_app
    require_s3_configured()
    tool = builtin_tool(read_file.name)

    async def read(source: str | CorpusFile, **options: JsonValue) -> FileResult:
        entry = _example(source)
        ref = await store_corpus_in_files_service(frontend_di, entry)
        state = workflow_state(flow_id="files_read_e2e_flow", user_id=signed_tool_actor, files=[ref])
        raw = await tool.run({**options, "names": [ref.original_name]}, state)
        envelope = ReadFileEnvelope.model_validate(require_json_object(raw, "read_file"))
        result, = envelope.files
        assert envelope.success and result.success, result.error
        assert ref.file_id and result.file_id == ref.file_id
        return result

    return read
