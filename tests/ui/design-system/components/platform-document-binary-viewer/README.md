# Document Binary Viewer

`platform-document-binary-viewer` импортируется из `@platform/lib/components/platform-document-binary-viewer.js`. Источник контракта: `core/frontend/static/lib/components/platform-document-binary-viewer.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/document-viewers.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для документа бинарного файла просмотра. Реализация строит интерфейс на `a` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-document-binary-viewer` для документа бинарного файла просмотра; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-document-binary-viewer.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-document-binary-viewer` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `downloadUrl`, `originalName`, `contentType`, `fileSize`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `a`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Ссылка на скачивание использует общее оформление команд. Длинное имя переносится. При отзыве URL ссылка исчезает.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-document-binary-viewer');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/document-viewers.spec.ts
uv run pytest tests/ui/design-system/components/platform-document-binary-viewer/playwright.spec.py -v
```
