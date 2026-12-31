"""
Integration тесты для API настроек.

Тесты БЕЗ моков - проверяем реальные HTTP запросы с реальной БД.
Проверяем управление настройками компании, безопасностью и интеграциями.
"""


import pytest
from httpx2 import AsyncClient, Response

from apps.frontend.di import FrontendDi
from core.llm_context.models import LLMContextRetrievalPatch
from core.models.identity_models import Company
from core.types import JsonObject, parse_json_object, require_json_array, require_json_object
from tests.fixtures.auth import AccountCompany, Principal, seed_principal


def _rows(value: object) -> list[JsonObject]:
    return [require_json_object(row) for row in require_json_array(value)]


def _catalog(body: JsonObject) -> dict[str, list[JsonObject]]:
    return {key: _rows(items) for key, items in require_json_object(body["catalog"]).items()}


def _detail(response: Response) -> str:
    detail = parse_json_object(response.content)["detail"]
    assert isinstance(detail, str)
    return detail


@pytest.mark.asyncio
class TestSettingsAPI:
    """Тесты для API настроек"""

    @pytest.mark.usefixtures("frontend_di")
    async def test_get_company_settings_success(
        self,
        frontend_client: AsyncClient,
        auth_headers: dict[str, str],
        unique_id: str,
    ):
        """Получение профиля компании и снимка AI-провайдеров (раздельные роутеры)."""
        from core.ai.models import AIModelRecord
        from core.ai.providers import AICapability

        openrouter_model_id = f"unit/openrouter-settings-{unique_id}"
        groq_model_id = f"unit-groq-settings-{unique_id}"
        vision_model_id = f"unit/vision-settings-{unique_id}"
        image_model_id = f"unit/image-settings-{unique_id}"
        embedding_model_id = f"unit/embedding-settings-{unique_id}"
        rerank_model_id = f"unit/rerank-settings-{unique_id}"
        _ = await AIModelRecord.set(
            AIModelRecord(
                model_id=openrouter_model_id, context_length=8192,
                provider="openrouter",
                capabilities=(
                    AICapability.LLM_CHAT,
                    AICapability.LLM_SUMMARIZE,
                    AICapability.LLM_FORMAT_MARKDOWN,
                    AICapability.LLM_CODEGEN,
                ),
            )
        )
        _ = await AIModelRecord.set(
            AIModelRecord(
                model_id=groq_model_id, context_length=4096,
                provider="groq",
                capabilities=(
                    AICapability.LLM_CHAT,
                    AICapability.LLM_SUMMARIZE,
                    AICapability.LLM_FORMAT_MARKDOWN,
                    AICapability.LLM_CODEGEN,
                ),
            )
        )
        _ = await AIModelRecord.set(
            AIModelRecord(
                model_id=vision_model_id,
                provider="openrouter",
                capabilities=(AICapability.LLM_VISION,),
                input_modalities=("text", "image"),
                output_modalities=("text",),
            )
        )
        _ = await AIModelRecord.set(
            AIModelRecord(
                model_id=image_model_id,
                provider="openrouter",
                capabilities=(AICapability.IMAGE_GEN,),
                input_modalities=("text",),
                output_modalities=("image",),
            )
        )
        _ = await AIModelRecord.set(
            AIModelRecord(
                model_id=embedding_model_id,
                provider="inference",
                capabilities=(AICapability.EMBEDDING,),
                input_modalities=("text",),
                output_modalities=("embeddings",),
                native_dimension=1024,
                storage_dimension=1024,
                metadata_status="verified",
            )
        )
        _ = await AIModelRecord.set(
            AIModelRecord(
                model_id=rerank_model_id,
                provider="openrouter",
                capabilities=(AICapability.RERANK,),
                input_modalities=("text",),
                output_modalities=("scores",),
            )
        )

        response = await frontend_client.get(
            "/frontend/api/settings/company",
            headers=auth_headers
        )

        assert response.status_code == 200
        data = parse_json_object(response.content)
        assert "company_id" in data
        assert "name" in data
        assert "monthly_budget" in data

        from uuid import uuid4

        from core.config import get_settings
        from core.models.inference_model import (
            InferenceCatalogEntry,
            InferenceModel,
            InferenceModelKind,
            inference_entry_params,
        )

        infra = get_settings().inference.infra
        tts_id, vad_id = f"tts-{unique_id}", f"vad-{unique_id}"
        published: list[InferenceModel] = []
        entries: tuple[tuple[InferenceModelKind, str, InferenceCatalogEntry], ...] = (
            ("tts", tts_id, infra.tts_models[0]), ("vad", vad_id, infra.vad_models[0]),
        )
        try:
            for kind, name, source in entries:
                published.append(await InferenceModel.objects.create(instance=InferenceModel(
                    model_id=str(uuid4()), kind=kind, api_model_id=name, hf_model_id=source.hf_model_id,
                    params=inference_entry_params(source), artifact_revision="test", generation=uuid4().hex,
                    status="ready", ready_until=InferenceModel.deadline(),
                )))
            ai = await frontend_client.get("/frontend/api/settings/ai-providers", headers=auth_headers)
        finally:
            for row in published:
                _ = await row.delete()
        assert ai.status_code == 200
        body = parse_json_object(ai.content)
        catalog = _catalog(body)
        caps = {item["capability"]: item for item in _rows(body["capabilities"])}
        assert caps["embedding"]["kind"] == "embedding"
        assert caps["rerank"]["kind"] == "rerank"
        summarize = caps["llm_summarize"]
        assert summarize["kind"] == "llm"
        assert "llm_summarize" in catalog
        assert "embedding" in catalog
        prov_items = catalog["llm_summarize"]
        from core.ai.providers import (
            LINNEX_LLM_PROVIDER,
            LINNEX_LLMS_DISPLAY_LABEL,
            PLATFORM_LLM_PROVIDER_ORDER,
        )

        provider_values = [item["value"] for item in prov_items]
        labels = {item["value"]: item["label"] for item in prov_items}
        assert labels["openai"] == "OpenAI" and labels["openrouter"] == "OpenRouter"
        assert provider_values[: len(PLATFORM_LLM_PROVIDER_ORDER)] == list(
            PLATFORM_LLM_PROVIDER_ORDER
        )
        linnex_item = next(
            item for item in prov_items if item["value"] == LINNEX_LLM_PROVIDER
        )
        assert linnex_item["kind"] == "virtual"
        assert linnex_item["label"] == LINNEX_LLMS_DISPLAY_LABEL
        pool = _rows(linnex_item["models"])
        assert (pool[0]["value"], pool[0]["label"], pool[0]["kind"]) == ("free", "Free", "free")
        expected_reason = None if any(not item.get("unavailable_reason") for item in pool[1:]) else "no_models"
        assert pool[0].get("unavailable_reason") == linnex_item.get("unavailable_reason") == expected_reason
        openrouter_item = next(item for item in prov_items if item["value"] == "openrouter")
        assert {"value": openrouter_model_id, "label": openrouter_model_id, "kind": "provider_model"} in _rows(openrouter_item["models"])
        assert {"value": vision_model_id, "label": vision_model_id, "kind": "provider_model"} not in _rows(openrouter_item["models"])
        groq_item = next(item for item in prov_items if item["value"] == "groq")
        assert {"value": groq_model_id, "label": groq_model_id, "kind": "provider_model"} in _rows(groq_item["models"])
        assert any(p.get("kind") == "platform" for p in prov_items)
        vision_providers = catalog["llm_vision"]
        vision_openrouter = next(item for item in vision_providers if item["value"] == "openrouter")
        assert {"value": vision_model_id, "label": vision_model_id, "kind": "provider_model"} in _rows(vision_openrouter["models"])
        assert {"value": openrouter_model_id, "label": openrouter_model_id, "kind": "provider_model"} not in _rows(vision_openrouter["models"])
        for task in ("image_gen", "image_edit"):
            assert all(item["value"] != "linnex_llm" for item in catalog[task])
        image_providers = catalog["image_gen"]
        image_openrouter = next(item for item in image_providers if item["value"] == "openrouter")
        assert {"value": image_model_id, "label": image_model_id, "kind": "provider_model"} in _rows(image_openrouter["models"])
        rerank_providers = catalog["rerank"]
        rerank_openrouter = next(item for item in rerank_providers if item["value"] == "openrouter")
        assert {"value": rerank_model_id, "label": rerank_model_id, "kind": "provider_model"} in _rows(rerank_openrouter["models"])
        embedding_providers = catalog["embedding"]
        embedding_provider_values = [item["value"] for item in embedding_providers]
        assert "inference" in embedding_provider_values
        embedding_inference = next(
            item for item in embedding_providers if item["value"] == "inference"
        )
        from core.platform_brand.resolver import resolve_brand

        brand = resolve_brand("linnex.io")
        assert embedding_inference["label"] == brand.models_product_name
        assert {
            "value": embedding_model_id,
            "label": embedding_model_id,
            "kind": "embedding_model",
            "native_dimension": 1024,
            "dimension": 1024,
            "mrl_output_dimension": None,
            "metadata_status": "verified",
            "source": "provider_catalog",
        } in _rows(embedding_inference["models"])
        voice_tts = catalog["voice_tts"]
        voice_tts_values = [item["value"] for item in voice_tts]
        assert "inference" in voice_tts_values
        assert "cloud_ru" in voice_tts_values
        linnex_voice_tts = next(item for item in voice_tts if item["value"] == "inference")
        assert linnex_voice_tts["label"] == brand.voice_product_name
        assert linnex_voice_tts["byok_allowed"] is False
        assert {
            "value": tts_id,
            "label": tts_id,
            "kind": "voice_model",
        } in _rows(linnex_voice_tts["models"])
        cloud_ru_tts = next(item for item in voice_tts if item["value"] == "cloud_ru")
        assert {
            "value": "openai/tts-1",
            "label": "openai/tts-1",
            "kind": "voice_model",
        } in _rows(cloud_ru_tts["models"])

        voice_vad = catalog["voice_vad"]
        assert [item["value"] for item in voice_vad] == ["inference"]
        linnex_voice_vad = voice_vad[0]
        assert linnex_voice_vad["label"] == brand.voice_product_name
        assert linnex_voice_vad["byok_allowed"] is False
        assert {
            "value": vad_id,
            "label": vad_id,
            "kind": "voice_model",
        } in _rows(linnex_voice_vad["models"])
        context = require_json_object(body["llm_context"])
        resolved = require_json_object(context["resolved"])
        assert context["configured"] is False
        assert context["config"] == {}
        assert resolved["profile"] == "off"
        assert resolved["mode"] == "off"
        assert require_json_object(resolved["retrieval"])["mode"] == "off"
        limit = require_json_object(resolved["budget"])["max_input_tokens"]
        assert isinstance(limit, int) and limit > 0
        assert "standard" in require_json_array(context["profiles"])
        assert "large" in require_json_array(context["budgets"])

    @pytest.mark.usefixtures("frontend_di")
    async def test_update_ai_provider_llm_context_default(
        self,
        frontend_client: AsyncClient,
        auth_principal: Principal,
    ):
        """Company default контекстного слоя сохраняется в реальной БД и снимается DELETE."""
        from core.ai.company_settings import CompanyAIProviders

        payload = {
            "compaction": "auto",
            "summary": {"model": "company", "keep_last_messages": 9, "max_calls": 5},
            "lock_summary_model": True,
            "flow_overrides": {"lara": {"summary": {"keep_last_messages": 0}, "rules": []}},
            "profile": "agent",
            "retrieval": {"mode": "hybrid", "top_k": 24, "rerank": True},
            "budget": "large",
            "cache": "provider_hints",
        }
        response = await frontend_client.put(
            "/frontend/api/settings/ai-providers/llm-context",
            headers=auth_principal.headers,
            json=payload,
        )

        assert response.status_code == 200
        assert parse_json_object(response.content)["success"] is True

        company = await Company.get(auth_principal.company_id)
        assert company is not None
        aip = CompanyAIProviders.from_metadata(company.metadata or {})
        assert aip.llm_context is not None
        assert aip.llm_context.profile == "agent"
        assert isinstance(aip.llm_context.retrieval, LLMContextRetrievalPatch)
        assert aip.llm_context.retrieval.top_k == 24

        snapshot = await frontend_client.get(
            "/frontend/api/settings/ai-providers",
            headers=auth_principal.headers,
        )
        assert snapshot.status_code == 200
        body = require_json_object(parse_json_object(snapshot.content)["llm_context"])
        config = require_json_object(body["config"])
        resolved = require_json_object(body["resolved"])
        assert body["configured"] is True
        assert config["profile"] == "agent"
        assert require_json_object(config["retrieval"])["rerank"] is True
        assert config["flow_overrides"] == payload["flow_overrides"]
        assert config["lock_summary_model"] is True
        assert require_json_object(resolved["summary"])["model"] == "company"
        assert "standard" in require_json_object(resolved["profile_options"])
        assert resolved["profile"] == "agent"
        assert require_json_object(resolved["retrieval"])["top_k"] == 24

        cleared = await frontend_client.delete(
            "/frontend/api/settings/ai-providers/llm-context",
            headers=auth_principal.headers,
        )
        assert cleared.status_code == 200
        company = await Company.get(auth_principal.company_id)
        assert company is not None
        aip = CompanyAIProviders.from_metadata(company.metadata or {})
        assert aip.llm_context is None

    async def test_update_ai_provider_llm_context_rejects_unknown_profile(
        self,
        frontend_client: AsyncClient,
        auth_headers: dict[str, str],
    ):
        """Company default валидируется против platform profiles сразу в Settings API."""
        response = await frontend_client.put(
            "/frontend/api/settings/ai-providers/llm-context",
            headers=auth_headers,
            json={"profile": "missing-profile"},
        )

        assert response.status_code == 400
        assert "missing-profile" in _detail(response)

    async def test_company_provider_keys_shared_rotated_and_unassigned(
        self, frontend_client: AsyncClient, auth_headers: dict[str, str], auth_principal: Principal, unique_id: str,
    ) -> None:
        url = "/frontend/api/settings/ai-providers"
        keys = f"{url}/connections"
        label = f"work-{unique_id}"
        create = {"company_id": auth_principal.company_id, "action": "save", "provider": "openrouter",
                  "label": label, "api_key": "test-initial-7788"}

        async def change(body: JsonObject, status: int = 400) -> None:
            result = await frontend_client.put(keys, headers=auth_headers, json=body)
            assert result.status_code == status
            assert "test-initial" not in result.text and "test-rotated" not in result.text

        async def snapshot() -> tuple[JsonObject, list[JsonObject]]:
            result = await frontend_client.get(url, headers=auth_headers)
            assert result.status_code == 200
            assert "test-initial" not in result.text and "test-rotated" not in result.text
            doc = parse_json_object(result.content)
            row = next(item for item in _rows(doc["connections"]) if item["label"] == label)
            return row, [cap for cap in _rows(doc["capabilities"]) if cap["connection_ref"] == row["ref"]]

        await change({**create, "company_id": "wrong-company"})
        await change({**create, "provider": "inference"})
        await change({**create, "base_url": "https://user@other.example/v1"})
        await change({**create, "base_url": "https://other.example/v1?key=invalid"})
        await change({**create, "api_key": " "})
        await change({**create}, 200)
        await change({**create, "label": label.upper()})
        saved, assigned = await snapshot()
        assert saved["key_masked"] and not assigned
        edit: JsonObject = {**create, "ref": saved["ref"], "expected": saved["version"], "api_key": "test-rotated-9999"}
        tasks = ["llm_chat", "llm_codegen"]
        binding: JsonObject = {"provider": "openrouter", "model": "test/chat", "connection_ref": saved["ref"]}
        try:
            for patch in ({"provider": "openai"}, {"base_url": "https://other.example"}, {"api_key": "another"},
                          {"connection_ref": "absent"}):
                result = await frontend_client.put(f"{url}/llm_chat", headers=auth_headers, json={**binding, **patch})
                assert result.status_code == 400
            for task in tasks:
                result = await frontend_client.put(f"{url}/{task}", headers=auth_headers, json=binding)
                assert result.status_code == 200, result.text
            await change({**edit, "action": "remove"})
            await change({**edit, "base_url": "https://new.example/v1"})
            await change(edit, 200)
            await change(edit)
            updated, assigned = await snapshot()
            assert updated["version"] != saved["version"]
            assert updated["key_masked"] != saved["key_masked"]
            assert sorted(cap["capability"] for cap in assigned if isinstance(cap["capability"], str)) == tasks
            assert all(cap["cost_origin"] == "company" and cap["key_masked"] == updated["key_masked"] for cap in assigned)
            result = await frontend_client.put(
                f"{url}/llm_chat", headers=auth_headers, json={**binding, "connection_ref": ""},
            )
            assert result.status_code == 200
            assert [cap["capability"] for cap in (await snapshot())[1]] == ["llm_codegen"]
        finally:
            for task in tasks:
                _ = await frontend_client.delete(f"{url}/{task}", headers=auth_headers)
            current, _ = await snapshot()
            await change({**edit, "action": "remove", "expected": current["version"]}, 200)
            await change(edit)

        await change({**create, "base_url": "https://team.example/v1/"}, 200)
        custom, _ = await snapshot()
        assert custom["base_url"] == "https://team.example/v1"
        await change({**edit, "ref": custom["ref"], "expected": custom["version"], "action": "remove"}, 200)

    async def test_ai_provider_edits_preserve_payer_only_for_same_connection(
        self, frontend_client: AsyncClient, auth_headers: dict[str, str],
    ) -> None:
        url = "/frontend/api/settings/ai-providers"
        task = f"{url}/llm_chat"
        initial = {"provider": "openrouter", "model": "test/chat"}
        created = await frontend_client.put(task, headers=auth_headers, json={**initial, "api_key": "fixture-sample"})
        assert created.status_code == 200
        try:
            for key in ({}, {"api_key": ""}):
                edited = await frontend_client.put(
                    task, headers=auth_headers, json={**initial, "model": "test/new", **key},
                )
                assert edited.status_code == 200
                snapshot = await frontend_client.get(url, headers=auth_headers)
                assert snapshot.status_code == 200
                assert "fixture-sample" not in snapshot.text
                entry = next(item for item in _rows(parse_json_object(snapshot.content)["capabilities"]) if item["capability"] == "llm_chat")
                assert entry["cost_origin"] == "company" and entry["key_masked"]
            moved = await frontend_client.put(
                task, headers=auth_headers, json={**initial, "base_url": "https://models.example/v1"},
            )
            assert moved.status_code == 400
            changed = await frontend_client.put(task, headers=auth_headers, json={**initial, "provider": "openai"})
            assert changed.status_code == 200
            snapshot = await frontend_client.get(url, headers=auth_headers)
            entry = next(item for item in _rows(parse_json_object(snapshot.content)["capabilities"]) if item["capability"] == "llm_chat")
            assert entry["cost_origin"] == "platform" and entry["key_masked"] is None
        finally:
            removed = await frontend_client.delete(task, headers=auth_headers)
            assert removed.status_code == 200

    async def test_custom_fallback_diagnostics_and_removal(
        self, frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str,
    ) -> None:
        url = "/frontend/api/settings/ai-providers"
        task = f"{url}/llm_chat"
        ids = [f"chat_{i}_{unique_id}" for i in range(2)]
        for provider in ids:
            created = await frontend_client.post(f"{url}/custom", headers=auth_headers, json={
                "id": provider, "label": provider, "base_url": "https://custom-ai.test/v1",
                "api_key": "internal-provider-key", "capabilities": ["llm_chat"],
                "model_by_capability": {"llm_chat": provider},
            })
            assert created.status_code == 200
        primary, reserve = ({"provider": f"custom:{item}", "model": item} for item in ids)
        try:
            managed = {"provider": "openrouter", "model": "managed"}
            for first, other in ((primary, managed), (managed, reserve), ({**managed, "model": "own", "api_key": "own-key"}, managed)):
                rejected = await frontend_client.put(
                    task, headers=auth_headers, json={**first, "fallback_models": [other]},
                )
                assert rejected.status_code == 400
                assert "same payer" in rejected.text and "own-key" not in rejected.text
            saved = await frontend_client.put(task, headers=auth_headers, json={**primary, "fallback_models": [reserve]})
            assert saved.status_code == 200
            result = await frontend_client.get(f"{url}/resolved", headers=auth_headers)
            assert result.status_code == 200
            chat = next(row for row in _rows(parse_json_object(result.content)["items"]) if row["capability"] == "llm_chat")
            assert chat["fallback_models"] == [reserve]
            assert "internal-provider-key" not in result.text
            assert "connection_id" not in result.text
            blocked = await frontend_client.delete(f"{url}/custom/{ids[1]}", headers=auth_headers)
            assert blocked.status_code == 400
            assert "custom_provider_in_use" in blocked.text and "llm_chat" in blocked.text
        finally:
            cleared = await frontend_client.delete(task, headers=auth_headers)
            assert cleared.status_code == 200
            for provider in ids:
                removed = await frontend_client.delete(f"{url}/custom/{provider}", headers=auth_headers)
                assert removed.status_code == 200

    async def test_settings_catalog_locks_primary_and_fallback(
        self, frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str,
    ) -> None:
        from core.ai.models import AIModelRecord
        from core.ai.providers import AICapability

        model = AIModelRecord(
            provider="openrouter", model_id=f"unit/locked-{unique_id}", availability_status="disabled", context_length=8192,
            capabilities=(AICapability.LLM_CHAT, AICapability.LLM_SUMMARIZE),
        )
        url = "/frontend/api/settings/ai-providers"
        choice = {"provider": model.provider, "model": model.model_id}
        try:
            _ = await AIModelRecord.set(model)
            snapshot = await frontend_client.get(url, headers=auth_headers)
            assert snapshot.status_code == 200
            for task in ("llm_chat", "llm_summarize"):
                provider = next(item for item in _catalog(parse_json_object(snapshot.content))[task] if item["value"] == model.provider)
                assert any(item["value"] == model.model_id and item["unavailable_reason"] == "disabled"
                           for item in _rows(provider["models"]))
            for payload in (choice, {**choice, "model": "active", "fallback_models": [choice]}):
                response = await frontend_client.put(url + "/llm_chat", headers=auth_headers, json=payload)
                assert response.status_code == 400
                assert model.ai_model_id in _detail(response)
        finally:
            _ = await AIModelRecord.delete_by_id(model.ai_model_id)

    async def test_free_choice_must_still_exist_when_saved(
        self, frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str,
    ) -> None:
        path = "/frontend/api/settings/ai-providers/llm_chat"
        missing = f"openrouter:unit/{unique_id}:free"
        choice = {"provider": "linnex_llm", "model": missing}
        for payload in (choice, {"provider": "openrouter", "model": "active", "fallback_models": [choice]}):
            response = await frontend_client.put(path, headers=auth_headers, json=payload)
            assert response.status_code == 400
            assert missing in _detail(response)
        incomplete = await frontend_client.put(path, headers=auth_headers, json={"provider": "linnex_llm"})
        assert incomplete.status_code == 400
        assert "Select Free or a specific model from the free pool." in _detail(incomplete)

    async def test_ai_provider_platform_llm_requires_explicit_model(
        self,
        frontend_client: AsyncClient,
        auth_headers: dict[str, str],
    ):
        """Обычный provider не принимает implicit auto: auto живёт только в Linnex LLMs."""
        response = await frontend_client.put(
            "/frontend/api/settings/ai-providers/llm_chat",
            headers=auth_headers,
            json={"provider": "openrouter"},
        )

        assert response.status_code == 400
        assert "model is required" in _detail(response)

    @pytest.mark.usefixtures("frontend_di")
    async def test_ai_provider_embedding_saves_catalog_model_with_dimension(
        self,
        frontend_client: AsyncClient,
        auth_principal: Principal,
    ):
        """Embedding override stores provider, model and storage dimension from the shared catalog."""
        from core.ai.company_settings import CompanyAIProviders
        from core.ai.models import AIModelRecord
        from core.ai.providers import AICapability
        model_id = "qwen/qwen3-embedding-0.6b"
        _ = await AIModelRecord.set(
            AIModelRecord(
                model_id=model_id,
                provider="inference",
                capabilities=(AICapability.EMBEDDING,),
                native_dimension=1024,
                storage_dimension=1024,
                metadata_status="verified",
            )
        )

        response = await frontend_client.put(
            "/frontend/api/settings/ai-providers/embedding",
            headers=auth_principal.headers,
            json={
                "provider": "inference",
                "model": model_id,
                "dimension": 1024,
            },
        )

        assert response.status_code == 200
        company = await Company.get(auth_principal.company_id)
        assert company is not None
        aip = CompanyAIProviders.from_metadata(company.metadata or {})
        assert aip.embedding is not None
        assert aip.embedding.provider == "inference"
        assert aip.embedding.model == model_id
        assert aip.embedding.dimension == 1024
        assert aip.embedding.mrl_output_dimension is None

    @pytest.mark.usefixtures("frontend_di")
    async def test_ai_provider_embedding_rejects_dimension_mismatch(
        self,
        frontend_client: AsyncClient,
        auth_headers: dict[str, str],
    ):
        """Embedding models cannot be saved with dimensions that differ from pgvector storage policy."""
        from core.ai.models import AIModelRecord
        from core.ai.providers import AICapability

        model_id = "qwen/qwen3-embedding-0.6b"
        _ = await AIModelRecord.set(
            AIModelRecord(
                model_id=model_id,
                provider="inference",
                capabilities=(AICapability.EMBEDDING,),
                native_dimension=1024,
                storage_dimension=1024,
                metadata_status="verified",
            )
        )
        response = await frontend_client.put(
            "/frontend/api/settings/ai-providers/embedding",
            headers=auth_headers,
            json={
                "provider": "inference",
                "model": model_id,
                "dimension": 768,
            },
        )

        assert response.status_code == 400
        assert "dimension=768" in _detail(response)

    @pytest.mark.usefixtures("frontend_di")
    async def test_ai_provider_rerank_saves_provider_model_override(
        self,
        frontend_client: AsyncClient,
        auth_principal: Principal,
    ):
        """Rerank override is a provider/model capability override, not a policy string."""
        from core.ai.company_settings import CompanyAIProviders
        from core.ai.models import AIModelRecord
        from core.ai.providers import AICapability
        model_id = "unit/rerank-model"
        _ = await AIModelRecord.set(
            AIModelRecord(
                model_id=model_id,
                provider="openrouter",
                capabilities=(AICapability.RERANK,),
                output_modalities=("scores",),
            )
        )

        response = await frontend_client.put(
            "/frontend/api/settings/ai-providers/rerank",
            headers=auth_principal.headers,
            json={
                "provider": "openrouter",
                "model": model_id,
            },
        )

        assert response.status_code == 200
        company = await Company.get(auth_principal.company_id)
        assert company is not None
        aip = CompanyAIProviders.from_metadata(company.metadata or {})
        assert aip.rerank is not None
        assert aip.rerank.provider == "openrouter"
        assert aip.rerank.model == model_id

    async def test_ai_provider_catalog_exposes_custom_provider_model_options(
        self,
        frontend_client: AsyncClient,
        auth_headers: dict[str, str],
        unique_id: str,
    ):
        """Custom provider model_by_capability is part of the same backend catalog payload."""
        provider_id = f"custom_{unique_id}"
        capabilities = {
            "llm_chat", "llm_vision", "llm_summarize", "llm_codegen", "llm_format_markdown",
            "embedding", "rerank", "image_gen", "image_edit", "voice_stt", "voice_tts",
        }
        models = {cap: f"{cap}-{unique_id}" for cap in sorted(capabilities)}

        created = await frontend_client.post(
            "/frontend/api/settings/ai-providers/custom",
            headers=auth_headers,
            json={
                "id": provider_id,
                "label": "Custom Chat",
                "base_url": "https://custom-ai.test/v1",
                "api_key": "test-key",
                "capabilities": sorted(capabilities),
                "rerank_path": "/rerank",
                "model_by_capability": models,
            },
        )
        assert created.status_code == 200

        snapshot = await frontend_client.get(
            "/frontend/api/settings/ai-providers",
            headers=auth_headers,
        )
        assert snapshot.status_code == 200
        body = parse_json_object(snapshot.content)
        catalog = _catalog(body)
        assert set(require_json_array(body["custom_capabilities"])) == capabilities
        assert "test-key" not in snapshot.text
        for capability, model_id in models.items():
            if capability in ("llm_summarize", "llm_format_markdown"):
                assert not any(row["value"] == f"custom:{provider_id}" for row in catalog[capability])
                response = await frontend_client.put(
                    f"/frontend/api/settings/ai-providers/{capability}", headers=auth_headers,
                    json={"provider": f"custom:{provider_id}", "model": model_id},
                )
                assert response.status_code == 400
                continue
            item = next(row for row in catalog[capability] if row["value"] == f"custom:{provider_id}")
            assert item["models"] == [
                {"value": model_id, "label": model_id, "kind": "custom_model"}
            ]
        for task in ("voice_stt", "voice_tts"):
            task_url = f"/frontend/api/settings/ai-providers/{task}"
            speech = {"provider": f"custom:{provider_id}", "model": models[task]}
            for changed in ({"base_url": "https://other.test/v1"}, {"api_key": "unexpected"}):
                invalid = await frontend_client.put(task_url, headers=auth_headers, json={**speech, **changed})
                assert invalid.status_code == 400
            updated = await frontend_client.put(task_url, headers=auth_headers, json=speech)
            assert updated.status_code == 200
            try:
                saved = await frontend_client.get("/frontend/api/settings/ai-providers", headers=auth_headers)
                entry = next(item for item in _rows(parse_json_object(saved.content)["capabilities"]) if item["capability"] == task)
                assert entry["provider"] == speech["provider"] and entry["model"] == models[task]
                assert entry["cost_origin"] == "company" and entry["key_masked"] is None
            finally:
                cleared = await frontend_client.delete(task_url, headers=auth_headers)
                assert cleared.status_code == 200
        vad = await frontend_client.put(
            "/frontend/api/settings/ai-providers/voice_vad", headers=auth_headers,
            json={"provider": f"custom:{provider_id}"},
        )
        assert vad.status_code == 400
        path = f"/frontend/api/settings/ai-providers/custom/{provider_id}"
        patches: list[JsonObject] = [
            {"base_url": "https://other.test/v1"},
            {"capabilities": ["embedding"]},
            {"model_by_capability": {"embedding": " "}},
            {"capabilities": ["voice_vad"], "model_by_capability": {}},
        ]
        for patch in patches:
            rejected = await frontend_client.patch(path, headers=auth_headers, json=patch)
            assert rejected.status_code in {400, 422}
        changed = await frontend_client.patch(path, headers=auth_headers, json={
            "base_url": "https://other.test/v1", "api_key": "replacement-key",
            "capabilities": ["embedding"], "model_by_capability": {}, "rerank_path": "",
        })
        assert changed.status_code == 200
        saved = await frontend_client.get("/frontend/api/settings/ai-providers", headers=auth_headers)
        connection = next(row for row in _rows(parse_json_object(saved.content)["custom_providers"]) if row["id"] == provider_id)
        assert connection["model_by_capability"] == {}
        assert connection["rerank_path"] is None
        assert "replacement-key" not in saved.text

    @pytest.mark.usefixtures("frontend_di")
    async def test_ai_providers_rejects_user_company_admin_role_when_company_members_stale(
        self,
        frontend_client: AsyncClient,
        unique_id: str,
    ):
        """Roster JWT admin без FGA dual-write → 403 (sole PDP = OpenFGA)."""
        from core.models.identity_models import Company, User
        from core.utils.tokens import get_token_service

        company_id = f"ai_roles_{unique_id}"
        user_id = f"ai_admin_{unique_id}"
        company = Company(
            company_id=company_id,
            name="AI Roles Company",
            owner_user_id="other_user",
        )
        user = User(
            user_id=user_id,
            name="AI Admin",
            groups=["user"],
            companies={company_id: ["admin"]},
            active_company_id=company_id,
        )
        _ = await Company.set(company)
        _ = await User.set(user)

        token = get_token_service().create_token(user_id, company_id=company_id)
        headers = {"Authorization": f"Bearer {token}"}

        snapshot = await frontend_client.get(
            "/frontend/api/settings/ai-providers",
            headers=headers,
        )
        assert snapshot.status_code == 403

        updated = await frontend_client.put(
            "/frontend/api/settings/ai-providers/llm-context",
            headers=headers,
            json={"profile": "standard"},
        )
        assert updated.status_code == 403

    async def test_get_company_settings_unauthorized(self, frontend_client: AsyncClient):
        """Попытка получить настройки без авторизации"""
        response = await frontend_client.get("/frontend/api/settings/company")

        assert response.status_code == 401

    @pytest.mark.usefixtures("frontend_di")
    async def test_update_company_settings_name(
        self,
        frontend_client: AsyncClient,
        auth_principal: Principal,
    ):
        """Обновление названия компании"""

        updated_name = "Updated Company Name"

        response = await frontend_client.patch(
            "/frontend/api/settings/company",
            headers=auth_principal.headers,
            json={"name": updated_name}
        )

        assert response.status_code == 200
        data = parse_json_object(response.content)
        assert data["success"] is True
        assert require_json_object(data["company"])["name"] == updated_name

        # Проверяем что изменение сохранилось в БД
        company = await Company.get(auth_principal.company_id)
        assert company is not None
        assert company.name == updated_name

    @pytest.mark.usefixtures("frontend_di")
    async def test_update_company_settings_monthly_budget(
        self,
        frontend_client: AsyncClient,
        auth_principal: Principal,
    ):
        """Обновление месячного лимита"""

        updated_budget = 5000.0

        response = await frontend_client.patch(
            "/frontend/api/settings/company",
            headers=auth_principal.headers,
            json={"monthly_budget": updated_budget}
        )

        assert response.status_code == 200
        data = parse_json_object(response.content)
        assert data["success"] is True
        assert require_json_object(data["company"])["monthly_budget"] == updated_budget

        # Проверяем БД
        company = await Company.get(auth_principal.company_id)
        assert company is not None
        assert company.monthly_budget == updated_budget

    async def test_update_company_settings_negative_budget(
        self,
        frontend_client: AsyncClient,
        auth_headers: dict[str, str],
    ):
        """Попытка установить отрицательный лимит"""
        response = await frontend_client.patch(
            "/frontend/api/settings/company",
            headers=auth_headers,
            json={"monthly_budget": -1000.0}
        )

        assert response.status_code == 400
        assert "cannot be negative" in _detail(response).lower()

    @pytest.mark.usefixtures("frontend_di")
    async def test_update_company_settings_metadata(
        self,
        frontend_client: AsyncClient,
        auth_principal: Principal,
    ):
        """Обновление метаданных компании"""

        metadata = {
            "custom_field": "value",
            "feature_flags": {"new_ui": True}
        }

        response = await frontend_client.patch(
            "/frontend/api/settings/company",
            headers=auth_principal.headers,
            json={"metadata": metadata}
        )

        assert response.status_code == 200
        data = parse_json_object(response.content)
        assert data["success"] is True

        # Проверяем БД
        company = await Company.get(auth_principal.company_id)
        assert company is not None
        assert "custom_field" in company.metadata
        assert company.metadata["custom_field"] == "value"

    async def test_update_company_settings_as_viewer_forbidden(
        self, frontend_client: AsyncClient, frontend_di: FrontendDi, unique_id: str,
    ) -> None:
        owner = await seed_principal(frontend_di, unique_id=unique_id)
        viewer = await seed_principal(
            frontend_di, unique_id=f"viewer-{unique_id}", company_id=owner.company_id, roles=["viewer"],
        )
        response = await frontend_client.patch(
            "/frontend/api/settings/company", headers=viewer.headers, json={"name": "New Name"},
        )
        assert response.status_code == 403

    async def test_settings_isolation_between_companies(
        self, frontend_client: AsyncClient, frontend_di: FrontendDi, unique_id: str,
    ) -> None:
        async def tenant(index: int, budget: float) -> Principal:
            account = AccountCompany(
                company_id=f"company{index}_{unique_id}", name=f"Company {index}",
                email_domain="test.local", subdomain=f"co{index}-{unique_id}",
            )
            owner = await account.provision(
                frontend_di, user_id=f"user{index}_{unique_id}", name=f"User {index}", roles=["owner"],
            )
            company = await Company.get(owner.company_id)
            assert company is not None
            company.monthly_budget = budget
            company.metadata = {**company.metadata, "feature": f"value{index}"}
            _ = await company.save(update_fields=["monthly_budget", "metadata"])
            return owner

        tenants = [(await tenant(index, budget), budget) for index, budget in enumerate((1000.0, 5000.0), 1)]
        for index, (owner, budget) in enumerate(tenants, 1):
            response = await frontend_client.get("/frontend/api/settings/company", headers=owner.headers)
            assert response.status_code == 200
            data = parse_json_object(response.content)
            assert data["company_id"] == owner.company_id
            assert data["name"] == f"Company {index}"
            assert data["subdomain"] == f"co{index}-{unique_id}"
            assert data["monthly_budget"] == budget
            assert require_json_object(data["metadata"])["feature"] == f"value{index}"

    @pytest.mark.usefixtures("frontend_di")
    async def test_update_all_settings_together(
        self,
        frontend_client: AsyncClient,
        auth_principal: Principal,
    ):
        """Обновление всех настроек одновременно"""

        response = await frontend_client.patch(
            "/frontend/api/settings/company",
            headers=auth_principal.headers,
            json={
                "name": "Fully Updated Company",
                "monthly_budget": 3000.0,
                "metadata": {"updated": True}
            }
        )

        assert response.status_code == 200
        data = parse_json_object(response.content)
        assert data["success"] is True

        # Проверяем БД
        company = await Company.get(auth_principal.company_id)
        assert company is not None
        assert company.name == "Fully Updated Company"
        assert company.monthly_budget == 3000.0
        assert "updated" in company.metadata
        assert company.metadata["updated"] is True
