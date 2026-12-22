# Markdown Editor

`platform-markdown-editor` импортируется из `@platform/lib/components/platform-markdown-editor.js`. Источник контракта: `core/frontend/static/lib/components/platform-markdown-editor.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-markdown-editor.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для Markdown редактора. Реализация строит интерфейс на `platform-voice-dictation` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-markdown-editor` для Markdown редактора; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-markdown-editor.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-markdown-editor` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `value`, `htmlValue`, `variables`, `variableCatalog`, `label`, `hint`, `placeholder`, `primaryLabel`, `readonly`, `variant`, `viewMode`, `showHeader`, `showPreview`, `showHint`, `showPrimary`, `showAttach`, `showDiscard`, `showFormatToggle`, `showFormatToolbar`, `enableVoiceDictation`, `primaryDisabled`, `enableVariables`, `variableSyntax`, `statePreview`, `statePaths`, `enableMentions`, `minHeight`, `compact`, `previewMode`, `splitMode`, `fullscreenMode`, `acceptFileDrop`, `attachments`.
- Внутренние состояния рендера: `_formatOpen`.
- Публичные методы: `getValue`, `insertTextAtCursor`, `insertMention`, `setValue`.
- DOM-события из реализации: `change`, `blur`, `mention-query`, `primary`, `discard`, `attachments-change`.
- Значимые элементы шаблона: `platform-voice-dictation`, `platform-icon`, `button`, `platform-button`, `input`, `platform-help-hint`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- [Чтение, изменение текста и синхронизация значения](../../../../frontend_core/browser/components/platform-markdown-editor.spec.ts).

## Клавиатура и доступность

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Escape`; это её клавиатурный контракт. Доступность в шаблоне закреплена через `role`, `aria-label`, `aria-selected`, role `toolbar`, role `tablist`, role `tab`.

## Мобильные устройства

В реализации есть responsive-правила: `(max-width: 720px)`. На этих условиях меняется только CSS-компоновка; свойства и события остаются теми же.

## Короткий пример

```js
const element = document.createElement('platform-markdown-editor');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-markdown-editor.spec.ts
uv run pytest tests/ui/design-system/components/platform-markdown-editor/playwright.spec.py -v
```
