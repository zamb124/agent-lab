"""Exercise real token accounting and scoped Redis checkpoints with only MockLLM scripted."""

import asyncio
import json

import pytest
from a2a.helpers.proto_helpers import get_message_text

from core.clients.llm import MockLLM
from core.llm_context.dialogue import DialogueLine, dialogue_window

pytestmark = [pytest.mark.asyncio, pytest.mark.no_test_doubles(allow_mock_llm=True)]


@pytest.fixture
def dialogue_redis(di):
    return di.redis_client


@pytest.mark.parametrize("change", ["none", "speaker", "admission", "node", "company", "cache_off"])
async def test_checkpoint_scope(dialogue_redis, unique_id, change):
    llm = MockLLM().configure(response_queue=["first", "recomputed"])
    namespace = [unique_id, "company", "admission", "node"]
    lines = [
        DialogueLine("user", "speaker A"),
        DialogueLine("assistant", "срок " * 1200),
        DialogueLine("user", "correction"),
        DialogueLine("user", "owner"),
        DialogueLine("user", "request"),
    ]

    async def summarize(payload):
        return get_message_text(await llm.chat(payload))

    async def window():
        return await dialogue_window(
            lines,
            namespace=tuple(namespace),
            redis=dialogue_redis,
            summarize=summarize,
            through=2, chunk_tokens=4800, output_tokens=640,
            cache=change != "cache_off",
        )

    first = await window()
    assert first.start == 2 and first.digest == "first"
    if change == "speaker":
        lines[0] = DialogueLine("user", "speaker B")
    elif change in namespace:
        namespace[namespace.index(change)] += "-2"
    next_view = await window()
    assert next_view.digest == ("first" if change == "none" else "recomputed")
    assert next_view.start == 2


async def test_chunked_reduction_preserves_current_tool_round(dialogue_redis, unique_id):
    llm = MockLLM().configure(response_queue=["early", "middle", "complete"])
    lines = [DialogueLine("user", f"{index} " + "срок " * 1150) for index in range(3)] + [
        DialogueLine("user", "Текущий вопрос"),
        DialogueLine("assistant", "work_item_create"),
        DialogueLine("tool", "created"),
    ]
    inputs = []

    async def summarize(payload):
        inputs.append(json.loads(payload))
        return get_message_text(await llm.chat(payload))

    result = await dialogue_window(
        lines,
        namespace=(unique_id,),
        redis=dialogue_redis,
        summarize=summarize,
        through=3, chunk_tokens=4800, output_tokens=640,
        cache=True,
    )
    assert result.start == 3 and result.digest == "complete"
    assert [part["previous"] for part in inputs] == ["", "early", "middle"]
    assert [json.loads(part["dialogue"])[1] for part in inputs] == [line.text for line in lines[:3]]


async def test_oversized_turn_reassembled_after_partial_failure(dialogue_redis, unique_id):
    long_answer = "Отчёт. " * 2400 + "Конец отчёта."
    lines = [
        DialogueLine("user", "Первый вопрос"),
        DialogueLine("assistant", "Согласовано."),
        DialogueLine("user", "Второй вопрос"),
        DialogueLine("assistant", long_answer),
        DialogueLine("user", "Сколько страниц?"),
        DialogueLine("user", "Уточни автора."),
        DialogueLine("user", "Спасибо."),
    ]
    llm = MockLLM().configure(
        response_queue=["начало", "промежуточный", " "], default_response="готово"
    )
    requests = []

    async def summarize(payload):
        requests.append(json.loads(payload))
        return get_message_text(await llm.chat(payload))

    async def window():
        return await dialogue_window(
            lines,
            namespace=(unique_id,),
            redis=dialogue_redis,
            summarize=summarize,
            through=4, chunk_tokens=4800, output_tokens=640,
            cache=True,
        )

    assert (await window()).incomplete
    requests.clear()
    result = await window()
    assert result.start == 4 and result.digest == "готово"
    assert requests[0]["previous"] == "начало"
    rows = [json.loads(row) for request in requests for row in request["dialogue"].splitlines()]
    assert rows[0] == ["user", "Второй вопрос"]
    offset = 0
    for role, fragment, marker in rows[1:]:
        assert role == "assistant" and marker == {"part": offset}
        offset += len(fragment)
    assert "".join(row[1] for row in rows[1:]) == long_answer


async def test_whole_turn_checkpoint_before_tool_packet_failure(dialogue_redis, unique_id):
    lines = [
        DialogueLine("user", "Анна: первая тема"),
        DialogueLine("assistant", "да. " * 1500),
        DialogueLine("user", "Борис: создать задачу"),
        DialogueLine("assistant", "work_item_create"),
        DialogueLine("tool", "результат. " * 1500),
        DialogueLine("user", "срок изменён"),
        DialogueLine("user", "новый владелец"),
        DialogueLine("user", "какой срок?"),
    ]
    llm = MockLLM().configure(response_queue=["Анна", " ", "Анна и Борис"])
    requests = []

    async def summarize(payload):
        requests.append(json.loads(payload))
        return get_message_text(await llm.chat(payload))

    async def window():
        return await dialogue_window(
            lines,
            namespace=(unique_id,),
            redis=dialogue_redis,
            summarize=summarize,
            through=5, chunk_tokens=4800, output_tokens=640,
            cache=True,
        )

    assert (await window()).incomplete
    assert "Борис" not in requests[0]["dialogue"]
    result = await window()
    assert result.digest == "Анна и Борис" and result.start == 5
    assert len(requests) == 3 and requests[1] == requests[2]
    assert requests[2]["previous"] == "Анна"
    assert [json.loads(row) for row in requests[2]["dialogue"].splitlines()] == [
        [line.role, line.text] for line in lines[2:5]
    ]


async def test_thousand_exchanges_cover_every_line_and_reuse_the_prefix(dialogue_redis, unique_id):
    lines = [
        line
        for i in range(1000)
        for line in (
            DialogueLine("user", f"Участник {i % 3}, вопрос {i}. " + "Проверить сроки. " * 16),
            DialogueLine("assistant", f"Ответ {i}. " + "Согласовано. " * 8),
        )
    ]
    lines.append(DialogueLine("user", "Кто отвечает за выпуск?"))
    llm = MockLLM().configure(default_response="Сводка без действий.")
    consumed = packets = 0

    async def summarize(payload):
        nonlocal consumed, packets
        request = json.loads(payload)
        assert request["previous"] == ("Сводка без действий." if packets else "")
        for row in request["dialogue"].splitlines():
            assert json.loads(row) == [lines[consumed].role, lines[consumed].text]
            consumed += 1
        assert consumed % 2 == 0
        packets += 1
        return get_message_text(await llm.chat(payload))

    async def window():
        return await dialogue_window(
            lines,
            namespace=(unique_id,),
            redis=dialogue_redis,
            summarize=summarize,
            through=len(lines) - 5, chunk_tokens=4800, output_tokens=640,
            cache=True,
        )

    first = await window()
    assert not first.incomplete and packets > 10
    assert consumed == first.start == len(lines) - 5
    before = packets
    second = await window()
    assert second == first and packets == before


async def test_expanded_window_recovers_recent_correction_from_original_history(
    dialogue_redis, unique_id
):
    """An earlier small context must not permanently swallow a recent speaker's correction."""
    llm = MockLLM().configure(default_response="Срок в среду.")
    lines = [
        DialogueLine("user", "Первоначальный срок в среду. " + "срок " * 1150),
        DialogueLine("assistant", "Принято."),
        DialogueLine("user", "Перенесли на пятницу. " + "детали " * 850),
        DialogueLine("assistant", "Записал."),
        DialogueLine("user", "Исполнитель — Анна."),
        DialogueLine("assistant", "Понял."),
        DialogueLine("user", "Когда должна закончить Анна?"),
    ]
    inputs = []

    async def summarize(payload):
        inputs.append(json.loads(payload))
        return get_message_text(await llm.chat(payload))

    async def window(active_tokens):
        from core.llm_context.history import plan_history
        from core.llm_context.resolver import resolve_llm_context_policy
        from core.llm_context.token_counter import TiktokenTokenCounter

        windows = []

        async def reduce_history(job):
            view = await dialogue_window(
                lines, namespace=(unique_id,), redis=dialogue_redis, summarize=summarize,
                through=job.end, chunk_tokens=4800, output_tokens=job.max_tokens, cache=True,
            )
            windows.append(view)
            return view

        policy = resolve_llm_context_policy(node={
            "profile": "compact", "compaction": "force", "budget": {"active_window_tokens": active_tokens},
        })
        result = await plan_history(
            [{"role": line.role, "content": line.text} for line in lines],
            policy=policy, counter=TiktokenTokenCounter(), limit=active_tokens,
            fixed=0, summarize=reduce_history,
        )
        assert result.messages[-1]["content"] == lines[-1].text
        assert result.covered == windows[0].start
        return windows[0]

    small = await window(1700)
    assert small.start == 4 and not small.incomplete
    assert "Первоначальный" in inputs[0]["dialogue"] and "пятницу" not in inputs[0]["dialogue"]
    inputs.clear()
    assert await window(1700) == small
    assert not inputs
    expanded = await window(4700)
    assert expanded.start == 2 and not expanded.incomplete
    assert lines[expanded.start].text.startswith("Перенесли на пятницу")
    assert expanded.cache_hit and expanded.calls == 0
    assert await window(4700) == expanded
    assert await window(1700) == small
    assert not inputs


async def test_parallel_requests_share_only_completed_prefix(dialogue_redis, unique_id):
    lines = [DialogueLine("user", f"turn {i}") for i in range(5)]
    entered = asyncio.Event()
    proceed = asyncio.Event()
    payloads = []

    async def summarize(payload):
        payloads.append(json.loads(payload))
        entered.set()
        await proceed.wait()
        return f"digest {len(payloads)}"

    async def run(through):
        return await dialogue_window(
            lines, namespace=(unique_id,), redis=dialogue_redis, summarize=summarize,
            through=through, chunk_tokens=1024, output_tokens=256, cache=True,
        )

    async with asyncio.timeout(5):
        owner = asyncio.create_task(run(3))
        await entered.wait()
        waiter = asyncio.create_task(run(3))
        await asyncio.sleep(0.06)
        proceed.set()
        a, b = await asyncio.gather(owner, waiter)
        assert a.digest == b.digest == "digest 1"
        assert a.calls == 1 and not a.cache_hit
        assert b.calls == 0 and b.cache_hit
        assert (await run(2)).digest == "digest 2"
        assert (await run(2)).calls == 0
        assert (await run(3)).digest == "digest 1"
        assert (await run(4)).digest == "digest 3"
        assert payloads[-1]["previous"] == "digest 1"
        assert len(payloads) == 3


async def test_cancelled_owner_releases_lock_without_partial_checkpoint(dialogue_redis, unique_id):
    entered = asyncio.Event()
    finished = asyncio.Event()

    async def summarize(payload):
        assert not json.loads(payload)["previous"]
        entered.set()
        await finished.wait()
        return "done"

    async def run():
        return await dialogue_window(
            [DialogueLine("user", "before"), DialogueLine("user", "now")],
            namespace=(unique_id,), redis=dialogue_redis, summarize=summarize,
            through=1, chunk_tokens=1024, output_tokens=256, cache=True,
        )

    async with asyncio.timeout(4):
        owner = asyncio.create_task(run())
        await entered.wait()
        owner.cancel()
        with pytest.raises(asyncio.CancelledError):
            await owner
        finished.set()
        result = await run()
        assert result.calls == 1 and not result.cache_hit and result.digest == "done"
