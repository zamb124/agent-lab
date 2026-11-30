"""Проводной контракт client-tools: парсинг батча, исход вызова и текст tool_result для LLM."""

from __future__ import annotations

import pytest
from a2a.types import Message, Part, Role

from core.a2a.client_tools import (
    CLIENT_TOOL_CANCELLED_CONTENT,
    CLIENT_TOOL_REJECTED_CONTENT,
    CLIENT_TOOL_RESULTS_MEDIA_TYPE,
    CLIENT_TOOL_SUPERSEDED_CONTENT,
    CLIENT_TOOL_USER_CANCELLED_CONTENT,
    ClientToolCallSpec,
    ClientToolOutcome,
    ClientToolResultItem,
    client_tool_result_content,
    client_tool_results_from_message,
)
from core.a2a.codec import value_from_json
from core.files.file_ref import FileRef
from core.types import JsonObject


def make_message(parts: list[Part]) -> Message:
    return Message(message_id="m-1", role=Role.ROLE_USER, parts=parts)


def data_part(data: JsonObject, media_type: str = CLIENT_TOOL_RESULTS_MEDIA_TYPE) -> Part:
    return Part(data=value_from_json(data), media_type=media_type)


def results_payload(*results: JsonObject) -> JsonObject:
    return {"results": [*results]}


def ok_result(index: int) -> JsonObject:
    return {"tool_call_id": f"call-{index}", "outcome": "ok", "output": f"out-{index}", "files": []}


def report_file() -> FileRef:
    return FileRef(
        file_id="f-1",
        original_name="report.pdf",
        content_type="application/pdf",
        url="/flows/api/v1/files/download/f-1",
        file_size=1024,
    )


class TestParserHappyPath:
    def test_single_result(self) -> None:
        results = client_tool_results_from_message(make_message([data_part(results_payload(ok_result(0)))]))
        assert results is not None
        assert [item.model_dump(mode="json") for item in results.results] == [
            {"tool_call_id": "call-0", "outcome": "ok", "output": "out-0", "files": []}
        ]

    def test_batch_results(self) -> None:
        payload = results_payload(ok_result(0), ok_result(1), ok_result(2))
        results = client_tool_results_from_message(make_message([data_part(payload)]))
        assert results is not None
        assert [item.tool_call_id for item in results.results] == ["call-0", "call-1", "call-2"]

    def test_files_parsed(self) -> None:
        result = ok_result(0)
        result["files"] = [report_file().to_json_object()]
        results = client_tool_results_from_message(make_message([data_part(results_payload(result))]))
        assert results is not None
        assert [ref.original_name for ref in results.results[0].files] == ["report.pdf"]

    def test_error_outcome_parsed(self) -> None:
        payload = results_payload(
            {"tool_call_id": "call-0", "outcome": "error", "output": "permission denied"}
        )
        results = client_tool_results_from_message(make_message([data_part(payload)]))
        assert results is not None
        assert (results.results[0].outcome, results.results[0].output) == (
            ClientToolOutcome.ERROR,
            "permission denied",
        )

    def test_non_matching_message_returns_none(self) -> None:
        assert client_tool_results_from_message(make_message([Part(text="hello")])) is None
        assert client_tool_results_from_message(make_message([])) is None

    def test_file_part_alongside_results_is_accepted(self) -> None:
        """Файловый Part не текст: батч результатов разбирается целиком."""
        msg = make_message([
            data_part(results_payload(ok_result(0))),
            Part(url="https://x/f", media_type="text/plain", filename="a.txt"),
        ])
        results = client_tool_results_from_message(msg)
        assert results is not None
        assert [item.tool_call_id for item in results.results] == ["call-0"]


class TestParserFailClosed:
    def test_wrong_media_type(self) -> None:
        msg = make_message([data_part(results_payload(ok_result(0)), media_type="application/json")])
        assert client_tool_results_from_message(msg) is None

    def test_duplicate_tool_call_id_rejected(self) -> None:
        duplicate = ok_result(1)
        duplicate["tool_call_id"] = "call-0"
        with pytest.raises(ValueError, match="(?i)duplicate"):
            _ = client_tool_results_from_message(
                make_message([data_part(results_payload(ok_result(0), duplicate))])
            )

    def test_text_part_combined_rejected(self) -> None:
        msg = make_message([data_part(results_payload(ok_result(0))), Part(text="extra")])
        with pytest.raises(ValueError, match="(?i)text"):
            _ = client_tool_results_from_message(msg)

    def test_two_data_parts_rejected(self) -> None:
        msg = make_message([
            data_part(results_payload(ok_result(0))),
            data_part(results_payload(ok_result(1))),
        ])
        with pytest.raises(ValueError, match="(?i)exactly one"):
            _ = client_tool_results_from_message(msg)

    def test_missing_tool_call_id_rejected(self) -> None:
        with pytest.raises(ValueError, match="tool_call_id"):
            _ = client_tool_results_from_message(
                make_message([data_part(results_payload({"outcome": "ok", "output": "x"}))])
            )

    def test_missing_outcome_rejected(self) -> None:
        with pytest.raises(ValueError, match="outcome"):
            _ = client_tool_results_from_message(
                make_message([data_part(results_payload({"tool_call_id": "c", "output": "x"}))])
            )

    def test_unknown_outcome_rejected(self) -> None:
        with pytest.raises(ValueError, match="outcome"):
            _ = client_tool_results_from_message(
                make_message(
                    [data_part(results_payload({"tool_call_id": "c", "outcome": "maybe"}))]
                )
            )

    def test_empty_results_rejected(self) -> None:
        with pytest.raises(ValueError, match="results"):
            _ = client_tool_results_from_message(make_message([data_part(results_payload())]))

    def test_output_must_be_string(self) -> None:
        with pytest.raises(ValueError, match="output"):
            _ = client_tool_results_from_message(
                make_message(
                    [data_part(results_payload({"tool_call_id": "c", "outcome": "ok", "output": 42}))]
                )
            )


class TestOutcomeShape:
    def test_ok_defaults_to_empty_output_and_no_files(self) -> None:
        item = ClientToolResultItem(tool_call_id="c", outcome=ClientToolOutcome.OK)
        assert (item.output, item.files) == ("", [])

    def test_error_requires_output(self) -> None:
        with pytest.raises(ValueError, match="error outcome requires output"):
            _ = ClientToolResultItem(tool_call_id="c", outcome=ClientToolOutcome.ERROR)

    @pytest.mark.parametrize("outcome", [ClientToolOutcome.REJECTED, ClientToolOutcome.CANCELLED])
    def test_rejected_and_cancelled_carry_no_output(self, outcome: ClientToolOutcome) -> None:
        with pytest.raises(ValueError, match="carries no output"):
            _ = ClientToolResultItem(tool_call_id="c", outcome=outcome, output="text from client")

    @pytest.mark.parametrize(
        "outcome",
        [ClientToolOutcome.ERROR, ClientToolOutcome.REJECTED, ClientToolOutcome.CANCELLED],
    )
    def test_files_require_ok(self, outcome: ClientToolOutcome) -> None:
        output = "boom" if outcome == ClientToolOutcome.ERROR else ""
        with pytest.raises(ValueError, match="files require ok outcome"):
            _ = ClientToolResultItem(
                tool_call_id="c", outcome=outcome, output=output, files=[report_file()]
            )


class TestOutcomeRendering:
    """Текст tool_result для LLM пишет только сервер — по исходу вызова."""

    @pytest.mark.parametrize(
        ("item", "content"),
        [
            (
                ClientToolResultItem(tool_call_id="c", outcome=ClientToolOutcome.OK, output="42 lines"),
                "42 lines",
            ),
            (
                ClientToolResultItem(tool_call_id="c", outcome=ClientToolOutcome.ERROR, output="no such file"),
                "[error] no such file",
            ),
            (
                ClientToolResultItem(tool_call_id="c", outcome=ClientToolOutcome.REJECTED),
                CLIENT_TOOL_REJECTED_CONTENT,
            ),
            (
                ClientToolResultItem(tool_call_id="c", outcome=ClientToolOutcome.CANCELLED),
                CLIENT_TOOL_CANCELLED_CONTENT,
            ),
        ],
    )
    def test_content_by_outcome(self, item: ClientToolResultItem, content: str) -> None:
        assert client_tool_result_content(item) == content

    def test_server_texts_are_distinct(self) -> None:
        texts = {
            CLIENT_TOOL_REJECTED_CONTENT,
            CLIENT_TOOL_CANCELLED_CONTENT,
            CLIENT_TOOL_USER_CANCELLED_CONTENT,
            CLIENT_TOOL_SUPERSEDED_CONTENT,
        }
        assert len(texts) == 4


class TestWireModels:
    def test_call_spec_roundtrip(self) -> None:
        spec = ClientToolCallSpec(tool_call_id="c1", name="local_read", arguments={"path": "a.txt"}, node_id="n1")
        dumped = spec.model_dump(mode="json")
        assert dumped == {
            "tool_call_id": "c1",
            "name": "local_read",
            "arguments": {"path": "a.txt"},
            "node_id": "n1",
        }
        assert ClientToolCallSpec.model_validate(dumped) == spec

    def test_media_type_format(self) -> None:
        assert CLIENT_TOOL_RESULTS_MEDIA_TYPE.startswith("application/vnd.platform.")
        assert CLIENT_TOOL_RESULTS_MEDIA_TYPE.endswith("+json")
