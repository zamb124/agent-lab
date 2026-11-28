"""Живые тесты curated-примеров библиотеки «Примеры» на всех пяти языках.

Каждый пример, который пользователь вставляет в code-ноду одним кликом, обязан
исполняться на реальном runner без правок — иначе библиотека врёт. Прогон
полного цикла через тот же endpoint, что дергает UI («Проверка» в workbench):
REST templates → код примера → /flows/api/v1/code/execute → реальный runner
языка → живые capability (http через SSRF-gateway, files в реальное хранилище,
text через mock-провайдер LLM тестового контура).

http-post-json целится в testing-only echo endpoint capability-gateway:
внешний интернет в тестах недоступен, SSRF пропускает только origin gateway —
echo единственный POST-positive target (см. apps/capability_gateway/api/v1/
capabilities.py::post_testing_echo). Это одновременно проверяет контракт
входов: args.url подменяет дефолтный адрес примера.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import cast

import pytest
from httpx2 import AsyncClient

from apps.flows.src.models.code_api import TemplatesResponse
from core.capabilities import CapabilityLanguage
from core.docs.models import CodeTemplate
from core.types import JsonObject, require_json_object

pytestmark = pytest.mark.timeout(240)

LANGUAGES: list[CapabilityLanguage] = ["python", "javascript", "typescript", "go", "csharp"]

CURATED_EXAMPLE_IDS = (
    "http-post-json",
    "files-create-report",
    "state-accumulate",
    "text-format-markdown",
    "rag-knowledge-pipeline",
    "files-read-attached",
    "llm-complete",
    "text-summarize",
    "channel-notify-user",
)


async def _fetch_template(
    flows_client_http: AsyncClient,
    auth_headers: Mapping[str, str],
    language: CapabilityLanguage,
    example_id: str,
) -> CodeTemplate:
    response = await flows_client_http.get(
        "/flows/api/v1/code/templates",
        headers=dict(auth_headers),
        params={"language": language},
        timeout=30,
    )
    _ = response.raise_for_status()
    payload = TemplatesResponse.model_validate(response.json())
    full_id = f"{language}-{example_id}"
    for template in payload.templates:
        if template.id == full_id:
            return template
    available = [template.id for template in payload.templates]
    raise AssertionError(
        f"{language}: пример {full_id} не отдан endpoint'ом — доступные: {available}"
    )


async def _execute_example(
    flows_client_http: AsyncClient,
    auth_headers: Mapping[str, str],
    template: CodeTemplate,
    *,
    args: dict[str, object] | None = None,
    state: dict[str, object] | None = None,
) -> JsonObject:
    response = await flows_client_http.post(
        "/flows/api/v1/code/execute",
        json={
            "node_type": "code",
            "node_config": {
                "node_type": "code",
                "language": template.language,
                "code": template.code,
                "parameters_schema": template.parameters_schema or {},
            },
            "args": args or {},
            "state": state or {},
        },
        headers=dict(auth_headers),
        timeout=200.0,
    )
    _ = response.raise_for_status()
    body = cast(dict[str, object], response.json())
    assert body["success"] is True, (
        f"{template.id}: пример не исполнился — {str(body.get('error'))[:400]}"
    )
    return require_json_object(body.get("output_state"), "output_state")


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_curated_examples_served_with_schemas(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """REST отдаёт все curated-примеры языка с нетривиальным кодом и parameters_schema."""
    for example_id in CURATED_EXAMPLE_IDS:
        template = await _fetch_template(flows_client_http, auth_headers_system, language, example_id)
        assert template.category != "starter", template.id
        assert template.parameters_schema is not None, template.id
        assert len(template.code) > 150, f"{template.id}: пример тривиален"
        assert template.name.strip(), template.id
        assert template.description.strip(), template.id


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_http_post_json_example_executes(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """HTTP POST пример: JSON-тело уходит в echo gateway и возвращается разобранным."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "http-post-json"
    )
    echo_url = f"{sandbox_services['capability_gateway']}/capability-gateway/api/v1/capabilities/echo"
    output_state = await _execute_example(
        flows_client_http,
        auth_headers_system,
        template,
        args={"url": echo_url, "query": "echo-probe"},
    )
    assert output_state.get("last_post_url") == echo_url, (
        f"{language}: state.last_post_url не записан — {str(output_state)[:300]}"
    )
    # return dict ноды мержится в state напрямую (output_mapping по умолчанию):
    # разобранное echo-тело {"method": "POST", "echo": <наш payload>} ложится ключами.
    echo = require_json_object(output_state.get("echo"), "output_state.echo")
    assert echo.get("query") == "echo-probe", (
        f"{language}: echo не вернул отправленный JSON — {str(output_state)[:300]}"
    )
    assert echo.get("source") == "flow", (
        f"{language}: payload примера не дошёл целиком — {str(echo)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_files_create_report_example_executes(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Файловый пример: markdown-отчёт реально создаётся в хранилище, file_id в state."""
    _ = sandbox_services
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "files-create-report"
    )
    output_state = await _execute_example(
        flows_client_http,
        auth_headers_system,
        template,
        args={"title": "Отчёт из живого теста"},
    )
    file_id = output_state.get("report_file_id")
    assert isinstance(file_id, str) and file_id.strip(), (
        f"{language}: state.report_file_id не записан — {str(output_state)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_state_accumulate_example_executes(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """State-пример: элемент дописывается в существующий список, порядок сохраняется."""
    _ = sandbox_services
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "state-accumulate"
    )
    output_state = await _execute_example(
        flows_client_http,
        auth_headers_system,
        template,
        args={"item": "второй"},
        state={"items": ["первый"]},
    )
    items = output_state.get("items")
    assert items == ["первый", "второй"], (
        f"{language}: state.items не накоплен — {str(output_state)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_text_format_markdown_example_executes(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """LLM-пример: text.format_markdown возвращает непустой markdown через mock-провайдер."""
    _ = sandbox_services
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "text-format-markdown"
    )
    output_state = await _execute_example(
        flows_client_http,
        auth_headers_system,
        template,
        args={"text": "первая задача\nвторая задача"},
    )
    markdown = output_state.get("formatted_markdown")
    assert isinstance(markdown, str) and markdown.strip(), (
        f"{language}: state.formatted_markdown пуст — {str(output_state)[:300]}"
    )
@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_rag_pipeline_example_executes(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    unique_id: str,
    language: CapabilityLanguage,
) -> None:
    """RAG-пример: namespace создаётся, текст индексируется, поиск отвечает без ошибки."""
    _ = sandbox_services
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "rag-knowledge-pipeline"
    )
    namespace = f"ex_{unique_id}_{language}".replace("-", "_")[:40]
    output_state = await _execute_example(
        flows_client_http,
        auth_headers_system,
        template,
        args={
            "namespace": namespace,
            "text": "Платформа индексирует документы и ищет по смыслу фрагменты.",
            "query": "что индексирует платформа",
        },
    )
    assert output_state.get("namespace") == namespace, (
        f"{language}: namespace не совпал — {str(output_state)[:300]}"
    )
    assert output_state.get("ingest_status") == "completed", (
        f"{language}: ingest не завершён — {str(output_state)[:300]}"
    )
    assert output_state.get("rag_document_id"), f"{language}: нет document_id"
    assert output_state.get("search") is not None, f"{language}: search не вернулся"


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_files_read_chain_example_executes(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    unique_id: str,
    language: CapabilityLanguage,
) -> None:
    """Цепочка двух примеров через state: create-report создаёт файл, read-attached читает его.

    Это доказательство межнодового контракта state.files — ключевого паттерна платформы:
    файл, созданный одной нодой, читается следующей без единой строчки клея.
    """
    _ = sandbox_services
    create_template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "files-create-report"
    )
    created_state = await _execute_example(
        flows_client_http,
        auth_headers_system,
        create_template,
        args={"title": f"chain-{unique_id}"},
    )
    file_id = created_state.get("report_file_id")
    assert isinstance(file_id, str) and file_id.strip()

    read_template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "files-read-attached"
    )
    output_state = await _execute_example(
        flows_client_http,
        auth_headers_system,
        read_template,
        state={
            "files": [
                {
                    "file_id": file_id,
                    "original_name": "report.md",
                    "content_type": "text/markdown",
                    "file_size": 0,
                }
            ]
        },
    )
    assert output_state.get("count") == 1, (
        f"{language}: файл не прочитан — {str(output_state)[:300]}"
    )
    texts = output_state.get("file_texts")
    assert isinstance(texts, list) and texts, f"{language}: file_texts пуст"
    assert f"chain-{unique_id}" in str(texts[0]), (
        f"{language}: содержимое отчёта не совпало — {str(texts)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_llm_complete_example_executes(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """LLM-пример: llm.complete возвращает непустой ответ модели через mock-провайдер."""
    _ = sandbox_services
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "llm-complete"
    )
    output_state = await _execute_example(
        flows_client_http,
        auth_headers_system,
        template,
        args={"prompt": "Кратко объясни, что такое очередь сообщений"},
    )
    answer = output_state.get("answer")
    assert isinstance(answer, str) and answer.strip(), (
        f"{language}: state.answer пуст — {str(output_state)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_text_summarize_example_executes(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """LLM-пример: summarize возвращает непустую выжимку через mock-провайдер."""
    _ = sandbox_services
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "text-summarize"
    )
    output_state = await _execute_example(
        flows_client_http,
        auth_headers_system,
        template,
        args={"text": "Длинный текст " * 40},
    )
    summary = output_state.get("summary")
    assert isinstance(summary, str) and summary.strip(), (
        f"{language}: state.summary пуст — {str(output_state)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_channel_notify_example_executes(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Channel-пример: сообщение ставится в очередь канала, state.notified выставляется."""
    _ = sandbox_services
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "channel-notify-user"
    )
    output_state = await _execute_example(
        flows_client_http,
        auth_headers_system,
        template,
        args={"text": "обработка завершена"},
    )
    assert output_state.get("notified") is True, (
        f"{language}: state.notified не выставлен — {str(output_state)[:300]}"
    )
    assert output_state.get("queued") is True, (
        f"{language}: сообщение не встало в очередь — {str(output_state)[:300]}"
    )
