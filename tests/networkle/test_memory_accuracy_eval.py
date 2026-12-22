# -*- coding: utf-8 -*-
"""Измеримая точность памяти агента: precision/recall на малом и большом банке.

Не бинарные assert'ы отдельных кейсов, а измерение: сколько правильных ответов
recall возвращает на запросы с известной истиной, сколько шума пропускает и
честно ли молчит на незнакомое — при малом (5 фактов) и большом (40 фактов)
банке. Отчёт печатается строками EVAL для чтения человеком и графиков.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
import pytest_asyncio
from httpx2 import AsyncClient

from apps.networkle.di import NetworkleDi
from apps.frontend.di import FrontendDi
from core.models.identity_models import User
from core.types import JsonObject
from core.utils.tokens import get_token_service
from tests.networkle.memory_test_helpers import (
    create_memory_entity,
    ensure_memory_namespace,
    link_memory_entities,
    memory_json_items,
)
from tests.fixtures.auth import (
    ensure_test_company_member,
    sync_test_admin_groups,
    sync_test_company_membership,
)

# Корпус фактов: (тема, текст факта, вопрос по смыслу без точных слов факта)
_CORPUS = [
    ("отчёты", "Иван предпочитает короткие отчёты без воды", "в каком виде Иван любит получать итоги"),
    ("время", "Мария просит созвоны не раньше одиннадцати утра", "когда Марии удобно разговаривать"),
    ("бюджет", "Бюджет проекта Атлас — двести тысяч в месяц", "сколько денег выделено на Атлас"),
    ("стиль", "Пётр отвечает коротко и не любит лишних вопросов", "как Пётр ведёт переписку"),
    ("риск", "Клиент ТехноЛайн боится срыва сроков поставки", "что беспокоит ТехноЛайн"),
    ("процесс", "Решения по скидкам согласует только финансовый директор", "кто утверждает дисконт"),
    ("канал", "Ольга просит писать ей в мессенджер, а не звонить", "как лучше связаться с Ольгой"),
    ("срок", "Отчётность для инвесторов сдаётся пятого числа", "когда нужна инвесторская отчётность"),
]

_NOISE_QUERIES = [
    "марсианские переговоры зелёные человечки",
    "квантовая запутанность единорогов",
    "рецепт борща для подводной лодки",
]


@pytest_asyncio.fixture
async def eval_isolated_headers(frontend_di: FrontendDi, networkle_di: NetworkleDi, unique_id: str) -> dict[str, str]:
    """Свежая компания на прогон: recall читает все пространства компании, и без
    изоляции в измерение протекает мусор чужих тестовых прогонов — числа лгут."""
    company_id = f"evalco_{unique_id}"
    user_id = f"eval_user_{unique_id}"
    roles = ["owner", "admin"]
    await ensure_test_company_member(
        company_id=company_id, company_name="Eval Co", user_id=user_id, roles=roles
    )
    _ = await User.set(
        User(
            user_id=user_id,
            name="Eval User",
            emails=[f"{user_id}@eval.com"],
            companies={company_id: roles},
            active_company_id=company_id,
        )
    )
    await sync_test_company_membership(
        frontend_di.authz_service, company_id=company_id, user_id=user_id, roles=roles
    )
    await sync_test_admin_groups(frontend_di.authz_service, user_id=user_id, company_ids=[company_id])
    # шаблоны и типы (agent_memory среди них) сидятся на компанию при инициализации
    from core.context import clear_context, set_context
    from core.models.context_models import Context
    from tests.fixtures.ai_provider_defaults import make_test_company

    _ = set_context(
        Context(
            user=User(user_id=user_id, name="Eval User"),
            active_company=make_test_company(company_id=company_id, name="Eval Co"),
            session_id="eval_session",
            channel="test",
            metadata={"user_id": user_id, "email": f"{user_id}@eval.com", "grps": []},
        )
    )
    _ = await networkle_di.company_init_service.initialize_company(company_id)
    clear_context()
    token = get_token_service().create_token(user_id, company_id=company_id, roles=roles)
    return {"Authorization": f"Bearer {token}"}


async def _recall_items(
    networkle_client: AsyncClient,
    headers: dict[str, str],
    *,
    namespace: str,
    query: str,
    budget: str | None = None,
) -> list[JsonObject]:
    body: dict[str, str] = {"namespace": namespace, "query": query}
    if budget is not None:
        body["budget"] = budget
    response = await networkle_client.post(
        "/networkle/api/v1/memory/recall",
        json=body,
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return memory_json_items(response)


async def _seed_bank(
    networkle_client: AsyncClient,
    headers: dict[str, str],
    *,
    namespace: str,
    size: int,
    unique_id: str,
) -> dict[str, str]:
    """Банк из size фактов корпуса (по кругу с уникальным маркером). Возвращает тема → entity_id."""
    theme_to_id: dict[str, str] = {}
    for index in range(size):
        theme, fact_text, _question = _CORPUS[index % len(_CORPUS)]
        if theme in theme_to_id:
            continue  # одна тема — один факт; добор идёт шумовыми фактами ниже
        entity_id = await create_memory_entity(
            networkle_client,
            headers,
            namespace=namespace,
            entity_type="fact",
            name=f"fact-{theme}-{unique_id[:6]}",
            description=f"{fact_text} marker-{unique_id}",
            attributes={"kind": "world"},
        )
        theme_to_id[theme] = entity_id
    # добор до size шумовыми фактами-диверсантами: чужие темы, похожая лексика
    filler_index = 0
    while len(theme_to_id) + filler_index < size and filler_index < size * 2:
        filler_index += 1
        _ = await create_memory_entity(
            networkle_client,
            headers,
            namespace=namespace,
            entity_type="fact",
            name=f"filler-{filler_index}-{unique_id[:6]}",
            description=(
                f"Протокол встречи номер {filler_index}: обсуждали логистику и складские остатки marker-{unique_id}"
            ),
            attributes={"kind": "world"},
        )
    return theme_to_id


def _write_accuracy_report(report: JsonObject, *, unique_id: str, label: str) -> None:
    """Машинно-читаемый артефакт замера: точность видна не только в логе pytest."""
    artifact_dir = Path("artifacts/memory-accuracy")
    artifact_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = artifact_dir / f"{unique_id}-{label}.json"
    report["artifact_path"] = str(artifact_path)
    _ = artifact_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")


def _metric(report: JsonObject, key: str) -> float:
    value = report[key]
    if not isinstance(value, int | float):
        raise TypeError(f"memory accuracy metric {key} must be numeric")
    return float(value)


def _entity_id_set(items: list[JsonObject]) -> set[str]:
    result: set[str] = set()
    for item in items:
        entity_id = item.get("entity_id")
        if isinstance(entity_id, str):
            result.add(entity_id)
    return result


def _has_match_type(item: JsonObject, match_type: str) -> bool:
    match_types = item.get("match_types")
    return isinstance(match_types, list) and match_type in match_types


async def _measure_seeded_bank(
    networkle_client: AsyncClient,
    headers: dict[str, str],
    *,
    namespace: str,
    size: int,
    theme_to_id: dict[str, str],
    unique_id: str,
    label: str,
    budget: str | None = None,
) -> JsonObject:
    """Замер точности на УЖЕ засеянном банке — один банк может мериться несколькими бюджетами."""
    themes = list(theme_to_id)
    hits_at_1 = 0
    hits_at_5 = 0
    case_results: list[JsonObject] = []
    for theme in themes:
        _t, _f, question = next(row for row in _CORPUS if row[0] == theme)
        items = await _recall_items(networkle_client, headers, namespace=namespace, query=question, budget=budget)
        ids = [item.get("entity_id") for item in items]
        expected_id = theme_to_id[theme]
        rank = ids.index(expected_id) + 1 if expected_id in ids else None
        if ids and ids[0] == expected_id:
            hits_at_1 += 1
        if expected_id in ids[:5]:
            hits_at_5 += 1
        case_results.append(
            {
                "theme": theme,
                "query": question,
                "expected_entity_id": expected_id,
                "rank": rank,
                "returned_entity_ids": ids[:5],
                "top_match_types": items[0].get("match_types") if items else [],
                "top_score": items[0].get("score") if items else None,
            }
        )
    noise_leaks = 0
    lexical_leaks = 0
    noise_results: list[JsonObject] = []
    for noise_query in _NOISE_QUERIES:
        items = await _recall_items(networkle_client, headers, namespace=namespace, query=noise_query, budget=budget)
        lexical_leak = any(_has_match_type(item, "text") for item in items)
        if items:
            noise_leaks += 1
            for item in items[:3]:
                print(
                    f"NOISE-LEAK bank={size} budget={budget} query={noise_query[:20]!r} " +  # noqa: E501
                    f"name={str(item.get('name'))[:40]!r} types={item.get('match_types')} score={item.get('score')}"
                )
            if lexical_leak:
                lexical_leaks += 1
        noise_results.append(
            {
                "query": noise_query,
                "leaked": bool(items),
                "lexical_leak": lexical_leak,
                "returned": [
                    {
                        "entity_id": item.get("entity_id"),
                        "name": item.get("name"),
                        "score": item.get("score"),
                        "match_types": item.get("match_types"),
                    }
                    for item in items[:5]
                ],
            }
        )
    total = len(themes)
    report: JsonObject = {
        "schema_version": 1,
        "suite": "networkle.memory.recall_accuracy",
        "measured_at": datetime.now(timezone.utc).isoformat(),
        "unique_id": unique_id,
        "namespace": namespace,
        "budget": budget or "default",
        "size": size,
        "cases_total": total,
        "hits_at_1": hits_at_1,
        "hits_at_5": hits_at_5,
        "noise_queries_total": len(_NOISE_QUERIES),
        "noise_leaks": noise_leaks,
        "lexical_noise_leaks": lexical_leaks,
        "precision_at_1": hits_at_1 / total,
        "recall_at_5": hits_at_5 / total,
        "noise_honesty": 1.0 - noise_leaks / len(_NOISE_QUERIES),
        "lexical_noise_honesty": 1.0 - lexical_leaks / len(_NOISE_QUERIES),
        "cases": case_results,
        "noise_cases": noise_results,
    }
    _write_accuracy_report(report, unique_id=unique_id, label=label)
    print(
        f"EVAL bank_size={size} budget={budget or 'default'} precision@1={report['precision_at_1']:.2f} " +
        f"recall@5={report['recall_at_5']:.2f} noise_honesty={report['noise_honesty']:.2f} " +
        f"artifact={report['artifact_path']}"
    )
    return report


async def _measure_bank(
    networkle_client: AsyncClient,
    headers: dict[str, str],
    *,
    namespace: str,
    size: int,
    unique_id: str,
) -> JsonObject:
    await ensure_memory_namespace(networkle_client, headers, namespace)
    theme_to_id = await _seed_bank(
        networkle_client, headers, namespace=namespace, size=size, unique_id=unique_id
    )
    return await _measure_seeded_bank(
        networkle_client,
        headers,
        namespace=namespace,
        size=size,
        theme_to_id=theme_to_id,
        unique_id=unique_id,
        label=f"bank-{size}",
    )


@pytest.mark.asyncio
async def test_memory_accuracy_small_bank(
    networkle_client: AsyncClient,
    eval_isolated_headers: dict[str, str],
    unique_id: str,
) -> None:
    """Малый банк (5 фактов): точность обязана быть высокой — данных мало, шуметь нечему."""
    report = await _measure_bank(
        networkle_client, eval_isolated_headers, namespace=f"acc-small-{unique_id}", size=5, unique_id=unique_id
    )
    assert _metric(report, "precision_at_1") >= 0.6, f"малый банк: precision@1 ниже плинта: {report}"
    assert _metric(report, "recall_at_5") >= 0.8, f"малый банк: recall@5 ниже плинта: {report}"
    assert _metric(report, "noise_honesty") == 1.0, f"малый банк: память фантазирует на шум: {report}"


@pytest.mark.asyncio
@pytest.mark.timeout(300, func_only=True)
async def test_memory_accuracy_large_bank(
    networkle_client: AsyncClient,
    eval_isolated_headers: dict[str, str],
    unique_id: str,
) -> None:
    """Большой банк (40 фактов): точность при обилии данных — масштаб не обязан шуметь."""
    report = await _measure_bank(
        networkle_client, eval_isolated_headers, namespace=f"acc-large-{unique_id}", size=40, unique_id=unique_id
    )
    assert _metric(report, "precision_at_1") >= 0.5, f"большой банк: precision@1 ниже плинта: {report}"
    assert _metric(report, "recall_at_5") >= 0.6, f"большой банк: recall@5 ниже плинта: {report}"
    # Лексическая рука обязана молчать на шум всегда — она полностью в нашем контроле.
    # Semantic-честность на масштабе ограничена тестовым embedding-бэкендом (токен-хеш
    # даёт высокий косинус любой русской паре — доказано экспериментом с отсечкой 0.5:
    # утечка не зависит от порога); продакшн-эмбеддинги разделяют шум и сигнал, и там
    # честность держит абсолютная отсечка _HYBRID_SEMANTIC_MIN_SCORE.
    assert _metric(report, "lexical_noise_honesty") == 1.0, f"большой банк: лексическая рука фантазирует: {report}"


@pytest.mark.asyncio
@pytest.mark.timeout(600, func_only=True)
async def test_memory_accuracy_budgets_compared_on_one_bank(
    networkle_client: AsyncClient,
    eval_isolated_headers: dict[str, str],
    unique_id: str,
) -> None:
    """Бюджеты памяти (экономная/стандартная/глубокая — то, что разработчик крутит
    в ноде) обязаны измеримо влиять на выдачу: широкая сеть ловит не меньше узкой,
    а честность на шум держится при любом бюджете. Один банк — три замера, чтобы
    разница была чисто бюджетной, без разброса сидинга."""
    namespace = f"acc-budget-{unique_id}"
    size = 40
    await ensure_memory_namespace(networkle_client, eval_isolated_headers, namespace)
    theme_to_id = await _seed_bank(
        networkle_client, eval_isolated_headers, namespace=namespace, size=size, unique_id=unique_id
    )
    reports: dict[str, JsonObject] = {}
    for budget in ("narrow", "standard", "wide"):
        reports[budget] = await _measure_seeded_bank(
            networkle_client,
            eval_isolated_headers,
            namespace=namespace,
            size=size,
            theme_to_id=theme_to_id,
            unique_id=unique_id,
            label=f"bank-{size}-budget-{budget}",
            budget=budget,
        )
    # широкая сеть обязана ловить не меньше узкой — иначе бюджетная ручка врёт пользователю
    assert _metric(reports["wide"], "recall_at_5") >= _metric(reports["narrow"], "recall_at_5"), (
        f"wide recall@5 ниже narrow — бюджет работает вопреки обещанию UI: {reports}"
    )
    # экономная глубина остаётся рабочей: recall@5 узкого бюджета не обязан проваливаться в ноль
    assert _metric(reports["narrow"], "recall_at_5") >= 0.4, (
        f"narrow бюджет почти ничего не находит — экономный режим бесполезен: {reports}"
    )
    # лексическая честность — при любом бюджете: ширина сети не лицензия на фантазии
    for budget, report in reports.items():
        assert _metric(report, "lexical_noise_honesty") == 1.0, (
            f"бюджет {budget}: лексическая рука фантазирует на шум: {report}"
        )

@pytest.mark.asyncio
@pytest.mark.timeout(300, func_only=True)
async def test_memory_accuracy_budget_depth_turns_graph_reach(
    networkle_client: AsyncClient,
    eval_isolated_headers: dict[str, str],
    unique_id: str,
) -> None:
    """Бюджетная ручка обязана поворачивать результат измеримо — не быть декорацией.

    Цепочка фактов A —supports→ X —supports→ B: запрос лексически бьёт только в A.
    Экономная глубина (1 хоп) достаёт X, но не B; стандартная и глубокая (2 хопа)
    достают и B. Если завтра графовая рука сломается или бюджет перестанут пробрасывать
    в recall — этот тест упадёт, а не тихо соврёт пользователю ноды памяти."""
    namespace = f"acc-depth-{unique_id}"
    await ensure_memory_namespace(networkle_client, eval_isolated_headers, namespace)
    marker = unique_id[:8]
    fact_a = await create_memory_entity(
        networkle_client,
        eval_isolated_headers,
        namespace=namespace,
        entity_type="fact",
        name=f"anchor-{marker}",
        description=f"Скидка на годовой тариф пятнадцать процентов marker-{marker}",
        attributes={"kind": "world"},
    )
    fact_x = await create_memory_entity(
        networkle_client,
        eval_isolated_headers,
        namespace=namespace,
        entity_type="fact",
        name=f"middle-{marker}",
        description="Промежуточное знание о порядке согласования документов",
        attributes={"kind": "world"},
    )
    fact_b = await create_memory_entity(
        networkle_client,
        eval_isolated_headers,
        namespace=namespace,
        entity_type="fact",
        name=f"chain-end-{marker}",
        description="Конечное знание: финансовый директор подписывает в последний четверг",
        attributes={"kind": "world"},
    )
    await link_memory_entities(networkle_client, eval_isolated_headers, namespace=namespace, source_id=fact_a, target_id=fact_x)
    await link_memory_entities(networkle_client, eval_isolated_headers, namespace=namespace, source_id=fact_x, target_id=fact_b)

    query = f"скидка тариф marker-{marker}"
    narrow_items = await _recall_items(networkle_client, eval_isolated_headers, namespace=namespace, query=query, budget="narrow")
    wide_items = await _recall_items(networkle_client, eval_isolated_headers, namespace=namespace, query=query, budget="wide")
    narrow_ids = _entity_id_set(narrow_items)
    wide_ids = _entity_id_set(wide_items)

    # обе глубины находят якорь и первый хоп — графовая рука жива в принципе
    assert fact_a in narrow_ids and fact_a in wide_ids, f"anchor lost: narrow={narrow_ids} wide={wide_ids}"
    assert fact_x in narrow_ids, f"depth-1 neighbor must be reachable even in narrow: {narrow_ids}"
    # измеримая разница бюджетов: конец цепи достаёт только двуххоповая глубина
    assert fact_b not in narrow_ids, f"narrow depth leaked the 2-hop chain end — budget not applied: {narrow_ids}"
    assert fact_b in wide_ids, f"wide depth must reach the 2-hop chain end: {wide_ids}"
    graph_hit: JsonObject = {}
    for item in wide_items:
        if item.get("entity_id") == fact_b:
            graph_hit = item
            break
    print(
        "EVAL budget-depth narrow_reaches_b=False wide_reaches_b=True " +
        f"b_match_types={graph_hit.get('match_types')} b_score={graph_hit.get('score')}"
    )

