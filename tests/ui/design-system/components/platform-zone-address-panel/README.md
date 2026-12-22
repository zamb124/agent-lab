# Панель адресов зоны

`platform-zone-address-panel` импортируется из `@platform/lib/components/platform-zone-address-panel.js`. Источник контракта: `core/frontend/static/lib/components/platform-zone-address-panel.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-zone-editor.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для зоны адреса панели. Реализация строит интерфейс на `platform-zone-address-panel` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-zone-address-panel` для зоны адреса панели; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-zone-address-panel.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-zone-address-panel` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `addressesOpName`, `zone`, `pageSize`.
- Внутренние состояния рендера: `_items`, `_total`, `_page`, `_q`, `_loading`, `_failed`, `_hoveredId`, `_collapsed`.
- DOM-события из реализации: `addresses-changed`, `address-hover`, `collapsed-changed`.
- Значимые элементы шаблона: `platform-zone-address-panel`, `platform-icon`, `button`, `input`, `platform-spinner`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- В составе карты проверяются размеры свёрнутой панели, соседство с поиском и подсветка адреса при наведении.

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `aria-label`, `role`, role `list`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-zone-address-panel');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-zone-editor.spec.ts
uv run pytest tests/ui/design-system/components/platform-zone-address-panel/playwright.spec.py -v
```
