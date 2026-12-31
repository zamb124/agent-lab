"""Платежи Т-Банка без живого Init: Token, webhook-контракт, валидация API."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from httpx2 import AsyncClient
from pydantic import ValidationError

from apps.frontend.di import FrontendDi
from core.clients.payment.factory import PaymentProviderFactory
from core.clients.payment.tinkoff_provider import (
    TinkoffProvider,
    _check_order_terminal_operations,
    tinkoff_status,
)
from core.clients.payment.tinkoff_token import compute_tinkoff_token
from core.config import get_settings
from core.config.models import (
    PaymentProviderConfigEntry,
    PaymentProvidersConfig,
    ServerConfig,
)
from core.models.identity_models import Company
from core.models.identity_models.legal_record import LegalRecord
from core.models.payment_models import (
    CreatePaymentRequest,
    PaymentProviderType,
    PaymentStatus,
    PaymentSyncOperation,
    ReceiptTerms,
)
from core.models.payment_transaction import PaymentTransaction
from core.payments.service import generate_payment_transaction_id, payment_browser_return_url
from core.payments.sync_service import PaymentSyncService
from core.platform_brand.resolver import require_brand_resolver
from core.short_links.service import require_platform_public_base_url
from core.types import JsonObject, JsonValue
from core.utils.tokens import get_token_service
from tests.fixtures.agreements import workspace_request
from tests.fixtures.auth import principal_without_email, set_test_company_member_roles
from tests.fixtures.payments import AcquiringTerminal, require_configured_provider


async def _seed_billing_company(
    frontend_di: FrontendDi,
    *,
    company_id: str,
    name: str,
    owner_user_id: str,
    balance: float,
) -> None:
    company = Company(
        company_id=company_id,
        name=name,
        owner_user_id=owner_user_id,
        balance=Decimal(str(balance)),
    )
    await Company.set(company)
    await set_test_company_member_roles(
        frontend_di.authz_service,
        company_id=company_id,
        user_id=owner_user_id,
        roles=["owner"],
    )


@pytest.mark.asyncio
class TestTinkoffWebhookHttp:
    async def test_invalid_token_returns_ok(
        self,
        frontend_client: AsyncClient,
        frontend_di: FrontendDi,
    ) -> None:
        _ = frontend_di
        provider = require_configured_provider()
        payload = {
            "TerminalKey": provider.config.terminal_key,
            "OrderId": "unknownco:deadbeef12",
            "Success": True,
            "Status": "CONFIRMED",
            "PaymentId": "1",
            "ErrorCode": "0",
            "Amount": 10000,
            "Token": "0" * 64,
        }
        response = await frontend_client.post(
            "/frontend/api/v1/payments/webhook/tinkoff_main",
            json=payload,
        )
        assert response.status_code == 200
        assert response.text == "OK"

    async def test_missing_token_returns_ok(
        self, frontend_client: AsyncClient, frontend_di
    ) -> None:
        _ = frontend_di
        _ = require_configured_provider()
        response = await frontend_client.post(
            "/frontend/api/v1/payments/webhook/tinkoff_main",
            json={
                "TerminalKey": "x",
                "OrderId": "unknownco:deadbeef12",
                "Success": True,
                "Status": "CONFIRMED",
                "PaymentId": "1",
                "ErrorCode": "0",
                "Amount": 10000,
            },
        )
        assert response.status_code == 200
        assert response.text == "OK"

    async def test_unknown_order_id_returns_ok(
        self,
        frontend_client: AsyncClient,
        frontend_di: FrontendDi,
        unique_id: str,
    ) -> None:
        _ = frontend_di
        provider = require_configured_provider()
        payload = {
            "TerminalKey": provider.config.terminal_key,
            "OrderId": f"tf{unique_id}:{unique_id}",
            "Success": True,
            "Status": "CONFIRMED",
            "PaymentId": "1",
            "ErrorCode": "0",
            "Amount": 10000,
        }
        payload["Token"] = compute_tinkoff_token(payload, provider.config.password)
        response = await frontend_client.post(
            "/api/v1/payments/webhook/tinkoff_main",
            json=payload,
        )
        assert response.status_code == 200
        assert response.text == "OK"

    async def test_non_json_not_ok_credit(self, frontend_client: AsyncClient) -> None:
        response = await frontend_client.post(
            "/frontend/api/v1/payments/webhook/tinkoff_main",
            content=b"not-json",
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code != 200

    async def test_unknown_provider_404(
        self, frontend_client: AsyncClient, frontend_di
    ) -> None:
        _ = frontend_di
        response = await frontend_client.post(
            "/frontend/api/v1/payments/webhook/no_such_tinkoff_provider",
            json={"OrderId": "x:y"},
        )
        assert response.status_code == 404


@pytest.mark.asyncio
class TestBillingTopupGuards:
    async def test_topup_too_small_422(
        self,
        frontend_client: AsyncClient,
        auth_headers,
    ) -> None:
        response = await frontend_client.post(
            "/frontend/api/billing/topup",
            headers=auth_headers,
            json={"amount": 50.0},
        )
        assert response.status_code == 422

    async def test_topup_unauthorized(self, frontend_client: AsyncClient) -> None:
        response = await frontend_client.post(
            "/frontend/api/billing/topup",
            json={"amount": 100.0},
        )
        assert response.status_code == 401


class TestPaymentModels:
    def test_create_payment_request_min_amount(self) -> None:
        with pytest.raises(ValidationError):
            CreatePaymentRequest(amount=99.99)

    def test_create_payment_request_max_amount(self) -> None:
        with pytest.raises(ValidationError):
            CreatePaymentRequest(amount=1_000_001.0)

    def test_create_payment_request_valid(self) -> None:
        req = CreatePaymentRequest(amount=500.0)
        assert req.amount == 500.0

    def test_transaction_accepts_stored_yoomoney(self) -> None:
        txn = PaymentTransaction.model_validate(
            {
                "transaction_id": "system:txn_legacy",
                "company_id": "system",
                "user_id": "user_1",
                "amount": 100.0,
                "status": "success",
                "payment_provider": "yoomoney",
            }
        )
        assert txn.payment_provider == PaymentProviderType.YOOMONEY

    def test_transaction_default_status_pending(self) -> None:
        txn = PaymentTransaction(
            transaction_id="test:txn_1",
            company_id="test",
            user_id="user_1",
            amount=Decimal(100),
            payment_provider=PaymentProviderType.TINKOFF,
        )
        assert txn.status == PaymentStatus.PENDING
        assert txn.completed_at is None

    def test_new_payment_transaction_id_fits_tinkoff(self, unique_id: str) -> None:
        transaction_id = generate_payment_transaction_id(f"co{unique_id}")
        assert ":" in transaction_id
        assert len(transaction_id) <= 50

    def test_return_url_follows_linnex_host(self) -> None:
        url = payment_browser_return_url(
            host="acme.linnex.io",
            company_subdomain="acme",
            payment_result="success",
            transaction_id="co1:abc123def456",
        )
        assert url == (
            "https://acme.linnex.io/billing?payment=success&transaction_id=co1:abc123def456"
        )

    def test_return_url_follows_linnex_host_fail(self) -> None:
        url = payment_browser_return_url(
            host="acme.linnex.io",
            company_subdomain="acme",
            payment_result="fail",
            transaction_id="co1:abc123def456",
        )
        assert url == (
            "https://acme.linnex.io/billing?payment=fail&transaction_id=co1:abc123def456"
        )

    def test_return_url_localhost_keeps_port(self) -> None:
        url = payment_browser_return_url(
            host="acme.localhost:8002",
            company_subdomain="acme",
            payment_result="success",
            transaction_id="co1:abc123def456",
        )
        assert url == (
            "http://acme.localhost:8002/billing?payment=success&transaction_id=co1:abc123def456"
        )

    def test_return_url_empty_host_raises(self) -> None:
        with pytest.raises(ValueError, match="host is required"):
            payment_browser_return_url(
                host="  ",
                company_subdomain="acme",
                payment_result="success",
                transaction_id="co1:abc123def456",
            )


class TestPaymentProviderFactory:
    def test_create_config_tinkoff(self) -> None:
        config_entry = PaymentProviderConfigEntry(
            provider_type="tinkoff",
            terminal_key="1787223840074DEMO",
            password="secret",
            api_url="https://securepay.tinkoff.ru/v2",
            receipt_enabled=True,
            taxation="usn_income_outcome",
        )
        config = PaymentProviderFactory._create_config_object(config_entry)
        assert config.terminal_key == "1787223840074DEMO"
        assert config.receipt_enabled is True

    def test_create_config_unknown_type_raises(self) -> None:
        with pytest.raises(ValidationError):
            PaymentProviderConfigEntry.model_validate({"provider_type": "stripe"})

    def test_get_provider_returns_none_for_missing(self) -> None:
        assert PaymentProviderFactory.get_provider("unknown_tinkoff_name") is None


class TestTinkoffCheckOrderStatus:
    def test_rejected_becomes_failed_operation(self) -> None:
        ops = _check_order_terminal_operations(
            transaction_id="co1:abc123def456",
            payments=[{"PaymentId": "91", "Status": "REJECTED", "Amount": 10000}],
        )
        assert len(ops) == 1
        assert ops[0].status == PaymentStatus.FAILED
        assert ops[0].operation_id == "91"
        assert ops[0].amount == 100.0

    def test_refunded_becomes_refunded_operation(self) -> None:
        ops = _check_order_terminal_operations(
            transaction_id="co1:abc123def456",
            payments=[{"PaymentId": "92", "Status": "REFUNDED", "Amount": 10000}],
        )
        assert len(ops) == 1
        assert ops[0].status == PaymentStatus.REFUNDED
        assert ops[0].operation_id == "92"

    def test_new_does_not_emit_operation(self) -> None:
        ops = _check_order_terminal_operations(
            transaction_id="co1:abc123def456",
            payments=[{"PaymentId": "93", "Status": "NEW", "Amount": 10000}],
        )
        assert ops == []

    def test_confirmed_becomes_success_operation(self) -> None:
        ops = _check_order_terminal_operations(
            transaction_id="co1:abc123def456",
            payments=[{"PaymentId": "94", "Status": "CONFIRMED", "Amount": 10000}],
        )
        assert len(ops) == 1
        assert ops[0].status == PaymentStatus.SUCCESS
        assert tinkoff_status("CONFIRMED") == PaymentStatus.SUCCESS.value

    def test_skips_pending_then_takes_confirmed(self) -> None:
        ops = _check_order_terminal_operations(
            transaction_id="co1:abc123def456",
            payments=[
                {"PaymentId": "1", "Status": "NEW", "Amount": 10000},
                {"PaymentId": "2", "Status": "CONFIRMED", "Amount": 10000},
            ],
        )
        assert len(ops) == 1
        assert ops[0].operation_id == "2"
        assert ops[0].status == PaymentStatus.SUCCESS

    def test_multiple_captures_need_an_unambiguous_payment_id(self) -> None:
        payments: list[JsonValue] = [
            {"PaymentId": "11", "Status": "CONFIRMED", "Amount": 10000},
            {"PaymentId": "12", "Status": "CONFIRMED", "Amount": 10000},
        ]
        with pytest.raises(ValueError, match="Ambiguous"):
            _check_order_terminal_operations(transaction_id="co:test", payments=payments)
        matched = _check_order_terminal_operations(
            transaction_id="co:test", payments=payments, external_payment_id="12",
        )
        assert len(matched) == 1 and matched[0].operation_id == "12"
        assert not _check_order_terminal_operations(
            transaction_id="co:test", payments=payments, external_payment_id="13",
        )

    def test_unknown_bank_status_raises(self) -> None:
        with pytest.raises(ValueError, match="unknown Tinkoff payment status"):
            _check_order_terminal_operations(
                transaction_id="co1:abc123def456",
                payments=[{"PaymentId": "95", "Status": "WEIRD", "Amount": 10000}],
            )


@pytest.mark.asyncio
class TestPaymentSyncApply:
    async def test_rejected_sync_does_not_credit_balance(
        self,
        frontend_di: FrontendDi,
        unique_id: str,
        system_user_id: str,
    ) -> None:
        cid = f"co_psync_{unique_id}"
        await _seed_billing_company(
            frontend_di,
            company_id=cid,
            name=f"Payment sync {unique_id}",
            owner_user_id=system_user_id,
            balance=10.0,
        )
        payment_service = frontend_di.payment_service
        txn_id = generate_payment_transaction_id(cid)
        txn = PaymentTransaction(
            transaction_id=txn_id,
            company_id=cid,
            user_id=system_user_id,
            amount=Decimal(100),
            status=PaymentStatus.PENDING,
            payment_provider=PaymentProviderType.TINKOFF,
        )
        _ = await PaymentTransaction.set(txn)
        try:
            applied = await payment_service.apply_sync_operation(
                txn,
                PaymentSyncOperation(
                    transaction_id=txn_id,
                    status=PaymentStatus.FAILED,
                    operation_id="pay_rej",
                    amount=Decimal(100),
                ),
            )
            assert applied is True
            stored = await payment_service.get_transaction(txn_id)
            assert stored is not None
            assert stored.status == PaymentStatus.FAILED
            assert stored.external_payment_id == "pay_rej"
            co = await Company.get(cid)
            assert co is not None
            assert co.balance == 10.0
        finally:
            await Company.delete_by_id(cid)

    async def test_refunded_sync_does_not_credit_balance(
        self,
        frontend_di: FrontendDi,
        unique_id: str,
        system_user_id: str,
    ) -> None:
        cid = f"co_prefund_{unique_id}"
        await _seed_billing_company(
            frontend_di,
            company_id=cid,
            name=f"Payment refund {unique_id}",
            owner_user_id=system_user_id,
            balance=10.0,
        )
        payment_service = frontend_di.payment_service
        txn_id = generate_payment_transaction_id(cid)
        txn = PaymentTransaction(
            transaction_id=txn_id,
            company_id=cid,
            user_id=system_user_id,
            amount=Decimal(100),
            status=PaymentStatus.PENDING,
            payment_provider=PaymentProviderType.TINKOFF,
        )
        _ = await PaymentTransaction.set(txn)
        try:
            applied = await payment_service.apply_sync_operation(
                txn,
                PaymentSyncOperation(
                    transaction_id=txn_id,
                    status=PaymentStatus.REFUNDED,
                    operation_id=f"pay_rf_{unique_id}",
                    amount=Decimal(100),
                ),
            )
            assert applied is True
            stored = await payment_service.get_transaction(txn_id)
            assert stored is not None
            assert stored.status == PaymentStatus.REFUNDED
            assert stored.external_payment_id == f"pay_rf_{unique_id}"
            assert not await payment_service.apply_sync_operation(stored, PaymentSyncOperation(
                transaction_id=txn_id, status=PaymentStatus.REFUNDED,
                operation_id=stored.external_payment_id, amount=Decimal(100),
            ))
            co = await Company.get(cid)
            assert co is not None
            assert co.balance == 10.0
        finally:
            await Company.delete_by_id(cid)


class TestPlatformPublicBaseUrl:
    def test_pydantic_default_is_linnex(self) -> None:
        default = ServerConfig.model_fields["platform_public_base_url"].default
        assert default == "https://linnex.io"

    def test_sync_window_defaults(self) -> None:
        cfg = PaymentProvidersConfig()
        assert cfg.sync_pending_max_age_hours == 24
        assert cfg.sync_check_order_limit == 50


@pytest.mark.asyncio
class TestTinkoffInitNotificationUrl:
    @pytest.mark.parametrize("needs_email", [True, False])
    async def test_topup_uses_platform_public_base(
        self,
        frontend_client: AsyncClient,
        frontend_di: FrontendDi,
        unique_id: str,
        auth_headers: dict[str, str],
        monkeypatch: pytest.MonkeyPatch,
        needs_email: bool,
        bank_http: AcquiringTerminal,
    ) -> None:
        provider = require_configured_provider()
        if needs_email:
            auth_headers = (await principal_without_email(frontend_di, unique_id)).headers
        captured: list[JsonObject] = []
        server = require_brand_resolver().server
        assert server.env == "test"
        domain = "linnex.io"
        request = await workspace_request(frontend_client, auth_headers, "Test checkout", f"pay-{unique_id}"[:46])
        company = await frontend_client.post("/frontend/api/companies", headers=auth_headers, json=request)
        assert company.status_code == 200, company.text
        company_id = company.json()["company_id"]
        token_service = get_token_service()
        actor = token_service.validate_token(auth_headers["Authorization"].removeprefix("Bearer "))
        assert actor is not None
        token = token_service.create_token(actor.user_id, company_id=company_id, roles=["owner"])
        headers = {"Authorization": f"Bearer {token}"}
        endpoint = "/frontend/api/billing/topup"
        assert domain not in server.legal_releases
        terms = ReceiptTerms(name="Аванс", tax="vat122", method="advance", subject="payment")
        monkeypatch.setattr(get_settings().payment_providers, "receipt", terms)

        async def init(bank: TinkoffProvider, method: str, fields: JsonObject) -> JsonObject:
            assert method == "Init" and fields["PayType"] == "O" and fields["Amount"] == 10000
            pending = await PaymentTransaction.by_transaction_id(str(fields["OrderId"]))
            assert pending is not None and pending.status == PaymentStatus.PENDING
            evidence = await LegalRecord.get(str(pending.metadata["order_id"]))
            assert evidence is not None and evidence.purpose == "order"
            assert evidence.verified_data()["transaction_id"] == fields["OrderId"]
            captured.append(fields)
            return {
                "Success": True, "PaymentURL": "https://pay.tbank.ru/test-init",
                "PaymentId": "init-test-1", "TerminalKey": bank.config.terminal_key,
            }

        bank_http.reply = init
        options = await frontend_client.get("/frontend/api/billing/subscription", headers=headers)
        assert options.json()["can_topup"] is True and options.json()["needs_receipt_email"] is needs_email
        request_body = {"amount": 100.0}
        address = "receipt@example.org"
        if needs_email:
            missing = await frontend_client.post(f"{endpoint}/quote", headers=headers, json=request_body)
            assert missing.status_code == 409 and missing.json()["error_code"] == "receipt_email_required"
            invalid = await frontend_client.post(f"{endpoint}/quote", headers=headers,
                                                 json={**request_body, "receipt_email": "bad"})
            assert invalid.status_code == 422
            request_body = {**request_body, "receipt_email": address}
        quote_response = await frontend_client.post(f"{endpoint}/quote", headers=headers, json=request_body)
        assert quote_response.status_code == 200, quote_response.text
        quote = quote_response.json()
        body = {**request_body, "confirmed": True, "quote_id": quote["quote_id"], "digest": quote["digest"]}
        if needs_email:
            changed = await frontend_client.post(endpoint, headers=headers,
                                                 json={**body, "receipt_email": "other@example.org"})
            assert changed.status_code == 403
        for change in [{"amount": 200.0}, {"confirmed": False}, {"digest": "0" * 64}]:
            attempt = await frontend_client.post(endpoint, headers=headers, json={**body, **change})
            assert attempt.status_code == 403, attempt.text
        assert captured == []
        response = await frontend_client.post(endpoint, headers=headers, json=body)
        assert response.status_code == 200, response.text
        replay = await frontend_client.post(endpoint, headers=headers, json=body)
        assert replay.json() == response.json()
        documents = await frontend_client.get("/frontend/api/companies/documents", headers=headers)
        assert documents.status_code == 200
        assert any(item["original_sha256"] == quote["digest"] for item in documents.json())
        assert len(captured) == 1
        receipt = captured[0]["Receipt"]
        assert isinstance(receipt, dict)
        assert receipt["Items"] == [{
            "Name": terms.name, "Price": 10000, "Quantity": 1, "Amount": 10000,
            "Tax": terms.tax, "PaymentMethod": terms.method, "PaymentObject": terms.subject,
        }]
        if needs_email:
            assert receipt["Email"] == address and address not in documents.text
        public_base = require_platform_public_base_url()
        assert captured[0]["NotificationURL"] == (
            f"{public_base}/api/v1/payments/webhook/{provider.registry_name}"
        )
        payload = response.json()
        transaction_id = payload["transaction_id"]
        stored = await frontend_di.payment_service.get_transaction(transaction_id)
        assert stored is not None
        deleted = await PaymentTransaction.delete_by_id(stored.transaction_id)
        if not deleted:
            raise AssertionError("failed to delete topup test transaction")


@pytest.mark.asyncio
class TestTinkoffWebhookCredits:
    async def test_confirmed_credits_without_sync(
        self,
        frontend_client: AsyncClient,
        frontend_di: FrontendDi,
        unique_id: str,
        system_user_id: str,
    ) -> None:
        provider = require_configured_provider()
        cid = f"co_wh_{unique_id}"
        await _seed_billing_company(
            frontend_di,
            company_id=cid,
            name=f"Webhook credit {unique_id}",
            owner_user_id=system_user_id,
            balance=10.0,
        )
        payment_service = frontend_di.payment_service
        txn_id = generate_payment_transaction_id(cid)
        txn = PaymentTransaction(
            transaction_id=txn_id,
            company_id=cid,
            user_id=system_user_id,
            amount=Decimal(100),
            status=PaymentStatus.PENDING,
            payment_provider=PaymentProviderType.TINKOFF,
        )
        _ = await PaymentTransaction.set(txn)
        payment_id = f"pay{unique_id[:12]}"
        payload = {
            "TerminalKey": provider.config.terminal_key,
            "OrderId": txn_id,
            "Success": True,
            "Status": "CONFIRMED",
            "PaymentId": payment_id,
            "ErrorCode": "0",
            "Amount": 10000,
        }
        payload["Token"] = compute_tinkoff_token(payload, provider.config.password)
        try:
            response = await frontend_client.post(
                "/frontend/api/v1/payments/webhook/tinkoff_main",
                json=payload,
            )
            assert response.status_code == 200
            assert response.text == "OK"
            stored = await payment_service.get_transaction(txn_id)
            assert stored is not None
            assert stored.status == PaymentStatus.SUCCESS
            assert stored.balance_applied is True
            co = await Company.get(cid)
            assert co is not None
            assert co.balance == 110.0
            for status, cents, expected, balance in (
                ("PARTIAL_REFUNDED", 2500, PaymentStatus.REVIEW, 110.0),
                ("PARTIAL_REFUNDED", 2500, PaymentStatus.REVIEW, 110.0),
                ("CONFIRMED", 10000, PaymentStatus.REVIEW, 110.0),
                ("REFUNDED", 10000, PaymentStatus.REFUNDED, 10.0),
                ("REFUNDED", 10000, PaymentStatus.REFUNDED, 10.0),
                ("CONFIRMED", 10000, PaymentStatus.REFUNDED, 10.0),
            ):
                change = {**payload, "Status": status, "Amount": cents}
                change["Token"] = compute_tinkoff_token(change, provider.config.password)
                response = await frontend_client.post(
                    "/frontend/api/v1/payments/webhook/tinkoff_main", json=change,
                )
                assert response.status_code == 200, response.text
                stored = await payment_service.get_transaction(txn_id)
                assert stored and stored.status == expected
                co = await Company.get(cid)
                assert co and co.balance == balance
        finally:
            await Company.delete_by_id(cid)


@pytest.mark.asyncio
class TestPaymentSyncReconciliation:
    async def test_success_without_payment_id_does_not_call_check_order(
        self,
        frontend_di: FrontendDi,
        unique_id: str,
        system_user_id: str,
        bank_http: AcquiringTerminal,
    ) -> None:
        _ = require_configured_provider()
        cid = f"co_ok_{unique_id}"
        await _seed_billing_company(
            frontend_di,
            company_id=cid,
            name=f"Payment success flood {unique_id}",
            owner_user_id=system_user_id,
            balance=0.0,
        )
        payment_service = frontend_di.payment_service
        now = datetime.now(timezone.utc)
        for index in range(120):
            txn = PaymentTransaction(
                transaction_id=f"{cid}:ok{index:03d}{unique_id[:8]}",
                company_id=cid,
                user_id=system_user_id,
                amount=Decimal(100),
                status=PaymentStatus.SUCCESS,
                payment_provider=PaymentProviderType.TINKOFF,
                created_at=now,
                completed_at=now,
            )
            _ = await PaymentTransaction.set(txn)
        sync_service = PaymentSyncService(
            payment_service,
            get_settings().payment_providers,
        )
        try:
            stats = await sync_service.sync_pending_transactions(cid)
            assert stats.total_pending == 0
            assert stats.checked == 0
            assert bank_http.calls == []
        finally:
            await Company.delete_by_id(cid)

    async def test_stale_pending_stays_recoverable_after_inconclusive_check(
        self,
        frontend_di: FrontendDi,
        unique_id: str,
        system_user_id: str,
        monkeypatch: pytest.MonkeyPatch,
        bank_http: AcquiringTerminal,
    ) -> None:
        _ = require_configured_provider()
        monkeypatch.setattr(get_settings().payment_providers, "sync_pending_max_age_hours", 24)
        monkeypatch.setattr(get_settings().payment_providers, "sync_check_order_limit", 50)
        cid = f"co_exp_{unique_id}"
        await _seed_billing_company(
            frontend_di,
            company_id=cid,
            name=f"Payment expire {unique_id}",
            owner_user_id=system_user_id,
            balance=10.0,
        )
        payment_service = frontend_di.payment_service
        stale_id = generate_payment_transaction_id(cid)
        fresh_id = generate_payment_transaction_id(cid)
        stale = PaymentTransaction(
            transaction_id=stale_id,
            company_id=cid,
            user_id=system_user_id,
            amount=Decimal(100),
            status=PaymentStatus.PENDING,
            payment_provider=PaymentProviderType.TINKOFF,
            created_at=datetime.now(timezone.utc) - timedelta(hours=25),
        )
        fresh = PaymentTransaction(
            transaction_id=fresh_id,
            company_id=cid,
            user_id=system_user_id,
            amount=Decimal(100),
            status=PaymentStatus.PENDING,
            payment_provider=PaymentProviderType.TINKOFF,
        )
        _ = await PaymentTransaction.set(stale)
        _ = await PaymentTransaction.set(fresh)
        check_ids: list[str] = []

        async def lookup(bank: TinkoffProvider, method: str, fields: JsonObject) -> JsonObject:
            assert method == "CheckOrder"
            key = str(fields["OrderId"])
            check_ids.append(key)
            return {
                "TerminalKey": bank.config.terminal_key, "Success": True, "ErrorCode": "0",
                "OrderId": fresh_id, "Payments": [
                    {"PaymentId": unique_id, "Status": "CONFIRMED", "Amount": 10000},
                ] if key == stale_id else [],
            }

        bank_http.reply = lookup
        sync_service = PaymentSyncService(payment_service, get_settings().payment_providers)
        try:
            stats = await sync_service.sync_pending_transactions(cid)
            assert set(check_ids) == {stale_id, fresh_id}
            assert stats.updated == 0
            for key in (fresh_id, stale_id):
                stored = await payment_service.get_transaction(key)
                assert stored and stored.status == PaymentStatus.PENDING and stored.next_check_at
            co = await Company.get(cid)
            assert co and co.balance == 10.0
        finally:
            await Company.delete_by_id(cid)
