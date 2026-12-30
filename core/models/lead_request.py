"""Заявка с публичного лендинга. Таблица ``lead_requests`` в ``platform_shared``."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index, execute_raw

from core.models.platform_model import PlatformModel, instant_field
from core.pagination import CursorPage, decode_cursor, encode_cursor
from core.types import JsonValue, SqlParameterValue, parse_json_object, require_json_object

_HEADCOUNT_RANGES = frozenset({"1_49", "50_199", "200_499", "500_plus"})
_PAGE_MAX_LIMIT = 200


class LeadRequest(PlatformModel):
    """Одна заявка. ``cursor_page_by_created_at_desc`` — лента для компании system."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    lead_request_id: str = DbField(db_pk=True, max_length=36)

    class Meta:
        is_table: bool = True
        table_name: str = "lead_requests"
        indexes: list[Index] = [Index(("created_at", "lead_request_id"))]

    contact_name: str = DbField(max_length=200)
    email: str | None = DbField(default=None, max_length=320)
    phone: str | None = DbField(default=None, max_length=64)
    organization_name: str | None = DbField(default=None, max_length=200)
    comment: str | None = DbField(default=None, max_length=4000)
    job_title: str | None = DbField(default=None, max_length=200)
    headcount_range: str = DbField(max_length=16)
    interested_products: list[str] = DbField(db_type="JSONB")
    utm_source: str | None = DbField(default=None, max_length=200)
    utm_medium: str | None = DbField(default=None, max_length=200)
    utm_campaign: str | None = DbField(default=None, max_length=200)
    utm_term: str | None = DbField(default=None, max_length=200)
    utm_content: str | None = DbField(default=None, max_length=200)
    referer_host: str | None = DbField(default=None, max_length=200)
    landing_path: str | None = DbField(default=None, max_length=500)
    created_at: datetime = instant_field(db_index=True)

    @classmethod
    async def create(
        cls,
        *,
        lead_request_id: str,
        contact_name: str,
        email: str | None,
        phone: str | None,
        organization_name: str | None,
        comment: str | None,
        job_title: str | None,
        headcount_range: str,
        interested_products: list[str],
        created_at: datetime,
        utm_source: str | None = None,
        utm_medium: str | None = None,
        utm_campaign: str | None = None,
        utm_term: str | None = None,
        utm_content: str | None = None,
        referer_host: str | None = None,
        landing_path: str | None = None,
    ) -> Self:
        if lead_request_id.strip() == "" or contact_name.strip() == "":
            raise ValueError("lead request id and contact name are required")
        if email is None and phone is None:
            raise ValueError("lead request requires email or phone")
        if headcount_range and headcount_range not in _HEADCOUNT_RANGES:
            raise ValueError(f"unknown headcount range {headcount_range}")
        if not interested_products:
            raise ValueError("lead request requires at least one product")
        row = cls(
            lead_request_id=lead_request_id,
            contact_name=contact_name,
            email=email,
            phone=phone,
            organization_name=organization_name,
            comment=comment,
            job_title=job_title,
            headcount_range=headcount_range,
            interested_products=interested_products,
            utm_source=utm_source,
            utm_medium=utm_medium,
            utm_campaign=utm_campaign,
            utm_term=utm_term,
            utm_content=utm_content,
            referer_host=referer_host,
            landing_path=landing_path,
            created_at=created_at,
        )
        _ = await cls.set(row)
        return row

    @classmethod
    async def cursor_page_by_created_at_desc(
        cls,
        *,
        limit: int,
        cursor: str | None,
    ) -> CursorPage[LeadRequest]:
        """Страница заявок, ORDER BY created_at DESC, lead_request_id DESC."""
        if limit < 1 or limit > _PAGE_MAX_LIMIT:
            raise ValueError(f"limit must be 1..{_PAGE_MAX_LIMIT}")
        params: list[SqlParameterValue] = []
        where = "TRUE"
        if cursor is not None:
            cursor_created_at, cursor_lead_request_id = decode_cursor(cursor)
            params.extend([cursor_created_at, cursor_lead_request_id])
            where = "(created_at, lead_request_id) < ($1::timestamptz, $2)"
        params.append(limit + 1)
        limit_param = f"${len(params)}"
        fetched = await execute_raw(
            "SELECT row_to_json(lead_requests) AS item FROM lead_requests WHERE "
            + where
            + f" ORDER BY created_at DESC, lead_request_id DESC LIMIT {limit_param}",
            params,
            using="shared",
        )
        parsed = [_lead_request_from_row(row) for row in fetched]
        has_more = len(parsed) > limit
        page = parsed[:limit]
        next_cursor = None
        if has_more and len(page) > 0:
            last = page[-1]
            next_cursor = encode_cursor(last.created_at, last.lead_request_id)
        return CursorPage[LeadRequest](items=page, next_cursor=next_cursor, has_more=has_more)


def _lead_request_from_row(row: JsonValue) -> LeadRequest:
    parsed = require_json_object(row, "lead_request")
    raw_item = parsed["item"]
    if isinstance(raw_item, str):
        payload = parse_json_object(raw_item, "lead_request")
    else:
        payload = require_json_object(raw_item, "lead_request")
    return LeadRequest.model_validate(payload)
