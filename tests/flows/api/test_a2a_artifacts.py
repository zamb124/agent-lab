"""
Тесты на артефакты в A2A API.
"""

import pytest

from core.types import parse_json_response_or_none
from tests.flows._a2a_v1 import A2A_HEADERS


class TestExtractJsonFromResponse:
    """Тесты функции извлечения JSON из ответа."""

    def test_extract_from_markdown_block(self):
        """JSON в markdown блоке."""
        text = '```json\n{"key": "value"}\n```'
        result = parse_json_response_or_none(text)
        assert result == {"key": "value"}

    def test_extract_from_markdown_with_text_before(self):
        """JSON в markdown блоке с текстом до."""
        text = 'Some text before\n```json\n{"key": "value"}\n```'
        result = parse_json_response_or_none(text)
        assert result == {"key": "value"}

    def test_extract_direct_json_object(self):
        """Прямой JSON объект."""
        text = '{"key": "value"}'
        result = parse_json_response_or_none(text)
        assert result == {"key": "value"}

    def test_extract_direct_json_array(self):
        """Прямой JSON массив."""
        text = '[{"a": 1}, {"b": 2}]'
        result = parse_json_response_or_none(text)
        assert result == [{"a": 1}, {"b": 2}]

    def test_no_json_returns_none(self):
        """Текст без JSON возвращает None."""
        text = "Just some plain text without JSON"
        result = parse_json_response_or_none(text)
        assert result is None

    def test_empty_text_returns_none(self):
        """Пустой текст возвращает None."""
        result = parse_json_response_or_none("")
        assert result is None

    def test_invalid_json_returns_none(self):
        """Невалидный JSON возвращает None."""
        text = '{"key": value}'  # без кавычек у value
        result = parse_json_response_or_none(text)
        assert result is None


@pytest.mark.asyncio
class TestA2AArtifacts:
    """Тесты артефактов в A2A ответе."""

    async def test_message_send_returns_artifact_for_json(self, client, mock_llm_with_queue, sync_tools, unique_id: str):
        """SendMessage возвращает artifact когда ответ содержит JSON."""
        # Мок ответ с JSON
        json_response = '```json\n{"document_type": "other", "fields": {}}\n```'
        mock_llm_with_queue([{"type": "text", "content": json_response}])

        response = await client.post(
            "/flows/api/v1/example_react",
            headers=A2A_HEADERS,
            json={
                "jsonrpc": "2.0",
                "id": unique_id,
                "method": "SendMessage",
                "params": {
                    "message": {
                        "messageId": unique_id,
                        "role": "ROLE_USER",
                        "parts": [{"text": "Проанализируй документ"}],
                    }
                },
            },
        )

        assert response.status_code == 200
        data = response.json()

        assert "result" in data
        result = data["result"]["task"]

        # Снимок state всегда присутствует; поток LLM — `response`; извлечённый JSON — `artifact`.
        assert "artifacts" in result
        assert result["artifacts"] is not None
        assert len(result["artifacts"]) > 0

        artifact_by_name = {
            artifact["name"]: artifact for artifact in result["artifacts"] if "name" in artifact
        }
        assert "state" in artifact_by_name
        assert "response" in artifact_by_name
        assert "artifact" in artifact_by_name
        json_artifact = artifact_by_name["artifact"]
        assert "parts" in json_artifact
        assert len(json_artifact["parts"]) > 0

        part = json_artifact["parts"][0]
        assert "data" in part
        assert "content" in part["data"] or "res" in part["data"]

        # taskId должен быть в user message
        assert result["history"][0].get("taskId") is not None

    async def test_message_send_no_artifact_for_plain_text(self, client, mock_llm_with_queue, sync_tools, unique_id: str):
        """Plain text: state и response присутствуют, извлечённого JSON-артефакта нет."""
        # Мок ответ без JSON
        mock_llm_with_queue([{"type": "text", "content": "Просто текстовый ответ без JSON"}])

        response = await client.post(
            "/flows/api/v1/example_react",
            headers=A2A_HEADERS,
            json={
                "jsonrpc": "2.0",
                "id": unique_id,
                "method": "SendMessage",
                "params": {
                    "message": {
                        "messageId": unique_id,
                        "role": "ROLE_USER",
                        "parts": [{"text": "Привет"}],
                    }
                },
            },
        )

        assert response.status_code == 200
        data = response.json()

        assert "result" in data
        result = data["result"]["task"]

        artifacts = result.get("artifacts") or []
        artifact_by_name = {
            artifact["name"]: artifact for artifact in artifacts if "name" in artifact
        }
        assert "state" in artifact_by_name
        assert "response" in artifact_by_name
        assert "artifact" not in artifact_by_name

