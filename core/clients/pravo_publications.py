"""Официальное опубликование. Карточка публикации не определяет действие нормы."""

import hashlib
from datetime import date

from pydantic import BaseModel, Field

from core.clients.pravo import PravoClientError, pravo_request_headers
from core.http import get_httpx_client
from core.http.client import ProxyStrategy
from core.models import StrictBaseModel
from core.platform_brand.resolver import BrandResolver

_ORIGIN = "http://publication.pravo.gov.ru"
_PAGE_SIZE = 200
_MAX_PDF = 64 * 1024 * 1024


class PravoCard(BaseModel):
    """Значимые поля карточки. Дополнительные поля портала в банк не передаются."""

    identifier: str = Field(alias="id", min_length=1)
    eo_number: str = Field(alias="eoNumber", pattern=r"^[0-9]{16}$")
    # The portal encodes civil dates as midnight without a UTC offset.
    published: date = Field(alias="publishDateShort")
    issued: date = Field(alias="documentDate")
    number: str | None
    kind: str = Field(alias="documentTypeId", min_length=1)
    authority: str = Field(alias="signatoryAuthorityId", min_length=1)
    title: str = Field(alias="complexName", min_length=1)
    pages: int = Field(alias="pagesCount", ge=1)
    size: int = Field(alias="pdfFileLength", ge=1)

    @property
    def url(self) -> str:
        return f"{_ORIGIN}/document/{self.eo_number}"


class PravoSource(StrictBaseModel):
    card: PravoCard
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    def verify(self, actual: PravoCard, pdf: bytes) -> None:
        if (
            actual != self.card
            or len(pdf) != self.card.size
            or not pdf.startswith(b"%PDF-")
            or hashlib.sha256(pdf).hexdigest() != self.sha256
        ):
            raise PravoClientError(f"Source mismatch for {self.card.eo_number}")


class PravoPage(BaseModel):
    items: list[PravoCard]
    count: int = Field(alias="itemsTotalCount", ge=0, le=100_000)
    size: int = Field(alias="itemsPerPage")
    index: int = Field(alias="currentPage")
    pages: int = Field(alias="pagesTotalCount")

    def validate_page(self, day: date, index: int, total: int) -> None:
        if (
            self.index != index
            or self.count != total
            or self.size != _PAGE_SIZE
            or self.pages != (total + _PAGE_SIZE - 1) // _PAGE_SIZE
            or len(self.items) != min(_PAGE_SIZE, total - (index - 1) * _PAGE_SIZE)
            or any(card.published != day for card in self.items)
        ):
            raise PravoClientError(f"Inconsistent publication page {day}/{index}")


class PravoPublicationClient:
    def __init__(self, brand_resolver: BrandResolver) -> None:
        self._headers: dict[str, str] = pravo_request_headers(brand_resolver)

    async def _read(self, path: str, limit: int) -> bytes:
        data = bytearray()
        async with (
            get_httpx_client(
                timeout=90.0, strategy=ProxyStrategy.DIRECT_ONLY, follow_redirects=False
            ) as client,
            client.stream("GET", _ORIGIN + path, headers=self._headers) as response,
        ):
            _ = response.raise_for_status()
            async for chunk in response.aiter_bytes():
                if len(data) + len(chunk) > limit:
                    raise PravoClientError("Publication response exceeds expected size")
                data.extend(chunk)
        return bytes(data)

    async def verify(self, source: PravoSource) -> None:
        number = source.card.eo_number
        card = PravoCard.model_validate_json(
            await self._read(f"/api/Document?eoNumber={number}", 512 * 1024)
        )
        if card != source.card or card.size > _MAX_PDF:
            raise PravoClientError(f"Unexpected publication card {number}")
        pdf = await self._read(f"/file/pdf?eoNumber={number}", card.size)
        source.verify(card, pdf)

    async def _page(self, day: date, index: int) -> PravoPage:
        path = (
            f"/api/Documents?PeriodType=day&Date={day:%d.%m.%Y}"
            f"&PageSize={_PAGE_SIZE}&Index={index}&SortedBy=5"
        )
        return PravoPage.model_validate_json(await self._read(path, 8 * 1024 * 1024))

    async def list_day(self, day: date) -> list[PravoCard]:
        first = await self._page(day, 1)
        first.validate_page(day, 1, first.count)
        cards = list(first.items)
        for index in range(2, first.pages + 1):
            page = await self._page(day, index)
            page.validate_page(day, index, first.count)
            cards.extend(page.items)
        if (
            len({item.identifier for item in cards}) != first.count
            or len({item.eo_number for item in cards}) != first.count
            or (first.pages > 1 and await self._page(day, 1) != first)
        ):
            raise PravoClientError(f"Duplicate or changing publication list for {day}")
        return sorted(cards, key=lambda item: item.eo_number)
