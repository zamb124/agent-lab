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


def is_starter_code(code: str) -> bool:
    """True, если код совпадает с одним из платформенных стартеров (любой язык)."""
    trimmed = code.strip()
    return any(template.strip() == trimmed for template in _STARTER_CODE.values())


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
    ]
