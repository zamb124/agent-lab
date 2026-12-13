# Mail Modal

`platform-mail-modal` импортируется из `@platform/lib/components/platform-mail-modal.js`. Источник контракта: `core/frontend/static/lib/components/platform-mail-modal.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для почты модального окна. Реализация строит интерфейс на `platform-icon` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-mail-modal` для почты модального окна; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-mail-modal.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-mail-modal` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `openSettings`.
- Внутренние состояния рендера: `_adminDraft`, `_createLocalPart`, `_createUserId`, `_assignDrafts`, `_mobilePane`, `_composeOpen`, `_composeExpanded`, `_composePos`, `_composeSize`, `_composeDragging`, `_composeResizing`, `_listQuery`, `_quickReplyText`, `_expandedThreadIds`, `_createKind`, `_memberDraftUserId`, `_personalPreset`, `_personalDraft`, `_dragFolderIndex`, `_folderInsertIndex`, `_editingMailboxBindingId`, `_editDraft`, `_cidMaps`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `platform-icon`, `button`, `platform-field`, `platform-button`, `platform-file-attachments`, `platform-mail-html-body`, `platform-mail-calendar-rail`, `platform-spinner`, `input`, `platform-markdown-editor`, `platform-palette-color-picker`, `platform-user-chip`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контрактный тест проверяет регистрацию custom element; отдельное интерактивное поведение тестом не закреплено.

## Клавиатура и доступность

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Enter`, ` `; это её клавиатурный контракт. Доступность в шаблоне закреплена через `aria-expanded`, `role`, `aria-label`, `aria-busy`, `aria-hidden`, `tabindex`, `aria-orientation`, role `status`, role `button`, role `separator`.

## Мобильные устройства

В реализации есть responsive-правила: `(max-width: 768px)`, `(max-width: 640px)`, `(max-width: 767px)`. На этих условиях меняется только CSS-компоновка; свойства и события остаются теми же.

## Короткий пример

```js
const element = document.createElement('platform-mail-modal');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-mail-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-mail-modal/playwright.spec.py -v
```
