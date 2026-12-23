"""BotHub families describe groups. Only a leaf declares its own modalities and limits."""

from typing import override

from core.ai.adapters.openai_compatible import OpenAICompatibleModelCatalogAdapter
from core.ai.models import AIModelRecord
from core.ai.platform_config import AiPlatformConfig
from core.ai.providers import AICapability
from core.types import JsonObject, JsonValue, require_json_object


def _disabled(item: JsonObject) -> bool:
    return (
        item.get("disabled", False) is not False
        or item.get("disabledApi", False) is not False
        or item.get("deletedAt") is not None
    )


class BotHubModelCatalogAdapter(OpenAICompatibleModelCatalogAdapter):
    def __init__(self, settings: AiPlatformConfig) -> None:
        super().__init__("bothub", settings)

    @override
    def _extract_provider_model_records(self, payload: JsonValue) -> list[AIModelRecord]:
        if not isinstance(payload, list):
            raise ValueError("bothub: expected an array of model families")
        records: dict[str, AIModelRecord] = {}
        for raw in payload:
            family = require_json_object(raw, "bothub.family")
            if _disabled(family):
                continue
            children = family.get("children", [])
            if not isinstance(children, list):
                raise ValueError("bothub: children must be an array")
            for entry in children or [family]:
                item = require_json_object(entry, "bothub.model")
                if _disabled(item):
                    continue
                record = self._leaf(item)
                if record is None:
                    continue
                if record.model_id in records:
                    raise ValueError("bothub: duplicate model ID")
                records[record.model_id] = record
        return list(records.values())

    def _leaf(self, item: JsonObject) -> AIModelRecord | None:
        features = set(self._json_string_tuple(item.get("features")))
        inputs: set[str] = set()
        outputs: set[str] = set()
        roles: set[AICapability] = set()
        if "TEXT_TO_TEXT" in features:
            inputs.add("text")
            outputs.add("text")
            if "IMAGE_TO_TEXT" in features:
                inputs.add("image")
            if features.intersection({"FILE_TO_TEXT", "DOCUMENT_TO_TEXT", "NATIVE_DOCUMENT_TO_TEXT"}):
                inputs.add("file")
            roles.update(self._chat_capabilities(vision="image" in inputs))
        for feature, source, target, role in (
            ("TEXT_TO_IMAGE", "text", "image", AICapability.IMAGE_GEN),
            ("IMAGE_TO_IMAGE", "image", "image", AICapability.IMAGE_EDIT),
            ("EMBEDDING", "text", "embedding", AICapability.EMBEDDING),
            ("RERANKER", "text", "scores", AICapability.RERANK),
            ("AUDIO_TO_TEXT", "audio", "text", AICapability.VOICE_STT),
            ("TEXT_TO_AUDIO", "text", "audio", AICapability.VOICE_TTS),
        ):
            if feature in features and not (role == AICapability.IMAGE_GEN and "IMAGE_REQUIRED" in features):
                inputs.add(source)
                outputs.add(target)
                roles.add(role)
        if not roles:
            return None
        params = item.get("apiParams")
        if params is None:
            params = []
        if not isinstance(params, list):
            raise ValueError("bothub: apiParams must be an array")
        codes = {code for p in params if (code := self._json_str(require_json_object(p, "bothub.parameter").get("code")))}
        if "TOOLS" in features:
            codes.add("tools")
        normalized: JsonObject = {
            **item, "supported_parameters": [*sorted(codes)],
            "context_length": item.get("contextLength"), "dimensions": item.get("vectorDimensions"),
        }
        return self._record_from_model_item(
            normalized, provider=self.provider, forced_capabilities=tuple(role for role in AICapability if role in roles),
            forced_input_modalities=tuple(sorted(inputs)), forced_output_modalities=tuple(sorted(outputs)),
        )
