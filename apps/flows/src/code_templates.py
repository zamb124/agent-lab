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
