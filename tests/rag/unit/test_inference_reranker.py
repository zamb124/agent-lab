"""Контракт локального реранкера (gateway / ``LocalRerankerEngine``) без поднятия HTTP."""

from typing import TYPE_CHECKING

import pytest

from apps.inference.catalog import ModelCatalog
from apps.inference.openai_server_contracts import (
    RerankQueryPassagesRequest,
    placeholder_rerank_scores,
)
from core.config.models import InferenceInfraConfig
from core.websocket import WsCommandError

if TYPE_CHECKING:
    from apps.inference.reranker.engines import LocalRerankerEngine

pytestmark = pytest.mark.inference_cpu


def _engine() -> tuple[LocalRerankerEngine, str]:
    from apps.inference.reranker.engines import LocalRerankerEngine

    cfg = InferenceInfraConfig(backend="placeholder", max_passages=2)
    engine = LocalRerankerEngine(cfg, ModelCatalog.from_seed(cfg))
    engine.setup(None)
    return engine, cfg.rerank_models[0].api_model_id


def test_placeholder_scores_length_matches_passages() -> None:
    scores = placeholder_rerank_scores("a b", ["a", "b c", "x"])
    assert {"scores": scores, "len": len(scores)} == {"scores": [1.0, 1.0, 0.0], "len": 3}


def test_engine_rerank_empty_passages() -> None:
    eng, model = _engine()
    assert eng.rerank("q", [], model).model_dump() == {"scores": []}


def test_engine_rerank_too_many_passages_422() -> None:
    eng, model = _engine()
    with pytest.raises(WsCommandError) as ei:
        _ = eng.rerank("q", ["a", "b", "c"], model)
    assert {"code": ei.value.code, "reason": ei.value.error_params["reason"]} == {
        "code": "unprocessable",
        "reason": "too_many_passages",
    }


def test_engine_rerank_matches_client_contract() -> None:
    eng, model = _engine()
    out = eng.rerank("hello world", ["hello", "bye"], model)
    assert out.model_dump() == {"scores": [1.0, 0.0]}


def test_parse_rerank_body_valid() -> None:
    d = RerankQueryPassagesRequest.model_validate({"query": "q", "passages": ["a", "b"]})
    assert d.model_dump(exclude_none=True) == {"query": "q", "passages": ["a", "b"]}


def test_parse_rerank_body_extra_field_forbidden() -> None:
    with pytest.raises(ValueError):
        RerankQueryPassagesRequest.model_validate({"query": "q", "passages": [], "extra": 1})


def test_parse_rerank_body_not_object() -> None:
    with pytest.raises(ValueError):
        RerankQueryPassagesRequest.model_validate([])
