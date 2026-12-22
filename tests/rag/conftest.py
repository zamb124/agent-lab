"""Shared fixtures for RAG tests."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from fastapi import FastAPI

from apps.rag.di import RagDi
from core.di import require_di


@pytest_asyncio.fixture
async def rag_di(rag_app: FastAPI) -> AsyncIterator[RagDi]:
    """Тот же ``RagDi``, что собирает lifespan ``rag_app``."""
    yield require_di(rag_app, RagDi)


@pytest.fixture
def rag_company_id(unique_id: str) -> str:
    """Изоляция строк vector_documents по company_id в рамках теста."""
    return f"test_co_{unique_id}"


@pytest.fixture
def ns_name(unique_id: str) -> str:
    """Уникальное имя namespace для каждого теста."""
    return f"test_ns_{unique_id}"


@pytest.fixture
def ns_name_2(ns_name: str) -> str:
    return f"{ns_name}_2"
