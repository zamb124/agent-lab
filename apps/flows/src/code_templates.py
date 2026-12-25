"""Каталог шаблонов кода для code-нод и code-ресурсов.

Источник правды контента примеров платформы: стартеры новой ноды и библиотека
примеров кнопки «Примеры». SDK-формы вызовов соответствуют generated SDK из
CapabilityManifest — каждый стартер исполняется живым тестом
`tests/flows/test_code_starter_templates.py` на реальных runners.
"""

from __future__ import annotations

from core.capabilities import CapabilityLanguage
from core.docs.models import CodeTemplate
from core.types import JsonObject

STARTER_CATEGORY = "starter"
STARTER_DEFAULT_URL = "https://api.github.com/users/octocat"

STARTER_PARAMETERS_SCHEMA: JsonObject = {
    "type": "object",
    "properties": {
        "url": {
            "type": "string",
            "title": "URL",
            "description": (
                "Абсолютный http/https URL для GET-запроса. "
                "Если пусто — используется публичный API по умолчанию."
            ),
        }
    },
    "required": [],
}

_STARTER_CODE: dict[CapabilityLanguage, str] = {
    "python": '''import json

# HTTP-запрос через платформенный http-неймспейс с SSRF-защитой.
# args — входы ноды по schema, state — общее состояние графа.
async def run(args, state):
    url = args.get("url") or "https://api.github.com/users/octocat"
    response = await http.get(url=url, timeout_seconds=15)
    if response["status_code"] != 200:
        raise ValueError(f"HTTP {response['status_code']}")
    data = json.loads(response["body_text"])
    state["last_url"] = url
    return data
''',
    "javascript": '''// HTTP-запрос через платформенный http-неймспейс с SSRF-защитой.
// args — входы ноды по schema, state — общее состояние графа.
async function run(args, state) {
  const url = args.url || "https://api.github.com/users/octocat";
  const response = await http.get({ url, timeout_seconds: 15 });
  if (response.status_code !== 200) {
    throw new Error(`HTTP ${response.status_code}`);
  }
  const data = JSON.parse(response.body_text);
  state.last_url = url;
  return data;
}
''',
    "typescript": '''// HTTP-запрос через платформенный http-неймспейс с SSRF-защитой.
// Типы стираются при исполнении; args — входы ноды, state — состояние графа.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const url = (args.url as string) || "https://api.github.com/users/octocat";
  const response = await http.get({ url, timeout_seconds: 15 });
  if (response.status_code !== 200) {
    throw new Error(`HTTP ${response.status_code}`);
  }
  const data = JSON.parse(response.body_text);
  state.last_url = url;
  return data;
}
''',
    "go": '''package main

import (
    "encoding/json"
    "fmt"
)

// HTTP-запрос через платформенный http-неймспейс с SSRF-защитой.
// args — входы ноды по schema, state — общее состояние графа.
func run(args map[string]any, state map[string]any) (any, error) {
    url, _ := args["url"].(string)
    if url == "" {
        url = "https://api.github.com/users/octocat"
    }
    response, err := http.Get(map[string]any{"url": url, "timeout_seconds": 15})
    if err != nil {
        return nil, err
    }
    obj, ok := response.(map[string]any)
    if !ok {
        return nil, fmt.Errorf("unexpected response type %T", response)
    }
    if fmt.Sprint(obj["status_code"]) != "200" {
        return nil, fmt.Errorf("HTTP %v", obj["status_code"])
    }
    body, _ := obj["body_text"].(string)
    var data map[string]any
    if err := json.Unmarshal([]byte(body), &data); err != nil {
        return nil, err
    }
    state["last_url"] = url
    return data, nil
}
''',
    "csharp": '''using System;
using System.Collections.Generic;
using System.Text.Json;
using System.Threading.Tasks;

// HTTP-запрос через платформенный http-неймспейс с SSRF-защитой.
// args — входы ноды по schema, state — общее состояние графа.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var url = args.TryGetValue("url", out var raw) && raw is string s && s.Length > 0
        ? s
        : "https://api.github.com/users/octocat";
    var response = (Dictionary<string, object?>) (await http.Get(new Dictionary<string, object?> {
        ["url"] = url,
        ["timeout_seconds"] = 15,
    }))!;
    var status = Convert.ToInt32(response["status_code"]);
    if (status != 200)
    {
        throw new InvalidOperationException($"HTTP {status}");
    }
    var data = JsonSerializer.Deserialize<Dictionary<string, object?>>(
        response["body_text"]?.ToString() ?? "{}"
    );
    state["last_url"] = url;
    return data;
}
''',
}

CATEGORY_META: dict[str, JsonObject] = {
    "starter": {
        "title": "Стартовые",
        "description": "Первый работающий пример новой ноды: HTTP GET и разбор JSON.",
    },
    "http": {
        "title": "HTTP и API",
        "description": "Запросы к внешним API через платформенный http-неймспейс с SSRF-защитой.",
    },
    "files": {
        "title": "Файлы",
        "description": "Создание и чтение persisted-файлов платформы из кода ноды.",
    },
    "data": {
        "title": "Данные и ETL",
        "description": "Валидация, разбор и трансформация данных: CSV, JSON, контракты входа.",
    },
    "tables": {
        "title": "Таблицы и SQL",
        "description": "DataTable — SQLite внутри платформы: создание таблиц, строки, SQL-запросы.",
    },
    "state": {
        "title": "State и данные",
        "description": "Общее состояние графа: накопление, трансформация, обмен между нодами.",
    },
    "text": {
        "title": "Текст и LLM",
        "description": "Текстовые LLM-capability платформы: форматирование, саммари, структурирование.",
    },
    "rag": {
        "title": "RAG и поиск знаний",
        "description": "Базы знаний: индексация текстов и файлов, семантический поиск по смыслу.",
    },
    "messaging": {
        "title": "Сообщения и HITL",
        "description": "Коммуникация с пользователем: сообщения в чат, кнопки, интерактив.",
    },
    "capabilities": {
        "title": "Вызов capability",
        "description": "Обращение к платформенным capability из isolated code runner.",
    },
    "wiki": {
        "title": "Wiki и знания",
        "description": "Страницы wiki: дерево знаний компании, markdown-контент, поиск.",
    },
    "documents": {
        "title": "Документы",
        "description": "Офисные документы и электронные таблицы: ячейки, текст, структура.",
    },
    "networkle": {
        "title": "NETWORKLE",
        "description": "Сущности и связи NETWORKLE: контакты, сделки, активности, анализ заметок.",
    },
    "worktracker": {
        "title": "Задачи и трекер",
        "description": "WorkItem — задачи платформы: создание, назначение, статусы, очереди.",
    },
    "mail": {
        "title": "Почта",
        "description": "Почтовые ящики и сообщения: чтение входящих, отправка писем.",
    },
    "stock": {
        "title": "Склад и WMS",
        "description": "Складской учёт: остатки, товары, движения, документы склада.",
    },
    "platform_tools": {
        "title": "Платформенные tools",
        "description": "Вызовы builtin tools платформы из кода ноды.",
    },
}


def category_meta(category: str) -> JsonObject:
    """Отображаемые метаданные категории каталога; неизвестная — ошибка каталога."""
    meta = CATEGORY_META.get(category)
    if meta is None:
        raise KeyError(f"code template category meta missing: {category}")
    return meta

_TOOL_CATEGORY_PREFIXES: tuple[tuple[str, str], ...] = (
    ("wiki_", "wiki"),
    ("documents_", "documents"),
    ("gdocs_", "documents"),
    ("sheets_", "documents"),
    ("networkle_", "networkle"),
    ("work_", "worktracker"),
    ("mail_", "mail"),
    ("stock_", "stock"),
    ("sync_", "messaging"),
    ("tables_", "tables"),
    ("rag_", "rag"),
    ("files_", "files"),
)
_TOOL_CATEGORY_EXACT: dict[str, str] = {
    "create_file": "files",
    "read_file": "files",
}


def platform_tool_category(tool_id: str) -> str:
    """Доменная категория generated platform-tool примера по префиксу tool_id.

    Большие namespace (wiki, networkle, mail…) получают свои категории витрины,
    domain-инструменты files/tables/sync/rag попадают в curated-категории
    после hand-crafted примеров, остальное остаётся в platform_tools.
    """
    exact = _TOOL_CATEGORY_EXACT.get(tool_id)
    if exact is not None:
        return exact
    for prefix, category in _TOOL_CATEGORY_PREFIXES:
        if tool_id.startswith(prefix):
            return category
    return "platform_tools"


STARTER_TEMPLATE_ID = "starter-http-json"


def starter_template_code(language: CapabilityLanguage) -> str:
    """Исходник стартера новой code-ноды для языка."""
    return _STARTER_CODE[language]


def starter_templates(language: CapabilityLanguage) -> list[CodeTemplate]:
    """Стартеровый шаблон «HTTP GET и JSON» для языка — контент новой пустой ноды."""
    return [
        CodeTemplate(
            id=f"{language}-{STARTER_TEMPLATE_ID}",
            name="HTTP GET и разбор JSON",
            description=(
                "Простой GET-запрос через платформенный http-неймспейс с проверкой статуса, "
                "разбором JSON-ответа и записью в state. Стартовая точка новой code-ноды."
            ),
            code=starter_template_code(language),
            category=STARTER_CATEGORY,
            node_type="code",
            tags=["starter", "http", "json", "popular"],
            language=language,
            parameters_schema=dict(STARTER_PARAMETERS_SCHEMA),
        )
    ]


# ──────────────────────────────────────────────────────────────────────────────
# Библиотека curated-примеров кнопки «Примеры»: каждый исполняется живым тестом
# на всех 5 языках (tests/flows/test_code_example_templates.py). Формы вызовов —
# generated SDK из CapabilityManifest: python kwargs, js/ts object, go/csharp
# PascalCase namespace + map/dictionary.
# ──────────────────────────────────────────────────────────────────────────────

_HTTP_POST_CODE: dict[CapabilityLanguage, str] = {
    "python": """import json

# POST с JSON-телом через платформенный http-неймспейс.
async def run(args, state):
    url = args.get("url") or "https://api.github.com/users/octocat"
    payload = {"query": args.get("query") or "example", "source": "flow"}
    response = await http.post(url=url, json=payload, timeout_seconds=15)
    if response["status_code"] not in (200, 201):
        raise ValueError(f"HTTP {response['status_code']}")
    data = json.loads(response["body_text"])
    state["last_post_url"] = url
    return data
""",
    "javascript": """// POST с JSON-телом через платформенный http-неймспейс.
async function run(args, state) {
  const url = args.url || "https://api.github.com/users/octocat";
  const payload = { query: args.query || "example", source: "flow" };
  const response = await http.post({ url, json: payload, timeout_seconds: 15 });
  if (response.status_code !== 200 && response.status_code !== 201) {
    throw new Error(`HTTP ${response.status_code}`);
  }
  const data = JSON.parse(response.body_text);
  state.last_post_url = url;
  return data;
}
""",
    "typescript": """// POST с JSON-телом через платформенный http-неймспейс.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const url = (args.url as string) || "https://api.github.com/users/octocat";
  const payload = { query: (args.query as string) || "example", source: "flow" };
  const response = await http.post({ url, json: payload, timeout_seconds: 15 });
  if (response.status_code !== 200 && response.status_code !== 201) {
    throw new Error(`HTTP ${response.status_code}`);
  }
  const data = JSON.parse(response.body_text);
  state.last_post_url = url;
  return data;
}
""",
    "go": """package main

import (
    "encoding/json"
    "fmt"
)

// POST с JSON-телом через платформенный http-неймспейс.
func run(args map[string]any, state map[string]any) (any, error) {
    url, _ := args["url"].(string)
    if url == "" {
        url = "https://api.github.com/users/octocat"
    }
    query, _ := args["query"].(string)
    if query == "" {
        query = "example"
    }
    payload := map[string]any{"query": query, "source": "flow"}
    response, err := http.Post(map[string]any{"url": url, "json": payload, "timeout_seconds": 15})
    if err != nil {
        return nil, err
    }
    obj, ok := response.(map[string]any)
    if !ok {
        return nil, fmt.Errorf("unexpected response type %T", response)
    }
    status := fmt.Sprint(obj["status_code"])
    if status != "200" && status != "201" {
        return nil, fmt.Errorf("HTTP %v", obj["status_code"])
    }
    body, _ := obj["body_text"].(string)
    var data map[string]any
    if err := json.Unmarshal([]byte(body), &data); err != nil {
        return nil, err
    }
    state["last_post_url"] = url
    return data, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Text.Json;
using System.Threading.Tasks;

// POST с JSON-телом через платформенный http-неймспейс.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var url = args.TryGetValue("url", out var raw) && raw is string s && s.Length > 0
        ? s
        : "https://api.github.com/users/octocat";
    var query = args.TryGetValue("query", out var q) && q is string qs && qs.Length > 0 ? qs : "example";
    var payload = new Dictionary<string, object?> { ["query"] = query, ["source"] = "flow" };
    var response = (Dictionary<string, object?>) (await http.Post(new Dictionary<string, object?> {
        ["url"] = url,
        ["json"] = payload,
        ["timeout_seconds"] = 15,
    }))!;
    var status = Convert.ToInt32(response["status_code"]);
    if (status != 200 && status != 201)
    {
        throw new InvalidOperationException($"HTTP {status}");
    }
    var data = JsonSerializer.Deserialize<Dictionary<string, object?>>(
        response["body_text"]?.ToString() ?? "{}"
    );
    state["last_post_url"] = url;
    return data;
}
""",
}

_FILES_CREATE_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Создание persisted-файла: markdown-отчёт сохраняется в файловое
# хранилище платформы и доступен пользователю в интерфейсе.
async def run(args, state):
    title = args.get("title") or "Отчёт"
    content = f"# {title}\\n\\nСформировано code-нодой платформы.\\n"
    created = await files.create(
        content=content,
        original_name="report.md",
        content_mode="markdown",
    )
    state["report_file_id"] = created["file_id"]
    return created
""",
    "javascript": """// Создание persisted-файла: markdown-отчёт в хранилище платформы.
async function run(args, state) {
  const title = args.title || "Отчёт";
  const content = `# ${title}\\n\\nСформировано code-нодой платформы.\\n`;
  const created = await files.create({
    content,
    original_name: "report.md",
    content_mode: "markdown",
  });
  state.report_file_id = created.file_id;
  return created;
}
""",
    "typescript": """// Создание persisted-файла: markdown-отчёт в хранилище платформы.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const title = (args.title as string) || "Отчёт";
  const content = `# ${title}\\n\\nСформировано code-нодой платформы.\\n`;
  const created = await files.create({
    content,
    original_name: "report.md",
    content_mode: "markdown",
  });
  state.report_file_id = (created as { file_id?: string }).file_id;
  return created;
}
""",
    "go": """package main

import "fmt"

// Создание persisted-файла: markdown-отчёт в хранилище платформы.
func run(args map[string]any, state map[string]any) (any, error) {
    title, _ := args["title"].(string)
    if title == "" {
        title = "Отчёт"
    }
    content := fmt.Sprintf("# %s\\n\\nСформировано code-нодой платформы.\\n", title)
    created, err := files.Create(map[string]any{
        "content": content,
        "original_name": "report.md",
        "content_mode": "markdown",
    })
    if err != nil {
        return nil, err
    }
    obj, ok := created.(map[string]any)
    if !ok {
        return nil, fmt.Errorf("unexpected response type %T", created)
    }
    state["report_file_id"] = obj["file_id"]
    return obj, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Threading.Tasks;

// Создание persisted-файла: markdown-отчёт в хранилище платформы.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var title = args.TryGetValue("title", out var raw) && raw is string s && s.Length > 0 ? s : "Отчёт";
    var content = $"# {title}\\n\\nСформировано code-нодой платформы.\\n";
    var created = (Dictionary<string, object?>) (await files.Create(new Dictionary<string, object?> {
        ["content"] = content,
        ["original_name"] = "report.md",
        ["content_mode"] = "markdown",
    }))!;
    state["report_file_id"] = created["file_id"];
    return created;
}
""",
}

_STATE_ACCUMULATE_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Накопление элементов в state между вызовами ноды:
# state — общее живое состояние графа, переживает переходы между нодами.
async def run(args, state):
    item = args.get("item")
    items = list(state.get("items") or [])
    if item:
        items.append(item)
    state["items"] = items
    return {"items": items, "count": len(items)}
""",
    "javascript": """// Накопление элементов в state между вызовами ноды.
async function run(args, state) {
  const item = args.item;
  const items = Array.isArray(state.items) ? [...state.items] : [];
  if (item) {
    items.push(item);
  }
  state.items = items;
  return { items, count: items.length };
}
""",
    "typescript": """// Накопление элементов в state между вызовами ноды.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const item = args.item;
  const items = Array.isArray(state.items) ? [...(state.items as unknown[])] : [];
  if (item) {
    items.push(item);
  }
  state.items = items;
  return { items, count: items.length };
}
""",
    "go": """package main

// Накопление элементов в state между вызовами ноды.
func run(args map[string]any, state map[string]any) (any, error) {
    items := []any{}
    if existing, ok := state["items"].([]any); ok {
        items = append(items, existing...)
    }
    if item, ok := args["item"]; ok && item != nil && item != "" {
        items = append(items, item)
    }
    state["items"] = items
    return map[string]any{"items": items, "count": len(items)}, nil
}
""",
    "csharp": """using System.Collections.Generic;
using System.Threading.Tasks;

// Накопление элементов в state между вызовами ноды.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var items = new List<object?>();
    // runner нормализует JSON в CLR-типы: массивы state — List<object?>, не JsonElement.
    if (state.TryGetValue("items", out var existing) && existing is List<object?> arr)
    {
        items.AddRange(arr);
    }
    if (args.TryGetValue("item", out var item) && item is not null && item.ToString() != "")
    {
        items.Add(item);
    }
    state["items"] = items;
    return new Dictionary<string, object?> { ["items"] = items, ["count"] = items.Count };
}
""",
}

_TEXT_MARKDOWN_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Markdown-форматирование через LLM-capability платформы:
# сырой текст превращается в структурированный markdown.
async def run(args, state):
    raw = args.get("text") or "первая задача\\nвторая задача\\nтретья задача"
    result = await text.format_markdown(text=raw)
    state["formatted_markdown"] = result["markdown"]
    return result
""",
    "javascript": """// Markdown-форматирование через LLM-capability платформы.
async function run(args, state) {
  const raw = args.text || "первая задача\\nвторая задача\\nтретья задача";
  const result = await text.format_markdown({ text: raw });
  state.formatted_markdown = result.markdown;
  return result;
}
""",
    "typescript": """// Markdown-форматирование через LLM-capability платформы.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const raw = (args.text as string) || "первая задача\\nвторая задача\\nтретья задача";
  const result = await text.format_markdown({ text: raw });
  state.formatted_markdown = (result as { markdown?: string }).markdown;
  return result;
}
""",
    "go": """package main

import "fmt"

// Markdown-форматирование через LLM-capability платформы.
func run(args map[string]any, state map[string]any) (any, error) {
    raw, _ := args["text"].(string)
    if raw == "" {
        raw = "первая задача\\nвторая задача\\nтретья задача"
    }
    result, err := text.FormatMarkdown(map[string]any{"text": raw})
    if err != nil {
        return nil, err
    }
    obj, ok := result.(map[string]any)
    if !ok {
        return nil, fmt.Errorf("unexpected response type %T", result)
    }
    state["formatted_markdown"] = obj["markdown"]
    return obj, nil
}
""",
    "csharp": """using System.Collections.Generic;
using System.Threading.Tasks;

// Markdown-форматирование через LLM-capability платформы.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var raw = args.TryGetValue("text", out var t) && t is string ts && ts.Length > 0
        ? ts
        : "первая задача\\nвторая задача\\nтретья задача";
    var result = (Dictionary<string, object?>) (await text.FormatMarkdown(new Dictionary<string, object?> {
        ["text"] = raw,
    }))!;
    state["formatted_markdown"] = result["markdown"];
    return result;
}
""",
}


_RAG_PIPELINE_CODE: dict[CapabilityLanguage, str] = {
    "python": """import json

# RAG-пайплайн: своя база знаний из кода ноды.
# create_namespace -> ingest_text -> search — полный цикл за один прогон.
async def run(args, state):
    namespace = args.get("namespace") or "my-knowledge"
    created = await rag.create_namespace(
        name=namespace,
        description="Знания, собранные flow",
    )
    text = args.get("text") or "Платформа умеет индексировать документы и искать по смыслу."
    ingested = await rag.ingest_text(
        namespace_id=created["name"],
        collection_id="docs",
        text=text,
        document_name="notes.txt",
    )
    found = await rag.search(
        namespace_id=created["name"],
        collection_id="docs",
        query=args.get("query") or "что умеет платформа",
        limit=3,
    )
    state["rag_document_id"] = ingested["document_id"]
    state["rag_search"] = found
    return {"namespace": created["name"], "ingest_status": ingested["status"], "search": found}
""",
    "javascript": """// RAG-пайплайн: своя база знаний из кода ноды.
async function run(args, state) {
  const namespace = args.namespace || "my-knowledge";
  const created = await rag.create_namespace({
    name: namespace,
    description: "Знания, собранные flow",
  });
  const text = args.text || "Платформа умеет индексировать документы и искать по смыслу.";
  const ingested = await rag.ingest_text({
    namespace_id: created.name,
    collection_id: "docs",
    text,
    document_name: "notes.txt",
  });
  const found = await rag.search({
    namespace_id: created.name,
    collection_id: "docs",
    query: args.query || "что умеет платформа",
    limit: 3,
  });
  state.rag_document_id = ingested.document_id;
  state.rag_search = found;
  return { namespace: created.name, ingest_status: ingested.status, search: found };
}
""",
    "typescript": """// RAG-пайплайн: своя база знаний из кода ноды.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const namespace = (args.namespace as string) || "my-knowledge";
  const created = await rag.create_namespace({
    name: namespace,
    description: "Знания, собранные flow",
  }) as { name: string };
  const text = (args.text as string) || "Платформа умеет индексировать документы и искать по смыслу.";
  const ingested = await rag.ingest_text({
    namespace_id: created.name,
    collection_id: "docs",
    text,
    document_name: "notes.txt",
  }) as { document_id: string; status: string };
  const found = await rag.search({
    namespace_id: created.name,
    collection_id: "docs",
    query: (args.query as string) || "что умеет платформа",
    limit: 3,
  });
  state.rag_document_id = ingested.document_id;
  state.rag_search = found;
  return { namespace: created.name, ingest_status: ingested.status, search: found };
}
""",
    "go": """package main

// RAG-пайплайн: своя база знаний из кода ноды.
func run(args map[string]any, state map[string]any) (any, error) {
    namespace, _ := args["namespace"].(string)
    if namespace == "" {
        namespace = "my-knowledge"
    }
    created, err := rag.CreateNamespace(map[string]any{
        "name": namespace,
        "description": "Знания, собранные flow",
    })
    if err != nil {
        return nil, err
    }
    ns := created.(map[string]any)["name"].(string)
    text, _ := args["text"].(string)
    if text == "" {
        text = "Платформа умеет индексировать документы и искать по смыслу."
    }
    ingested, err := rag.IngestText(map[string]any{
        "namespace_id": ns,
        "collection_id": "docs",
        "text": text,
        "document_name": "notes.txt",
    })
    if err != nil {
        return nil, err
    }
    query, _ := args["query"].(string)
    if query == "" {
        query = "что умеет платформа"
    }
    found, err := rag.Search(map[string]any{
        "namespace_id": ns,
        "collection_id": "docs",
        "query": query,
        "limit": 3,
    })
    if err != nil {
        return nil, err
    }
    ingObj := ingested.(map[string]any)
    state["rag_document_id"] = ingObj["document_id"]
    state["rag_search"] = found
    return map[string]any{"namespace": ns, "ingest_status": ingObj["status"], "search": found}, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Threading.Tasks;

// RAG-пайплайн: своя база знаний из кода ноды.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var ns = args.TryGetValue("namespace", out var nsv) && nsv is string s0 && s0.Length > 0 ? s0 : "my-knowledge";
    var created = (Dictionary<string, object?>) (await rag.CreateNamespace(new Dictionary<string, object?> {
        ["name"] = ns,
        ["description"] = "Знания, собранные flow",
    }))!;
    var nsName = created["name"]?.ToString() ?? ns;
    var text = args.TryGetValue("text", out var tv) && tv is string s1 && s1.Length > 0
        ? s1
        : "Платформа умеет индексировать документы и искать по смыслу.";
    var ingested = (Dictionary<string, object?>) (await rag.IngestText(new Dictionary<string, object?> {
        ["namespace_id"] = nsName,
        ["collection_id"] = "docs",
        ["text"] = text,
        ["document_name"] = "notes.txt",
    }))!;
    var query = args.TryGetValue("query", out var qv) && qv is string s2 && s2.Length > 0 ? s2 : "что умеет платформа";
    var found = await rag.Search(new Dictionary<string, object?> {
        ["namespace_id"] = nsName,
        ["collection_id"] = "docs",
        ["query"] = query,
        ["limit"] = 3,
    });
    state["rag_document_id"] = ingested["document_id"];
    state["rag_search"] = found;
    return new Dictionary<string, object?> {
        ["namespace"] = nsName,
        ["ingest_status"] = ingested["status"],
        ["search"] = found,
    };
}
""",
}

_FILES_READ_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Чтение файлов, приложенных к flow: state.files заполняется платформой,
# когда пользователь прикрепляет файлы к сессии или они созданы нодами.
async def run(args, state):
    file_ids = [f["file_id"] for f in state.get("files") or [] if f.get("file_id")]
    if not file_ids:
        return {"texts": [], "count": 0}
    read = await files.read(file_ids=file_ids)
    texts = []
    for entry in read["files"]:
        for item in entry.get("results") or []:
            texts.append(item.get("result") or "")
    state["file_texts"] = texts
    return {"texts": texts, "count": len(texts)}
""",
    "javascript": """// Чтение файлов, приложенных к flow (state.files заполняется платформой).
async function run(args, state) {
  const fileIds = (state.files || []).map((f) => f.file_id).filter(Boolean);
  if (fileIds.length === 0) {
    return { texts: [], count: 0 };
  }
  const read = await files.read({ file_ids: fileIds });
  const texts = [];
  for (const entry of read.files) {
    for (const item of entry.results || []) {
      texts.push(item.result || "");
    }
  }
  state.file_texts = texts;
  return { texts, count: texts.length };
}
""",
    "typescript": """// Чтение файлов, приложенных к flow (state.files заполняется платформой).
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const entries = (state.files as Array<{ file_id?: string }>) || [];
  const fileIds = entries.map((f) => f.file_id).filter(Boolean) as string[];
  if (fileIds.length === 0) {
    return { texts: [] as string[], count: 0 };
  }
  const read = await files.read({ file_ids: fileIds }) as {
    files: Array<{ results?: Array<{ result?: string }> }>;
  };
  const texts: string[] = [];
  for (const entry of read.files) {
    for (const item of entry.results || []) {
      texts.push(item.result || "");
    }
  }
  state.file_texts = texts;
  return { texts, count: texts.length };
}
""",
    "go": """package main

// Чтение файлов, приложенных к flow (state.files заполняется платформой).
func run(args map[string]any, state map[string]any) (any, error) {
    fileIds := []string{}
    if raw, ok := state["files"].([]any); ok {
        for _, item := range raw {
            if obj, ok := item.(map[string]any); ok {
                if id, ok := obj["file_id"].(string); ok && id != "" {
                    fileIds = append(fileIds, id)
                }
            }
        }
    }
    texts := []string{}
    if len(fileIds) > 0 {
        ids := make([]any, len(fileIds))
        for i, id := range fileIds {
            ids[i] = id
        }
        read, err := files.Read(map[string]any{"file_ids": ids})
        if err != nil {
            return nil, err
        }
        if arr, ok := read.(map[string]any)["files"].([]any); ok {
            for _, entry := range arr {
                results, _ := entry.(map[string]any)["results"].([]any)
                for _, r := range results {
                    if text, ok := r.(map[string]any)["result"].(string); ok {
                        texts = append(texts, text)
                    }
                }
            }
        }
    }
    state["file_texts"] = texts
    return map[string]any{"texts": texts, "count": len(texts)}, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Чтение файлов, приложенных к flow (state.files заполняется платформой).
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var fileIds = new List<object?>();
    if (state.TryGetValue("files", out var rawFiles) && rawFiles is IEnumerable<object> arr)
    {
        foreach (var item in arr)
        {
            if (item is Dictionary<string, object?> obj && obj.TryGetValue("file_id", out var id) && id is string s && s.Length > 0)
            {
                fileIds.Add(s);
            }
        }
    }
    var texts = new List<string>();
    if (fileIds.Count > 0)
    {
        var read = (Dictionary<string, object?>) (await files.Read(new Dictionary<string, object?> {
            ["file_ids"] = fileIds,
        }))!;
        if (read.TryGetValue("files", out var filesArr) && filesArr is IEnumerable<object> entries)
        {
            foreach (var entry in entries)
            {
                if (entry is not Dictionary<string, object?> eo) continue;
                if (!eo.TryGetValue("results", out var results) || results is not IEnumerable<object> rows) continue;
                foreach (var row in rows)
                {
                    if (row is Dictionary<string, object?> ro && ro.TryGetValue("result", out var text) && text is string ts)
                    {
                        texts.Add(ts);
                    }
                }
            }
        }
    }
    state["file_texts"] = texts;
    return new Dictionary<string, object?> { ["texts"] = texts, ["count"] = texts.Count };
}
""",
}

_LLM_COMPLETE_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Свободный LLM-запрос через llm.complete: prompt + опциональная системная
# инструкция. Биллинг и выбор модели — на стороне платформы, ключи в коде не нужны.
async def run(args, state):
    prompt = args.get("prompt") or (state.get("content") or "")
    if not prompt:
        raise ValueError("Передайте prompt в входы ноды или content в state")
    result = await llm.complete(
        prompt=prompt,
        system=args.get("system") or "Отвечай кратко и по делу",
    )
    state["answer"] = result["text"]
    return result
""",
    "javascript": """// Свободный LLM-запрос через llm.complete: prompt + опциональная системная инструкция.
async function run(args, state) {
  const prompt = args.prompt || state.content || "";
  if (!prompt) {
    throw new Error("Передайте prompt в входы ноды или content в state");
  }
  const result = await llm.complete({
    prompt,
    system: args.system || "Отвечай кратко и по делу",
  });
  state.answer = result.text;
  return result;
}
""",
    "typescript": """// Свободный LLM-запрос через llm.complete: prompt + опциональная системная инструкция.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const prompt = (args.prompt as string) || (state.content as string) || "";
  if (!prompt) {
    throw new Error("Передайте prompt в входы ноды или content в state");
  }
  const result = await llm.complete({
    prompt,
    system: (args.system as string) || "Отвечай кратко и по делу",
  }) as { text: string };
  state.answer = result.text;
  return result;
}
""",
    "go": """package main

import "errors"

// Свободный LLM-запрос через llm.complete: prompt + опциональная системная инструкция.
func run(args map[string]any, state map[string]any) (any, error) {
    prompt, _ := args["prompt"].(string)
    if prompt == "" {
        prompt, _ = state["content"].(string)
    }
    if prompt == "" {
        return nil, errors.New("Передайте prompt в входы ноды или content в state")
    }
    system, _ := args["system"].(string)
    if system == "" {
        system = "Отвечай кратко и по делу"
    }
    result, err := llm.Complete(map[string]any{
        "prompt": prompt,
        "system": system,
    })
    if err != nil {
        return nil, err
    }
    obj := result.(map[string]any)
    state["answer"] = obj["text"]
    return obj, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Threading.Tasks;

// Свободный LLM-запрос через llm.complete: prompt + опциональная системная инструкция.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var prompt = args.TryGetValue("prompt", out var pv) && pv is string s0 && s0.Length > 0 ? s0 : "";
    if (prompt.Length == 0 && state.TryGetValue("content", out var cv) && cv is string sc)
    {
        prompt = sc;
    }
    if (prompt.Length == 0)
    {
        throw new InvalidOperationException("Передайте prompt в входы ноды или content в state");
    }
    var system = args.TryGetValue("system", out var sv) && sv is string s1 && s1.Length > 0
        ? s1
        : "Отвечай кратко и по делу";
    var result = (Dictionary<string, object?>) (await llm.Complete(new Dictionary<string, object?> {
        ["prompt"] = prompt,
        ["system"] = system,
    }))!;
    state["answer"] = result["text"];
    return result;
}
""",
}

_TEXT_SUMMARIZE_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Сжатие длинного текста через LLM-capability платформы.
# Биллинг и выбор модели — на стороне платформы, код ноды не знает ключей.
async def run(args, state):
    source = args.get("text") or (state.get("content") or "")
    if not source:
        raise ValueError("Передайте text в входы ноды или content в state")
    result = await text.summarize(
        text=source,
        instruction=args.get("instruction") or "Сожми до трёх предложений",
    )
    state["summary"] = result["summary"]
    return result
""",
    "javascript": """// Сжатие длинного текста через LLM-capability платформы.
async function run(args, state) {
  const source = args.text || state.content || "";
  if (!source) {
    throw new Error("Передайте text в входы ноды или content в state");
  }
  const result = await text.summarize({
    text: source,
    instruction: args.instruction || "Сожми до трёх предложений",
  });
  state.summary = result.summary;
  return result;
}
""",
    "typescript": """// Сжатие длинного текста через LLM-capability платформы.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const source = (args.text as string) || (state.content as string) || "";
  if (!source) {
    throw new Error("Передайте text в входы ноды или content в state");
  }
  const result = await text.summarize({
    text: source,
    instruction: (args.instruction as string) || "Сожми до трёх предложений",
  }) as { summary: string };
  state.summary = result.summary;
  return result;
}
""",
    "go": """package main

import "errors"

// Сжатие длинного текста через LLM-capability платформы.
func run(args map[string]any, state map[string]any) (any, error) {
    source, _ := args["text"].(string)
    if source == "" {
        source, _ = state["content"].(string)
    }
    if source == "" {
        return nil, errors.New("Передайте text в входы ноды или content в state")
    }
    instruction, _ := args["instruction"].(string)
    if instruction == "" {
        instruction = "Сожми до трёх предложений"
    }
    result, err := text.Summarize(map[string]any{
        "text": source,
        "instruction": instruction,
    })
    if err != nil {
        return nil, err
    }
    obj := result.(map[string]any)
    state["summary"] = obj["summary"]
    return obj, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Threading.Tasks;

// Сжатие длинного текста через LLM-capability платформы.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var source = args.TryGetValue("text", out var tv) && tv is string s0 && s0.Length > 0 ? s0 : "";
    if (source.Length == 0 && state.TryGetValue("content", out var cv) && cv is string sc)
    {
        source = sc;
    }
    if (source.Length == 0)
    {
        throw new InvalidOperationException("Передайте text в входы ноды или content в state");
    }
    var instruction = args.TryGetValue("instruction", out var iv) && iv is string s1 && s1.Length > 0
        ? s1
        : "Сожми до трёх предложений";
    var result = (Dictionary<string, object?>) (await text.Summarize(new Dictionary<string, object?> {
        ["text"] = source,
        ["instruction"] = instruction,
    }))!;
    state["summary"] = result["summary"];
    return result;
}
""",
}

_CHANNEL_NOTIFY_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Сообщение пользователю в чат прямо из кода ноды.
# Кнопки превращают сообщение в интерактив: выбор пользователя вернётся в flow.
async def run(args, state):
    text = args.get("text") or "Нода завершила обработку"
    buttons = args.get("buttons") or []
    if buttons:
        sent = await channel.send_with_buttons(content=text, buttons=buttons)
    else:
        sent = await channel.send(content=text)
    state["notified"] = True
    return sent
""",
    "javascript": """// Сообщение пользователю в чат прямо из кода ноды.
async function run(args, state) {
  const text = args.text || "Нода завершила обработку";
  const buttons = args.buttons || [];
  const sent = buttons.length > 0
    ? await channel.send_with_buttons({ content: text, buttons })
    : await channel.send({ content: text });
  state.notified = true;
  return sent;
}
""",
    "typescript": """// Сообщение пользователю в чат прямо из кода ноды.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const text = (args.text as string) || "Нода завершила обработку";
  const buttons = (args.buttons as string[]) || [];
  const sent = buttons.length > 0
    ? await channel.send_with_buttons({ content: text, buttons })
    : await channel.send({ content: text });
  state.notified = true;
  return sent;
}
""",
    "go": """package main

// Сообщение пользователю в чат прямо из кода ноды.
func run(args map[string]any, state map[string]any) (any, error) {
    text, _ := args["text"].(string)
    if text == "" {
        text = "Нода завершила обработку"
    }
    var sent any
    var err error
    if raw, ok := args["buttons"].([]any); ok && len(raw) > 0 {
        sent, err = channel.SendWithButtons(map[string]any{"content": text, "buttons": raw})
    } else {
        sent, err = channel.Send(map[string]any{"content": text})
    }
    if err != nil {
        return nil, err
    }
    state["notified"] = true
    return sent, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Сообщение пользователю в чат прямо из кода ноды.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var text = args.TryGetValue("text", out var tv) && tv is string s0 && s0.Length > 0 ? s0 : "Нода завершила обработку";
    object? sent;
    if (args.TryGetValue("buttons", out var bv) && bv is IEnumerable<object> buttons && buttons.Any())
    {
        sent = await channel.SendWithButtons(new Dictionary<string, object?> {
            ["content"] = text,
            ["buttons"] = buttons.ToList(),
        });
    }
    else
    {
        sent = await channel.Send(new Dictionary<string, object?> { ["content"] = text });
    }
    state["notified"] = true;
    return sent;
}
""",
}


_TABLES_SQL_CODE: dict[CapabilityLanguage, str] = {
    "python": """# SQL-аналитика в DataTable: SQLite-таблица внутри платформы,
# вставка строк и агрегирующий запрос одной нодой.
# session_id в state всегда в формате flow_id:context_id (контракт платформы).
async def run(args, state):
    session_id = state.get("session_id") or ""
    flow_id = session_id.split(":", 1)[0]
    created = await tables.create(
        original_name="sales-report.sqlite",
        scope="flow_session",
        flow_id=flow_id,
        session_id=session_id,
        tables=[{
            "name": "sales",
            "columns": [
                {"name": "product", "column_type": "text"},
                {"name": "price", "column_type": "real"},
                {"name": "qty", "column_type": "integer"},
            ],
        }],
    )
    file_id = created["file_id"]
    await tables.insert(file_id=file_id, table_name="sales", rows=[
        {"product": "Pro", "price": 1990.0, "qty": 3},
        {"product": "Team", "price": 4990.0, "qty": 1},
        {"product": "Pro", "price": 1990.0, "qty": 2},
    ])
    result = await tables.query(
        file_id=file_id,
        sql="SELECT product, SUM(price * qty) AS revenue FROM sales GROUP BY product ORDER BY revenue DESC",
    )
    state["sales_table_file_id"] = file_id
    return result
""",
    "javascript": """// SQL-аналитика в DataTable: SQLite-таблица внутри платформы,
// вставка строк и агрегирующий запрос одной нодой.
// session_id в state всегда в формате flow_id:context_id (контракт платформы).
async function run(args, state) {
  const sessionId = state.session_id || "";
  const flowId = sessionId.split(":")[0];
  const created = await tables.create({
    original_name: "sales-report.sqlite",
    scope: "flow_session",
    flow_id: flowId,
    session_id: sessionId,
    tables: [{
      name: "sales",
      columns: [
        { name: "product", column_type: "text" },
        { name: "price", column_type: "real" },
        { name: "qty", column_type: "integer" },
      ],
    }],
  });
  const fileId = created.file_id;
  await tables.insert({
    file_id: fileId,
    table_name: "sales",
    rows: [
      { product: "Pro", price: 1990.0, qty: 3 },
      { product: "Team", price: 4990.0, qty: 1 },
      { product: "Pro", price: 1990.0, qty: 2 },
    ],
  });
  const result = await tables.query({
    file_id: fileId,
    sql: "SELECT product, SUM(price * qty) AS revenue FROM sales GROUP BY product ORDER BY revenue DESC",
  });
  state.sales_table_file_id = fileId;
  return result;
}
""",
    "typescript": """// SQL-аналитика в DataTable: SQLite-таблица внутри платформы,
// вставка строк и агрегирующий запрос одной нодой.
// session_id в state всегда в формате flow_id:context_id (контракт платформы).
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const sessionId = (state.session_id as string) || "";
  const flowId = sessionId.split(":")[0];
  const created = await tables.create({
    original_name: "sales-report.sqlite",
    scope: "flow_session",
    flow_id: flowId,
    session_id: sessionId,
    tables: [{
      name: "sales",
      columns: [
        { name: "product", column_type: "text" },
        { name: "price", column_type: "real" },
        { name: "qty", column_type: "integer" },
      ],
    }],
  });
  const fileId = (created as { file_id?: string }).file_id;
  await tables.insert({
    file_id: fileId,
    table_name: "sales",
    rows: [
      { product: "Pro", price: 1990.0, qty: 3 },
      { product: "Team", price: 4990.0, qty: 1 },
      { product: "Pro", price: 1990.0, qty: 2 },
    ],
  });
  const result = await tables.query({
    file_id: fileId,
    sql: "SELECT product, SUM(price * qty) AS revenue FROM sales GROUP BY product ORDER BY revenue DESC",
  });
  state.sales_table_file_id = fileId;
  return result;
}
""",
    "go": """package main

import (
    "fmt"
    "strings"
)

// SQL-аналитика в DataTable: SQLite-таблица внутри платформы.
// session_id в state всегда в формате flow_id:context_id (контракт платформы).
func run(args map[string]any, state map[string]any) (any, error) {
    sessionId, _ := state["session_id"].(string)
    flowId := sessionId
    if idx := strings.Index(sessionId, ":"); idx >= 0 {
        flowId = sessionId[:idx]
    }
    created, err := tables.Create(map[string]any{
        "original_name": "sales-report.sqlite",
        "scope":         "flow_session",
        "flow_id":       flowId,
        "session_id":    sessionId,
        "tables": []any{
            map[string]any{
                "name": "sales",
                "columns": []any{
                    map[string]any{"name": "product", "column_type": "text"},
                    map[string]any{"name": "price", "column_type": "real"},
                    map[string]any{"name": "qty", "column_type": "integer"},
                },
            },
        },
    })
    if err != nil {
        return nil, err
    }
    createdObj, ok := created.(map[string]any)
    if !ok {
        return nil, fmt.Errorf("unexpected response type %T", created)
    }
    fileId, _ := createdObj["file_id"].(string)
    _, err = tables.Insert(map[string]any{
        "file_id":    fileId,
        "table_name": "sales",
        "rows": []any{
            map[string]any{"product": "Pro", "price": 1990.0, "qty": 3},
            map[string]any{"product": "Team", "price": 4990.0, "qty": 1},
            map[string]any{"product": "Pro", "price": 1990.0, "qty": 2},
        },
    })
    if err != nil {
        return nil, err
    }
    result, err := tables.Query(map[string]any{
        "file_id": fileId,
        "sql":     "SELECT product, SUM(price * qty) AS revenue FROM sales GROUP BY product ORDER BY revenue DESC",
    })
    if err != nil {
        return nil, err
    }
    state["sales_table_file_id"] = fileId
    return result, nil
}
""",
    "csharp": """using System.Collections.Generic;
using System.Threading.Tasks;

// SQL-аналитика в DataTable: SQLite-таблица внутри платформы.
// session_id в state всегда в формате flow_id:context_id (контракт платформы).
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var sessionId = state.TryGetValue("session_id", out var rawSession) && rawSession is string s ? s : "";
    var flowId = sessionId.Contains(":") ? sessionId.Split(':', 2)[0] : sessionId;
    var created = (Dictionary<string, object?>)(await tables.Create(new Dictionary<string, object?> {
        ["original_name"] = "sales-report.sqlite",
        ["scope"] = "flow_session",
        ["flow_id"] = flowId,
        ["session_id"] = sessionId,
        ["tables"] = new List<object?> {
            new Dictionary<string, object?> {
                ["name"] = "sales",
                ["columns"] = new List<object?> {
                    new Dictionary<string, object?> { ["name"] = "product", ["column_type"] = "text" },
                    new Dictionary<string, object?> { ["name"] = "price", ["column_type"] = "real" },
                    new Dictionary<string, object?> { ["name"] = "qty", ["column_type"] = "integer" },
                },
            },
        },
    }))!;
    var fileId = created["file_id"] as string;
    await tables.Insert(new Dictionary<string, object?> {
        ["file_id"] = fileId,
        ["table_name"] = "sales",
        ["rows"] = new List<object?> {
            new Dictionary<string, object?> { ["product"] = "Pro", ["price"] = 1990.0, ["qty"] = 3 },
            new Dictionary<string, object?> { ["product"] = "Team", ["price"] = 4990.0, ["qty"] = 1 },
            new Dictionary<string, object?> { ["product"] = "Pro", ["price"] = 1990.0, ["qty"] = 2 },
        },
    });
    var result = await tables.Query(new Dictionary<string, object?> {
        ["file_id"] = fileId,
        ["sql"] = "SELECT product, SUM(price * qty) AS revenue FROM sales GROUP BY product ORDER BY revenue DESC",
    });
    state["sales_table_file_id"] = fileId;
    return result;
}
""",
}

_DATA_VALIDATE_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Валидация входящего заказа через pydantic: невалидные данные
# возвращают структурированный ответ вместо падения ноды.
# TypeAdapter(list[OrderItem]) вычисляется сразу — в отличие от lazy-аннотаций
# вложенных моделей, которые sandbox не резолвит (компиляция с future annotations).
from pydantic import BaseModel, Field, TypeAdapter, ValidationError


class OrderItem(BaseModel):
    sku: str = Field(min_length=1)
    qty: int = Field(gt=0)
    price: float = Field(ge=0)


_ITEMS_ADAPTER = TypeAdapter(list[OrderItem])


async def run(args, state):
    raw = args.get("order") or {
        "customer": "ООО Ромашка",
        "items": [
            {"sku": "pro-monthly", "qty": 3, "price": 1990.0},
            {"sku": "support", "qty": 1, "price": 5000.0},
        ],
    }
    customer = raw.get("customer") if isinstance(raw, dict) else None
    if not isinstance(customer, str) or not customer.strip():
        return {"valid": False, "first_error": "customer: non-empty string required"}
    items_raw = raw.get("items") if isinstance(raw, dict) else None
    if not isinstance(items_raw, list) or len(items_raw) == 0:
        return {"valid": False, "first_error": "items: non-empty array required"}
    try:
        items = _ITEMS_ADAPTER.validate_python(items_raw)
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {}
        return {
            "valid": False,
            "error_count": exc.error_count(),
            "first_error": str(first.get("msg", "invalid")),
        }
    total = round(sum(item.qty * item.price for item in items), 2)
    state["last_order_total"] = total
    return {
        "valid": True,
        "customer": customer,
        "total": total,
        "positions": len(items),
    }
""",
    "javascript": """// Валидация входящего заказа через zod: невалидные данные
// возвращают структурированный ответ вместо падения ноды.
import { z } from 'zod';

const OrderItem = z.object({
  sku: z.string().min(1),
  qty: z.number().int(),
  price: z.number(),
});
const Order = z.object({
  customer: z.string().min(1),
  items: z.array(OrderItem).min(1),
});

async function run(args, state) {
  const raw = args.order || {
    customer: "ООО Ромашка",
    items: [
      { sku: "pro-monthly", qty: 3, price: 1990.0 },
      { sku: "support", qty: 1, price: 5000.0 },
    ],
  };
  const parsed = Order.safeParse(raw);
  if (!parsed.success) {
    const issues = parsed.error.issues;
    return {
      valid: false,
      error_count: issues.length,
      first_error: issues.length > 0 ? issues[0].message : "invalid",
    };
  }
  const total = parsed.data.items.reduce((sum, item) => sum + item.qty * item.price, 0);
  state.last_order_total = total;
  return { valid: true, customer: parsed.data.customer, total, positions: parsed.data.items.length };
}
""",
    "typescript": """// Валидация входящего заказа через zod: невалидные данные
// возвращают структурированный ответ вместо падения ноды.
import { z } from 'zod';

const OrderItem = z.object({
  sku: z.string().min(1),
  qty: z.number().int(),
  price: z.number(),
});
const Order = z.object({
  customer: z.string().min(1),
  items: z.array(OrderItem).min(1),
});

async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const raw = (args.order as object) || {
    customer: "ООО Ромашка",
    items: [
      { sku: "pro-monthly", qty: 3, price: 1990.0 },
      { sku: "support", qty: 1, price: 5000.0 },
    ],
  };
  const parsed = Order.safeParse(raw);
  if (!parsed.success) {
    const issues = parsed.error.issues;
    return {
      valid: false,
      error_count: issues.length,
      first_error: issues.length > 0 ? issues[0].message : "invalid",
    };
  }
  const total = parsed.data.items.reduce((sum, item) => sum + item.qty * item.price, 0);
  state.last_order_total = total;
  return { valid: true, customer: parsed.data.customer, total, positions: parsed.data.items.length };
}
""",
    "go": """package main

import "fmt"

// Валидация входящего заказа: ручная проверка контракта,
// структурированный ответ вместо падения ноды.
func run(args map[string]any, state map[string]any) (any, error) {
    asFloat := func(v any) (float64, bool) {
        switch n := v.(type) {
        case float64:
            return n, true
        case int:
            return float64(n), true
        case int64:
            return float64(n), true
        }
        return 0, false
    }
    invalid := func(msg string) (any, error) {
        return map[string]any{"valid": false, "first_error": msg}, nil
    }
    raw, ok := args["order"].(map[string]any)
    if !ok {
        raw = map[string]any{
            "customer": "ООО Ромашка",
            "items": []any{
                map[string]any{"sku": "pro-monthly", "qty": 3, "price": 1990.0},
                map[string]any{"sku": "support", "qty": 1, "price": 5000.0},
            },
        }
    }
    customer, ok := raw["customer"].(string)
    if !ok || customer == "" {
        return invalid("customer: non-empty string required")
    }
    items, ok := raw["items"].([]any)
    if !ok || len(items) == 0 {
        return invalid("items: non-empty array required")
    }
    total := 0.0
    for i, entry := range items {
        item, ok := entry.(map[string]any)
        if !ok {
            return invalid(fmt.Sprintf("items[%d]: must be an object", i))
        }
        if _, okSku := item["sku"].(string); !okSku {
            return invalid(fmt.Sprintf("items[%d].sku: string required", i))
        }
        qty, okQty := asFloat(item["qty"])
        price, okPrice := asFloat(item["price"])
        if !okQty || !okPrice {
            return invalid(fmt.Sprintf("items[%d]: qty and price must be numbers", i))
        }
        total += qty * price
    }
    state["last_order_total"] = total
    return map[string]any{"valid": true, "customer": customer, "total": total, "positions": len(items)}, nil
}
""",
    "csharp": """using System.Collections.Generic;
using System.Threading.Tasks;

// Валидация входящего заказа: проверка контракта вручную,
// структурированный ответ вместо падения ноды.
// runner нормализует JSON в CLR-типы: объекты — Dictionary, массивы — List.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    static double? AsDouble(object? v)
    {
        if (v is int i) return i;
        if (v is long l) return l;
        if (v is double d) return d;
        if (v is float f) return f;
        return null;
    }

    Dictionary<string, object?> Invalid(string msg)
    {
        return new Dictionary<string, object?> { ["valid"] = false, ["first_error"] = msg };
    }

    if (!args.TryGetValue("order", out var rawObj) || rawObj is not Dictionary<string, object?> raw)
    {
        raw = new Dictionary<string, object?> {
            ["customer"] = "ООО Ромашка",
            ["items"] = new List<object?> {
                new Dictionary<string, object?> { ["sku"] = "pro-monthly", ["qty"] = 3, ["price"] = 1990.0 },
                new Dictionary<string, object?> { ["sku"] = "support", ["qty"] = 1, ["price"] = 5000.0 },
            },
        };
    }
    if (!raw.TryGetValue("customer", out var customerObj) || customerObj is not string customer || customer.Length == 0)
    {
        return Invalid("customer: non-empty string required");
    }
    if (!raw.TryGetValue("items", out var itemsObj) || itemsObj is not List<object?> items || items.Count == 0)
    {
        return Invalid("items: non-empty array required");
    }
    double total = 0.0;
    for (var i = 0; i < items.Count; i++)
    {
        if (items[i] is not Dictionary<string, object?> item)
        {
            return Invalid($"items[{i}]: must be an object");
        }
        if (!item.TryGetValue("sku", out var skuObj) || skuObj is not string)
        {
            return Invalid($"items[{i}].sku: string required");
        }
        var qty = item.TryGetValue("qty", out var qtyObj) ? AsDouble(qtyObj) : null;
        var price = item.TryGetValue("price", out var priceObj) ? AsDouble(priceObj) : null;
        if (qty is null || price is null)
        {
            return Invalid($"items[{i}]: qty and price must be numbers");
        }
        total += qty.Value * price.Value;
    }
    state["last_order_total"] = total;
    return new Dictionary<string, object?> {
        ["valid"] = true,
        ["customer"] = customer,
        ["total"] = total,
        ["positions"] = items.Count,
    };
}
""",
}

_CSV_ETL_CODE: dict[CapabilityLanguage, str] = {
    "python": """# CSV-ETL: разбор csv-текста, агрегация по категориям и markdown-отчёт
# в файловом хранилище — полный цикл подготовки данных одной нодой.
import csv
import io


async def run(args, state):
    csv_text = args.get("csv_text") or (
        "category,product,qty\\nfruit,apple,3\\nveg,carrot,5\\nfruit,banana,2\\nveg,potato,4\\n"
    )
    reader = csv.DictReader(io.StringIO(csv_text))
    totals: dict[str, int] = {}
    rows = 0
    for row in reader:
        category = (row.get("category") or "unknown").strip() or "unknown"
        try:
            qty = int((row.get("qty") or "0").strip())
        except ValueError:
            qty = 0
        totals[category] = totals.get(category, 0) + qty
        rows += 1
    ranking = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    lines = [f"| {category} | {qty} |" for category, qty in ranking]
    report = "# CSV-сводка\\n\\n| Категория | Количество |\\n| --- | --- |\\n" + "\\n".join(lines) + "\\n"
    created = await files.create(content=report, original_name="csv-summary.md", content_mode="markdown")
    state["csv_report_file_id"] = created["file_id"]
    return {
        "rows": rows,
        "ranking": [{"category": category, "qty": qty} for category, qty in ranking],
        "report_file_id": created["file_id"],
    }
""",
    "javascript": """// CSV-ETL: разбор csv-текста, агрегация по категориям и markdown-отчёт
// в файловом хранилище — полный цикл подготовки данных одной нодой.
import { parse } from 'csv-parse/sync';

async function run(args, state) {
  const csvText = args.csv_text || "category,product,qty\\nfruit,apple,3\\nveg,carrot,5\\nfruit,banana,2\\nveg,potato,4\\n";
  const records = parse(csvText, { columns: true, skip_empty_lines: true, trim: true });
  const totals = new Map();
  let rows = 0;
  for (const record of records) {
    const category = (record.category || "unknown").trim() || "unknown";
    const qty = parseInt((record.qty || "0").trim(), 10) || 0;
    totals.set(category, (totals.get(category) || 0) + qty);
    rows += 1;
  }
  const ranking = [...totals.entries()].sort((a, b) => b[1] - a[1]);
  const reportLines = ranking.map(([cat, qty]) => `| ${cat} | ${qty} |`);
  const report = "# CSV-сводка\\n\\n| Категория | Количество |\\n| --- | --- |\\n" + reportLines.join("\\n") + "\\n";
  const created = await files.create({ content: report, original_name: "csv-summary.md", content_mode: "markdown" });
  state.csv_report_file_id = created.file_id;
  return {
    rows,
    ranking: ranking.map(([category, qty]) => ({ category, qty })),
    report_file_id: created.file_id,
  };
}
""",
    "typescript": """// CSV-ETL: разбор csv-текста, агрегация по категориям и markdown-отчёт
// в файловом хранилище — полный цикл подготовки данных одной нодой.
import { parse } from 'csv-parse/sync';

async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const csvText = (args.csv_text as string) || "category,product,qty\\nfruit,apple,3\\nveg,carrot,5\\nfruit,banana,2\\nveg,potato,4\\n";
  const records = parse(csvText, { columns: true, skip_empty_lines: true, trim: true }) as Array<Record<string, string>>;
  const totals = new Map<string, number>();
  let rows = 0;
  for (const record of records) {
    const category = (record.category || "unknown").trim() || "unknown";
    const qty = parseInt((record.qty || "0").trim(), 10) || 0;
    totals.set(category, (totals.get(category) || 0) + qty);
    rows += 1;
  }
  const ranking = [...totals.entries()].sort((a, b) => b[1] - a[1]);
  const reportLines = ranking.map(([cat, qty]) => `| ${cat} | ${qty} |`);
  const report = "# CSV-сводка\\n\\n| Категория | Количество |\\n| --- | --- |\\n" + reportLines.join("\\n") + "\\n";
  const created = await files.create({ content: report, original_name: "csv-summary.md", content_mode: "markdown" });
  state.csv_report_file_id = (created as { file_id?: string }).file_id;
  return {
    rows,
    ranking: ranking.map(([category, qty]) => ({ category, qty })),
    report_file_id: (created as { file_id?: string }).file_id,
  };
}
""",
    "go": """package main

import (
    "encoding/csv"
    "fmt"
    "sort"
    "strconv"
    "strings"
)

// CSV-ETL: разбор csv-текста, агрегация по категориям и markdown-отчёт.
func run(args map[string]any, state map[string]any) (any, error) {
    csvText, _ := args["csv_text"].(string)
    if csvText == "" {
        csvText = "category,product,qty\\nfruit,apple,3\\nveg,carrot,5\\nfruit,banana,2\\nveg,potato,4\\n"
    }
    reader := csv.NewReader(strings.NewReader(csvText))
    records, err := reader.ReadAll()
    if err != nil {
        return nil, fmt.Errorf("csv parse: %w", err)
    }
    totals := map[string]int{}
    rows := 0
    for i, record := range records {
        if i == 0 || len(record) < 3 {
            continue
        }
        category := strings.TrimSpace(record[0])
        if category == "" {
            category = "unknown"
        }
        qty, _ := strconv.Atoi(strings.TrimSpace(record[2]))
        totals[category] += qty
        rows++
    }
    type entry struct {
        Category string
        Qty      int
    }
    ranking := []entry{}
    for cat, qty := range totals {
        ranking = append(ranking, entry{cat, qty})
    }
    sort.Slice(ranking, func(i, j int) bool { return ranking[i].Qty > ranking[j].Qty })
    reportLines := []string{}
    rankingOut := []any{}
    for _, e := range ranking {
        reportLines = append(reportLines, fmt.Sprintf("| %s | %d |", e.Category, e.Qty))
        rankingOut = append(rankingOut, map[string]any{"category": e.Category, "qty": e.Qty})
    }
    report := "# CSV-сводка\\n\\n| Категория | Количество |\\n| --- | --- |\\n" + strings.Join(reportLines, "\\n") + "\\n"
    created, err := files.Create(map[string]any{
        "content":       report,
        "original_name": "csv-summary.md",
        "content_mode":  "markdown",
    })
    if err != nil {
        return nil, err
    }
    createdObj, ok := created.(map[string]any)
    if !ok {
        return nil, fmt.Errorf("unexpected response type %T", created)
    }
    state["csv_report_file_id"] = createdObj["file_id"]
    return map[string]any{"rows": rows, "ranking": rankingOut, "report_file_id": createdObj["file_id"]}, nil
}
""",
    "csharp": """using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// CSV-ETL: разбор csv-текста, агрегация по категориям и markdown-отчёт.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var csvText = args.TryGetValue("csv_text", out var raw) && raw is string s && s.Length > 0
        ? s
        : "category,product,qty\\nfruit,apple,3\\nveg,carrot,5\\nfruit,banana,2\\nveg,potato,4\\n";
    var lines = csvText.Trim().Split('\\n');
    var totals = new Dictionary<string, int>();
    var rows = 0;
    foreach (var line in lines.Skip(1))
    {
        var cells = line.Split(',');
        if (cells.Length < 3) continue;
        var category = cells[0].Trim();
        if (category.Length == 0) category = "unknown";
        if (!int.TryParse(cells[2].Trim(), out var qty)) qty = 0;
        totals[category] = totals.GetValueOrDefault(category, 0) + qty;
        rows++;
    }
    var ranking = totals.OrderByDescending(kv => kv.Value).ToList();
    var report = "# CSV-сводка\\n\\n| Категория | Количество |\\n| --- | --- |\\n"
        + string.Join("\\n", ranking.Select(kv => $"| {kv.Key} | {kv.Value} |")) + "\\n";
    var created = (Dictionary<string, object?>)(await files.Create(new Dictionary<string, object?> {
        ["content"] = report,
        ["original_name"] = "csv-summary.md",
        ["content_mode"] = "markdown",
    }))!;
    state["csv_report_file_id"] = created["file_id"];
    return new Dictionary<string, object?> {
        ["rows"] = rows,
        ["ranking"] = ranking.Select(kv => new Dictionary<string, object?> { ["category"] = kv.Key, ["qty"] = kv.Value }).ToList(),
        ["report_file_id"] = created["file_id"],
    };
}
""",
}


_HTTP_PAGINATION_CODE: dict[CapabilityLanguage, str] = {
    "python": """import json

# Пагинация внешнего API: обход всех страниц с накоплением элементов.
# Паттерн для каталогов, выгрузок и синхронизаций — limit защищает от бесконечного цикла.
async def run(args, state):
    base_url = args.get("url") or "https://api.example.com/items"
    collected = []
    page = 1
    while True:
        response = await http.get(url=f"{base_url}?page={page}&per_page=3", timeout_seconds=10)
        if response["status_code"] != 200:
            raise ValueError(f"pagination stopped on page {page}: HTTP {response['status_code']}")
        body = json.loads(response["body_text"])
        collected.extend(body.get("items") or [])
        if not body.get("has_more"):
            break
        page += 1
        if page > 100:
            raise ValueError("pagination safety limit: more than 100 pages")
    state["items_collected"] = len(collected)
    return {"count": len(collected), "pages": page, "items": collected}
""",
    "javascript": """// Пагинация внешнего API: обход всех страниц с накоплением элементов.
async function run(args, state) {
  const baseUrl = args.url || "https://api.example.com/items";
  const collected = [];
  let page = 1;
  while (true) {
    const response = await http.get({ url: `${baseUrl}?page=${page}&per_page=3`, timeout_seconds: 10 });
    if (response.status_code !== 200) {
      throw new Error(`pagination stopped on page ${page}: HTTP ${response.status_code}`);
    }
    const body = JSON.parse(response.body_text || "{}");
    collected.push(...(body.items || []));
    if (!body.has_more) break;
    page += 1;
    if (page > 100) throw new Error("pagination safety limit: more than 100 pages");
  }
  state.items_collected = collected.length;
  return { count: collected.length, pages: page, items: collected };
}
""",
    "typescript": """// Пагинация внешнего API: обход всех страниц с накоплением элементов.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const baseUrl = (args.url as string) || "https://api.example.com/items";
  const collected: unknown[] = [];
  let page = 1;
  while (true) {
    const response = await http.get({ url: `${baseUrl}?page=${page}&per_page=3`, timeout_seconds: 10 });
    if ((response as { status_code?: number }).status_code !== 200) {
      throw new Error(`pagination stopped on page ${page}: HTTP ${(response as { status_code?: number }).status_code}`);
    }
    const body = JSON.parse((response as { body_text?: string }).body_text || "{}");
    collected.push(...(body.items || []));
    if (!body.has_more) break;
    page += 1;
    if (page > 100) throw new Error("pagination safety limit: more than 100 pages");
  }
  state.items_collected = collected.length;
  return { count: collected.length, pages: page, items: collected };
}
""",
    "go": """package main

import (
    "encoding/json"
    "fmt"
)

// Пагинация внешнего API: обход всех страниц с накоплением элементов.
func run(args map[string]any, state map[string]any) (any, error) {
    baseUrl, _ := args["url"].(string)
    if baseUrl == "" {
        baseUrl = "https://api.example.com/items"
    }
    collected := []any{}
    page := 1
    for {
        response, err := http.Get(map[string]any{
            "url":             fmt.Sprintf("%s?page=%d&per_page=3", baseUrl, page),
            "timeout_seconds": 10,
        })
        if err != nil {
            return nil, err
        }
        obj, ok := response.(map[string]any)
        if !ok {
            return nil, fmt.Errorf("unexpected response type %T", response)
        }
        if fmt.Sprint(obj["status_code"]) != "200" {
            return nil, fmt.Errorf("pagination stopped on page %d: HTTP %v", page, obj["status_code"])
        }
        bodyText, _ := obj["body_text"].(string)
        var body map[string]any
        if err := json.Unmarshal([]byte(bodyText), &body); err != nil {
            return nil, err
        }
        if items, ok := body["items"].([]any); ok {
            collected = append(collected, items...)
        }
        hasMore, _ := body["has_more"].(bool)
        if !hasMore {
            break
        }
        page++
        if page > 100 {
            return nil, fmt.Errorf("pagination safety limit: more than 100 pages")
        }
    }
    state["items_collected"] = len(collected)
    return map[string]any{"count": len(collected), "pages": page, "items": collected}, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Text.Json;
using System.Threading.Tasks;

// Пагинация внешнего API: обход всех страниц с накоплением элементов.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var baseUrl = args.TryGetValue("url", out var raw) && raw is string s && s.Length > 0
        ? s
        : "https://api.example.com/items";
    var collected = new List<object?>();
    var page = 1;
    while (true)
    {
        var response = (Dictionary<string, object?>)(await http.Get(new Dictionary<string, object?> {
            ["url"] = $"{baseUrl}?page={page}&per_page=3",
            ["timeout_seconds"] = 10,
        }))!;
        var status = Convert.ToInt32(response["status_code"]);
        if (status != 200)
        {
            throw new InvalidOperationException($"pagination stopped on page {page}: HTTP {status}");
        }
        var body = JsonSerializer.Deserialize<Dictionary<string, object?>>(
            response["body_text"]?.ToString() ?? "{}"
        ) ?? new Dictionary<string, object?>();
        if (body.TryGetValue("items", out var itemsObj) && itemsObj is JsonElement itemsEl && itemsEl.ValueKind == JsonValueKind.Array)
        {
            foreach (var item in itemsEl.EnumerateArray())
            {
                collected.Add(item);
            }
        }
        if (!body.TryGetValue("has_more", out var moreObj) || moreObj is not JsonElement moreEl || moreEl.ValueKind != JsonValueKind.True)
        {
            break;
        }
        page++;
        if (page > 100)
        {
            throw new InvalidOperationException("pagination safety limit: more than 100 pages");
        }
    }
    state["items_collected"] = collected.Count;
    return new Dictionary<string, object?> { ["count"] = collected.Count, ["pages"] = page, ["items"] = collected };
}
""",
}

_HTTP_RETRY_CODE: dict[CapabilityLanguage, str] = {
    "python": """import asyncio
import json

# Retry с backoff: повторные попытки при transient-сбоях внешнего API.
async def run(args, state):
    base_url = args.get("url") or "https://api.example.com/unstable"
    max_attempts = 5
    last_error = "unknown"
    for attempt in range(1, max_attempts + 1):
        response = await http.get(url=f"{base_url}?attempt={attempt}", timeout_seconds=10)
        if response["status_code"] == 200:
            data = json.loads(response["body_text"])
            state["retry_attempts_used"] = attempt
            return {"attempts": attempt, "data": data}
        last_error = f"HTTP {response['status_code']}"
        await asyncio.sleep(min(0.1 * attempt, 1.0))
    raise ValueError(f"all {max_attempts} attempts failed: {last_error}")
""",
    "javascript": """// Retry с backoff: повторные попытки при transient-сбоях внешнего API.
async function run(args, state) {
  const baseUrl = args.url || "https://api.example.com/unstable";
  const maxAttempts = 5;
  let lastError = "unknown";
  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    const response = await http.get({ url: `${baseUrl}?attempt=${attempt}`, timeout_seconds: 10 });
    if (response.status_code === 200) {
      const data = JSON.parse(response.body_text || "{}");
      state.retry_attempts_used = attempt;
      return { attempts: attempt, data };
    }
    lastError = `HTTP ${response.status_code}`;
    await new Promise((resolve) => setTimeout(resolve, Math.min(100 * attempt, 1000)));
  }
  throw new Error(`all ${maxAttempts} attempts failed: ${lastError}`);
}
""",
    "typescript": """// Retry с backoff: повторные попытки при transient-сбоях внешнего API.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const baseUrl = (args.url as string) || "https://api.example.com/unstable";
  const maxAttempts = 5;
  let lastError = "unknown";
  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    const response = await http.get({ url: `${baseUrl}?attempt=${attempt}`, timeout_seconds: 10 });
    if ((response as { status_code?: number }).status_code === 200) {
      const data = JSON.parse((response as { body_text?: string }).body_text || "{}");
      state.retry_attempts_used = attempt;
      return { attempts: attempt, data };
    }
    lastError = `HTTP ${(response as { status_code?: number }).status_code}`;
    await new Promise((resolve) => setTimeout(resolve, Math.min(100 * attempt, 1000)));
  }
  throw new Error(`all ${maxAttempts} attempts failed: ${lastError}`);
}
""",
    "go": """package main

import (
    "encoding/json"
    "fmt"
    "time"
)

// Retry с backoff: повторные попытки при transient-сбоях внешнего API.
func run(args map[string]any, state map[string]any) (any, error) {
    baseUrl, _ := args["url"].(string)
    if baseUrl == "" {
        baseUrl = "https://api.example.com/unstable"
    }
    maxAttempts := 5
    lastError := "unknown"
    for attempt := 1; attempt <= maxAttempts; attempt++ {
        response, err := http.Get(map[string]any{
            "url":             fmt.Sprintf("%s?attempt=%d", baseUrl, attempt),
            "timeout_seconds": 10,
        })
        if err != nil {
            return nil, err
        }
        obj, ok := response.(map[string]any)
        if !ok {
            return nil, fmt.Errorf("unexpected response type %T", response)
        }
        if fmt.Sprint(obj["status_code"]) == "200" {
            bodyText, _ := obj["body_text"].(string)
            var data map[string]any
            if err := json.Unmarshal([]byte(bodyText), &data); err != nil {
                return nil, err
            }
            state["retry_attempts_used"] = attempt
            return map[string]any{"attempts": attempt, "data": data}, nil
        }
        lastError = fmt.Sprintf("HTTP %v", obj["status_code"])
        time.Sleep(time.Duration(100*attempt) * time.Millisecond)
    }
    return nil, fmt.Errorf("all %d attempts failed: %s", maxAttempts, lastError)
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Text.Json;
using System.Threading.Tasks;

// Retry с backoff: повторные попытки при transient-сбоях внешнего API.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var baseUrl = args.TryGetValue("url", out var raw) && raw is string s && s.Length > 0
        ? s
        : "https://api.example.com/unstable";
    const int maxAttempts = 5;
    var lastError = "unknown";
    for (var attempt = 1; attempt <= maxAttempts; attempt++)
    {
        var response = (Dictionary<string, object?>)(await http.Get(new Dictionary<string, object?> {
            ["url"] = $"{baseUrl}?attempt={attempt}",
            ["timeout_seconds"] = 10,
        }))!;
        var status = Convert.ToInt32(response["status_code"]);
        if (status == 200)
        {
            var data = JsonSerializer.Deserialize<Dictionary<string, object?>>(
                response["body_text"]?.ToString() ?? "{}"
            );
            state["retry_attempts_used"] = attempt;
            return new Dictionary<string, object?> { ["attempts"] = attempt, ["data"] = data };
        }
        lastError = $"HTTP {status}";
        await Task.Delay(Math.Min(100 * attempt, 1000));
    }
    throw new InvalidOperationException($"all {maxAttempts} attempts failed: {lastError}");
}
""",
}


_DATA_GROUP_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Группировка и агрегация: продажи по регионам — сумма, число сделок,
# средний чек и ранжирование. Базовый паттерн аналитики без внешних вызовов.
from collections import defaultdict


async def run(args, state):
    rows = args.get("rows") or [
        {"region": "msk", "amount": 120.0},
        {"region": "spb", "amount": 80.0},
        {"region": "msk", "amount": 200.0},
        {"region": "spb", "amount": 150.0},
        {"region": "nsk", "amount": 90.0},
    ]
    totals: dict[str, float] = defaultdict(float)
    counts: dict[str, int] = defaultdict(int)
    for row in rows:
        region = str(row.get("region") or "unknown")
        try:
            amount = float(row.get("amount") or 0)
        except (TypeError, ValueError):
            amount = 0.0
        totals[region] += amount
        counts[region] += 1
    ranking = sorted(
        (
            {
                "region": region,
                "total": round(totals[region], 2),
                "count": counts[region],
                "average": round(totals[region] / counts[region], 2),
            }
            for region in totals
        ),
        key=lambda item: item["total"],
        reverse=True,
    )
    state["top_region"] = ranking[0]["region"] if ranking else None
    return {"groups": len(ranking), "rows": len(rows), "ranking": ranking}
""",
    "javascript": """// Группировка и агрегация: продажи по регионам — сумма, число сделок,
// средний чек и ранжирование. Базовый паттерн аналитики без внешних вызовов.
async function run(args, state) {
  const rows = args.rows || [
    { region: "msk", amount: 120.0 },
    { region: "spb", amount: 80.0 },
    { region: "msk", amount: 200.0 },
    { region: "spb", amount: 150.0 },
    { region: "nsk", amount: 90.0 },
  ];
  const totals = new Map();
  const counts = new Map();
  for (const row of rows) {
    const region = String(row.region || "unknown");
    const amount = Number(row.amount) || 0;
    totals.set(region, (totals.get(region) || 0) + amount);
    counts.set(region, (counts.get(region) || 0) + 1);
  }
  const ranking = [...totals.keys()]
    .map((region) => ({
      region,
      total: Math.round(totals.get(region) * 100) / 100,
      count: counts.get(region),
      average: Math.round((totals.get(region) / counts.get(region)) * 100) / 100,
    }))
    .sort((a, b) => b.total - a.total);
  state.top_region = ranking.length > 0 ? ranking[0].region : null;
  return { groups: ranking.length, rows: rows.length, ranking };
}
""",
    "typescript": """// Группировка и агрегация: продажи по регионам — сумма, число сделок,
// средний чек и ранжирование. Базовый паттерн аналитики без внешних вызовов.
interface SalesRow {
  region?: string;
  amount?: number;
}

async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const rows = (args.rows as SalesRow[]) || [
    { region: "msk", amount: 120.0 },
    { region: "spb", amount: 80.0 },
    { region: "msk", amount: 200.0 },
    { region: "spb", amount: 150.0 },
    { region: "nsk", amount: 90.0 },
  ];
  const totals = new Map<string, number>();
  const counts = new Map<string, number>();
  for (const row of rows) {
    const region = String(row.region || "unknown");
    const amount = Number(row.amount) || 0;
    totals.set(region, (totals.get(region) || 0) + amount);
    counts.set(region, (counts.get(region) || 0) + 1);
  }
  const ranking = [...totals.keys()]
    .map((region) => ({
      region,
      total: Math.round((totals.get(region) as number) * 100) / 100,
      count: counts.get(region) as number,
      average: Math.round(((totals.get(region) as number) / (counts.get(region) as number)) * 100) / 100,
    }))
    .sort((a, b) => b.total - a.total);
  state.top_region = ranking.length > 0 ? ranking[0].region : null;
  return { groups: ranking.length, rows: rows.length, ranking };
}
""",
    "go": """package main

import (
    "sort"
)

// Группировка и агрегация: продажи по регионам — сумма, число сделок, средний чек.
func run(args map[string]any, state map[string]any) (any, error) {
    rows, ok := args["rows"].([]any)
    if !ok || len(rows) == 0 {
        rows = []any{
            map[string]any{"region": "msk", "amount": 120.0},
            map[string]any{"region": "spb", "amount": 80.0},
            map[string]any{"region": "msk", "amount": 200.0},
            map[string]any{"region": "spb", "amount": 150.0},
            map[string]any{"region": "nsk", "amount": 90.0},
        }
    }
    totals := map[string]float64{}
    counts := map[string]int{}
    for _, raw := range rows {
        row, _ := raw.(map[string]any)
        if row == nil {
            continue
        }
        region, _ := row["region"].(string)
        if region == "" {
            region = "unknown"
        }
        amount, _ := row["amount"].(float64)
        totals[region] += amount
        counts[region]++
    }
    ranking := []any{}
    for region, total := range totals {
        count := counts[region]
        ranking = append(ranking, map[string]any{
            "region":  region,
            "total":   total,
            "count":   count,
            "average": total / float64(count),
        })
    }
    sort.Slice(ranking, func(i, j int) bool {
        return ranking[i].(map[string]any)["total"].(float64) > ranking[j].(map[string]any)["total"].(float64)
    })
    if len(ranking) > 0 {
        state["top_region"] = ranking[0].(map[string]any)["region"]
    }
    return map[string]any{"groups": len(ranking), "rows": len(rows), "ranking": ranking}, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Группировка и агрегация: продажи по регионам — сумма, число сделок, средний чек.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    List<object?> rows;
    if (args.TryGetValue("rows", out var raw) && raw is List<object?> typed && typed.Count > 0)
    {
        rows = typed;
    }
    else
    {
        rows = new List<object?>
        {
            new Dictionary<string, object?> { ["region"] = "msk", ["amount"] = 120.0 },
            new Dictionary<string, object?> { ["region"] = "spb", ["amount"] = 80.0 },
            new Dictionary<string, object?> { ["region"] = "msk", ["amount"] = 200.0 },
            new Dictionary<string, object?> { ["region"] = "spb", ["amount"] = 150.0 },
            new Dictionary<string, object?> { ["region"] = "nsk", ["amount"] = 90.0 },
        };
    }
    var totals = new Dictionary<string, double>();
    var counts = new Dictionary<string, int>();
    foreach (var item in rows)
    {
        if (item is not Dictionary<string, object?> row) continue;
        var region = row.TryGetValue("region", out var r) && r is string rs && rs.Length > 0 ? rs : "unknown";
        var amount = 0.0;
        if (row.TryGetValue("amount", out var a) && a is not null)
        {
            try { amount = Convert.ToDouble(a); } catch { amount = 0.0; }
        }
        totals[region] = totals.GetValueOrDefault(region, 0.0) + amount;
        counts[region] = counts.GetValueOrDefault(region, 0) + 1;
    }
    var ranking = totals
        .Select(kv => new Dictionary<string, object?>
        {
            ["region"] = kv.Key,
            ["total"] = Math.Round(kv.Value, 2),
            ["count"] = counts[kv.Key],
            ["average"] = Math.Round(kv.Value / counts[kv.Key], 2),
        })
        .OrderByDescending(x => (double)x["total"]!)
        .ToList();
    state["top_region"] = ranking.Count > 0 ? ranking[0]["region"] : null;
    return new Dictionary<string, object?>
    {
        ["groups"] = ranking.Count,
        ["rows"] = rows.Count,
        ["ranking"] = ranking,
    };
}
""",
}

_DATA_DEDUPE_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Слияние двух источников с дедупликацией по ключу: контакты primary
# выигрывают конфликты, secondary дополняет — паттерн NETWORKLE-синхронизаций.
async def run(args, state):
    primary = args.get("primary") or [
        {"email": "ann@example.com", "name": "Ann Primary", "phone": "+100"},
        {"email": "bob@example.com", "name": "Bob", "phone": "+101"},
    ]
    secondary = args.get("secondary") or [
        {"email": "ann@example.com", "name": "Ann Secondary", "phone": "+200"},
        {"email": "kate@example.com", "name": "Kate", "phone": "+201"},
    ]
    merged: dict[str, dict] = {}
    stats = {"primary": 0, "secondary_added": 0, "conflicts": 0}
    for contact in primary:
        email = str(contact.get("email") or "").strip().lower()
        if not email:
            continue
        merged[email] = dict(contact)
        stats["primary"] += 1
    for contact in secondary:
        email = str(contact.get("email") or "").strip().lower()
        if not email:
            continue
        if email in merged:
            stats["conflicts"] += 1
            continue
        merged[email] = dict(contact)
        stats["secondary_added"] += 1
    contacts = sorted(merged.values(), key=lambda item: str(item.get("email") or ""))
    state["dedupe_count"] = len(contacts)
    return {"contacts": contacts, "unique": len(contacts), **stats}
""",
    "javascript": """// Слияние двух источников с дедупликацией по ключу: контакты primary
// выигрывают конфликты, secondary дополняет — паттерн NETWORKLE-синхронизаций.
async function run(args, state) {
  const primary = args.primary || [
    { email: "ann@example.com", name: "Ann Primary", phone: "+100" },
    { email: "bob@example.com", name: "Bob", phone: "+101" },
  ];
  const secondary = args.secondary || [
    { email: "ann@example.com", name: "Ann Secondary", phone: "+200" },
    { email: "kate@example.com", name: "Kate", phone: "+201" },
  ];
  const merged = new Map();
  const stats = { primary: 0, secondary_added: 0, conflicts: 0 };
  for (const contact of primary) {
    const email = String(contact.email || "").trim().toLowerCase();
    if (!email) continue;
    merged.set(email, { ...contact });
    stats.primary += 1;
  }
  for (const contact of secondary) {
    const email = String(contact.email || "").trim().toLowerCase();
    if (!email) continue;
    if (merged.has(email)) {
      stats.conflicts += 1;
      continue;
    }
    merged.set(email, { ...contact });
    stats.secondary_added += 1;
  }
  const contacts = [...merged.values()].sort((a, b) => String(a.email).localeCompare(String(b.email)));
  state.dedupe_count = contacts.length;
  return { contacts, unique: contacts.length, ...stats };
}
""",
    "typescript": """// Слияние двух источников с дедупликацией по ключу: контакты primary
// выигрывают конфликты, secondary дополняет — паттерн NETWORKLE-синхронизаций.
interface Contact {
  email?: string;
  name?: string;
  phone?: string;
}

async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const primary = (args.primary as Contact[]) || [
    { email: "ann@example.com", name: "Ann Primary", phone: "+100" },
    { email: "bob@example.com", name: "Bob", phone: "+101" },
  ];
  const secondary = (args.secondary as Contact[]) || [
    { email: "ann@example.com", name: "Ann Secondary", phone: "+200" },
    { email: "kate@example.com", name: "Kate", phone: "+201" },
  ];
  const merged = new Map<string, Contact>();
  const stats = { primary: 0, secondary_added: 0, conflicts: 0 };
  for (const contact of primary) {
    const email = String(contact.email || "").trim().toLowerCase();
    if (!email) continue;
    merged.set(email, { ...contact });
    stats.primary += 1;
  }
  for (const contact of secondary) {
    const email = String(contact.email || "").trim().toLowerCase();
    if (!email) continue;
    if (merged.has(email)) {
      stats.conflicts += 1;
      continue;
    }
    merged.set(email, { ...contact });
    stats.secondary_added += 1;
  }
  const contacts = [...merged.values()].sort((a, b) => String(a.email).localeCompare(String(b.email)));
  state.dedupe_count = contacts.length;
  return { contacts, unique: contacts.length, ...stats };
}
""",
    "go": """package main

import (
    "sort"
    "strings"
)

// Слияние двух источников с дедупликацией по ключу: primary выигрывает конфликты.
func run(args map[string]any, state map[string]any) (any, error) {
    primary, ok := args["primary"].([]any)
    if !ok || len(primary) == 0 {
        primary = []any{
            map[string]any{"email": "ann@example.com", "name": "Ann Primary", "phone": "+100"},
            map[string]any{"email": "bob@example.com", "name": "Bob", "phone": "+101"},
        }
    }
    secondary, ok := args["secondary"].([]any)
    if !ok || len(secondary) == 0 {
        secondary = []any{
            map[string]any{"email": "ann@example.com", "name": "Ann Secondary", "phone": "+200"},
            map[string]any{"email": "kate@example.com", "name": "Kate", "phone": "+201"},
        }
    }
    merged := map[string]map[string]any{}
    order := []string{}
    stats := map[string]any{"primary": 0, "secondary_added": 0, "conflicts": 0}
    keyOf := func(raw any) (map[string]any, string) {
        contact, _ := raw.(map[string]any)
        if contact == nil {
            return nil, ""
        }
        email, _ := contact["email"].(string)
        email = strings.ToLower(strings.TrimSpace(email))
        return contact, email
    }
    for _, raw := range primary {
        contact, email := keyOf(raw)
        if email == "" {
            continue
        }
        if _, exists := merged[email]; !exists {
            order = append(order, email)
        }
        merged[email] = contact
        stats["primary"] = stats["primary"].(int) + 1
    }
    for _, raw := range secondary {
        contact, email := keyOf(raw)
        if email == "" {
            continue
        }
        if _, exists := merged[email]; exists {
            stats["conflicts"] = stats["conflicts"].(int) + 1
            continue
        }
        merged[email] = contact
        order = append(order, email)
        stats["secondary_added"] = stats["secondary_added"].(int) + 1
    }
    sort.Strings(order)
    contacts := []any{}
    for _, email := range order {
        contacts = append(contacts, merged[email])
    }
    state["dedupe_count"] = len(contacts)
    return map[string]any{
        "contacts":        contacts,
        "unique":          len(contacts),
        "primary":         stats["primary"],
        "secondary_added": stats["secondary_added"],
        "conflicts":       stats["conflicts"],
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Слияние двух источников с дедупликацией по ключу: primary выигрывает конфликты.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    List<object?> primary;
    if (args.TryGetValue("primary", out var rawP) && rawP is List<object?> tp && tp.Count > 0)
    {
        primary = tp;
    }
    else
    {
        primary = new List<object?>
        {
            new Dictionary<string, object?> { ["email"] = "ann@example.com", ["name"] = "Ann Primary", ["phone"] = "+100" },
            new Dictionary<string, object?> { ["email"] = "bob@example.com", ["name"] = "Bob", ["phone"] = "+101" },
        };
    }
    List<object?> secondary;
    if (args.TryGetValue("secondary", out var rawS) && rawS is List<object?> ts && ts.Count > 0)
    {
        secondary = ts;
    }
    else
    {
        secondary = new List<object?>
        {
            new Dictionary<string, object?> { ["email"] = "ann@example.com", ["name"] = "Ann Secondary", ["phone"] = "+200" },
            new Dictionary<string, object?> { ["email"] = "kate@example.com", ["name"] = "Kate", ["phone"] = "+201" },
        };
    }
    var merged = new Dictionary<string, Dictionary<string, object?>>();
    var stats = new Dictionary<string, int> { ["primary"] = 0, ["secondary_added"] = 0, ["conflicts"] = 0 };
    string KeyOf(object? raw)
    {
        if (raw is not Dictionary<string, object?> contact) return "";
        if (!contact.TryGetValue("email", out var e) || e is not string es) return "";
        return es.Trim().ToLowerInvariant();
    }
    foreach (var raw in primary)
    {
        var key = KeyOf(raw);
        if (key.Length == 0) continue;
        merged[key] = new Dictionary<string, object?>((Dictionary<string, object?>)raw);
        stats["primary"]++;
    }
    foreach (var raw in secondary)
    {
        var key = KeyOf(raw);
        if (key.Length == 0) continue;
        if (merged.ContainsKey(key))
        {
            stats["conflicts"]++;
            continue;
        }
        merged[key] = new Dictionary<string, object?>((Dictionary<string, object?>)raw);
        stats["secondary_added"]++;
    }
    var contacts = merged.OrderBy(kv => kv.Key).Select(kv => kv.Value).ToList();
    state["dedupe_count"] = contacts.Count;
    return new Dictionary<string, object?>
    {
        ["contacts"] = contacts,
        ["unique"] = contacts.Count,
        ["primary"] = stats["primary"],
        ["secondary_added"] = stats["secondary_added"],
        ["conflicts"] = stats["conflicts"],
    };
}
""",
}

_DATA_MARKDOWN_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Рендер markdown-отчёта из метрик: таблица с трендами и итогом.
# Формирование человекочитаемых отчётов для файлов, wiki и уведомлений.
async def run(args, state):
    metrics = args.get("metrics") or [
        {"name": "Выручка", "value": 1240.5, "delta": 12.4},
        {"name": "Заказы", "value": 86, "delta": -3.1},
        {"name": "Средний чек", "value": 14.4, "delta": 5.2},
    ]

    def trend(delta) -> str:
        try:
            value = float(delta)
        except (TypeError, ValueError):
            return "—"
        if value > 0:
            return f"▲ +{value:g}%"
        if value < 0:
            return f"▼ {value:g}%"
        return "0%"

    lines = ["| Метрика | Значение | Тренд |", "| --- | --- | --- |"]
    for metric in metrics:
        name = str(metric.get("name") or "metric")
        value = metric.get("value")
        lines.append(f"| {name} | {value} | {trend(metric.get('delta'))} |")
    report = "# Отчёт по метрикам\\n\\n" + "\\n".join(lines) + "\\n"
    positive = sum(
        1
        for metric in metrics
        if isinstance(metric.get("delta"), (int, float)) and metric.get("delta") > 0
    )
    state["report_lines"] = len(lines) - 2
    return {"markdown": report, "metrics": len(metrics), "positive": positive}
""",
    "javascript": """// Рендер markdown-отчёта из метрик: таблица с трендами и итогом.
// Формирование человекочитаемых отчётов для файлов, wiki и уведомлений.
async function run(args, state) {
  const metrics = args.metrics || [
    { name: "Выручка", value: 1240.5, delta: 12.4 },
    { name: "Заказы", value: 86, delta: -3.1 },
    { name: "Средний чек", value: 14.4, delta: 5.2 },
  ];
  const trend = (delta) => {
    const value = Number(delta);
    if (Number.isNaN(value)) return "—";
    if (value > 0) return `▲ +${value}%`;
    if (value < 0) return `▼ ${value}%`;
    return "0%";
  };
  const lines = ["| Метрика | Значение | Тренд |", "| --- | --- | --- |"];
  for (const metric of metrics) {
    lines.push(`| ${metric.name || "metric"} | ${metric.value} | ${trend(metric.delta)} |`);
  }
  const report = "# Отчёт по метрикам\\n\\n" + lines.join("\\n") + "\\n";
  const positive = metrics.filter((m) => typeof m.delta === "number" && m.delta > 0).length;
  state.report_lines = lines.length - 2;
  return { markdown: report, metrics: metrics.length, positive };
}
""",
    "typescript": """// Рендер markdown-отчёта из метрик: таблица с трендами и итогом.
// Формирование человекочитаемых отчётов для файлов, wiki и уведомлений.
interface Metric {
  name?: string;
  value?: number;
  delta?: number;
}

async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const metrics = (args.metrics as Metric[]) || [
    { name: "Выручка", value: 1240.5, delta: 12.4 },
    { name: "Заказы", value: 86, delta: -3.1 },
    { name: "Средний чек", value: 14.4, delta: 5.2 },
  ];
  const trend = (delta: unknown): string => {
    const value = Number(delta);
    if (Number.isNaN(value)) return "—";
    if (value > 0) return `▲ +${value}%`;
    if (value < 0) return `▼ ${value}%`;
    return "0%";
  };
  const lines = ["| Метрика | Значение | Тренд |", "| --- | --- | --- |"];
  for (const metric of metrics) {
    lines.push(`| ${metric.name || "metric"} | ${metric.value} | ${trend(metric.delta)} |`);
  }
  const report = "# Отчёт по метрикам\\n\\n" + lines.join("\\n") + "\\n";
  const positive = metrics.filter((m) => typeof m.delta === "number" && (m.delta as number) > 0).length;
  state.report_lines = lines.length - 2;
  return { markdown: report, metrics: metrics.length, positive };
}
""",
    "go": """package main

import (
    "fmt"
    "strings"
)

// Рендер markdown-отчёта из метрик: таблица с трендами и итогом.
func run(args map[string]any, state map[string]any) (any, error) {
    metrics, ok := args["metrics"].([]any)
    if !ok || len(metrics) == 0 {
        metrics = []any{
            map[string]any{"name": "Выручка", "value": 1240.5, "delta": 12.4},
            map[string]any{"name": "Заказы", "value": 86.0, "delta": -3.1},
            map[string]any{"name": "Средний чек", "value": 14.4, "delta": 5.2},
        }
    }
    trend := func(delta any) string {
        value, ok := delta.(float64)
        if !ok {
            return "—"
        }
        if value > 0 {
            return fmt.Sprintf("▲ +%g%%", value)
        }
        if value < 0 {
            return fmt.Sprintf("▼ %g%%", value)
        }
        return "0%"
    }
    lines := []string{"| Метрика | Значение | Тренд |", "| --- | --- | --- |"}
    positive := 0
    for _, raw := range metrics {
        metric, _ := raw.(map[string]any)
        if metric == nil {
            continue
        }
        name, _ := metric["name"].(string)
        if name == "" {
            name = "metric"
        }
        lines = append(lines, fmt.Sprintf("| %s | %v | %s |", name, metric["value"], trend(metric["delta"])))
        if delta, ok := metric["delta"].(float64); ok && delta > 0 {
            positive++
        }
    }
    report := "# Отчёт по метрикам\\n\\n" + strings.Join(lines, "\\n") + "\\n"
    state["report_lines"] = len(lines) - 2
    return map[string]any{"markdown": report, "metrics": len(metrics), "positive": positive}, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Threading.Tasks;

// Рендер markdown-отчёта из метрик: таблица с трендами и итогом.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    List<object?> metrics;
    if (args.TryGetValue("metrics", out var raw) && raw is List<object?> typed && typed.Count > 0)
    {
        metrics = typed;
    }
    else
    {
        metrics = new List<object?>
        {
            new Dictionary<string, object?> { ["name"] = "Выручка", ["value"] = 1240.5, ["delta"] = 12.4 },
            new Dictionary<string, object?> { ["name"] = "Заказы", ["value"] = 86, ["delta"] = -3.1 },
            new Dictionary<string, object?> { ["name"] = "Средний чек", ["value"] = 14.4, ["delta"] = 5.2 },
        };
    }
    string Trend(object? delta)
    {
        if (delta is null) return "—";
        double value;
        try { value = Convert.ToDouble(delta, CultureInfo.InvariantCulture); }
        catch { return "—"; }
        var formatted = value.ToString(CultureInfo.InvariantCulture);
        if (value > 0) return $"▲ +{formatted}%";
        if (value < 0) return $"▼ {formatted}%";
        return "0%";
    }
    var lines = new List<string> { "| Метрика | Значение | Тренд |", "| --- | --- | --- |" };
    var positive = 0;
    foreach (var item in metrics)
    {
        if (item is not Dictionary<string, object?> metric) continue;
        var name = metric.TryGetValue("name", out var n) && n is string ns && ns.Length > 0 ? ns : "metric";
        metric.TryGetValue("value", out var value);
        metric.TryGetValue("delta", out var delta);
        var rendered = value is double dv
            ? dv.ToString(CultureInfo.InvariantCulture)
            : value?.ToString() ?? "";
        lines.Add($"| {name} | {rendered} | {Trend(delta)} |");
        if (delta is not null)
        {
            try { if (Convert.ToDouble(delta, CultureInfo.InvariantCulture) > 0) positive++; } catch { }
        }
    }
    var report = "# Отчёт по метрикам\\n\\n" + string.Join("\\n", lines) + "\\n";
    state["report_lines"] = lines.Count - 2;
    return new Dictionary<string, object?>
    {
        ["markdown"] = report,
        ["metrics"] = metrics.Count,
        ["positive"] = positive,
    };
}
""",
}


_FILES_ROUNDTRIP_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Файловый roundtrip: создание файла, чтение байтов обратно через
# files.get_bytes, декодирование base64 и разбор содержимого.
# Паттерн обмена данными между нодами через файловое хранилище.
import base64


async def run(args, state):
    content = args.get("content") or "sku,name,qty\\nA-1,apple,3\\nB-2,banana,5\\nC-3,carrot,2\\n"
    created = await files.create(content=content, original_name="stock.csv", content_mode="raw")
    file_id = created["file_id"]
    loaded = await files.get_bytes(file_id=file_id)
    raw = base64.b64decode(loaded["content_base64"]).decode("utf-8")
    lines = [line for line in raw.strip().split("\\n") if line]
    rows = [line.split(",") for line in lines[1:]]
    total_qty = sum(int(row[2]) for row in rows if len(row) >= 3 and row[2].isdigit())
    state["roundtrip_file_id"] = file_id
    return {
        "file_id": file_id,
        "file_name": loaded["file_name"],
        "rows": len(rows),
        "total_qty": total_qty,
        "roundtrip_ok": raw == content,
    }
""",
    "javascript": """// Файловый roundtrip: создание файла, чтение байтов обратно через
// files.get_bytes, декодирование base64 и разбор содержимого.
// Паттерн обмена данными между нодами через файловое хранилище.
async function run(args, state) {
  const content = args.content || "sku,name,qty\\nA-1,apple,3\\nB-2,banana,5\\nC-3,carrot,2\\n";
  const created = await files.create({ content, original_name: "stock.csv", content_mode: "raw" });
  const fileId = created.file_id;
  const loaded = await files.get_bytes({ file_id: fileId });
  // atob отдаёт бинарную строку — для корректного UTF-8 прогоняем через Uint8Array + TextDecoder
  const binary = atob(loaded.content_base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  const raw = new TextDecoder().decode(bytes);
  const lines = raw.trim().split("\\n").filter((line) => line.length > 0);
  const rows = lines.slice(1).map((line) => line.split(","));
  const totalQty = rows.reduce((sum, row) => sum + (parseInt(row[2], 10) || 0), 0);
  state.roundtrip_file_id = fileId;
  return {
    file_id: fileId,
    file_name: loaded.file_name,
    rows: rows.length,
    total_qty: totalQty,
    roundtrip_ok: raw === content,
  };
}
""",
    "typescript": """// Файловый roundtrip: создание файла, чтение байтов обратно через
// files.get_bytes, декодирование base64 и разбор содержимого.
// Паттерн обмена данными между нодами через файловое хранилище.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const content = (args.content as string) || "sku,name,qty\\nA-1,apple,3\\nB-2,banana,5\\nC-3,carrot,2\\n";
  const created = await files.create({ content, original_name: "stock.csv", content_mode: "raw" });
  const fileId = (created as { file_id?: string }).file_id as string;
  const loaded = await files.get_bytes({ file_id: fileId }) as { content_base64: string; file_name: string };
  // atob отдаёт бинарную строку — для корректного UTF-8 прогоняем через Uint8Array + TextDecoder
  const binary = atob(loaded.content_base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  const raw = new TextDecoder().decode(bytes);
  const lines = raw.trim().split("\\n").filter((line) => line.length > 0);
  const rows = lines.slice(1).map((line) => line.split(","));
  const totalQty = rows.reduce((sum, row) => sum + (parseInt(row[2], 10) || 0), 0);
  state.roundtrip_file_id = fileId;
  return {
    file_id: fileId,
    file_name: loaded.file_name,
    rows: rows.length,
    total_qty: totalQty,
    roundtrip_ok: raw === content,
  };
}
""",
    "go": """package main

import (
    "encoding/base64"
    "strconv"
    "strings"
)

// Файловый roundtrip: создание файла, чтение байтов обратно, разбор содержимого.
func run(args map[string]any, state map[string]any) (any, error) {
    content, _ := args["content"].(string)
    if content == "" {
        content = "sku,name,qty\\nA-1,apple,3\\nB-2,banana,5\\nC-3,carrot,2\\n"
    }
    created, err := files.Create(map[string]any{
        "content":       content,
        "original_name": "stock.csv",
        "content_mode":  "raw",
    })
    if err != nil {
        return nil, err
    }
    createdObj, _ := created.(map[string]any)
    fileID, _ := createdObj["file_id"].(string)
    loaded, err := files.GetBytes(map[string]any{"file_id": fileID})
    if err != nil {
        return nil, err
    }
    loadedObj, _ := loaded.(map[string]any)
    encoded, _ := loadedObj["content_base64"].(string)
    rawBytes, err := base64.StdEncoding.DecodeString(encoded)
    if err != nil {
        return nil, err
    }
    raw := string(rawBytes)
    lines := strings.Split(strings.TrimSpace(raw), "\\n")
    rows := 0
    totalQty := 0
    for i, line := range lines {
        if i == 0 || line == "" {
            continue
        }
        cells := strings.Split(line, ",")
        if len(cells) >= 3 {
            qty, _ := strconv.Atoi(cells[2])
            totalQty += qty
        }
        rows++
    }
    state["roundtrip_file_id"] = fileID
    return map[string]any{
        "file_id":      fileID,
        "file_name":    loadedObj["file_name"],
        "rows":         rows,
        "total_qty":    totalQty,
        "roundtrip_ok": raw == content,
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Threading.Tasks;

// Файловый roundtrip: создание файла, чтение байтов обратно, разбор содержимого.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var content = args.TryGetValue("content", out var raw) && raw is string s && s.Length > 0
        ? s
        : "sku,name,qty\\nA-1,apple,3\\nB-2,banana,5\\nC-3,carrot,2\\n";
    var created = (Dictionary<string, object?>)(await files.Create(new Dictionary<string, object?>
    {
        ["content"] = content,
        ["original_name"] = "stock.csv",
        ["content_mode"] = "raw",
    }))!;
    var fileId = created["file_id"]?.ToString() ?? "";
    var loaded = (Dictionary<string, object?>)(await files.GetBytes(new Dictionary<string, object?>
    {
        ["file_id"] = fileId,
    }))!;
    var bytes = Convert.FromBase64String(loaded["content_base64"]?.ToString() ?? "");
    var text = Encoding.UTF8.GetString(bytes);
    var lines = text.Trim().Split('\\n');
    var rows = 0;
    var totalQty = 0;
    foreach (var line in lines.Skip(1))
    {
        if (line.Length == 0) continue;
        var cells = line.Split(',');
        if (cells.Length >= 3 && int.TryParse(cells[2], out var qty)) totalQty += qty;
        rows++;
    }
    state["roundtrip_file_id"] = fileId;
    return new Dictionary<string, object?>
    {
        ["file_id"] = fileId,
        ["file_name"] = loaded["file_name"],
        ["rows"] = rows,
        ["total_qty"] = totalQty,
        ["roundtrip_ok"] = text == content,
    };
}
""",
}

_JSON_TRANSFORM_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Трансформация вложенного JSON в плоские строки: заказы с позициями
# разворачиваются в табличный вид — паттерн подготовки данных для таблиц,
# csv-экспорта и внешних систем, не понимающих вложенность.
async def run(args, state):
    orders = args.get("orders") or [
        {
            "order_id": "ORD-1",
            "customer": "ann@example.com",
            "items": [
                {"sku": "A-1", "qty": 2, "price": 100.0},
                {"sku": "B-2", "qty": 1, "price": 250.0},
            ],
        },
        {
            "order_id": "ORD-2",
            "customer": "bob@example.com",
            "items": [{"sku": "A-1", "qty": 5, "price": 100.0}],
        },
    ]
    rows = []
    for order in orders:
        order_id = str(order.get("order_id") or "")
        customer = str(order.get("customer") or "")
        for item in order.get("items") or []:
            qty = item.get("qty") or 0
            price = item.get("price") or 0
            rows.append(
                {
                    "order_id": order_id,
                    "customer": customer,
                    "sku": item.get("sku"),
                    "qty": qty,
                    "price": price,
                    "line_total": round(qty * price, 2),
                }
            )
    grand_total = round(sum(row["line_total"] for row in rows), 2)
    state["flat_rows"] = len(rows)
    return {"rows": rows, "row_count": len(rows), "grand_total": grand_total}
""",
    "javascript": """// Трансформация вложенного JSON в плоские строки: заказы с позициями
// разворачиваются в табличный вид — паттерн подготовки данных для таблиц,
// csv-экспорта и внешних систем, не понимающих вложенность.
async function run(args, state) {
  const orders = args.orders || [
    {
      order_id: "ORD-1",
      customer: "ann@example.com",
      items: [
        { sku: "A-1", qty: 2, price: 100.0 },
        { sku: "B-2", qty: 1, price: 250.0 },
      ],
    },
    {
      order_id: "ORD-2",
      customer: "bob@example.com",
      items: [{ sku: "A-1", qty: 5, price: 100.0 }],
    },
  ];
  const rows = [];
  for (const order of orders) {
    for (const item of order.items || []) {
      const qty = item.qty || 0;
      const price = item.price || 0;
      rows.push({
        order_id: String(order.order_id || ""),
        customer: String(order.customer || ""),
        sku: item.sku,
        qty,
        price,
        line_total: Math.round(qty * price * 100) / 100,
      });
    }
  }
  const grandTotal = Math.round(rows.reduce((sum, row) => sum + row.line_total, 0) * 100) / 100;
  state.flat_rows = rows.length;
  return { rows, row_count: rows.length, grand_total: grandTotal };
}
""",
    "typescript": """// Трансформация вложенного JSON в плоские строки: заказы с позициями
// разворачиваются в табличный вид — паттерн подготовки данных для таблиц,
// csv-экспорта и внешних систем, не понимающих вложенность.
interface OrderItem {
  sku?: string;
  qty?: number;
  price?: number;
}
interface Order {
  order_id?: string;
  customer?: string;
  items?: OrderItem[];
}

async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const orders = (args.orders as Order[]) || [
    {
      order_id: "ORD-1",
      customer: "ann@example.com",
      items: [
        { sku: "A-1", qty: 2, price: 100.0 },
        { sku: "B-2", qty: 1, price: 250.0 },
      ],
    },
    {
      order_id: "ORD-2",
      customer: "bob@example.com",
      items: [{ sku: "A-1", qty: 5, price: 100.0 }],
    },
  ];
  const rows: Array<Record<string, unknown>> = [];
  for (const order of orders) {
    for (const item of order.items || []) {
      const qty = item.qty || 0;
      const price = item.price || 0;
      rows.push({
        order_id: String(order.order_id || ""),
        customer: String(order.customer || ""),
        sku: item.sku,
        qty,
        price,
        line_total: Math.round(qty * price * 100) / 100,
      });
    }
  }
  const grandTotal = Math.round(rows.reduce((sum, row) => sum + (row.line_total as number), 0) * 100) / 100;
  state.flat_rows = rows.length;
  return { rows, row_count: rows.length, grand_total: grandTotal };
}
""",
    "go": """package main

// Трансформация вложенного JSON в плоские строки: заказы разворачиваются
// в табличный вид для таблиц, csv-экспорта и внешних систем.
func run(args map[string]any, state map[string]any) (any, error) {
    orders, ok := args["orders"].([]any)
    if !ok || len(orders) == 0 {
        orders = []any{
            map[string]any{
                "order_id": "ORD-1",
                "customer": "ann@example.com",
                "items": []any{
                    map[string]any{"sku": "A-1", "qty": 2.0, "price": 100.0},
                    map[string]any{"sku": "B-2", "qty": 1.0, "price": 250.0},
                },
            },
            map[string]any{
                "order_id": "ORD-2",
                "customer": "bob@example.com",
                "items": []any{
                    map[string]any{"sku": "A-1", "qty": 5.0, "price": 100.0},
                },
            },
        }
    }
    rows := []any{}
    grandTotal := 0.0
    for _, rawOrder := range orders {
        order, _ := rawOrder.(map[string]any)
        if order == nil {
            continue
        }
        orderID, _ := order["order_id"].(string)
        customer, _ := order["customer"].(string)
        items, _ := order["items"].([]any)
        for _, rawItem := range items {
            item, _ := rawItem.(map[string]any)
            if item == nil {
                continue
            }
            qty, _ := item["qty"].(float64)
            price, _ := item["price"].(float64)
            lineTotal := qty * price
            grandTotal += lineTotal
            rows = append(rows, map[string]any{
                "order_id":   orderID,
                "customer":   customer,
                "sku":        item["sku"],
                "qty":        qty,
                "price":      price,
                "line_total": lineTotal,
            })
        }
    }
    state["flat_rows"] = len(rows)
    return map[string]any{"rows": rows, "row_count": len(rows), "grand_total": grandTotal}, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Трансформация вложенного JSON в плоские строки: заказы разворачиваются
// в табличный вид для таблиц, csv-экспорта и внешних систем.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    List<object?> orders;
    if (args.TryGetValue("orders", out var raw) && raw is List<object?> typed && typed.Count > 0)
    {
        orders = typed;
    }
    else
    {
        orders = new List<object?>
        {
            new Dictionary<string, object?>
            {
                ["order_id"] = "ORD-1",
                ["customer"] = "ann@example.com",
                ["items"] = new List<object?>
                {
                    new Dictionary<string, object?> { ["sku"] = "A-1", ["qty"] = 2.0, ["price"] = 100.0 },
                    new Dictionary<string, object?> { ["sku"] = "B-2", ["qty"] = 1.0, ["price"] = 250.0 },
                },
            },
            new Dictionary<string, object?>
            {
                ["order_id"] = "ORD-2",
                ["customer"] = "bob@example.com",
                ["items"] = new List<object?>
                {
                    new Dictionary<string, object?> { ["sku"] = "A-1", ["qty"] = 5.0, ["price"] = 100.0 },
                },
            },
        };
    }
    var rows = new List<Dictionary<string, object?>>();
    var grandTotal = 0.0;
    foreach (var rawOrder in orders)
    {
        if (rawOrder is not Dictionary<string, object?> order) continue;
        var orderId = order.TryGetValue("order_id", out var oid) ? oid?.ToString() ?? "" : "";
        var customer = order.TryGetValue("customer", out var c) ? c?.ToString() ?? "" : "";
        if (!order.TryGetValue("items", out var rawItems) || rawItems is not List<object?> items) continue;
        foreach (var rawItem in items)
        {
            if (rawItem is not Dictionary<string, object?> item) continue;
            var qty = item.TryGetValue("qty", out var q) && q is not null ? Convert.ToDouble(q) : 0.0;
            var price = item.TryGetValue("price", out var p) && p is not null ? Convert.ToDouble(p) : 0.0;
            var lineTotal = Math.Round(qty * price, 2);
            grandTotal += lineTotal;
            rows.Add(new Dictionary<string, object?>
            {
                ["order_id"] = orderId,
                ["customer"] = customer,
                ["sku"] = item.TryGetValue("sku", out var sku) ? sku : null,
                ["qty"] = qty,
                ["price"] = price,
                ["line_total"] = lineTotal,
            });
        }
    }
    state["flat_rows"] = rows.Count;
    return new Dictionary<string, object?>
    {
        ["rows"] = rows,
        ["row_count"] = rows.Count,
        ["grand_total"] = Math.Round(grandTotal, 2),
    };
}
""",
}


_TABLES_CRUD_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Полный CRUD-жизненный цикл DataTable: создание, вставка, обновление,
# удаление и проверка остатка. session_id в state всегда в формате
# flow_id:context_id (контракт платформы).
async def run(args, state):
    session_id = state.get("session_id") or ""
    flow_id = session_id.split(":", 1)[0]
    created = await tables.create(
        original_name="inventory.sqlite",
        scope="flow_session",
        flow_id=flow_id,
        session_id=session_id,
        tables=[{
            "name": "stock",
            "columns": [
                {"name": "sku", "column_type": "text"},
                {"name": "qty", "column_type": "integer"},
            ],
        }],
    )
    file_id = created["file_id"]
    inserted = await tables.insert(file_id=file_id, table_name="stock", rows=[
        {"sku": "A-1", "qty": 10},
        {"sku": "B-2", "qty": 5},
        {"sku": "C-3", "qty": 1},
    ])
    row_ids = inserted["row_ids"]
    # UPDATE: приход товара A-1 — +15 к остатку
    await tables.update(file_id=file_id, table_name="stock", row_id=row_ids[0], values={"qty": 25})
    # DELETE: списание C-3
    await tables.delete_rows(file_id=file_id, table_name="stock", row_ids=[row_ids[2]])
    result = await tables.query(file_id=file_id, sql="SELECT sku, qty FROM stock ORDER BY sku")
    state["inventory_file_id"] = file_id
    return {
        "rows": result["rows"],
        "row_count": result["row_count"],
        "inserted": len(row_ids),
    }
""",
    "javascript": """// Полный CRUD-жизненный цикл DataTable: создание, вставка, обновление,
// удаление и проверка остатка. session_id в state всегда в формате
// flow_id:context_id (контракт платформы).
async function run(args, state) {
  const sessionId = state.session_id || "";
  const flowId = sessionId.split(":")[0];
  const created = await tables.create({
    original_name: "inventory.sqlite",
    scope: "flow_session",
    flow_id: flowId,
    session_id: sessionId,
    tables: [{
      name: "stock",
      columns: [
        { name: "sku", column_type: "text" },
        { name: "qty", column_type: "integer" },
      ],
    }],
  });
  const fileId = created.file_id;
  const inserted = await tables.insert({
    file_id: fileId,
    table_name: "stock",
    rows: [
      { sku: "A-1", qty: 10 },
      { sku: "B-2", qty: 5 },
      { sku: "C-3", qty: 1 },
    ],
  });
  const rowIds = inserted.row_ids;
  // UPDATE: приход товара A-1 — +15 к остатку
  await tables.update({ file_id: fileId, table_name: "stock", row_id: rowIds[0], values: { qty: 25 } });
  // DELETE: списание C-3
  await tables.delete_rows({ file_id: fileId, table_name: "stock", row_ids: [rowIds[2]] });
  const result = await tables.query({ file_id: fileId, sql: "SELECT sku, qty FROM stock ORDER BY sku" });
  state.inventory_file_id = fileId;
  return { rows: result.rows, row_count: result.row_count, inserted: rowIds.length };
}
""",
    "typescript": """// Полный CRUD-жизненный цикл DataTable: создание, вставка, обновление,
// удаление и проверка остатка. session_id в state всегда в формате
// flow_id:context_id (контракт платформы).
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const sessionId = (state.session_id as string) || "";
  const flowId = sessionId.split(":")[0];
  const created = await tables.create({
    original_name: "inventory.sqlite",
    scope: "flow_session",
    flow_id: flowId,
    session_id: sessionId,
    tables: [{
      name: "stock",
      columns: [
        { name: "sku", column_type: "text" },
        { name: "qty", column_type: "integer" },
      ],
    }],
  });
  const fileId = (created as { file_id?: string }).file_id as string;
  const inserted = await tables.insert({
    file_id: fileId,
    table_name: "stock",
    rows: [
      { sku: "A-1", qty: 10 },
      { sku: "B-2", qty: 5 },
      { sku: "C-3", qty: 1 },
    ],
  }) as { row_ids: number[] };
  const rowIds = inserted.row_ids;
  // UPDATE: приход товара A-1 — +15 к остатку
  await tables.update({ file_id: fileId, table_name: "stock", row_id: rowIds[0], values: { qty: 25 } });
  // DELETE: списание C-3
  await tables.delete_rows({ file_id: fileId, table_name: "stock", row_ids: [rowIds[2]] });
  const result = await tables.query({ file_id: fileId, sql: "SELECT sku, qty FROM stock ORDER BY sku" }) as {
    rows: unknown[];
    row_count: number;
  };
  state.inventory_file_id = fileId;
  return { rows: result.rows, row_count: result.row_count, inserted: rowIds.length };
}
""",
    "go": """package main

import (
    "fmt"
)

// Полный CRUD-жизненный цикл DataTable: создание, вставка, обновление, удаление.
// session_id в state всегда в формате flow_id:context_id (контракт платформы).
func run(args map[string]any, state map[string]any) (any, error) {
    sessionID, _ := state["session_id"].(string)
    flowID := sessionID
    for i, ch := range sessionID {
        if ch == ':' {
            flowID = sessionID[:i]
            break
        }
    }
    created, err := tables.Create(map[string]any{
        "original_name": "inventory.sqlite",
        "scope":         "flow_session",
        "flow_id":       flowID,
        "session_id":    sessionID,
        "tables": []any{
            map[string]any{
                "name": "stock",
                "columns": []any{
                    map[string]any{"name": "sku", "column_type": "text"},
                    map[string]any{"name": "qty", "column_type": "integer"},
                },
            },
        },
    })
    if err != nil {
        return nil, err
    }
    createdObj, _ := created.(map[string]any)
    fileID, _ := createdObj["file_id"].(string)
    inserted, err := tables.Insert(map[string]any{
        "file_id":    fileID,
        "table_name": "stock",
        "rows": []any{
            map[string]any{"sku": "A-1", "qty": 10},
            map[string]any{"sku": "B-2", "qty": 5},
            map[string]any{"sku": "C-3", "qty": 1},
        },
    })
    if err != nil {
        return nil, err
    }
    insertedObj, _ := inserted.(map[string]any)
    rowIDs, _ := insertedObj["row_ids"].([]any)
    if len(rowIDs) != 3 {
        return nil, fmt.Errorf("expected 3 row_ids, got %d", len(rowIDs))
    }
    firstID := int(rowIDs[0].(float64))
    thirdID := int(rowIDs[2].(float64))
    // UPDATE: приход товара A-1 — +15 к остатку
    if _, err := tables.Update(map[string]any{
        "file_id":    fileID,
        "table_name": "stock",
        "row_id":     firstID,
        "values":     map[string]any{"qty": 25},
    }); err != nil {
        return nil, err
    }
    // DELETE: списание C-3
    if _, err := tables.DeleteRows(map[string]any{
        "file_id":    fileID,
        "table_name": "stock",
        "row_ids":    []any{thirdID},
    }); err != nil {
        return nil, err
    }
    result, err := tables.Query(map[string]any{
        "file_id": fileID,
        "sql":     "SELECT sku, qty FROM stock ORDER BY sku",
    })
    if err != nil {
        return nil, err
    }
    resultObj, _ := result.(map[string]any)
    state["inventory_file_id"] = fileID
    return map[string]any{
        "rows":      resultObj["rows"],
        "row_count": resultObj["row_count"],
        "inserted":  len(rowIDs),
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Threading.Tasks;

// Полный CRUD-жизненный цикл DataTable: создание, вставка, обновление, удаление.
// session_id в state всегда в формате flow_id:context_id (контракт платформы).
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var sessionId = state.TryGetValue("session_id", out var sid) ? sid?.ToString() ?? "" : "";
    var flowId = sessionId.Split(':')[0];
    var created = (Dictionary<string, object?>)(await tables.Create(new Dictionary<string, object?>
    {
        ["original_name"] = "inventory.sqlite",
        ["scope"] = "flow_session",
        ["flow_id"] = flowId,
        ["session_id"] = sessionId,
        ["tables"] = new List<object?>
        {
            new Dictionary<string, object?>
            {
                ["name"] = "stock",
                ["columns"] = new List<object?>
                {
                    new Dictionary<string, object?> { ["name"] = "sku", ["column_type"] = "text" },
                    new Dictionary<string, object?> { ["name"] = "qty", ["column_type"] = "integer" },
                },
            },
        },
    }))!;
    var fileId = created["file_id"]?.ToString() ?? "";
    var inserted = (Dictionary<string, object?>)(await tables.Insert(new Dictionary<string, object?>
    {
        ["file_id"] = fileId,
        ["table_name"] = "stock",
        ["rows"] = new List<object?>
        {
            new Dictionary<string, object?> { ["sku"] = "A-1", ["qty"] = 10 },
            new Dictionary<string, object?> { ["sku"] = "B-2", ["qty"] = 5 },
            new Dictionary<string, object?> { ["sku"] = "C-3", ["qty"] = 1 },
        },
    }))!;
    var rowIds = (List<object?>)inserted["row_ids"]!;
    var firstId = Convert.ToInt32(rowIds[0]);
    var thirdId = Convert.ToInt32(rowIds[2]);
    // UPDATE: приход товара A-1 — +15 к остатку
    await tables.Update(new Dictionary<string, object?>
    {
        ["file_id"] = fileId,
        ["table_name"] = "stock",
        ["row_id"] = firstId,
        ["values"] = new Dictionary<string, object?> { ["qty"] = 25 },
    });
    // DELETE: списание C-3
    await tables.DeleteRows(new Dictionary<string, object?>
    {
        ["file_id"] = fileId,
        ["table_name"] = "stock",
        ["row_ids"] = new List<object?> { thirdId },
    });
    var result = (Dictionary<string, object?>)(await tables.Query(new Dictionary<string, object?>
    {
        ["file_id"] = fileId,
        ["sql"] = "SELECT sku, qty FROM stock ORDER BY sku",
    }))!;
    state["inventory_file_id"] = fileId;
    return new Dictionary<string, object?>
    {
        ["rows"] = result["rows"],
        ["row_count"] = result["row_count"],
        ["inserted"] = rowIds.Count,
    };
}
""",
}

_LLM_EXTRACT_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Извлечение структуры из текста через LLM с обязательной валидацией:
# модель просят вернуть JSON, ответ парсится строго; при мусоре — детерминированный
# fallback-разбор. LLM никогда нельзя доверять слепо — паттерн продакшн-извлечения.
import json
import re


async def run(args, state):
    source = args.get("source") or (
        "Заказ ORD-42 для клиента ann@example.com: 3 позиции на сумму 12500 руб."
    )
    response = await llm.complete(
        prompt=(
            "Извлеки из текста заказ и верни строго JSON "
            '{"order_id": str, "customer": str, "total": number}. Текст: ' + source
        ),
        system="Ты извлекаешь структурированные данные. Отвечай только JSON без пояснений.",
    )
    answer = response.get("text") or ""
    extracted = None
    method = "json"
    try:
        candidate = json.loads(answer.strip())
        if isinstance(candidate, dict) and "order_id" in candidate:
            extracted = candidate
    except (json.JSONDecodeError, ValueError):
        extracted = None
    if extracted is None:
        # Fallback: детерминированный разбор ключевых полей регулярными выражениями
        method = "fallback"
        order_match = re.search(r"ORD-\\d+", answer + " " + source)
        email_match = re.search(r"[\\w.+-]+@[\\w-]+\\.[\\w.]+", answer + " " + source)
        total_match = re.search(r"(\\d[\\d\\s]*)\\s*руб", source)
        extracted = {
            "order_id": order_match.group(0) if order_match else None,
            "customer": email_match.group(0) if email_match else None,
            "total": float(total_match.group(1).replace(" ", "")) if total_match else None,
        }
    state["extract_method"] = method
    return {"extracted": extracted, "method": method, "llm_answer": answer[:200]}
""",
    "javascript": """// Извлечение структуры из текста через LLM с обязательной валидацией:
// модель просят вернуть JSON, ответ парсится строго; при мусоре — детерминированный
// fallback-разбор. LLM никогда нельзя доверять слепо — паттерн продакшн-извлечения.
async function run(args, state) {
  const source = args.source || "Заказ ORD-42 для клиента ann@example.com: 3 позиции на сумму 12500 руб.";
  const response = await llm.complete({
    prompt: 'Извлеки из текста заказ и верни строго JSON {"order_id": str, "customer": str, "total": number}. Текст: ' + source,
    system: "Ты извлекаешь структурированные данные. Отвечай только JSON без пояснений.",
  });
  const answer = response.text || "";
  let extracted = null;
  let method = "json";
  try {
    const candidate = JSON.parse(answer.trim());
    if (candidate && typeof candidate === "object" && "order_id" in candidate) {
      extracted = candidate;
    }
  } catch (err) {
    extracted = null;
  }
  if (extracted === null) {
    // Fallback: детерминированный разбор ключевых полей регулярными выражениями
    method = "fallback";
    const haystack = answer + " " + source;
    const orderMatch = haystack.match(/ORD-\\d+/);
    const emailMatch = haystack.match(/[\\w.+-]+@[\\w-]+\\.[\\w.]+/);
    const totalMatch = source.match(/(\\d[\\d\\s]*)\\s*руб/);
    extracted = {
      order_id: orderMatch ? orderMatch[0] : null,
      customer: emailMatch ? emailMatch[0] : null,
      total: totalMatch ? parseFloat(totalMatch[1].replace(/\\s/g, "")) : null,
    };
  }
  state.extract_method = method;
  return { extracted, method, llm_answer: answer.slice(0, 200) };
}
""",
    "typescript": """// Извлечение структуры из текста через LLM с обязательной валидацией:
// модель просят вернуть JSON, ответ парсится строго; при мусоре — детерминированный
// fallback-разбор. LLM никогда нельзя доверять слепо — паттерн продакшн-извлечения.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const source = (args.source as string) || "Заказ ORD-42 для клиента ann@example.com: 3 позиции на сумму 12500 руб.";
  const response = await llm.complete({
    prompt: 'Извлеки из текста заказ и верни строго JSON {"order_id": str, "customer": str, "total": number}. Текст: ' + source,
    system: "Ты извлекаешь структурированные данные. Отвечай только JSON без пояснений.",
  });
  const answer = ((response as { text?: string }).text) || "";
  let extracted: Record<string, unknown> | null = null;
  let method = "json";
  try {
    const candidate = JSON.parse(answer.trim());
    if (candidate && typeof candidate === "object" && "order_id" in candidate) {
      extracted = candidate as Record<string, unknown>;
    }
  } catch (err) {
    extracted = null;
  }
  if (extracted === null) {
    // Fallback: детерминированный разбор ключевых полей регулярными выражениями
    method = "fallback";
    const haystack = answer + " " + source;
    const orderMatch = haystack.match(/ORD-\\d+/);
    const emailMatch = haystack.match(/[\\w.+-]+@[\\w-]+\\.[\\w.]+/);
    const totalMatch = source.match(/(\\d[\\d\\s]*)\\s*руб/);
    extracted = {
      order_id: orderMatch ? orderMatch[0] : null,
      customer: emailMatch ? emailMatch[0] : null,
      total: totalMatch ? parseFloat(totalMatch[1].replace(/\\s/g, "")) : null,
    };
  }
  state.extract_method = method;
  return { extracted, method, llm_answer: answer.slice(0, 200) };
}
""",
    "go": """package main

import (
    "encoding/json"
    "regexp"
    "strconv"
    "strings"
)

// Извлечение структуры из текста через LLM с обязательной валидацией и fallback-разбором.
func run(args map[string]any, state map[string]any) (any, error) {
    source, _ := args["source"].(string)
    if source == "" {
        source = "Заказ ORD-42 для клиента ann@example.com: 3 позиции на сумму 12500 руб."
    }
    prompt := "Извлеки из текста заказ и верни строго JSON " +
        `{"order_id": str, "customer": str, "total": number}` +
        ". Текст: " + source
    response, err := llm.Complete(map[string]any{
        "prompt": prompt,
        "system": "Ты извлекаешь структурированные данные. Отвечай только JSON без пояснений.",
    })
    if err != nil {
        return nil, err
    }
    responseObj, _ := response.(map[string]any)
    answer, _ := responseObj["text"].(string)
    method := "json"
    var extracted map[string]any
    if err := json.Unmarshal([]byte(strings.TrimSpace(answer)), &extracted); err != nil || extracted == nil {
        extracted = nil
    }
    if extracted != nil {
        if _, ok := extracted["order_id"]; !ok {
            extracted = nil
        }
    }
    if extracted == nil {
        // Fallback: детерминированный разбор ключевых полей регулярными выражениями
        method = "fallback"
        haystack := answer + " " + source
        orderRe := regexp.MustCompile(`ORD-\\d+`)
        emailRe := regexp.MustCompile(`[\\w.+-]+@[\\w-]+\\.[\\w.]+`)
        totalRe := regexp.MustCompile(`(\\d[\\d\\s]*)\\s*руб`)
        extracted = map[string]any{}
        if m := orderRe.FindString(haystack); m != "" {
            extracted["order_id"] = m
        }
        if m := emailRe.FindString(haystack); m != "" {
            extracted["customer"] = m
        }
        if m := totalRe.FindStringSubmatch(source); len(m) > 1 {
            digits := strings.ReplaceAll(m[1], " ", "")
            if total, parseErr := strconv.ParseFloat(digits, 64); parseErr == nil {
                extracted["total"] = total
            }
        }
    }
    state["extract_method"] = method
    short := answer
    if len(short) > 200 {
        short = short[:200]
    }
    return map[string]any{"extracted": extracted, "method": method, "llm_answer": short}, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Threading.Tasks;

// Извлечение структуры из текста через LLM с обязательной валидацией и fallback-разбором.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var source = args.TryGetValue("source", out var raw) && raw is string s && s.Length > 0
        ? s
        : "Заказ ORD-42 для клиента ann@example.com: 3 позиции на сумму 12500 руб.";
    var response = (Dictionary<string, object?>)(await llm.Complete(new Dictionary<string, object?>
    {
        ["prompt"] = "Извлеки из текста заказ и верни строго JSON {\\"order_id\\": str, \\"customer\\": str, \\"total\\": number}. Текст: " + source,
        ["system"] = "Ты извлекаешь структурированные данные. Отвечай только JSON без пояснений.",
    }))!;
    var answer = response.TryGetValue("text", out var t) ? t?.ToString() ?? "" : "";
    var method = "json";
    Dictionary<string, object?>? extracted = null;
    try
    {
        var candidate = JsonSerializer.Deserialize<Dictionary<string, object?>>(answer.Trim());
        if (candidate is not null && candidate.ContainsKey("order_id")) extracted = candidate;
    }
    catch (JsonException)
    {
        extracted = null;
    }
    if (extracted is null)
    {
        // Fallback: детерминированный разбор ключевых полей регулярными выражениями
        method = "fallback";
        var haystack = answer + " " + source;
        extracted = new Dictionary<string, object?>();
        var orderMatch = Regex.Match(haystack, @"ORD-\\d+");
        if (orderMatch.Success) extracted["order_id"] = orderMatch.Value;
        var emailMatch = Regex.Match(haystack, @"[\\w.+-]+@[\\w-]+\\.[\\w.]+");
        if (emailMatch.Success) extracted["customer"] = emailMatch.Value;
        var totalMatch = Regex.Match(source, @"(\\d[\\d\\s]*)\\s*руб");
        if (totalMatch.Success && double.TryParse(totalMatch.Groups[1].Value.Replace(" ", ""), out var total))
        {
            extracted["total"] = total;
        }
    }
    state["extract_method"] = method;
    return new Dictionary<string, object?>
    {
        ["extracted"] = extracted,
        ["method"] = method,
        ["llm_answer"] = answer.Length > 200 ? answer.Substring(0, 200) : answer,
    };
}
""",
}

_CSV_WRITE_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Генерация CSV из строк данных с корректным экранированием и сохранением
# в файловое хранилище — экспортный путь, обратный csv-разбору.
import csv
import io


async def run(args, state):
    rows = args.get("rows") or [
        {"sku": "A-1", "name": "Яблоко, цена за кг", "qty": 3},
        {"sku": "B-2", "name": 'Банан "эквадор"', "qty": 5},
        {"sku": "C-3", "name": "Морковь", "qty": 2},
    ]
    columns = ["sku", "name", "qty"]
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, quoting=csv.QUOTE_MINIMAL)
    writer.writeheader()
    for row in rows:
        writer.writerow({column: row.get(column, "") for column in columns})
    csv_text = buffer.getvalue()
    created = await files.create(content=csv_text, original_name="export.csv", content_mode="raw")
    # Проверка roundtrip: разбираем обратно и сверяем количество строк
    parsed = list(csv.DictReader(io.StringIO(csv_text)))
    state["csv_export_file_id"] = created["file_id"]
    return {
        "file_id": created["file_id"],
        "rows_written": len(rows),
        "rows_parsed": len(parsed),
        "roundtrip_ok": len(parsed) == len(rows),
    }
""",
    "javascript": """// Генерация CSV из строк данных с корректным экранированием и сохранением
// в файловое хранилище — экспортный путь, обратный csv-разбору.
import { parse } from 'csv-parse/sync';

async function run(args, state) {
  const rows = args.rows || [
    { sku: "A-1", name: "Яблоко, цена за кг", qty: 3 },
    { sku: "B-2", name: 'Банан "эквадор"', qty: 5 },
    { sku: "C-3", name: "Морковь", qty: 2 },
  ];
  const columns = ["sku", "name", "qty"];
  // Экранирование по RFC 4180: поле с запятой, кавычкой или переводом строки — в кавычки, кавычки удваиваются
  const escapeCell = (value) => {
    const text = String(value ?? "");
    if (/[",\\n]/.test(text)) {
      return '"' + text.replace(/"/g, '""') + '"';
    }
    return text;
  };
  const lines = [columns.join(",")];
  for (const row of rows) {
    lines.push(columns.map((column) => escapeCell(row[column])).join(","));
  }
  const csvText = lines.join("\\n") + "\\n";
  const created = await files.create({ content: csvText, original_name: "export.csv", content_mode: "raw" });
  // Проверка roundtrip: разбираем обратно и сверяем количество строк
  const parsed = parse(csvText, { columns: true, skip_empty_lines: true });
  state.csv_export_file_id = created.file_id;
  return {
    file_id: created.file_id,
    rows_written: rows.length,
    rows_parsed: parsed.length,
    roundtrip_ok: parsed.length === rows.length,
  };
}
""",
    "typescript": """// Генерация CSV из строк данных с корректным экранированием и сохранением
// в файловое хранилище — экспортный путь, обратный csv-разбору.
import { parse } from 'csv-parse/sync';

async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const rows = (args.rows as Array<Record<string, unknown>>) || [
    { sku: "A-1", name: "Яблоко, цена за кг", qty: 3 },
    { sku: "B-2", name: 'Банан "эквадор"', qty: 5 },
    { sku: "C-3", name: "Морковь", qty: 2 },
  ];
  const columns = ["sku", "name", "qty"];
  // Экранирование по RFC 4180: поле с запятой, кавычкой или переводом строки — в кавычки, кавычки удваиваются
  const escapeCell = (value: unknown): string => {
    const text = String(value ?? "");
    if (/[",\\n]/.test(text)) {
      return '"' + text.replace(/"/g, '""') + '"';
    }
    return text;
  };
  const lines = [columns.join(",")];
  for (const row of rows) {
    lines.push(columns.map((column) => escapeCell(row[column])).join(","));
  }
  const csvText = lines.join("\\n") + "\\n";
  const created = await files.create({ content: csvText, original_name: "export.csv", content_mode: "raw" });
  const fileId = (created as { file_id?: string }).file_id;
  // Проверка roundtrip: разбираем обратно и сверяем количество строк
  const parsed = parse(csvText, { columns: true, skip_empty_lines: true }) as unknown[];
  state.csv_export_file_id = fileId;
  return {
    file_id: fileId,
    rows_written: rows.length,
    rows_parsed: parsed.length,
    roundtrip_ok: parsed.length === rows.length,
  };
}
""",
    "go": """package main

import (
    "bytes"
    "encoding/csv"
    "strconv"
)

// Генерация CSV из строк данных с корректным экранированием — экспортный путь.
func run(args map[string]any, state map[string]any) (any, error) {
    rows, ok := args["rows"].([]any)
    if !ok || len(rows) == 0 {
        rows = []any{
            map[string]any{"sku": "A-1", "name": "Яблоко, цена за кг", "qty": 3.0},
            map[string]any{"sku": "B-2", "name": `Банан "эквадор"`, "qty": 5.0},
            map[string]any{"sku": "C-3", "name": "Морковь", "qty": 2.0},
        }
    }
    buffer := &bytes.Buffer{}
    writer := csv.NewWriter(buffer)
    if err := writer.Write([]string{"sku", "name", "qty"}); err != nil {
        return nil, err
    }
    for _, raw := range rows {
        row, _ := raw.(map[string]any)
        if row == nil {
            continue
        }
        sku, _ := row["sku"].(string)
        name, _ := row["name"].(string)
        qty := ""
        switch v := row["qty"].(type) {
        case float64:
            qty = strconv.Itoa(int(v))
        case string:
            qty = v
        }
        if err := writer.Write([]string{sku, name, qty}); err != nil {
            return nil, err
        }
    }
    writer.Flush()
    if err := writer.Error(); err != nil {
        return nil, err
    }
    csvText := buffer.String()
    created, err := files.Create(map[string]any{
        "content":       csvText,
        "original_name": "export.csv",
        "content_mode":  "raw",
    })
    if err != nil {
        return nil, err
    }
    createdObj, _ := created.(map[string]any)
    // Проверка roundtrip: разбираем обратно и сверяем количество строк
    reader := csv.NewReader(bytes.NewBufferString(csvText))
    parsed, err := reader.ReadAll()
    if err != nil {
        return nil, err
    }
    state["csv_export_file_id"] = createdObj["file_id"]
    return map[string]any{
        "file_id":      createdObj["file_id"],
        "rows_written": len(rows),
        "rows_parsed":  len(parsed) - 1,
        "roundtrip_ok": len(parsed)-1 == len(rows),
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Text;
using System.Threading.Tasks;

// Генерация CSV из строк данных с корректным экранированием — экспортный путь.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    List<object?> rows;
    if (args.TryGetValue("rows", out var raw) && raw is List<object?> typed && typed.Count > 0)
    {
        rows = typed;
    }
    else
    {
        rows = new List<object?>
        {
            new Dictionary<string, object?> { ["sku"] = "A-1", ["name"] = "Яблоко, цена за кг", ["qty"] = 3 },
            new Dictionary<string, object?> { ["sku"] = "B-2", ["name"] = "Банан \\"эквадор\\"", ["qty"] = 5 },
            new Dictionary<string, object?> { ["sku"] = "C-3", ["name"] = "Морковь", ["qty"] = 2 },
        };
    }
    // Экранирование по RFC 4180: поле с запятой, кавычкой или переводом строки — в кавычки, кавычки удваиваются
    string EscapeCell(object? value)
    {
        var text = value?.ToString() ?? "";
        if (text.Contains(',') || text.Contains('"') || text.Contains('\\n'))
        {
            return "\\"" + text.Replace("\\"", "\\"\\"") + "\\"";
        }
        return text;
    }
    var columns = new[] { "sku", "name", "qty" };
    var builder = new StringBuilder();
    builder.Append(string.Join(",", columns)).Append('\\n');
    foreach (var item in rows)
    {
        if (item is not Dictionary<string, object?> row) continue;
        var cells = new List<string>();
        foreach (var column in columns)
        {
            row.TryGetValue(column, out var value);
            cells.Add(EscapeCell(value));
        }
        builder.Append(string.Join(",", cells)).Append('\\n');
    }
    var csvText = builder.ToString();
    var created = (Dictionary<string, object?>)(await files.Create(new Dictionary<string, object?>
    {
        ["content"] = csvText,
        ["original_name"] = "export.csv",
        ["content_mode"] = "raw",
    }))!;
    // Проверка roundtrip: число непустых строк после заголовка равно числу записанных
    var lines = csvText.Trim().Split('\\n');
    var parsed = lines.Length - 1;
    state["csv_export_file_id"] = created["file_id"];
    return new Dictionary<string, object?>
    {
        ["file_id"] = created["file_id"],
        ["rows_written"] = rows.Count,
        ["rows_parsed"] = parsed,
        ["roundtrip_ok"] = parsed == rows.Count,
    };
}
""",
}


_TABLES_JOIN_CODE: dict[CapabilityLanguage, str] = {
    "python": """# SQL JOIN в DataTable: заказы и клиенты в двух таблицах,
# связанный запрос с агрегацией — основа аналитических выгрузок.
# session_id в state всегда в формате flow_id:context_id (контракт платформы).
async def run(args, state):
    session_id = state.get("session_id") or ""
    flow_id = session_id.split(":", 1)[0]
    created = await tables.create(
        original_name="warehouse.sqlite",
        scope="flow_session",
        flow_id=flow_id,
        session_id=session_id,
        tables=[
            {
                "name": "customers",
                "columns": [
                    {"name": "customer_id", "column_type": "integer"},
                    {"name": "name", "column_type": "text"},
                    {"name": "segment", "column_type": "text"},
                ],
            },
            {
                "name": "orders",
                "columns": [
                    {"name": "order_id", "column_type": "integer"},
                    {"name": "customer_id", "column_type": "integer"},
                    {"name": "total", "column_type": "real"},
                ],
            },
        ],
    )
    file_id = created["file_id"]
    await tables.insert(file_id=file_id, table_name="customers", rows=[
        {"customer_id": 1, "name": "Анна", "segment": "vip"},
        {"customer_id": 2, "name": "Борис", "segment": "regular"},
    ])
    await tables.insert(file_id=file_id, table_name="orders", rows=[
        {"order_id": 101, "customer_id": 1, "total": 5000.0},
        {"order_id": 102, "customer_id": 1, "total": 3000.0},
        {"order_id": 103, "customer_id": 2, "total": 1500.0},
    ])
    result = await tables.query(
        file_id=file_id,
        sql=(
            "SELECT c.name, c.segment, COUNT(o.order_id) AS orders_count, "
            "SUM(o.total) AS revenue "
            "FROM orders o JOIN customers c ON c.customer_id = o.customer_id "
            "GROUP BY c.customer_id ORDER BY revenue DESC"
        ),
    )
    state["join_file_id"] = file_id
    return {"rows": result["rows"], "columns": result["columns"], "row_count": result["row_count"]}
""",
    "javascript": """// SQL JOIN в DataTable: заказы и клиенты в двух таблицах,
// связанный запрос с агрегацией — основа аналитических выгрузок.
// session_id в state всегда в формате flow_id:context_id (контракт платформы).
async function run(args, state) {
  const sessionId = state.session_id || "";
  const flowId = sessionId.split(":")[0];
  const created = await tables.create({
    original_name: "warehouse.sqlite",
    scope: "flow_session",
    flow_id: flowId,
    session_id: sessionId,
    tables: [
      {
        name: "customers",
        columns: [
          { name: "customer_id", column_type: "integer" },
          { name: "name", column_type: "text" },
          { name: "segment", column_type: "text" },
        ],
      },
      {
        name: "orders",
        columns: [
          { name: "order_id", column_type: "integer" },
          { name: "customer_id", column_type: "integer" },
          { name: "total", column_type: "real" },
        ],
      },
    ],
  });
  const fileId = created.file_id;
  await tables.insert({
    file_id: fileId,
    table_name: "customers",
    rows: [
      { customer_id: 1, name: "Анна", segment: "vip" },
      { customer_id: 2, name: "Борис", segment: "regular" },
    ],
  });
  await tables.insert({
    file_id: fileId,
    table_name: "orders",
    rows: [
      { order_id: 101, customer_id: 1, total: 5000.0 },
      { order_id: 102, customer_id: 1, total: 3000.0 },
      { order_id: 103, customer_id: 2, total: 1500.0 },
    ],
  });
  const result = await tables.query({
    file_id: fileId,
    sql: "SELECT c.name, c.segment, COUNT(o.order_id) AS orders_count, SUM(o.total) AS revenue " +
      "FROM orders o JOIN customers c ON c.customer_id = o.customer_id " +
      "GROUP BY c.customer_id ORDER BY revenue DESC",
  });
  state.join_file_id = fileId;
  return { rows: result.rows, columns: result.columns, row_count: result.row_count };
}
""",
    "typescript": """// SQL JOIN в DataTable: заказы и клиенты в двух таблицах,
// связанный запрос с агрегацией — основа аналитических выгрузок.
// session_id в state всегда в формате flow_id:context_id (контракт платформы).
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const sessionId = (state.session_id as string) || "";
  const flowId = sessionId.split(":")[0];
  const created = await tables.create({
    original_name: "warehouse.sqlite",
    scope: "flow_session",
    flow_id: flowId,
    session_id: sessionId,
    tables: [
      {
        name: "customers",
        columns: [
          { name: "customer_id", column_type: "integer" },
          { name: "name", column_type: "text" },
          { name: "segment", column_type: "text" },
        ],
      },
      {
        name: "orders",
        columns: [
          { name: "order_id", column_type: "integer" },
          { name: "customer_id", column_type: "integer" },
          { name: "total", column_type: "real" },
        ],
      },
    ],
  });
  const fileId = (created as { file_id?: string }).file_id as string;
  await tables.insert({
    file_id: fileId,
    table_name: "customers",
    rows: [
      { customer_id: 1, name: "Анна", segment: "vip" },
      { customer_id: 2, name: "Борис", segment: "regular" },
    ],
  });
  await tables.insert({
    file_id: fileId,
    table_name: "orders",
    rows: [
      { order_id: 101, customer_id: 1, total: 5000.0 },
      { order_id: 102, customer_id: 1, total: 3000.0 },
      { order_id: 103, customer_id: 2, total: 1500.0 },
    ],
  });
  const result = await tables.query({
    file_id: fileId,
    sql: "SELECT c.name, c.segment, COUNT(o.order_id) AS orders_count, SUM(o.total) AS revenue " +
      "FROM orders o JOIN customers c ON c.customer_id = o.customer_id " +
      "GROUP BY c.customer_id ORDER BY revenue DESC",
  }) as { rows: unknown[]; columns: string[]; row_count: number };
  state.join_file_id = fileId;
  return { rows: result.rows, columns: result.columns, row_count: result.row_count };
}
""",
    "go": """package main

// SQL JOIN в DataTable: заказы и клиенты, связанный запрос с агрегацией.
// session_id в state всегда в формате flow_id:context_id (контракт платформы).
func run(args map[string]any, state map[string]any) (any, error) {
    sessionID, _ := state["session_id"].(string)
    flowID := sessionID
    for i, ch := range sessionID {
        if ch == ':' {
            flowID = sessionID[:i]
            break
        }
    }
    created, err := tables.Create(map[string]any{
        "original_name": "warehouse.sqlite",
        "scope":         "flow_session",
        "flow_id":       flowID,
        "session_id":    sessionID,
        "tables": []any{
            map[string]any{
                "name": "customers",
                "columns": []any{
                    map[string]any{"name": "customer_id", "column_type": "integer"},
                    map[string]any{"name": "name", "column_type": "text"},
                    map[string]any{"name": "segment", "column_type": "text"},
                },
            },
            map[string]any{
                "name": "orders",
                "columns": []any{
                    map[string]any{"name": "order_id", "column_type": "integer"},
                    map[string]any{"name": "customer_id", "column_type": "integer"},
                    map[string]any{"name": "total", "column_type": "real"},
                },
            },
        },
    })
    if err != nil {
        return nil, err
    }
    createdObj, _ := created.(map[string]any)
    fileID, _ := createdObj["file_id"].(string)
    if _, err := tables.Insert(map[string]any{
        "file_id":    fileID,
        "table_name": "customers",
        "rows": []any{
            map[string]any{"customer_id": 1, "name": "Анна", "segment": "vip"},
            map[string]any{"customer_id": 2, "name": "Борис", "segment": "regular"},
        },
    }); err != nil {
        return nil, err
    }
    if _, err := tables.Insert(map[string]any{
        "file_id":    fileID,
        "table_name": "orders",
        "rows": []any{
            map[string]any{"order_id": 101, "customer_id": 1, "total": 5000.0},
            map[string]any{"order_id": 102, "customer_id": 1, "total": 3000.0},
            map[string]any{"order_id": 103, "customer_id": 2, "total": 1500.0},
        },
    }); err != nil {
        return nil, err
    }
    result, err := tables.Query(map[string]any{
        "file_id": fileID,
        "sql": "SELECT c.name, c.segment, COUNT(o.order_id) AS orders_count, SUM(o.total) AS revenue " +
            "FROM orders o JOIN customers c ON c.customer_id = o.customer_id " +
            "GROUP BY c.customer_id ORDER BY revenue DESC",
    })
    if err != nil {
        return nil, err
    }
    resultObj, _ := result.(map[string]any)
    state["join_file_id"] = fileID
    return map[string]any{
        "rows":      resultObj["rows"],
        "columns":   resultObj["columns"],
        "row_count": resultObj["row_count"],
    }, nil
}
""",
    "csharp": """using System.Collections.Generic;
using System.Threading.Tasks;

// SQL JOIN в DataTable: заказы и клиенты, связанный запрос с агрегацией.
// session_id в state всегда в формате flow_id:context_id (контракт платформы).
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var sessionId = state.TryGetValue("session_id", out var sid) ? sid?.ToString() ?? "" : "";
    var flowId = sessionId.Split(':')[0];
    var created = (Dictionary<string, object?>)(await tables.Create(new Dictionary<string, object?>
    {
        ["original_name"] = "warehouse.sqlite",
        ["scope"] = "flow_session",
        ["flow_id"] = flowId,
        ["session_id"] = sessionId,
        ["tables"] = new List<object?>
        {
            new Dictionary<string, object?>
            {
                ["name"] = "customers",
                ["columns"] = new List<object?>
                {
                    new Dictionary<string, object?> { ["name"] = "customer_id", ["column_type"] = "integer" },
                    new Dictionary<string, object?> { ["name"] = "name", ["column_type"] = "text" },
                    new Dictionary<string, object?> { ["name"] = "segment", ["column_type"] = "text" },
                },
            },
            new Dictionary<string, object?>
            {
                ["name"] = "orders",
                ["columns"] = new List<object?>
                {
                    new Dictionary<string, object?> { ["name"] = "order_id", ["column_type"] = "integer" },
                    new Dictionary<string, object?> { ["name"] = "customer_id", ["column_type"] = "integer" },
                    new Dictionary<string, object?> { ["name"] = "total", ["column_type"] = "real" },
                },
            },
        },
    }))!;
    var fileId = created["file_id"]?.ToString() ?? "";
    await tables.Insert(new Dictionary<string, object?>
    {
        ["file_id"] = fileId,
        ["table_name"] = "customers",
        ["rows"] = new List<object?>
        {
            new Dictionary<string, object?> { ["customer_id"] = 1, ["name"] = "Анна", ["segment"] = "vip" },
            new Dictionary<string, object?> { ["customer_id"] = 2, ["name"] = "Борис", ["segment"] = "regular" },
        },
    });
    await tables.Insert(new Dictionary<string, object?>
    {
        ["file_id"] = fileId,
        ["table_name"] = "orders",
        ["rows"] = new List<object?>
        {
            new Dictionary<string, object?> { ["order_id"] = 101, ["customer_id"] = 1, ["total"] = 5000.0 },
            new Dictionary<string, object?> { ["order_id"] = 102, ["customer_id"] = 1, ["total"] = 3000.0 },
            new Dictionary<string, object?> { ["order_id"] = 103, ["customer_id"] = 2, ["total"] = 1500.0 },
        },
    });
    var result = (Dictionary<string, object?>)(await tables.Query(new Dictionary<string, object?>
    {
        ["file_id"] = fileId,
        ["sql"] = "SELECT c.name, c.segment, COUNT(o.order_id) AS orders_count, SUM(o.total) AS revenue " +
                  "FROM orders o JOIN customers c ON c.customer_id = o.customer_id " +
                  "GROUP BY c.customer_id ORDER BY revenue DESC",
    }))!;
    state["join_file_id"] = fileId;
    return new Dictionary<string, object?>
    {
        ["rows"] = result["rows"],
        ["columns"] = result["columns"],
        ["row_count"] = result["row_count"],
    };
}
""",
}

_FILES_GREP_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Поиск по содержимому файлов: создание заметок и files.grep по подстроке —
# discovery-паттерн для потоков, где нода ищет ранее созданные артефакты.
async def run(args, state):
    needle = args.get("needle") or "внутренний кодекс"
    first = await files.create(
        content="Правила компании: внутренний кодекс требует ревью кода.",
        original_name="policy-note.txt",
        content_mode="raw",
    )
    second = await files.create(
        content="Прайс-лист на запчасти без всяких правил.",
        original_name="price-note.txt",
        content_mode="raw",
    )
    found = await files.grep(pattern=needle, glob="*-note.txt", limit=10)
    matches = found.get("matches") or []
    hit_files = sorted({str(match.get("original_name") or match.get("file_name") or "") for match in matches})
    state["grep_hits"] = len(matches)
    return {
        "matches": len(matches),
        "hit_files": hit_files,
        "created": [first["file_id"], second["file_id"]],
    }
""",
    "javascript": """// Поиск по содержимому файлов: создание заметок и files.grep по подстроке —
// discovery-паттерн для потоков, где нода ищет ранее созданные артефакты.
async function run(args, state) {
  const needle = args.needle || "внутренний кодекс";
  const first = await files.create({
    content: "Правила компании: внутренний кодекс требует ревью кода.",
    original_name: "policy-note.txt",
    content_mode: "raw",
  });
  const second = await files.create({
    content: "Прайс-лист на запчасти без всяких правил.",
    original_name: "price-note.txt",
    content_mode: "raw",
  });
  const found = await files.grep({ pattern: needle, glob: "*-note.txt", limit: 10 });
  const matches = found.matches || [];
  const hitFiles = [...new Set(matches.map((match) => String(match.original_name || match.file_name || "")))].sort();
  state.grep_hits = matches.length;
  return {
    matches: matches.length,
    hit_files: hitFiles,
    created: [first.file_id, second.file_id],
  };
}
""",
    "typescript": """// Поиск по содержимому файлов: создание заметок и files.grep по подстроке —
// discovery-паттерн для потоков, где нода ищет ранее созданные артефакты.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const needle = (args.needle as string) || "внутренний кодекс";
  const first = await files.create({
    content: "Правила компании: внутренний кодекс требует ревью кода.",
    original_name: "policy-note.txt",
    content_mode: "raw",
  });
  const second = await files.create({
    content: "Прайс-лист на запчасти без всяких правил.",
    original_name: "price-note.txt",
    content_mode: "raw",
  });
  const found = await files.grep({ pattern: needle, glob: "*-note.txt", limit: 10 }) as {
    matches?: Array<Record<string, unknown>>;
  };
  const matches = found.matches || [];
  const hitFiles = [...new Set(matches.map((match) => String(match.original_name || match.file_name || "")))].sort();
  state.grep_hits = matches.length;
  return {
    matches: matches.length,
    hit_files: hitFiles,
    created: [
      (first as { file_id?: string }).file_id,
      (second as { file_id?: string }).file_id,
    ],
  };
}
""",
    "go": """package main

import (
    "sort"
)

// Поиск по содержимому файлов: создание заметок и files.grep по подстроке.
func run(args map[string]any, state map[string]any) (any, error) {
    needle, _ := args["needle"].(string)
    if needle == "" {
        needle = "внутренний кодекс"
    }
    first, err := files.Create(map[string]any{
        "content":       "Правила компании: внутренний кодекс требует ревью кода.",
        "original_name": "policy-note.txt",
        "content_mode":  "raw",
    })
    if err != nil {
        return nil, err
    }
    second, err := files.Create(map[string]any{
        "content":       "Прайс-лист на запчасти без всяких правил.",
        "original_name": "price-note.txt",
        "content_mode":  "raw",
    })
    if err != nil {
        return nil, err
    }
    found, err := files.Grep(map[string]any{
        "pattern": needle,
        "glob":    "*-note.txt",
        "limit":   10,
    })
    if err != nil {
        return nil, err
    }
    foundObj, _ := found.(map[string]any)
    matches, _ := foundObj["matches"].([]any)
    seen := map[string]bool{}
    hitFiles := []string{}
    for _, rawMatch := range matches {
        match, _ := rawMatch.(map[string]any)
        if match == nil {
            continue
        }
        name, _ := match["original_name"].(string)
        if name == "" {
            name, _ = match["file_name"].(string)
        }
        if name != "" && !seen[name] {
            seen[name] = true
            hitFiles = append(hitFiles, name)
        }
    }
    sort.Strings(hitFiles)
    firstObj, _ := first.(map[string]any)
    secondObj, _ := second.(map[string]any)
    state["grep_hits"] = len(matches)
    return map[string]any{
        "matches":   len(matches),
        "hit_files": hitFiles,
        "created":   []any{firstObj["file_id"], secondObj["file_id"]},
    }, nil
}
""",
    "csharp": """using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Поиск по содержимому файлов: создание заметок и files.grep по подстроке.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var needle = args.TryGetValue("needle", out var raw) && raw is string s && s.Length > 0
        ? s
        : "внутренний кодекс";
    var first = (Dictionary<string, object?>)(await files.Create(new Dictionary<string, object?>
    {
        ["content"] = "Правила компании: внутренний кодекс требует ревью кода.",
        ["original_name"] = "policy-note.txt",
        ["content_mode"] = "raw",
    }))!;
    var second = (Dictionary<string, object?>)(await files.Create(new Dictionary<string, object?>
    {
        ["content"] = "Прайс-лист на запчасти без всяких правил.",
        ["original_name"] = "price-note.txt",
        ["content_mode"] = "raw",
    }))!;
    var found = (Dictionary<string, object?>)(await files.Grep(new Dictionary<string, object?>
    {
        ["pattern"] = needle,
        ["glob"] = "*-note.txt",
        ["limit"] = 10,
    }))!;
    var matches = found.TryGetValue("matches", out var m) && m is List<object?> list ? list : new List<object?>();
    var hitFiles = matches
        .OfType<Dictionary<string, object?>>()
        .Select(match =>
        {
            if (match.TryGetValue("original_name", out var n) && n is string on && on.Length > 0) return on;
            return match.TryGetValue("file_name", out var f) ? f?.ToString() ?? "" : "";
        })
        .Where(name => name.Length > 0)
        .Distinct()
        .OrderBy(name => name)
        .ToList();
    state["grep_hits"] = matches.Count;
    return new Dictionary<string, object?>
    {
        ["matches"] = matches.Count,
        ["hit_files"] = hitFiles,
        ["created"] = new List<object?> { first["file_id"], second["file_id"] },
    };
}
""",
}

_DATA_RESILIENT_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Устойчивая пакетная обработка: сбой одного элемента не роняет пакет —
# ошибки собираются с контекстом, валидные результаты доезжают полностью.
# Паттерн ETL и интеграций, где частичный результат лучше полного отказа.
async def run(args, state):
    items = args.get("items") or [
        {"sku": "A-1", "qty": 3, "price": 100.0},
        {"sku": "B-2", "qty": "много", "price": 250.0},
        {"sku": "C-3", "qty": 2, "price": 50.0},
        {"sku": "", "qty": 1, "price": 10.0},
        {"sku": "D-4", "qty": 7, "price": 80.0},
    ]
    processed = []
    errors = []
    for index, item in enumerate(items):
        try:
            sku = str(item.get("sku") or "").strip()
            if not sku:
                raise ValueError("пустой sku")
            qty = float(item.get("qty"))
            price = float(item.get("price"))
            processed.append({"sku": sku, "line_total": round(qty * price, 2)})
        except (TypeError, ValueError) as exc:
            errors.append({"index": index, "sku": item.get("sku"), "error": str(exc)})
    state["resilient_errors"] = len(errors)
    return {
        "processed": processed,
        "processed_count": len(processed),
        "errors": errors,
        "error_count": len(errors),
        "total": round(sum(row["line_total"] for row in processed), 2),
    }
""",
    "javascript": """// Устойчивая пакетная обработка: сбой одного элемента не роняет пакет —
// ошибки собираются с контекстом, валидные результаты доезжают полностью.
// Паттерн ETL и интеграций, где частичный результат лучше полного отказа.
async function run(args, state) {
  const items = args.items || [
    { sku: "A-1", qty: 3, price: 100.0 },
    { sku: "B-2", qty: "много", price: 250.0 },
    { sku: "C-3", qty: 2, price: 50.0 },
    { sku: "", qty: 1, price: 10.0 },
    { sku: "D-4", qty: 7, price: 80.0 },
  ];
  const processed = [];
  const errors = [];
  items.forEach((item, index) => {
    try {
      const sku = String(item.sku || "").trim();
      if (!sku) throw new Error("пустой sku");
      const qty = Number(item.qty);
      const price = Number(item.price);
      if (Number.isNaN(qty) || Number.isNaN(price)) throw new Error("qty/price не числа");
      processed.push({ sku, line_total: Math.round(qty * price * 100) / 100 });
    } catch (err) {
      errors.push({ index, sku: item.sku, error: String(err.message || err) });
    }
  });
  state.resilient_errors = errors.length;
  return {
    processed,
    processed_count: processed.length,
    errors,
    error_count: errors.length,
    total: Math.round(processed.reduce((sum, row) => sum + row.line_total, 0) * 100) / 100,
  };
}
""",
    "typescript": """// Устойчивая пакетная обработка: сбой одного элемента не роняет пакет —
// ошибки собираются с контекстом, валидные результаты доезжают полностью.
// Паттерн ETL и интеграций, где частичный результат лучше полного отказа.
interface PipelineItem {
  sku?: string;
  qty?: unknown;
  price?: unknown;
}

async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const items = (args.items as PipelineItem[]) || [
    { sku: "A-1", qty: 3, price: 100.0 },
    { sku: "B-2", qty: "много", price: 250.0 },
    { sku: "C-3", qty: 2, price: 50.0 },
    { sku: "", qty: 1, price: 10.0 },
    { sku: "D-4", qty: 7, price: 80.0 },
  ];
  const processed: Array<Record<string, unknown>> = [];
  const errors: Array<Record<string, unknown>> = [];
  items.forEach((item, index) => {
    try {
      const sku = String(item.sku || "").trim();
      if (!sku) throw new Error("пустой sku");
      const qty = Number(item.qty);
      const price = Number(item.price);
      if (Number.isNaN(qty) || Number.isNaN(price)) throw new Error("qty/price не числа");
      processed.push({ sku, line_total: Math.round(qty * price * 100) / 100 });
    } catch (err) {
      errors.push({ index, sku: item.sku, error: String((err as Error).message || err) });
    }
  });
  state.resilient_errors = errors.length;
  return {
    processed,
    processed_count: processed.length,
    errors,
    error_count: errors.length,
    total: Math.round(processed.reduce((sum, row) => sum + (row.line_total as number), 0) * 100) / 100,
  };
}
""",
    "go": """package main

import (
    "strings"
)

// Устойчивая пакетная обработка: сбой элемента не роняет пакет,
// ошибки собираются с контекстом — частичный результат лучше отказа.
func run(args map[string]any, state map[string]any) (any, error) {
    items, ok := args["items"].([]any)
    if !ok || len(items) == 0 {
        items = []any{
            map[string]any{"sku": "A-1", "qty": 3.0, "price": 100.0},
            map[string]any{"sku": "B-2", "qty": "много", "price": 250.0},
            map[string]any{"sku": "C-3", "qty": 2.0, "price": 50.0},
            map[string]any{"sku": "", "qty": 1.0, "price": 10.0},
            map[string]any{"sku": "D-4", "qty": 7.0, "price": 80.0},
        }
    }
    processed := []any{}
    errs := []any{}
    total := 0.0
    for index, raw := range items {
        item, _ := raw.(map[string]any)
        if item == nil {
            errs = append(errs, map[string]any{"index": index, "sku": nil, "error": "элемент не объект"})
            continue
        }
        sku, _ := item["sku"].(string)
        sku = strings.TrimSpace(sku)
        if sku == "" {
            errs = append(errs, map[string]any{"index": index, "sku": item["sku"], "error": "пустой sku"})
            continue
        }
        qty, qtyOk := item["qty"].(float64)
        price, priceOk := item["price"].(float64)
        if !qtyOk || !priceOk {
            errs = append(errs, map[string]any{"index": index, "sku": sku, "error": "qty/price не числа"})
            continue
        }
        lineTotal := qty * price
        total += lineTotal
        processed = append(processed, map[string]any{"sku": sku, "line_total": lineTotal})
    }
    state["resilient_errors"] = len(errs)
    return map[string]any{
        "processed":       processed,
        "processed_count": len(processed),
        "errors":          errs,
        "error_count":     len(errs),
        "total":           total,
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Threading.Tasks;

// Устойчивая пакетная обработка: сбой элемента не роняет пакет,
// ошибки собираются с контекстом — частичный результат лучше отказа.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    List<object?> items;
    if (args.TryGetValue("items", out var raw) && raw is List<object?> typed && typed.Count > 0)
    {
        items = typed;
    }
    else
    {
        items = new List<object?>
        {
            new Dictionary<string, object?> { ["sku"] = "A-1", ["qty"] = 3.0, ["price"] = 100.0 },
            new Dictionary<string, object?> { ["sku"] = "B-2", ["qty"] = "много", ["price"] = 250.0 },
            new Dictionary<string, object?> { ["sku"] = "C-3", ["qty"] = 2.0, ["price"] = 50.0 },
            new Dictionary<string, object?> { ["sku"] = "", ["qty"] = 1.0, ["price"] = 10.0 },
            new Dictionary<string, object?> { ["sku"] = "D-4", ["qty"] = 7.0, ["price"] = 80.0 },
        };
    }
    var processed = new List<Dictionary<string, object?>>();
    var errors = new List<Dictionary<string, object?>>();
    var total = 0.0;
    for (var index = 0; index < items.Count; index++)
    {
        if (items[index] is not Dictionary<string, object?> item) continue;
        var sku = item.TryGetValue("sku", out var s) ? s?.ToString()?.Trim() ?? "" : "";
        if (sku.Length == 0)
        {
            errors.Add(new Dictionary<string, object?> { ["index"] = index, ["sku"] = item.TryGetValue("sku", out var sk) ? sk : null, ["error"] = "пустой sku" });
            continue;
        }
        double qty;
        double price;
        try
        {
            qty = Convert.ToDouble(item.TryGetValue("qty", out var q) ? q : null);
            price = Convert.ToDouble(item.TryGetValue("price", out var p) ? p : null);
        }
        catch (Exception)
        {
            errors.Add(new Dictionary<string, object?> { ["index"] = index, ["sku"] = sku, ["error"] = "qty/price не числа" });
            continue;
        }
        var lineTotal = Math.Round(qty * price, 2);
        total += lineTotal;
        processed.Add(new Dictionary<string, object?> { ["sku"] = sku, ["line_total"] = lineTotal });
    }
    state["resilient_errors"] = errors.Count;
    return new Dictionary<string, object?>
    {
        ["processed"] = processed,
        ["processed_count"] = processed.Count,
        ["errors"] = errors,
        ["error_count"] = errors.Count,
        ["total"] = Math.Round(total, 2),
    };
}
""",
}


_HTTP_PARALLEL_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Параллельные HTTP-запросы: несколько страниц API загружаются конкурентно
# через asyncio.gather — ускорение выгрузок в разы против последовательного обхода.
import asyncio
import json


async def run(args, state):
    base_url = args.get("url") or ""
    if not base_url:
        raise ValueError("url is required")

    async def fetch_page(page: int) -> list:
        response = await http.get(url=f"{base_url}?page={page}&per_page=3", timeout_seconds=15)
        if response["status_code"] != 200:
            raise ValueError(f"page {page}: HTTP {response['status_code']}")
        return json.loads(response["body_text"])["items"]

    # Три страницы конкурентно — один раунд сетевого ожидания вместо трёх
    pages = await asyncio.gather(fetch_page(1), fetch_page(2), fetch_page(3))
    items = [item for page_items in pages for item in page_items]
    state["parallel_items"] = len(items)
    return {
        "pages": len(pages),
        "items": len(items),
        "names": [item["name"] for item in items],
        "total_price": round(sum(item["price"] for item in items), 2),
    }
""",
    "javascript": """// Параллельные HTTP-запросы: несколько страниц API загружаются конкурентно
// через Promise.all — ускорение выгрузок в разы против последовательного обхода.
async function run(args, state) {
  const baseUrl = args.url || "";
  if (!baseUrl) throw new Error("url is required");
  const fetchPage = async (page) => {
    const response = await http.get({ url: `${baseUrl}?page=${page}&per_page=3`, timeout_seconds: 15 });
    if (response.status_code !== 200) throw new Error(`page ${page}: HTTP ${response.status_code}`);
    return JSON.parse(response.body_text).items;
  };
  // Три страницы конкурентно — один раунд сетевого ожидания вместо трёх
  const pages = await Promise.all([fetchPage(1), fetchPage(2), fetchPage(3)]);
  const items = pages.flat();
  state.parallel_items = items.length;
  return {
    pages: pages.length,
    items: items.length,
    names: items.map((item) => item.name),
    total_price: Math.round(items.reduce((sum, item) => sum + item.price, 0) * 100) / 100,
  };
}
""",
    "typescript": """// Параллельные HTTP-запросы: несколько страниц API загружаются конкурентно
// через Promise.all — ускорение выгрузок в разы против последовательного обхода.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const baseUrl = (args.url as string) || "";
  if (!baseUrl) throw new Error("url is required");
  const fetchPage = async (page: number): Promise<Array<Record<string, unknown>>> => {
    const response = await http.get({ url: `${baseUrl}?page=${page}&per_page=3`, timeout_seconds: 15 });
    if ((response as { status_code?: number }).status_code !== 200) {
      throw new Error(`page ${page}: HTTP ${(response as { status_code?: number }).status_code}`);
    }
    return JSON.parse((response as { body_text?: string }).body_text as string).items;
  };
  // Три страницы конкурентно — один раунд сетевого ожидания вместо трёх
  const pages = await Promise.all([fetchPage(1), fetchPage(2), fetchPage(3)]);
  const items = pages.flat() as Array<{ name: string; price: number }>;
  state.parallel_items = items.length;
  return {
    pages: pages.length,
    items: items.length,
    names: items.map((item) => item.name),
    total_price: Math.round(items.reduce((sum, item) => sum + item.price, 0) * 100) / 100,
  };
}
""",
    "go": """package main

import (
    "encoding/json"
    "fmt"
)

// Параллельные HTTP-запросы: страницы API загружаются конкурентно
// через goroutine и канала завершения — ускорение выгрузок в разы.
func run(args map[string]any, state map[string]any) (any, error) {
    baseURL, _ := args["url"].(string)
    if baseURL == "" {
        return nil, fmt.Errorf("url is required")
    }
    type pageResult struct {
        items []map[string]any
        err   error
    }
    results := make([]pageResult, 3)
    done := make(chan bool, 3)
    for page := 1; page <= 3; page++ {
        go func(index int) {
            defer func() { done <- true }()
            url := fmt.Sprintf("%s?page=%d&per_page=3", baseURL, index+1)
            response, err := http.Get(map[string]any{"url": url, "timeout_seconds": 15})
            if err != nil {
                results[index] = pageResult{err: err}
                return
            }
            responseObj, _ := response.(map[string]any)
            if int(responseObj["status_code"].(float64)) != 200 {
                results[index] = pageResult{err: fmt.Errorf("HTTP %v", responseObj["status_code"])}
                return
            }
            bodyText, _ := responseObj["body_text"].(string)
            var parsed map[string]any
            if err := json.Unmarshal([]byte(bodyText), &parsed); err != nil {
                results[index] = pageResult{err: err}
                return
            }
            rawItems, _ := parsed["items"].([]any)
            items := []map[string]any{}
            for _, rawItem := range rawItems {
                if item, ok := rawItem.(map[string]any); ok {
                    items = append(items, item)
                }
            }
            results[index] = pageResult{items: items}
        }(page - 1)
    }
    for i := 0; i < 3; i++ {
        <-done
    }
    names := []string{}
    totalPrice := 0.0
    count := 0
    for _, result := range results {
        if result.err != nil {
            return nil, result.err
        }
        for _, item := range result.items {
            name, _ := item["name"].(string)
            names = append(names, name)
            price, _ := item["price"].(float64)
            totalPrice += price
            count++
        }
    }
    state["parallel_items"] = count
    return map[string]any{
        "pages":       3,
        "items":       count,
        "names":       names,
        "total_price": totalPrice,
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
using System.Threading.Tasks;

// Параллельные HTTP-запросы: страницы API загружаются конкурентно
// через Task.WhenAll — ускорение выгрузок в разы.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var baseUrl = args.TryGetValue("url", out var raw) && raw is string s && s.Length > 0
        ? s
        : "";
    if (baseUrl.Length == 0) throw new InvalidOperationException("url is required");
    async Task<List<Dictionary<string, object?>>> FetchPage(int page)
    {
        var response = (Dictionary<string, object?>)(await http.Get(new Dictionary<string, object?>
        {
            ["url"] = $"{baseUrl}?page={page}&per_page=3",
            ["timeout_seconds"] = 15,
        }))!;
        var status = Convert.ToInt32(response["status_code"]);
        if (status != 200) throw new InvalidOperationException($"page {page}: HTTP {status}");
        var parsed = JsonSerializer.Deserialize<Dictionary<string, object?>>(
            response["body_text"]?.ToString() ?? "{}"
        );
        var items = new List<Dictionary<string, object?>>();
        if (parsed is not null && parsed.TryGetValue("items", out var rawItems) && rawItems is JsonElement element)
        {
            foreach (var item in element.EnumerateArray())
            {
                items.Add(JsonSerializer.Deserialize<Dictionary<string, object?>>(item.GetRawText())!);
            }
        }
        return items;
    }
    // Три страницы конкурентно — один раунд сетевого ожидания вместо трёх
    var pages = await Task.WhenAll(FetchPage(1), FetchPage(2), FetchPage(3));
    var items = pages.SelectMany(page => page).ToList();
    var totalPrice = 0.0;
    var names = new List<string>();
    foreach (var item in items)
    {
        if (item.TryGetValue("name", out var n) && n is not null) names.Add(n.ToString() ?? "");
        if (item.TryGetValue("price", out var p) && p is JsonElement priceEl && priceEl.ValueKind == JsonValueKind.Number)
        {
            // JsonElement.GetDouble не зависит от культуры — Convert.ToDouble(string) в ru-RU падает на точке
            totalPrice += priceEl.GetDouble();
        }
    }
    state["parallel_items"] = items.Count;
    return new Dictionary<string, object?>
    {
        ["pages"] = pages.Length,
        ["items"] = items.Count,
        ["names"] = names,
        ["total_price"] = Math.Round(totalPrice, 2),
    };
}
""",
}

_TABLES_DISCOVERY_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Интроспекция DataTable: создание таблицы, список таблиц в файле и чтение
# схемы колонок — паттерн адаптивных нод, работающих с неизвестной структурой.
# session_id в state всегда в формате flow_id:context_id (контракт платформы).
async def run(args, state):
    session_id = state.get("session_id") or ""
    flow_id = session_id.split(":", 1)[0]
    created = await tables.create(
        original_name="catalog.sqlite",
        scope="flow_session",
        flow_id=flow_id,
        session_id=session_id,
        tables=[{
            "name": "products",
            "columns": [
                {"name": "sku", "column_type": "text"},
                {"name": "title", "column_type": "text"},
                {"name": "price", "column_type": "real"},
            ],
        }],
    )
    file_id = created["file_id"]
    # tables.list возвращает snapshot файла: schema_snapshot.tables[{name, row_count, columns}]
    snapshot = await tables.list(file_id=file_id)
    schema_snapshot = snapshot.get("schema_snapshot") or {}
    tables_list = schema_snapshot.get("tables") or []
    table_names = [str(item.get("name") or "") for item in tables_list if isinstance(item, dict)]
    first_table = tables_list[0] if tables_list else {}
    columns = first_table.get("columns") or []
    column_names = [str(col.get("name") or "") for col in columns if isinstance(col, dict)]
    state["discovery_file_id"] = file_id
    return {
        "tables": table_names,
        "columns": column_names,
        "column_count": len(column_names),
    }
""",
    "javascript": """// Интроспекция DataTable: создание таблицы, список таблиц в файле и чтение
// схемы колонок — паттерн адаптивных нод, работающих с неизвестной структурой.
// session_id в state всегда в формате flow_id:context_id (контракт платформы).
async function run(args, state) {
  const sessionId = state.session_id || "";
  const flowId = sessionId.split(":")[0];
  const created = await tables.create({
    original_name: "catalog.sqlite",
    scope: "flow_session",
    flow_id: flowId,
    session_id: sessionId,
    tables: [{
      name: "products",
      columns: [
        { name: "sku", column_type: "text" },
        { name: "title", column_type: "text" },
        { name: "price", column_type: "real" },
      ],
    }],
  });
  const fileId = created.file_id;
  // tables.list возвращает snapshot файла: schema_snapshot.tables[{name, row_count, columns}]
  const snapshot = await tables.list({ file_id: fileId });
  const schemaSnapshot = snapshot.schema_snapshot || {};
  const tablesList = schemaSnapshot.tables || [];
  const tableNames = tablesList.map((item) => String(item.name || ""));
  const firstTable = tablesList[0] || {};
  const columns = firstTable.columns || [];
  const columnNames = columns.map((col) => String(col.name || ""));
  state.discovery_file_id = fileId;
  return { tables: tableNames, columns: columnNames, column_count: columnNames.length };
}
""",
    "typescript": """// Интроспекция DataTable: создание таблицы, список таблиц в файле и чтение
// схемы колонок — паттерн адаптивных нод, работающих с неизвестной структурой.
// session_id в state всегда в формате flow_id:context_id (контракт платформы).
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const sessionId = (state.session_id as string) || "";
  const flowId = sessionId.split(":")[0];
  const created = await tables.create({
    original_name: "catalog.sqlite",
    scope: "flow_session",
    flow_id: flowId,
    session_id: sessionId,
    tables: [{
      name: "products",
      columns: [
        { name: "sku", column_type: "text" },
        { name: "title", column_type: "text" },
        { name: "price", column_type: "real" },
      ],
    }],
  });
  const fileId = (created as { file_id?: string }).file_id as string;
  // tables.list возвращает snapshot файла: schema_snapshot.tables[{name, row_count, columns}]
  const snapshot = await tables.list({ file_id: fileId }) as {
    schema_snapshot?: { tables?: Array<{ name?: string; columns?: Array<{ name?: string }> }> };
  };
  const tablesList = snapshot.schema_snapshot?.tables || [];
  const tableNames = tablesList.map((item) => String(item.name || ""));
  const firstTable = tablesList[0];
  const columnNames = (firstTable?.columns || []).map((col) => String(col.name || ""));
  state.discovery_file_id = fileId;
  return { tables: tableNames, columns: columnNames, column_count: columnNames.length };
}
""",
    "go": """package main

// Интроспекция DataTable: создание таблицы, список таблиц и чтение схемы колонок.
// session_id в state всегда в формате flow_id:context_id (контракт платформы).
func run(args map[string]any, state map[string]any) (any, error) {
    sessionID, _ := state["session_id"].(string)
    flowID := sessionID
    for i, ch := range sessionID {
        if ch == ':' {
            flowID = sessionID[:i]
            break
        }
    }
    created, err := tables.Create(map[string]any{
        "original_name": "catalog.sqlite",
        "scope":         "flow_session",
        "flow_id":       flowID,
        "session_id":    sessionID,
        "tables": []any{
            map[string]any{
                "name": "products",
                "columns": []any{
                    map[string]any{"name": "sku", "column_type": "text"},
                    map[string]any{"name": "title", "column_type": "text"},
                    map[string]any{"name": "price", "column_type": "real"},
                },
            },
        },
    })
    if err != nil {
        return nil, err
    }
    createdObj, _ := created.(map[string]any)
    fileID, _ := createdObj["file_id"].(string)
    // tables.list возвращает snapshot файла: schema_snapshot.tables[{name, row_count, columns}]
    snapshot, err := tables.List(map[string]any{"file_id": fileID})
    if err != nil {
        return nil, err
    }
    snapshotObj, _ := snapshot.(map[string]any)
    schemaSnapshot, _ := snapshotObj["schema_snapshot"].(map[string]any)
    tableNames := []string{}
    columnNames := []string{}
    rawTables, _ := schemaSnapshot["tables"].([]any)
    for index, rawTable := range rawTables {
        table, _ := rawTable.(map[string]any)
        if table == nil {
            continue
        }
        if name, ok := table["name"].(string); ok {
            tableNames = append(tableNames, name)
        }
        if index == 0 {
            if rawColumns, ok := table["columns"].([]any); ok {
                for _, rawColumn := range rawColumns {
                    if column, ok := rawColumn.(map[string]any); ok {
                        if colName, ok := column["name"].(string); ok {
                            columnNames = append(columnNames, colName)
                        }
                    }
                }
            }
        }
    }
    state["discovery_file_id"] = fileID
    return map[string]any{
        "tables":       tableNames,
        "columns":      columnNames,
        "column_count": len(columnNames),
    }, nil
}
""",
    "csharp": """using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Интроспекция DataTable: создание таблицы, список таблиц и чтение схемы колонок.
// session_id в state всегда в формате flow_id:context_id (контракт платформы).
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var sessionId = state.TryGetValue("session_id", out var sid) ? sid?.ToString() ?? "" : "";
    var flowId = sessionId.Split(':')[0];
    var created = (Dictionary<string, object?>)(await tables.Create(new Dictionary<string, object?>
    {
        ["original_name"] = "catalog.sqlite",
        ["scope"] = "flow_session",
        ["flow_id"] = flowId,
        ["session_id"] = sessionId,
        ["tables"] = new List<object?>
        {
            new Dictionary<string, object?>
            {
                ["name"] = "products",
                ["columns"] = new List<object?>
                {
                    new Dictionary<string, object?> { ["name"] = "sku", ["column_type"] = "text" },
                    new Dictionary<string, object?> { ["name"] = "title", ["column_type"] = "text" },
                    new Dictionary<string, object?> { ["name"] = "price", ["column_type"] = "real" },
                },
            },
        },
    }))!;
    var fileId = created["file_id"]?.ToString() ?? "";
    // tables.list возвращает snapshot файла: schema_snapshot.tables[{name, row_count, columns}]
    var snapshot = (Dictionary<string, object?>)(await tables.List(new Dictionary<string, object?>
    {
        ["file_id"] = fileId,
    }))!;
    var tableNames = new List<string>();
    var columnNames = new List<string>();
    if (snapshot.TryGetValue("schema_snapshot", out var ssRaw) && ssRaw is Dictionary<string, object?> schemaSnapshot
        && schemaSnapshot.TryGetValue("tables", out var tablesRaw) && tablesRaw is List<object?> tablesList)
    {
        var index = 0;
        foreach (var rawTable in tablesList)
        {
            if (rawTable is not Dictionary<string, object?> table) continue;
            if (table.TryGetValue("name", out var n)) tableNames.Add(n?.ToString() ?? "");
            if (index == 0 && table.TryGetValue("columns", out var colsRaw) && colsRaw is List<object?> colsList)
            {
                foreach (var rawColumn in colsList)
                {
                    if (rawColumn is Dictionary<string, object?> column && column.TryGetValue("name", out var cn))
                    {
                        columnNames.Add(cn?.ToString() ?? "");
                    }
                }
            }
            index++;
        }
    }
    state["discovery_file_id"] = fileId;
    return new Dictionary<string, object?>
    {
        ["tables"] = tableNames,
        ["columns"] = columnNames,
        ["column_count"] = columnNames.Count,
    };
}
""",
}

_DATA_NORMALIZE_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Нормализация входных данных: приведение контактов к канонической форме —
# email в lowercase, телефон к цифрам, имя с обрезкой пробелов и единым регистром.
# Обязательный первый шаг интеграций перед dedupe/записью.
import re


async def run(args, state):
    contacts = args.get("contacts") or [
        {"name": "  анна  иванова ", "email": "Anna@Example.COM ", "phone": "+7 (921) 555-01-02"},
        {"name": "БОРИС петров", "email": " boris@example.com", "phone": "8 921 555 01 03"},
    ]
    normalized = []
    for contact in contacts:
        name = " ".join(str(contact.get("name") or "").split()).title()
        email = str(contact.get("email") or "").strip().lower()
        digits = re.sub(r"\\D", "", str(contact.get("phone") or ""))
        phone = "+" + digits if digits else ""
        normalized.append({"name": name, "email": email, "phone": phone})
    emails = [item["email"] for item in normalized if item["email"]]
    duplicates = len(emails) - len(set(emails))
    state["normalized_count"] = len(normalized)
    return {"contacts": normalized, "count": len(normalized), "duplicate_emails": duplicates}
""",
    "javascript": """// Нормализация входных данных: приведение контактов к канонической форме —
// email в lowercase, телефон к цифрам, имя с обрезкой пробелов и единым регистром.
// Обязательный первый шаг интеграций перед dedupe/записью.
async function run(args, state) {
  const contacts = args.contacts || [
    { name: "  анна  иванова ", email: "Anna@Example.COM ", phone: "+7 (921) 555-01-02" },
    { name: "БОРИС петров", email: " boris@example.com", phone: "8 921 555 01 03" },
  ];
  const titleCase = (text) => text.replace(/\\S+/g, (word) => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase());
  const normalized = contacts.map((contact) => {
    const name = titleCase(String(contact.name || "").trim().replace(/\\s+/g, " "));
    const email = String(contact.email || "").trim().toLowerCase();
    const digits = String(contact.phone || "").replace(/\\D/g, "");
    return { name, email, phone: digits ? "+" + digits : "" };
  });
  const emails = normalized.map((item) => item.email).filter((email) => email.length > 0);
  const duplicates = emails.length - new Set(emails).size;
  state.normalized_count = normalized.length;
  return { contacts: normalized, count: normalized.length, duplicate_emails: duplicates };
}
""",
    "typescript": """// Нормализация входных данных: приведение контактов к канонической форме —
// email в lowercase, телефон к цифрам, имя с обрезкой пробелов и единым регистром.
// Обязательный первый шаг интеграций перед dedupe/записью.
interface RawContact {
  name?: string;
  email?: string;
  phone?: string;
}

async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const contacts = (args.contacts as RawContact[]) || [
    { name: "  анна  иванова ", email: "Anna@Example.COM ", phone: "+7 (921) 555-01-02" },
    { name: "БОРИС петров", email: " boris@example.com", phone: "8 921 555 01 03" },
  ];
  const titleCase = (text: string): string =>
    text.replace(/\\S+/g, (word) => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase());
  const normalized = contacts.map((contact) => {
    const name = titleCase(String(contact.name || "").trim().replace(/\\s+/g, " "));
    const email = String(contact.email || "").trim().toLowerCase();
    const digits = String(contact.phone || "").replace(/\\D/g, "");
    return { name, email, phone: digits ? "+" + digits : "" };
  });
  const emails = normalized.map((item) => item.email).filter((email) => email.length > 0);
  const duplicates = emails.length - new Set(emails).size;
  state.normalized_count = normalized.length;
  return { contacts: normalized, count: normalized.length, duplicate_emails: duplicates };
}
""",
    "go": """package main

import (
    "regexp"
    "strings"
)

// Нормализация входных данных: контакты к канонической форме перед dedupe/записью.
func run(args map[string]any, state map[string]any) (any, error) {
    contacts, ok := args["contacts"].([]any)
    if !ok || len(contacts) == 0 {
        contacts = []any{
            map[string]any{"name": "  анна  иванова ", "email": "Anna@Example.COM ", "phone": "+7 (921) 555-01-02"},
            map[string]any{"name": "БОРИС петров", "email": " boris@example.com", "phone": "8 921 555 01 03"},
        }
    }
    nonDigit := regexp.MustCompile(`\\D`)
    whitespace := regexp.MustCompile(`\\s+`)
    normalized := []any{}
    for _, raw := range contacts {
        contact, _ := raw.(map[string]any)
        if contact == nil {
            continue
        }
        nameRaw, _ := contact["name"].(string)
        nameCompact := strings.TrimSpace(whitespace.ReplaceAllString(nameRaw, " "))
        words := strings.Fields(nameCompact)
        for i, word := range words {
            lower := strings.ToLower(word)
            runes := []rune(lower)
            if len(runes) > 0 {
                words[i] = strings.ToUpper(string(runes[0])) + string(runes[1:])
            }
        }
        emailRaw, _ := contact["email"].(string)
        email := strings.ToLower(strings.TrimSpace(emailRaw))
        phoneRaw, _ := contact["phone"].(string)
        digits := nonDigit.ReplaceAllString(phoneRaw, "")
        phone := ""
        if digits != "" {
            phone = "+" + digits
        }
        normalized = append(normalized, map[string]any{
            "name":  strings.Join(words, " "),
            "email": email,
            "phone": phone,
        })
    }
    seen := map[string]bool{}
    duplicates := 0
    for _, item := range normalized {
        email, _ := item.(map[string]any)["email"].(string)
        if email == "" {
            continue
        }
        if seen[email] {
            duplicates++
        } else {
            seen[email] = true
        }
    }
    state["normalized_count"] = len(normalized)
    return map[string]any{
        "contacts":        normalized,
        "count":           len(normalized),
        "duplicate_emails": duplicates,
    }, nil
}
""",
    "csharp": """using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using System.Threading.Tasks;

// Нормализация входных данных: контакты к канонической форме перед dedupe/записью.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    List<object?> contacts;
    if (args.TryGetValue("contacts", out var raw) && raw is List<object?> typed && typed.Count > 0)
    {
        contacts = typed;
    }
    else
    {
        contacts = new List<object?>
        {
            new Dictionary<string, object?> { ["name"] = "  анна  иванова ", ["email"] = "Anna@Example.COM ", ["phone"] = "+7 (921) 555-01-02" },
            new Dictionary<string, object?> { ["name"] = "БОРИС петров", ["email"] = " boris@example.com", ["phone"] = "8 921 555 01 03" },
        };
    }
    var normalized = new List<Dictionary<string, object?>>();
    foreach (var item in contacts)
    {
        if (item is not Dictionary<string, object?> contact) continue;
        var nameRaw = contact.TryGetValue("name", out var n) ? n?.ToString() ?? "" : "";
        var words = Regex.Replace(nameRaw.Trim(), @"\\s+", " ")
            .Split(' ', System.StringSplitOptions.RemoveEmptyEntries)
            .Select(word => word.Length > 0 ? char.ToUpperInvariant(word[0]) + word.Substring(1).ToLowerInvariant() : word);
        var email = (contact.TryGetValue("email", out var e) ? e?.ToString() ?? "" : "").Trim().ToLowerInvariant();
        var digits = Regex.Replace(contact.TryGetValue("phone", out var p) ? p?.ToString() ?? "" : "", @"\\D", "");
        normalized.Add(new Dictionary<string, object?>
        {
            ["name"] = string.Join(" ", words),
            ["email"] = email,
            ["phone"] = digits.Length > 0 ? "+" + digits : "",
        });
    }
    var emails = normalized.Select(item => item["email"]?.ToString() ?? "").Where(email => email.Length > 0).ToList();
    var duplicates = emails.Count - emails.Distinct().Count();
    state["normalized_count"] = normalized.Count;
    return new Dictionary<string, object?>
    {
        ["contacts"] = normalized,
        ["count"] = normalized.Count,
        ["duplicate_emails"] = duplicates,
    };
}
""",
}


_DATA_UNFLATTEN_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Сборка вложенной структуры из плоских строк: табличная выгрузка
# сворачивается в заказы с позициями — обратная операция к разворачиванию,
# нужна при отправке данных в системы с иерархическим API.
async def run(args, state):
    rows = args.get("rows") or [
        {"order_id": "ORD-1", "customer": "ann@example.com", "sku": "A-1", "qty": 2, "price": 100.0},
        {"order_id": "ORD-1", "customer": "ann@example.com", "sku": "B-2", "qty": 1, "price": 250.0},
        {"order_id": "ORD-2", "customer": "bob@example.com", "sku": "A-1", "qty": 5, "price": 100.0},
    ]
    orders: dict[str, dict] = {}
    for row in rows:
        order_id = str(row.get("order_id") or "")
        if not order_id:
            continue
        if order_id not in orders:
            orders[order_id] = {
                "order_id": order_id,
                "customer": row.get("customer"),
                "items": [],
                "total": 0.0,
            }
        qty = row.get("qty") or 0
        price = row.get("price") or 0
        orders[order_id]["items"].append({"sku": row.get("sku"), "qty": qty, "price": price})
        orders[order_id]["total"] = round(orders[order_id]["total"] + qty * price, 2)
    result = sorted(orders.values(), key=lambda order: str(order["order_id"]))
    state["unflatten_orders"] = len(result)
    return {"orders": result, "order_count": len(result), "rows_consumed": len(rows)}
""",
    "javascript": """// Сборка вложенной структуры из плоских строк: табличная выгрузка
// сворачивается в заказы с позициями — обратная операция к разворачиванию,
// нужна при отправке данных в системы с иерархическим API.
async function run(args, state) {
  const rows = args.rows || [
    { order_id: "ORD-1", customer: "ann@example.com", sku: "A-1", qty: 2, price: 100.0 },
    { order_id: "ORD-1", customer: "ann@example.com", sku: "B-2", qty: 1, price: 250.0 },
    { order_id: "ORD-2", customer: "bob@example.com", sku: "A-1", qty: 5, price: 100.0 },
  ];
  const orders = new Map();
  for (const row of rows) {
    const orderId = String(row.order_id || "");
    if (!orderId) continue;
    if (!orders.has(orderId)) {
      orders.set(orderId, { order_id: orderId, customer: row.customer, items: [], total: 0.0 });
    }
    const order = orders.get(orderId);
    const qty = row.qty || 0;
    const price = row.price || 0;
    order.items.push({ sku: row.sku, qty, price });
    order.total = Math.round((order.total + qty * price) * 100) / 100;
  }
  const result = [...orders.values()].sort((a, b) => String(a.order_id).localeCompare(String(b.order_id)));
  state.unflatten_orders = result.length;
  return { orders: result, order_count: result.length, rows_consumed: rows.length };
}
""",
    "typescript": """// Сборка вложенной структуры из плоских строк: табличная выгрузка
// сворачивается в заказы с позициями — обратная операция к разворачиванию,
// нужна при отправке данных в системы с иерархическим API.
interface FlatRow {
  order_id?: string;
  customer?: string;
  sku?: string;
  qty?: number;
  price?: number;
}

async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const rows = (args.rows as FlatRow[]) || [
    { order_id: "ORD-1", customer: "ann@example.com", sku: "A-1", qty: 2, price: 100.0 },
    { order_id: "ORD-1", customer: "ann@example.com", sku: "B-2", qty: 1, price: 250.0 },
    { order_id: "ORD-2", customer: "bob@example.com", sku: "A-1", qty: 5, price: 100.0 },
  ];
  const orders = new Map<string, Record<string, unknown>>();
  for (const row of rows) {
    const orderId = String(row.order_id || "");
    if (!orderId) continue;
    if (!orders.has(orderId)) {
      orders.set(orderId, { order_id: orderId, customer: row.customer, items: [], total: 0.0 });
    }
    const order = orders.get(orderId) as { items: unknown[]; total: number };
    const qty = row.qty || 0;
    const price = row.price || 0;
    order.items.push({ sku: row.sku, qty, price });
    order.total = Math.round((order.total + qty * price) * 100) / 100;
  }
  const result = [...orders.values()].sort((a, b) =>
    String(a.order_id).localeCompare(String(b.order_id))
  );
  state.unflatten_orders = result.length;
  return { orders: result, order_count: result.length, rows_consumed: rows.length };
}
""",
    "go": """package main

import (
    "sort"
)

// Сборка вложенной структуры из плоских строк — обратная операция к разворачиванию.
func run(args map[string]any, state map[string]any) (any, error) {
    rows, ok := args["rows"].([]any)
    if !ok || len(rows) == 0 {
        rows = []any{
            map[string]any{"order_id": "ORD-1", "customer": "ann@example.com", "sku": "A-1", "qty": 2.0, "price": 100.0},
            map[string]any{"order_id": "ORD-1", "customer": "ann@example.com", "sku": "B-2", "qty": 1.0, "price": 250.0},
            map[string]any{"order_id": "ORD-2", "customer": "bob@example.com", "sku": "A-1", "qty": 5.0, "price": 100.0},
        }
    }
    orders := map[string]map[string]any{}
    orderIDs := []string{}
    for _, raw := range rows {
        row, _ := raw.(map[string]any)
        if row == nil {
            continue
        }
        orderID, _ := row["order_id"].(string)
        if orderID == "" {
            continue
        }
        order, exists := orders[orderID]
        if !exists {
            order = map[string]any{
                "order_id": orderID,
                "customer": row["customer"],
                "items":    []any{},
                "total":    0.0,
            }
            orders[orderID] = order
            orderIDs = append(orderIDs, orderID)
        }
        qty, _ := row["qty"].(float64)
        price, _ := row["price"].(float64)
        items := order["items"].([]any)
        order["items"] = append(items, map[string]any{"sku": row["sku"], "qty": qty, "price": price})
        order["total"] = order["total"].(float64) + qty*price
    }
    sort.Strings(orderIDs)
    result := []any{}
    for _, orderID := range orderIDs {
        result = append(result, orders[orderID])
    }
    state["unflatten_orders"] = len(result)
    return map[string]any{
        "orders":        result,
        "order_count":   len(result),
        "rows_consumed": len(rows),
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Сборка вложенной структуры из плоских строк — обратная операция к разворачиванию.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    List<object?> rows;
    if (args.TryGetValue("rows", out var raw) && raw is List<object?> typed && typed.Count > 0)
    {
        rows = typed;
    }
    else
    {
        rows = new List<object?>
        {
            new Dictionary<string, object?> { ["order_id"] = "ORD-1", ["customer"] = "ann@example.com", ["sku"] = "A-1", ["qty"] = 2.0, ["price"] = 100.0 },
            new Dictionary<string, object?> { ["order_id"] = "ORD-1", ["customer"] = "ann@example.com", ["sku"] = "B-2", ["qty"] = 1.0, ["price"] = 250.0 },
            new Dictionary<string, object?> { ["order_id"] = "ORD-2", ["customer"] = "bob@example.com", ["sku"] = "A-1", ["qty"] = 5.0, ["price"] = 100.0 },
        };
    }
    var orders = new Dictionary<string, Dictionary<string, object?>>();
    foreach (var item in rows)
    {
        if (item is not Dictionary<string, object?> row) continue;
        var orderId = row.TryGetValue("order_id", out var oid) ? oid?.ToString() ?? "" : "";
        if (orderId.Length == 0) continue;
        if (!orders.TryGetValue(orderId, out var order))
        {
            order = new Dictionary<string, object?>
            {
                ["order_id"] = orderId,
                ["customer"] = row.TryGetValue("customer", out var c) ? c : null,
                ["items"] = new List<object?>(),
                ["total"] = 0.0,
            };
            orders[orderId] = order;
        }
        var qty = row.TryGetValue("qty", out var q) && q is not null ? Convert.ToDouble(q) : 0.0;
        var price = row.TryGetValue("price", out var p) && p is not null ? Convert.ToDouble(p) : 0.0;
        ((List<object?>)order["items"]!).Add(new Dictionary<string, object?>
        {
            ["sku"] = row.TryGetValue("sku", out var sku) ? sku : null,
            ["qty"] = qty,
            ["price"] = price,
        });
        order["total"] = Math.Round((double)order["total"]! + qty * price, 2);
    }
    var result = orders.OrderBy(kv => kv.Key).Select(kv => kv.Value).ToList();
    state["unflatten_orders"] = result.Count;
    return new Dictionary<string, object?>
    {
        ["orders"] = result,
        ["order_count"] = result.Count,
        ["rows_consumed"] = rows.Count,
    };
}
""",
}

_TEXT_CHUNK_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Разбиение длинного текста на чанки с перекрытием — подготовка контекста
# для LLM и RAG: каждый чанк помещается в окно модели, перекрытие не рвёт мысль.
async def run(args, state):
    text = args.get("text") or (
        "Раздел первый. Описание архитектуры платформы и её основных компонентов. "
        "Раздел второй. Потоки данных между сервисами и шина событий реального времени. "
        "Раздел третий. Хранение файлов, таблицы данных и полнотекстовый поиск. "
        "Раздел четвёртый. Интеграции с внешними системами через capability gateway."
    )
    chunk_size = int(args.get("chunk_size") or 120)
    overlap = int(args.get("overlap") or 30)
    if chunk_size <= overlap:
        raise ValueError("chunk_size должен быть больше overlap")
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        # Отступаем к границе предложения, чтобы не резать фразу посередине
        if end < len(text):
            boundary = text.rfind(". ", start, end)
            if boundary > start:
                end = boundary + 1
        chunks.append({"index": len(chunks), "start": start, "end": end, "text": text[start:end]})
        next_start = end - overlap if end < len(text) else len(text)
        if next_start <= start:
            next_start = end
        start = next_start
    state["chunks_count"] = len(chunks)
    return {
        "chunks": [{"index": chunk["index"], "length": chunk["end"] - chunk["start"]} for chunk in chunks],
        "count": len(chunks),
        "total_chars": len(text),
    }
""",
    "javascript": """// Разбиение длинного текста на чанки с перекрытием — подготовка контекста
// для LLM и RAG: каждый чанк помещается в окно модели, перекрытие не рвёт мысль.
async function run(args, state) {
  const text = args.text || (
    "Раздел первый. Описание архитектуры платформы и её основных компонентов. " +
    "Раздел второй. Потоки данных между сервисами и шина событий реального времени. " +
    "Раздел третий. Хранение файлов, таблицы данных и полнотекстовый поиск. " +
    "Раздел четвёртый. Интеграции с внешними системами через capability gateway."
  );
  const chunkSize = parseInt(args.chunk_size, 10) || 120;
  const overlap = parseInt(args.overlap, 10) || 30;
  if (chunkSize <= overlap) throw new Error("chunk_size должен быть больше overlap");
  const chunks = [];
  let start = 0;
  while (start < text.length) {
    let end = Math.min(start + chunkSize, text.length);
    // Отступаем к границе предложения, чтобы не резать фразу посередине
    if (end < text.length) {
      const boundary = text.lastIndexOf(". ", end);
      if (boundary > start) end = boundary + 1;
    }
    chunks.push({ index: chunks.length, start, end, text: text.slice(start, end) });
    let nextStart = end < text.length ? end - overlap : text.length;
    if (nextStart <= start) nextStart = end;
    start = nextStart;
  }
  state.chunks_count = chunks.length;
  return {
    chunks: chunks.map((chunk) => ({ index: chunk.index, length: chunk.end - chunk.start })),
    count: chunks.length,
    total_chars: text.length,
  };
}
""",
    "typescript": """// Разбиение длинного текста на чанки с перекрытием — подготовка контекста
// для LLM и RAG: каждый чанк помещается в окно модели, перекрытие не рвёт мысль.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const text = (args.text as string) || (
    "Раздел первый. Описание архитектуры платформы и её основных компонентов. " +
    "Раздел второй. Потоки данных между сервисами и шина событий реального времени. " +
    "Раздел третий. Хранение файлов, таблицы данных и полнотекстовый поиск. " +
    "Раздел четвёртый. Интеграции с внешними системами через capability gateway."
  );
  const chunkSize = Number(args.chunk_size) || 120;
  const overlap = Number(args.overlap) || 30;
  if (chunkSize <= overlap) throw new Error("chunk_size должен быть больше overlap");
  const chunks: Array<{ index: number; start: number; end: number; text: string }> = [];
  let start = 0;
  while (start < text.length) {
    let end = Math.min(start + chunkSize, text.length);
    // Отступаем к границе предложения, чтобы не резать фразу посередине
    if (end < text.length) {
      const boundary = text.lastIndexOf(". ", end);
      if (boundary > start) end = boundary + 1;
    }
    chunks.push({ index: chunks.length, start, end, text: text.slice(start, end) });
    let nextStart = end < text.length ? end - overlap : text.length;
    if (nextStart <= start) nextStart = end;
    start = nextStart;
  }
  state.chunks_count = chunks.length;
  return {
    chunks: chunks.map((chunk) => ({ index: chunk.index, length: chunk.end - chunk.start })),
    count: chunks.length,
    total_chars: text.length,
  };
}
""",
    "go": """package main

import (
    "strings"
)

// Разбиение длинного текста на чанки с перекрытием — подготовка контекста для LLM и RAG.
func run(args map[string]any, state map[string]any) (any, error) {
    text, _ := args["text"].(string)
    if text == "" {
        text = "Раздел первый. Описание архитектуры платформы и её основных компонентов. " +
            "Раздел второй. Потоки данных между сервисами и шина событий реального времени. " +
            "Раздел третий. Хранение файлов, таблицы данных и полнотекстовый поиск. " +
            "Раздел четвёртый. Интеграции с внешними системами через capability gateway."
    }
    chunkSize := 120
    if raw, ok := args["chunk_size"].(float64); ok && raw > 0 {
        chunkSize = int(raw)
    }
    overlap := 30
    if raw, ok := args["overlap"].(float64); ok && raw >= 0 {
        overlap = int(raw)
    }
    runes := []rune(text)
    chunks := []any{}
    start := 0
    for start < len(runes) {
        end := start + chunkSize
        if end > len(runes) {
            end = len(runes)
        }
        if end < len(runes) {
            window := string(runes[start:end])
            if boundary := strings.LastIndex(window, ". "); boundary > 0 {
                end = start + len([]rune(window[:boundary])) + 1
            }
        }
        chunks = append(chunks, map[string]any{
            "index": len(chunks),
            "start": start,
            "end":   end,
            "text":  string(runes[start:end]),
        })
        nextStart := len(runes)
        if end < len(runes) {
            nextStart = end - overlap
        }
        if nextStart <= start {
            nextStart = end
        }
        start = nextStart
    }
    lengths := []any{}
    for _, rawChunk := range chunks {
        chunk := rawChunk.(map[string]any)
        lengths = append(lengths, map[string]any{
            "index":  chunk["index"],
            "length": chunk["end"].(int) - chunk["start"].(int),
        })
    }
    state["chunks_count"] = len(chunks)
    return map[string]any{
        "chunks":      lengths,
        "count":       len(chunks),
        "total_chars": len(runes),
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Threading.Tasks;

// Разбиение длинного текста на чанки с перекрытием — подготовка контекста для LLM и RAG.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var text = args.TryGetValue("text", out var raw) && raw is string s && s.Length > 0
        ? s
        : "Раздел первый. Описание архитектуры платформы и её основных компонентов. " +
          "Раздел второй. Потоки данных между сервисами и шина событий реального времени. " +
          "Раздел третий. Хранение файлов, таблицы данных и полнотекстовый поиск. " +
          "Раздел четвёртый. Интеграции с внешними системами через capability gateway.";
    var chunkSize = args.TryGetValue("chunk_size", out var cs) && cs is not null ? Convert.ToInt32(cs) : 120;
    var overlap = args.TryGetValue("overlap", out var ov) && ov is not null ? Convert.ToInt32(ov) : 30;
    if (chunkSize <= overlap) throw new InvalidOperationException("chunk_size должен быть больше overlap");
    var chunks = new List<Dictionary<string, object?>>();
    var start = 0;
    while (start < text.Length)
    {
        var end = Math.Min(start + chunkSize, text.Length);
        // Отступаем к границе предложения, чтобы не резать фразу посередине
        if (end < text.Length)
        {
            var boundary = text.LastIndexOf(". ", end - 1, end - start, StringComparison.Ordinal);
            if (boundary > start) end = boundary + 1;
        }
        chunks.Add(new Dictionary<string, object?>
        {
            ["index"] = chunks.Count,
            ["start"] = start,
            ["end"] = end,
            ["length"] = end - start,
        });
        var nextStart = end < text.Length ? end - overlap : text.Length;
        if (nextStart <= start) nextStart = end;
        start = nextStart;
    }
    state["chunks_count"] = chunks.Count;
    return new Dictionary<string, object?>
    {
        ["chunks"] = chunks,
        ["count"] = chunks.Count,
        ["total_chars"] = text.Length,
    };
}
""",
}


_FILES_TEMPLATE_FILL_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Генерация документа из шаблона: файл с плейсхолдерами наполняется
# значениями через files.edit — договоры, письма и отчёты из flow
# без ручной сборки строк в памяти.
import base64


async def run(args, state):
    values = args.get("values") or {"name": "Анна Смирнова", "total": "12 400", "date": "2024-06-01"}
    template_text = args.get("template") or (
        "Уведомление для {{name}}.\\n"
        "На дату {{date}} ваш баланс составляет {{total}} руб.\\n"
        "Сформировано автоматически.\\n"
    )
    created = await files.create(
        original_name="notification-template.txt",
        content=template_text,
        content_mode="raw",
    )
    file_id = created.get("file_id") or created.get("id")
    replacements_total = 0
    for key, value in values.items():
        edited = await files.edit(
            file_id=file_id,
            search_text="{{" + str(key) + "}}",
            replacement_text=str(value),
            replace_all=True,
        )
        replacements_total += int(edited.get("replacements") or 0)
    result = await files.get_bytes(file_id=file_id)
    content_bytes = base64.b64decode(result.get("content_base64") or "")
    final_text = content_bytes.decode("utf-8")
    state["template_file_id"] = file_id
    return {
        "file_id": file_id,
        "replacements": replacements_total,
        "final_text": final_text,
        "placeholders_left": final_text.count("{{"),
    }
""",
    "javascript": """// Генерация документа из шаблона: файл с плейсхолдерами наполняется
// значениями через files.edit — договоры, письма и отчёты из flow
// без ручной сборки строк в памяти.
async function run(args, state) {
  const values = args.values || { name: "Анна Смирнова", total: "12 400", date: "2024-06-01" };
  const templateText = args.template || (
    "Уведомление для {{name}}.\\n" +
    "На дату {{date}} ваш баланс составляет {{total}} руб.\\n" +
    "Сформировано автоматически.\\n"
  );
  const created = await files.create({
    original_name: "notification-template.txt",
    content: templateText,
    content_mode: "raw",
  });
  const fileId = created.file_id || created.id;
  let replacementsTotal = 0;
  for (const [key, value] of Object.entries(values)) {
    const edited = await files.edit({
      file_id: fileId,
      search_text: "{{" + key + "}}",
      replacement_text: String(value),
      replace_all: true,
    });
    replacementsTotal += Number(edited.replacements || 0);
  }
  const result = await files.get_bytes({ file_id: fileId });
  const finalText = new TextDecoder().decode(Uint8Array.from(atob(result.content_base64), (ch) => ch.charCodeAt(0)));
  state.template_file_id = fileId;
  return {
    file_id: fileId,
    replacements: replacementsTotal,
    final_text: finalText,
    placeholders_left: (finalText.match(/\\{\\{/g) || []).length,
  };
}
""",
    "typescript": """// Генерация документа из шаблона: файл с плейсхолдерами наполняется
// значениями через files.edit — договоры, письма и отчёты из flow
// без ручной сборки строк в памяти.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const values = (args.values as Record<string, string>) || { name: "Анна Смирнова", total: "12 400", date: "2024-06-01" };
  const templateText = (args.template as string) || (
    "Уведомление для {{name}}.\\n" +
    "На дату {{date}} ваш баланс составляет {{total}} руб.\\n" +
    "Сформировано автоматически.\\n"
  );
  const created = await files.create({
    original_name: "notification-template.txt",
    content: templateText,
    content_mode: "raw",
  }) as { file_id?: string; id?: string };
  const fileId = created.file_id || created.id;
  let replacementsTotal = 0;
  for (const [key, value] of Object.entries(values)) {
    const edited = await files.edit({
      file_id: fileId,
      search_text: "{{" + key + "}}",
      replacement_text: String(value),
      replace_all: true,
    }) as { replacements?: number };
    replacementsTotal += Number(edited.replacements || 0);
  }
  const result = await files.get_bytes({ file_id: fileId }) as { content_base64?: string };
  const finalText = new TextDecoder().decode(
    Uint8Array.from(atob(result.content_base64 || ""), (ch) => ch.charCodeAt(0))
  );
  state.template_file_id = fileId;
  return {
    file_id: fileId,
    replacements: replacementsTotal,
    final_text: finalText,
    placeholders_left: (finalText.match(/\\{\\{/g) || []).length,
  };
}
""",
    "go": """package main

import (
    "encoding/base64"
    "fmt"
    "strings"
)

// Генерация документа из шаблона: файл с плейсхолдерами наполняется
// значениями через files.edit — договоры, письма и отчёты из flow.
func run(args map[string]any, state map[string]any) (any, error) {
    values, ok := args["values"].(map[string]any)
    if !ok || len(values) == 0 {
        values = map[string]any{"name": "Анна Смирнова", "total": "12 400", "date": "2024-06-01"}
    }
    templateText, _ := args["template"].(string)
    if templateText == "" {
        templateText = "Уведомление для {{name}}.\\n" +
            "На дату {{date}} ваш баланс составляет {{total}} руб.\\n" +
            "Сформировано автоматически.\\n"
    }
    created, err := files.Create(map[string]any{
        "original_name": "notification-template.txt",
        "content":       templateText,
        "content_mode":  "raw",
    })
    if err != nil {
        return nil, err
    }
    createdObj, _ := created.(map[string]any)
    fileID, _ := createdObj["file_id"].(string)
    if fileID == "" {
        fileID, _ = createdObj["id"].(string)
    }
    replacementsTotal := 0
    for key, value := range values {
        edited, err := files.Edit(map[string]any{
            "file_id":          fileID,
            "search_text":      "{{" + key + "}}",
            "replacement_text": fmt.Sprintf("%v", value),
            "replace_all":      true,
        })
        if err != nil {
            return nil, err
        }
        if editedObj, ok := edited.(map[string]any); ok {
            if count, ok := editedObj["replacements"].(float64); ok {
                replacementsTotal += int(count)
            }
        }
    }
    result, err := files.GetBytes(map[string]any{"file_id": fileID})
    if err != nil {
        return nil, err
    }
    resultObj, _ := result.(map[string]any)
    encoded, _ := resultObj["content_base64"].(string)
    rawBytes, err := base64.StdEncoding.DecodeString(encoded)
    if err != nil {
        return nil, err
    }
    finalText := string(rawBytes)
    state["template_file_id"] = fileID
    return map[string]any{
        "file_id":           fileID,
        "replacements":      replacementsTotal,
        "final_text":        finalText,
        "placeholders_left": strings.Count(finalText, "{{"),
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Text;
using System.Threading.Tasks;

// Генерация документа из шаблона: файл с плейсхолдерами наполняется
// значениями через files.edit — договоры, письма и отчёты из flow.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    Dictionary<string, object?> values;
    if (args.TryGetValue("values", out var rawValues) && rawValues is Dictionary<string, object?> typed && typed.Count > 0)
    {
        values = typed;
    }
    else
    {
        values = new Dictionary<string, object?> { ["name"] = "Анна Смирнова", ["total"] = "12 400", ["date"] = "2024-06-01" };
    }
    var templateText = args.TryGetValue("template", out var tpl) && tpl is string ts && ts.Length > 0
        ? ts
        : "Уведомление для {{name}}.\\nНа дату {{date}} ваш баланс составляет {{total}} руб.\\nСформировано автоматически.\\n";
    var created = (Dictionary<string, object?>)(await files.Create(new Dictionary<string, object?>
    {
        ["original_name"] = "notification-template.txt",
        ["content"] = templateText,
        ["content_mode"] = "raw",
    }))!;
    var fileId = created.TryGetValue("file_id", out var fid) ? fid?.ToString() : created["id"]?.ToString();
    var replacementsTotal = 0;
    foreach (var pair in values)
    {
        var edited = (Dictionary<string, object?>)(await files.Edit(new Dictionary<string, object?>
        {
            ["file_id"] = fileId,
            ["search_text"] = "{{" + pair.Key + "}}",
            ["replacement_text"] = pair.Value?.ToString() ?? "",
            ["replace_all"] = true,
        }))!;
        replacementsTotal += Convert.ToInt32(edited["replacements"]);
    }
    var result = (Dictionary<string, object?>)(await files.GetBytes(new Dictionary<string, object?>
    {
        ["file_id"] = fileId,
    }))!;
    var finalText = Encoding.UTF8.GetString(Convert.FromBase64String(result["content_base64"]?.ToString() ?? ""));
    state["template_file_id"] = fileId;
    var left = 0;
    var scan = 0;
    while (scan < finalText.Length - 1)
    {
        if (finalText[scan] == '{' && finalText[scan + 1] == '{') { left++; scan += 2; }
        else scan++;
    }
    return new Dictionary<string, object?>
    {
        ["file_id"] = fileId,
        ["replacements"] = replacementsTotal,
        ["final_text"] = finalText,
        ["placeholders_left"] = left,
    };
}
""",
}

_DATA_TIME_BUCKETS_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Группировка событий по календарным дням: ISO-дата вырезается из строки
# timestamp — без сюрпризов таймзон и культур, когда нужен именно день UTC.
async def run(args, state):
    events = args.get("events") or [
        {"ts": "2024-06-01T09:15:00Z", "amount": 100.0},
        {"ts": "2024-06-01T18:40:00Z", "amount": 250.0},
        {"ts": "2024-06-02T10:05:00Z", "amount": 80.0},
        {"ts": "2024-06-02T23:59:00Z", "amount": 120.0},
        {"ts": "2024-06-03T08:00:00Z", "amount": 300.0},
    ]
    days: dict[str, dict] = {}
    skipped = 0
    for event in events:
        ts = str(event.get("ts") or "")
        if len(ts) < 10 or ts[4] != "-" or ts[7] != "-":
            skipped += 1
            continue
        day = ts[:10]
        bucket = days.setdefault(day, {"date": day, "count": 0, "total": 0.0})
        bucket["count"] += 1
        bucket["total"] = round(bucket["total"] + float(event.get("amount") or 0), 2)
    result = [days[key] for key in sorted(days)]
    state["time_buckets"] = len(result)
    return {"days": result, "days_count": len(result), "events_in": len(events), "skipped": skipped}
""",
    "javascript": """// Группировка событий по календарным дням: ISO-дата вырезается из строки
// timestamp — без сюрпризов таймзон и культур, когда нужен именно день UTC.
async function run(args, state) {
  const events = args.events || [
    { ts: "2024-06-01T09:15:00Z", amount: 100.0 },
    { ts: "2024-06-01T18:40:00Z", amount: 250.0 },
    { ts: "2024-06-02T10:05:00Z", amount: 80.0 },
    { ts: "2024-06-02T23:59:00Z", amount: 120.0 },
    { ts: "2024-06-03T08:00:00Z", amount: 300.0 },
  ];
  const days = new Map();
  let skipped = 0;
  for (const event of events) {
    const ts = String(event.ts || "");
    if (ts.length < 10 || ts[4] !== "-" || ts[7] !== "-") {
      skipped++;
      continue;
    }
    const day = ts.slice(0, 10);
    if (!days.has(day)) days.set(day, { date: day, count: 0, total: 0.0 });
    const bucket = days.get(day);
    bucket.count++;
    bucket.total = Math.round((bucket.total + (Number(event.amount) || 0)) * 100) / 100;
  }
  const result = [...days.values()].sort((a, b) => a.date.localeCompare(b.date));
  state.time_buckets = result.length;
  return { days: result, days_count: result.length, events_in: events.length, skipped };
}
""",
    "typescript": """// Группировка событий по календарным дням: ISO-дата вырезается из строки
// timestamp — без сюрпризов таймзон и культур, когда нужен именно день UTC.
interface TimeEvent {
  ts?: string;
  amount?: number;
}

async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const events = (args.events as TimeEvent[]) || [
    { ts: "2024-06-01T09:15:00Z", amount: 100.0 },
    { ts: "2024-06-01T18:40:00Z", amount: 250.0 },
    { ts: "2024-06-02T10:05:00Z", amount: 80.0 },
    { ts: "2024-06-02T23:59:00Z", amount: 120.0 },
    { ts: "2024-06-03T08:00:00Z", amount: 300.0 },
  ];
  const days = new Map<string, { date: string; count: number; total: number }>();
  let skipped = 0;
  for (const event of events) {
    const ts = String(event.ts || "");
    if (ts.length < 10 || ts[4] !== "-" || ts[7] !== "-") {
      skipped++;
      continue;
    }
    const day = ts.slice(0, 10);
    if (!days.has(day)) days.set(day, { date: day, count: 0, total: 0.0 });
    const bucket = days.get(day)!;
    bucket.count++;
    bucket.total = Math.round((bucket.total + (Number(event.amount) || 0)) * 100) / 100;
  }
  const result = [...days.values()].sort((a, b) => a.date.localeCompare(b.date));
  state.time_buckets = result.length;
  return { days: result, days_count: result.length, events_in: events.length, skipped };
}
""",
    "go": """package main

import (
    "math"
    "sort"
)

// Группировка событий по календарным дням: ISO-дата вырезается из строки
// timestamp — без сюрпризов таймзон, когда нужен именно день UTC.
func run(args map[string]any, state map[string]any) (any, error) {
    events, ok := args["events"].([]any)
    if !ok || len(events) == 0 {
        events = []any{
            map[string]any{"ts": "2024-06-01T09:15:00Z", "amount": 100.0},
            map[string]any{"ts": "2024-06-01T18:40:00Z", "amount": 250.0},
            map[string]any{"ts": "2024-06-02T10:05:00Z", "amount": 80.0},
            map[string]any{"ts": "2024-06-02T23:59:00Z", "amount": 120.0},
            map[string]any{"ts": "2024-06-03T08:00:00Z", "amount": 300.0},
        }
    }
    days := map[string]map[string]any{}
    keys := []string{}
    skipped := 0
    for _, raw := range events {
        event, _ := raw.(map[string]any)
        if event == nil {
            skipped++
            continue
        }
        ts, _ := event["ts"].(string)
        if len(ts) < 10 || ts[4] != '-' || ts[7] != '-' {
            skipped++
            continue
        }
        day := ts[:10]
        bucket, exists := days[day]
        if !exists {
            bucket = map[string]any{"date": day, "count": 0, "total": 0.0}
            days[day] = bucket
            keys = append(keys, day)
        }
        bucket["count"] = bucket["count"].(int) + 1
        amount, _ := event["amount"].(float64)
        bucket["total"] = math.Round((bucket["total"].(float64)+amount)*100) / 100
    }
    sort.Strings(keys)
    result := []any{}
    for _, key := range keys {
        result = append(result, days[key])
    }
    state["time_buckets"] = len(result)
    return map[string]any{
        "days":       result,
        "days_count": len(result),
        "events_in":  len(events),
        "skipped":    skipped,
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Группировка событий по календарным дням: ISO-дата вырезается из строки
// timestamp — без сюрпризов таймзон и культур, когда нужен именно день UTC.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    List<object?> events;
    if (args.TryGetValue("events", out var raw) && raw is List<object?> typed && typed.Count > 0)
    {
        events = typed;
    }
    else
    {
        events = new List<object?>
        {
            new Dictionary<string, object?> { ["ts"] = "2024-06-01T09:15:00Z", ["amount"] = 100.0 },
            new Dictionary<string, object?> { ["ts"] = "2024-06-01T18:40:00Z", ["amount"] = 250.0 },
            new Dictionary<string, object?> { ["ts"] = "2024-06-02T10:05:00Z", ["amount"] = 80.0 },
            new Dictionary<string, object?> { ["ts"] = "2024-06-02T23:59:00Z", ["amount"] = 120.0 },
            new Dictionary<string, object?> { ["ts"] = "2024-06-03T08:00:00Z", ["amount"] = 300.0 },
        };
    }
    var days = new Dictionary<string, Dictionary<string, object?>>();
    var skipped = 0;
    foreach (var item in events)
    {
        if (item is not Dictionary<string, object?> ev) { skipped++; continue; }
        var ts = ev.TryGetValue("ts", out var t) ? t?.ToString() ?? "" : "";
        if (ts.Length < 10 || ts[4] != '-' || ts[7] != '-') { skipped++; continue; }
        var day = ts.Substring(0, 10);
        if (!days.TryGetValue(day, out var bucket))
        {
            bucket = new Dictionary<string, object?> { ["date"] = day, ["count"] = 0, ["total"] = 0.0 };
            days[day] = bucket;
        }
        bucket["count"] = (int)bucket["count"]! + 1;
        var amount = ev.TryGetValue("amount", out var a) && a is not null ? Convert.ToDouble(a) : 0.0;
        bucket["total"] = Math.Round((double)bucket["total"]! + amount, 2);
    }
    var result = days.OrderBy(kv => kv.Key).Select(kv => kv.Value).ToList();
    state["time_buckets"] = result.Count;
    return new Dictionary<string, object?>
    {
        ["days"] = result,
        ["days_count"] = result.Count,
        ["events_in"] = events.Count,
        ["skipped"] = skipped,
    };
}
""",
}

_DATA_PIVOT_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Pivot-таблица: плоские продажи превращаются в матрицу «регион × квартал»
# с итогами — формат для Excel-выгрузок и аналитических дашбордов.
async def run(args, state):
    rows = args.get("rows") or [
        {"region": "msk", "quarter": "Q1", "amount": 100.0},
        {"region": "msk", "quarter": "Q2", "amount": 150.0},
        {"region": "spb", "quarter": "Q1", "amount": 80.0},
        {"region": "spb", "quarter": "Q2", "amount": 90.0},
        {"region": "nsk", "quarter": "Q1", "amount": 60.0},
    ]
    row_key = args.get("row_key") or "region"
    col_key = args.get("col_key") or "quarter"
    value_key = args.get("value_key") or "amount"
    columns: list[str] = sorted({str(row.get(col_key) or "") for row in rows} - {""})
    matrix: dict[str, dict] = {}
    for row in rows:
        rk = str(row.get(row_key) or "")
        ck = str(row.get(col_key) or "")
        if not rk or not ck:
            continue
        cell = matrix.setdefault(rk, {"key": rk, "cells": {column: 0.0 for column in columns}, "total": 0.0})
        value = float(row.get(value_key) or 0)
        cell["cells"][ck] = round(cell["cells"].get(ck, 0.0) + value, 2)
        cell["total"] = round(cell["total"] + value, 2)
    result_rows = []
    for rk in sorted(matrix):
        entry = matrix[rk]
        result_rows.append({"key": rk, **{column: entry["cells"][column] for column in columns}, "total": entry["total"]})
    grand_total = round(sum(entry["total"] for entry in result_rows), 2)
    state["pivot_rows"] = len(result_rows)
    return {"columns": columns, "rows": result_rows, "grand_total": grand_total}
""",
    "javascript": """// Pivot-таблица: плоские продажи превращаются в матрицу «регион × квартал»
// с итогами — формат для Excel-выгрузок и аналитических дашбордов.
async function run(args, state) {
  const rows = args.rows || [
    { region: "msk", quarter: "Q1", amount: 100.0 },
    { region: "msk", quarter: "Q2", amount: 150.0 },
    { region: "spb", quarter: "Q1", amount: 80.0 },
    { region: "spb", quarter: "Q2", amount: 90.0 },
    { region: "nsk", quarter: "Q1", amount: 60.0 },
  ];
  const rowKey = args.row_key || "region";
  const colKey = args.col_key || "quarter";
  const valueKey = args.value_key || "amount";
  const columns = [...new Set(rows.map((row) => String(row[colKey] || "")))].filter((col) => col.length > 0).sort();
  const matrix = new Map();
  for (const row of rows) {
    const rk = String(row[rowKey] || "");
    const ck = String(row[colKey] || "");
    if (!rk || !ck) continue;
    if (!matrix.has(rk)) {
      const cells = {};
      for (const col of columns) cells[col] = 0.0;
      matrix.set(rk, { key: rk, cells, total: 0.0 });
    }
    const entry = matrix.get(rk);
    const value = Number(row[valueKey]) || 0;
    entry.cells[ck] = Math.round((entry.cells[ck] + value) * 100) / 100;
    entry.total = Math.round((entry.total + value) * 100) / 100;
  }
  const resultRows = [...matrix.values()]
    .sort((a, b) => a.key.localeCompare(b.key))
    .map((entry) => ({ key: entry.key, ...entry.cells, total: entry.total }));
  const grandTotal = Math.round(resultRows.reduce((sum, entry) => sum + entry.total, 0) * 100) / 100;
  state.pivot_rows = resultRows.length;
  return { columns, rows: resultRows, grand_total: grandTotal };
}
""",
    "typescript": """// Pivot-таблица: плоские продажи превращаются в матрицу «регион × квартал»
// с итогами — формат для Excel-выгрузок и аналитических дашбордов.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const rows = (args.rows as Array<Record<string, unknown>>) || [
    { region: "msk", quarter: "Q1", amount: 100.0 },
    { region: "msk", quarter: "Q2", amount: 150.0 },
    { region: "spb", quarter: "Q1", amount: 80.0 },
    { region: "spb", quarter: "Q2", amount: 90.0 },
    { region: "nsk", quarter: "Q1", amount: 60.0 },
  ];
  const rowKey = (args.row_key as string) || "region";
  const colKey = (args.col_key as string) || "quarter";
  const valueKey = (args.value_key as string) || "amount";
  const columns = [...new Set(rows.map((row) => String(row[colKey] || "")))].filter((col) => col.length > 0).sort();
  const matrix = new Map<string, { key: string; cells: Record<string, number>; total: number }>();
  for (const row of rows) {
    const rk = String(row[rowKey] || "");
    const ck = String(row[colKey] || "");
    if (!rk || !ck) continue;
    if (!matrix.has(rk)) {
      const cells: Record<string, number> = {};
      for (const col of columns) cells[col] = 0.0;
      matrix.set(rk, { key: rk, cells, total: 0.0 });
    }
    const entry = matrix.get(rk)!;
    const value = Number(row[valueKey]) || 0;
    entry.cells[ck] = Math.round((entry.cells[ck] + value) * 100) / 100;
    entry.total = Math.round((entry.total + value) * 100) / 100;
  }
  const resultRows = [...matrix.values()]
    .sort((a, b) => a.key.localeCompare(b.key))
    .map((entry) => ({ key: entry.key, ...entry.cells, total: entry.total }));
  const grandTotal = Math.round(resultRows.reduce((sum, entry) => sum + entry.total, 0) * 100) / 100;
  state.pivot_rows = resultRows.length;
  return { columns, rows: resultRows, grand_total: grandTotal };
}
""",
    "go": """package main

import (
    "math"
    "sort"
)

// Pivot-таблица: плоские продажи превращаются в матрицу «регион × квартал» с итогами.
func run(args map[string]any, state map[string]any) (any, error) {
    rows, ok := args["rows"].([]any)
    if !ok || len(rows) == 0 {
        rows = []any{
            map[string]any{"region": "msk", "quarter": "Q1", "amount": 100.0},
            map[string]any{"region": "msk", "quarter": "Q2", "amount": 150.0},
            map[string]any{"region": "spb", "quarter": "Q1", "amount": 80.0},
            map[string]any{"region": "spb", "quarter": "Q2", "amount": 90.0},
            map[string]any{"region": "nsk", "quarter": "Q1", "amount": 60.0},
        }
    }
    rowKey, _ := args["row_key"].(string)
    if rowKey == "" {
        rowKey = "region"
    }
    colKey, _ := args["col_key"].(string)
    if colKey == "" {
        colKey = "quarter"
    }
    valueKey, _ := args["value_key"].(string)
    if valueKey == "" {
        valueKey = "amount"
    }
    colSet := map[string]bool{}
    for _, raw := range rows {
        if row, ok := raw.(map[string]any); ok {
            if col, _ := row[colKey].(string); col != "" {
                colSet[col] = true
            }
        }
    }
    columns := []string{}
    for col := range colSet {
        columns = append(columns, col)
    }
    sort.Strings(columns)
    matrix := map[string]map[string]any{}
    keyOrder := []string{}
    for _, raw := range rows {
        row, _ := raw.(map[string]any)
        if row == nil {
            continue
        }
        rk, _ := row[rowKey].(string)
        ck, _ := row[colKey].(string)
        if rk == "" || ck == "" {
            continue
        }
        entry, exists := matrix[rk]
        if !exists {
            cells := map[string]float64{}
            for _, col := range columns {
                cells[col] = 0.0
            }
            entry = map[string]any{"key": rk, "cells": cells, "total": 0.0}
            matrix[rk] = entry
            keyOrder = append(keyOrder, rk)
        }
        value, _ := row[valueKey].(float64)
        cells := entry["cells"].(map[string]float64)
        cells[ck] = math.Round((cells[ck]+value)*100) / 100
        entry["total"] = math.Round((entry["total"].(float64)+value)*100) / 100
    }
    sort.Strings(keyOrder)
    resultRows := []any{}
    grandTotal := 0.0
    for _, rk := range keyOrder {
        entry := matrix[rk]
        out := map[string]any{"key": rk, "total": entry["total"]}
        for col, val := range entry["cells"].(map[string]float64) {
            out[col] = val
        }
        grandTotal = math.Round((grandTotal+entry["total"].(float64))*100) / 100
        resultRows = append(resultRows, out)
    }
    state["pivot_rows"] = len(resultRows)
    return map[string]any{
        "columns":     columns,
        "rows":        resultRows,
        "grand_total": grandTotal,
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Pivot-таблица: плоские продажи превращаются в матрицу «регион × квартал» с итогами.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    List<object?> rows;
    if (args.TryGetValue("rows", out var raw) && raw is List<object?> typed && typed.Count > 0)
    {
        rows = typed;
    }
    else
    {
        rows = new List<object?>
        {
            new Dictionary<string, object?> { ["region"] = "msk", ["quarter"] = "Q1", ["amount"] = 100.0 },
            new Dictionary<string, object?> { ["region"] = "msk", ["quarter"] = "Q2", ["amount"] = 150.0 },
            new Dictionary<string, object?> { ["region"] = "spb", ["quarter"] = "Q1", ["amount"] = 80.0 },
            new Dictionary<string, object?> { ["region"] = "spb", ["quarter"] = "Q2", ["amount"] = 90.0 },
            new Dictionary<string, object?> { ["region"] = "nsk", ["quarter"] = "Q1", ["amount"] = 60.0 },
        };
    }
    var rowKey = args.TryGetValue("row_key", out var rk) && rk is string srk && srk.Length > 0 ? srk : "region";
    var colKey = args.TryGetValue("col_key", out var ck) && ck is string sck && sck.Length > 0 ? sck : "quarter";
    var valueKey = args.TryGetValue("value_key", out var vk) && vk is string svk && svk.Length > 0 ? svk : "amount";
    var columns = rows
        .Select(r => r is Dictionary<string, object?> row && row.TryGetValue(colKey, out var c) ? c?.ToString() ?? "" : "")
        .Where(c => c.Length > 0)
        .Distinct()
        .OrderBy(c => c)
        .ToList();
    var matrix = new Dictionary<string, Dictionary<string, object?>>();
    foreach (var item in rows)
    {
        if (item is not Dictionary<string, object?> row) continue;
        var rk2 = row.TryGetValue(rowKey, out var rv) ? rv?.ToString() ?? "" : "";
        var ck2 = row.TryGetValue(colKey, out var cv) ? cv?.ToString() ?? "" : "";
        if (rk2.Length == 0 || ck2.Length == 0) continue;
        if (!matrix.TryGetValue(rk2, out var entry))
        {
            entry = new Dictionary<string, object?> { ["key"] = rk2, ["total"] = 0.0 };
            foreach (var col in columns) entry[col] = 0.0;
            matrix[rk2] = entry;
        }
        var value = row.TryGetValue(valueKey, out var vv) && vv is not null ? Convert.ToDouble(vv) : 0.0;
        entry[ck2] = Math.Round((double)entry[ck2]! + value, 2);
        entry["total"] = Math.Round((double)entry["total"]! + value, 2);
    }
    var resultRows = matrix.OrderBy(kv => kv.Key).Select(kv => kv.Value).ToList();
    var grandTotal = Math.Round(resultRows.Sum(e => (double)e["total"]!), 2);
    state["pivot_rows"] = resultRows.Count;
    return new Dictionary<string, object?>
    {
        ["columns"] = columns,
        ["rows"] = resultRows,
        ["grand_total"] = grandTotal,
    };
}
""",
}


_FILES_INVENTORY_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Инвентаризация файлов компании: создание образцов, листинг видимых файлов
# и сводка по расширениям — аудит хранилища перед миграциями и чисткой.
async def run(args, state):
    samples = [
        ("inventory-report.csv", "region,total\\nmsk,100\\n"),
        ("inventory-notes.txt", "заметки инвентаризации\\n"),
    ]
    created_ids = []
    for name, text in samples:
        created = await files.create(
            original_name=name, content=text, content_mode="raw",
        )
        created_ids.append(created.get("file_id") or created.get("id"))
    listing = await files.list(name="inventory", limit=50)
    items = listing.get("items") or []
    by_extension: dict[str, dict] = {}
    total_bytes = 0
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("original_name") or "")
        extension = name.rsplit(".", 1)[-1].lower() if "." in name else "нет"
        size = int(item.get("file_size") or 0)
        bucket = by_extension.setdefault(extension, {"extension": extension, "count": 0, "bytes": 0})
        bucket["count"] += 1
        bucket["bytes"] += size
        total_bytes += size
    state["inventory_files"] = len(items)
    return {
        "matched": len(items),
        "total_bytes": total_bytes,
        "by_extension": sorted(by_extension.values(), key=lambda b: str(b["extension"])),
        "created_ids": created_ids,
    }
""",
    "javascript": """// Инвентаризация файлов компании: создание образцов, листинг видимых файлов
// и сводка по расширениям — аудит хранилища перед миграциями и чисткой.
async function run(args, state) {
  const samples = [
    ["inventory-report.csv", "region,total\\nmsk,100\\n"],
    ["inventory-notes.txt", "заметки инвентаризации\\n"],
  ];
  const createdIds = [];
  for (const [name, text] of samples) {
    const created = await files.create({
      original_name: name, content: text, content_mode: "raw",
    });
    createdIds.push(created.file_id || created.id);
  }
  const listing = await files.list({ name: "inventory", limit: 50 });
  const items = listing.items || [];
  const byExtension = new Map();
  let totalBytes = 0;
  for (const item of items) {
    if (!item || typeof item !== "object") continue;
    const name = String(item.original_name || "");
    const extension = name.includes(".") ? name.split(".").pop().toLowerCase() : "нет";
    const size = Number(item.file_size) || 0;
    if (!byExtension.has(extension)) byExtension.set(extension, { extension, count: 0, bytes: 0 });
    const bucket = byExtension.get(extension);
    bucket.count++;
    bucket.bytes += size;
    totalBytes += size;
  }
  state.inventory_files = items.length;
  return {
    matched: items.length,
    total_bytes: totalBytes,
    by_extension: [...byExtension.values()].sort((a, b) => a.extension.localeCompare(b.extension)),
    created_ids: createdIds,
  };
}
""",
    "typescript": """// Инвентаризация файлов компании: создание образцов, листинг видимых файлов
// и сводка по расширениям — аудит хранилища перед миграциями и чисткой.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const samples: Array<[string, string]> = [
    ["inventory-report.csv", "region,total\\nmsk,100\\n"],
    ["inventory-notes.txt", "заметки инвентаризации\\n"],
  ];
  const createdIds: Array<string | undefined> = [];
  for (const [name, text] of samples) {
    const created = await files.create({
      original_name: name, content: text, content_mode: "raw",
    }) as { file_id?: string; id?: string };
    createdIds.push(created.file_id || created.id);
  }
  const listing = await files.list({ name: "inventory", limit: 50 }) as {
    items?: Array<{ original_name?: string; file_size?: number }>;
  };
  const items = listing.items || [];
  const byExtension = new Map<string, { extension: string; count: number; bytes: number }>();
  let totalBytes = 0;
  for (const item of items) {
    if (!item || typeof item !== "object") continue;
    const name = String(item.original_name || "");
    const extension = name.includes(".") ? (name.split(".").pop() || "").toLowerCase() : "нет";
    const size = Number(item.file_size) || 0;
    if (!byExtension.has(extension)) byExtension.set(extension, { extension, count: 0, bytes: 0 });
    const bucket = byExtension.get(extension)!;
    bucket.count++;
    bucket.bytes += size;
    totalBytes += size;
  }
  state.inventory_files = items.length;
  return {
    matched: items.length,
    total_bytes: totalBytes,
    by_extension: [...byExtension.values()].sort((a, b) => a.extension.localeCompare(b.extension)),
    created_ids: createdIds,
  };
}
""",
    "go": """package main

import (
    "sort"
    "strings"
)

// Инвентаризация файлов компании: создание образцов, листинг и сводка по расширениям.
func run(args map[string]any, state map[string]any) (any, error) {
    samples := [][2]string{
        {"inventory-report.csv", "region,total\\nmsk,100\\n"},
        {"inventory-notes.txt", "заметки инвентаризации\\n"},
    }
    createdIDs := []any{}
    for _, sample := range samples {
        created, err := files.Create(map[string]any{
            "original_name": sample[0],
            "content":       sample[1],
            "content_mode":  "raw",
        })
        if err != nil {
            return nil, err
        }
        if createdObj, ok := created.(map[string]any); ok {
            id, _ := createdObj["file_id"].(string)
            if id == "" {
                id, _ = createdObj["id"].(string)
            }
            createdIDs = append(createdIDs, id)
        }
    }
    listing, err := files.List(map[string]any{"name": "inventory", "limit": 50})
    if err != nil {
        return nil, err
    }
    listingObj, _ := listing.(map[string]any)
    rawItems, _ := listingObj["items"].([]any)
    byExtension := map[string]map[string]any{}
    totalBytes := 0
    for _, raw := range rawItems {
        item, _ := raw.(map[string]any)
        if item == nil {
            continue
        }
        name, _ := item["original_name"].(string)
        extension := "нет"
        if idx := strings.LastIndex(name, "."); idx >= 0 {
            extension = strings.ToLower(name[idx+1:])
        }
        size, _ := item["file_size"].(float64)
        bucket, exists := byExtension[extension]
        if !exists {
            bucket = map[string]any{"extension": extension, "count": 0, "bytes": 0}
            byExtension[extension] = bucket
        }
        bucket["count"] = bucket["count"].(int) + 1
        bucket["bytes"] = bucket["bytes"].(int) + int(size)
        totalBytes += int(size)
    }
    extensions := []string{}
    for ext := range byExtension {
        extensions = append(extensions, ext)
    }
    sort.Strings(extensions)
    summary := []any{}
    for _, ext := range extensions {
        summary = append(summary, byExtension[ext])
    }
    state["inventory_files"] = len(rawItems)
    return map[string]any{
        "matched":      len(rawItems),
        "total_bytes":  totalBytes,
        "by_extension": summary,
        "created_ids":  createdIDs,
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Инвентаризация файлов компании: создание образцов, листинг и сводка по расширениям.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var samples = new (string Name, string Text)[]
    {
        ("inventory-report.csv", "region,total\\nmsk,100\\n"),
        ("inventory-notes.txt", "заметки инвентаризации\\n"),
    };
    var createdIds = new List<object?>();
    foreach (var (name, text) in samples)
    {
        var created = (Dictionary<string, object?>)(await files.Create(new Dictionary<string, object?>
        {
            ["original_name"] = name,
            ["content"] = text,
            ["content_mode"] = "raw",
        }))!;
        createdIds.Add(created.TryGetValue("file_id", out var fid) ? fid : created["id"]);
    }
    var listing = (Dictionary<string, object?>)(await files.List(new Dictionary<string, object?>
    {
        ["name"] = "inventory",
        ["limit"] = 50,
    }))!;
    var items = listing.TryGetValue("items", out var rawItems) && rawItems is List<object?> list ? list : new List<object?>();
    var byExtension = new Dictionary<string, Dictionary<string, object?>>();
    var totalBytes = 0;
    foreach (var raw in items)
    {
        if (raw is not Dictionary<string, object?> item) continue;
        var name = item.TryGetValue("original_name", out var n) ? n?.ToString() ?? "" : "";
        var dotIndex = name.LastIndexOf('.');
        var extension = dotIndex >= 0 ? name.Substring(dotIndex + 1).ToLowerInvariant() : "нет";
        var size = item.TryGetValue("file_size", out var fs) && fs is not null ? Convert.ToInt32(fs) : 0;
        if (!byExtension.TryGetValue(extension, out var bucket))
        {
            bucket = new Dictionary<string, object?> { ["extension"] = extension, ["count"] = 0, ["bytes"] = 0 };
            byExtension[extension] = bucket;
        }
        bucket["count"] = (int)bucket["count"]! + 1;
        bucket["bytes"] = (int)bucket["bytes"]! + size;
        totalBytes += size;
    }
    var summary = byExtension.OrderBy(kv => kv.Key).Select(kv => kv.Value).ToList();
    state["inventory_files"] = items.Count;
    return new Dictionary<string, object?>
    {
        ["matched"] = items.Count,
        ["total_bytes"] = totalBytes,
        ["by_extension"] = summary,
        ["created_ids"] = createdIds,
    };
}
""",
}

_DATA_DIFF_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Сравнение двух версий набора данных по ключу: добавленные, удалённые
# и изменённые записи — синхронизация каталогов, аудит изменений,
# дельта-выгрузки без полного сравнения «глазами».
async def run(args, state):
    key = args.get("key") or "sku"
    old_rows = args.get("old_rows") or [
        {"sku": "A-1", "price": 100.0, "stock": 5},
        {"sku": "B-2", "price": 250.0, "stock": 0},
        {"sku": "C-3", "price": 80.0, "stock": 12},
    ]
    new_rows = args.get("new_rows") or [
        {"sku": "A-1", "price": 120.0, "stock": 5},
        {"sku": "C-3", "price": 80.0, "stock": 12},
        {"sku": "D-4", "price": 300.0, "stock": 3},
    ]
    old_by_key = {str(row.get(key) or ""): row for row in old_rows if row.get(key)}
    new_by_key = {str(row.get(key) or ""): row for row in new_rows if row.get(key)}
    added = sorted(key for key in new_by_key if key not in old_by_key)
    removed = sorted(key for key in old_by_key if key not in new_by_key)
    changed = []
    unchanged = 0
    for shared_key in sorted(set(old_by_key) & set(new_by_key)):
        old_row = old_by_key[shared_key]
        new_row = new_by_key[shared_key]
        diff_fields = sorted(
            field for field in set(old_row) | set(new_row) if old_row.get(field) != new_row.get(field)
        )
        if diff_fields:
            changed.append({"key": shared_key, "fields": diff_fields})
        else:
            unchanged += 1
    state["diff_changed"] = len(changed)
    return {
        "added": added,
        "removed": removed,
        "changed": changed,
        "unchanged": unchanged,
        "summary": {"added": len(added), "removed": len(removed), "changed": len(changed), "unchanged": unchanged},
    }
""",
    "javascript": """// Сравнение двух версий набора данных по ключу: добавленные, удалённые
// и изменённые записи — синхронизация каталогов, аудит изменений.
async function run(args, state) {
  const key = args.key || "sku";
  const oldRows = args.old_rows || [
    { sku: "A-1", price: 100.0, stock: 5 },
    { sku: "B-2", price: 250.0, stock: 0 },
    { sku: "C-3", price: 80.0, stock: 12 },
  ];
  const newRows = args.new_rows || [
    { sku: "A-1", price: 120.0, stock: 5 },
    { sku: "C-3", price: 80.0, stock: 12 },
    { sku: "D-4", price: 300.0, stock: 3 },
  ];
  const indexBy = (rows) => {
    const map = new Map();
    for (const row of rows) {
      const k = String(row[key] || "");
      if (k) map.set(k, row);
    }
    return map;
  };
  const oldByKey = indexBy(oldRows);
  const newByKey = indexBy(newRows);
  const added = [...newByKey.keys()].filter((k) => !oldByKey.has(k)).sort();
  const removed = [...oldByKey.keys()].filter((k) => !newByKey.has(k)).sort();
  const changed = [];
  let unchanged = 0;
  const shared = [...oldByKey.keys()].filter((k) => newByKey.has(k)).sort();
  for (const sharedKey of shared) {
    const oldRow = oldByKey.get(sharedKey);
    const newRow = newByKey.get(sharedKey);
    const fields = [...new Set([...Object.keys(oldRow), ...Object.keys(newRow)])]
      .filter((field) => JSON.stringify(oldRow[field]) !== JSON.stringify(newRow[field]))
      .sort();
    if (fields.length > 0) {
      changed.push({ key: sharedKey, fields });
    } else {
      unchanged++;
    }
  }
  state.diff_changed = changed.length;
  return {
    added,
    removed,
    changed,
    unchanged,
    summary: { added: added.length, removed: removed.length, changed: changed.length, unchanged },
  };
}
""",
    "typescript": """// Сравнение двух версий набора данных по ключу: добавленные, удалённые
// и изменённые записи — синхронизация каталогов, аудит изменений.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const key = (args.key as string) || "sku";
  const oldRows = (args.old_rows as Array<Record<string, unknown>>) || [
    { sku: "A-1", price: 100.0, stock: 5 },
    { sku: "B-2", price: 250.0, stock: 0 },
    { sku: "C-3", price: 80.0, stock: 12 },
  ];
  const newRows = (args.new_rows as Array<Record<string, unknown>>) || [
    { sku: "A-1", price: 120.0, stock: 5 },
    { sku: "C-3", price: 80.0, stock: 12 },
    { sku: "D-4", price: 300.0, stock: 3 },
  ];
  const indexBy = (rows: Array<Record<string, unknown>>) => {
    const map = new Map<string, Record<string, unknown>>();
    for (const row of rows) {
      const k = String(row[key] || "");
      if (k) map.set(k, row);
    }
    return map;
  };
  const oldByKey = indexBy(oldRows);
  const newByKey = indexBy(newRows);
  const added = [...newByKey.keys()].filter((k) => !oldByKey.has(k)).sort();
  const removed = [...oldByKey.keys()].filter((k) => !newByKey.has(k)).sort();
  const changed: Array<{ key: string; fields: string[] }> = [];
  let unchanged = 0;
  const shared = [...oldByKey.keys()].filter((k) => newByKey.has(k)).sort();
  for (const sharedKey of shared) {
    const oldRow = oldByKey.get(sharedKey)!;
    const newRow = newByKey.get(sharedKey)!;
    const fields = [...new Set([...Object.keys(oldRow), ...Object.keys(newRow)])]
      .filter((field) => JSON.stringify(oldRow[field]) !== JSON.stringify(newRow[field]))
      .sort();
    if (fields.length > 0) {
      changed.push({ key: sharedKey, fields });
    } else {
      unchanged++;
    }
  }
  state.diff_changed = changed.length;
  return {
    added,
    removed,
    changed,
    unchanged,
    summary: { added: added.length, removed: removed.length, changed: changed.length, unchanged },
  };
}
""",
    "go": """package main

import (
    "fmt"
    "sort"
)

// Сравнение двух версий набора данных по ключу — синхронизация каталогов и аудит.
func run(args map[string]any, state map[string]any) (any, error) {
    key, _ := args["key"].(string)
    if key == "" {
        key = "sku"
    }
    oldRows, ok := args["old_rows"].([]any)
    if !ok || len(oldRows) == 0 {
        oldRows = []any{
            map[string]any{"sku": "A-1", "price": 100.0, "stock": 5.0},
            map[string]any{"sku": "B-2", "price": 250.0, "stock": 0.0},
            map[string]any{"sku": "C-3", "price": 80.0, "stock": 12.0},
        }
    }
    newRows, ok := args["new_rows"].([]any)
    if !ok || len(newRows) == 0 {
        newRows = []any{
            map[string]any{"sku": "A-1", "price": 120.0, "stock": 5.0},
            map[string]any{"sku": "C-3", "price": 80.0, "stock": 12.0},
            map[string]any{"sku": "D-4", "price": 300.0, "stock": 3.0},
        }
    }
    indexBy := func(rows []any) map[string]map[string]any {
        out := map[string]map[string]any{}
        for _, raw := range rows {
            if row, ok := raw.(map[string]any); ok {
                if k, _ := row[key].(string); k != "" {
                    out[k] = row
                }
            }
        }
        return out
    }
    oldByKey := indexBy(oldRows)
    newByKey := indexBy(newRows)
    added := []string{}
    for k := range newByKey {
        if _, exists := oldByKey[k]; !exists {
            added = append(added, k)
        }
    }
    removed := []string{}
    for k := range oldByKey {
        if _, exists := newByKey[k]; !exists {
            removed = append(removed, k)
        }
    }
    changed := []any{}
    unchanged := 0
    sharedKeys := []string{}
    for k := range oldByKey {
        if _, exists := newByKey[k]; exists {
            sharedKeys = append(sharedKeys, k)
        }
    }
    sort.Strings(sharedKeys)
    for _, sharedKey := range sharedKeys {
        oldRow := oldByKey[sharedKey]
        newRow := newByKey[sharedKey]
        fieldSet := map[string]bool{}
        for field := range oldRow {
            fieldSet[field] = true
        }
        for field := range newRow {
            fieldSet[field] = true
        }
        fields := []string{}
        for field := range fieldSet {
            if fmt.Sprintf("%v", oldRow[field]) != fmt.Sprintf("%v", newRow[field]) {
                fields = append(fields, field)
            }
        }
        if len(fields) > 0 {
            sort.Strings(fields)
            changed = append(changed, map[string]any{"key": sharedKey, "fields": fields})
        } else {
            unchanged++
        }
    }
    sort.Strings(added)
    sort.Strings(removed)
    state["diff_changed"] = len(changed)
    return map[string]any{
        "added":     added,
        "removed":   removed,
        "changed":   changed,
        "unchanged": unchanged,
        "summary": map[string]any{
            "added": len(added), "removed": len(removed), "changed": len(changed), "unchanged": unchanged,
        },
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Сравнение двух версий набора данных по ключу — синхронизация каталогов и аудит.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var key = args.TryGetValue("key", out var k) && k is string ks && ks.Length > 0 ? ks : "sku";
    List<object?> oldRows;
    if (args.TryGetValue("old_rows", out var ro) && ro is List<object?> to && to.Count > 0)
    {
        oldRows = to;
    }
    else
    {
        oldRows = new List<object?>
        {
            new Dictionary<string, object?> { ["sku"] = "A-1", ["price"] = 100.0, ["stock"] = 5.0 },
            new Dictionary<string, object?> { ["sku"] = "B-2", ["price"] = 250.0, ["stock"] = 0.0 },
            new Dictionary<string, object?> { ["sku"] = "C-3", ["price"] = 80.0, ["stock"] = 12.0 },
        };
    }
    List<object?> newRows;
    if (args.TryGetValue("new_rows", out var rn) && rn is List<object?> tn && tn.Count > 0)
    {
        newRows = tn;
    }
    else
    {
        newRows = new List<object?>
        {
            new Dictionary<string, object?> { ["sku"] = "A-1", ["price"] = 120.0, ["stock"] = 5.0 },
            new Dictionary<string, object?> { ["sku"] = "C-3", ["price"] = 80.0, ["stock"] = 12.0 },
            new Dictionary<string, object?> { ["sku"] = "D-4", ["price"] = 300.0, ["stock"] = 3.0 },
        };
    }
    static Dictionary<string, Dictionary<string, object?>> IndexBy(List<object?> rows, string keyField)
    {
        var map = new Dictionary<string, Dictionary<string, object?>>();
        foreach (var item in rows)
        {
            if (item is not Dictionary<string, object?> row) continue;
            var rowKey = row.TryGetValue(keyField, out var rv) ? rv?.ToString() ?? "" : "";
            if (rowKey.Length > 0) map[rowKey] = row;
        }
        return map;
    }
    var oldByKey = IndexBy(oldRows, key);
    var newByKey = IndexBy(newRows, key);
    var added = newByKey.Keys.Where(kk => !oldByKey.ContainsKey(kk)).OrderBy(kk => kk).ToList();
    var removed = oldByKey.Keys.Where(kk => !newByKey.ContainsKey(kk)).OrderBy(kk => kk).ToList();
    var changed = new List<Dictionary<string, object?>>();
    var unchanged = 0;
    foreach (var sharedKey in oldByKey.Keys.Where(kk => newByKey.ContainsKey(kk)).OrderBy(kk => kk))
    {
        var oldRow = oldByKey[sharedKey];
        var newRow = newByKey[sharedKey];
        var fields = oldRow.Keys.Union(newRow.Keys)
            .Where(field => (oldRow.TryGetValue(field, out var ov) ? ov?.ToString() : null) != (newRow.TryGetValue(field, out var nv) ? nv?.ToString() : null))
            .OrderBy(field => field)
            .ToList();
        if (fields.Count > 0)
        {
            changed.Add(new Dictionary<string, object?> { ["key"] = sharedKey, ["fields"] = fields });
        }
        else
        {
            unchanged++;
        }
    }
    state["diff_changed"] = changed.Count;
    return new Dictionary<string, object?>
    {
        ["added"] = added,
        ["removed"] = removed,
        ["changed"] = changed,
        ["unchanged"] = unchanged,
        ["summary"] = new Dictionary<string, object?>
        {
            ["added"] = added.Count,
            ["removed"] = removed.Count,
            ["changed"] = changed.Count,
            ["unchanged"] = unchanged,
        },
    };
}
""",
}

_LLM_CLASSIFY_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Классификация текста по фиксированному набору меток: ответ модели
# признаётся только если он точно совпал с меткой; любой другой ответ —
# fallback «unknown». Никогда не подсовывайте свободный текст модели в enum.
async def run(args, state):
    labels = args.get("labels") or ["sales", "support", "legal", "unknown"]
    text = args.get("text") or "Здравствуйте! Хотим заказать 500 единиц товара с доставкой."
    response = await llm.complete(
        prompt=(
            "Определи категорию обращения. Ответь строго одним словом из списка: "
            + ", ".join(str(label) for label in labels)
            + ". Текст: " + str(text)
        ),
        system="Ты классификатор обращений. Отвечай только меткой из списка, без пояснений.",
    )
    answer = str(response.get("text") or "").strip().lower()
    normalized = [str(label).lower() for label in labels]
    if answer in normalized:
        label = normalized[normalized.index(answer)]
        method = "model"
    else:
        label = "unknown" if "unknown" in normalized else normalized[-1]
        method = "fallback"
    state["classified_label"] = label
    return {
        "label": label,
        "method": method,
        "raw_answer": answer[:120],
        "allowed_labels": normalized,
    }
""",
    "javascript": """// Классификация текста по фиксированному набору меток: ответ модели
// признаётся только при точном совпадении с меткой; иначе — fallback «unknown».
async function run(args, state) {
  const labels = args.labels || ["sales", "support", "legal", "unknown"];
  const text = args.text || "Здравствуйте! Хотим заказать 500 единиц товара с доставкой.";
  const response = await llm.complete({
    prompt:
      "Определи категорию обращения. Ответь строго одним словом из списка: " +
      labels.join(", ") +
      ". Текст: " + String(text),
    system: "Ты классификатор обращений. Отвечай только меткой из списка, без пояснений.",
  });
  const answer = String(response.text || "").trim().toLowerCase();
  const normalized = labels.map((label) => String(label).toLowerCase());
  let label;
  let method;
  if (normalized.includes(answer)) {
    label = answer;
    method = "model";
  } else {
    label = normalized.includes("unknown") ? "unknown" : normalized[normalized.length - 1];
    method = "fallback";
  }
  state.classified_label = label;
  return {
    label,
    method,
    raw_answer: answer.slice(0, 120),
    allowed_labels: normalized,
  };
}
""",
    "typescript": """// Классификация текста по фиксированному набору меток: ответ модели
// признаётся только при точном совпадении с меткой; иначе — fallback «unknown».
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const labels = (args.labels as string[]) || ["sales", "support", "legal", "unknown"];
  const text = (args.text as string) || "Здравствуйте! Хотим заказать 500 единиц товара с доставкой.";
  const response = await llm.complete({
    prompt:
      "Определи категорию обращения. Ответь строго одним словом из списка: " +
      labels.join(", ") +
      ". Текст: " + String(text),
    system: "Ты классификатор обращений. Отвечай только меткой из списка, без пояснений.",
  }) as { text?: string };
  const answer = String(response.text || "").trim().toLowerCase();
  const normalized = labels.map((label) => String(label).toLowerCase());
  let label: string;
  let method: string;
  if (normalized.includes(answer)) {
    label = answer;
    method = "model";
  } else {
    label = normalized.includes("unknown") ? "unknown" : normalized[normalized.length - 1];
    method = "fallback";
  }
  state.classified_label = label;
  return {
    label,
    method,
    raw_answer: answer.slice(0, 120),
    allowed_labels: normalized,
  };
}
""",
    "go": """package main

import (
    "strings"
)

// Классификация текста по фиксированному набору меток — свободный текст модели
// никогда не попадает в enum: только точное совпадение или fallback.
func run(args map[string]any, state map[string]any) (any, error) {
    labels := []string{"sales", "support", "legal", "unknown"}
    if raw, ok := args["labels"].([]any); ok && len(raw) > 0 {
        labels = []string{}
        for _, item := range raw {
            if s, ok := item.(string); ok {
                labels = append(labels, s)
            }
        }
    }
    text, _ := args["text"].(string)
    if text == "" {
        text = "Здравствуйте! Хотим заказать 500 единиц товара с доставкой."
    }
    response, err := llm.Complete(map[string]any{
        "prompt": "Определи категорию обращения. Ответь строго одним словом из списка: " +
            strings.Join(labels, ", ") + ". Текст: " + text,
        "system": "Ты классификатор обращений. Отвечай только меткой из списка, без пояснений.",
    })
    if err != nil {
        return nil, err
    }
    responseObj, _ := response.(map[string]any)
    answerRaw, _ := responseObj["text"].(string)
    answer := strings.ToLower(strings.TrimSpace(answerRaw))
    normalized := []string{}
    for _, label := range labels {
        normalized = append(normalized, strings.ToLower(label))
    }
    label := ""
    method := "model"
    for _, candidate := range normalized {
        if candidate == answer {
            label = candidate
            break
        }
    }
    if label == "" {
        method = "fallback"
        label = normalized[len(normalized)-1]
        for _, candidate := range normalized {
            if candidate == "unknown" {
                label = candidate
                break
            }
        }
    }
    runes := []rune(answer)
    if len(runes) > 120 {
        answer = string(runes[:120])
    }
    state["classified_label"] = label
    return map[string]any{
        "label":          label,
        "method":         method,
        "raw_answer":     answer,
        "allowed_labels": normalized,
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Классификация текста по фиксированному набору меток — свободный текст модели
// никогда не попадает в enum: только точное совпадение или fallback.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var labels = new List<string> { "sales", "support", "legal", "unknown" };
    if (args.TryGetValue("labels", out var rl) && rl is List<object?> tl && tl.Count > 0)
    {
        labels = tl.Select(item => item?.ToString() ?? "").Where(s => s.Length > 0).ToList();
    }
    var text = args.TryGetValue("text", out var tx) && tx is string stx && stx.Length > 0
        ? stx
        : "Здравствуйте! Хотим заказать 500 единиц товара с доставкой.";
    var response = (Dictionary<string, object?>)(await llm.Complete(new Dictionary<string, object?>
    {
        ["prompt"] = "Определи категорию обращения. Ответь строго одним словом из списка: " +
            string.Join(", ", labels) + ". Текст: " + text,
        ["system"] = "Ты классификатор обращений. Отвечай только меткой из списка, без пояснений.",
    }))!;
    var answer = (response.TryGetValue("text", out var at) ? at?.ToString() ?? "" : "").Trim().ToLowerInvariant();
    var normalized = labels.Select(l => l.ToLowerInvariant()).ToList();
    string label;
    string method;
    if (normalized.Contains(answer))
    {
        label = answer;
        method = "model";
    }
    else
    {
        label = normalized.Contains("unknown") ? "unknown" : normalized[normalized.Count - 1];
        method = "fallback";
    }
    state["classified_label"] = label;
    return new Dictionary<string, object?>
    {
        ["label"] = label,
        ["method"] = method,
        ["raw_answer"] = answer.Length > 120 ? answer.Substring(0, 120) : answer,
        ["allowed_labels"] = normalized,
    };
}
""",
}


_DATA_STATS_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Описательная статистика числового ряда: count/sum/min/max/mean/median/p95 —
# быстрая проверка данных перед решениями, аномалии видны по разрыву mean и median.
async def run(args, state):
    values = args.get("values") or [12.0, 18.0, 15.0, 22.0, 9.0, 31.0, 14.0, 17.0, 25.0, 11.0]
    numbers = sorted(float(value) for value in values)
    count = len(numbers)
    if count == 0:
        raise ValueError("values не должен быть пустым")
    total = round(sum(numbers), 4)
    mean = round(total / count, 4)

    def percentile(sorted_values: list[float], fraction: float) -> float:
        if len(sorted_values) == 1:
            return sorted_values[0]
        position = (len(sorted_values) - 1) * fraction
        lower = int(position)
        upper = min(lower + 1, len(sorted_values) - 1)
        weight = position - lower
        return round(sorted_values[lower] * (1 - weight) + sorted_values[upper] * weight, 4)

    median = percentile(numbers, 0.5)
    p95 = percentile(numbers, 0.95)
    state["stats_count"] = count
    return {
        "count": count,
        "sum": total,
        "min": numbers[0],
        "max": numbers[-1],
        "mean": mean,
        "median": median,
        "p95": p95,
        "spread": round(numbers[-1] - numbers[0], 4),
    }
""",
    "javascript": """// Описательная статистика числового ряда: count/sum/min/max/mean/median/p95 —
// быстрая проверка данных перед решениями, аномалии видны по разрыву mean и median.
async function run(args, state) {
  const values = args.values || [12.0, 18.0, 15.0, 22.0, 9.0, 31.0, 14.0, 17.0, 25.0, 11.0];
  const numbers = values.map((value) => Number(value)).sort((a, b) => a - b);
  const count = numbers.length;
  if (count === 0) throw new Error("values не должен быть пустым");
  const round4 = (x) => Math.round(x * 10000) / 10000;
  const total = round4(numbers.reduce((sum, value) => sum + value, 0));
  const percentile = (sorted, fraction) => {
    if (sorted.length === 1) return sorted[0];
    const position = (sorted.length - 1) * fraction;
    const lower = Math.floor(position);
    const upper = Math.min(lower + 1, sorted.length - 1);
    const weight = position - lower;
    return round4(sorted[lower] * (1 - weight) + sorted[upper] * weight);
  };
  const median = percentile(numbers, 0.5);
  const p95 = percentile(numbers, 0.95);
  state.stats_count = count;
  return {
    count,
    sum: total,
    min: numbers[0],
    max: numbers[count - 1],
    mean: round4(total / count),
    median,
    p95,
    spread: round4(numbers[count - 1] - numbers[0]),
  };
}
""",
    "typescript": """// Описательная статистика числового ряда: count/sum/min/max/mean/median/p95 —
// быстрая проверка данных перед решениями, аномалии видны по разрыву mean и median.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const values = (args.values as number[]) || [12.0, 18.0, 15.0, 22.0, 9.0, 31.0, 14.0, 17.0, 25.0, 11.0];
  const numbers = values.map((value) => Number(value)).sort((a, b) => a - b);
  const count = numbers.length;
  if (count === 0) throw new Error("values не должен быть пустым");
  const round4 = (x: number) => Math.round(x * 10000) / 10000;
  const total = round4(numbers.reduce((sum, value) => sum + value, 0));
  const percentile = (sorted: number[], fraction: number) => {
    if (sorted.length === 1) return sorted[0];
    const position = (sorted.length - 1) * fraction;
    const lower = Math.floor(position);
    const upper = Math.min(lower + 1, sorted.length - 1);
    const weight = position - lower;
    return round4(sorted[lower] * (1 - weight) + sorted[upper] * weight);
  };
  const median = percentile(numbers, 0.5);
  const p95 = percentile(numbers, 0.95);
  state.stats_count = count;
  return {
    count,
    sum: total,
    min: numbers[0],
    max: numbers[count - 1],
    mean: round4(total / count),
    median,
    p95,
    spread: round4(numbers[count - 1] - numbers[0]),
  };
}
""",
    "go": """package main

import (
    "fmt"
    "math"
    "sort"
)

// Описательная статистика числового ряда — аномалии видны по разрыву mean и median.
func run(args map[string]any, state map[string]any) (any, error) {
    rawValues, ok := args["values"].([]any)
    if !ok || len(rawValues) == 0 {
        rawValues = []any{12.0, 18.0, 15.0, 22.0, 9.0, 31.0, 14.0, 17.0, 25.0, 11.0}
    }
    numbers := []float64{}
    for _, raw := range rawValues {
        if value, ok := raw.(float64); ok {
            numbers = append(numbers, value)
        }
    }
    sort.Float64s(numbers)
    count := len(numbers)
    if count == 0 {
        return nil, fmt.Errorf("values не должен быть пустым")
    }
    round4 := func(x float64) float64 { return math.Round(x*10000) / 10000 }
    total := 0.0
    for _, value := range numbers {
        total += value
    }
    total = round4(total)
    percentile := func(sorted []float64, fraction float64) float64 {
        if len(sorted) == 1 {
            return sorted[0]
        }
        position := float64(len(sorted)-1) * fraction
        lower := int(position)
        upper := lower + 1
        if upper > len(sorted)-1 {
            upper = len(sorted) - 1
        }
        weight := position - float64(lower)
        return round4(sorted[lower]*(1-weight) + sorted[upper]*weight)
    }
    median := percentile(numbers, 0.5)
    p95 := percentile(numbers, 0.95)
    state["stats_count"] = count
    return map[string]any{
        "count":   count,
        "sum":     total,
        "min":     numbers[0],
        "max":     numbers[count-1],
        "mean":    round4(total / float64(count)),
        "median":  median,
        "p95":     p95,
        "spread":  round4(numbers[count-1] - numbers[0]),
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Описательная статистика числового ряда — аномалии видны по разрыву mean и median.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    List<object?> rawValues;
    if (args.TryGetValue("values", out var raw) && raw is List<object?> typed && typed.Count > 0)
    {
        rawValues = typed;
    }
    else
    {
        rawValues = new List<object?> { 12.0, 18.0, 15.0, 22.0, 9.0, 31.0, 14.0, 17.0, 25.0, 11.0 };
    }
    var numbers = rawValues.Select(v => Convert.ToDouble(v)).OrderBy(v => v).ToList();
    var count = numbers.Count;
    if (count == 0) throw new InvalidOperationException("values не должен быть пустым");
    static double Round4(double x) => Math.Round(x * 10000) / 10000;
    var total = Round4(numbers.Sum());
    static double Percentile(List<double> sorted, double fraction)
    {
        if (sorted.Count == 1) return sorted[0];
        var position = (sorted.Count - 1) * fraction;
        var lower = (int)Math.Floor(position);
        var upper = Math.Min(lower + 1, sorted.Count - 1);
        var weight = position - lower;
        return Round4(sorted[lower] * (1 - weight) + sorted[upper] * weight);
    }
    var median = Percentile(numbers, 0.5);
    var p95 = Percentile(numbers, 0.95);
    state["stats_count"] = count;
    return new Dictionary<string, object?>
    {
        ["count"] = count,
        ["sum"] = total,
        ["min"] = numbers[0],
        ["max"] = numbers[count - 1],
        ["mean"] = Round4(total / count),
        ["median"] = median,
        ["p95"] = p95,
        ["spread"] = Round4(numbers[count - 1] - numbers[0]),
    };
}
""",
}

_DATA_JSONL_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Разбор JSONL — построчного формата ML-датасетов и LLM-выгрузок:
# каждая строка самостоятельный JSON, битые строки собираются в отчёт,
# а не роняют разбор — потоковый формат терпит частичную порчу.
import json


async def run(args, state):
    text = args.get("jsonl") or (
        '{"event": "click", "x": 10}\\n'
        '{"event": "view", "x": 20}\\n'
        "битая строка без json\\n"
        '{"event": "click", "x": 30}\\n'
        '{"event": "view"}'
    )
    records = []
    errors = []
    for line_number, line in enumerate(text.split("\\n"), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            parsed = json.loads(stripped)
        except ValueError as exc:
            errors.append({"line": line_number, "error": str(exc)[:80], "preview": stripped[:40]})
            continue
        records.append(parsed)
    counts: dict[str, int] = {}
    for record in records:
        if isinstance(record, dict):
            kind = str(record.get("event") or "нет")
            counts[kind] = counts.get(kind, 0) + 1
    state["jsonl_records"] = len(records)
    return {
        "records": len(records),
        "errors": errors,
        "error_count": len(errors),
        "event_counts": counts,
    }
""",
    "javascript": """// Разбор JSONL — построчного формата ML-датасетов и LLM-выгрузок:
// каждая строка самостоятельный JSON, битые строки собираются в отчёт.
async function run(args, state) {
  const text = args.jsonl || (
    '{"event": "click", "x": 10}\\n' +
    '{"event": "view", "x": 20}\\n' +
    "битая строка без json\\n" +
    '{"event": "click", "x": 30}\\n' +
    '{"event": "view"}'
  );
  const records = [];
  const errors = [];
  const lines = text.split("\\n");
  for (let index = 0; index < lines.length; index++) {
    const stripped = lines[index].trim();
    if (!stripped) continue;
    try {
      records.push(JSON.parse(stripped));
    } catch (exc) {
      errors.push({ line: index + 1, error: String(exc).slice(0, 80), preview: stripped.slice(0, 40) });
    }
  }
  const counts = {};
  for (const record of records) {
    if (record && typeof record === "object" && !Array.isArray(record)) {
      const kind = String(record.event || "нет");
      counts[kind] = (counts[kind] || 0) + 1;
    }
  }
  state.jsonl_records = records.length;
  return {
    records: records.length,
    errors,
    error_count: errors.length,
    event_counts: counts,
  };
}
""",
    "typescript": """// Разбор JSONL — построчного формата ML-датасетов и LLM-выгрузок:
// каждая строка самостоятельный JSON, битые строки собираются в отчёт.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const text = (args.jsonl as string) || (
    '{"event": "click", "x": 10}\\n' +
    '{"event": "view", "x": 20}\\n' +
    "битая строка без json\\n" +
    '{"event": "click", "x": 30}\\n' +
    '{"event": "view"}'
  );
  const records: unknown[] = [];
  const errors: Array<{ line: number; error: string; preview: string }> = [];
  const lines = text.split("\\n");
  for (let index = 0; index < lines.length; index++) {
    const stripped = lines[index].trim();
    if (!stripped) continue;
    try {
      records.push(JSON.parse(stripped));
    } catch (exc) {
      errors.push({ line: index + 1, error: String(exc).slice(0, 80), preview: stripped.slice(0, 40) });
    }
  }
  const counts: Record<string, number> = {};
  for (const record of records) {
    if (record && typeof record === "object" && !Array.isArray(record)) {
      const kind = String((record as { event?: string }).event || "нет");
      counts[kind] = (counts[kind] || 0) + 1;
    }
  }
  state.jsonl_records = records.length;
  return {
    records: records.length,
    errors,
    error_count: errors.length,
    event_counts: counts,
  };
}
""",
    "go": """package main

import (
    "encoding/json"
    "strings"
)

// Разбор JSONL — построчного формата ML-датасетов: битые строки в отчёт, не в падение.
func run(args map[string]any, state map[string]any) (any, error) {
    text, _ := args["jsonl"].(string)
    if text == "" {
        sampleLines := []string{
            `{"event": "click", "x": 10}`,
            `{"event": "view", "x": 20}`,
            `битая строка без json`,
            `{"event": "click", "x": 30}`,
            `{"event": "view"}`,
        }
        text = strings.Join(sampleLines, "\\n")
    }
    records := 0
    errors := []any{}
    counts := map[string]int{}
    for index, line := range strings.Split(text, "\\n") {
        stripped := strings.TrimSpace(line)
        if stripped == "" {
            continue
        }
        var parsed map[string]any
        if err := json.Unmarshal([]byte(stripped), &parsed); err != nil {
            preview := []rune(stripped)
            if len(preview) > 40 {
                preview = preview[:40]
            }
            errors = append(errors, map[string]any{
                "line":    index + 1,
                "error":   err.Error(),
                "preview": string(preview),
            })
            continue
        }
        records++
        kind, _ := parsed["event"].(string)
        if kind == "" {
            kind = "нет"
        }
        counts[kind]++
    }
    state["jsonl_records"] = records
    return map[string]any{
        "records":      records,
        "errors":       errors,
        "error_count":  len(errors),
        "event_counts": counts,
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Text.Json;
using System.Threading.Tasks;

// Разбор JSONL — построчного формата ML-датасетов: битые строки в отчёт, не в падение.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var text = args.TryGetValue("jsonl", out var raw) && raw is string s && s.Length > 0
        ? s
        : "{\\"event\\": \\"click\\", \\"x\\": 10}\\n{\\"event\\": \\"view\\", \\"x\\": 20}\\nбитая строка без json\\n{\\"event\\": \\"click\\", \\"x\\": 30}\\n{\\"event\\": \\"view\\"}";
    var records = 0;
    var errors = new List<Dictionary<string, object?>>();
    var counts = new Dictionary<string, int>();
    var lines = text.Split('\\n');
    for (var index = 0; index < lines.Length; index++)
    {
        var stripped = lines[index].Trim();
        if (stripped.Length == 0) continue;
        JsonDocument parsed;
        try
        {
            parsed = JsonDocument.Parse(stripped);
        }
        catch (JsonException exc)
        {
            errors.Add(new Dictionary<string, object?>
            {
                ["line"] = index + 1,
                ["error"] = exc.Message.Length > 80 ? exc.Message.Substring(0, 80) : exc.Message,
                ["preview"] = stripped.Length > 40 ? stripped.Substring(0, 40) : stripped,
            });
            continue;
        }
        records++;
        var kind = "нет";
        if (parsed.RootElement.ValueKind == JsonValueKind.Object && parsed.RootElement.TryGetProperty("event", out var ev))
        {
            kind = ev.GetString() ?? "нет";
        }
        counts[kind] = counts.TryGetValue(kind, out var current) ? current + 1 : 1;
    }
    state["jsonl_records"] = records;
    return new Dictionary<string, object?>
    {
        ["records"] = records,
        ["errors"] = errors,
        ["error_count"] = errors.Count,
        ["event_counts"] = counts,
    };
}
""",
}

_DATA_SCHEMA_INFER_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Инференс схемы данных: типы полей выводятся из значений строк —
# первый шаг динамического ETL, когда структура входа заранее неизвестна.
async def run(args, state):
    rows = args.get("rows") or [
        {"sku": "A-1", "price": 100.5, "qty": 3, "active": True},
        {"sku": "B-2", "price": 250.5, "qty": 5, "active": False},
        {"sku": "C-3", "price": 80.5, "qty": 1, "active": True},
    ]

    def kind_of(value) -> str:
        if isinstance(value, bool):
            return "boolean"
        if isinstance(value, int):
            return "integer"
        if isinstance(value, float):
            return "number"
        if isinstance(value, str):
            return "string"
        if isinstance(value, list):
            return "array"
        if isinstance(value, dict):
            return "object"
        return "null"

    fields: dict[str, dict] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        for key, value in row.items():
            kind = kind_of(value)
            entry = fields.setdefault(key, {"field": key, "kinds": {}, "present": 0})
            entry["kinds"][kind] = entry["kinds"].get(kind, 0) + 1
            entry["present"] += 1
    schema = []
    for key in sorted(fields):
        entry = fields[key]
        kinds = entry["kinds"]
        dominant = sorted(kinds, key=lambda kind: (-kinds[kind], kind))[0]
        schema.append({
            "field": key,
            "type": dominant,
            "present": entry["present"],
            "consistent": len(kinds) == 1,
        })
    state["schema_fields"] = len(schema)
    return {"fields": schema, "rows_scanned": len(rows), "consistent": all(item["consistent"] for item in schema)}
""",
    "javascript": """// Инференс схемы данных: типы полей выводятся из значений строк —
// первый шаг динамического ETL, когда структура входа заранее неизвестна.
async function run(args, state) {
  const rows = args.rows || [
    { sku: "A-1", price: 100.5, qty: 3, active: true },
    { sku: "B-2", price: 250.5, qty: 5, active: false },
    { sku: "C-3", price: 80.5, qty: 1, active: true },
  ];
  const kindOf = (value) => {
    if (value === null || value === undefined) return "null";
    if (typeof value === "boolean") return "boolean";
    if (typeof value === "number") return Number.isInteger(value) ? "integer" : "number";
    if (typeof value === "string") return "string";
    if (Array.isArray(value)) return "array";
    return "object";
  };
  const fields = new Map();
  for (const row of rows) {
    if (!row || typeof row !== "object" || Array.isArray(row)) continue;
    for (const [key, value] of Object.entries(row)) {
      const kind = kindOf(value);
      if (!fields.has(key)) fields.set(key, { field: key, kinds: {}, present: 0 });
      const entry = fields.get(key);
      entry.kinds[kind] = (entry.kinds[kind] || 0) + 1;
      entry.present++;
    }
  }
  const schema = [...fields.values()]
    .sort((a, b) => a.field.localeCompare(b.field))
    .map((entry) => {
      const dominant = Object.entries(entry.kinds).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))[0][0];
      return {
        field: entry.field,
        type: dominant,
        present: entry.present,
        consistent: Object.keys(entry.kinds).length === 1,
      };
    });
  state.schema_fields = schema.length;
  return { fields: schema, rows_scanned: rows.length, consistent: schema.every((item) => item.consistent) };
}
""",
    "typescript": """// Инференс схемы данных: типы полей выводятся из значений строк —
// первый шаг динамического ETL, когда структура входа заранее неизвестна.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const rows = (args.rows as Array<Record<string, unknown>>) || [
    { sku: "A-1", price: 100.5, qty: 3, active: true },
    { sku: "B-2", price: 250.5, qty: 5, active: false },
    { sku: "C-3", price: 80.5, qty: 1, active: true },
  ];
  const kindOf = (value: unknown): string => {
    if (value === null || value === undefined) return "null";
    if (typeof value === "boolean") return "boolean";
    if (typeof value === "number") return Number.isInteger(value) ? "integer" : "number";
    if (typeof value === "string") return "string";
    if (Array.isArray(value)) return "array";
    return "object";
  };
  const fields = new Map<string, { field: string; kinds: Record<string, number>; present: number }>();
  for (const row of rows) {
    if (!row || typeof row !== "object" || Array.isArray(row)) continue;
    for (const [key, value] of Object.entries(row)) {
      const kind = kindOf(value);
      if (!fields.has(key)) fields.set(key, { field: key, kinds: {}, present: 0 });
      const entry = fields.get(key)!;
      entry.kinds[kind] = (entry.kinds[kind] || 0) + 1;
      entry.present++;
    }
  }
  const schema = [...fields.values()]
    .sort((a, b) => a.field.localeCompare(b.field))
    .map((entry) => {
      const dominant = Object.entries(entry.kinds).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))[0][0];
      return {
        field: entry.field,
        type: dominant,
        present: entry.present,
        consistent: Object.keys(entry.kinds).length === 1,
      };
    });
  state.schema_fields = schema.length;
  return { fields: schema, rows_scanned: rows.length, consistent: schema.every((item) => item.consistent) };
}
""",
    "go": """package main

import (
    "sort"
)

// Инференс схемы данных: типы полей выводятся из значений строк.
func run(args map[string]any, state map[string]any) (any, error) {
    rows, ok := args["rows"].([]any)
    if !ok || len(rows) == 0 {
        rows = []any{
            map[string]any{"sku": "A-1", "price": 100.5, "qty": 3.0, "active": true},
            map[string]any{"sku": "B-2", "price": 250.5, "qty": 5.0, "active": false},
            map[string]any{"sku": "C-3", "price": 80.5, "qty": 1.0, "active": true},
        }
    }
    kindOf := func(value any) string {
        switch typed := value.(type) {
        case bool:
            return "boolean"
        case float64:
            if typed == float64(int64(typed)) {
                return "integer"
            }
            return "number"
        case string:
            return "string"
        case []any:
            return "array"
        case map[string]any:
            return "object"
        }
        return "null"
    }
    type fieldInfo struct {
        kinds   map[string]int
        present int
    }
    fields := map[string]*fieldInfo{}
    for _, raw := range rows {
        row, _ := raw.(map[string]any)
        if row == nil {
            continue
        }
        for key, value := range row {
            kind := kindOf(value)
            entry, exists := fields[key]
            if !exists {
                entry = &fieldInfo{kinds: map[string]int{}}
                fields[key] = entry
            }
            entry.kinds[kind]++
            entry.present++
        }
    }
    keys := []string{}
    for key := range fields {
        keys = append(keys, key)
    }
    sort.Strings(keys)
    schema := []any{}
    allConsistent := true
    for _, key := range keys {
        entry := fields[key]
        dominant := ""
        best := -1
        kindNames := []string{}
        for kind := range entry.kinds {
            kindNames = append(kindNames, kind)
        }
        sort.Strings(kindNames)
        for _, kind := range kindNames {
            if entry.kinds[kind] > best {
                best = entry.kinds[kind]
                dominant = kind
            }
        }
        consistent := len(entry.kinds) == 1
        if !consistent {
            allConsistent = false
        }
        schema = append(schema, map[string]any{
            "field":      key,
            "type":       dominant,
            "present":    entry.present,
            "consistent": consistent,
        })
    }
    state["schema_fields"] = len(schema)
    return map[string]any{
        "fields":       schema,
        "rows_scanned": len(rows),
        "consistent":   allConsistent,
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Инференс схемы данных: типы полей выводятся из значений строк.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    List<object?> rows;
    if (args.TryGetValue("rows", out var raw) && raw is List<object?> typed && typed.Count > 0)
    {
        rows = typed;
    }
    else
    {
        rows = new List<object?>
        {
            new Dictionary<string, object?> { ["sku"] = "A-1", ["price"] = 100.5, ["qty"] = 3, ["active"] = true },
            new Dictionary<string, object?> { ["sku"] = "B-2", ["price"] = 250.5, ["qty"] = 5, ["active"] = false },
            new Dictionary<string, object?> { ["sku"] = "C-3", ["price"] = 80.5, ["qty"] = 1, ["active"] = true },
        };
    }
    static string KindOf(object? value) => value switch
    {
        null => "null",
        bool => "boolean",
        int or long => "integer",
        double or float or decimal => "number",
        string => "string",
        System.Text.Json.JsonElement el => el.ValueKind switch
        {
            System.Text.Json.JsonValueKind.True or System.Text.Json.JsonValueKind.False => "boolean",
            System.Text.Json.JsonValueKind.Number => "number",
            System.Text.Json.JsonValueKind.String => "string",
            System.Text.Json.JsonValueKind.Array => "array",
            System.Text.Json.JsonValueKind.Object => "object",
            _ => "null",
        },
        List<object?> => "array",
        Dictionary<string, object?> => "object",
        _ => "object",
    };
    var fields = new Dictionary<string, Dictionary<string, object?>>();
    foreach (var item in rows)
    {
        if (item is not Dictionary<string, object?> row) continue;
        foreach (var pair in row)
        {
            var kind = KindOf(pair.Value);
            if (!fields.TryGetValue(pair.Key, out var entry))
            {
                entry = new Dictionary<string, object?>
                {
                    ["kinds"] = new Dictionary<string, int>(),
                    ["present"] = 0,
                };
                fields[pair.Key] = entry;
            }
            var kinds = (Dictionary<string, int>)entry["kinds"]!;
            kinds[kind] = kinds.TryGetValue(kind, out var current) ? current + 1 : 1;
            entry["present"] = (int)entry["present"]! + 1;
        }
    }
    var schema = new List<Dictionary<string, object?>>();
    var allConsistent = true;
    foreach (var key in fields.Keys.OrderBy(k => k))
    {
        var entry = fields[key];
        var kinds = (Dictionary<string, int>)entry["kinds"]!;
        var dominant = kinds.OrderByDescending(kv => kv.Value).ThenBy(kv => kv.Key).First().Key;
        var consistent = kinds.Count == 1;
        if (!consistent) allConsistent = false;
        schema.Add(new Dictionary<string, object?>
        {
            ["field"] = key,
            ["type"] = dominant,
            ["present"] = entry["present"],
            ["consistent"] = consistent,
        });
    }
    state["schema_fields"] = schema.Count;
    return new Dictionary<string, object?>
    {
        ["fields"] = schema,
        ["rows_scanned"] = rows.Count,
        ["consistent"] = allConsistent,
    };
}
""",
}


_NETWORKLE_CREATE_CONTACT_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Создание контакта в NETWORKLE из входящих данных: вебхук формы или письмо
# превращается в карточку с тегами и атрибутами — без ручного ввода.
async def run(args, state):
    contact = args.get("contact") or {
        "name": "Анна Смирнова",
        "email": "ann@example.com",
        "phone": "+79001234567",
        "company": "ООО Вектор",
        "source": "форма на сайте",
    }
    if not str(contact.get("name") or "").strip():
        raise ValueError("contact.name обязателен")
    created = await networkle.create_entity(
        entity_type="contact",
        name=str(contact["name"]),
        description="Создано flow из источника: " + str(contact.get("source") or "не указан"),
        attributes={
            "email": contact.get("email"),
            "phone": contact.get("phone"),
            "company": contact.get("company"),
        },
        tags=["flow-auto", "inbound"],
    )
    entity_obj = created.get("entity") or {}
    entity_id = entity_obj.get("entity_id") or created.get("entity_id") or created.get("id")
    state["networkle_contact_id"] = entity_id
    return {
        "entity_id": entity_id,
        "name": contact["name"],
        "created": entity_id is not None,
        "raw_keys": sorted(created.keys()) if isinstance(created, dict) else [],
    }
""",
    "javascript": """// Создание контакта в NETWORKLE из входящих данных: вебхук формы или письмо
// превращается в карточку с тегами и атрибутами — без ручного ввода.
async function run(args, state) {
  const contact = args.contact || {
    name: "Анна Смирнова",
    email: "ann@example.com",
    phone: "+79001234567",
    company: "ООО Вектор",
    source: "форма на сайте",
  };
  if (!String(contact.name || "").trim()) throw new Error("contact.name обязателен");
  const created = await networkle.create_entity({
    entity_type: "contact",
    name: String(contact.name),
    description: "Создано flow из источника: " + String(contact.source || "не указан"),
    attributes: {
      email: contact.email,
      phone: contact.phone,
      company: contact.company,
    },
    tags: ["flow-auto", "inbound"],
  });
  const entityObj = created.entity || {};
  const entityId = entityObj.entity_id || created.entity_id || created.id;
  state.networkle_contact_id = entityId;
  return {
    entity_id: entityId,
    name: contact.name,
    created: entityId != null,
    raw_keys: Object.keys(created).sort(),
  };
}
""",
    "typescript": """// Создание контакта в NETWORKLE из входящих данных: вебхук формы или письмо
// превращается в карточку с тегами и атрибутами — без ручного ввода.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const contact = (args.contact as Record<string, string>) || {
    name: "Анна Смирнова",
    email: "ann@example.com",
    phone: "+79001234567",
    company: "ООО Вектор",
    source: "форма на сайте",
  };
  if (!String(contact.name || "").trim()) throw new Error("contact.name обязателен");
  const created = await networkle.create_entity({
    entity_type: "contact",
    name: String(contact.name),
    description: "Создано flow из источника: " + String(contact.source || "не указан"),
    attributes: {
      email: contact.email,
      phone: contact.phone,
      company: contact.company,
    },
    tags: ["flow-auto", "inbound"],
  }) as Record<string, unknown>;
  const entityObj = created.entity || {};
  const entityId = entityObj.entity_id || created.entity_id || created.id;
  state.networkle_contact_id = entityId;
  return {
    entity_id: entityId,
    name: contact.name,
    created: entityId != null,
    raw_keys: Object.keys(created).sort(),
  };
}
""",
    "go": """package main

import (
    "fmt"
    "sort"
    "strings"
)

// Создание контакта в NETWORKLE из входящих данных — без ручного ввода.
func run(args map[string]any, state map[string]any) (any, error) {
    contact, ok := args["contact"].(map[string]any)
    if !ok || len(contact) == 0 {
        contact = map[string]any{
            "name":    "Анна Смирнова",
            "email":   "ann@example.com",
            "phone":   "+79001234567",
            "company": "ООО Вектор",
            "source":  "форма на сайте",
        }
    }
    name, _ := contact["name"].(string)
    if strings.TrimSpace(name) == "" {
        return nil, fmt.Errorf("contact.name обязателен")
    }
    source, _ := contact["source"].(string)
    if source == "" {
        source = "не указан"
    }
    created, err := networkle.CreateEntity(map[string]any{
        "entity_type": "contact",
        "name":        name,
        "description": "Создано flow из источника: " + source,
        "attributes": map[string]any{
            "email":   contact["email"],
            "phone":   contact["phone"],
            "company": contact["company"],
        },
        "tags": []any{"flow-auto", "inbound"},
    })
    if err != nil {
        return nil, err
    }
    createdObj, _ := created.(map[string]any)
    entityObj, _ := createdObj["entity"].(map[string]any)
    entityID, _ := entityObj["entity_id"].(string)
    if entityID == "" {
        entityID, _ = createdObj["entity_id"].(string)
    }
    if entityID == "" {
        entityID, _ = createdObj["id"].(string)
    }
    keys := []string{}
    for key := range createdObj {
        keys = append(keys, key)
    }
    sort.Strings(keys)
    state["networkle_contact_id"] = entityID
    return map[string]any{
        "entity_id": entityID,
        "name":      name,
        "created":   entityID != "",
        "raw_keys":  keys,
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Создание контакта в NETWORKLE из входящих данных — без ручного ввода.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    Dictionary<string, object?> contact;
    if (args.TryGetValue("contact", out var raw) && raw is Dictionary<string, object?> typed && typed.Count > 0)
    {
        contact = typed;
    }
    else
    {
        contact = new Dictionary<string, object?>
        {
            ["name"] = "Анна Смирнова",
            ["email"] = "ann@example.com",
            ["phone"] = "+79001234567",
            ["company"] = "ООО Вектор",
            ["source"] = "форма на сайте",
        };
    }
    var name = contact.TryGetValue("name", out var n) ? n?.ToString() ?? "" : "";
    if (name.Trim().Length == 0) throw new InvalidOperationException("contact.name обязателен");
    var source = contact.TryGetValue("source", out var s) ? s?.ToString() ?? "" : "";
    if (source.Length == 0) source = "не указан";
    var created = (Dictionary<string, object?>)(await networkle.CreateEntity(new Dictionary<string, object?>
    {
        ["entity_type"] = "contact",
        ["name"] = name,
        ["description"] = "Создано flow из источника: " + source,
        ["attributes"] = new Dictionary<string, object?>
        {
            ["email"] = contact.TryGetValue("email", out var e) ? e : null,
            ["phone"] = contact.TryGetValue("phone", out var p) ? p : null,
            ["company"] = contact.TryGetValue("company", out var c) ? c : null,
        },
        ["tags"] = new List<object?> { "flow-auto", "inbound" },
    }))!;
    string? entityId = null;
    if (created.TryGetValue("entity", out var entRaw) && entRaw is Dictionary<string, object?> entObj
        && entObj.TryGetValue("entity_id", out var nestedId) && nestedId is string nestedStr && nestedStr.Length > 0)
    {
        entityId = nestedStr;
    }
    if (entityId is null)
    {
        entityId = created.TryGetValue("entity_id", out var eid) ? eid?.ToString() : created.TryGetValue("id", out var id2) ? id2?.ToString() : null;
    }
    state["networkle_contact_id"] = entityId;
    return new Dictionary<string, object?>
    {
        ["entity_id"] = entityId,
        ["name"] = name,
        ["created"] = entityId is not null,
        ["raw_keys"] = created.Keys.OrderBy(k => k).ToList(),
    };
}
""",
}

_WORKTRACKER_TASK_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Постановка задачи человеку из flow: автоматика доводит до точки,
# где нужен человек, — и создаёт WorkItem с контекстом вместо молчаливого стопа.
async def run(args, state):
    task = args.get("task") or {
        "title": "Проверить контрагента ООО Вектор",
        "description": "Flow собрал заявку: 500 единиц, 12 400 руб. Нужна проверка перед отгрузкой.",
        "priority": "high",
        "labels": ["flow-auto", "verification"],
    }
    if not str(task.get("title") or "").strip():
        raise ValueError("task.title обязателен")
    created = await worktracker.create_manual_task(
        title=str(task["title"]),
        description=str(task.get("description") or ""),
        priority=str(task.get("priority") or "normal"),
        labels=list(task.get("labels") or []),
    )
    item_id = (
        created.get("work_item_id")
        or created.get("item_id")
        or created.get("id")
        or (created.get("item") or {}).get("work_item_id") if isinstance(created, dict) else None
    )
    state["work_item_id"] = item_id
    return {
        "work_item_id": item_id,
        "title": task["title"],
        "created": item_id is not None,
        "raw_keys": sorted(created.keys()) if isinstance(created, dict) else [],
    }
""",
    "javascript": """// Постановка задачи человеку из flow: автоматика доводит до точки,
// где нужен человек, — и создаёт WorkItem с контекстом вместо молчаливого стопа.
async function run(args, state) {
  const task = args.task || {
    title: "Проверить контрагента ООО Вектор",
    description: "Flow собрал заявку: 500 единиц, 12 400 руб. Нужна проверка перед отгрузкой.",
    priority: "high",
    labels: ["flow-auto", "verification"],
  };
  if (!String(task.title || "").trim()) throw new Error("task.title обязателен");
  const created = await worktracker.create_manual_task({
    title: String(task.title),
    description: String(task.description || ""),
    priority: String(task.priority || "normal"),
    labels: task.labels || [],
  });
  const entityId = created.work_item_id || created.item_id || created.id
    || (created.item && created.item.work_item_id) || null;
  state.work_item_id = entityId;
  return {
    work_item_id: entityId,
    title: task.title,
    created: entityId != null,
    raw_keys: Object.keys(created).sort(),
  };
}
""",
    "typescript": """// Постановка задачи человеку из flow: автоматика доводит до точки,
// где нужен человек, — и создаёт WorkItem с контекстом вместо молчаливого стопа.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const task = (args.task as Record<string, unknown>) || {
    title: "Проверить контрагент ООО Вектор",
    description: "Flow собрал заявку: 500 единиц, 12 400 руб. Нужна проверка перед отгрузкой.",
    priority: "high",
    labels: ["flow-auto", "verification"],
  };
  if (!String(task.title || "").trim()) throw new Error("task.title обязателен");
  const created = await worktracker.create_manual_task({
    title: String(task.title),
    description: String(task.description || ""),
    priority: String(task.priority || "normal"),
    labels: (task.labels as string[]) || [],
  }) as Record<string, unknown>;
  const item = created.item as Record<string, unknown> | undefined;
  const entityId = created.work_item_id || created.item_id || created.id || item?.work_item_id || null;
  state.work_item_id = entityId;
  return {
    work_item_id: entityId,
    title: task.title,
    created: entityId != null,
    raw_keys: Object.keys(created).sort(),
  };
}
""",
    "go": """package main

import (
    "fmt"
    "sort"
    "strings"
)

// Постановка задачи человеку из flow — WorkItem с контекстом вместо молчаливого стопа.
func run(args map[string]any, state map[string]any) (any, error) {
    task, ok := args["task"].(map[string]any)
    if !ok || len(task) == 0 {
        task = map[string]any{
            "title":       "Проверить контрагент ООО Вектор",
            "description": "Flow собрал заявку: 500 единиц, 12 400 руб. Нужна проверка перед отгрузкой.",
            "priority":    "high",
            "labels":      []any{"flow-auto", "verification"},
        }
    }
    title, _ := task["title"].(string)
    if strings.TrimSpace(title) == "" {
        return nil, fmt.Errorf("task.title обязателен")
    }
    description, _ := task["description"].(string)
    priority, _ := task["priority"].(string)
    if priority == "" {
        priority = "normal"
    }
    labels, _ := task["labels"].([]any)
    created, err := worktracker.CreateManualTask(map[string]any{
        "title":       title,
        "description": description,
        "priority":    priority,
        "labels":      labels,
    })
    if err != nil {
        return nil, err
    }
    createdObj, _ := created.(map[string]any)
    itemID, _ := createdObj["work_item_id"].(string)
    if itemID == "" {
        itemID, _ = createdObj["item_id"].(string)
    }
    if itemID == "" {
        itemID, _ = createdObj["id"].(string)
    }
    keys := []string{}
    for key := range createdObj {
        keys = append(keys, key)
    }
    sort.Strings(keys)
    state["work_item_id"] = itemID
    return map[string]any{
        "work_item_id": itemID,
        "title":        title,
        "created":      itemID != "",
        "raw_keys":     keys,
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Постановка задачи человеку из flow — WorkItem с контекстом вместо молчаливого стопа.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    Dictionary<string, object?> task;
    if (args.TryGetValue("task", out var raw) && raw is Dictionary<string, object?> typed && typed.Count > 0)
    {
        task = typed;
    }
    else
    {
        task = new Dictionary<string, object?>
        {
            ["title"] = "Проверить контрагент ООО Вектор",
            ["description"] = "Flow собрал заявку: 500 единиц, 12 400 руб. Нужна проверка перед отгрузкой.",
            ["priority"] = "high",
            ["labels"] = new List<object?> { "flow-auto", "verification" },
        };
    }
    var title = task.TryGetValue("title", out var t) ? t?.ToString() ?? "" : "";
    if (title.Trim().Length == 0) throw new InvalidOperationException("task.title обязателен");
    var created = (Dictionary<string, object?>)(await worktracker.CreateManualTask(new Dictionary<string, object?>
    {
        ["title"] = title,
        ["description"] = task.TryGetValue("description", out var d) ? d?.ToString() ?? "" : "",
        ["priority"] = task.TryGetValue("priority", out var p) ? p?.ToString() ?? "normal" : "normal",
        ["labels"] = task.TryGetValue("labels", out var l) ? l : new List<object?>(),
    }))!;
    string? itemId = null;
    foreach (var key in new[] { "work_item_id", "item_id", "id" })
    {
        if (created.TryGetValue(key, out var v) && v is string s && s.Length > 0) { itemId = s; break; }
    }
    state["work_item_id"] = itemId;
    return new Dictionary<string, object?>
    {
        ["work_item_id"] = itemId,
        ["title"] = title,
        ["created"] = itemId is not null,
        ["raw_keys"] = created.Keys.OrderBy(k => k).ToList(),
    };
}
""",
}

_WIKI_PUBLISH_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Публикация отчёта в wiki: flow собирает данные, рендерит markdown
# и создаёт страницу в базе знаний — регламенты, отчёты, протоколы
# перестают теряться в чатах.
async def run(args, state):
    report = args.get("report") or {
        "title": "Еженедельный отчёт по продажам",
        "sections": [
            {"heading": "Итоги недели", "body": "Продажи выросли на 12% к прошлой неделе."},
            {"heading": "Топ регион", "body": "Москва — 45% оборота, рост третью неделю подряд."},
        ],
    }
    lines = ["# " + str(report["title"]), ""]
    for section in report.get("sections") or []:
        lines.append("## " + str(section.get("heading") or ""))
        lines.append("")
        lines.append(str(section.get("body") or ""))
        lines.append("")
    markdown = "\\n".join(lines)
    created = await wiki.create_page(
        title=str(report["title"]),
        markdown=markdown,
    )
    page_id = created.get("wiki_page_id") or created.get("page_id") or created.get("id")
    state["wiki_page_id"] = page_id
    return {
        "wiki_page_id": page_id,
        "title": report["title"],
        "sections": len(report.get("sections") or []),
        "markdown_chars": len(markdown),
        "created": page_id is not None,
        "raw_keys": sorted(created.keys()) if isinstance(created, dict) else [],
    }
""",
    "javascript": """// Публикация отчёта в wiki: flow собирает данные, рендерит markdown
// и создаёт страницу в базе знаний — регламенты и отчёты не теряются в чатах.
async function run(args, state) {
  const report = args.report || {
    title: "Еженедельный отчёт по продажам",
    sections: [
      { heading: "Итоги недели", body: "Продажи выросли на 12% к прошлой неделе." },
      { heading: "Топ регион", body: "Москва — 45% оборота, рост третью неделю подряд." },
    ],
  };
  const lines = ["# " + String(report.title), ""];
  for (const section of report.sections || []) {
    lines.push("## " + String(section.heading || ""));
    lines.push("");
    lines.push(String(section.body || ""));
    lines.push("");
  }
  const markdown = lines.join("\\n");
  const created = await wiki.create_page({
    title: String(report.title),
    markdown,
  });
  const pageId = created.wiki_page_id || created.page_id || created.id;
  state.wiki_page_id = pageId;
  return {
    wiki_page_id: pageId,
    title: report.title,
    sections: (report.sections || []).length,
    markdown_chars: markdown.length,
    created: pageId != null,
    raw_keys: Object.keys(created).sort(),
  };
}
""",
    "typescript": """// Публикация отчёта в wiki: flow собирает данные, рендерит markdown
// и создаёт страницу в базе знаний — регламенты и отчёты не теряются в чатах.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const report = (args.report as {
    title: string;
    sections?: Array<{ heading?: string; body?: string }>;
  }) || {
    title: "Еженедельный отчёт по продажам",
    sections: [
      { heading: "Итоги недели", body: "Продажи выросли на 12% к прошлой неделе." },
      { heading: "Топ регион", body: "Москва — 45% оборота, рост третью неделю подряд." },
    ],
  };
  const lines = ["# " + String(report.title), ""];
  for (const section of report.sections || []) {
    lines.push("## " + String(section.heading || ""));
    lines.push("");
    lines.push(String(section.body || ""));
    lines.push("");
  }
  const markdown = lines.join("\\n");
  const created = await wiki.create_page({
    title: String(report.title),
    markdown,
  }) as Record<string, unknown>;
  const pageId = created.wiki_page_id || created.page_id || created.id;
  state.wiki_page_id = pageId;
  return {
    wiki_page_id: pageId,
    title: report.title,
    sections: (report.sections || []).length,
    markdown_chars: markdown.length,
    created: pageId != null,
    raw_keys: Object.keys(created).sort(),
  };
}
""",
    "go": """package main

import (
    "sort"
    "strings"
)

// Публикация отчёта в wiki — регламенты и отчёты не теряются в чатах.
func run(args map[string]any, state map[string]any) (any, error) {
    report, ok := args["report"].(map[string]any)
    if !ok || len(report) == 0 {
        report = map[string]any{
            "title": "Еженедельный отчёт по продажам",
            "sections": []any{
                map[string]any{"heading": "Итоги недели", "body": "Продажи выросли на 12% к прошлой неделе."},
                map[string]any{"heading": "Топ регион", "body": "Москва — 45% оборота, рост третью неделю подряд."},
            },
        }
    }
    title, _ := report["title"].(string)
    lines := []string{"# " + title, ""}
    sections, _ := report["sections"].([]any)
    for _, raw := range sections {
        section, _ := raw.(map[string]any)
        if section == nil {
            continue
        }
        heading, _ := section["heading"].(string)
        body, _ := section["body"].(string)
        lines = append(lines, "## "+heading, "", body, "")
    }
    markdown := strings.Join(lines, "\\n")
    created, err := wiki.CreatePage(map[string]any{
        "title":    title,
        "markdown": markdown,
    })
    if err != nil {
        return nil, err
    }
    createdObj, _ := created.(map[string]any)
    pageID, _ := createdObj["wiki_page_id"].(string)
    if pageID == "" {
        pageID, _ = createdObj["page_id"].(string)
    }
    if pageID == "" {
        pageID, _ = createdObj["id"].(string)
    }
    keys := []string{}
    for key := range createdObj {
        keys = append(keys, key)
    }
    sort.Strings(keys)
    state["wiki_page_id"] = pageID
    return map[string]any{
        "wiki_page_id":  pageID,
        "title":         title,
        "sections":      len(sections),
        "markdown_chars": len([]rune(markdown)),
        "created":       pageID != "",
        "raw_keys":      keys,
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Публикация отчёта в wiki — регламенты и отчёты не теряются в чатах.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    Dictionary<string, object?> report;
    if (args.TryGetValue("report", out var raw) && raw is Dictionary<string, object?> typed && typed.Count > 0)
    {
        report = typed;
    }
    else
    {
        report = new Dictionary<string, object?>
        {
            ["title"] = "Еженедельный отчёт по продажам",
            ["sections"] = new List<object?>
            {
                new Dictionary<string, object?> { ["heading"] = "Итоги недели", ["body"] = "Продажи выросли на 12% к прошлой неделе." },
                new Dictionary<string, object?> { ["heading"] = "Топ регион", ["body"] = "Москва — 45% оборота, рост третью неделю подряд." },
            },
        };
    }
    var title = report.TryGetValue("title", out var t) ? t?.ToString() ?? "" : "";
    var lines = new List<string> { "# " + title, "" };
    var sectionCount = 0;
    if (report.TryGetValue("sections", out var secs) && secs is List<object?> secList)
    {
        foreach (var item in secList)
        {
            if (item is not Dictionary<string, object?> section) continue;
            var heading = section.TryGetValue("heading", out var h) ? h?.ToString() ?? "" : "";
            var body = section.TryGetValue("body", out var b) ? b?.ToString() ?? "" : "";
            lines.Add("## " + heading);
            lines.Add("");
            lines.Add(body);
            lines.Add("");
            sectionCount++;
        }
    }
    var markdown = string.Join("\\n", lines);
    var created = (Dictionary<string, object?>)(await wiki.CreatePage(new Dictionary<string, object?>
    {
        ["title"] = title,
        ["markdown"] = markdown,
    }))!;
    string? pageId = null;
    foreach (var key in new[] { "wiki_page_id", "page_id", "id" })
    {
        if (created.TryGetValue(key, out var v) && v is string s && s.Length > 0) { pageId = s; break; }
    }
    state["wiki_page_id"] = pageId;
    return new Dictionary<string, object?>
    {
        ["wiki_page_id"] = pageId,
        ["title"] = title,
        ["sections"] = sectionCount,
        ["markdown_chars"] = markdown.Length,
        ["created"] = pageId is not null,
        ["raw_keys"] = created.Keys.OrderBy(k => k).ToList(),
    };
}
""",
}


_DATA_FLATTEN_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Плоское представление вложенных структур: API-ответы и JSON-документы
# превращаются в плоский словарь с dot-path ключами — для таблиц,
# csv-экспорта и сравнения версий.
async def run(args, state):
    document = args.get("document") or {
        "order": {
            "id": "A-100",
            "customer": {"name": "Анна", "contacts": {"email": "ann@example.com"}},
            "items": [{"sku": "SKU-1", "qty": 2}],
        },
        "meta": {"source": "webhook"},
    }

    def flatten(node, prefix, out):
        if isinstance(node, dict):
            if not node:
                out[prefix] = {}
            for key, value in node.items():
                path = prefix + "." + str(key) if prefix else str(key)
                flatten(value, path, out)
        elif isinstance(node, list):
            if not node:
                out[prefix] = []
            for index, value in enumerate(node):
                flatten(value, prefix + "[" + str(index) + "]", out)
        else:
            out[prefix] = node

    flat: dict = {}
    flatten(document, "", flat)
    return {
        "flat": dict(sorted(flat.items())),
        "keys": len(flat),
        "has_customer_email": "order.customer.contacts.email" in flat,
        "first_item_qty": flat.get("order.items[0].qty"),
    }
""",
    "javascript": """// Плоское представление вложенных структур: dot-path ключи
// для таблиц, csv-экспорта и сравнения версий документов.
async function run(args, state) {
  const documentData = args.document || {
    order: {
      id: "A-100",
      customer: { name: "Анна", contacts: { email: "ann@example.com" } },
      items: [{ sku: "SKU-1", qty: 2 }],
    },
    meta: { source: "webhook" },
  };
  function flatten(node, prefix, out) {
    if (node !== null && typeof node === "object" && !Array.isArray(node)) {
      const keys = Object.keys(node);
      if (keys.length === 0) out[prefix] = {};
      for (const key of keys) {
        const path = prefix ? prefix + "." + key : key;
        flatten(node[key], path, out);
      }
    } else if (Array.isArray(node)) {
      if (node.length === 0) out[prefix] = [];
      node.forEach((value, index) => flatten(value, prefix + "[" + index + "]", out));
    } else {
      out[prefix] = node;
    }
  }
  const flat = {};
  flatten(documentData, "", flat);
  const sorted = Object.fromEntries(Object.entries(flat).sort(([a], [b]) => a.localeCompare(b)));
  return {
    flat: sorted,
    keys: Object.keys(flat).length,
    has_customer_email: "order.customer.contacts.email" in flat,
    first_item_qty: flat["order.items[0].qty"],
  };
}
""",
    "typescript": """// Плоское представление вложенных структур: dot-path ключи
// для таблиц, csv-экспорта и сравнения версий документов.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const documentData = (args.document as Record<string, unknown>) || {
    order: {
      id: "A-100",
      customer: { name: "Анна", contacts: { email: "ann@example.com" } },
      items: [{ sku: "SKU-1", qty: 2 }],
    },
    meta: { source: "webhook" },
  };
  function flatten(node: unknown, prefix: string, out: Record<string, unknown>): void {
    if (node !== null && typeof node === "object" && !Array.isArray(node)) {
      const keys = Object.keys(node as Record<string, unknown>);
      if (keys.length === 0) out[prefix] = {};
      for (const key of keys) {
        const path = prefix ? prefix + "." + key : key;
        flatten((node as Record<string, unknown>)[key], path, out);
      }
    } else if (Array.isArray(node)) {
      if (node.length === 0) out[prefix] = [];
      node.forEach((value, index) => flatten(value, prefix + "[" + index + "]", out));
    } else {
      out[prefix] = node;
    }
  }
  const flat: Record<string, unknown> = {};
  flatten(documentData, "", flat);
  const sorted = Object.fromEntries(Object.entries(flat).sort(([a], [b]) => a.localeCompare(b)));
  return {
    flat: sorted,
    keys: Object.keys(flat).length,
    has_customer_email: "order.customer.contacts.email" in flat,
    first_item_qty: flat["order.items[0].qty"],
  };
}
""",
    "go": """package main

import "strconv"

func run(args map[string]any, state map[string]any) (any, error) {
    document, ok := args["document"].(map[string]any)
    if !ok || len(document) == 0 {
        document = map[string]any{
            "order": map[string]any{
                "id":       "A-100",
                "customer": map[string]any{"name": "Анна", "contacts": map[string]any{"email": "ann@example.com"}},
                "items":   []any{map[string]any{"sku": "SKU-1", "qty": 2.0}},
            },
            "meta": map[string]any{"source": "webhook"},
        }
    }
    // Плоское представление вложенных структур: dot-path ключи для таблиц и csv.
    var flattenValue func(node any, prefix string, out map[string]any)
    flattenValue = func(node any, prefix string, out map[string]any) {
        switch typed := node.(type) {
        case map[string]any:
            if len(typed) == 0 {
                out[prefix] = map[string]any{}
            }
            for key, value := range typed {
                path := key
                if prefix != "" {
                    path = prefix + "." + key
                }
                flattenValue(value, path, out)
            }
        case []any:
            if len(typed) == 0 {
                out[prefix] = []any{}
            }
            for index, value := range typed {
                flattenValue(value, prefix+"["+strconv.Itoa(index)+"]", out)
            }
        default:
            out[prefix] = node
        }
    }
    flat := map[string]any{}
    flattenValue(document, "", flat)
    _, hasEmail := flat["order.customer.contacts.email"]
    return map[string]any{
        "flat":              flat,
        "keys":              len(flat),
        "has_customer_email": hasEmail,
        "first_item_qty":    flat["order.items[0].qty"],
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    await Task.CompletedTask;
    Dictionary<string, object?> document;
    if (args.TryGetValue("document", out var raw) && raw is Dictionary<string, object?> typed && typed.Count > 0)
    {
        document = typed;
    }
    else
    {
        document = new Dictionary<string, object?>
        {
            ["order"] = new Dictionary<string, object?>
            {
                ["id"] = "A-100",
                ["customer"] = new Dictionary<string, object?>
                {
                    ["name"] = "Анна",
                    ["contacts"] = new Dictionary<string, object?> { ["email"] = "ann@example.com" },
                },
                ["items"] = new List<object?>
                {
                    new Dictionary<string, object?> { ["sku"] = "SKU-1", ["qty"] = 2 },
                },
            },
            ["meta"] = new Dictionary<string, object?> { ["source"] = "webhook" },
        };
    }
    var flat = new Dictionary<string, object?>();
    FlattenValue(document, "", flat);
    var sorted = flat.OrderBy(pair => pair.Key).ToDictionary(pair => pair.Key, pair => pair.Value);
    return new Dictionary<string, object?>
    {
        ["flat"] = sorted,
        ["keys"] = flat.Count,
        ["has_customer_email"] = flat.ContainsKey("order.customer.contacts.email"),
        ["first_item_qty"] = flat.TryGetValue("order.items[0].qty", out var qty) ? qty : null,
    };

    // Плоское представление вложенных структур: dot-path ключи для таблиц и csv.
    static void FlattenValue(object? node, string prefix, Dictionary<string, object?> output)
    {
        if (node is Dictionary<string, object?> obj)
        {
            if (obj.Count == 0) output[prefix] = new Dictionary<string, object?>();
            foreach (var pair in obj)
            {
                var path = prefix.Length > 0 ? prefix + "." + pair.Key : pair.Key;
                FlattenValue(pair.Value, path, output);
            }
        }
        else if (node is List<object?> list)
        {
            if (list.Count == 0) output[prefix] = new List<object?>();
            for (var index = 0; index < list.Count; index++)
            {
                FlattenValue(list[index], prefix + "[" + index + "]", output);
            }
        }
        else
        {
            output[prefix] = node;
        }
    }
}
""",
}

_DATA_HISTOGRAM_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Гистограмма распределения: числовой ряд раскладывается по корзинам —
# форма распределения видна без визуализации, выбросы и сгущения очевидны.
async def run(args, state):
    values = args.get("values") or [12, 15, 18, 22, 25, 25, 28, 31, 35, 42, 55, 61, 78]
    bucket_count = int(args.get("buckets") or 4)
    numbers = [float(value) for value in values]
    low = min(numbers)
    high = max(numbers)
    width = (high - low) / bucket_count if high > low else 1.0
    buckets = []
    for index in range(bucket_count):
        start = low + width * index
        end = start + width
        count = 0
        for number in numbers:
            in_bucket = start <= number < end or (index == bucket_count - 1 and number == high)
            if in_bucket:
                count += 1
        buckets.append({
            "range": str(round(start, 1)) + ".." + str(round(end, 1)),
            "count": count,
        })
    top = max(buckets, key=lambda bucket: bucket["count"])
    return {
        "buckets": buckets,
        "total": len(numbers),
        "top_range": top["range"],
        "top_count": top["count"],
        "counts_sum": sum(bucket["count"] for bucket in buckets),
    }
""",
    "javascript": """// Гистограмма распределения: числовой ряд раскладывается по корзинам —
// форма распределения видна без визуализации.
async function run(args, state) {
  const values = args.values || [12, 15, 18, 22, 25, 25, 28, 31, 35, 42, 55, 61, 78];
  const bucketCount = Number(args.buckets || 4);
  const numbers = values.map(Number);
  const low = Math.min(...numbers);
  const high = Math.max(...numbers);
  const width = high > low ? (high - low) / bucketCount : 1;
  const buckets = [];
  for (let index = 0; index < bucketCount; index++) {
    const start = low + width * index;
    const end = start + width;
    const count = numbers.filter(
      (number) => (number >= start && number < end) || (index === bucketCount - 1 && number === high)
    ).length;
    buckets.push({ range: String(Math.round(start * 10) / 10) + ".." + String(Math.round(end * 10) / 10), count });
  }
  const top = buckets.reduce((best, bucket) => (bucket.count > best.count ? bucket : best), buckets[0]);
  return {
    buckets,
    total: numbers.length,
    top_range: top.range,
    top_count: top.count,
    counts_sum: buckets.reduce((sum, bucket) => sum + bucket.count, 0),
  };
}
""",
    "typescript": """// Гистограмма распределения: числовой ряд раскладывается по корзинам —
// форма распределения видна без визуализации.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const values = (args.values as number[]) || [12, 15, 18, 22, 25, 25, 28, 31, 35, 42, 55, 61, 78];
  const bucketCount = Number(args.buckets || 4);
  const numbers = values.map(Number);
  const low = Math.min(...numbers);
  const high = Math.max(...numbers);
  const width = high > low ? (high - low) / bucketCount : 1;
  const buckets: Array<{ range: string; count: number }> = [];
  for (let index = 0; index < bucketCount; index++) {
    const start = low + width * index;
    const end = start + width;
    const count = numbers.filter(
      (number) => (number >= start && number < end) || (index === bucketCount - 1 && number === high)
    ).length;
    buckets.push({ range: String(Math.round(start * 10) / 10) + ".." + String(Math.round(end * 10) / 10), count });
  }
  const top = buckets.reduce((best, bucket) => (bucket.count > best.count ? bucket : best), buckets[0]);
  return {
    buckets,
    total: numbers.length,
    top_range: top.range,
    top_count: top.count,
    counts_sum: buckets.reduce((sum, bucket) => sum + bucket.count, 0),
  };
}
""",
    "go": """package main

import (
    "fmt"
    "math"
)

// Гистограмма распределения: форма ряда видна без визуализации.
func run(args map[string]any, state map[string]any) (any, error) {
    rawValues, ok := args["values"].([]any)
    if !ok || len(rawValues) == 0 {
        rawValues = []any{12.0, 15.0, 18.0, 22.0, 25.0, 25.0, 28.0, 31.0, 35.0, 42.0, 55.0, 61.0, 78.0}
    }
    numbers := []float64{}
    for _, raw := range rawValues {
        if number, ok := raw.(float64); ok {
            numbers = append(numbers, number)
        }
    }
    bucketCount := 4
    low := numbers[0]
    high := numbers[0]
    for _, number := range numbers {
        if number < low {
            low = number
        }
        if number > high {
            high = number
        }
    }
    width := (high - low) / float64(bucketCount)
    if high == low {
        width = 1.0
    }
    buckets := []any{}
    topCount := 0
    topRange := ""
    countsSum := 0
    for index := 0; index < bucketCount; index++ {
        start := low + width*float64(index)
        end := start + width
        count := 0
        for _, number := range numbers {
            inBucket := (number >= start && number < end) || (index == bucketCount-1 && number == high)
            if inBucket {
                count++
            }
        }
        rangeLabel := fmt.Sprintf("%.1f..%.1f", math.Round(start*10)/10, math.Round(end*10)/10)
        buckets = append(buckets, map[string]any{"range": rangeLabel, "count": count})
        countsSum += count
        if count > topCount {
            topCount = count
            topRange = rangeLabel
        }
    }
    return map[string]any{
        "buckets":    buckets,
        "total":      len(numbers),
        "top_range":  topRange,
        "top_count":  topCount,
        "counts_sum": countsSum,
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Threading.Tasks;

// Гистограмма распределения: форма ряда видна без визуализации.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    await Task.CompletedTask;
    List<object?> rawValues;
    if (args.TryGetValue("values", out var raw) && raw is List<object?> typed && typed.Count > 0)
    {
        rawValues = typed;
    }
    else
    {
        rawValues = new List<object?> { 12.0, 15.0, 18.0, 22.0, 25.0, 25.0, 28.0, 31.0, 35.0, 42.0, 55.0, 61.0, 78.0 };
    }
    var numbers = rawValues.Select(Convert.ToDouble).ToList();
    var bucketCount = 4;
    var low = numbers.Min();
    var high = numbers.Max();
    var width = high > low ? (high - low) / bucketCount : 1.0;
    var buckets = new List<object?>();
    var topCount = 0;
    var topRange = "";
    var countsSum = 0;
    for (var index = 0; index < bucketCount; index++)
    {
        var start = low + width * index;
        var end = start + width;
        var count = numbers.Count(number => (number >= start && number < end) || (index == bucketCount - 1 && number == high));
        var rangeLabel = Math.Round(start, 1).ToString("0.0", CultureInfo.InvariantCulture) + ".."
            + Math.Round(end, 1).ToString("0.0", CultureInfo.InvariantCulture);
        buckets.Add(new Dictionary<string, object?> { ["range"] = rangeLabel, ["count"] = count });
        countsSum += count;
        if (count > topCount)
        {
            topCount = count;
            topRange = rangeLabel;
        }
    }
    return new Dictionary<string, object?>
    {
        ["buckets"] = buckets,
        ["total"] = numbers.Count,
        ["top_range"] = topRange,
        ["top_count"] = topCount,
        ["counts_sum"] = countsSum,
    };
}
""",
}

_TEXT_REGEX_EXTRACT_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Извлечение структурированных данных из свободного текста: emails,
# телефоны и ссылки из писем, заявок и веб-страниц — без LLM, детерминированно.
import re

EMAIL_RE = re.compile(r"[\\w.+-]+@[\\w-]+\\.[\\w.]+")
PHONE_RE = re.compile(r"\\+?\\d[\\d\\s()\\-]{8,}\\d")
URL_RE = re.compile(r"https?://[^\\s]+")


async def run(args, state):
    text = args.get("text") or (
        "Контакты: ann@example.com и sales@company.ru. "
        "Звоните +7 (900) 123-45-67 или 8-800-555-35-35. "
        "Сайт https://example.com/catalog"
    )
    emails = sorted(set(EMAIL_RE.findall(text)))
    phones = sorted(set(match.strip() for match in PHONE_RE.findall(text)))
    urls = sorted(set(URL_RE.findall(text)))
    return {
        "emails": emails,
        "phones": phones,
        "urls": urls,
        "emails_count": len(emails),
        "phones_count": len(phones),
        "urls_count": len(urls),
    }
""",
    "javascript": """// Извлечение emails, телефонов и ссылок из свободного текста — без LLM.
async function run(args, state) {
  const text = args.text ||
    "Контакты: ann@example.com и sales@company.ru. " +
    "Звоните +7 (900) 123-45-67 или 8-800-555-35-35. " +
    "Сайт https://example.com/catalog";
  const emails = [...new Set(text.match(/[\\w.+-]+@[\\w-]+\\.[\\w.]+/g) || [])].sort();
  const phones = [...new Set((text.match(/\\+?\\d[\\d\\s()\\-]{8,}\\d/g) || []).map((item) => item.trim()))].sort();
  const urls = [...new Set(text.match(/https?:\\/\\/[^\\s]+/g) || [])].sort();
  return {
    emails,
    phones,
    urls,
    emails_count: emails.length,
    phones_count: phones.length,
    urls_count: urls.length,
  };
}
""",
    "typescript": """// Извлечение emails, телефонов и ссылок из свободного текста — без LLM.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const text = (args.text as string) ||
    "Контакты: ann@example.com и sales@company.ru. " +
    "Звоните +7 (900) 123-45-67 или 8-800-555-35-35. " +
    "Сайт https://example.com/catalog";
  const emails = [...new Set(text.match(/[\\w.+-]+@[\\w-]+\\.[\\w.]+/g) || [])].sort();
  const phones = [...new Set((text.match(/\\+?\\d[\\d\\s()\\-]{8,}\\d/g) || []).map((item) => item.trim()))].sort();
  const urls = [...new Set(text.match(/https?:\\/\\/[^\\s]+/g) || [])].sort();
  return {
    emails,
    phones,
    urls,
    emails_count: emails.length,
    phones_count: phones.length,
    urls_count: urls.length,
  };
}
""",
    "go": """package main

import (
    "regexp"
    "sort"
    "strings"
)

func run(args map[string]any, state map[string]any) (any, error) {
    text, ok := args["text"].(string)
    if !ok || text == "" {
        text = "Контакты: ann@example.com и sales@company.ru. " +
            "Звоните +7 (900) 123-45-67 или 8-800-555-35-35. " +
            "Сайт https://example.com/catalog"
    }
    // Извлечение emails, телефонов и ссылок из свободного текста — без LLM.
    uniqueSorted := func(items []string) []string {
        seen := map[string]bool{}
        out := []string{}
        for _, item := range items {
            cleaned := strings.TrimSpace(item)
            if !seen[cleaned] {
                seen[cleaned] = true
                out = append(out, cleaned)
            }
        }
        sort.Strings(out)
        return out
    }
    emailRe := regexp.MustCompile(`[\\w.+-]+@[\\w-]+\\.[\\w.]+`)
    phoneRe := regexp.MustCompile(`\\+?\\d[\\d\\s()\\-]{8,}\\d`)
    urlRe := regexp.MustCompile(`https?://[^\\s]+`)
    emails := uniqueSorted(emailRe.FindAllString(text, -1))
    phones := uniqueSorted(phoneRe.FindAllString(text, -1))
    urls := uniqueSorted(urlRe.FindAllString(text, -1))
    return map[string]any{
        "emails":       emails,
        "phones":       phones,
        "urls":         urls,
        "emails_count": len(emails),
        "phones_count": len(phones),
        "urls_count":   len(urls),
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using System.Threading.Tasks;

// Извлечение emails, телефонов и ссылок из свободного текста — без LLM.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    await Task.CompletedTask;
    var text = args.TryGetValue("text", out var raw) && raw is string typed && typed.Length > 0
        ? typed
        : "Контакты: ann@example.com и sales@company.ru. "
            + "Звоните +7 (900) 123-45-67 или 8-800-555-35-35. "
            + "Сайт https://example.com/catalog";
    var emails = Regex.Matches(text, @"[\\w.+-]+@[\\w-]+\\.[\\w.]+").Select(match => match.Value).Distinct().OrderBy(item => item).ToList();
    var phones = Regex.Matches(text, @"\\+?\\d[\\d\\s()\\-]{8,}\\d").Select(match => match.Value.Trim()).Distinct().OrderBy(item => item).ToList();
    var urls = Regex.Matches(text, @"https?://[^\\s]+").Select(match => match.Value).Distinct().OrderBy(item => item).ToList();
    return new Dictionary<string, object?>
    {
        ["emails"] = emails,
        ["phones"] = phones,
        ["urls"] = urls,
        ["emails_count"] = emails.Count,
        ["phones_count"] = phones.Count,
        ["urls_count"] = urls.Count,
    };
}
""",
}

_SYNC_DIGEST_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Дайджест входящих сообщений sync: flow читает ленту и собирает
# сводку по каналам — утренний брифинг, контроль неотвеченных,
# мониторинг активности без ручного пролистывания чатов.
async def run(args, state):
    limit = int(args.get("limit") or 50)
    channels_response = await sync.list_channels()
    channels = channels_response.get("items") or []
    messages = []
    active_channel = None
    if channels:
        active_channel = str(channels[0].get("channel_id") or channels[0].get("id") or "")
    if active_channel:
        response = await sync.list_messages(channel_id=active_channel, limit=limit)
        messages = response.get("items") or []
    else:
        response = {"total": 0}
    by_channel: dict = {}
    for message in messages:
        channel = str(message.get("channel_id") or "unknown")
        by_channel[channel] = by_channel.get(channel, 0) + 1
    summary = [
        {"channel_id": channel, "messages": count}
        for channel, count in sorted(by_channel.items(), key=lambda pair: -pair[1])
    ]
    state["sync_digest_size"] = len(messages)
    return {
        "total": response.get("total"),
        "read": len(messages),
        "channels_listed": len(channels),
        "channels_active": len(by_channel),
        "by_channel": summary,
        "digest_ready": True,
    }
""",
    "javascript": """// Дайджест входящих сообщений sync: сводка по каналам —
// утренний брифинг без ручного пролистывания чатов.
async function run(args, state) {
  const limit = Number(args.limit || 50);
  const channelsResponse = await sync.list_channels();
  const channels = channelsResponse.items || [];
  let messages = [];
  let total = 0;
  const activeChannel = channels.length > 0
    ? String(channels[0].channel_id || channels[0].id || "")
    : "";
  if (activeChannel) {
    const response = await sync.list_messages({ channel_id: activeChannel, limit });
    messages = response.items || [];
    total = response.total;
  }
  const byChannel = {};
  for (const message of messages) {
    const channel = String(message.channel_id || "unknown");
    byChannel[channel] = (byChannel[channel] || 0) + 1;
  }
  const summary = Object.entries(byChannel)
    .map(([channel_id, messagesCount]) => ({ channel_id, messages: messagesCount }))
    .sort((a, b) => b.messages - a.messages);
  state.sync_digest_size = messages.length;
  return {
    total,
    read: messages.length,
    channels_listed: channels.length,
    channels_active: Object.keys(byChannel).length,
    by_channel: summary,
    digest_ready: true,
  };
}
""",
    "typescript": """// Дайджест входящих сообщений sync: сводка по каналам —
// утренний брифинг без ручного пролистывания чатов.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const limit = Number(args.limit || 50);
  const channelsResponse = await sync.list_channels() as {
    items?: Array<{ channel_id?: string; id?: string }>;
  };
  const channels = channelsResponse.items || [];
  let messages: Array<{ channel_id?: string }> = [];
  let total: number | undefined = 0;
  const activeChannel = channels.length > 0
    ? String(channels[0].channel_id || channels[0].id || "")
    : "";
  if (activeChannel) {
    const response = await sync.list_messages({ channel_id: activeChannel, limit }) as {
      items?: Array<{ channel_id?: string }>;
      total?: number;
    };
    messages = response.items || [];
    total = response.total;
  }
  const byChannel: Record<string, number> = {};
  for (const message of messages) {
    const channel = String(message.channel_id || "unknown");
    byChannel[channel] = (byChannel[channel] || 0) + 1;
  }
  const summary = Object.entries(byChannel)
    .map(([channel_id, messagesCount]) => ({ channel_id, messages: messagesCount }))
    .sort((a, b) => b.messages - a.messages);
  state.sync_digest_size = messages.length;
  return {
    total,
    read: messages.length,
    channels_listed: channels.length,
    channels_active: Object.keys(byChannel).length,
    by_channel: summary,
    digest_ready: true,
  };
}
""",
    "go": """package main

import "sort"

// Дайджест входящих сообщений sync: сводка по каналам.
func run(args map[string]any, state map[string]any) (any, error) {
    channelsResponse, err := sync.ListChannels(map[string]any{})
    if err != nil {
        return nil, err
    }
    channelsObj, _ := channelsResponse.(map[string]any)
    channels, _ := channelsObj["items"].([]any)
    messages := []any{}
    total := 0.0
    activeChannel := ""
    if len(channels) > 0 {
        first, _ := channels[0].(map[string]any)
        activeChannel, _ = first["channel_id"].(string)
        if activeChannel == "" {
            activeChannel, _ = first["id"].(string)
        }
    }
    if activeChannel != "" {
        response, err := sync.ListMessages(map[string]any{"channel_id": activeChannel, "limit": 50.0})
        if err != nil {
            return nil, err
        }
        responseObj, _ := response.(map[string]any)
        messages, _ = responseObj["items"].([]any)
        total, _ = responseObj["total"].(float64)
    }
    byChannel := map[string]float64{}
    for _, raw := range messages {
        message, _ := raw.(map[string]any)
        if message == nil {
            continue
        }
        channel, _ := message["channel_id"].(string)
        if channel == "" {
            channel = "unknown"
        }
        byChannel[channel]++
    }
    type channelCount struct {
        channel  string
        messages float64
    }
    pairs := []channelCount{}
    for channel, count := range byChannel {
        pairs = append(pairs, channelCount{channel, count})
    }
    sort.Slice(pairs, func(i, j int) bool { return pairs[i].messages > pairs[j].messages })
    summary := []any{}
    for _, pair := range pairs {
        summary = append(summary, map[string]any{"channel_id": pair.channel, "messages": pair.messages})
    }
    state["sync_digest_size"] = len(messages)
    return map[string]any{
        "total":           total,
        "read":            len(messages),
        "channels_listed": len(channels),
        "channels_active": len(byChannel),
        "by_channel":      summary,
        "digest_ready":    true,
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Дайджест входящих сообщений sync: сводка по каналам.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var channelsResponse = (Dictionary<string, object?>)(await sync.ListChannels(new Dictionary<string, object?>()))!;
    var channels = channelsResponse.TryGetValue("items", out var chRaw) && chRaw is List<object?> chItems ? chItems : new List<object?>();
    var messages = new List<object?>();
    object? total = 0;
    var activeChannel = "";
    if (channels.Count > 0 && channels[0] is Dictionary<string, object?> firstChannel)
    {
        activeChannel = firstChannel.TryGetValue("channel_id", out var chId) ? chId?.ToString() ?? "" : "";
        if (activeChannel.Length == 0)
        {
            activeChannel = firstChannel.TryGetValue("id", out var idRaw) ? idRaw?.ToString() ?? "" : "";
        }
    }
    if (activeChannel.Length > 0)
    {
        var response = (Dictionary<string, object?>)(await sync.ListMessages(new Dictionary<string, object?>
        {
            ["channel_id"] = activeChannel,
            ["limit"] = 50,
        }))!;
        messages = response.TryGetValue("items", out var itemsRaw) && itemsRaw is List<object?> items ? items : new List<object?>();
        total = response.TryGetValue("total", out var totalRaw) ? totalRaw : 0;
    }
    var byChannel = new Dictionary<string, int>();
    foreach (var raw in messages)
    {
        if (raw is not Dictionary<string, object?> message) continue;
        var channel = message.TryGetValue("channel_id", out var ch) ? ch?.ToString() ?? "unknown" : "unknown";
        if (channel.Length == 0) channel = "unknown";
        byChannel[channel] = byChannel.GetValueOrDefault(channel) + 1;
    }
    var summary = byChannel
        .OrderByDescending(pair => pair.Value)
        .Select(pair => (object?)new Dictionary<string, object?> { ["channel_id"] = pair.Key, ["messages"] = pair.Value })
        .ToList();
    state["sync_digest_size"] = messages.Count;
    return new Dictionary<string, object?>
    {
        ["total"] = total,
        ["read"] = messages.Count,
        ["channels_listed"] = channels.Count,
        ["channels_active"] = byChannel.Count,
        ["by_channel"] = summary,
        ["digest_ready"] = true,
    };
}
""",
}


_DATA_MOVING_AVERAGE_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Скользящее среднее сглаживает шум ряда: тренд продаж, нагрузки,
# метрик виден без случайных выбросов отдельных точек.
async def run(args, state):
    values = args.get("values") or [10, 12, 15, 14, 18, 22, 25]
    window = int(args.get("window") or 3)
    numbers = [float(value) for value in values]
    smoothed = []
    for index in range(len(numbers) - window + 1):
        chunk = numbers[index:index + window]
        smoothed.append({
            "index": index + window - 1,
            "average": round(sum(chunk) / window, 2),
        })
    return {
        "smoothed": smoothed,
        "points": len(smoothed),
        "first_average": smoothed[0]["average"] if smoothed else None,
        "last_average": smoothed[-1]["average"] if smoothed else None,
        "source_points": len(numbers),
    }
""",
    "javascript": """// Скользящее среднее сглаживает шум ряда: тренд виден без выбросов.
async function run(args, state) {
  const values = args.values || [10, 12, 15, 14, 18, 22, 25];
  const window = Number(args.window || 3);
  const numbers = values.map(Number);
  const smoothed = [];
  for (let index = 0; index <= numbers.length - window; index++) {
    const chunk = numbers.slice(index, index + window);
    const average = Math.round((chunk.reduce((sum, value) => sum + value, 0) / window) * 100) / 100;
    smoothed.push({ index: index + window - 1, average });
  }
  return {
    smoothed,
    points: smoothed.length,
    first_average: smoothed.length > 0 ? smoothed[0].average : null,
    last_average: smoothed.length > 0 ? smoothed[smoothed.length - 1].average : null,
    source_points: numbers.length,
  };
}
""",
    "typescript": """// Скользящее среднее сглаживает шум ряда: тренд виден без выбросов.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const values = (args.values as number[]) || [10, 12, 15, 14, 18, 22, 25];
  const window = Number(args.window || 3);
  const numbers = values.map(Number);
  const smoothed: Array<{ index: number; average: number }> = [];
  for (let index = 0; index <= numbers.length - window; index++) {
    const chunk = numbers.slice(index, index + window);
    const average = Math.round((chunk.reduce((sum, value) => sum + value, 0) / window) * 100) / 100;
    smoothed.push({ index: index + window - 1, average });
  }
  return {
    smoothed,
    points: smoothed.length,
    first_average: smoothed.length > 0 ? smoothed[0].average : null,
    last_average: smoothed.length > 0 ? smoothed[smoothed.length - 1].average : null,
    source_points: numbers.length,
  };
}
""",
    "go": """package main

import "math"

// Скользящее среднее сглаживает шум ряда: тренд виден без выбросов.
func run(args map[string]any, state map[string]any) (any, error) {
    rawValues, ok := args["values"].([]any)
    if !ok || len(rawValues) == 0 {
        rawValues = []any{10.0, 12.0, 15.0, 14.0, 18.0, 22.0, 25.0}
    }
    numbers := []float64{}
    for _, raw := range rawValues {
        if number, ok := raw.(float64); ok {
            numbers = append(numbers, number)
        }
    }
    window := 3
    smoothed := []any{}
    for index := 0; index+window <= len(numbers); index++ {
        sum := 0.0
        for offset := 0; offset < window; offset++ {
            sum += numbers[index+offset]
        }
        average := math.Round(sum/float64(window)*100) / 100
        smoothed = append(smoothed, map[string]any{"index": index + window - 1, "average": average})
    }
    var firstAverage any
    var lastAverage any
    if len(smoothed) > 0 {
        firstAverage = smoothed[0].(map[string]any)["average"]
        lastAverage = smoothed[len(smoothed)-1].(map[string]any)["average"]
    }
    return map[string]any{
        "smoothed":       smoothed,
        "points":         len(smoothed),
        "first_average":  firstAverage,
        "last_average":   lastAverage,
        "source_points":  len(numbers),
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Скользящее среднее сглаживает шум ряда: тренд виден без выбросов.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    await Task.CompletedTask;
    var rawValues = args.TryGetValue("values", out var raw) && raw is List<object?> typed && typed.Count > 0
        ? typed
        : new List<object?> { 10.0, 12.0, 15.0, 14.0, 18.0, 22.0, 25.0 };
    var numbers = rawValues.Select(Convert.ToDouble).ToList();
    var window = 3;
    var smoothed = new List<object?>();
    for (var index = 0; index + window <= numbers.Count; index++)
    {
        var sum = 0.0;
        for (var offset = 0; offset < window; offset++)
        {
            sum += numbers[index + offset];
        }
        var average = Math.Round(sum / window * 100) / 100;
        smoothed.Add(new Dictionary<string, object?> { ["index"] = index + window - 1, ["average"] = average });
    }
    object? firstAverage = null;
    object? lastAverage = null;
    if (smoothed.Count > 0)
    {
        firstAverage = ((Dictionary<string, object?>)smoothed[0]!)["average"];
        lastAverage = ((Dictionary<string, object?>)smoothed[^1]!)["average"];
    }
    return new Dictionary<string, object?>
    {
        ["smoothed"] = smoothed,
        ["points"] = smoothed.Count,
        ["first_average"] = firstAverage,
        ["last_average"] = lastAverage,
        ["source_points"] = numbers.Count,
    };
}
""",
}

_TEXT_TEMPLATE_RENDER_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Рендеринг шаблонов с подстановкой значений: письма, уведомления,
# документы из данных flow. Отсутствующие ключи собираются в отчёт —
# письмо не уходит с пустым именем или битым плейсхолдером.
async def run(args, state):
    template = args.get("template") or "Здравствуйте, {{name}}! Ваш заказ {{order}} на сумму {{total}} руб. готов к выдаче."
    values = args.get("values") or {"name": "Анна", "order": "A-100", "total": "12400"}
    rendered = str(template)
    used = []
    missing = []
    cursor = 0
    while cursor < len(rendered):
        start = rendered.find("{{", cursor)
        if start == -1:
            break
        end = rendered.find("}}", start)
        if end == -1:
            break
        key = rendered[start + 2:end].strip()
        if key in values:
            rendered = rendered[:start] + str(values[key]) + rendered[end + 2:]
            if key not in used:
                used.append(key)
            cursor = start + len(str(values[key]))
        else:
            if key not in missing:
                missing.append(key)
            cursor = end + 2
    return {
        "rendered": rendered,
        "used": sorted(used),
        "missing": sorted(missing),
        "complete": len(missing) == 0,
        "placeholders_resolved": len(used),
    }
""",
    "javascript": """// Рендеринг шаблонов: отсутствующие ключи в отчёте — письмо не уйдёт битым.
async function run(args, state) {
  const template = args.template || "Здравствуйте, {{name}}! Ваш заказ {{order}} на сумму {{total}} руб. готов к выдаче.";
  const values = args.values || { name: "Анна", order: "A-100", total: "12400" };
  let rendered = String(template);
  const used = new Set();
  const missing = new Set();
  const pattern = /\\{\\{\\s*([^{}]+?)\\s*\\}\\}/g;
  rendered = rendered.replace(pattern, (match, key) => {
    const cleanKey = key.trim();
    if (cleanKey in values) {
      used.add(cleanKey);
      return String(values[cleanKey]);
    }
    missing.add(cleanKey);
    return match;
  });
  return {
    rendered,
    used: [...used].sort(),
    missing: [...missing].sort(),
    complete: missing.size === 0,
    placeholders_resolved: used.size,
  };
}
""",
    "typescript": """// Рендеринг шаблонов: отсутствующие ключи в отчёте — письмо не уйдёт битым.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const template = (args.template as string) || "Здравствуйте, {{name}}! Ваш заказ {{order}} на сумму {{total}} руб. готов к выдаче.";
  const values = (args.values as Record<string, unknown>) || { name: "Анна", order: "A-100", total: "12400" };
  let rendered = String(template);
  const used = new Set<string>();
  const missing = new Set<string>();
  const pattern = /\\{\\{\\s*([^{}]+?)\\s*\\}\\}/g;
  rendered = rendered.replace(pattern, (match, key) => {
    const cleanKey = String(key).trim();
    if (cleanKey in values) {
      used.add(cleanKey);
      return String(values[cleanKey]);
    }
    missing.add(cleanKey);
    return match;
  });
  return {
    rendered,
    used: [...used].sort(),
    missing: [...missing].sort(),
    complete: missing.size === 0,
    placeholders_resolved: used.size,
  };
}
""",
    "go": """package main

import (
    "regexp"
    "sort"
    "strings"
)

// Рендеринг шаблонов: отсутствующие ключи в отчёте — письмо не уйдёт битым.
func run(args map[string]any, state map[string]any) (any, error) {
    template, ok := args["template"].(string)
    if !ok || template == "" {
        template = "Здравствуйте, {{name}}! Ваш заказ {{order}} на сумму {{total}} руб. готов к выдаче."
    }
    values, ok := args["values"].(map[string]any)
    if !ok || len(values) == 0 {
        values = map[string]any{"name": "Анна", "order": "A-100", "total": "12400"}
    }
    pattern := regexp.MustCompile(`\\{\\{\\s*([^{}]+?)\\s*\\}\\}`)
    usedSet := map[string]bool{}
    missingSet := map[string]bool{}
    rendered := pattern.ReplaceAllStringFunc(template, func(match string) string {
        inner := pattern.FindStringSubmatch(match)
        if len(inner) < 2 {
            return match
        }
        key := strings.TrimSpace(inner[1])
        if value, exists := values[key]; exists {
            usedSet[key] = true
            if text, ok := value.(string); ok {
                return text
            }
            return ""
        }
        missingSet[key] = true
        return match
    })
    used := []string{}
    for key := range usedSet {
        used = append(used, key)
    }
    missing := []string{}
    for key := range missingSet {
        missing = append(missing, key)
    }
    sort.Strings(used)
    sort.Strings(missing)
    return map[string]any{
        "rendered":              rendered,
        "used":                  used,
        "missing":               missing,
        "complete":              len(missing) == 0,
        "placeholders_resolved": len(used),
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using System.Threading.Tasks;

// Рендеринг шаблонов: отсутствующие ключи в отчёте — письмо не уйдёт битым.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    await Task.CompletedTask;
    var template = args.TryGetValue("template", out var templateRaw) && templateRaw is string typedTemplate && typedTemplate.Length > 0
        ? typedTemplate
        : "Здравствуйте, {{name}}! Ваш заказ {{order}} на сумму {{total}} руб. готов к выдаче.";
    var values = args.TryGetValue("values", out var valuesRaw) && valuesRaw is Dictionary<string, object?> typedValues && typedValues.Count > 0
        ? typedValues
        : new Dictionary<string, object?> { ["name"] = "Анна", ["order"] = "A-100", ["total"] = "12400" };
    var used = new HashSet<string>();
    var missing = new HashSet<string>();
    var rendered = Regex.Replace(template, @"\\{\\{\\s*([^{}]+?)\\s*\\}\\}", match =>
    {
        var key = match.Groups[1].Value.Trim();
        if (values.TryGetValue(key, out var value))
        {
            used.Add(key);
            return value?.ToString() ?? "";
        }
        missing.Add(key);
        return match.Value;
    });
    return new Dictionary<string, object?>
    {
        ["rendered"] = rendered,
        ["used"] = used.OrderBy(item => item).ToList(),
        ["missing"] = missing.OrderBy(item => item).ToList(),
        ["complete"] = missing.Count == 0,
        ["placeholders_resolved"] = used.Count,
    };
}
""",
}

_DATA_TOP_N_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Парето-анализ топ-N: какие позиции дают основную долю суммы.
# Накопленная доля показывает, где проходит граница 80% — классика
# ассортиментного и клиентского анализа.
async def run(args, state):
    items = args.get("items") or [
        {"name": "Товар A", "revenue": 5000},
        {"name": "Товар B", "revenue": 3200},
        {"name": "Товар C", "revenue": 1800},
        {"name": "Товар D", "revenue": 900},
        {"name": "Товар E", "revenue": 400},
    ]
    top_n = int(args.get("top") or 3)
    rows = sorted(items, key=lambda row: -float(row.get("revenue") or 0))
    total = sum(float(row.get("revenue") or 0) for row in rows)
    cumulative = 0.0
    top = []
    for row in rows[:top_n]:
        share = float(row.get("revenue") or 0) / total if total else 0.0
        cumulative += share
        top.append({
            "name": row.get("name"),
            "revenue": row.get("revenue"),
            "share": round(share, 4),
        })
    rest_revenue = total - sum(float(row.get("revenue") or 0) for row in rows[:top_n])
    return {
        "top": top,
        "total": total,
        "top_cumulative_share": round(cumulative, 4),
        "rest_revenue": rest_revenue,
        "positions": len(rows),
    }
""",
    "javascript": """// Парето-анализ топ-N: накопленная доля показывает границу 80%.
async function run(args, state) {
  const items = args.items || [
    { name: "Товар A", revenue: 5000 },
    { name: "Товар B", revenue: 3200 },
    { name: "Товар C", revenue: 1800 },
    { name: "Товар D", revenue: 900 },
    { name: "Товар E", revenue: 400 },
  ];
  const topN = Number(args.top || 3);
  const rows = [...items].sort((a, b) => Number(b.revenue || 0) - Number(a.revenue || 0));
  const total = rows.reduce((sum, row) => sum + Number(row.revenue || 0), 0);
  let cumulative = 0;
  const top = rows.slice(0, topN).map((row) => {
    const share = total ? Number(row.revenue || 0) / total : 0;
    cumulative += share;
    return { name: row.name, revenue: row.revenue, share: Math.round(share * 10000) / 10000 };
  });
  const restRevenue = total - rows.slice(0, topN).reduce((sum, row) => sum + Number(row.revenue || 0), 0);
  return {
    top,
    total,
    top_cumulative_share: Math.round(cumulative * 10000) / 10000,
    rest_revenue: restRevenue,
    positions: rows.length,
  };
}
""",
    "typescript": """// Парето-анализ топ-N: накопленная доля показывает границу 80%.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const items = (args.items as Array<{ name: string; revenue: number }>) || [
    { name: "Товар A", revenue: 5000 },
    { name: "Товар B", revenue: 3200 },
    { name: "Товар C", revenue: 1800 },
    { name: "Товар D", revenue: 900 },
    { name: "Товар E", revenue: 400 },
  ];
  const topN = Number(args.top || 3);
  const rows = [...items].sort((a, b) => Number(b.revenue || 0) - Number(a.revenue || 0));
  const total = rows.reduce((sum, row) => sum + Number(row.revenue || 0), 0);
  let cumulative = 0;
  const top = rows.slice(0, topN).map((row) => {
    const share = total ? Number(row.revenue || 0) / total : 0;
    cumulative += share;
    return { name: row.name, revenue: row.revenue, share: Math.round(share * 10000) / 10000 };
  });
  const restRevenue = total - rows.slice(0, topN).reduce((sum, row) => sum + Number(row.revenue || 0), 0);
  return {
    top,
    total,
    top_cumulative_share: Math.round(cumulative * 10000) / 10000,
    rest_revenue: restRevenue,
    positions: rows.length,
  };
}
""",
    "go": """package main

import (
    "math"
    "sort"
)

// Парето-анализ топ-N: накопленная доля показывает границу 80%.
func run(args map[string]any, state map[string]any) (any, error) {
    items, ok := args["items"].([]any)
    if !ok || len(items) == 0 {
        items = []any{
            map[string]any{"name": "Товар A", "revenue": 5000.0},
            map[string]any{"name": "Товар B", "revenue": 3200.0},
            map[string]any{"name": "Товар C", "revenue": 1800.0},
            map[string]any{"name": "Товар D", "revenue": 900.0},
            map[string]any{"name": "Товар E", "revenue": 400.0},
        }
    }
    topN := 3
    rows := []map[string]any{}
    for _, raw := range items {
        if row, ok := raw.(map[string]any); ok {
            rows = append(rows, row)
        }
    }
    sort.Slice(rows, func(i, j int) bool {
        left, _ := rows[i]["revenue"].(float64)
        right, _ := rows[j]["revenue"].(float64)
        return left > right
    })
    total := 0.0
    for _, row := range rows {
        revenue, _ := row["revenue"].(float64)
        total += revenue
    }
    cumulative := 0.0
    top := []any{}
    topRevenue := 0.0
    for index, row := range rows {
        if index >= topN {
            break
        }
        revenue, _ := row["revenue"].(float64)
        share := 0.0
        if total > 0 {
            share = revenue / total
        }
        cumulative += share
        topRevenue += revenue
        top = append(top, map[string]any{
            "name":    row["name"],
            "revenue": row["revenue"],
            "share":   math.Round(share*10000) / 10000,
        })
    }
    return map[string]any{
        "top":                  top,
        "total":                total,
        "top_cumulative_share": math.Round(cumulative*10000) / 10000,
        "rest_revenue":         total - topRevenue,
        "positions":            len(rows),
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Парето-анализ топ-N: накопленная доля показывает границу 80%.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    await Task.CompletedTask;
    var items = args.TryGetValue("items", out var raw) && raw is List<object?> typed && typed.Count > 0
        ? typed
        : new List<object?>
        {
            new Dictionary<string, object?> { ["name"] = "Товар A", ["revenue"] = 5000.0 },
            new Dictionary<string, object?> { ["name"] = "Товар B", ["revenue"] = 3200.0 },
            new Dictionary<string, object?> { ["name"] = "Товар C", ["revenue"] = 1800.0 },
            new Dictionary<string, object?> { ["name"] = "Товар D", ["revenue"] = 900.0 },
            new Dictionary<string, object?> { ["name"] = "Товар E", ["revenue"] = 400.0 },
        };
    var topN = 3;
    var rows = items
        .OfType<Dictionary<string, object?>>()
        .OrderByDescending(row => row.TryGetValue("revenue", out var revenue) ? Convert.ToDouble(revenue) : 0.0)
        .ToList();
    var total = rows.Sum(row => row.TryGetValue("revenue", out var revenue) ? Convert.ToDouble(revenue) : 0.0);
    var cumulative = 0.0;
    var topRevenue = 0.0;
    var top = new List<object?>();
    foreach (var row in rows.Take(topN))
    {
        var revenue = row.TryGetValue("revenue", out var value) ? Convert.ToDouble(value) : 0.0;
        var share = total > 0 ? revenue / total : 0.0;
        cumulative += share;
        topRevenue += revenue;
        top.Add(new Dictionary<string, object?>
        {
            ["name"] = row.TryGetValue("name", out var name) ? name : null,
            ["revenue"] = row.TryGetValue("revenue", out var rev) ? rev : null,
            ["share"] = Math.Round(share, 4),
        });
    }
    return new Dictionary<string, object?>
    {
        ["top"] = top,
        ["total"] = total,
        ["top_cumulative_share"] = Math.Round(cumulative, 4),
        ["rest_revenue"] = total - topRevenue,
        ["positions"] = rows.Count,
    };
}
""",
}

_DATA_COMPARE_PERIODS_CODE: dict[CapabilityLanguage, str] = {
    "python": """# Сравнение периодов: текущий против предыдущего с дельтой и ростом
# в процентах — неделя к неделе, месяц к месяцу. Деление на ноль
# предыдущего периода обработано честно, а не молчаливым сбоем.
async def run(args, state):
    metrics = args.get("metrics") or {
        "revenue": {"current": 12400, "previous": 10000},
        "orders": {"current": 45, "previous": 50},
        "refunds": {"current": 2, "previous": 0},
    }
    report = []
    growing = 0
    for name in sorted(metrics.keys()):
        pair = metrics[name]
        current = float(pair.get("current") or 0)
        previous = float(pair.get("previous") or 0)
        delta = current - previous
        growth = round(delta / previous * 100, 1) if previous != 0 else None
        if delta > 0:
            growing += 1
        report.append({
            "metric": name,
            "current": current,
            "previous": previous,
            "delta": delta,
            "growth_percent": growth,
        })
    return {
        "report": report,
        "metrics_count": len(report),
        "growing": growing,
        "has_zero_base": any(row["growth_percent"] is None for row in report),
    }
""",
    "javascript": """// Сравнение периодов: дельта и рост % — деление на ноль обработано честно.
async function run(args, state) {
  const metrics = args.metrics || {
    revenue: { current: 12400, previous: 10000 },
    orders: { current: 45, previous: 50 },
    refunds: { current: 2, previous: 0 },
  };
  const report = [];
  let growing = 0;
  for (const name of Object.keys(metrics).sort()) {
    const pair = metrics[name];
    const current = Number(pair.current || 0);
    const previous = Number(pair.previous || 0);
    const delta = current - previous;
    const growth = previous !== 0 ? Math.round((delta / previous) * 1000) / 10 : null;
    if (delta > 0) growing++;
    report.push({ metric: name, current, previous, delta, growth_percent: growth });
  }
  return {
    report,
    metrics_count: report.length,
    growing,
    has_zero_base: report.some((row) => row.growth_percent === null),
  };
}
""",
    "typescript": """// Сравнение периодов: дельта и рост % — деление на ноль обработано честно.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const metrics = (args.metrics as Record<string, { current: number; previous: number }>) || {
    revenue: { current: 12400, previous: 10000 },
    orders: { current: 45, previous: 50 },
    refunds: { current: 2, previous: 0 },
  };
  const report: Array<Record<string, unknown>> = [];
  let growing = 0;
  for (const name of Object.keys(metrics).sort()) {
    const pair = metrics[name];
    const current = Number(pair.current || 0);
    const previous = Number(pair.previous || 0);
    const delta = current - previous;
    const growth = previous !== 0 ? Math.round((delta / previous) * 1000) / 10 : null;
    if (delta > 0) growing++;
    report.push({ metric: name, current, previous, delta, growth_percent: growth });
  }
  return {
    report,
    metrics_count: report.length,
    growing,
    has_zero_base: report.some((row) => row.growth_percent === null),
  };
}
""",
    "go": """package main

import (
    "math"
    "sort"
)

// Сравнение периодов: дельта и рост % — деление на ноль обработано честно.
func run(args map[string]any, state map[string]any) (any, error) {
    metrics, ok := args["metrics"].(map[string]any)
    if !ok || len(metrics) == 0 {
        metrics = map[string]any{
            "revenue": map[string]any{"current": 12400.0, "previous": 10000.0},
            "orders":  map[string]any{"current": 45.0, "previous": 50.0},
            "refunds": map[string]any{"current": 2.0, "previous": 0.0},
        }
    }
    names := []string{}
    for name := range metrics {
        names = append(names, name)
    }
    sort.Strings(names)
    report := []any{}
    growing := 0
    hasZeroBase := false
    for _, name := range names {
        pair, _ := metrics[name].(map[string]any)
        current, _ := pair["current"].(float64)
        previous, _ := pair["previous"].(float64)
        delta := current - previous
        var growth any
        if previous != 0 {
            growth = math.Round(delta/previous*1000) / 10
        } else {
            hasZeroBase = true
        }
        if delta > 0 {
            growing++
        }
        report = append(report, map[string]any{
            "metric":         name,
            "current":        current,
            "previous":       previous,
            "delta":          delta,
            "growth_percent": growth,
        })
    }
    return map[string]any{
        "report":         report,
        "metrics_count":  len(report),
        "growing":        growing,
        "has_zero_base":  hasZeroBase,
    }, nil
}
""",
    "csharp": """using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Сравнение периодов: дельта и рост % — деление на ноль обработано честно.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    await Task.CompletedTask;
    var metrics = args.TryGetValue("metrics", out var raw) && raw is Dictionary<string, object?> typed && typed.Count > 0
        ? typed
        : new Dictionary<string, object?>
        {
            ["revenue"] = new Dictionary<string, object?> { ["current"] = 12400.0, ["previous"] = 10000.0 },
            ["orders"] = new Dictionary<string, object?> { ["current"] = 45.0, ["previous"] = 50.0 },
            ["refunds"] = new Dictionary<string, object?> { ["current"] = 2.0, ["previous"] = 0.0 },
        };
    var report = new List<object?>();
    var growing = 0;
    var hasZeroBase = false;
    foreach (var name in metrics.Keys.OrderBy(key => key))
    {
        if (metrics[name] is not Dictionary<string, object?> pair) continue;
        var current = pair.TryGetValue("current", out var cur) ? Convert.ToDouble(cur) : 0.0;
        var previous = pair.TryGetValue("previous", out var prev) ? Convert.ToDouble(prev) : 0.0;
        var delta = current - previous;
        double? growth = previous != 0 ? Math.Round(delta / previous * 1000) / 10 : null;
        if (growth is null) hasZeroBase = true;
        if (delta > 0) growing++;
        report.Add(new Dictionary<string, object?>
        {
            ["metric"] = name,
            ["current"] = current,
            ["previous"] = previous,
            ["delta"] = delta,
            ["growth_percent"] = growth,
        });
    }
    return new Dictionary<string, object?>
    {
        ["report"] = report,
        ["metrics_count"] = report.Count,
        ["growing"] = growing,
        ["has_zero_base"] = hasZeroBase,
    };
}
""",
}


def curated_example_templates(language: CapabilityLanguage) -> list[CodeTemplate]:
    """Curated-примеры библиотеки «Примеры»: проверены живым исполнением на всех языках."""
    return [
        CodeTemplate(
            id=f"{language}-http-post-json",
            name="HTTP POST с JSON-телом",
            description=(
                "POST-запрос с JSON-payload к внешнему API, проверка статуса и разбор ответа. "
                "Базовый паттерн интеграции с вебхуками и REST-сервисами."
            ),
            code=_HTTP_POST_CODE[language],
            category="http",
            node_type="code",
            tags=["http", "post", "json", "api", "popular"],
            language=language,
            parameters_schema=dict(STARTER_PARAMETERS_SCHEMA),
        ),
        CodeTemplate(
            id=f"{language}-files-create-report",
            name="Создать файл-отчёт",
            description=(
                "Создание markdown-файла в хранилище платформы: файл появляется в интерфейсе "
                "пользователя, file_id сохраняется в state для следующих нод."
            ),
            code=_FILES_CREATE_CODE[language],
            category="files",
            node_type="code",
            tags=["files", "create", "markdown", "report"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "title": "Заголовок",
                        "description": "Заголовок markdown-отчёта.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-state-accumulate",
            name="Накопление в state",
            description=(
                "Паттерн накопления элементов в общем состоянии графа: state переживает "
                "переходы между нодами и доступен всем последующим шагам."
            ),
            code=_STATE_ACCUMULATE_CODE[language],
            category="state",
            node_type="code",
            tags=["state", "accumulate", "list"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "item": {
                        "type": "string",
                        "title": "Элемент",
                        "description": "Элемент для добавления в список state.items.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-text-format-markdown",
            name="Форматирование в Markdown",
            description=(
                "LLM-capability text.format_markdown: сырой текст превращается в "
                "структурированный markdown с биллингом платформы."
            ),
            code=_TEXT_MARKDOWN_CODE[language],
            category="text",
            node_type="code",
            tags=["text", "markdown", "llm"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "title": "Текст",
                        "description": "Сырой текст для форматирования.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-rag-knowledge-pipeline",
            name="RAG: база знаний за один прогон",
            description=(
                "Полный цикл работы со знаниями: создать namespace, проиндексировать текст "
                "и найти фрагменты по смыслу. Основа агентов, отвечающих по документам."
            ),
            code=_RAG_PIPELINE_CODE[language],
            category="rag",
            node_type="code",
            tags=["rag", "search", "knowledge", "ingest", "popular"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "namespace": {
                        "type": "string",
                        "title": "Namespace",
                        "description": "Имя базы знаний (создаётся при первом прогоне).",
                    },
                    "text": {
                        "type": "string",
                        "title": "Текст",
                        "description": "Текст для индексации.",
                    },
                    "query": {
                        "type": "string",
                        "title": "Запрос",
                        "description": "Поисковый запрос естественным языком.",
                    },
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-files-read-attached",
            name="Прочитать приложенные файлы",
            description=(
                "Чтение файлов, которые пользователь прикрепил к сессии или создали "
                "предыдущие ноды: file_id из state.files превращаются в тексты."
            ),
            code=_FILES_READ_CODE[language],
            category="files",
            node_type="code",
            tags=["files", "read", "attachments"],
            language=language,
            parameters_schema={"type": "object", "properties": {}, "required": []},
        ),
        CodeTemplate(
            id=f"{language}-llm-complete",
            name="Свободный LLM-запрос",
            description=(
                "Вызов LLM с произвольным prompt и системной инструкцией через llm.complete. "
                "Маршрутизация модели и биллинг — на платформе, ключи в коде не нужны."
            ),
            code=_LLM_COMPLETE_CODE[language],
            category="text",
            node_type="code",
            tags=["llm", "ai", "prompt", "popular"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "prompt": {
                        "type": "string",
                        "title": "Промпт",
                        "description": "Текст запроса к модели. Если пусто — берётся content из state.",
                    },
                    "system": {
                        "type": "string",
                        "title": "Системная инструкция",
                        "description": "Опциональная инструкция, задающая стиль и ограничения ответа.",
                    },
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-text-summarize",
            name="Сжать текст через LLM",
            description=(
                "Суммаризация длинного текста платформенным LLM: ключи моделей и биллинг "
                "на стороне платформы, код ноды остаётся чистым."
            ),
            code=_TEXT_SUMMARIZE_CODE[language],
            category="text",
            node_type="code",
            tags=["text", "llm", "summary", "popular"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "title": "Текст",
                        "description": "Длинный текст для сжатия.",
                    },
                    "instruction": {
                        "type": "string",
                        "title": "Инструкция",
                        "description": "Как сжимать: например «до трёх предложений».",
                    },
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-channel-notify-user",
            name="Сообщение пользователю в чат",
            description=(
                "Отправка сообщения в чат прямо из кода: уведомления о результатах, "
                "кнопки для интерактивного выбора пользователя."
            ),
            code=_CHANNEL_NOTIFY_CODE[language],
            category="messaging",
            node_type="code",
            tags=["channel", "message", "buttons", "hitl"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "title": "Текст",
                        "description": "Текст сообщения пользователю.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-tables-sql-report",
            name="SQL-отчёт в DataTable",
            description=(
                "SQLite-таблица внутри платформы: создание схемы, вставка строк "
                "и агрегирующий SQL-запрос одной нодой. file_id сохраняется в state."
            ),
            code=_TABLES_SQL_CODE[language],
            category="tables",
            node_type="code",
            tags=["tables", "sql", "sqlite", "analytics", "popular"],
            language=language,
            parameters_schema={"type": "object", "properties": {}, "required": []},
        ),
        CodeTemplate(
            id=f"{language}-data-validate-order",
            name="Валидация входящих данных",
            description=(
                "Проверка контракта входа: pydantic/zod или ручная валидация заказа "
                "со структурированными ошибками вместо падения ноды."
            ),
            code=_DATA_VALIDATE_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "validation", "pydantic", "zod", "etl"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "order": {
                        "type": "object",
                        "title": "Заказ",
                        "description": "Объект заказа {customer, items[]}; без входа используется демо-заказ.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-csv-sales-etl",
            name="CSV-разбор со сводкой",
            description=(
                "ETL-паттерн: разбор csv-текста, агрегация по категориям и "
                "markdown-отчёт в файловом хранилище одной нодой."
            ),
            code=_CSV_ETL_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "csv", "etl", "report", "files"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "csv_text": {
                        "type": "string",
                        "title": "CSV-текст",
                        "description": "CSV с колонками category,product,qty; без входа используется демо-набор.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-http-pagination",
            name="Обход пагинации API",
            description=(
                "Выгрузка всех страниц внешнего API: цикл page by page с накоплением "
                "элементов и защитным лимитом — паттерн каталогов и синхронизаций."
            ),
            code=_HTTP_PAGINATION_CODE[language],
            category="http",
            node_type="code",
            tags=["http", "pagination", "api", "sync", "popular"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "title": "URL API",
                        "description": "Базовый URL выгрузки; пример добавляет ?page=N&per_page=3.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-http-retry-backoff",
            name="Retry с backoff",
            description=(
                "Устойчивость к transient-сбоям внешнего API: повторные попытки "
                "с нарастающей паузой и честной ошибкой после исчерпания."
            ),
            code=_HTTP_RETRY_CODE[language],
            category="http",
            node_type="code",
            tags=["http", "retry", "backoff", "resilience"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "title": "URL API",
                        "description": "URL нестабильного endpoint; пример добавляет ?attempt=N.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-data-group-aggregate",
            name="Группировка с агрегацией",
            description=(
                "Аналитика без внешних вызовов: группировка продаж по регионам — "
                "сумма, число сделок, средний чек и ранжирование."
            ),
            code=_DATA_GROUP_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "analytics", "groupby", "aggregation", "popular"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "rows": {
                        "type": "array",
                        "title": "Строки продаж",
                        "description": "Список {region, amount}; без входа используется демо-набор.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-data-dedupe-merge",
            name="Слияние источников с дедупликацией",
            description=(
                "NETWORKLE-паттерн: слияние двух списков контактов по email — "
                "primary выигрывает конфликты, статистика мержа в результате."
            ),
            code=_DATA_DEDUPE_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "merge", "dedupe", "networkle", "sync"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "primary": {
                        "type": "array",
                        "title": "Primary-контакты",
                        "description": "Приоритетный список {email, name, phone}; выигрывает конфликты.",
                    },
                    "secondary": {
                        "type": "array",
                        "title": "Secondary-контакты",
                        "description": "Дополняющий список; конфликтующие email пропускаются.",
                    },
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-data-markdown-report",
            name="Markdown-отчёт из метрик",
            description=(
                "Рендер человекочитаемого отчёта: markdown-таблица метрик "
                "с трендами — заготовка для файлов, wiki и уведомлений."
            ),
            code=_DATA_MARKDOWN_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "markdown", "report", "metrics"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "metrics": {
                        "type": "array",
                        "title": "Метрики",
                        "description": "Список {name, value, delta}; без входа используется демо-набор.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-files-roundtrip",
            name="Файловый roundtrip",
            description=(
                "Полный цикл файлового хранилища: создание файла, чтение байтов "
                "через files.get_bytes, декодирование base64 и разбор содержимого."
            ),
            code=_FILES_ROUNDTRIP_CODE[language],
            category="files",
            node_type="code",
            tags=["files", "base64", "roundtrip", "storage", "popular"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "content": {
                        "type": "string",
                        "title": "Содержимое файла",
                        "description": "Текст для записи; без входа используется демо-csv.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-json-transform-nested",
            name="Вложенный JSON в плоские строки",
            description=(
                "Разворачивание заказов с позициями в табличный вид — подготовка "
                "данных для таблиц, csv-экспорта и систем без вложенности."
            ),
            code=_JSON_TRANSFORM_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "json", "transform", "flatten", "etl"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "orders": {
                        "type": "array",
                        "title": "Заказы",
                        "description": "Список {order_id, customer, items[]}; без входа демо-набор.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-tables-crud-full",
            name="DataTable: полный CRUD",
            description=(
                "Жизненный цикл таблицы: создание, вставка с row_ids, обновление "
                "строки, удаление и проверка остатка — основа инвентаризации."
            ),
            code=_TABLES_CRUD_CODE[language],
            category="tables",
            node_type="code",
            tags=["tables", "sql", "crud", "inventory", "popular"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {},
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-llm-extract-json",
            name="LLM-извлечение с валидацией",
            description=(
                "Продакшн-паттерн LLM: строгий разбор JSON-ответа модели "
                "с детерминированным fallback — модели нельзя доверять слепо."
            ),
            code=_LLM_EXTRACT_CODE[language],
            category="llm",
            node_type="code",
            tags=["llm", "extraction", "json", "validation", "fallback"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "source": {
                        "type": "string",
                        "title": "Исходный текст",
                        "description": "Текст для извлечения; без входа используется демо-заказ.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-data-csv-write",
            name="Генерация CSV с экранированием",
            description=(
                "Экспортный путь: строки данных в csv-текст с экранированием "
                "по RFC 4180 и сохранением в файловое хранилище."
            ),
            code=_CSV_WRITE_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "csv", "export", "files", "etl"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "rows": {
                        "type": "array",
                        "title": "Строки данных",
                        "description": "Список {sku, name, qty}; без входа используется демо-набор.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-tables-sql-join",
            name="SQL JOIN двух таблиц",
            description=(
                "Связанные данные в DataTable: заказы и клиенты, JOIN с группировкой "
                "и агрегацией — основа аналитических выгрузок."
            ),
            code=_TABLES_JOIN_CODE[language],
            category="tables",
            node_type="code",
            tags=["tables", "sql", "join", "analytics"],
            language=language,
            parameters_schema={"type": "object", "properties": {}, "required": []},
        ),
        CodeTemplate(
            id=f"{language}-files-grep-search",
            name="Поиск по содержимому файлов",
            description=(
                "Discovery-паттерн: создание заметок и files.grep по подстроке "
                "с glob-фильтром имени — нода находит ранее созданные артефакты."
            ),
            code=_FILES_GREP_CODE[language],
            category="files",
            node_type="code",
            tags=["files", "grep", "search", "discovery"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "needle": {
                        "type": "string",
                        "title": "Строка поиска",
                        "description": "Подстрока для поиска; без входа — демо-запрос.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-data-resilient-pipeline",
            name="Устойчивая пакетная обработка",
            description=(
                "Сбой одного элемента не роняет пакет: ошибки собираются с контекстом, "
                "валидные результаты доезжают — паттерн ETL и интеграций."
            ),
            code=_DATA_RESILIENT_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "etl", "errors", "resilience", "batch"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "items": {
                        "type": "array",
                        "title": "Элементы пакета",
                        "description": "Список {sku, qty, price}; без входа демо-набор с битыми записями.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-http-parallel-batch",
            name="Параллельные HTTP-запросы",
            description=(
                "Конкурентная загрузка нескольких страниц API через gather/Promise.all/"
                "goroutines/Task.WhenAll — ускорение выгрузок в разы."
            ),
            code=_HTTP_PARALLEL_CODE[language],
            category="http",
            node_type="code",
            tags=["http", "parallel", "concurrency", "performance", "popular"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "title": "URL API",
                        "description": "Базовый URL выгрузки; пример добавляет ?page=N&per_page=3.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-tables-schema-discovery",
            name="Интроспекция DataTable",
            description=(
                "Адаптивная нода: список таблиц файла и чтение схемы колонок — "
                "работа с заранее неизвестной структурой данных."
            ),
            code=_TABLES_DISCOVERY_CODE[language],
            category="tables",
            node_type="code",
            tags=["tables", "schema", "introspection", "discovery"],
            language=language,
            parameters_schema={"type": "object", "properties": {}, "required": []},
        ),
        CodeTemplate(
            id=f"{language}-data-normalize-input",
            name="Нормализация входных данных",
            description=(
                "Каноническая форма контактов: email lowercase, телефон к цифрам, "
                "имя с единым регистром — первый шаг интеграций перед dedupe."
            ),
            code=_DATA_NORMALIZE_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "normalize", "etl", "validation", "networkle"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "contacts": {
                        "type": "array",
                        "title": "Контакты",
                        "description": "Список {name, email, phone}; без входа демо-набор.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-data-unflatten-rows",
            name="Плоские строки во вложенность",
            description=(
                "Обратная операция к разворачиванию: табличная выгрузка сворачивается "
                "в заказы с позициями — для систем с иерархическим API."
            ),
            code=_DATA_UNFLATTEN_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "json", "transform", "nested", "etl"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "rows": {
                        "type": "array",
                        "title": "Плоские строки",
                        "description": "Список {order_id, customer, sku, qty, price}; без входа демо-набор.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-text-chunk-overlap",
            name="Чанкинг текста с перекрытием",
            description=(
                "Разбиение длинного текста на чанки для окна LLM с перекрытием "
                "и границами по предложениям — подготовка контекста для RAG."
            ),
            code=_TEXT_CHUNK_CODE[language],
            category="llm",
            node_type="code",
            tags=["llm", "rag", "chunking", "text", "context"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "title": "Текст",
                        "description": "Длинный текст для разбиения; без входа демо-документ.",
                    },
                    "chunk_size": {
                        "type": "integer",
                        "title": "Размер чанка",
                        "description": "Максимальная длина чанка в символах, по умолчанию 120.",
                    },
                    "overlap": {
                        "type": "integer",
                        "title": "Перекрытие",
                        "description": "Перекрытие соседних чанков, по умолчанию 30.",
                    },
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-files-template-fill",
            name="Документ из шаблона",
            description=(
                "Генерация документа из файла-шаблона: плейсхолдеры заменяются "
                "значениями через files.edit — договоры, письма, отчёты из flow."
            ),
            code=_FILES_TEMPLATE_FILL_CODE[language],
            category="files",
            node_type="code",
            tags=["files", "template", "edit", "document", "generation"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "template": {
                        "type": "string",
                        "title": "Шаблон",
                        "description": "Текст с плейсхолдерами {{key}}; без входа демо-уведомление.",
                    },
                    "values": {
                        "type": "object",
                        "title": "Значения",
                        "description": "Словарь подстановок {key: value}; без входа демо-набор.",
                    },
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-data-time-buckets",
            name="События по календарным дням",
            description=(
                "Группировка событий по дням через вырезание ISO-даты из строки — "
                "без сюрпризов таймзон, когда нужен именно день UTC."
            ),
            code=_DATA_TIME_BUCKETS_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "time", "aggregation", "analytics", "etl"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "events": {
                        "type": "array",
                        "title": "События",
                        "description": "Список {ts, amount}; без входа демо-набор на 3 дня.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-data-pivot-table",
            name="Pivot-таблица с итогами",
            description=(
                "Плоские строки превращаются в матрицу «строка × колонка» с итогами — "
                "формат для Excel-выгрузок и аналитических дашбордов."
            ),
            code=_DATA_PIVOT_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "pivot", "analytics", "report", "etl"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "rows": {
                        "type": "array",
                        "title": "Строки",
                        "description": "Список {region, quarter, amount}; без входа демо-продажи.",
                    },
                    "row_key": {
                        "type": "string",
                        "title": "Ключ строк",
                        "description": "Поле строк матрицы, по умолчанию region.",
                    },
                    "col_key": {
                        "type": "string",
                        "title": "Ключ колонок",
                        "description": "Поле колонок матрицы, по умолчанию quarter.",
                    },
                    "value_key": {
                        "type": "string",
                        "title": "Поле значения",
                        "description": "Суммируемое поле, по умолчанию amount.",
                    },
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-files-list-inventory",
            name="Инвентаризация файлов",
            description=(
                "Аудит хранилища: листинг видимых файлов компании и сводка "
                "по расширениям — перед миграциями и чисткой."
            ),
            code=_FILES_INVENTORY_CODE[language],
            category="files",
            node_type="code",
            tags=["files", "list", "audit", "inventory", "report"],
            language=language,
            parameters_schema={"type": "object", "properties": {}, "required": []},
        ),
        CodeTemplate(
            id=f"{language}-data-diff-compare",
            name="Дельта двух наборов данных",
            description=(
                "Сравнение версий по ключу: добавленные, удалённые и изменённые "
                "записи с полями — синхронизация каталогов и аудит."
            ),
            code=_DATA_DIFF_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "diff", "sync", "audit", "etl"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "old_rows": {
                        "type": "array",
                        "title": "Старая версия",
                        "description": "Строки прежнего набора; без входа демо-каталог.",
                    },
                    "new_rows": {
                        "type": "array",
                        "title": "Новая версия",
                        "description": "Строки нового набора; без входа демо-каталог.",
                    },
                    "key": {
                        "type": "string",
                        "title": "Ключ",
                        "description": "Поле-ключ сравнения, по умолчанию sku.",
                    },
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-llm-classify",
            name="Классификация с fallback",
            description=(
                "Классификация по фиксированным меткам: свободный текст модели "
                "никогда не попадает в enum — точное совпадение или unknown."
            ),
            code=_LLM_CLASSIFY_CODE[language],
            category="llm",
            node_type="code",
            tags=["llm", "classification", "fallback", "enum", "validation"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "title": "Текст обращения",
                        "description": "Что классифицировать; без входа демо-обращение.",
                    },
                    "labels": {
                        "type": "array",
                        "title": "Метки",
                        "description": "Разрешённые метки; без входа sales/support/legal/unknown.",
                    },
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-data-stats-percentiles",
            name="Статистика числового ряда",
            description=(
                "count/sum/min/max/mean/median/p95 — быстрая проверка данных "
                "перед решениями, аномалии видны по разрыву mean и median."
            ),
            code=_DATA_STATS_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "stats", "analytics", "percentile", "median"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "values": {
                        "type": "array",
                        "title": "Числа",
                        "description": "Числовой ряд; без входа демо-набор из 10 значений.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-data-jsonl-parse",
            name="Разбор JSONL с отчётом ошибок",
            description=(
                "Построчный формат ML-датасетов и LLM-выгрузок: битые строки "
                "собираются в отчёт, а не роняют разбор."
            ),
            code=_DATA_JSONL_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "jsonl", "parsing", "etl", "resilient"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "jsonl": {
                        "type": "string",
                        "title": "JSONL-текст",
                        "description": "Построчный JSON; без входа демо-поток с одной битой строкой.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-data-schema-infer",
            name="Инференс схемы данных",
            description=(
                "Типы полей выводятся из значений строк — первый шаг "
                "динамического ETL, когда структура входа заранее неизвестна."
            ),
            code=_DATA_SCHEMA_INFER_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "schema", "inference", "etl", "types"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "rows": {
                        "type": "array",
                        "title": "Строки",
                        "description": "Объекты для инференса; без входа демо-каталог.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-networkle-create-contact",
            name="Создание контакта в NETWORKLE",
            description=(
                "Вебхук формы или письмо превращается в карточку контакта "
                "с тегами и атрибутами — NETWORKLE наполняется без ручного ввода."
            ),
            code=_NETWORKLE_CREATE_CONTACT_CODE[language],
            category="networkle",
            node_type="code",
            tags=["networkle", "contact", "create", "integration", "automation"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "contact": {
                        "type": "object",
                        "title": "Контакт",
                        "description": "name/email/phone/company/source; без входа демо-контакт.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-worktracker-create-task",
            name="Постановка задачи человеку",
            description=(
                "Flow доводит автоматику до точки, где нужен человек, "
                "и создаёт WorkItem с полным контекстом вместо молчаливого стопа."
            ),
            code=_WORKTRACKER_TASK_CODE[language],
            category="worktracker",
            node_type="code",
            tags=["worktracker", "task", "hitl", "create", "integration"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "task": {
                        "type": "object",
                        "title": "Задача",
                        "description": "title/description/priority/labels; без входа демо-задача.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-wiki-publish-report",
            name="Публикация отчёта в wiki",
            description=(
                "Flow рендерит markdown из данных и создаёт страницу "
                "в базе знаний — отчёты и регламенты не теряются в чатах."
            ),
            code=_WIKI_PUBLISH_CODE[language],
            category="wiki",
            node_type="code",
            tags=["wiki", "page", "markdown", "report", "integration"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "report": {
                        "type": "object",
                        "title": "Отчёт",
                        "description": "title + sections[{heading, body}]; без входа демо-отчёт.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-data-flatten",
            name="Flatten вложенных структур",
            description=(
                "Вложенные API-ответы в плоский словарь с dot-path ключами — "
                "для таблиц, csv-экспорта и сравнения версий документов."
            ),
            code=_DATA_FLATTEN_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "flatten", "transform", "etl", "nested"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "document": {
                        "type": "object",
                        "title": "Документ",
                        "description": "Вложенный объект; без входа демо-заказ.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-data-histogram",
            name="Гистограмма распределения",
            description=(
                "Числовой ряд раскладывается по корзинам — форма распределения, "
                "сгущения и выбросы видны без визуализации."
            ),
            code=_DATA_HISTOGRAM_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "histogram", "stats", "distribution", "analytics"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "values": {
                        "type": "array",
                        "title": "Числа",
                        "description": "Числовой ряд; без входа демо-набор.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-text-regex-extract",
            name="Извлечение контактов из текста",
            description=(
                "Emails, телефоны и ссылки из свободного текста писем "
                "и заявок — детерминированно, без расхода токенов LLM."
            ),
            code=_TEXT_REGEX_EXTRACT_CODE[language],
            category="data",
            node_type="code",
            tags=["text", "regex", "extract", "parsing", "contacts"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "title": "Текст",
                        "description": "Свободный текст; без входа демо-письмо с контактами.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-sync-digest",
            name="Дайджест сообщений sync",
            description=(
                "Лента сообщений превращается в сводку по каналам — утренний "
                "брифинг и контроль активности без пролистывания чатов."
            ),
            code=_SYNC_DIGEST_CODE[language],
            category="messaging",
            node_type="code",
            tags=["sync", "messages", "digest", "summary", "integration"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "limit": {
                        "type": "number",
                        "title": "Лимит сообщений",
                        "description": "Сколько последних сообщений читать; по умолчанию 50.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-data-moving-average",
            name="Скользящее среднее",
            description=(
                "Сглаживание шума числового ряда окном — тренд продаж "
                "и метрик виден без случайных выбросов отдельных точек."
            ),
            code=_DATA_MOVING_AVERAGE_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "moving-average", "smoothing", "timeseries", "analytics"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "values": {
                        "type": "array",
                        "title": "Числа",
                        "description": "Числовой ряд; без входа демо-набор.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-text-template-render",
            name="Рендеринг шаблона с отчётом",
            description=(
                "Подстановка {{плейсхолдеров}} в письма и документы: "
                "отсутствующие ключи собираются в отчёт — письмо не уходит битым."
            ),
            code=_TEXT_TEMPLATE_RENDER_CODE[language],
            category="text",
            node_type="code",
            tags=["text", "template", "render", "placeholders", "mail"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "template": {
                        "type": "string",
                        "title": "Шаблон",
                        "description": "Текст с {{плейсхолдерами}}; без входа демо-письмо.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-data-top-n-pareto",
            name="Парето-анализ топ-N",
            description=(
                "Какие позиции дают основную долю суммы: накопленная доля "
                "показывает границу 80% — классика ассортиментного анализа."
            ),
            code=_DATA_TOP_N_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "pareto", "top-n", "analytics", "share"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "items": {
                        "type": "array",
                        "title": "Позиции",
                        "description": "Объекты с name и revenue; без входа демо-ассортимент.",
                    }
                },
                "required": [],
            },
        ),
        CodeTemplate(
            id=f"{language}-data-compare-periods",
            name="Сравнение периодов",
            description=(
                "Текущий период против предыдущего: дельта и рост в процентах, "
                "нулевая база обработана честно, а не молчаливым сбоем."
            ),
            code=_DATA_COMPARE_PERIODS_CODE[language],
            category="data",
            node_type="code",
            tags=["data", "compare", "growth", "periods", "analytics"],
            language=language,
            parameters_schema={
                "type": "object",
                "properties": {
                    "metrics": {
                        "type": "object",
                        "title": "Метрики",
                        "description": "metric → {current, previous}; без входа демо-набор.",
                    }
                },
                "required": [],
            },
        ),
    ]
