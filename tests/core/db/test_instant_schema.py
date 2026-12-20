"""Публичный контракт времени проверяется на зарегистрированных маршрутах FastAPI."""

import re
import unittest

from fastapi.openapi.utils import get_openapi
from pydantic import AliasPath, BaseModel, Field, TypeAdapter, ValidationError

from apps.stock.api.catalog import router as stock
from core.api.calendar import router as calendar
from core.types import JsonObject
from core.utils.time import Instant, InstantText, UTCInput


class QueryParameter(BaseModel):
    name: str
    required: bool
    definition: JsonObject = Field(alias="schema")


class TimeContract(BaseModel):
    event: dict[str, JsonObject] = Field(
        validation_alias=AliasPath("components", "schemas", "CalendarUpsertRequest", "properties")
    )
    filters: list[QueryParameter] = Field(
        validation_alias=AliasPath("paths", "/valuation/layers", "get", "parameters")
    )


class TestInstantSchema(unittest.TestCase):
    def test_utc_in_calendar_body_and_optional_stock_query(self) -> None:
        spec = TimeContract.model_validate(
            get_openapi(title="Time", version="1", routes=[*calendar.routes, *stock.routes])
        )
        (query,) = (p for p in spec.filters if p.name == "date_from")
        self.assertFalse(query.required)
        options = TypeAdapter(list[JsonObject]).validate_python(query.definition["anyOf"])
        self.assertIn({"type": "null"}, options)
        (date_from,) = (item for item in options if item["type"] == "string")
        for field in (spec.event["start_at"], spec.event["end_at"], date_from):
            self.assertEqual(field["format"], "date-time")
            self.assertEqual(field["pattern"], TypeAdapter(UTCInput).json_schema()["pattern"])

    def test_runtime_and_schema_agree_on_offsets_and_precision(self) -> None:
        stamp = "2026-10-25T02:30:00"
        strings = TypeAdapter(str)
        for kind in (UTCInput, Instant, InstantText):
            adapter = TypeAdapter(kind)
            request = re.compile(strings.validate_python(adapter.json_schema()["pattern"]))
            response = re.compile(
                strings.validate_python(adapter.json_schema(mode="serialization")["pattern"])
            )
            for suffix in (
                "Z",
                "+00:00",
                "+05:45",
                "-00:30",
                "-09:00",
                "+23:59",
                "-23:59",
                "-00:00",
                "+24:00",
                "-00:60",
                "",
                ".123456Z",
                ".1234567Z",
            ):
                value = stamp + suffix
                with self.subTest(kind=kind, value=value):
                    valid = suffix in ("Z", "+00:00", ".123456Z") or (
                        kind is not UTCInput
                        and suffix in ("+05:45", "-00:30", "-09:00", "+23:59", "-23:59")
                    )
                    self.assertEqual(request.fullmatch(value) is not None, valid)
                    self.assertEqual(
                        response.fullmatch(value) is not None, suffix in ("Z", ".123456Z")
                    )
                    if not valid:
                        with self.assertRaises(ValidationError):
                            _ = adapter.validate_python(value)
                        continue
                    wire = strings.validate_json(adapter.dump_json(adapter.validate_python(value)))
                    self.assertRegex(wire, response)
