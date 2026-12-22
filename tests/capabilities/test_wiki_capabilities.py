"""Real Sandbox gateway and Wiki owner over HTTP."""

from __future__ import annotations

import pytest

from core.capabilities import (
    CapabilityCallRequest,
    CapabilityManifest,
)
from core.clients.service_client import ServiceClientError
from core.context.capability import capability_context
from tests.capabilities.requests_factory import namespace_execution
from tests.sync.api._helpers import seed_namespace_via_repo

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.no_test_doubles,
    pytest.mark.no_service_client_patch,
    pytest.mark.usefixtures("wiki_service_http"),
]


async def test_wiki_capabilities_in_manifest(sdk_manifest: CapabilityManifest) -> None:
    names = {item.name for item in sdk_manifest.capabilities}
    assert "wiki.create_page" in names
    assert "wiki.get_markdown" in names
    wiki_names = {name for name in names if name.startswith("wiki.")}
    assert len(wiki_names) >= 20


async def test_wiki_capability_create_and_get_markdown(
    frontend_di, unique_id: str, sandbox_client
) -> None:
    namespace = f"wiki-cap-{unique_id}"
    await seed_namespace_via_repo(frontend_di, "system", namespace)

    context = namespace_execution(namespace=namespace)

    async with capability_context(context):
        created_response = await sandbox_client.call(
            CapabilityCallRequest(
                context=context,
                name="wiki.create_page",
                kwargs={
                    "title": "Capability page",
                    "markdown": "# From capability",
                },
            )
        )
    assert created_response.status == "ok"
    created = created_response.result
    assert isinstance(created, dict)
    wiki_page_id = created.get("wiki_page_id")
    assert isinstance(wiki_page_id, str) and wiki_page_id.strip()

    markdown_response = await sandbox_client.call(
        CapabilityCallRequest(
            context=context,
            name="wiki.get_markdown",
            kwargs={"wiki_page_id": wiki_page_id},
        )
    )
    assert markdown_response.status == "ok"
    body = markdown_response.result
    assert isinstance(body, dict)
    assert body.get("wiki_page_id") == wiki_page_id
    assert "From capability" in str(body.get("markdown"))


@pytest.mark.timeout(180)
async def test_ready_program_reads_only_granted_wiki_methods(
    sandbox_client, wiki_namespace: str, create_page,
) -> None:
    page = await create_page("Read through SDK", markdown="Two granted reads")
    methods = ["wiki.get_page", "wiki.get_markdown"]
    context = namespace_execution(
        namespace=wiki_namespace, grants=["sandbox.codegen", *methods, "wiki.create_page"],
        max_calls=3,
    )
    request = CapabilityCallRequest(
        context=context,
        name="sandbox.codegen",
        kwargs={
            "uses": methods,
            "state": {"private": "never pass this to ready code"},
            "run_args": {"id": page["wiki_page_id"]},
            "code": (
                "async def run(args, state):\n"
                "    info = await wiki.get_page(wiki_page_id=args['id'])\n"
                "    body = await wiki.get_markdown(wiki_page_id=args['id'])\n"
                "    return [info['page']['title'], body['markdown'], not state, hasattr(wiki, 'create_page')]"
            ),
        },
    )
    response = await sandbox_client.call(request)
    assert isinstance(response.result, dict)
    assert response.result["result"] == ["Read through SDK", "Two granted reads", True, False]
    assert response.result["attempts"] == 1 and response.result["state"] == {}
    with pytest.raises(ServiceClientError) as exhausted:
        await sandbox_client.call(request)
    assert exhausted.value.status_code == 403


@pytest.mark.parametrize("method", ["wiki.create_page", "wiki.get_markdown", "tools.local_shell"])
async def test_ready_program_cannot_extend_scope(sandbox_client, method: str) -> None:
    context = namespace_execution(
        namespace="default", grants=["sandbox.codegen", "wiki.create_page", "tools.local_shell"],
    )
    with pytest.raises(ServiceClientError) as denied:
        await sandbox_client.call(CapabilityCallRequest(
            context=context, name="sandbox.codegen",
            kwargs={"uses": [method], "code": "async def run(args, state): return 42"},
        ))
    assert denied.value.status_code == 403
