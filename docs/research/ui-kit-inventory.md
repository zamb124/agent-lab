# Linnex · Проверка UI Kit после миграции

[Исходное дизайн-ревью](ui-kit-design-review.md) · 13 декабря 2026 · [Правила полей](../../.cursor/rules/ui_fields.mdc) · [Матричный тест](../../tests/frontend_core/browser/components/control-matrix.spec.ts)

<a id="apps"></a>
## A. Приложения

Число вхождений открывающих тегов в исходных шаблонах TypeScript `apps/*/ui`. Метрики показывают состав кода. Количество элементов на реально отрисованном экране зависит от данных и ветвления. `button` включает строки меню, переключатели, ячейки, элементы холста и кнопки со штатными стилями `buttonStyles`. Нативный ввод включает `input`, `select` и `textarea`.

| Сервис | Файлы TS | platform-field | Оболочка | Поиск | Нативный ввод | platform-button | button | Пустое состояние |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| [networkle](../../apps/networkle/ui) | 101 | 78 | 2 | 6 | 13 | 13 | 256 | 77 |
| [flows](../../apps/flows/ui) | 203 | 265 | 1 | 15 | 2 | 328 | 0 | 93 |
| [frontend](../../apps/frontend/ui) | 131 | 151 | 1 | 0 | 6 | 31 | 173 | 80 |
| [geo](../../apps/geo/ui) | 12 | 11 | 0 | 0 | 0 | 12 | 16 | 0 |
| [office](../../apps/office/ui) | 43 | 8 | 0 | 0 | 0 | 2 | 83 | 13 |
| [provider_litserve](../../apps/provider_litserve/ui) | 6 | 3 | 0 | 0 | 0 | 0 | 4 | 2 |
| [rag](../../apps/rag/ui) | 12 | 3 | 0 | 0 | 0 | 0 | 7 | 8 |
| [shop](../../apps/shop/ui) | 20 | 81 | 0 | 0 | 1 | 81 | 45 | 11 |
| [stock](../../apps/stock/ui) | 44 | 35 | 0 | 4 | 5 | 27 | 54 | 31 |
| [sync](../../apps/sync/ui) | 56 | 16 | 0 | 1 | 4 | 28 | 65 | 11 |
| [wiki](../../apps/wiki/ui) | 19 | 5 | 0 | 2 | 2 | 15 | 17 | 13 |
| [worktracker](../../apps/worktracker/ui) | 39 | 16 | 0 | 0 | 0 | 1 | 30 | 14 |
| **Всего** | 686 | 672 | 4 | 28 | 33 | 538 | 750 | 353 |

<a id="api"></a>
## B. Контракт полей

Устранены 22 исходных несоответствия. Для строки пароля применяется `input-type="password"`, у редактируемого поля задан `mode="edit"`, варианты перечисления передаются через `.config`, событие — `change`. Список типов валидируется при рендере. Ноль совпадений проверяет `make check-field-canon`. [Негативные тесты](../../tests/scripts/test_ui_field_contract.py) отдельно проверяют срабатывание правил.

<a id="tokens"></a>
## C. Оформление

Убраны 89 локальных переопределений в шаблонах и ещё семь в Office HTML. Проверка охватывает свойства полей, календаря и кнопок, запреты масштабирования и локальные литералы цветов в Lit CSS, файлах CSS и блоках style. Источник — [токены](../../core/frontend/static/assets/css/tokens.css). Общая оболочка приложения задаётся [PlatformApp](../../core/frontend/static/lib/base/PlatformApp.ts). Автономная тема строится [при сборке](../../scripts/build/flow-theme.ts).

<a id="native"></a>
## D. Поимённая сверка ввода

У 64 исходных точек 33 нативных объявления в сервисах. Все 27 точек выбора файла перешли на [общий шаблон](../../core/frontend/static/lib/components/file-input.ts). Два поисковых экрана используют одну форму, поэтому вызовов выбора файла теперь 26. Фасет биллинга перешёл на `platform-field`. У создания и переименования категории, поиска на главной и в результатах, ввода кода входа и кода операции на терминале теперь по одному объявлению на пару.

| Назначение оставшихся тегов | Количество | Что обязательно при проверке |
|---|---:|---|
| Правка на месте | 9 | Фокус, отмена и подтверждение, отсутствие двойной записи при потере фокуса |
| Выбор строки или флажок | 8 | Имя, изменение по Space и по метке ровно один раз |
| Диапазон | 6 | Подпись, границы, шаг, управление стрелками |
| Составной редактор сообщения | 5 | Перенос, отправка, IME, вставка текста, сохранение черновика |
| Группа радиокнопок | 2 | Стрелки в пределах группы, одна выбранная опция |
| Цвет, публичный поиск, сканер | 3 | Подпись и клавиатура, очистка, мобильная клавиатура, фокус |

Номер соответствует исходному порядку в шаблонах. Колонка «Chromium» показывает, где элемент был найден. «Сценарий» означает отрисовку в штатном браузерном тесте компонента при инвентаризации. «Шаблон» означает отдельный запуск метода рендера с тестовым состоянием в Chromium. Для двух веток категорий дополнительно проверен объединённый редактор. Это разные уровни покрытия. Они не доказывают успешную серверную запись или работу аппаратного сканера. Колонка «Сейчас» ведёт к итоговому объявлению.

| № | Сервис | Исходный файл | Сейчас | Chromium |
|---:|---|---|---|---|
| 1 | networkle | networkle-reflect-ask.ts | [composer · 340](../../apps/networkle/ui/components/networkle-reflect-ask.ts#L340) | Сценарий |
| 2 | networkle | entity-card.ts | [inline-edit · 2017](../../apps/networkle/ui/components/entity-card.ts#L2017) | Сценарий |
| 3 | networkle | entity-card.ts | [renderFileInput · 2620](../../apps/networkle/ui/components/entity-card.ts#L2620) | Сценарий |
| 4 | networkle | graph-search-pill.ts | [range · 250](../../apps/networkle/ui/components/graph-search-pill.ts#L250) | Сценарий |
| 5 | networkle | graph-timeline.ts | [range · 236](../../apps/networkle/ui/components/graph-timeline.ts#L236) | Сценарий |
| 6 | networkle | graph-timeline.ts | [range · 246](../../apps/networkle/ui/components/graph-timeline.ts#L246) | Сценарий |
| 7 | networkle | note-card-view.ts | [composer · 3724](../../apps/networkle/ui/components/note-card-view.ts#L3724) | Сценарий |
| 8 | networkle | note-card-view.ts | [renderFileInput · 3738](../../apps/networkle/ui/components/note-card-view.ts#L3738) | Сценарий |
| 9 | networkle | note-card-view.ts | [inline-edit · 3753](../../apps/networkle/ui/components/note-card-view.ts#L3753) | Сценарий |
| 10 | networkle | access-request-modal.ts | [checkbox · 335](../../apps/networkle/ui/modals/access-request-modal.ts#L335) | Шаблон |
| 11 | networkle | access-request-modal.ts | [range · 355](../../apps/networkle/ui/modals/access-request-modal.ts#L355) | Шаблон |
| 12 | networkle | ai-analysis-modal.ts | [inline-edit · 2176](../../apps/networkle/ui/modals/ai-analysis-modal.ts#L2176) | Сценарий |
| 13 | networkle | ai-analysis-modal.ts | [checkbox · 2209](../../apps/networkle/ui/modals/ai-analysis-modal.ts#L2209) | Сценарий |
| 14 | networkle | ai-analysis-modal.ts | [inline-edit · 2219](../../apps/networkle/ui/modals/ai-analysis-modal.ts#L2219) | Сценарий |
| 15 | networkle | knowledge-import-modal.ts | [renderFileInput · 646](../../apps/networkle/ui/modals/knowledge-import-modal.ts#L646) | Сценарий |
| 16 | networkle | entities-page.ts | [inline-edit · 2080](../../apps/networkle/ui/pages/entities-page.ts#L2080) | Сценарий |
| 17 | flows | flows-agent-skill-editor.ts | [renderFileInput · 798](../../apps/flows/ui/components/agent-skills/flows-agent-skill-editor.ts#L798) | Шаблон |
| 18 | flows | flows-interface-editor.ts | [inline-edit · 677](../../apps/flows/ui/components/interface-editor/flows-interface-editor.ts#L677) | Шаблон |
| 19 | flows | flows-interface-pages-tabs.ts | [inline-edit · 138](../../apps/flows/ui/components/interface-editor/flows-interface-pages-tabs.ts#L138) | Шаблон |
| 20 | flows | flows-interface-properties-panel.ts | [renderFileInput · 491](../../apps/flows/ui/components/interface-editor/flows-interface-properties-panel.ts#L491) | Сценарий |
| 21 | flows | flows-base-node-editor.ts | [renderAttachmentField · 1247](../../apps/flows/ui/components/nodes/flows-base-node-editor.ts#L1247) | Сценарий |
| 22 | flows | flows-code-agent-editor.ts | [renderFileInput · 1385](../../apps/flows/ui/components/nodes/flows-code-agent-editor.ts#L1385) | Шаблон |
| 23 | flows | flows-code-agent-editor.ts | [renderFileInput · 1390](../../apps/flows/ui/components/nodes/flows-code-agent-editor.ts#L1390) | Шаблон |
| 24 | flows | flows-rag-resource-editor.ts | [renderFileInput · 710](../../apps/flows/ui/components/resources/flows-rag-resource-editor.ts#L710) | Сценарий |
| 25 | flows | flows-agent-skill-import-modal.ts | [renderFileInput · 264](../../apps/flows/ui/modals/flows-agent-skill-import-modal.ts#L264) | Сценарий |
| 26 | flows | flows-flow-edit-modal.ts | [renderFileInput · 135](../../apps/flows/ui/modals/flows-flow-edit-modal.ts#L135) | Сценарий |
| 27 | frontend | landing-hero.ts | [search · 99](../../apps/frontend/ui/components/public-search-form.ts#L99) | Шаблон |
| 28 | frontend | landing-hero.ts | [renderFileInput · 128](../../apps/frontend/ui/components/public-search-form.ts#L128) | Шаблон |
| 29 | frontend | landing-roi-calculator.ts | [range · 162](../../apps/frontend/ui/components/landing/landing-roi-calculator.ts#L162) | Шаблон |
| 30 | frontend | landing-roi-calculator.ts | [range · 178](../../apps/frontend/ui/components/landing/landing-roi-calculator.ts#L178) | Шаблон |
| 31 | frontend | create-embed-modal.ts | [radio · 476](../../apps/frontend/ui/modals/create-embed-modal.ts#L476) | Шаблон |
| 32 | frontend | create-embed-modal.ts | [color · 752](../../apps/frontend/ui/modals/create-embed-modal.ts#L752) | Шаблон |
| 33 | frontend | system-access-modal.ts | [radio · 65](../../apps/frontend/ui/modals/system-access-modal.ts#L65) | Шаблон |
| 34 | frontend | billing-admin-page.ts | [platform-field · 2189](../../apps/frontend/ui/pages/admin/billing-admin-page.ts#L2189) | Шаблон |
| 35 | frontend | search-page.ts | [search · 99](../../apps/frontend/ui/components/public-search-form.ts#L99) | Шаблон |
| 36 | frontend | search-page.ts | [renderFileInput · 128](../../apps/frontend/ui/components/public-search-form.ts#L128) | Шаблон |
| 37 | office | document-upload-modal.ts | [renderFileInput · 338](../../apps/office/ui/modals/document-upload-modal.ts#L338) | Шаблон |
| 38 | rag | namespace-page.ts | [renderFileInput · 230](../../apps/rag/ui/pages/namespace-page.ts#L230) | Сценарий |
| 39 | shop | shop-brand-editor.ts | [renderFileInput · 200](../../apps/shop/ui/components/shop-brand-editor.ts#L200) | Сценарий |
| 40 | shop | shop-brand-editor.ts | [renderFileInput · 205](../../apps/shop/ui/components/shop-brand-editor.ts#L205) | Сценарий |
| 41 | shop | shop-category-tree.ts | [inline-edit · 620](../../apps/shop/ui/components/shop-category-tree.ts#L620) | Сценарий |
| 42 | shop | shop-category-tree.ts | [inline-edit · 620](../../apps/shop/ui/components/shop-category-tree.ts#L620) | Сценарий |
| 43 | shop | shop-banner-modal.ts | [renderFileInput · 327](../../apps/shop/ui/modals/shop-banner-modal.ts#L327) | Шаблон |
| 44 | shop | shop-modifiers-modal.ts | [renderFileInput · 457](../../apps/shop/ui/modals/shop-modifiers-modal.ts#L457) | Шаблон |
| 45 | shop | shop-product-modal.ts | [renderFileInput · 466](../../apps/shop/ui/modals/shop-product-modal.ts#L466) | Шаблон |
| 46 | shop | shop-menu-page.ts | [renderFileInput · 1120](../../apps/shop/ui/pages/shop-menu-page.ts#L1120) | Сценарий |
| 47 | shop | shop-menu-page.ts | [renderFileInput · 1237](../../apps/shop/ui/pages/shop-menu-page.ts#L1237) | Сценарий |
| 48 | stock | stock-moves-page.ts | [checkbox · 133](../../apps/stock/ui/pages/stock-moves-page.ts#L133) | Сценарий |
| 49 | stock | stock-settings-pages.ts | [checkbox · 253](../../apps/stock/ui/pages/stock-settings-pages.ts#L253) | Шаблон |
| 50 | stock | stock-settings-pages.ts | [checkbox · 1029](../../apps/stock/ui/pages/stock-settings-pages.ts#L1029) | Шаблон |
| 51 | stock | stock-stock-report-page.ts | [checkbox · 180](../../apps/stock/ui/pages/stock-stock-report-page.ts#L180) | Сценарий |
| 52 | stock | stock-tsd-home-page.ts | [scanner · 25](../../apps/stock/ui/pages/tsd/scan/manual-scan.ts#L25) | Шаблон |
| 53 | stock | stock-tsd-login-page.ts | [scanner · 25](../../apps/stock/ui/pages/tsd/scan/manual-scan.ts#L25) | Сценарий |
| 54 | stock | tsd-exception-sheet.ts | [renderFileInput · 405](../../apps/stock/ui/pages/tsd/tsd-exception-sheet.ts#L405) | Сценарий |
| 55 | sync | sync-message-bubble.ts | [checkbox · 1585](../../apps/sync/ui/components/sync-message-bubble.ts#L1585) | Сценарий |
| 56 | sync | sync-message-composer.ts | [renderFileInput · 905](../../apps/sync/ui/components/sync-message-composer.ts#L905) | Сценарий |
| 57 | sync | sync-message-composer.ts | [renderFileInput · 911](../../apps/sync/ui/components/sync-message-composer.ts#L911) | Сценарий |
| 58 | sync | sync-message-composer.ts | [composer · 922](../../apps/sync/ui/components/sync-message-composer.ts#L922) | Сценарий |
| 59 | sync | sync-call-overlay-modal.ts | [composer · 2591](../../apps/sync/ui/modals/sync-call-overlay-modal.ts#L2591) | Шаблон |
| 60 | sync | sync-channel-create-modal.ts | [checkbox · 225](../../apps/sync/ui/modals/sync-channel-create-modal.ts#L225) | Шаблон |
| 61 | sync | sync-channel-edit-modal.ts | [renderFileInput · 489](../../apps/sync/ui/modals/sync-channel-edit-modal.ts#L489) | Сценарий |
| 62 | wiki | wiki-page-panel.ts | [composer · 608](../../apps/wiki/ui/components/wiki-page-panel.ts#L608) | Сценарий |
| 63 | wiki | wiki-page-view.ts | [inline-edit · 1139](../../apps/wiki/ui/pages/wiki-page-view.ts#L1139) | Сценарий |
| 64 | wiki | wiki-page-view.ts | [renderFileInput · 1170](../../apps/wiki/ui/pages/wiki-page-view.ts#L1170) | Сценарий |

<a id="css"></a>
## E. Повторяющиеся стили

Исходное ревью нашло 73 группы. При повторном подсчёте осталось **0**. Возврат таких блоков в Lit CSS, CSS-файлах и стилях HTML проверяет [css_duplicates](../../scripts/gates/frontend/ui_canon_rules.py). Сравниваются полные тела CSS-блоков из разных файлов сервисов с нормализованными пробелами, как минимум пятью точками с запятой и хотя бы одним из `color:`, `border-radius:`, `background:`, `box-shadow:`. Такой подсчёт пропускает частичные совпадения и функциональные дубли. Общие объявления вынесены в [shared](../../core/frontend/static/lib/styles/shared), доменные композиции — в `apps/<service>/ui/styles`.

<a id="shots"></a>
## F. Визуальные свидетельства

Пересняты [поле в фокусе](../scenarios/platform/ui-kit/platform-field/platform-field--01-default-visible.png), [ошибка поля](../scenarios/platform/ui-kit/platform-field/platform-field--02-default-verified.png), [кнопка](../scenarios/platform/ui-kit/platform-button/platform-button--01-default-visible.png) и [поиск](../scenarios/platform/ui-kit/platform-modal-search-field/platform-modal-search-field--01-default-visible.png).

### Сценарии исходного обзора

Описания ниже относятся к моменту ревью. Изображения по ссылкам перезаписываются при прохождении сценариев. Приёмка конкретного маршрута требует проверки текущего кадра и действий в браузере.


Снимки из сценарной документации. Подсветка с номером шага принадлежит документации. Она не участвует в оценке фокуса. Оценка относится к показанным состояниям, даты сборки снимков могут различаться.

| Сценарий | Что видно | Проверка после изменения |
|---|---|---|
| [Каталог Flows](../../docs/scenarios/flows/getting-started/flows-home-tour/flows-home-tour--01-flows-home-opened.png) | Иконки разных цветов, повтор пары действий на каждой плитке | Открытие, редактирование и поиск с клавиатуры без визуального шума |
| [Создание агента](../../docs/scenarios/flows/getting-started/create-first-agent/create-first-agent--03-create-wizard-fields.png) | Широкая форма с однострочным именем и описанием | Читаемая подпись и видимая ошибка при узкой ширине |
| [Редактор узла](../../docs/scenarios/flows/agent-memory/agent-memory-transition/agent-memory-transition--01-editor-opened.png) | Большой диалог перекрывает граф, много равновесных плашек | Короткая настройка в инспекторе, большой редактор по запросу |
| [Связь NetWorkle](../../docs/scenarios/networkle/entities/entity-detail-and-links/entity-detail-and-links--02-entity-link-form.png) | Два скруглённых выбора рядом с прямоугольным поиском | Одинаковая база, фокус, выбор мышью и Enter |
| [Компания](../../docs/scenarios/frontend/general/company-settings/company-settings--01-settings-company-tab.png) | Слева реквизиты, справа форма, внизу большой JSON | Техническая секция сворачивается, сохранение на виду |
| [Geo](../../docs/scenarios/geo/getting-started/geo-overview-tour/geo-overview-tour--01-geo-map-home.png) | Карта с плавающим поиском, легендой и инструментами | Контраст над картой, отсутствие пересечений |
| [Office](../../docs/scenarios/office/access/catalog-access-and-members/catalog-access-and-members--01-private-catalog-members-modal.png) | Одновременно пустой список участников и кандидаты для добавления | Разные подписи для текущих участников и результатов поиска |
| [RAG](../../docs/scenarios/rag/search/semantic-search-demo/semantic-search-demo--01-search-query.png) | Запрос над большим пустым пространством, кнопка ниже по высоте | Выровнять действия и различить до поиска и ноль совпадений |
| [Витрина](../../docs/scenarios/shop/getting-started/storefront-tour/storefront-tour--02-product-options-sheet.png) | Брендовый цвет опций, шага количества и CTA | Сохранить идентичность, различать выбор и действие |
| [Склад](../../docs/scenarios/stock/getting-started/stock-overview/stock-overview--02-stock-products.png) | Одна строка под шапкой таблицы, компактные подписи | Длинное имя, 100 строк, выравнивание цен, работа с клавиатуры |
| [Sync](../../docs/scenarios/sync/chat/send-message-in-channel/send-message-in-channel--01-channel-chat-opened.png) | Поиск, активный диалог, пустая лента, строка отправки | Видимость автора, черновика, управления вложениями и фокуса |
| [Wiki](../../docs/scenarios/wiki/getting-started/wiki-complete-guide/wiki-complete-guide--01-wiki-tree.png) | Две пустые зоны дерева и страницы | Один основной путь создать страницу, доступные действия дерева |
| [Задачи](../../docs/scenarios/worktracker/general/my-tasks/my-tasks--01-my-tasks-list.png) | Небольшие строки с тенями и повтор подписей раздела | Общий список, статусы, счётчик и быстрые действия без дублирования заголовка |
| [Companion](../../docs/scenarios/desktop/getting-started/desktop-companion-first-run/desktop-companion-first-run--02-02-chat-without-workspace.png) | Сжатая шапка и широкая область чата | Изменение размера окна, перенос длинного пути, ввод без мыши |
| [UIKDS Field](../../docs/scenarios/platform/ui-kit/platform-field/platform-field--01-default-visible.png) | Образец с пустым значением | Добавить целую форму и ошибку, не ограничиваться пустым видом |
| [UIKDS Button](../../docs/scenarios/platform/ui-kit/platform-button/platform-button--01-default-visible.png) | Один primary на большой поверхности | Контактный лист вариантов и состояний с соседним полем |
| Редактор одного агента | [Снимок после создания](../scenarios/flows/getting-started/create-first-agent/create-first-agent--04-new-agent-in-editor.png) показывает несколько уровней управления над промптом | Сохранить место для текста и различить запуск шага и сценария |
