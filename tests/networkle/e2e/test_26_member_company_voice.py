"""
Тесты системных типов member/company/namespace, флага is_voice_target и person entity.

Покрывает:
- Наличие и флаги системных типов member, company, namespace
- CRUD флага is_voice_target через API entity types
- Валидация голоса: только типы с is_voice_target=True допустимы
- Кастомный тип с is_voice_target=True как голос заметки
- person-entity/self возвращает member
- Namespace template roundtrip для is_voice_target
"""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from tests.networkle.e2e._json_helpers import http_json, object_list, object_str


def _find_outgoing(
    rels: list[dict[str, object]],
    *,
    source_id: str,
    rel_type: str,
) -> dict[str, object] | None:
    for rel in rels:
        if rel.get("source_entity_id") == source_id and rel.get("relationship_type") == rel_type:
            return rel
    return None


async def _list_all_entity_types(
    networkle_client: AsyncClient,
    headers: dict[str, str],
) -> dict[str, dict[str, object]]:
    page_limit = 200
    offset = 0
    by_id: dict[str, dict[str, object]] = {}
    while True:
        resp = await networkle_client.get(
            "/networkle/api/v1/entity-types",
            headers=headers,
            params={"limit": page_limit, "offset": offset, "namespace": "default"},
        )
        assert resp.status_code == 200
        payload = http_json(resp)
        items = object_list(payload.get("items"))
        for item in items:
            type_id = object_str(item.get("type_id"), field="type_id")
            by_id[type_id] = item
        if len(items) < page_limit:
            return by_id
        offset += page_limit


@pytest.mark.timeout(120)
class TestSystemTypesFlags:
    """Флаги is_voice_target, extractable, is_context_anchor на системных типах."""

    @pytest.mark.asyncio
    async def test_system_types_include_member_company_namespace(
        self, networkle_client: AsyncClient, auth_headers_system: dict[str, str]
    ) -> None:
        types_by_id = await _list_all_entity_types(networkle_client, auth_headers_system)

        for type_id in ("member", "company", "namespace"):
            assert type_id in types_by_id, f"Системный тип {type_id!r} отсутствует"
            t = types_by_id[type_id]
            assert t["is_system"] is True
            assert t["extractable"] is False
            assert t["is_context_anchor"] is False
            assert t["namespace"] == "default"

    @pytest.mark.asyncio
    async def test_member_and_contact_are_voice_targets(
        self, networkle_client: AsyncClient, auth_headers_system: dict[str, str]
    ) -> None:
        types_by_id = await _list_all_entity_types(networkle_client, auth_headers_system)
        assert types_by_id["member"]["is_voice_target"] is True
        assert types_by_id["contact"]["is_voice_target"] is True

    @pytest.mark.asyncio
    async def test_non_voice_types_have_flag_false(
        self, networkle_client: AsyncClient, auth_headers_system: dict[str, str]
    ) -> None:
        types_by_id = await _list_all_entity_types(networkle_client, auth_headers_system)
        for type_id in ("note", "task", "namespace", "company"):
            assert types_by_id[type_id]["is_voice_target"] is False, (
                f"Тип {type_id!r} не должен быть голосом"
            )


@pytest.mark.timeout(120)
class TestVoiceTargetAPI:
    """CRUD флага is_voice_target через API entity types."""

    @pytest.mark.asyncio
    async def test_create_entity_type_with_voice_target_flag(
        self, networkle_client: AsyncClient, auth_headers_system: dict[str, str], unique_id: str
    ) -> None:
        type_id = f"vt_create_{unique_id}"
        resp = await networkle_client.post(
            "/networkle/api/v1/entity-types",
            json={
                "type_id": type_id,
                "name": "Тип-голос",
                "namespace": "default",
                "is_voice_target": True,
            },
            headers=auth_headers_system,
        )
        assert resp.status_code == 200
        body = http_json(resp)
        assert body["is_voice_target"] is True

        get_resp = await networkle_client.get(
            f"/networkle/api/v1/entity-types/{type_id}",
            headers=auth_headers_system,
            params={"namespace": "default"},
        )
        assert get_resp.status_code == 200
        assert http_json(get_resp)["is_voice_target"] is True

    @pytest.mark.asyncio
    async def test_update_entity_type_voice_target_flag(
        self, networkle_client: AsyncClient, auth_headers_system: dict[str, str], unique_id: str
    ) -> None:
        type_id = f"vt_upd_{unique_id}"
        _ = await networkle_client.post(
            "/networkle/api/v1/entity-types",
            json={
                "type_id": type_id,
                "name": "Тип без голоса",
                "namespace": "default",
                "is_voice_target": False,
            },
            headers=auth_headers_system,
        )

        upd_resp = await networkle_client.put(
            f"/networkle/api/v1/entity-types/{type_id}",
            params={"namespace": "default"},
            json={"is_voice_target": True},
            headers=auth_headers_system,
        )
        assert upd_resp.status_code == 200
        assert http_json(upd_resp)["is_voice_target"] is True

        get_resp = await networkle_client.get(
            f"/networkle/api/v1/entity-types/{type_id}",
            headers=auth_headers_system,
            params={"namespace": "default"},
        )
        assert http_json(get_resp)["is_voice_target"] is True

    @pytest.mark.asyncio
    async def test_voice_entity_must_have_voice_target_flag(
        self, networkle_client: AsyncClient, auth_headers_system: dict[str, str], unique_id: str
    ) -> None:
        """Тип без is_voice_target=True не может быть голосом заметки."""
        type_id = f"novt_{unique_id}"
        _ = await networkle_client.post(
            "/networkle/api/v1/entity-types",
            json={
                "type_id": type_id,
                "name": "Не голос",
                "namespace": "default",
                "is_voice_target": False,
            },
            headers=auth_headers_system,
        )

        ent_resp = await networkle_client.post(
            "/networkle/api/v1/entities",
            json={
                "entity_type": type_id,
                "name": f"Сущность {unique_id}",
                "namespace": "default",
            },
            headers=auth_headers_system,
        )
        assert ent_resp.status_code == 200
        ent_id = object_str(http_json(ent_resp).get("entity_id"), field="entity_id")

        note_resp = await networkle_client.post(
            "/networkle/api/v1/entities",
            json={
                "entity_type": "note",
                "name": f"Заметка {unique_id}",
                "namespace": "default",
                "voice_entity_id": ent_id,
            },
            headers=auth_headers_system,
        )
        assert note_resp.status_code == 400

    @pytest.mark.asyncio
    async def test_custom_voice_target_type_accepted(
        self, networkle_client: AsyncClient, auth_headers_system: dict[str, str], unique_id: str
    ) -> None:
        """Кастомный тип с is_voice_target=True допустим как голос заметки."""
        type_id = f"custom_vt_{unique_id}"
        _ = await networkle_client.post(
            "/networkle/api/v1/entity-types",
            json={
                "type_id": type_id,
                "name": "Кастомный голос",
                "namespace": "default",
                "is_voice_target": True,
            },
            headers=auth_headers_system,
        )

        voice_resp = await networkle_client.post(
            "/networkle/api/v1/entities",
            json={
                "entity_type": type_id,
                "name": f"Голос {unique_id}",
                "namespace": "default",
            },
            headers=auth_headers_system,
        )
        assert voice_resp.status_code == 200
        voice_id = object_str(http_json(voice_resp).get("entity_id"), field="entity_id")

        note_resp = await networkle_client.post(
            "/networkle/api/v1/entities",
            json={
                "entity_type": "note",
                "name": f"Заметка {unique_id}",
                "namespace": "default",
                "voice_entity_id": voice_id,
            },
            headers=auth_headers_system,
        )
        assert note_resp.status_code == 200
        note_id = object_str(http_json(note_resp).get("entity_id"), field="entity_id")

        rel_resp = await networkle_client.get(
            f"/networkle/api/v1/entities/{note_id}/relationships",
            headers=auth_headers_system,
        )
        assert rel_resp.status_code == 200
        rels = object_list(http_json(rel_resp).get("relationships"))
        v = _find_outgoing(rels, source_id=note_id, rel_type="note_voice")
        assert v is not None
        assert v["target_entity_id"] == voice_id


@pytest.mark.timeout(120)
class TestPersonEntityMember:
    """person-entity/self возвращает member."""

    @pytest.mark.asyncio
    async def test_person_entity_self_returns_member(
        self, networkle_client: AsyncClient, auth_headers_system: dict[str, str], unique_id: str
    ) -> None:
        _ = await networkle_client.put(
            "/networkle/api/auth/me",
            json={
                "first_name": "Тестимя",
                "last_name": f"Тестфам{unique_id}",
            },
            headers=auth_headers_system,
        )
        resp = await networkle_client.get(
            "/networkle/api/v1/entities/person-entity/self",
            headers=auth_headers_system,
        )
        assert resp.status_code == 200
        body = http_json(resp)
        assert body["entity_type"] == "member"
        assert "entity_id" in body
        assert body["namespace"] == "default"

    @pytest.mark.asyncio
    async def test_member_voice_on_note(
        self, networkle_client: AsyncClient, auth_headers_system: dict[str, str], unique_id: str
    ) -> None:
        """member-сущность платформенного юзера может быть голосом заметки."""
        _ = await networkle_client.put(
            "/networkle/api/auth/me",
            json={
                "first_name": "Автор",
                "last_name": f"Голос{unique_id}",
            },
            headers=auth_headers_system,
        )
        person_resp = await networkle_client.get(
            "/networkle/api/v1/entities/person-entity/self",
            headers=auth_headers_system,
        )
        assert person_resp.status_code == 200
        member_id = object_str(http_json(person_resp).get("entity_id"), field="entity_id")

        note_resp = await networkle_client.post(
            "/networkle/api/v1/entities",
            json={
                "entity_type": "note",
                "name": f"Заметка от member {unique_id}",
                "namespace": "default",
                "voice_entity_id": member_id,
            },
            headers=auth_headers_system,
        )
        assert note_resp.status_code == 200
        note_id = object_str(http_json(note_resp).get("entity_id"), field="entity_id")

        rel_resp = await networkle_client.get(
            f"/networkle/api/v1/entities/{note_id}/relationships",
            headers=auth_headers_system,
        )
        assert rel_resp.status_code == 200
        rels = object_list(http_json(rel_resp).get("relationships"))
        v = _find_outgoing(rels, source_id=note_id, rel_type="note_voice")
        assert v is not None
        assert v["target_entity_id"] == member_id


@pytest.mark.timeout(120)
class TestNamespaceTemplateVoiceTarget:
    """Namespace template roundtrip для is_voice_target."""

    @pytest.mark.asyncio
    async def test_namespace_template_type_voice_target_roundtrip(
        self, networkle_client: AsyncClient, auth_headers_system: dict[str, str], unique_id: str
    ) -> None:
        template_id = f"tmpl_vt_{unique_id}"
        r = await networkle_client.post(
            "/networkle/api/v1/namespaces/templates",
            json={
                "template_id": template_id,
                "name": f"Tpl VT {unique_id}",
            },
            headers=auth_headers_system,
        )
        assert r.status_code == 201

        type_id = f"speaker_{unique_id}"
        r = await networkle_client.post(
            f"/networkle/api/v1/namespaces/templates/{template_id}/types",
            json={
                "type_id": type_id,
                "name": "Спикер",
                "required_fields": {},
                "optional_fields": {},
                "namespace_ids": [],
                "is_voice_target": True,
            },
            headers=auth_headers_system,
        )
        assert r.status_code == 201
        assert http_json(r)["is_voice_target"] is True

        details_resp = await networkle_client.get(
            f"/networkle/api/v1/namespaces/templates/{template_id}",
            headers=auth_headers_system,
        )
        assert details_resp.status_code == 200
        details = http_json(details_resp)
        template_types = object_list(details.get("types"))
        speaker_type: dict[str, object] | None = None
        for template_type in template_types:
            if object_str(template_type.get("type_id"), field="type_id") == type_id:
                speaker_type = template_type
                break
        assert speaker_type is not None
        assert speaker_type["is_voice_target"] is True

    @pytest.mark.asyncio
    async def test_namespace_from_template_materializes_voice_target(
        self, networkle_client: AsyncClient, auth_headers_system: dict[str, str], unique_id: str
    ) -> None:
        """Тип с is_voice_target=True из шаблона материализуется в EntityType."""
        template_id = f"tmpl_mat_vt_{unique_id}"
        _ = await networkle_client.post(
            "/networkle/api/v1/namespaces/templates",
            json={"template_id": template_id, "name": f"Mat {unique_id}"},
            headers=auth_headers_system,
        )

        type_id = f"narrator_{unique_id}"
        _ = await networkle_client.post(
            f"/networkle/api/v1/namespaces/templates/{template_id}/types",
            json={
                "type_id": type_id,
                "name": "Рассказчик",
                "required_fields": {},
                "optional_fields": {},
                "namespace_ids": [],
                "is_voice_target": True,
            },
            headers=auth_headers_system,
        )

        ns_name = f"ns_mat_vt_{unique_id}"
        r = await networkle_client.post(
            "/networkle/api/v1/namespaces",
            json={
                "name": ns_name,
                "description": "voice target materialization",
                "template_id": template_id,
            },
            headers=auth_headers_system,
        )
        assert r.status_code == 201

        et_resp = await networkle_client.get(
            f"/networkle/api/v1/entity-types/{type_id}",
            headers=auth_headers_system,
            params={"namespace": ns_name},
        )
        assert et_resp.status_code == 200
        assert http_json(et_resp)["is_voice_target"] is True
