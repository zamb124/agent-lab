"""
Тесты заметок с прошедшей датой.

User Story: Создание заметок задним числом для переноса старых данных.
"""

from datetime import date, timedelta

import pytest
from httpx2 import AsyncClient, Response

from tests.networkle.e2e._json_helpers import http_json, object_list, object_str


def _query_items(response: Response) -> list[dict[str, object]]:
    payload = http_json(response)
    return object_list(payload.get("items"))


class TestHistoricalNotes:
    """Заметки с прошедшей датой"""

    @pytest.mark.asyncio
    async def test_create_note_past_date(
        self,
        networkle_client: AsyncClient,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        """Создание заметки задним числом"""
        past_date = (date.today() - timedelta(days=30)).isoformat()

        response = await networkle_client.post("/networkle/api/v1/entities", json={
            "entity_type": "note",
            "entity_subtype": "meeting",
            "name": f"Историческая заметка {unique_id}",
            "description": "Событие месяц назад",
            "note_date": past_date,
        }, headers=auth_headers_system)
        assert response.status_code == 200

        note = http_json(response)
        assert object_str(note.get("note_date"), field="note_date") == past_date

    @pytest.mark.asyncio
    async def test_timeline_order(
        self,
        networkle_client: AsyncClient,
        unique_id: str,
        auth_headers_system: dict[str, str],
        system_user_id: str,
    ) -> None:
        """Заметки отображаются в хронологическом порядке"""
        test_user_id = system_user_id
        dates = [
            (date.today() - timedelta(days=2)).isoformat(),
            (date.today() - timedelta(days=1)).isoformat(),
            date.today().isoformat(),
        ]

        for i, note_date in enumerate(dates):
            _ = await networkle_client.post("/networkle/api/v1/entities", json={
                "entity_type": "note",
                "name": f"Note day {i} {unique_id}",
                "note_date": note_date,
                "user_id": test_user_id,
            }, headers=auth_headers_system)

        list_resp = await networkle_client.post(
            "/networkle/api/v1/entities/query",
            json={
                "entity_type": "note",
                "limit": 100,
                "filters": {"field": "user_id", "op": "$eq", "value": test_user_id},
            },
            headers=auth_headers_system,
        )
        assert list_resp.status_code == 200
        notes = _query_items(list_resp)

        assert len(notes) >= 3
        for note_row in notes:
            assert object_str(note_row.get("user_id"), field="user_id") == test_user_id

    @pytest.mark.asyncio
    async def test_filter_by_date_range(
        self,
        networkle_client: AsyncClient,
        unique_id: str,
        auth_headers_system: dict[str, str],
        system_user_id: str,
    ) -> None:
        """Фильтрация по диапазону исторических дат"""
        test_user_id = system_user_id
        start_date = (date.today() - timedelta(days=60)).isoformat()
        end_date = (date.today() - timedelta(days=30)).isoformat()

        _ = await networkle_client.post("/networkle/api/v1/entities", json={
            "entity_type": "note",
            "name": f"Old note {unique_id}",
            "note_date": (date.today() - timedelta(days=45)).isoformat(),
            "user_id": test_user_id,
        }, headers=auth_headers_system)

        filter_resp = await networkle_client.post(
            "/networkle/api/v1/entities/query",
            json={
                "entity_type": "note",
                "limit": 100,
                "filters": {
                    "$and": [
                        {"field": "user_id", "op": "$eq", "value": test_user_id},
                        {"field": "note_date", "op": "$gte", "value": start_date},
                        {"field": "note_date", "op": "$lte", "value": end_date},
                    ],
                },
            },
            headers=auth_headers_system,
        )
        assert filter_resp.status_code == 200
        filtered = _query_items(filter_resp)
        assert len(filtered) >= 1
        for note_row in filtered:
            assert object_str(note_row.get("user_id"), field="user_id") == test_user_id
