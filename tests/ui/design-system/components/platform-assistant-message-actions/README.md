# Assistant Message Actions

`platform-assistant-message-actions` импортируется из `@platform/lib/components/platform-assistant-message-actions.js`. Источник контракта: `core/frontend/static/lib/components/platform-assistant-message-actions.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для ассистента сообщения действий. Реализация строит интерфейс на `platform-assistant-message-actions` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-assistant-message-actions` для ассистента сообщения действий; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-assistant-message-actions.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-assistant-message-actions` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `text`, `voiceBaseUrl`, `credentials`, `getHeaders`, `showEdit`, `tone`.
- Внутренние состояния рендера: `_busyPlay`, `_busyCopy`.
- DOM-события из реализации: `compose-edit`, `copy`, `play-ended`, `play-started`.
- Значимые элементы шаблона: `platform-assistant-message-actions`, `audio`, `platform-icon`, `button`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контрактный тест проверяет регистрацию custom element; отдельное интерактивное поведение тестом не закреплено.

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `aria-label`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-assistant-message-actions');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-assistant-message-actions/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-assistant-message-actions/playwright.spec.py -v
```
