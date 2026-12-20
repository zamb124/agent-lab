# File Viewer Modal

`platform-file-viewer-modal` импортируется из `@platform/lib/components/platform-file-viewer-modal.js`. Источник контракта: `core/frontend/static/lib/components/platform-file-viewer-modal.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для файла просмотра модального окна. Реализация строит интерфейс на `platform-icon` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-file-viewer-modal` для файла просмотра модального окна; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-file-viewer-modal.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-file-viewer-modal` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `fileId`, `file`, `config`, `minimized`.
- Внутренние состояния рендера: `_dirty`, `_syncing`, `_error`, `_closeSyncComplete`, `_headerDragging`, `_viewMode`, `_viewModeFileId`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `platform-icon`, `button`, `platform-document-viewer-host`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контракт запускает браузерные сценарии из [`platform-file-viewer-modal.spec.ts`](../../../../frontend_core/browser/components/platform-file-viewer-modal.spec.ts).

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `aria-hidden`, `role`, `aria-label`, `aria-pressed`, role `group`.

## Мобильные устройства

В реализации есть responsive-правила: `(max-width: 640px)`. На этих условиях меняется только CSS-компоновка; свойства и события остаются теми же.

## Короткий пример

```js
const element = document.createElement('platform-file-viewer-modal');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-file-viewer-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-viewer-modal/playwright.spec.py -v
```
