# Calendar Modal

`platform-calendar-modal` импортируется из `@platform/lib/components/platform-calendar-modal.js`. Источник контракта: `core/frontend/static/lib/components/platform-calendar-modal.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для календаря модального окна. Реализация строит интерфейс на `button` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-calendar-modal` для календаря модального окна; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-calendar-modal.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-calendar-modal` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Внутренние состояния рендера: `_view`, `_anchorDate`, `_saving`, `_syncing`, `_selectedEventId`, `_activeProvider`, `_activeIntegrationId`, `_integrationsMenuOpen`, `_integrationModalProvider`, `_eventDialogOpen`, `_showDescriptionField`, `_uploadingAttachments`, `_eventAttachments`, `_eventMetadata`, `_selectedEventSource`, `_selectedEventKind`, `_selectedEventNamespace`, `_attendeeDraft`, `_attendeeDropdownOpen`, `_eventForm`, `_integrationForm`, `_isCompactLayout`, `_dateSheetOpen`, `_dateSheetMonthRef`, `_eventDeepLink`, `_dragEvent`, `_dragGhostTop`, `_dragGhostLeft`, `_pendingAttachmentUploads`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `button`, `platform-icon`, `img`, `input`, `textarea`, `platform-date-picker`, `platform-switch`, `platform-timezone-picker`, `select`, `a`, `platform-mail-calendar-rail`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контрактный тест проверяет регистрацию custom element; отдельное интерактивное поведение тестом не закреплено.

## Клавиатура и доступность

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Enter`, `Backspace`; это её клавиатурный контракт. Доступность в шаблоне закреплена через `aria-label`.

## Мобильные устройства

В реализации есть responsive-правила: `(max-width: 768px)`, `(max-width: 1100px)`, `(max-width: 1279px)`, `(max-width: 767px)`. На этих условиях меняется только CSS-компоновка; свойства и события остаются теми же.

## Короткий пример

```js
const element = document.createElement('platform-calendar-modal');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-calendar-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-calendar-modal/playwright.spec.py -v
```
