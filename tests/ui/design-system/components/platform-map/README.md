# Виджет карты

`platform-map` импортируется из `@platform/lib/components/platform-map.js`. Источник контракта: `core/frontend/static/lib/components/platform-map.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-map.spec.ts` и `tests/frontend_core/browser/components/platform-map-controls.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для карты. Реализация строит интерфейс на `platform-map` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-map` для карты; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-map.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-map` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `config`.
- Внутренние состояния рендера: `_ready`, `_zoneStats`, `_mode`, `_error`, `_searchQuery`, `_suggestItems`, `_suggestOpen`, `_suggestBusy`, `_cursorText`, `_fullscreen`, `_menu`, `_searchPin`, `_bearing`, `_routeInfo`, `_routeBusy`, `_routeBuildPts`, `_routeLegsOpen`, `_toast`, `_tilted`, `_panelCollapsed`.
- Публичные методы: `getMap`, `getDraw`, `refresh`, `resize`, `clearRuler`.
- DOM-события из реализации: `pm-layer-toggle`, `pm-address-hover`, `pm-search-select`, `pm-ruler-change`, `pm-export`, `pm-share`, `pm-route`, `pm-route-point`, `pm-isochrone`, `pm-coords-copy`, `pm-locate`, `pm-error`, `pm-move`, `pm-ready`, `pm-click`, `pm-marker-click`, `pm-feature-admin`, `pm-marker-drag`, `pm-draw-change`.
- Значимые элементы шаблона: `platform-map`, `button`, `input`, `platform-zone-address-panel`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- [Поиск на узком экране, возврат фокуса и повтор при отказе WebGL](../../../../frontend_core/browser/components/platform-map.spec.ts).

## Клавиатура и доступность

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Escape`, `Enter`; это её клавиатурный контракт. Доступность в шаблоне закреплена через `role`, `aria-label`, role `status`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-map');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files 'tests/frontend_core/browser/components/platform-map*.spec.ts'
uv run pytest tests/ui/design-system/components/platform-map/playwright.spec.py -v
```
