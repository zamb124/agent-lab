"""Реестр ИПС. Устойчивый номер акта отделён от адреса конкретного текста."""

import hashlib
import re
from datetime import date, datetime

from bs4 import BeautifulSoup
from pydantic import BaseModel, Field

from core.clients.pravo import PravoClientError
from core.types import JsonObject
from core.utils.time import CalendarDay


class PravoRecord(BaseModel):
    baseid: str = Field(pattern=r"^[a-z0-9]{10}$")
    nd: str = Field(pattern=r"^[0-9]{1,32}$")
    hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    state: str | None = None
    name: str | None = None
    description: str | None = None
    adoption: str = Field(min_length=1)
    docdate: str

    @property
    def issued(self) -> date:
        return datetime.strptime(self.docdate, "%d.%m.%Y").date()

    @property
    def active(self) -> bool:
        return self.state in {"Действует с изменениями", "Действует без изменений"}

    @property
    def key(self) -> str:
        return f"{self.baseid}-{self.nd}"


def catalog_records(result: JsonObject, base: str, page: int) -> list[PravoRecord]:
    if result == {"wording": {"sort": ["-date", "-number", "rank", "type"]}} and page > 1:
        return []
    docs = result.get("docs")
    if (
        not isinstance(docs, list)
        or result.get("page") != page
        or type(result.get("pageSize")) is not int
        or result.get("pageSize") != len(docs)
        or not 1 <= len(docs) <= 200
        or result.get("wording") != {"sort": ["-date", "-number", "rank", "type"]}
    ):
        raise PravoClientError("Unexpected legislation page")
    records = [PravoRecord.model_validate(item) for item in docs]
    if any(row.baseid != base for row in records) or len({row.key for row in records}) != len(
        records
    ):
        raise PravoClientError("Unexpected source or duplicate document")
    return records


def extract_edition(raw: bytes, identity: str, issued: date, today: date) -> tuple[date, str, str]:
    """Читаем только сводный текст с реквизитами документа. Дату нормы из него не выводим."""
    if not raw.rstrip().endswith(b"</html>") or b"<body" not in raw:
        raise PravoClientError("Missing or incomplete legislation text")
    soup = BeautifulSoup(raw.decode("utf-8"), "html.parser")
    title = " ".join(soup.title.get_text().split()) if soup.title else ""
    match = re.fullmatch(
        re.escape(" ".join(identity.split())) + r" от (\d{2}\.\d{2}\.\d{4})", title
    )
    if not match:
        raise PravoClientError("Unexpected act identity")
    edition = datetime.strptime(match.group(1), "%d.%m.%Y").date()
    if not issued <= edition <= today:
        raise PravoClientError("Edition outside the supported period")
    paragraphs: list[str] = []
    for paragraph in soup.find_all("p"):
        for exponent in paragraph.select("span.W9"):
            _ = exponent.insert_before(".")
        content = " ".join(paragraph.get_text().split())
        if content:
            paragraphs.append(content)
    if len(paragraphs) < 2:
        raise PravoClientError("No readable legislation paragraphs")
    text = "\n".join(paragraphs)
    return edition, hashlib.sha256(raw[raw.index(b"<body") :]).hexdigest(), text


class RegisterCard(BaseModel):
    number: str = Field(pattern=r"^[0-9]{1,32}$")
    title: str
    issued: CalendarDay
    state: str
    summary: str


def register_cards(raw: bytes, page: int) -> list[RegisterCard]:
    """Встроенный список интегрированного банка. Смещение подтверждается номерами строк."""
    if not raw.rstrip().endswith(b"</html>"):
        raise PravoClientError("Missing register page")
    soup = BeautifulSoup(raw.decode("cp1251"), "html.parser")
    cards: list[RegisterCard] = []
    for index, table in enumerate(soup.select("table.list_elem"), 1):
        position = table.select_one(".l_top div.bold")
        heading = table.select_one(".l_link a[href]")
        status = table.select_one(".l_top .tiny_italic_bold")
        summary = table.select_one("span.bold")
        if (
            not heading
            or not position
            or position.get_text(strip=True) != str((page - 1) * 20 + index)
        ):
            raise PravoClientError("Invalid register page offset")
        title = " ".join(heading.get_text().split())
        number = re.search(r"[?&]nd=([0-9]+)(?:&|$)", str(heading["href"]))
        issued = re.search(r"\bот (\d{2}\.\d{2}\.\d{4})", title)
        if not number or not issued:
            raise PravoClientError("Missing register identity")
        cards.append(
            RegisterCard(
                number=number.group(1),
                title=title,
                issued=datetime.strptime(issued.group(1), "%d.%m.%Y").date(),
                summary=" ".join(summary.get_text().split()) if summary else "",
                state=" ".join(status.get_text().split()) if status else "Статус неизвестен",
            )
        )
    if not 1 <= len(cards) <= 20 or len({row.number for row in cards}) != len(cards):
        raise PravoClientError("Missing or duplicate register entries")
    return cards


def register_text(raw: bytes, summary: str) -> str:
    if not raw.rstrip().endswith(b"</html>"):
        raise PravoClientError("Truncated register text")
    soup = BeautifulSoup(raw.decode("cp1251"), "html.parser")
    if not soup.title or not summary or " ".join(soup.title.get_text().split()) != summary:
        raise PravoClientError("Unexpected register text")
    text = "\n".join(
        " ".join(row.get_text().split()) for row in soup.find_all("p") if row.get_text(strip=True)
    )
    if not text:
        raise PravoClientError("Missing register text")
    return text
