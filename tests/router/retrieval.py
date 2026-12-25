"""One set of CPU retrieval weights. Each Router test gets fresh mutable runtime state."""

from typing import override

from pydantic import SecretStr
from sentence_transformers import SentenceTransformer

from apps.inference.embedding.engines import LocalEmbeddingEngine
from apps.inference.reranker.engines import LocalRerankerEngine, QwenReranker
from apps.inference.runtime import Engine, Runtime
from core.ai.inference_contracts import Permit
from core.config.models import InferenceInfraConfig
from core.models.inference_model import InferenceCatalogEntry
from tests.fixtures.test_database_env import TEST_ROUTER_INFERENCE_TOKEN


class RetrievalWeights:
    def __init__(self) -> None:
        self.embedding: dict[str, SentenceTransformer] = {}
        self.rerank: dict[str, QwenReranker] = {}
        self._identities: tuple[int, int] | None = None

    def assert_single_residency(self) -> None:
        """Both Router scenarios must reuse exactly one instance per pinned artifact."""
        embedding, = self.embedding.values()
        reranker, = self.rerank.values()
        current = (id(embedding), id(reranker))
        if self._identities is None:
            self._identities = current
        else:
            assert self._identities == current, "Retrieval weights were reloaded between scenarios"

    def runtime(self, cfg: InferenceInfraConfig) -> Runtime:
        assert cfg.backend == "transformers" and cfg.accelerator == "cpu"
        weights = self

        class IsolatedRuntime(Runtime):
            @override
            def _acquire(self, permit: Permit, entry: InferenceCatalogEntry) -> Engine:
                engine = super()._acquire(permit, entry)
                # Reuse only the immutable snapshot caches keyed by repo and revision.
                # Catalog, generation, tenant, cancellation and queue stay test-local.
                if isinstance(engine, LocalEmbeddingEngine):
                    engine._models = weights.embedding
                elif isinstance(engine, LocalRerankerEngine):
                    engine._models = weights.rerank
                return engine

        return IsolatedRuntime(cfg, replica_token=SecretStr(TEST_ROUTER_INFERENCE_TOKEN))
