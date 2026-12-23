"""MRL-усечение и паддинг до полной размерности для pgvector."""

import pytest

from core.ai.runtime import create_embedding_client_from_runtime
from tests.fixtures.billing import make_test_billing_service


@pytest.mark.parametrize("scale", [1.0, 1e200, 1e-200])
def test_mrl_pads_to_full_dimension_and_normalizes_prefix(scale: float) -> None:
    svc = create_embedding_client_from_runtime(
        billing_service=make_test_billing_service(),
        cost_origin="platform",
        provider="custom_openai_compatible",
        model="qwen/qwen3-embedding-0.6b",
        dimension=8,
        mrl_output_dimension=2,
    )
    svc._response_dimension = 8
    out = svc._truncate_vectors([[3.0 * scale, 4.0 * scale, 9.0, 9.0, 9.0, 9.0, 9.0, 9.0]])
    assert len(out) == 1
    vec = out[0]
    assert len(vec) == 8
    assert vec[:2] == pytest.approx([0.6, 0.8])
    prefix_norm = (vec[0] ** 2 + vec[1] ** 2) ** 0.5
    assert prefix_norm == pytest.approx(1.0)
    assert vec[2:] == [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]


def test_mrl_dense_vector_when_dimension_equals_prefix_length() -> None:
    svc = create_embedding_client_from_runtime(
        billing_service=make_test_billing_service(),
        cost_origin="platform",
        provider="custom_openai_compatible",
        model="qwen/qwen3-embedding-0.6b",
        dimension=4,
        mrl_output_dimension=4,
    )
    svc._response_dimension = 8
    out = svc._truncate_vectors([[3.0, 4.0, 9.0, 9.0, 1.0, 1.0, 1.0, 1.0]])
    assert len(out) == 1
    vec = out[0]
    assert len(vec) == 4
    prefix_norm = sum(v * v for v in vec) ** 0.5
    assert prefix_norm == pytest.approx(1.0)


def test_get_embedding_dimension_returns_storage_column_size() -> None:
    svc = create_embedding_client_from_runtime(
        billing_service=make_test_billing_service(),
        cost_origin="platform",
        provider="custom_openai_compatible",
        model="qwen/qwen3-embedding-0.6b",
        dimension=1024,
        mrl_output_dimension=1024,
    )
    assert svc.get_embedding_dimension() == 1024


def test_mrl_padding_when_dimension_exceeds_prefix() -> None:
    svc = create_embedding_client_from_runtime(
        billing_service=make_test_billing_service(),
        cost_origin="platform",
        provider="custom_openai_compatible",
        model="qwen/qwen3-embedding-0.6b",
        dimension=4096,
        mrl_output_dimension=512,
    )
    svc._response_dimension = 4096
    src = [float(i % 11) * 0.01 for i in range(4096)]
    out = svc._truncate_vectors([src])
    assert len(out[0]) == 4096
    assert out[0][512:] == [0.0] * (4096 - 512)
