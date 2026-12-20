"""Shared registration commands and public OAuth identifiers for native clients."""

import base64
import json
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from pydantic import BaseModel, Field

_Word = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]+$")]


class ClientCommand(BaseModel, extra="forbid", frozen=True):
    binary: _Word
    registration: tuple[_Word, ...] = Field(alias="register", min_length=1)
    login: tuple[_Word, ...] = Field(min_length=1)
    auto_login: bool

    def command(self, resource: str) -> str:
        install = " ".join([self.binary, *self.registration, resource])
        if self.auto_login:
            return install
        return install + " && " + " ".join([self.binary, *self.login])


class Editor(BaseModel, extra="forbid", frozen=True):
    binary: _Word
    prefix: str = Field(
        pattern=r"^(?:cursor://[a-z.-]+/mcp/install\?name=[a-z]+&config=|vscode:mcp/install\?)$"
    )
    base64: bool
    fields: dict[_Word, _Word]

    def link(self, resource: str) -> str:
        payload = json.dumps({**self.fields, "url": resource}, separators=(",", ":")).encode()
        return self.prefix + quote(base64.b64encode(payload) if self.base64 else payload, safe="")


class _Registry(BaseModel, extra="forbid", frozen=True):
    resource_path: str = Field(pattern=r"^/[a-z0-9/-]+$")
    oauth_path: str = Field(pattern=r"^/[a-z0-9/-]+$")
    editors: dict[str, Editor]
    commands: dict[str, ClientCommand]


_REGISTRY = _Registry.model_validate_json(Path(__file__).with_suffix(".json").read_bytes())
CLIENTS = _REGISTRY.commands
RESOURCE_PATH = _REGISTRY.resource_path
OAUTH_PATH = _REGISTRY.oauth_path
EDITORS = _REGISTRY.editors
