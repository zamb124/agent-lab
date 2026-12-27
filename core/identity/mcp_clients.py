"""Shared registration commands and public OAuth identifiers for MCP clients."""

import base64
import json
import shlex
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

from pydantic import BaseModel, Field

_Word = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]+$")]


class InstallTarget(BaseModel, extra="forbid", frozen=True):
    binary: _Word
    connect_query: Literal["", "?connect=1"] = ""

    def address(self, resource: str) -> str:
        return resource + self.connect_query


class ClientCommand(InstallTarget, frozen=True):
    registration: tuple[_Word, ...] = Field(alias="register", min_length=1)
    login: tuple[_Word, ...]
    auto_login: bool

    def command(self, resource: str) -> str:
        install = shlex.join([self.binary, *self.registration, self.address(resource)])
        if self.auto_login or not self.login:
            return install
        return install + " && " + " ".join([self.binary, *self.login])


class Editor(InstallTarget, frozen=True):
    web_install: Literal["https://cursor.com/install-mcp", "https://kiro.dev/launch/mcp/add"] | None = None
    prefix: str = Field(
        pattern=r"^(?:(?:cursor://anysphere\.cursor-deeplink/mcp/install|lmstudio://add_mcp|kiro://kiro\.mcp/add)\?name=linnex&config=|vscode:mcp/install\?)$"
    )
    base64: bool
    fields: dict[_Word, _Word]

    def link(self, resource: str) -> str:
        payload = json.dumps({**self.fields, "url": self.address(resource)}, separators=(",", ":")).encode()
        return self.prefix + quote(base64.b64encode(payload) if self.base64 else payload, safe="")


class ClientSettings(BaseModel, extra="forbid", frozen=True):
    section: Literal["mcpServers", "context_servers", "mcp"]
    url_key: Literal["url", "httpUrl"] = "url"
    transport: Literal["streamableHttp", "remote"] | None = None

    def payload(self, resource: str) -> str:
        server: dict[str, str] = {self.url_key: resource}
        if self.transport:
            server["type"] = self.transport
        return json.dumps({self.section: {"linnex": server}})


class _Registry(BaseModel, extra="forbid", frozen=True):
    resource_path: str = Field(pattern=r"^(?:/[a-z0-9-]+)+$")
    oauth_path: str = Field(pattern=r"^(?:/[a-z0-9-]+)+$")
    registry_name: str = Field(pattern=r"^[a-z0-9-]+(?:\.[a-z0-9-]+)+/[a-z0-9_-]+$")
    plugin_repository: str = Field(pattern=r"^https://github\.com/[A-Za-z0-9-]+/[A-Za-z0-9_-]+$")
    hosted: dict[Annotated[str, Field(pattern=r"^https://[a-z0-9.-]+/[a-zA-Z0-9_/.-]+$")], _Word]
    editors: dict[str, Editor]
    commands: dict[str, ClientCommand]
    settings: dict[str, ClientSettings]


_REGISTRY = _Registry.model_validate_json(Path(__file__).with_suffix(".json").read_bytes())
HOSTED = _REGISTRY.hosted
CLIENTS = _REGISTRY.commands
RESOURCE_PATH = _REGISTRY.resource_path
OAUTH_PATH = _REGISTRY.oauth_path
PLUGIN_REPOSITORY = _REGISTRY.plugin_repository
REGISTRY_NAME = _REGISTRY.registry_name
REGISTRY_URL = f"https://registry.modelcontextprotocol.io/v0.1/servers/{quote(REGISTRY_NAME, safe='')}/versions/latest"
EDITORS = _REGISTRY.editors
SETTINGS = _REGISTRY.settings
