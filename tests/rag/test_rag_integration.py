"""
End-to-end интеграционные тесты RAG Service.

Тестирует полные сценарии использования RAG:
- Создание namespace, загрузка документов, поиск, удаление
- Переключение провайдеров
- Изоляция данных между провайдерами
"""


import pytest

from tests.rag.helpers import upload_rag_document_bytes, wait_rag_document_status


@pytest.mark.asyncio
@pytest.mark.real_taskiq
async def test_full_rag_workflow(
    frontend_client,
    rag_client,
    unique_namespace_name,
    auth_headers_system,
):
    """
    Полный цикл RAG: создать namespace, загрузить документ, найти, удалить.

    Тестирует все основные операции RAG Service end-to-end.
    """
    # 1. Создать namespace
    ns_response = await rag_client.post(
        "/rag/api/v1/namespaces",
        json={"name": unique_namespace_name, "description": "E2E test"},
        headers=auth_headers_system
    )
    assert ns_response.status_code == 201  # Created
    namespace_id = ns_response.json()["name"]

    # 2. Загрузить документ
    content = b"""
    FastAPI is a modern web framework for building APIs with Python.
    It is based on standard Python type hints and uses Pydantic for validation.
    FastAPI is very fast and easy to use.
    """
    doc_response = await upload_rag_document_bytes(
        rag_client,
        auth_headers_system,
        namespace_id=namespace_id,
        filename="fastapi.txt",
        content=content.strip(),
        content_type="text/plain",
    )
    document_id = doc_response["document_id"]

    status_data = await wait_rag_document_status(
        rag_client,
        namespace_id,
        document_id,
        auth_headers_system,
    )
    assert status_data["status"] == "completed"

    # 3. Проверить что документ в списке
    list_response = await rag_client.get(
        f"/rag/api/v1/namespaces/{namespace_id}/documents",
        headers=auth_headers_system
    )
    assert list_response.status_code == 200
    documents = list_response.json()["items"]
    assert len(documents) > 0
    assert any(d["document_id"] == document_id for d in documents)

    # 4. Поиск
    search_response = await rag_client.post(
        f"/rag/api/v1/namespaces/{namespace_id}/search",
        json={"query": "What is FastAPI?", "limit": 3},
        headers=auth_headers_system
    )
    assert search_response.status_code == 200
    results = search_response.json()["results"]

    assert len(results) > 0
    assert "FastAPI" in results[0]["content"]

    # 5. Удалить namespace (каскадно удалит все документы)
    delete_ns_response = await rag_client.delete(
        f"/rag/api/v1/namespaces/{namespace_id}",
        headers=auth_headers_system
    )
    assert delete_ns_response.status_code == 200


@pytest.mark.asyncio
async def test_multiple_namespaces_isolation(
    frontend_client,
    rag_client,
    unique_id,
    auth_headers_system,
):
    """
    Создание нескольких namespaces и проверка изоляции данных.

    Документы в одном namespace не видны в другом.
    """
    # Создаем два namespace
    ns1_name = f"test_ns1_{unique_id}"
    ns2_name = f"test_ns2_{unique_id}"

    ns1_response = await rag_client.post(
        "/rag/api/v1/namespaces",
        json={"name": ns1_name},
        headers=auth_headers_system
    )
    ns1_id = ns1_response.json()["name"]

    ns2_response = await rag_client.post(
        "/rag/api/v1/namespaces",
            json={"name": ns2_name},
        headers=auth_headers_system
    )
    ns2_id = ns2_response.json()["name"]

    # Загружаем документ только в первый namespace
    await upload_rag_document_bytes(
        rag_client,
        auth_headers_system,
        namespace_id=ns1_id,
        filename="doc1.txt",
        content=b"Content in namespace 1",
        content_type="text/plain",
    )

    # Проверяем что документ есть в ns1
    list1_response = await rag_client.get(
        f"/rag/api/v1/namespaces/{ns1_id}/documents",
        headers=auth_headers_system
    )
    assert len(list1_response.json()["items"]) > 0

    # Проверяем что документа нет в ns2
    list2_response = await rag_client.get(
        f"/rag/api/v1/namespaces/{ns2_id}/documents",
        headers=auth_headers_system
    )
    assert len(list2_response.json()["items"]) == 0


@pytest.mark.asyncio
@pytest.mark.real_taskiq
async def test_large_document_processing(
    frontend_client,
    rag_client,
    unique_namespace_name,
    auth_headers_system,
):
    """
    Загрузка и поиск в большом документе.

    Проверяет что RAG корректно разбивает документ на chunks.
    """
    # Создаем namespace
    ns_response = await rag_client.post(
        "/rag/api/v1/namespaces",
        json={"name": unique_namespace_name},
        headers=auth_headers_system
    )
    namespace_id = ns_response.json()["name"]

    # Создаем большой документ
    large_content = b"""
    Python is a high-level programming language. It was created by Guido van Rossum.
    Python supports multiple programming paradigms including object-oriented and functional.
    The language has a comprehensive standard library.

    FastAPI is a modern web framework for Python. It is designed for building APIs quickly.
    FastAPI uses type hints for validation. It has automatic API documentation.
    The framework is built on Starlette and Pydantic.

    Machine learning is a subset of artificial intelligence. It focuses on learning from data.
    Python is widely used for machine learning. Popular libraries include TensorFlow and PyTorch.
    Scikit-learn is another important library for ML in Python.
    """

    doc_response = await upload_rag_document_bytes(
        rag_client,
        auth_headers_system,
        namespace_id=namespace_id,
        filename="large_doc.txt",
        content=large_content.strip(),
        content_type="text/plain",
    )
    document_id = doc_response["document_id"]

    await wait_rag_document_status(rag_client, namespace_id, document_id, auth_headers_system)

    # Поиск по разным частям документа
    queries = [
        "Who created Python?",
        "What is FastAPI?",
        "Machine learning libraries"
    ]

    for query in queries:
        search_response = await rag_client.post(
            f"/rag/api/v1/namespaces/{namespace_id}/search",
            json={"query": query, "limit": 3},
            headers=auth_headers_system
        )
        assert search_response.status_code == 200
        results = search_response.json()["results"]
        assert len(results) > 0


@pytest.mark.asyncio
async def test_concurrent_operations(rag_client, unique_id, auth_headers_system):
    """
    Параллельные операции с разными namespaces.

    Проверяет что операции не конфликтуют между собой.
    """
    import asyncio

    # Создаем несколько namespaces параллельно
    async def create_namespace(name):
        response = await rag_client.post(
            "/rag/api/v1/namespaces",
            json={"name": name},
            headers=auth_headers_system
        )
        return response.json()

    names = [f"test_concurrent_{unique_id}_{i}" for i in range(3)]
    results = await asyncio.gather(*[create_namespace(name) for name in names])

    assert len(results) == 3
    assert all("name" in r for r in results)

    found: set[str] = set()
    offset = 0
    while True:
        list_response = await rag_client.get(
            "/rag/api/v1/namespaces",
            headers=auth_headers_system,
            params={"limit": 200, "offset": offset},
        )
        assert list_response.status_code == 200, list_response.text
        page = list_response.json()
        items = page["items"]
        if not isinstance(items, list):
            raise AssertionError("namespaces items must be a list")
        for item in items:
            item_name = item["name"]
            if isinstance(item_name, str):
                found.add(item_name)
        total = page["total"]
        if not isinstance(total, int):
            raise AssertionError("namespaces total must be an int")
        offset += len(items)
        if len(items) == 0 or offset >= total:
            break

    for name in names:
        assert name in found


@pytest.mark.asyncio
async def test_error_recovery(
    frontend_client,
    rag_client,
    unique_namespace_name,
    auth_headers_system,
):
    """
    Тест восстановления после ошибок.

    Проверяет что система корректно обрабатывает ошибки.
    """
    # Создаем namespace
    ns_response = await rag_client.post(
        "/rag/api/v1/namespaces",
            json={"name": unique_namespace_name},
        headers=auth_headers_system
    )
    namespace_id = ns_response.json()["name"]

    # Пытаемся удалить несуществующий документ
    delete_response = await rag_client.delete(
        f"/rag/api/v1/namespaces/{namespace_id}/documents/nonexistent",
        headers=auth_headers_system
    )
    assert delete_response.status_code == 404

    # Проверяем что namespace все еще работает
    upload_response = await upload_rag_document_bytes(
        rag_client,
        auth_headers_system,
        namespace_id=namespace_id,
        filename="test.txt",
        content=b"Test content",
        content_type="text/plain",
    )
    assert upload_response["status"] == "pending"

    # Cleanup
    await rag_client.delete(f"/rag/api/v1/namespaces/{namespace_id}", headers=auth_headers_system)


