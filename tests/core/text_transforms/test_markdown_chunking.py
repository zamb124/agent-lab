"""Чанки для платформенного Markdown formatter."""

from __future__ import annotations

import pytest

from core.text_transforms.chunking import split_text_into_markdown_chunks


def test_split_single_chunk_under_limit() -> None:
    t = "hello\n\nworld"
    assert split_text_into_markdown_chunks(t, 1000) == [t]


def test_split_multiple_chunks_respects_paragraph_boundary() -> None:
    parts = ["a" * 100, "b" * 100]
    body = "\n\n".join(parts)
    chunks = split_text_into_markdown_chunks(body, 150)
    assert len(chunks) >= 2
    assert all(c.strip() for c in chunks)


def test_split_invalid_max_raises() -> None:
    with pytest.raises(ValueError):
        split_text_into_markdown_chunks("x", 0)


def test_fits_output_for_single_long_unicode_line() -> None:
    from core.llm_context import TiktokenTokenCounter

    counter = TiktokenTokenCounter()
    source = "Статья🌿#2026" * 130
    chunks = split_text_into_markdown_chunks(source, 4096, fits=lambda part: counter.count_text(part) <= 120)
    assert len(chunks) > 1
    assert "".join(chunks) == source
    assert all(0 < counter.count_text(chunk) <= 120 for chunk in chunks)
    with pytest.raises(ValueError, match="no room"):
        split_text_into_markdown_chunks(source, 4096, fits=lambda _: False)


@pytest.mark.parametrize("fence", ["```", "~~~~", "````"])
def test_code_tables_and_links_are_exact_and_do_not_consume_generation_budget(fence: str) -> None:
    from core.text_transforms.chunking import plan_markdown

    code = fence + "python\r\n" + "print('x')\r\n" * 800 + fence + "\r\n"
    table = "| Key | Value |\n| :--- | ---: |\n" + "| 東京 | 40 |\n" * 1000
    links = "[data](https://example.org/" + "x" * 300 + ")\n"
    text = "Before\n" + code + table + links + "After"
    sections = plan_markdown(text, 20, fits=None, max_calls=2, whole=False)
    assert [chunk for section in sections for chunk in section.chunks] == ["Before", "After"]
    assert "".join(section.literal + "<join>".join(section.chunks) for section in sections) == text
    assert sum(len(s.chunks) for s in plan_markdown(code, 1, fits=None, max_calls=1, whole=True)) == 0


@pytest.mark.parametrize("text", ["```python\ncode", "~~~\n```", "````\n```", "~~~\n~~~text"])
def test_never_accept_unclosed_markdown(text: str) -> None:
    from core.text_transforms.chunking import validate_markdown

    with pytest.raises(ValueError, match="Unclosed"):
        validate_markdown(text)


@pytest.mark.parametrize(("whole", "limit", "reason"), [(True, 5, "document_whole"), (False, 1, "document_calls")])
def test_markdown_budget_applies_across_sections(whole: bool, limit: int, reason: str) -> None:
    from core.llm_context import LLMContextBudgetError
    from core.text_transforms.chunking import plan_markdown

    with pytest.raises(LLMContextBudgetError) as error:
        _ = plan_markdown("before\n```\ncode\n```\nafter", 100, fits=None, max_calls=limit, whole=whole)
    assert error.value.code == reason


@pytest.mark.asyncio
async def test_markdown_joins_only_model_parts_and_validates_each_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.clients.llm.runtime import setup_mock_responses
    from core.config import get_settings
    from core.text_transforms import TextTransformService
    from tests.fixtures.llm_runtime import capability_turn, make_test_llm_runtime

    monkeypatch.setattr(get_settings().text_transforms, "markdown_max_chunk_chars", 512)
    monkeypatch.setattr(get_settings().text_transforms, "markdown_chunk_join", "\n---\n")
    model = setup_mock_responses(response_queue=["```markdown\n# First\n```", "Second", "Third", "```py\nunclosed"])
    service = TextTransformService(make_test_llm_runtime())
    block = "```python\nx = 42\n```"
    turn = capability_turn("text_transform")
    try:
        assert await service.format_markdown_with_stats(block, turn=turn) == (block, 0)
        rendered, calls = await service.format_markdown_with_stats(
            "a" * 600 + "\n" + block + "\nlast", turn=turn,
        )
        assert calls == 3
        assert rendered == "# First\n---\nSecond\n" + block + "\nThird"
        with pytest.raises(ValueError, match="Unclosed"):
            _ = await service.format_markdown("Bad result", turn=turn)
    finally:
        model.reset()


@pytest.mark.asyncio
async def test_private_transforms_never_join_a_truncated_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.clients.llm.runtime import setup_mock_responses
    from core.config import get_settings
    from core.text_transforms import TextTransformService
    from tests.fixtures.llm_runtime import capability_turn, make_test_llm_runtime

    monkeypatch.setattr(get_settings().text_transforms, "markdown_chunk_join", "\n")
    model = setup_mock_responses(response_queue=[
        {"type": "text", "content": "DISCARD", "finish_reason": "length"}, "Left", "Right",
        {"type": "text", "content": "DISCARD", "finish_reason": "length"}, "One", "Two", "Both",
    ])
    service = TextTransformService(make_test_llm_runtime())
    try:
        block = "```python\nx = 42\n```"
        source = "alpha beta gamma delta " * 9
        formatted, calls = await service.format_markdown_with_stats(
            source + "\n" + block, turn=capability_turn("text_transform"),
        )
        assert calls == 3 and formatted == "Left\nRight \n" + block
        session = await service.summary_session()
        before = session.remaining
        assert await session.summarize(
            source, session.plan(source, "Summarize"), turn=capability_turn("text_transform"),
        ) == "Both"
        assert before - session.remaining == 4
    finally:
        model.reset()
