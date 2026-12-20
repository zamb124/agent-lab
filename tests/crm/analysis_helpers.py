"""Scoped MockLLM responses for note analysis and its background summary tasks."""

import json


def note_analysis_responses(title: str, contact: str) -> list[dict[str, str]]:
    body = {
        "note": {
            "entity_type": "note", "name": title, "description": "Переговоры с клиентом.",
            "attributes": {}, "confidence": 0.9,
        },
        "entities": [{
            "entity_type": "contact", "name": contact, "description": "Участник встречи",
            "attributes": {}, "confidence": 0.85,
        }],
        "relationships": [],
        "metadata": {"dates_mentioned": [], "places_mentioned": [], "key_topics": []},
        "attachment_summaries": [],
    }
    return [{"type": "text", "content": json.dumps(body, ensure_ascii=False)} for _ in range(6)]
