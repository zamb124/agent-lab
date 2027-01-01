"""The offline RKN handoff must never export credentials or execute company metadata."""

from core.config.models import LegalConfig
from scripts.tools.rkn_notice import worksheet


def test_notice_uses_only_public_operator_details() -> None:
    legal = LegalConfig().model_copy(update={
        "bank_account": "NEVER_INCLUDE_BANK_ACCOUNT",
        "legal_address_ru": "Office </script><script>unexpected()</script>",
    })
    html = worksheet(legal)
    assert f"{legal.cloud_provider} · {legal.cloud_region}" in html
    assert legal.inn in html and legal.ogrn in html and legal.kpp in html
    assert "NEVER_INCLUDE_BANK_ACCOUNT" not in html
    assert "RKN_OPERATOR_RECORD" not in html
    assert html.count("<script>") == 1
    assert r"\u003c/script\u003e" in html
    assert "connect-src 'none'" in html and "form-action 'none'" in html
    assert "https://pd.rkn.gov.ru/operators-registry/notification/form/" in html
    assert "https://pd.rkn.gov.ru/operators-registry/notification/updateform/" in html
    assert "https://pd.rkn.gov.ru/operators-registry/notification_check/" in html


def test_registry_observation_only_applies_to_the_operator_checked() -> None:
    legal = LegalConfig().model_copy(update={"inn": "9717194941", "ogrn": "1267700280132"})
    assert "30.12.2026" in worksheet(legal)
    for change in [{"inn": "0000000000"}, {"ogrn": "0000000000000"}]:
        assert "30.12.2026" not in worksheet(legal.model_copy(update=change))
