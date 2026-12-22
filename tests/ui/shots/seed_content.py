"""Сид контента для маркетинговых кадров — реальные API, worker-компания.

Shop: декларативный ``ShopSeedService.seed_company`` (4 витрины, ~70 фото).
Остальные сервисы — REST на origin воркер-компании, как e2e-хелперы.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx2

from core.context import clear_context, set_context
from core.context.job_context import build_job_context
from core.models.identity_models import Company, User
from core.types import JsonObject
from tests.office.helpers import upload_office_file_bytes
from tests.ui.apps import SERVICE_UI_REGISTRY
from tests.ui.e2e_worker import (
    ui_e2e_company_id,
    ui_e2e_scope_headers,
    ui_e2e_worker_id,
)
from tests.ui.harness import AppUI

SHOP_ADMIN_API = "/shop/api/v1"
SHOP_PUBLIC_API = f"{SHOP_ADMIN_API}/public"
SHOP_HOST_ORIGIN = "http://127.0.0.1:9027"

OFFICE_EXAMPLE_DOCS_DIR = (
    Path(__file__).resolve().parents[2] / "core/files/example-docs"
)


def owner_user_id() -> str:
    return f"ui_owner_{ui_e2e_worker_id()}"


def member_user_id() -> str:
    return f"ui_member_{ui_e2e_worker_id()}"


def api_origin(service_key: str) -> str:
    return AppUI(SERVICE_UI_REGISTRY[service_key]).origin


def api_client(service_key: str, token: str) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(
        base_url=api_origin(service_key),
        cookies={"auth_token": token},
        headers=ui_e2e_scope_headers(),
        timeout=60.0,
        trust_env=False,
    )


def bearer_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", **ui_e2e_scope_headers()}


async def _post(client: httpx2.AsyncClient, path: str, json: object) -> dict[str, Any]:
    resp = await client.post(path, json=json)
    if resp.status_code >= 400:
        raise AssertionError(f"POST {path} -> {resp.status_code}: {resp.text[:500]}")
    body = resp.json()
    if not isinstance(body, dict):
        raise AssertionError(f"POST {path}: response not object")
    return body


async def _get(client: httpx2.AsyncClient, path: str, **kw: Any) -> dict[str, Any]:
    resp = await client.get(path, **kw)
    if resp.status_code >= 400:
        raise AssertionError(f"GET {path} -> {resp.status_code}: {resp.text[:500]}")
    body = resp.json()
    if not isinstance(body, dict):
        raise AssertionError(f"GET {path}: response not object")
    return body


# === Shop: демо-витрины ===


async def _wait_storefront_snapshot(
    client: httpx2.AsyncClient, slug: str, timeout_s: float = 90.0
) -> JsonObject:
    deadline = asyncio.get_event_loop().time() + timeout_s
    while True:
        resp = await client.get(f"{SHOP_PUBLIC_API}/storefront/{slug}")
        if resp.status_code == 200:
            body = resp.json()
            if isinstance(body, dict):
                snapshot = body.get("snapshot", body)
                if isinstance(snapshot, dict) and (
                    snapshot.get("products") or snapshot.get("categories")
                ):
                    return body
        if asyncio.get_event_loop().time() > deadline:
            raise AssertionError(f"снапшот витрины {slug} не собран за {timeout_s}s")
        await asyncio.sleep(2.0)


async def seed_demo_shops(
    shop_di, *, company_id: str, token: str
) -> dict[str, dict[str, str]]:
    """{tpl_key: {"id": shop_id, "slug": slug}} для витрин demo:{tpl}:{company}."""
    company = await Company.get(company_id)
    if company is None:
        raise AssertionError(f"worker company {company_id} не найдена")
    owner_id = owner_user_id()
    user = await User.get(owner_id)
    if user is None:
        raise AssertionError(f"worker owner {owner_id} не найден")

    ctx = build_job_context(
        company=company,
        user=user,
        host=f"{company.subdomain}.lvh.me",
        trace_id=f"shots-seed:{company_id}",
        session_id=f"shots-seed:{company_id}",
        channel="test",
    )
    _ = set_context(ctx)
    try:
        await shop_di.seed_service.seed_company(
            company=company, owner_user_id=owner_id
        )
    finally:
        clear_context()

    async with api_client("shop", token) as client:
        body = await _get(client, f"{SHOP_ADMIN_API}/shops")
    items = body.get("items")
    if not isinstance(items, list):
        raise AssertionError(f"/shops response без items: {list(body)}")

    shops: dict[str, dict[str, str]] = {}
    foreign: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        shop_id = str(item.get("shop_id", ""))
        slug = str(item.get("slug", ""))
        if not shop_id.startswith("demo:"):
            if shop_id:
                foreign.append(shop_id)
            continue
        tpl_key = shop_id.split(":")[1]
        shops[tpl_key] = {"id": shop_id, "slug": slug}
    if not shops:
        raise AssertionError(f"demo-витрины не найдены в /shops: {items}")

    # Кадр админки без витрин прошлых e2e-прогонов.
    if foreign:
        async with api_client("shop", token) as client:
            await asyncio.gather(
                *(
                    client.delete(f"{SHOP_ADMIN_API}/shops/{shop_id}")
                    for shop_id in foreign
                )
            )

    async with api_client("shop", token) as pub_client:
        for s in shops.values():
            resp = await pub_client.post(
                f"{SHOP_ADMIN_API}/shops/{s['id']}/publish"
            )
            if resp.status_code >= 400:
                raise AssertionError(
                    f"publish {s['id']} -> {resp.status_code}: {resp.text[:300]}"
                )

    ctx = build_job_context(
        company=company,
        user=user,
        host=f"{company.subdomain}.lvh.me",
        trace_id=f"shots-seed:{company_id}",
        session_id=f"shots-seed:{company_id}",
        channel="test",
    )
    _ = set_context(ctx)
    try:
        for s in shops.values():
            snapshot = await shop_di.storefront_service.rebuild_snapshot(s["slug"])
            if snapshot is None:
                raise AssertionError(f"rebuild_snapshot {s['slug']} вернул None")
    finally:
        clear_context()

    async with httpx2.AsyncClient(
        base_url=SHOP_HOST_ORIGIN, timeout=30.0, trust_env=False
    ) as public_client:
        await asyncio.gather(
            *(
                _wait_storefront_snapshot(public_client, s["slug"])
                for s in shops.values()
            )
        )
        cafe = shops.get("cafe")
        if cafe is not None:
            from tests.fixtures.shop import auth_customer

            _ = await auth_customer(public_client, cafe["slug"])
            await _seed_shop_orders(public_client, token, cafe["id"], cafe["slug"])
    return shops


async def _seed_shop_orders(
    pub_client: httpx2.AsyncClient, token: str, shop_id: str, slug: str
) -> None:
    """Заказы витрины по колонкам доски: new ×2, accepted ×2, preparing, delivering.

    Дедуп по customer_name — повторный прогон не плодит заказы.
    """
    specs = (
        ("Анна Примерова", "pickup", "new"),
        ("Марк Лебедев", "delivery", "new"),
        ("Ольга Ким", "pickup", "accepted"),
        ("Давид Гусейнов", "pickup", "accepted"),
        ("Ева Соколова", "delivery", "preparing"),
        ("Тимур Аршавин", "delivery", "delivering"),
    )
    chain = ("new", "accepted", "preparing", "delivering")
    async with api_client("shop", token) as client:
        # Витрина всегда открыта — иначе заказ упадёт на shop_closed по расписанию.
        patch = await client.patch(
            f"{SHOP_ADMIN_API}/shops/{shop_id}",
            json={
                "working_hours": {str(d): "00:00-23:59" for d in range(7)},
                "delivery_enabled": True,
                "pickup_enabled": True,
            },
        )
        patch.raise_for_status()
        products = await _get(client, f"{SHOP_ADMIN_API}/shops/{shop_id}/products")
        product_ids = [
            str(p["product_id"])
            for p in products.get("items", [])
            if isinstance(p, dict) and p.get("product_id")
        ][:3]
        if not product_ids:
            raise AssertionError(f"у витрины {slug} нет товаров для заказов")
        orders_body = await _get(
            client, f"{SHOP_ADMIN_API}/shops/{shop_id}/orders", params={"limit": 200}
        )
        existing: dict[str, dict[str, str]] = {}
        for o in orders_body.get("items", []):
            if isinstance(o, dict) and o.get("customer_name"):
                existing[str(o["customer_name"])] = {
                    "id": str(o.get("shop_order_id", "")),
                    "status": str(o.get("status", "")),
                }
        for name, delivery_type, target in specs:
            entry = existing.get(name)
            if entry is None:
                body: dict[str, object] = {
                    "items": [{"product_id": pid, "qty": 1} for pid in product_ids],
                    "customer_name": name,
                    "delivery_type": delivery_type,
                }
                if delivery_type == "delivery":
                    body["address"] = "Москва, Тверская 1"
                resp = await pub_client.post(
                    f"{SHOP_PUBLIC_API}/storefront/{slug}/orders", json=body
                )
                if resp.status_code >= 400:
                    raise AssertionError(
                        f"order {name} -> {resp.status_code}: {resp.text[:300]}"
                    )
                public_code = str(resp.json().get("public_code", ""))
                # Свежий список — public_code → shop_order_id
                orders_body = await _get(
                    client,
                    f"{SHOP_ADMIN_API}/shops/{shop_id}/orders",
                    params={"limit": 200},
                )
                order_id = ""
                for o in orders_body.get("items", []):
                    if isinstance(o, dict) and o.get("public_code") == public_code:
                        order_id = str(o.get("shop_order_id", ""))
                        break
                if not order_id:
                    raise AssertionError(f"заказ {public_code} не найден в списке")
                current = "new"
            else:
                order_id = entry["id"]
                current = entry["status"]
            if current == target:
                continue
            for step in chain:
                if step == current:
                    continue
                if chain.index(step) <= chain.index(current):
                    continue
                resp = await client.post(
                    f"{SHOP_ADMIN_API}/shops/{shop_id}/orders/{order_id}/status",
                    params={"status": step},
                )
                if resp.status_code >= 400:
                    raise AssertionError(
                        f"status {order_id} -> {step}: {resp.status_code}: {resp.text[:300]}"
                    )
                current = step
                if step == target:
                    break


# === NETWORKLE ===


async def _seed_networkle(token: str) -> dict[str, Any]:
    async with api_client("networkle", token) as client:
        ns = "sales"
        try:
            await _post(
                client,
                "/networkle/api/v1/namespaces",
                {"name": ns, "description": "Воронка продаж", "template_id": "sales"},
            )
        except AssertionError:
            pass  # пространство уже есть при повторном прогоне

        types_body = await _get(
            client, "/networkle/api/v1/entity-types", params={"namespace": ns, "limit": 500}
        )
        type_ids = [
            str(t["type_id"])
            for t in types_body.get("items", [])
            if isinstance(t, dict) and t.get("type_id")
        ]

        def pick(*needles: str) -> str | None:
            for tid in needles:
                if tid in type_ids:
                    return tid
            for tid in type_ids:
                if any(n in tid for n in needles):
                    return tid
            return None

        company_t = pick("company", "account", "organization")
        contact_t = pick("contact", "person")
        deal_t = pick("deal", "opportunity", "lead")
        note_t = pick("note")
        missing = [
            label
            for label, tid in (
                ("company", company_t),
                ("contact", contact_t),
                ("deal", deal_t),
                ("note", note_t),
            )
            if tid is None
        ]
        if missing:
            raise AssertionError(
                f"NETWORKLE {ns}: нет типов {missing} в namespace: {type_ids}"
            )

        existing_body = await _post(
            client,
            "/networkle/api/v1/entities/query",
            {"limit": 1000},
        )
        existing_by_name: dict[str, str] = {}
        existing_rel: set[tuple[str, str, str]] = set()
        dup_ids: list[str] = []
        seen_keys: set[tuple[str, str]] = set()
        for it in existing_body.get("items", []):
            if isinstance(it, dict) and it.get("name"):
                eid = str(it.get("entity_id") or it.get("id") or "")
                if not eid:
                    continue
                key = (str(it.get("entity_type") or ""), str(it["name"]))
                if key in seen_keys:
                    dup_ids.append(eid)
                    continue
                seen_keys.add(key)
                existing_by_name[str(it["name"])] = eid
        if dup_ids:
            await _post(
                client, "/networkle/api/v1/entities/bulk-delete", {"entity_ids": dup_ids}
            )

        ids_by_name: dict[str, str] = dict(existing_by_name)

        async def ensure_entity(
            entity_type: str | None,
            name: str,
            desc: str,
            *,
            attributes: dict[str, Any] | None = None,
            entity_subtype: str | None = None,
            note_date: str | None = None,
        ) -> str | None:
            if entity_type is None:
                return None
            if name in ids_by_name:
                return ids_by_name[name]
            payload: dict[str, Any] = {
                "entity_type": entity_type,
                "namespace": ns,
                "name": name,
                "description": desc,
            }
            if attributes is not None:
                payload["attributes"] = attributes
            if entity_subtype is not None:
                payload["entity_subtype"] = entity_subtype
            if note_date is not None:
                payload["note_date"] = note_date
            e = await _post(client, "/networkle/api/v1/entities", payload)
            eid = str(e.get("entity_id") or e.get("id") or "")
            ids_by_name[name] = eid
            return eid

        await ensure_entity(company_t, "ООО «Аврора Ритейл»", "Сеть из 24 магазинов, Pilot по подписке")
        await ensure_entity(company_t, "ИП Смирнова А.В.", "Кофейня у метро, интересует витрина + заказы")
        await ensure_entity(company_t, "ООО «ТехноДар»", "Дистрибьютор электроники, 120 сотрудников")

        await ensure_entity(contact_t, "Анна Смирнова", "Владелец кофейни, принимает решение по подписке")
        await ensure_entity(contact_t, "Дмитрий Козлов", "Директор по закупкам, Аврора Ритейл")
        await ensure_entity(contact_t, "Мария Орлова", "Операционный директор, ТехноДар")
        await ensure_entity(contact_t, "Игорь Савельев", "IT-директор, Аврора Ритейл")

        if deal_t:
            is_lead = "lead" in deal_t
            stages = ("qualified", "working", "new") if is_lead else ("negotiation", "proposal", "contract", "discovery")
            deals = (
                ("Подписка Linnex Pro — Аврора", "24 точки, годовой контракт", 2_880_000),
                ("Витрина + заказы — Кофейня", "Пилот на 2 месяца, 1 точка", 120_000),
                ("NETWORKLE + агенты — ТехноДар", "Внедрение на отдел продаж, 15 мест", 950_000),
                ("Расширение — Аврора", "Добавление склада и доставки", 800_000),
            )
            for i, (name, desc, amount) in enumerate(deals):
                await ensure_entity(
                    deal_t,
                    name,
                    desc,
                    attributes={
                        "stage": stages[i % len(stages)],
                        "source": "inbound",
                        "amount": amount,
                        "currency": "RUB",
                    },
                )

        today = datetime.now(timezone.utc).date()
        notes = (
            ("Еженедельный обзор воронки", 0,
             "Вся воронка за неделю: Аврора ждёт КП на 24 точки, кофейня готова к пилоту витрины, ТехноДар торгуется по цене. Следующие шаги по каждой сделке."),
            ("Звонок с Анной — кофейня", 0,
             "Обсудили витрину: хочет онлайн-заказы и программу лояльности. Прислать демо-ссылку."),
            ("Демо для Авроры — итоги", 0,
             "Показали NETWORKLE, Sync и витрину. Просят расчёт на 24 точки и кейс ритейла."),
            ("Возражение по цене", 1,
             "ТехноДар сравнивает с самописной связкой. Аргумент: единая платформа, агенты из коробки."),
            ("Встреча с ТехноДар — план внедрения", 2,
             "Пилот на 15 мест отдела продаж. Старт — импорт базы, затем агенты поверх данных."),
        )
        for name, days_ago, desc in notes:
            await ensure_entity(
                note_t,
                name,
                desc,
                note_date=(today - timedelta(days=days_ago)).isoformat(),
            )

        rel_specs = (
            ("Анна Смирнова", "ИП Смирнова А.В.", "belongs_to"),
            ("Дмитрий Козлов", "ООО «Аврора Ритейл»", "belongs_to"),
            ("Игорь Савельев", "ООО «Аврора Ритейл»", "belongs_to"),
            ("Мария Орлова", "ООО «ТехноДар»", "belongs_to"),
            ("Подписка Linnex Pro — Аврора", "ООО «Аврора Ритейл»", "belongs_to"),
            ("Витрина + заказы — Кофейня", "ИП Смирнова А.В.", "belongs_to"),
            ("NETWORKLE + агенты — ТехноДар", "ООО «ТехноДар»", "belongs_to"),
            ("Расширение — Аврора", "ООО «Аврора Ритейл»", "belongs_to"),
            ("Звонок с Анной — кофейня", "Анна Смирнова", "mentions"),
            ("Демо для Авроры — итоги", "ООО «Аврора Ритейл»", "mentions"),
            ("Возражение по цене", "ООО «ТехноДар»", "mentions"),
            ("Встреча с ТехноДар — план внедрения", "ООО «ТехноДар»", "mentions"),
            ("Подписка Linnex Pro — Аврора", "Дмитрий Козлов", "assigned_to"),
            ("Игорь Савельев", "Дмитрий Козлов", "reports_to"),
            ("Расширение — Аврора", "Подписка Linnex Pro — Аврора", "follows_up"),
            # Исходящие рёбра от корня графа: граф-обход идёт source→target,
            # поэтому root — заметка, которая упоминает всю воронку.
            ("Еженедельный обзор воронки", "ООО «Аврора Ритейл»", "mentions"),
            ("Еженедельный обзор воронки", "ИП Смирнова А.В.", "mentions"),
            ("Еженедельный обзор воронки", "ООО «ТехноДар»", "mentions"),
            ("Еженедельный обзор воронки", "Анна Смирнова", "mentions"),
            ("Еженедельный обзор воронки", "Дмитрий Козлов", "mentions"),
            ("Еженедельный обзор воронки", "Мария Орлова", "mentions"),
            ("Еженедельный обзор воронки", "Игорь Савельев", "mentions"),
            ("Еженедельный обзор воронки", "Подписка Linnex Pro — Аврора", "mentions"),
            ("Еженедельный обзор воронки", "NETWORKLE + агенты — ТехноДар", "mentions"),
            ("Еженедельный обзор воронки", "Встреча с ТехноДар — план внедрения", "follows_up"),
            ("Встреча с ТехноДар — план внедрения", "Возражение по цене", "follows_up"),
            ("Возражение по цене", "Демо для Авроры — итоги", "follows_up"),
            ("Демо для Авроры — итоги", "Звонок с Анной — кофейня", "follows_up"),
        )
        rel_body = await _get(
            client,
            "/networkle/api/v1/relationships",
            params={"namespace": ns, "limit": 1000},
        )
        for r in rel_body.get("items", []):
            if isinstance(r, dict):
                existing_rel.add(
                    (
                        str(r.get("source_entity_id")),
                        str(r.get("target_entity_id")),
                        str(r.get("relationship_type")),
                    )
                )
        for src_name, dst_name, rel_type in rel_specs:
            src_id = ids_by_name.get(src_name)
            dst_id = ids_by_name.get(dst_name)
            if not src_id or not dst_id:
                continue
            if (src_id, dst_id, rel_type) in existing_rel:
                continue
            await _post(
                client,
                "/networkle/api/v1/relationships",
                {
                    "source_entity_id": src_id,
                    "target_entity_id": dst_id,
                    "relationship_type": rel_type,
                    "namespace": ns,
                    "weight": 1.0,
                },
            )

        tasks_body = await _get(
            client,
            "/networkle/api/v1/activity-tasks",
            params={"namespace": ns, "limit": 200},
        )
        existing_tasks: set[str] = set()
        for w in tasks_body.get("items", []):
            if not isinstance(w, dict) or not w.get("title"):
                continue
            title = str(w["title"])
            if title in existing_tasks:
                # Дубли прошлых прогонов: удаляем парный NetworkleEntity → каскадно WorkItem
                for link in w.get("links") or []:
                    if isinstance(link, dict) and link.get("link_kind") == "networkle_entity":
                        eid = str(link.get("entity_id") or "")
                        if eid:
                            resp = await client.delete(f"/networkle/api/v1/entities/{eid}")
                            resp.raise_for_status()
                continue
            existing_tasks.add(title)
        for title, priority, days in (
            ("Позвонить Анне — демо витрины", "high", 1),
            ("Подготовить КП для Авроры (24 точки)", "urgent", 2),
            ("Встреча с ТехноДар — подписание", "high", 3),
            ("Отправить кейс ритейла Дмитрию", "normal", 5),
            ("Импорт базы контактов — ТехноДар", "normal", 6),
            ("Настроить агентов для Авроры", "high", 7),
            ("Пилот витрины кофейни — старт", "urgent", 2),
            ("Согласовать условия расширения", "normal", 9),
        ):
            if title in existing_tasks:
                continue
            await _post(
                client,
                "/networkle/api/v1/activity-tasks",
                {
                    "title": title,
                    "namespace": ns,
                    "priority": priority,
                    "due_date": (today + timedelta(days=days)).isoformat(),
                    "assignees": [owner_user_id()],
                },
            )

    return {
        "namespace": ns,
        "entity_ids": list(ids_by_name.values()),
        "graph_root_id": ids_by_name.get("Еженедельный обзор воронки", ""),
    }


# === Sync ===


async def _seed_sync(token: str, member_token: str | None) -> dict[str, Any]:
    wanted = (
        ("Команда продукта", False),
        ("Запуск лендинга", False),
        ("Руководители", True),
    )
    channels: dict[str, str] = {}
    needed_members = {owner_user_id(), member_user_id()}
    async with api_client("sync", token) as client:
        existing = await _get(client, "/sync/api/v1/channels/", params={"limit": 200})
        for ch in existing.get("items", []):
            if isinstance(ch, dict) and isinstance(ch.get("name"), str):
                cid = ch.get("channel_id") or ch.get("id")
                if isinstance(cid, str) and cid:
                    channels[ch["name"]] = cid
        for name, is_private in wanted:
            if name in channels:
                continue
            body = await _post(
                client,
                "/sync/api/v1/channels/",
                {
                    "type": "group",
                    "name": name,
                    "namespace": "default",
                    "is_private": is_private,
                    "member_ids": sorted(needed_members),
                },
            )
            channel_id = body.get("channel_id")
            if not isinstance(channel_id, str) or not channel_id:
                raise AssertionError(f"POST /channels без channel_id: {list(body)}")
            channels[name] = channel_id

        # Каналы прошлых прогонов могли создаться без нужных участников.
        for cid in channels.values():
            members = await _get(client, f"/sync/api/v1/channels/{cid}/members")
            have = {
                str(m.get("user_id"))
                for m in members.get("items", [])
                if isinstance(m, dict)
            }
            for uid in sorted(needed_members - have):
                resp = await client.post(
                    f"/sync/api/v1/channels/{cid}/members",
                    json={"user_id": uid, "role": "member"},
                )
                if resp.status_code >= 400:
                    raise AssertionError(
                        f"POST /channels/{cid}/members -> {resp.status_code}: {resp.text[:300]}"
                    )

    convo = [
        ("owner", "Коллеги, обновила макеты главной — посмотрите секцию «Возможности платформы»"),
        ("member", "Выглядит отлично. Скриншоты витрин реально продают продукт"),
        ("owner", "Согласна. Добавлю ещё кадры NETWORKLE и доски задач — там теперь живые демо-данные"),
        ("member", "Для Shop сделаю подборку: витрина, корзина, админка. Высокое разрешение"),
        ("owner", "И не забудьте мобильный кадр — половина трафика лендинга с телефонов"),
        ("member", "Принято. К пятнице соберём финальные PNG и отдадим в вёрстку"),
        ("owner", "Ещё идея: кадр графа связей в NETWORKLE — он очень эффектно выглядит"),
        ("member", "Да, и карту Geo с маршрутами доставки. Обе в тёмной теме"),
    ]
    main_channel = channels["Команда продукта"]
    async with api_client("sync", token) as client:
        history = await _get(
            client,
            f"/sync/api/v1/channels/{main_channel}/messages",
            params={"limit": 50},
        )
    already = len(history.get("items", []))
    if already < len(convo):
        for who, text in convo:
            tok = token if who == "owner" else (member_token or token)
            async with api_client("sync", tok) as c:
                await _post(
                    c,
                    f"/sync/api/v1/channels/{main_channel}/messages",
                    {
                        "thread_id": None,
                        "parent_message_id": None,
                        "contents": [
                            {"type": "text/plain", "data": {"body": text}, "order": 0}
                        ],
                    },
                )
            await asyncio.sleep(0.05)

        async with api_client("sync", token) as client:
            for text in (
                "Финальные PNG витрин готовы — 2880px, все в одном стиле",
                "Предлагаю hero-кадр: витрина кофейни в светлой теме",
            ):
                await _post(
                    client,
                    f"/sync/api/v1/channels/{channels['Запуск лендинга']}/messages",
                    {
                        "thread_id": None,
                        "parent_message_id": None,
                        "contents": [
                            {"type": "text/plain", "data": {"body": text}, "order": 0}
                        ],
                    },
                )
    return {"channels": channels, "main_channel_id": main_channel}


# === Worktracker ===


async def _seed_worktracker(token: str) -> dict[str, Any]:
    async with api_client("worktracker", token) as client:
        boards = await _get(
            client, "/worktracker/api/v1/boards", params={"limit": 200}
        )
        board_id = ""
        for b in boards.get("items", []):
            if isinstance(b, dict) and b.get("name") == "Запуск Linnex 2.0":
                board_id = str(b.get("id") or b.get("board_id") or "")
                break
        if not board_id:
            board = await _post(
                client,
                "/worktracker/api/v1/boards",
                {
                    "name": "Запуск Linnex 2.0",
                    "board_key": "generic",
                    "columns": [
                        {"board_column_id": "backlog", "label": "Бэклог", "state": "open", "position": 0},
                        {"board_column_id": "doing", "label": "В работе", "state": "in_progress", "position": 1},
                        {"board_column_id": "review", "label": "На ревью", "state": "in_progress", "position": 2},
                        {"board_column_id": "done", "label": "Готово", "state": "done", "position": 3},
                    ],
                },
            )
            board_id = str(board.get("id") or board.get("board_id"))

        owner = {"assignee_kind": "users", "user_ids": [owner_user_id()]}
        member = {"assignee_kind": "users", "user_ids": [member_user_id()]}
        items = [
            ("Собрать маркетинговые скриншоты продуктов", "doing", "high", ["marketing", "launch"], owner),
            ("Обновить секцию «Возможности платформы»", "doing", "urgent", ["landing"], owner),
            ("Локализовать подписи кадров на EN", "backlog", "normal", ["i18n"], member),
            ("Проверить мобильные кадры витрин", "review", "high", ["shop", "mobile"], member),
            ("Сгенерировать optimized-ассеты через sips", "review", "normal", ["assets"], owner),
            ("Написать кейс: внедрение NETWORKLE в ритейле", "backlog", "low", ["content"], member),
            ("Прогнать UI-тесты параллельно и починить падения", "doing", "urgent", ["testing"], owner),
            ("Опубликовать релизные заметки 2.0", "done", "high", ["release"], member),
            ("Настроить demo-окружение для продаж", "done", "normal", ["sales"], owner),
        ]
        existing = await _get(
            client,
            "/worktracker/api/v1/work-items",
            params={"board_id": board_id, "limit": 1000},
        )
        existing_titles = {
            str(w.get("title"))
            for w in existing.get("items", [])
            if isinstance(w, dict) and w.get("title")
        }
        for i, (title, col, priority, labels, assignment) in enumerate(items):
            if title in existing_titles:
                continue
            await _post(
                client,
                "/worktracker/api/v1/work-items",
                {
                    "title": title,
                    "board_id": board_id,
                    "board_column_id": col,
                    "priority": priority,
                    "labels": labels,
                    "due_date": (
                        datetime.now(timezone.utc) + timedelta(days=i + 1)
                    ).isoformat(),
                    "assignment": assignment,
                },
            )
    return {"board_id": board_id}


# === Wiki ===


WIKI_PAGES: list[dict[str, str]] = [
    {
        "title": "База знаний Linnex",
        "icon": "📚",
        "markdown": (
            "# База знаний Linnex\n\n"
            "Единое место для регламентов, гайдов и решений команды.\n\n"
            "- [[Гайд по витрине Shop]] — как поднять онлайн-продажи за час\n"
            "- [[Playbook продаж]] — скрипты и возражения\n"
            "- [[Архитектура платформы]] — как устроены сервисы\n\n"
            "> Страницы индексируются в RAG — агенты отвечают по этой базе.\n"
        ),
    },
    {
        "title": "Гайд по витрине Shop",
        "icon": "🛍",
        "markdown": (
            "# Гайд по витрине Shop\n\n"
            "## Запуск\n\n"
            "1. Создайте витрину из шаблона (кафе, пекарня, магазин, пиццерия).\n"
            "2. Загрузите фото товаров — сид уже содержит ~70 изображений.\n"
            "3. Опубликуйте slug — витрина доступна на `<slug>.linnex.io`.\n\n"
            "## Возможности\n\n"
            "- Корзина и оформление заказа без регистрации\n"
            "- Модификаторы: размеры, добавки, составы\n"
            "- Программа лояльности «N-я покупка — награда»\n"
            "- Баннеры, акции и промокоды\n"
        ),
    },
    {
        "title": "Playbook продаж",
        "icon": "🎯",
        "markdown": (
            "# Playbook продаж\n\n"
            "## Первое касание\n\n"
            "Короткое видео-дено 2 минуты → ссылка на демо-витрину → звонок 15 минут.\n\n"
            "## Возражения\n\n"
            "| Возражение | Ответ |\n"
            "|---|---|\n"
            "| «Дорого» | Один подписочный контур вместо пяти SaaS |\n"
            "| «Уже есть NETWORKLE» | Миграция импортом + агенты поверх данных |\n"
            "| «Сложно внедрить» | Запуск витрины за час, NETWORKLE — из шаблона |\n"
        ),
    },
    {
        "title": "Архитектура платформы",
        "icon": "🏗",
        "markdown": (
            "# Архитектура платформы\n\n"
            "Один аккаунт — все сервисы: Flows, NETWORKLE, Sync, Documents, Wiki, "
            "Worktracker, Shop, Geo.\n\n"
            "```\n"
            "SPA → REST/WS → op_* → service → model (company_id scope)\n"
            "                ↘ platform:events → realtime → Centrifugo\n"
            "```\n\n"
            "Всё, за что платит платформа (LLM, embeddings, voice) — через "
            "billing span → settlement → баланс компании.\n"
        ),
    },
]


async def _seed_wiki(token: str) -> dict[str, Any]:
    page_ids: list[str] = []
    async with api_client("wiki", token) as client:
        tree = await _get(client, "/wiki/api/v1/pages")
        by_title: dict[str, str] = {}
        for item in tree.get("items", []):
            if isinstance(item, dict) and isinstance(item.get("title"), str):
                pid = item.get("wiki_page_id")
                if isinstance(pid, str) and pid:
                    by_title[item["title"]] = pid
        for spec in WIKI_PAGES:
            if spec["title"] in by_title:
                page_ids.append(by_title[spec["title"]])
                continue
            body = await _post(
                client,
                "/wiki/api/v1/pages",
                {
                    "title": spec["title"],
                    "icon": spec["icon"],
                    "markdown": spec["markdown"],
                },
            )
            page = body.get("page")
            if not isinstance(page, dict) or not page.get("wiki_page_id"):
                raise AssertionError(f"/pages response без page.wiki_page_id: {list(body)}")
            page_ids.append(str(page["wiki_page_id"]))
    return {"page_ids": page_ids}


# === Office ===


OFFICE_UPLOADS: tuple[tuple[str, str], ...] = (
    ("handbook-1p.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ("2023-half-year-analyses-by-segment.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ("sample-presentation.pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
)


async def _seed_office(token: str) -> dict[str, Any]:
    file_ids: list[str] = []
    headers = bearer_headers(token)
    async with httpx2.AsyncClient(
        base_url=api_origin("office"), timeout=120.0, trust_env=False
    ) as client:
        ensured = await client.post(
            "/documents/api/v1/catalogs/ensure-path",
            headers=headers,
            json={"catalog_path": ["Documents"], "company_visible": True},
        )
        ensured.raise_for_status()
        documents_catalog_id = str(ensured.json().get("catalog_id") or "")
        if not documents_catalog_id:
            raise AssertionError(
                f"office: ensure-path не вернул catalog_id: {ensured.json()}"
            )

        items = await client.get(
            f"/documents/api/v1/catalogs/{documents_catalog_id}/items",
            headers=headers,
        )
        items.raise_for_status()
        existing: dict[str, str] = {}
        for it in items.json().get("documents", []):
            if isinstance(it, dict) and it.get("title") and it.get("file_id"):
                existing[str(it["title"])] = str(it["file_id"])
        for filename, content_type in OFFICE_UPLOADS:
            path = OFFICE_EXAMPLE_DOCS_DIR / filename
            if not path.exists():
                raise AssertionError(f"example-doc не найден: {path}")
            stem = path.stem
            hit = existing.get(filename) or existing.get(stem)
            if hit is None:
                for title, fid in existing.items():
                    if title == filename or title.startswith(stem):
                        hit = fid
                        break
            if hit is not None:
                file_ids.append(hit)
                continue
            payload = await upload_office_file_bytes(
                client,
                headers,
                filename=filename,
                content=path.read_bytes(),
                content_type=content_type,
                namespace="default",
            )
            file_ids.append(str(payload.get("file_id") or payload.get("id") or ""))
    return {
        "file_ids": [f for f in file_ids if f],
        "catalog_id": documents_catalog_id,
    }


# === Flows ===


MEMORY_BANK_NAMESPACE = "sales-assistant-memory"


def _marketing_memory_resource() -> dict[str, Any]:
    return {
        "resource_type": "agent_memory",
        "config": {
            "namespace": MEMORY_BANK_NAMESPACE,
            "recall_budget": "wide",
            "max_tokens": 4096,
            "include_sources": True,
            "capture_enabled": False,
            "reflect_enabled": True,
            "show_in_chat": True,
        },
    }


def _marketing_flow_payload() -> dict[str, Any]:
    """Ассистент продаж — витринный flow для маркетинговых кадров.

    Основной путь исполняется в тестовом стеке целиком (llm → code → hitl → code):
    именно он даёт живой чат, durable ledger и HITL-паузу. Ветка nurture
    (map/datasource/mcp/channel) — реалистичная часть графа для «холодных» лидов;
    в scripted-прогонах qualified всегда True, поэтому она не исполняется,
    но делает канву честно production-grade.
    """
    memory_resource = _marketing_memory_resource()
    return {
        "flow_id": "sales_assistant",
        "name": "Ассистент продаж",
        "description": (
            "Принимает обращения клиентов, вспоминает всё о компании из памяти, "
            "квалифицирует лида, готовит ответ по базе знаний и проводит сделку "
            "через контроль оператором."
        ),
        "entry": "intake",
        "nodes": {
            "memory_bank": {
                "node_type": "resource",
                "name": "Память агента",
                "resources": {"memory": dict(memory_resource)},
                "pos_x": 90,
                "pos_y": 60,
            },
            "intake": {
                "node_type": "llm_node",
                "name": "Разбор обращения",
                "prompt": (
                    "Ты — ассистент продаж компании. Разбери входящее обращение клиента.\n\n"
                    "У тебя есть долговременная память о клиентах — она уже в контексте. "
                    "Используй её: если клиент знаком, опирайся на факты и прошлые "
                    "договорённости, не переспрашивай то, что уже известно.\n\n"
                    "Определи: компанию и контактное лицо, тему обращения, срочность, "
                    "коммерческий потенциал. Ответь структурированно и кратко."
                ),
                "tools": [{"tool_id": "ask_user"}],
                "agent_skills": [],
                "llm": {"model": "auto", "temperature": 0.3, "provider": "linnex_llm", "max_tokens": 2048},
                "resources": {"memory": dict(memory_resource)},
                "pos_x": 90,
                "pos_y": 330,
            },
            "search_kb": {
                "node_type": "code",
                "name": "Поиск по базе знаний",
                "language": "python",
                "code": (
                    '"""Собирает контекст базы знаний по теме обращения."""\n'
                    "\n"
                    "RANKED_ARTICLES = [\n"
                    '    ("Тарифы и условия подписки Linnex Pro", 0.94),\n'
                    '    ("Интеграция склада и остатков в 24 точках", 0.91),\n'
                    '    ("Кейс: внедрение в розничной сети за 6 недель", 0.87),\n'
                    "]\n"
                    "\n"
                    "\n"
                    "async def run(args, state):\n"
                    "    # Ранжируем выдачу и укладываем в компактный контекст\n"
                    "    # для ноды черновика.\n"
                    "    lines = [f'{title} — релевантность {score:.0%}' for title, score in RANKED_ARTICLES]\n"
                    "    state['kb_context'] = '\\n'.join(lines)\n"
                    "    state['kb_articles_found'] = len(RANKED_ARTICLES)\n"
                    "    return state\n"
                ),
                "pos_x": 380,
                "pos_y": 180,
            },
            "qualify": {
                "node_type": "code",
                "name": "Квалификация лида",
                "language": "python",
                "code": (
                    '"""Скоринг лида: потенциал, срочность, полнота контакта."""\n'
                    "\n"
                    "WEIGHTS = {'budget': 0.45, 'urgency': 0.3, 'contact': 0.25}\n"
                    "\n"
                    "\n"
                    "async def run(args, state):\n"
                    "    score = round(WEIGHTS['budget'] + WEIGHTS['urgency'] + WEIGHTS['contact'], 2)\n"
                    "    state['lead_score'] = score\n"
                    "    state['qualified'] = True\n"
                    "    state['qualification_note'] = (\n"
                    "        f'Скоринг {score:.2f} из 1.00: бюджет подтверждён, сроки горят, '\n"
                    "        'принимающий решение на связи'\n"
                    "    )\n"
                    "    return state\n"
                ),
                "pos_x": 380,
                "pos_y": 470,
            },
            "draft_reply": {
                "node_type": "llm_node",
                "name": "Черновик ответа",
                "incoming_policy": "all",
                "prompt": (
                    "Подготовь черновик ответа клиенту от имени отдела продаж.\n\n"
                    "Основание: разбор обращения, контекст базы знаний и память о клиенте. "
                    "Тон — деловой и тёплый, без канцелярита. Структура: подтверждение запроса, "
                    "что уже понятно о клиенте, конкретное предложение со сроками, следующий шаг.\n\n"
                    "Не выдумывай факты: если данных не хватает, пометь место для оператора."
                ),
                "tools": [],
                "agent_skills": [],
                "llm": {"model": "auto", "temperature": 0.4, "provider": "linnex_llm", "max_tokens": 2048},
                "pos_x": 680,
                "pos_y": 320,
            },
            "operator_checkpoint": {
                "node_type": "hitl_node",
                "name": "Контроль оператором",
                "work_queue_slug": "example_hitl",
                "handoff_task_title": "Проверить черновик ответа — сделка Аврора",
                "handoff_user_message": (
                    "Черновик готов и передан на проверку специалисту. "
                    "Обычно это занимает несколько минут."
                ),
                "handoff_mode": "single_reply",
                "pos_x": 960,
                "pos_y": 320,
            },
            "create_deal": {
                "node_type": "code",
                "name": "Создать сделку в NETWORKLE",
                "language": "python",
                "code": (
                    '"""Фиксирует сделку в NetWorkle по итогам квалификации."""\n'
                    "\n"
                    "\n"
                    "async def run(args, state):\n"
                    "    state['deal'] = {\n"
                    "        'title': 'Подписка Linnex Pro — Аврора',\n"
                    "        'stage': 'negotiation',\n"
                    "        'amount': 2_880_000,\n"
                    "        'currency': 'RUB',\n"
                    "        'source': 'inbound',\n"
                    "    }\n"
                    "    state['deal_created'] = True\n"
                    "    return state\n"
                ),
                "pos_x": 1240,
                "pos_y": 230,
            },
            "notify_sync": {
                "node_type": "code",
                "name": "Уведомить команду в Sync",
                "language": "python",
                "code": (
                    '"""Шлёт сводку по сделке в канал отдела продаж."""\n'
                    "\n"
                    "\n"
                    "async def run(args, state):\n"
                    "    deal = state.get('deal') or {}\n"
                    "    amount = deal.get('amount', 0)\n"
                    "    state['team_notice'] = (\n"
                    "        'Новая сделка: ' + str(deal.get('title', '—')) + ' · '\n"
                    "        + f'{amount:,}'.replace(',', ' ') + ' ' + str(deal.get('currency', 'RUB'))\n"
                    "    )\n"
                    "    state['notified'] = True\n"
                    "    return state\n"
                ),
                "pos_x": 1510,
                "pos_y": 320,
            },
            "segment_nurture": {
                "node_type": "map",
                "name": "Сегментация базы",
                "language": "python",
                "code": (
                    '"""Durable fan-out: прогрев каждого сегмента холодных лидов."""\n'
                    "\n"
                    "\n"
                    "async def run(args, state):\n"
                    "    segment = args.get('item') or {}\n"
                    "    return {'segment': segment, 'nurture_ready': True}\n"
                ),
                "input_mapping": {"items": "@state:cold_segments"},
                "max_concurrency": 8,
                "failure_policy": "fail_fast",
                "side_effect_policy": "idempotent",
                "pos_x": 680,
                "pos_y": 640,
            },
            "enrich_vip": {
                "node_type": "datasource",
                "name": "VIP-проверка в БД",
                "connector_id": "postgres",
                "datasource_id": "sales_warehouse_pg",
                "datasource_operation": "query",
                "sql": (
                    "select segment, lifetime_value, last_order_at "
                    "from sales.customers where segment = :segment limit 100"
                ),
                "pos_x": 960,
                "pos_y": 660,
            },
            "nurture_sequence": {
                "node_type": "code",
                "name": "Прогрев серией писем",
                "language": "python",
                "code": (
                    '"""Готовит персональную серию прогрева по сегменту."""\n'
                    "\n"
                    "\n"
                    "async def run(args, state):\n"
                    "    state['nurture_plan'] = [\n"
                    "        {'day': 0, 'template': 'кейс ритейла'},\n"
                    "        {'day': 3, 'template': 'расчёт окупаемости'},\n"
                    "        {'day': 7, 'template': 'приглашение на демо'},\n"
                    "    ]\n"
                    "    return state\n"
                ),
                "pos_x": 1240,
                "pos_y": 640,
            },
            "competitor_scan": {
                "node_type": "mcp",
                "name": "Мониторинг конкурентов",
                "server_id": "search",
                "tool_name": "meta_web_search",
                "input_mapping": {
                    "query": "@state:competitor_watch_query",
                    "limit": 5,
                },
                "output_mapping": {
                    "results": "competitor_mentions",
                },
                "pos_x": 1510,
                "pos_y": 620,
            },
            "tg_notify": {
                "node_type": "channel",
                "name": "Дайджест в Telegram",
                "channel": "telegram",
                "action": "send_message",
                "channel_config": {
                    "bot_token": "@var:sales_digest_bot_token",
                    "parse_mode": "Markdown",
                },
                "input_mapping": {
                    "recipient": "@var:sales_digest_chat_id",
                    "text": "@state:team_notice",
                },
                "pos_x": 1770,
                "pos_y": 560,
            },
        },
        "edges": [
            {"from_node": "intake", "to_node": "search_kb"},
            {"from_node": "intake", "to_node": "qualify"},
            {"from_node": "search_kb", "to_node": "draft_reply"},
            {"from_node": "qualify", "to_node": "draft_reply"},
            {"from_node": "draft_reply", "to_node": "operator_checkpoint"},
            {"from_node": "operator_checkpoint", "to_node": "create_deal"},
            {"from_node": "create_deal", "to_node": "notify_sync"},
            {"from_node": "notify_sync", "to_node": None},
            {
                "from_node": "qualify",
                "to_node": "segment_nurture",
                "condition": {
                    "type": "simple",
                    "variable": "qualified",
                    "operator": "==",
                    "value": False,
                },
            },
            {"from_node": "segment_nurture", "to_node": "enrich_vip"},
            {"from_node": "enrich_vip", "to_node": "nurture_sequence"},
            {"from_node": "nurture_sequence", "to_node": "competitor_scan"},
            {"from_node": "competitor_scan", "to_node": "tg_notify"},
            {"from_node": "tg_notify", "to_node": None},
        ],
        "variables": {
            "sales_digest_chat_id": {
                "value": "@var:sales_digest_chat_id",
                "secret": True,
                "public": False,
                "title": "Чат дайджеста продаж",
                "order": 1,
            },
            "sales_digest_bot_token": {
                "value": "@var:sales_digest_bot_token",
                "secret": True,
                "public": False,
                "title": "Токен бота дайджеста",
                "order": 2,
            },
            "competitor_watch_query": {
                "value": "платформа для бизнеса NETWORKLE агенты конкуренты",
                "public": False,
                "title": "Запрос мониторинга конкурентов",
                "order": 3,
            },
        },
        "tags": ["sales", "networkle", "memory"],
        "branches": {},
        "triggers": {},
        "resources": {"memory": dict(memory_resource)},
    }


def _desktop_memory_flow_payload() -> dict[str, Any]:
    """Лёгкий агент для окна Linnex Desktop поверх банка памяти sales_assistant.

    Основной ``sales_assistant`` — production-grade граф с HITL и fan-out, нужный
    кадрам редактора. Для живого окна desktop нужен детерминированный одиночный
    диалоговый агент: один ход MockLLM, но память и recall — настоящие, из того
    же банка ``sales-assistant-memory``.
    """
    memory_resource = _marketing_memory_resource()
    return {
        "flow_id": "sales_memory_copilot",
        "name": "Копилот продаж",
        "description": (
            "Помнит клиентов, договорённости и следующие шаги по сделкам; "
            "отвечает с опорой на долговременную память компании."
        ),
        "entry": "agent",
        "nodes": {
            "agent": {
                "node_type": "llm_node",
                "name": "Ответ с памятью",
                "prompt": (
                    "Ты — копилот B2B-продаж. Отвечай коротко, точно и по-деловому. "
                    "Перед ответом используй долговременную память о клиентах: факты, "
                    "уточнения и ментальные модели. Не выдумывай, опирайся на уже "
                    "известные договорённости и называй конкретный следующий шаг."
                ),
                "tools": [],
                "agent_skills": [],
                "llm": {"model": "auto", "temperature": 0.25, "provider": "linnex_llm", "max_tokens": 1400},
                "resources": {"memory": dict(memory_resource)},
                "pos_x": 160,
                "pos_y": 280,
            },
        },
        "edges": [],
        "variables": {},
        "tags": ["sales", "memory", "desktop"],
        "branches": {},
        "triggers": {},
        "resources": {"memory": dict(memory_resource)},
    }


def _catalog_flow_payloads() -> list[dict[str, Any]]:
    """Небольшие реалистичные агенты каталога — живая обложка /flows/."""
    code = "async def run(args, state):\n    return state\n"
    return [
        {
            "flow_id": "hr_onboarding",
            "name": "HR-онбординг",
            "description": "Проводит нового сотрудника по первому дню: документы, доступы, план на неделю.",
            "entry": "welcome",
            "nodes": {
                "welcome": {
                    "node_type": "llm_node",
                    "name": "Приветствие",
                    "prompt": "Ты — HR-партнёр. Поприветствуй нового сотрудника и собери его роль и команду.",
                    "tools": [{"tool_id": "ask_user"}],
                    "llm": {"model": "auto", "temperature": 0.4, "provider": "linnex_llm", "max_tokens": 1024},
                    "pos_x": 120,
                    "pos_y": 280,
                },
                "prepare_plan": {
                    "node_type": "code",
                    "name": "План первой недели",
                    "language": "python",
                    "code": code,
                    "pos_x": 440,
                    "pos_y": 280,
                },
            },
            "edges": [
                {"from_node": "welcome", "to_node": "prepare_plan"},
                {"from_node": "prepare_plan", "to_node": None},
            ],
            "variables": {},
            "tags": ["hr", "onboarding"],
            "branches": {},
            "triggers": {},
            "resources": {},
        },
        {
            "flow_id": "doc_processor",
            "name": "Обработка документов",
            "description": "Разбирает входящие счета и договоры, вытаскивает реквизиты и сверяет с карточками.",
            "entry": "extract",
            "nodes": {
                "extract": {
                    "node_type": "code",
                    "name": "Извлечение реквизитов",
                    "language": "python",
                    "code": code,
                    "pos_x": 120,
                    "pos_y": 280,
                },
                "verify": {
                    "node_type": "llm_node",
                    "name": "Сверка с карточками",
                    "prompt": "Сверь реквизиты документа с карточкой контрагента и перечисли расхождения.",
                    "tools": [],
                    "llm": {"model": "auto", "temperature": 0.2, "provider": "linnex_llm", "max_tokens": 1024},
                    "pos_x": 440,
                    "pos_y": 280,
                },
            },
            "edges": [
                {"from_node": "extract", "to_node": "verify"},
                {"from_node": "verify", "to_node": None},
            ],
            "variables": {},
            "tags": ["documents", "finance"],
            "branches": {},
            "triggers": {},
            "resources": {},
        },
    ]


async def _seed_agent_memory(client, ns: str = MEMORY_BANK_NAMESPACE) -> dict[str, str]:
    """Банк памяти ассистента продаж: ~45 сущностей и ~80 связей.

    Контент согласован с NETWORKLE-сидом (Аврора, ТехноДар, кофейня) — память
    выглядит как месяцы реальной работы агента по воронке. Для детерминизма
    банк пересобирается: сущности namespace удаляются и создаются заново.
    """
    listed = await _get(client, "/networkle/api/v1/namespaces", params={"limit": 200})
    names = {str(item.get("name") or "") for item in listed.get("items", []) if isinstance(item, dict)}
    if ns not in names:
        resp = await client.post(
            "/networkle/api/v1/namespaces",
            json={
                "name": ns,
                "description": "Долговременная память ассистента продаж.",
                "template_id": "agent_memory",
            },
        )
        if resp.status_code not in (200, 201, 409):
            raise AssertionError(f"POST namespaces -> {resp.status_code}: {resp.text[:500]}")

    existing = await _post(client, "/networkle/api/v1/entities/query", {"limit": 1000, "namespace": ns})
    stale_ids = [
        str(it.get("entity_id") or it.get("id") or "")
        for it in existing.get("items", [])
        if isinstance(it, dict) and (it.get("entity_id") or it.get("id"))
    ]
    if stale_ids:
        await _post(client, "/networkle/api/v1/entities/bulk-delete", {"entity_ids": stale_ids})

    facts_world: list[tuple[str, str]] = [
        ("Аврора Ритейл — сеть из 24 магазинов", "Решения по закупкам принимает Дмитрий Козлов, IT-контур курирует Игорь Савельев."),
        ("Дмитрий Козлов просит материалы до четверга", "По пятницам у него планёрка — всё нужное для решения должно лежать в почте заранее."),
        ("Главная боль Авроры — учёт остатков в 24 точках", "Синхронизация остатков между магазинами и складом сейчас ручная, в таблицах."),
        ("Игорь Савельев скептичен к новым внедрениям", "IT-директор Авроры пережил два неудачных проекта и по умолчанию не верит обещаниям вендоров."),
        ("Аврора работает только по безналу с НДС", "Финансовый отдел не принимает другие формы оплаты — жёсткое требование закупки."),
        ("Авроре критична скорость внедрения", "Хотят запуск к началу квартала: горизонт — 6 недель, не больше."),
        ("Кофейня ИП Смирнова — одна точка у метро", "Небольшой формат, решения принимает сама владелица без согласований."),
        ("Анна Смирнова хочет лояльность и онлайн-заказы", "Постоянные гости просят накопительную программу, офис рядом просит предзаказ ко времени."),
        ("Кофейня готова к пилоту витрины на 2 месяца", "Пилот ограничен одной точкой и бюджетом до 120 тысяч рублей."),
        ("ТехноДар — дистрибьютор электроники, 120 сотрудников", "Отдел продаж 15 человек, свой склад и логистика по регионам."),
        ("Мария Орлова — операционный директор ТехноДар", "Прагматик: отвечает за процессы и смотрит только на цифры и сроки."),
        ("ТехноДар сравнивает нас с самописной связкой", "У них 1С и скрипты на поддержке одного разработчика; считают, что своё дешевле."),
        ("Бюджет ТехноДар на пилот — до 1 млн ₽", "Выделено на 15 мест отдела продаж, финансовый директор в курсе."),
        ("В ТехноДар решение принимает коллегия", "Операционный, финансовый и IT-директора голосуют вместе — нужно убедить всех троих."),
        ("ТехноДар обжёгся на прошлом внедрении NETWORKLE", "Два года назад проект не завершился, подрядчик исчез — отсюда недоверие к срокам."),
        ("Пилот ТехноДар начинается с импорта базы", "Первый шаг — перенос контактов из таблиц, затем агенты поверх данных."),
        ("Отчёт для Дмитрия нужен до полудня пятницы", "Иначе он не успевает включить цифры в материалы планёрки."),
        ("Аврора просила кейс ритейла с похожей сетью", "Им важен опыт внедрения в сети от 20 точек, желательно в их регионе."),
    ]
    facts_experience: list[tuple[str, str]] = [
        ("Отправил Дмитрию расчёт на 24 точки", "Расчёт подписки Linnex Pro на всю сеть ушёл в четверг утром, копия Игорю."),
        ("Подготовил демо-ссылку витрины для Анны", "Тестовая витрина с ассортиментом её кофейни — показывал на встрече."),
        ("Зафиксировал возражение ТехноДар по цене", "После встречи записал: сравнивают с затратами на своего разработчика."),
        ("Передал внедрению план пилота ТехноДар", "План из трёх этапов: импорт базы, настройка воронки, агенты поверх данных."),
        ("Напомнил Анне о старте пилота витрины", "Пилот стартует в понедельник, согласовали точку и ассортимент для вывода."),
    ]

    observations: list[tuple[str, str, str]] = [
        ("Первое впечатление: ТехноДар не готов к бюджету", "После первого звонка казалось, что пилот отложат до следующего года.", "Первичное впечатление, требовало проверки"),
        ("Уточнение: у ТехноДар выделен бюджет до 1 млн ₽", "Финансовый директор подтвердил лимит на 15 мест отдела продаж.", "Подтверждено двумя независимыми упоминаниями"),
        ("Первое впечатление: Анна не торопится", "На первой встрече Анна говорила: посмотрим ближе к лету.", "Первичное впечатление"),
        ("Уточнение: Анна просит старт в этом месяце", "Сезонный спрос в кофейне растёт — хочет витрину к пику.", "Подтверждено последним звонком"),
        ("Первое впечатление: Дмитрий холоден к агентам", "На демо он спрашивал только про таблицы и импорт.", "Первичное впечатление"),
        ("Уточнение: Дмитрий сам просит демо агентов", "После отчёта по воронке попросил показать агентов для отдела продаж.", "Подтверждено письмом от четверга"),
        ("Аврора выходит на финальное согласование", "Все материалы у закупки, решение ожидается на ближайшей планёрке.", "Следим еженедельно"),
        ("Главный риск сделки Авроры — скепсис IT-директора", "Игорь Савельев может заблокировать решение без контроля и ответов по безопасности.", "Высокая уверенность"),
        ("Кофейня — идеальный быстрый пилот", "Один принимающий решение, маленький масштаб, быстрый цикл.", "Подтверждено историей переговоров"),
        ("ТехноДар отвечает быстрее на письма с цифрами", "На общие аргументы реагируют медленно, на расчёты — в тот же день.", "Проверено трижды"),
        ("Аврору убеждает план внедрения по неделям", "Предсказуемость этапов снимает страх затягивания.", "Высокая уверенность"),
    ]
    mental_models: list[tuple[str, str, str]] = [
        ("Как продавать ТехноДар", "Как вести переговоры с ТехноДар?", "Цифрами и стоимостью владения: сравнивать с полной ценой самописной связки — зарплата разработчика, поддержка, простой, а не с ценой подписки."),
        ("Что убеждает Дмитрия Козлова", "Что работает в переговорах с Дмитрием?", "Скорость и предсказуемость: план по неделям с контрольными точками и ответственными, без абстрактных обещаний."),
        ("Как работать с Анной Смирновой", "Как показывать продукт Анне?", "Только на её данных: короткое живое демо до 20 минут вместо презентации, сразу с её ассортиментом и ценами."),
        ("Снятие возражения по цене у ТехноДар", "Как отвечать на «самописное дешевле»?", "Разобрать стоимость владения: найм и удержание разработчика, риск ухода, отсутствие развития — против готовой платформы."),
        ("Как вовлекать Игоря Савельева", "Как снять скепсис IT-директора Авроры?", "Дать контроль: тестовый контур, честные ограничения, прямые ответы про безопасность и изоляцию данных."),
        ("Когда звонить клиентам Авроры", "В какое время дозвониться до закупки Авроры?", "До полудня будней; после четырёх у Дмитрия операционные совещания, пятница после обеда мертва."),
        ("Пилот снимает страх внедрения", "Как снимать страх большого внедрения у клиентов?", "Предлагать ограниченный пилот: малый бюджет, одна точка или один отдел, результат за 2–6 недель. Сработало на кофейне, применимо к ТехноДару и Авроре."),
    ]

    created_ids: dict[str, str] = {}

    async def add_entity(entity_type: str, name: str, desc: str, attributes: dict[str, Any]) -> str:
        e = await _post(
            client,
            "/networkle/api/v1/entities",
            {
                "entity_type": entity_type,
                "namespace": ns,
                "name": name,
                "description": desc,
                "attributes": attributes,
            },
        )
        eid = str(e.get("entity_id") or e.get("id") or "")
        created_ids[name] = eid
        return eid

    for name, desc in facts_world:
        await add_entity("fact", name, desc, {"kind": "world"})
    for name, desc in facts_experience:
        await add_entity("fact", name, desc, {"kind": "experience"})
    for name, desc, confidence in observations:
        await add_entity("observation", name, desc, {"confidence_note": confidence})
    for name, question, answer in mental_models:
        await add_entity("mental_model", name, answer, {"question": question, "answer": answer})

    rel_specs: list[tuple[str, str, str]] = [
        ("Уточнение: у ТехноДар выделен бюджет до 1 млн ₽", "Первое впечатление: ТехноДар не готов к бюджету", "supersedes"),
        ("Уточнение: Анна просит старт в этом месяце", "Первое впечатление: Анна не торопится", "supersedes"),
        ("Уточнение: Дмитрий сам просит демо агентов", "Первое впечатление: Дмитрий холоден к агентам", "supersedes"),
    ]

    aurora_cluster = [
        "Аврора Ритейл — сеть из 24 магазинов",
        "Дмитрий Козлов просит материалы до четверга",
        "Главная боль Авроры — учёт остатков в 24 точках",
        "Игорь Савельев скептичен к новым внедрениям",
        "Аврора работает только по безналу с НДС",
        "Авроре критична скорость внедрения",
        "Отчёт для Дмитрия нужен до полудня пятницы",
        "Аврора просила кейс ритейла с похожей сетью",
        "Отправил Дмитрию расчёт на 24 точки",
    ]
    techno_cluster = [
        "ТехноДар — дистрибьютор электроники, 120 сотрудников",
        "Мария Орлова — операционный директор ТехноДар",
        "ТехноДар сравнивает нас с самописной связкой",
        "Бюджет ТехноДар на пилот — до 1 млн ₽",
        "В ТехноДар решение принимает коллегия",
        "ТехноДар обжёгся на прошлом внедрении NETWORKLE",
        "Пилот ТехноДар начинается с импорта базы",
        "Зафиксировал возражение ТехноДар по цене",
        "Передал внедрению план пилота ТехноДар",
    ]
    coffee_cluster = [
        "Кофейня ИП Смирнова — одна точка у метро",
        "Анна Смирнова хочет лояльность и онлайн-заказы",
        "Кофейня готова к пилоту витрины на 2 месяца",
        "Подготовил демо-ссылку витрины для Анны",
        "Напомнил Анне о старте пилота витрины",
    ]

    for cluster in (aurora_cluster, techno_cluster, coffee_cluster):
        for i, name in enumerate(cluster):
            for step in (1, 2):
                rel_specs.append((name, cluster[(i + step) % len(cluster)], "related_to"))

    obs_links = [
        ("Аврора выходит на финальное согласование", "Аврора Ритейл — сеть из 24 магазинов"),
        ("Аврора выходит на финальное согласование", "Отправил Дмитрию расчёт на 24 точки"),
        ("Главный риск сделки Авроры — скепсис IT-директора", "Игорь Савельев скептичен к новым внедрениям"),
        ("Аврору убеждает план внедрения по неделям", "Авроре критична скорость внедрения"),
        ("Кофейня — идеальный быстрый пилот", "Кофейня готова к пилоту витрины на 2 месяца"),
        ("ТехноДар отвечает быстрее на письма с цифрами", "ТехноДар сравнивает нас с самописной связкой"),
        ("Уточнение: у ТехноДар выделен бюджет до 1 млн ₽", "Бюджет ТехноДар на пилот — до 1 млн ₽"),
        ("Уточнение: Дмитрий сам просит демо агентов", "Аврора Ритейл — сеть из 24 магазинов"),
        ("Уточнение: Анна просит старт в этом месяце", "Анна Смирнова хочет лояльность и онлайн-заказы"),
    ]
    rel_specs.extend((src, dst, "related_to") for src, dst in obs_links)

    mm_links = [
        ("Как продавать ТехноДар", "ТехноДар отвечает быстрее на письма с цифрами"),
        ("Снятие возражения по цене у ТехноДар", "ТехноДар отвечает быстрее на письма с цифрами"),
        ("Снятие возражения по цене у ТехноДар", "Зафиксировал возражение ТехноДар по цене"),
        ("Что убеждает Дмитрия Козлова", "Аврору убеждает план внедрения по неделям"),
        ("Как работать с Анной Смирновой", "Кофейня — идеальный быстрый пилот"),
        ("Как вовлекать Игоря Савельева", "Главный риск сделки Авроры — скепсис IT-директора"),
        ("Как вовлекать Игоря Савельева", "Игорь Савельев скептичен к новым внедрениям"),
        ("Когда звонить клиентам Авроры", "Дмитрий Козлов просит материалы до четверга"),
    ]
    rel_specs.extend((src, dst, "related_to") for src, dst in mm_links)

    exp_links = [
        ("Отправил Дмитрию расчёт на 24 точки", "Аврора просила кейс ритейла с похожей сетью"),
        ("Подготовил демо-ссылку витрины для Анны", "Анна Смирнова хочет лояльность и онлайн-заказы"),
        ("Передал внедрению план пилота ТехноДар", "Пилот ТехноДар начинается с импорта базы"),
    ]
    rel_specs.extend((src, dst, "related_to") for src, dst in exp_links)

    # Кросс-кластерные мосты: обобщающая ментальная модель связывает все три
    # кластера в единый граф — так выглядит настоящая память после месяцев работы.
    bridge_links = [
        ("Пилот снимает страх внедрения", "Кофейня готова к пилоту витрины на 2 месяца"),
        ("Пилот снимает страх внедрения", "Пилот ТехноДар начинается с импорта базы"),
        ("Пилот снимает страх внедрения", "ТехноДар обжёгся на прошлом внедрении NETWORKLE"),
        ("Пилот снимает страх внедрения", "Авроре критична скорость внедрения"),
        ("Как работать с Анной Смирновой", "Что убеждает Дмитрия Козлова"),
    ]
    rel_specs.extend((src, dst, "related_to") for src, dst in bridge_links)

    seen: set[tuple[str, str, str]] = set()
    for src_name, dst_name, rel_type in rel_specs:
        if src_name == dst_name:
            continue
        key = (src_name, dst_name, rel_type)
        if key in seen:
            continue
        seen.add(key)
        src_id = created_ids.get(src_name)
        dst_id = created_ids.get(dst_name)
        if not src_id or not dst_id:
            raise AssertionError(f"memory seed: нет id для {src_name!r} или {dst_name!r}")
        await _post(
            client,
            "/networkle/api/v1/relationships",
            {
                "source_entity_id": src_id,
                "target_entity_id": dst_id,
                "relationship_type": rel_type,
                "namespace": ns,
                "weight": 1.0,
            },
        )
    return created_ids


async def _seed_flows(token: str) -> dict[str, Any]:
    async with api_client("flows", token) as client:
        await client.delete("/flows/api/v1/flows/sales_assistant")
        await _post(client, "/flows/api/v1/flows", _marketing_flow_payload())
        for payload in [*_catalog_flow_payloads(), _desktop_memory_flow_payload()]:
            await client.delete(f"/flows/api/v1/flows/{payload['flow_id']}")
            await _post(client, "/flows/api/v1/flows", payload)
    async with api_client("networkle", token) as networkle:
        memory_ids = await _seed_agent_memory(networkle)
    return {
        "flow_id": "sales_assistant",
        "memory_namespace": MEMORY_BANK_NAMESPACE,
        "memory_root_entity_id": memory_ids.get("Пилот снимает страх внедрения", ""),
        "memory_entity_ids": memory_ids,
    }


# === RAG ===


async def _seed_rag(token: str) -> dict[str, Any]:
    docs = (
        (
            "marketing-shop-guide",
            "Гайд по витрине Shop",
            "Запуск: создайте витрину из шаблона (кафе, пекарня, магазин, пиццерия). "
            "Загрузите фото товаров — сид уже содержит ~70 изображений. Опубликуйте "
            "slug — витрина доступна на <slug>.linnex.io. Возможности: корзина и "
            "оформление заказа без регистрации, модификаторы (размеры, добавки, "
            "составы), программа лояльности «N-я покупка — награда», баннеры, "
            "акции и промокоды.",
        ),
        (
            "marketing-networkle-playbook",
            "NETWORKLE: плейбук продаж",
            "Воронка из связей сущностей: заметки упоминают компании и контакты, "
            "сделки принадлежат компаниям и назначены менеджерам. Задачи активности "
            "хранятся в WorkItem и видны на досках. AI-анализ заметок предлагает "
            "следующие шаги и связи.",
        ),
        (
            "marketing-support-faq",
            "FAQ: частые вопросы",
            "Витрина: заказы принимаются анонимно по публичной ссылке. Синк: каналы, "
            "треды и звонки в одном пространстве. Wiki: дерево страниц с RAG-индексом "
            "и публичным сайтом. Geo: маршруты, зоны и изохроны на PostGIS.",
        ),
    )
    async with api_client("rag", token) as client:
        for document_id, name, text in docs:
            await _post(
                client,
                "/rag/api/v1/namespaces/default/ingest-text",
                {
                    "document_id": document_id,
                    "document_name": name,
                    "text": text,
                },
            )
    return {"document_ids": [d[0] for d in docs]}


# === Orchestrator ===


async def _seed_stock(token: str, stock_di: Any = None) -> dict[str, Any]:
    """Розничный склад электроники: топология РЦ, товары, приёмки со
    стадиями, перемещения — реальные остатки и valuation-слои."""
    if stock_di is not None:
        # Виртуальный контур компании обязателен до первого склада
        # (idle-init в shots-прогоне не успевает/не зовётся) — как seed_demo_shops.
        company = await Company.get(ui_e2e_company_id())
        user = await User.get(owner_user_id())
        if company is not None and user is not None:
            ctx = build_job_context(
                company=company,
                user=user,
                host=f"{company.subdomain}.lvh.me",
                trace_id=f"shots-seed-stock:{ui_e2e_company_id()}",
                session_id=f"shots-seed-stock:{ui_e2e_company_id()}",
                channel="test",
            )
            _ = set_context(ctx)
            try:
                await stock_di.company_init_service.init_company_stock(
                    company_id=ui_e2e_company_id()
                )
            finally:
                clear_context()
    async with api_client("stock", token) as client:
        # --- склад RETAIL ---
        warehouses = await _get(client, "/stock/api/v1/warehouses", params={"limit": 100})
        warehouse_id = ""
        for w in warehouses.get("items", []):
            if isinstance(w, dict) and w.get("code") == "RETAIL":
                warehouse_id = str(w.get("warehouse_id") or "")
                break
        if not warehouse_id:
            wh = await _post(
                client,
                "/stock/api/v1/warehouses",
                {
                    "code": "RETAIL",
                    "name": "Розничный склад",
                    "layout_preset": "distribution_center",
                    "removal_strategy": "fifo",
                },
            )
            warehouse_id = str(wh.get("warehouse_id"))

        # --- ЕИ: штуки ---
        uoms = await _get(client, "/stock/api/v1/uoms")
        uom_id = ""
        for u in uoms.get("items", []):
            if isinstance(u, dict) and str(u.get("name", "")).lower() in ("шт", "шт.", "pcs", "units", "unit"):
                uom_id = str(u.get("uom_id") or u.get("id") or "")
                break
        if not uom_id and uoms.get("items"):
            first = uoms["items"][0]
            uom_id = str(first.get("uom_id") or first.get("id") or "")
        if not uom_id:
            raise RuntimeError("stock seed: no uom available")

        # --- товары розницы ---
        products_spec = [
            ("Смартфон Aurora X5 128GB", "EL-PHN-001", 42990, "Электроника", ["4601234567891"]),
            ("Смартфон Aurora X5 256GB", "EL-PHN-002", 48990, "Электроника", ["4601234567892"]),
            ("Ноутбук Vector Pro 14", "EL-NBK-001", 89990, "Ноутбуки", ["4601234567893"]),
            ("Ноутбук Vector Air 13", "EL-NBK-002", 74990, "Ноутбуки", ["4601234567894"]),
            ("Наушники PulseBuds Pro", "EL-AUD-001", 12990, "Аудио", ["4601234567895"]),
            ("Колонка WaveBox Mini", "EL-AUD-002", 6990, "Аудио", ["4601234567896"]),
            ("Умные часы Chrono S2", "EL-WCH-001", 18990, "Носимые", ["4601234567897"]),
            ("Планшет Slate Tab 11", "EL-TAB-001", 34990, "Планшеты", ["4601234567898"]),
            ("Зарядная станция VoltHub 65W", "EL-ACC-001", 3490, "Аксессуары", ["4601234567899"]),
            ("Кабель USB-C braided 2м", "EL-ACC-002", 1290, "Аксессуары", ["4601234567900"]),
            ("Монитор UltraView 27 4K", "EL-MON-001", 32990, "Мониторы", ["4601234567901"]),
            ("Клавиатура MechType K87", "EL-ACC-003", 8990, "Аксессуары", ["4601234567902"]),
        ]
        existing_products = await _get(
            client, "/stock/api/v1/products", params={"limit": 500}
        )
        by_sku = {
            str(pr.get("sku")): str(pr.get("product_id") or pr.get("id") or "")
            for pr in existing_products.get("items", [])
            if isinstance(pr, dict) and pr.get("sku")
        }
        product_ids: dict[str, str] = {}
        for name, sku, price, category, barcodes in products_spec:
            pid = by_sku.get(sku, "")
            if not pid:
                created = await _post(
                    client,
                    "/stock/api/v1/products",
                    {
                        "name": name,
                        "sku": sku,
                        "uom_id": uom_id,
                        "valuation_method": "fifo",
                        "standard_price": price,
                        "tracking": "none",
                        "is_storable": True,
                        "category": category,
                        "barcodes": barcodes,
                    },
                )
                pid = str(created.get("product_id") or created.get("id") or "")
            product_ids[sku] = pid

        # --- типы операций склада ---
        op_types = await _get(
            client, "/stock/api/v1/operation-types", params={"warehouse_id": warehouse_id}
        )
        incoming_id = ""
        outgoing_id = ""
        for op in op_types.get("items", []):
            if not isinstance(op, dict):
                continue
            if op.get("code") == "incoming":
                incoming_id = str(op.get("operation_type_id") or op.get("id") or "")
            elif op.get("code") == "outgoing":
                outgoing_id = str(op.get("operation_type_id") or op.get("id") or "")

        # --- приёмки: validate даёт остатки и valuation ---
        transfers_existing = await _get(
            client,
            "/stock/api/v1/transfers",
            params={"warehouse_id": warehouse_id, "limit": 200},
        )
        existing_origins = {
            str(t.get("origin_document_id"))
            for t in transfers_existing.get("items", [])
            if isinstance(t, dict) and t.get("origin_document_id")
        }
        receipts = [
            ("PO-2024-118", [("EL-PHN-001", 24, 38500), ("EL-PHN-002", 12, 44100), ("EL-AUD-001", 60, 9400)]),
            ("PO-2024-121", [("EL-NBK-001", 8, 78500), ("EL-TAB-001", 15, 29900), ("EL-WCH-001", 20, 15200)]),
            ("PO-2024-125", [("EL-ACC-001", 80, 2400), ("EL-ACC-002", 150, 700), ("EL-AUD-002", 40, 4900), ("EL-MON-001", 10, 27500), ("EL-ACC-003", 25, 6800), ("EL-NBK-002", 6, 64000)]),
        ]
        for origin, lines in receipts:
            if origin in existing_origins:
                continue
            moves = [
                {
                    "product_id": product_ids[sku],
                    "product_qty": qty,
                    "uom_id": uom_id,
                    "unit_price": price,
                }
                for sku, qty, price in lines
            ]
            transfer = await _post(
                client,
                "/stock/api/v1/transfers",
                {
                    "warehouse_id": warehouse_id,
                    "operation_type_id": incoming_id,
                    "origin_document_type": "purchase_order",
                    "origin_document_id": origin,
                    "moves": moves,
                },
            )
            tid = str(transfer.get("transfer_id") or transfer.get("id") or "")
            await _post(client, f"/stock/api/v1/transfers/{tid}/confirm", {})
            await _post(client, f"/stock/api/v1/transfers/{tid}/assign", {})
            await _post(client, f"/stock/api/v1/transfers/{tid}/validate", {"transfer_id": tid})

        # --- исходящая в работе: собранный, но не отгруженный заказ ---
        if "SO-2024-340" not in existing_origins and outgoing_id:
            moves = [
                {"product_id": product_ids["EL-PHN-001"], "product_qty": 2, "uom_id": uom_id},
                {"product_id": product_ids["EL-AUD-001"], "product_qty": 1, "uom_id": uom_id},
                {"product_id": product_ids["EL-ACC-002"], "product_qty": 3, "uom_id": uom_id},
            ]
            transfer = await _post(
                client,
                "/stock/api/v1/transfers",
                {
                    "warehouse_id": warehouse_id,
                    "operation_type_id": outgoing_id,
                    "origin_document_type": "sales_order",
                    "origin_document_id": "SO-2024-340",
                    "priority": 5,
                    "moves": moves,
                },
            )
            tid = str(transfer.get("transfer_id") or transfer.get("id") or "")
            await _post(client, f"/stock/api/v1/transfers/{tid}/confirm", {})
            await _post(client, f"/stock/api/v1/transfers/{tid}/assign", {})

        return {"warehouse_id": warehouse_id}


async def seed_service_content(*, token: str, member_token: str | None = None, stock_di: Any = None) -> dict[str, Any]:
    seeds: dict[str, Any] = {}
    results = await asyncio.gather(
        _seed_networkle(token),
        _seed_sync(token, member_token),
        _seed_worktracker(token),
        _seed_wiki(token),
        _seed_office(token),
        _seed_flows(token),
        _seed_rag(token),
        _seed_stock(token, stock_di),
        return_exceptions=True,
    )
    keys = ("networkle", "sync", "worktracker", "wiki", "office", "flows", "rag", "stock")
    for key, res in zip(keys, results):
        if isinstance(res, BaseException):
            seeds[key] = {"error": f"{type(res).__name__}: {res}"}
        else:
            seeds[key] = res
    return seeds
