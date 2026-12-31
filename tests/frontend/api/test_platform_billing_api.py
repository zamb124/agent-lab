"""
API platform-billing: доступ system, цены, отчёт usage.
"""


from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest

from core.models.billing_models import TariffPlan
from core.models.billing_resource_price import PLATFORM_PRICE_COMPANY_ID, BillingResourcePrice
from core.models.billing_settlement_rules import BillingSettlementRules
from core.models.identity_models import Company
from core.models.payment_models import PaymentProviderType
from core.models.payment_transaction import PaymentTransaction
from core.types import parse_json_object, require_json_array, require_json_object
from tests.fixtures.auth import set_test_company_member_roles  # noqa: F401


@pytest.mark.asyncio
async def test_platform_billing_prices_forbidden_non_system(frontend_client_with_auth):
    response = await frontend_client_with_auth.get("/frontend/api/platform-billing/prices")
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_platform_billing_prices_system(frontend_client_system):
    response = await frontend_client_system.get("/frontend/api/platform-billing/prices")
    assert response.status_code == 200
    data = response.json()
    assert "effective" in data
    assert isinstance(data["effective"], dict)


@pytest.mark.asyncio
async def test_platform_billing_put_prices_roundtrip(frontend_client_system, frontend_di):
    """Пишет каталог цен платформы (пустой company_id)."""
    await BillingResourcePrice.replace_catalog(PLATFORM_PRICE_COMPANY_ID, {})

    payload = {"llm": {"*": 0.042}}
    response = await frontend_client_system.put(
        "/frontend/api/platform-billing/prices",
        json=payload,
    )
    assert response.status_code == 200

    raw = await BillingResourcePrice.catalog_for_company(PLATFORM_PRICE_COMPANY_ID)
    assert raw == payload

    get_response = await frontend_client_system.get("/frontend/api/platform-billing/prices")
    assert get_response.status_code == 200
    body = get_response.json()
    assert body["storage_override"] == payload
    assert body["effective"]["llm"]["*"] == 0.042

    await BillingResourcePrice.replace_catalog(PLATFORM_PRICE_COMPANY_ID, {})


@pytest.mark.asyncio
async def test_platform_billing_usage_report_system(frontend_client_system):
    response = await frontend_client_system.get(
        "/frontend/api/platform-billing/usage-report",
        params={"limit": 5},
    )
    assert response.status_code == 200
    data = response.json()
    assert "items" in data
    assert isinstance(data["items"], list)


@pytest.mark.asyncio
async def test_platform_billing_facets_usage_types_forbidden_non_system(frontend_client_with_auth):
    response = await frontend_client_with_auth.get("/frontend/api/platform-billing/facets/usage-types")
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_platform_billing_facets_usage_types_system(frontend_client_system):
    response = await frontend_client_system.get("/frontend/api/platform-billing/facets/usage-types")
    assert response.status_code == 200
    data = response.json()
    assert "items" in data
    assert isinstance(data["items"], list)
    values = {item["value"] for item in data["items"]}
    assert "tool_call" in values
    assert "llm_request" in values


@pytest.mark.asyncio
async def test_platform_billing_facets_resource_names_system(frontend_client_system):
    response = await frontend_client_system.get("/frontend/api/platform-billing/facets/resource-names")
    assert response.status_code == 200
    data = response.json()
    assert "items" in data
    assert isinstance(data["items"], list)


@pytest.mark.asyncio
async def test_platform_billing_company_resolve_accepts_display_label(frontend_client_system):
    response = await frontend_client_system.get(
        "/frontend/api/platform-billing/company-resolve",
        params={"q": "System (system)"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["company_id"] == "system"


@pytest.mark.asyncio
async def test_platform_billing_settlement_rules_roundtrip(frontend_client_system, frontend_di, unique_id):
    cid = "system"
    prev = await BillingSettlementRules.for_scope(cid)
    try:
        body = {
            "version": 1,
            "application_mode": "all_matching",
            "rules": [
                {
                    "rule_id": f"api_rule_{unique_id}",
                    "enabled": True,
                    "priority": 10,
                    "resource_name": "llm:*",
                    "usage_type": "llm_request",
                    "quantity_from": "const:1",
                    "match": {"operation_name_prefix": "x."},
                }
            ],
        }
        put_r = await frontend_client_system.put(
            f"/frontend/api/platform-billing/settlement-rules/{cid}",
            json=body,
        )
        assert put_r.status_code == 200
        get_r = await frontend_client_system.get(f"/frontend/api/platform-billing/settlement-rules/{cid}")
        assert get_r.status_code == 200
        doc = get_r.json()["document"]
        assert doc["rules"][0]["rule_id"] == f"api_rule_{unique_id}"
    finally:
        if prev is None:
            _ = await BillingSettlementRules.delete_by_id(cid)
        else:
            await BillingSettlementRules.save_document(cid, prev.company_id, prev.document)


@pytest.mark.asyncio
async def test_platform_billing_settlement_rules_invalid_422(frontend_client_system):
    body = {
        "version": 1,
        "application_mode": "all_matching",
        "rules": [
            {
                "rule_id": "bad_usage",
                "resource_name": "llm:*",
                "usage_type": "not_a_real_usage_type",
                "match": {},
            }
        ],
    }
    response = await frontend_client_system.put(
        "/frontend/api/platform-billing/settlement-rules/system",
        json=body,
    )
    assert response.status_code == 422, response.text


@pytest.mark.asyncio
async def test_platform_billing_settlement_rules_unknown_company_404(frontend_client_system, unique_id):
    cid = f"no_such_company_{unique_id}"
    response = await frontend_client_system.get(f"/frontend/api/platform-billing/settlement-rules/{cid}")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_platform_billing_company_prices_roundtrip(frontend_client_system, frontend_di, unique_id):
    cid = f"co_price_{unique_id}"
    await BillingResourcePrice.replace_catalog(cid, {})
    payload = {"llm": {"*": 77.1}}
    put_r = await frontend_client_system.put(
        f"/frontend/api/platform-billing/prices/company/{cid}",
        json=payload,
    )
    assert put_r.status_code == 200
    get_r = await frontend_client_system.get(f"/frontend/api/platform-billing/prices/company/{cid}")
    assert get_r.status_code == 200
    data = get_r.json()
    assert data["company_id"] == cid
    assert data["storage_override"] == payload
    await BillingResourcePrice.replace_catalog(cid, {})


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid", [
    {"llm": {"*": -0.01}}, {"llm": {" ": 0}}, {" llm": {"*": 0}}, {"llm": {"*": False}},
])
async def test_invalid_tariffs_cannot_replace_an_explicit_zero(frontend_client_system, unique_id, invalid):
    endpoint = f"/frontend/api/platform-billing/prices/company/{unique_id}"
    existing = {"llm": {"*": 0.0}}
    await BillingResourcePrice.replace_catalog(unique_id, existing)
    try:
        response = await frontend_client_system.put(endpoint, json=invalid)
        assert response.status_code == 400
        assert await BillingResourcePrice.catalog_for_company(unique_id) == existing
    finally:
        await BillingResourcePrice.replace_catalog(unique_id, {})


@pytest.mark.asyncio
async def test_platform_billing_company_prices_include_tariff_unit_price(
    frontend_client_system,
    frontend_di,
    unique_id,
    system_user_id,
):
    """Ассерты только по company-level override (уникальный cid): parallel-safe,
    глобальный ключ billing:resource_base_prices_json не трогаем."""
    cid = f"co_price_tariff_{unique_id}"
    company = Company(
        company_id=cid,
        name="Price tariff",
        owner_user_id=system_user_id,
        members={system_user_id: ["owner"]},
        tariff_plan=TariffPlan.BASIC,
        balance=1000.0,
    )
    await Company.set(company)
    try:
        await BillingResourcePrice.replace_catalog(cid, {"llm": {"gpt-test": 0.03}})

        response = await frontend_client_system.get(
            f"/frontend/api/platform-billing/prices/company/{cid}"
        )
        assert response.status_code == 200
        data = response.json()
        assert data["static_base"]["llm"]["*"] > 0
        assert data["effective"]["llm"]["gpt-test"] == pytest.approx(0.03)
        assert data["tariff_plan"] == "basic"
        assert data["tariff_multipliers"]["llm"]["*"] == pytest.approx(1.25)
        assert data["tariff_multipliers"]["llm"]["gpt-test"] == data["tariff_multipliers"]["llm"]["*"]
        for category, resources in data["effective"].items():
            for resource, base_price in resources.items():
                multiplier = data["tariff_multipliers"][category][resource]
                assert data["unit_effective"][category][resource] == pytest.approx(base_price * multiplier)
        assert data["managed_usd_multiplier"] == data["tariff_multipliers"]["billing"]["*"]
        assert data["unit_effective"]["llm"]["gpt-test"] == pytest.approx(0.03 * 1.25)
    finally:
        await BillingResourcePrice.replace_catalog(cid, {})


@pytest.mark.asyncio
async def test_platform_billing_put_prices_invalid_catalog_400(frontend_client_system):
    response = await frontend_client_system.put(
        "/frontend/api/platform-billing/prices",
        json={"llm": "not-a-dict"},
    )
    assert response.status_code == 400, response.text


@pytest.mark.asyncio
async def test_platform_billing_put_prices_tool_category_rejected_400(frontend_client_system):
    response = await frontend_client_system.put(
        "/frontend/api/platform-billing/prices",
        json={"tool": {"*": 1.0}},
    )
    assert response.status_code == 400, response.text


@pytest.mark.asyncio
async def test_platform_billing_put_settlement_rules_tool_resource_rejected_400(
    frontend_client_system,
):
    body = {
        "version": 1,
        "application_mode": "all_matching",
        "rules": [
            {
                "rule_id": "bad_tool_res",
                "enabled": True,
                "priority": 1,
                "resource_name": "tool:external_api",
                "usage_type": "tool_call",
                "quantity_from": "const:1",
                "match": {"operation_name_prefix": "x."},
            }
        ],
    }
    response = await frontend_client_system.put(
        "/frontend/api/platform-billing/settlement-rules/system",
        json=body,
    )
    assert response.status_code == 400, response.text


@pytest.mark.asyncio
async def test_platform_billing_put_company_prices_invalid_400(
    frontend_client_system, unique_id: str,
):
    cid = f"co_bad_{unique_id}"
    response = await frontend_client_system.put(
        f"/frontend/api/platform-billing/prices/company/{cid}",
        json={"x": 1},
    )
    assert response.status_code == 400, response.text


@pytest.mark.asyncio
async def test_platform_billing_put_company_prices_tool_category_rejected_400(
    frontend_client_system, unique_id: str,
):
    cid = f"co_tool_{unique_id}"
    response = await frontend_client_system.put(
        f"/frontend/api/platform-billing/prices/company/{cid}",
        json={"tool": {"*": 1.0}},
    )
    assert response.status_code == 400, response.text


@pytest.mark.asyncio
async def test_platform_billing_get_company_prices_whitespace_id_422(frontend_client_system):
    response = await frontend_client_system.get("/frontend/api/platform-billing/prices/company/%20")
    assert response.status_code == 422, response.text


@pytest.mark.asyncio
async def test_platform_billing_companies_overview_system(frontend_client_system):
    response = await frontend_client_system.get(
        "/frontend/api/platform-billing/companies-billing-overview",
        params={"limit": 10, "offset": 0},
    )
    assert response.status_code == 200
    data = parse_json_object(response.text, "companies_billing_overview")
    items = require_json_array(data["items"], "items")
    total = data["total"]
    assert isinstance(total, int)
    assert data["limit"] == 10
    assert data["offset"] == 0
    assert total >= len(items)
    rows = [require_json_object(row, "items[]") for row in items]
    ids = [row["company_id"] for row in rows]
    assert "system" in ids
    first = next(r for r in rows if r["company_id"] == "system")
    assert "balance" in first
    assert "tariff_plan" in first
    assert "monthly_budget" in first
    name = first.get("name")
    assert isinstance(name, str) and len(name) > 0
    assert first.get("subdomain") is not None


@pytest.mark.asyncio
async def test_platform_billing_companies_overview_forbidden_non_system(frontend_client_with_auth):
    response = await frontend_client_with_auth.get(
        "/frontend/api/platform-billing/companies-billing-overview",
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_platform_billing_company_resolve_by_company_id(frontend_client_system):
    response = await frontend_client_system.get(
        "/frontend/api/platform-billing/company-resolve",
        params={"q": "system"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["company_id"] == "system"
    assert data["name"]


@pytest.mark.asyncio
async def test_platform_billing_company_resolve_by_subdomain_slug(
    frontend_client_system,
    frontend_di,
    unique_id: str,
    system_user_id: str,
) -> None:
    slug = f"bl-{unique_id}"
    cid = f"co_slug_{unique_id}"
    company = Company(
        company_id=cid,
        name=f"Billing slug test {unique_id}",
        owner_user_id=system_user_id,
        members={system_user_id: ["owner"]},
        subdomain=slug,
    )
    await Company.set(company)
    try:
        by_slug = await frontend_client_system.get(
            "/frontend/api/platform-billing/company-resolve",
            params={"q": slug},
        )
        assert by_slug.status_code == 200
        assert by_slug.json()["company_id"] == cid

        mixed = await frontend_client_system.get(
            "/frontend/api/platform-billing/company-resolve",
            params={"q": slug.upper()},
        )
        assert mixed.status_code == 200
        assert mixed.json()["company_id"] == cid
    finally:
        await Company.delete_by_id(cid)


@pytest.mark.asyncio
async def test_platform_billing_company_resolve_unknown_404(frontend_client_system, unique_id: str):
    response = await frontend_client_system.get(
        "/frontend/api/platform-billing/company-resolve",
        params={"q": f"zzz_no_company_{unique_id}"},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_platform_billing_facets_billing_companies(frontend_client_system):
    response = await frontend_client_system.get(
        "/frontend/api/platform-billing/facets/billing-companies",
        params={"limit": 5},
    )
    assert response.status_code == 200
    data = response.json()
    assert "items" in data
    assert isinstance(data["items"], list)


@pytest.mark.asyncio
async def test_company_directory_and_overview_scope(
    frontend_client_system, frontend_client_with_auth, unique_id: str, system_user_id: str,
) -> None:
    base = "/frontend/api/platform-billing"
    directory = f"{base}/facets/billing-companies"
    overview = f"{base}/companies-billing-overview"
    first, second = [
        Company(
            company_id=f"scope_{suffix}_{unique_id}", subdomain=f"shop-{suffix}-{unique_id}",
            name=f"Кофейня Лиса {unique_id}", owner_user_id=system_user_id, members={system_user_id: ["owner"]},
        ) for suffix in ("a", "b")
    ]
    try:
        for company in (first, second):
            await Company.set(company)
        denied = await frontend_client_with_auth.get(directory, params={"q": first.company_id})
        assert denied.status_code == 403
        for term in (first.name.upper(), first.company_id.upper(), first.subdomain, f"scope_a_{unique_id[:-1]}"):
            response = await frontend_client_system.get(directory, params={"q": term, "limit": 1})
            assert response.status_code == 200, response.text
            assert response.json()["items"] == [
                {"value": first.company_id, "label": f"{first.name} ({first.subdomain})"},
            ]
        for query in ("%", f"missing-{unique_id}"):
            response = await frontend_client_system.get(directory, params={"q": query})
            assert all(row["value"] != first.company_id for row in response.json()["items"])
        for offset in (0, 1):
            response = await frontend_client_system.get(overview, params={"company_id": second.company_id, "offset": offset})
            assert response.status_code == 200
            assert response.json()["total"] == 1
            if not offset:
                assert response.json()["items"][0]["system_access"] == "unavailable"
            assert [row["company_id"] for row in response.json()["items"]] == ([] if offset else [second.company_id])
    finally:
        for company in (first, second):
            await Company.delete_by_id(company.company_id)


@pytest.mark.asyncio
async def test_platform_billing_default_settlement_rules_template(frontend_client_system):
    response = await frontend_client_system.get("/frontend/api/platform-billing/default-settlement-rules")
    assert response.status_code == 200
    data = response.json()
    doc = data["document"]
    assert doc.get("application_mode") == "first_win"
    assert isinstance(doc.get("rules"), list)
    assert len(doc["rules"]) >= 5


@pytest.mark.asyncio
async def test_platform_billing_balance_grant_forbidden_non_system(frontend_client_with_auth):
    response = await frontend_client_with_auth.post(
        "/frontend/api/platform-billing/balance-grant",
        json={"operation_id": str(uuid4()), "company_id": "system", "amount": 1.0},
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_platform_billing_balance_grant_unknown_company_404(
    frontend_client_system, unique_id: str,
):
    cid = f"no_co_{unique_id}"
    response = await frontend_client_system.post(
        "/frontend/api/platform-billing/balance-grant",
        json={"operation_id": str(uuid4()), "company_id": cid, "amount": 1.0},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_platform_billing_balance_grant_creates_grant_transaction(
    frontend_client_system,
    frontend_di,
    unique_id: str,
    system_user_id: str,
) -> None:
    cid = f"co_grant_{unique_id}"
    company = Company(
        company_id=cid,
        name=f"Grant test {unique_id}",
        owner_user_id=system_user_id,
        members={system_user_id: ["owner"]},
        balance=10.0,
    )
    await Company.set(company)
    try:
        path = "/frontend/api/platform-billing/balance-grant"
        body = {"operation_id": str(uuid4()), "company_id": cid, "amount": 2.5, "note": f"n-{unique_id}"}
        replies = await asyncio.gather(*(frontend_client_system.post(path, json=body) for _ in range(6)))
        assert all(r.status_code == 200 for r in replies), [r.text for r in replies]
        data = replies[0].json()
        assert all(r.json() == data for r in replies)
        for change in ({"amount": 3.5}, {"note": "different"}):
            conflict = await frontend_client_system.post(path, json={**body, **change})
            assert conflict.status_code == 409 and conflict.json()["error_code"] == "idempotency_key_reused"
        assert data["amount"] == 2.5
        assert data["company_id"] == cid
        assert data["balance"] == 12.5
        co2 = await Company.get(cid)
        assert co2 is not None
        assert co2.balance == 12.5
        txs = (
            await PaymentTransaction.page_for_company_by_created_at_desc(cid, limit=20)
        ).items
        by_id = [t for t in txs if t.transaction_id == data["transaction_id"]]
        assert len(by_id) == 1
        assert by_id[0].payment_provider == PaymentProviderType.GRANT
        assert by_id[0].metadata["note"] == f"n-{unique_id}"
    finally:
        await PaymentTransaction.delete_for_company(cid)
        await Company.delete_by_id(cid)
