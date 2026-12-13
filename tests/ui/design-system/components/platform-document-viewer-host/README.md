# Document Viewer Host

`platform-document-viewer-host` импортируется из `@platform/lib/components/platform-document-viewer-host.js`. Источник контракта: `core/frontend/static/lib/components/platform-document-viewer-host.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для документа просмотра хоста. Реализация строит интерфейс на `platform-document-text-viewer` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-document-viewer-host` для документа просмотра хоста; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-document-viewer-host.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-document-viewer-host` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `openConfig`, `fileId`, `viewMode`, `suspended`.
- DOM-события из реализации: `editor-error`, `document-state`.
- Значимые элементы шаблона: `platform-document-text-viewer`, `platform-document-image-viewer`, `platform-document-media-viewer`, `platform-document-binary-viewer`, `platform-viz-host`, `platform-data-table-host`, `platform-onlyoffice-host`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контрактный тест проверяет регистрацию custom element; отдельное интерактивное поведение тестом не закреплено.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-document-viewer-host');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-document-viewer-host/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-document-viewer-host/playwright.spec.py -v
```
