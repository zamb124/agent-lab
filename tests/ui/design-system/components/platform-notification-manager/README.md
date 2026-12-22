# Notification Manager

`platform-notification-manager` импортируется из `@platform/lib/components/platform-notification-manager.js`. Источник контракта: `core/frontend/static/lib/components/platform-notification-manager.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-notification-manager.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для уведомлений менеджера. Реализация строит интерфейс на `platform-island` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-notification-manager` для уведомлений менеджера; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-notification-manager.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-notification-manager` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Внутренние состояния рендера: `_panelOpen`, `_anchor`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `platform-island`, `button`, `platform-work-item-badge`, `a`, `platform-icon`, `platform-popover`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контракт запускает браузерные сценарии из [`platform-notification-manager.spec.ts`](../../../../frontend_core/browser/components/platform-notification-manager.spec.ts).

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `role`, role `dialog`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-notification-manager');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-notification-manager.spec.ts
uv run pytest tests/ui/design-system/components/platform-notification-manager/playwright.spec.py -v
```
