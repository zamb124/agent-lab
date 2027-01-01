# Отбор иллюстраций Linnex

1 января 2027 года. Публикационные версии привязаны к [карточкам](../brandbook.md). Здесь указаны исходники для повторной съёмки. Полный исходник может содержать служебные поля за границей кадра. Не отдавать его в каталог.

- **AI Studio** — apps/frontend/ui/assets/images/land/optimized/flows-editor.png
- **AI Router** — предварительный показ на https://linnex.io/products/ai-router со своим ключом.
- **Memory** — apps/frontend/ui/assets/images/land/optimized/flows-memory-recall.png
- **Linnex Desktop** — Демонстрационный диалог в FlowUIConversation. Учебный пример, без обращения к модели и клиентским данным.
- **Задачи** — apps/frontend/ui/assets/images/land/optimized/worktracker-my.png
- **Документы** — docs/scenarios/office/public/public-link-preview/public-link-preview--03-document-content-visible.png
- **Wiki** — docs/scenarios/wiki/access/public-link/public-link--04-public-subpage-opened.png
- **Sync** — Демонстрационный диалог в SyncMessageBubble. Учебный пример, без обращения к модели и клиентским данным.
- **Shop** — apps/frontend/ui/assets/images/land/optimized/shop-cafe-product.png
- **Склад** — apps/frontend/ui/assets/images/land/optimized/stock-valuation.png
- **Geo** — docs/scenarios/geo/route_lab/route-lab/route-lab--03-route-built.png
- **NetWorkle** — apps/frontend/ui/assets/images/land/optimized/flows-memory-graph.png
- **Linnex MCP** — Демонстрационный диалог в FlowUIConversation. Учебный пример, без обращения к модели и клиентским данным.
- **Ресторан** — apps/frontend/ui/assets/images/land/optimized/solution-restaurant-cart.webp
- **Кофейня** — apps/frontend/ui/assets/images/land/optimized/solution-coffee-shop-cart.webp
- **Цветочный магазин** — apps/frontend/ui/assets/images/land/optimized/solution-flowers-product.webp
- **Нейроюрист** — apps/frontend/ui/assets/images/land/optimized/solution-lawyer-details-ru.webp

Контрольный сюжет для Shop — кофейня «Свет», меню, десерт и оформление заказа. Для NetWorkle — граф и связи. Не выдавать учебные данные за историю клиента. Для точных условий и доступности использовать страницу продукта.

## Проверка выпуска

1 января 2027 года сопоставили 12 продуктов и 4 решения с PUBLIC_PAGES и публичным llms.txt. Для MCP есть отдельная карточка. В каждой из 17 карточек есть описание, кадр с подписью и первый шаг после бесплатного создания компании.

- review_ru.py не дал подсказок по финальным вариантам 17 карточек. Вручную проверять согласование условий и иллюстрации при каждой новой подаче.
- В GigaCheck проверяли заголовок, два абзаца и первый шаг каждой карточки. Первый вариант Memory получил AI. После уточнения истории про пятничную планёрку повторная проверка дала HUMAN. Финальный результат — HUMAN для 17 из 17. Вердикт классификатора не подтверждает авторство. Отдельное утверждение человеком не зафиксировано.
- Ещё четыре раздела про запуск, приложения, поиск и подключение, три коротких описания для анкет и три текста MCP получили HUMAN. Подписи, отдельные короткие слоганы и технические поля не оценивались как самостоятельная проза.
- Для внешнего размещения сверять актуальность экрана, тарифа и правила конкретной редакции. Источник условий — [сайт Linnex](https://linnex.io/#costs).
