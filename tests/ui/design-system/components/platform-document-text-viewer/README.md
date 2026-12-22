# Document Text Viewer

`platform-document-text-viewer` импортируется из `@platform/lib/components/platform-document-text-viewer.js`. Источник контракта: `core/frontend/static/lib/components/platform-document-text-viewer.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-file-viewer-modal.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для документа текста просмотра. Реализация строит интерфейс на `platform-markdown-editor` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-document-text-viewer` для документа текста просмотра; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-document-text-viewer.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-document-text-viewer` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `streamUrl`, `saveUrl`, `originalName`, `contentType`, `editMode`, `presentation`, `viewMode`.
- DOM-события из реализации: `editor-error`, `document-state`.
- Значимые элементы шаблона: `platform-markdown-editor`, `platform-json-editor`, `platform-code-editor`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Смена потока и закрытие отменяют предыдущий запрос. Переключение HTML на исходный код проверено в просмотрщике.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-document-text-viewer');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-file-viewer-modal.spec.ts
uv run pytest tests/ui/design-system/components/platform-document-text-viewer/playwright.spec.py -v
```
