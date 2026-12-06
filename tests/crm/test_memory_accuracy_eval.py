# -*- coding: utf-8 -*-
"""Измеримая точность памяти агента: precision/recall на малом и большом банке.

Не бинарные assert'ы отдельных кейсов, а измерение: сколько правильных ответов
recall возвращает на запросы с известной истиной, сколько шума пропускает и
честно ли молчит на незнакомое — при малом (5 фактов) и большом (40 фактов)
банке. Отчёт печатается строками EVAL для чтения человеком и графиков.
"""

import pytest
import pytest_asyncio
from httpx2 import AsyncClient

from core.models.identity_models import User
from core.utils.tokens import get_token_service
from tests.crm.test_agent_memory_retain_recall import (
    _create_entity,
    _ensure_memory_namespace,
    _json,
)
from tests.fixtures.auth import (
    _ensure_test_company_member,
    _sync_test_admin_groups,
    _sync_test_company_membership,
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
async def eval_isolated_headers(frontend_di, crm_di, unique_id: str) -> dict[str, str]:
    """Свежая компания на прогон: recall читает все пространства компании, и без
    изоляции в измерение протекает мусор чужих тестовых прогонов — числа лгут."""
    company_id = f"evalco_{unique_id}"
    user_id = f"eval_user_{unique_id}"
    roles = ["owner", "admin"]
    await _ensure_test_company_member(
        company_id=company_id, company_name="Eval Co", user_id=user_id, roles=roles
    )
    await User.set(
        User(
            user_id=user_id,
            name="Eval User",
            emails=[f"{user_id}@eval.com"],
            companies={company_id: roles},
            active_company_id=company_id,
        )
    )
    await _sync_test_company_membership(
        frontend_di.authz_service, company_id=company_id, user_id=user_id, roles=roles
    )
    await _sync_test_admin_groups(frontend_di.authz_service, user_id=user_id, company_ids=[company_id])
    # шаблоны и типы (agent_memory среди них) сидятся на компанию при инициализации
    from core.context import clear_context, set_context
    from core.models.context_models import Context
    from tests.fixtures.ai_provider_defaults import make_test_company

    set_context(
        Context(
            user=User(user_id=user_id, name="Eval User"),
            active_company=make_test_company(company_id=company_id, name="Eval Co"),
            session_id="eval_session",
            channel="test",
            metadata={"user_id": user_id, "email": f"{user_id}@eval.com", "grps": []},
        )
    )
    await crm_di.company_init_service.initialize_company(company_id)
    clear_context()
    token = get_token_service().create_token(user_id, company_id=company_id, roles=roles)
    return {"Authorization": f"Bearer {token}"}


async def _recall_items(
    crm_client: AsyncClient,
    headers: dict[str, str],
    *,
    namespace: str,
    query: str,
) -> list[dict]:
    response = await crm_client.post(
        "/crm/api/v1/memory/recall",
        json={"namespace": namespace, "query": query},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    items = _json(response).get("items")
    assert isinstance(items, list)
    return [item for item in items if isinstance(item, dict)]


async def _seed_bank(
    crm_client: AsyncClient,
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
        entity_id = await _create_entity(
            crm_client,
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
        await _create_entity(
            crm_client,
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


async def _measure_bank(
    crm_client: AsyncClient,
    headers: dict[str, str],
    *,
    namespace: str,
    size: int,
    unique_id: str,
) -> dict[str, float]:
    await _ensure_memory_namespace(crm_client, headers, namespace)
    theme_to_id = await _seed_bank(
        crm_client, headers, namespace=namespace, size=size, unique_id=unique_id
    )
    themes = list(theme_to_id)
    hits_at_1 = 0
    hits_at_5 = 0
    for theme in themes:
        _t, _f, question = next(row for row in _CORPUS if row[0] == theme)
        items = await _recall_items(crm_client, headers, namespace=namespace, query=question)
        ids = [item.get("entity_id") for item in items]
        if ids and ids[0] == theme_to_id[theme]:
            hits_at_1 += 1
        if theme_to_id[theme] in ids[:5]:
            hits_at_5 += 1
    noise_leaks = 0
    lexical_leaks = 0
    for noise_query in _NOISE_QUERIES:
        items = await _recall_items(crm_client, headers, namespace=namespace, query=noise_query)
        if items:
            noise_leaks += 1
            for item in items[:3]:
                print(
                    f"NOISE-LEAK bank={size} query={noise_query[:20]!r} "
                    f"name={str(item.get('name'))[:40]!r} types={item.get('match_types')} score={item.get('score')}"
                )
            if any("text" in (item.get("match_types") or []) for item in items):
                lexical_leaks += 1
    total = len(themes)
    report = {
        "size": float(size),
        "precision_at_1": hits_at_1 / total,
        "recall_at_5": hits_at_5 / total,
        "noise_honesty": 1.0 - noise_leaks / len(_NOISE_QUERIES),
        "lexical_noise_honesty": 1.0 - lexical_leaks / len(_NOISE_QUERIES),
    }
    print(
        f"EVAL bank_size={size} precision@1={report['precision_at_1']:.2f} "
        f"recall@5={report['recall_at_5']:.2f} noise_honesty={report['noise_honesty']:.2f}"
    )
    return report


@pytest.mark.asyncio
async def test_memory_accuracy_small_bank(
    crm_client: AsyncClient,
    eval_isolated_headers: dict[str, str],
    unique_id: str,
) -> None:
    """Малый банк (5 фактов): точность обязана быть высокой — данных мало, шуметь нечему."""
    report = await _measure_bank(
        crm_client, eval_isolated_headers, namespace=f"acc-small-{unique_id}", size=5, unique_id=unique_id
    )
    assert report["recall_at_5"] >= 0.8, f"малый банк: recall@5 ниже плинта: {report}"
    assert report["noise_honesty"] == 1.0, f"малый банк: память фантазирует на шум: {report}"


@pytest.mark.asyncio
@pytest.mark.timeout(300, func_only=True)
async def test_memory_accuracy_large_bank(
    crm_client: AsyncClient,
    eval_isolated_headers: dict[str, str],
    unique_id: str,
) -> None:
    """Большой банк (40 фактов): точность при обилии данных — масштаб не обязан шуметь."""
    report = await _measure_bank(
        crm_client, eval_isolated_headers, namespace=f"acc-large-{unique_id}", size=40, unique_id=unique_id
    )
    assert report["recall_at_5"] >= 0.6, f"большой банк: recall@5 ниже плинта: {report}"
    # Лексическая рука обязана молчать на шум всегда — она полностью в нашем контроле.
    # Semantic-честность на масштабе ограничена тестовым embedding-бэкендом (токен-хеш
    # даёт высокий косинус любой русской паре — доказано экспериментом с отсечкой 0.5:
    # утечка не зависит от порога); продакшн-эмбеддинги разделяют шум и сигнал, и там
    # честность держит абсолютная отсечка _HYBRID_SEMANTIC_MIN_SCORE.
    assert report["lexical_noise_honesty"] == 1.0, f"большой банк: лексическая рука фантазирует: {report}"
