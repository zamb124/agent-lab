# Планка UI Платформы

Интерфейс каждого SPA Платформы — суперсовременный, плавный, честный, клавиатурный, живой и одинаково сильный на desktop и mobile. Эталон отклика, клавиатуры и плотности — лучшие рабочие продукты мира своего класса; визуальный язык — только свой, из токенов Платформы. Планка одна для всех сервисов: скил домена добавляет к ней только свои сценарии замера и дополнения к законам (worktracker — `.cursor/skills/worktracker-evolution/references/ui-bar.md`).

Планка — не вкус, а проверяемый контракт: законы, бюджеты и замер. Экран ниже планки не закрыт; работающий экран ниже планки — недоделка (`../SKILL.md` § Закон).

Публичные маршруты `PUBLIC_ROUTE_KEYS` проходят законы отклика, плавности, доступности, mobile и токенов, но не console-only требования палитры команд, bottom navigation, inline-редактирования и равенства light/dark: для них действует приёмка `design-standard.md` § Продуктовый тон и § Responsive sanity.

## Абсолют архитектуры

Планка достигается только средствами канона agent-lab, без исключений:

- визуал — токены `core/frontend/static/assets/css/tokens.css` и core UI Kit (`ui_components.mdc`), ритм — `design-standard.md`;
- движение — motion-слой `core/frontend/static/lib/styles/shared/motion.styles.ts` и токены `--motion-*` (`ui_components.mdc` § Motion);
- состояние — шесть фабрик, мерж push в фабрике (`ui_factories.mdc` § Push и исходы команд) и честное состояние мутаций (`ui_factories.mdc` § Намерение и исход); локальный store, флаг `_busy`, `fetch` и refetch из компонента запрещены;
- поля — `<platform-field>` (`ui_fields.mdc`), слои — `<platform-popover>` (`ui_components.mdc` § Плавающие слои), модалки и sheets — стеки core.

Нужной возможности нет в core — она строится в core (корень по `../SKILL.md` § Рекурсия) и фиксируется в правиле-владельце в том же изменении; копия, обход и локальная реализация в `apps/<svc>/ui` запрещены. Новый общий канон — `AskQuestion` до правки.

## Законы

1. **Мгновенное намерение.** Действие пользователя (клик, клавиша, drop, ввод) меняет экран в том же кадре маркером намерения из slice фабрики (`op.busy`, `resource.isBusy(id)`, `resource.createInFlight`, `form.submitting`), а не результатом: вид результата — после исхода или push, отказ возвращает подтверждённый вид и объясняет причину на месте элемента (`immediate-intent.md`). Обработчик события укладывается в бюджет; ответ быстрее порога маркер не показывает.
2. **Ноль прыжков.** Skeleton (`.motion-skeleton`) повторяет геометрию контента; размеры строк, колонок, аватаров и медиа заданы токенами; подгрузка, push и пересортировка не сдвигают элемент под курсором и в фокусе.
3. **Ноль пустых кадров.** Загрузка экрана — skeleton с первого кадра; спиннер — только внутри кнопки действия; повторный заход показывает данные slice и обновляет их фоном (`listPreserveItemsOnRefresh`, `frontend.mdc` § Инварианты, п. 12); белых вспышек и мигания пустого состояния нет.
4. **Плавность.** Анимируются только `opacity`, `transform` и цвета; длительности — `--motion-duration-*`, кривые — `--motion-ease-*`, классы — `.motion-*`; смена маршрута — View Transition API (`routeMotionEnabled` (`core/frontend/static/lib/base/PlatformApp.ts`)); модалки и sheets закрываются в два шага с exit-motion. Перестановка карточек и строк (drop, push, сортировка, возврат после отказа) анимируется; примитива перестановки нет — корень в motion-слое core. JS-анимация по кадрам, `transition: all` и литеральные длительности запрещены.
5. **Живой экран.** Изменение от другого человека или агента приходит push-ом и мержится в фабрике без перезагрузки и без прыжка списка; изменённый элемент кратко подсвечивается motion-токеном.
6. **Клавиатура первой.** Каждый сценарий проходится без мыши: палитра `<platform-command-palette>`, хоткеи со справкой, стрелки по спискам и доскам, Enter открывает, Esc закрывает верхний слой, у переноса мышью есть клавиатурный путь; фокус-кольцо видно всегда, после закрытия слоя фокус возвращается на место. Реестра хоткеев нет в core — корень в core frontend.
7. **Прямое редактирование.** Поле сущности правится на месте и сохраняется без кнопки «Сохранить», с маркером намерения на поле; модалка — только для создания и многошаговых форм; обратимое действие идёт без `platformConfirm`, с отменой в toast. Действия в toast нет в `ToastOptions` (`core/frontend/static/lib/platform-element/index.ts`) — корень в core.
8. **Масштаб без тормозов.** Списки держат тысячи элементов: курсорные ленты (`createCursorList`), `.motion-offscreen-contained` для длинных списков, виртуализация, когда этого мало; одно действие — одна команда; пачка push не порождает шторм запросов.
9. **Mobile как родное приложение.** На `390x844` и `430x932`: `<platform-bottom-nav>`, `<platform-top-bar>` с edge-swipe назад, sheets вместо модалок, tap target не меньше `--platform-bottom-nav-tap-target`, safe area, ноль горизонтального скролла (`ui_components.mdc` § Mobile shell); жесты — только возможностями core.
10. **Красота из токенов.** Плотность, ритм, радиусы, глубина и типографика — токены и `design-standard.md`; light и dark равноценны; каждое состояние экрана спроектировано — загрузка, пусто, ошибка, намерение, отказ; сырых значений и сырых id в DOM нет; тексты ru и en не обрезаются без подсказки; `prefers-reduced-motion` сохраняет смысл экрана без движения.

## Бюджеты

Chromium, тестовый стек `make test-up` или `make app`.

| Метрика | Бюджет | Чем мерить |
|---|---|---|
| задержка обработчика действия (Event Timing `duration`) | ≤ 100 мс | `PerformanceObserver` типа `event` |
| маркер намерения | в том же кадре, что действие; ответ быстрее порога маркер не показывает | Event Timing, кадры по `immediate-intent.md` § Проверка экрана |
| long task во время взаимодействия | 0 задач длиннее 50 мс | `PerformanceObserver` типа `longtask`, `long_tasks` отчёта `artifacts/ui-perf/` |
| сдвиг раскладки (сумма `layout-shift` без недавнего ввода) | 0 | `PerformanceObserver` типа `layout-shift` |
| ошибки сети в сценарии | 0 ответов 4xx и 5xx | `error_4xx_count` и `error_5xx_count` отчёта `artifacts/ui-perf/` |
| запросы на действие | одна команда; push без refetch | `requests` отчёта `artifacts/ui-perf/`, `?platform_devtools=1` |
| первый кадр экрана | skeleton сразу, данные не дольше 1 с | `navigations` отчёта, скриншот |
| push другого пользователя | на экране не дольше 1 с, без перезагрузки | e2e с двумя персонами |

Бюджет не ослабляется ради зелёного прогона. Метрика без детектора — сначала детектор: CLS и Event Timing добавляются в `UiPerfCollector` (`tests/ui/perf/collector.py`), бюджет — assert в e2e экрана (`testing.mdc` § UI-тесты); это новый общий канон — `AskQuestion` до правки.

## Сценарии замера

Сценарий — путь пользователя по экрану: открыть экран, основное действие, каждая мутация в четырёх исходах (`immediate-intent.md` § Проверка экрана), тот же путь с клавиатуры, mobile. Таблица сценариев принадлежит владельцу экрана: скил домена (`.cursor/skills/worktracker-evolution/references/ui-bar.md`) или контракт среза (`../SKILL.md` § Контракт среза). Новый экран среза добавляет строку сценария в том же изменении.

## Замер

1. `make app`, затем URL сервиса (`../SKILL.md` § Визуальная проверка); браузер — `cursor-ide-browser` (`browser_navigate`, `browser_lock`).
2. До сценария — наблюдатели через `browser_cdp` `Runtime.evaluate`:

```js
(() => {
  const bar = { cls: 0, longTasks: [], slowEvents: [] };
  new PerformanceObserver((list) => {
    for (const entry of list.getEntries()) if (!entry.hadRecentInput) bar.cls += entry.value;
  }).observe({ type: 'layout-shift', buffered: true });
  new PerformanceObserver((list) => {
    for (const entry of list.getEntries()) bar.longTasks.push(Math.round(entry.duration));
  }).observe({ type: 'longtask', buffered: true });
  new PerformanceObserver((list) => {
    for (const entry of list.getEntries()) if (entry.duration > 100) bar.slowEvents.push([entry.name, Math.round(entry.duration)]);
  }).observe({ type: 'event', durationThreshold: 16, buffered: true });
  window.__platformUiBar = bar;
  return 'observers installed';
})()
```

3. Сценарий — `browser_click`, `browser_press_key`, `browser_drag`, `browser_type`; результат — `Runtime.evaluate` с `JSON.stringify(window.__platformUiBar)`.
4. Мутация — задержка и обрыв через CDP `Network.emulateNetworkConditions`: маркер намерения виден до исхода, отказ возвращает подтверждённый вид с причиной; кадры — рядом с кадрами `immediate-intent.md`.
5. Mobile — `Emulation.setDeviceMetricsOverride` на `390x844` и `430x932`, в конце — `Emulation.clearDeviceMetricsOverride`; ноль горизонтального скролла — `document.scrollingElement.scrollWidth <= innerWidth`.
6. Reduced motion — `Emulation.setEmulatedMedia` с `prefers-reduced-motion: reduce`: смысл экрана сохраняется.
7. Шторм запросов — `?platform_devtools=1` и `window.__platformDevtools__.trail()`.
8. Скриншоты `browser_take_screenshot`: desktop `1440x1024` и mobile `390x844`, light и dark, до и после — в отчёт итерации.
9. E2E экрана в `tests/ui/e2e/` пишет отчёт `artifacts/ui-perf/<worker>/<nodeid>.json` и `artifacts/ui-perf/SUMMARY.md`; цифры — в отчёт итерации.

## Публичная приёмка

Публичный маршрут из `PUBLIC_ROUTE_KEYS` принимается отдельно от рабочего экрана. Владелец текста и воронки — `frontend.mdc` § Дизайн и § Сервис frontend; здесь только проверка планки.

- Пять секунд без взаимодействия: понятно, для кого продукт, какую задачу он закрывает, что вход бесплатный и какое одно действие продолжить.
- Воронка: бесплатный CTA открывает `auth.login`; создание компании идёт через `?action=create`; заявка на внедрение не подменяет вход.
- Матрица: local и production, ru и en, `1440x1024`, `768x1024`, `390x844`. Вход виден без каталога, primary CTA один, cookie и плавающие слои не перекрываются, закрытое mobile-меню недоступно assistive technology.
- Тема публичных страниц зафиксирована `data-platform-theme-lock="dark"`; переключатель темы консоли её не меняет.
- Неподтверждённое обещание, минимальная цена и отзыв без источника блокируют приёмку.

## Приёмка экрана

- Каждый закон — «да» с доказательством: метрика, скриншот или тест. Одно «нет» — экран не закрыт.
- Каждый бюджет выполнен в каждом сценарии экрана.
- Тот же сценарий в эталонном продукте класса не быстрее и не короче по числу действий; разница — находка «экран ниже планки» с предложенным срезом.
- Регрессия планки на экране вне среза — находка уровня сломанного контроля (P0).

## Запреты

- Локальный компонент, стиль, анимация, хоткей, жест или store в `apps/<svc>/ui` для общей задачи — расширяется core.
- Результат мутации до исхода, тихий откат, клик без отклика (`immediate-intent.md`).
- Спиннер на весь экран, пустой кадр на загрузке, прыжок списка, мигание пустого состояния.
- Кнопка «Сохранить» для одного поля; `platformConfirm` для обратимого действия; модалка там, где хватает правки на месте.
- Горизонтальный скролл на mobile, обрезанный текст без подсказки, мелкий tap target.
- Hex, rgba и литеральные длительности; `transition: all`; анимация `width`, `height`, `top` без причины в коде; JS-анимация по кадрам.
- Экран ниже планки, объявленный готовым; ослабление бюджета ради зелёного прогона.
