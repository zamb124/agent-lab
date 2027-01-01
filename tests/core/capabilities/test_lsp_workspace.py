from time import perf_counter

import pytest

from core.capabilities.lsp_workspace import LanguageSdk, build_lsp_workspace
from core.capabilities.models import (
    CAPABILITY_LANGUAGES,
    CapabilityDocumentation,
    CapabilityLanguage,
    CapabilityNamespaceDocumentation,
    CapabilitySchemaFieldDocumentation,
    CapabilitySdkMethodDocumentation,
    CodeLspSessionCreateRequest,
)
from tests.capabilities.capability_language_helpers import SDK_POLICY
from tests.capabilities.code_lsp_helpers import session_request
from tests.sandbox.debug_samples import record_latency


def _documentation(language: CapabilityLanguage, *, method: str) -> CapabilityDocumentation:
    networkle_method = "create_entity" if method == "create" else "CreateEntity"
    files_method = method
    return CapabilityDocumentation(
        version="test",
        markdown="# sdk",
        language=language,
        namespaces=[
            CapabilityNamespaceDocumentation(
                name="files",
                type="namespace",
                methods=[files_method],
                capability_names=["files.create"],
            ),
            CapabilityNamespaceDocumentation(
                name="networkle",
                type="namespace",
                methods=[networkle_method],
                capability_names=["networkle.create_entity"],
            ),
        ],
        capabilities=[
            CapabilitySdkMethodDocumentation(
                capability_name="files.create",
                namespace="files",
                method=files_method,
                label="files.create",
                title="create",
                description="Create a file",
                signature="await files.create(content: string)",
                insert_text="await files.create(content='x')",
                documentation="Create a file",
                input_fields=[
                    CapabilitySchemaFieldDocumentation(
                        name="content",
                        path="content",
                        type="string",
                        required=True,
                    )
                ],
            ),
            CapabilitySdkMethodDocumentation(
                capability_name="networkle.create_entity",
                namespace="networkle",
                method=networkle_method,
                label="networkle.create_entity",
                title="create_entity",
                description="Create NETWORKLE entity",
                signature="await networkle.create_entity(entity_type: string)",
                insert_text="await networkle.create_entity(entity_type='person')",
                documentation="Create NETWORKLE entity",
                input_fields=[
                    CapabilitySchemaFieldDocumentation(
                        name="entity_type",
                        path="entity_type",
                        type="string",
                        required=True,
                    )
                ],
            ),
        ],
    )


def _files(language: CapabilityLanguage, *, method: str = "create") -> dict[str, str]:
    workspace = build_lsp_workspace(
        LanguageSdk(documentation=_documentation(language, method=method)),
        CodeLspSessionCreateRequest(
            language=language,
            source="pass" if language == "python" else "// source",
            parameters_schema={
                "type": "object",
                "properties": {"file_id": {"type": "string"}},
                "required": ["file_id"],
            },
            variable_keys=["api_token"],
        ),
    )
    assert workspace.document_path in {item.path for item in workspace.files}
    return {item.path: item.content for item in workspace.files}


def test_python_workspace_contains_sdk_and_runtime_stubs() -> None:
    files = _files("python")
    runtime = files["typings/runtime.pyi"]
    files_stub = files["typings/files.pyi"]
    networkle_stub = files["typings/networkle.pyi"]
    builtins_stub = files["typings/__builtins__.pyi"]
    assert "file_id: str" in runtime
    assert "api_token: Any" in runtime
    assert "async def create(self, *, content: str)" in files_stub
    assert "async def create(*, content: str)" in files_stub
    assert "async def create_entity(self, *, entity_type: str)" in networkle_stub
    assert "args: Args" in builtins_stub
    assert "files: FilesNamespace" in builtins_stub
    assert "main.py" in files


def test_python_workspace_does_not_hand_curate_stdlib_members() -> None:
    files = _files("python")
    assert "json" in SDK_POLICY["PYTHON_ALLOWED_IMPORT_ROOTS"]
    assert "typings/json.pyi" not in files
    assert "typings/files.pyi" in files


def test_javascript_workspace_declares_sdk_and_args() -> None:
    files = _files("javascript")
    sdk = files["types/sdk.d.ts"]
    assert "declare const files: FilesNamespace" in sdk
    assert "create(kwargs: { content: string })" in sdk
    assert "file_id: string" in sdk
    assert "declare const args: Args" in sdk
    assert "tsconfig.json" in files


def test_go_workspace_uses_pascal_case_methods() -> None:
    files = _files("go", method="Create")
    sdk = files["sdk.go"]
    assert "func (filesNamespace) Create(kwargs kwargs) (any, error)" in sdk
    assert "func (networkleNamespace) CreateEntity(kwargs kwargs) (any, error)" in sdk
    assert "var files filesNamespace" in sdk
    assert files["main.go"].startswith("package main")


def test_csharp_workspace_wraps_user_code_and_exposes_sdk() -> None:
    files = _files("csharp", method="Create")
    sdk = files["Sdk.cs"]
    user = files["UserCode.cs"]
    assert "public static class files" in sdk
    assert "public static Task<object?> Create(Dictionary<string, object?> kwargs)" in sdk
    assert "UserCode.sln" in files
    assert "public sealed partial class UserCode" in user


def _sdk_stub_blob(files: dict[str, str], language: CapabilityLanguage) -> str:
    if language == "python":
        return "\n".join(
            content
            for path, content in sorted(files.items())
            if path.startswith("typings/") and path.endswith(".pyi")
        )
    if language in {"javascript", "typescript"}:
        return files["types/sdk.d.ts"]
    if language == "go":
        return files["sdk.go"]
    return files["Sdk.cs"]


@pytest.mark.timeout(180)
@pytest.mark.asyncio
@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
async def test_live_gateway_documentation_methods_appear_in_stubs(
    language: CapabilityLanguage,
    sdk_documentation: CapabilityDocumentation,
    unique_id: str,
) -> None:
    variable_key = f"var_{unique_id}"
    request = session_request(language, unique_id)
    workspace = build_lsp_workspace(LanguageSdk(documentation=sdk_documentation), request)
    files = {item.path: item.content for item in workspace.files}
    stub = _sdk_stub_blob(files, language)
    assert sdk_documentation.capabilities, f"{language}: empty live documentation"
    for method in sdk_documentation.capabilities:
        assert method.method in stub, (
            f"{language}: SDK method {method.capability_name}.{method.method} missing from stubs"
        )
    if language == "python":
        runtime = files["typings/runtime.pyi"]
        assert "file_id: str" in runtime
        assert f"{variable_key}: Any" in runtime
    elif language in {"javascript", "typescript"}:
        sdk = files["types/sdk.d.ts"]
        assert "file_id: string" in sdk
        assert f"{variable_key}?: unknown" in sdk


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
def test_sdk_reuses_public_files_only(language: CapabilityLanguage, sdk_documentation: CapabilityDocumentation) -> None:
    sdk = LanguageSdk(documentation=sdk_documentation)
    catalog = sdk.model_dump_json()
    shared = sdk.stubs
    times: list[float] = []
    for index in range(40):
        key = f"private_key_{index:03d}"
        marker = f"source_{index:03d}"
        request = CodeLspSessionCreateRequest(
            language=language, source=marker, variable_keys=[key],
            parameters_schema={"properties": {f"arg_{index:03d}": {"type": "string"}}},
        )
        start = perf_counter()
        workspace = build_lsp_workspace(sdk, request)
        wire = workspace.model_dump_json()
        times.append(perf_counter() - start)
        assert sdk.stubs is shared
        assert marker in wire
        assert f"source_{index - 1:03d}" not in wire
        if language in {"python", "javascript", "typescript"}:
            assert key in wire and f"arg_{index:03d}" in wire
            assert f"private_key_{index - 1:03d}" not in wire
            assert f"arg_{index - 1:03d}" not in wire
        assert "edited_local_workspace" not in wire
        for file in workspace.files:
            file.content = "edited_local_workspace"
    assert sdk.model_dump_json() == catalog
    assert all("private_key_" not in content and "source_039" not in content for content in shared.values())
    p95 = sorted(times)[37]
    record_latency(language, workspace_p95=p95)
    assert p95 < 0.010, (language, times)
    other = "python" if language != "python" else "go"
    with pytest.raises(ValueError, match="SDK language mismatch"):
        _ = build_lsp_workspace(sdk, CodeLspSessionCreateRequest(language=other, source="pass"))
