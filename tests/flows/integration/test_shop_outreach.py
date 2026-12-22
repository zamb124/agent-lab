"""shop_outreach bundle: seed-mode → NETWORKLE dedupe → render → dry-run/send.

Seed-контент с email обходит search/llm ноды (bootstrap seed_mode) — граф идёт
bootstrap → dedupe_upsert_networkle → render_preview → [send_batch] → final_report.

Вызовы почты идут из Sandbox через capability gateway в MailService и ImapSmtpTransport.
Connection указывает на GreenMail MTA (docker-compose-test): реальный SMTP,
реальная доставка в ящик получателя, реальный TLS-IMAP APPEND в Sent
(MAIL__TLS__EXTRA_CA_FILE в COMMON_TEST_ENV верифицирует цепочку).
"""

from __future__ import annotations

import json

import pytest
import pytest_asyncio

from apps.flows.src.state import ExecutionState
from apps.networkle.models.entity_type import EntityType
from core.errors import CodeExecutionRuntimeError
from core.types import JsonObject, require_json_object
from tests.core.mail.accounts import GreenMailbox, greenmail_owner
from tests.core.mail.greenmail import (
    GREENMAIL_MAIL_DOMAIN,
    greenmail_create_user,
    imap_fetch_raw,
    imap_uids,
)
from tests.flows.durable_runtime_harness import run_flow
from tests.flows.fixtures.bundles import install_bundle
from tests.flows.fixtures.state import workflow_state

pytestmark = pytest.mark.sandbox_vm


def _stats(state: ExecutionState) -> JsonObject:
    raw = state.get("run_stats_json")
    assert isinstance(raw, str) and raw.strip(), "run_stats_json не записан"
    return require_json_object(json.loads(raw), "run_stats_json")


async def _outreach_owner(di, unique_id: str, prefix: str) -> GreenMailbox:
    owner = await greenmail_owner(di, unique_id, prefix=prefix)
    _ = await EntityType.create(
        EntityType(company_id=owner.company.company_id, namespace="default", type_id="lead", name="Лид")
    )
    await install_bundle(di, "shop_outreach")
    return owner


@pytest_asyncio.fixture()
async def outreach_env(di, unique_id: str) -> GreenMailbox:
    return await _outreach_owner(di, unique_id, "sales")


@pytest_asyncio.fixture()
async def recipient_mailbox(unique_id: str):
    """Отдельный реальный ящик получателя на GreenMail (чистый INBOX на тест)."""
    email = f"rcpt{unique_id}@{GREENMAIL_MAIL_DOMAIN}"
    password = "rcpt-pass"
    await greenmail_create_user(email, password)
    return email, password


@pytest.mark.asyncio
async def test_dry_run_renders_preview_and_creates_networkle_entity(
    app, di, outreach_env, mock_llm_with_queue, unique_id: str, recipient_mailbox
) -> None:
    """send_enabled=false: лид попадает в NETWORKLE, письмо рендерится, отправки нет."""
    binding, user_id = outreach_env.binding, outreach_env.user.user_id
    rcpt_email, rcpt_password = recipient_mailbox
    mock_llm_with_queue(["Итог: 1 лид, отправка выключена."])
    flow = await di.flow_factory.get_flow(
        "shop_outreach", tool_registry=di.tool_registry
    )
    assert flow is not None
    state = workflow_state(
        flow_id="shop_outreach",
        unique_id=unique_id,
        content="Лид вручную: lead1@restaurant.example",
        user_id=user_id,
        variables={
            "send_enabled": False,
            "test_recipient": rcpt_email,
            "sender_local_part": binding.email_address.partition("@")[0],
            "sender_display_name": "Platform Sales",
            "networkle_namespace": "default",
        },
    )
    result = await run_flow(di=di, flow=flow, state=state)

    stats = _stats(result)
    assert stats["send_enabled"] is False
    assert stats["to_send"] == 1, (
        f"stats={stats} node_errors={result.get('node_errors')} "
        f"leads={result.get('leads')} leads_to_send={result.get('leads_to_send')} "
        f"skipped={result.get('skipped_leads')}"
    )
    assert stats["sent"] == 0
    assert stats["failed"] == 0

    leads_to_send = result.get("leads_to_send")
    assert isinstance(leads_to_send, list) and len(leads_to_send) == 1
    lead = require_json_object(leads_to_send[0], "lead")
    assert lead["email"] == "lead1@restaurant.example"
    entity_id = str(lead.get("entity_id") or "")
    assert entity_id, "NETWORKLE entity не создана"

    rendered = result.get("rendered_emails")
    assert isinstance(rendered, list) and len(rendered) == 1
    email_obj = require_json_object(rendered[0], "rendered")
    subject = str(email_obj.get("subject") or "")
    html = str(email_obj.get("body_html") or "")
    assert subject.strip()
    assert "бесплатн" in html.lower(), "HTML должен подчёркивать бесплатность"

    # Реальный канал: в INBOX получателя ничего не упало.
    uids = await imap_uids(
        rcpt_email, rcpt_password, folder="INBOX", subject=subject
    )
    assert uids == [], "dry-run не должен доставлять письма"


@pytest.mark.asyncio
async def test_send_batch_sends_via_mail_send_tool(
    app, di, outreach_env, mock_llm_with_queue, unique_id: str, recipient_mailbox
) -> None:
    """send_enabled=true + test_recipient: письмо уходит через реальный MailService
    flows-сервиса → GreenMail SMTP → реальный ящик получателя → APPEND в Sent.
    """
    binding, user_id = outreach_env.binding, outreach_env.user.user_id
    rcpt_email, rcpt_password = recipient_mailbox
    mock_llm_with_queue(["Итог: отправлено 1 письмо."])
    flow = await di.flow_factory.get_flow(
        "shop_outreach", tool_registry=di.tool_registry
    )
    assert flow is not None
    state = workflow_state(
        flow_id="shop_outreach",
        unique_id=unique_id,
        content="Лид вручную: vip@cafe.example",
        user_id=user_id,
        variables={
            "send_enabled": True,
            "test_recipient": rcpt_email,
            "sender_local_part": binding.email_address.partition("@")[0],
            "sender_display_name": "Platform Sales",
            "networkle_namespace": "default",
        },
    )
    result = await run_flow(di=di, flow=flow, state=state)

    stats = _stats(result)
    assert stats["send_enabled"] is True
    assert stats["sent"] == 1, result.get("send_results")
    assert stats["failed"] == 0

    send_results = result.get("send_results")
    assert isinstance(send_results, list) and len(send_results) == 1
    record = require_json_object(send_results[0], "send_results[0]")
    assert record["to"] == rcpt_email
    assert record["lead_email"] == "vip@cafe.example"
    assert record["ok"] is True, f"send должен завершиться успехом: {record}"
    assert str(record.get("message_id") or "").strip()

    rendered = result.get("rendered_emails")
    assert isinstance(rendered, list) and rendered
    subject = str(require_json_object(rendered[0], "r").get("subject") or "")

    # Реальная доставка: письмо лежит в INBOX получателя на MTA.
    assert subject
    raw = await imap_fetch_raw(
        rcpt_email, rcpt_password, folder="INBOX", subject=subject, timeout=90,
    )
    mime = raw.decode("utf-8", errors="replace")
    assert "Platform Sales" in mime
    assert binding.email_address in mime

    # Отправитель: реальная копия в Sent через TLS-IMAP APPEND.
    sent_uids = await imap_uids(
        binding.email_address, outreach_env.password, folder="Sent", subject=subject
    )
    assert sent_uids, "Sent-копия не найдена на сервере"


@pytest.mark.asyncio
async def test_cross_tenant_send_denied_over_real_tool_runtime(
    di, outreach_env, unique_id: str, recipient_mailbox
) -> None:
    """Компания B запускает тот же flow с sender_local_part ящика компании A:
    mail_send в granian-процессе резолвит binding только внутри B → отказ до SMTP.
    """
    binding_a = outreach_env.binding
    rcpt_email, rcpt_password = recipient_mailbox
    # У компании B свой ящик. Для вызова ниже берём адрес компании A.
    other = await _outreach_owner(di, f"{unique_id}b", "ops")
    flow = await di.flow_factory.get_flow(
        "shop_outreach", tool_registry=di.tool_registry
    )
    assert flow is not None
    state = workflow_state(
        flow_id="shop_outreach",
        unique_id=unique_id,
        content="Лид вручную: victim@cafe.example",
        user_id=other.user.user_id,
        variables={
            "send_enabled": True,
            "test_recipient": rcpt_email,
            "sender_local_part": binding_a.email_address.partition("@")[0],
            "sender_display_name": "Platform Sales",
            "networkle_namespace": "default",
        },
    )
    with pytest.raises(CodeExecutionRuntimeError) as denied:
        _ = await run_flow(di=di, flow=flow, state=state)

    error = denied.value
    # Sandbox maps HTTP 403 to a terminal PermissionError, before the final report.
    assert error.payload["service"] == "sandbox"
    assert error.payload["stage"] == "security"
    assert error.payload["exception_type"] == "PermissionError"
    assert "Sender mailbox is unavailable" in str(error)
    diagnostic = f"{error} {error.payload}"
    for binding in (binding_a, other.binding):
        assert binding.mailbox_binding_id not in diagnostic
        assert binding.email_address.partition("@")[0] not in diagnostic
    assert not await imap_uids(rcpt_email, rcpt_password, folder="INBOX")
