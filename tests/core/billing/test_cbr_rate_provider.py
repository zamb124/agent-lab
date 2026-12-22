"""
Тесты провайдера курса USD/RUB от ЦБ РФ.

Покрывают парсинг XML и refresh_rate_once против локального HTTP,
который отдаёт тот же XML, что и scripts/XML_daily.asp.
"""

from __future__ import annotations

from datetime import date

import pytest
from aiohttp import web

import core.billing.cbr_rate_provider as _provider
from core.billing.cbr_rate_provider import CbrRateError, _parse_usd_rate, fetch_usd_rub_rate
from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server

# --- Тестовые XML-ответы ---

_SAMPLE_XML = """\
<?xml version="1.0" encoding="windows-1251"?>
<ValCurs Date="01.05.2026" name="Foreign Currency Market">
<Valute ID="R01235">
    <NumCode>840</NumCode>
    <CharCode>USD</CharCode>
    <Nominal>1</Nominal>
    <Name>Доллар США</Name>
    <Value>74,8014</Value>
    <VunitRate>74,8014</VunitRate>
</Valute>
<Valute ID="R01239">
    <NumCode>978</NumCode>
    <CharCode>EUR</CharCode>
    <Nominal>1</Nominal>
    <Name>Евро</Name>
    <Value>88,6429</Value>
    <VunitRate>88,6429</VunitRate>
</Valute>
</ValCurs>"""

_SAMPLE_XML_NO_VUNIT = """\
<?xml version="1.0" encoding="windows-1251"?>
<ValCurs Date="01.05.2026" name="Foreign Currency Market">
<Valute ID="R01235">
    <NumCode>840</NumCode>
    <CharCode>USD</CharCode>
    <Nominal>2</Nominal>
    <Name>Доллар США</Name>
    <Value>149,6028</Value>
</Valute>
</ValCurs>"""

_SAMPLE_XML_NO_USD = """\
<?xml version="1.0" encoding="windows-1251"?>
<ValCurs Date="01.05.2026" name="Foreign Currency Market">
<Valute ID="R01239">
    <NumCode>978</NumCode>
    <CharCode>EUR</CharCode>
    <Nominal>1</Nominal>
    <Name>Евро</Name>
    <Value>88,6429</Value>
    <VunitRate>88,6429</VunitRate>
</Valute>
</ValCurs>"""


# --- Парсинг XML ---

def test_parse_vunit_rate_with_comma():
    """VunitRate с запятой парсится в правильный float."""
    rate, effective_date = _parse_usd_rate(_SAMPLE_XML)

    assert rate == pytest.approx(74.8014)
    assert effective_date.year == 2026
    assert effective_date.month == 5
    assert effective_date.day == 1


def test_parse_value_over_nominal():
    """Когда VunitRate отсутствует, курс вычисляется как Value/Nominal."""
    rate, _ = _parse_usd_rate(_SAMPLE_XML_NO_VUNIT)

    assert rate == pytest.approx(74.8014)


@pytest.mark.parametrize("value", ["0", "-3", "1.5", "NaN"])
def test_parse_rejects_invalid_nominal(value: str) -> None:
    xml = _SAMPLE_XML_NO_VUNIT.replace("<Nominal>2</Nominal>", f"<Nominal>{value}</Nominal>")
    with pytest.raises(CbrRateError, match="Nominal"):
        _ = _parse_usd_rate(xml)


def test_parse_raises_when_usd_absent():
    """Отсутствие USD в ответе ЦБ вызывает _CbrParseError."""
    with pytest.raises(CbrRateError, match="USD not found in CBR response"):
        _parse_usd_rate(_SAMPLE_XML_NO_USD)


def test_parse_raises_on_broken_xml():
    """Невалидный XML вызывает _CbrParseError."""
    with pytest.raises(CbrRateError, match="XML parse error"):
        _parse_usd_rate("<broken>")


def test_parse_raises_on_bad_date():
    """Неверный формат даты в атрибуте Date вызывает _CbrParseError."""
    xml = _SAMPLE_XML.replace('Date="01.05.2026"', 'Date="not-a-date"')
    with pytest.raises(CbrRateError, match="Invalid Date format"):
        _parse_usd_rate(xml)


def test_parse_raises_on_zero_rate():
    """Нулевой курс в VunitRate вызывает _CbrParseError."""
    xml = _SAMPLE_XML.replace(
        "<VunitRate>74,8014</VunitRate>",
        "<VunitRate>0</VunitRate>",
    )
    with pytest.raises(CbrRateError, match="USD rate from CBR is invalid"):
        _parse_usd_rate(xml)


def _cbr_app(status: int, body: str) -> web.Application:
    async def daily(_request: web.Request) -> web.Response:
        content_type = "application/xml" if status == 200 else "text/plain"
        return web.Response(status=status, text=body, content_type=content_type)

    app = web.Application()
    app.router.add_get("/scripts/XML_daily.asp", daily)
    return app


async def _refresh_from_local(
    monkeypatch: pytest.MonkeyPatch,
    *,
    status: int,
    body: str,
) -> tuple[float, date]:
    async with ephemeral_web_server(_cbr_app(status, body)) as base_url:
        monkeypatch.setattr(_provider, "_CBR_URL", f"{base_url}/scripts/XML_daily.asp")
        return await fetch_usd_rub_rate()


@pytest.mark.asyncio
async def test_fetch_usd_rub_rate_reads_xml(monkeypatch: pytest.MonkeyPatch) -> None:
    rate, effective_date = await _refresh_from_local(monkeypatch, status=200, body=_SAMPLE_XML)
    assert rate == pytest.approx(74.8014)
    assert effective_date.isoformat() == "2026-05-01"


@pytest.mark.asyncio
async def test_fetch_usd_rub_rate_raises_on_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(Exception):
        await _refresh_from_local(monkeypatch, status=503, body="Service Unavailable")


@pytest.mark.asyncio
async def test_fetch_usd_rub_rate_raises_when_usd_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(CbrRateError, match="USD not found"):
        await _refresh_from_local(monkeypatch, status=200, body=_SAMPLE_XML_NO_USD)
