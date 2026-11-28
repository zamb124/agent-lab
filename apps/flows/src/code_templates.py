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
    content = f"# {title}\n\nСформировано code-нодой платформы.\n"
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
  const content = `# ${title}\n\nСформировано code-нодой платформы.\n`;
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
  const content = `# ${title}\n\nСформировано code-нодой платформы.\n`;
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
    content := fmt.Sprintf("# %s\n\nСформировано code-нодой платформы.\n", title)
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
    var content = $"# {title}\n\nСформировано code-нодой платформы.\n";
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
using System.Text.Json;
using System.Threading.Tasks;

// Накопление элементов в state между вызовами ноды.
async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var items = new List<object?>();
    if (state.TryGetValue("items", out var existing) && existing is JsonElement arr
        && arr.ValueKind == JsonValueKind.Array)
    {
        foreach (var element in arr.EnumerateArray())
        {
            items.Add(element);
        }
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
    raw = args.get("text") or "первая задача\nвторая задача\nтретья задача"
    result = await text.format_markdown(text=raw)
    state["formatted_markdown"] = result["markdown"]
    return result
""",
    "javascript": """// Markdown-форматирование через LLM-capability платформы.
async function run(args, state) {
  const raw = args.text || "первая задача\nвторая задача\nтретья задача";
  const result = await text.format_markdown({ text: raw });
  state.formatted_markdown = result.markdown;
  return result;
}
""",
    "typescript": """// Markdown-форматирование через LLM-capability платформы.
async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const raw = (args.text as string) || "первая задача\nвторая задача\nтретья задача";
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
        raw = "первая задача\nвторая задача\nтретья задача"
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
        : "первая задача\nвторая задача\nтретья задача";
    var result = (Dictionary<string, object?>) (await text.FormatMarkdown(new Dictionary<string, object?> {
        ["text"] = raw,
    }))!;
    state["formatted_markdown"] = result["markdown"];
    return result;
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
    ]
