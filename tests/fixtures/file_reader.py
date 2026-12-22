"""Фикстуры FileReader для Files, RAG, Flows и capabilities.

TextTransformService для vision/summarize.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest_asyncio

from apps.flows.di import FlowsDi
from core.files.reader import FileReader
from core.text_transforms import TextTransformService


@pytest_asyncio.fixture(scope="session")
async def file_reader_billing_service(
    setup_database_before_tests: None, di: FlowsDi
) -> AsyncIterator[None]:
    """Конфигурирует FileReader.configure_text_transform для vision/summarize тестов.

    Применяется явно через @pytest.mark.usefixtures("file_reader_billing_service").
    """
    _ = setup_database_before_tests
    FileReader.configure_text_transform(TextTransformService(di.llm_runtime))
    yield
