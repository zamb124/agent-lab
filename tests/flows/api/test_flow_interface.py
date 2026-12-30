"""GET .../interface: design-time документ + viewer/capabilities для session и embed путей."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from httpx2 import AsyncClient

from apps.flows.src.flow_ui.schema import flow_ui_schema
from apps.flows.src.flow_ui.templates import default_chat_document
from apps.flows.src.models import FlowConfig
from apps.flows.src.models.enums import MergeMode
from apps.flows.src.models.resource import ResourceReference
from apps.flows.src.state.mutation_policy import FROZEN_STATE_FIELDS
from core.models.flow_speech_settings import (
    FlowSpeechSettings,
    FlowSpeechSttBlock,
    FlowSpeechTtsBlock,
    FlowSpeechVadBlock,
)
from core.ui_document.document import (
    FlowUIAgentIdentity,
    FlowUIConversation,
    FlowUIDocument,
)
from tests.fixtures.embed_e2e import EmbedFactory, EmbedFlow, embed_headers
from tests.flows._flow_versions import save_flow_version

INTERFACE_KEYS = {
    "flow_id",
    "branch_id",
    "document",
    "viewer",
    "look",
    "capabilities",
    "flow_identity",
    "memory_banks",
}


@asynccontextmanager
async def _edit_flow(auth: EmbedFlow) -> AsyncIterator[FlowConfig]:
    async with auth.actor.context():
        config = await FlowConfig.current_for_flow(auth.flow_id)
        assert config is not None
        yield config
        await save_flow_version(config)


def _chat_document(
    *, greeting: str = "", allow_cancel: bool = True, image_url: str = ""
) -> FlowUIDocument:
    return FlowUIDocument.model_validate(
        {
            "pages": [
                {
                    "page_id": "main",
                    "title": "Conversation",
                    "blocks": [
                        {
                            "type": "agent_identity",
                            "block_id": "agent-identity",
                            "image_url": image_url,
                        },
                        {
                            "type": "conversation",
                            "block_id": "conversation",
                            "settings": {
                                "greeting": greeting,
                                "allow_cancel": allow_cancel,
                                "show_files_panel": allow_cancel,
                                "allow_voice": allow_cancel,
                            },
                        },
                    ],
                }
            ],
            "start_page_id": "main",
        }
    )


def _conversation(document: FlowUIDocument) -> FlowUIConversation:
    for block in document.blocks():
        if isinstance(block, FlowUIConversation):
            return block
    raise AssertionError("conversation block missing")


@pytest.mark.asyncio
async def test_flow_interface_session_auth_defaults(flows_client: AsyncClient, embed_flow: EmbedFlow):
    auth_headers, flow_id = embed_flow.actor.headers, embed_flow.flow_id
    response = await flows_client.get(f"/flows/api/v1/{flow_id}/interface", headers=auth_headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert set(payload) == INTERFACE_KEYS
    assert payload["flow_id"] == flow_id
    assert payload["branch_id"] == "default"
    assert payload["viewer"] == {
        "can_edit_flow": True,
        "can_interact": True,
        "can_share": True,
        "auth_mode": "platform",
    }
    assert payload["look"] is None
    assert payload["capabilities"] == {"cancel": True, "files": True, "voice": True, "model_selection": False}
    assert isinstance(payload["flow_identity"]["title"], str)
    assert payload["flow_identity"]["image_url"] is None
    document = FlowUIDocument.model_validate(payload["document"])
    assert document == default_chat_document()


@pytest.mark.asyncio
async def test_flow_interface_capabilities_follow_conversation_settings(
    flows_client: AsyncClient, embed_flow: EmbedFlow
):
    auth_headers, flow_id = embed_flow.actor.headers, embed_flow.flow_id
    async with _edit_flow(embed_flow) as config:
        config.interface = _chat_document(greeting="Привет", allow_cancel=False)
        config.speech = FlowSpeechSettings(stt=FlowSpeechSttBlock(provider="inference"))
    response = await flows_client.get(f"/flows/api/v1/{flow_id}/interface", headers=auth_headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["capabilities"] == {"cancel": False, "files": False, "voice": False, "model_selection": False}
    document = FlowUIDocument.model_validate(payload["document"])
    assert _conversation(document).settings.greeting == "Привет"
    assert "voice_providers" not in payload


@pytest.mark.asyncio
async def test_interface_provider_names_match_voice_session_across_branches(
    flows_client: AsyncClient, embed_flow: EmbedFlow,
) -> None:
    from apps.flows.src.models.flow_config import BranchConfig

    async with _edit_flow(embed_flow) as config:
        config.speech = FlowSpeechSettings(
            stt=FlowSpeechSttBlock(provider="inference", model="internal-model"),
            tts=FlowSpeechTtsBlock(provider="cloud_ru", voice="internal-voice"),
            vad=FlowSpeechVadBlock(provider="inference", threshold=0.3),
        )
        config.branches = {"support": BranchConfig(
            name="Support",
            speech=FlowSpeechSettings(stt=FlowSpeechSttBlock(provider="cloud_ru")),
        )}

    for branch, stt in (("default", "inference"), ("support", "cloud_ru")):
        params = {"branch_id": branch}
        headers = embed_flow.actor.headers
        interface = await flows_client.get(
            f"/flows/api/v1/{embed_flow.flow_id}/interface", params=params, headers=headers,
        )
        assert interface.status_code == 200, interface.text
        providers = interface.json()["voice_providers"]
        assert providers == {"stt": stt, "tts": "cloud_ru", "vad": "inference"}
        session = await flows_client.get(
            f"/flows/api/v1/flows/{embed_flow.flow_id}/voice-session-query", params=params, headers=headers,
        )
        assert session.status_code == 200, session.text
        query = session.json()["query"]
        assert providers == {key: query[f"{key}_provider_name"] for key in ("stt", "tts", "vad")}


@pytest.mark.asyncio
async def test_flow_interface_unknown_flow_403(
    flows_client: AsyncClient, embed_flow: EmbedFlow, unique_id
):
    auth_headers = embed_flow.actor.headers
    response = await flows_client.get(
        f"/flows/api/v1/missing_flow_{unique_id}/interface", headers=auth_headers
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_flow_interface_branch_document_and_unknown_branch_404(
    flows_client: AsyncClient,
    embed_flow: EmbedFlow,
    unique_id: str,
) -> None:
    from apps.flows.src.models.flow_config import BranchConfig

    auth_headers, flow_id = embed_flow.actor.headers, embed_flow.flow_id
    async with _edit_flow(embed_flow) as config:
        config.nodes = {"main": {
            "node_type": "llm_node", "prompt": "Help", "llm": {"allow_model_selection": True},
        }}
        config.branches = {
            "support": BranchConfig(
                name="Support", interface=_chat_document(greeting="Support"),
                nodes_mode=MergeMode.MERGE,
                nodes={"main": {"llm": {"allow_model_selection": False}}},
            ),
            "sales": BranchConfig(
                name="Sales", nodes_mode=MergeMode.MERGE,
                nodes={"main": {"llm": {"temperature": 0.3}}},
            ),
            "pinned": BranchConfig(
                name="Pinned", nodes_mode=MergeMode.MERGE,
                nodes={"main": {"llm": {"provider": "mock", "model": "fixed"}}},
            ),
            "resource": BranchConfig(
                name="Resource", nodes_mode=MergeMode.MERGE,
                nodes={"main": {"llm": {"llm_resource_key": "fixed"}}},
                resources={"fixed": ResourceReference.model_validate({
                    "resource_type": "llm", "config": {"provider": "mock", "model": "fixed"},
                })},
            ),
            "summary": BranchConfig(
                name="Summary", nodes_mode=MergeMode.REPLACE,
                nodes={"main": {
                    "node_type": "llm_node", "llm_capability": "llm_summarize",
                    "llm": {"allow_model_selection": True},
                }},
            ),
        }

    own_document = await flows_client.get(
        f"/flows/api/v1/{flow_id}/interface", headers=auth_headers, params={"branch_id": "support"}
    )
    assert own_document.status_code == 200, own_document.text
    assert own_document.json()["branch_id"] == "support"
    assert own_document.json()["capabilities"]["model_selection"] is False
    support = FlowUIDocument.model_validate(own_document.json()["document"])
    assert _conversation(support).settings.greeting == "Support"

    inherited = await flows_client.get(
        f"/flows/api/v1/{flow_id}/interface", headers=auth_headers, params={"branch_id": "sales"}
    )
    assert inherited.status_code == 200, inherited.text
    assert inherited.json()["capabilities"]["model_selection"] is True
    assert FlowUIDocument.model_validate(inherited.json()["document"]) == default_chat_document()

    for branch_id in ("summary", "pinned", "resource"):
        locked = await flows_client.get(
            f"/flows/api/v1/{flow_id}/interface", headers=auth_headers, params={"branch_id": branch_id}
        )
        assert locked.status_code == 200, locked.text
        assert locked.json()["capabilities"]["model_selection"] is False, branch_id

    missing = await flows_client.get(
        f"/flows/api/v1/{flow_id}/interface",
        headers=auth_headers,
        params={"branch_id": f"missing_branch_{unique_id}"},
    )
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_embed_interface_with_embed_session_token(
    flows_client: AsyncClient, embeds: EmbedFactory
):
    flow_id = embeds.flow.flow_id
    embed_id, embed_token = await embeds.session(assistant_title="Лара")

    response = await flows_client.get(
        f"/flows/api/v1/embed/{embed_id}/interface", params={"include_skills": "true"}, headers=embed_headers(embed_token)
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert set(payload) == INTERFACE_KEYS
    assert payload["flow_id"] == flow_id
    assert payload["viewer"] == {
        "can_edit_flow": False,
        "can_interact": True,
        "can_share": False,
        "auth_mode": "embed",
    }
    assert payload["capabilities"]["model_selection"] is False
    denied = await flows_client.post(
        f"/flows/api/v1/embed/{embed_id}", headers=embed_headers(embed_token),
        json={
            "jsonrpc": "2.0", "id": "selection", "method": "SendMessage",
            "params": {"metadata": {"llm_selection": {"provider": "mock", "model": "mock-gpt-4"}}},
        },
    )
    assert denied.json()["error"]["message"] == "Model selection is not permitted for this session"
    look = payload["look"]
    assert look is not None
    assert look["assistant_title"] == "Лара"
    assert look["theme"] == "dark"
    assert look["show_launcher"] is True
    assert FlowUIDocument.model_validate(payload["document"]) == default_chat_document()


@pytest.mark.asyncio
async def test_embed_interface_applies_conversation_override(
    flows_client: AsyncClient, embeds: EmbedFactory
):
    flow_id = embeds.flow.flow_id
    async with _edit_flow(embeds.flow) as config:
        config.interface = _chat_document(greeting="Flow greeting", allow_cancel=True)
        config.speech = FlowSpeechSettings(tts=FlowSpeechTtsBlock(provider="cloud_ru"))
    embed_id, embed_token = await embeds.session(
        conversation={
            "greeting": "Embed greeting",
            "show_model": False,
            "allow_cancel": False,
            "show_files_panel": False,
        },
    )

    embed_interface = await flows_client.get(
        f"/flows/api/v1/embed/{embed_id}/interface", headers=embed_headers(embed_token)
    )
    assert embed_interface.status_code == 200, embed_interface.text
    assert "voice_providers" not in embed_interface.json()
    # voice для embed дополнительно ограничен look.voice_enabled (по умолчанию выключен).
    assert embed_interface.json()["capabilities"] == {
        "cancel": False,
        "files": False,
        "voice": False,
        "model_selection": False,
    }
    embed_document = FlowUIDocument.model_validate(embed_interface.json()["document"])
    assert _conversation(embed_document).settings.greeting == "Embed greeting"
    assert _conversation(embed_document).settings.show_model is False

    session_interface = await flows_client.get(
        f"/flows/api/v1/{flow_id}/interface", headers=embeds.flow.actor.headers
    )
    assert session_interface.status_code == 200, session_interface.text
    assert session_interface.json()["capabilities"] == {
        "cancel": True,
        "files": True,
        "voice": True,
        "model_selection": False,
    }
    assert session_interface.json()["voice_providers"] == {"tts": "cloud_ru"}
    session_document = FlowUIDocument.model_validate(session_interface.json()["document"])
    assert _conversation(session_document).settings.greeting == "Flow greeting"
    assert _conversation(session_document).settings.show_model is True


@pytest.mark.asyncio
async def test_embed_interface_rejects_company_override(
    flows_client: AsyncClient, embeds: EmbedFactory,
) -> None:
    embed_id, token = await embeds.session()
    response = await flows_client.get(
        f"/flows/api/v1/embed/{embed_id}/interface",
        headers={**embed_headers(token), "X-Company-Id": "system"},
    )
    assert response.status_code == 403, response.text


@pytest.mark.asyncio
async def test_embed_interface_rejects_wrong_origin(
    flows_client: AsyncClient, embeds: EmbedFactory
):
    embed_id, embed_token = await embeds.session()

    response = await flows_client.get(
        f"/flows/api/v1/embed/{embed_id}/interface",
        headers={"Authorization": f"Bearer {embed_token}", "Origin": "https://evil.example"},
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_embed_interface_same_origin_get_without_origin_header(
    flows_client: AsyncClient, embeds: EmbedFactory
):
    """Same-origin GET браузер шлёт без Origin: origin запроса — сам сервис (Host)."""
    embed_id = await embeds.create(same_origin=True)
    embed_token = await embeds.token(embed_id, origin="http://linnex.io")

    same_origin = await flows_client.get(
        f"/flows/api/v1/embed/{embed_id}/interface",
        headers={"Authorization": f"Bearer {embed_token}"},
    )
    assert same_origin.status_code == 200, same_origin.text
    foreign = await flows_client.get(
        f"/flows/api/v1/embed/{embed_id}/interface",
        headers={"Authorization": f"Bearer {embed_token}", "Origin": "https://evil.example"},
    )
    assert foreign.status_code == 403


@pytest.mark.asyncio
async def test_embed_interface_rejects_foreign_embed_token(
    flows_client: AsyncClient, embeds: EmbedFactory
):
    embed_id = await embeds.create()
    other_embed_id = await embeds.create()
    other_token = await embeds.token(other_embed_id)

    response = await flows_client.get(
        f"/flows/api/v1/embed/{embed_id}/interface", headers=embed_headers(other_token)
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_embed_interface_unknown_embed_404(
    flows_client: AsyncClient, embeds: EmbedFactory, unique_id
):
    embed_id, embed_token = await embeds.session()

    response = await flows_client.get(
        f"/flows/api/v1/embed/missing_embed_{unique_id}/interface",
        headers=embed_headers(embed_token),
    )
    assert response.status_code == 404


def test_embed_config_has_no_interface_behavior_fields():
    """EmbedConfig — identity/security/look плюс override беседы; поведение живёт в FlowConfig.interface."""
    from core.models.embed_models import EmbedConfig, EmbedInterfaceLook

    for field_name in ("show_reasoning", "show_tool_calls", "greeting_message"):
        assert field_name not in EmbedConfig.model_fields
        assert field_name not in EmbedInterfaceLook.model_fields
    assert {"conversation", "start_page_id"} <= set(EmbedConfig.model_fields)


@pytest.mark.asyncio
async def test_flow_identity_image_url_comes_from_agent_identity_block(
    flows_client: AsyncClient, embeds: EmbedFactory,
):

    flow_id = embeds.flow.flow_id
    async with _edit_flow(embeds.flow) as config:
        config.store_card_image_url = "https://cdn.example/store-card.png"
    store_only = await flows_client.get(f"/flows/api/v1/{flow_id}/interface", headers=embeds.flow.actor.headers)
    assert store_only.status_code == 200, store_only.text
    assert store_only.json()["flow_identity"]["image_url"] is None

    image_url = "/flows/api/v1/files/download/agent-identity"
    async with _edit_flow(embeds.flow) as config:
        config.interface = _chat_document(image_url=image_url)
    session_interface = await flows_client.get(
        f"/flows/api/v1/{flow_id}/interface", headers=embeds.flow.actor.headers
    )
    assert session_interface.status_code == 200, session_interface.text
    assert session_interface.json()["flow_identity"]["image_url"] == image_url
    identity = next(
        block
        for block in FlowUIDocument.model_validate(session_interface.json()["document"]).blocks()
        if isinstance(block, FlowUIAgentIdentity)
    )
    assert identity.image_url == image_url

    embed_id, embed_token = await embeds.session()
    embed_interface = await flows_client.get(
        f"/flows/api/v1/embed/{embed_id}/interface", headers=embed_headers(embed_token)
    )
    assert embed_interface.status_code == 200, embed_interface.text
    assert embed_interface.json()["flow_identity"]["image_url"] == image_url


@pytest.mark.asyncio
async def test_flow_ui_schema_and_templates(flows_client: AsyncClient, embed_flow: EmbedFlow):
    auth_headers = embed_flow.actor.headers
    schema = await flows_client.get("/flows/api/v1/flow-ui/schema", headers=auth_headers)
    assert schema.status_code == 200, schema.text
    assert schema.json() == flow_ui_schema()
    assert schema.json()["x-flow-ui-frozen-state-fields"] == sorted(FROZEN_STATE_FIELDS)

    templates = await flows_client.get("/flows/api/v1/flow-ui/templates", headers=auth_headers)
    assert templates.status_code == 200, templates.text
    page = templates.json()
    assert set(page) == {"items", "total", "limit", "offset"}
    assert page["total"] == len(page["items"]) >= 1
    template_ids = [item["template_id"] for item in page["items"]]
    assert len(template_ids) == len(set(template_ids))
    for item in page["items"]:
        _ = FlowUIDocument.model_validate(item["document"])
@pytest.mark.asyncio
async def test_flow_interface_memory_banks_from_node_resources(
    flows_client: AsyncClient, embed_flow: EmbedFlow, unique_id: str
):
    """Банки памяти едут в interface из ресурсов нод базового графа — мозг чата."""

    auth_headers, flow_id = embed_flow.actor.headers, embed_flow.flow_id
    async with _edit_flow(embed_flow) as config:
        assert config.nodes is not None
        nodes = dict(config.nodes)
        nodes["main"]["resources"] = {
            "mem_visible": {"resource_type": "agent_memory", "config": {"namespace": f"bb_vis_{unique_id}"}},
            "mem_hidden": {
                "resource_type": "agent_memory",
                "config": {"namespace": f"bb_hid_{unique_id}", "show_in_chat": False},
            },
        }
        config.nodes = nodes

    response = await flows_client.get(f"/flows/api/v1/{flow_id}/interface", headers=auth_headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    banks = payload.get("memory_banks")
    assert banks is not None, f"memory_banks missing: {sorted(payload)}"
    namespaces = {bank["namespace"] for bank in banks}
    assert f"bb_vis_{unique_id}" in namespaces
    assert f"bb_hid_{unique_id}" not in namespaces, "show_in_chat=false не показывается"
