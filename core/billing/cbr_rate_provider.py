"""Курс USD/RUB с ежедневного XML ЦБ. Чтение — последняя строка ExchangeRate."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import date, timedelta
from math import isfinite

from core.http.client import ProxyStrategy, request_with_strategy
from core.logging import get_logger
from core.models.exchange_rate import ExchangeRate
from core.utils.time import format_instant, utcnow

logger = get_logger(__name__)

_CBR_URL = "https://www.cbr.ru/scripts/XML_daily.asp"
_REQUEST_TIMEOUT = 10.0
_USD = "USD"
_RUB = "RUB"


class CbrRateError(Exception):
    """Ответ ЦБ не содержит пригодный курс USD."""


async def fetch_usd_rub_rate() -> tuple[float, date]:
    """Один запрос к ЦБ. Сеть, HTTP и разбор — ошибка вызывающему."""
    response = await request_with_strategy(
        "GET",
        _CBR_URL,
        strategy=ProxyStrategy.DIRECT_ONLY,
        timeout=_REQUEST_TIMEOUT,
    )
    _ = response.raise_for_status()
    return _parse_usd_rate(response.text)


async def require_usd_to_rub_rate(*, max_age: timedelta) -> ExchangeRate:
    """Последний курс USD/RUB. Нет строки или съём старше max_age — ValueError."""
    row = await ExchangeRate.latest_for_pair_by_fetched_at_desc(_USD, _RUB)
    return validate_usd_to_rub_rate(row, max_age=max_age)


def validate_usd_to_rub_rate(row: ExchangeRate | None, *, max_age: timedelta) -> ExchangeRate:
    if max_age.total_seconds() <= 0:
        raise ValueError("max_age must be positive")
    if row is None:
        raise ValueError("USD/RUB exchange rate is not loaded")
    if row.fetched_at.tzinfo is None:
        raise ValueError("exchange rate fetched_at must be timezone-aware")
    age = utcnow() - row.fetched_at
    if age < timedelta(0) or age > max_age:
        raise ValueError(
            f"USD/RUB exchange rate is stale: fetched_at={format_instant(row.fetched_at)} max_age={max_age}"
        )
    if not isfinite(row.rate) or row.rate <= 0:
        raise ValueError("Invalid stored USD/RUB exchange rate")
    return row


async def store_usd_rub_rate() -> ExchangeRate:
    """Снимает курс ЦБ и пишет новую строку."""
    rate, effective_on = await fetch_usd_rub_rate()
    stored = await ExchangeRate.record(
        base_currency=_USD,
        quote_currency=_RUB,
        rate=rate,
        effective_on=effective_on,
    )
    logger.info(
        "billing.cbr_rate.updated",
        rate=stored.rate,
        effective_on=stored.effective_on.isoformat(),
        rate_id=stored.rate_id,
    )
    return stored


def _parse_usd_rate(xml_text: str) -> tuple[float, date]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise CbrRateError(f"XML parse error: {exc}") from exc

    date_str = root.get("Date", "")
    try:
        effective_date = date(
            int(date_str[6:10]),
            int(date_str[3:5]),
            int(date_str[0:2]),
        )
    except (ValueError, IndexError) as exc:
        raise CbrRateError(f"Invalid Date format in CBR response: {date_str!r}") from exc

    for valute in root.findall("Valute"):
        char_code = valute.findtext("CharCode", "")
        if char_code != _USD:
            continue

        vunit_rate_text = valute.findtext("VunitRate", "")
        if not vunit_rate_text:
            value_text = valute.findtext("Value", "")
            nominal_text = valute.findtext("Nominal", "1")
            if not value_text:
                raise CbrRateError("Neither VunitRate nor Value for USD in CBR response")
            try:
                nominal = int(nominal_text)
                if nominal <= 0:
                    raise ValueError("Nominal must be positive")
                rate = float(value_text.replace(",", ".")) / nominal
            except ValueError as exc:
                raise CbrRateError(f"Failed to parse USD Value/Nominal: {exc}") from exc
        else:
            try:
                rate = float(vunit_rate_text.replace(",", "."))
            except ValueError as exc:
                raise CbrRateError(f"Failed to parse USD VunitRate: {exc}") from exc

        if not isfinite(rate) or rate <= 0:
            raise CbrRateError(f"USD rate from CBR is invalid: {rate}")

        return rate, effective_date

    raise CbrRateError("USD not found in CBR response")
