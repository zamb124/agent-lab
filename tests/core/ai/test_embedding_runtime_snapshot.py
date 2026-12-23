"""Снимок параметров эмбеддинга для ``indexing_runtime``."""

from core.ai.runtime import create_embedding_client_from_runtime
from tests.fixtures.billing import make_test_billing_service


def test_runtime_snapshot_uses_configured_model() -> None:
    svc = create_embedding_client_from_runtime(
        billing_service=make_test_billing_service(),
        cost_origin="platform",
        provider="custom_openai_compatible",
        model="openai/text-embedding-3-small",
        dimension=1536,
    )
    snap = svc.runtime_snapshot(embedding_tokens=42)
    assert {k: snap[k] for k in ("model_used", "embedding_tokens", "provider")} == {
        "model_used": "openai/text-embedding-3-small",
        "embedding_tokens": 42,
        "provider": "custom_openai_compatible",
    }
    assert "api_url" not in snap
