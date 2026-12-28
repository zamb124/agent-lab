"""Build public Linnex adapters from the release tree. No runtime dependencies."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import zipfile
from http.client import HTTPException, HTTPSConnection  # noqa: TID251 - Python 3.9 release host, stdlib only
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, TypedDict
from urllib.parse import quote, unquote, urlencode, urlsplit
from urllib.request import getproxies, proxy_bypass  # noqa: TID251 - stdlib release host proxy settings

if TYPE_CHECKING:  # The release host can still use Python 3.9.
    JsonValue = str | int | float | bool | None | dict[str, "JsonValue"] | list["JsonValue"]


def json_object(data: str | bytes) -> dict[str, JsonValue]:
    return dict(**json.loads(data))


def section(value: JsonValue) -> dict[str, JsonValue]:
    if not isinstance(value, dict):
        raise SystemExit("Expected a JSON object")
    return value


def field(value: JsonValue) -> str:
    if not isinstance(value, str) or not value:
        raise SystemExit("Expected a non-empty JSON string")
    return value


class Version(TypedDict):
    patch: int
    sha256: str


ROOT = Path(__file__).resolve().parents[2]


class Options(argparse.Namespace):
    action: str = "build"
    company: str = ""
    catalog: Path | None = None
    output: Path = ROOT / ".cache/agent-stores"


LOCK = ROOT / "deploy/agent-stores.json"
CLIENTS = json_object((ROOT / "core/identity/mcp_clients.json").read_bytes())
RESOURCE_PATH = field(CLIENTS["resource_path"])
SERVER_CARD_PATH = RESOURCE_PATH + "/server-card"
SERVER_CARD_TYPE = "application/mcp-server-card+json"
OAUTH_PATH = field(CLIENTS["oauth_path"])
HOST = "linnex.io"
AUDIT_SECONDS = 5.5
PROTOCOL = "2025-11-25"
STATELESS = "2026-07-28"
ORIGIN = f"https://{HOST}"
RESOURCE = ORIGIN + RESOURCE_PATH
OAUTH = ORIGIN + OAUTH_PATH
SERVER = json_object((ROOT / "core/identity/mcp_server.json").read_bytes())
DESCRIPTION = field(SERVER["description"])
NAME = "linnex"
REPOSITORY = field(CLIENTS["plugin_repository"])
MARKET = REPOSITORY.rsplit("/", 1)[-1]
SOURCE = REPOSITORY.removeprefix("https://github.com/")
OWNER = {"name": field(SERVER["title"])}
CHANNELS = ("portable", "claude", "cursor", "gemini", "registry")
SCHEMA = "https://agent-plugins.org/schemas/1.0.0"
PROMPT = "Read this Wiki page and the Sync thread. Draft a reply with a link to the decision."
DETAIL = (
    "Ask your agent to find a contract clause, compare it with a decision in project memory "
    "and draft a reply in Sync. Check Wiki, tasks and meetings, compare a store listing "
    "with warehouse stock or estimate a pickup route. Choose exactly what the agent can read. "
    "Review changes in Linnex before they take effect."
)


def vscode_install(scheme: str) -> str:
    query = urlencode({"source": SOURCE, "plugin": NAME})
    uri = f"{scheme}://chat-plugin/install?{query}"
    return "https://vscode.dev/redirect?url=" + quote(uri, safe="")


def editor_resource(name: str) -> str:
    editor = section(section(CLIENTS["editors"])[name])
    query = editor.get("connect_query", "")
    if query not in ("", "?connect=1"):
        raise SystemExit("Invalid editor login option")
    return RESOURCE + str(query)


def public_mcp_links() -> str:
    # GitHub only renders HTTPS links. These links are for the public endpoint
    # exclusively. Private workspace URLs stay in the local editor deep link.
    links: list[str] = []
    for name, entry in section(CLIENTS["editors"]).items():
        editor = section(entry)
        if "web_install" not in editor:
            continue
        config = json.dumps({"url": editor_resource(name)}, separators=(",", ":")).encode()
        payload = base64.b64encode(config) if editor["base64"] else config
        query = urlencode({"name": NAME, "config": payload})
        links.append(f"[{name}]({editor['web_install']}?{query})")
    return " · ".join(links)


class Skill(NamedTuple):
    name: str
    description: str
    content: bytes

    @property
    def proposal(self) -> bool:
        return self.name.startswith("linnex-propose-")

    @property
    def target(self) -> str:
        return self.name.removeprefix("linnex-").removeprefix("propose-").replace("-", "_")


_APPROVAL = """

## Проверка в Linnex

Предложение требует явной просьбы человека и права в текущем подключении. Не расширяйте доступ.
Передайте ссылку `review_url` из ответа только тому, кто запросил действие. Сами не открывайте её и не подтверждайте действие.
Статус `pending_approval` означает, что решение ещё не принято. После ответа пользователя проверьте `action_status`
с тем же `pending_action_id` в этом подключении. Сообщите о применении только при `applied` и проверьте результат.
При отказе, истечении срока или неопределённом результате остановитесь. Не создавайте второе предложение автоматически.
"""


def _skill(path: Path) -> Skill:
    name = path.parent.name
    source = path.read_text(encoding="utf-8")
    prefix = f"---\nname: {name}\ndescription: "
    if (
        not re.fullmatch(r"linnex-[a-z0-9]+(?:-[a-z0-9]+)*", name) or len(name) > 64
        or path.is_symlink() or path.parent.is_symlink() or not source.startswith(prefix)
    ):
        raise SystemExit(f"Invalid skill path or name: {name}")
    description, _, body = source[len(prefix):].partition("\n")
    title, _, purpose = description.partition(". ")
    if not title or not purpose or "|" in description or not body.startswith("---\n"):
        raise SystemExit(f"Expected bilingual skill description: {name}")
    skill = Skill(name, description, source.encode())
    if not skill.proposal:
        return skill
    if f"`{skill.target}`" not in body or "`action_status`" in body:
        raise SystemExit(f"Expected the action name and shared review instructions for {name}")
    return skill._replace(content=(source.rstrip() + _APPROVAL).encode())


_SKILLS = tuple(_skill(path) for path in sorted((ROOT / "deploy/agent-skills").glob("*/SKILL.md")))


def _skill_index(*, proposals: bool) -> str:
    links: list[str] = []
    for skill in _SKILLS:
        if skill.proposal != proposals:
            continue
        title, _, detail = skill.description.partition(". ")
        target = (
            f"`{skill.target}`" if proposals
            else f"[Пример]({ORIGIN}/documentation/mcp-prompts/#{skill.target})"
        )
        links.append(f"| [{title}](plugins/portable/skills/{skill.name}/SKILL.md) | {detail} | {target} |")
    return "\n".join(links)


README = f"""# [Linnex]({ORIGIN}) MCP · RAG, память проекта и работа с командой

**[Подключить агента]({ORIGIN}/documentation/mcp/)** · [English guide]({ORIGIN}/documentation/en/mcp/) · [Шаблоны заданий]({ORIGIN}/documentation/mcp-prompts/) · [Схемы JSON]({ORIGIN}/documentation/mcp-tools.json)

> Найди в договоре срок отгрузки. Сравни его с решением в памяти проекта. Покажи цитату и дату записи.

Для одного договора достаточно доступа к коллекции RAG. Для сравнения выберите ещё и банк памяти.
[Попробовать на примере]({ORIGIN}/documentation/mcp-prompts/#contract_compare) · [Инструкция по памяти]({ORIGIN}/documentation/memory/mcp/)

{DETAIL}

## Подключение · Connect your agent

Install Linnex once, either from your agent’s plugin catalog or from
[Your agents]({OAUTH}/connections) in your Linnex workspace.
For a client that accepts a remote MCP address, use `{RESOURCE}`.
If your company uses its own address, copy the URL from its connection page.

Sign in, check the company and select the actions you want to allow.
Ask your agent to list its permissions with `linnex_help`.
You can [revoke access]({OAUTH}/connections) whenever you like.

## Что можно поручить агенту

В новом чате попросите вспомнить дату отгрузки из памяти проекта. Затем попросите
найти срок в договоре по смыслу и привести цитату со страницей. Для поиска по документам
дайте доступ к выбранной коллекции RAG. Для памяти выберите банк Linnex Memory.

Коллега спрашивает в Sync, почему перенесли релиз. Дайте агенту ссылку на страницу Wiki
и ветку обсуждения. Попросите сверить даты и подготовить ответ со ссылкой на решение.
Перед отправкой вы увидите текст и получателя в [Linnex]({ORIGIN}).

В разделе [«Свои агенты»]({OAUTH}/connections) выберите приложение.
При входе проверьте компанию и укажите, что разрешаете читать.
Для помощника во Flows можно предложить правку инструкции и проверить её на одном вопросе.
Каждое действие, которое меняет данные, вы подтверждаете в Linnex.

## Install · Установка

{public_mcp_links()} · [VS Code]({vscode_install("vscode")}) · [VS Code Insiders]({vscode_install("vscode-insiders")})

| Client · Клиент | Terminal · Терминал |
| --- | --- |
| Codex | `codex plugin marketplace add {REPOSITORY}.git && codex plugin add {NAME}@{MARKET}` |
| Claude Code | `claude plugin marketplace add {SOURCE} && claude plugin install {NAME}@{MARKET}` |
| GitHub Copilot CLI | `copilot plugin marketplace add {SOURCE} && copilot plugin install {NAME}@{MARKET}` |
| Gemini CLI | `gemini extensions install {REPOSITORY}` |

## Выбрать навык · Agent skills

В плагине уже есть все навыки. Если нужен только один, сначала подключите MCP и проверьте доступ.
Из директории проекта можно посмотреть список и установить выбранный навык для своего клиента.

```sh
npx skills add {SOURCE} --list
npx skills add {SOURCE} --skill linnex-contract-compare
```

### Поиск и чтение

Выберите задачу по названию или откройте пример. Те же задания доступны через `prompts/list`.
Если клиент не показывает шаблоны, скопируйте вопрос из примера в чат.

| Навык | When to use | Задание |
| --- | --- | --- |
{_skill_index(proposals=False)}

### Действия с подтверждением

Для каждого действия выдайте отдельное разрешение при подключении. Проверьте адресата, источник
и текст в Linnex. Навык не может принять решение за пользователя. Результат доступен через `action_status`.

| Навык | When to use | Инструмент после входа |
| --- | --- | --- |
{_skill_index(proposals=True)}

[Как выбрать ассистента компании]({ORIGIN}/documentation/mcp/) · [Подключения и отзыв доступа]({OAUTH}/connections)

[Linnex]({ORIGIN}) · [Support]({ORIGIN}/support) · [Privacy]({ORIGIN}/policy) · [Terms]({ORIGIN}/terms)
"""


def encoded(data: object) -> bytes:
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def files(channel: str, version: str) -> dict[str, bytes]:
    http: dict[str, object] = {"type": "http", "url": RESOURCE}
    if channel == "gemini":
        return {
            "gemini-extension.json": encoded(
                {
                    "name": NAME,
                    "version": version,
                    "description": f"{DESCRIPTION} {ORIGIN}",
                    "mcpServers": {NAME: http},
                }
            )
        }
    if channel == "registry":
        return {
            "server.json": encoded(
                {
                    "$schema": "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json",
                    "name": field(CLIENTS["registry_name"]),
                    "title": field(SERVER["title"]),
                    "description": DESCRIPTION,
                    "version": version,
                    "websiteUrl": ORIGIN,
                    "repository": {"url": REPOSITORY, "source": "github"},
                    "remotes": [{"type": "streamable-http", "url": RESOURCE}],
                }
            )
        }
    folder = f"plugins/{channel}"
    manifest: dict[str, object] = {
        "name": NAME,
        "author": {**OWNER, "url": ORIGIN},
        "description": DESCRIPTION,
        "version": version,
        "homepage": ORIGIN,
        "repository": REPOSITORY,
        "license": "Elastic-2.0",
        "keywords": ["rag", "memory", "documents", "wiki", "team-chat", "workflow", "linnex", "mcp"],
    }
    plugin = {"name": NAME, "description": DESCRIPTION, "source": f"./{folder}"}
    market = {
        "name": MARKET,
        "owner": OWNER,
        "metadata": {"description": DESCRIPTION},
        "plugins": [plugin],
    }
    market_path = f".{channel}-plugin/marketplace.json"
    server: dict[str, object] = {"url": RESOURCE}
    mcp_file = ".mcp.json"
    assets = {f"{folder}/assets/icon.png": (ROOT / "desktop/src-tauri/icons/icon.png").read_bytes()}
    manifest_file = f".{channel}-plugin/plugin.json"
    config: dict[str, object] = {}
    for skill in _SKILLS:
        assets[f"{folder}/skills/{skill.name}/SKILL.md"] = skill.content
    if channel == "portable":
        # One Agent Plugins package for Codex, Copilot, VS Code and Antigravity.
        assets[".github/plugin/marketplace.json"] = encoded(market)
        manifest_file = "plugin.json"
        mcp_file = "mcp.json"
        config["$schema"] = f"{SCHEMA}/mcp.schema.json"
        server["type"] = "streamable-http"
        market_path = ".agents/plugins/marketplace.json"
        market = {
            "name": MARKET,
            "interface": {"displayName": "Linnex"},
            "plugins": [
                {
                    "name": NAME,
                    "source": {"source": "local", "path": f"./{folder}"},
                    "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                    "category": "Productivity",
                }
            ],
        }
        manifest["$schema"] = f"{SCHEMA}/plugin.schema.json"
        manifest["extensions"] = {
            "com.openai": {
                "interface": {
                    "displayName": "Linnex",
                    "shortDescription": "Search documents and recall project decisions",
                    "longDescription": DETAIL,
                    "developerName": "Linnex",
                    "category": "Productivity",
                    "websiteURL": ORIGIN,
                    "privacyPolicyURL": ORIGIN + "/policy",
                    "termsOfServiceURL": ORIGIN + "/terms",
                    "supportURL": ORIGIN + "/support",
                    "composerIcon": "./assets/icon.png",
                    "logo": "./assets/icon.png",
                    "defaultPrompt": [PROMPT],
                }
            },
        }
        # Copilot skips a server carrying vendor extensions. OpenAI requires
        # OAuth metadata only for directory review, never in the shared entry.
        auth = {
            "com.openai": {
                "auth": {
                    "type": "oauth",
                    "client": {"mode": "dcr"},
                    "authorizationUrl": OAUTH + "/authorize",
                    "registrationUrl": OAUTH + "/register",
                    "tokenUrl": OAUTH + "/token",
                }
            }
        }
        assets["openai/mcp.json"] = encoded(
            {**config, "mcpServers": {NAME: {**server, "extensions": auth}}}
        )
    elif channel == "cursor":
        server["url"] = editor_resource("Cursor")
        manifest["displayName"] = "Linnex"
        manifest["logo"] = "assets/icon.png"
        mcp_file = "mcp.json"
    elif channel == "claude":
        manifest["privacyPolicyUrl"] = ORIGIN + "/policy"
        server = http
    else:
        raise ValueError(channel)
    return {
        **assets,
        market_path: encoded(market),
        f"{folder}/{manifest_file}": encoded(manifest),
        f"{folder}/{mcp_file}": encoded({**config, "mcpServers": {NAME: server}}),
        f"{folder}/README.md": README.replace("(plugins/portable/skills/", "(skills/").encode(),
        f"{folder}/LICENSE": (ROOT / "LICENSE").read_bytes(),
    }


def fingerprint(payload: dict[str, bytes]) -> str:
    return hashlib.sha256(
        encoded({name: hashlib.sha256(content).hexdigest() for name, content in payload.items()})
    ).hexdigest()


def read_lock(data: str | bytes) -> dict[str, Version]:
    lock: dict[str, Version] = {}
    for name, entry in json_object(data).items():
        item = section(entry)
        patch = item["patch"]
        digest = field(item["sha256"])
        if (
            item.keys() != {"patch", "sha256"}
            or type(patch) is not int
            or patch < 0
            or not re.fullmatch(r"[0-9a-f]{64}", digest)
        ):
            raise SystemExit("Invalid agent package version")
        lock[name] = {"patch": patch, "sha256": digest}
    return lock


def versions(update: bool) -> dict[str, Version]:
    if not re.search(
        rf"(?m)^publicBaseHost: {re.escape(HOST)}$",
        (ROOT / "deploy/helm/agent-lab/values-prod.yaml").read_text(),
    ):
        raise SystemExit("Public host differs from the production chart")
    for path in (RESOURCE_PATH, OAUTH_PATH):
        if not re.fullmatch(r"(?:/[a-z0-9-]+)+", path):
            raise SystemExit("Invalid public MCP path")
    lock = read_lock(LOCK.read_bytes()) if LOCK.exists() else {}
    result: dict[str, Version] = {}
    for channel in CHANNELS:
        previous = lock.get(channel)
        digest = fingerprint(files(channel, "0.0.0"))
        patch = previous["patch"] if previous else 0
        if previous and previous["sha256"] != digest:
            patch += 1
        result[channel] = {"patch": patch, "sha256": digest}
    if result != lock:
        if not update:
            raise SystemExit(
                "Agent packages changed. Run make agent-stores-update and commit deploy/agent-stores.json"
            )
        _ = LOCK.write_bytes(encoded(result))
    return result


def write_zip(path: Path, package: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in sorted(package.items()):
            archive.writestr(zipfile.ZipInfo(name), content)


def gitverse_files() -> dict[str, bytes]:
    """Vendor-hosted SaaS. Only docs, two localized manifests and the public icon."""
    common = {
        "name": NAME, "iconName": NAME, "labels": ["Memory", "RAG", "Wiki", "Collaboration"],
    }
    descriptions = {
        "en": ("Productivity", DESCRIPTION),
        "ru": ("Продуктивность", "Агент ищет цитаты в документах, сверяет их с памятью проекта и готовит ответ в Sync."),
    }
    return {
        "icons/linnex.png": (ROOT / "desktop/src-tauri/icons/icon.png").read_bytes(),
        **{
            f"productivity/properties/{lang}/linnex.json": encoded({
                **common, "category": category, "description": text,
                "docs_url": ORIGIN + ("/documentation/en/mcp/" if lang == "en" else "/documentation/mcp/"),
            })
            for lang, (category, text) in descriptions.items()
        },
    }


def build(output: Path, lock: dict[str, Version]) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    materials = gitverse_files()
    destination = output / hashlib.sha256(encoded([lock, fingerprint(materials)])).hexdigest()
    with tempfile.TemporaryDirectory(dir=output) as work:
        stage = Path(work) / "release"
        (stage / "marketplace").mkdir(parents=True)
        for channel, entry in lock.items():
            version = f"1.0.{entry['patch']}"
            print(channel, version, entry["sha256"][:12])
            payload = files(channel, version)
            overlay = payload.pop("openai/mcp.json", None)
            for name, content in payload.items():
                path = stage / "marketplace" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                _ = path.write_bytes(content)
            prefix = f"plugins/{channel}/"
            package = {k[len(prefix) :]: v for k, v in payload.items() if k.startswith(prefix)}
            if package:
                write_zip(stage / f"{channel}.zip", package)
            if overlay:
                write_zip(stage / "openai.zip", {**package, "mcp.json": overlay})
        write_zip(stage / "gitverse.zip", materials)
        _ = (stage / "marketplace/README.md").write_text(README)
        _ = (stage / "marketplace/agent-stores.json").write_bytes(encoded(lock))
        if destination.is_symlink():
            raise SystemExit(f"Unexpected package symlink: {destination}")
        if destination.exists():
            if tree_digest(destination) != tree_digest(stage):
                raise SystemExit(f"Modified local package directory: {destination}")
        else:
            _ = stage.rename(destination)
    print("Packages", destination, flush=True)
    return destination


def tree_digest(path: Path) -> str:
    data: dict[str, bytes] = {}
    for item in path.rglob("*"):
        if item.is_symlink() or item.name == ".git":
            raise SystemExit(f"Unexpected package entry: {item}")
        if item.is_file():
            data[str(item.relative_to(path))] = item.read_bytes()
    return fingerprint(data)


def _public_connection(host: str, *, timeout: float) -> HTTPSConnection:
    """Use HTTPS through the configured CONNECT proxy, with end-to-end TLS to the publisher."""
    proxy = getproxies().get("https")
    if not proxy or proxy_bypass(host):
        return HTTPSConnection(host, timeout=timeout)
    target = urlsplit(proxy)
    if target.scheme != "http" or not target.hostname:
        raise SystemExit("Public verification requires an HTTP CONNECT proxy or a NO_PROXY entry")
    connection = HTTPSConnection(target.hostname, target.port or 80, timeout=timeout)
    headers: dict[str, str] = {}
    if target.username is not None:
        auth = f"{unquote(target.username)}:{unquote(target.password or '')}"
        headers["Proxy-Authorization"] = "Basic " + base64.b64encode(auth.encode()).decode("ascii")
    connection.set_tunnel(host, 443, headers=headers)
    return connection


class EndpointAudit:
    """Measurements for one public origin. Do not retain response bodies or credentials."""

    def __init__(self) -> None:
        self.observations: dict[str, dict[str, int]] = {}

    def record(self, method: str, elapsed: float, status: int) -> None:
        self.observations[method] = {"status": status, "ms": round(elapsed * 1000)}
        if elapsed > AUDIT_SECONDS:
            raise SystemExit(f"{method} exceeded {AUDIT_SECONDS}s")


def _public_json(
    path: str, *, size: int = 65536, host: str = HOST, audit: EndpointAudit | None = None,
    media_type: str = "application/json",
) -> dict[str, JsonValue]:
    started = time.monotonic()
    connection = _public_connection(host, timeout=AUDIT_SECONDS if audit else 15)
    try:
        connection.request("GET", path, headers={"Cache-Control": "no-cache", "Accept": media_type})
        response = connection.getresponse()
        body = response.read(size + 1)
        if audit:
            audit.record(path, time.monotonic() - started, response.status)
        if response.status != 200 or response.headers.get_content_type() != media_type:
            raise SystemExit(f"Expected {media_type} at {path}, got HTTP {response.status}")
        if len(body) > size:
            raise SystemExit(f"Oversized JSON at {path}")
        return json_object(body)
    finally:
        connection.close()


def _named(items: JsonValue, key: str) -> dict[str, dict[str, JsonValue]]:
    if not isinstance(items, list) or not items:
        raise SystemExit(f"Empty catalog list for {key}")
    result = {field(section(item)[key]): section(item) for item in items}
    if len(result) != len(items):
        raise SystemExit(f"Duplicate catalog {key}")
    return result


class PublicCatalog(NamedTuple):
    tools: dict[str, dict[str, JsonValue]]
    prompts: dict[str, dict[str, JsonValue]]


def check_published_catalog(
    catalog: dict[str, JsonValue], public: PublicCatalog, language: str, skills: set[str] | None = None,
) -> None:
    tools, prompts = public
    if (
        catalog["endpoint"] != RESOURCE or catalog["language"] != language
        or catalog["authRequiredForCalls"] is not True
    ):
        raise SystemExit(f"Unexpected {language} catalog identity")
    reads = _named(catalog["reads"], "name")
    if set(tools) != {*reads, "linnex_help"} or any(
        item["inputSchema"] != tools[name]["inputSchema"] for name, item in reads.items()
    ):
        raise SystemExit(f"Published {language} schemas differ from tools/list")
    kits = _named(catalog["kits"], "id")
    if kits.keys() != prompts.keys():
        raise SystemExit(f"Published {language} kits differ from prompts/list")
    if catalog.get("prompts") != {"list": "prompts/list", "get": "prompts/get", "authRequiredForGet": True}:
        raise SystemExit(f"Missing {language} prompt access contract")
    for identity, kit in kits.items():
        names = kit["tools"]
        if not isinstance(names, list) or not names or any(field(n) not in reads for n in names):
            raise SystemExit(f"Unknown read in {language} kit {identity}")
        example = section(kit["example"])
        args = section(example["arguments"])
        if (
            section(prompts[identity]["_meta"]).get("linnex/tools") != names
            or example.get("name") != identity or set(args) != {"question"}
            or not 1 <= len(field(args["question"]).strip()) <= 2048
        ):
            raise SystemExit(f"Invalid {language} prompt for kit {identity}")
    proposals = _named(catalog["proposals"], "name")
    if proposals.keys() & tools.keys() or any("inputSchema" in item for item in proposals.values()):
        raise SystemExit(f"Unexpected public {language} proposal schema")
    if skills is not None:
        expected = {"linnex-" + name.replace("_", "-") for name in kits}
        expected.update("linnex-propose-" + name.replace("_", "-") for name in proposals)
        if expected != skills:
            raise SystemExit(f"Skill coverage differs for {language}: {', '.join(sorted(skills ^ expected))}")


def check_discovery_documents(
    host: str, catalog: dict[str, JsonValue], card: dict[str, JsonValue], info: dict[str, JsonValue]
) -> None:
    resource = "https://" + host + RESOURCE_PATH
    path = "https://" + host + SERVER_CARD_PATH
    entries = catalog.get("entries")
    identity_name = field(CLIENTS["registry_name"]).partition("/")[2]
    expected = {
        "identifier": f"urn:air:{host}:mcp:{identity_name}",
        "url": path,
        "type": SERVER_CARD_TYPE,
    }
    if catalog.get("specVersion") != "1.0" or not isinstance(entries, list) or expected not in entries:
        raise SystemExit("AI Catalog does not advertise the MCP Server Card on this host")
    identity = {"name": CLIENTS["registry_name"], **SERVER}
    if info != identity or any(card.get(key) != value for key, value in identity.items()):
        raise SystemExit("MCP Server Card identity differs from initialize or registry")
    remotes = card.get("remotes")
    if not isinstance(remotes, list) or len(remotes) != 1:
        raise SystemExit("Expected a single public MCP transport")
    remote = section(remotes[0])
    versions = remote.get("supportedProtocolVersions")
    if (
        remote.get("type") != "streamable-http" or remote.get("url") != resource
        or versions != [STATELESS, PROTOCOL]
        or remote.keys() != {"type", "url", "supportedProtocolVersions"}
    ):
        raise SystemExit("Unexpected MCP transport or protocol in Server Card")


def check_stateless(
    info: dict[str, JsonValue], discovery: dict[str, JsonValue],
    tools: dict[str, JsonValue], prompts: dict[str, JsonValue], public: PublicCatalog,
) -> None:
    for frame in (discovery, tools, prompts):
        if (
            frame.get("resultType") != "complete"
            or frame.get("cacheScope") != "private" or frame.get("ttlMs") != 0
            or section(frame.get("_meta")).get("io.modelcontextprotocol/serverInfo") != info["serverInfo"]
        ):
            raise SystemExit("Incorrect stateless MCP response metadata")
    if (
        discovery.get("supportedVersions") != [STATELESS, PROTOCOL]
        or discovery.get("capabilities") != info["capabilities"]
        or tools.get("nextCursor") or prompts.get("nextCursor")
        or _named(tools["tools"], "name") != public.tools
        or _named(prompts["prompts"], "name") != public.prompts
    ):
        raise SystemExit("Different public catalogs across MCP protocol versions")


def check_endpoints(
    host: str = HOST, *, audit: EndpointAudit | None = None,
) -> PublicCatalog:
    origin = f"https://{host}"
    oauth = origin + OAUTH_PATH

    def metadata(path: str) -> dict[str, JsonValue]:
        return _public_json("/.well-known/" + path, host=host, audit=audit)

    protected = "oauth-protected-resource" + RESOURCE_PATH
    resource = metadata(protected)
    auth = metadata("oauth-authorization-server")
    if (
        metadata("oauth-protected-resource") != resource
        or resource["resource"] != origin + RESOURCE_PATH
        or resource["authorization_servers"] != [origin]
        or auth["issuer"] != origin
        or auth["code_challenge_methods_supported"] != ["S256"]
        or auth["token_endpoint_auth_methods_supported"] != ["none"]
        or auth["authorization_response_iss_parameter_supported"] is not True
        or auth["revocation_endpoint"] != oauth + "/revoke"
        or auth["registration_endpoint"] != oauth + "/register"
        or auth["authorization_endpoint"] != oauth + "/authorize"
        or auth["token_endpoint"] != oauth + "/token"
    ):
        raise SystemExit("Production OAuth discovery differs from the plugin")

    def rpc(method: str, *, version: str = PROTOCOL) -> dict[str, JsonValue]:
        label = f"{version} {method}" if version == STATELESS else method
        started = time.monotonic()
        connection = _public_connection(host, timeout=AUDIT_SECONDS if audit else 10)
        try:
            protected_call = method in {"tools/call", "prompts/get"}
            if method == "OPTIONS":
                connection.request("OPTIONS", RESOURCE_PATH, headers={
                    "Origin": origin, "Access-Control-Request-Method": "POST",
                })
            else:
                params: dict[str, JsonValue] = {}
                if method == "tools/call":
                    params = {"name": "linnex_help", "arguments": {"query": "memory"}}
                if method == "prompts/get":
                    params = {"name": "contract_compare", "arguments": {"question": "delivery date"}}
                if method == "initialize":
                    params = {
                        "protocolVersion": PROTOCOL, "capabilities": {},
                        "clientInfo": {"name": "linnex-release-check", "version": "1"},
                    }
                headers = {
                    "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                    "MCP-Protocol-Version": version,
                }
                if version == STATELESS:
                    params["_meta"] = {
                        "io.modelcontextprotocol/protocolVersion": version,
                        "io.modelcontextprotocol/clientCapabilities": {},
                    }
                    headers["Mcp-Method"] = method
                    if protected_call:
                        headers["Mcp-Name"] = field(params["name"])
                connection.request(
                    "POST", RESOURCE_PATH,
                    body=encoded({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}),
                    headers=headers,
                )
            response = connection.getresponse()
            body = response.read(2_000_001)
            if audit:
                audit.record(label, time.monotonic() - started, response.status)
                hsts = response.getheader("Strict-Transport-Security", "")
                if not re.search(r"(?i)(?:^|;)\s*max-age=[1-9]\d*(?:;|$)", hsts):
                    raise SystemExit(f"Missing MCP HSTS on {method}")
            if len(body) > 2_000_000 or "no-store" not in response.getheader("Cache-Control", ""):
                raise SystemExit(f"Unexpected MCP size or cache policy on {method}")
            if method == "OPTIONS":
                if (
                    response.status != 204 or response.getheader("Access-Control-Allow-Origin") != origin
                    or "POST" not in response.getheader("Access-Control-Allow-Methods", "").replace(" ", "").split(",")
                ):
                    raise SystemExit("Incorrect same-origin MCP preflight")
                return {}
            if protected_call:
                if response.status != 401 or origin + "/.well-known/" + protected not in response.getheader("WWW-Authenticate", ""):
                    raise SystemExit(f"Missing MCP OAuth challenge on {method}")
                return {}
            if response.status != 200 or response.headers.get_content_type() != "application/json":
                raise SystemExit(f"Production MCP {method} failed")
            frame = json_object(body)
            if frame.get("jsonrpc") != "2.0" or frame.get("id") != 1 or "error" in frame:
                raise SystemExit(f"Invalid MCP {method} response")
            return section(frame["result"])
        finally:
            connection.close()

    info = rpc("initialize")
    check_discovery_documents(
        host,
        _public_json("/.well-known/ai-catalog.json", host=host, audit=audit, media_type="application/ai-catalog+json"),
        _public_json(SERVER_CARD_PATH, host=host, audit=audit, media_type=SERVER_CARD_TYPE),
        section(info["serverInfo"]),
    )
    capabilities = section(info["capabilities"])
    if info.get("protocolVersion") != PROTOCOL or not {"tools", "prompts"} <= capabilities.keys():
        raise SystemExit("Invalid MCP handshake")
    if audit:
        _ = rpc("OPTIONS")
    catalog = rpc("tools/list")
    if catalog.get("nextCursor"):
        raise SystemExit("Public catalog is incomplete on its first page")
    tools = catalog.get("tools")
    if not isinstance(tools, list) or not tools:
        raise SystemExit("Empty production MCP catalog")
    for item in tools:
        tool = section(item)
        if section(tool["annotations"]).get("readOnlyHint") is not True:
            raise SystemExit("Non-read operation exposed before sign-in")
    reads = _named(tools, "name")
    page = rpc("prompts/list")
    if page.get("nextCursor"):
        raise SystemExit("Public prompt catalog is incomplete on its first page")
    prompts = _named(page["prompts"], "name")
    for name, item in prompts.items():
        names = section(item["_meta"])["linnex/tools"]
        args = _named(item["arguments"], "name")
        if (
            not isinstance(names, list) or not names
            or any(field(tool) not in reads or tool == "linnex_help" for tool in names)
            or set(args) != {"question"} or args["question"].get("required") is not True
        ):
            raise SystemExit(f"Invalid public prompt {name}")
    _ = rpc("tools/call")
    _ = rpc("prompts/get")
    public = PublicCatalog(reads, prompts)
    check_stateless(
        info, rpc("server/discover", version=STATELESS), rpc("tools/list", version=STATELESS),
        rpc("prompts/list", version=STATELESS), public,
    )
    _ = rpc("tools/call", version=STATELESS)
    _ = rpc("prompts/get", version=STATELESS)
    return public


def audit_hosts(company: str) -> list[str]:
    hosts = [HOST]
    if company:
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", company):
            raise SystemExit("Expected a single company subdomain label")
        hosts.append(f"{company}.{HOST}")
    return hosts


def audit_endpoints(company: str, *, catalog: Path | None = None) -> None:
    """Check both origins in one interval. Optionally require the release's exact read schemas and kits."""
    hosts = audit_hosts(company)
    published = catalog.read_bytes() if catalog is not None else None
    expected = json_object(published) if published is not None else None
    fingerprint = hashlib.sha256(published).hexdigest() if published is not None else None
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    failed = False
    baseline: PublicCatalog | None = None
    for host in hosts:
        audit = EndpointAudit()
        status = "ok"
        public = None
        try:
            public = check_endpoints(host, audit=audit)
            if expected is not None:
                check_published_catalog(expected, public, field(expected["language"]))
            if host == HOST:
                baseline = public
            elif baseline is not None and public != baseline:
                raise SystemExit("Company and root public catalogs differ")
        except (SystemExit, OSError, HTTPException, ValueError, KeyError, TypeError) as exc:
            failed = True
            status = str(exc) if isinstance(exc, SystemExit) else type(exc).__name__
        print(json.dumps({
            "utc": started, "host": host, "catalogSha256": fingerprint,
            "result": status, "tools": len(public.tools) if public else 0,
            "prompts": len(public.prompts) if public else 0, "requests": audit.observations,
        }), flush=True)
    if failed:
        raise SystemExit("MCP public audit failed")


def publisher_key() -> Path:
    folder = Path.home() / ".config/linnex-publisher"
    key = folder / f"{HOST}.ed25519"
    for path in (folder, key):
        if path.is_symlink() or not path.exists():
            raise SystemExit(f"Missing or unsafe publisher path: {path}")
        info = path.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise SystemExit(f"Publisher path must be private to its owner: {path}")
    if not key.is_file():
        raise SystemExit("Expected a regular publisher key file")
    return key


def registry_current(manifest: Path) -> bool:
    """Only the public record can confirm a release, including a concurrent publish."""
    expected = json_object(manifest.read_bytes())
    name = quote(field(expected["name"]), safe="")
    version = quote(field(expected["version"]), safe="")
    path = f"/v0.1/servers/{name}/versions/{version}"
    connection = _public_connection("registry.modelcontextprotocol.io", timeout=20)
    try:
        connection.request("GET", path, headers={"Cache-Control": "no-cache"})
        response = connection.getresponse()
        if response.status == 404 and response.headers.get_content_type() == "application/problem+json":
            return False
        if response.status != 200 or response.headers.get_content_type() != "application/json":
            raise SystemExit(f"MCP Registry lookup failed: HTTP {response.status}")
        record = json_object(response.read(262144))
    finally:
        connection.close()
    status = section(section(record["_meta"])["io.modelcontextprotocol.registry/official"])
    if record["server"] != expected:
        raise SystemExit("MCP Registry version collision. Check the published manifest")
    if status["status"] != "active" or status["isLatest"] is not True:
        raise SystemExit("MCP Registry version is inactive or superseded")
    return True


def publish_registry(manifest: Path) -> None:
    if registry_current(manifest):
        print("MCP Registry unchanged")
        return
    key = publisher_key()
    with tempfile.TemporaryDirectory() as home:
        # Isolate the short-lived login and never inherit another publisher's credentials.
        env = {"HOME": home, "PATH": os.environ["PATH"], "XDG_CONFIG_HOME": home}
        for command in (
            ("login", "http", "--domain", HOST, "--private-key-file", str(key)),
            ("publish", "--skip-existing", str(manifest.resolve())),
        ):
            _ = subprocess.run(
                ["mcp-publisher", *command], env=env, cwd=home, check=True, timeout=180
            )
    if not registry_current(manifest):
        raise SystemExit("MCP Registry publication not confirmed. Check before retrying")
    print("MCP Registry publication confirmed")


def sync_marketplace(source: Path, remote: str, *, publish: bool) -> None:
    """Compare the generated tree and portable tag without checking out remote files."""
    with tempfile.TemporaryDirectory() as temp:
        env = {
            key: value
            for key, value in os.environ.items()
            if key
            not in {
                "GIT_DIR",
                "GIT_WORK_TREE",
                "GIT_INDEX_FILE",
                "GIT_OBJECT_DIRECTORY",
                "GIT_ALTERNATE_OBJECT_DIRECTORIES",
                "GIT_COMMON_DIR",
            }
        }
        if not publish:
            # A public listing must work without the publisher's Git credentials.
            env = {
                "PATH": os.environ["PATH"],
                "HOME": temp,
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull,
            }
        env["GIT_TERMINAL_PROMPT"] = "0"

        def git(*args: str) -> str:
            return subprocess.check_output(
                ["git", *args],
                cwd=temp,
                text=True,
                env=env,
                timeout=120,
            ).strip()

        _ = git("init", "-q")
        _ = git("config", "core.autocrlf", "false")
        _ = git("config", "user.name", "Linnex")
        _ = git("config", "user.email", f"noreply@{HOST}")
        _ = git("remote", "add", "origin", remote)
        branch = "refs/heads/main"
        parent: list[str] = []
        current = read_lock((source / "agent-stores.json").read_bytes())
        tag = f"refs/tags/v1.0.{current['portable']['patch']}"
        same_release = False
        tag_required = True
        if git("ls-remote", "--heads", "origin"):
            _ = git("fetch", "-q", "--depth=1", "origin", branch)
            old = read_lock(git("show", "FETCH_HEAD:agent-stores.json"))
            if not old or not old.keys() <= current.keys():
                raise SystemExit("Unexpected plugin repository layout")
            for channel, previous in old.items():
                if current[channel] != previous and current[channel]["patch"] <= previous["patch"]:
                    raise SystemExit(f"{channel}: stale release or version collision")
            same_release = current == old
            tag_required = old.get("portable") != current["portable"]
            if not tag_required:
                if not git("ls-remote", "origin", tag):
                    raise SystemExit(f"Missing published plugin tag: {tag}")
                _ = git(
                    "fetch", "-q", "--depth=1", "--no-write-fetch-head", "origin", f"{tag}:{tag}"
                )
            parent = ["-p", "FETCH_HEAD"]
        _ = shutil.copytree(source, temp, dirs_exist_ok=True)
        _ = git("add", "--force", "--all")
        tree = git("write-tree")
        if not tag_required and git("rev-parse", f"{tag}:plugins/portable") != git(
            "rev-parse", f"{tree}:plugins/portable"
        ):
            raise SystemExit(f"Published plugin tag has different contents: {tag}")
        if parent and git("rev-parse", "FETCH_HEAD^{tree}") == tree:
            print("Git marketplace matches", git("rev-parse", "FETCH_HEAD"), tag)
            return
        if same_release:
            raise SystemExit("Git marketplace contents differ for the same versions")
        if parent and git("diff", "--cached", "--name-only", "--diff-filter=D", "FETCH_HEAD"):
            raise SystemExit("Unexpected files in the remote marketplace. Review before removal")
        if not publish:
            raise SystemExit("Git marketplace has not received this release")
        commit = git("commit-tree", tree, *parent, "-m", "Release Linnex agent plugins")
        refs = [branch, tag] if tag_required else [branch]
        _ = git("push", "--atomic", "origin", *(f"{commit}:{ref}" for ref in refs))
        if any(git("ls-remote", "origin", ref).split()[0] != commit for ref in refs):
            raise SystemExit("Git marketplace publication not confirmed")
        print("Git marketplace updated", commit)


def verify_catalog(marketplace: Path, public: PublicCatalog) -> None:
    skills = {skill.name: skill.content for skill in _SKILLS}
    for channel in ("portable", "claude", "cursor"):
        folder = marketplace / "plugins" / channel / "skills"
        installed = {file.parent.name: file.read_bytes() for file in folder.glob("*/SKILL.md")}
        if installed != skills:
            raise SystemExit(f"Skill content mismatch in {channel}")
    for language, prefix in (("ru", ""), ("en", "en/")):
        data = _public_json(f"/documentation/{prefix}mcp-tools.json", size=2_000_000)
        check_published_catalog(data, public, language, set(skills))


def verify_public(marketplace: Path) -> None:
    """Run all public probes independently. Never register a client or publish."""
    failed: list[str] = []
    public = None
    for channel in ("OAuth", "Catalog", "Git", "MCP Registry"):
        try:
            if channel == "OAuth":
                public = check_endpoints()
            elif channel == "Catalog":
                if public is None:
                    raise SystemExit("Cannot compare schemas without a successful handshake")
                verify_catalog(marketplace, public)
            elif channel == "Git":
                sync_marketplace(marketplace, REPOSITORY + ".git", publish=False)
            elif not registry_current(marketplace / "server.json"):
                raise SystemExit("Version not listed")
        except (
            SystemExit, OSError, HTTPException, ValueError, KeyError, TypeError,
            subprocess.SubprocessError,
        ) as exc:
            failed.append(channel)
            print(f"{channel} failed: {exc}", flush=True)
        else:
            print(f"{channel} OK", flush=True)
    if failed:
        raise SystemExit("Public verification failed for " + ", ".join(failed))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("action", choices=("build", "update", "check", "verify", "release", "audit"))
    _ = parser.add_argument("--output", type=Path)
    _ = parser.add_argument("--company", help="Single active company subdomain for audit")
    _ = parser.add_argument("--catalog", type=Path, help="Local mcp-tools.json of the expected release for audit")
    args = parser.parse_args(namespace=Options())
    if args.action == "audit":
        audit_endpoints(args.company or os.getenv("MCP_AUDIT_COMPANY", ""), catalog=args.catalog)
        return
    lock = versions(args.action == "update")
    remote = os.getenv("LINNEX_PLUGIN_REPOSITORY", "")
    registry = os.getenv("LINNEX_MCP_REGISTRY", "0")
    if args.action in {"release", "check"}:
        if registry not in {"0", "1"}:
            raise SystemExit("LINNEX_MCP_REGISTRY must be 0 or 1")
        if registry == "1":
            _ = publisher_key()
            if not shutil.which("mcp-publisher"):
                raise SystemExit("Install mcp-publisher before enabling the registry")
        if remote and not re.fullmatch(r"(git@[\w.-]+:|https://[\w.-]+/)[\w.-]+/[\w.-]+", remote):
            raise SystemExit("Use a dedicated Git repository without embedded credentials")
    if args.action == "check":
        return
    output = build(args.output, lock)
    if args.action == "verify":
        verify_public(output / "marketplace")
    if args.action != "release":
        return
    marketplace = output / "marketplace"
    if remote or registry == "1":
        verify_catalog(marketplace, check_endpoints())
    if remote:
        sync_marketplace(marketplace, remote, publish=True)
    else:
        print("Git marketplace disabled")
    if registry == "1":
        publish_registry(marketplace / "server.json")
    else:
        print("MCP Registry disabled")
    print("Public review is separate. See .cursor/skills/agent-distribution/SKILL.md")


if __name__ == "__main__":
    main()
