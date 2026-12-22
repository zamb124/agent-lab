# Design Standard — UI Kit

Норма — `.cursor/rules/frontend.mdc` § Дизайн: в компонентах только токены `tokens.css` и core-компоненты, локальные hex/rgba запрещены. Этот файл — как переводить макет в код.


## Источники

- Runtime — [`core/frontend/static/assets/css/tokens.css`](../../../../core/frontend/static/assets/css/tokens.css), shared styles [`core/frontend/static/lib/styles/shared/`](../../../../core/frontend/static/lib/styles/shared/), core-компоненты [`core/frontend/static/lib/components/`](../../../../core/frontend/static/lib/components/) и их UIKDS-доки `docs/scenarios/platform/ui-kit/<tag>/`.
- Ритм задают токены и core-компоненты. Повторяемый цвет, размер или поведение из макета, которого нет в runtime, — сначала семантический токен или core-компонент, потом использование.

## Продуктовый тон

- Платформа — рабочий SaaS: первый экран страницы — workspace (списки, карточки, редактор, фильтры, таблицы, панель действий). Hero, декоративные блоки, маркетинговые карточные секции и пустые «объясняющие» экраны вместо workflow не делаем.
- Публичный маркетинг (`/`, `/products/*`) — та же DS: `tokens.css` (`--marketing-*`, `--glass-*`, `--text-*`, `--space-*`), `core/frontend/static/lib/styles/shared/marketing-section.styles.ts`, `<platform-button variant="primary">` (текст — `--platform-btn-primary-text`), карточки `.glass-medium.glass-interactive`, страницы продуктов — `ProductLandingPage` + декларативный config в `apps/frontend/ui/pages/products/`. Параллельный `--landing-*` и локальные brand hex не создаются; пробел в визуале маркетинга — токен или shared style в `core/frontend/`.
- Приёмка публичного экрана начинается с пяти секунд без взаимодействия: понятно, для кого продукт, какую задачу он решает, что вход бесплатный и какое одно действие продолжает путь. CTA проверяется кликом до фактической цели; обещание, которое ведёт в другую форму, блокирует приёмку. Тема публичных страниц зафиксирована тёмной и не следует переключателю консоли. Матрица приёмки — `ui-bar.md` § Публичная приёмка.
- Публичный текст описывает наблюдаемую выгоду до внутренних терминов. Проценты, окупаемость и отзывы проходят только с проверяемым источником; без источника блок удаляется.

## Ритм макета

- Desktop — `1440x1024`, вертикальный scroll, плотная сетка; gap и padding `8/12/16/20/24/32` → `--space-*`, литерал px — только разовое geometry-ограничение.
- Рабочие панели content + side panel: gap `24px`, padding `20/24/32px` → `grid-template-columns: minmax(0, 1fr) minmax(320px, 400px)` (или `minmax(360px, 508px)`) и responsive collapse, без absolute-position.
- Высота поля и команды в одной строке 44 / 36 / 32 для default / compact / dense, радиус 10 / 9 / 8. На touch проверь центр и края каждого действия по `frontend.mdc` § Дизайн, включая ±, очистку и показ пароля. При пересечении целей перестрой строку. Подпись сверху, зазор 6, между группами 16–24.
- Основная команда контрастная нейтральная. Акцент отмечает выбор и фокус, мягкие тона различают категории. Для ошибки используй текст и цвет. Разделяй области отступом, фоном или линией. Сравни поле, кнопку, выбранную строку и меню в обеих темах и с отключёнными тенями. Проверь, что тонкая кромка кнопки меняется при удержании, а при отмене возвращается без сдвига. Сними лишнюю подложку у вложенной группы и проверь видимость фокуса при ошибке.
- В редакторе сохраняй видимым выбранный объект и контекст инспектора. На узком экране проверяй возврат фокуса и сохранение ввода при закрытии панели.

## Component mapping

| Задача | Runtime |
|---|---|
| Button, round button | `<platform-button>` (`variant`: `primary`, `accent`, `secondary`, `danger`, `ghost`; `icon-only`, `density`) или классы `buttonStyles`; самописный pill не делаем |
| Text input, dropdown, date input | `<platform-field>` + `fieldPillStyles`; дата — `platform-field type="date"` → `ui_fields.mdc` |
| Modal | `PlatformModal` / `PlatformFormModal` + `<platform-modal-stack>`; размер — `size` и `--modal-width` |
| Note, Daily summary, task list, повторяемая карточка | `glass-card`, `platform-island` или компонент сервиса на semantic tokens; для NetWorkle — сначала `--networkle-summary-*`, `--networkle-note-*` |
| Sidebar, navigation, header, breadcrumbs | `<platform-service-sidebar>`, `<platform-sidebar-nav-tree>`, `<platform-top-bar>`, `<page-header>`, `<platform-breadcrumbs>` |
| Tags, entity chips, user | `tag-input`, chip на `--networkle-note-related-*`, `<platform-user-chip>` для пользователя |

## CSS discipline

- `static styles` в `apps/<svc>/ui/**` описывает только layout текущего компонента и composition. Общие button, input, modal, card, list, chip — в `core/frontend/static/lib/**` или `tokens.css`.
- Не пишем локальные hex/rgb/rgba для brand, accent, surface, text; локальные `box-shadow`, `backdrop-filter`, `border-radius` shared-примитивов.
- Примитив повторился второй раз в сервисе — semantic token или компонент сервиса; нужен в двух сервисах — core UI Kit.
- Reset ядра использует `:where` с низкой специфичностью. Оформление элемента принадлежит компоненту.
- Текст на solid primary/accent — `--platform-btn-primary-text`, `--platform-btn-accent-text`, `--text-on-accent`; `--text-inverse` — контраст к фону поверхности, не on-accent.
- Display-типографика — `--text-display-*`, `--tracking-tight`, `--font-semibold`, не отдельная font-family. Смена шрифта — manifest `core/frontend/static/assets/fonts/platform-typography.json` + woff2 в `core/frontend/static/assets/fonts/<family>/` + `@font-face` в `platform-fonts.css` (проверяет `scripts/gates/frontend/platform_typography.py`).

## Responsive sanity

1. Перед закрытием визуальной задачи — desktop `1440x1024`.
2. Затронут shell, страница или модалка — ещё mobile `390x844` или `430x932`.
3. Проверяем: нет overlap, горизонтального скролла, обрезанного текста; плотность совпадает с UI Kit.
4. Скриншоты — через браузер (`make app`, URL сервиса) или Playwright сценарий UIKDS (`make ui-doc`).
5. Публичный маршрут дополнительно проверяем на `768x1024`, в ru и en: вход виден без раскрытия каталога, primary CTA один, cookie и плавающие слои не перекрывают друг друга.
