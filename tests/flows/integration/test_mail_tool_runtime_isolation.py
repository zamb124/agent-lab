"""Cross-tenant изоляция почты через РЕАЛЬНЫЙ production-путь.

pytest → POST http://127.0.0.1:9029/sandbox/api/v1/capabilities/call
(тот же вход, что у language-sandbox) → verify_execution_context (HMAC) →
POST /flows/api/v1/tool-runtime/call → MailService в granian-процессе
(company-scope → OpenFGA → GreenMail MTA).

В отличие от tests/flows/tools/test_mail_tools.py (прямой вызов сервиса)
здесь проверяется весь wire: подпись execution token, межсервисный HTTP
gateway→flows и маскирование доменной ошибки на boundary.
"""

from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from core.capabilities import (
    CapabilityCallRequest,
    CapabilityExecutionContext,
)
from core.capabilities.tokens import (
    CapabilityExecutionTokenClaims,
    execution_token_exp,
    issue_execution_token,
)
from core.mail.models import MailboxBinding
from core.models.identity_models import User, UserStatus
from core.types import JsonObject, require_json_object
from tests.core.mail.accounts import bind_greenmail_user, greenmail_owner
from tests.core.mail.greenmail import imap_uids, smtp_deliver
from tests.fixtures.auth import set_test_company_member_roles
from tests.fixtures.test_database_env import TEST_DATABASE_ENV

GATEWAY_CALL_URL = TEST_DATABASE_ENV["SERVER__SANDBOX_SERVICE_URL"] + "/sandbox/api/v1/capabilities/call"


def _execution_context(*, company_id: str, user_id: str) -> CapabilityExecutionContext:
    """Подписанный execution context — то, что flows выдаёт code-runner'у."""
    suffix = uuid.uuid4().hex[:8]
    claims = CapabilityExecutionTokenClaims(
        company_id=company_id,
        user_id=user_id,
        flow_id="security-probe",
        branch_id="default",
        session_id=f"security-probe:{suffix}",
        task_id=f"task-{suffix}",
        context_id=f"context-{suffix}",
        channel="test",
        exp=execution_token_exp(300),
    )
    return CapabilityExecutionContext(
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


async def _capability_call(
    *,
    context: CapabilityExecutionContext,
    name: str,
    kwargs: JsonObject,
) -> tuple[int, JsonObject]:
    """Реальный HTTP-вызов capability — тот же вход, что у sandbox."""
    request = CapabilityCallRequest(
        context=context,
        name=name,
        kwargs=kwargs,
        state={
            "task_id": context.task_id,
            "context_id": context.context_id,
            "session_id": context.session_id,
            "branch_id": context.branch_id,
            "user_id": context.user_id,
        },
    )
    async with AsyncClient(timeout=60.0) as http:
        response = await http.post(
            GATEWAY_CALL_URL,
            content=request.model_dump_json(),
            headers={"Content-Type": "application/json"},
        )
    try:
        body = response.json()
    except ValueError:
        return response.status_code, {"raw": response.text[:500]}
    return response.status_code, require_json_object(body, "gateway response")


@pytest_asyncio.fixture()
async def tenant_pair(
    di, unique_id: str
) -> tuple[MailboxBinding, MailboxBinding, str, str]:
    """A: ящик 'sales' (жертва); B: ящик 'ops' (атакующий сотрудник)."""
    first = await greenmail_owner(di, unique_id, prefix="sales")
    second = await greenmail_owner(di, f"{unique_id}b", prefix="ops")
    return first.binding, second.binding, second.company.company_id, second.user.user_id


@pytest.mark.asyncio
async def test_read_write_denied_on_foreign_binding_over_gateway(
    app,
    di,
    tenant_pair: tuple[MailboxBinding, MailboxBinding, str, str],
    unique_id: str,
) -> None:
    """B дергает read/write tools по binding'у A — отказ до любого IMAP/SMTP.

    В INBOX A лежит реальное письмо (SMTP-доставка) — защищаемые данные
    физически существуют на MTA, но недостижимы из чужой компании.
    """
    binding_a, binding_b, company_b_id, user_b_id = tenant_pair
    await smtp_deliver(
        to_address=binding_a.email_address,
        from_address="attacker-bait@external.example",
        subject=f"Secret contract {unique_id}",
        body="Тело письма компании A, которое B не должен прочитать.",
    )
    ctx_b = _execution_context(company_id=company_b_id, user_id=user_b_id)

    denied_ops: list[tuple[str, JsonObject]] = [
        ("tools.mail_list_messages", {"mailbox_binding_id": binding_a.mailbox_binding_id}),
        (
            "tools.mail_get_message",
            {"mailbox_binding_id": binding_a.mailbox_binding_id, "uid": "1"},
        ),
        (
            "tools.mail_search_messages",
            {"mailbox_binding_id": binding_a.mailbox_binding_id, "q": "secret"},
        ),
        ("tools.mail_list_folders", {"mailbox_binding_id": binding_a.mailbox_binding_id}),
        ("tools.mail_sync_now", {"mailbox_binding_id": binding_a.mailbox_binding_id}),
        (
            "tools.mail_save_draft",
            {
                "mailbox_binding_id": binding_a.mailbox_binding_id,
                "to_addresses": ["victim@example.com"],
                "subject": "x",
                "body_text": "x",
            },
        ),
        (
            "tools.mail_send",
            {
                "mailbox_binding_id": binding_a.mailbox_binding_id,
                "to_addresses": ["victim@example.com"],
                "subject": "x",
                "body_text": "x",
            },
        ),
    ]
    for name, kwargs in denied_ops:
        status_code, _body = await _capability_call(
            context=ctx_b, name=name, kwargs=kwargs
        )
        assert status_code >= 400, (
            f"{name} по чужому binding вернул {status_code}: {_body}"
        )

    # Позитивный контроль: тот же путь со СВОИМ binding — работает.
    status_code, body = await _capability_call(
        context=ctx_b,
        name="tools.mail_list_messages",
        kwargs={"mailbox_binding_id": binding_b.mailbox_binding_id},
    )
    assert status_code == 200, body
    assert body.get("status") == "ok", body


@pytest.mark.asyncio
async def test_list_bindings_does_not_leak_foreign_mailbox_over_gateway(
    app, di, tenant_pair: tuple[MailboxBinding, MailboxBinding, str, str]
) -> None:
    """list_bindings в контексте B возвращает только ящики B — A невидим."""
    binding_a, binding_b, company_b_id, user_b_id = tenant_pair
    ctx_b = _execution_context(company_id=company_b_id, user_id=user_b_id)

    status_code, body = await _capability_call(
        context=ctx_b, name="tools.mail_list_bindings", kwargs={}
    )
    assert status_code == 200, body
    assert body.get("status") == "ok", body
    result = require_json_object(body.get("result"), "list_bindings result")
    items = result.get("items")
    assert isinstance(items, list)
    ids = [require_json_object(i, "binding").get("mailbox_binding_id") for i in items]
    assert binding_b.mailbox_binding_id in ids
    assert binding_a.mailbox_binding_id not in ids


@pytest.mark.asyncio
async def test_forged_execution_context_rejected_over_gateway(
    app, di, tenant_pair: tuple[MailboxBinding, MailboxBinding, str, str]
) -> None:
    """Подпись — первый гейт: контекст с mismatch claims/context отвергается
    ещё до вызова tool (ни company-scope, ни FGA не достигаются)."""
    binding_a, _binding_b, company_b_id, user_b_id = tenant_pair
    ctx_b = _execution_context(company_id=company_b_id, user_id=user_b_id)
    # Подмена: claims подписаны под B, но context утверждает company_id другой.
    forged = ctx_b.model_copy(update={"company_id": "victim-company"})

    status_code, body = await _capability_call(
        context=forged,
        name="tools.mail_list_messages",
        kwargs={"mailbox_binding_id": binding_a.mailbox_binding_id},
    )
    assert status_code >= 400, body


@pytest_asyncio.fixture()
async def same_company_pair(
    di, unique_id: str
) -> tuple[MailboxBinding, MailboxBinding, str, str]:
    """Компания C: userA (admin, personal 'boss') + userM (member, свой 'worker')."""
    owner = await greenmail_owner(di, unique_id, prefix="boss")
    company = owner.company
    user_m_id = f"isoC_userM_{unique_id}"

    # Обычный member той же компании (роль member, без admin/owner).
    user_m = User(
        user_id=user_m_id,
        name=f"Mail Member {unique_id}",
        status=UserStatus.ACTIVE,
        emails=[f"{user_m_id}@mail.test"],
        companies={company.company_id: ["member"]},
        active_company_id=company.company_id,
    )
    await User.set(user_m)
    await set_test_company_member_roles(
        di.authz_service,
        company_id=company.company_id,
        user_id=user_m.user_id,
        roles=["member"],
    )
    # Свой ящик member'а — admin создаёт привязку для коллеги.
    member = await bind_greenmail_user(
        di, owner.service, company, user_m, local_part=f"worker{unique_id}",
    )
    return owner.binding, member.binding, company.company_id, user_m.user_id


@pytest.mark.asyncio
async def test_same_company_member_denied_on_colleague_mailbox_over_gateway(
    app,
    di,
    same_company_pair: tuple[MailboxBinding, MailboxBinding, str, str],
    unique_id: str,
) -> None:
    """Member той же компании не читает personal-ящик коллеги — FGA can_view
    внутри MailService в granian-процессе, отказ по реальному HTTP-пути."""
    binding_a, binding_m, company_id, user_m_id = same_company_pair
    await smtp_deliver(
        to_address=binding_a.email_address,
        from_address="client@external.example",
        subject=f"Private HR {unique_id}",
        body="Личная переписка сотрудника A.",
    )
    ctx_m = _execution_context(company_id=company_id, user_id=user_m_id)

    denied_ops: list[tuple[str, JsonObject]] = [
        ("tools.mail_list_messages", {"mailbox_binding_id": binding_a.mailbox_binding_id}),
        (
            "tools.mail_get_message",
            {"mailbox_binding_id": binding_a.mailbox_binding_id, "uid": "1"},
        ),
        ("tools.mail_list_folders", {"mailbox_binding_id": binding_a.mailbox_binding_id}),
        (
            "tools.mail_send",
            {
                "mailbox_binding_id": binding_a.mailbox_binding_id,
                "to_addresses": ["victim@example.com"],
                "subject": "x",
                "body_text": "x",
            },
        ),
    ]
    for name, kwargs in denied_ops:
        status_code, body = await _capability_call(
            context=ctx_m, name=name, kwargs=kwargs
        )
        assert status_code >= 400, (
            f"{name} по личному ящику коллеги вернул {status_code}: {body}"
        )

    # Свой ящик member'а — валидный ответ по тому же пути.
    status_code, body = await _capability_call(
        context=ctx_m,
        name="tools.mail_list_messages",
        kwargs={"mailbox_binding_id": binding_m.mailbox_binding_id},
    )
    assert status_code == 200, body
    assert body.get("status") == "ok", body


async def _mail_result(ctx: CapabilityExecutionContext, name: str, **kwargs: str | bool) -> JsonObject:
    status, envelope = await _capability_call(context=ctx, name=f"tools.mail_{name}", kwargs=dict(kwargs))
    assert status == 200 and envelope["status"] == "ok", (name, status)
    return require_json_object(envelope["result"], name)


@pytest.mark.asyncio
@pytest.mark.usefixtures("app")
async def test_mail_read_and_move_over_gateway(di: FlowsDi, unique_id: str) -> None:
    """Check the tool gateway against a temporary GreenMail mailbox and verify the move using IMAP."""
    owner = await greenmail_owner(di, unique_id, prefix="inbox")
    company = owner.company.company_id
    ctx = _execution_context(company_id=company, user_id=owner.user.user_id)
    binding = owner.binding
    bid = binding.mailbox_binding_id
    subject = f"receipt-{unique_id}"
    await smtp_deliver(
        to_address=binding.email_address, from_address="inbound@external.example",
        subject=subject, body="Проверка складской ведомости",
    )
    _ = await imap_uids(binding.email_address, owner.password, folder="INBOX", subject=subject, timeout=10)
    _ = await owner.service.ensure_standard_folders(bid, company_id=company)
    sync = await owner.service.sync_binding(binding, max_new_messages=50)
    assert sync.skipped_reason is None
    ref = {"mailbox_binding_id": bid}
    assert "INBOX" in str(await _mail_result(ctx, "list_folders", **ref))
    listing = await _mail_result(ctx, "list_messages", **ref, folder="INBOX")
    items = listing["items"]
    assert isinstance(items, list)
    msg = next(m for m in items if isinstance(m, dict) and m.get("subject") == subject)
    uid = str(msg["uid"])
    message = {**ref, "folder": "INBOX", "uid": uid}
    assert "ведомости" in str(await _mail_result(ctx, "get_message", **message))
    assert subject in str(await _mail_result(ctx, "get_thread", **message))
    assert subject in str(await _mail_result(ctx, "search_messages", **ref, q="ведомости", folder="INBOX"))
    _ = await _mail_result(ctx, "set_flags", **message, seen=True)
    _ = await _mail_result(ctx, "move_message", **message, destination_folder="Trash")
    assert await imap_uids(binding.email_address, owner.password, folder="Trash", subject=subject, timeout=10)
    assert not await imap_uids(binding.email_address, owner.password, folder="INBOX", subject=subject)
    assert (await _mail_result(ctx, "sync_now", **ref))["accepted"] is True


@pytest.mark.asyncio
@pytest.mark.usefixtures("app")
async def test_mail_membership_over_gateway(di: FlowsDi, unique_id: str) -> None:
    """Read back both sides of an access change without provisioning an external account."""
    owner = await greenmail_owner(di, unique_id, prefix="shared")
    user_id = owner.user.user_id
    ctx = _execution_context(company_id=owner.company.company_id, user_id=user_id)
    personal = {"mailbox_binding_id": owner.binding.mailbox_binding_id}
    assert (await _mail_result(ctx, "set_default_binding", **personal))["is_default"] is True
    assert (await _mail_result(ctx, "patch_binding", **personal, sync_enabled=False))["sync_enabled"] is False
    created = await _mail_result(ctx, "create_mailbox", kind="role", local_part=f"team{unique_id}", provision=False)
    binding_id = created["mailbox_binding_id"]
    assert isinstance(binding_id, str)
    ref = {"mailbox_binding_id": binding_id}
    _ = await _mail_result(ctx, "add_member", **ref, user_id=user_id, role="member")
    assert user_id in str((await _mail_result(ctx, "list_members", **ref))["items"])
    _ = await _mail_result(ctx, "remove_member", **ref, user_id=user_id)
    assert user_id not in str((await _mail_result(ctx, "list_members", **ref))["items"])
