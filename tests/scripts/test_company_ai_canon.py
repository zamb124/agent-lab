"""Provider literals and unrelated uses of the term inference."""

from scripts.gates.ai.company_ai_canon import provider_literals


def test_protocol_action_and_schema_tag_do_not_hide_provider_literals() -> None:
    metadata = (
        'ROUTER_INFERENCE_ACTION = "inference"\n'
        'CodeTemplate(tags=["schema", "inference", "types"])\n'
    )
    assert provider_literals(metadata) == set()
    assert provider_literals(metadata + 'select(provider="inference")') == {"inference"}
    assert provider_literals('CodeTemplate(tags=[select(provider="inference")])') == {"inference"}
    assert provider_literals(metadata + 'select(provider="openai")') == {"openai"}


def test_router_environment_can_filter_credentials_but_cannot_call_the_replica() -> None:
    from scripts.gates.ai.company_ai_canon import check_inference_boundary

    path = "scripts/dev/router_env.py"
    assert not check_inference_boundary(path, 'allowed = {"ROUTER_INFERENCE_URL", "ROUTER_INFERENCE_TOKEN"}')
    assert check_inference_boundary(path, 'url = "http://inference:8014/v1/models"')
    assert check_inference_boundary(path, 'url = "/internal/inference/v1/embeddings"')


def test_private_inference_transport_has_one_platform_entrypoint() -> None:
    from scripts.gates.ai.company_ai_canon import check_inference_boundary

    for source in (
        'from apps.inference.runtime import Runtime', 'import apps.inference.main',
        'server.get_service_url("inference")', '"http://inference:8014/v1"',
        '"http://127.0.0.1:9014/v1"', '"ROUTER_INFERENCE_TOKEN"', '"/internal/inference/v1/models"',
    ):
        assert check_inference_boundary("core/clients/voice.py", source)
    assert check_inference_boundary("apps/frontend/ui/speech.ts", 'new WebSocket("ws://inference:8014/audio")')
    assert check_inference_boundary("apps/mobile/voice.kt", '"http://[::1]:8014/v1"')
    assert not check_inference_boundary("core/clients/voice.py", "from core.ai.inference import invoke")
    assert not check_inference_boundary("core/ai/inference.py", 'PREFIX = "/internal/inference/v1"')


def test_model_transports_cannot_open_provider_connections() -> None:
    from scripts.gates.ai.company_ai_canon import check_inference_boundary

    for path in (
        "core/clients/stt_client.py", "core/clients/tts_client.py", "core/clients/vad_client.py",
        "core/ai/embedding_client.py", "core/ai/rerank_client.py",
    ):
        for direct in (
            "get_httpx_client()", "httpx2.AsyncClient()", "websockets.connect(url)",
            "from httpx2 import post as send", "import requests as client",
            "from core.http import request_with_strategy as call", "client.post(url)",
            "from urllib.request import urlopen", "await client.request(method, url)",
        ):
            assert check_inference_boundary(path, direct)
        assert not check_inference_boundary(path, "from core.ai.inference import invoke")


def test_catalog_metadata_and_probes_require_router() -> None:
    from scripts.gates.ai.company_ai_canon import check_inference_boundary

    adapter = "core/ai/adapters/catalog_base.py"
    assert not check_inference_boundary(adapter, 'from httpx2 import HTTPError\nrecord.get("id")')
    for source in (
        'request_with_strategy("GET", url)', 'request_with_strategy("POST", url)',
        'request_with_strategy(method=verb)', 'client.post(url)', 'client.get(url)', 'httpx2.AsyncClient()',
        'from core.http.client import request_with_strategy as read', 'import requests as r',
    ):
        assert check_inference_boundary(adapter, source)
    assert check_inference_boundary("core/ai/embedding_client.py", "class Another(AIEmbeddingClient): pass")
    assert check_inference_boundary("apps/rag/main.py", "class Another(client.AIEmbeddingClient): pass")


def test_only_runtime_constructs_model_transports() -> None:
    from scripts.gates.ai.company_ai_canon import check_inference_boundary

    for source in (
        "AIEmbeddingClient()",
        "client.AIRerankerHTTPClient()",
        "from core.ai.embedding_client import AIEmbeddingClient as Client\nClient()",
    ):
        assert check_inference_boundary("core/ai/other.py", source)
        assert check_inference_boundary("tests/core/ai/test_other.py", source)
        assert not check_inference_boundary("core/ai/runtime.py", source)


def test_only_the_factory_binds_chat_routes_and_only_the_client_opens_streams() -> None:
    from scripts.gates.ai.company_ai_canon import check_inference_boundary

    for source in (
        "LLMClient()", "client.LLMClient()",
        "from core.clients.llm import LLMClient as Client\nClient()",
    ):
        assert check_inference_boundary("core/clients/llm/provider_runtime_status.py", source)
        assert check_inference_boundary("apps/flows/task.py", source)
        assert not check_inference_boundary("core/clients/llm/runtime.py", source)
    for source in (
        "from core.clients.llm.transport import stream_once as stream",
        "from core.clients.llm import transport",
        "import core.clients.llm.transport",
    ):
        assert check_inference_boundary("apps/flows/task.py", source)
        assert not check_inference_boundary("core/clients/llm/client.py", source)


def test_chat_clients_carry_the_signed_router_turn() -> None:
    from scripts.gates.ai.company_ai_canon import check_inference_boundary

    for source in (
        "client.chat(messages)", "llm.chat(messages, flow_turn=None)", "self.llm_client.stream(messages)",
        "model.stream(messages=messages)", "llm.invoke(messages)",
        "factory.client_from_call_config(config).stream(items)", "runtime.vision_client(config).invoke(items)",
        "ImageGenClient(runtime, cfg).generate(spec)", "client.edit(ImageGenSpec.model_validate(data), turn=None)",
    ):
        assert check_inference_boundary("apps/flows/node.py", source)
        assert check_inference_boundary("core/files/reader.py", source)
    for source in (
        "http_client.stream('GET', url)", "llm.stream(messages, flow_turn=scheduled_turn(state))",
        "client.chat(messages, flow_turn=turn.part(index))", "command.invoke(payload)",
        "client.edit(ImageGenSpec.model_validate(data), turn=turn)", "document.edit(payload)",
        "client.generate(ImageGenSpec(prompt=prompt), turn=scheduled_turn(state))",
    ):
        assert not check_inference_boundary("core/files/reader.py", source)


def test_jobs_and_cli_cannot_embed_an_engine_or_provider_sdk() -> None:
    from scripts.gates.ai.company_ai_canon import check_inference_boundary

    for path in ("apps/rag/tasks.py", "core/clients/background.py", "scripts/tools/index.py"):
        for source in (
            "if False:\n    from apps import inference as hidden",
            "import os, apps.inference.runtime as runtime",
            'engine = importlib.import_module("apps.inference.stt.engines")',
            'backend = __import__("transformers")',
            "from sentence_transformers import SentenceTransformer as Embedder",
            "from pyannote import audio", "from openai import AsyncOpenAI",
            "from google import genai", "import cohere as sdk",
            'url = "http://inference.production.svc.cluster.local:8014/v1"',
            'url = server.get_service_url(name="inference")',
            "port = settings.inference.infra.gateway_port",
        ):
            assert check_inference_boundary(path, source), (path, source)
        assert not check_inference_boundary(path, "from core.ai import inference")
        assert not check_inference_boundary(path, "from core.ai.providers import openai_compatible")
        assert not check_inference_boundary(path, "from core.ai.retrieval_contracts import RerankResponseBody")
    assert not check_inference_boundary("apps/inference/stt/engines.py", "from transformers import AutoModel")
    assert check_inference_boundary("apps/inference/stt/engines.py", "import openai")
