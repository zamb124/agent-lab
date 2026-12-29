from core.clients.llm.logging import compute_llm_output_tokens_per_second


def test_compute_llm_output_tokens_per_second_uses_generation_phase() -> None:
    tps = compute_llm_output_tokens_per_second(
        output_tokens=100,
        duration_ms=5000.0,
        ttft_ms=1000.0,
    )
    assert tps == 25.0


def test_compute_llm_output_tokens_per_second_zero_output() -> None:
    tps = compute_llm_output_tokens_per_second(
        output_tokens=0,
        duration_ms=5000.0,
        ttft_ms=1000.0,
    )
    assert tps == 0.0


def test_engine_decode_timing_is_independent_of_transport_and_rejects_malformed_values() -> None:
    from core.clients.llm.logging import decode_metrics

    assert decode_metrics({"predicted_n": 84, "predicted_ms": 1000, "prompt_ms": 220, "other": "private"}) == {
        "llm.decode_tokens_per_second": 84, "llm.decode_ms": 1000, "llm.prefill_ms": 220,
    }
    assert compute_llm_output_tokens_per_second(output_tokens=84, duration_ms=22000, ttft_ms=1000) == 4
    for value in (0, True, None, "20", -1, float("inf"), float("nan")):
        assert decode_metrics({"predicted_n": 84, "predicted_ms": value}) == {}
        assert decode_metrics({"predicted_n": value, "predicted_ms": 1000}) == {}
