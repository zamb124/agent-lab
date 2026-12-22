"""Real Files, Documents, OpenFGA and NETWORKLE. Private bank citations never store file text."""

from __future__ import annotations

import asyncio

import pytest

from apps.flows.src.runtime.llm_context_memory import NetworkleContextMemorySource
from apps.flows.tools.builtin_catalog import builtin_tools
from apps.networkle.models.networkle_entity import NetworkleEntity
from apps.networkle.models.relationship import Relationship
from core.capabilities.networkle_capabilities import NETWORKLE
from core.clients.networkle_client import NetworkleClient
from core.clients.networkle_models import NetworkleMemoryReflectArgs
from core.clients.sandbox_client import SandboxClient
from core.clients.service_client import ServiceClient, ServiceClientError
from core.context import require_context
from core.files.reader.extract_cache import extract_cache_key
from core.files.reader.models import ReadFileEnvelope
from core.files.selection import FileSelection
from core.llm_context.sources import LLMContextSourceRequest
from core.types import JsonObject, require_json_array, require_json_object
from tests.core.files.corpus.e2e_helpers import capability_files_read_request, file_caller
from tests.fixtures.auth import service_client_asgi_auth_context
from tests.flows.fixtures.state import workflow_state
from tests.networkle.memory_prompt import (
    CaptureModel,
    QueueModel,
    queue_response,
    reflect_variables,
)
from tests.networkle.memory_test_helpers import (
    IMPORT,
    SUBJECT,
    commit_evidence,
    ensure_memory_namespace,
    preview_evidence,
    recall_evidence,
    upload_evidence,
)
from tests.office.access_helpers import (
    create_private_catalog,
    patch_access_members,
)

pytestmark = [
    pytest.mark.no_test_doubles(allow_mock_llm=True),
    pytest.mark.usefixtures("networkle_service", "office_service", "sandbox_service"),
    pytest.mark.asyncio, pytest.mark.timeout(180), pytest.mark.real_taskiq,
]
FIRST = "Payment is due in ten days."
SECOND = "Payment is due in twenty days."


async def test_import_resume_and_concurrent_retry(networkle_client, office_client, auth_headers_system, unique_id):
    headers = auth_headers_system
    ns = f"memdocs-{unique_id}"
    await ensure_memory_namespace(networkle_client, headers, ns)
    catalog = await create_private_catalog(office_client, headers, unique_id)
    first = await upload_evidence(office_client, headers, catalog, "contract", FIRST)
    second = await upload_evidence(office_client, headers, catalog, "annex", FIRST)
    packet, preview = await preview_evidence(networkle_client, headers, ns, [first, second, first])
    assert len(preview) == 2
    assert {item["excerpt"] for item in preview} == {FIRST}
    fid = preview[0]["fact_id"]
    assert await NetworkleEntity.get(fid) is None
    changed = await networkle_client.post(IMPORT, headers=headers, json={**packet, "selections": [first]})
    assert changed.status_code == 409
    assert await NetworkleEntity.get(fid) is None
    # A prefix has already been persisted when the caller loses its connection.
    prefix, _ = await preview_evidence(networkle_client, headers, ns, [first])
    saved, = await commit_evidence(networkle_client, headers, prefix)
    # Reproduce a stop between persisting a proof and linking it to the fact.
    assert await Relationship.delete_by_company_and_relationship_id("system", saved["relationship_id"]) == 1
    assert fid not in await recall_evidence(networkle_client, headers, ns)
    a, b = await asyncio.gather(commit_evidence(networkle_client, headers, packet), commit_evidence(networkle_client, headers, packet))
    assert a == b == await commit_evidence(networkle_client, headers, packet)
    assert a[0] == saved
    assert {item["fact_id"] for item in a} == {fid}
    assert len({item["relationship_id"] for item in a}) == 2
    edges = await Relationship.list_touching_in_company_unordered(fid, "system")
    assert {edge.relationship_id for edge in edges if edge.relationship_type == "supports"} == {
        item["relationship_id"] for item in a
    }
    recalled = await recall_evidence(networkle_client, headers, ns)
    assert set(recalled) == {fid}, recalled
    assert recalled[fid]["content"] == FIRST
    assert {p["ref"]["file_id"] for p in recalled[fid]["file_evidence"]} == {
        FileSelection.model_validate(selection["ref"]).file_id for selection in (first, second)
    }
    for entity_id in (fid, *recalled[fid]["evidence_entity_ids"]):
        row = await NetworkleEntity.get(entity_id)
        assert row and FIRST not in row.model_dump_json()


async def test_correction_preserves_independent_support(networkle_client, office_client, auth_headers_system, unique_id):
    headers = auth_headers_system
    ns = f"memedit-{unique_id}"
    await ensure_memory_namespace(networkle_client, headers, ns)
    catalog = await create_private_catalog(office_client, headers, unique_id)
    original = await upload_evidence(office_client, headers, catalog, "schedule", FIRST + " " + SECOND, end=len(FIRST))
    annex = await upload_evidence(office_client, headers, catalog, "annex", FIRST)
    packet, _ = await preview_evidence(networkle_client, headers, ns, [original, annex])
    a, b = await commit_evidence(networkle_client, headers, packet)
    initial_id = a["fact_id"]
    correction = {
        **original, "start": len(FIRST) + 1, "end": len(FIRST) + 1 + len(SECOND),
        "replaces": a["evidence"]["note_id"],
    }
    update, _ = await preview_evidence(networkle_client, headers, ns, [correction])
    revised, = await commit_evidence(networkle_client, headers, update)
    revised_id = revised["fact_id"]
    assert revised_id != initial_id and revised["excerpt"] == SECOND
    await commit_evidence(networkle_client, headers, packet)
    facts = await recall_evidence(networkle_client, headers, ns)
    assert set(facts) == {initial_id, revised_id}, facts
    assert facts[initial_id]["evidence_entity_ids"] == [b["evidence"]["note_id"]]
    assert facts[revised_id]["file_evidence"][0]["replaces"] == a["evidence"]["note_id"]
    assert facts[revised_id]["alternative_fact_ids"] == [initial_id]
    assert facts[initial_id]["alternative_fact_ids"] == [revised_id]
    removed = await office_client.delete(
        f"/documents/api/v1/documents/{FileSelection.model_validate(annex['ref']).file_id}", headers=headers
    )
    assert removed.status_code == 204, removed.text
    live = await recall_evidence(networkle_client, headers, ns)
    assert set(live) == {revised_id}
    assert live[revised_id]["content"] == SECOND and not live[revised_id]["alternative_fact_ids"]
    rejected = await networkle_client.post(IMPORT, headers=headers, json=packet)
    assert rejected.status_code == 403, rejected.text
    assert await NetworkleEntity.get(a["evidence"]["note_id"]) is not None


async def test_source_revocation_keeps_bank_but_hides_quotes(
    networkle_client, office_client, frontend_client, auth_headers_system, auth_headers_system_user2, system_user2_id, unique_id,
    mock_llm_redis: QueueModel, mock_llm_capture: CaptureModel, networkle_di, sandbox_client, frontend_di,
):
    owner, peer = auth_headers_system, auth_headers_system_user2
    namespace = f"memaccess-{unique_id}"
    await ensure_memory_namespace(networkle_client, owner, namespace)
    catalog = await create_private_catalog(office_client, owner, unique_id)
    selection = await upload_evidence(office_client, owner, catalog, "terms", FIRST)
    packet, _ = await preview_evidence(networkle_client, owner, namespace, [selection])
    item, = await commit_evidence(networkle_client, owner, packet)
    ref = require_json_object(selection["ref"])
    fid = ref["file_id"]
    assert isinstance(fid, str) and isinstance(ref["checksum"], str)
    path = f"/documents/api/v1/documents/{fid}/access"
    await patch_access_members(
        office_client, owner, resource_path=path, members=[{"user_id": system_user2_id, "relation": "viewer"}],
    )
    endpoints = (
        f"/documents/api/v1/files/{fid}/preview", f"/documents/api/v1/files/download/{fid}",
        f"/documents/api/v1/files/{fid}",
    )
    for url in endpoints:
        response = await office_client.get(url, headers=peer)
        assert response.status_code == 200, response.text
    visible = await recall_evidence(networkle_client, peer, namespace)
    assert visible[item["fact_id"]]["content"] == FIRST
    # Reflection uses the same live sources as recall. A topic is not a quotation.
    async def reflect():
        scripted: JsonObject = {
            "answer": "See payment terms.", "confidence": 0.9, "insufficient_evidence": False,
            "citations": [{"entity_id": item["fact_id"], "quote": text} for text in (FIRST, SUBJECT)],
        }
        with service_client_asgi_auth_context(peer):
            await queue_response(mock_llm_redis, scripted)
            result = await networkle_di.entity_service.reflect_namespace(
                NetworkleMemoryReflectArgs(namespace=namespace, query=SUBJECT, read_scope="bank")
            )
        return result.model_dump(mode="json")["citations"], (await reflect_variables(mock_llm_capture))["evidence_json"]

    quotes, prompt = await reflect()
    assert FIRST in prompt and fid not in prompt
    quote, = quotes
    assert quote["quote"] == FIRST and quote["file_evidence"] == [item["evidence"]]
    call = file_caller(sandbox_client.call, capability_files_read_request(
        user_id=system_user2_id, file_ids=[fid], context_id=unique_id,
    ))
    part = ReadFileEnvelope.model_validate(await call("read", {"refs": [ref], "budget": 5}))
    cursor = part.files[0].continuation.cursor
    assert cursor
    assert "Payment" in str(await call("grep", {"refs": [ref], "pattern": "Payment"}))
    with service_client_asgi_auth_context(peer):
        key = extract_cache_key(file_id=fid, checksum=ref["checksum"])
    assert key and await frontend_di.redis_client.get(key) is not None
    await patch_access_members(office_client, owner, resource_path=path, members=[])

    async def check_revoked():
        quotes, prompt = await reflect()
        assert not quotes and FIRST not in prompt
        for url in endpoints:
            denied = await office_client.get(url, headers=peer)
            assert denied.status_code == 403 and FIRST not in denied.text, denied.text
        for operation, params in (
            ("read", {"refs": [ref]}), ("read", {"cursors": [cursor]}),
            ("read", {"refs": [ref], "mode": "overview"}),
            ("grep", {"refs": [ref], "pattern": "Payment"}),
            ("create", {"original_name": "export.txt", "parts": [ref]}),
        ):
            with pytest.raises(ServiceClientError) as error:
                await call(operation, require_json_object(params))
            assert error.value.status_code == 403
        assert item["fact_id"] not in await recall_evidence(networkle_client, peer, namespace)
        entities = "/networkle/api/v1/entities"
        mentions = await networkle_client.post(
            f"{entities}/search/mentions", headers=peer, json={"namespace": namespace, "text": SUBJECT},
        )
        export = await networkle_client.get(f"{entities}/export", headers=peer, params={"namespace": namespace})
        assert export.status_code == 200, export.text
        exported = await office_client.get(
            f"/documents/api/v1/files/download/{export.json()['file_id']}", headers=peer,
        )
        views = [mentions, exported]
        for entity_id in (item["fact_id"], item["evidence"]["note_id"]):
            for suffix in ("", "/relationships"):
                views.append(await networkle_client.get(f"{entities}/{entity_id}{suffix}", headers=peer))
        for view in views:
            assert view.status_code == 200, view.text
            assert fid not in view.text and ref["checksum"] not in view.text and FIRST not in view.text

    await check_revoked()
    assert await frontend_di.redis_client.delete(key) == 1
    await check_revoked()
    assert await frontend_di.redis_client.get(key) is None
    assert item["fact_id"] in await recall_evidence(networkle_client, owner, namespace)


async def test_source_version_requires_review(networkle_client, office_client, frontend_di, auth_headers_system, unique_id):
    headers = auth_headers_system
    namespace = f"memedit-{unique_id}"
    await ensure_memory_namespace(networkle_client, headers, namespace)
    catalog = await create_private_catalog(office_client, headers, unique_id)
    selection = await upload_evidence(office_client, headers, catalog, "terms", FIRST)
    packet, _ = await preview_evidence(networkle_client, headers, namespace, [selection])
    saved, = await commit_evidence(networkle_client, headers, packet)
    assert saved["fact_id"] in await recall_evidence(networkle_client, headers, namespace)
    files = frontend_di.files_service
    ref = require_json_object(selection["ref"])
    preview_url = f"/documents/api/v1/files/{ref['file_id']}/preview"
    preview = await office_client.get(preview_url, headers=headers)
    assert preview.status_code == 200 and FIRST in preview.json()["text"]
    replacement = await files.replace_content(
        await files.get(ref["file_id"]), SECOND.encode(), content_type="text/plain", expected_checksum=ref["checksum"],
    )
    assert replacement.checksum != ref["checksum"]
    refreshed = await office_client.get(preview_url, headers=headers)
    assert refreshed.status_code == 200 and SECOND in refreshed.json()["text"] and FIRST not in refreshed.text
    assert refreshed.json()["pages"][0]["ref"]["checksum"] == replacement.checksum
    assert saved["fact_id"] not in await recall_evidence(networkle_client, headers, namespace)
    rejected = await networkle_client.post(IMPORT, headers=headers, json=packet)
    assert rejected.status_code == 403, rejected.text
    updated = {
        **selection, "ref": {**ref, "checksum": replacement.checksum},
        "end": len(SECOND), "replaces": saved["evidence"]["note_id"],
    }
    reviewed, _ = await preview_evidence(networkle_client, headers, namespace, [updated])
    corrected, = await commit_evidence(networkle_client, headers, reviewed)
    live = await recall_evidence(networkle_client, headers, namespace)
    assert set(live) == {corrected["fact_id"]}
    assert live[corrected["fact_id"]]["content"] == SECOND


@pytest.mark.usefixtures("app")
async def test_import_tool_sdk_and_read_only_policy(
    networkle_client, office_client, auth_headers_system, auth_headers_system_user2, unique_id,
):
    headers = auth_headers_system
    ns = f"memtools-{unique_id}"
    await ensure_memory_namespace(networkle_client, headers, ns)
    catalog = await create_private_catalog(office_client, headers, unique_id)
    selection = await upload_evidence(office_client, headers, catalog, "terms", FIRST)
    args: JsonObject = {"namespace": ns, "selections": [selection]}
    denied = await networkle_client.post(IMPORT, headers=auth_headers_system_user2, json=args)
    assert denied.status_code in (403, 404), denied.text
    with service_client_asgi_auth_context(headers):
        client = NetworkleClient(ServiceClient())
        gateway = SandboxClient(ServiceClient())
        state = workflow_state(
            flow_id="files_read_e2e_flow", files=[], user_id=require_context().user.user_id
        )
        preview = require_json_object(
            await builtin_tools()["networkle_memory_import"].with_dependencies([gateway]).run(args, state)
        )
        assert not preview["committed"], preview
        confirm = {**args, "preview_digest": preview["preview_digest"]}
        saved = require_json_object(await NETWORKLE["import_memory"].call(client, confirm))
        item = require_json_object(require_json_array(saved["items"])[0])
        assert saved["committed"] and item["excerpt"] == FIRST
        query: JsonObject = {"namespace": ns, "read_scope": "bank", "query": SUBJECT, "include_source": True}
        recalled = require_json_object(
            await builtin_tools()["networkle_memory_recall"].with_dependencies([gateway]).run(query, state)
        )
        fact = require_json_object(require_json_array(recalled["items"])[0])
        assert fact["file_evidence"] == [item["evidence"]]
        file_id = FileSelection.model_validate(selection["ref"]).file_id
        for include in (True, False):
            source = NetworkleContextMemorySource(
                networkle_client=client, namespace=ns, session_id=unique_id, include_sources=include,
            )
            block, = await source.collect(LLMContextSourceRequest(query=SUBJECT))
            assert FIRST in block.content
            assert (file_id in block.content) is include
    response = await networkle_client.post(
        "/networkle/api/v1/memory/policy", headers=headers, json={"namespace": ns, "read_only": True},
    )
    assert response.status_code == 200, response.text
    blocked = await networkle_client.post(IMPORT, headers=headers, json=confirm)
    assert blocked.status_code == 409, blocked.text
