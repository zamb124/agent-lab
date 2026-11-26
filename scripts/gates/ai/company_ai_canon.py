#!/usr/bin/env python3
"""
Канон AI provider/runtime слоя: модели и провайдеры только через ``core.ai``.

Запуск — ``make check-company-ai``.

Проверки:

1. AI-ключи ``company.metadata`` читает только ``core/ai/company_settings/**``.
2. Литералы платформенных провайдеров и vendor ``base_url`` — только в whitelist.
3. Транспорт ``core.clients.llm.runtime``, ``AIEmbeddingClient`` и ``AIRerankerHTTPClient`` создаются
   только в ``core/ai/**`` и ``core/clients/llm/**``; вызовы идут через ``core.ai.runtime``.
4. Резолвер модели — ``core.ai.resolver``/``core.ai.runtime``: импорт runtime-резолвера из
   ``core.ai.company_settings`` и конкретного резолвера из ``core.ai.resolver`` запрещён.
5. HTTP/discovery каталога провайдеров во flows запрещён.
6. ``llm.model_scoring`` в conf запрещён: мировые рейтинги — AA, overlay только в БД.
7. Настройки AI компании в UI без raw JSON fallback-редактора и псевдо-провайдера ``none``;
   внутреннее имя ``LitServe``/``provider_litserve`` не показывается как продуктовый provider.
8. Классификация ошибок провайдера — только ``core.ai.provider_error``: JS ``ERROR_CLASS``,
   i18n ``error_*`` и ``AIProviderErrorClass`` совпадают.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from scripts.gates.kit import REPO_ROOT

_FORBIDDEN_METADATA_KEYS: tuple[str, ...] = (
    "crm_summarize_provider",
    "ai_providers",
)


_VENDOR_URL_RE = re.compile(
    r"https?://(api\.openai\.com|openrouter\.ai|bothub\.chat|llm\.api\.cloud\.yandex\.net|"
    r"huggingface\.co|router\.huggingface\.co|api\.groq\.com|api\.cerebras\.ai|generativelanguage\.googleapis\.com|"
    r"models\.github\.ai|api\.deepinfra\.com|caila\.io|integrate\.api\.nvidia\.com|api\.mistral\.ai|"
    r"api\.z\.ai|api\.sambanova\.ai)"
)


_PROVIDER_LITERALS_RE = re.compile(
    r"['\"](openrouter|openai|bothub|yandex|provider_litserve|custom_openai_compatible|caila)['\"]"
)


_DIRECT_LLM_TRANSPORT_RUNTIME_IMPORT_RE = re.compile(
    r"^\s*(from\s+core\.clients\.llm\.runtime\s+import\b[^\n]*"
    r"create_llm_transport_client|import\s+core\.clients\.llm\.runtime\b)",
    re.MULTILINE,
)
_COMPANY_SETTINGS_RUNTIME_EXPORT_RE = re.compile(
    r"^\s*from\s+core\.ai\.company_settings\s+import\b[^\n]*"
    r"(resolve_llm_for_capability|resolve_embedding_for_company|resolve_rerank_for_company|"
    r"resolve_voice_for_company|resolve_custom_llm_provider_ref|ResolvedLLM|ResolvedEmbedding|"
    r"ResolvedRerank|ResolvedVoice)",
    re.MULTILINE,
)
_DIRECT_CORE_AI_CONCRETE_RESOLVER_RE = re.compile(
    r"^\s*from\s+core\.ai\.resolver\s+import\b[^\n]*(resolve_llm_for_capability|"
    r"resolve_embedding_for_company|resolve_rerank_for_company|resolve_voice_for_company|"
    r"resolve_custom_llm_provider_ref|ResolvedLLM|ResolvedEmbedding|ResolvedRerank|ResolvedVoice)",
    re.MULTILINE,
)
_DIRECT_EMBEDDING_TRANSPORT_CONSTRUCTOR_RE = re.compile(r"\bAIEmbeddingClient\s*\(")
_DIRECT_RERANK_TRANSPORT_CONSTRUCTOR_RE = re.compile(r"\bAIRerankerHTTPClient\s*\(")
_APP_MODEL_CATALOG_DISCOVERY_RE = re.compile(
    r"\b(request_with_strategy|httpx2|resolve_provider_openai_v1_base_url|"
    r"LLM_PROVIDER_DEFAULT_MODELS_URLS|GITHUB_MODELS_API_VERSION|"
    r"yandex_provider_http_headers|models_url|_fetch_provider_catalog_payload)\b"
    r"|https?://"
)
_RAW_FALLBACK_UI_RE = re.compile(
    r"(fallback_models[\s\S]{0,800}type=\"object\"|"
    r"type=\"object\"[\s\S]{0,800}fallback_models|"
    r"fallback_models expects JSON array|"
    r"Fallback policy \(JSON array\)|"
    r"fallback_models_label[^\n]+JSON array)"
)
_PSEUDO_NONE_PROVIDER_UI_RE = re.compile(r"\b(_NONE_PROVIDER|_isNoneProvider)\b")
_FORBIDDEN_LINNEX_MODELS_UI_LEAK_RE = re.compile(
    r"LitServe|Silero \(litserve\)|provider_litserve\.infra|"
    r"provider_litserve/(models|model_retry)|frontend/dashboard_litserve_models_count|"
    r"\b(LitserveModelsPage|LitserveApp|LitserveSidebar|dashboardLitserveModelsCountOp)\b|"
    r"Неизвестная litserve|Local LitServe|Реестр моделей LitServe|LitServe model registry"
)


METADATA_KEY_RE = re.compile(
    r"company\.metadata\.get\(\s*['\"]("
    + "|".join(re.escape(k) for k in _FORBIDDEN_METADATA_KEYS)
    + r")['\"]"
)


PROVIDER_WHITELIST_PATHS = (
    "core/ai/",
    "core/clients/llm/",
    "core/ai/adapters/",
    "core/customers/",
    "core/clients/voice_resolver.py",
    "core/clients/voice_resolver/",
    "core/clients/stt_client.py",
    "core/clients/tts_client.py",
    "core/clients/speech_override.py",
    "core/clients/speech_provider_catalog.py",
    "core/clients/tts_pronunciation/",
    "core/app/server.py",
    "core/config/",
    "core/ai/company_settings/",
    "core/billing/default_settlement_rules.py",
    "core/integrations/models.py",
    "core/middleware/dev_inter_service_proxy.py",
    "core/models/calendar_models.py",
    "core/models/identity_models/",
    "core/models/voice_providers_catalog.py",
    "core/types.py",
    "core/rag/embedding_runtime.py",
    "core/rag/post_retrieval_rerank.py",
    "core/rag/providers/agentset_provider.py",
    "core/rag/providers/pgvector_provider.py",
    "core/text_transforms/",
    "apps/flows/bundles/",
    "apps/flows/src/runtime/llm_byok.py",
    "apps/flows/src/runtime/nodes.py",
    "apps/flows/src/runtime/runners/llm_runner.py",
    "apps/flows/src/resources/wrappers/llm_resource.py",
    "apps/flows/src/models/node_config.py",
    "apps/flows/src/models/resource.py",
    "apps/flows/tools/misc/sandbox_codegen.py",
    "apps/frontend/realtime/ai_providers_operations.py",
    "apps/frontend/seo/",
    "apps/frontend/services/service_health.py",
    "apps/voice/api/company_voice_providers.py",
    "apps/voice/api/voice_providers_catalog_helpers.py",
    "apps/frontend/models.py",
    "apps/crm/tasks/note_markdown_tasks.py",
    "apps/provider_litserve/",
    "migrations/",
    "scripts/",
    "tests/",
    "conf.json",
)


AI_TRANSPORT_CONSTRUCTOR_WHITELIST_PATHS = (
    "core/ai/",
    "core/ai/runtime.py",
    "tests/core/ai/",
)


VENDOR_URL_WHITELIST_PATHS = (
    "core/ai/adapters/",
    "core/ai/providers/",
    "core/ai/embedding_client.py",
    "core/clients/llm/",
    "core/clients/voice_resolver.py",
    "core/clients/stt_client.py",
    "core/clients/tts_client.py",
    "core/clients/image_gen.py",
    "core/clients/nano_banana.py",
    "core/config/",
    "core/files/reader/",
    "scripts/",
    "tests/",
    "conf.json",
    "docs/",
    ".cursor/",
)


METADATA_WHITELIST_PATHS = (
    "core/ai/",
    "core/ai/company_settings/",
    "scripts/",
    "tests/",
    "docs/",
    ".cursor/",
)


def _iter_python_files() -> list[Path]:
    out: list[Path] = []
    for p in REPO_ROOT.rglob("*.py"):
        rel = p.relative_to(REPO_ROOT).as_posix()
        if any(
            rel.startswith(prefix)
            for prefix in (
                ".venv/",
                "node_modules/",
                "build/",
                ".git/",
                "coverage/",
                "dist/",
                "target/",
            )
        ):
            continue
        out.append(p)
    return out


def _company_ai_ui_files() -> tuple[Path, ...]:
    return (
        REPO_ROOT / "core/frontend/static/lib/components/llm/llm-config-editor.ts",
        REPO_ROOT / "apps/frontend/ui/pages/settings/settings-page.ts",
        REPO_ROOT / "core/i18n/translations/en/frontend.json",
        REPO_ROOT / "core/i18n/translations/ru/frontend.json",
        REPO_ROOT / "core/i18n/generated/en.json",
        REPO_ROOT / "core/i18n/generated/ru.json",
    )


def _linnex_models_ui_surface_files() -> list[Path]:
    roots = (
        REPO_ROOT / "apps/frontend/ui",
        REPO_ROOT / "apps/provider_litserve/ui",
        REPO_ROOT / "core/frontend/static/lib",
        REPO_ROOT / "core/i18n/translations",
        REPO_ROOT / "core/i18n/generated",
    )
    out: list[Path] = []
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if path.suffix in {".js", ".ts", ".json", ".html"}:
                out.append(path)
    return out


_JS_ERROR_CLASS_SET_RE = re.compile(
    r"const ERROR_CLASS = new Set\(\[(.*?)\]\)",
    re.DOTALL,
)
_JS_AVAILABILITY_SET_RE = re.compile(
    r"const AVAILABILITY = new Set\(\[(.*?)\]\)",
    re.DOTALL,
)
_JS_ERROR_CLASS_I18N_RE = re.compile(
    r"export const LLM_PROVIDER_ERROR_CLASS_I18N = Object\.freeze\(\{(.*?)\}\)",
    re.DOTALL,
)
_JS_QUOTED_RE = re.compile(r"['\"]([^'\"]+)['\"]")
_OPENROUTER_RATE_LIMIT_MARKER = "Missing Authentication header"
_BILLING_MARKER_CANON_SAMPLE = "NOT_ENOUGH_TOKENS"


def _quoted_js_values(blob: str) -> set[str]:
    return set(_JS_QUOTED_RE.findall(blob))


def _check_ai_provider_error_canon(failures: list[str]) -> None:
    from core.ai.provider_error import AIProviderErrorClass
    from core.clients.llm.provider_runtime_status import LLMModelAvailability

    error_classes = {member.value for member in AIProviderErrorClass}
    availabilities = {member.value for member in LLMModelAvailability}

    resource_path = REPO_ROOT / "apps/frontend/ui/events/resources/llm-model-scores.resource.ts"
    strip_path = REPO_ROOT / "apps/frontend/ui/components/llm-provider-status-strip.ts"
    resource_text = resource_path.read_text(encoding="utf-8")
    strip_text = strip_path.read_text(encoding="utf-8")

    error_set_match = _JS_ERROR_CLASS_SET_RE.search(resource_text)
    availability_set_match = _JS_AVAILABILITY_SET_RE.search(resource_text)
    i18n_map_match = _JS_ERROR_CLASS_I18N_RE.search(strip_text)
    if error_set_match is None:
        failures.append("llm-model-scores.resource.ts: ERROR_CLASS set not found")
        return
    if availability_set_match is None:
        failures.append("llm-model-scores.resource.ts: AVAILABILITY set not found")
        return
    if i18n_map_match is None:
        failures.append("llm-provider-status-strip.ts: LLM_PROVIDER_ERROR_CLASS_I18N not found")
        return

    js_error_classes = _quoted_js_values(error_set_match.group(1))
    js_availabilities = _quoted_js_values(availability_set_match.group(1))
    js_i18n_keys = {
        key.strip()
        for key in re.findall(r"^\s*([a-z_]+)\s*:", i18n_map_match.group(1), re.MULTILINE)
    }
    if js_error_classes != error_classes:
        failures.append(
            "JS ERROR_CLASS != AIProviderErrorClass: "
            f"python={sorted(error_classes)} js={sorted(js_error_classes)}"
        )
    if js_availabilities != availabilities:
        failures.append(
            "JS AVAILABILITY != LLMModelAvailability: "
            f"python={sorted(availabilities)} js={sorted(js_availabilities)}"
        )
    if js_i18n_keys != error_classes:
        failures.append(
            "LLM_PROVIDER_ERROR_CLASS_I18N keys != AIProviderErrorClass: "
            f"python={sorted(error_classes)} js={sorted(js_i18n_keys)}"
        )

    expected_i18n = {f"error_{value}" for value in error_classes}
    for locale in ("en", "ru"):
        bundle = json.loads(
            (REPO_ROOT / f"core/i18n/translations/{locale}/frontend.json").read_text(
                encoding="utf-8"
            )
        )
        scoring = bundle["settings_page"]["model_scoring"]
        missing = sorted(key for key in expected_i18n if key not in scoring)
        if missing:
            failures.append(
                f"core/i18n/translations/{locale}/frontend.json missing scoring error keys: {missing}"
            )

    for path in _iter_python_files():
        rel = path.relative_to(REPO_ROOT).as_posix()
        if rel == "scripts/gates/ai/company_ai_canon.py":
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if rel.startswith("core/") or rel.startswith("apps/"):
            if (
                _OPENROUTER_RATE_LIMIT_MARKER in text
                and rel != "core/ai/provider_error.py"
            ):
                failures.append(
                    f"{rel}: OpenRouter missing-auth marker must live only in core.ai.provider_error"
                )
            if (
                _BILLING_MARKER_CANON_SAMPLE in text
                and rel != "core/ai/provider_error.py"
            ):
                failures.append(
                    f"{rel}: billing error markers must live only in core.ai.provider_error"
                )


def _path_starts_with_any(rel: str, prefixes: tuple[str, ...]) -> bool:
    return any(rel.startswith(p) for p in prefixes)


def main() -> int:
    failures: list[str] = []
    _check_ai_provider_error_canon(failures)
    for path in _iter_python_files():
        rel = path.relative_to(REPO_ROOT).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue

        # AI-ключи metadata компании читает только core.ai.company_settings.
        if not _path_starts_with_any(rel, METADATA_WHITELIST_PATHS):
            for m in METADATA_KEY_RE.finditer(text):
                failures.append(f"{rel}: forbidden company.metadata.get({m.group(1)!r}) outside core.ai.company_settings")

        # Литералы провайдеров.
        if not _path_starts_with_any(rel, PROVIDER_WHITELIST_PATHS):
            for m in _PROVIDER_LITERALS_RE.finditer(text):
                failures.append(f"{rel}: hardcoded provider literal {m.group(1)!r} outside whitelist")

        if not (
            rel.startswith("core/ai/")
            or rel.startswith("core/clients/llm/")
            or rel.startswith("tests/")
            or rel == "scripts/gates/ai/company_ai_canon.py"
        ):
            if _DIRECT_LLM_TRANSPORT_RUNTIME_IMPORT_RE.search(text):
                failures.append(
                    f"{rel}: core.clients.llm.runtime transport import is forbidden; "
                    "use core.ai.runtime"
                )

        # base_url вендоров.
        if not _path_starts_with_any(rel, VENDOR_URL_WHITELIST_PATHS):
            for m in _VENDOR_URL_RE.finditer(text):
                failures.append(f"{rel}: hardcoded vendor URL {m.group(0)!r} outside whitelist")

        if _COMPANY_SETTINGS_RUNTIME_EXPORT_RE.search(text) and not (
            rel.startswith("core/ai/company_settings/")
            or rel.startswith("tests/core/ai/company_settings/")
            or rel == "scripts/gates/ai/company_ai_canon.py"
        ):
            failures.append(
                f"{rel}: runtime resolver import from core.ai.company_settings is forbidden; "
                "use core.ai.resolver/core.ai.runtime"
            )

        if _DIRECT_CORE_AI_CONCRETE_RESOLVER_RE.search(text) and rel != "core/ai/resolver.py":
            failures.append(
                f"{rel}: concrete resolver import from core.ai.resolver is forbidden; "
                "use resolve_ai_model/core.ai.runtime"
            )

        if not _path_starts_with_any(rel, AI_TRANSPORT_CONSTRUCTOR_WHITELIST_PATHS):
            if _DIRECT_EMBEDDING_TRANSPORT_CONSTRUCTOR_RE.search(text):
                failures.append(
                    f"{rel}: direct AIEmbeddingClient construction is forbidden; "
                    "use core.ai.runtime"
                )
            if _DIRECT_RERANK_TRANSPORT_CONSTRUCTOR_RE.search(text):
                failures.append(
                    f"{rel}: direct AIRerankerHTTPClient construction is forbidden; "
                    "use core.ai.runtime.rerank_scores"
                )

        if rel == "core/ai/llm_models_service.py" and _APP_MODEL_CATALOG_DISCOVERY_RE.search(text):
            failures.append(
                f"{rel}: provider catalog HTTP/discovery code is forbidden in flows; "
                "use core.ai.adapters"
            )

    for config_name in (
        "conf.json",
        "conf.local.json",
        "deploy/helm/agent-lab/files/app-conf.json",
    ):
        config_path = REPO_ROOT / config_name
        if not config_path.exists():
            continue
        try:
            text = config_path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            failures.append(f"{config_name}: invalid JSON: {exc}")
            continue
        llm_section = parsed.get("llm") if isinstance(parsed, dict) else None
        if isinstance(llm_section, dict) and "model_scoring" in llm_section:
            failures.append(
                f"{config_name}: llm.model_scoring is forbidden; "
                "AA/heuristic score is computed, overlay lives in llm_model_scores"
            )

    for path in _company_ai_ui_files():
        if not path.exists():
            continue
        rel = path.relative_to(REPO_ROOT).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if _RAW_FALLBACK_UI_RE.search(text):
            failures.append(
                f"{rel}: raw JSON fallback editor/text is forbidden; "
                "use typed provider/model fallback editor"
            )
        if _PSEUDO_NONE_PROVIDER_UI_RE.search(text):
            failures.append(
                f"{rel}: pseudo-provider none in company AI settings is forbidden; "
                "use typed enabled/provider/model contracts"
            )

    for path in _linnex_models_ui_surface_files():
        if not path.exists():
            continue
        rel = path.relative_to(REPO_ROOT).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        match = _FORBIDDEN_LINNEX_MODELS_UI_LEAK_RE.search(text)
        if match:
            failures.append(
                f"{rel}: forbidden Linnex Models UI label leak {match.group(0)!r}; "
                "use Linnex/Linnex Models public naming"
            )

    if failures:
        print("FAIL: company AI canon violations:")
        for line in failures:
            print(f"  {line}")
        return 1
    print("OK: company AI canon")
    return 0


if __name__ == "__main__":
    sys.exit(main())
