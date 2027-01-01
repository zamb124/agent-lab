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
   внутреннее имя ``Inference``/``inference`` не показывается как продуктовый provider.
8. Классификация ошибок провайдера — только ``core.ai.provider_error``: JS ``ERROR_CLASS``,
   i18n ``error_*`` и ``AIProviderErrorClass`` совпадают.
9. Служебные скрипты обращаются к моделям через Router без чтения ключей поставщика.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

from core.types import parse_json_object, require_json_object
from scripts.gates.kit import REPO_ROOT, source_files

_FORBIDDEN_METADATA_KEYS: tuple[str, ...] = (
    "networkle_summarize_provider",
    "ai_providers",
)


_VENDOR_URL_RE = re.compile(
    r"https?://(api\.openai\.com|api\.anthropic\.com|openrouter\.ai|router\.requesty\.ai|bothub\.chat|llm\.api\.cloud\.yandex\.net|"
    + r"huggingface\.co|router\.huggingface\.co|api\.groq\.com|api\.cerebras\.ai|generativelanguage\.googleapis\.com|"
    + r"api\.deepinfra\.com|caila\.io|integrate\.api\.nvidia\.com|api\.mistral\.ai|"
    + r"api\.z\.ai|api\.sambanova\.ai|foundation-models\.api\.cloud\.ru)"
)


_SCRIPT_LLM_SETTINGS_RE = re.compile(r"\b(?:settings|config|cfg|get_settings\(\s*\))\s*\.\s*llm\b")


_PROVIDER_LITERALS_RE = re.compile(
    r"['\"](openrouter|requesty|openai|bothub|yandex|inference|custom_openai_compatible|caila)['\"]"
)


_DIRECT_LLM_TRANSPORT_RUNTIME_IMPORT_RE = re.compile(
    r"^\s*(from\s+core\.clients\.llm\.runtime\s+import\b[^\n]*"
    + r"create_llm_transport_client|import\s+core\.clients\.llm\.runtime\b)",
    re.MULTILINE,
)
_RESOLVER_EXPORTS = (
    r"(resolve_llm_for_capability|resolve_embedding_for_company|resolve_rerank_for_company|"
    + r"resolve_voice_for_company|resolve_custom_llm_provider_ref|ResolvedLLM|ResolvedEmbedding|"
    + r"ResolvedRerank|ResolvedVoice)\b"
)
_COMPANY_SETTINGS_RUNTIME_EXPORT_RE = re.compile(
    r"^\s*from\s+core\.ai\.company_settings\s+import\b[^\n]*" + _RESOLVER_EXPORTS, re.MULTILINE,
)
_DIRECT_CORE_AI_CONCRETE_RESOLVER_RE = re.compile(
    r"^\s*from\s+core\.ai\.resolver\s+import\b[^\n]*" + _RESOLVER_EXPORTS, re.MULTILINE,
)
_APP_MODEL_CATALOG_DISCOVERY_RE = re.compile(
    r"\b(request_with_strategy|httpx2|resolve_provider_openai_v1_base_url|"
    + r"LLM_PROVIDER_DEFAULT_MODELS_URLS|"
    + r"yandex_provider_http_headers|models_url|_fetch_provider_catalog_payload)\b"
    + r"|https?://"
)
_RAW_FALLBACK_UI_RE = re.compile(
    r"(fallback_models[\s\S]{0,800}type=\"object\"|"
    + r"type=\"object\"[\s\S]{0,800}fallback_models|"
    + r"fallback_models expects JSON array|"
    + r"Fallback policy \(JSON array\)|"
    + r"fallback_models_label[^\n]+JSON array)"
)
_PSEUDO_NONE_PROVIDER_UI_RE = re.compile(r"\b(_NONE_PROVIDER|_isNoneProvider)\b")
_FORBIDDEN_LINNEX_LOCAL_MODELS_UI_LEAK_RE = re.compile(
    r"Inference|Silero \(inference\)|inference\.infra|"
    + r"inference/(models|model_retry)|frontend/dashboard_inference_models_count|"
    + r"\b(InferenceModelsPage|InferenceApp|InferenceSidebar|dashboardInferenceModelsCountOp)\b|"
    + r"Неизвестная inference|Local Inference|Реестр моделей Inference|Inference model registry"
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
    "apps/flows/src/runtime/nodes.py",
    "apps/flows/src/runtime/runners/llm_runner.py",
    "apps/flows/src/models/node_config.py",
    "apps/flows/src/models/resource.py",
    "apps/flows/tools/misc/sandbox_codegen.py",
    "apps/frontend/realtime/ai_providers_operations.py",
    "apps/frontend/seo/",
    "apps/frontend/services/service_health.py",
    "apps/voice/api/company_voice_providers.py",
    "apps/frontend/models/",
    "apps/networkle/tasks/note_markdown_tasks.py",
    "apps/inference/",
    "migrations/",
    "scripts/",
    "tests/",
    "conf.json",
)


_ROUTED_MODEL_CLIENTS = frozenset({
    "core/clients/stt_client.py", "core/clients/tts_client.py", "core/clients/vad_client.py",
    "core/clients/voice_resolver.py", "core/ai/embedding_client.py", "core/ai/rerank_client.py",
})
_MODEL_TRANSPORTS = frozenset({"AIEmbeddingClient", "AIRerankerHTTPClient"})


VENDOR_URL_WHITELIST_PATHS = (
    "core/ai/adapters/",
    "core/ai/providers/",
    "core/clients/llm/",
    "core/clients/image_gen.py",
    "core/config/",
    "core/files/reader/",
    "tests/",
    "conf.json",
    "docs/",
    ".cursor/",
)


METADATA_WHITELIST_PATHS = (
    "core/ai/",
    "tests/",
    "docs/",
    ".cursor/",
)


def _company_ai_ui_files() -> tuple[Path, ...]:
    return (
        REPO_ROOT / "core/frontend/static/lib/components/llm/llm-config-editor.ts",
        REPO_ROOT / "apps/frontend/ui/components/company-ai-providers.ts",
        REPO_ROOT / "core/i18n/translations/en/frontend.json",
        REPO_ROOT / "core/i18n/translations/ru/frontend.json",
        REPO_ROOT / "core/i18n/generated/en.json",
        REPO_ROOT / "core/i18n/generated/ru.json",
    )


def _linnex_local_models_ui_surface_files() -> list[Path]:
    return source_files(
        (
            "apps/frontend/ui",
            "core/frontend/static/lib",
            "core/i18n/translations",
            "core/i18n/generated",
        ),
        {".js", ".ts", ".json", ".html"},
        exclude=frozenset(),
    )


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
        match.group(1)
        for match in re.finditer(r"^\s*([a-z_]+)\s*:", i18n_map_match.group(1), re.MULTILINE)
    }
    if js_error_classes != error_classes:
        failures.append(
            "JS ERROR_CLASS != AIProviderErrorClass: "
            + f"python={sorted(error_classes)} js={sorted(js_error_classes)}"
        )
    if js_availabilities != availabilities:
        failures.append(
            "JS AVAILABILITY != LLMModelAvailability: "
            + f"python={sorted(availabilities)} js={sorted(js_availabilities)}"
        )
    if js_i18n_keys != error_classes:
        failures.append(
            "LLM_PROVIDER_ERROR_CLASS_I18N keys != AIProviderErrorClass: "
            + f"python={sorted(error_classes)} js={sorted(js_i18n_keys)}"
        )

    expected_i18n = {f"error_{value}" for value in error_classes}
    for locale in ("en", "ru"):
        bundle = parse_json_object(
            (REPO_ROOT / f"core/i18n/translations/{locale}/frontend.json").read_text(
                encoding="utf-8"
            )
        )
        settings = require_json_object(bundle["settings_page"], "settings_page")
        scoring = require_json_object(settings["model_scoring"], "model_scoring")
        missing = sorted(key for key in expected_i18n if key not in scoring)
        if missing:
            failures.append(
                f"core/i18n/translations/{locale}/frontend.json missing scoring error keys: {missing}"
            )


def provider_literals(source: str) -> set[str]:
    """Distinguish a provider ID from the Router action and a schema inference tag."""
    names = set(_PROVIDER_LITERALS_RE.findall(source))
    if "inference" not in names:
        return names
    tree = ast.parse(source)
    metadata: set[ast.AST] = set()
    for node in ast.walk(tree):
        match node:
            case ast.Assign(targets=[ast.Name(id="ROUTER_INFERENCE_ACTION")], value=ast.Constant() as action):
                metadata.add(action)
            case ast.Call(func=ast.Name(id="CodeTemplate"), keywords=keywords):
                for keyword in keywords:
                    if keyword.arg == "tags" and isinstance(keyword.value, ast.List):
                        metadata.update(tag for tag in keyword.value.elts if isinstance(tag, ast.Constant))
            case _:
                continue
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and node.value == "inference" and node not in metadata:
            return names
    return names - {"inference"}


_LOCAL_MODEL_MODULES = frozenset({
    "torch", "torchaudio", "transformers", "sentence_transformers", "silero_vad", "qwen_tts",
    "huggingface_hub", "onnxruntime", "pyannote.audio", "whisper", "faster_whisper", "vllm",
})
_PROVIDER_MODULES = frozenset({
    "openai", "cohere", "anthropic", "google.genai", "mistralai", "litellm",
    "elevenlabs", "deepgram", "voyageai",
})
_MODEL_IMPORT_ROOTS = frozenset(name.partition(".")[0] for name in _LOCAL_MODEL_MODULES | _PROVIDER_MODULES)
# These tools wire the two processes or validate their deployment settings.
_INFERENCE_WIRING = frozenset({
    "scripts/dev/run.py", "scripts/testing/stack.py", "scripts/testing/local_models.py",
    "scripts/gates/repo/router_chart.py", "scripts/gates/ai/company_ai_canon.py",
})
_PRIVATE_INFERENCE = re.compile(
    r"""(?x)
    \bget_service_url\(\s*(?:\w+\s*=\s*)?['"]inference['"]
    |(?i:(?:https?|wss?)://(?:inference(?:\.[\w-]+)*\.?(?=[:/"'\s]|$)|(?:localhost|127\.0\.0\.1|\[::1\]):(?:8014|9014)\b))
    |\binference\.infra\.(?:host|gateway_port)\b
    |\bROUTER_INFERENCE_(?:URL|TOKEN)\b
    |/internal/inference/v1
    """, re.MULTILINE,
)


def _model_imports(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Import):
        return [item.name for item in node.names]
    if isinstance(node, ast.ImportFrom) and node.module and not node.level:
        return [f"{node.module}.{item.name}" for item in node.names]
    if isinstance(node, ast.Call) and node.args:
        name = node.func.id if isinstance(node.func, ast.Name) else (
            node.func.attr if isinstance(node.func, ast.Attribute) else ""
        )
        arg = node.args[0]
        if name in {"import_module", "__import__"} and isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            return [arg.value]
    return []


def _direct_network_use(node: ast.Import | ast.ImportFrom | ast.Call) -> bool:
    transports = ("core.http", "httpx", "httpx2", "requests", "urllib.request", "aiohttp", "websockets")
    if isinstance(node, ast.Import):
        return any(alias.name.startswith(transports) for alias in node.names)
    if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith(transports):
        allowed = {
            "httpx2": {"HTTPError", "RequestError", "TimeoutException", "Response"},
            "core.http": {"http_header_text"},
        }
        return any(alias.name not in allowed.get(node.module, set()) for alias in node.names)
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Name):
            return node.func.id in {"request_with_strategy", "get_httpx_client", "AsyncClient", "ClientSession"}
        if isinstance(node.func, ast.Attribute):
            if node.func.attr in {"post", "request", "send", "connect", "AsyncClient", "ClientSession", "request_with_strategy"}:
                return True
            if node.func.attr == "get":
                return isinstance(node.func.value, ast.Name) and node.func.value.id in {
                    "client", "httpx", "httpx2", "requests", "session",
                }
    return False


def check_inference_boundary(path: str, source: str) -> list[str]:
    """Production clients use the platform transport. Only the engine owns local weights."""
    product = path.startswith(("core/", "apps/", "scripts/"))
    engine = path.startswith("apps/inference/")
    check_imports = product and "import" in source and (
        "inference" in source or "transport" in source or any(name in source for name in _MODEL_IMPORT_ROOTS)
    )
    check_turns = path.startswith(("apps/", "core/")) and (
        ".chat" in source or ".stream" in source or ".invoke" in source
    )
    routed = path in _ROUTED_MODEL_CLIENTS or path.startswith("core/ai/adapters/")
    transports = _MODEL_TRANSPORTS | {"LLMClient"} if product else _MODEL_TRANSPORTS
    if path.endswith(".py") and (
        check_imports or routed or check_turns or any(name in source for name in transports)
    ):
        tree = ast.parse(source)
        constructors = {name: name for name in transports}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                for item in node.names:
                    if item.asname and item.name in transports:
                        constructors[item.asname] = item.name

        def transport_name(expr: ast.expr) -> str | None:
            if isinstance(expr, ast.Name):
                return constructors.get(expr.id)
            if isinstance(expr, ast.Attribute) and expr.attr in transports:
                return expr.attr
            return None

        for node in ast.walk(tree):
            if check_imports and isinstance(node, (ast.Import, ast.ImportFrom, ast.Call)):
                for module in _model_imports(node):
                    if path != "core/clients/llm/client.py" and (
                        module == "core.clients.llm.transport" or module.startswith("core.clients.llm.transport.")
                    ):
                        return [f"{path}:{node.lineno}: use LLMClient for signed streams"]
                    root = module.split(".", 1)[0]
                    package = ".".join(module.split(".")[:2])
                    if root in _PROVIDER_MODULES or package in _PROVIDER_MODULES:
                        return [f"{path}:{node.lineno}: provider SDK calls must go through Router"]
                    if not engine and path not in _INFERENCE_WIRING and (
                        package == "apps.inference" or root in _LOCAL_MODEL_MODULES or package in _LOCAL_MODEL_MODULES
                    ):
                        return [f"{path}:{node.lineno}: only Inference may load local models"]
            if check_turns and isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                receiver = node.func.value
                name = receiver.id if isinstance(receiver, ast.Name) else (
                    receiver.attr if isinstance(receiver, ast.Attribute) else ""
                )
                llm = name in {"llm", "llm_client"} or name.endswith("_llm")
                if node.func.attr == "invoke" and llm:
                    return [f"{path}:{node.lineno}: use signed chat for model requests"]
                if node.func.attr == "chat" or (
                    node.func.attr == "stream" and (llm or any(k.arg == "messages" for k in node.keywords))
                ):
                    if not any(k.arg == "flow_turn" and not isinstance(k.value, ast.Constant) for k in node.keywords):
                        return [f"{path}:{node.lineno}: model calls require an explicit Router turn"]
            if isinstance(node, ast.ClassDef) and any(transport_name(base) for base in node.bases):
                return [f"{path}:{node.lineno}: model implementations belong to Inference"]
            if isinstance(node, ast.Call) and (name := transport_name(node.func)):
                owner = "core/clients/llm/runtime.py" if name == "LLMClient" else "core/ai/runtime.py"
                if path != owner:
                    return [f"{path}:{node.lineno}: construct {name} through {owner}"]
            if routed and isinstance(node, (ast.Import, ast.ImportFrom, ast.Call)) and _direct_network_use(node):
                return [f"{path}:{node.lineno}: model and catalog requests must use Router"]
    if not product or engine or path.startswith("apps/router/") or path in _INFERENCE_WIRING:
        return []
    return [
        f"{path}:{source.count(chr(10), 0, match.start()) + 1}: use core.ai.inference through Router"
        for match in _PRIVATE_INFERENCE.finditer(source)
        if not (path == "core/ai/inference.py" and match.group() == "/internal/inference/v1")
        and not (path == "scripts/dev/router_env.py" and match.group() in {"ROUTER_INFERENCE_TOKEN", "ROUTER_INFERENCE_URL"})
    ]


def main() -> int:
    failures: list[str] = []
    _check_ai_provider_error_canon(failures)
    for path in source_files(
        ("core", "apps"), {".ts", ".tsx", ".js", ".rs", ".swift", ".kt", ".dart"},
        exclude=frozenset({"node_modules", "target", "build", "dist", ".cache", "vendor"}),
    ):
        rel = path.relative_to(REPO_ROOT).as_posix()
        failures.extend(check_inference_boundary(rel, path.read_text(encoding="utf-8")))
    for path in source_files(
        (".",), {".py"},
        exclude=frozenset({".venv", ".git", ".cache", ".sandbox-cache", "coverage", "dist", "target", "reports"}),
    ):
        if path.is_relative_to(REPO_ROOT / "build"):
            continue
        rel = path.relative_to(REPO_ROOT).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue

        failures.extend(check_inference_boundary(rel, text))
        if rel.startswith(("core/", "apps/")) and rel != "core/ai/provider_error.py":
            if _OPENROUTER_RATE_LIMIT_MARKER in text:
                failures.append(f"{rel}: OpenRouter missing-auth marker must live only in core.ai.provider_error")
            if _BILLING_MARKER_CANON_SAMPLE in text:
                failures.append(f"{rel}: billing error markers must live only in core.ai.provider_error")

        if rel.startswith("scripts/") and _SCRIPT_LLM_SETTINGS_RE.search(text):
            failures.append(f"{rel}: use Router instead of reading provider settings in scripts")

        # AI-ключи metadata компании читает только core.ai.company_settings.
        if not rel.startswith(METADATA_WHITELIST_PATHS):
            for m in METADATA_KEY_RE.finditer(text):
                failures.append(f"{rel}: forbidden company.metadata.get({m.group(1)!r}) outside core.ai.company_settings")

        # Литералы провайдеров.
        if not rel.startswith(PROVIDER_WHITELIST_PATHS):
            for provider in sorted(provider_literals(text)):
                failures.append(f"{rel}: hardcoded provider literal {provider!r} outside whitelist")

        if not (
            rel.startswith("core/ai/")
            or rel.startswith("core/clients/llm/")
            or rel.startswith("tests/")
            or rel == "scripts/gates/ai/company_ai_canon.py"
        ):
            if _DIRECT_LLM_TRANSPORT_RUNTIME_IMPORT_RE.search(text):
                failures.append(
                    f"{rel}: core.clients.llm.runtime transport import is forbidden; "
                    + "use core.ai.runtime"
                )

        # base_url вендоров.
        if not rel.startswith(VENDOR_URL_WHITELIST_PATHS):
            for m in _VENDOR_URL_RE.finditer(text):
                failures.append(f"{rel}: hardcoded vendor URL {m.group(0)!r} outside whitelist")

        if _COMPANY_SETTINGS_RUNTIME_EXPORT_RE.search(text) and not (
            rel.startswith("core/ai/company_settings/")
            or rel.startswith("tests/core/ai/company_settings/")
            or rel == "scripts/gates/ai/company_ai_canon.py"
        ):
            failures.append(
                f"{rel}: runtime resolver import from core.ai.company_settings is forbidden; "
                + "use core.ai.resolver/core.ai.runtime"
            )

        if _DIRECT_CORE_AI_CONCRETE_RESOLVER_RE.search(text) and rel != "core/ai/resolver.py":
            failures.append(
                f"{rel}: concrete resolver import from core.ai.resolver is forbidden; "
                + "use resolve_ai_model/core.ai.runtime"
            )

        if rel == "core/ai/llm_models_service.py" and _APP_MODEL_CATALOG_DISCOVERY_RE.search(text):
            failures.append(
                f"{rel}: provider catalog HTTP/discovery code is forbidden in flows; "
                + "use core.ai.adapters"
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
            parsed = parse_json_object(text, config_name)
        except ValueError as exc:
            failures.append(f"{config_name}: invalid JSON: {exc}")
            continue
        llm_section = parsed.get("llm")
        if isinstance(llm_section, dict) and "model_scoring" in llm_section:
            failures.append(
                f"{config_name}: llm.model_scoring is forbidden; "
                + "AA/heuristic score is computed, overlay lives in llm_model_scores"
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
                + "use typed provider/model fallback editor"
            )
        if _PSEUDO_NONE_PROVIDER_UI_RE.search(text):
            failures.append(
                f"{rel}: pseudo-provider none in company AI settings is forbidden; "
                + "use typed enabled/provider/model contracts"
            )

    for path in _linnex_local_models_ui_surface_files():
        if not path.exists():
            continue
        rel = path.relative_to(REPO_ROOT).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        match = _FORBIDDEN_LINNEX_LOCAL_MODELS_UI_LEAK_RE.search(text)
        if match:
            failures.append(
                f"{rel}: forbidden Linnex Local Models UI label leak {match.group(0)!r}; "
                + "use Linnex/Linnex Local Models public naming"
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
