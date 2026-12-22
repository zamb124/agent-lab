# Document Media Viewer

`platform-document-media-viewer` импортируется из `@platform/lib/components/platform-document-media-viewer.js`. Источник контракта: `core/frontend/static/lib/components/platform-document-media-viewer.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/document-viewers.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для документа медиа просмотра. Реализация строит интерфейс на `video` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-document-media-viewer` для документа медиа просмотра; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-document-media-viewer.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-document-media-viewer` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `streamUrl`, `suspended`, `kind`, `originalName`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `video`, `audio`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Видео воспроизводится внутри страницы. `suspended` и закрытие останавливают проигрывание. После восстановления пользователь сам запускает воспроизведение.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-document-media-viewer');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/document-viewers.spec.ts
uv run pytest tests/ui/design-system/components/platform-document-media-viewer/playwright.spec.py -v
```
