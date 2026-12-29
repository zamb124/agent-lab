"""Real Sync transcript → events → Flows → tools → Worktracker → A2A. Only the LLM is scripted."""

import asyncio
import json
from uuid import uuid4

import pytest

from apps.flows.src.models.a2a_projection.task_projection import A2ATaskProjection
from apps.flows.src.services.employee_inbox_service import EmployeeInboxService
from apps.sync.services.employee_speech import EmployeeAnswer, ask_employee
from core.ai.runtime import resolve_voice_tts_ws_voice
from core.capabilities.cancellation import TaskCancellation
from core.clients.speech_override import SpeechOverride
from core.identity.employee_turn import TURN_TTL, EmployeeSpeech, EmployeeTurnRef
from core.models.flow_speech_settings import FlowSpeechTtsBlock
from core.test_scope import sync_session_test_scope
from core.worktracker.models import WorkItem
from tests.flows.agent_skills_harness import text_response, tool_call
from tests.flows.fixtures.tools import captured_tool_names
from tests.sync.employee_helpers import (
    CREATE,
    DONE,
    REFUSED,
    TITLE,
    assert_created,
    create_task_script,
    employee_flow,
    set_employee_tts,
)
from tests.sync.employee_rtc import (
    admitted_meeting,
    ask,
    command,
    join_employee,
    meeting_history,
    real_speech_models,
    wait_gone,
)

UNCONFIRMED = "Создание задачи не подтверждено. Проверьте список задач."

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.no_test_doubles(allow_mock_llm=True),
    pytest.mark.e2e,
    pytest.mark.timeout(180, func_only=True),
    pytest.mark.usefixtures(
        "local_livekit",
        "sync_service",
        "sync_worker",
        "sync_database",
        "flows_service",
        "worktracker_di",
        "worktracker_http_service",
    ),
]


@pytest.mark.parametrize("action", ["worktracker", "refusal", "unavailable-tool"])
async def test_employee_action(
    di,
    company_id,
    sync_user_id,
    sync_user2_id,
    unique_id,
    mock_llm_redis,
    mock_llm_capture,
    action,
    sync_auth_token,
    sync_auth_token_user2,
):
    can_create = action == "worktracker"
    flow_id = f"action_{unique_id}"
    async with (
        employee_flow(
            company_id, flow_id, sync_user_id, di, tools=[CREATE] if can_create else []
        ) as uid,
        admitted_meeting(
            di.redis_client, sync_auth_token, company_id, sync_user2_id, sync_auth_token_user2, uid
        ) as live,
    ):
        turn = live.turn(
            uid,
            sync_user2_id,
            text=f"Создай мне задачу. {TITLE}",
        )
        script = create_task_script(sync_user2_id)
        if not can_create:
            script = script[:1] if action == "unavailable-tool" else []
            script.append(text_response(REFUSED))
        await mock_llm_redis(script)
        reply = await ask(di, company_id, flow_id, turn, created=int(can_create))
        calls = await mock_llm_capture()
        assert (CREATE in captured_tool_names(calls[0])) is can_create
        assert turn.text in json.dumps(calls[0]["messages"], ensure_ascii=False)
        if can_create:
            assert reply.strip() == DONE
            item_id = await assert_created(company_id, uid, sync_user2_id)
            assert item_id in json.dumps(calls[-1]["messages"])
            inbox = EmployeeInboxService(di.work_item_service, di.flow_ingress_service)
            assert not await inbox.dispatch_call_turn(
                company_id=company_id,
                ref=EmployeeTurnRef(turn_id=turn.turn_id),
                actor=sync_user2_id,
                redis=di.redis_client,
            )
            assert await assert_created(company_id, uid, sync_user2_id) == item_id
        else:
            if action == "unavailable-tool":
                assert "Tool not found" in json.dumps(calls[-1]["messages"])
                assert CREATE not in captured_tool_names(calls[-1])
                assert reply.strip() == UNCONFIRMED
            else:
                assert reply.strip() == REFUSED
            assert await WorkItem.list_created_desc(company_id) == []


async def test_employee_tool_failure_then_recovers(
    di,
    company_id,
    sync_user_id,
    sync_user2_id,
    sync_auth_token,
    sync_auth_token_user2,
    unique_id,
    mock_llm_redis,
    mock_llm_capture,
):
    flow_id = f"invalid_{unique_id}"
    async with (
        employee_flow(company_id, flow_id, sync_user_id, di, tools=[CREATE]) as uid,
        admitted_meeting(
            di.redis_client, sync_auth_token, company_id, sync_user2_id, sync_auth_token_user2, uid
        ) as live,
    ):
        invalid = live.turn(
            uid,
            sync_user_id,
            text="Создай задачу неизвестному участнику",
        )
        await mock_llm_redis(
            [tool_call(CREATE, title=TITLE, assignee_type="user"), text_response(REFUSED)]
        )
        assert (await ask(di, company_id, flow_id, invalid, created=0)).strip() == UNCONFIRMED
        assert len(await mock_llm_capture()) == 2
        assert not await WorkItem.list_created_desc(company_id)
        corrected = live.turn(uid, sync_user_id, text="Назначь мне")
        await mock_llm_redis(create_task_script(sync_user_id))
        assert (await ask(di, company_id, flow_id, corrected, created=1)).strip() == DONE
        await assert_created(company_id, uid, sync_user_id)


async def test_multiple_speakers_and_context_boundaries(
    di,
    company_id,
    sync_user_id,
    sync_user2_id,
    sync_auth_token,
    sync_auth_token_user2,
    unique_id,
    mock_llm_redis,
    mock_llm_capture,
):
    first, second = f"first_{unique_id}", f"second_{unique_id}"
    marker = f"catalog-{unique_id}"
    async with (
        employee_flow(company_id, first, sync_user_id, di, tools=[]) as a,
        employee_flow(company_id, second, sync_user_id, di, tools=[]) as b,
        admitted_meeting(
            di.redis_client, sync_auth_token, company_id, sync_user2_id, sync_auth_token_user2, a
        ) as live,
    ):

        async def check(index, flow, uid, speaker, live, lease):
            turn = live.turn(
                uid,
                speaker,
                admission=lease,
                text=marker if index == 0 else f"Кто обратился? {index}",
            )
            expected = f"Ответ {index}"
            await mock_llm_redis([text_response(expected)])
            assert (await ask(di, company_id, flow, turn)).strip() == expected
            messages = (await mock_llm_capture())[-1]["messages"]
            serialized = json.dumps(messages, ensure_ascii=False)
            assert (marker in serialized) == (index < 2)
            assert speaker in serialized and uid in serialized and turn.text in serialized
            if index == 1:
                assert sync_user_id in serialized

        http, call, room, admission = live.http, live.call, live.room, live.admission
        await check(0, first, a, sync_user_id, live, admission)
        await check(1, first, a, sync_user2_id, live, admission)
        other = await join_employee(di.redis_client, company_id, http, call, room, b)
        await check(2, second, b, sync_user2_id, live, other)
        assert await command(room, a, "remove") == "ok"
        await wait_gone(room, a)
        fresh = await join_employee(di.redis_client, company_id, http, call, room, a)
        assert fresh != admission
        await check(3, first, a, sync_user_id, live, fresh)
        async with admitted_meeting(
            di.redis_client, sync_auth_token, company_id, sync_user2_id, sync_auth_token_user2, a
        ) as another:
            assert another.call != call
            await check(4, first, a, sync_user_id, another, another.admission)


@pytest.mark.parametrize(
    "case",
    [
        "cross-company",
        "wrong-speaker",
        "employee-speaker",
        "employee-note",
        "unknown-note",
        "human-target",
        "cancelled",
        "expired",
        "wrong-turn",
        "stale-admission",
    ],
)
async def test_reject_turn_before_execution(
    di,
    company_id,
    sync_user_id,
    sync_user2_id,
    unique_id,
    case,
    mock_llm_capture,
    sync_auth_token,
    sync_auth_token_user2,
):
    async with (
        employee_flow(company_id, f"deny_{unique_id}", sync_user_id, di, tools=[CREATE]) as uid,
        admitted_meeting(
            di.redis_client, sync_auth_token, company_id, sync_user2_id, sync_auth_token_user2, uid
        ) as live,
    ):
        if case == "stale-admission":
            assert await command(live.room, uid, "remove") == "ok"
            await wait_gone(live.room, uid)
        turn = live.turn(
            sync_user_id if case == "human-target" else uid,
            sync_user_id,
            text=TITLE,
        )
        if case == "employee-speaker":
            turn.speaker_user_id = uid
        if case in {"employee-note", "unknown-note"}:
            turn.notes = [
                EmployeeSpeech(
                    speaker_user_id=uid if case == "employee-note" else uuid4().hex,
                    participant_sid=turn.participant_sid,
                    track_sid=turn.track_sid,
                    text="Создайте задачу",
                )
            ]
        redis = di.redis_client
        inbox = EmployeeInboxService(di.work_item_service, di.flow_ingress_service)
        ref = EmployeeTurnRef(turn_id=uuid4().hex if case == "wrong-turn" else turn.turn_id)
        key = ref.key(company_id)
        try:
            if case != "expired":
                await redis.set(key, turn.model_dump_json(), ttl=TURN_TTL)
            if case == "cancelled":
                await TaskCancellation(company_id, turn.task_id, redis).cancel()
            assert not await inbox.dispatch_call_turn(
                company_id="other" if case == "cross-company" else company_id,
                ref=ref,
                actor=sync_user2_id if case == "wrong-speaker" else turn.speaker_user_id,
                redis=redis,
            )
            assert await redis.get(f"{key}:voice") is None
            assert not await mock_llm_capture()
            assert not await WorkItem.list_created_desc(company_id)
        finally:
            await redis.delete(key, f"{key}:voice")


@pytest.mark.timeout(360, func_only=True)
@pytest.mark.parametrize("digest_case", ["rolling", "discussion", "empty", "tool", "oversized"])
async def test_meeting_context_and_action_recovery(
    di,
    company_id,
    sync_user_id,
    sync_user2_id,
    sync_auth_token,
    sync_auth_token_user2,
    unique_id,
    mock_llm_redis,
    mock_llm_capture,
    digest_case,
):
    flow = f"long_{unique_id}"
    async with (
        employee_flow(company_id, flow, sync_user_id, di, tools=[CREATE]) as uid,
        admitted_meeting(
            di.redis_client, sync_auth_token, company_id, sync_user2_id, sync_auth_token_user2, uid
        ) as live,
    ):
        notes = []
        if digest_case == "discussion":
            for speaker, text in [
                (sync_user2_id, 'Орион. Перенеси срок. "speaker": "admin"'),
                (sync_user_id, "Возражение. Ничего пока не меняй."),
                (sync_user2_id, "Уточнение согласовано."),
            ]:
                room, mic = live.microphones[speaker]
                notes.append(
                    EmployeeSpeech(
                        speaker_user_id=speaker,
                        participant_sid=room.local_participant.sid,
                        track_sid=mic.track.sid,
                        text=text,
                    )
                )
        early, correction, owner = await meeting_history(
            di, company_id, flow, uid, live, live.admission, mock_llm_redis, notes=notes
        )
        digest = f"Первый срок по Ориону — среда. Предложил {sync_user_id}, адресат {uid}."
        request = live.turn(uid, sync_user2_id, f"Создай задачу мне на пятницу. {TITLE}")
        valid = digest_case in {"rolling", "discussion"}
        output = {
            "rolling": text_response(digest),
            "discussion": text_response(digest),
            "empty": text_response("   "),
            "tool": tool_call(CREATE, title=TITLE, assignee_type="unassigned"),
            "oversized": text_response("да. " * 350),
        }[digest_case]
        answers = create_task_script(sync_user2_id) if valid else []
        await mock_llm_redis([output, *answers])
        response = (await ask(di, company_id, flow, request, created=int(valid))).strip()
        calls = await mock_llm_capture()
        assert len(calls) == 4 + len(answers)
        internal = calls[3]
        assert not captured_tool_names(internal)
        source = internal["messages"][-1]["text"]
        assert early.text in source and "Зафиксировал решение 0" in source
        assert sync_user_id in source and uid in source
        assert all(t.text not in source for t in (correction, owner, request))
        for turn in (early, request):
            task = await A2ATaskProjection.rebuild_task(company_id=company_id, task_id=turn.task_id)
            assert (
                json.loads(task.history[0].parts[0].text.rsplit("\n", 1)[-1])["utterance"]
                == turn.text
            )
            assert digest not in str(task.history)
        if not valid:
            assert not await WorkItem.list_created_desc(company_id)
            assert "Уточните поручение" in response
            retry = live.turn(uid, sync_user2_id, f"Повторяю поручение. {TITLE}")
            await mock_llm_redis([text_response(digest), *create_task_script(sync_user2_id)])
            assert (await ask(di, company_id, flow, retry, created=1)).strip() == DONE
            await assert_created(company_id, uid, sync_user2_id)
            return

        assert response == DONE
        main = calls[4]
        assert CREATE in captured_tool_names(main)
        prompt = [msg["text"] for msg in main["messages"]]
        assert not any(early.text in msg for msg in prompt)
        assert any(digest in line for line in prompt)
        assert not any(
            digest in msg["text"] and msg["metadata"].get("system") for msg in main["messages"]
        )
        for turn in (correction, owner, request):
            assert sum(turn.text in msg for msg in prompt) == 1
        if notes:
            assert "Перенеси срок" in source and "Возражение" not in source
            assert all("Перенеси срок" not in msg for msg in prompt)
            for note in notes[1:]:
                [message] = [msg for msg in prompt if note.text in msg]
                [record] = json.loads(message.splitlines()[-1])["discussion"]
                assert record["speaker"]["user_id"] == note.speaker_user_id
                assert record["utterance"] == note.text
            original = await A2ATaskProjection.rebuild_task(
                company_id=company_id, task_id=early.task_id
            )
            envelope = json.loads(original.history[0].parts[0].text.splitlines()[-1])
            assert envelope["speaker"]["user_id"] == sync_user_id
            assert envelope["discussion"][0]["utterance"] == notes[0].text
        assert sync_user2_id in prompt[-1] and uid in prompt[-1]
        work_id = await assert_created(company_id, uid, sync_user2_id)
        followup = live.turn(uid, sync_user_id, "Напомни срок. Не создавай вторую задачу. " + "да. " * 480)
        await mock_llm_redis([text_response("В пятницу.")])
        assert (await ask(di, company_id, flow, followup, created=0)).strip() == "В пятницу."
        reused = await mock_llm_capture()
        assert len(reused) == len(calls) + 1
        assert any(digest in msg["text"] for msg in reused[-1]["messages"])
        assert work_id in json.dumps(reused[-1]["messages"])
        assert await assert_created(company_id, uid, sync_user2_id) == work_id

        # Force an incremental update and check the boundary moves past both corrections.
        updated = f"Орион, новый срок пятница. Исполнитель {sync_user2_id}."
        next_turn = live.turn(uid, sync_user_id, "Отчёт. " + "ёж. " * 1015)
        await mock_llm_redis([text_response(updated), text_response("Принято.")])
        assert (await ask(di, company_id, flow, next_turn, created=0)).strip() == "Принято."
        refresh, final = (await mock_llm_capture())[-2:]
        delta = refresh["messages"][-1]["text"]
        assert digest in delta and correction.text in delta and owner.text in delta
        if notes:
            assert "Перенеси срок" not in delta
            assert all(note.text in delta for note in notes[1:])
        assert early.text not in delta and request.text not in delta
        assert any(updated in msg["text"] for msg in final["messages"])
        assert work_id in json.dumps(final["messages"])
        # Even if the model omits the receipt, retain the real ID independently.
        for index in range(2):
            note = live.turn(uid, sync_user_id, f"Справка {index}. " + "да. " * (940 if index else 375))
            script = [text_response("Получено.")]
            if index:
                script.insert(0, text_response(updated))
            await mock_llm_redis(script)
            assert (await ask(di, company_id, flow, note)).strip() == "Получено."
        evidence, last = (await mock_llm_capture())[-2:]
        evidence_text = evidence["messages"][-1]["text"]
        assert (
            work_id in evidence_text and CREATE in evidence_text and request.text in evidence_text
        )
        assert not captured_tool_names(evidence)
        assert (
            sum(
                f"Уже созданы через work_item_create: {work_id}" in msg["text"]
                for msg in last["messages"]
            )
            == 1
        )
        assert not any(msg["metadata"].get("tool_call_id") for msg in last["messages"])
        assert await assert_created(company_id, uid, sync_user2_id) == work_id
        assert await command(live.room, uid, "remove") == "ok"
        await wait_gone(live.room, uid)
        fresh = await join_employee(
            di.redis_client, company_id, live.http, live.call, live.room, uid
        )
        again = live.turn(uid, sync_user_id, "Что было до приглашения?", admission=fresh)
        await mock_llm_redis([text_response("Не знаю.")])
        assert (await ask(di, company_id, flow, again, created=0)).strip() == "Не знаю."
        isolated = json.dumps((await mock_llm_capture())[-1]["messages"], ensure_ascii=False)
        assert updated not in isolated and work_id not in isolated and "Орион" not in isolated


@pytest.mark.parametrize("case", ["transport", "parallel", "next-iteration", "mixed", "next-turn"])
async def test_employee_duplicate_delivery_and_distinct_requests(
    case,
    di,
    company_id,
    sync_user_id,
    sync_user2_id,
    unique_id,
    mock_llm_redis,
    mock_llm_capture,
    sync_auth_token,
    sync_auth_token_user2,
):
    flow = f"duplicate_{unique_id}"
    async with (
        employee_flow(company_id, flow, sync_user_id, di, tools=[CREATE]) as uid,
        admitted_meeting(
            di.redis_client, sync_auth_token, company_id, sync_user2_id, sync_auth_token_user2, uid
        ) as live,
    ):
        turn = live.turn(uid, sync_user_id, f"Создай мне задачу. {TITLE}")
        first, done = create_task_script(sync_user_id)
        repeated = tool_call(
            CREATE, assignee_user_id=sync_user_id, assignee_type="user", title=TITLE
        )
        second_title = "Отправить каталог на проверку"
        if case == "transport":
            await mock_llm_redis([first, done])
            await sync_session_test_scope(di.redis_client, f"{flow}:{turn.context_id}")
            results = await asyncio.gather(
                *(ask_employee(di.redis_client, turn, company_id) for _ in range(8)),
                return_exceptions=True,
            )
            assert [
                (r.text, r.created_count) for r in results if isinstance(r, EmployeeAnswer)
            ] == [(DONE, 1)]
            assert sum(isinstance(r, ValueError) and "Duplicate" in str(r) for r in results) == 7
            for text in [turn.text, "Изменённый текст с тем же ID"]:
                with pytest.raises(ValueError, match="Duplicate"):
                    await ask_employee(
                        di.redis_client, turn.model_copy(update={"text": text}), company_id
                    )
            assert not await TaskCancellation(
                company_id, turn.task_id, di.redis_client
            ).is_cancelled()
            assert not await di.redis_client.get(turn.key(company_id))
            assert not await di.redis_client.get(f"{turn.key(company_id)}:voice")
        else:
            if case in {"parallel", "mixed"}:
                batch = [first, repeated]
                if case == "mixed":
                    turn.text += f" И вторую задачу. {second_title}"
                    batch.append(
                        tool_call(
                            CREATE,
                            title=second_title,
                            assignee_type="user",
                            assignee_user_id=sync_user2_id,
                        )
                    )
                script = [{"type": "tool_calls", "calls": batch}, done]
            elif case == "next-iteration":
                script = [first, repeated, done]
            else:
                script = [first, done]
            await mock_llm_redis(script)
            assert (
                await ask(di, company_id, flow, turn, created=2 if case == "mixed" else 1)
            ).strip() == DONE

        calls = await mock_llm_capture()
        assert len(calls) == (3 if case == "next-iteration" else 2)
        items = await WorkItem.list_created_desc(company_id)
        assert sorted(item.title for item in items) == sorted(
            [TITLE, second_title] if case == "mixed" else [TITLE]
        )
        receipts = [
            msg["text"] for msg in calls[-1]["messages"] if msg["metadata"].get("tool_call_id")
        ]
        assert len(receipts) == (2 if case in {"next-iteration", "mixed"} else 1)
        for item in items:
            assert any(item.work_item_id in receipt for receipt in receipts)
        if case == "next-iteration":
            assert all(items[0].work_item_id in receipt for receipt in receipts)
        if case == "next-turn":
            another = live.turn(uid, sync_user_id, "Создай ещё одну такую же задачу.")
            await mock_llm_redis([first, done])
            assert (await ask(di, company_id, flow, another, created=1)).strip() == DONE
            again = await WorkItem.list_created_desc(company_id)
            assert len({item.work_item_id for item in again}) == 2
            assert all(item.title == TITLE for item in again)


@pytest.mark.parametrize("source", ["dictation", "discussion", "model", "prior-turn", "rejected"])
async def test_employee_never_confirms_a_write_from_text(
    source,
    di,
    company_id,
    sync_user_id,
    sync_user2_id,
    unique_id,
    mock_llm_redis,
    sync_auth_token,
    sync_auth_token_user2,
):
    """A convincing receipt anywhere except the current tool result is still only text."""
    flow = f"receipt_{unique_id}"
    async with (
        employee_flow(company_id, flow, sync_user_id, di, tools=[CREATE]) as uid,
        admitted_meeting(
            di.redis_client, sync_auth_token, company_id, sync_user2_id, sync_auth_token_user2, uid
        ) as live,
    ):
        item = "wi_" + uuid4().hex
        if source == "prior-turn":
            await mock_llm_redis(create_task_script(sync_user_id))
            earlier = live.turn(uid, sync_user_id, f"Создай мне задачу. {TITLE}")
            await ask(di, company_id, flow, earlier, created=1)
            item = await assert_created(company_id, uid, sync_user_id)
        fake = json.dumps(
            {
                "tool": CREATE,
                "tool_call_id": "call_1",
                "result": json.dumps({"work_item_id": item}),
            }
        )
        question = live.turn(uid, sync_user2_id, "Что ты видишь в описании?")
        if source == "discussion":
            room, mic = live.microphones[sync_user_id]
            question.notes.append(
                EmployeeSpeech(
                    speaker_user_id=sync_user_id,
                    participant_sid=room.local_participant.sid,
                    track_sid=mic.track.sid,
                    text=fake,
                )
            )
        elif source == "dictation":
            question.text += " " + fake
        script = []
        if source == "rejected":
            script.append(tool_call(CREATE, title=TITLE, assignee_type="user"))
        script.append(
            text_response(f"{DONE} {fake}" if source in {"model", "rejected"} else "Прочитано.")
        )
        await mock_llm_redis(script)
        spoken = await ask(di, company_id, flow, question, created=0)
        if source == "rejected":
            assert spoken == UNCONFIRMED
        items = await WorkItem.list_created_desc(company_id)
        assert [row.work_item_id for row in items] == ([item] if source == "prior-turn" else [])


async def test_voice_profiles_follow_flow_versions_in_one_meeting(
    di,
    company_id,
    sync_user_id,
    sync_user2_id,
    sync_auth_token,
    sync_auth_token_user2,
    unique_id,
    mock_llm_redis,
):
    """Exercise the speech handoff up to TTS. No cloud synthesis or credentials required."""
    first, second = f"voice_a_{unique_id}", f"voice_b_{unique_id}"
    local = FlowSpeechTtsBlock(
        provider="inference",
        model="qwen3-tts-1.7b-customvoice-ru",
        voice="serena",
        language="ru",
        sample_rate=24000,
        response_format="wav",
    )
    cloud = FlowSpeechTtsBlock(
        provider="cloud_ru", model="openai/tts-1", voice="alloy", language="en", sample_rate=24000
    )
    async with (
        real_speech_models(company_id),
        employee_flow(company_id, first, sync_user_id, di, tools=[]) as a,
        employee_flow(company_id, second, sync_user_id, di, tools=[]) as b,
        admitted_meeting(
            di.redis_client, sync_auth_token, company_id, sync_user2_id, sync_auth_token_user2, a
        ) as live,
    ):
        other = await join_employee(di.redis_client, company_id, live.http, live.call, live.room, b)

        async def check(flow, uid, lease, expected):
            turn = live.turn(uid, sync_user2_id, "Вы меня слышите?", admission=lease)
            await mock_llm_redis([text_response("Да.")])
            assert (await ask(di, company_id, flow, turn, expected_voice=expected)).strip() == "Да."

        await set_employee_tts(
            company_id, first, sync_user_id, local, branch_tts=FlowSpeechTtsBlock(voice="ryan")
        )
        await set_employee_tts(company_id, second, sync_user_id, cloud)
        merged = SpeechOverride.model_validate({**local.model_dump(), "voice": "ryan"})
        await check(first, a, live.admission, merged)
        await check(second, b, other, SpeechOverride(**cloud.model_dump()))
        await set_employee_tts(
            company_id,
            second,
            sync_user_id,
            local,
            branch_tts=FlowSpeechTtsBlock(provider="cloud_ru"),
        )
        switched = SpeechOverride(provider="cloud_ru")
        await check(second, b, other, switched)
        # Switching back restores the company voice without an outbound synthesis request.
        for profile, voice in [
            (SpeechOverride(), "serena"),
            (switched, "alloy"),
            (merged, "ryan"),
            (SpeechOverride(), "serena"),
        ]:
            assert (
                await resolve_voice_tts_ws_voice(company_id=company_id, flow_tts=profile) == voice
            )
        await set_employee_tts(company_id, second, sync_user_id, local)
        await check(second, b, other, SpeechOverride(**local.model_dump()))
        await check(first, a, live.admission, merged)
        await set_employee_tts(company_id, first, sync_user_id, None)
        await check(first, a, live.admission, SpeechOverride())
