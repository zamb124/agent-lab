"""Документационный сценарий Shop: заказ на витрине глазами покупателя.

Маршрут покупателя: открыть витрину на телефоне, добавить позицию в
корзину, указать адрес доставки, войти по номеру телефона и получить
номер заказа.
"""

from __future__ import annotations

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.test_shop_customer_auth_e2e import _page_url
from tests.ui.e2e.test_shop_delivery_e2e import (
    _emulator_auth,
)
from tests.ui.e2e.test_shop_delivery_e2e import (
    zoned_storefront,  # noqa: F401 — фикстура pytest регистрируется по имени биндинга
)
from tests.ui.e2e.test_shop_feed_e2e import _PHONE
from tests.ui.e2e.test_shop_storefront_desktop import Storefront
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="shop",
    tag="storefront",
    doc_slug="storefront-checkout",
    title="Заказ на витрине глазами покупателя",
    title_en="Ordering on the storefront as a customer",
    description=(
        "**Для чего:** увидеть, что чувствует ваш покупатель — от "
        "открытия меню до номера заказа, без всяких установок.\n\n"
        "**Какие проблемы решает:** непонятно, удобно ли заказывать у "
        "вас. Здесь весь путь: корзина, адрес с подсказками, зона "
        "доставки, вход по телефону и готовый заказ.\n\n"
        "**Результат:** заказ оформлен и попал в личный кабинет "
        "покупателя — вкладка «Заказы» сигналит активной точкой."
    ),
    description_en=(
        "**Purpose:** see what your customer experiences — from opening "
        "the menu to the order number, no setup needed.\n\n"
        "**Problems solved:** it is unclear whether ordering from you is "
        "convenient. Here is the whole path: cart, address suggestions, "
        "delivery zone, phone sign-in and a ready order.\n\n"
        "**Result:** the order is placed and sits in the customer's "
        "account — the Orders tab signals with an active dot."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120, func_only=True)
async def test_storefront_checkout(
    page: Page,
    zoned_storefront: Storefront,
    unique_id: str,
    scenario: ScenarioRecorder,
) -> None:
    await page.set_viewport_size(_PHONE)

    _ = await page.goto(
        f"{_page_url(zoned_storefront.slug)}?tmode=light", wait_until="load"
    )
    await expect(page.locator(".item").first).to_be_visible(timeout=30_000)
    await scenario.step(
        "Витрина на телефоне покупателя",
        page,
        focus=None,
        screenshot_name="storefront-menu",
        label_en="Storefront on the customer's phone",
        details=(
            "Покупатель открывает ссылку на витрину и видит меню с "
            "категориями и ценами. У каждой позиции — кнопка добавления "
            "в корзину."
        ),
        details_en=(
            "The customer opens the storefront link and sees the menu "
            "with categories and prices. Each item has an add-to-cart "
            "button."
        ),
    )

    await page.locator(
        f".item[data-pid='{zoned_storefront.plain_product_id}'] .add"
    ).click()
    await expect(page.locator("#cart.show")).to_be_visible()
    await page.locator("#cart").click()
    await expect(page.locator("#sheet.show")).to_be_visible()
    await scenario.step(
        "Корзина и оформление",
        page,
        focus=page.locator("#sheet"),
        screenshot_name="cart-sheet",
        label_en="Cart and checkout",
        details=(
            "Внизу появилась корзина с суммой. Она открывает лист "
            "оформления: способ получения, адрес и детали заказа."
        ),
        details_en=(
            "A cart with the total appeared at the bottom. It opens the "
            "checkout sheet: pickup method, address and order details."
        ),
    )

    await page.locator("#ca").fill("Тверская")
    sug = page.locator("#caSug")
    await expect(sug.locator(".sugrow").first).to_be_visible(timeout=15_000)
    await sug.locator(".sugrow").first.click()
    await expect(page.locator("#zoneStat")).to_have_class(
        "zstat ok", timeout=15_000
    )
    await page.locator("#dflat").fill("12")
    await page.locator("#dentrance").fill("3")
    await scenario.step(
        "Адрес с подсказками и зоной доставки",
        page,
        focus=page.locator("#ca"),
        screenshot_name="address-zone",
        label_en="Address suggestions and delivery zone",
        details=(
            "Адрес подсказывается по мере ввода — покупателю не нужно "
            "помнить точное написание. Система сразу проверяет, входит ли "
            "точка в зону доставки: зелёный бейдж — привезём."
        ),
        details_en=(
            "The address is suggested while typing — no need to remember "
            "the exact spelling. The system instantly checks whether the "
            "point falls in the delivery zone: green badge — we deliver."
        ),
    )

    await page.locator(".amapbtn").click()
    sheet = page.locator("#asheet")
    await expect(sheet).to_have_class("sheet show", timeout=10_000)
    await expect(sheet.locator("platform-map canvas")).to_be_visible(timeout=45_000)
    await expect(sheet.locator("#amapName")).not_to_contain_text(
        "Определяем", timeout=20_000
    )
    await expect(sheet.locator("#amapBtn")).to_be_enabled(timeout=15_000)
    await page.wait_for_timeout(2500)
    await scenario.step(
        "Или точку можно ткнуть на карте",
        page,
        focus=None,
        screenshot_name="address-map-pick",
        label_en="Or pick the point on the map",
        details=(
            "Адрес необязательно печатать: кнопка с картой открывает "
            "интерактивную карту города. Покупатель двигает карту, а метка "
            "сама определяет адрес под ней — удобно, когда точное название "
            "улицы неизвестно. Кнопка «Доставить сюда» подтверждает точку."
        ),
        details_en=(
            "Typing is optional: the map button opens an interactive city "
            "map. The customer pans the map and the pin resolves the "
            "address beneath it — handy when the exact street name is "
            "unknown. The «Deliver here» button confirms the point."
        ),
    )
    await sheet.locator("#amapBtn").click()
    await expect(sheet).not_to_have_class("sheet show")
    await expect(page.locator("#zoneStat")).to_have_class(
        "zstat ok", timeout=15_000
    )

    await page.locator("#payBtn").click()
    await _emulator_auth(page, f"+7999{int(unique_id[:8], 16) % 10**7:07d}")
    await expect(page.locator(".done .code")).to_be_visible(timeout=20_000)
    await scenario.step(
        "Заказ создан",
        page,
        focus=None,
        screenshot_name="order-done",
        label_en="Order created",
        details=(
            "Покупатель подтверждает номер телефона — пароль и регистрация "
            "не нужны. Заказ получает номер и сразу уходит в вашу доску "
            "заказов."
        ),
        details_en=(
            "The customer confirms their phone number — no password or "
            "registration needed. The order gets a number and goes "
            "straight to your orders board."
        ),
    )

    _ = await page.goto(
        f"{_page_url(zoned_storefront.slug)}?tmode=light", wait_until="load"
    )
    orders_tab = page.locator('.acctnav [data-tab="orders"]')
    await expect(orders_tab).to_have_class("has-active", timeout=15_000)
    await scenario.step(
        "Заказ в личном кабинете",
        page,
        focus=None,
        screenshot_name="orders-active",
        label_en="Order in the account",
        details=(
            "**Демонстрация результата.** Вернувшись на витрину, покупатель видит пульсирующую точку "
            "на вкладке «Заказы» — там статус его заказа в реальном "
            "времени.\n\n"
            "**Итог.** Теперь вы знаете весь путь покупателя: от выбора "
            "позиции и адреса до номера заказа и контроля его статуса."
        ),
        details_en=(
            "**Result demonstration.** Back on the storefront, the customer sees a pulsing dot on "
            "the Orders tab — that is where the order status lives in "
            "real time.\n\n"
            "**Summary.** You now know the customer's full path: from "
            "choosing an item and address to the order number and status."
        ),
    )


@pytest.mark.scenario(
    service="shop",
    tag="storefront",
    doc_slug="storefront-mobile",
    title="Витрина на телефоне покупателя",
    title_en="The storefront on the customer's phone",
    description=(
        "**Для чего:** большинство заказов приходят с телефона — здесь "
        "видно, как ваша витрина выглядит и работает в руке.\n\n"
        "**Какие проблемы решает:** меню, корзина и оформление сделаны "
        "под палец: карточки крупные, корзина выезжает снизу, кабинет — "
        "вкладками. Ничего устанавливать не нужно.\n\n"
        "**Результат:** покупатель проходит весь путь одной рукой: "
        "меню → корзина → заказ → свой кабинет."
    ),
    description_en=(
        "**Purpose:** most orders come from phones — this shows how "
        "your storefront looks and works in a hand.\n\n"
        "**Problems solved:** menu, cart and checkout are made for a "
        "thumb: large cards, a bottom cart sheet, an account in tabs. "
        "Nothing to install.\n\n"
        "**Result:** the customer walks the whole path one-handed: "
        "menu → cart → order → account."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120, func_only=True)
async def test_storefront_mobile(
    page: Page,
    zoned_storefront: Storefront,
    scenario: ScenarioRecorder,
) -> None:
    await page.set_viewport_size(_PHONE)
    _ = await page.goto(
        f"{_page_url(zoned_storefront.slug)}?tmode=light", wait_until="load"
    )
    await expect(page.locator(".item").first).to_be_visible(timeout=30_000)
    await scenario.step(
        "Меню на телефоне",
        page,
        focus=None,
        screenshot_name="mobile-menu",
        label_en="Menu on the phone",
        details=(
            "Витрина открывается прямо по ссылке — приложение не нужно. "
            "Карточки блюд крупные, цена и кнопка «+» под большим "
            "пальцем."
        ),
        details_en=(
            "The storefront opens straight from a link — no app needed. "
            "Dish cards are large, price and the + button sit under the "
            "thumb."
        ),
    )

    await page.locator(
        f".item[data-pid='{zoned_storefront.plain_product_id}'] .add"
    ).click()
    await expect(page.locator("#cart.show")).to_be_visible()
    await scenario.step(
        "Добавьте позицию в корзину",
        page,
        focus=page.locator("#cart"),
        screenshot_name="mobile-cart-bar",
        label_en="Add an item to the cart",
        details=(
            "Нажмите «+» на карточке позиции. Внизу появится панель корзины "
            "с количеством товаров и общей суммой, поэтому результат выбора "
            "виден сразу."
        ),
        details_en=(
            "Tap + on an item card. A cart bar appears at the bottom with "
            "the item count and total, so the result of the choice is visible "
            "right away."
        ),
    )
    await page.locator("#cart").click()
    await expect(page.locator("#sheet.show")).to_be_visible()
    await scenario.step(
        "Корзина выезжает снизу",
        page,
        focus=page.locator("#sheet"),
        screenshot_name="mobile-cart-sheet",
        label_en="Cart slides from the bottom",
        details=(
            "Корзина — выезжающий лист снизу экрана, как в привычных "
            "приложениях доставки. Сумма и кнопка оформления всегда "
            "на виду."
        ),
        details_en=(
            "The cart is a bottom sheet, like in familiar delivery "
            "apps. Total and the checkout button are always visible."
        ),
    )

    pay_button = page.locator("#payBtn")
    await expect(pay_button).to_be_visible()
    await scenario.step(
        "Проверьте готовность к оформлению",
        page,
        focus=None,
        screenshot_name="mobile-checkout-ready",
        label_en="Check checkout readiness",
        details=(
            "**Демонстрация результата.** В открытой корзине видны способы "
            "получения, адрес и кнопка оформления. Это подтверждает, что "
            "мобильная витрина ведёт покупателя к заказу без установки "
            "приложения.\n\n"
            "**Итог.** Теперь вы умеете проверить меню, корзину и оформление "
            "на экране телефона."
        ),
        details_en=(
            "**Result demonstration.** The open cart shows fulfillment "
            "methods, address and the checkout button. This confirms the "
            "mobile storefront leads the customer to an order without an "
            "installed app.\n\n"
            "**Summary.** You can now check the menu, cart and checkout on "
            "a phone screen."
        ),
    )
