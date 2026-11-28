"""Жизненный цикл файла через реальный flows-worker и code-runner поды."""

from __future__ import annotations

import base64
from typing import ClassVar

import pytest
from httpx2 import AsyncClient, Response
from pydantic import BaseModel, ConfigDict

from core.capabilities import (
    CapabilityExecutionContext,
    CapabilityExecutionTokenClaims,
    CapabilityLanguage,
    CapabilityManifest,
    CodeExecutionRequest,
    CodeExecutionResponse,
    execution_token_exp,
    issue_execution_token,
    locked_down_code_sandbox_policy,
)
from core.files.reader.models import DEFAULT_VIRTUAL_PAGE_SIZE
from core.types import JsonObject, JsonValue, model_json_object, require_json_object
from core.utils.tokens import get_token_service
from tests.capabilities.capability_language_helpers import fetch_manifest

pytestmark = pytest.mark.timeout(300)


def _runner_request(
    *,
    language: CapabilityLanguage,
    code: str,
    company_id: str,
    user_id: str,
    manifest: CapabilityManifest,
    args: JsonObject,
) -> dict[str, object]:
    claims = CapabilityExecutionTokenClaims(
        company_id=company_id,
        user_id=user_id,
        flow_id="file-lifecycle",
        branch_id="main",
        session_id="file-lifecycle:ctx",
        task_id="file-lifecycle-task",
        context_id="ctx",
        channel="a2a",
        exp=execution_token_exp(300),
    )
    context = CapabilityExecutionContext(
        execution_token=issue_execution_token(claims),
        company_id=company_id,
        user_id=user_id,
        flow_id=claims.flow_id,
        branch_id=claims.branch_id,
        session_id=claims.session_id,
        task_id=claims.task_id,
        context_id=claims.context_id,
        channel=claims.channel,
    )
    request = CodeExecutionRequest(
        kind="node",
        language=language,
        code=code,
        wall_time_limit_seconds=60,
        sandbox=locked_down_code_sandbox_policy(
            wall_time_limit_seconds=60,
            cpu_time_limit_seconds=15,
            memory_limit_mb=512,
            filesystem_limit_mb=64,
            stdout_stderr_limit_bytes=1_048_576,
        ),
        args=args,
        state={},
        context=context,
        capability_manifest=manifest,
    )
    return request.model_dump(mode="json")


@pytest.mark.asyncio
async def test_worker_mixed_graph_file_create_replace_and_company_denial(
    flows_service: None,
    sandbox_services: dict[str, str],
    auth_headers_system: dict[str, str],
    auth_token_company2: str,
    system_user_id: str,
    unique_id: str,
) -> None:
    _ = flows_service
    flow_id = f"file_lifecycle_{unique_id}"
    flow_payload = {
        "flow_id": flow_id,
        "name": "File lifecycle",
        "entry": "python_node",
        "nodes": {
                "python_node": {
                    "node_type": "code",
                    "language": "python",
                    "code": (
                        "async def run(args, state):\n"
                        "    created = await files.create(content='alpha', original_name='lifecycle.txt', content_mode='raw')\n"
                        "    state['file_id'] = created['file_id']\n"
                        "    state['pipeline'] = ['python']\n"
                        "    return {'step': 'python'}\n"
                    ),
                },
                "javascript_node": {
                    "node_type": "code",
                    "language": "javascript",
                    "code": (
                        "async function run(args, state) {\n"
                        "  const edited = await files.edit({\n"
                        "    file_id: state.file_id,\n"
                        "    search_text: 'alpha',\n"
                        "    replacement_text: 'beta',\n"
                        "  });\n"
                        "  state.pipeline = [...state.pipeline, 'javascript'];\n"
                        "  state.file_id = edited.file_id;\n"
                        "  return { step: 'javascript' };\n"
                        "}\n"
                    ),
                },
                "go_node": {
                    "node_type": "code",
                    "language": "go",
                    "code": (
                        "package main\n\n"
                        "import (\n"
                        "    \"encoding/base64\"\n"
                        "    \"fmt\"\n"
                        ")\n\n"
                        "func Run(args map[string]any, state map[string]any) (any, error) {\n"
                        "    payload, err := files.GetBytes(map[string]any{\"file_id\": state[\"file_id\"]})\n"
                        "    if err != nil {\n"
                        "        return nil, err\n"
                        "    }\n"
                        "    body, ok := payload.(map[string]any)\n"
                        "    if !ok {\n"
                        "        return nil, fmt.Errorf(\"files.get_bytes returned %T\", payload)\n"
                        "    }\n"
                        "    encoded, ok := body[\"content_base64\"].(string)\n"
                        "    if !ok {\n"
                        "        return nil, fmt.Errorf(\"content_base64 missing\")\n"
                        "    }\n"
                        "    raw, err := base64.StdEncoding.DecodeString(encoded)\n"
                        "    if err != nil {\n"
                        "        return nil, err\n"
                        "    }\n"
                        "    if string(raw) != \"beta\" {\n"
                        "        return nil, fmt.Errorf(\"unexpected bytes %q\", string(raw))\n"
                        "    }\n"
                        "    pipeline := state[\"pipeline\"].([]any)\n"
                        "    state[\"pipeline\"] = append(pipeline, \"go\")\n"
                        "    state[\"response\"] = \"beta\"\n"
                        "    return map[string]any{\"verified\": string(raw)}, nil\n"
                        "}\n"
                    ),
                },
            },
            "edges": [
                {"from_node": "python_node", "to_node": "javascript_node"},
                {"from_node": "javascript_node", "to_node": "go_node"},
                {"from_node": "go_node", "to_node": None},
            ],
        }
    session_id = f"{flow_id}:ctx-{unique_id}"
    async with AsyncClient(base_url="http://127.0.0.1:9001", timeout=180.0) as client:
        created_flow = await client.post(
            "/flows/api/v1/flows/",
            headers=auth_headers_system,
            json=flow_payload,
        )
        assert created_flow.status_code == 200, created_flow.text
        submit = await client.post(
            "/flows/api/v1/tasks/submit",
            headers=auth_headers_system,
            json={
                "flow_id": flow_id,
                "session_id": session_id,
                "content": "run file lifecycle",
            },
        )
        assert submit.status_code == 200, submit.text
        task = _response_object(submit)
        assert _string_field(_object_field(task, "status"), "state") == "TASK_STATE_COMPLETED"
        state_response = await client.get(
            "/flows/api/v1/tasks/state",
            params={"session_id": session_id},
            headers=auth_headers_system,
        )
        assert state_response.status_code == 200, state_response.text
        state = _response_object(state_response)
    assert _string_list(state["pipeline"]) == ["python", "javascript", "go"]
    assert _string_field(state, "response") == "beta"
    file_id = _string_field(state, "file_id")

    company2 = get_token_service().validate_token(auth_token_company2)
    assert company2 is not None
    manifest = CapabilityManifest.model_validate(await fetch_manifest(sandbox_services))
    denial_code = (
        "async def run(args, state):\n"
        "    errors = []\n"
        "    for action in ('read', 'edit', 'delete'):\n"
        "        try:\n"
        "            if action == 'read':\n"
        "                await files.get_bytes(file_id=args['file_id'])\n"
        "            elif action == 'edit':\n"
        "                await files.edit(file_id=args['file_id'], search_text='beta', replacement_text='nope')\n"
        "            else:\n"
        "                await files.delete(file_id=args['file_id'])\n"
        "        except Exception as exc:\n"
        "            errors.append(str(exc))\n"
        "    return {'errors': errors}\n"
    )
    denial_payload = _runner_request(
        language="python",
        code=denial_code,
        company_id="company2",
        user_id=company2.user_id,
        manifest=manifest,
        args={"file_id": file_id},
    )
    async with AsyncClient(timeout=60.0) as client:
        denial = await client.post(
            f"{sandbox_services['code_runner_python']}/code-runner-python/api/v1/execute",
            json=denial_payload,
        )
        _ = denial.raise_for_status()
    denial_parsed = _execution(denial)
    assert denial_parsed.status == "completed", denial_parsed.error
    if not isinstance(denial_parsed.result, dict):
        raise AssertionError("denial result must be an object")
    denial_errors = _string_list(
        require_json_object(denial_parsed.result, "denial")["errors"]
    )
    assert len(denial_errors) == 3
    for message in denial_errors:
        lowered = message.lower()
        assert "company" in lowered or "denied" in lowered or "forbidden" in lowered

    owner_delete = _runner_request(
        language="csharp",
        code=(
            "using System.Collections.Generic;\n"
            "using System.Threading.Tasks;\n\n"
            "async Task<object?> Run(Dictionary<string, object?> args, Dictionary<string, object?> state)\n"
            "{\n"
            "    return await files.Delete(new Dictionary<string, object?> { [\"file_id\"] = args[\"file_id\"] });\n"
            "}\n"
        ),
        company_id="system",
        user_id=system_user_id,
        manifest=manifest,
        args={"file_id": file_id},
    )
    async with AsyncClient(timeout=120.0) as client:
        deleted = await client.post(
            f"{sandbox_services['code_runner_csharp']}/code-runner-csharp/api/v1/execute",
            json=owner_delete,
        )
    _ = deleted.raise_for_status()
    deleted_parsed = _execution(deleted)
    assert deleted_parsed.status == "completed", deleted_parsed.error
    if not isinstance(deleted_parsed.result, dict):
        raise AssertionError("delete result must be an object")
    assert require_json_object(deleted_parsed.result, "deleted")["deleted"] is True


_EDIT_CODES: dict[str, str] = {
    "python": """
async def run(args, state):
    created = await files.create(content="alpha alpha", original_name="edit.txt", content_mode="raw")
    ambiguous = None
    try:
        await files.edit(file_id=created["file_id"], search_text="alpha", replacement_text="x")
    except Exception as exc:
        ambiguous = str(exc)
    edited = await files.edit(
        file_id=created["file_id"],
        search_text="alpha",
        replacement_text="beta",
        replace_all=True,
    )
    body = await files.get_bytes(file_id=created["file_id"])
    await files.delete(file_id=created["file_id"])
    return {
        "ambiguous": ambiguous,
        "replacements": edited["replacements"],
        "body": body["content_base64"],
    }
""",
    "javascript": """
async function run(args, state) {
  const created = await files.create({
    content: "alpha alpha",
    original_name: "edit.txt",
    content_mode: "raw",
  });
  let ambiguous = null;
  try {
    await files.edit({file_id: created.file_id, search_text: "alpha", replacement_text: "x"});
  } catch (error) {
    ambiguous = String(error);
  }
  const edited = await files.edit({
    file_id: created.file_id,
    search_text: "alpha",
    replacement_text: "beta",
    replace_all: true,
  });
  const body = await files.get_bytes({file_id: created.file_id});
  await files.delete({file_id: created.file_id});
  return {ambiguous, replacements: edited.replacements, body: body.content_base64};
}
""",
    "go": """
package main

import "fmt"

func Run(args map[string]any, state map[string]any) (any, error) {
    created, err := files.Create(map[string]any{
        "content": "alpha alpha",
        "original_name": "edit.txt",
        "content_mode": "raw",
    })
    if err != nil {
        return nil, err
    }
    createdMap, ok := created.(map[string]any)
    if !ok {
        return nil, fmt.Errorf("files.create returned %T", created)
    }
    fileID := createdMap["file_id"]
    _, ambiguousErr := files.Edit(map[string]any{
        "file_id": fileID,
        "search_text": "alpha",
        "replacement_text": "x",
    })
    if ambiguousErr == nil {
        return nil, fmt.Errorf("ambiguous edit must fail")
    }
    edited, err := files.Edit(map[string]any{
        "file_id": fileID,
        "search_text": "alpha",
        "replacement_text": "beta",
        "replace_all": true,
    })
    if err != nil {
        return nil, err
    }
    editedMap := edited.(map[string]any)
    body, err := files.GetBytes(map[string]any{"file_id": fileID})
    if err != nil {
        return nil, err
    }
    bodyMap := body.(map[string]any)
    _, err = files.Delete(map[string]any{"file_id": fileID})
    if err != nil {
        return nil, err
    }
    return map[string]any{
        "ambiguous": ambiguousErr.Error(),
        "replacements": editedMap["replacements"],
        "body": bodyMap["content_base64"],
    }, nil
}
""",
    "csharp": """
using System;
using System.Collections.Generic;
using System.Threading.Tasks;

async Task<object?> Run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var created = (Dictionary<string, object?>)(await files.Create(new Dictionary<string, object?> {
        ["content"] = "alpha alpha",
        ["original_name"] = "edit.txt",
        ["content_mode"] = "raw",
    }))!;
    string ambiguous;
    try
    {
        await files.Edit(new Dictionary<string, object?> {
            ["file_id"] = created["file_id"],
            ["search_text"] = "alpha",
            ["replacement_text"] = "x",
        });
        ambiguous = "";
    }
    catch (Exception exc)
    {
        ambiguous = exc.Message;
    }
    var edited = (Dictionary<string, object?>)(await files.Edit(new Dictionary<string, object?> {
        ["file_id"] = created["file_id"],
        ["search_text"] = "alpha",
        ["replacement_text"] = "beta",
        ["replace_all"] = true,
    }))!;
    var body = (Dictionary<string, object?>)(await files.GetBytes(new Dictionary<string, object?> {
        ["file_id"] = created["file_id"],
    }))!;
    await files.Delete(new Dictionary<string, object?> { ["file_id"] = created["file_id"] });
    return new Dictionary<string, object?> {
        ["ambiguous"] = ambiguous,
        ["replacements"] = edited["replacements"],
        ["body"] = body["content_base64"],
    };
}
""",
}

_RUNNER_PATHS = {
    "python": ("code_runner_python", "/code-runner-python/api/v1/execute"),
    "javascript": ("code_runner_node", "/code-runner-node/api/v1/execute"),
    "go": ("code_runner_go", "/code-runner-go/api/v1/execute"),
    "csharp": ("code_runner_csharp", "/code-runner-csharp/api/v1/execute"),
}


@pytest.mark.asyncio
async def test_files_edit_ambiguous_and_replace_all_on_every_runner(
    sandbox_services: dict[str, str],
) -> None:
    manifest = CapabilityManifest.model_validate(await fetch_manifest(sandbox_services))

    async def run_language(language: CapabilityLanguage, code: str) -> JsonObject:
        service_name, path = _RUNNER_PATHS[language]
        payload = _runner_request(
            language=language,
            code=code,
            company_id="system",
            user_id="test_user",
            manifest=manifest,
            args={},
        )
        async with AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{sandbox_services[service_name]}{path}",
                json=payload,
            )
            _ = response.raise_for_status()
        parsed = _execution(response)
        assert parsed.status == "completed", (language, parsed.error)
        if not isinstance(parsed.result, dict):
            raise AssertionError("result must be an object")
        return require_json_object(parsed.result, "result")

    languages: tuple[CapabilityLanguage, ...] = ("python", "javascript", "go", "csharp")
    for language in languages:
        result = await run_language(language, _EDIT_CODES[language])
        assert "matched" in _string_field(result, "ambiguous")
        replacements = result["replacements"]
        if isinstance(replacements, bool) or not isinstance(replacements, int):
            raise AssertionError("replacements must be an int")
        assert replacements == 2
        assert base64.b64decode(_string_field(result, "body")) == b"beta beta"



class _HttpObject(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="allow")


def _response_object(response: Response) -> JsonObject:
    return model_json_object(_HttpObject.model_validate(response.json()), "response")


def _object_field(payload: JsonObject, key: str) -> JsonObject:
    value = payload[key]
    if not isinstance(value, dict):
        raise AssertionError(f"{key} must be an object")
    return require_json_object(value, key)


def _string_field(payload: JsonObject, key: str) -> str:
    value = payload[key]
    if not isinstance(value, str) or value == "":
        raise AssertionError(f"{key} must be a non-empty string")
    return value


def _string_list(value: JsonValue) -> list[str]:
    if not isinstance(value, list):
        raise AssertionError("expected a list of strings")
    items: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise AssertionError("expected a list of strings")
        items.append(item)
    return items


def _execution(response: Response) -> CodeExecutionResponse:
    return CodeExecutionResponse.model_validate(response.json())


def _denial_message(parsed: CodeExecutionResponse) -> str:
    assert parsed.status == "failed", parsed
    assert parsed.error is not None
    return parsed.error.message.lower()


@pytest.mark.asyncio
@pytest.mark.timeout(600)
async def test_worker_typescript_replace_is_company_scoped_and_delete_removes_bytes(
    flows_service: None,
    sandbox_services: dict[str, str],
    auth_headers_system: dict[str, str],
    auth_headers_system_user2: dict[str, str],
    auth_headers_company2: dict[str, str],
    auth_token_company2: str,
    system_user_id: str,
    unique_id: str,
) -> None:
    """Смешанный граф python→typescript через flows_worker пишет файл в S3.

    Чужая компания не скачивает, не перезаписывает и не удаляет файл.
    Участник той же компании скачивает байты. После удаления владельцем
    скачивание и повторное чтение из раннера не находят объект.
    """
    _ = flows_service
    marker = f"created-{unique_id}"
    replaced = f"replaced-{unique_id}"
    flow_id = f"file_scope_{unique_id}"
    typescript_code = (
        "export async function run(args: Record<string, unknown>, state: Record<string, unknown>) {\n"
        "  const fileId = state.file_id;\n"
        "  if (typeof fileId !== 'string' || fileId.length === 0) {\n"
        "    throw new Error('file_id missing');\n"
        "  }\n"
        "  const read = await files.read({ file_ids: [fileId] });\n"
        "  const text = read.files[0].results[0].result;\n"
        f"  if (typeof text !== 'string' || !text.includes({marker!r})) {{\n"
        "    throw new Error('files.read missed created bytes: ' + String(text));\n"
        "  }\n"
        "  const metadata = await files.get_metadata({ file_id: fileId });\n"
        "  if (metadata.is_public !== false) {\n"
        "    throw new Error('files.create must stay private');\n"
        "  }\n"
        "  const updated = await files.replace({\n"
        "    file_id: fileId,\n"
        f"    content: {replaced!r},\n"
        "    content_mode: 'raw',\n"
        "  });\n"
        "  if (updated.file_id !== fileId) {\n"
        "    throw new Error('files.replace changed file_id');\n"
        "  }\n"
        "  const pipeline = Array.isArray(state.pipeline) ? state.pipeline : [];\n"
        "  state.pipeline = [...pipeline, 'typescript'];\n"
        "  state.read_text = text;\n"
        "  return { step: 'typescript' };\n"
        "}\n"
    )
    flow_payload = {
        "flow_id": flow_id,
        "name": "File company scope",
        "entry": "python_node",
        "nodes": {
            "python_node": {
                "node_type": "code",
                "language": "python",
                "code": (
                    "async def run(args, state):\n"
                    f"    created = await files.create(content={marker!r}, original_name='scope.txt', content_mode='raw')\n"
                    "    state['file_id'] = created['file_id']\n"
                    "    state['pipeline'] = ['python']\n"
                    "    return {'step': 'python'}\n"
                ),
            },
            "typescript_node": {
                "node_type": "code",
                "language": "typescript",
                "code": typescript_code,
            },
        },
        "edges": [
            {"from_node": "python_node", "to_node": "typescript_node"},
            {"from_node": "typescript_node", "to_node": None},
        ],
    }
    session_id = f"{flow_id}:ctx-{unique_id}"
    async with AsyncClient(base_url="http://127.0.0.1:9001", timeout=180.0) as client:
        created_flow = await client.post(
            "/flows/api/v1/flows/",
            headers=auth_headers_system,
            json=flow_payload,
        )
        assert created_flow.status_code == 200, created_flow.text
        submit = await client.post(
            "/flows/api/v1/tasks/submit",
            headers=auth_headers_system,
            json={
                "flow_id": flow_id,
                "session_id": session_id,
                "content": "run file scope",
            },
        )
        assert submit.status_code == 200, submit.text
        task = _response_object(submit)
        assert _string_field(_object_field(task, "status"), "state") == "TASK_STATE_COMPLETED"
        state_response = await client.get(
            "/flows/api/v1/tasks/state",
            params={"session_id": session_id},
            headers=auth_headers_system,
        )
        assert state_response.status_code == 200, state_response.text
        state = _response_object(state_response)
        file_id = _string_field(state, "file_id")
        assert _string_list(state["pipeline"]) == ["python", "typescript"]
        assert marker in _string_field(state, "read_text")
        owner_download = await client.get(
            f"/flows/api/v1/files/download/{file_id}",
            headers=auth_headers_system,
        )
        assert owner_download.status_code == 200, owner_download.text
        assert owner_download.content == replaced.encode()
        member_download = await client.get(
            f"/flows/api/v1/files/download/{file_id}",
            headers=auth_headers_system_user2,
        )
        assert member_download.status_code == 200, member_download.text
        assert member_download.content == replaced.encode()
        foreign_download = await client.get(
            f"/flows/api/v1/files/download/{file_id}",
            headers=auth_headers_company2,
        )
        assert foreign_download.status_code == 403, foreign_download.text

    company2 = get_token_service().validate_token(auth_token_company2)
    assert company2 is not None
    manifest = CapabilityManifest.model_validate(await fetch_manifest(sandbox_services))
    replace_code = (
        "async def run(args, state):\n"
        "    return await files.replace(file_id=args['file_id'], content='stolen', content_mode='raw')\n"
    )
    delete_code = (
        "async def run(args, state):\n"
        "    return await files.delete(file_id=args['file_id'])\n"
    )
    async with AsyncClient(timeout=60.0) as runner:
        for code in (replace_code, delete_code):
            denial = await runner.post(
                f"{sandbox_services['code_runner_python']}/code-runner-python/api/v1/execute",
                json=_runner_request(
                    language="python",
                    code=code,
                    company_id="company2",
                    user_id=company2.user_id,
                    manifest=manifest,
                    args={"file_id": file_id},
                ),
            )
            _ = denial.raise_for_status()
            message = _denial_message(_execution(denial))
            assert "company" in message or "denied" in message or "forbidden" in message

    delete_flow_id = f"file_scope_delete_{unique_id}"
    delete_flow = {
        "flow_id": delete_flow_id,
        "name": "File delete",
        "entry": "csharp_node",
        "nodes": {
            "csharp_node": {
                "node_type": "code",
                "language": "csharp",
                "code": (
                    "using System.Collections.Generic;\n"
                    "using System.Threading.Tasks;\n\n"
                    "async Task<object?> Run(Dictionary<string, object?> args, Dictionary<string, object?> state)\n"
                    "{\n"
                    f"    var deleted = await files.Delete(new Dictionary<string, object?> {{ [\"file_id\"] = \"{file_id}\" }});\n"
                    "    state[\"deleted\"] = deleted;\n"
                    "    return deleted;\n"
                    "}\n"
                ),
            },
        },
        "edges": [{"from_node": "csharp_node", "to_node": None}],
    }
    delete_session = f"{delete_flow_id}:ctx-{unique_id}"
    async with AsyncClient(base_url="http://127.0.0.1:9001", timeout=180.0) as client:
        created_delete_flow = await client.post(
            "/flows/api/v1/flows/",
            headers=auth_headers_system,
            json=delete_flow,
        )
        assert created_delete_flow.status_code == 200, created_delete_flow.text
        deleted = await client.post(
            "/flows/api/v1/tasks/submit",
            headers=auth_headers_system,
            json={
                "flow_id": delete_flow_id,
                "session_id": delete_session,
                "content": "delete file",
            },
        )
        assert deleted.status_code == 200, deleted.text
        deleted_task = _response_object(deleted)
        assert _string_field(_object_field(deleted_task, "status"), "state") == "TASK_STATE_COMPLETED"
        gone = await client.get(
            f"/flows/api/v1/files/download/{file_id}",
            headers=auth_headers_system,
        )
        assert gone.status_code == 404, gone.text

    async with AsyncClient(timeout=60.0) as runner:
        reread = await runner.post(
            f"{sandbox_services['code_runner_python']}/code-runner-python/api/v1/execute",
            json=_runner_request(
                language="python",
                code=(
                    "async def run(args, state):\n"
                    "    return await files.get_bytes(file_id=args['file_id'])\n"
                ),
                company_id="system",
                user_id=system_user_id,
                manifest=manifest,
                args={"file_id": file_id},
            ),
        )
        _ = reread.raise_for_status()
    reread_parsed = _execution(reread)
    assert reread_parsed.status == "failed", reread_parsed
    assert reread_parsed.error is not None
    assert "not found" in reread_parsed.error.message.lower()


def _listed_ids(payload: JsonObject, key: str) -> list[str]:
    raw = payload[key]
    if not isinstance(raw, list):
        raise AssertionError(f"{key} must be a list")
    file_ids: list[str] = []
    for item in raw:
        if not isinstance(item, dict):
            raise AssertionError(f"{key} items must be objects")
        file_ids.append(_string_field(require_json_object(item, key), "file_id"))
    return file_ids


@pytest.mark.asyncio
async def test_files_list_glob_grep_stay_inside_company(
    sandbox_services: dict[str, str],
    auth_headers_system: dict[str, str],
    auth_token_company2: str,
    system_user_id: str,
    unique_id: str,
) -> None:
    name = f"agent-search-{unique_id}.txt"
    needle = f"needle-{unique_id}"
    pattern = f"agent-search-{unique_id}*"
    flow_id = f"file_search_{unique_id}"
    session_id = f"{flow_id}:ctx-{unique_id}"
    typescript_code = (
        "export async function run(args: Record<string, unknown>, state: Record<string, unknown>) {\n"
        "  const fileName = state.file_name;\n"
        "  const fileId = state.file_id;\n"
        "  const needle = state.needle;\n"
        "  if (typeof fileName !== 'string' || typeof fileId !== 'string' || typeof needle !== 'string') {\n"
        "    throw new Error('search state missing');\n"
        "  }\n"
        "  const listed = await files.list({ name: fileName, limit: 20 });\n"
        "  if (!listed.items.some((item: {file_id: string}) => item.file_id === fileId)) {\n"
        "    throw new Error('files.list missed the file');\n"
        "  }\n"
        "  const matches = await files.grep({ pattern: needle, name: fileName, limit: 20 });\n"
        "  const hit = matches.matches.find((item: {file_id: string, line: number}) => item.file_id === fileId);\n"
        "  if (hit === undefined || hit.line !== 2) {\n"
        "    throw new Error('files.grep missed line 2');\n"
        "  }\n"
        "  state.pipeline = ['python', 'typescript'];\n"
        "  state.response = 'found';\n"
        "  return { step: 'typescript' };\n"
        "}\n"
    )
    flow_payload = {
        "flow_id": flow_id,
        "name": "File search",
        "entry": "python_node",
        "nodes": {
            "python_node": {
                "node_type": "code",
                "language": "python",
                "code": (
                    "async def run(args, state):\n"
                    f"    created = await files.create(content='head\\n{needle}\\n', original_name={name!r}, content_mode='raw')\n"
                    "    state['file_id'] = created['file_id']\n"
                    f"    state['file_name'] = {name!r}\n"
                    f"    state['needle'] = {needle!r}\n"
                    "    state['pipeline'] = ['python']\n"
                    "    return {'step': 'python'}\n"
                ),
            },
            "typescript_node": {
                "node_type": "code",
                "language": "typescript",
                "code": typescript_code,
            },
        },
        "edges": [
            {"from_node": "python_node", "to_node": "typescript_node"},
            {"from_node": "typescript_node", "to_node": None},
        ],
    }
    async with AsyncClient(base_url="http://127.0.0.1:9001", timeout=180.0) as client:
        created_flow = await client.post(
            "/flows/api/v1/flows/",
            headers=auth_headers_system,
            json=flow_payload,
        )
        assert created_flow.status_code == 200, created_flow.text
        submit = await client.post(
            "/flows/api/v1/tasks/submit",
            headers=auth_headers_system,
            json={"flow_id": flow_id, "session_id": session_id, "content": "search files"},
        )
        assert submit.status_code == 200, submit.text
        task = _response_object(submit)
        assert _string_field(_object_field(task, "status"), "state") == "TASK_STATE_COMPLETED"
        state_response = await client.get(
            "/flows/api/v1/tasks/state",
            params={"session_id": session_id},
            headers=auth_headers_system,
        )
        assert state_response.status_code == 200, state_response.text
        state = _response_object(state_response)
    assert _string_list(state["pipeline"]) == ["python", "typescript"]
    assert _string_field(state, "response") == "found"
    file_id = _string_field(state, "file_id")

    manifest = CapabilityManifest.model_validate(await fetch_manifest(sandbox_services))

    async def run(
        language: CapabilityLanguage,
        code: str,
        *,
        company_id: str,
        user_id: str,
        args: JsonObject,
    ) -> CodeExecutionResponse:
        service_name, path = _RUNNER_PATHS[language]
        async with AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{sandbox_services[service_name]}{path}",
                json=_runner_request(
                    language=language,
                    code=code,
                    company_id=company_id,
                    user_id=user_id,
                    manifest=manifest,
                    args=args,
                ),
            )
            _ = response.raise_for_status()
        return _execution(response)

    rejected = await run(
        "python",
        "async def run(args, state):\n    return await files.list(limit=0)\n",
        company_id="system",
        user_id=system_user_id,
        args={},
    )
    assert rejected.status == "failed", rejected
    assert rejected.error is not None
    assert "limit" in rejected.error.message

    globbed = await run(
        "javascript",
        """
async function run(args, state) {
  return await files.glob({ pattern: args.pattern, limit: 20 });
}
""",
        company_id="system",
        user_id=system_user_id,
        args={"pattern": pattern},
    )
    assert globbed.status == "completed", globbed.error
    assert file_id in _listed_ids(_completed_result_from(globbed), "items")

    grepped = await run(
        "go",
        """
package main

func Run(args map[string]any, state map[string]any) (any, error) {
    return files.Grep(map[string]any{
        "pattern": args["needle"],
        "name": args["name"],
        "limit": 20,
    })
}
""",
        company_id="system",
        user_id=system_user_id,
        args={"needle": needle, "name": name},
    )
    assert grepped.status == "completed", grepped.error
    assert file_id in _listed_ids(_completed_result_from(grepped), "matches")

    listed = await run(
        "csharp",
        """
using System.Collections.Generic;
using System.Threading.Tasks;

async Task<object?> Run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    return await files.List(new Dictionary<string, object?> {
        ["name"] = args["name"],
        ["limit"] = 20,
    });
}
""",
        company_id="system",
        user_id=system_user_id,
        args={"name": name},
    )
    assert listed.status == "completed", listed.error
    assert file_id in _listed_ids(_completed_result_from(listed), "items")

    company2 = get_token_service().validate_token(auth_token_company2)
    assert company2 is not None
    foreign = await run(
        "python",
        """
async def run(args, state):
    listed = await files.list(name=args['name'], limit=20)
    globbed = await files.glob(pattern=args['pattern'], limit=20)
    matches = await files.grep(pattern=args['needle'], name=args['name'], limit=20)
    return {'items': listed['items'], 'globbed': globbed['items'], 'matches': matches['matches']}
""",
        company_id="company2",
        user_id=company2.user_id,
        args={"name": name, "pattern": pattern, "needle": needle},
    )
    assert foreign.status == "completed", foreign.error
    foreign_result = _completed_result_from(foreign)
    assert file_id not in _listed_ids(foreign_result, "items")
    assert file_id not in _listed_ids(foreign_result, "globbed")
    assert file_id not in _listed_ids(foreign_result, "matches")

    deleted = await run(
        "python",
        "async def run(args, state):\n    return await files.delete(file_id=args['file_id'])\n",
        company_id="system",
        user_id=system_user_id,
        args={"file_id": file_id},
    )
    assert deleted.status == "completed", deleted.error
    deleted_result = _completed_result_from(deleted)
    assert deleted_result["deleted"] is True

    missing = await run(
        "python",
        "async def run(args, state):\n    return await files.list(name=args['name'], limit=20)\n",
        company_id="system",
        user_id=system_user_id,
        args={"name": name},
    )
    assert missing.status == "completed", missing.error
    assert file_id not in _listed_ids(_completed_result_from(missing), "items")


def _completed_result_from(parsed: CodeExecutionResponse) -> JsonObject:
    if not isinstance(parsed.result, dict):
        raise AssertionError("result must be an object")
    return require_json_object(parsed.result, "result")


def _child_object(payload: JsonObject, key: str) -> JsonObject:
    value = payload[key]
    if not isinstance(value, dict):
        raise AssertionError(f"{key} must be an object")
    return require_json_object(value, key)


def _match_line(payload: JsonObject, file_id: str) -> int | None:
    raw = payload["matches"]
    if not isinstance(raw, list):
        raise AssertionError("matches must be a list")
    found: int | None = None
    for item in raw:
        if not isinstance(item, dict):
            raise AssertionError("match must be an object")
        row = require_json_object(item, "match")
        if _string_field(row, "file_id") != file_id:
            continue
        line = row["line"]
        if isinstance(line, bool) or not isinstance(line, int):
            raise AssertionError("line must be an int")
        found = line
    return found


def _assert_name_search(
    payload: JsonObject,
    *,
    file_id: str,
    binary_file_id: str,
) -> None:
    listed = _listed_ids(_child_object(payload, "listed"), "items")
    assert file_id in listed
    assert binary_file_id in listed
    globbed = _listed_ids(_child_object(payload, "globbed"), "items")
    assert file_id in globbed
    assert binary_file_id not in globbed
    upper = _listed_ids(_child_object(payload, "upper"), "items")
    assert file_id not in upper
    matches = _child_object(payload, "matches")
    assert _match_line(matches, file_id) == 2
    assert _match_line(matches, binary_file_id) is None
    missed = _child_object(payload, "missed")
    assert _listed_ids(missed, "matches") == []


_SEARCH_PYTHON = """
async def run(args, state):
    listed = await files.list(name=args["upper_name"], limit=20)
    globbed = await files.glob(pattern=args["question_glob"], limit=20)
    upper = await files.glob(pattern=args["upper_glob"], limit=20)
    matches = await files.grep(pattern=args["needle"], name=args["stem"], glob="*.txt", limit=20)
    missed = await files.grep(pattern="no-such-needle", name=args["stem"], limit=20)
    limit_error = ""
    try:
        await files.list(limit=101)
    except Exception as exc:
        limit_error = str(exc)
    glob_error = ""
    try:
        await files.glob(pattern="")
    except Exception as exc:
        glob_error = str(exc)
    return {
        "listed": listed,
        "globbed": globbed,
        "upper": upper,
        "matches": matches,
        "missed": missed,
        "limit_error": limit_error,
        "glob_error": glob_error,
    }
"""

_SEARCH_JAVASCRIPT = """
async function run(args, state) {
  const listed = await files.list({ name: args.upper_name, limit: 20 });
  const globbed = await files.glob({ pattern: args.question_glob, limit: 20 });
  const upper = await files.glob({ pattern: args.upper_glob, limit: 20 });
  const matches = await files.grep({
    pattern: args.needle,
    name: args.stem,
    glob: "*.txt",
    limit: 20,
  });
  const missed = await files.grep({ pattern: "no-such-needle", name: args.stem, limit: 20 });
  return { listed, globbed, upper, matches, missed };
}
"""

_SEARCH_GO = """
package main

func Run(args map[string]any, state map[string]any) (any, error) {
    listed, err := files.List(map[string]any{"name": args["upper_name"], "limit": 20})
    if err != nil {
        return nil, err
    }
    globbed, err := files.Glob(map[string]any{"pattern": args["question_glob"], "limit": 20})
    if err != nil {
        return nil, err
    }
    upper, err := files.Glob(map[string]any{"pattern": args["upper_glob"], "limit": 20})
    if err != nil {
        return nil, err
    }
    matches, err := files.Grep(map[string]any{
        "pattern": args["needle"],
        "name": args["stem"],
        "glob": "*.txt",
        "limit": 20,
    })
    if err != nil {
        return nil, err
    }
    missed, err := files.Grep(map[string]any{
        "pattern": "no-such-needle",
        "name": args["stem"],
        "limit": 20,
    })
    if err != nil {
        return nil, err
    }
    return map[string]any{
        "listed": listed,
        "globbed": globbed,
        "upper": upper,
        "matches": matches,
        "missed": missed,
    }, nil
}
"""

_SEARCH_CSHARP = """
using System.Collections.Generic;
using System.Threading.Tasks;

async Task<object?> Run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var listed = await files.List(new Dictionary<string, object?> {
        ["name"] = args["upper_name"],
        ["limit"] = 20,
    });
    var globbed = await files.Glob(new Dictionary<string, object?> {
        ["pattern"] = args["question_glob"],
        ["limit"] = 20,
    });
    var upper = await files.Glob(new Dictionary<string, object?> {
        ["pattern"] = args["upper_glob"],
        ["limit"] = 20,
    });
    var matches = await files.Grep(new Dictionary<string, object?> {
        ["pattern"] = args["needle"],
        ["name"] = args["stem"],
        ["glob"] = "*.txt",
        ["limit"] = 20,
    });
    var missed = await files.Grep(new Dictionary<string, object?> {
        ["pattern"] = "no-such-needle",
        ["name"] = args["stem"],
        ["limit"] = 20,
    });
    return new Dictionary<string, object?> {
        ["listed"] = listed,
        ["globbed"] = globbed,
        ["upper"] = upper,
        ["matches"] = matches,
        ["missed"] = missed,
    };
}
"""


@pytest.mark.asyncio
async def test_files_search_variations_on_every_language(
    sandbox_services: dict[str, str],
    auth_headers_system: dict[str, str],
    auth_token_company2: str,
    system_user_id: str,
    unique_id: str,
) -> None:
    stem = f"agent-vary-{unique_id}"
    name = f"{stem}.txt"
    binary_name = f"{stem}.bin"
    needle = f"needle-{unique_id}"
    question_glob = f"{stem}.t?t"
    upper_glob = f"{stem}.TXT"
    upper_name = stem.upper()
    binary_b64 = base64.b64encode(b"\xff\xfe\x00" + needle.encode()).decode()
    flow_id = f"file_vary_{unique_id}"
    session_id = f"{flow_id}:ctx-{unique_id}"
    typescript_code = (
        "export async function run(args: Record<string, unknown>, state: Record<string, unknown>) {\n"
        "  const fileId = state.file_id;\n"
        "  const binaryId = state.binary_file_id;\n"
        "  const upperName = state.upper_name;\n"
        "  const questionGlob = state.question_glob;\n"
        "  const upperGlob = state.upper_glob;\n"
        "  const needle = state.needle;\n"
        "  const stem = state.stem;\n"
        "  if (\n"
        "    typeof fileId !== 'string' || typeof binaryId !== 'string' || typeof upperName !== 'string'\n"
        "    || typeof questionGlob !== 'string' || typeof upperGlob !== 'string'\n"
        "    || typeof needle !== 'string' || typeof stem !== 'string'\n"
        "  ) {\n"
        "    throw new Error('search state missing');\n"
        "  }\n"
        "  const listed = await files.list({ name: upperName, limit: 20 });\n"
        "  const ids = listed.items.map((item: {file_id: string}) => item.file_id);\n"
        "  if (!ids.includes(fileId) || !ids.includes(binaryId)) {\n"
        "    throw new Error('files.list missed a file');\n"
        "  }\n"
        "  const globbed = await files.glob({ pattern: questionGlob, limit: 20 });\n"
        "  const globIds = globbed.items.map((item: {file_id: string}) => item.file_id);\n"
        "  if (!globIds.includes(fileId) || globIds.includes(binaryId)) {\n"
        "    throw new Error('files.glob question mark failed');\n"
        "  }\n"
        "  const upper = await files.glob({ pattern: upperGlob, limit: 20 });\n"
        "  if (upper.items.some((item: {file_id: string}) => item.file_id === fileId)) {\n"
        "    throw new Error('files.glob must be case sensitive');\n"
        "  }\n"
        "  const matches = await files.grep({ pattern: needle, name: stem, glob: '*.txt', limit: 20 });\n"
        "  const hit = matches.matches.find((item: {file_id: string, line: number}) => item.file_id === fileId);\n"
        "  if (hit === undefined || hit.line !== 2) {\n"
        "    throw new Error('files.grep glob missed line 2');\n"
        "  }\n"
        "  if (matches.matches.some((item: {file_id: string}) => item.file_id === binaryId)) {\n"
        "    throw new Error('files.grep matched a binary file');\n"
        "  }\n"
        "  const missed = await files.grep({ pattern: 'no-such-needle', name: stem, limit: 20 });\n"
        "  if (missed.matches.length !== 0) {\n"
        "    throw new Error('missing needle must return no matches');\n"
        "  }\n"
        "  state.pipeline = ['python', 'typescript'];\n"
        "  state.response = 'varied';\n"
        "  return { step: 'typescript' };\n"
        "}\n"
    )
    flow_payload = {
        "flow_id": flow_id,
        "name": "File search variations",
        "entry": "python_node",
        "nodes": {
            "python_node": {
                "node_type": "code",
                "language": "python",
                "code": (
                    "async def run(args, state):\n"
                    f"    created = await files.create(content='head\\n{needle}\\n', original_name={name!r}, content_mode='raw')\n"
                    f"    binary = await files.create(content={binary_b64!r}, original_name={binary_name!r}, content_mode='base64')\n"
                    "    state['file_id'] = created['file_id']\n"
                    "    state['binary_file_id'] = binary['file_id']\n"
                    f"    state['stem'] = {stem!r}\n"
                    f"    state['needle'] = {needle!r}\n"
                    f"    state['question_glob'] = {question_glob!r}\n"
                    f"    state['upper_glob'] = {upper_glob!r}\n"
                    f"    state['upper_name'] = {upper_name!r}\n"
                    "    state['pipeline'] = ['python']\n"
                    "    return {'step': 'python'}\n"
                ),
            },
            "typescript_node": {
                "node_type": "code",
                "language": "typescript",
                "code": typescript_code,
            },
        },
        "edges": [
            {"from_node": "python_node", "to_node": "typescript_node"},
            {"from_node": "typescript_node", "to_node": None},
        ],
    }
    async with AsyncClient(base_url="http://127.0.0.1:9001", timeout=180.0) as client:
        created_flow = await client.post(
            "/flows/api/v1/flows/",
            headers=auth_headers_system,
            json=flow_payload,
        )
        assert created_flow.status_code == 200, created_flow.text
        submit = await client.post(
            "/flows/api/v1/tasks/submit",
            headers=auth_headers_system,
            json={"flow_id": flow_id, "session_id": session_id, "content": "vary files"},
        )
        assert submit.status_code == 200, submit.text
        task = _response_object(submit)
        assert _string_field(_object_field(task, "status"), "state") == "TASK_STATE_COMPLETED"
        state_response = await client.get(
            "/flows/api/v1/tasks/state",
            params={"session_id": session_id},
            headers=auth_headers_system,
        )
        assert state_response.status_code == 200, state_response.text
        state = _response_object(state_response)
    assert _string_list(state["pipeline"]) == ["python", "typescript"]
    assert _string_field(state, "response") == "varied"
    file_id = _string_field(state, "file_id")
    binary_file_id = _string_field(state, "binary_file_id")
    search_args: JsonObject = {
        "upper_name": upper_name,
        "question_glob": question_glob,
        "upper_glob": upper_glob,
        "needle": needle,
        "stem": stem,
        "file_id": file_id,
        "binary_file_id": binary_file_id,
    }
    manifest = CapabilityManifest.model_validate(await fetch_manifest(sandbox_services))

    async def run(language: CapabilityLanguage, code: str, *, company_id: str, user_id: str, args: JsonObject) -> CodeExecutionResponse:
        service_name, path = _RUNNER_PATHS[language]
        async with AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{sandbox_services[service_name]}{path}",
                json=_runner_request(
                    language=language,
                    code=code,
                    company_id=company_id,
                    user_id=user_id,
                    manifest=manifest,
                    args=args,
                ),
            )
            _ = response.raise_for_status()
        return _execution(response)

    python_search = await run(
        "python",
        _SEARCH_PYTHON,
        company_id="system",
        user_id=system_user_id,
        args=search_args,
    )
    assert python_search.status == "completed", python_search.error
    python_result = _completed_result_from(python_search)
    _assert_name_search(python_result, file_id=file_id, binary_file_id=binary_file_id)
    assert "limit" in _string_field(python_result, "limit_error")
    assert "pattern" in _string_field(python_result, "glob_error")

    searches: tuple[tuple[CapabilityLanguage, str], ...] = (
        ("javascript", _SEARCH_JAVASCRIPT),
        ("go", _SEARCH_GO),
        ("csharp", _SEARCH_CSHARP),
    )
    for language, code in searches:
        searched = await run(
            language,
            code,
            company_id="system",
            user_id=system_user_id,
            args=search_args,
        )
        assert searched.status == "completed", (language, searched.error)
        _assert_name_search(
            _completed_result_from(searched),
            file_id=file_id,
            binary_file_id=binary_file_id,
        )

    company2 = get_token_service().validate_token(auth_token_company2)
    assert company2 is not None
    foreign = await run(
        "python",
        """
async def run(args, state):
    listed = await files.list(name=args["stem"], limit=20)
    matches = await files.grep(pattern=args["needle"], name=args["stem"], limit=20)
    return {"items": listed["items"], "matches": matches["matches"]}
""",
        company_id="company2",
        user_id=company2.user_id,
        args={"stem": stem, "needle": needle},
    )
    assert foreign.status == "completed", foreign.error
    foreign_result = _completed_result_from(foreign)
    assert file_id not in _listed_ids(foreign_result, "items")
    assert binary_file_id not in _listed_ids(foreign_result, "items")
    assert file_id not in _listed_ids(foreign_result, "matches")
    assert binary_file_id not in _listed_ids(foreign_result, "matches")

    deleted = await run(
        "python",
        """
async def run(args, state):
    text = await files.delete(file_id=args["file_id"])
    binary = await files.delete(file_id=args["binary_file_id"])
    return {"text": text["deleted"], "binary": binary["deleted"]}
""",
        company_id="system",
        user_id=system_user_id,
        args={"file_id": file_id, "binary_file_id": binary_file_id},
    )
    assert deleted.status == "completed", deleted.error
    deleted_result = _completed_result_from(deleted)
    assert deleted_result["text"] is True
    assert deleted_result["binary"] is True


def _virtual_pages() -> str:
    def window(marker: str) -> str:
        prefix = f"{marker}\n"
        return prefix + ("x" * (DEFAULT_VIRTUAL_PAGE_SIZE - len(prefix)))

    return window("PAGE0") + window("PAGE1") + "PAGE2-END\n"


@pytest.mark.asyncio
async def test_files_read_walks_virtual_pages_across_languages(
    sandbox_services: dict[str, str],
    auth_headers_system: dict[str, str],
    auth_token_company2: str,
    system_user_id: str,
    unique_id: str,
) -> None:
    content = _virtual_pages()
    name = f"pages-{unique_id}.txt"
    flow_id = f"file_pages_{unique_id}"
    session_id = f"{flow_id}:ctx-{unique_id}"
    python_code = (
        "async def run(args, state):\n"
        f"    created = await files.create(content={content!r}, original_name={name!r}, content_mode='raw')\n"
        "    read = await files.read(file_ids=[created['file_id']], page_start=0, page_end=0, budget=100000)\n"
        "    file = read['files'][0]\n"
        "    text = file['results'][0]['result']\n"
        "    if 'PAGE0' not in text or 'PAGE1' in text:\n"
        "        raise RuntimeError('page 0 window is wrong')\n"
        "    if file['pages_total'] < 3:\n"
        "        raise RuntimeError('text was not split into virtual pages')\n"
        "    continuation = file['continuation']\n"
        "    if continuation['has_more'] is not True or continuation['next_page_start'] != 1:\n"
        "        raise RuntimeError('continuation must point at page 1')\n"
        "    hint = continuation['next_actions'][0]\n"
        "    if 'file_ids=' not in hint or 'names=' in hint:\n"
        "        raise RuntimeError(hint)\n"
        "    state['file_id'] = created['file_id']\n"
        "    state['next_page'] = continuation['next_page_start']\n"
        "    state['pipeline'] = ['python']\n"
        "    state['saw0'] = True\n"
        "    return {'step': 'python'}\n"
    )
    typescript_code = """
export async function run(args: Record<string, unknown>, state: Record<string, unknown>) {
  const page = state.next_page;
  const fileId = state.file_id;
  if (typeof page !== "number" || typeof fileId !== "string") {
    throw new Error("page state missing");
  }
  const read = await files.read({
    file_ids: [fileId],
    page_start: page,
    page_end: page,
    budget: 100000,
  });
  const file = read.files[0];
  const text = String(file.results[0].result);
  if (!text.includes("PAGE1") || text.includes("PAGE2-END")) {
    throw new Error("page 1 window is wrong");
  }
  if (file.continuation.next_page_start !== page + 1) {
    throw new Error("continuation did not advance");
  }
  const pipeline = Array.isArray(state.pipeline) ? state.pipeline : [];
  state.pipeline = [...pipeline, "typescript"];
  state.next_page = file.continuation.next_page_start;
  state.saw1 = true;
  return { step: "typescript" };
}
"""
    go_code = """
package main

import "strings"

func Run(args map[string]any, state map[string]any) (any, error) {
    read, err := files.Read(map[string]any{
        "file_ids": []any{state["file_id"]},
        "page_start": state["next_page"],
        "page_end": state["next_page"],
        "budget": 100000,
    })
    if err != nil {
        return nil, err
    }
    readMap := read.(map[string]any)
    filesRaw := readMap["files"].([]any)
    file := filesRaw[0].(map[string]any)
    results := file["results"].([]any)
    page := results[0].(map[string]any)
    text := page["result"].(string)
    if !strings.Contains(text, "PAGE2-END") {
        return nil, fmtError("page 2 window is wrong")
    }
    continuation := file["continuation"].(map[string]any)
    if continuation["has_more"] != false {
        return nil, fmtError("last page must end the walk")
    }
    pipeline := state["pipeline"].([]any)
    state["pipeline"] = append(pipeline, "go")
    state["saw2"] = true
    state["response"] = "paged"
    return map[string]any{"step": "go"}, nil
}

func fmtError(message string) error {
    return &walkError{message}
}

type walkError struct{ message string }

func (err *walkError) Error() string { return err.message }
"""
    csharp_code = """
using System.Collections.Generic;
using System.Text.Json;
using System.Threading.Tasks;

async Task<object?> Run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var read = await files.Read(new Dictionary<string, object?> {
        ["file_ids"] = new List<object?> { state["file_id"] },
        ["page_start"] = 50,
        ["page_end"] = 50,
        ["budget"] = 100000,
    });
    var text = JsonSerializer.Serialize(read);
    if (!text.Contains("out_of_range"))
    {
        throw new System.InvalidOperationException(text);
    }
    state["saw_range"] = true;
    return text;
}
"""
    flow_payload = {
        "flow_id": flow_id,
        "name": "File page walk",
        "entry": "python_node",
        "nodes": {
            "python_node": {"node_type": "code", "language": "python", "code": python_code},
            "typescript_node": {"node_type": "code", "language": "typescript", "code": typescript_code},
            "go_node": {"node_type": "code", "language": "go", "code": go_code},
            "csharp_node": {"node_type": "code", "language": "csharp", "code": csharp_code},
        },
        "edges": [
            {"from_node": "python_node", "to_node": "typescript_node"},
            {"from_node": "typescript_node", "to_node": "go_node"},
            {"from_node": "go_node", "to_node": "csharp_node"},
            {"from_node": "csharp_node", "to_node": None},
        ],
    }
    async with AsyncClient(base_url="http://127.0.0.1:9001", timeout=180.0) as client:
        created_flow = await client.post(
            "/flows/api/v1/flows/",
            headers=auth_headers_system,
            json=flow_payload,
        )
        assert created_flow.status_code == 200, created_flow.text
        submit = await client.post(
            "/flows/api/v1/tasks/submit",
            headers=auth_headers_system,
            json={"flow_id": flow_id, "session_id": session_id, "content": "walk pages"},
        )
        assert submit.status_code == 200, submit.text
        task = _response_object(submit)
        assert _string_field(_object_field(task, "status"), "state") == "TASK_STATE_COMPLETED", task
        state_response = await client.get(
            "/flows/api/v1/tasks/state",
            params={"session_id": session_id},
            headers=auth_headers_system,
        )
        assert state_response.status_code == 200, state_response.text
        state = _response_object(state_response)
    assert _string_list(state["pipeline"]) == ["python", "typescript", "go"]
    assert state["saw0"] is True
    assert state["saw1"] is True
    assert state["saw2"] is True
    assert state["saw_range"] is True
    file_id = _string_field(state, "file_id")

    manifest = CapabilityManifest.model_validate(await fetch_manifest(sandbox_services))

    async def run(language: CapabilityLanguage, code: str, *, company_id: str, user_id: str, args: JsonObject) -> CodeExecutionResponse:
        service_name, path = _RUNNER_PATHS[language]
        async with AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{sandbox_services[service_name]}{path}",
                json=_runner_request(
                    language=language,
                    code=code,
                    company_id=company_id,
                    user_id=user_id,
                    manifest=manifest,
                    args=args,
                ),
            )
            _ = response.raise_for_status()
        return _execution(response)

    walked = await run(
        "javascript",
        """
async function run(args, state) {
  let page = 0;
  const parts = [];
  for (let step = 0; step < 10; step += 1) {
    const read = await files.read({
      file_ids: [args.file_id],
      page_start: page,
      page_end: page,
      budget: 100000,
    });
    const file = read.files[0];
    if (file.stop_reason === "out_of_range") {
      throw new Error("walk fell off the file");
    }
    parts.push(String(file.results[0].result));
    if (!file.continuation.has_more) {
      return { pages: parts.length, text: parts.join("") };
    }
    page = file.continuation.next_page_start;
  }
  throw new Error("walk did not finish");
}
""",
        company_id="system",
        user_id=system_user_id,
        args={"file_id": file_id},
    )
    assert walked.status == "completed", walked.error
    walked_result = _completed_result_from(walked)
    walked_text = _string_field(walked_result, "text")
    assert "PAGE0" in walked_text
    assert "PAGE1" in walked_text
    assert "PAGE2-END" in walked_text
    pages = walked_result["pages"]
    assert isinstance(pages, int) and not isinstance(pages, bool)
    assert pages >= 3

    company2 = get_token_service().validate_token(auth_token_company2)
    assert company2 is not None
    foreign = await run(
        "python",
        """
async def run(args, state):
    return await files.read(file_ids=[args["file_id"]], page_start=0, page_end=0, budget=100000)
""",
        company_id="company2",
        user_id=company2.user_id,
        args={"file_id": file_id},
    )
    assert foreign.status == "failed", foreign
    assert foreign.error is not None
    foreign_message = foreign.error.message.lower()
    assert "company" in foreign_message or "denied" in foreign_message or "forbidden" in foreign_message

    deleted = await run(
        "python",
        """
async def run(args, state):
    return await files.delete(file_id=args["file_id"])
""",
        company_id="system",
        user_id=system_user_id,
        args={"file_id": file_id},
    )
    assert deleted.status == "completed", deleted.error



