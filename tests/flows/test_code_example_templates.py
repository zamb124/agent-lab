"""Живые тесты curated-примеров библиотеки «Примеры» на всех пяти языках.

Каждый пример, который пользователь вставляет в code-ноду одним кликом, обязан
исполняться на реальном runner без правок — иначе библиотека врёт. Прогон
полного цикла через тот же endpoint, что дергает UI («Проверка» в workbench):
REST templates → код примера → /flows/api/v1/code/execute → реальный runner
языка → живые capability (http через SSRF-gateway, files в реальное хранилище,
text через mock-провайдер LLM тестового контура).

http-post-json целится в testing-only echo endpoint capability-gateway:
внешний интернет в тестах недоступен, SSRF пропускает только origin gateway —
echo единственный POST-positive target (см. apps/sandbox/api/v1/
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
from core.types import JsonObject, require_json_array, require_json_object

pytestmark = pytest.mark.timeout(240)

LANGUAGES: list[CapabilityLanguage] = ["python", "javascript", "typescript", "go", "csharp"]

CURATED_EXAMPLE_IDS = (
    "channel-notify-user",
    "crm-create-contact",
    "csv-sales-etl",
    "data-compare-periods",
    "data-csv-write",
    "data-dedupe-merge",
    "data-diff-compare",
    "data-flatten",
    "data-group-aggregate",
    "data-histogram",
    "data-jsonl-parse",
    "data-markdown-report",
    "data-moving-average",
    "data-normalize-input",
    "data-pivot-table",
    "data-resilient-pipeline",
    "data-schema-infer",
    "data-stats-percentiles",
    "data-time-buckets",
    "data-top-n-pareto",
    "data-unflatten-rows",
    "data-validate-order",
    "files-create-report",
    "files-grep-search",
    "files-list-inventory",
    "files-read-attached",
    "files-roundtrip",
    "files-template-fill",
    "http-pagination",
    "http-parallel-batch",
    "http-post-json",
    "http-retry-backoff",
    "json-transform-nested",
    "llm-classify",
    "llm-complete",
    "llm-extract-json",
    "rag-knowledge-pipeline",
    "state-accumulate",
    "sync-digest",
    "tables-crud-full",
    "tables-schema-discovery",
    "tables-sql-join",
    "tables-sql-report",
    "text-chunk-overlap",
    "text-format-markdown",
    "text-regex-extract",
    "text-summarize",
    "text-template-render",
    "wiki-publish-report",
    "worktracker-create-task",
)


def _number(value: object) -> float:
    assert isinstance(value, int | float | str) and not isinstance(value, bool), value
    return float(value)


async def _templates(
    flows_client_http: AsyncClient,
    auth_headers: Mapping[str, str],
    language: CapabilityLanguage,
) -> list[CodeTemplate]:
    response = await flows_client_http.get(
        "/flows/api/v1/code/templates",
        headers=dict(auth_headers),
        params={"language": language},
        timeout=30,
    )
    _ = response.raise_for_status()
    return TemplatesResponse.model_validate(response.json()).templates


async def _fetch_template(
    flows_client_http: AsyncClient,
    auth_headers: Mapping[str, str],
    language: CapabilityLanguage,
    example_id: str,
) -> CodeTemplate:
    templates = await _templates(flows_client_http, auth_headers, language)
    full_id = f"{language}-{example_id}"
    for template in templates:
        if template.id == full_id:
            return template
    available = [template.id for template in templates]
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
    templates = await _templates(flows_client_http, auth_headers_system, language)
    by_id = {template.id: template for template in templates}
    assert len(by_id) == len(templates)
    for example_id in CURATED_EXAMPLE_IDS:
        template = by_id[f"{language}-{example_id}"]
        assert template.language == language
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
    echo_url = f"{sandbox_services['sandbox']}/sandbox/api/v1/capabilities/echo"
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


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_tables_sql_report_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Tables-пример: DataTable создаётся, строки вставляются, SQL-агрегация возвращает revenue."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "tables-sql-report"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    # return dict ноды — результат tables.query — мержится в state напрямую.
    assert output_state.get("row_count") == 2, (
        f"{language}: ожидались 2 агрегированные строки — {str(output_state)[:400]}"
    )
    rows = output_state.get("rows")
    assert isinstance(rows, list) and len(rows) == 2, (
        f"{language}: rows не список из 2 — {str(rows)[:300]}"
    )
    first = rows[0]
    assert isinstance(first, list) and first[0] == "Pro", (
        f"{language}: первая строка агрегации должна быть Pro (revenue 9950) — {str(first)[:200]}"
    )
    revenue = first[1]
    assert isinstance(revenue, (int, float)) and abs(float(revenue) - 9950.0) < 0.01, (
        f"{language}: revenue Pro != 9950 — {str(revenue)[:100]}"
    )
    assert output_state.get("sales_table_file_id"), (
        f"{language}: file_id таблицы не сохранён в state — {str(output_state)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_data_validate_order_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Validate-пример: валидный заказ считает total, невалидный возвращает ошибку без падения."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "data-validate-order"
    )
    valid_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert valid_state.get("valid") is True, (
        f"{language}: демо-заказ должен быть валиден — {str(valid_state)[:400]}"
    )
    total = valid_state.get("total")
    assert isinstance(total, (int, float)) and abs(_number(total) - 10970.0) < 0.01, (
        f"{language}: total != 10970 — {str(total)[:100]}"
    )
    assert valid_state.get("positions") == 2, (
        f"{language}: positions != 2 — {str(valid_state)[:300]}"
    )

    invalid_state = await _execute_example(
        flows_client_http,
        auth_headers_system,
        template,
        args={"order": {"customer": "", "items": []}},
    )
    assert invalid_state.get("valid") is False, (
        f"{language}: пустой заказ обязан быть невалиден — {str(invalid_state)[:400]}"
    )
    assert invalid_state.get("first_error") or invalid_state.get("error_count"), (
        f"{language}: нет структурированной ошибки — {str(invalid_state)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_csv_sales_etl_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """CSV-пример: демо-набор агрегируется по категориям, markdown-отчёт создаётся в файлах."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "csv-sales-etl"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("rows") == 4, (
        f"{language}: ожидались 4 строки csv — {str(output_state)[:400]}"
    )
    ranking = output_state.get("ranking")
    assert isinstance(ranking, list) and len(ranking) == 2, (
        f"{language}: ranking не список из 2 категорий — {str(ranking)[:300]}"
    )
    first = require_json_object(ranking[0], "ranking[0]")
    assert first.get("category") == "veg" and first.get("qty") == 9, (
        f"{language}: первая категория должна быть veg=9 — {str(first)[:200]}"
    )
    second = require_json_object(ranking[1], "ranking[1]")
    assert second.get("category") == "fruit" and second.get("qty") == 5, (
        f"{language}: вторая категория должна быть fruit=5 — {str(second)[:200]}"
    )
    assert output_state.get("report_file_id"), (
        f"{language}: report_file_id не записан — {str(output_state)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_http_pagination_example_executes(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Pagination-пример: обходит 3 страницы testing-endpoint и собирает все 7 элементов."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "http-pagination"
    )
    paginated_url = f"{sandbox_services['sandbox']}/sandbox/api/v1/capabilities/testing-paginated"
    output_state = await _execute_example(
        flows_client_http,
        auth_headers_system,
        template,
        args={"url": paginated_url},
    )
    assert output_state.get("count") == 7, (
        f"{language}: должно собраться 7 элементов со всех страниц — {str(output_state)[:400]}"
    )
    assert output_state.get("pages") == 3, (
        f"{language}: 7 элементов по 3 на страницу — 3 страницы — {str(output_state)[:300]}"
    )
    assert output_state.get("items_collected") == 7, (
        f"{language}: state.items_collected не записан — {str(output_state)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_http_retry_backoff_example_executes(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Retry-пример: flaky-endpoint падает на попытках 1-2, успех ровно на 3-й."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "http-retry-backoff"
    )
    flaky_url = f"{sandbox_services['sandbox']}/sandbox/api/v1/capabilities/testing-flaky"
    output_state = await _execute_example(
        flows_client_http,
        auth_headers_system,
        template,
        args={"url": flaky_url},
    )
    assert output_state.get("attempts") == 3, (
        f"{language}: успех должен быть ровно на 3-й попытке — {str(output_state)[:400]}"
    )
    data = require_json_object(output_state.get("data"), "output_state.data")
    assert data.get("ok") is True, (
        f"{language}: flaky-endpoint не вернул ok — {str(data)[:200]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_data_group_aggregate_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Группировка: демо-продажи агрегируются по регионам — msk лидирует (320 за 2 сделки)."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "data-group-aggregate"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("groups") == 3, (
        f"{language}: ожидались 3 группы — {str(output_state)[:400]}"
    )
    ranking = output_state.get("ranking")
    assert isinstance(ranking, list) and len(ranking) == 3, (
        f"{language}: ranking не список из 3 — {str(ranking)[:300]}"
    )
    first = require_json_object(ranking[0], "ranking[0]")
    assert first.get("region") == "msk", (
        f"{language}: лидер должен быть msk — {str(first)[:200]}"
    )
    assert abs(_number(first.get("total")) - 320.0) < 0.01, (
        f"{language}: total msk должен быть 320 — {str(first)[:200]}"
    )
    assert first.get("count") == 2, (
        f"{language}: count msk должен быть 2 — {str(first)[:200]}"
    )
    assert abs(_number(first.get("average")) - 160.0) < 0.01, (
        f"{language}: average msk должен быть 160 — {str(first)[:200]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_data_dedupe_merge_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Слияние: 3 уникальных контакта, конфликт ann@ решается в пользу primary."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "data-dedupe-merge"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("unique") == 3, (
        f"{language}: ожидались 3 уникальных — {str(output_state)[:400]}"
    )
    assert output_state.get("conflicts") == 1, (
        f"{language}: ожидался 1 конфликт — {str(output_state)[:300]}"
    )
    assert output_state.get("primary") == 2 and output_state.get("secondary_added") == 1, (
        f"{language}: статистика мержа неверна — {str(output_state)[:300]}"
    )
    contacts = output_state.get("contacts")
    assert isinstance(contacts, list), f"{language}: contacts не список — {str(contacts)[:200]}"
    ann = next(
        (require_json_object(item, "contact") for item in contacts
         if require_json_object(item, "contact").get("email") == "ann@example.com"),
        None,
    )
    assert ann is not None, f"{language}: ann@ не найден — {str(contacts)[:300]}"
    assert ann.get("name") == "Ann Primary", (
        f"{language}: конфликт должен решиться в пользу primary — {str(ann)[:200]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_data_markdown_report_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Markdown-отчёт: таблица из 3 метрик рендерится с трендами."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "data-markdown-report"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    markdown = output_state.get("markdown")
    assert isinstance(markdown, str) and len(markdown) > 0, (
        f"{language}: markdown пуст — {str(output_state)[:400]}"
    )
    assert markdown.startswith("# Отчёт по метрикам"), (
        f"{language}: нет заголовка — {markdown[:200]}"
    )
    assert "| Метрика | Значение | Тренд |" in markdown, (
        f"{language}: нет шапки таблицы — {markdown[:300]}"
    )
    assert "Выручка" in markdown and "▲ +12.4%" in markdown, (
        f"{language}: нет строки выручки с трендом — {markdown[:400]}"
    )
    assert output_state.get("metrics") == 3, (
        f"{language}: ожидались 3 метрики — {str(output_state)[:300]}"
    )
    assert output_state.get("positive") == 2, (
        f"{language}: ожидались 2 позитивных тренда — {str(output_state)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_files_roundtrip_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Файловый roundtrip: create → get_bytes → decode — содержимое совпадает байт-в-байт."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "files-roundtrip"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("roundtrip_ok") is True, (
        f"{language}: roundtrip не сошёлся — {str(output_state)[:400]}"
    )
    assert output_state.get("rows") == 3, (
        f"{language}: ожидались 3 строки csv — {str(output_state)[:300]}"
    )
    assert output_state.get("total_qty") == 10, (
        f"{language}: total_qty должен быть 10 — {str(output_state)[:300]}"
    )
    assert output_state.get("file_id"), (
        f"{language}: file_id не записан — {str(output_state)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_json_transform_nested_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Вложенный JSON: 2 заказа разворачиваются в 3 плоские строки, сумма 950."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "json-transform-nested"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("row_count") == 3, (
        f"{language}: ожидались 3 строки — {str(output_state)[:400]}"
    )
    assert abs(_number(output_state.get("grand_total")) - 950.0) < 0.01, (
        f"{language}: grand_total должен быть 950 — {str(output_state)[:300]}"
    )
    rows = output_state.get("rows")
    assert isinstance(rows, list) and len(rows) == 3, (
        f"{language}: rows не список из 3 — {str(rows)[:300]}"
    )
    first = require_json_object(rows[0], "rows[0]")
    assert first.get("order_id") == "ORD-1" and first.get("sku") == "A-1", (
        f"{language}: первая строка должна быть ORD-1/A-1 — {str(first)[:200]}"
    )
    assert abs(_number(first.get("line_total")) - 200.0) < 0.01, (
        f"{language}: line_total первой строки должен быть 200 — {str(first)[:200]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_tables_crud_full_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """CRUD: 3 вставлено, C-3 удалён, A-1 обновлён до qty=25 — остаются 2 строки."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "tables-crud-full"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("inserted") == 3, (
        f"{language}: ожидались 3 вставленных — {str(output_state)[:400]}"
    )
    assert output_state.get("row_count") == 2, (
        f"{language}: после удаления должно быть 2 строки — {str(output_state)[:400]}"
    )
    rows = output_state.get("rows")
    assert isinstance(rows, list) and len(rows) == 2, (
        f"{language}: rows не список из 2 — {str(rows)[:300]}"
    )
    first = rows[0]
    assert isinstance(first, list) and first[0] == "A-1", (
        f"{language}: первая строка должна быть A-1 — {str(first)[:200]}"
    )
    assert _number(first[1]) == 25.0, (
        f"{language}: qty A-1 после update должен быть 25 — {str(first)[:200]}"
    )
    second = rows[1]
    assert isinstance(second, list) and second[0] == "B-2" and _number(second[1]) == 5.0, (
        f"{language}: вторая строка должна быть B-2/5 — {str(second)[:200]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_llm_extract_json_example_executes(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """LLM-извлечение: mock отвечает не-JSON — срабатывает fallback-путь с regex-разбором."""
    _ = sandbox_services
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "llm-extract-json"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("method") == "fallback", (
        f"{language}: mock не-JSON — ожидался fallback — {str(output_state)[:400]}"
    )
    extracted = output_state.get("extracted")
    assert isinstance(extracted, dict), (
        f"{language}: extracted не объект — {str(extracted)[:300]}"
    )
    assert extracted.get("order_id") == "ORD-42", (
        f"{language}: order_id не извлечён — {str(extracted)[:300]}"
    )
    assert extracted.get("customer") == "ann@example.com", (
        f"{language}: customer не извлечён — {str(extracted)[:300]}"
    )
    total = extracted.get("total")
    assert total is not None and abs(_number(total) - 12500.0) < 0.01, (
        f"{language}: total должен быть 12500 — {str(extracted)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_data_csv_write_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """CSV-генерация: 3 строки с запятыми/кавычками в данных — roundtrip парсится корректно."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "data-csv-write"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("rows_written") == 3, (
        f"{language}: ожидались 3 записанные строки — {str(output_state)[:400]}"
    )
    assert output_state.get("roundtrip_ok") is True, (
        f"{language}: roundtrip не сошёлся — экранирование сломано — {str(output_state)[:400]}"
    )
    assert output_state.get("rows_parsed") == 3, (
        f"{language}: rows_parsed должен быть 3 — {str(output_state)[:300]}"
    )
    assert output_state.get("file_id"), (
        f"{language}: file_id не записан — {str(output_state)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_tables_sql_join_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """JOIN: Анна лидирует — 2 заказа на 8000, Борис — 1 на 1500."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "tables-sql-join"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("row_count") == 2, (
        f"{language}: ожидались 2 строки — {str(output_state)[:400]}"
    )
    rows = output_state.get("rows")
    assert isinstance(rows, list) and len(rows) == 2, (
        f"{language}: rows не список из 2 — {str(rows)[:300]}"
    )
    first = rows[0]
    assert isinstance(first, list) and first[0] == "Анна", (
        f"{language}: лидер должна быть Анна — {str(first)[:200]}"
    )
    assert _number(first[2]) == 2.0 and abs(_number(first[3]) - 8000.0) < 0.01, (
        f"{language}: у Анны 2 заказа на 8000 — {str(first)[:200]}"
    )
    second = rows[1]
    assert isinstance(second, list) and second[0] == "Борис" and abs(_number(second[3]) - 1500.0) < 0.01, (
        f"{language}: у Бориса 1500 — {str(second)[:200]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_files_grep_search_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Grep: подстрока находится только в policy-note.txt, price-note отфильтрован содержимым."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "files-grep-search"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    matches = output_state.get("matches")
    assert isinstance(matches, int) and matches >= 1, (
        f"{language}: ожидалось хотя бы одно совпадение — {str(output_state)[:400]}"
    )
    hit_files = output_state.get("hit_files")
    assert isinstance(hit_files, list), (
        f"{language}: hit_files не список — {str(hit_files)[:300]}"
    )
    assert "policy-note.txt" in hit_files, (
        f"{language}: policy-note должен быть в хитах — {str(hit_files)[:300]}"
    )
    assert "price-note.txt" not in hit_files, (
        f"{language}: price-note не должен матчиться — {str(hit_files)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_data_resilient_pipeline_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Resilient: 3 валидных элемента доезжают (total 960), 2 битых собраны в errors."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "data-resilient-pipeline"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("processed_count") == 3, (
        f"{language}: ожидались 3 обработанных — {str(output_state)[:400]}"
    )
    assert output_state.get("error_count") == 2, (
        f"{language}: ожидались 2 ошибки — {str(output_state)[:300]}"
    )
    assert abs(_number(output_state.get("total")) - 960.0) < 0.01, (
        f"{language}: total должен быть 960 — {str(output_state)[:300]}"
    )
    errors = output_state.get("errors")
    assert isinstance(errors, list) and len(errors) == 2, (
        f"{language}: errors не список из 2 — {str(errors)[:300]}"
    )
    first_error = require_json_object(errors[0], "errors[0]")
    assert first_error.get("index") == 1, (
        f"{language}: первая ошибка должна быть index=1 — {str(first_error)[:200]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_http_parallel_batch_example_executes(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Parallel: 3 страницы конкурентно — 7 элементов, сумма цен 2800."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "http-parallel-batch"
    )
    paginated_url = f"{sandbox_services['sandbox']}/sandbox/api/v1/capabilities/testing-paginated"
    output_state = await _execute_example(
        flows_client_http,
        auth_headers_system,
        template,
        args={"url": paginated_url},
    )
    assert output_state.get("pages") == 3, (
        f"{language}: ожидались 3 страницы — {str(output_state)[:400]}"
    )
    assert output_state.get("items") == 7, (
        f"{language}: ожидались 7 элементов — {str(output_state)[:300]}"
    )
    assert abs(_number(output_state.get("total_price")) - 2800.0) < 0.01, (
        f"{language}: total_price должен быть 2800 — {str(output_state)[:300]}"
    )
    names = output_state.get("names")
    assert isinstance(names, list) and names[0] == "item-1" and names[6] == "item-7", (
        f"{language}: имена item-1..item-7 — {str(names)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_tables_schema_discovery_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Интроспекция: таблица products в списке, схема из 3 колонок sku/title/price."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "tables-schema-discovery"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    tables_list = output_state.get("tables")
    assert isinstance(tables_list, list) and "products" in tables_list, (
        f"{language}: products не найдена — {str(tables_list)[:300]}"
    )
    columns = output_state.get("columns")
    assert isinstance(columns, list) and columns == ["sku", "title", "price"], (
        f"{language}: колонки sku/title/price — {str(columns)[:300]}"
    )
    assert output_state.get("column_count") == 3, (
        f"{language}: column_count должен быть 3 — {str(output_state)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_data_normalize_input_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Нормализация: имена каноничны, email lowercase, телефоны к +цифрам."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "data-normalize-input"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("count") == 2, (
        f"{language}: ожидались 2 контакта — {str(output_state)[:400]}"
    )
    contacts = output_state.get("contacts")
    assert isinstance(contacts, list) and len(contacts) == 2, (
        f"{language}: contacts не список из 2 — {str(contacts)[:300]}"
    )
    first = require_json_object(contacts[0], "contacts[0]")
    assert first.get("name") == "Анна Иванова", (
        f"{language}: имя должно быть каноничным — {str(first)[:200]}"
    )
    assert first.get("email") == "anna@example.com", (
        f"{language}: email lowercase — {str(first)[:200]}"
    )
    assert first.get("phone") == "+79215550102", (
        f"{language}: телефон к цифрам — {str(first)[:200]}"
    )
    second = require_json_object(contacts[1], "contacts[1]")
    assert second.get("name") == "Борис Петров" and second.get("phone") == "+89215550103", (
        f"{language}: второй контакт — {str(second)[:200]}"
    )
    assert output_state.get("duplicate_emails") == 0, (
        f"{language}: дубликатов нет — {str(output_state)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_data_unflatten_rows_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Unflatten: 3 плоские строки сворачиваются в 2 заказа, ORD-1 с двумя позициями на 450."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "data-unflatten-rows"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("order_count") == 2, (
        f"{language}: ожидались 2 заказа — {str(output_state)[:400]}"
    )
    orders = output_state.get("orders")
    assert isinstance(orders, list) and len(orders) == 2, (
        f"{language}: orders не список из 2 — {str(orders)[:300]}"
    )
    first = require_json_object(orders[0], "orders[0]")
    assert first.get("order_id") == "ORD-1", (
        f"{language}: первый заказ ORD-1 — {str(first)[:200]}"
    )
    items = first.get("items")
    assert isinstance(items, list) and len(items) == 2, (
        f"{language}: у ORD-1 две позиции — {str(first)[:300]}"
    )
    assert abs(_number(first.get("total")) - 450.0) < 0.01, (
        f"{language}: total ORD-1 должен быть 450 — {str(first)[:200]}"
    )
    second = require_json_object(orders[1], "orders[1]")
    assert abs(_number(second.get("total")) - 500.0) < 0.01, (
        f"{language}: total ORD-2 должен быть 500 — {str(second)[:200]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_text_chunk_overlap_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Чанкинг: текст разбивается минимум на 2 чанка, каждый не длиннее chunk_size."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "text-chunk-overlap"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    count = output_state.get("count")
    assert isinstance(count, int) and count >= 2, (
        f"{language}: ожидалось минимум 2 чанка — {str(output_state)[:400]}"
    )
    chunks = output_state.get("chunks")
    assert isinstance(chunks, list) and len(chunks) == count, (
        f"{language}: chunks не список длины count — {str(chunks)[:300]}"
    )
    first = require_json_object(chunks[0], "chunks[0]")
    length = first.get("length")
    assert isinstance(length, (int, float)) and 0 < length <= 120, (
        f"{language}: длина первого чанка в пределах chunk_size — {str(first)[:200]}"
    )
    total_chars = output_state.get("total_chars")
    assert isinstance(total_chars, int) and total_chars > 120, (
        f"{language}: total_chars длиннее одного чанка — {str(output_state)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_files_template_fill_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Template-fill: 3 плейсхолдера заменены, в тексте не осталось «{{», имя подставлено."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "files-template-fill"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    replacements = output_state.get("replacements")
    assert isinstance(replacements, int) and replacements == 3, (
        f"{language}: ожидались 3 замены — {str(output_state)[:400]}"
    )
    left = output_state.get("placeholders_left")
    assert left == 0, (
        f"{language}: плейсхолдеры остались ({left}) — {str(output_state)[:300]}"
    )
    final_text = output_state.get("final_text")
    assert isinstance(final_text, str) and "Анна Смирнова" in final_text, (
        f"{language}: имя не подставлено — {str(final_text)[:300]}"
    )
    assert "12 400" in final_text and "{{" not in final_text, (
        f"{language}: текст не наполнен — {str(final_text)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_data_time_buckets_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Time-buckets: 5 событий сворачиваются в 3 дня, 01 число — 350 за 2 события."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "data-time-buckets"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("days_count") == 3, (
        f"{language}: ожидались 3 дня — {str(output_state)[:400]}"
    )
    days = output_state.get("days")
    assert isinstance(days, list) and len(days) == 3, (
        f"{language}: days не список из 3 — {str(days)[:300]}"
    )
    first = require_json_object(days[0], "days[0]")
    assert first.get("date") == "2024-06-01", (
        f"{language}: первый день 2024-06-01 — {str(first)[:200]}"
    )
    assert first.get("count") == 2 and abs(_number(first.get("total")) - 350.0) < 0.01, (
        f"{language}: 01 число — 2 события на 350 — {str(first)[:200]}"
    )
    assert output_state.get("skipped") == 0, (
        f"{language}: события не должны быть пропущены — {str(output_state)[:200]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_data_pivot_table_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Pivot: 3 региона × 2 квартала, msk total 250, grand_total 480."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "data-pivot-table"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    columns = output_state.get("columns")
    assert isinstance(columns, list) and list(columns) == ["Q1", "Q2"], (
        f"{language}: колонки [Q1, Q2] — {str(columns)[:200]}"
    )
    rows = output_state.get("rows")
    assert isinstance(rows, list) and len(rows) == 3, (
        f"{language}: ожидались 3 строки матрицы — {str(rows)[:300]}"
    )
    msk = next((require_json_object(row, "row") for row in rows if require_json_object(row, "row").get("key") == "msk"), None)
    assert msk is not None, f"{language}: нет строки msk — {str(rows)[:300]}"
    assert abs(_number(msk.get("Q1")) - 100.0) < 0.01 and abs(_number(msk.get("total")) - 250.0) < 0.01, (
        f"{language}: msk Q1=100 total=250 — {str(msk)[:200]}"
    )
    assert abs(_number(output_state.get("grand_total")) - 480.0) < 0.01, (
        f"{language}: grand_total 480 — {str(output_state)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_files_list_inventory_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Inventory: минимум 2 созданных файла найдены, сводка содержит csv и txt."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "files-list-inventory"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    matched = output_state.get("matched")
    assert isinstance(matched, int) and matched >= 2, (
        f"{language}: ожидались минимум 2 файла — {str(output_state)[:400]}"
    )
    by_ext = output_state.get("by_extension")
    assert isinstance(by_ext, list) and len(by_ext) >= 2, (
        f"{language}: by_extension минимум из 2 — {str(by_ext)[:300]}"
    )
    extensions = [require_json_object(bucket, "bucket").get("extension") for bucket in by_ext]
    assert "csv" in extensions and "txt" in extensions, (
        f"{language}: расширения csv/txt — {str(extensions)[:200]}"
    )
    total = output_state.get("total_bytes")
    assert isinstance(total, int) and total > 0, (
        f"{language}: total_bytes положительный — {str(output_state)[:200]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_data_diff_compare_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Diff: D-4 добавлен, B-2 удалён, A-1 изменён в поле price, C-3 без изменений."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "data-diff-compare"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    summary = output_state.get("summary")
    assert isinstance(summary, dict), f"{language}: нет summary — {str(output_state)[:300]}"
    assert summary.get("added") == 1 and summary.get("removed") == 1, (
        f"{language}: added=1 removed=1 — {str(summary)[:200]}"
    )
    assert summary.get("changed") == 1 and summary.get("unchanged") == 1, (
        f"{language}: changed=1 unchanged=1 — {str(summary)[:200]}"
    )
    added = output_state.get("added")
    removed = output_state.get("removed")
    assert isinstance(added, list) and "D-4" in [str(item) for item in added], (
        f"{language}: D-4 добавлен — {str(added)[:200]}"
    )
    assert isinstance(removed, list) and "B-2" in [str(item) for item in removed], (
        f"{language}: B-2 удалён — {str(removed)[:200]}"
    )
    changed = output_state.get("changed")
    assert isinstance(changed, list) and len(changed) == 1, (
        f"{language}: одна изменённая запись — {str(changed)[:200]}"
    )
    entry = require_json_object(changed[0], "changed[0]")
    assert entry.get("key") == "A-1" and "price" in require_json_array(entry.get("fields"), "fields"), (
        f"{language}: A-1 изменён в price — {str(entry)[:200]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_llm_classify_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Classify: MockLLM отвечает не-меткой — срабатывает fallback в unknown."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "llm-classify"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    label = output_state.get("label")
    assert isinstance(label, str) and label in {"sales", "support", "legal", "unknown"}, (
        f"{language}: метка из разрешённого набора — {str(output_state)[:400]}"
    )
    method = output_state.get("method")
    assert method in {"model", "fallback"}, (
        f"{language}: метод model/fallback — {str(output_state)[:300]}"
    )
    # MockLLM отвечает «Mock LLM ответ» — не метка: fallback обязан сработать
    assert method == "fallback" and label == "unknown", (
        f"{language}: на не-метке MockLLM fallback в unknown — {str(output_state)[:300]}"
    )
    allowed = output_state.get("allowed_labels")
    assert isinstance(allowed, list) and "unknown" in [str(item) for item in allowed], (
        f"{language}: allowed_labels содержит unknown — {str(allowed)[:200]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_data_stats_percentiles_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Stats: 10 значений — mean 17.4, median 16, p95 28.3, spread 22."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "data-stats-percentiles"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("count") == 10, (
        f"{language}: count 10 — {str(output_state)[:400]}"
    )
    assert abs(_number(output_state.get("mean")) - 17.4) < 0.01, (
        f"{language}: mean 17.4 — {str(output_state)[:300]}"
    )
    assert abs(_number(output_state.get("median")) - 16.0) < 0.01, (
        f"{language}: median 16 — {str(output_state)[:300]}"
    )
    assert abs(_number(output_state.get("p95")) - 28.3) < 0.01, (
        f"{language}: p95 28.3 — {str(output_state)[:300]}"
    )
    assert abs(_number(output_state.get("spread")) - 22.0) < 0.01, (
        f"{language}: spread 22 — {str(output_state)[:300]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_data_jsonl_parse_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """JSONL: 4 валидные записи, 1 битая строка на линии 3, click=2 view=2."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "data-jsonl-parse"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("records") == 4, (
        f"{language}: 4 записи — {str(output_state)[:400]}"
    )
    assert output_state.get("error_count") == 1, (
        f"{language}: 1 ошибка разбора — {str(output_state)[:300]}"
    )
    errors = output_state.get("errors")
    assert isinstance(errors, list) and len(errors) == 1, (
        f"{language}: errors из одной — {str(errors)[:200]}"
    )
    first_error = require_json_object(errors[0], "errors[0]")
    assert first_error.get("line") == 3, (
        f"{language}: битая строка на линии 3 — {str(first_error)[:200]}"
    )
    counts = output_state.get("event_counts")
    assert isinstance(counts, dict) and counts.get("click") == 2 and counts.get("view") == 2, (
        f"{language}: click=2 view=2 — {str(counts)[:200]}"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_data_schema_infer_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Schema-infer: sku string, price number, qty integer, active boolean — все consistent."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "data-schema-infer"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("consistent") is True, (
        f"{language}: схема consistent — {str(output_state)[:400]}"
    )
    fields = output_state.get("fields")
    assert isinstance(fields, list) and len(fields) == 4, (
        f"{language}: 4 поля — {str(fields)[:300]}"
    )
    by_name: dict[str, str] = {}
    for item in fields:
        entry = require_json_object(item, "field")
        by_name[str(entry.get("field"))] = str(entry.get("type"))
    assert by_name.get("sku") == "string" and by_name.get("active") == "boolean", (
        f"{language}: sku string, active boolean — {str(by_name)[:200]}"
    )
    assert by_name.get("qty") == "integer" and by_name.get("price") == "number", (
        f"{language}: qty integer, price number — {str(by_name)[:200]}"
    )


@pytest.mark.parametrize("language", LANGUAGES)
async def test_crm_create_contact_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """CRM-create: контакт создаётся в реальной CRM тестовой компании, entity_id возвращается."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "crm-create-contact"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("created") is True, (
        f"{language}: контакт создан — {str(output_state)[:400]}"
    )
    entity_id = output_state.get("entity_id")
    assert isinstance(entity_id, str) and len(entity_id) > 0, (
        f"{language}: entity_id непустой — {str(output_state)[:300]}"
    )
    assert output_state.get("name") == "Анна Смирнова", (
        f"{language}: имя контакта из демо-входа — {str(output_state)[:200]}"
    )


@pytest.mark.parametrize("language", LANGUAGES)
async def test_worktracker_create_task_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Worktracker-create: WorkItem создаётся в реальном трекере, id возвращается."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "worktracker-create-task"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("created") is True, (
        f"{language}: задача создана — {str(output_state)[:400]}"
    )
    item_id = output_state.get("work_item_id")
    assert isinstance(item_id, str) and len(item_id) > 0, (
        f"{language}: work_item_id непустой — {str(output_state)[:300]}"
    )


@pytest.mark.parametrize("language", LANGUAGES)
async def test_wiki_publish_report_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Wiki-publish: markdown-отчёт становится страницей wiki, секции посчитаны."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "wiki-publish-report"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("created") is True, (
        f"{language}: страница создана — {str(output_state)[:400]}"
    )
    assert output_state.get("sections") == 2, (
        f"{language}: 2 секции — {str(output_state)[:200]}"
    )
    markdown_chars = output_state.get("markdown_chars")
    assert isinstance(markdown_chars, (int, float)) and markdown_chars > 100, (
        f"{language}: markdown собран — {str(output_state)[:200]}"
    )


@pytest.mark.parametrize("language", LANGUAGES)
async def test_data_flatten_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Flatten: демо-заказ даёт 6 dot-path ключей, вложенный email доступен."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "data-flatten"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("keys") == 6, (
        f"{language}: 6 плоских ключей — {str(output_state)[:400]}"
    )
    assert output_state.get("has_customer_email") is True, (
        f"{language}: вложенный email найден — {str(output_state)[:200]}"
    )
    assert output_state.get("first_item_qty") == 2, (
        f"{language}: qty первого item — {str(output_state)[:200]}"
    )


@pytest.mark.parametrize("language", LANGUAGES)
async def test_data_histogram_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Histogram: 13 значений в 4 корзинах, сумма counts равна total."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "data-histogram"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("total") == 13, (
        f"{language}: 13 значений — {str(output_state)[:400]}"
    )
    assert output_state.get("counts_sum") == 13, (
        f"{language}: каждое значение в ровно одной корзине — {str(output_state)[:300]}"
    )
    buckets = output_state.get("buckets")
    assert isinstance(buckets, list) and len(buckets) == 4, (
        f"{language}: 4 корзины — {str(buckets)[:200]}"
    )


@pytest.mark.parametrize("language", LANGUAGES)
async def test_text_regex_extract_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Regex-extract: демо-письмо даёт 2 email, 2 телефона, 1 ссылку."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "text-regex-extract"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("emails_count") == 2, (
        f"{language}: 2 email — {str(output_state)[:400]}"
    )
    assert output_state.get("phones_count") == 2, (
        f"{language}: 2 телефона — {str(output_state)[:300]}"
    )
    assert output_state.get("urls_count") == 1, (
        f"{language}: 1 ссылка — {str(output_state)[:300]}"
    )


@pytest.mark.parametrize("language", LANGUAGES)
async def test_sync_digest_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Sync-digest: лента читается, дайджест собирается даже для пустого inbox."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "sync-digest"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("digest_ready") is True, (
        f"{language}: дайджест собран — {str(output_state)[:400]}"
    )
    read = output_state.get("read")
    assert isinstance(read, int) and read >= 0, (
        f"{language}: read — число — {str(output_state)[:200]}"
    )


@pytest.mark.parametrize("language", LANGUAGES)
async def test_data_moving_average_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Moving-average: 7 точек окном 3 → 5 сглаженных, first 12.33."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "data-moving-average"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("points") == 5, (
        f"{language}: 5 сглаженных точек — {str(output_state)[:400]}"
    )
    assert output_state.get("first_average") == 12.33, (
        f"{language}: первая средняя 12.33 — {str(output_state)[:200]}"
    )
    assert output_state.get("last_average") == 21.67, (
        f"{language}: последняя средняя 21.67 — {str(output_state)[:200]}"
    )


@pytest.mark.parametrize("language", LANGUAGES)
async def test_text_template_render_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Template-render: все 3 плейсхолдера разрешены, шаблон полный."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "text-template-render"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("complete") is True, (
        f"{language}: шаблон полный — {str(output_state)[:400]}"
    )
    assert output_state.get("placeholders_resolved") == 3, (
        f"{language}: 3 плейсхолдера — {str(output_state)[:200]}"
    )
    rendered = str(output_state.get("rendered") or "")
    assert "Анна" in rendered and "A-100" in rendered, (
        f"{language}: значения подставлены — {rendered[:200]}"
    )


@pytest.mark.parametrize("language", LANGUAGES)
async def test_data_top_n_pareto_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Top-N pareto: топ-3 из 11300 дают накопленную долю 0.885."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "data-top-n-pareto"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("positions") == 5, (
        f"{language}: 5 позиций — {str(output_state)[:400]}"
    )
    assert output_state.get("total") == 11300, (
        f"{language}: сумма 11300 — {str(output_state)[:200]}"
    )
    share = output_state.get("top_cumulative_share")
    assert isinstance(share, (int, float)) and abs(float(share) - 0.885) < 0.001, (
        f"{language}: доля 0.885 — {str(output_state)[:200]}"
    )
    assert output_state.get("rest_revenue") == 1300, (
        f"{language}: остаток 1300 — {str(output_state)[:200]}"
    )


@pytest.mark.parametrize("language", LANGUAGES)
async def test_data_compare_periods_example_executes(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Compare-periods: 3 метрики, 2 растут, нулевая база refunds честна."""
    template = await _fetch_template(
        flows_client_http, auth_headers_system, language, "data-compare-periods"
    )
    output_state = await _execute_example(flows_client_http, auth_headers_system, template)
    assert output_state.get("metrics_count") == 3, (
        f"{language}: 3 метрики — {str(output_state)[:400]}"
    )
    assert output_state.get("growing") == 2, (
        f"{language}: 2 растущие — {str(output_state)[:200]}"
    )
    assert output_state.get("has_zero_base") is True, (
        f"{language}: нулевая база refunds — {str(output_state)[:200]}"
    )
