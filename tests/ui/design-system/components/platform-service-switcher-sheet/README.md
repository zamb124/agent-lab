# Service Switcher Sheet

`platform-service-switcher-sheet` импортируется из `@platform/lib/components/sheets/platform-service-switcher-sheet.js`. Источник контракта: `core/frontend/static/lib/components/sheets/platform-service-switcher-sheet.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/service-switcher-title-tracking.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для сервиса переключателя панели. Реализация строит интерфейс на `platform-bottom-nav` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-service-switcher-sheet` для сервиса переключателя панели; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/sheets/platform-service-switcher-sheet.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-service-switcher-sheet` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Внутренние состояния рендера: `_companyPickerOpen`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `platform-bottom-nav`, `button`, `platform-icon`, `platform-services-launcher`, `platform-notification-manager`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Заголовок открытой панели сравнивается с общей типографикой.

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `aria-expanded`, `aria-label`, `role`, role `list`, role `listitem`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-service-switcher-sheet');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/service-switcher-title-tracking.spec.ts
uv run pytest tests/ui/design-system/components/platform-service-switcher-sheet/playwright.spec.py -v
```
