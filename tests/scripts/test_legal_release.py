"""Exercise release checks exclusively against temporary, synthetic evidence."""

import hashlib
import json
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from apps.shop.services.seller import seller_copy
from core.billing.router import RouterAdmission
from core.config.models import LegalRelease, SellerTerms, default_platform_brands
from core.identity.legal_access import current_release, edition, route_digest
from core.utils.time import utcnow
from deploy.scripts.legal_release import check, problems, verify_package
from scripts.tools.legal_evidence import incident_deadlines


def test_missing_documents_warn_on_deploy_and_fail_strict_audit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    domain = "linnex.io"
    profile = tmp_path / "production.json"
    _ = profile.write_text(json.dumps({
        "server": {"env": "production"},
        "platform_brands": {domain: default_platform_brands()[domain].model_dump(mode="json")},
    }))
    with pytest.raises(SystemExit, match="LINNEX_LEGAL_EVIDENCE"):
        check(profile, None)
    check(profile, None, warn_only=True)
    output = capsys.readouterr()
    assert not output.out
    assert "[WARN] Нужен закрытый архив" in output.err and "[WARN] linnex.io" in output.err
    assert "Выкладка продолжается" in output.err
    _ = profile.write_text('{"server":{"env":"production"},"platform_brands":{}}')
    with pytest.raises(ValueError, match="домен оператора"):
        check(profile, None, warn_only=True)


def test_production_domains_can_release_without_regulator_evidence(tmp_path: Path) -> None:
    archive = tmp_path / "archive"
    archive.mkdir()
    evidence: dict[str, str] = {}
    for key in ("contracts", "data_map", "security"):
        data = key.encode()
        evidence[key] = hashlib.sha256(data).hexdigest()
        _ = (archive / evidence[key]).write_bytes(data)

    now = utcnow()
    brands = default_platform_brands()
    releases = {
        domain: {
            **evidence,
            "terms_sha256": edition(domain, brands[domain]),
            "parties": ["personal", "company"],
            "approved_at": (now - timedelta(hours=1)).isoformat(),
            "expires_at": (now + timedelta(hours=1)).isoformat(),
        }
        for domain in ("linnex.io", "agents-lab.ru")
    }
    for release in releases.values():
        _ = (archive / f"approval-{release['terms_sha256']}.json").write_text(json.dumps(release))
    profile = tmp_path / "production.json"
    _ = profile.write_text(json.dumps({
        "platform_brands": {domain: brands[domain].model_dump(mode="json") for domain in releases},
        "server": {"env": "production", "legal_releases": releases},
    }))
    assert problems(profile, archive) == []
    for key, digest in evidence.items():
        path = archive / digest
        content = path.read_bytes()
        path.unlink()
        assert problems(profile, archive) == [
            f"{domain} · отсутствует или изменён документ {key}" for domain in sorted(releases)
        ]
        _ = path.write_bytes(content)


def test_release_is_bound_to_content_and_archive(tmp_path: Path) -> None:
    domain = "linnex.io"
    brand = default_platform_brands()[domain]
    digest = edition(domain, brand)
    folder = tmp_path / "archive"
    folder.mkdir()

    def save(name: str) -> str:
        data = name.encode()
        identity = hashlib.sha256(data).hexdigest()
        _ = (folder / identity).write_bytes(data)
        return identity

    now = utcnow()
    release = LegalRelease(
        terms_sha256=digest, contracts=save("contracts"), parties=frozenset({"personal"}),
        data_map=save("data map"), security=save("security"), ai_routes={"b" * 64: save("route")},
        approved_at=now - timedelta(days=1), expires_at=now + timedelta(days=1),
    )
    assert current_release(release, digest, payments=False)
    assert not current_release(release, digest, payments=True)
    assert not current_release(release, "a" * 64, payments=False)
    assert not current_release(release.model_copy(update={"expires_at": now}), digest, payments=False)
    assert not current_release(release.model_copy(update={"approved_at": now + timedelta(hours=1)}), digest, payments=False)
    assert verify_package(folder, release) == []
    business = LegalRelease.model_validate({**release.model_dump(), "parties": ["company"]})
    assert verify_package(folder, business) == []
    with pytest.raises(ValidationError):
        _ = LegalRelease.model_validate({**business.model_dump(), "invoice_vat": "exempt"})
    payments = {**business.model_dump(), "payments": save("payments"), "corporate_cards": save("business cards")}
    with pytest.raises(ValidationError, match="approved receipt"):
        _ = LegalRelease.model_validate(payments)
    for tax, vat in (("none", "exempt"), ("vat0", "0"), ("vat105", "5"), ("vat107", "7"),
                     ("vat110", "10"), ("vat122", "22"), ("vat22", "22")):
        receipt = {"tax": tax, "method": "advance", "subject": "payment", "name": "Аванс"}
        approved = LegalRelease.model_validate({**payments, "invoice_vat": vat, "card_receipt": receipt})
        assert verify_package(folder, approved) == []
        with pytest.raises(ValidationError, match="Inconsistent VAT"):
            _ = LegalRelease.model_validate({
                **approved.model_dump(), "invoice_vat": "exempt" if vat != "exempt" else "0",
            })
    prior = LegalRelease.model_validate({
        **release.model_dump(), "outstanding_offers": {"c" * 64: save("prior contract")},
    })
    assert verify_package(folder, prior) == []
    (folder / prior.outstanding_offers["c" * 64]).unlink()
    assert verify_package(folder, prior) == ["outstanding_offers/" + "c" * 64]
    with pytest.raises(ValidationError):
        _ = LegalRelease.model_validate({**release.model_dump(), "outstanding_offers": {digest: release.contracts}})
    bad_route = release.model_copy(update={"ai_routes": {"b" * 64: "0" * 64}})
    assert verify_package(folder, bad_route) == ["ai_routes/" + "b" * 64]
    profile = tmp_path / "production.json"
    brands = {domain: brand.model_dump(mode="json")}
    server = {"legal_releases": {domain: release.model_dump(mode="json")}}
    _ = profile.write_text(json.dumps({"platform_brands": brands, "server": server}))
    approval = folder / f"approval-{digest}.json"
    assert problems(profile, folder)
    _ = approval.write_text("invalid")
    assert problems(profile, folder)
    approval.unlink()
    approval.symlink_to(profile)
    assert problems(profile, folder)
    approval.unlink()
    _ = approval.write_text(release.model_dump_json())
    assert problems(profile, folder) == []
    # All documents still exist. A changed scope requires an independent decision.
    for changes in ({"parties": ["personal", "company"]}, {"expires_at": now + timedelta(days=2)},
                    {"payments": payments["payments"], "invoice_vat": "22"},
                    {"ai_routes": {}}):
        modified = LegalRelease.model_validate({**release.model_dump(), **changes})
        assert verify_package(folder, modified) == []
        _ = approval.write_text(modified.model_dump_json())
        assert len(problems(profile, folder)) == 1
    _ = approval.write_text(release.model_dump_json())
    assert problems(profile, None)
    _ = (folder / release.security).write_text("different file")
    assert verify_package(folder, release) == ["security"]
    (folder / release.contracts).unlink()
    assert verify_package(folder, release) == ["contracts", "security"]
    assert problems(profile, folder)
    _ = profile.write_text(json.dumps({"platform_brands": brands, "server": {"env": "development"}}))
    with pytest.raises(ValueError, match="производственный профиль"):
        check(profile, folder, warn_only=True)
    with pytest.raises(ValidationError):
        _ = LegalRelease.model_validate({**release.model_dump(), "approved_at": now.replace(tzinfo=None)})


def test_both_deadlines_run_from_detection_across_weekend_and_year() -> None:
    assert incident_deadlines("2027-12-31T23:15:00+03:00") == ("2028-01-01T20:15:00Z", "2028-01-03T20:15:00Z")
    with pytest.raises(ValueError):
        _ = incident_deadlines("2027-12-31T23:15:00")


def test_route_approval_does_not_transfer_to_other_model_or_backup_path() -> None:
    request = RouterAdmission(
        operation_id=uuid4(), request_digest="d" * 64, company_id="workspace", user_id="person",
        project_id="pilot", principal_id="key", connection_revision="v1", endpoint="chat/completions",
        model_id="provider:model", cost_origin="company",
    )
    route = route_digest(request, {"origin": "first"})
    assert route != route_digest(request, {"origin": "other"})
    assert route != route_digest(request, {"origin": "first", "alternate_direct": True})
    for key in ("company_id", "project_id", "model_id", "endpoint", "connection_revision"):
        assert route != route_digest(request.model_copy(update={key: "another"}), {"origin": "first"})
    assert route == route_digest(request.model_copy(update={"operation_id": uuid4()}), {"origin": "first"})


def test_public_seller_copy_is_scoped_and_excludes_private_approval() -> None:
    seller = SellerTerms(
        agreement_sha256="b" * 64, evidence_sha256="c" * 64, inn="1234567890", ogrn="1234567890123",
        name="ООО «Пример»", address="Тестовая улица, дом 1", contact="shop@example.org",
        sale="Оплата при получении", returns="Обращения по телефону", privacy="Для выдачи заказа",
    )
    public = seller_copy("test", seller)
    assert public["name"] == seller.name
    assert "agreement_sha256" not in public and "evidence_sha256" not in public
    assert public["digest"] != seller_copy("another", seller)["digest"]
    assert public["digest"] != seller_copy("test", seller.model_copy(update={"sale": "Оплата при доставке"}))["digest"]
