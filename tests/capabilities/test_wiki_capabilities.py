"""Real Sandbox gateway and Wiki owner over HTTP."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from uuid import uuid4

import pytest

from core.capabilities import (
    CapabilityCallRequest,
    CapabilityExecutionContext,
    CapabilityExecutionTokenClaims,
    execution_token_exp,
    issue_execution_token,
)
from core.clients.service_client import ServiceClientError
from core.context import clear_context, get_context, set_context
from core.context.job_context import build_job_context
from core.models.identity_models import Company, User
from tests.sync.api._helpers import seed_namespace_via_repo

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.no_test_doubles,
    pytest.mark.no_service_client_patch,
    pytest.mark.usefixtures("wiki_service_http"),
]


@contextmanager
def _namespace_context(*, user: User, company: Company, namespace: str) -> Generator[None]:
    previous = get_context()
    ctx = build_job_context(
        company=company,
        user=user,
        host="",
        trace_id="wiki-capability-test",
        session_id="wiki-capability",
        channel="test",
    )
    set_context(ctx.model_copy(update={"active_namespace": namespace}))
    try:
        yield
    finally:
        if previous is None:
            clear_context()
        else:
            set_context(previous)


def _execution_context(
    *, namespace: str, grants: list[str] | None = None, max_calls: int = 0,
) -> CapabilityExecutionContext:
    claims = CapabilityExecutionTokenClaims(
        company_id="system",
        user_id="system",
        flow_id="wiki-capability-smoke",
        branch_id="main",
        session_id="wiki-capability-smoke:ctx",
        task_id="task-wiki-" + uuid4().hex,
        allowed_capabilities=grants or [],
        max_calls=max_calls,
        context_id="ctx-wiki-capability",
        channel="test",
        namespace=namespace,
        exp=execution_token_exp(120),
    )
    token = issue_execution_token(claims)
    return CapabilityExecutionContext(
        execution_token=token,
        company_id=claims.company_id,
        user_id=claims.user_id,
        flow_id=claims.flow_id,
        branch_id=claims.branch_id,
        session_id=claims.session_id,
        task_id=claims.task_id,
        context_id=claims.context_id,
        channel=claims.channel,
        namespace=namespace,
    )


async def test_wiki_capabilities_in_manifest(sandbox_client) -> None:
    manifest = await sandbox_client.manifest()
    names = {item.name for item in manifest.capabilities}
    assert "wiki.create_page" in names
    assert "wiki.get_markdown" in names
    wiki_names = {name for name in names if name.startswith("wiki.")}
    assert len(wiki_names) >= 20


async def test_wiki_capability_create_and_get_markdown(
    frontend_di, unique_id: str, sandbox_client
) -> None:
    company = await Company.get("system")
    assert company is not None
    user = await User.get("system")
    assert user is not None
    namespace = f"wiki-cap-{unique_id}"
    await seed_namespace_via_repo(frontend_di, "system", namespace)

    context = _execution_context(namespace=namespace)

    with _namespace_context(user=user, company=company, namespace=namespace):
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
    context = _execution_context(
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
    context = _execution_context(
        namespace="default", grants=["sandbox.codegen", "wiki.create_page", "tools.local_shell"],
    )
    with pytest.raises(ServiceClientError) as denied:
        await sandbox_client.call(CapabilityCallRequest(
            context=context, name="sandbox.codegen",
            kwargs={"uses": [method], "code": "async def run(args, state): return 42"},
        ))
    assert denied.value.status_code == 403
