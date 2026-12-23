"""One real Flows catalog per language, one authenticated request client per case."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast

import pytest
from httpx2 import AsyncClient

from apps.flows.src.models.code_api import TemplatesResponse, ValidateResponse
from apps.flows.src.models.tool_reference import ToolCreateRequest
from apps.frontend.di import FrontendDi
from core.capabilities import CapabilityLanguage
from core.docs.models import CodeTemplate
from core.types import JsonObject, require_json_object
from core.utils.chunked_async import run_bounded_map
from tests.fixtures.auth import Principal, seed_principal
from tests.fixtures.shared_setup import SharedFixture, SharedSetup


@dataclass(frozen=True, slots=True)
class EditorTemplates:
    language: CapabilityLanguage
    _templates: Mapping[str, CodeTemplate]

    def __getitem__(self, name: str) -> CodeTemplate:
        return self._templates[f"{self.language}-{name}"].model_copy(deep=True)


@dataclass(frozen=True, slots=True)
class EditorCode:
    client: AsyncClient
    principal: Principal
    language: CapabilityLanguage

    @classmethod
    async def isolated(
        cls, client: AsyncClient, di: FrontendDi, language: CapabilityLanguage, *,
        unique_id: str, company_id: str | None = None,
    ) -> "EditorCode":
        principal = await seed_principal(di, unique_id=unique_id, company_id=company_id)
        return cls(client, principal, language)

    async def register_tools(self, payloads: Sequence[Mapping[str, object]]) -> None:
        """Register in a private company. Compile against the complete SDK before entering the parent VM."""
        tools = [ToolCreateRequest.model_validate(payload) for payload in payloads]
        assert tools and len({tool.tool_id for tool in tools}) == len(tools)

        async def register(tool: ToolCreateRequest) -> None:
            response = await self.client.post(
                "/flows/api/v1/tools/", json=tool.model_dump(mode="json", exclude_none=True), headers=self.principal.headers,
            )
            _ = response.raise_for_status()

        _ = await run_bounded_map(tools, register, max_concurrent=5)
        compiled = [tool for tool in tools if tool.language in {"go", "csharp"}]
        _ = await run_bounded_map(compiled, self._compile, max_concurrent=2)

    async def _compile(self, tool: ToolCreateRequest) -> None:
        response = await self.client.post(
            "/flows/api/v1/code/validate", headers=self.principal.headers, timeout=180.0,
            json={"kind": "tool", "language": tool.language, "code": tool.code, "entrypoint": tool.entrypoint},
        )
        _ = response.raise_for_status()
        result = ValidateResponse.model_validate_json(response.content)
        assert result.valid and result.program_id, result.error

    async def run(
        self,
        code: str,
        *,
        args: Mapping[str, object] | None = None,
        state: Mapping[str, object] | None = None,
        schema: Mapping[str, object] | None = None,
        template_id: str | None = None,
    ) -> JsonObject:
        config: dict[str, object] = {"node_type": "code", "language": self.language, "code": code}
        if schema is not None:
            config["parameters_schema"] = schema
        payload: dict[str, object] = {"node_type": "code", "node_config": config, "state": state or {}}
        if args is not None:
            payload["args"] = args
        response = await self.client.post(
            "/flows/api/v1/code/execute", json=payload, headers=self.principal.headers,
            timeout=200.0 if template_id else 180.0,
        )
        _ = response.raise_for_status()
        body = cast(dict[str, object], response.json())
        assert body["success"] is True, f"{template_id or self.language}: {str(body.get('error'))[:400]}"
        return require_json_object(body.get("output_state"), "output_state")


@dataclass(frozen=True, slots=True)
class EditorExamples:
    editor: EditorCode
    templates: EditorTemplates

    async def run(
        self, name: str, *, args: Mapping[str, object] | None = None, state: Mapping[str, object] | None = None,
    ) -> JsonObject:
        template = self.templates[name]
        return await self.editor.run(
            template.code, args=args or {}, state=state, schema=template.parameters_schema or {}, template_id=template.id,
        )


@pytest.fixture(scope="session")
def _editor_catalogs() -> dict[CapabilityLanguage, EditorTemplates]:
    return {}


@pytest.fixture
async def editor_templates(
    language: CapabilityLanguage,
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    shared_setup: SharedSetup,
    _editor_catalogs: dict[CapabilityLanguage, EditorTemplates],
) -> EditorTemplates:
    if language in _editor_catalogs:
        return _editor_catalogs[language]

    def parse(raw: str) -> EditorTemplates:
        templates = TemplatesResponse.model_validate_json(raw).templates
        by_id = {template.id: template for template in templates}
        assert templates and len(by_id) == len(templates)
        assert all(template.language == language for template in templates)
        return EditorTemplates(language, by_id)

    parsed = None

    async def fetch() -> str:
        nonlocal parsed
        response = await flows_client_http.get(
            "/flows/api/v1/code/templates", headers=dict(auth_headers_system),
            params={"language": language}, timeout=30,
        )
        _ = response.raise_for_status()
        parsed = parse(response.text)
        return response.text

    raw = await shared_setup.catalog(SharedFixture.editor_templates, fetch, language=language)
    _editor_catalogs[language] = parsed or parse(raw)
    return _editor_catalogs[language]


@pytest.fixture
def editor_code(
    flows_client_http: AsyncClient, auth_token_system: str, language: CapabilityLanguage,
) -> EditorCode:
    return EditorCode(flows_client_http, Principal(auth_token_system), language)


@pytest.fixture
def editor_examples(editor_templates: EditorTemplates, editor_code: EditorCode) -> EditorExamples:
    return EditorExamples(editor_code, editor_templates)
