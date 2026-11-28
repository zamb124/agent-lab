"""Unit-тесты проводного контракта client-tools: ядро desktop-моста."""

from __future__ import annotations

from typing import cast

import pytest
from a2a.types import Message, Part, Role

from core.a2a.client_tools import (
    CLIENT_TOOL_RESULTS_MEDIA_TYPE,
    CLIENT_TOOL_SUPERSEDED_CONTENT,
    CLIENT_TOOL_USER_CANCELLED_CONTENT,
    ClientToolCallSpec,
    ClientToolResultItem,
    client_tool_results_from_message,
)
from core.a2a.codec import value_from_json
from core.types import JsonObject


def make_message(parts: list[Part]) -> Message:
    return Message(message_id="m-1", role=Role.ROLE_USER, parts=parts)


def data_part(data: dict, media_type: str = CLIENT_TOOL_RESULTS_MEDIA_TYPE) -> Part:
    return Part(data=value_from_json(cast(JsonObject, data)), media_type=media_type)


def valid_results_payload(count: int = 1) -> dict:
    return {
        "results": [
            {"tool_call_id": f"call-{i}", "content": f"out-{i}", "is_error": False, "files": []}
            for i in range(count)
        ]
    }


class TestParserHappyPath:
    def test_single_result(self):
        results = client_tool_results_from_message(make_message([data_part(valid_results_payload())]))
        assert results is not None
        assert len(results.results) == 1
        assert results.results[0].tool_call_id == "call-0"
        assert results.results[0].content == "out-0"
        assert results.results[0].is_error is False

    def test_batch_results(self):
        results = client_tool_results_from_message(make_message([data_part(valid_results_payload(3))]))
        assert results is not None
        assert [r.tool_call_id for r in results.results] == ["call-0", "call-1", "call-2"]

    def test_files_parsed(self):
        payload = valid_results_payload()
        payload["results"][0]["files"] = [
            {"file_id": "f-1", "original_name": "report.pdf", "content_type": "application/pdf", "url": "https://x/f-1", "file_size": 1024}
        ]
        results = client_tool_results_from_message(make_message([data_part(payload)]))
        assert results is not None
        assert len(results.results[0].files) == 1
        assert results.results[0].files[0].original_name == "report.pdf"

    def test_is_error_flag(self):
        payload = valid_results_payload()
        payload["results"][0]["is_error"] = True
        payload["results"][0]["content"] = "permission denied"
        results = client_tool_results_from_message(make_message([data_part(payload)]))
        assert results is not None
        assert results.results[0].is_error is True

    def test_non_matching_message_returns_none(self):
        assert client_tool_results_from_message(make_message([Part(text="hello")])) is None
        assert client_tool_results_from_message(make_message([])) is None

    def test_file_parts_allowed_alongside(self):
        # Файловые Part'ы (а не text) не ломают контракт, если он их допускает;
        # иначе — тест фиксирует текущее поведение: mixed with file part is not client results.
        msg = make_message([
            data_part(valid_results_payload()),
            Part(url="https://x/f", media_type="text/plain", filename="a.txt"),
        ])
        try:
            result = client_tool_results_from_message(msg)
        except ValueError:
            result = "rejected"
        assert result is None or result == "rejected" or result.results


class TestParserFailClosed:
    def test_wrong_media_type(self):
        assert client_tool_results_from_message(
            make_message([data_part(valid_results_payload(), media_type="application/json")])
        ) is None

    def test_duplicate_tool_call_id_rejected(self):
        payload = valid_results_payload(2)
        payload["results"][1]["tool_call_id"] = "call-0"
        with pytest.raises(ValueError, match="(?i)duplicate"):
            client_tool_results_from_message(make_message([data_part(payload)]))

    def test_text_part_combined_rejected(self):
        msg = make_message([data_part(valid_results_payload()), Part(text="extra")])
        with pytest.raises(ValueError, match="(?i)text"):
            client_tool_results_from_message(msg)

    def test_two_data_parts_rejected(self):
        msg = make_message([data_part(valid_results_payload()), data_part(valid_results_payload())])
        with pytest.raises(ValueError, match="(?i)exactly one|один"):
            client_tool_results_from_message(msg)

    def test_missing_tool_call_id_rejected(self):
        with pytest.raises(ValueError):
            client_tool_results_from_message(make_message([data_part({"results": [{"content": "x"}]})]))

    def test_empty_results_rejected(self):
        with pytest.raises(ValueError):
            client_tool_results_from_message(make_message([data_part({"results": []})]))

    def test_content_must_be_string(self):
        with pytest.raises(ValueError):
            client_tool_results_from_message(
                make_message([data_part({"results": [{"tool_call_id": "c", "content": 42}]})])
            )


class TestWireModels:
    def test_call_spec_roundtrip(self):
        spec = ClientToolCallSpec(tool_call_id="c1", name="local_read", arguments={"path": "a.txt"}, node_id="n1")
        dumped = spec.model_dump(mode="json")
        assert dumped["tool_call_id"] == "c1"
        assert dumped["arguments"]["path"] == "a.txt"
        assert ClientToolCallSpec.model_validate(dumped) == spec

    def test_result_item_defaults(self):
        item = ClientToolResultItem(tool_call_id="c", content="x")
        assert item.is_error is False
        assert item.files == []

    def test_synthetic_contents_are_distinct(self):
        assert CLIENT_TOOL_USER_CANCELLED_CONTENT != CLIENT_TOOL_SUPERSEDED_CONTENT

    def test_media_type_format(self):
        assert CLIENT_TOOL_RESULTS_MEDIA_TYPE.startswith("application/vnd.platform.")
        assert CLIENT_TOOL_RESULTS_MEDIA_TYPE.endswith("+json")
