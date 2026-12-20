"""Чтение сводной редакции ИПС. Никакой реконструкции поправок по заголовкам."""

import asyncio
import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from bs4 import BeautifulSoup
from pydantic import Field

from core.clients.pravo import PravoClient, PravoClientError
from core.models import StrictBaseModel
from core.utils.time import CalendarDay

_ARTICLE = re.compile(r"Статья (\d+(?:\.\d+(?:-\d+)?)?)\.(?: (.*))?$")
_INTERNAL = re.compile(r"^hash=0{64}&gounitid=[a-z0-9_:~-]*_a(\d+(?::\d+(?:-\d+)?~)?)(?:_|$)")
_REPEALED = re.compile(r"^\(Статья (?:утратила силу|исключена)\b", re.I)


@dataclass
class CodeArticle:
    number: str
    title: str
    anchor: str
    paragraphs: list[str] = field(default_factory=list)
    references: set[str] = field(default_factory=set)

    @property
    def repealed(self) -> bool:
        return not self.title and bool(self.paragraphs and _REPEALED.match(self.paragraphs[0]))


@dataclass(frozen=True)
class CodeEdition:
    as_of: date
    digest: str
    url: str
    articles: list[CodeArticle]


class PravoCode(StrictBaseModel):
    name: str = Field(min_length=1)
    abbreviation: str = Field(min_length=1, max_length=32)
    identity: str = Field(min_length=1)
    document_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    edition: CalendarDay
    body_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    first_article: int = Field(default=1, ge=1)
    last_article: int = Field(ge=1)

    def parse(self, raw: bytes, url: str) -> CodeEdition:
        """Проверяем текст с заголовком отдельно от нестабильного CSS портала."""
        body = raw.find(b"<body")
        if body < 0 or not raw.rstrip().endswith(b"</html>"):
            raise PravoClientError("Truncated IPS document")
        digest = hashlib.sha256(raw[body:]).hexdigest()
        soup = BeautifulSoup(raw.decode("utf-8"), "html.parser")
        title = soup.title.get_text(strip=True) if soup.title else ""
        match = re.fullmatch(re.escape(self.identity) + r" от (\d{2}\.\d{2}\.\d{4})", title)
        if not match:
            raise PravoClientError("Unexpected IPS act")
        as_of = datetime.strptime(match.group(1), "%d.%m.%Y").date()
        if as_of < self.edition or (as_of == self.edition and digest != self.body_sha256):
            raise PravoClientError("Unexpected IPS edition or content")
        if as_of != self.edition and not url.startswith("https://ips.pravo.gov.ru/"):
            raise PravoClientError("Unpinned IPS edition requires authenticated transport")
        articles: list[CodeArticle] = []
        current: CodeArticle | None = None
        numbers: set[str] = set()
        anchors: set[str] = set()
        signed = False
        headings = iter(self.name.casefold().split(". "))
        heading_part = next(headings)
        for paragraph in soup.find_all("p"):
            for exponent in paragraph.select("span.W9"):
                _ = exponent.insert_before(".")
            text = " ".join(paragraph.get_text().split())
            if not text:
                continue
            if not articles and text.casefold() == heading_part:
                heading_part = next(headings, "")
            if text.startswith("Президент Российской Федерации "):
                signed = True
                break
            if text.startswith(("Глава ", "ГЛАВА ", "Раздел ", "РАЗДЕЛ ", "ЧАСТЬ ")):
                current = None
                continue
            if text.startswith("Статья "):
                heading = _ARTICLE.fullmatch(text)
                anchor = str(paragraph.get("id", ""))
                if not heading or not re.fullmatch(r"p[0-9]+", anchor):
                    raise PravoClientError(f"Unrecognized IPS heading: {text[:80]}")
                number = heading.group(1)
                if number in numbers or anchor in anchors:
                    raise PravoClientError(f"Duplicate IPS article {number}")
                numbers.add(number)
                anchors.add(anchor)
                current = CodeArticle(number, heading.group(2) or "", anchor)
                articles.append(current)
            elif current is not None:
                current.paragraphs.append(text)
            if current is not None:
                for link in paragraph.find_all("a", href=True):
                    target = _INTERNAL.match(str(link["href"]))
                    if target:
                        current.references.add(target.group(1).replace(":", ".").rstrip("~"))
        if (
            heading_part
            or not signed
            or not articles
            or self.first_article > self.last_article
            or articles[0].number != str(self.first_article)
            or any(str(i) not in numbers for i in range(self.first_article, self.last_article + 1))
            or any(not row.paragraphs or (not row.title and not row.repealed) for row in articles)
        ):
            raise PravoClientError("Incomplete IPS article sequence")
        return CodeEdition(as_of, digest, url, articles)

    async def fetch(self, client: PravoClient) -> CodeEdition:
        hits = await client.search_catalog(
            keyword=f"{self.name} {self.identity.split()[-1]}", in_all_redactions=False
        )
        hashes = {hit.document_hash for hit in hits if hit.title.casefold() == self.name.casefold()}
        if len(hashes) != 1:
            raise PravoClientError("Missing or ambiguous current IPS edition")
        document_hash = hashes.pop()
        url = client.legislation_document_api_url(document_hash)
        if document_hash != self.document_hash:
            url = url.replace("http://", "https://", 1)
        raw = await client.read_code(url)
        if (
            url.startswith("http://")
            and hashlib.sha256(raw[raw.find(b"<body") :]).hexdigest() != self.body_sha256
        ):
            url = url.replace("http://", "https://", 1)
            raw = await client.read_code(url)
        return await asyncio.to_thread(self.parse, raw, url)
