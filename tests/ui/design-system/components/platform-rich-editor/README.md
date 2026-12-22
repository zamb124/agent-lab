# Rich Editor

`platform-rich-editor` импортируется из `@platform/lib/components/platform-rich-editor.js`. Источник контракта: `core/frontend/static/lib/components/platform-rich-editor.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-rich-editor.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для структурированного редактора. Реализация строит интерфейс на `button` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-rich-editor` для структурированного редактора; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-rich-editor.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-rich-editor` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `value`, `readonly`, `placeholder`, `autofocus`, `fileUrlBase`, `mentionProvider`, `markdownParser`.
- Внутренние состояния рендера: `_ready`, `_slashOpen`, `_slashQuery`, `_slashAnchor`, `_bubble`, `_bubbleAnchor`, `_linkOpen`, `_linkHref`, `_highlightOpen`, `_mentionOpen`, `_mentionItems`, `_mentionAnchor`, `_handleTop`, `_handleBlockPos`, `_blockMenuAnchor`, `_inTable`, `_tableAnchor`, `_error`.
- Публичные методы: `insertMention`, `insertPlatformFile`, `insertImage`, `getOutline`, `scrollToPosition`.
- DOM-события из реализации: `change`, `file-pick-requested`, `markdown-file-drop`.
- Значимые элементы шаблона: `button`, `platform-icon`, `platform-popover`, `platform-menu`, `platform-field`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- [Структура документа и перенос длинных ссылок](../../../../frontend_core/browser/components/platform-rich-editor.spec.ts).

## Клавиатура и доступность

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Escape`, `Enter`; это её клавиатурный контракт. Доступность в шаблоне закреплена через `aria-label`, `role`, `aria-pressed`, role `menu`, role `dialog`, role `toolbar`, role `listbox`, role `option`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-rich-editor');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-rich-editor.spec.ts
uv run pytest tests/ui/design-system/components/platform-rich-editor/playwright.spec.py -v
```
